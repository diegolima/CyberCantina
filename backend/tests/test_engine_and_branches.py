"""Unit and integration tests for CyberCantina's 4-Phase Engine, Spatial Graph, and Branch Rollback."""

from __future__ import annotations


import pytest

from app.config import settings
from app.db import vector_store as vs_module
from app.db.repository import CantinaRepository
from app.engine import phase4_clerk as p4_module
from app.engine.phase1_pre import run_phase1_pre_analysis
from app.engine.phase2_context import assemble_four_zone_messages
from app.engine.phase3_actor import parse_cognition_xml
from app.engine.phase4_clerk import (
    merge_inventory,
    merge_scene_flags,
    run_phase4_post_turn_clerk,
)
from app.main import _execute_turn_stream_events
from app.schemas.character import (
    CharacterUpdatePayload,
    CharacterWizardSeed,
    CognitionBlock,
    MemoryShard,
)
from app.schemas.turn import ImprovisedLocationSpec, PreTurnAnalysis, TurnSubmitRequest
from app.schemas.world import COMPASS_DIRECTIONS, WorldUpdatePayload, WorldWizardSeed
from app.wizards.character_wizard import generate_character_draft
from app.wizards.world_wizard import generate_world_draft
from tests.factories import seed_campaign, seed_character, seed_user, seed_world
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft, WorldLoreNodeDraft


def _seed_engine_scenario(repo: CantinaRepository) -> tuple[str, str, str]:
    user = seed_user(repo)
    world = seed_world(
        repo,
        owner_id=user.id,
        name="Sector 9: Test Cantina",
        locations=[
            LocationNodeDraft(
                key="main_bar",
                name="The Neon Rust Main Floor",
                summary="Smoky low-ceilinged dive bar.",
                description="Amber neon illuminates the scarred zinc bar counter.",
                environmental_tags=["scarred zinc bar", "holo-jukebox"],
                is_starting_location=True,
                is_hub=True,
            ),
            LocationNodeDraft(
                key="backroom_clinic",
                name="Backroom Ripperdoc Bay",
                summary="Hidden surgical bay.",
                description="Compact trauma bay with surgical chair and cryo-drawers.",
                environmental_tags=["surgical chair", "cryo-drawers"],
            ),
            LocationNodeDraft(
                key="cargo_alley",
                name="Rain-Slicked Cargo Alley",
                summary="Service alley behind the bar.",
                description="Cold acid rain sheets off corrugated overheads.",
                environmental_tags=["acid rain", "keypad rear door"],
            ),
            LocationNodeDraft(
                key="vip_mezzanine",
                name="Shadowed VIP Mezzanine",
                summary="Elevated steel catwalk.",
                description="Three private booths overlooking the main floor.",
                environmental_tags=["acoustic privacy field", "overlook railing"],
            ),
            LocationNodeDraft(
                key="cooling_tunnels",
                name="Sub-Basement Cooling Tunnels",
                summary="Flooded maintenance conduits.",
                description="Concrete tunnels carrying massive coolant pipes.",
                environmental_tags=["coolant pipes", "ankle-deep water"],
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="main_bar",
                to_key="backroom_clinic",
                direction_label="Lead-lined curtain behind the bar",
                reverse_direction_label="Curtain back to the main bar",
                compass_direction="N",
                reverse_compass_direction="S",
                distance_meters=70,
            ),
            LocationEdgeDraft(
                from_key="main_bar",
                to_key="vip_mezzanine",
                direction_label="Iron spiral stairs to the mezzanine",
                reverse_direction_label="Spiral stairs down to the main floor",
                compass_direction="E",
                reverse_compass_direction="W",
                distance_meters=70,
            ),
            LocationEdgeDraft(
                from_key="main_bar",
                to_key="cargo_alley",
                direction_label="Heavy rear fire exit door",
                reverse_direction_label="Reinforced cantina rear door",
                compass_direction="W",
                reverse_compass_direction="E",
                distance_meters=140,
            ),
            LocationEdgeDraft(
                from_key="backroom_clinic",
                to_key="cooling_tunnels",
                direction_label="Concealed floor hatch under the surgical tray",
                reverse_direction_label="Ladder up to the Ripperdoc bay",
                compass_direction="N",
                reverse_compass_direction="S",
                distance_meters=210,
                is_locked_or_hidden=True,
            ),
        ],
        lore_nodes=[
            WorldLoreNodeDraft(
                title="The Meridian Data Heist",
                category="history",
                content="Six months ago a botched run on Meridian Lab left three crew members dead.",
                entity_tags=["meridian", "heist", "lab"],
            ),
            WorldLoreNodeDraft(
                title="Project Chimera Rumors",
                category="rumor",
                content="An experimental Chimera neural program vanished during the Meridian Heist.",
                entity_tags=["chimera", "chip", "cortex"],
            ),
        ],
    )
    kira = seed_character(
        repo,
        owner_id=user.id,
        world_id=world.id,
        name="Kira Vance",
        inventory=["Diagnostic medical penlight", "Concealed Vespera trauma med-injector"],
        memory_shards=[
            MemoryShard(
                title="Why Kira Left Vespera Biotech",
                content="Kira sabotaged Vespera Tower lab records and fled to Sector 9.",
                keywords=["vespera", "past", "surgeon"],
                emotional_weight=0.9,
            ),
            MemoryShard(
                title="The Night of the Meridian Heist",
                content="Kira stabilized the survivor and their Chimera chip after the Meridian Heist.",
                keywords=["meridian", "heist", "chimera"],
                emotional_weight=0.95,
            ),
        ],
    )
    camp = seed_campaign(
        repo,
        owner_id=user.id,
        world_id=world.id,
        character_id=kira.id,
        name="Midnight at the Neon Rust",
        opening_prose=kira.initial_message,
    )
    return world.id, kira.id, camp.id



async def test_default_seed_and_hybrid_rag(empty_repo: CantinaRepository) -> None:
    """Verify default seeded campaign, spatial graph neighbors, and hybrid GraphRAG memory search."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    bundle = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    assert bundle.campaign.name == "Midnight at the Neon Rust"
    assert bundle.active_location.name == "The Neon Rust Main Floor"
    assert len(bundle.neighbor_locations) == 3  # Clinic, Mezzanine, Cargo Alley

    valid_turns = {t.id for t in bundle.active_branch_turns}
    recalled = await empty_repo.vector_store.search_memories(
        queries=["What happened during the Meridian Heist with the Chimera chip?"],
        mentioned_entities=["meridian", "chimera"],
        world_id=bundle.campaign.world_id,
        character_id=bundle.campaign.character_id,
        campaign_id=bundle.campaign.id,
        valid_branch_turn_ids=valid_turns,
        top_k=3,
    )
    assert len(recalled) >= 2
    titles = " ".join(r.title for r in recalled)
    assert "Meridian" in titles or "Chimera" in titles


async def test_phase1_rng_and_phase3_cognition_parser(empty_repo: CantinaRepository) -> None:
    """Verify Phase 1 triggers RNG checks on risky actions and Phase 3 parses <cognition> XML."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    bundle = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    char = empty_repo.get_character(bundle.campaign.character_id)

    pre = await run_phase1_pre_analysis(
        user_message="I try to hack the encrypted Vespera terminal before the patrol spots us.",
        character=char,
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        known_entities=["Vespera", "Kira Vance"],
        manual_dice_override=19,
    )
    assert pre.mechanics_check.requires_roll is True
    assert pre.resolved_roll is not None
    assert pre.resolved_roll.d20_raw == 19
    assert "Success" in pre.resolved_roll.outcome_tier

    sample_xml = (
        "<cognition>\n"
        "  <recall>They survived the Meridian Heist six months ago.</recall>\n"
        "  <feeling valence=\"-0.35\" arousal=\"0.80\">Tense and protective.</feeling>\n"
        "  <want>Get them into the Backroom Ripperdoc Bay immediately.</want>\n"
        "  <plan>Motion toward the lead-lined curtain and lock the front door.</plan>\n"
        "</cognition>"
    )
    parsed = parse_cognition_xml(sample_xml, bundle.current_character_state)
    assert parsed.valence == -0.35
    assert parsed.arousal == 0.80
    assert "Meridian Heist" in parsed.recall
    assert "Ripperdoc Bay" in parsed.want
    assert parsed.skipped is False

    bullet_xml = (
        "<cognition>\n"
        "  <recall>\n"
        "  - Survived the Meridian Heist six months ago.\n"
        "  - Unresolved debt with the Syndicate.\n"
        "  </recall>\n"
        "  <feeling valence=\"-0.35\" arousal=\"0.80\">Guarded and protective, hyper-aware of the back door.</feeling>\n"
        "  <want>Get them into the Backroom Ripperdoc Bay immediately.</want>\n"
        "  <plan>\n"
        "  - Nod toward the lead-lined curtain.\n"
        "  - Bolt the reinforced front security lock in silence.\n"
        "  - Tell them to keep their head down.\n"
        "  </plan>\n"
        "</cognition>"
    )
    bullet_parsed = parse_cognition_xml(bullet_xml, bundle.current_character_state)
    assert "- Survived the Meridian Heist" in bullet_parsed.recall
    assert "- Unresolved debt with the Syndicate." in bullet_parsed.recall
    assert bullet_parsed.feeling == "Guarded and protective, hyper-aware of the back door."
    assert "- Nod toward the lead-lined curtain." in bullet_parsed.plan
    assert bullet_parsed.skipped is False

    from app.engine.phase3_actor import build_offline_simulated_response

    simulated = build_offline_simulated_response(
        user_message="Hello",
        character=char,
        previous_state=bundle.current_character_state,
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        recalled_items=[],
        pre_turn=pre,
    )
    sim_parsed = parse_cognition_xml(simulated, bundle.current_character_state)
    assert sim_parsed.recall.startswith("- ")
    assert sim_parsed.plan.startswith("- ")
    assert sim_parsed.skipped is False

    from app.engine.phase3_actor import stream_phase3_actor
    from unittest.mock import patch

    async def mock_stream_prose(*args, **kwargs):
        # A long chunk (> 120 chars) with no <cognition> tags
        yield "This is a direct narrative prose stream from a model that skips the XML introspection block and immediately roleplays dialogue and description."

    with patch("app.engine.phase3_actor.llm_client.stream_chat", side_effect=mock_stream_prose):
        events = []
        async for ev in stream_phase3_actor(
            messages=[{"role": "user", "content": "hi"}],
            user_message="hi",
            character=char,
            previous_state=bundle.current_character_state,
            active_location=bundle.active_location,
            neighbors=bundle.neighbor_locations,
            recalled_items=[],
            pre_turn=pre,
        ):
            events.append(ev)

        cog_ev = next(e for e in events if e["event"] == "cognition_complete")
        assert cog_ev["data"]["skipped"] is True
        assert cog_ev["data"]["recall"] == ""
        assert cog_ev["data"]["feeling"] == bundle.current_character_state.mood_label


