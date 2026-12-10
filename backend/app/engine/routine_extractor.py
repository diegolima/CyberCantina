"""Constrained Clerk-model routine & route extraction for Magic Wand suggestions and opt-in party splits."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta
import logging
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import ModelProfile, settings
from app.engine.llm_client import (
    ContentFilterBlockedError,
    ProviderUnavailableError,
    ToolsUnsupportedError,
    llm_client,
)
from app.engine.movement import (
    is_edge_traversable,
    is_world_clock_parseable,
    parse_routine_world_timestamp,
)
from app.engine.telemetry import telemetry_phase_scope
from app.prompts import (
    DEFAULT_MOVEMENT_PLAN_SUGGEST_SYSTEM,
    DEFAULT_ROUTINE_EXTRACTOR_SYSTEM,
    render_template,
)
from app.providers.local_relay import RelayRemoteError, RelayUnavailableError
from app.schemas.character import sanitize_character_markup
from app.schemas.party import (
    DEFAULT_DWELL_MINUTES,
    MAX_DWELL_MINUTES,
    MAX_UNIT_SPEED_MODIFIER,
    MIN_UNIT_SPEED_MODIFIER,
    MovementLinkOverride,
    MovementPlanMode,
    RouteStop,
    RoutineEntry,
    _collapse_consecutive_route_stops,
    _sort_and_validate_routine_entries,
    format_routine_hhmm,
    parse_routine_hhmm,
)
from app.schemas.world import LocationEdge, LocationNode
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.engine.routine_extractor")

MAX_EXTRACTED_STOPS = 6

_ROUTINE_PROSE_HINT_RE = re.compile(
    r"\b(patrol|watch|shift|guard|sweep|rounds|schedule|daily|every\s+(?:morning|evening|night|hour|day)|recon|scout|meet\s+at)\b|\b(?:[01]?\d|2[0-3]):[0-5]\d\b",
    re.IGNORECASE,
)


class ExtractedRoutineStopSchema(BaseModel):
    """Single chronological checkpoint produced by constrained LLM output."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    target_time: str = Field(
        ...,
        description="Strict 24-hour clock time in HH:MM format (e.g. '08:00', '21:30').",
    )
    location_id: str = Field(
        ...,
        description="Exact allowed location ID from Allowed Locations.",
    )
    label: str = Field(
        default="",
        description="Concise 2-6 word activity label at this stop (optional).",
    )
    days_of_week: list[int] | None = Field(
        default=None,
        description="Optional weekday integers (0=Mon..6=Sun); omit or null for Every Day.",
    )


class ExtractedRouteStopSchema(BaseModel):
    """Single ordered waypoint produced by constrained LLM output."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    location_id: str = Field(
        ...,
        description="Exact allowed location ID from Allowed Locations.",
    )
    label: str = Field(
        default="",
        description="Concise 2-6 word activity label at this waypoint (optional).",
    )
    linger_minutes: int = Field(
        default=DEFAULT_DWELL_MINUTES,
        description="Minutes to linger at this stop before continuing (0-10080).",
    )


class ExtractedMovementPlanLLMOutput(BaseModel):
    """Constrained LLM extraction payload enforcing explicit required JSON Schema keys."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    has_routine: bool = Field(
        ...,
        description="True when a coherent cyclical patrol, shift, or scheduled route applies.",
    )
    mode: MovementPlanMode = Field(
        ...,
        description="Strictly 'routine' (Mode 2 clock schedule) or 'manual' (ordered route stops).",
    )
    routine_entries: list[ExtractedRoutineStopSchema] = Field(
        default_factory=list,
        description="Chronological Mode 2 stops when drafting a daily routine (2-6 distinct checkpoints).",
    )
    route_stops: list[ExtractedRouteStopSchema] = Field(
        default_factory=list,
        description="Ordered route stops with optional labels & linger_minutes when drafting a temporary Route.",
    )
    waypoint_location_ids: list[str] = Field(
        default_factory=list,
        description="Ordered allowed location IDs when mode == 'manual' (2-6 stops).",
    )
    loop: bool = Field(
        default=True,
        description="Whether Route loops repeatedly between waypoints.",
    )
    dwell_minutes: int = Field(
        default=DEFAULT_DWELL_MINUTES,
        description="Minutes to dwell at each Route stop (0-10080).",
    )
    unit_speed_modifier: float = Field(
        default=1.0,
        description="Movement pace multiplier between 0.25 and 10.0 (1.0 = normal walking).",
    )
    rationale: str = Field(
        default="",
        description="One concise sentence explaining why this schedule fits the unit's goal or scene.",
    )


