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


def test_gentle_recency_gate_breaker_recovery_impacts_and_validation(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    import pytest
    from pydantic import ValidationError

    from app.schemas.turn import TurnSubmitRequest

    # Gentle needs >=4 in last 6 turns; balanced fails when recency gate (last 2 turns) is clean
    t0 = _turn("t0", 0, "Seed.")
    t1 = _turn("t1", 1, "She let out a breath by the door.")
    t2 = _turn("t2", 2, "He let out a breath near the table.")
    t3 = _turn("t3", 3, "Kira let out a breath in the hall.")
    t4 = _turn("t4", 4, "Rain tapped the shutters.")
    t5 = _turn("t5", 5, "Boots clicked along the steel catwalk.")

    # 3 hits in t1..t3, 2 clean in t4..t5 -> window_hits == 3 in last 5, hit_last_two == False -> Balanced MUST NOT activate
    recency_blocked = analyze_campaign_prose(_bundle([t0, t1, t2, t3, t4, t5], sensitivity="balanced"))
    assert recency_blocked.active_auto_hints == []

    # Gentle with 3 hits does not activate; 4th hit in last 6 activates gentle
    t6 = _turn("t6", 6, "She let out a breath and checked the lock.")
    gentle_inactive = analyze_campaign_prose(
        _bundle([t0, t1, t2, t3, t4], sensitivity="gentle")
    )
    assert gentle_inactive.active_auto_hints == []
    gentle_active = analyze_campaign_prose(
        _bundle([t0, t1, t2, t3, t4, t5, t6], sensitivity="gentle")
    )
    assert [h.hint_id for h in gentle_active.active_auto_hints] == ["mannerism:breath_exhale"]

    # Circuit breaker negative & recovery: 2/4 guided hits does NOT trip; after a trip, 5 unguided turns clear cooldown
    hit_rec = AppliedProseHintRecord(
        hint_id="mannerism:breath_exhale",
        category="mannerism",
        target_term="Breath & Sigh Tics",
        label="Breath & Sigh Tics",
        hint_text="Vary physical beats instead of repeating breath or sigh cues.",
        source="auto",
        avoided_on_turn=False,
    )
    clean_rec = hit_rec.model_copy(update={"avoided_on_turn": True})
    no_trip_turns = [
        t0,
        _turn("nt1", 1, "She let out a breath.", applied_hints=[hit_rec]),
        _turn("nt2", 2, "Quiet room.", applied_hints=[clean_rec]),
        _turn("nt3", 3, "He checked the latch.", applied_hints=[clean_rec]),
        _turn("nt4", 4, "Kira let out a breath.", applied_hints=[hit_rec]),
    ]
    no_trip_report = analyze_campaign_prose(_bundle(no_trip_turns, sensitivity="balanced"))
    assert "mannerism:breath_exhale" not in no_trip_report.cooldown_hint_ids

    tripped_turns = [
        t0,
        _turn("cb1", 1, "She let out a breath.", applied_hints=[hit_rec]),
        _turn("cb2", 2, "He let out a breath.", applied_hints=[hit_rec]),
        _turn("cb3", 3, "Quiet beat.", applied_hints=[clean_rec]),
        _turn("cb4", 4, "Kira let out a breath.", applied_hints=[hit_rec]),
    ]
    # Add 5 unguided turns after cb4 (cb5..cb9) so 5-turn cooldown expires at active_gen_idx == 8 (8 - 3 >= 5)
    for idx in range(5, 10):
        tripped_turns.append(_turn(f"cb{idx}", idx, "She let out a breath in the alley."))
    recovered = analyze_campaign_prose(_bundle(tripped_turns, sensitivity="balanced"))
    assert "mannerism:breath_exhale" not in recovered.cooldown_hint_ids
    assert any(h.hint_id == "mannerism:breath_exhale" for h in recovered.active_auto_hints)

    # Impact verdicts: evaluating (< 2 after turns), improving (15%-49% reduction), zero-baseline (effective & low_effect)
    eval_turn = _turn("ev4", 4, "Stepped outside.", applied_hints=[clean_rec])
    eval_rep = analyze_campaign_prose(_bundle([t0, t1, t2, t3, eval_turn], auto_enabled=False))
    eval_imp = {i.hint_id: i for i in eval_rep.guidance_impacts}["mannerism:breath_exhale"]
    assert eval_imp.verdict == "evaluating"

    # 3 hits in 3 before turns (1.0/turn) -> 2 hits in 4 after turns (0.50/turn, 50% -> effective) vs 2 hits in 3 after turns (0.67/turn, 33% -> improving)
    imp_turns = [
        t0,
        _turn("im1", 1, "She let out a breath."),
        _turn("im2", 2, "He let out a breath."),
        _turn("im3", 3, "Kira let out a breath."),
        _turn("im4", 4, "She let out a breath.", applied_hints=[hit_rec]),
        _turn("im5", 5, "Quiet rain."),
        _turn("im6", 6, "Kira let out a breath."),
    ]
    imp_rep = analyze_campaign_prose(_bundle(imp_turns, auto_enabled=False))
    imp_item = {i.hint_id: i for i in imp_rep.guidance_impacts}["mannerism:breath_exhale"]
    assert imp_item.verdict == "improving"

    zb_low_turns = [
        t0,
        _turn("z1", 1, "She let out a breath.", applied_hints=[hit_rec]),
        _turn("z2", 2, "He let out a breath.", applied_hints=[hit_rec]),
        _turn("z3", 3, "Quiet doorway."),
    ]
    zb_low_rep = analyze_campaign_prose(_bundle(zb_low_turns, auto_enabled=False))
    assert {i.hint_id: i for i in zb_low_rep.guidance_impacts}["mannerism:breath_exhale"].verdict == "low_effect"

    zb_eff_turns = [
        t0,
        _turn("ze1", 1, "Quiet room.", applied_hints=[clean_rec]),
        _turn("ze2", 2, "Rain outside.", applied_hints=[clean_rec]),
        _turn("ze3", 3, "Footsteps faded."),
    ]
    zb_eff_rep = analyze_campaign_prose(_bundle(zb_eff_turns, auto_enabled=False))
    assert {i.hint_id: i for i in zb_eff_rep.guidance_impacts}["mannerism:breath_exhale"].verdict == "effective"

    # Defect 4 regression: snoozed mannerism absent from current patterns keeps category == "mannerism" & counts hits
    snoozed_man_turns = [
        t0,
        _turn("sm1", 1, "Her jaw tightened once."),
        _turn("sm2", 2, "Quiet glass on the table."),
        _turn("sm3", 3, "Storm outside."),
    ]
    snoozed_man_rep = analyze_campaign_prose(
        _bundle(
            snoozed_man_turns,
            auto_enabled=True,
            snoozes=[
                ProseAutoSnoozeRecord(
                    hint_id="mannerism:jaw_tension",
                    label="Jaw & Knuckle Tension",
                    snoozed_at_depth=3,
                    snooze_turns=10,
                )
            ],
        )
    )
    sm_imp = {i.hint_id: i for i in snoozed_man_rep.guidance_impacts}["mannerism:jaw_tension"]
    assert sm_imp.category == "mannerism"
    assert sm_imp.before_hits >= 1
    assert sm_imp.status == "snoozed"

    # Input validation bounds
    with pytest.raises(ValidationError):
        TurnSubmitRequest(
            user_message="Hi",
            applied_prose_hints=[clean_rec.model_copy(update={"hint_id": f"phrase:p_{i}"}) for i in range(13)],
        )

    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("prose_bounds_api")
    w = seed_world(
        repo,
        owner_id=user_id,
        name="Bounds World",
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Dock",
                summary="Dock",
                description="Bay",
                is_starting_location=True,
            )
        ],
    )
    c = seed_character(repo, owner_id=user_id, world_id=w.id, name="Vex")
    camp = repo.create_campaign(name="Bounds Camp", world_id=w.id, character_id=c.id, owner_id=user_id)
    bad_snooze = client.patch(
        f"/api/campaigns/{camp.id}/world-settings",
        headers=headers,
        json={
            "add_prose_auto_snooze": {
                "hint_id": "phrase:bad",
                "label": "Bad",
                "snoozed_at_depth": 1,
                "snooze_turns": 51,
            }
        },
    )
    assert bad_snooze.status_code == 422
    too_many = client.patch(
        f"/api/campaigns/{camp.id}/world-settings",
        headers=headers,
        json={
            "prose_auto_snoozes": [
                {"hint_id": f"phrase:p{i}", "label": "P", "snoozed_at_depth": 1, "snooze_turns": 10}
                for i in range(31)
            ]
        },
    )
    assert too_many.status_code == 422


