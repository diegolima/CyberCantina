"""Tests for single-user local mode consolidation and legacy delegate_cognition_to_clerk removal."""

from __future__ import annotations

import os
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app import config
from app.config import AppSettings, ModelProfile, ModelRoutingConfig, ModelRoutingRule, persist_settings, settings
from app.db.repository import CantinaRepository
from app.dependencies import (
    get_effective_agent_dispatch_mode,
    get_effective_persona_disclosure_mode,
    resolve_effective_models,
)
from app.providers.seeder import consolidate_single_user_overrides
from app.schemas.auth import UserModelSettingsPayload


def _make_single_user_admin(repo: CantinaRepository) -> str:
    """Create a sole passwordless admin so repo.is_single_user_passwordless_mode() is True."""
    user = repo.create_user(
        username="local_admin",
        display_name="Local Admin",
        password_hash=None,
        role="admin",
    )
    assert repo.is_single_user_passwordless_mode() is True
    return user.id


def test_legacy_settings_with_delegate_cognition_loads_cleanly() -> None:
    loaded = AppSettings.model_validate({"delegate_cognition_to_clerk": True})
    assert not hasattr(loaded, "delegate_cognition_to_clerk")


def test_consolidate_single_user_overrides_promotes_providers_and_models_non_destructively(
    api_env: tuple[TestClient, CantinaRepository, Path],
    monkeypatch,
) -> None:
    _client, repo, _media_dir = api_env
    admin_id = _make_single_user_admin(repo)

    # Personal server-stored provider (created before system provider so both can share the name "Ollama")
    # and a personal browser-stored provider.
    personal_srv = repo.providers.create(
        name="Ollama",
        type="ollama",
        scope="user",
        owner_id=admin_id,
        color="purple",
        is_enabled=True,
        base_url="http://127.0.0.1:11434",
        bearer_token="secret-tok",
        network_restricted=True,
        credential_storage="server",
    )
    # Seed an existing system provider named "Ollama" to exercise name collision resolution on promotion.
    existing_sys = repo.providers.create(
        name="Ollama",
        type="ollama",
        scope="system",
        owner_id=None,
        color="cyan",
        is_enabled=True,
        base_url="http://127.0.0.1:11434",
        bearer_token=None,
        network_restricted=False,
    )
    personal_browser = repo.providers.create(
        name="My Browser OpenRouter",
        type="openrouter",
        scope="user",
        owner_id=admin_id,
        color="indigo",
        is_enabled=True,
        base_url="https://openrouter.ai/api/v1",
        bearer_token=None,
        network_restricted=True,
        credential_storage="browser",
    )

    personal_actor = ModelProfile(provider_id=personal_srv.id, model="qwen3:14b", temperature=0.8)
    personal_clerk = ModelProfile(provider_id=existing_sys.id, model="qwen2.5:3b", temperature=0.2)
    personal_routing = ModelRoutingConfig(
        enabled=True,
        rules=[
            ModelRoutingRule(
                id="rule_1",
                name="Mature",
                enabled=True,
                condition="intimate scene",
                actor_profile=ModelProfile(provider_id=personal_srv.id, model="dolphin-mistral"),
            )
        ],
    )
    repo.save_user_model_settings(
        admin_id,
        UserModelSettingsPayload(
            actor_profile=personal_actor,
            clerk_profile=personal_clerk,
            clerk_mirrors_actor=False,
            model_routing=personal_routing,
            working_memory_turns=18,
            agent_dispatch_mode="parallel",
            persona_disclosure_mode="hybrid",
            gm_model_role="clerk",
            gm_tools_enabled=True,
            active_prompt_preset_id="builtin-default",
        ),
    )

    monkeypatch.setattr(settings, "actor_profile", ModelProfile(provider_id=existing_sys.id, model="old-actor"))
    monkeypatch.setattr(settings, "clerk_profile", ModelProfile(provider_id=existing_sys.id, model="old-clerk"))
    monkeypatch.setattr(settings, "clerk_mirrors_actor", True)
    monkeypatch.setattr(settings, "model_routing", ModelRoutingConfig(enabled=False, rules=[]))

    changed = consolidate_single_user_overrides(repo, settings, settings_path=None)
    assert changed is True

    # 1. Server-stored personal provider was promoted in-place preserving its exact ID and resolving name collision.
    promoted = repo.providers.get(personal_srv.id)
    assert promoted is not None
    assert promoted.scope == "system"
    assert promoted.owner_id is None
    assert promoted.network_restricted is False
    assert promoted.name != "Ollama"
    assert promoted.name.startswith("Ollama")

    # 2. Browser-stored personal provider was NOT deleted or mutated.
    browser_kept = repo.providers.get(personal_browser.id)
    assert browser_kept is not None
    assert browser_kept.scope == "user"
    assert browser_kept.credential_storage == "browser"

    # 3. Model roles & routing were promoted into global AppSettings.
    assert settings.actor_profile.provider_id == personal_srv.id
    assert settings.actor_profile.model == "qwen3:14b"
    assert settings.clerk_profile.model == "qwen2.5:3b"
    assert settings.clerk_mirrors_actor is False
    assert settings.model_routing.enabled is True
    assert settings.model_routing.rules[0].name == "Mature"

    # 4. Personal model-override fields were cleared while Behavior & Preset settings stayed intact.
    after_user = repo.get_user_model_settings(admin_id)
    assert after_user is not None
    assert after_user.actor_profile is None
    assert after_user.clerk_profile is None
    assert after_user.clerk_mirrors_actor is None
    assert after_user.model_routing is None
    assert after_user.working_memory_turns == 18
    assert after_user.agent_dispatch_mode == "parallel"
    assert after_user.persona_disclosure_mode == "hybrid"
    assert after_user.gm_model_role == "clerk"
    assert after_user.gm_tools_enabled is True
    assert after_user.active_prompt_preset_id == "builtin-default"

    # 5. Re-running consolidation is idempotent.
    assert consolidate_single_user_overrides(repo, settings, settings_path=None) is False


