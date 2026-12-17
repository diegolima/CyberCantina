"""Engine and REST/SSE tests for Increment #4: POV Turn Replay Rewriter & Multi-POV Chapters."""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app import main as main_module
from app.auth import get_current_user
from app.config import ModelProfile, settings
from app.db.repository import CantinaRepository
from app.engine.chapter_novelizer import (
    _pov_directive,
    build_chapter_transcript_blocks,
    stream_chapter_novelization,
)
from app.engine.llm_client import ContentFilterBlockedError
from app.engine.pov_rewriter import (
    _MAX_POV_ACTION_SUMMARY_CHARS,
    _POV_REWRITE_MAX_TOKENS,
    _build_rewriter_messages,
    build_offline_pov_turn_rewrite,
    rewrite_turn_for_pov,
    sanitize_turn_for_pov_rewriter,
    truncate_at_sentence_or_word_boundary,
)
from app.providers.resolver import ProviderUnavailableError
from app.routers import campaigns as campaigns_facade
from app.schemas.pov import POV_REWRITE_PROMPT_VERSION, compute_pov_view_source_hash
from app.schemas.character import (
    BaselinePsyche,
    CharacterStateSnapshot,
    CharacterWizardDraft,
    CognitionBlock,
    ItemInstance,
    MemoryShard,
    PersonaLoreEntry,
    VoiceAnchor,
)
from app.schemas.persona import PersonaAutonomousProfile, PersonaCreatePayload
from app.schemas.turn import (
    CharacterWhisper,
    DiceRollResult,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from tests.factories import seed_character, seed_linear_world, seed_user


def _parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for raw_block in text.strip().split("\n\n"):
        if not raw_block.strip():
            continue
        ev_name = "message"
        data_parts: list[str] = []
        for line in raw_block.splitlines():
            if line.startswith("event:"):
                ev_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_parts.append(line.split(":", 1)[1].strip())
        if data_parts:
            events.append((ev_name, json.loads("".join(data_parts))))
    return events


def _authed_client(
    repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch, user_id: str
) -> TestClient:
    user = repo.get_user_by_id(user_id)
    assert user is not None
    monkeypatch.setattr("app.routers.campaigns.get_repo", lambda: repo)
    main_module.app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(main_module.app)


def _snap(
    turn_id: str,
    character_id: str,
    location_id: str,
    *,
    actor_disclosures: dict[str, list[str]] | None = None,
) -> CharacterStateSnapshot:
    return CharacterStateSnapshot(
        turn_id=turn_id,
        character_id=character_id,
        current_location_id=location_id,
        mood_label="Calm",
        active_want="Observe",
        active_plan="Hold position",
        actor_disclosures=actor_disclosures or {},
    )


def _auto_profile() -> PersonaAutonomousProfile:
    return PersonaAutonomousProfile(
        baseline_psyche=BaselinePsyche(
            mood_label="Focused",
            core_drive="Expose the smugglers",
            core_fear="Losing the trail",
            default_want="Track every dock manifest",
            default_plan="Stay near the freight lift",
        ),
        core_persona="Sharp investigator who weighs evidence.",
        communication_style=["Crisp questions", "Dry understatement"],
    )


def _seed_two_char_campaign(repo: CantinaRepository) -> dict[str, Any]:
    u = seed_user(repo, username="pov4_user", display_name="POV4 U")
    world, locs = seed_linear_world(repo, owner_id=u.id)
    dock, alley, vault = locs[0], locs[1], locs[2]
    persona = repo.create_persona(
        PersonaCreatePayload(
            name="Deckard Zero",
            tagline="Courier",
            persona_bio="Works the harbor decks.",
            autonomous_profile=_auto_profile(),
        ),
        owner_id=u.id,
    )
    kira = seed_character(repo, owner_id=u.id, world_id=world.id, name="Kira")
    renn = repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Renn",
            tagline="Harbor smuggler",
            core_persona="Cagey smuggler.",
            age="44",
            age_is_secret=True,
            inventory=[ItemInstance(id="it_renn_sec", name="Renn Secret Dagger", is_secret=True)],
            memory_shards=[
                MemoryShard(
                    id="ms_renn_sec",
                    title="Renn Trauma",
                    content="RENN_MEMORY_SHARD_SECRET",
                    keywords=["trauma"],
                )
            ],
            lore_entries=[
                PersonaLoreEntry(
                    id="lore_renn_sec",
                    title="Renn Mole",
                    content="RENN_LORE_SECRET",
                    is_secret=True,
                    trigger_keywords=["mole"],
                )
            ],
            voice_anchors=[VoiceAnchor(context="Neutral", snippet='"Keep quiet."')],
            baseline_psyche=BaselinePsyche(
                mood_label="Alert",
                core_drive="Survive",
                core_fear="Capture",
                default_want="Hide",
                default_plan="Stay low",
            ),
        ),
        world_id=world.id,
        owner_id=u.id,
    )
    camp = repo.create_campaign(
        name="Harbor Relay",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, renn.id],
        persona_id=persona.id,
        opening_prose="*Harbor sirens hum over Dock Zero.*",
        owner_id=u.id,
    )
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
    persona_char_id = bundle.campaign.persona_character_id
    assert persona_char_id is not None
    t0 = bundle.active_branch_turns[-1]
    return {
        "user": u,
        "world": world,
        "dock": dock,
        "alley": alley,
        "vault": vault,
        "persona_char_id": persona_char_id,
        "kira": kira,
        "renn": renn,
        "campaign": bundle.campaign,
        "t0": t0,
    }


