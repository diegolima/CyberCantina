"""Transactional helpers for live POV switching, handover cache, and autonomous persona updates."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.db.repos.base import (
    PersonaAutonomousProfileIncompleteError,
    _dump_care_state_json,
    _dump_movement_plan_json,
    utc_now_iso,
)
from app.db.repos.campaign_bundled_helpers import (
    is_character_retired_on_branch,
    load_active_branch_turn_ids_conn,
)
from app.db.repos.character_clone_helpers import parse_character_row_record
from app.engine.affective_engine import seed_initial_care_state
from app.errors import DomainBadRequestError, DomainConflictError
from app.schemas.actor_identity import resolve_legacy_party_record
from app.schemas.affective import AffectiveCareState, RelationalEdge
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import MovementPlan, PartyRecord, USER_PARTY_MEMBER_ID, pause_plan_in_party
from app.schemas.persona import (
    PersonaAutonomousProfile,
    PersonaRecord,
    get_default_persona,
    has_minimum_autonomous_profile,
    is_default_persona_id,
)
from app.schemas.pov import (
    AutonomyStance,
    PovHandoverBondDraft,
    PovHandoverCacheEntry,
    PovHandoverDraft,
    PovReplayMode,
)
from app.schemas.turn import CampaignRecord, TurnNodeRecord
from app.security.media_path import PathTraversalError, validate_safe_character_id


def _parse_cached_bonds(
    raw_bonds_json: str | None,
    raw_notes_json: str | None,
) -> list[PovHandoverBondDraft]:
    notes_map: dict[str, str] = {}
    if raw_notes_json:
        try:
            loaded_notes = json.loads(raw_notes_json)
            if isinstance(loaded_notes, dict):
                notes_map = {str(k): str(v or "") for k, v in loaded_notes.items()}
        except Exception:
            notes_map = {}

    bonds: list[PovHandoverBondDraft] = []
    if not raw_bonds_json:
        return bonds
    try:
        parsed = json.loads(raw_bonds_json)
    except Exception:
        return bonds

    items: list[dict[str, Any]] = []
    if isinstance(parsed, list):
        items = [x for x in parsed if isinstance(x, dict)]
    elif isinstance(parsed, dict):
        for tid, val in parsed.items():
            if isinstance(val, dict):
                entry = dict(val)
                entry.setdefault("target_actor_id", str(tid))
                items.append(entry)

    for item in items:
        tid = str(item.get("target_actor_id") or "").strip()
        if not tid:
            continue
        merged = dict(item)
        if not merged.get("relationship_note") and tid in notes_map:
            merged["relationship_note"] = notes_map[tid]
        try:
            bonds.append(PovHandoverBondDraft.model_validate(merged))
        except Exception:
            continue
    return bonds


def get_pov_handover_cache_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    turn_id: str,
    outgoing_actor_id: str,
    expected_source_hash: str | None = None,
) -> PovHandoverCacheEntry | None:
    """Fetch cached handover draft for `(campaign_id, turn_id, outgoing_actor_id)` if valid."""
    row = conn.execute(
        """
        SELECT campaign_id, turn_id, outgoing_actor_id, mood_label, valence, arousal,
               bonds_json, relationship_notes_json, active_want, active_plan,
               source_hash, model_name, created_at
        FROM pov_handover_cache
        WHERE campaign_id = ? AND turn_id = ? AND outgoing_actor_id = ?
        """,
        (campaign_id, turn_id, outgoing_actor_id),
    ).fetchone()
    if row is None:
        return None
    if expected_source_hash is not None and str(row["source_hash"]) != str(expected_source_hash):
        return None
    draft = PovHandoverDraft(
        mood_label=str(row["mood_label"] or "Composed"),
        valence=float(row["valence"] if row["valence"] is not None else 0.0),
        arousal=float(row["arousal"] if row["arousal"] is not None else 0.4),
        active_want=str(row["active_want"] or ""),
        active_plan=str(row["active_plan"] or ""),
        bonds=_parse_cached_bonds(row["bonds_json"], row["relationship_notes_json"]),
    )
    return PovHandoverCacheEntry(
        campaign_id=str(row["campaign_id"]),
        turn_id=str(row["turn_id"]),
        outgoing_actor_id=str(row["outgoing_actor_id"]),
        draft=draft,
        source_hash=str(row["source_hash"]),
        model_name=str(row["model_name"] or ""),
        created_at=str(row["created_at"] or ""),
    )


def upsert_pov_handover_cache_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    turn_id: str,
    outgoing_actor_id: str,
    draft: PovHandoverDraft,
    source_hash: str,
    model_name: str = "",
) -> PovHandoverCacheEntry:
    """Insert or replace target-independent POV handover synthesis cache row."""
    clean_draft = PovHandoverDraft.model_validate(draft)
    now = utc_now_iso()
    bonds_json = json.dumps([b.model_dump() for b in clean_draft.bonds])
    notes_json = json.dumps(
        {b.target_actor_id: b.relationship_note for b in clean_draft.bonds if b.relationship_note}
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO pov_handover_cache (
            campaign_id, turn_id, outgoing_actor_id, mood_label, valence, arousal,
            bonds_json, relationship_notes_json, active_want, active_plan,
            source_hash, model_name, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            campaign_id,
            turn_id,
            outgoing_actor_id,
            clean_draft.mood_label,
            float(clean_draft.valence),
            float(clean_draft.arousal),
            bonds_json,
            notes_json,
            clean_draft.active_want,
            clean_draft.active_plan,
            str(source_hash),
            str(model_name or ""),
            now,
        ),
    )
    return PovHandoverCacheEntry(
        campaign_id=campaign_id,
        turn_id=turn_id,
        outgoing_actor_id=outgoing_actor_id,
        draft=clean_draft,
        source_hash=str(source_hash),
        model_name=str(model_name or ""),
        created_at=now,
    )


def delete_pov_handover_cache_for_actor_conn(
    conn: sqlite3.Connection,
    campaign_id: str,
    actor_id: str,
) -> None:
    """Invalidate cached handover synthesis rows for `(campaign_id, outgoing_actor_id)`."""
    conn.execute(
        "DELETE FROM pov_handover_cache WHERE campaign_id = ? AND outgoing_actor_id = ?",
        (campaign_id, actor_id),
    )


def pause_movement_plan_for_pov_control(
    plan: MovementPlan | None,
    current_location_id: str,
) -> tuple[MovementPlan | None, str | None]:
    """Pause an actor's autonomous MovementPlan while user-controlled, anchoring mid-leg transit."""
    if plan is None:
        return None, None
    paused_transit_from = current_location_id if plan.in_transit else None
    paused = plan.model_copy(
        update={
            "status": "paused_on_scene",
            "status_reason": None,
            "blocked_target_location_id": None,
            "in_transit": False,
            "depart_next_turn": False,
            "leg_elapsed_minutes": 0.0,
            "dwell_remaining_minutes": 0.0,
            "delayed_target_location_id": None,
            "delayed_target_time": None,
            "delayed_label": None,
            "intended_departure_time": None,
            "late_by_minutes": 0,
        }
    )
    return paused, paused_transit_from


