"""Post-turn character Arc Objective transition guardrails."""

from __future__ import annotations

import re

from app.schemas.character import CharacterObjective, sanitize_character_markup
from app.schemas.turn import CharacterAgentDelta, ObjectiveTransitionRecord

_ARC_OBJ_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "into", "onto", "that", "this", "have",
        "will", "been", "being", "about", "after", "before", "under", "over",
        "through", "while", "where", "when", "what", "which", "their", "there",
        "them", "they", "your", "ours", "her", "his", "its", "out", "off", "all",
        "any", "but", "not", "can", "could", "would", "should", "must", "still",
        "just", "now", "via",
    }
)


def _arc_objective_content_tokens(text: str) -> set[str]:
    """Extract lowercase content tokens (>= 3 chars, excluding stopwords) for objective continuity checks."""
    return {
        tok
        for tok in re.findall(r"[a-z0-9]{3,}", text.lower())
        if tok not in _ARC_OBJ_STOPWORDS
    }


def is_character_objective_disrupted(
    delta: CharacterAgentDelta,
    *,
    major_event_fired: bool,
) -> bool:
    """Return True when a Major Event or severe CARE shock justifies pivoting an active Arc Objective."""
    if major_event_fired:
        return True
    if any(m.significance in ("trauma", "betrayal") for m in (delta.new_memories or [])):
        return True
    if any(ev.grievance_shift == "grave_wrong" for ev in (delta.relational_events or [])):
        return True
    if delta.goal_congruence == "strong_neg" and (
        delta.scene_threat in ("high", "critical")
        or delta.scene_surprise in ("high", "extreme")
    ):
        return True
    return False


def _keep_objective_delta(delta: CharacterAgentDelta) -> CharacterAgentDelta:
    return delta.model_copy(
        update={
            "objective_action": "keep",
            "objective_summary": None,
            "objective_deadline_cue": None,
        }
    )


def _handle_set_objective(
    prev_objective: CharacterObjective | None,
    delta: CharacterAgentDelta,
    *,
    clean_sum: str,
    clean_dl: str | None,
    turn_depth: int,
    disruption_triggered: bool,
) -> tuple[CharacterObjective | None, ObjectiveTransitionRecord | None, CharacterAgentDelta]:
    if not clean_sum or (prev_objective is not None and not disruption_triggered):
        return prev_objective, None, _keep_objective_delta(delta)
    new_obj = CharacterObjective(
        summary=clean_sum,
        deadline_cue=clean_dl,
        set_at_turn_depth=max(0, int(turn_depth)),
    )
    return (
        new_obj,
        ObjectiveTransitionRecord(
            action="set",
            previous_objective=prev_objective,
            new_objective=new_obj,
            disruption_triggered=disruption_triggered,
        ),
        delta.model_copy(
            update={
                "objective_action": "set",
                "objective_summary": new_obj.summary,
                "objective_deadline_cue": new_obj.deadline_cue,
            }
        ),
    )


def _handle_refine_objective(
    prev_objective: CharacterObjective | None,
    delta: CharacterAgentDelta,
    *,
    clean_sum: str,
    clean_dl: str | None,
    disruption_triggered: bool,
) -> tuple[CharacterObjective | None, ObjectiveTransitionRecord | None, CharacterAgentDelta]:
    if prev_objective is None or not clean_sum:
        return prev_objective, None, _keep_objective_delta(delta)
    if not disruption_triggered:
        prev_tokens = _arc_objective_content_tokens(prev_objective.summary)
        cand_tokens = _arc_objective_content_tokens(clean_sum)
        if prev_tokens and cand_tokens and not (prev_tokens & cand_tokens):
            return prev_objective, None, _keep_objective_delta(delta)
    eff_dl = clean_dl if clean_dl is not None else prev_objective.deadline_cue
    if clean_sum == prev_objective.summary and eff_dl == prev_objective.deadline_cue:
        return prev_objective, None, _keep_objective_delta(delta)
    new_obj = CharacterObjective(
        summary=clean_sum,
        deadline_cue=eff_dl,
        set_at_turn_depth=prev_objective.set_at_turn_depth,
    )
    return (
        new_obj,
        ObjectiveTransitionRecord(
            action="refine",
            previous_objective=prev_objective,
            new_objective=new_obj,
            disruption_triggered=disruption_triggered,
        ),
        delta.model_copy(
            update={
                "objective_action": "refine",
                "objective_summary": new_obj.summary,
                "objective_deadline_cue": new_obj.deadline_cue,
            }
        ),
    )


def resolve_post_turn_arc_objective(
    prev_objective: CharacterObjective | None,
    delta: CharacterAgentDelta,
    *,
    turn_depth: int,
    disruption_triggered: bool,
    roll_outcome: str | None = None,
) -> tuple[CharacterObjective | None, ObjectiveTransitionRecord | None, CharacterAgentDelta]:
    """Resolve post-turn Arc Objective transitions with deterministic anti-churn guardrails."""
    action = getattr(delta, "objective_action", "keep") or "keep"
    raw_sum = getattr(delta, "objective_summary", None)
    raw_dl = getattr(delta, "objective_deadline_cue", None)
    clean_sum = (
        sanitize_character_markup(raw_sum, single_line=True)[:240].strip()
        if isinstance(raw_sum, str) and raw_sum.strip()
        else ""
    )
    clean_dl = (
        sanitize_character_markup(raw_dl, single_line=True)[:80].strip()
        if isinstance(raw_dl, str) and raw_dl.strip()
        else None
    )

    if action == "keep":
        return prev_objective, None, delta
    if action == "set":
        return _handle_set_objective(
            prev_objective,
            delta,
            clean_sum=clean_sum,
            clean_dl=clean_dl,
            turn_depth=turn_depth,
            disruption_triggered=disruption_triggered,
        )
    if action == "refine":
        return _handle_refine_objective(
            prev_objective,
            delta,
            clean_sum=clean_sum,
            clean_dl=clean_dl,
            disruption_triggered=disruption_triggered,
        )

    # action in ("complete", "abandon")
    if prev_objective is None:
        return None, None, _keep_objective_delta(delta)
    if action == "abandon":
        obj_age = max(0, int(turn_depth) - int(prev_objective.set_at_turn_depth))
        has_failure_signal = (
            getattr(delta, "goal_congruence", "neutral") == "strong_neg"
            or roll_outcome in ("Critical Failure", "Failure with Consequences")
        )
        if not (disruption_triggered or obj_age >= 3 or has_failure_signal):
            return prev_objective, None, _keep_objective_delta(delta)
    return (
        None,
        ObjectiveTransitionRecord(
            action=action,
            previous_objective=prev_objective,
            new_objective=None,
            disruption_triggered=disruption_triggered,
        ),
        delta.model_copy(
            update={
                "objective_action": action,
                "objective_summary": None,
                "objective_deadline_cue": None,
            }
        ),
    )
