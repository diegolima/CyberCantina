"""Phase 5 Stage 0 Step 2: conditional location hydration and mismatch disambiguation."""

from __future__ import annotations

import inspect
import logging
import re
from typing import Any

from app.engine.clerk.context import ClerkTurnContext, resolve_clerk_llm_client
from app.engine.llm_client import ContentFilterBlockedError
from app.engine.spatial_geometry import (
    CandidateKnownLocation,
    extract_travel_cues,
    normalize_location_name_key,
)
from app.engine.telemetry import telemetry_phase_scope
from app.prompts import get_default_prompt
from app.schemas.turn import (
    ImprovisedLocationSpec,
    LocationDisambiguationResult,
    WorldPostTurnDelta,
)
from app.schemas.turn.post_turn_world import strip_leaked_location_id_suffix
from app.schemas.world import (
    DEFAULT_EDGE_SPEED_MODIFIER,
    DEFAULT_EXTERIOR_DISTANCE_METERS,
    DEFAULT_INTERIOR_DISTANCE_METERS,
    MAX_EDGE_DISTANCE_METERS,
    WALKING_METERS_PER_MINUTE,
    NeighborLocationView,
    normalize_compass_direction,
    normalize_edge_speed_modifier,
)
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.clerk.spatial_improviser")

_STOP_WORDS: frozenset[str] = frozenset(
    {
        "the",
        "a",
        "an",
        "of",
        "to",
        "in",
        "at",
        "on",
        "and",
        "or",
        "by",
        "for",
        "from",
        "into",
        "onto",
        "near",
        "inside",
        "outside",
        "back",
        "new",
        "old",
    }
)

_GENERIC_PLACE_NOUNS: frozenset[str] = frozenset(
    {
        "office",
        "room",
        "hall",
        "wing",
        "dorm",
        "dormitory",
        "dormitories",
        "corridor",
        "hallway",
        "passage",
        "building",
        "chamber",
        "suite",
        "tower",
        "garden",
        "alley",
        "street",
        "road",
        "lane",
        "shop",
        "store",
        "house",
        "floor",
        "level",
        "section",
        "area",
        "center",
        "centre",
        "entrance",
        "lobby",
        "quarters",
        "sanctuary",
        "study",
        "studio",
        "lab",
        "laboratory",
        "vault",
        "cellar",
        "basement",
        "attic",
        "annex",
        "courtyard",
        "square",
        "plaza",
        "market",
        "bar",
        "tavern",
        "inn",
        "cafe",
        "station",
        "bay",
        "deck",
        "cabin",
        "gate",
        "door",
        "threshold",
        "plaque",
        "unit",
    }
)

_RETRACE_KEYWORDS: tuple[str, ...] = (
    "back through",
    "retrace",
    "return along",
    "via the",
)

# Bounded, non-overlapping patterns (py/polynomial-redos safe)
_POSSESSIVE_RE = re.compile(r"([a-z0-9])'s\b")
_HYPHEN_CODE_RE = re.compile(r"\b([a-z]{1,3})-(\d{1,5}[a-z]{0,2})\b")
_UNIT_CODE_RE = re.compile(r"\b(?:[a-z]{1,3}\d{1,5}[a-z]{0,2}|\d{1,5}[a-z]{0,2})\b")
_WORD_TOKEN_RE = re.compile(r"[a-z0-9]+")
_EXTERIOR_CUE_RE = re.compile(
    r"\b(?:step(?:s|ped)?\s+outside|exit(?:s|ed)?\s+(?:into|to|the)|out\s+into\s+the\s+street|"
    r"outside\s+the\s+(?:building|club|bar|tavern|compound|academy|school)|"
    r"onto\s+the\s+(?:street|road|alley|plaza|courtyard)|into\s+the\s+street)\b",
    re.IGNORECASE,
)


def _normalize_location_tokens(
    name: str,
) -> tuple[set[str], set[str], set[str]]:
    """Return (all_tokens, distinctive_tokens, unit_codes) for a location name."""
    low = (name or "").strip().lower().replace("\u2019", "'").replace("\u2018", "'")
    low = _POSSESSIVE_RE.sub(r"\1", low)
    low = _HYPHEN_CODE_RE.sub(r"\1\2", low)
    codes = set(_UNIT_CODE_RE.findall(low))
    raw_tokens = _WORD_TOKEN_RE.findall(low)
    all_tokens = {tok for tok in raw_tokens if tok and tok not in _STOP_WORDS}
    distinctive = {tok for tok in all_tokens if tok not in _GENERIC_PLACE_NOUNS}
    return all_tokens, distinctive, codes


