"""Phase 5 tests for Workspace Neuromancer `propose_world_cast_create` builder, apply, and guards."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import AppSettings
from app.db.repository import CantinaRepository
from app.engine.workspace_gm.tools import _run_one_loop_tool_call
from app.schemas.llm_tools import LlmToolCall
from app.schemas.world import WorldUpdatePayload
from app.schemas.workspace_gm import MAX_CHANGES_PER_PROPOSAL, WorkspaceGmProposal
from tests.factories import seed_character, seed_linear_world


def _full_create_args(world_id_or_name: str, name: str = "Tessa Quail", **overrides: object) -> dict[str, Any]:
    args: dict[str, Any] = {
        "world_id_or_name": world_id_or_name,
        "summary": f"Create {name} in the harbor docks.",
        "name": name,
        "tagline": "Dockside crane operator",
        "core_persona": "Sharp-eyed rigger who watches midnight barge deliveries.",
        "temperament_archetype": "stoic",
        "species": "Human",
        "pronouns": "she/her",
        "address_aliases": ["Tessa", "Crane Chief"],
        "personality_traits": ["Watchful", "Dry-witted", "Methodical"],
        "communication_style": ["Terrse", "Technical jargon"],
        "distinctive_features": ["Grease-stained coveralls"],
        "voice_anchors": [
            {"context": "On the catwalk", "snippet": "Watch the counterweight—it swings wide in crosswinds."},
            {"context": "Off shift", "snippet": "Buy me a bitter tea and maybe I remember that crate."},
        ],
        "memory_shards": [
            {
                "title": "Crane Log",
                "content": "Recorded an unmarked manifest drop from the black-hulled tug.",
                "keywords": ["manifest", "tug"],
                "emotional_weight": 0.75,
            },
            {
                "title": "Rigging Accident",
                "content": "Pulled a rookie dockhand clear of a snapping steel cable last winter.",
                "keywords": ["cable", "rescue"],
                "emotional_weight": 0.65,
            },
        ],
        "equipped": [
            {"name": "Brass Signal Whistle", "slot": "Neck", "description": "Stops crane lifts"},
            {"name": "Heavy Rigging Wrench", "slot": "Belt", "description": "Steel 24mm spanner"},
        ],
    }
    args.update(overrides)
    return args


def test_workspace_gm_world_cast_create_changes_cap_object_items_and_turn_limit(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    _client, repo, _ = api_env
    _headers, user_id, _ = api_user_factory("wgm_cast_builder")
    user = repo.get_user_by_id(user_id)
    assert user is not None
    world, locs = seed_linear_world(repo, owner_id=user.id, names=("Pier 7", "Crane Deck"), world_name="Iron Quays")
    settings = AppSettings()

    staged_props: list[WorkspaceGmProposal] = []
    seen_targets: set[tuple[str, str]] = set()

    # Stage first proposal with overflowing structured lists (>15 total fields if uncapped)
    out1, _srcs1, prop1 = _run_one_loop_tool_call(
        repo,
        user=user,
        eff=None,
        app_settings=settings,
        tc=LlmToolCall(
            id="w_tc_1",
            name="propose_world_cast_create",
            arguments=_full_create_args(
                world.id,
                name="Tessa Quail",
                default_starting_location_id=locs[1].id,
            ),
        ),
        done_reason=None,
        staged_proposals=staged_props,
        seen_proposal_targets=seen_targets,
        effective_dispatch_mode="sequential",
        effective_disclosure_mode="llm_intent",
    )
    assert out1["status"] == "proposal_staged"
    assert prop1 is not None
    assert prop1.operation == "create"
    assert prop1.target_scope == "world_bundled"
    assert prop1.target_id is None
    assert prop1.target_world_id == world.id
    assert len(prop1.changes) <= MAX_CHANGES_PER_PROPOSAL

    # VoiceAnchor / MemoryShard / equipped items must be individual value_kind='object' items (never string_list of dicts)
    struct_items = [c for c in prop1.changes if c.field_path in ("voice_anchors", "memory_shards", "equipped")]
    assert len(struct_items) >= 2
    assert all(c.op == "add_item" and c.value_kind == "object" and isinstance(c.after, dict) for c in struct_items)

    # Invalid default_starting_location_id fails cleanly
    out_bad_loc, _, prop_bad_loc = _run_one_loop_tool_call(
        repo,
        user=user,
        eff=None,
        app_settings=settings,
        tc=LlmToolCall(
            id="w_tc_bad",
            name="propose_world_cast_create",
            arguments=_full_create_args(world.id, name="Bad Loc", default_starting_location_id="loc_missing"),
        ),
        done_reason=None,
        staged_proposals=staged_props,
        seen_proposal_targets=seen_targets,
        effective_dispatch_mode="sequential",
        effective_disclosure_mode="llm_intent",
    )
    assert "error" in out_bad_loc
    assert prop_bad_loc is None

    # Fill up to MAX_PROPOSALS_PER_TURN = 3 then verify 4th is blocked
    for i in (2, 3):
        _, _, p_i = _run_one_loop_tool_call(
            repo,
            user=user,
            eff=None,
            app_settings=settings,
            tc=LlmToolCall(
                id=f"w_tc_{i}",
                name="propose_world_cast_create",
                arguments=_full_create_args(world.id, name=f"Crew Member {i}"),
            ),
            done_reason=None,
            staged_proposals=staged_props,
            seen_proposal_targets=seen_targets,
            effective_dispatch_mode="sequential",
            effective_disclosure_mode="llm_intent",
        )
        assert p_i is not None

    out_cap, _, prop_cap = _run_one_loop_tool_call(
        repo,
        user=user,
        eff=None,
        app_settings=settings,
        tc=LlmToolCall(
            id="w_tc_4",
            name="propose_world_cast_create",
            arguments=_full_create_args(world.id, name="Fourth Crew"),
        ),
        done_reason=None,
        staged_proposals=staged_props,
        seen_proposal_targets=seen_targets,
        effective_dispatch_mode="sequential",
        effective_disclosure_mode="llm_intent",
    )
    assert "error" in out_cap
    assert "Proposal limit reached" in str(out_cap["error"])
    assert prop_cap is None


def test_workspace_gm_world_cast_create_apply_required_guards_and_stale_world_409(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("wgm_cast_apply")
    user = repo.get_user_by_id(user_id)
    assert user is not None
    world, locs = seed_linear_world(repo, owner_id=user.id, names=("Gatehouse", "Foundry"), world_name="Foundry Ward")
    settings = AppSettings()

    staged_props: list[WorkspaceGmProposal] = []
    seen_targets: set[tuple[str, str]] = set()
    _, _, prop_ok = _run_one_loop_tool_call(
        repo,
        user=user,
        eff=None,
        app_settings=settings,
        tc=LlmToolCall(
            id="w_apply_1",
            name="propose_world_cast_create",
            arguments=_full_create_args(world.id, name="Foreman Briggs", default_starting_location_id=locs[1].id),
        ),
        done_reason=None,
        staged_proposals=staged_props,
        seen_proposal_targets=seen_targets,
        effective_dispatch_mode="sequential",
        effective_disclosure_mode="llm_intent",
    )
    assert prop_ok is not None

    _, _, prop_stale = _run_one_loop_tool_call(
        repo,
        user=user,
        eff=None,
        app_settings=settings,
        tc=LlmToolCall(
            id="w_apply_2",
            name="propose_world_cast_create",
            arguments=_full_create_args(world.id, name="Clerk Maren"),
        ),
        done_reason=None,
        staged_proposals=staged_props,
        seen_proposal_targets=seen_targets,
        effective_dispatch_mode="sequential",
        effective_disclosure_mode="llm_intent",
    )
    assert prop_stale is not None

    _u, asst_msg = repo.append_workspace_gm_message_pair(
        user.id,
        "Add two foundry NPCs",
        None,
        [],
        "Staged two new world cast members.",
        [],
        assistant_proposals=[prop_ok, prop_stale],
    )

    # 1) Omitting a required field (`tagline`) returns 400
    no_tagline_ids = [c.change_id for c in prop_ok.changes if c.field_path != "tagline"]
    res_400 = client.post(
        f"/api/workspace/gm/proposals/{asst_msg.id}/{prop_ok.proposal_id}/apply",
        headers=headers,
        json={"selected_change_ids": no_tagline_ids, "edited_values": {}},
    )
    assert res_400.status_code == 400

    # 2) Valid apply creates base world_bundled cast (`origin_campaign_id is None`)
    all_ids = [c.change_id for c in prop_ok.changes]
    res_apply = client.post(
        f"/api/workspace/gm/proposals/{asst_msg.id}/{prop_ok.proposal_id}/apply",
        headers=headers,
        json={"selected_change_ids": all_ids, "edited_values": {}},
    )
    assert res_apply.status_code == 200
    body = res_apply.json()
    assert body["forked"] is False
    created_id = body["target_id"]
    assert body["updated_asset"]["character_scope"] == "world_bundled"
    assert body["updated_asset"]["origin_campaign_id"] is None
    assert body["updated_asset"]["default_starting_location_id"] == locs[1].id
    cast = repo.list_world_cast(world.id, owner_id=user.id)
    assert any(c.id == created_id and c.origin_campaign_id is None for c in cast)

    # 3) CoW-forked parent world rejects stale create proposal targeting the frozen snapshot (409)
    _, _, prop_cow = _run_one_loop_tool_call(
        repo,
        user=user,
        eff=None,
        app_settings=settings,
        tc=LlmToolCall(
            id="w_apply_cow",
            name="propose_world_cast_create",
            arguments=_full_create_args(world.id, name="Watcher Brent"),
        ),
        done_reason=None,
        staged_proposals=[],
        seen_proposal_targets=set(),
        effective_dispatch_mode="sequential",
        effective_disclosure_mode="llm_intent",
    )
    assert prop_cow is not None
    _u_cow, cow_msg = repo.append_workspace_gm_message_pair(
        user.id, "Add Watcher Brent", None, [], "Staged Brent.", [], assistant_proposals=[prop_cow]
    )
    lead = seed_character(repo, owner_id=user.id, world_id=world.id, name="Foundry Lead")
    repo.create_campaign(name="Active Foundry Run", world_id=world.id, character_id=lead.id, owner_id=user.id)
    repo.update_world(
        world.id,
        WorldUpdatePayload(
            name="Foundry Ward v2",
            global_rules=world.global_rules,
            locations=world.locations,
            edges=world.edges,
        ),
        owner_id=user.id,
    )
    res_cow_409 = client.post(
        f"/api/workspace/gm/proposals/{cow_msg.id}/{prop_cow.proposal_id}/apply",
        headers=headers,
        json={"selected_change_ids": [c.change_id for c in prop_cow.changes], "edited_values": {}},
    )
    assert res_cow_409.status_code == 409

    # 4) Archived parent world rejects stale create proposal with 409
    del_res = client.delete(f"/api/worlds/{world.id}", headers=headers)
    assert del_res.status_code == 200
    res_409 = client.post(
        f"/api/workspace/gm/proposals/{asst_msg.id}/{prop_stale.proposal_id}/apply",
        headers=headers,
        json={"selected_change_ids": [c.change_id for c in prop_stale.changes], "edited_values": {}},
    )
    assert res_409.status_code == 409
