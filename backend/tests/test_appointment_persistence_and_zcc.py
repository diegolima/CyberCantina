"""Phase 4 persistence, D2/D3 API contracts, curation, and .zcc round-trip tests."""

from __future__ import annotations

from collections.abc import Callable
import io
import json
import sqlite3
from typing import Any
import zipfile

from fastapi.testclient import TestClient

from app.db.repository import CantinaRepository
from app.schemas.character import CognitionBlock
from app.schemas.party import MovementPlan
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import PostTurnStateDelta, PreTurnAnalysis
from app.schemas.world import (
    LocationEdgeDraft,
    LocationNodeDraft,
    WorldGlobalRules,
)
from tests.factories import seed_character, seed_world


def _setup_world_and_campaign(
    repo: CantinaRepository,
    user_id: str,
) -> dict[str, Any]:
    persona = repo.create_persona(PersonaCreatePayload(name="Runner"), user_id)
    w = seed_world(
        repo,
        owner_id=user_id,
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Hub",
                summary="Main hub",
                description="Hub.",
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="plaza",
                name="Plaza",
                summary="Public plaza",
                description="Plaza.",
                is_character_starting_location=True,
            ),
            LocationNodeDraft(
                key="vault",
                name="Secret Vault",
                summary="Hidden bunker",
                description="Vault.",
                is_character_starting_location=True,
            ),
        ],
        edges=[
            LocationEdgeDraft(from_key="hub", to_key="plaza", direction_label="E", distance_meters=700),
            LocationEdgeDraft(from_key="plaza", to_key="hub", direction_label="W", distance_meters=700),
            LocationEdgeDraft(from_key="hub", to_key="vault", direction_label="D", distance_meters=700, is_secret=True),
            LocationEdgeDraft(from_key="vault", to_key="hub", direction_label="U", distance_meters=700, is_secret=True),
        ],
        global_rules=WorldGlobalRules(
            genre="Cyberpunk",
            tone="Noir",
            setting_overview="Rain",
            tech_or_magic_rules="Tech",
            starting_timestamp="2084-06-15 08:00",
        ),
    )
    c1 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Mira")
    c2 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Rook")
    c3 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Vex")
    camp = repo.create_campaign(
        name="Appt Persistence Camp",
        world_id=w.id,
        character_id=c1.id,
        character_ids=[c1.id, c2.id, c3.id],
        persona_id=persona.id,
        owner_id=user_id,
    )
    return {
        "world": w,
        "hub_id": w.locations[0].id,
        "plaza_id": w.locations[1].id,
        "vault_id": w.locations[2].id,
        "persona": persona,
        "c1": c1,
        "c2": c2,
        "c3": c3,
        "campaign": camp,
    }


def _history_row(
    *,
    appt_id: str,
    owner_id: str,
    location_id: str,
    outcome: str = "completed",
    outcome_subtype: str = "scheduled_end",
    attended_keys: list[str] | None = None,
    no_show_keys: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "unit_kind": "solo",
        "unit_id": owner_id,
        "appointment_id": appt_id,
        "group_id": f"grp_{appt_id}",
        "outcome": outcome,
        "outcome_subtype": outcome_subtype,
        "location_id": location_id,
        "scheduled_arrival_at": "2084-06-15 10:00",
        "terminal_at": "2084-06-15 10:30",
        "started_at": "2084-06-15 10:00" if outcome == "completed" else None,
        "appointment_json": {
            "id": appt_id,
            "scheduled_arrival_at": "2084-06-15 10:00",
            "location_id": location_id,
            "label": "Dock Handoff",
        },
        "attended_keys_json": attended_keys or [],
        "no_show_keys_json": no_show_keys or [],
    }


def test_m0008_appointment_history_idempotent(
    api_env: tuple[TestClient, CantinaRepository, Any],
) -> None:
    _, repo, _ = api_env
    repo.init_db()
    repo.init_db()

    with sqlite3.connect(repo.db_path) as conn:
        cols = {
            row[1]
            for row in conn.execute("PRAGMA table_info(campaign_appointment_history)").fetchall()
        }
        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='campaign_appointment_history'"
            ).fetchall()
        }

    assert {
        "id",
        "campaign_id",
        "created_at_turn_id",
        "unit_kind",
        "unit_id",
        "appointment_id",
        "group_id",
        "outcome",
        "outcome_subtype",
        "location_id",
        "scheduled_arrival_at",
        "terminal_at",
        "started_at",
        "appointment_json",
        "attended_keys_json",
        "no_show_keys_json",
        "created_at",
    } <= cols
    assert "idx_appt_history_campaign_turn" in indexes


