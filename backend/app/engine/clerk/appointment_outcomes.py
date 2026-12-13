"""Phase 5 Clerk post-lifecycle appointment outcomes: memories, CARE shifts, and history rows."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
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
from app.engine.clerk.context import ClerkTurnContext
from app.engine.movement.appointment_lifecycle import AppointmentOutcome
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, MemoryShard
from app.schemas.party import PartyRecord, USER_PARTY_MEMBER_ID

_NO_SHOW_CONSEQUENCE_SUBTYPES = frozenset(
    {"scheduled_end", "separation", "explicit_end", "manual_end", "route_override", "missed_stood_up"}
)


def _build_history_row_dict(outcome: AppointmentOutcome) -> dict[str, Any]:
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


def _resolve_no_show_targets(
    outcome: AppointmentOutcome,
    *,
    observer_id: str,
    parties_by_id: dict[str, PartyRecord],
    char_name_map: dict[str, str],
    player_label: str,
) -> list[tuple[str, str]]:
    """Resolve missing attendee keys (including D1 disbanded-party fallbacks) to `(target_id, name)`."""
    targets: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    owner_set = set(outcome.owner_char_ids)

    def _add(tid: str, tname: str) -> None:
        if not tid or tid == observer_id or tid in seen_ids:
            return
        seen_ids.add(tid)
        targets.append((tid, tname))

    attended_set = set(outcome.attended_keys)
    att_by_key = {a.key: a for a in outcome.appointment.meeting_with}
    for key in outcome.no_show_keys:
        if key == "player":
            _add("user", player_label)
        elif key.startswith("character:"):
            cid = key[len("character:") :]
            _add(cid, char_name_map.get(cid, cid))
        elif key.startswith("party:"):
            pid = key[len("party:") :]
            live_party = parties_by_id.get(pid)
            if live_party is not None:
                for m in live_party.member_ids:
                    if m == USER_PARTY_MEMBER_ID:
                        _add("user", player_label)
                    elif m not in owner_set:
                        _add(m, char_name_map.get(m, m))
            else:
                att_rec = att_by_key.get(key)
                if att_rec is None or not att_rec.fallback_member_ids:
                    continue
                if any(f"character:{m}" in attended_set for m in att_rec.fallback_member_ids if m not in owner_set):
                    continue
                for m in att_rec.fallback_member_ids:
                    if m != USER_PARTY_MEMBER_ID and m not in owner_set:
                        _add(m, char_name_map.get(m, m))
    return targets


def _resolve_present_observers(
    outcome: AppointmentOutcome,
    *,
    parties_by_id: dict[str, PartyRecord],
) -> list[str]:
    """Return present non-player NPC observer character IDs (owner side plus attended participants)."""
    observers: list[str] = []
    seen: set[str] = set()

    def _add(cid: str) -> None:
        if not cid or cid == USER_PARTY_MEMBER_ID or cid in seen:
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


def _stage4a_already_emitted_rel_event(
    ctx: ClerkTurnContext,
    *,
    observer_id: str,
    target_id: str,
    target_name: str,
) -> bool:
    delta = ctx.char_deltas.get(observer_id)
    if delta is None or not delta.relational_events:
        return False
    aliases = {target_id.casefold(), target_name.casefold()}
    if target_id == "user":
        aliases.update({"user", "player", (ctx.eff_persona_name or "").casefold()})
    aliases.discard("")
    for ev in delta.relational_events:
        ev_tok = " ".join(str(ev.target or "").strip().lstrip("@").split()).casefold()
        if ev_tok in aliases:
            return True
    return False


def _hydrate_observer_char_record(
    ctx: ClerkTurnContext,
    chars_by_id: dict[str, CharacterRecord],
    observer_id: str,
) -> CharacterRecord | None:
    ch = chars_by_id.get(observer_id)
    if ch is not None:
        return ch
    if ctx.character is not None and ctx.character.id == observer_id:
        chars_by_id[observer_id] = ctx.character
        return ctx.character
    loaded = ctx.repo.get_character(observer_id)
    if loaded is not None:
        chars_by_id[observer_id] = loaded
    return loaded


def _hydrate_observer_snapshot(
    ctx: ClerkTurnContext,
    observer_id: str,
) -> CharacterStateSnapshot | None:
    return (
        ctx.updated_states_by_char.get(observer_id)
        or ctx.prev_states_by_char.get(observer_id)
        or (ctx.completed_turn.character_states or {}).get(observer_id)
    )


def _apply_no_show_care_event(
    ctx: ClerkTurnContext,
    *,
    observer_id: str,
    observer_char: CharacterRecord,
    target_id: str,
    spec: RelationalEventSpec,
    allowed_targets: set[str],
) -> None:
    snap = _hydrate_observer_snapshot(ctx, observer_id)
    if snap is None:
        return
    eff_allowed = allowed_targets | {target_id}
    prior_care: AffectiveCareState = ensure_snapshot_care_state(
        snap,
        observer_char.baseline_psyche,
        elapsed_minutes=ctx.prior_elapsed,
        allowed_target_ids=eff_allowed,
    )
    if prior_care.state_elapsed_minutes < ctx.new_campaign_elapsed:
        prior_care = project_care_to_minute(
            prior_care,
            target_elapsed_minutes=ctx.new_campaign_elapsed,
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
    next_snap = materialize_snapshot_with_care(
        snap.model_copy(update={"turn_id": ctx.completed_turn.id}),
        updated_care,
    )
    ctx.updated_states_by_char[observer_id] = next_snap


def process_appointment_outcomes(
    ctx: ClerkTurnContext,
    outcomes: Sequence[AppointmentOutcome],
    *,
    non_secret_reachable_ids: Iterable[str],
) -> None:
    """Persist history rows into context and emit ephemeral no-show memories + D6 CARE shifts."""
    if not outcomes:
        return
    non_secret_set = set(non_secret_reachable_ids)
    loc_name_map = (
        {loc.id: loc.name for loc in ctx.world_rec.locations}
        if ctx.world_rec is not None
        else {}
    )
    parties_by_id: dict[str, PartyRecord] = {
        p.id: p
        for p in (
            *(ctx.completed_turn.world_snapshot.parties or []),
            *(ctx.updated_world_snapshot.parties or []),
        )
    }
    chars_by_id: dict[str, CharacterRecord] = {
        ch.id: ch for ch in (*ctx.known_participants, *ctx.scene_characters)
    }
    if ctx.character is not None:
        chars_by_id.setdefault(ctx.character.id, ctx.character)
    allowed_targets: set[str] = {"user", *chars_by_id.keys(), *ctx.char_name_map.keys()}
    player_label = ctx.eff_persona_name or "the player"

    seen_hist_keys = {
        (str(r.get("unit_kind")), str(r.get("unit_id")), str(r.get("appointment_id")))
        for r in ctx.appointment_history_rows
    }
    seen_no_show_pairs: set[tuple[str, str]] = set()

    for outcome in outcomes:
        hkey = (outcome.unit_kind, outcome.unit_id, outcome.appointment.id)
        if hkey not in seen_hist_keys:
            seen_hist_keys.add(hkey)
            ctx.appointment_history_rows.append(_build_history_row_dict(outcome))

        if not outcome.no_show_keys:
            continue
        if outcome.outcome == "missed" and outcome.subtype != "missed_stood_up":
            continue
        if outcome.outcome == "completed" and outcome.subtype not in _NO_SHOW_CONSEQUENCE_SUBTYPES:
            continue

        is_stood_up = outcome.subtype == "missed_stood_up"
        loc_id = outcome.appointment.location_id
        venue_label = (
            loc_name_map.get(loc_id, loc_id)
            if (ctx.gm_unlocked_spatial or loc_id in non_secret_set)
            else "a private venue"
        )
        appt_suffix = f" ({outcome.appointment.label})" if outcome.appointment.label else ""

        for observer_id in _resolve_present_observers(outcome, parties_by_id=parties_by_id):
            observer_char = _hydrate_observer_char_record(ctx, chars_by_id, observer_id)
            if observer_char is None:
                continue
            targets = _resolve_no_show_targets(
                outcome,
                observer_id=observer_id,
                parties_by_id=parties_by_id,
                char_name_map=ctx.char_name_map,
                player_label=player_label,
            )
            for target_id, target_name in targets:
                pair_key = (observer_id, target_id)
                if pair_key in seen_no_show_pairs:
                    continue
                seen_no_show_pairs.add(pair_key)

                if observer_id not in ctx.raw_shards_by_char:
                    ctx.raw_shards_by_char[observer_id] = list(
                        ctx.repo.get_raw_campaign_character_memories(ctx.campaign_id, observer_id)
                    )
                shard_id = f"mem_appt_noshow_{observer_id}_{target_id}_{ctx.completed_turn.id}"
                if shard_id not in {s.id for s in ctx.raw_shards_by_char[observer_id]}:
                    title = (
                        f"{target_name} stood me up at {venue_label}"[:80]
                        if is_stood_up
                        else f"{target_name} missed our meeting at {venue_label}"[:80]
                    )
                    content = (
                        f"I waited at {venue_label} for our scheduled meeting{appt_suffix}, and {target_name} never showed up."
                        if is_stood_up
                        else f"{target_name} failed to attend our scheduled meeting{appt_suffix} at {venue_label}."
                    )
                    keywords = list(
                        dict.fromkeys(
                            [k for k in ("appointment", "no-show", target_name, venue_label) if k]
                        )
                    )[:6]
                    ctx.raw_shards_by_char[observer_id].append(
                        MemoryShard(
                            id=shard_id,
                            title=title,
                            content=content,
                            keywords=keywords,
                            emotional_weight=0.65 if is_stood_up else 0.55,
                            origin="clerk_ephemeral",
                            significance="commitment",
                            anchor_turn_id=ctx.completed_turn.id,
                            created_at_depth=ctx.completed_turn.depth_index,
                            superseded_at_turn_id=None,
                        )
                    )
                    ctx.appointment_miss_memory_char_ids.add(observer_id)

                if not _stage4a_already_emitted_rel_event(
                    ctx,
                    observer_id=observer_id,
                    target_id=target_id,
                    target_name=target_name,
                ):
                    spec = RelationalEventSpec(
                        target=target_id,
                        warmth_shift="mild_neg",
                        respect_shift="mild_neg" if is_stood_up else "none",
                        trust_shift="mild_neg",
                        grievance_shift="slighted",
                        note=(
                            f"Stood me up at {venue_label}."
                            if is_stood_up
                            else f"Missed our meeting at {venue_label}."
                        ),
                    )
                    _apply_no_show_care_event(
                        ctx,
                        observer_id=observer_id,
                        observer_char=observer_char,
                        target_id=target_id,
                        spec=spec,
                        allowed_targets=allowed_targets - {observer_id},
                    )
