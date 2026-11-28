"""Schema-driven runtime configuration and audit helpers for Elle V4."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .paths import DB_PATH


@dataclass(frozen=True)
class ConfigFieldSpec:
    key: str
    group: str
    label: str
    description: str
    value_type: str  # "int" | "float" | "bool" | "str"
    default: Any
    min_val: float | int | None = None
    max_val: float | int | None = None
    step: float | int | None = None
    hot_reload: bool = True


CONFIG_SCHEMA: tuple[ConfigFieldSpec, ...] = (
    # Chat & Persona L0 tuning
    ConfigFieldSpec(
        key="bubble_soft_max_chars",
        group="chat",
        label="私聊气泡软字数上限",
        description="单条气泡超过该字数时倾向拆句（24–38）",
        value_type="int",
        default=30,
        min_val=24,
        max_val=38,
        step=2,
        hot_reload=True,
    ),
    ConfigFieldSpec(
        key="meme_cooldown_turns",
        group="chat",
        label="表情包触发轮次冷却",
        description="连续发送表情包至少间隔的对话轮数（2–5）",
        value_type="int",
        default=3,
        min_val=2,
        max_val=5,
        step=1,
        hot_reload=True,
    ),
    ConfigFieldSpec(
        key="slice_recency_weight",
        group="chat",
        label="近期语料切片权重",
        description="检索语感切片时对近期新鲜切片的加权（0.6–1.4）",
        value_type="float",
        default=1.0,
        min_val=0.6,
        max_val=1.4,
        step=0.1,
        hot_reload=True,
    ),
    ConfigFieldSpec(
        key="chat_meme_steal_enabled",
        group="chat",
        label="聊天自动偷图入库",
        description="收到好友/群聊表情包时是否自动筛选入表情包库",
        value_type="bool",
        default=True,
        hot_reload=True,
    ),
    ConfigFieldSpec(
        key="chat_meme_steal_cooldown_sec",
        group="chat",
        label="自动偷图冷却（秒）",
        description="两次聊天偷图评审之间的最小间隔秒数（120–3600）",
        value_type="int",
        default=900,
        min_val=120,
        max_val=3600,
        step=60,
        hot_reload=True,
    ),
    # Schedule & Proactive (Europe/Paris)
    ConfigFieldSpec(
        key="proactive_awake_start_hour",
        group="schedule",
        label="巴黎清醒开始时间（时）",
        description="主动私聊与群聊允许触达的起始巴黎小时（6–12）",
        value_type="int",
        default=9,
        min_val=6,
        max_val=12,
        step=1,
        hot_reload=True,
    ),
    ConfigFieldSpec(
        key="proactive_awake_end_hour",
        group="schedule",
        label="巴黎清醒结束时间（时）",
        description="主动触达的结束巴黎小时，23 表示 23:30（20–23）",
        value_type="int",
        default=23,
        min_val=20,
        max_val=23,
        step=1,
        hot_reload=True,
    ),
    ConfigFieldSpec(
        key="poke_sleep_start_hour",
        group="schedule",
        label="戳一戳免打扰开始（巴黎时）",
        description="夜间戳一戳静默的起始巴黎小时（0–4）",
        value_type="int",
        default=1,
        min_val=0,
        max_val=4,
        step=1,
        hot_reload=True,
    ),
    ConfigFieldSpec(
        key="poke_sleep_end_hour",
        group="schedule",
        label="戳一戳免打扰结束（巴黎时）",
        description="夜间戳一戳恢复响应的巴黎小时（5–10）",
        value_type="int",
        default=7,
        min_val=5,
        max_val=10,
        step=1,
        hot_reload=True,
    ),
    ConfigFieldSpec(
        key="global_proactive_gap_sec",
        group="proactive",
        label="全局主动最小间隔（秒）",
        description="任意两位好友/群之间两次主动分享的最小间距（300–7200）",
        value_type="int",
        default=1200,
        min_val=300,
        max_val=7200,
        step=60,
        hot_reload=True,
    ),
    ConfigFieldSpec(
        key="group_join_cooldown_sec",
        group="proactive",
        label="群聊插话冷冷却（秒）",
        description="克莱尔发言后无人接话时的最小插话冷却（60–600）",
        value_type="int",
        default=120,
        min_val=60,
        max_val=600,
        step=15,
        hot_reload=True,
    ),
    ConfigFieldSpec(
        key="group_daily_cap",
        group="proactive",
        label="单群每日主动上限",
        description="每个活跃群每天最多主动插话次数（5–60）",
        value_type="int",
        default=30,
        min_val=5,
        max_val=60,
        step=5,
        hot_reload=True,
    ),
    # Surf & Social Autonomy
    ConfigFieldSpec(
        key="qzone_throwback_prob",
        group="social",
        label="QZone 旧图重温概率",
        description="每日 QZone 美图分享翻出 7 天前高分旧图的概率（0–0.5）",
        value_type="float",
        default=0.15,
        min_val=0.0,
        max_val=0.5,
        step=0.05,
        hot_reload=False,
    ),
    ConfigFieldSpec(
        key="x_qzone_stagger_prob",
        group="social",
        label="X 与 QZone 错峰顺延概率",
        description="同轮刚发过 QZone 说说时 X 发推错峰顺延的概率（0–1.0）",
        value_type="float",
        default=0.75,
        min_val=0.0,
        max_val=1.0,
        step=0.05,
        hot_reload=False,
    ),
    ConfigFieldSpec(
        key="life_quest_whim_drop_enabled",
        group="social",
        label="课题“三分钟热度”机制",
        description="允许非手动派发的兴趣课题在 15% 概率下自然鸽掉并留小纸条",
        value_type="bool",
        default=True,
        hot_reload=True,
    ),
)

_SCHEMA_MAP: dict[str, ConfigFieldSpec] = {f.key: f for f in CONFIG_SCHEMA}
_CACHE_LOCK = threading.Lock()
_CACHE_TS: float = 0.0
_CACHE_MAP: dict[str, Any] = {}
_CACHE_TTL_SEC = 5.0


def validate_config_value(key: str, raw_val: Any) -> Any:
    """Validate and coerce a config value against CONFIG_SCHEMA."""
    spec = _SCHEMA_MAP.get(key)
    if spec is None:
        raise ValueError(f"Unknown config key: {key}")
    if spec.value_type == "bool":
        if isinstance(raw_val, bool):
            return raw_val
        if isinstance(raw_val, (int, float)):
            return bool(raw_val)
        s = str(raw_val).strip().lower()
        if s in {"1", "true", "yes", "on"}:
            return True
        if s in {"0", "false", "no", "off"}:
            return False
        raise ValueError(f"Invalid boolean for {key}: {raw_val}")
    if spec.value_type == "int":
        val = int(round(float(raw_val)))
        if spec.min_val is not None and val < int(spec.min_val):
            raise ValueError(f"{key} must be >= {spec.min_val}")
        if spec.max_val is not None and val > int(spec.max_val):
            raise ValueError(f"{key} must be <= {spec.max_val}")
        return val
    if spec.value_type == "float":
        val_f = round(float(raw_val), 4)
        if spec.min_val is not None and val_f < float(spec.min_val):
            raise ValueError(f"{key} must be >= {spec.min_val}")
        if spec.max_val is not None and val_f > float(spec.max_val):
            raise ValueError(f"{key} must be <= {spec.max_val}")
        return val_f
    return str(raw_val)


def _load_all_db_overrides(db_path: Path) -> dict[str, Any]:
    if not db_path.is_file():
        return {}
    con = sqlite3.connect(str(db_path), timeout=2.0)
    try:
        rows = con.execute("SELECT key, value_json FROM runtime_config").fetchall()
    except sqlite3.OperationalError:
        return {}
    finally:
        con.close()
    out: dict[str, Any] = {}
    for k, vj in rows:
        try:
            out[str(k)] = json.loads(str(vj))
        except Exception:
            pass
    return out


def get_cfg(key: str, default: Any = None, *, db_path: Path | None = None) -> Any:
    """Read a runtime config value with a short TTL cache, falling back to schema/arg default."""
    global _CACHE_TS, _CACHE_MAP
    spec = _SCHEMA_MAP.get(key)
    fallback = spec.default if spec is not None and default is None else default
    path = db_path or DB_PATH
    now = time.monotonic()
    with _CACHE_LOCK:
        if db_path is None and _CACHE_TS > 0 and (now - _CACHE_TS) < _CACHE_TTL_SEC:
            if key in _CACHE_MAP:
                return _CACHE_MAP[key]
            return fallback
        overrides = _load_all_db_overrides(path)
        if db_path is None:
            _CACHE_MAP = overrides
            _CACHE_TS = now
    return overrides.get(key, fallback)


def invalidate_cfg_cache() -> None:
    global _CACHE_TS, _CACHE_MAP
    with _CACHE_LOCK:
        _CACHE_TS = 0.0
        _CACHE_MAP = {}


def list_cfg_schema_with_values(db_path: Path | None = None) -> list[dict[str, Any]]:
    """Return full schema entries merged with current effective values."""
    overrides = _load_all_db_overrides(db_path or DB_PATH)
    items: list[dict[str, Any]] = []
    for spec in CONFIG_SCHEMA:
        is_overridden = spec.key in overrides
        items.append(
            {
                "key": spec.key,
                "group": spec.group,
                "label": spec.label,
                "description": spec.description,
                "value_type": spec.value_type,
                "default": spec.default,
                "value": overrides.get(spec.key, spec.default),
                "is_overridden": is_overridden,
                "min_val": spec.min_val,
                "max_val": spec.max_val,
                "step": spec.step,
                "hot_reload": spec.hot_reload,
            }
        )
    return items


def set_cfg_values(
    updates: dict[str, Any],
    *,
    db_path: Path | None = None,
    actor: str = "web",
) -> dict[str, Any]:
    """Validate, persist runtime config updates, invalidate cache, and record audit log."""
    if not isinstance(updates, dict) or not updates:
        raise ValueError("updates must be a non-empty dict")
    path = db_path or DB_PATH
    validated: dict[str, Any] = {}
    for k, v in updates.items():
        validated[str(k)] = validate_config_value(str(k), v)

    now = int(time.time())
    con = sqlite3.connect(str(path), timeout=5.0)
    try:
        prev_map: dict[str, Any] = {}
        for k in validated:
            row = con.execute("SELECT value_json FROM runtime_config WHERE key = ?", (k,)).fetchone()
            if row:
                try:
                    prev_map[k] = json.loads(str(row[0]))
                except Exception:
                    prev_map[k] = row[0]
            else:
                prev_map[k] = _SCHEMA_MAP[k].default
            con.execute(
                """
                INSERT INTO runtime_config (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (k, json.dumps(validated[k], ensure_ascii=False), now),
            )
        con.execute(
            """
            INSERT INTO config_audit_log (actor, target, summary, prev_json, new_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                actor,
                "runtime_config",
                f"Updated {len(validated)} runtime config keys: {', '.join(sorted(validated))}",
                json.dumps(prev_map, ensure_ascii=False),
                json.dumps(validated, ensure_ascii=False),
                now,
            ),
        )
        con.commit()
    finally:
        con.close()
    if db_path is None:
        invalidate_cfg_cache()
    return validated
