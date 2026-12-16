"""Shared pure appointment-outcome side-effect computation (history rows, no-show memories, CARE)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
import json
from typing import Any

from app.engine.affective_engine import (
    AffectiveCareState,
    RelationalEventSpec,
    apply_gottman_relational_event,
    build_stranger_edge,
    ensure_snapshot_care_state,
    materialize_snapshot_with_care,
    project_care_to_minute,
)
from app.engine.movement import AppointmentOutcome
from app.schemas.actor_identity import is_controlled_actor
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, MemoryShard
from app.schemas.party import MovementEvent, PartyRecord

_NO_SHOW_CONSEQUENCE_SUBTYPES = frozenset(
    {
        "scheduled_end",
        "separation",
        "explicit_end",
        "manual_end",
        "route_override",
        "missed_stood_up",
        "missed_locked_out",
    }
)


@dataclass
class AppointmentOutcomeEffects:
    """Pure computed appointment history, memory shards, CARE updates, and player notes."""

    history_rows: list[dict[str, Any]] = field(default_factory=list)
    updated_states_by_char: dict[str, CharacterStateSnapshot] = field(default_factory=dict)
    raw_shards_by_char: dict[str, list[MemoryShard]] = field(default_factory=dict)
    modified_memory_char_ids: set[str] = field(default_factory=set)
    player_missed_notes: list[str] = field(default_factory=list)


def build_appointment_history_row(outcome: AppointmentOutcome) -> dict[str, Any]:
    """Serialize an AppointmentOutcome into an `appointment_history` row mapping."""
    return {
        "unit_kind": outcome.unit_kind,
        "unit_id": outcome.unit_id,
        "appointment_id": outcome.appointment.id,
        "group_id": outcome.appointment.group_id,
        "outcome": outcome.outcome,
        "outcome_subtype": outcome.subtype,
        "location_id": outcome.appointment.location_id,
        "scheduled_arrival_at": outcome.appointment.scheduled_arrival_at,
        "terminal_at": outcome.terminal_at,
        "started_at": outcome.appointment.started_at,
        "appointment_json": outcome.appointment.model_dump_json(),
        "attended_keys_json": json.dumps(list(outcome.attended_keys)),
        "no_show_keys_json": json.dumps(list(outcome.no_show_keys)),
    }


def _eff_player_id(
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> str:
    return (player_actor_id or "").strip() or (persona_character_id or "").strip() or "user"


def resolve_no_show_targets(
    outcome: AppointmentOutcome,
    *,
    observer_id: str,
    parties_by_id: Mapping[str, PartyRecord],
    char_name_map: Mapping[str, str],
    player_label: str,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> list[tuple[str, str]]:
    """Resolve missing attendee keys (including disbanded-party fallbacks) to `(target_id, name)`."""
    targets: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    owner_set = set(outcome.owner_char_ids)
    eff_player = _eff_player_id(player_actor_id, persona_character_id)

    def _add(tid: str, tname: str) -> None:
        if not tid or tid == observer_id or tid in seen_ids:
            return
        seen_ids.add(tid)
        targets.append((tid, tname))

    attended_set = set(outcome.attended_keys)
    att_by_key = {a.key: a for a in outcome.appointment.meeting_with}
    for key in outcome.no_show_keys:
        if key == "player":
            _add(eff_player, player_label)
        elif key.startswith("character:"):
            cid = key[len("character:") :]
            lbl = (
                player_label
                if is_controlled_actor(
                    cid,
                    active_pov_actor_id=player_actor_id,
                    persona_character_id=persona_character_id,
                )
                else char_name_map.get(cid, cid)
            )
            _add(cid, lbl)
        elif key.startswith("party:"):
            pid = key[len("party:") :]
            live_party = parties_by_id.get(pid)
            if live_party is not None:
                for m in live_party.member_ids:
                    if is_controlled_actor(
                        m,
                        active_pov_actor_id=player_actor_id,
                        persona_character_id=persona_character_id,
                    ):
                        _add(eff_player if m == "user" else m, player_label)
                    elif m not in owner_set:
                        _add(m, char_name_map.get(m, m))
            else:
                att_rec = att_by_key.get(key)
                if att_rec is None or not att_rec.fallback_member_ids:
                    continue
                if any(
                    f"character:{m}" in attended_set
                    for m in att_rec.fallback_member_ids
                    if m not in owner_set
                ):
                    continue
                for m in att_rec.fallback_member_ids:
                    if (
                        not is_controlled_actor(
                            m,
                            active_pov_actor_id=player_actor_id,
                            persona_character_id=persona_character_id,
                        )
                        and m not in owner_set
                    ):
                        _add(m, char_name_map.get(m, m))
    return targets


def resolve_present_observers(
    outcome: AppointmentOutcome,
    *,
    parties_by_id: Mapping[str, PartyRecord],
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> list[str]:
    """Return present non-player NPC observer character IDs (owner side plus attended participants)."""
    observers: list[str] = []
    seen: set[str] = set()

    def _add(cid: str) -> None:
        if (
            not cid
            or is_controlled_actor(
                cid,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            or cid in seen
        ):
            return
        seen.add(cid)
        observers.append(cid)

    for oid in outcome.present_owner_char_ids:
        _add(oid)
    if outcome.outcome == "completed":
        att_by_key = {a.key: a for a in outcome.appointment.meeting_with}
        for key in outcome.attended_keys:
            if key.startswith("character:"):
                _add(key[len("character:") :])
            elif key.startswith("party:"):
                pid = key[len("party:") :]
                live_party = parties_by_id.get(pid)
                if live_party is not None:
                    for mid in live_party.member_ids:
                        _add(mid)
                else:
                    att_rec = att_by_key.get(key)
                    if att_rec is not None:
                        for mid in att_rec.fallback_member_ids:
                            _add(mid)
    return observers


def _is_player_relevant_outcome(
    outcome: AppointmentOutcome,
    *,
    player_party_ids: set[str],
    player_companion_ids: set[str],
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> bool:
    for cid in outcome.owner_char_ids:
        if cid in player_companion_ids:
            return True
    for att in outcome.appointment.meeting_with:
        if att.kind == "player":
            return True
        if att.kind == "character" and (
            att.id in player_companion_ids
            or is_controlled_actor(
                att.id,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
        ):
            return True
        if att.kind == "party" and att.id in player_party_ids:
            return True
    return False


def _apply_no_show_care_event(
    *,
    observer_id: str,
    observer_char: CharacterRecord,
    snap: CharacterStateSnapshot | None,
    turn_id: str,
    prior_elapsed: int,
    new_campaign_elapsed: int,
    target_id: str,
    spec: RelationalEventSpec,
    allowed_targets: set[str],
) -> CharacterStateSnapshot | None:
    if snap is None:
        return None
    eff_allowed = allowed_targets | {target_id}
    prior_care: AffectiveCareState = ensure_snapshot_care_state(
        snap,
        observer_char.baseline_psyche,
        elapsed_minutes=prior_elapsed,
        allowed_target_ids=eff_allowed,
    )
    if prior_care.state_elapsed_minutes < new_campaign_elapsed:
        prior_care = project_care_to_minute(
            prior_care,
            target_elapsed_minutes=new_campaign_elapsed,
            psyche=observer_char.baseline_psyche,
        )
    prior_edge = prior_care.relations.get(target_id) or build_stranger_edge(
        target_id, prior_care.active_worldview
    )
    updated_edge, _ = apply_gottman_relational_event(
        prior_edge, spec, observer_char.baseline_psyche.temperament
    )
    next_rels = dict(prior_care.relations)
    next_rels[target_id] = updated_edge
    updated_care = prior_care.model_copy(update={"relations": next_rels})
    return materialize_snapshot_with_care(
        snap.model_copy(update={"turn_id": turn_id}),
        updated_care,
    )


def _record_no_show_for_pair(
    *,
    effects: AppointmentOutcomeEffects,
    eff_states: dict[str, CharacterStateSnapshot],
    observer_id: str,
    observer_char: CharacterRecord,
    target_id: str,
    target_name: str,
    venue_label: str,
    appt_suffix: str,
    is_stood_up: bool,
    is_locked_out: bool = False,
    turn_id: str,
    turn_depth_index: int,
    prior_elapsed: int,
    new_campaign_elapsed: int,
    allowed_targets: set[str],
    load_raw_shards_fn: Callable[[str], Sequence[MemoryShard]] | None,
    skip_care_fn: Callable[[str, str, str], bool] | None,
) -> None:
    if observer_id not in effects.raw_shards_by_char:
        effects.raw_shards_by_char[observer_id] = (
            list(load_raw_shards_fn(observer_id))
            if load_raw_shards_fn is not None
            else []
        )
    shard_id = f"mem_appt_noshow_{observer_id}_{target_id}_{turn_id}"
    if shard_id not in {s.id for s in effects.raw_shards_by_char[observer_id]}:
        title = (
            f"Locked out of meeting with {target_name} at {venue_label}"[:80]
            if is_locked_out
            else f"{target_name} stood me up at {venue_label}"[:80]
            if is_stood_up
            else f"{target_name} missed our meeting at {venue_label}"[:80]
        )
        content = (
            f"I waited outside {venue_label} for our scheduled meeting{appt_suffix}, but the door stayed locked and nobody answered."
            if is_locked_out
            else f"I waited at {venue_label} for our scheduled meeting{appt_suffix}, and {target_name} never showed up."
            if is_stood_up
            else f"{target_name} failed to attend our scheduled meeting{appt_suffix} at {venue_label}."
        )
        keywords = list(
            dict.fromkeys([k for k in ("appointment", "no-show", target_name, venue_label) if k])
        )[:6]
        effects.raw_shards_by_char[observer_id].append(
            MemoryShard(
                id=shard_id,
                title=title,
                content=content,
                keywords=keywords,
                emotional_weight=0.65 if is_stood_up else 0.55,
                origin="clerk_ephemeral",
                significance="commitment",
                anchor_turn_id=turn_id,
                created_at_depth=turn_depth_index,
                superseded_at_turn_id=None,
            )
        )
        effects.modified_memory_char_ids.add(observer_id)

    if skip_care_fn is not None and skip_care_fn(observer_id, target_id, target_name):
        return
    spec = RelationalEventSpec(
        target=target_id,
        warmth_shift="mild_neg",
        respect_shift="mild_neg" if is_stood_up else "none",
        trust_shift="mild_neg",
        grievance_shift="slighted",
        note=(
            f"Waited outside locked {venue_label}; nobody answered."
            if is_locked_out
            else f"Stood me up at {venue_label}."
            if is_stood_up
            else f"Missed our meeting at {venue_label}."
        ),
    )
    next_snap = _apply_no_show_care_event(
        observer_id=observer_id,
        observer_char=observer_char,
        snap=eff_states.get(observer_id),
        turn_id=turn_id,
        prior_elapsed=prior_elapsed,
        new_campaign_elapsed=new_campaign_elapsed,
        target_id=target_id,
        spec=spec,
        allowed_targets=allowed_targets - {observer_id},
    )
    if next_snap is not None:
        eff_states[observer_id] = next_snap
        effects.updated_states_by_char[observer_id] = next_snap


def compute_appointment_outcome_effects(
    outcomes: Sequence[AppointmentOutcome],
    *,
    turn_id: str,
    turn_depth_index: int,
    prior_elapsed: int,
    new_campaign_elapsed: int,
    parties_by_id: Mapping[str, PartyRecord],
    chars_by_id: Mapping[str, CharacterRecord],
    char_name_map: Mapping[str, str],
    base_states_by_char: Mapping[str, CharacterStateSnapshot],
    loc_name_map: Mapping[str, str],
    non_secret_reachable_ids: Iterable[str],
    gm_unlocked_spatial: bool,
    player_label: str,
    player_party_ids: set[str] | None = None,
    player_companion_ids: set[str] | None = None,
    existing_history_rows: Sequence[Mapping[str, Any]] = (),
    initial_raw_shards_by_char: Mapping[str, Sequence[MemoryShard]] | None = None,
    load_raw_shards_fn: Callable[[str], Sequence[MemoryShard]] | None = None,
    load_char_fn: Callable[[str], CharacterRecord | None] | None = None,
    skip_care_fn: Callable[[str, str, str], bool] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> AppointmentOutcomeEffects:
    """Compute appointment_history rows, no-show shards, CARE updates, and spoiler-safe notes."""
    effects = AppointmentOutcomeEffects(
        raw_shards_by_char={
            cid: list(shards) for cid, shards in (initial_raw_shards_by_char or {}).items()
        }
    )
    if not outcomes:
        return effects

    non_secret_set = set(non_secret_reachable_ids)
    eff_chars: dict[str, CharacterRecord] = dict(chars_by_id)
    eff_states: dict[str, CharacterStateSnapshot] = dict(base_states_by_char)
    eff_player = _eff_player_id(player_actor_id, persona_character_id)
    allowed_targets: set[str] = {"user", eff_player, *eff_chars.keys(), *char_name_map.keys()}
    seen_hist_keys = {
        (str(r.get("unit_kind")), str(r.get("unit_id")), str(r.get("appointment_id")))
        for r in existing_history_rows
    }
    seen_no_show_pairs: set[tuple[str, str]] = set()
    p_party_ids = player_party_ids or set()
    p_comp_ids = player_companion_ids or set()

    for outcome in outcomes:
        hkey = (outcome.unit_kind, outcome.unit_id, outcome.appointment.id)
        if hkey not in seen_hist_keys:
            seen_hist_keys.add(hkey)
            effects.history_rows.append(build_appointment_history_row(outcome))

        loc_id = outcome.appointment.location_id
        venue_label = (
            loc_name_map.get(loc_id, loc_id)
            if (gm_unlocked_spatial or loc_id in non_secret_set)
            else "a private venue"
        )
        appt_suffix = f" ({outcome.appointment.label})" if outcome.appointment.label else ""
        if outcome.outcome == "missed" and _is_player_relevant_outcome(
            outcome,
            player_party_ids=p_party_ids,
            player_companion_ids=p_comp_ids,
            player_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        ):
            note = f"{outcome.unit_name} missed appointment{appt_suffix} at {venue_label}."
            if note not in effects.player_missed_notes:
                effects.player_missed_notes.append(note)

        if not outcome.no_show_keys:
            continue
        if outcome.outcome == "missed" and outcome.subtype not in ("missed_stood_up", "missed_locked_out"):
            continue
        if outcome.outcome == "completed" and outcome.subtype not in _NO_SHOW_CONSEQUENCE_SUBTYPES:
            continue

        is_stood_up = outcome.subtype == "missed_stood_up"
        is_locked_out = outcome.subtype == "missed_locked_out"
        for observer_id in resolve_present_observers(
            outcome,
            parties_by_id=parties_by_id,
            player_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        ):
            observer_char = eff_chars.get(observer_id)
            if observer_char is None and load_char_fn is not None:
                loaded_char = load_char_fn(observer_id)
                if loaded_char is not None:
                    eff_chars[observer_id] = loaded_char
                    observer_char = loaded_char
            if observer_char is None:
                continue
            for target_id, target_name in resolve_no_show_targets(
                outcome,
                observer_id=observer_id,
                parties_by_id=parties_by_id,
                char_name_map=char_name_map,
                player_label=player_label,
                player_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            ):
                pair_key = (observer_id, target_id)
                if pair_key in seen_no_show_pairs:
                    continue
                seen_no_show_pairs.add(pair_key)
                _record_no_show_for_pair(
                    effects=effects,
                    eff_states=eff_states,
                    observer_id=observer_id,
                    observer_char=observer_char,
                    target_id=target_id,
                    target_name=target_name,
                    venue_label=venue_label,
                    appt_suffix=appt_suffix,
                    is_stood_up=is_stood_up,
                    is_locked_out=is_locked_out,
                    turn_id=turn_id,
                    turn_depth_index=turn_depth_index,
                    prior_elapsed=prior_elapsed,
                    new_campaign_elapsed=new_campaign_elapsed,
                    allowed_targets=allowed_targets,
                    load_raw_shards_fn=load_raw_shards_fn,
                    skip_care_fn=skip_care_fn,
                )

    return effects


def append_missed_appointment_event_shards(
    movement_events: Sequence[MovementEvent],
    *,
    turn_id: str,
    turn_depth_index: int,
    parties_by_id: Mapping[str, PartyRecord],
    loc_name_map: Mapping[str, str],
    non_secret_reachable_ids: Iterable[str],
    gm_unlocked_spatial: bool,
    stood_up_skip_keys: set[tuple[str, str, str]],
    raw_shards_by_char: dict[str, list[MemoryShard]],
    modified_char_ids: set[str],
    load_raw_shards_fn: Callable[[str], Sequence[MemoryShard]] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> None:
    """Append `mem_appt_miss_*` shards for missed-appointment events (matching Phase 5 Clerk)."""
    non_secret_set = set(non_secret_reachable_ids)
    eff_ctrl_persona = (
        persona_character_id
        if (not player_actor_id or player_actor_id == persona_character_id)
        else None
    )
    missed_events = [
        ev
        for ev in movement_events
        if ev.kind == "appointment_missed"
        and (ev.unit_kind, ev.unit_id, ev.to_location_id) not in stood_up_skip_keys
    ]
    for idx, ev in enumerate(missed_events):
        if ev.unit_kind == "solo" and ev.character_id:
            target_cids = [ev.character_id]
        elif ev.unit_kind == "party" and ev.party_id and ev.party_id in parties_by_id:
            target_cids = [
                m
                for m in parties_by_id[ev.party_id].member_ids
                if not is_controlled_actor(m, eff_ctrl_persona, player_actor_id)
            ]
        else:
            continue
        loc_label = (
            loc_name_map.get(ev.to_location_id, ev.to_location_id)
            if (gm_unlocked_spatial or ev.to_location_id in non_secret_set)
            else "a private venue"
        )
        title = f"Missed appointment at {loc_label}"[:80]
        content = (ev.note or f"Missed a scheduled appointment at {loc_label}.").strip()
        if not gm_unlocked_spatial and ev.to_location_id not in non_secret_set:
            raw_loc = loc_name_map.get(ev.to_location_id, "")
            if raw_loc and raw_loc in content:
                content = content.replace(raw_loc, "a private venue")
        keywords = list(dict.fromkeys([k for k in ("appointment", "missed", loc_label) if k]))[:6]
        for cid in target_cids:
            if cid not in raw_shards_by_char:
                raw_shards_by_char[cid] = (
                    list(load_raw_shards_fn(cid)) if load_raw_shards_fn is not None else []
                )
            shard_id = f"mem_appt_miss_{cid}_{turn_id}_{idx}"
            if shard_id not in {s.id for s in raw_shards_by_char[cid]}:
                raw_shards_by_char[cid].append(
                    MemoryShard(
                        id=shard_id,
                        title=title,
                        content=content,
                        keywords=keywords,
                        emotional_weight=0.55,
                        origin="clerk_ephemeral",
                        significance="commitment",
                        anchor_turn_id=turn_id,
                        created_at_depth=turn_depth_index,
                        superseded_at_turn_id=None,
                    )
                )
                modified_char_ids.add(cid)