def _append_turn(
    repo: CantinaRepository,
    *,
    campaign_id: str,
    parent_turn: TurnNodeRecord,
    actor_id: str,
    pov_actor_id: str,
    user_message: str,
    raw_prose: str,
    active_location_id: str,
    character_states: dict[str, CharacterStateSnapshot],
    pre_turn: PreTurnAnalysis | None = None,
    cognitions: dict[str, CognitionBlock] | None = None,
    whispers: list[CharacterWhisper] | None = None,
) -> TurnNodeRecord:
    next_id = f"t_{parent_turn.depth_index + 1}_{pov_actor_id[-4:]}"
    return repo.save_turn_node(
        turn_id=next_id,
        campaign_id=campaign_id,
        parent_turn_id=parent_turn.id,
        depth_index=parent_turn.depth_index + 1,
        user_message=user_message,
        actor_id=actor_id,
        pov_actor_id=pov_actor_id,
        raw_prose=raw_prose,
        cognition=CognitionBlock(feeling="Primary speaker beat."),
        cognitions=cognitions or {},
        pre_turn=pre_turn or PreTurnAnalysis(),
        whispers=whispers or [],
        world_snapshot=WorldStateSnapshot(
            turn_id=next_id,
            world_timestamp=f"2026-06-01T12:0{parent_turn.depth_index + 1}:00Z",
            active_location_id=active_location_id,
        ),
        character_state=character_states.get(actor_id),
        extra_character_states=[
            st for cid, st in character_states.items() if cid != actor_id
        ],
        recalled_items=[],
    )


