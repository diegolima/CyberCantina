"""Targeted regression tests for adversarial backend API/security audit fixes (#11.1-#11.14)."""

from __future__ import annotations

import asyncio
import io
import json
import ssl
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from app import config
from app.dependencies import (
    MAX_IMAGE_PIXELS,
    enforce_quota_and_write_webp,
    get_repo,
    render_webp_bytes,
)
from app.engine.llm_client import OllamaStatusResponse
from app.providers.local_relay import LocalRelayHub, RelayCapabilities
from app.providers.openai_compat import classify_probe_exception
from app.routers import characters as chars_router
from app.routers import settings as settings_router
from app.routers import workspace_gm as wgm_router
from app.routers.campaign_routes import gm_routes
from app.routers.campaign_routes.turn_exec import phase4_stream
from app.schemas.character import BaselinePsyche, CharacterWizardDraft
from app.schemas.import_export import ImportCommitRequest
from app.schemas.workspace_gm import WorkspaceGmChangeItem, WorkspaceGmProposal
from app.services.zcc.importer import commit_staged_import
from app.services.zcc.inspector import unlock_staged_import
from app.services.zcc.staging import (
    StagedImport,
    _open_safe_zip,
    _register_staged_import,
    clear_staged_imports,
    read_zip_member_bounded,
)

PUBLIC_HTTPS = "https://93.184.216.34:443"
PUBLIC_HTTP = "http://93.184.216.34:80"


