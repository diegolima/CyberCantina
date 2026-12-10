"""Tests for OpenRouter reasoning effort selection/step-down, empty truncation guard, and turn/chapter SSE keepalives."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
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
from app.providers.local_relay import RelayStreamUsage, local_relay_hub
from app.providers.openai_compat import OpenRouterProvider
from app.providers.openrouter_catalog import (
    openrouter_catalog_service,
    parse_openrouter_models_payload,
)
from app.providers.resolver import resolve_endpoint
from app.providers.samplers import ProseSamplerConfig
from app.routers import campaigns as campaigns_facade
from app.routers import workspace_gm as workspace_gm_router
from app.routers.campaign_routes import chapter_routes, turn_streaming
from app.routers.campaign_routes.schemas_and_gate import campaign_turn_gate
from app.routers.campaign_routes.turn_exec.types import format_sse_error_event
from app.schemas.character import CharacterStateSnapshot, CognitionBlock
from app.schemas.llm_tools import LlmToolDefinition
from app.schemas.persona import PersonaCreatePayload
from app.schemas.provider import ProviderProbeResponse
from app.schemas.turn import PreTurnAnalysis, TurnSubmitRequest
from app.schemas.workspace_gm import WorkspaceGmActiveContext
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

    # Negative case: unrelated 400 error must NOT strip or mutate reasoning
    assert provider.next_bad_request_payload(p0, "context length exceeded", 0) is None

    # Upstream "thinking" error phrasing must trigger step-down
    p_thinking = provider.next_bad_request_payload(p0, "thinking budget cannot be 0", 0)
    assert p_thinking is not None and p_thinking["reasoning"] == {"effort": "minimal", "exclude": True}


@pytest.mark.asyncio
async def test_stream_chat_and_tools_compound_retries_and_relay_empty_truncation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        data = json.loads(request.read())
        stream_payloads.append(data)
        if not data.get("stream"):
            # complete_with_tools HTTP 422 on reasoning effort -> step-down -> 200
            if data.get("reasoning", {}).get("effort") == "none":
                return httpx.Response(422, json={"error": "reasoning effort none rejected"})
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "Tool ok"}, "finish_reason": "stop"}]},
            )
        if "stream_options" in data:
            return httpx.Response(400, json={"error": "Unsupported parameter: stream_options"})
        if "reasoning" in data:
            return httpx.Response(400, json={"error": "Unsupported thinking budget"})
        if isinstance(data.get("messages", [{}])[0].get("content"), list):
            return httpx.Response(400, json={"error": "cache_control must be a string"})
        if "dry_multiplier" in data:
            return httpx.Response(422, json={"detail": "dry_multiplier unsupported"})
        if "min_p" in data or "repetition_penalty" in data:
            return httpx.Response(400, json={"error": "min_p unsupported"})
        if "frequency_penalty" in data:
            return httpx.Response(422, json={"detail": "frequency_penalty unsupported"})
        sse = (
            b'data: {"choices":[{"delta":{"content":"Compound ok"}}]}\n\n'
            b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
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
        prompt_cache_ttl="1h",
    )
    profile = ModelProfile(
        provider_id="p-or",
        model="anthropic/claude-sonnet-4",
        samplers=ProseSamplerConfig(
            preset="custom",
            min_p=0.05,
            frequency_penalty=0.1,
            repeat_penalty=1.05,
            dry_multiplier=0.5,
            dry_base=1.75,
            dry_allowed_length=2,
        ),
        resolved=endpoint,
    )
    chunks = [
        c
        async for c in client.stream_chat(
            [{"role": "system", "content": "Static"}, {"role": "user", "content": "hi"}],
            profile=profile,
            disable_reasoning=True,
            cache_breakpoints=(0,),
            apply_samplers=True,
        )
    ]
    assert "".join(chunks) == "Compound ok"
    # 1 (stream_options) + 4 (reasoning ladder) + 1 (cache_control) + 2 (OpenRouter Tier 2 & 3 samplers) = 8 retries (9 requests > old range(8))
    assert len(stream_payloads) == 9

    tool_res = await client.complete_with_tools(
        [{"role": "user", "content": "hi"}],
        tools=[LlmToolDefinition(name="ping", description="Ping", parameters={"type": "object", "properties": {}})],
        profile=profile,
        disable_reasoning=True,
    )
    assert tool_res.content == "Tool ok"

    # Relay stream_chat_relay raises EmptyTruncatedOutputError on done_reason='length' with empty text
    async def _empty_relay_stream(*_args: Any, **kwargs: Any):
        usage_out = kwargs.get("usage_out")
        assert isinstance(usage_out, list)
        usage_out.append(RelayStreamUsage(done_reason="length", prompt_tokens=10, completion_tokens=512))
        if False:
            yield ""  # pragma: no cover

    monkeypatch.setattr(local_relay_hub, "stream", _empty_relay_stream)
    relay_profile = ModelProfile(
        provider_id="p-relay",
        model="google/gemini-4-neon",
        max_tokens=512,
        resolved=ResolvedEndpoint(
            provider_id="p-relay",
            type="openrouter",
            root_url="https://openrouter.ai/api/v1",
            credential_storage="browser",
            owner_id="user_1",
        ),
    )
    with pytest.raises(EmptyTruncatedOutputError):
        async for _delta in client.stream_chat(
            [{"role": "user", "content": "hi"}],
            profile=relay_profile,
            disable_reasoning=True,
        ):
            pass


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
    assert json.loads(to_frame.split("data: ", 1)[1]) == {
        "error": (
            "The turn timed out waiting for the model provider. "
            "Try again or increase the model timeout in Settings."
        )
    }

    err = EmptyTruncatedOutputError(
        provider_type="openrouter", model="google/gemini-4-neon", max_tokens=2048
    )
    trunc_frame = format_sse_error_event("camp_1", err)
    assert trunc_frame is not None
    assert "google/gemini-4-neon" not in trunc_frame
    assert json.loads(trunc_frame.split("data: ", 1)[1]) == {"error": err.user_message}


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

        # Chapter EmptyTruncatedOutputError with allow_offline_fallback=True must NOT overwrite with fake prose
        monkeypatch.setattr(settings, "allow_offline_fallback", True)

        async def _trunc_chapter_stream(*_args: Any, **_kwargs: Any):
            raise EmptyTruncatedOutputError(
                provider_type="openrouter", model="google/gemini-4-neon", max_tokens=2048
            )
            yield {}  # pragma: no cover

        monkeypatch.setattr(chapter_routes, "stream_chapter_novelization", _trunc_chapter_stream)
        resp_chap_trunc = client.post(
            f"/api/campaigns/{camp.id}/chapters/{chapter.id}/generate/stream",
            json={},
        )
        assert resp_chap_trunc.status_code == 200
        chap_trunc_events = _parse_sse(resp_chap_trunc.text)
        assert not any(k == "done" for k, _ in chap_trunc_events)
        chap_err = next(v["detail"] for k, v in chap_trunc_events if k == "error")
        expected_msg = EmptyTruncatedOutputError(
            provider_type="openrouter", model="google/gemini-4-neon", max_tokens=2048
        ).user_message
        assert chap_err == expected_msg
        updated_bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
        updated_chap = next(c for c in updated_bundle.chapters if c.id == chapter.id)
        assert updated_chap.status == "error"
        assert updated_chap.error_message == expected_msg
        assert updated_chap.novel_prose == "Chapter prose."
    finally:
        main_module.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_turn_e2e_empty_truncation_sync_422_and_keepalive_disconnect_releases_lock(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = empty_repo
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id, name="Dock")
    char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Vex")
    camp = repo.create_campaign(
        name="Dock Run",
        world_id=world.id,
        character_id=char.id,
        opening_prose="Rain.",
        owner_id=user.id,
    )
    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    monkeypatch.setattr(turn_streaming, "get_repo", lambda: repo)
    monkeypatch.setattr(campaigns_facade, "get_repo", lambda: repo)
    monkeypatch.setattr(turn_streaming, "SSE_KEEPALIVE_INTERVAL_SECONDS", 0.02)

    async def _raise_empty_trunc(*_args: Any, **_kwargs: Any):
        raise EmptyTruncatedOutputError(
            provider_type="openrouter", model="google/gemini-4-neon", max_tokens=2048
        )
        yield ""  # pragma: no cover

    monkeypatch.setattr("app.engine.phase4_prose.llm_client.stream_chat", _raise_empty_trunc)

    # 1. Real pipeline (narrator turn) propagates EmptyTruncatedOutputError and persists NO blank turn
    main_module.app.dependency_overrides[get_current_user] = lambda: user
    client = TestClient(main_module.app)
    try:
        resp_sse = client.post(
            f"/api/campaigns/{camp.id}/turns/stream",
            json={"user_message": "[Describe the current scene]", "narrative_mode": "describe"},
        )
        assert resp_sse.status_code == 200
        err_ev = next(v["error"] for k, v in _parse_sse(resp_sse.text) if k == "error")
        expected_msg = EmptyTruncatedOutputError(
            provider_type="openrouter", model="google/gemini-4-neon", max_tokens=2048
        ).user_message
        assert err_ev == expected_msg
        assert len(repo.list_campaign_turn_nodes(camp.id)) == 1

        # 2. Sync endpoint maps EmptyTruncatedOutputError to HTTP 422 with curated detail
        resp_sync = client.post(
            f"/api/campaigns/{camp.id}/turns",
            json={"user_message": "[Describe the current scene]", "narrative_mode": "describe"},
        )
        assert resp_sync.status_code == 422
        assert resp_sync.json()["detail"] == expected_msg
    finally:
        main_module.app.dependency_overrides.clear()

    # 3. Closing keepalive-wrapped stream_campaign_turn mid-queue releases CampaignTurnGate synchronously
    started = asyncio.Event()
    closed = asyncio.Event()

    async def _blocking_turn_stream(*_args: Any, **_kwargs: Any):
        lock = campaign_turn_gate.lock_for(camp.id)
        async with lock:
            started.set()
            try:
                yield {"event": "phase1_complete", "data": {}}
                await asyncio.sleep(10)
            finally:
                closed.set()

    monkeypatch.setattr(turn_streaming, "_execute_turn_stream_events", _blocking_turn_stream)
    monkeypatch.setattr(campaigns_facade, "_execute_turn_stream_events", _blocking_turn_stream)
    resp_obj = await turn_streaming.stream_campaign_turn(
        camp.id, TurnSubmitRequest(user_message="hi"), current_user=user
    )
    body_iter = resp_obj.body_iterator
    first_chunk = await body_iter.__anext__()  # type: ignore[union-attr]
    assert "phase1_complete" in str(first_chunk)
    await asyncio.wait_for(started.wait(), timeout=1.0)
    assert campaign_turn_gate.lock_for(camp.id).locked()
    await body_iter.aclose()  # type: ignore[union-attr]
    await asyncio.wait_for(closed.wait(), timeout=1.0)
    assert not campaign_turn_gate.lock_for(camp.id).locked()


def test_gm_routes_and_workspace_gm_handle_empty_truncation_without_offline_fallback(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = empty_repo
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id, name="Harbor")
    char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Nyx")
    camp = repo.create_campaign(
        name="GM Run",
        world_id=world.id,
        character_id=char.id,
        opening_prose="Rain.",
        owner_id=user.id,
    )
    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    monkeypatch.setattr(settings, "db_path", repo.db_path)
    monkeypatch.setattr(campaigns_facade, "get_repo", lambda: repo)
    monkeypatch.setattr(workspace_gm_router, "get_repo", lambda: repo)

    prov = repo.providers.create(
        name="Local Ollama",
        type="ollama",
        scope="system",
        owner_id=None,
        color="cyan",
        is_enabled=True,
        base_url="http://localhost:11434/v1",
        bearer_token=None,
        network_restricted=False,
    )
    repo.providers.record_probe(prov.id, models=None, error_code=None, probed_at="2026-12-09T10:00:00Z")
    eff = SimpleNamespace(
        actor=ModelProfile(provider_id=prov.id, model="google/gemini-4-neon", max_tokens=1024, context_size=12288),
        clerk=ModelProfile(provider_id=prov.id, model="google/gemini-4-neon", max_tokens=1024, context_size=8192),
        chapter_actor_profile=None,
        clerk_mirrors_actor=True,
        working_memory_turns=12,
        min_working_memory_turns=4,
        lod_summary_chunks=6,
        lod_importance_bonus=2,
        zone2_budget_share_pct=45,
        recall_budget_prose_tokens=450,
        recall_budget_cognition_tokens=450,
        max_scene_flags=10,
        chapter_max_tokens=4096,
        chapter_context_size=None,
        chapter_temperature=0.7,
        gm_model_role="primary",
        gm_temperature=0.5,
        gm_max_tokens=1024,
        gm_tools_enabled=False,
    )
    monkeypatch.setattr(workspace_gm_router, "resolve_effective_models", lambda _uid: eff)

    class _EmptyTruncLlm:
        async def stream_chat(self, *_args: Any, **_kwargs: Any):
            raise EmptyTruncatedOutputError(
                provider_type="openrouter", model="google/gemini-4-neon", max_tokens=1024
            )
            yield ""  # pragma: no cover

    monkeypatch.setattr(campaigns_facade, "llm_client", _EmptyTruncLlm())
    monkeypatch.setattr(workspace_gm_router, "llm_client", _EmptyTruncLlm())

    async def _mock_probe(*_args: Any, **_kwargs: Any) -> ProviderProbeResponse:
        return ProviderProbeResponse(
            reachable=True, protocol="ollama_native", error_code=None, probed_at="2026-12-09T10:00:00Z"
        )

    monkeypatch.setattr("app.engine.workspace_gm.availability.probe_service.probe", _mock_probe)
    monkeypatch.setattr("app.engine.workspace_gm.availability.probe_service.user_limiter.check", lambda _k: None)

    main_module.app.dependency_overrides[get_current_user] = lambda: user
    client = TestClient(main_module.app)
    try:
        gm_resp = client.post(
            f"/api/campaigns/{camp.id}/gm/chat",
            json={"message": "What is happening?", "mentions": []},
        )
        assert gm_resp.status_code == 200
        gm_events = _parse_sse(gm_resp.text)
        assert not any(k == "done" for k, _ in gm_events)
        gm_err = next(v["detail"] for k, v in gm_events if k == "error")
        assert gm_err == EmptyTruncatedOutputError(
            provider_type="openrouter", model="google/gemini-4-neon", max_tokens=1024
        ).user_message

        wgm_resp = client.post(
            "/api/workspace/gm/chat",
            json={
                "message": "Summarize world",
                "active_context": WorkspaceGmActiveContext(kind="world", id=world.id, label=world.name).model_dump(),
                "mentions": [],
            },
        )
        assert wgm_resp.status_code == 200
        wgm_events = _parse_sse(wgm_resp.text)
        assert not any(k == "done" for k, _ in wgm_events)
        wgm_err = next(v["detail"] for k, v in wgm_events if k == "error")
        assert "hit the output token limit" in wgm_err
    finally:
        main_module.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_openrouter_reasoning_cache_hits_and_never_regresses_behind_catalog() -> None:
    payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        payloads.append(body)
        if isinstance(body.get("reasoning"), dict) and body["reasoning"].get("effort") == "none":
            return httpx.Response(400, json={"error": "effort=none rejected"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Reasoned ok"}, "finish_reason": "stop"}]})

    client = LLMClient()
    client._client = _mock_client(handler)

    ep_uncataloged = ResolvedEndpoint(
        provider_id="p-or-mono",
        type="openrouter",
        root_url="https://openrouter.ai/api/v1",
        bearer_token="sk-or-test",
    )
    prof1 = ModelProfile(provider_id="p-or-mono", model="google/gemini-4-neon", resolved=ep_uncataloged)

    # Turn 1: steps down effort="none" -> minimal and caches "minimal".
    assert await client.complete_text([{"role": "user", "content": "t1"}], profile=prof1, disable_reasoning=True) == "Reasoned ok"
    assert len(payloads) == 2

    # Turn 2: cached minimal starts at effort="minimal" in 1 request.
    payloads.clear()
    assert await client.complete_text([{"role": "user", "content": "t2"}], profile=prof1, disable_reasoning=True) == "Reasoned ok"
    assert len(payloads) == 1
    assert payloads[0]["reasoning"] == {"effort": "minimal", "exclude": True}

    # Turn 3: catalog updates supported_efforts=["high", "medium", "low"] -> must use deeper "low" (never step back to "minimal").
    ep_catalog = ResolvedEndpoint(
        provider_id="p-or-mono",
        type="openrouter",
        root_url="https://openrouter.ai/api/v1",
        bearer_token="sk-or-test",
        reasoning_supported_efforts=("high", "medium", "low"),
    )
    prof2 = ModelProfile(provider_id="p-or-mono", model="google/gemini-4-neon", resolved=ep_catalog)
    payloads.clear()
    assert await client.complete_text([{"role": "user", "content": "t3"}], profile=prof2, disable_reasoning=True) == "Reasoned ok"
    assert len(payloads) == 1
    assert payloads[0]["reasoning"] == {"effort": "low", "exclude": True}


@pytest.mark.asyncio
async def test_native_ollama_streaming_empty_length_truncation_raises_without_v1_fallback() -> None:
    called_paths: list[str] = []
    mode = "empty_length"

    def handler(request: httpx.Request) -> httpx.Response:
        called_paths.append(request.url.path)
        if request.url.path.endswith("/api/chat"):
            if mode == "empty_length":
                ndjson = (
                    b'{"message":{"role":"assistant","content":""},"done":false}\n'
                    b'{"message":{"role":"assistant","content":"   "},"done":true,"done_reason":"length","eval_count":512}\n'
                )
                return httpx.Response(200, content=ndjson)
            ndjson = (
                b'{"message":{"role":"assistant","content":"Partial "},"done":false}\n'
                b'{"message":{"role":"assistant","content":"native prose."},"done":true,"done_reason":"length","eval_count":512}\n'
            )
            return httpx.Response(200, content=ndjson)
        raise AssertionError(f"Unexpected fallback request to {request.url.path}")

    client = LLMClient()
    client._client = _mock_client(handler)
    ep = ResolvedEndpoint(
        provider_id="p-ollama",
        type="ollama",
        root_url="http://127.0.0.1:11434",
        bearer_token=None,
    )
    prof = ModelProfile(provider_id="p-ollama", model="qwen3:8b", max_tokens=512, resolved=ep)

    with pytest.raises(EmptyTruncatedOutputError):
        async for _chunk in client.stream_chat([{"role": "user", "content": "hi"}], profile=prof):
            pass
    assert called_paths == ["/api/chat"]

    called_paths.clear()
    mode = "non_empty_length"
    out = [chunk async for chunk in client.stream_chat([{"role": "user", "content": "hi"}], profile=prof)]
    assert "".join(out) == "Partial native prose."
    assert called_paths == ["/api/chat"]
