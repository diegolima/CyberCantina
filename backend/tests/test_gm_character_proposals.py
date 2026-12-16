"""Phase 3 tests for Campaign GM NPC proposals (`propose_campaign_npc`), routes, masking, and security."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db.repository import CantinaRepository
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_tools import execute_gm_tool
from app.schemas.character import (
    BaselinePsyche,
    CharacterWizardDraft,
    MemoryShard,
)
from app.schemas.gm import (
    GmCharacterProposal,
    GmCharacterProposalDraft,
)
from app.schemas.llm_tools import LlmToolCall
from app.schemas.turn import CampaignWorldSettings, TurnTelemetry
from app.schemas.world import WorldUpdatePayload
from tests.factories import seed_character, seed_linear_world, seed_user


def _make_repo(tmp_path: Path, name: str = "phase3.db") -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / name), media_dir=str(media_dir))
    repo.init_db()
    return repo


def _setup_world_with_secret_room(
    repo: CantinaRepository,
    owner_id: str,
) -> tuple[str, str, str, str, str]:
    """Create a 3-room world where Room 3 is gated by an unrevealed secret passage."""
    world, locs = seed_linear_world(
        repo,
        owner_id=owner_id,
        names=("Main Dock", "Salty Lantern", "Smuggler Vault"),
        world_name="Shadow Harbor",
    )
    loc_a, loc_b, loc_sec = locs
    updated_edges = [
        e.model_copy(
            update=(
                {"is_secret": True, "secret_revealed": False}
                if loc_sec.id in (e.from_location_id, e.to_location_id)
                else {}
            )
        )
        for e in world.edges
    ]
    repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=world.name,
            global_rules=world.global_rules,
            locations=[
                loc_a,
                loc_b,
                loc_sec.model_copy(update={"is_secret": True}),
            ],
            edges=updated_edges,
        ),
        owner_id=owner_id,
    )
    lead = seed_character(repo, owner_id=owner_id, world_id=world.id, name="Lead Investigator")
    return world.id, lead.id, loc_a.id, loc_b.id, loc_sec.id


def _npc_tool_args(name: str = "Orin Vance", **overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "name": name,
        "tagline": "Nervous dockside customs clerk",
        "address_aliases": ["Orin", "Clerk Vance"],
        "species": "Human",
        "pronouns": "he/him",
        "temperament_archetype": "paranoiac",
        "core_persona": "Keeps double ledgers under his stool and flinches at lanterns.",
        "voice_anchors": [{"context": "Cornered", "snippet": "The manifest was stamped twice—look, see?"}],
        "memory_shards": [
            {
                "title": "Crate Inspection",
                "content": "Signed off on the midnight shipment referenced in Turn 1.",
                "keywords": ["manifest", "crate"],
                "emotional_weight": 0.8,
            }
        ],
        "personality_traits": ["Suspicious", "Meticulous"],
        "communication_style": ["Clipped", "Evading eye contact"],
        "distinctive_features": ["Ink-stained cuffs"],
        "equipped": [{"name": "Brass ledger key", "slot": "Pocket", "description": "Opens clerk desk"}],
        "source_turns": [1],
        "rationale": "Grounded from dockside manifest discussion.",
    }
    base.update(overrides)
    return base


async def test_propose_campaign_npc_tool_gating_duplicate_warning_and_cap(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "tool.db")
    user = seed_user(repo, user_id="u_p3_tool", username="p3_tool")
    world_id, lead_id, loc_dock, loc_tavern, loc_vault = _setup_world_with_secret_room(repo, user.id)

    # Seed a hidden un-met world_bundled local in Tavern whose alias collides ("Dockmaster")
    hidden_local = repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Captain Hollis",
            tagline="Reclusive harbormaster",
            address_aliases=["Dockmaster"],
            core_persona="Rarely leaves the tavern backroom.",
            default_starting_location_id=loc_tavern,
            baseline_psyche=BaselinePsyche(
                mood_label="Guarded",
                core_drive="Control harbor tariffs",
                core_fear="Exposure",
                default_want="Stay unseen",
                default_plan="Watch from afar",
            ),
            memory_shards=[MemoryShard(title="Tariffs", content="Collects bribes.", keywords=["bribe"])],
        ),
        world_id=world_id,
        owner_id=user.id,
        character_scope="world_bundled",
    )
    assert hidden_local.id

    camp = repo.create_campaign(
        name="Harbor Mystery",
        world_id=world_id,
        character_id=lead_id,
        owner_id=user.id,
    )
    repo.update_campaign_world_settings(camp.id, CampaignWorldSettings(unlock_lore=False), owner_id=user.id)
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    vis = _compute_branch_visibility(bundle)
    # Hidden local in Tavern is un-met in Player Mode, so not in visible_character_ids
    assert hidden_local.id not in vis.visible_character_ids

    emitted: list[Any] = []

    # 1) Secret room rejected in Player Mode
    res_sec, _src_sec, prop_sec = await execute_gm_tool(
        repo,
        bundle=bundle,
        vis=vis,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc_sec",
            name="propose_campaign_npc",
            arguments=_npc_tool_args("Secret Clerk", location_id=loc_vault),
        ),
        emitted_proposals=emitted,
    )
    assert "error" in res_sec
    assert "Player Mode" in str(res_sec["error"])
    assert prop_sec is None
    assert len(emitted) == 0

    # 2) Valid reachable placement with alias collision -> emits non-spoiler duplicate_name_warning
    res_ok, _src_ok, prop = await execute_gm_tool(
        repo,
        bundle=bundle,
        vis=vis,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc_1",
            name="propose_campaign_npc",
            arguments=_npc_tool_args(
                "Corvin",
                address_aliases=["dockmaster"],
                location_id=loc_dock,
                suppress_arrival_cue=True,
            ),
        ),
        emitted_proposals=emitted,
    )
    assert res_ok.get("staged") is True
    assert isinstance(prop, GmCharacterProposal)
    assert prop.duplicate_name_warning is not None
    # Non-spoiler: never leaks Captain Hollis's actual name or hidden room!
    assert "Hollis" not in prop.duplicate_name_warning
    assert "Salty Lantern" not in prop.duplicate_name_warning
    assert prop.draft.suppress_arrival_cue is True

    emitted.append(prop)
    # Stage 2 more to reach MAX_GM_PROPOSALS_PER_TURN = 3
    for i in (2, 3):
        _, _, t_i = await execute_gm_tool(
            repo,
            bundle=bundle,
            vis=vis,
            base_world_ids=set(),
            call=LlmToolCall(
                id=f"tc_{i}",
                name="propose_campaign_npc",
                arguments=_npc_tool_args(f"Extra NPC {i}", location_id=loc_tavern, suppress_arrival_cue=True),
            ),
            emitted_proposals=emitted,
        )
        assert isinstance(t_i, GmCharacterProposal)
        # Off-room placement clears suppress_arrival_cue
        assert t_i.draft.suppress_arrival_cue is False
        emitted.append(t_i)

    # 4th call blocked by 3-proposal turn cap
    res_cap, _, t_cap = await execute_gm_tool(
        repo,
        bundle=bundle,
        vis=vis,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc_4",
            name="propose_campaign_npc",
            arguments=_npc_tool_args("Fourth NPC", location_id=loc_dock),
        ),
        emitted_proposals=emitted,
    )
    assert "error" in res_cap
    assert "Maximum of 3 proposals" in str(res_cap["error"])
    assert t_cap is None


def test_gm_character_proposal_routes_masking_confirm_cancel_and_error_hygiene(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("gm_char_user")
    world_id, lead_id, loc_dock, loc_tavern, loc_vault = _setup_world_with_secret_room(repo, user_id)
    camp = repo.create_campaign(
        name="Route Test Camp",
        world_id=world_id,
        character_id=lead_id,
        owner_id=user_id,
    )
    repo.update_campaign_world_settings(camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=user_id)
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    leaf_id = bundle.campaign.active_leaf_turn_id
    assert leaf_id

    secret_prop = GmCharacterProposal(
        id="cprop_secret_1",
        status="pending",
        draft=GmCharacterProposalDraft(
            name="Vault Keeper",
            tagline="Hidden quartermaster",
            core_persona="Guards smuggling contraband below the lantern.",
            location_id=loc_vault,
            location_name="Smuggler Vault",
            entry_mode="arrived",
            suppress_arrival_cue=False,
        ),
    )
    same_room_prop = GmCharacterProposal(
        id="cprop_dock_1",
        status="pending",
        draft=GmCharacterProposalDraft(
            name="Dockhand Pip",
            tagline="Rope-coiler already by the bollard",
            core_persona="Quick-witted teenager who hears every pier rumor.",
            location_id=loc_dock,
            location_name="Main Dock",
            entry_mode="arrived",
            suppress_arrival_cue=True,
        ),
    )
    cancel_prop = GmCharacterProposal(
        id="cprop_cancel_1",
        status="pending",
        draft=GmCharacterProposalDraft(
            name="Temporary Clerk",
            tagline="Discardable candidate",
            core_persona="Placeholder.",
            location_id=loc_tavern,
            location_name="Salty Lantern",
        ),
    )
    _u, asst_msg = repo.append_gm_message_pair(
        camp.id,
        leaf_id,
        "Create NPCs",
        [],
        "Staged proposals.",
        [],
        assistant_character_proposals=[secret_prop, same_room_prop, cancel_prop],
    )

    # Toggle GM Mode OFF -> GET /gm/messages redacts secret_prop
    repo.update_campaign_world_settings(camp.id, CampaignWorldSettings(unlock_lore=False), owner_id=user_id)
    msgs_resp = client.get(f"/api/campaigns/{camp.id}/gm/messages", headers=headers)
    assert msgs_resp.status_code == 200
    asst_json = next(m for m in msgs_resp.json()["messages"] if m["id"] == asst_msg.id)
    masked_sec = next(p for p in asst_json["character_proposals"] if p["id"] == secret_prop.id)
    assert masked_sec["masked_secret"] is True
    assert masked_sec["draft"]["location_id"] == ""
    assert "Hidden location" in masked_sec["draft"]["location_name"]

    # Confirming secret_prop directly in Player Mode fails 403
    res_sec_403 = client.post(
        f"/api/campaigns/{camp.id}/gm/character-proposals/{secret_prop.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst_msg.id},
    )
    assert res_sec_403.status_code == 403

    # Reassigning secret_prop to reachable Tavern in Player Mode succeeds!
    reassigned_draft = secret_prop.draft.model_copy(
        update={"location_id": loc_tavern, "location_name": "Salty Lantern"}
    )
    res_reassigned = client.post(
        f"/api/campaigns/{camp.id}/gm/character-proposals/{secret_prop.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst_msg.id, "draft": reassigned_draft.model_dump()},
    )
    assert res_reassigned.status_code == 200
    confirmed_sec_data = res_reassigned.json()["proposal"]
    assert confirmed_sec_data["status"] == "confirmed"
    sec_char_id = confirmed_sec_data["created_character_id"]
    assert sec_char_id
    created_char = repo.get_character(sec_char_id, owner_id=user_id)
    assert created_char.character_scope == "world_bundled"
    assert created_char.origin_campaign_id == camp.id
    assert created_char.default_starting_location_id is None
    # Excluded from base world cast listing
    assert all(c.id != sec_char_id for c in repo.list_world_cast(world_id, owner_id=user_id))

    # Confirm same-room proposal with suppress_arrival_cue=True -> arrival_cue_pending=False + met_character_ids union
    res_dock = client.post(
        f"/api/campaigns/{camp.id}/gm/character-proposals/{same_room_prop.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst_msg.id},
    )
    assert res_dock.status_code == 200
    dock_char_id = res_dock.json()["proposal"]["created_character_id"]
    updated_bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    leaf = updated_bundle.active_branch_turns[-1]
    assert dock_char_id in leaf.character_states
    assert leaf.character_states[dock_char_id].join_meta is not None
    assert leaf.character_states[dock_char_id].join_meta.arrival_cue_pending is False
    assert dock_char_id in leaf.world_snapshot.met_character_ids

    # Cancel proposal via PATCH
    res_cancel = client.patch(
        f"/api/campaigns/{camp.id}/gm/character-proposals/{cancel_prop.id}",
        headers=headers,
        json={"status": "cancelled"},
    )
    assert res_cancel.status_code == 200
    assert res_cancel.json()["proposal"]["status"] == "cancelled"

    # Negative test: phase5_pending == True blocks confirm with 409, and raw exc strings never leak
    pending_prop = GmCharacterProposal(
        id="cprop_err_1",
        status="pending",
        draft=GmCharacterProposalDraft(
            name="Latecomer",
            tagline="Arrives mid-sync",
            core_persona="Blocked by unexpected error.",
            location_id=loc_dock,
            location_name="Main Dock",
        ),
    )
    p5_prop = GmCharacterProposal(
        id="cprop_p5_1",
        status="pending",
        draft=GmCharacterProposalDraft(
            name="P5 Blocked",
            tagline="Waits for sync",
            core_persona="Blocked while phase 5 runs.",
            location_id=loc_dock,
            location_name="Main Dock",
        ),
    )
    _u2, msg_p5 = repo.append_gm_message_pair(
        camp.id, leaf.id, "More", [], "Two more.", [], assistant_character_proposals=[pending_prop, p5_prop]
    )

    def _boom(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("SECRET_SQL_OR_TRACE_TOKEN")

    with monkeypatch.context() as mp:
        mp.setattr(CantinaRepository, "add_character_to_campaign", _boom)
        res_err = client.post(
            f"/api/campaigns/{camp.id}/gm/character-proposals/{pending_prop.id}/confirm",
            headers=headers,
            json={"proposal_message_id": msg_p5.id},
        )
        assert res_err.status_code == 500
        assert res_err.json()["detail"] == "Could not enroll the new NPC into the campaign."
        assert "SECRET_SQL_OR_TRACE_TOKEN" not in res_err.text

    # Verify orphaned character created before _boom was cleaned up (check world_bundled too)
    assert all(
        c.name != "Latecomer"
        for c in repo.list_characters(user_id, character_scope=None, include_campaign_created=True)
    )

    # Confirming an already-confirmed or already-cancelled proposal returns 409
    res_reconfirm = client.post(
        f"/api/campaigns/{camp.id}/gm/character-proposals/{same_room_prop.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst_msg.id},
    )
    assert res_reconfirm.status_code == 409

    res_confirm_cancelled = client.post(
        f"/api/campaigns/{camp.id}/gm/character-proposals/{cancel_prop.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst_msg.id},
    )
    assert res_confirm_cancelled.status_code == 409

    # Confirming entry_mode == 'present_for_stay' at an off-room location returns 422
    bad_stay_draft = p5_prop.draft.model_copy(
        update={
            "location_id": loc_tavern,
            "location_name": "Salty Lantern",
            "entry_mode": "present_for_stay",
        }
    )
    res_bad_stay = client.post(
        f"/api/campaigns/{camp.id}/gm/character-proposals/{p5_prop.id}/confirm",
        headers=headers,
        json={"proposal_message_id": msg_p5.id, "draft": bad_stay_draft.model_dump()},
    )
    assert res_bad_stay.status_code == 422

    # Test phase5_pending -> 409 via leaf telemetry override on CantinaRepository.get_campaign_state_bundle
    orig_get_bundle = CantinaRepository.get_campaign_state_bundle

    def _pending_bundle(self_repo: CantinaRepository, *args: object, **kwargs: object):
        b = orig_get_bundle(self_repo, *args, **kwargs)  # type: ignore[arg-type]
        t = b.active_branch_turns[-1].model_copy(
            update={"telemetry": TurnTelemetry(phase5_pending=True)}
        )
        return b.model_copy(update={"active_branch_turns": [*b.active_branch_turns[:-1], t]})

    with monkeypatch.context() as mp:
        mp.setattr(CantinaRepository, "get_campaign_state_bundle", _pending_bundle)
        res_409 = client.post(
            f"/api/campaigns/{camp.id}/gm/character-proposals/{p5_prop.id}/confirm",
            headers=headers,
            json={"proposal_message_id": msg_p5.id},
        )
        assert res_409.status_code == 409
