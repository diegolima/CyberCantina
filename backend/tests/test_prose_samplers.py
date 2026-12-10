"""Tests for Actor prose sampler presets, capability filtering, HTTP 400/422 fallback, and Clerk isolation."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import BaseModel, ValidationError

from app.config import ModelProfile, settings
from app.dependencies import _resolve_effective_clerk_profile, resolve_chapter_profile
from app.engine.chapter_novelizer import stream_chapter_novelization
from app.engine.llm_client import LLMClient
from app.engine.model_router import _derive_clerk_from_actor
from app.engine.phase4_prose import stream_phase4_prose
from app.providers.capability_cache import (
    TransportCapabilityCache,
    is_non_sampler_bad_request_error,
    transport_capability_cache,
)
from app.providers.endpoint import ResolvedEndpoint
from app.providers.openrouter_catalog import parse_openrouter_models_payload
from app.providers.probe import ProbeService
from app.providers.resolver import resolve_endpoint
from app.providers.samplers import (
    SAMPLER_PRESETS,
    ProseSamplerConfig,
    normalize_prose_samplers,
    resolve_sampler_values,
    resolve_wire_samplers,
)
from app.schemas.character import BaselinePsyche, CharacterRecord, CharacterStateSnapshot, CognitionBlock
from app.schemas.llm_tools import LlmToolDefinition
from app.schemas.provider import ProviderModelInfo, ProviderRecord
from app.schemas.turn import (
    CampaignRecord,
    CampaignStateBundle,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.schemas.world import LocationNode


def test_sampler_normalization_and_validation() -> None:
    assert normalize_prose_samplers(None) is None
    assert normalize_prose_samplers(ProseSamplerConfig(preset="default")) is None
    assert normalize_prose_samplers(ProseSamplerConfig(preset="custom")) is None

    # Named presets overwrite any stale custom values from payload.
    bal = normalize_prose_samplers(
        ProseSamplerConfig(preset="balanced", top_p=0.5, xtc_probability=0.9)
    )
    assert bal is not None
    assert bal.preset == "balanced"
    assert bal.top_p is None
    assert bal.xtc_probability is None
    assert bal.min_p == SAMPLER_PRESETS["balanced"]["min_p"]

    # ModelProfile backward compatibility & serialization.
    legacy = ModelProfile(model="llama3.1:8b")
    assert legacy.samplers is None

    with_default = ModelProfile(
        model="llama3.1:8b",
        samplers=ProseSamplerConfig(preset="default"),
    )
    assert with_default.samplers is None

    # Reject NaN / inf / out-of-range values.
    with pytest.raises(ValidationError):
        ProseSamplerConfig(preset="custom", top_p=float("nan"))
    with pytest.raises(ValidationError):
        ProseSamplerConfig(preset="custom", dry_multiplier=float("inf"))
    with pytest.raises(ValidationError):
        ProseSamplerConfig(preset="custom", min_p=0.9)
    with pytest.raises(ValidationError):
        ProseSamplerConfig(preset="custom", top_p=0.01)
    with pytest.raises(ValidationError):
        ProseSamplerConfig(preset="custom", dry_allowed_length=0)
    with pytest.raises(ValidationError):
        ProseSamplerConfig(preset="custom", repeat_penalty=2.5)

    # Unknown preset normalizes cleanly to default (None).
    assert normalize_prose_samplers(ProseSamplerConfig(preset="bogus")) is None  # type: ignore[arg-type]


def test_dependent_parameter_gating_and_provider_filtering() -> None:
    cfg = ProseSamplerConfig(
        preset="custom",
        top_p=0.9,
        min_p=0.05,
        repeat_penalty=1.0,
        repeat_last_n=128,
        dry_multiplier=0.0,
        dry_base=1.75,
        dry_allowed_length=2,
        xtc_probability=0.0,
        xtc_threshold=0.15,
    )
    resolved = resolve_sampler_values(cfg)
    assert resolved == {
        "top_p": 0.9,
        "min_p": 0.05,
        "repeat_penalty": 1.0,
        "dry_multiplier": 0.0,
        "xtc_probability": 0.0,
    }

    anti = ProseSamplerConfig(preset="anti_cliche")

    # Ollama omits DRY/XTC and uses repeat_penalty.
    ollama_wire = resolve_wire_samplers(
        anti,
        target_format="ollama",
        provider_type="ollama",
        model="qwen2.5:14b",
    )
    assert "dry_multiplier" not in ollama_wire
    assert "xtc_probability" not in ollama_wire
    assert ollama_wire["repeat_penalty"] == SAMPLER_PRESETS["anti_cliche"]["repeat_penalty"]

    # OpenAI-compat maps repeat_penalty -> repetition_penalty and keeps DRY/XTC.
    llamacpp_wire = resolve_wire_samplers(
        anti,
        target_format="openai",
        provider_type="openai_compat",
        model="mistral-nemo",
    )
    assert "repeat_penalty" not in llamacpp_wire
    assert llamacpp_wire["repetition_penalty"] == SAMPLER_PRESETS["anti_cliche"]["repeat_penalty"]
    assert llamacpp_wire["dry_multiplier"] == SAMPLER_PRESETS["anti_cliche"]["dry_multiplier"]
    assert llamacpp_wire["xtc_probability"] == SAMPLER_PRESETS["anti_cliche"]["xtc_probability"]

    # Claude omits top_p when temperature is sent, and OpenRouter named presets drop unwindowed penalties.
    grounded = ProseSamplerConfig(preset="grounded")
    claude_wire = resolve_wire_samplers(
        grounded,
        target_format="openai",
        provider_type="openrouter",
        model="anthropic/claude-3.7-sonnet",
    )
    assert "top_p" not in claude_wire
    assert "frequency_penalty" not in claude_wire
    assert "repetition_penalty" not in claude_wire
    assert claude_wire["min_p"] == SAMPLER_PRESETS["grounded"]["min_p"]
    assert claude_wire["presence_penalty"] == SAMPLER_PRESETS["grounded"]["presence_penalty"]

    # OpenRouter supported_parameters intersection: named preset omits unwindowed penalties,
    # whereas short-turn Custom preserves explicit frequency_penalty & repetition_penalty.
    or_wire = resolve_wire_samplers(
        anti,
        target_format="openai",
        provider_type="openrouter",
        model="deepseek/deepseek-chat",
        supported_parameters=("temperature", "top_p", "frequency_penalty", "repetition_penalty"),
    )
    assert or_wire == {}

    custom_short_or = resolve_wire_samplers(
        ProseSamplerConfig(preset="custom", top_p=0.9, frequency_penalty=0.15, repeat_penalty=1.04),
        target_format="openai",
        provider_type="openrouter",
        model="deepseek/deepseek-chat",
        supported_parameters=("temperature", "top_p", "frequency_penalty", "repetition_penalty"),
        max_tokens=1024,
    )
    assert custom_short_or == {"top_p": 0.9, "frequency_penalty": 0.15, "repetition_penalty": 1.04}

    # Ollama -> OpenAI-compat fallthrough preserves repetition_penalty and OpenAI-compat ceiling.
    ollama_oai_fallthrough = resolve_wire_samplers(
        anti,
        target_format="openai",
        provider_type="ollama",
        model="qwen2.5:14b",
    )
    assert "repeat_penalty" not in ollama_oai_fallthrough
    assert ollama_oai_fallthrough["repetition_penalty"] == SAMPLER_PRESETS["anti_cliche"]["repeat_penalty"]

    # Post-filter dependent-parameter gating drops orphaned base/threshold/window keys.
    orphaned = resolve_wire_samplers(
        anti,
        target_format="openai",
        provider_type="openai_compat",
        model="custom-llm",
        supported_parameters=("temperature", "dry_base", "dry_allowed_length", "xtc_threshold", "repeat_last_n"),
    )
    assert orphaned == {}


def test_openrouter_catalog_and_resolver_supported_parameters(monkeypatch) -> None:
    parsed = parse_openrouter_models_payload(
        {
            "data": [
                {
                    "id": "anthropic/claude-sonnet-4",
                    "context_length": 200000,
                    "architecture": {"modality": "text->text"},
                    "supported_parameters": ["temperature", "top_p", "top_k"],
                }
            ]
        }
    )
    assert len(parsed) == 1
    assert parsed[0].supported_parameters == ["temperature", "top_p", "top_k"]

    fake_record = ProviderRecord(
        id="prov_or",
        name="OR",
        name_key="or",
        type="openrouter",
        scope="system",
        owner_id=None,
        color="cyan",
        base_url="https://openrouter.ai/api/v1",
        is_enabled=True,
        cached_models=[
            ProviderModelInfo(
                name="vendor/model-x",
                supported_parameters=["temperature", "min_p", "frequency_penalty"],
            )
        ],
    )
    fake_store = SimpleNamespace(
        get=lambda pid: fake_record if pid == "prov_or" else None,
        bearer_token=lambda _rec: "sk-test",
    )
    ep = resolve_endpoint(
        ModelProfile(provider_id="prov_or", model="vendor/model-x"),
        user_id=None,
        role="actor",
        store=fake_store,  # type: ignore[arg-type]
    )
    assert ep is not None
    assert ep.supported_parameters == ("temperature", "min_p", "frequency_penalty")


def test_clerk_isolation_strips_samplers(monkeypatch) -> None:
    actor = ModelProfile(
        provider_id=None,
        model="actor-12b",
        samplers=ProseSamplerConfig(preset="anti_cliche"),
        resolved=ResolvedEndpoint(
            provider_id="p1",
            type="openai_compat",
            root_url="http://localhost:8080/v1",
        ),
    )
    default_clerk = ModelProfile(model="clerk-8b", temperature=0.2, max_tokens=768)

    mirrored = _resolve_effective_clerk_profile(
        clerk_src=default_clerk,
        actor=actor,
        default_clerk=default_clerk,
        mirror=True,
        user_id=None,
        clerk_from_user=False,
        warnings=[],
    )
    assert mirrored.samplers is None

    # Same model without explicit mirror toggle also strips samplers.
    same_model_clerk = _resolve_effective_clerk_profile(
        clerk_src=actor,
        actor=actor,
        default_clerk=default_clerk,
        mirror=False,
        user_id=None,
        clerk_from_user=False,
        warnings=[],
    )
    assert same_model_clerk.samplers is None

    # Separate-model Clerk with accidental stale samplers also gets stripped to None.
    separate_clerk_with_samplers = ModelProfile(
        model="clerk-8b",
        temperature=0.2,
        max_tokens=768,
        samplers=ProseSamplerConfig(preset="balanced"),
    )
    stripped_separate = _resolve_effective_clerk_profile(
        clerk_src=separate_clerk_with_samplers,
        actor=actor,
        default_clerk=default_clerk,
        mirror=False,
        user_id=None,
        clerk_from_user=False,
        warnings=[],
    )
    assert stripped_separate.samplers is None

    # Routed clerk derivation strips samplers.
    routed_clerk = _derive_clerk_from_actor(actor, default_clerk)
    assert routed_clerk.samplers is None

    # Chapter inherits Primary samplers when not overridden.
    eff = SimpleNamespace(
        actor=actor,
        chapter_context_size=None,
        chapter_max_tokens=4096,
        chapter_temperature=0.7,
    )
    chap = resolve_chapter_profile(eff)  # type: ignore[arg-type]
    assert chap.samplers is not None
    assert chap.samplers.preset == "anti_cliche"


@pytest.mark.asyncio
async def test_openai_http_400_and_422_tiered_fallback_and_structured_isolation(monkeypatch) -> None:
    sent_payloads: list[dict] = []

    class _FakeResp:
        def __init__(self, status_code: int, body: dict | str) -> None:
            self.status_code = status_code
            self._body = body
            self.text = body if isinstance(body, str) else json.dumps(body)

        async def aread(self) -> bytes:
            return self.text.encode("utf-8")

        def json(self) -> dict:
            assert isinstance(self._body, dict)
            return self._body

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise httpx.HTTPStatusError(
                    f"HTTP {self.status_code}",
                    request=httpx.Request("POST", "http://localhost:8080/v1/chat/completions"),
                    response=httpx.Response(self.status_code, text=self.text),
                )

    class _FakeHttpClient:
        async def post(self, url: str, headers: dict, json: dict, timeout: float):
            sent_payloads.append(dict(json))
            # 1st attempt: HTTP 422 on Tier 1 (DRY/XTC/repeat_last_n)
            if "dry_multiplier" in json:
                return _FakeResp(422, {"detail": "Extra inputs are not permitted: dry_multiplier"})
            # 2nd attempt: HTTP 400 on Tier 2 (min_p/repetition_penalty)
            if "min_p" in json:
                return _FakeResp(400, {"error": "Unsupported parameter: min_p"})
            return _FakeResp(
                200,
                {
                    "choices": [{"message": {"content": "Clean prose"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2},
                },
            )

    monkeypatch.setattr(
        "app.engine.llm.discovery_and_target.resolve_system_profile",
        lambda _p, _r: ResolvedEndpoint(
            provider_id="p_oai",
            type="openai_compat",
            root_url="http://localhost:8080/v1",
            bearer_token="k",
        ),
    )

    client = LLMClient()
    monkeypatch.setattr(client, "get_http_client", AsyncMock(return_value=_FakeHttpClient()))
    profile = ModelProfile(
        provider_id="p_oai",
        model="test-model",
        samplers=ProseSamplerConfig(preset="anti_cliche"),
    )

    # Non-prose complete_text without apply_samplers sends zero samplers.
    sent_payloads.clear()
    out_plain = await client.complete_text(
        [{"role": "user", "content": "classify"}],
        profile=profile,
    )
    assert out_plain == "Clean prose"
    assert len(sent_payloads) == 1
    assert "dry_multiplier" not in sent_payloads[0]
    assert "frequency_penalty" not in sent_payloads[0]

    # Prose complete_text with apply_samplers=True tiers down on 422 then 400 cleanly.
    sent_payloads.clear()
    out_prose = await client.complete_text(
        [{"role": "user", "content": "narrate"}],
        profile=profile,
        apply_samplers=True,
    )
    assert out_prose == "Clean prose"
    assert len(sent_payloads) == 3
    assert "dry_multiplier" in sent_payloads[0]
    assert "dry_multiplier" not in sent_payloads[1]
    assert "min_p" in sent_payloads[1]
    assert "min_p" not in sent_payloads[2]
    assert sent_payloads[2]["frequency_penalty"] == SAMPLER_PRESETS["anti_cliche"]["frequency_penalty"]

    # complete_structured and complete_with_tools NEVER forward samplers even with an Actor profile.
    class _StructuredOut(BaseModel):
        verdict: str

    class _StructuredAndToolsHttpClient:
        async def post(self, url: str, headers: dict, json: dict, timeout: float):
            sent_payloads.append(dict(json))
            msg = (
                {"content": "", "tool_calls": [{"id": "tc1", "function": {"name": "ping", "arguments": "{}"}}]}
                if "tools" in json
                else {"content": '{"verdict": "ok"}'}
            )
            return _FakeResp(
                200,
                {
                    "choices": [{"message": msg, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 2},
                },
            )

    monkeypatch.setattr(client, "get_http_client", AsyncMock(return_value=_StructuredAndToolsHttpClient()))
    sent_payloads.clear()
    structured = await client.complete_structured(
        [{"role": "user", "content": "json"}],
        _StructuredOut,
        profile=profile,
    )
    assert structured.verdict == "ok"
    assert len(sent_payloads) == 1
    assert not any(
        k in sent_payloads[0]
        for k in ("min_p", "frequency_penalty", "repetition_penalty", "dry_multiplier")
    )

    sent_payloads.clear()
    tool_res = await client.complete_with_tools(
        [{"role": "user", "content": "use tool"}],
        [LlmToolDefinition(name="ping", description="ping", parameters={"type": "object", "properties": {}})],
        profile=profile,
    )
    assert len(tool_res.tool_calls) == 1
    assert len(sent_payloads) == 1
    assert not any(
        k in sent_payloads[0]
        for k in ("min_p", "frequency_penalty", "repetition_penalty", "dry_multiplier")
    )


@pytest.mark.asyncio
async def test_openai_stream_combined_retries_ollama_and_relay_gates(monkeypatch) -> None:
    stream_payloads: list[dict] = []

    class _FakeStreamResp:
        def __init__(self, status_code: int, body: dict | list[bytes]) -> None:
            self.status_code = status_code
            self._body = body
            self._raw = json.dumps(body).encode("utf-8") if isinstance(body, dict) else b"".join(body)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aread(self) -> bytes:
            return self._raw

        async def aiter_lines(self):
            assert isinstance(self._body, list)
            for chunk in self._body:
                yield chunk.decode("utf-8").rstrip("\r\n")

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise httpx.HTTPStatusError(
                    f"HTTP {self.status_code}",
                    request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
                    response=httpx.Response(self.status_code, content=self._raw),
                )

    class _FakeStreamClient:
        def stream(self, method: str, url: str, headers: dict, json: dict, timeout: float):
            stream_payloads.append(dict(json))
            if "stream_options" in json:
                return _FakeStreamResp(400, {"error": "Unsupported parameter: stream_options"})
            if "reasoning" in json:
                return _FakeStreamResp(400, {"error": "Unsupported reasoning parameter"})
            if "dry_multiplier" in json or "repeat_last_n" in json:
                return _FakeStreamResp(422, {"detail": "Opaque validation error"})
            if "min_p" in json or "repetition_penalty" in json:
                return _FakeStreamResp(400, {"error": "Bad request"})
            if "frequency_penalty" in json or "top_p" in json:
                return _FakeStreamResp(422, {"detail": "Still rejected"})
            return _FakeStreamResp(
                200,
                [
                    b'data: {"choices":[{"delta":{"content":"Streamed ok"}}]}\n',
                    b'data: {"choices":[{"finish_reason":"stop"}],"usage":{"prompt_tokens":5,"completion_tokens":2}}\n',
                    b"data: [DONE]\n",
                ],
            )

    monkeypatch.setattr(
        "app.engine.llm.discovery_and_target.resolve_system_profile",
        lambda _p, _r: ResolvedEndpoint(
            provider_id="p_or",
            type="openrouter",
            root_url="https://openrouter.ai/api/v1",
            bearer_token="k",
        ),
    )
    client = LLMClient()
    monkeypatch.setattr(client, "get_http_client", AsyncMock(return_value=_FakeStreamClient()))
    custom_all_tiers = ModelProfile(
        provider_id="p_or",
        model="custom/strict",
        samplers=ProseSamplerConfig(
            preset="custom",
            top_p=0.9,
            min_p=0.05,
            frequency_penalty=0.1,
            repeat_penalty=1.05,
        ),
    )
    chunks = [
        c
        async for c in client.stream_chat(
            [{"role": "user", "content": "narrate"}],
            profile=custom_all_tiers,
            disable_reasoning=True,
            apply_samplers=True,
        )
    ]
    assert "".join(chunks) == "Streamed ok"
    # stream_options (1) + reasoning ({effort:none}->{minimal,exclude}->{low,exclude}->{exclude}->pop = 4) + Tier 2 (1) + Tier 3 (1) = 7 stripped steps (8 requests inside range(8))
    assert len(stream_payloads) == 8
    assert "temperature" in stream_payloads[-1]
    assert "max_tokens" in stream_payloads[-1]
    assert not any(k in stream_payloads[-1] for k in ("min_p", "repetition_penalty", "frequency_penalty", "top_p"))

    # Native Ollama streaming respects apply_samplers gate.
    ollama_payloads: list[dict] = []

    class _FakeOllamaStreamClient:
        def stream(self, method: str, url: str, headers: dict, json: dict, timeout: float):
            ollama_payloads.append(dict(json))
            return _FakeStreamResp(
                200,
                [b'{"message":{"content":"Ollama ok"},"done":true,"done_reason":"stop"}\n'],
            )

    monkeypatch.setattr(
        "app.engine.llm.discovery_and_target.resolve_system_profile",
        lambda _p, _r: ResolvedEndpoint(
            provider_id="p_ol",
            type="ollama",
            root_url="http://localhost:11434",
        ),
    )
    monkeypatch.setattr(client, "get_http_client", AsyncMock(return_value=_FakeOllamaStreamClient()))
    ol_profile = ModelProfile(
        provider_id="p_ol",
        model="qwen2.5:14b",
        samplers=ProseSamplerConfig(preset="anti_cliche"),
    )
    _ = [c async for c in client.stream_chat([{"role": "user", "content": "hi"}], profile=ol_profile, apply_samplers=False)]
    _ = [c async for c in client.stream_chat([{"role": "user", "content": "hi"}], profile=ol_profile, apply_samplers=True)]
    assert "repeat_penalty" not in ollama_payloads[0]["options"]
    assert ollama_payloads[1]["options"]["repeat_penalty"] == SAMPLER_PRESETS["anti_cliche"]["repeat_penalty"]
    assert "dry_multiplier" not in ollama_payloads[1]["options"]

    # Relay streaming forwards canonical samplers (keeping repeat_penalty) only when apply_samplers=True.
    relay_calls: list[dict] = []

    class _FakeRelayHub:
        async def stream(self, **kwargs):
            relay_calls.append(dict(kwargs))
            yield "Relay ok"

    monkeypatch.setattr(
        "app.engine.llm.discovery_and_target.resolve_system_profile",
        lambda _p, _r: ResolvedEndpoint(
            provider_id="p_rel",
            type="browser_ollama",
            root_url="http://localhost:11434",
            credential_storage="browser",
        ),
    )
    monkeypatch.setattr("app.engine.llm_client.local_relay_hub", _FakeRelayHub(), raising=False)
    monkeypatch.setattr("app.engine.llm.transport_relay.local_relay_hub", _FakeRelayHub())
    rel_profile = ModelProfile(
        provider_id="p_rel",
        model="llama3.1:8b",
        samplers=ProseSamplerConfig(preset="balanced"),
    )
    _ = [c async for c in client.stream_chat([{"role": "user", "content": "hi"}], profile=rel_profile, apply_samplers=False)]
    _ = [c async for c in client.stream_chat([{"role": "user", "content": "hi"}], profile=rel_profile, apply_samplers=True)]
    assert "samplers" not in relay_calls[0]
    assert relay_calls[1]["samplers"]["repeat_penalty"] == SAMPLER_PRESETS["balanced"]["repeat_penalty"]
    assert relay_calls[1]["samplers"]["dry_multiplier"] == SAMPLER_PRESETS["balanced"]["dry_multiplier"]


@pytest.mark.asyncio
async def test_phase4_prose_and_chapter_novelizer_pass_apply_samplers(monkeypatch) -> None:
    calls: list[dict] = []

    class _FakeLLM:
        async def stream_chat(
            self,
            messages,
            *,
            profile=None,
            disable_reasoning=False,
            cache_breakpoints=None,
            apply_samplers=False,
        ):
            calls.append({"profile": profile, "apply_samplers": apply_samplers})
            yield "Hello world."

        async def complete_structured(self, *args, **kwargs):
            raise RuntimeError("skip metadata")

    fake_llm = _FakeLLM()
    monkeypatch.setattr("app.engine.phase4_prose.llm_client", fake_llm)
    import sys as _sys
    if "app.engine.phase3_actor" in _sys.modules:
        monkeypatch.setattr(_sys.modules["app.engine.phase3_actor"], "llm_client", fake_llm)
    monkeypatch.setattr(settings, "allow_offline_fallback", False)

    loc = LocationNode(
        id="loc1",
        world_id="w1",
        name="Cantina",
        summary="Dim cantina.",
        description="Dim room.",
    )
    char = CharacterRecord(
        id="c1",
        world_id="w1",
        name="Mira",
        tagline="Sharp-eyed mechanic",
        core_persona="Pragmatic and guarded.",
        baseline_psyche=BaselinePsyche(
            core_drive="Survive",
            core_fear="Betrayal",
            default_want="Fix the relay",
            default_plan="Check the relay",
        ),
        created_at="2026-01-01T00:00:00Z",
    )
    state = CharacterStateSnapshot(
        turn_id="t1",
        character_id="c1",
        current_location_id="loc1",
        mood_label="Calm",
        active_want="Fix the relay",
        active_plan="Check the relay",
    )
    pre = PreTurnAnalysis(
        user_sentiment="neutral",
        subtext_interpretation="calm",
        spatial_intent="stay",
    )
    actor_prof = ModelProfile(
        model="m1",
        samplers=ProseSamplerConfig(preset="balanced"),
    )

    events = [
        ev
        async for ev in stream_phase4_prose(
            messages=[{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
            user_message="hi",
            character=char,
            previous_state=state,
            active_location=loc,
            neighbors=[],
            recalled_items=[],
            pre_turn=pre,
            profile=actor_prof,
            is_narrator=True,
        )
    ]
    assert any(e.get("event") == "prose_delta" for e in events)
    assert calls[-1]["apply_samplers"] is True
    assert calls[-1]["profile"].samplers.preset == "balanced"

    # Chapter novelizer also passes apply_samplers=True
    calls.clear()
    wsnap = WorldStateSnapshot(
        turn_id="t1",
        world_timestamp="2026-01-01 12:00",
        active_location_id="loc1",
    )
    turn = TurnNodeRecord(
        id="t1",
        campaign_id="camp1",
        depth_index=0,
        user_message="Look around.",
        actor_id="c1",
        raw_prose="Dust drifted in the beam.",
        cognition=CognitionBlock(),
        pre_turn=pre,
        world_snapshot=wsnap,
        character_state=state,
        character_states={"c1": state},
        created_at="2026-01-01T00:00:00Z",
    )
    bundle = CampaignStateBundle(
        campaign=CampaignRecord(
            id="camp1",
            name="Test",
            world_id="w1",
            character_id="c1",
            active_leaf_turn_id="t1",
            created_at="2026-01-01T00:00:00Z",
        ),
        active_branch_turns=[turn],
        all_turn_nodes=[turn],
        current_world_snapshot=wsnap,
        current_character_state=state,
        character_states={"c1": state},
        character_records={"c1": char},
        active_location=loc,
        neighbor_locations=[],
        visible_locations=[loc],
        episodic_chunks=[],
    )
    chap_events = [
        ev
        async for ev in stream_chapter_novelization(
            [turn],
            bundle,
            world_name="Test World",
            chapter_number=1,
            chapter_profile=actor_prof,
            clerk_profile=ModelProfile(model="clerk"),
            chapter_max_tokens=1024,
            resolved_prompts={},
            llm=fake_llm,  # type: ignore[arg-type]
        )
    ]
    assert any(e.get("event") == "delta" for e in chap_events)
    assert calls[-1]["apply_samplers"] is True

    # Minimal-signature fake without apply_samplers still works via inspect.signature guard.
    class _MinimalLLM:
        async def stream_chat(self, messages, *, profile=None, disable_reasoning=False):
            yield "Minimal ok."

        async def complete_structured(self, *args, **kwargs):
            raise RuntimeError("skip metadata")

    minimal_llm = _MinimalLLM()
    monkeypatch.setattr("app.engine.phase4_prose.llm_client", minimal_llm)
    if "app.engine.phase3_actor" in _sys.modules:
        monkeypatch.setattr(_sys.modules["app.engine.phase3_actor"], "llm_client", minimal_llm)

    min_p4 = [
        ev
        async for ev in stream_phase4_prose(
            messages=[{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
            user_message="hi",
            character=char,
            previous_state=state,
            active_location=loc,
            neighbors=[],
            recalled_items=[],
            pre_turn=pre,
            profile=actor_prof,
            is_narrator=True,
        )
    ]
    assert any(e.get("event") == "prose_delta" for e in min_p4)

    min_chap = [
        ev
        async for ev in stream_chapter_novelization(
            [turn],
            bundle,
            world_name="Test World",
            chapter_number=1,
            chapter_profile=actor_prof,
            clerk_profile=ModelProfile(model="clerk"),
            chapter_max_tokens=1024,
            resolved_prompts={},
            llm=minimal_llm,  # type: ignore[arg-type]
        )
    ]
    assert any(e.get("event") == "delta" for e in min_chap)


@pytest.mark.asyncio
async def test_capability_cache_skips_repeat_400_retries_across_sync_tools_and_streaming() -> None:
    sync_payloads: list[dict] = []

    def sync_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        sync_payloads.append(body)
        if "dry_multiplier" in body or "min_p" in body:
            return httpx.Response(422, json={"detail": "Unsupported sampler params"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Sync ok"}, "finish_reason": "stop"}]})

    endpoint = ResolvedEndpoint(
        provider_id="p-oai",
        type="openai_compat",
        root_url="https://api.example.com/v1",
        bearer_token="sk-test",
    )
    prof = ModelProfile(
        provider_id="p-oai",
        model="custom-model",
        samplers=ProseSamplerConfig(preset="balanced"),
        resolved=endpoint,
    )
    client = LLMClient()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(sync_handler))

    # Turn 1 learns Tier 0+1 stripping after 2 HTTP 422s.
    res1 = await client.complete_text([{"role": "user", "content": "hi"}], profile=prof, apply_samplers=True)
    assert res1 == "Sync ok"
    assert len(sync_payloads) == 3

    # Turn 2 sends pre-stripped payload on attempt 1 with zero HTTP 422 retries.
    sync_payloads.clear()
    res2 = await client.complete_text([{"role": "user", "content": "again"}], profile=prof, apply_samplers=True)
    assert res2 == "Sync ok"
    assert len(sync_payloads) == 1
    assert "dry_multiplier" not in sync_payloads[0]
    assert "min_p" not in sync_payloads[0]
    assert "frequency_penalty" in sync_payloads[0]

    # Tool calling caches OpenRouter reasoning step-down across turns.
    tool_payloads: list[dict] = []

    def tool_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        tool_payloads.append(body)
        if isinstance(body.get("reasoning"), dict) and body["reasoning"].get("effort") == "none":
            return httpx.Response(400, json={"error": "reasoning effort none unsupported"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Tools ok", "tool_calls": []}, "finish_reason": "stop"}]},
        )

    or_endpoint = ResolvedEndpoint(
        provider_id="p-or-tools",
        type="openrouter",
        root_url="https://openrouter.ai/api/v1",
        bearer_token="sk-or",
    )
    or_prof = ModelProfile(provider_id="p-or-tools", model="qwen/qwen3-32b", resolved=or_endpoint)
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(tool_handler))
    tools = [LlmToolDefinition(name="ping", description="Ping", parameters={"type": "object", "properties": {}})]

    tool_res1 = await client.complete_with_tools([{"role": "user", "content": "go"}], tools, profile=or_prof)
    assert tool_res1.content == "Tools ok"
    assert len(tool_payloads) == 2

    tool_payloads.clear()
    tool_res2 = await client.complete_with_tools([{"role": "user", "content": "go2"}], tools, profile=or_prof)
    assert tool_res2.content == "Tools ok"
    assert len(tool_payloads) == 1
    assert tool_payloads[0]["reasoning"] == {"effort": "minimal", "exclude": True}

    # SSE streaming caches Tier 0 sampler stripping after Turn 1 and skips 400 on Turn 2.
    stream_payloads: list[dict] = []

    def stream_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        stream_payloads.append(body)
        if "dry_multiplier" in body:
            return httpx.Response(400, json={"error": "Unsupported dry_multiplier"})
        sse = (
            b'data: {"choices":[{"delta":{"content":"Stream ok"}}]}\n\n'
            b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
            b"data: [DONE]\n\n"
        )
        return httpx.Response(200, content=sse)

    stream_endpoint = ResolvedEndpoint(
        provider_id="p-stream",
        type="openai_compat",
        root_url="https://stream.example.com/v1",
        bearer_token="sk-test",
    )
    stream_prof = ModelProfile(
        provider_id="p-stream",
        model="stream-model",
        samplers=ProseSamplerConfig(preset="balanced"),
        resolved=stream_endpoint,
    )
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(stream_handler))

    out1 = [c async for c in client.stream_chat([{"role": "user", "content": "s1"}], profile=stream_prof, apply_samplers=True)]
    assert "".join(out1) == "Stream ok"
    assert len(stream_payloads) == 2

    stream_payloads.clear()
    out2 = [c async for c in client.stream_chat([{"role": "user", "content": "s2"}], profile=stream_prof, apply_samplers=True)]
    assert "".join(out2) == "Stream ok"
    assert len(stream_payloads) == 1
    assert "dry_multiplier" not in stream_payloads[0]


@pytest.mark.asyncio
async def test_capability_cache_sparse_custom_tiers_and_cross_call_monotonic_merge() -> None:
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        payloads.append(body)
        if isinstance(body.get("reasoning"), dict) and body["reasoning"].get("effort") in ("none", "minimal"):
            return httpx.Response(400, json={"error": "reasoning effort too low"})
        if "min_p" in body:
            return httpx.Response(400, json={"error": "min_p rejected"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Merged ok"}, "finish_reason": "stop"}]})

    endpoint = ResolvedEndpoint(
        provider_id="p-merge",
        type="openrouter",
        root_url="https://openrouter.ai/api/v1",
        bearer_token="sk-or",
    )
    # Sparse custom config with ONLY Tier 1 (`min_p`) and Tier 2 (`top_p`), skipping Tier 0 completely.
    sparse_prof = ModelProfile(
        provider_id="p-merge",
        model="shared/model",
        samplers=ProseSamplerConfig(preset="custom", min_p=0.05, top_p=0.9),
        resolved=endpoint,
    )
    client = LLMClient()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    # 1. Clerk call (apply_samplers=False, disable_reasoning=True) learns reasoning_mode="low".
    await client.complete_text(
        [{"role": "user", "content": "clerk"}], profile=sparse_prof, disable_reasoning=True, apply_samplers=False
    )
    hint = transport_capability_cache.get("p-merge", endpoint.root_url, "shared/model")
    assert hint is not None and hint.reasoning_mode == "low"

    # 2. Actor call (apply_samplers=True, disable_reasoning=False) strips sparse Tier 1 (`min_p`),
    #    setting stripped_sampler_tiers=2 while preserving reasoning_mode="low".
    await client.complete_text(
        [{"role": "user", "content": "actor"}], profile=sparse_prof, disable_reasoning=False, apply_samplers=True
    )
    hint2 = transport_capability_cache.get("p-merge", endpoint.root_url, "shared/model")
    assert hint2 is not None
    assert hint2.stripped_sampler_tiers == 2
    assert hint2.reasoning_mode == "low"

    # 3. Subsequent Clerk & Actor calls both benefit in 1 attempt without clobbering each other.
    payloads.clear()
    await client.complete_text(
        [{"role": "user", "content": "clerk2"}], profile=sparse_prof, disable_reasoning=True, apply_samplers=False
    )
    await client.complete_text(
        [{"role": "user", "content": "actor2"}], profile=sparse_prof, disable_reasoning=False, apply_samplers=True
    )
    assert len(payloads) == 2
    assert payloads[0]["reasoning"] == {"effort": "low", "exclude": True}
    assert "min_p" not in payloads[1]
    assert payloads[1]["top_p"] == 0.9


@pytest.mark.asyncio
async def test_capability_cache_non_poisoning_ttl_lru_and_probe_invalidation(
    empty_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. LRU eviction & TTL expiry unit check.
    fake_now = [100.0]
    cache = TransportCapabilityCache(max_entries=2, ttl_seconds=1800.0, clock=lambda: fake_now[0])
    for name in ("m1", "m2", "m3"):
        cache.record_downgrade(
            provider_scope="p1",
            root_url="https://api.example.com/v1/",
            model=name,
            initial_payload={"min_p": 0.05},
            final_payload={},
            disable_reasoning=False,
        )
    assert cache.get("p1", "https://api.example.com/v1", "m1") is None
    assert cache.get("p1", "https://api.example.com/v1", "m2") is not None
    assert cache.get("p1", "https://api.example.com/v1", "m3") is not None
    fake_now[0] += 1800.0
    assert cache.get("p1", "https://api.example.com/v1", "m2") is None

    # 2. All-failed 400s, stream_options-only retries, and AI Horde model fallbacks never poison cache.
    client = LLMClient()
    endpoint = ResolvedEndpoint(
        provider_id="p-safe",
        type="openai_compat",
        root_url="https://safe.example.com/v1",
        bearer_token="sk-test",
    )
    prof = ModelProfile(
        provider_id="p-safe",
        model="m-safe",
        samplers=ProseSamplerConfig(preset="balanced"),
        resolved=endpoint,
    )

    def always_fail(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "still bad"})

    client._client = httpx.AsyncClient(transport=httpx.MockTransport(always_fail))
    with pytest.raises(httpx.HTTPStatusError):
        await client.complete_text([{"role": "user", "content": "fail"}], profile=prof, apply_samplers=True)
    assert transport_capability_cache.get("p-safe", endpoint.root_url, "m-safe") is None

    def stream_opts_only(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        if "stream_options" in body:
            return httpx.Response(400, json={"error": "Unsupported parameter: stream_options"})
        return httpx.Response(200, content=b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')

    client._client = httpx.AsyncClient(transport=httpx.MockTransport(stream_opts_only))
    out = [c async for c in client.stream_chat([{"role": "user", "content": "s"}], profile=prof, apply_samplers=True)]
    assert "".join(out) == "ok"
    assert transport_capability_cache.get("p-safe", endpoint.root_url, "m-safe") is None

    # AI Horde resolve_model_fallback after prior 400 retry must not poison fallback or original cache key.
    horde_ep = ResolvedEndpoint(
        provider_id="p-horde",
        type="aihorde",
        root_url="https://oai.stablehorde.net/v1",
        bearer_token="0000000000",
    )
    horde_prof = ModelProfile(
        provider_id="p-horde",
        model="model-a",
        samplers=ProseSamplerConfig(preset="custom", min_p=0.05),
        resolved=horde_ep,
    )

    def horde_fallback_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "model-b"}]})
        body = json.loads(request.read())
        if body["model"] == "model-a" and "min_p" in body:
            return httpx.Response(400, json={"error": "bad min_p"})
        if body["model"] == "model-a":
            return httpx.Response(404, json={"error": "model not available"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "fallback ok"}, "finish_reason": "stop"}]})

    client._client = httpx.AsyncClient(transport=httpx.MockTransport(horde_fallback_handler))
    res_fb = await client.complete_text([{"role": "user", "content": "hi"}], profile=horde_prof, apply_samplers=True)
    assert res_fb == "fallback ok"
    assert transport_capability_cache.get("p-horde", horde_ep.root_url, "model-a") is None
    assert transport_capability_cache.get("p-horde", horde_ep.root_url, "model-b") is None

    # 3. Cached ProbeService.probe(force=False) does NOT clear cache; _run & invalidate & router probes DO.
    from fastapi.testclient import TestClient
    from app import main as main_module
    from app.auth import get_current_user
    from app.db.provider_store import ProviderStore
    from app.providers.local_relay import local_relay_hub
    from app.routers import providers as providers_router
    from app.schemas.provider import ProviderProbeResponse
    from tests.factories import seed_user

    monkeypatch.setattr(settings, "allow_user_providers", True)
    monkeypatch.setattr(settings, "provider_credential_store", "prefer_server")
    store = ProviderStore(empty_repo.db_path)
    user = seed_user(empty_repo)
    rec = store.create(
        name="Server OAI",
        type="openai_compat",
        scope="user",
        owner_id=user.id,
        color="#64748b",
        is_enabled=True,
        base_url="https://probe.example.com/v1",
        bearer_token="sk-probe",
        network_restricted=False,
    )
    ps = ProbeService()
    monkeypatch.setattr(
        "app.providers.probe._probe_once",
        AsyncMock(return_value=SimpleNamespace(reachable=True, protocol="openai_compat", models=[], error_code=None, error=None)),
    )
    # Seed cached probe entry, then learn a runtime hint.
    await ps.probe(rec, store, force=True)
    transport_capability_cache.record_downgrade(
        provider_scope=rec.id,
        root_url="https://probe.example.com/v1",
        model="m1",
        initial_payload={"min_p": 0.05},
        final_payload={},
        disable_reasoning=False,
    )
    # Cached hit must preserve hint.
    cached_probe = await ps.probe(rec, store, force=False)
    assert cached_probe.from_cache is True
    assert transport_capability_cache.get(rec.id, "https://probe.example.com/v1", "m1") is not None

    # Forced live probe (_run) must clear hint.
    live_probe = await ps.probe(rec, store, force=True)
    assert live_probe.from_cache is False
    assert transport_capability_cache.get(rec.id, "https://probe.example.com/v1", "m1") is None

    # ProbeService.invalidate must also clear hint.
    transport_capability_cache.record_downgrade(
        provider_scope=rec.id,
        root_url="https://probe.example.com/v1",
        model="m1",
        initial_payload={"min_p": 0.05},
        final_payload={},
        disable_reasoning=False,
    )
    ps.invalidate(rec.id)
    assert transport_capability_cache.get(rec.id, "https://probe.example.com/v1", "m1") is None

    # Browser-relayed probe and report_client_probe must both clear hint.
    browser_rec = store.create(
        name="Browser OR",
        type="openrouter",
        scope="user",
        owner_id=user.id,
        color="#64748b",
        is_enabled=True,
        base_url="https://openrouter.ai/api/v1",
        bearer_token=None,
        network_restricted=False,
        credential_storage="browser",
    )
    monkeypatch.setattr(providers_router, "_store", lambda: store)
    monkeypatch.setattr(
        local_relay_hub,
        "probe",
        AsyncMock(
            return_value=ProviderProbeResponse(
                provider_id=browser_rec.id,
                reachable=True,
                protocol="openai_compat",
                models=[],
                config_version=browser_rec.version,
                probed_at="2026-12-10T00:00:00Z",
            )
        ),
    )
    main_module.app.dependency_overrides[get_current_user] = lambda: user
    api_client = TestClient(main_module.app)
    try:
        transport_capability_cache.record_downgrade(
            provider_scope=browser_rec.id,
            root_url="https://openrouter.ai/api/v1",
            model="m-br",
            initial_payload={"min_p": 0.05},
            final_payload={},
            disable_reasoning=False,
        )
        resp_relay = api_client.post(f"/api/providers/{browser_rec.id}/probe?force=true")
        assert resp_relay.status_code == 200
        assert transport_capability_cache.get(browser_rec.id, "https://openrouter.ai/api/v1", "m-br") is None

        transport_capability_cache.record_downgrade(
            provider_scope=browser_rec.id,
            root_url="https://openrouter.ai/api/v1",
            model="m-br",
            initial_payload={"min_p": 0.05},
            final_payload={},
            disable_reasoning=False,
        )
        resp_report = api_client.post(
            f"/api/providers/{browser_rec.id}/client-probe",
            json={"reachable": True, "protocol": "openai_compat", "models": [], "config_version": browser_rec.version},
        )
        assert resp_report.status_code == 200
        assert transport_capability_cache.get(browser_rec.id, "https://openrouter.ai/api/v1", "m-br") is None
    finally:
        main_module.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_non_sampler_400_fail_fast_and_negative_sampler_retry_cases() -> None:
    endpoint = ResolvedEndpoint(
        provider_id="p-ff",
        type="openai_compat",
        root_url="https://ff.example.com/v1",
        bearer_token="sk-ff",
    )
    prof = ModelProfile(
        provider_id="p-ff",
        model="gpt-ff",
        samplers=ProseSamplerConfig(preset="balanced"),
        resolved=endpoint,
    )
    client = LLMClient()

    fatal_messages = (
        "context_length_exceeded: too long",
        "maximum context length is 8192 tokens",
        "context length exceeded",
        "insufficient_quota",
        "invalid_api_key provided",
        "model_not_found",
        "The model gpt-99 does not exist",
    )
    for err_msg in fatal_messages:
        assert is_non_sampler_bad_request_error(err_msg.lower()) is True
        # 1. Sync completion aborts after 1 HTTP attempt.
        sync_calls = 0

        def fatal_sync(_req: httpx.Request, msg: str = err_msg) -> httpx.Response:
            nonlocal sync_calls
            sync_calls += 1
            return httpx.Response(400, json={"error": {"message": msg}})

        client._client = httpx.AsyncClient(transport=httpx.MockTransport(fatal_sync))
        with pytest.raises(httpx.HTTPStatusError):
            await client.complete_text([{"role": "user", "content": "hi"}], profile=prof, apply_samplers=True)
        assert sync_calls == 1

        # 2. SSE streaming (`stream_chat_openai`) also aborts after 1 HTTP attempt (no 10x outer loop retry).
        stream_calls = 0

        def fatal_stream(_req: httpx.Request, msg: str = err_msg) -> httpx.Response:
            nonlocal stream_calls
            stream_calls += 1
            return httpx.Response(400, json={"error": {"message": msg}})

        client._client = httpx.AsyncClient(transport=httpx.MockTransport(fatal_stream))
        with pytest.raises(httpx.HTTPStatusError):
            async for _chunk in client.stream_chat([{"role": "user", "content": "hi"}], profile=prof, apply_samplers=True):
                pass
        assert stream_calls == 1

    # Negative check: "Parameter 'dry_multiplier' does not exist" must NOT short-circuit sampler retry!
    assert is_non_sampler_bad_request_error("parameter 'dry_multiplier' does not exist") is False
    proxy_payloads: list[dict] = []

    def proxy_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        proxy_payloads.append(body)
        if "dry_multiplier" in body:
            return httpx.Response(400, json={"error": "Parameter 'dry_multiplier' does not exist"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Recovered proxy"}, "finish_reason": "stop"}]})

    client._client = httpx.AsyncClient(transport=httpx.MockTransport(proxy_handler))
    res_proxy = await client.complete_text([{"role": "user", "content": "hi"}], profile=prof, apply_samplers=True)
    assert res_proxy == "Recovered proxy"
    assert len(proxy_payloads) == 2

    # Negative check: Trap 5 ordering — explicit response_format error containing a non-sampler
    # marker still strips response_format first, AND creates zero capability-cache entries.
    rf_payloads: list[dict] = []

    def rf_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        rf_payloads.append(body)
        if "response_format" in body:
            return httpx.Response(400, json={"error": "response_format unsupported for context window"})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}]})

    rf_prof = ModelProfile(
        provider_id="p-ff",
        model="gpt-rf-only",
        samplers=ProseSamplerConfig(preset="balanced"),
        resolved=endpoint,
    )
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(rf_handler))
    res_rf = await client.complete_text(
        [{"role": "user", "content": "json"}],
        profile=rf_prof,
        json_mode=True,
        apply_samplers=True,
    )
    assert res_rf == '{"ok":true}'
    assert len(rf_payloads) == 2
    assert "response_format" not in rf_payloads[1]
    assert transport_capability_cache.get("p-ff", endpoint.root_url, "gpt-rf-only") is None

    # Negative check: OpenRouter _ReasoningObjectOpenAICompatProvider still steps down reasoning when
    # error text contains both "reasoning" and a non-sampler marker (e.g., "context window").
    or_trap_payloads: list[dict] = []

    def or_trap_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        or_trap_payloads.append(body)
        if isinstance(body.get("reasoning"), dict) and body["reasoning"].get("effort") == "none":
            return httpx.Response(400, json={"error": "reasoning effort invalid for context window"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Reasoning Trap5 ok"}, "finish_reason": "stop"}]})

    or_trap_ep = ResolvedEndpoint(
        provider_id="p-or-trap5",
        type="openrouter",
        root_url="https://openrouter.ai/api/v1",
        bearer_token="sk-or-trap5",
    )
    or_trap_prof = ModelProfile(provider_id="p-or-trap5", model="qwen/trap5-model", resolved=or_trap_ep)
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(or_trap_handler))
    res_or_trap = await client.complete_text(
        [{"role": "user", "content": "hi"}], profile=or_trap_prof, disable_reasoning=True
    )
    assert res_or_trap == "Reasoning Trap5 ok"
    assert len(or_trap_payloads) == 2
    assert or_trap_payloads[1]["reasoning"] == {"effort": "minimal", "exclude": True}


def test_unwindowed_sampler_guard_matrix() -> None:
    balanced = ProseSamplerConfig(preset="balanced")
    custom_pen = ProseSamplerConfig(
        preset="custom",
        min_p=0.05,
        presence_penalty=0.1,
        frequency_penalty=0.15,
        repeat_penalty=1.05,
        repeat_last_n=128,
    )
    custom_freq_only = ProseSamplerConfig(
        preset="custom",
        min_p=0.05,
        presence_penalty=0.1,
        frequency_penalty=0.15,
    )

    # 1. OpenRouter / NanoGPT / WebGPU: named presets strip unwindowed penalties even on short turns.
    for ptype in ("openrouter", "nanogpt", "webgpu"):
        short_preset = resolve_wire_samplers(
            balanced, target_format="openai", provider_type=ptype, model="moonshotai/kimi-k3", max_tokens=1024
        )
        assert "frequency_penalty" not in short_preset
        assert "repetition_penalty" not in short_preset
        assert short_preset["presence_penalty"] == SAMPLER_PRESETS["balanced"]["presence_penalty"]

        # Short-turn custom (<= 1024) keeps explicit frequency_penalty & repetition_penalty.
        short_custom = resolve_wire_samplers(
            custom_pen, target_format="openai", provider_type=ptype, model="moonshotai/kimi-k3", max_tokens=1024
        )
        assert short_custom["frequency_penalty"] == 0.15
        assert short_custom["repetition_penalty"] == 1.05

        # Long-form custom (> 1024 or long_form=True even with max_tokens=512) strips unwindowed penalties.
        long_custom = resolve_wire_samplers(
            custom_pen, target_format="openai", provider_type=ptype, model="moonshotai/kimi-k3", max_tokens=4096
        )
        assert "frequency_penalty" not in long_custom
        assert "repetition_penalty" not in long_custom
        assert long_custom["presence_penalty"] == 0.1

        chapter_512 = resolve_wire_samplers(
            custom_pen,
            target_format="openai",
            provider_type=ptype,
            model="moonshotai/kimi-k3",
            max_tokens=512,
            long_form=True,
        )
        assert "frequency_penalty" not in chapter_512
        assert "repetition_penalty" not in chapter_512
        assert chapter_512["presence_penalty"] == 0.1

    # 2. Native Ollama and browser_ollama canonical relay stay windowed on long-form chapters.
    ol_long = resolve_wire_samplers(
        balanced, target_format="ollama", provider_type="ollama", model="qwen2.5:14b", max_tokens=4096, long_form=True
    )
    assert ol_long["repeat_penalty"] == SAMPLER_PRESETS["balanced"]["repeat_penalty"]
    assert ol_long["frequency_penalty"] == SAMPLER_PRESETS["balanced"]["frequency_penalty"]
    assert ol_long["repeat_last_n"] == SAMPLER_PRESETS["balanced"]["repeat_last_n"]

    rel_ol_long = resolve_wire_samplers(
        custom_freq_only,
        target_format="canonical",
        provider_type="browser_ollama",
        model="qwen2.5:14b",
        max_tokens=4096,
        long_form=True,
    )
    assert rel_ol_long["frequency_penalty"] == 0.15

    # 3. Generic openai_compat without repeat_last_n (or freq-only custom) drops unwindowed penalties on long-form.
    oai_no_window = resolve_wire_samplers(
        balanced,
        target_format="openai",
        provider_type="openai_compat",
        model="vllm-model",
        supported_parameters=("min_p", "presence_penalty", "frequency_penalty", "repetition_penalty"),
        max_tokens=1024,
    )
    assert oai_no_window == {"min_p": 0.05, "presence_penalty": 0.1}

    oai_freq_only_long = resolve_wire_samplers(
        custom_freq_only,
        target_format="openai",
        provider_type="openai_compat",
        model="vllm-model",
        max_tokens=2048,
    )
    assert oai_freq_only_long == {"min_p": 0.05, "presence_penalty": 0.1}

    # Generic openai_compat WITH repeat_last_n preserves full windowed preset on long-form.
    oai_windowed_long = resolve_wire_samplers(
        balanced,
        target_format="openai",
        provider_type="openai_compat",
        model="llama.cpp-model",
        max_tokens=4096,
        long_form=True,
    )
    assert oai_windowed_long["repeat_last_n"] == 128
    assert oai_windowed_long["frequency_penalty"] == 0.1
    assert oai_windowed_long["repetition_penalty"] == 1.03


@pytest.mark.asyncio
async def test_long_form_tier1_cascade_and_capability_cache_non_inflation(monkeypatch) -> None:
    transport_capability_cache.clear()
    endpoint = ResolvedEndpoint(
        provider_id="p-tier1",
        type="openai_compat",
        root_url="http://localhost:8080/v1",
        bearer_token="sk-t1",
    )
    monkeypatch.setattr(
        "app.engine.llm.discovery_and_target.resolve_system_profile",
        lambda _p, _r: endpoint,
    )

    # 1. Sync long_form=True with max_tokens=512: Tier-1 HTTP 400 on repeat_last_n cascades to drop
    # frequency_penalty & repetition_penalty while keeping min_p & presence_penalty, and caches tier=1 only!
    sent_sync: list[dict] = []

    def sync_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        sent_sync.append(body)
        if "repeat_last_n" in body or "dry_multiplier" in body:
            return httpx.Response(400, json={"error": "Unsupported parameter: repeat_last_n"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Long ok"}, "finish_reason": "stop"}]},
        )

    prof = ModelProfile(
        provider_id="p-tier1",
        model="strict-gateway",
        max_tokens=512,
        samplers=ProseSamplerConfig(preset="balanced"),
        resolved=endpoint,
    )
    client = LLMClient()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(sync_handler))

    out1 = await client.complete_text(
        [{"role": "user", "content": "chapter"}],
        profile=prof,
        apply_samplers=True,
        long_form=True,
    )
    assert out1 == "Long ok"
    assert len(sent_sync) == 2
    assert "repeat_last_n" not in sent_sync[1]
    assert "frequency_penalty" not in sent_sync[1]
    assert "repetition_penalty" not in sent_sync[1]
    assert sent_sync[1]["min_p"] == 0.05
    assert sent_sync[1]["presence_penalty"] == 0.1

    hint = transport_capability_cache.get("p-tier1", endpoint.root_url, "strict-gateway")
    assert hint is not None
    assert hint.stripped_sampler_tiers == 1

    # Turn 2 via streaming: cache applies Tier 1 and post-apply guard strips unwindowed penalties on 1st try!
    sent_stream: list[dict] = []

    def stream_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        sent_stream.append(body)
        return httpx.Response(
            200,
            content=b'data: {"choices":[{"delta":{"content":"Streamed"}}]}\n\ndata: [DONE]\n\n',
            headers={"content-type": "text/event-stream"},
        )

    client._client = httpx.AsyncClient(transport=httpx.MockTransport(stream_handler))
    chunks = [
        c
        async for c in client.stream_chat(
            [{"role": "user", "content": "chapter 2"}],
            profile=prof,
            apply_samplers=True,
            long_form=True,
        )
    ]
    assert "".join(chunks) == "Streamed"
    assert len(sent_stream) == 1
    assert "repeat_last_n" not in sent_stream[0]
    assert "frequency_penalty" not in sent_stream[0]
    assert "repetition_penalty" not in sent_stream[0]
    assert sent_stream[0]["min_p"] == 0.05
    assert sent_stream[0]["presence_penalty"] == 0.1

    # 2. Genuine Tier-2 rejection on stream still records stripped_sampler_tiers == 2.
    transport_capability_cache.clear()
    stream_tier2: list[dict] = []

    def stream_tier2_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        stream_tier2.append(body)
        if "dry_multiplier" in body:
            return httpx.Response(400, json={"error": "Unsupported: dry_multiplier"})
        if "min_p" in body:
            return httpx.Response(400, json={"error": "Unsupported: min_p"})
        return httpx.Response(
            200,
            content=b'data: {"choices":[{"delta":{"content":"T2"}}]}\n\ndata: [DONE]\n\n',
            headers={"content-type": "text/event-stream"},
        )

    client._client = httpx.AsyncClient(transport=httpx.MockTransport(stream_tier2_handler))
    _ = [
        c
        async for c in client.stream_chat(
            [{"role": "user", "content": "chapter 3"}],
            profile=prof,
            apply_samplers=True,
            long_form=True,
        )
    ]
    assert len(stream_tier2) == 3
    hint2 = transport_capability_cache.get("p-tier1", endpoint.root_url, "strict-gateway")
    assert hint2 is not None
    assert hint2.stripped_sampler_tiers == 2


@pytest.mark.asyncio
async def test_chapter_novelizer_forwards_long_form_and_guards_openrouter(monkeypatch) -> None:
    from app.engine.chapter_novelizer import stream_chapter_novelization

    or_ep = ResolvedEndpoint(
        provider_id="p-or-chap",
        type="openrouter",
        root_url="https://openrouter.ai/api/v1",
        bearer_token="sk-or",
    )
    chap_prof = ModelProfile(
        provider_id="p-or-chap",
        model="moonshotai/kimi-k3",
        max_tokens=4096,
        samplers=ProseSamplerConfig(preset="balanced"),
        resolved=or_ep,
    )
    clerk_prof = ModelProfile(model="clerk-model", resolved=or_ep)
    sent_payloads: list[dict] = []

    def or_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        sent_payloads.append(body)
        return httpx.Response(
            200,
            content=b'data: {"choices":[{"delta":{"content":"Clean chapter prose."}}]}\n\ndata: [DONE]\n\n',
            headers={"content-type": "text/event-stream"},
        )

    monkeypatch.setattr("app.engine.llm.discovery_and_target.resolve_system_profile", lambda _p, _r: or_ep)
    real_llm = LLMClient()
    real_llm._client = httpx.AsyncClient(transport=httpx.MockTransport(or_handler))
    monkeypatch.setattr(real_llm, "complete_structured", AsyncMock(side_effect=RuntimeError("skip meta")))

    loc = LocationNode(
        id="loc1",
        world_id="w1",
        name="Great Hall",
        summary="Marble hall.",
        description="Sunlit hall.",
    )
    wsnap = WorldStateSnapshot(
        turn_id="t1",
        world_timestamp="2026-12-10 08:15",
        active_location_id="loc1",
    )
    state = CharacterStateSnapshot(
        turn_id="t1",
        character_id="c1",
        current_location_id="loc1",
        mood_label="Calm",
        active_want="Orient",
        active_plan="Observe",
    )
    pre = PreTurnAnalysis(
        user_sentiment="neutral",
        subtext_interpretation="calm",
        spatial_intent="stay",
    )
    turn = TurnNodeRecord(
        id="t1",
        campaign_id="camp1",
        parent_turn_id=None,
        depth_index=0,
        user_message="Begin",
        actor_id="__narrator__",
        raw_prose="The heavy oak doors swung shut.",
        cognition=CognitionBlock(),
        pre_turn=pre,
        world_snapshot=wsnap,
        character_state=state,
        character_states={"c1": state},
        created_at="2026-12-10T00:00:00Z",
    )
    bundle = CampaignStateBundle(
        campaign=CampaignRecord(
            id="camp1",
            name="St. Jude",
            world_id="w1",
            character_id="c1",
            active_leaf_turn_id="t1",
            created_at="2026-12-10T00:00:00Z",
        ),
        active_branch_turns=[turn],
        all_turn_nodes=[turn],
        current_world_snapshot=wsnap,
        current_character_state=state,
        character_states={"c1": state},
        active_location=loc,
        neighbor_locations=[],
        visible_locations=[loc],
        character_records={},
        episodic_chunks=[],
    )

    events = [
        evt
        async for evt in stream_chapter_novelization(
            [turn],
            bundle,
            world_name="St. Jude's Academy",
            chapter_number=1,
            chapter_profile=chap_prof,
            clerk_profile=clerk_prof,
            chapter_max_tokens=4096,
            resolved_prompts={},
            llm=real_llm,
        )
    ]
    assert any(e.get("event") == "complete" for e in events)
    assert len(sent_payloads) == 1
    assert "frequency_penalty" not in sent_payloads[0]
    assert "repetition_penalty" not in sent_payloads[0]
    assert sent_payloads[0]["min_p"] == 0.05
    assert sent_payloads[0]["presence_penalty"] == 0.1


@pytest.mark.asyncio
async def test_chapter_novelizer_preserves_windowed_ollama_samplers_and_forwards_long_form(
    monkeypatch,
) -> None:
    from app.engine.chapter_novelizer import stream_chapter_novelization

    ol_ep = ResolvedEndpoint(
        provider_id="p-ol-chap",
        type="ollama",
        root_url="http://localhost:11434",
    )
    chap_prof = ModelProfile(
        provider_id="p-ol-chap",
        model="qwen2.5:14b",
        max_tokens=4096,
        samplers=ProseSamplerConfig(preset="balanced"),
        resolved=ol_ep,
    )
    clerk_prof = ModelProfile(model="qwen2.5:14b", resolved=ol_ep)
    sent_payloads: list[dict] = []

    def ol_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        sent_payloads.append(body)
        return httpx.Response(
            200,
            content=json.dumps(
                {"message": {"content": "Clean ollama chapter."}, "done": True}
            ).encode("utf-8")
            + b"\n",
            headers={"content-type": "application/x-ndjson"},
        )

    monkeypatch.setattr("app.engine.llm.discovery_and_target.resolve_system_profile", lambda _p, _r: ol_ep)
    real_llm = LLMClient()
    real_llm._client = httpx.AsyncClient(transport=httpx.MockTransport(ol_handler))
    monkeypatch.setattr(real_llm, "complete_structured", AsyncMock(side_effect=RuntimeError("skip meta")))

    loc = LocationNode(
        id="loc1",
        world_id="w1",
        name="Great Hall",
        summary="Marble hall.",
        description="Sunlit hall.",
    )
    wsnap = WorldStateSnapshot(
        turn_id="t1",
        world_timestamp="2026-12-10 08:15",
        active_location_id="loc1",
    )
    state = CharacterStateSnapshot(
        turn_id="t1",
        character_id="c1",
        current_location_id="loc1",
        mood_label="Calm",
        active_want="Orient",
        active_plan="Observe",
    )
    pre = PreTurnAnalysis(
        user_sentiment="neutral",
        subtext_interpretation="calm",
        spatial_intent="stay",
    )
    turn = TurnNodeRecord(
        id="t1",
        campaign_id="camp1",
        parent_turn_id=None,
        depth_index=0,
        user_message="Begin",
        actor_id="__narrator__",
        raw_prose="The heavy oak doors swung shut.",
        cognition=CognitionBlock(),
        pre_turn=pre,
        world_snapshot=wsnap,
        character_state=state,
        character_states={"c1": state},
        created_at="2026-12-10T00:00:00Z",
    )
    bundle = CampaignStateBundle(
        campaign=CampaignRecord(
            id="camp1",
            name="St. Jude",
            world_id="w1",
            character_id="c1",
            active_leaf_turn_id="t1",
            created_at="2026-12-10T00:00:00Z",
        ),
        active_branch_turns=[turn],
        all_turn_nodes=[turn],
        current_world_snapshot=wsnap,
        current_character_state=state,
        character_states={"c1": state},
        active_location=loc,
        neighbor_locations=[],
        visible_locations=[loc],
        character_records={},
        episodic_chunks=[],
    )

    events = [
        evt
        async for evt in stream_chapter_novelization(
            [turn],
            bundle,
            world_name="St. Jude's Academy",
            chapter_number=1,
            chapter_profile=chap_prof,
            clerk_profile=clerk_prof,
            chapter_max_tokens=4096,
            resolved_prompts={},
            llm=real_llm,
        )
    ]
    assert any(e.get("event") == "complete" for e in events)
    assert len(sent_payloads) == 1
    opts = sent_payloads[0]["options"]
    assert opts["repeat_last_n"] == 128
    assert opts["frequency_penalty"] == 0.1
    assert opts["repeat_penalty"] == 1.03
    assert opts["min_p"] == 0.05

    # Also verify a stream_chat spy receives long_form=True from chapter_novelizer.
    spy_calls: list[dict] = []

    class _SpyLlm:
        async def complete_structured(self, *_args: object, **_kwargs: object) -> object:
            raise RuntimeError("skip meta")

        async def stream_chat(
            self,
            _messages: list[dict[str, str]],
            *,
            temperature: float = 0.7,
            max_tokens: int = 1024,
            disable_reasoning: bool = False,
            profile: ModelProfile | None = None,
            apply_samplers: bool = False,
            long_form: bool = False,
        ):
            spy_calls.append(
                {
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "disable_reasoning": disable_reasoning,
                    "profile": profile,
                    "apply_samplers": apply_samplers,
                    "long_form": long_form,
                }
            )
            yield "Spied chapter prose."

    spy_events = [
        evt
        async for evt in stream_chapter_novelization(
            [turn],
            bundle,
            world_name="St. Jude's Academy",
            chapter_number=1,
            chapter_profile=chap_prof,
            clerk_profile=clerk_prof,
            chapter_max_tokens=2048,
            resolved_prompts={},
            llm=_SpyLlm(),  # type: ignore[arg-type]
        )
    ]
    assert any(e.get("event") == "complete" for e in spy_events)
    assert len(spy_calls) == 1
    assert spy_calls[0]["long_form"] is True
    assert spy_calls[0]["apply_samplers"] is True


@pytest.mark.asyncio
async def test_relay_transport_and_hub_forward_long_form_preset_and_guarded_samplers() -> None:
    import asyncio
    import time

    from app.engine import llm_client as llm_facade_mod
    from app.engine.llm import transport_relay
    from app.engine.llm.discovery_and_target import CallTarget
    from app.engine.llm.transport_relay import complete_text_relay, stream_chat_relay
    from app.providers.local_relay import LocalRelayHub, _RelaySession

    sent_payloads: list[dict] = []

    class _DummyWs:
        async def send_json(self, payload: dict) -> None:
            sent_payloads.append(payload)

    hub = LocalRelayHub()
    session = _RelaySession(user_id="u1", tab_id="t1", websocket=_DummyWs())  # type: ignore[arg-type]
    hub._sessions["u1"] = {"t1": session}

    orig_transport_hub = transport_relay.local_relay_hub
    orig_facade_hub = llm_facade_mod.local_relay_hub
    transport_relay.local_relay_hub = hub
    llm_facade_mod.local_relay_hub = hub
    try:
        target = CallTarget(
            provider_id="p-or-relay",
            provider_type="openrouter",
            provider_name="OpenRouter",
            provider_color="purple",
            root_url="https://openrouter.ai/api/v1",
            native_headers={},
            openai_headers={},
            owner_id="u1",
            caller_user_id="u1",
            credential_storage="browser",
        )
        profile = ModelProfile(
            provider_id="p-or-relay",
            model="moonshotai/kimi-k3",
            samplers=ProseSamplerConfig(
                preset="custom",
                frequency_penalty=0.12,
                repeat_penalty=1.04,
                min_p=0.05,
            ),
        )

        # 1) Short-turn complete_text_relay preserves Custom frequency/repeat penalties + forwards sampler_preset.
        complete_task = asyncio.create_task(
            complete_text_relay(
                messages=[{"role": "user", "content": "hi"}],
                active_profile=profile,
                target=target,
                temperature=0.75,
                max_tokens=256,
                json_mode=False,
                json_schema=None,
                disable_reasoning=False,
                started_at=time.monotonic(),
                apply_samplers=True,
                long_form=False,
            )
        )
        await asyncio.sleep(0)
        assert len(sent_payloads) == 1
        complete_req = sent_payloads[0]
        assert complete_req["options"]["sampler_preset"] == "custom"
        assert "long_form" not in complete_req["options"]
        assert complete_req["options"]["samplers"] == {
            "frequency_penalty": 0.12,
            "repeat_penalty": 1.04,
            "min_p": 0.05,
        }
        await hub.handle_message(
            session,
            {"type": "llm.done", "request_id": complete_req["request_id"], "content": "Relay complete"},
        )
        assert await complete_task == "Relay complete"

        # 2) Long-form stream_chat_relay strips unwindowed penalties while forwarding sampler_preset & long_form=True.
        sent_payloads.clear()

        async def _collect_stream() -> str:
            chunks: list[str] = []
            async for chunk in stream_chat_relay(
                messages=[{"role": "user", "content": "chapter"}],
                active_profile=profile,
                target=target,
                disable_reasoning=False,
                cache_breakpoints=None,
                started_at=time.monotonic(),
                apply_samplers=True,
                long_form=True,
            ):
                chunks.append(chunk)
            return "".join(chunks)

        stream_task = asyncio.create_task(_collect_stream())
        await asyncio.sleep(0)
        assert len(sent_payloads) == 1
        stream_req = sent_payloads[0]
        assert stream_req["options"]["sampler_preset"] == "custom"
        assert stream_req["options"]["long_form"] is True
        assert stream_req["options"]["samplers"] == {"min_p": 0.05}
        await hub.handle_message(
            session,
            {"type": "llm.chunk", "request_id": stream_req["request_id"], "delta": "Relay stream"},
        )
        await hub.handle_message(
            session,
            {"type": "llm.done", "request_id": stream_req["request_id"], "content": "Relay stream"},
        )
        assert await stream_task == "Relay stream"
    finally:
        transport_relay.local_relay_hub = orig_transport_hub
        llm_facade_mod.local_relay_hub = orig_facade_hub
