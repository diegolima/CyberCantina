"""Pure resolution helpers for Clerk identity, Chapter profile, and GM Chapter Model overrides."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from app.config import ModelProfile


def _normalize_host_url(url: str | None) -> str:
    """Normalize a base URL to scheme://host[:port] collapsing loopback aliases."""
    if not url:
        return ""
    cleaned = url.strip().lower().rstrip("/")
    for suffix in ("/v1", "/api"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].rstrip("/")
    for prefix in ("http://", "https://"):
        if cleaned.startswith(prefix):
            scheme = prefix
            rest = cleaned[len(prefix) :]
            host_port = rest.split("/")[0]
            host = host_port.split(":")[0]
            port = (":" + host_port.split(":")[1]) if ":" in host_port else ""
            if host in ("127.0.0.1", "localhost", "0.0.0.0", "host.docker.internal"):
                return f"{scheme}localhost{port}"
            return f"{scheme}{host_port}"
    return cleaned


def normalize_model_tag(model_name: str) -> str:
    """Normalize an LLM model identifier for robust identity comparison (stripping tags like ':latest', whitespace, case)."""
    cleaned = (model_name or "").strip().lower()
    if cleaned.endswith(":latest"):
        cleaned = cleaned[: -len(":latest")].strip()
    return cleaned


def is_separate_clerk_model(
    actor: ModelProfile, clerk: ModelProfile, clerk_mirrors_actor: bool
) -> bool:
    """Verify whether Clerk and Actor use genuinely separate models on their resolved endpoints."""
    if clerk_mirrors_actor:
        return False

    actor_tag = normalize_model_tag(actor.model)
    clerk_tag = normalize_model_tag(clerk.model)
    if actor_tag != clerk_tag:
        return True

    actor_endpoint = actor.resolved.root_url if actor.resolved else (actor.base_url or "")
    clerk_endpoint = clerk.resolved.root_url if clerk.resolved else (clerk.base_url or "")
    actor_host = _normalize_host_url(actor_endpoint)
    clerk_host = _normalize_host_url(clerk_endpoint)

    if actor_host and clerk_host and actor_host != clerk_host:
        return True

    return False


def resolve_gm_profile(eff: Any) -> tuple[ModelProfile, Literal["primary", "clerk"]]:
    """Select the effective Actor or Clerk profile for GM Talk, overriding temperature, max_tokens, and reasoning."""
    if eff.gm_model_role == "clerk" and not eff.clerk_mirrors_actor:
        base, effective_role = eff.clerk, "clerk"
    else:
        base, effective_role = eff.actor, "primary"
    upd = {
        "temperature": eff.gm_temperature,
        "max_tokens": eff.gm_max_tokens,
        "reasoning_effort": getattr(eff, "gm_reasoning_effort", "auto"),
    }
    return base.model_copy(update=upd), effective_role  # type: ignore[return-value]


def resolve_chapter_profile(
    eff: Any,
    *,
    actor_override: ModelProfile | None = None,
    probed_context_size: int | None = None,
) -> ModelProfile:
    """Build the Actor (Prose) ModelProfile configured with dedicated chapter novelization limits."""
    base = actor_override or eff.actor
    if eff.chapter_context_size is not None:
        ctx: int | None = eff.chapter_context_size
    elif probed_context_size is not None and probed_context_size > 0:
        ctx = probed_context_size
    elif base.context_size is not None:
        ctx = base.context_size
    else:
        ctx = eff.actor.context_size
    return base.model_copy(
        update={
            "max_tokens": eff.chapter_max_tokens,
            "temperature": eff.chapter_temperature,
            "context_size": ctx,
        }
    )


@dataclass(frozen=True)
class GmChapterModelOption:
    """Availability metadata for switching Campaign Neuromancer to the Chapter Novelization model."""

    available: bool
    model_name: str = ""
    context_size: int | None = None
    warning: str | None = None


def describe_gm_chapter_model_option(eff: Any) -> GmChapterModelOption:
    """Inspect whether a distinct, healthy Chapter Novelization model is available for GM Talk."""
    gm_profile, _ = resolve_gm_profile(eff)
    chap_prof = eff.chapter_actor_profile
    has_chap_warning = any(getattr(w, "role", None) == "chapter_actor" for w in (eff.warnings or ()))
    chap_warning = (
        "Configured Chapter Novelization model provider is unavailable; using default GM model."
        if has_chap_warning
        else None
    )
    if chap_prof is None:
        return GmChapterModelOption(available=False, warning=chap_warning)
    if not is_separate_clerk_model(gm_profile, chap_prof, False):
        return GmChapterModelOption(available=False, warning=chap_warning)
    chap_ctx = resolve_chapter_profile(eff, actor_override=chap_prof).context_size
    if has_chap_warning:
        return GmChapterModelOption(
            available=False,
            model_name=chap_prof.model,
            context_size=chap_ctx,
            warning=chap_warning,
        )
    return GmChapterModelOption(
        available=True,
        model_name=chap_prof.model,
        context_size=chap_ctx,
        warning=None,
    )


def resolve_effective_gm_execution_profile(
    eff: Any,
    model_override: Literal["default", "chapter"] = "default",
    *,
    has_chapter_focus: bool = False,
) -> tuple[ModelProfile, Literal["primary", "clerk"], Literal["default", "chapter"], str | None]:
    """Resolve the active GM Talk ModelProfile honoring an optional session Chapter Model override."""
    gm_profile, gm_role = resolve_gm_profile(eff)
    if model_override == "chapter":
        opt = describe_gm_chapter_model_option(eff)
        if opt.available and eff.chapter_actor_profile is not None:
            chap_ctx = resolve_chapter_profile(
                eff, actor_override=eff.chapter_actor_profile
            ).context_size
            exec_prof = eff.chapter_actor_profile.model_copy(
                update={
                    "temperature": eff.gm_temperature,
                    "max_tokens": eff.gm_max_tokens,
                    "reasoning_effort": getattr(eff, "gm_reasoning_effort", "auto"),
                    "context_size": chap_ctx,
                }
            )
            return exec_prof, gm_role, "chapter", None
        return (
            gm_profile,
            gm_role,
            "default",
            opt.warning or "Chapter Novelization model is not configured; using default GM model.",
        )

    if has_chapter_focus and eff.chapter_context_size is not None:
        same_model = eff.chapter_actor_profile is None or not is_separate_clerk_model(
            gm_profile, eff.chapter_actor_profile, False
        )
        if same_model and int(eff.chapter_context_size) > int(gm_profile.context_size or 0):
            boosted = gm_profile.model_copy(update={"context_size": int(eff.chapter_context_size)})
            return boosted, gm_role, "default", None

    return gm_profile, gm_role, "default", None
