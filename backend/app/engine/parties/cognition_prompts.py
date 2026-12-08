"""Phase 3 character cognition party, schedule-cue, invite, and travel-intent prompt rendering."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import html

from app.engine.movement import (
    evaluate_appointment_schedule_state,
    evaluate_routine_schedule_state,
    parse_routine_world_timestamp,
)
from app.engine.parties.lifecycle import (
    find_member_party,
    is_unit_eligible_for_excused_departure,
    resolve_character_travel_intent_enum,
)
from app.engine.parties.route_departure import (
    format_route_departure_destination,
    is_route_departure_suppressed,
    is_unit_eligible_for_armed_route_departure,
)
from app.engine.parties.schedule_insight import render_cognition_schedule_awareness
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import (
    EXCUSED_DEPARTURE_MIN_LATE_MINUTES,
    MovementPlan,
    PartyActionSpec,
    PartyRecord,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    USER_PARTY_MEMBER_ID,
    is_plan_paused_in_party,
)
from app.schemas.turn import CanonicalOutcomeTier, ChoiceResolution, PreTurnAnalysis
from app.schemas.world import LocationEdge


def _describe_care_edge_qualitative(rel_edge: object | None) -> str:
    """Summarize a CARE RelEdge cleanly without leaking raw numeric floats."""
    if rel_edge is None:
        return "Neutral acquaintance"
    warmth = float(getattr(rel_edge, "warmth", 0.0))
    trust = float(getattr(rel_edge, "trust", 0.35))
    grievance = float(getattr(rel_edge, "grievance", 0.0))

    warm_label = (
        "Close warmth" if warmth >= 0.5
        else "Warm" if warmth >= 0.2
        else "Hostile" if warmth <= -0.35
        else "Guarded" if warmth < -0.05
        else "Steady"
    )
    trust_label = (
        "High trust" if trust >= 0.72
        else "Solid trust" if trust >= 0.55
        else "Low trust" if trust < 0.30
        else "Uncertain trust"
    )
    griev_note = ", unresolved grievance" if grievance >= 0.35 else ""
    return f"{warm_label} / {trust_label}{griev_note}"


def build_party_invite_roll_directives(
    outcome_tier: CanonicalOutcomeTier,
    *,
    character_name: str,
    player_name: str | None = None,
) -> tuple[str, str]:
    """Return (plan_directive, narrative_directive) with unambiguous player-sided weighted-persuasion polarity."""
    player_label = (player_name or "Player").strip() or "Player"
    char_label = (character_name or "target").strip() or "target"

    if outcome_tier == "Critical Success":
        plan = (
            f"{player_label}'s recruitment pitch lands with extraordinary persuasive force and credibility; "
            f"weigh strongly toward `party_invite_decision='accept'` unless an unbreakable core boundary, "
            f"deep hostility, or absolute loyalty conflict makes joining {player_label} impossible."
        )
        narr = (
            f"{player_label}'s persuasion pitch to {char_label} lands with extraordinary force (Critical Success), "
            f"strongly pulling {char_label} toward accepting the party invitation."
        )
    elif outcome_tier == "Clean Success":
        plan = (
            f"{player_label}'s recruitment pitch is genuinely persuasive and credible; "
            f"weigh positively toward `party_invite_decision='accept'` when compatible with current trust, motives, and loyalties."
        )
        narr = (
            f"{player_label}'s persuasion pitch to {char_label} lands cleanly (Clean Success), "
            f"giving {char_label} genuine reason to accept if motives align."
        )
    elif outcome_tier == "Simple Failure":
        plan = (
            f"{player_label}'s recruitment pitch falls flat without causing offense; "
            f"rely on existing trust, motives, and loyalties (lean toward `party_invite_decision='refuse'` unless already inclined to join)."
        )
        narr = (
            f"{player_label}'s persuasion pitch to {char_label} falls flat without offense (Simple Failure), "
            f"gaining no extra leverage over {char_label}'s existing stance."
        )
    elif outcome_tier == "Failure with Consequences":
        plan = (
            f"{player_label}'s recruitment pitch lands clumsily, raising skepticism or friction; "
            f"weigh strongly toward `party_invite_decision='refuse'` unless overwhelming self-interest overrides {char_label}'s misgivings."
        )
        narr = (
            f"{player_label}'s persuasion pitch to {char_label} falters awkwardly (Failure with Consequences), "
            f"provoking skepticism or friction against joining."
        )
    else:
        plan = (
            f"{player_label}'s recruitment pitch backfires badly, provoking sharp distrust or irritation; "
            f"weigh heavily toward `party_invite_decision='refuse'`."
        )
        narr = (
            f"{player_label}'s persuasion pitch to {char_label} backfires badly (Critical Failure), "
            f"triggering sharp distrust or refusal."
        )
    return plan, narr


def _format_routine_schedule_cue_line(
    plan: MovementPlan | None,
    *,
    current_location_id: str,
    world_timestamp: str | None,
    world_edges: Sequence[LocationEdge],
    location_names: Mapping[str, str] | None,
    non_secret_reachable_location_ids: set[str] | None,
    subject_prefix: str,
) -> str | None:
    """Format an upcoming or overdue Mode 2 schedule/appointment cue with strict secret redaction."""
    if (
        plan is None
        or bool(plan.route_stops)
        or plan.mode != "routine"
        or plan.in_transit
        or (not plan.routine_entries and not plan.appointments)
    ):
        return None
    if is_plan_paused_in_party(plan):
        return None

    loc_names = location_names or {}
    is_appt = False
    if world_timestamp:
        cue = evaluate_routine_schedule_state(
            plan,
            current_location_id=current_location_id,
            world_timestamp=world_timestamp,
            edges=world_edges,
            non_secret_reachable_ids=non_secret_reachable_location_ids,
        )
        if cue.cue_kind == "none" or cue.is_at_target_room:
            return None
        cue_kind = cue.cue_kind
        target_loc_id = cue.target_location_id
        target_time = cue.target_time or ""
        label = cue.label
        dep_hhmm = cue.intended_departure_time
        late_mins = cue.late_by_minutes
        approaching_mins = cue.approaching_minutes
        is_secret = cue.is_secret_target
        is_appt = cue.is_appointment
    elif plan.late_by_minutes > 0 and plan.delayed_target_time:
        raw_loc = plan.delayed_target_location_id
        is_secret = bool(
            not raw_loc
            or raw_loc == SECRET_ROUTINE_LOCATION_SENTINEL
            or (
                non_secret_reachable_location_ids is not None
                and raw_loc not in non_secret_reachable_location_ids
            )
        )
        cue_kind = "overdue"
        target_loc_id = None if is_secret else raw_loc
        target_time = plan.delayed_target_time
        label = None if is_secret else plan.delayed_label
        dep_hhmm = plan.intended_departure_time
        late_mins = plan.late_by_minutes
        approaching_mins = None
    else:
        return None

    safe_prefix = html.escape(subject_prefix, quote=False)
    kind_tag = "Appointment — " if is_appt else ""
    if is_secret or not target_loc_id:
        dest_obj = f"{kind_tag}an urgent engagement — due by {target_time}"
        dest_late = f"{kind_tag}an urgent engagement"
    else:
        loc_label = html.escape(loc_names.get(target_loc_id, target_loc_id), quote=False)
        safe_label = html.escape(label, quote=False) if label else None
        if safe_label:
            dest_obj = f"{kind_tag}{safe_label} at {loc_label} — due by {target_time}"
            dest_late = f"{kind_tag}{safe_label} at {loc_label}"
        else:
            dest_obj = f"{kind_tag}Go to {loc_label} — due by {target_time}"
            dest_late = f"{kind_tag}{loc_label}"

    if cue_kind == "upcoming":
        dep_hint = (
            "departing now"
            if (approaching_mins is not None and approaching_mins <= 0)
            else f"depart in ~{approaching_mins}m"
        )
        dep_time_suffix = f" (leave by {dep_hhmm}, {dep_hint})" if dep_hhmm else f" ({dep_hint})"
        return f"{safe_prefix} {dest_obj}{dep_time_suffix}."

    dep_clause = f", intended departure {dep_hhmm}" if dep_hhmm else ""
    return (
        f"{safe_prefix} Running {late_mins}m late for {dest_late} "
        f"(due by {target_time}{dep_clause})."
    )


def _format_player_party_appointment_reminder(
    plan: MovementPlan | None,
    *,
    current_location_id: str,
    world_timestamp: str | None,
    world_edges: Sequence[LocationEdge],
    location_names: Mapping[str, str] | None,
    non_secret_reachable_location_ids: set[str] | None,
    subject_prefix: str,
) -> str | None:
    """Format a non-departing personal appointment reminder for a companion in the player's party."""
    if (
        plan is None
        or bool(plan.route_stops)
        or not plan.appointments
        or plan.status != "paused_in_player_party"
        or not world_timestamp
    ):
        return None
    now_dt = parse_routine_world_timestamp(world_timestamp)
    if now_dt is None:
        return None
    cue = evaluate_appointment_schedule_state(
        plan,
        current_location_id=current_location_id,
        now_dt=now_dt,
        edges=world_edges,
        non_secret_reachable_ids=non_secret_reachable_location_ids,
    )
    if cue is None or cue.cue_kind == "none" or cue.is_at_target_room or cue.blocked_reason:
        return None
    loc_names = location_names or {}
    safe_prefix = html.escape(subject_prefix, quote=False)
    if cue.is_secret_target or not cue.target_location_id:
        dest = "a personal engagement"
    else:
        loc_label = html.escape(loc_names.get(cue.target_location_id, cue.target_location_id), quote=False)
        safe_label = html.escape(cue.label, quote=False) if cue.label else None
        dest = f"{safe_label} at {loc_label}" if safe_label else loc_label
    if cue.cue_kind == "upcoming":
        dep_note = f", leave in ~{cue.approaching_minutes}m" if cue.approaching_minutes is not None else ""
        return f"{safe_prefix} {dest} — due by {cue.target_time}{dep_note}."
    return f"{safe_prefix} Running {cue.late_by_minutes}m overdue for {dest} (due by {cue.target_time})."


