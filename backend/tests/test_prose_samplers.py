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
from app.providers.endpoint import ResolvedEndpoint
from app.providers.openrouter_catalog import parse_openrouter_models_payload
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

    # Claude omits top_p when temperature is sent.
    grounded = ProseSamplerConfig(preset="grounded")
    claude_wire = resolve_wire_samplers(
        grounded,
        target_format="openai",
        provider_type="openrouter",
        model="anthropic/claude-3.7-sonnet",
    )
    assert "top_p" not in claude_wire
    assert claude_wire["frequency_penalty"] == SAMPLER_PRESETS["grounded"]["frequency_penalty"]

    # OpenRouter supported_parameters intersection.
    or_wire = resolve_wire_samplers(
        anti,
        target_format="openai",
        provider_type="openrouter",
        model="deepseek/deepseek-chat",
        supported_parameters=("temperature", "top_p", "frequency_penalty", "repetition_penalty"),
    )
    assert set(or_wire.keys()) == {"frequency_penalty", "repetition_penalty"}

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
