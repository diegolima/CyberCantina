"""Comprehensive tests for Fast-Track Movement via Connected Exits."""

from __future__ import annotations

from collections.abc import Callable
import io
import json
from typing import Any
import zipfile

from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.repository import CantinaRepository
from app.engine.context.assembler import assemble_four_zone_messages
from app.engine.context.zone2_episodic import build_cognition_recent_turns_tail
from app.engine.fast_travel import simulate_fast_travel_turn
from app.engine.llm_client import llm_client
from app.routers.campaign_routes import turn_streaming
from app.routers.campaign_routes.turn_exec.context_setup import prepare_turn_context
from app.routers.campaign_routes.turn_exec.types import TurnExecutionContext
from app.schemas.character import ItemInstance
from app.schemas.party import (
    AppointmentAttendee,
    AppointmentEntry,
    MovementPlan,
    PartyRecord,
    RouteStop,
    USER_PARTY_MEMBER_ID,
)
from app.schemas.persona import PersonaCreatePayload, PersonaItemInstance
from app.schemas.spatial_links import MovementLinkOverride
from app.schemas.turn import (
    CampaignWorldSettings,
    CharacterChoiceOption,
    CharacterChoiceSet,
    CharacterWhisper,
    PostTurnStateDelta,
    PreTurnAnalysis,
    TurnSubmitRequest,
)
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft, WorldGlobalRules
from tests.factories import seed_character, seed_world


def _parse_sse_events(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for chunk in body.split("\n\n"):
        lines = [ln for ln in chunk.splitlines() if ln.strip()]
        ev_name: str | None = None
        data_line: str | None = None
        for ln in lines:
            if ln.startswith("event:"):
                ev_name = ln.split(":", 1)[1].strip()
            elif ln.startswith("data:"):
                data_line = ln.split(":", 1)[1].strip()
        if ev_name and data_line:
            events.append((ev_name, json.loads(data_line)))
    return events


def _forbid_llm_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    async def _boom(*args: Any, **kwargs: Any) -> Any:
        calls.append("called")
        raise AssertionError("LLM should not be called during fast-track movement")

    monkeypatch.setattr(llm_client, "complete_structured", _boom)
    monkeypatch.setattr(llm_client, "complete_text", _boom)
    monkeypatch.setattr(llm_client, "complete_with_tools", _boom)
    monkeypatch.setattr(llm_client, "stream_chat", _boom)
    return calls


def _seed_ft_campaign(
    repo: CantinaRepository,
    owner_id: str,
    *,
    companion_inventory: list[str | ItemInstance] | None = None,
    persona_inventory: list[PersonaItemInstance] | None = None,
    with_obstacles_edge: bool = False,
    with_blocked_edge: bool = False,
    with_secret_edge: bool = False,
    char_at_hallway: bool = False,
    bundled_local_at_dest: bool = False,
) -> dict[str, Any]:
    persona = repo.create_persona(
        PersonaCreatePayload(name="Vex Mercer", inventory=persona_inventory or []),
        owner_id=owner_id,
    )
    loc_drafts = [
        LocationNodeDraft(
            key="lobby",
            name="Main Lobby",
            summary="Quiet hotel lobby.",
            description="Polished stone floors and empty reception desks.",
            is_starting_location=True,
        ),
        LocationNodeDraft(
            key="hallway",
            name="East Hallway",
            summary="Carpeted corridor.",
            description="Warm wall sconces illuminate numbered doors.",
        ),
        LocationNodeDraft(
            key="study",
            name="Private Study",
            summary="Mahogany reading room.",
            description="Leather chairs beside a silent hearth.",
        ),
        LocationNodeDraft(
            key="vault",
            name="Secret Vault",
            summary="Concealed chamber.",
            description="Reinforced steel walls.",
        ),
    ]
    edge_drafts = [
        LocationEdgeDraft(
            from_key="lobby",
            to_key="hallway",
            direction_label="East Corridor",
            reverse_direction_label="West to Lobby",
            compass_direction="E",
            distance_meters=70,  # 1m at 70m/min
        ),
        LocationEdgeDraft(
            from_key="hallway",
            to_key="study",
            direction_label="Study Door",
            reverse_direction_label="Hallway Door",
            compass_direction="N",
            distance_meters=210,  # 3m at 70m/min
            is_blocked=with_blocked_edge,
            obstacles=["Jammed debris"] if with_obstacles_edge else [],
        ),
        LocationEdgeDraft(
            from_key="study",
            to_key="vault",
            direction_label="Hidden Panel",
            reverse_direction_label="Study Panel",
            compass_direction="E",
            distance_meters=14,  # <= 15m still clamps to >= 1m
            is_secret=with_secret_edge,
        ),
    ]
    world = seed_world(
        repo,
        owner_id=owner_id,
        name="Grand Hotel",
        locations=loc_drafts,
        edges=edge_drafts,
        global_rules=WorldGlobalRules(
            genre="Mystery",
            tone="Grounded",
            setting_overview="A grand cliffside hotel.",
            tech_or_magic_rules="Standard.",
            starting_timestamp="2026-06-15 14:00",
        ),
    )
    loc_by_name = {loc.name: loc for loc in world.locations}
    lobby = loc_by_name["Main Lobby"]
    hallway = loc_by_name["East Hallway"]
    study = loc_by_name["Private Study"]
    vault = loc_by_name["Secret Vault"]

    comp = seed_character(
        repo,
        owner_id=owner_id,
        world_id=world.id,
        name="Iris Vale",
        inventory=companion_inventory or [],
    )
    bystander = seed_character(
        repo,
        owner_id=owner_id,
        world_id=world.id,
        name="Julian Cross",
    )
    if bundled_local_at_dest:
        with repo._connect() as conn:
            conn.execute(
                "UPDATE characters SET character_scope = 'world_bundled' WHERE id = ?",
                (bystander.id,),
            )
            conn.commit()
        bystander = repo.get_character(bystander.id, owner_id=owner_id)
    camp = repo.create_campaign(
        name="Hotel Investigation",
        world_id=world.id,
        character_id=comp.id,
        character_ids=[comp.id, bystander.id],
        character_locations={
            comp.id: lobby.id,
            bystander.id: hallway.id if char_at_hallway else vault.id,
        },
        persona_id=persona.id,
        owner_id=owner_id,
    )
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=owner_id)
    assert bundle is not None
    root = bundle.active_branch_turns[0]
    visited = [lobby.id, hallway.id, study.id]
    snap = root.world_snapshot.model_copy(
        update={
            "visited_location_ids": visited,
            "met_character_ids": [comp.id],
            "parties": [
                PartyRecord(
                    id="party_user",
                    name="Player Party",
                    member_ids=[USER_PARTY_MEMBER_ID, comp.id],
                    location_id=lobby.id,
                )
            ],
        }
    )
    pts = bundle.current_persona_turn_state
    assert pts is not None
    pov_id = camp.active_pov_actor_id or camp.persona_character_id
    root_cs = dict(root.character_states)
    if pov_id and pov_id in root_cs:
        root_cs[pov_id] = root_cs[pov_id].model_copy(
            update={
                "discovered_state": root_cs[pov_id].discovered_state.model_copy(
                    update={"visited_location_ids": visited, "met_character_ids": [comp.id]}
                )
            }
        )
    repo.update_turn_post_clerk(
        turn_id=root.id,
        post_turn=PostTurnStateDelta(),
        updated_world_snapshot=snap,
        updated_character_state=None,
        extra_character_states=list(root_cs.values()),
        updated_persona_turn_state=pts.model_copy(
            update={
                "physical_stance": "sitting",
                "physical_context": "slumped in armchair",
            }
        ),
    )
    return {
        "world": world,
        "campaign": camp,
        "persona": persona,
        "comp": comp,
        "bystander": bystander,
        "lobby": lobby,
        "hallway": hallway,
        "study": study,
        "vault": vault,
        "edges": {(e.from_location_id, e.to_location_id): e for e in world.edges},
    }


