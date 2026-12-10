"""Comprehensive backend tests for pre-populated character default routines."""

from __future__ import annotations

import io
import json
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db.migrations.registry import MigrationContext
from app.db.migrations.versions.m0006_character_default_routine import MIGRATION
from app.db.repository import CantinaRepository
from app.db.seed_updates import _remap_characters_for_updated_world
from app.engine.workspace_gm.asset_proposals import apply_asset_proposal, build_asset_proposal
from app.engine.workspace_gm.context_builder import serialize_character_detail
from app.engine.workspace_gm.proposals_common import compute_character_snapshot_hash
from app.schemas.character import BaselinePsyche, CharacterUpdatePayload, CharacterWizardDraft
from app.schemas.import_export import ImportCommitRequest
from app.schemas.party import (
    CharacterDefaultRoutineSpec,
    MovementLinkOverride,
    RoutineEntry,
)
from app.schemas.persona import PersonaCreatePayload
from app.schemas.world import (
    LocationEdgeDraft,
    LocationNodeDraft,
    WorldGlobalRules,
    WorldUpdatePayload,
)
from app.services.import_export_service import (
    build_zcc_export,
    commit_staged_import,
    inspect_uploaded_file,
)
from tests.factories import seed_user, seed_world


def _make_draft(
    name: str,
    *,
    default_starting_location_id: str | None = None,
    default_routine: CharacterDefaultRoutineSpec | None = None,
) -> CharacterWizardDraft:
    return CharacterWizardDraft(
        name=name,
        default_starting_location_id=default_starting_location_id,
        default_routine=default_routine,
        tagline="Night-shift courier.",
        core_persona="Methodical, quiet, and punctual.",
        initial_message="*Checks pocket watch.*",
        baseline_psyche=BaselinePsyche(
            mood_label="Focused",
            valence=0.1,
            arousal=0.3,
            core_drive="Deliver on schedule",
            core_fear="Exposure",
            default_want="Keep moving",
            default_plan="Stick to the route",
        ),
    )


def _seed_clocked_world(repo: CantinaRepository, owner_id: str, name: str = "Clockhaven"):
    return seed_world(
        repo,
        owner_id=owner_id,
        name=name,
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Station Hub",
                summary="Main concourse",
                description="Busy plaza.",
                is_starting_location=True,
                is_hub=True,
            ),
            LocationNodeDraft(
                key="cafe",
                name="Corner Cafe",
                summary="Coffee stall",
                description="Warm steam.",
                is_character_starting_location=True,
            ),
            LocationNodeDraft(
                key="office",
                name="Ops Office",
                summary="Dispatch room",
                description="Consoles.",
                is_character_starting_location=False,
            ),
            LocationNodeDraft(
                key="vault",
                name="Secret Vault",
                summary="Hidden backroom",
                description="Classified.",
                is_character_starting_location=False,
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub",
                to_key="cafe",
                direction_label="East",
                reverse_direction_label="West",
                compass_direction="E",
                distance_meters=500,
            ),
            LocationEdgeDraft(
                from_key="cafe",
                to_key="office",
                direction_label="North",
                reverse_direction_label="South",
                compass_direction="N",
                distance_meters=500,
                is_blocked=True,
            ),
            LocationEdgeDraft(
                from_key="office",
                to_key="vault",
                direction_label="Hidden Hatch",
                reverse_direction_label="Up",
                compass_direction="N",
                distance_meters=300,
                is_secret=True,
            ),
        ],
        global_rules=WorldGlobalRules(
            genre="Cyberpunk",
            tone="Grounded",
            setting_overview="Clocked metro sector.",
            tech_or_magic_rules="Standard",
            starting_timestamp="2084-06-15 08:00",
        ),
    )


def _loc(world, name: str):
    return next(l for l in world.locations if l.name == name)


def test_m0006_migration_is_idempotent(tmp_path: Path) -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE characters (id TEXT PRIMARY KEY, world_id TEXT NULL)")
    MIGRATION.up(MigrationContext(conn=conn, media_dir=tmp_path))
    MIGRATION.up(MigrationContext(conn=conn, media_dir=tmp_path))
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(characters)").fetchall()}
    assert "default_routine_json" in cols
    conn.close()


