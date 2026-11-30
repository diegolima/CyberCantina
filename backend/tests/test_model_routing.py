"""Comprehensive unit, API, streaming, security, chapter, and .zcc tests for Situational Model Routing."""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import ModelProfile, ModelRoutingConfig, ModelRoutingRule, settings
from app.db.provider_store import ProviderStore
from app.db.repository import CantinaRepository
from app.engine.chapter_novelizer import stream_chapter_novelization
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.model_router import (
    StrictRoutingUnavailableError,
    classify_routing_standalone,
    finalize_classification_or_sticky,
    match_fast_trigger,
    resolve_chapter_routing_sync,
    resolve_fallback_rule,
    resolve_rule_profiles,
)
from app.engine.phase1_pre import run_phase1_pre_analysis
from app.engine.phase4_prose import stream_phase4_prose
from app.engine.telemetry import active_telemetry_label, active_telemetry_phase
from app.prompts import FACTORY_DEFAULT_PROMPTS
from app.providers.local_relay import relay_tab_context, relay_user_context
from app.providers.settings_service import apply_settings
from app.routers import campaigns as campaigns_facade
from app.routers.campaign_routes import turn_streaming
from app.schemas.chapter import ChapterMetadataLLMOutput
from app.schemas.character import CharacterStateSnapshot, CognitionBlock
from app.schemas.persona import PersonaCreatePayload
from app.schemas.routing import (
    STARTER_ROUTING_TEMPLATES,
    RoutingClassificationLLMOutput,
    RuleClassificationScore,
    TurnRoutingDecision,
)
from app.schemas.turn import (
    PreTurnAnalysis,
    PreTurnLLMOutput,
    PreTurnWithRoutingLLMOutput,
)
from app.services.zcc_campaign_io import extract_campaign_export_bundle, ingest_campaigns_atomic
from tests.factories import seed_campaign, seed_character, seed_user, seed_world


