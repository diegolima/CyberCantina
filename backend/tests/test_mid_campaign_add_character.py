"""Comprehensive tests for Mid-Campaign Character Addition, Branch Isolation, Undo, and Epistemic Hardening."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db.repos.campaigns import compute_continuous_stay_start
from app.db.repository import CantinaRepository
from app.engine.clerk.episodic import compute_episodic_chunk_witnesses
from app.engine.cognition.heuristics import select_cognition_recalled_items
from app.engine.phase2_context import (
    append_pending_join_arrival_cues,
    assemble_four_zone_messages,
    build_cognition_recent_turns_tail,
    build_cognition_witnessed_synopsis_strip,
    did_character_witness_chunk,
    did_character_witness_turn,
    elevate_compacted_episode_turns,
    get_character_working_window,
)
from app.engine.phase5_clerk import run_phase5_post_turn_clerk
from app.main import _execute_turn_stream_events
from app.routers.campaign_routes import crud_and_state as crud_routes
from app.schemas.character import (
    CharacterObjective,
    CharacterRecord,
    MemoryShard,
)
from app.schemas.party import MovementPlanSuggestResponse, PartyRecord
from app.schemas.turn import (
    EpisodicChunkRecord,
    PreTurnAnalysis,
    RecalledMemoryItem,
    TurnSubmitRequest,
)
from app.schemas.world import (
    LocationEdgeDraft,
    LocationNodeDraft,
    WorldGlobalRules,
)
from app.services.zcc_campaign_io import (
    extract_campaign_export_bundle,
    ingest_campaigns_atomic,
)
from tests.factories import (
    seed_campaign,
    seed_character,
    seed_user,
    seed_world,
)


def _setup_world_and_chars(
    repo: CantinaRepository,
    owner_id: str,
) -> tuple[str, dict[str, str], CharacterRecord, CharacterRecord, CharacterRecord]:
    """Create a 3-room world (hub -> open_alley; hub -secret-> vault) and 3 characters."""
    world = seed_world(
        repo,
        owner_id=owner_id,
        name="Sector 9 Hub",
        locations=[
            LocationNodeDraft(
                key="bar",
                name="Main Bar",
                summary="Neon dive bar.",
                description="Crowded zinc bar counter.",
                environmental_tags=["bar", "neon"],
                is_starting_location=True,
                is_hub=True,
            ),
            LocationNodeDraft(
                key="alley",
                name="Cargo Alley",
                summary="Rainy back alley.",
                description="Wet ferroconcrete service alley.",
                environmental_tags=["rain", "crates"],
            ),
            LocationNodeDraft(
                key="vault",
                name="Hidden Vault",
                summary="Secret underground bunker.",
                description="Sealed bulkhead chamber behind false wall.",
                environmental_tags=["vault", "secret"],
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="bar",
                to_key="alley",
                direction_label="Back door to Cargo Alley",
                reverse_direction_label="Rear door into Main Bar",
                compass_direction="S",
                reverse_compass_direction="N",
                distance_meters=140,
                is_secret=False,
            ),
            LocationEdgeDraft(
                from_key="bar",
                to_key="vault",
                direction_label="Concealed trapdoor to Hidden Vault",
                reverse_direction_label="Ladder up to Main Bar",
                compass_direction="N",
                reverse_compass_direction="S",
                distance_meters=70,
                is_secret=True,
            ),
        ],
        global_rules=WorldGlobalRules(
            genre="Cyberpunk Noir",
            tone="Grounded.",
            setting_overview="Dock sector.",
            tech_or_magic_rules="Standard cyberware.",
            starting_timestamp="2094-11-14 20:00",
        ),
    )
    loc_by_name = {loc.name: loc.id for loc in world.locations}
    primary = seed_character(repo, owner_id=owner_id, world_id=world.id, name="Yulia")
    recruit = seed_character(repo, owner_id=owner_id, world_id=world.id, name="Soren")
    third = seed_character(repo, owner_id=owner_id, world_id=world.id, name="Kaelen")

    # Give recruit a baseline default objective so we can verify override / explicit clear.
    updated_psyche = recruit.baseline_psyche.model_copy(
        update={
            "default_objective": CharacterObjective(
                summary="Recover encrypted ledger",
                deadline_cue="before midnight lockdown",
            ),
            "default_want": "Find a dockside fixer",
            "default_plan": "Check the bar regulars quietly.",
        }
    )
    conn = repo._connect()
    try:
        conn.execute(
            "UPDATE characters SET baseline_psyche_json = ? WHERE id = ?",
            (updated_psyche.model_dump_json(), recruit.id),
        )
        conn.commit()
    finally:
        conn.close()
    recruit = repo.get_character(recruit.id, owner_id=owner_id)
    return world.id, loc_by_name, primary, recruit, third


async def _run_offline_turn(
    campaign_id: str,
    user_message: str,
    *,
    narrative_mode: str = "standard",
    parent_turn_id: str | None = None,
) -> dict[str, Any]:
    events: list[dict[str, Any]] = []
    async for pkt in _execute_turn_stream_events(
        campaign_id=campaign_id,
        req=TurnSubmitRequest(
            user_message=user_message,
            narrative_mode=narrative_mode,  # type: ignore[arg-type]
            parent_turn_id=parent_turn_id,
        ),
    ):
        events.append(pkt)
    saved = next(ev for ev in events if ev["event"] == "turn_saved")
    return saved["data"]


def test_post_character_status_codes_and_objective_clear_override(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Any,
) -> None:
    """Verify 404/400/409/403/422 responses plus model_fields_set objective clear & fallback."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("mid_add_user")
    world_id, locs, primary, recruit, third = _setup_world_and_chars(repo, user_id)
    camp = seed_campaign(
        repo, owner_id=user_id, world_id=world_id, character_id=primary.id
    )

    # 404 on unknown character or unknown location
    r_bad_char = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={"character_id": "missing_char", "location_id": locs["Main Bar"]},
    )
    assert r_bad_char.status_code == 404

    r_bad_loc = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={"character_id": recruit.id, "location_id": "missing_loc"},
    )
    assert r_bad_loc.status_code == 404

    # 422 when location belongs to a different world owned by same user; 404 for another user's private world
    other_world = seed_world(repo, owner_id=user_id, name="Other User World")
    r_other_world = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={"character_id": recruit.id, "location_id": other_world.locations[0].id},
    )
    assert r_other_world.status_code == 422

    foreign_user = seed_user(repo, username="foreign_oracle_user")
    foreign_world = seed_world(repo, owner_id=foreign_user.id, name="Foreign Private World")
    r_foreign_loc = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={"character_id": recruit.id, "location_id": foreign_world.locations[0].id},
    )
    assert r_foreign_loc.status_code == 404

    # 400 on archived (pending_deletion) character
    conn = repo._connect()
    try:
        conn.execute("UPDATE characters SET pending_deletion = 1 WHERE id = ?", (third.id,))
        conn.commit()
    finally:
        conn.close()
    r_archived = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={"character_id": third.id, "location_id": locs["Main Bar"]},
    )
    assert r_archived.status_code == 400
    conn = repo._connect()
    try:
        conn.execute("UPDATE characters SET pending_deletion = 0 WHERE id = ?", (third.id,))
        conn.commit()
    finally:
        conn.close()

    # 403 in Player Mode (unlock_lore=False) for unreachable secret vault
    r_secret = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={"character_id": recruit.id, "location_id": locs["Hidden Vault"]},
    )
    assert r_secret.status_code == 403

    # 422 on present_for_stay when placed off-screen
    r_bad_stay = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={
            "character_id": recruit.id,
            "location_id": locs["Cargo Alley"],
            "entry_mode": "present_for_stay",
        },
    )
    assert r_bad_stay.status_code == 422

    # 422 on movement_plan when placed in active room
    r_bad_plan_same_room = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={
            "character_id": recruit.id,
            "location_id": locs["Main Bar"],
            "movement_plan": {
                "clear": False,
                "mode": "manual",
                "target_location_ids": [locs["Cargo Alley"]],
            },
        },
    )
    assert r_bad_plan_same_room.status_code == 422

    # 409 when active leaf turn is not finalized (phase5_pending=True in telemetry_json)
    conn = repo._connect()
    try:
        conn.execute(
            "UPDATE turn_nodes SET telemetry_json = ? WHERE id = ?",
            (json.dumps({"phase5_pending": True}), camp.active_leaf_turn_id),
        )
        conn.commit()
    finally:
        conn.close()
    r_unfinalized = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={"character_id": recruit.id, "location_id": locs["Main Bar"]},
    )
    assert r_unfinalized.status_code == 409
    conn = repo._connect()
    try:
        conn.execute(
            "UPDATE turn_nodes SET telemetry_json = ? WHERE id = ?",
            (json.dumps({"phase5_pending": False}), camp.active_leaf_turn_id),
        )
        conn.commit()
    finally:
        conn.close()

    # model_fields_set: explicit arc_objective_summary=None clears default_objective
    r_clear_obj = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={
            "character_id": recruit.id,
            "location_id": locs["Main Bar"],
            "arc_objective_summary": None,
            "active_want": "Custom Want",
            "active_plan": "Custom Plan",
        },
    )
    assert r_clear_obj.status_code == 200
    bundle_clear = r_clear_obj.json()
    rec_state = bundle_clear["character_states"][recruit.id]
    assert rec_state["arc_objective"] is None
    assert rec_state["active_want"] == "Custom Want"
    assert rec_state["active_plan"] == "Custom Plan"
    assert rec_state["join_meta"]["entry_mode"] == "arrived"
    assert rec_state["join_meta"]["arrival_cue_pending"] is True

    # 409 on duplicate add in the same active branch
    r_dup = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={"character_id": recruit.id, "location_id": locs["Main Bar"]},
    )
    assert r_dup.status_code == 409

    # GM Mode (unlock_lore=True) unlocks placement in Hidden Vault + off-screen movement_plan
    r_gm = client.patch(
        f"/api/campaigns/{camp.id}/world-settings",
        headers=headers,
        json={"unlock_lore": True},
    )
    assert r_gm.status_code == 200

    # Omitting arc_objective_summary inherits baseline_psyche or overrides cleanly
    r_third = client.post(
        f"/api/campaigns/{camp.id}/characters",
        headers=headers,
        json={
            "character_id": third.id,
            "location_id": locs["Hidden Vault"],
            "arc_objective_summary": "Hold the vault",
            "arc_objective_deadline": "until relief arrives",
            "movement_plan": {
                "clear": False,
                "mode": "manual",
                "target_location_ids": [locs["Main Bar"]],
                "loop": False,
                "dwell_minutes": 10,
                "unit_speed_modifier": 1.0,
            },
        },
    )
    assert r_third.status_code == 200
    third_state = r_third.json()["character_states"][third.id]
    assert third_state["current_location_id"] == locs["Hidden Vault"]
    assert third_state["arc_objective"]["summary"] == "Hold the vault"
    assert third_state["arc_objective"]["deadline_cue"] == "until relief arrives"
    assert third_state["movement_plan"]["target_location_ids"] == [locs["Main Bar"]]
    assert third_state["join_meta"]["arrival_cue_pending"] is False


