"""Tests for Model Routing Diagnostics (AC-1..AC-3) & Chapter Model Override (AC-5..AC-7)."""

from __future__ import annotations

from collections.abc import Callable
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient

from app.config import ModelProfile, ModelRoutingConfig, ModelRoutingRule, settings
from app.db.migrations import MigrationContext, apply_pending_migrations, discover_migrations
from app.db.repository import CantinaRepository
from app.dependencies import resolve_chapter_profile, resolve_effective_models
from app.engine.chapter_routing import (
    build_chapter_default_execution,
    resolve_chapter_routing_sync,
)
from app.engine.model_router import (
    build_classification_snapshots,
    finalize_classification_or_sticky,
    resolve_fallback_rule,
)
from app.providers.references import find_references
from app.providers.seeder import consolidate_single_user_overrides
from app.providers.settings_service import apply_settings
from app.schemas.auth import UserModelSettingsPayload
from app.schemas.persona import PersonaCreatePayload
from app.schemas.routing import (
    RuleClassificationScore,
    RuleClassificationSnapshot,
    TurnRoutingDecision,
)
from app.schemas.turn import PreTurnAnalysis
from app.schemas.character import CognitionBlock
from app.services.zcc_campaign_io import extract_campaign_export_bundle, ingest_campaigns_atomic
from tests.factories import seed_character, seed_user, seed_world


def _profile(
    model: str = "primary-actor-12b",
    *,
    provider_id: str | None = None,
    context_size: int | None = 16384,
) -> ModelProfile:
    return ModelProfile(
        provider_id=provider_id,
        model=model,
        temperature=0.75,
        max_tokens=1024,
        keep_alive_minutes=30,
        context_size=context_size,
        timeout_seconds=60,
    )


def _rule(
    rule_id: str,
    name: str,
    *,
    model: str = "routed-24b",
    threshold: float = 0.7,
    cooldown: int = 2,
    keywords: list[str] | None = None,
    enabled: bool = True,
    strict: bool = False,
) -> ModelRoutingRule:
    return ModelRoutingRule(
        id=rule_id,
        name=name,
        enabled=enabled,
        condition=f"Detect {name}",
        confidence_threshold=threshold,
        fast_trigger_keywords=keywords or [],
        actor_profile=_profile(model),
        scope="actor_only",
        cooldown_turns=cooldown,
        strict_no_primary_fallback=strict,
    )


# ---------------------------------------------------------------------------
# AC-1 & AC-2: Snapshots, Sticky Preemption, and Fallback Preservation
# ---------------------------------------------------------------------------


def test_classification_snapshots_synthesize_zeros_filter_unknowns_and_sticky_preemption() -> None:
    r_mature = _rule("r_mature", "Mature / Intimate", model="spicy-24b", threshold=0.7, strict=True)
    r_gritty = _rule("r_gritty", "Gritty Violence", model="gritty-12b", threshold=0.75)
    r_off = _rule("r_off", "Disabled Rule", model="off-12b", enabled=False)
    cfg = ModelRoutingConfig(enabled=True, rules=[r_mature, r_gritty, r_off])

    # Unknown rule id ignored; omitted active rule r_gritty synthesized at 0.0
    snaps = build_classification_snapshots(
        cfg.rules,
        [
            RuleClassificationScore(rule_id="r_mature", confidence=0.88, reason="Warm embrace."),
            RuleClassificationScore(rule_id="nonexistent_id", confidence=0.99, reason="Bogus."),
        ],
    )
    assert [s.rule_id for s in snaps] == ["r_mature", "r_gritty"]
    assert snaps[0].passed is True
    assert snaps[0].strict is True
    assert snaps[0].threshold == 0.7
    assert snaps[1].confidence == 0.0
    assert snaps[1].passed is False

    # Sticky preemption: r_mature is active strict sticky (cooldown=2),
    # while r_gritty (non-strict) passes threshold -> sticky blocks preemption
    parent_sticky = TurnRoutingDecision(
        source="classifier_phase1",
        rule_id="r_mature",
        rule_name="Mature / Intimate",
        scope="actor_only",
        confidence=0.91,
        reason="Active sticky",
        sticky_cooldown_remaining=2,
        actor_model="spicy-24b",
    )
    res_preempt = finalize_classification_or_sticky(
        routing_config=cfg,
        scores=[
            RuleClassificationScore(rule_id="r_mature", confidence=0.2, reason="Cool down."),
            RuleClassificationScore(rule_id="r_gritty", confidence=0.84, reason="Blade drawn."),
        ],
        classification_source="classifier_phase1",
        default_actor=_profile("primary-actor"),
        default_clerk=_profile("primary-clerk"),
        parent_routing=parent_sticky,
        location_changed=False,
        release_sticky_route=False,
        classifier_mode="phase1_piggyback",
        classifier_model="gemma3:12b",
        classifier_latency_ms=145,
    )
    assert res_preempt.decision.source == "sticky_cooldown"
    assert res_preempt.decision.rule_id == "r_mature"
    assert res_preempt.decision.sticky_preemption_blocked_rule_name == "Gritty Violence"
    assert res_preempt.decision.classifier_mode == "phase1_piggyback"
    assert res_preempt.decision.classifier_model == "gemma3:12b"
    assert res_preempt.decision.classifier_latency_ms == 145
    assert [s.rule_id for s in res_preempt.decision.classification_scores] == [
        "r_mature",
        "r_gritty",
    ]


