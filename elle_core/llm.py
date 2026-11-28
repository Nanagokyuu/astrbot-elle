"""Lightweight LLM client & usage-context interface for standalone showcase."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator, Protocol

_USAGE_CTX: ContextVar[tuple[str, str]] = ContextVar("_USAGE_CTX", default=("default", "global"))


@contextmanager
def usage_context(module: str, scope_key: str = "global") -> Iterator[None]:
    token = _USAGE_CTX.set((module, scope_key))
    try:
        yield
    finally:
        _USAGE_CTX.reset(token)


class ElleModelClients(Protocol):
    """Protocol implemented by the host or mock LLM client."""

    def deepseek_chat(self, **kwargs: Any) -> Any: ...
    def gemini_generate(self, **kwargs: Any) -> Any: ...
