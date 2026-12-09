"""Resolve a role profile's ``provider_id`` to a callable endpoint, enforcing visibility at call time."""

from __future__ import annotations

from typing import ClassVar, Literal

from app.config import AppSettings, ModelProfile, settings
from app.db.provider_store import ProviderStore
from app.providers.endpoint import ResolvedEndpoint
from app.providers.openrouter_catalog import openrouter_catalog_service
from app.schemas.provider import ProviderRecord
from app.security.secret_box import SecretDecryptionError

UnavailableCode = Literal[
    "not_found",
    "not_visible",
    "disabled",
    "byop_disabled",
    "browser_storage_disabled",
    "no_token",
]


class ProviderUnavailableError(RuntimeError):
    """A role references a provider that cannot be used right now (never silently substituted)."""

    _CODE_MESSAGES: ClassVar[dict[UnavailableCode, str]] = {
        "not_found": "the provider no longer exists",
        "not_visible": "the provider is not available to this account",
        "disabled": "the provider is disabled",
        "byop_disabled": "personal providers are currently disabled by the administrator",
        "browser_storage_disabled": "browser-stored provider credentials are disabled by the administrator",
        "no_token": "the provider credential could not be decrypted",
    }

    def __init__(self, code: UnavailableCode, *, role: str, provider_id: str | None, detail: str = "") -> None:
        self.code: UnavailableCode = code
        self.role = role
        self.provider_id = provider_id
        msg = self._CODE_MESSAGES.get(code, code)
        super().__init__(
            f"The {role} model's provider is unavailable: {msg}. {detail}".strip()
        )

    @property
    def user_message(self) -> str:
        """Curated client-safe availability message without internal details."""
        msg = self._CODE_MESSAGES.get(self.code, "the provider is unavailable")
        return f"The {self.role} model's provider is unavailable: {msg}."


def visibility_problem(
    record: ProviderRecord,
    user_id: str | None,
    *,
    app_settings: AppSettings | None = None,
) -> UnavailableCode | None:
    """Return why ``record`` cannot be used by ``user_id`` (None => system-role context), or None."""
    active_settings = app_settings or settings
    if record.scope == "user":
        if user_id is None or record.owner_id != user_id:
            return "not_visible"
        if not active_settings.allow_user_providers:
            return "byop_disabled"
        if (
            record.credential_storage == "browser"
            and record.type not in ("browser_ollama", "webgpu")
            and active_settings.provider_credential_store == "server_only"
        ):
            return "browser_storage_disabled"
    if not record.is_enabled:
        return "disabled"
    return None


def resolve_endpoint(
    profile: ModelProfile,
    *,
    user_id: str | None,
    role: str,
    store: ProviderStore | None = None,
    app_settings: AppSettings | None = None,
) -> ResolvedEndpoint | None:
    """Resolve ``profile.provider_id``. Returns None for legacy profiles without a provider."""
    if not profile.provider_id:
        return None
    active_settings = app_settings or settings
    active = store or ProviderStore(active_settings.db_path)
    record = active.get(profile.provider_id)
    if record is None:
        raise ProviderUnavailableError("not_found", role=role, provider_id=profile.provider_id)
    problem = visibility_problem(record, user_id, app_settings=active_settings)
    if problem:
        # Never reveal that another tenant's provider exists.
        raise ProviderUnavailableError(
            "not_found" if problem == "not_visible" else problem, role=role, provider_id=profile.provider_id
        )
    if record.credential_storage == "browser":
        token = None
    else:
        try:
            token = active.bearer_token(record)
        except SecretDecryptionError as exc:
            raise ProviderUnavailableError("no_token", role=role, provider_id=profile.provider_id) from exc
    supported_params: tuple[str, ...] | None = None
    reasoning_efforts: tuple[str, ...] | None = None
    target_model = (profile.model or "").strip()
    if target_model:
        candidate_models = record.cached_models or (
            openrouter_catalog_service.get_cached_models_sync()
            if record.type == "openrouter"
            else []
        )
        for info in candidate_models:
            if info.name == target_model:
                if info.supported_parameters:
                    supported_params = tuple(info.supported_parameters)
                if info.reasoning_supported_efforts:
                    reasoning_efforts = tuple(info.reasoning_supported_efforts)
                break
    return ResolvedEndpoint(
        provider_id=record.id,
        type=record.type,
        root_url=record.base_url,
        bearer_token=token,
        timeout_seconds=getattr(profile, "timeout_seconds", 15.0),
        network_restricted=record.network_restricted,
        owner_id=record.owner_id,
        credential_storage=record.credential_storage,
        prompt_cache_ttl=record.prompt_cache_ttl,
        provider_name=record.name,
        provider_color=record.color,
        supported_parameters=supported_params,
        reasoning_supported_efforts=reasoning_efforts,
    )


def attach_endpoint(profile: ModelProfile, endpoint: ResolvedEndpoint | None) -> ModelProfile:
    """Return a copy of ``profile`` carrying its resolved endpoint (original left untouched)."""
    if endpoint is None:
        return profile
    return profile.model_copy(update={"resolved": endpoint})


def resolve_system_profile(profile: ModelProfile, role: str) -> ResolvedEndpoint | None:
    """Resolve a profile in system context (no user): only system-scope providers qualify."""
    return resolve_endpoint(profile, user_id=None, role=role)
