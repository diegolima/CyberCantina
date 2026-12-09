"""Unit tests for Stage 1 workspace GM config registry, settings service gm_* fix, and inline helpers."""

from __future__ import annotations

import json
import math
from types import SimpleNamespace
from pathlib import Path

import pytest

from app.config import AppSettings, ModelProfile
from app.db.provider_store import ProviderStore
from app.db.repository import CantinaRepository
from app.engine.workspace_gm.config_registry import (
    CONFIG_BLOCKLIST_FIELDS,
    list_visible_config_sections,
    list_writable_config_sections,
    read_config_section,
)
from app.engine.workspace_gm.proposals_common import (
    ProposalForbiddenError,
    ProposalValidationError,
    merge_inline_edited_value,
)
from app.providers.settings_service import apply_settings
from app.schemas.auth import UserModelSettingsPayload, UserProfile
from app.schemas.provider import ProviderModelInfo
from app.schemas.workspace_gm import WorkspaceGmChangeItem


def _make_repo(tmp_path: Path) -> CantinaRepository:
    db_path = str(tmp_path / "test_stage1.db")
    media_dir = str(tmp_path / "media")
    repo = CantinaRepository(db_path=db_path, media_dir=media_dir)
    repo.init_db()
    return repo


def _seed_user(repo: CantinaRepository, *, user_id: str, username: str, role: str) -> UserProfile:
    repo.create_user(
        user_id=user_id,
        username=username,
        display_name=username.title(),
        password_hash="",
        role=role,
    )
    user = repo.get_user_by_id(user_id)
    assert user is not None
    return user


def test_apply_settings_copies_gm_fields_and_restores_cleanly(tmp_path: Path) -> None:
    from app.config import settings as global_settings

    snapshot = global_settings.model_copy(deep=True)
    try:
        store = ProviderStore(str(tmp_path / "prov.db"))
        persisted: list[AppSettings] = []
        updated = global_settings.model_copy(
            update={
                "settings_revision": 0,
                "gm_model_role": "clerk",
                "gm_temperature": 0.25,
                "gm_max_tokens": 2048,
                "gm_tools_enabled": True,
            }
        )
        res = apply_settings(updated, store, persist=persisted.append)
        assert res.settings.gm_model_role == "clerk"
        assert res.settings.gm_temperature == pytest.approx(0.25)
        assert res.settings.gm_max_tokens == 2048
        assert res.settings.gm_tools_enabled is True
        assert persisted and persisted[-1].gm_tools_enabled is True
        assert persisted[-1].gm_model_role == "clerk"
    finally:
        for fname in AppSettings.model_fields:
            if fname not in ("db_path", "media_dir"):
                setattr(global_settings, fname, getattr(snapshot, fname))


