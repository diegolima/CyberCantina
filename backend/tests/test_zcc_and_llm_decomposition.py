"""Regression tests for ZCC Import/Export & LLM Transport decomposition facades and contracts."""

from __future__ import annotations

import io
import json
import time
import zipfile
from contextlib import aclosing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app.config import ModelProfile
from app.engine import llm_client as llm_facade
from app.engine.telemetry import TurnTelemetryCollector, active_turn_telemetry, telemetry_phase_scope
from app.engine.llm_client import (
    CallTarget,
    ContentFilterBlockedError,
    LLMClient,
    build_call_target,
    compute_four_zone_cache_breakpoints,
    extract_cache_token_usage,
    extract_json_object,
    format_ollama_keep_alive,
    get_chat_completions_url,
    llm_client,
    query_ollama_status,
)
from app.providers.openai_compat import OpenAICompatProvider
from app.schemas.llm_tools import LlmToolDefinition
from app.services import import_export_service, zcc_campaign_io
from app.services.zcc import campaign_remap_core, staging


def test_facade_reexport_parity() -> None:
    """Verify all three compatibility facades expose their expected public and helper symbols."""
    llm_symbols = (
        "CallTarget",
        "ContentFilterBlockedError",
        "LLMClient",
        "LlmToolCall",
        "OllamaStatusResponse",
        "ProviderUnavailableError",
        "ToolsUnsupportedError",
        "_inline_json_schema_defs",
        "_public_referer_url",
        "auto_configure_ollama_models",
        "build_call_target",
        "compute_four_zone_cache_breakpoints",
        "extract_cache_token_usage",
        "extract_json_object",
        "format_ollama_keep_alive",
        "get_chat_completions_url",
        "llm_client",
        "query_ollama_status",
        "local_relay_hub",
        "get_openai_compat_provider",
        "is_openai_compat_provider",
        "settings",
        "persist_settings",
        "probe_service",
        "openrouter_catalog_service",
    )
    for sym in llm_symbols:
        assert hasattr(llm_facade, sym), f"Missing llm_client facade symbol: {sym}"

    campaign_symbols = (
        "SPECIAL_ACTOR_IDS",
        "ExtractedCampaignBundle",
        "extract_campaign_export_bundle",
        "ingest_campaigns_atomic",
        "_remap_gm_movement_proposals_json",
        "_remap_memory_shards_json",
        "_remap_movement_plan_dict",
    )
    for sym in campaign_symbols:
        assert hasattr(zcc_campaign_io, sym), f"Missing zcc_campaign_io facade symbol: {sym}"

    ie_symbols = (
        "StagedImport",
        "_staged_imports",
        "_staged_imports_lock",
        "MAX_CARD_IMPORT_BYTES",
        "MAX_STAGED_IMPORTS_GLOBAL",
        "build_campaign_zcc_export_to_file",
        "build_zcc_export",
        "build_zcc_export_to_file",
        "clear_staged_imports",
        "commit_staged_import",
        "get_max_import_upload_bytes",
        "inspect_uploaded_file",
        "inspect_uploaded_path",
        "unlock_staged_import",
        "_serialize_theme_for_zcc",
    )
    for sym in ie_symbols:
        assert hasattr(import_export_service, sym), f"Missing import_export_service symbol: {sym}"


def test_extract_json_object_linear_think_and_fence_handling() -> None:
    """Linear scanner handles <think>/<thought>, unclosed tags, repeated fences, and empties."""
    # Case-insensitive think/thought blocks + fenced json
    raw = (
        "<THINK>internal reasoning</think>\n"
        "<Thought>more notes {" + '"wrong": true' + "}</THOUGHT>\n"
        '```json\n{"ok": 1, "items": ["a", "b"]}\n```'
    )
    assert extract_json_object(raw) == {"ok": 1, "items": ["a", "b"]}

    # Unclosed think tag + raw JSON later still extracts cleanly without ReDoS backtracking
    unclosed = "<think>unclosed opening " + ("x " * 5000) + '\n{"recovered": true}'
    assert extract_json_object(unclosed) == {"recovered": True}

    # Many repeated fences without JSON before the real fenced block do not stall linearly
    adversarial = ("```json no-brace\n" * 2000) + '```json\n{"fast": true}\n```'
    assert extract_json_object(adversarial) == {"fast": True}

    # Case-insensitive JSON fence tag
    assert extract_json_object('```JSON\n{"upper": 2}\n```') == {"upper": 2}

    with pytest.raises(ValueError, match="empty response"):
        extract_json_object("<think>only reasoning</think>")


