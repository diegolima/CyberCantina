"""Chapter novelization routing precedence, chapter-default execution, and digest builder."""

from __future__ import annotations

from collections.abc import Sequence

from app.config import ModelProfile, ModelRoutingConfig
from app.engine.model_router import (
    ResolvedRouteExecution,
    build_primary_execution,
    build_rule_execution,
    find_rule_by_id,
    get_llm_scorable_rules,
    match_fast_trigger,
)
from app.schemas.routing import (
    RoutingClassifierMode,
    RoutingMatchSource,
    RuleClassificationSnapshot,
    TurnRoutingDecision,
)
from app.schemas.turn import SYNTHETIC_WAYPOINT_ACTORS, TurnNodeRecord


def build_chapter_default_execution(
    chapter_actor: ModelProfile,
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
    *,
    source: RoutingMatchSource = "chapter_default",
    reason: str = "Using dedicated Chapter Novelization model.",
    warning: str | None = None,
    classification_scores: Sequence[RuleClassificationSnapshot] = (),
    classifier_mode: RoutingClassifierMode | None = None,
    classifier_model: str | None = None,
    classifier_latency_ms: int | None = None,
) -> ResolvedRouteExecution:
    """Build a ResolvedRouteExecution targeting the optional Chapter Novelization model override."""
    if chapter_actor.provider_id and chapter_actor.resolved is None:
        return build_primary_execution(
            default_actor,
            default_clerk,
            source="primary",
            reason="",
            warning=warning
            or "Configured Chapter Model provider is unavailable; using Primary model.",
            classification_scores=classification_scores,
            classifier_mode=classifier_mode,
            classifier_model=classifier_model,
            classifier_latency_ms=classifier_latency_ms,
        )
    resolved_ep = chapter_actor.resolved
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
            actor_model=chapter_actor.model,
            actor_provider_name=resolved_ep.provider_name if resolved_ep else None,
            actor_provider_color=resolved_ep.provider_color if resolved_ep else None,
            clerk_swapped=False,
            classification_scores=list(classification_scores),
            classifier_mode=classifier_mode,
            classifier_model=classifier_model,
            classifier_latency_ms=classifier_latency_ms,
        ),
        actor_profile=chapter_actor,
        clerk_profile=default_clerk,
        prompt_addendum="",
        matched_rule=None,
    )


def _build_chapter_baseline_execution(
    *,
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
    chapter_default_actor: ModelProfile | None = None,
    warning: str | None = None,
) -> ResolvedRouteExecution:
    if chapter_default_actor is not None:
        return build_chapter_default_execution(
            chapter_default_actor,
            default_actor,
            default_clerk,
            source="chapter_default",
            reason="Using dedicated Chapter Novelization model.",
            warning=warning,
        )
    return build_primary_execution(
        default_actor,
        default_clerk,
        source="primary",
        reason="",
        warning=warning,
    )


def _resolve_inherited_chapter_rule(
    turns: Sequence[TurnNodeRecord],
    routing_config: ModelRoutingConfig,
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
) -> ResolvedRouteExecution | None:
    matched_rule_ids = {
        t.routing.rule_id
        for t in turns
        if t.routing is not None and t.routing.rule_id
    }
    if not matched_rule_ids:
        return None
    for strict_pass in (True, False):
        for rule in routing_config.rules:
            if (
                rule.enabled
                and bool(rule.strict_no_primary_fallback) is strict_pass
                and rule.id in matched_rule_ids
            ):
                return build_rule_execution(
                    rule,
                    default_actor=default_actor,
                    default_clerk=default_clerk,
                    source="chapter_inherited",
                    confidence=1.0,
                    reason=f"Inherited rule '{rule.name}' from turns in this chapter.",
                )
    return None


def resolve_chapter_routing_sync(
    *,
    turns: Sequence[TurnNodeRecord],
    routing_config: ModelRoutingConfig,
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
    chapter_default_actor: ModelProfile | None = None,
    routing_mode: str = "auto",
    routing_rule_id: str | None = None,
    steering_note: str = "",
) -> tuple[ResolvedRouteExecution, bool]:
    """Zero-LLM-call chapter routing resolver (overrides, inheritance, fast-triggers, chapter default).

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
    if routing_mode == "chapter_default":
        if chapter_default_actor is not None:
            return (
                build_chapter_default_execution(
                    chapter_default_actor,
                    default_actor,
                    default_clerk,
                    source="turn_override",
                    reason="Manual selection of Chapter Novelization model.",
                ),
                False,
            )
        return (
            build_primary_execution(
                default_actor,
                default_clerk,
                source="turn_override",
                warning="No Chapter Novelization model is configured; using Primary model.",
            ),
            False,
        )
    if not routing_config.enabled:
        return (
            _build_chapter_baseline_execution(
                default_actor=default_actor,
                default_clerk=default_clerk,
                chapter_default_actor=chapter_default_actor,
                warning=(
                    "Situational Model Routing is disabled; using fallback model."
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
            _build_chapter_baseline_execution(
                default_actor=default_actor,
                default_clerk=default_clerk,
                chapter_default_actor=chapter_default_actor,
                warning="Selected chapter routing rule was not found or disabled; using fallback model.",
            ),
            False,
        )

    if not any(r.enabled for r in routing_config.rules):
        return (
            _build_chapter_baseline_execution(
                default_actor=default_actor,
                default_clerk=default_clerk,
                chapter_default_actor=chapter_default_actor,
            ),
            False,
        )

    inherited = _resolve_inherited_chapter_rule(
        turns, routing_config, default_actor, default_clerk
    )
    if inherited is not None:
        return inherited, False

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
                classifier_mode="skipped",
            ),
            False,
        )

    has_llm_rules = bool(get_llm_scorable_rules(routing_config.rules))
    return (
        _build_chapter_baseline_execution(
            default_actor=default_actor,
            default_clerk=default_clerk,
            chapter_default_actor=chapter_default_actor,
        ),
        has_llm_rules,
    )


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
        if t.actor_id in SYNTHETIC_WAYPOINT_ACTORS:
            continue
        u = " ".join((t.user_message or "").split())[:140]
        p = " ".join((t.raw_prose or "").split())[:200]
        piece = f"Turn #{t.depth_index}: {u} -> {p}".strip()
        if used + len(piece) > max_chars and lines:
            break
        lines.append(piece[:max_chars])
        used += len(piece) + 1
    return "\n".join(lines)
