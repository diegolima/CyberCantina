"""Comprehensive unit and API tests for Reasoning Effort controls across backend layers."""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from app.config import ModelProfile, settings
from app.dependencies import EffectiveModels, resolve_effective_models, resolve_gm_profile
from app.engine.llm.discovery_and_target import CallTarget
from app.engine.llm.transport_ollama import try_complete_text_ollama, try_stream_chat_ollama
from app.engine.llm.transport_openai import (
    complete_text_openai,
    complete_with_tools_openai,
    stream_chat_openai,
)
from app.engine.llm_client import LLMClient, _is_ollama_profile_hint
from app.engine.model_router import _derive_clerk_from_actor
from app.engine.phase1_pre import analysis as phase1_analysis
from app.engine.telemetry import TurnTelemetryCollector, telemetry_phase_scope
from app.engine.workspace_gm.config_proposal_admin import build_admin_config_proposal
from app.engine.workspace_gm.config_proposals import build_config_proposal
from app.providers.capability_cache import TransportCapabilityCache
from app.providers.endpoint import ResolvedEndpoint
from app.providers.local_relay import local_relay_hub
from app.providers.openai_compat import (
    AIHordeProvider,
    OpenAICompatProvider,
    OpenRouterProvider,
)
from app.providers.reasoning import (
    clamp_effort_to_supported,
    map_ollama_think_value,
    normalize_optional_reasoning_effort,
    normalize_reasoning_effort,
    resolve_effective_reasoning_effort,
)
from app.schemas.character import BaselinePsyche, CharacterRecord
from app.schemas.llm_tools import LlmToolDefinition
from app.schemas.telemetry import LlmCallTelemetry, TurnTelemetry
from app.schemas.turn import PreTurnLLMOutput
from app.schemas.world import LocationNode


class _SampleSchema(BaseModel):
    answer: str


def _mock_client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _make_target(
    *,
    provider_type: str = "openai_compat",
    provider_id: str | None = "prov_1",
    root_url: str = "https://api.example.com",
    supported_parameters: tuple[str, ...] | None = None,
    reasoning_supported_efforts: tuple[str, ...] | None = None,
) -> CallTarget:
    return CallTarget(
        provider_id=provider_id,
        provider_type=provider_type,
        provider_name=provider_type,
        provider_color="neutral",
        root_url=root_url,
        native_headers={},
        openai_headers={"Authorization": "Bearer test-key"},
        prompt_cache_ttl="off",
        supported_parameters=supported_parameters,
        reasoning_supported_efforts=reasoning_supported_efforts,
    )


def test_reasoning_helpers_normalization_clamping_and_ollama_mapping() -> None:
    assert normalize_reasoning_effort("  MEDIUM ") == "medium"
    assert normalize_reasoning_effort("invalid") == "auto"
    assert normalize_reasoning_effort(None) == "auto"
    assert normalize_optional_reasoning_effort(None) is None
    assert normalize_optional_reasoning_effort("HIGH") == "high"
    assert normalize_optional_reasoning_effort("bogus") is None

    # Smart-fast Auto: cloud suppress=True -> "off", cloud suppress=False -> None
    assert resolve_effective_reasoning_effort("auto", default_suppress=True, is_ollama=False) == "off"
    assert resolve_effective_reasoning_effort("auto", default_suppress=False, is_ollama=False) is None
    # Ollama Auto always defaults to "off" unless explicit
    assert resolve_effective_reasoning_effort("auto", default_suppress=True, is_ollama=True) == "off"
    assert resolve_effective_reasoning_effort("auto", default_suppress=False, is_ollama=True) == "off"
    # Explicit effort overrides both suppress flag and Ollama Auto
    assert resolve_effective_reasoning_effort("low", default_suppress=True, is_ollama=False) == "low"
    assert resolve_effective_reasoning_effort("high", default_suppress=False, is_ollama=True) == "high"
    assert resolve_effective_reasoning_effort("off", default_suppress=False, is_ollama=False) == "off"

    # Clamping & lower-tier tie breaking
    assert clamp_effort_to_supported("medium", ["low", "high"]) == "low"
    assert clamp_effort_to_supported("minimal", ["high", "medium", "low"]) == "low"
    assert clamp_effort_to_supported("high", ["medium"]) == "medium"
    assert clamp_effort_to_supported("medium", []) == "medium"

    # Ollama think mapping
    assert map_ollama_think_value(None) is None
    assert map_ollama_think_value("off") is False
    assert map_ollama_think_value("minimal") == "low"
    assert map_ollama_think_value("low") == "low"
    assert map_ollama_think_value("medium") == "medium"
    assert map_ollama_think_value("high") == "high"