def test_cache_usage_and_keepalive_utilities() -> None:
    """Spot-check re-exported telemetry and URL helpers."""
    assert format_ollama_keep_alive(None) == "30m"
    assert format_ollama_keep_alive(-1) == "-1"
    assert format_ollama_keep_alive(0) == 0
    assert extract_cache_token_usage(
        {"prompt_tokens_details": {"cached_tokens": 120}, "cache_creation_input_tokens": 30}
    ) == (120, 30)
    assert compute_four_zone_cache_breakpoints(
        [{"role": "system", "content": "Z1"}, {"role": "user", "content": "Z4"}]
    ) == (0,)


async def test_query_ollama_status_honors_llm_client_http_monkeypatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """query_ollama_status resolves llm_client dynamically via facade_lookup."""
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": "llama3:latest", "size": 1024}]})

    fake_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(llm_client, "get_http_client", AsyncMock(return_value=fake_http))
    try:
        status = await query_ollama_status("http://localhost:11434/v1")
        assert status.reachable is True
        assert status.chat_models == ["llama3:latest"]
    finally:
        await fake_http.aclose()


async def test_facade_monkeypatch_propagation_on_llm_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Patching build_call_target and get_openai_compat_provider on llm_client propagates to submodules."""
    captured: list[str] = []

    class _CustomAdapter(OpenAICompatProvider):
        display_name = "CustomCompat"

        def chat_completions_url(self, root_url: str) -> str:
            return f"{root_url.rstrip('/')}/custom/chat"

    target = CallTarget(
        root_url="https://api.example.com",
        native_headers={},
        openai_headers={"Authorization": "Bearer test"},
        provider_type="custom_oai",
    )

    async def _fake_target(profile: ModelProfile, role: str = "model") -> CallTarget:
        return target

    async def handler(request: httpx.Request) -> httpx.Response:
        captured.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "from-custom"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 4},
            },
        )

    fake_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(llm_facade, "build_call_target", _fake_target)
    monkeypatch.setattr(llm_facade, "get_openai_compat_provider", lambda _pt: _CustomAdapter())
    monkeypatch.setattr(llm_facade, "is_openai_compat_provider", lambda _pt: True)

    client = LLMClient()
    monkeypatch.setattr(client, "_client", fake_http)
    try:
        assert get_chat_completions_url(target) == "https://api.example.com/custom/chat"
        result = await client.complete_text(
            [{"role": "user", "content": "hi"}],
            profile=ModelProfile(model="test-model"),
        )
        assert result == "from-custom"
        assert captured == ["https://api.example.com/custom/chat"]
    finally:
        await fake_http.aclose()


async def test_ollama_to_openai_fallthrough_and_blocking_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Native Ollama falls through on HTTP 500, but re-raises ContentFilterBlockedError & 404 model missing."""
    target = CallTarget(
        root_url="http://ollama.local:11434",
        native_headers={},
        openai_headers={"Authorization": "Bearer ollama"},
        provider_type="ollama",
    )

    async def _fake_target(_p: ModelProfile, role: str = "model") -> CallTarget:
        return target

    monkeypatch.setattr(llm_facade, "build_call_target", _fake_target)

    # 1. complete_text & complete_with_tools fall through from /api/chat 500 -> /v1/chat/completions 200
    seen_paths: list[str] = []

    async def fallthrough_handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path == "/api/chat":
            return httpx.Response(500, text="native chat disabled")
        body = json.loads(request.content.decode("utf-8"))
        if body.get("tools"):
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "function": {"name": "ping", "arguments": "{}"},
                                    }
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 2},
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "oai-fallback-ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3},
            },
        )

    client = LLMClient()
    http_fallthrough = httpx.AsyncClient(transport=httpx.MockTransport(fallthrough_handler))
    monkeypatch.setattr(client, "_client", http_fallthrough)
    try:
        prof = ModelProfile(model="llama3")
        text = await client.complete_text([{"role": "user", "content": "hi"}], profile=prof)
        assert text == "oai-fallback-ok"
        assert seen_paths == ["/api/chat", "/v1/chat/completions"]

        seen_paths.clear()
        tool_res = await client.complete_with_tools(
            [{"role": "user", "content": "ping"}],
            [LlmToolDefinition(name="ping", description="ping", parameters={"type": "object"})],
            profile=prof,
        )
        assert len(tool_res.tool_calls) == 1
        assert tool_res.tool_calls[0].name == "ping"
        assert seen_paths == ["/api/chat", "/v1/chat/completions"]
    finally:
        await http_fallthrough.aclose()

    # 2. 404 model not found does NOT fall through
    async def missing_model_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="model 'llama3' not found")

    http_404 = httpx.AsyncClient(transport=httpx.MockTransport(missing_model_handler))
    monkeypatch.setattr(client, "_client", http_404)
    try:
        with pytest.raises(RuntimeError, match="not installed"):
            await client.complete_text([{"role": "user", "content": "hi"}], profile=ModelProfile(model="llama3"))
    finally:
        await http_404.aclose()

    # 3. ContentFilterBlockedError does NOT fall through
    async def safety_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="blocked by content_filter")

    http_safety = httpx.AsyncClient(transport=httpx.MockTransport(safety_handler))
    monkeypatch.setattr(client, "_client", http_safety)
    try:
        with pytest.raises(ContentFilterBlockedError):
            await client.complete_text([{"role": "user", "content": "hi"}], profile=ModelProfile(model="llama3"))
    finally:
        await http_safety.aclose()