def _set_root_posture_and_snapshot(
    repo: CantinaRepository,
    camp_id: str,
    owner_id: str,
    *,
    mutate_snap: Callable[[Any], Any] | None = None,
    mutate_char_states: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> None:
    bundle = repo.get_campaign_state_bundle(camp_id, owner_id=owner_id)
    assert bundle is not None
    root = bundle.active_branch_turns[-1]
    snap = mutate_snap(root.world_snapshot) if mutate_snap is not None else root.world_snapshot
    updated_cs = (
        mutate_char_states(dict(root.character_states))
        if mutate_char_states is not None
        else dict(root.character_states)
    )
    pov_id = bundle.campaign.active_pov_actor_id or bundle.campaign.persona_character_id
    if pov_id and pov_id in updated_cs and mutate_snap is not None:
        pov_st = updated_cs[pov_id]
        updated_cs[pov_id] = pov_st.model_copy(
            update={
                "current_location_id": snap.active_location_id,
                "discovered_state": pov_st.discovered_state.model_copy(
                    update={
                        "visited_location_ids": list(snap.visited_location_ids or ()),
                        "revealed_edge_ids": list(snap.revealed_edge_ids or ()),
                        "met_character_ids": list(snap.met_character_ids or ()),
                    }
                ),
            }
        )
    repo.update_turn_post_clerk(
        turn_id=root.id,
        post_turn=PostTurnStateDelta(),
        updated_world_snapshot=snap,
        updated_character_state=None,
        extra_character_states=list(updated_cs.values()),
    )


def test_fast_track_happy_path_zero_llm_clock_care_posture_and_undo(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _ = api_env
    headers, uid, _ = api_user_factory("ft_happy")
    llm_calls = _forbid_llm_calls(monkeypatch)
    ctx = _seed_ft_campaign(repo, uid)
    camp = ctx["campaign"]
    lobby, hallway, study = ctx["lobby"], ctx["hallway"], ctx["study"]
    comp, bystander = ctx["comp"], ctx["bystander"]
    edge_lh = ctx["edges"][(lobby.id, hallway.id)]
    edge_sv = ctx["edges"][(study.id, ctx["vault"].id)]

    # Hop 1 via SSE /turns/stream: Lobby -> East Hallway (1m) with co-located party companion Iris Vale
    res1 = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=headers,
        json={"user_message": "I head through the East Corridor.", "fast_travel_edge_id": edge_lh.id},
    )
    assert res1.status_code == 200
    events1 = _parse_sse_events(res1.text)
    ev_names1 = [name for name, _ in events1]
    assert ev_names1 == ["turn_saved", "phase5_complete"]
    assert llm_calls == []

    saved1 = next(data for name, data in events1 if name == "turn_saved")
    assert saved1["actor_id"] == "__fast_travel__"
    assert saved1["telemetry"] is None
    ft1 = saved1["post_turn"]["fast_travel"]
    assert ft1["from_location_id"] == lobby.id
    assert ft1["to_location_id"] == hallway.id
    assert ft1["elapsed_minutes"] == 1
    assert ft1["prev_world_timestamp"] == "2026-06-15 14:00"
    assert ft1["new_world_timestamp"] == "2026-06-15 14:01"
    assert ft1["companion_ids"] == [comp.id]
    assert ft1["companion_names"] == ["Iris Vale"]

    b1 = repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert b1 is not None
    assert b1.active_location.id == hallway.id
    assert b1.current_world_snapshot.scene_flags == [f"At {hallway.name}"]
    assert b1.current_world_snapshot.campaign_elapsed_minutes == 1
    assert b1.current_world_snapshot.met_character_ids == [comp.id]
    assert b1.character_states[comp.id].current_location_id == hallway.id
    comp_care = b1.character_states[comp.id].care_state
    assert comp_care is not None
    assert comp_care.state_elapsed_minutes == 1
    assert b1.current_persona_turn_state is not None
    assert b1.current_persona_turn_state.physical_stance == "standing"
    assert b1.current_persona_turn_state.physical_context == ""

    # Hop 2 via sync /turns: Hallway -> Study (3m)
    edge_hs = ctx["edges"][(hallway.id, study.id)]
    res2 = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={"user_message": "I head through the Study Door.", "fast_travel_edge_id": edge_hs.id},
    )
    assert res2.status_code == 200
    assert llm_calls == []
    b2_json = res2.json()
    assert b2_json["active_location"]["id"] == study.id
    assert b2_json["current_world_snapshot"]["world_timestamp"] == "2026-06-15 14:04"
    last_turn = b2_json["active_branch_turns"][-1]
    assert last_turn["actor_id"] == "__fast_travel__"

    # Verify bookmark update rejects __fast_travel__
    bm_res = client.patch(
        f"/api/campaigns/{camp.id}/turns/{last_turn['id']}/bookmark",
        headers=headers,
        json={"is_bookmarked": True, "note": "Should fail"},
    )
    assert bm_res.status_code in (400, 422)

    # Verify minimum 1m clamp on short <=15m edges (when study -> vault is visited & open & empty)
    _set_root_posture_and_snapshot(
        repo,
        camp.id,
        uid,
        mutate_snap=lambda s: s.model_copy(
            update={"visited_location_ids": [*s.visited_location_ids, ctx["vault"].id]}
        ),
        mutate_char_states=lambda cs: {
            **cs,
            bystander.id: cs[bystander.id].model_copy(update={"current_location_id": lobby.id}),
        },
    )
    b3_pre = repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert b3_pre is not None
    res3 = simulate_fast_travel_turn(
        req=TurnSubmitRequest(user_message="Head into vault.", fast_travel_edge_id=edge_sv.id),
        effective_prose_guidance=None,
        turn_id="turn_min1m",
        next_depth=3,
        parent_turn=b3_pre.active_branch_turns[-1],
        world=ctx["world"],
        active_location=b3_pre.active_location,
        participants=[comp, bystander],
        persona_snapshot=b3_pre.campaign.persona_snapshot,
        player_state=b3_pre.current_persona_turn_state,  # type: ignore[arg-type]
        gm_unlocked_spatial=False,
    )
    assert res3.eligible and res3.plan is not None
    assert res3.plan.elapsed_minutes == 1

    # Undo latest fast-track turn cleanly restores Hallway and 14:01
    undo_res = client.delete(f"/api/campaigns/{camp.id}/turns/last", headers=headers)
    assert undo_res.status_code == 200
    b_after_undo = repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert b_after_undo is not None
    assert b_after_undo.active_location.id == hallway.id
    assert b_after_undo.current_world_snapshot.world_timestamp == "2026-06-15 14:01"