def test_turn_trend_retains_resolved_tracked_patterns_and_ignores_diversity() -> None:
    """Verify W9: resolved applied_prose_hints keep pre-resolution hit bars in turn_trend."""
    t0 = _turn("t0", 0, "Seed.")
    resolved_hint = AppliedProseHintRecord(
        hint_id="mannerism:jaw_tension",
        category="mannerism",
        target_term="Jaw & Knuckle Tension",
        label="Jaw & Knuckle Tension",
        hint_text="Use varied body-language reactions.",
        source="manual",
        avoided_on_turn=True,
    )
    resolved_phrase_hint = AppliedProseHintRecord(
        hint_id="phrase:amber_neon",
        category="phrase",
        target_term="",
        label="'amber neon'",
        hint_text="Vary imagery instead of reusing 'amber neon'.",
        source="manual",
        avoided_on_turn=True,
    )
    diversity_hint = AppliedProseHintRecord(
        hint_id="diversity:low_mattr",
        category="diversity",
        target_term="vocabulary",
        label="Low lexical variety",
        hint_text="Use crisper verbs.",
        source="manual",
        avoided_on_turn=None,
    )
    turns = [
        t0,
        _turn("t1", 1, "Her jaw tightened under amber neon."),
        _turn(
            "t2",
            2,
            "She stepped into the hallway quietly.",
            applied_hints=[resolved_hint, resolved_phrase_hint, diversity_hint],
        ),
        _turn("t3", 3, "Rain tapped steadily against the windowpane."),
        _turn("t4", 4, "A kettle hissed softly near the hearth."),
        _turn("t5", 5, "Footsteps echoed along the stone corridor."),
    ]
    # Window=5 covers t1..t5: only 1 hit in t1 (<2 turns), so neither is an active finding anymore,
    # yet tracked hints in t2 (including empty target_term phrase fallback) keep t1's hit bars while status stays "resolved".
    report = analyze_campaign_prose(_bundle(turns, auto_enabled=False), window=5)
    assert report.mannerism_hits == []
    assert report.repeated_phrases == []
    impact_map = {item.hint_id: item for item in report.guidance_impacts}
    assert impact_map["mannerism:jaw_tension"].status == "resolved"
    assert impact_map["phrase:amber_neon"].status == "resolved"
    trend_by_depth = {pt.depth_index: pt for pt in report.turn_trend}
    assert trend_by_depth[1].hit_count >= 2
    assert trend_by_depth[2].hit_count == 0
    assert trend_by_depth[3].hit_count == 0


