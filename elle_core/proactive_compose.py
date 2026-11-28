"""Proactive message timing, context loading, topic dedup, scoring, and text composition."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .llm import ElleModelClients
from .paths import DATA_DIR as _DEFAULT_DATA_DIR
from .retrieval import (
    _char_bigrams,
    _is_paren_heavy_slice,
    format_slice_snippet,
    has_trailing_style_paren,
    sanitize_qq_bubble_punctuation,
)
from .schema_compat import sanitize_relationship_notes
from .store import ElleStore, IdentityScope

PARIS_TZ = ZoneInfo("Europe/Paris")
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
logger = logging.getLogger(__name__)

_GROUP_AMBIENT_COMPOSER_SYSTEM = """你在替艾莉诺尔往常驻QQ群里发一条随口冒泡（1~2条短句，用 \\n 分隔，总共不超过38字）。
保持她原本的说话口吻，别用新闻播报腔或客服腔，别@单人或写“大家好”，不要主动扯音游或圈内黑话，不加引号和句尾句号，直接输出要发的话本身。"""

_PROACTIVE_MODELS = ("gemini-4-hydrogen", "gemini-3.8-flash")
_PROACTIVE_TEXT_MODELS = ("gemini-4-hydrogen", "gemini-3.8-flash")

_PERSONA_CACHE: dict[str, str] = {}

_PROACTIVE_COMPOSER_SYSTEM = """顺手给熟人发一条QQ小窗闲聊，像真人在手机上随手敲出的一句短消息。
硬性口吻规范：
1. 日常状态/碎碎念优先只发 1 句 5~14 字大白话直接说事；但如果是分享需要铺垫的段子、谐音梗或趣事，必须把前因后果/笑点说完整（可换行拆成 2 条短气泡，总字数放宽到 35 字内），绝不能为了凑短句把笑点砍成别人看不懂的半截谜语，也不要新闻播报腔。
2. 严禁句首直接叫对方昵称（绝不写「XX，…」），严禁查户口式反问（「在干嘛呢」「忙不忙」）。
3. 严禁AI作文腔比喻、脑洞命题作文、以及任何越界/低俗/冒犯性调侃。
4. 绝不主动扯音游、打歌、谱面、段位或任何音游圈内黑话，也不刻意模仿对方的私人说话口癖。
5. 自然短句参考：好困，差点在桌上睡着 / 刚刷到个挺离谱的视频 / 刚醒 / 这剧挺下饭
直接输出你要发的话本身，不要加引号、前缀或句尾句号。"""

_DAILY_MUSING_ANGLES: tuple[tuple[str, str], ...] = (
    ("music_listening", "随口提一句刚循环到或刚听完的歌/BGM（5-16字大白话，不编造打音游，不带反问）"),
    ("anime_story", "随口吐槽一句刚才刷到的老番/新番片段（大白话，不带比喻作文腔，不查户口）"),
    ("chill_mood", "贴合当下时段极简说一句真实状态（如刚睡醒/有点困/刚忙完喘口气，5-14字，绝不用比喻和「你忙不忙」反问）"),
)



def _get_data_dir() -> Path:
    """Resolve DATA_DIR dynamically so monkeypatching elle_v4.proactive.DATA_DIR works."""
    mod = sys.modules.get("elle_v4.proactive")
    if mod is not None and hasattr(mod, "DATA_DIR"):
        return getattr(mod, "DATA_DIR")
    return _DEFAULT_DATA_DIR


def is_awake_window(now_ts: int) -> bool:
    """Allow proactive messages only between configured awake hours (default 09:00–23:30 Europe/Paris)."""
    from .runtime_config import get_cfg

    dt = datetime.fromtimestamp(now_ts, PARIS_TZ)
    minutes = dt.hour * 60 + dt.minute
    start_h = int(get_cfg("proactive_awake_start_hour", 9))
    end_h = int(get_cfg("proactive_awake_end_hour", 23))
    return (start_h * 60) <= minutes < (end_h * 60 + 30)


def is_group_awake_window(now_ts: int) -> bool:
    """Allow reactive group chime-ins between awake start hour and 01:30 Europe/Paris time."""
    from .runtime_config import get_cfg

    dt = datetime.fromtimestamp(now_ts, PARIS_TZ)
    minutes = dt.hour * 60 + dt.minute
    start_h = int(get_cfg("proactive_awake_start_hour", 9))
    return minutes >= (start_h * 60) or minutes < (1 * 60 + 30)


def local_day_start_ts(now_ts: int) -> int:
    """Return Unix timestamp of 00:00:00 local Paris time for the day of now_ts."""
    dt = datetime.fromtimestamp(now_ts, PARIS_TZ)
    midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(midnight.timestamp())


def _latest_companion_proactive_ts(data_dir: Path | None = None) -> int:
    """Read-only probe of Companion's latest *delivered* proactive timestamp.

    Prefer ``background_deliveries.delivered_at`` (actual platform delivery) over
    ``proactive_contacts.created_at`` (candidate creation), which may include drafts
    that never reached the user. Falls back to the contact timestamp when the
    delivery table is unavailable.
    """
    base = (data_dir or _get_data_dir()) / "plugin_data" / "astrbot_plugin_private_companion" / "installations"
    if not base.exists():
        return 0

    def _parse_iso(raw: Any) -> int:
        try:
            return int(datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp())
        except Exception:
            return 0

    latest = 0
    for db_path in base.glob("*/runtime/companion-v2.sqlite3"):
        if not db_path.is_file():
            continue
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.5)
            try:
                row = conn.execute(
                    """
                    SELECT delivered_at FROM background_deliveries
                    WHERE owner = 'proactive.contact'
                      AND state = 'delivered'
                      AND delivered_at IS NOT NULL
                      AND delivered_at != ''
                    ORDER BY rowid DESC LIMIT 1
                    """
                ).fetchone()
                if row and row[0]:
                    delivered_ts = _parse_iso(row[0])
                    if delivered_ts > 0:
                        latest = max(latest, delivered_ts)
                        continue
                row = conn.execute(
                    "SELECT created_at FROM proactive_contacts ORDER BY rowid DESC LIMIT 1"
                ).fetchone()
            finally:
                conn.close()
            if row and row[0]:
                latest = max(latest, _parse_iso(row[0]))
        except Exception as exc:
            logger.debug("[Proactive] Companion arbitration probe skipped: %s", exc)
            continue
    return latest


def _load_elle_persona_prompt(data_db_path: Path | None = None) -> str:
    """Load Elle's main persona prompt from AstrBot data_v4.db (cached per path)."""
    db_path = data_db_path or (_get_data_dir() / "data_v4.db")
    cache_key = str(db_path)
    if cache_key in _PERSONA_CACHE:
        return _PERSONA_CACHE[cache_key]
    if not db_path.exists():
        return ""
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.0)
        try:
            row = conn.execute(
                "SELECT system_prompt FROM personas WHERE persona_id = ? LIMIT 1",
                ("艾莉诺尔",),
            ).fetchone()
            prompt = str(row[0] or "").strip() if row else ""
        finally:
            conn.close()
    except Exception:
        prompt = ""
    _PERSONA_CACHE[cache_key] = prompt
    return prompt


