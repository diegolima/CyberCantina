"""Tests for opt-in Claude prompt caching, 4-Zone breakpoints, response_format safety, and cache telemetry."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from app.config import ModelProfile
from app.db.provider_store import ProviderStore
from app.engine.llm_client import (
    build_call_target,
    compute_four_zone_cache_breakpoints,
    extract_cache_token_usage,
)
from app.engine.phase4_prose import stream_phase4_prose
from app.engine.telemetry import TurnTelemetryCollector, active_turn_telemetry
from app.providers.endpoint import ResolvedEndpoint
from app.providers.local_relay import LocalRelayHub, RelayStreamUsage, _RelaySession
from app.providers.openai_compat import (
    AIHordeProvider,
    NanoGPTProvider,
    OpenAICompatProvider,
    OpenRouterProvider,
    apply_prompt_cache_control,
    has_prompt_cache_control,
    is_claude_model_id,
    strip_prompt_cache_control,
)
from app.providers.resolver import resolve_endpoint
from app.schemas.character import BaselinePsyche, CharacterRecord, CharacterStateSnapshot
from app.schemas.provider import resolve_prompt_cache_ttl
from app.schemas.turn import PreTurnAnalysis
from app.schemas.world import LocationNode


# --------------------------------------------------------------------- schema & store
def test_resolve_prompt_cache_ttl_defaults_and_clamps() -> None:
    assert resolve_prompt_cache_ttl("openrouter", None) == "off"
    assert resolve_prompt_cache_ttl("openrouter", "5m") == "5m"
    assert resolve_prompt_cache_ttl("openrouter", "1h") == "1h"
    assert resolve_prompt_cache_ttl("openrouter", "invalid") == "off"
    assert resolve_prompt_cache_ttl("openai_compat", None) == "off"
    assert resolve_prompt_cache_ttl("openai_compat", "1h") == "1h"
    # Unsupported types always clamp to off
    for unsupported in ("ollama", "nanogpt", "aihorde", "browser_ollama", "webgpu"):
        assert resolve_prompt_cache_ttl(unsupported, "5m") == "off"
        assert resolve_prompt_cache_ttl(unsupported, "1h") == "off"


def test_provider_store_prompt_cache_ttl_lifecycle_and_legacy_rows(tmp_path: Path) -> None:
    from app.db.repository import CantinaRepository

    db_path = str(tmp_path / "cache_ttl.db")
    CantinaRepository(db_path=db_path).init_db()
    store = ProviderStore(db_path)

    or_default = store.create(
        name="OR Default",
        type="openrouter",
        scope="system",
        owner_id=None,
        color="purple",
        is_enabled=True,
        base_url="https://openrouter.ai/api/v1",
        bearer_token="sk-or",
        network_restricted=False,
    )
    assert or_default.prompt_cache_ttl == "off"

    oai_opt_in = store.create(
        name="LiteLLM",
        type="openai_compat",
        scope="system",
        owner_id=None,
        color="cyan",
        is_enabled=True,
        base_url="https://proxy.example.com/v1",
        bearer_token="sk-proxy",
        network_restricted=False,
        prompt_cache_ttl="1h",
    )
    assert oai_opt_in.prompt_cache_ttl == "1h"

    # Partial update omitting prompt_cache_ttl preserves existing "1h"
    renamed = store.update(
        oai_opt_in.id,
        expected_version=oai_opt_in.version,
        name="LiteLLM Renamed",
    )
    assert renamed.prompt_cache_ttl == "1h"

    # Explicit update switches to 5m, and resolver propagates onto ResolvedEndpoint
    updated = store.update(
        renamed.id,
        expected_version=renamed.version,
        prompt_cache_ttl="5m",
    )
    assert updated.prompt_cache_ttl == "5m"
    ep = resolve_endpoint(
        ModelProfile(provider_id=updated.id, model="claude-sonnet-4"),
        user_id=None,
        role="actor",
        store=store,
    )
    assert ep is not None
    assert ep.prompt_cache_ttl == "5m"

    # Unsupported provider types ignore prompt_cache_ttl and force "off"
    nanogpt = store.create(
        name="NG",
        type="nanogpt",
        scope="system",
        owner_id=None,
        color="bronze",
        is_enabled=True,
        base_url="https://nano-gpt.com/api/v1",
        bearer_token="sk-ng",
        network_restricted=False,
        prompt_cache_ttl="1h",
    )
    assert nanogpt.prompt_cache_ttl == "off"

    # Simulate legacy DB row missing prompt_cache_ttl in settings_json
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "UPDATE providers SET settings_json = ? WHERE id = ?",
            (json.dumps({"base_url": "https://openrouter.ai/api/v1"}), or_default.id),
        )
        conn.commit()
    finally:
        conn.close()
    reloaded = store.get(or_default.id)
    assert reloaded is not None
    assert reloaded.prompt_cache_ttl == "off"


def test_providers_router_prompt_cache_ttl_crud(api_env, api_user_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _repo, _media_dir = api_env
    admin_h, _aid, _tok = api_user_factory("admin_cache", role="admin")

    async def _allow_dns(_url: Any, *, allow_private: bool) -> None:
        return None

    monkeypatch.setattr("app.routers.providers.assert_url_allowed", _allow_dns)

    res = client.post(
        "/api/providers",
        headers=admin_h,
        json={
            "name": "OR Cached",
            "type": "openrouter",
            "scope": "system",
            "color": "purple",
            "is_enabled": True,
            "settings": {
                "base_url": "https://openrouter.ai/api/v1",
                "bearer_token": "sk-or-test",
                "prompt_cache_ttl": "5m",
            },
        },
    )
    assert res.status_code == 201, res.text
    created = res.json()
    assert created["prompt_cache_ttl"] == "5m"

    # Partial update without prompt_cache_ttl preserves 5m
    r_patch_name = client.put(
        f"/api/providers/{created['id']}",
        headers=admin_h,
        json={"expected_version": created["version"], "name": "OR Cached v2"},
    )
    assert r_patch_name.status_code == 200
    assert r_patch_name.json()["prompt_cache_ttl"] == "5m"

    # Explicit update changes to 1h
    r_patch_ttl = client.put(
        f"/api/providers/{created['id']}",
        headers=admin_h,
        json={"expected_version": r_patch_name.json()["version"], "prompt_cache_ttl": "1h"},
    )
    assert r_patch_ttl.status_code == 200
    assert r_patch_ttl.json()["prompt_cache_ttl"] == "1h"


# ------------------------------------------------------------ 4-zone breakpoints & payloads
def test_compute_four_zone_cache_breakpoints_layout_cases() -> None:
    # Single or empty message -> no breakpoints (cannot exclude Zone 4)
    assert compute_four_zone_cache_breakpoints([]) == ()
    assert compute_four_zone_cache_breakpoints([{"role": "user", "content": "hi"}]) == ()

    # Zone 1 + Zone 4 only -> (0,)
    z1_z4 = [
        {"role": "system", "content": "Zone 1 static"},
        {"role": "user", "content": "Zone 4 ephemeral"},
    ]
    assert compute_four_zone_cache_breakpoints(z1_z4) == (0,)

    # Zone 1 + Zone 2 + Zone 4 -> (0, 1)
    z1_z2_z4 = [
        {"role": "system", "content": "Zone 1 static"},
        {"role": "system", "content": "Zone 2 episodic"},
        {"role": "user", "content": "Zone 4 ephemeral"},
    ]
    assert compute_four_zone_cache_breakpoints(z1_z2_z4) == (0, 1)

    # Zone 1 + Zone 2 + Zone 3 turns + Zone 4 -> (0, 1, len-2), never Zone 4
    z_all = [
        {"role": "system", "content": "Zone 1"},
        {"role": "system", "content": "Zone 2"},
        {"role": "user", "content": "Turn 1 user"},
        {"role": "assistant", "content": "Turn 1 assistant"},
        {"role": "user", "content": "Zone 4 ephemeral"},
    ]
    assert compute_four_zone_cache_breakpoints(z_all) == (0, 1, 3)

    # Empty/whitespace blocks are skipped
    z_empty = [
        {"role": "system", "content": "Zone 1"},
        {"role": "system", "content": "   "},
        {"role": "assistant", "content": ""},
        {"role": "user", "content": "Zone 4"},
    ]
    assert compute_four_zone_cache_breakpoints(z_empty) == (0,)


def test_openai_compat_cache_control_injection_claude_only_and_non_mutating() -> None:
    assert is_claude_model_id("anthropic/claude-sonnet-4")
    assert is_claude_model_id("bedrock/anthropic.claude-3-7-sonnet-20250219-v1:0")
    assert not is_claude_model_id("deepseek/deepseek-chat")

    orig_msgs = [
        {"role": "system", "content": "Zone 1"},
        {"role": "system", "content": "Zone 2"},
        {"role": "assistant", "content": "Earlier prose"},
        {"role": "user", "content": "Zone 4"},
    ]
    or_adapter = OpenRouterProvider()
    payload_5m = or_adapter.build_chat_payload(
        model="anthropic/claude-3.7-sonnet",
        messages=orig_msgs,
        temperature=0.7,
        max_tokens=512,
        stream=True,
        prompt_cache_ttl="5m",
        cache_breakpoints=(0, 1, 2),
    )
    # Original input list and dicts are never mutated
    assert isinstance(orig_msgs[0]["content"], str)
    assert payload_5m["messages"][0]["content"] == [
        {"type": "text", "text": "Zone 1", "cache_control": {"type": "ephemeral"}}
    ]
    assert payload_5m["messages"][1]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert payload_5m["messages"][2]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert payload_5m["messages"][3]["content"] == "Zone 4"

    # 1h TTL adds ttl: "1h"
    oai_adapter = OpenAICompatProvider()
    payload_1h = oai_adapter.build_chat_payload(
        model="claude-sonnet-4",
        messages=orig_msgs,
        temperature=0.7,
        max_tokens=512,
        stream=True,
        prompt_cache_ttl="1h",
        cache_breakpoints=(0, 2),
    )
    assert payload_1h["messages"][0]["content"][0]["cache_control"] == {
        "type": "ephemeral",
        "ttl": "1h",
    }
    assert isinstance(payload_1h["messages"][1]["content"], str)

    # Off TTL, non-Claude model, or NanoGPT/AI Horde never inject cache_control
    payload_off = or_adapter.build_chat_payload(
        model="anthropic/claude-3.7-sonnet",
        messages=orig_msgs,
        temperature=0.7,
        max_tokens=512,
        stream=True,
        prompt_cache_ttl="off",
        cache_breakpoints=(0, 1, 2),
    )
    assert not has_prompt_cache_control(payload_off["messages"])

    payload_ds = or_adapter.build_chat_payload(
        model="deepseek/deepseek-chat",
        messages=orig_msgs,
        temperature=0.7,
        max_tokens=512,
        stream=True,
        prompt_cache_ttl="5m",
        cache_breakpoints=(0, 1, 2),
    )
    assert not has_prompt_cache_control(payload_ds["messages"])

    for disallowed in (NanoGPTProvider(), AIHordeProvider()):
        p = disallowed.build_chat_payload(
            model="anthropic/claude-3.7-sonnet",
            messages=orig_msgs,
            temperature=0.7,
            max_tokens=512,
            stream=True,
            prompt_cache_ttl="1h",
            cache_breakpoints=(0,),
        )
        assert not has_prompt_cache_control(p["messages"])


def test_response_format_omitted_on_claude_and_multi_factor_400_retries() -> None:
    or_adapter = OpenRouterProvider()
    oai_adapter = OpenAICompatProvider()
    msgs = [{"role": "system", "content": "Static"}, {"role": "user", "content": "Tail"}]

    # Claude structured calls omit response_format: json_object
    claude_struct = or_adapter.build_chat_payload(
        model="anthropic/claude-sonnet-4",
        messages=msgs,
        temperature=0.2,
        max_tokens=512,
        stream=False,
        json_mode=True,
        json_schema={"type": "object"},
    )
    assert "response_format" not in claude_struct

    # Non-Claude still includes response_format, and strips it cleanly on 400
    gpt_struct = oai_adapter.build_chat_payload(
        model="custom-model",
        messages=msgs,
        temperature=0.2,
        max_tokens=512,
        stream=False,
        json_mode=True,
    )
    assert gpt_struct["response_format"] == {"type": "json_object"}
    stripped_rf = oai_adapter.next_bad_request_payload(
        gpt_struct, "unknown field response_format json_object", 0
    )
    assert stripped_rf is not None and "response_format" not in stripped_rf

    # Compound 400 sequence on OpenRouter: none -> minimal+exclude -> low+exclude -> exclude -> drop -> unwrap cache_control
    p0 = or_adapter.build_chat_payload(
        model="anthropic/claude-sonnet-4",
        messages=msgs,
        temperature=0.7,
        max_tokens=512,
        stream=True,
        disable_reasoning=True,
        prompt_cache_ttl="1h",
        cache_breakpoints=(0,),
    )
    assert p0["reasoning"] == {"effort": "none"}
    assert has_prompt_cache_control(p0["messages"])

    p1 = or_adapter.next_bad_request_payload(p0, "unsupported reasoning.effort", 0)
    assert p1 is not None and p1["reasoning"] == {"effort": "minimal", "exclude": True}
    p1b = or_adapter.next_bad_request_payload(p1, "unsupported reasoning.effort", 1)
    assert p1b is not None and p1b["reasoning"] == {"effort": "low", "exclude": True}
    p1c = or_adapter.next_bad_request_payload(p1b, "unsupported reasoning.effort", 2)
    assert p1c is not None and p1c["reasoning"] == {"exclude": True}
    p2 = or_adapter.next_bad_request_payload(p1c, "invalid reasoning parameter", 3)
    assert p2 is not None and "reasoning" not in p2
    assert has_prompt_cache_control(p2["messages"])

    p3 = or_adapter.next_bad_request_payload(p2, "unknown field cache_control ttl", 4)
    assert p3 is not None
    assert not has_prompt_cache_control(p3["messages"])
    assert p3["messages"][0]["content"] == "Static"
    assert or_adapter.next_bad_request_payload(p3, "some other error", 5) is None

    # Helper roundtrip check
    wrapped = apply_prompt_cache_control(msgs, (0,), "5m")
    assert strip_prompt_cache_control(wrapped)[0]["content"] == "Static"


# ------------------------------------------------------------ telemetry & call sites
def test_extract_cache_token_usage_shapes_and_booleans() -> None:
    # OpenRouter / OpenAI / Gemini shape
    assert extract_cache_token_usage(
        {
            "prompt_tokens": 9000,
            "prompt_tokens_details": {"cached_tokens": 7400, "cache_write_tokens": 1200},
        }
    ) == (7400, 1200)

    # Anthropic-style shape
    assert extract_cache_token_usage(
        {
            "input_tokens": 500,
            "cache_read_input_tokens": 4200,
            "cache_creation_input_tokens": 800,
        }
    ) == (4200, 800)

    # Rejects booleans, negatives, non-dicts
    assert extract_cache_token_usage(
        {"prompt_tokens_details": {"cached_tokens": True}, "cache_write_tokens": -5}
    ) == (None, None)
    assert extract_cache_token_usage(None) == (None, None)


class _SchemaStub(BaseModel):
    answer: str


@pytest.mark.asyncio
async def test_phase4_emits_breakpoints_only_for_phase4_and_records_cache_telemetry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_payloads: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append(body)
        if body.get("stream"):
            sse = (
                'data: {"choices": [{"delta": {"content": "Hello."}}]}\n\n'
                'data: {"choices": [{"delta": {}, "finish_reason": "stop"}], '
                '"usage": {"prompt_tokens": 2000, "completion_tokens": 12, '
                '"prompt_tokens_details": {"cached_tokens": 1600}, "cache_write_tokens": 300}}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(
                200,
                content=sse.encode("utf-8"),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"answer": "ok"}'}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 400,
                    "completion_tokens": 10,
                    "prompt_tokens_details": {"cached_tokens": 0},
                },
            },
        )

    from app.engine import llm_client as llm_mod

    client = llm_mod.llm_client
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def _get_http(*, timeout: float = 120.0) -> httpx.AsyncClient:
        return http_client

    monkeypatch.setattr(client, "get_http_client", _get_http)

    profile = ModelProfile(
        model="anthropic/claude-3.7-sonnet",
        resolved=ResolvedEndpoint(
            provider_id="prov_or",
            type="openrouter",
            root_url="https://openrouter.ai/api/v1",
            bearer_token="sk-or-test",
            prompt_cache_ttl="5m",
            provider_name="OpenRouter",
            provider_color="purple",
        ),
    )

    target = await build_call_target(profile)
    assert target.prompt_cache_ttl == "5m"

    # Non-Phase-4 complete_structured must NOT emit cache_control or response_format
    parsed = await client.complete_structured(
        [{"role": "system", "content": "Clerk"}, {"role": "user", "content": "Extract"}],
        _SchemaStub,
        profile=profile,
    )
    assert parsed.answer == "ok"
    assert not has_prompt_cache_control(captured_payloads[0]["messages"])
    assert "response_format" not in captured_payloads[0]

    # Phase 4 stream_phase4_prose DOES emit Zone 1 + Zone 3 breakpoints, never Zone 4
    loc = LocationNode(id="loc1", name="Cantina", summary="Dim bar", description="Dim bar")
    char = CharacterRecord(
        id="c1",
        name="Mira",
        role="Bartender",
        tagline="Steady bartender",
        core_persona="Steady bartender",
        baseline_psyche=BaselinePsyche(
            core_drive="Keep the bar running",
            core_fear="Losing the bar",
            default_want="Serve regulars",
            default_plan="Pour drinks",
        ),
        created_at="2026-01-01T00:00:00Z",
    )
    prev_state = CharacterStateSnapshot(
        character_id="c1",
        turn_id="t0",
        current_location_id="loc1",
        mood_label="Calm",
        active_want="Serve drinks",
        active_plan="Polish glasses",
    )
    pre_turn = PreTurnAnalysis(
        user_intent="chat",
        action_summary="greet",
        time_elapsed_minutes=1,
        new_location_id=None,
    )
    p4_messages = [
        {"role": "system", "content": "Zone 1 static"},
        {"role": "user", "content": "Earlier user turn"},
        {"role": "assistant", "content": "Earlier assistant turn"},
        {"role": "user", "content": "Zone 4 ephemeral"},
    ]

    collector = TurnTelemetryCollector()
    tok = active_turn_telemetry.set(collector)
    try:
        events = [
            ev
            async for ev in stream_phase4_prose(
                messages=p4_messages,
                user_message="Zone 4 ephemeral",
                character=char,
                previous_state=prev_state,
                active_location=loc,
                neighbors=[],
                recalled_items=[],
                pre_turn=pre_turn,
                profile=profile,
                is_solo=True,
            )
        ]
        assert any(e["event"] == "actor_finished" for e in events)
    finally:
        active_turn_telemetry.reset(tok)

    await http_client.aclose()

    stream_payload = captured_payloads[1]
    assert isinstance(stream_payload["messages"][0]["content"], list)
    assert stream_payload["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert isinstance(stream_payload["messages"][1]["content"], str)
    assert isinstance(stream_payload["messages"][2]["content"], list)
    assert stream_payload["messages"][2]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert stream_payload["messages"][3]["content"] == "Zone 4 ephemeral"

    snap = collector.build_snapshot()
    call = snap.phases["phase4_prose"].calls[0]
    assert call.cache_read_tokens == 1600
    assert call.cache_creation_tokens == 300


@pytest.mark.asyncio
async def test_local_relay_hub_forwards_cache_options_and_usage() -> None:
    sent_payloads: list[dict[str, Any]] = []

    class _DummyWs:
        async def send_json(self, payload: dict[str, Any]) -> None:
            sent_payloads.append(payload)

    hub = LocalRelayHub()
    session = _RelaySession(user_id="u1", tab_id="t1", websocket=_DummyWs())  # type: ignore[arg-type]
    hub._sessions["u1"] = {"t1": session}

    usage_out: list[RelayStreamUsage] = []

    async def _consume() -> str:
        parts: list[str] = []
        async for chunk in hub.stream(
            user_id="u1",
            driver="openrouter",
            base_url="https://openrouter.ai/api/v1",
            model="anthropic/claude-sonnet-4",
            messages=[{"role": "system", "content": "Z1"}, {"role": "user", "content": "Z4"}],
            temperature=0.7,
            max_tokens=256,
            context_size=None,
            keep_alive="30m",
            disable_reasoning=True,
            timeout=10.0,
            provider_id="prov_or",
            usage_out=usage_out,
            prompt_cache_ttl="1h",
            cache_breakpoints=(0,),
        ):
            parts.append(chunk)
        return "".join(parts)

    task = asyncio.create_task(_consume())
    await asyncio.sleep(0)
    assert len(sent_payloads) == 1
    req = sent_payloads[0]
    assert req["options"]["prompt_cache_ttl"] == "1h"
    assert req["options"]["cache_breakpoints"] == [0]

    req_id = req["request_id"]
    await hub.handle_message(session, {"type": "llm.chunk", "request_id": req_id, "delta": "Hi"})
    await hub.handle_message(
        session,
        {
            "type": "llm.done",
            "request_id": req_id,
            "prompt_tokens": 500,
            "completion_tokens": 20,
            "cache_read_tokens": 420,
            "cache_creation_tokens": 80,
            "done_reason": "stop",
        },
    )
    out = await task
    assert out == "Hi"
    assert usage_out[0].cache_read_tokens == 420
    assert usage_out[0].cache_creation_tokens == 80


# ------------------------------------------------------------ adversarial audit regressions
def test_audit_regressions_breakpoints_usage_and_400_retries() -> None:
    # 1. AIHordeProvider delegates to super() to strip response_format when reasoning_effort is absent
    horde = AIHordeProvider()
    horde_payload = {
        "model": "gpt-like",
        "messages": [{"role": "user", "content": "hi"}],
        "response_format": {"type": "json_object"},
    }
    horde_retry = horde.next_bad_request_payload(horde_payload, "unknown field response_format", 0)
    assert horde_retry is not None
    assert "response_format" not in horde_retry

    # 2. Unrelated HTTP 400 (context length exceeded) must NOT false-trigger response_format or cache_control retries
    oai = OpenAICompatProvider()
    or_adapter = OpenRouterProvider()
    unrelated_err = '{"error": {"type": "invalid_request_error", "message": "maximum context length exceeded"}}'
    rf_payload = {
        "model": "gpt-4o",
        "messages": [{"role": "system", "content": "Static"}],
        "response_format": {"type": "json_object"},
    }
    assert oai.next_bad_request_payload(rf_payload, unrelated_err, 0) is None
    assert or_adapter.next_bad_request_payload(rf_payload, unrelated_err, 0) is None

    cc_payload = oai.build_chat_payload(
        model="anthropic/claude-sonnet-4",
        messages=[{"role": "system", "content": "Static"}, {"role": "user", "content": "Tail"}],
        temperature=0.7,
        max_tokens=256,
        stream=True,
        prompt_cache_ttl="5m",
        cache_breakpoints=(0,),
    )
    assert oai.next_bad_request_payload(cc_payload, unrelated_err, 0) is None

    # 3. extract_cache_token_usage must not let cached_tokens=0 mask cache_read_input_tokens=900
    assert extract_cache_token_usage(
        {
            "prompt_tokens_details": {"cached_tokens": 0},
            "cache_read_input_tokens": 900,
        }
    ) == (900, None)
    assert extract_cache_token_usage({"prompt_tokens_details": {"cached_tokens": 0}}) == (0, None)

    # 4. compute_four_zone_cache_breakpoints walks backward over an empty trailing Zone 3 turn
    z_trailing_empty = [
        {"role": "system", "content": "Zone 1"},
        {"role": "user", "content": "Earlier valid turn"},
        {"role": "assistant", "content": "   "},
        {"role": "user", "content": "Zone 4 ephemeral"},
    ]
    assert compute_four_zone_cache_breakpoints(z_trailing_empty) == (0, 1)

    # 5. apply_prompt_cache_control ignores Python bools (True/False)
    msgs = [
        {"role": "system", "content": "Zone 1"},
        {"role": "user", "content": "Zone 2"},
        {"role": "user", "content": "Zone 4"},
    ]
    unmodified = apply_prompt_cache_control(msgs, [True, False], "5m")  # type: ignore[list-item]
    assert not has_prompt_cache_control(unmodified)