def _png_bytes(width: int = 16, height: int = 16, color=(120, 40, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _draft(name: str) -> CharacterWizardDraft:
    return CharacterWizardDraft(
        name=name,
        tagline="t",
        core_persona="p",
        baseline_psyche=BaselinePsyche(
            core_drive="drive",
            core_fear="fear",
            default_want="want",
            default_plan="plan",
        ),
    )


def _create_provider(client: TestClient, headers: dict[str, str], **overrides):
    body = {
        "name": "Sys Ollama",
        "type": "ollama",
        "scope": "system",
        "color": "cyan",
        "is_enabled": True,
        "settings": {"base_url": "http://127.0.0.1:11434"},
    }
    body.update(overrides)
    return client.post("/api/providers", headers=headers, json=body)


# ------------------------------------------------------------------ #11.1
def test_legacy_ollama_status_gates_system_provider_and_redacts_url(api_env, api_user_factory, monkeypatch) -> None:
    client, _repo, _media_dir = api_env
    admin_h, _, _ = api_user_factory("adm_oll", role="admin")
    user_h, _, _ = api_user_factory("usr_oll", role="user")

    created = _create_provider(client, admin_h)
    assert created.status_code == 201
    sys_id = created.json()["id"]

    monkeypatch.setattr(config.settings.actor_profile, "provider_id", sys_id)
    monkeypatch.setattr(config.settings.actor_profile, "base_url", "http://10.99.99.10:11434")

    async def _fake_status(base_url=None, bearer_token=None):
        return OllamaStatusResponse(
            reachable=True,
            ollama_root_url=base_url or "http://10.99.99.10:11434",
            models=[],
            active_actor_model="llama3:8b",
            active_clerk_model="llama3:8b",
            error=None,
        )

    monkeypatch.setattr(settings_router, "query_ollama_status", _fake_status)

    # Standard user cannot probe system provider by ID
    res_sys = client.get(f"/api/ollama/status?provider_id={sys_id}", headers=user_h)
    assert res_sys.status_code == 403
    assert res_sys.json()["detail"] == "Only administrators can check system providers."

    # Standard user calling with no params gets redacted empty ollama_root_url
    res_self = client.get("/api/ollama/status", headers=user_h)
    assert res_self.status_code == 200
    assert res_self.json()["ollama_root_url"] == ""

    # Admin still sees full URL
    res_admin = client.get(f"/api/ollama/status?provider_id={sys_id}", headers=admin_h)
    assert res_admin.status_code == 200
    assert res_admin.json()["ollama_root_url"] == "http://127.0.0.1:11434"


# ------------------------------------------------------------------ #11.2 & #11.14 (ZIP)
def test_read_zip_member_bounded_and_backslash_traversal(tmp_path: Path) -> None:
    zpath = tmp_path / "bomb.zcc"
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.bin", b"A" * (200 * 1024))
        zf.writestr("small.bin", b"B" * (80 * 1024))

    with zipfile.ZipFile(zpath, "r") as zf:
        with pytest.raises(HTTPException) as exc_info:
            read_zip_member_bounded(zf, "big.bin", max_bytes=100 * 1024)
        assert exc_info.value.status_code == 413

        budget = [150 * 1024]
        data = read_zip_member_bounded(zf, "small.bin", max_bytes=100 * 1024, budget_remaining=budget)
        assert len(data) == 80 * 1024
        with pytest.raises(HTTPException) as exc_budget:
            read_zip_member_bounded(zf, "small.bin", max_bytes=100 * 1024, budget_remaining=budget)
        assert exc_budget.value.status_code == 413

    # Backslash path traversal rejected
    trav_path = tmp_path / "trav.zcc"
    with zipfile.ZipFile(trav_path, "w") as zf:
        zf.writestr("subdir\\..\\..\\etc\\passwd", b"x")
    with pytest.raises(HTTPException) as exc_trav:
        _open_safe_zip(trav_path)
    assert exc_trav.value.status_code == 400


# ------------------------------------------------------------------ #11.3
def test_probe_errors_never_leak_raw_exception_text() -> None:
    sentinel = "INTERNAL-DNS-10.23.45.67-SECRET"
    code_conn, msg_conn = classify_probe_exception(httpx.ConnectError(f"failed {sentinel}"))
    assert code_conn == "connect_refused"
    assert sentinel not in msg_conn
    assert msg_conn == "Could not connect to provider endpoint."

    ssl_err = httpx.ConnectError("tls boom")
    ssl_err.__cause__ = ssl.SSLError(f"cert error {sentinel}")
    code_tls, msg_tls = classify_probe_exception(ssl_err)
    assert code_tls == "tls_error"
    assert sentinel not in msg_tls
    assert msg_tls == "TLS/SSL handshake failed while contacting provider."

    async def _run_relay_probe():
        hub = LocalRelayHub()

        class _BrokenWS:
            async def send_json(self, _payload):
                raise RuntimeError(sentinel)

        hub.register("u1", "t1", _BrokenWS())  # type: ignore[arg-type]
        return await hub.probe(
            user_id="u1",
            provider_id="prov_1",
            driver="browser_ollama",
            base_url="http://localhost:11434",
            config_version=1,
            probed_at="2026-01-01T00:00:00Z",
        )

    resp = asyncio.run(_run_relay_probe())
    assert resp.reachable is False
    assert resp.error_code == "unknown"
    assert resp.error == "Failed to reach browser inference relay."
    assert sentinel not in (resp.error or "")


# ------------------------------------------------------------------ #11.4
def test_bearer_token_reuse_checks_full_origin_tuple(api_env, api_user_factory, monkeypatch) -> None:
    client, _repo, _media_dir = api_env
    monkeypatch.setattr(config.settings, "allow_user_providers", True)
    user_h, _, _ = api_user_factory("tok_owner", role="user")

    created = _create_provider(
        client,
        user_h,
        name="My Cloud",
        type="openai_compat",
        scope="user",
        settings={"base_url": PUBLIC_HTTPS, "bearer_token": "sk-secret-token-123"},
    )
    assert created.status_code == 201
    pid = created.json()["id"]
    ver = created.json()["version"]

    # Scheme downgrade on same host requires token re-entry
    downgrade = client.put(
        f"/api/providers/{pid}",
        headers=user_h,
        json={"expected_version": ver, "base_url": PUBLIC_HTTP},
    )
    assert downgrade.status_code == 422
    assert downgrade.json()["detail"]["code"] == "token_required_on_url_change"

    # Port change on same host requires token re-entry
    re_port = client.put(
        f"/api/providers/{pid}",
        headers=user_h,
        json={"expected_version": ver, "base_url": "https://93.184.216.34:8443"},
    )
    assert re_port.status_code == 422
    assert re_port.json()["detail"]["code"] == "token_required_on_url_change"

    # probe_draft must NOT forward stored token when scheme or port changes
    seen_tokens: list[str | None] = []

    async def _fake_probe_draft(_draft, _store, *, restricted, token):
        seen_tokens.append(token)
        from app.schemas.provider import ProviderProbeResponse

        return ProviderProbeResponse(reachable=False, error_code="unauthorized", probed_at="")

    from app.providers import probe as probe_mod

    monkeypatch.setattr(probe_mod.probe_service, "probe_draft", _fake_probe_draft)

    client.post(
        "/api/providers/probe-draft",
        headers=user_h,
        json={"provider_id": pid, "type": "openai_compat", "base_url": PUBLIC_HTTP},
    )
    client.post(
        "/api/providers/probe-draft",
        headers=user_h,
        json={"provider_id": pid, "type": "openai_compat", "base_url": "https://93.184.216.34:8443"},
    )
    client.post(
        "/api/providers/probe-draft",
        headers=user_h,
        json={"provider_id": pid, "type": "openai_compat", "base_url": PUBLIC_HTTPS},
    )
    assert seen_tokens == [None, None, "sk-secret-token-123"]


# ------------------------------------------------------------------ #11.5
def test_passkey_start_rejects_spoofed_origin(api_env, api_user_factory) -> None:
    client, _repo, _media_dir = api_env
    _admin_h, _, _ = api_user_factory("pk_adm", role="admin")

    bad_login = client.post(
        "/api/auth/passkey/login/start",
        headers={"Origin": "https://evil.example"},
        json={},
    )
    assert bad_login.status_code == 400
    assert bad_login.json()["detail"] == "Untrusted request origin for passkey authentication."

    ok_login = client.post(
        "/api/auth/passkey/login/start",
        headers={"Origin": "http://localhost:5173"},
        json={},
    )
    assert ok_login.status_code == 200


# ------------------------------------------------------------------ #11.6
def test_password_change_revokes_other_sessions_and_passkey_delete_rate_limited(api_env, api_user_factory) -> None:
    client, _repo, _media_dir = api_env
    _admin_h, _, _ = api_user_factory("adm_sess", role="admin")

    reg = client.post(
        "/api/auth/register",
        json={"username": "sess_user", "display_name": "Sess", "password": "OldPassword123!"},
    )
    assert reg.status_code == 200
    tok1 = reg.json()["token"]

    login2 = client.post("/api/auth/login", json={"username": "sess_user", "password": "OldPassword123!"})
    assert login2.status_code == 200
    tok2 = login2.json()["token"]

    chg = client.post(
        "/api/profile/password",
        headers={"Authorization": f"Bearer {tok1}"},
        json={"current_password": "OldPassword123!", "new_password": "NewPassword456!"},
    )
    assert chg.status_code == 200

    # Current session stays valid; other session is revoked
    assert client.get("/api/profile", headers={"Authorization": f"Bearer {tok1}"}).status_code == 200
    assert client.get("/api/profile", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401

    # delete_my_passkey is rate-limited via profile_sensitive_user
    statuses = [
        client.post(
            "/api/profile/passkeys/missing-cred/delete",
            headers={"Authorization": f"Bearer {tok1}"},
            json={"current_password": "wrong"},
        ).status_code
        for _ in range(15)
    ]
    assert 429 in statuses


# ------------------------------------------------------------------ #11.7 & #11.8
def test_render_webp_bytes_enforces_max_image_pixels(monkeypatch) -> None:
    small_png = _png_bytes(16, 16)
    orig_open = Image.open

    class _HugeImageWrapper:
        def __init__(self, inner):
            self._inner = inner
            self.size = (MAX_IMAGE_PIXELS // 1000 + 100, 1000)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self._inner.close()

    monkeypatch.setattr(Image, "open", lambda fp: _HugeImageWrapper(orig_open(fp)))
    with pytest.raises(HTTPException) as exc_info:
        render_webp_bytes(small_png)
    assert exc_info.value.status_code == 400
    assert "pixel limit" in str(exc_info.value.detail).lower()


def test_concurrent_quota_writes_allow_only_one_when_each_uses_70pct(api_env, api_user_factory, monkeypatch) -> None:
    client, repo, media_dir = api_env
    _admin_h, _, _ = api_user_factory("adm_q", role="admin")
    _u_h, uid, _ = api_user_factory("usr_q", role="user")
    user = repo.get_user_by_id(uid)

    payload = b"x" * 700
    # Quota = 1000 bytes -> each 700-byte write fits alone, both together exceed 1000.
    monkeypatch.setattr(config.settings, "user_media_quota_mb", 1000 / (1024 * 1024))

    def _write_one(idx: int) -> int:
        aid = f"por_conc_{idx}"
        fpath = media_dir / "assets" / "images" / f"{aid}.webp"
        try:
            enforce_quota_and_write_webp(
                repo,
                user,
                payload,
                fpath,
                register_fn=lambda: repo.register_media_asset(
                    asset_id=aid,
                    owner_id=uid,
                    entity_scope="character",
                    media_type="image",
                    role="portrait",
                    filename=f"{aid}.webp",
                    mime_type="image/webp",
                    byte_size=len(payload),
                ),
            )
            return 200
        except HTTPException as exc:
            return exc.status_code

    async def _race():
        return await asyncio.gather(
            asyncio.to_thread(_write_one, 1),
            asyncio.to_thread(_write_one, 2),
        )

    results = sorted(asyncio.run(_race()))
    assert results == [200, 413]


# ------------------------------------------------------------------ #11.10
def test_concurrent_commit_unlock_and_workspace_gm_apply_return_409(api_env, api_user_factory, tmp_path: Path, monkeypatch) -> None:
    client, repo, _media_dir = api_env
    _admin_h, _, _ = api_user_factory("adm_r", role="admin")
    user_h, uid, _ = api_user_factory("usr_r", role="user")
    clear_staged_imports()

    # 1. Concurrent commit_staged_import -> exactly one 200, one 409
    zpath = tmp_path / "empty.zcc"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"format_version": 1, "generator": "t", "generator_version": "1", "exported_at": "2026-01-01T00:00:00Z", "contents": {}}))

    _register_staged_import(
        StagedImport(
            token="stg_race_commit",
            user_id=uid,
            format_type="zcc",
            is_native=True,
            data_bytes=None,
            staged_file_path=zpath,
            created_at_epoch=time.time(),
            parsed_payload={"characters": [], "worlds": [], "personas": [], "campaigns": [], "themes": []},
        )
    )

    async def _race_commit():
        req = ImportCommitRequest(staged_token="stg_race_commit")

        async def _call():
            try:
                await commit_staged_import(repo, req, uid)
                return 200
            except HTTPException as exc:
                return exc.status_code

        return await asyncio.gather(_call(), _call())

    assert sorted(asyncio.run(_race_commit())) == [200, 409]

    # 2. Concurrent unlock_staged_import -> second gets 409 immediately when first is in_progress
    enc_path = tmp_path / "enc.zcc"
    enc_path.write_bytes(b"placeholder")
    _register_staged_import(
        StagedImport(
            token="stg_race_unlock",
            user_id=uid,
            format_type="zcc",
            is_native=True,
            data_bytes=None,
            staged_file_path=enc_path,
            requires_password=True,
            in_progress=True,
            created_at_epoch=time.time(),
            parsed_payload={},
        )
    )
    with pytest.raises(HTTPException) as exc_unlock:
        unlock_staged_import(repo, staged_token="stg_race_unlock", password="pw", user_id=uid)
    assert exc_unlock.value.status_code == 409
    clear_staged_imports()

    # 3. Concurrent apply_workspace_gm_proposal -> one succeeds, one gets 409
    char = repo.create_character_from_draft(_draft("RaceChar"), owner_id=uid)
    prop = WorkspaceGmProposal(
        proposal_id="prop_race_1",
        domain="asset",
        target_kind="character",
        operation="update",
        target_id=char.id,
        target_label=char.name,
        summary="Update tagline",
        base_version=char.version,
        status="pending",
        changes=[
            WorkspaceGmChangeItem(
                change_id="c1",
                field_path="tagline",
                op="set",
                label="Tagline",
                value_kind="string",
                before="",
                after="New",
            )
        ],
    )
    _u_msg, a_msg = repo.append_workspace_gm_message_pair(
        user_id=uid,
        user_content="update",
        active_context=None,
        user_mentions=[],
        assistant_content="done",
        sources=[],
        assistant_proposals=[prop],
    )

    async def _slow_apply(*_args, **_kwargs):
        await asyncio.sleep(0.05)
        return False, char.id, {}

    monkeypatch.setattr(wgm_router, "apply_asset_proposal", _slow_apply)

    async def _race_apply():
        from app.schemas.workspace_gm import WorkspaceGmProposalApplyRequest

        user = repo.get_user_by_id(uid)
        req = WorkspaceGmProposalApplyRequest(selected_change_ids=["c1"])

        async def _call():
            try:
                await wgm_router.apply_workspace_gm_proposal(a_msg.id, "prop_race_1", req, user)
                return 200
            except HTTPException as exc:
                return exc.status_code

        return await asyncio.gather(_call(), _call())

    assert sorted(asyncio.run(_race_apply())) == [200, 409]


# ------------------------------------------------------------------ #11.11
def test_aclosing_runs_inner_finally_immediately() -> None:
    closed_events: list[str] = []

    async def _inner_tokens(messages, **_kwargs):
        try:
            yield "hello "
            yield "world"
        finally:
            closed_events.append("closed")

    async def _run():
        gen = gm_routes._stream_gm_plain_tokens(
            active_llm=SimpleNamespace(stream_chat=_inner_tokens),
            messages=[],
            gm_profile=SimpleNamespace(model="m"),
            tag_filter=gm_routes.ReasoningTagStreamFilter(),
            chunks=[],
        )
        first = await gen.__anext__()
        assert "hello" in first
        await gen.aclose()
        assert closed_events == ["closed"]

    asyncio.run(_run())
    assert phase4_stream is not None


# ------------------------------------------------------------------ #11.12 & #11.13
def test_character_media_uses_repo_media_dir_and_rollbacks_cleanly(api_env, api_user_factory, tmp_path: Path, monkeypatch) -> None:
    client, repo, media_dir = api_env
    _admin_h, _, _ = api_user_factory("adm_m", role="admin")
    user_h, uid, _ = api_user_factory("usr_m", role="user")

    # SillyTavern media registration rollback deletes portrait DB row if gallery registration fails
    orig_reg = repo.register_media_asset
    calls = {"n": 0}

    def _fail_second(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("boom on gallery")
        return orig_reg(*args, **kwargs)

    monkeypatch.setattr(repo, "register_media_asset", _fail_second)
    draft = _draft("RollbackChar")
    with pytest.raises(RuntimeError, match="boom on gallery"):
        chars_router._stage_sillytavern_card_media(
            repo, repo.get_user_by_id(uid), draft, _png_bytes(16, 16), _png_bytes(16, 16)
        )
    assert repo.list_user_private_media_assets(uid) == []
    monkeypatch.setattr(repo, "register_media_asset", orig_reg)

    # 413 upload on campaign-linked character does NOT CoW-fork
    from app.schemas.world import LocationNodeDraft, WorldGlobalRules, WorldWizardDraft

    w = repo.create_world_from_draft(
        WorldWizardDraft(
            name="QuotaWorld",
            global_rules=WorldGlobalRules(setting_overview="overview"),
            locations=[LocationNodeDraft(key="plaza", name="Plaza", summary="s", description="d", is_starting_location=True)],
            edges=[],
            lore_nodes=[],
        ),
        owner_id=uid,
    )
    char = repo.create_character_from_draft(_draft("ForkGuard"), world_id=w.id, owner_id=uid)
    repo.create_campaign(world_id=w.id, character_id=char.id, name="Camp", owner_id=uid)
    before_ids = {c.id for c in repo.list_characters(owner_id=uid)}
    monkeypatch.setattr(config.settings, "user_media_quota_mb", 10 / (1024 * 1024))
    resp = client.post(
        f"/api/characters/{char.id}/portraits/default",
        headers=user_h,
        files={"file": ("p.png", _png_bytes(64, 64), "image/png")},
    )
    assert resp.status_code == 413
    after_ids = {c.id for c in repo.list_characters(owner_id=uid)}
    assert after_ids == before_ids

    # #11.12: get_character_media resolves from repo.media_dir rather than global settings.media_dir
    alt_media = tmp_path / "alt_media"
    alt_file = alt_media / "characters" / char.id / "portraits" / "default.webp"
    alt_file.parent.mkdir(parents=True, exist_ok=True)
    alt_file.write_bytes(b"RIFFalt")
    monkeypatch.setattr(config.settings, "media_dir", str(tmp_path / "empty_global"))
    from app.db.repository import CantinaRepository

    monkeypatch.setattr(chars_router, "get_repo", lambda: CantinaRepository(repo.db_path, media_dir=str(alt_media)))
    media_resp = client.get(f"/api/media/characters/{char.id}/portraits/default.webp", headers=user_h)
    assert media_resp.status_code == 200
    assert media_resp.content == b"RIFFalt"
    # #11.12: get_world_media also resolves from repo.media_dir rather than global settings.media_dir
    from app.routers import worlds as worlds_router

    w_alt_file = alt_media / "worlds" / "images" / "scene.webp"
    w_alt_file.parent.mkdir(parents=True, exist_ok=True)
    w_alt_file.write_bytes(b"RIFFworld")
    monkeypatch.setattr(worlds_router, "get_repo", lambda: CantinaRepository(repo.db_path, media_dir=str(alt_media)))
    repo.add_world_media(
        w.id,
        media_id="wmed_alt1",
        filename="scene.webp",
        label="Alt Scene",
        mime_type="image/webp",
        byte_size=9,
        media_type="image",
        owner_id=uid,
    )
    w_media_resp = client.get("/api/media/worlds/images/scene.webp", headers=user_h)
    assert w_media_resp.status_code == 200
    assert w_media_resp.content == b"RIFFworld"
    assert media_dir != alt_media
    assert get_repo is not None


# ------------------------------------------------------------------ #11.14 (relay ownership)
def test_local_relay_ignores_responses_from_wrong_user_or_tab() -> None:
    async def _run():
        hub = LocalRelayHub()

        class _WS:
            async def send_json(self, _payload):
                pass

        sess_a = hub.register("user_a", "tab_1", _WS())  # type: ignore[arg-type]
        sess_b = hub.register("user_b", "tab_1", _WS())  # type: ignore[arg-type]
        sess_a_other_tab = hub.register("user_a", "tab_2", _WS())  # type: ignore[arg-type]
        sess_a.capabilities = RelayCapabilities()

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[object] = loop.create_future()
        from app.providers.local_relay import _PendingRequest

        hub._pending["req_1"] = _PendingRequest(
            request_id="req_1",
            user_id="user_a",
            tab_id="tab_1",
            kind="complete",
            future=fut,
        )

        # Wrong user & wrong tab ignored
        await hub.handle_message(sess_b, {"type": "llm.done", "request_id": "req_1", "content": "spoof"})
        await hub.handle_message(sess_a_other_tab, {"type": "llm.done", "request_id": "req_1", "content": "spoof"})
        assert not fut.done()

        # Matching user + tab resolves
        await hub.handle_message(sess_a, {"type": "llm.done", "request_id": "req_1", "content": "real"})
        assert fut.done()

    asyncio.run(_run())


# ------------------------------------------------------------------ #11.9 (event loop offload)
def test_unlock_import_offloads_blocking_work_to_thread(api_env, api_user_factory, monkeypatch) -> None:
    import time as _time
    from app.routers import import_export as ie_router
    from app.schemas.import_export import ImportInspectResponse, ImportUnlockRequest

    _client, _repo, _media_dir = api_env
    _admin_h, _, _ = api_user_factory("adm_ev", role="admin")
    _u_h, uid, _ = api_user_factory("usr_ev", role="user")
    user = get_repo().get_user_by_id(uid)

    def _slow_unlock(**_kwargs):
        _time.sleep(0.15)
        return ImportInspectResponse(is_native=True, format_type="zcc", staged_token="stg_ok")

    monkeypatch.setattr(ie_router, "unlock_staged_import", _slow_unlock)

    ticks = 0

    async def _ticker():
        nonlocal ticks
        for _ in range(5):
            await asyncio.sleep(0.015)
            ticks += 1

    async def _run():
        await asyncio.gather(
            ie_router.unlock_import(
                ImportUnlockRequest(staged_token="stg_ok", password="secret"),
                current_user=user,
            ),
            _ticker(),
        )

    asyncio.run(_run())
    assert ticks == 5
