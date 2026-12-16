"""End-to-end backend tests for lazy chapter loading, unchaptered windowing, and slim campaign bundles."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.config import ModelProfile, settings
from app.db.repository import CantinaRepository
from app.routers import campaigns as campaigns_facade
from app.routers.campaign_routes import turn_streaming
from app.routers.campaign_routes.slim_context import (
    SlimBundleRequestOptions,
    build_chapter_done_sse_payload,
    project_turn_delta_for_slim,
)
from app.schemas.affective import AffectiveCareState, RelationalEdge
from app.schemas.character import CognitionBlock
from app.schemas.party import MovementPlan, RouteStop
from app.schemas.persona import PersonaCreatePayload
from app.schemas.telemetry import (
    LlmCallTelemetry,
    PhaseTelemetrySummary,
    TurnTelemetry,
)
from app.schemas.turn import (
    CampaignTurnDelta,
    CharacterAgentDelta,
    MajorEventRecord,
    PostTurnStateDelta,
    PreTurnAnalysis,
    RecalledMemoryItem,
    SpawnedLocationProp,
    TurnNodeRecord,
)
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft
from tests.factories import seed_character, seed_world


def _make_turn_telemetry(*, phase5_cost: float = 0.0025, prose_cost: float = 0.004) -> TurnTelemetry:
    return TurnTelemetry(
        overall_status="healthy",
        total_prompt_tokens=1200,
        total_completion_tokens=320,
        usage_source="exact",
        phase5_pending=False,
        phases={
            "phase1_pre": PhaseTelemetrySummary(
                phase="phase1_pre",
                status="healthy",
                call_count=1,
                peak_prompt_tokens=300,
                total_prompt_tokens=300,
                total_completion_tokens=60,
                usage_source="exact",
                calls=[
                    LlmCallTelemetry(
                        phase="phase1_pre",
                        label="Pre-turn",
                        model="gpt-4o-mini",
                        provider_type="openai",
                        prompt_tokens=300,
                        completion_tokens=60,
                        usage_source="exact",
                        duration_ms=180,
                        cost_usd=0.001,
                    )
                ],
            ),
            "phase4_prose": PhaseTelemetrySummary(
                phase="phase4_prose",
                status="healthy",
                call_count=1,
                peak_prompt_tokens=600,
                total_prompt_tokens=600,
                total_completion_tokens=200,
                usage_source="exact",
                calls=[
                    LlmCallTelemetry(
                        phase="phase4_prose",
                        label="Prose",
                        model="gpt-4o",
                        provider_type="openai",
                        prompt_tokens=600,
                        completion_tokens=200,
                        usage_source="exact",
                        duration_ms=520,
                        cost_usd=prose_cost,
                    )
                ],
            ),
            "phase5_clerk": PhaseTelemetrySummary(
                phase="phase5_clerk",
                status="healthy",
                call_count=1,
                peak_prompt_tokens=300,
                total_prompt_tokens=300,
                total_completion_tokens=60,
                usage_source="exact",
                calls=[
                    LlmCallTelemetry(
                        phase="phase5_clerk",
                        label="Clerk",
                        model="gpt-4o-mini",
                        provider_type="openai",
                        prompt_tokens=300,
                        completion_tokens=60,
                        usage_source="exact",
                        duration_ms=210,
                        cost_usd=phase5_cost,
                    )
                ],
            ),
        },
    )


def _seed_lazy_campaign(repo: CantinaRepository, owner_id: str) -> dict[str, object]:
    world = seed_world(
        repo,
        owner_id=owner_id,
        name="Kowloon Dock",
        locations=[
            LocationNodeDraft(
                key="dock",
                name="Sluice Dock",
                summary="Wet cargo quay.",
                description="Neon rain hits steel shutters.",
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="vault",
                name="Hidden Vault",
                summary="Secret basement bunker.",
                description="A concealed vault behind the turbines.",
                is_starting_location=False,
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="dock",
                to_key="vault",
                direction_label="Down hidden grate",
                compass_direction="E",
                distance_meters=120,
                is_secret=True,
            ),
            LocationEdgeDraft(
                from_key="vault",
                to_key="dock",
                direction_label="Up ladder",
                compass_direction="W",
                distance_meters=120,
                is_secret=True,
            ),
        ],
    )
    dock = next(loc for loc in world.locations if loc.name == "Sluice Dock")
    vault = next(loc for loc in world.locations if loc.name == "Hidden Vault")

    char = seed_character(repo, owner_id=owner_id, world_id=world.id, name="Kira Vance")
    persona = repo.create_persona(
        PersonaCreatePayload(
            name="Deckard Zero",
            pronouns="he/him",
            tagline="Auditor",
            persona_bio="Quiet investigator.",
            tags=["auditor"],
        ),
        owner_id=owner_id,
    )
    campaign = repo.create_campaign(
        name="Neon Sluice",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        opening_prose="*Rain streaks across the glass.*",
        owner_id=owner_id,
    )
    full_init = repo.get_campaign_state_bundle(campaign.id, owner_id=owner_id)
    root = full_init.active_branch_turns[0]
    turns: list[TurnNodeRecord] = [root]
    parent = root

    for i in range(1, 25):
        tid = f"turn_{i}"
        base_cs = parent.character_state.model_copy(
            update={
                "turn_id": tid,
                "mood_label": f"alert-{i}",
                "care_state": AffectiveCareState(
                    active_emotion="happy",
                    outward_demeanor="Guarded",
                    relations={
                        "user": RelationalEdge(
                            target_id="user",
                            warmth=round(0.1 + i * 0.02, 3),
                            trust=0.25,
                            respect=0.4,
                            power=0.0,
                            grievance=0.0,
                            obligation=0.0,
                            episodic_note=f"Bond note turn {i}",
                        )
                    },
                ),
            }
        )
        # Put a MajorEvent and secret offscreen movement / hidden prop inside Chapter 1 (turn_2..turn_4)
        post_turn: PostTurnStateDelta | None = None
        spawned_props: list[SpawnedLocationProp] = []
        if i in (3, 4):
            base_cs = base_cs.model_copy(
                update={
                    "movement_plan": MovementPlan(
                        mode="manual",
                        target_location_ids=[vault.id],
                        route_stops=[RouteStop(location_id=vault.id)],
                    )
                }
            )
        if i == 2:
            post_turn = PostTurnStateDelta(
                elapsed_minutes=10,
                transition_type="stay",
                scene_flags_updated=[],
                major_event=MajorEventRecord(
                    id="me_1",
                    turn_id=tid,
                    scope="world",
                    date_label="Day 1",
                    title="Sluice Gate Sabotaged",
                    summary="Someone blew the locks.",
                    keywords=["sluice", "sabotage"],
                ),
            )
        elif i == 4:
            post_turn = PostTurnStateDelta(
                elapsed_minutes=5,
                transition_type="stay",
                scene_flags_updated=[],
                character_deltas={
                    char.id: CharacterAgentDelta(
                        location_transition="moved_away",
                        target_location_id=vault.id,
                    )
                },
            )
            spawned_props = [
                SpawnedLocationProp(
                    id="sp_sec",
                    location_id=dock.id,
                    name="Hidden Key",
                    description="Secret key",
                    is_hidden=True,
                )
            ]
        elif i == 5:
            base_cs = base_cs.model_copy(update={"current_location_id": dock.id})

        saved = repo.save_turn_node(
            turn_id=tid,
            campaign_id=campaign.id,
            parent_turn_id=parent.id,
            depth_index=i,
            user_message=f"Turn {i} prompt",
            actor_id=char.id,
            raw_prose=f"*Beat {i} prose.*",
            cognition=CognitionBlock(
                recall=f"Recall {i}",
                feeling="Focused",
                valence=0.1,
                arousal=0.4,
                want="Investigate",
                plan="Observe",
            ),
            pre_turn=PreTurnAnalysis(
                user_sentiment="curious",
                subtext_interpretation=f"Subtext {i}",
                mentioned_entities=[],
                memory_search_queries=[],
                spatial_intent="stay",
            ),
            post_turn=post_turn,
            world_snapshot=parent.world_snapshot.model_copy(
                update={
                    "turn_id": tid,
                    "world_timestamp": f"Day 1 20:{i:02d}",
                    "spawned_props": spawned_props,
                }
            ),
            character_state=base_cs,
            recalled_items=[
                RecalledMemoryItem(
                    id=f"mem_{i}",
                    source_type="lore",
                    title=f"Secret Ledger {i}",
                    content=f"Recovered shard {i}",
                    score=0.91,
                )
            ],
            telemetry=_make_turn_telemetry(),
        )
        turns.append(saved)
        parent = saved

    # Save an off-branch swipe sibling off turn_2
    alt_cs = turns[2].character_state.model_copy(update={"turn_id": "turn_alt_swipe"})
    alt_turn = repo.save_turn_node(
        turn_id="turn_alt_swipe",
        campaign_id=campaign.id,
        parent_turn_id=turns[2].id,
        depth_index=3,
        user_message="Alternate swipe beat",
        actor_id=char.id,
        raw_prose="*Alternate reality.*",
        cognition=turns[3].cognition,
        pre_turn=turns[3].pre_turn,
        world_snapshot=turns[3].world_snapshot.model_copy(update={"turn_id": "turn_alt_swipe"}),
        character_state=alt_cs,
        recalled_items=[],
        telemetry=_make_turn_telemetry(),
    )

    # Restore active leaf to turn_24
    repo.checkout_turn_branch(campaign.id, turns[-1].id, owner_id=owner_id)

    # Create Chapter 1 (turn_0..turn_5) with full prose
    ch1, _ = repo.chapters.create_campaign_chapter(
        campaign.id,
        end_turn_id=turns[5].id,
        title="The Canal Audit",
        summary="Deckard reaches the quay and unlocks Chapter 1.",
        novel_prose="# Chapter 1 Prose\n\nLong novelization body here.",
        generate=False,
        owner_id=owner_id,
    )

    return {
        "campaign": repo.get_campaign(campaign.id, owner_id=owner_id),
        "char": char,
        "turns": turns,
        "alt_turn": alt_turn,
        "chapter": ch1,
        "dock": dock,
        "vault": vault,
    }


def test_slim_bundle_endpoints_windowing_masking_and_backward_compat(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("lazy_turns_user")
    seeded = _seed_lazy_campaign(repo, user_id)
    camp_id = seeded["campaign"].id  # type: ignore[attr-defined]
    char = seeded["char"]  # type: ignore[assignment]
    turns: list[TurnNodeRecord] = seeded["turns"]  # type: ignore[assignment]
    ch1 = seeded["chapter"]  # type: ignore[attr-defined]

    # 1. Backward compatibility: without header returns full bundle
    resp_full = client.get(f"/api/campaigns/{camp_id}/state", headers=headers)
    assert resp_full.status_code == 200
    full_data = resp_full.json()
    assert full_data["bundle_mode"] == "full"
    assert len(full_data["active_branch_turns"]) == 25
    assert len(full_data["all_turn_nodes"]) == 26
    assert "Long novelization body here." in full_data["chapters"][0]["novel_prose"]

    # 2. Slim header returns lightweight index, windowed unchaptered tail, and slimmed older turns
    slim_headers = {
        **headers,
        "X-Cantina-Bundle-Mode": "slim",
        "X-Cantina-Unchaptered-Limit": "15",
    }
    resp_slim = client.get(f"/api/campaigns/{camp_id}/state", headers=slim_headers)
    assert resp_slim.status_code == 200
    slim_data = resp_slim.json()
    assert slim_data["bundle_mode"] == "slim"
    assert slim_data["all_turn_nodes"] == []
    assert len(slim_data["turn_tree"]) == 26
    active_tree_count = sum(1 for n in slim_data["turn_tree"] if n["is_on_active_branch"])
    assert active_tree_count == 25
    assert slim_data["turn_tree"][0]["pov_actor_id"] is not None

    # Unchaptered turns are turn_6..turn_24 (19 turns); limit=15 loads turn_10..turn_24
    branch_turns = slim_data["active_branch_turns"]
    assert [t["id"] for t in branch_turns] == [f"turn_{i}" for i in range(10, 25)]
    win = slim_data["turn_window"]
    assert win["unchaptered_total_count"] == 19
    assert win["loaded_unchaptered_count"] == 15
    assert win["hidden_unchaptered_count"] == 4
    assert win["oldest_loaded_turn_id"] == "turn_10"
    assert win["has_more_earlier"] is True

    # Older loaded turns are slim; newest 2 stay full
    p_char_id = full_data["campaign"]["persona_character_id"]
    assert p_char_id is not None
    older_turn = branch_turns[0]
    assert older_turn["id"] == "turn_10"
    assert older_turn["is_slim"] is True
    assert older_turn["character_state"] is None
    assert set(older_turn["character_states"].keys()) == {char.id, p_char_id}
    for cid in (char.id, p_char_id):
        older_stub = older_turn["character_states"][cid]
        assert older_stub["character_id"] == cid
        assert older_stub["current_location_id"] == seeded["dock"].id  # type: ignore[attr-defined]
        assert older_stub["join_meta"] is None
        assert older_stub["movement_plan"] is None
        assert older_stub["care_state"] is None
        assert older_stub["relationship_notes"] == {}
        assert older_stub["discovered_state"] == {
            "visited_location_ids": [],
            "visited_container_ids": [],
            "revealed_lore_ids": [],
            "revealed_edge_ids": [],
            "revealed_prop_ids": [],
            "met_character_ids": [],
        }
        assert older_stub["actor_disclosures"] == {}
        assert older_stub["equipped"] == []
        assert older_stub["inventory"] == []
    assert older_turn["recalled_items"] == []
    assert older_turn["recalled_items_count"] == 1
    assert older_turn["speaker_display"]["active_emotion"] == "happy"
    assert older_turn["telemetry"]["paid_call_count"] == 3
    assert abs(older_turn["telemetry"]["total_cost_usd"] - 0.0075) < 1e-9
    assert "phase5_clerk" not in older_turn["telemetry"]["phases"]
    assert "phase4_prose" in older_turn["telemetry"]["phases"]

    for recent_turn in branch_turns[-2:]:
        assert recent_turn["is_slim"] is False
        assert recent_turn["character_state"] is not None
        assert len(recent_turn["recalled_items"]) == 1

    # Closed-chapter Major Event is projected into active_branch_major_events
    assert len(slim_data["active_branch_major_events"]) == 1
    assert slim_data["active_branch_major_events"][0]["turn_id"] == "turn_2"
    assert slim_data["active_branch_major_events"][0]["major_event"]["title"] == "Sluice Gate Sabotaged"

    # Chapter prose omitted in slim bundle with metadata preserved
    assert len(slim_data["chapters"]) == 1
    assert slim_data["chapters"][0]["novel_prose"] == ""
    assert slim_data["chapters"][0]["prose_loaded"] is False
    assert slim_data["chapters"][0]["has_prose"] is True

    # 3. Lazy chapter turns + Player Mode masking (unlock_lore=False masks vault transition)
    r_ch_turns = client.get(
        f"/api/campaigns/{camp_id}/chapters/{ch1.id}/turns",
        headers=headers,
    )
    assert r_ch_turns.status_code == 200
    ch_turns_body = r_ch_turns.json()
    assert ch_turns_body["chapter_id"] == ch1.id
    assert [t["depth_index"] for t in ch_turns_body["turns"]] == [0, 1, 2, 3, 4, 5]
    assert all(t["is_slim"] is True for t in ch_turns_body["turns"])
    t4_player = ch_turns_body["turns"][4]
    assert t4_player["world_snapshot"]["spawned_props"] == []

    # 4. Lazy unchaptered window pagination & through_turn_id jump
    r_win_page = client.get(
        f"/api/campaigns/{camp_id}/turns/window",
        params={"before_turn_id": "turn_10", "limit": 2},
        headers=headers,
    )
    assert r_win_page.status_code == 200
    assert [t["id"] for t in r_win_page.json()["turns"]] == ["turn_8", "turn_9"]
    assert r_win_page.json()["turn_window"]["hidden_unchaptered_count"] == 2
    assert r_win_page.json()["turn_window"]["has_more_earlier"] is True

    r_win_jump = client.get(
        f"/api/campaigns/{camp_id}/turns/window",
        params={"before_turn_id": "turn_10", "through_turn_id": "turn_6"},
        headers=headers,
    )
    assert r_win_jump.status_code == 200
    assert [t["id"] for t in r_win_jump.json()["turns"]] == ["turn_6", "turn_7", "turn_8", "turn_9"]
    assert r_win_jump.json()["turn_window"]["hidden_unchaptered_count"] == 0
    assert r_win_jump.json()["turn_window"]["has_more_earlier"] is False

    # 5. Lazy turn inspection detail + parent snapshots + Player Mode masking
    r_detail = client.get(f"/api/campaigns/{camp_id}/turns/turn_4/detail", headers=headers)
    assert r_detail.status_code == 200
    detail = r_detail.json()
    assert detail["turn"]["id"] == "turn_4"
    assert detail["turn"]["is_slim"] is False
    assert len(detail["turn"]["recalled_items"]) == 1
    assert detail["parent_world_snapshot"]["turn_id"] == "turn_3"
    assert char.id in detail["parent_character_states"]
    assert detail["turn"]["world_snapshot"]["spawned_props"] == []
    assert detail["turn"]["character_state"]["movement_plan"]["target_location_ids"] == []
    assert detail["parent_character_states"][char.id]["movement_plan"]["target_location_ids"] == []

    # Enable GM Mode (unlock_lore=True) -> detail and chapter turns reveal vault target & hidden prop
    r_unlock = client.patch(
        f"/api/campaigns/{camp_id}/world-settings",
        headers=headers,
        json={"unlock_lore": True},
    )
    assert r_unlock.status_code == 200
    r_detail_gm = client.get(f"/api/campaigns/{camp_id}/turns/turn_4/detail", headers=headers)
    assert r_detail_gm.status_code == 200
    gm_detail = r_detail_gm.json()
    assert [sp["id"] for sp in gm_detail["turn"]["world_snapshot"]["spawned_props"]] == ["sp_sec"]
    assert gm_detail["turn"]["character_state"]["movement_plan"]["target_location_ids"] == [
        seeded["vault"].id  # type: ignore[attr-defined]
    ]
    assert gm_detail["parent_character_states"][char.id]["movement_plan"]["target_location_ids"] == [
        seeded["vault"].id  # type: ignore[attr-defined]
    ]

    # 6. Export Markdown route ordering & single-chapter prose endpoint
    r_export = client.get(
        f"/api/campaigns/{camp_id}/chapters/export-markdown",
        headers=headers,
    )
    assert r_export.status_code == 200
    assert "Long novelization body here." in r_export.json()["markdown"]
    assert r_export.json()["filename"].endswith(".md")

    r_single_ch = client.get(
        f"/api/campaigns/{camp_id}/chapters/{ch1.id}",
        headers=headers,
    )
    assert r_single_ch.status_code == 200
    assert r_single_ch.json()["prose_loaded"] is True
    assert r_single_ch.json()["has_prose"] is True
    assert "Long novelization body here." in r_single_ch.json()["novel_prose"]

    # 7. Bond history endpoint
    persona_char_id = seeded["campaign"].persona_character_id or "user"  # type: ignore[attr-defined]
    r_bond = client.get(
        f"/api/campaigns/{camp_id}/characters/{char.id}/bond-history",
        headers=headers,
    )
    assert r_bond.status_code == 200
    pts = r_bond.json()["series_by_target"][persona_char_id]
    assert len(pts) == 25
    assert pts[0]["depth_index"] == 0
    assert pts[1]["turn_id"] == "turn_1"
    assert pts[-1]["turn_id"] == "turn_24"
    assert pts[-1]["episodic_note"] == "Bond note turn 24"

    # 8. Nested `.bundle` slimming parity (POST /chapters) & SSE projection helpers
    r_post_ch = client.post(
        f"/api/campaigns/{camp_id}/chapters",
        headers=slim_headers,
        json={"end_turn_id": turns[8].id, "title": "Chapter 2", "generate": False},
    )
    assert r_post_ch.status_code == 200
    post_body = r_post_ch.json()
    assert post_body["bundle"]["bundle_mode"] == "slim"
    assert all(
        ch["prose_loaded"] is False and ch["novel_prose"] == ""
        for ch in post_body["bundle"]["chapters"]
    )
    loaded_ids = {t["id"] for t in post_body["bundle"]["active_branch_turns"]}
    assert "turn_8" not in loaded_ids

    full_bundle = repo.get_campaign_state_bundle(camp_id, owner_id=user_id)
    delta = CampaignTurnDelta(
        campaign=full_bundle.campaign,
        turn=full_bundle.active_branch_turns[-1],
        current_world_snapshot=full_bundle.current_world_snapshot,
        current_character_state=full_bundle.current_character_state,
        character_states=full_bundle.character_states,
        character_records=full_bundle.character_records,
        present_character_ids=full_bundle.present_character_ids,
        active_location=full_bundle.active_location,
        neighbor_locations=full_bundle.neighbor_locations,
        visible_locations=full_bundle.visible_locations,
        episodic_chunks=full_bundle.episodic_chunks,
        chapters=full_bundle.chapters,
    )
    slim_delta = project_turn_delta_for_slim(
        delta, SlimBundleRequestOptions(slim=True, unchaptered_limit=15)
    )
    assert slim_delta.chapters[0].novel_prose == ""
    assert slim_delta.chapters[0].prose_loaded is False

    sse_done = build_chapter_done_sse_payload(
        full_bundle,
        ch1.id,
        SlimBundleRequestOptions(slim=True, unchaptered_limit=15),
    )
    assert sse_done["chapter_id"] == ch1.id
    assert "Long novelization body here." in sse_done["chapter"]["novel_prose"]  # type: ignore[index]
    assert sse_done["bundle"]["bundle_mode"] == "slim"  # type: ignore[index]


def test_lazy_endpoints_cross_user_and_cross_campaign_isolation(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    """Another user receives 404 on all lazy endpoints, and cross-campaign turn_id returns 404."""
    client, repo, _ = api_env
    headers_a, user_a, _ = api_user_factory("lazy_owner_a")
    headers_b, _user_b, _ = api_user_factory("lazy_intruder_b")

    seeded_a = _seed_lazy_campaign(repo, user_a)
    camp_a = seeded_a["campaign"].id  # type: ignore[attr-defined]
    ch_a = seeded_a["chapter"].id  # type: ignore[attr-defined]
    char_a = seeded_a["char"].id  # type: ignore[attr-defined]
    turn_a = seeded_a["turns"][4].id  # type: ignore[index]

    world_2 = seed_world(repo, owner_id=user_a, name="Other Harbor")
    char_2 = seed_character(repo, owner_id=user_a, world_id=world_2.id, name="Other Char")
    camp_2 = repo.create_campaign(
        name="Other Campaign",
        world_id=world_2.id,
        character_id=char_2.id,
        opening_prose="*Harbor fog.*",
        owner_id=user_a,
    )
    camp_2_bundle = repo.get_campaign_state_bundle(camp_2.id, owner_id=user_a)
    camp_2_turn_id = camp_2_bundle.active_branch_turns[0].id

    # Intruder B gets 404 on every new lazy endpoint
    for method, url in [
        ("GET", f"/api/campaigns/{camp_a}/chapters/{ch_a}/turns"),
        ("GET", f"/api/campaigns/{camp_a}/turns/window"),
        ("GET", f"/api/campaigns/{camp_a}/turns/{turn_a}/detail"),
        ("GET", f"/api/campaigns/{camp_a}/chapters/{ch_a}"),
        ("GET", f"/api/campaigns/{camp_a}/chapters/export-markdown"),
        ("GET", f"/api/campaigns/{camp_a}/characters/{char_a}/bond-history"),
    ]:
        res = client.request(method, url, headers=headers_b)
        assert res.status_code == 404, f"Expected 404 on {url} for non-owner, got {res.status_code}"

    # Owner A cannot inspect camp_2's turn through camp_a's /detail endpoint
    r_cross = client.get(
        f"/api/campaigns/{camp_a}/turns/{camp_2_turn_id}/detail",
        headers=headers_a,
    )
    assert r_cross.status_code == 404


def test_closed_chapter_containing_newest_turns_and_nested_world_lore_slimming(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    """Newest 2 turns stay full inside a leaf-closing chapter, and nested .bundle routes honor slim header."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("lazy_leaf_ch_user")
    seeded = _seed_lazy_campaign(repo, user_id)
    camp_id = seeded["campaign"].id  # type: ignore[attr-defined]
    turns: list[TurnNodeRecord] = seeded["turns"]  # type: ignore[assignment]

    # Close a second chapter right up to active_leaf_turn_id (turn_6..turn_24)
    ch2, _ = repo.chapters.create_campaign_chapter(
        camp_id,
        end_turn_id=turns[-1].id,
        title="Chapter 2 Leaf",
        summary="Covers through the active leaf.",
        novel_prose="Chapter 2 prose.",
        generate=False,
        owner_id=user_id,
    )
    r_ch2_turns = client.get(
        f"/api/campaigns/{camp_id}/chapters/{ch2.id}/turns",
        headers=headers,
    )
    assert r_ch2_turns.status_code == 200
    ch2_turns = r_ch2_turns.json()["turns"]
    assert len(ch2_turns) == 19
    assert all(t["is_slim"] is True for t in ch2_turns[:-2])
    for newest in ch2_turns[-2:]:
        assert newest["is_slim"] is False
        assert newest["character_state"] is not None
        assert len(newest["recalled_items"]) == 1

    # Nested .bundle slimming parity on CampaignWorldLoreEntryUpsertResponse
    slim_headers = {
        **headers,
        "X-Cantina-Bundle-Mode": "slim",
        "X-Cantina-Unchaptered-Limit": "15",
    }
    r_lore = client.post(
        f"/api/campaigns/{camp_id}/lore/entries",
        headers=slim_headers,
        json={
            "draft": {
                "title": "Harbor Ledger",
                "category": "faction",
                "content": "Docked entries updated at midnight.",
                "entity_tags": ["harbor", "ledger"],
            }
        },
    )
    assert r_lore.status_code == 200
    lore_body = r_lore.json()
    assert lore_body["bundle"]["bundle_mode"] == "slim"
    assert lore_body["bundle"]["all_turn_nodes"] == []