def has_location_name_mismatch(entered_name: str, target_name: str) -> bool:
    """Return True when `entered_name` appears to name a distinct place from `target_name`."""
    entered_all, entered_distinctive, entered_codes = _normalize_location_tokens(entered_name)
    target_all, target_distinctive, target_codes = _normalize_location_tokens(target_name)
    if not entered_all:
        return False

    # Case 1: Explicit room/unit code conflict (e.g. 'Room 14C' vs none, 'Dorm E-7' vs 'Dorm E-4')
    if entered_codes and (not target_codes or entered_codes != target_codes):
        return True

    # Case 2: One-sided generic shorthand (e.g. 'The Garden' -> 'The Rose Garden')
    if not entered_distinctive:
        if entered_all <= target_all:
            return False
        # Case 3: Unrelated generic place noun (e.g. 'The Cellar' -> 'The Bar')
        return True

    # Case 4: Distinctive modifier mismatch (e.g. 'Student Council Office' vs 'Headmistress's Office')
    return not bool(entered_distinctive & target_distinctive)


def has_zero_token_overlap(entered_name: str, target_name: str) -> bool:
    """Return True when normalized non-stop-word tokens of both location names are completely disjoint."""
    entered_all, _, _ = _normalize_location_tokens(entered_name)
    target_all, _, _ = _normalize_location_tokens(target_name)
    return bool(entered_all) and not bool(entered_all & target_all)


def _is_retrace_message(ctx: ClerkTurnContext) -> bool:
    msg_low = ctx.completed_turn.user_message.lower()
    return any(kw in msg_low for kw in _RETRACE_KEYWORDS)


def _apply_candidate_snap(
    ctx: ClerkTurnContext,
    world_delta: WorldPostTurnDelta,
    cand: CandidateKnownLocation,
) -> None:
    if _is_retrace_message(ctx) and cand.shortest_path is not None:
        world_delta.transition_type = "move_existing"
    else:
        world_delta.transition_type = "connect_existing"
    world_delta.target_location_id = cand.location.id
    world_delta.improvised_location = None
    world_delta.improvised_link = None


def build_fallback_improvised_location(
    ctx: ClerkTurnContext,
    entered_name: str | None = None,
) -> ImprovisedLocationSpec:
    """Construct a deterministic valid ImprovisedLocationSpec when Step 2 LLM hydration fails."""
    raw_name = strip_leaked_location_id_suffix(entered_name or "")
    if not raw_name:
        raw_name = strip_leaked_location_id_suffix(
            ctx.completed_turn.pre_turn.target_location_hint or ""
        )
    if not raw_name:
        raw_name = "Uncharted Annex"
    name = raw_name[:120]

    combined = f"{ctx.completed_turn.user_message}\n{ctx.completed_turn.raw_prose}"
    cues = extract_travel_cues(combined)
    is_exterior = bool(_EXTERIOR_CUE_RE.search(combined))
    eff_speed = normalize_edge_speed_modifier(
        cues.speed_modifier or DEFAULT_EDGE_SPEED_MODIFIER
    )

    if cues.distance_meters is not None:
        dist_m = cues.distance_meters
    elif cues.duration_minutes is not None:
        dist_m = max(
            1,
            min(
                MAX_EDGE_DISTANCE_METERS,
                int(round(cues.duration_minutes * WALKING_METERS_PER_MINUTE * eff_speed)),
            ),
        )
    else:
        dist_m = (
            DEFAULT_EXTERIOR_DISTANCE_METERS
            if is_exterior
            else DEFAULT_INTERIOR_DISTANCE_METERS
        )

    compass = normalize_compass_direction(None, f"{name} {combined[:400]}")
    return ImprovisedLocationSpec(
        name=name,
        summary=f"Newly entered area adjoining {ctx.active_location.name}.",
        description=(
            f"{name} lies beyond {ctx.active_location.name}, entered during the latest scene."
        ),
        environmental_tags=["uncharted", "exterior" if is_exterior else "interior"],
        entry_direction_label=f"Passage to {name}"[:80],
        return_direction_label=f"Back to {ctx.active_location.name}"[:80],
        compass_direction=compass,
        distance_meters=dist_m,
        is_exterior=is_exterior,
        distance_mode="non_euclidean" if cues.is_non_euclidean else "flexible",
        is_vertical=cues.is_vertical,
    )


