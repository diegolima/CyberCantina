"""Leaf module (no app imports) holding the resolved-endpoint value object."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ResolvedEndpoint:
    """A fully resolved, ready-to-call provider endpoint for one request.

    ``bearer_token`` is excluded from ``repr`` so it can never leak through logging.
    """

    provider_id: str
    type: str
    root_url: str
    bearer_token: str | None = field(default=None, repr=False)
    timeout_seconds: float = 120.0
    # True for providers created by non-admin users: network location is re-validated before use.
    network_restricted: bool = False
    owner_id: str | None = None
    # Requesting user for system-scoped browser providers (where owner_id is None).
    caller_user_id: str | None = None
    credential_storage: str = "server"
    prompt_cache_ttl: str = "off"
    provider_name: str | None = None
    provider_color: str = "neutral"
    supported_parameters: tuple[str, ...] | None = None
    reasoning_supported_efforts: tuple[str, ...] | None = None
