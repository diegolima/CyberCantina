"""Tests for spoiler-correct Campaign GM Talk visibility gating of world-bundled cast."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app import main as main_module
from app.db.repository import CantinaRepository
from app.engine.gm_talk import (
    _compute_branch_visibility,
    build_gm_context_and_messages,
    search_gm_mentions,
)
from app.engine.gm_tools import execute_gm_tool
from app.prompts import FACTORY_DEFAULT_PROMPTS
from app.routers import campaigns as campaigns_facade
from app.schemas.character import WorldCastCreatePayload
from app.schemas.gm import GmMentionRef
from app.schemas.llm_tools import LlmToolCall
from app.schemas.party import AppointmentEntry, RouteStop
from app.schemas.turn import CampaignWorldSettings
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft, WorldGlobalRules, WorldWizardDraft
from tests.factories import seed_character, seed_user


def _make_repo(tmp_path: Path, name: str = "gm_cast_vis.db") -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / name), media_dir=str(media_dir))
    repo.init_db()
    return repo


def _seed_cast_campaign(repo: CantinaRepository) -> dict[str, Any]:
    user = seed_user(repo, username="gm_vis_user", role="user")
    world = repo.create_world_from_draft(
        WorldWizardDraft(
            name="Harbor Sector",
            global_rules=WorldGlobalRules(
                genre="Cyberpunk",
                tone="Noir",
                setting_overview="Rainy port.",
                tech_or_magic_rules="Low cyberware.",
                starting_timestamp="2094-11-14 20:00",
            ),
            locations=[
                LocationNodeDraft(
                    key="gate",
                    name="Harbor Gate",
                    summary="Player arrival.",
                    description="Wet concrete.",
                    is_starting_location=True,
                ),
                LocationNodeDraft(
                    key="dock",
                    name="Drydock Three",
                    summary="Off-site dock.",
                    description="Steel cranes.",
                    is_starting_location=False,
                    is_character_starting_location=True,
                ),
                LocationNodeDraft(
                    key="alley",
                    name="Back Alley",
                    summary="Quiet side lane.",
                    description="Neon puddle.",
                    is_starting_location=False,
                ),
            ],
            edges=[
                LocationEdgeDraft(from_key="gate", to_key="dock", direction_label="east"),
                LocationEdgeDraft(from_key="dock", to_key="gate", direction_label="west"),
                LocationEdgeDraft(from_key="dock", to_key="alley", direction_label="north"),
                LocationEdgeDraft(from_key="alley", to_key="dock", direction_label="south"),
            ],
            lore_nodes=[],
        ),
        owner_id=user.id,
    )
    gate_id = world.locations[0].id
    dock_id = world.locations[1].id
    alley_id = world.locations[2].id

    lib_char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Vesper")
    local_present = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Gatekeeper",
            tagline="Watchman at the gate",
            address_aliases=["sentry"],
            core_persona="Alert.",
            default_starting_location_id=gate_id,
        ),
        owner_id=user.id,
    )
    local_unmet = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Shadow Broker",
            tagline="Hidden fixer",
            address_aliases=["broker", "whisperer"],
            core_persona="Secretive.",
            default_starting_location_id=dock_id,
        ),
        owner_id=user.id,
    )
    local_unmet_2 = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Dock Enforcer",
            tagline="Hidden guard",
            address_aliases=["enforcer"],
            core_persona="Quiet.",
            default_starting_location_id=dock_id,
        ),
        owner_id=user.id,
    )
    local_unmet_3 = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Alpha Night Runner",
            tagline="Hidden courier",
            address_aliases=["runner"],
            core_persona="Fast.",
            default_starting_location_id=dock_id,
        ),
        owner_id=user.id,
    )
    local_met = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Met Mechanic",
            tagline="Grease-stained wrench",
            address_aliases=["wrench"],
            core_persona="Helpful.",
            default_starting_location_id=dock_id,
        ),
        owner_id=user.id,
    )
    local_promoted = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Promoted Courier",
            tagline="Off-site appointee",
            address_aliases=["courier"],
            core_persona="Punctual.",
            default_starting_location_id=dock_id,
        ),
        owner_id=user.id,
    )

    camp = repo.create_campaign(
        name="Visibility Test",
        world_id=world.id,
        character_id=lib_char.id,
        owner_id=user.id,
    )
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)

    # Mark local_met as met, keep local_unmet unmet & off-site, give local_unmet & mixed party plans
    conn = repo._connect()
    try:
        leaf_tid = bundle.active_branch_turns[-1].id
        conn.execute(
            "UPDATE world_state_snapshots SET met_character_ids_json = ? WHERE turn_id = ?",
            (f'["{local_met.id}"]', leaf_tid),
        )
        pov_cid = bundle.campaign.active_pov_actor_id or bundle.campaign.persona_character_id
        if pov_cid and pov_cid in bundle.character_states:
            next_disc = bundle.character_states[pov_cid].discovered_state.model_copy(
                update={"met_character_ids": [local_met.id]}
            )
            conn.execute(
                "UPDATE character_states SET discovered_state_json = ? WHERE turn_id = ? AND character_id = ?",
                (next_disc.model_dump_json(), leaf_tid, pov_cid),
            )
        conn.commit()
    finally:
        conn.close()

    repo.update_character_movement_plan(
        camp.id,
        local_promoted.id,
        mode="routine",
        appointments=[
            AppointmentEntry(
                scheduled_arrival_at="2094-11-15 12:00",
                location_id=gate_id,
                label="Player Briefing",
            )
        ],
        owner_id=user.id,
    )
    repo.update_character_movement_plan(
        camp.id,
        local_unmet.id,
        mode="manual",
        target_location_ids=[alley_id],
        route_stops=[RouteStop(location_id=alley_id, label="Patrol")],
        owner_id=user.id,
    )
    bundle_after_hidden = repo.create_npc_party(
        camp.id,
        [local_unmet.id, local_unmet_2.id],
        name="Shadow Cell",
        owner_id=user.id,
    )
    # Mixed party led deterministically by an unmet local (local_unmet_3) alongside met local (local_met)
    repo.update_character_movement_plan(
        camp.id,
        local_unmet_3.id,
        mode="manual",
        target_location_ids=[alley_id],
        route_stops=[RouteStop(location_id=alley_id, label="Scout")],
        owner_id=user.id,
    )
    bundle_after_mixed = repo.create_npc_party(
        camp.id,
        [local_unmet_3.id, local_met.id],
        name="Mixed Escort",
        inherit_leader_movement_plan=True,
        owner_id=user.id,
    )
    hidden_party = next(
        p for p in (bundle_after_hidden.current_world_snapshot.parties or ()) if p.name == "Shadow Cell"
    )
    mixed_party = next(
        p for p in (bundle_after_mixed.current_world_snapshot.parties or ()) if p.name == "Mixed Escort"
    )
    assert mixed_party.leader_id == local_unmet_3.id
    return {
        "user": user,
        "world": world,
        "camp": camp,
        "gate_id": gate_id,
        "dock_id": dock_id,
        "alley_id": alley_id,
        "lib_char": lib_char,
        "local_present": local_present,
        "local_unmet": local_unmet,
        "local_unmet_3": local_unmet_3,
        "local_met": local_met,
        "local_promoted": local_promoted,
        "hidden_party": hidden_party,
        "mixed_party": mixed_party,
    }


@pytest.mark.asyncio
async def test_gm_talk_hides_unmet_bundled_cast_when_gm_mode_off_and_unlocks_in_gm_mode(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    s = _seed_cast_campaign(repo)
    user = s["user"]
    camp_id = s["camp"].id
    local_present = s["local_present"]
    local_unmet = s["local_unmet"]
    local_met = s["local_met"]
    hidden_party = s["hidden_party"]
    mixed_party = s["mixed_party"]

    # --- 1. GM Mode OFF (unlock_lore=False) ---
    mentions_off = search_gm_mentions(repo, camp_id, user.id, category="characters")
    mention_ids_off = {m.id for m in mentions_off}
    assert local_present.id in mention_ids_off
    assert local_met.id in mention_ids_off
    assert s["local_promoted"].id in mention_ids_off
    assert local_unmet.id not in mention_ids_off
    met_cand = next(m for m in mentions_off if m.id == local_met.id)
    assert "World Cast" in met_cand.badge

    # Alias search finds met local but not unmet local
    assert [m.id for m in search_gm_mentions(repo, camp_id, user.id, category="characters", q="wrench")] == [local_met.id]
    assert search_gm_mentions(repo, camp_id, user.id, category="characters", q="whisperer") == []

    # Context builder: explicit @pin & off-screen travel block exclude unmet local & hidden-only party
    prep_off = await build_gm_context_and_messages(
        repo,
        campaign_id=camp_id,
        owner_id=user.id,
        user_message="Who is out there?",
        mentions=[
            GmMentionRef(kind="character", id=local_unmet.id, label=local_unmet.name),
            GmMentionRef(kind="character", id=local_met.id, label=local_met.name),
        ],
        working_memory_turns=8,
        context_size=8192,
        gm_max_tokens=512,
        resolved_prompts=dict(FACTORY_DEFAULT_PROMPTS),
        gm_tools_enabled=True,
    )
    sys_off = prep_off.messages[0]["content"]
    assert local_met.name in sys_off
    assert "[World Cast]" in sys_off
    assert "Address Aliases: wrench" in sys_off
    assert local_unmet.name not in sys_off
    assert hidden_party.name not in sys_off
    assert all(src.id != local_unmet.id for src in prep_off.all_sources)

    bundle_off = repo.get_campaign_state_bundle(camp_id, owner_id=user.id)
    vis_off = _compute_branch_visibility(bundle_off)

    # get_campaign_entity blocks unmet local, allows met local with scope & aliases
    ent_unmet, _, _ = await execute_gm_tool(
        repo,
        bundle=bundle_off,
        vis=vis_off,
        call=LlmToolCall(id="1", name="get_campaign_entity", arguments={"kind": "character", "query": local_unmet.name}),
        emitted_proposals=[],
        base_world_ids=set(),
    )
    assert ent_unmet.get("error") == "Character not found."

    ent_met, _, _ = await execute_gm_tool(
        repo,
        bundle=bundle_off,
        vis=vis_off,
        call=LlmToolCall(id="2", name="get_campaign_entity", arguments={"kind": "character", "query": "wrench"}),
        emitted_proposals=[],
        base_world_ids=set(),
    )
    assert ent_met["id"] == local_met.id
    assert ent_met["character_scope"] == "world_bundled"
    assert ent_met["address_aliases"] == ["wrench"]

    # get_movement_plans filters solo unmet, hidden-only party, and unmet member from mixed party
    plans_off, _, _ = await execute_gm_tool(
        repo,
        bundle=bundle_off,
        vis=vis_off,
        call=LlmToolCall(id="3", name="get_movement_plans", arguments={}),
        emitted_proposals=[],
        base_world_ids=set(),
    )
    assert all(sc["character_id"] != local_unmet.id for sc in plans_off["solo_characters"])
    assert all(p["party_id"] != hidden_party.id for p in plans_off["parties"])
    mixed_out = next(p for p in plans_off["parties"] if p["party_id"] == mixed_party.id)
    assert s["local_unmet_3"].id not in mixed_out["member_ids"]
    assert s["local_unmet_3"].name not in mixed_out["member_names"]
    assert local_met.id in mixed_out["member_ids"]

    # propose_movement_plan rejects unmet target and unmet meeting_with attendee when GM Mode OFF
    prop_target_err, _, _ = await execute_gm_tool(
        repo,
        bundle=bundle_off,
        vis=vis_off,
        call=LlmToolCall(
            id="4",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": local_unmet.name,
                "action": "set",
                "mode": "manual",
                "route_stops": [{"location_id": s["alley_id"]}],
            },
        ),
        emitted_proposals=[],
        base_world_ids=set(),
    )
    assert prop_target_err["status"] == "validation_error"

    prop_att_err, _, _ = await execute_gm_tool(
        repo,
        bundle=bundle_off,
        vis=vis_off,
        call=LlmToolCall(
            id="5",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": local_met.name,
                "action": "set",
                "mode": "routine",
                "appointments": [
                    {
                        "scheduled_arrival_at": "2094-11-15 10:00",
                        "location_id": s["dock_id"],
                        "meeting_with": [local_unmet.id],
                    }
                ],
            },
        ),
        emitted_proposals=[],
        base_world_ids=set(),
    )
    assert prop_att_err["status"] == "validation_error"

    # Mixed visible NPC party led by hidden unmet_3 never leaks unmet_3 in sources or unnamed label (Defect #3 fix)
    mixed_prop_ok, mixed_srcs, _ = await execute_gm_tool(
        repo,
        bundle=bundle_off,
        vis=vis_off,
        call=LlmToolCall(
            id="5b",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "party",
                "unit_id_or_name": mixed_party.id,
                "action": "set",
                "mode": "manual",
                "route_stops": [{"location_id": s["gate_id"]}],
            },
        ),
        emitted_proposals=[],
        base_world_ids=set(),
    )
    assert mixed_prop_ok["status"] == "proposal_ready"
    assert mixed_prop_ok["unit_name"] == "Mixed Escort"
    assert s["local_unmet_3"].name not in mixed_prop_ok["unit_name"]
    assert all(src.id != s["local_unmet_3"].id for src in mixed_srcs)
    assert any(src.id == local_met.id for src in mixed_srcs)

    # --- 2. GM Mode ON (unlock_lore=True): stage movement proposal for unmet local, then toggle OFF & confirm ---
    repo.update_campaign_world_settings(
        camp_id,
        CampaignWorldSettings(unlock_lore=True),
        owner_id=user.id,
    )
    mentions_on = search_gm_mentions(repo, camp_id, user.id, category="characters")
    assert local_unmet.id in {m.id for m in mentions_on}
    assert [m.id for m in search_gm_mentions(repo, camp_id, user.id, category="characters", q="whisperer")] == [local_unmet.id]

    bundle_on = repo.get_campaign_state_bundle(camp_id, owner_id=user.id)
    vis_on = _compute_branch_visibility(bundle_on)
    prop_ok, _, mprop = await execute_gm_tool(
        repo,
        bundle=bundle_on,
        vis=vis_on,
        call=LlmToolCall(
            id="6",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": local_unmet.id,
                "action": "set",
                "mode": "manual",
                "route_stops": [{"location_id": s["gate_id"]}],
            },
        ),
        emitted_proposals=[],
        base_world_ids=set(),
    )
    assert prop_ok["status"] == "proposal_ready"
    assert mprop is not None

    # Also stage a hidden-party proposal and an appointment referencing unmet attendee under GM Mode ON, then toggle OFF -> both 403 (Defect #2 fix)
    prop_party_ok, _, mprop_party = await execute_gm_tool(
        repo,
        bundle=bundle_on,
        vis=vis_on,
        call=LlmToolCall(
            id="7",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "party",
                "unit_id_or_name": hidden_party.id,
                "action": "set",
                "mode": "manual",
                "route_stops": [{"location_id": s["gate_id"]}],
            },
        ),
        emitted_proposals=[],
        base_world_ids=set(),
    )
    assert prop_party_ok["status"] == "proposal_ready" and mprop_party is not None

    prop_att_ok, _, mprop_att = await execute_gm_tool(
        repo,
        bundle=bundle_on,
        vis=vis_on,
        call=LlmToolCall(
            id="8",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": local_met.id,
                "action": "set",
                "mode": "routine",
                "appointments": [
                    {
                        "scheduled_arrival_at": "2094-11-16 10:00",
                        "location_id": s["dock_id"],
                        "meeting_with": [local_unmet.id],
                    }
                ],
            },
        ),
        emitted_proposals=[],
        base_world_ids=set(),
    )
    assert prop_att_ok["status"] == "proposal_ready" and mprop_att is not None

    # Persist proposals under GM Mode ON, then switch GM Mode OFF and confirm -> 403
    repo.append_gm_message_pair(
        camp_id,
        bundle_on.active_branch_turns[-1].id,
        "Route the broker",
        [],
        "Staged route.",
        [],
        assistant_movement_proposals=[mprop, mprop_party, mprop_att],
    )
    repo.update_campaign_world_settings(
        camp_id,
        CampaignWorldSettings(unlock_lore=False),
        owner_id=user.id,
    )

    old_override = main_module.app.dependency_overrides.get(main_module.get_current_user)
    old_get_repo = campaigns_facade.get_repo
    campaigns_facade.get_repo = lambda: repo  # type: ignore[assignment]
    main_module.app.dependency_overrides[main_module.get_current_user] = lambda: user
    try:
        for pid in (mprop.id, mprop_party.id, mprop_att.id):
            res_confirm = TestClient(main_module.app).post(
                f"/api/campaigns/{camp_id}/gm/movement-proposals/{pid}/confirm",
                json={},
            )
            assert res_confirm.status_code == 403
            assert "GM Mode" in res_confirm.json()["detail"]
    finally:
        campaigns_facade.get_repo = old_get_repo
        if old_override is not None:
            main_module.app.dependency_overrides[main_module.get_current_user] = old_override
        else:
            main_module.app.dependency_overrides.pop(main_module.get_current_user, None)