async def test_clerk_delegated_cognition_hybrid_flow(empty_repo: CantinaRepository) -> None:
    """Verify hybrid flow: Clerk generates cognition block, injected into Actor Zone 4 & streamed directly."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    from app.engine.phase3_actor import generate_clerk_cognition, stream_phase3_actor
    from app.schemas.character import CognitionBlock
    from unittest.mock import patch, AsyncMock

    bundle = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    char = empty_repo.get_character(bundle.campaign.character_id)
    world = empty_repo.get_world(bundle.campaign.world_id)

    mock_clerk_cog = CognitionBlock(
        recall="- Recalling the smuggling routes beneath the rusted sector.",
        feeling="Guarded but calculating",
        valence=-0.15,
        arousal=0.65,
        want="Secure passage through the airlock before sirens trigger.",
        plan="- Direct their attention to the manual release valve.\n- Ready sidearm.",
        skipped=False,
    )

    with patch("app.engine.phase3_actor.llm_client.complete_structured", new_callable=AsyncMock) as mock_comp:
        mock_comp.return_value = mock_clerk_cog

        clerk_cog = await generate_clerk_cognition(
            user_message="Is the way clear?",
            character=char,
            previous_state=bundle.current_character_state,
            active_location=bundle.active_location,
            neighbors=bundle.neighbor_locations,
            recalled_items=[],
            pre_turn=bundle.active_branch_turns[-1].pre_turn,
        )

        assert clerk_cog.skipped is False
        assert clerk_cog.feeling == "Guarded but calculating"
        assert "smuggling routes" in clerk_cog.recall

    # Verify Zone 4 context injection
    msgs = assemble_four_zone_messages(
        world=world,
        character=char,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=[],
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        recalled_items=[],
        pre_turn=bundle.active_branch_turns[-1].pre_turn,
        user_message="Is the way clear?",
        established_cognition=clerk_cog,
    )
    zone4 = msgs[-1]["content"]
    assert "<character_active_cognition" in zone4
    assert "Guarded but calculating" in zone4
    assert "<actor_directive>" in zone4
    assert "Do NOT output <cognition> blocks" in zone4

    # Verify streaming: cognition is emitted immediately and tokens go straight to prose
    async def mock_stream_prose(*args, **kwargs):
        yield "*She gestures sharply toward the hatch.* \"Keep low.\""

    with patch("app.engine.phase3_actor.llm_client.stream_chat", side_effect=mock_stream_prose):
        events = []
        async for ev in stream_phase3_actor(
            messages=msgs,
            user_message="Is the way clear?",
            character=char,
            previous_state=bundle.current_character_state,
            active_location=bundle.active_location,
            neighbors=bundle.neighbor_locations,
            recalled_items=[],
            pre_turn=bundle.active_branch_turns[-1].pre_turn,
            pregenerated_cognition=clerk_cog,
        ):
            events.append(ev)

        assert events[0]["event"] == "cognition_complete"
        assert events[0]["data"]["skipped"] is False
        assert events[0]["data"]["feeling"] == "Guarded but calculating"
        assert events[1]["event"] == "prose_delta"
        assert "Keep low" in events[1]["data"]["delta"]
        final_ev = events[-1]
        assert final_ev["event"] == "actor_finished"


async def test_clerk_cognition_sanitization_and_recovery(empty_repo: CantinaRepository) -> None:
    """Verify generate_clerk_cognition strips commas/[EPISODIC_CHUNK], extracts valence/arousal, and backfills empty fields."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    from app.engine.phase3_actor import generate_clerk_cognition
    from app.schemas.character import CognitionBlock
    from unittest.mock import patch, AsyncMock

    bundle = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    char = empty_repo.get_character(bundle.campaign.character_id)

    # Model returned raw metadata in recall, embedded valence in feeling, and inline numbered plan
    sloppy_llm_cog = CognitionBlock(
        recall=", [EPISODIC_CHUNK] Turn 50 Event (1242-03-16 09:30): Lana departs the hideout to scout Navya.",
        feeling="A spike of defensive anxiety (Valence: -0.35, Arousal: 0.75)",
        valence=0.0,
        arousal=0.5,
        want="",
        plan="1. React with a sharp retort. 2. Tense posture. 3. Acknowledge necessity.",
        skipped=False,
    )

    with patch("app.engine.phase3_actor.llm_client.complete_structured", new_callable=AsyncMock) as mock_comp:
        mock_comp.return_value = sloppy_llm_cog

        cleaned_cog = await generate_clerk_cognition(
            user_message="Are you ready?",
            character=char,
            previous_state=bundle.current_character_state,
            active_location=bundle.active_location,
            neighbors=bundle.neighbor_locations,
            recalled_items=[],
            pre_turn=bundle.active_branch_turns[-1].pre_turn,
        )

        # 1. Verify call arguments used enhanced temperature, max_tokens, and required_properties
        call_kwargs = mock_comp.call_args.kwargs
        assert call_kwargs["temperature"] == 0.7
        assert call_kwargs["max_tokens"] == 1024
        assert "required_properties" in call_kwargs
        assert "recall" in call_kwargs["required_properties"]

        # 2. Verify leading comma and [EPISODIC_CHUNK] were stripped and recall is bullet formatted
        assert not cleaned_cog.recall.startswith(",")
        assert "[EPISODIC_CHUNK]" not in cleaned_cog.recall
        assert cleaned_cog.recall.startswith("- ")
        assert "Lana departs the hideout" in cleaned_cog.recall

        # 3. Verify valence and arousal were parsed and technical string stripped from feeling
        assert cleaned_cog.valence == -0.35
        assert cleaned_cog.arousal == 0.75
        assert cleaned_cog.feeling == "A spike of defensive anxiety"

        # 4. Verify want was backfilled from previous_state rather than left empty
        assert cleaned_cog.want == bundle.current_character_state.active_want

        # 5. Verify single-line numbered plan was normalized into one point per line
        expected_plan = "- React with a sharp retort.\n- Tense posture.\n- Acknowledge necessity."
        assert cleaned_cog.plan == expected_plan
        assert cleaned_cog.skipped is False


async def test_four_zone_prompt_layout_stability(empty_repo: CantinaRepository) -> None:
    """Verify Zone 1 static prefix stays identical across turns while Zone 4 holds dynamic context."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    bundle = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    world = empty_repo.get_world(bundle.campaign.world_id)
    char = empty_repo.get_character(bundle.campaign.character_id)

    msgs_1 = assemble_four_zone_messages(
        world=world,
        character=char,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=[],
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        recalled_items=[],
        pre_turn=bundle.active_branch_turns[-1].pre_turn,
        user_message="First message",
    )
    msgs_2 = assemble_four_zone_messages(
        world=world,
        character=char,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=[],
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        recalled_items=[],
        pre_turn=bundle.active_branch_turns[-1].pre_turn,
        user_message="Second message with different tail",
    )
    # Zone 1 Static Prefix must be 100% byte-identical for KV-cache hits
    assert msgs_1[0]["content"] == msgs_2[0]["content"]
    assert "<scene_context>" in msgs_2[-1]["content"]
    assert "Second message with different tail" in msgs_2[-1]["content"]


async def test_turn_pipeline_spatial_move_and_branch_rollback(
    empty_repo: CantinaRepository,
) -> None:
    """Verify full 4-phase turn execution, spatial movement, and git-like branch state rollback."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    initial_bundle = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    root_turn_id = initial_bundle.active_branch_turns[-1].id
    initial_clock = initial_bundle.current_world_snapshot.world_timestamp
    initial_loc_id = initial_bundle.active_location.id

    # Execute Turn 1: Move into the Backroom Ripperdoc Bay
    req_branch_a = TurnSubmitRequest(
        user_message="Let's head into the Backroom Ripperdoc Bay behind the curtain right now.",
        parent_turn_id=root_turn_id,
    )
    async for _ev in _execute_turn_stream_events(_seed_camp_id, req_branch_a):
        pass

    bundle_after_a = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    turn_1a_id = bundle_after_a.active_branch_turns[-1].id
    assert bundle_after_a.current_world_snapshot.world_timestamp != initial_clock
    assert bundle_after_a.active_location.name == "Backroom Ripperdoc Bay"

    # Now SWIPE / BRANCH from root_turn_id with a completely different action (staying at the bar)
    req_branch_b = TurnSubmitRequest(
        user_message="I stay right here at the main bar and ask about Vespera Biotech.",
        parent_turn_id=root_turn_id,
    )
    async for _ev in _execute_turn_stream_events(_seed_camp_id, req_branch_b):
        pass

    bundle_after_b = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    assert len(bundle_after_b.active_branch_turns) == 2
    assert bundle_after_b.active_location.id == initial_loc_id
    assert bundle_after_b.active_location.name == "The Neon Rust Main Floor"

    # Checkout Branch A again and verify state restores to Backroom Ripperdoc Bay
    restored_a = empty_repo.checkout_turn_branch(_seed_camp_id, turn_1a_id)
    assert restored_a.active_location.name == "Backroom Ripperdoc Bay"


async def test_character_and_world_wizards(empty_repo: CantinaRepository) -> None:
    """Verify 1.1 Character Wizard and 1.2 World Graph Wizard draft + commit flows."""
    w_seed = WorldWizardSeed(
        name="Aethelgard Clockwork Citadel",
        genre_and_tone="Steampunk Arcane Mystery",
        core_premise="A vertical brass metropolis powered by bound elemental engines.",
        initial_hub_concept="The Obsidian Gear Tavern",
        location_count=4,
    )
    w_draft = await generate_world_draft(w_seed)
    assert all(edge.compass_direction is not None for edge in w_draft.edges)
    assert all(loc.is_hub is False for loc in w_draft.locations)
    # Simulate editing the draft in the World Sheet before committing (e.g. changing starting location)
    w_draft.locations[0].is_starting_location = False
    w_draft.locations[1].is_starting_location = True
    created_world = empty_repo.create_world_from_draft(w_draft)
    assert len(created_world.locations) >= 3
    assert len(created_world.edges) >= 3
    starting_locs = [loc for loc in created_world.locations if loc.is_starting_location]
    assert len(starting_locs) == 1
    assert starting_locs[0].name == w_draft.locations[1].name
    assert starting_locs[0].is_hub is False

    c_seed = CharacterWizardSeed(
        name="Master Artificer Thorne",
        archetype="Disgraced clockwork investigator",
        role_in_story="Reluctant mentor",
        personality_keywords=["meticulous", "cynical", "loyal"],
        rough_notes="Carries a pocket watch that ticks backward near arcane anomalies.",
        world_id=created_world.id,
    )
    c_draft = await generate_character_draft(c_seed, world=created_world)
    created_char = empty_repo.create_character_from_draft(c_draft, world_id=created_world.id)
    assert created_char.name == "Master Artificer Thorne"
    assert len(created_char.memory_shards) >= 3


async def test_world_wizard_genre_preservation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify that World Wizard preserves the user's intended genre and does not default or revert to Cyberpunk Noir."""
    from app.schemas.world import WorldGlobalRules, WorldWizardDraft
    from app.wizards.world_wizard import _align_draft_rules_with_seed

    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    monkeypatch.setattr(settings.actor_profile, "base_url", "http://127.0.0.1:9/v1")

    # 1. Schema check: genre must be required and must not default to Cyberpunk Noir
    schema = WorldGlobalRules.model_json_schema()
    assert "genre" in schema.get("required", [])
    assert schema["properties"]["genre"].get("default") is None

    # 2. Coerce alias check: genre_and_tone should map to genre
    coerced = WorldGlobalRules.model_validate({
        "genre_and_tone": "Solarpunk Utopian Exploration",
        "setting_overview": "Floating cities powered by photosynthesis.",
    })
    assert coerced.genre == "Solarpunk Utopian Exploration"

    # 3. Draft generation alignment check
    w_seed = WorldWizardSeed(
        name="Orbital Station Helios-7",
        genre_and_tone="Hard Sci-Fi Corporate Thriller / Claustrophobic Noir",
        core_premise="A quarantined deep-space mining spindle.",
        initial_hub_concept="The Oxygen Garden",
        location_count=4,
    )
    draft = await generate_world_draft(w_seed)
    assert "Hard Sci-Fi" in draft.global_rules.genre
    assert draft.global_rules.genre != "Cyberpunk Noir"

    # 4. Fallback when LLM returns hardcoded Cyberpunk Noir for non-cyberpunk world
    spoofed_draft = WorldWizardDraft(
        name=w_seed.name,
        global_rules=WorldGlobalRules(
            genre="Cyberpunk Noir",
            tone="Gritty",
            setting_overview="Overview",
            tech_or_magic_rules="Rules",
            starting_timestamp="2094-11-14 21:00",
        ),
        locations=draft.locations,
        edges=draft.edges,
        lore_nodes=draft.lore_nodes,
    )
    aligned = _align_draft_rules_with_seed(spoofed_draft, w_seed)
    assert aligned.global_rules.genre == "Hard Sci-Fi Corporate Thriller / Claustrophobic Noir"