def test_appointment_history_atomic_upsert_branch_filter_rollback_and_subtree_delete(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    _, repo, _ = api_env
    _, user_id, _ = api_user_factory("hist_owner")
    ctx = _setup_world_and_campaign(repo, user_id)
    camp = ctx["campaign"]
    c1, c2, c3 = ctx["c1"], ctx["c2"], ctx["c3"]
    plaza_id = ctx["plaza_id"]

    root_turn_id = camp.active_leaf_turn_id
    assert root_turn_id is not None

    root_bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert root_bundle is not None

    t1 = repo.save_turn_node(
        turn_id="turn_branch_a",
        campaign_id=camp.id,
        parent_turn_id=root_turn_id,
        depth_index=1,
        user_message="Head to plaza",
        actor_id=c1.id,
        raw_prose="Branch A turn.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=root_bundle.current_world_snapshot,
        character_state=root_bundle.character_states[c1.id],
        recalled_items=[],
        extra_character_states=[
            root_bundle.character_states[c2.id],
            root_bundle.character_states[c3.id],
        ],
    )
    t2 = repo.save_turn_node(
        turn_id="turn_branch_b",
        campaign_id=camp.id,
        parent_turn_id=root_turn_id,
        depth_index=1,
        user_message="Stay at hub",
        actor_id=c1.id,
        raw_prose="Branch B turn.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=root_bundle.current_world_snapshot,
        character_state=root_bundle.character_states[c1.id],
        recalled_items=[],
        extra_character_states=[
            root_bundle.character_states[c2.id],
            root_bundle.character_states[c3.id],
        ],
    )

    repo.update_turn_post_clerk(
        turn_id=t1.id,
        post_turn=PostTurnStateDelta(),
        updated_world_snapshot=root_bundle.current_world_snapshot,
        updated_character_state=root_bundle.character_states[c1.id],
        extra_character_states=[
            root_bundle.character_states[c2.id],
            root_bundle.character_states[c3.id],
        ],
        appointment_history_rows=[
            _history_row(
                appt_id="a_branch_1",
                owner_id=c1.id,
                location_id=plaza_id,
                attended_keys=[f"character:{c2.id}"],
            )
        ],
    )
    # Upsert same (campaign, turn, unit, appt) updates cleanly via deterministic ID
    repo.update_turn_post_clerk(
        turn_id=t1.id,
        post_turn=PostTurnStateDelta(),
        updated_world_snapshot=root_bundle.current_world_snapshot,
        updated_character_state=root_bundle.character_states[c1.id],
        extra_character_states=[
            root_bundle.character_states[c2.id],
            root_bundle.character_states[c3.id],
        ],
        appointment_history_rows=[
            _history_row(
                appt_id="a_branch_1",
                owner_id=c1.id,
                location_id=plaza_id,
                outcome="completed",
                outcome_subtype="scheduled_end",
                attended_keys=[],
                no_show_keys=[f"character:{c2.id}"],
            )
        ],
    )
    repo.update_turn_post_clerk(
        turn_id=t2.id,
        post_turn=PostTurnStateDelta(),
        updated_world_snapshot=root_bundle.current_world_snapshot,
        updated_character_state=root_bundle.character_states[c1.id],
        extra_character_states=[
            root_bundle.character_states[c2.id],
            root_bundle.character_states[c3.id],
        ],
        appointment_history_rows=[
            _history_row(
                appt_id="a_branch_2",
                owner_id=c1.id,
                location_id=plaza_id,
                outcome="missed",
                outcome_subtype="missed_no_arrival",
            )
        ],
    )

    branch_a = repo.list_campaign_appointment_history(camp.id, branch_turn_ids={t1.id})
    assert len(branch_a) == 1
    assert branch_a[0]["appointment_id"] == "a_branch_1"
    assert branch_a[0]["outcome_subtype"] == "scheduled_end"

    all_rows = repo.list_campaign_appointment_history(camp.id)
    assert {r["appointment_id"] for r in all_rows} == {"a_branch_1", "a_branch_2"}

    # Subtree delete of sibling branch t2 drops only a_branch_2
    repo.delete_turn_subtree(camp.id, t2.id)
    remaining_after_sub = repo.list_campaign_appointment_history(camp.id)
    assert [r["appointment_id"] for r in remaining_after_sub] == ["a_branch_1"]

    # Deleting leaf turn t1 removes its history row
    repo.checkout_turn_branch(camp.id, t1.id)
    repo.delete_last_turn(camp.id, t1.id)
    assert repo.list_campaign_appointment_history(camp.id) == []


def test_d2_d3_mirror_secret_forged_and_standalone_end_endpoints(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("d2d3_owner")
    ctx = _setup_world_and_campaign(repo, user_id)
    camp = ctx["campaign"]
    c1, c2, c3 = ctx["c1"], ctx["c2"], ctx["c3"]
    hub_id, plaza_id, vault_id = ctx["hub_id"], ctx["plaza_id"], ctx["vault_id"]

    # Create an NPC-only party containing c2 and c3
    party_res = client.post(
        f"/api/campaigns/{camp.id}/parties",
        headers=headers,
        json={"name": "Dock Crew", "member_ids": [c2.id, c3.id]},
    )
    assert party_res.status_code == 200
    party_id = next(p["id"] for p in party_res.json()["current_world_snapshot"]["parties"] if p["name"] == "Dock Crew")

    # 1. Forged runtime fields are stripped on pending creation; mirror_to_attendees=True mirrors to party with fallback_member_ids
    res_create = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "mirror_to_attendees": True,
            "appointments": [
                {
                    "id": "a_party",
                    "scheduled_arrival_at": "2084-06-15 11:00",
                    "location_id": plaza_id,
                    "label": "Briefing",
                    "meeting_with": [{"kind": "party", "id": party_id}],
                    "status": "ongoing",
                    "arrived_at": "2084-06-15 10:55",
                    "started_at": "2084-06-15 10:59",
                    "end_requested_at": "2084-06-15 10:59",
                    "end_request_reason": "manual_end",
                }
            ],
        },
    )
    assert res_create.status_code == 200
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert bundle is not None
    mira_appt = bundle.character_states[c1.id].movement_plan.appointments[0]  # type: ignore[union-attr]
    assert mira_appt.status == "pending"
    assert mira_appt.arrived_at is None
    assert mira_appt.started_at is None
    assert mira_appt.end_requested_at is None
    assert mira_appt.end_request_reason is None
    assert mira_appt.group_id is not None
    assert set(mira_appt.meeting_with[0].fallback_member_ids) == {c2.id, c3.id}

    dock_party = next(p for p in bundle.current_world_snapshot.parties if p.id == party_id)
    assert dock_party.movement_plan is not None
    assert len(dock_party.movement_plan.appointments) == 1
    mirrored = dock_party.movement_plan.appointments[0]
    assert mirrored.group_id == mira_appt.group_id
    assert [a.id for a in mirrored.meeting_with] == [c1.id]

    # Disband party so c2 is solo again for solo mirror/D3/D2 tests
    disband_res = client.delete(
        f"/api/campaigns/{camp.id}/parties/{party_id}",
        headers=headers,
    )
    assert disband_res.status_code == 200

    # Clear pending a_party on c1
    res_clear = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={"clear_appointments": True},
    )
    assert res_clear.status_code == 200

    # 2. Exact curated 400 validation errors (no raw str(exc) leaks)
    bad_self = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "appointments": [
                {
                    "id": "a_self",
                    "scheduled_arrival_at": "2084-06-15 12:00",
                    "location_id": plaza_id,
                    "meeting_with": [{"kind": "character", "id": c1.id}],
                }
            ],
        },
    )
    assert bad_self.status_code == 400
    assert bad_self.json()["detail"] == "An appointment cannot list its own owner in meeting_with."

    bad_unknown = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "appointments": [
                {
                    "id": "a_unk",
                    "scheduled_arrival_at": "2084-06-15 12:00",
                    "location_id": plaza_id,
                    "meeting_with": [{"kind": "character", "id": "char_does_not_exist"}],
                }
            ],
        },
    )
    assert bad_unknown.status_code == 400
    assert bad_unknown.json()["detail"] == "Selected appointment attendee does not exist in this campaign."

    # Clamping: sending grace > linger clamps cleanly to linger instead of throwing 500
    clamped_grace = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "appointments": [
                {
                    "id": "a_grace",
                    "scheduled_arrival_at": "2084-06-15 12:00",
                    "location_id": plaza_id,
                    "linger_minutes": 15,
                    "grace_minutes": 45,
                }
            ],
        },
    )
    assert clamped_grace.status_code == 200
    b_clamp = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b_clamp is not None
    assert b_clamp.character_states[c1.id].movement_plan.appointments[0].grace_minutes == 15  # type: ignore[union-attr]
    client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={"clear_appointments": True},
    )

    missing_end = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={"end_appointment_id": "no_such_appt"},
    )
    assert missing_end.status_code == 400
    assert missing_end.json()["detail"] == "Appointment not found on this schedule."

    bad_overlap = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "appointments": [
                {"id": "a1", "scheduled_arrival_at": "2084-06-15 12:00", "location_id": plaza_id, "linger_minutes": 60},
                {"id": "a2", "scheduled_arrival_at": "2084-06-15 12:30", "location_id": plaza_id, "linger_minutes": 30},
            ],
        },
    )
    assert bad_overlap.status_code == 400
    assert bad_overlap.json()["detail"] == "Appointment windows cannot overlap on the same schedule."

    # 3. Mirror overlap rejection rolls back atomically (c1 stays empty!)
    assert (
        client.patch(
            f"/api/campaigns/{camp.id}/characters/{c2.id}/movement-plan",
            headers=headers,
            json={
                "mode": "routine",
                "mirror_to_attendees": False,
                "appointments": [
                    {
                        "id": "rook_busy",
                        "scheduled_arrival_at": "2084-06-15 15:00",
                        "location_id": hub_id,
                        "linger_minutes": 60,
                    }
                ],
            },
        ).status_code
        == 200
    )
    res_mirror_overlap = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "mirror_to_attendees": True,
            "appointments": [
                {
                    "id": "mira_meet_rook",
                    "scheduled_arrival_at": "2084-06-15 15:20",
                    "location_id": plaza_id,
                    "meeting_with": [{"kind": "character", "id": c2.id}],
                }
            ],
        },
    )
    assert res_mirror_overlap.status_code == 400
    assert res_mirror_overlap.json()["detail"] == "Appointment overlaps with Rook's existing schedule."
    bundle_after_fail = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert bundle_after_fail is not None
    c1_appts = (
        bundle_after_fail.character_states[c1.id].movement_plan.appointments
        if bundle_after_fail.character_states[c1.id].movement_plan
        else []
    )
    assert c1_appts == []

    # 4. GM Mode sets a secret-venue appointment with Rook, then Player-Mode edit preserves it without leaking/mirroring it
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": True})
    res_secret = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "mirror_to_attendees": False,
            "appointments": [
                {
                    "id": "a_secret",
                    "scheduled_arrival_at": "2084-06-15 18:00",
                    "location_id": vault_id,
                    "meeting_with": [{"kind": "character", "id": c2.id}],
                }
            ],
        },
    )
    assert res_secret.status_code == 200
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": False})
    masked_state = client.get(f"/api/campaigns/{camp.id}/state", headers=headers)
    assert masked_state.status_code == 200
    masked_sec = masked_state.json()["character_states"][c1.id]["movement_plan"]["appointments"][0]
    assert masked_sec["meeting_with"] == []
    assert masked_sec["meeting_with_hidden"] is True

    # Submitting a Player-Mode PATCH adding a public appointment preserves a_secret and does not mirror a_secret to Rook
    res_pub = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "mirror_to_attendees": True,
            "appointments": [{"id": "a_pub", "scheduled_arrival_at": "2084-06-15 11:00", "location_id": plaza_id}],
        },
    )
    assert res_pub.status_code == 200
    b_secret = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b_secret is not None
    assert {a.id for a in b_secret.character_states[c1.id].movement_plan.appointments} == {"a_pub", "a_secret"}  # type: ignore[union-attr]
    rook_appts = b_secret.character_states[c2.id].movement_plan.appointments  # type: ignore[union-attr]
    assert [a.id for a in rook_appts] == ["rook_busy"]

    # Clear c1 & c2 for D2 ongoing + group end tests
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": True})
    client.patch(f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan", headers=headers, json={"clear_appointments": True})
    client.patch(f"/api/campaigns/{camp.id}/characters/{c2.id}/movement-plan", headers=headers, json={"clear_appointments": True})

    # 5. Create mirrored appointment, simulate ongoing in DB, verify D2 locks, route_override, delete->manual_end, & standalone end
    res_mirrored = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "mirror_to_attendees": True,
            "appointments": [
                {
                    "id": "a_live",
                    "scheduled_arrival_at": "2084-06-15 08:00",
                    "location_id": plaza_id,
                    "linger_minutes": 45,
                    "grace_minutes": 15,
                    "label": "Live Deal",
                    "meeting_with": [{"kind": "character", "id": c2.id}],
                }
            ],
        },
    )
    assert res_mirrored.status_code == 200

    b_live = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b_live is not None
    leaf_id = repo.get_campaign(camp.id, owner_id=user_id).active_leaf_turn_id  # type: ignore[union-attr]
    assert leaf_id is not None
    for cid_live in (c1.id, c2.id):
        st = b_live.character_states[cid_live]
        assert st.movement_plan is not None
        updated_appts = [
            a.model_copy(update={"status": "ongoing", "arrived_at": "2084-06-15 08:00"})
            for a in st.movement_plan.appointments
        ]
        st.movement_plan = st.movement_plan.model_copy(update={"appointments": updated_appts})
    repo.update_turn_post_clerk(
        turn_id=leaf_id,
        post_turn=PostTurnStateDelta(),
        updated_world_snapshot=b_live.current_world_snapshot,
        updated_character_state=b_live.character_states[c1.id],
        extra_character_states=[b_live.character_states[c2.id], b_live.character_states[c3.id]],
    )

    locked_res = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "appointments": [
                {
                    "id": "a_live",
                    "scheduled_arrival_at": "2084-06-15 08:05",
                    "location_id": plaza_id,
                    "linger_minutes": 45,
                    "grace_minutes": 15,
                    "meeting_with": [{"kind": "character", "id": c2.id}],
                }
            ],
        },
    )
    assert locked_res.status_code == 400
    assert (
        locked_res.json()["detail"]
        == "Cannot change time, location, duration, grace period, or attendees of an ongoing appointment."
    )

    # Forged meeting_with_hidden=True or location_id="__secret__" on non-secret ongoing appt still hits D2 lock (400)
    forged_lock_res = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "appointments": [
                {
                    "id": "a_live",
                    "scheduled_arrival_at": "2084-06-15 08:00",
                    "location_id": "__secret__",
                    "linger_minutes": 45,
                    "grace_minutes": 15,
                    "meeting_with": [],
                    "meeting_with_hidden": True,
                }
            ],
        },
    )
    assert forged_lock_res.status_code == 400
    assert (
        forged_lock_res.json()["detail"]
        == "Cannot change time, location, duration, grace period, or attendees of an ongoing appointment."
    )

    c1_other_loc = hub_id if b_live.character_states[c1.id].current_location_id != hub_id else plaza_id
    route_edit_res = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "route_stops": [{"location_id": c1_other_loc}],
            "appointments": [
                {
                    "id": "a_live",
                    "scheduled_arrival_at": "2084-06-15 08:00",
                    "location_id": plaza_id,
                    "linger_minutes": 45,
                    "grace_minutes": 15,
                    "label": "Renamed Deal",
                    "meeting_with": [{"kind": "character", "id": c2.id}],
                }
            ],
        },
    )
    assert route_edit_res.status_code == 200
    b_ro = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b_ro is not None
    c1_live = b_ro.character_states[c1.id].movement_plan.appointments[0]  # type: ignore[union-attr]
    assert c1_live.label == "Renamed Deal"
    assert c1_live.end_request_reason == "route_override"
    assert c1_live.end_requested_at == "2084-06-15 08:00"

    # Clear route_override flags in DB so standalone end & delete->manual_end can be tested cleanly
    for cid_reset in (c1.id, c2.id):
        st_r = b_ro.character_states[cid_reset]
        assert st_r.movement_plan is not None
        st_r.movement_plan = st_r.movement_plan.model_copy(
            update={
                "appointments": [
                    a.model_copy(update={"end_requested_at": None, "end_request_reason": None})
                    for a in st_r.movement_plan.appointments
                ]
            }
        )
    repo.update_turn_post_clerk(
        turn_id=leaf_id,
        post_turn=PostTurnStateDelta(),
        updated_world_snapshot=b_ro.current_world_snapshot,
        updated_character_state=b_ro.character_states[c1.id],
        extra_character_states=[b_ro.character_states[c2.id], b_ro.character_states[c3.id]],
    )

    end_res = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={"end_appointment_id": "a_live"},
    )
    assert end_res.status_code == 200
    b_ended = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b_ended is not None
    for cid_check in (c1.id, c2.id):
        ap = b_ended.character_states[cid_check].movement_plan.appointments[0]  # type: ignore[union-attr]
        assert ap.end_requested_at == "2084-06-15 08:00"
        assert ap.end_request_reason == "manual_end"

    del_res = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "routine_entries": [{"target_time": "16:00", "location_id": hub_id}],
            "appointments": [],
        },
    )
    assert del_res.status_code == 200
    b_del = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b_del is not None
    assert len(b_del.character_states[c1.id].movement_plan.appointments) == 1  # type: ignore[union-attr]
    assert b_del.character_states[c1.id].movement_plan.appointments[0].end_request_reason == "manual_end"  # type: ignore[union-attr]


