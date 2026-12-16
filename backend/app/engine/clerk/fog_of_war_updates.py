"""Per-character Fog-of-War live updates on travel, witnessed reveals, and gossip."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from app.db.repos.fog_of_war import collect_ancestor_container_ids, merge_discovered_states
from app.engine.clerk.actor_disclosures import snapshot_preservation_fields
from app.engine.clerk.gossip import (
    _QUOTED_DIALOGUE_RE,
    _attribute_quote_speakers,
    _build_character_name_patterns,
)
from app.engine.movement import get_in_transit_character_ids
from app.schemas.actor_identity import is_controlled_actor
from app.schemas.character import CharacterDiscoveredState, CharacterRecord, CharacterStateSnapshot
from app.schemas.persona import PersonaItemInstance
from app.schemas.turn import TurnNodeRecord
from app.schemas.world import LocationNode, WorldRecord

if TYPE_CHECKING:
    from app.engine.clerk.context import ClerkTurnContext

_PASSAGE_GOSSIP_HINTS = (
    "door",
    "passage",
    "tunnel",
    "corridor",
    "hatch",
    "stair",
    "gate",
    "path",
    "route",
    "way",
    "leads",
    "connects",
    "hidden",
    "secret",
    "entrance",
    "exit",
    "bridge",
)


def resolve_effective_pov_actor_id(ctx: ClerkTurnContext) -> str | None:
    """Resolve the active POV character ID from turn, context, or persona fallback."""
    return (
        (ctx.pov_actor_id or "").strip()
        or (ctx.completed_turn.pov_actor_id or "").strip()
        or (ctx.active_pov_actor_id or "").strip()
        or (ctx.persona_character_id or "").strip()
        or None
    )


def _merge_actor_discovery(
    st: CharacterStateSnapshot,
    *,
    visited_locations: list[str] = (),  # type: ignore[assignment]
    visited_containers: list[str] = (),  # type: ignore[assignment]
    revealed_lore: list[str] = (),  # type: ignore[assignment]
    revealed_edges: list[str] = (),  # type: ignore[assignment]
    revealed_props: list[str] = (),  # type: ignore[assignment]
    met_characters: list[str] = (),  # type: ignore[assignment]
) -> CharacterStateSnapshot:
    extra = CharacterDiscoveredState(
        visited_location_ids=list(visited_locations),
        visited_container_ids=list(visited_containers),
        revealed_lore_ids=list(revealed_lore),
        revealed_edge_ids=list(revealed_edges),
        revealed_prop_ids=list(revealed_props),
        met_character_ids=[m for m in met_characters if m and m != st.character_id],
    )
    merged = merge_discovered_states(st.discovered_state, extra)
    if merged == st.discovered_state:
        return st
    return st.model_copy(update={"discovered_state": merged})


def _ensure_pov_snapshot_in_updated(
    ctx: ClerkTurnContext,
    pov_id: str,
) -> CharacterStateSnapshot:
    existing = ctx.updated_states_by_char.get(pov_id)
    if existing is None:
        base = (ctx.completed_turn.character_states or {}).get(pov_id)
        if base is None and ctx.prior_branch_turns:
            base = (ctx.prior_branch_turns[-1].character_states or {}).get(pov_id)
        if base is not None:
            existing = base.model_copy(
                update={
                    "turn_id": ctx.completed_turn.id,
                    "current_location_id": ctx.new_location_id,
                    **snapshot_preservation_fields(base),
                }
            )
        else:
            pov_char = next((p for p in ctx.known_participants if p.id == pov_id), None)
            if pov_char is None:
                get_char_fn = getattr(ctx.repo, "get_character", None)
                if callable(get_char_fn):
                    try:
                        pov_char = get_char_fn(
                            pov_id,
                            campaign_id=ctx.campaign_id,
                            valid_turn_ids=ctx.valid_turn_ids,
                        )
                    except Exception:
                        pov_char = None
            ps = ctx.persona_snapshot
            existing = CharacterStateSnapshot(
                turn_id=ctx.completed_turn.id,
                character_id=pov_id,
                current_location_id=ctx.new_location_id,
                mood_label=pov_char.baseline_psyche.mood_label if pov_char else "Measured / Alert",
                valence=pov_char.baseline_psyche.valence if pov_char else 0.0,
                arousal=pov_char.baseline_psyche.arousal if pov_char else 0.4,
                active_want=pov_char.baseline_psyche.default_want if pov_char else "Stay vigilant",
                active_plan=pov_char.baseline_psyche.default_plan if pov_char else "Assess surroundings",
                equipped=list(pov_char.equipped) if pov_char else [],
                inventory=list(pov_char.inventory) if pov_char else [],
                discovered_state=CharacterDiscoveredState(),
            )
            if ps is not None and pov_id == ctx.persona_character_id and not existing.equipped and not existing.inventory:
                from app.schemas.character import ItemInstance

                existing = existing.model_copy(
                    update={
                        "equipped": [ItemInstance.model_validate(it.model_dump()) for it in ps.equipped],
                        "inventory": [ItemInstance.model_validate(it.model_dump()) for it in ps.inventory],
                    }
                )
    if ctx.current_player_state is not None and ctx.player_state_settled:
        from app.schemas.character import ItemInstance

        ps_state = ctx.current_player_state
        existing = existing.model_copy(
            update={
                "equipped": [
                    ItemInstance.model_validate(it.model_dump())
                    if isinstance(it, PersonaItemInstance)
                    else it
                    for it in ps_state.equipped
                ],
                "inventory": [
                    ItemInstance.model_validate(it.model_dump())
                    if isinstance(it, PersonaItemInstance)
                    else it
                    for it in ps_state.inventory
                ],
                "bypass_blocked_links": list(ps_state.player_bypass_blocked_links),
                "physical_stance": ctx.resolved_player_stance,
                "physical_context": ctx.resolved_player_context,
            }
        )
    ctx.updated_states_by_char[pov_id] = existing
    return existing


def _term_in_text_boundary(term: str, text_low: str) -> bool:
    clean = term.strip().lower()
    if len(clean) < 3:
        return False
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(clean)}(?![a-z0-9])", text_low))


def _propagate_world_discovery_gossip(
    ctx: ClerkTurnContext,
    *,
    world: WorldRecord | None,
    listener_ids: list[str],
    locations_by_id: dict[str, LocationNode],
) -> None:
    if world is None or len(listener_ids) < 2 or not (ctx.completed_turn.raw_prose or "").strip():
        return
    present_list = list(ctx.scene_characters)
    if not present_list:
        return

    quote_spans: list[tuple[str, int, int]] = []
    for qm in _QUOTED_DIALOGUE_RE.finditer(ctx.completed_turn.raw_prose):
        inner = qm.group(1) if qm.group(1) is not None else (qm.group(2) or "")
        if inner.strip():
            quote_spans.append((inner, qm.start(), qm.end()))
    if not quote_spans:
        return

    present_ids = {c.id for c in present_list}
    name_patterns = _build_character_name_patterns(present_list)
    speaker_id = (
        ctx.completed_turn.actor_id
        if ctx.completed_turn.actor_id not in ("__narrator__", "__solo__", "__arrival__", "__fast_travel__")
        else None
    )
    quotes_by_speaker: dict[str, list[str]] = {}
    for inner, q_start, q_end in quote_spans:
        for sid in _attribute_quote_speakers(
            ctx.completed_turn.raw_prose,
            q_start,
            q_end,
            inner,
            present_char_ids=present_ids,
            name_patterns=name_patterns,
            speaker_id=speaker_id,
        ):
            quotes_by_speaker.setdefault(sid, []).append(inner.lower())

    secret_lore_by_id = {}
    for ln in world.lore_nodes or ():
        if ln.category == "secret":
            canon_id = ln.origin_lore_id or ln.id
            secret_lore_by_id[canon_id] = ln
            secret_lore_by_id[ln.id] = ln
    for loc in world.locations or ():
        for ln in loc.lore_nodes or ():
            if ln.category == "secret":
                canon_id = ln.origin_lore_id or ln.id
                secret_lore_by_id[canon_id] = ln
                secret_lore_by_id[ln.id] = ln
    for cont in world.containers or ():
        for ln in cont.lore_nodes or ():
            if ln.category == "secret":
                canon_id = ln.origin_lore_id or ln.id
                secret_lore_by_id[canon_id] = ln
                secret_lore_by_id[ln.id] = ln

    secret_edges_by_id = {e.id: e for e in world.edges if e.is_secret}

    for src in present_list:
        src_quotes = quotes_by_speaker.get(src.id)
        src_st = ctx.updated_states_by_char.get(src.id)
        if not src_quotes or src_st is None:
            continue

        gossiped_lore: list[str] = []
        for lid in src_st.discovered_state.revealed_lore_ids:
            ln = secret_lore_by_id.get(lid)
            if ln is None:
                continue
            terms = [ln.title, *(ln.entity_tags or ())]
            if any(_term_in_text_boundary(t, qt) for qt in src_quotes for t in terms if t):
                gossiped_lore.append(lid)

        gossiped_edges: list[str] = []
        for eid in src_st.discovered_state.revealed_edge_ids:
            edge = secret_edges_by_id.get(eid)
            if edge is None:
                continue
            dest_loc = locations_by_id.get(edge.to_location_id)
            src_loc = locations_by_id.get(edge.from_location_id)
            dest_name = dest_loc.name if dest_loc else ""
            src_name = src_loc.name if src_loc else ""
            dir_lbl = edge.direction_label or ""
            for qt in src_quotes:
                mentions_place = (
                    (dest_name and _term_in_text_boundary(dest_name, qt))
                    or (src_name and _term_in_text_boundary(src_name, qt))
                    or (len(dir_lbl.strip()) >= 4 and _term_in_text_boundary(dir_lbl, qt))
                )
                has_passage_cue = any(h in qt for h in _PASSAGE_GOSSIP_HINTS)
                if mentions_place and has_passage_cue:
                    gossiped_edges.append(eid)
                    break

        if not gossiped_lore and not gossiped_edges:
            continue
        for rec_id in listener_ids:
            if rec_id == src.id:
                continue
            rec_st = ctx.updated_states_by_char.get(rec_id)
            if rec_st is not None:
                ctx.updated_states_by_char[rec_id] = _merge_actor_discovery(
                    rec_st,
                    revealed_lore=gossiped_lore,
                    revealed_edges=gossiped_edges,
                )


def _silent_threshold_char_ids(completed_turn: TurnNodeRecord, threshold_chars: list[CharacterRecord]) -> set[str]:
    silent: set[str] = set()
    cogs = completed_turn.cognitions or {}
    for tc in threshold_chars:
        cog = cogs.get(tc.id)
        if cog is not None and not cog.skipped and getattr(cog, "door_decision", None) == "ignore_silent":
            silent.add(tc.id)
    return silent


def _collect_fow_deltas(
    ctx: ClerkTurnContext,
    world: WorldRecord | None,
) -> tuple[list[str], list[str], list[str]]:
    prior_snap = (
        ctx.prior_branch_turns[-1].world_snapshot
        if ctx.prior_branch_turns
        else ctx.completed_turn.world_snapshot
    )
    new_edge_ids = list(
        dict.fromkeys([
            *(ctx.newly_discovered_edge_ids or ()),
            *([ctx.moved_neighbor.edge_id] if ctx.moved_neighbor and ctx.moved_neighbor.edge_id else []),
        ])
    )
    if world is not None and ctx.moved_neighbor is not None:
        dest_id = ctx.moved_neighbor.destination.id
        for edge in world.edges:
            if (
                (edge.from_location_id == ctx.active_location.id and edge.to_location_id == dest_id)
                or (edge.from_location_id == dest_id and edge.to_location_id == ctx.active_location.id)
            ) and edge.id not in new_edge_ids:
                if edge.is_secret or edge.id in (ctx.updated_world_snapshot.revealed_edge_ids or ()):
                    new_edge_ids.append(edge.id)
    prior_rev_edges = set(prior_snap.revealed_edge_ids or ())
    delta_rev_edges = list(dict.fromkeys([
        *new_edge_ids,
        *(eid for eid in (ctx.updated_world_snapshot.revealed_edge_ids or ()) if eid not in prior_rev_edges),
    ]))
    prior_rev_props = set(prior_snap.revealed_prop_ids or ())
    delta_rev_props = [
        pid for pid in (ctx.updated_world_snapshot.revealed_prop_ids or ()) if pid not in prior_rev_props
    ]
    return delta_rev_edges, delta_rev_props, list(ctx.newly_revealed_ids or ())


def _apply_npc_movement_and_copresence_fow(
    ctx: ClerkTurnContext,
    *,
    pov_id: str | None,
    silent_thresh: set[str],
    delta_rev_edges: list[str],
    delta_rev_props: list[str],
    delta_rev_lore: list[str],
    containers_for: Any,
) -> set[str]:
    mv_events = ctx.party_event_delta.movement_events if ctx.party_event_delta is not None else ()
    parties_by_id = {p.id: p for p in (ctx.updated_world_snapshot.parties or ())}
    for p in ctx.completed_turn.world_snapshot.parties or ():
        parties_by_id.setdefault(p.id, p)

    npc_event_locs: dict[str, list[str]] = {}
    for ev in mv_events:
        locs = [loc for loc in (ev.from_location_id, ev.to_location_id) if loc]
        if not locs:
            continue
        if ev.character_id:
            npc_event_locs.setdefault(ev.character_id, []).extend(locs)
        elif ev.party_id and ev.party_id in parties_by_id:
            for mid in parties_by_id[ev.party_id].member_ids:
                if not is_controlled_actor(mid, ctx.persona_character_id, pov_id):
                    npc_event_locs.setdefault(mid, []).extend(locs)

    scene_ids = {c.id for c in ctx.scene_characters}
    remote_ids = {c.id for c in ctx.remote_comms_characters}
    thresh_ids = {tc.id for tc in ctx.threshold_characters if tc.id not in silent_thresh}

    for cid in list(npc_event_locs.keys()):
        if cid not in ctx.updated_states_by_char:
            base = (ctx.completed_turn.character_states or {}).get(cid)
            if base is not None:
                ctx.updated_states_by_char[cid] = base.model_copy(
                    update={"turn_id": ctx.completed_turn.id, **snapshot_preservation_fields(base)}
                )

    for cid, st in list(ctx.updated_states_by_char.items()):
        if cid == pov_id:
            continue
        prev_loc = ctx.prev_states_by_char[cid].current_location_id if cid in ctx.prev_states_by_char else None
        visited = list(dict.fromkeys([
            loc for loc in [
                *([prev_loc] if prev_loc else []),
                *([st.current_location_id] if st.current_location_id else []),
                *(ctx.traversed_location_ids if (cid in scene_ids and st.current_location_id == ctx.new_location_id) else ()),
                *npc_event_locs.get(cid, ()),
            ] if loc
        ]))
        met = [pov_id] if (pov_id and (cid in scene_ids or cid in remote_ids or cid in thresh_ids)) else []
        ctx.updated_states_by_char[cid] = _merge_actor_discovery(
            st,
            visited_locations=visited,
            visited_containers=containers_for(visited),
            revealed_lore=delta_rev_lore if cid in scene_ids else [],
            revealed_edges=delta_rev_edges if cid in scene_ids else [],
            revealed_props=delta_rev_props if cid in scene_ids else [],
            met_characters=met,
        )

    in_transit_post = get_in_transit_character_ids(
        ctx.updated_world_snapshot.parties,
        ctx.updated_states_by_char,
        player_actor_id=pov_id,
        persona_character_id=ctx.persona_character_id,
    )
    by_loc: dict[str, list[str]] = {}
    for cid, st in ctx.updated_states_by_char.items():
        if cid not in in_transit_post and st.current_location_id:
            by_loc.setdefault(st.current_location_id, []).append(cid)
    for loc_cids in by_loc.values():
        if len(loc_cids) < 2:
            continue
        for cid in loc_cids:
            ctx.updated_states_by_char[cid] = _merge_actor_discovery(
                ctx.updated_states_by_char[cid],
                met_characters=[other for other in loc_cids if other != cid],
            )
    return scene_ids


def apply_turn_fog_of_war_updates(ctx: ClerkTurnContext) -> None:
    """Update per-character `discovered_state` on travel, witnessed reveals, encounters, and gossip."""
    world = ctx.world_rec or ctx.world_for_secrets
    locations_by_id = {loc.id: loc for loc in world.locations} if world is not None else {}
    containers_by_id = {c.id: c for c in world.containers} if world is not None else {}

    def _containers_for(loc_ids: list[str]) -> list[str]:
        if not locations_by_id or not containers_by_id:
            return []
        out: list[str] = []
        for lid in loc_ids:
            out.extend(collect_ancestor_container_ids(lid, locations_by_id, containers_by_id))
        return list(dict.fromkeys(out))

    pov_id = resolve_effective_pov_actor_id(ctx)
    if pov_id:
        _ensure_pov_snapshot_in_updated(ctx, pov_id)

    delta_rev_edges, delta_rev_props, delta_rev_lore = _collect_fow_deltas(ctx, world)
    silent_thresh = _silent_threshold_char_ids(ctx.completed_turn, ctx.threshold_characters)
    pov_visited_locs = list(dict.fromkeys([
        loc_id for loc_id in [ctx.active_location.id, ctx.new_location_id, *(ctx.traversed_location_ids or ())] if loc_id
    ]))
    pov_met = [
        c.id for c in [*ctx.scene_characters, *ctx.remote_comms_characters]
        if not is_controlled_actor(c.id, ctx.persona_character_id, pov_id)
    ] + [
        tc.id for tc in ctx.threshold_characters
        if tc.id not in silent_thresh and not is_controlled_actor(tc.id, ctx.persona_character_id, pov_id)
    ]

    if pov_id and pov_id in ctx.updated_states_by_char:
        ctx.updated_states_by_char[pov_id] = _merge_actor_discovery(
            ctx.updated_states_by_char[pov_id],
            visited_locations=pov_visited_locs,
            visited_containers=_containers_for(pov_visited_locs),
            revealed_lore=delta_rev_lore,
            revealed_edges=delta_rev_edges,
            revealed_props=delta_rev_props,
            met_characters=pov_met,
        )

    scene_ids = _apply_npc_movement_and_copresence_fow(
        ctx,
        pov_id=pov_id,
        silent_thresh=silent_thresh,
        delta_rev_edges=delta_rev_edges,
        delta_rev_props=delta_rev_props,
        delta_rev_lore=delta_rev_lore,
        containers_for=_containers_for,
    )
    listener_ids = list(dict.fromkeys([
        *scene_ids, *([pov_id] if pov_id and pov_id in ctx.updated_states_by_char else [])
    ]))
    _propagate_world_discovery_gossip(
        ctx, world=world, listener_ids=listener_ids, locations_by_id=locations_by_id
    )
