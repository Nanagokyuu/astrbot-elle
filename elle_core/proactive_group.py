"""Group proactive sharing (ambient drops and reactive group_join evaluation)."""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .llm import ElleModelClients
from .memes import pick_meme_for_context
from .proactive_compose import (
    PARIS_TZ,
    _GROUP_AMBIENT_COMPOSER_SYSTEM,
    _PROACTIVE_MODELS,
    _PROACTIVE_TEXT_MODELS,
    _build_audience_context,
    _build_daily_musing_detail,
    _coerce_json_dict,
    _compose_proactive_text,
    _extract_non_art_life_hint,
    _fallback_proactive_text,
    _is_globally_duplicate_topic,
    _latest_companion_proactive_ts,
    _load_elle_persona_prompt,
    _sanitize_proactive_bubbles,
    _select_proactive_voice_slices,
    _time_period_label,
    is_awake_window,
    is_group_awake_window,
    local_day_start_ts,
)
from .retrieval import sanitize_qq_bubble_punctuation
from .store import ElleStore

logger = logging.getLogger(__name__)

RELAXED_EVENT_AGE_SEC = 18 * 3600

GROUP_JOIN_COOLDOWN_SEC = 120        # 2 min cold cooldown after Elle last spoke in the group
GROUP_JOIN_GRACE_WINDOW_SEC = 180    # 3 min active-presence window for natural multi-turn flow
GROUP_PRESENCE_DEBOUNCE_SEC = 18     # 18s fast eval debounce while actively chatting in group
GROUP_PRESENCE_MAX_BURST = 3         # max 3 consecutive proactive joins within 5 min
GROUP_EVAL_DEBOUNCE_SEC = 35         # 35s normal eval debounce per group
GROUP_NAME_CALL_COOLDOWN_SEC = 15    # 15s fast response when someone calls her name without @
GROUP_AWKWARD_COOLDOWN_SEC = 900     # 15 min backoff if last 2 joins got zero human response
GROUP_JOIN_DAILY_CAP = 30            # up to 30 reactive joins/day per group
GROUP_AMBIENT_DAILY_CAP = 0          # disable cold-group ambient drops; rely on active group_join
GROUP_AMBIENT_MAX_IMAGES = 1         # at most 1 image-attached ambient share/day
GROUP_AMBIENT_SILENCE_SEC = 5400     # 90 min quiet group before ambient bubble
GROUP_AMBIENT_COOLDOWN_SEC = 10800   # 3h between ambient group shares
GROUP_TOTAL_DAILY_CAP = 30
GLOBAL_PROACTIVE_GAP_SEC = 1200      # 20 min global gap across all proactive shares

_RE_ELLE_NAME_CALL = re.compile(
    r"(?:艾莉诺尔|艾莉|玛丽|\belle\b|\bmarie\b)",
    re.IGNORECASE,
)


def _looks_like_bot_message(text: str) -> bool:
    """Filter out other QQ bots' markdown welcome cards, slash commands, or query-bot broadcasts."""
    s = str(text or "").strip()
    if not s:
        return False
    low = s.lower()
    if s.startswith("/") and len(s) <= 40:
        return True
    return (
        "mqqapi://markdown/mention" in low
        or "[](%7b%22version%22" in low
        or "欢迎老师加入本群" in s
        or "请遵守群规" in s
        or "已加入查询队列" in s
        or "查询完毕" in s
        or "[arcaea bests]" in low
        or ("查询结果" in s and "预计" in s)
    )


def _is_bare_punct_or_noise(text: str) -> bool:
    s = re.sub(r"[\s？?！!。.,，…~～]+", "", str(text or ""))
    return len(s) == 0


