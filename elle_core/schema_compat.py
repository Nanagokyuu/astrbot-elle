"""Minimal relationship-note sanitizer interface for standalone showcase execution."""

from __future__ import annotations

from typing import Any


def sanitize_relationship_notes(notes: Any) -> list[str]:
    if not isinstance(notes, list):
        return []
    return [str(x).strip() for x in notes if str(x).strip()]
