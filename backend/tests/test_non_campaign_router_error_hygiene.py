"""Regression tests for Phase 2D: non-campaign router error hygiene and AST leak guardrail."""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.db.provider_store import ProviderNameConflictError, ProviderNotFoundError, ProviderStore
from app.db.repository import CantinaRepository
from app.dependencies import render_webp_bytes, safe_resolve_media_path
from app.errors import (
    AppDomainError,
    DomainBadRequestError,
    DomainConflictError,
    DomainForbiddenError,
    DomainNotFoundError,
    DomainUnprocessableError,
)
from app.housekeeping import JobAlreadyRunningError, JobNotFoundError, chloromancer_scheduler
from app.main import create_app
from app.providers.resolver import ProviderUnavailableError
from app.routers.error_boundary import http_error_boundary
from app.security.media_path import PathTraversalError
from app.security.url_policy import UrlBlockedError

SECRET_MARKER = "INTERNAL_SECRET_TRACE"


def test_http_error_boundary_mapping_and_isolation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """http_error_boundary maps raw errors to curated domain errors and isolates internal details."""
    with pytest.raises(HTTPException) as exc_info:
        with http_error_boundary():
            raise HTTPException(status_code=418, detail="Curated teapot")
    assert exc_info.value.status_code == 418

    with pytest.raises(DomainBadRequestError) as domain_info:
        with http_error_boundary():
            raise DomainBadRequestError("Already curated")
    assert domain_info.value.public_detail == "Already curated"

    with pytest.raises(DomainForbiddenError) as override_forb:
        with http_error_boundary(override_forbidden_detail="Overridden forbid"):
            raise DomainForbiddenError("Original", internal_detail="orig_trace")
    assert override_forb.value.public_detail == "Overridden forbid"
    assert override_forb.value.internal_detail == "orig_trace"

    with pytest.raises(DomainConflictError) as override_conf:
        with http_error_boundary(conflict_detail="Overridden conflict"):
            raise DomainConflictError("Original", internal_detail="conf_trace")
    assert override_conf.value.public_detail == "Overridden conflict"
    assert override_conf.value.internal_detail == "conf_trace"

    with pytest.raises(DomainNotFoundError) as key_err:
        with http_error_boundary(not_found_detail="Item missing."):
            raise KeyError(SECRET_MARKER)
    assert key_err.value.status_code == 404
    assert key_err.value.public_detail == "Item missing."
    assert SECRET_MARKER not in key_err.value.public_detail
    assert SECRET_MARKER in (key_err.value.internal_detail or "")

    with pytest.raises(AppDomainError) as perm_400:
        with http_error_boundary(
            forbidden_detail="Built-in themes cannot be modified or deleted.",
            permission_error_status=400,
        ):
            raise PermissionError(SECRET_MARKER)
    assert perm_400.value.status_code == 400
    assert perm_400.value.public_detail == "Built-in themes cannot be modified or deleted."
    assert SECRET_MARKER not in perm_400.value.public_detail

    with pytest.raises(DomainUnprocessableError) as val_422:
        with http_error_boundary(
            bad_request_detail="Unprocessable payload.",
            value_error_status=422,
        ):
            raise ValueError(SECRET_MARKER)
    assert val_422.value.status_code == 422
    assert val_422.value.public_detail == "Unprocessable payload."
    assert SECRET_MARKER not in val_422.value.public_detail

    ephemeral_app = create_app()

    @ephemeral_app.get("/api/_test/boundary-secret")
    def _route() -> None:
        with http_error_boundary(bad_request_detail="Safe error boundary detail."):
            raise ValueError(SECRET_MARKER)

    client = TestClient(ephemeral_app)
    with caplog.at_level("WARNING", logger="app.main"):
        resp = client.get("/api/_test/boundary-secret")
    assert resp.status_code == 400
    assert resp.json() == {"detail": "Safe error boundary detail."}
    assert SECRET_MARKER not in resp.text
    assert any(SECRET_MARKER in rec.message for rec in caplog.records)