@pytest.mark.asyncio
async def test_pov_rewriter_sanitizes_whispers_cognitions_rolls_and_zero_cost_modes(
    empty_repo: CantinaRepository,
) -> None:
    """Pre-rewrite sanitization strips other whispers/cognitions/secret rolls; native & unwitnessed make zero LLM calls."""
    seeded = _seed_two_char_campaign(empty_repo)
    camp = seeded["campaign"]
    dock, vault = seeded["dock"], seeded["vault"]
    persona_id = seeded["persona_char_id"]
    kira, renn = seeded["kira"], seeded["renn"]
    t0 = seeded["t0"]

    # Ancestor turns: t0_wit_anc (witnessed by Kira, contains private whisper to Renn),
    # t0_unwit_anc (unwitnessed by Kira, must be excluded from recent_witnessed_ancestors)
    t0_wit_anc = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t0,
        actor_id=kira.id,
        pov_actor_id=persona_id,
        user_message='Check the crane.\n@Renn: "ANC_RENN_PRIVATE_WHISPER"\n@Kira: "ANC_KIRA_VISIBLE_WHISPER"',
        raw_prose="WITNESSED_ANC_PROSE",
        active_location_id=dock.id,
        pre_turn=PreTurnAnalysis(present_character_ids=[persona_id, kira.id, renn.id]),
        whispers=[
            CharacterWhisper(character_id=renn.id, character_name="Renn", raw_lines=['@Renn: "ANC_RENN_PRIVATE_WHISPER"']),
            CharacterWhisper(character_id=kira.id, character_name="Kira", raw_lines=['@Kira: "ANC_KIRA_VISIBLE_WHISPER"']),
        ],
        character_states={
            persona_id: _snap("t_0_wit", persona_id, dock.id),
            kira.id: _snap("t_0_wit", kira.id, dock.id),
            renn.id: _snap("t_0_wit", renn.id, dock.id),
        },
    )
    t0_unwit_anc = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t0_wit_anc,
        actor_id=renn.id,
        pov_actor_id=persona_id,
        user_message="UNWITNESSED_ANC_USER",
        raw_prose="UNWITNESSED_ANC_PROSE",
        active_location_id=dock.id,
        pre_turn=PreTurnAnalysis(present_character_ids=[persona_id, renn.id]),
        character_states={
            persona_id: _snap("t_0_unwit", persona_id, dock.id),
            kira.id: _snap("t_0_unwit", kira.id, vault.id),
            renn.id: _snap("t_0_unwit", renn.id, dock.id),
        },
    )

    t1 = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t0_unwit_anc,
        actor_id=kira.id,
        pov_actor_id=persona_id,
        user_message=(
            'Stay alert everyone.\n'
            '@Renn: "Hide the stolen ledger inside crate four."\n'
            '@Kira: "Watch the eastern ramp."'
        ),
        raw_prose="*Kira nodded toward the mist.* \"We move on my signal.\"",
        active_location_id=dock.id,
        pre_turn=PreTurnAnalysis(
            present_character_ids=[persona_id, kira.id, renn.id],
            character_rolls={
                kira.id: DiceRollResult(
                    character_id=kira.id,
                    action_description="Scan the eastern ramp",
                    skill_or_approach="Perception",
                    d20_raw=17,
                    modifier=2,
                    total=19,
                    difficulty_class=14,
                    outcome_tier="Clean Success",
                    narrative_directive="Spots motion.",
                ),
                renn.id: DiceRollResult(
                    character_id=renn.id,
                    is_choice_gate=True,
                    action_description="Palm secret detonator key",
                    skill_or_approach="Stealth",
                    d20_raw=19,
                    modifier=3,
                    total=22,
                    difficulty_class=18,
                    outcome_tier="Critical Success",
                    narrative_directive="SECRET_RENN_ROLL",
                ),
            },
        ),
        cognitions={
            kira.id: CognitionBlock(
                feeling="Vigilant over the fog-lit ramp.",
                recall="Shadow shifted behind crate four",
                want="Kira_PRIVATE_WANT: Do not trust Renn.",
                plan="Hold the east ramp",
            ),
            renn.id: CognitionBlock(
                feeling="Smug behind the manifest stack.",
                recall="Ledger is tucked away",
                want="RENN_SECRET_COG: Betray Deckard at midnight.",
                plan="Slip toward the vault",
            ),
        },
        whispers=[
            CharacterWhisper(character_id=kira.id, character_name="Kira", raw_lines=['@Kira: "Watch the eastern ramp."']),
            CharacterWhisper(character_id=renn.id, character_name="Renn", raw_lines=['@Renn: "Hide the stolen ledger inside crate four."']),
        ],
        character_states={
            persona_id: _snap("t_1", persona_id, dock.id),
            kira.id: _snap("t_1", kira.id, dock.id, actor_disclosures={persona_id: ["harbor_badge"]}),
            renn.id: _snap("t_1", renn.id, dock.id),
        },
    )

    # Unwitnessed turn: Kira moved offscreen to Vault while Deckard + Renn are at Dock
    t2_unwitnessed = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t1,
        actor_id=renn.id,
        pov_actor_id=persona_id,
        user_message="Deckard hands Renn the vault cipher.",
        raw_prose="Renn pocketed the silver cipher key.",
        active_location_id=dock.id,
        pre_turn=PreTurnAnalysis(present_character_ids=[persona_id, renn.id]),
        character_states={
            persona_id: _snap("t_2", persona_id, dock.id),
            kira.id: _snap("t_2", kira.id, vault.id),
            renn.id: _snap("t_2", renn.id, dock.id),
        },
    )

    # Descendant/sibling turn (depth >= t1.depth_index) must also be filtered out of recent_witnessed_ancestors for t1
    t2_sibling = empty_repo.save_turn_node(
        turn_id="t_sib_future",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=t1.depth_index + 1,
        user_message="SIBLING_DESCENDANT_SECRET",
        actor_id=kira.id,
        pov_actor_id=persona_id,
        raw_prose="SIBLING_DESCENDANT_PROSE",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(present_character_ids=[persona_id, kira.id]),
        world_snapshot=t1.world_snapshot.model_copy(update={"turn_id": "t_sib_future", "active_location_id": dock.id}),
        character_state=_snap("t_sib_future", kira.id, dock.id),
        extra_character_states=[_snap("t_sib_future", persona_id, dock.id)],
        recalled_items=[],
    )

    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=seeded["user"].id)

    packet = sanitize_turn_for_pov_rewriter(
        bundle,
        t1,
        viewer_actor_id=kira.id,
        ancestor_turns=[t0, t0_wit_anc, t0_unwit_anc, t2_sibling],
    )
    assert "Watch the eastern ramp." in packet.visible_user_message
    assert "Stay alert everyone." in packet.visible_user_message
    assert "stolen ledger" not in packet.visible_user_message
    assert packet.viewer_cognition is not None
    assert "Kira_PRIVATE_WANT" in packet.viewer_cognition.want
    anc_blob = "\n".join(packet.recent_witnessed_ancestors)
    assert "ANC_KIRA_VISIBLE_WHISPER" in anc_blob
    assert "WITNESSED_ANC_PROSE" in anc_blob
    assert "ANC_RENN_PRIVATE_WHISPER" not in anc_blob
    assert "UNWITNESSED_ANC_USER" not in anc_blob
    assert "UNWITNESSED_ANC_PROSE" not in anc_blob
    assert "SIBLING_DESCENDANT_SECRET" not in anc_blob
    assert "SIBLING_DESCENDANT_PROSE" not in anc_blob

    # Viewer's own secret choice-gate roll must be suppressed
    t1_choice_gate = t1.model_copy(
        update={
            "pre_turn": PreTurnAnalysis(
                present_character_ids=[persona_id, kira.id],
                character_rolls={
                    kira.id: DiceRollResult(
                        character_id=kira.id,
                        is_choice_gate=True,
                        action_description="Unlock secret panel",
                        skill_or_approach="Sleight of Hand",
                        d20_raw=18,
                        modifier=2,
                        total=20,
                        difficulty_class=15,
                        outcome_tier="Clean Success",
                        narrative_directive="CHOICE_GATE_SECRET",
                    )
                },
            )
        }
    )
    packet_choice = sanitize_turn_for_pov_rewriter(bundle, t1_choice_gate, viewer_actor_id=kira.id)
    assert packet_choice.viewer_roll_outcome is None

    # Remote-only recap formats cleanly without leaking non-remote scene prose
    t_remote = t1.model_copy(
        update={
            "id": "t_remote_only",
            "actor_id": "__solo__",
            "user_message": '@Kira: "Remote status check?"',
            "raw_prose": "Kira crackles over the radio: Dock looks quiet.",
            "pre_turn": PreTurnAnalysis(
                present_character_ids=[persona_id],
                remote_comms_character_ids=[kira.id],
            ),
            "whispers": [
                CharacterWhisper(
                    character_id=kira.id,
                    character_name="Kira",
                    target_scope="remote",
                    raw_lines=['@Kira: "Remote status check?"'],
                )
            ],
            "character_states": {
                persona_id: _snap("t_remote_only", persona_id, dock.id),
                kira.id: _snap("t_remote_only", kira.id, vault.id),
            },
        }
    )
    packet_remote = sanitize_turn_for_pov_rewriter(bundle, t_remote, viewer_actor_id=kira.id)
    assert packet_remote.is_remote_only_recap is True
    rem_prose, rem_summary = build_offline_pov_turn_rewrite(packet_remote)
    assert rem_prose and "remote exchange" in rem_summary.lower()

    seen_prompts: list[str] = []

    class _RecordingLLM:
        async def complete_structured(
            self,
            messages: list[dict[str, str]],
            response_schema: type[Any],
            *,
            required_properties: list[str] | None = None,
            **kwargs: Any,
        ) -> Any:
            assert required_properties == ["pov_prose", "pov_action_summary"]
            seen_prompts.append("\n".join(m["content"] for m in messages))
            return response_schema.model_validate(
                {
                    "pov_prose": "<think>leaked trace</think><i>The eastern ramp</i> looked clear as Kira scanned the dock.",
                    "pov_action_summary": "<b>Kira</b> watched the eastern ramp.",
                }
            )

    res_witnessed = await rewrite_turn_for_pov(
        bundle,
        t1,
        viewer_actor_id=kira.id,
        ancestor_turns=[t0, t0_wit_anc, t0_unwit_anc, t2_sibling],
        llm=_RecordingLLM(),  # type: ignore[arg-type]
    )
    assert res_witnessed.witness_mode == "witnessed"
    assert res_witnessed.pov_prose == "*The eastern ramp* looked clear as Kira scanned the dock."
    assert res_witnessed.pov_action_summary == "Kira watched the eastern ramp."
    assert "<think>" not in res_witnessed.pov_prose
    assert len(seen_prompts) == 1
    prompt_blob = seen_prompts[0]
    assert "RENN_SECRET_COG" not in prompt_blob
    assert "RENN_MEMORY_SHARD_SECRET" not in prompt_blob
    assert "Renn Secret Dagger" not in prompt_blob
    assert "RENN_LORE_SECRET" not in prompt_blob
    assert "ANC_RENN_PRIVATE_WHISPER" not in prompt_blob
    assert "UNWITNESSED_ANC_" not in prompt_blob
    assert "SIBLING_DESCENDANT_" not in prompt_blob
    assert "44" not in prompt_blob
    assert "stolen ledger" not in prompt_blob
    assert "Palm secret detonator key" not in prompt_blob
    assert "d20" not in prompt_blob.lower()
    assert "Kira_PRIVATE_WANT" in prompt_blob
    assert "harbor_badge" in prompt_blob

    # Native (author == viewer) and Unwitnessed make ZERO LLM calls
    class _FailIfCalledLLM:
        async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("LLM must not be called for native/unwitnessed turns")

    res_native = await rewrite_turn_for_pov(
        bundle, t1, viewer_actor_id=persona_id, ancestor_turns=[t0], llm=_FailIfCalledLLM()  # type: ignore[arg-type]
    )
    assert res_native.witness_mode == "native"
    assert res_native.pov_prose is None

    res_unwit = await rewrite_turn_for_pov(
        bundle, t2_unwitnessed, viewer_actor_id=kira.id, ancestor_turns=[t0, t1], llm=_FailIfCalledLLM()  # type: ignore[arg-type]
    )
    assert res_unwit.witness_mode == "unwitnessed"
    assert res_unwit.pov_prose is None

    # ContentFilterBlockedError must never be swallowed even when allow_offline_fallback=True
    class _ContentBlockedLLM:
        async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
            raise ContentFilterBlockedError("safety")

    with pytest.raises(ContentFilterBlockedError):
        await rewrite_turn_for_pov(
            bundle, t1, viewer_actor_id=kira.id, ancestor_turns=[t0], llm=_ContentBlockedLLM()  # type: ignore[arg-type]
        )

    # Generic provider error falls back deterministically when allow_offline_fallback=True without leaking whispers/secrets
    class _FailingLLM:
        async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
            raise ProviderUnavailableError("disabled", role="actor", provider_id="p1", detail="offline")

    fb_res = await rewrite_turn_for_pov(
        bundle, t1, viewer_actor_id=kira.id, ancestor_turns=[t0], llm=_FailingLLM()  # type: ignore[arg-type]
    )
    assert fb_res.witness_mode == "witnessed"
    assert fb_res.pov_prose is not None
    assert "Watch the eastern ramp." in fb_res.pov_prose
    assert "stolen ledger" not in fb_res.pov_prose
    assert "RENN_SECRET_COG" not in fb_res.pov_prose


