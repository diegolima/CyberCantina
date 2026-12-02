"""Regression tests for CodeQL security alert fixes."""

from __future__ import annotations

import contextlib
import json
import logging
import time

import pytest

from app.config import ModelProfile
from app.engine import llm_client as llm_mod
from app.engine.llm_client import CallTarget, LLMClient
from app.routers.campaign_routes.turn_streaming import _parse_search_slash_command


def test_parse_search_slash_command_parity_and_boundaries():
    assert _parse_search_slash_command("/search") == (True, None)
    assert _parse_search_slash_command("/SEARCH") == (True, None)
    assert _parse_search_slash_command("/investigate") == (True, None)
    assert _parse_search_slash_command("/inspect") == (True, None)
    assert _parse_search_slash_command("/search   ") == (True, None)
    assert _parse_search_slash_command("/search   behind the bar  ") == (
        True,
        "behind the bar",
    )
    assert _parse_search_slash_command("/inspect\tunder desk") == (True, "under desk")

    long_focus = "x" * 300
    matched, focus = _parse_search_slash_command(f"/search {long_focus}")
    assert matched is True
    assert focus == "x" * 240

    # Non-delimiter continuations and plain text must not match
    assert _parse_search_slash_command("") == (False, None)
    assert _parse_search_slash_command("/searchfoo") == (False, None)
    assert _parse_search_slash_command("/inspector gadget") == (False, None)
    assert _parse_search_slash_command("search the desk") == (False, None)

    # Multi-line messages must not match (preserving single-line `.` regex semantics)
    assert _parse_search_slash_command("/search desk\nnext line") == (False, None)
    assert _parse_search_slash_command("/search desk\r\nnext") == (False, None)


def test_parse_search_slash_command_redos_linear_time():
    adversarial = "/search" + (" " * 50000) + "a\nb"
    start = time.perf_counter()
    result = _parse_search_slash_command(adversarial)
    elapsed = time.perf_counter() - start
    assert result == (False, None)
    assert elapsed < 0.05


@pytest.mark.asyncio
async def test_stream_chat_fallback_sanitizes_logged_model_and_avoids_payload_leak(
    monkeypatch, caplog
):
    secret_sentinel = "SENSITIVE_PROMPT_SEX_MARKER"
    calls: list[dict] = []

    class _FakeResp:
        def __init__(self, status_code: int, lines: list[str] | None = None):
            self.status_code = status_code
            self._lines = lines or []

        async def aread(self) -> bytes:
            return b"model offline"

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        async def aiter_lines(self):
            for line in self._lines:
                yield line

    class _FakeClient:
        @contextlib.asynccontextmanager
        async def stream(self, method, url, headers=None, json=None, timeout=None):
            calls.append(dict(json or {}))
            if len(calls) == 1:
                yield _FakeResp(404)
            else:
                payload_line = (
                    "data: "
                    + json_mod.dumps({"choices": [{"delta": {"content": "ok"}}]})
                )
                yield _FakeResp(200, [payload_line, "data: [DONE]"])

    json_mod = json

    class _FakeAdapter:
        display_name = "OpenRouter"

        @staticmethod
        def build_chat_payload(
            *, model, messages, temperature, max_tokens, stream, disable_reasoning=False
        ):
            return {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": stream,
            }

        @staticmethod
        @contextlib.asynccontextmanager
        async def request_semaphore(headers):
            yield

        @staticmethod
        def next_bad_request_payload(payload, err_text, attempt):
            return None

        @staticmethod
        async def resolve_model_fallback(
            client, root_url, headers, current_model, status_code, err_text
        ):
            return ("fallback-model\r\nINJECTED_LOG", None)

        @staticmethod
        def chat_completions_url(root_url):
            return f"{root_url}/chat/completions"

    async def _fake_build_target(profile, role="model"):
        return CallTarget(
            root_url="https://openrouter.ai/api/v1",
            native_headers={},
            openai_headers={"Authorization": "Bearer test"},
            provider_type="openrouter",
            provider_name="OpenRouter",
        )

    client = LLMClient()
    monkeypatch.setattr(llm_mod, "build_call_target", _fake_build_target)
    monkeypatch.setattr(llm_mod, "get_openai_compat_provider", lambda _pt: _FakeAdapter())
    monkeypatch.setattr(llm_mod, "is_openai_compat_provider", lambda _pt: True)

    async def _fake_get_http_client(timeout=None):
        return _FakeClient()

    monkeypatch.setattr(client, "get_http_client", _fake_get_http_client)

    profile = ModelProfile(model="primary-model\nCR_TEST", base_url="https://openrouter.ai/api/v1")
    messages = [{"role": "user", "content": f"Sex: {secret_sentinel}"}]

    with caplog.at_level(logging.WARNING, logger="cybercantina.llm"):
        chunks = [
            chunk
            async for chunk in client.stream_chat(messages, profile=profile)
        ]

    assert chunks == ["ok"]
    assert len(calls) == 2
    assert calls[1]["model"] == "fallback-model\r\nINJECTED_LOG"

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "primary-model CR_TEST" in warnings[0]
    assert "fallback-model INJECTED_LOG" in warnings[0]
    assert "\n" not in warnings[0]
    assert "\r" not in warnings[0]
    assert secret_sentinel not in warnings[0]