def _render_cognition_party_status_and_schedule(
    *,
    character_id: str,
    char_party: PartyRecord | None,
    active_location_id: str,
    character_name_map: Mapping[str, str],
    character_state: CharacterStateSnapshot | None,
    player_label: str,
    world_timestamp: str | None,
    world_edges: Sequence[LocationEdge],
    location_names: Mapping[str, str] | None,
    non_secret_reachable_location_ids: set[str] | None,
) -> list[str]:
    sections: list[str] = []
    if char_party is not None and char_party.location_id == active_location_id:
        if USER_PARTY_MEMBER_ID in char_party.member_ids:
            others = [
                character_name_map.get(m, m)
                for m in char_party.member_ids
                if m not in (USER_PARTY_MEMBER_ID, character_id)
            ]
            with_str = f" with {player_label}" + (f" and {', '.join(others)}" if others else "")
            sections.append(
                f"Party Status: You are traveling in {player_label}'s party{with_str} (leader: {player_label})."
            )
        else:
            leader_label = character_name_map.get(char_party.leader_id, char_party.leader_id)
            others = [
                character_name_map.get(m, m)
                for m in char_party.member_ids
                if m != character_id
            ]
            role_note = (
                "You are the LEADER of this group."
                if char_party.leader_id == character_id
                else f"Leader: {leader_label}."
            )
            sections.append(
                f"Party Status: You belong to NPC party '{char_party.name or 'Group'}' alongside {', '.join(others)}. {role_note}"
            )
    else:
        sections.append(f"Party Status: You are NOT in {player_label}'s party (independent actor here).")

    if char_party is not None and char_party.location_id == active_location_id:
        if USER_PARTY_MEMBER_ID in char_party.member_ids:
            if character_state is not None:
                rem_line = _format_player_party_appointment_reminder(
                    character_state.movement_plan,
                    current_location_id=char_party.location_id,
                    world_timestamp=world_timestamp,
                    world_edges=world_edges,
                    location_names=location_names,
                    non_secret_reachable_location_ids=non_secret_reachable_location_ids,
                    subject_prefix=f"Personal Appointment Reminder (traveling with {player_label}):",
                )
                if rem_line:
                    sections.append(
                        "<routine_schedule>\n"
                        f"- {rem_line}\n"
                        f"- You may mention or remind {player_label} in dialogue if relevant, but do NOT autonomously leave the party.\n"
                        "</routine_schedule>"
                    )
        else:
            routine_line = _format_routine_schedule_cue_line(
                char_party.movement_plan,
                current_location_id=char_party.location_id,
                world_timestamp=world_timestamp,
                world_edges=world_edges,
                location_names=location_names,
                non_secret_reachable_location_ids=non_secret_reachable_location_ids,
                subject_prefix=f"Group Schedule ({char_party.name or 'Group'}):",
            )
            if routine_line:
                sections.append(
                    "<routine_schedule>\n"
                    f"- {routine_line}\n"
                    "- React naturally to your schedule urgency while preserving prior goals.\n"
                    "</routine_schedule>"
                )
    elif character_state is not None and char_party is None:
        routine_line = _format_routine_schedule_cue_line(
            character_state.movement_plan,
            current_location_id=character_state.current_location_id,
            world_timestamp=world_timestamp,
            world_edges=world_edges,
            location_names=location_names,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            subject_prefix="Personal Schedule:",
        )
        if routine_line:
            sections.append(
                "<routine_schedule>\n"
                f"- {routine_line}\n"
                "- React naturally to your personal schedule urgency while preserving prior goals.\n"
                "</routine_schedule>"
            )
    return sections


