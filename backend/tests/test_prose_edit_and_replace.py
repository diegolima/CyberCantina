"""Unit, API, migration, ZCC, and turn_verbatim re-indexing tests for manual prose tweaking & replace."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np

from app.db.migrations import discover_migrations
from app.db.repository import CantinaRepository
from app.db.turn_verbatim import collect_turn_verbatim_rows_for_turn_ids
from app.db.vector_backfill import reindex_turn_verbatim_entries
import app.db.vector_store as vs_module
from app.schemas.character import CognitionBlock
from app.schemas.persona import PersonaCreatePayload
from app.schemas.telemetry import TurnTelemetry
from app.schemas.turn import PreTurnAnalysis, TurnNodeRecord
from app.schemas.world import LocationNodeDraft
from app.services.prose_replace import apply_literal_replace, normalize_manual_prose
from app.services.zcc.campaign_export import _extract_turns
from app.services.zcc.campaign_ingest_structure import _insert_turn_nodes
from tests.factories import seed_character, seed_user, seed_world


def _seed_campaign(repo: CantinaRepository, owner_id: str | None = None, name: str = "Prose Edit Test"):
    if owner_id is None:
        owner_id = seed_user(repo).id
    world = seed_world(
        repo,
        owner_id=owner_id,
        name="Harbor Station",
        locations=[
            LocationNodeDraft(
                key="dock",
                name="Docking Bay",
                summary="Busy docking concourse.",
                description="Steel arches overhang the slip.",
                is_starting_location=True,
            )
        ],
    )
    persona = repo.create_persona(
        PersonaCreatePayload(name="Vex Mercer", persona_bio="Pilot"),
        owner_id=owner_id,
    )
    char = seed_character(repo, owner_id=owner_id, world_id=world.id, name="Sora Lin")
    campaign = repo.create_campaign(
        name=name,
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=owner_id,
    )
    bundle = repo.get_campaign_state_bundle(campaign.id, owner_id=owner_id)
    return world, persona, char, campaign, bundle.active_branch_turns[0]


def _save_turn(
    repo: CantinaRepository,
    *,
    turn_id: str,
    campaign_id: str,
    parent: TurnNodeRecord,
    actor_id: str,
    raw_prose: str,
    user_message: str = "Continue.",
    telemetry: TurnTelemetry | None = None,
) -> TurnNodeRecord:
    return repo.save_turn_node(
        turn_id=turn_id,
        campaign_id=campaign_id,
        parent_turn_id=parent.id,
        depth_index=parent.depth_index + 1,
        user_message=user_message,
        actor_id=actor_id,
        raw_prose=raw_prose,
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(
            user_sentiment="neutral",
            subtext_interpretation="beat",
            spatial_intent="stay",
        ),
        world_snapshot=parent.world_snapshot.model_copy(update={"turn_id": turn_id}),
        character_state=parent.character_state.model_copy(update={"turn_id": turn_id}) if parent.character_state else None,
        recalled_items=[],
        telemetry=telemetry,
    )


def _set_active_leaf(repo: CantinaRepository, campaign_id: str, turn_id: str) -> None:
    with repo._connect() as conn:
        conn.execute(
            "UPDATE campaigns SET active_leaf_turn_id = ? WHERE id = ?",
            (turn_id, campaign_id),
        )
        conn.commit()


def _insert_chapter(
    repo: CantinaRepository,
    *,
    chapter_id: str,
    campaign_id: str,
    start_turn_id: str,
    end_turn_id: str,
    title: str = "Chapter One",
) -> None:
    with repo._connect() as conn:
        conn.execute(
            """
            INSERT INTO campaign_chapters (
                id, campaign_id, start_turn_id, end_turn_id, title, summary, novel_prose,
                status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, '', 'Closed prose.', 'ready', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
            """,
            (chapter_id, campaign_id, start_turn_id, end_turn_id, title),
        )
        conn.commit()


def test_normalize_manual_prose_and_literal_replace_engine() -> None:
    assert normalize_manual_prose("  Hello\r\n\r\nworld\x00!\tEnd  ") == "Hello\n\nworld!\tEnd"
    assert normalize_manual_prose("Age < 30 and > 18") == "Age < 30 and > 18"
    assert normalize_manual_prose("   \x07\r\n  ") == ""

    # Whole word avoids partial matches ("beat" vs "heartbeat")
    ww = apply_literal_replace(
        "My heartbeat skipped a beat in the quiet hall.",
        "beat",
        "pulse",
        whole_word=True,
    )
    assert ww.match_count == 1
    assert ww.proposed_prose == "My heartbeat skipped a pulse in the quiet hall."

    # Preserve capitalization (ALL CAPS, capitalized start, and 2-word Title Case)
    pc = apply_literal_replace(
        "OZONE hung thick. Ozone Faded. ozone lingered.",
        "ozone",
        "copper scent",
        case_sensitive=False,
        preserve_case=True,
    )
    assert pc.match_count == 3
    assert pc.proposed_prose == "COPPER SCENT hung thick. Copper scent Faded. copper scent lingered."

    tc = apply_literal_replace(
        "She Let Out a sigh, then let out a laugh.",
        "let out",
        "heaved out",
        case_sensitive=False,
        preserve_case=True,
    )
    assert tc.match_count == 2
    assert tc.proposed_prose == "She Heaved Out a sigh, then heaved out a laugh."

    # Case-sensitive matches exact casing only
    cs = apply_literal_replace("Ozone and ozone.", "Ozone", "Salt", case_sensitive=True)
    assert cs.match_count == 1
    assert cs.proposed_prose == "Salt and ozone."

    # Unicode length-expanding lowercase ('İ' -> 'i\u0307') preserves exact slice indices
    uni = apply_literal_replace(
        "İstanbul harbor smelled of ozone today.",
        "ozone",
        "brine",
        case_sensitive=False,
        preserve_case=True,
    )
    assert uni.match_count == 1
    assert uni.proposed_prose == "İstanbul harbor smelled of brine today."

    # Empty replacement tidies horizontal spaces & punctuation without collapsing paragraph breaks
    empty_del = apply_literal_replace(
        "She hesitated , then slowly spoke.\n\nNext paragraph stays.",
        "slowly",
        "",
        whole_word=True,
    )
    assert empty_del.match_count == 1
    assert empty_del.proposed_prose == "She hesitated, then spoke.\n\nNext paragraph stays."
    assert not empty_del.would_become_empty

    punct_del = apply_literal_replace(
        "He paused, just a beat before leaving.",
        "just a beat",
        "",
    )
    assert punct_del.proposed_prose == "He paused, before leaving."

    wiped = apply_literal_replace("only tic", "only tic", "")
    assert wiped.would_become_empty is True


def test_migration_m0020_present_and_turn_nodes_column_exists(tmp_path: Path) -> None:
    versions = [m.version for m in discover_migrations()]
    assert "0020_turn_original_raw_prose" in versions

    repo = CantinaRepository(str(tmp_path / "m20.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    with sqlite3.connect(repo.db_path) as conn:
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(turn_nodes)").fetchall()}
        assert "original_raw_prose" in cols


def test_prose_edit_api_lifecycle_chapter_locks_and_pending_guard(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    client, repo, _ = api_env
    headers_a, user_a, _ = api_user_factory("prose_edit_owner")
    headers_b, _, _ = api_user_factory("prose_edit_other")

    _, _, char, campaign, root = _seed_campaign(repo, user_a)
    t1 = _save_turn(repo, turn_id="pe_t1", campaign_id=campaign.id, parent=root, actor_id=char.id, raw_prose="Turn 1 ozone.")
    t2 = _save_turn(repo, turn_id="pe_t2", campaign_id=campaign.id, parent=t1, actor_id=char.id, raw_prose="Turn 2 interior ozone.")
    t3 = _save_turn(repo, turn_id="pe_t3", campaign_id=campaign.id, parent=t2, actor_id=char.id, raw_prose="Turn 3 end ozone.")
    t4 = _save_turn(repo, turn_id="pe_t4", campaign_id=campaign.id, parent=t3, actor_id=char.id, raw_prose="Turn 4 shared ancestor ozone.")
    # Active branch leaf: t5; alternate sibling branch leaf: t5_alt
    t5 = _save_turn(repo, turn_id="pe_t5", campaign_id=campaign.id, parent=t4, actor_id=char.id, raw_prose="Turn 5 active ozone.")
    t5_alt = _save_turn(repo, turn_id="pe_t5_alt", campaign_id=campaign.id, parent=t4, actor_id=char.id, raw_prose="Turn 5 alt closed.")
    t6_pending = _save_turn(
        repo,
        turn_id="pe_t6_pending",
        campaign_id=campaign.id,
        parent=t5,
        actor_id=char.id,
        raw_prose="Turn 6 pending.",
        telemetry=TurnTelemetry(phase5_pending=True),
    )
    t_arr = _save_turn(
        repo,
        turn_id="pe_arr",
        campaign_id=campaign.id,
        parent=t5,
        actor_id="__arrival__",
        raw_prose="Arrived.",
    )
    _set_active_leaf(repo, campaign.id, t5.id)

    # Close chapter covering t1..t3 on active branch, AND close a chapter on t5_alt on alternate branch
    _insert_chapter(repo, chapter_id="ch_active", campaign_id=campaign.id, start_turn_id=t1.id, end_turn_id=t3.id)
    _insert_chapter(repo, chapter_id="ch_alt", campaign_id=campaign.id, start_turn_id=t5_alt.id, end_turn_id=t5_alt.id, title="Alt Chapter")

    fake_vec = np.zeros((1, 4), dtype=np.float32)

    async def _fake_embed(texts, is_query=False):
        return [fake_vec[0] for _ in texts], "fake-fp"

    with patch.object(vs_module, "_resolve_batch_embeddings", side_effect=_fake_embed):
        # Ownership 404 for foreign user
        r_forbid = client.patch(
            f"/api/campaigns/{campaign.id}/turns/{t4.id}/prose",
            headers=headers_b,
            json={"raw_prose": "Nope"},
        )
        assert r_forbid.status_code == 404

        # Root turn #0 allowed when unchaptered
        r_root = client.patch(
            f"/api/campaigns/{campaign.id}/turns/{root.id}/prose",
            headers=headers_a,
            json={"raw_prose": "Polished opening prose."},
        )
        assert r_root.status_code == 200
        assert r_root.json()["turn"]["original_raw_prose"] == root.raw_prose
        # Ensure response uses lightweight TurnProsePatchRecord shape (no unmasked state fields)
        assert set(r_root.json()["turn"].keys()) == {
            "turn_id",
            "campaign_id",
            "depth_index",
            "raw_prose",
            "original_raw_prose",
            "raw_prose_preview",
        }

        # Active chapter boundary AND interior turns blocked with 409
        for locked_id in (t1.id, t2.id, t3.id):
            r_lock = client.patch(
                f"/api/campaigns/{campaign.id}/turns/{locked_id}/prose",
                headers=headers_a,
                json={"raw_prose": "Blocked"},
            )
            assert r_lock.status_code == 409
            assert "closed chapter" in r_lock.json()["detail"].lower()

        # Other-branch closed chapter blocked with distinct curated 409 message
        r_alt_lock = client.patch(
            f"/api/campaigns/{campaign.id}/turns/{t5_alt.id}/prose",
            headers=headers_a,
            json={"raw_prose": "Blocked alt"},
        )
        assert r_alt_lock.status_code == 409
        assert "another timeline" in r_alt_lock.json()["detail"].lower()

        # Synthetic and phase5_pending turns blocked
        r_syn = client.patch(
            f"/api/campaigns/{campaign.id}/turns/{t_arr.id}/prose",
            headers=headers_a,
            json={"raw_prose": "Nope"},
        )
        assert r_syn.status_code == 400

        r_pend = client.patch(
            f"/api/campaigns/{campaign.id}/turns/{t6_pending.id}/prose",
            headers=headers_a,
            json={"raw_prose": "Nope"},
        )
        assert r_pend.status_code == 409
        assert "phase 5" in r_pend.json()["detail"].lower()

        # Empty prose rejected with 422
        r_empty = client.patch(
            f"/api/campaigns/{campaign.id}/turns/{t4.id}/prose",
            headers=headers_a,
            json={"raw_prose": "   \n  "},
        )
        assert r_empty.status_code == 422

        # First edit preserves original_raw_prose and surfaces shared-branch warning on t4
        r_edit = client.patch(
            f"/api/campaigns/{campaign.id}/turns/{t4.id}/prose",
            headers=headers_a,
            json={"raw_prose": "Turn 4 manually tweaked."},
        )
        assert r_edit.status_code == 200
        body = r_edit.json()
        assert body["turn"]["original_raw_prose"] == t4.raw_prose
        assert body["shared_branch_warning"] is not None
        assert "branches" in body["shared_branch_warning"].lower()
        assert body["verbatim_reindexed"] is True

        # Editing back to original text clears original_raw_prose to None
        r_back = client.patch(
            f"/api/campaigns/{campaign.id}/turns/{t4.id}/prose",
            headers=headers_a,
            json={"raw_prose": t4.raw_prose},
        )
        assert r_back.status_code == 200
        assert r_back.json()["turn"]["original_raw_prose"] is None

        # Edit again then test Revert endpoint
        client.patch(
            f"/api/campaigns/{campaign.id}/turns/{t4.id}/prose",
            headers=headers_a,
            json={"raw_prose": "Turn 4 second tweak."},
        )
        r_rev = client.post(
            f"/api/campaigns/{campaign.id}/turns/{t4.id}/prose/revert",
            headers=headers_a,
        )
        assert r_rev.status_code == 200
        assert r_rev.json()["turn"]["raw_prose"] == t4.raw_prose
        assert r_rev.json()["turn"]["original_raw_prose"] is None

        # Reverting unedited turn returns 400
        r_rev2 = client.post(
            f"/api/campaigns/{campaign.id}/turns/{t4.id}/prose/revert",
            headers=headers_a,
        )
        assert r_rev2.status_code == 400


def test_mass_replace_scope_concurrency_inline_override_and_lossless_undo(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    client, repo, _ = api_env
    headers_a, user_a, _ = api_user_factory("prose_replace_owner")

    _, _, char, campaign, root = _seed_campaign(repo, user_a)
    prev = root
    turns = []
    for i in range(1, 7):
        prev = _save_turn(
            repo,
            turn_id=f"mr_t{i}",
            campaign_id=campaign.id,
            parent=prev,
            actor_id=char.id,
            raw_prose=f"Turn {i} smelled of ozone.",
        )
        turns.append(prev)
    # Close chapter covering t1..t2
    _insert_chapter(repo, chapter_id="ch_mr", campaign_id=campaign.id, start_turn_id=turns[0].id, end_turn_id=turns[1].id)
    _set_active_leaf(repo, campaign.id, turns[-1].id)

    # Pre-tweak t5 manually so we can verify batch Undo preserves prior manual edit!
    fake_vec = np.zeros((1, 4), dtype=np.float32)

    async def _fake_embed(texts, is_query=False):
        return [fake_vec[0] for _ in texts], "fake-fp"

    with (
        patch.object(vs_module, "_resolve_batch_embeddings", side_effect=_fake_embed),
        patch("app.routers.campaigns.resolve_effective_models") as mock_models,
    ):
        mock_models.return_value.working_memory_turns = 2

        r_prev_wm = client.post(
            f"/api/campaigns/{campaign.id}/prose-replace/preview",
            headers=headers_a,
            json={"search_text": "ozone", "replace_text": "salt", "scope": "working_memory"},
        )
        assert r_prev_wm.status_code == 200
        wm_data = r_prev_wm.json()
        assert wm_data["working_memory_turns_limit"] == 2
        assert [m["turn_id"] for m in wm_data["matches"]] == ["mr_t5", "mr_t6"]

        # all_unchaptered skips closed chapter t1..t2 and includes t3..t6
        r_prev_all = client.post(
            f"/api/campaigns/{campaign.id}/prose-replace/preview",
            headers=headers_a,
            json={
                "search_text": "ozone",
                "replace_text": "salt",
                "scope": "all_unchaptered",
                "leaf_turn_id": turns[-1].id,
            },
        )
        assert r_prev_all.status_code == 200
        all_data = r_prev_all.json()
        assert all_data["skipped_closed_chapter_count"] == 2
        assert [m["turn_id"] for m in all_data["matches"]] == ["mr_t3", "mr_t4", "mr_t5", "mr_t6"]

        # Manual tweak on t5 before mass replace
        r_t5 = client.patch(
            f"/api/campaigns/{campaign.id}/turns/mr_t5/prose",
            headers=headers_a,
            json={"raw_prose": "Turn 5 manual ozone note."},
        )
        assert r_t5.status_code == 200

        # Stale expected_current_prose rolls back entire batch with 409
        r_stale = client.post(
            f"/api/campaigns/{campaign.id}/prose-replace/apply",
            headers=headers_a,
            json={
                "edits": [
                    {
                        "turn_id": "mr_t4",
                        "expected_current_prose": turns[3].raw_prose,
                        "new_prose": "Turn 4 changed.",
                    },
                    {
                        "turn_id": "mr_t5",
                        "expected_current_prose": turns[4].raw_prose,  # stale!
                        "new_prose": "Turn 5 overwritten.",
                    },
                ]
            },
        )
        assert r_stale.status_code == 409
        assert repo.get_turn_node("mr_t4").raw_prose == turns[3].raw_prose

        # Apply with inline override on t4 and standard replacement on t5
        r_apply = client.post(
            f"/api/campaigns/{campaign.id}/prose-replace/apply",
            headers=headers_a,
            json={
                "edits": [
                    {
                        "turn_id": "mr_t4",
                        "expected_current_prose": turns[3].raw_prose,
                        "new_prose": "Turn 4 custom cedar.",
                    },
                    {
                        "turn_id": "mr_t5",
                        "expected_current_prose": "Turn 5 manual ozone note.",
                        "new_prose": "Turn 5 manual brine note.",
                    },
                ]
            },
        )
        assert r_apply.status_code == 200
        applied = r_apply.json()
        assert applied["applied_count"] == 2
        assert repo.get_turn_node("mr_t4").raw_prose == "Turn 4 custom cedar."
        assert repo.get_turn_node("mr_t5").raw_prose == "Turn 5 manual brine note."

        # Undo restores exact pre-batch (raw_prose, original_raw_prose), preserving t5's manual edit!
        r_undo = client.post(
            f"/api/campaigns/{campaign.id}/prose-replace/undo",
            headers=headers_a,
            json={"items": applied["undo_snapshot"]},
        )
        assert r_undo.status_code == 200
        assert repo.get_turn_node("mr_t4").raw_prose == turns[3].raw_prose
        assert repo.get_turn_node("mr_t4").original_raw_prose is None
        t5_after = repo.get_turn_node("mr_t5")
        assert t5_after.raw_prose == "Turn 5 manual ozone note."
        assert t5_after.original_raw_prose == turns[4].raw_prose


def test_turn_verbatim_reindex_whisper_privacy_and_failure_resilience(tmp_path: Path) -> None:
    repo = CantinaRepository(str(tmp_path / "vec.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    _, _, char, campaign, root = _seed_campaign(repo)
    priv = _save_turn(
        repo,
        turn_id="vec_priv_1",
        campaign_id=campaign.id,
        parent=root,
        actor_id=char.id,
        user_message=f"@{char.name}: (whispered secret ozone)",
        raw_prose="She heard the secret ozone cue.",
    )

    with repo._connect() as conn:
        specs = collect_turn_verbatim_rows_for_turn_ids(conn, campaign_id=campaign.id, turn_ids=[priv.id])
    assert len(specs) == 1
    assert specs[0][2].character_id == char.id
    assert specs[0][2].entry_id.startswith("turn_priv_")

    # First index succeeds
    async def _ok_embed(texts, is_query=False):
        return [np.array([1.0, 2.0, 3.0], dtype=np.float32) for _ in texts], "fp-1"

    ok = asyncio.run(
        reindex_turn_verbatim_entries(
            repo._connect, _ok_embed, campaign_id=campaign.id, turn_ids=[priv.id]
        )
    )
    assert ok is True

    # Edit prose, then simulate embedding failure -> returns False and leaves old vector intact
    repo.update_turn_prose(campaign.id, priv.id, new_prose="She heard the salt cue.")

    async def _fail_embed(texts, is_query=False):
        raise RuntimeError("offline embedder")

    failed = asyncio.run(
        reindex_turn_verbatim_entries(
            repo._connect, _fail_embed, campaign_id=campaign.id, turn_ids=[priv.id]
        )
    )
    assert failed is False
    with repo._connect() as conn:
        old_content = conn.execute(
            "SELECT content FROM vector_entries WHERE anchor_turn_id = ? AND source_type = 'turn_verbatim'",
            (priv.id,),
        ).fetchone()[0]
    assert "ozone" in old_content

    # Retry succeeds and replaces old phrase with new phrase while keeping private scope
    ok2 = asyncio.run(
        reindex_turn_verbatim_entries(
            repo._connect, _ok_embed, campaign_id=campaign.id, turn_ids=[priv.id]
        )
    )
    assert ok2 is True
    with repo._connect() as conn:
        row = conn.execute(
            "SELECT character_id, content FROM vector_entries WHERE anchor_turn_id = ? AND source_type = 'turn_verbatim'",
            (priv.id,),
        ).fetchone()
    assert row["character_id"] == char.id
    prose_part = row["content"].split(" | ", 1)[1]
    assert "salt" in prose_part
    assert "ozone" not in prose_part


def test_zcc_export_import_round_trip_original_raw_prose(tmp_path: Path) -> None:
    repo = CantinaRepository(str(tmp_path / "zcc.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo, username="zcc_owner")
    world, persona, char, campaign, root = _seed_campaign(repo, user.id)
    t1 = _save_turn(repo, turn_id="zcc_t1", campaign_id=campaign.id, parent=root, actor_id=char.id, raw_prose="Original text.")
    repo.update_turn_prose(campaign.id, t1.id, new_prose="Edited text.")

    with repo._connect() as conn:
        exported, _ = _extract_turns(conn, campaign.id, t1.id, "full", False)
    t1_exp = next(t for t in exported if t["id"] == t1.id)
    assert t1_exp["original_raw_prose"] == "Original text."

    # Import into a fresh campaign ID, including a legacy turn dict omitting original_raw_prose
    legacy_turn = dict(exported[0])
    legacy_turn.pop("original_raw_prose", None)
    id_remap = {
        exported[0]["id"]: "new_root",
        t1.id: "new_t1",
        char.id: char.id,
        world.id: world.id,
    }
    with repo._connect() as conn:
        conn.execute(
            "INSERT INTO campaigns (id, owner_id, name, world_id, character_id, persona_id, active_leaf_turn_id, created_at) "
            "VALUES ('camp_imp', ?, 'Imported', ?, ?, ?, 'new_t1', '2026-01-01T00:00:00Z')",
            (user.id, world.id, char.id, persona.id),
        )
        _insert_turn_nodes(
            conn,
            [legacy_turn, t1_exp],
            "camp_imp",
            char.id,
            id_remap,
            "2026-01-01T00:00:00Z",
            None,
        )
        conn.commit()
        r_root = conn.execute("SELECT original_raw_prose FROM turn_nodes WHERE id = 'new_root'").fetchone()
        r_t1 = conn.execute("SELECT raw_prose, original_raw_prose FROM turn_nodes WHERE id = 'new_t1'").fetchone()
    assert r_root["original_raw_prose"] is None
    assert r_t1["raw_prose"] == "Edited text."
    assert r_t1["original_raw_prose"] == "Original text."


def test_prose_edit_invalid_json_telemetry_does_not_block(tmp_path: Path) -> None:
    repo = CantinaRepository(str(tmp_path / "tel.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo, username="tel_owner")
    _, _, char, campaign, root = _seed_campaign(repo, user.id)
    t1 = _save_turn(repo, turn_id="tel_t1", campaign_id=campaign.id, parent=root, actor_id=char.id, raw_prose="Before.")
    with repo._connect() as conn:
        conn.execute("UPDATE turn_nodes SET telemetry_json = '{bad json' WHERE id = ?", (t1.id,))
        conn.commit()
    patch_rec, _ = repo.update_turn_prose(campaign.id, t1.id, new_prose="After.", owner_id=user.id)
    assert patch_rec.raw_prose == "After."
    assert json.dumps(patch_rec.model_dump())


def test_negative_cases_undo_apply_preview_revert_and_state_immutability(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    client, repo, _ = api_env
    headers_a, user_a, _ = api_user_factory("prose_neg_owner")
    headers_b, _, _ = api_user_factory("prose_neg_other")

    _, _, char, campaign, root = _seed_campaign(repo, user_a)
    t1 = _save_turn(repo, turn_id="neg_t1", campaign_id=campaign.id, parent=root, actor_id=char.id, raw_prose="Closed ozone.")
    t2 = _save_turn(repo, turn_id="neg_t2", campaign_id=campaign.id, parent=t1, actor_id=char.id, raw_prose="Open ozone one.")
    t3 = _save_turn(repo, turn_id="neg_t3", campaign_id=campaign.id, parent=t2, actor_id=char.id, raw_prose="Open ozone two.")
    t_syn = _save_turn(repo, turn_id="neg_syn", campaign_id=campaign.id, parent=t3, actor_id="__arrival__", raw_prose="Arrived ozone.")
    t_pend = _save_turn(
        repo,
        turn_id="neg_pend",
        campaign_id=campaign.id,
        parent=t_syn,
        actor_id=char.id,
        raw_prose="Pending ozone.",
        telemetry=TurnTelemetry(phase5_pending=True),
    )
    _insert_chapter(repo, chapter_id="ch_neg", campaign_id=campaign.id, start_turn_id=t1.id, end_turn_id=t1.id)
    _set_active_leaf(repo, campaign.id, t_pend.id)

    # Snapshot simulation state before edits to verify strict prose-only immutability
    with repo._connect() as conn:
        cs_before = conn.execute(
            "SELECT * FROM character_states WHERE turn_id IN (?, ?) ORDER BY turn_id, character_id",
            (t2.id, t3.id),
        ).fetchall()
        ws_before = conn.execute(
            "SELECT * FROM world_state_snapshots WHERE turn_id IN (?, ?) ORDER BY turn_id",
            (t2.id, t3.id),
        ).fetchall()

    # 1. Preview negative & skip-count cases
    r_ws = client.post(
        f"/api/campaigns/{campaign.id}/prose-replace/preview",
        headers=headers_a,
        json={"search_text": "   ", "replace_text": "salt"},
    )
    assert r_ws.status_code == 422

    r_bad_leaf = client.post(
        f"/api/campaigns/{campaign.id}/prose-replace/preview",
        headers=headers_a,
        json={"search_text": "ozone", "leaf_turn_id": "nonexistent_turn"},
    )
    assert r_bad_leaf.status_code == 404

    r_prev_forbid = client.post(
        f"/api/campaigns/{campaign.id}/prose-replace/preview",
        headers=headers_b,
        json={"search_text": "ozone"},
    )
    assert r_prev_forbid.status_code == 404

    r_skips = client.post(
        f"/api/campaigns/{campaign.id}/prose-replace/preview",
        headers=headers_a,
        json={"search_text": "ozone", "scope": "all_unchaptered"},
    )
    assert r_skips.status_code == 200
    skips = r_skips.json()
    assert skips["skipped_closed_chapter_count"] == 1
    assert skips["skipped_synthetic_count"] == 1
    assert skips["skipped_pending_count"] == 1

    # 2. Revert negative cases (closed chapter + phase5_pending)
    assert client.post(f"/api/campaigns/{campaign.id}/turns/{t1.id}/prose/revert", headers=headers_a).status_code == 409
    assert client.post(f"/api/campaigns/{campaign.id}/turns/{t_pend.id}/prose/revert", headers=headers_a).status_code == 409

    # 3. Apply negative cases (duplicate, empty, closed chapter mid-batch rolls back atomically)
    r_dup_apply = client.post(
        f"/api/campaigns/{campaign.id}/prose-replace/apply",
        headers=headers_a,
        json={
            "edits": [
                {"turn_id": t2.id, "expected_current_prose": t2.raw_prose, "new_prose": "Dup 1."},
                {"turn_id": t2.id, "expected_current_prose": t2.raw_prose, "new_prose": "Dup 2."},
            ]
        },
    )
    assert r_dup_apply.status_code == 400

    r_empty_apply = client.post(
        f"/api/campaigns/{campaign.id}/prose-replace/apply",
        headers=headers_a,
        json={"edits": [{"turn_id": t2.id, "expected_current_prose": t2.raw_prose, "new_prose": "  \x00  "}]},
    )
    assert r_empty_apply.status_code == 422

    r_closed_batch = client.post(
        f"/api/campaigns/{campaign.id}/prose-replace/apply",
        headers=headers_a,
        json={
            "edits": [
                {"turn_id": t2.id, "expected_current_prose": t2.raw_prose, "new_prose": "Should rollback."},
                {"turn_id": t1.id, "expected_current_prose": t1.raw_prose, "new_prose": "Locked turn."},
            ]
        },
    )
    assert r_closed_batch.status_code == 409
    assert repo.get_turn_node(t2.id).raw_prose == t2.raw_prose

    # 4. API route embedding-failure resilience (200 with verbatim_reindexed=False, no leaked exception text)
    async def _boom_embed(texts, is_query=False):
        raise RuntimeError("SECRET_EMBEDDER_STACK_TRACE")

    with patch.object(vs_module, "_resolve_batch_embeddings", side_effect=_boom_embed):
        r_resilient = client.patch(
            f"/api/campaigns/{campaign.id}/turns/{t2.id}/prose",
            headers=headers_a,
            json={"raw_prose": "Open brine one."},
        )
    assert r_resilient.status_code == 200
    assert r_resilient.json()["verbatim_reindexed"] is False
    assert "SECRET_EMBEDDER_STACK_TRACE" not in r_resilient.text
    assert repo.get_turn_node(t2.id).raw_prose == "Open brine one."

    # 5. Undo negative cases & normalization (closed 409, dup 400, empty 422, foreign 404, orig==raw -> None)
    assert (
        client.post(
            f"/api/campaigns/{campaign.id}/prose-replace/undo",
            headers=headers_b,
            json={"items": [{"turn_id": t2.id, "previous_raw_prose": "Restore."}]},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/campaigns/{campaign.id}/prose-replace/undo",
            headers=headers_a,
            json={"items": [{"turn_id": t1.id, "previous_raw_prose": "Locked restore."}]},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/campaigns/{campaign.id}/prose-replace/undo",
            headers=headers_a,
            json={
                "items": [
                    {"turn_id": t2.id, "previous_raw_prose": "A."},
                    {"turn_id": t2.id, "previous_raw_prose": "B."},
                ]
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/campaigns/{campaign.id}/prose-replace/undo",
            headers=headers_a,
            json={"items": [{"turn_id": t2.id, "previous_raw_prose": "  \x07\r\n  "}]},
        ).status_code
        == 422
    )
    with patch.object(vs_module, "_resolve_batch_embeddings", side_effect=_boom_embed):
        r_undo_norm = client.post(
            f"/api/campaigns/{campaign.id}/prose-replace/undo",
            headers=headers_a,
            json={
                "items": [
                    {
                        "turn_id": t2.id,
                        "previous_raw_prose": "  Open ozone one.\r\n",
                        "previous_original_raw_prose": "Open ozone one.",
                    }
                ]
            },
        )
    assert r_undo_norm.status_code == 200
    assert r_undo_norm.json()["updated_turns"][0]["raw_prose"] == "Open ozone one."
    assert r_undo_norm.json()["updated_turns"][0]["original_raw_prose"] is None

    # 6. Verify character_states and world_state_snapshots stayed byte-identical
    with repo._connect() as conn:
        cs_after = conn.execute(
            "SELECT * FROM character_states WHERE turn_id IN (?, ?) ORDER BY turn_id, character_id",
            (t2.id, t3.id),
        ).fetchall()
        ws_after = conn.execute(
            "SELECT * FROM world_state_snapshots WHERE turn_id IN (?, ?) ORDER BY turn_id",
            (t2.id, t3.id),
        ).fetchall()
    assert [tuple(r) for r in cs_before] == [tuple(r) for r in cs_after]
    assert [tuple(r) for r in ws_before] == [tuple(r) for r in ws_after]

