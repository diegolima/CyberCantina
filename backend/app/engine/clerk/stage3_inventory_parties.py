"""Phase 5 clerk Stage 3: inventory arbitration and deterministic party/spatial reconciliation."""

from __future__ import annotations

from collections.abc import Sequence
import re

from app.engine.character_agent import (
    arbitrate_inventory_disputes_detailed,
    detect_inventory_disputes,
    enforce_permanent_item_locks,
)
from app.engine.clerk.context import ClerkTurnContext
from app.engine.parties import (
    is_character_mentioned_word_bounded,
    resolve_phase5_spatial_and_parties,
)
from app.engine.spatial_access import apply_edge_block_overrides
from app.schemas.actor_identity import party_contains_controlled_actor
from app.schemas.character import CharacterRecord
from app.schemas.party import MovementPlan
from app.schemas.turn import Phase4ProgressEvent
from app.schemas.turn.post_turn_world import strip_leaked_location_id_suffix


_EMBEDDED_CHAR_ID_RE = re.compile(r"\bid\s*=\s*['\"]?([a-zA-Z0-9_-]{1,64})['\"]?", re.IGNORECASE)


def _normalize_world_accompanying_ids(
    raw_entries: Sequence[str] | None,
    scene_characters: Sequence[CharacterRecord],
) -> set[str]:
    if not raw_entries or not scene_characters:
        return set()
    by_id = {c.id: c.id for c in scene_characters}
    by_full_low = {
        " ".join(c.name.strip().split()).lower(): c.id
        for c in scene_characters
        if c.name.strip()
    }
    first_tok_counts: dict[str, int] = {}
    by_first_low: dict[str, str] = {}
    for ch in scene_characters:
        parts = ch.name.strip().lower().split()
        if parts:
            ft = parts[0]
            first_tok_counts[ft] = first_tok_counts.get(ft, 0) + 1
            by_first_low[ft] = ch.id

    resolved: set[str] = set()
    for raw in raw_entries:
        tok = str(raw or "").strip().strip("'\"")
        if not tok:
            continue
        if tok in by_id:
            resolved.add(tok)
            continue
        emb = _EMBEDDED_CHAR_ID_RE.search(tok)
        if emb and emb.group(1) in by_id:
            resolved.add(emb.group(1))
            continue
        stripped_low = " ".join(strip_leaked_location_id_suffix(tok).lower().split())
        if not stripped_low or stripped_low in ("user", "player", "none", "null", "n/a"):
            continue
        if stripped_low in by_full_low:
            resolved.add(by_full_low[stripped_low])
        elif stripped_low in by_first_low and first_tok_counts.get(stripped_low, 0) == 1:
            resolved.add(by_first_low[stripped_low])
    return resolved


def _compute_prose_engaged_char_ids(ctx: ClerkTurnContext) -> set[str]:
    combined_text = (
        f"{ctx.completed_turn.user_message or ''}\n{ctx.completed_turn.raw_prose or ''}"
    )
    whispers = ctx.decomposed_msg.whispers_by_character_id
    return {
        ch.id
        for ch in ctx.scene_characters
        if ch.id not in ctx.fast_pathed_char_ids
        and (
            ch.id == ctx.completed_turn.actor_id
            or ch.id in whispers
            or is_character_mentioned_word_bounded(ch.name, combined_text)
        )
    }


