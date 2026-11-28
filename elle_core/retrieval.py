"""Minimal text-sanitization helpers for standalone showcase execution."""

from __future__ import annotations

import re
from typing import Any


def sanitize_qq_bubble_punctuation(text: str, *, force_strip_paren: bool = False) -> str:
    s = str(text or "").strip()
    if force_strip_paren:
        s = re.sub(r"[（(][^）)]*[）)]?$", "", s).strip()
    return s.rstrip("。")


def has_trailing_style_paren(text: str) -> bool:
    return str(text or "").rstrip().endswith(("（", "("))


def _char_bigrams(text: str) -> set[str]:
    s = re.sub(r"\s+", "", str(text or "").lower())
    return {s[i : i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else set()


def _is_paren_heavy_slice(row: dict[str, Any]) -> bool:
    return "（" in str(row.get("dialogue_json") or "")


def format_slice_snippet(row: dict[str, Any]) -> str:
    return str(row.get("dialogue_json") or "").strip()
