"""Shared execution state, queue sentinels, and facade resolution for campaign turn execution."""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException
import httpx

from app.config import AgentDispatchMode, ModelProfile
from app.engine.fast_travel_routing import FastTravelValidationError
from app.engine.llm_client import ContentFilterBlockedError, EmptyTruncatedOutputError
from app.engine.mentions import DecomposedUserMessage
from app.engine.model_router import (
    ModelRoutingConfig,
    ResolvedRouteExecution,
    StrictRoutingUnavailableError,
    format_strict_routing_user_message,
)
from app.engine.spatial_geometry import CandidateKnownLocation
from app.engine.telemetry import TurnTelemetryCollector
from app.engine.world_clock import WaitValidationError
from app.providers.local_relay import RelayRemoteError, RelayUnavailableError
from app.routers.campaign_routes.schemas_and_gate import logger
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    MemoryShard,
)
from app.schemas.party import PartyActionSpec, PartyRecord
from app.schemas.persona import PersonaRecord, PersonaTurnStateSnapshot
from app.schemas.prose_diagnostics import AppliedProseHintRecord
from app.schemas.turn import (
    PreTurnAnalysis,
    SpawnedLocationProp,
    TurnNodeRecord,
    TurnSubmitRequest,
)
from app.schemas.world import LocationNode, LocationProp, NeighborLocationView, WorldRecord
from app.security.log_sanitize import sanitize_log_value


def resolve_turn_attr(name: str, default: Any) -> Any:
    """Resolve `name` across `turn_streaming` and `campaigns` facades so monkeypatches apply."""
    for mod_name in (
        "app.routers.campaign_routes.turn_streaming",
        "app.routers.campaigns",
    ):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            candidate = getattr(mod, name, default)
            if candidate is not default:
                return candidate
    return default


@dataclass(frozen=True, slots=True)
class _StreamPacketItem:
    event: str
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class _StreamErrorItem:
    exception: BaseException


@dataclass(frozen=True, slots=True)
class _StreamDoneSentinel:
    pass


_PhaseQueueItem = _StreamPacketItem | _StreamErrorItem | _StreamDoneSentinel
_Phase4QueueItem = _PhaseQueueItem
_Phase5QueueItem = _PhaseQueueItem

RELAY_ERROR_MESSAGES = {
    "webgpu_unsupported": "WebGPU is not supported or enabled in this browser. Switch to Local Ollama or a cloud provider in Profile > Models.",
    "cors_or_network_error": "Could not connect to the provider from your browser. Verify network access, HTTPS/Mixed Content, and CORS configuration.",
    "browser_credential_missing": "No credential is saved in this browser for the selected provider. Open Profile > Providers to re-enter your API key or token.",
    "model_not_found": "The selected local model is not installed in Ollama. Pull the model or select an installed one in Profile > Models.",
    "timeout": "The browser inference provider timed out before completing. Try a smaller request or increase the model timeout.",
    "inference_failed": "Local browser model execution failed. Check browser GPU memory or Ollama logs.",
}

_SEARCH_SLASH_COMMANDS = ("/search", "/investigate", "/inspect")


def parse_search_slash_command(message: str) -> tuple[bool, str | None]:
    """Parse `/search [focus]` (and `/investigate`, `/inspect`) in guaranteed O(n) time."""
    if not message or "\n" in message or "\r" in message:
        return False, None
    lower = message.lower()
    for cmd in _SEARCH_SLASH_COMMANDS:
        if lower == cmd:
            return True, None
        if lower.startswith(cmd) and message[len(cmd)].isspace():
            focus = message[len(cmd) :].strip()
            return True, (focus[:240] if focus else None)
    return False, None


def assert_parent_turn_finalized(parent_turn: Any) -> None:
    """Reject advancing or branching from a turn whose Phase 5 state sync is still pending."""
    if parent_turn.telemetry and parent_turn.telemetry.phase5_pending:
        raise HTTPException(
            status_code=409,
            detail=(
                "The active turn is still awaiting state finalization (Phase 5). "
                "Retry State Sync before continuing or branching from it."
            ),
        )