async def test_world_wizard_reimagine_map(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify that reimagining a world map regenerates topology according to the user prompt."""
    from app.schemas.world import WorldGlobalRules, WorldMapReimagineRequest
    from app.wizards.world_wizard import reimagine_world_map

    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    monkeypatch.setattr(settings.actor_profile, "base_url", "http://127.0.0.1:9/v1")

    req = WorldMapReimagineRequest(
        world_name="Submerged Spindle",
        global_rules=WorldGlobalRules(
            genre="Underwater Sci-Fi",
            tone="Claustrophobic, pressurized, bioluminescent",
            setting_overview="An ocean trench research facility.",
            tech_or_magic_rules="Deep sea suits and airlock seals.",
            starting_timestamp="2094-11-14 21:00",
        ),
        map_description="A central flooded moon pool with reinforced tunnels leading to a bioluminescent greenhouse and a crushed observation dome.",
        location_count=4,
    )
    map_draft = await reimagine_world_map(req)
    assert len(map_draft.locations) >= 3
    assert len(map_draft.edges) >= 2
    assert any(loc.is_starting_location for loc in map_draft.locations)
    assert all(edge.compass_direction is not None for edge in map_draft.edges)


async def test_character_pending_deletion_and_campaign_pruning(
    empty_repo: CantinaRepository,
) -> None:
    """Verify soft-deleting an in-use character hides it from UI list, keeps campaign alive, and prunes after campaign deletion."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    # Kira Vance is used by 'seeded campaign'
    camp = empty_repo.get_campaign(_seed_camp_id)
    assert _seed_char_id in camp.participant_character_ids

    res = empty_repo.mark_character_pending_deletion(_seed_char_id)
    assert res["pending_deletion"] is True
    assert res["campaigns_using"] == 1

    w_res = empty_repo.mark_world_pending_deletion(_seed_world_id)
    assert w_res["pending_deletion"] is True
    assert w_res["campaigns_using"] == 1

    # Hidden from standard UI character & world lists
    visible_chars = empty_repo.list_characters()
    assert all(c.id != _seed_char_id for c in visible_chars)
    visible_worlds = empty_repo.list_worlds()
    assert all(w.id != _seed_world_id for w in visible_worlds)

    # Pruner must NOT delete Kira or Neon Rust while the campaign still exists
    pruned_while_in_use = empty_repo.prune_pending_deletion_characters()
    assert _seed_char_id not in pruned_while_in_use
    pruned_worlds_while_in_use = empty_repo.prune_pending_deletion_worlds()
    assert _seed_world_id not in pruned_worlds_while_in_use

    # Campaign & direct lookup still have full access to Kira's & World's data
    still_alive = empty_repo.get_character(_seed_char_id)
    assert still_alive.pending_deletion is True
    still_alive_world = empty_repo.get_world(_seed_world_id)
    assert still_alive_world.pending_deletion is True
    bundle = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    assert bundle.campaign.character_id == _seed_char_id

    # Now delete the campaign and run the pruners
    empty_repo.delete_campaign(_seed_camp_id)
    assert empty_repo.list_campaigns() == []

    pruned_after = empty_repo.prune_pending_deletion_characters()
    assert _seed_char_id in pruned_after
    pruned_worlds_after = empty_repo.prune_pending_deletion_worlds()
    assert _seed_world_id in pruned_worlds_after

    with pytest.raises(KeyError):
        empty_repo.get_character(_seed_char_id)
    with pytest.raises(KeyError):
        empty_repo.get_world(_seed_world_id)


async def test_character_and_world_silent_versioning(
    empty_repo: CantinaRepository,
) -> None:
    """Verify editing a referenced character/world forks a new version while freezing the campaign's snapshot."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    orig_char = empty_repo.get_character(_seed_char_id)
    orig_world = empty_repo.get_world(_seed_world_id)

    # 1. Edit Kira Vance while referenced by 'seeded campaign' -> should fork a new character ID
    forked_char = empty_repo.update_character(
        _seed_char_id,
        CharacterUpdatePayload(
            name="Kira Vance (Rebuilt)",
            tagline="Upgraded Street Doc",
            core_persona=orig_char.core_persona,
            voice_anchors=orig_char.voice_anchors,
            baseline_psyche=orig_char.baseline_psyche,
            memory_shards=orig_char.memory_shards,
            world_id=orig_char.world_id,
        ),
    )
    assert forked_char.id != _seed_char_id
    assert forked_char.name == "Kira Vance (Rebuilt)"

    # Old character remains untouched for the running campaign, but hidden from list_characters()
    frozen_char = empty_repo.get_character(_seed_char_id)
    assert frozen_char.name == "Kira Vance"
    assert frozen_char.pending_deletion is True
    visible_char_ids = [c.id for c in empty_repo.list_characters()]
    assert forked_char.id in visible_char_ids
    assert _seed_char_id not in visible_char_ids

    # 2. Edit Neon Rust while referenced by 'seeded campaign' -> should fork a new world ID
    forked_world = empty_repo.update_world(
        _seed_world_id,
        WorldUpdatePayload(
            name="Sector 9: Neon Rust (v2)",
            global_rules=orig_world.global_rules,
            locations=orig_world.locations,
            edges=orig_world.edges,
            lore_nodes=orig_world.lore_nodes,
        ),
    )
    assert forked_world.id != _seed_world_id
    assert forked_world.name == "Sector 9: Neon Rust (v2)"

    # Old world remains untouched for the running campaign, while active characters repoint to forked_world
    frozen_world = empty_repo.get_world(_seed_world_id)
    assert frozen_world.name == orig_world.name
    assert frozen_world.pending_deletion is True
    assert empty_repo.get_character(forked_char.id).world_id == forked_world.id

    # 3. Editing the newly forked (unreferenced) character/world updates in-place without spawning another version
    inplace_char = empty_repo.update_character(
        forked_char.id,
        CharacterUpdatePayload(
            name="Kira Vance (Final)",
            tagline=forked_char.tagline,
            core_persona=forked_char.core_persona,
            voice_anchors=forked_char.voice_anchors,
            baseline_psyche=forked_char.baseline_psyche,
            memory_shards=forked_char.memory_shards,
            world_id=forked_world.id,
        ),
    )
    assert inplace_char.id == forked_char.id
    assert inplace_char.name == "Kira Vance (Final)"


async def test_pending_deletion_world_and_character_rejected_for_new_campaigns(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify pending_deletion (archived/soft-deleted) worlds and characters cannot be bound to new campaigns."""
    from fastapi.testclient import TestClient

    from app import dependencies as dep_module
    from app import main as main_module
    from app.auth import get_current_user

    old_world_id, old_char_id, camp_id = _seed_engine_scenario(empty_repo)
    owner = empty_repo.list_users()[0]

    # Create fresh active world & character for comparison
    active_world = seed_world(empty_repo, owner_id=owner.id, name="Active World")
    active_char = seed_character(
        empty_repo, owner_id=owner.id, world_id=active_world.id, name="Active Char"
    )

    # Soft-delete the old world and old character (kept alive by orig_camp)
    empty_repo.mark_world_pending_deletion(old_world_id, owner_id=owner.id)
    empty_repo.mark_character_pending_deletion(old_char_id, owner_id=owner.id)

    # 1. Repository layer rejects pending_deletion world, primary char, extra char, and add_character
    with pytest.raises(ValueError, match="archived or deleted"):
        empty_repo.create_campaign(
            name="Bad World Camp",
            world_id=old_world_id,
            character_id=active_char.id,
            owner_id=owner.id,
        )
    with pytest.raises(ValueError, match="archived or deleted"):
        empty_repo.create_campaign(
            name="Bad Primary Char Camp",
            world_id=active_world.id,
            character_id=old_char_id,
            owner_id=owner.id,
        )
    with pytest.raises(ValueError, match="archived or deleted"):
        empty_repo.create_campaign(
            name="Bad Extra Char Camp",
            world_id=active_world.id,
            character_id=active_char.id,
            character_ids=[active_char.id, old_char_id],
            owner_id=owner.id,
        )
    with pytest.raises(ValueError, match="archived or deleted"):
        empty_repo.add_character_to_campaign(
            campaign_id=camp_id,
            character_id=old_char_id,
            owner_id=owner.id,
        )

    # 2. HTTP routes return 400 for pending_deletion world / character, and succeed for active entities
    monkeypatch.setattr(dep_module, "get_repo", lambda: empty_repo)
    monkeypatch.setattr(main_module, "get_repo", lambda: empty_repo)
    from app.routers import campaigns as campaigns_router_mod

    monkeypatch.setattr(campaigns_router_mod, "get_repo", lambda: empty_repo)
    monkeypatch.setattr(main_module, "ensure_public_showcase_media", lambda _r: {})
    monkeypatch.setattr(main_module, "run_entity_pruner", lambda: None)

    main_module.app.dependency_overrides[get_current_user] = lambda: owner
    try:
        with TestClient(main_module.app) as client:
            r_bad_world = client.post(
                "/api/campaigns",
                json={
                    "name": "Stale World Attempt",
                    "world_id": old_world_id,
                    "character_id": active_char.id,
                },
            )
            assert r_bad_world.status_code == 400

            r_bad_char = client.post(
                "/api/campaigns",
                json={
                    "name": "Stale Char Attempt",
                    "world_id": active_world.id,
                    "character_id": old_char_id,
                },
            )
            assert r_bad_char.status_code == 400

            r_bad_add = client.post(
                f"/api/campaigns/{camp_id}/characters",
                json={"character_id": old_char_id},
            )
            assert r_bad_add.status_code == 400

            r_ok = client.post(
                "/api/campaigns",
                json={
                    "name": "Valid Active Campaign",
                    "world_id": active_world.id,
                    "character_id": active_char.id,
                },
            )
            assert r_ok.status_code == 200, r_ok.text
            assert r_ok.json()["campaign"]["world_id"] == active_world.id
    finally:
        main_module.app.dependency_overrides.pop(get_current_user, None)


async def test_scene_flags_merge_and_zone4_rendering(
    empty_repo: CantinaRepository,
) -> None:
    """Verify scene_flags maintain only the new location marker on location transition,
    apply sliding FIFO cap, and render in Zone 4 with relationship_notes."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    assert merge_scene_flags(
        ["Scene Opening", "Door Locked"],
        ["Alarm Armed", "-Door Locked", "Scene Opening"],
    ) == ["Scene Opening", "Alarm Armed"]
    assert merge_scene_flags(
        ["Scene Opening", "Temp Buff"],
        ["Keycard Acquired"],
        removed_flags=["temp buff"],
    ) == ["Scene Opening", "Keycard Acquired"]

    # Test sliding FIFO cap with default 10 and custom max_flags
    fifo_flags = merge_scene_flags(
        [f"flag_{i}" for i in range(8)],
        ["flag_8", "flag_9", "flag_10"],
        max_flags=10,
    )
    assert fifo_flags == [f"flag_{i}" for i in range(1, 11)]
    assert len(fifo_flags) == 10

    custom_fifo = merge_scene_flags(
        ["f1", "f2", "f3", "f4"],
        ["f5", "f6"],
        max_flags=3,
    )
    assert custom_fifo == ["f4", "f5", "f6"]

    # Execute a turn that moves to Backroom Ripperdoc Bay -> location transition maintains ONLY the new location marker
    req = TurnSubmitRequest(
        user_message="Let's head into the Backroom Ripperdoc Bay right now.",
    )
    async for _ev in _execute_turn_stream_events(_seed_camp_id, req):
        pass

    bundle = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    flags = bundle.current_world_snapshot.scene_flags
    assert flags == ["At Backroom Ripperdoc Bay"]
    assert "Scene Opening" not in flags

    world = empty_repo.get_world(bundle.campaign.world_id)
    char = empty_repo.get_character(bundle.campaign.character_id)
    msgs = assemble_four_zone_messages(
        world=world,
        character=char,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=bundle.episodic_chunks,
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        recalled_items=[],
        pre_turn=bundle.active_branch_turns[-1].pre_turn,
        user_message="Check the surgical monitors.",
    )
    zone4_tail = msgs[-1]["content"]
    assert "<scene_flags>" in zone4_tail
    assert "At Backroom Ripperdoc Bay" in zone4_tail
    assert "Scene Opening" not in zone4_tail
    assert "Relationship Notes:" in zone4_tail
    assert "Acquaintance / Uncertain trust" in zone4_tail


async def test_async_embedding_upsert_shares_active_profile(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Fix B: async upserts use embed_text so stored and queried vectors share the same embedding space."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    import numpy as np

    embed_calls: list[str] = []

    async def fake_neural_embed(text: str) -> np.ndarray:
        embed_calls.append(text)
        vec = np.ones(768, dtype=np.float32)
        if "chimera" in text.lower() or "neural" in text.lower():
            vec[0] = 5.0
        vec /= float(np.linalg.norm(vec))
        return vec

    monkeypatch.setattr(vs_module, "embed_text", fake_neural_embed)
    monkeypatch.setattr("app.db.repository.embed_text", fake_neural_embed)

    await empty_repo.vector_store.aupsert_entry(
        entry_id="event_custom_768",
        source_type="episodic_chunk",
        world_id=_seed_world_id,
        character_id=_seed_char_id,
        campaign_id=_seed_camp_id,
        anchor_turn_id=None,
        title="Custom Neural Event",
        content="Calibrated the Chimera neural link in the trauma bay.",
        keywords=["chimera", "neural"],
    )
    assert len(embed_calls) >= 1

    # Verify stored blob has 768 float32 dimensions (3072 bytes), matching fake_neural_embed
    conn = empty_repo.vector_store._connect()
    try:
        row = conn.execute(
            "SELECT embedding_blob FROM vector_entries WHERE id = 'event_custom_768'"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    stored_vec = np.frombuffer(row["embedding_blob"], dtype=np.float32)
    assert stored_vec.shape == (768,)

    recalled = await empty_repo.vector_store.search_memories(
        queries=["Chimera neural link calibration"],
        mentioned_entities=["chimera"],
        world_id=_seed_world_id,
        character_id=_seed_char_id,
        campaign_id=_seed_camp_id,
        valid_branch_turn_ids=set(),
        top_k=3,
    )
    assert any(item.id == "event_custom_768" for item in recalled)


async def test_phase4_concurrent_episodic_compression(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Fix A: Phase 4 runs state delta extraction and chunk summarization concurrently when threshold is exceeded."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    monkeypatch.setattr(settings.memory_config, "working_memory_turns", 2)
    monkeypatch.setattr(settings.memory_config, "episodic_chunk_size", 2)

    summarize_called = False
    orig_summarize = p4_module.summarize_turn_chunk

    async def tracked_summarize(turns, character, *args, **kwargs):
        nonlocal summarize_called
        summarize_called = True
        return await orig_summarize(turns, character, *args, **kwargs)

    monkeypatch.setattr(p4_module, "summarize_turn_chunk", tracked_summarize)

    for i in range(3):
        req = TurnSubmitRequest(user_message=f"Turn exchange {i + 1} at the bar.")
        async for _ev in _execute_turn_stream_events(_seed_camp_id, req):
            pass

    assert summarize_called is True
    bundle = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    assert len(bundle.episodic_chunks) >= 1


async def test_multi_character_turn_orchestration_and_spatial_room_isolation(
    empty_repo: CantinaRepository,
) -> None:
    """Verify Fix C: Multiple NPCs in the same room take turns/respond by name, while NPCs in another room don't eavesdrop."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    world = empty_repo.get_world(_seed_world_id)
    main_bar = next(loc for loc in world.locations if loc.is_starting_location)
    clinic = next(loc for loc in world.locations if "Ripperdoc" in loc.name)

    # Create a second character (Viktor, stationed in the Main Bar alongside Kira)
    viktor_draft = await generate_character_draft(
        CharacterWizardSeed(
            name="Viktor",
            archetype="Old cyberware street tech",
            role_in_story="Veteran mechanic",
            personality_keywords=["gruff", "technical"],
            world_id=world.id,
        ),
        world=world,
    )
    viktor = await empty_repo.acreate_character_from_draft(
        viktor_draft, world_id=world.id, character_id="char_viktor"
    )

    # Create a third character (Nyx, stationed in the Backroom Ripperdoc Bay)
    nyx_draft = await generate_character_draft(
        CharacterWizardSeed(
            name="Nyx",
            archetype="Shadow netrunner hiding in the clinic",
            role_in_story="Informant",
            personality_keywords=["cryptic", "alert"],
            world_id=world.id,
        ),
        world=world,
    )
    nyx = await empty_repo.acreate_character_from_draft(
        nyx_draft, world_id=world.id, character_id="char_nyx"
    )

    # Add Viktor to the Main Bar and Nyx to the Backroom Clinic
    empty_repo.add_character_to_campaign(
        _seed_camp_id, viktor.id, location_id=main_bar.id
    )
    bundle = empty_repo.add_character_to_campaign(
        _seed_camp_id, nyx.id, location_id=clinic.id
    )
    assert set(bundle.present_character_ids) == {_seed_char_id, "char_viktor"}
    assert "char_nyx" not in bundle.present_character_ids

    # Turn 1 in Main Bar: Explicitly address Viktor -> Viktor should be selected as active_speaker_id, NOT Nyx
    req1 = TurnSubmitRequest(
        user_message="Viktor, can you inspect the servo wiring on this cyber-arm? Secret code word: ALPHA_BAR_ONLY."
    )
    async for _ev in _execute_turn_stream_events(_seed_camp_id, req1):
        pass

    bundle_after_1 = empty_repo.get_campaign_state_bundle(_seed_camp_id)
    turn_1 = bundle_after_1.active_branch_turns[-1]
    assert turn_1.actor_id == "char_viktor"
    assert turn_1.pre_turn.active_speaker_id == "char_viktor"
    assert "char_nyx" not in turn_1.pre_turn.speaker_order

    # Verify that Nyx (stationed in the Clinic) does NOT see the Main Bar conversation in her Zone 3 Working Memory!
    nyx_messages = assemble_four_zone_messages(
        world=world,
        character=nyx,
        branch_turns=bundle_after_1.active_branch_turns,
        episodic_chunks=[],
        active_location=clinic,
        neighbors=[],
        recalled_items=[],
        pre_turn=turn_1.pre_turn,
        user_message="Nyx, did you hear anything from the bar?",
        present_characters=[nyx],
    )
    combined_nyx_prompt = "\n".join(m["content"] for m in nyx_messages)
    assert "ALPHA_BAR_ONLY" not in combined_nyx_prompt

    # Meanwhile, Kira (who WAS in the Main Bar during Turn 1) DOES see Turn 1 in her Zone 3 Working Memory!
    kira = empty_repo.get_character(_seed_char_id)
    kira_messages = assemble_four_zone_messages(
        world=world,
        character=kira,
        branch_turns=bundle_after_1.active_branch_turns,
        episodic_chunks=[],
        active_location=main_bar,
        neighbors=[],
        recalled_items=[],
        pre_turn=turn_1.pre_turn,
        user_message="Kira, what do you think of Viktor's assessment?",
        present_characters=[kira, viktor],
    )
    combined_kira_prompt = "\n".join(m["content"] for m in kira_messages)
    assert "ALPHA_BAR_ONLY" in combined_kira_prompt


async def test_character_appearance_initial_message_and_dynamic_inventory(
    empty_repo: CantinaRepository,
) -> None:
    """Verify physical_appearance in Zone 1, editable initial_message seeding Turn 0, and Clerk dynamic inventory with branch rollback."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    # 1. Verify merge_inventory handles exact, tag-stripped, and substring removals cleanly
    initial_inv = [
        "[Worn] Dark charcoal utility tank top",
        "[Worn] Oil-stained leather ripperdoc apron",
        "Diagnostic medical penlight",
    ]
    merged = merge_inventory(
        initial_inv,
        added_items=["[Worn] Thermal stealth cloak", "Encrypted bio-drive"],
        removed_items=["ripperdoc apron", "Diagnostic medical penlight"],
    )
    assert "[Worn] Dark charcoal utility tank top" in merged
    assert "[Worn] Thermal stealth cloak" in merged
    assert "Encrypted bio-drive" in merged
    assert all("apron" not in item.lower() for item in merged)
    assert all("penlight" not in item.lower() for item in merged)

    # 2. Verify Wizard generates physical_appearance, initial_message, equipped, and inventory, and editing updates them
    world = empty_repo.get_world(_seed_world_id)
    draft = await generate_character_draft(
        CharacterWizardSeed(
            name="kael_test",
            archetype="Cybernetic courier",
            role_in_story="Smuggler contact",
            personality_keywords=["sharp", "wary"],
            rough_notes="Carries a silver neural key.",
            world_id=world.id,
        ),
        world=world,
    )
    assert draft.character_bio.strip() != ""
    assert draft.physical_appearance == ""
    assert draft.initial_message.strip() != ""
    assert len(draft.equipped) >= 1 or len(draft.inventory) >= 1

    created = empty_repo.create_character_from_draft(draft, world_id=world.id)
    updated = empty_repo.update_character(
        created.id,
        CharacterUpdatePayload(
            name="Kaelen Vex",
            tagline=created.tagline,
            character_bio="Tall, lean courier with a silver ocular implant and a jagged scar across his left cheek.",
            physical_appearance="",
            core_persona=created.core_persona,
            initial_message="*Inside {location_name}, Kaelen checks his chronometer.*\n\n\"You brought the package?\"",
            equipped=["Armored synth-leather jacket", "Cargo trousers"],
            inventory=["Silver neural key"],
            voice_anchors=created.voice_anchors,
            baseline_psyche=created.baseline_psyche,
            memory_shards=created.memory_shards,
            world_id=world.id,
        ),
    )
    assert "silver ocular implant" in updated.character_bio
    assert updated.physical_appearance == ""
    assert "You brought the package?" in updated.initial_message
    assert "Armored synth-leather jacket" in updated.equipped
    assert "Silver neural key" in updated.inventory

    # 3. Launching a campaign uses character.initial_message (with {location_name} resolved) and seeds Turn 0 equipped & inventory
    camp = empty_repo.create_campaign(
        name="Kaelen Courier Run",
        world_id=world.id,
        character_id=updated.id,
    )
    bundle_0 = empty_repo.get_campaign_state_bundle(camp.id)
    turn_0 = bundle_0.active_branch_turns[0]
    assert "The Neon Rust Main Floor" in turn_0.raw_prose
    assert "You brought the package?" in turn_0.raw_prose
    assert bundle_0.current_character_state.equipped == [
        "Armored synth-leather jacket",
        "Cargo trousers",
    ]
    assert bundle_0.current_character_state.inventory == [
        "Silver neural key",
    ]

    # Test interactive equipping & unequipping via toggle_campaign_item_equip
    toggled = empty_repo.toggle_campaign_item_equip(
        camp.id,
        item="Silver neural key",
        action="equip",
    )
    assert "Silver neural key" in toggled.current_character_state.equipped
    assert "Silver neural key" not in toggled.current_character_state.inventory

    toggled_back = empty_repo.toggle_campaign_item_equip(
        camp.id,
        item="Silver neural key",
        action="unequip",
    )
    assert "Silver neural key" in toggled_back.current_character_state.inventory
    assert "Silver neural key" not in toggled_back.current_character_state.equipped

    # 4. Execute Turn 1 where Kaelen takes off his jacket and receives an encrypted datapad
    req_turn_1 = TurnSubmitRequest(
        user_message="Take off your synth-leather jacket so you blend in, and I hand you an encrypted datapad.",
    )
    async for _ev in _execute_turn_stream_events(camp.id, req_turn_1):
        pass

    bundle_1 = empty_repo.get_campaign_state_bundle(camp.id)
    inv_1 = bundle_1.current_character_state.inventory
    eq_1 = bundle_1.current_character_state.equipped
    assert any("datapad" in item.lower() for item in inv_1)
    assert all("jacket" not in item.lower() for item in eq_1)
    assert "Silver neural key" in inv_1

    # 5. Verify Zone 1 static prompt remains 100% identical between Turn 0 and Turn 1 while Zone 4 reflects new inventory
    msgs_t0 = assemble_four_zone_messages(
        world=world,
        character=updated,
        branch_turns=[turn_0],
        episodic_chunks=[],
        active_location=bundle_0.active_location,
        neighbors=bundle_0.neighbor_locations,
        recalled_items=[],
        pre_turn=turn_0.pre_turn,
        user_message="Check gear.",
    )
    msgs_t1 = assemble_four_zone_messages(
        world=world,
        character=updated,
        branch_turns=bundle_1.active_branch_turns,
        episodic_chunks=[],
        active_location=bundle_1.active_location,
        neighbors=bundle_1.neighbor_locations,
        recalled_items=[],
        pre_turn=bundle_1.active_branch_turns[-1].pre_turn,
        user_message="Check gear again.",
    )
    assert msgs_t0[0]["content"] == msgs_t1[0]["content"]
    assert "silver ocular implant" in msgs_t0[0]["content"]
    assert "Encrypted datapad" in msgs_t1[-1]["content"]
    assert "Armored synth-leather jacket" not in msgs_t1[-1]["content"]

    # 6. Checkout Turn 0 branch -> inventory rolls back to Turn 0 snapshot (jacket restored, datapad gone)
    rolled_back = empty_repo.checkout_turn_branch(camp.id, turn_0.id)
    assert "Armored synth-leather jacket" in rolled_back.current_character_state.equipped
    assert all("datapad" not in item.lower() for item in rolled_back.current_character_state.inventory)


async def test_edit_last_message_swipe_and_delete_last_turn_with_swipes(
    empty_repo: CantinaRepository,
) -> None:
    """Verify editing the last message creates a new swipe preserving original swipes, and deleting removes the last message and all its swipes."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    camp_id = _seed_camp_id
    bundle_0 = empty_repo.get_campaign_state_bundle(camp_id)
    root_turn_id = bundle_0.active_branch_turns[-1].id

    # Root turn cannot be deleted
    with pytest.raises(ValueError, match="Cannot delete the root opening scene turn"):
        empty_repo.delete_last_turn(camp_id)

    # 1. Submit initial Turn 1 (Swipe v1)
    orig_msg = "I order a glass of cheap synth-rye and ask about the rain."
    req_v1 = TurnSubmitRequest(user_message=orig_msg, parent_turn_id=root_turn_id)
    async for _ev in _execute_turn_stream_events(camp_id, req_v1):
        pass

    bundle_v1 = empty_repo.get_campaign_state_bundle(camp_id)
    turn_v1 = bundle_v1.active_branch_turns[-1]
    assert turn_v1.depth_index == 1
    assert turn_v1.parent_turn_id == root_turn_id
    assert turn_v1.user_message == orig_msg

    # 2. Edit the last message -> generates a new swipe (v2) with edited text while v1 keeps original text
    edited_msg = "I slide a Vespera credit chip across the zinc bar and ask to use the Backroom Ripperdoc Bay."
    req_v2 = TurnSubmitRequest(
        user_message=edited_msg,
        parent_turn_id=turn_v1.parent_turn_id,
    )
    async for _ev in _execute_turn_stream_events(camp_id, req_v2):
        pass

    bundle_v2 = empty_repo.get_campaign_state_bundle(camp_id)
    turn_v2 = bundle_v2.active_branch_turns[-1]
    assert turn_v2.id != turn_v1.id
    assert turn_v2.depth_index == 1
    assert turn_v2.parent_turn_id == root_turn_id
    assert turn_v2.user_message == edited_msg

    # Both swipes exist under root_turn_id in creation order, with v1 retaining its original text
    siblings = [t for t in bundle_v2.all_turn_nodes if t.parent_turn_id == root_turn_id]
    assert [s.id for s in siblings] == [turn_v1.id, turn_v2.id]
    assert siblings[0].user_message == orig_msg
    assert siblings[1].user_message == edited_msg

    # Checking out v1 restores the original user message on the active branch
    checked_v1 = empty_repo.checkout_turn_branch(camp_id, turn_v1.id)
    assert checked_v1.active_branch_turns[-1].user_message == orig_msg

    # Checking out v2 restores the edited user message on the active branch
    checked_v2 = empty_repo.checkout_turn_branch(camp_id, turn_v2.id)
    assert checked_v2.active_branch_turns[-1].user_message == edited_msg

    # 3. Advance to Turn 2 from v2, generate a same-prompt swipe on Turn 2 and a distinct-prompt alternate branch, then delete Turn 2
    t2_msg_a = "I inspect the surgical tray in the bay."
    req_t2_a = TurnSubmitRequest(
        user_message=t2_msg_a,
        parent_turn_id=turn_v2.id,
    )
    async for _ev in _execute_turn_stream_events(camp_id, req_t2_a):
        pass
    bundle_t2_a = empty_repo.get_campaign_state_bundle(camp_id)
    turn_2a = bundle_t2_a.active_branch_turns[-1]

    t2_msg_b = "I open the concealed storage locker inside the bay."
    req_t2_b = TurnSubmitRequest(
        user_message=t2_msg_b,
        parent_turn_id=turn_2a.parent_turn_id,
    )
    async for _ev in _execute_turn_stream_events(camp_id, req_t2_b):
        pass
    bundle_t2_b = empty_repo.get_campaign_state_bundle(camp_id)
    turn_2b = bundle_t2_b.active_branch_turns[-1]

    # Same-prompt swipe of turn_2b
    req_t2_b_swipe = TurnSubmitRequest(
        user_message=t2_msg_b,
        parent_turn_id=turn_2a.parent_turn_id,
    )
    async for _ev in _execute_turn_stream_events(camp_id, req_t2_b_swipe):
        pass
    bundle_t2_b2 = empty_repo.get_campaign_state_bundle(camp_id)
    turn_2b_swipe = bundle_t2_b2.active_branch_turns[-1]
    assert len([t for t in bundle_t2_b2.all_turn_nodes if t.parent_turn_id == turn_v2.id]) == 3

    # Delete last message (turn_2b_swipe): removes both same-prompt swipes (turn_2b + turn_2b_swipe),
    # preserves distinct-prompt sibling turn_2a, and rolls active leaf back to turn_v2.
    after_del_t2b = empty_repo.delete_last_turn(camp_id)
    assert after_del_t2b.campaign.active_leaf_turn_id == turn_v2.id
    assert len(after_del_t2b.active_branch_turns) == 2
    assert all(t.id not in {turn_2b.id, turn_2b_swipe.id} for t in after_del_t2b.all_turn_nodes)
    assert [t.id for t in after_del_t2b.all_turn_nodes if t.parent_turn_id == turn_v2.id] == [
        turn_2a.id
    ]

    # Interior node guard: turn_v2 still has child turn_2a so deleting turn_v2 is blocked
    with pytest.raises(ValueError, match="Cannot delete a turn that has descendant branches"):
        empty_repo.delete_last_turn(camp_id)

    # Checkout and delete turn_2a, then turn_v2 (preserving turn_v1), then turn_v1 -> back to Turn 0
    empty_repo.checkout_turn_branch(camp_id, turn_2a.id)
    after_del_t2a = empty_repo.delete_last_turn(camp_id)
    assert after_del_t2a.campaign.active_leaf_turn_id == turn_v2.id
    assert [t.id for t in after_del_t2a.all_turn_nodes if t.parent_turn_id == turn_v2.id] == []

    after_del_v2 = empty_repo.delete_last_turn(camp_id)
    assert after_del_v2.campaign.active_leaf_turn_id == root_turn_id
    assert [t.id for t in after_del_v2.all_turn_nodes if t.parent_turn_id == root_turn_id] == [
        turn_v1.id
    ]

    empty_repo.checkout_turn_branch(camp_id, turn_v1.id)
    after_del_v1 = empty_repo.delete_last_turn(camp_id)
    assert after_del_v1.campaign.active_leaf_turn_id == root_turn_id
    assert [t.id for t in after_del_v1.active_branch_turns] == [root_turn_id]
    assert [t.id for t in after_del_v1.all_turn_nodes] == [root_turn_id]


async def test_branch_safe_delete_preserves_developed_sibling_and_blocks_interior(
    empty_repo: CantinaRepository,
) -> None:
    """Deleting a leaf on Branch B never deletes developed sibling Branch A (even with identical prompt), and rewound interior nodes cannot be deleted."""
    _seed_world_id, _seed_char_id, camp_id = _seed_engine_scenario(empty_repo)
    root_turn_id = empty_repo.get_campaign_state_bundle(camp_id).active_branch_turns[-1].id

    # Turn 1
    async for _ev in _execute_turn_stream_events(
        camp_id, TurnSubmitRequest(user_message="I scan the room.", parent_turn_id=root_turn_id)
    ):
        pass
    t1 = empty_repo.get_campaign_state_bundle(camp_id).active_branch_turns[-1]

    # Branch A: Turn 2a -> Turn 3a
    shared_prompt = "I confront the fixer."
    async for _ev in _execute_turn_stream_events(
        camp_id, TurnSubmitRequest(user_message=shared_prompt, parent_turn_id=t1.id)
    ):
        pass
    t2a = empty_repo.get_campaign_state_bundle(camp_id).active_branch_turns[-1]

    async for _ev in _execute_turn_stream_events(
        camp_id, TurnSubmitRequest(user_message="I demand the datashard.", parent_turn_id=t2a.id)
    ):
        pass
    t3a = empty_repo.get_campaign_state_bundle(camp_id).active_branch_turns[-1]

    # Rewind to Turn 0 (root) and Turn 1 (interior): both must refuse delete
    empty_repo.checkout_turn_branch(camp_id, root_turn_id)
    with pytest.raises(ValueError, match="Cannot delete the root opening scene turn"):
        empty_repo.delete_last_turn(camp_id)

    empty_repo.checkout_turn_branch(camp_id, t1.id)
    with pytest.raises(ValueError, match="Cannot delete a turn that has descendant branches"):
        empty_repo.delete_last_turn(camp_id)

    # Branch B off Turn 1 using the EXACT same prompt as Turn 2a
    async for _ev in _execute_turn_stream_events(
        camp_id, TurnSubmitRequest(user_message=shared_prompt, parent_turn_id=t1.id)
    ):
        pass
    t2b = empty_repo.get_campaign_state_bundle(camp_id).active_branch_turns[-1]
    assert t2b.id != t2a.id

    # Deleting t2b must remove ONLY t2b and leave developed Branch A (t2a -> t3a) untouched!
    after = empty_repo.delete_last_turn(camp_id)
    assert after.campaign.active_leaf_turn_id == t1.id
    remaining_ids = {t.id for t in after.all_turn_nodes}
    assert t2b.id not in remaining_ids
    assert {root_turn_id, t1.id, t2a.id, t3a.id}.issubset(remaining_ids)

    # Switching back to Branch A tip succeeds cleanly
    restored_a = empty_repo.checkout_turn_branch(camp_id, t3a.id)
    assert [t.id for t in restored_a.active_branch_turns] == [root_turn_id, t1.id, t2a.id, t3a.id]


async def test_max_eight_neighbors_and_passage_hub_reconnection(
    empty_repo: CantinaRepository,
) -> None:
    """Verify a node is capped at 8 neighbors (N..NW) and a 9th spawns a directional Passage Hub that reconnects nodes in that direction safely across branches."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    camp_id = _seed_camp_id
    bundle_0 = empty_repo.get_campaign_state_bundle(camp_id)
    world_id = bundle_0.campaign.world_id
    main_bar_id = bundle_0.active_location.id
    root_turn_id = bundle_0.active_branch_turns[-1].id

    # Initially Main Floor has 3 neighbors: Backroom Ripperdoc Bay (N), VIP Mezzanine (E), Cargo Alley (W)
    initial_nbs = empty_repo.get_neighbor_locations(
        world_id, main_bar_id, valid_turn_ids={root_turn_id}
    )
    assert len(initial_nbs) == 3

    # Add 5 more improvised locations on root_turn_id so Main Floor reaches the maximum of 8 adjacent nodes
    extra_dirs = ["NE", "SE", "S", "SW", "NW"]
    for idx, cdir in enumerate(extra_dirs):
        empty_repo.add_improvised_location(
            world_id=world_id,
            from_location_id=main_bar_id,
            created_at_turn_id=root_turn_id,
            spec=ImprovisedLocationSpec(
                name=f"Sector Room {idx + 4}",
                summary=f"Adjoining room {idx + 4}.",
                description=f"Room {idx + 4} branching {cdir} from the main floor.",
                compass_direction=cdir,  # type: ignore[arg-type]
                entry_direction_label=f"{cdir} Doorway {idx + 4}",
                return_direction_label="Back to Main Floor",
                distance_meters=20,
            ),
            valid_turn_ids={root_turn_id},
        )

    nbs_at_8 = empty_repo.get_neighbor_locations(
        world_id, main_bar_id, valid_turn_ids={root_turn_id}
    )
    assert len(nbs_at_8) == 8
    assert {nb.compass_direction for nb in nbs_at_8} == set(COMPASS_DIRECTIONS)
    assert all(not nb.destination.is_hub for nb in nbs_at_8)

    # Create a new turn (Turn 1) so we can also test branch rollback of the 9th-node Hub rewiring
    req_t1 = TurnSubmitRequest(
        user_message="I stay at the bar and look around the room.",
        parent_turn_id=root_turn_id,
    )
    async for _ev in _execute_turn_stream_events(camp_id, req_t1):
        pass
    bundle_t1 = empty_repo.get_campaign_state_bundle(camp_id)
    turn_1_id = bundle_t1.active_branch_turns[-1].id
    branch_turn_ids = {root_turn_id, turn_1_id}

    # Now create a 9th neighbor from Main Floor in the North ('N') direction on Turn 1
    ninth_loc = empty_repo.add_improvised_location(
        world_id=world_id,
        from_location_id=main_bar_id,
        created_at_turn_id=turn_1_id,
        spec=ImprovisedLocationSpec(
            name="Northern Smuggler Vault",
            summary="Hidden vault to the north.",
            description="An armored vault concealed behind the north bulkhead.",
            compass_direction="N",
            entry_direction_label="Armored North Bulkhead",
            return_direction_label="Vault Door South",
            distance_meters=140,
        ),
        valid_turn_ids=branch_turn_ids,
    )
    assert ninth_loc.name == "Northern Smuggler Vault"
    assert ninth_loc.is_hub is False

    # Main Floor must still have exactly 8 neighbors, and its 'N' neighbor is now 'North Passage' (is_hub=True)
    nbs_after_9 = empty_repo.get_neighbor_locations(
        world_id, main_bar_id, valid_turn_ids=branch_turn_ids
    )
    assert len(nbs_after_9) == 8
    north_nb = next(nb for nb in nbs_after_9 if nb.compass_direction == "N")
    assert north_nb.destination.is_hub is True
    assert "North Passage" in north_nb.destination.name

    # Both the original North neighbor ('Backroom Ripperdoc Bay') and the 9th node ('Northern Smuggler Vault')
    # are now connected to the North Passage hub!
    hub_nbs = empty_repo.get_neighbor_locations(
        world_id, north_nb.destination.id, valid_turn_ids=branch_turn_ids
    )
    hub_dest_names = {nb.destination.name for nb in hub_nbs}
    assert "The Neon Rust Main Floor" in hub_dest_names
    assert "Backroom Ripperdoc Bay" in hub_dest_names
    assert "Northern Smuggler Vault" in hub_dest_names

    # Adding a 10th node in 'N' from Main Floor attaches to the existing North Passage hub without exceeding 8 on Main Floor
    tenth_loc = empty_repo.add_improvised_location(
        world_id=world_id,
        from_location_id=main_bar_id,
        created_at_turn_id=turn_1_id,
        spec=ImprovisedLocationSpec(
            name="North Generator Alcove",
            summary="Generator room off the north passage.",
            description="Humming auxiliary generator alcove.",
            compass_direction="N",
            entry_direction_label="Grated Generator Door",
            return_direction_label="Back to North Passage",
            distance_meters=20,
        ),
        valid_turn_ids=branch_turn_ids,
    )
    assert tenth_loc.name == "North Generator Alcove"
    nbs_after_10 = empty_repo.get_neighbor_locations(
        world_id, main_bar_id, valid_turn_ids=branch_turn_ids
    )
    assert len(nbs_after_10) == 8
    hub_nbs_after_10 = empty_repo.get_neighbor_locations(
        world_id, north_nb.destination.id, valid_turn_ids=branch_turn_ids
    )
    assert "North Generator Alcove" in {nb.destination.name for nb in hub_nbs_after_10}

    # Checking out Turn 0 (before the 9th node was created) sees the original direct connection to Backroom Ripperdoc Bay!
    nbs_on_root_branch = empty_repo.get_neighbor_locations(
        world_id, main_bar_id, valid_turn_ids={root_turn_id}
    )
    assert len(nbs_on_root_branch) == 8
    root_north_nb = next(nb for nb in nbs_on_root_branch if nb.compass_direction == "N")
    assert root_north_nb.destination.name == "Backroom Ripperdoc Bay"
    assert root_north_nb.destination.is_hub is False


async def test_location_override_affects_next_turn_and_swipe(
    empty_repo: CantinaRepository,
) -> None:
    """Verify overriding the current location updates the active turn state and injects the overridden location on the next turn or swipe."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    camp_id = _seed_camp_id
    bundle_0 = empty_repo.get_campaign_state_bundle(camp_id)
    world = empty_repo.get_world(bundle_0.campaign.world_id)
    mezzanine = next(loc for loc in world.locations if "Mezzanine" in loc.name)
    cooling_tunnels = next(loc for loc in world.locations if "Cooling Tunnels" in loc.name)

    # 1. Execute Turn 1 (stays in Main Floor)
    req_t1 = TurnSubmitRequest(user_message="I look around the room.")
    async for _ev in _execute_turn_stream_events(camp_id, req_t1):
        pass
    bundle_t1 = empty_repo.get_campaign_state_bundle(camp_id)
    assert bundle_t1.active_location.name == "The Neon Rust Main Floor"
    main_floor_id = bundle_t1.active_location.id

    # 2. Player overrides location alone while NOT in a party -> non-party Kira stays put in Main Floor
    overridden_bundle = empty_repo.override_campaign_location(camp_id, mezzanine.id)
    assert overridden_bundle.active_location.id == mezzanine.id
    assert overridden_bundle.active_location.name == "Shadowed VIP Mezzanine"
    assert overridden_bundle.character_states[_seed_char_id].current_location_id == main_floor_id
    assert _seed_char_id not in overridden_bundle.present_character_ids

    # 3. Next Turn (Turn 2) automatically starts in 'Shadowed VIP Mezzanine' (solo turn)
    req_t2 = TurnSubmitRequest(user_message="I lean over the railing and watch the entrance.")
    async for _ev in _execute_turn_stream_events(camp_id, req_t2):
        pass
    bundle_t2 = empty_repo.get_campaign_state_bundle(camp_id)
    assert bundle_t2.active_location.id == mezzanine.id

    # 4. Now override location to 'Sub-Basement Cooling Tunnels' and SWIPE Turn 2 (branching from Turn 1 with override_location_id)
    empty_repo.override_campaign_location(camp_id, cooling_tunnels.id)
    turn_2 = bundle_t2.active_branch_turns[-1]
    req_swipe_t2 = TurnSubmitRequest(
        user_message=turn_2.user_message,
        parent_turn_id=turn_2.parent_turn_id,
        override_location_id=cooling_tunnels.id,
    )
    async for _ev in _execute_turn_stream_events(camp_id, req_swipe_t2):
        pass
    bundle_swipe = empty_repo.get_campaign_state_bundle(camp_id)
    assert bundle_swipe.active_location.id == cooling_tunnels.id
    assert bundle_swipe.active_location.name == "Sub-Basement Cooling Tunnels"
    assert bundle_swipe.character_states[_seed_char_id].current_location_id == main_floor_id

    # 5. When Kira starts in the player's party, default override & swipe-with-override carry Kira along
    party_camp = empty_repo.create_campaign(
        name="Party Override Campaign",
        world_id=_seed_world_id,
        character_id=_seed_char_id,
        start_in_party_character_ids=[_seed_char_id],
    )
    async for _ev in _execute_turn_stream_events(party_camp.id, TurnSubmitRequest(user_message="I scan the room.")):
        pass
    party_overridden = empty_repo.override_campaign_location(party_camp.id, mezzanine.id)
    assert party_overridden.active_location.id == mezzanine.id
    assert party_overridden.current_character_state.current_location_id == mezzanine.id
    assert _seed_char_id in party_overridden.present_character_ids
    async for _ev in _execute_turn_stream_events(party_camp.id, TurnSubmitRequest(user_message="We watch from the rail.")):
        pass
    party_t2 = empty_repo.get_campaign_state_bundle(party_camp.id).active_branch_turns[-1]
    async for _ev in _execute_turn_stream_events(
        party_camp.id,
        TurnSubmitRequest(
            user_message=party_t2.user_message,
            parent_turn_id=party_t2.parent_turn_id,
            override_location_id=cooling_tunnels.id,
        ),
    ):
        pass
    party_swipe = empty_repo.get_campaign_state_bundle(party_camp.id)
    assert party_swipe.active_location.id == cooling_tunnels.id
    assert party_swipe.current_character_state.current_location_id == cooling_tunnels.id


async def test_item_equip_toggle_applies_from_next_turn(
    empty_repo: CantinaRepository,
) -> None:
    """Verify equipping or unequipping an item via toggle_campaign_item_equip updates leaf turn and persists across subsequent turns."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    camp_id = _seed_camp_id
    bundle_0 = empty_repo.get_campaign_state_bundle(camp_id)
    # Kira Vance starts with equipped clothes and carried items
    assert "Diagnostic medical penlight" in bundle_0.current_character_state.inventory
    assert "Diagnostic medical penlight" not in bundle_0.current_character_state.equipped

    # 1. Player equips the penlight
    eq_bundle = empty_repo.toggle_campaign_item_equip(
        camp_id,
        item="Diagnostic medical penlight",
        action="equip",
    )
    assert "Diagnostic medical penlight" in eq_bundle.current_character_state.equipped
    assert "Diagnostic medical penlight" not in eq_bundle.current_character_state.inventory

    # 2. Advance to Turn 1 - penlight should remain equipped in Turn 1 character state
    req_t1 = TurnSubmitRequest(user_message="Do you have that diagnostic penlight handy?")
    async for _ev in _execute_turn_stream_events(camp_id, req_t1):
        pass

    bundle_t1 = empty_repo.get_campaign_state_bundle(camp_id)
    assert "Diagnostic medical penlight" in bundle_t1.current_character_state.equipped
    assert "Diagnostic medical penlight" not in bundle_t1.current_character_state.inventory

    # 3. Unequip the penlight on Turn 1
    uneq_bundle = empty_repo.toggle_campaign_item_equip(
        camp_id,
        item="Diagnostic medical penlight",
        action="unequip",
    )
    assert "Diagnostic medical penlight" in uneq_bundle.current_character_state.inventory
    assert "Diagnostic medical penlight" not in uneq_bundle.current_character_state.equipped

    # 4. Advance to Turn 2 - penlight remains unequipped in inventory
    req_t2 = TurnSubmitRequest(user_message="Put it back in your kit.")
    async for _ev in _execute_turn_stream_events(camp_id, req_t2):
        pass

    bundle_t2 = empty_repo.get_campaign_state_bundle(camp_id)
    assert "Diagnostic medical penlight" in bundle_t2.current_character_state.inventory
    assert "Diagnostic medical penlight" not in bundle_t2.current_character_state.equipped



async def test_manual_linked_location_creation_is_branch_bound(
    empty_repo: CantinaRepository,
) -> None:
    """Verify manually created linked rooms appear with the chosen direction/distance and roll back with their turn."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    camp_id = _seed_camp_id
    bundle_0 = empty_repo.get_campaign_state_bundle(camp_id)
    clinic = next(l for l in bundle_0.visible_locations if "Ripperdoc" in l.name)

    req = TurnSubmitRequest(user_message="I look around the room.")
    async for _ev in _execute_turn_stream_events(camp_id, req):
        pass

    bundle = empty_repo.create_linked_location(
        camp_id,
        from_location_id=clinic.id,
        name="Hidden Pharmacy",
        description="Shelves of contraband suppressants behind a false wall.",
        environmental_tags=["shelves", "cold light"],
        compass_direction="E",
        distance_meters=350,
    )
    new_loc = next(l for l in bundle.visible_locations if l.name == "Hidden Pharmacy")
    assert new_loc.environmental_tags == ["shelves", "cold light"]
    edge = next(
        e for e in bundle.visible_edges
        if e.from_location_id == clinic.id and e.to_location_id == new_loc.id
    )
    assert edge.compass_direction == "E"
    assert edge.distance_meters == 350
    assert any(
        e.from_location_id == new_loc.id and e.to_location_id == clinic.id
        for e in bundle.visible_edges
    )

    # Deleting the turn the room was bound to removes it
    after = empty_repo.delete_last_turn(camp_id)
    assert all(l.name != "Hidden Pharmacy" for l in after.visible_locations)


async def test_campaign_item_equip_actions_add_and_remove(empty_repo: CantinaRepository) -> None:
    """Verify item management on active leaf turn supports add, equip, unequip, and remove."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    camp_id = _seed_camp_id
    char_id = _seed_char_id

    # Add a new carried item
    bundle = empty_repo.toggle_campaign_item_equip(
        camp_id,
        item="Sub-dermal Lockpick",
        action="add",
        target="inventory",
        character_id=char_id,
    )
    st = bundle.character_states[char_id]
    assert "Sub-dermal Lockpick" in st.inventory

    # Equip the item
    bundle = empty_repo.toggle_campaign_item_equip(
        camp_id,
        item="Sub-dermal Lockpick",
        action="equip",
        character_id=char_id,
    )
    st = bundle.character_states[char_id]
    assert "Sub-dermal Lockpick" in st.equipped
    assert "Sub-dermal Lockpick" not in st.inventory

    # Unequip back to inventory
    bundle = empty_repo.toggle_campaign_item_equip(
        camp_id,
        item="Sub-dermal Lockpick",
        action="unequip",
        character_id=char_id,
    )
    st = bundle.character_states[char_id]
    assert "Sub-dermal Lockpick" in st.inventory
    assert "Sub-dermal Lockpick" not in st.equipped

    # Remove the item
    bundle = empty_repo.toggle_campaign_item_equip(
        camp_id,
        item="Sub-dermal Lockpick",
        action="remove",
        character_id=char_id,
    )
    st = bundle.character_states[char_id]
    assert "Sub-dermal Lockpick" not in st.inventory
    assert "Sub-dermal Lockpick" not in st.equipped


async def test_campaign_scoped_character_memories(empty_repo: CantinaRepository) -> None:
    """Verify memory shards edited in a campaign are strictly campaign-scoped and indexed."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    camp_id = _seed_camp_id
    char_id = _seed_char_id

    # Get original shards
    orig_char = empty_repo.get_character(char_id)
    orig_titles = [m.title for m in orig_char.memory_shards]
    assert len(orig_titles) > 0

    new_shards = [
        MemoryShard(
            title="A Secret Promise in Neon Rust",
            content="Kira promised never to return to the lower sub-levels after the incident.",
            keywords=["promise", "sub-levels", "secret"],
            emotional_weight=0.9,
        )
    ]

    bundle = await empty_repo.aupdate_campaign_character_memories(
        campaign_id=camp_id,
        character_id=char_id,
        memory_shards=new_shards,
    )

    # 1. Bundle contains character_records with new shard
    assert char_id in bundle.character_records
    assert [m.title for m in bundle.character_records[char_id].memory_shards] == ["A Secret Promise in Neon Rust"]

    # 2. get_character with campaign_id returns campaign-scoped shards
    camp_char = empty_repo.get_character(char_id, campaign_id=camp_id)
    assert [m.title for m in camp_char.memory_shards] == ["A Secret Promise in Neon Rust"]

    # 3. Base character remains unchanged!
    base_char = empty_repo.get_character(char_id)
    assert [m.title for m in base_char.memory_shards] == orig_titles

    # 4. Search in this campaign retrieves campaign shard
    recalled = await empty_repo.vector_store.search_memories(
        queries=["secret promise"],
        mentioned_entities=["sub-levels"],
        world_id=_seed_world_id,
        character_id=char_id,
        campaign_id=camp_id,
        valid_branch_turn_ids=set(),
    )
    assert any("Secret Promise" in item.title for item in recalled)


async def test_clerk_character_memories_extraction_dedup_and_room_isolation(
    empty_repo: CantinaRepository,
) -> None:
    """
    Verify Phase 4 Clerk extracts personal memories (traumas, bondings, betrayals, revelations, vows),
    enforces room presence isolation, suppresses permanent memory redundancy, and deduplicates multi-turn scenes.
    """
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    camp_id = _seed_camp_id
    kira_id = _seed_char_id
    world_id = _seed_world_id

    kira = empty_repo.get_character(kira_id, campaign_id=camp_id)
    orig_count = len(kira.memory_shards)

    # Create a second character who is in a DIFFERENT room (not in present_characters)
    absent_draft = await generate_character_draft(
        CharacterWizardSeed(
            name="Jax Mercer",
            archetype="Ex-corp courier",
            personality_keywords=["cynical", "observant"],
        ),
        world=empty_repo.get_world(world_id),
    )
    jax = empty_repo.create_character_from_draft(absent_draft, world_id=world_id)
    jax_orig_count = len(jax.memory_shards)

    bundle0 = empty_repo.get_campaign_state_bundle(camp_id)
    root_turn = bundle0.active_branch_turns[-1]
    active_loc = bundle0.active_location
    neighbors = bundle0.neighbor_locations

    # Turn 1: User confesses a bitter betrayal to Kira in the cantina (Jax is NOT present)
    turn1 = empty_repo.save_turn_node(
        turn_id="turn_mem_1",
        campaign_id=camp_id,
        parent_turn_id=root_turn.id,
        depth_index=1,
        user_message="I have to confess: I betrayed you and sold your clinic's frequency to the Syndicate.",
        actor_id=kira_id,
        raw_prose='*Kira freezes, her cybernetic hand trembling.* "You betrayed me to the Syndicate? After everything?"',
        cognition=CognitionBlock(
            recall="Recalling the Syndicate raid.",
            feeling="Stunned betrayal",
            valence=-0.8,
            arousal=0.9,
            want="Confront the user over the betrayal",
            plan="Demand the truth",
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="guilty confession",
            subtext_interpretation="User admits betraying Kira to the Syndicate",
            mentioned_entities=["Syndicate", "Kira"],
            memory_search_queries=["Syndicate betrayal"],
            spatial_intent="stay",
        ),
        world_snapshot=root_turn.world_snapshot.model_copy(update={"turn_id": "turn_mem_1"}),
        character_state=root_turn.character_state.model_copy(update={"turn_id": "turn_mem_1"}),
        recalled_items=[],
    )

    await run_phase4_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp_id,
        world_id=world_id,
        character=kira,
        completed_turn=turn1,
        active_location=active_loc,
        neighbors=neighbors,
        present_characters=[kira],  # Jax is in another room
    )

    bundle1 = empty_repo.get_campaign_state_bundle(camp_id)
    kira_shards_t1 = bundle1.character_records[kira_id].memory_shards
    assert len(kira_shards_t1) == orig_count + 1
    ephemeral_t1 = [s for s in kira_shards_t1 if s.origin == "clerk_ephemeral"]
    assert len(ephemeral_t1) == 1
    assert ephemeral_t1[0].significance == "betrayal"
    assert ephemeral_t1[0].anchor_turn_id == "turn_mem_1"
    assert ephemeral_t1[0].created_at_depth == 1

    # Jax (absent) must NOT have received any memory from this scene
    jax_after_t1 = empty_repo.get_character(jax.id, campaign_id=camp_id)
    assert len(jax_after_t1.memory_shards) == jax_orig_count

    # Turn 2: Multi-turn continuation of the exact same betrayal argument -> should supersede Turn 1's ephemeral shard, NOT add a 2nd duplicate!
    kira_t1_rec = bundle1.character_records[kira_id]
    turn2 = empty_repo.save_turn_node(
        turn_id="turn_mem_2",
        campaign_id=camp_id,
        parent_turn_id="turn_mem_1",
        depth_index=2,
        user_message="I lied to you and sold you out to the Syndicate because they threatened my family.",
        actor_id=kira_id,
        raw_prose='*She slams her glass down.* "You still betrayed me to the Syndicate and broke my trust!"',
        cognition=CognitionBlock(
            recall="User betrayed her to the Syndicate.",
            feeling="Bitter anger",
            valence=-0.85,
            arousal=0.85,
            want="Process the Syndicate betrayal",
            plan="Step back from the bar",
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="desperate",
            subtext_interpretation="Continuing the Syndicate betrayal confrontation",
            mentioned_entities=["Syndicate", "Kira"],
            memory_search_queries=["Syndicate betrayal"],
            spatial_intent="stay",
        ),
        world_snapshot=turn1.world_snapshot.model_copy(update={"turn_id": "turn_mem_2"}),
        character_state=turn1.character_state.model_copy(update={"turn_id": "turn_mem_2"}),
        recalled_items=[],
    )

    await run_phase4_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp_id,
        world_id=world_id,
        character=kira_t1_rec,
        completed_turn=turn2,
        active_location=active_loc,
        neighbors=neighbors,
        present_characters=[kira_t1_rec],
    )

    bundle2 = empty_repo.get_campaign_state_bundle(camp_id)
    kira_shards_t2 = bundle2.character_records[kira_id].memory_shards
    ephemeral_t2 = [s for s in kira_shards_t2 if s.origin == "clerk_ephemeral"]
    # Still only 1 active ephemeral memory on the branch (updated in-place), preserving original created_at_depth == 1
    assert len(ephemeral_t2) == 1
    assert ephemeral_t2[0].anchor_turn_id == "turn_mem_2"
    assert ephemeral_t2[0].created_at_depth == 1