async def arbitrate_inventory_and_reconcile_parties(ctx: ClerkTurnContext) -> None:
    """Enforce permanent item locks, arbitrate disputes, and reconcile parties/co-location."""
    ctx.arbitration_notes = list(ctx.arbitration_notes)
    ctx.arbitration_rulings = []
    if not ctx.is_narrator_turn and ctx.char_deltas and not ctx.inventory_clerk_ran:
        perm_notes = enforce_permanent_item_locks(
            scene_characters=ctx.scene_characters,
            prev_states_by_char=ctx.prev_states_by_char,
            character_deltas=ctx.char_deltas,
        )
        ctx.arbitration_notes.extend(perm_notes)

        disputes = detect_inventory_disputes(
            scene_characters=ctx.scene_characters,
            prev_states_by_char=ctx.prev_states_by_char,
            character_deltas=ctx.char_deltas,
        )
        if disputes:
            contested_keys = list({cid for d in disputes for cid in d.claimant_ids})
            if "clerk" not in contested_keys:
                contested_keys.append("clerk")
            await ctx.emit_progress(
                Phase4ProgressEvent(
                    event="phase4_arbitration_start",
                    turn_id=ctx.completed_turn.id,
                    contested_agent_keys=contested_keys,
                )
            )
            eff_pov = ctx.effective_pov_actor_id()
            ctx.char_deltas, arb_notes, rulings = await arbitrate_inventory_disputes_detailed(
                disputes=disputes,
                scene_characters=ctx.scene_characters,
                character_deltas=ctx.char_deltas,
                completed_turn=ctx.completed_turn,
                profile=ctx.clerk_prof,
                prompt_template=ctx.arbitration_prompt_template,
                primary_target_id=eff_pov,
            )
            ctx.arbitration_rulings = rulings
            ctx.arbitration_notes.extend(arb_notes)

    all_char_locations: dict[str, str] = {
        cid: st.current_location_id
        for cid, st in (ctx.completed_turn.character_states or {}).items()
    }
    for ch in ctx.scene_characters:
        all_char_locations[ch.id] = ctx.active_location.id
    for kp in ctx.known_participants:
        all_char_locations.setdefault(kp.id, ctx.active_location.id)
    ctx.all_char_locations = all_char_locations

    cogs_for_resolution = dict(ctx.completed_turn.cognitions or {})
    if (
        ctx.completed_turn.actor_id not in ("__narrator__", "__arrival__", "__solo__", "__fast_travel__")
        and ctx.completed_turn.actor_id not in cogs_for_resolution
    ):
        cogs_for_resolution[ctx.completed_turn.actor_id] = ctx.completed_turn.cognition

    if ctx.world_rec is None:
        try:
            ctx.world_rec = ctx.repo.get_world(
                ctx.world_id, valid_turn_ids=ctx.valid_turn_ids, campaign_id=ctx.campaign_id
            )
        except Exception:
            ctx.world_rec = None

    prior_char_movement_plans: dict[str, MovementPlan | None] = {
        cid: st.movement_plan
        for cid, st in (ctx.completed_turn.character_states or {}).items()
    }
    for cid, prev_st in ctx.prev_states_by_char.items():
        if prior_char_movement_plans.get(cid) is None and prev_st.movement_plan is not None:
            prior_char_movement_plans[cid] = prev_st.movement_plan
    ctx.prior_char_movement_plans = prior_char_movement_plans
    ctx.phase5_char_plans = {}

    eff_pov = ctx.effective_pov_actor_id()
    ctx.pre_on_scene_party_ids = {
        p.id
        for p in (ctx.completed_turn.world_snapshot.parties or ())
        if not party_contains_controlled_actor(
            p.member_ids,
            active_pov_actor_id=eff_pov,
            persona_character_id=ctx.effective_controlled_persona_id(),
        )
        and p.location_id == ctx.active_location.id
        and not (p.movement_plan is not None and p.movement_plan.in_transit)
    }
    ctx.pre_on_scene_char_ids = {
        cid
        for cid, st in (ctx.completed_turn.character_states or {}).items()
        if st.current_location_id == ctx.active_location.id
        and not (st.movement_plan is not None and st.movement_plan.in_transit)
    }

    ctx.excused_departed_party_ids = set()
    ctx.excused_departed_char_ids = set()
    ctx.excused_in_transit_char_ids = set()
    world_rec = ctx.world_rec
    world_accompanying_char_ids = _normalize_world_accompanying_ids(
        ctx.world_delta.accompanying_character_ids,
        ctx.scene_characters,
    )
    prose_engaged_char_ids = _compute_prose_engaged_char_ids(ctx)
    resolved_parties, resolved_end_locs, party_event_delta = resolve_phase5_spatial_and_parties(
        prior_parties=list(ctx.completed_turn.world_snapshot.parties or []),
        start_location_id=ctx.active_location.id,
        new_player_location_id=ctx.new_location_id,
        all_character_locations=all_char_locations,
        cognitions=cogs_for_resolution,
        char_deltas=ctx.char_deltas,
        valid_neighbor_ids=ctx.valid_neighbor_ids,
        is_narrator_turn=ctx.is_narrator_turn,
        party_action=ctx.completed_turn.pre_turn.party_action,
        turn_id=ctx.completed_turn.id,
        name_map=ctx.char_name_map,
        prior_char_movement_plans=prior_char_movement_plans,
        updated_char_plans_out=ctx.phase5_char_plans,
        edges=apply_edge_block_overrides(
            world_rec.edges, ctx.updated_world_snapshot.edge_block_overrides
        )
        if world_rec is not None
        else (),
        valid_location_ids={loc.id for loc in world_rec.locations} if world_rec is not None else set(),
        world_timestamp=ctx.new_timestamp,
        prev_world_timestamp=ctx.current_timestamp,
        turn_elapsed_minutes=ctx.turn_elapsed,
        prev_physical_stances={
            cid: st.physical_stance for cid, st in ctx.prev_states_by_char.items()
        },
        location_names=(
            {loc.id: loc.name for loc in world_rec.locations}
            if world_rec is not None
            else {ctx.active_location.id: ctx.active_location.name}
        ),
        excused_departed_party_ids_out=ctx.excused_departed_party_ids,
        excused_departed_char_ids_out=ctx.excused_departed_char_ids,
        excused_in_transit_char_ids_out=ctx.excused_in_transit_char_ids,
        choice_target_ids=set(ctx.completed_turn.pre_turn.choice_resolutions.keys()),
        world_accompanying_char_ids=world_accompanying_char_ids,
        prose_engaged_char_ids=prose_engaged_char_ids,
        player_actor_id=eff_pov,
        persona_character_id=ctx.effective_controlled_persona_id(),
        prev_autonomy_stances={cid: getattr(st, "autonomy_stance", "autonomous") for cid, st in {**(ctx.completed_turn.character_states or {}), **ctx.prev_states_by_char}.items()},
    )
    ctx.updated_world_snapshot.parties = resolved_parties
    ctx.resolved_end_locs = resolved_end_locs
    ctx.party_event_delta = party_event_delta