def test_resolve_fallback_rule_preserves_prior_classification_diagnostics() -> None:
    r_main = _rule("r_main", "Main", model="actor-a")
    r_fb = _rule("r_fb", "Uncensored Fallback", model="actor-fb")
    cfg = ModelRoutingConfig(enabled=True, fallback_rule_id="r_fb", rules=[r_main, r_fb])
    prior = TurnRoutingDecision(
        source="classifier_standalone",
        rule_id="r_main",
        rule_name="Main",
        scope="actor_only",
        confidence=0.81,
        reason="Matched",
        actor_model="actor-a",
        classifier_mode="standalone",
        classifier_model="classifier-8b",
        classifier_latency_ms=210,
        sticky_preemption_blocked_rule_name="Other Rule",
        classification_scores=[
            RuleClassificationSnapshot(
                rule_id="r_main",
                rule_name="Main",
                confidence=0.81,
                threshold=0.7,
                strict=False,
                passed=True,
                reason="Matched",
            )
        ],
    )
    fb_exec = resolve_fallback_rule(
        cfg,
        default_actor=_profile("primary-actor"),
        default_clerk=_profile("primary-clerk"),
        fallback_reason="Refused by safety filter.",
        prior_decision=prior,
    )
    assert fb_exec is not None
    assert fb_exec.decision.source == "reactive_fallback"
    assert fb_exec.decision.fallback_triggered is True
    assert fb_exec.decision.classifier_mode == "standalone"
    assert fb_exec.decision.classifier_model == "classifier-8b"
    assert fb_exec.decision.classifier_latency_ms == 210
    assert fb_exec.decision.sticky_preemption_blocked_rule_name == "Other Rule"
    assert len(fb_exec.decision.classification_scores) == 1


# ---------------------------------------------------------------------------
# AC-3: .zcc Export Privacy Scrubbing & Legacy Compatibility
# ---------------------------------------------------------------------------