async def test_clerk_ephemeral_memory_branch_isolation_promotion_and_40_turn_compaction(
    empty_repo: CantinaRepository,
) -> None:
    """
    Verify:
    1. Ephemeral Clerk memories are branch-isolated (invisible on alternate branches).
    2. Manually promoted memories (origin='clerk_promoted') are never compacted.
    3. Unpromoted ephemeral memories aged >= 40 turns are automatically compacted into a single 'compacted' permanent memory.
    4. Rewinding before the compaction turn restores the original ephemeral memories.
    """
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    camp_id = _seed_camp_id
    kira_id = _seed_char_id
    world_id = _seed_world_id

    bundle0 = empty_repo.get_campaign_state_bundle(camp_id)
    root_turn = bundle0.active_branch_turns[-1]
    active_loc = bundle0.active_location
    neighbors = bundle0.neighbor_locations
    kira = bundle0.character_records[kira_id]

    # Branch A, Turn 1: A solemn vow is made (creates ephemeral memory 1 at depth 1)
    turn_a1 = empty_repo.save_turn_node(
        turn_id="turn_branch_a1",
        campaign_id=camp_id,
        parent_turn_id=root_turn.id,
        depth_index=1,
        user_message="I solemnly swear an oath on my life that I will help you rebuild the clinic.",
        actor_id=kira_id,
        raw_prose='*Kira nods slowly.* "I will hold you to that solemn vow."',
        cognition=CognitionBlock(
            recall="",
            feeling="Cautious hope",
            valence=0.5,
            arousal=0.6,
            want="Hold user to the vow",
            plan="Accept the oath",
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="sincere",
            subtext_interpretation="Swearing an oath",
            mentioned_entities=["clinic", "Kira"],
            memory_search_queries=["oath clinic"],
            spatial_intent="stay",
        ),
        world_snapshot=root_turn.world_snapshot.model_copy(update={"turn_id": "turn_branch_a1"}),
        character_state=root_turn.character_state.model_copy(update={"turn_id": "turn_branch_a1"}),
        recalled_items=[],
    )
    await run_phase4_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp_id,
        world_id=world_id,
        character=kira,
        completed_turn=turn_a1,
        active_location=active_loc,
        neighbors=neighbors,
        present_characters=[kira],
    )

    # Branch B, Turn 1 (sibling swipe from root_turn): Ordinary banter, no vow
    turn_b1 = empty_repo.save_turn_node(
        turn_id="turn_branch_b1",
        campaign_id=camp_id,
        parent_turn_id=root_turn.id,
        depth_index=1,
        user_message="Just pour me a synth-ale.",
        actor_id=kira_id,
        raw_prose='*She slides a glass across the counter.* "On the house."',
        cognition=CognitionBlock(
            recall="",
            feeling="Calm",
            valence=0.1,
            arousal=0.3,
            want="Serve drink",
            plan="Pour synth-ale",
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="casual",
            subtext_interpretation="Ordering a drink",
            mentioned_entities=[],
            memory_search_queries=["synth-ale"],
            spatial_intent="stay",
        ),
        world_snapshot=root_turn.world_snapshot.model_copy(update={"turn_id": "turn_branch_b1"}),
        character_state=root_turn.character_state.model_copy(update={"turn_id": "turn_branch_b1"}),
        recalled_items=[],
    )
    # On Branch B, the vow memory from Branch A must NOT be visible!
    bundle_b = empty_repo.get_campaign_state_bundle(camp_id)
    shards_on_b = bundle_b.character_records[kira_id].memory_shards
    assert not any(s.origin == "clerk_ephemeral" for s in shards_on_b)

    # Switch back to Branch A
    empty_repo.checkout_turn_branch(camp_id, "turn_branch_a1")
    bundle_a = empty_repo.get_campaign_state_bundle(camp_id)
    shards_on_a = bundle_a.character_records[kira_id].memory_shards
    ephemeral_on_a = [s for s in shards_on_a if s.origin == "clerk_ephemeral"]
    assert len(ephemeral_on_a) == 1
    assert ephemeral_on_a[0].significance == "vow"

    # Manually promote the first vow memory so it becomes permanent ('clerk_promoted')
    promoted_shards = [
        s.model_copy(update={"origin": "clerk_promoted"}) if s.origin == "clerk_ephemeral" else s
        for s in shards_on_a
    ]
    # Also add three unpromoted ephemeral memories at depths 2, 3, and 4 (matching >= 3 batch threshold)
    ephem_shard_1 = MemoryShard(
        id="ephem_test_1",
        title="Trauma in Sector 4",
        content="Kira witnessed the reactor breach in Sector 4 and was haunted by the sirens.",
        keywords=["Sector 4", "reactor", "sirens"],
        emotional_weight=0.85,
        origin="clerk_ephemeral",
        significance="trauma",
        anchor_turn_id="turn_branch_a1",
        created_at_depth=2,
    )
    ephem_shard_2 = MemoryShard(
        id="ephem_test_2",
        title="Helix Lab Revelation",
        content="Kira discovered that Helix Lab engineered the neural plague affecting the docks.",
        keywords=["Helix Lab", "plague", "docks"],
        emotional_weight=0.9,
        origin="clerk_ephemeral",
        significance="revelation",
        anchor_turn_id="turn_branch_a1",
        created_at_depth=3,
    )
    ephem_shard_3 = MemoryShard(
        id="ephem_test_3",
        title="Dockside Patrol Sighting",
        content="Kira spotted Helix sweepers moving containers near Pier 7.",
        keywords=["Pier 7", "patrol", "containers"],
        emotional_weight=0.65,
        origin="clerk_ephemeral",
        significance="revelation",
        anchor_turn_id="turn_branch_a1",
        created_at_depth=4,
    )
    await empty_repo.aupdate_campaign_character_memories(
        campaign_id=camp_id,
        character_id=kira_id,
        memory_shards=[*promoted_shards, ephem_shard_1, ephem_shard_2, ephem_shard_3],
    )

    # Now simulate Turn at depth 45 (age of ephem_shard_1 is 43 >= 40, age of ephem_shard_2 is 42 >= 40)
    kira_before_compact = empty_repo.get_campaign_state_bundle(camp_id).character_records[kira_id]
    turn_a45 = empty_repo.save_turn_node(
        turn_id="turn_branch_a45",
        campaign_id=camp_id,
        parent_turn_id="turn_branch_a1",
        depth_index=45,
        user_message="Let's check the inventory.",
        actor_id=kira_id,
        raw_prose='*Kira checks the supply crates.* "All accounted for."',
        cognition=CognitionBlock(
            recall="",
            feeling="Focused",
            valence=0.2,
            arousal=0.3,
            want="Check supplies",
            plan="Inspect crates",
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="neutral",
            subtext_interpretation="Checking supplies",
            mentioned_entities=[],
            memory_search_queries=["supplies"],
            spatial_intent="stay",
        ),
        world_snapshot=turn_a1.world_snapshot.model_copy(update={"turn_id": "turn_branch_a45"}),
        character_state=turn_a1.character_state.model_copy(update={"turn_id": "turn_branch_a45"}),
        recalled_items=[],
    )

    await run_phase4_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp_id,
        world_id=world_id,
        character=kira_before_compact,
        completed_turn=turn_a45,
        active_location=active_loc,
        neighbors=neighbors,
        present_characters=[kira_before_compact],
        ephemeral_lifespan_turns=40,
    )

    bundle_a45 = empty_repo.get_campaign_state_bundle(camp_id)
    shards_a45 = bundle_a45.character_records[kira_id].memory_shards

    # 1. The manually promoted memory is untouched!
    assert any(s.origin == "clerk_promoted" and s.significance == "vow" for s in shards_a45)
    # 2. The three aged ephemeral memories were compacted into 1 'compacted' permanent memory!
    assert not any(s.origin == "clerk_ephemeral" for s in shards_a45)
    compacted_list = [s for s in shards_a45 if s.origin == "compacted"]
    assert len(compacted_list) == 1
    assert compacted_list[0].significance == "consolidated"

    # 3. If user rewinds back to turn_branch_a1 (before compaction turn_branch_a45), the 3 ephemeral memories are restored!
    empty_repo.checkout_turn_branch(camp_id, "turn_branch_a1")
    bundle_rewound = empty_repo.get_campaign_state_bundle(camp_id)
    shards_rewound = bundle_rewound.character_records[kira_id].memory_shards
    assert len([s for s in shards_rewound if s.origin == "clerk_ephemeral"]) == 3
    assert not any(s.origin == "compacted" for s in shards_rewound)