def _resume_or_pause_outgoing_plan(
    plan: MovementPlan | None,
    *,
    autonomy_stance: AutonomyStance,
    in_party: bool,
) -> MovementPlan | None:
    if plan is None:
        return None
    if in_party:
        return pause_plan_in_party(plan, "paused_in_npc_party")
    if autonomy_stance == "cautious":
        return plan.model_copy(
            update={
                "status": "paused_on_scene",
                "depart_next_turn": False,
                "in_transit": False,
            }
        )
    if plan.status == "paused_on_scene" and (plan.route_stops or plan.routine_entries):
        return plan.model_copy(update={"status": "moving", "status_reason": None})
    return plan


def apply_handover_draft_to_state(
    state: CharacterStateSnapshot,
    *,
    conn: sqlite3.Connection,
    turn_id: str,
    campaign_elapsed_minutes: int,
    draft: PovHandoverDraft | None,
    autonomy_stance: AutonomyStance,
    skip_handover: bool,
    in_party: bool,
) -> CharacterStateSnapshot:
    """Apply handover synthesis draft (or baseline fallback) onto outgoing actor's runtime state."""
    char_row = conn.execute(
        "SELECT * FROM characters WHERE id = ?",
        (state.character_id,),
    ).fetchone()
    base_care = state.care_state
    if base_care is None and char_row is not None:
        char_rec = parse_character_row_record(char_row, [])
        base_care = seed_initial_care_state(
            char_rec.baseline_psyche,
            initial_elapsed_minutes=campaign_elapsed_minutes,
        )
    if base_care is None:
        base_care = AffectiveCareState(
            state_elapsed_minutes=max(0, int(campaign_elapsed_minutes)),
        )

    eff_plan = _resume_or_pause_outgoing_plan(
        state.movement_plan,
        autonomy_stance=autonomy_stance,
        in_party=in_party,
    )

    if skip_handover or draft is None:
        return state.model_copy(
            update={
                "care_state": base_care,
                "movement_plan": eff_plan,
                "autonomy_stance": autonomy_stance,
                "handover_seeded_at_turn_id": turn_id,
                "paused_transit_from_location_id": None,
            }
        )

    relations = dict(base_care.relations)
    rel_notes = dict(state.relationship_notes)
    for bond in draft.bonds:
        tid = bond.target_actor_id.strip()
        if not tid or tid == state.character_id:
            continue
        prev = relations.get(tid)
        relations[tid] = RelationalEdge(
            target_id=tid,
            warmth=float(bond.warmth),
            respect=float(bond.respect),
            trust=float(bond.trust),
            power=float(prev.power) if prev is not None else 0.0,
            grievance=float(bond.grievance),
            obligation=float(bond.obligation),
            consolidated_warmth=(
                float(prev.consolidated_warmth) if prev is not None else float(bond.warmth) * 0.35
            ),
            consolidated_trust=(
                float(prev.consolidated_trust) if prev is not None else float(bond.trust) * 0.35
            ),
            episodic_note=bond.relationship_note[:160],
        )
        if bond.relationship_note:
            rel_notes[tid] = bond.relationship_note

    updated_care = base_care.model_copy(
        update={
            "is_provisional": False,
            "state_elapsed_minutes": max(base_care.state_elapsed_minutes, int(campaign_elapsed_minutes)),
            "valence": float(draft.valence),
            "arousal": float(draft.arousal),
            "short_mood_label": draft.mood_label[:80],
            "outward_demeanor": draft.mood_label[:120],
            "relations": relations,
        }
    )
    return state.model_copy(
        update={
            "mood_label": draft.mood_label,
            "valence": float(draft.valence),
            "arousal": float(draft.arousal),
            "active_want": draft.active_want or state.active_want,
            "active_plan": draft.active_plan or state.active_plan,
            "relationship_notes": rel_notes,
            "care_state": updated_care,
            "movement_plan": eff_plan,
            "autonomy_stance": autonomy_stance,
            "handover_seeded_at_turn_id": turn_id,
            "paused_transit_from_location_id": None,
        }
    )