def _render_cognition_party_action_section(
    *,
    p_action: PartyActionSpec | None,
    character_id: str,
    character_name: str,
    char_party: PartyRecord | None,
    character_name_map: Mapping[str, str],
    character_state: CharacterStateSnapshot | None,
    player_label: str,
) -> list[str]:
    if p_action is None:
        return []
    if p_action.kind == "invite":
        pitch_line = f'Invitation Message from {player_label}: "{p_action.message}"\n' if p_action.message else ""
        if character_id not in p_action.target_character_ids:
            invited_names = ", ".join(character_name_map.get(t, t) for t in p_action.target_character_ids)
            return [
                f"Scene Party Event: {player_label} invited {invited_names} to join a party. "
                f"{pitch_line.strip()} React naturally from your perspective."
            ]
        loyalty_block = ""
        if char_party is not None and USER_PARTY_MEMBER_ID not in char_party.member_ids:
            companions = [m for m in char_party.member_ids if m != character_id]
            care_relations = (
                character_state.care_state.relations
                if character_state and character_state.care_state
                else {}
            )
            comp_lines = [
                f"  - {character_name_map.get(mid, mid)} "
                f"({'Leader' if mid == char_party.leader_id else 'Member'}: "
                f"{_describe_care_edge_qualitative(care_relations.get(mid))})"
                for mid in companions
            ]
            leader_desc = (
                "YOU"
                if char_party.leader_id == character_id
                else character_name_map.get(char_party.leader_id, char_party.leader_id)
            )
            loyalty_block = (
                f"EXISTING NPC-PARTY LOYALTY CONTEXT:\n"
                f"- You are currently committed to '{char_party.name or 'Group'}' (leader: {leader_desc}).\n"
                + "\n".join(comp_lines)
                + "\n- CRITICAL: Accepting this invitation means LEAVING your current companions behind.\n"
            )
        return [
            "<party_invite_evaluation>\n"
            f"{player_label} is inviting {character_name} to join their traveling party.\n"
            f"{pitch_line}"
            f"{loyalty_block}"
            "ANTI-SYCOPHANCY DECISION PROTOCOL (Required field `party_invite_decision`):\n"
            f"- Evaluate authentically from <internal_affective_state>, Trust/Warmth/Grievance toward {player_label}, "
            "your Core Drive, Core Fear, active goals/obligations here, any persuasion roll tier, and existing party loyalty.\n"
            f"- ROLL POLARITY (Weighted Persuasion): Any persuasion check above measures how effectively {player_label}'s pitch landed "
            "(Success / Critical Success pulls toward `accept`; Failure / Critical Failure pulls toward `refuse`), NOT your willpower to resist. "
            "Strong persuasion sways neutral or skeptical characters toward accepting, though deep hostility or unbreakable boundaries can still refuse.\n"
            "- Set `party_invite_decision='refuse'` whenever distrust, grievances, conflicting motives, loyalty to your "
            "current companions/post, or a failed persuasion check outweighs the pitch. Do NOT blindly appease the player.\n"
            "- Set `party_invite_decision='accept'` when trust, leverage, survival, or a persuasive roll genuinely justifies joining.\n"
            "</party_invite_evaluation>"
        ]
    if p_action.kind == "leave":
        pitch_line = f' Parting words: "{p_action.message}".' if p_action.message else ""
        if char_party is not None and USER_PARTY_MEMBER_ID in char_party.member_ids:
            remaining_npcs = [m for m in char_party.member_ids if m != USER_PARTY_MEMBER_ID]
            group_note = (
                "The remaining companions stay together as a separate NPC group."
                if len(remaining_npcs) >= 2
                else "Your partnership with the player has ended."
            )
            return [
                f'<party_event type="leave">{player_label} has unilaterally chosen to leave your party.{pitch_line} '
                f"{group_note} Process the emotional and tactical impact honestly.</party_event>"
            ]
        return []
    if p_action.kind == "kick":
        kicked_names = ", ".join(character_name_map.get(t, t) for t in p_action.target_character_ids)
        pitch_line = f' Reason/words given: "{p_action.message}".' if p_action.message else ""
        if character_id in p_action.target_character_ids:
            return [
                f'<party_event type="kick">{player_label} just kicked YOU out of the party.{pitch_line} '
                "Reflect your genuine emotional reaction, pride, grievance, or relief.</party_event>"
            ]
        return [
            f'<party_event type="kick">{player_label} removed {kicked_names} from the party.{pitch_line}</party_event>'
        ]
    pitch_line = f' Parting words: "{p_action.message}".' if p_action.message else ""
    return [
        f'<party_event type="disband">{player_label} just formally disbanded the party.{pitch_line} '
        "Reflect your genuine reaction to going your separate ways.</party_event>"
    ]