def test_zcc_export_scrubs_classification_diagnostics_and_import_accepts_legacy(
    empty_repo: CantinaRepository,
) -> None:
    repo = empty_repo
    owner = seed_user(repo, username="zcc_diag_owner")
    world = seed_world(repo, owner_id=owner.id)
    char = seed_character(repo, owner_id=owner.id, world_id=world.id)
    persona = repo.create_persona(
        PersonaCreatePayload(
            name="ScrubHero",
            pronouns="they/them",
            tagline="Tester",
            persona_bio="",
            tags=[],
        ),
        owner_id=owner.id,
    )
    camp = repo.create_campaign(
        name="PrivacyCamp",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        opening_prose="*Opening*",
        owner_id=owner.id,
    )
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=owner.id)
    root = bundle.active_branch_turns[0]
    routing = TurnRoutingDecision(
        source="classifier_phase1",
        rule_id="rule_x",
        rule_name="Mature",
        scope="actor_only",
        confidence=0.92,
        reason="Sensitive prompt snippet",
        sticky_cooldown_remaining=2,
        actor_model="spicy-24b",
        classifier_mode="phase1_piggyback",
        classifier_model="private-classifier:12b",
        classifier_latency_ms=312,
        sticky_preemption_blocked_rule_name="Blocked Rule",
        classification_scores=[
            RuleClassificationSnapshot(
                rule_id="rule_x",
                rule_name="Mature",
                confidence=0.92,
                threshold=0.7,
                strict=False,
                passed=True,
                reason="Private classification detail",
            )
        ],
    )
    repo.save_turn_node(
        turn_id="turn_scrub",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        actor_id=char.id,
        user_message="Hello.",
        raw_prose="Hi.",
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(active_speaker_id=char.id),
        recalled_items=[],
        world_snapshot=root.world_snapshot,
        character_state=root.character_state,
        routing=routing,
    )

    exported = extract_campaign_export_bundle(repo, camp.id, owner.id)
    exported_turn = next(t for t in exported.campaign_payload["turns"] if t["id"] == "turn_scrub")
    raw_json = json.loads(exported_turn["routing_json"])
    assert raw_json["classification_scores"] == []
    assert raw_json["classifier_mode"] is None
    assert raw_json["classifier_model"] is None
    assert raw_json["classifier_latency_ms"] is None
    assert raw_json["sticky_preemption_blocked_rule_name"] is None
    assert raw_json["actor_model"] == "spicy-24b"

    # Tampered untrusted .zcc payload also gets scrubbed on ingest
    tampered_turn = dict(exported_turn)
    raw_json["classifier_model"] = "leaked-on-import"
    raw_json["sticky_preemption_blocked_rule_name"] = "Leaked"
    tampered_turn["routing_json"] = json.dumps(raw_json)
    tampered_payload = {
        **exported.campaign_payload,
        "turns": [tampered_turn if t["id"] == "turn_scrub" else t for t in exported.campaign_payload["turns"]],
    }
    id_map = {
        world.id: world.id,
        char.id: char.id,
        persona.id: persona.id,
        **{loc.id: loc.id for loc in world.locations},
    }
    imported_names, errs = ingest_campaigns_atomic(
        repo,
        campaigns_data=[tampered_payload],
        user_id=owner.id,
        id_remap=id_map,
        import_as_standalone=False,
        campaign_private_world_ids=set(),
        campaign_private_char_ids=set(),
    )
    assert errs == []
    assert len(imported_names) == 1
    imp_bundle = repo.get_campaign_state_bundle(id_map[camp.id], owner_id=owner.id)
    imp_turn = next(t for t in imp_bundle.active_branch_turns if t.depth_index == 1)
    assert imp_turn.routing is not None
    assert imp_turn.routing.classifier_model is None
    assert imp_turn.routing.sticky_preemption_blocked_rule_name is None
    assert imp_turn.routing.classification_scores == []


# ---------------------------------------------------------------------------
# AC-5 & AC-6: Migration, Lifecycle, Overrides, Redaction, Fallback, Ceiling
# ---------------------------------------------------------------------------