def test_llm_client_adaptive_structured_floor_and_ollama_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cloud_prof = ModelProfile(
        provider_id="prov_or",
        base_url="https://openrouter.ai/api",
        model="google/gemini-3-flash",
        max_tokens=1024,
        reasoning_effort="auto",
    )
    local_prof = ModelProfile(
        provider_id=None,
        base_url="http://127.0.0.1:11434",
        model="qwen3:8b",
        max_tokens=1024,
        reasoning_effort="auto",
    )
    assert _is_ollama_profile_hint(cloud_prof) is False
    assert _is_ollama_profile_hint(local_prof) is True
    assert (
        _is_ollama_profile_hint(
            ModelProfile(
                model="m",
                resolved=ResolvedEndpoint(provider_id="p1", type="openrouter", root_url="https://openrouter.ai/api/v1"),
            )
        )
        is False
    )
    assert (
        _is_ollama_profile_hint(
            ModelProfile(
                model="m",
                resolved=ResolvedEndpoint(provider_id="p2", type="ollama", root_url="http://127.0.0.1:11434"),
            )
        )
        is True
    )
    assert (
        _is_ollama_profile_hint(
            ModelProfile(
                model="m",
                resolved=ResolvedEndpoint(provider_id="p3", type="webgpu", root_url="webgpu://browser"),
            )
        )
        is False
    )

    client = LLMClient()
    captured_calls: list[dict[str, Any]] = []

    async def fake_complete_text(
        messages: list[dict[str, str]],
        *,
        profile: ModelProfile | None = None,
        max_tokens: int | None = None,
        disable_reasoning: bool = False,
        json_schema: dict[str, Any] | None = None,
        **_kwargs: Any,
    ) -> str:
        captured_calls.append(
            {
                "max_tokens": max_tokens,
                "disable_reasoning": disable_reasoning,
                "has_schema": json_schema is not None,
            }
        )
        if len(captured_calls) == 1:
            return "not-json"
        return '{"answer": "ok"}'

    monkeypatch.setattr(client, "complete_text", fake_complete_text)

    # 1) Cloud auto + disable_reasoning=True -> effective "off" -> 2048 initial, 4096 retry
    res1 = asyncio.run(
        client.complete_structured(
            [{"role": "user", "content": "hi"}],
            _SampleSchema,
            profile=cloud_prof,
            disable_reasoning=True,
        )
    )
    assert res1.answer == "ok"
    assert [c["max_tokens"] for c in captured_calls] == [2048, 4096]

    # 2) Cloud auto + disable_reasoning=False -> provider default (None) -> 4096 initial, 6144 retry
    captured_calls.clear()
    res2 = asyncio.run(
        client.complete_structured(
            [{"role": "user", "content": "hi"}],
            _SampleSchema,
            profile=cloud_prof,
            disable_reasoning=False,
        )
    )
    assert res2.answer == "ok"
    assert [c["max_tokens"] for c in captured_calls] == [4096, 6144]

    # 3) Explicit "medium" with disable_reasoning=True -> 4096 initial
    captured_calls.clear()
    med_prof = cloud_prof.model_copy(update={"reasoning_effort": "medium"})
    asyncio.run(
        client.complete_structured(
            [{"role": "user", "content": "hi"}],
            _SampleSchema,
            profile=med_prof,
            disable_reasoning=True,
        )
    )
    assert [c["max_tokens"] for c in captured_calls] == [4096, 6144]