def test_actor_scoped_hysteresis_breaker_and_impact_across_interleaved_actors() -> None:
    """Interleaved __solo__/other-character turns must not leak hints, break hysteresis, or reset breaker."""
    t0 = _turn("t0", 0, "Seed.")
    auto_kira = AppliedProseHintRecord(
        hint_id="mannerism:breath_exhale",
        category="mannerism",
        target_term="Breath & Sigh Tics",
        label="Breath & Sigh Tics",
        hint_text="Vary physical beats.",
        source="auto",
        avoided_on_turn=False,
        scoped_actor_ids=["char_kira"],
    )

    def _solo(tid: str, depth: int, prose: str, parent_id: str) -> TurnNodeRecord:
        return _turn(tid, depth, prose, parent_id=parent_id).model_copy(
            update={"actor_id": "__solo__"}
        )

    # 3 Kira hits + 2 interleaved solo turns + 1 clean Kira turn -> still active via Kira-scoped hysteresis
    turns = [
        t0,
        _turn("t1", 1, "She let out a breath.", parent_id="t0"),
        _solo("t2", 2, "You walk across the bay.", parent_id="t1"),
        _turn("t3", 3, "Quietly, she let out a breath again.", parent_id="t2"),
        _solo("t4", 4, "Rain patters outside.", parent_id="t3"),
        _turn(
            "t5",
            5,
            "At the window, she let out a breath once more.",
            parent_id="t4",
            applied_hints=[auto_kira],
        ),
        _solo("t6", 6, "Footsteps echo down the stairs.", parent_id="t5"),
        _turn(
            "t7",
            7,
            "She tapped the brass ledger.",
            parent_id="t6",
            applied_hints=[auto_kira.model_copy(update={"avoided_on_turn": True})],
        ),
    ]
    bundle = _bundle(turns, sensitivity="balanced")
    # Even with char_kira present, t6 was __solo__ (not Kira); Kira only has 1 clean turn (t7) -> stays active!
    report = analyze_campaign_prose(bundle, window=20)
    assert [h.hint_id for h in report.active_auto_hints] == ["mannerism:breath_exhale"]
    assert report.active_auto_hints[0].scoped_actor_ids == ["char_kira"]

    # When Kira is NOT present in the active scene, live Composer preview hides Kira-only Auto hint
    away_bundle = bundle.model_copy(update={"present_character_ids": []})
    away_summary = build_prose_variety_summary(away_bundle)
    assert away_summary.active_auto_hints == []

    # Historical leaf inspection omits live present_character_ids pruning
    hist_report = analyze_campaign_prose(away_bundle, window=20, leaf_turn_id="t5")
    assert any(h.hint_id == "mannerism:breath_exhale" for h in hist_report.active_auto_hints)

    # Breaker test: 4 guided Kira failures separated by __solo__ turns STILL trip 5-turn cooldown!
    breaker_turns = [
        t0,
        _turn("b1", 1, "She let out a breath.", parent_id="t0", applied_hints=[auto_kira]),
        _solo("b2", 2, "You check the clock.", parent_id="b1"),
        _turn("b3", 3, "She let out a breath.", parent_id="b2", applied_hints=[auto_kira]),
        _solo("b4", 4, "You check the hallway.", parent_id="b3"),
        _turn("b5", 5, "She let out a breath.", parent_id="b4", applied_hints=[auto_kira]),
        _solo("b6", 6, "You check the door.", parent_id="b5"),
        _turn("b7", 7, "She let out a breath.", parent_id="b6", applied_hints=[auto_kira]),
    ]
    breaker_report = analyze_campaign_prose(_bundle(breaker_turns, sensitivity="balanced"))
    assert "mannerism:breath_exhale" in breaker_report.cooldown_hint_ids
    imp = next(i for i in breaker_report.guidance_impacts if i.hint_id == "mannerism:breath_exhale")
    # Impact before/after counts scoped to Kira's turns (4 Kira turns), not diluted by 3 __solo__ turns
    assert imp.after_turns == 4
    assert imp.after_hits == 4