def test_single_user_mode_ignores_stale_model_overrides_but_honors_behavior_when_overrides_disabled(
    api_env: tuple[TestClient, CantinaRepository, Path],
    monkeypatch,
) -> None:
    client, repo, _media_dir = api_env
    admin_id = _make_single_user_admin(repo)
    sys_prov = repo.providers.create(
        name="System Ollama",
        type="ollama",
        scope="system",
        owner_id=None,
        color="cyan",
        is_enabled=True,
        base_url="http://127.0.0.1:11434",
        bearer_token=None,
        network_restricted=False,
    )

    monkeypatch.setattr(settings, "allow_user_model_overrides", False)
    monkeypatch.setattr(settings, "allow_user_providers", False)
    monkeypatch.setattr(settings, "actor_profile", ModelProfile(provider_id=sys_prov.id, model="global-actor"))
    monkeypatch.setattr(settings, "clerk_profile", ModelProfile(provider_id=sys_prov.id, model="global-clerk"))
    monkeypatch.setattr(settings, "clerk_mirrors_actor", False)
    monkeypatch.setattr(settings, "agent_dispatch_mode", "sequential")

    # Even if stale user model overrides exist in SQLite and allow_user_model_overrides is False:
    repo.save_user_model_settings(
        admin_id,
        UserModelSettingsPayload(
            actor_profile=ModelProfile(provider_id=sys_prov.id, model="stale-user-actor"),
            clerk_profile=ModelProfile(provider_id=sys_prov.id, model="stale-user-clerk"),
            clerk_mirrors_actor=True,
            working_memory_turns=22,
            agent_dispatch_mode="parallel",
            persona_disclosure_mode="token_matching",
            gm_model_role="clerk",
            gm_tools_enabled=True,
        ),
    )

    eff = resolve_effective_models(admin_id)
    # Global AppSettings is the sole authority for models/routing
    assert eff.actor.model == "global-actor"
    assert eff.clerk.model == "global-clerk"
    assert eff.clerk_mirrors_actor is False
    # Behavior settings remain honored in single-user mode regardless of allow_user_model_overrides
    assert eff.working_memory_turns == 22
    assert eff.gm_model_role == "clerk"
    assert eff.gm_tools_enabled is True
    assert get_effective_agent_dispatch_mode(admin_id) == "parallel"
    assert get_effective_persona_disclosure_mode(admin_id) == "token_matching"

    # API /api/profile/models strips stale personal model overrides in single-user mode and allows saving Behavior
    get_res = client.get("/api/profile/models")
    assert get_res.status_code == 200
    body = get_res.json()
    assert body["user_actor_profile"] is None
    assert body["user_clerk_profile"] is None
    assert body["effective_actor_profile"]["model"] == "global-actor"
    assert body["effective_gm_tools_enabled"] is True

    put_res = client.put(
        "/api/profile/models",
        json={
            "actor_profile": {"provider_id": sys_prov.id, "model": "should-be-ignored"},
            "working_memory_turns": 26,
            "gm_model_role": "clerk",
        },
    )
    assert put_res.status_code == 200
    put_body = put_res.json()
    assert put_body["user_actor_profile"] is None
    assert put_body["effective_actor_profile"]["model"] == "global-actor"
    assert put_body["effective_working_memory_turns"] == 26