def test_zcc_roundtrip_remaps_appointment_attendees_and_history(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    client, repo, _ = api_env
    headers_u1, u1_id, _ = api_user_factory("zcc_u1")
    headers_u2, u2_id, _ = api_user_factory("zcc_u2")
    ctx = _setup_world_and_campaign(repo, u1_id)
    camp = ctx["campaign"]
    c1, c2, c3 = ctx["c1"], ctx["c2"], ctx["c3"]
    persona = ctx["persona"]
    hub_id, plaza_id = ctx["hub_id"], ctx["plaza_id"]

    # Create an NPC party (requires 2 members) to ensure kind="party" preserves its ID across import
    party_res = client.post(
        f"/api/campaigns/{camp.id}/parties",
        headers=headers_u1,
        json={"name": "Night Squad", "member_ids": [c2.id, c3.id]},
    )
    assert party_res.status_code == 200
    party_id = next(p["id"] for p in party_res.json()["current_world_snapshot"]["parties"] if p["name"] == "Night Squad")

    b_init = repo.get_campaign_state_bundle(camp.id, owner_id=u1_id)
    assert b_init is not None
    route_stop_loc = hub_id if b_init.character_states[c1.id].current_location_id != hub_id else plaza_id

    # Patch c1 with pending appointment referencing player + char + party + route
    plan_res = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers_u1,
        json={
            "mode": "routine",
            "mirror_to_attendees": False,
            "route_stops": [{"location_id": route_stop_loc}],
            "appointments": [
                {
                    "id": "a_zcc",
                    "scheduled_arrival_at": "2084-06-15 12:00",
                    "location_id": plaza_id,
                    "meeting_with": [
                        {"kind": "character", "id": c2.id},
                        {"kind": "player"},
                        {"kind": "party", "id": party_id},
                    ],
                }
            ],
        },
    )
    assert plan_res.status_code == 200, plan_res.text

    # Stamp a route suspension pointer + populate history row on active leaf turn
    b = repo.get_campaign_state_bundle(camp.id, owner_id=u1_id)
    assert b is not None
    leaf_id = repo.get_campaign(camp.id, owner_id=u1_id).active_leaf_turn_id  # type: ignore[union-attr]
    assert leaf_id is not None
    c1_state = b.character_states[c1.id]
    assert c1_state.movement_plan is not None
    c1_state.movement_plan = c1_state.movement_plan.model_copy(
        update={
            "appointments": [
                a.model_copy(
                    update={
                        "status": "ongoing",
                        "arrived_at": "2084-06-15 11:55",
                        "started_at": "2084-06-15 11:55",
                    }
                )
                for a in c1_state.movement_plan.appointments
            ],
            "route_suspended_by_appointment_id": "a_zcc",
        }
    )
    repo.update_turn_post_clerk(
        turn_id=leaf_id,
        post_turn=PostTurnStateDelta(),
        updated_world_snapshot=b.current_world_snapshot,
        updated_character_state=b.character_states[c1.id],
        extra_character_states=[b.character_states[c2.id], b.character_states[c3.id]],
        appointment_history_rows=[
            _history_row(
                appt_id="a_past",
                owner_id=c1.id,
                location_id=plaza_id,
                outcome="completed",
                outcome_subtype="completed_partial",
                attended_keys=[f"character:{c2.id}", f"party:{party_id}"],
                no_show_keys=["player"],
            )
        ],
    )

    exp_res = client.post(
        f"/api/export/campaign/{camp.id}",
        headers=headers_u1,
        json={"timeline_scope": "full", "strip_bookmark_comments": False},
    )
    assert exp_res.status_code == 200
    zcc_bytes = exp_res.content
    with zipfile.ZipFile(io.BytesIO(zcc_bytes), "r") as zf:
        camps_raw = json.loads(zf.read("campaigns.json"))
        assert len(camps_raw[0]["campaign_appointment_history"]) == 1

    ins_res = client.post(
        "/api/import/inspect",
        headers=headers_u2,
        files={"file": ("appt_camp.zcc", zcc_bytes, "application/octet-stream")},
    )
    assert ins_res.status_code == 200
    staged_token = ins_res.json()["staged_token"]
    commit_res = client.post(
        "/api/import/commit",
        headers=headers_u2,
        json={"staged_token": staged_token, "import_campaign_assets_as_standalone": False},
    )
    assert commit_res.status_code == 200

    u2_camps = repo.list_campaigns(owner_id=u2_id)
    assert len(u2_camps) == 1
    imported_camp = u2_camps[0]
    assert imported_camp.id != camp.id
    imp_bundle = repo.get_campaign_state_bundle(imported_camp.id, owner_id=u2_id)
    assert imp_bundle is not None

    imp_c1_id = next(
        cid for cid, cs in imp_bundle.character_states.items()
        if cs.movement_plan and cs.movement_plan.appointments
    )
    imp_persona_id = imported_camp.persona_id
    assert imp_c1_id != c1.id
    assert imp_persona_id != persona.id

    imp_plan: MovementPlan | None = imp_bundle.character_states[imp_c1_id].movement_plan
    assert imp_plan is not None
    assert imp_plan.route_suspended_by_appointment_id == "a_zcc"
    imp_appt = imp_plan.appointments[0]
    assert imp_appt.location_id != plaza_id
    att_map = {a.kind: a for a in imp_appt.meeting_with}
    imp_c2_id = att_map["character"].id
    assert imp_c2_id != c2.id
    assert imp_c2_id in imp_bundle.character_states
    assert att_map["player"].id == "user"
    assert att_map["party"].id == party_id
    assert imp_c2_id in att_map["party"].fallback_member_ids

    imp_hist = repo.list_campaign_appointment_history(imported_camp.id)
    assert len(imp_hist) == 1
    row = imp_hist[0]
    assert row["unit_id"] == imp_c1_id
    assert row["location_id"] == imp_appt.location_id
    assert row["created_at_turn_id"] == imported_camp.active_leaf_turn_id
    assert set(json.loads(row["attended_keys_json"])) == {
        f"character:{imp_c2_id}",
        f"party:{party_id}",
    }
    assert json.loads(row["no_show_keys_json"]) == ["player"]


