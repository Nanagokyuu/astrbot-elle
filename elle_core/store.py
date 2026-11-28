"""Minimal store protocol & types for standalone showcase execution."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class IdentityScope:
    platform: str
    kind: str
    peer_id: str


class ElleStore(Protocol):
    def count_proactive_kind_since(self, *, scope_key: str, item_kind: str, since_ts: int) -> int: ...
    def latest_proactive_kind_ts(self, *, scope_key: str, item_kind: str) -> int: ...
    def recent_surf_events(self, *, include_nsfw_private: bool = False, limit: int = 12) -> list[dict[str, Any]]: ...
    def is_image_save_surf_event(self, event: dict[str, Any]) -> bool: ...