def _parse_sse_events(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.split("\n\n"):
        if not block.strip():
            continue
        ev_name = "message"
        data_str = ""
        for line in block.split("\n"):
            if line.startswith("event:"):
                ev_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_str += line.split(":", 1)[1].strip()
        if data_str:
            events.append((ev_name, json.loads(data_str)))
    return events


def _make_profile(
    *,
    provider_id: str | None = None,
    model: str = "primary-actor-12b",
    context_size: int | None = 16384,
    temperature: float = 0.75,
    max_tokens: int = 1024,
) -> ModelProfile:
    return ModelProfile(
        provider_id=provider_id,
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
        keep_alive_minutes=30,
        context_size=context_size,
        timeout_seconds=60,
    )


def _make_rule(
    rule_id: str = "rule_1",
    name: str = "Mature / Intimate",
    *,
    condition: str = "Romantic tension or intimacy.",
    confidence_threshold: float = 0.7,
    fast_trigger_keywords: list[str] | None = None,
    fast_trigger_narrative_modes: list[str] | None = None,
    actor_model: str = "routed-actor-24b",
    actor_provider_id: str | None = None,
    actor_context_size: int | None = 16384,
    scope: str = "actor_only",
    clerk_profile: ModelProfile | None = None,
    cooldown_turns: int = 2,
    prompt_addendum: str = "Lean into sensory immersion.",
    strict_no_primary_fallback: bool = False,
    enabled: bool = True,
) -> ModelRoutingRule:
    return ModelRoutingRule(
        id=rule_id,
        name=name,
        enabled=enabled,
        condition=condition,
        confidence_threshold=confidence_threshold,
        fast_trigger_keywords=fast_trigger_keywords or [],
        fast_trigger_narrative_modes=fast_trigger_narrative_modes or [],  # type: ignore[arg-type]
        actor_profile=_make_profile(
            provider_id=actor_provider_id,
            model=actor_model,
            context_size=actor_context_size,
        ),
        scope=scope,  # type: ignore[arg-type]
        clerk_profile=clerk_profile,
        cooldown_turns=cooldown_turns,
        prompt_addendum=prompt_addendum,
        strict_no_primary_fallback=strict_no_primary_fallback,
    )


def _create_sys_provider(client: TestClient, headers: dict[str, str], name: str = "SysOllama") -> str:
    resp = client.post(
        "/api/providers",
        headers=headers,
        json={
            "name": name,
            "type": "ollama",
            "scope": "system",
            "color": "purple",
            "is_enabled": True,
            "settings": {"base_url": "http://127.0.0.1:11434"},
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


# ------------------------------------------------------------------
# 1. Core Routing: fast-triggers, ReDoS safety, piggyback vs standalone
# ------------------------------------------------------------------


def test_default_sticky_cooldown_turns() -> None:
    default_rule = ModelRoutingRule(id="rule_def", name="Default")
    assert default_rule.cooldown_turns == 3

    cooldowns_by_key = {tpl.template_key: tpl.cooldown_turns for tpl in STARTER_ROUTING_TEMPLATES}
    assert cooldowns_by_key == {
        "mature_intimate": 3,
        "gritty_violence_horror": 3,
        "dark_themes_moral_dilemmas": 3,
        "high_stakes_climax": 1,
    }


def test_fast_triggers_literal_word_boundary_and_redos_safe() -> None:
    evil_kw = "(a+)+$ [horror] *"
    rule_evil = _make_rule(
        "rule_evil",
        "Special Keyword",
        fast_trigger_keywords=[evil_kw, "intimate"],
        fast_trigger_narrative_modes=["complication"],
    )
    # Must match literal substring safely, never substring inside 'intimates' incorrectly
    assert match_fast_trigger([rule_evil], user_message="They felt intimate tonight.") is not None
    assert match_fast_trigger([rule_evil], user_message="Not an intimates shop.") is None
    assert match_fast_trigger([rule_evil], user_message="Trigger (a+)+$ [horror] * now") is not None
    # Narrative mode fast-trigger
    mode_hit = match_fast_trigger([rule_evil], user_message="quiet scene", narrative_mode="complication")
    assert mode_hit is not None
    assert mode_hit[0].id == "rule_evil"


def test_priority_tie_breaker_and_threshold_gating() -> None:
    r_high = _make_rule("r_high", "High", confidence_threshold=0.75)
    r_low = _make_rule("r_low", "Low", confidence_threshold=0.5)
    cfg = ModelRoutingConfig(enabled=True, rules=[r_high, r_low])
    default_actor = _make_profile(model="primary-actor")
    default_clerk = _make_profile(model="primary-clerk")

    # Within same tier (non-strict), highest confidence above threshold wins
    res = finalize_classification_or_sticky(
        routing_config=cfg,
        scores=[
            RuleClassificationScore(rule_id="r_high", confidence=0.80, reason="Matches high"),
            RuleClassificationScore(rule_id="r_low", confidence=0.95, reason="Matches low"),
        ],
        classification_source="classifier_phase1",
        default_actor=default_actor,
        default_clerk=default_clerk,
        parent_routing=None,
        location_changed=False,
        release_sticky_route=False,
    )
    assert res.decision.rule_id == "r_low"
    assert res.actor_profile.model == "routed-actor-24b"

    # Exact confidence tie within same tier -> list order breaks the tie
    res_tie = finalize_classification_or_sticky(
        routing_config=cfg,
        scores=[
            RuleClassificationScore(rule_id="r_high", confidence=0.85, reason="Matches high"),
            RuleClassificationScore(rule_id="r_low", confidence=0.85, reason="Matches low"),
        ],
        classification_source="classifier_phase1",
        default_actor=default_actor,
        default_clerk=default_clerk,
        parent_routing=None,
        location_changed=False,
        release_sticky_route=False,
    )
    assert res_tie.decision.rule_id == "r_high"

    # High misses threshold -> lower rule wins
    res2 = finalize_classification_or_sticky(
        routing_config=cfg,
        scores=[
            RuleClassificationScore(rule_id="r_high", confidence=0.60, reason="Below thresh"),
            RuleClassificationScore(rule_id="r_low", confidence=0.80, reason="Above thresh"),
        ],
        classification_source="classifier_phase1",
        default_actor=default_actor,
        default_clerk=default_clerk,
        parent_routing=None,
        location_changed=False,
        release_sticky_route=False,
    )
    assert res2.decision.rule_id == "r_low"


def test_strict_tier_precedence_and_cooldown_protection() -> None:
    r_violence = _make_rule(
        "r_violence",
        "Gritty Violence",
        confidence_threshold=0.70,
        fast_trigger_keywords=["blood"],
        strict_no_primary_fallback=False,
        cooldown_turns=2,
    )
    r_mature = _make_rule(
        "r_mature",
        "Mature / Intimate",
        confidence_threshold=0.70,
        fast_trigger_keywords=["intimate"],
        strict_no_primary_fallback=True,
        cooldown_turns=2,
    )
    r_strict_extra = _make_rule(
        "r_strict_extra",
        "Strict Extra",
        confidence_threshold=0.70,
        fast_trigger_keywords=["secret"],
        strict_no_primary_fallback=True,
        cooldown_turns=2,
    )
    cfg = ModelRoutingConfig(enabled=True, rules=[r_violence, r_mature, r_strict_extra])
    default_actor = _make_profile(model="primary-actor")
    default_clerk = _make_profile(model="primary-clerk")

    # 1. Strict rule at 75% beats non-strict rule at 95% even when listed later
    res_strict = finalize_classification_or_sticky(
        routing_config=cfg,
        scores=[
            RuleClassificationScore(rule_id="r_violence", confidence=0.95, reason="Gritty"),
            RuleClassificationScore(rule_id="r_mature", confidence=0.75, reason="Intimate"),
        ],
        classification_source="classifier_phase1",
        default_actor=default_actor,
        default_clerk=default_clerk,
        parent_routing=None,
        location_changed=False,
        release_sticky_route=False,
    )
    assert res_strict.decision.rule_id == "r_mature"

    # 2. If strict misses threshold, non-strict still applies
    res_fallback_tier = finalize_classification_or_sticky(
        routing_config=cfg,
        scores=[
            RuleClassificationScore(rule_id="r_violence", confidence=0.95, reason="Gritty"),
            RuleClassificationScore(rule_id="r_mature", confidence=0.55, reason="Too low"),
        ],
        classification_source="classifier_phase1",
        default_actor=default_actor,
        default_clerk=default_clerk,
        parent_routing=None,
        location_changed=False,
        release_sticky_route=False,
    )
    assert res_fallback_tier.decision.rule_id == "r_violence"

    # 3. Multiple strict matches -> highest confidence strict rule wins
    res_multi_strict = finalize_classification_or_sticky(
        routing_config=cfg,
        scores=[
            RuleClassificationScore(rule_id="r_mature", confidence=0.75, reason="Intimate"),
            RuleClassificationScore(rule_id="r_strict_extra", confidence=0.92, reason="Secret"),
        ],
        classification_source="classifier_phase1",
        default_actor=default_actor,
        default_clerk=default_clerk,
        parent_routing=None,
        location_changed=False,
        release_sticky_route=False,
    )
    assert res_multi_strict.decision.rule_id == "r_strict_extra"

    # 4. Fast-trigger strict rule listed later beats earlier non-strict keyword
    fast = match_fast_trigger(
        cfg.rules,
        user_message="A secret blood ritual and intimate vow.",
    )
    assert fast is not None
    assert fast[0].id == "r_mature"

    # 5. Active strict sticky cooldown resists non-strict classifier preemption
    active_strict_parent = TurnRoutingDecision(
        source="classifier_phase1",
        rule_id="r_mature",
        rule_name="Mature / Intimate",
        scope="actor_only",
        confidence=0.80,
        sticky_cooldown_remaining=2,
        actor_model="routed-actor-24b",
    )
    res_sticky_protected = finalize_classification_or_sticky(
        routing_config=cfg,
        scores=[
            RuleClassificationScore(rule_id="r_violence", confidence=0.95, reason="Gritty"),
        ],
        classification_source="classifier_phase1",
        default_actor=default_actor,
        default_clerk=default_clerk,
        parent_routing=active_strict_parent,
        location_changed=False,
        release_sticky_route=False,
    )
    assert res_sticky_protected.decision.source == "sticky_cooldown"
    assert res_sticky_protected.decision.rule_id == "r_mature"
    assert res_sticky_protected.decision.sticky_cooldown_remaining == 1

    # 6. Another strict rule IS allowed to switch away during active strict cooldown
    res_strict_switch = finalize_classification_or_sticky(
        routing_config=cfg,
        scores=[
            RuleClassificationScore(rule_id="r_strict_extra", confidence=0.88, reason="Secret"),
        ],
        classification_source="classifier_phase1",
        default_actor=default_actor,
        default_clerk=default_clerk,
        parent_routing=active_strict_parent,
        location_changed=False,
        release_sticky_route=False,
    )
    assert res_strict_switch.decision.rule_id == "r_strict_extra"

    # 7. Location change or release_sticky_route allows switching back to non-strict
    res_released = finalize_classification_or_sticky(
        routing_config=cfg,
        scores=[
            RuleClassificationScore(rule_id="r_violence", confidence=0.95, reason="Gritty"),
        ],
        classification_source="classifier_phase1",
        default_actor=default_actor,
        default_clerk=default_clerk,
        parent_routing=active_strict_parent,
        location_changed=True,
        release_sticky_route=False,
    )
    assert res_released.decision.rule_id == "r_violence"


def test_chapter_routing_inherits_strict_rule_before_non_strict() -> None:
    from app.schemas.turn import TurnNodeRecord

    r_violence = _make_rule("r_violence", "Gritty Violence", strict_no_primary_fallback=False)
    r_mature = _make_rule("r_mature", "Mature / Intimate", strict_no_primary_fallback=True)
    cfg = ModelRoutingConfig(enabled=True, rules=[r_violence, r_mature])
    default_actor = _make_profile(model="primary-actor")
    default_clerk = _make_profile(model="primary-clerk")

    t1 = TurnNodeRecord.model_construct(
        id="t1",
        campaign_id="camp1",
        user_message="Fight",
        routing=TurnRoutingDecision(
            source="classifier_phase1",
            rule_id="r_violence",
            rule_name="Gritty Violence",
            actor_model="routed-actor-24b",
        ),
    )
    t2 = TurnNodeRecord.model_construct(
        id="t2",
        campaign_id="camp1",
        user_message="Embrace",
        routing=TurnRoutingDecision(
            source="classifier_phase1",
            rule_id="r_mature",
            rule_name="Mature / Intimate",
            actor_model="routed-actor-24b",
        ),
    )
    resolved, deferred = resolve_chapter_routing_sync(
        turns=[t1, t2],
        routing_config=cfg,
        default_actor=default_actor,
        default_clerk=default_clerk,
    )
    assert not deferred
    assert resolved.decision.source == "chapter_inherited"
    assert resolved.decision.rule_id == "r_mature"


@pytest.mark.asyncio
async def test_phase1_piggyback_schema_conditional_and_standalone_narrator(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = empty_repo
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    char = seed_character(repo, owner_id=user.id, world_id=world.id)
    loc = world.locations[0]

    captured_schemas: list[type[Any]] = []
    captured_telemetry_scopes: list[tuple[Any, Any]] = []

    async def fake_complete_structured(messages, schema_cls, **kwargs):
        captured_schemas.append(schema_cls)
        captured_telemetry_scopes.append(
            (active_telemetry_phase.get(), active_telemetry_label.get())
        )
        if schema_cls is RoutingClassificationLLMOutput:
            return RoutingClassificationLLMOutput(
                scores=[
                    RuleClassificationScore(
                        rule_id="r1", confidence=0.88, reason="Standalone match"
                    )
                ]
            )
        if schema_cls is PreTurnWithRoutingLLMOutput:
            return PreTurnWithRoutingLLMOutput(
                active_speaker_id=char.id,
                routing_scores=[
                    RuleClassificationScore(
                        rule_id="r1", confidence=0.82, reason="Piggyback match"
                    )
                ],
            )
        return PreTurnLLMOutput(active_speaker_id=char.id)

    monkeypatch.setattr(llm_client, "complete_structured", fake_complete_structured)

    # Disabled routing -> unchanged base PreTurnLLMOutput schema
    out_base = await run_phase1_pre_analysis(
        user_message="Hello",
        character=char,
        active_location=loc,
        neighbors=[],
        known_entities=[],
        profile=_make_profile(model="clerk-1"),
        routing_rules=[],
    )
    assert captured_schemas[-1] is PreTurnLLMOutput
    assert out_base.routing_scores == []

    # Active routing rules -> PreTurnWithRoutingLLMOutput piggyback
    rule = _make_rule("r1", "Intense")
    out_piggy = await run_phase1_pre_analysis(
        user_message="She draws closer.",
        character=char,
        active_location=loc,
        neighbors=[],
        known_entities=[],
        profile=_make_profile(model="clerk-1"),
        recent_turns_excerpt="User: hi",
        scene_flags=["tense"],
        routing_rules=[rule],
    )
    assert captured_schemas[-1] is PreTurnWithRoutingLLMOutput
    assert len(out_piggy.routing_scores) == 1
    assert out_piggy.routing_scores[0].rule_id == "r1"

    # Standalone classifier with telemetry scope
    scores, _ms, warn = await classify_routing_standalone(
        user_message="[Narrator complication]",
        rules=[rule],
        classifier_profile=_make_profile(model="cls-7b"),
        narrative_mode="complication",
    )
    assert warn is None
    assert scores[0].rule_id == "r1"
    assert captured_telemetry_scopes[-1] == ("phase1_pre", "Routing Classifier")


# ------------------------------------------------------------------
# 2. Stickiness, Zone 4 isolation, Context resize, Clerk scope, World Settings
# ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stickiness_zone4_context_ceiling_and_clerk_swap_e2e(
    api_env, api_user_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, repo, _ = api_env
    admin_h, admin_id, _ = api_user_factory("adm_rt", role="admin")
    prov_id = _create_sys_provider(client, admin_h)

    world = seed_world(repo, owner_id=admin_id)
    char = seed_character(repo, owner_id=admin_id, world_id=world.id)
    camp = seed_campaign(repo, owner_id=admin_id, world_id=world.id, character_id=char.id)

    rule_high = _make_rule(
        "rule_high",
        "High Priority Brutal",
        fast_trigger_keywords=["amber"],
        actor_model="brutal-8b",
        actor_provider_id=prov_id,
        actor_context_size=4096,
        scope="actor_and_clerk",
        cooldown_turns=2,
        prompt_addendum="SPECIAL_ZONE4_ADDENDUM_BRUTAL",
    )
    rule_low = _make_rule(
        "rule_low",
        "Low Priority Grim",
        fast_trigger_keywords=["shadow"],
        actor_model="grim-12b",
        actor_provider_id=prov_id,
        actor_context_size=12288,
        scope="actor_only",
        cooldown_turns=2,
        prompt_addendum="SPECIAL_ZONE4_ADDENDUM_GRIM",
    )
    cfg = ModelRoutingConfig(enabled=True, rules=[rule_high, rule_low])
    monkeypatch.setattr(settings, "actor_profile", _make_profile(provider_id=prov_id, model="primary-14b", context_size=16384))
    monkeypatch.setattr(settings, "clerk_profile", _make_profile(provider_id=prov_id, model="clerk-4b", context_size=8192))
    monkeypatch.setattr(settings, "model_routing", cfg)

    seen_prose_models: list[str] = []
    seen_clerk_models: list[str] = []
    seen_messages: list[list[dict[str, str]]] = []
    captured_ceilings: list[int | None] = []

    orig_ceiling = turn_streaming.resolve_actor_context_ceiling

    def spy_ceiling(*args, **kwargs):
        val = orig_ceiling(*args, **kwargs)
        captured_ceilings.append(val)
        return val

    monkeypatch.setattr(turn_streaming, "resolve_actor_context_ceiling", spy_ceiling)

    async def fake_phase1(**kwargs):
        return PreTurnAnalysis(active_speaker_id=char.id)

    async def fake_phase3(**kwargs):
        seen_clerk_models.append(f"p3:{kwargs['profile'].model}")
        return {char.id: CognitionBlock()}

    async def fake_phase4(**kwargs):
        seen_prose_models.append(kwargs["profile"].model)
        seen_messages.append(kwargs["messages"])
        yield {"event": "prose_delta", "data": {"delta": "Prose output."}}
        yield {
            "event": "actor_finished",
            "data": {"cognition": CognitionBlock().model_dump(), "raw_prose": "Prose output."},
        }

    async def fake_phase5(**kwargs):
        seen_clerk_models.append(f"p5:{kwargs['profile'].model}")
        return kwargs["completed_turn"], []

    monkeypatch.setattr(campaigns_facade, "run_phase1_pre_analysis", fake_phase1)
    monkeypatch.setattr(turn_streaming, "run_phase1_pre_analysis", fake_phase1)
    monkeypatch.setattr(campaigns_facade, "run_phase3_multi_cognition", fake_phase3)
    monkeypatch.setattr(turn_streaming, "run_phase3_multi_cognition", fake_phase3)
    monkeypatch.setattr(campaigns_facade, "stream_phase4_prose", fake_phase4)
    monkeypatch.setattr(turn_streaming, "stream_phase4_prose", fake_phase4)
    monkeypatch.setattr(campaigns_facade, "run_phase5_post_turn_clerk", fake_phase5)
    monkeypatch.setattr(turn_streaming, "run_phase5_post_turn_clerk", fake_phase5)

    # Turn 1: matches fast trigger "shadow" -> rule_low (cooldown=2)
    r1 = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={"user_message": "Step into shadow."},
    )
    assert r1.status_code == 200
    evs1 = _parse_sse_events(r1.text)
    rd1 = next(d for e, d in evs1 if e == "routing_decision")
    assert rd1["rule_id"] == "rule_low"
    assert rd1["sticky_cooldown_remaining"] == 2
    assert seen_prose_models[-1] == "grim-12b"
    assert captured_ceilings[-1][0] == 12288
    # Addendum must be in last Zone 4 message, NOT Zone 1 system message
    assert "SPECIAL_ZONE4_ADDENDUM_GRIM" not in seen_messages[-1][0]["content"]
    assert "SPECIAL_ZONE4_ADDENDUM_GRIM" in seen_messages[-1][-1]["content"]
    # actor_only -> Clerk stays primary
    assert seen_clerk_models[-1] == "p5:clerk-4b"
    turn1_id = next(d for e, d in evs1 if e == "turn_saved")["id"]

    # Turn 2: neutral message -> sticky carryover decrements remaining from 2 -> 1
    r2 = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={"user_message": "Wait quietly."},
    )
    evs2 = _parse_sse_events(r2.text)
    rd2 = next(d for e, d in evs2 if e == "routing_decision")
    assert rd2["source"] == "sticky_cooldown"
    assert rd2["rule_id"] == "rule_low"
    assert rd2["sticky_cooldown_remaining"] == 1

    # Turn 3: higher priority rule_high ("amber") preempts sticky + swaps Clerk (actor_and_clerk)
    r3 = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={"user_message": "Touch the amber shard."},
    )
    evs3 = _parse_sse_events(r3.text)
    rd3 = next(d for e, d in evs3 if e == "routing_decision")
    assert rd3["rule_id"] == "rule_high"
    assert seen_prose_models[-1] == "brutal-8b"
    assert captured_ceilings[-1][0] == 4096
    assert "p3:brutal-8b" in seen_clerk_models[-2:]
    assert seen_clerk_models[-1] == "p5:brutal-8b"
    turn3_id = next(d for e, d in evs3 if e == "turn_saved")["id"]

    # retry_turn_phase5 on active leaf turn3 honors turn3's clerk swap, then falls back when rule deleted
    r_retry = client.post(f"/api/campaigns/{camp.id}/turns/{turn3_id}/retry-phase5", headers=admin_h)
    assert r_retry.status_code == 200
    assert seen_clerk_models[-1] == "p5:brutal-8b"

    monkeypatch.setattr(settings, "model_routing", ModelRoutingConfig(enabled=True, rules=[rule_low]))
    r_retry2 = client.post(f"/api/campaigns/{camp.id}/turns/{turn3_id}/retry-phase5", headers=admin_h)
    assert r_retry2.status_code == 200
    assert seen_clerk_models[-1] == "p5:clerk-4b"

    # Restore config and submit Turn 4 from turn3 with release_sticky_route=True -> returns immediately to Primary
    monkeypatch.setattr(settings, "model_routing", cfg)
    r4 = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={"user_message": "Take a deep breath.", "parent_turn_id": turn3_id, "release_sticky_route": True},
    )
    evs4 = _parse_sse_events(r4.text)
    rd4 = next(d for e, d in evs4 if e == "routing_decision")
    assert rd4["source"] == "primary"
    assert seen_prose_models[-1] == "primary-14b"
    turn4_id = next(d for e, d in evs4 if e == "turn_saved")["id"]

    # Active strict rule sticky cooldown resists non-strict fast-trigger in SSE streaming
    strict_high = rule_high.model_copy(update={"strict_no_primary_fallback": True})
    monkeypatch.setattr(
        settings,
        "model_routing",
        ModelRoutingConfig(enabled=True, rules=[strict_high, rule_low]),
    )
    r5 = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={"user_message": "Hold the amber charm.", "parent_turn_id": turn4_id},
    )
    assert r5.status_code == 200
    evs5 = _parse_sse_events(r5.text)
    turn5_id = next(d for e, d in evs5 if e == "turn_saved")["id"]

    r6 = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={"user_message": "Step into shadow.", "parent_turn_id": turn5_id},
    )
    assert r6.status_code == 200
    evs6 = _parse_sse_events(r6.text)
    rd6 = next(d for e, d in evs6 if e == "routing_decision")
    assert rd6["source"] == "sticky_cooldown"
    assert rd6["rule_id"] == "rule_high"
    assert rd6["sticky_cooldown_remaining"] == 1

    # Location-change clears sticky carryover
    sticky_cleared = finalize_classification_or_sticky(
        routing_config=cfg,
        scores=[],
        classification_source="classifier_phase1",
        default_actor=settings.actor_profile,
        default_clerk=settings.clerk_profile,
        parent_routing=TurnRoutingDecision(**rd1),
        location_changed=True,
        release_sticky_route=False,
    )
    assert sticky_cleared.decision.source == "primary"

    # Branch checkout back to turn1 preserves turn1's routing metadata
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=admin_id)
    t1_rec = next(t for t in bundle.all_turn_nodes if t.id == turn1_id)
    assert t1_rec.routing is not None and t1_rec.routing.rule_id == "rule_low"

    # PATCH world-settings persists routing_mode / pinned_routing_rule_id and clears pin on auto/off
    p_pin = client.patch(
        f"/api/campaigns/{camp.id}/world-settings",
        headers=admin_h,
        json={"routing_mode": "pinned", "pinned_routing_rule_id": "rule_low"},
    )
    assert p_pin.status_code == 200
    assert p_pin.json()["campaign"]["world_settings"]["routing_mode"] == "pinned"
    assert p_pin.json()["campaign"]["world_settings"]["pinned_routing_rule_id"] == "rule_low"

    p_auto = client.patch(
        f"/api/campaigns/{camp.id}/world-settings",
        headers=admin_h,
        json={"routing_mode": "auto"},
    )
    assert p_auto.status_code == 200
    assert p_auto.json()["campaign"]["world_settings"]["routing_mode"] == "auto"
    assert p_auto.json()["campaign"]["world_settings"]["pinned_routing_rule_id"] is None


