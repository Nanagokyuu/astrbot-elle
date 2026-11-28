"""Minimal meme picker interface for standalone showcase execution."""

from __future__ import annotations

from typing import Any


def pick_meme_for_context(store: Any, query: str) -> dict[str, Any] | None:
    if hasattr(store, "pick_meme_for_context"):
        return store.pick_meme_for_context(query)
    return None