def _resolve_improvise_system_prompt(ctx: ClerkTurnContext) -> str:
    return ctx.improvise_location_prompt_template or get_default_prompt(
        "clerk_improvise_location_system"
    )


def _build_turn_excerpt(ctx: ClerkTurnContext) -> str:
    prose = (ctx.completed_turn.raw_prose or "").strip()
    if len(prose) > 2200:
        prose = prose[:1100] + "\n...\n" + prose[-1000:]
    user_msg = (ctx.completed_turn.user_message or "").strip()
    speaker_label = (
        "Narrator"
        if (ctx.is_narrator_turn or ctx.is_solo_turn or ctx.character is None)
        else ctx.character.name
    )
    return f"User Message: {user_msg}\n{speaker_label} Response:\n{prose}"


def _build_hydration_messages(
    ctx: ClerkTurnContext,
    entered_name: str,
) -> list[dict[str, str]]:
    hint = (ctx.completed_turn.pre_turn.target_location_hint or "").strip()
    hint_line = f"Pre-Turn Location Hint: {hint}\n" if hint else ""
    user_content = (
        "TASK: HYDRATE NEW IMPROVISED LOCATION\n"
        "Return ONLY a JSON object matching ImprovisedLocationSpec.\n"
        f"Origin Location: {ctx.active_location.name} ({ctx.active_location.summary})\n"
        f"Origin Description: {ctx.active_location.description[:400]}\n"
        f"Target New Location Name: {entered_name or 'Uncharted Space'}\n"
        f"{hint_line}"
        f"{_build_turn_excerpt(ctx)}"
    )
    return [
        {"role": "system", "content": _resolve_improvise_system_prompt(ctx)},
        {"role": "user", "content": user_content},
    ]


def _build_disambiguation_target_context(
    target_id: str | None,
    candidate_by_id: dict[str, CandidateKnownLocation],
) -> str:
    if target_id and target_id in candidate_by_id:
        cand = candidate_by_id[target_id]
        if cand.geometric_offset is not None:
            geo = cand.geometric_offset
            return f"non-adjacent shortcut (~{geo.distance_meters}m {geo.bearing} away)"
        if cand.shortest_path is not None:
            return f"non-adjacent shortcut ({cand.shortest_path.hop_count} hops away)"
        return "non-adjacent known location"
    return "adjacent Known Exit"


def _build_disambiguation_messages(
    ctx: ClerkTurnContext,
    *,
    entered_name: str,
    target_name: str,
    target_summary: str,
    target_id: str,
    transition_type: str = "move_existing",
    target_context: str = "adjacent Known Exit",
) -> list[dict[str, str]]:
    pre_intent = ctx.completed_turn.pre_turn.spatial_intent
    pre_hint = (ctx.completed_turn.pre_turn.target_location_hint or "").strip()
    pre_hint_suffix = f" (target hint: {pre_hint})" if pre_hint else ""
    user_content = (
        "TASK: DISAMBIGUATE EXISTING EXIT VS. NEW UNMAPPED LOCATION\n"
        "Return ONLY a JSON object matching LocationDisambiguationResult.\n"
        f"Origin Location: {ctx.active_location.name}\n"
        f"Prose Destination Name: {entered_name}\n"
        f"Pre-Turn Spatial Intent: {pre_intent}{pre_hint_suffix}\n"
        f"Step 1 Proposal: {transition_type}\n"
        f"Candidate Existing Location: {target_name} (id='{target_id}'; {target_context}; summary: {target_summary})\n"
        "First write `reason` comparing the room actually entered in prose against the candidate existing location "
        "(do NOT treat an unmapped room in another wing or corridor as an alias for a distant non-adjacent location). "
        "Then emit `decision`: `'improvise_new'` with a complete `improvised_location` if prose entered a distinct unmapped "
        "room/area, or `'confirm_existing'` with `improvised_location: null` ONLY if prose genuinely entered that exact existing location under an alias.\n\n"
        f"{_build_turn_excerpt(ctx)}"
    )
    return [
        {"role": "system", "content": _resolve_improvise_system_prompt(ctx)},
        {"role": "user", "content": user_content},
    ]


