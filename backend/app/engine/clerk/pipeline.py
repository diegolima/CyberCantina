"""Phase 5 async post-turn clerk orchestrator and passive bystander fast-pathing."""

from __future__ import annotations

from app.config import AgentDispatchMode, ModelProfile
from app.db.repository import CantinaRepository
from app.engine.appointment_extractor import extract_and_apply_dialogue_appointments
from app.engine.character_agent import run_character_post_turn_agent
from app.engine.clerk.context import (
    ClerkTurnContext,
    resolve_appointment_extractor_fn as _resolve_appointment_extractor_fn,
    resolve_character_agent_fn as _resolve_character_agent_fn,
    resolve_routine_extractor_fn as _resolve_routine_extractor_fn,
    should_fast_path_passive_bystander,
)
from app.engine.clerk.episodic import summarize_turn_chunk_structured
from app.engine.clerk.objectives import (
    _arc_objective_content_tokens,
    is_character_objective_disrupted as _is_character_objective_disrupted,
    resolve_post_turn_arc_objective,
)
from app.engine.clerk.stage0_dispatch import (
    dispatch_clerk_and_character_agents,
    prepare_clerk_context,
)
from app.engine.clerk.stage1_spatial import resolve_spatial_transition
from app.engine.clerk.stage2_clock_reveals_props import resolve_clock_reveals_and_props
from app.engine.clerk.stage3_inventory_parties import (
    arbitrate_inventory_and_reconcile_parties,
)
from app.engine.clerk.stage4_characters import reconcile_character_states_with_care
from app.engine.clerk.spatial_access_mutations import (
    apply_spatial_access_mutations,
    settle_player_post_turn_state,
)
from app.engine.clerk.stage4_movement_gossip import advance_movements_routines_and_gossip
from app.engine.clerk.stage5_memories_events_indexing import persist_and_index_turn_post_clerk
from app.engine.clerk.threshold import (
    apply_threshold_spatial_override_before_stage1,
    reconcile_threshold_post_turn,
)
from app.engine.llm_client import llm_client
from app.engine.routine_extractor import extract_party_routine_from_turn
from app.schemas.character import CharacterRecord
from app.schemas.persona import PersonaRecord, PersonaTurnStateSnapshot
from app.schemas.turn import (
    EpisodicChunkRecord,
    Phase4ProgressCallback,
    Phase5ProgressCallback,
    TurnNodeRecord,
)
from app.schemas.world import LocationNode, NeighborLocationView

__all__ = [
    "_arc_objective_content_tokens",
    "_is_character_objective_disrupted",
    "_resolve_appointment_extractor_fn",
    "_resolve_character_agent_fn",
    "_resolve_routine_extractor_fn",
    "extract_and_apply_dialogue_appointments",
    "extract_party_routine_from_turn",
    "llm_client",
    "resolve_post_turn_arc_objective",
    "run_character_post_turn_agent",
    "run_phase5_post_turn_clerk",
    "should_fast_path_passive_bystander",
    "summarize_turn_chunk_structured",
]


async def run_phase5_post_turn_clerk(
    *,
    repo: CantinaRepository,
    campaign_id: str,
    world_id: str,
    character: CharacterRecord | None,
    completed_turn: TurnNodeRecord,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    present_characters: list[CharacterRecord] | None = None,
    all_participants: list[CharacterRecord] | None = None,
    profile: ModelProfile | None = None,
    dispatch_mode: AgentDispatchMode | None = None,
    working_memory_turns: int | None = None,
    ephemeral_lifespan_turns: int | None = None,
    max_scene_flags: int | None = None,
    post_turn_prompt_template: str | None = None,
    improvise_location_prompt_template: str | None = None,
    character_post_turn_prompt_template: str | None = None,
    arbitration_prompt_template: str | None = None,
    inventory_prompt_template: str | None = None,
    summary_prompt_template: str | None = None,
    memory_compaction_prompt_template: str | None = None,
    routine_extractor_prompt_template: str | None = None,
    appointment_extractor_prompt_template: str | None = None,
    persona_snapshot: PersonaRecord | None = None,
    current_player_state: PersonaTurnStateSnapshot | None = None,
    newly_discovered_edge_ids: set[str] | None = None,
    on_progress: Phase5ProgressCallback | Phase4ProgressCallback | None = None,
    dormant_bundled_character_ids: set[str] | None = None,
    pov_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[TurnNodeRecord, list[EpisodicChunkRecord]]:
    """Phase 5: Async Post-Turn Global World Clerk + Character State Agents & Arbitration."""
    ctx = ClerkTurnContext(
        repo=repo,
        campaign_id=campaign_id,
        world_id=world_id,
        character=character,
        completed_turn=completed_turn,
        active_location=active_location,
        neighbors=neighbors,
        present_characters=present_characters,
        all_participants=all_participants,
        profile=profile,
        dispatch_mode=dispatch_mode,
        working_memory_turns=working_memory_turns,
        ephemeral_lifespan_turns=ephemeral_lifespan_turns,
        max_scene_flags=max_scene_flags,
        post_turn_prompt_template=post_turn_prompt_template,
        inventory_prompt_template=inventory_prompt_template,
        improvise_location_prompt_template=improvise_location_prompt_template,
        character_post_turn_prompt_template=character_post_turn_prompt_template,
        arbitration_prompt_template=arbitration_prompt_template,
        summary_prompt_template=summary_prompt_template,
        memory_compaction_prompt_template=memory_compaction_prompt_template,
        routine_extractor_prompt_template=routine_extractor_prompt_template,
        appointment_extractor_prompt_template=appointment_extractor_prompt_template,
        persona_snapshot=persona_snapshot,
        current_player_state=current_player_state,
        newly_discovered_edge_ids=newly_discovered_edge_ids,
        on_progress=on_progress,
        dormant_bundled_character_ids=set(dormant_bundled_character_ids or ()),
        pov_actor_id=pov_actor_id,
        persona_character_id=persona_character_id,
    )
    await prepare_clerk_context(ctx)
    await dispatch_clerk_and_character_agents(ctx)
    apply_threshold_spatial_override_before_stage1(ctx)
    resolve_spatial_transition(ctx)
    resolve_clock_reveals_and_props(ctx)
    await arbitrate_inventory_and_reconcile_parties(ctx)
    reconcile_character_states_with_care(ctx)
    settle_player_post_turn_state(ctx)
    apply_spatial_access_mutations(ctx)
    reconcile_threshold_post_turn(ctx)
    await advance_movements_routines_and_gossip(ctx)
    return await persist_and_index_turn_post_clerk(ctx)
