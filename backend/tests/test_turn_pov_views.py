"""Tests for Increment #4: m0017 turn_pov_views table, prefix-invariant hashes, hydration, and ZCC round-trips."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from app.db.repository import CantinaRepository
from app.errors import DomainBadRequestError
from app.schemas.character import BaselinePsyche, CharacterJoinMetadata, CognitionBlock
from app.schemas.import_export import ImportCommitRequest
from app.schemas.party import MovementPlan
from app.schemas.persona import PersonaAutonomousProfile, PersonaCreatePayload
from app.schemas.pov import (
    POV_REWRITE_PROMPT_VERSION,
    classify_turn_witness_mode,
    compute_pov_view_source_hash,
)
from app.schemas.turn import CharacterWhisper, PreTurnAnalysis
from app.services.import_export_service import (
    _inspect_zcc_archive,
    build_campaign_zcc_export_to_file,
    commit_staged_import,
)
from tests.factories import seed_character, seed_linear_world, seed_user, seed_world


def _make_profile() -> PersonaAutonomousProfile:
    return PersonaAutonomousProfile(
        baseline_psyche=BaselinePsyche(
            mood_label="Alert",
            core_drive="Track the courier ledger.",
            core_fear="Missing a crucial exchange.",
            default_want="Observe the dockyard.",
            default_plan="Watch the pier gate.",
        ),
        core_persona="Careful observer who records exact phrasing.",
        communication_style=["Crisp sentences", "Low voice"],
    )


def test_m0017_migration_idempotently_creates_turn_pov_views_and_cascades(tmp_path: Path) -> None:
    """m0017 creates turn_pov_views idempotently and enforces ON DELETE CASCADE on turn & viewer."""
    db_file = tmp_path / "m0017.db"
    repo = CantinaRepository(str(db_file), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Rhea")
    camp = repo.create_campaign(
        name="Migration Run",
        world_id=world.id,
        character_id=npc.id,
        opening_prose="*Dock bell chimes.*",
        owner_id=user.id,
    )
    t0_id = camp.active_leaf_turn_id
    assert t0_id is not None

    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute("DROP TABLE turn_pov_views")
        conn.execute("DELETE FROM schema_migrations WHERE version = '0017_turn_pov_views'")
        conn.commit()
    finally:
        conn.close()

    repo.init_db()

    conn = sqlite3.connect(str(db_file))
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(turn_pov_views)").fetchall()}
        idx = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_turn_pov_views_viewer'"
        ).fetchone()
        mig = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE version = '0017_turn_pov_views'"
        ).fetchone()
    finally:
        conn.close()

    assert {
        "turn_id",
        "viewer_actor_id",
        "witness_mode",
        "pov_prose",
        "pov_action_summary",
        "source_hash",
        "prompt_version",
        "model_name",
        "created_at",
    }.issubset(cols)
    assert idx is not None
    assert mig is not None

    # Verify ON DELETE CASCADE on turn_id (deleting child turn removes cached view)
    t0 = repo.get_turn_node(t0_id)
    t1 = repo.save_turn_node(
        turn_id="turn_child_cascade",
        campaign_id=camp.id,
        parent_turn_id=t0_id,
        depth_index=1,
        user_message="Check the crane.",
        actor_id=npc.id,
        raw_prose="Rhea checks the crane cables.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "turn_child_cascade"}),
        recalled_items=[],
        pov_actor_id=camp.persona_character_id,
    )
    repo.upsert_turn_pov_view(
        camp.id,
        turn_id=t1.id,
        viewer_actor_id=npc.id,
        witness_mode="witnessed",
        source_hash="h1",
        pov_prose="I checked the crane cables.",
        pov_action_summary="Checked crane cables",
        model_name="gemini-2.5-flash",
    )
    assert t1.id in repo.get_turn_pov_views(camp.id, npc.id)
    repo.delete_turn_subtree(camp.id, t1.id, owner_id=user.id)
    assert repo.get_turn_pov_views(camp.id, npc.id) == {}

    # Verify ON DELETE CASCADE on viewer_actor_id (deleting character removes cached views)
    npc_viewer = seed_character(repo, owner_id=user.id, world_id=world.id, name="Viewer Temp")
    repo.upsert_turn_pov_view(
        camp.id,
        turn_id=t0_id,
        viewer_actor_id=npc_viewer.id,
        witness_mode="witnessed",
        source_hash="h_viewer",
        pov_prose="Viewer saw the dock bell.",
    )
    assert t0_id in repo.get_turn_pov_views(camp.id, npc_viewer.id)
    conn_del = repo._connect()
    try:
        conn_del.execute("DELETE FROM characters WHERE id = ?", (npc_viewer.id,))
        conn_del.commit()
        leftover = conn_del.execute(
            "SELECT COUNT(*) FROM turn_pov_views WHERE viewer_actor_id = ?",
            (npc_viewer.id,),
        ).fetchone()[0]
    finally:
        conn_del.close()
    assert leftover == 0
    assert repo.get_turn_pov_views(camp.id, npc_viewer.id) == {}


def test_prefix_invariant_source_hash_ignores_siblings_and_descendants(tmp_path: Path) -> None:
    """source_hash depends strictly on turn + ancestor prefix, never siblings/descendants or foreign whispers."""
    repo = CantinaRepository(str(tmp_path / "hash.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    npc_a = seed_character(repo, owner_id=user.id, world_id=world.id, name="Avery")
    npc_b = seed_character(repo, owner_id=user.id, world_id=world.id, name="Bram")
    persona = repo.create_persona(
        PersonaCreatePayload(name="Sable", persona_bio="Agent", autonomous_profile=_make_profile()),
        owner_id=user.id,
    )
    camp = repo.create_campaign(
        name="Prefix Hash Run",
        world_id=world.id,
        character_id=npc_a.id,
        character_ids=[npc_a.id, npc_b.id],
        persona_id=persona.id,
        opening_prose="*Opening scene.*",
        owner_id=user.id,
    )
    t0_id = camp.active_leaf_turn_id
    assert t0_id is not None
    t0 = repo.get_turn_node(t0_id)

    t1 = repo.save_turn_node(
        turn_id="turn_1",
        campaign_id=camp.id,
        parent_turn_id=t0_id,
        depth_index=1,
        user_message="Sable scans the hall.",
        actor_id=npc_a.id,
        raw_prose="Avery watches Sable quietly.",
        cognition=CognitionBlock(inner_thought="Keep calm.", speech_intent="Greet", action_intent="Watch"),
        cognitions={
            npc_a.id: CognitionBlock(inner_thought="Keep calm.", speech_intent="Greet", action_intent="Watch"),
            npc_b.id: CognitionBlock(inner_thought="Secret plot!", speech_intent="None", action_intent="Hide"),
        },
        whispers=[
            CharacterWhisper(character_id=npc_a.id, character_name="Avery", raw_lines=["Watch the door."]),
            CharacterWhisper(character_id=npc_b.id, character_name="Bram", raw_lines=["Foreign secret."]),
        ],
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "turn_1"}),
        recalled_items=[],
        pov_actor_id=camp.persona_character_id,
    )
    t2_main = repo.save_turn_node(
        turn_id="turn_2_main",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Main descendant.",
        actor_id=npc_a.id,
        raw_prose="Main branch prose.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t1.world_snapshot.model_copy(update={"turn_id": "turn_2_main"}),
        recalled_items=[],
    )
    # Create sibling branch at depth 2 from t1
    repo.checkout_turn_branch(camp.id, t1.id, owner_id=user.id)
    t2_alt = repo.save_turn_node(
        turn_id="turn_2_alt",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Alt descendant.",
        actor_id=npc_b.id,
        raw_prose="Alternate branch prose.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t1.world_snapshot.model_copy(update={"turn_id": "turn_2_alt"}),
        recalled_items=[],
    )

    h_prefix = compute_pov_view_source_hash(t1, npc_a.id, ancestor_turns=[t0])
    h_with_main = compute_pov_view_source_hash(t1, npc_a.id, ancestor_turns=[t0, t2_main])
    h_with_alt = compute_pov_view_source_hash(t1, npc_a.id, ancestor_turns=[t0, t2_alt])
    assert h_prefix == h_with_main == h_with_alt

    # Mutating npc_b's foreign whisper & cognition does NOT change npc_a's source_hash
    t1_foreign_changed = t1.model_copy(
        update={
            "cognitions": {
                **t1.cognitions,
                npc_b.id: CognitionBlock(inner_thought="Different foreign secret!", speech_intent="", action_intent=""),
            },
            "whispers": [
                t1.whispers[0],
                CharacterWhisper(character_id=npc_b.id, character_name="Bram", raw_lines=["Changed secret."]),
            ],
        }
    )
    assert compute_pov_view_source_hash(t1_foreign_changed, npc_a.id, ancestor_turns=[t0]) == h_prefix

    # Mutating viewer whisper, prompt_version, or canonical prose DOES change source_hash
    t1_viewer_whisper = t1.model_copy(
        update={
            "whispers": [
                CharacterWhisper(character_id=npc_a.id, character_name="Avery", raw_lines=["Different cue."]),
            ]
        }
    )
    assert compute_pov_view_source_hash(t1_viewer_whisper, npc_a.id, ancestor_turns=[t0]) != h_prefix
    assert (
        compute_pov_view_source_hash(
            t1,
            npc_a.id,
            ancestor_turns=[t0],
            prompt_version=POV_REWRITE_PROMPT_VERSION + 1,
        )
        != h_prefix
    )

    # Mutating viewer CognitionBlock fields (feeling, recall, want, plan) changes source_hash
    for cog_field, cog_val in (
        ("feeling", "Tense by the doorway."),
        ("recall", "Remembered the dock code."),
        ("want", "Confront Bram immediately."),
        ("plan", "Signal the guard."),
    ):
        t1_cog_mut = t1.model_copy(
            update={
                "cognitions": {
                    **t1.cognitions,
                    npc_a.id: t1.cognitions[npc_a.id].model_copy(update={cog_field: cog_val}),
                }
            }
        )
        assert compute_pov_view_source_hash(t1_cog_mut, npc_a.id, ancestor_turns=[t0]) != h_prefix


def test_upsert_get_and_hydrate_pov_views_across_bundles_and_windows(tmp_path: Path) -> None:
    """Bundles, deltas, chapter turns, and unchaptered windows hydrate pov_views_by_turn_id for active POV."""
    repo = CantinaRepository(str(tmp_path / "hydrate.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Kael")
    persona = repo.create_persona(
        PersonaCreatePayload(name="Mira", persona_bio="Pilot", autonomous_profile=_make_profile()),
        owner_id=user.id,
    )
    camp = repo.create_campaign(
        name="Hydration Run",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id,
        opening_prose="*Engine hums.*",
        owner_id=user.id,
    )
    t0_id = camp.active_leaf_turn_id
    assert t0_id is not None
    t0 = repo.get_turn_node(t0_id)

    t1 = repo.save_turn_node(
        turn_id="turn_1",
        campaign_id=camp.id,
        parent_turn_id=t0_id,
        depth_index=1,
        user_message="Mira checks the fuel gauge.",
        actor_id=npc.id,
        raw_prose="Kael taps the cracked pressure dial.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "turn_1"}),
        recalled_items=[],
        pov_actor_id=camp.persona_character_id,
    )
    t2 = repo.save_turn_node(
        turn_id="turn_2",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Mira nods toward the airlock.",
        actor_id=npc.id,
        raw_prose="Kael unlocks the outer hatch.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t1.world_snapshot.model_copy(update={"turn_id": "turn_2"}),
        recalled_items=[],
        pov_actor_id=camp.persona_character_id,
    )
    t3 = repo.save_turn_node(
        turn_id="turn_3",
        campaign_id=camp.id,
        parent_turn_id=t2.id,
        depth_index=3,
        user_message="Mira steps outside.",
        actor_id=npc.id,
        raw_prose="Kael follows along the catwalk.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t2.world_snapshot.model_copy(update={"turn_id": "turn_3"}),
        recalled_items=[],
        pov_actor_id=camp.persona_character_id,
    )

    # Create closed chapter covering turn_1..turn_2 so both chapter_turns and unchaptered_window can be tested
    chap, _ = repo.chapters.create_campaign_chapter(
        camp.id,
        t2.id,
        owner_id=user.id,
        title="Airlock Check",
        novel_prose="Chapter prose.",
        generate=False,
    )

    # Validation guard: invalid witness_mode or mismatched turn_id raises DomainBadRequestError
    with pytest.raises(DomainBadRequestError):
        repo.upsert_turn_pov_view(
            camp.id,
            turn_id=t1.id,
            viewer_actor_id=npc.id,
            witness_mode="bogus",  # type: ignore[arg-type]
            source_hash="h",
        )
    with pytest.raises(DomainBadRequestError):
        repo.upsert_turn_pov_view(
            camp.id,
            turn_id="nonexistent_turn",
            viewer_actor_id=npc.id,
            witness_mode="witnessed",
            source_hash="h",
        )

    # Unwitnessed rows clamp pov_prose to None (zero stored prose)
    unw_row = repo.upsert_turn_pov_view(
        camp.id,
        turn_id=t1.id,
        viewer_actor_id=npc.id,
        witness_mode="unwitnessed",
        source_hash="h_unw",
        pov_prose="Should be nulled",
        pov_action_summary="Offscreen wait",
    )
    assert unw_row.pov_prose is None

    h2 = compute_pov_view_source_hash(t2, npc.id, witness_mode="witnessed", ancestor_turns=[t0, t1])
    h3 = compute_pov_view_source_hash(t3, npc.id, witness_mode="witnessed", ancestor_turns=[t0, t1, t2])
    repo.upsert_turn_pov_view(
        camp.id,
        turn_id=t2.id,
        viewer_actor_id=npc.id,
        witness_mode="witnessed",
        source_hash=h2,
        pov_prose="I unlocked the outer hatch for Mira.",
        pov_action_summary="Unlocked outer hatch",
        model_name="gemini-2.5-flash",
    )
    repo.upsert_turn_pov_view(
        camp.id,
        turn_id=t3.id,
        viewer_actor_id=npc.id,
        witness_mode="witnessed",
        source_hash=h3,
        pov_prose="I followed Mira out onto the catwalk.",
        pov_action_summary="Stepped onto catwalk",
        model_name="gemini-2.5-flash",
    )

    # While active POV is Mira (persona_character_id), Kael's POV views are NOT mixed in
    mira_bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert mira_bundle.pov_views_by_turn_id == {}

    # Switch active POV to Kael -> all bundles & windows project Kael's pov_views_by_turn_id
    switched = repo.switch_campaign_pov(camp.id, npc.id, skip_handover=True, owner_id=user.id)
    assert switched.pov_views_by_turn_id[t2.id].pov_prose == "I unlocked the outer hatch for Mira."
    assert switched.pov_views_by_turn_id[t3.id].pov_prose == "I followed Mira out onto the catwalk."
    # Canonical turn prose/user_message remain untouched
    canonical_t2 = next(t for t in switched.active_branch_turns if t.id == t2.id)
    assert canonical_t2.raw_prose == "Kael unlocks the outer hatch."
    assert canonical_t2.user_message == "Mira nods toward the airlock."

    slim = repo.get_slim_campaign_state_bundle(camp.id, owner_id=user.id)
    assert t3.id in slim.pov_views_by_turn_id

    delta = repo.get_campaign_turn_delta(camp.id, owner_id=user.id)
    assert delta.pov_views_by_turn_id[t2.id].pov_action_summary == "Unlocked outer hatch"

    chap_resp = repo.get_chapter_turns(camp.id, chap.id, owner_id=user.id)
    assert t2.id in chap_resp.pov_views_by_turn_id
    assert chap_resp.pov_views_by_turn_id[t1.id].pov_prose is None

    win_resp = repo.get_unchaptered_turns_window(camp.id, owner_id=user.id)
    assert t3.id in win_resp.pov_views_by_turn_id


def test_list_uncached_pov_replay_turns_scopes_and_witness_classification(tmp_path: Path) -> None:
    """list_uncached_pov_replay_turns filters native/unwitnessed/cached turns across scopes."""
    repo = CantinaRepository(str(tmp_path / "scopes.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world, locs = seed_linear_world(repo, owner_id=user.id, names=("Pier", "Market"))
    pier_id, market_id = locs[0].id, locs[1].id
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Juno")
    persona = repo.create_persona(
        PersonaCreatePayload(name="Tarin", persona_bio="Broker", autonomous_profile=_make_profile()),
        owner_id=user.id,
    )
    camp = repo.create_campaign(
        name="Scopes Run",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id,
        opening_prose="*Tide rolls in.*",
        owner_id=user.id,
    )
    assert camp.persona_character_id is not None
    t0_id = camp.active_leaf_turn_id
    assert t0_id is not None
    prev_turn = repo.get_turn_node(t0_id)

    # Create 6 turns: 1 offscreen (market), 2 in_transit (pier), 3 arrived (depth<=3), 4..6 witnessed at pier, 7 native to Juno
    turns_created = [prev_turn]
    for d in range(1, 8):
        tid = f"turn_{d}"
        juno_st = prev_turn.character_states[npc.id].model_copy(
            update={
                "turn_id": tid,
                "current_location_id": market_id if d == 1 else pier_id,
                "movement_plan": (
                    MovementPlan(mode="manual", target_location_ids=[market_id], status="moving", in_transit=True)
                    if d == 2
                    else None
                ),
                "join_meta": (
                    CharacterJoinMetadata(
                        joined_at_turn_id=tid,
                        joined_at_depth=3,
                        entry_mode="arrived",
                        join_location_id=pier_id,
                    )
                    if d == 3
                    else None
                ),
            }
        )
        p_st = prev_turn.character_states[camp.persona_character_id].model_copy(update={"turn_id": tid})
        snap = prev_turn.world_snapshot.model_copy(update={"turn_id": tid, "active_location_id": pier_id})
        t_node = repo.save_turn_node(
            turn_id=tid,
            campaign_id=camp.id,
            parent_turn_id=prev_turn.id,
            depth_index=d,
            user_message=f"Turn {d} input",
            actor_id=(npc.id if d == 7 else "__narrator__"),
            raw_prose=f"Turn {d} prose",
            cognition=CognitionBlock(skipped=True),
            pre_turn=PreTurnAnalysis(),
            world_snapshot=snap,
            character_state=juno_st,
            extra_character_states=[p_st],
            recalled_items=[],
            pov_actor_id=(npc.id if d == 7 else camp.persona_character_id),
        )
        turns_created.append(t_node)
        prev_turn = t_node

    assert classify_turn_witness_mode(turns_created[0], npc.id) == "native"
    assert classify_turn_witness_mode(turns_created[1], npc.id) == "unwitnessed"
    assert classify_turn_witness_mode(turns_created[2], npc.id) == "unwitnessed"
    assert classify_turn_witness_mode(turns_created[3], npc.id) == "unwitnessed"
    assert classify_turn_witness_mode(turns_created[4], npc.id) == "witnessed"
    assert classify_turn_witness_mode(turns_created[7], npc.id) == "native"

    # Switch POV to Juno; witnessed turns are turns 4, 5, 6
    repo.switch_campaign_pov(camp.id, npc.id, skip_handover=True, owner_id=user.id)

    # Mark turn_5 fresh in cache and turn_4 with stale source_hash
    h5 = compute_pov_view_source_hash(
        turns_created[5],
        npc.id,
        witness_mode="witnessed",
        ancestor_turns=turns_created[:5],
    )
    repo.upsert_turn_pov_view(
        camp.id,
        turn_id="turn_5",
        viewer_actor_id=npc.id,
        witness_mode="witnessed",
        source_hash=h5,
        pov_prose="Fresh cached turn 5.",
    )
    repo.upsert_turn_pov_view(
        camp.id,
        turn_id="turn_4",
        viewer_actor_id=npc.id,
        witness_mode="witnessed",
        source_hash="stale_hash",
        pov_prose="Stale turn 4.",
    )

    recent_uncached = repo.list_uncached_pov_replay_turns(
        camp.id, scope="recent_window", recent_limit=2, owner_id=user.id
    )
    assert [t.id for t in recent_uncached] == ["turn_6"]

    earlier_uncached = repo.list_uncached_pov_replay_turns(
        camp.id, scope="earlier_backfill", recent_limit=2, owner_id=user.id
    )
    assert [t.id for t in earlier_uncached] == ["turn_4"]

    all_uncached = repo.list_uncached_pov_replay_turns(
        camp.id, scope="all_from_cut", owner_id=user.id
    )
    assert [t.id for t in all_uncached] == ["turn_4", "turn_6"]


def test_zcc_roundtrip_turn_pov_views_and_legacy_absence_tolerance(tmp_path: Path) -> None:
    """ZCC export/import preserves remapped turn_pov_views and tolerates legacy archives without them."""
    repo = CantinaRepository(str(tmp_path / "zcc_src.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Orin")
    persona = repo.create_persona(
        PersonaCreatePayload(name="Lyra", persona_bio="Medic", autonomous_profile=_make_profile()),
        owner_id=user.id,
    )
    camp = repo.create_campaign(
        name="POV ZCC Run",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id,
        opening_prose="*Turn 0.*",
        owner_id=user.id,
    )
    t0_id = camp.active_leaf_turn_id
    assert t0_id is not None
    t0 = repo.get_turn_node(t0_id)
    t1 = repo.save_turn_node(
        turn_id="turn_1",
        campaign_id=camp.id,
        parent_turn_id=t0_id,
        depth_index=1,
        user_message="Lyra passes the kit.",
        actor_id=npc.id,
        raw_prose="Orin catches the medkit.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "turn_1"}),
        recalled_items=[],
        pov_actor_id=camp.persona_character_id,
    )
    h1 = compute_pov_view_source_hash(t1, npc.id, witness_mode="witnessed", ancestor_turns=[t0])
    repo.upsert_turn_pov_view(
        camp.id,
        turn_id=t1.id,
        viewer_actor_id=npc.id,
        witness_mode="witnessed",
        source_hash=h1,
        pov_prose="I caught the medkit Lyra tossed.",
        pov_action_summary="Caught medkit",
        model_name="gemini-2.5-flash",
    )
    repo.switch_campaign_pov(camp.id, npc.id, skip_handover=True, owner_id=user.id)

    zcc_path, _ = build_campaign_zcc_export_to_file(repo, camp.id, owner_id=user.id)
    with zipfile.ZipFile(zcc_path, "r") as zf:
        camps_raw = json.loads(zf.read("campaigns.json"))
        assert len(camps_raw[0]["turn_pov_views"]) == 1

    # Strip turn_pov_views before _inspect_zcc_archive consumes the staged export file
    legacy_zcc = tmp_path / "legacy_no_pov_views.zcc"
    with zipfile.ZipFile(zcc_path, "r") as zin, zipfile.ZipFile(legacy_zcc, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "campaigns.json":
                parsed = json.loads(data)
                parsed[0].pop("turn_pov_views", None)
                data = json.dumps(parsed).encode("utf-8")
            zout.writestr(item, data)

    # Import archive WITH turn_pov_views
    repo2 = CantinaRepository(str(tmp_path / "zcc_dst1.db"), media_dir=str(tmp_path / "m2"))
    repo2.init_db()
    u2 = seed_user(repo2)
    insp1 = _inspect_zcc_archive(repo2, source=zcc_path, user_id=u2.id, staged_token="tok_pv1")
    res1 = asyncio.run(commit_staged_import(repo2, ImportCommitRequest(staged_token=insp1.staged_token), u2.id))
    assert not res1.errors
    imp_camp1 = next(iter(repo2.list_campaigns(owner_id=u2.id)))
    bundle1 = repo2.get_campaign_state_bundle(imp_camp1.id, owner_id=u2.id)
    assert len(bundle1.pov_views_by_turn_id) == 1
    restored_view = next(iter(bundle1.pov_views_by_turn_id.values()))
    assert restored_view.pov_prose == "I caught the medkit Lyra tossed."
    assert restored_view.pov_action_summary == "Caught medkit"
    assert restored_view.turn_id != t1.id
    assert restored_view.viewer_actor_id == imp_camp1.active_pov_actor_id

    repo3 = CantinaRepository(str(tmp_path / "zcc_dst2.db"), media_dir=str(tmp_path / "m3"))
    repo3.init_db()
    u3 = seed_user(repo3)
    insp2 = _inspect_zcc_archive(repo3, source=legacy_zcc, user_id=u3.id, staged_token="tok_pv2")
    res2 = asyncio.run(commit_staged_import(repo3, ImportCommitRequest(staged_token=insp2.staged_token), u3.id))
    assert not res2.errors
    imp_camp2 = next(iter(repo3.list_campaigns(owner_id=u3.id)))
    bundle2 = repo3.get_campaign_state_bundle(imp_camp2.id, owner_id=u3.id)
    assert bundle2.pov_views_by_turn_id == {}


@pytest.mark.asyncio
async def test_simulation_truth_isolation_ignores_turn_pov_views_prose(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Phase 2 context assembly and Phase 5 clerk/episodic/vector indexing read canonical turn_nodes.raw_prose, never turn_pov_views.pov_prose."""
    from typing import Any

    from app.engine.context.assembler import assemble_four_zone_messages
    from app.engine.llm_client import llm_client
    from app.engine.phase5_clerk import run_phase5_post_turn_clerk
    from app.schemas.turn import (
        CharacterAgentDelta,
        EpisodicChunkLLMOutput,
        WorldPostTurnDelta,
    )

    repo = CantinaRepository(str(tmp_path / "sim_truth.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo, username="sim_truth_u", display_name="Sim Truth")
    world = seed_world(repo, owner_id=user.id)
    loc = world.locations[0]
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Kael")
    persona = repo.create_persona(
        PersonaCreatePayload(name="Mira", persona_bio="Pilot", autonomous_profile=_make_profile()),
        owner_id=user.id,
    )
    camp = repo.create_campaign(
        name="Sim Truth Run",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id,
        opening_prose="*Opening scene.*",
        owner_id=user.id,
    )
    b0 = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    t0 = b0.active_branch_turns[-1]
    assert camp.persona_character_id is not None

    t1 = repo.save_turn_node(
        turn_id="sim_t1",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Mira unlocks the freight gate.",
        actor_id=npc.id,
        pov_actor_id=camp.persona_character_id,
        raw_prose="Canonical dock exchange.",
        cognition=CognitionBlock(feeling="Alert"),
        pre_turn=PreTurnAnalysis(present_character_ids=[camp.persona_character_id, npc.id]),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "sim_t1"}),
        character_state=b0.character_states[npc.id].model_copy(update={"turn_id": "sim_t1"}),
        extra_character_states=[
            b0.character_states[camp.persona_character_id].model_copy(update={"turn_id": "sim_t1"})
        ],
        recalled_items=[],
    )

    sentinel = "POV_REWRITE_SENTINEL_NEVER_IN_SIM"
    repo.upsert_turn_pov_view(
        camp.id,
        turn_id=t1.id,
        viewer_actor_id=npc.id,
        witness_mode="witnessed",
        source_hash="h_sentinel",
        pov_prose=sentinel,
        pov_action_summary=sentinel,
    )
    switched = repo.switch_campaign_pov(camp.id, npc.id, skip_handover=True, owner_id=user.id)
    assert switched.pov_views_by_turn_id[t1.id].pov_prose == sentinel

    # Phase 2 prompt assembly ignores turn_pov_views.pov_prose completely
    msgs = assemble_four_zone_messages(
        world=world,
        character=switched.character_records[camp.persona_character_id],
        branch_turns=switched.active_branch_turns,
        episodic_chunks=[],
        active_location=loc,
        neighbors=switched.neighbor_locations,
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        user_message="Follow-up action.",
        present_characters=[switched.character_records[camp.persona_character_id]],
        character_name_map={cid: r.name for cid, r in switched.character_records.items()},
        is_solo=False,
        persona_snapshot=switched.campaign.persona_snapshot,
        current_player_state=switched.current_persona_turn_state,
        active_pov_actor_id=npc.id,
        persona_character_id=camp.persona_character_id,
        pov_actor_record=npc,
    )
    all_p2_text = "\n".join(m["content"] for m in msgs)
    assert "Canonical dock exchange." in all_p2_text
    assert sentinel not in all_p2_text

    # Phase 5 clerk & episodic chunk indexing also ignore turn_pov_views.pov_prose
    seen_clerk_prompts: list[str] = []

    async def fake_clerk_llm(messages: list[dict[str, str]], response_model: type[Any], **_kw: Any) -> Any:
        seen_clerk_prompts.extend(m["content"] for m in messages)
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=2, transition_type="stay")
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(mood_label="Alert")
        if response_model is EpisodicChunkLLMOutput:
            return EpisodicChunkLLMOutput(title="Dock", synopsis="Dock exchange.", summary="Canonical summary.")
        return response_model()

    async def fake_clerk_text(messages: list[dict[str, str]], **_kw: Any) -> str:
        seen_clerk_prompts.extend(m["content"] for m in messages)
        return "Canonical dock summary."

    monkeypatch.setattr(llm_client, "complete_structured", fake_clerk_llm)
    monkeypatch.setattr("app.engine.phase5_clerk.llm_client.complete_structured", fake_clerk_llm)
    monkeypatch.setattr(llm_client, "complete_text", fake_clerk_text)
    monkeypatch.setattr("app.engine.phase5_clerk.llm_client.complete_text", fake_clerk_text)

    t2 = repo.save_turn_node(
        turn_id="sim_t2",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Kael checks the bolts.",
        actor_id=camp.persona_character_id,
        pov_actor_id=npc.id,
        raw_prose="Mira watches Kael test the bolts.",
        cognition=CognitionBlock(feeling="Steady"),
        pre_turn=PreTurnAnalysis(present_character_ids=[camp.persona_character_id, npc.id]),
        world_snapshot=t1.world_snapshot.model_copy(update={"turn_id": "sim_t2"}),
        character_state=switched.character_states[camp.persona_character_id].model_copy(update={"turn_id": "sim_t2"}),
        extra_character_states=[switched.character_states[npc.id].model_copy(update={"turn_id": "sim_t2"})],
        recalled_items=[],
    )
    await run_phase5_post_turn_clerk(
        repo=repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=switched.character_records[camp.persona_character_id],
        completed_turn=t2,
        active_location=loc,
        neighbors=switched.neighbor_locations,
        present_characters=[switched.character_records[camp.persona_character_id]],
        all_participants=[switched.character_records[camp.persona_character_id], npc],
        working_memory_turns=1,
        persona_snapshot=switched.campaign.persona_snapshot,
        pov_actor_id=npc.id,
        persona_character_id=camp.persona_character_id,
    )
    assert all(sentinel not in p for p in seen_clerk_prompts)

    conn = repo._connect()
    try:
        ep_rows = conn.execute(
            "SELECT title, synopsis_text, summary_text FROM episodic_chunks WHERE campaign_id = ?",
            (camp.id,),
        ).fetchall()
        vec_rows = conn.execute(
            "SELECT title, content FROM vector_entries WHERE campaign_id = ?",
            (camp.id,),
        ).fetchall()
    finally:
        conn.close()
    assert all(sentinel not in " ".join(str(x) for x in r) for r in ep_rows)
    assert all(sentinel not in " ".join(str(x) for x in r) for r in vec_rows)


