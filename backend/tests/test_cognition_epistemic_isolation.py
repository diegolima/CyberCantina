"""Regression tests for Phase 3 cognition epistemic isolation, schema hardening, and fallback telemetry."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import patch

import pytest

from app.engine.choices import (
    build_directed_cognition_schema,
    build_undirected_cognition_schema,
)
from app.engine.cognition import PriorCognitionCue as CognitionInitCue
from app.engine.cognition.heuristics import (
    PriorCognitionCue,
    heuristic_character_cognition,
)
from app.engine.cognition.remote_comms import execute_remote_cognition_entry
from app.engine.cognition.threshold import build_threshold_cognition_schema
from app.engine.mentions import DecomposedUserMessage, decompose_user_message
from app.engine.phase2_context import TurnContextBundle
from app.engine.phase3_cognition import (
    PriorCognitionCue as FacadePriorCue,
    run_phase3_multi_cognition,
)
from app.prompts.defaults import DEFAULT_CHARACTER_COGNITION_SYSTEM
from app.schemas.character import (
    BaselinePsyche,
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
)
from app.schemas.party import PartyRecord
from app.schemas.turn import (
    CharacterWhisper,
    ChoiceResolution,
    DiceRollResult,
    MentionTargetScope,
    Phase3ProgressEvent,
    Phase3RosterEntry,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.schemas.world import LocationNode, WorldGlobalRules, WorldRecord


def _build_scene_fixture() -> tuple[WorldRecord, CharacterRecord, CharacterRecord, CharacterRecord, LocationNode, TurnContextBundle]:
    world = WorldRecord(
        id="world_iso",
        owner_id="user_iso",
        name="Halcyon Academy",
        global_rules=WorldGlobalRules(
            genre="Campus Drama",
            tone="Grounded and observant",
            setting_overview="An old stone university hall.",
            tech_or_magic_rules="Modern realistic.",
            starting_timestamp="2026-11-02 08:00",
        ),
        created_at="2026-11-02T08:00:00Z",
    )
    loc = LocationNode(
        id="loc_hall",
        name="The Great Hall",
        summary="Checkered marble hall.",
        description="Morning sun slants across checkered marble.",
        is_starting_location=True,
    )
    remote_loc = LocationNode(
        id="loc_office",
        name="Dean's Office",
        summary="Quiet study upstairs.",
        description="Oak shelves and tall windows.",
    )
    world.locations = [loc, remote_loc]

    lilly = CharacterRecord(
        id="char_lilly",
        world_id=world.id,
        name="Lilly Shepherd",
        tagline="Deadpan honors student",
        physical_appearance="Glasses, tortoiseshell clip.",
        core_persona="Dry-witted, guarded in public.",
        baseline_psyche=BaselinePsyche(
            valence=0.05,
            arousal=0.35,
            mood_label="Observant and composed",
            core_drive="Protect privacy",
            core_fear="Public embarrassment",
            default_want="Maintain cover",
            default_plan="Play it cool",
        ),
        created_at="2026-11-02T08:00:00Z",
    )
    zoe = CharacterRecord(
        id="char_zoe",
        world_id=world.id,
        name="Zoe Ashworth",
        tagline="Sharp-eyed council member",
        physical_appearance="Navy blazer, planner in hand.",
        core_persona="Polished, observant, tracks subtext.",
        baseline_psyche=BaselinePsyche(
            valence=0.10,
            arousal=0.40,
            mood_label="Polished composure",
            core_drive="Stay informed",
            core_fear="Being outmaneuvered",
            default_want="Observe the room",
            default_plan="Watch from the archway",
        ),
        created_at="2026-11-02T08:00:00Z",
    )
    veronika = CharacterRecord(
        id="char_veronika",
        world_id=world.id,
        name="Veronika Teesh",
        tagline="Remote faculty colleague",
        physical_appearance="Tailored coat.",
        core_persona="Direct and pragmatic.",
        baseline_psyche=BaselinePsyche(
            valence=0.0,
            arousal=0.3,
            mood_label="Calm",
            core_drive="Keep order",
            core_fear="Scandal",
            default_want="Finish grading",
            default_plan="Answer comms",
        ),
        created_at="2026-11-02T08:00:00Z",
    )
    pre = PreTurnAnalysis(
        user_sentiment="warm, playful, discreetly teasing",
        subtext_interpretation="The player checks on Lilly's five glasses of wine privately while Zoe watches.",
        spatial_intent="stay",
        active_speaker_id=lilly.id,
        speaker_order=[lilly.id, zoe.id],
    )
    leaf = TurnNodeRecord(
        id="t_root",
        campaign_id="camp_iso",
        parent_turn_id=None,
        depth_index=0,
        user_message="[Start]",
        actor_id=lilly.id,
        raw_prose="Morning light fills the hall.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=pre,
        world_snapshot=WorldStateSnapshot(
            turn_id="t_root",
            world_timestamp="2026-11-02 08:05",
            active_location_id=loc.id,
        ),
        character_state=CharacterStateSnapshot(
            turn_id="t_root",
            character_id=lilly.id,
            current_location_id=loc.id,
            mood_label="Observant and composed",
            valence=0.05,
            arousal=0.35,
            active_want="Maintain cover",
            active_plan="Play it cool",
            relationship_notes={},
            equipped=[],
            inventory=[],
        ),
        recalled_items=[],
        created_at="2026-11-02T08:05:00Z",
    )
    zoe_state = CharacterStateSnapshot(
        turn_id="t_root",
        character_id=zoe.id,
        current_location_id=loc.id,
        mood_label="Polished composure",
        valence=0.10,
        arousal=0.40,
        active_want="Observe the room",
        active_plan="Watch from the archway",
        relationship_notes={},
        equipped=[],
        inventory=[],
    )
    veronika_state = CharacterStateSnapshot(
        turn_id="t_root",
        character_id=veronika.id,
        current_location_id=remote_loc.id,
        mood_label="Calm",
        valence=0.0,
        arousal=0.3,
        active_want="Finish grading",
        active_plan="Answer comms",
        relationship_notes={},
        equipped=[],
        inventory=[],
    )
    ctx = TurnContextBundle(
        world=world,
        branch_turns=[leaf],
        leaf_turn=leaf,
        active_location=loc,
        neighbors=[],
        present_characters=[lilly, zoe],
        pre_turn=pre,
        user_message='"Good morning, Miss Shepherd."',
        episodic_chunks=[],
        shared_scene_items=[],
        per_character_recalled_items={lilly.id: [], zoe.id: [], veronika.id: []},
        all_character_states={
            lilly.id: leaf.character_state,
            zoe.id: zoe_state,
            veronika.id: veronika_state,
        },
        character_name_map={lilly.id: lilly.name, zoe.id: zoe.name, veronika.id: veronika.name},
        remote_comms_characters=[],
    )
    return world, lilly, zoe, veronika, loc, ctx


@pytest.mark.asyncio()
async def test_ac1_sequential_phase3_never_leaks_dice_rolls() -> None:
    """AC-1: Earlier character's Critical Success never leaks roll tiers or fallout to later co-present characters."""
    assert FacadePriorCue is PriorCognitionCue
    assert CognitionInitCue is PriorCognitionCue

    _world, lilly, zoe, _veronika, _loc, ctx = _build_scene_fixture()
    lilly_roll = DiceRollResult(
        character_id=lilly.id,
        character_name=lilly.name,
        check_role="contested_reaction",
        action_description="Keeping composure in public",
        skill_or_approach="composure / discretion",
        d20_raw=17,
        modifier=2,
        total=19,
        difficulty_class=9,
        outcome_tier="Critical Success",
        plan_directive="Deflect with exceptional precision.",
        narrative_directive="Lilly keeps flawless composure.",
    )
    ctx.pre_turn.character_rolls = {lilly.id: lilly_roll}
    ctx.pre_turn.resolved_roll = lilly_roll
    ctx.pre_turn.subtext_interpretation = "Friendly morning banter in the Great Hall."

    prompts_by_char: dict[str, str] = {}

    async def fake_complete(messages, *args, **kwargs):
        user_content = messages[-1]["content"]
        if f"Character: {lilly.name} (id='{lilly.id}'" in user_content:
            prompts_by_char[lilly.id] = user_content
            return CognitionBlock(
                recall="- Greeted cleanly by the professor.",
                feeling="Quietly triumphant poise.",
                feeling_tone="warm",
                feeling_intensity="high",
                feeling_agency="commanding",
                scene_threat="none",
                scene_coping="mastery",
                want="Hold deadpan composure.",
                plan="- Answer calmly in public.\n- Drop a subtle time cue.",
                skipped=False,
            )
        prompts_by_char[zoe.id] = user_content
        raise ValueError("Force heuristic fallback for Zoe to test heuristic recall too")

    with patch("app.engine.cognition.runner.llm_client.complete_structured", side_effect=fake_complete):
        results = await run_phase3_multi_cognition(context=ctx, dispatch_mode="sequential")

    assert results[lilly.id].roll_outcome_tier == "Critical Success"
    zoe_prompt = prompts_by_char[zoe.id]
    assert "Observable Co-Present Character Actions & Postures this turn:" in zoe_prompt
    assert "Outward manner:" in zoe_prompt
    assert "Outwardly" in zoe_prompt
    assert "Quietly triumphant poise." not in zoe_prompt
    assert "[Roll:" not in zoe_prompt
    assert "Critical Success" not in zoe_prompt
    assert "Fallout:" not in zoe_prompt
    assert "Drop a subtle time cue" not in zoe_prompt

    assert "- Clocked Lilly Shepherd's reaction." in results[zoe.id].recall
    assert "Critical Success" not in results[zoe.id].recall
    assert "after " not in results[zoe.id].recall


