"""Real-world physical anchor for Elle V4: Paris 4e live weather with local TTL cache."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from .paths import PLUGIN_DATA_DIR

PARIS_TZ = ZoneInfo("Europe/Paris")
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
PARIS_LAT = 48.854
PARIS_LON = 2.357
_CACHE_TTL_SEC = 4 * 3600

_WMO_WEATHER_ZH: dict[int, str] = {
    0: "晴天",
    1: "大部晴朗",
    2: "多云",
    3: "阴天",
    45: "有雾",
    48: "冻雾",
    51: "毛毛雨",
    53: "小雨",
    55: "中雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    80: "阵雨",
    81: "阵雨",
    82: "强阵雨",
    95: "雷阵雨",
}


def _describe_wmo(code: Any) -> str:
    try:
        c = int(code)
    except Exception:
        return "多云"
    return _WMO_WEATHER_ZH.get(c, "阴天" if c >= 4 else "晴朗")


def get_paris_weather(
    *,
    cache_path: Path | None = None,
    now_ts: int | None = None,
    timeout_sec: float = 3.0,
) -> dict[str, Any] | None:
    """Return cached or fresh Paris 4e weather dict ({temp_c, condition, summary, fetched_at})."""
    ts = int(now_ts or time.time())
    cpath = cache_path or (PLUGIN_DATA_DIR / "paris_weather_cache.json")
    if cpath.is_file():
        try:
            cached = json.loads(cpath.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and (ts - int(cached.get("fetched_at") or 0)) < _CACHE_TTL_SEC:
                return cached
        except Exception:
            pass

    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={PARIS_LAT}&longitude={PARIS_LON}"
        "&current=temperature_2m,weather_code&timezone=Europe%2FParis"
    )
    try:
        with httpx.Client(timeout=timeout_sec) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()
        cur = data.get("current") if isinstance(data, dict) else None
        if not isinstance(cur, dict) or cur.get("temperature_2m") is None:
            return None
        temp_c = round(float(cur["temperature_2m"]))
        cond = _describe_wmo(cur.get("weather_code"))
        out = {
            "temp_c": temp_c,
            "condition": cond,
            "summary": f"巴黎今天{cond} {temp_c}°C",
            "fetched_at": ts,
        }
        try:
            cpath.parent.mkdir(parents=True, exist_ok=True)
            cpath.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        return out
    except Exception:
        # Stale cache fallback if network is temporarily unavailable
        if cpath.is_file():
            try:
                cached = json.loads(cpath.read_text(encoding="utf-8"))
                if isinstance(cached, dict) and cached.get("summary"):
                    return cached
            except Exception:
                pass
        return None


def paris_now(now_ts: int | None = None) -> datetime:
    """Return current datetime in Europe/Paris (Elle lives on Paris schedule)."""
    return datetime.fromtimestamp(int(now_ts or time.time()), PARIS_TZ)


def get_paris_life_context(now_ts: int | None = None) -> dict[str, Any]:
    """Return lightweight real-world Paris school/seasonal rhythm hints (weekday, daylight, holidays)."""
    ts = int(now_ts or time.time())
    dt_paris = datetime.fromtimestamp(ts, PARIS_TZ)
    wd = dt_paris.weekday()  # 0=Mon .. 6=Sun
    month = dt_paris.month
    day = dt_paris.day
    hour = dt_paris.hour

    is_weekend = wd >= 5
    is_wed_pm = wd == 2 and hour >= 12

    if wd == 0:
        wd_zh, wd_fr = "周一略有点困，刚收心", "lundi un peu lent après le week-end"
    elif is_wed_pm:
        wd_zh, wd_fr = "周三下午半天课，放学早比较轻松", "mercredi après-midi libre, ambiance détendue"
    elif wd == 4 and hour >= 15:
        wd_zh, wd_fr = "周五放学了，准备迎接周末", "vendredi soir, enfin le week-end"
    elif is_weekend:
        wd_zh, wd_fr = "周末慢节奏，可以睡懒觉和慢慢刷图", "week-end tranquille à la maison"
    else:
        wd_zh, wd_fr = "普通上学日，放学后窝窗边听歌刷手机", "jour d'école ordinaire, calme après les cours"

    if month in (11, 12, 1, 2):
        season_zh = "巴黎冬日天黑得早，下午五点左右街灯就亮了"
        season_fr = "les jours d'hiver à Paris tombent vite dès 17h"
    elif month in (3, 4, 5):
        season_zh = "巴黎春天白天渐长，微风带点凉意"
        season_fr = "air de printemps à Paris, les soirées s'allongent"
    elif month in (6, 7, 8):
        season_zh = "巴黎夏天傍晚九点天还亮着，晚风舒服"
        season_fr = "longues soirées d'été à Paris, encore clair vers 21h"
    else:
        season_zh = "巴黎秋意渐浓，落叶和凉风挺适合窝室内"
        season_fr = "début d'automne à Paris, feuilles et air frais"

    holiday_zh = ""
    holiday_fr = ""
    if (month == 10 and day >= 19) or (month == 11 and day <= 3):
        holiday_zh, holiday_fr = "法国万圣节秋假（Toussaint）期间", "vacances de la Toussaint"
    elif (month == 12 and day >= 20) or (month == 1 and day <= 4):
        holiday_zh, holiday_fr = "圣诞与新年假期（Noël）", "vacances de Noël"
    elif month in (7, 8):
        holiday_zh, holiday_fr = "暑假中，作息比较随性", "grandes vacances d'été"

    zh_parts = [wd_zh, season_zh] + ([holiday_zh] if holiday_zh else [])
    fr_parts = [wd_fr, season_fr] + ([holiday_fr] if holiday_fr else [])
    return {
        "weekday": wd,
        "is_weekend": is_weekend,
        "is_wednesday_afternoon": is_wed_pm,
        "weekday_hint_zh": wd_zh,
        "season_light_zh": season_zh,
        "holiday_hint_zh": holiday_zh,
        "summary_zh": "；".join(zh_parts),
        "summary_fr": " ; ".join(fr_parts),
    }


def get_cycle_behavior_profile(store: Any) -> dict[str, Any]:
    """Return subtle behavioral modulation derived from Companion's structured cycle state."""
    comp = store.read_companion_role_state() if hasattr(store, "read_companion_role_state") else None
    if not isinstance(comp, dict):
        return {
            "phase": "",
            "discomfort": False,
            "cramps": False,
            "post_skip_prob": 0.20,
            "low_energy_threshold": 25,
        }
    phase = str(comp.get("cycle_phase") or "").strip().lower()
    discomfort = bool(comp.get("cycle_discomfort"))
    cramps = bool(comp.get("cycle_cramps"))
    if cramps:
        return {
            "phase": phase,
            "discomfort": True,
            "cramps": True,
            "post_skip_prob": 0.40,
            "low_energy_threshold": 32,
        }
    if phase in ("menstrual", "pms") and discomfort:
        return {
            "phase": phase,
            "discomfort": True,
            "cramps": False,
            "post_skip_prob": 0.35,
            "low_energy_threshold": 30,
        }
    if phase in ("pre_ovulation", "ovulation"):
        return {
            "phase": phase,
            "discomfort": False,
            "cramps": False,
            "post_skip_prob": 0.10,
            "low_energy_threshold": 22,
        }
    return {
        "phase": phase,
        "discomfort": discomfort,
        "cramps": False,
        "post_skip_prob": 0.20,
        "low_energy_threshold": 25,
    }