def _load_recent_conversation_turns(
    scope_key: str,
    *,
    limit: int = 6,
    data_db_path: Path | None = None,
) -> list[str]:
    """Read the last ``limit`` conversation turns for ``scope_key`` from data_v4.db."""
    if not scope_key:
        return []
    db_path = data_db_path or (_get_data_dir() / "data_v4.db")
    if not db_path.exists():
        return []
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.0)
        try:
            row = conn.execute(
                "SELECT content FROM conversations WHERE user_id = ? ORDER BY updated_at DESC LIMIT 1",
                (scope_key,),
            ).fetchone()
        finally:
            conn.close()
        if not row or not row[0]:
            return []
        raw_items = json.loads(row[0])
        if not isinstance(raw_items, list):
            return []
        turns: list[str] = []
        target = max(1, limit)
        for item in raw_items[-(target * 2) :]:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip().lower()
            content = item.get("content")
            if isinstance(content, list):
                parts = [
                    str(part.get("text") or "").strip()
                    for part in content
                    if isinstance(part, dict) and part.get("type") == "text"
                ]
                text = " ".join(p for p in parts if p)
            else:
                text = str(content or "").strip()
            text = re.sub(r"\{'type':\s*'think'[^}]*\}", "", text)
            text = re.sub(r"\s+", " ", text).strip()
            if not text or role not in ("user", "assistant"):
                continue
            if role == "user" and (text.startswith("[主动发起对话") or text == "[proactive_event]"):
                continue
            label = "对方" if role == "user" else "你"
            turns.append(f"{label}: {text[:100]}")
        return turns[-target:]
    except Exception:
        return []