def _is_repetitive_group_reply(
    candidate: str,
    recent_messages: list[dict[str, Any]],
    *,
    now_ts: int | None = None,
) -> bool:
    """Block repeating or paraphrasing a question/remark Elle already sent recently in this group."""
    cand = re.sub(r"[\s？?！!。.,，~～]+", "", str(candidate or "").lower())
    if len(cand) < 3:
        return False
    bot_msgs = [
        m for m in recent_messages
        if str(m.get("sender_id") or "") == "bot"
    ][-4:]
    cand_grams = {cand[i : i + 2] for i in range(len(cand) - 1)}
    for idx, m in enumerate(bot_msgs):
        raw_prev = re.sub(r"^\[发送图片:[^\]]*\]\s*", "", str(m.get("text") or "").strip())
        prev = re.sub(r"[\s？?！!。.,，~～]+", "", raw_prev.lower())
        if not prev:
            continue
        if cand == prev or (len(cand) >= 4 and (cand in prev or prev in cand)):
            return True
        if len(prev) >= 3 and cand_grams:
            prev_grams = {prev[i : i + 2] for i in range(len(prev) - 1)}
            overlap = len(cand_grams & prev_grams) / max(1, min(len(cand_grams), len(prev_grams)))
            if overlap >= 0.55:
                return True
            msg_ts = int(m.get("ts") or 0)
            is_very_recent = (
                (now_ts is not None and msg_ts > 0 and (now_ts - msg_ts) <= 600)
                or (idx >= len(bot_msgs) - 2 and (now_ts is None or msg_ts <= 0))
            )
            if is_very_recent and len(cand) >= 5 and len(prev) >= 5:
                prefix_len = 0
                for a, b in zip(cand, prev):
                    if a != b:
                        break
                    prefix_len += 1
                if prefix_len >= 3 and overlap >= 0.35:
                    return True
                if overlap >= 0.42:
                    return True
    return False


def _mentions_elle_name(text: str) -> bool:
    return bool(_RE_ELLE_NAME_CALL.search(str(text or "")))


_GROUP_JOIN_DECIDER_SYSTEM = """你是14岁二次元少女艾莉诺尔的群聊直觉判断器。下面是她常驻QQ群里最近几分钟的聊天切片（带编号 1..N）。
请判断艾莉诺尔现在应不应该自然插一嘴：
- 群友在聊二次元、动画/日常游戏、B站整活、搞笑图、吃瓜、抽象梗、日常吐槽、或者顺着她刚才说的话接着聊、或者直接提到她的名字（艾莉诺尔/艾莉/玛丽）时，只要能顺口接一句极短反应或甩1张表情包，就可以设 `"speak": true`。
- **绝对禁止复读或盲猜图片**：如果群友只发了 `[图片]` 而记录里没有具体画面描述，不要瞎猜图片内容也不要反复追问“这是谁/右边是谁/我也想看”；如果你刚才已经在群里说过/吐槽过同一个点或问过类似的话，绝对不能换个说法再复读附和一遍（除非有人明确叫你名字或提出新问题），直接返回 `"speak": false`。
- 如果大家在认真吵架、聊她不懂的私人事务/技术作业/报错代码、或是机器人指令与查分播报，返回 `{"speak": false, "text": "", "meme_query": "", "quote_idx": 0}`。
- 若决定说话：
  * `text` 用1条（最多2条，`\n`分隔）极短大白话（总字数<=30字，鼓励3~15字自然短反应，禁括号动作、禁句尾句号、禁客套、禁主动扯音游黑话）；
  * 适合起哄/笑死/震惊/无语/斗图时，填简短中文词到 `meme_query`（甚至 `text` 留空只发表情包），否则留空 `""`；
  * 如果你接的是较前面某条具体消息（而非最后一条），把它的编号填到 `quote_idx`（否则填 `0`）。
严格输出 JSON：{"speak": true/false, "text": "...", "meme_query": "...", "quote_idx": 0}"""


