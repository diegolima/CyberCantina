"""Tests for multi-edge compass ports, m0007 is_hub removal, and legacy .zcc import tolerance."""

from __future__ import annotations

import io
import json
from pathlib import Path
import sqlite3
import zipfile

from app.db.migrations.registry import MigrationContext
from app.db.migrations.versions.m0007_remove_location_is_hub import MIGRATION as M0007_MIGRATION
from app.db.repository import CantinaRepository
from app.schemas.import_export import ImportCommitRequest
from app.schemas.turn import ImprovisedLinkSpec, ImprovisedLocationSpec
from app.schemas.world import (
    CampaignSaveWorldRequest,
    LocationEdgeDraft,
    LocationNode,
    LocationNodeDraft,
    WorldGlobalRules,
    WorldUpdatePayload,
    WorldWizardDraft,
    find_nested_world_unsupported_keys,
)
from app.services.import_export_service import commit_staged_import, inspect_uploaded_file
from app.wizards.world_wizard import _normalize_topology
from tests.factories import seed_campaign, seed_character, seed_user


def test_m0007_migration_drops_is_hub_and_scrubs_override_metadata_idempotently(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy_hubs.db"
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE location_nodes (
            id TEXT PRIMARY KEY,
            world_id TEXT NOT NULL,
            name TEXT NOT NULL,
            is_hub INTEGER NOT NULL DEFAULT 0,
            icon TEXT NULL
        );
        CREATE TABLE campaign_spatial_overrides (
            turn_id TEXT NOT NULL,
            campaign_id TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            parent_id TEXT NULL,
            is_entry_exit INTEGER NULL,
            ui_x REAL NULL,
            ui_y REAL NULL,
            icon TEXT NULL,
            metadata_override_json TEXT NULL,
            PRIMARY KEY (turn_id, entity_type, entity_id)
        );
        INSERT INTO location_nodes (id, world_id, name, is_hub, icon)
        VALUES ('loc_j', 'w1', 'The Great Hall — Junction', 1, 'git-branch');
        INSERT INTO campaign_spatial_overrides (turn_id, campaign_id, entity_type, entity_id, metadata_override_json)
        VALUES
            ('t1', 'c1', 'location', 'loc_j', '{"is_hub": true, "name": "Great Hall Fork"}'),
            ('t2', 'c1', 'location', 'loc_only_hub', '{"is_hub": false}');
        """
    )
    ctx = MigrationContext(conn=conn, media_dir=tmp_path)
    M0007_MIGRATION.up(ctx)
    # Second execution must remain completely idempotent
    M0007_MIGRATION.up(ctx)

    cols = {r["name"] for r in conn.execute("PRAGMA table_info(location_nodes)").fetchall()}
    assert "is_hub" not in cols

    loc_row = conn.execute("SELECT id, name, icon FROM location_nodes WHERE id = 'loc_j'").fetchone()
    assert dict(loc_row) == {
        "id": "loc_j",
        "name": "The Great Hall — Junction",
        "icon": "git-branch",
    }

    ov_t1 = conn.execute(
        "SELECT metadata_override_json FROM campaign_spatial_overrides WHERE turn_id = 't1'"
    ).fetchone()["metadata_override_json"]
    assert json.loads(ov_t1) == {"name": "Great Hall Fork"}

    ov_t2 = conn.execute(
        "SELECT metadata_override_json FROM campaign_spatial_overrides WHERE turn_id = 't2'"
    ).fetchone()["metadata_override_json"]
    assert ov_t2 is None
    conn.close()


async def test_zcc_import_strips_legacy_is_hub_without_unsupported_warnings(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo)
    legacy_world_payload = {
        "id": "world_legacy_hub",
        "name": "Legacy Academy",
        "global_rules": {
            "genre": "Gothic Mystery",
            "tone": "Atmospheric",
            "setting_overview": "Old boarding school.",
            "tech_or_magic_rules": "Grounded.",
            "starting_timestamp": "2026-10-01 08:00",
        },
        "containers": [],
        "locations": [
            {
                "id": "loc_hall",
                "world_id": "world_legacy_hub",
                "name": "The Great Hall",
                "summary": "Central hall.",
                "description": "High timber beams.",
                "environmental_tags": ["hall"],
                "is_starting_location": True,
                "is_hub": False,
                "ui_x": 0.0,
                "ui_y": 0.0,
            },
            {
                "id": "loc_fork",
                "world_id": "world_legacy_hub",
                "name": "The Great Hall — Junction",
                "summary": "Connecting corridor junction.",
                "description": "A multi-way corridor.",
                "environmental_tags": ["corridor"],
                "is_starting_location": False,
                "is_hub": True,
                "icon": "git-branch",
                "ui_x": -120.0,
                "ui_y": 120.0,
            },
        ],
        "edges": [
            {
                "id": "e1",
                "world_id": "world_legacy_hub",
                "from_location_id": "loc_hall",
                "to_location_id": "loc_fork",
                "direction_label": "To Junction",
                "compass_direction": "SW",
                "distance_meters": 15,
            },
            {
                "id": "e2",
                "world_id": "world_legacy_hub",
                "from_location_id": "loc_fork",
                "to_location_id": "loc_hall",
                "direction_label": "To Hall",
                "compass_direction": "NE",
                "distance_meters": 15,
            },
        ],
        "lore_nodes": [],
    }
    assert find_nested_world_unsupported_keys(legacy_world_payload) == []

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "manifest.json",
            json.dumps(
                {
                    "format": "cybercantina_zcc",
                    "schema_version": "2.0",
                    "app_version": "0.115.0",
                    "exported_at": "2026-10-01T08:00:00Z",
                    "contents": {
                        "worlds_count": 1,
                        "characters_count": 0,
                        "personas_count": 0,
                        "campaigns_count": 0,
                    },
                }
            ),
        )
        zf.writestr("worlds.json", json.dumps([legacy_world_payload]))
        zf.writestr("characters.json", "[]")
        zf.writestr("personas.json", "[]")

    zcc_bytes = buf.getvalue()
    inspection = inspect_uploaded_file(empty_repo, zcc_bytes, "legacy.zcc", user_id=user.id)
    assert inspection.warnings == []

    result = await commit_staged_import(
        empty_repo,
        ImportCommitRequest(
            staged_token=inspection.staged_token,
            default_conflict_strategy="copy",
        ),
        user_id=user.id,
    )
    assert result.success is True
    assert len(result.imported_worlds) == 1
    worlds = empty_repo.list_worlds(owner_id=user.id)
    imported = next(w for w in worlds if "Legacy Academy" in w.name)
    fork_loc = next(l for l in imported.locations if l.name == "The Great Hall — Junction")
    assert fork_loc.icon == "git-branch"
    assert not hasattr(fork_loc, "is_hub")


async def test_multi_edge_shared_compass_direction_preserved_across_create_update_link_and_save(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo)

    # 1. create_world_from_draft preserves two explicit SW exits from the same location
    draft = WorldWizardDraft(
        name="Multi-Edge Academy",
        global_rules=WorldGlobalRules(
            genre="Mystery",
            tone="Grounded",
            setting_overview="Academy wings.",
            tech_or_magic_rules="Standard.",
            starting_timestamp="2026-10-01 09:00",
        ),
        locations=[
            LocationNodeDraft(
                key="hall",
                name="Great Hall",
                summary="Hall",
                description="Large hall.",
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="admin",
                name="Admin Wing",
                summary="Admin",
                description="Admin corridor.",
            ),
            LocationNodeDraft(
                key="stairs",
                name="Main Stairwell",
                summary="Stairs",
                description="Stone steps.",
            ),
            LocationNodeDraft(
                key="chapel",
                name="Chapel",
                summary="Chapel",
                description="Quiet chapel.",
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hall",
                to_key="admin",
                direction_label="To Admin Wing",
                reverse_direction_label="Back to Hall",
                compass_direction="SW",
                distance_meters=15,
                bidirectional=True,
            ),
            LocationEdgeDraft(
                from_key="hall",
                to_key="stairs",
                direction_label="To Main Stairwell",
                reverse_direction_label="Back to Hall",
                compass_direction="SW",
                distance_meters=10,
                bidirectional=True,
            ),
        ],
        lore_nodes=[],
    )
    world = empty_repo.create_world_from_draft(draft, owner_id=user.id)
    by_name = {l.name: l for l in world.locations}
    hall = by_name["Great Hall"]
    admin = by_name["Admin Wing"]
    stairs = by_name["Main Stairwell"]
    chapel = by_name["Chapel"]

    hall_out = [e for e in world.edges if e.from_location_id == hall.id]
    assert {(e.to_location_id, e.compass_direction) for e in hall_out} == {
        (admin.id, "SW"),
        (stairs.id, "SW"),
    }

    # 2. update_world preserves three explicit SW exits on Great Hall
    updated_edges = [
        *world.edges,
        {
            "id": "new_e_chapel_fwd",
            "world_id": world.id,
            "from_location_id": hall.id,
            "to_location_id": chapel.id,
            "direction_label": "To Chapel",
            "compass_direction": "SW",
            "distance_meters": 40,
        },
        {
            "id": "new_e_chapel_rev",
            "world_id": world.id,
            "from_location_id": chapel.id,
            "to_location_id": hall.id,
            "direction_label": "Back to Hall",
            "compass_direction": "NE",
            "distance_meters": 40,
        },
    ]
    updated_world = empty_repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=world.name,
            global_rules=world.global_rules,
            containers=world.containers,
            locations=[LocationNode.model_validate(l.model_dump()) for l in world.locations],
            edges=updated_edges,  # type: ignore[arg-type]
            lore_nodes=world.lore_nodes,
        ),
        owner_id=user.id,
    )
    hall_out_updated = [e for e in updated_world.edges if e.from_location_id == hall.id]
    assert len(hall_out_updated) == 3
    assert all(e.compass_direction == "SW" for e in hall_out_updated)

    # 3. add_improvised_link preserves explicit SW direction even when SW is already occupied
    char = seed_character(empty_repo, owner_id=user.id, world_id=world.id)
    camp = seed_campaign(empty_repo, owner_id=user.id, world_id=world.id, character_id=char.id)
    bundle = empty_repo.get_campaign_state_bundle(camp.id)
    root_turn_id = bundle.active_branch_turns[-1].id

    imp_edge, created = empty_repo.add_improvised_link(
        world_id=world.id,
        from_location_id=admin.id,
        to_location_id=stairs.id,
        created_at_turn_id=root_turn_id,
        spec=ImprovisedLinkSpec(
            to_location_id=stairs.id,
            entry_direction_label="Side door to Stairwell",
            return_direction_label="Side door to Admin",
            compass_direction="NE",
            distance_meters=12,
        ),
        valid_turn_ids={root_turn_id},
    )
    assert created is True
    assert imp_edge.compass_direction == "NE"

    # 4. asave_world_from_campaign ("save_as") preserves shared SW and NE edges verbatim
    saved_res = await empty_repo.asave_world_from_campaign(
        camp.id,
        CampaignSaveWorldRequest(mode="save_as", name="Saved Multi-Edge Academy"),
        owner_id=user.id,
    )
    saved_world = empty_repo.get_world(saved_res.world.id, owner_id=user.id)
    saved_hall = next(l for l in saved_world.locations if l.name == "Great Hall")
    saved_hall_out = [e for e in saved_world.edges if e.from_location_id == saved_hall.id]
    assert len(saved_hall_out) == 3
    assert all(e.compass_direction == "SW" for e in saved_hall_out)
    saved_admin = next(l for l in saved_world.locations if l.name == "Admin Wing")
    saved_admin_to_stairs = [
        e for e in saved_world.edges if e.from_location_id == saved_admin.id and e.direction_label == "Side door to Stairwell"
    ]
    assert len(saved_admin_to_stairs) == 1
    assert saved_admin_to_stairs[0].compass_direction == "NE"

    # 5. add_improvised_location preserves explicit already-occupied compass_direction without spilling
    imp_loc = empty_repo.add_improvised_location(
        world_id=world.id,
        from_location_id=hall.id,
        created_at_turn_id=root_turn_id,
        spec=ImprovisedLocationSpec(
            name="South-West Conservatory",
            summary="Glass alcove off the hall.",
            description="A sunlit glass conservatory sharing the SW exit.",
            compass_direction="SW",
            entry_direction_label="Through the glass doors to Conservatory",
            return_direction_label="Back into Great Hall",
            distance_meters=22,
        ),
        valid_turn_ids={root_turn_id},
    )
    bundle_after_loc = empty_repo.get_campaign_state_bundle(camp.id)
    hall_after_loc = next(
        l for l in bundle_after_loc.visible_locations if l.id == hall.id
    )
    conservatory_edges = [
        e
        for e in bundle_after_loc.visible_edges
        if e.from_location_id == hall_after_loc.id and e.to_location_id == imp_loc.id
    ]
    assert len(conservatory_edges) == 1
    assert conservatory_edges[0].compass_direction == "SW"

    # 6. world_wizard._normalize_topology preserves explicit shared compass_direction and only spills omitted directions
    wizard_draft = WorldWizardDraft(
        name="Wizard Multi-Edge",
        global_rules=draft.global_rules,
        locations=draft.locations,
        edges=[
            LocationEdgeDraft(
                from_key="hall",
                to_key="admin",
                direction_label="SW to Admin",
                compass_direction="SW",
                distance_meters=15,
            ),
            LocationEdgeDraft(
                from_key="hall",
                to_key="stairs",
                direction_label="SW to Stairs",
                compass_direction="SW",
                distance_meters=10,
            ),
            LocationEdgeDraft(
                from_key="hall",
                to_key="chapel",
                direction_label="South-West omitted toward Chapel",
                compass_direction=None,
                distance_meters=30,
            ),
        ],
        lore_nodes=[],
    )
    normalized_wizard = _normalize_topology(wizard_draft)
    assert normalized_wizard.edges[0].compass_direction == "SW"
    assert normalized_wizard.edges[1].compass_direction == "SW"
    assert normalized_wizard.edges[2].compass_direction != "SW"