_TRAILING_DANGLING_CONNECTORS = ("的", "把", "被", "给", "向", "从", "但", "却", "而", "且", "或", "跟", "和", "与", "，", "、", "：", "；")


def _looks_like_truncated_sentence(text: str) -> bool:
    """Return True when generated proactive text clearly stops mid-sentence."""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    if not lines:
        return True
    last_line = lines[-1]
    if last_line.endswith(("（", "(")):
        return False
    if len(last_line) >= 10 and last_line[-1] in _TRAILING_DANGLING_CONNECTORS:
        return True
    return last_line.endswith(("，", "、", "：", "；"))


def _select_proactive_voice_slices(
    store: ElleStore | None,
    *,
    limit: int = 2,
    allow_paren: bool = True,
) -> list[str]:
    """Pull up to ``limit`` diverse QQ cadence slices to ground proactive tone."""
    if store is None:
        return []
    snippets: list[str] = []
    seen_sources: set[str] = set()
    paren_count = 0
    rows = store.list_voice_slices(limit=120)
    # Prefer real QQ dialogue corpora over Bilibili/Tieba comment slices for natural texting cadence
    source_rank = {
        "qq_private": 0,
        "group_observe": 1,
        "qq_corpus": 2,
        "private_observe": 3,
        "surf_cn": 8,
        "surf_tieba": 9,
    }
    qq_rows = [r for r in rows if str(r.get("source") or "") not in ("surf_cn", "surf_tieba")]
    pool = qq_rows if len(qq_rows) >= limit else rows
    ordered = sorted(
        pool,
        key=lambda r: (
            source_rank.get(str(r.get("source") or ""), 5),
            int(r.get("used_count", 0)),
            -float(r.get("quality_score", 0.8)),
        ),
    )
    for pass_idx in (0, 1):
        for row in ordered:
            src = str(row.get("source") or "")
            if pass_idx == 0 and src in seen_sources:
                continue
            snippet = format_slice_snippet(row)
            if not snippet:
                continue
            is_paren = _is_paren_heavy_slice(row) or has_trailing_style_paren(snippet)
            if is_paren:
                if not allow_paren or paren_count >= 1:
                    continue
                paren_count += 1
            if snippet in snippets:
                continue
            snippets.append(snippet)
            if src:
                seen_sources.add(src)
            if len(snippets) >= limit:
                return snippets
    return snippets


_RE_PROACTIVE_PLACEHOLDER = re.compile(r"\[(?:表情包|图片|语音|视频|meme:[^\]]+)\]", re.IGNORECASE)


def _sanitize_proactive_bubbles(
    text: str,
    *,
    max_lines: int = 2,
    force_strip_paren: bool = False,
) -> str:
    """Clean per-bubble punctuation, strip literal [表情包]/[meme:] tags, and cap to 1-2 short bubbles."""
    normalized = _RE_PROACTIVE_PLACEHOLDER.sub("", str(text or "")).replace("\r\n", "\n")
    lines = [line.strip() for line in normalized.splitlines() if line.strip()][:max_lines]
    cleaned: list[str] = []
    for line in lines:
        item = sanitize_qq_bubble_punctuation(line, force_strip_paren=force_strip_paren).strip()
        if item:
            cleaned.append(item)
    return "\n".join(cleaned)


def _coerce_json_dict(raw: Any) -> dict[str, Any]:
    """Normalize dict (real ElleModelClients.gemini_generate) or SimpleNamespace(text=...) mocks."""
    if isinstance(raw, dict):
        return raw
    txt = getattr(raw, "text", None)
    if txt is None and isinstance(raw, str):
        txt = raw
    if isinstance(txt, str) and txt.strip():
        try:
            parsed = json.loads(txt)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _time_period_label(now_ts: int) -> tuple[str, str]:
    dt = datetime.fromtimestamp(now_ts, PARIS_TZ)
    hour = dt.hour
    if hour < 11:
        period = "上午"
    elif hour < 14:
        period = "中午"
    elif hour < 18:
        period = "下午"
    elif hour < 21:
        period = "晚上"
    else:
        period = "夜里"
    day_kind = "周末" if dt.weekday() >= 5 else "工作日"
    return period, day_kind


