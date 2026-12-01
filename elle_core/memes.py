"""Minimal meme picker interface for standalone showcase execution."""

from __future__ import annotations

from typing import Any


def pick_meme_for_context(
    store: Any,
    query: str,
    *,
    category: str = "",
    min_relevance: float = 0.06,
    exclude_sources: tuple[str, ...] = (),
) -> dict[str, Any] | None:
    if hasattr(store, "pick_meme_for_context"):
        try:
            return store.pick_meme_for_context(
                query,
                category=category,
                min_relevance=min_relevance,
                exclude_sources=exclude_sources,
            )
        except TypeError:
            return store.pick_meme_for_context(query)
    return None