def test_sse_turns_stream_slims_phase5_complete_bundle_delta(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Live POST /turns/stream preserves slim request context across StreamingResponse and projects phase5_complete."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("lazy_sse_admin", role="admin")
    p_resp = client.post(
        "/api/providers",
        headers=headers,
        json={
            "name": "LazySseOllama",
            "type": "ollama",
            "scope": "system",
            "color": "cyan",
            "is_enabled": True,
            "settings": {"base_url": "http://127.0.0.1:11434"},
        },
    )
    assert p_resp.status_code == 201
    pid = p_resp.json()["id"]
    prof = ModelProfile(
        provider_type="ollama",
        provider_id=pid,
        model="lazy-test-model",
        temperature=0.7,
        max_tokens=512,
        context_limit=8192,
    )
    monkeypatch.setattr(settings, "actor_profile", prof)
    monkeypatch.setattr(settings, "clerk_profile", prof)

    seeded = _seed_lazy_campaign(repo, user_id)
    camp_id = seeded["campaign"].id  # type: ignore[attr-defined]
    char = seeded["char"]  # type: ignore[assignment]

    async def fake_phase1(**kwargs: Any) -> PreTurnAnalysis:
        return PreTurnAnalysis(active_speaker_id=char.id)

    async def fake_phase3(**kwargs: Any) -> dict[str, CognitionBlock]:
        return {char.id: CognitionBlock()}

    async def fake_phase4(**kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        yield {"event": "prose_delta", "data": {"delta": "SSE turn prose."}}
        yield {
            "event": "actor_finished",
            "data": {"cognition": CognitionBlock().model_dump(), "raw_prose": "SSE turn prose."},
        }

    async def fake_phase5(**kwargs: Any) -> tuple[Any, list[Any]]:
        return kwargs["completed_turn"], []

    for mod in (campaigns_facade, turn_streaming):
        monkeypatch.setattr(mod, "run_phase1_pre_analysis", fake_phase1)
        monkeypatch.setattr(mod, "run_phase3_multi_cognition", fake_phase3)
        monkeypatch.setattr(mod, "stream_phase4_prose", fake_phase4)
        monkeypatch.setattr(mod, "run_phase5_post_turn_clerk", fake_phase5)

    def _parse_phase5_complete(sse_text: str) -> dict[str, Any]:
        for block in sse_text.split("\n\n"):
            lines = block.strip().splitlines()
            if any(line.strip() == "event: phase5_complete" for line in lines):
                data_lines = [line[len("data:"):].strip() for line in lines if line.startswith("data:")]
                if data_lines:
                    return json.loads("".join(data_lines))
        raise AssertionError(f"Missing phase5_complete event in SSE stream:\n{sse_text}")

    slim_headers = {
        **headers,
        "X-Cantina-Bundle-Mode": "slim",
        "X-Cantina-Unchaptered-Limit": "15",
    }
    r_slim_stream = client.post(
        f"/api/campaigns/{camp_id}/turns/stream",
        headers=slim_headers,
        json={"user_message": "Check the sluice gate."},
    )
    assert r_slim_stream.status_code == 200
    slim_complete = _parse_phase5_complete(r_slim_stream.text)
    slim_ch = slim_complete["state_delta"]["chapters"][0]
    assert slim_ch["novel_prose"] == ""
    assert slim_ch["prose_loaded"] is False
    assert slim_ch["has_prose"] is True

    # Without slim header, phase5_complete still carries full chapter prose
    r_full_stream = client.post(
        f"/api/campaigns/{camp_id}/turns/stream",
        headers=headers,
        json={"user_message": "Look down the pier."},
    )
    assert r_full_stream.status_code == 200
    full_complete = _parse_phase5_complete(r_full_stream.text)
    full_ch = full_complete["state_delta"]["chapters"][0]
    assert "Long novelization body here." in full_ch["novel_prose"]
    assert full_ch["prose_loaded"] is True


def test_slim_bundle_pov_projection_turn_tree_and_earlier_backfill(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    """Slim bundle turn_tree carries pov_actor_id, projects POV discovery & revealed_prop_ids, and earlier_backfill handles <=20 witnessed turns."""
    from app.schemas.character import BaselinePsyche, CharacterDiscoveredState
    from app.schemas.persona import PersonaAutonomousProfile
    from app.schemas.world import LocationProp

    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("slim_pov_proj_user")
    world = seed_world(
        repo,
        owner_id=user_id,
        name="Prop Harbor",
        locations=[
            LocationNodeDraft(
                key="dock",
                name="Dock",
                summary="Dock",
                description="Dock.",
                is_starting_location=True,
                props=[
                    LocationProp(
                        id="prop_secret_ledger",
                        name="Hidden Dock Ledger",
                        is_hidden=True,
                    )
                ],
            ),
            LocationNodeDraft(
                key="alley",
                name="Alley",
                summary="Alley",
                description="Alley.",
            ),
        ],
    )
    dock = next(loc for loc in world.locations if loc.name == "Dock")
    alley = next(loc for loc in world.locations if loc.name == "Alley")
    npc = seed_character(repo, owner_id=user_id, world_id=world.id, name="Vesper")
    persona = repo.create_persona(
        PersonaCreatePayload(
            name="Corvus",
            persona_bio="Inspector",
            autonomous_profile=PersonaAutonomousProfile(
                baseline_psyche=BaselinePsyche(
                    mood_label="Focused",
                    core_drive="Audit harbor",
                    core_fear="Exposure",
                    default_want="Inspect crate",
                    default_plan="Stay quiet",
                ),
                core_persona="Methodical dock inspector.",
                communication_style=["Crisp"],
            ),
        ),
        owner_id=user_id,
    )
    camp = repo.create_campaign(
        name="Slim POV Prop Run",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id,
        opening_prose="*Fog rolls in.*",
        owner_id=user_id,
    )
    assert camp.persona_character_id is not None
    p_id = camp.persona_character_id
    b0 = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    t0 = b0.active_branch_turns[-1]

    # Persona discovers prop_secret_ledger and visits alley, while Vesper only visited dock
    t1 = repo.save_turn_node(
        turn_id="slim_pov_t1",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Inspect behind the dock bollard.",
        actor_id=npc.id,
        pov_actor_id=p_id,
        raw_prose="Vesper watches you pry open the grate.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(present_character_ids=[p_id, npc.id]),
        world_snapshot=t0.world_snapshot.model_copy(
            update={
                "turn_id": "slim_pov_t1",
                "active_location_id": dock.id,
                "visited_location_ids": [dock.id, alley.id],
                "revealed_prop_ids": ["prop_secret_ledger"],
            }
        ),
        character_state=b0.character_states[npc.id].model_copy(
            update={
                "turn_id": "slim_pov_t1",
                "current_location_id": dock.id,
                "discovered_state": CharacterDiscoveredState(
                    visited_location_ids=[dock.id],
                    revealed_prop_ids=[],
                ),
            }
        ),
        extra_character_states=[
            b0.character_states[p_id].model_copy(
                update={
                    "turn_id": "slim_pov_t1",
                    "current_location_id": dock.id,
                    "discovered_state": CharacterDiscoveredState(
                        visited_location_ids=[dock.id, alley.id],
                        revealed_prop_ids=["prop_secret_ledger"],
                    ),
                }
            )
        ],
        recalled_items=[],
    )

    slim_headers = {**headers, "X-Cantina-Bundle-Mode": "slim"}
    r_persona_slim = client.get(f"/api/campaigns/{camp.id}/state", headers=slim_headers)
    assert r_persona_slim.status_code == 200
    p_slim = r_persona_slim.json()
    assert [n["pov_actor_id"] for n in p_slim["turn_tree"]] == [p_id, p_id]
    assert set(p_slim["current_world_snapshot"]["visited_location_ids"]) == {dock.id, alley.id}
    assert p_slim["current_world_snapshot"]["revealed_prop_ids"] == ["prop_secret_ledger"]
    assert [p["id"] for p in p_slim["active_location"]["props"]] == ["prop_secret_ledger"]

    # Switch POV to Vesper: slim current_world_snapshot & props project Vesper's discovered_state (prop hidden!)
    repo.switch_campaign_pov(camp.id, npc.id, skip_handover=True, owner_id=user_id)
    r_npc_slim = client.get(f"/api/campaigns/{camp.id}/state", headers=slim_headers)
    assert r_npc_slim.status_code == 200
    n_slim = r_npc_slim.json()
    assert n_slim["current_world_snapshot"]["visited_location_ids"] == [dock.id]
    assert n_slim["current_world_snapshot"]["revealed_prop_ids"] == []
    assert n_slim["active_location"]["props"] == []

    # earlier_backfill with <=20 witnessed turns (here 1 witnessed turn, recent_limit=20) still selects t1!
    backfill = repo.list_uncached_pov_replay_turns(
        camp.id, scope="earlier_backfill", recent_limit=20, owner_id=user_id
    )
    assert [t.id for t in backfill] == [t1.id]