def _extract_non_art_life_hint(store: ElleStore, now_ts: int) -> str:
    day_key = datetime.fromtimestamp(now_ts, PARIS_TZ).strftime("%Y-%m-%d")
    ep = store.get_life_episode(day_key)
    raw = str((ep or {}).get("narrative_text") or "").strip()
    if not raw:
        return ""
    clauses = [c.strip() for c in raw.replace("。", "；").split("；") if c.strip()]
    clean = [
        c for c in clauses
        if not any(tok in c for tok in ("存图", "存了@", "存下@", "在X狂刷插画", "看图"))
    ]
    return "；".join(clean)[:90]


def _build_relationship_chat_detail(
    store: ElleStore,
    *,
    user_id: str,
    scope_key: str,
    now_ts: int,
) -> dict[str, Any] | None:
    rel = store.get_relationship_snapshot(user_id, now_ts=now_ts, auto_create=False) or {}
    likes = [str(x).strip() for x in (rel.get("likes") or []) if str(x).strip()][:4]
    notes = sanitize_relationship_notes(rel.get("notes") or [])[:4]
    memes = [str(x).strip() for x in (rel.get("shared_memes") or []) if str(x).strip()][:4]
    recent_obs = store.list_recent_scope_observations(scope_key=scope_key, limit=5)
    recent_turns = _load_recent_conversation_turns(scope_key, limit=6)
    loops = [
        str(lp.get("summary_text") or "").strip()
        for lp in store.fetch_open_loops(scope_key=scope_key, user_id=user_id, limit=4, now_ts=now_ts)
        if str(lp.get("loop_kind") or "") != "surf_followup" and str(lp.get("summary_text") or "").strip()
    ]
    if not (recent_obs or loops or recent_turns):
        return None
    return {
        "notes": notes,
        "shared_memes": memes,
        "recent_chats": recent_obs,
        "recent_turns": recent_turns,
        "open_loops": loops[:2],
        "emotional_residue": (rel.get("emotional_residue") or {}).get("label", ""),
        "recent_proactives": store.list_recent_proactive_texts(scope_key=scope_key, user_id=user_id, limit=4),
    }


_RE_QUOTED_TITLE = re.compile(r"《([^《》]{2,24})》")
_RE_AT_HANDLE = re.compile(r"@[A-Za-z0-9_]{2,30}")
_RE_ALNUM_TOKEN = re.compile(r"(?:\d+级|[a-z][a-z0-9_]{2,18})", re.IGNORECASE)
_STOP_ALNUM_TOKENS = frozenset({"bilibili", "twitter", "http", "https", "com", "video", "status", "proactive", "elle"})


def _extract_topic_entities(text: str) -> set[str]:
    """Extract distinctive topic anchors (titles, handles, level/game tokens) for cross-source dedup."""
    raw = str(text or "")
    entities: set[str] = set()
    for m in _RE_QUOTED_TITLE.findall(raw):
        clean = m.strip().lower()
        if clean:
            entities.add(f"title:{clean}")
    for m in _RE_AT_HANDLE.findall(raw):
        entities.add(f"handle:{m.lower()}")
    for m in _RE_ALNUM_TOKEN.findall(raw):
        low = m.lower()
        if low not in _STOP_ALNUM_TOKENS:
            entities.add(f"tok:{low}")
    return entities


def _is_globally_duplicate_topic(
    candidate_text: str,
    global_records: list[dict[str, Any]],
) -> bool:
    """Return True if ``candidate_text`` shares a distinctive entity or high bigram overlap with recent global shares."""
    cand = str(candidate_text or "").strip()
    if not cand or not global_records:
        return False
    cand_entities = _extract_topic_entities(cand)
    cand_grams = _char_bigrams(cand)
    for rec in global_records:
        ref = " ".join(
            part for part in (str(rec.get("text") or ""), str(rec.get("content") or "")) if part
        ).strip()
        if not ref:
            continue
        if cand_entities and (cand_entities & _extract_topic_entities(ref)):
            return True
        if cand_grams:
            ref_grams = _char_bigrams(ref)
            if ref_grams:
                inter = len(cand_grams & ref_grams)
                sim = inter / ((len(cand_grams) * len(ref_grams)) ** 0.5)
                if sim >= 0.24:
                    return True
    return False