async def test_scene_flags_fifo_cap_and_teleport_reset(
    empty_repo: CantinaRepository,
) -> None:
    """Verify max_scene_flags configuration affects FIFO cap and admin location change maintains only new location marker."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    import json
    from app.config import settings

    camp = empty_repo.get_campaign(_seed_camp_id)
    leaf = empty_repo.get_turn_node(camp.active_leaf_turn_id)
    # Give leaf 15 flags
    conn = empty_repo._connect()
    try:
        conn.execute(
            "UPDATE world_state_snapshots SET scene_flags_json = ? WHERE turn_id = ?",
            (json.dumps([f"flag_{i}" for i in range(15)]), leaf.id),
        )
        conn.commit()
    finally:
        conn.close()

    # Teleport to another location -> must maintain only the new location marker
    world = empty_repo.get_world(camp.world_id)
    other_loc = next(loc for loc in world.locations if loc.id != leaf.world_snapshot.active_location_id)
    empty_repo.override_campaign_location(camp.id, other_loc.id)

    updated_bundle = empty_repo.get_campaign_state_bundle(camp.id)
    assert updated_bundle.current_world_snapshot.scene_flags == [f"At {other_loc.name}"]

    # Test settings configuration
    old_max = settings.memory_config.max_scene_flags
    try:
        settings.memory_config.max_scene_flags = 5
        trimmed = merge_scene_flags(
            [f"flag_{i}" for i in range(8)],
            ["new_flag_1", "new_flag_2"],
            max_flags=settings.memory_config.max_scene_flags,
        )
        assert len(trimmed) == 5
        assert trimmed == ["flag_5", "flag_6", "flag_7", "new_flag_1", "new_flag_2"]
    finally:
        settings.memory_config.max_scene_flags = old_max


def test_assemble_four_zone_trims_oldest_zone3_turns_to_protect_zone1(
    empty_repo: CantinaRepository,
) -> None:
    """When context budget is tight, oldest Zone 3 turns drop first while Zone 1, Zone 2, and Zone 4 stay intact."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    from app.engine.phase2_context import (
        estimate_messages_tokens,
        resolve_actor_context_ceiling,
    )
    from app.schemas.turn import EpisodicChunkRecord

    camp = empty_repo.get_campaign(_seed_camp_id)
    bundle = empty_repo.get_campaign_state_bundle(camp.id)
    world = empty_repo.get_world(camp.world_id)
    char = bundle.character_records[camp.character_id]
    turn0 = bundle.active_branch_turns[0]

    chunk = EpisodicChunkRecord(
        id="chunk_1",
        campaign_id=camp.id,
        start_turn_depth=0,
        end_turn_depth=0,
        leaf_turn_id=turn0.id,
        summary_text="Opening scene established inside The Neon Rust.",
        created_at="2026-01-01T00:00:00Z",
    )

    filler = "Neon rain drums against armored shutters along Sector 9. " * 25
    turns = [turn0]
    for idx in range(1, 6):
        turns.append(
            turn0.model_copy(
                update={
                    "id": f"turn_trim_{idx}",
                    "depth_index": idx,
                    "user_message": f"UNIQUE_USER_TURN_{idx}: {filler}",
                    "raw_prose": f"UNIQUE_PROSE_TURN_{idx}: {filler}",
                }
            )
        )

    untrimmed = assemble_four_zone_messages(
        world=world,
        character=char,
        branch_turns=turns,
        episodic_chunks=[chunk],
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        recalled_items=[],
        pre_turn=turn0.pre_turn,
        user_message="Latest user prompt.",
        working_memory_turns=12,
    )

    # Pick a budget that fits Zone 1 + Zone 2 + Zone 4 + 2 newest Zone 3 turns, but NOT all 5 turns
    base_and_two_newest = [
        untrimmed[0],
        untrimmed[1],
        *untrimmed[-5:],  # 2 turns (4 msgs) + Zone 4
    ]
    target_input = estimate_messages_tokens(base_and_two_newest) + 50
    max_ctx = target_input + 1024 + 256

    trimmed = assemble_four_zone_messages(
        world=world,
        character=char,
        branch_turns=turns,
        episodic_chunks=[chunk],
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        recalled_items=[],
        pre_turn=turn0.pre_turn,
        user_message="Latest user prompt.",
        working_memory_turns=12,
        max_context_tokens=max_ctx,
        reserved_output_tokens=1024,
    )

    assert trimmed[0] == untrimmed[0]  # Zone 1 completely untouched
    assert trimmed[1] == untrimmed[1]  # Zone 2 preserved
    assert trimmed[-1] == untrimmed[-1]  # Zone 4 untouched
    joined_z3 = "\n".join(m["content"] for m in trimmed[2:-1])
    assert "UNIQUE_USER_TURN_1" not in joined_z3
    assert "UNIQUE_USER_TURN_2" not in joined_z3
    assert "UNIQUE_USER_TURN_5" in joined_z3
    assert estimate_messages_tokens(trimmed) + 1024 + 256 <= max_ctx

    # Impossible tiny budget drops Zone 3 & Zone 2 fallback, yet NEVER drops Zone 1 or Zone 4
    tiny = assemble_four_zone_messages(
        world=world,
        character=char,
        branch_turns=turns,
        episodic_chunks=[chunk],
        active_location=bundle.active_location,
        neighbors=bundle.neighbor_locations,
        recalled_items=[],
        pre_turn=turn0.pre_turn,
        user_message="Latest user prompt.",
        working_memory_turns=12,
        max_context_tokens=4096,
        reserved_output_tokens=3000,
    )
    assert tiny == [untrimmed[0], untrimmed[-1]]
    assert resolve_actor_context_ceiling is not None