def test_character_default_routine_crud_fields_set_and_cow_media_fork(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo)
    w1 = _seed_clocked_world(empty_repo, user.id, "World One")
    w2 = _seed_clocked_world(empty_repo, user.id, "World Two")
    hub = _loc(w1, "Station Hub")
    cafe = _loc(w1, "Corner Cafe")
    office = _loc(w1, "Ops Office")
    vault = _loc(w1, "Secret Vault")

    routine = CharacterDefaultRoutineSpec(
        routine_entries=[
            RoutineEntry(
                target_time="09:00",
                location_id=cafe.id,
                label="Morning espresso",
                days_of_week=[0, 1, 2, 3, 4],
            ),
            RoutineEntry(
                target_time="09:00",
                location_id=hub.id,
                label="Weekend patrol",
                days_of_week=[5, 6],
            ),
            RoutineEntry(
                target_time="22:00",
                location_id=vault.id,
                label="Drop off ledger",
            ),
        ],
        unit_speed_modifier=1.5,
        known_secret_links=[
            MovementLinkOverride(from_location_id=office.id, to_location_id=vault.id, bidirectional=True)
        ],
        bypass_blocked_links=[
            MovementLinkOverride(from_location_id=cafe.id, to_location_id=office.id, bidirectional=True)
        ],
    )

    # 1. Cross-world location on create raises ValueError
    with pytest.raises(ValueError, match="not a valid base location"):
        empty_repo.create_character_from_draft(
            _make_draft(
                "BadLoc",
                default_routine=CharacterDefaultRoutineSpec(
                    routine_entries=[RoutineEntry(target_time="08:00", location_id=_loc(w2, "Station Hub").id)]
                ),
            ),
            world_id=w1.id,
            owner_id=user.id,
        )

    # 1b. Cross-world known_secret_links endpoint raises ValueError
    with pytest.raises(ValueError, match="outside world"):
        empty_repo.create_character_from_draft(
            _make_draft(
                "BadOverride",
                default_routine=CharacterDefaultRoutineSpec(
                    routine_entries=[RoutineEntry(target_time="08:00", location_id=hub.id)],
                    known_secret_links=[
                        MovementLinkOverride(
                            from_location_id=office.id,
                            to_location_id=_loc(w2, "Secret Vault").id,
                            bidirectional=True,
                        )
                    ],
                ),
            ),
            world_id=w1.id,
            owner_id=user.id,
        )

    # 2. Standalone character rejects default_routine
    with pytest.raises(ValueError, match="without an assigned world"):
        empty_repo.create_character_from_draft(
            _make_draft("Standalone", default_routine=routine),
            world_id=None,
            owner_id=user.id,
        )

    # 3. Create linked character with weekday/secret routine and overrides
    char = empty_repo.create_character_from_draft(
        _make_draft("Mira", default_starting_location_id=cafe.id, default_routine=routine),
        world_id=w1.id,
        owner_id=user.id,
    )
    assert char.default_routine is not None
    assert len(char.default_routine.routine_entries) == 3
    assert char.default_routine.routine_entries[0].days_of_week == [0, 1, 2, 3, 4]
    assert char.default_routine.unit_speed_modifier == 1.5
    assert len(char.default_routine.known_secret_links) == 1
    assert len(char.default_routine.bypass_blocked_links) == 1

    # 4. Partial update omitting default_routine on same world preserves it
    updated_same = empty_repo.update_character(
        char.id,
        CharacterUpdatePayload(
            world_id=w1.id,
            name="Mira V2",
            tagline=char.tagline,
            core_persona=char.core_persona,
            baseline_psyche=char.baseline_psyche,
        ),
        owner_id=user.id,
    )
    assert updated_same.default_routine is not None
    assert len(updated_same.default_routine.routine_entries) == 3

    # 5. Media-edit CoW fork preserves default_routine when character is used by a campaign
    persona = empty_repo.create_persona(PersonaCreatePayload(name="Player"), user.id)
    empty_repo.create_campaign(
        name="Pin Campaign",
        world_id=w1.id,
        character_id=char.id,
        character_ids=[char.id],
        persona_id=persona.id,
        owner_id=user.id,
    )
    forked_id = empty_repo._ensure_writable_character_id(char.id, owner_id=user.id)
    assert forked_id != char.id
    forked_media = empty_repo.get_character(forked_id, owner_id=user.id)
    assert forked_media.default_routine is not None
    assert len(forked_media.default_routine.routine_entries) == 3

    # 6. Switching to a different world clears default_routine cleanly
    moved = empty_repo.update_character(
        forked_media.id,
        CharacterUpdatePayload(
            world_id=w2.id,
            name=forked_media.name,
            tagline=forked_media.tagline,
            core_persona=forked_media.core_persona,
            baseline_psyche=forked_media.baseline_psyche,
        ),
        owner_id=user.id,
    )
    assert moved.default_routine is None


