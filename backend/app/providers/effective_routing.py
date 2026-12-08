"""Resolution helpers for situational routing profiles and optional chapter model overrides."""

from __future__ import annotations

import dataclasses
import logging
from typing import Literal

from app.config import ModelProfile, ModelRoutingConfig, ModelRoutingRule
from app.providers.resolver import (
    ProviderUnavailableError,
    UnavailableCode,
    attach_endpoint,
    resolve_endpoint,
)
from app.schemas.auth import EffectiveWarning

logger = logging.getLogger("cybercantina.effective_routing")

_WarningCode = Literal[
    "not_found",
    "disabled",
    "byop_disabled",
    "browser_storage_disabled",
    "no_token",
    "missing_provider",
]


def _warning_code_from_unavailable(code: UnavailableCode) -> _WarningCode:
    """Map internal UnavailableCode to client-safe EffectiveWarning.code (anti-enumeration)."""
    return "not_found" if code == "not_visible" else code


def _finalize_routing_profile(
    profile: ModelProfile,
    role: Literal["routing_classifier", "routing_actor", "routing_clerk"],
    *,
    user_id: str | None,
    from_user: bool,
    default_actor: ModelProfile,
    warnings: list[EffectiveWarning],
    detail: str | None = None,
) -> ModelProfile:
    """Resolve a routing rule or classifier profile without silently substituting Primary."""
    if from_user and not profile.provider_id and default_actor.provider_id:
        warnings.append(EffectiveWarning(role=role, code="missing_provider", detail=detail))
        return profile.model_copy(update={"resolved": None})
    try:
        endpoint = resolve_endpoint(profile, user_id=user_id if from_user else None, role=role)
        if endpoint is not None and user_id is not None and endpoint.caller_user_id is None:
            endpoint = dataclasses.replace(endpoint, caller_user_id=user_id)
        return attach_endpoint(profile, endpoint)
    except ProviderUnavailableError as exc:
        if not from_user:
            logger.warning("System %s provider unavailable: %s", role, exc)
        else:
            warnings.append(
                EffectiveWarning(
                    role=role,
                    code=_warning_code_from_unavailable(exc.code),
                    provider_id=exc.provider_id,
                    detail=detail,
                )
            )
        return profile.model_copy(update={"resolved": None})


def _finalize_routing_config(
    routing_src: ModelRoutingConfig,
    *,
    user_id: str | None,
    from_user: bool,
    default_actor: ModelProfile,
    warnings: list[EffectiveWarning],
) -> ModelRoutingConfig:
    """Resolve all nested endpoints inside a ModelRoutingConfig."""
    classifier_prof = (
        _finalize_routing_profile(
            routing_src.classifier_profile,
            "routing_classifier",
            user_id=user_id,
            from_user=from_user,
            default_actor=default_actor,
            warnings=warnings,
            detail="Classifier",
        )
        if routing_src.classifier_profile is not None
        else None
    )
    resolved_rules: list[ModelRoutingRule] = []
    for rule in routing_src.rules:
        actor_prof = _finalize_routing_profile(
            rule.actor_profile,
            "routing_actor",
            user_id=user_id,
            from_user=from_user,
            default_actor=default_actor,
            warnings=warnings,
            detail=rule.name,
        )
        clerk_prof = (
            _finalize_routing_profile(
                rule.clerk_profile,
                "routing_clerk",
                user_id=user_id,
                from_user=from_user,
                default_actor=default_actor,
                warnings=warnings,
                detail=rule.name,
            )
            if rule.clerk_profile is not None
            else None
        )
        resolved_rules.append(
            rule.model_copy(update={"actor_profile": actor_prof, "clerk_profile": clerk_prof})
        )
    return routing_src.model_copy(
        update={
            "classifier_profile": classifier_prof,
            "rules": resolved_rules,
        }
    )


def resolve_chapter_actor_override(
    *,
    user_override: ModelProfile | None,
    system_default: ModelProfile | None,
    user_id: str | None,
    allow_user_override: bool,
    warnings: list[EffectiveWarning],
) -> ModelProfile | None:
    """Resolve optional Chapter Novelization model override with graceful fallback to system/Primary."""
    if allow_user_override and user_override is not None:
        if not user_override.model.strip() or not user_override.provider_id:
            warnings.append(EffectiveWarning(role="chapter_actor", code="missing_provider"))
        else:
            try:
                endpoint = resolve_endpoint(
                    user_override, user_id=user_id, role="chapter_actor"
                )
                if endpoint is not None and user_id is not None and endpoint.caller_user_id is None:
                    endpoint = dataclasses.replace(endpoint, caller_user_id=user_id)
                return attach_endpoint(user_override, endpoint)
            except ProviderUnavailableError as exc:
                warnings.append(
                    EffectiveWarning(
                        role="chapter_actor",
                        code=_warning_code_from_unavailable(exc.code),
                        provider_id=exc.provider_id,
                    )
                )

    if system_default is None or not system_default.model.strip():
        return None
    if not system_default.provider_id:
        return system_default
    try:
        endpoint = resolve_endpoint(system_default, user_id=None, role="chapter_actor")
        if endpoint is not None and user_id is not None and endpoint.caller_user_id is None:
            endpoint = dataclasses.replace(endpoint, caller_user_id=user_id)
        return attach_endpoint(system_default, endpoint)
    except ProviderUnavailableError as exc:
        logger.warning("System chapter_actor provider unavailable: %s", exc)
        if not (allow_user_override and user_override is not None):
            warnings.append(
                EffectiveWarning(
                    role="chapter_actor",
                    code=_warning_code_from_unavailable(exc.code),
                    provider_id=exc.provider_id,
                )
            )
        return None