def format_sse_error_event(campaign_id: str, exc: BaseException) -> str | None:
    """Map turn-stream exceptions to sanitized SSE error frames; return None on client cancel."""
    if isinstance(exc, (asyncio.CancelledError, GeneratorExit)):
        return None
    if isinstance(exc, StrictRoutingUnavailableError):
        logger.warning(
            "Strict routing unavailable for campaign '%s' rule '%s' (%s)",
            sanitize_log_value(campaign_id),
            sanitize_log_value(exc.rule_id),
            sanitize_log_value(exc.reason_code),
        )
        msg = format_strict_routing_user_message(exc.rule_name, exc.reason_code)
    elif isinstance(exc, EmptyTruncatedOutputError):
        logger.warning(
            "Turn stream exhausted max_tokens (%d) with empty output for campaign '%s' model '%s'",
            exc.max_tokens,
            sanitize_log_value(campaign_id),
            sanitize_log_value(exc.model),
        )
        msg = exc.user_message
    elif isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        logger.warning(
            "Turn stream timed out for campaign '%s'",
            sanitize_log_value(campaign_id),
        )
        msg = (
            "The turn timed out waiting for the model provider. "
            "Try again or increase the model timeout in Settings."
        )
    elif isinstance(exc, ContentFilterBlockedError):
        logger.warning(
            "Provider content filter blocked turn stream for campaign '%s'",
            sanitize_log_value(campaign_id),
        )
        msg = (
            "The selected model's safety filter blocked this turn. "
            "Configure a fallback rule in Model Routing or retry with another model."
        )
    elif isinstance(exc, RelayUnavailableError):
        logger.warning(
            "Turn stream relay offline for campaign '%s'",
            sanitize_log_value(campaign_id),
        )
        msg = (
            "Browser inference relay is not connected. Keep this browser tab open "
            "and check your Local Ollama or WebGPU provider in Profile."
        )
    elif isinstance(exc, RelayRemoteError):
        logger.warning(
            "Turn stream browser driver error (%s) for campaign '%s'",
            sanitize_log_value(exc.code),
            sanitize_log_value(campaign_id),
        )
        msg = RELAY_ERROR_MESSAGES.get(exc.code, RELAY_ERROR_MESSAGES["inference_failed"])
    elif isinstance(exc, WaitValidationError):
        logger.warning(
            "Turn stream wait validation failed for campaign '%s'",
            sanitize_log_value(campaign_id),
        )
        msg = exc.user_message
    elif isinstance(exc, FastTravelValidationError):
        logger.warning(
            "Turn stream fast travel validation failed for campaign '%s'",
            sanitize_log_value(campaign_id),
        )
        msg = exc.user_message
    elif isinstance(exc, HTTPException):
        logger.warning(
            "Turn stream HTTP validation (%d) for campaign '%s'",
            exc.status_code,
            sanitize_log_value(campaign_id),
        )
        msg = (
            exc.detail
            if exc.status_code == 409 and isinstance(exc.detail, str)
            else "Invalid turn or party command request."
        )
    elif isinstance(exc, KeyError):
        logger.warning(
            "Turn stream target missing for campaign '%s': %s",
            sanitize_log_value(campaign_id),
            sanitize_log_value(exc),
        )
        msg = "Campaign or required entity not found."
    elif isinstance(exc, ValueError):
        logger.warning(
            "Turn stream validation failed for campaign '%s': %s",
            sanitize_log_value(campaign_id),
            sanitize_log_value(exc),
        )
        msg = "Invalid turn request."
    else:
        logger.exception(
            "Turn stream failed for campaign '%s'", sanitize_log_value(campaign_id)
        )
        msg = "An internal error occurred while streaming the turn."
    return f"event: error\ndata: {json.dumps({'error': msg})}\n\n"