def test_reparented_domain_errors_mro_and_curated_messages() -> None:
    """Reparented errors preserve legacy stdlib MRO while hiding internal details from public APIs."""
    prov_nf = ProviderNotFoundError(f"prov_{SECRET_MARKER}")
    assert isinstance(prov_nf, DomainNotFoundError)
    assert isinstance(prov_nf, KeyError)
    assert isinstance(prov_nf, AppDomainError)
    assert prov_nf.status_code == 404
    assert prov_nf.public_detail == "Provider not found."
    assert str(prov_nf) == "Provider not found."
    assert SECRET_MARKER not in prov_nf.public_detail
    assert SECRET_MARKER in (prov_nf.internal_detail or "")

    prov_conflict = ProviderNameConflictError("A provider named 'Test' already exists.")
    assert isinstance(prov_conflict, DomainConflictError)
    assert isinstance(prov_conflict, ValueError)
    assert prov_conflict.status_code == 409

    job_nf = JobNotFoundError("Unknown job.")
    assert isinstance(job_nf, DomainNotFoundError)
    assert isinstance(job_nf, KeyError)
    assert job_nf.status_code == 404

    job_running = JobAlreadyRunningError("Job already running.")
    assert isinstance(job_running, DomainConflictError)
    assert isinstance(job_running, ValueError)
    assert isinstance(job_running, RuntimeError)
    assert job_running.status_code == 409

    url_err = UrlBlockedError(
        "blocked_by_policy",
        "Raw internal message.",
        user_message="Safe URL policy message.",
    )
    assert isinstance(url_err, ValueError)
    assert url_err.user_message == "Safe URL policy message."

    unavail = ProviderUnavailableError(
        "disabled",
        role="actor",
        provider_id="p_1",
        detail=SECRET_MARKER,
    )
    assert isinstance(unavail, RuntimeError)
    assert SECRET_MARKER in str(unavail)
    assert SECRET_MARKER not in unavail.user_message
    assert "disabled" in unavail.user_message


def test_dependencies_media_helpers_never_leak_raw_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """dependencies.py path resolvers and image processor emit curated details without raw traces."""
    def _raise_trav(*_args: object, **_kwargs: object) -> Path:
        raise PathTraversalError(SECRET_MARKER)

    monkeypatch.setattr("app.dependencies.safe_resolve_media_file_path", _raise_trav)
    with pytest.raises(HTTPException) as trav_exc:
        safe_resolve_media_path("char_1", "portraits", "ok.webp")
    assert trav_exc.value.status_code == 403
    assert trav_exc.value.detail == "Access denied: invalid media path."
    assert SECRET_MARKER not in str(trav_exc.value.detail)

    def _raise_val(*_args: object, **_kwargs: object) -> Path:
        raise ValueError(SECRET_MARKER)

    monkeypatch.setattr("app.dependencies.safe_resolve_media_file_path", _raise_val)
    with pytest.raises(HTTPException) as val_exc:
        safe_resolve_media_path("char_1", "portraits", "ok.webp")
    assert val_exc.value.status_code == 400
    assert val_exc.value.detail == "Invalid media path parameters."
    assert SECRET_MARKER not in str(val_exc.value.detail)

    with pytest.raises(HTTPException) as img_exc:
        render_webp_bytes(b"not-an-image-" + SECRET_MARKER.encode("utf-8"))
    assert img_exc.value.status_code == 400
    assert img_exc.value.detail == "Invalid image format."
    assert SECRET_MARKER not in str(img_exc.value.detail)