@pytest.mark.asyncio
async def test_world_edit_cow_remapping_version_restore_and_workspace_gm(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo)
    world = _seed_clocked_world(empty_repo, user.id, "Remap Sector")
    hub = _loc(world, "Station Hub")
    cafe = _loc(world, "Corner Cafe")
    office = _loc(world, "Ops Office")
    vault = _loc(world, "Secret Vault")

    routine = CharacterDefaultRoutineSpec(
        routine_entries=[
            RoutineEntry(target_time="13:00", location_id=office.id, label="Shift"),
            RoutineEntry(target_time="22:00", location_id=vault.id, label="Vault"),
        ],
        unit_speed_modifier=1.25,
        known_secret_links=[
            MovementLinkOverride(from_location_id=office.id, to_location_id=vault.id, bidirectional=True)
        ],
    )
    char = empty_repo.create_character_from_draft(
        _make_draft("Corin", default_starting_location_id=cafe.id, default_routine=routine),
        world_id=world.id,
        owner_id=user.id,
    )

    # Workspace GM context & snapshot hash & unrelated proposal preserve default_routine
    detail = serialize_character_detail(char, world=world)
    assert detail["default_routine"] is not None
    assert len(detail["default_routine"]["stops"]) == 2
    h1 = compute_character_snapshot_hash(char)
    prop, _ = build_asset_proposal(
        empty_repo,
        user,
        kind="character",
        id_or_name=char.id,
        summary="Polish tagline",
        patches=[{"field": "tagline", "op": "set", "value": "Updated courier", "rationale": "Clearer."}],
    )
    await apply_asset_proposal(empty_repo, user, prop, selected_items=[prop.changes[0]], edited_values={})
    after_gm = empty_repo.get_character(char.id, owner_id=user.id)
    assert compute_character_snapshot_hash(after_gm) != h1
    assert after_gm.default_routine is not None
    assert len(after_gm.default_routine.routine_entries) == 2

    # World CoW fork (used by campaign) remaps all location IDs onto the new world
    persona = empty_repo.create_persona(PersonaCreatePayload(name="Player"), user.id)
    other = empty_repo.create_character_from_draft(_make_draft("Other"), world_id=world.id, owner_id=user.id)
    empty_repo.create_campaign(
        name="Active",
        world_id=world.id,
        character_id=other.id,
        character_ids=[other.id],
        persona_id=persona.id,
        owner_id=user.id,
    )
    forked_world = empty_repo.update_world(
        world.id,
        WorldUpdatePayload(
            name="Remap Sector Rev2",
            global_rules=world.global_rules,
            containers=world.containers,
            locations=world.locations,
            edges=world.edges,
            lore_nodes=world.lore_nodes,
        ),
        owner_id=user.id,
    )
    assert forked_world.id != world.id
    reloaded = empty_repo.get_character(char.id, owner_id=user.id)
    assert reloaded.world_id == forked_world.id
    assert reloaded.default_routine is not None
    new_loc_ids = {l.id for l in forked_world.locations}
    assert all(e.location_id in new_loc_ids for e in reloaded.default_routine.routine_entries)
    assert all(
        ov.from_location_id in new_loc_ids and ov.to_location_id in new_loc_ids
        for ov in reloaded.default_routine.known_secret_links
    )

    # In-place deletion of Secret Vault prunes the vault stop and its secret link override
    new_vault = _loc(forked_world, "Secret Vault")
    trimmed_world = empty_repo.update_world(
        forked_world.id,
        WorldUpdatePayload(
            name=forked_world.name,
            global_rules=forked_world.global_rules,
            containers=forked_world.containers,
            locations=[l for l in forked_world.locations if l.id != new_vault.id],
            edges=[e for e in forked_world.edges if new_vault.id not in (e.from_location_id, e.to_location_id)],
            lore_nodes=forked_world.lore_nodes,
        ),
        owner_id=user.id,
    )
    after_prune = empty_repo.get_character(char.id, owner_id=user.id)
    assert after_prune.default_routine is not None
    assert len(after_prune.default_routine.routine_entries) == 1
    assert after_prune.default_routine.known_secret_links == []

    # Version restore against a world where the version's stop was deleted in-place prunes to None
    trimmed_office = _loc(trimmed_world, "Ops Office")
    v2_char = empty_repo.update_character(
        char.id,
        CharacterUpdatePayload(
            world_id=trimmed_world.id,
            name=after_prune.name,
            tagline=after_prune.tagline,
            core_persona=after_prune.core_persona,
            baseline_psyche=after_prune.baseline_psyche,
            default_routine=CharacterDefaultRoutineSpec(
                routine_entries=[RoutineEntry(target_time="13:00", location_id=trimmed_office.id, label="Shift")]
            ),
        ),
        owner_id=user.id,
    )
    only_hub = _loc(trimmed_world, "Station Hub")
    only_cafe = _loc(trimmed_world, "Corner Cafe")
    kept_edges = [
        e
        for e in trimmed_world.edges
        if e.from_location_id in {only_hub.id, only_cafe.id}
        and e.to_location_id in {only_hub.id, only_cafe.id}
    ]
    empty_repo.update_world(
        trimmed_world.id,
        WorldUpdatePayload(
            name=trimmed_world.name,
            global_rules=trimmed_world.global_rules,
            containers=trimmed_world.containers,
            locations=[only_hub, only_cafe],
            edges=kept_edges,
            lore_nodes=trimmed_world.lore_nodes,
        ),
        owner_id=user.id,
    )
    restored = empty_repo.restore_character_version(char.id, v2_char.version, owner_id=user.id)
    assert restored.default_routine is None

    # Deleting ALL remaining routine stops during in-place update prunes default_routine to None
    p_char = empty_repo.create_character_from_draft(
        _make_draft(
            "AllPruned",
            default_routine=CharacterDefaultRoutineSpec(
                routine_entries=[RoutineEntry(target_time="10:00", location_id=only_cafe.id)]
            ),
        ),
        world_id=trimmed_world.id,
        owner_id=user.id,
    )
    empty_repo.update_world(
        trimmed_world.id,
        WorldUpdatePayload(
            name=trimmed_world.name,
            global_rules=trimmed_world.global_rules,
            containers=trimmed_world.containers,
            locations=[only_hub],
            edges=[],
            lore_nodes=trimmed_world.lore_nodes,
        ),
        owner_id=user.id,
    )
    assert empty_repo.get_character(p_char.id, owner_id=user.id).default_routine is None