@pytest.mark.asyncio()
@pytest.mark.parametrize(
    ("whisper_line", "forbidden_token"),
    [
        ("@Lilly Shepherd: how are you feeling after yesterday's 5 glasses of wine?", "wine"),
        ('@Lilly Shepherd: "Meet me behind the chapel at midnight."', "midnight"),
    ],
)
async def test_ac2_full_whisper_masking_on_prior_cue_and_heuristics(
    whisper_line: str,
    forbidden_token: str,
) -> None:
    """AC-2: Both sensory_parts and speech_parts whispers mask PriorCognitionCue and heuristic scanning."""
    _world, lilly, zoe, _veronika, _loc, ctx = _build_scene_fixture()
    ctx = replace(ctx, user_message=f'"Oh, miss Shepherd," I say.\n{whisper_line}')
    lilly_roll = DiceRollResult(
        character_id=lilly.id,
        character_name=lilly.name,
        check_role="contested_reaction",
        action_description=f"Keeping straight face about {forbidden_token}",
        skill_or_approach="composure",
        d20_raw=18,
        modifier=1,
        total=19,
        difficulty_class=10,
        outcome_tier="Critical Success",
        plan_directive="Deflect smoothly.",
        narrative_directive="Deflect smoothly.",
    )
    ctx.pre_turn.character_rolls = {lilly.id: lilly_roll}
    ctx.pre_turn.resolved_roll = lilly_roll

    prompts_by_char: dict[str, str] = {}

    async def fake_complete(messages, *args, **kwargs):
        user_content = messages[-1]["content"]
        if f"Character: {lilly.name} (id='{lilly.id}'" in user_content:
            prompts_by_char[lilly.id] = user_content
            raise ValueError("Force heuristic for Lilly so plan[0] embeds action_description")
        prompts_by_char[zoe.id] = user_content
        return CognitionBlock(
            recall="- Watching from the archway.",
            feeling="Measured curiosity.",
            want="Observe.",
            plan="- Keep watching.",
        )

    with patch("app.engine.cognition.runner.llm_client.complete_structured", side_effect=fake_complete):
        await run_phase3_multi_cognition(context=ctx, dispatch_mode="sequential")

    zoe_prompt = prompts_by_char[zoe.id]
    assert "Alert, assessing scene" in zoe_prompt
    assert "Respond to immediate developments" in zoe_prompt
    assert "Reacting quietly to the moment" in zoe_prompt
    assert forbidden_token not in zoe_prompt.lower()

    # Whisper-only turn (public_message == "") must NOT fall back to raw user_message in heuristic plan[0]
    whisper_only_msg = "@Lilly Shepherd: how are you feeling after 5 glasses of wine?"
    decomp_only = decompose_user_message(
        whisper_only_msg, [lilly, zoe], present_character_ids={lilly.id, zoe.id}
    )
    assert decomp_only.public_text == ""
    zoe_only_heur = heuristic_character_cognition(
        user_message=whisper_only_msg,
        character=zoe,
        previous_state=ctx.all_character_states[zoe.id],
        pre_turn=PreTurnAnalysis(user_sentiment="warm"),
        role="primary_speaker",
        public_message=decomp_only.public_text,
        char_whisper=decomp_only.whispers_by_character_id.get(zoe.id),
    )
    assert "wine" not in zoe_only_heur.plan.lower()
    assert "@lilly" not in zoe_only_heur.plan.lower()

    # Heuristic lethal danger and travel intent must ignore another character's whisper even when party enables travel_intent
    player_party = PartyRecord(
        id="p1",
        leader_id="user",
        member_ids=["user", zoe.id],
        location_id=ctx.active_location.id,
    )
    whisper_danger_msg = '"Nice morning," I say.\n@Lilly Shepherd: I conceal a gun under my coat and slip out alone while Zoe stays here.'
    decomp = decompose_user_message(whisper_danger_msg, [lilly, zoe], present_character_ids={lilly.id, zoe.id})
    zoe_heur = heuristic_character_cognition(
        user_message=whisper_danger_msg,
        character=zoe,
        previous_state=ctx.all_character_states[zoe.id],
        pre_turn=PreTurnAnalysis(user_sentiment="friendly", spatial_intent="move_known"),
        public_message=decomp.public_text,
        char_whisper=decomp.whispers_by_character_id.get(zoe.id),
        active_parties=[player_party],
        active_location_id=ctx.active_location.id,
    )
    assert zoe_heur.scene_threat == "none"
    assert zoe_heur.feeling_tone != "uneasy"
    assert zoe_heur.travel_intent == "default"

    # Control: public "slip out alone" triggers stay_behind when in party
    control_msg = "I slip out alone."
    zoe_control = heuristic_character_cognition(
        user_message=control_msg,
        character=zoe,
        previous_state=ctx.all_character_states[zoe.id],
        pre_turn=PreTurnAnalysis(user_sentiment="friendly", spatial_intent="move_known"),
        public_message=control_msg,
        char_whisper=None,
        active_parties=[player_party],
        active_location_id=ctx.active_location.id,
    )
    assert zoe_control.travel_intent == "stay_behind"

    # Non-party whisper directed at another character must NOT trigger follow_player for Zoe
    whisper_follow_msg = '"Morning."\n@Lilly Shepherd: Zoe follow me into the courtyard.'
    decomp_follow = decompose_user_message(
        whisper_follow_msg, [lilly, zoe], present_character_ids={lilly.id, zoe.id}
    )
    zoe_follow_heur = heuristic_character_cognition(
        user_message=whisper_follow_msg,
        character=zoe,
        previous_state=ctx.all_character_states[zoe.id],
        pre_turn=PreTurnAnalysis(user_sentiment="friendly", spatial_intent="move_known"),
        public_message=decomp_follow.public_text,
        char_whisper=decomp_follow.whispers_by_character_id.get(zoe.id),
        active_parties=[],
        active_location_id=ctx.active_location.id,
    )
    assert zoe_follow_heur.travel_intent == "default"


