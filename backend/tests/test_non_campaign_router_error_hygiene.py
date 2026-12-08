"""Regression tests for Phase 2D: non-campaign router error hygiene and AST leak guardrail."""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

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
    with pytest.raises(HTTPException) as exc_info, http_error_boundary():
        raise HTTPException(status_code=418, detail="Curated teapot")
    assert exc_info.value.status_code == 418

    with pytest.raises(DomainBadRequestError) as domain_info, http_error_boundary():
        raise DomainBadRequestError("Already curated")
    assert domain_info.value.public_detail == "Already curated"

    with pytest.raises(DomainForbiddenError) as override_forb, http_error_boundary(
        override_forbidden_detail="Overridden forbid"
    ):
        raise DomainForbiddenError("Original", internal_detail="orig_trace")
    assert override_forb.value.public_detail == "Overridden forbid"
    assert override_forb.value.internal_detail == "orig_trace"

    with pytest.raises(DomainConflictError) as override_conf, http_error_boundary(
        conflict_detail="Overridden conflict"
    ):
        raise DomainConflictError("Original", internal_detail="conf_trace")
    assert override_conf.value.public_detail == "Overridden conflict"
    assert override_conf.value.internal_detail == "conf_trace"

    with pytest.raises(DomainNotFoundError) as key_err, http_error_boundary(
        not_found_detail="Item missing."
    ):
        raise KeyError(SECRET_MARKER)
    assert key_err.value.status_code == 404
    assert key_err.value.public_detail == "Item missing."
    assert SECRET_MARKER not in key_err.value.public_detail
    assert SECRET_MARKER in (key_err.value.internal_detail or "")

    with pytest.raises(AppDomainError) as perm_400, http_error_boundary(
        forbidden_detail="Built-in themes cannot be modified or deleted.",
        permission_error_status=400,
    ):
        raise PermissionError(SECRET_MARKER)
    assert perm_400.value.status_code == 400
    assert perm_400.value.public_detail == "Built-in themes cannot be modified or deleted."
    assert SECRET_MARKER not in perm_400.value.public_detail

    with pytest.raises(DomainUnprocessableError) as val_422, http_error_boundary(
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
    with caplog.at_level("WARNING", logger="cybercantina"):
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
    """Negative leak & passthrough tests across all 11 non-campaign routers confirm curated errors."""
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

    async def _raise_domain_conflict(*_args: object, **_kwargs: object) -> object:
        raise DomainConflictError("Wizard conflict preserved.", internal_detail=SECRET_MARKER)

    # 1. worlds.py (404 + 502 wizard endpoints + DomainConflictError passthrough)
    monkeypatch.setattr(CantinaRepository, "get_world", _raise_key)
    r = client.get("/api/worlds/w_1", headers=admin_headers)
    assert r.status_code == 404 and r.json()["detail"] == "World not found."
    assert SECRET_MARKER not in r.text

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
    assert r.status_code == 502 and r.json()["detail"].startswith("Failed to generate world draft.")
    assert SECRET_MARKER not in r.text

    monkeypatch.setattr("app.routers.worlds.generate_world_draft", _raise_domain_conflict)
    r = client.post(
        "/api/wizards/world/draft",
        headers=admin_headers,
        json={
            "name": "Fog Harbor",
            "genre_and_tone": "Noir mystery",
            "core_premise": "Fog hides smuggling rings.",
        },
    )
    assert r.status_code == 409 and r.json()["detail"] == "Wizard conflict preserved."
    assert SECRET_MARKER not in r.text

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
    assert r.status_code == 502 and r.json()["detail"].startswith("Failed to reimagine world map.")
    assert SECRET_MARKER not in r.text

    # 2. characters.py (404 + 502 wizard/distiller + passthrough + 403 public media path)
    monkeypatch.setattr(CantinaRepository, "get_character", _raise_key)
    r = client.get("/api/characters/c_1", headers=admin_headers)
    assert r.status_code == 404 and r.json()["detail"] == "Character not found."
    assert SECRET_MARKER not in r.text

    monkeypatch.setattr("app.routers.characters.generate_character_draft", _raise_runtime)
    r = client.post(
        "/api/wizards/character/draft",
        headers=admin_headers,
        json={"name": "Rex", "archetype": "A tired smuggler"},
    )
    assert r.status_code == 502 and r.json()["detail"].startswith("Failed to generate character draft.")
    assert SECRET_MARKER not in r.text

    monkeypatch.setattr("app.routers.characters.generate_character_draft", _raise_domain_conflict)
    r = client.post(
        "/api/wizards/character/draft",
        headers=admin_headers,
        json={"name": "Rex", "archetype": "A tired smuggler"},
    )
    assert r.status_code == 409 and r.json()["detail"] == "Wizard conflict preserved."
    assert SECRET_MARKER not in r.text

    monkeypatch.setattr("app.routers.characters.distill_sillytavern_card", _raise_runtime)
    r = client.post(
        "/api/wizards/character/import-sillytavern",
        headers=admin_headers,
        files={"file": ("card.json", b'{"name": "Rex", "description": "Pilot"}', "application/json")},
    )
    assert r.status_code == 502 and r.json()["detail"].startswith("Card distillation failed.")
    assert SECRET_MARKER not in r.text

    def _raise_trav(*_args: object, **_kwargs: object) -> Path:
        raise PathTraversalError(SECRET_MARKER)

    monkeypatch.setattr("app.routers.characters.safe_resolve_public_character_media_file_path", _raise_trav)
    r = client.get("/api/media/public/v1/characters/slug/portraits/img.webp", headers=admin_headers)
    assert r.status_code == 403 and r.json()["detail"] == "Access denied: invalid media path."
    assert SECRET_MARKER not in r.text

    # 3. auth.py
    monkeypatch.setattr(CantinaRepository, "update_user_display_name", _raise_val)
    r = client.put("/api/profile", headers=admin_headers, json={"display_name": "Valid Name"})
    assert r.status_code == 400 and r.json()["detail"] == "Invalid profile update."
    assert SECRET_MARKER not in r.text

    # 4. prompts.py
    monkeypatch.setattr(CantinaRepository, "update_prompt_preset", _raise_val)
    r = client.put(
        "/api/prompts/presets/p_1",
        headers=admin_headers,
        json={"name": "Updated Preset"},
    )
    assert r.status_code == 400 and r.json()["detail"] == "Invalid prompt preset update."
    assert SECRET_MARKER not in r.text

    # 5. themes.py (legacy PermissionError -> 400 preserved without leak)
    monkeypatch.setattr(CantinaRepository, "update_user_theme", _raise_perm)
    r = client.put("/api/themes/custom_1", headers=admin_headers, json={"name": "Night"})
    assert r.status_code == 400
    assert r.json()["detail"] == "Built-in themes cannot be modified or deleted."
    assert SECRET_MARKER not in r.text

    # 6. providers.py (Store ValueError -> 422 + UrlBlockedError user_message + probe_draft)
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
    assert r.status_code == 422 and r.json()["detail"] == "Invalid provider configuration."
    assert SECRET_MARKER not in r.text

    async def _raise_prov_url_blocked(*_args: object, **_kwargs: object) -> None:
        raise UrlBlockedError("blocked_by_policy", SECRET_MARKER, user_message="Safe provider policy.")

    monkeypatch.setattr("app.routers.providers.assert_url_allowed", _raise_prov_url_blocked)
    r = client.post(
        "/api/providers",
        headers=admin_headers,
        json={
            "name": "Blocked Probe",
            "type": "ollama",
            "scope": "system",
            "settings": {"base_url": "https://example.com/api"},
        },
    )
    assert r.status_code == 422
    assert r.json()["detail"] == {"code": "blocked_by_policy", "message": "Safe provider policy."}
    assert SECRET_MARKER not in r.text

    def _raise_draft_url_blocked(*_args: object, **_kwargs: object) -> object:
        raise UrlBlockedError("invalid_url", SECRET_MARKER, user_message="Safe draft URL message.")

    monkeypatch.setattr("app.routers.providers.normalize_base_url", _raise_draft_url_blocked)
    r = client.post(
        "/api/providers/probe-draft",
        headers=admin_headers,
        json={"type": "ollama", "base_url": "http://bad.example"},
    )
    assert r.status_code == 200
    assert r.json()["error"] == "Safe draft URL message."
    assert SECRET_MARKER not in r.text

    # 7. media.py (validate_safe_asset_id -> 400 + resolve_asset_disk_path PathTraversalError/ValueError)
    monkeypatch.setattr("app.routers.media.validate_safe_asset_id", _raise_val)
    r = client.get("/api/media/assets/bad_asset", headers=admin_headers)
    assert r.status_code == 400 and r.json()["detail"] == "Invalid media asset ID."
    assert SECRET_MARKER not in r.text

    monkeypatch.setattr("app.routers.media.validate_safe_asset_id", lambda aid: aid)
    monkeypatch.setattr(CantinaRepository, "get_media_asset", lambda *_args, **_kwargs: {"id": "a_1", "mime_type": "image/webp"})
    monkeypatch.setattr(CantinaRepository, "user_can_access_asset", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(CantinaRepository, "resolve_asset_disk_path", _raise_trav)
    r = client.get("/api/media/assets/a_1", headers=admin_headers)
    assert r.status_code == 403 and r.json()["detail"] == "Access denied: invalid media path."
    assert SECRET_MARKER not in r.text

    monkeypatch.setattr(CantinaRepository, "resolve_asset_disk_path", _raise_val)
    r = client.get("/api/media/assets/a_1", headers=admin_headers)
    assert r.status_code == 400 and r.json()["detail"] == "Invalid media path parameters."
    assert SECRET_MARKER not in r.text

    # 8. personas.py
    monkeypatch.setattr(CantinaRepository, "get_persona", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(CantinaRepository, "update_persona", _raise_val)
    r = client.put("/api/personas/per_custom", headers=admin_headers, json={"name": "Updated"})
    assert r.status_code == 400 and r.json()["detail"] == "Invalid persona request."
    assert SECRET_MARKER not in r.text

    # 9. settings.py (UrlBlockedError -> 422 + ProviderUnavailableError -> 409)
    async def _raise_url_blocked(*_args: object, **_kwargs: object) -> None:
        raise UrlBlockedError("blocked_by_policy", SECRET_MARKER, user_message="Safe URL blocked.")

    monkeypatch.setattr("app.routers.settings.assert_url_allowed", _raise_url_blocked)
    r = client.get("/api/ollama/status?base_url=http://127.0.0.1:11434", headers=admin_headers)
    assert r.status_code == 422 and r.json()["detail"] == "Safe URL blocked."
    assert SECRET_MARKER not in r.text

    monkeypatch.setattr(ProviderStore, "get", lambda *_args, **_kwargs: SimpleNamespace(scope="system", owner_id=None))

    def _raise_unavail(*_args: object, **_kwargs: object) -> object:
        raise ProviderUnavailableError("disabled", role="model", provider_id="p_1", detail=SECRET_MARKER)

    monkeypatch.setattr("app.routers.settings.resolve_endpoint", _raise_unavail)
    r = client.get("/api/ollama/status?provider_id=p_1", headers=admin_headers)
    assert r.status_code == 409
    assert r.json()["detail"] == "The model model's provider is unavailable: the provider is disabled."
    assert SECRET_MARKER not in r.text

    # 10. admin_housekeeping.py (real route: /api/admin/chloromancer/run/{job_id})
    async def _raise_job_nf(*_args: object, **_kwargs: object) -> object:
        raise JobNotFoundError("Unknown Chloromancer job.", internal_detail=SECRET_MARKER)

    monkeypatch.setattr(chloromancer_scheduler, "run_job", _raise_job_nf)
    r = client.post("/api/admin/chloromancer/run/unknown", headers=admin_headers)
    assert r.status_code == 404 and r.json()["detail"] == "Unknown Chloromancer job."
    assert SECRET_MARKER not in r.text

    async def _raise_job_running(*_args: object, **_kwargs: object) -> object:
        raise JobAlreadyRunningError("Job already running.", internal_detail=SECRET_MARKER)

    monkeypatch.setattr(chloromancer_scheduler, "run_job", _raise_job_running)
    r = client.post("/api/admin/chloromancer/run/purge", headers=admin_headers)
    assert r.status_code == 409 and r.json()["detail"] == "Job already running."
    assert SECRET_MARKER not in r.text

    # 11. admin_messages.py
    monkeypatch.setattr(CantinaRepository, "reorder_admin_messages", _raise_val)
    r = client.put(
        "/api/admin/messages/reorder",
        headers=admin_headers,
        json={"urgency": "info", "ordered_ids": ["msg_1"]},
    )
    assert r.status_code == 400 and r.json()["detail"] == "Invalid admin message reorder request."
    assert SECRET_MARKER not in r.text


_DEFAULT_EXC_NAMES = frozenset({"exc", "e", "err"})


def _is_raw_exception_expr(node: ast.AST, exc_names: frozenset[str]) -> bool:
    """Return True if *node* leaks or interpolates a caught exception variable directly."""
    if isinstance(node, ast.Name) and node.id in exc_names:
        return True
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"str", "repr"}
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id in exc_names
    ):
        return True
    if isinstance(node, ast.JoinedStr):
        return any(
            isinstance(val, ast.FormattedValue) and _is_raw_exception_expr(val.value, exc_names)
            for val in node.values
        )
    if isinstance(node, ast.Dict):
        return any(v is not None and _is_raw_exception_expr(v, exc_names) for v in node.values)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(_is_raw_exception_expr(elt, exc_names) for elt in node.elts)
    return False


class _HttpLeakVisitor(ast.NodeVisitor):
    def __init__(self, rel_path: Path) -> None:
        self.rel_path = rel_path
        self.offenders: list[str] = []
        self._scope_names: list[str] = []

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        pushed = node.name is not None
        if node.name is not None:
            self._scope_names.append(node.name)
        try:
            self.generic_visit(node)
        finally:
            if pushed:
                self._scope_names.pop()

    def visit_Call(self, node: ast.Call) -> None:
        bound = _DEFAULT_EXC_NAMES | frozenset(self._scope_names)
        for kw in node.keywords:
            if kw.arg in ("detail", "error") and _is_raw_exception_expr(kw.value, bound):
                self.offenders.append(f"{self.rel_path}:{node.lineno}")
        is_http_exc = (isinstance(node.func, ast.Name) and node.func.id == "HTTPException") or (
            isinstance(node.func, ast.Attribute) and node.func.attr == "HTTPException"
        )
        if is_http_exc and len(node.args) >= 2 and _is_raw_exception_expr(node.args[1], bound):
            self.offenders.append(f"{self.rel_path}:{node.lineno}")
        self.generic_visit(node)


def test_no_raw_exception_detail_in_routers_or_dependencies() -> None:
    """AST guardrail preventing raw exception exposure in router HTTP details, nested dicts, or error fields."""
    backend_app = Path(__file__).resolve().parents[1] / "app"
    targets = [*sorted((backend_app / "routers").rglob("*.py")), backend_app / "dependencies.py"]
    offenders: list[str] = []

    for py_path in targets:
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
        visitor = _HttpLeakVisitor(py_path.relative_to(backend_app.parent))
        visitor.visit(tree)
        offenders.extend(visitor.offenders)

    assert offenders == [], f"Raw exception detail exposures found: {offenders}"