def test_phase1_passes_disable_reasoning_when_supported_and_skips_narrow_fake(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loc = LocationNode(id="loc_1", name="Courtyard", summary="Quiet yard.", description="Quiet yard.")
    char = CharacterRecord(
        id="c_1",
        name="Iris",
        role_title="Prefect",
        tagline="Sharp prefect",
        core_persona="Observant student prefect.",
        baseline_psyche=BaselinePsyche(
            core_drive="Order",
            core_fear="Chaos",
            default_want="Safety",
            default_plan="Patrol",
        ),
        created_at="2026-01-01T00:00:00Z",
    )

    async def narrow_complete(
        messages: Any,
        schema_cls: Any,
        profile: Any = None,
    ) -> PreTurnLLMOutput:
        assert profile is not None
        return PreTurnLLMOutput(user_sentiment="narrow-ok")

    async def wide_complete(
        messages: Any,
        schema_cls: Any,
        *,
        disable_reasoning: bool = False,
        **kwargs: Any,
    ) -> PreTurnLLMOutput:
        assert disable_reasoning is True
        return PreTurnLLMOutput(user_sentiment="wide-ok")

    class _FakeLLM:
        def __init__(self, fn: Any) -> None:
            self.complete_structured = fn

    from app.engine import phase1_pre

    for expected, fake_fn in (("narrow-ok", narrow_complete), ("wide-ok", wide_complete)):
        monkeypatch.setattr(phase1_pre, "llm_client", _FakeLLM(fake_fn))
        monkeypatch.setattr(phase1_analysis, "llm_client", _FakeLLM(fake_fn))
        out = asyncio.run(
            phase1_analysis.run_phase1_pre_analysis(
                user_message="Hello Iris",
                character=char,
                active_location=loc,
                neighbors=[],
                known_entities=[],
                present_characters=[char],
                profile=ModelProfile(model="qwen3:8b"),
            )
        )
        assert out.user_sentiment == expected


def test_clerk_mirror_preserves_clerk_reasoning_and_gm_profile_defaults(
    api_env: Any,
    api_user_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _repo, _media = api_env
    admin_h, _admin_id, _admin_tok = api_user_factory("reason_admin", role="admin")
    user_h, user_id, _tok = api_user_factory("reason_user")
    monkeypatch.setattr(settings, "allow_user_model_overrides", True)

    prov_res = client.post(
        "/api/providers",
        headers=admin_h,
        json={
            "name": "Shared Browser Ollama",
            "type": "browser_ollama",
            "scope": "system",
            "settings": {"base_url": "http://127.0.0.1:11434"},
        },
    )
    assert prov_res.status_code == 201
    sys_prov_id = prov_res.json()["id"]
    res = client.put(
        "/api/profile/models",
        headers=user_h,
        json={
            "actor_profile": {
                "provider_id": sys_prov_id,
                "model": "gpt-5",
                "reasoning_effort": "off",
            },
            "clerk_profile": {
                "provider_id": sys_prov_id,
                "model": "gpt-4o-mini",
                "reasoning_effort": "high",
            },
            "clerk_mirrors_actor": True,
            "gm_reasoning_effort": "medium",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["effective_actor_profile"]["reasoning_effort"] == "off"
    assert body["effective_clerk_profile"]["reasoning_effort"] == "high"
    assert body["effective_gm_reasoning_effort"] == "medium"
    assert body["user_gm_reasoning_effort"] == "medium"
    assert body["default_gm_reasoning_effort"] == "auto"

    eff = resolve_effective_models(user_id)
    assert eff.clerk_mirrors_actor is True
    assert eff.clerk.model == "gpt-5"
    assert eff.clerk.reasoning_effort == "high"
    assert eff.gm_reasoning_effort == "medium"

    gm_prof, _gm_role = resolve_gm_profile(eff)
    assert gm_prof.reasoning_effort == "medium"

    # Legacy SimpleNamespace without gm_reasoning_effort falls back to "auto"
    legacy_eff = SimpleNamespace(
        actor=eff.actor,
        clerk=eff.clerk,
        clerk_mirrors_actor=False,
        gm_model_role="actor",
        gm_temperature=0.5,
        gm_max_tokens=1024,
    )
    legacy_gm_prof, _legacy_role = resolve_gm_profile(legacy_eff)  # type: ignore[arg-type]
    assert legacy_gm_prof.reasoning_effort == "auto"

    # _derive_clerk_from_actor preserves clerk.reasoning_effort
    route_actor = ModelProfile(provider_id=sys_prov_id, model="routed-actor", reasoning_effort="low")
    default_clerk = ModelProfile(provider_id=sys_prov_id, model="clerk-base", reasoning_effort="high")
    derived = _derive_clerk_from_actor(route_actor, default_clerk=default_clerk)
    assert derived.model == "routed-actor"
    assert derived.reasoning_effort == "high"


def test_openai_compat_provider_reasoning_payloads_and_retries() -> None:
    or_prov = OpenRouterProvider()
    p_med = or_prov.build_chat_payload(
        model="google/gemini-4",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.7,
        max_tokens=1024,
        stream=False,
        reasoning_effort="medium",
        reasoning_supported_efforts=["low", "high"],
    )
    assert p_med["reasoning"] == {"effort": "low", "exclude": True}

    # Explicit non-suppress 400 fallback: drop exclude first, then drop reasoning
    r1 = or_prov.next_bad_request_payload(p_med, "unsupported exclude in reasoning", 0, is_suppress_mode=False)
    assert r1 is not None and r1["reasoning"] == {"effort": "low"}
    r2 = or_prov.next_bad_request_payload(r1, "unsupported reasoning effort", 1, is_suppress_mode=False)
    assert r2 is not None and "reasoning" not in r2

    # Generic OpenAI-compat only sends "none" on "off" when supported_parameters lists "reasoning_effort"
    oai = OpenAICompatProvider()
    p_no_param = oai.build_chat_payload(
        model="local-llm",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.7,
        max_tokens=512,
        stream=False,
        reasoning_effort="off",
        supported_parameters=["temperature"],
    )
    assert "reasoning_effort" not in p_no_param

    p_with_param = oai.build_chat_payload(
        model="gpt-5-mini",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.7,
        max_tokens=512,
        stream=False,
        reasoning_effort="off",
        supported_parameters=["reasoning_effort"],
    )
    assert p_with_param["reasoning_effort"] == "none"
    stripped = oai.next_bad_request_payload(p_with_param, "unknown field reasoning_effort", 0, is_suppress_mode=True)
    assert stripped is not None and "reasoning_effort" not in stripped

    # AI Horde maps "off" -> "none" and explicit effort directly
    horde = AIHordeProvider()
    ph_off = horde.build_chat_payload(
        model="aphrodite/model",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.7,
        max_tokens=512,
        stream=False,
        reasoning_effort="off",
    )
    assert ph_off["reasoning_effort"] == "none"
    ph_hi = horde.build_chat_payload(
        model="aphrodite/model",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.7,
        max_tokens=512,
        stream=False,
        reasoning_effort="high",
    )
    assert ph_hi["reasoning_effort"] == "high"


def test_capability_cache_isolates_suppress_downgrade_from_explicit_effort() -> None:
    cache = TransportCapabilityCache()
    init_off = {"model": "m1", "reasoning": {"effort": "none", "exclude": True}}
    final_omit = {"model": "m1"}
    cache.record_downgrade(
        provider_scope="prov_or",
        root_url="https://openrouter.ai/api",
        model="m1",
        initial_payload=init_off,
        final_payload=final_omit,
        disable_reasoning=True,
        reasoning_effort="off",
    )

    # Subsequent suppress ("off") request gets cached omit
    applied_off = cache.apply_to_payload(
        dict(init_off),
        provider_scope="prov_or",
        root_url="https://openrouter.ai/api",
        model="m1",
        disable_reasoning=True,
        reasoning_effort="off",
    )
    assert "reasoning" not in applied_off

    # Subsequent explicit "high" request MUST NOT be stripped by suppress downgrade
    req_high = {"model": "m1", "reasoning": {"effort": "high", "exclude": True}}
    applied_high = cache.apply_to_payload(
        dict(req_high),
        provider_scope="prov_or",
        root_url="https://openrouter.ai/api",
        model="m1",
        disable_reasoning=False,
        reasoning_effort="high",
    )
    assert applied_high["reasoning"] == {"effort": "high", "exclude": True}

    # Generic reasoning_effort unsupported strips across requests
    cache.record_downgrade(
        provider_scope="prov_oai",
        root_url="https://api.example.com",
        model="m2",
        initial_payload={"model": "m2", "reasoning_effort": "medium"},
        final_payload={"model": "m2"},
        disable_reasoning=False,
        reasoning_effort="medium",
    )
    applied_m2 = cache.apply_to_payload(
        {"model": "m2", "reasoning_effort": "low"},
        provider_scope="prov_oai",
        root_url="https://api.example.com",
        model="m2",
        disable_reasoning=False,
        reasoning_effort="low",
    )
    assert "reasoning_effort" not in applied_m2


def test_transport_openai_cot_isolation_json_salvage_and_sse_telemetry() -> None:
    target = _make_target(provider_type="openai_compat")
    profile = ModelProfile(model="gpt-5-mini", max_tokens=512, reasoning_effort="low")
    collector = TurnTelemetryCollector()

    async def tool_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "content": "",
                            "reasoning_content": "Secret internal planning...",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "ping", "arguments": "{}"},
                                }
                            ],
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 40,
                    "completion_tokens_details": {"reasoning_tokens": 25},
                },
            },
        )

    tool_def = LlmToolDefinition(name="ping", description="Ping", parameters={"type": "object"})
    with telemetry_phase_scope("phase1_pre", "tool-test"):
        from app.engine.telemetry import active_turn_telemetry

        tok = active_turn_telemetry.set(collector)
        try:
            async def _run_tools() -> Any:
                async with _mock_client(tool_handler) as c:
                    return await complete_with_tools_openai(
                        client=c,
                        messages=[{"role": "user", "content": "run ping"}],
                        tool_dicts=[tool_def.to_openai_tool()],
                        active_profile=profile,
                        target=target,
                        temperature=0.2,
                        max_tokens=256,
                        disable_reasoning=True,
                        started_at=time.monotonic(),
                        reasoning_effort="low",
                    )

            res = asyncio.run(_run_tools())
        finally:
            active_turn_telemetry.reset(tok)

    assert res.content == ""
    assert len(res.tool_calls) == 1
    assert collector.build_snapshot().total_reasoning_tokens == 25

    # JSON-only salvage: non-JSON text never salvages empty content from reasoning; JSON mode does
    async def salvage_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": "", "reasoning_content": '{"ok": true}'},
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 12},
            },
        )

    async def _run_text(json_mode: bool) -> str:
        async with _mock_client(salvage_handler) as c:
            return await complete_text_openai(
                client=c,
                messages=[{"role": "user", "content": "hi"}],
                active_profile=profile,
                target=target,
                temperature=0.2,
                max_tokens=256,
                json_mode=json_mode,
                json_schema=None,
                disable_reasoning=False,
                started_at=time.monotonic(),
                reasoning_effort="low",
            )

    assert asyncio.run(_run_text(False)) == ""
    assert asyncio.run(_run_text(True)) == '{"ok": true}'

    # SSE stream hides delta.reasoning and records final reasoning_tokens
    sse_body = "\n\n".join(
        [
            'data: {"choices":[{"delta":{"reasoning":"internal thought","content":"Hello "}}]}',
            'data: {"choices":[{"delta":{"content":"world"},"finish_reason":"stop"}],"usage":{"prompt_tokens":20,"completion_tokens":30,"completion_tokens_details":{"reasoning_tokens":18}}}',
            "data: [DONE]",
        ]
    ) + "\n\n"

    async def sse_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=sse_body, headers={"content-type": "text/event-stream"})

    stream_collector = TurnTelemetryCollector()
    with telemetry_phase_scope("phase4_prose", "prose"):
        from app.engine.telemetry import active_turn_telemetry

        tok2 = active_turn_telemetry.set(stream_collector)
        try:
            async def _collect() -> list[str]:
                chunks: list[str] = []
                async with _mock_client(sse_handler) as c:
                    async for chunk in stream_chat_openai(
                        client=c,
                        messages=[{"role": "user", "content": "hi"}],
                        active_profile=profile,
                        target=target,
                        disable_reasoning=False,
                        cache_breakpoints=None,
                        started_at=time.monotonic(),
                        reasoning_effort="low",
                    ):
                        chunks.append(chunk)
                return chunks

            chunks = asyncio.run(_collect())
        finally:
            active_turn_telemetry.reset(tok2)

    assert "".join(chunks) == "Hello world"
    assert "internal thought" not in "".join(chunks)
    assert stream_collector.build_snapshot().total_reasoning_tokens == 18