@dataclass
class ExtractedRoutineResult:
    """Validated, allowlist-clamped Route or Routine movement draft."""

    has_routine: bool
    mode: MovementPlanMode
    routine_entries: list[RoutineEntry] = field(default_factory=list)
    route_stops: list[RouteStop] = field(default_factory=list)
    target_location_ids: list[str] = field(default_factory=list)
    loop: bool = False
    dwell_minutes: int = DEFAULT_DWELL_MINUTES
    unit_speed_modifier: float = 1.0
    rationale: str = ""
    source: Literal["llm", "offline_fallback"] = "llm"


def _clean_text(raw: Any, *, max_len: int = 240) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = sanitize_character_markup(raw, single_line=True)
    return re.sub(r"\s+", " ", cleaned).strip()[:max_len]


def _resolve_allowed_location_id(
    raw_token: str,
    allowed_locs: Sequence[LocationNode],
) -> str | None:
    token = str(raw_token or "").strip()
    if not token:
        return None
    by_id = {loc.id: loc.id for loc in allowed_locs}
    if token in by_id:
        return by_id[token]
    low = token.casefold()
    for loc in allowed_locs:
        if loc.id.casefold() == low:
            return loc.id
    name_matches = [loc.id for loc in allowed_locs if loc.name.strip().casefold() == low]
    if len(name_matches) == 1:
        return name_matches[0]
    return None


def _clamp_speed(val: Any) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return 1.0
    if num != num:
        return 1.0
    return round(max(MIN_UNIT_SPEED_MODIFIER, min(MAX_UNIT_SPEED_MODIFIER, num)), 2)


def _clamp_dwell(val: Any) -> int:
    try:
        num = int(round(float(val)))
    except (TypeError, ValueError):
        return DEFAULT_DWELL_MINUTES
    return max(0, min(MAX_DWELL_MINUTES, num))


