"""Campaign Management, Turn Streaming & Spatial State API Router.

Domain route modules live under ``app.routers.campaign_routes``; this module remains a
backwards-compatible router & test-patch facade."""

from __future__ import annotations

from app.auth import get_current_user  # noqa: F401
from app.config import settings  # noqa: F401
from app.db.repository import UNSET  # noqa: F401
from app.dependencies import (
    get_effective_agent_dispatch_mode,
    get_effective_persona_disclosure_mode,
    get_effective_user_model_settings,
    get_repo,
    resolve_effective_models,
    resolve_gm_profile,
    run_entity_pruner,
)  # noqa: F401
from app.engine.llm_client import llm_client  # noqa: F401
from app.engine.affective_engine import (
    compute_provisional_cognition_preview,
    ensure_snapshot_care_state,
    materialize_snapshot_with_care,
)  # noqa: F401
from app.engine.mentions import decompose_user_message  # noqa: F401
from app.engine.phase1_pre import run_phase1_pre_analysis  # noqa: F401
from app.engine.phase2_context import (
    assemble_four_zone_messages,
    resolve_actor_context_ceiling,
    resolve_character_previous_state,
    resolve_phase2_turn_context,
    was_character_present_on_turn,
)  # noqa: F401
from app.engine.phase3_actor import generate_clerk_cognition, stream_phase3_actor  # noqa: F401
from app.engine.phase3_cognition import run_phase3_multi_cognition  # noqa: F401
from app.engine.phase4_prose import stream_phase4_prose  # noqa: F401
from app.engine.phase5_clerk import run_phase5_post_turn_clerk  # noqa: F401
from app.engine.phase4_clerk import run_phase4_post_turn_clerk  # noqa: F401
from app.engine.phase5_clerk import summarize_turn_for_bookmark  # noqa: F401
from app.engine.clerk_placement import generate_clerk_starting_placement  # noqa: F401
from app.prompts.defaults import (  # noqa: F401
    PROMPT_KEY_CLERK_BOOKMARK_SUMMARY,
    PROMPT_KEY_CLERK_WORLD_START_PLACEMENT,
)
from app.providers.local_relay import RelayRemoteError, RelayUnavailableError  # noqa: F401
from app.schemas.auth import UserProfile  # noqa: F401
from app.schemas.party import StartingNpcPartySpec  # noqa: F401
from app.schemas.persona import PersonaRecord, PersonaTurnStateSnapshot  # noqa: F401
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    ItemFlag,
    MemoryShard,
    format_item_names,
)  # noqa: F401
from app.schemas.turn import (
    CampaignCharacterMemoriesUpdateRequest,
    CampaignMapUpdatePayload,
    CampaignRecord,
    CampaignStateBundle,
    MechanicsTrigger,
    Phase3ProgressEvent,
    Phase4ProgressEvent,
    Phase5ProgressEvent,
    PreTurnAnalysis,
    RecalledMemoryItem,
    TurnSubmitRequest,
    WorldStateSnapshot,
)  # noqa: F401
from app.security.log_sanitize import sanitize_log_value  # noqa: F401
from app.schemas.world import (
    CampaignContainerLoreUpdatePayload,
    CampaignLocationLoreUpdatePayload,
)  # noqa: F401

