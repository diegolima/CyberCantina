"""Dynamic facade lookup and HTTP client protocol for ``app.engine.llm_client``."""

from __future__ import annotations

import sys
from typing import Any, Protocol

import httpx

FACADE_MODULE_NAME = "app.engine.llm_client"


class HttpClientProvider(Protocol):
    """Minimal protocol implemented by ``LLMClient`` for transport helpers."""

    async def get_http_client(self, timeout: float | None = None) -> httpx.AsyncClient:
        """Return an async HTTP client configured with at least ``timeout`` seconds."""


def resolve_llm_facade_attr(name: str, default: Any) -> Any:
    """Resolve ``name`` from ``app.engine.llm_client`` if loaded so test monkeypatches apply."""
    facade_mod = sys.modules.get(FACADE_MODULE_NAME)
    if facade_mod is not None and hasattr(facade_mod, name):
        return getattr(facade_mod, name)
    return default