# ------------------------------------------------------------------
# 3. Reactive Fallback, Strictness & allow_offline_fallback Gate
# ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_llm_client_content_filter_detection_breaks_retry_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    class FakeResp:
        status_code = 400
        text = json.dumps({"error": {"code": "content_policy_violation", "message": "Blocked by safety filter"}})

        def json(self):
            return json.loads(self.text)

    class FakeClient:
        async def post(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            return FakeResp()

    async def fake_http(*args, **kwargs):
        return FakeClient()

    monkeypatch.setattr(llm_client, "get_http_client", fake_http)
    profile = _make_profile(model="gpt-strict")
    with pytest.raises(ContentFilterBlockedError):
        await llm_client.complete_text(
            [{"role": "user", "content": "test"}],
            profile=profile,
        )
    assert calls == 1  # No 4x retry loop when content-filtered


@pytest.mark.asyncio
async def test_content_filter_not_swallowed_by_offline_fallback_in_p1_and_p4(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = empty_repo
    user = seed_user(repo)
    world = seed_world(repo, owner_id=user.id)
    char = seed_character(repo, owner_id=user.id, world_id=world.id)

    monkeypatch.setattr(settings, "allow_offline_fallback", True)

    async def raise_filter(*args, **kwargs):
        raise ContentFilterBlockedError("safety_filter", provider_type="openai_compat", model="strict-1")

    async def stream_raise_filter(*args, **kwargs):
        raise ContentFilterBlockedError("safety_filter", provider_type="openai_compat", model="strict-1")
        yield ""

    monkeypatch.setattr(llm_client, "complete_structured", raise_filter)
    monkeypatch.setattr(llm_client, "stream_chat", stream_raise_filter)

    with pytest.raises(ContentFilterBlockedError):
        await run_phase1_pre_analysis(
            user_message="Hi",
            character=char,
            active_location=world.locations[0],
            neighbors=[],
            known_entities=[],
            profile=_make_profile(model="strict-1"),
        )

    with pytest.raises(ContentFilterBlockedError):
        async for _ in stream_phase4_prose(
            messages=[{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
            user_message="hi",
            character=char,
            previous_state=CharacterStateSnapshot(
                turn_id="turn_0",
                character_id=char.id,
                current_location_id=world.locations[0].id,
                mood_label="focused",
                active_want="Speak",
                active_plan="Listen",
            ),
            active_location=world.locations[0],
            neighbors=[],
            recalled_items=[],
            pre_turn=PreTurnAnalysis(active_speaker_id=char.id),
            profile=_make_profile(model="strict-1"),
        ):
            pass


@pytest.mark.asyncio
async def test_reactive_fallback_single_retry_and_strict_503_sse(
    api_env, api_user_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, repo, _ = api_env
    admin_h, admin_id, _ = api_user_factory("adm_fb", role="admin")
    prov_id = _create_sys_provider(client, admin_h)

    world = seed_world(repo, owner_id=admin_id)
    char = seed_character(repo, owner_id=admin_id, world_id=world.id)
    camp = seed_campaign(repo, owner_id=admin_id, world_id=world.id, character_id=char.id)

    fb_rule = _make_rule(
        "rule_fb",
        "Uncensored Fallback",
        actor_model="uncensored-24b",
        actor_provider_id=prov_id,
        scope="actor_and_clerk",
    )
    strict_rule = _make_rule(
        "rule_strict",
        "Strict Rule",
        fast_trigger_keywords=["forbidden"],
        actor_model="missing-actor",
        actor_provider_id="missing-provider-id",
        scope="actor_and_clerk",
        clerk_profile=_make_profile(provider_id="missing-provider-id", model="missing-clerk"),
        strict_no_primary_fallback=True,
    )
    monkeypatch.setattr(
        settings,
        "actor_profile",
        _make_profile(provider_id=prov_id, model="primary-strict"),
    )
    monkeypatch.setattr(
        settings,
        "clerk_profile",
        _make_profile(provider_id=prov_id, model="clerk-4b"),
    )
    monkeypatch.setattr(
        settings,
        "model_routing",
        ModelRoutingConfig(
            enabled=True,
            fallback_rule_id="rule_fb",
            rules=[strict_rule, fb_rule],
        ),
    )

    p3_runs = 0
    p5_clerks: list[str] = []

    async def fake_phase1(**kwargs):
        return PreTurnAnalysis(active_speaker_id=char.id)

    async def fake_phase3(**kwargs):
        nonlocal p3_runs
        p3_runs += 1
        return {char.id: CognitionBlock()}

    async def fake_phase4(**kwargs):
        if kwargs["profile"].model == "primary-strict":
            raise ContentFilterBlockedError("content_policy_violation", model="primary-strict")
        yield {"event": "prose_delta", "data": {"delta": "Permissive fallback prose."}}
        yield {
            "event": "actor_finished",
            "data": {
                "cognition": CognitionBlock().model_dump(),
                "raw_prose": "Permissive fallback prose.",
            },
        }

    async def fake_phase5(**kwargs):
        p5_clerks.append(kwargs["profile"].model)
        return kwargs["completed_turn"], []

    monkeypatch.setattr(campaigns_facade, "run_phase1_pre_analysis", fake_phase1)
    monkeypatch.setattr(turn_streaming, "run_phase1_pre_analysis", fake_phase1)
    monkeypatch.setattr(campaigns_facade, "run_phase3_multi_cognition", fake_phase3)
    monkeypatch.setattr(turn_streaming, "run_phase3_multi_cognition", fake_phase3)
    monkeypatch.setattr(campaigns_facade, "stream_phase4_prose", fake_phase4)
    monkeypatch.setattr(turn_streaming, "stream_phase4_prose", fake_phase4)
    monkeypatch.setattr(campaigns_facade, "run_phase5_post_turn_clerk", fake_phase5)
    monkeypatch.setattr(turn_streaming, "run_phase5_post_turn_clerk", fake_phase5)

    # Pre-stream Phase 4 block retries once with fb_rule, swaps Phase 5 Clerk, does NOT re-run Phase 3
    resp = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={"user_message": "Normal triggerless prompt"},
    )
    assert resp.status_code == 200
    evs = _parse_sse_events(resp.text)
    rd_fb = [d for e, d in evs if e == "routing_decision"][-1]
    assert rd_fb["fallback_triggered"] is True
    assert rd_fb["rule_id"] == "rule_fb"
    assert rd_fb["actor_model"] == "uncensored-24b"
    assert p3_runs == 1
    assert p5_clerks[-1] == "uncensored-24b"

    # Strict rule with missing provider -> SSE error event and sync HTTP 503
    r_strict_sse = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={"user_message": "forbidden ritual"},
    )
    evs_strict = _parse_sse_events(r_strict_sse.text)
    assert any(e == "error" and "Strict Rule" in d.get("error", "") for e, d in evs_strict)

    r_strict_sync = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=admin_h,
        json={"user_message": "forbidden ritual"},
    )
    assert r_strict_sync.status_code == 503

    # Verify clerk_profile unavailability alone triggers StrictRoutingUnavailableError under actor_and_clerk
    clerk_strict_rule = _make_rule(
        "rule_clerk_strict",
        "Strict Clerk Rule",
        actor_model="ok-actor",
        actor_provider_id=None,
        scope="actor_and_clerk",
        clerk_profile=_make_profile(provider_id="missing-clerk-prov", model="missing-clerk"),
        strict_no_primary_fallback=True,
    )
    with pytest.raises(StrictRoutingUnavailableError):
        resolve_rule_profiles(
            clerk_strict_rule,
            default_actor=settings.actor_profile,
            default_clerk=settings.clerk_profile,
        )


@pytest.mark.asyncio
async def test_audit_fixes_kill_switch_one_shot_and_p1_p3_p5_fallback(
    api_env, api_user_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, repo, _ = api_env
    admin_h, admin_id, _ = api_user_factory("adm_aud", role="admin")
    prov_id = _create_sys_provider(client, admin_h)

    world = seed_world(repo, owner_id=admin_id)
    char = seed_character(repo, owner_id=admin_id, world_id=world.id)
    camp = seed_campaign(repo, owner_id=admin_id, world_id=world.id, character_id=char.id)

    fb_actor_only = _make_rule(
        "rule_fb_actor_only",
        "Actor-Only Uncensored",
        actor_model="uncensored-24b",
        actor_provider_id=prov_id,
        scope="actor_only",
        cooldown_turns=3,
    )
    override_rule = _make_rule(
        "rule_oneshot",
        "One-Shot Rule",
        actor_model="oneshot-24b",
        actor_provider_id=prov_id,
        scope="actor_only",
        cooldown_turns=3,
    )

    monkeypatch.setattr(
        settings,
        "actor_profile",
        _make_profile(provider_id=prov_id, model="primary-14b"),
    )
    monkeypatch.setattr(
        settings,
        "clerk_profile",
        _make_profile(provider_id=prov_id, model="primary-clerk-4b"),
    )
    monkeypatch.setattr(settings, "allow_offline_fallback", True)

    # 1. Master disable switch blocks resolve_fallback_rule & resolve_chapter_routing_sync(mode="rule")
    disabled_cfg = ModelRoutingConfig(
        enabled=False,
        fallback_rule_id="rule_fb_actor_only",
        rules=[fb_actor_only, override_rule],
    )
    assert (
        resolve_fallback_rule(
            disabled_cfg,
            default_actor=settings.actor_profile,
            default_clerk=settings.clerk_profile,
            fallback_reason="actor_content_filter",
        )
        is None
    )
    chap_disabled, chap_deferred = resolve_chapter_routing_sync(
        turns=[],
        routing_config=disabled_cfg,
        default_actor=settings.actor_profile,
        default_clerk=settings.clerk_profile,
        routing_mode="rule",
        routing_rule_id="rule_oneshot",
    )
    assert not chap_deferred
    assert chap_disabled.actor_profile.model == "primary-14b"
    assert chap_disabled.decision.warning is not None

    # Mock pipeline helpers for SSE checks
    async def ok_p1(**kwargs):
        return PreTurnAnalysis(active_speaker_id=char.id)

    async def ok_p3(**kwargs):
        return {char.id: CognitionBlock()}

    async def ok_p4(**kwargs):
        yield {"event": "prose_delta", "data": {"delta": "Prose ok."}}
        yield {
            "event": "actor_finished",
            "data": {"cognition": CognitionBlock().model_dump(), "raw_prose": "Prose ok."},
        }

    async def ok_p5(**kwargs):
        return kwargs["completed_turn"], []

    monkeypatch.setattr(campaigns_facade, "run_phase1_pre_analysis", ok_p1)
    monkeypatch.setattr(turn_streaming, "run_phase1_pre_analysis", ok_p1)
    monkeypatch.setattr(campaigns_facade, "run_phase3_multi_cognition", ok_p3)
    monkeypatch.setattr(turn_streaming, "run_phase3_multi_cognition", ok_p3)
    monkeypatch.setattr(campaigns_facade, "stream_phase4_prose", ok_p4)
    monkeypatch.setattr(turn_streaming, "stream_phase4_prose", ok_p4)
    monkeypatch.setattr(campaigns_facade, "run_phase5_post_turn_clerk", ok_p5)
    monkeypatch.setattr(turn_streaming, "run_phase5_post_turn_clerk", ok_p5)

    # Pin campaign to rule_oneshot, but keep master routing disabled -> uses Primary with warning
    client.patch(
        f"/api/campaigns/{camp.id}/world-settings",
        headers=admin_h,
        json={"routing_mode": "pinned", "pinned_routing_rule_id": "rule_oneshot"},
    )
    monkeypatch.setattr(settings, "model_routing", disabled_cfg)

    r_kill_pin = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={"user_message": "Pinned when globally disabled"},
    )
    evs_kp = _parse_sse_events(r_kill_pin.text)
    rd_kp = next(d for e, d in evs_kp if e == "routing_decision")
    assert rd_kp["actor_model"] == "primary-14b"
    assert rd_kp["rule_id"] is None
    assert "disabled" in (rd_kp.get("warning") or "").lower()
    t_kp_id = next(d for e, d in evs_kp if e == "turn_saved")["id"]

    r_kill_ov = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={
            "user_message": "One-shot when globally disabled",
            "parent_turn_id": t_kp_id,
            "route_override_rule_id": "rule_oneshot",
        },
    )
    evs_ko = _parse_sse_events(r_kill_ov.text)
    rd_ko = next(d for e, d in evs_ko if e == "routing_decision")
    assert rd_ko["actor_model"] == "primary-14b"
    assert rd_ko["rule_id"] is None
    t_ko_id = next(d for e, d in evs_ko if e == "turn_saved")["id"]

    # Reset campaign to auto and re-enable routing
    client.patch(
        f"/api/campaigns/{camp.id}/world-settings",
        headers=admin_h,
        json={"routing_mode": "auto"},
    )
    enabled_cfg = ModelRoutingConfig(
        enabled=True,
        fallback_rule_id="rule_fb_actor_only",
        rules=[fb_actor_only, override_rule],
    )
    monkeypatch.setattr(settings, "model_routing", enabled_cfg)

    # 2. One-Shot Next-Turn Override must set sticky_cooldown_remaining=0 so follow-up returns to Primary
    r_once = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={
            "user_message": "Force one-shot turn",
            "parent_turn_id": t_ko_id,
            "route_override_rule_id": "rule_oneshot",
        },
    )
    evs_once = _parse_sse_events(r_once.text)
    rd_once = next(d for e, d in evs_once if e == "routing_decision")
    assert rd_once["source"] == "turn_override"
    assert rd_once["rule_id"] == "rule_oneshot"
    assert rd_once["sticky_cooldown_remaining"] == 0
    t_once_id = next(d for e, d in evs_once if e == "turn_saved")["id"]

    r_after_once = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={"user_message": "Neutral follow-up", "parent_turn_id": t_once_id},
    )
    evs_after = _parse_sse_events(r_after_once.text)
    rd_after = next(d for e, d in evs_after if e == "routing_decision")
    assert rd_after["source"] == "primary"
    assert rd_after["rule_id"] is None
    t_after_id = next(d for e, d in evs_after if e == "turn_saved")["id"]

    # 3. Phase 1 fallback with actor_only fallback rule forces Clerk swap to fallback Actor model (not primary clerk)
    p1_models: list[str] = []

    async def p1_blocks_primary_clerk(**kwargs):
        model_name = kwargs["profile"].model
        p1_models.append(model_name)
        if model_name == "primary-clerk-4b":
            raise ContentFilterBlockedError("safety_filter", model=model_name)
        return PreTurnAnalysis(active_speaker_id=char.id)

    monkeypatch.setattr(campaigns_facade, "run_phase1_pre_analysis", p1_blocks_primary_clerk)
    monkeypatch.setattr(turn_streaming, "run_phase1_pre_analysis", p1_blocks_primary_clerk)

    r_p1_fb = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={"user_message": "Trigger p1 safety block", "parent_turn_id": t_after_id},
    )
    evs_p1 = _parse_sse_events(r_p1_fb.text)
    rd_p1 = next(d for e, d in evs_p1 if e == "routing_decision")
    assert p1_models == ["primary-clerk-4b", "uncensored-24b"]
    assert rd_p1["fallback_triggered"] is True
    assert rd_p1["fallback_reason"] == "phase1_content_filter"
    assert rd_p1["clerk_swapped"] is True
    t_p1_id = next(d for e, d in evs_p1 if e == "turn_saved")["id"]

    # Restore P1 and test Phase 3 + Phase 5 fallback with actor_only fallback rule (and release sticky route)
    monkeypatch.setattr(campaigns_facade, "run_phase1_pre_analysis", ok_p1)
    monkeypatch.setattr(turn_streaming, "run_phase1_pre_analysis", ok_p1)

    p3_models: list[str] = []
    p5_models: list[str] = []

    async def p3_blocks_primary(**kwargs):
        model_name = kwargs["profile"].model
        p3_models.append(model_name)
        if model_name == "primary-clerk-4b":
            raise ContentFilterBlockedError("safety_filter", model=model_name)
        return {char.id: CognitionBlock()}

    async def p5_blocks_primary(**kwargs):
        model_name = kwargs["profile"].model
        p5_models.append(model_name)
        if model_name == "primary-clerk-4b":
            raise ContentFilterBlockedError("safety_filter", model=model_name)
        return kwargs["completed_turn"], []

    monkeypatch.setattr(campaigns_facade, "run_phase3_multi_cognition", p3_blocks_primary)
    monkeypatch.setattr(turn_streaming, "run_phase3_multi_cognition", p3_blocks_primary)
    monkeypatch.setattr(campaigns_facade, "run_phase5_post_turn_clerk", p5_blocks_primary)
    monkeypatch.setattr(turn_streaming, "run_phase5_post_turn_clerk", p5_blocks_primary)

    r_p3_fb = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={
            "user_message": "Trigger p3 block",
            "parent_turn_id": t_p1_id,
            "release_sticky_route": True,
        },
    )
    evs_p3 = _parse_sse_events(r_p3_fb.text)
    rd_p3_list = [d for e, d in evs_p3 if e == "routing_decision"]
    assert p3_models == ["primary-clerk-4b", "uncensored-24b"]
    assert rd_p3_list[-1]["fallback_triggered"] is True
    assert rd_p3_list[-1]["fallback_reason"] == "phase3_content_filter"
    assert rd_p3_list[-1]["clerk_swapped"] is True
    assert p5_models[-1] == "uncensored-24b"
    t_p3_id = next(d for e, d in evs_p3 if e == "turn_saved")["id"]

    # Phase 5 standalone fallback when Phase 3 succeeded on Primary Clerk
    p5_models.clear()
    monkeypatch.setattr(campaigns_facade, "run_phase3_multi_cognition", ok_p3)
    monkeypatch.setattr(turn_streaming, "run_phase3_multi_cognition", ok_p3)

    r_p5_fb = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=admin_h,
        json={
            "user_message": "Trigger p5 block",
            "parent_turn_id": t_p3_id,
            "release_sticky_route": True,
        },
    )
    evs_p5 = _parse_sse_events(r_p5_fb.text)
    assert p5_models == ["primary-clerk-4b", "uncensored-24b"]
    assert any(e == "phase5_complete" for e, _d in evs_p5)