def test_transport_ollama_two_stage_think_fallback_and_thinking_telemetry() -> None:
    target = _make_target(provider_type="ollama", root_url="http://127.0.0.1:11434")
    profile = ModelProfile(model="qwen3:8b", max_tokens=512, reasoning_effort="medium")
    seen_thinks: list[Any] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        seen_thinks.append(body.get("think", "__OMIT__"))
        if len(seen_thinks) <= 2:
            return httpx.Response(400, json={"error": "invalid think value"})
        return httpx.Response(
            200,
            json={
                "message": {"content": "Final answer", "thinking": "Step one step two three four."},
                "prompt_eval_count": 50,
                "eval_count": 20,
                "done_reason": "stop",
            },
        )

    collector = TurnTelemetryCollector()
    with telemetry_phase_scope("phase3_cognition", "cog"):
        from app.engine.telemetry import active_turn_telemetry

        tok = active_turn_telemetry.set(collector)
        try:
            async def _run() -> str | None:
                async with _mock_client(handler) as c:
                    return await try_complete_text_ollama(
                        client=c,
                        messages=[{"role": "user", "content": "hi"}],
                        active_profile=profile,
                        target=target,
                        temperature=0.5,
                        max_tokens=256,
                        json_mode=False,
                        json_schema=None,
                        started_at=time.monotonic(),
                        reasoning_effort="medium",
                    )

            out = asyncio.run(_run())
        finally:
            active_turn_telemetry.reset(tok)

    assert out == "Final answer"
    assert seen_thinks == ["medium", True, "__OMIT__"]
    snap = collector.build_snapshot()
    assert snap.total_reasoning_tokens > 0

    # NDJSON stream estimates thinking tokens without yielding thinking text
    ndjson = "\n".join(
        [
            json.dumps({"message": {"thinking": "hidden scratchpad words ", "content": ""}}),
            json.dumps({"message": {"content": "Visible reply"}, "done": True, "eval_count": 10, "prompt_eval_count": 15}),
        ]
    ) + "\n"

    async def stream_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=ndjson)

    stream_collector = TurnTelemetryCollector()
    with telemetry_phase_scope("phase4_prose", "stream"):
        from app.engine.telemetry import active_turn_telemetry

        tok2 = active_turn_telemetry.set(stream_collector)
        try:
            async def _stream() -> list[str]:
                out_chunks: list[str] = []
                stream_state: dict[str, bool] = {}
                async with _mock_client(stream_handler) as c:
                    async for ch in try_stream_chat_ollama(
                        client=c,
                        messages=[{"role": "user", "content": "hi"}],
                        active_profile=profile,
                        target=target,
                        started_at=time.monotonic(),
                        stream_state=stream_state,
                        reasoning_effort="medium",
                    ):
                        out_chunks.append(ch)
                return out_chunks

            streamed = asyncio.run(_stream())
        finally:
            active_turn_telemetry.reset(tok2)

    assert "".join(streamed) == "Visible reply"
    assert stream_collector.build_snapshot().total_reasoning_tokens > 0