@dataclass
class TurnExecutionContext:
    """Mutable working state passed sequentially across turn execution stages."""

    campaign_id: str
    req: TurnSubmitRequest
    owner_id: str | None = None
    telemetry_collector: TurnTelemetryCollector | None = None

    # Repo & persistent campaign entities
    repo: Any = None
    campaign: Any = None
    provider_store: Any = None
    branch_turns: list[TurnNodeRecord] = field(default_factory=list)
    valid_turn_ids: set[str] = field(default_factory=set)
    parent_turn: TurnNodeRecord = None  # type: ignore[assignment]
    persona_snapshot: PersonaRecord | None = None
    persona_character_id: str | None = None
    pov_actor_id: str | None = None
    pov_actor_record: CharacterRecord | None = None
    pov_discovered_state: Any = None
    current_player_state: PersonaTurnStateSnapshot | None = None
    world: WorldRecord = None  # type: ignore[assignment]
    primary_character: CharacterRecord | None = None
    participants: list[CharacterRecord] = field(default_factory=list)
    participants_by_id: dict[str, CharacterRecord] = field(default_factory=dict)

    # Spatial / room isolation state
    parent_active_loc_id: str = ""
    active_parties: list[PartyRecord] = field(default_factory=list)
    active_location: LocationNode = None  # type: ignore[assignment]
    origin_location_id: str | None = None
    location_changed: bool = False
    neighbors: list[NeighborLocationView] = field(default_factory=list)
    undiscovered_secret_neighbors: list[NeighborLocationView] = field(default_factory=list)
    prior_revealed_edge_ids: list[str] = field(default_factory=list)
    revealed_edge_id_set: set[str] = field(default_factory=set)
    episodic_chunks: list[Any] = field(default_factory=list)
    present_characters: list[CharacterRecord] = field(default_factory=list)
    present_char_ids: set[str] = field(default_factory=set)
    awake_present_characters: list[CharacterRecord] = field(default_factory=list)
    dormant_bundled_characters: list[CharacterRecord] = field(default_factory=list)
    dormant_bundled_character_ids: set[str] = field(default_factory=set)
    remote_comms_characters: list[CharacterRecord] = field(default_factory=list)
    remote_comms_overflow_names: list[str] = field(default_factory=list)
    reachable_loc_ids: set[str] = field(default_factory=set)
    recent_arrivals_cue: str | None = None
    active_scene_entities: list[str] = field(default_factory=list)
    world_pool_entities: list[str] = field(default_factory=list)

    # Effective settings & prompts
    base_actor: ModelProfile = None  # type: ignore[assignment]
    base_clerk: ModelProfile = None  # type: ignore[assignment]
    eff_actor: ModelProfile = None  # type: ignore[assignment]
    eff_clerk: ModelProfile = None  # type: ignore[assignment]
    eff_models: Any = None
    routing_config: ModelRoutingConfig = None  # type: ignore[assignment]
    eff_wm_turns: int = 10
    eff_max_flags: int = 10
    eff_dispatch_mode: AgentDispatchMode = "parallel"
    eff_disclosure_mode: str = "llm_intent"
    effective_prompts: dict[str, str] = field(default_factory=dict)

    # User message, modes, slash commands
    effective_user_message: str = ""
    effective_prose_guidance: str | None = None
    effective_applied_prose_hints: list[AppliedProseHintRecord] = field(default_factory=list)
    effective_narrator_directive: str | None = None
    locked_wait_minutes: int | None = None
    locked_wait_target_timestamp: str | None = None
    is_search_action: bool = False
    search_focus: str | None = None
    applied_choices: dict[str, str] = field(default_factory=dict)
    is_narrator: bool = False
    is_solo: bool = False
    next_depth: int = 0
    prior_search_depths: dict[str, int] = field(default_factory=dict)
    message_is_synthetic: bool = False
    effective_party_action: PartyActionSpec | None = None
    primary_is_present: bool = False
    effective_narrative_voice: str = "third_person"
    effective_zone1_template: str | None = None
    primary_true_loc_id: str = ""
    decomposed_msg: DecomposedUserMessage = None  # type: ignore[assignment]
    recent_turns_excerpt: str = ""
    active_scene_flags: list[str] = field(default_factory=list)

    # Phase 1 & Routing outputs
    route_exec: ResolvedRouteExecution | None = None
    phase1_routing_rules: list[Any] = field(default_factory=list)
    known_entities: list[str] = field(default_factory=list)
    candidate_known_locations: list[CandidateKnownLocation] = field(default_factory=list)
    pre_turn: PreTurnAnalysis = None  # type: ignore[assignment]
    character: CharacterRecord | None = None
    actor_id: str = ""
    prev_char_state: CharacterStateSnapshot | None = None
    routing_prompt_addendum: str = ""

    # Discovery & props outputs
    newly_discovered_edge_ids: set[str] = field(default_factory=set)
    initial_revealed_edge_ids: list[str] = field(default_factory=list)
    initial_revealed_prop_ids: list[str] = field(default_factory=list)
    initial_spawned_props: list[SpawnedLocationProp] = field(default_factory=list)
    initial_auto_spawned_locs: list[str] = field(default_factory=list)
    newly_revealed_prop_ids: set[str] = field(default_factory=set)
    newly_spawned_prop_ids: set[str] = field(default_factory=set)
    visible_location_props: list[LocationProp] = field(default_factory=list)
    initial_search_depths: dict[str, int] = field(default_factory=dict)

    # Phase 2 & 3 outputs
    actor_ctx_ceiling: int | None = None
    actor_reserved_out: int = 0
    eff_recall_prose_budget: int = 0
    context_bundle: Any = None
    recalled_items: list[MemoryShard] = field(default_factory=list)
    established_cognitions: dict[str, CognitionBlock] = field(default_factory=dict)

    # Bidirectional threshold interactions & wait interruption
    threshold_characters: list[CharacterRecord] = field(default_factory=list)
    threshold_target_location_id: str | None = None
    threshold_contact_mode: str = "none"
    threshold_empty_room: bool = False
    wait_interruption_notes: list[str] = field(default_factory=list)
    threshold_slash_target_location_id: str | None = None
    threshold_slash_message: str | None = None

    # Phase 4 saved turn & canonical rollback outputs
    fast_travel_completed: bool = False
    saved_turn: TurnNodeRecord = None  # type: ignore[assignment]
    canonical_primary_state: CharacterStateSnapshot | None = None
    canonical_extra_states: list[CharacterStateSnapshot] = field(default_factory=list)