def test_resolve_actor_context_ceiling_skips_non_native_ollama_providers() -> None:
    from app.config import ModelProfile
    from app.engine.phase2_context import resolve_actor_context_ceiling
    from app.providers.endpoint import ResolvedEndpoint
    from app.providers.probe import probe_service
    from app.schemas.provider import ProviderProbeResponse

    # Legacy / native Ollama applies ceiling
    native_p = ModelProfile(model="llama3.1:8b", context_size=12288, max_tokens=1024)
    assert resolve_actor_context_ceiling(native_p) == (12288, 1024)

    native_resolved = native_p.model_copy(
        update={
            "resolved": ResolvedEndpoint(
                provider_id="prov_oll_native",
                type="ollama",
                root_url="http://localhost:11434",
            )
        }
    )
    assert resolve_actor_context_ceiling(native_resolved) == (12288, 1024)

    # OpenRouter / AI Horde skip legacy 12288 Ollama clamp and use 65,536 safety ceiling
    or_p = native_p.model_copy(
        update={
            "resolved": ResolvedEndpoint(
                provider_id="prov_or",
                type="openrouter",
                root_url="https://openrouter.ai/api/v1",
            )
        }
    )
    assert resolve_actor_context_ceiling(or_p) == (65536, 1024)

    horde_p = native_p.model_copy(
        update={
            "resolved": ResolvedEndpoint(
                provider_id="prov_horde",
                type="aihorde",
                root_url="https://oai.stablehorde.net/v1",
            )
        }
    )
    assert resolve_actor_context_ceiling(horde_p) == (65536, 1024)

    # Generic OpenAI-compat endpoint saved under type='ollama' uses 65,536 ceiling when probed as openai_compat
    probe_service._cache[("prov_vllm", 1)] = (
        9999999999.0,
        ProviderProbeResponse(
            provider_id="prov_vllm",
            reachable=True,
            protocol="openai_compat",
            probed_at="2026-01-01T00:00:00Z",
        ),
    )
    try:
        vllm_p = native_p.model_copy(
            update={
                "resolved": ResolvedEndpoint(
                    provider_id="prov_vllm",
                    type="ollama",
                    root_url="http://localhost:8000",
                )
            }
        )
        assert resolve_actor_context_ceiling(vllm_p) == (65536, 1024)
    finally:
        probe_service.invalidate("prov_vllm")


