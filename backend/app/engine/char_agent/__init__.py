"""Character Post-Turn State & Inventory Arbitration package.

Submodules:
- `matching`: Word-bounded item matching, alias resolution, and mood/stance normalization
- `inventory`: Permanent item lock enforcement and multi-character custody dispute detection
- `runner`: Per-character post-turn extraction and two-tier conflict arbitration
"""

from __future__ import annotations

from app.engine.char_agent.matching import (
    logger,
    _TRAILING_FILLER_WORDS,
    _LEADING_FILLER_WORDS,
    _GENERIC_ITEM_ADJECTIVES,
    _USER_ALIASES,
    _NARRATOR_ALIASES,
    _ITEM_ARTICLES,
    normalize_inventory_item,
    clean_equipped_display_label,
    _significant_item_tokens,
    item_names_match_word_bounded,
    items_near_duplicate,
    matches_inventory_query,
    match_best_item_instance,
    normalize_mood_label,
    _clamp_sentence,
    normalize_relational_event_targets,
    normalize_stance_updates,
    format_relationship_notes_for_prompt,
)
from app.engine.char_agent.inventory import (
    enforce_permanent_item_locks,
    collect_relinquished_item_instances,
    _consume_donated_instance,
    apply_character_inventory_delta,
    ContestedItemCase,
    detect_inventory_disputes,
    resolve_roll_for_character,
    _heuristic_arbitrate_case,
    arbitrate_inventory_disputes_detailed,
    arbitrate_inventory_disputes,
)
from app.engine.char_agent.agent import (
    _extract_scoped_heuristic_inventory,
    heuristic_character_agent_delta,
    run_character_post_turn_agent,
)
from app.engine.char_agent.remote_comms import (
    heuristic_remote_character_agent_delta,
    run_remote_character_post_turn_agent,
)

__all__ = [
    "logger",
    "_TRAILING_FILLER_WORDS",
    "_LEADING_FILLER_WORDS",
    "_GENERIC_ITEM_ADJECTIVES",
    "_USER_ALIASES",
    "_NARRATOR_ALIASES",
    "_ITEM_ARTICLES",
    "normalize_inventory_item",
    "clean_equipped_display_label",
    "_significant_item_tokens",
    "item_names_match_word_bounded",
    "items_near_duplicate",
    "matches_inventory_query",
    "match_best_item_instance",
    "normalize_mood_label",
    "_clamp_sentence",
    "normalize_relational_event_targets",
    "normalize_stance_updates",
    "format_relationship_notes_for_prompt",
    "enforce_permanent_item_locks",
    "collect_relinquished_item_instances",
    "_consume_donated_instance",
    "apply_character_inventory_delta",
    "ContestedItemCase",
    "detect_inventory_disputes",
    "resolve_roll_for_character",
    "_heuristic_arbitrate_case",
    "arbitrate_inventory_disputes_detailed",
    "arbitrate_inventory_disputes",
    "_extract_scoped_heuristic_inventory",
    "heuristic_character_agent_delta",
    "heuristic_remote_character_agent_delta",
    "run_character_post_turn_agent",
    "run_remote_character_post_turn_agent",
]
