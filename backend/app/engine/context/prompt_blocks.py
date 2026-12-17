"""Extracted Zone 2/3/4 and container-chain prompt formatting helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from typing import Any

from app.engine.affective_engine import (
    compute_provisional_cognition_preview,
    describe_edge_stance,
    describe_trust_tier,
    ensure_snapshot_care_state,
)
from app.engine.context.item_directives import format_zone4_inline_item_directives_suffix
from app.engine.mentions import (
    build_full_whisper_roster,
    decompose_user_message,
    filter_user_message_for_character,
)
from app.engine.movement import (
    compute_non_secret_reachable_location_ids,
    get_in_transit_character_ids,
)
from app.engine.spatial_access import format_exit_access_tag, resolve_actor_edge_access
from app.schemas.character import (
    CharacterJoinMetadata,
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    ItemInstance,
    format_item_names,
)
from app.schemas.persona import PersonaItemInstance, PersonaRecord
from app.schemas.spatial_links import MovementLinkOverride
from app.schemas.physical import format_physical_state_prompt_value
from app.schemas.turn import (
    EpisodicChunkRecord,
    NarrativeVoice,
    PreTurnAnalysis,
    RecalledMemoryItem,
    TurnNodeRecord,
)
from app.schemas.world import (
    LocationContainer,
    LocationNode,
    LocationProp,
    NeighborLocationView,
    WorldRecord,
    format_distance_meters,
    format_exit_travel_phrase,
    resolve_revealed_edge_pairs,
)


def build_container_chain(
    location: LocationNode,
    containers: Sequence[LocationContainer],
) -> list[LocationContainer]:
    """Resolve root-to-leaf ancestor chain [OuterRealm (L4), ..., ImmediateParent] for a location."""
    if not location.container_id or not containers:
        return []
    by_id = {c.id: c for c in containers}
    chain_rev: list[LocationContainer] = []
    seen: set[str] = set()
    curr_id: str | None = location.container_id
    while curr_id and curr_id in by_id and curr_id not in seen:
        seen.add(curr_id)
        cont = by_id[curr_id]
        chain_rev.append(cont)
        curr_id = cont.parent_container_id
    chain_rev.reverse()
    return chain_rev


def get_immediate_level1_container(
    location: LocationNode,
    world: WorldRecord | None,
) -> LocationContainer | None:
    """Return the location's immediate parent container iff it is a Level 1 container."""
    if world is None or not location.container_id:
        return None
    for cont in world.containers:
        if cont.id == location.container_id:
            return cont if cont.depth == 1 else None
    return None