def _reconcile_parties_and_member_plans(
    *,
    parties: list[PartyRecord],
    target_actor_id: str,
    persona_character_id: str | None,
    char_states: dict[str, CharacterStateSnapshot],
) -> tuple[list[PartyRecord], dict[str, CharacterStateSnapshot]]:
    updated_states = dict(char_states)
    updated_parties: list[PartyRecord] = []

    for raw_party in parties:
        party = (
            resolve_legacy_party_record(raw_party, persona_character_id)
            if persona_character_id
            else raw_party
        )
        if target_actor_id in party.member_ids:
            paused_party_plan = pause_plan_in_party(
                party.movement_plan, "paused_in_player_party"
            )
            adopted = party.model_copy(
                update={
                    "leader_id": target_actor_id,
                    "movement_plan": paused_party_plan,
                }
            )
            updated_parties.append(adopted)
            for mid in adopted.member_ids:
                if mid == target_actor_id or mid not in updated_states:
                    continue
                m_state = updated_states[mid]
                if m_state.movement_plan is not None:
                    updated_states[mid] = m_state.model_copy(
                        update={
                            "movement_plan": pause_plan_in_party(
                                m_state.movement_plan, "paused_in_player_party"
                            )
                        }
                    )
        else:
            eff_leader = party.leader_id
            if eff_leader == USER_PARTY_MEMBER_ID and persona_character_id in party.member_ids:
                eff_leader = persona_character_id
            elif party.member_ids and eff_leader not in party.member_ids:
                eff_leader = party.member_ids[0]
            updated_parties.append(party.model_copy(update={"leader_id": eff_leader}))
            for mid in party.member_ids:
                if mid == target_actor_id or mid not in updated_states:
                    continue
                m_state = updated_states[mid]
                if (
                    m_state.movement_plan is not None
                    and m_state.movement_plan.status == "paused_in_player_party"
                ):
                    updated_states[mid] = m_state.model_copy(
                        update={
                            "movement_plan": pause_plan_in_party(
                                m_state.movement_plan, "paused_in_npc_party"
                            )
                        }
                    )
    return updated_parties, updated_states


