"""Tests for OpenRouter reasoning effort selection/step-down, empty truncation guard, and turn/chapter SSE keepalives."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.auth import get_current_user
from app.config import ModelProfile, settings
from app.db.provider_store import ProviderStore
from app.db.repository import CantinaRepository
from app.engine.llm_client import EmptyTruncatedOutputError, LLMClient
from app.engine.phase4_prose import stream_phase4_prose
from app.providers.endpoint import ResolvedEndpoint
from app.providers.openai_compat import OpenRouterProvider
from app.providers.openrouter_catalog import (
    openrouter_catalog_service,
    parse_openrouter_models_payload,
)
from app.providers.resolver import resolve_endpoint
from app.routers import campaigns as campaigns_facade
from app.routers.campaign_routes import chapter_routes, turn_streaming
from app.routers.campaign_routes.turn_exec.types import format_sse_error_event
from app.schemas.character import CharacterStateSnapshot, CognitionBlock
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import PreTurnAnalysis
from app.schemas.world import LocationNode
from tests.factories import seed_character, seed_user, seed_world


def _mock_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_name = "message"
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_line += line.split(":", 1)[1].strip()
        if data_line:
            events.append((ev_name, json.loads(data_line)))
    return events


def test_parse_openrouter_models_payload_extracts_supported_efforts() -> None:
    payload = {
        "data": [
            {
                "id": "google/gemini-4-neon",
                "context_length": 1048576,
                "supported_parameters": ["max_tokens", "reasoning"],
                "reasoning": {
                    "mandatory": True,
                    "supported_efforts": ["xhigh", "HIGH", "medium", "low"],
                    "default_effort": "medium",
                },
            },
            {
                "id": "google/gemini-3.5-flash",
                "context_length": 1048576,
                "supported_parameters": ["max_tokens", "reasoning"],
                "reasoning": {
                    "mandatory": True,
                    "supported_efforts": ["high", "medium", "low", "minimal"],
                },
            },
            {
                "id": "meta-llama/llama-3.3-70b-instruct",
                "context_length": 131072,
            },
        ]
    }
    models = parse_openrouter_models_payload(payload)
    by_id = {m.name: m for m in models}
    assert by_id["google/gemini-4-neon"].reasoning_supported_efforts == [
        "xhigh",
        "high",
        "medium",
        "low",
    ]
    assert by_id["google/gemini-3.5-flash"].reasoning_supported_efforts == [
        "high",
        "medium",
        "low",
        "minimal",
    ]
    assert by_id["meta-llama/llama-3.3-70b-instruct"].reasoning_supported_efforts == []


def test_resolve_endpoint_populates_reasoning_supported_efforts(
    empty_repo: CantinaRepository,
) -> None:
    store = ProviderStore(empty_repo.db_path)
    rec = store.create(
        name="OpenRouter",
        type="openrouter",
        scope="system",
        owner_id=None,
        color="bronze",
        is_enabled=True,
        base_url="https://openrouter.ai/api/v1",
        bearer_token="sk-or-test",
        network_restricted=False,
    )
    openrouter_catalog_service.clear()
    openrouter_catalog_service._cached_models = parse_openrouter_models_payload(
        {
            "data": [
                {
                    "id": "google/gemini-4-neon",
                    "supported_parameters": ["max_tokens", "reasoning"],
                    "reasoning": {
                        "mandatory": True,
                        "supported_efforts": ["xhigh", "high", "medium", "low"],
                    },
                }
            ]
        }
    )
    try:
        ep = resolve_endpoint(
            ModelProfile(provider_id=rec.id, model="google/gemini-4-neon"),
            user_id=None,
            role="actor",
            store=store,
        )
        assert ep is not None
        assert ep.reasoning_supported_efforts == ("xhigh", "high", "medium", "low")
    finally:
        openrouter_catalog_service.clear()


def test_openrouter_build_chat_payload_selects_lowest_supported_effort() -> None:
    provider = OpenRouterProvider()
    base = {
        "model": "google/gemini-4-neon",
        "messages": [{"role": "user", "content": "hi"}],
        "temperature": 0.8,
        "max_tokens": 1024,
        "stream": True,
        "disable_reasoning": True,
    }
    assert provider.build_chat_payload(
        **base, reasoning_supported_efforts=("xhigh", "high", "medium", "low")
    )["reasoning"] == {"effort": "low", "exclude": True}

    assert provider.build_chat_payload(
        **base, reasoning_supported_efforts=("high", "medium", "low", "minimal")
    )["reasoning"] == {"effort": "minimal", "exclude": True}

    assert provider.build_chat_payload(
        **base, reasoning_supported_efforts=("high", "minimal", "none")
    )["reasoning"] == {"effort": "none"}

    assert provider.build_chat_payload(
        **base, reasoning_supported_efforts=None
    )["reasoning"] == {"effort": "none"}

    assert provider.build_chat_payload(
        **base, reasoning_supported_efforts=("high", "medium")
    )["reasoning"] == {"exclude": True}


def test_openrouter_reasoning_step_down_ladder() -> None:
    provider = OpenRouterProvider()
    p0 = provider.build_chat_payload(
        model="custom/model",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.7,
        max_tokens=1024,
        stream=True,
        disable_reasoning=True,
    )
    assert p0["reasoning"] == {"effort": "none"}

    p1 = provider.next_bad_request_payload(p0, "unsupported effort 'none'", 0)
    assert p1 is not None and p1["reasoning"] == {"effort": "minimal", "exclude": True}

    p2 = provider.next_bad_request_payload(p1, "invalid reasoning effort minimal", 1)
    assert p2 is not None and p2["reasoning"] == {"effort": "low", "exclude": True}

    p3 = provider.next_bad_request_payload(p2, "reasoning effort not supported", 2)
    assert p3 is not None and p3["reasoning"] == {"exclude": True}

    p4 = provider.next_bad_request_payload(p3, "unknown parameter reasoning", 3)
    assert p4 is not None and "reasoning" not in p4


@pytest.mark.asyncio
async def test_stream_chat_openai_uses_catalog_effort_and_guards_empty_length_truncation() -> None:
    recorded_payloads: list[dict[str, Any]] = []
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        data = json.loads(request.read())
        recorded_payloads.append(data)
        if call_count == 1:
            # First test: empty SSE output terminating at finish_reason="length"
            sse = (
                b": OPENROUTER PROCESSING\n\n"
                b'data: {"choices":[{"delta":{},"finish_reason":"length"}],"usage":{"prompt_tokens":100,"completion_tokens":1024}}\n\n'
                b"data: [DONE]\n\n"
            )
            return httpx.Response(200, content=sse)
        # Second test: partial prose emitted before finish_reason="length"
        sse = (
            b'data: {"choices":[{"delta":{"content":"Partial prose."}}]}\n\n'
            b'data: {"choices":[{"delta":{},"finish_reason":"length"}],"usage":{"prompt_tokens":100,"completion_tokens":1024}}\n\n'
            b"data: [DONE]\n\n"
        )
        return httpx.Response(200, content=sse)

    client = LLMClient()
    client._client = _mock_client(handler)
    endpoint = ResolvedEndpoint(
        provider_id="p-or",
        type="openrouter",
        root_url="https://openrouter.ai/api/v1",
        bearer_token="sk-or-test",
        reasoning_supported_efforts=("xhigh", "high", "medium", "low"),
    )
    profile = ModelProfile(
        provider_id="p-or",
        model="google/gemini-4-neon",
        max_tokens=1024,
        resolved=endpoint,
    )

    with pytest.raises(EmptyTruncatedOutputError):
        async for _delta in client.stream_chat(
            [{"role": "user", "content": "hi"}],
            profile=profile,
            disable_reasoning=True,
        ):
            pass

    # Must NOT enter the 8-attempt retry loop and must have sent effort=low upfront
    assert call_count == 1
    assert recorded_payloads[0]["reasoning"] == {"effort": "low", "exclude": True}

    chunks: list[str] = []
    async for delta in client.stream_chat(
        [{"role": "user", "content": "hi"}],
        profile=profile,
        disable_reasoning=True,
    ):
        chunks.append(delta)
    assert "".join(chunks) == "Partial prose."


@pytest.mark.asyncio
async def test_phase4_propagates_empty_truncation_even_with_offline_fallback(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "allow_offline_fallback", True)

    async def _raise_empty_trunc(*_args: Any, **_kwargs: Any):
        raise EmptyTruncatedOutputError(
            provider_type="openrouter", model="google/gemini-4-neon", max_tokens=2048
        )
        yield ""  # pragma: no cover

    monkeypatch.setattr("app.engine.phase4_prose.llm_client.stream_chat", _raise_empty_trunc)

    user = seed_user(empty_repo)
    world = seed_world(empty_repo, owner_id=user.id, name="Hall World")
    char = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Aria")
    loc = LocationNode(id="loc_1", name="Hall", summary="A hall.", description="A hall.")
    char_state = CharacterStateSnapshot(
        turn_id="t0",
        character_id=char.id,
        current_location_id="loc_1",
        mood_label="Neutral",
        active_want="Wait",
        active_plan="Observe",
    )
    with pytest.raises(EmptyTruncatedOutputError):
        async for _item in stream_phase4_prose(
            messages=[{"role": "user", "content": "Describe"}],
            user_message="[Describe]",
            character=char,
            previous_state=char_state,
            active_location=loc,
            neighbors=[],
            recalled_items=[],
            pre_turn=PreTurnAnalysis(active_speaker_id="__narrator__"),
            is_narrator=True,
        ):
            pass


def test_format_sse_error_event_sanitizes_timeout_and_empty_truncation() -> None:
    to_frame = format_sse_error_event("camp_1", httpx.ReadTimeout("SECRET_INTERNAL_HOST"))
    assert to_frame is not None
    assert "SECRET_INTERNAL_HOST" not in to_frame
    assert "timed out waiting for the model provider" in to_frame

    trunc_frame = format_sse_error_event(
        "camp_1",
        EmptyTruncatedOutputError(
            provider_type="openrouter", model="google/gemini-4-neon", max_tokens=2048
        ),
    )
    assert trunc_frame is not None
    assert "max_tokens limit" in trunc_frame


def test_turn_and_chapter_streams_emit_keepalives_and_handle_empty_truncation(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = empty_repo
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id, name="Harbor")
    char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Nyx")
    persona = repo.create_persona(
        PersonaCreatePayload(name="Rook", tagline="Smuggler", persona_bio="Drydocks."),
        owner_id=user.id,
    )
    camp = repo.create_campaign(
        name="Harbor Run",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        opening_prose="Rain.",
        owner_id=user.id,
    )
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root = bundle.active_branch_turns[0]
    t1 = repo.save_turn_node(
        turn_id="turn_keepalive_1",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        user_message="Check the pier.",
        actor_id=char.id,
        raw_prose="*Nyx checks the pier.*",
        cognition=CognitionBlock(
            recall="At the harbor.",
            feeling="Alert",
            valence=0.0,
            arousal=0.3,
            want="Stay sharp",
            plan="Watch exits",
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="neutral",
            subtext_interpretation="Routine check",
            mentioned_entities=["Nyx"],
            memory_search_queries=[],
            spatial_intent="stay",
        ),
        world_snapshot=root.world_snapshot.model_copy(update={"turn_id": "turn_keepalive_1"}),
        character_state=root.character_state.model_copy(update={"turn_id": "turn_keepalive_1"}),
        recalled_items=[],
    )
    chapter = repo.create_campaign_chapter(
        camp.id,
        t1.id,
        owner_id=user.id,
        generate=True,
    )[0]

    monkeypatch.setattr(turn_streaming, "get_repo", lambda: repo)
    monkeypatch.setattr(campaigns_facade, "get_repo", lambda: repo)
    monkeypatch.setattr(chapter_routes, "get_repo", lambda: repo)
    monkeypatch.setattr(turn_streaming, "SSE_KEEPALIVE_INTERVAL_SECONDS", 0.02)
    monkeypatch.setattr(chapter_routes, "SSE_KEEPALIVE_INTERVAL_SECONDS", 0.02)

    async def _slow_turn_events(*_args: Any, **_kwargs: Any):
        await asyncio.sleep(0.06)
        raise EmptyTruncatedOutputError(
            provider_type="openrouter", model="google/gemini-4-neon", max_tokens=2048
        )
        yield {}  # pragma: no cover

    monkeypatch.setattr(turn_streaming, "_execute_turn_stream_events", _slow_turn_events)
    monkeypatch.setattr(campaigns_facade, "_execute_turn_stream_events", _slow_turn_events)

    async def _slow_chapter_stream(*_args: Any, **_kwargs: Any):
        await asyncio.sleep(0.06)
        yield {"event": "delta", "text": "Chapter prose."}
        yield {"event": "metadata", "title": "Ch 1", "summary": "Short summary."}
        yield {"event": "complete", "novel_prose": "Chapter prose."}

    monkeypatch.setattr(chapter_routes, "stream_chapter_novelization", _slow_chapter_stream)

    main_module.app.dependency_overrides[get_current_user] = lambda: user
    client = TestClient(main_module.app)
    try:
        resp_turn = client.post(
            f"/api/campaigns/{camp.id}/turns/stream",
            json={"user_message": "Look around"},
        )
        assert resp_turn.status_code == 200
        assert ": keepalive\n\n" in resp_turn.text
        turn_events = _parse_sse(resp_turn.text)
        err_ev = next(v["error"] for k, v in turn_events if k == "error")
        assert "max_tokens limit" in err_ev

        resp_chap = client.post(
            f"/api/campaigns/{camp.id}/chapters/{chapter.id}/generate/stream",
            json={},
        )
        assert resp_chap.status_code == 200
        assert ": keepalive\n\n" in resp_chap.text
        chap_events = _parse_sse(resp_chap.text)
        assert any(k == "done" for k, _ in chap_events)
    finally:
        main_module.app.dependency_overrides.clear()