@pytest.mark.asyncio
async def test_zcc_export_import_and_seed_name_remapping(empty_repo: CantinaRepository) -> None:
    user = seed_user(empty_repo)
    w1 = _seed_clocked_world(empty_repo, user.id, "ZCC Sector")
    hub = _loc(w1, "Station Hub")
    office = _loc(w1, "Ops Office")
    vault = _loc(w1, "Secret Vault")

    routine = CharacterDefaultRoutineSpec(
        routine_entries=[
            RoutineEntry(target_time="08:00", location_id=hub.id, label="Start"),
            RoutineEntry(target_time="19:00", location_id=vault.id, label="Hideout"),
        ],
        known_secret_links=[
            MovementLinkOverride(from_location_id=office.id, to_location_id=vault.id, bidirectional=True)
        ],
    )
    char = empty_repo.create_character_from_draft(
        _make_draft("ZccChar", default_routine=routine),
        world_id=w1.id,
        owner_id=user.id,
    )

    # Standalone export strips default_routine
    solo_bytes = build_zcc_export(
        empty_repo, character_ids=[char.id], world_ids=[], persona_ids=[], owner_id=user.id
    )
    with zipfile.ZipFile(io.BytesIO(solo_bytes), "r") as zf:
        c_json = json.loads(zf.read("characters.json"))[0]
        assert c_json["default_routine"] is None

    # Bundled export preserves & remaps default_routine on import
    bundle_bytes = build_zcc_export(
        empty_repo, character_ids=[char.id], world_ids=[w1.id], persona_ids=[], owner_id=user.id
    )
    user2 = seed_user(empty_repo, username="zcc_importer")
    inspected = inspect_uploaded_file(
        empty_repo, file_bytes=bundle_bytes, filename="bundle.zcc", user_id=user2.id
    )
    await commit_staged_import(
        empty_repo, ImportCommitRequest(staged_token=inspected.staged_token), user_id=user2.id
    )
    imp_world = next(w for w in empty_repo.list_worlds(owner_id=user2.id))
    imp_char = next(c for c in empty_repo.list_characters(owner_id=user2.id))
    assert imp_char.world_id == imp_world.id
    assert imp_char.default_routine is not None
    imp_loc_ids = {l.id for l in imp_world.locations}
    assert all(e.location_id in imp_loc_ids for e in imp_char.default_routine.routine_entries)
    assert imp_char.default_routine.routine_entries[1].location_id == _loc(imp_world, "Secret Vault").id
    assert len(imp_char.default_routine.known_secret_links) == 1

    # Seed name-based remapping preserves non-spawn stops (Ops Office & Secret Vault)
    w_target = _seed_clocked_world(empty_repo, user.id, "Upgraded Sector")
    conn = empty_repo._connect()
    try:
        char_rows = conn.execute(
            "SELECT id, default_starting_location_id, default_routine_json, equipped_json, inventory_json FROM characters WHERE id = ?",
            (char.id,),
        ).fetchall()
        old_names = {l.id: l.name for l in w1.locations}
        new_by_name = {l.name.strip().casefold(): l.id for l in w_target.locations}
        _remap_characters_for_updated_world(
            conn,
            char_rows,
            w_target.id,
            {},
            {},
            old_loc_name_by_id=old_names,
            new_loc_id_by_name=new_by_name,
        )
        conn.commit()
    finally:
        conn.close()
    remapped_char = empty_repo.get_character(char.id, owner_id=user.id)
    assert remapped_char.world_id == w_target.id
    assert remapped_char.default_routine is not None
    assert remapped_char.default_routine.routine_entries[1].location_id == _loc(w_target, "Secret Vault").id

    # ID-based loc_id_remap also remaps default_routine stop & edge override cleanly
    w_id_target = _seed_clocked_world(empty_repo, user.id, "ID Remapped Sector")
    conn2 = empty_repo._connect()
    try:
        id_map = {
            _loc(w_target, "Station Hub").id: _loc(w_id_target, "Station Hub").id,
            _loc(w_target, "Corner Cafe").id: _loc(w_id_target, "Corner Cafe").id,
            _loc(w_target, "Ops Office").id: _loc(w_id_target, "Ops Office").id,
            _loc(w_target, "Secret Vault").id: _loc(w_id_target, "Secret Vault").id,
        }
        c_rows = conn2.execute(
            "SELECT id, default_starting_location_id, default_routine_json, equipped_json, inventory_json FROM characters WHERE id = ?",
            (char.id,),
        ).fetchall()
        _remap_characters_for_updated_world(
            conn2,
            c_rows,
            w_id_target.id,
            {},
            {},
            loc_id_remap=id_map,
        )
        conn2.commit()
    finally:
        conn2.close()
    id_remapped = empty_repo.get_character(char.id, owner_id=user.id)
    assert id_remapped.world_id == w_id_target.id
    assert id_remapped.default_routine is not None
    assert id_remapped.default_routine.routine_entries[1].location_id == _loc(w_id_target, "Secret Vault").id
    assert id_remapped.default_routine.known_secret_links[0].to_location_id == _loc(w_id_target, "Secret Vault").id