@pytest.mark.parametrize(
    ("access_mode", "expected_status", "expected_via"),
    [
        ("accessible_item", "accessible_item", "Master Keycard"),
        ("accessible_clearance", "accessible_clearance", None),
        ("branch_unlocked", "branch_unlocked", None),
        ("accessible_escort", "accessible_escort", "Escort Badge"),
    ],
)
def test_fast_track_access_variants(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    access_mode: str,
    expected_status: str,
    expected_via: str | None,
) -> None:
    client, repo, _ = api_env
    headers, uid, _ = api_user_factory(f"ft_acc_{access_mode}")
    persona_inv: list[PersonaItemInstance] = []
    comp_inv: list[str | ItemInstance] = []
    ctx = _seed_ft_campaign(
        repo,
        uid,
        with_blocked_edge=True,
        persona_inventory=persona_inv,
        companion_inventory=comp_inv,
    )
    camp = ctx["campaign"]
    lobby, hallway, study = ctx["lobby"], ctx["hallway"], ctx["study"]
    edge_lh = ctx["edges"][(lobby.id, hallway.id)]
    edge_hs = ctx["edges"][(hallway.id, study.id)]

    if access_mode == "accessible_item":
        key_item = PersonaItemInstance(
            name="Master Keycard",
            unlocks_links=[MovementLinkOverride(from_location_id=hallway.id, to_location_id=study.id)],
        )
        with repo._connect() as conn:
            root_id = camp.active_leaf_turn_id
            conn.execute(
                "UPDATE persona_turn_states SET inventory_json = ? WHERE turn_id = ?",
                (json.dumps([key_item.model_dump()]), root_id),
            )
            conn.commit()
    elif access_mode == "accessible_escort":
        badge = ItemInstance(
            name="Escort Badge",
            unlocks_links=[MovementLinkOverride(from_location_id=hallway.id, to_location_id=study.id)],
        )
        _set_root_posture_and_snapshot(
            repo,
            camp.id,
            uid,
            mutate_char_states=lambda cs: {
                **cs,
                ctx["comp"].id: cs[ctx["comp"].id].model_copy(update={"inventory": [badge]}),
            },
        )
    elif access_mode == "accessible_clearance":
        ov = MovementLinkOverride(from_location_id=hallway.id, to_location_id=study.id)
        with repo._connect() as conn:
            conn.execute(
                "UPDATE persona_turn_states SET player_bypass_blocked_links_json = ? WHERE turn_id = ?",
                (json.dumps([ov.model_dump()]), camp.active_leaf_turn_id),
            )
            conn.commit()
    elif access_mode == "branch_unlocked":
        _set_root_posture_and_snapshot(
            repo,
            camp.id,
            uid,
            mutate_snap=lambda s: s.model_copy(
                update={"edge_block_overrides": {f"{hallway.id}->{study.id}": False}}
            ),
        )

    r1 = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={"user_message": "Head east to hallway.", "fast_travel_edge_id": edge_lh.id},
    )
    assert r1.status_code == 200
    r2 = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={"user_message": "Head north to study.", "fast_travel_edge_id": edge_hs.id},
    )
    assert r2.status_code == 200
    last_turn = r2.json()["active_branch_turns"][-1]
    assert last_turn["actor_id"] == "__fast_travel__"
    ft = last_turn["post_turn"]["fast_travel"]
    assert ft["access_status"] == expected_status
    assert ft["via_item_name"] == expected_via