def _is_recent_global_daily_angle(
    angle_key: str,
    global_records: list[dict[str, Any]],
    *,
    now_ts: int,
    window_sec: int = 6 * 3600,
) -> bool:
    cutoff = now_ts - window_sec
    needle = f":{angle_key}"
    for rec in global_records:
        if int(rec.get("shared_at") or 0) < cutoff:
            continue
        ikey = str(rec.get("item_key") or "")
        if needle in ikey and ("daily:" in ikey or "group_daily:" in ikey):
            return True
    return False


_INTEREST_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("apple", "iphone", "ipad", "mac", "macbook", "ios", "果子", "苹果"),
    ("音游", "arcaea", "phigros", "maimai", "舞萌", "手元", "谱面", "搓玻璃"),
    ("lol", "lpl", "blg", "tes", "t1", "英雄联盟", "世界赛", "夺冠"),
    ("二游", "绝区零", "原神", "崩铁", "鸣潮", "抽卡", "妄想天使"),
    ("二次元", "番剧", "新番", "老番", "动画", "插画", "画师", "漫"),
    ("电脑", "显卡", "配置", "装机", "红米", "小米", "显示器"),
)


def _recipient_interest_keywords(
    store: ElleStore,
    *,
    user_id: str,
    scope_key: str,
) -> list[str]:
    kws: list[str] = []
    if scope_key:
        for turn in _load_recent_conversation_turns(scope_key, limit=6):
            txt = turn.split(":", 1)[1].strip() if ":" in turn else turn
            if txt:
                kws.append(txt)
        kws.extend(store.list_recent_scope_observations(scope_key=scope_key, limit=4))
    if user_id:
        rel = store.get_relationship_snapshot(user_id, auto_create=False) or {}
        kws.extend(str(x).strip() for x in (rel.get("likes") or []) if str(x).strip())
        kws.extend(str(x).strip() for x in (rel.get("shared_memes") or []) if str(x).strip())
    return [k for k in kws if k]


def _score_candidate_for_recipient(candidate_text: str, interest_keywords: list[str]) -> float:
    if not candidate_text or not interest_keywords:
        return 0.0
    c_grams = _char_bigrams(candidate_text)
    if not c_grams:
        return 0.0
    best = 0.0
    c_low = candidate_text.lower()
    for kw in interest_keywords:
        k_low = kw.lower()
        if len(k_low) >= 2 and k_low in c_low:
            best = max(best, 1.0)
            continue
        for group in _INTEREST_SYNONYM_GROUPS:
            if any(tok in k_low for tok in group) and any(tok in c_low for tok in group):
                best = max(best, 0.85)
        k_grams = _char_bigrams(kw)
        if k_grams:
            inter = len(c_grams & k_grams)
            if inter:
                best = max(best, min(0.8, inter / ((len(c_grams) * len(k_grams)) ** 0.5)))
    return best


