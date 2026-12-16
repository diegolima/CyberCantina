"""Phase 2 tests for search_campaign_turns KWIC/word-boundary upgrade and npc_draft_hydration."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.db.repository import CantinaRepository
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_tools.world_and_turns import _tool_search_campaign_turns
from app.engine.npc_draft_hydration import hydrate_quick_edit_world_cast_payload
from app.schemas.character import CognitionBlock
from app.schemas.turn import PreTurnAnalysis, TurnNodeRecord, WorldStateSnapshot
from tests.factories import seed_character, seed_linear_world, seed_user


def _make_bundle_with_turns(tmp_path: Path):
    repo = CantinaRepository(str(tmp_path / "search.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo, user_id="u_s", username="s_user")
    world, locs = seed_linear_world(repo, owner_id=user.id)
    lead = seed_character(repo, owner_id=user.id, world_id=world.id, name="Lead")
    camp = repo.create_campaign(name="Search Run", world_id=world.id, character_id=lead.id, owner_id=user.id)
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root = bundle.active_branch_turns[0]

    filler = "Rain patters against the neon awning. " * 45  # > 1700 chars
    turns = [
        root,
        TurnNodeRecord(
            id="t_1",
            campaign_id=camp.id,
            parent_turn_id=root.id,
            depth_index=1,
            actor_id=lead.id,
            user_message="Who runs the dock bar?",
            raw_prose=f"{filler}Behind the brass counter, Sal wipes a chipped glass and eyes the manifest.",
            world_snapshot=WorldStateSnapshot(
                turn_id="t_1",
                active_location_id=locs[0].id,
                world_timestamp="2080-01-01 10:00",
            ),
            pre_turn=PreTurnAnalysis(),
            cognition=CognitionBlock(want="Check Sal", feeling="Curious", recall="Sal owes rent"),
            created_at="2026-01-01T00:01:00Z",
        ),
        TurnNodeRecord(
            id="t_2",
            campaign_id=camp.id,
            parent_turn_id="t_1",
            depth_index=2,
            actor_id=lead.id,
            user_message="Inspect the salvage crate.",
            raw_prose="Nothing here except salt, salvage wiring, and an old assault rifle casing.",
            world_snapshot=WorldStateSnapshot(
                turn_id="t_2",
                active_location_id=locs[0].id,
                world_timestamp="2080-01-01 10:15",
            ),
            pre_turn=PreTurnAnalysis(),
            cognition=CognitionBlock(),
            created_at="2026-01-01T00:02:00Z",
        ),
        TurnNodeRecord(
            id="t_3",
            campaign_id=camp.id,
            parent_turn_id="t_2",
            depth_index=3,
            actor_id=lead.id,
            user_message="Ask Sal about the freighter.",
            raw_prose="Sal leans forward and whispers the hull registry number.",
            world_snapshot=WorldStateSnapshot(
                turn_id="t_3",
                active_location_id=locs[0].id,
                world_timestamp="2080-01-01 10:30",
            ),
            pre_turn=PreTurnAnalysis(),
            cognition=CognitionBlock(),
            created_at="2026-01-01T00:03:00Z",
        ),
    ]
    bundle = bundle.model_copy(update={"active_branch_turns": turns})
    return bundle


def test_search_campaign_turns_word_boundary_kwic_and_chronological(tmp_path: Path) -> None:
    bundle = _make_bundle_with_turns(tmp_path)
    vis = _compute_branch_visibility(bundle)

    # Word-boundary excludes "salt"/"salvage"/"assault" and centers KWIC around late-turn "Sal"
    res, sources, _ = _tool_search_campaign_turns(
        bundle=bundle,
        vis=vis,
        args={"query": "Sal", "order": "chronological", "limit": 5},
    )
    assert res["total_matches"] == 2
    assert [t["turn_number"] for t in res["turns"]] == [1, 3]
    assert "Sal wipes a chipped glass" in res["turns"][0]["snippet"]
    assert res["first_matching_turn"]["turn_number"] == 1
    assert len(sources) == 2

    # Earliest hit is preserved when relevance limit=1? Wait: with limit=1 only 1 slot exists, with limit=2 earliest stays included
    # Add extra higher-score match by searching relevance with limit=2 over 3 hits
    t4 = TurnNodeRecord(
        id="t_4",
        campaign_id=bundle.campaign.id,
        parent_turn_id="t_3",
        depth_index=4,
        actor_id=bundle.active_branch_turns[1].actor_id,
        user_message="Talk to Sal",
        raw_prose="Sal nods at Sal twice.",
        world_snapshot=bundle.active_branch_turns[1].world_snapshot,
        pre_turn=PreTurnAnalysis(),
        cognition=CognitionBlock(),
        created_at="2026-01-01T00:04:00Z",
    )
    bundle_3 = bundle.model_copy(update={"active_branch_turns": [*bundle.active_branch_turns, t4]})
    vis_3 = _compute_branch_visibility(bundle_3)
    rel_res, _, _ = _tool_search_campaign_turns(
        bundle=bundle_3,
        vis=vis_3,
        args={"query": "Sal", "order": "relevance", "limit": 2},
    )
    turn_nums = {t["turn_number"] for t in rel_res["turns"]}
    assert 1 in turn_nums
    assert rel_res["first_matching_turn"]["turn_number"] == 1


def test_search_campaign_turns_exact_phrase_and_hydration(tmp_path: Path) -> None:
    bundle = _make_bundle_with_turns(tmp_path)
    split_turn = TurnNodeRecord(
        id="t_split",
        campaign_id=bundle.campaign.id,
        parent_turn_id="t_3",
        depth_index=4,
        actor_id=bundle.active_branch_turns[1].actor_id,
        user_message="Check the counter",
        raw_prose="A brass lantern hangs near the empty counter.",
        world_snapshot=bundle.active_branch_turns[1].world_snapshot,
        pre_turn=PreTurnAnalysis(),
        cognition=CognitionBlock(),
        created_at="2026-01-01T00:04:00Z",
    )
    bundle_with_split = bundle.model_copy(
        update={"active_branch_turns": [*bundle.active_branch_turns, split_turn]}
    )
    vis = _compute_branch_visibility(bundle_with_split)

    phrase_res, _, _ = _tool_search_campaign_turns(
        bundle=bundle_with_split,
        vis=vis,
        args={"query": "brass counter", "exact_phrase": True},
    )
    assert [t["turn_number"] for t in phrase_res["turns"]] == [1]

    broad_res, _, _ = _tool_search_campaign_turns(
        bundle=bundle_with_split,
        vis=vis,
        args={"query": "brass counter", "exact_phrase": False},
    )
    assert {t["turn_number"] for t in broad_res["turns"]} == {1, 4}

    payload = hydrate_quick_edit_world_cast_payload(
        {
            "name": "<b>Sal</b>",
            "tagline": "Dockside Barkeep",
            "address_aliases": ["Sal", "Barkeep", "sal"],
            "core_persona": "<i>Gruff</i> but keeps secrets.",
            "voice_anchors": ["\"Keep your credits on the counter.\""],
            "temperament_archetype": "stoic",
            "equipped": ["Brass Rag", {"name": "Sawed-off", "note": "Under counter", "lore_id": "bad_lore"}],
            "memory_shards": [
                {"title": "Turn 1", "content": "Wiped a glass and eyed the manifest.", "keywords": ["manifest"]}
            ],
        }
    )
    assert payload.name == "Sal"
    assert payload.address_aliases == ["Sal", "Barkeep"]
    assert payload.core_persona == "Gruff but keeps secrets."
    assert payload.temperament_archetype == "stoic"
    assert len(payload.voice_anchors) == 1
    assert len(payload.equipped) == 2
    assert payload.equipped[1].lore_id is None
    assert len(payload.memory_shards) == 1

    with pytest.raises(ValueError):
        hydrate_quick_edit_world_cast_payload({"name": "", "tagline": "x", "core_persona": "y"})
