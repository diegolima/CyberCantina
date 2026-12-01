"""Tests for single-user local mode consolidation and legacy delegate_cognition_to_clerk removal."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import AppSettings, ModelProfile, ModelRoutingConfig, ModelRoutingRule, settings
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