def _render_cognition_travel_guidance(
    *,
    character_id: str,
    char_party: PartyRecord | None,
    active_parties: Sequence[PartyRecord],
    active_location_id: str,
    pre_turn: PreTurnAnalysis,
    character_name_map: Mapping[str, str],
    character_state: CharacterStateSnapshot | None,
    player_label: str,
    world_timestamp: str | None,
    world_edges: Sequence[LocationEdge],
    location_names: Mapping[str, str] | None,
    valid_location_ids: set[str] | None,
    non_secret_reachable_location_ids: set[str] | None,
    choice_resolution: ChoiceResolution | None,
    leader_excusing_self: bool,
    leader_excuse_eligible: bool,
) -> list[str]:
    if pre_turn.spatial_intent != "stay":
        dest_hint = pre_turn.target_location_hint or "another location"
        if char_party is not None and char_party.location_id == active_location_id:
            if USER_PARTY_MEMBER_ID in char_party.member_ids:
                return [
                    f"<travel_intent_guidance>You are in {player_label}'s party while they attempt to travel to '{dest_hint}'. "
                    "Set `travel_intent='default'` to move together as part of the party, OR `travel_intent='stay_behind'` "
                    "ONLY if you deliberately split off to remain behind (or were explicitly told to wait here).</travel_intent_guidance>"
                ]
            if char_party.leader_id != character_id:
                leader_label = character_name_map.get(char_party.leader_id, char_party.leader_id)
                return [
                    f"<travel_intent_guidance>You follow your NPC party leader {leader_label}, not {player_label}. "
                    "Set `travel_intent='default'` to stay with your group, `'follow_player'` to break off and move with, "
                    f"lead, or guide {player_label} toward '{dest_hint}', or `'stay_behind'` to stay put.</travel_intent_guidance>"
                ]
            return [
                f"<travel_intent_guidance>As leader of an independent NPC group (NOT in {player_label}'s party), "
                f"set `travel_intent='default'` to stay put, OR `travel_intent='follow_player'` if you actively decide to "
                f"move together with, lead, guide, or escort {player_label} toward '{dest_hint}'.</travel_intent_guidance>"
            ]
        return [
            f"<travel_intent_guidance>You are NOT in {player_label}'s party as they move toward '{dest_hint}'. "
            "Set `travel_intent='default'` to remain behind in this room, OR `travel_intent='follow_player'` if your goals "
            f"compel you to move together with, lead, guide, or escort {player_label} there.</travel_intent_guidance>"
        ]

    allowed_intents = resolve_character_travel_intent_enum(
        character_id,
        active_parties,
        active_location_id,
        player_moving=False,
        is_narrator=False,
        pre_turn=pre_turn,
        choice_resolution=choice_resolution,
        character_state=character_state,
        world_timestamp=world_timestamp,
        world_edges=world_edges,
        valid_location_ids=valid_location_ids,
        non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        leader_excusing_self=leader_excusing_self,
        leader_excuse_eligible=leader_excuse_eligible,
    )
    if allowed_intents and "excuse_self" in allowed_intents:
        eff_plan = (
            char_party.movement_plan
            if char_party is not None
            else (character_state.movement_plan if character_state is not None else None)
        )
        _, cue = is_unit_eligible_for_excused_departure(
            eff_plan,
            current_location_id=active_location_id,
            world_timestamp=world_timestamp,
            world_edges=world_edges,
            valid_location_ids=valid_location_ids,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        )
        late_m = cue.late_by_minutes if cue is not None else EXCUSED_DEPARTURE_MIN_LATE_MINUTES
        loc_names = location_names or {}
        if cue is None or cue.is_secret_target or not cue.target_location_id:
            dest_desc = "an urgent engagement"
        else:
            loc_str = loc_names.get(cue.target_location_id, cue.target_location_id)
            dest_desc = f"{cue.label} at {loc_str}" if cue.label else loc_str
        role_phrase = (
            f"As leader of '{char_party.name or 'Group'}', you and your group are"
            if char_party is not None
            else "On your personal schedule, you are"
        )
        return [
            "<excused_departure_option>\n"
            f"{role_phrase} {late_m}m overdue for {dest_desc}.\n"
            "- Weigh the current conversation/urgency against your obligation. "
            "If this exchange is stalling or the obligation matters more, set `travel_intent='excuse_self'` "
            "and commit your <plan> to politely/urgently excusing yourself and stepping out now.\n"
            "- Otherwise set `travel_intent='default'` to stay in the room for now.\n"
            "</excused_departure_option>"
        ]
    if allowed_intents and "stay_behind" in allowed_intents and char_party is not None:
        leader_label = character_name_map.get(char_party.leader_id, char_party.leader_id)
        if leader_excusing_self:
            return [
                f"<travel_intent_guidance>Your NPC group leader {leader_label} is excusing themselves to leave now on schedule. "
                "Set `travel_intent='default'` to depart together with your leader, OR `travel_intent='stay_behind'` "
                "ONLY if you deliberately choose to remain behind here alone.</travel_intent_guidance>"
            ]
        return [
            f"<travel_intent_guidance>Your NPC group leader {leader_label} is running overdue and may excuse themselves to depart. "
            "Set `travel_intent='default'` to stay aligned with your group, OR `travel_intent='stay_behind'` "
            "ONLY if you intend to split off and remain behind should they leave.</travel_intent_guidance>"
        ]
    return []