def test_step3_campaign_creation_secret_mask_overrides_and_mid_campaign_add(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("step3_user")
    w1 = _seed_clocked_world(repo, user_id, "Main Sector")
    w2 = _seed_clocked_world(repo, user_id, "Alt Sector")
    hub = _loc(w1, "Station Hub")
    cafe = _loc(w1, "Corner Cafe")
    office = _loc(w1, "Ops Office")
    vault = _loc(w1, "Secret Vault")

    persona = repo.create_persona(PersonaCreatePayload(name="Player"), user_id)
    mira = repo.create_character_from_draft(
        _make_draft(
            "Mira",
            default_starting_location_id=cafe.id,
            default_routine=CharacterDefaultRoutineSpec(
                routine_entries=[
                    RoutineEntry(target_time="08:00", location_id=cafe.id, label="Open Cafe", days_of_week=[0, 1, 2, 3, 4]),
                    RoutineEntry(target_time="23:00", location_id=vault.id, label="Secret Cache"),
                ],
                unit_speed_modifier=1.25,
                known_secret_links=[
                    MovementLinkOverride(from_location_id=office.id, to_location_id=vault.id, bidirectional=True)
                ],
                bypass_blocked_links=[
                    MovementLinkOverride(from_location_id=cafe.id, to_location_id=office.id, bidirectional=True)
                ],
            ),
        ),
        world_id=w1.id,
        owner_id=user_id,
    )
    vex = repo.create_character_from_draft(_make_draft("Vex"), world_id=w1.id, owner_id=user_id)

    # 1. Unauthorized non-reachable secret probe by Vex (who has NO default_routine secret stop) is rejected 403
    r_probe = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Probe",
            "world_id": w1.id,
            "character_id": vex.id,
            "character_ids": [vex.id],
            "persona_id": persona.id,
            "character_locations": {vex.id: cafe.id},
            "character_routines": {
                vex.id: {
                    "routine_entries": [{"target_time": "10:00", "location_id": vault.id}],
                    "inherit_default_link_overrides": True,
                }
            },
            "start_focus": "world",
        },
    )
    assert r_probe.status_code == 403

    # 2. Mira inherits her authored secret stop + stored link overrides when inherit_default_link_overrides=True
    r_ok = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Inherited Secret Routine",
            "world_id": w1.id,
            "character_id": mira.id,
            "character_ids": [mira.id],
            "persona_id": persona.id,
            "character_locations": {mira.id: cafe.id},
            "character_routines": {
                mira.id: {
                    "routine_entries": [
                        {"target_time": "08:00", "location_id": cafe.id, "label": "Open Cafe", "days_of_week": [0, 1, 2, 3, 4]},
                        {"target_time": "23:00", "location_id": vault.id, "label": "Secret Cache"},
                    ],
                    "unit_speed_modifier": 1.25,
                    "inherit_default_link_overrides": True,
                }
            },
            "start_focus": "world",
        },
    )
    assert r_ok.status_code == 200
    bundle = r_ok.json()
    leaf_turn_id = bundle["active_branch_turns"][-1]["id"]
    mira_state_gm = repo.get_turn_node(leaf_turn_id).character_states[mira.id]
    assert mira_state_gm.movement_plan is not None
    assert len(mira_state_gm.movement_plan.known_secret_links) == 1
    assert len(mira_state_gm.movement_plan.bypass_blocked_links) == 1
    # Player-mode bundle masks secret vault stop
    mira_player_plan = bundle["active_branch_turns"][-1]["character_states"][mira.id]["movement_plan"]
    assert mira_player_plan["routine_entries"][1]["location_id"] == "__secret__"
    assert mira_player_plan["known_secret_links"] == []

    # 3. Replacing Mira's routine without secret stops drops known_secret_links (on unmasked GM node) while retaining bypass_blocked_links
    r_no_secret = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "No Secret Left",
            "world_id": w1.id,
            "character_id": mira.id,
            "character_ids": [mira.id],
            "persona_id": persona.id,
            "character_locations": {mira.id: cafe.id},
            "character_routines": {
                mira.id: {
                    "routine_entries": [{"target_time": "08:00", "location_id": cafe.id}],
                    "inherit_default_link_overrides": True,
                }
            },
            "start_focus": "world",
        },
    )
    assert r_no_secret.status_code == 200
    ns_leaf_id = r_no_secret.json()["active_branch_turns"][-1]["id"]
    ns_plan = repo.get_turn_node(ns_leaf_id).character_states[mira.id].movement_plan
    assert ns_plan is not None
    assert ns_plan.known_secret_links == []
    assert len(ns_plan.bypass_blocked_links) == 1

    # 3b. When inherit_default_link_overrides=False on a visible routine, BOTH secret & blocked overrides are omitted
    r_no_inherit = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "No Inherit Overrides",
            "world_id": w1.id,
            "character_id": mira.id,
            "character_ids": [mira.id],
            "persona_id": persona.id,
            "character_locations": {mira.id: cafe.id},
            "character_routines": {
                mira.id: {
                    "routine_entries": [{"target_time": "08:00", "location_id": cafe.id}],
                    "inherit_default_link_overrides": False,
                }
            },
            "start_focus": "world",
        },
    )
    assert r_no_inherit.status_code == 200
    ni_leaf_id = r_no_inherit.json()["active_branch_turns"][-1]["id"]
    ni_plan = repo.get_turn_node(ni_leaf_id).character_states[mira.id].movement_plan
    assert ni_plan is not None
    assert ni_plan.known_secret_links == []
    assert ni_plan.bypass_blocked_links == []

    # 3c. NPC party starting routine cannot hijack a member's secret stop (403); party member solo routine is rejected (422)
    r_npc_secret = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "NPC Secret Rejected",
            "world_id": w1.id,
            "character_id": mira.id,
            "character_ids": [mira.id, vex.id],
            "persona_id": persona.id,
            "starting_npc_parties": [
                {
                    "leader_id": mira.id,
                    "member_ids": [mira.id, vex.id],
                    "location_id": cafe.id,
                    "routine": {"routine_entries": [{"target_time": "23:00", "location_id": vault.id}]},
                }
            ],
            "start_focus": "world",
        },
    )
    assert r_npc_secret.status_code == 403

    r_party_solo_rejected = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Party Solo Rejected",
            "world_id": w1.id,
            "character_id": mira.id,
            "character_ids": [mira.id],
            "persona_id": persona.id,
            "start_in_party_character_ids": [mira.id],
            "character_routines": {
                mira.id: {"routine_entries": [{"target_time": "08:00", "location_id": cafe.id}]}
            },
            "start_focus": "world",
        },
    )
    assert r_party_solo_rejected.status_code == 422

    # 4. Cross-world probe rejects w1's location IDs when launching in w2
    r_cross = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Cross World",
            "world_id": w2.id,
            "character_id": mira.id,
            "character_ids": [mira.id],
            "persona_id": persona.id,
            "character_routines": {
                mira.id: {"routine_entries": [{"target_time": "08:00", "location_id": cafe.id}]}
            },
            "start_focus": "world",
        },
    )
    assert r_cross.status_code == 422

    # 5. Mid-campaign Add Character with apply_default_routine=True works for both off-screen AND same-room
    camp_base = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Join Target",
            "world_id": w1.id,
            "character_id": vex.id,
            "character_ids": [vex.id],
            "persona_id": persona.id,
            "start_focus": "world",
        },
    ).json()
    join_camp_id = camp_base["campaign"]["id"]
    # Same-room join (at Station Hub) sets status = paused_on_scene
    r_join_same = client.post(
        f"/api/campaigns/{join_camp_id}/characters",
        headers=headers,
        json={
            "character_id": mira.id,
            "location_id": hub.id,
            "apply_default_routine": True,
        },
    )
    assert r_join_same.status_code == 200
    same_plan = r_join_same.json()["active_branch_turns"][-1]["character_states"][mira.id]["movement_plan"]
    assert same_plan is not None
    assert same_plan["status"] == "paused_on_scene"
    assert same_plan["routine_entries"][1]["location_id"] == "__secret__"

    # Off-screen join on another campaign starts active routine with stored overrides
    camp_off = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Join Offscreen",
            "world_id": w1.id,
            "character_id": vex.id,
            "character_ids": [vex.id],
            "persona_id": persona.id,
            "start_focus": "world",
        },
    ).json()
    r_join_off = client.post(
        f"/api/campaigns/{camp_off['campaign']['id']}/characters",
        headers=headers,
        json={
            "character_id": mira.id,
            "location_id": cafe.id,
            "apply_default_routine": True,
        },
    )
    assert r_join_off.status_code == 200
    off_leaf_id = r_join_off.json()["active_branch_turns"][-1]["id"]
    off_plan = repo.get_turn_node(off_leaf_id).character_states[mira.id].movement_plan
    assert off_plan is not None
    assert off_plan.status != "paused_on_scene"
    assert len(off_plan.known_secret_links) == 1

    # Cross-world mid-campaign join with apply_default_routine=True succeeds without leaking w1 routine into w2
    w2_hub = _loc(w2, "Station Hub")
    camp_w2 = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "W2 Join",
            "world_id": w2.id,
            "character_id": vex.id,
            "character_ids": [vex.id],
            "persona_id": persona.id,
            "start_focus": "world",
        },
    ).json()
    r_join_w2 = client.post(
        f"/api/campaigns/{camp_w2['campaign']['id']}/characters",
        headers=headers,
        json={"character_id": mira.id, "location_id": w2_hub.id, "apply_default_routine": True},
    )
    assert r_join_w2.status_code == 200
    assert r_join_w2.json()["active_branch_turns"][-1]["character_states"][mira.id]["movement_plan"] is None


