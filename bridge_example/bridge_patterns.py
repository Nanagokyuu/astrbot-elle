"""Sanitized architectural patterns from Elle Bridge.

Demonstrates three core production lessons from V4:
1. Dynamic runtime class resolution across plugin module namespaces
   (prevents silent `isinstance()` drops between AstrBot plugins).
2. Timestamped proactive conversation writebacks
   (prevents cross-hour self-denial in the main LLM context).
3. Serialized outbound delivery lock.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo


def resolve_plugin_symbol(
    module_names: tuple[str, ...],
    symbol_name: str,
    fallback: Any = None,
) -> Any:
    """Resolve a class/symbol from the live-loaded plugin module in sys.modules.

    Why: In AstrBot, the same plugin file can be imported under `plugins.<name>.*`
    (during tests/local import) or `astrbot_plugin_<name>.*` (by the host loader).
    Using `isinstance(obj, ImportedClass)` across those two namespaces silently
    returns False unless resolved from the active module in `sys.modules`.
    """
    for mod_name in module_names:
        mod = sys.modules.get(mod_name)
        if mod is not None and hasattr(mod, symbol_name):
            return getattr(mod, symbol_name)
    return fallback


def format_timestamped_proactive_marker(
    now_ts: int | None = None,
    *,
    tz_name: str = "Europe/Paris",
) -> str:
    """Format an explicit local-timezone marker for proactive host history writeback."""
    tz = ZoneInfo(tz_name)
    dt = datetime.fromtimestamp(now_ts, tz) if now_ts is not None else datetime.now(tz)
    return f"[主动发起对话 @ 当地时间 {dt.strftime('%m-%d %H:%M')}]"


class OutboundDeliveryCoordinator:
    """Minimal async lock coordinator for outbound proactive messages."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()

    async def deliver_if_idle(self, is_in_flight: bool, send_fn: Any) -> bool:
        if is_in_flight:
            return False
        async with self._lock:
            if is_in_flight:
                return False
            return bool(await send_fn())