async def _call_clerk_structured(
    ctx: ClerkTurnContext,
    messages: list[dict[str, str]],
    schema_cls: type[Any],
) -> Any:
    client = resolve_clerk_llm_client()
    kwargs: dict[str, Any] = {"profile": ctx.clerk_prof}
    try:
        sig = inspect.signature(client.complete_structured)
        has_varkw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        if has_varkw or "required_properties" in sig.parameters:
            kwargs["required_properties"] = list(schema_cls.model_fields.keys())
    except (TypeError, ValueError):
        pass
    return await client.complete_structured(messages, schema_cls, **kwargs)


async def _hydrate_new_location(
    ctx: ClerkTurnContext,
    world_delta: WorldPostTurnDelta,
    entered_name: str,
) -> WorldPostTurnDelta:
    try:
        with telemetry_phase_scope("phase5_clerk", "Location Improviser"):
            spec = await _call_clerk_structured(
                ctx,
                _build_hydration_messages(ctx, entered_name),
                ImprovisedLocationSpec,
            )
        world_delta.transition_type = "improvise_new"
        world_delta.target_location_id = None
        world_delta.improvised_link = None
        world_delta.improvised_location = spec
        return world_delta
    except ContentFilterBlockedError:
        raise
    except Exception as exc:
        logger.warning(
            "Step 2A location hydration failed for '%s' (%s); using deterministic fallback.",
            sanitize_log_value(entered_name or ctx.active_location.name),
            sanitize_log_value(exc),
        )
        world_delta.transition_type = "improvise_new"
        world_delta.target_location_id = None
        world_delta.improvised_link = None
        world_delta.improvised_location = build_fallback_improvised_location(
            ctx, entered_name
        )
        return world_delta


async def _disambiguate_location_mismatch(
    ctx: ClerkTurnContext,
    world_delta: WorldPostTurnDelta,
    *,
    entered_name: str,
    target_name: str,
    target_summary: str,
    target_id: str,
    transition_type: str = "move_existing",
    target_context: str = "adjacent Known Exit",
) -> WorldPostTurnDelta:
    try:
        with telemetry_phase_scope("phase5_clerk", "Location Disambiguator"):
            result: LocationDisambiguationResult = await _call_clerk_structured(
                ctx,
                _build_disambiguation_messages(
                    ctx,
                    entered_name=entered_name,
                    target_name=target_name,
                    target_summary=target_summary,
                    target_id=target_id,
                    transition_type=transition_type,
                    target_context=target_context,
                ),
                LocationDisambiguationResult,
            )
        should_improvise = result.decision == "improvise_new"
        if (
            not should_improvise
            and result.improvised_location is not None
            and (result.improvised_location.name or "").strip()
            and has_location_name_mismatch(result.improvised_location.name, target_name)
        ):
            logger.info(
                "Step 2B returned confirm_existing alongside distinct improvised_location '%s' vs '%s'; promoting to improvise_new.",
                sanitize_log_value(result.improvised_location.name),
                sanitize_log_value(target_name),
            )
            should_improvise = True

        if should_improvise:
            world_delta.transition_type = "improvise_new"
            world_delta.target_location_id = None
            world_delta.improvised_link = None
            world_delta.improvised_location = (
                result.improvised_location
                if result.improvised_location is not None
                else build_fallback_improvised_location(ctx, entered_name)
            )
        return world_delta
    except ContentFilterBlockedError:
        raise
    except Exception as exc:
        logger.warning(
            "Step 2B location disambiguation failed for '%s' vs '%s' (%s); keeping Step 1 target.",
            sanitize_log_value(entered_name),
            sanitize_log_value(target_name),
            sanitize_log_value(exc),
        )
        return world_delta