def test_migration_0002_idempotent_and_chapter_settings_persistence(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        """
        CREATE TABLE user_model_settings (
            user_id TEXT PRIMARY KEY,
            actor_profile_json TEXT NULL,
            clerk_profile_json TEXT NULL,
            working_memory_turns INTEGER NULL,
            updated_at TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.commit()
    conn.close()

    migs = [m for m in discover_migrations() if m.version == "0002_chapter_actor_profile"]
    assert len(migs) == 1
    conn2 = sqlite3.connect(str(db_file))
    conn2.row_factory = sqlite3.Row
    try:
        ctx = MigrationContext(conn=conn2, media_dir=tmp_path)
        applied_first = apply_pending_migrations(ctx, migrations=migs)
        assert applied_first == ["0002_chapter_actor_profile"]
        cols = {str(r["name"]) for r in conn2.execute("PRAGMA table_info(user_model_settings)").fetchall()}
        assert "chapter_actor_profile_json" in cols
        # Second run is a no-op
        assert apply_pending_migrations(ctx, migrations=migs) == []
    finally:
        conn2.close()


def test_chapter_actor_settings_references_promotion_and_api_lifecycle(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: Any,
) -> None:
    client, repo, _ = api_env
    admin_h, admin_id, _ = api_user_factory("chap_admin", role="admin")
    user_h, user_id, _ = api_user_factory("chap_user", role="user")

    p_resp = client.post(
        "/api/providers",
        headers=admin_h,
        json={
            "name": "NovelSys",
            "type": "ollama",
            "scope": "system",
            "color": "cyan",
            "is_enabled": True,
            "settings": {"base_url": "http://127.0.0.1:11434"},
        },
    )
    assert p_resp.status_code == 201
    sys_pid = p_resp.json()["id"]

    # apply_settings persists chapter_actor_profile + all chapter behavior tuning fields
    updated = settings.model_copy(
        update={
            "actor_profile": _profile("sys-actor", provider_id=sys_pid),
            "clerk_profile": _profile("sys-clerk", provider_id=sys_pid),
            "chapter_actor_profile": _profile("sys-novelist", provider_id=sys_pid, context_size=None),
            "chapter_max_tokens": 6144,
            "chapter_context_size": 32768,
            "chapter_temperature": 0.65,
            "allow_user_model_overrides": True,
        }
    )
    apply_settings(updated, store=repo.providers, persist=lambda _s: None)
    assert settings.chapter_actor_profile is not None
    assert settings.chapter_actor_profile.model == "sys-novelist"
    assert settings.chapter_max_tokens == 6144
    assert settings.chapter_context_size == 32768
    assert settings.chapter_temperature == 0.65

    # Provider delete-guard references include chapter_actor
    refs = find_references(sys_pid, repo.providers, settings)
    assert any(r.kind == "system_role" and r.role == "chapter_actor" for r in refs)

    # Multi-user GET /api/profile/models exposes redacted base_url and effective chapter profile
    monkeypatch.setattr(settings, "allow_user_model_overrides", False)
    r_forbidden = client.put(
        "/api/profile/models",
        headers=user_h,
        json={"chapter_actor_profile": {"provider_id": sys_pid, "model": "user-novel"}},
    )
    assert r_forbidden.status_code == 403

    monkeypatch.setattr(settings, "allow_user_model_overrides", True)
    # SSRF / raw endpoint rejected when overrides set; preserve_none_context keeps context_size=None
    r_save = client.put(
        "/api/profile/models",
        headers=user_h,
        json={
            "chapter_actor_profile": {
                "provider_id": sys_pid,
                "model": "user-novelist-24b",
                "base_url": "http://169.254.169.254",
                "context_size": None,
            }
        },
    )
    assert r_save.status_code == 200
    body = r_save.json()
    assert body["user_chapter_actor_profile"]["model"] == "user-novelist-24b"
    assert body["user_chapter_actor_profile"]["base_url"] == ""
    assert body["user_chapter_actor_profile"]["context_size"] is None
    assert body["effective_chapter_actor_profile"]["model"] == "user-novelist-24b"

    # Unavailable user provider -> graceful fallback + EffectiveWarning(role="chapter_actor")
    r_missing = client.get("/api/profile/models", headers=user_h)
    assert r_missing.status_code == 200
    saved_row = repo.get_user_model_settings(user_id)
    assert saved_row is not None and saved_row.chapter_actor_profile is not None
    repo.save_user_model_settings(
        user_id,
        saved_row.model_copy(
            update={"chapter_actor_profile": _profile("gone-model", provider_id="deleted-prov-id")}
        ),
    )
    eff = resolve_effective_models(user_id)
    assert eff.chapter_actor_profile is not None
    assert eff.chapter_actor_profile.model == "sys-novelist"
    assert any(w.role == "chapter_actor" for w in eff.warnings)

    # Clear user override with null
    r_clear = client.put(
        "/api/profile/models",
        headers=user_h,
        json={"chapter_actor_profile": None},
    )
    assert r_clear.status_code == 200
    assert r_clear.json()["user_chapter_actor_profile"] is None

    # Probed context ceiling honored when chapter_context_size is None
    monkeypatch.setattr(settings, "chapter_context_size", None)
    eff_clean = resolve_effective_models(admin_id)
    chap_profile = resolve_chapter_profile(
        eff_clean,
        actor_override=_profile("sys-novelist", provider_id=sys_pid, context_size=None),
        probed_context_size=65536,
    )
    assert chap_profile.model == "sys-novelist"
    assert chap_profile.context_size == 65536

    # Explicit chapter_context_size beats probed ceiling
    monkeypatch.setattr(settings, "chapter_context_size", 24576)
    eff_explicit = resolve_effective_models(admin_id)
    chap_explicit = resolve_chapter_profile(
        eff_explicit,
        actor_override=_profile("sys-novelist", provider_id=sys_pid, context_size=None),
        probed_context_size=65536,
    )
    assert chap_explicit.context_size == 24576

    # Single-user consolidation promotes user chapter_actor_profile into AppSettings
    repo.save_user_model_settings(
        admin_id,
        UserModelSettingsPayload(
            chapter_actor_profile=_profile("promoted-novelist", provider_id=sys_pid),
        ),
    )
    monkeypatch.setattr(settings, "chapter_actor_profile", None)
    monkeypatch.setattr(repo, "is_single_user_passwordless_mode", lambda: True)
    monkeypatch.setattr(repo, "get_passwordless_admin", lambda: SimpleNamespace(id=admin_id))
    assert consolidate_single_user_overrides(repo, settings, settings_path=None) is True
    assert settings.chapter_actor_profile is not None
    assert settings.chapter_actor_profile.model == "promoted-novelist"


# ---------------------------------------------------------------------------
# AC-7: Chapter Routing Precedence (Content Rules Outrank Chapter Default)
# ---------------------------------------------------------------------------


def test_chapter_routing_precedence_hierarchy() -> None:
    primary = _profile("primary-12b")
    clerk = _profile("clerk-8b")
    chap_def = _profile("novelist-24b")
    r_mature = _rule("r_mature", "Mature", model="spicy-24b", keywords=["intimate"])
    cfg_on = ModelRoutingConfig(enabled=True, rules=[r_mature])
    cfg_off = ModelRoutingConfig(enabled=False, rules=[r_mature])

    # 1. Explicit primary beats chapter_default and routing rules
    ex_primary, defer = resolve_chapter_routing_sync(
        routing_config=cfg_on,
        turns=[],
        default_actor=primary,
        default_clerk=clerk,
        chapter_default_actor=chap_def,
        routing_mode="primary",
    )
    assert not defer
    assert ex_primary.actor_profile.model == "primary-12b"
    assert ex_primary.decision.source == "turn_override"

    # 2. Explicit chapter_default beats content routing rules
    ex_cd, _ = resolve_chapter_routing_sync(
        routing_config=cfg_on,
        turns=[],
        default_actor=primary,
        default_clerk=clerk,
        chapter_default_actor=chap_def,
        routing_mode="chapter_default",
    )
    assert ex_cd.actor_profile.model == "novelist-24b"
    assert ex_cd.decision.source == "turn_override"

    # 3. Routing off + auto -> uses chapter_default baseline
    ex_off_cd, defer_off = resolve_chapter_routing_sync(
        routing_config=cfg_off,
        turns=[],
        default_actor=primary,
        default_clerk=clerk,
        chapter_default_actor=chap_def,
        routing_mode="auto",
    )
    assert not defer_off
    assert ex_off_cd.actor_profile.model == "novelist-24b"
    assert ex_off_cd.decision.source == "chapter_default"

    # 4. Auto + matching content rule (fast-trigger) outranks chapter_default
    ex_rule, defer_rule = resolve_chapter_routing_sync(
        routing_config=cfg_on,
        turns=[],
        default_actor=primary,
        default_clerk=clerk,
        chapter_default_actor=chap_def,
        routing_mode="auto",
        steering_note="An intimate evening by the harbor.",
    )
    assert not defer_rule
    assert ex_rule.actor_profile.model == "spicy-24b"
    assert ex_rule.decision.source == "fast_trigger"

    # 5. Auto + no fast-trigger defers to LLM classification; if LLM misses, falls back to chapter_default
    ex_defer, needs_llm = resolve_chapter_routing_sync(
        routing_config=cfg_on,
        turns=[],
        default_actor=primary,
        default_clerk=clerk,
        chapter_default_actor=chap_def,
        routing_mode="auto",
        steering_note="Quiet walk across the plaza.",
    )
    assert needs_llm is True
    assert ex_defer.actor_profile.model == "novelist-24b"

    # 6. Post-LLM miss builds chapter_default while preserving classifier scores/meta
    ex_post_miss = build_chapter_default_execution(
        chap_def,
        primary,
        clerk,
        reason="No situational routing rule matched chapter; using Chapter Novelization model.",
        classification_scores=[
            RuleClassificationSnapshot(
                rule_id="r_mature",
                rule_name="Mature",
                confidence=0.12,
                threshold=0.7,
                strict=False,
                passed=False,
                reason="Walk only.",
            )
        ],
        classifier_mode="standalone",
        classifier_model="gemma3:12b",
        classifier_latency_ms=88,
    )
    assert ex_post_miss.decision.source == "chapter_default"
    assert ex_post_miss.decision.classifier_mode == "standalone"
    assert ex_post_miss.decision.classifier_model == "gemma3:12b"
    assert len(ex_post_miss.decision.classification_scores) == 1

    # 7. Auto + routing off + no chapter_default -> primary actor
    ex_pri_fallback, _ = resolve_chapter_routing_sync(
        routing_config=cfg_off,
        turns=[],
        default_actor=primary,
        default_clerk=clerk,
        chapter_default_actor=None,
        routing_mode="auto",
    )
    assert ex_pri_fallback.actor_profile.model == "primary-12b"
    assert ex_pri_fallback.decision.source == "primary"