def _parse_extracted_routine_entries(
    raw: ExtractedMovementPlanLLMOutput,
    allowed_locations: Sequence[LocationNode],
) -> list[RoutineEntry]:
    accepted: list[RoutineEntry] = []
    for stop in raw.routine_entries[: MAX_EXTRACTED_STOPS * 2]:
        loc_id = _resolve_allowed_location_id(stop.location_id, allowed_locations)
        if not loc_id:
            continue
        try:
            hour, minute = parse_routine_hhmm(stop.target_time)
        except ValueError:
            continue
        clean_label = _clean_text(stop.label, max_len=120) or None
        raw_days = [int(d) for d in (stop.days_of_week or []) if isinstance(d, int) and 0 <= d <= 6]
        try:
            candidate = RoutineEntry(
                target_time=format_routine_hhmm(hour, minute),
                location_id=loc_id,
                label=clean_label,
                days_of_week=raw_days or None,
            )
            accepted = _sort_and_validate_routine_entries([*accepted, candidate])
        except (ValueError, ValidationError):
            continue
        if len(accepted) >= MAX_EXTRACTED_STOPS:
            break

    # Bridge route waypoints to synthetic routine checkpoints if LLM emitted route stops instead
    if not accepted and (raw.route_stops or raw.waypoint_location_ids):
        base_mins = [8 * 60, 13 * 60, 18 * 60, 22 * 60]
        seen_wps: list[tuple[str, str | None]] = []
        source_items = (
            [(s.location_id, _clean_text(s.label, max_len=120) or None) for s in raw.route_stops]
            if raw.route_stops
            else [(wp, None) for wp in raw.waypoint_location_ids]
        )
        for raw_loc, lbl in source_items:
            loc_id = _resolve_allowed_location_id(raw_loc, allowed_locations)
            if loc_id and (not seen_wps or seen_wps[-1][0] != loc_id):
                seen_wps.append((loc_id, lbl))
        for idx, (loc_id, lbl) in enumerate(seen_wps[: len(base_mins)]):
            mk = base_mins[idx]
            accepted.append(
                RoutineEntry(
                    target_time=format_routine_hhmm(mk // 60, mk % 60),
                    location_id=loc_id,
                    label=lbl,
                )
            )
    return _sort_and_validate_routine_entries(accepted)


def _parse_extracted_route_stops(
    raw: ExtractedMovementPlanLLMOutput,
    allowed_locations: Sequence[LocationNode],
    *,
    dwell: int,
) -> list[RouteStop]:
    stops: list[RouteStop] = []
    for item in raw.route_stops[: MAX_EXTRACTED_STOPS * 2]:
        loc_id = _resolve_allowed_location_id(item.location_id, allowed_locations)
        if not loc_id:
            continue
        stops.append(
            RouteStop(
                location_id=loc_id,
                label=_clean_text(item.label, max_len=120) or None,
                linger_minutes=_clamp_dwell(item.linger_minutes),
            )
        )
    if not stops:
        for raw_wp in raw.waypoint_location_ids[: MAX_EXTRACTED_STOPS * 2]:
            loc_id = _resolve_allowed_location_id(raw_wp, allowed_locations)
            if loc_id:
                stops.append(RouteStop(location_id=loc_id, linger_minutes=dwell))
    if not stops and raw.routine_entries:
        for stop in raw.routine_entries[: MAX_EXTRACTED_STOPS * 2]:
            loc_id = _resolve_allowed_location_id(stop.location_id, allowed_locations)
            if loc_id:
                stops.append(
                    RouteStop(
                        location_id=loc_id,
                        label=_clean_text(stop.label, max_len=120) or None,
                        linger_minutes=dwell,
                    )
                )
    return _collapse_consecutive_route_stops(stops)[:MAX_EXTRACTED_STOPS]


def _normalize_extracted_output(
    raw: ExtractedMovementPlanLLMOutput,
    *,
    allowed_locations: Sequence[LocationNode],
    clock_parseable: bool,
    preferred_mode: MovementPlanMode | None,
    preferred_layer: Literal["routine", "route"] | None = None,
    force_mode_if_unparseable: MovementPlanMode = "manual",
    require_routine_flag: bool = False,
) -> ExtractedRoutineResult:
    if require_routine_flag and not raw.has_routine:
        return ExtractedRoutineResult(
            has_routine=False,
            mode="routine" if clock_parseable else force_mode_if_unparseable,
            rationale=_clean_text(raw.rationale, max_len=360),
        )

    base_mode: MovementPlanMode = (
        "manual"
        if preferred_layer == "route"
        else ("routine" if preferred_layer == "routine" else (preferred_mode or raw.mode))
    )
    if not clock_parseable:
        base_mode = force_mode_if_unparseable

    speed = _clamp_speed(raw.unit_speed_modifier)
    dwell = _clamp_dwell(raw.dwell_minutes)
    rationale = _clean_text(raw.rationale, max_len=360)

    if base_mode == "routine":
        sorted_entries = _parse_extracted_routine_entries(raw, allowed_locations)
        if not sorted_entries:
            return ExtractedRoutineResult(has_routine=False, mode="routine", rationale=rationale)
        return ExtractedRoutineResult(
            has_routine=True,
            mode="routine",
            routine_entries=sorted_entries,
            unit_speed_modifier=speed,
            rationale=rationale,
        )

    stops = _parse_extracted_route_stops(raw, allowed_locations, dwell=dwell)
    if not stops:
        return ExtractedRoutineResult(has_routine=False, mode="manual", rationale=rationale)
    waypoints = [s.location_id for s in stops]
    eff_loop = bool(raw.loop and len(set(waypoints)) >= 2)
    return ExtractedRoutineResult(
        has_routine=True,
        mode="manual",
        route_stops=stops,
        target_location_ids=waypoints,
        loop=eff_loop,
        dwell_minutes=dwell,
        unit_speed_modifier=speed,
        rationale=rationale,
    )


def _build_offline_suggestion(
    *,
    allowed_locations: Sequence[LocationNode],
    start_location_id: str | None,
    world_timestamp: str | None,
    clock_parseable: bool,
    preferred_mode: MovementPlanMode | None,
    preferred_layer: Literal["routine", "route"] | None = None,
    unit_label: str,
    goal_hint: str | None = None,
) -> ExtractedRoutineResult:
    candidates = [loc for loc in allowed_locations if loc.id != start_location_id]
    if not candidates:
        candidates = list(allowed_locations)
    first = candidates[0] if candidates else None
    second = candidates[1] if len(candidates) >= 2 else (
        next((loc for loc in allowed_locations if loc.id == start_location_id), None) or first
    )
    if first is None:
        return ExtractedRoutineResult(has_routine=False, mode=preferred_mode or "manual")

    chosen_mode: MovementPlanMode = (
        "manual"
        if preferred_layer == "route"
        else ("routine" if preferred_layer == "routine" else (preferred_mode or ("routine" if clock_parseable else "manual")))
    )
    if not clock_parseable:
        chosen_mode = "manual"

    rationale = (
        f"Suggested route for {unit_label} between {first.name}"
        + (f" and {second.name}" if second and second.id != first.id else "")
        + (f" aligned with '{goal_hint}'." if goal_hint else ".")
    )
    if chosen_mode == "routine":
        anchor_dt = parse_routine_world_timestamp(world_timestamp)
        if anchor_dt is not None:
            t1 = (anchor_dt + timedelta(hours=2)).replace(minute=(anchor_dt.minute // 15) * 15)
            t2 = (anchor_dt + timedelta(hours=6)).replace(minute=(anchor_dt.minute // 15) * 15)
            s1_time = format_routine_hhmm(t1.hour, t1.minute)
            s2_time = format_routine_hhmm(t2.hour, t2.minute)
            if s1_time == s2_time:
                t2 = t1 + timedelta(hours=4)
                s2_time = format_routine_hhmm(t2.hour, t2.minute)
        else:
            s1_time, s2_time = "09:00", "17:00"
        raw_stops: list[tuple[str, str, str]] = [(s1_time, first.id, f"Visit {first.name}")]
        if second and second.id != first.id:
            raw_stops.append((s2_time, second.id, f"Return to {second.name}"))
        raw_stops.sort(key=lambda item: item[0])
        return ExtractedRoutineResult(
            has_routine=True,
            mode="routine",
            routine_entries=[
                RoutineEntry(target_time=tm, location_id=lid, label=lbl)
                for tm, lid, lbl in raw_stops
            ],
            unit_speed_modifier=1.0,
            rationale=rationale[:360],
            source="offline_fallback",
        )

    targets = [first.id]
    route_stops = [RouteStop(location_id=first.id, label=f"Travel to {first.name}", linger_minutes=30)]
    if second and second.id != first.id:
        targets.append(second.id)
        route_stops.append(RouteStop(location_id=second.id, label=f"Continue to {second.name}", linger_minutes=30))
    return ExtractedRoutineResult(
        has_routine=True,
        mode="manual",
        route_stops=route_stops,
        target_location_ids=targets,
        loop=len(set(targets)) >= 2,
        dwell_minutes=30,
        unit_speed_modifier=1.0,
        rationale=rationale[:360],
        source="offline_fallback",
    )


def _format_locations_and_edges_context(
    allowed_locations: Sequence[LocationNode],
    edges: Sequence[LocationEdge],
    *,
    known_secret_links: Sequence[MovementLinkOverride] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
) -> str:
    allowed_ids = {loc.id for loc in allowed_locations}
    loc_lines = [
        f"- id='{loc.id}' | name='{loc.name}' | summary='{_clean_text(loc.summary or loc.description, max_len=140)}'"
        for loc in allowed_locations
    ]
    visible_edges = [
        edge
        for edge in edges
        if edge.from_location_id in allowed_ids
        and edge.to_location_id in allowed_ids
        and is_edge_traversable(
            edge,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
        )
    ]
    directed_pairs = {(e.from_location_id, e.to_location_id) for e in visible_edges}
    edge_lines: list[str] = []
    seen_pairs: set[tuple[str, str]] = set()
    for edge in visible_edges:
        is_bidirectional = (edge.to_location_id, edge.from_location_id) in directed_pairs
        pair = (
            min(edge.from_location_id, edge.to_location_id),
            max(edge.from_location_id, edge.to_location_id),
        )
        if is_bidirectional and pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        arrow = "<->" if is_bidirectional else "->"
        edge_lines.append(
            f"  {edge.from_location_id} {arrow} {edge.to_location_id} ({int(round(edge.distance_meters))}m)"
        )
    block = "Allowed Locations (ONLY choose `location_id` from these exact IDs):\n" + "\n".join(loc_lines)
    if edge_lines:
        block += "\nConnected Passages:\n" + "\n".join(edge_lines[:24])
    return block


async def suggest_unit_movement_plan(
    *,
    unit_kind: Literal["party", "character"],
    unit_name: str,
    character_summaries: Sequence[str],
    allowed_locations: Sequence[LocationNode],
    edges: Sequence[LocationEdge],
    start_location_id: str | None = None,
    shared_goal: str | None = None,
    world_timestamp: str | None = None,
    preferred_mode: MovementPlanMode | None = None,
    preferred_layer: Literal["routine", "route"] | None = None,
    user_hint: str | None = None,
    clerk_profile: ModelProfile | None = None,
    llm_client_override: Any | None = None,
    prompt_template: str | None = None,
    known_secret_links: Sequence[MovementLinkOverride] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
) -> ExtractedRoutineResult:
    """Generate a constrained Route or Routine suggestion via the Clerk model without mutating state."""
    if not allowed_locations:
        raise ValueError("No allowed locations available to suggest a movement plan.")

    clock_parseable = is_world_clock_parseable(world_timestamp)
    eff_layer: Literal["routine", "route"] = preferred_layer or (
        ((preferred_mode or ("routine" if clock_parseable else "manual")) == "manual"
        and "route")
        or "routine"
    )
    if not clock_parseable:
        eff_layer = "route"
    eff_mode: MovementPlanMode = "routine" if eff_layer == "routine" else "manual"

    active_llm = llm_client_override or llm_client
    active_profile = clerk_profile or settings.clerk_profile
    unit_descriptor = (
        f"NPC Party '{_clean_text(unit_name, max_len=120)}'"
        if unit_kind == "party"
        else f"Solo Character '{_clean_text(unit_name, max_len=120)}'"
    )
    char_block = "\n".join(f"- {s}" for s in character_summaries) or f"- {unit_descriptor}"
    goal_line = f"Shared Goal: {_clean_text(shared_goal, max_len=240)}\n" if shared_goal else ""
    hint_line = f"Player/GM Hint: {_clean_text(user_hint, max_len=240)}\n" if user_hint else ""
    start_line = f"Starting/Current Location ID: {start_location_id}\n" if start_location_id else ""
    clock_line = (
        f"Current World Clock: {world_timestamp} (Clock routines with optional weekday days_of_week supported)\n"
        if clock_parseable
        else f"Current World Clock: {world_timestamp or 'Custom calendar'} (Unparseable custom clock -> use Route `route_stops` ONLY)\n"
    )
    mode_instruction = (
        "Produce a realistic 2-5 stop daily Routine (`mode='routine'`) in `routine_entries` with ascending HH:MM "
        "target_time checkpoints, short activity labels, and optional `days_of_week` (0=Mon..6=Sun or omit for Every Day)."
        if eff_layer == "routine"
        else "Produce a realistic 2-4 stop ordered Route (`mode='manual'`) in `route_stops` with `location_id`, short `label`, "
        "and `linger_minutes` per stop (setting `loop=true` if cyclical, or `loop=false` for a one-off journey)."
    )

    system_prompt = render_template(
        prompt_template or DEFAULT_MOVEMENT_PLAN_SUGGEST_SYSTEM,
        mode_instruction=mode_instruction,
    )
    user_prompt = (
        f"Unit: {unit_descriptor}\n"
        f"{start_line}"
        f"{clock_line}"
        f"{goal_line}"
        f"{hint_line}"
        f"Character Context:\n{char_block}\n\n"
        f"{_format_locations_and_edges_context(allowed_locations, edges, known_secret_links=known_secret_links, bypass_blocked_links=bypass_blocked_links)}\n\n"
        "Set `has_routine=true` and return the constrained draft."
    )

    try:
        with telemetry_phase_scope("phase5_clerk", f"Suggest Movement Plan: {unit_name}"):
            llm_out = await active_llm.complete_structured(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                ExtractedMovementPlanLLMOutput,
                profile=active_profile,
                required_properties=list(ExtractedMovementPlanLLMOutput.model_fields.keys()),
            )
        normalized = _normalize_extracted_output(
            llm_out,
            allowed_locations=allowed_locations,
            clock_parseable=clock_parseable,
            preferred_mode=eff_mode,
            preferred_layer=eff_layer,
            require_routine_flag=False,
        )
        if normalized.has_routine:
            return normalized
    except (RelayUnavailableError, RelayRemoteError, ContentFilterBlockedError):
        raise
    except (ToolsUnsupportedError, ProviderUnavailableError, Exception) as exc:
        logger.warning(
            "Movement plan suggestion failed for '%s': %s",
            sanitize_log_value(unit_name),
            sanitize_log_value(type(exc).__name__),
        )
        if not settings.allow_offline_fallback:
            raise RuntimeError("Could not generate movement plan suggestion.") from exc

    return _build_offline_suggestion(
        allowed_locations=allowed_locations,
        start_location_id=start_location_id,
        world_timestamp=world_timestamp,
        clock_parseable=clock_parseable,
        preferred_mode=eff_mode,
        preferred_layer=eff_layer,
        unit_label=_clean_text(unit_name, max_len=120) or "Unit",
        goal_hint=_clean_text(shared_goal or user_hint, max_len=120) or None,
    )


async def extract_party_routine_from_turn(
    *,
    party_name: str,
    member_names: Sequence[str],
    party_location_id: str,
    shared_goal: str | None,
    user_message: str,
    turn_prose: str,
    allowed_locations: Sequence[LocationNode],
    edges: Sequence[LocationEdge],
    world_timestamp: str | None,
    clerk_profile: ModelProfile | None = None,
    llm_client_override: Any | None = None,
    prompt_template: str | None = None,
    known_secret_links: Sequence[MovementLinkOverride] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
) -> ExtractedRoutineResult:
    """Opt-in Phase 5 extraction for newly formed/split NPC parties when prose implies cyclical movement."""
    if len(allowed_locations) < 2:
        return ExtractedRoutineResult(has_routine=False, mode="manual")

    clock_parseable = is_world_clock_parseable(world_timestamp)
    eff_mode: MovementPlanMode = "routine" if clock_parseable else "manual"
    active_llm = llm_client_override or llm_client
    active_profile = clerk_profile or settings.clerk_profile

    prose_excerpt = _clean_text(turn_prose, max_len=900)
    user_excerpt = _clean_text(user_message, max_len=300)
    goal_text = _clean_text(shared_goal, max_len=240)
    members_text = ", ".join(_clean_text(m, max_len=80) for m in member_names if m)

    mode_instruction = (
        "- Clock is parseable: when `has_routine=true`, emit `mode='routine'` with 2-5 chronological HH:MM stops."
        if clock_parseable
        else "- Clock is custom/unparseable: when `has_routine=true`, emit `mode='manual'` with `loop=true` waypoints."
    )
    system_prompt = render_template(
        prompt_template or DEFAULT_ROUTINE_EXTRACTOR_SYSTEM,
        mode_instruction=mode_instruction,
    )
    user_prompt = (
        f"Newly Formed NPC Group: {_clean_text(party_name, max_len=120)} ({members_text})\n"
        f"Current Location ID: {party_location_id}\n"
        f"World Clock: {world_timestamp or 'Custom calendar'}\n"
        f"Shared Goal: {goal_text or 'None'}\n"
        f"Player Action: {user_excerpt}\n"
        f"Turn Prose Excerpt: {prose_excerpt}\n\n"
        f"{_format_locations_and_edges_context(allowed_locations, edges)}\n\n"
        "Extract a cyclical schedule ONLY if clearly implied; otherwise set `has_routine=false`."
    )

    try:
        with telemetry_phase_scope("phase5_clerk", f"Extract Party Routine: {party_name}"):
            llm_out = await active_llm.complete_structured(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                ExtractedMovementPlanLLMOutput,
                profile=active_profile,
                required_properties=list(ExtractedMovementPlanLLMOutput.model_fields.keys()),
            )
        normalized = _normalize_extracted_output(
            llm_out,
            allowed_locations=allowed_locations,
            clock_parseable=clock_parseable,
            preferred_mode=eff_mode,
            require_routine_flag=True,
        )
        if normalized.has_routine:
            if normalized.mode == "manual" and len(set(normalized.target_location_ids)) < 2:
                return ExtractedRoutineResult(has_routine=False, mode="manual")
            if normalized.mode == "routine":
                distinct_stops = {e.location_id for e in normalized.routine_entries}
                if not distinct_stops or distinct_stops == {party_location_id}:
                    return ExtractedRoutineResult(has_routine=False, mode="routine")
        return normalized
    except Exception as exc:
        logger.debug(
            "Opt-in party routine extraction skipped for '%s': %s",
            sanitize_log_value(party_name),
            sanitize_log_value(type(exc).__name__),
        )
        if settings.allow_offline_fallback and _ROUTINE_PROSE_HINT_RE.search(f"{goal_text} {prose_excerpt}"):
            return _build_offline_suggestion(
                allowed_locations=allowed_locations,
                start_location_id=party_location_id,
                world_timestamp=world_timestamp,
                clock_parseable=clock_parseable,
                preferred_mode=eff_mode,
                unit_label=_clean_text(party_name, max_len=120) or "NPC Group",
                goal_hint=goal_text or None,
            )
        return ExtractedRoutineResult(has_routine=False, mode=eff_mode)