@pytest.mark.asyncio
async def test_world_suggest_supports_unsaved_drafts_and_secret_overrides(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("suggest_user")
    w1 = _seed_clocked_world(repo, user_id, "Suggest Sector")
    office = _loc(w1, "Ops Office")
    vault = _loc(w1, "Secret Vault")

    captured: dict[str, Any] = {}

    async def _fake_suggest(**kwargs: Any):
        from app.engine.routine_extractor import ExtractedRoutineResult

        captured["allowed_ids"] = {l.id for l in kwargs["allowed_locations"]}
        captured["summaries"] = list(kwargs["character_summaries"])
        captured["known_secret_links"] = list(kwargs.get("known_secret_links") or [])
        captured["bypass_blocked_links"] = list(kwargs.get("bypass_blocked_links") or [])
        return ExtractedRoutineResult(
            has_routine=True,
            mode="routine",
            routine_entries=[
                RoutineEntry(target_time="09:00", location_id=office.id, label="Patrol"),
                RoutineEntry(target_time="22:00", location_id=vault.id, label="Check Vault"),
            ],
            unit_speed_modifier=1.0,
            rationale="Drafted.",
        )

    import app.routers.worlds as worlds_router
    from app.engine import routine_extractor

    monkeypatch.setattr(worlds_router, "suggest_unit_movement_plan", _fake_suggest)

    cafe = _loc(w1, "Corner Cafe")
    # 1. Without overrides: non_secret_reachable_location_ids excludes Secret Vault
    r1 = client.post(
        f"/api/worlds/{w1.id}/movement-plan/suggest",
        headers=headers,
        json={
            "unit_kind": "character",
            "unit_name": "Draft Courier",
            "character_summary": "Runs midnight parcels.",
            "preferred_mode": "routine",
        },
    )
    assert r1.status_code == 200
    assert vault.id not in captured["allowed_ids"]
    assert office.id in captured["allowed_ids"]
    assert captured["known_secret_links"] == []
    assert any("Runs midnight parcels." in s for s in captured["summaries"])

    # 2. With known_secret_links & bypass_blocked_links overrides: forwarded + unlocks Secret Vault
    r2 = client.post(
        f"/api/worlds/{w1.id}/movement-plan/suggest",
        headers=headers,
        json={
            "unit_kind": "character",
            "unit_name": "Draft Courier",
            "character_summary": "Smuggler.",
            "preferred_mode": "routine",
            "known_secret_links": [
                {"from_location_id": office.id, "to_location_id": vault.id, "bidirectional": True}
            ],
            "bypass_blocked_links": [
                {"from_location_id": cafe.id, "to_location_id": office.id, "bidirectional": True}
            ],
        },
    )
    assert r2.status_code == 200
    assert vault.id in captured["allowed_ids"]
    assert len(captured["known_secret_links"]) == 1
    assert len(captured["bypass_blocked_links"]) == 1

    # 3. Direct prompt-formatting verification (Trap 6A): overrides expose secret/blocked edges to LLM context
    plain_ctx = routine_extractor._format_locations_and_edges_context(w1.locations, w1.edges)
    assert f"{office.id} <-> {vault.id}" not in plain_ctx
    assert f"{cafe.id} <-> {office.id}" not in plain_ctx
    override_ctx = routine_extractor._format_locations_and_edges_context(
        w1.locations,
        w1.edges,
        known_secret_links=[MovementLinkOverride(from_location_id=office.id, to_location_id=vault.id, bidirectional=True)],
        bypass_blocked_links=[MovementLinkOverride(from_location_id=cafe.id, to_location_id=office.id, bidirectional=True)],
    )
    assert f"{office.id} <-> {vault.id}" in override_ctx
    assert f"{cafe.id} <-> {office.id}" in override_ctx