def test_pov_replay_mode_sse_stream_partial_resume_and_backfill(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SSE replay streams recent witnessed turns, commits per turn for resume, and supports backfill + replay-mode toggle."""
    seeded = _seed_two_char_campaign(empty_repo)
    u, camp, dock, vault = seeded["user"], seeded["campaign"], seeded["dock"], seeded["vault"]
    persona_id, kira = seeded["persona_char_id"], seeded["kira"]

    turns = [seeded["t0"]]
    for idx in range(1, 5):
        # Turn 2 is offscreen/unwitnessed for Kira; Turns 1, 3, 4 are witnessed
        kira_loc = vault.id if idx == 2 else dock.id
        present = [persona_id] if idx == 2 else [persona_id, kira.id]
        t = _append_turn(
            empty_repo,
            campaign_id=camp.id,
            parent_turn=turns[-1],
            actor_id=kira.id if idx != 2 else "__narrator__",
            pov_actor_id=persona_id,
            user_message=f"Canonical turn {idx} action.",
            raw_prose=f"Canonical turn {idx} prose.",
            active_location_id=dock.id,
            pre_turn=PreTurnAnalysis(present_character_ids=present),
            character_states={
                persona_id: _snap(f"t_{idx}", persona_id, dock.id),
                kira.id: _snap(f"t_{idx}", kira.id, kira_loc),
            },
        )
        turns.append(t)

    # Switch active POV to Kira in Cut mode first
    empty_repo.switch_campaign_pov(camp.id, kira.id, skip_handover=True, replay_mode="cut", owner_id=u.id)

    client = _authed_client(empty_repo, monkeypatch, u.id)
    try:
        # 1. PATCH /pov/replay-mode updates mode -> 'replay' and returns CampaignStateBundle
        patch_res = client.patch(
            f"/api/campaigns/{camp.id}/pov/replay-mode",
            json={"replay_mode": "replay"},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["campaign"]["pov_replay_mode"] == "replay"
        assert patch_res.json()["pov_views_by_turn_id"] == {}

        # 2. Recent window limit=2 covers Turns 3 & 4 (skipping unwitnessed Turn 2 and older Turn 1).
        # Fail on 2nd call with allow_offline_fallback=False -> Turn 3 stays committed, Turn 4 errors cleanly!
        monkeypatch.setattr(settings, "allow_offline_fallback", False)
        call_count = {"n": 0}

        class _FailSecondLLM:
            async def complete_structured(self, messages: Any, schema: type[Any], **kwargs: Any) -> Any:
                call_count["n"] += 1
                if call_count["n"] == 2:
                    raise ProviderUnavailableError(
                        "disabled",
                        role="actor",
                        provider_id="p1",
                        detail="INTERNAL_SECRET_TRACE_DO_NOT_LEAK",
                    )
                return schema.model_validate(
                    {
                        "pov_prose": f"Kira's POV rewrite #{call_count['n']}.",
                        "pov_action_summary": f"Kira witnessed step #{call_count['n']}.",
                    }
                )

        monkeypatch.setattr(campaigns_facade, "llm_client", _FailSecondLLM())
        r_fail = client.post(
            f"/api/campaigns/{camp.id}/pov/replay/stream",
            json={"scope": "recent_window", "recent_limit": 2},
        )
        assert r_fail.status_code == 200
        evs_fail = _parse_sse(r_fail.text)
        assert evs_fail[0][0] == "start"
        assert evs_fail[0][1]["total"] == 2
        assert evs_fail[1][0] == "turn_committed"
        assert evs_fail[1][1]["turn_id"] == turns[3].id
        assert evs_fail[-1][0] == "error"
        assert evs_fail[-1][1]["detail"] == (
            "The configured Actor LLM provider is unavailable. Check your provider settings."
        )
        assert "INTERNAL_SECRET_TRACE" not in evs_fail[-1][1]["detail"]
        assert evs_fail[-1][1]["completed"] == 1

        # ContentFilterBlockedError & generic RuntimeError on /pov/replay/stream emit exact curated details without leaking trace
        class _FilterLLM:
            async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
                raise ContentFilterBlockedError("INTERNAL_SAFETY_FILTER_DETAIL")

        monkeypatch.setattr(campaigns_facade, "llm_client", _FilterLLM())
        r_cf = client.post(
            f"/api/campaigns/{camp.id}/pov/replay/stream",
            json={"scope": "recent_window", "recent_limit": 2},
        )
        evs_cf = _parse_sse(r_cf.text)
        assert evs_cf[-1][0] == "error"
        assert evs_cf[-1][1]["detail"] == (
            "The selected model's safety filter blocked rewriting a turn. Already rewritten turns remain saved."
        )
        assert "INTERNAL_SAFETY_FILTER_DETAIL" not in r_cf.text

        class _UnexpectedErrLLM:
            async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
                raise RuntimeError("INTERNAL_REPLAY_STACK_TRACE")

        monkeypatch.setattr(campaigns_facade, "llm_client", _UnexpectedErrLLM())
        r_unexp = client.post(
            f"/api/campaigns/{camp.id}/pov/replay/stream",
            json={"scope": "recent_window", "recent_limit": 2},
        )
        evs_unexp = _parse_sse(r_unexp.text)
        assert evs_unexp[-1][0] == "error"
        assert evs_unexp[-1][1]["detail"] == (
            "POV replay failed before completion. Already rewritten turns remain saved."
        )
        assert "INTERNAL_REPLAY_STACK_TRACE" not in r_unexp.text

        # Verify Turn 3 is already hydrated on bundle while Turn 4 is still uncached
        views_after_partial = empty_repo.get_turn_pov_views(camp.id, kira.id, owner_id=u.id)
        assert turns[3].id in views_after_partial
        assert turns[4].id not in views_after_partial

        # 3. Resume recent_window -> Turn 3 is skipped, only Turn 4 is rewritten!
        resume_calls: list[str] = []

        class _SuccessLLM:
            async def complete_structured(self, messages: Any, schema: type[Any], **kwargs: Any) -> Any:
                resume_calls.append(messages[1]["content"])
                return schema.model_validate(
                    {
                        "pov_prose": "Kira's resumed POV prose.",
                        "pov_action_summary": "Kira completed the observation.",
                    }
                )

        monkeypatch.setattr(campaigns_facade, "llm_client", _SuccessLLM())
        r_resume = client.post(
            f"/api/campaigns/{camp.id}/pov/replay/stream",
            json={"scope": "recent_window", "recent_limit": 2},
        )
        assert r_resume.status_code == 200
        evs_resume = _parse_sse(r_resume.text)
        assert evs_resume[0][1]["turn_ids"] == [turns[4].id]
        assert evs_resume[1][0] == "turn_committed"
        assert evs_resume[-1][0] == "complete"
        assert len(resume_calls) == 1

        # 4. Backfill earlier turns -> rewrites ONLY Turn 1 (never Turn 2 unwitnessed, never already-cached 3/4)
        r_backfill = client.post(
            f"/api/campaigns/{camp.id}/pov/replay/stream",
            json={"scope": "earlier_backfill", "recent_limit": 2},
        )
        assert r_backfill.status_code == 200
        evs_backfill = _parse_sse(r_backfill.text)
        assert evs_backfill[0][1]["turn_ids"] == [turns[1].id]
        assert evs_backfill[-1][0] == "complete"

        # 5. Canonical turn_nodes.raw_prose & user_message stay strictly untouched
        fresh_bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
        assert fresh_bundle.pov_views_by_turn_id[turns[3].id].pov_prose == "Kira's POV rewrite #1."
        assert fresh_bundle.active_branch_turns[3].raw_prose == "Canonical turn 3 prose."
        assert fresh_bundle.active_branch_turns[3].user_message == "Canonical turn 3 action."
    finally:
        main_module.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_chapter_novelizer_handles_multi_pov_shifts_and_switched_pov(
    empty_repo: CantinaRepository,
) -> None:
    """chapter_novelizer labels per-turn POV authors, emits Viewpoint Shift markers, and adapts directives."""
    seeded = _seed_two_char_campaign(empty_repo)
    camp, dock, vault = seeded["campaign"], seeded["dock"], seeded["vault"]
    persona_id, kira = seeded["persona_char_id"], seeded["kira"]
    t0 = seeded["t0"]

    t1 = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t0,
        actor_id=kira.id,
        pov_actor_id=persona_id,
        user_message="Deckard checks the gate lock.",
        raw_prose="The brass latch clicked shut.",
        active_location_id=dock.id,
        character_states={
            persona_id: _snap("t_1", persona_id, dock.id),
            kira.id: _snap("t_1", kira.id, dock.id),
        },
    )
    t2 = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t1,
        actor_id=seeded["renn"].id,
        pov_actor_id=kira.id,
        user_message="Kira confronts Renn by the vault hatch.",
        raw_prose="Renn froze with one hand on the wheel.",
        active_location_id=vault.id,
        character_states={
            persona_id: _snap("t_2", persona_id, dock.id),
            kira.id: _snap("t_2", kira.id, vault.id),
        },
    )
    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=seeded["user"].id)

    blocks = build_chapter_transcript_blocks([t0, t1, t2], bundle)
    joined = "\n\n".join(b.text for b in blocks)
    assert "[Active POV: Deckard Zero" in joined
    assert "[Viewpoint Shift -> Active POV: Kira" in joined
    assert "Deckard Zero: Deckard checks the gate lock." in joined
    assert "Kira: Kira confronts Renn by the vault hatch." in joined

    directive_multi = _pov_directive("third_person", bundle, turns=[t0, t1, t2])
    assert "multiple rotating viewpoints (Deckard Zero, Kira)" in directive_multi

    # Single-POV chapter after switching entirely to Kira -> directive follows Kira, not retired Persona
    directive_kira = _pov_directive("first_person", bundle, turns=[t2])
    assert "Kira" in directive_kira
    assert "Deckard Zero" not in directive_kira

    seen_system_prompts: list[str] = []

    class _ChapterLLM:
        async def stream_chat(self, messages: list[dict[str, str]], **kwargs: Any) -> AsyncIterator[str]:
            seen_system_prompts.append(messages[0]["content"])
            yield "Deckard secured the lock.\n\n* * *\n\nKira barred the hatch."

        async def complete_structured(self, messages: Any, schema: type[Any], **kwargs: Any) -> Any:
            return schema(title="Harbor Shift", summary="Deckard and Kira hold two fronts.")

    events: list[dict[str, Any]] = []
    async for ev in stream_chapter_novelization(
        [t0, t1, t2],
        bundle,
        world_name=seeded["world"].name,
        chapter_number=1,
        chapter_profile=ModelProfile(model="test-actor"),
        clerk_profile=ModelProfile(model="test-clerk"),
        chapter_max_tokens=1024,
        resolved_prompts={},
        pov_mode="third_person",
        llm=_ChapterLLM(),  # type: ignore[arg-type]
    ):
        events.append(ev)

    assert "Deckard Zero, Kira" in seen_system_prompts[0]
    assert any(ev.get("event") == "complete" and "Kira barred the hatch." in str(ev.get("novel_prose")) for ev in events)


def test_cross_branch_prefix_cache_reuse_and_dormant_branch_zero_llm_cost(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sibling branch sharing prefix t1 reuses t1's cached turn_pov_views row with 0 LLM calls and skips dormant branch turns."""
    seeded = _seed_two_char_campaign(empty_repo)
    u, camp, dock = seeded["user"], seeded["campaign"], seeded["dock"]
    persona_id, kira = seeded["persona_char_id"], seeded["kira"]
    t0 = seeded["t0"]

    t1_shared = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t0,
        actor_id=kira.id,
        pov_actor_id=persona_id,
        user_message="Deckard shares the harbor manifest.",
        raw_prose="Kira studies the harbor manifest.",
        active_location_id=dock.id,
        pre_turn=PreTurnAnalysis(present_character_ids=[persona_id, kira.id]),
        character_states={
            persona_id: _snap("t_shared", persona_id, dock.id),
            kira.id: _snap("t_shared", kira.id, dock.id),
        },
    )
    t2_main = empty_repo.save_turn_node(
        turn_id="branch_a_t2",
        campaign_id=camp.id,
        parent_turn_id=t1_shared.id,
        depth_index=2,
        user_message="Branch A action.",
        actor_id=kira.id,
        pov_actor_id=persona_id,
        raw_prose="Branch A prose.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(present_character_ids=[persona_id, kira.id]),
        world_snapshot=t1_shared.world_snapshot.model_copy(update={"turn_id": "branch_a_t2", "active_location_id": dock.id}),
        character_state=_snap("branch_a_t2", kira.id, dock.id),
        extra_character_states=[_snap("branch_a_t2", persona_id, dock.id)],
        recalled_items=[],
    )
    empty_repo.checkout_turn_branch(camp.id, t1_shared.id, owner_id=u.id)
    t2_alt = empty_repo.save_turn_node(
        turn_id="branch_b_t2",
        campaign_id=camp.id,
        parent_turn_id=t1_shared.id,
        depth_index=2,
        user_message="Branch B action.",
        actor_id=kira.id,
        pov_actor_id=persona_id,
        raw_prose="Branch B prose.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(present_character_ids=[persona_id, kira.id]),
        world_snapshot=t1_shared.world_snapshot.model_copy(update={"turn_id": "branch_b_t2", "active_location_id": dock.id}),
        character_state=_snap("branch_b_t2", kira.id, dock.id),
        extra_character_states=[_snap("branch_b_t2", persona_id, dock.id)],
        recalled_items=[],
    )

    # Start on Branch A and switch POV to Kira
    empty_repo.checkout_turn_branch(camp.id, t2_main.id, owner_id=u.id)
    empty_repo.switch_campaign_pov(camp.id, kira.id, skip_handover=True, owner_id=u.id)

    rewritten_turn_prompts: list[str] = []

    class _CountingLLM:
        async def complete_structured(self, messages: Any, schema: type[Any], **kwargs: Any) -> Any:
            rewritten_turn_prompts.append(messages[1]["content"])
            return schema.model_validate(
                {
                    "pov_prose": f"Rewrite #{len(rewritten_turn_prompts)}",
                    "pov_action_summary": f"Summary #{len(rewritten_turn_prompts)}",
                }
            )

    monkeypatch.setattr(campaigns_facade, "llm_client", _CountingLLM())
    client = _authed_client(empty_repo, monkeypatch, u.id)
    try:
        # Branch A: rewrites t1_shared and t2_main (2 calls)
        r_a = client.post(
            f"/api/campaigns/{camp.id}/pov/replay/stream",
            json={"scope": "all_from_cut"},
        )
        assert r_a.status_code == 200
        evs_a = _parse_sse(r_a.text)
        assert evs_a[0][1]["turn_ids"] == [t1_shared.id, t2_main.id]
        assert len(rewritten_turn_prompts) == 2

        # Checkout Branch B (keeping Kira active POV): t1_shared is already cached with matching prefix source_hash!
        empty_repo.checkout_turn_branch(camp.id, t2_alt.id, owner_id=u.id)
        empty_repo.switch_campaign_pov(camp.id, kira.id, skip_handover=True, owner_id=u.id)
        uncached_b = empty_repo.list_uncached_pov_replay_turns(
            camp.id, scope="all_from_cut", owner_id=u.id
        )
        assert [t.id for t in uncached_b] == [t2_alt.id]

        rewritten_turn_prompts.clear()
        r_b = client.post(
            f"/api/campaigns/{camp.id}/pov/replay/stream",
            json={"scope": "all_from_cut"},
        )
        assert r_b.status_code == 200
        evs_b = _parse_sse(r_b.text)
        assert evs_b[0][1]["turn_ids"] == [t2_alt.id]
        assert len(rewritten_turn_prompts) == 1
        assert "Branch A prose." not in rewritten_turn_prompts[0]
        assert empty_repo.get_turn_pov_views(camp.id, kira.id)[t1_shared.id].pov_prose == "Rewrite #1"
    finally:
        main_module.app.dependency_overrides.clear()