def test_telemetry_legacy_json_and_relay_done_message() -> None:
    legacy_payload = {
        "overall_status": "healthy",
        "total_prompt_tokens": 120,
        "total_completion_tokens": 40,
        "usage_source": "exact",
        "phases": {
            "phase4_prose": {
                "phase": "phase4_prose",
                "status": "healthy",
                "calls": [
                    {
                        "phase": "phase4_prose",
                        "label": "prose",
                        "model": "gpt-5",
                        "prompt_tokens": 120,
                        "completion_tokens": 40,
                        "usage_source": "exact",
                    }
                ],
            }
        },
    }
    parsed = TurnTelemetry.model_validate(legacy_payload)
    assert parsed.total_reasoning_tokens == 0
    assert parsed.phases["phase4_prose"].total_reasoning_tokens == 0
    assert parsed.phases["phase4_prose"].calls[0].reasoning_tokens is None

    # merge_retry_into preserves prior Phase 1-4 reasoning tokens and sums Phase 5
    collector = TurnTelemetryCollector()
    prior_call = LlmCallTelemetry(
        phase="phase4_prose",
        label="prose",
        model="gpt-5",
        prompt_tokens=100,
        completion_tokens=50,
        reasoning_tokens=15,
        usage_source="exact",
    )
    collector.record_call(prior_call)
    snap_prior = collector.build_snapshot(phase5_pending=True)
    retry_collector = TurnTelemetryCollector()
    retry_collector.record_call(
        LlmCallTelemetry(
            phase="phase5_clerk",
            label="clerk",
            model="gpt-5-mini",
            prompt_tokens=80,
            completion_tokens=30,
            reasoning_tokens=10,
            usage_source="exact",
        )
    )
    merged = retry_collector.merge_retry_into(snap_prior)
    assert merged.total_reasoning_tokens == 25

    # Local relay resolves pending llm.done payload with reasoning_tokens
    async def _exercise_relay() -> int | None:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        from typing import cast
        from app.providers.local_relay import _PendingRequest, _RelaySession

        local_relay_hub._pending["req_reason_1"] = _PendingRequest(
            request_id="req_reason_1", user_id="u1", tab_id="t1", kind="complete", future=fut
        )
        session = _RelaySession(user_id="u1", tab_id="t1", websocket=cast(Any, None))
        try:
            await local_relay_hub.handle_message(
                session,
                {
                    "type": "llm.done",
                    "request_id": "req_reason_1",
                    "content": "Done",
                    "reasoning_tokens": 33,
                },
            )
            result = await fut
            return result.reasoning_tokens
        finally:
            local_relay_hub._pending.pop("req_reason_1", None)

    assert asyncio.run(_exercise_relay()) == 33