async def test_stream_chat_ollama_fallthrough_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """stream_chat falls through on pre-200 failure, but never falls through once HTTP 200 begins."""
    target = CallTarget(
        root_url="http://ollama.local:11434",
        native_headers={},
        openai_headers={"Authorization": "Bearer ollama"},
        provider_type="ollama",
    )
    monkeypatch.setattr(llm_facade, "build_call_target", AsyncMock(return_value=target))
    client = LLMClient()
    prof = ModelProfile(model="llama3")

    # Pre-200 failure falls through to OpenAI-compat SSE
    async def pre200_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat":
            return httpx.Response(500, text="native stream broken")
        sse = (
            b'data: {"choices":[{"delta":{"content":"hello "}}]}\n\n'
            b'data: {"choices":[{"delta":{"content":"world"},"finish_reason":"stop"}]}\n\n'
            b"data: [DONE]\n\n"
        )
        return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})

    http_pre200 = httpx.AsyncClient(transport=httpx.MockTransport(pre200_handler))
    monkeypatch.setattr(client, "_client", http_pre200)
    try:
        chunks = [d async for d in client.stream_chat([{"role": "user", "content": "hi"}], profile=prof)]
        assert "".join(chunks) == "hello world"
    finally:
        await http_pre200.aclose()

    # Post-200 failure raises without falling through to /v1/chat/completions
    oai_called = False

    class _FailingAfter200Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'{"message":{"content":"partial"},"done":false}\n'
            raise httpx.ReadError("connection reset mid-stream")

    async def post200_handler(request: httpx.Request) -> httpx.Response:
        nonlocal oai_called
        if request.url.path == "/v1/chat/completions":
            oai_called = True
            return httpx.Response(200, content=b"data: [DONE]\n\n")
        return httpx.Response(200, stream=_FailingAfter200Stream())

    http_post200 = httpx.AsyncClient(transport=httpx.MockTransport(post200_handler))
    monkeypatch.setattr(client, "_client", http_post200)
    try:
        received: list[str] = []
        with pytest.raises(httpx.ReadError):
            async for delta in client.stream_chat([{"role": "user", "content": "hi"}], profile=prof):
                received.append(delta)
        assert received == ["partial"]
        assert oai_called is False
    finally:
        await http_post200.aclose()


