"""Tests for Increment #3: m0016 schema, handover cache, POV switching, transit/party pause, and ZCC round-trips."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from app.db.repository import (
    CantinaRepository,
    PersonaAutonomousProfileIncompleteError,
)
from app.errors import DomainBadRequestError, DomainConflictError
from app.schemas.character import BaselinePsyche, CognitionBlock, WorldCastCreatePayload
from app.schemas.import_export import ImportCommitRequest
from app.schemas.party import (
    MovementPlan,
    RoutineEntry,
    StartingNpcPartySpec,
    StartingRoutineSpec,
)
from app.schemas.persona import PersonaAutonomousProfile, PersonaCreatePayload
from app.schemas.pov import PovHandoverBondDraft, PovHandoverDraft
from app.schemas.turn import PreTurnAnalysis
from app.services.import_export_service import (
    _inspect_zcc_archive,
    build_campaign_zcc_export_to_file,
    commit_staged_import,
)
from tests.factories import seed_character, seed_linear_world, seed_user, seed_world


def _make_profile() -> PersonaAutonomousProfile:
    return PersonaAutonomousProfile(
        baseline_psyche=BaselinePsyche(
            mood_label="Focused",
            valence=0.1,
            arousal=0.45,
            core_drive="Uncover the harbor courier ledger.",
            core_fear="Leaving allies stranded in Sector 4.",
            default_want="Verify who cleared the dock manifest.",
            default_plan="Observe the crane yard before approaching.",
        ),
        core_persona="Sharp-eyed courier who speaks in clipped radio shorthand.",
        communication_style=["Clipped radio phrasing", "Dry humor"],
        personality_traits=["Observant", "Guarded"],
        moral_code=["Never burn an honest source"],
        quirks_flaws=["Taps a copper coin when thinking"],
    )


def _seed_three_loc_world(repo: CantinaRepository, owner_id: str):
    world, _ = seed_linear_world(
        repo,
        owner_id=owner_id,
        names=("Pier Dock", "Night Market", "Back Alley"),
    )
    return world


def test_m0016_migration_upgrades_pre_m0016_database(tmp_path: Path) -> None:
    """m0016 idempotently restores POV columns and pov_handover_cache on pre-m0016 DBs."""
    db_file = tmp_path / "legacy_pov.db"
    repo = CantinaRepository(str(db_file), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    char = seed_character(repo, owner_id=user.id, world_id=world.id)
    camp = repo.create_campaign(
        name="Legacy Run",
        world_id=world.id,
        character_id=char.id,
        opening_prose="*Rain begins.*",
        owner_id=user.id,
    )

    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute("DROP TABLE pov_handover_cache")
        conn.execute("ALTER TABLE campaigns DROP COLUMN pov_cut_anchor_turn_id")
        conn.execute("ALTER TABLE campaigns DROP COLUMN pov_replay_mode")
        conn.execute("ALTER TABLE character_states DROP COLUMN paused_transit_from_location_id")
        conn.execute("ALTER TABLE character_states DROP COLUMN handover_seeded_at_turn_id")
        conn.execute("ALTER TABLE character_states DROP COLUMN autonomy_stance")
        conn.execute("DELETE FROM schema_migrations WHERE version = '0016_live_viewpoint_switching'")
        conn.commit()
    finally:
        conn.close()

    repo.init_db()

    conn = sqlite3.connect(str(db_file))
    try:
        camp_cols = {row[1] for row in conn.execute("PRAGMA table_info(campaigns)").fetchall()}
        cs_cols = {row[1] for row in conn.execute("PRAGMA table_info(character_states)").fetchall()}
        cache_tbl = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='pov_handover_cache'"
        ).fetchone()
        mig_row = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE version = '0016_live_viewpoint_switching'"
        ).fetchone()
    finally:
        conn.close()

    assert {"pov_replay_mode", "pov_cut_anchor_turn_id"}.issubset(camp_cols)
    assert {"autonomy_stance", "handover_seeded_at_turn_id", "paused_transit_from_location_id"}.issubset(cs_cols)
    assert cache_tbl is not None
    assert mig_row is not None

    loaded = repo.get_campaign(camp.id, owner_id=user.id)
    assert loaded.pov_replay_mode == "replay"
    assert loaded.pov_cut_anchor_turn_id is None


def test_pov_handover_cache_crud_and_replay_mode(tmp_path: Path) -> None:
    """Handover cache supports upsert, source_hash checks, replay mode updates, and turn cascade."""
    repo = CantinaRepository(str(tmp_path / "cache.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    char = seed_character(repo, owner_id=user.id, world_id=world.id)
    camp = repo.create_campaign(
        name="Cache Run",
        world_id=world.id,
        character_id=char.id,
        opening_prose="*Dock lights hum.*",
        owner_id=user.id,
    )
    assert camp.active_leaf_turn_id is not None
    assert camp.active_pov_actor_id is not None

    assert repo.get_pov_handover_cache(camp.id, camp.active_leaf_turn_id, camp.active_pov_actor_id) is None

    draft = PovHandoverDraft(
        mood_label="Wary",
        valence=-0.15,
        arousal=0.6,
        active_want="Watch the pier gate",
        active_plan="Keep radio silent",
        bonds=[
            PovHandoverBondDraft(
                target_actor_id=char.id,
                target_name=char.name,
                warmth=0.4,
                trust=0.5,
                respect=0.6,
                grievance=0.1,
                obligation=0.2,
                relationship_note="Covered the last drop cleanly.",
            )
        ],
    )
    saved = repo.upsert_pov_handover_cache(
        camp.id,
        camp.active_leaf_turn_id,
        camp.active_pov_actor_id,
        draft,
        source_hash="hash_v1",
        model_name="gemini-2.5-flash",
    )
    assert saved.source_hash == "hash_v1"

    hit = repo.get_pov_handover_cache(
        camp.id,
        camp.active_leaf_turn_id,
        camp.active_pov_actor_id,
        expected_source_hash="hash_v1",
    )
    assert hit is not None
    assert hit.draft.mood_label == "Wary"
    assert len(hit.draft.bonds) == 1
    assert hit.draft.bonds[0].relationship_note == "Covered the last drop cleanly."
    assert (
        repo.get_pov_handover_cache(
            camp.id,
            camp.active_leaf_turn_id,
            camp.active_pov_actor_id,
            expected_source_hash="hash_v2",
        )
        is None
    )

    with pytest.raises(DomainBadRequestError):
        repo.set_campaign_pov_replay_mode(camp.id, "invalid", owner_id=user.id)  # type: ignore[arg-type]

    re_cut = repo.set_campaign_pov_replay_mode(camp.id, "cut", owner_id=user.id)
    assert re_cut.pov_replay_mode == "cut"
    assert re_cut.pov_cut_anchor_turn_id == camp.active_leaf_turn_id

    re_replay = repo.set_campaign_pov_replay_mode(camp.id, "replay", owner_id=user.id)
    assert re_replay.pov_replay_mode == "replay"
    assert re_replay.pov_cut_anchor_turn_id is None


def test_save_autonomous_profile_gates_switch_and_updates_campaign_and_master(tmp_path: Path) -> None:
    """Switching away from Persona blocks without autonomous_profile and unlocks after inline save."""
    repo = CantinaRepository(str(tmp_path / "profile.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Rhea")
    master_persona = repo.create_persona(
        PersonaCreatePayload(name="Vane", persona_bio="Signal runner"),
        owner_id=user.id,
    )
    camp = repo.create_campaign(
        name="Profile Gate",
        world_id=world.id,
        character_id=npc.id,
        persona_id=master_persona.id,
        opening_prose="*Static crackles.*",
        owner_id=user.id,
    )
    assert camp.persona_character_id is not None
    assert camp.active_leaf_turn_id is not None

    with pytest.raises(PersonaAutonomousProfileIncompleteError) as exc_info:
        repo.switch_campaign_pov(camp.id, npc.id, owner_id=user.id)
    assert exc_info.value.status_code == 409

    # Seed cache before profile update; saving profile should invalidate it
    repo.upsert_pov_handover_cache(
        camp.id,
        camp.active_leaf_turn_id,
        camp.persona_character_id,
        PovHandoverDraft(mood_label="Stale"),
        source_hash="pre_profile",
    )

    profile = _make_profile()
    bundle = repo.save_campaign_persona_autonomous_profile(
        camp.id,
        profile,
        save_to_master=False,
        owner_id=user.id,
    )
    assert bundle.campaign.persona_snapshot is not None
    assert bundle.campaign.persona_snapshot.autonomous_profile is not None
    assert (
        repo.get_pov_handover_cache(camp.id, camp.active_leaf_turn_id, camp.persona_character_id)
        is None
    )
    mat_char = repo.get_character(camp.persona_character_id)
    assert mat_char is not None
    assert mat_char.core_persona == profile.core_persona
    assert mat_char.communication_style == ["Clipped radio phrasing", "Dry humor"]
    # Master untouched when save_to_master=False
    master_after_local = repo.get_persona(master_persona.id, owner_id=user.id)
    assert master_after_local is not None and master_after_local.autonomous_profile is None

    # Save back to master when save_to_master=True
    repo.save_campaign_persona_autonomous_profile(
        camp.id,
        profile,
        save_to_master=True,
        owner_id=user.id,
    )
    master_after_sync = repo.get_persona(master_persona.id, owner_id=user.id)
    assert master_after_sync is not None and master_after_sync.autonomous_profile is not None


def test_switch_campaign_pov_eligibility_transit_party_handover_and_next_turn(tmp_path: Path) -> None:
    """POV switch checks cast eligibility, anchors in-transit NPCs, adopts NPC party, and seeds CARE."""
    repo = CantinaRepository(str(tmp_path / "switch.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world = _seed_three_loc_world(repo, owner_id=user.id)
    loc_by_name = {loc.name: loc for loc in world.locations}
    dock_id = loc_by_name["Pier Dock"].id
    market_id = loc_by_name["Night Market"].id
    alley_id = loc_by_name["Back Alley"].id

    npc_a = seed_character(
        repo,
        owner_id=user.id,
        world_id=world.id,
        name="Maren",
        equipped=["Heavy Trenchcoat"],
        inventory=["Dock Keycard"],
    )
    npc_b = seed_character(repo, owner_id=user.id, world_id=world.id, name="Tovin")
    persona = repo.create_persona(
        PersonaCreatePayload(
            name="Corin",
            persona_bio="Lead courier",
            equipped=["Courier Satchel"],
            autonomous_profile=_make_profile(),
        ),
        owner_id=user.id,
    )

    camp = repo.create_campaign(
        name="Ensemble Run",
        world_id=world.id,
        character_id=npc_a.id,
        character_ids=[npc_a.id, npc_b.id],
        character_locations={npc_a.id: market_id, npc_b.id: market_id},
        persona_id=persona.id,
        opening_prose="*Lanterns flicker over Pier Dock.*",
        start_focus="world",
        starting_npc_parties=[
            StartingNpcPartySpec(
                member_ids=[npc_a.id, npc_b.id],
                location_id=market_id,
                leader_id=npc_a.id,
                routine=StartingRoutineSpec(
                    routine_entries=[RoutineEntry(target_time="10:00", location_id=alley_id)]
                ),
            )
        ],
        owner_id=user.id,
    )
    dormant_npc = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Dormant Spy",
            tagline="Hidden watcher",
            core_persona="Unactivated world character.",
            baseline_psyche=BaselinePsyche(
                mood_label="Quiet",
                core_drive="Stay hidden",
                core_fear="Exposure",
                default_want="Wait",
                default_plan="Watch",
            ),
        ),
        owner_id=user.id,
    )
    assert camp.persona_character_id is not None
    assert camp.active_leaf_turn_id is not None

    # Set npc_a in_transit mid-leg at market -> alley inside DB to test mid-leg anchoring
    conn = sqlite3.connect(str(tmp_path / "switch.db"))
    try:
        mid_plan = MovementPlan(
            mode="manual",
            target_location_ids=[alley_id],
            status="moving",
            in_transit=True,
            leg_elapsed_minutes=4.0,
        )
        conn.execute(
            "UPDATE character_states SET current_location_id = ?, movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
            (market_id, mid_plan.model_dump_json(), camp.active_leaf_turn_id, npc_a.id),
        )
        conn.execute(
            "UPDATE character_states SET current_location_id = ?, movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
            (
                market_id,
                MovementPlan(
                    mode="manual",
                    target_location_ids=[alley_id],
                    status="paused_in_npc_party",
                ).model_dump_json(),
                camp.active_leaf_turn_id,
                npc_b.id,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    # Dormant world_bundled NPC cannot be switched to
    with pytest.raises(DomainConflictError):
        repo.switch_campaign_pov(camp.id, dormant_npc.id, owner_id=user.id)

    handover = PovHandoverDraft(
        mood_label="Determined",
        valence=0.25,
        arousal=0.65,
        active_want="Meet Maren at Night Market.",
        active_plan="Hold Pier Dock and inspect the crane log.",
        bonds=[
            PovHandoverBondDraft(
                target_actor_id=npc_a.id,
                target_name=npc_a.name,
                warmth=0.45,
                trust=0.55,
                respect=0.5,
                grievance=0.0,
                obligation=0.15,
                relationship_note="Trusted harbor partner.",
            )
        ],
        autonomy_stance="cautious",
    )
    bundle = repo.switch_campaign_pov(
        camp.id,
        npc_a.id,
        handover_draft=handover,
        autonomy_stance="cautious",
        replay_mode="cut",
        owner_id=user.id,
    )
    assert bundle.campaign.active_pov_actor_id == npc_a.id
    assert bundle.campaign.pov_replay_mode == "cut"
    assert bundle.campaign.pov_cut_anchor_turn_id == camp.active_leaf_turn_id
    assert bundle.active_location.id == market_id

    # current_persona_turn_state projects active POV (npc_a), NOT Persona's legacy satchel
    assert bundle.current_persona_turn_state is not None
    assert [it.name for it in bundle.current_persona_turn_state.equipped] == ["Heavy Trenchcoat"]
    assert [it.name for it in bundle.current_persona_turn_state.inventory] == ["Dock Keycard"]

    leaf = bundle.active_branch_turns[-1]
    assert leaf is not None
    npc_a_state = leaf.character_states[npc_a.id]
    assert npc_a_state.paused_transit_from_location_id == market_id
    assert npc_a_state.movement_plan is not None
    assert npc_a_state.movement_plan.in_transit is False

    # Adopted party now has npc_a as leader and co-member npc_b paused in player party
    assert len(leaf.world_snapshot.parties) == 1
    adopted = leaf.world_snapshot.parties[0]
    assert adopted.leader_id == npc_a.id
    assert adopted.movement_plan is not None
    assert adopted.movement_plan.status == "paused_in_player_party"
    npc_b_state = leaf.character_states[npc_b.id]
    assert npc_b_state.movement_plan is not None
    assert npc_b_state.movement_plan.status == "paused_in_player_party"

    # Outgoing Persona seeded with CARE mood/bonds & cautious stance
    persona_state = leaf.character_states[camp.persona_character_id]
    assert persona_state.autonomy_stance == "cautious"
    assert persona_state.handover_seeded_at_turn_id == leaf.id
    assert persona_state.care_state is not None
    assert persona_state.care_state.short_mood_label == "Determined"
    assert npc_a.id in persona_state.care_state.relations
    assert persona_state.care_state.relations[npc_a.id].episodic_note == "Trusted harbor partner."

    # Next turn clears paused_transit_from_location_id while preserving autonomy_stance & pov_actor_id
    next_snap = leaf.world_snapshot.model_copy(
        update={"turn_id": "turn_after_switch", "active_location_id": market_id}
    )
    saved_next = repo.save_turn_node(
        turn_id="turn_after_switch",
        campaign_id=camp.id,
        parent_turn_id=leaf.id,
        depth_index=leaf.depth_index + 1,
        user_message="Maren checks the alley entrance.",
        actor_id=npc_b.id,
        raw_prose="Tovin keeps watch while Maren scans the alley.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=next_snap,
        recalled_items=[],
        pov_actor_id=npc_a.id,
    )
    assert saved_next.pov_actor_id == npc_a.id
    assert saved_next.character_states[npc_a.id].paused_transit_from_location_id is None
    assert saved_next.character_states[camp.persona_character_id].autonomy_stance == "cautious"

    # Switch back to Persona with skip_handover=True -> active_location returns to Pier Dock
    returned = repo.switch_campaign_pov(
        camp.id,
        camp.persona_character_id,
        skip_handover=True,
        autonomy_stance="autonomous",
        owner_id=user.id,
    )
    assert returned.campaign.active_pov_actor_id == camp.persona_character_id
    assert returned.active_location.id == dock_id
    assert returned.current_persona_turn_state is not None
    assert [it.name for it in returned.current_persona_turn_state.equipped] == ["Courier Satchel"]


def test_branch_checkout_undo_subtree_delete_and_zcc_roundtrip(tmp_path: Path) -> None:
    """Branch checkout/undo/subtree delete clear stale cut anchors; ZCC export/import preserves m0016 state."""
    repo = CantinaRepository(str(tmp_path / "zcc.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world = _seed_three_loc_world(repo, owner_id=user.id)
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Kestrel")
    persona = repo.create_persona(
        PersonaCreatePayload(name="Vex", persona_bio="Scout", autonomous_profile=_make_profile()),
        owner_id=user.id,
    )
    camp = repo.create_campaign(
        name="Branch Cut Run",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id,
        opening_prose="*Turn 0.*",
        owner_id=user.id,
    )
    assert camp.persona_character_id is not None
    t0_id = camp.active_leaf_turn_id
    assert t0_id is not None

    t0 = repo.get_turn_node(t0_id)
    t1 = repo.save_turn_node(
        turn_id="turn_1",
        campaign_id=camp.id,
        parent_turn_id=t0_id,
        depth_index=1,
        user_message="Vex steps onto the dock.",
        actor_id=npc.id,
        raw_prose="Kestrel nods from the crane.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "turn_1"}),
        recalled_items=[],
        pov_actor_id=camp.persona_character_id,
    )

    # Switch to Kestrel at t1 (cut anchor = turn_1), then create turn_2 as Kestrel
    repo.switch_campaign_pov(
        camp.id,
        npc.id,
        skip_handover=True,
        autonomy_stance="cautious",
        replay_mode="cut",
        owner_id=user.id,
    )
    t1_reloaded = repo.get_turn_node(t1.id)
    t2 = repo.save_turn_node(
        turn_id="turn_2",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Kestrel inspects the crate.",
        actor_id=camp.persona_character_id,
        raw_prose="Vex waits cautiously.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t1_reloaded.world_snapshot.model_copy(update={"turn_id": "turn_2"}),
        recalled_items=[],
        pov_actor_id=npc.id,
    )

    # Export ZCC while on turn_2 before branch checkout
    zcc_path, _ = build_campaign_zcc_export_to_file(repo, camp.id, owner_id=user.id)

    # Checkout back to t0 -> restores Persona POV & clears stale pov_cut_anchor_turn_id (turn_1 not on branch)
    checked_out = repo.checkout_turn_branch(camp.id, t0_id, owner_id=user.id)
    assert checked_out.campaign.active_pov_actor_id == camp.persona_character_id
    assert checked_out.campaign.pov_cut_anchor_turn_id is None

    # Checkout t2 again, restore anchor = turn_2, then delete_turn_subtree(turn_2) -> clears anchor & restores t1 POV
    repo.checkout_turn_branch(camp.id, t2.id, owner_id=user.id)
    repo.set_campaign_pov_replay_mode(camp.id, "cut", cut_anchor_turn_id=t2.id, owner_id=user.id)
    after_sub_del = repo.delete_turn_subtree(camp.id, t2.id, owner_id=user.id)
    assert after_sub_del.campaign.active_leaf_turn_id == t1.id
    assert after_sub_del.campaign.active_pov_actor_id == camp.persona_character_id
    assert after_sub_del.campaign.pov_cut_anchor_turn_id is None

    # Switch to Kestrel at t1 (cut anchor = turn_1), save t2_undo as Kestrel, then delete_last_turn -> restores Persona POV & clears cut anchor
    repo.switch_campaign_pov(
        camp.id,
        npc.id,
        skip_handover=True,
        autonomy_stance="cautious",
        replay_mode="cut",
        owner_id=user.id,
    )
    t1_for_undo = repo.get_turn_node(t1.id)
    repo.save_turn_node(
        turn_id="turn_2_undo",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Kestrel checks the rope.",
        actor_id=camp.persona_character_id,
        raw_prose="Vex waits silently.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t1_for_undo.world_snapshot.model_copy(update={"turn_id": "turn_2_undo"}),
        recalled_items=[],
        pov_actor_id=npc.id,
    )
    after_last_del = repo.delete_last_turn(camp.id, owner_id=user.id)
    assert after_last_del.campaign.active_leaf_turn_id == t1.id
    assert after_last_del.campaign.active_pov_actor_id == camp.persona_character_id
    assert after_last_del.campaign.pov_cut_anchor_turn_id is None

    # Import into fresh DB and verify pov_replay_mode, pov_cut_anchor_turn_id, autonomy_stance, handover_seeded_at_turn_id
    repo2 = CantinaRepository(str(tmp_path / "zcc_import.db"), media_dir=str(tmp_path / "media2"))
    repo2.init_db()
    user2 = seed_user(repo2)
    inspect_resp = _inspect_zcc_archive(
        repo2,
        source=zcc_path,
        user_id=user2.id,
        staged_token="tok_pov_roundtrip",
    )
    imported = asyncio.run(
        commit_staged_import(
            repo2,
            ImportCommitRequest(staged_token=inspect_resp.staged_token),
            user2.id,
        )
    )
    assert not imported.errors
    imp_camp = next(c for c in repo2.list_campaigns(owner_id=user2.id))
    assert imp_camp.pov_replay_mode == "cut"
    assert imp_camp.pov_cut_anchor_turn_id is not None
    assert imp_camp.pov_cut_anchor_turn_id != t1.id
    assert imp_camp.active_leaf_turn_id is not None
    imp_leaf = repo2.get_turn_node(imp_camp.active_leaf_turn_id)
    assert imp_camp.persona_character_id is not None
    imp_persona_state = imp_leaf.character_states[imp_camp.persona_character_id]
    assert imp_persona_state.autonomy_stance == "cautious"
    assert imp_persona_state.handover_seeded_at_turn_id == imp_camp.pov_cut_anchor_turn_id


def test_pov_delete_last_turn_fk_restrict_pruner_and_409_removal_guards(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DELETE /turns/last restores POV & clears anchor; ON DELETE RESTRICT & pruner keep historical POV author; DELETE /characters returns curated 409."""
    from fastapi.testclient import TestClient

    from app import main as main_module
    from app.auth import get_current_user

    user = seed_user(empty_repo, username="d5_u", display_name="D5 User")
    world = _seed_three_loc_world(empty_repo, owner_id=user.id)
    npc_a = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Kestrel")
    npc_b = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Sable")
    persona = empty_repo.create_persona(
        PersonaCreatePayload(name="Vex", persona_bio="Scout", autonomous_profile=_make_profile()),
        owner_id=user.id,
    )
    camp = empty_repo.create_campaign(
        name="D5 Guard Run",
        world_id=world.id,
        character_id=npc_a.id,
        character_ids=[npc_a.id, npc_b.id],
        persona_id=persona.id,
        opening_prose="*Turn 0.*",
        owner_id=user.id,
    )
    assert camp.persona_character_id is not None
    p_char_id = camp.persona_character_id
    t0_id = camp.active_leaf_turn_id
    assert t0_id is not None
    t0 = empty_repo.get_turn_node(t0_id)

    t1 = empty_repo.save_turn_node(
        turn_id="d5_t1",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Vex greets Kestrel.",
        actor_id=npc_a.id,
        raw_prose="Kestrel nods.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "d5_t1"}),
        recalled_items=[],
        pov_actor_id=p_char_id,
    )
    # Switch to Kestrel at t1 (sets pov_cut_anchor_turn_id = t1.id), save t2 as Kestrel
    empty_repo.switch_campaign_pov(
        camp.id,
        npc_a.id,
        skip_handover=True,
        replay_mode="cut",
        owner_id=user.id,
    )
    t1_ref = empty_repo.get_turn_node(t1.id)
    empty_repo.save_turn_node(
        turn_id="d5_t2",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Kestrel inspects the pier.",
        actor_id=p_char_id,
        raw_prose="Vex watches quietly.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t1_ref.world_snapshot.model_copy(update={"turn_id": "d5_t2"}),
        recalled_items=[],
        pov_actor_id=npc_a.id,
    )

    monkeypatch.setattr("app.routers.campaigns.get_repo", lambda: empty_repo)
    main_module.app.dependency_overrides[get_current_user] = lambda: user
    client = TestClient(main_module.app)
    try:
        # 1. DELETE /characters/{cid} 409 curated detail for active POV and persona_character_id
        r_del_active = client.delete(f"/api/campaigns/{camp.id}/characters/{npc_a.id}")
        assert r_del_active.status_code == 409
        assert r_del_active.json()["detail"] == (
            "Cannot remove the active POV character. Switch viewpoints first."
        )

        r_del_persona = client.delete(f"/api/campaigns/{camp.id}/characters/{p_char_id}")
        assert r_del_persona.status_code == 409
        assert r_del_persona.json()["detail"] == (
            "Cannot remove the campaign's bound player persona character."
        )

        # 2. DELETE /turns/last via REST restores parent POV & clears cut anchor
        r_undo = client.delete(f"/api/campaigns/{camp.id}/turns/last")
        assert r_undo.status_code == 200, r_undo.text
        undo_data = r_undo.json()
        assert undo_data["campaign"]["active_leaf_turn_id"] == t1.id
        assert undo_data["campaign"]["active_pov_actor_id"] == p_char_id
        assert undo_data["campaign"]["pov_cut_anchor_turn_id"] is None
    finally:
        main_module.app.dependency_overrides.clear()

    # 3. Re-create a turn authored by npc_b, switch back to Persona, retire npc_b, mark pending_deletion ->
    #    ON DELETE RESTRICT blocks raw SQL DELETE and prune_pending_deletion_characters keeps npc_b!
    empty_repo.switch_campaign_pov(camp.id, npc_b.id, skip_handover=True, owner_id=user.id)
    t1_re = empty_repo.get_turn_node(t1.id)
    empty_repo.save_turn_node(
        turn_id="d5_t2_b",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Sable checks the gate.",
        actor_id=npc_a.id,
        raw_prose="Kestrel watches Sable.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t1_re.world_snapshot.model_copy(update={"turn_id": "d5_t2_b"}),
        recalled_items=[],
        pov_actor_id=npc_b.id,
    )
    empty_repo.switch_campaign_pov(camp.id, p_char_id, skip_handover=True, owner_id=user.id)
    empty_repo.retire_campaign_character(camp.id, npc_b.id, owner_id=user.id)
    empty_repo.mark_character_pending_deletion(npc_b.id, owner_id=user.id)

    conn = empty_repo._connect()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM characters WHERE id = ?", (npc_b.id,))
            conn.commit()
    finally:
        conn.close()

    pruned = empty_repo.prune_pending_deletion_characters()
    assert npc_b.id not in pruned
    assert empty_repo.get_character(npc_b.id, owner_id=user.id) is not None