def _render_cognition_armed_route_directive(
    *,
    character_id: str,
    char_party: PartyRecord | None,
    active_location_id: str,
    pre_turn: PreTurnAnalysis,
    character_state: CharacterStateSnapshot | None,
    all_character_states: Mapping[str, CharacterStateSnapshot] | None,
    world_edges: Sequence[LocationEdge],
    location_names: Mapping[str, str] | None,
    valid_location_ids: set[str] | None,
    non_secret_reachable_location_ids: set[str] | None,
    choice_resolution: ChoiceResolution | None,
) -> str | None:
    if pre_turn.spatial_intent != "stay":
        return None
    c_stance = character_state.physical_stance if character_state is not None else "unspecified"
    if is_route_departure_suppressed(
        character_id,
        physical_stance=c_stance,
        pre_turn=pre_turn,
        choice_resolution=choice_resolution,
    ):
        return None

    if char_party is not None:
        if char_party.location_id != active_location_id or USER_PARTY_MEMBER_ID in char_party.member_ids:
            return None
        if char_party.leader_id != character_id:
            lst = all_character_states.get(char_party.leader_id) if all_character_states else None
            l_stance = lst.physical_stance if lst is not None else "unspecified"
            l_choice = pre_turn.choice_resolutions.get(char_party.leader_id)
            if is_route_departure_suppressed(
                char_party.leader_id,
                physical_stance=l_stance,
                pre_turn=pre_turn,
                choice_resolution=l_choice,
            ):
                return None
        eligible, target_loc, stop_lbl, is_secret = is_unit_eligible_for_armed_route_departure(
            char_party.movement_plan,
            current_location_id=char_party.location_id,
            world_edges=world_edges,
            valid_location_ids=valid_location_ids,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        )
        if not eligible:
            return None
        dest_desc = format_route_departure_destination(target_loc, stop_lbl, is_secret, location_names)
        group_name = html.escape(char_party.name or "Group", quote=False)
        return (
            "<route_departure_directive>\n"
            f"You and your group '{group_name}' are scheduled to depart this room together along your active Route toward {dest_desc} at the end of this turn.\n"
            "- Commit your <plan> to wrapping up the current exchange and physically stepping out now.\n"
            "</route_departure_directive>"
        )

    if character_state is None or character_state.current_location_id != active_location_id:
        return None
    eligible, target_loc, stop_lbl, is_secret = is_unit_eligible_for_armed_route_departure(
        character_state.movement_plan,
        current_location_id=character_state.current_location_id,
        world_edges=world_edges,
        valid_location_ids=valid_location_ids,
        non_secret_reachable_location_ids=non_secret_reachable_location_ids,
    )
    if not eligible:
        return None
    dest_desc = format_route_departure_destination(target_loc, stop_lbl, is_secret, location_names)
    return (
        "<route_departure_directive>\n"
        f"You are scheduled to depart this room along your active Route toward {dest_desc} at the end of this turn.\n"
        "- Commit your <plan> to wrapping up the current exchange and physically stepping out now.\n"
        "</route_departure_directive>"
    )


