"""Standalone unit tests for sanitized core showcase modules."""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_usage_pricing_estimation() -> None:
    from elle_core.usage_pricing import compute_call_cost_usd

    breakdown = compute_call_cost_usd(
        "gemini-4-hydrogen",
        input_tokens=10_000,
        cached_input_tokens=2_000,
        output_tokens=500,
    )
    assert breakdown["total_usd"] > 0.0


def test_runtime_config_roundtrip_and_audit(tmp_path: Path, monkeypatch) -> None:
    import sqlite3
    from elle_core import runtime_config

    db_file = tmp_path / "elle.sqlite3"
    with sqlite3.connect(str(db_file)) as con:
        con.execute("CREATE TABLE IF NOT EXISTS runtime_config (key TEXT PRIMARY KEY, value_json TEXT, updated_at INTEGER)")
        con.execute("CREATE TABLE IF NOT EXISTS config_audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT, target TEXT, summary TEXT, prev_json TEXT, new_json TEXT, created_at INTEGER)")
    monkeypatch.setattr(runtime_config, "DB_PATH", db_file)
    runtime_config.invalidate_cfg_cache()

    val = runtime_config.get_cfg("group_join_cooldown_sec", 90, db_path=db_file)
    assert isinstance(val, int)

    runtime_config.set_cfg_values(
        {"group_join_cooldown_sec": 120},
        db_path=db_file,
        actor="test_suite",
    )
    assert runtime_config.get_cfg("group_join_cooldown_sec", 90, db_path=db_file) == 120


def test_bridge_dynamic_symbol_resolution_and_timestamp() -> None:
    from bridge_example.bridge_patterns import (
        OutboundDeliveryCoordinator,
        format_timestamped_proactive_marker,
        resolve_plugin_symbol,
    )

    class _FallbackTarget:
        pass

    class _LiveTarget:
        pass

    live_mod = types.ModuleType("astrbot_plugin_natural_proactive.scheduler")
    live_mod.ProactiveTarget = _LiveTarget
    sys.modules["astrbot_plugin_natural_proactive.scheduler"] = live_mod
    try:
        resolved = resolve_plugin_symbol(
            ("astrbot_plugin_natural_proactive.scheduler", "plugins.natural_proactive.scheduler"),
            "ProactiveTarget",
            fallback=_FallbackTarget,
        )
        assert resolved is _LiveTarget
    finally:
        sys.modules.pop("astrbot_plugin_natural_proactive.scheduler", None)

    marker = format_timestamped_proactive_marker(1795852800, tz_name="Europe/Paris")
    assert marker.startswith("[主动发起对话 @ 当地时间 ") and marker.endswith("]")

    coord = OutboundDeliveryCoordinator()

    async def _send() -> bool:
        return True

    assert asyncio.run(coord.deliver_if_idle(True, _send)) is False
    assert asyncio.run(coord.deliver_if_idle(False, _send)) is True


def test_safety_guard_short_greeting_bypass() -> None:
    from elle_core.safety_guard import async_judge_inbound, is_simple_greeting

    assert is_simple_greeting("早") is True
    verdict = asyncio.run(async_judge_inbound(clients=None, scope_key="demo:scope:1", text="早"))
    assert verdict.verdict == "safe"
    assert verdict.action == "allow"


def test_world_pulse_mood_palette() -> None:
    from elle_core.world_pulse import get_paris_life_context, should_run_life_activity

    ctx = get_paris_life_context(now_ts=1795852800)
    assert "summary_zh" in ctx and "summary_fr" in ctx

    class _DummyStore:
        def read_companion_role_state(self):
            return {"energy": 75, "cycle_phase": "pre_ovulation"}

    gate = should_run_life_activity(_DummyStore(), kind="social", now_ts=1795852800)
    assert gate["allow"] is True


def test_proactive_group_paraphrase_guard_and_joke_setup() -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from elle_core.proactive_compose import _fallback_proactive_text
    from elle_core.proactive_group import evaluate_and_draft_group_join

    class _GroupStore:
        def count_proactive_kind_since(self, *, scope_key: str, item_kind: str, since_ts: int) -> int:
            return 0

        def latest_proactive_kind_ts(self, *, scope_key: str, item_kind: str) -> int:
            return 0

        def recent_surf_events(self, *, include_nsfw_private: bool = False, limit: int = 12):
            return []

        def is_image_save_surf_event(self, event) -> bool:
            return False

        def list_voice_slices(self, limit: int = 100):
            return []

    class _MockDecider:
        def __init__(self, payload: dict):
            self.payload = payload

        def deepseek_chat(self, **kwargs):
            return self.payload

    now_ts = int(datetime(2026, 11, 28, 16, 0, tzinfo=ZoneInfo("Europe/Paris")).timestamp())
    recent = [
        {"ts": now_ts - 90, "sender_id": "peer_1", "label": "群友", "text": "13好压真多", "has_image": False},
        {"ts": now_ts - 60, "sender_id": "bot", "label": "艾莉诺尔(你)", "text": "13好压的挺多的吧", "has_image": False},
        {"ts": now_ts - 10, "sender_id": "peer_2", "label": "群友", "text": "确实不少", "has_image": False},
    ]
    blocked = evaluate_and_draft_group_join(
        _GroupStore(),
        _MockDecider({"speak": True, "text": "13好压的可太多了", "meme_query": "", "quote_idx": 0}),
        group_scope="demo:GroupMessage:1",
        recent_messages=recent,
        last_bot_speak_ts=now_ts - 60,
        now_ts=now_ts,
    )
    assert blocked is None

    fb = _fallback_proactive_text(
        kind="surf_tucao",
        detail={"platform": "tieba", "summary_text": "看到一句文字游戏，说“自卑的人翻个身就变成了人的卑自（被子）”，冷得我愣了两秒。"},
    )
    assert "卑自（被子）" in fb