def test_delete_leaf_undo_party_reconciliation_and_orphan_cleanup(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Any,
) -> None:
    """Verify DELETE removes leaf-added char, shrinks/disbands parties with solo plan transfer, and prunes orphans."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("undo_user")
    world_id, locs, primary, recruit, third = _setup_world_and_chars(repo, user_id)
    camp = seed_campaign(
        repo, owner_id=user_id, world_id=world_id, character_id=primary.id
    )

    # Add both recruit and third off-screen at Cargo Alley
    assert (
        client.post(
            f"/api/campaigns/{camp.id}/characters",
            headers=headers,
            json={"character_id": recruit.id, "location_id": locs["Cargo Alley"]},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/campaigns/{camp.id}/characters",
            headers=headers,
            json={"character_id": third.id, "location_id": locs["Cargo Alley"]},
        ).status_code
        == 200
    )

    # Put recruit + third into a 2-member NPC party with a movement_plan, and insert memories/vectors for third
    party_res = client.post(
        f"/api/campaigns/{camp.id}/parties",
        headers=headers,
        json={
            "member_ids": [recruit.id, third.id],
            "name": "Dock Watch",
            "movement_plan": {
                "clear": False,
                "mode": "manual",
                "target_location_ids": [locs["Main Bar"]],
            },
        },
    )
    assert party_res.status_code == 200
    leaf_id = party_res.json()["campaign"]["active_leaf_turn_id"]

    repo.update_campaign_character_memories(
        camp.id,
        third.id,
        [
            MemoryShard(
                title="Secret Drop",
                content="Drop under Pier 4.",
                keywords=["pier"],
                emotional_weight=0.7,
                origin="clerk_ephemeral",
            )
        ],
        owner_id=user_id,
    )
    conn_vec = repo._connect()
    try:
        assert (
            conn_vec.execute(
                "SELECT COUNT(*) FROM vector_entries WHERE campaign_id = ? AND source_type = 'character_shard' AND character_id = ?",
                (camp.id, third.id),
            ).fetchone()[0]
            >= 1
        )
    finally:
        conn_vec.close()

    # Primary character cannot be deleted
    r_primary = client.delete(
        f"/api/campaigns/{camp.id}/characters/{primary.id}", headers=headers
    )
    assert r_primary.status_code == 409

    # Delete leaf-added third -> disbands 2-member NPC party & transfers movement plan to sole survivor recruit
    r_del = client.delete(
        f"/api/campaigns/{camp.id}/characters/{third.id}", headers=headers
    )
    assert r_del.status_code == 200
    after_del = r_del.json()
    assert third.id not in after_del["character_states"]
    assert recruit.id in after_del["character_states"]
    assert after_del["character_states"][recruit.id]["movement_plan"]["target_location_ids"] == [
        locs["Main Bar"]
    ]
    assert after_del["current_world_snapshot"]["parties"] == []

    # Orphan rows in campaign_characters, campaign_character_memories, vector_entries are pruned
    conn = repo._connect()
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM campaign_characters WHERE campaign_id = ? AND character_id = ?",
                (camp.id, third.id),
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM campaign_character_memories WHERE campaign_id = ? AND character_id = ?",
                (camp.id, third.id),
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM vector_entries WHERE campaign_id = ? AND source_type = 'character_shard' AND character_id = ?",
                (camp.id, third.id),
            ).fetchone()[0]
            == 0
        )
        # Also test party shrink (3 members -> 2 members)
        p = PartyRecord(
            id="party_3",
            name="Three Crew",
            member_ids=[primary.id, recruit.id, third.id],
            leader_id=primary.id,
            location_id=locs["Main Bar"],
        )
        # Re-insert third into leaf turn & 3-member party to check shrink path directly
        conn.execute(
            "INSERT INTO campaign_characters (campaign_id, character_id, joined_at_turn_id, created_at) VALUES (?, ?, ?, 'now')",
            (camp.id, third.id, leaf_id),
        )
        conn.execute(
            """
            INSERT INTO character_states (
                turn_id, character_id, current_location_id, mood_label,
                valence, arousal, active_want, active_plan, relationship_notes_json,
                equipped_json, inventory_json, join_meta_json
            ) VALUES (?, ?, ?, 'Calm', 0.0, 0.2, '', '', '{}', '[]', '[]', ?)
            """,
            (
                leaf_id,
                third.id,
                locs["Main Bar"],
                json.dumps(
                    {
                        "joined_at_turn_id": leaf_id,
                        "joined_at_depth": 0,
                        "join_location_id": locs["Main Bar"],
                        "entry_mode": "arrived",
                        "arrival_cue_pending": True,
                    }
                ),
            ),
        )
        conn.execute(
            "UPDATE world_state_snapshots SET parties_json = ? WHERE turn_id = ?",
            (json.dumps([p.model_dump()]), leaf_id),
        )
        conn.commit()
    finally:
        conn.close()

    r_del2 = client.delete(
        f"/api/campaigns/{camp.id}/characters/{third.id}", headers=headers
    )
    assert r_del2.status_code == 200
    remaining_parties = r_del2.json()["current_world_snapshot"]["parties"]
    assert len(remaining_parties) == 1
    assert remaining_parties[0]["member_ids"] == [primary.id, recruit.id]


@pytest.mark.asyncio
async def test_delete_forbidden_after_turn_advances_and_suggest_unjoined(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DELETE returns 409 after another turn advances; movement-plan/suggest supports unjoined chars."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("suggest_user")
    world_id, locs, primary, recruit, _ = _setup_world_and_chars(repo, user_id)
    camp = seed_campaign(
        repo, owner_id=user_id, world_id=world_id, character_id=primary.id
    )

    async def _fake_suggest(**kwargs: Any) -> MovementPlanSuggestResponse:
        assert kwargs["start_location_id"] == locs["Cargo Alley"]
        assert kwargs["unit_kind"] == "character"
        return MovementPlanSuggestResponse(
            mode="manual",
            routine_entries=[],
            target_location_ids=[locs["Main Bar"]],
            loop=False,
            dwell_minutes=5,
            unit_speed_modifier=1.0,
            rationale="Walk back to the bar.",
            clock_parseable=True,
        )

    monkeypatch.setattr(crud_routes, "suggest_unit_movement_plan", _fake_suggest)
    r_suggest = client.post(
        f"/api/campaigns/{camp.id}/movement-plan/suggest",
        headers=headers,
        json={
            "unit_kind": "character",
            "unit_id": recruit.id,
            "start_location_id": locs["Cargo Alley"],
        },
    )
    assert r_suggest.status_code == 200
    assert r_suggest.json()["target_location_ids"] == [locs["Main Bar"]]

    # Add recruit, advance one turn, then DELETE must fail with 409
    assert (
        client.post(
            f"/api/campaigns/{camp.id}/characters",
            headers=headers,
            json={"character_id": recruit.id, "location_id": locs["Cargo Alley"]},
        ).status_code
        == 200
    )
    await _run_offline_turn(camp.id, "I scan the counter.")

    r_too_late = client.delete(
        f"/api/campaigns/{camp.id}/characters/{recruit.id}", headers=headers
    )
    assert r_too_late.status_code == 409


@pytest.mark.asyncio
async def test_branch_scoping_no_teleportation_sibling_adds_and_delete_last_turn(
    empty_repo: CantinaRepository,
) -> None:
    """Characters added on Branch B must not leak onto Branch A; delete_last_turn prunes orphans."""
    user = seed_user(empty_repo)
    world_id, locs, primary, recruit, _ = _setup_world_and_chars(empty_repo, user.id)
    camp = seed_campaign(
        empty_repo, owner_id=user.id, world_id=world_id, character_id=primary.id
    )
    root_id = camp.active_leaf_turn_id
    assert root_id is not None

    turn_a1 = await _run_offline_turn(camp.id, "Branch A Turn 1", parent_turn_id=root_id)
    turn_b1 = await _run_offline_turn(camp.id, "Branch B Turn 1", parent_turn_id=root_id)
    assert empty_repo.get_campaign(camp.id).active_leaf_turn_id == turn_b1["id"]

    # Add recruit onto Branch B
    bundle_b = empty_repo.add_character_to_campaign(
        campaign_id=camp.id,
        character_id=recruit.id,
        location_id=locs["Main Bar"],
        owner_id=user.id,
    )
    assert recruit.id in bundle_b.character_states

    # Checkout Branch A -> recruit MUST NOT appear anywhere on Branch A
    bundle_a = empty_repo.checkout_turn_branch(camp.id, turn_a1["id"], owner_id=user.id)
    assert recruit.id not in bundle_a.character_states
    assert recruit.id not in bundle_a.present_character_ids
    with pytest.raises(ValueError, match="not a participant on the active turn"):
        empty_repo.override_character_location(
            camp.id, recruit.id, locs["Cargo Alley"], owner_id=user.id
        )

    # Recruit can be added independently on Branch A at Cargo Alley
    bundle_a_added = empty_repo.add_character_to_campaign(
        campaign_id=camp.id,
        character_id=recruit.id,
        location_id=locs["Cargo Alley"],
        owner_id=user.id,
    )
    assert (
        bundle_a_added.character_states[recruit.id].join_meta.joined_at_turn_id
        == turn_a1["id"]
    )
    assert (
        bundle_a_added.character_states[recruit.id].join_meta.join_location_id
        == locs["Cargo Alley"]
    )

    # Deleting Branch A's leaf turn leaves Branch B still holding recruit, so campaign_characters remains
    empty_repo.delete_last_turn(camp.id, owner_id=user.id)
    conn = empty_repo._connect()
    try:
        cnt = conn.execute(
            "SELECT COUNT(*) FROM campaign_characters WHERE campaign_id = ? AND character_id = ?",
            (camp.id, recruit.id),
        ).fetchone()[0]
        assert cnt == 1
    finally:
        conn.close()

    # Now checkout Branch B and delete its leaf turn -> zero character_states remain -> pruned!
    empty_repo.checkout_turn_branch(camp.id, turn_b1["id"], owner_id=user.id)
    empty_repo.delete_last_turn(camp.id, owner_id=user.id)
    conn = empty_repo._connect()
    try:
        cnt_after = conn.execute(
            "SELECT COUNT(*) FROM campaign_characters WHERE campaign_id = ? AND character_id = ?",
            (camp.id, recruit.id),
        ).fetchone()[0]
        assert cnt_after == 0
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_join_meta_persistence_across_turns_clerk_relocation_and_zcc_roundtrip(
    empty_repo: CantinaRepository,
) -> None:
    """join_meta survives Turn +1 (standard & narrator), Clerk, relocation, and .zcc round-trip."""
    user = seed_user(empty_repo)
    world_id, locs, primary, recruit, _ = _setup_world_and_chars(empty_repo, user.id)
    camp = seed_campaign(
        empty_repo, owner_id=user.id, world_id=world_id, character_id=primary.id
    )
    root_id = camp.active_leaf_turn_id
    assert root_id is not None

    bundle = empty_repo.add_character_to_campaign(
        campaign_id=camp.id,
        character_id=recruit.id,
        location_id=locs["Main Bar"],
        entry_mode="arrived",
        owner_id=user.id,
    )
    assert bundle.character_states[recruit.id].join_meta is not None
    assert bundle.character_states[recruit.id].join_meta.arrival_cue_pending is True

    # Relocating away from join_location_id clears arrival_cue_pending before any turn runs
    relocated = empty_repo.override_character_location(
        camp.id, recruit.id, locs["Cargo Alley"], owner_id=user.id
    )
    assert relocated.character_states[recruit.id].join_meta.arrival_cue_pending is False

    # Move back or test Turn +1 propagation: next roleplay turn preserves join_meta with pending=False
    t1 = await _run_offline_turn(camp.id, "I ask Soren about the shipment.")
    t1_node = empty_repo.get_turn_node(t1["id"])
    jm_t1 = t1_node.character_states[recruit.id].join_meta
    assert jm_t1 is not None
    assert jm_t1.entry_mode == "arrived"
    assert jm_t1.joined_at_turn_id == root_id
    assert jm_t1.arrival_cue_pending is False

    # Narrator turn also runs run_phase5_post_turn_clerk and must preserve join_meta
    t2 = await _run_offline_turn(camp.id, "", narrative_mode="describe")
    t2_node = empty_repo.get_turn_node(t2["id"])
    assert t2_node.actor_id == "__narrator__"
    assert t2_node.character_states[recruit.id].join_meta == jm_t1

    # Direct Phase 5 post-turn clerk invocation preserves join_meta
    world = empty_repo.get_world(world_id, owner_id=user.id)
    rebuilt_turn, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world_id,
        character=primary,
        completed_turn=t2_node,
        active_location=world.locations[0],
        neighbors=[],
        present_characters=[primary],
        all_participants=[primary, recruit],
    )
    assert rebuilt_turn.character_states[recruit.id].join_meta == jm_t1

    # Branch chain loader preserves join_meta
    chain = empty_repo.get_branch_turn_chain(t2_node.id, campaign_id=camp.id)
    assert chain[-1].character_states[recruit.id].join_meta == jm_t1

    # .zcc export & ingest remaps join_location_id, joined_at_turn_id, witness_from_turn_id cleanly
    exported = extract_campaign_export_bundle(empty_repo, camp.id, user.id)
    id_remap = {
        camp.id: f"camp_{uuid.uuid4().hex[:8]}",
        world_id: world_id,
        primary.id: primary.id,
        recruit.id: recruit.id,
        locs["Main Bar"]: f"loc_{uuid.uuid4().hex[:8]}",
        locs["Cargo Alley"]: f"loc_{uuid.uuid4().hex[:8]}",
        locs["Hidden Vault"]: f"loc_{uuid.uuid4().hex[:8]}",
    }
    for t in chain:
        id_remap[t.id] = f"turn_{uuid.uuid4().hex[:8]}"

    # Seed target locations under remapped IDs on a fresh world copy? Simpler: keep location IDs unremapped in test
    id_remap[locs["Main Bar"]] = locs["Main Bar"]
    id_remap[locs["Cargo Alley"]] = locs["Cargo Alley"]
    id_remap[locs["Hidden Vault"]] = locs["Hidden Vault"]
    imported_ids, errs = ingest_campaigns_atomic(
        empty_repo,
        campaigns_data=[exported.campaign_payload],
        user_id=user.id,
        id_remap=id_remap,
        import_as_standalone=False,
        campaign_private_world_ids=set(),
        campaign_private_char_ids=set(),
    )
    assert errs == []
    assert len(imported_ids) == 1
    imp_bundle = empty_repo.get_campaign_state_bundle(id_remap[camp.id], owner_id=user.id)
    imp_jm = imp_bundle.character_states[recruit.id].join_meta
    assert imp_jm is not None
    assert imp_jm.joined_at_turn_id == id_remap[root_id]
    assert imp_jm.arrival_cue_pending is False


@pytest.mark.asyncio
async def test_epistemic_isolation_arrived_vs_continuous_stay_and_zone4_boundaries(
    empty_repo: CantinaRepository,
) -> None:
    """Verify full epistemic boundaries across arrived, A->B->A present_for_stay, cognition RAG, chunks, and Zone 4."""
    user = seed_user(empty_repo)
    world_id, locs, primary, recruit_arrived, recruit_stay = _setup_world_and_chars(
        empty_repo, user.id
    )
    camp = seed_campaign(
        empty_repo,
        owner_id=user.id,
        world_id=world_id,
        character_id=primary.id,
        opening_prose="Turn 0 at the bar before anyone left.",
    )
    # t0: Bar (depth 0)
    await _run_offline_turn(camp.id, "Ordering first drink: secret LANTERN.")
    # Move to Cargo Alley -> run two turns so ORANGE stays strictly at Cargo Alley
    empty_repo.override_campaign_location(camp.id, locs["Cargo Alley"], owner_id=user.id)
    await _run_offline_turn(camp.id, "Checking the rainy alley secret passphrase ORANGE.")
    await _run_offline_turn(camp.id, "Heading back toward the main bar door.")
    # Return to Main Bar (start of continuous stay!) and run two turns
    empty_repo.override_campaign_location(camp.id, locs["Main Bar"], owner_id=user.id)
    await _run_offline_turn(camp.id, "Back inside the bar: whisper COBALT.")
    t3 = await _run_offline_turn(camp.id, "Ordering a glass of synth-gin: phrase AMBER.")

    branch_turns = empty_repo.get_branch_turn_chain(t3["id"], campaign_id=camp.id)
    # Arrival synthetic turns may also exist from override_location; locate the two non-arrival bar turns
    stay_info = compute_continuous_stay_start(branch_turns, locs["Main Bar"])
    assert stay_info is not None
    stay_turn_id, stay_depth = stay_info
    assert stay_depth >= 2

    # Add recruit_arrived with "arrived" and recruit_stay with "present_for_stay"
    empty_repo.add_character_to_campaign(
        campaign_id=camp.id,
        character_id=recruit_arrived.id,
        location_id=locs["Main Bar"],
        entry_mode="arrived",
        owner_id=user.id,
    )
    bundle = empty_repo.add_character_to_campaign(
        campaign_id=camp.id,
        character_id=recruit_stay.id,
        location_id=locs["Main Bar"],
        entry_mode="present_for_stay",
        owner_id=user.id,
    )

    jm_arrived = bundle.character_states[recruit_arrived.id].join_meta
    jm_stay = bundle.character_states[recruit_stay.id].join_meta
    assert jm_arrived is not None and jm_arrived.entry_mode == "arrived"
    assert jm_stay is not None and jm_stay.entry_mode == "present_for_stay"
    assert jm_stay.witness_from_turn_id == stay_turn_id
    assert jm_stay.witness_from_depth == stay_depth

    # Working window isolation
    assert (
        get_character_working_window(
            branch_turns,
            [],
            character_id=recruit_arrived.id,
            working_memory_turns=10,
            join_meta=jm_arrived,
        )
        == []
    )
    stay_window = get_character_working_window(
        branch_turns,
        [],
        character_id=recruit_stay.id,
        working_memory_turns=10,
        join_meta=jm_stay,
    )
    assert all(t.depth_index >= stay_depth for t in stay_window)
    assert all("ORANGE" not in t.user_message for t in stay_window)
    assert not did_character_witness_turn(branch_turns[0], recruit_stay.id, jm_stay)
    assert did_character_witness_turn(branch_turns[-1], recruit_stay.id, jm_stay)

    # Chunk straddling protection: chunk covering depth 0..max straddles stay_depth (>0)
    max_d = branch_turns[-1].depth_index
    straddling_chunk = EpisodicChunkRecord(
        id="chunk_straddle",
        campaign_id=camp.id,
        leaf_turn_id=t3["id"],
        start_turn_depth=0,
        end_turn_depth=max_d,
        summary_text="Old bar & alley secrets ORANGE COBALT",
        synopsis_text="Old bar & alley secrets ORANGE",
        salience_score=8,
        witness_character_ids=[primary.id],
        created_at="2026-12-03T12:00:00Z",
    )
    join_metas = {recruit_arrived.id: jm_arrived, recruit_stay.id: jm_stay}
    # Neither recruit witnessed the straddling chunk
    assert not did_character_witness_chunk(
        straddling_chunk, recruit_arrived.id, branch_turns, jm_arrived
    )
    assert not did_character_witness_chunk(
        straddling_chunk, recruit_stay.id, branch_turns, jm_stay
    )
    # Chunk fully inside stay_depth..max_d IS witnessed by recruit_stay, NOT by recruit_arrived
    stay_chunk = EpisodicChunkRecord(
        id="chunk_stay",
        campaign_id=camp.id,
        leaf_turn_id=t3["id"],
        start_turn_depth=stay_depth,
        end_turn_depth=max_d,
        summary_text="Only return stay AMBER",
        synopsis_text="Only return stay AMBER",
        salience_score=7,
        witness_character_ids=[primary.id],
        created_at="2026-12-03T12:00:00Z",
    )
    assert not did_character_witness_chunk(
        stay_chunk, recruit_arrived.id, branch_turns, jm_arrived
    )
    assert did_character_witness_chunk(
        stay_chunk, recruit_stay.id, branch_turns, jm_stay
    )
    assert (
        build_cognition_witnessed_synopsis_strip(
            [straddling_chunk, stay_chunk],
            branch_turns,
            recruit_arrived.id,
            join_meta=jm_arrived,
        )
        == ""
    )
    stay_strip = build_cognition_witnessed_synopsis_strip(
        [straddling_chunk, stay_chunk],
        branch_turns,
        recruit_stay.id,
        join_meta=jm_stay,
    )
    assert "AMBER" in stay_strip and "ORANGE" not in stay_strip
    assert (
        build_cognition_recent_turns_tail(
            branch_turns,
            [],
            recruit_arrived.id,
            present_characters=[primary, recruit_arrived],
            join_meta=jm_arrived,
        )
        == ""
    )
    # Direct turn_verbatim recall for an unwitnessed turn is dropped completely
    assert (
        elevate_compacted_episode_turns(
            recalled_items=[
                RecalledMemoryItem(
                    id=f"turn_{t3['id']}",
                    source_type="turn_verbatim",
                    title="Turn 3 Verbatim",
                    content="Ordering a glass of synth-gin: phrase AMBER.",
                    score=0.95,
                )
            ],
            episodic_chunks=[stay_chunk],
            branch_turns=branch_turns,
            queries=["AMBER"],
            mentioned_entities=[],
            target_character_id=recruit_arrived.id,
            join_meta=jm_arrived,
        )
        == []
    )
    # Chunk recall is never expanded into unwitnessed verbatim turns
    elevated_chunk_res = elevate_compacted_episode_turns(
        recalled_items=[
            RecalledMemoryItem(
                id="chunk_stay",
                source_type="episodic_chunk",
                title="Stay Chunk",
                content="Summary marker",
                score=0.95,
            )
        ],
        episodic_chunks=[stay_chunk],
        branch_turns=branch_turns,
        queries=["AMBER", "synth-gin"],
        mentioned_entities=[],
        target_character_id=recruit_arrived.id,
        join_meta=jm_arrived,
    )
    assert all("synth-gin" not in m.content for m in elevated_chunk_res)
    assert all("Elevated Turn" not in m.content for m in elevated_chunk_res)

    # Clerk chunk witness computation blocks arrived and straddling present_for_stay
    synthetic_turns_straddle = list(branch_turns)
    witnesses_straddle = compute_episodic_chunk_witnesses(
        synthetic_turns_straddle, join_metas=join_metas
    )
    assert recruit_arrived.id not in witnesses_straddle
    assert recruit_stay.id not in witnesses_straddle

    # Cognition RAG shared_scene_items keeps lore-only and drops turn_verbatim/episodic_chunk
    packed_items = select_cognition_recalled_items(
        shared_scene_items=[
            RecalledMemoryItem(
                id="turn_leak",
                source_type="turn_verbatim",
                title="Old Turn",
                content="Secret ORANGE",
                score=0.99,
            ),
            RecalledMemoryItem(
                id="chunk_leak",
                source_type="episodic_chunk",
                title="Old Chunk",
                content="Secret episode ORANGE",
                score=0.98,
            ),
            RecalledMemoryItem(
                id="world_lore",
                source_type="lore",
                title="Bar History",
                content="Built in 2071.",
                score=0.5,
            ),
        ],
        character_recalled_items=[],
        restrict_shared_to_lore=True,
    )
    assert [m.id for m in packed_items] == ["world_lore"]

    # Zone 4 epistemic boundaries + pending arrival cues
    world = empty_repo.get_world(world_id, owner_id=user.id)
    updated_branch_turns = empty_repo.get_branch_turn_chain(
        bundle.campaign.active_leaf_turn_id, campaign_id=camp.id
    )
    cue_text = append_pending_join_arrival_cues(
        "",
        leaf_turn=updated_branch_turns[-1],
        active_location=world.locations[0],
        present_characters=[primary, recruit_arrived, recruit_stay],
    )
    messages = assemble_four_zone_messages(
        world=world,
        character=primary,
        branch_turns=updated_branch_turns,
        episodic_chunks=[],
        active_location=world.locations[0],
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        user_message="Let us talk.",
        present_characters=[primary, recruit_arrived, recruit_stay],
        character_name_map={
            primary.id: primary.name,
            recruit_arrived.id: recruit_arrived.name,
            recruit_stay.id: recruit_stay.name,
        },
        recent_arrivals_cue=cue_text,
    )
    combined_prompt = "\n".join(str(m.get("content", "")) for m in messages)
    assert "epistemic_boundaries" in combined_prompt
    assert "Soren" in combined_prompt
    assert "just arrived" in combined_prompt.lower()

    # Audit regression: compute_episodic_chunk_witnesses blocks straddling arrived characters even when later turns exist
    post_join_turn = updated_branch_turns[-1].model_copy(
        update={
            "id": "turn_post_straddle",
            "depth_index": updated_branch_turns[-1].depth_index + 1,
            "actor_id": recruit_arrived.id,
        }
    )
    arrived_straddle_witnesses = compute_episodic_chunk_witnesses(
        [*updated_branch_turns, post_join_turn], join_metas=join_metas
    )
    assert recruit_arrived.id not in arrived_straddle_witnesses

    # Audit regression: assemble_four_zone_messages with present_characters=None still filters Zone 2 chunks
    solo_fallback_msgs = assemble_four_zone_messages(
        world=world,
        character=recruit_arrived,
        branch_turns=updated_branch_turns,
        episodic_chunks=[straddling_chunk, stay_chunk],
        active_location=world.locations[0],
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        user_message="What happened here?",
        present_characters=None,
    )
    solo_fallback_text = "\n".join(str(m.get("content", "")) for m in solo_fallback_msgs)
    assert "ORANGE" not in solo_fallback_text
    assert "AMBER" not in solo_fallback_text

    # Audit regression: compute_continuous_stay_start skips leading __arrival__ turns in suffix
    arrival_prefix = updated_branch_turns[0].model_copy(
        update={
            "id": "turn_arrival_synthetic",
            "depth_index": 50,
            "actor_id": "__arrival__",
            "world_snapshot": updated_branch_turns[-1].world_snapshot.model_copy(
                update={"active_location_id": locs["Main Bar"]}
            ),
        }
    )
    playable_followup = updated_branch_turns[-1].model_copy(
        update={
            "id": "turn_playable_followup",
            "depth_index": 51,
            "actor_id": primary.id,
        }
    )
    alley_breaker = updated_branch_turns[0].model_copy(
        update={
            "id": "turn_alley_breaker",
            "depth_index": 49,
            "actor_id": primary.id,
            "world_snapshot": updated_branch_turns[0].world_snapshot.model_copy(
                update={"active_location_id": locs["Cargo Alley"]}
            ),
        }
    )
    stay_id_no_arrival, stay_depth_no_arrival = compute_continuous_stay_start(
        [alley_breaker, arrival_prefix, playable_followup], locs["Main Bar"]
    )
    assert stay_id_no_arrival == "turn_playable_followup"
    assert stay_depth_no_arrival == 51
