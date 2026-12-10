"""Applying admin settings: reference validation, BYOP coupling, revision check, atomic persist."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from fastapi import HTTPException

from app.config import AppSettings, persist_settings, settings
from app.db.provider_store import ProviderStore
from app.db.vector_store import current_embedding_fingerprint
from app.schemas.provider import ProviderRecord

_APPLY_LOCK = threading.Lock()


class CredentialPurgeRequiredError(RuntimeError):
    """Raised when switching to ``browser_only`` would clear existing personal credentials."""

    def __init__(self, affected_providers: int, affected_users: int) -> None:
        self.affected_providers = affected_providers
        self.affected_users = affected_users
        super().__init__(
            f"Enabling Browser Only will purge stored credentials from {affected_providers} "
            f"personal provider(s) across {affected_users} user(s)."
        )


@dataclass
class SettingsApplyResult:
    settings: AppSettings
    embedding_changed: bool
    purged_provider_ids: list[str] = field(default_factory=list)


def _require_system_provider(store: ProviderStore, provider_id: str | None, role: str) -> ProviderRecord | None:
    if not provider_id:
        return None
    record = store.get(provider_id)
    if record is None or record.scope != "system":
        raise HTTPException(
            status_code=422,
            detail=f"The {role} provider must be an existing system provider.",
        )
    return record


def apply_settings(
    updated: AppSettings,
    store: ProviderStore,
    persist: Callable[[AppSettings], None] = persist_settings,
    *,
    confirm_credential_purge: bool = False,
    strict_revision: bool = False,
) -> SettingsApplyResult:
    """Validate and apply an admin settings update atomically. Raises HTTPException on invalid input."""
    with _APPLY_LOCK:
        revision_mismatch = (
            updated.settings_revision != settings.settings_revision
            if strict_revision
            else updated.settings_revision not in (0, settings.settings_revision)
        )
        if revision_mismatch:
            raise HTTPException(
                status_code=409,
                detail="Settings were changed by someone else. Reload and re-apply your edits.",
            )
        for role, profile in (
            ("Actor", updated.actor_profile),
            ("Clerk", updated.clerk_profile),
            ("embedding", updated.embedding_profile),
        ):
            _require_system_provider(store, profile.provider_id, role)
        if updated.chapter_actor_profile is not None:
            _require_system_provider(
                store,
                updated.chapter_actor_profile.provider_id,
                "Chapter Novelization",
            )
            if not updated.chapter_actor_profile.model.strip():
                raise HTTPException(
                    status_code=422,
                    detail="Please select a model for Chapter Novelization.",
                )
        if updated.model_routing.classifier_profile is not None:
            _require_system_provider(
                store,
                updated.model_routing.classifier_profile.provider_id,
                "routing classifier",
            )
        for rule in updated.model_routing.rules:
            _require_system_provider(
                store,
                rule.actor_profile.provider_id,
                f"routing rule '{rule.name}' Actor",
            )
            if rule.clerk_profile is not None:
                _require_system_provider(
                    store,
                    rule.clerk_profile.provider_id,
                    f"routing rule '{rule.name}' Clerk",
                )

        if updated.provider_credential_store == "browser_only":
            affected_providers, affected_users = store.count_user_stored_credentials()
            if affected_providers > 0 and not confirm_credential_purge:
                raise CredentialPurgeRequiredError(affected_providers, affected_users)

        before_fp = current_embedding_fingerprint()
        snapshot = settings.model_copy(deep=True)
        try:
            settings.actor_profile = updated.actor_profile
            settings.clerk_profile = updated.clerk_profile
            settings.embedding_profile = updated.embedding_profile
            settings.memory_config = updated.memory_config
            settings.allow_offline_fallback = updated.allow_offline_fallback
            settings.allow_user_providers = updated.allow_user_providers
            # BYOP coupling is enforced here (the model validator only runs on construction).
            settings.allow_user_model_overrides = (
                True if updated.allow_user_providers else updated.allow_user_model_overrides
            )
            settings.provider_credential_store = updated.provider_credential_store
            settings.clerk_mirrors_actor = updated.clerk_mirrors_actor
            settings.agent_dispatch_mode = updated.agent_dispatch_mode
            settings.allow_self_registration = updated.allow_self_registration
            settings.inactive_user_purge_days = updated.inactive_user_purge_days
            settings.user_media_quota_mb = updated.user_media_quota_mb
            settings.allow_image_uploads = updated.allow_image_uploads
            settings.allow_video_uploads = updated.allow_video_uploads
            settings.max_video_upload_mb = updated.max_video_upload_mb
            settings.chloromancer_interval_minutes = updated.chloromancer_interval_minutes
            settings.allow_user_prompt_storytelling = updated.allow_user_prompt_storytelling
            settings.allow_user_prompt_cognition = updated.allow_user_prompt_cognition
            settings.allow_user_prompt_wizards = updated.allow_user_prompt_wizards
            settings.chapter_actor_profile = updated.chapter_actor_profile
            settings.chapter_max_tokens = updated.chapter_max_tokens
            settings.chapter_context_size = updated.chapter_context_size
            settings.chapter_temperature = updated.chapter_temperature
            settings.gm_model_role = updated.gm_model_role
            settings.gm_temperature = updated.gm_temperature
            settings.gm_max_tokens = updated.gm_max_tokens
            settings.gm_tools_enabled = updated.gm_tools_enabled
            settings.gm_reasoning_effort = updated.gm_reasoning_effort
            settings.model_routing = updated.model_routing
            settings.settings_revision = settings.settings_revision + 1
            persist(settings)
        except Exception:
            # Roll the in-memory state back so memory and disk never disagree.
            for field_name in AppSettings.model_fields:
                if field_name not in ("db_path", "media_dir"):
                    setattr(settings, field_name, getattr(snapshot, field_name))
            raise

        purged_ids: list[str] = []
        if settings.provider_credential_store == "browser_only":
            purged_ids = store.purge_user_credentials()

        return SettingsApplyResult(
            settings=settings,
            embedding_changed=before_fp != current_embedding_fingerprint(),
            purged_provider_ids=purged_ids,
        )