def _seed_improvised_location_active_in_campaign(
    repo: CantinaRepository, campaign_id: str, suffix: str
) -> tuple[str, str, str, str]:
    """Create a child turn with an improvised container+location that becomes active in snapshots."""
    bundle_0 = repo.get_campaign_state_bundle(campaign_id)
    turn_0 = bundle_0.active_branch_turns[0]
    hub_id = bundle_0.active_location.id
    world_id = bundle_0.campaign.world_id

    turn_1 = repo.save_turn_node(
        turn_id=f"turn_improv_{suffix}_1",
        campaign_id=campaign_id,
        parent_turn_id=turn_0.id,
        depth_index=turn_0.depth_index + 1,
        user_message="Head into the hidden back room.",
        actor_id=turn_0.actor_id,
        raw_prose="You duck behind the counter into a cramped side room.",
        cognition=turn_0.cognition,
        pre_turn=turn_0.pre_turn,
        world_snapshot=turn_0.world_snapshot,
        character_state=turn_0.character_state,
        recalled_items=[],
    )
    repo.checkout_turn_branch(campaign_id, turn_1.id)

    bundle_1 = repo.create_linked_location(
        campaign_id,
        from_location_id=hub_id,
        name=f"Improvised Bungalow {suffix}",
        description="A newly discovered improvised room.",
        environmental_tags=["improvised"],
        compass_direction="N",
        distance_meters=140,
    )
    improv_loc = next(
        loc for loc in bundle_1.visible_locations if loc.name == f"Improvised Bungalow {suffix}"
    )

    container_id = f"cont_improv_{suffix}"
    conn = repo._connect()
    try:
        conn.execute(
            """
            INSERT INTO location_containers (
                id, world_id, created_at_turn_id, parent_container_id, depth, name, description, created_at
            ) VALUES (?, ?, ?, NULL, 1, ?, 'Improvised container', '2026-01-01T00:00:00Z')
            """,
            (container_id, world_id, turn_1.id, f"Improvised Wing {suffix}"),
        )
        conn.execute(
            """
            INSERT INTO vector_entries (
                id, source_type, world_id, container_id, title, content, keywords_json, embedding_blob
            ) VALUES (?, 'container_lore', ?, ?, 'Wing Lore', 'Hidden wing', '["wing"]', zeroblob(4))
            """,
            (f"vec_cont_{suffix}", world_id, container_id),
        )
        conn.commit()
    finally:
        conn.close()

    # Save a subsequent turn whose world_state_snapshots.active_location_id AND
    # character_states.current_location_id reference the improvised location.
    moved_ws = turn_1.world_snapshot.model_copy(
        update={
            "turn_id": f"turn_improv_{suffix}_2",
            "active_location_id": improv_loc.id,
            "visited_location_ids": [hub_id, improv_loc.id],
        }
    )
    moved_cs = turn_1.character_state.model_copy(
        update={
            "turn_id": f"turn_improv_{suffix}_2",
            "current_location_id": improv_loc.id,
        }
    )
    turn_2 = repo.save_turn_node(
        turn_id=f"turn_improv_{suffix}_2",
        campaign_id=campaign_id,
        parent_turn_id=turn_1.id,
        depth_index=turn_1.depth_index + 1,
        user_message="Look around inside.",
        actor_id=turn_1.actor_id,
        raw_prose="The improvised room smells of ozone.",
        cognition=turn_1.cognition,
        pre_turn=turn_1.pre_turn,
        world_snapshot=moved_ws,
        character_state=moved_cs,
        recalled_items=[],
    )
    repo.checkout_turn_branch(campaign_id, turn_2.id)
    return world_id, improv_loc.id, container_id, turn_2.id