@pytest.mark.asyncio()
async def test_ac3_whisper_scoped_subtext_interpretation() -> None:
    """AC-3: subtext_interpretation is omitted for characters when another character has a whisper."""
    _world, lilly, zoe, veronika, _loc, ctx = _build_scene_fixture()
    secret_subtext = "UNIQUE_SUBTEXT_SECRET_WINE_REFERENCE"
    ctx.pre_turn.subtext_interpretation = secret_subtext

    # 1. Local whisper to Lilly -> omitted for Zoe, kept for Lilly
    ctx = replace(
        ctx,
        user_message='"Good morning."\n@Lilly Shepherd: how are you feeling after 5 glasses of wine?',
    )
    seen: dict[str, str] = {}

    async def capture_complete(messages, *args, **kwargs):
        user_content = messages[-1]["content"]
        cid = lilly.id if f"Character: {lilly.name} (id='{lilly.id}'" in user_content else zoe.id
        seen[cid] = user_content
        return CognitionBlock(recall="- Noted.", feeling="Calm.", want="Respond.", plan="- Speak.")

    with patch("app.engine.cognition.runner.llm_client.complete_structured", side_effect=capture_complete):
        await run_phase3_multi_cognition(context=ctx, dispatch_mode="parallel")

    assert secret_subtext in seen[lilly.id]
    assert "Subtext Interpretation:" in seen[lilly.id]
    assert secret_subtext not in seen[zoe.id]
    assert "Subtext Interpretation:" not in seen[zoe.id]

    # 2. Remote whisper to Veronika -> omitted for both local bystanders (Lilly & Zoe)
    seen.clear()
    ctx = replace(
        ctx,
        user_message='"Excuse me one second."\n@Veronika Teesh: "Check the wine receipt."',
        remote_comms_characters=[veronika],
    )

    async def capture_with_remote(messages, *args, **kwargs):
        user_content = messages[-1]["content"]
        if f"Character: {lilly.name} (id='{lilly.id}'" in user_content:
            seen[lilly.id] = user_content
        elif f"Character: {zoe.name} (id='{zoe.id}'" in user_content:
            seen[zoe.id] = user_content
        return CognitionBlock(recall="- Noted.", feeling="Calm.", want="Respond.", plan="- Speak.")

    with patch("app.engine.cognition.runner.llm_client.complete_structured", side_effect=capture_with_remote):
        await run_phase3_multi_cognition(context=ctx, dispatch_mode="sequential")

    assert secret_subtext not in seen[lilly.id]
    assert secret_subtext not in seen[zoe.id]

    # 3. Simultaneous dual local whispers (Lilly + Zoe) -> omitted for BOTH
    seen.clear()
    ctx = replace(
        ctx,
        remote_comms_characters=[],
        user_message='"Morning."\n@Lilly Shepherd: "wine"\n@Zoe Ashworth: "watch closely"',
    )
    with patch("app.engine.cognition.runner.llm_client.complete_structured", side_effect=capture_complete):
        await run_phase3_multi_cognition(context=ctx, dispatch_mode="sequential")

    assert secret_subtext not in seen[lilly.id]
    assert "Subtext Interpretation:" not in seen[lilly.id]
    assert secret_subtext not in seen[zoe.id]
    assert "Subtext Interpretation:" not in seen[zoe.id]

    # 4. Non-whisper turn -> included for both
    seen.clear()
    ctx = replace(
        ctx,
        remote_comms_characters=[],
        user_message='"Good morning, both of you."',
    )
    with patch("app.engine.cognition.runner.llm_client.complete_structured", side_effect=capture_complete):
        await run_phase3_multi_cognition(context=ctx, dispatch_mode="sequential")

    assert secret_subtext in seen[lilly.id]
    assert secret_subtext in seen[zoe.id]