def prepare_group_ambient_share(
    store: ElleStore,
    *,
    clients: ElleModelClients | None = None,
    group_scope: str,
    last_group_msg_ts: int = 0,
    last_bot_speak_ts: int = 0,
    now_ts: int | None = None,
    global_gap_sec: int | None = None,
) -> dict[str, Any] | None:
    """Plan one quiet-group ambient bubble, favoring non-image chat topics and cross-source dedup."""
    from .runtime_config import get_cfg

    ts = int(now_ts or time.time())
    if global_gap_sec is None:
        global_gap_sec = int(get_cfg("global_proactive_gap_sec", GLOBAL_PROACTIVE_GAP_SEC))
    if not group_scope or not is_awake_window(ts):
        return None
    if global_gap_sec > 0:
        last_global = max(store.latest_global_proactive_share_ts(), _latest_companion_proactive_ts())
        if last_global > 0 and 0 <= (ts - last_global) < int(global_gap_sec):
            return None
    day_start = local_day_start_ts(ts)
    day_key = datetime.fromtimestamp(ts, PARIS_TZ).strftime("%Y-%m-%d")
    ambient_today = store.count_proactive_kind_since(scope_key=group_scope, item_kind="proactive_group_ambient", since_ts=day_start)
    join_today = store.count_proactive_kind_since(scope_key=group_scope, item_kind="proactive_group_join", since_ts=day_start)
    total_cap = int(get_cfg("group_daily_cap", GROUP_TOTAL_DAILY_CAP))
    if ambient_today >= GROUP_AMBIENT_DAILY_CAP or (ambient_today + join_today) >= total_cap:
        return None

    if last_group_msg_ts > 0 and (ts - last_group_msg_ts) < GROUP_AMBIENT_SILENCE_SEC:
        return None

    last_ambient = store.latest_proactive_kind_ts(scope_key=group_scope, item_kind="proactive_group_ambient")
    if last_ambient > 0 and (ts - last_ambient) < GROUP_AMBIENT_COOLDOWN_SEC:
        return None

    last_join = store.latest_proactive_kind_ts(scope_key=group_scope, item_kind="proactive_group_join")
    recent_speak = max(int(last_bot_speak_ts or 0), last_ambient, last_join)
    if recent_speak > 0 and (ts - recent_speak) < 3600:
        return None

    ambient_images_today = store.count_proactive_images_since(scope_key=group_scope, since_ts=day_start)
    can_send_image = ambient_images_today < GROUP_AMBIENT_MAX_IMAGES
    last_kind = store.last_proactive_share_kind(scope_key=group_scope)

    if last_kind in ("proactive_gallery", "proactive_meme"):
        raw_order: tuple[str, ...] = ("surf_tucao", "thread_chat", "life_spark", "meme_share", "gallery_gem")
    elif last_kind in ("proactive_surf", "proactive_thread"):
        raw_order = ("life_spark", "surf_tucao", "thread_chat", "gallery_gem", "meme_share")
    else:
        raw_order = ("surf_tucao", "thread_chat", "life_spark", "gallery_gem", "meme_share")

    # Priority 1.5: Due deferred surf thought (saved when surfing at night or busy hours)
    for loop in store.fetch_due_deferred_thoughts(scope_key=scope_key, user_id=user_id, now_ts=ts, limit=2):
        item_key = f"deferred:{loop['id']}"
        text = _compose_proactive_text(clients, kind="surf_tucao", detail={"platform": "web", "summary_text": loop.get("summary_text", "")}, store=store, audience_hint=audience_hint, models=_PROACTIVE_TEXT_MODELS)
        return {
            "kind": "surf_tucao",
            "text": text,
            "image_path": None,
            "gallery_id": None,
            "loop_id": int(loop["id"]),
            "item_kind": "proactive_surf",
            "item_key": item_key,
            "tick_kind": "proactive_tick",
            "target_user_id": user_id,
            "record_summary": str(loop.get("summary_text") or "")[:80],
        }

    order = tuple(k for k in raw_order if can_send_image or k not in ("gallery_gem", "meme_share"))
    global_records = store.list_global_recent_proactive_records(since_ts=ts - 24 * 3600, limit=50)

    def _grp_surf_filter(ev: dict[str, Any]) -> bool:
        return not _is_globally_duplicate_topic(str(ev.get("summary_text") or ""), global_records)

    def _grp_thread_filter(th: dict[str, Any]) -> bool:
        txt = f"{th.get('title', '')} {th.get('summary_text', '')}".strip()
        return not _is_globally_duplicate_topic(txt, global_records)

    for src_kind in order:
        if src_kind == "surf_tucao":
            ev = store.pick_proactive_surf_event(
                scope_key=group_scope,
                max_age_sec=RELAXED_EVENT_AGE_SEC,
                prefer_non_x=True,
                now_ts=ts,
                enforce_global_cap=True,
                randomize=True,
                exclude_image_saves=True,
                filter_fn=_grp_surf_filter,
            )
            if ev is not None:
                ikey = f"surf:{ev['id']}"
                hint = _build_audience_context(store, user_id="", scope_key=group_scope, tier="group", item_key=ikey)
                item_url = str(ev.get("item_url") or "").strip()
                bili_url = item_url if ("bilibili.com/video/" in item_url or "b23.tv/" in item_url) else None
                detail_ev = dict(ev, _has_bili_card=bool(bili_url))
                text = _compose_proactive_text(
                    clients,
                    kind="surf_tucao",
                    detail=detail_ev,
                    store=store,
                    system_prompt=_GROUP_AMBIENT_COMPOSER_SYSTEM,
                    audience_hint=hint,
                    models=_PROACTIVE_TEXT_MODELS,
                )
                return {
                    "kind": "surf_tucao",
                    "text": text,
                    "bili_url": bili_url,
                    "image_path": None,
                    "gallery_id": None,
                    "loop_id": None,
                    "item_kind": "proactive_surf",
                    "item_key": ikey,
                    "tick_kind": "proactive_group_ambient",
                    "record_summary": f"[{ev.get('platform', '')}] {ev.get('summary_text', '')}"[:80],
                }
        elif src_kind == "thread_chat":
            th = store.pick_proactive_thread(
                scope_key=group_scope,
                user_id="",
                exclude_art_threads=True,
                max_age_sec=RELAXED_EVENT_AGE_SEC * 2,
                now_ts=ts,
                enforce_global_cap=True,
                randomize=True,
                filter_fn=_grp_thread_filter,
            )
            if th is not None:
                ikey = f"thread:{th['id']}"
                hint = _build_audience_context(store, user_id="", scope_key=group_scope, tier="group", item_key=ikey)
                text = _compose_proactive_text(
                    clients,
                    kind="thread_chat",
                    detail=th,
                    store=store,
                    system_prompt=_GROUP_AMBIENT_COMPOSER_SYSTEM,
                    audience_hint=hint,
                    models=_PROACTIVE_TEXT_MODELS,
                )
                return {
                    "kind": "thread_chat",
                    "text": text,
                    "image_path": None,
                    "gallery_id": None,
                    "loop_id": None,
                    "item_kind": "proactive_thread",
                    "item_key": ikey,
                    "tick_kind": "proactive_group_ambient",
                    "record_summary": f"{th.get('title', '')} {th.get('summary_text', '')}".strip()[:80],
                }
        elif src_kind == "daily_musing" and clients is not None:
            daily_today = store.count_proactive_kind_since(scope_key=group_scope, item_kind="proactive_daily", since_ts=day_start)
            if daily_today < 1:
                detail = _build_daily_musing_detail(store, scope_key=group_scope, user_id="", now_ts=ts, global_records=global_records)
                ikey = f"group_daily:{day_key}:{detail['angle']}"
                hint = _build_audience_context(store, user_id="", scope_key=group_scope, tier="group", item_key="")
                text = _compose_proactive_text(
                    clients,
                    kind="daily_musing",
                    detail=detail,
                    store=store,
                    system_prompt=_GROUP_AMBIENT_COMPOSER_SYSTEM,
                    audience_hint=hint,
                    models=_PROACTIVE_TEXT_MODELS,
                )
                return {
                    "kind": "daily_musing",
                    "text": text,
                    "image_path": None,
                    "gallery_id": None,
                    "loop_id": None,
                    "item_kind": "proactive_daily",
                    "item_key": ikey,
                    "tick_kind": "proactive_group_ambient",
                    "record_summary": f"[{detail['angle']}] {text.replace(chr(10), ' ')}"[:80],
                }
        elif src_kind == "life_spark":
            if store.count_proactive_kind_since(scope_key=group_scope, item_kind="proactive_life", since_ts=day_start) == 0:
                life_hint = _extract_non_art_life_hint(store, ts)
                if life_hint and not _is_globally_duplicate_topic(life_hint, global_records):
                    ikey = f"group_life:{day_key}"
                    hint = _build_audience_context(store, user_id="", scope_key=group_scope, tier="group", item_key="")
                    text = _compose_proactive_text(
                        clients,
                        kind="life_spark",
                        detail={"narrative_text": life_hint},
                        store=store,
                        system_prompt=_GROUP_AMBIENT_COMPOSER_SYSTEM,
                        audience_hint=hint,
                        models=_PROACTIVE_TEXT_MODELS,
                    )
                    return {
                        "kind": "life_spark",
                        "text": text,
                        "image_path": None,
                        "gallery_id": None,
                        "loop_id": None,
                        "item_kind": "proactive_life",
                        "item_key": ikey,
                        "tick_kind": "proactive_group_ambient",
                        "record_summary": life_hint[:80],
                    }
        elif src_kind == "gallery_gem":
            gem = store.pick_proactive_gallery_gem(
                scope_key=group_scope,
                min_score=0.72,
                max_age_sec=RELAXED_EVENT_AGE_SEC,
                now_ts=ts,
                enforce_global_cap=True,
                randomize=True,
            )
            if gem is not None:
                ikey = f"gallery:{gem['id']}"
                hint = _build_audience_context(store, user_id="", scope_key=group_scope, tier="group", item_key=ikey)
                text = _compose_proactive_text(
                    clients,
                    kind="gallery_gem",
                    detail=gem,
                    store=store,
                    system_prompt=_GROUP_AMBIENT_COMPOSER_SYSTEM,
                    audience_hint=hint,
                    models=_PROACTIVE_TEXT_MODELS,
                )
                return {
                    "kind": "gallery_gem",
                    "text": text,
                    "image_path": str(gem["file_path"]),
                    "gallery_id": int(gem["id"]),
                    "loop_id": None,
                    "item_kind": "proactive_gallery",
                    "item_key": ikey,
                    "tick_kind": "proactive_group_ambient",
                    "record_summary": f"{gem.get('author_handle', '')} {gem.get('ella_note', '')}".strip()[:80],
                }
        elif src_kind == "meme_share":
            meme = store.pick_proactive_meme(
                scope_key=group_scope,
                min_score=0.75,
                enforce_global_cap=True,
                randomize=True,
            )
            if meme is not None:
                ikey = f"meme:{meme['id']}"
                hint = _build_audience_context(store, user_id="", scope_key=group_scope, tier="group", item_key=ikey)
                text = _compose_proactive_text(
                    clients,
                    kind="meme_share",
                    detail=meme,
                    store=store,
                    system_prompt=_GROUP_AMBIENT_COMPOSER_SYSTEM,
                    audience_hint=hint,
                    models=_PROACTIVE_TEXT_MODELS,
                )
                return {
                    "kind": "meme_share",
                    "text": text,
                    "image_path": str(meme["file_path"]),
                    "gallery_id": None,
                    "loop_id": None,
                    "item_kind": "proactive_meme",
                    "item_key": ikey,
                    "tick_kind": "proactive_group_ambient",
                    "record_summary": str(meme.get("description") or "")[:80],
                }
    return None