from app.routers.campaign_routes.schemas_and_gate import (  # noqa: F401
    MovementPlanUpdateRequest,
    logger,
    router,
    CampaignCreateRequest,
    CampaignAddCharacterRequest,
    BranchCheckoutRequest,
    LocationOverrideRequest,
    CharacterLocationOverrideRequest,
    PartyLocationOverrideRequest,
    PartyCreateRequest,
    ItemEquipToggleRequest,
    PersonaItemActionRequest,
    LinkedLocationCreateRequest,
    CampaignEdgeCreateRequest,
    CampaignEdgeDistanceUpdateRequest,
    CampaignEdgeBranchLockRequest,
    CampaignPlayerAccessUpdateRequest,
    CampaignEdgeUpdateRequest,
    CampaignEdgeRevealRequest,
    CampaignWorldSettingsPatchRequest,
    CampaignWorldLoreUpdateRequest,
    CampaignWorldLoreEntryUpsertRequest,
    CampaignWorldLoreEntryUpsertResponse,
    CampaignLoreRevealRequest,
    CampaignMajorEventUpdateRequest,
    TurnBookmarkUpdateRequest,
    TurnBookmarkSummaryResponse,
    CampaignTurnGate,
    campaign_turn_gate,
)
from app.routers.campaign_routes.guards import (  # noqa: F401
    arequire_owned_campaign,
    campaign_error_boundary,
    campaign_turn_lock,
    owned_campaign_turn_lock,
    require_owned_campaign,
)
from app.routers.campaign_routes.crud_and_state import (  # noqa: F401
    list_campaigns,
    create_campaign,
    add_campaign_character,
    remove_campaign_character,
    get_campaign_player_turn_state,
    delete_campaign,
    get_campaign_state,
    checkout_campaign_branch,
    override_campaign_location,
    override_campaign_character_location,
    override_campaign_character_objective,
    create_campaign_npc_party,
    delete_campaign_party,
    update_campaign_world_settings,
    toggle_campaign_item_equip,
    update_campaign_character_memories,
    delete_campaign_last_turn,
    delete_campaign_turn,
    update_campaign_turn_bookmark,
    summarize_campaign_turn_for_bookmark,
)
from app.routers.campaign_routes.spatial_routes import (  # noqa: F401
    create_campaign_linked_location,
    connect_campaign_locations,
    update_campaign_edge_distance,
    update_campaign_edge_branch_lock,
    update_campaign_player_access,
    toggle_campaign_edge_reveal,
    remove_campaign_edge,
    update_campaign_map,
    update_campaign_world_lore,
    upsert_campaign_world_lore_entry,
    toggle_campaign_lore_reveal,
    update_campaign_major_event,
    delete_campaign_major_event,
    update_campaign_location_lore,
    update_campaign_container_lore,
    override_campaign_party_location,
)
from app.routers.campaign_routes.turn_streaming import (  # noqa: F401
    _StreamPacketItem,
    _StreamErrorItem,
    _StreamDoneSentinel,
    _PhaseQueueItem,
    _Phase4QueueItem,
    _Phase5QueueItem,
    _execute_turn_stream_events,
    _execute_turn_stream_events_unlocked,
    _RELAY_ERROR_MESSAGES,
    stream_campaign_turn,
    submit_campaign_turn_sync,
    retry_turn_phase5,
)
from app.routers.campaign_routes.gm_routes import (  # noqa: F401
    get_campaign_gm_messages,
    clear_campaign_gm_messages,
    search_campaign_gm_mentions,
    stream_campaign_gm_chat,
    draft_campaign_gm_codex_entry,
    update_campaign_gm_proposal,
)
from app.routers.campaign_routes.gm_proposal_routes import (  # noqa: F401
    confirm_campaign_gm_movement_proposal,
    update_campaign_gm_movement_proposal,
)
from app.routers.campaign_routes.gm_chapter_routes import (  # noqa: F401
    confirm_campaign_gm_chapter_proposal,
    update_campaign_gm_chapter_proposal,
)
from app.routers.campaign_routes.gm_spatial_access_routes import (  # noqa: F401
    confirm_campaign_gm_spatial_access_proposal,
    update_campaign_gm_spatial_access_proposal,
)
from app.routers.campaign_routes.save_world_routes import (  # noqa: F401
    get_campaign_save_world_preview,
    save_world_from_campaign,
)
from app.routers.campaign_routes.persona_routes import (  # noqa: F401
    mutate_campaign_persona_item,
)
from app.routers.campaign_routes.pov_routes import (  # noqa: F401
    draft_campaign_persona_autonomous_profile_endpoint,
    get_campaign_pov_candidates,
    refine_campaign_pov_handover,
    save_campaign_persona_autonomous_profile_endpoint,
    set_campaign_pov_replay_mode_endpoint,
    stream_campaign_pov_replay_endpoint,
    switch_campaign_pov_endpoint,
    synthesize_campaign_pov_handover,
)
from app.routers.campaign_routes.turn_delete_routes import (  # noqa: F401
    delete_campaign_turn_subtree,
    preview_campaign_turn_subtree_delete,
)
from app.routers.campaign_routes.prose_diagnostics_routes import (  # noqa: F401
    get_campaign_prose_diagnostics,
)
from app.routers.campaign_routes.prose_edit_routes import (  # noqa: F401
    apply_campaign_prose_replace,
    preview_campaign_prose_replace,
    revert_campaign_turn_prose,
    undo_campaign_prose_replace,
    update_campaign_turn_prose,
)
from app.routers.campaign_routes.lazy_turns_routes import (  # noqa: F401
    export_campaign_chapters_markdown,
    get_campaign_chapter,
    get_campaign_chapter_turns,
    get_campaign_unchaptered_turns_window,
    get_campaign_turn_detail,
    get_campaign_character_bond_history,
)