def test_ac4_ac5_ac6_cognition_block_coercion_schemas_and_prompt() -> None:
    """AC-4, AC-5, AC-6: Defensive CognitionBlock validators, skipped-free schemas, and flat-key prompt."""
    # AC-4a: list[str], short alias keys (with blank canonical override), omitted skipped
    blk = CognitionBlock.model_validate(
        {
            "recall": ["Noted player tone", "- Saw keys on table"],
            "feeling": "Measured interest behind polite poise.",
            "feeling_tone": "",
            "tone": "warm",
            "intensity": "high",
            "agency": "assured",
            "threat": "low",
            "coping": "mastery",
            "want": "Test his angle.",
            "plan": [{"step": "1", "action": "Set down cup"}, "Ask a probing question"],
            "skipped": None,
        }
    )
    assert blk.recall == "- Noted player tone\n- Saw keys on table"
    assert blk.plan == "- Set down cup\n- Ask a probing question"
    assert blk.feeling_tone == "warm"
    assert blk.feeling_intensity == "high"
    assert blk.feeling_agency == "assured"
    assert blk.scene_threat == "low"
    assert blk.scene_coping == "mastery"
    assert blk.valence == 0.55
    assert blk.arousal == 0.75
    assert blk.skipped is False

    # AC-4b: outer wrappers ("cognition" and "CognitionBlock") + nested feeling dict + string skipped
    wrapped = CognitionBlock.model_validate(
        {
            "cognition": {
                "recall": ["Observed doorway"],
                "feeling": {"text": "Guarded watchfulness.", "tone": "guarded", "intensity": "low"},
                "want": "Hold perimeter.",
                "plan": ["Stay near archway"],
                "skipped": "false",
            }
        }
    )
    assert wrapped.feeling == "Guarded watchfulness."
    assert wrapped.feeling_tone == "guarded"
    assert wrapped.feeling_intensity == "low"
    assert wrapped.skipped is False

    wrapped_cls = CognitionBlock.model_validate(
        {
            "CognitionBlock": {
                "recall": ["Tracked hallway movement"],
                "feeling": "Alert and steady.",
                "want": "Wait for cue.",
                "plan": [{"step": "2", "action": "Hold archway"}],
                "skipped": "true",
            }
        }
    )
    assert wrapped_cls.recall == "- Tracked hallway movement"
    assert wrapped_cls.plan == "- Hold archway"
    assert wrapped_cls.skipped is True

    # AC-4c: legacy float-only preservation
    legacy = CognitionBlock.model_validate({"valence": -0.65, "arousal": 0.82})
    assert legacy.valence == -0.65
    assert legacy.arousal == 0.82
    assert legacy.feeling_impulse is not None
    assert legacy.feeling_impulse.used_legacy_float_fallback is True

    # AC-5: "skipped" omitted from all Phase 3 structured JSON schemas
    undir = build_undirected_cognition_schema()
    directed = build_directed_cognition_schema(
        ChoiceResolution(character_id="c1", status="mandatory", allowed=["Hold line"])
    )
    thresh = build_threshold_cognition_schema(can_open=True)
    for schema in (undir, directed, thresh):
        assert "skipped" not in schema["properties"]
        assert "skipped" not in schema["required"]

    # AC-6: Default prompt specifies exact flat keys and no outdated XML wording
    for key in (
        "recall",
        "feeling",
        "feeling_tone",
        "feeling_intensity",
        "feeling_agency",
        "scene_threat",
        "scene_coping",
        "want",
        "plan",
    ):
        assert key in DEFAULT_CHARACTER_COGNITION_SYSTEM
    assert "(or <cognition> XML block if streaming)" not in DEFAULT_CHARACTER_COGNITION_SYSTEM