def test_user_model_settings_with_meta_returns_updated_at(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = _seed_user(repo, user_id="u_meta", username="meta", role="user")

    empty_payload, empty_ts = repo.get_user_model_settings_with_meta(user.id)
    assert empty_payload is None
    assert empty_ts is None

    preset = repo.create_prompt_preset(
        owner_id=user.id,
        name="My Test Preset",
    )
    saved = repo.save_user_model_settings(
        user.id,
        UserModelSettingsPayload(
            working_memory_turns=16,
            active_prompt_preset_id=preset.id,
        ),
    )
    assert saved.working_memory_turns == 16

    payload, updated_at = repo.get_user_model_settings_with_meta(user.id)
    assert payload is not None
    assert payload.working_memory_turns == 16
    assert payload.active_prompt_preset_id == preset.id
    assert isinstance(updated_at, str) and len(updated_at) > 10


def test_merge_inline_edited_value_number_nullable_enum_and_forbidden_error() -> None:
    assert ProposalForbiddenError("nope").status_code == 403

    num_chg = WorkspaceGmChangeItem(
        change_id="c_num",
        field_path="gm_temperature",
        op="set",
        label="GM Temperature",
        value_kind="number",
        before=0.5,
        after=0.7,
        min_value=0.0,
        max_value=2.0,
        nullable=False,
    )
    assert merge_inline_edited_value(num_chg, {"c_num": 1.2}) == pytest.approx(1.2)
    with pytest.raises(ProposalValidationError):
        merge_inline_edited_value(num_chg, {"c_num": None})
    with pytest.raises(ProposalValidationError):
        merge_inline_edited_value(num_chg, {"c_num": True})
    with pytest.raises(ProposalValidationError):
        merge_inline_edited_value(num_chg, {"c_num": math.nan})
    with pytest.raises(ProposalValidationError):
        merge_inline_edited_value(num_chg, {"c_num": 2.5})

    nullable_num = WorkspaceGmChangeItem(
        change_id="c_ctx",
        field_path="chapter_context_size",
        op="set",
        label="Chapter Context Size",
        value_kind="number",
        before=16384,
        after=32768,
        min_value=4096,
        max_value=131072,
        nullable=True,
    )
    assert merge_inline_edited_value(nullable_num, {"c_ctx": None}) is None
    assert merge_inline_edited_value(nullable_num, {"c_ctx": 65536}) == 65536

    enum_chg = WorkspaceGmChangeItem(
        change_id="c_enum",
        field_path="gm_model_role",
        op="set",
        label="GM Model Role",
        value_kind="string",
        before="primary",
        after="clerk",
        allowed_values=["primary", "clerk"],
    )
    assert merge_inline_edited_value(enum_chg, {"c_enum": "primary"}) == "primary"
    with pytest.raises(ProposalValidationError):
        merge_inline_edited_value(enum_chg, {"c_enum": "invalid_role"})


def test_config_registry_global_models_and_secret_free_providers(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = _seed_user(repo, user_id="u_reg", username="reguser", role="user")
    admin = _seed_user(repo, user_id="u_adm", username="regadmin", role="admin")

    user_writable = {s.id for s in list_writable_config_sections(is_admin=False)}
    admin_writable = {s.id for s in list_writable_config_sections(is_admin=True)}
    admin_visible = {s.id for s in list_visible_config_sections(is_admin=True)}

    assert user_writable == {"profile_preferences", "user_model_settings"}
    assert "global_models" in admin_writable
    assert "global_models" in admin_visible
    assert "user_capabilities" not in admin_writable
    assert "embeddings_summary" not in admin_writable
    assert "provider_credential_store" in CONFIG_BLOCKLIST_FIELDS

    prov = repo.providers.create(
        name="Local Sys Ollama",
        type="ollama",
        scope="system",
        owner_id=None,
        color="emerald",
        is_enabled=True,
        base_url="http://127.0.0.1:9999/secret-path",
        bearer_token="sk-top-secret-bearer",
        network_restricted=False,
    )
    repo.providers.record_probe(
        prov.id,
        models=[ProviderModelInfo(name=f"model-{i}") for i in range(25)],
        error_code=None,
        probed_at="2026-12-09T12:00:00+00:00",
    )
    app_cfg = AppSettings(
        actor_profile=ModelProfile(
            provider_id=prov.id,
            base_url="http://127.0.0.1:9999/secret-path",
            api_key="sk-legacy",
            model="model-0",
        )
    )
    eff = SimpleNamespace(
        actor=app_cfg.actor_profile,
        clerk=app_cfg.clerk_profile,
        chapter_actor_profile=None,
        clerk_mirrors_actor=False,
    )

    with pytest.raises(PermissionError):
        read_config_section("global_models", user=user, eff=eff, app_settings=app_cfg, repo=repo)

    gm_sec = read_config_section("global_models", user=admin, eff=eff, app_settings=app_cfg, repo=repo)
    raw = json.dumps(gm_sec)
    assert "sk-top-secret-bearer" not in raw
    assert "http://127.0.0.1:9999" not in raw
    provs = gm_sec["data"]["available_providers"]
    assert len(provs) == 1
    assert provs[0]["id"] == prov.id
    assert len(provs[0]["models"]) == 20
    assert "base_url" not in provs[0]
    assert "bearer_token" not in provs[0]

    user_sec = read_config_section("user_model_settings", user=user, eff=eff, app_settings=app_cfg, repo=repo)
    assert len(user_sec["data"]["available_providers"]) == 1
    assert "model_routing" in user_sec["data"]
    assert user_sec["data"]["model_routing"]["enabled"] is False

    # BYOP provider visibility respects allow_user_providers & secret stripping
    user_prov = repo.providers.create(
        name="Player BYOP",
        type="openai_compat",
        scope="user",
        owner_id=user.id,
        color="amber",
        is_enabled=True,
        base_url="https://api.byop.example/v1",
        bearer_token="sk-player-byop-secret",
        network_restricted=False,
    )
    repo.providers.record_probe(
        user_prov.id,
        models=[ProviderModelInfo(name="byop-chat-1")],
        error_code=None,
        probed_at="2026-12-09T12:05:00+00:00",
    )
    byop_cfg = AppSettings(
        allow_user_model_overrides=True,
        allow_user_providers=True,
        actor_profile=app_cfg.actor_profile,
    )
    user_byop_sec = read_config_section("user_model_settings", user=user, eff=eff, app_settings=byop_cfg, repo=repo)
    byop_ids = {p["id"] for p in user_byop_sec["data"]["available_providers"]}
    assert user_prov.id in byop_ids
    assert "sk-player-byop-secret" not in json.dumps(user_byop_sec)
    assert "https://api.byop.example" not in json.dumps(user_byop_sec)
