"""Phase 1: Auxiliary Pre-Turn Analyzer & Native RNG/Dice Mechanics Resolver."""

from __future__ import annotations

import random

from app.engine.llm_client import llm_client
from app.engine.phase1_pre.analysis import run_phase1_pre_analysis
from app.engine.phase1_pre.disclosures_and_dice import (
    build_tier_directives,
    classify_outcome_tier,
    detect_persona_disclosures,
    detect_persona_disclosures_token_matching,
    is_verbal_social_skill,
    resolve_character_dice_checks,
    resolve_dice_check,
    select_speaker_order,
)
from app.engine.phase1_pre.heuristics import (
    PHASE1_KNOWN_ENTITIES_LIMIT,
    _build_heuristic_llm_output,
    detect_schedule_query_heuristic,
    heuristic_pre_turn_analysis,
    select_prioritized_known_entities,
)
from app.engine.phase1_pre.threshold import (
    collect_adjacent_threshold_character_ids,
    collect_waiting_visitor_targets,
    get_blocked_visible_neighbors,
    parse_knock_slash_command,
    resolve_phase1_threshold_targets,
)

__all__ = [
    "PHASE1_KNOWN_ENTITIES_LIMIT",
    "_build_heuristic_llm_output",
    "build_tier_directives",
    "classify_outcome_tier",
    "detect_persona_disclosures",
    "detect_persona_disclosures_token_matching",
    "detect_schedule_query_heuristic",
    "heuristic_pre_turn_analysis",
    "is_verbal_social_skill",
    "llm_client",
    "random",
    "resolve_character_dice_checks",
    "resolve_dice_check",
    "run_phase1_pre_analysis",
    "select_prioritized_known_entities",
    "select_speaker_order",
    "collect_adjacent_threshold_character_ids",
    "collect_waiting_visitor_targets",
    "get_blocked_visible_neighbors",
    "parse_knock_slash_command",
    "resolve_phase1_threshold_targets",
]