def test_non_campaign_routers_never_leak_raw_exceptions(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Negative leak tests across all 11 non-campaign routers confirm raw errors stay server-side."""
    client, _repo, _media_dir = api_env
    admin_headers, _admin_id, _ = api_user_factory("audit_admin", role="admin")
    _user_headers, _user_id, _ = api_user_factory("audit_user", role="user")

    def _raise_key(*_args: object, **_kwargs: object) -> object:
        raise KeyError(SECRET_MARKER)

    def _raise_val(*_args: object, **_kwargs: object) -> object:
        raise ValueError(SECRET_MARKER)

    def _raise_perm(*_args: object, **_kwargs: object) -> object:
        raise PermissionError(SECRET_MARKER)

    async def _raise_runtime(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError(SECRET_MARKER)

    # 1. worlds.py (404 + 502 wizard endpoints)
    monkeypatch.setattr(CantinaRepository, "get_world", _raise_key)
    r = client.get("/api/worlds/w_1", headers=admin_headers)
    assert r.status_code == 404 and SECRET_MARKER not in r.text

    monkeypatch.setattr("app.routers.worlds.generate_world_draft", _raise_runtime)
    r = client.post(
        "/api/wizards/world/draft",
        headers=admin_headers,
        json={
            "name": "Fog Harbor",
            "genre_and_tone": "Noir mystery",
            "core_premise": "Fog hides smuggling rings.",
        },
    )
    assert r.status_code == 502 and SECRET_MARKER not in r.text

    monkeypatch.setattr("app.routers.worlds.reimagine_world_map", _raise_runtime)
    r = client.post(
        "/api/wizards/world/reimagine-map",
        headers=admin_headers,
        json={
            "world_name": "Harbor",
            "global_rules": {"genre": "Noir", "setting_overview": "Rain-slicked docks."},
            "map_description": "Docks connected to a lighthouse.",
        },
    )
    assert r.status_code == 502 and SECRET_MARKER not in r.text

    # 2. characters.py (404 + 502 wizard/distiller + 403 public media path)
    monkeypatch.setattr(CantinaRepository, "get_character", _raise_key)
    r = client.get("/api/characters/c_1", headers=admin_headers)
    assert r.status_code == 404 and SECRET_MARKER not in r.text

    monkeypatch.setattr("app.routers.characters.generate_character_draft", _raise_runtime)
    r = client.post(
        "/api/wizards/character/draft",
        headers=admin_headers,
        json={"name": "Rex", "archetype": "A tired smuggler"},
    )
    assert r.status_code == 502 and SECRET_MARKER not in r.text

    monkeypatch.setattr("app.routers.characters.distill_sillytavern_card", _raise_runtime)
    r = client.post(
        "/api/wizards/character/import-sillytavern",
        headers=admin_headers,
        files={"file": ("card.json", b'{"name": "Rex", "description": "Pilot"}', "application/json")},
    )
    assert r.status_code == 502 and SECRET_MARKER not in r.text

    def _raise_trav(*_args: object, **_kwargs: object) -> Path:
        raise PathTraversalError(SECRET_MARKER)

    monkeypatch.setattr("app.routers.characters.safe_resolve_public_character_media_file_path", _raise_trav)
    r = client.get("/api/media/public/v1/characters/slug/portraits/img.webp", headers=admin_headers)
    assert r.status_code == 403 and SECRET_MARKER not in r.text

    # 3. auth.py
    monkeypatch.setattr(CantinaRepository, "update_user_display_name", _raise_val)
    r = client.put("/api/profile", headers=admin_headers, json={"display_name": "Valid Name"})
    assert r.status_code == 400 and SECRET_MARKER not in r.text

    # 4. prompts.py
    monkeypatch.setattr(CantinaRepository, "update_prompt_preset", _raise_val)
    r = client.put(
        "/api/prompts/presets/p_1",
        headers=admin_headers,
        json={"name": "Updated Preset"},
    )
    assert r.status_code == 400 and SECRET_MARKER not in r.text

    # 5. themes.py (legacy PermissionError -> 400 preserved without leak)
    monkeypatch.setattr(CantinaRepository, "update_user_theme", _raise_perm)
    r = client.put("/api/themes/custom_1", headers=admin_headers, json={"name": "Night"})
    assert r.status_code == 400 and SECRET_MARKER not in r.text

    # 6. providers.py
    async def _noop_async(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr("app.routers.providers.assert_url_allowed", _noop_async)
    monkeypatch.setattr(ProviderStore, "create", _raise_val)
    r = client.post(
        "/api/providers",
        headers=admin_headers,
        json={
            "name": "Leaky Probe",
            "type": "ollama",
            "scope": "system",
            "settings": {"base_url": "https://example.com/api"},
        },
    )
    assert r.status_code == 422 and SECRET_MARKER not in r.text

    # 7. media.py
    monkeypatch.setattr("app.routers.media.validate_safe_asset_id", _raise_val)
    r = client.get("/api/media/assets/bad_asset", headers=admin_headers)
    assert r.status_code == 400 and SECRET_MARKER not in r.text

    # 8. personas.py
    monkeypatch.setattr(CantinaRepository, "get_persona", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(CantinaRepository, "update_persona", _raise_val)
    r = client.put("/api/personas/per_custom", headers=admin_headers, json={"name": "Updated"})
    assert r.status_code == 400 and SECRET_MARKER not in r.text

    # 9. settings.py
    async def _raise_url_blocked(*_args: object, **_kwargs: object) -> None:
        raise UrlBlockedError("blocked_by_policy", SECRET_MARKER, user_message="Safe URL blocked.")

    monkeypatch.setattr("app.routers.settings.assert_url_allowed", _raise_url_blocked)
    r = client.get("/api/ollama/status?base_url=http://127.0.0.1:11434", headers=admin_headers)
    assert r.status_code == 422
    assert r.json()["detail"] == "Safe URL blocked."
    assert SECRET_MARKER not in r.text

    # 10. admin_housekeeping.py
    async def _raise_job_nf(*_args: object, **_kwargs: object) -> object:
        raise JobNotFoundError("Unknown Chloromancer job.", internal_detail=SECRET_MARKER)

    monkeypatch.setattr(chloromancer_scheduler, "run_job", _raise_job_nf)
    r = client.post("/api/admin/chloromancer/jobs/unknown/run", headers=admin_headers)
    assert r.status_code == 404 and SECRET_MARKER not in r.text

    # 11. admin_messages.py
    monkeypatch.setattr(CantinaRepository, "reorder_admin_messages", _raise_val)
    r = client.put(
        "/api/admin/messages/reorder",
        headers=admin_headers,
        json={"urgency": "info", "ordered_ids": ["msg_1"]},
    )
    assert r.status_code == 400 and SECRET_MARKER not in r.text


def _is_raw_exception_expr(node: ast.AST) -> bool:
    """Return True if *node* formats or stringifies a bare exception variable (`exc`, `e`, `err`)."""
    raw_names = {"exc", "e", "err"}
    if isinstance(node, ast.Name) and node.id in raw_names:
        return True
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "str"
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id in raw_names
    ):
        return True
    if isinstance(node, ast.JoinedStr):
        for val in node.values:
            if isinstance(val, ast.FormattedValue) and _is_raw_exception_expr(val.value):
                return True
    return False


def test_no_raw_exception_detail_in_routers_or_dependencies() -> None:
    """AST guardrail preventing regression to `detail=str(exc)` or f'...{exc}' in routers/dependencies."""
    backend_app = Path(__file__).resolve().parents[1] / "app"
    targets = sorted((backend_app / "routers").rglob("*.py")) + [backend_app / "dependencies.py"]
    offenders: list[str] = []

    for py_path in targets:
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for kw in node.keywords:
                if kw.arg == "detail" and _is_raw_exception_expr(kw.value):
                    rel = py_path.relative_to(backend_app.parent)
                    offenders.append(f"{rel}:{node.lineno}")

    assert offenders == [], f"Raw exception detail exposures found: {offenders}"