async def resolve_spatial_improvisation_step2(
    ctx: ClerkTurnContext,
    world_delta: WorldPostTurnDelta,
) -> WorldPostTurnDelta:
    """Resolve Mode A hydration or Mode B mismatch disambiguation after Step 1 live Clerk output."""
    neighbor_by_id: dict[str, NeighborLocationView] = {
        n.destination.id: n for n in ctx.neighbors
    }
    neighbor_by_norm_name: dict[str, NeighborLocationView] = {
        normalize_location_name_key(n.destination.name): n
        for n in ctx.neighbors
        if normalize_location_name_key(n.destination.name)
    }
    candidate_by_id: dict[str, CandidateKnownLocation] = {
        c.location.id: c for c in ctx.candidate_known_locations
    }
    candidate_by_norm_name: dict[str, CandidateKnownLocation] = {
        normalize_location_name_key(c.location.name): c
        for c in ctx.candidate_known_locations
        if normalize_location_name_key(c.location.name)
    }

    entered_name = (world_delta.entered_location_name or "").strip()
    norm_entered = normalize_location_name_key(entered_name) if entered_name else ""
    norm_active = normalize_location_name_key(ctx.active_location.name)

    if world_delta.transition_type == "improvise_new":
        if world_delta.improvised_location is not None:
            return world_delta
        if norm_entered:
            if norm_entered == norm_active:
                world_delta.transition_type = "stay"
                world_delta.target_location_id = None
                world_delta.improvised_location = None
                return world_delta
            if norm_entered in neighbor_by_norm_name:
                world_delta.transition_type = "move_existing"
                world_delta.target_location_id = neighbor_by_norm_name[
                    norm_entered
                ].destination.id
                world_delta.improvised_location = None
                return world_delta
            if norm_entered in candidate_by_norm_name:
                _apply_candidate_snap(
                    ctx, world_delta, candidate_by_norm_name[norm_entered]
                )
                return world_delta
        return await _hydrate_new_location(ctx, world_delta, entered_name)

    if world_delta.transition_type not in ("move_existing", "connect_existing"):
        return world_delta
    if not norm_entered:
        return world_delta

    target_id = world_delta.target_location_id or (
        world_delta.improvised_link.to_location_id
        if world_delta.improvised_link is not None
        else None
    )
    target_loc = None
    if target_id and target_id in neighbor_by_id:
        target_loc = neighbor_by_id[target_id].destination
    elif target_id and target_id in candidate_by_id:
        target_loc = candidate_by_id[target_id].location

    if target_loc is not None and norm_entered == normalize_location_name_key(
        target_loc.name
    ):
        return world_delta
    if norm_entered in neighbor_by_norm_name:
        world_delta.transition_type = "move_existing"
        world_delta.target_location_id = neighbor_by_norm_name[
            norm_entered
        ].destination.id
        world_delta.improvised_link = None
        return world_delta
    if norm_entered in candidate_by_norm_name:
        _apply_candidate_snap(ctx, world_delta, candidate_by_norm_name[norm_entered])
        return world_delta
    if norm_entered == norm_active:
        return world_delta
    if target_loc is None:
        if target_id and ctx.world_for_secrets is not None:
            world_loc_ids = {loc.id for loc in ctx.world_for_secrets.locations}
            if target_id in world_loc_ids:
                return world_delta
        return await _hydrate_new_location(ctx, world_delta, entered_name)

    if not has_location_name_mismatch(entered_name, target_loc.name):
        return world_delta

    if (
        world_delta.transition_type == "connect_existing"
        and ctx.completed_turn.pre_turn.spatial_intent == "explore_new"
        and has_zero_token_overlap(entered_name, target_loc.name)
    ):
        logger.info(
            "Step 2 bypassing Mode B for explore_new connect_existing zero-overlap mismatch: '%s' vs '%s'; hydrating directly.",
            sanitize_log_value(entered_name),
            sanitize_log_value(target_loc.name),
        )
        return await _hydrate_new_location(ctx, world_delta, entered_name)

    target_context = _build_disambiguation_target_context(target_id, candidate_by_id)
    return await _disambiguate_location_mismatch(
        ctx,
        world_delta,
        entered_name=entered_name,
        target_name=target_loc.name,
        target_summary=target_loc.summary,
        target_id=target_loc.id,
        transition_type=world_delta.transition_type,
        target_context=target_context,
    )
