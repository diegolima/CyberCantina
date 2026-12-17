"""Shared execution context and resolution helpers for the Phase 5 clerk pipeline."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import re
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.engine.clerk.item_transfers import PendingLocationDrop

from app.config import AgentDispatchMode, ModelProfile
from app.db.repository import CantinaRepository
from app.engine.affective_engine import canonicalize_relational_events
from app.engine.appointment_extractor import extract_and_apply_dialogue_appointments
from app.engine.character_agent import run_character_post_turn_agent
from app.engine.clerk.episodic import summarize_turn_chunk_structured
from app.engine.llm_client import llm_client
from app.engine.mentions import DecomposedUserMessage
from app.engine.parties import find_member_party
from app.engine.routine_extractor import extract_party_routine_from_turn
from app.engine.spatial_geometry import CandidateKnownLocation
from app.engine.spatial_access import format_exit_access_tag, resolve_actor_edge_access
from app.schemas.actor_identity import party_contains_controlled_actor
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, ItemInstance, MemoryShard
from app.schemas.party import MovementPlan, PartyEventDelta
from app.schemas.spatial_links import MovementLinkOverride
from app.schemas.world import (
    LocationNode,
    LocationProp,
    LoreNode,
    NeighborLocationView,
    format_distance_meters,
    format_exit_travel_phrase,
)
from app.schemas.persona import PersonaItemInstance, PersonaRecord, PersonaTurnStateSnapshot
from app.schemas.physical import PhysicalStateResetReason
from app.schemas.turn import (
    ArbitrationRulingRecord,
    CharacterAgentDelta,
    DroppedItemPropRecord,
    EpisodicChunkLLMOutput,
    EpisodicChunkRecord,
    InventoryOperationSpec,
    ObjectiveTransitionRecord,
    PersonaGossipEvent,
    Phase4ProgressCallback,
    Phase4ProgressEvent,
    Phase5ProgressCallback,
    PlayerInventoryDelta,
    PropClaim,
    ResolvedItemTransfer,
    ResolvedSpatialAccessMutation,
    TurnNodeRecord,
    WorldPostTurnDelta,
    WorldStateSnapshot,
)


def format_clerk_neighbor_line(
    n: NeighborLocationView,
    *,
    active_location_id: str | None = None,
    edge_block_overrides: Mapping[str, bool] | None = None,
    player_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    player_bypass_links: Sequence[MovementLinkOverride] = (),
    escort_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    escort_bypass_links: Sequence[MovementLinkOverride] = (),
) -> str:
    """Format one neighbor exit line for the Phase 5 World Clerk prompt."""
    meta = [
        format_distance_meters(n.distance_meters),
        format_exit_travel_phrase(n.distance_meters, n.speed_modifier, n.travel_mode),
    ]
    if n.obstacles:
        meta.append(f"obstacles: {', '.join(n.obstacles)}")
    if active_location_id:
        res = resolve_actor_edge_access(
            active_location_id,
            n.destination.id,
            base_is_blocked=n.is_blocked,
            edge_block_overrides=edge_block_overrides,
            actor_items=player_items,
            actor_bypass_links=player_bypass_links,
            escort_items=escort_items,
            escort_bypass_links=escort_bypass_links,
        )
        tag = format_exit_access_tag(res)
        if tag:
            meta.append(tag)
    elif n.is_blocked:
        meta.append("BLOCKED")
    return (
        f"- [{n.compass_direction or 'N'}] id='{n.destination.id}': {n.destination.name} "
        f"(via {n.direction_label}; {'; '.join(meta)})"
    )


def resolve_character_agent_fn():
    """Resolve `run_character_post_turn_agent` honoring facade monkeypatches."""
    for mod_name in ("app.engine.phase5_clerk", "app.engine.phase4_clerk"):
        mod = sys.modules.get(mod_name)
        fn = getattr(mod, "run_character_post_turn_agent", None) if mod else None
        if fn is not None and fn is not run_character_post_turn_agent:
            return fn
    return run_character_post_turn_agent


def resolve_routine_extractor_fn():
    """Resolve `extract_party_routine_from_turn` honoring clerk.pipeline / facade monkeypatches."""
    for mod_name in (
        "app.engine.clerk.pipeline",
        "app.engine.phase5_clerk",
        "app.engine.phase4_clerk",
    ):
        mod = sys.modules.get(mod_name)
        fn = getattr(mod, "extract_party_routine_from_turn", None) if mod else None
        if fn is not None and fn is not extract_party_routine_from_turn:
            return fn
    return extract_party_routine_from_turn


def resolve_appointment_extractor_fn():
    """Resolve `extract_and_apply_dialogue_appointments` honoring clerk.pipeline / facade monkeypatches."""
    for mod_name in (
        "app.engine.clerk.pipeline",
        "app.engine.phase5_clerk",
        "app.engine.phase4_clerk",
    ):
        mod = sys.modules.get(mod_name)
        fn = getattr(mod, "extract_and_apply_dialogue_appointments", None) if mod else None
        if fn is not None and fn is not extract_and_apply_dialogue_appointments:
            return fn
    return extract_and_apply_dialogue_appointments


def resolve_summarize_chunk_structured_fn():
    """Resolve `summarize_turn_chunk_structured` honoring facade monkeypatches."""
    for mod_name in (
        "app.engine.clerk.pipeline",
        "app.engine.phase5_clerk",
        "app.engine.phase4_clerk",
    ):
        mod = sys.modules.get(mod_name)
        fn = getattr(mod, "summarize_turn_chunk_structured", None) if mod else None
        if fn is not None and fn is not summarize_turn_chunk_structured:
            return fn
    return summarize_turn_chunk_structured


def resolve_clerk_llm_client():
    """Resolve `llm_client` honoring facade monkeypatches on clerk/phase5/phase4 facades."""
    for mod_name in (
        "app.engine.clerk.pipeline",
        "app.engine.phase5_clerk",
        "app.engine.phase4_clerk",
    ):
        mod = sys.modules.get(mod_name)
        client = getattr(mod, "llm_client", None) if mod else None
        if client is not None and client is not llm_client:
            return client
    return llm_client


def should_fast_path_passive_bystander(
    character: CharacterRecord,
    *,
    completed_turn: TurnNodeRecord,
    decomposed_message: DecomposedUserMessage,
    has_mechanics_roll: bool,
    player_moved_location: bool,
    dormant_bundled_character_ids: set[str] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> bool:
    """Return True when a co-present bystander was completely unengaged and needs only deterministic CARE math."""
    if dormant_bundled_character_ids and character.id in dormant_bundled_character_ids:
        return True
    if completed_turn.actor_id in ("__narrator__", "__solo__", "__fast_travel__"):
        return True
    if character.id == completed_turn.actor_id:
        return False
    if completed_turn.pre_turn.party_action is not None:
        pa = completed_turn.pre_turn.party_action
        if character.id in (pa.target_character_ids or []):
            return False
        char_party = find_member_party(
            completed_turn.world_snapshot.parties or [], character.id
        )
        if char_party is not None and party_contains_controlled_actor(
            char_party.member_ids,
            active_pov_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        ):
            return False
    if character.id in decomposed_message.whispers_by_character_id:
        return False
    if has_mechanics_roll or player_moved_location:
        return False
    char_cog = (completed_turn.cognitions or {}).get(character.id)
    if char_cog is not None and not char_cog.skipped:
        return False

    combined_low = f"{decomposed_message.public_text}\n{completed_turn.raw_prose}".lower()
    full_name_low = character.name.strip().lower()
    if full_name_low and full_name_low in combined_low:
        return False
    first_tok = full_name_low.split()[0] if full_name_low.split() else ""
    if len(first_tok) >= 3 and re.search(rf"\b{re.escape(first_tok)}\b", combined_low):
        return False
    if character.id.lower() in combined_low:
        return False
    return True


@dataclass
class ClerkTurnContext:
    """Mutable working state threaded sequentially through Phase 5 clerk stages 0-5."""

    # Inputs
    repo: CantinaRepository
    campaign_id: str
    world_id: str
    character: CharacterRecord | None
    completed_turn: TurnNodeRecord
    active_location: LocationNode
    neighbors: list[NeighborLocationView]
    present_characters: list[CharacterRecord] | None = None
    all_participants: list[CharacterRecord] | None = None
    profile: ModelProfile | None = None
    dispatch_mode: AgentDispatchMode | None = None
    working_memory_turns: int | None = None
    ephemeral_lifespan_turns: int | None = None
    max_scene_flags: int | None = None
    post_turn_prompt_template: str | None = None
    improvise_location_prompt_template: str | None = None
    character_post_turn_prompt_template: str | None = None
    arbitration_prompt_template: str | None = None
    inventory_prompt_template: str | None = None
    summary_prompt_template: str | None = None
    memory_compaction_prompt_template: str | None = None
    routine_extractor_prompt_template: str | None = None
    appointment_extractor_prompt_template: str | None = None
    persona_snapshot: PersonaRecord | None = None
    current_player_state: PersonaTurnStateSnapshot | None = None
    newly_discovered_edge_ids: set[str] | None = None
    on_progress: Phase5ProgressCallback | Phase4ProgressCallback | None = None
    dormant_bundled_character_ids: set[str] = field(default_factory=set)
    pov_actor_id: str | None = None
    active_pov_actor_id: str | None = None
    persona_character_id: str | None = None

    def effective_pov_actor_id(self) -> str | None:
        return (
            (self.pov_actor_id or "").strip()
            or (getattr(self.completed_turn, "pov_actor_id", None) or "").strip()
            or (self.active_pov_actor_id or "").strip()
            or (self.persona_character_id or "").strip()
            or None
        )

    def is_persona_pov(self) -> bool:
        eff_pov = self.effective_pov_actor_id()
        return not eff_pov or (
            self.persona_character_id is not None and eff_pov == self.persona_character_id
        )

    def effective_controlled_persona_id(self) -> str | None:
        return self.persona_character_id if self.is_persona_pov() else None

    # Stage 0 derived setup & dispatch outputs
    clerk_prof: ModelProfile = None  # type: ignore[assignment]
    eff_dispatch: AgentDispatchMode = "parallel"
    is_narrator_turn: bool = False
    is_solo_turn: bool = False
    scene_characters: list[CharacterRecord] = field(default_factory=list)
    remote_comms_characters: list[CharacterRecord] = field(default_factory=list)
    remote_comms_medium: str = ""
    known_participants: list[CharacterRecord] = field(default_factory=list)
    branch_turns: list[TurnNodeRecord] = field(default_factory=list)
    valid_turn_ids: set[str] = field(default_factory=set)
    prior_branch_turns: list[TurnNodeRecord] = field(default_factory=list)
    prior_elapsed: int = 0
    eff_persona_name: str | None = None
    decomposed_msg: DecomposedUserMessage = None  # type: ignore[assignment]
    player_moved_intent: bool = False
    prev_states_by_char: dict[str, CharacterStateSnapshot] = field(default_factory=dict)
    raw_shards_by_char: dict[str, list[MemoryShard]] = field(default_factory=dict)
    active_shards_by_char: dict[str, list[MemoryShard]] = field(default_factory=dict)
    current_timestamp: str = ""
    current_time_str: str = ""
    prior_revealed_ids: list[str] = field(default_factory=list)
    prior_revealed_set: set[str] = field(default_factory=set)
    candidate_secrets: list[LoreNode] = field(default_factory=list)
    candidate_secret_map: dict[str, LoreNode] = field(default_factory=dict)
    world_for_secrets: Any = None
    gm_unlocked_spatial: bool = False
    auto_extract_enabled: bool = False
    auto_extract_appointments_enabled: bool = False
    candidate_known_locations: list[CandidateKnownLocation] = field(default_factory=list)
    visible_room_props: list[LocationProp] = field(default_factory=list)
    visible_prop_by_id: dict[str, LocationProp] = field(default_factory=dict)
    prev_player_stance: str = "unspecified"
    prev_player_context: str = ""
    world_system_prompt: str = ""
    world_user_prompt: str = ""
    fast_pathed_char_ids: set[str] = field(default_factory=set)
    existing_chunks: list[EpisodicChunkRecord] = field(default_factory=list)
    needs_chunk_summary: bool = False
    chunk_slice: list[TurnNodeRecord] = field(default_factory=list)
    char_name_map: dict[str, str] = field(default_factory=dict)
    char_aliases_map: dict[str, list[str]] = field(default_factory=dict)
    char_deltas: dict[str, CharacterAgentDelta] = field(default_factory=dict)
    summary_output: EpisodicChunkLLMOutput | None = None
    world_delta: WorldPostTurnDelta = None  # type: ignore[assignment]

    # Stage 1 spatial outputs
    new_location_id: str = ""
    valid_neighbor_ids: set[str] = field(default_factory=set)
    moved_neighbor: NeighborLocationView | None = None
    traversed_location_ids: list[str] = field(default_factory=list)
    min_travel_minutes: int = 0

    # Stage 2 clock, reveals & props outputs
    new_timestamp: str = ""
    turn_elapsed: int = 0
    new_campaign_elapsed: int = 0
    is_static_describe: bool = False
    location_changed: bool = False
    world_rec: Any = None
    first_visit_cards: list[Any] = field(default_factory=list)
    first_visit_media: list[Any] = field(default_factory=list)
    newly_revealed_ids: list[str] = field(default_factory=list)
    validated_claimed_props: list[PropClaim] = field(default_factory=list)
    claimed_props_by_holder: dict[str, list[LocationProp]] = field(default_factory=dict)
    world_delta_used_live_llm: bool = False
    inventory_clerk_ran: bool = False
    inventory_clerk_ops: list[InventoryOperationSpec] = field(default_factory=list)
    seized_from_me_by_holder: dict[str, list[str]] = field(default_factory=dict)
    player_consumed_item_ids: set[str] = field(default_factory=set)
    player_claimed_prop_equipped_ids: set[str] = field(default_factory=set)
    npc_claimed_prop_equipped_ids: dict[str, set[str]] = field(default_factory=dict)
    player_acquired_inventory_items: list[PersonaItemInstance] = field(default_factory=list)
    player_acquired_equipped_items: list[PersonaItemInstance] = field(default_factory=list)
    player_equip_item_ids: set[str] = field(default_factory=set)
    player_unequip_item_ids: set[str] = field(default_factory=set)
    player_items_equipped: list[str] = field(default_factory=list)
    player_items_unequipped: list[str] = field(default_factory=list)
    player_items_obtained: list[str] = field(default_factory=list)
    player_items_removed: list[str] = field(default_factory=list)
    player_items_consumed: list[str] = field(default_factory=list)
    npc_consumed_ids_by_char: dict[str, set[str]] = field(default_factory=dict)
    npc_acquired_inventory_by_char: dict[str, list[ItemInstance]] = field(default_factory=dict)
    npc_acquired_equipped_by_char: dict[str, list[ItemInstance]] = field(default_factory=dict)
    npc_equip_ids_by_char: dict[str, set[str]] = field(default_factory=dict)
    npc_unequip_ids_by_char: dict[str, set[str]] = field(default_factory=dict)
    validated_item_transfers: list[ResolvedItemTransfer] = field(default_factory=list)
    transferred_out_ids_by_holder: dict[str, set[str]] = field(default_factory=dict)
    transferred_in_items_by_holder: dict[str, list[ItemInstance | PersonaItemInstance]] = field(default_factory=dict)
    pending_location_drops: list[PendingLocationDrop] = field(default_factory=list)
    whisper_secret_player_unlocks: list[tuple[str, str, str]] = field(default_factory=list)
    dropped_item_props: list[DroppedItemPropRecord] = field(default_factory=list)
    updated_world_snapshot: WorldStateSnapshot = None  # type: ignore[assignment]

    # Stage 3 arbitration & party reconciliation outputs
    arbitration_notes: list[str] = field(default_factory=list)
    arbitration_rulings: list[ArbitrationRulingRecord] = field(default_factory=list)
    all_char_locations: dict[str, str] = field(default_factory=dict)
    prior_char_movement_plans: dict[str, MovementPlan | None] = field(default_factory=dict)
    phase5_char_plans: dict[str, MovementPlan | None] = field(default_factory=dict)
    pre_on_scene_party_ids: set[str] = field(default_factory=set)
    pre_on_scene_char_ids: set[str] = field(default_factory=set)
    excused_departed_party_ids: set[str] = field(default_factory=set)
    excused_departed_char_ids: set[str] = field(default_factory=set)
    excused_in_transit_char_ids: set[str] = field(default_factory=set)
    resolved_end_locs: dict[str, str] = field(default_factory=dict)
    party_event_delta: PartyEventDelta | None = None

    # Stage 4 character states, movement & gossip outputs
    updated_states_by_char: dict[str, CharacterStateSnapshot] = field(default_factory=dict)
    remote_comms_recaps: dict[str, str] = field(default_factory=dict)
    threshold_characters: list[CharacterRecord] = field(default_factory=list)
    threshold_recaps: dict[str, str] = field(default_factory=dict)
    threshold_skip_party_ids: set[str] = field(default_factory=set)
    threshold_skip_char_ids: set[str] = field(default_factory=set)
    physical_reset_reasons: dict[str, PhysicalStateResetReason] = field(default_factory=dict)
    player_state_settled: bool = False
    resolved_player_stance: str = "unspecified"
    resolved_player_context: str = ""
    claimed_player_items: list[PersonaItemInstance] = field(default_factory=list)
    removed_player_item_ids: set[str] | None = None
    player_inventory_delta: PlayerInventoryDelta | None = None
    spatial_access_changes: list[ResolvedSpatialAccessMutation] = field(default_factory=list)
    objective_transitions: dict[str, ObjectiveTransitionRecord] = field(default_factory=dict)
    verified_gossip: list[PersonaGossipEvent] = field(default_factory=list)
    appointment_miss_memory_char_ids: set[str] = field(default_factory=set)
    appointment_history_rows: list[dict[str, Any]] = field(default_factory=list)

    async def emit_progress(self, event: Phase4ProgressEvent) -> None:
        """Emit a Phase 4/5 progress event when an `on_progress` hook is registered."""
        if self.on_progress is not None:
            await self.on_progress(event)

    def populate_character_lookup_maps(self, eff_pov: str | None) -> None:
        """Populate canonical ID -> display name and address alias lookup maps."""
        self.char_name_map = {c.id: c.name for c in self.known_participants}
        if self.character is not None:
            self.char_name_map[self.character.id] = self.character.name
        if eff_pov and self.eff_persona_name and eff_pov not in self.char_name_map:
            self.char_name_map[eff_pov] = self.eff_persona_name
        self.char_aliases_map = {
            c.id: list(c.address_aliases)
            for c in self.known_participants
            if c.address_aliases
        }


def canonicalize_clerk_char_relational_events(
    ctx: ClerkTurnContext,
    ch: CharacterRecord,
    delta: CharacterAgentDelta,
    *,
    allowed_target_ids: set[str],
    primary_target_id: str,
) -> CharacterAgentDelta:
    """Canonicalize `delta.relational_events` targets and sync `ctx.char_deltas[ch.id]`."""
    canon_events = canonicalize_relational_events(
        delta.relational_events,
        self_id=ch.id,
        self_name=ch.name,
        persona_name=ctx.eff_persona_name,
        allowed_target_ids=allowed_target_ids,
        character_name_map=ctx.char_name_map,
        character_aliases_map=ctx.char_aliases_map,
        primary_target_id=primary_target_id,
    )
    if canon_events != list(delta.relational_events):
        delta = delta.model_copy(update={"relational_events": canon_events})
        ctx.char_deltas[ch.id] = delta
    return delta
