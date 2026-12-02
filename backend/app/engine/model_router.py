"""Situational model routing engine: fast-triggers, standalone classifier, priority & sticky state."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.config import (
    DEFAULT_ACTOR_CONTEXT_SIZE,
    DEFAULT_CLERK_CONTEXT_SIZE,
    ModelProfile,
    ModelRoutingConfig,
    ModelRoutingRule,
    RoutingScope,
)
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.telemetry import telemetry_phase_scope
from app.prompts import get_default_prompt, render_template
from app.providers.local_relay import RelayRemoteError, RelayUnavailableError
from app.providers.resolver import ProviderUnavailableError
from app.schemas.routing import (
    RoutingClassificationLLMOutput,
    RoutingMatchSource,
    RuleClassificationScore,
    TurnRoutingDecision,
)
from app.schemas.turn import TurnNodeRecord
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.model_router")


StrictRoutingReasonCode = Literal[
    "actor_unavailable",
    "clerk_unavailable",
    "provider_unavailable",
]

STRICT_ROUTING_REASON_LABELS: dict[str, str] = {
    "actor_unavailable": "target Actor provider is disabled, missing, or not accessible",
    "clerk_unavailable": "target Clerk provider is disabled, missing, or not accessible",
    "provider_unavailable": "configured model provider is disabled, missing, or not accessible",
}


class StrictRoutingUnavailableError(RuntimeError):
    """Raised when a matched routing rule with strict_no_primary_fallback=True cannot run."""

    def __init__(
        self,
        rule_id: str,
        rule_name: str,
        reason: str,
        *,
        reason_code: StrictRoutingReasonCode = "provider_unavailable",
    ) -> None:
        self.rule_id = rule_id
        self.rule_name = rule_name
        self.reason = reason
        self.reason_code: StrictRoutingReasonCode = reason_code
        super().__init__(
            f"Routing rule '{rule_name}' requires its configured model, which is currently unavailable ({reason})."
        )


def format_strict_routing_user_message(rule_name: str, reason_code: str) -> str:
    """Build a user-safe strict-routing unavailable message without serializing raw exception text."""
    no_ctrl = "".join(
        ch if ((ch >= " " and ch != "\x7f") or ch == "\t") else " "
        for ch in str(rule_name or "")
    )
    clean_name = " ".join(no_ctrl.split()).strip()[:80] or "Strict Rule"
    reason_text = STRICT_ROUTING_REASON_LABELS.get(
        reason_code, STRICT_ROUTING_REASON_LABELS["provider_unavailable"]
    )
    return (
        f"Routing rule '{clean_name}' requires its configured model, "
        f"which is currently unavailable ({reason_text})."
    )


@dataclass(frozen=True)
class ResolvedRouteExecution:
    """Resolved model profiles and metadata for executing a turn or chapter."""

    decision: TurnRoutingDecision
    actor_profile: ModelProfile
    clerk_profile: ModelProfile
    prompt_addendum: str = ""
    matched_rule: ModelRoutingRule | None = None


def _compile_literal_keyword_pattern(keyword: str) -> re.Pattern[str] | None:
    kw = (keyword or "").strip()
    if not kw:
        return None
    left = r"\b" if kw[0].isalnum() else r"(?<!\w)"
    right = r"\b" if kw[-1].isalnum() else r"(?!\w)"
    return re.compile(f"{left}{re.escape(kw)}{right}", re.IGNORECASE)


def match_fast_trigger(
    rules: Sequence[ModelRoutingRule],
    *,
    user_message: str,
    narrative_mode: str = "standard",
) -> tuple[ModelRoutingRule, str] | None:
    """Evaluate deterministic fast-triggers (strict rules first, then priority order)."""
    msg = user_message or ""
    for strict_pass in (True, False):
        for rule in rules:
            if (
                not rule.enabled
                or bool(rule.strict_no_primary_fallback) is not strict_pass
            ):
                continue
            if (
                narrative_mode != "standard"
                and narrative_mode in rule.fast_trigger_narrative_modes
            ):
                return rule, f"Matched narrative mode '{narrative_mode}'."
            if msg and rule.fast_trigger_keywords:
                for kw in rule.fast_trigger_keywords:
                    pat = _compile_literal_keyword_pattern(kw)
                    if pat is not None and pat.search(msg):
                        return rule, f"Matched fast-trigger keyword '{kw}'."
    return None


def get_llm_scorable_rules(rules: Sequence[ModelRoutingRule]) -> list[ModelRoutingRule]:
    """Return enabled rules that have a non-empty natural-language condition."""
    return [r for r in rules if r.enabled and bool(r.condition.strip())]


def find_rule_by_id(
    rules: Sequence[ModelRoutingRule], rule_id: str | None
) -> ModelRoutingRule | None:
    if not rule_id:
        return None
    for rule in rules:
        if rule.id == rule_id:
            return rule
    return None


def build_recent_turns_excerpt(
    branch_turns: Sequence[TurnNodeRecord],
    *,
    max_turns: int = 3,
    max_chars: int = 1200,
) -> str:
    """Build a compact bounded excerpt of the last few turns for context-aware classification."""
    if not branch_turns or max_turns <= 0 or max_chars <= 0:
        return ""
    tail = [t for t in branch_turns[-max_turns:] if t.actor_id != "__arrival__"]
    if not tail:
        return ""
    lines: list[str] = []
    used = 0
    for turn in tail:
        user_part = " ".join((turn.user_message or "").split())[:180]
        prose_part = " ".join((turn.raw_prose or "").split())[:240]
        entry_parts: list[str] = []
        if user_part:
            entry_parts.append(f"Player: {user_part}")
        if prose_part:
            entry_parts.append(f"Response: {prose_part}")
        if not entry_parts:
            continue
        line = " | ".join(entry_parts)
        if used + len(line) > max_chars and lines:
            break
        lines.append(line[:max_chars])
        used += len(line) + 1
    return "\n".join(lines)


def format_routing_rules_prompt_block(rules: Sequence[ModelRoutingRule]) -> str:
    """Format enabled LLM-scorable rules as a concise ordered prompt block."""
    scorable = get_llm_scorable_rules(rules)
    if not scorable:
        return ""
    lines = [
        f"- rule_id='{r.id}' (name='{r.name}'): {r.condition.strip()}"
        for r in scorable
    ]
    return "\n".join(lines)


def select_winning_rule(
    rules: Sequence[ModelRoutingRule],
    scores: Sequence[RuleClassificationScore],
) -> tuple[ModelRoutingRule | None, RuleClassificationScore | None]:
    """Return the winning enabled rule whose confidence meets its threshold.

    Strict rules (``strict_no_primary_fallback=True``) always take precedence over
    non-strict rules when both meet their threshold. Within each tier, the highest
    confidence wins, with rule list order breaking exact ties.
    """
    score_by_id = {s.rule_id: s for s in scores}
    best: tuple[tuple[int, float, int], ModelRoutingRule, RuleClassificationScore] | None = None
    for idx, rule in enumerate(rules):
        if not rule.enabled:
            continue
        sc = score_by_id.get(rule.id)
        if sc is None or sc.confidence < rule.confidence_threshold:
            continue
        rank = (1 if rule.strict_no_primary_fallback else 0, sc.confidence, -idx)
        if best is None or rank > best[0]:
            best = (rank, rule, sc)
    if best is None:
        return None, None
    return best[1], best[2]


def resolve_sticky_carryover(
    rules: Sequence[ModelRoutingRule],
    parent_routing: TurnRoutingDecision | None,
    *,
    location_changed: bool,
    release_sticky_route: bool,
) -> tuple[ModelRoutingRule, int] | None:
    """Carry over an active sticky route if cooldown > 0 and no reset condition fired."""
    if release_sticky_route or location_changed or parent_routing is None:
        return None
    if not parent_routing.rule_id or parent_routing.sticky_cooldown_remaining <= 0:
        return None
    rule = find_rule_by_id(rules, parent_routing.rule_id)
    if rule is None or not rule.enabled:
        return None
    return rule, max(0, parent_routing.sticky_cooldown_remaining - 1)


def profiles_match(a: ModelProfile, b: ModelProfile) -> bool:
    """Return True when two ModelProfiles target the same provider and model."""
    return (
        a.provider_id or None,
        (a.model or "").strip().lower(),
    ) == (
        b.provider_id or None,
        (b.model or "").strip().lower(),
    )


def _derive_clerk_from_actor(
    actor_profile: ModelProfile, default_clerk: ModelProfile
) -> ModelProfile:
    base_max = default_clerk.max_tokens or 768
    return actor_profile.model_copy(
        update={
            "temperature": default_clerk.temperature,
            "max_tokens": base_max,
            "run_on_cpu": False,
            "context_size": actor_profile.context_size
            or default_clerk.context_size
            or DEFAULT_CLERK_CONTEXT_SIZE,
        }
    )


def resolve_rule_profiles(
    rule: ModelRoutingRule,
    *,
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
    force_clerk_swap: bool = False,
) -> tuple[ModelProfile, ModelProfile, bool, str | None]:
    """Validate and resolve target Actor & Clerk profiles for a matched rule.

    Returns ``(actor_profile, clerk_profile, clerk_swapped, warning)``.
    Raises ``StrictRoutingUnavailableError`` when ``rule.strict_no_primary_fallback`` is True
    and either the Actor or (when ``scope == 'actor_and_clerk'`` or ``force_clerk_swap``) Clerk provider cannot run.
    """
    if rule.actor_profile.provider_id and rule.actor_profile.resolved is None:
        if rule.strict_no_primary_fallback:
            raise StrictRoutingUnavailableError(
                rule.id,
                rule.name,
                "target Actor provider is disabled, missing, or not accessible",
                reason_code="actor_unavailable",
            )
        return (
            default_actor,
            default_clerk,
            False,
            f"Rule '{rule.name}' Actor provider is unavailable; fell back to Primary.",
        )

    eff_actor = rule.actor_profile.model_copy(
        update={
            "context_size": rule.actor_profile.context_size
            or default_actor.context_size
            or DEFAULT_ACTOR_CONTEXT_SIZE
        }
    )

    if rule.scope == "actor_and_clerk" or force_clerk_swap:
        if rule.clerk_profile is not None:
            if rule.clerk_profile.provider_id and rule.clerk_profile.resolved is None:
                if rule.strict_no_primary_fallback:
                    raise StrictRoutingUnavailableError(
                        rule.id,
                        rule.name,
                        "target Clerk provider is disabled, missing, or not accessible",
                        reason_code="clerk_unavailable",
                    )
                return (
                    default_actor,
                    default_clerk,
                    False,
                    f"Rule '{rule.name}' Clerk provider is unavailable; fell back to Primary.",
                )
            eff_clerk = rule.clerk_profile.model_copy(
                update={
                    "context_size": rule.clerk_profile.context_size
                    or default_clerk.context_size
                    or DEFAULT_CLERK_CONTEXT_SIZE
                }
            )
        else:
            eff_clerk = _derive_clerk_from_actor(eff_actor, default_clerk)
        return eff_actor, eff_clerk, True, None

    return eff_actor, default_clerk, False, None


def build_primary_execution(
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
    *,
    source: RoutingMatchSource = "primary",
    reason: str = "",
    warning: str | None = None,
) -> ResolvedRouteExecution:
    resolved_ep = default_actor.resolved
    return ResolvedRouteExecution(
        decision=TurnRoutingDecision(
            source=source,
            rule_id=None,
            rule_name=None,
            scope="actor_only",
            confidence=None,
            reason=reason[:300],
            sticky_cooldown_remaining=0,
            fallback_triggered=False,
            warning=warning,
            actor_model=default_actor.model,
            actor_provider_name=resolved_ep.provider_name if resolved_ep else None,
            actor_provider_color=resolved_ep.provider_color if resolved_ep else None,
            clerk_swapped=False,
        ),
        actor_profile=default_actor,
        clerk_profile=default_clerk,
        prompt_addendum="",
        matched_rule=None,
    )


def build_rule_execution(
    rule: ModelRoutingRule,
    *,
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
    source: RoutingMatchSource,
    confidence: float | None = None,
    reason: str = "",
    sticky_cooldown_remaining: int = 0,
    fallback_triggered: bool = False,
    fallback_reason: str | None = None,
    warning: str | None = None,
    force_clerk_swap: bool = False,
) -> ResolvedRouteExecution:
    actor_prof, clerk_prof, clerk_swapped, avail_warning = resolve_rule_profiles(
        rule,
        default_actor=default_actor,
        default_clerk=default_clerk,
        force_clerk_swap=force_clerk_swap,
    )
    if avail_warning is not None:
        return build_primary_execution(
            default_actor,
            default_clerk,
            source="primary",
            reason="",
            warning=avail_warning,
        )
    resolved_ep = actor_prof.resolved
    combined_warning = warning or avail_warning
    eff_scope: RoutingScope = (
        "actor_and_clerk" if (rule.scope == "actor_and_clerk" or force_clerk_swap) else rule.scope
    )
    return ResolvedRouteExecution(
        decision=TurnRoutingDecision(
            source=source,
            rule_id=rule.id,
            rule_name=rule.name,
            scope=eff_scope,
            confidence=confidence,
            reason=reason[:300],
            sticky_cooldown_remaining=max(0, int(sticky_cooldown_remaining)),
            fallback_triggered=fallback_triggered,
            fallback_reason=fallback_reason,
            warning=combined_warning,
            actor_model=actor_prof.model,
            actor_provider_name=resolved_ep.provider_name if resolved_ep else None,
            actor_provider_color=resolved_ep.provider_color if resolved_ep else None,
            clerk_swapped=clerk_swapped,
        ),
        actor_profile=actor_prof,
        clerk_profile=clerk_prof,
        prompt_addendum=rule.prompt_addendum.strip(),
        matched_rule=rule,
    )


def resolve_fallback_rule(
    config: ModelRoutingConfig,
    *,
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
    fallback_reason: str,
    force_clerk_swap: bool = False,
) -> ResolvedRouteExecution | None:
    """Resolve the configured reactive hard-block fallback rule if global routing is enabled."""
    if not config.enabled or not config.fallback_rule_id:
        return None
    fb_rule = find_rule_by_id(config.rules, config.fallback_rule_id)
    if fb_rule is None or not fb_rule.enabled:
        return None
    return build_rule_execution(
        fb_rule,
        default_actor=default_actor,
        default_clerk=default_clerk,
        source="reactive_fallback",
        confidence=1.0,
        reason=f"Reactive safety fallback triggered ({fallback_reason}).",
        sticky_cooldown_remaining=fb_rule.cooldown_turns,
        fallback_triggered=True,
        fallback_reason=fallback_reason,
        force_clerk_swap=force_clerk_swap,
    )


async def classify_routing_standalone(
    *,
    user_message: str,
    rules: Sequence[ModelRoutingRule],
    classifier_profile: ModelProfile,
    recent_turns_excerpt: str = "",
    scene_flags: Sequence[str] = (),
    location_name: str = "",
    narrative_mode: str = "standard",
    prompt_template: str | None = None,
) -> tuple[list[RuleClassificationScore], int, str | None]:
    """Run a standalone classification pass returning ``(scores, latency_ms, warning)``.

    Re-raises ``ContentFilterBlockedError`` so callers can trigger reactive fallback.
    Non-safety failures fail-open with a sanitized warning message.
    """
    scorable = get_llm_scorable_rules(rules)
    if not scorable:
        return [], 0, None

    if classifier_profile.provider_id and classifier_profile.resolved is None:
        return (
            [],
            0,
            "Routing classifier provider is unavailable; using Primary model.",
        )

    system_prompt = render_template(
        prompt_template or get_default_prompt("routing_classifier_system")
    )
    rules_block = format_routing_rules_prompt_block(scorable)
    context_lines: list[str] = []
    if location_name:
        context_lines.append(f"Location: {location_name}")
    if scene_flags:
        context_lines.append(f"Scene Flags: {', '.join(scene_flags[:10])}")
    if narrative_mode and narrative_mode != "standard":
        context_lines.append(f"Narrative Mode: {narrative_mode}")
    if recent_turns_excerpt.strip():
        context_lines.append(f"Recent Turns Excerpt:\n{recent_turns_excerpt.strip()}")
    ctx_block = ("\n".join(context_lines) + "\n\n") if context_lines else ""
    user_prompt = (
        f"Active Routing Rules:\n{rules_block}\n\n"
        f"{ctx_block}"
        f"Current Player / Scene Input:\n{user_message.strip()}"
    )

    started = time.monotonic()
    try:
        with telemetry_phase_scope("phase1_pre", "Routing Classifier"):
            out = await llm_client.complete_structured(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                RoutingClassificationLLMOutput,
                profile=classifier_profile,
                temperature=0.1,
                max_tokens=512,
                required_properties=["scores"],
            )
        elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
        return list(out.scores), elapsed_ms, None
    except ContentFilterBlockedError:
        raise
    except (RelayUnavailableError, ProviderUnavailableError) as exc:
        logger.warning(
            "Routing classifier provider unavailable (%s)",
            sanitize_log_value(getattr(exc, "code", "unavailable")),
        )
        elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
        return [], elapsed_ms, "Routing classifier provider was unavailable; fell back to Primary."
    except RelayRemoteError as exc:
        logger.warning(
            "Routing classifier browser driver error (%s)",
            sanitize_log_value(getattr(exc, "code", "relay_error")),
        )
        elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
        return [], elapsed_ms, "Routing classifier browser relay failed; fell back to Primary."
    except Exception:
        logger.warning("Routing classifier failed unexpectedly; failing open to Primary.")
        elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
        return [], elapsed_ms, "Routing classifier encountered an error; fell back to Primary."


def finalize_classification_or_sticky(
    *,
    routing_config: ModelRoutingConfig,
    scores: Sequence[RuleClassificationScore],
    classification_source: RoutingMatchSource,
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
    parent_routing: TurnRoutingDecision | None,
    location_changed: bool,
    release_sticky_route: bool,
    classifier_warning: str | None = None,
) -> ResolvedRouteExecution:
    """Resolve winning rule from classifier scores, falling back to sticky cooldown or Primary."""
    sticky = resolve_sticky_carryover(
        routing_config.rules,
        parent_routing,
        location_changed=location_changed,
        release_sticky_route=release_sticky_route,
    )
    winning_rule, winning_score = select_winning_rule(routing_config.rules, scores)
    if winning_rule is not None and winning_score is not None:
        # Protect active strict sticky cooldown from being preempted by non-strict matches.
        if not (
            sticky is not None
            and sticky[0].strict_no_primary_fallback
            and not winning_rule.strict_no_primary_fallback
        ):
            return build_rule_execution(
                winning_rule,
                default_actor=default_actor,
                default_clerk=default_clerk,
                source=classification_source,
                confidence=winning_score.confidence,
                reason=winning_score.reason or f"Matched rule '{winning_rule.name}'.",
                sticky_cooldown_remaining=winning_rule.cooldown_turns,
                warning=classifier_warning,
            )

    if sticky is not None:
        sticky_rule, remaining = sticky
        return build_rule_execution(
            sticky_rule,
            default_actor=default_actor,
            default_clerk=default_clerk,
            source="sticky_cooldown",
            confidence=None,
            reason=f"Continuing route '{sticky_rule.name}' during scene cooldown.",
            sticky_cooldown_remaining=remaining,
            warning=classifier_warning,
        )

    return build_primary_execution(
        default_actor,
        default_clerk,
        source="primary",
        reason="",
        warning=classifier_warning,
    )


def resolve_chapter_routing_sync(
    *,
    turns: Sequence[TurnNodeRecord],
    routing_config: ModelRoutingConfig,
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
    routing_mode: str = "auto",
    routing_rule_id: str | None = None,
    steering_note: str = "",
) -> tuple[ResolvedRouteExecution, bool]:
    """Zero-LLM-call chapter routing resolver (inheritance + fast-triggers).

    Returns ``(execution, classification_deferred)`` where ``classification_deferred`` is True
    when ``routing_mode == 'auto'`` found no inherited/fast-trigger match and LLM rules exist.
    """
    if routing_mode == "primary":
        return (
            build_primary_execution(
                default_actor,
                default_clerk,
                source="turn_override",
                reason="Manual override to Primary model for chapter.",
            ),
            False,
        )
    if not routing_config.enabled:
        return (
            build_primary_execution(
                default_actor,
                default_clerk,
                source="turn_override" if routing_mode == "rule" else "primary",
                warning=(
                    "Situational Model Routing is disabled; using Primary model."
                    if routing_mode == "rule"
                    else None
                ),
            ),
            False,
        )
    if routing_mode == "rule":
        rule = find_rule_by_id(routing_config.rules, routing_rule_id)
        if rule is not None and rule.enabled:
            return (
                build_rule_execution(
                    rule,
                    default_actor=default_actor,
                    default_clerk=default_clerk,
                    source="turn_override",
                    confidence=1.0,
                    reason=f"Selected routing rule '{rule.name}' for chapter.",
                ),
                False,
            )
        return (
            build_primary_execution(
                default_actor,
                default_clerk,
                source="turn_override",
                warning="Selected chapter routing rule was not found or disabled; using Primary model.",
            ),
            False,
        )

    if not any(r.enabled for r in routing_config.rules):
        return build_primary_execution(default_actor, default_clerk, source="primary"), False

    matched_rule_ids = {
        t.routing.rule_id
        for t in turns
        if t.routing is not None and t.routing.rule_id
    }
    if matched_rule_ids:
        for strict_pass in (True, False):
            for rule in routing_config.rules:
                if (
                    rule.enabled
                    and bool(rule.strict_no_primary_fallback) is strict_pass
                    and rule.id in matched_rule_ids
                ):
                    return (
                        build_rule_execution(
                            rule,
                            default_actor=default_actor,
                            default_clerk=default_clerk,
                            source="chapter_inherited",
                            confidence=1.0,
                            reason=f"Inherited rule '{rule.name}' from turns in this chapter.",
                        ),
                        False,
                    )

    combined_text = "\n".join(
        part
        for part in [
            steering_note.strip(),
            *[t.user_message for t in turns if t.user_message],
        ]
        if part
    )
    fast_match = match_fast_trigger(
        routing_config.rules,
        user_message=combined_text,
        narrative_mode="standard",
    )
    if fast_match is not None:
        matched_rule, fast_reason = fast_match
        return (
            build_rule_execution(
                matched_rule,
                default_actor=default_actor,
                default_clerk=default_clerk,
                source="fast_trigger",
                confidence=1.0,
                reason=fast_reason,
            ),
            False,
        )

    has_llm_rules = bool(get_llm_scorable_rules(routing_config.rules))
    return build_primary_execution(default_actor, default_clerk, source="primary"), has_llm_rules


def build_chapter_routing_digest(
    turns: Sequence[TurnNodeRecord],
    *,
    steering_note: str = "",
    max_chars: int = 2400,
) -> str:
    """Construct a compact bounded digest of an unrouted chapter span for single-pass classification."""
    lines: list[str] = []
    if steering_note.strip():
        lines.append(f"Author Steering: {steering_note.strip()[:240]}")
    used = sum(len(line) for line in lines)
    for t in turns:
        if t.actor_id == "__arrival__":
            continue
        u = " ".join((t.user_message or "").split())[:140]
        p = " ".join((t.raw_prose or "").split())[:200]
        piece = f"Turn #{t.depth_index}: {u} -> {p}".strip()
        if used + len(piece) > max_chars and lines:
            break
        lines.append(piece[:max_chars])
        used += len(piece) + 1
    return "\n".join(lines)