def test_profile_models_put_strips_default_behavior_fields_and_has_override(
    api_env: tuple[TestClient, CantinaRepository, Path],
) -> None:
    client, repo, _media_dir = api_env
    admin_id = _make_single_user_admin(repo)

    res = client.put(
        "/api/profile/models",
        json={
            "working_memory_turns": settings.memory_config.working_memory_turns,
            "agent_dispatch_mode": settings.agent_dispatch_mode,
            "chapter_max_tokens": settings.chapter_max_tokens,
            "persona_disclosure_mode": "llm_intent",
            "gm_reasoning_effort": "auto",
            "gm_tools_enabled": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["has_override"] is True
    assert body["user_persona_disclosure_mode"] is None
    assert body["user_agent_dispatch_mode"] is None
    assert body["user_working_memory_turns"] is None
    assert body["user_chapter_max_tokens"] is None
    assert body["user_gm_tools_enabled"] is True

    stored = repo.get_user_model_settings(admin_id)
    assert stored is not None
    assert stored.agent_dispatch_mode is None
    assert stored.working_memory_turns is None
    assert stored.chapter_max_tokens is None
    assert stored.gm_reasoning_effort is None
    assert stored.gm_tools_enabled is True

    # Resetting gm_tools_enabled back to global default leaves has_override False
    reset_res = client.put(
        "/api/profile/models",
        json={
            "persona_disclosure_mode": "llm_intent",
            "gm_tools_enabled": settings.gm_tools_enabled,
        },
    )
    assert reset_res.status_code == 200
    reset_body = reset_res.json()
    assert reset_body["has_override"] is False
    assert reset_body["user_persona_disclosure_mode"] is None
    assert reset_body["user_gm_tools_enabled"] is None


def test_admin_settings_save_reconciles_single_user_behavior_but_not_multi_user(
    api_env: tuple[TestClient, CantinaRepository, Path],
) -> None:
    client, repo, _media_dir = api_env
    admin_id = _make_single_user_admin(repo)
    sys_prov = repo.providers.create(
        name="System Ollama",
        type="ollama",
        scope="system",
        owner_id=None,
        color="cyan",
        is_enabled=True,
        base_url="http://127.0.0.1:11434",
        bearer_token=None,
        network_restricted=False,
    )
    settings.actor_profile = ModelProfile(provider_id=sys_prov.id, model="global-actor")
    settings.clerk_profile = ModelProfile(provider_id=sys_prov.id, model="global-clerk")
    settings.agent_dispatch_mode = "sequential"
    settings.chapter_max_tokens = 4096

    # Stale profile row shadowing dispatch and chapter_max_tokens, plus deliberate overrides.
    repo.save_user_model_settings(
        admin_id,
        UserModelSettingsPayload(
            agent_dispatch_mode="sequential",
            chapter_max_tokens=4096,
            working_memory_turns=22,
            gm_tools_enabled=True,
            persona_disclosure_mode="hybrid",
        ),
    )

    cfg = client.get("/api/settings").json()
    cfg["agent_dispatch_mode"] = "parallel"
    cfg["chapter_max_tokens"] = 16384
    save_res = client.put("/api/settings", json=cfg)
    assert save_res.status_code == 200

    assert get_effective_agent_dispatch_mode(admin_id) == "parallel"
    assert resolve_effective_models(admin_id).chapter_max_tokens == 16384
    after = repo.get_user_model_settings(admin_id)
    assert after is not None
    assert after.agent_dispatch_mode is None
    assert after.chapter_max_tokens is None
    assert after.working_memory_turns == 22
    assert after.gm_tools_enabled is True
    assert after.persona_disclosure_mode == "hybrid"

    # Multi-user mode: setting an admin password disables passwordless single-user reconciliation.
    pw_res = client.post(
        "/api/profile/password",
        json={
            "current_password": "",
            "new_password": "AdminSecurePassword99!",
            "confirm_blank_password": False,
        },
    )
    assert pw_res.status_code == 200
    assert repo.is_single_user_passwordless_mode() is False
    login_res = client.post(
        "/api/auth/login",
        json={"username": "local_admin", "password": "AdminSecurePassword99!"},
    )
    assert login_res.status_code == 200
    repo.save_user_model_settings(
        admin_id,
        UserModelSettingsPayload(
            agent_dispatch_mode="sequential",
            chapter_max_tokens=4096,
        ),
    )
    cfg2 = client.get("/api/settings").json()
    cfg2["agent_dispatch_mode"] = "sequential"
    cfg2["chapter_max_tokens"] = 8192
    assert client.put("/api/settings", json=cfg2).status_code == 200
    multi_after = repo.get_user_model_settings(admin_id)
    assert multi_after is not None
    assert multi_after.agent_dispatch_mode == "sequential"
    assert multi_after.chapter_max_tokens == 4096


def test_consolidate_single_user_overrides_clears_stale_admin_ui_behavior_when_settings_newer(
    api_env: tuple[TestClient, CantinaRepository, Path],
) -> None:
    _client, repo, _media_dir = api_env
    admin_id = _make_single_user_admin(repo)

    repo.save_user_model_settings(
        admin_id,
        UserModelSettingsPayload(
            agent_dispatch_mode="sequential",
            chapter_max_tokens=4096,
            working_memory_turns=12,  # redundant with default 12
            max_scene_flags=6,  # deliberate override while Admin stays at factory default 10
            gm_tools_enabled=True,
            persona_disclosure_mode="hybrid",
        ),
    )

    settings.agent_dispatch_mode = "parallel"
    settings.chapter_max_tokens = 16384
    settings_path = config.SETTINGS_FILE_PATH
    persist_settings(settings)
    future_ts = time.time() + 120
    os.utime(settings_path, (future_ts, future_ts))

    changed = consolidate_single_user_overrides(repo, settings, settings_path=settings_path)
    assert changed is True

    after = repo.get_user_model_settings(admin_id)
    assert after is not None
    assert after.agent_dispatch_mode is None
    assert after.chapter_max_tokens is None
    assert after.working_memory_turns is None
    assert after.max_scene_flags == 6
    assert after.gm_tools_enabled is True
    assert after.persona_disclosure_mode == "hybrid"

    assert consolidate_single_user_overrides(repo, settings, settings_path=settings_path) is False


def test_consolidate_single_user_overrides_preserves_newer_behavior_when_promoting_models(
    api_env: tuple[TestClient, CantinaRepository, Path],
) -> None:
    _client, repo, _media_dir = api_env
    admin_id = _make_single_user_admin(repo)
    sys_prov = repo.providers.create(
        name="System Ollama",
        type="ollama",
        scope="system",
        owner_id=None,
        color="cyan",
        is_enabled=True,
        base_url="http://127.0.0.1:11434",
        bearer_token=None,
        network_restricted=False,
    )

    # Admin settings file was written *earlier* with a customized working_memory_turns=20.
    settings.memory_config.working_memory_turns = 20
    settings_path = config.SETTINGS_FILE_PATH
    persist_settings(settings)
    past_ts = time.time() - 300
    os.utime(settings_path, (past_ts, past_ts))

    # User later saved both a model override and a deliberate working_memory_turns=18.
    repo.save_user_model_settings(
        admin_id,
        UserModelSettingsPayload(
            actor_profile=ModelProfile(provider_id=sys_prov.id, model="promoted-actor"),
            working_memory_turns=18,
        ),
    )

    changed = consolidate_single_user_overrides(repo, settings, settings_path=settings_path)
    assert changed is True
    assert settings.actor_profile.model == "promoted-actor"

    after = repo.get_user_model_settings(admin_id)
    assert after is not None
    assert after.actor_profile is None
    assert after.working_memory_turns == 18