# ------------------------------------------------------------------
# 4. Security, SSRF, Authz, Redaction & /api/routing/test
# ------------------------------------------------------------------


def test_security_ssrf_authz_redaction_and_routing_test_endpoint(
    api_env, api_user_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, repo, _ = api_env
    admin_h, _, _ = api_user_factory("adm_sec", role="admin")
    user_a_h, user_a_id, _ = api_user_factory("user_a_rt")
    user_b_h, _, _ = api_user_factory("user_b_rt")

    sys_prov_id = _create_sys_provider(client, admin_h, name="PublicSys")

    # 1. Disable overrides -> PUT /api/profile/models with model_routing returns 403
    monkeypatch.setattr(settings, "allow_user_model_overrides", False)
    monkeypatch.setattr(settings, "allow_user_providers", False)
    r_forbid = client.put(
        "/api/profile/models",
        headers=user_a_h,
        json={"model_routing": {"enabled": True, "rules": []}},
    )
    assert r_forbid.status_code == 403

    # 2. Enable overrides -> SSRF base_url is stripped on profile save & /api/routing/test
    monkeypatch.setattr(settings, "allow_user_model_overrides", True)
    monkeypatch.setattr(settings, "allow_user_providers", True)

    # Create user_b private provider -> user_a must get not_found warning & cannot hijack it
    r_priv = client.post(
        "/api/providers",
        headers=user_b_h,
        json={
            "name": "UserBPriv",
            "type": "ollama",
            "scope": "user",
            "color": "cyan",
            "is_enabled": True,
            "settings": {"base_url": "http://93.184.216.34:11434"},
        },
    )
    assert r_priv.status_code == 201
    user_b_prov_id = r_priv.json()["id"]

    payload_routing = {
        "enabled": True,
        "classifier_profile": {
            "provider_id": sys_prov_id,
            "model": "cls-7b",
            "base_url": "http://169.254.169.254/latest/meta-data",
        },
        "rules": [
            {
                "id": "r_ssrf",
                "name": "SSRF Rule",
                "enabled": True,
                "condition": "Dark alley standoff",
                "confidence_threshold": 0.7,
                "fast_trigger_keywords": ["alley"],
                "fast_trigger_narrative_modes": [],
                "actor_profile": {
                    "provider_id": user_b_prov_id,
                    "model": "evil-model",
                    "base_url": "http://127.0.0.1:9999",
                },
                "scope": "actor_and_clerk",
                "clerk_profile": {
                    "provider_id": sys_prov_id,
                    "model": "clerk-safe",
                    "base_url": "http://10.0.0.1:8080",
                },
                "cooldown_turns": 2,
                "prompt_addendum": "",
                "strict_no_primary_fallback": False,
            }
        ],
    }
    r_hijack = client.put(
        "/api/profile/models",
        headers=user_a_h,
        json={"model_routing": payload_routing},
    )
    assert r_hijack.status_code == 422
    assert "not_found" in r_hijack.text

    # Save using visible sys_prov_id -> SSRF base_url is overwritten/stripped, response redacted
    payload_routing["rules"][0]["actor_profile"]["provider_id"] = sys_prov_id
    r_save = client.put(
        "/api/profile/models",
        headers=user_a_h,
        json={"model_routing": payload_routing},
    )
    assert r_save.status_code == 200, r_save.text
    body = r_save.json()
    assert body["has_override"] is True
    # Redacted legacy base_url in persisted user settings (overwritten to default) and HTTP response ("")
    saved_row = repo.get_user_model_settings(user_a_id)
    assert saved_row is not None and saved_row.model_routing is not None
    assert saved_row.model_routing.classifier_profile is not None
    assert "169.254.169.254" not in saved_row.model_routing.classifier_profile.base_url
    assert "127.0.0.1:9999" not in saved_row.model_routing.rules[0].actor_profile.base_url
    assert body["effective_model_routing"]["classifier_profile"]["base_url"] == ""
    assert body["effective_model_routing"]["rules"][0]["actor_profile"]["base_url"] == ""

    # If a stored routing profile later points to an unowned/deleted provider, GET /api/profile/models warns cleanly
    stale_cfg = saved_row.model_routing.model_copy(
        update={
            "rules": [
                saved_row.model_routing.rules[0].model_copy(
                    update={
                        "actor_profile": saved_row.model_routing.rules[0].actor_profile.model_copy(
                            update={"provider_id": user_b_prov_id}
                        )
                    }
                )
            ]
        }
    )
    repo.save_user_model_settings(
        user_a_id,
        saved_row.model_copy(update={"model_routing": stale_cfg}),
    )
    r_prof = client.get("/api/profile/models", headers=user_a_h)
    assert r_prof.status_code == 200
    assert any(
        w["role"] == "routing_actor" and w["code"] == "not_found"
        for w in r_prof.json()["warnings"]
    )

    # Admin apply_settings persists model_routing on settings object
    next_app = settings.model_copy(
        update={
            "model_routing": ModelRoutingConfig(
                enabled=True,
                rules=[_make_rule("r_adm", "Admin Rule", actor_provider_id=sys_prov_id)],
            )
        }
    )
    apply_settings(next_app, ProviderStore(repo.db_path))
    assert settings.model_routing.enabled is True
    assert settings.model_routing.rules[0].id == "r_adm"
    # /api/settings redacts nested base_url for non-admin
    r_pub = client.get("/api/settings", headers=user_a_h)
    assert r_pub.status_code == 200
    assert r_pub.json()["model_routing"]["rules"][0]["actor_profile"]["base_url"] == ""

    # Dry-run POST /api/routing/test binds relay contexts & returns scores
    seen_relay_ctx: dict[str, str | None] = {}

    async def fake_classifier_complete(messages, schema_cls, **kwargs):
        seen_relay_ctx["user"] = relay_user_context.get()
        seen_relay_ctx["tab"] = relay_tab_context.get()
        return RoutingClassificationLLMOutput(
            scores=[RuleClassificationScore(rule_id="r_test", confidence=0.9, reason="Matched")]
        )

    monkeypatch.setattr(llm_client, "complete_structured", fake_classifier_complete)
    r_test = client.post(
        "/api/routing/test",
        headers={**user_a_h, "X-Cantina-Tab-Id": "tab-dryrun-99"},
        json={
            "user_message": "Meet in the neon lounge.",
            "recent_turns_excerpt": "Previous tension.",
            "draft_config": {
                "enabled": True,
                "classifier_profile": {
                    "provider_id": sys_prov_id,
                    "model": "cls-7b",
                    "base_url": "http://169.254.169.254/evil",
                },
                "rules": [
                    {
                        "id": "r_test",
                        "name": "Lounge Drama",
                        "enabled": True,
                        "condition": "Tension in a neon lounge",
                        "confidence_threshold": 0.7,
                        "actor_profile": {"provider_id": sys_prov_id, "model": "actor-alt"},
                    }
                ],
            },
        },
    )
    assert r_test.status_code == 200, r_test.text
    test_data = r_test.json()
    assert test_data["winning_rule_id"] == "r_test"
    assert test_data["source"] == "classifier_standalone"
    assert test_data["scores"][0]["confidence"] == pytest.approx(0.9)
    assert seen_relay_ctx["user"] == user_a_id
    assert seen_relay_ctx["tab"] == "tab-dryrun-99"


# ------------------------------------------------------------------
# 5. Zero-LLM Chapter Estimate & Chapter Stream Integration
# ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chapter_zero_llm_estimate_and_stream_routing(
    api_env, api_user_factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, repo, _ = api_env
    admin_h, admin_id, _ = api_user_factory("adm_ch", role="admin")
    prov_id = _create_sys_provider(client, admin_h)

    world = seed_world(repo, owner_id=admin_id)
    char = seed_character(repo, owner_id=admin_id, world_id=world.id)
    camp = seed_campaign(repo, owner_id=admin_id, world_id=world.id, character_id=char.id)
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=admin_id)
    root = bundle.active_branch_turns[0]
    t1 = repo.save_turn_node(
        turn_id="turn_ch_1",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        actor_id=char.id,
        user_message="Quiet conversation at the counter.",
        raw_prose="Kira slides a datachip across the steel bar.",
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(active_speaker_id=char.id),
        recalled_items=[],
        world_snapshot=root.world_snapshot,
        character_state=root.character_state,
    )

    llm_calls = 0

    async def fail_if_called(*args, **kwargs):
        nonlocal llm_calls
        llm_calls += 1
        raise AssertionError("Chapter estimate must NOT invoke LLM calls!")

    monkeypatch.setattr(llm_client, "complete_structured", fail_if_called)
    monkeypatch.setattr(llm_client, "complete_text", fail_if_called)

    rule_ch = _make_rule(
        "rule_ch",
        "Dark Novel",
        condition="Gritty cyberpunk noir.",
        actor_model="chap-routed-24b",
        actor_provider_id=prov_id,
        scope="actor_and_clerk",
    )
    monkeypatch.setattr(
        settings,
        "actor_profile",
        _make_profile(provider_id=prov_id, model="primary-chap"),
    )
    monkeypatch.setattr(
        settings,
        "clerk_profile",
        _make_profile(provider_id=prov_id, model="clerk-chap"),
    )
    monkeypatch.setattr(
        settings,
        "model_routing",
        ModelRoutingConfig(enabled=True, rules=[rule_ch]),
    )

    # Zero-LLM estimate -> classification_deferred = True for unrouted span
    r_est = client.post(
        f"/api/campaigns/{camp.id}/chapters/estimate",
        headers=admin_h,
        json={"end_turn_id": t1.id, "routing_mode": "auto"},
    )
    assert r_est.status_code == 200, r_est.text
    assert llm_calls == 0
    assert r_est.json()["classification_deferred"] is True

    # Create draft chapter and stream generation with deferred LLM classification + reactive fallback
    r_create = client.post(
        f"/api/campaigns/{camp.id}/chapters",
        headers=admin_h,
        json={"end_turn_id": t1.id, "generate": False},
    )
    assert r_create.status_code == 200, r_create.text
    chap_id = r_create.json()["chapter"]["id"]

    meta_models: list[str] = []

    async def fake_stream_structured(messages, schema_cls, **kwargs):
        if schema_cls is RoutingClassificationLLMOutput:
            return RoutingClassificationLLMOutput(
                scores=[RuleClassificationScore(rule_id="rule_ch", confidence=0.92, reason="Noir match")]
            )
        if schema_cls is ChapterMetadataLLMOutput:
            meta_models.append(kwargs["profile"].model)
            return ChapterMetadataLLMOutput(title="Steel & Neon", summary="A quiet handoff.")
        raise AssertionError(f"Unexpected schema: {schema_cls}")

    async def fake_stream_chat(messages, **kwargs) -> AsyncIterator[str]:
        yield "The shutters rattled in the cold rain."

    monkeypatch.setattr(llm_client, "complete_structured", fake_stream_structured)
    monkeypatch.setattr(llm_client, "stream_chat", fake_stream_chat)

    r_gen = client.post(
        f"/api/campaigns/{camp.id}/chapters/{chap_id}/generate/stream",
        headers=admin_h,
        json={"routing_mode": "auto"},
    )
    assert r_gen.status_code == 200
    evs = _parse_sse_events(r_gen.text)
    routing_evs = [d for e, d in evs if e == "routing"]
    assert routing_evs and routing_evs[0]["rule_id"] == "rule_ch"
    done_ev = next(d for e, d in evs if e == "done")
    # Post-generation persisted prose_model_name reflects routed actor model & clerk swapped
    saved_ch = next(c for c in done_ev["bundle"]["chapters"] if c["id"] == chap_id)
    assert saved_ch["prose_model_name"] == "chap-routed-24b"
    assert meta_models[-1] == "chap-routed-24b"

    # Also verify allow_offline_fallback=True never swallows ContentFilterBlockedError in stream_chapter_novelization
    monkeypatch.setattr(settings, "allow_offline_fallback", True)

    async def block_stream(*args, **kwargs):
        raise ContentFilterBlockedError("safety_filter", model="chap-routed-24b")
        yield ""

    monkeypatch.setattr(llm_client, "stream_chat", block_stream)
    bundle_after = repo.get_campaign_state_bundle(camp.id, owner_id=admin_id)
    with pytest.raises(ContentFilterBlockedError):
        async for _ in stream_chapter_novelization(
            turns=[t1],
            bundle=bundle_after,
            world_name=world.name,
            chapter_number=1,
            chapter_profile=_make_profile(model="chap-routed-24b"),
            clerk_profile=_make_profile(model="chap-routed-24b"),
            chapter_max_tokens=4096,
            resolved_prompts=dict(FACTORY_DEFAULT_PROMPTS),
        ):
            pass


