"""Unit and API integration tests for clean-room campaign prose repetition diagnostics."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.db.repository import CantinaRepository
from app.schemas.character import (
    BaselinePsyche,
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
)
from app.schemas.persona import PersonaCreatePayload, PersonaRecord
from app.schemas.turn import (
    CampaignRecord,
    CampaignStateBundle,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.schemas.world import LocationNode, LocationNodeDraft
from app.services.prose_diagnostics import analyze_campaign_prose, resolve_branch_prose_turns
from tests.factories import seed_character, seed_world


def _make_turn(
    *,
    turn_id: str,
    depth_index: int,
    raw_prose: str,
    parent_turn_id: str | None = None,
    user_message: str = "Player action.",
    actor_id: str = "char_kira",
    cognition_names: dict[str, str] | None = None,
) -> TurnNodeRecord:
    return TurnNodeRecord(
        id=turn_id,
        campaign_id="camp_diag",
        parent_turn_id=parent_turn_id,
        depth_index=depth_index,
        user_message=user_message,
        actor_id=actor_id,
        raw_prose=raw_prose,
        cognition=CognitionBlock(),
        cognition_character_names=cognition_names or {},
        pre_turn=PreTurnAnalysis(
            user_sentiment="neutral",
            subtext_interpretation="scene beat",
            spatial_intent="stay",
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
            active_want="Watch the room",
            active_plan="Stay alert",
        ),
        created_at="2026-01-01T00:00:00Z",
    )


def _make_bundle(
    turns: list[TurnNodeRecord],
    *,
    active_turns: list[TurnNodeRecord] | None = None,
    persona_name: str = "Deckard Zero",
) -> CampaignStateBundle:
    loc = LocationNode(
        id="loc_bar",
        world_id="w_1",
        name="Afterlife Lounge",
        summary="Dim chrome bar.",
        description="Neon light reflects on synth-oak tables.",
        is_starting_location=True,
    )
    char = CharacterRecord(
        id="char_kira",
        world_id="w_1",
        name="Kira Vance",
        tagline="Orbital fixer",
        core_persona="Sharp and guarded.",
        baseline_psyche=BaselinePsyche(
            core_drive="Survive",
            core_fear="Exposure",
            default_want="Hold the booth",
            default_plan="Observe everything",
        ),
        created_at="2026-01-01T00:00:00Z",
    )
    active = active_turns if active_turns is not None else turns
    leaf_id = active[-1].id if active else None
    persona = PersonaRecord(
        id="pers_1",
        owner_id="u_1",
        name=persona_name,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    return CampaignStateBundle(
        campaign=CampaignRecord(
            id="camp_diag",
            name="Diag Test",
            world_id="w_1",
            character_id="char_kira",
            persona_id="pers_1",
            persona_snapshot=persona,
            active_leaf_turn_id=leaf_id,
            created_at="2026-01-01T00:00:00Z",
        ),
        active_branch_turns=active,
        all_turn_nodes=turns,
        current_world_snapshot=active[-1].world_snapshot if active else WorldStateSnapshot(
            turn_id="t0", world_timestamp="2094-11-14 23:00", active_location_id="loc_bar"
        ),
        current_character_state=active[-1].character_state if active else CharacterStateSnapshot(
            turn_id="t0",
            character_id="char_kira",
            current_location_id="loc_bar",
            mood_label="Calm",
            active_want="Watch",
            active_plan="Observe",
        ),
        character_records={"char_kira": char},
        active_location=loc,
        neighbor_locations=[],
        visible_locations=[loc],
        episodic_chunks=[],
    )


def test_insufficient_data_and_turn0_user_message_exclusion() -> None:
    t0 = _make_turn(
        turn_id="t0",
        depth_index=0,
        raw_prose=(
            "Her jaw tightened as she let out a breath in the heavy silence. "
            "She felt the static hum across the docking floor. "
            "She felt the cold chrome rail beneath her palm."
        ),
    )
    t1 = _make_turn(
        turn_id="t1",
        depth_index=1,
        parent_turn_id="t0",
        user_message="Let out a breath! Let out a breath! She felt the door lock.",
        raw_prose="Dust spiraled beneath amber floodlights as mechanics wheeled an engine block past the bay.",
    )
    t2 = _make_turn(
        turn_id="t2",
        depth_index=2,
        parent_turn_id="t1",
        user_message="Eyes widened in disbelief.",
        raw_prose="Hydraulic valves hissed beside the cargo gantry while sparks rained over stacked alloy crates.",
    )
    bundle = _make_bundle([t0, t1, t2])
    report = analyze_campaign_prose(bundle, window=20)
    assert report.overall_status == "insufficient_data"
    assert report.analyzed_turn_count == 2
    assert report.repeated_phrases == []
    assert report.mannerism_hits == []
    assert report.sentence_openers == []


def test_clean_varied_prose_and_proper_noun_immunity() -> None:
    t0 = _make_turn(turn_id="t0", depth_index=0, raw_prose="Seed intro text.")
    t1 = _make_turn(
        turn_id="t1",
        depth_index=1,
        parent_turn_id="t0",
        raw_prose=(
            'Kira Vance checked the freight manifest beside Afterlife Lounge while Deckard Zero watched the rain. '
            '"Schedule the courier flight before dawn," Detective Reyes ordered from the stairwell. '
            "Copper condensation traced slow channels down the reinforced viewport."
        ),
        cognition_names={"char_other": "Detective Reyes"},
    )
    t2 = _make_turn(
        turn_id="t2",
        depth_index=2,
        parent_turn_id="t1",
        raw_prose=(
            'Inside Afterlife Lounge, Kira Vance slid an encrypted ledger toward Deckard Zero across scarred fiberglass. '
            '"Tell Detective Reyes we already cleared customs," she added quietly. '
            "Sodium lamps hummed above crates of orbital gyroscope parts."
        ),
        cognition_names={"char_other": "Detective Reyes"},
    )
    t3 = _make_turn(
        turn_id="t3",
        depth_index=3,
        parent_turn_id="t2",
        raw_prose=(
            'Across Afterlife Lounge, Kira Vance flagged down a porter while Deckard Zero pocketed the brass token. '
            '"Nobody leaves without a stamp," Detective Reyes warned near the turnstile. '
            "Steam billowed from an auxiliary exhaust duct above the catwalk."
        ),
        cognition_names={"char_other": "Detective Reyes"},
    )
    report = analyze_campaign_prose(_make_bundle([t0, t1, t2, t3]), window=20)
    assert report.analyzed_turn_count == 3
    assert report.overall_status == "clean"
    assert report.repeated_phrases == []
    assert report.mannerism_hits == []
    assert report.sentence_openers == []
    assert 0.0 < report.lexical_diversity_mattr <= 1.0


def test_detects_phrases_subsumption_mannerisms_openers_and_caps_turn_size() -> None:
    t0 = _make_turn(turn_id="t0", depth_index=0, raw_prose="Opening seed.")
    t1 = _make_turn(
        turn_id="t1",
        depth_index=1,
        parent_turn_id="t0",
        actor_id="char_kira",
        raw_prose=(
            'The corridor hummed with ozone tension as Dr. Hale unlocked the hatch. '
            'The corridor smelled faintly of burned solder and rainwater. '
            '"Wait here," she whispered. Her gaze flickered as static hummed across the deck. '
            "Below murmur of voices nothing stirred inside."
        ),
    )
    t2 = _make_turn(
        turn_id="t2",
        depth_index=2,
        parent_turn_id="t1",
        actor_id="char_kira",
        raw_prose=(
            "The corridor echoed with distant magnetic locks. "
            "She let out a breath while static hummed through the broken intercom relay. "
            "Her eyes widened behind cracked lenses as static hummed across the hull."
        ),
    )
    t3 = _make_turn(
        turn_id="t3",
        depth_index=3,
        parent_turn_id="t2",
        actor_id="__narrator__",
        raw_prose=(
            "The corridor felt narrower below flickering sodium bulbs. "
            "Heavy neon light bathed the broken intercom relay in crimson glare. "
            "She let out a breath as her gaze lingered on the rusted bolt near the broken intercom relay. "
            '"Hold the door," she said twice.'
        ),
    )
    # Include an oversized >20,000 char tail on turn 4 with a repeated cliché past the cap
    # to confirm truncation enforces bounded work and suppresses tail false hits.
    tail_noise = (" uniquechunk " * 2200) + " cold knot. cold knot. cold knot. cold knot."
    t4 = _make_turn(
        turn_id="t4",
        depth_index=4,
        parent_turn_id="t3",
        actor_id="char_kira",
        raw_prose=(
            "The corridor shook beneath thruster wash as dust spilled from steel ribs. "
            "Static hummed loudly inside the broken intercom relay. "
            '"Below the deck!" "Look outside!" "Stay down!" '
            + tail_noise
        ),
    )

    report = analyze_campaign_prose(_make_bundle([t0, t1, t2, t3, t4]), window=20)
    assert report.analyzed_turn_count == 4
    assert report.overall_status == "elevated"
    assert report.total_words < 2000

    # Subsumption keeps longer "broken intercom relay" rather than standalone sub-bigram if subsumed
    phrases_map = {item.phrase: item for item in report.repeated_phrases}
    assert "broken intercom relay" in phrases_map
    assert "intercom relay" not in phrases_map
    assert phrases_map["broken intercom relay"].hint_text
    assert len(phrases_map["broken intercom relay"].sample_snippet) <= 140

    # Mannerism token-sequence matcher finds breath_exhale & gaze_eyes, NOT "Below murmur" substring false positive
    man_map = {item.family_id: item for item in report.mannerism_hits}
    assert "breath_exhale" in man_map
    assert "gaze_eyes" in man_map
    assert "voice_hush" not in man_map
    assert "shiver_spine" not in man_map
    assert man_map["breath_exhale"].speaker_names == ["Kira Vance", "Narrator"]
    assert man_map["breath_exhale"].hint_text

    # Sentence opener detects "the corridor" while ignoring quoted dialogue starters
    openers_map = {item.opener: item for item in report.sentence_openers}
    assert "the corridor" in openers_map
    assert openers_map["the corridor"].hint_text
    assert len(report.corrective_hints) >= 3
    assert all(len(h.hint_text) <= 160 for h in report.corrective_hints)


def test_branch_scoping_historical_leaf_and_cycle_guard() -> None:
    t0 = _make_turn(turn_id="t0", depth_index=0, raw_prose="Root seed.")
    t1 = _make_turn(
        turn_id="t1",
        depth_index=1,
        parent_turn_id="t0",
        raw_prose="Rain soaked the pier planks while lantern light rippled across dark tidewater.",
    )
    # Main branch t2/t3 remain varied and clean
    t2_main = _make_turn(
        turn_id="t2_main",
        depth_index=2,
        parent_turn_id="t1",
        raw_prose="Gulls wheeled overhead as diesel trawlers idled along the concrete seawall.",
    )
    t3_main = _make_turn(
        turn_id="t3_main",
        depth_index=3,
        parent_turn_id="t2_main",
        raw_prose="Inspectors tallied zinc canisters under canvas awnings before curfew.",
    )
    # Alternate dead-end branch has heavy cliché spam
    t2_alt = _make_turn(
        turn_id="t2_alt",
        depth_index=2,
        parent_turn_id="t1",
        raw_prose="She let out a breath and jaw tightened over the broken neon sign.",
    )
    t3_alt = _make_turn(
        turn_id="t3_alt",
        depth_index=3,
        parent_turn_id="t2_alt",
        raw_prose="He let out a breath and jaw tightened near the broken neon sign.",
    )

    bundle = _make_bundle(
        [t0, t1, t2_main, t3_main, t2_alt, t3_alt],
        active_turns=[t0, t1, t2_main, t3_main],
    )
    # Main branch ignores alternate branch clichés
    main_report = analyze_campaign_prose(bundle, window=20)
    assert main_report.overall_status == "clean"
    assert main_report.mannerism_hits == []

    # Historical / alternate leaf inspection walks only that branch ancestor chain
    alt_report = analyze_campaign_prose(bundle, window=20, leaf_turn_id="t3_alt")
    assert alt_report.leaf_turn_id == "t3_alt"
    assert alt_report.analyzed_turn_count == 3
    assert any(h.family_id == "breath_exhale" for h in alt_report.mannerism_hits)

    # Cycle guard terminates cleanly if parent_turn_id links cyclically
    cyc_a = _make_turn(turn_id="cyc_a", depth_index=1, parent_turn_id="cyc_b", raw_prose="Turn A.")
    cyc_b = _make_turn(turn_id="cyc_b", depth_index=2, parent_turn_id="cyc_a", raw_prose="Turn B.")
    cyc_bundle = _make_bundle([cyc_a, cyc_b], active_turns=[cyc_a, cyc_b])
    leaf, resolved = resolve_branch_prose_turns(cyc_bundle, window=20, leaf_turn_id="cyc_b")
    assert leaf == "cyc_b"
    assert [t.id for t in resolved] == ["cyc_a", "cyc_b"]


def test_prose_diagnostics_http_route_ownership_and_bounds(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    client, repo, _ = api_env
    headers_a, user_a, _ = api_user_factory("prose_diag_owner")
    headers_b, _, _ = api_user_factory("prose_diag_other")

    world = seed_world(
        repo,
        owner_id=user_a,
        name="Vesper Station",
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Docking Concourse",
                summary="Orbital concourse.",
                description="Aluminum struts frame the dock.",
                is_starting_location=True,
            )
        ],
    )
    persona = repo.create_persona(
        PersonaCreatePayload(name="Vex Mercer", persona_bio="Pilot"),
        owner_id=user_a,
    )
    char = seed_character(repo, owner_id=user_a, world_id=world.id, name="Sora Lin")
    campaign = repo.create_campaign(
        name="Diagnostics API Test",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=user_a,
    )
    bundle0 = repo.get_campaign_state_bundle(campaign.id, owner_id=user_a)
    parent = bundle0.active_branch_turns[0]
    for depth in (1, 2, 3):
        parent = repo.save_turn_node(
            turn_id=f"diag_t_{depth}",
            campaign_id=campaign.id,
            parent_turn_id=parent.id,
            depth_index=depth,
            user_message=f"Turn {depth} action.",
            actor_id=char.id,
            raw_prose=(
                f"Turn {depth} unfolded slowly. Sora Lin let out a breath and watched her jaw tightened "
                "near the tarnished brass latch in quiet focus."
            ),
            cognition=CognitionBlock(),
            pre_turn=PreTurnAnalysis(
                user_sentiment="neutral",
                subtext_interpretation="beat",
                spatial_intent="stay",
            ),
            world_snapshot=parent.world_snapshot.model_copy(update={"turn_id": f"diag_t_{depth}"}),
            character_state=parent.character_state.model_copy(update={"turn_id": f"diag_t_{depth}"}),
            recalled_items=[],
        )

    # Owner gets 200 diagnostics with expected hits
    res_ok = client.get(
        f"/api/campaigns/{campaign.id}/prose-diagnostics",
        headers=headers_a,
        params={"window": 10},
    )
    assert res_ok.status_code == 200
    data = res_ok.json()
    assert data["campaign_id"] == campaign.id
    assert data["analyzed_turn_count"] == 3
    assert data["overall_status"] in ("mild", "elevated")
    assert any(m["family_id"] == "breath_exhale" for m in data["mannerism_hits"])
    assert not any("sora" in p["phrase"] or "vex" in p["phrase"] for p in data["repeated_phrases"])

    # Another user receives 404 (tenant isolation)
    res_foreign = client.get(
        f"/api/campaigns/{campaign.id}/prose-diagnostics",
        headers=headers_b,
    )
    assert res_foreign.status_code == 404

    # Unknown leaf_turn_id receives 404
    res_bad_turn = client.get(
        f"/api/campaigns/{campaign.id}/prose-diagnostics",
        headers=headers_a,
        params={"leaf_turn_id": "nonexistent_turn"},
    )
    assert res_bad_turn.status_code == 404

    # Valid historical leaf_turn_id inspects ancestor chain only
    res_hist = client.get(
        f"/api/campaigns/{campaign.id}/prose-diagnostics",
        headers=headers_a,
        params={"leaf_turn_id": "diag_t_2", "window": 10},
    )
    assert res_hist.status_code == 200
    hist_data = res_hist.json()
    assert hist_data["leaf_turn_id"] == "diag_t_2"
    assert hist_data["analyzed_turn_count"] == 2
    assert hist_data["overall_status"] == "insufficient_data"

    # Missing campaign_id receives 404
    res_missing_camp = client.get(
        "/api/campaigns/camp_does_not_exist/prose-diagnostics",
        headers=headers_a,
    )
    assert res_missing_camp.status_code == 404

    # Out-of-bounds window fails validation with 422
    assert (
        client.get(
            f"/api/campaigns/{campaign.id}/prose-diagnostics",
            headers=headers_a,
            params={"window": 3},
        ).status_code
        == 422
    )
    assert (
        client.get(
            f"/api/campaigns/{campaign.id}/prose-diagnostics",
            headers=headers_a,
            params={"window": 100},
        ).status_code
        == 422
    )

    # Confirm GET endpoint performed zero DB turn mutations
    assert len(repo.list_campaign_turn_nodes(campaign.id)) == 4


def test_arrival_exclusion_solo_speaker_abbreviations_dividers_and_low_mattr() -> None:
    t0 = _make_turn(turn_id="t0", depth_index=0, raw_prose="Seed.")
    arrival = _make_turn(
        turn_id="t_arr",
        depth_index=1,
        parent_turn_id="t0",
        actor_id="__arrival__",
        raw_prose="Travel waypoint arrive. Travel waypoint arrive. Travel waypoint arrive.",
    )
    t1 = _make_turn(
        turn_id="t1",
        depth_index=2,
        parent_turn_id="t_arr",
        actor_id="__solo__",
        raw_prose=(
            "Wait e.g. below, i.e. under mist.\n"
            "---\n"
            "They cleared their throat quietly before stepping away."
        ),
    )
    t2 = _make_turn(
        turn_id="t2",
        depth_index=3,
        parent_turn_id="t1",
        actor_id="__solo__",
        raw_prose=(
            "Someone cleared their throat once more as fog drifted past them."
        ),
    )
    # Build t3 with >=120 total tokens across stopwords so MATTR drops < 0.56 without phrase/opener/mannerism hits.
    low_var_words = ["i", "we", "he", "she", "it", "you", "they", "are", "was", "were", "can", "will", "do", "did", "has", "had"]
    t3_text = " ".join(low_var_words[(idx * 3 + idx // 16) % len(low_var_words)] for idx in range(130)) + "."
    t3 = _make_turn(
        turn_id="t3",
        depth_index=4,
        parent_turn_id="t2",
        actor_id="char_kira",
        raw_prose=t3_text,
    )
    report = analyze_campaign_prose(_make_bundle([t0, arrival, t1, t2, t3]), window=20)
    assert report.analyzed_turn_count == 3  # __arrival__ excluded
    assert report.total_sentences == 4  # 2 in t1 (e.g./i.e. intact, '---' skipped) + 1 in t2 + 1 in t3
    assert report.repeated_phrases == []
    assert report.sentence_openers == []
    man_map = {h.family_id: h for h in report.mannerism_hits}
    assert "voice_rough" in man_map
    assert man_map["voice_rough"].speaker_names == ["Narrator"]
    assert report.lexical_diversity_mattr < 0.56
    assert report.overall_status in ("mild", "elevated")
    assert any(h.category == "diversity" for h in report.corrective_hints)


def test_prose_diagnostics_rootless_campaign_runtime_error_handling(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
    monkeypatch,
) -> None:
    import app.routers.campaigns as campaigns_router

    client, _, _ = api_env
    headers_a, _, _ = api_user_factory("prose_diag_rootless")

    class _RootlessRepo:
        def get_campaign_state_bundle(self, campaign_id: str, owner_id: str | None = None):
            raise RuntimeError("Campaign has no root turn")

    monkeypatch.setattr(campaigns_router, "get_repo", lambda: _RootlessRepo())

    res_no_leaf = client.get("/api/campaigns/camp_rootless/prose-diagnostics", headers=headers_a)
    assert res_no_leaf.status_code == 200
    payload = res_no_leaf.json()
    assert payload["overall_status"] == "insufficient_data"
    assert payload["leaf_turn_id"] is None
    assert payload["analyzed_turn_count"] == 0

    res_with_leaf = client.get(
        "/api/campaigns/camp_rootless/prose-diagnostics",
        headers=headers_a,
        params={"leaf_turn_id": "t_missing"},
    )
    assert res_with_leaf.status_code == 404


def test_affective_lexical_emitters_never_collide_with_slop_lexicon() -> None:
    """Verify W1: PAD disposition, outward demeanor, and composure directives avoid mannerism clichés."""
    from app.engine.affective.lexical import (
        _describe_composure_directive,
        describe_outward_demeanor,
        describe_pad_disposition,
    )
    from app.services.prose_diagnostics_core import extract_turn_sentences_and_tokens
    from app.services.prose_diagnostics_lexicon import VARIANT_INDEX, VARIANT_LENGTHS

    forbidden_substrings = (
        "jaw clenched",
        "steady gaze",
        "eyes darting",
        "shoulders tense",
        "measured",
        "deliberate",
        "unreadable",
    )
    vals = (-0.8, -0.35, 0.0, 0.35, 0.8)
    arousals = (0.1, 0.4, 0.6, 0.85)
    doms = (-0.6, 0.0, 0.3, 0.7)
    composures = (0.1, 0.25, 0.5, 0.85)

    for v in vals:
        for a in arousals:
            for d in doms:
                short_label, full_disp = describe_pad_disposition(v, a, d)
                for c in composures:
                    demeanor = describe_outward_demeanor(
                        valence=v,
                        arousal=a,
                        dominance=d,
                        composure=c,
                        short_mood_label=short_label,
                    )
                    comp_line = _describe_composure_directive(c, a)
                    for text in (short_label, full_disp, demeanor, comp_line):
                        lowered = text.lower()
                        for bad in forbidden_substrings:
                            assert bad not in lowered, f"Forbidden '{bad}' in {text!r}"
                        sent_entries, _ = extract_turn_sentences_and_tokens(text)
                        for _, tokens in sent_entries:
                            for idx in range(len(tokens)):
                                for v_len in VARIANT_LENGTHS:
                                    if idx + v_len <= len(tokens):
                                        window = tuple(tokens[idx : idx + v_len])
                                        assert window not in VARIANT_INDEX, (
                                            f"Lexicon collision {window} in {text!r}"
                                        )


def test_stemming_canonical_phrase_ids_numeric_opener_and_rate_normalization() -> None:
    from app.services.prose_diagnostics_core import (
        canonical_phrase_hint_id,
        count_pattern_hits_in_sentences,
        extract_turn_sentences_and_tokens,
        normalize_prose_hint_id,
        stem_token,
    )

    # Stopwords must stay untouched while regular plurals/verbs/silent-e unify cleanly
    assert stem_token("his") == "his"
    assert stem_token("this") == "this"
    assert stem_token("was") == "was"
    assert stem_token("has") == "has"
    assert stem_token("does") == "does"
    assert stem_token("sleeves") == stem_token("sleeve")
    assert stem_token("adjusting") == stem_token("adjusts") == stem_token("adjusted")
    assert stem_token("pausing") == stem_token("pauses") == stem_token("pause")
    assert stem_token("eye") == "eye"
    assert stem_token("tote") == "tote"

    # Canonical phrase IDs remain identical even if plural variant dominates
    assert canonical_phrase_hint_id("cardigan sleeve") == canonical_phrase_hint_id("cardigan sleeves")
    assert normalize_prose_hint_id("phrase:cardigan_sleeves") == canonical_phrase_hint_id(
        "cardigan sleeve"
    )
    assert normalize_prose_hint_id("mannerism:breath_exhale") == "mannerism:breath_exhale"

    # Build 6 longer turns (>2,500 words, ~330 narrative sentences total) with:
    # - plural/singular variants of "cardigan sleeve(s)" (plural more frequent)
    # - numeric timestamp openers ("At 09:15, ...") which must be ignored
    # - low-share generic opener ("The room ..." at ~1.8% share, 6/~330) which must NOT be flagged
    turns = [_make_turn(turn_id="t0", depth_index=0, raw_prose="Seed.")]
    for d in range(1, 7):
        sleeve_phrase = "cardigan sleeve" if d == 1 else "cardigan sleeves"
        filler_sents = " ".join(f"Sent{d}_{i} alpha beta gamma delta epsilon zeta eta theta." for i in range(50))
        low_density_bigram = "velvet curtain" if d <= 3 else "brass doorknob"
        prose = (
            f"At 09:0{d}, the bell chimed across the courtyard. "
            f"The room stayed quiet for a second. "
            f"She tugged her {sleeve_phrase} twice near the desk. "
            f"She kept tugging the {sleeve_phrase} while reading. "
            f"She passed the {low_density_bigram} without speaking. "
            f"{filler_sents}"
        )
        turns.append(
            _make_turn(
                turn_id=f"t{d}",
                depth_index=d,
                parent_turn_id=turns[-1].id,
                raw_prose=prose,
            )
        )

    report = analyze_campaign_prose(_make_bundle(turns), window=20)
    assert report.total_words >= 2500

    # Numeric opener excluded AND low-share (~1.8%) "the room" filtered out
    openers_map = {o.opener: o for o in report.sentence_openers}
    assert "at 09" not in openers_map
    assert "the room" not in openers_map

    # Stemmed "cardigan sleeves" matches both singular & plural turns (12 total across 6 turns)
    phrase_map = {p.phrase: p for p in report.repeated_phrases}
    assert "cardigan sleeves" in phrase_map
    assert phrase_map["cardigan sleeves"].count == 12
    assert phrase_map["cardigan sleeves"].turn_count == 6
    assert phrase_map["cardigan sleeves"].severity == "high"
    # Low-density bigram (3 hits across 3 turns in >2500-word window -> rate < 0.65/1k and turns < 5) is excluded
    assert "velvet curtain" not in phrase_map
    assert "brass doorknob" not in phrase_map
    # Corrective hint uses stable canonical ID regardless of plural surface label
    phrase_hints = [h for h in report.corrective_hints if h.category == "phrase"]
    assert any(h.id == canonical_phrase_hint_id("cardigan sleeve") for h in phrase_hints)

    # count_pattern_hits_in_sentences catches plural variant when checking singular target_term
    sent_entries, _ = extract_turn_sentences_and_tokens("She tucked her hands into her cardigan sleeves.")
    assert (
        count_pattern_hits_in_sentences(
            category="phrase",
            hint_id=canonical_phrase_hint_id("cardigan sleeve"),
            target_term="cardigan sleeve",
            sent_entries=sent_entries,
        )
        == 1
    )
    # Numeric opener counts as 0
    num_entries, _ = extract_turn_sentences_and_tokens("At 09:30, the hall emptied.")
    assert (
        count_pattern_hits_in_sentences(
            category="opener",
            hint_id="opener:at_09",
            target_term="at 09",
            sent_entries=num_entries,
        )
        == 0
    )