def _truncate_cue_text(text: str, limit: int = 200) -> str:
    """Clamp narrative threshold cues strictly within the 200-char prompt budget."""
    clean = " ".join(text.split()).strip()
    if len(clean) <= limit:
        return clean
    clipped = clean[: max(1, limit - 1)].rsplit(" ", 1)[0].rstrip(" ,;:")
    if len(clipped) < max(1, limit // 2):
        clipped = clean[: max(1, limit - 1)].rstrip()
    return f"{clipped}…"


def compute_lca_transition_cue(
    origin_location: LocationNode | None,
    target_location: LocationNode,
    containers: Sequence[LocationContainer],
) -> str:
    """Compute Zone 4 threshold cue via Lowest Common Ancestor with Entry Precedence & Turn 0/1 suppression."""
    if origin_location is None or origin_location.id == target_location.id:
        return ""

    origin_chain = build_container_chain(origin_location, containers)
    target_chain = build_container_chain(target_location, containers)

    lca_len = 0
    while (
        lca_len < len(origin_chain)
        and lca_len < len(target_chain)
        and origin_chain[lca_len].id == target_chain[lca_len].id
    ):
        lca_len += 1

    departed = origin_chain[lca_len:]
    entered = target_chain[lca_len:]

    if entered:
        leaf = entered[-1]
        summary_note = f" — {leaf.description}" if leaf.description else ""
        if len(entered) == 1:
            raw = f"You cross into {leaf.name}{summary_note}"
        else:
            path_str = " > ".join(c.name for c in entered)
            raw = f"You enter {path_str}{summary_note}"
        return f"\n  <narrative_entry_cue>{_truncate_cue_text(raw, 200)}</narrative_entry_cue>"

    if departed:
        names = ", ".join(c.name for c in reversed(departed))
        raw = f"You step out of {names} into {target_location.name}."
        return f"\n  <narrative_exit_cue>{_truncate_cue_text(raw, 200)}</narrative_exit_cue>"

    return ""


def resolve_non_secret_reachable_ids(
    world: WorldRecord,
    *,
    revealed_edge_ids: Sequence[str] | set[str],
    visited_location_ids: Sequence[str] | set[str],
    active_location_id: str,
) -> set[str]:
    """Compute reachable non-secret location IDs from a world's starting location."""
    rev_ids = set(revealed_edge_ids or ())
    rev_pairs = resolve_revealed_edge_pairs(world.edges, rev_ids)
    start_loc_id = next(
        (loc.id for loc in world.locations if loc.is_starting_location),
        world.locations[0].id if world.locations else active_location_id,
    )
    return compute_non_secret_reachable_location_ids(
        world.locations,
        world.edges,
        start_location_id=start_loc_id,
        revealed_edge_ids=rev_ids,
        revealed_edge_pairs=rev_pairs,
        visited_location_ids=visited_location_ids or (),
        current_location_id=active_location_id,
    )


def score_compacted_chunk_turn(
    t: TurnNodeRecord,
    *,
    vis_user: str,
    entity_phrases: Sequence[str],
    token_weights: Mapping[str, float],
) -> float:
    """Score a single compacted turn against active query tokens and entity phrases."""
    combined_txt = f"{vis_user} {t.raw_prose}".lower()
    t_score = 0.0
    for ent in entity_phrases:
        if ent and ent in combined_txt:
            t_score += 2.0
    for tok, w in token_weights.items():
        if tok in combined_txt:
            t_score += w
    return t_score


def select_best_chunk_turn_match(
    *,
    chunk: EpisodicChunkRecord,
    branch_turns: Sequence[TurnNodeRecord],
    active_wm_ids: set[str],
    is_narrator: bool,
    target_character_id: str | None,
    join_meta: CharacterJoinMetadata | None,
    visible_user_fn: Any,
    entity_phrases: Sequence[str],
    token_weights: Mapping[str, float],
    did_witness_fn: Any,
) -> TurnNodeRecord | None:
    """Return the highest-scoring compacted chunk turn visible to `target_character_id`."""
    chunk_turns = [
        t
        for t in branch_turns
        if chunk.start_turn_depth <= t.depth_index <= chunk.end_turn_depth
        and t.id not in active_wm_ids
        and (
            is_narrator
            or target_character_id is None
            or did_witness_fn(t, target_character_id, join_meta)
        )
    ]
    if not chunk_turns:
        return None
    scored_turns: list[tuple[float, TurnNodeRecord]] = []
    for t in chunk_turns:
        t_score = score_compacted_chunk_turn(
            t,
            vis_user=visible_user_fn(t),
            entity_phrases=entity_phrases,
            token_weights=token_weights,
        )
        if t_score > 0.0:
            scored_turns.append((t_score, t))
    if not scored_turns:
        return None
    scored_turns.sort(key=lambda pair: (pair[0], pair[1].depth_index), reverse=True)
    return scored_turns[0][1]


def _is_physically_present_fallback(turn: TurnNodeRecord, character_id: str) -> bool:
    if turn.actor_id == character_id or (turn.pov_actor_id and turn.pov_actor_id == character_id):
        return True
    in_transit_ids = get_in_transit_character_ids(
        turn.world_snapshot.parties,
        turn.character_states,
    )
    if character_id in in_transit_ids:
        return False
    if turn.character_states and character_id in turn.character_states:
        return (
            turn.character_states[character_id].current_location_id
            == turn.world_snapshot.active_location_id
        )
    if turn.character_state is not None and turn.character_state.character_id == character_id:
        return turn.character_state.current_location_id == turn.world_snapshot.active_location_id
    return False


def _turn_had_physical_cast_presence(turn: TurnNodeRecord, was_present_fn: Any) -> bool:
    if turn.actor_id not in ("__solo__", "__narrator__", "__arrival__", "__fast_travel__"):
        return True
    state_ids = list((turn.character_states or {}).keys())
    if not state_ids and turn.character_state is not None and turn.character_state.character_id:
        state_ids = [turn.character_state.character_id]
    return any(
        cid not in ("__solo__", "__narrator__", "__arrival__", "__fast_travel__") and was_present_fn(turn, cid)
        for cid in state_ids
    )


def format_turn_exchange_for_character(
    turn: TurnNodeRecord,
    *,
    target_character_id: str | None,
    whisper_roster: Sequence[CharacterRecord],
    character_name_map: Mapping[str, str] | None = None,
    was_present_fn: Any = None,
) -> tuple[str, str, str, bool]:
    """Return `(visible_user_msg, assistant_prose, speaker_label, is_remote_mixed)` safely scoped."""
    name_lookup = dict(character_name_map or {})
    name_lookup["__narrator__"] = "Narrator"
    name_lookup["__solo__"] = "Narrator"
    for pc in whisper_roster:
        name_lookup.setdefault(pc.id, pc.name)
    speaker_label = name_lookup.get(turn.actor_id, turn.actor_id)
    pres_fn = was_present_fn or _is_physically_present_fallback
    remote_ids = getattr(turn.pre_turn, "remote_comms_character_ids", None) or ()
    remote_id_set = set(remote_ids) or None

    if target_character_id is None or pres_fn(turn, target_character_id):
        vis_u = (
            turn.user_message
            if target_character_id is None
            else filter_user_message_for_character(
                turn.user_message,
                target_character_id=target_character_id,
                campaign_characters=list(whisper_roster),
                remote_character_ids=remote_id_set,
            )
        )
        return vis_u, (turn.raw_prose or ""), speaker_label, False

    if target_character_id not in remote_ids:
        vis_u = filter_user_message_for_character(
            turn.user_message,
            target_character_id=target_character_id,
            campaign_characters=list(whisper_roster),
            remote_character_ids=remote_id_set,
        )
        return vis_u, (turn.raw_prose or ""), speaker_label, False

    decomp = decompose_user_message(
        turn.user_message,
        list(whisper_roster),
        present_character_ids=set(),
        allow_remote_mentions=True,
    )
    rw = decomp.whispers_by_character_id.get(target_character_id)
    remote_user = "\n".join(rw.raw_lines).strip() if rw is not None and rw.raw_lines else ""
    post_turn = getattr(turn, "post_turn", None)
    explicit_recap = (
        (getattr(post_turn, "remote_comms_recaps", None) or {}).get(target_character_id)
        if post_turn is not None
        else None
    )
    # Mixed = a physical cast shared the room OR other remote targets were on the same turn
    # (raw_prose then narrates exchanges this target never heard; FR-3).
    is_mixed_room = _turn_had_physical_cast_presence(turn, pres_fn) or any(
        rid != target_character_id for rid in remote_ids
    )
    if not is_mixed_room:
        return remote_user, (turn.raw_prose or ""), speaker_label, False

    recap = (explicit_recap or "").strip()
    if not recap:
        cog = (turn.cognitions or {}).get(target_character_id)
        if cog is not None and not cog.skipped and cog.plan:
            recap = cog.plan.splitlines()[0].lstrip("-*• ").strip()
    if not recap:
        recap = "Exchanged brief remote comms with the player."
    remote_label = name_lookup.get(target_character_id, target_character_id)
    return remote_user, f"[Remote Comms Recap] {recap}", remote_label, True


def format_zone3_working_window_entries(
    *,
    working_window: Sequence[TurnNodeRecord],
    present_characters: Sequence[CharacterRecord] | None,
    zone_pov_char: CharacterRecord | None,
    character: CharacterRecord | None,
    character_name_map: Mapping[str, str] | None,
    narrative_voice: NarrativeVoice | None,
    is_narrator: bool,
    eff_is_solo: bool,
    was_present_fn,
) -> list[list[dict[str, str]]]:
    """Format Zone 3 working-window turns with speaker labels, whisper filtering, and remote anti-leak."""
    name_lookup = dict(character_name_map or {})
    name_lookup["__narrator__"] = "Narrator"
    name_lookup["__solo__"] = "Narrator"
    for c in present_characters or []:
        name_lookup[c.id] = c.name
    if character is not None:
        name_lookup[character.id] = character.name
    if zone_pov_char is not None:
        name_lookup[zone_pov_char.id] = zone_pov_char.name

    active_actor_id = (
        "__narrator__"
        if is_narrator
        else ("__solo__" if (eff_is_solo or zone_pov_char is None) else zone_pov_char.id)
    )
    roster_candidates = list(
        present_characters or ([zone_pov_char] if zone_pov_char is not None else [])
    )
    seen_ids = {c.id for c in roster_candidates}
    template_char = roster_candidates[0] if roster_candidates else None
    for cid, cname in name_lookup.items():
        if (
            template_char is not None
            and cid not in seen_ids
            and not cid.startswith("__")
            and cname.strip()
        ):
            roster_candidates.append(template_char.model_copy(update={"id": cid, "name": cname}))
            seen_ids.add(cid)
    full_whisper_roster = build_full_whisper_roster(roster_candidates, name_lookup)

    zone3_turn_entries: list[list[dict[str, str]]] = []
    for turn in working_window:
        prose_text = turn.raw_prose
        remote_ids = getattr(turn.pre_turn, "remote_comms_character_ids", None) or ()
        present_cast = list(
            present_characters or ([zone_pov_char] if zone_pov_char is not None else [])
        )
        any_cast_physical = (
            any(was_present_fn(turn, c.id) for c in present_cast)
            if narrative_voice == "storyteller"
            else (was_present_fn(turn, zone_pov_char.id) if zone_pov_char is not None else True)
        )
        remote_pov_id: str | None = None
        if not (is_narrator or eff_is_solo) and not any_cast_physical and remote_ids:
            if zone_pov_char is not None and zone_pov_char.id in remote_ids:
                remote_pov_id = zone_pov_char.id
            elif narrative_voice == "storyteller":
                remote_pov_id = next((c.id for c in present_cast if c.id in remote_ids), None)

        if remote_pov_id is not None:
            filtered_user_msg, scoped_prose, speaker_lbl, is_mixed = format_turn_exchange_for_character(
                turn,
                target_character_id=remote_pov_id,
                whisper_roster=full_whisper_roster,
                character_name_map=name_lookup,
                was_present_fn=was_present_fn,
            )
            if is_mixed:
                prose_text = f"[{speaker_lbl}]: {scoped_prose}"
            elif (
                turn.actor_id in ("__narrator__", "__solo__")
                and active_actor_id not in ("__narrator__", "__solo__")
            ):
                prose_text = f"[Narrator]: {scoped_prose}"
            else:
                prose_text = scoped_prose
        else:
            is_pov_anchored_turn = (
                narrative_voice == "first_person"
                and turn.actor_id not in ("__narrator__", "__solo__", "__arrival__", "__fast_travel__")
                and zone_pov_char is not None
                and was_present_fn(turn, zone_pov_char.id)
            )
            if (
                turn.actor_id != active_actor_id
                and turn.actor_id in name_lookup
                and not is_pov_anchored_turn
            ):
                prose_text = f"[{name_lookup[turn.actor_id]}]: {turn.raw_prose}"
            elif (
                turn.actor_id in ("__narrator__", "__solo__")
                and active_actor_id not in ("__narrator__", "__solo__")
            ):
                prose_text = f"[Narrator]: {turn.raw_prose}"

            filtered_user_msg = (
                turn.user_message
                if (is_narrator or eff_is_solo)
                else filter_user_message_for_character(
                    turn.user_message,
                    target_character_id=zone_pov_char.id,
                    campaign_characters=full_whisper_roster,
                    remote_character_ids=set(remote_ids) or None,
                )
            )

        if turn.depth_index == 0 and turn.user_message == "[Scene Start]":
            zone3_turn_entries.append([{"role": "assistant", "content": prose_text}])
        else:
            zone3_turn_entries.append(
                [
                    {"role": "user", "content": filtered_user_msg},
                    {"role": "assistant", "content": prose_text},
                ]
            )
    return zone3_turn_entries


def format_zone4_exits_and_rng(
    *,
    neighbors: Sequence[NeighborLocationView],
    newly_discovered_edge_ids: set[str] | None,
    recalled_items: Sequence[RecalledMemoryItem],
    pre_turn: PreTurnAnalysis,
    name_lookup_local: Mapping[str, str],
    active_location_id: str | None = None,
    edge_block_overrides: Mapping[str, bool] | None = None,
    player_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    player_bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    escort_items: Sequence[ItemInstance | PersonaItemInstance] = (),
    escort_bypass_links: Sequence[MovementLinkOverride] = (),
) -> tuple[str, str, str]:
    """Render Zone 4 exits text, recalled memories text, and mechanics outcome block."""
    discovered_set = newly_discovered_edge_ids or set()
    has_newly_discovered = False
    has_blocked_exit = False
    exit_lines: list[str] = []
    for n in neighbors:
        is_new_secret = n.edge_id in discovered_set
        if is_new_secret:
            has_newly_discovered = True
        meta_parts = [
            format_distance_meters(n.distance_meters),
            format_exit_travel_phrase(n.distance_meters, n.speed_modifier, n.travel_mode),
        ]
        if n.obstacles:
            meta_parts.append(f"obstacles: {', '.join(n.obstacles)}")
        if active_location_id:
            resolution = resolve_actor_edge_access(
                active_location_id,
                n.destination.id,
                base_is_blocked=n.is_blocked,
                edge_block_overrides=edge_block_overrides,
                actor_items=player_items,
                actor_bypass_links=player_bypass_blocked_links,
                escort_items=escort_items,
                escort_bypass_links=escort_bypass_links,
            )
            tag = format_exit_access_tag(resolution)
            if tag:
                meta_parts.append(tag)
            if resolution.status == "blocked":
                has_blocked_exit = True
        elif n.is_blocked:
            meta_parts.append("BLOCKED")
            has_blocked_exit = True
        if is_new_secret:
            meta_parts.append("NEWLY DISCOVERED SECRET PASSAGE")
        exit_lines.append(
            f"  - [{n.compass_direction or 'N'}] {n.direction_label} -> {n.destination.name} "
            f"({n.destination.summary}) [{'; '.join(meta_parts)}]"
        )
    if has_blocked_exit:
        exit_lines.append(
            "  *(Note: Any exit tagged BLOCKED is physically obstructed or locked; do not walk casually through it without an explicit unlock, key, escort, or successful bypass.)*"
        )
    if has_newly_discovered:
        exit_lines.append(
            "  *(Note: Any exit tagged NEWLY DISCOVERED SECRET PASSAGE was just uncovered this turn — narrate finding it naturally.)*"
        )
    exits_text = "\n".join(exit_lines) or "  - None visible"

    memories_text = "\n".join(
        f"  - [{m.source_type.upper()}] {m.title}: {m.short_content if (m.render_form == 'short' and m.short_content) else m.content}"
        for m in recalled_items
    ) or "  - No specific background lore triggered this turn."

    rng_section = ""
    if pre_turn.character_rolls:
        roll_items = list(pre_turn.character_rolls.items())
        solo_rr = pre_turn.resolved_roll
        if (
            pre_turn.remote_comms_character_ids
            and solo_rr is not None
            and (solo_rr.character_id or "") not in pre_turn.character_rolls
        ):
            # Solo room + remote comms: keep the player's own roll alongside remote social rolls.
            roll_items.append((solo_rr.character_id or "__solo__", solo_rr))
        roll_lines = []
        for cid, r in roll_items:
            name_label = r.character_name or name_lookup_local.get(cid, cid)
            roll_lines.append(
                f"    <character_roll character=\"{name_label}\" character_id=\"{cid}\">\n"
                f"      Action: {r.action_description} ({r.skill_or_approach}, role: {r.check_role})\n"
                f"      Roll: d20({r.d20_raw}) + {r.modifier} = {r.total} vs DC {r.difficulty_class} -> [{r.outcome_tier}]\n"
                f"      Directive: {r.narrative_directive}\n"
                f"    </character_roll>"
            )
        rng_section = (
            "\n  <mechanics_outcome>\n"
            + "\n".join(roll_lines)
            + "\n    <mechanics_guidance>\n"
            "      Enforce each character's outcome tier strictly in dialogue and action. If co-present characters rolled opposing outcomes, higher tiers take precedence over contested objectives (Critical Success > Clean Success > Simple Failure > Failure with Consequences > Critical Failure).\n"
            "    </mechanics_guidance>\n"
            "  </mechanics_outcome>"
        )
    elif pre_turn.resolved_roll is not None:
        r = pre_turn.resolved_roll
        rng_section = (
            f"\n  <mechanics_outcome>\n"
            f"    Action: {r.action_description} ({r.skill_or_approach})\n"
            f"    Roll: d20({r.d20_raw}) + {r.modifier} = {r.total} vs DC {r.difficulty_class} -> [{r.outcome_tier}]\n"
            f"    Directive: {r.narrative_directive}\n"
            f"  </mechanics_outcome>"
        )
    return exits_text, memories_text, rng_section


def format_zone4_co_present_section(
    *,
    is_solo: bool,
    character: CharacterRecord,
    present_characters: Sequence[CharacterRecord] | None,
    all_character_states: Mapping[str, CharacterStateSnapshot] | None,
    established_cognitions: Mapping[str, CognitionBlock] | None,
    pre_turn: PreTurnAnalysis,
    persona_snapshot: PersonaRecord | None,
    campaign_elapsed_minutes: int,
    narrative_voice: str | None,
    primary_target_id: str | None = None,
    player_label: str | None = None, include_item_directives: bool = True,
) -> str:
    """Format the Zone 4 <other_characters_in_room> section."""
    eff_primary = (primary_target_id or "").strip() or "user"
    if is_solo:
        return (
            "\n  <other_characters_in_room>\n"
            "    - None (you are alone in this location)\n"
            "  </other_characters_in_room>"
        )
    if not present_characters:
        return ""
    others = [c for c in present_characters if c.id != character.id]
    if not others:
        return ""
    other_lines: list[str] = []
    for oc in others:
        oc_state = (all_character_states or {}).get(oc.id)
        demeanor_info = ""
        player_stance = ""
        speaker_stance = ""
        if oc_state is not None:
            oc_care = ensure_snapshot_care_state(
                oc_state, oc.baseline_psyche, elapsed_minutes=campaign_elapsed_minutes, primary_target_id=eff_primary,
            )
            oc_cog = (established_cognitions or {}).get(oc.id)
            if oc_cog is not None and not oc_cog.skipped:
                oc_roll = pre_turn.character_rolls.get(oc.id)
                oc_care = compute_provisional_cognition_preview(
                    oc_care, oc_cog.to_feeling_impulse(),
                    roll_outcome=oc_roll.outcome_tier if oc_roll else None,
                    composure_resilience=oc.baseline_psyche.temperament.composure_resilience,
                )
            demeanor_info = f" [Demeanor: {oc_care.outward_demeanor}]"
            player_edge = oc_care.relations.get(eff_primary) or oc_care.relations.get("user")
            if player_edge:
                p_name = (
                    player_label.strip()
                    if player_label and player_label.strip()
                    else (
                        persona_snapshot.name.strip()
                        if persona_snapshot and persona_snapshot.name.strip()
                        else "Player"
                    )
                )
                player_stance = f" [Stance toward {p_name}: {describe_edge_stance(player_edge)} (Trust: {describe_trust_tier(player_edge.trust)})]"
            if character.id != eff_primary and character.id != "user":
                speaker_edge = oc_care.relations.get(character.id)
                if speaker_edge:
                    speaker_desc = describe_edge_stance(speaker_edge)
                    if speaker_desc != "Measured & Neutral":
                        speaker_stance = f" [Stance toward {character.name}: {speaker_desc}]"
        app_info = (
            f" | Appearance: {oc.physical_appearance}"
            if oc.physical_appearance.strip()
            else ""
        )
        oc_eq_names = format_item_names(
            oc_state.equipped if oc_state is not None else oc.equipped
        )
        oc_inv_names = format_item_names(
            oc_state.inventory if oc_state is not None else oc.inventory
        )
        oc_phys = (
            format_physical_state_prompt_value(
                oc_state.physical_stance, oc_state.physical_context
            )
            if oc_state is not None
            else ""
        )
        phys_info = f" | Starting Physical State: {oc_phys}" if oc_phys else ""
        eq_info = f" | Equipped: {', '.join(oc_eq_names)}" if oc_eq_names else ""
        inv_info = f" | Carried: {', '.join(oc_inv_names)}" if oc_inv_names else ""
        dir_info = format_zone4_inline_item_directives_suffix(oc_state.equipped if oc_state is not None else oc.equipped, oc_state.inventory if oc_state is not None else oc.inventory, character_id=oc.id, primary_target_id=eff_primary) if include_item_directives else ""
        obj_info = (
            f" | Arc Objective: {oc_state.arc_objective.format_prompt_text()}"
            if (narrative_voice == "storyteller" and oc_state is not None and oc_state.arc_objective is not None)
            else ""
        )
        other_lines.append(
            f"    - {oc.name} ({oc.tagline}){demeanor_info}{player_stance}{speaker_stance}{app_info}{phys_info}{eq_info}{inv_info}{dir_info}{obj_info}"
        )
    return (
        "\n  <other_characters_in_room>\n"
        + "\n".join(other_lines)
        + "\n  </other_characters_in_room>"
    )


def format_zone4_narrator_directive_block(
    *,
    narrative_mode: str | None,
    narrator_directive: str | None,
) -> str:
    """Format the Zone 4 <narrator_directive> block."""
    if narrative_mode == "describe":
        default_dir = (
            "Describe the immediate environment, lighting, acoustics, smells, visible points of interest, "
            "and subtle observable details or lore markers with objective neutrality. "
            "If any visible <location_props> are present, weave them naturally into the scene as subtle observable hints. "
            "Do not speak or decide for the user's character."
        )
    elif narrative_mode == "advance":
        default_dir = (
            "Advance the story and depict the passage of time without player character actions. "
            "Detail environmental shifts, ambient sounds, lighting cycles, weather, or machine cycles."
        )
    elif narrative_mode == "complication":
        default_dir = (
            "Introduce an unexpected external complication or inciting incident (e.g. a sudden power surge, "
            "an unannounced arrival, mechanical failure, alarm, or environmental hazard). "
            "Do NOT force the protagonist's emotional or physical reaction; present the event as external fact."
        )
    else:
        default_dir = (
            "Follow the director guidance with strict objective detachment: "
            f"{narrator_directive or 'Depict the scene objectively.'}"
        )
    directive_text = (
        narrator_directive
        if narrator_directive and narrative_mode not in ("describe", "complication")
        else default_dir
    )
    if narrator_directive and narrative_mode == "complication":
        directive_text += f" (Focus hint: {narrator_directive})"
    return (
        f'  <narrator_directive mode="{narrative_mode or "custom"}">\n'
        f"    Directive: {directive_text}\n"
        f"    STRICT NEUTRALITY CONSTRAINTS:\n"
        f"    - Zero emotional puppeteering (do not write 'you feel', 'relief', 'panic', 'dread').\n"
        f"    - Zero helpful hints or editorial guidance (do not suggest what to do).\n"
        f"    - Zero heroic sycophancy (no 'luckily', 'bravely', 'against all odds').\n"
        f"    - The world is completely indifferent to the characters.\n"
        f"  </narrator_directive>"
    )


def format_zone4_location_props_block(
    *,
    visible_location_props: Sequence[LocationProp] | None,
    newly_revealed_prop_ids: set[str] | None,
    newly_spawned_prop_ids: set[str] | None,
    is_narrator: bool,
    narrative_mode: str | None,
) -> str:
    """Format the Zone 4 <location_props> block for active location props."""
    props_for_prompt = list(visible_location_props or [])
    if not props_for_prompt:
        return ""
    rev_prop_ids = newly_revealed_prop_ids or set()
    spawn_prop_ids = newly_spawned_prop_ids or set()
    prop_lines: list[str] = []
    for prop in props_for_prompt:
        tags: list[str] = []
        if prop.id in rev_prop_ids:
            tags.append("NEWLY DISCOVERED")
        if prop.id in spawn_prop_ids:
            tags.append("NEWLY FOUND")
        tag_prefix = f"[{' / '.join(tags)}] " if tags else ""
        note_suffix = f": {prop.note}" if prop.note else ""
        prop_lines.append(f"      - {tag_prefix}{prop.name}{note_suffix}")
    prop_hint = (
        "      *(Highlight these visible props naturally as observable environmental hints.)*\n"
        if (is_narrator and narrative_mode == "describe")
        else "      *(Portable items currently in this room; narrate discovery of NEWLY DISCOVERED/FOUND items without forcing pickup unless explicitly taken.)*\n"
    )
    return f"\n    <location_props>\n{prop_hint}" + "\n".join(prop_lines) + "\n    </location_props>"


def format_zone4_epistemic_boundaries_block(
    *,
    is_narrator: bool,
    is_solo: bool,
    present_characters: Sequence[CharacterRecord] | None,
    states_map: Mapping[str, CharacterStateSnapshot],
    active_location_name: str,
    recalled_items: Sequence[RecalledMemoryItem],
) -> str:
    """Format the Zone 4 <epistemic_boundaries> block when co-present characters have mixed entry depths."""
    if is_narrator or is_solo or not present_characters:
        return ""
    floors: dict[str, int] = {}
    cutoff_lines: list[str] = []
    for pc in present_characters:
        pc_st = states_map.get(pc.id)
        jm = pc_st.join_meta if pc_st is not None else None
        if jm is None:
            floors[pc.id] = 0
            continue
        if jm.entry_mode == "arrived":
            floor = jm.joined_at_depth + 1
            floors[pc.id] = floor
            cutoff_lines.append(
                f"    - {pc.name}: Newly entered on Turn {jm.joined_at_depth}; has ZERO knowledge of campaign events, dialogue, or <recalled_memories_and_lore> at or before Turn {jm.joined_at_depth}."
            )
        else:
            floor = (
                jm.witness_from_depth
                if jm.witness_from_depth is not None
                else jm.joined_at_depth
            )
            floors[pc.id] = floor
            if floor > 0:
                cutoff_lines.append(
                    f"    - {pc.name}: Only witnessed events in {active_location_name} from Turn {floor} onward; has ZERO knowledge of earlier campaign events, prior rooms, or <recalled_memories_and_lore> before Turn {floor}."
                )
    has_mixed_floors = len(set(floors.values())) > 1
    has_recall_history = any(
        m.source_type in ("episodic_chunk", "turn_verbatim")
        for m in recalled_items
    )
    if cutoff_lines and (has_mixed_floors or has_recall_history):
        return (
            "\n  <epistemic_boundaries>\n"
            + "\n".join(cutoff_lines)
            + "\n    CRITICAL: Never allow characters listed above to reference, react to, or imply knowledge of events prior to their entry cutoff unless explicitly spoken aloud this turn.\n"
            "  </epistemic_boundaries>"
        )
    return ""
