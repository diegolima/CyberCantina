"""Tests for History Lore event_timestamp, Major Event linking, m0003 backfill, Save World clock cutoff, and .zcc round-trip."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
import uuid
import zipfile

from fastapi.testclient import TestClient
import pytest

from app.db.migrations import MigrationContext
from app.db.migrations.versions import m0003_lore_event_timestamp as m0003
from app.db.repos.worlds.read import _world_payload_differs
from app.db.repository import CantinaRepository
from app.schemas.character import CognitionBlock
from app.schemas.gm import GmWorldLoreDraftLLMOutput
from app.schemas.turn import (
    MajorEventRecord,
    MajorEventSpec,
    PostTurnStateDelta,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldPostTurnDelta,
    WorldStateSnapshot,
)
from app.schemas.world import (
    LocationContainer,
    LocationLoreNodeDraft,
    LoreNode,
    WorldGlobalRules,
    WorldLoreNodeDraft,
    WorldUpdatePayload,
    format_scoped_lore_prompt_lines,
)
from tests.factories import (
    seed_campaign,
    seed_character,
    seed_linear_world,
    seed_user,
)


def _rules(starting_timestamp: str) -> WorldGlobalRules:
    return WorldGlobalRules(
        setting_overview="A grounded test realm.",
        starting_timestamp=starting_timestamp,
    )


def _append_snapshot_turn(
    repo: CantinaRepository,
    *,
    campaign_id: str,
    world_id: str,
    location_id: str,
    parent_turn_id: str,
    turn_id: str,
    depth: int,
    world_timestamp: str,
    major_event: MajorEventRecord | None = None,
    revealed_lore_ids: list[str] | None = None,
) -> TurnNodeRecord:
    del world_id
    parent = repo.get_turn_node(parent_turn_id)
    assert parent is not None
    char_id = next(iter(parent.character_states))
    prev_cs = parent.character_states[char_id]
    return repo.save_turn_node(
        turn_id=turn_id,
        campaign_id=campaign_id,
        parent_turn_id=parent_turn_id,
        depth_index=depth,
        user_message=f"Turn {depth} action",
        actor_id=char_id,
        raw_prose=f"Turn {depth} prose.",
        cognition=CognitionBlock(
            internal_monologue="Observing events.",
            feeling="steady",
            action_intent="act",
        ),
        pre_turn=PreTurnAnalysis(
            intent="explore",
            target_actor=char_id,
            keywords=["chronicle"],
        ),
        world_snapshot=WorldStateSnapshot(
            turn_id=turn_id,
            world_timestamp=world_timestamp,
            active_location_id=location_id,
            visited_location_ids=[location_id],
            revealed_lore_ids=revealed_lore_ids or [],
        ),
        character_state=prev_cs.model_copy(
            update={"turn_id": turn_id, "current_location_id": location_id}
        ),
        post_turn=PostTurnStateDelta(
            world_delta=WorldPostTurnDelta(elapsed_minutes=15),
            major_event=major_event,
        ),
        recalled_items=[],
    )


def test_lore_validation_invariants_and_headline_sanitization() -> None:
    # Non-history clears event_timestamp and forces is_major_event=False
    draft_rumor = WorldLoreNodeDraft(
        title="Hidden Ledger",
        category="rumor",
        content="Stored under the floorboards.",
        entity_tags=["ledger"],
        event_timestamp="1420-05-10",
        is_major_event=True,
    )
    assert draft_rumor.event_timestamp is None
    assert draft_rumor.is_major_event is False

    loc_secret = LocationLoreNodeDraft(
        title="Wall Safe",
        category="secret",
        content="Behind the painting.",
        entity_tags=["safe"],
        event_timestamp="1420-05-10",
        is_major_event=True,
    )
    assert loc_secret.event_timestamp is None
    assert loc_secret.is_major_event is False

    # Container lore allows event_timestamp on history, forces is_major_event=False
    loc_hist = LocationLoreNodeDraft(
        title="Plaza Founding",
        category="history",
        content="Constructed after the siege.",
        entity_tags=["plaza"],
        event_timestamp="  1410-03-01  ",
        is_major_event=True,
    )
    assert loc_hist.event_timestamp == "1410-03-01"
    assert loc_hist.is_major_event is True

    container_hist = LoreNode(
        id="ln_cont_1",
        world_id="w1",
        container_id="c1",
        title="District Fire",
        category="history",
        content="Burned during the riots.",
        entity_tags=["fire"],
        event_timestamp="1412-08-19",
        is_major_event=True,
    )
    assert container_hist.event_timestamp == "1412-08-19"
    assert container_hist.is_major_event is False

    # Event timestamp max length is 64
    with pytest.raises(ValueError, match="at most 64 characters"):
        WorldLoreNodeDraft(
            title="Too Long Timestamp",
            category="history",
            content="Body.",
            entity_tags=["tag"],
            event_timestamp="x" * 65,
        )

    # MajorEventSpec strips leaked date prefixes and trailing periods
    spec = MajorEventSpec(
        scope="world",
        evocative_title="1420-05-10 - Fall of the Iron Spire.",
        summary="The iron spire collapsed during the storm.",
        keywords=["iron spire"],
    )
    assert spec.evocative_title == "Fall of the Iron Spire"

    # Prompt formatter includes [date] for history lore with event_timestamp and keeps others clean
    formatted = format_scoped_lore_prompt_lines(
        [
            LoreNode(
                id="ln_h1",
                world_id="w1",
                location_id="loc1",
                title="Fall of the Iron Spire",
                category="history",
                content="Collapsing into the harbor.",
                entity_tags=["spire"],
                event_timestamp="1420-05-10 14:30",
                is_major_event=True,
            ),
            LoreNode(
                id="ln_h2",
                world_id="w1",
                location_id="loc1",
                title="Mythic Founding",
                category="history",
                content="Lost to antiquity.",
                entity_tags=["founding"],
            ),
            LoreNode(
                id="ln_s1",
                world_id="w1",
                location_id="loc1",
                title="Smuggler Hatch",
                category="secret",
                content="Behind the barrel.",
                entity_tags=["hatch"],
            ),
        ]
    )
    assert "- [HISTORY] Fall of the Iron Spire [1420-05-10]: Collapsing into the harbor." in formatted
    assert "- [HISTORY] Mythic Founding: Lost to antiquity." in formatted
    assert "- [SECRET — DISCOVERED] Smuggler Hatch: Behind the barrel." in formatted


def test_m0003_lore_event_timestamp_migration_backfill_and_idempotency(tmp_path: Path) -> None:
    repo = CantinaRepository(str(tmp_path / "m0003.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world, locs = seed_linear_world(
        repo,
        owner_id=user.id,
        global_rules=_rules("1420-05-10 09:00"),
    )
    char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Kael")
    camp = seed_campaign(repo, owner_id=user.id, world_id=world.id, character_id=char.id)
    root_id = repo.get_campaign_state_bundle(camp.id).active_branch_turns[0].id

    t1 = _append_snapshot_turn(
        repo,
        campaign_id=camp.id,
        world_id=world.id,
        location_id=locs[0].id,
        parent_turn_id=root_id,
        turn_id="t_mig_w",
        depth=1,
        world_timestamp="1420-05-10 15:45",
    )
    t2 = _append_snapshot_turn(
        repo,
        campaign_id=camp.id,
        world_id=world.id,
        location_id=locs[0].id,
        parent_turn_id=t1.id,
        turn_id="t_mig_loc",
        depth=2,
        world_timestamp="1420-05-11 11:20",
        major_event=MajorEventRecord(
            id="me_mig_loc",
            scope="location",
            title="1420-05-11 - Harbor Flooded by Levee Breach",
            summary="The western levee broke, submerging the lower docks.",
            turn_id="t_mig_loc",
            location_id=locs[0].id,
            location_name=locs[0].name,
            keywords=["harbor", "flood"],
        ),
    )

    conn = repo._connect()
    try:
        # Simulate pre-m0003 lore_nodes schema without event_timestamp + dirty rows
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            """
            CREATE TABLE lore_nodes_pre (
                id TEXT PRIMARY KEY,
                world_id TEXT NOT NULL,
                location_id TEXT NULL,
                container_id TEXT NULL,
                campaign_id TEXT NULL,
                created_at_turn_id TEXT NULL,
                origin_lore_id TEXT NULL,
                is_major_event INTEGER NOT NULL DEFAULT 0,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                content TEXT NOT NULL,
                entity_tags_json TEXT NOT NULL DEFAULT '[]'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO lore_nodes_pre (
                id, world_id, location_id, container_id, campaign_id, created_at_turn_id,
                origin_lore_id, is_major_event, title, category, content, entity_tags_json
            )
            SELECT id, world_id, location_id, container_id, campaign_id, created_at_turn_id,
                   origin_lore_id, is_major_event, title, category, content, entity_tags_json
            FROM lore_nodes
            """
        )
        conn.execute("DROP TABLE lore_nodes")
        conn.execute("ALTER TABLE lore_nodes_pre RENAME TO lore_nodes")
        conn.execute("DELETE FROM schema_migrations WHERE version = ?", (m0003.MIGRATION.version,))

        # Insert legacy world Major Event with YYYY-MM-DD - prefix
        conn.execute(
            """
            INSERT INTO lore_nodes (
                id, world_id, campaign_id, created_at_turn_id, is_major_event,
                title, category, content, entity_tags_json
            )
            VALUES (
                'ln_legacy_world', ?, ?, ?, 1,
                '1420-05-10 - Crown Shattered at Dawn', 'history', 'The crown broke in two.', '["crown"]'
            )
            """,
            (world.id, camp.id, t1.id),
        )
        conn.execute(
            """
            INSERT INTO vector_entries (
                id, source_type, world_id, campaign_id, anchor_turn_id,
                title, content, keywords_json, embedding_blob
            )
            VALUES (
                'ln_legacy_world', 'lore', ?, ?, ?,
                '1420-05-10 - Crown Shattered at Dawn', 'The crown broke in two.', '["crown"]', X'00'
            )
            """,
            (world.id, camp.id, t1.id),
        )
        # Insert dirty non-history with is_major_event=1 and container with is_major_event=1
        conn.execute(
            """
            INSERT INTO lore_nodes (
                id, world_id, is_major_event, title, category, content, entity_tags_json
            )
            VALUES ('ln_dirty_secret', ?, 1, 'Dirty Secret', 'secret', 'Must clear flag.', '["secret"]')
            """,
            (world.id,),
        )
        conn.execute(
            "INSERT INTO location_containers (id, world_id, depth, name, description, created_at) VALUES ('c_pre', ?, 1, 'Dock', 'Wood dock.', '2026-01-01T00:00:00Z')",
            (world.id,),
        )
        conn.execute(
            """
            INSERT INTO lore_nodes (
                id, world_id, container_id, is_major_event, title, category, content, entity_tags_json
            )
            VALUES ('ln_dirty_cont', ?, 'c_pre', 1, 'Container Event', 'history', 'Must clear flag.', '["dock"]')
            """,
            (world.id,),
        )
        conn.commit()
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.close()

    # Re-run init_db() -> applies m0003
    repo.init_db()
    # Second run must remain completely idempotent
    conn_check = repo._connect()
    try:
        m0003.MIGRATION.up(MigrationContext(conn=conn_check, media_dir=Path(repo.media_dir)))
        conn_check.commit()

        cols = {
            r["name"] for r in conn_check.execute("PRAGMA table_info(lore_nodes)").fetchall()
        }
        assert "event_timestamp" in cols

        legacy_w = conn_check.execute(
            "SELECT title, event_timestamp, is_major_event FROM lore_nodes WHERE id = 'ln_legacy_world'"
        ).fetchone()
        assert legacy_w["title"] == "Crown Shattered at Dawn"
        assert legacy_w["event_timestamp"] == "1420-05-10 15:45"
        assert legacy_w["is_major_event"] == 1

        dirty_sec = conn_check.execute(
            "SELECT is_major_event, event_timestamp FROM lore_nodes WHERE id = 'ln_dirty_secret'"
        ).fetchone()
        assert dirty_sec["is_major_event"] == 0
        assert dirty_sec["event_timestamp"] is None

        dirty_cont = conn_check.execute(
            "SELECT is_major_event FROM lore_nodes WHERE id = 'ln_dirty_cont'"
        ).fetchone()
        assert dirty_cont["is_major_event"] == 0

        loc_me_rows = conn_check.execute(
            """
            SELECT id, location_id, title, event_timestamp, category, is_major_event
            FROM lore_nodes
            WHERE created_at_turn_id = ? AND location_id = ?
            """,
            (t2.id, locs[0].id),
        ).fetchall()
        assert len(loc_me_rows) == 1
        assert loc_me_rows[0]["title"] == "Harbor Flooded by Levee Breach"
        assert loc_me_rows[0]["event_timestamp"] == "1420-05-11 11:20"
        assert loc_me_rows[0]["category"] == "history"
        assert loc_me_rows[0]["is_major_event"] == 1

        post_turn_raw = json.loads(
            conn_check.execute(
                "SELECT post_turn_json FROM turn_nodes WHERE id = ?", (t2.id,)
            ).fetchone()["post_turn_json"]
        )
        assert post_turn_raw["major_event"]["title"] == "Harbor Flooded by Levee Breach"
        assert post_turn_raw["major_event"]["lore_node_id"] == loc_me_rows[0]["id"]

        vec_world = conn_check.execute(
            "SELECT title FROM vector_entries WHERE id = 'ln_legacy_world'"
        ).fetchone()
        assert vec_world is not None and vec_world["title"] == "Crown Shattered at Dawn [1420-05-10]"
    finally:
        conn_check.close()


def test_world_editor_metadata_diff_and_campaign_upsert_preserves_siblings(
    empty_repo: CantinaRepository,
) -> None:
    repo = empty_repo
    user = seed_user(repo)
    world, locs = seed_linear_world(
        repo,
        owner_id=user.id,
        global_rules=_rules("1420-05-10 09:00"),
        lore_nodes=[
            WorldLoreNodeDraft(
                title="Founding Treaty",
                category="history",
                content="Signed on the marble bridge.",
                entity_tags=["treaty"],
                event_timestamp="1390-04-12",
                is_major_event=True,
            )
        ],
    )
    orig = repo.get_world(world.id, base_only=True)
    updated_lore = [
        orig.lore_nodes[0].model_copy(
            update={"event_timestamp": "1391-06-01", "is_major_event": False}
        )
    ]
    payload = WorldUpdatePayload(
        name=orig.name,
        global_rules=orig.global_rules,
        containers=orig.containers,
        locations=orig.locations,
        edges=orig.edges,
        lore_nodes=updated_lore,
    )
    assert _world_payload_differs(orig, payload, orig.locations, orig.edges, orig.unsupported_fields)

    saved_world = repo.update_world(world.id, payload, owner_id=user.id)
    assert saved_world.lore_nodes[0].event_timestamp == "1391-06-01"
    assert saved_world.lore_nodes[0].is_major_event is False
    conn_v = repo._connect()
    try:
        v_row = conn_v.execute(
            "SELECT title FROM vector_entries WHERE id = ?", (saved_world.lore_nodes[0].id,)
        ).fetchone()
    finally:
        conn_v.close()
    assert v_row is not None and v_row["title"] == "Founding Treaty [1391-06-01]"

    # Re-enable is_major_event only -> _world_payload_differs detects it
    payload_me_only = payload.model_copy(
        update={
            "lore_nodes": [
                saved_world.lore_nodes[0].model_copy(update={"is_major_event": True})
            ]
        }
    )
    assert _world_payload_differs(
        saved_world,
        payload_me_only,
        saved_world.locations,
        saved_world.edges,
        saved_world.unsupported_fields,
    )
    saved_world2 = repo.update_world(world.id, payload_me_only, owner_id=user.id)
    assert saved_world2.lore_nodes[0].is_major_event is True

    # Campaign lore upsert must preserve existing sibling Major Event flags & timestamps
    char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Mira")
    camp = seed_campaign(repo, owner_id=user.id, world_id=world.id, character_id=char.id)
    bundle_after, new_id = asyncio.run(
        repo.aupsert_campaign_world_lore_entry(
            camp.id,
            WorldLoreNodeDraft(
                title="Bell Tower Pact",
                category="history",
                content="Struck at midnight.",
                entity_tags=["bell tower"],
                event_timestamp="1420-05-10 09:00",
                is_major_event=True,
            ),
            owner_id=user.id,
        )
    )
    sibling = next(ln for ln in bundle_after.world_lore_nodes if ln.title == "Founding Treaty")
    created = next(ln for ln in bundle_after.world_lore_nodes if ln.id == new_id)
    assert sibling.is_major_event is True
    assert sibling.event_timestamp == "1391-06-01"
    assert created.is_major_event is True
    assert created.event_timestamp == "1420-05-10 09:00"
    assert locs[0].id


def test_save_world_history_clock_cutoff_base_preservation_and_spoiler_safety(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("clock_keeper", role="admin")

    world, locs = seed_linear_world(
        repo,
        owner_id=user_id,
        names=("Gate", "Archive"),
        locked_edges=(0,),
        global_rules=_rules("2094-11-15 12:00"),
        lore_nodes=[
            WorldLoreNodeDraft(
                title="Base Prior Major",
                category="history",
                content="Ancient crisis from base world.",
                entity_tags=["crisis"],
                event_timestamp="2080-01-01",
                is_major_event=True,
            ),
            WorldLoreNodeDraft(
                title="Base Exact Clock",
                category="history",
                content="Happened right at starting timestamp.",
                entity_tags=["exact"],
                event_timestamp="2094-11-15 12:00",
            ),
            WorldLoreNodeDraft(
                title="Base Same Day DateOnly",
                category="history",
                content="Same calendar day with date-only format.",
                entity_tags=["day"],
                event_timestamp="2094-11-15",
            ),
            WorldLoreNodeDraft(
                title="Base Undated Legend",
                category="history",
                content="Before calendar reckoning.",
                entity_tags=["legend"],
            ),
            WorldLoreNodeDraft(
                title="Base Future World History",
                category="history",
                content="Authored later prophecy.",
                entity_tags=["future"],
                event_timestamp="2094-11-16",
            ),
            WorldLoreNodeDraft(
                title="Base Rumor Vault",
                category="rumor",
                content="Rumor about the vault code.",
                entity_tags=["vault"],
            ),
        ],
    )
    # Add an L1 container with future history + a future history entry on unvisited Archive location
    base_w = repo.get_world(world.id, base_only=True)
    cont_d1 = LocationContainer(
        id=f"cont_{uuid.uuid4().hex[:8]}",
        world_id=world.id,
        depth=1,
        name="Clocktower",
        description="A tall tower.",
        lore_nodes=[
            LoreNode(
                id=f"ln_ch_{uuid.uuid4().hex[:8]}",
                world_id=world.id,
                container_id="placeholder",
                title="Container Future Ringing",
                category="history",
                content="Future bell ringing.",
                entity_tags=["bell"],
                event_timestamp="2094-11-18 09:00",
            )
        ],
    )
    cont_d1 = cont_d1.model_copy(
        update={
            "lore_nodes": [
                cont_d1.lore_nodes[0].model_copy(update={"container_id": cont_d1.id})
            ]
        }
    )
    archive_loc = locs[1].model_copy(
        update={
            "lore_nodes": [
                LoreNode(
                    id=f"ln_unvis_{uuid.uuid4().hex[:8]}",
                    world_id=world.id,
                    location_id=locs[1].id,
                    title="Unvisited Archive Future",
                    category="history",
                    content="Hidden in unvisited room.",
                    entity_tags=["archive"],
                    event_timestamp="2094-11-19 08:00",
                )
            ]
        }
    )
    world = repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=base_w.name,
            global_rules=base_w.global_rules,
            containers=[cont_d1],
            locations=[locs[0].model_copy(update={"container_id": cont_d1.id}), archive_loc],
            edges=[e.model_copy(update={"is_secret": True}) for e in base_w.edges],
            lore_nodes=base_w.lore_nodes,
        ),
        owner_id=user_id,
    )

    char = seed_character(repo, owner_id=user_id, world_id=world.id, name="Veyra")
    camp = seed_campaign(repo, owner_id=user_id, world_id=world.id, character_id=char.id)
    root_id = repo.get_campaign_state_bundle(camp.id).active_branch_turns[0].id
    _append_snapshot_turn(
        repo,
        campaign_id=camp.id,
        world_id=world.id,
        location_id=locs[0].id,
        parent_turn_id=root_id,
        turn_id="t_cut_1",
        depth=1,
        world_timestamp="2094-11-17 16:00",
    )
    # Add a campaign-created Major Event at 2094-11-17 16:00
    asyncio.run(
        repo.aadd_clerk_world_major_event_lore(
            campaign_id=camp.id,
            world_id=world.id,
            turn_id="t_cut_1",
            title="Siege of the Gate",
            content="The gate fell to raiders.",
            keywords=["gate", "raiders"],
            event_timestamp="2094-11-17 16:00",
        )
    )

    # 1. Spoiler-safe preview when unlock_lore=False must NOT count Unvisited Archive Future!
    prev_locked = client.get(f"/api/campaigns/{camp.id}/save-world-preview", headers=headers).json()
    locked_counts = prev_locked["future_history_excluded_counts"]
    # Visible future entries against base clock (2094-11-15 12:00):
    # Base Future World History (2094-11-16) + Container Future Ringing (2094-11-18) = 2 (without campaign major)
    assert locked_counts["base_clock_without_major"] == 2
    assert locked_counts["base_clock_with_major"] == 3
    assert locked_counts["current_clock_without_major"] == 1
    assert locked_counts["current_clock_with_major"] == 1

    # With unlock_lore=True, Unvisited Archive Future (2094-11-19) is also counted!
    client.patch(f"/api/campaigns/{camp.id}/world-settings", json={"unlock_lore": True}, headers=headers)
    prev_gm = client.get(f"/api/campaigns/{camp.id}/save-world-preview", headers=headers).json()
    assert prev_gm["future_history_excluded_counts"]["base_clock_without_major"] == 3
    assert prev_gm["future_history_excluded_counts"]["base_clock_with_major"] == 4
    assert prev_gm["future_history_excluded_counts"]["current_clock_with_major"] == 2

    # 2. Save with include_major_events=False, use_current_clock=False, allow_future_history=False
    # Base Prior Major MUST survive! Base Exact Clock, Same Day DateOnly, Base Undated Legend MUST survive!
    # Future entries & campaign Major Event MUST be excluded!
    res_default = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={
            "mode": "save_as",
            "name": "Cutoff Default Copy",
            "include_major_events": False,
            "use_current_clock": False,
            "allow_future_history": False,
        },
        headers=headers,
    ).json()
    default_titles = {ln["title"] for ln in res_default["world"]["lore_nodes"]}
    assert {
        "Base Prior Major",
        "Base Exact Clock",
        "Base Same Day DateOnly",
        "Base Undated Legend",
    } <= default_titles
    base_prior = next(ln for ln in res_default["world"]["lore_nodes"] if ln["title"] == "Base Prior Major")
    assert base_prior["is_major_event"] is True
    assert "Base Future World History" not in default_titles
    assert "Siege of the Gate" not in default_titles
    assert res_default["world"]["containers"][0]["lore_nodes"] == []
    saved_archive = next(l for l in res_default["world"]["locations"] if l["name"] == "Archive")
    assert saved_archive["lore_nodes"] == []

    # 3. include_major_events=True WITHOUT advancing clock (base clock 2094-11-15) excludes 2094-11-17 Siege!
    res_no_advance = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={
            "mode": "save_as",
            "name": "Cutoff No Advance",
            "include_major_events": True,
            "use_current_clock": False,
            "allow_future_history": False,
        },
        headers=headers,
    ).json()
    assert "Siege of the Gate" not in {ln["title"] for ln in res_no_advance["world"]["lore_nodes"]}

    # 4. allow_future_history=True retains ALL future entries!
    res_time_travel = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={
            "mode": "save_as",
            "name": "Time Travel Copy",
            "include_major_events": True,
            "use_current_clock": False,
            "allow_future_history": True,
        },
        headers=headers,
    ).json()
    tt_titles = {ln["title"] for ln in res_time_travel["world"]["lore_nodes"]}
    assert "Base Future World History" in tt_titles
    assert "Siege of the Gate" in tt_titles
    assert len(res_time_travel["world"]["containers"][0]["lore_nodes"]) == 1
    tt_archive = next(l for l in res_time_travel["world"]["locations"] if l["name"] == "Archive")
    assert tt_archive["lore_nodes"][0]["title"] == "Unvisited Archive Future"


def test_save_world_custom_calendar_provenance_fallback_and_zcc_world_roundtrip(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("calendar_author", role="admin")

    world, locs = seed_linear_world(
        repo,
        owner_id=user_id,
        names=("Spire", "Undercroft"),
        global_rules=_rules("Third Age, Year 12 (+0m)"),
        lore_nodes=[
            WorldLoreNodeDraft(
                title="Charter of the Spire",
                category="history",
                content="Forged in the First Age.",
                entity_tags=["charter"],
                event_timestamp="First Age, Year 9",
                is_major_event=True,
            )
        ],
    )
    base_w = repo.get_world(world.id, base_only=True)
    cont_d1 = LocationContainer(
        id=f"cont_cc_{uuid.uuid4().hex[:8]}",
        world_id=world.id,
        depth=1,
        name="Spire Ward",
        description="Upper ward.",
        lore_nodes=[
            LoreNode(
                id=f"ln_cont_cc_{uuid.uuid4().hex[:8]}",
                world_id=world.id,
                container_id="placeholder",
                title="Ward Charter",
                category="history",
                content="Raised in Year 2.",
                entity_tags=["ward"],
                event_timestamp="Second Age, Year 2",
            )
        ],
    )
    cont_d1 = cont_d1.model_copy(
        update={
            "lore_nodes": [cont_d1.lore_nodes[0].model_copy(update={"container_id": cont_d1.id})]
        }
    )
    spire_loc = locs[0].model_copy(
        update={
            "container_id": cont_d1.id,
            "lore_nodes": [
                LoreNode(
                    id=f"ln_loc_cc_{uuid.uuid4().hex[:8]}",
                    world_id=world.id,
                    location_id=locs[0].id,
                    title="Beacon Ignited",
                    category="history",
                    content="Signal lit.",
                    entity_tags=["beacon"],
                    event_timestamp="Third Age, Year 5",
                    is_major_event=True,
                )
            ],
        }
    )
    world = repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=base_w.name,
            global_rules=base_w.global_rules,
            containers=[cont_d1],
            locations=[spire_loc, locs[1]],
            edges=base_w.edges,
            lore_nodes=base_w.lore_nodes,
        ),
        owner_id=user_id,
    )

    # Custom calendar provenance fallback check in Save World
    char = seed_character(repo, owner_id=user_id, world_id=world.id, name="Orin")
    camp = seed_campaign(repo, owner_id=user_id, world_id=world.id, character_id=char.id)
    root_id = repo.get_campaign_state_bundle(camp.id).active_branch_turns[0].id
    _append_snapshot_turn(
        repo,
        campaign_id=camp.id,
        world_id=world.id,
        location_id=spire_loc.id,
        parent_turn_id=root_id,
        turn_id="t_custom_1",
        depth=1,
        world_timestamp="Third Age, Year 14 (+10m)",
    )
    asyncio.run(
        repo.aadd_clerk_world_major_event_lore(
            campaign_id=camp.id,
            world_id=world.id,
            turn_id="t_custom_1",
            title="Spire Beacon Shattered",
            content="Shattered in Year 14.",
            keywords=["beacon"],
            event_timestamp="Third Age, Year 14 (+10m)",
        )
    )
    # Without advancing clock: unparseable custom calendar drops campaign-created Major Event, keeps base
    save_custom = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={
            "mode": "save_as",
            "name": "Custom Fallback World",
            "include_major_events": True,
            "use_current_clock": False,
        },
        headers=headers,
    ).json()
    custom_titles = {ln["title"] for ln in save_custom["world"]["lore_nodes"]}
    assert "Charter of the Spire" in custom_titles
    assert "Spire Beacon Shattered" not in custom_titles

    # .zcc World export -> import round-trip preserves event_timestamp and is_major_event across World/Location/Container
    exp_res = client.get(
        f"/api/export/world/{world.id}?include_characters=false&include_media=false",
        headers=headers,
    )
    assert exp_res.status_code == 200
    with zipfile.ZipFile(None if False else __import__("io").BytesIO(exp_res.content), "r") as zf:
        worlds_raw = json.loads(zf.read("worlds.json"))
        assert worlds_raw[0]["lore_nodes"][0]["event_timestamp"] == "First Age, Year 9"
        assert worlds_raw[0]["lore_nodes"][0]["is_major_event"] is True

    ins = client.post(
        "/api/import/inspect",
        files={"file": ("world.zcc", exp_res.content, "application/octet-stream")},
        headers=headers,
    ).json()
    commit = client.post(
        "/api/import/commit",
        json={"staged_token": ins["staged_token"], "world_conflict_mode": "copy"},
        headers=headers,
    )
    assert commit.status_code == 200, commit.text
    imported_world = next(
        w for w in repo.list_worlds(owner_id=user_id) if w.id != world.id
    )
    assert imported_world.lore_nodes[0].event_timestamp == "First Age, Year 9"
    assert imported_world.lore_nodes[0].is_major_event is True
    imported_spire = next(l for l in imported_world.locations if l.name == "Spire")
    assert imported_spire.lore_nodes[0].event_timestamp == "Third Age, Year 5"
    assert imported_spire.lore_nodes[0].is_major_event is True
    assert imported_world.containers[0].lore_nodes[0].event_timestamp == "Second Age, Year 2"
    assert imported_world.containers[0].lore_nodes[0].is_major_event is False


def test_update_existing_save_location_major_events_and_negative_timestamp_guards(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("audit_guard", role="admin")

    # T2: GmWorldLoreDraftLLMOutput clamps overlong event_timestamp on history and clears on non-history
    gm_hist = GmWorldLoreDraftLLMOutput.model_validate(
        {
            "category": "history",
            "title": "Long Era Note",
            "entity_tags": ["era"],
            "content": "A chronicle with overly verbose timestamp.",
            "event_timestamp": "Y" * 90,
            "is_major_event": True,
        }
    )
    assert gm_hist.event_timestamp is not None and len(gm_hist.event_timestamp) == 64
    assert gm_hist.is_major_event is True

    gm_rumor = GmWorldLoreDraftLLMOutput.model_validate(
        {
            "category": "rumor",
            "title": "Tavern Whisper",
            "entity_tags": ["whisper"],
            "content": "Rumored in alleys.",
            "event_timestamp": "1420-05-10",
            "is_major_event": True,
        }
    )
    assert gm_rumor.event_timestamp is None
    assert gm_rumor.is_major_event is False

    # T1 & T3: Base Location Major Event + Campaign Location Major Event + update_existing + reclassification
    world, locs = seed_linear_world(
        repo,
        owner_id=user_id,
        names=("Plaza", "Docks"),
        global_rules=_rules("2094-11-15 10:00"),
    )
    base_w = repo.get_world(world.id, base_only=True)
    plaza_with_base_me = locs[0].model_copy(
        update={
            "lore_nodes": [
                LoreNode(
                    id=f"ln_base_loc_me_{uuid.uuid4().hex[:8]}",
                    world_id=world.id,
                    location_id=locs[0].id,
                    title="Old Plaza Fire",
                    category="history",
                    content="Burned in the early founding decade.",
                    entity_tags=["plaza", "fire"],
                    event_timestamp="2088-03-04",
                    is_major_event=True,
                )
            ]
        }
    )
    world = repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=base_w.name,
            global_rules=base_w.global_rules,
            containers=base_w.containers,
            locations=[plaza_with_base_me, locs[1]],
            edges=base_w.edges,
            lore_nodes=base_w.lore_nodes,
        ),
        owner_id=user_id,
    )

    char = seed_character(repo, owner_id=user_id, world_id=world.id, name="Rhea")
    camp = seed_campaign(repo, owner_id=user_id, world_id=world.id, character_id=char.id)
    client.patch(f"/api/campaigns/{camp.id}/world-settings", json={"unlock_lore": True}, headers=headers)
    root_id = repo.get_campaign_state_bundle(camp.id).active_branch_turns[0].id
    _append_snapshot_turn(
        repo,
        campaign_id=camp.id,
        world_id=world.id,
        location_id=locs[0].id,
        parent_turn_id=root_id,
        turn_id="t_loc_me",
        depth=1,
        world_timestamp="2094-11-18 13:00",
        major_event=MajorEventRecord(
            id="me_loc_1",
            turn_id="t_loc_me",
            scope="location",
            title="Plaza Fountain Raised",
            summary="Citizens raised a granite fountain in the plaza.",
            keywords=["plaza", "fountain"],
            location_id=locs[0].id,
            location_name=locs[0].name,
            date_label="2094-11-18",
        ),
    )
    created_loc_me = asyncio.run(
        repo.aadd_clerk_location_major_event_lore(
            campaign_id=camp.id,
            world_id=world.id,
            turn_id="t_loc_me",
            location_id=locs[0].id,
            location_name=locs[0].name,
            title="Plaza Fountain Raised",
            content="Citizens raised a granite fountain in the plaza.",
            keywords=["plaza", "fountain"],
            event_timestamp="2094-11-18 13:00",
        )
    )

    # T2 negative: PATCH /major-events/{turn_id} with > 64 char event_timestamp returns HTTP 422
    bad_patch = client.patch(
        f"/api/campaigns/{camp.id}/major-events/t_loc_me",
        json={
            "title": "Plaza Fountain Raised",
            "summary": "Granite fountain.",
            "keywords": ["fountain"],
            "event_timestamp": "Z" * 65,
        },
        headers=headers,
    )
    assert bad_patch.status_code == 422

    # Preview counts campaign Location Major Event
    prev = client.get(f"/api/campaigns/{camp.id}/save-world-preview", headers=headers).json()
    assert prev["counts"]["major_events"] == 1
    assert prev["future_history_excluded_counts"]["base_clock_with_major"] == 1

    # Save World WITHOUT include_major_events retains base Location Major Event, drops campaign Location ME
    copy_no_me = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={
            "mode": "save_as",
            "name": "No Campaign Loc ME",
            "include_major_events": False,
            "use_current_clock": True,
        },
        headers=headers,
    ).json()
    copy_plaza = next(l for l in copy_no_me["world"]["locations"] if l["name"] == "Plaza")
    assert [ln["title"] for ln in copy_plaza["lore_nodes"]] == ["Old Plaza Fire"]
    assert copy_plaza["lore_nodes"][0]["is_major_event"] is True

    # Save World -> Update Existing WITH include_major_events=True & use_current_clock=True preserves both Location MEs
    upd_res = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={
            "mode": "update_existing",
            "name": world.name,
            "include_major_events": True,
            "use_current_clock": True,
        },
        headers=headers,
    )
    assert upd_res.status_code == 200, upd_res.text
    upd_plaza = next(l for l in upd_res.json()["world"]["locations"] if l["name"] == "Plaza")
    upd_loc_by_title = {ln["title"]: ln for ln in upd_plaza["lore_nodes"]}
    assert set(upd_loc_by_title) == {"Old Plaza Fire", "Plaza Fountain Raised"}
    assert upd_loc_by_title["Plaza Fountain Raised"]["is_major_event"] is True
    assert upd_loc_by_title["Plaza Fountain Raised"]["event_timestamp"] == "2094-11-18 13:00"

    # T3: Reclassifying campaign Location Major Event away from history via PUT /locations/{loc_id}/lore clears flags
    reclass_res = client.put(
        f"/api/campaigns/{camp.id}/locations/{locs[0].id}/lore",
        json={
            "lore_nodes": [
                {
                    "id": created_loc_me.id,
                    "title": "Plaza Fountain Rumor",
                    "category": "rumor",
                    "content": "Downgraded to local rumor.",
                    "entity_tags": ["fountain"],
                    "event_timestamp": "2094-11-18 13:00",
                    "is_major_event": True,
                }
            ]
        },
        headers=headers,
    )
    assert reclass_res.status_code == 200, reclass_res.text
    reclass_plaza = next(l for l in reclass_res.json()["visible_locations"] if l["id"] == locs[0].id)
    assert len(reclass_plaza["lore_nodes"]) == 1
    assert reclass_plaza["lore_nodes"][0]["category"] == "rumor"
    assert reclass_plaza["lore_nodes"][0]["event_timestamp"] is None
    assert reclass_plaza["lore_nodes"][0]["is_major_event"] is False

    # T2: Defensive clamp in .zcc import when archived world JSON has > 64 char event_timestamp
    zcc_bytes = client.get(
        f"/api/export/world/{upd_res.json()['world']['id']}?include_characters=false&include_media=false",
        headers=headers,
    ).content
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(zcc_bytes), "r") as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename == "worlds.json":
                wlist = json.loads(raw)
                wlist[0]["locations"][0]["lore_nodes"][0]["event_timestamp"] = "A" * 95
                raw = json.dumps(wlist).encode("utf-8")
            zout.writestr(item, raw)
    ins2 = client.post(
        "/api/import/inspect",
        files={"file": ("overlong.zcc", buf.getvalue(), "application/octet-stream")},
        headers=headers,
    ).json()
    commit2 = client.post(
        "/api/import/commit",
        json={"staged_token": ins2["staged_token"], "world_conflict_mode": "copy"},
        headers=headers,
    )
    assert commit2.status_code == 200, commit2.text
    clamped_w = max(
        (w for w in repo.list_worlds(owner_id=user_id) if w.id != world.id),
        key=lambda w: w.created_at,
    )
    assert len(clamped_w.locations[0].lore_nodes[0].event_timestamp or "") == 64

    # T2: m0003 backfill clamps > 64 char world_state_snapshots.world_timestamp without crashing
    conn_m = repo._connect()
    try:
        conn_m.execute(
            "INSERT INTO lore_nodes (id, world_id, campaign_id, created_at_turn_id, is_major_event, title, category, content, entity_tags_json) "
            "VALUES ('ln_m0003_long', ?, ?, 't_loc_me', 1, 'Overlong Backfill Event', 'history', 'Body', '[\"tag\"]')",
            (world.id, camp.id),
        )
        conn_m.execute(
            "UPDATE turn_nodes SET post_turn_json = NULL WHERE id = 't_loc_me'"
        )
        conn_m.execute(
            "UPDATE world_state_snapshots SET world_timestamp = ? WHERE turn_id = 't_loc_me'",
            ("Era-" * 25,),
        )
        m0003.MIGRATION.up(MigrationContext(conn=conn_m, media_dir=Path(repo.media_dir)))
        row_m = conn_m.execute("SELECT event_timestamp FROM lore_nodes WHERE id = 'ln_m0003_long'").fetchone()
        assert row_m["event_timestamp"] is not None and len(row_m["event_timestamp"]) == 64
    finally:
        conn_m.close()


def test_history_clock_filter_strict_false_clamps_overlong_timestamp() -> None:
    from app.db.repos.worlds.history_clock_filter import is_history_lore_within_starting_clock
    from app.schemas.world import LoreNode

    long_node = LoreNode.model_construct(
        id="ln_long",
        world_id="w1",
        location_id=None,
        container_id=None,
        campaign_id="c1",
        created_at_turn_id="t1",
        origin_lore_id=None,
        is_major_event=False,
        event_timestamp="2084-01-01 00:00 " + ("X" * 90),
        title="Long TS",
        category="history",
        content="Historical note.",
        entity_tags=[],
    )
    assert is_history_lore_within_starting_clock(
        long_node,
        "2084-06-01 00:00",
        use_current_clock=False,
    ) is False
    assert is_history_lore_within_starting_clock(
        long_node,
        "2084-06-01 00:00",
        use_current_clock=True,
    ) is True


@pytest.mark.asyncio
async def test_location_major_event_vector_backfill_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.db.provider_store import ProviderStore
    from app.providers.seeder import (
        LOCATION_MAJOR_EVENT_VECTOR_BACKFILL_META_KEY,
        ensure_location_major_event_vector_backfill,
    )

    monkeypatch.delenv("CYBERCANTINA_DISABLE_AUTO_TURN_BACKFILL", raising=False)
    repo = CantinaRepository(str(tmp_path / "loc_me_vec.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world, locs = seed_linear_world(repo, owner_id=user.id)
    loc_id = locs[0].id
    loc_name = locs[0].name
    char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Kael")
    camp = seed_campaign(repo, owner_id=user.id, world_id=world.id, character_id=char.id)

    conn = repo._connect()
    try:
        conn.execute(
            """
            INSERT INTO lore_nodes (
                id, world_id, location_id, container_id, campaign_id,
                created_at_turn_id, origin_lore_id, is_major_event, event_timestamp,
                title, category, content, entity_tags_json
            )
            VALUES (
                'lore_evt_legacy1', ?, ?, NULL, ?, ?, NULL, 1, '2084-06-15 14:00',
                'Dockside Riot', 'history', 'Protesters blocked Pier 4.', '["riot","pier"]'
            )
            """,
            (world.id, loc_id, camp.id, camp.active_leaf_turn_id),
        )
        # Tombstoned legacy location major event preserves superseded_at_turn_ids_json on backfill
        conn.execute(
            """
            INSERT INTO lore_nodes (
                id, world_id, location_id, container_id, campaign_id,
                created_at_turn_id, origin_lore_id, is_major_event, event_timestamp,
                title, category, content, entity_tags_json
            )
            VALUES (
                'lore_evt_tomb1', ?, ?, NULL, ?, ?, NULL, 1, '2084-06-16 09:00',
                'Retconned Skirmish', 'history', 'Later deleted on a branch.', '["skirmish"]'
            )
            """,
            (world.id, loc_id, camp.id, camp.active_leaf_turn_id),
        )
        conn.execute(
            "INSERT INTO campaign_lore_tombstones (campaign_id, turn_id, lore_id) VALUES (?, ?, ?)",
            (camp.id, camp.active_leaf_turn_id, "lore_evt_tomb1"),
        )
        # Negative case: secret location lore must NEVER be backfilled into vector_entries
        conn.execute(
            """
            INSERT INTO lore_nodes (
                id, world_id, location_id, container_id, campaign_id,
                created_at_turn_id, origin_lore_id, is_major_event, event_timestamp,
                title, category, content, entity_tags_json
            )
            VALUES (
                'lore_sec_skip', ?, ?, NULL, ?, ?, NULL, 0, NULL,
                'Hidden Vault', 'secret', 'Secret floor hatch.', '["vault"]'
            )
            """,
            (world.id, loc_id, camp.id, camp.active_leaf_turn_id),
        )
        conn.commit()
    finally:
        conn.close()

    task = await ensure_location_major_event_vector_backfill(repo, batch_size=8)
    assert task is not None
    await task

    conn2 = repo._connect()
    try:
        vec = conn2.execute(
            "SELECT * FROM vector_entries WHERE id = 'lore_evt_legacy1'"
        ).fetchone()
        assert vec is not None
        assert vec["source_type"] == "location_lore"
        assert vec["world_id"] == world.id
        assert vec["location_id"] == loc_id
        assert vec["campaign_id"] == camp.id
        assert vec["anchor_turn_id"] == camp.active_leaf_turn_id
        assert loc_name in vec["title"]
        assert "[2084-06-15]" in vec["title"]

        vec_tomb = conn2.execute(
            "SELECT superseded_at_turn_ids_json FROM vector_entries WHERE id = 'lore_evt_tomb1'"
        ).fetchone()
        assert vec_tomb is not None
        assert json.loads(vec_tomb["superseded_at_turn_ids_json"]) == [camp.active_leaf_turn_id]

        assert (
            conn2.execute("SELECT 1 FROM vector_entries WHERE id = 'lore_sec_skip'").fetchone()
            is None
        )
    finally:
        conn2.close()

    assert ProviderStore(repo.db_path).get_meta(LOCATION_MAJOR_EVENT_VECTOR_BACKFILL_META_KEY) == "1"
    # Second direct backfill call & startup helper call are idempotent (0 inserted / None returned)
    assert await repo.vector_store.backfill_missing_location_major_event_vectors() == 0
    assert await ensure_location_major_event_vector_backfill(repo, batch_size=8) is None