def test_pov_rewriter_uses_first_person_and_invalidates_v1_cache(
    empty_repo: CantinaRepository,
) -> None:
    """POV rewriter prompts and offline fallback enforce first person, and v2 invalidates v1 cache."""
    u = seed_user(empty_repo, username="fp_u", display_name="FP U")
    world, locs = seed_linear_world(empty_repo, owner_id=u.id)
    lilly = seed_character(empty_repo, owner_id=u.id, world_id=world.id, name="Lilly Shepherd")
    persona = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Jake",
            persona_bio="Transfer student",
            autonomous_profile=PersonaAutonomousProfile(
                baseline_psyche=BaselinePsyche(
                    mood_label="Calm",
                    core_drive="Learn",
                    core_fear="Failure",
                    default_want="Explore",
                    default_plan="Walk around",
                ),
                core_persona="Curious",
                communication_style=["Direct"],
            ),
        ),
        owner_id=u.id,
    )
    camp = empty_repo.create_campaign(
        name="First Person Test",
        world_id=world.id,
        character_id=lilly.id,
        character_locations={lilly.id: locs[0].id},
        persona_id=persona.id,
        owner_id=u.id,
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
    assert b0 is not None and b0.campaign.persona_character_id
    p_id = b0.campaign.persona_character_id
    t0 = b0.active_branch_turns[-1]

    t1 = empty_repo.save_turn_node(
        turn_id="turn_fp_1",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Lilly exits Room 101 and walks to the stairs.",
        actor_id=lilly.id,
        pov_actor_id=p_id,
        raw_prose="Lilly pauses in the hallway.",
        cognition=CognitionBlock(feeling="Expectant"),
        pre_turn=PreTurnAnalysis(present_character_ids=[p_id, lilly.id]),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "turn_fp_1"}),
        character_state=b0.character_states[lilly.id].model_copy(update={"turn_id": "turn_fp_1"}),
        extra_character_states=[
            b0.character_states[p_id].model_copy(update={"turn_id": "turn_fp_1"})
        ],
        recalled_items=[],
    )
    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
    assert bundle is not None

    packet = sanitize_turn_for_pov_rewriter(bundle, t1, viewer_actor_id=lilly.id, ancestor_turns=[t0])
    msgs = _build_rewriter_messages(packet)
    sys_msg = msgs[0]["content"]
    assert "FIRST PERSON ('I', 'me', 'my', 'myself')" in sys_msg
    assert "third-person limited" not in sys_msg.lower()
    assert "NEVER 'Lilly Shepherd exits...'" in sys_msg
    assert "Field roles:" in sys_msg

    prose, summary = build_offline_pov_turn_rewrite(packet)
    assert "Lilly Shepherd:" not in prose
    assert summary.startswith("As I witnessed it:") or summary.startswith("I witnessed")

    assert POV_REWRITE_PROMPT_VERSION == 3
    v1_hash = compute_pov_view_source_hash(
        t1, lilly.id, ancestor_turns=[t0], persona_character_id=p_id, prompt_version=1
    )
    empty_repo.upsert_turn_pov_view(
        camp.id,
        turn_id=t1.id,
        viewer_actor_id=lilly.id,
        witness_mode="witnessed",
        pov_prose="Old third-person v1 prose.",
        pov_action_summary="Old summary.",
        source_hash=v1_hash,
        prompt_version=1,
    )
    empty_repo.switch_campaign_pov(camp.id, lilly.id, skip_handover=True, owner_id=u.id)
    uncached = empty_repo.list_uncached_pov_replay_turns(
        camp.id, viewer_actor_id=lilly.id, scope="recent_window", owner_id=u.id
    )
    assert [t.id for t in uncached] == [t1.id]

    # Version 2 rows (including legacy 240-char clipped summaries) are also invalidated by v3.
    v2_hash = compute_pov_view_source_hash(
        t1, lilly.id, ancestor_turns=[t0], persona_character_id=p_id, prompt_version=2
    )
    empty_repo.upsert_turn_pov_view(
        camp.id,
        turn_id=t1.id,
        viewer_actor_id=lilly.id,
        witness_mode="witnessed",
        pov_prose="Old v2 prose.",
        pov_action_summary="Cut off mid-wo",
        source_hash=v2_hash,
        prompt_version=2,
    )
    uncached_v2 = empty_repo.list_uncached_pov_replay_turns(
        camp.id, viewer_actor_id=lilly.id, scope="recent_window", owner_id=u.id
    )
    assert [t.id for t in uncached_v2] == [t1.id]


