"""Zone 4 prose-stage party, schedule-pressure, excused-departure, and movement-resolution rendering."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import html

from app.engine.movement import RoutineCueState
from app.engine.parties.appointment_cues import (
    _format_player_party_appointment_reminder,
    _format_routine_schedule_cue_line,
    format_active_appointment_cue_line,
)
from app.engine.parties.lifecycle import (
    _is_character_excuse_suppressed_by_turn,
    find_member_party,
    is_unit_eligible_for_excused_departure,
)
from app.engine.parties.route_departure import (
    format_route_departure_destination,
    is_route_departure_suppressed,
    is_unit_eligible_for_armed_route_departure,
)
from app.engine.parties.schedule_insight import render_zone4_schedule_context_block
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, CognitionBlock
from app.schemas.party import PartyActionSpec, PartyRecord
from app.schemas.turn import PreTurnAnalysis
from app.schemas.world import LocationEdge


def _format_excused_destination(
    cue: RoutineCueState | None,
    loc_names: Mapping[str, str],
) -> str:
    if cue is None or cue.is_secret_target or not cue.target_location_id:
        return "an urgent engagement"
    loc_str = html.escape(loc_names.get(cue.target_location_id, cue.target_location_id), quote=False)
    safe_lbl = html.escape(cue.label, quote=False) if cue.label else None
    return f"{safe_lbl} at {loc_str}" if safe_lbl else loc_str


def _render_zone4_active_parties_block(
    co_located_parties: Sequence[PartyRecord],
    names: Mapping[str, str],
    player_label: str,
    *,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> str | None:
    if not co_located_parties:
        return None
    p_lines: list[str] = []
    for p in co_located_parties:
        has_ctrl = party_contains_controlled_actor(
            p.member_ids,
            active_pov_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        )
        kind_tag = "player_party" if has_ctrl else "npc_party"
        members_str = html.escape(
            ", ".join(
                player_label
                if is_controlled_actor(
                    m,
                    active_pov_actor_id=player_actor_id,
                    persona_character_id=persona_character_id,
                )
                else names.get(m, m)
                for m in p.member_ids
            ),
            quote=False,
        )
        leader_raw = (
            player_label
            if is_controlled_actor(
                p.leader_id,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            else names.get(p.leader_id, p.leader_id)
        )
        leader_attr = html.escape(" ".join(str(leader_raw).split()), quote=True)
        name_attr = html.escape(" ".join(str(p.name or kind_tag).split()), quote=True)
        goal_clean = " ".join(str(p.shared_goal).split()) if p.shared_goal else ""
        goal_str = f' goal="{html.escape(goal_clean, quote=True)}"' if goal_clean else ""
        p_lines.append(
            f'    <party name="{name_attr}" type="{kind_tag}" leader="{leader_attr}"{goal_str}>'
            f"{members_str}</party>"
        )
    return "  <active_parties>\n" + "\n".join(p_lines) + "\n  </active_parties>"


def _collect_zone4_excused_departures(
    *,
    active_parties: Sequence[PartyRecord],
    co_located_parties: Sequence[PartyRecord],
    active_location_id: str,
    active_location_name: str,
    present_characters: Sequence[CharacterRecord],
    pre_turn: PreTurnAnalysis,
    cogs: Mapping[str, CognitionBlock],
    names: Mapping[str, str],
    character_states: Mapping[str, CharacterStateSnapshot] | None,
    world_timestamp: str | None,
    world_edges: Sequence[LocationEdge],
    loc_names: Mapping[str, str],
    non_secret_reachable_location_ids: set[str] | None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[list[str], set[str], set[str]]:
    excused_lines: list[str] = []
    departing_party_ids: set[str] = set()
    departing_solo_ids: set[str] = set()
    if pre_turn.spatial_intent != "stay":
        return excused_lines, departing_party_ids, departing_solo_ids

    safe_room = html.escape(active_location_name, quote=False)
    valid_ids = set(loc_names.keys()) if loc_names else None

    for p in co_located_parties:
        if party_contains_controlled_actor(
            p.member_ids,
            active_pov_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        ):
            continue
        lcog = cogs.get(p.leader_id)
        lst = character_states.get(p.leader_id) if character_states else None
        if (
            lcog is None
            or lcog.skipped
            or getattr(lcog, "travel_intent", "default") != "excuse_self"
            or _is_character_excuse_suppressed_by_turn(
                p.leader_id,
                pre_turn=pre_turn,
                choice_resolution=pre_turn.choice_resolutions.get(p.leader_id),
                physical_stance=lst.physical_stance if lst is not None else None,
            )
        ):
            continue
        eligible, cue = is_unit_eligible_for_excused_departure(
            p.movement_plan,
            current_location_id=p.location_id,
            world_timestamp=world_timestamp,
            world_edges=world_edges,
            valid_location_ids=valid_ids,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        )
        if not eligible:
            continue
        departing_party_ids.add(p.id)
        dep_names: list[str] = [names.get(p.leader_id, p.leader_id)]
        stay_names: list[str] = []
        for mid in p.member_ids:
            if mid == p.leader_id:
                continue
            mcog = cogs.get(mid)
            mst = character_states.get(mid) if character_states else None
            m_int = getattr(mcog, "travel_intent", "default") if (mcog and not mcog.skipped) else "default"
            if m_int == "stay_behind" or _is_character_excuse_suppressed_by_turn(
                mid,
                pre_turn=pre_turn,
                choice_resolution=pre_turn.choice_resolutions.get(mid),
                physical_stance=mst.physical_stance if mst is not None else None,
            ):
                stay_names.append(names.get(mid, mid))
            else:
                dep_names.append(names.get(mid, mid))
        dest_str = _format_excused_destination(cue, loc_names)
        stay_note = f" Remaining behind in {safe_room}: {', '.join(stay_names)}." if stay_names else ""
        excused_lines.append(
            f"    - {', '.join(dep_names)} MUST excuse themselves and physically exit {safe_room} toward {dest_str}.{stay_note}"
        )

    if character_states:
        party_member_ids_pre = {m for p in active_parties for m in p.member_ids}
        for ch in present_characters:
            if ch.id in party_member_ids_pre:
                continue
            cog = cogs.get(ch.id)
            st = character_states.get(ch.id)
            if (
                cog is None
                or cog.skipped
                or getattr(cog, "travel_intent", "default") != "excuse_self"
                or st is None
                or st.current_location_id != active_location_id
                or _is_character_excuse_suppressed_by_turn(
                    ch.id,
                    pre_turn=pre_turn,
                    choice_resolution=pre_turn.choice_resolutions.get(ch.id),
                    physical_stance=st.physical_stance,
                )
            ):
                continue
            eligible, cue = is_unit_eligible_for_excused_departure(
                st.movement_plan,
                current_location_id=st.current_location_id,
                world_timestamp=world_timestamp,
                world_edges=world_edges,
                valid_location_ids=valid_ids,
                non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            )
            if not eligible:
                continue
            departing_solo_ids.add(ch.id)
            dest_str = _format_excused_destination(cue, loc_names)
            excused_lines.append(
                f"    - {html.escape(ch.name, quote=False)} MUST excuse themselves and physically exit {safe_room} toward {dest_str}."
            )

    return excused_lines, departing_party_ids, departing_solo_ids


def _collect_zone4_route_departures(
    *,
    active_parties: Sequence[PartyRecord],
    co_located_parties: Sequence[PartyRecord],
    active_location_id: str,
    active_location_name: str,
    present_characters: Sequence[CharacterRecord],
    pre_turn: PreTurnAnalysis,
    names: Mapping[str, str],
    character_states: Mapping[str, CharacterStateSnapshot] | None,
    world_edges: Sequence[LocationEdge],
    loc_names: Mapping[str, str],
    non_secret_reachable_location_ids: set[str] | None,
    is_narrator: bool,
    already_departing_party_ids: set[str],
    already_departing_solo_ids: set[str],
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[list[str], set[str], set[str]]:
    route_lines: list[str] = []
    departing_party_ids: set[str] = set()
    departing_solo_ids: set[str] = set()
    if pre_turn.spatial_intent != "stay":
        return route_lines, departing_party_ids, departing_solo_ids

    safe_room = html.escape(active_location_name, quote=False)
    valid_ids = set(loc_names.keys()) if loc_names else None

    for p in co_located_parties:
        if (
            party_contains_controlled_actor(
                p.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            or p.id in already_departing_party_ids
        ):
            continue
        lst = character_states.get(p.leader_id) if character_states else None
        l_stance = lst.physical_stance if lst is not None else "unspecified"
        if is_route_departure_suppressed(
            p.leader_id,
            physical_stance=l_stance,
            pre_turn=pre_turn,
            choice_resolution=pre_turn.choice_resolutions.get(p.leader_id),
            is_narrator=is_narrator,
            autonomy_stance=getattr(lst, "autonomy_stance", "autonomous"),
        ):
            continue
        eligible, target_loc, stop_lbl, is_secret = is_unit_eligible_for_armed_route_departure(
            p.movement_plan,
            current_location_id=p.location_id,
            world_edges=world_edges,
            valid_location_ids=valid_ids,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        )
        if not eligible:
            continue
        departing_party_ids.add(p.id)
        dep_names: list[str] = [html.escape(names.get(p.leader_id, p.leader_id), quote=False)]
        stay_names: list[str] = []
        for mid in p.member_ids:
            if mid == p.leader_id:
                continue
            mst = character_states.get(mid) if character_states else None
            m_stance = mst.physical_stance if mst is not None else "unspecified"
            safe_m_name = html.escape(names.get(mid, mid), quote=False)
            if is_route_departure_suppressed(
                mid,
                physical_stance=m_stance,
                pre_turn=pre_turn,
                choice_resolution=pre_turn.choice_resolutions.get(mid),
                is_narrator=is_narrator,
                autonomy_stance=getattr(mst, "autonomy_stance", "autonomous"),
            ):
                stay_names.append(safe_m_name)
            else:
                dep_names.append(safe_m_name)
        dest_str = format_route_departure_destination(target_loc, stop_lbl, is_secret, loc_names)
        stay_note = f" Remaining behind in {safe_room}: {', '.join(stay_names)}." if stay_names else ""
        route_lines.append(
            f"    - {', '.join(dep_names)} MUST wrap up and physically exit {safe_room} toward {dest_str}.{stay_note}"
        )

    if character_states:
        party_member_ids_pre = {m for p in active_parties for m in p.member_ids}
        for ch in present_characters:
            if ch.id in party_member_ids_pre or ch.id in already_departing_solo_ids:
                continue
            st = character_states.get(ch.id)
            if (
                st is None
                or st.current_location_id != active_location_id
                or (st.movement_plan is not None and st.movement_plan.in_transit)
            ):
                continue
            if is_route_departure_suppressed(
                ch.id,
                physical_stance=st.physical_stance,
                pre_turn=pre_turn,
                choice_resolution=pre_turn.choice_resolutions.get(ch.id),
                is_narrator=is_narrator,
                autonomy_stance=getattr(st, "autonomy_stance", "autonomous"),
            ):
                continue
            eligible, target_loc, stop_lbl, is_secret = is_unit_eligible_for_armed_route_departure(
                st.movement_plan,
                current_location_id=st.current_location_id,
                world_edges=world_edges,
                valid_location_ids=valid_ids,
                non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            )
            if not eligible:
                continue
            departing_solo_ids.add(ch.id)
            dest_str = format_route_departure_destination(target_loc, stop_lbl, is_secret, loc_names)
            route_lines.append(
                f"    - {html.escape(ch.name, quote=False)} MUST wrap up and physically exit {safe_room} toward {dest_str}."
            )

    return route_lines, departing_party_ids, departing_solo_ids


def _render_zone4_party_action_block(
    p_action: PartyActionSpec | None,
    *,
    names: Mapping[str, str],
    cogs: Mapping[str, CognitionBlock],
    player_label: str,
) -> str | None:
    if p_action is None:
        return None
    if p_action.kind == "invite":
        out_lines: list[str] = []
        for tid in p_action.target_character_ids:
            cname = names.get(tid, tid)
            cog = cogs.get(tid)
            dec = (
                "ACCEPT"
                if cog is not None and not cog.skipped and cog.party_invite_decision == "accept"
                else "REFUSE"
            )
            note = f" — Aim: {cog.want}" if cog and cog.want else ""
            out_lines.append(f"    - {cname}: {dec}{note}")
        if not out_lines:
            return None
        return (
            "  <party_invite_outcomes>\n"
            + "\n".join(out_lines)
            + "\n    CRITICAL: Prose MUST depict each invited character accepting or refusing strictly matching above.\n"
            "  </party_invite_outcomes>"
        )
    if p_action.kind == "leave":
        return (
            f'  <party_event type="leave">{player_label} left the party cleanly. '
            "Depict remaining companions reacting naturally to parting ways.</party_event>"
        )
    if p_action.kind == "kick":
        kicked = ", ".join(names.get(t, t) for t in p_action.target_character_ids)
        return (
            f'  <party_event type="kick">{player_label} removed {kicked} from the party. '
            "Depict the dismissal and immediate in-character reaction.</party_event>"
        )
    return (
        f'  <party_event type="disband">{player_label} disbanded the party completely. '
        "Depict everyone reacting to the end of the group.</party_event>"
    )


def _render_zone4_movement_resolution_block(
    *,
    active_parties: Sequence[PartyRecord],
    co_located_parties: Sequence[PartyRecord],
    active_location_id: str,
    active_location_name: str,
    present_characters: Sequence[CharacterRecord],
    pre_turn: PreTurnAnalysis,
    cogs: Mapping[str, CognitionBlock],
    player_label: str,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> str | None:
    if pre_turn.spatial_intent == "stay" or not present_characters:
        return None
    dest_label = pre_turn.target_location_hint or "the destination"
    moving_with: list[str] = []
    staying_behind: list[str] = []

    npc_leader_following_player: dict[str, bool] = {}
    for p in co_located_parties:
        if party_contains_controlled_actor(
            p.member_ids,
            active_pov_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        ):
            continue
        lcog = cogs.get(p.leader_id)
        l_int = getattr(lcog, "travel_intent", "default") if (lcog and not lcog.skipped) else "default"
        npc_leader_following_player[p.id] = l_int == "follow_player"

    for ch in present_characters:
        party = find_member_party(active_parties, ch.id)
        cog = cogs.get(ch.id)
        intent = getattr(cog, "travel_intent", "default") if (cog and not cog.skipped) else "default"
        if party is not None and party.location_id == active_location_id:
            if party_contains_controlled_actor(
                party.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            ):
                will_move = intent != "stay_behind"
            elif ch.id == party.leader_id:
                will_move = intent == "follow_player"
            else:
                will_move = intent == "follow_player" or (
                    npc_leader_following_player.get(party.id, False) and intent != "stay_behind"
                )
        else:
            will_move = intent == "follow_player"

        if will_move:
            moving_with.append(ch.name)
        else:
            staying_behind.append(ch.name)

    move_str = ", ".join(moving_with) if moving_with else f"None ({player_label} travels alone)"
    stay_str = ", ".join(staying_behind) if staying_behind else "None"
    stay_rule = (
        f"Characters listed under Staying Behind MUST remain at {active_location_name} in your prose and MUST NOT arrive at {dest_label}."
        if staying_behind
        else "All present companions accompany the movement if it succeeds."
    )
    return (
        f'  <movement_resolution destination="{dest_label}" origin="{active_location_name}">\n'
        f"    If {player_label}'s movement succeeds:\n"
        f"    - Moving with {player_label}: {move_str}\n"
        f"    - Staying Behind in {active_location_name}: {stay_str}\n"
        f"    CRITICAL: {stay_rule}\n"
        "  </movement_resolution>"
    )


def _render_zone4_schedule_pressure_block(
    *,
    active_parties: Sequence[PartyRecord],
    co_located_parties: Sequence[PartyRecord],
    active_location_id: str,
    present_characters: Sequence[CharacterRecord],
    character_states: Mapping[str, CharacterStateSnapshot] | None,
    departing_party_ids: set[str],
    departing_solo_ids: set[str],
    world_timestamp: str | None,
    world_edges: Sequence[LocationEdge],
    location_names: Mapping[str, str] | None,
    non_secret_reachable_location_ids: set[str] | None,
    character_name_map: Mapping[str, str] | None = None,
    player_label: str = "the player",
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> str | None:
    sched_lines: list[str] = []
    party_member_ids = {m for p in active_parties for m in p.member_ids}
    party_names = {p.id: p.name or "Group" for p in active_parties}
    for p in co_located_parties:
        if (
            party_contains_controlled_actor(
                p.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            or p.id in departing_party_ids
        ):
            continue
        p_cue = format_active_appointment_cue_line(
            p.movement_plan,
            current_location_id=p.location_id,
            world_timestamp=world_timestamp,
            location_names=location_names,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            character_name_map=character_name_map,
            party_name_map=party_names,
            player_label=player_label,
            subject_prefix=f"Group '{p.name or 'Group'}' meeting:",
        ) or _format_routine_schedule_cue_line(
            p.movement_plan,
            current_location_id=p.location_id,
            world_timestamp=world_timestamp,
            world_edges=world_edges,
            location_names=location_names,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            subject_prefix=f"Group '{p.name or 'Group'}' schedule:",
        )
        if p_cue:
            sched_lines.append(f"    - {p_cue}")
    if character_states:
        player_party_member_ids = {
            m
            for p in co_located_parties
            if party_contains_controlled_actor(
                p.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            for m in p.member_ids
            if not is_controlled_actor(
                m,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
        }
        for ch in present_characters:
            st = character_states.get(ch.id)
            if st is None:
                continue
            if ch.id in player_party_member_ids:
                rem = _format_player_party_appointment_reminder(
                    st.movement_plan,
                    current_location_id=active_location_id,
                    world_timestamp=world_timestamp,
                    world_edges=world_edges,
                    location_names=location_names,
                    non_secret_reachable_location_ids=non_secret_reachable_location_ids,
                    subject_prefix=f"{ch.name}'s personal appointment reminder (traveling in party):",
                    character_name_map=character_name_map,
                    party_name_map=party_names,
                    player_label=player_label,
                )
                if rem:
                    sched_lines.append(
                        f"    - {rem} (mention naturally in dialogue without autonomously leaving the party)"
                    )
                continue
            if ch.id in party_member_ids or ch.id in departing_solo_ids:
                continue
            if st.current_location_id != active_location_id:
                continue
            s_cue = format_active_appointment_cue_line(
                st.movement_plan,
                current_location_id=st.current_location_id,
                world_timestamp=world_timestamp,
                location_names=location_names,
                non_secret_reachable_location_ids=non_secret_reachable_location_ids,
                character_name_map=character_name_map,
                party_name_map=party_names,
                player_label=player_label,
                subject_prefix=f"{ch.name}'s meeting:",
            ) or _format_routine_schedule_cue_line(
                st.movement_plan,
                current_location_id=st.current_location_id,
                world_timestamp=world_timestamp,
                world_edges=world_edges,
                location_names=location_names,
                non_secret_reachable_location_ids=non_secret_reachable_location_ids,
                subject_prefix=f"{ch.name}'s personal schedule:",
            )
            if s_cue:
                sched_lines.append(f"    - {s_cue}")
    if not sched_lines:
        return None
    return (
        "  <schedule_pressure>\n"
        + "\n".join(sched_lines)
        + "\n    *(Reflect schedule urgency naturally in character reactions/tone without overriding current room presence unless resolved in dialogue.)*\n"
        "  </schedule_pressure>"
    )


def render_zone4_party_and_movement_blocks(
    *,
    active_parties: Sequence[PartyRecord],
    active_location_id: str,
    active_location_name: str,
    present_characters: Sequence[CharacterRecord],
    pre_turn: PreTurnAnalysis,
    established_cognitions: Mapping[str, CognitionBlock] | None = None,
    character_name_map: Mapping[str, str] | None = None,
    persona_name: str | None = None,
    character_states: Mapping[str, CharacterStateSnapshot] | None = None,
    world_timestamp: str | None = None,
    world_edges: Sequence[LocationEdge] = (),
    location_names: Mapping[str, str] | None = None,
    non_secret_reachable_location_ids: set[str] | None = None,
    is_narrator: bool = False,
    is_solo: bool = False,
    user_message: str | None = None,
    addressed_character_ids: set[str] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> str:
    """Render conditional Zone 4 <active_parties>, <schedule_pressure>, party events, and <movement_resolution> directives."""
    blocks: list[str] = []
    names = {c.id: c.name for c in present_characters}
    if character_name_map:
        names.update(character_name_map)
    player_label = (persona_name or "Player").strip() or "Player"
    cogs = established_cognitions or {}
    loc_names = location_names or {}

    co_located_parties = [
        p
        for p in active_parties
        if p.location_id == active_location_id
        and not (p.movement_plan is not None and p.movement_plan.in_transit)
    ]
    active_parties_block = _render_zone4_active_parties_block(
        co_located_parties,
        names,
        player_label,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )
    if active_parties_block:
        blocks.append(active_parties_block)

    excused_lines, departing_party_ids, departing_solo_ids = _collect_zone4_excused_departures(
        active_parties=active_parties,
        co_located_parties=co_located_parties,
        active_location_id=active_location_id,
        active_location_name=active_location_name,
        present_characters=present_characters,
        pre_turn=pre_turn,
        cogs=cogs,
        names=names,
        character_states=character_states,
        world_timestamp=world_timestamp,
        world_edges=world_edges,
        loc_names=loc_names,
        non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )
    route_dep_lines, route_dep_party_ids, route_dep_solo_ids = _collect_zone4_route_departures(
        active_parties=active_parties, co_located_parties=co_located_parties,
        active_location_id=active_location_id, active_location_name=active_location_name,
        present_characters=present_characters, pre_turn=pre_turn, names=names,
        character_states=character_states, world_edges=world_edges, loc_names=loc_names,
        non_secret_reachable_location_ids=non_secret_reachable_location_ids, is_narrator=is_narrator,
        already_departing_party_ids=departing_party_ids, already_departing_solo_ids=departing_solo_ids,
        player_actor_id=player_actor_id, persona_character_id=persona_character_id,
    )
    all_dep_party_ids = departing_party_ids | route_dep_party_ids
    all_dep_solo_ids = departing_solo_ids | route_dep_solo_ids

    pressure_block = _render_zone4_schedule_pressure_block(
        active_parties=active_parties, co_located_parties=co_located_parties,
        active_location_id=active_location_id, present_characters=present_characters,
        character_states=character_states, departing_party_ids=all_dep_party_ids,
        departing_solo_ids=all_dep_solo_ids, world_timestamp=world_timestamp, world_edges=world_edges,
        location_names=location_names, non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        character_name_map=names, player_label=player_label,
        player_actor_id=player_actor_id, persona_character_id=persona_character_id,
    )
    if pressure_block:
        blocks.append(pressure_block)
    if excused_lines:
        blocks.append(
            "  <excused_departure>\n"
            + "\n".join(excused_lines)
            + "\n    CRITICAL: Depict each departing character/group excusing themselves in character and leaving the room by the end of the turn.\n"
            "  </excused_departure>"
        )
    if route_dep_lines:
        blocks.append(
            "  <route_departure>\n"
            + "\n".join(route_dep_lines)
            + f"\n    CRITICAL: Depict each departing character/group wrapping up and physically exiting {html.escape(active_location_name, quote=False)} by the end of the turn.\n"
            "  </route_departure>"
        )

    schedule_ctx_block = render_zone4_schedule_context_block(
        active_parties=active_parties, active_location_id=active_location_id,
        present_characters=present_characters, pre_turn=pre_turn, cogs=cogs,
        character_states=character_states, player_label=player_label, world_timestamp=world_timestamp,
        location_names=location_names, non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        is_narrator=is_narrator, is_solo=is_solo, user_message=user_message,
        addressed_character_ids=addressed_character_ids, departing_party_ids=all_dep_party_ids,
        departing_solo_ids=all_dep_solo_ids, player_actor_id=player_actor_id, persona_character_id=persona_character_id,
    )
    if schedule_ctx_block:
        blocks.append(schedule_ctx_block)

    action_block = _render_zone4_party_action_block(
        pre_turn.party_action, names=names, cogs=cogs, player_label=player_label
    )
    if action_block:
        blocks.append(action_block)

    movement_block = _render_zone4_movement_resolution_block(
        active_parties=active_parties, co_located_parties=co_located_parties,
        active_location_id=active_location_id, active_location_name=active_location_name,
        present_characters=present_characters, pre_turn=pre_turn, cogs=cogs,
        player_label=player_label, player_actor_id=player_actor_id, persona_character_id=persona_character_id,
    )
    if movement_block:
        blocks.append(movement_block)

    if not blocks:
        return ""
    return "\n" + "\n".join(blocks)