@pytest.mark.asyncio()
async def test_ac7_used_fallback_propagated_across_all_phase3_channels() -> None:
    """AC-7: phase3_agent_complete emits used_fallback=True on internal LLM failure in seq, parallel, and remote_comms."""
    _world, lilly, zoe, veronika, _loc, ctx = _build_scene_fixture()
    ctx.pre_turn.subtext_interpretation = "Neutral greeting."

    async def always_fail(*args, **kwargs):
        raise ValueError("Invalid JSON")

    for mode in ("sequential", "parallel"):
        events: list[Phase3ProgressEvent] = []

        async def on_progress(ev: Phase3ProgressEvent, bucket=events) -> None:
            bucket.append(ev)

        with patch("app.engine.cognition.runner.llm_client.complete_structured", side_effect=always_fail):
            await run_phase3_multi_cognition(context=ctx, dispatch_mode=mode, on_progress=on_progress)

        completes = [e for e in events if e.event == "phase3_agent_complete"]
        assert len(completes) == 2
        assert all(e.used_fallback is True for e in completes)

    # Remote comms entry fallback telemetry
    remote_events: list[Phase3ProgressEvent] = []

    async def on_remote_progress(ev: Phase3ProgressEvent) -> None:
        remote_events.append(ev)

    decomp = DecomposedUserMessage(
        raw_message='@Veronika Teesh: "Status?"',
        public_text="",
        whispers=[
            CharacterWhisper(
                character_id=veronika.id,
                character_name=veronika.name,
                target_scope=MentionTargetScope.REMOTE,
                raw_lines=['@Veronika Teesh: "Status?"'],
                speech_parts=["Status?"],
                sensory_parts=[],
            )
        ],
        remote_whispers=[],
        whispers_by_character_id={},
    )
    decomp.whispers_by_character_id[veronika.id] = decomp.whispers[0]

    with patch("app.engine.cognition.remote_comms.llm_client.complete_structured", side_effect=always_fail):
        await execute_remote_cognition_entry(
            context=ctx,
            entry=Phase3RosterEntry(character_id=veronika.id, character_name=veronika.name, role="remote_comms"),
            character=veronika,
            decomp=decomp,
            profile=None,
            cognition_system_template=None,
            dispatch_mode="sequential",
            on_progress=on_remote_progress,
        )

    remote_completes = [e for e in remote_events if e.event == "phase3_agent_complete"]
    assert len(remote_completes) == 1
    assert remote_completes[0].used_fallback is True

    # Positive control: LLM success must emit used_fallback=False across seq, parallel, and remote_comms
    async def always_succeed(*args, **kwargs):
        return CognitionBlock(recall="- Noted.", feeling="Calm.", want="Observe.", plan="- Watch.")

    for mode in ("sequential", "parallel"):
        ok_events: list[Phase3ProgressEvent] = []

        async def on_ok_progress(ev: Phase3ProgressEvent, bucket=ok_events) -> None:
            bucket.append(ev)

        with patch("app.engine.cognition.runner.llm_client.complete_structured", side_effect=always_succeed):
            await run_phase3_multi_cognition(context=ctx, dispatch_mode=mode, on_progress=on_ok_progress)

        ok_completes = [e for e in ok_events if e.event == "phase3_agent_complete"]
        assert len(ok_completes) == 2
        assert all(e.used_fallback is False for e in ok_completes)

    ok_remote_events: list[Phase3ProgressEvent] = []

    async def on_ok_remote_progress(ev: Phase3ProgressEvent) -> None:
        ok_remote_events.append(ev)

    with patch("app.engine.cognition.remote_comms.llm_client.complete_structured", side_effect=always_succeed):
        await execute_remote_cognition_entry(
            context=ctx,
            entry=Phase3RosterEntry(character_id=veronika.id, character_name=veronika.name, role="remote_comms"),
            character=veronika,
            decomp=decomp,
            profile=None,
            cognition_system_template=None,
            dispatch_mode="sequential",
            on_progress=on_ok_remote_progress,
        )

    ok_remote_completes = [e for e in ok_remote_events if e.event == "phase3_agent_complete"]
    assert len(ok_remote_completes) == 1
    assert ok_remote_completes[0].used_fallback is False