def test_sanitize_plain_label_parity_and_redos_linear_time():
    from app.schemas.theme import sanitize_plain_label

    assert sanitize_plain_label("  <b>Neon</b>\x07 Guild  ") == "Neon Guild"
    assert sanitize_plain_label("<script>alert(1)</script>Warm\tNotes") == "alert(1)Warm Notes"
    assert sanitize_plain_label("Age < 30 & x < 2") == "Age < 30 & x < 2"
    assert sanitize_plain_label("Rank <ä> ok <10> </>") == "Rank <ä> ok <10> </>"
    assert sanitize_plain_label("<script alert") == "<script alert"

    adversarial = "<A" * 25000
    start = time.perf_counter()
    cleaned = sanitize_plain_label(adversarial)
    elapsed = time.perf_counter() - start
    assert cleaned == adversarial
    assert elapsed < 0.05


def test_strict_routing_error_formatting_hides_raw_reason(api_env, api_user_factory, monkeypatch):
    from types import SimpleNamespace

    from app.config import ModelProfile, ModelRoutingConfig, ModelRoutingRule
    from app.engine.model_router import (
        StrictRoutingUnavailableError,
        format_strict_routing_user_message,
    )
    from app.routers.campaign_routes import chapter_routes, turn_streaming
    from app.schemas.character import CognitionBlock
    from app.schemas.routing import TurnRoutingDecision
    from app.schemas.turn import PreTurnAnalysis, TurnTelemetry
    from tests.factories import seed_campaign, seed_character, seed_world

    secret_detail = "INTERNAL_SQL_SECRET_PATH"
    err = StrictRoutingUnavailableError(
        "rule_1",
        "Strict\n\x7fRule",
        secret_detail,
        reason_code="actor_unavailable",
    )
    formatted_actor = format_strict_routing_user_message(err.rule_name, err.reason_code)
    assert "Strict Rule" in formatted_actor
    assert "target Actor provider is disabled, missing, or not accessible" in formatted_actor
    assert "\n" not in formatted_actor
    assert "\x7f" not in formatted_actor
    assert secret_detail not in formatted_actor

    formatted_clerk = format_strict_routing_user_message("Clerk Rule", "clerk_unavailable")
    assert "Clerk Rule" in formatted_clerk
    assert "target Clerk provider is disabled, missing, or not accessible" in formatted_clerk

    formatted_fallback = format_strict_routing_user_message("Fallback Rule", "unknown_code")
    assert "configured model provider is disabled, missing, or not accessible" in formatted_fallback

    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("sec_strict_user")
    world = seed_world(repo, owner_id=user_id)
    char = seed_character(repo, owner_id=user_id, world_id=world.id)
    camp = seed_campaign(repo, owner_id=user_id, world_id=world.id, character_id=char.id)
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    root_turn = bundle.active_branch_turns[-1]
    turn_1 = repo.save_turn_node(
        turn_id="turn_sec_strict_1",
        campaign_id=camp.id,
        parent_turn_id=root_turn.id,
        depth_index=1,
        user_message="Action beat 1.",
        actor_id=char.id,
        raw_prose="Prose beat 1.",
        cognition=CognitionBlock(
            recall="",
            feeling="Alert",
            valence=0.0,
            arousal=0.3,
            want="Test",
            plan="Test",
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="neutral",
            subtext_interpretation="Beat 1",
            mentioned_entities=[],
            memory_search_queries=[],
            spatial_intent="stay",
        ),
        world_snapshot=root_turn.world_snapshot.model_copy(update={"turn_id": "turn_sec_strict_1"}),
        character_state=root_turn.character_state.model_copy(update={"turn_id": "turn_sec_strict_1"}),
        recalled_items=[],
    )
    end_turn_id = turn_1.id

    async def _raise_strict_turn(*_args, **_kwargs):
        raise StrictRoutingUnavailableError(
            "rule_secret",
            "Strict\nRule",
            secret_detail,
            reason_code="actor_unavailable",
        )
        yield {}

    monkeypatch.setattr(turn_streaming, "_execute_turn_stream_events", _raise_strict_turn)

    sse_resp = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=headers,
        json={"user_message": "hello"},
    )
    assert sse_resp.status_code == 200
    assert secret_detail not in sse_resp.text
    assert "Strict Rule" in sse_resp.text
    assert "target Actor provider is disabled, missing, or not accessible" in sse_resp.text

    sync_resp = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={"user_message": "hello"},
    )
    assert sync_resp.status_code == 503
    assert secret_detail not in sync_resp.text
    assert "Strict Rule" in sync_resp.json()["detail"]

    def _raise_strict_chapter(*_args, **_kwargs):
        raise StrictRoutingUnavailableError(
            "rule_secret_ch",
            "Chapter Strict",
            secret_detail,
            reason_code="clerk_unavailable",
        )

    monkeypatch.setattr(chapter_routes, "resolve_chapter_routing_sync", _raise_strict_chapter)

    est_resp = client.post(
        f"/api/campaigns/{camp.id}/chapters/estimate",
        headers=headers,
        json={"end_turn_id": end_turn_id},
    )
    assert est_resp.status_code == 503
    assert secret_detail not in est_resp.text
    assert "Chapter Strict" in est_resp.json()["detail"]
    assert "target Clerk provider is disabled, missing, or not accessible" in est_resp.json()["detail"]

    chap_create = client.post(
        f"/api/campaigns/{camp.id}/chapters",
        headers=headers,
        json={"end_turn_id": end_turn_id, "generate": False},
    )
    assert chap_create.status_code == 200
    chapter_id = chap_create.json()["chapter"]["id"]

    chap_stream = client.post(
        f"/api/campaigns/{camp.id}/chapters/{chapter_id}/generate/stream",
        headers=headers,
        json={},
    )
    assert chap_stream.status_code == 200
    assert secret_detail not in chap_stream.text
    assert "Chapter Strict" in chap_stream.text
    assert "target Clerk provider is disabled, missing, or not accessible" in chap_stream.text

    updated_bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    updated_chapter = next(c for c in updated_bundle.chapters if c.id == chapter_id)
    assert updated_chapter.status == "error"
    assert secret_detail not in (updated_chapter.error_message or "")
    assert "Chapter Strict" in (updated_chapter.error_message or "")

    retry_rule = ModelRoutingRule(
        id="rule_retry",
        name="Retry Strict",
        enabled=True,
        condition="test",
        actor_profile=ModelProfile(model="m1"),
        scope="actor_and_clerk",
        clerk_profile=ModelProfile(model="m2"),
        strict_no_primary_fallback=True,
    )
    monkeypatch.setattr(
        turn_streaming,
        "resolve_effective_models",
        lambda _uid: SimpleNamespace(
            actor=ModelProfile(model="default-actor"),
            model_routing=ModelRoutingConfig(enabled=True, rules=[retry_rule]),
        ),
    )

    def _raise_retry_strict(*_args, **_kwargs):
        raise StrictRoutingUnavailableError(
            "rule_retry",
            "Retry Strict",
            secret_detail,
            reason_code="clerk_unavailable",
        )

    monkeypatch.setattr(turn_streaming, "resolve_rule_profiles", _raise_retry_strict)

    turn_2 = repo.save_turn_node(
        turn_id="turn_sec_strict_2",
        campaign_id=camp.id,
        parent_turn_id=turn_1.id,
        depth_index=2,
        user_message="Action beat 2.",
        actor_id=char.id,
        raw_prose="Prose beat 2.",
        cognition=CognitionBlock(
            recall="",
            feeling="Alert",
            valence=0.0,
            arousal=0.3,
            want="Test",
            plan="Test",
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="neutral",
            subtext_interpretation="Beat 2",
            mentioned_entities=[],
            memory_search_queries=[],
            spatial_intent="stay",
        ),
        world_snapshot=turn_1.world_snapshot.model_copy(update={"turn_id": "turn_sec_strict_2"}),
        character_state=turn_1.character_state.model_copy(update={"turn_id": "turn_sec_strict_2"}),
        recalled_items=[],
        telemetry=TurnTelemetry(phase5_pending=True),
        routing=TurnRoutingDecision(
            source="fast_trigger",
            rule_id="rule_retry",
            rule_name="Retry Strict",
            scope="actor_and_clerk",
            actor_model="m1",
            clerk_model="m2",
            clerk_swapped=True,
        ),
    )

    retry_resp = client.post(
        f"/api/campaigns/{camp.id}/turns/{turn_2.id}/retry-phase5",
        headers=headers,
    )
    assert retry_resp.status_code == 503
    assert secret_detail not in retry_resp.text
    assert "Retry Strict" in retry_resp.json()["detail"]
    assert "target Clerk provider is disabled, missing, or not accessible" in retry_resp.json()["detail"]