def should_run_life_activity(
    store: Any,
    *,
    kind: str = "social",
    now_ts: int | None = None,
) -> dict[str, Any]:
    """Energy- and Paris-clock-driven gate for autonomous life/creative actions."""
    ts = int(now_ts or time.time())
    dt = paris_now(ts)
    hour = dt.hour
    comp_state = store.read_companion_role_state() if hasattr(store, "read_companion_role_state") else None
    raw_energy = comp_state.get("energy") if isinstance(comp_state, dict) else None
    energy = int(raw_energy) if isinstance(raw_energy, (int, float)) else None
    cycle_prof = get_cycle_behavior_profile(store)

    if 1 <= hour < 7:
        return {"allow": False, "reason": "paris_late_night", "energy": energy, "paris_hour": hour, "kind": kind}
    if energy is not None and energy <= int(cycle_prof["low_energy_threshold"]):
        return {"allow": False, "reason": "low_energy", "energy": energy, "paris_hour": hour, "kind": kind}
    return {"allow": True, "reason": "ok", "energy": energy, "paris_hour": hour, "kind": kind, "cycle_phase": cycle_prof["phase"]}


def compute_mood_palette(
    store: Any,
    *,
    now_ts: int | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Synthesize a multi-factor mood palette from weather, surf, social residue, rhythm, and cycle."""
    ts = int(now_ts or time.time())
    reasons: list[tuple[str, str]] = []  # (factor_key, zh_snippet)
    score = 0

    # 1. Recent surf / art delight or dropped quest
    try:
        with store._connect() as con:
            recent_art = con.execute(
                "SELECT COUNT(*) FROM gallery_items WHERE nsfw_level = 'sfw' AND category != 'meme' AND score >= 0.85 AND fetched_at >= ?",
                (ts - 6 * 3600,),
            ).fetchone()[0]
            recent_fun_surf = con.execute(
                "SELECT COUNT(*) FROM surf_events WHERE platform IN ('tieba', 'bilibili') AND created_at >= ?",
                (ts - 6 * 3600,),
            ).fetchone()[0]
            recent_dropped = con.execute(
                "SELECT COUNT(*) FROM life_projects WHERE kind = 'interest_quest' AND status = 'archived' AND updated_at >= ?",
                (ts - 6 * 3600,),
            ).fetchone()[0]
            recent_strike = con.execute(
                "SELECT COUNT(*) FROM safety_strikes WHERE ts >= ?",
                (ts - 2 * 3600,),
            ).fetchone()[0]
            recent_inbound_24h = con.execute(
                "SELECT COUNT(*) FROM observation_inbox WHERE observed_at >= ?",
                (ts - 24 * 3600,),
            ).fetchone()[0]
    except Exception:
        recent_art, recent_fun_surf, recent_dropped, recent_strike, recent_inbound_24h = 0, 0, 0, 0, 1

    if recent_art > 0:
        reasons.append(("art_delight", "刚存到一张超对胃口的图，心情莫名好"))
        score += 2
    elif recent_fun_surf > 0:
        reasons.append(("surf_fun", "刚在网上刷到好笑的乐子，精神还挺足"))
        score += 1
    elif recent_dropped > 0:
        reasons.append(("quest_drift", "刚才想查个东西查一半犯懒鸽了，有点发呆"))
        score -= 1

    # 2. Social residue
    if recent_strike > 0:
        reasons.append(("guarded", "刚才遇到点让人无语的试探，兴致一般"))
        score -= 2

    # 3. Paris weather & light
    weather = get_paris_weather(now_ts=ts)
    if isinstance(weather, dict):
        cond = str(weather.get("condition") or "").strip()
        if any(w in cond for w in ("雨", "雪", "雾", "阴")):
            reasons.append(("weather_gloomy", f"巴黎今天{cond}有点闷"))
            score -= 1
        elif "晴" in cond:
            reasons.append(("weather_sunny", f"巴黎今天{cond}挺舒服"))
            score += 1

    # 4. Weekday & sleep rhythm
    life_ctx = get_paris_life_context(ts)
    comp = store.read_companion_role_state() if hasattr(store, "read_companion_role_state") else None
    raw_energy = comp.get("energy") if isinstance(comp, dict) else None
    energy = int(raw_energy) if isinstance(raw_energy, (int, float)) else None
    dt_bj = paris_now(ts)
    if (energy is not None and energy <= 30) or (1 <= dt_bj.hour < 7):
        reasons.append(("sleepy", "困意上来了脑子有点慢"))
        score -= 1
    elif life_ctx["is_wednesday_afternoon"] or life_ctx["is_weekend"] or (life_ctx["weekday"] == 4 and dt_bj.hour >= 15):
        reasons.append(("school_relief", "今天节奏慢比较放松"))
        score += 1
    elif life_ctx["weekday"] == 0 and dt_bj.hour < 12:
        reasons.append(("monday_groggy", "周一刚收心还有点犯懒"))
        score -= 1

    # 5. Cycle contribution (kept strictly non-explicit and non-monopolistic)
    cycle_prof = get_cycle_behavior_profile(store)
    if cycle_prof["cramps"] or (cycle_prof["phase"] in ("menstrual", "pms") and cycle_prof["discomfort"]):
        reasons.append(("physical_low", "身体稍微有点发沉想缩着"))
        score -= 1
    elif cycle_prof["phase"] in ("pre_ovulation", "ovulation"):
        reasons.append(("physical_up", "莫名觉得今天整个人挺轻快"))
        score += 1

    # 6. Quiet social background flavor when no stronger social strike occurred
    social_quiet = bool(recent_strike == 0 and recent_inbound_24h == 0)
    if social_quiet and len(reasons) < 2:
        reasons.append(("quiet_day", "这两天大家都挺安静的，刚好自己窝着听歌刷图"))

    picked = reasons[:2]
    factors = [k for k, _ in picked]
    if social_quiet and "quiet_day" not in factors:
        factors.append("quiet_day")
    summary_zh = "，".join(txt for _, txt in picked) if picked else "状态挺平静的，慢悠悠窝着"
    if score >= 2:
        tone = "upbeat"
    elif "guarded" in factors:
        tone = "guarded"
    elif score <= -2:
        tone = "lazy"
    elif score == -1:
        tone = "cozy"
    else:
        tone = "neutral"

    out = {
        "tone": tone,
        "score": score,
        "factors": factors,
        "social_quiet": social_quiet,
        "summary_zh": summary_zh,
        "updated_at": ts,
    }
    if persist and hasattr(store, "set_life_state"):
        try:
            store.set_life_state("mood_palette", out, ttl_sec=4 * 3600, now_ts=ts)
        except Exception:
            pass
    return out


def get_effective_mood_palette(store: Any, *, now_ts: int | None = None) -> dict[str, Any]:
    """Return cached mood_palette if fresh, otherwise compute on demand."""
    ts = int(now_ts or time.time())
    if hasattr(store, "get_life_state"):
        try:
            cached = store.get_life_state("mood_palette", now_ts=ts)
            if isinstance(cached, dict) and str(cached.get("summary_zh") or "").strip():
                return cached
        except Exception:
            pass
    return compute_mood_palette(store, now_ts=ts, persist=False)


def _derive_rhythm_focus(store: Any, *, now_ts: int) -> dict[str, Any]:
    gate = should_run_life_activity(store, kind="rhythm", now_ts=now_ts)
    hour = int(gate["paris_hour"])
    comp_state = store.read_companion_role_state() if hasattr(store, "read_companion_role_state") else None
    comp_busy = str((comp_state or {}).get("busy") or "").strip()
    life_ctx = get_paris_life_context(now_ts)
    if not gate["allow"]:
        act = "resting"
        label = "深夜犯困休息中" if gate["reason"] == "paris_late_night" else "低精力放空中"
        busy = 0.3
    elif comp_busy:
        act, label, busy = "companion_rhythm", comp_busy[:60], 0.55
    elif 7 <= hour < 12:
        act = "morning_routine"
        label = "周末上午还在赖床翻消息" if life_ctx["is_weekend"] else "上午刚起在翻消息和动态"
        busy = 0.45
    elif 12 <= hour < 18:
        act = "browsing_feed"
        if life_ctx["is_wednesday_afternoon"]:
            label = "周三下午放学早，窝窗边听歌刷图"
        elif life_ctx["is_weekend"]:
            label = "周末下午慢悠悠刷推和B站"
        else:
            label = "下午在刷推和B站摸鱼"
        busy = 0.55
    elif 18 <= hour < 23:
        act, label, busy = "evening_curate", "晚上在看图写手账", 0.6
    else:
        act, label, busy = "winding_down", "睡前刷手机放空中", 0.4
    return {"activity": act, "label": label, "busy_level": busy}


def resolve_effective_focus(store: Any, *, now_ts: int | None = None) -> dict[str, Any] | None:
    """Return active project/manual focus if present, otherwise derive current rhythm on demand."""
    ts = int(now_ts or time.time())
    existing = store.get_current_focus(now_ts=ts) if hasattr(store, "get_current_focus") else None
    if isinstance(existing, dict) and str(existing.get("label") or "").strip():
        return existing
    return _derive_rhythm_focus(store, now_ts=ts)


def sync_background_rhythm(
    store: Any,
    *,
    now_ts: int | None = None,
) -> dict[str, Any]:
    """Maintain fine-grained background focus state based on Beijing clock when no project holds focus."""
    ts = int(now_ts or time.time())
    existing = store.get_current_focus(now_ts=ts) if hasattr(store, "get_current_focus") else None
    if isinstance(existing, dict) and str(existing.get("activity") or "") in ("exploring_quest", "curating_zine"):
        return {"updated": False, "reason": "project_focus_active", "focus": existing}

    derived = _derive_rhythm_focus(store, now_ts=ts)
    if hasattr(store, "set_current_focus"):
        store.set_current_focus(
            activity=derived["activity"],
            label=derived["label"],
            busy_level=derived["busy_level"],
            ttl_sec=4 * 3600,
            now_ts=ts,
        )
    return {"updated": True, **derived}


def _search_bilibili_top_video(keyword: str, *, timeout_sec: float = 6.0) -> dict[str, str] | None:
    """Query Bilibili WBI video search API (with cookie/WBI sign when available) for a real result."""
    import re
    kw = str(keyword or "").strip()[:40]
    if not kw:
        return None
    try:
        try:
            from surf.cn_communities import _bili_headers, _bili_wbi_sign
            headers = _bili_headers()
            use_wbi = True
        except Exception:
            headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
            _bili_wbi_sign = None  # type: ignore[assignment]
            use_wbi = False

        with httpx.Client(timeout=timeout_sec, headers=headers) as client:
            params: dict[str, Any] = {"search_type": "video", "keyword": kw, "page": 1, "order": "totalrank"}
            if use_wbi and _bili_wbi_sign is not None:
                params = _bili_wbi_sign(client, params)
                url = "https://api.bilibili.com/x/web-interface/wbi/search/type"
            else:
                url = "https://api.bilibili.com/x/web-interface/search/type"
            r = client.get(url, params=params)
            r.raise_for_status()
            data = r.json()
        items = ((data.get("data") or {}).get("result") or []) if isinstance(data, dict) else []
        for it in items:
            if not isinstance(it, dict):
                continue
            bvid = str(it.get("bvid") or "").strip()
            title = re.sub(r"<[^>]+>", "", str(it.get("title") or "")).strip()
            author = str(it.get("author") or "").strip()
            if bvid and title:
                return {
                    "bvid": bvid,
                    "title": title[:80],
                    "author": author[:30],
                    "url": f"https://www.bilibili.com/video/{bvid}",
                }
    except Exception:
        return None
    return None


def explore_personal_arc(
    store: Any,
    clients: Any = None,
    *,
    perform_actions: bool = False,
    now_ts: int | None = None,
) -> dict[str, Any]:
    """Turn an active diary personal_arc into 1 real Bilibili lookup & update life progress."""
    from .paths import load_owner_qq

    ts = int(now_ts or time.time())
    day_key = paris_now(ts).strftime("%Y-%m-%d")
    owner_qq = load_owner_qq()
    arcs = store.list_active_threads(limit=3, allowed_user_id=owner_qq, kinds=("personal_arc",))
    if not arcs:
        return {"explored": False, "reason": "no_personal_arc"}

    arc = arcs[0]
    action_key = f"{arc['thread_key']}:{day_key}"
    if store.has_surf_action("personal_arc", "explore", action_key):
        return {"explored": False, "reason": "already_explored_today"}

    raw_goal = str(arc.get("summary_text") or "").strip()
    if not raw_goal:
        return {"explored": False, "reason": "empty_arc"}

    keyword = raw_goal[:20]
    if clients is not None:
        try:
            res = clients.gemini_generate(
                model="gemini-4-carbon",
                system="把下面这句睡前惦记的小事提炼成 2~5 个字的B站搜索关键词，直接输出严格 JSON：{\"keyword\": \"...\"}。",
                user=raw_goal,
                max_tokens=120,
                temperature=0.2,
                thinking_level="LOW",
                json_mode=True,
            )
            kw_cand = str((res or {}).get("keyword") or "").strip()
            if kw_cand:
                keyword = kw_cand[:24]
        except Exception:
            pass

    hit = _search_bilibili_top_video(keyword)
    if hit is None:
        store.record_surf_action("personal_arc", "explore", action_key, "no_result")
        return {"explored": False, "reason": "no_search_result", "keyword": keyword}

    summary = f"顺着自己惦记的事在B站搜了「{keyword}」，看了 {hit['author']} 的《{hit['title']}》"
    store.add_surf_event(
        platform="bilibili",
        item_url=hit["url"],
        summary_text=summary,
        nsfw_private=False,
        created_at=ts,
    )
    store.record_surf_action("personal_arc", "explore", action_key, hit["bvid"])
    store.upsert_active_thread(
        thread_key=str(arc["thread_key"]),
        kind="personal_arc",
        title=str(arc.get("title") or "最近惦记的小事"),
        summary_text=f"{raw_goal[:55]}（今天刚看了《{hit['title'][:28]}》）",
        origin_user_id=owner_qq,
        evidence_refs=[hit["bvid"]],
        now_ts=ts,
    )
    bili_actions: dict[str, Any] = {"performed": [], "skipped": []}
    gate = should_run_life_activity(store, kind="bili_interest", now_ts=ts)
    if perform_actions and clients is not None and gate["allow"]:
        try:
            from surf.cn_communities import execute_bili_actions, fetch_bilibili_target
            from .safety_guard import guard_outbound_qq_text

            full_item = fetch_bilibili_target(hit["bvid"])
            if isinstance(full_item, dict):
                dec = clients.gemini_generate(
                    model="gemini-4-hydrogen",
                    system=(
                        "你是14岁巴黎二次元少女艾莉诺尔，刚顺着自己的兴趣在B站搜到并看了这个视频。"
                        "决定是否点赞、收藏进自己的主页收藏夹，以及要不要留1句极短大白话评论（5~18字，没话可说留空）。"
                        "输出严格 JSON：{\"worth_like\": true/false, \"worth_fav\": true/false, \"comment_text\": \"...\"}。"
                    ),
                    user=f"标题：{hit['title']} | UP主：{hit['author']} | 缘由：{raw_goal}",
                    max_tokens=220,
                    temperature=0.55,
                    thinking_level="LOW",
                    json_mode=True,
                )
                if isinstance(dec, dict):
                    raw_c = str(dec.get("comment_text") or "").strip()[:30]
                    if raw_c:
                        safe_c, risk = guard_outbound_qq_text(raw_c, inbound_text=hit["title"], seed_key=hit["bvid"])
                        dec["comment_text"] = "" if risk is not None else safe_c
                    bili_actions = execute_bili_actions(store, full_item, dec)
        except Exception as exc:
            bili_actions = {"performed": [], "errors": [str(exc)]}
    elif not gate["allow"]:
        bili_actions = {"performed": [], "skipped": [gate["reason"]]}

    return {"explored": True, "keyword": keyword, "bvid": hit["bvid"], "title": hit["title"], "bili_actions": bili_actions}
