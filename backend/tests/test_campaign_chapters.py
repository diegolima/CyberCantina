"""End-to-end backend tests for User-Defined Campaign Chapters."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.config import ModelProfile, settings
from app.db.repository import CantinaRepository
from app.dependencies import resolve_chapter_profile, resolve_effective_models
from app.engine.chapter_novelizer import (
    ChapterTagStreamFilter,
    build_chapter_transcript_blocks,
    estimate_chapter_generation,
    strip_chapter_reasoning_tags,
)
from app.prompts import (
    ALL_PROMPT_KEYS,
    FACTORY_DEFAULT_PROMPTS,
    PROMPT_KEY_CHAPTER_METADATA,
    PROMPT_KEY_CHAPTER_NOVELIZER,
)
from app.routers import campaigns as campaigns_facade
from app.schemas.auth import UserModelSettingsPayload
from app.schemas.chapter import ChapterMetadataLLMOutput
from app.schemas.character import CognitionBlock
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import PreTurnAnalysis
from app.services.zcc_campaign_io import extract_campaign_export_bundle, ingest_campaigns_atomic
from tests.factories import seed_character, seed_world


def _parse_sse_events(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.split("\n\n"):
        if not block.strip():
            continue
        ev_name = "message"
        data_str = ""
        for line in block.split("\n"):
            if line.startswith("event:"):
                ev_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_str += line.split(":", 1)[1].strip()
        if data_str:
            events.append((ev_name, json.loads(data_str)))
    return events


def _seed_branched_campaign(
    repo: CantinaRepository,
    owner_id: str,
    *,
    num_turns: int = 4,
) -> dict[str, Any]:
    world = seed_world(repo, owner_id=owner_id, name="New Kowloon")
    char = seed_character(repo, owner_id=owner_id, world_id=world.id, name="Kira Vance")
    persona = repo.create_persona(
        PersonaCreatePayload(
            name="Deckard Zero",
            pronouns="he/him",
            tagline="Independent netrunner",
            persona_bio="Orbital auditor.",
            tags=["netrunner"],
        ),
        owner_id=owner_id,
    )
    campaign = repo.create_campaign(
        name="Sluice Run",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        opening_prose='*Rain lashes the canal shutters.* "We move in five."',
        owner_id=owner_id,
    )
    bundle = repo.get_campaign_state_bundle(campaign.id, owner_id=owner_id)
    root = bundle.active_branch_turns[0]
    parent = root
    turns = [root]

    for i in range(1, num_turns + 1):
        tid = f"turn_chap_{i}"
        is_arrival = i == 2
        t = repo.save_turn_node(
            turn_id=tid,
            campaign_id=campaign.id,
            parent_turn_id=parent.id,
            depth_index=i,
            user_message="[Enter Sluice Bay]" if is_arrival else f"Action beat {i} with Kira.",
            actor_id="__arrival__" if is_arrival else char.id,
            raw_prose=(
                ""
                if is_arrival
                else f'<think>secret thoughts</think>*Kira watches carefully on beat {i}.* "Keep moving, Deckard."'
            ),
            cognition=CognitionBlock(
                recall=f"Private secret memory {i}",
                feeling="Alert",
                valence=0.0,
                arousal=0.4,
                want="Stay sharp",
                plan="Watch exits",
            ),
            pre_turn=PreTurnAnalysis(
                user_sentiment="tense",
                subtext_interpretation=f"Beat {i}",
                mentioned_entities=["Kira"],
                memory_search_queries=[],
                spatial_intent="stay",
            ),
            world_snapshot=parent.world_snapshot.model_copy(update={"turn_id": tid}),
            character_state=parent.character_state.model_copy(update={"turn_id": tid}),
            recalled_items=[],
        )
        turns.append(t)
        parent = t

    return {
        "world": world,
        "char": char,
        "persona": persona,
        "campaign": campaign,
        "turns": turns,
    }


def test_prompt_keys_and_chapter_settings_resolution(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("chap_settings_admin", role="admin")
    assert PROMPT_KEY_CHAPTER_NOVELIZER in ALL_PROMPT_KEYS
    assert PROMPT_KEY_CHAPTER_METADATA in ALL_PROMPT_KEYS
    assert PROMPT_KEY_CHAPTER_NOVELIZER in FACTORY_DEFAULT_PROMPTS
    assert PROMPT_KEY_CHAPTER_METADATA in FACTORY_DEFAULT_PROMPTS

    monkeypatch.setattr(settings, "allow_user_model_overrides", True)
    monkeypatch.setattr(
        settings,
        "actor_profile",
        ModelProfile(model="llama3.1:8b", context_size=12288, max_tokens=1024, temperature=0.8),
    )

    eff_default = resolve_effective_models(user_id)
    chap_prof_default = resolve_chapter_profile(eff_default)
    assert chap_prof_default.max_tokens == 4096
    assert chap_prof_default.context_size == 12288  # Inherits Actor to avoid Ollama reload
    assert chap_prof_default.temperature == 0.7

    repo.save_user_model_settings(
        user_id,
        UserModelSettingsPayload(
            chapter_max_tokens=8192,
            chapter_context_size=32768,
            chapter_temperature=0.55,
        ),
    )
    eff_custom = resolve_effective_models(user_id)
    chap_prof_custom = resolve_chapter_profile(eff_custom)
    assert chap_prof_custom.max_tokens == 8192
    assert chap_prof_custom.context_size == 32768
    assert chap_prof_custom.temperature == 0.55

    resp = client.get("/api/profile/models", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["effective_chapter_max_tokens"] == 8192
    assert body["effective_chapter_context_size"] == 32768
    assert body["effective_chapter_temperature"] == 0.55


def test_chapter_contiguity_branch_isolation_and_turn_delete_guard(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("chap_branch_user")
    seeded = _seed_branched_campaign(repo, user_id, num_turns=4)
    camp_id = seeded["campaign"].id
    turns = seeded["turns"]

    # Cannot close Turn #0 alone
    r_root = client.post(
        f"/api/campaigns/{camp_id}/chapters",
        headers=headers,
        json={"end_turn_id": turns[0].id, "generate": False},
    )
    assert r_root.status_code == 409

    # Create Chapter 1 (auto-starts at Turn #0 through Turn #2)
    r1 = client.post(
        f"/api/campaigns/{camp_id}/chapters",
        headers=headers,
        json={"end_turn_id": turns[2].id, "title": "Opening Night", "generate": False},
    )
    assert r1.status_code == 200
    ch1 = r1.json()["chapter"]
    assert ch1["chapter_number"] == 1
    assert ch1["start_turn_id"] == turns[0].id
    assert ch1["end_turn_id"] == turns[2].id
    assert ch1["start_turn_depth"] == 0
    assert ch1["end_turn_depth"] == 2
    assert ch1["turn_count"] == 3
    assert ch1["is_latest_on_branch"] is True

    # Cannot create overlapping chapter ending at Turn #1
    r_overlap = client.post(
        f"/api/campaigns/{camp_id}/chapters",
        headers=headers,
        json={"end_turn_id": turns[1].id, "generate": False},
    )
    assert r_overlap.status_code == 409

    # Create Chapter 2 (auto-starts at Turn #3 through Turn #4)
    r2 = client.post(
        f"/api/campaigns/{camp_id}/chapters",
        headers=headers,
        json={"end_turn_id": turns[4].id, "title": "The Sluice", "generate": False},
    )
    assert r2.status_code == 200
    ch2 = r2.json()["chapter"]
    assert ch2["chapter_number"] == 2
    assert ch2["start_turn_id"] == turns[3].id
    assert ch2["end_turn_id"] == turns[4].id

    # Deleting the last turn (Turn #4) is blocked with 409 because it closes Chapter 2
    r_del_turn = client.delete(f"/api/campaigns/{camp_id}/turns/last", headers=headers)
    assert r_del_turn.status_code == 409

    # Cannot reopen Chapter 1 while Chapter 2 exists
    r_del_ch1 = client.delete(f"/api/campaigns/{camp_id}/chapters/{ch1['id']}", headers=headers)
    assert r_del_ch1.status_code == 409

    # Branch from Turn #2 -> Chapter 2 disappears on sibling branch, Chapter 1 remains!
    t_alt = repo.save_turn_node(
        turn_id="turn_alt_3",
        campaign_id=camp_id,
        parent_turn_id=turns[2].id,
        depth_index=3,
        user_message="Take the maintenance duct instead.",
        actor_id=seeded["char"].id,
        raw_prose="*Kira pries open the grate.*",
        cognition=turns[1].cognition,
        pre_turn=turns[1].pre_turn,
        world_snapshot=turns[2].world_snapshot.model_copy(update={"turn_id": "turn_alt_3"}),
        character_state=turns[2].character_state.model_copy(update={"turn_id": "turn_alt_3"}),
        recalled_items=[],
    )
    repo.checkout_turn_branch(camp_id, t_alt.id, owner_id=user_id)
    alt_bundle = repo.get_campaign_state_bundle(camp_id, owner_id=user_id)
    assert [c.id for c in alt_bundle.chapters] == [ch1["id"]]

    # Create independent Chapter 2 on the alt branch without colliding with main branch Chapter 2
    r_alt2 = client.post(
        f"/api/campaigns/{camp_id}/chapters",
        headers=headers,
        json={"end_turn_id": t_alt.id, "title": "Duct Escape", "generate": False},
    )
    assert r_alt2.status_code == 200
    assert r_alt2.json()["chapter"]["chapter_number"] == 2

    # Switch back to main branch (Turn #4) -> original Chapter 2 is intact
    repo.checkout_turn_branch(camp_id, turns[4].id, owner_id=user_id)
    main_bundle = repo.get_campaign_state_bundle(camp_id, owner_id=user_id)
    assert [c.title for c in main_bundle.chapters] == ["Opening Night", "The Sluice"]

    # Reopen Chapter 2 on main branch -> Turn #4 can now be deleted cleanly
    r_reopen = client.delete(f"/api/campaigns/{camp_id}/chapters/{ch2['id']}", headers=headers)
    assert r_reopen.status_code == 200
    assert len(r_reopen.json()["chapters"]) == 1
    r_del_turn_ok = client.delete(f"/api/campaigns/{camp_id}/turns/last", headers=headers)
    assert r_del_turn_ok.status_code == 200


def test_chapter_split_merge_boundary_and_manual_edit(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("chap_split_user")
    seeded = _seed_branched_campaign(repo, user_id, num_turns=4)
    camp_id = seeded["campaign"].id
    turns = seeded["turns"]

    # Close all turns #0..#4 into Chapter 1
    r1 = client.post(
        f"/api/campaigns/{camp_id}/chapters",
        headers=headers,
        json={"end_turn_id": turns[4].id, "novel_prose": "Full first draft.", "generate": False},
    )
    assert r1.status_code == 200
    ch1_id = r1.json()["chapter"]["id"]

    # Split after Turn #2 -> Chapter 1 (#0..#2) and Chapter 2 (#3..#4)
    r_split = client.post(
        f"/api/campaigns/{camp_id}/chapters/{ch1_id}/split",
        headers=headers,
        json={"split_after_turn_id": turns[2].id},
    )
    assert r_split.status_code == 200
    chaps = r_split.json()["chapters"]
    assert len(chaps) == 2
    assert (chaps[0]["start_turn_depth"], chaps[0]["end_turn_depth"]) == (0, 2)
    assert (chaps[1]["start_turn_depth"], chaps[1]["end_turn_depth"]) == (3, 4)

    # Adjust Chapter 1 boundary forward to Turn #3 -> Chapter 2 shifts to (#4..#4)
    r_bound = client.patch(
        f"/api/campaigns/{camp_id}/chapters/{chaps[0]['id']}/boundary",
        headers=headers,
        json={"end_turn_id": turns[3].id},
    )
    assert r_bound.status_code == 200
    chaps_moved = r_bound.json()["chapters"]
    assert (chaps_moved[0]["start_turn_depth"], chaps_moved[0]["end_turn_depth"]) == (0, 3)
    assert (chaps_moved[1]["start_turn_depth"], chaps_moved[1]["end_turn_depth"]) == (4, 4)

    # Edit Chapter 2 manually -> sets user_edited=True
    r_edit = client.patch(
        f"/api/campaigns/{camp_id}/chapters/{chaps_moved[1]['id']}",
        headers=headers,
        json={"title": "Finale", "summary": "A sharp turn.", "novel_prose": "Second part prose."},
    )
    assert r_edit.status_code == 200
    edited_ch2 = r_edit.json()["chapters"][1]
    assert edited_ch2["user_edited"] is True
    assert edited_ch2["status"] == "ready"

    # Merge Chapter 2 back into Chapter 1 -> single chapter #0..#4 with combined prose
    r_merge = client.post(
        f"/api/campaigns/{camp_id}/chapters/{edited_ch2['id']}/merge",
        headers=headers,
        json={"merge_with": "prev"},
    )
    assert r_merge.status_code == 200
    merged = r_merge.json()["chapters"]
    assert len(merged) == 1
    assert (merged[0]["start_turn_depth"], merged[0]["end_turn_depth"]) == (0, 4)
    assert "Full first draft." in merged[0]["novel_prose"]
    assert "Second part prose." in merged[0]["novel_prose"]
    assert merged[0]["user_edited"] is True


def test_transcript_hygiene_sse_streaming_multichunk_and_zcc_roundtrip(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("chap_stream_user")
    seeded = _seed_branched_campaign(repo, user_id, num_turns=4)
    camp_id = seeded["campaign"].id
    turns = seeded["turns"]
    bundle = repo.get_campaign_state_bundle(camp_id, owner_id=user_id)

    # Transcript hygiene: strips <think>/<cognition> and excludes private recall
    assert strip_chapter_reasoning_tags("<think>hidden</think>Visible prose < 3") == "Visible prose < 3"
    flt = ChapterTagStreamFilter()
    assert flt.feed("Hello <cog") + flt.feed("nition>secret</cognition> world!") + flt.flush() == "Hello  world!"

    blocks = build_chapter_transcript_blocks(turns, bundle)
    joined_transcript = "\n".join(b.text for b in blocks)
    assert "Private secret memory" not in joined_transcript
    assert "secret thoughts" not in joined_transcript
    assert "Deckard Zero:" in joined_transcript
    assert "Scene Transition" in joined_transcript  # __arrival__ included concisely

    # Estimate with tight budget + verbose turns forces multi-chunk mode
    verbose_turns = [
        t.model_copy(update={"raw_prose": ("Rain echoed down the iron corridor. " * 90)})
        for t in turns
    ]
    est = estimate_chapter_generation(
        verbose_turns,
        bundle,
        chapter_profile=ModelProfile(model="test-actor", context_size=4096, max_tokens=2560),
        chapter_max_tokens=2560,
    )
    assert est.will_chunk is True
    assert est.chunk_count >= 2

    # Create chapter and stream generation with fake LLM
    created = client.post(
        f"/api/campaigns/{camp_id}/chapters",
        headers=headers,
        json={"end_turn_id": turns[4].id, "generate": True},
    ).json()
    chap_id = created["chapter"]["id"]

    class _FakeLLM:
        async def stream_chat(
            self,
            messages: list[dict[str, str]],
            *,
            profile: ModelProfile | None = None,
            disable_reasoning: bool = False,
        ) -> AsyncIterator[str]:
            assert profile is not None
            assert profile.max_tokens == 4096
            assert disable_reasoning is True
            yield "<think>internal</think>Rain hammered the Sluice shutters. "
            yield "*Kira* checked the lock."

        async def complete_structured(
            self,
            messages: list[dict[str, str]],
            schema_cls: type[ChapterMetadataLLMOutput],
            *,
            profile: ModelProfile | None = None,
            max_tokens: int | None = None,
            temperature: float | None = None,
            required_properties: list[str] | None = None,
            json_schema: dict[str, Any] | None = None,
        ) -> ChapterMetadataLLMOutput:
            assert required_properties == ["title", "summary"]
            return ChapterMetadataLLMOutput(
                title="Rain at the Sluice",
                summary="Deckard and Kira slip into the Sluice bay beneath heavy rain.",
            )

    monkeypatch.setattr(campaigns_facade, "llm_client", _FakeLLM(), raising=False)
    monkeypatch.setattr("app.routers.campaign_routes.chapter_routes.llm_client", _FakeLLM())

    with client.stream(
        "POST",
        f"/api/campaigns/{camp_id}/chapters/{chap_id}/generate/stream",
        headers=headers,
        json={"pov_mode": "third_person", "length_preset": "standard"},
    ) as stream_resp:
        assert stream_resp.status_code == 200
        assert stream_resp.headers.get("cache-control") == "no-cache"
        assert stream_resp.headers.get("x-accel-buffering") == "no"
        raw_sse = stream_resp.read().decode("utf-8")

    events = _parse_sse_events(raw_sse)
    event_names = [e[0] for e in events]
    assert "token" in event_names
    assert "metadata" in event_names
    assert "done" in event_names
    done_payload = next(p for name, p in events if name == "done")
    chap_done = done_payload["bundle"]["chapters"][0]
    assert chap_done["status"] == "ready"
    assert chap_done["title"] == "Rain at the Sluice"
    assert "internal" not in chap_done["novel_prose"]
    assert "Rain hammered the Sluice shutters." in chap_done["novel_prose"]

    # Manual edit + overwrite guard check
    client.patch(
        f"/api/campaigns/{camp_id}/chapters/{chap_id}",
        headers=headers,
        json={"novel_prose": "User-edited novella prose."},
    )
    r_guard = client.post(
        f"/api/campaigns/{camp_id}/chapters/{chap_id}/generate/stream",
        headers=headers,
        json={"overwrite_user_edits": False},
    )
    assert r_guard.status_code == 409

    # .zcc campaign export -> import round-trip preserves campaign_chapters cleanly
    extracted = extract_campaign_export_bundle(repo, camp_id, owner_id=user_id)
    assert len(extracted.campaign_payload["campaign_chapters"]) == 1
    id_remap = {
        seeded["world"].id: seeded["world"].id,
        seeded["char"].id: seeded["char"].id,
        seeded["persona"].id: seeded["persona"].id,
        **{loc.id: loc.id for loc in seeded["world"].locations},
    }
    imported_names, import_errs = ingest_campaigns_atomic(
        repo,
        campaigns_data=[extracted.campaign_payload],
        user_id=user_id,
        id_remap=id_remap,
        import_as_standalone=False,
        campaign_private_world_ids=set(),
        campaign_private_char_ids=set(),
    )
    assert import_errs == []
    assert len(imported_names) == 1
    imported_camp = next(
        c for c in repo.list_campaigns(owner_id=user_id) if c.name == imported_names[0]
    )
    imported_bundle = repo.get_campaign_state_bundle(imported_camp.id, owner_id=user_id)
    assert len(imported_bundle.chapters) == 1
    assert imported_bundle.chapters[0].title == "Rain at the Sluice"
    assert imported_bundle.chapters[0].novel_prose == "User-edited novella prose."
    assert imported_bundle.chapters[0].user_edited is True