@pytest.mark.asyncio
async def test_pov_action_summary_boundary_truncation_and_token_budget(
    empty_repo: CantinaRepository,
) -> None:
    """Summaries up to 800 chars pass intact, oversized ones cut cleanly at boundaries, and max_tokens is 2048."""
    assert _MAX_POV_ACTION_SUMMARY_CHARS == 800
    assert _POV_REWRITE_MAX_TOKENS == 2048

    short_summary = "I kept my voice level and walked past the oak desk without glancing back."
    assert truncate_at_sentence_or_word_boundary(short_summary, 800) == short_summary

    # Multi-sentence text exceeding 800 chars cuts cleanly right after a complete sentence (including quote).
    s1 = "I pause at the archway, clutching my canvas satchel to my ribs while checking the marble tile. " * 7
    s2 = 'I told him softly, "Leave it alone." '
    s3 = "Then I ducked down to gather the scattered notebooks before anyone from the stairwell could notice the tea spill across the stone floor."
    multi = (s1 + s2 + s3).strip()
    assert len((s1 + s2).strip()) <= 800
    assert len(multi) > 800
    cut_sentence = truncate_at_sentence_or_word_boundary(multi, 800)
    assert len(cut_sentence) <= 800
    assert cut_sentence == (s1 + s2).strip()
    assert not cut_sentence.endswith("…")
    assert cut_sentence[-1] == '"'

    # Decimals/abbreviations right before the cap are not misread as sentence terminators.
    decimal_lead = "I checked my 0.5mm drafting lead and "
    single_long = decimal_lead + " ".join(f"word{i}" for i in range(180))
    assert len(single_long) > 800
    cut_word = truncate_at_sentence_or_word_boundary(single_long, 800)
    assert len(cut_word) <= 800
    assert cut_word.endswith("…")
    preceding = cut_word[:-1]
    assert single_long.startswith(preceding)
    assert single_long[len(preceding)] == " "

    # Unbroken token longer than ceiling cuts hard with ellipsis at exact cap.
    unbroken = "x" * 950
    cut_unbroken = truncate_at_sentence_or_word_boundary(unbroken, 800)
    assert len(cut_unbroken) == 800
    assert cut_unbroken.endswith("…")

    # ~400-char summary passes through rewrite_turn_for_pov without 240-char slicing, with max_tokens=2048.
    seeded = _seed_two_char_campaign(empty_repo)
    camp = seeded["campaign"]
    dock = seeded["dock"]
    persona_id = seeded["persona_char_id"]
    kira = seeded["kira"]
    t0 = seeded["t0"]
    t1 = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t0,
        actor_id=kira.id,
        pov_actor_id=persona_id,
        user_message="Kira checks the harbor manifest.",
        raw_prose="Kira tilted the lantern over the wet ink.",
        active_location_id=dock.id,
        pre_turn=PreTurnAnalysis(present_character_ids=[persona_id, kira.id]),
        character_states={
            persona_id: _snap("t_budget", persona_id, dock.id),
            kira.id: _snap("t_budget", kira.id, dock.id),
        },
    )
    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=seeded["user"].id)
    summary_400 = (
        "I step beside the wooden lectern with my satchel tucked under one arm and study the smeared ink "
        "along the harbor ledger, noting two altered berth timestamps before lowering the lantern and "
        "telling Deckard that the third freight manifest was forged after midnight. I keep my hand near "
        "my coat pocket in case the dock watch approaches from the eastern ramp."
    )
    assert 300 < len(summary_400) < 800

    seen_max_tokens: list[int | None] = []

    class _CheckingLLM:
        async def complete_structured(
            self,
            messages: list[dict[str, str]],
            response_schema: type[Any],
            *,
            max_tokens: int | None = None,
            **kwargs: Any,
        ) -> Any:
            seen_max_tokens.append(max_tokens)
            return response_schema.model_validate(
                {
                    "pov_prose": "I lowered the lantern over the harbor ledger as rain ticked against the iron pilings.",
                    "pov_action_summary": summary_400,
                }
            )

    res = await rewrite_turn_for_pov(
        bundle,
        t1,
        viewer_actor_id=kira.id,
        ancestor_turns=[t0],
        llm=_CheckingLLM(),  # type: ignore[arg-type]
    )
    assert seen_max_tokens == [2048]
    assert res.pov_action_summary == summary_400