def test_location_prop_exemption_and_character_card_stricter_bar() -> None:
    """Visited location/prop phrases are exempt from Auto; character-card traits require stricter bar + softer text."""
    from app.schemas.character import ItemInstance
    from app.schemas.world import LocationProp

    loc_visited = LocationNode(
        id="loc_bar",
        world_id="w_1",
        name="Afterlife Lounge",
        summary="A room with a brass grandfather clock.",
        description="Afternoon light falls over a wooden table. Rain streaks the glass bulletin board.",
        props=[
            LocationProp(id="p_vis", name="velvet ledger", note="Pinned beside the door", is_hidden=False),
            LocationProp(id="p_hid", name="secret dagger", note="Hidden", is_hidden=True),
        ],
        is_starting_location=True,
    )
    loc_unvisited = LocationNode(
        id="loc_unvisited",
        world_id="w_1",
        name="Far Attic",
        summary="Dusty attic.",
        description="Contains a dusty crystal chandelier.",
    )
    char = CharacterRecord(
        id="char_kira",
        world_id="w_1",
        name="Kira Vance",
        tagline="Fixer",
        core_persona="Sharp.",
        distinctive_features=["Hazel eyes"],
        quirks_flaws=["Fidgets with her cardigan sleeve"],
        equipped=[ItemInstance(id="i1", name="Worn canvas tote bag")],
        baseline_psyche=BaselinePsyche(
            core_drive="Survive",
            core_fear="Exposure",
            default_want="Watch",
            default_plan="Stay quiet",
        ),
        created_at="2026-01-01T00:00:00Z",
    )

    # 3 hits each in balanced (window=5, min_hits=3):
    # - "bulletin board" (visited loc contiguous phrase) -> exempt from Auto, still visible in manual repeated_phrases
    # - "crystal chandelier" (unvisited loc) -> NOT exempt!
    # - "secret dagger" (hidden unrevealed prop) -> NOT exempt!
    # - "afternoon glass" (two unrelated words from different sentences of loc.description) -> NOT falsely exempted!
    # - "cardigan sleeve" (character card) -> NOT triggered at 3 hits in balanced (needs 4 in 6)
    turns = [
        _turn("t0", 0, "Seed."),
        _turn("t1", 1, "She checked the bulletin board, crystal chandelier, secret dagger, afternoon glass, and cardigan sleeve."),
        _turn("t2", 2, "The bulletin board sat beneath the crystal chandelier with a secret dagger and afternoon glass near her cardigan sleeve."),
        _turn("t3", 3, "Past the bulletin board and crystal chandelier, the secret dagger glinted through afternoon glass beside her cardigan sleeve."),
        _turn("t4", 4, "Quiet rain tapped outside the lounge."),
    ]
    bundle = CampaignStateBundle(
        campaign=CampaignRecord(
            id="camp_auto",
            name="Auto Test",
            world_id="w_1",
            character_id="char_kira",
            active_leaf_turn_id="t4",
            world_settings=CampaignWorldSettings(
                prose_auto_guidance_enabled=True,
                prose_auto_sensitivity="balanced",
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
        active_location=loc_visited,
        neighbor_locations=[],
        visible_locations=[loc_visited, loc_unvisited],
        episodic_chunks=[],
    )
    rep_3 = analyze_campaign_prose(bundle, window=20)
    manual_phrases = {p.phrase for p in rep_3.repeated_phrases}
    assert "bulletin board" in manual_phrases
    assert "crystal chandelier" in manual_phrases
    assert "secret dagger" in manual_phrases
    assert "afternoon glass" in manual_phrases
    assert "cardigan sleeve" in manual_phrases

    auto_ids_3 = {h.hint_id for h in rep_3.active_auto_hints}
    assert "phrase:bulletin_board" not in auto_ids_3
    assert "phrase:crystal_chandelier" in auto_ids_3
    assert "phrase:secret_dagger" in auto_ids_3
    assert "phrase:afternoon_glass" in auto_ids_3
    assert "phrase:cardigan_sleev" not in auto_ids_3

    # 4th hit of "cardigan sleeves" (plural!) triggers character-card stricter bar (4/6) with soft framing
    turns_4 = [*turns, _turn("t5", 5, "She tugged her cardigan sleeves again.")]
    rep_4 = analyze_campaign_prose(
        bundle.model_copy(update={"active_branch_turns": turns_4, "all_turn_nodes": turns_4}),
        window=20,
    )
    card_hint = next(h for h in rep_4.active_auto_hints if h.hint_id == "phrase:cardigan_sleev")
    assert card_hint.is_character_card_term is True
    assert card_hint.hint_text.startswith("Give '")
    assert "rest on this beat" in card_hint.hint_text

    # Legacy unstemmed phrase snooze ("phrase:cardigan_sleeves") unmutes cleanly via canonical ID ("phrase:cardigan_sleev")
    from app.routers.campaign_routes.prose_diagnostics_routes import merge_prose_auto_snoozes
    from app.routers.campaign_routes.schemas_and_gate import CampaignWorldSettingsPatchRequest

    legacy_snooze = ProseAutoSnoozeRecord(
        hint_id="phrase:cardigan_sleeves",
        label="'cardigan sleeves'",
        snoozed_at_depth=2,
        snooze_turns=10,
    )
    after_unmute = merge_prose_auto_snoozes(
        [legacy_snooze],
        CampaignWorldSettingsPatchRequest(remove_prose_auto_snooze_hint_id="phrase:cardigan_sleev"),
    )
    assert after_unmute == []


