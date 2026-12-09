"""Pydantic schemas and domain records for LLM providers."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

ProviderType = Literal["ollama", "openai_compat", "openrouter", "aihorde", "nanogpt", "browser_ollama", "webgpu"]
ProviderScope = Literal["system", "user"]
ProviderColor = Literal["neutral", "cyan", "purple", "indigo", "bronze"]
CredentialStorage = Literal["server", "browser"]
PromptCacheTtl = Literal["off", "5m", "1h"]
PROMPT_CACHE_SUPPORTED_TYPES: frozenset[str] = frozenset({"openrouter", "openai_compat"})


def resolve_prompt_cache_ttl(provider_type: str, raw_value: object = None) -> PromptCacheTtl:
    """Normalize prompt-cache TTL by provider type (opt-in 'off' default; unsupported types forced 'off')."""
    if provider_type not in PROMPT_CACHE_SUPPORTED_TYPES:
        return "off"
    if isinstance(raw_value, str) and raw_value in ("off", "5m", "1h"):
        return raw_value  # type: ignore[return-value]
    return "off"
ProbeErrorCode = Literal[
    "dns_failure",
    "connect_refused",
    "timeout",
    "tls_error",
    "unauthorized",
    "forbidden",
    "not_found",
    "bad_payload",
    "blocked_by_policy",
    "invalid_url",
    "rate_limited",
    "relay_offline",
    "webgpu_unsupported",
    "browser_credential_missing",
    "cors_or_network_error",
    "unknown",
]
UnusableReason = Literal["disabled", "byop_disabled", "browser_storage_disabled"]

MAX_PROVIDER_NAME_LENGTH = 60


def normalize_provider_name(raw: str) -> str:
    """Trim, collapse whitespace and reject control characters. Raises ValueError when empty/invalid."""
    cleaned = " ".join((raw or "").split())
    if not cleaned:
        raise ValueError("Provider name must not be empty.")
    if len(cleaned) > MAX_PROVIDER_NAME_LENGTH:
        raise ValueError(f"Provider name must be at most {MAX_PROVIDER_NAME_LENGTH} characters.")
    if any(unicodedata.category(ch).startswith("C") for ch in cleaned):
        raise ValueError("Provider name must not contain control characters.")
    return cleaned


def provider_name_key(name: str) -> str:
    """Uniqueness key: NFKC-normalized, casefolded, whitespace-collapsed."""
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


class ProviderModelInfo(BaseModel):
    """Model metadata discovered by a probe and cached on the provider."""

    name: str
    size_mb: int = 0
    parameter_size: str = ""
    quantization_level: str = ""
    family: str = ""
    is_embedding: bool = False
    workers: int = 0
    queued: float = 0.0
    context_length: int | None = None
    supported_parameters: list[str] = Field(default_factory=list)
    reasoning_supported_efforts: list[str] = Field(default_factory=list)


class OllamaProviderSettings(BaseModel):
    base_url: str | None = Field(
        default=None,
        description="Server URL, e.g. http://localhost:11434 or https://api.openai.com/v1 (defaults to https://openrouter.ai/api/v1 for OpenRouter, https://oai.stablehorde.net/v1 for AI Horde, https://nano-gpt.com/api/v1 for NanoGPT).",
    )
    bearer_token: str | None = Field(default=None, description="Optional bearer token, or mandatory API key for cloud providers.")
    prompt_cache_ttl: PromptCacheTtl | None = Field(
        default=None,
        description="Opt-in explicit Claude prompt-cache TTL ('off', '5m', or '1h') for OpenRouter / OpenAI-compatible gateways.",
    )


class ProviderCreatePayload(BaseModel):
    name: str | None = Field(default=None, description="Defaults to the provider type.")
    type: ProviderType = "ollama"
    scope: ProviderScope = "user"
    color: ProviderColor = "neutral"
    is_enabled: bool = True
    credential_storage: CredentialStorage = "server"
    settings: OllamaProviderSettings


class ProviderUpdatePayload(BaseModel):
    expected_version: int
    name: str | None = None
    color: ProviderColor | None = None
    is_enabled: bool | None = None
    base_url: str | None = None
    bearer_token: str | None = Field(default=None, description="Set or rotate the token.")
    clear_bearer_token: bool = False
    credential_storage: CredentialStorage | None = None
    prompt_cache_ttl: PromptCacheTtl | None = Field(
        default=None,
        description="Opt-in explicit Claude prompt-cache TTL ('off', '5m', or '1h') for OpenRouter / OpenAI-compatible gateways.",
    )


class ProviderDraft(BaseModel):
    """Unsaved provider configuration to test before saving."""

    provider_id: str | None = None
    type: ProviderType = "ollama"
    base_url: str | None = None
    bearer_token: str | None = None


class ProviderResponse(BaseModel):
    id: str
    name: str
    type: ProviderType
    scope: ProviderScope
    owner_id: str | None = None
    color: ProviderColor
    is_enabled: bool
    base_url: str | None = None
    has_bearer_token: bool
    credential_storage: CredentialStorage = "server"
    prompt_cache_ttl: PromptCacheTtl = "off"
    usable: bool = True
    unusable_reason: UnusableReason | None = None
    cached_models: list[ProviderModelInfo] = Field(default_factory=list)
    last_probed_at: str | None = None
    last_error_code: ProbeErrorCode | None = None
    version: int
    created_at: str
    updated_at: str


class ProviderProbeResponse(BaseModel):
    provider_id: str | None = None
    reachable: bool
    protocol: Literal["ollama_native", "openai_compat"] | None = None
    models: list[ProviderModelInfo] = Field(default_factory=list)
    chat_models: list[str] = Field(default_factory=list)
    embedding_models: list[str] = Field(default_factory=list)
    error_code: ProbeErrorCode | None = None
    error: str | None = Field(default=None, description="Detailed error text; only for admins and owners.")
    config_version: int = 0
    probed_at: str
    from_cache: bool = False


class ClientProbeReport(BaseModel):
    """Browser-executed probe outcome pushed back by the provider owner."""

    reachable: bool
    protocol: Literal["ollama_native", "openai_compat"] | None = None
    models: list[ProviderModelInfo] = Field(default_factory=list)
    error_code: ProbeErrorCode | None = None
    error: str | None = None


class ProviderReference(BaseModel):
    kind: Literal["system_role", "user_override", "embedding"]
    role: str | None = None
    user_count: int = 0


class ProviderDeleteConflict(BaseModel):
    detail: str
    referenced_by: list[ProviderReference]


@dataclass
class ProviderRecord:
    """Internal row representation. Never serialize directly: it carries the sealed secret."""

    id: str
    name: str
    name_key: str
    type: str
    scope: str
    owner_id: str | None
    color: str
    is_enabled: bool
    base_url: str
    secret_enc: bytes | None = field(default=None, repr=False)
    credential_storage: CredentialStorage = "server"
    prompt_cache_ttl: PromptCacheTtl = "off"
    network_restricted: bool = False
    cached_models: list[ProviderModelInfo] = field(default_factory=list)
    models_hash: str | None = None
    last_probed_at: str | None = None
    last_error_code: str | None = None
    version: int = 1
    created_at: str = ""
    updated_at: str = ""