def render_cognition_party_context(
    *,
    character_id: str,
    character_name: str,
    active_parties: Sequence[PartyRecord],
    active_location_id: str,
    pre_turn: PreTurnAnalysis,
    character_name_map: Mapping[str, str],
    character_state: CharacterStateSnapshot | None = None,
    persona_name: str | None = None,
    world_timestamp: str | None = None,
    world_edges: Sequence[LocationEdge] = (),
    location_names: Mapping[str, str] | None = None,
    valid_location_ids: set[str] | None = None,
    non_secret_reachable_location_ids: set[str] | None = None,
    choice_resolution: ChoiceResolution | None = None,
    leader_excusing_self: bool = False,
    leader_excuse_eligible: bool = False,
    all_character_states: Mapping[str, CharacterStateSnapshot] | None = None,
) -> str:
    """Render concise party membership, Mode 2 schedule cues, invite, and travel guidance for Phase 3."""
    player_label = (persona_name or "Player").strip() or "Player"
    char_party = find_member_party(active_parties, character_id)

    sections = _render_cognition_party_status_and_schedule(
        character_id=character_id,
        char_party=char_party,
        active_location_id=active_location_id,
        character_name_map=character_name_map,
        character_state=character_state,
        player_label=player_label,
        world_timestamp=world_timestamp,
        world_edges=world_edges,
        location_names=location_names,
        non_secret_reachable_location_ids=non_secret_reachable_location_ids,
    )
    is_invited_target = bool(
        pre_turn.party_action is not None
        and pre_turn.party_action.kind == "invite"
        and character_id in pre_turn.party_action.target_character_ids
    )
    expanded_schedule = bool(pre_turn.touches_schedule or is_invited_target)
    schedule_awareness = render_cognition_schedule_awareness(
        character_id=character_id,
        char_party=char_party,
        character_state=character_state,
        active_location_id=active_location_id,
        player_label=player_label,
        world_timestamp=world_timestamp,
        location_names=location_names,
        non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        expanded=expanded_schedule,
    )
    if schedule_awareness:
        sections.append(schedule_awareness)
    sections.extend(
        _render_cognition_party_action_section(
            p_action=pre_turn.party_action,
            character_id=character_id,
            character_name=character_name,
            char_party=char_party,
            character_name_map=character_name_map,
            character_state=character_state,
            player_label=player_label,
        )
    )
    sections.extend(
        _render_cognition_travel_guidance(
            character_id=character_id,
            char_party=char_party,
            active_parties=active_parties,
            active_location_id=active_location_id,
            pre_turn=pre_turn,
            character_name_map=character_name_map,
            character_state=character_state,
            player_label=player_label,
            world_timestamp=world_timestamp,
            world_edges=world_edges,
            location_names=location_names,
            valid_location_ids=valid_location_ids,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
            choice_resolution=choice_resolution,
            leader_excusing_self=leader_excusing_self,
            leader_excuse_eligible=leader_excuse_eligible,
        )
    )
    route_dep_directive = _render_cognition_armed_route_directive(
        character_id=character_id,
        char_party=char_party,
        active_location_id=active_location_id,
        pre_turn=pre_turn,
        character_state=character_state,
        all_character_states=all_character_states,
        world_edges=world_edges,
        location_names=location_names,
        valid_location_ids=valid_location_ids,
        non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        choice_resolution=choice_resolution,
    )
    if route_dep_directive:
        sections.append(route_dep_directive)
    return "\n".join(sections)