def test_import_export_facade_limits_and_campaign_remap_guards(
    empty_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """import_export_service limit monkeypatches and campaign remap helpers honor facade contracts."""
    import_export_service.clear_staged_imports()
    try:
        monkeypatch.setattr(import_export_service, "MAX_STAGED_IMPORTS_GLOBAL", 1)
        staging._register_staged_import(
            import_export_service.StagedImport(
                token="t1",
                user_id="u1",
                format_type="zcc",
                is_native=True,
                data_bytes=b"abc",
                created_at_epoch=time.time(),
                parsed_payload={},
            )
        )
        with pytest.raises(HTTPException) as exc_info:
            staging._register_staged_import(
                import_export_service.StagedImport(
                    token="t2",
                    user_id="u2",
                    format_type="zcc",
                    is_native=True,
                    data_bytes=b"def",
                    created_at_epoch=time.time(),
                    parsed_payload={},
                )
            )
        assert exc_info.value.status_code == 503
    finally:
        import_export_service.clear_staged_imports()

    # Campaign remap guards: special actor IDs preserved; unmapped routine stops pruned
    id_remap = {"loc_1": "loc_new_1"}
    assert campaign_remap_core._remap_id("__narrator__", id_remap) == "__narrator__"
    assert campaign_remap_core._remap_id("loc_1", id_remap) == "loc_new_1"
    pruned_plan = zcc_campaign_io._remap_movement_plan_dict(
        {"mode": "routine", "routine_entries": [{"location_id": "loc_missing"}], "target_index": 0},
        id_remap,
    )
    assert pruned_plan is None
    assert callable(build_call_target)
    assert isinstance(SimpleNamespace(ok=True), SimpleNamespace)


def test_clear_staged_imports_unlinks_both_staged_and_decrypted_files(tmp_path: Path) -> None:
    """clear_staged_imports removes both staged_file_path and decrypted_file_path."""
    import_export_service.clear_staged_imports()
    staged_file = tmp_path / "encrypted.zcc"
    decrypted_file = tmp_path / "unlocked.zcc"
    staged_file.write_bytes(b"enc")
    decrypted_file.write_bytes(b"zip")
    try:
        staging._register_staged_import(
            import_export_service.StagedImport(
                token="tok_both",
                user_id="u1",
                format_type="zcc",
                is_native=True,
                data_bytes=None,
                staged_file_path=staged_file,
                decrypted_file_path=decrypted_file,
                created_at_epoch=time.time(),
                parsed_payload={},
            )
        )
        import_export_service.clear_staged_imports()
        assert not staged_file.exists()
        assert not decrypted_file.exists()
    finally:
        import_export_service.clear_staged_imports()


def test_inspect_malformed_json_members_and_expired_unlock_race(empty_repo) -> None:
    """Malformed non-list JSON members never 500, and expired unlock raises HTTP 404."""
    user = empty_repo.create_user(username="zcc_audit_u1", display_name="Audit U1", password_hash="x")
    buf_bad = io.BytesIO()
    with zipfile.ZipFile(buf_bad, "w") as zf:
        zf.writestr("characters.json", json.dumps({"not": "a list"}))
    with pytest.raises(HTTPException) as exc_bad:
        import_export_service.inspect_uploaded_file(empty_repo, buf_bad.getvalue(), "bad.zcc", user.id)
    assert exc_bad.value.status_code == 400

    buf_manifest = io.BytesIO()
    with zipfile.ZipFile(buf_manifest, "w") as zf:
        zf.writestr(
            "manifest.json",
            json.dumps({"format_version": 1, "exported_at": "2026-12-04T00:00:00Z"}),
        )
        zf.writestr("characters.json", json.dumps({"not": "a list"}))
        zf.writestr("worlds.json", json.dumps(["not-a-dict", {"id": "w1", "name": "Valid World"}]))
    try:
        res = import_export_service.inspect_uploaded_file(
            empty_repo, buf_manifest.getvalue(), "partial.zcc", user.id
        )
        assert res.characters == []
        assert len(res.worlds) == 1
        assert res.worlds[0].name == "Valid World"

        with pytest.raises(HTTPException) as exc_expired:
            import_export_service._inspect_zcc_archive(
                empty_repo,
                source=buf_manifest.getvalue(),
                user_id=user.id,
                staged_token="missing_expired_tok",
                register_entry=False,
            )
        assert exc_expired.value.status_code == 404
    finally:
        import_export_service.clear_staged_imports()


async def test_stream_chat_aclosing_and_ollama_status_safe_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Early break with aclosing finalizes telemetry, and query_ollama_status sanitizes error text."""
    # 1. query_ollama_status returns client-safe error type without internal exception details
    async def err_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("secret internal socket /var/run/ollama.sock", request=request)

    err_http = httpx.AsyncClient(transport=httpx.MockTransport(err_handler))
    monkeypatch.setattr(llm_client, "get_http_client", AsyncMock(return_value=err_http))
    try:
        status = await query_ollama_status("http://localhost:11434")
        assert status.reachable is False
        assert status.error == "Ollama request failed (ConnectError)."
        assert "/var/run/ollama.sock" not in (status.error or "")
    finally:
        await err_http.aclose()

    # 2. Early break from stream_chat inside aclosing records telemetry immediately
    target = CallTarget(
        root_url="https://api.example.com",
        native_headers={},
        openai_headers={"Authorization": "Bearer test"},
        provider_type="openrouter",
    )
    monkeypatch.setattr(llm_facade, "build_call_target", AsyncMock(return_value=target))
    monkeypatch.setattr(llm_facade, "is_openai_compat_provider", lambda _pt: True)

    async def sse_handler(request: httpx.Request) -> httpx.Response:
        sse = (
            b'data: {"choices":[{"delta":{"content":"first"}}]}\n\n'
            b'data: {"choices":[{"delta":{"content":"second"}}]}\n\n'
            b"data: [DONE]\n\n"
        )
        return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})

    client = LLMClient()
    http_sse = httpx.AsyncClient(transport=httpx.MockTransport(sse_handler))
    monkeypatch.setattr(client, "_client", http_sse)
    collector = TurnTelemetryCollector()
    tok = active_turn_telemetry.set(collector)
    try:
        with telemetry_phase_scope("phase4_prose", "test_stream"):
            async with aclosing(
                client.stream_chat([{"role": "user", "content": "hi"}], profile=ModelProfile(model="test"))
            ) as stream:
                async for delta in stream:
                    assert delta == "first"
                    break
        snap = collector.build_snapshot()
        assert snap.phases["phase4_prose"].call_count == 1
    finally:
        active_turn_telemetry.reset(tok)
        await http_sse.aclose()