# ------------------------------------------------------------------
# 6. .zcc Export/Import Round-Trip Portability Gate
# ------------------------------------------------------------------


def test_zcc_export_import_strips_provider_ids_and_resets_cooldown(
    empty_repo: CantinaRepository,
) -> None:
    repo = empty_repo
    owner_a = seed_user(repo, username="owner_a")
    owner_b = seed_user(repo, username="owner_b")
    world = seed_world(repo, owner_id=owner_a.id)
    char = seed_character(repo, owner_id=owner_a.id, world_id=world.id)
    persona = repo.create_persona(
        PersonaCreatePayload(
            name="ZccHero",
            pronouns="they/them",
            tagline="Traveler",
            persona_bio="",
            tags=[],
        ),
        owner_id=owner_a.id,
    )
    camp = repo.create_campaign(
        name="ZccTestCamp",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        opening_prose="*Opening scene.*",
        owner_id=owner_a.id,
    )
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=owner_a.id)
    root = bundle.active_branch_turns[0]
    routing = TurnRoutingDecision(
        source="classifier_phase1",
        rule_id="rule_mature",
        rule_name="Mature / Intimate",
        scope="actor_and_clerk",
        confidence=0.91,
        reason="Matched scene.",
        sticky_cooldown_remaining=2,
        fallback_triggered=False,
        actor_model="uncensored-24b",
        actor_provider_name="Private Local GPU",
        actor_provider_color="purple",
        clerk_swapped=True,
    )
    repo.save_turn_node(
        turn_id="turn_zcc_rt",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        actor_id=char.id,
        user_message="Whisper gently.",
        raw_prose="She leans close.",
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(active_speaker_id=char.id),
        recalled_items=[],
        world_snapshot=root.world_snapshot,
        character_state=root.character_state,
        routing=routing,
    )

    exported = extract_campaign_export_bundle(repo, camp.id, owner_a.id)
    exported_turns = exported.campaign_payload["turns"]
    routed_exp = next(t for t in exported_turns if t["id"] == "turn_zcc_rt")
    exp_rt = json.loads(routed_exp["routing_json"])
    assert exp_rt["rule_name"] == "Mature / Intimate"
    assert exp_rt["actor_model"] == "uncensored-24b"
    assert exp_rt["rule_id"] is None
    assert exp_rt["warning"] is None
    assert exp_rt["sticky_cooldown_remaining"] == 0

    id_map = {
        world.id: world.id,
        char.id: char.id,
        persona.id: persona.id,
        **{loc.id: loc.id for loc in world.locations},
    }
    imported_names, import_errs = ingest_campaigns_atomic(
        repo,
        campaigns_data=[exported.campaign_payload],
        user_id=owner_a.id,
        id_remap=id_map,
        import_as_standalone=False,
        campaign_private_world_ids=set(),
        campaign_private_char_ids=set(),
    )
    assert import_errs == []
    assert imported_names == ["ZccTestCamp (Imported)"]
    imported_bundle = repo.get_campaign_state_bundle(id_map[camp.id], owner_id=owner_a.id)
    imported_routed = next(t for t in imported_bundle.active_branch_turns if t.depth_index == 1)
    assert imported_routed.routing is not None
    assert imported_routed.routing.rule_name == "Mature / Intimate"
    assert imported_routed.routing.rule_id is None
    assert imported_routed.routing.sticky_cooldown_remaining == 0