def test_delete_campaign_with_active_improvised_location_and_superseded_rows(
    empty_repo: CantinaRepository,
) -> None:
    """Deleting a campaign whose snapshots reference improvised locations must not hit FK failures."""
    _seed_world_id, _seed_char_id, _seed_camp_id = _seed_engine_scenario(empty_repo)
    camp_id = _seed_camp_id
    world_id, improv_loc_id, container_id, turn_2_id = _seed_improvised_location_active_in_campaign(
        empty_repo, camp_id, "del"
    )

    # Simulate a base-world location/edge superseded by this campaign
    base_world = empty_repo.get_world(world_id, base_only=True)
    superseded_loc_id = base_world.locations[0].id
    superseded_edge_id = base_world.edges[0].id
    conn = empty_repo._connect()
    try:
        conn.execute(
            "UPDATE location_nodes SET superseded_at_turn_id = ? WHERE id = ?",
            (turn_2_id, superseded_loc_id),
        )
        conn.execute(
            "UPDATE location_edges SET superseded_at_turn_id = ? WHERE id = ?",
            (turn_2_id, superseded_edge_id),
        )
        conn.commit()
    finally:
        conn.close()

    # Must succeed without sqlite3.IntegrityError: FOREIGN KEY constraint failed
    empty_repo.delete_campaign(camp_id)

    assert empty_repo.list_campaigns() == []
    conn = empty_repo._connect()
    try:
        assert (
            conn.execute("SELECT COUNT(*) FROM location_nodes WHERE id = ?", (improv_loc_id,)).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM location_containers WHERE id = ?", (container_id,)
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM vector_entries WHERE container_id = ? OR location_id = ?",
                (container_id, improv_loc_id),
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT superseded_at_turn_id FROM location_nodes WHERE id = ?",
                (superseded_loc_id,),
            ).fetchone()["superseded_at_turn_id"]
            is None
        )
        assert (
            conn.execute(
                "SELECT superseded_at_turn_id FROM location_edges WHERE id = ?",
                (superseded_edge_id,),
            ).fetchone()["superseded_at_turn_id"]
            is None
        )
    finally:
        conn.close()


async def test_reset_user_data_with_active_improvised_location(
    empty_repo: CantinaRepository,
) -> None:
    """reset_user_data must cleanly delete campaigns whose turns reference improvised locations."""
    user = empty_repo.create_user(username="improv_reset_user", display_name="Reset User")
    w_draft = await generate_world_draft(
        WorldWizardSeed(
            name="Reset Test Archipelago",
            genre_and_tone="Coastal Mystery",
            core_premise="A quiet cove with hidden bungalows.",
            initial_hub_concept="Driftwood Pier",
            location_count=3,
        )
    )
    world = empty_repo.create_world_from_draft(w_draft, owner_id=user.id)
    c_draft = await generate_character_draft(
        CharacterWizardSeed(
            name="Mara Lin",
            archetype="Harbor keeper",
            personality_keywords=["observant", "calm"],
        ),
        world=world,
    )
    char = empty_repo.create_character_from_draft(c_draft, world_id=world.id, owner_id=user.id)
    camp = empty_repo.create_campaign(
        name="User Improv Campaign",
        world_id=world.id,
        character_id=char.id,
        owner_id=user.id,
    )
    _, improv_loc_id, container_id, _ = _seed_improvised_location_active_in_campaign(
        empty_repo, camp.id, "reset"
    )

    empty_repo.reset_user_data(user.id)

    conn = empty_repo._connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM campaigns WHERE id = ?", (camp.id,)).fetchone()[0] == 0
        assert (
            conn.execute("SELECT COUNT(*) FROM location_nodes WHERE id = ?", (improv_loc_id,)).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM location_containers WHERE id = ?", (container_id,)
            ).fetchone()[0]
            == 0
        )
    finally:
        conn.close()


async def test_campaign_state_bundle_exposes_all_episodic_chunks_across_branches(
    empty_repo: CantinaRepository,
) -> None:
    """CampaignStateBundle.all_episodic_chunks includes chunks from all timelines while episodic_chunks stays active-branch-scoped."""
    world_id, char_id, camp_id = _seed_engine_scenario(empty_repo)
    bundle_0 = empty_repo.get_campaign_state_bundle(camp_id)
    t0_id = bundle_0.active_branch_turns[-1].id

    # Branch A: T0 -> T1A -> T2A
    async for _ev in _execute_turn_stream_events(
        camp_id, TurnSubmitRequest(user_message="Head into the neon rain.", parent_turn_id=t0_id)
    ):
        pass
    t1a_id = empty_repo.get_campaign_state_bundle(camp_id).active_branch_turns[-1].id
    async for _ev in _execute_turn_stream_events(
        camp_id, TurnSubmitRequest(user_message="Negotiate with the broker.", parent_turn_id=t1a_id)
    ):
        pass
    t2a_id = empty_repo.get_campaign_state_bundle(camp_id).active_branch_turns[-1].id

    chunk_a = empty_repo.save_episodic_chunk(
        campaign_id=camp_id,
        world_id=world_id,
        character_id=char_id,
        start_turn_depth=1,
        end_turn_depth=2,
        leaf_turn_id=t2a_id,
        title="Broker Parley",
        synopsis_text="Negotiated a tense deal in the neon rain.",
        summary_text="The crew stepped into the neon rain and negotiated with the broker.",
    )

    # Branch B from T1A: T0 -> T1A -> T2B (has its own chunk)
    empty_repo.checkout_turn_branch(camp_id, t1a_id)
    async for _ev in _execute_turn_stream_events(
        camp_id, TurnSubmitRequest(user_message="Slip into the shadows instead.", parent_turn_id=t1a_id)
    ):
        pass
    t2b_id = empty_repo.get_campaign_state_bundle(camp_id).active_branch_turns[-1].id

    # Before Branch B summarizes: active episodic_chunks is empty, all_episodic_chunks has chunk_a
    bundle_b_before = empty_repo.get_campaign_state_bundle(camp_id)
    assert bundle_b_before.episodic_chunks == []
    assert [c.id for c in bundle_b_before.all_episodic_chunks] == [chunk_a.id]
    assert bundle_b_before.all_episodic_chunks[0].title == "Broker Parley"
    assert bundle_b_before.all_episodic_chunks[0].synopsis_text == "Negotiated a tense deal in the neon rain."

    # Save Branch B's own chunk anchored at t2b_id
    chunk_b = empty_repo.save_episodic_chunk(
        campaign_id=camp_id,
        world_id=world_id,
        character_id=char_id,
        start_turn_depth=1,
        end_turn_depth=2,
        leaf_turn_id=t2b_id,
        title="Shadow Escape",
        synopsis_text="Vanished into the side alleys.",
        summary_text="Rather than meeting the broker, the crew slipped into the shadows.",
    )

    # Active branch is Branch B -> episodic_chunks only has chunk_b, all_episodic_chunks has both
    bundle_b_after = empty_repo.get_campaign_state_bundle(camp_id)
    assert [c.id for c in bundle_b_after.episodic_chunks] == [chunk_b.id]
    assert {c.id for c in bundle_b_after.all_episodic_chunks} == {chunk_a.id, chunk_b.id}

    # Switching back to Branch A swaps active episodic_chunks to chunk_a while keeping both in all_episodic_chunks
    empty_repo.checkout_turn_branch(camp_id, t2a_id)
    bundle_a = empty_repo.get_campaign_state_bundle(camp_id)
    assert [c.id for c in bundle_a.episodic_chunks] == [chunk_a.id]
    assert {c.id for c in bundle_a.all_episodic_chunks} == {chunk_a.id, chunk_b.id}