def test_workspace_gm_config_proposals_for_reasoning_controls(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.db.repository import CantinaRepository

    monkeypatch.setattr(settings, "allow_user_model_overrides", True)
    repo = CantinaRepository(db_path=str(tmp_path / "wg_reason.db"), media_dir=str(tmp_path / "media"))
    repo.init_db()
    repo.create_user(user_id="u_user", username="player1", display_name="Player 1", password_hash="hashed", role="user")
    repo.create_user(user_id="u_admin", username="admin1", display_name="Admin 1", password_hash="hashed", role="admin")
    player = repo.get_user_by_id("u_user")
    admin = repo.get_user_by_id("u_admin")
    assert player is not None and admin is not None

    eff = EffectiveModels(
        actor=ModelProfile(model="m1", reasoning_effort="auto"),
        clerk=ModelProfile(model="m2", reasoning_effort="auto"),
        working_memory_turns=12,
        max_scene_flags=6,
        clerk_mirrors_actor=False,
        gm_reasoning_effort="auto",
    )

    user_prop, _user_ref = build_config_proposal(
        repo,
        player,
        section_id="user_model_settings",
        summary="Tune reasoning",
        patches=[
            {"field": "actor_profile.reasoning_effort", "op": "set", "value": "low", "rationale": "speed"},
        ],
        eff=eff,
        app_settings=settings,
    )
    assert len(user_prop.changes) == 1
    assert user_prop.changes[0].after == "low"

    # Negative validation cases must raise ProposalValidationError (including routing rule profiles!)
    from app.engine.workspace_gm.proposals_common import ProposalValidationError
    from app.engine.workspace_gm.config_proposals import apply_config_proposal

    with pytest.raises(ProposalValidationError):
        build_config_proposal(
            repo,
            player,
            section_id="user_model_settings",
            summary="Bad user reasoning",
            patches=[{"field": "actor_profile.reasoning_effort", "op": "set", "value": "ultra", "rationale": "bad"}],
            eff=eff,
            app_settings=settings,
        )

    with pytest.raises(ProposalValidationError):
        build_config_proposal(
            repo,
            player,
            section_id="profile_preferences",
            summary="Bad gm reasoning",
            patches=[{"field": "gm_reasoning_effort", "op": "set", "value": "ultra", "rationale": "bad"}],
            eff=eff,
            app_settings=settings,
        )

    sys_prov = repo.providers.create(
        name="Router OAI",
        type="openai_compat",
        scope="system",
        owner_id=None,
        color="neutral",
        is_enabled=True,
        base_url="https://api.example.com/v1",
        bearer_token=None,
        network_restricted=False,
    )
    with pytest.raises(ProposalValidationError):
        build_admin_config_proposal(
            repo,
            admin,
            section_id="model_routing",
            summary="Bad routing rule effort",
            patches=[
                {
                    "field": "model_routing.rules",
                    "op": "add_item",
                    "value": {
                        "name": "Combat",
                        "condition": "Combat turns",
                        "actor_profile": {
                            "provider_id": sys_prov.id,
                            "model": "m1",
                            "reasoning_effort": "ultra",
                        },
                    },
                    "rationale": "invalid effort",
                }
            ],
            app_settings=settings,
        )

    # Apply user and admin proposals end-to-end and verify persistence
    restart1, sec1, _d1 = apply_config_proposal(
        repo,
        player,
        user_prop,
        selected_items=list(user_prop.changes),
        edited_values={},
        eff=eff,
        app_settings=settings,
        persist_fn=lambda _s: None,
    )
    assert restart1 is False and sec1 == "user_model_settings"
    eff_after_user = repo.get_user_model_settings(player.id)
    assert eff_after_user is not None and eff_after_user.actor_profile is not None
    assert eff_after_user.actor_profile.reasoning_effort == "low"

    pref_prop, _pref_ref = build_config_proposal(
        repo,
        player,
        section_id="profile_preferences",
        summary="Tune GM reasoning",
        patches=[
            {"field": "gm_reasoning_effort", "op": "set", "value": "medium", "rationale": "depth"},
        ],
        eff=eff,
        app_settings=settings,
    )
    assert len(pref_prop.changes) == 1
    assert pref_prop.changes[0].after == "medium"

    restart2, sec2, _d2 = apply_config_proposal(
        repo,
        player,
        pref_prop,
        selected_items=list(pref_prop.changes),
        edited_values={},
        eff=eff,
        app_settings=settings,
        persist_fn=lambda _s: None,
    )
    assert restart2 is False and sec2 == "profile_preferences"
    eff_after_pref = repo.get_user_model_settings(player.id)
    assert eff_after_pref is not None and eff_after_pref.gm_reasoning_effort == "medium"

    # Legacy/corrupt DB value in gm_reasoning_effort deserializes safely to None
    with repo._connect() as conn:
        conn.execute("UPDATE user_model_settings SET gm_reasoning_effort = 'bogus' WHERE user_id = ?", (player.id,))
    corrupt_read = repo.get_user_model_settings(player.id)
    assert corrupt_read is not None and corrupt_read.gm_reasoning_effort is None

    admin_prop, _admin_ref = build_admin_config_proposal(
        repo,
        admin,
        section_id="gm_settings",
        summary="Set global gm reasoning",
        patches=[{"field": "gm_reasoning_effort", "op": "set", "value": "off", "rationale": "fast gm"}],
        app_settings=settings,
    )
    assert admin_prop.changes[0].after == "off"

    orig_gm_reasoning = settings.gm_reasoning_effort
    try:
        from app.engine.workspace_gm.config_proposal_admin import apply_admin_config_proposal

        restart3, sec3, _d3 = apply_admin_config_proposal(
            repo,
            admin,
            admin_prop,
            selected_items=list(admin_prop.changes),
            edited_values={},
            app_settings=settings,
            persist_fn=lambda _s: None,
        )
        assert restart3 is False and sec3 == "gm_settings"
        assert settings.gm_reasoning_effort == "off"
    finally:
        settings.gm_reasoning_effort = orig_gm_reasoning


def test_audit_regressions_aihorde_failfast_openrouter_explicit_step_zero_tools_and_relay_transport() -> None:
    # 1) AI Horde fails fast on context/auth errors even when reasoning_effort is present
    horde = AIHordeProvider()
    assert horde.next_bad_request_payload(
        {"model": "m", "reasoning_effort": "none"}, "context_length_exceeded", 0
    ) is None
    assert horde.next_bad_request_payload(
        {"model": "m", "reasoning_effort": "medium"}, "invalid_api_key", 0
    ) is None
    stripped_h = horde.next_bad_request_payload(
        {"model": "m", "reasoning_effort": "none"}, "unknown field reasoning_effort", 0
    )
    assert stripped_h is not None and "reasoning_effort" not in stripped_h

    # 2) OpenRouter explicit "minimal" drops exclude first then omits (never shifts minimal -> low -> exclude)
    or_prov = OpenRouterProvider()
    p_min = {"model": "m", "reasoning": {"effort": "minimal", "exclude": True}}
    s1 = or_prov.next_bad_request_payload(p_min, "exclude unsupported", 0, is_suppress_mode=False)
    assert s1 is not None and s1["reasoning"] == {"effort": "minimal"}
    s2 = or_prov.next_bad_request_payload(s1, "effort unsupported", 1, is_suppress_mode=False)
    assert s2 is not None and "reasoning" not in s2

    # 3) complete_with_tools_openai preserves explicit provider reasoning_tokens == 0
    target = _make_target(provider_type="openai_compat")
    profile = ModelProfile(model="gpt-5-mini", max_tokens=256, reasoning_effort="off")

    async def zero_tok_tool_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "content": "",
                            "reasoning_content": "Non-empty trace",
                            "tool_calls": [
                                {"id": "c1", "type": "function", "function": {"name": "ping", "arguments": "{}"}}
                            ],
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 50,
                    "completion_tokens": 10,
                    "completion_tokens_details": {"reasoning_tokens": 0},
                },
            },
        )

    collector = TurnTelemetryCollector()
    tool_def = LlmToolDefinition(name="ping", description="Ping", parameters={"type": "object"})
    with telemetry_phase_scope("phase1_pre", "zero-tool"):
        from app.engine.telemetry import active_turn_telemetry

        tok = active_turn_telemetry.set(collector)
        try:
            async def _run_zero() -> Any:
                async with _mock_client(zero_tok_tool_handler) as c:
                    return await complete_with_tools_openai(
                        client=c,
                        messages=[{"role": "user", "content": "ping"}],
                        tool_dicts=[tool_def.to_openai_tool()],
                        active_profile=profile,
                        target=target,
                        temperature=0.0,
                        max_tokens=128,
                        disable_reasoning=True,
                        started_at=time.monotonic(),
                        reasoning_effort="off",
                    )

            asyncio.run(_run_zero())
        finally:
            active_turn_telemetry.reset(tok)

    calls = collector.build_snapshot().phases["phase1_pre"].calls
    assert calls[0].reasoning_tokens == 0

    # 4) transport_relay forwards reasoning_effort + supported_parameters and restricts thinking salvage to JSON
    from app.engine.llm.transport_relay import (
        complete_text_relay,
        complete_with_tools_relay,
        stream_chat_relay,
    )
    from app.providers.local_relay import RelayCompletionResult, RelayStreamUsage

    seen_calls: list[dict[str, Any]] = []

    class _FakeRelayHub:
        async def complete(self, **kwargs: Any) -> RelayCompletionResult:
            seen_calls.append(kwargs)
            if kwargs.get("tools"):
                return RelayCompletionResult(
                    content="",
                    thinking="tool internal thought",
                    tool_calls=[{"id": "t1", "type": "function", "function": {"name": "ping", "arguments": "{}"}}],
                    reasoning_tokens=17,
                )
            return RelayCompletionResult(content="", thinking='{"ok": true}', reasoning_tokens=11)

        async def stream(self, **kwargs: Any) -> Any:
            seen_calls.append(kwargs)
            usage_out = kwargs.get("usage_out")
            if isinstance(usage_out, list):
                usage_out.append(RelayStreamUsage(prompt_tokens=10, completion_tokens=5, reasoning_tokens=9))
            yield "Hello relay"

    from app.engine import llm_client as llm_facade_mod
    from app.engine.llm import transport_relay

    orig_hub = transport_relay.local_relay_hub
    orig_facade_hub = llm_facade_mod.local_relay_hub
    transport_relay.local_relay_hub = _FakeRelayHub()  # type: ignore[assignment]
    llm_facade_mod.local_relay_hub = transport_relay.local_relay_hub
    try:
        relay_target = _make_target(
            provider_type="openrouter",
            supported_parameters=("reasoning_effort",),
            reasoning_supported_efforts=("low", "high"),
        )
        relay_target = CallTarget(
            provider_id="p_rel",
            provider_type="openrouter",
            provider_name="OpenRouter",
            provider_color="purple",
            root_url="https://openrouter.ai/api/v1",
            native_headers={},
            openai_headers={},
            owner_id="u1",
            caller_user_id="u1",
            credential_storage="browser",
            supported_parameters=("reasoning_effort",),
            reasoning_supported_efforts=("low", "high"),
        )
        txt_plain = asyncio.run(
            complete_text_relay(
                messages=[{"role": "user", "content": "hi"}],
                active_profile=profile,
                target=relay_target,
                temperature=0.5,
                max_tokens=128,
                json_mode=False,
                json_schema=None,
                disable_reasoning=False,
                started_at=time.monotonic(),
                reasoning_effort="low",
            )
        )
        assert txt_plain == ""
        assert seen_calls[-1]["reasoning_effort"] == "low"
        assert seen_calls[-1]["supported_parameters"] == ("reasoning_effort",)

        txt_json = asyncio.run(
            complete_text_relay(
                messages=[{"role": "user", "content": "hi"}],
                active_profile=profile,
                target=relay_target,
                temperature=0.5,
                max_tokens=128,
                json_mode=True,
                json_schema=None,
                disable_reasoning=False,
                started_at=time.monotonic(),
                reasoning_effort="low",
            )
        )
        assert txt_json == '{"ok": true}'

        tool_res = asyncio.run(
            complete_with_tools_relay(
                messages=[{"role": "user", "content": "ping"}],
                tool_dicts=[tool_def.to_openai_tool()],
                active_profile=profile,
                target=relay_target,
                temperature=0.0,
                max_tokens=128,
                disable_reasoning=True,
                started_at=time.monotonic(),
                reasoning_effort="off",
            )
        )
        assert tool_res.content == ""
        assert tool_res.thinking == "tool internal thought"

        async def _run_relay_stream() -> str:
            out: list[str] = []
            async for ch in stream_chat_relay(
                messages=[{"role": "user", "content": "hi"}],
                active_profile=profile,
                target=relay_target,
                disable_reasoning=False,
                cache_breakpoints=None,
                started_at=time.monotonic(),
                reasoning_effort="high",
            ):
                out.append(ch)
            return "".join(out)

        assert asyncio.run(_run_relay_stream()) == "Hello relay"
        assert seen_calls[-1]["reasoning_effort"] == "high"
    finally:
        transport_relay.local_relay_hub = orig_hub
        llm_facade_mod.local_relay_hub = orig_facade_hub