def _build_daily_musing_detail(
    store: ElleStore,
    *,
    scope_key: str,
    user_id: str = "",
    now_ts: int,
    global_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    period, day_kind = _time_period_label(now_ts)
    daily_idx = store.count_proactive_kind_since(
        scope_key=scope_key,
        item_kind="proactive_daily",
        since_ts=local_day_start_ts(now_ts),
    )
    seed = sum(ord(ch) for ch in scope_key) + (now_ts // 3600) + daily_idx
    n_angles = len(_DAILY_MUSING_ANGLES)
    chosen = _DAILY_MUSING_ANGLES[seed % n_angles]
    recs = global_records or []
    for offset in range(n_angles):
        cand = _DAILY_MUSING_ANGLES[(seed + offset) % n_angles]
        if not _is_recent_global_daily_angle(cand[0], recs, now_ts=now_ts):
            chosen = cand
            break
    angle_key, angle_desc = chosen
    return {
        "time_label": period,
        "day_kind": day_kind,
        "angle": angle_key,
        "angle_desc": angle_desc,
        "life_hint": "",
        "recent_turns": _load_recent_conversation_turns(scope_key, limit=6),
        "recent_proactives": store.list_recent_proactive_texts(scope_key=scope_key, user_id=user_id, limit=4),
    }


def _fallback_proactive_text(*, kind: str, detail: dict[str, Any]) -> str:
    if kind == "surf_followup":
        raw = str(detail.get("summary_text") or "").strip().rstrip("，。、 ")
        if raw.startswith("刚去") or raw.startswith("刚看"):
            return f"{raw[:36]}\n还挺有意思"
        return f"刚把你发那个看完了\n{raw[:32]}" if raw else "刚把你发那个看完了"
    if kind == "surf_tucao":
        plat = str(detail.get("platform") or "").strip().lower()
        prefix = "刚在B站刷到个视频" if plat == "bilibili" else "刚网上刷到个事"
        raw = str(detail.get("summary_text") or "").strip().rstrip("，。、 ")
        return f"{prefix}\n{raw[:64]}" if raw else prefix
    if kind == "thread_chat":
        raw = str(detail.get("summary_text") or detail.get("title") or "").strip().rstrip("，。、 ")
        return raw[:36] if raw else "突然想到前阵子那个事"
    if kind == "relationship_chat":
        likes = [
            str(x).strip()
            for x in (detail.get("likes") or [])
            if str(x).strip() and not any(tok in str(x) for tok in ("图", "画", "发图"))
        ]
        if likes:
            return f"刚才忽然想到 {likes[0]} 那茬\n还挺乐的"
        return "突然想起之前跟你聊的那茬"
    if kind == "daily_musing":
        return "这会儿有点发呆摸鱼"
    if kind == "meme_share":
        desc = str(detail.get("description") or "").strip().rstrip("，。、 ")
        return f"刚翻到张很好笑的图\n{desc[:22]}" if desc else "甩张刚翻到的沙雕图"
    if kind == "life_spark":
        raw = str(detail.get("summary_text") or detail.get("narrative_text") or "").strip().rstrip("，。、 ")
        return raw[:38] if raw else "今天闲着逛了会网页"
    author = str(detail.get("author_handle") or "").strip()
    note = str(detail.get("ella_note") or "").strip()
    if author and note:
        return f"刚刷X顺手存了张 {author} 的图\n{note[:24]}"
    if author:
        return f"刚在X刷到 {author} 这张挺好看\n丢给你看看"
    return "刚在X存到一张挺好看的图\n丢给你看看"


def _build_audience_context(
    store: ElleStore,
    *,
    user_id: str,
    scope_key: str,
    tier: str,
    item_key: str = "",
) -> str:
    """Build per-recipient tone & anti-duplicate angle hint so shared items don't sound copy-pasted."""
    parts: list[str] = []
    if ":GroupMessage:" in scope_key:
        parts.append("对象是QQ常驻群聊，语气活泼群友感、不@单人、禁私聊称呼或私人回忆")
    else:
        base = (
            "对方是你的监护人，也是最亲近的人，语气随和熟络"
            if tier == "owner"
            else ("对方是关系很好的熟友，聊天随意有趣、可以带点日常熟人梗" if tier == "close_friend" else "对方是近期私聊过的熟友，自然轻快搭一句、不粘人")
        )
        parts.append(base)
        rel = store.get_relationship_snapshot(user_id, auto_create=False) if user_id else {}
        likes = [str(x).strip() for x in (rel.get("likes") or []) if str(x).strip()][:3]
        notes = sanitize_relationship_notes(rel.get("notes") or [])[:2]
        if likes:
            parts.append(f"对方平时爱好/关注点：{'、'.join(likes)}")
        if notes:
            parts.append(f"相处小特点：{'；'.join(notes)}")
    if item_key:
        _ = item_key  # Single-recipient global cap enforced at selection time
    return "\n".join(parts)


def _compose_proactive_text(
    clients: ElleModelClients | None,
    *,
    kind: str,
    detail: dict[str, Any],
    store: ElleStore | None = None,
    system_prompt: str = _PROACTIVE_COMPOSER_SYSTEM,
    audience_hint: str = "",
    models: tuple[str, ...] = _PROACTIVE_MODELS,
) -> str:
    fallback = _sanitize_proactive_bubbles(_fallback_proactive_text(kind=kind, detail=detail))
    if clients is None:
        return fallback

    if kind == "surf_followup":
        event_block = f"事件类型：刚看完对方之前提到的内容\n真实摘要：{detail.get('summary_text', '')}"
    elif kind == "surf_tucao":
        plat = str(detail.get("platform") or "web").strip().lower()
        plat_label = "B站" if plat == "bilibili" else plat
        if detail.get("_has_bili_card"):
            event_block = (
                f"你刚给对方甩了一个B站视频小程序卡片（内容摘要：{detail.get('summary_text', '')}）。\n"
                "顺手在下面补 1~2 句真人的感想或吐槽即可，不用重复念标题。"
            )
        else:
            event_block = (
                f"你刚在 {plat_label} 看到这件事：{detail.get('summary_text', '')}\n"
                "顺嘴用大白话跟熟人分享，一定要把前因后果或梗的笑点/原话（比如谐音、反转）交代清楚让人一眼看懂，"
                "不要为了压字数把铺垫砍掉变成谜语；可以换行拆成 2 个短气泡先说梗再吐槽。"
            )
    elif kind == "thread_chat":
        event_block = (
            f"事件类型：最近一直有在惦记/围观的话题，想顺嘴找对方聊两句（纯文字闲聊，不发图，把前因后果顺嘴交代清楚让人听得懂，别只甩半截谜语）\n"
            f"话题：{detail.get('title', '')}\n"
            f"详细背景：{detail.get('summary_text', '')}"
        )
    elif kind == "relationship_chat":
        ctx_parts = []
        if detail.get("shared_memes"):
            ctx_parts.append(f"你们俩互相懂的梗：{'、'.join(detail['shared_memes'])}")
        if detail.get("notes"):
            ctx_parts.append(f"相处记事：{'；'.join(detail['notes'])}")
        if detail.get("recent_turns"):
            ctx_parts.append("你们最近几句真实私聊记录（延续这里的语气和话题）：\n" + "\n".join(detail["recent_turns"]))
        if detail.get("recent_chats"):
            ctx_parts.append("最近几次对方/私聊提到过：\n- " + "\n- ".join(detail["recent_chats"]))
        if detail.get("open_loops"):
            ctx_parts.append("之前聊到一半的话题：" + "；".join(detail["open_loops"]))
        if detail.get("recent_proactives"):
            ctx_parts.append("避重复（你最近已经主动发过）：" + " | ".join(x.replace("\n", " ")[:30] for x in detail["recent_proactives"]))
        event_block = (
            "事件类型：不是发图！是基于你们的交情和聊天记忆，挑里面最自然的一点主动找对方搭话（可以顺嘴接梗、接上回话题、或者聊个小感想，不要查户口式追问；严禁拿对方隐私、生理或低俗冒犯词开玩笑，保持正常熟人闲聊分寸）\n"
            + "\n".join(ctx_parts)
        )
    elif kind == "daily_musing":
        musing_lines = [
            f"当前时段：{detail.get('day_kind', '')} {detail.get('time_label', '')}",
            f"本次聊天切入方向：{detail.get('angle_desc', '')}",
        ]
        if detail.get("recent_turns"):
            musing_lines.append("你们最近聊过的内容（仅用于衔接话题和避重，保持艾莉诺尔自己的说话风格，不要刻意模仿对方语气）：\n" + "\n".join(detail["recent_turns"]))
        if detail.get("life_hint"):
            musing_lines.append(f"今天非看图类的生活参考：{detail['life_hint']}")
        if detail.get("recent_proactives"):
            musing_lines.append("避重复（绝对别和以下刚发过的话撞车）：" + " | ".join(x.replace("\n", " ")[:30] for x in detail["recent_proactives"]))
        event_block = (
            "事件类型：纯文字日常冒泡/碎碎念（不发图、不提在X刷图）。像14岁熟人少女闲着想到啥随口发一句\n"
            + "\n".join(musing_lines)
        )
    elif kind == "meme_share":
        event_block = (
            f"事件类型：你主动甩一张网上翻到的搞笑/可爱表情包给对方开话头（注意：对方此时根本还没说话！严禁脑补或假装对方刚刚摸了你、戳了你或对你做了某个动作，也绝不要输出「[表情包]」「[图片]」等字样）\n"
            f"图片内容：{detail.get('description', '')}（情绪：{detail.get('category', '')}）"
        )
    elif kind == "life_spark":
        event_block = f"事件类型：日常小碎片随口一提（重点聊逛到的趣事/状态，少提刷图）\n真实近况摘要：{detail.get('narrative_text') or detail.get('summary_text', '')}"
    else:
        event_block = (
            f"事件类型：刚在X逛到并存了一张高分常规图\n"
            f"画师：{detail.get('author_handle', '')}\n"
            f"分类：{detail.get('category', '')}\n"
            f"存图笔记：{detail.get('ella_note', '')}"
        )
    if audience_hint:
        event_block = f"对象关系说明：{audience_hint}\n{event_block}"
    is_group_ambient = system_prompt == _GROUP_AMBIENT_COMPOSER_SYSTEM
    if store is not None:
        comp_state = store.read_companion_role_state()
        if comp_state:
            s_bits = [comp_state.get("busy") or "", comp_state.get("mood_desc") or ""]
            cycle_val = str(comp_state.get("cycle") or "").strip()
            cycle_phase = str(comp_state.get("cycle_phase") or "").strip().lower()
            cycle_cramps = bool(comp_state.get("cycle_cramps"))
            if not is_group_ambient:
                if cycle_cramps:
                    s_bits.append("今天有点轻微痛经、肚子闷闷的（最多像普通女生随口提一句犯懒，绝不卖惨）")
                elif cycle_phase in ("menstrual", "pms", "pre_ovulation", "ovulation") and cycle_val:
                    s_bits.append(cycle_val)
            s_line = "，".join(b for b in s_bits if b)
            if s_line:
                event_block = f"此刻真实状态（Companion 同步）：{s_line}\n{event_block}"
        try:
            from .world_pulse import get_effective_mood_palette

            mp = get_effective_mood_palette(store)
            if isinstance(mp, dict) and str(mp.get("summary_zh") or "").strip():
                event_block = f"多维心境底色：{mp['summary_zh']}\n{event_block}"
        except Exception:
            pass

    recent_proactives = detail.get("recent_proactives") or []
    allow_paren = (not is_group_ambient) and (not any("（" in str(x) or "(" in str(x) for x in recent_proactives[:2]))
    slices = _select_proactive_voice_slices(store, limit=2, allow_paren=allow_paren)
    if slices:
        slices_text = "\n\n".join(slices)
        if allow_paren:
            from .retrieval import PAREN_STYLE_CUE

            paren_hint = f"括号用法：{PAREN_STYLE_CUE}"
        else:
            paren_hint = "本次禁加括号"
        prompt = f"{event_block}\n\n日常口吻参考（只学短句语感，禁抄原话；{paren_hint}）：\n{slices_text}"
    else:
        prompt = event_block

    effective_system = system_prompt
    if system_prompt == _PROACTIVE_COMPOSER_SYSTEM:
        persona = _load_elle_persona_prompt()
        if persona:
            effective_system = f"{persona}\n\n---\n\n{system_prompt}"

    for model_name in models:
        try:
            res = clients.gemini_generate(
                model=model_name,
                system=effective_system,
                user=prompt,
                thinking_level="LOW",
                max_tokens=1024,
                temperature=0.65 if kind in ("relationship_chat", "daily_musing", "thread_chat") else 0.55,
                json_mode=False,
            )
            data = _coerce_json_dict(res)
            raw_out = str(data.get("text") or "").strip() if data else str(getattr(res, "text", res) or "").strip()
            cleaned = _sanitize_proactive_bubbles(
                raw_out,
                force_strip_paren=not allow_paren,
            )
            char_len = len(cleaned.replace("\n", ""))
            if not cleaned:
                logger.warning("[Proactive] model=%s kind=%s rejected: empty_after_sanitize", model_name, kind)
                continue
            if char_len > 65:
                logger.warning("[Proactive] model=%s kind=%s rejected: too_long (%d chars)", model_name, kind, char_len)
                continue
            if _looks_like_truncated_sentence(cleaned):
                logger.warning("[Proactive] model=%s kind=%s rejected: truncated (%s)", model_name, kind, cleaned[:30])
                continue
            return cleaned
        except Exception as exc:
            logger.warning("[Proactive] model=%s kind=%s failed: %s: %s", model_name, kind, type(exc).__name__, exc)
            continue
    return fallback