def test_zcc_whispers_source_hash_recomputation_and_pre_epic_sentinels(
    tmp_path: Path,
) -> None:
    """ZCC remaps whispers_json, recomputes turn_pov_views.source_hash, and imports pre-epic sentinel-laden archives."""
    from app.schemas.party import PartyRecord

    repo1 = CantinaRepository(str(tmp_path / "src_zcc.db"), media_dir=str(tmp_path / "media1"))
    repo1.init_db()
    u1 = seed_user(repo1, username="zcc_src_u", display_name="Src User")
    world = seed_world(repo1, owner_id=u1.id)
    npc = seed_character(repo1, owner_id=u1.id, world_id=world.id, name="Orin")
    persona = repo1.create_persona(
        PersonaCreatePayload(name="Lyra", persona_bio="Medic", autonomous_profile=_make_profile()),
        owner_id=u1.id,
    )
    camp = repo1.create_campaign(
        name="Whispers & Hashes Run",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id,
        opening_prose="*Turn 0.*",
        owner_id=u1.id,
    )
    t0_id = camp.active_leaf_turn_id
    assert t0_id is not None
    t0 = repo1.get_turn_node(t0_id)
    t1 = repo1.save_turn_node(
        turn_id="zcc_t1",
        campaign_id=camp.id,
        parent_turn_id=t0_id,
        depth_index=1,
        user_message='@Orin: "Check the lock."',
        actor_id=npc.id,
        pov_actor_id=camp.persona_character_id,
        raw_prose="Orin inspects the lock.",
        cognition=CognitionBlock(skipped=True),
        whispers=[CharacterWhisper(character_id=npc.id, character_name="Orin", raw_lines=['@Orin: "Check the lock."'])],
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "zcc_t1"}),
        recalled_items=[],
    )
    h1 = compute_pov_view_source_hash(t1, npc.id, witness_mode="witnessed", ancestor_turns=[t0])
    repo1.upsert_turn_pov_view(
        camp.id,
        turn_id=t1.id,
        viewer_actor_id=npc.id,
        witness_mode="witnessed",
        source_hash=h1,
        pov_prose="I checked the lock.",
        pov_action_summary="Checked the lock.",
    )
    repo1.switch_campaign_pov(camp.id, npc.id, skip_handover=True, owner_id=u1.id)

    zcc_path, _ = build_campaign_zcc_export_to_file(repo1, camp.id, owner_id=u1.id)

    # Create pre-epic archive BEFORE _inspect_zcc_archive consumes zcc_path
    pre_epic_zcc = tmp_path / "pre_epic_sentinels.zcc"
    with zipfile.ZipFile(zcc_path, "r") as zin, zipfile.ZipFile(pre_epic_zcc, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "campaigns.json":
                camps_json = json.loads(data)
                c0 = camps_json[0]
                for k in ("persona_character_id", "active_pov_actor_id", "pov_replay_mode", "pov_cut_anchor_turn_id", "turn_pov_views"):
                    c0.pop(k, None)
                c0.pop("persona_character", None)
                if isinstance(c0.get("persona_snapshot"), dict):
                    c0["persona_snapshot"].pop("autonomous_profile", None)
                c0["appointments"] = [
                    {
                        "id": "appt_leg_1",
                        "location_id": world.locations[0].id,
                        "scheduled_arrival_at": "2026-01-01 12:00",
                        "attendees": [{"kind": "player"}, {"kind": "character", "character_id": npc.id}],
                        "status": "scheduled",
                    }
                ]
                from typing import Any

                for t_obj in c0.get("turns", []):
                    t_obj.pop("pov_actor_id", None)
                p_obj = PartyRecord(
                    id="p_leg",
                    name="Legacy Party",
                    member_ids=["player", npc.id],
                    leader_id="player",
                    location_id=world.locations[0].id,
                )
                for snap_obj in c0.get("world_state_snapshots", []):
                    snap_obj["parties_json"] = json.dumps([p_obj.model_dump()])
                kept_cs: list[dict[str, Any]] = []
                for cs_obj in c0.get("character_states", []):
                    if cs_obj["character_id"] == camp.persona_character_id:
                        continue
                    cs_obj.pop("actor_disclosures_json", None)
                    cs_obj.pop("actor_disclosure_provenance_json", None)
                    cs_obj["relationship_notes_json"] = json.dumps({"user": "Trusted ally"})
                    cs_obj["unlocked_persona_keys_json"] = json.dumps(["secret_age"])
                    cs_obj["persona_knowledge_provenance_json"] = json.dumps(
                        {"secret_age": {"unlocked_at_turn_id": cs_obj["turn_id"], "learned_from": "player"}}
                    )
                    cs_obj["affective_state_json"] = json.dumps(
                        {
                            "relations": {
                                "user": {
                                    "target_id": "user",
                                    "warmth": 0.4,
                                    "trust": 0.5,
                                    "respect": 0.3,
                                    "power": 0.0,
                                    "grievance": 0.0,
                                    "obligation": 0.0,
                                }
                            }
                        }
                    )
                    kept_cs.append(cs_obj)
                c0["character_states"] = kept_cs
                data = json.dumps(camps_json).encode("utf-8")
            zout.writestr(item, data)

    # 1. Import into another user's repo -> whispers_json remapped & turn_pov_views.source_hash recomputed
    repo2 = CantinaRepository(str(tmp_path / "dst_zcc.db"), media_dir=str(tmp_path / "media2"))
    repo2.init_db()
    u2 = seed_user(repo2, username="zcc_dst_u", display_name="Dst User")
    insp = _inspect_zcc_archive(repo2, source=zcc_path, user_id=u2.id, staged_token="tok_whisp_hash")
    res = asyncio.run(
        commit_staged_import(
            repo2,
            ImportCommitRequest(staged_token=insp.staged_token, import_persona_as_standalone=False),
            u2.id,
        )
    )
    assert not res.errors
    imp_camp = next(iter(repo2.list_campaigns(owner_id=u2.id)))
    imp_bundle = repo2.get_campaign_state_bundle(imp_camp.id, owner_id=u2.id)
    imp_t0, imp_t1 = imp_bundle.active_branch_turns[0], imp_bundle.active_branch_turns[1]
    imp_npc_id = imp_camp.active_pov_actor_id
    assert imp_npc_id is not None and imp_npc_id != npc.id
    assert imp_t1.whispers[0].character_id == imp_npc_id
    expected_hash = compute_pov_view_source_hash(
        imp_t1,
        imp_npc_id,
        witness_mode="witnessed",
        ancestor_turns=[imp_t0],
        persona_character_id=imp_camp.persona_character_id,
    )
    assert imp_bundle.pov_views_by_turn_id[imp_t1.id].source_hash == expected_hash
    assert imp_bundle.pov_views_by_turn_id[imp_t1.id].source_hash != h1

    # 2. Pre-epic sentinel-laden .zcc archive (lacks persona_character_id/active_pov_actor_id/pov_actor_id/pov_replay_mode/actor_disclosures/autonomous_profile,
    #    and contains "player"/"user" sentinels in parties/appointments/relationship_notes/care_state/unlocked_persona_keys)

    repo3 = CantinaRepository(str(tmp_path / "dst_pre_epic.db"), media_dir=str(tmp_path / "media3"))
    repo3.init_db()
    u3 = seed_user(repo3, username="zcc_pre_u", display_name="Pre Epic User")
    insp_pre = _inspect_zcc_archive(repo3, source=pre_epic_zcc, user_id=u3.id, staged_token="tok_pre_epic")
    res_pre = asyncio.run(commit_staged_import(repo3, ImportCommitRequest(staged_token=insp_pre.staged_token), u3.id))
    assert not res_pre.errors
    pre_camp = next(iter(repo3.list_campaigns(owner_id=u3.id)))
    assert pre_camp.pov_replay_mode == "replay"
    assert pre_camp.persona_character_id is not None
    assert pre_camp.active_pov_actor_id == pre_camp.persona_character_id
    pre_bundle = repo3.get_campaign_state_bundle(pre_camp.id, owner_id=u3.id)
    assert pre_bundle.current_world_snapshot.parties[0].member_ids[0] == pre_camp.persona_character_id
    pre_npc_id = pre_camp.participant_character_ids[0]
    pre_npc_st = pre_bundle.character_states[pre_npc_id]
    assert pre_camp.persona_character_id in pre_npc_st.relationship_notes
    assert "user" not in pre_npc_st.relationship_notes
    assert pre_npc_st.care_state is not None and pre_camp.persona_character_id in pre_npc_st.care_state.relations


def test_zcc_cross_user_campaign_persona_binary_media_roundtrip(
    tmp_path: Path,
) -> None:
    """Cross-user .zcc campaign import preserves campaign_persona binary portrait & gallery files on disk even when import_persona_as_standalone=False."""
    import io
    from PIL import Image
    from app.db.repos.media_assets import build_asset_url
    from app.schemas.character import GalleryImage
    from app.security.media_path import safe_resolve_asset_file_path

    repo1 = CantinaRepository(str(tmp_path / "src_media.db"), media_dir=str(tmp_path / "media1"))
    repo1.init_db()
    u1 = seed_user(repo1, username="zcc_media_src_u", display_name="Src Media User")
    world = seed_world(repo1, owner_id=u1.id)
    npc = seed_character(repo1, owner_id=u1.id, world_id=world.id, name="Orin")
    persona = repo1.create_persona(
        PersonaCreatePayload(name="Lyra", persona_bio="Medic", autonomous_profile=_make_profile()),
        owner_id=u1.id,
    )

    buf_p = io.BytesIO()
    Image.new("RGB", (32, 32), color="blue").save(buf_p, format="WEBP")
    p_bytes = buf_p.getvalue()
    p_aid = "por_zcc_test1"
    p_file = safe_resolve_asset_file_path(repo1.media_dir, "images", f"{p_aid}.webp")
    p_file.parent.mkdir(parents=True, exist_ok=True)
    p_file.write_bytes(p_bytes)
    repo1.register_media_asset(
        asset_id=p_aid,
        owner_id=u1.id,
        entity_scope="persona",
        media_type="image",
        role="portrait",
        filename=f"{p_aid}.webp",
        mime_type="image/webp",
        byte_size=len(p_bytes),
    )
    repo1.update_persona_portrait(persona.id, build_asset_url(p_aid), owner_id=u1.id)

    buf_g = io.BytesIO()
    Image.new("RGB", (32, 32), color="green").save(buf_g, format="WEBP")
    g_bytes = buf_g.getvalue()
    g_aid = "img_zcc_test1"
    g_file = safe_resolve_asset_file_path(repo1.media_dir, "images", f"{g_aid}.webp")
    g_file.write_bytes(g_bytes)
    repo1.register_media_asset(
        asset_id=g_aid,
        owner_id=u1.id,
        entity_scope="persona",
        media_type="image",
        role="album",
        filename=f"{g_aid}.webp",
        mime_type="image/webp",
        byte_size=len(g_bytes),
    )
    repo1.update_persona_gallery(
        persona.id,
        [GalleryImage(id=g_aid, url=build_asset_url(g_aid), caption="Clinic", created_at="2026-01-01T00:00:00Z")],
        owner_id=u1.id,
    )

    camp = repo1.create_campaign(
        name="Media Run",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id,
        opening_prose="*Turn 0.*",
        owner_id=u1.id,
    )
    zcc_path, _ = build_campaign_zcc_export_to_file(repo1, camp.id, owner_id=u1.id)

    repo2 = CantinaRepository(str(tmp_path / "dst_media.db"), media_dir=str(tmp_path / "media2"))
    repo2.init_db()
    u2 = seed_user(repo2, username="zcc_media_dst_u", display_name="Dst Media User")
    insp = _inspect_zcc_archive(repo2, source=zcc_path, user_id=u2.id, staged_token="tok_media_xuser")
    res = asyncio.run(
        commit_staged_import(
            repo2,
            ImportCommitRequest(staged_token=insp.staged_token, import_persona_as_standalone=False),
            u2.id,
        )
    )
    assert not res.errors
    imp_camp = next(iter(repo2.list_campaigns(owner_id=u2.id)))
    imp_bundle = repo2.get_campaign_state_bundle(imp_camp.id, owner_id=u2.id)
    assert imp_camp.persona_character_id is not None
    assert imp_camp.persona_snapshot is not None
    assert imp_camp.persona_snapshot.portrait_url is not None
    assert len(imp_camp.persona_snapshot.gallery) == 1
    imp_p_char = imp_bundle.character_records[imp_camp.persona_character_id]
    assert imp_p_char.portraits.get("default") == imp_camp.persona_snapshot.portrait_url
    assert len(imp_p_char.gallery) == 1
    imp_p_aid = imp_camp.persona_snapshot.portrait_url.rsplit("/", 1)[-1]
    imp_g_aid = imp_camp.persona_snapshot.gallery[0].url.rsplit("/", 1)[-1]
    assert safe_resolve_asset_file_path(repo2.media_dir, "images", f"{imp_p_aid}.webp").is_file()
    assert safe_resolve_asset_file_path(repo2.media_dir, "images", f"{imp_g_aid}.webp").is_file()


def test_chapter_turns_and_slim_stubs_handle_in_transit_routine_plan(tmp_path: Path) -> None:
    """Slim character stubs with mode='routine' and in_transit=True must not fail MovementPlan validation."""
    from app.db.repos.turns.slim_projections import (
        hydrate_slim_turn_character_stubs_from_rows,
        slim_character_state_stub,
    )
    from app.schemas.party import MovementPlan, RouteStop, RoutineEntry

    repo = CantinaRepository(str(tmp_path / "routine_stub.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    loc_a = world.locations[0].id
    loc_b = world.locations[1].id if len(world.locations) > 1 else loc_a
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Lilly")
    persona = repo.create_persona(
        PersonaCreatePayload(name="Jake", persona_bio="Student", autonomous_profile=_make_profile()),
        owner_id=user.id,
    )
    camp = repo.create_campaign(
        name="Routine Stub Check",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id,
        opening_prose="*Opening.*",
        owner_id=user.id,
    )
    t0_id = camp.active_leaf_turn_id
    assert t0_id is not None
    t0 = repo.get_turn_node(t0_id)

    routine_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="08:00", location_id=loc_b)],
        route_stops=[RouteStop(location_id=loc_b)],
        in_transit=True,
        in_transit_from_location_id=loc_a,
        in_transit_to_location_id=loc_b,
    )
    t1 = repo.save_turn_node(
        turn_id="turn_routine_1",
        campaign_id=camp.id,
        parent_turn_id=t0_id,
        depth_index=1,
        user_message="Walks down the hall.",
        actor_id=npc.id,
        raw_prose="Lilly passes by.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "turn_routine_1"}),
        character_state=t0.character_states[npc.id].model_copy(
            update={"turn_id": "turn_routine_1", "movement_plan": routine_plan}
        ),
        recalled_items=[],
        pov_actor_id=camp.persona_character_id,
    )
    t2 = repo.save_turn_node(
        turn_id="turn_routine_2",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Continues.",
        actor_id=npc.id,
        raw_prose="Still moving.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t1.world_snapshot.model_copy(update={"turn_id": "turn_routine_2"}),
        recalled_items=[],
        pov_actor_id=camp.persona_character_id,
    )
    chap, _ = repo.chapters.create_campaign_chapter(
        camp.id,
        t1.id,
        owner_id=user.id,
        title="Morning Routine",
    )

    stub = slim_character_state_stub(t1.character_states[npc.id])
    assert stub.movement_plan is not None
    assert stub.movement_plan.in_transit is True
    assert stub.movement_plan.mode == "manual"

    hydrate_slim_turn_character_stubs_from_rows(
        [t1],
        [
            {
                "turn_id": t1.id,
                "character_id": npc.id,
                "current_location_id": loc_a,
                "join_meta_json": None,
                "movement_plan_json": routine_plan.model_dump_json(),
            }
        ],
    )
    assert t1.character_states[npc.id].movement_plan is not None
    assert t1.character_states[npc.id].movement_plan.in_transit is True

    chap_resp = repo.get_chapter_turns(camp.id, chap.id, owner_id=user.id)
    assert [t.id for t in chap_resp.turns] == [t0_id, t1.id]
    assert chap_resp.turns[1].character_states[npc.id].movement_plan is not None
    assert chap_resp.turns[1].character_states[npc.id].movement_plan.in_transit is True
    assert t2.id != t1.id