def test_fast_track_seamless_sse_fallbacks_for_all_ineligible_cases(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every fast-track block/bypass falls back seamlessly to Phase 1-5 on the same SSE request."""
    client, repo, _ = api_env
    headers, uid, _ = api_user_factory("ft_fallback")

    async def _fake_stream(
        campaign_id: str,
        req: TurnSubmitRequest,
        *,
        owner_id: str | None = None,
    ):
        from app.routers.campaign_routes.turn_exec.fast_travel_exec import try_execute_fast_travel_stage
        from app.schemas.turn import PostTurnStateDelta

        ctx_exec = TurnExecutionContext(campaign_id=campaign_id, req=req, owner_id=owner_id)
        async for pkt in prepare_turn_context(ctx_exec):
            yield pkt
        async for pkt in try_execute_fast_travel_stage(ctx_exec):
            yield pkt
        if ctx_exec.fast_travel_completed:
            return
        # Fallback path reached cleanly without errors!
        assert ctx_exec.parent_turn is not None
        saved = repo.save_turn_node(
            turn_id=f"turn_fb_{ctx_exec.next_depth}",
            campaign_id=campaign_id,
            parent_turn_id=ctx_exec.parent_turn.id,
            depth_index=ctx_exec.next_depth,
            user_message=req.user_message or "fallback",
            actor_id="__solo__",
            raw_prose="Normal narrated fallback turn.",
            cognition=ctx_exec.parent_turn.cognition.model_copy(update={"skipped": True}),
            pre_turn=PreTurnAnalysis(active_speaker_id="__solo__"),
            world_snapshot=ctx_exec.parent_turn.world_snapshot.model_copy(
                update={"turn_id": f"turn_fb_{ctx_exec.next_depth}"}
            ),
            character_state=None,
            recalled_items=[],
        )
        repo.update_turn_post_clerk(
            turn_id=saved.id,
            post_turn=PostTurnStateDelta(),
            updated_world_snapshot=saved.world_snapshot,
            updated_character_state=None,
        )
        yield {"event": "turn_saved", "data": saved.model_dump()}
        yield {
            "event": "phase5_complete",
            "data": {"turn": saved.model_dump(), "state_delta": {"fallback": True}},
        }

    monkeypatch.setattr(turn_streaming, "_execute_turn_stream_events", _fake_stream)

    # 1) Unvisited vault, secret edge (even unlock_lore=True), obstacles edge, blocked edge
    ctx = _seed_ft_campaign(repo, uid, with_secret_edge=True, with_obstacles_edge=True)
    camp = ctx["campaign"]
    lobby, hallway, study, vault = ctx["lobby"], ctx["hallway"], ctx["study"], ctx["vault"]
    e_lh = ctx["edges"][(lobby.id, hallway.id)]
    e_hs = ctx["edges"][(hallway.id, study.id)]
    e_sv = ctx["edges"][(study.id, vault.id)]

    # Enable GM unlock_lore=True and try secret edge -> still falls back
    repo.update_campaign_world_settings(
        camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=uid
    )
    _set_root_posture_and_snapshot(
        repo,
        camp.id,
        uid,
        mutate_snap=lambda s: s.model_copy(
            update={"active_location_id": study.id, "visited_location_ids": [lobby.id, hallway.id, study.id, vault.id]}
        ),
    )
    ev_secret = _parse_sse_events(
        client.post(
            f"/api/campaigns/{camp.id}/turns/stream",
            headers=headers,
            json={"user_message": "Try hidden panel.", "fast_travel_edge_id": e_sv.id},
        ).text
    )
    assert next(d for n, d in ev_secret if n == "turn_saved")["actor_id"] == "__solo__"

    # Unvisited destination fallback (use separate campaign or SQL reset since update_turn_post_clerk unions visited)
    root_fb = repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert root_fb is not None
    with repo._connect() as conn:
        leaf_tid = root_fb.active_branch_turns[-1].id
        conn.execute(
            "UPDATE world_state_snapshots SET active_location_id = ?, visited_location_ids_json = ? WHERE turn_id = ?",
            (lobby.id, json.dumps([lobby.id]), leaf_tid),
        )
        pov_cid = root_fb.campaign.active_pov_actor_id or root_fb.campaign.persona_character_id
        if pov_cid and pov_cid in root_fb.character_states:
            rst = root_fb.character_states[pov_cid]
            next_disc = rst.discovered_state.model_copy(update={"visited_location_ids": [lobby.id]})
            conn.execute(
                "UPDATE character_states SET current_location_id = ?, discovered_state_json = ? WHERE turn_id = ? AND character_id = ?",
                (lobby.id, next_disc.model_dump_json(), leaf_tid, pov_cid),
            )
        conn.commit()
    ev_unvis = _parse_sse_events(
        client.post(
            f"/api/campaigns/{camp.id}/turns/stream",
            headers=headers,
            json={"user_message": "Walk down corridor.", "fast_travel_edge_id": e_lh.id},
        ).text
    )
    assert next(d for n, d in ev_unvis if n == "turn_saved")["actor_id"] == "__solo__"

    # Open edge with obstacle tags fast-tracks cleanly when visited (obstacles are soft weight only)
    _set_root_posture_and_snapshot(
        repo,
        camp.id,
        uid,
        mutate_snap=lambda s: s.model_copy(
            update={"active_location_id": hallway.id, "visited_location_ids": [lobby.id, hallway.id, study.id]}
        ),
    )
    ev_obs = _parse_sse_events(
        client.post(
            f"/api/campaigns/{camp.id}/turns/stream",
            headers=headers,
            json={"user_message": "Climb over debris.", "fast_travel_edge_id": e_hs.id},
        ).text
    )
    assert next(d for n, d in ev_obs if n == "turn_saved")["actor_id"] == "__fast_travel__"

    # Pure unit checks for remaining guard reasons: request flags, blocked edge, origin occupied, ongoing appt
    base_b = repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert base_b is not None
    # Make lobby <-> hallway cleanly open & at lobby with bystander absent
    _set_root_posture_and_snapshot(
        repo,
        camp.id,
        uid,
        mutate_snap=lambda s: s.model_copy(
            update={"active_location_id": lobby.id, "visited_location_ids": [lobby.id, hallway.id]}
        ),
    )
    b_clean = repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert b_clean is not None
    pt = b_clean.active_branch_turns[-1]
    parts = [ctx["comp"], ctx["bystander"]]
    ps = b_clean.current_persona_turn_state
    assert ps is not None

    for req_override in [
        TurnSubmitRequest(user_message="Roll dice.", fast_travel_edge_id=e_lh.id, dice_mode="forced", manual_dice_override=12),
        TurnSubmitRequest(
            user_message="Whisper.",
            fast_travel_edge_id=e_lh.id,
            whispers=[CharacterWhisper(character_id=ctx["comp"].id, character_name="Iris Vale", raw_lines=["hi"])],
        ),
        TurnSubmitRequest(
            user_message="Choice.",
            fast_travel_edge_id=e_lh.id,
            character_choices={
                ctx["comp"].id: CharacterChoiceSet(options=[CharacterChoiceOption(label="Talk")])
            },
        ),
        TurnSubmitRequest(user_message="[Narrator: Dramatic lightning]", fast_travel_edge_id=e_lh.id),
        TurnSubmitRequest(user_message="Head east.", fast_travel_edge_id=e_lh.id, prose_guidance="Tense prose."),
    ]:
        r = simulate_fast_travel_turn(
            req=req_override,
            effective_prose_guidance="Dramatic" if "Narrator" in req_override.user_message else None,
            turn_id="t_flag",
            next_depth=5,
            parent_turn=pt,
            world=ctx["world"],
            active_location=lobby,
            participants=parts,
            persona_snapshot=b_clean.campaign.persona_snapshot,
            player_state=ps,
            gm_unlocked_spatial=False,
        )
        assert not r.eligible and r.fallback_reason == "request_ineligible"

    # Blocked edge without access falls back with edge_blocked
    pt_blocked = pt.model_copy(
        update={
            "world_snapshot": pt.world_snapshot.model_copy(
                update={
                    "edge_block_overrides": {f"{lobby.id}->{hallway.id}": True}
                }
            )
        }
    )
    r_blocked = simulate_fast_travel_turn(
        req=TurnSubmitRequest(user_message="Try locked corridor.", fast_travel_edge_id=e_lh.id),
        effective_prose_guidance=None,
        turn_id="t_blk",
        next_depth=5,
        parent_turn=pt_blocked,
        world=ctx["world"],
        active_location=lobby,
        participants=parts,
        persona_snapshot=b_clean.campaign.persona_snapshot,
        player_state=ps,
        gm_unlocked_spatial=False,
    )
    assert not r_blocked.eligible and r_blocked.fallback_reason == "edge_blocked"

    # Stationary non-player NPC party at origin blocks with origin_occupied
    pt_npc_party = pt.model_copy(
        update={
            "world_snapshot": pt.world_snapshot.model_copy(
                update={
                    "parties": [
                        *pt.world_snapshot.parties,
                        PartyRecord(
                            id="party_npc",
                            name="Guards",
                            member_ids=[ctx["comp"].id, ctx["bystander"].id],
                            location_id=lobby.id,
                        ),
                    ]
                }
            )
        }
    )
    r_npc_party = simulate_fast_travel_turn(
        req=TurnSubmitRequest(user_message="Leave origin.", fast_travel_edge_id=e_lh.id),
        effective_prose_guidance=None,
        turn_id="t_npcp",
        next_depth=5,
        parent_turn=pt_npc_party,
        world=ctx["world"],
        active_location=lobby,
        participants=parts,
        persona_snapshot=b_clean.campaign.persona_snapshot,
        player_state=ps,
        gm_unlocked_spatial=False,
    )
    assert not r_npc_party.eligible and r_npc_party.fallback_reason == "origin_occupied"

    # Origin ongoing appointment blocks
    pt_appt = pt.model_copy(
        update={
            "world_snapshot": pt.world_snapshot.model_copy(
                update={
                    "parties": [
                        PartyRecord(
                            id="party_user",
                            name="Player Party",
                            member_ids=[USER_PARTY_MEMBER_ID, ctx["comp"].id],
                            location_id=lobby.id,
                            movement_plan=MovementPlan(
                                appointments=[
                                    AppointmentEntry(
                                        id="a1",
                                        location_id=lobby.id,
                                        scheduled_arrival_at="2026-06-15 14:00",
                                        status="ongoing",
                                    )
                                ]
                            ),
                        )
                    ]
                }
            )
        }
    )
    r_appt = simulate_fast_travel_turn(
        req=TurnSubmitRequest(user_message="Head east.", fast_travel_edge_id=e_lh.id),
        effective_prose_guidance=None,
        turn_id="t_appt",
        next_depth=5,
        parent_turn=pt_appt,
        world=ctx["world"],
        active_location=lobby,
        participants=parts,
        persona_snapshot=b_clean.campaign.persona_snapshot,
        player_state=ps,
        gm_unlocked_spatial=False,
    )
    assert not r_appt.eligible and r_appt.fallback_reason == "ongoing_appointment"


def test_fast_track_toctou_arrival_and_world_bundled_activation(
    empty_repo: CantinaRepository,
) -> None:
    """TOCTOU mid-travel arrival aborts fast-track cleanly; dormant world_bundled locals do not block."""
    from tests.factories import seed_user

    user = seed_user(empty_repo, role="admin")
    # 1) TOCTOU arrival: Study -> Hallway (3m) starts empty, bystander arrives mid-transit at Hallway!
    ctx = _seed_ft_campaign(empty_repo, user.id, char_at_hallway=False)
    camp = ctx["campaign"]
    hallway, study = ctx["hallway"], ctx["study"]
    bystander = ctx["bystander"]
    edge_sh = ctx["edges"][(study.id, hallway.id)]

    _set_root_posture_and_snapshot(
        empty_repo,
        camp.id,
        user.id,
        mutate_snap=lambda s: s.model_copy(
            update={
                "active_location_id": study.id,
                "parties": [
                    PartyRecord(
                        id="party_user",
                        name="Player Party",
                        member_ids=[USER_PARTY_MEMBER_ID, ctx["comp"].id],
                        location_id=study.id,
                    )
                ],
            }
        ),
        mutate_char_states=lambda cs: {
            **cs,
            ctx["comp"].id: cs[ctx["comp"].id].model_copy(update={"current_location_id": study.id}),
            bystander.id: cs[bystander.id].model_copy(
                update={
                    "current_location_id": ctx["lobby"].id,
                    "movement_plan": MovementPlan(
                        mode="manual",
                        status="moving",
                        in_transit=True,
                        target_location_ids=[hallway.id],
                        route_stops=[RouteStop(location_id=hallway.id)],
                        waypoints=[ctx["lobby"].id, hallway.id],
                        leg_elapsed_minutes=0.0,
                    ),
                }
            ),
        },
    )
    b_toctou = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert b_toctou is not None and b_toctou.current_persona_turn_state is not None
    toctou_res = simulate_fast_travel_turn(
        req=TurnSubmitRequest(user_message="Head to hallway.", fast_travel_edge_id=edge_sh.id),
        effective_prose_guidance=None,
        turn_id="t_toctou",
        next_depth=2,
        parent_turn=b_toctou.active_branch_turns[-1],
        world=ctx["world"],
        active_location=study,
        participants=[ctx["comp"], bystander],
        persona_snapshot=b_toctou.campaign.persona_snapshot,
        player_state=b_toctou.current_persona_turn_state,
        gm_unlocked_spatial=False,
    )
    assert not toctou_res.eligible
    assert toctou_res.fallback_reason in ("destination_arrival", "destination_occupied")

    # 2) Dormant world_bundled at destination with library companion present -> fast-tracks!
    ctx_b = _seed_ft_campaign(empty_repo, user.id, char_at_hallway=True, bundled_local_at_dest=True)
    b_bund = empty_repo.get_campaign_state_bundle(ctx_b["campaign"].id, owner_id=user.id)
    assert b_bund is not None and b_bund.current_persona_turn_state is not None
    edge_lh_b = ctx_b["edges"][(ctx_b["lobby"].id, ctx_b["hallway"].id)]
    res_dormant = simulate_fast_travel_turn(
        req=TurnSubmitRequest(user_message="Head east.", fast_travel_edge_id=edge_lh_b.id),
        effective_prose_guidance=None,
        turn_id="t_dormant",
        next_depth=1,
        parent_turn=b_bund.active_branch_turns[-1],
        world=ctx_b["world"],
        active_location=ctx_b["lobby"],
        participants=[ctx_b["comp"], ctx_b["bystander"]],
        persona_snapshot=b_bund.campaign.persona_snapshot,
        player_state=b_bund.current_persona_turn_state,
        gm_unlocked_spatial=False,
    )
    assert res_dormant.eligible and res_dormant.plan is not None

    # 3b) Sticky world_bundled character at origin (parent_turn.actor_id == bundled.id) blocks at origin!
    with empty_repo._connect() as conn:
        conn.execute(
            "UPDATE world_state_snapshots SET active_location_id = ? WHERE turn_id = ?",
            (ctx_b["hallway"].id, b_bund.active_branch_turns[-1].id),
        )
        conn.commit()
    pt_sticky_bundled = b_bund.active_branch_turns[-1].model_copy(
        update={
            "actor_id": ctx_b["bystander"].id,
            "world_snapshot": b_bund.current_world_snapshot.model_copy(
                update={
                    "active_location_id": ctx_b["hallway"].id,
                    "parties": [
                        PartyRecord(
                            id="party_user",
                            name="Player Party",
                            member_ids=[USER_PARTY_MEMBER_ID, ctx_b["comp"].id],
                            location_id=ctx_b["hallway"].id,
                        )
                    ],
                }
            ),
            "character_states": {
                **b_bund.active_branch_turns[-1].character_states,
                ctx_b["comp"].id: b_bund.active_branch_turns[-1].character_states[ctx_b["comp"].id].model_copy(
                    update={"current_location_id": ctx_b["hallway"].id}
                ),
            },
        }
    )
    edge_hl_b = ctx_b["edges"][(ctx_b["hallway"].id, ctx_b["lobby"].id)]
    res_sticky_bundled = simulate_fast_travel_turn(
        req=TurnSubmitRequest(user_message="Head west.", fast_travel_edge_id=edge_hl_b.id),
        effective_prose_guidance=None,
        turn_id="t_sticky_origin",
        next_depth=1,
        parent_turn=pt_sticky_bundled,
        world=ctx_b["world"],
        active_location=ctx_b["hallway"],
        participants=[ctx_b["comp"], ctx_b["bystander"]],
        persona_snapshot=b_bund.campaign.persona_snapshot,
        player_state=b_bund.current_persona_turn_state,
        gm_unlocked_spatial=False,
    )
    assert not res_sticky_bundled.eligible and res_sticky_bundled.fallback_reason == "origin_occupied"

    # 3) Move companion away so solo player travels into hallway containing only world_bundled -> no_library_safety_net blocks at destination!
    pt_solo = b_bund.active_branch_turns[-1].model_copy(
        update={
            "world_snapshot": b_bund.current_world_snapshot.model_copy(update={"parties": []}),
            "character_states": {
                **b_bund.active_branch_turns[-1].character_states,
                ctx_b["comp"].id: b_bund.active_branch_turns[-1].character_states[ctx_b["comp"].id].model_copy(
                    update={"current_location_id": ctx_b["study"].id}
                ),
            },
        }
    )
    res_promoted = simulate_fast_travel_turn(
        req=TurnSubmitRequest(user_message="Head east.", fast_travel_edge_id=edge_lh_b.id),
        effective_prose_guidance=None,
        turn_id="t_safety",
        next_depth=1,
        parent_turn=pt_solo,
        world=ctx_b["world"],
        active_location=ctx_b["lobby"],
        participants=[ctx_b["comp"], ctx_b["bystander"]],
        persona_snapshot=b_bund.campaign.persona_snapshot,
        player_state=b_bund.current_persona_turn_state,
        gm_unlocked_spatial=False,
    )
    assert not res_promoted.eligible and res_promoted.fallback_reason == "destination_occupied"


def test_fast_track_missed_appointment_secret_masking_and_zcc_roundtrip(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    """Missed appointment outcomes persist CARE/history/memories with masked secret venues, and .zcc remaps."""
    client, repo, _ = api_env
    headers_u1, u1_id, _ = api_user_factory("ft_zcc_u1")
    headers_u2, u2_id, _ = api_user_factory("ft_zcc_u2")
    ctx = _seed_ft_campaign(repo, u1_id, with_secret_edge=True, char_at_hallway=False)
    camp = ctx["campaign"]
    lobby, hallway, study, vault = ctx["lobby"], ctx["hallway"], ctx["study"], ctx["vault"]
    comp, bystander = ctx["comp"], ctx["bystander"]
    edge_hs = ctx["edges"][(hallway.id, study.id)]

    # Start player + co-located companion Iris at Hallway while bystander is alone in unrevealed Vault with a player appointment expiring during 3m travel (14:00 -> 14:03)
    _set_root_posture_and_snapshot(
        repo,
        camp.id,
        u1_id,
        mutate_snap=lambda s: s.model_copy(
            update={
                "active_location_id": hallway.id,
                "parties": [
                    PartyRecord(
                        id="party_user",
                        name="Player Party",
                        member_ids=[USER_PARTY_MEMBER_ID, comp.id],
                        location_id=hallway.id,
                    )
                ],
            }
        ),
        mutate_char_states=lambda cs: {
            **cs,
            comp.id: cs[comp.id].model_copy(update={"current_location_id": hallway.id}),
            bystander.id: cs[bystander.id].model_copy(
                update={
                    "current_location_id": vault.id,
                    "movement_plan": MovementPlan(
                        appointments=[
                            AppointmentEntry(
                                id="appt_secret",
                                location_id=vault.id,
                                scheduled_arrival_at="2026-06-15 13:47",
                                arrived_at="2026-06-15 13:47",
                                grace_minutes=15,
                                status="pending",
                                meeting_with=[AppointmentAttendee(kind="player")],
                            )
                        ]
                    ),
                }
            ),
        },
    )

    res = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers_u1,
        json={"user_message": "Head into the study.", "fast_travel_edge_id": edge_hs.id},
    )
    assert res.status_code == 200
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=u1_id)
    assert bundle is not None
    ft_turn = bundle.active_branch_turns[-1]
    assert ft_turn.actor_id == "__fast_travel__"
    assert ft_turn.post_turn is not None and ft_turn.post_turn.fast_travel is not None
    notes = ft_turn.post_turn.fast_travel.missed_appointment_notes
    assert len(notes) >= 1
    # Unreachable Secret Vault name must be masked in Player Mode!
    assert all(vault.name not in n for n in notes)
    assert any("a private venue" in n for n in notes)

    # Check appointment_history persisted, bystander CARE shift applied, & memory shard indexed
    persisted_hist = repo.list_campaign_appointment_history(camp.id)
    assert len(persisted_hist) >= 1
    shards = repo.get_raw_campaign_character_memories(camp.id, bystander.id)
    assert len(shards) >= 1
    bystander_care = bundle.character_states[bystander.id].care_state
    assert bystander_care is not None
    persona_cid = bundle.campaign.persona_character_id
    assert persona_cid is not None
    user_rel = bystander_care.relations.get(persona_cid)
    assert user_rel is not None and (user_rel.grievance > 0 or user_rel.trust < 0)

    # Verify .zcc campaign export/import remaps post_turn.fast_travel IDs incl. companion_ids
    exp = client.post(
        f"/api/export/campaign/{camp.id}",
        headers=headers_u1,
        json={"timeline_scope": "full", "strip_bookmark_comments": False},
    )
    assert exp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exp.content), "r") as zf:
        assert "campaigns.json" in zf.namelist()

    ins = client.post(
        "/api/import/inspect",
        headers=headers_u2,
        files={"file": ("ft.zcc", exp.content, "application/octet-stream")},
    )
    assert ins.status_code == 200
    commit = client.post(
        "/api/import/commit",
        headers=headers_u2,
        json={"staged_token": ins.json()["staged_token"], "import_campaign_assets_as_standalone": False},
    )
    assert commit.status_code == 200
    imp_camp = repo.list_campaigns(owner_id=u2_id)[0]
    imp_bundle = repo.get_campaign_state_bundle(imp_camp.id, owner_id=u2_id)
    assert imp_bundle is not None
    imp_ft = imp_bundle.active_branch_turns[-1]
    assert imp_ft.actor_id == "__fast_travel__"
    assert imp_ft.post_turn is not None and imp_ft.post_turn.fast_travel is not None
    assert imp_ft.post_turn.fast_travel.from_location_id != hallway.id
    assert imp_ft.post_turn.fast_travel.to_location_id != study.id
    assert imp_ft.post_turn.fast_travel.edge_id != edge_hs.id
    assert len(imp_ft.post_turn.fast_travel.companion_ids) == 1
    assert imp_ft.post_turn.fast_travel.companion_ids[0] != comp.id
    assert imp_ft.post_turn.fast_travel.companion_ids[0] in imp_bundle.character_states


async def test_fast_track_context_cues_and_zone_exclusions(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    """Zone 4 <recent_transit> reaches Phase 3 and Phase 4 while __fast_travel__ is excluded from Zone 3/2."""
    client, repo, _ = api_env
    headers, uid, _ = api_user_factory("ft_ctx")
    ctx = _seed_ft_campaign(repo, uid)
    camp = ctx["campaign"]
    lobby, hallway, study = ctx["lobby"], ctx["hallway"], ctx["study"]
    e_lh = ctx["edges"][(lobby.id, hallway.id)]
    e_hs = ctx["edges"][(hallway.id, study.id)]

    # Execute 2 consecutive fast-travel hops: Lobby -> Hallway -> Study
    assert client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={"user_message": "Head east.", "fast_travel_edge_id": e_lh.id},
    ).status_code == 200
    assert client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={"user_message": "Head north.", "fast_travel_edge_id": e_hs.id},
    ).status_code == 200

    # Phase 3 context setup receives <recent_transit> inside recent_arrivals_cue
    turn_ctx = TurnExecutionContext(
        campaign_id=camp.id,
        req=TurnSubmitRequest(user_message="Look around the study."),
        owner_id=uid,
    )
    async for _pkt in prepare_turn_context(turn_ctx):
        pass
    assert turn_ctx.recent_arrivals_cue is not None
    assert "<recent_transit>" in turn_ctx.recent_arrivals_cue
    assert "Main Lobby -> East Hallway -> Private Study" in turn_ctx.recent_arrivals_cue
    assert "4 min elapsed" in turn_ctx.recent_arrivals_cue

    # Zone 4 message includes <recent_transit>, Zone 3 verbatim excludes __fast_travel__ turns,
    # and Zone 2 episodic candidate filter excludes __fast_travel__.
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert bundle is not None
    msgs = assemble_four_zone_messages(
        world=ctx["world"],
        character=ctx["comp"],
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=[],
        active_location=bundle.active_location,
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(active_speaker_id=ctx["comp"].id),
        user_message="Look around the study.",
        present_characters=[ctx["comp"]],
        recent_arrivals_cue=turn_ctx.recent_arrivals_cue,
    )
    joined = "\n".join(m["content"] for m in msgs)
    assert "<recent_transit>" in joined
    assert "Fast-track movement to" not in joined

    cognition_tail = build_cognition_recent_turns_tail(
        bundle.active_branch_turns,
        [],
        ctx["comp"].id,
        present_characters=[ctx["comp"]],
    )
    assert "Fast-track movement" not in cognition_tail


def test_fast_track_real_sse_toctou_inline_triggers_and_secret_masking(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real SSE pipeline falls back on inline whispers / search / TOCTOU arrival and masks turn_saved."""
    client, repo, _ = api_env
    headers, uid, _ = api_user_factory("ft_real_sse")
    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    ctx = _seed_ft_campaign(repo, uid, with_secret_edge=True, char_at_hallway=False)
    camp = ctx["campaign"]
    lobby, hallway, study, vault = ctx["lobby"], ctx["hallway"], ctx["study"], ctx["vault"]
    comp, bystander = ctx["comp"], ctx["bystander"]
    e_lh = ctx["edges"][(lobby.id, hallway.id)]
    e_sh = ctx["edges"][(study.id, hallway.id)]

    # 1) Player-Mode SSE turn_saved masking: secret-route bystander route/vault must not leak on turn_saved
    _set_root_posture_and_snapshot(
        repo,
        camp.id,
        uid,
        mutate_char_states=lambda cs: {
            **cs,
            bystander.id: cs[bystander.id].model_copy(
                update={
                    "current_location_id": study.id,
                    "movement_plan": MovementPlan(
                        mode="manual",
                        status="moving",
                        in_transit=False,
                        target_location_ids=[vault.id],
                        route_stops=[RouteStop(location_id=vault.id)],
                        waypoints=[study.id, vault.id],
                    ),
                }
            ),
        },
    )
    res_mask = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=headers,
        json={"user_message": "Head east to hallway.", "fast_travel_edge_id": e_lh.id},
    )
    assert res_mask.status_code == 200
    ev_mask = _parse_sse_events(res_mask.text)
    assert [n for n, _ in ev_mask] == ["turn_saved", "phase5_complete"]
    saved_ev_data = next(d for n, d in ev_mask if n == "turn_saved")
    saved_plan = saved_ev_data["character_states"][bystander.id]["movement_plan"]
    assert vault.id not in json.dumps(saved_plan)
    assert vault.name not in json.dumps(saved_ev_data)

    # 2) Inline @Character: whisper on real SSE falls back to normal Phase 1-5 turn (zero __fast_travel__)
    res_wh = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=headers,
        json={"user_message": "@Iris Vale: Stay close.", "fast_travel_edge_id": e_lh.id},
    )
    assert res_wh.status_code == 200
    ev_wh = _parse_sse_events(res_wh.text)
    saved_wh = next(d for n, d in ev_wh if n == "turn_saved")
    assert saved_wh["actor_id"] != "__fast_travel__"

    # 3) Inline /search room slash command with fast_travel_edge_id falls back on real SSE
    res_search = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=headers,
        json={"user_message": "/search sconces", "fast_travel_edge_id": e_lh.id},
    )
    assert res_search.status_code == 200
    ev_search = _parse_sse_events(res_search.text)
    saved_search = next(d for n, d in ev_search if n == "turn_saved")
    assert saved_search["actor_id"] != "__fast_travel__"

    # 4) Real SSE TOCTOU mid-travel arrival: place player at Study -> Hallway (3m) while bystander
    # arrives at Hallway (1m remaining) -> fast-track aborts seamlessly and executes Phase 1-5!
    _set_root_posture_and_snapshot(
        repo,
        camp.id,
        uid,
        mutate_snap=lambda s: s.model_copy(
            update={
                "active_location_id": study.id,
                "parties": [
                    PartyRecord(
                        id="party_user",
                        name="Player Party",
                        member_ids=[USER_PARTY_MEMBER_ID, comp.id],
                        location_id=study.id,
                    )
                ],
            }
        ),
        mutate_char_states=lambda cs: {
            **cs,
            comp.id: cs[comp.id].model_copy(update={"current_location_id": study.id}),
            bystander.id: cs[bystander.id].model_copy(
                update={
                    "current_location_id": lobby.id,
                    "movement_plan": MovementPlan(
                        mode="manual",
                        status="moving",
                        in_transit=True,
                        target_location_ids=[hallway.id],
                        route_stops=[RouteStop(location_id=hallway.id)],
                        waypoints=[lobby.id, hallway.id],
                        leg_elapsed_minutes=0.0,
                    ),
                }
            ),
        },
    )
    res_toctou = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=headers,
        json={"user_message": "Head into the East Hallway.", "fast_travel_edge_id": e_sh.id},
    )
    assert res_toctou.status_code == 200
    ev_toctou = _parse_sse_events(res_toctou.text)
    saved_toctou = next(d for n, d in ev_toctou if n == "turn_saved")
    assert saved_toctou["actor_id"] != "__fast_travel__"
    b_after = repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert b_after is not None
    # Verify no stray __fast_travel__ turn was written for that aborted step
    assert b_after.active_branch_turns[-1].id == saved_toctou["id"]
