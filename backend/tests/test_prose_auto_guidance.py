"""Tests for Prose Variety Auto Mode, snoozes, circuit breaker, and effectiveness attribution."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.db.repository import CantinaRepository
from app.routers.campaign_routes.prose_diagnostics_routes import (
    attach_delta_prose_variety_summary,
)
from app.schemas.character import (
    BaselinePsyche,
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
)
from app.schemas.prose_diagnostics import (
    AppliedProseHintRecord,
    ProseAutoSensitivity,
    ProseAutoSnoozeRecord,
)
from app.schemas.turn import (
    CampaignRecord,
    CampaignStateBundle,
    CampaignTurnDelta,
    CampaignWorldSettings,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.schemas.world import LocationNode, LocationNodeDraft
from app.services.prose_auto_guidance import (
    AUTO_GUIDANCE_MAX_CHARS,
    AUTO_GUIDANCE_MAX_HINTS,
    build_prose_variety_summary,
)
from app.services.prose_diagnostics import analyze_campaign_prose
from app.services.prose_diagnostics_impact import evaluate_applied_hints_against_prose
from tests.factories import seed_character, seed_world


def _turn(
    turn_id: str,
    depth: int,
    prose: str,
    *,
    parent_id: str | None = None,
    prose_guidance: str | None = None,
    applied_hints: list[AppliedProseHintRecord] | None = None,
) -> TurnNodeRecord:
    return TurnNodeRecord(
        id=turn_id,
        campaign_id="camp_auto",
        parent_turn_id=parent_id,
        depth_index=depth,
        user_message=f"Action {depth}",
        actor_id="char_kira",
        raw_prose=prose,
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(
            user_sentiment="neutral",
            subtext_interpretation="scene",
            spatial_intent="stay",
            prose_guidance=prose_guidance,
            applied_prose_hints=applied_hints or [],
        ),
        world_snapshot=WorldStateSnapshot(
            turn_id=turn_id,
            world_timestamp="2094-11-14 23:00",
            active_location_id="loc_bar",
        ),
        character_state=CharacterStateSnapshot(
            turn_id=turn_id,
            character_id="char_kira",
            current_location_id="loc_bar",
            mood_label="Calm",
            active_want="Watch",
            active_plan="Observe",
        ),
        created_at="2026-01-01T00:00:00Z",
    )


def _bundle(
    turns: list[TurnNodeRecord],
    *,
    auto_enabled: bool = True,
    sensitivity: ProseAutoSensitivity = "balanced",
    snoozes: list[ProseAutoSnoozeRecord] | None = None,
) -> CampaignStateBundle:
    loc = LocationNode(
        id="loc_bar",
        world_id="w_1",
        name="Afterlife Lounge",
        summary="Dim bar.",
        description="Chrome counter.",
        is_starting_location=True,
        is_hub=True,
    )
    char = CharacterRecord(
        id="char_kira",
        world_id="w_1",
        name="Kira Vance",
        tagline="Fixer",
        core_persona="Sharp.",
        baseline_psyche=BaselinePsyche(
            core_drive="Survive",
            core_fear="Exposure",
            default_want="Watch",
            default_plan="Stay quiet",
        ),
        created_at="2026-01-01T00:00:00Z",
    )
    return CampaignStateBundle(
        campaign=CampaignRecord(
            id="camp_auto",
            name="Auto Test",
            world_id="w_1",
            character_id="char_kira",
            active_leaf_turn_id=turns[-1].id if turns else None,
            world_settings=CampaignWorldSettings(
                prose_auto_guidance_enabled=auto_enabled,
                prose_auto_sensitivity=sensitivity,
                prose_auto_snoozes=snoozes or [],
            ),
            created_at="2026-01-01T00:00:00Z",
        ),
        active_branch_turns=turns,
        all_turn_nodes=turns,
        current_world_snapshot=turns[-1].world_snapshot,
        current_character_state=turns[-1].character_state,
        character_states={"char_kira": turns[-1].character_state},
        character_records={"char_kira": char},
        present_character_ids=["char_kira"],
        active_location=loc,
        neighbor_locations=[],
        visible_locations=[loc],
        episodic_chunks=[],
    )


def test_auto_mode_sensitivity_presets_and_hysteresis_release() -> None:
    t0 = _turn("t0", 0, "Opening seed.")
    t1 = _turn("t1", 1, "She let out a breath and checked the door.")
    t2 = _turn("t2", 2, "He checked the counter carefully.")
    t3 = _turn("t3", 3, "She let out a breath near the window.")

    # Balanced requires >=3 in last 5 -> not triggered on 2 hits
    bal_report = analyze_campaign_prose(_bundle([t0, t1, t2, t3], sensitivity="balanced"))
    assert bal_report.active_auto_hints == []

    # Strict requires >=2 in last 4 -> triggers on 2 hits
    strict_report = analyze_campaign_prose(_bundle([t0, t1, t2, t3], sensitivity="strict"))
    assert [h.hint_id for h in strict_report.active_auto_hints] == ["mannerism:breath_exhale"]

    # Balanced triggers once 3rd hit lands in last 5 turns
    t4 = _turn("t4", 4, "Another moment passed and she let out a breath.")
    bal_active = analyze_campaign_prose(_bundle([t0, t1, t2, t3, t4], sensitivity="balanced"))
    assert [h.hint_id for h in bal_active.active_auto_hints] == ["mannerism:breath_exhale"]

    # Hysteresis: 1 clean guided turn keeps hint active; 2 clean turns releases it (with <=1 hit in last 5)
    auto_rec = AppliedProseHintRecord(
        hint_id="mannerism:breath_exhale",
        category="mannerism",
        target_term="Breath & Sigh Tics",
        label="Breath & Sigh Tics",
        hint_text=bal_active.active_auto_hints[0].hint_text,
        source="auto",
        avoided_on_turn=True,
    )
    t5 = _turn("t5", 5, "She tapped the counter cleanly.", applied_hints=[auto_rec])
    t6 = _turn("t6", 6, "She slid the datapad across.", applied_hints=[auto_rec])
    t7 = _turn("t7", 7, "He nodded once and left.", applied_hints=[auto_rec])
    t8 = _turn("t8", 8, "Rain drummed on the awning.", applied_hints=[auto_rec])

    # After 1 clean turn (t5), still active via hysteresis (hits in t3, t4 are within last 5)
    mid = analyze_campaign_prose(_bundle([t0, t1, t2, t3, t4, t5], sensitivity="balanced"))
    assert any(h.hint_id == "mannerism:breath_exhale" for h in mid.active_auto_hints)

    # After 4 clean turns (t5..t8), hits in last 5 <= 1 and clean streak >= 2 -> released
    released = analyze_campaign_prose(
        _bundle([t0, t1, t2, t3, t4, t5, t6, t7, t8], sensitivity="balanced")
    )
    assert released.active_auto_hints == []


def test_auto_mode_cap_snooze_rewind_and_circuit_breaker() -> None:
    t0 = _turn("t0", 0, "Seed.")
    auto_breath = AppliedProseHintRecord(
        hint_id="mannerism:breath_exhale",
        category="mannerism",
        target_term="Breath & Sigh Tics",
        label="Breath & Sigh Tics",
        hint_text="Vary physical beats instead of repeating breath or sigh cues.",
        source="auto",
        avoided_on_turn=False,
    )
    # 4 consecutive auto-guided turns where breath_exhale still appears + 3 other heavy tics
    turns = [t0]
    for d in range(1, 5):
        turns.append(
            _turn(
                f"t{d}",
                d,
                (
                    "She let out a breath. Her jaw tightened and knuckles whitened. "
                    "Her eyes narrowed in the heavy silence. Slowly she turned away."
                ),
                parent_id=turns[-1].id,
                prose_guidance=auto_breath.hint_text,
                applied_hints=[auto_breath],
            )
        )

    report = analyze_campaign_prose(_bundle(turns, sensitivity="balanced"))
    # breath_exhale tripped circuit breaker (5-turn cooldown) -> excluded from active_auto_hints
    assert "mannerism:breath_exhale" in report.cooldown_hint_ids
    assert all(h.hint_id != "mannerism:breath_exhale" for h in report.active_auto_hints)
    assert len(report.active_auto_hints) <= AUTO_GUIDANCE_MAX_HINTS
    joined_len = sum(len(h.hint_text) for h in report.active_auto_hints) + max(
        0, len(report.active_auto_hints) - 1
    )
    assert joined_len <= AUTO_GUIDANCE_MAX_CHARS

    # Impact ledger marks breath_exhale as cooldown / low_effect
    impacts_by_id = {item.hint_id: item for item in report.guidance_impacts}
    assert impacts_by_id["mannerism:breath_exhale"].status == "cooldown"
    assert impacts_by_id["mannerism:breath_exhale"].verdict == "low_effect"
    assert impacts_by_id["mannerism:breath_exhale"].cooldown_remaining_turns == 5

    # Snooze active at depth 4 hides jaw_tension; rewinding to depth 3 ignores future snooze at depth 4
    snoozed_bundle = _bundle(
        turns,
        snoozes=[
            ProseAutoSnoozeRecord(
                hint_id="mannerism:jaw_tension",
                label="Jaw & Knuckle Tension",
                snoozed_at_depth=4,
                snooze_turns=10,
            )
        ],
    )
    snoozed_report = analyze_campaign_prose(snoozed_bundle)
    assert all(h.hint_id != "mannerism:jaw_tension" for h in snoozed_report.active_auto_hints)

    rewound_report = analyze_campaign_prose(snoozed_bundle, leaf_turn_id="t3")
    assert len(rewound_report.snoozed_hints) == 0


def test_evaluate_applied_hints_and_trend_effectiveness_verdicts() -> None:
    hints = [
        AppliedProseHintRecord(
            hint_id="mannerism:breath_exhale",
            category="mannerism",
            target_term="Breath & Sigh Tics",
            label="Breath & Sigh Tics",
            hint_text="Vary physical beats.",
            source="auto",
            avoided_on_turn=None,
        ),
        AppliedProseHintRecord(
            hint_id="phrase:amber_glow",
            category="phrase",
            target_term="amber glow",
            label="'amber glow'",
            hint_text="Vary imagery instead of reusing 'amber glow'.",
            source="manual",
            avoided_on_turn=None,
        ),
        AppliedProseHintRecord(
            hint_id="opener:the_corridor",
            category="opener",
            target_term="the corridor",
            label="Opener 'the corridor'",
            hint_text="Vary sentence openings.",
            source="manual",
            avoided_on_turn=None,
        ),
        AppliedProseHintRecord(
            hint_id="diversity:low_mattr",
            category="diversity",
            target_term="vocabulary",
            label="Low lexical variety",
            hint_text="Use crisper verbs.",
            source="manual",
            avoided_on_turn=None,
        ),
    ]
    evaluated = evaluate_applied_hints_against_prose(
        hints,
        'She let out a breath beneath the amber glow. "The corridor is quiet," she said.',
    )
    by_id = {h.hint_id: h for h in evaluated}
    assert by_id["mannerism:breath_exhale"].avoided_on_turn is False
    assert by_id["phrase:amber_glow"].avoided_on_turn is False
    # Quoted dialogue opener must NOT trigger non-dialogue opener match
    assert by_id["opener:the_corridor"].avoided_on_turn is True
    assert by_id["diversity:low_mattr"].avoided_on_turn is None

    # Build a before -> after recovery sequence (3 hits before, 0 hits on 2 guided turns after)
    t0 = _turn("t0", 0, "Seed.")
    t1 = _turn("t1", 1, "She let out a breath in the alley.")
    t2 = _turn("t2", 2, "He let out a breath at the bar.")
    t3 = _turn("t3", 3, "Kira let out a breath and turned.")
    guided_clean = AppliedProseHintRecord(
        hint_id="mannerism:breath_exhale",
        category="mannerism",
        target_term="Breath & Sigh Tics",
        label="Breath & Sigh Tics",
        hint_text="Vary physical beats.",
        source="manual",
        avoided_on_turn=True,
    )
    t4 = _turn(
        "t4",
        4,
        "Kira checked the lock and stepped outside.",
        prose_guidance="Vary physical beats.",
        applied_hints=[guided_clean],
    )
    t5 = _turn(
        "t5",
        5,
        "She tapped the glass and ordered tea.",
        prose_guidance="Vary physical beats.",
        applied_hints=[guided_clean],
    )
    report = analyze_campaign_prose(_bundle([t0, t1, t2, t3, t4, t5], auto_enabled=False))
    assert len(report.turn_trend) == 5
    assert report.turn_trend[3].has_manual_guidance is True
    assert "mannerism:breath_exhale" in report.turn_trend[3].avoided_hint_ids
    impacts = {i.hint_id: i for i in report.guidance_impacts}
    assert impacts["mannerism:breath_exhale"].before_hits == 3
    assert impacts["mannerism:breath_exhale"].after_hits == 0
    assert impacts["mannerism:breath_exhale"].verdict == "effective"


def test_world_settings_patch_snooze_unmute_spoof_guard_and_delta_summary(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("prose_auto_api")
    world = seed_world(
        repo,
        owner_id=user_id,
        name="Auto World",
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Docking Bay",
                summary="Metal bay.",
                description="Steel floor.",
                is_starting_location=True,
                is_hub=True,
            )
        ],
    )
    char = seed_character(repo, owner_id=user_id, world_id=world.id, name="Reyes")
    campaign = repo.create_campaign(
        name="Auto Camp", world_id=world.id, character_id=char.id, owner_id=user_id
    )

    bundle0 = repo.get_campaign_state_bundle(campaign.id, owner_id=user_id)
    parent = bundle0.active_branch_turns[0]
    for depth in range(1, 4):
        parent = repo.save_turn_node(
            turn_id=f"auto_t_{depth}",
            campaign_id=campaign.id,
            parent_turn_id=parent.id,
            depth_index=depth,
            user_message=f"Turn {depth}",
            actor_id=char.id,
            raw_prose="Reyes let out a breath and watched the rain.",
            cognition=CognitionBlock(),
            pre_turn=PreTurnAnalysis(
                user_sentiment="neutral",
                subtext_interpretation="beat",
                spatial_intent="stay",
            ),
            world_snapshot=parent.world_snapshot.model_copy(update={"turn_id": f"auto_t_{depth}"}),
            character_state=parent.character_state.model_copy(update={"turn_id": f"auto_t_{depth}"}),
            recalled_items=[],
        )

    # Enable Auto Mode via PATCH /world-settings
    res_enable = client.patch(
        f"/api/campaigns/{campaign.id}/world-settings",
        headers=headers,
        json={"prose_auto_guidance_enabled": True, "prose_auto_sensitivity": "balanced"},
    )
    assert res_enable.status_code == 200
    bundle_data = res_enable.json()
    summary = bundle_data["prose_variety_summary"]
    assert summary["auto_mode_enabled"] is True
    assert any(h["hint_id"] == "mannerism:breath_exhale" for h in summary["active_auto_hints"])

    # Omitted prose_auto_* fields in a subsequent WorldInspector-style PATCH must NOT clobber settings
    res_preserve = client.patch(
        f"/api/campaigns/{campaign.id}/world-settings",
        headers=headers,
        json={"describe_on_first_visit": False},
    )
    assert res_preserve.status_code == 200
    assert res_preserve.json()["campaign"]["world_settings"]["prose_auto_guidance_enabled"] is True

    # Add snooze and verify summary excludes snoozed hint
    res_snooze = client.patch(
        f"/api/campaigns/{campaign.id}/world-settings",
        headers=headers,
        json={
            "add_prose_auto_snooze": {
                "hint_id": "mannerism:breath_exhale",
                "label": "Breath & Sigh Tics",
                "snoozed_at_depth": 3,
                "snooze_turns": 10,
            }
        },
    )
    assert res_snooze.status_code == 200
    snoozed_active_ids = [
        h["hint_id"]
        for h in res_snooze.json()["prose_variety_summary"]["active_auto_hints"]
    ]
    assert "mannerism:breath_exhale" not in snoozed_active_ids
    assert "mannerism:breath_exhale" in res_snooze.json()["prose_variety_summary"]["snoozed_hint_ids"]

    # Unmute brings it back
    res_unmute = client.patch(
        f"/api/campaigns/{campaign.id}/world-settings",
        headers=headers,
        json={"remove_prose_auto_snooze_hint_id": "mannerism:breath_exhale"},
    )
    assert res_unmute.status_code == 200
    assert any(
        h["hint_id"] == "mannerism:breath_exhale"
        for h in res_unmute.json()["prose_variety_summary"]["active_auto_hints"]
    )

    # GET /state includes prose_variety_summary
    res_state = client.get(f"/api/campaigns/{campaign.id}/state", headers=headers)
    assert res_state.status_code == 200
    assert res_state.json()["prose_variety_summary"]["auto_mode_enabled"] is True

    # Slim CampaignTurnDelta attachment works with in-memory turns
    full_bundle = repo.get_campaign_state_bundle(campaign.id, owner_id=user_id)
    delta = CampaignTurnDelta(
        campaign=full_bundle.campaign,
        turn=full_bundle.active_branch_turns[-1],
        current_world_snapshot=full_bundle.current_world_snapshot,
        current_character_state=full_bundle.current_character_state,
        character_states=full_bundle.character_states,
        character_records=full_bundle.character_records,
        present_character_ids=full_bundle.present_character_ids,
        active_location=full_bundle.active_location,
        neighbor_locations=full_bundle.neighbor_locations,
        visible_locations=full_bundle.visible_locations,
        episodic_chunks=full_bundle.episodic_chunks,
    )
    attached = attach_delta_prose_variety_summary(
        delta, branch_turns=full_bundle.active_branch_turns
    )
    assert attached.prose_variety_summary is not None
    assert attached.prose_variety_summary.auto_mode_enabled is True
    assert build_prose_variety_summary(full_bundle).auto_mode_enabled is True

    # Ingress sanitization resets spoofed avoided_on_turn to None and drops when prose_guidance is absent
    from app.routers.campaign_routes.turn_exec.context_setup import _sanitize_applied_prose_hints

    spoofed = [
        AppliedProseHintRecord(
            hint_id="mannerism:breath_exhale",
            category="mannerism",
            target_term="Breath & Sigh Tics",
            label="Breath & Sigh Tics",
            hint_text="Vary physical beats.",
            source="manual",
            avoided_on_turn=True,
        )
    ]
    assert _sanitize_applied_prose_hints(spoofed, None) == []
    sanitized = _sanitize_applied_prose_hints(spoofed, "Vary physical beats.")
    assert len(sanitized) == 1
    assert sanitized[0].avoided_on_turn is None

    # Subtree delete returns updated prose_variety_summary
    res_del = client.post(
        f"/api/campaigns/{campaign.id}/turns/auto_t_3/delete-subtree",
        headers=headers,
        json={"scope": "subtree"},
    )
    assert res_del.status_code == 200
    assert res_del.json()["prose_variety_summary"]["analyzed_turn_count"] == 2
    assert res_del.json()["prose_variety_summary"]["overall_status"] == "insufficient_data"