def test_pending_arrival_reset_party_member_mirror_pause_and_zcc_gm_proposal_remap(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    """Cover Fix 3 (pending arrived_at reset), Fix 5 (paused solo mirror), and Fix 6 (GM proposal attendee remap)."""
    from app.schemas.gm import GmMovementPlanProposalDraft, GmMovementProposal
    from app.schemas.party import AppointmentAttendee, AppointmentEntry

    client, repo, _ = api_env
    headers_u1, u1_id, _ = api_user_factory("zcc_gm_u1")
    headers_u2, u2_id, _ = api_user_factory("zcc_gm_u2")
    ctx = _setup_world_and_campaign(repo, u1_id)
    camp = ctx["campaign"]
    c1, c2, c3 = ctx["c1"], ctx["c2"], ctx["c3"]
    hub_id, plaza_id = ctx["hub_id"], ctx["plaza_id"]

    # Create NPC party [c2, c3] while c2 has no personal movement_plan yet
    party_res = client.post(
        f"/api/campaigns/{camp.id}/parties",
        headers=headers_u1,
        json={"name": "Dock Pair", "member_ids": [c2.id, c3.id]},
    )
    assert party_res.status_code == 200
    party_id = next(p["id"] for p in party_res.json()["current_world_snapshot"]["parties"] if p["name"] == "Dock Pair")

    # 1. c1 mirrors a pending appointment onto party member c2 -> c2 gets personal plan paused_in_npc_party
    assert (
        client.patch(
            f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
            headers=headers_u1,
            json={
                "mode": "routine",
                "mirror_to_attendees": True,
                "appointments": [
                    {
                        "id": "a_pause_test",
                        "scheduled_arrival_at": "2084-06-15 11:00",
                        "location_id": plaza_id,
                        "meeting_with": [{"kind": "character", "id": c2.id}],
                    }
                ],
            },
        ).status_code
        == 200
    )
    b1 = repo.get_campaign_state_bundle(camp.id, owner_id=u1_id)
    assert b1 is not None
    c2_plan = b1.character_states[c2.id].movement_plan
    assert c2_plan is not None
    assert c2_plan.status == "paused_in_npc_party"

    # Stamp arrived_at on both c1 and c2 pending entries, then reschedule time -> both lose stale arrived_at
    leaf_id = repo.get_campaign(camp.id, owner_id=u1_id).active_leaf_turn_id  # type: ignore[union-attr]
    assert leaf_id is not None
    for cid_st in (c1.id, c2.id):
        st = b1.character_states[cid_st]
        assert st.movement_plan is not None
        st.movement_plan = st.movement_plan.model_copy(
            update={
                "appointments": [
                    a.model_copy(update={"arrived_at": "2084-06-15 10:55"})
                    for a in st.movement_plan.appointments
                ]
            }
        )
    repo.update_turn_post_clerk(
        turn_id=leaf_id, post_turn=PostTurnStateDelta(), updated_world_snapshot=b1.current_world_snapshot,
        updated_character_state=b1.character_states[c1.id], extra_character_states=[b1.character_states[c2.id], b1.character_states[c3.id]],
    )
    assert (
        client.patch(
            f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
            headers=headers_u1,
            json={
                "mode": "routine",
                "mirror_to_attendees": True,
                "appointments": [
                    {
                        "id": "a_pause_test",
                        "scheduled_arrival_at": "2084-06-15 13:00",
                        "location_id": plaza_id,
                        "meeting_with": [{"kind": "character", "id": c2.id}],
                    }
                ],
            },
        ).status_code
        == 200
    )
    b2 = repo.get_campaign_state_bundle(camp.id, owner_id=u1_id)
    assert b2 is not None
    assert b2.character_states[c1.id].movement_plan.appointments[0].arrived_at is None  # type: ignore[union-attr]
    assert b2.character_states[c2.id].movement_plan.appointments[0].arrived_at is None  # type: ignore[union-attr]

    # 2. Seed GM movement proposal with mixed meeting_with inside gm_chat_messages, export & import .zcc
    gm_prop = GmMovementProposal(
        id="mprop_zcc_mw",
        status="pending",
        draft=GmMovementPlanProposalDraft(
            unit_kind="character",
            unit_id=c1.id,
            unit_name="Mira",
            action="set",
            mode="routine",
            appointments=[
                AppointmentEntry(
                    id="a_gm_zcc",
                    scheduled_arrival_at="2084-06-15 16:00",
                    location_id=hub_id,
                    meeting_with=[
                        AppointmentAttendee(kind="character", id=c2.id),
                        AppointmentAttendee(kind="party", id=party_id, fallback_member_ids=[c2.id, c3.id]),
                        AppointmentAttendee(kind="player"),
                    ],
                )
            ],
        ),
    )
    repo.append_gm_message_pair(
        camp.id, leaf_id, "Meet squad", [], "Proposal ready.", [], assistant_movement_proposals=[gm_prop]
    )

    exp_res = client.post(
        f"/api/export/campaign/{camp.id}", headers=headers_u1, json={"timeline_scope": "full", "strip_bookmark_comments": False, "include_gm_chat": True}
    )
    assert exp_res.status_code == 200
    ins_res = client.post(
        "/api/import/inspect", headers=headers_u2, files={"file": ("gm_prop.zcc", exp_res.content, "application/octet-stream")}
    )
    assert ins_res.status_code == 200
    commit_res = client.post(
        "/api/import/commit", headers=headers_u2, json={"staged_token": ins_res.json()["staged_token"], "import_campaign_assets_as_standalone": False}
    )
    assert commit_res.status_code == 200

    imp_camp = repo.list_campaigns(owner_id=u2_id)[0]
    imp_bundle = repo.get_campaign_state_bundle(imp_camp.id, owner_id=u2_id)
    assert imp_bundle is not None
    imp_msgs = repo.list_gm_messages_for_branch(imp_camp.id, [t.id for t in imp_bundle.active_branch_turns])
    imp_gm_prop = next(m.movement_proposals[0] for m in imp_msgs if m.movement_proposals)
    imp_mw_by_kind = {a.kind: a for a in imp_gm_prop.draft.appointments[0].meeting_with}
    assert imp_mw_by_kind["character"].id != c2.id
    assert imp_mw_by_kind["character"].id in imp_bundle.character_states
    assert imp_mw_by_kind["party"].id == party_id
    assert imp_mw_by_kind["character"].id in imp_mw_by_kind["party"].fallback_member_ids
    assert imp_mw_by_kind["player"].id == "user"
