"""Tests for Branch Graph subtree preview, atomic deletion, chapter blocks, and chunked cleanup."""

from __future__ import annotations

import json
import numpy as np
import pytest

from app.db.repos.chapters import ChapterBoundaryConflictError
from app.db.repository import CantinaRepository
from app.schemas.character import CognitionBlock, MemoryShard
from app.schemas.turn import MajorEventRecord, PostTurnStateDelta, PreTurnAnalysis
from tests.factories import seed_campaign, seed_character, seed_world


def _add_turn(
    repo: CantinaRepository,
    *,
    turn_id: str,
    campaign_id: str,
    parent_turn_id: str,
    depth_index: int,
    user_message: str,
    actor_id: str,
    root_turn,
    raw_prose: str = "Scene continues.",
    post_turn: PostTurnStateDelta | None = None,
):
    return repo.save_turn_node(
        turn_id=turn_id,
        campaign_id=campaign_id,
        parent_turn_id=parent_turn_id,
        depth_index=depth_index,
        user_message=user_message,
        actor_id=actor_id,
        raw_prose=raw_prose,
        cognition=CognitionBlock(
            recall="",
            feeling="Calm",
            valence=0.0,
            arousal=0.3,
            want="Observe",
            plan="Respond",
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="neutral",
            subtext_interpretation="Standard action",
            mentioned_entities=[],
            memory_search_queries=[],
            spatial_intent="stay",
        ),
        world_snapshot=root_turn.world_snapshot.model_copy(update={"turn_id": turn_id}),
        character_state=root_turn.character_state.model_copy(update={"turn_id": turn_id}),
        recalled_items=[],
        post_turn=post_turn,
    )


def _seed_branched_campaign(repo: CantinaRepository, owner_id: str):
    world = seed_world(repo, owner_id=owner_id)
    char = seed_character(repo, owner_id=owner_id, world_id=world.id)
    camp = seed_campaign(repo, owner_id=owner_id, world_id=world.id, character_id=char.id)
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=owner_id)
    t0 = bundle.active_branch_turns[0]
    t1 = _add_turn(
        repo,
        turn_id="t1",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Enter cantina",
        actor_id=char.id,
        root_turn=t0,
    )
    t2 = _add_turn(
        repo,
        turn_id="t2",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Talk to barkeep",
        actor_id=char.id,
        root_turn=t0,
    )
    t3 = _add_turn(
        repo,
        turn_id="t3",
        campaign_id=camp.id,
        parent_turn_id=t2.id,
        depth_index=3,
        user_message="Order synth-ale",
        actor_id=char.id,
        root_turn=t0,
    )
    # Alternate branch forked at t1: a2 -> a3 -> a4 (and a fork at a3 -> a4b)
    a2 = _add_turn(
        repo,
        turn_id="a2",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Slip into alley",
        actor_id=char.id,
        root_turn=t0,
    )
    a3 = _add_turn(
        repo,
        turn_id="a3",
        campaign_id=camp.id,
        parent_turn_id=a2.id,
        depth_index=3,
        user_message="Inspect crate",
        actor_id=char.id,
        root_turn=t0,
    )
    a4 = _add_turn(
        repo,
        turn_id="a4",
        campaign_id=camp.id,
        parent_turn_id=a3.id,
        depth_index=4,
        user_message="Open crate",
        actor_id=char.id,
        root_turn=t0,
    )
    repo.checkout_turn_branch(camp.id, t3.id, owner_id=owner_id)
    return world, char, camp, t0, t1, t2, t3, a2, a3, a4


