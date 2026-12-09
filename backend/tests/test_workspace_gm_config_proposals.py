"""Unit tests for Stage 2 workspace GM user & admin config proposals and appliers."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import MAX_ROUTING_RULES, AppSettings, ModelProfile, ModelRoutingConfig, ModelRoutingRule
from app.config import settings as global_settings
from app.db.repository import CantinaRepository
from app.engine.workspace_gm.config_proposals import (
    apply_config_proposal,
    build_config_proposal,
)
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalForbiddenError,
    ProposalValidationError,
)
from app.schemas.auth import UserModelSettingsPayload, UserProfile
from app.schemas.provider import ProviderModelInfo


def _make_repo(tmp_path: Path) -> CantinaRepository:
    db_path = str(tmp_path / "test_cfg_props.db")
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


def _make_eff(app_cfg: AppSettings) -> SimpleNamespace:
    return SimpleNamespace(
        actor=app_cfg.actor_profile,
        clerk=app_cfg.clerk_profile,
        chapter_actor_profile=app_cfg.chapter_actor_profile,
        clerk_mirrors_actor=app_cfg.clerk_mirrors_actor,
        working_memory_turns=app_cfg.memory_config.working_memory_turns,
        min_working_memory_turns=app_cfg.memory_config.min_working_memory_turns,
        lod_summary_chunks=app_cfg.memory_config.lod_summary_chunks,
        lod_importance_bonus=app_cfg.memory_config.lod_importance_bonus,
        zone2_budget_share_pct=app_cfg.memory_config.zone2_budget_share_pct,
        recall_budget_prose_tokens=app_cfg.memory_config.recall_budget_prose_tokens,
        recall_budget_cognition_tokens=app_cfg.memory_config.recall_budget_cognition_tokens,
        max_scene_flags=app_cfg.memory_config.max_scene_flags,
        chapter_max_tokens=app_cfg.chapter_max_tokens,
        chapter_context_size=app_cfg.chapter_context_size,
        chapter_temperature=app_cfg.chapter_temperature,
        gm_model_role=app_cfg.gm_model_role,
        gm_temperature=app_cfg.gm_temperature,
        gm_max_tokens=app_cfg.gm_max_tokens,
        gm_tools_enabled=app_cfg.gm_tools_enabled,
        model_routing=app_cfg.model_routing,
    )


def _restore_global_settings(snapshot: AppSettings) -> None:
    for fname in AppSettings.model_fields:
        if fname not in ("db_path", "media_dir"):
            setattr(global_settings, fname, getattr(snapshot, fname))


def test_rbac_and_hard_blocklist_rejection(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    player = _seed_user(repo, user_id="u_p", username="player", role="user")
    admin = _seed_user(repo, user_id="u_a", username="admin", role="admin")
    app_cfg = AppSettings()
    eff = _make_eff(app_cfg)

    for admin_sec in (
        "global_models",
        "gm_settings",
        "memory_config",
        "model_routing",
        "server_policies",
        "chloromancer_settings",
    ):
        with pytest.raises(ProposalForbiddenError):
            build_config_proposal(
                repo,
                player,
                section_id=admin_sec,
                summary="Try admin section",
                patches=[{"field": "gm_tools_enabled", "op": "set", "value": True, "rationale": "test"}],
                eff=eff,
                app_settings=app_cfg,
            )

    for blocked in (
        "db_path",
        "media_dir",
        "base_url",
        "api_key",
        "provider_credential_store",
        "embedding_profile",
        "active_theme_id",
        "active_prompt_preset_id",
        "username",
        "role",
        "actor_profile.base_url",
        "actor_profile.api_key",
    ):
        target_sec = "server_policies" if blocked in ("db_path", "media_dir", "provider_credential_store") else "global_models"
        if blocked in ("active_theme_id", "active_prompt_preset_id", "username", "role"):
            target_sec = "profile_preferences"
        with pytest.raises(ProposalValidationError):
            build_config_proposal(
                repo,
                admin,
                section_id=target_sec,
                summary="Try blocked field",
                patches=[{"field": blocked, "op": "set", "value": "x", "rationale": "test"}],
                eff=eff,
                app_settings=app_cfg,
            )


def test_user_subfield_edit_clones_effective_defaults_and_preserves_preset(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    player = _seed_user(repo, user_id="u_sub", username="sub", role="user")
    preset = repo.create_prompt_preset(owner_id=player.id, name="Narrative Preset")
    prov = repo.providers.create(
        name="Inherited Ollama",
        type="ollama",
        scope="system",
        owner_id=None,
        color="cyan",
        is_enabled=True,
        base_url="http://127.0.0.1:11434/v1",
        bearer_token=None,
        network_restricted=False,
    )
    repo.providers.record_probe(
        prov.id,
        models=[ProviderModelInfo(name="qwen2.5:14b-instruct")],
        error_code=None,
        probed_at="2026-12-09T12:00:00+00:00",
    )
    app_cfg = AppSettings(
        allow_user_model_overrides=True,
        actor_profile=ModelProfile(
            provider_id=prov.id,
            model="qwen2.5:14b-instruct",
            temperature=0.8,
            max_tokens=1200,
        ),
    )
    # Seed preset only with actor_profile=None so base-cloning from eff.actor is exercised.
    repo.save_user_model_settings(
        player.id,
        UserModelSettingsPayload(active_prompt_preset_id=preset.id),
    )
    eff = _make_eff(app_cfg)

    prop, _ = build_config_proposal(
        repo,
        player,
        section_id="user_model_settings",
        summary="Lower actor temperature slightly.",
        patches=[
            {
                "field": "actor_profile.temperature",
                "op": "set",
                "value": 0.45,
                "rationale": "More consistent prose",
            }
        ],
        eff=eff,
        app_settings=app_cfg,
    )
    assert prop.changes[0].before == pytest.approx(0.8)
    assert prop.changes[0].after == pytest.approx(0.45)

    _, target_id, _ = apply_config_proposal(
        repo,
        player,
        prop,
        selected_items=list(prop.changes),
        edited_values={},
        eff=eff,
        app_settings=app_cfg,
    )
    assert target_id == "user_model_settings"
    saved = repo.get_user_model_settings(player.id)
    assert saved is not None
    assert saved.active_prompt_preset_id == preset.id
    assert saved.actor_profile is not None
    assert saved.actor_profile.provider_id == prov.id
    assert saved.actor_profile.model == "qwen2.5:14b-instruct"
    assert saved.actor_profile.temperature == pytest.approx(0.45)

    # Second apply on stale prop fails with 409 because updated_at changed.
    with pytest.raises(ProposalConflictError):
        apply_config_proposal(
            repo,
            player,
            prop,
            selected_items=list(prop.changes),
            edited_values={},
            eff=eff,
            app_settings=app_cfg,
        )


def test_single_user_mode_and_user_override_revocation(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    # First seed single user so single_user_mode becomes active.
    single = _seed_user(repo, user_id="u_solo", username="solo", role="admin")
    assert repo.is_single_user_passwordless_mode() is True
    app_cfg = AppSettings(allow_user_model_overrides=True)
    eff = _make_eff(app_cfg)

    with pytest.raises(ProposalValidationError, match="global_models"):
        build_config_proposal(
            repo,
            single,
            section_id="user_model_settings",
            summary="Should redirect to global_models",
            patches=[{"field": "clerk_mirrors_actor", "op": "set", "value": True, "rationale": "test"}],
            eff=eff,
            app_settings=app_cfg,
        )

    # Multi-user mode + mid-flight override revocation:
    player = _seed_user(repo, user_id="u_two", username="two", role="user")
    assert repo.is_single_user_passwordless_mode() is False
    prop, _ = build_config_proposal(
        repo,
        player,
        section_id="user_model_settings",
        summary="Toggle mirror",
        patches=[{"field": "clerk_mirrors_actor", "op": "set", "value": True, "rationale": "test"}],
        eff=eff,
        app_settings=app_cfg,
    )
    revoked_cfg = AppSettings(allow_user_model_overrides=False, allow_user_providers=False)
    with pytest.raises(ProposalForbiddenError):
        apply_config_proposal(
            repo,
            player,
            prop,
            selected_items=list(prop.changes),
            edited_values={},
            eff=eff,
            app_settings=revoked_cfg,
        )


def test_byop_partial_apply_memory_window_and_admin_revision_0_to_1_conflict(tmp_path: Path) -> None:
    snapshot = global_settings.model_copy(deep=True)
    try:
        repo = _make_repo(tmp_path)
        _seed_user(repo, user_id="u_other", username="other", role="user")
        admin = _seed_user(repo, user_id="u_adm2", username="adm2", role="admin")

        prov = repo.providers.create(
            name="Admin Sys",
            type="ollama",
            scope="system",
            owner_id=None,
            color="cyan",
            is_enabled=True,
            base_url="http://127.0.0.1:11434/v1",
            bearer_token=None,
            network_restricted=False,
        )
        global_settings.settings_revision = 0
        global_settings.allow_user_model_overrides = False
        global_settings.allow_user_providers = False
        global_settings.actor_profile = ModelProfile(provider_id=prov.id, model="llama3.1:8b")
        global_settings.clerk_profile = ModelProfile(provider_id=prov.id, model="llama3.1:8b")
        global_settings.model_routing = ModelRoutingConfig()
        eff = _make_eff(global_settings)

        # Partial apply removing allow_user_model_overrides while keeping allow_user_providers=True fails 400.
        byop_prop, _ = build_config_proposal(
            repo,
            admin,
            section_id="server_policies",
            summary="Enable BYOP and overrides.",
            patches=[
                {"field": "allow_user_model_overrides", "op": "set", "value": True, "rationale": "Required"},
                {"field": "allow_user_providers", "op": "set", "value": True, "rationale": "BYOP"},
            ],
            eff=eff,
            app_settings=global_settings,
        )
        with pytest.raises(ProposalValidationError, match="allow_user_model_overrides"):
            apply_config_proposal(
                repo,
                admin,
                byop_prop,
                selected_items=[byop_prop.changes[1]],
                edited_values={},
                eff=eff,
                app_settings=global_settings,
            )

        # Memory window invariant: partial apply raising min_working_memory_turns above working_memory_turns fails 400.
        mem_prop, _ = build_config_proposal(
            repo,
            admin,
            section_id="memory_config",
            summary="Increase both windows",
            patches=[
                {"field": "working_memory_turns", "op": "set", "value": 24, "rationale": "Longer window"},
                {"field": "min_working_memory_turns", "op": "set", "value": 20, "rationale": "Higher floor"},
            ],
            eff=eff,
            app_settings=global_settings,
        )
        with pytest.raises(ProposalValidationError, match="Minimum working memory turns"):
            apply_config_proposal(
                repo,
                admin,
                mem_prop,
                selected_items=[mem_prop.changes[1]],
                edited_values={},
                eff=eff,
                app_settings=global_settings,
            )

        # Stage gm_settings at settings_revision == 0, then bump settings_revision to 1 via another apply -> 409!
        persisted: list[AppSettings] = []
        gm_prop_a, _ = build_config_proposal(
            repo,
            admin,
            section_id="gm_settings",
            summary="Enable GM tools",
            patches=[{"field": "gm_tools_enabled", "op": "set", "value": True, "rationale": "Enable tools"}],
            eff=eff,
            app_settings=global_settings,
        )
        gm_prop_b, _ = build_config_proposal(
            repo,
            admin,
            section_id="gm_settings",
            summary="Use clerk for GM",
            patches=[{"field": "gm_model_role", "op": "set", "value": "clerk", "rationale": "Faster"}],
            eff=eff,
            app_settings=global_settings,
        )
        assert gm_prop_a.base_version == 0
        assert gm_prop_b.base_version == 0

        apply_config_proposal(
            repo,
            admin,
            gm_prop_a,
            selected_items=list(gm_prop_a.changes),
            edited_values={},
            eff=eff,
            app_settings=global_settings,
            persist_fn=persisted.append,
        )
        assert global_settings.settings_revision == 1
        assert global_settings.gm_tools_enabled is True
        assert persisted and persisted[-1].gm_tools_enabled is True

        # Second proposal still carries base_version=0 and must be rejected with 409 (no 0 wildcard bypass).
        with pytest.raises(ProposalConflictError):
            apply_config_proposal(
                repo,
                admin,
                gm_prop_b,
                selected_items=list(gm_prop_b.changes),
                edited_values={},
                eff=eff,
                app_settings=global_settings,
                persist_fn=persisted.append,
            )
    finally:
        _restore_global_settings(snapshot)


def test_routing_partial_merge_max_rules_chloromancer_and_byop_user_invariants(tmp_path: Path) -> None:
    snapshot = global_settings.model_copy(deep=True)
    try:
        repo = _make_repo(tmp_path)
        player = _seed_user(repo, user_id="u_route_p", username="routeplayer", role="user")
        admin = _seed_user(repo, user_id="u_route_a", username="routeadmin", role="admin")

        sys_prov = repo.providers.create(
            name="Sys Ollama",
            type="ollama",
            scope="system",
            owner_id=None,
            color="cyan",
            is_enabled=True,
            base_url="http://127.0.0.1:11434/v1",
            bearer_token=None,
            network_restricted=False,
        )
        user_prov = repo.providers.create(
            name="Player BYOP",
            type="openai_compat",
            scope="user",
            owner_id=player.id,
            color="amber",
            is_enabled=True,
            base_url="https://user-byop.example/v1",
            bearer_token="sk-user-byop",
            network_restricted=False,
        )
        repo.providers.record_probe(
            sys_prov.id,
            models=[ProviderModelInfo(name="llama3.1:8b"), ProviderModelInfo(name="qwen2.5:14b")],
            error_code=None,
            probed_at="2026-12-09T12:00:00+00:00",
        )
        repo.providers.record_probe(
            user_prov.id,
            models=[ProviderModelInfo(name="byop-pro")],
            error_code=None,
            probed_at="2026-12-09T12:00:00+00:00",
        )

        existing_rule = ModelRoutingRule(
            id="rule_existing",
            name="Combat Beat",
            enabled=True,
            condition="High-stakes combat",
            actor_profile=ModelProfile(provider_id=sys_prov.id, model="llama3.1:8b", temperature=0.8),
        )
        global_settings.settings_revision = 0
        global_settings.allow_user_model_overrides = True
        global_settings.allow_user_providers = True
        global_settings.actor_profile = ModelProfile(provider_id=sys_prov.id, model="llama3.1:8b")
        global_settings.clerk_profile = ModelProfile(provider_id=sys_prov.id, model="llama3.1:8b")
        global_settings.model_routing = ModelRoutingConfig(
            enabled=True,
            fallback_rule_id="rule_existing",
            rules=[existing_rule],
        )
        eff = _make_eff(global_settings)

        # 1) Reject routing add_item missing actor_profile, missing provider_id, or smuggling base_url
        for bad_rule in (
            {"name": "No Actor", "condition": "Always"},
            {"name": "No Prov", "condition": "Always", "actor_profile": {"model": "llama3.1:8b"}},
            {
                "name": "Smuggle URL",
                "condition": "Always",
                "actor_profile": {"provider_id": sys_prov.id, "model": "llama3.1:8b", "base_url": "http://evil.invalid"},
            },
        ):
            with pytest.raises(ProposalValidationError):
                build_config_proposal(
                    repo,
                    admin,
                    section_id="model_routing",
                    summary="Bad rule",
                    patches=[{"field": "model_routing.rules", "op": "add_item", "value": bad_rule, "rationale": "x"}],
                    eff=eff,
                    app_settings=global_settings,
                )

        # 2) Valid routing update_item partial merge preserves provider_id & model; clear fallback_rule_id with ""
        persisted: list[AppSettings] = []
        r_prop, _ = build_config_proposal(
            repo,
            admin,
            section_id="model_routing",
            summary="Tune combat rule temperature and clear fallback rule.",
            patches=[
                {
                    "field": "model_routing.rules",
                    "op": "update_item",
                    "target_id": "rule_existing",
                    "value": {"actor_profile": {"temperature": 0.45}},
                    "rationale": "Steadier combat narration",
                },
                {
                    "field": "model_routing.fallback_rule_id",
                    "op": "set",
                    "value": "",
                    "rationale": "Clear default fallback rule",
                },
                {
                    "field": "model_routing.rules",
                    "op": "add_item",
                    "value": {
                        "name": "Mystery Scene",
                        "condition": "Investigation clue discovery",
                        "actor_profile": {"provider_id": sys_prov.id, "model": "qwen2.5:14b"},
                    },
                    "rationale": "Smarter deduction",
                },
            ],
            eff=eff,
            app_settings=global_settings,
        )
        upd_chg = next(c for c in r_prop.changes if c.op == "update_item")
        assert upd_chg.after["actor_profile"]["provider_id"] == sys_prov.id
        assert upd_chg.after["actor_profile"]["model"] == "llama3.1:8b"
        assert upd_chg.after["actor_profile"]["temperature"] == pytest.approx(0.45)

        apply_config_proposal(
            repo,
            admin,
            r_prop,
            selected_items=list(r_prop.changes),
            edited_values={},
            eff=eff,
            app_settings=global_settings,
            persist_fn=persisted.append,
        )
        assert global_settings.model_routing.fallback_rule_id is None
        assert len(global_settings.model_routing.rules) == 2

        # 3) remove_item and MAX_ROUTING_RULES build-time enforcement
        rem_prop, _ = build_config_proposal(
            repo,
            admin,
            section_id="model_routing",
            summary="Remove combat rule",
            patches=[
                {
                    "field": "model_routing.rules",
                    "op": "remove_item",
                    "target_id": "rule_existing",
                    "rationale": "No longer needed",
                }
            ],
            eff=eff,
            app_settings=global_settings,
        )
        apply_config_proposal(
            repo,
            admin,
            rem_prop,
            selected_items=list(rem_prop.changes),
            edited_values={},
            eff=eff,
            app_settings=global_settings,
            persist_fn=persisted.append,
        )
        assert len(global_settings.model_routing.rules) == 1

        max_patches = [
            {
                "field": "model_routing.rules",
                "op": "add_item",
                "value": {
                    "name": f"Extra {i}",
                    "condition": f"Cond {i}",
                    "actor_profile": {"provider_id": sys_prov.id, "model": "llama3.1:8b"},
                },
                "rationale": "fill",
            }
            for i in range(MAX_ROUTING_RULES)
        ]
        with pytest.raises(ProposalValidationError, match="cannot exceed"):
            build_config_proposal(
                repo,
                admin,
                section_id="model_routing",
                summary="Exceed max rules",
                patches=max_patches,
                eff=eff,
                app_settings=global_settings,
            )

        # 4) chloromancer_settings interval=30 and nullable inactive_user_purge_days set/clear
        ch_prop, _ = build_config_proposal(
            repo,
            admin,
            section_id="chloromancer_settings",
            summary="Set interval 30m and purge days 60",
            patches=[
                {"field": "chloromancer_interval_minutes", "op": "set", "value": 30, "rationale": "Frequent"},
                {"field": "inactive_user_purge_days", "op": "set", "value": 60, "rationale": "Prune inactive"},
            ],
            eff=eff,
            app_settings=global_settings,
        )
        apply_config_proposal(
            repo,
            admin,
            ch_prop,
            selected_items=list(ch_prop.changes),
            edited_values={},
            eff=eff,
            app_settings=global_settings,
            persist_fn=persisted.append,
        )
        assert global_settings.chloromancer_interval_minutes == 30
        assert global_settings.inactive_user_purge_days == 60

        ch_clear, _ = build_config_proposal(
            repo,
            admin,
            section_id="chloromancer_settings",
            summary="Disable purge days",
            patches=[
                {"field": "inactive_user_purge_days", "op": "set", "value": None, "rationale": "Keep forever"},
            ],
            eff=eff,
            app_settings=global_settings,
        )
        apply_config_proposal(
            repo,
            admin,
            ch_clear,
            selected_items=list(ch_clear.changes),
            edited_values={},
            eff=eff,
            app_settings=global_settings,
            persist_fn=persisted.append,
        )
        assert global_settings.inactive_user_purge_days is None

        # 5) BYOP scope="user" provider selection and min_working_memory_turns invariant in user_model_settings
        byop_user_prop, _ = build_config_proposal(
            repo,
            player,
            section_id="user_model_settings",
            summary="Use personal BYOP provider",
            patches=[
                {
                    "field": "actor_profile.provider_model",
                    "op": "set",
                    "value": {"provider_id": user_prov.id, "model": "byop-pro"},
                    "rationale": "Personal endpoint",
                }
            ],
            eff=eff,
            app_settings=global_settings,
        )
        apply_config_proposal(
            repo,
            player,
            byop_user_prop,
            selected_items=list(byop_user_prop.changes),
            edited_values={},
            eff=eff,
            app_settings=global_settings,
        )
        saved_player = repo.get_user_model_settings(player.id)
        assert saved_player is not None and saved_player.actor_profile is not None
        assert saved_player.actor_profile.provider_id == user_prov.id
        assert saved_player.actor_profile.model == "byop-pro"

        with pytest.raises(ProposalValidationError, match="Minimum working memory turns"):
            build_config_proposal(
                repo,
                player,
                section_id="user_model_settings",
                summary="Invalid min window",
                patches=[
                    {"field": "min_working_memory_turns", "op": "set", "value": 30, "rationale": "Too high"}
                ],
                eff=eff,
                app_settings=global_settings,
            )
    finally:
        _restore_global_settings(snapshot)