def evaluate_and_draft_group_join(
    store: ElleStore,
    clients: ElleModelClients | None,
    *,
    group_scope: str,
    recent_messages: list[dict[str, Any]],
    last_bot_speak_ts: int = 0,
    last_eval_ts: int = 0,
    trusted_ids: frozenset[str] = frozenset(),
    now_ts: int | None = None,
) -> dict[str, Any] | None:
    """Evaluate active group chatter and draft 1-2 short bubbles (+ optional meme) if natural to chime in."""
    ts = int(now_ts or time.time())
    if clients is None or not group_scope or not is_group_awake_window(ts):
        return None

    human_recent = [
        m
        for m in recent_messages
        if str(m.get("sender_id") or "") != "bot" and not _looks_like_bot_message(str(m.get("text") or ""))
    ]
    fresh = [m for m in human_recent if (ts - int(m.get("ts") or 0)) <= 300]
    if not fresh:
        return None

    latest_human = fresh[-1]
    name_called = _mentions_elle_name(str(latest_human.get("text") or "")) and (ts - int(latest_human.get("ts") or 0)) <= 60

    day_start = local_day_start_ts(ts)
    join_today = store.count_proactive_kind_since(scope_key=group_scope, item_kind="proactive_group_join", since_ts=day_start)
    if join_today >= GROUP_JOIN_DAILY_CAP:
        return None

    last_join = store.latest_proactive_kind_ts(scope_key=group_scope, item_kind="proactive_group_join")
    last_ambient = store.latest_proactive_kind_ts(scope_key=group_scope, item_kind="proactive_group_ambient")
    recent_speak = max(int(last_bot_speak_ts or 0), last_join, last_ambient)

    # Anti-awkwardness: if last 2 bot turns in buffer had no human message between/after them, back off 15m
    recent_5m_joins = store.count_proactive_kind_since(
        scope_key=group_scope, item_kind="proactive_group_join", since_ts=ts - 300
    )
    bot_tail = [m for m in recent_messages[-4:] if str(m.get("sender_id") or "") == "bot"]
    ignored_twice = (
        len(bot_tail) >= 2
        and all(
            int(m.get("ts") or 0) >= int(latest_human.get("ts") or 0) - 5
            for m in bot_tail[-2:]
        )
    )
    if ignored_twice and not name_called and recent_speak > 0 and (ts - recent_speak) < GROUP_AWKWARD_COOLDOWN_SEC:
        return None

    # Active presence window: within 3 min of speaking, if a human sent substantive text after Elle and burst < 3
    in_active_presence = (
        recent_speak > 0
        and 12 <= (ts - recent_speak) <= GROUP_JOIN_GRACE_WINDOW_SEC
        and recent_5m_joins < GROUP_PRESENCE_MAX_BURST
        and any(
            int(m.get("ts") or 0) > recent_speak and not _is_bare_punct_or_noise(str(m.get("text") or ""))
            for m in fresh
        )
    )

    eff_debounce = (
        GROUP_NAME_CALL_COOLDOWN_SEC
        if name_called
        else (GROUP_PRESENCE_DEBOUNCE_SEC if in_active_presence else GROUP_EVAL_DEBOUNCE_SEC)
    )
    if last_eval_ts > 0 and (ts - last_eval_ts) < eff_debounce:
        return None

    from .runtime_config import get_cfg

    join_cd = int(get_cfg("group_join_cooldown_sec", GROUP_JOIN_COOLDOWN_SEC))
    eff_cooldown = (
        GROUP_NAME_CALL_COOLDOWN_SEC
        if name_called
        else (GROUP_PRESENCE_DEBOUNCE_SEC if in_active_presence else join_cd)
    )
    if recent_speak > 0 and (ts - recent_speak) < eff_cooldown:
        return None

    distinct_senders = {str(m.get("sender_id") or "") for m in fresh if str(m.get("sender_id") or "")}
    has_trusted = any(str(m.get("sender_id") or "") in trusted_ids for m in fresh)
    has_media_or_hook = any(
        m.get("has_image") or any(k in str(m.get("text") or "").lower() for k in ("b站", "bv", "笑死", "图片", "?", "？", "草"))
        for m in fresh[-4:]
    )
    if not (name_called or in_active_presence):
        if len(fresh) < 2 and not (len(fresh) >= 1 and (has_trusted or has_media_or_hook)):
            return None
        if len(distinct_senders) < 1:
            return None

    window_msgs = [
        m
        for m in recent_messages[-10:]
        if (ts - int(m.get("ts") or 0)) <= 900 and not _looks_like_bot_message(str(m.get("text") or ""))
    ]
    if not window_msgs:
        return None
    transcript = "\n".join(
        f"{idx}. {m.get('label') or m.get('sender_id')}: {str(m.get('text') or '')[:90]}"
        for idx, m in enumerate(window_msgs, start=1)
    )
    surfs = [
        e for e in store.recent_surf_events(include_nsfw_private=False, limit=12)
        if not store.is_image_save_surf_event(e)
    ][:3]
    surf_hint = "\n".join(f"- [{e.get('platform')}] {str(e.get('summary_text') or '')[:70]}" for e in surfs)
    slices = _select_proactive_voice_slices(store, limit=2, allow_paren=False)
    mode_tag = "【有人刚提到你名字】" if name_called else ("【你刚在群里说话，对方接着聊】" if in_active_presence else "【日常群聊围观】")
    prompt = f"{mode_tag}\n近期群聊记录：\n{transcript}"
    if surf_hint:
        prompt += f"\n\n你今天自己刚刷到的公共趣事（顺路碰上同话题可聊，没碰上别硬套）：\n{surf_hint}"
    if slices:
        prompt += "\n\n平时短句语感参考（禁括号、禁句尾句号）：\n" + "\n\n".join(slices)

    try:
        if hasattr(clients, "deepseek_chat"):
            res = clients.deepseek_chat(
                system=_GROUP_JOIN_DECIDER_SYSTEM,
                user=prompt,
                max_tokens=320,
                temperature=0.6,
                json_mode=True,
            )
        else:
            res = clients.gemini_generate(
                model="gemini-4-hydrogen",
                system=_GROUP_JOIN_DECIDER_SYSTEM,
                user=prompt,
                thinking_level="LOW",
                max_tokens=1024,
                temperature=0.6,
                json_mode=True,
            )
        data = _coerce_json_dict(res)
    except Exception:
        return None

    if not isinstance(data, dict) or not bool(data.get("speak")):
        return None
    cleaned = _sanitize_proactive_bubbles(str(data.get("text") or ""), force_strip_paren=True)
    if cleaned and _is_repetitive_group_reply(cleaned, recent_messages, now_ts=ts):
        return None
    meme_query = str(data.get("meme_query") or "").strip()
    image_path: str | None = None
    meme_item: dict[str, Any] | None = None
    if meme_query:
        meme_item = pick_meme_for_context(store, f"{meme_query} {cleaned}".strip())
        if meme_item and Path(str(meme_item.get("file_path") or "")).is_file():
            image_path = str(meme_item["file_path"])
    if not cleaned and not image_path:
        return None

    reply_to_msg_id = ""
    try:
        q_idx = int(data.get("quote_idx") or 0)
    except (TypeError, ValueError):
        q_idx = 0
    if 1 <= q_idx <= len(window_msgs) - 2:
        target_m = window_msgs[q_idx - 1]
        if str(target_m.get("sender_id") or "") != "bot":
            reply_to_msg_id = str(target_m.get("msg_id") or "").strip()

    return {
        "kind": "group_join",
        "text": cleaned,
        "image_path": image_path,
        "gallery_id": None,
        "loop_id": None,
        "item_kind": "proactive_group_join",
        "item_key": f"join:{ts}",
        "tick_kind": "proactive_group_join",
        "meme_id": int(meme_item["id"]) if meme_item else None,
        "reply_to_msg_id": reply_to_msg_id,
        "record_summary": cleaned[:60],
    }