def _update_character_state_row_conn(
    conn: sqlite3.Connection,
    turn_id: str,
    state: CharacterStateSnapshot,
) -> None:
    conn.execute(
        """
        UPDATE character_states
        SET mood_label = ?,
            valence = ?,
            arousal = ?,
            active_want = ?,
            active_plan = ?,
            relationship_notes_json = ?,
            affective_state_json = ?,
            movement_plan_json = ?,
            autonomy_stance = ?,
            handover_seeded_at_turn_id = ?,
            paused_transit_from_location_id = ?
        WHERE turn_id = ? AND character_id = ?
        """,
        (
            state.mood_label,
            float(state.valence),
            float(state.arousal),
            state.active_want,
            state.active_plan,
            json.dumps(state.relationship_notes),
            _dump_care_state_json(state.care_state),
            _dump_movement_plan_json(state.movement_plan),
            state.autonomy_stance,
            state.handover_seeded_at_turn_id,
            state.paused_transit_from_location_id,
            turn_id,
            state.character_id,
        ),
    )


def apply_pov_switch_conn(
    conn: sqlite3.Connection,
    *,
    campaign: CampaignRecord,
    leaf_turn: TurnNodeRecord,
    target_actor_id: str,
    handover_draft: PovHandoverDraft | None = None,
    autonomy_stance: AutonomyStance | None = None,
    skip_handover: bool = False,
    replay_mode: PovReplayMode | None = None,
) -> None:
    """Validate and apply atomic POV switch, handover seeding, and party/transit pause on leaf_turn."""
    try:
        clean_target = validate_safe_character_id(target_actor_id)
    except PathTraversalError as exc:
        raise DomainBadRequestError("Invalid target viewpoint actor ID.") from exc

    outgoing_actor_id = (
        (campaign.active_pov_actor_id or campaign.persona_character_id or "").strip()
    )
    if clean_target == outgoing_actor_id:
        raise DomainBadRequestError("Target actor is already the active viewpoint.")

    if clean_target != (campaign.persona_character_id or ""):
        valid_turn_ids = load_active_branch_turn_ids_conn(conn, campaign.id, leaf_turn.id)
        cc_row = conn.execute(
            """
            SELECT cc.character_id, cc.is_retired, cc.retired_at_turn_id
            FROM campaign_characters cc
            JOIN characters ch ON ch.id = cc.character_id
            WHERE cc.campaign_id = ?
              AND cc.character_id = ?
              AND COALESCE(ch.pending_deletion, 0) = 0
              AND COALESCE(ch.character_scope, 'library') != 'campaign_persona'
            """,
            (campaign.id, clean_target),
        ).fetchone()
        if cc_row is None or is_character_retired_on_branch(
            cc_row["is_retired"], cc_row["retired_at_turn_id"], valid_turn_ids
        ):
            raise DomainConflictError(
                "Target character is not an active participant in this campaign."
            )

    if clean_target not in leaf_turn.character_states:
        raise DomainConflictError(
            "Target character has no active runtime state on the current branch turn."
        )

    if (
        campaign.persona_character_id
        and outgoing_actor_id == campaign.persona_character_id
        and (
            campaign.persona_snapshot is None
            or not has_minimum_autonomous_profile(campaign.persona_snapshot.autonomous_profile)
        )
    ):
        raise PersonaAutonomousProfileIncompleteError()

    char_states = dict(leaf_turn.character_states)
    target_state = char_states[clean_target]
    paused_target_plan, paused_transit_from = pause_movement_plan_for_pov_control(
        target_state.movement_plan,
        target_state.current_location_id,
    )

    updated_parties, char_states = _reconcile_parties_and_member_plans(
        parties=list(leaf_turn.world_snapshot.parties),
        target_actor_id=clean_target,
        persona_character_id=campaign.persona_character_id,
        char_states=char_states,
    )
    target_in_party = any(clean_target in p.member_ids for p in updated_parties)
    if target_in_party and paused_target_plan is not None:
        paused_target_plan = pause_plan_in_party(
            paused_target_plan, "paused_in_player_party"
        )
    char_states[clean_target] = char_states[clean_target].model_copy(
        update={
            "movement_plan": paused_target_plan,
            "autonomy_stance": "autonomous",
            "paused_transit_from_location_id": paused_transit_from,
        }
    )

    touched_ids: set[str] = {clean_target}
    for cid, prev_st in leaf_turn.character_states.items():
        if char_states.get(cid) != prev_st:
            touched_ids.add(cid)

    eff_stance: AutonomyStance = (
        autonomy_stance
        if autonomy_stance is not None
        else (handover_draft.autonomy_stance if handover_draft is not None else "autonomous")
    )
    if outgoing_actor_id and outgoing_actor_id in char_states:
        outgoing_in_party = any(outgoing_actor_id in p.member_ids for p in updated_parties)
        char_states[outgoing_actor_id] = apply_handover_draft_to_state(
            char_states[outgoing_actor_id],
            conn=conn,
            turn_id=leaf_turn.id,
            campaign_elapsed_minutes=leaf_turn.world_snapshot.campaign_elapsed_minutes,
            draft=handover_draft,
            autonomy_stance=eff_stance,
            skip_handover=skip_handover,
            in_party=outgoing_in_party,
        )
        touched_ids.add(outgoing_actor_id)

    for cid in touched_ids:
        _update_character_state_row_conn(conn, leaf_turn.id, char_states[cid])

    conn.execute(
        """
        UPDATE world_state_snapshots
        SET parties_json = ?
        WHERE turn_id = ?
        """,
        (
            json.dumps([p.model_dump() for p in updated_parties]),
            leaf_turn.id,
        ),
    )

    eff_replay_mode: PovReplayMode = (
        replay_mode if replay_mode in ("cut", "replay") else campaign.pov_replay_mode
    )
    new_cut_anchor = leaf_turn.id if eff_replay_mode == "cut" else None
    conn.execute(
        """
        UPDATE campaigns
        SET active_pov_actor_id = ?,
            pov_replay_mode = ?,
            pov_cut_anchor_turn_id = ?
        WHERE id = ?
        """,
        (clean_target, eff_replay_mode, new_cut_anchor, campaign.id),
    )