def test_preview_and_delete_alternate_subtree_and_prune_to_fork(api_env, api_user_factory) -> None:
    client, repo, _ = api_env
    headers, owner_id, _ = api_user_factory("branch_user")
    _w, _c, camp, t0, t1, _t2, _t3, a2, a3, a4 = _seed_branched_campaign(repo, owner_id)

    # Preview on Turn #0 fails with 400; unknown turn fails with 404
    assert client.get(f"/api/campaigns/{camp.id}/turns/{t0.id}/delete-preview", headers=headers).status_code == 400
    assert client.get(f"/api/campaigns/{camp.id}/turns/missing_turn/delete-preview", headers=headers).status_code == 404

    # Preview on a3 (interior of alternate branch a2 -> a3 -> a4): can prune back to a2
    res = client.get(
        f"/api/campaigns/{camp.id}/turns/{a3.id}/delete-preview",
        params={"scope": "subtree"},
        headers=headers,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["effective_root_turn_id"] == a3.id
    assert body["surviving_parent_turn_id"] == a2.id
    assert body["surviving_parent_depth"] == 2
    assert body["can_prune_whole_branch"] is True
    assert body["prune_branch_root_turn_id"] == a2.id
    assert body["prune_branch_root_depth"] == 2
    assert body["total_turn_count"] == 2
    assert body["affects_active_timeline"] is False
    assert set(body["deleted_turn_ids"]) == {a3.id, a4.id}

    # Scope="branch" walks back to a2 (entire alternate branch below t1)
    branch_res = client.get(
        f"/api/campaigns/{camp.id}/turns/{a3.id}/delete-preview",
        params={"scope": "branch"},
        headers=headers,
    )
    assert branch_res.status_code == 200
    b_body = branch_res.json()
    assert b_body["scope"] == "branch"
    assert b_body["effective_root_turn_id"] == a2.id
    assert b_body["surviving_parent_turn_id"] == t1.id
    assert b_body["total_turn_count"] == 3
    assert set(b_body["deleted_turn_ids"]) == {a2.id, a3.id, a4.id}

    # Execute branch prune via POST
    del_res = client.post(
        f"/api/campaigns/{camp.id}/turns/{a3.id}/delete-subtree",
        json={"scope": "branch", "include_anchored_swipes": True},
        headers=headers,
    )
    assert del_res.status_code == 200
    updated = del_res.json()
    remaining_ids = {t["id"] for t in updated["all_turn_nodes"]}
    assert remaining_ids == {t0.id, t1.id, "t2", "t3"}
    assert updated["campaign"]["active_leaf_turn_id"] == "t3"


def test_active_timeline_delete_rolls_back_and_scope_branch_falls_back(api_env, api_user_factory) -> None:
    client, repo, _ = api_env
    headers, owner_id, _ = api_user_factory("active_user")
    _w, char, camp, t0, t1, t2, t3, a2, _a3, _a4 = _seed_branched_campaign(repo, owner_id)

    # Create an expanded unfollowed swipe on t2, keeping active tip on t3
    sw1 = _add_turn(
        repo,
        turn_id="t2_swipe",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message=t2.user_message,
        actor_id=char.id,
        root_turn=t0,
        raw_prose="Swipe alt",
    )
    repo.checkout_turn_branch(camp.id, t3.id, owner_id=owner_id)

    # Requesting scope="branch" on an active-timeline node falls back to "subtree"
    active_prev = client.get(
        f"/api/campaigns/{camp.id}/turns/{t2.id}/delete-preview",
        params={"scope": "branch"},
        headers=headers,
    ).json()
    assert active_prev["scope"] == "subtree"
    assert active_prev["can_prune_whole_branch"] is False
    assert active_prev["effective_root_turn_id"] == t2.id
    assert active_prev["affects_active_timeline"] is True
    assert active_prev["rollback_target_turn_id"] == t1.id
    assert active_prev["rollback_target_depth"] == 1
    assert active_prev["surviving_parent_turn_id"] == t1.id
    assert set(active_prev["deleted_turn_ids"]) == {t2.id, t3.id, sw1.id}

    # Requesting scope="branch" on an expanded swipe also falls back to "subtree" & deletes only swipe
    sw_prev = client.get(
        f"/api/campaigns/{camp.id}/turns/{sw1.id}/delete-preview",
        params={"scope": "branch", "include_anchored_swipes": False},
        headers=headers,
    ).json()
    assert sw_prev["scope"] == "subtree"
    assert sw_prev["can_prune_whole_branch"] is False
    assert sw_prev["deleted_turn_ids"] == [sw1.id]

    # Deleting t2 rolls active_leaf_turn_id back to t1 while preserving alternate branch a2..a4
    del_res = client.post(
        f"/api/campaigns/{camp.id}/turns/{t2.id}/delete-subtree",
        json={"scope": "branch", "include_anchored_swipes": True},
        headers=headers,
    )
    assert del_res.status_code == 200
    bundle = del_res.json()
    assert bundle["campaign"]["active_leaf_turn_id"] == t1.id
    remaining = {t["id"] for t in bundle["all_turn_nodes"]}
    assert t1.id in remaining
    assert a2.id in remaining
    assert t2.id not in remaining
    assert sw1.id not in remaining


def test_swipe_sweep_preserves_siblings_when_surviving_primary_exists(api_env, api_user_factory) -> None:
    _client, repo, _ = api_env
    _, owner_id, _ = api_user_factory("swipe_user")
    _w, char, camp, t0, t1, _t2, _t3, _a2, _a3, _a4 = _seed_branched_campaign(repo, owner_id)

    # Two sibling turns under t1 with identical prompt: one active/branched primary, one alt primary, one childless swipe
    p_surv = _add_turn(
        repo,
        turn_id="p_surv",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Shared prompt",
        actor_id=char.id,
        root_turn=t0,
    )
    _p_surv_child = _add_turn(
        repo,
        turn_id="p_surv_child",
        campaign_id=camp.id,
        parent_turn_id=p_surv.id,
        depth_index=3,
        user_message="Next",
        actor_id=char.id,
        root_turn=t0,
    )
    p_del = _add_turn(
        repo,
        turn_id="p_del",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Shared prompt",
        actor_id=char.id,
        root_turn=t0,
    )
    _p_del_child = _add_turn(
        repo,
        turn_id="p_del_child",
        campaign_id=camp.id,
        parent_turn_id=p_del.id,
        depth_index=3,
        user_message="Branch",
        actor_id=char.id,
        root_turn=t0,
    )
    sw_shared = _add_turn(
        repo,
        turn_id="sw_shared",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Shared prompt",
        actor_id=char.id,
        root_turn=t0,
    )

    prev = repo.preview_turn_subtree_delete(camp.id, p_del.id, owner_id=owner_id)
    # sw_shared must NOT be swept because p_surv survives with the same prompt
    assert set(prev.deleted_turn_ids) == {p_del.id, "p_del_child"}
    assert sw_shared.id not in prev.deleted_turn_ids


def test_hidden_alternate_chapter_blocks_subtree_delete_with_409(api_env, api_user_factory) -> None:
    client, repo, _ = api_env
    headers, owner_id, _ = api_user_factory("chapter_user")
    _w, _c, camp, _t0, _t1, _t2, _t3, a2, a3, a4 = _seed_branched_campaign(repo, owner_id)

    # Checkout alternate tip a4, create a closed chapter covering t0..a4, then checkout active tip t3
    repo.checkout_turn_branch(camp.id, a4.id, owner_id=owner_id)
    repo.create_campaign_chapter(
        camp.id,
        end_turn_id=a4.id,
        title="Secret Alley Arc",
        novel_prose="Alley prose.",
        generate=False,
        owner_id=owner_id,
    )
    repo.checkout_turn_branch(camp.id, "t3", owner_id=owner_id)

    prev_res = client.get(
        f"/api/campaigns/{camp.id}/turns/{a2.id}/delete-preview",
        headers=headers,
    )
    assert prev_res.status_code == 200
    prev = prev_res.json()
    assert prev["can_delete"] is False
    assert len(prev["blocking_chapters"]) == 1
    blk = prev["blocking_chapters"][0]
    assert blk["title"] == "Secret Alley Arc"
    assert blk["end_turn_id"] == a4.id
    assert blk["is_on_active_timeline"] is False

    del_res = client.post(
        f"/api/campaigns/{camp.id}/turns/{a2.id}/delete-subtree",
        json={"scope": "subtree", "include_anchored_swipes": True},
        headers=headers,
    )
    assert del_res.status_code == 409
    with pytest.raises(ChapterBoundaryConflictError):
        repo.delete_turn_subtree(camp.id, a2.id, owner_id=owner_id)


def test_bookmark_warnings_major_event_dedup_and_full_cleanup_with_chunking(
    api_env, api_user_factory
) -> None:
    _client, repo, _ = api_env
    _, owner_id, _ = api_user_factory("cleanup_user")
    world, char, camp, t0, t1, _t2, _t3, a2, a3, a4 = _seed_branched_campaign(repo, owner_id)
    extra_char = seed_character(repo, owner_id=owner_id, world_id=world.id, name="Orphan Guest")

    # Bookmark a3 with a user note; mark deleted vs live Major Events
    repo.update_turn_bookmark(camp.id, a3.id, is_bookmarked=True, user_note="Crucial clue", owner_id=owner_id)
    conn = repo._connect()
    try:
        # Live major event on a2 + soft-deleted major event on a3
        pt_live = PostTurnStateDelta(
            major_event=MajorEventRecord(
                id="me_live",
                turn_id=a2.id,
                scope="world",
                title="Alley Collapse",
                summary="Wall fell.",
                lore_node_id="lore_me_live",
                deleted=False,
            )
        )
        pt_deleted = PostTurnStateDelta(
            major_event=MajorEventRecord(
                id="me_del",
                turn_id=a3.id,
                scope="world",
                title="Erased Event",
                summary="Was removed.",
                deleted=True,
            )
        )
        conn.execute(
            "UPDATE turn_nodes SET post_turn_json = ? WHERE id = ?",
            (pt_live.model_dump_json(), a2.id),
        )
        conn.execute(
            "UPDATE turn_nodes SET post_turn_json = ? WHERE id = ?",
            (pt_deleted.model_dump_json(), a3.id),
        )
        # Matching lore node for me_live + standalone GM major event lore on a4 + tombstones
        conn.execute(
            """
            INSERT INTO lore_nodes (
                id, world_id, campaign_id, created_at_turn_id, is_major_event,
                title, category, content, entity_tags_json
            ) VALUES (?, ?, ?, ?, 1, 'Alley Collapse', 'history', 'Wall fell.', '["alley"]')
            """,
            ("lore_me_live", world.id, camp.id, a2.id),
        )
        conn.execute(
            """
            INSERT INTO lore_nodes (
                id, world_id, campaign_id, created_at_turn_id, is_major_event,
                title, category, content, entity_tags_json
            ) VALUES (?, ?, ?, ?, 1, 'Crate Mystery', 'history', 'Crate opened.', '["crate"]')
            """,
            ("lore_me_gm", world.id, camp.id, a4.id),
        )
        conn.execute(
            "INSERT INTO campaign_lore_tombstones (campaign_id, turn_id, lore_id) VALUES (?, ?, ?)",
            (camp.id, a2.id, "old_lore"),
        )
        # Improvised spatial rows + spatial vectors + anchor vector + supersession
        conn.execute(
            "INSERT INTO location_containers (id, world_id, created_at_turn_id, depth, name, created_at) VALUES (?, ?, ?, 1, 'Alley Wing', '2026-01-01T00:00:00Z')",
            ("cont_imp", world.id, a2.id),
        )
        conn.execute(
            "INSERT INTO location_nodes (id, world_id, created_at_turn_id, container_id, name, summary, description) VALUES (?, ?, ?, ?, 'Hidden Vault', 'Vault', 'Dark vault')",
            ("loc_imp", world.id, a2.id, "cont_imp"),
        )
        conn.execute(
            "INSERT INTO location_edges (id, world_id, from_location_id, to_location_id, direction_label, created_at_turn_id) VALUES (?, ?, ?, ?, 'Into vault', ?)",
            ("edge_imp", world.id, world.locations[0].id, "loc_imp", a2.id),
        )
        # Character memory shards (one anchored to a3, one surviving with superseded_at_turn_ids containing a3)
        shards = [
            MemoryShard(id="m_del", title="Dead", content="Dead memory", emotional_weight=0.7, anchor_turn_id=a3.id).model_dump(),
            MemoryShard(
                id="m_keep",
                title="Keep",
                content="Keep memory",
                emotional_weight=0.7,
                anchor_turn_id=t1.id,
                superseded_at_turn_id=a3.id,
                superseded_at_turn_ids=[a3.id, "t2"],
            ).model_dump(),
        ]
        conn.execute(
            "INSERT OR REPLACE INTO campaign_character_memories (campaign_id, character_id, memory_shards_json, updated_at) VALUES (?, ?, ?, '2026-01-01T00:00:00Z')",
            (camp.id, char.id, json.dumps(shards)),
        )
        # Surviving cast with joined_at_turn_id pointing to deleted a2 + orphan guest only on a4
        conn.execute(
            "UPDATE campaign_characters SET joined_at_turn_id = ? WHERE campaign_id = ? AND character_id = ?",
            (a2.id, camp.id, char.id),
        )
        conn.execute(
            "INSERT INTO campaign_characters (campaign_id, character_id, joined_at_turn_id, created_at) VALUES (?, ?, ?, '2026-01-01T00:00:00Z')",
            (camp.id, extra_char.id, a4.id),
        )
        conn.execute(
            "INSERT INTO gm_chat_messages (id, campaign_id, anchor_turn_id, role, content, created_at) VALUES (?, ?, ?, 'user', 'Note', '2026-01-01T00:00:00Z')",
            ("gm_1", camp.id, a3.id),
        )
        conn.commit()
    finally:
        conn.close()

    # Vectors: anchor on a3, location_id on loc_imp, container_id on cont_imp, surviving vector superseded at a3
    emb = np.ones(4, dtype=np.float32)
    repo.vector_store.upsert_entry(
        entry_id="vec_turn",
        source_type="turn_verbatim",
        world_id=world.id,
        campaign_id=camp.id,
        anchor_turn_id=a3.id,
        title="Turn vec",
        content="Alley",
        embedding=emb,
    )
    repo.vector_store.upsert_entry(
        entry_id="vec_loc",
        source_type="location_lore",
        world_id=world.id,
        location_id="loc_imp",
        title="Vault lore",
        content="Hidden vault lore",
        embedding=emb,
    )
    repo.vector_store.upsert_entry(
        entry_id="vec_cont",
        source_type="container_lore",
        world_id=world.id,
        container_id="cont_imp",
        title="Wing lore",
        content="Alley wing lore",
        embedding=emb,
    )
    repo.vector_store.upsert_entry(
        entry_id="vec_keep",
        source_type="character_shard",
        world_id=world.id,
        campaign_id=camp.id,
        anchor_turn_id=t1.id,
        superseded_at_turn_id=a3.id,
        superseded_at_turn_ids=[a3.id, "t2"],
        title="Surviving",
        content="Keep",
        embedding=emb,
    )
    repo.save_episodic_chunk(
        campaign_id=camp.id,
        world_id=world.id,
        start_turn_depth=2,
        end_turn_depth=4,
        leaf_turn_id=a4.id,
        summary_text="Alley episode",
        embedding=emb,
    )

    prev = repo.preview_turn_subtree_delete(camp.id, a2.id, owner_id=owner_id)
    assert len(prev.bookmarked_turns) == 1
    assert prev.bookmarked_turns[0].depth_index == 3
    assert prev.bookmarked_turns[0].user_note == "Crucial clue"
    # Deduplicated: lore_me_live (shared by a2 post_turn + lore_node) + lore_me_gm = 2 (pt_deleted ignored)
    assert prev.major_event_count == 2
    assert prev.improvised_location_count == 1
    assert prev.improvised_lore_count == 2
    assert prev.gm_message_count == 1
    assert prev.episodic_chunk_count == 1

    repo.delete_turn_subtree(camp.id, a2.id, owner_id=owner_id)

    conn = repo._connect()
    try:
        assert conn.execute("SELECT id FROM vector_entries WHERE id IN ('vec_turn', 'vec_loc', 'vec_cont')").fetchall() == []
        kept_vec = conn.execute("SELECT superseded_at_turn_id, superseded_at_turn_ids_json FROM vector_entries WHERE id = 'vec_keep'").fetchone()
        assert kept_vec["superseded_at_turn_id"] is None
        assert json.loads(kept_vec["superseded_at_turn_ids_json"]) == ["t2"]
        assert conn.execute("SELECT 1 FROM location_nodes WHERE id = 'loc_imp'").fetchone() is None
        assert conn.execute("SELECT 1 FROM location_containers WHERE id = 'cont_imp'").fetchone() is None
        assert conn.execute("SELECT 1 FROM location_edges WHERE id = 'edge_imp'").fetchone() is None
        assert conn.execute("SELECT 1 FROM lore_nodes WHERE campaign_id = ?", (camp.id,)).fetchall() == []
        assert conn.execute("SELECT 1 FROM campaign_lore_tombstones WHERE campaign_id = ?", (camp.id,)).fetchall() == []
        assert conn.execute("SELECT 1 FROM gm_chat_messages WHERE campaign_id = ?", (camp.id,)).fetchall() == []
        assert conn.execute("SELECT 1 FROM episodic_chunks WHERE campaign_id = ?", (camp.id,)).fetchall() == []

        mem_json = conn.execute(
            "SELECT memory_shards_json FROM campaign_character_memories WHERE campaign_id = ? AND character_id = ?",
            (camp.id, char.id),
        ).fetchone()["memory_shards_json"]
        parsed_shards = json.loads(mem_json)
        assert [s["id"] for s in parsed_shards] == ["m_keep"]
        assert parsed_shards[0]["superseded_at_turn_id"] is None
        assert parsed_shards[0]["superseded_at_turn_ids"] == ["t2"]

        surv_cast = conn.execute(
            "SELECT joined_at_turn_id FROM campaign_characters WHERE campaign_id = ? AND character_id = ?",
            (camp.id, char.id),
        ).fetchone()
        assert surv_cast["joined_at_turn_id"] is None
        orphan_cast = conn.execute(
            "SELECT 1 FROM campaign_characters WHERE campaign_id = ? AND character_id = ?",
            (camp.id, extra_char.id),
        ).fetchone()
        assert orphan_cast is None
    finally:
        conn.close()


def test_chunked_large_subtree_delete_handles_over_600_turns(api_env, api_user_factory) -> None:
    _client, repo, _ = api_env
    _, owner_id, _ = api_user_factory("chunk_user")
    _w, char, camp, t0, t1, _t2, _t3, _a2, _a3, _a4 = _seed_branched_campaign(repo, owner_id)

    conn = repo._connect()
    try:
        parent_id = t1.id
        first_bulk_id = "bulk_0"
        snap_row = conn.execute("SELECT * FROM world_state_snapshots WHERE turn_id = ?", (t1.id,)).fetchone()
        cs_row = conn.execute("SELECT * FROM character_states WHERE turn_id = ?", (t1.id,)).fetchone()
        for idx in range(620):
            tid = f"bulk_{idx}"
            conn.execute(
                """
                INSERT INTO turn_nodes (
                    id, campaign_id, parent_turn_id, depth_index, user_message, actor_id,
                    raw_prose, cognition_json, pre_turn_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'Prose', '{}', '{}', '2026-01-01T00:00:00Z')
                """,
                (tid, camp.id, parent_id, idx + 2, f"Msg {idx}", char.id),
            )
            conn.execute(
                "INSERT INTO world_state_snapshots (turn_id, world_timestamp, active_location_id) VALUES (?, ?, ?)",
                (tid, snap_row["world_timestamp"], snap_row["active_location_id"]),
            )
            conn.execute(
                """
                INSERT INTO character_states (
                    turn_id, character_id, current_location_id, mood_label, active_want, active_plan
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (tid, cs_row["character_id"], cs_row["current_location_id"], "Calm", "Wait", "Wait"),
            )
            parent_id = tid
        conn.commit()
    finally:
        conn.close()

    prev = repo.preview_turn_subtree_delete(camp.id, first_bulk_id, owner_id=owner_id)
    assert prev.total_turn_count == 620
    bundle = repo.delete_turn_subtree(camp.id, first_bulk_id, owner_id=owner_id)
    assert all(not t.id.startswith("bulk_") for t in bundle.all_turn_nodes)


def test_cross_user_tenancy_active_chapter_block_and_hidden_swipe_direct_api(
    api_env, api_user_factory
) -> None:
    client, repo, _ = api_env
    headers_a, owner_a, _ = api_user_factory("owner_a")
    headers_b, _owner_b, _ = api_user_factory("owner_b")
    _w, char, camp, t0, t1, t2, t3, _a2, _a3, _a4 = _seed_branched_campaign(repo, owner_a)

    # User B cannot preview or delete User A's campaign turns (404, static error message)
    b_prev = client.get(
        f"/api/campaigns/{camp.id}/turns/{t2.id}/delete-preview", headers=headers_b
    )
    assert b_prev.status_code == 404
    b_del = client.post(
        f"/api/campaigns/{camp.id}/turns/{t2.id}/delete-subtree",
        json={"scope": "subtree"},
        headers=headers_b,
    )
    assert b_del.status_code == 404

    # POST delete-subtree on Turn #0 returns 400 and unknown turn returns 404
    assert (
        client.post(
            f"/api/campaigns/{camp.id}/turns/{t0.id}/delete-subtree",
            json={"scope": "subtree"},
            headers=headers_a,
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/campaigns/{camp.id}/turns/missing_turn/delete-subtree",
            json={"scope": "subtree"},
            headers=headers_a,
        ).status_code
        == 404
    )

    # Older hidden swipe s1 (sibling of childless inactive anchor s2) deletes ONLY s1 even with default include_anchored_swipes=True
    s1 = _add_turn(
        repo,
        turn_id="hid_s1",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Swipe only prompt",
        actor_id=char.id,
        root_turn=t0,
        raw_prose="Older swipe",
    )
    s2 = _add_turn(
        repo,
        turn_id="hid_s2",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Swipe only prompt",
        actor_id=char.id,
        root_turn=t0,
        raw_prose="Newer anchor swipe",
    )
    repo.checkout_turn_branch(camp.id, t3.id, owner_id=owner_a)

    s1_prev = repo.preview_turn_subtree_delete(
        camp.id, s1.id, include_anchored_swipes=True, owner_id=owner_a
    )
    assert s1_prev.deleted_turn_ids == [s1.id]
    after_s1 = repo.delete_turn_subtree(
        camp.id, s1.id, include_anchored_swipes=True, owner_id=owner_a
    )
    remaining_ids = {t.id for t in after_s1.all_turn_nodes}
    assert s1.id not in remaining_ids
    assert s2.id in remaining_ids

    # Active-timeline chapter blocks subtree deletion with is_on_active_timeline=True and 409
    repo.create_campaign_chapter(
        camp.id,
        end_turn_id=t3.id,
        title="Active Chapter",
        novel_prose="Active chapter prose.",
        generate=False,
        owner_id=owner_a,
    )
    act_prev = client.get(
        f"/api/campaigns/{camp.id}/turns/{t1.id}/delete-preview", headers=headers_a
    ).json()
    assert act_prev["can_delete"] is False
    assert len(act_prev["blocking_chapters"]) == 1
    assert act_prev["blocking_chapters"][0]["is_on_active_timeline"] is True
    assert (
        client.post(
            f"/api/campaigns/{camp.id}/turns/{t1.id}/delete-subtree",
            json={"scope": "subtree"},
            headers=headers_a,
        ).status_code
        == 409
    )


def test_subtree_delete_ownership_before_lock_and_tx_leaf_reread(
    api_env, api_user_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, repo, _ = api_env
    import app.routers.campaigns as campaigns_facade

    headers_a, owner_a, _ = api_user_factory("lock_owner_a")
    headers_b, _owner_b, _ = api_user_factory("lock_owner_b")
    _w, _char, camp, _t0, t1, t2, t3, a2, _a3, _a4 = _seed_branched_campaign(repo, owner_a)

    locked_ids: list[str] = []
    real_gate = campaigns_facade.campaign_turn_gate

    class _SpyGate:
        def lock_for(self, cid: str):
            locked_ids.append(cid)
            return real_gate.lock_for(cid)

    monkeypatch.setattr(campaigns_facade, "campaign_turn_gate", _SpyGate())

    # Non-owner must be rejected BEFORE allocating/acquiring campaign_turn_gate lock
    b_res = client.post(
        f"/api/campaigns/{camp.id}/turns/{t2.id}/delete-subtree",
        json={"scope": "subtree"},
        headers=headers_b,
    )
    assert b_res.status_code == 404
    assert locked_ids == []

    # Owner acquires the facade-resolved gate
    a_res = client.post(
        f"/api/campaigns/{camp.id}/turns/{a2.id}/delete-subtree",
        json={"scope": "subtree"},
        headers=headers_a,
    )
    assert a_res.status_code == 200
    assert locked_ids == [camp.id]

    # Active leaf moved concurrently after get_campaign() snapshot -> BEGIN IMMEDIATE re-read sees it
    repo.checkout_turn_branch(camp.id, t1.id, owner_id=owner_a)
    orig_get_campaign = repo.get_campaign

    def _stale_leaf_get_campaign(cid: str, *, owner_id: str | None = None):
        rec = orig_get_campaign(cid, owner_id=owner_id)
        if cid == camp.id:
            # Pretend snapshot still pointed at t1 even after DB moved back to t3
            return rec.model_copy(update={"active_leaf_turn_id": t1.id})
        return rec

    repo.checkout_turn_branch(camp.id, t3.id, owner_id=owner_a)
    monkeypatch.setattr(repo, "get_campaign", _stale_leaf_get_campaign)
    updated = repo.delete_turn_subtree(camp.id, t2.id, scope="subtree", owner_id=owner_a)
    # Because DB had active_leaf_turn_id=t3 (inside deleted subtree [t2, t3]), active leaf rolls back to t1
    assert updated.campaign.active_leaf_turn_id == t1.id