def save_campaign_persona_autonomous_profile_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    owner_id: str | None,
    profile: PersonaAutonomousProfile,
    save_to_master: bool = False,
) -> None:
    """Persist completed Autonomous Profile on campaign snapshot, campaign_persona, and optional master persona."""
    if not has_minimum_autonomous_profile(profile):
        raise PersonaAutonomousProfileIncompleteError()

    if owner_id is not None:
        row = conn.execute(
            "SELECT * FROM campaigns WHERE id = ? AND owner_id = ?",
            (campaign_id, owner_id),
        ).fetchone()
    else:
        row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
    if row is None:
        raise KeyError(f"Campaign '{campaign_id}' not found")

    persona_char_id = (
        row["persona_character_id"] if "persona_character_id" in row.keys() else None
    )
    if not persona_char_id:
        raise DomainBadRequestError(
            "Character-start campaigns have no bound player Persona to configure."
        )

    eff_owner = (
        str(row["owner_id"])
        if "owner_id" in row.keys() and row["owner_id"]
        else "default_user"
    )
    snapshot: PersonaRecord | None = None
    if "persona_snapshot_json" in row.keys() and row["persona_snapshot_json"]:
        try:
            snapshot = PersonaRecord.model_validate_json(row["persona_snapshot_json"])
        except Exception:
            snapshot = None
    if snapshot is None:
        snapshot = get_default_persona(owner_id=eff_owner)

    updated_snapshot = snapshot.model_copy(update={"autonomous_profile": profile})
    conn.execute(
        "UPDATE campaigns SET persona_snapshot_json = ? WHERE id = ?",
        (updated_snapshot.model_dump_json(), campaign_id),
    )
    conn.execute(
        """
        UPDATE characters
        SET core_persona = ?,
            communication_style_json = ?,
            personality_traits_json = ?,
            moral_code_json = ?,
            quirks_flaws_json = ?,
            baseline_psyche_json = ?
        WHERE id = ? AND character_scope = 'campaign_persona'
        """,
        (
            profile.core_persona,
            json.dumps(profile.communication_style),
            json.dumps(profile.personality_traits),
            json.dumps(profile.moral_code),
            json.dumps(profile.quirks_flaws),
            profile.baseline_psyche.model_dump_json(),
            persona_char_id,
        ),
    )
    delete_pov_handover_cache_for_actor_conn(conn, campaign_id, str(persona_char_id))

    persona_id = str(row["persona_id"] or "") if "persona_id" in row.keys() else ""
    if save_to_master and persona_id and not is_default_persona_id(persona_id):
        if owner_id is not None:
            conn.execute(
                """
                UPDATE personas
                SET autonomous_profile_json = ?, updated_at = ?
                WHERE id = ? AND owner_id = ?
                """,
                (profile.model_dump_json(), utc_now_iso(), persona_id, owner_id),
            )
        else:
            conn.execute(
                """
                UPDATE personas
                SET autonomous_profile_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (profile.model_dump_json(), utc_now_iso(), persona_id),
            )


def set_campaign_pov_replay_mode_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    replay_mode: PovReplayMode,
    cut_anchor_turn_id: str | None = None,
    owner_id: str | None = None,
) -> None:
    """Validate and update `pov_replay_mode` ('cut' | 'replay') and `pov_cut_anchor_turn_id`."""
    if replay_mode not in ("cut", "replay"):
        raise DomainBadRequestError("pov_replay_mode must be 'cut' or 'replay'.")
    if owner_id is not None:
        row = conn.execute(
            "SELECT id, active_leaf_turn_id, pov_cut_anchor_turn_id FROM campaigns WHERE id = ? AND owner_id = ?",
            (campaign_id, owner_id),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT id, active_leaf_turn_id, pov_cut_anchor_turn_id FROM campaigns WHERE id = ?",
            (campaign_id,),
        ).fetchone()
    if not row:
        raise KeyError(f"Campaign '{campaign_id}' not found")
    if replay_mode == "replay":
        eff_anchor = None
    else:
        eff_anchor = (
            cut_anchor_turn_id
            if cut_anchor_turn_id is not None
            else (row["pov_cut_anchor_turn_id"] or row["active_leaf_turn_id"])
        )
        if eff_anchor is not None:
            t_row = conn.execute(
                "SELECT id FROM turn_nodes WHERE id = ? AND campaign_id = ?",
                (eff_anchor, campaign_id),
            ).fetchone()
            if not t_row:
                raise DomainBadRequestError(
                    f"Cut anchor turn '{eff_anchor}' does not belong to campaign '{campaign_id}'."
                )
    conn.execute(
        "UPDATE campaigns SET pov_replay_mode = ?, pov_cut_anchor_turn_id = ? WHERE id = ?",
        (replay_mode, eff_anchor, campaign_id),
    )
