"""Tests for Campaign Neuromancer chapter reading, editing, fallback, and model switching."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.config import ModelProfile, settings
from app.db.repository import CantinaRepository
from app.dependencies import (
    describe_gm_chapter_model_option,
    resolve_effective_gm_execution_profile,
    resolve_effective_models,
)
from app.engine.gm_talk import build_gm_context_and_messages, search_gm_mentions
from app.engine.gm_tools import (
    compute_chapter_snapshot_hash,
    compute_gm_tool_round_max_tokens,
    describe_gm_tool_status,
    execute_gm_tool,
)
from app.engine.llm_client import ToolsUnsupportedError
from app.prompts import FACTORY_DEFAULT_PROMPTS
from app.schemas.auth import EffectiveWarning
from app.schemas.character import CognitionBlock
from app.schemas.gm import GmChapterProposal, GmMentionRef
from app.schemas.llm_tools import LlmToolCall, LlmToolCompletionResult
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import PreTurnAnalysis
from app.services.zcc_campaign_io import extract_campaign_export_bundle, ingest_campaigns_atomic
from tests.factories import seed_character, seed_world


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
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


def _seed_campaign_with_chapters(repo: CantinaRepository, owner_id: str) -> dict[str, Any]:
    world = seed_world(repo, owner_id=owner_id, name="Arcadia")
    char = seed_character(repo, owner_id=owner_id, name="Kira")
    persona = repo.create_persona(
        PersonaCreatePayload(name="Vex", tagline="Pilot", persona_bio="Ex-courier."),
        owner_id=owner_id,
    )
    campaign = repo.create_campaign(
        name="Chapter Run",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=owner_id,
    )
    bundle = repo.get_campaign_state_bundle(campaign.id, owner_id=owner_id)
    prev_turn = bundle.active_branch_turns[0]
    turns = [prev_turn]
    for idx in range(1, 5):
        tid = f"turn_ch_{idx}"
        snap = prev_turn.world_snapshot.model_copy(update={"turn_id": tid})
        cstate = prev_turn.character_state.model_copy(update={"turn_id": tid})
        prev_turn = repo.save_turn_node(
            turn_id=tid,
            campaign_id=campaign.id,
            parent_turn_id=prev_turn.id,
            depth_index=idx,
            user_message=f"Turn {idx} prompt: inspect locker {idx}.",
            actor_id=char.id,
            raw_prose=f"Turn {idx} prose: Kira opens locker {idx}. " + ("Detail. " * 220),
            cognition=CognitionBlock(
                recall=f"SECRET_COG_{idx}",
                feeling="Alert",
                valence=0.0,
                arousal=0.4,
                want="Find key",
                plan="Open locker",
            ),
            pre_turn=PreTurnAnalysis(
                user_sentiment="neutral",
                subtext_interpretation="Searching",
                mentioned_entities=[],
                memory_search_queries=[],
                spatial_intent="stay",
            ),
            world_snapshot=snap,
            character_state=cstate,
            recalled_items=[],
        )
        turns.append(prev_turn)

    repo.checkout_turn_branch(campaign.id, turns[-1].id, owner_id=owner_id)
    ch1, _ = repo.create_campaign_chapter(
        campaign.id,
        turns[2].id,
        owner_id=owner_id,
        title="Rain at the Gate",
        summary="Vex and Kira clear customs and locate the first locker.",
        novel_prose=(
            "Rain hammered the brass canopy of Skyport Gate.\n\n"
            "Kira checked the brass manifest while Vex watched the concourse.\n\n"
            "\"Locker one is empty,\" Kira said quietly."
        ),
        steering_note="HIDDEN_STEERING_DIRECTIVE_999",
        generate=False,
    )
    ch2, bundle = repo.create_campaign_chapter(
        campaign.id,
        turns[4].id,
        owner_id=owner_id,
        title="",
        summary="",
        novel_prose="",
        generate=False,
    )
    return {
        "campaign": bundle.campaign,
        "bundle": bundle,
        "turns": turns,
        "ch1": ch1,
        "ch2": ch2,
    }


def test_chapters_toc_mentions_and_non_tool_fallback(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    _client, repo, _ = api_env
    _headers, user_id, _ = api_user_factory("gm_chap_toc")
    seeded = _seed_campaign_with_chapters(repo, user_id)
    cid = seeded["campaign"].id
    ch1 = seeded["ch1"]

    cands = search_gm_mentions(repo, cid, user_id, category="chapters", q="ch 1")
    assert len(cands) == 1
    assert cands[0].kind == "chapter"
    assert cands[0].id == ch1.id
    assert cands[0].label == "Chapter 1"

    prep_no_tools = asyncio.run(
        build_gm_context_and_messages(
            repo,
            campaign_id=cid,
            owner_id=user_id,
            user_message="Summarize @chapter 1 and its turns",
            mentions=[],
            working_memory_turns=4,
            context_size=8192,
            gm_max_tokens=1024,
            resolved_prompts=FACTORY_DEFAULT_PROMPTS,
            gm_tools_enabled=False,
        )
    )
    sys_msg = prep_no_tools.messages[0]["content"]
    assert "<chapters>" in sys_msg
    assert "Rain at the Gate" in sys_msg
    assert "Turns #0–#2" in sys_msg
    assert "read-only metadata; full chapter prose and chapter editing require GM Agentic Tools" in sys_msg
    assert "### Pinned Chapter 1: Rain at the Gate" in sys_msg
    # Never dump novel prose into TOC or @chapter pin
    assert "Rain hammered the brass canopy" not in sys_msg
    assert "HIDDEN_STEERING_DIRECTIVE_999" not in sys_msg
    assert any(s.kind == "chapter" and s.id == ch1.id for s in prep_no_tools.pinned_sources)


def test_get_campaign_chapter_pagination_and_turn_inspection(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    _client, repo, _ = api_env
    _headers, user_id, _ = api_user_factory("gm_chap_read")
    seeded = _seed_campaign_with_chapters(repo, user_id)
    cid = seeded["campaign"].id
    long_prose = "\n\n".join(f"Paragraph {i}: " + ("word " * 140) for i in range(1, 10))
    repo.update_campaign_chapter_content(
        cid,
        seeded["ch1"].id,
        owner_id=user_id,
        title="Rain at the Gate",
        summary="Custom summary.",
        novel_prose=long_prose,
    )
    bundle = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    from app.engine.gm_talk import _compute_branch_visibility

    vis = _compute_branch_visibility(bundle)
    base_ids = repo.get_base_world_lore_ids(bundle.campaign.world_id)
    emitted: list[Any] = []

    out1, src1, prop1 = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=bundle,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(
                id="c1",
                name="get_campaign_chapter",
                arguments={"chapter_number": 1, "offset_chars": 0, "limit_chars": 2000},
            ),
            emitted_proposals=emitted,
        )
    )
    assert prop1 is None
    assert out1["has_more"] is True
    assert out1["next_offset_chars"] > 0
    assert "steering_note" not in out1
    assert "HIDDEN_STEERING_DIRECTIVE_999" not in json.dumps(out1)
    assert "<chapter_prose>" in out1["chapter_prose"]
    assert src1 and src1[0].kind == "chapter"

    out2, _src2, _prop2 = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=bundle,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(
                id="c2",
                name="get_campaign_chapter",
                arguments={
                    "chapter_number": 1,
                    "offset_chars": out1["next_offset_chars"],
                    "limit_chars": 12000,
                },
            ),
            emitted_proposals=emitted,
        )
    )
    assert out2["returned_chars"] > 0

    # Focused 1-2 turn lookup returns expanded verbatim output (>1400 chars) and gates cognition
    t_out, _tsrc, _tprop = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=bundle,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(
                id="t1",
                name="get_campaign_turns",
                arguments={"start_turn": 1, "end_turn": 1},
            ),
            emitted_proposals=emitted,
        )
    )
    detail = t_out["turns"][0]["detail"]
    assert len(detail) > 1500
    assert "SECRET_COG_1" not in detail
    assert describe_gm_tool_status("get_campaign_chapter", {"chapter_number": 1}) == "Reading Chapter 1…"


def test_propose_chapter_update_validation_and_confirm_lifecycle(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("gm_chap_edit")
    seeded = _seed_campaign_with_chapters(repo, user_id)
    cid = seeded["campaign"].id
    ch1 = seeded["ch1"]
    ch2 = seeded["ch2"]
    bundle = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    from app.engine.gm_talk import _compute_branch_visibility

    vis = _compute_branch_visibility(bundle)
    base_ids = repo.get_base_world_lore_ids(bundle.campaign.world_id)
    emitted: list[Any] = []

    # Reject ambiguous or missing hunks and oversized full replace
    bad_miss, _, _ = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=bundle,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(
                id="e1",
                name="propose_chapter_update",
                arguments={
                    "chapter_number": 1,
                    "prose_edits": [{"old_text": "nonexistent text", "new_text": "x"}],
                },
            ),
            emitted_proposals=emitted,
        )
    )
    assert "No exact match found" in bad_miss["error"]

    # Reject overlap
    bad_overlap, _, _ = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=bundle,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(
                id="e2",
                name="propose_chapter_update",
                arguments={
                    "chapter_number": 1,
                    "prose_edits": [
                        {"old_text": "brass manifest while Vex", "new_text": "steel manifest while Vex"},
                        {"old_text": "while Vex watched the concourse", "new_text": "while Vex scanned the concourse"},
                    ],
                },
            ),
            emitted_proposals=emitted,
        )
    )
    assert "Overlapping" in bad_overlap["error"]

    # Stage valid multi-item proposal (title + hunk + reasoning-tag stripping)
    ok_out, _, staged_prop = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=bundle,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(
                id="e3",
                name="propose_chapter_update",
                arguments={
                    "chapter_number": 1,
                    "title": "<think>hmm</think>Storm at Skyport Gate",
                    "prose_edits": [
                        {
                            "old_text": "Kira checked the brass manifest",
                            "new_text": "<cognition>secret</cognition>Kira scanned the steel manifest",
                            "rationale": "Fix material continuity",
                        },
                        {
                            "old_text": "\"Locker one is empty,\" Kira said quietly.",
                            "new_text": "",
                            "rationale": "Remove redundant line",
                        },
                    ],
                    "rationale": "Continuity & tightness polish",
                },
            ),
            emitted_proposals=emitted,
        )
    )
    assert ok_out["staged"] is True
    assert isinstance(staged_prop, GmChapterProposal)
    assert staged_prop.changes[0].after_text == "Storm at Skyport Gate"
    assert staged_prop.changes[1].after_text == "Kira scanned the steel manifest"
    assert staged_prop.changes[2].after_text == ""
    assert staged_prop.snapshot_hash == compute_chapter_snapshot_hash(
        next(c for c in bundle.chapters if c.id == ch1.id)
    )

    # Persist proposal message
    _u_msg, asst_msg = repo.append_gm_message_pair(
        campaign_id=cid,
        anchor_turn_id=bundle.campaign.active_leaf_turn_id,
        user_content="Fix Ch 1",
        user_mentions=[],
        assistant_content="Staged edits.",
        sources=[],
        assistant_chapter_proposals=[staged_prop],
    )

    # Confirm subset (skip title, apply hunk 1 with inline edit + hunk 2 empty deletion) with slim header
    confirm_res = client.post(
        f"/api/campaigns/{cid}/gm/chapter-proposals/{staged_prop.id}/confirm",
        headers={**headers, "X-Cantina-Bundle-Mode": "slim"},
        json={
            "proposal_message_id": asst_msg.id,
            "selected_change_ids": [staged_prop.changes[1].change_id, staged_prop.changes[2].change_id],
            "edited_values": {staged_prop.changes[1].change_id: "Kira checked the titanium manifest"},
        },
    )
    assert confirm_res.status_code == 200
    body = confirm_res.json()
    assert body["chapter"]["id"] == ch1.id
    assert body["chapter"]["prose_loaded"] is True
    assert body["chapter"]["user_edited"] is True
    assert body["chapter"]["title"] == "Rain at the Gate"  # skipped
    assert "Kira checked the titanium manifest" in body["chapter"]["novel_prose"]
    assert "Locker one is empty" not in body["chapter"]["novel_prose"]
    assert body["chapter"]["start_turn_id"] == ch1.start_turn_id
    assert body["chapter"]["end_turn_id"] == ch1.end_turn_id
    assert body["proposal"]["status"] == "confirmed"
    assert body["proposal"]["changes"][0]["applied"] is False
    assert body["proposal"]["changes"][1]["applied"] is True
    # Slim bundle strips novel_prose from bundle.chapters while body.chapter keeps full prose
    slim_ch1 = next(c for c in body["bundle"]["chapters"] if c["id"] == ch1.id)
    assert slim_ch1["prose_loaded"] is False

    # Draft chapter full replace transitions draft -> ready and sets user_edited=1
    bundle_after = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    draft_out, _, draft_prop = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=bundle_after,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(
                id="e4",
                name="propose_chapter_update",
                arguments={
                    "chapter_id": ch2.id,
                    "title": "The Empty Vault",
                    "summary": "Kira inspects the remaining lockers.",
                    "replace_full_prose": "The second corridor smelled of ozone.",
                },
            ),
            emitted_proposals=[],
        )
    )
    assert draft_out["staged"] is True
    assert draft_prop is not None
    _u2, asst2 = repo.append_gm_message_pair(
        campaign_id=cid,
        anchor_turn_id=bundle_after.campaign.active_leaf_turn_id,
        user_content="Draft Ch 2",
        user_mentions=[],
        assistant_content="Staged Ch 2.",
        sources=[],
        assistant_chapter_proposals=[draft_prop],
    )
    res2 = client.post(
        f"/api/campaigns/{cid}/gm/chapter-proposals/{draft_prop.id}/confirm",
        headers=headers,
        json={
            "proposal_message_id": asst2.id,
            "selected_change_ids": [c.change_id for c in draft_prop.changes],
        },
    )
    assert res2.status_code == 200
    assert res2.json()["chapter"]["status"] == "ready"
    assert res2.json()["chapter"]["user_edited"] is True

    # Stale snapshot hash rejected with 409
    stale_prop = draft_prop.model_copy(
        update={"id": "chprop_stale_test", "snapshot_hash": "0" * 64}
    )
    repo.append_gm_message_pair(
        campaign_id=cid,
        anchor_turn_id=bundle_after.campaign.active_leaf_turn_id,
        user_content="Stale",
        user_mentions=[],
        assistant_content="Stale.",
        sources=[],
        assistant_chapter_proposals=[stale_prop],
    )
    stale_res = client.post(
        f"/api/campaigns/{cid}/gm/chapter-proposals/{stale_prop.id}/confirm",
        headers=headers,
        json={"selected_change_ids": [stale_prop.changes[0].change_id]},
    )
    assert stale_res.status_code == 409

    # Cancel endpoint
    cancel_prop = draft_prop.model_copy(update={"id": "chprop_cancel_test"})
    repo.append_gm_message_pair(
        campaign_id=cid,
        anchor_turn_id=bundle_after.campaign.active_leaf_turn_id,
        user_content="Cancel",
        user_mentions=[],
        assistant_content="Cancel.",
        sources=[],
        assistant_chapter_proposals=[cancel_prop],
    )
    cancel_res = client.patch(
        f"/api/campaigns/{cid}/gm/chapter-proposals/{cancel_prop.id}",
        headers=headers,
        json={"status": "cancelled"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["proposal"]["status"] == "cancelled"

    # Generating chapter cannot be edited (tool rejects & confirm rejects with 409)
    repo.update_campaign_chapter_generation(cid, ch2.id, status="generating")
    gen_bundle = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    gen_ch2 = next(c for c in gen_bundle.chapters if c.id == ch2.id)
    gen_tool_out, _, _ = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=gen_bundle,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(
                id="e_gen",
                name="propose_chapter_update",
                arguments={"chapter_id": ch2.id, "title": "Blocked"},
            ),
            emitted_proposals=[],
        )
    )
    assert "generating" in gen_tool_out["error"].lower()

    gen_prop = draft_prop.model_copy(
        update={
            "id": "chprop_generating_test",
            "snapshot_hash": compute_chapter_snapshot_hash(gen_ch2),
        }
    )
    repo.append_gm_message_pair(
        campaign_id=cid,
        anchor_turn_id=gen_bundle.campaign.active_leaf_turn_id,
        user_content="Gen",
        user_mentions=[],
        assistant_content="Gen.",
        sources=[],
        assistant_chapter_proposals=[gen_prop],
    )
    gen_confirm_res = client.post(
        f"/api/campaigns/{cid}/gm/chapter-proposals/{gen_prop.id}/confirm",
        headers=headers,
        json={"selected_change_ids": [gen_prop.changes[0].change_id]},
    )
    assert gen_confirm_res.status_code == 409


def test_chapter_model_switching_tool_floor_and_tools_unsupported_fallback(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _ = api_env
    monkeypatch.setattr(settings, "allow_user_model_overrides", True)
    monkeypatch.setattr(settings, "gm_tools_enabled", True)
    monkeypatch.setattr(settings, "gm_max_tokens", 512)
    monkeypatch.setattr(settings, "gm_temperature", 0.35)
    monkeypatch.setattr(settings, "chapter_temperature", 0.92)
    monkeypatch.setattr(settings, "chapter_context_size", 32768)
    monkeypatch.setattr(
        settings,
        "chapter_actor_profile",
        ModelProfile(
            provider_id="prov_chap",
            model="literary-32k",
            base_url="http://localhost:11434/v1",
            context_size=32768,
        ),
    )

    headers, user_id, _ = api_user_factory("gm_chap_model")
    seeded = _seed_campaign_with_chapters(repo, user_id)
    cid = seeded["campaign"].id
    eff = resolve_effective_models(user_id)
    # Attach synthetic chapter_actor_profile in case provider_id resolution cleared it
    chap_prof = ModelProfile(
        provider_id="prov_chap",
        model="literary-32k",
        base_url="http://localhost:11434/v1",
        context_size=32768,
    )
    eff_with_chap = eff.__class__(**{**eff.__dict__, "chapter_actor_profile": chap_prof, "warnings": []})

    opt = describe_gm_chapter_model_option(eff_with_chap)
    assert opt.available is True
    assert opt.model_name == "literary-32k"

    exec_prof, _role, eff_ov, notice = resolve_effective_gm_execution_profile(
        eff_with_chap, "chapter", has_chapter_focus=True
    )
    assert eff_ov == "chapter"
    assert notice is None
    assert exec_prof.model == "literary-32k"
    assert exec_prof.temperature == pytest.approx(0.35)
    assert exec_prof.context_size == 32768

    # Tool-round max_tokens floor raises 512 -> 4096 within context headroom
    floor_tok = compute_gm_tool_round_max_tokens(exec_prof, [{"role": "user", "content": "hi"}])
    assert floor_tok == 4096

    # Same-model silently boosts context without marking chapter_model_available
    same_prof = eff.actor.model_copy()
    eff_same = eff.__class__(**{**eff.__dict__, "chapter_actor_profile": same_prof, "warnings": []})
    assert describe_gm_chapter_model_option(eff_same).available is False
    boosted_prof, _, _, _ = resolve_effective_gm_execution_profile(
        eff_same, "default", has_chapter_focus=True
    )
    assert boosted_prof.context_size == 32768

    # End-to-end SSE: 1) un-pinned chapter tool call emits chapter_model_hint;
    # 2) model_override="chapter" with ToolsUnsupportedError emits code="chapter_model_tools_unsupported"
    monkeypatch.setattr("app.routers.campaigns.resolve_effective_models", lambda _uid: eff_with_chap)

    class _FakeLLM:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        async def complete_with_tools(
            self,
            messages: list[dict[str, Any]],
            tools: list[Any],
            *,
            profile: ModelProfile,
            disable_reasoning: bool = True,
        ) -> LlmToolCompletionResult:
            self.calls.append(("tools", profile.model))
            if profile.model == "literary-32k":
                raise ToolsUnsupportedError("No tools on literary model")
            if not any(m.get("role") == "tool" for m in messages):
                return LlmToolCompletionResult(
                    content="",
                    tool_calls=[
                        LlmToolCall(
                            id="call_ch1",
                            name="get_campaign_chapter",
                            arguments={"chapter_number": 1},
                        )
                    ],
                )
            return LlmToolCompletionResult(content="Chapter 1 covers customs.", tool_calls=[])

        async def stream_chat(
            self,
            messages: list[dict[str, Any]],
            *,
            profile: ModelProfile,
            disable_reasoning: bool = True,
        ) -> AsyncIterator[str]:
            self.calls.append(("stream", profile.model))
            yield "Read-only chapter overview."

    fake_llm = _FakeLLM()
    monkeypatch.setattr("app.routers.campaigns.llm_client", fake_llm)
    monkeypatch.setattr("app.engine.gm_tools.llm_client", fake_llm)

    # 1) GET /gm/messages exposes chapter_model_available
    msg_res = client.get(f"/api/campaigns/{cid}/gm/messages", headers=headers)
    assert msg_res.status_code == 200
    assert msg_res.json()["chapter_model_available"] is True
    assert msg_res.json()["chapter_model_name"] == "literary-32k"

    # 2) Regular model calls chapter tool -> chapter_model_hint SSE event
    r1 = client.post(
        f"/api/campaigns/{cid}/gm/chat",
        headers=headers,
        json={"message": "What happens in Rain at the Gate?", "mentions": [], "model_override": "default"},
    )
    assert r1.status_code == 200
    evs1 = _parse_sse(r1.text)
    hints = [d for name, d in evs1 if name == "chapter_model_hint"]
    assert len(hints) == 1
    assert hints[0]["model_name"] == "literary-32k"

    # 3) Chapter model override hits ToolsUnsupportedError -> notice with code + read-only stream
    r2 = client.post(
        f"/api/campaigns/{cid}/gm/chat",
        headers=headers,
        json={
            "message": "Inspect @Chapter 1",
            "mentions": [GmMentionRef(kind="chapter", id=seeded["ch1"].id, label="Chapter 1").model_dump()],
            "model_override": "chapter",
        },
    )
    assert r2.status_code == 200
    evs2 = _parse_sse(r2.text)
    notices = [d for name, d in evs2 if name == "notice"]
    assert any(n.get("code") == "chapter_model_tools_unsupported" for n in notices)
    assert any(name == "token" and "Read-only chapter overview." in d.get("text", "") for name, d in evs2)
    assert ("stream", "literary-32k") in fake_llm.calls

    # 4) Warning on chapter_actor disables availability and forces fallback notice
    eff_warn = eff.__class__(
        **{
            **eff.__dict__,
            "chapter_actor_profile": chap_prof,
            "warnings": [EffectiveWarning(role="chapter_actor", code="no_token")],
        }
    )
    warn_opt = describe_gm_chapter_model_option(eff_warn)
    assert warn_opt.available is False
    assert warn_opt.warning is not None
    fb_prof, _, fb_ov, fb_notice = resolve_effective_gm_execution_profile(eff_warn, "chapter")
    assert fb_ov == "default"
    assert fb_prof.model == eff.actor.model
    assert fb_notice is not None


def test_negative_cases_bounds_branch_isolation_toc_truncation_and_zcc_roundtrip(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("gm_chap_neg")
    seeded = _seed_campaign_with_chapters(repo, user_id)
    cid = seeded["campaign"].id
    ch1 = seeded["ch1"]
    bundle = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    from app.engine.gm_talk import _compute_branch_visibility
    from app.engine.gm_talk.context_builder import _format_chapters_toc_block

    vis = _compute_branch_visibility(bundle)
    base_ids = repo.get_base_world_lore_ids(bundle.campaign.world_id)

    # 1) Multi-match, both prose_edits+replace_full_prose, oversized replace, no-op, duplicate chapter
    repo.update_campaign_chapter_content(
        cid,
        ch1.id,
        owner_id=user_id,
        title="Gate Check",
        summary="Summary one.",
        novel_prose=('"Copy."\n\n' + ("Word " * 900) + '\n\n"Copy."'),
    )
    b_long = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    multi_err, _, _ = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=b_long,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(
                id="n1",
                name="propose_chapter_update",
                arguments={"chapter_number": 1, "prose_edits": [{"old_text": '"Copy."', "new_text": '"Roger."'}]},
            ),
            emitted_proposals=[],
        )
    )
    assert "Matched 2 occurrences" in multi_err["error"]

    both_err, _, _ = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=b_long,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(
                id="n2",
                name="propose_chapter_update",
                arguments={"chapter_number": 1, "prose_edits": [{"old_text": "Word", "new_text": "W"}], "replace_full_prose": "x"},
            ),
            emitted_proposals=[],
        )
    )
    assert "not both" in both_err["error"]

    big_err, _, _ = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=b_long,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(id="n3", name="propose_chapter_update", arguments={"chapter_number": 1, "replace_full_prose": "Short"}),
            emitted_proposals=[],
        )
    )
    assert "4000 characters" in big_err["error"]

    noop_err, _, _ = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=b_long,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(id="n4", name="propose_chapter_update", arguments={"chapter_number": 1, "title": "Gate Check"}),
            emitted_proposals=[],
        )
    )
    assert "No effective changes" in noop_err["error"]

    ok_out, _, ok_prop = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=b_long,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(id="n5", name="propose_chapter_update", arguments={"chapter_number": 1, "title": "Gate Check II"}),
            emitted_proposals=[],
        )
    )
    assert ok_out["staged"] is True and ok_prop is not None
    dup_err, _, _ = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=b_long,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(id="n6", name="propose_chapter_update", arguments={"chapter_number": 1, "title": "Gate Check III"}),
            emitted_proposals=[ok_prop],
        )
    )
    assert "already staged" in dup_err["error"]

    # 2) get_campaign_turns: 3-6 turns clamp to <= 2200 chars vs 1-2 turns 8000; cognition respects unlock_lore
    t_range, _, _ = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=b_long,
            vis=vis,
            base_world_ids=base_ids,
            call=LlmToolCall(id="nt1", name="get_campaign_turns", arguments={"start_turn": 1, "end_turn": 4}),
            emitted_proposals=[],
        )
    )
    assert len(t_range["turns"]) == 4
    assert all(len(t["detail"]) <= 2200 for t in t_range["turns"])
    assert all("SECRET_COG_" not in t["detail"] for t in t_range["turns"])

    repo.update_campaign_world_settings(
        cid,
        b_long.campaign.world_settings.model_copy(update={"unlock_lore": True}),
        owner_id=user_id,
    )
    b_unlocked = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    vis_unlocked = _compute_branch_visibility(b_unlocked)
    t_unlk, _, _ = asyncio.run(
        execute_gm_tool(
            repo,
            bundle=b_unlocked,
            vis=vis_unlocked,
            base_world_ids=base_ids,
            call=LlmToolCall(id="nt2", name="get_campaign_turns", arguments={"start_turn": 1, "end_turn": 1}),
            emitted_proposals=[],
        )
    )
    assert "Cognition (GM Mode):" in t_unlk["turns"][0]["detail"]
    assert "Find key" in t_unlk["turns"][0]["detail"]

    # 3) Confirm 422 on invalid inline edit bounds & 404 when chapter is off active branch
    _u, asst_m = repo.append_gm_message_pair(
        campaign_id=cid,
        anchor_turn_id=b_long.campaign.active_leaf_turn_id,
        user_content="Update title",
        user_mentions=[],
        assistant_content="Proposal ready.",
        sources=[],
        assistant_chapter_proposals=[ok_prop],
    )
    bad_title_res = client.post(
        f"/api/campaigns/{cid}/gm/chapter-proposals/{ok_prop.id}/confirm",
        headers=headers,
        json={
            "proposal_message_id": asst_m.id,
            "selected_change_ids": [ok_prop.changes[0].change_id],
            "edited_values": {ok_prop.changes[0].change_id: "x" * 121},
        },
    )
    assert bad_title_res.status_code == 422

    # Checkout earlier turn (turn 0) on a sibling branch -> ch1 no longer on active branch -> 404
    t0 = seeded["turns"][0]
    sib = repo.save_turn_node(
        turn_id="turn_sib_0",
        campaign_id=cid,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Alternate path",
        actor_id=b_long.campaign.character_id,
        raw_prose="Alternate scene.",
        cognition=CognitionBlock(
            recall="",
            feeling="Calm",
            valence=0.0,
            arousal=0.3,
            want="Explore",
            plan="Take alternate route",
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="calm",
            subtext_interpretation="",
            mentioned_entities=[],
            memory_search_queries=[],
            spatial_intent="stay",
        ),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "turn_sib_0"}),
        character_state=t0.character_state.model_copy(update={"turn_id": "turn_sib_0"}),
        recalled_items=[],
    )
    repo.checkout_turn_branch(cid, sib.id, owner_id=user_id)
    off_branch_res = client.post(
        f"/api/campaigns/{cid}/gm/chapter-proposals/{ok_prop.id}/confirm",
        headers=headers,
        json={"selected_change_ids": [ok_prop.changes[0].change_id]},
    )
    assert off_branch_res.status_code == 404
    # Checkout original branch back for TOC & ZCC test
    repo.checkout_turn_branch(cid, seeded["turns"][-1].id, owner_id=user_id)

    # 4) <chapters> TOC tight token budget omits earlier entries cleanly
    many_chapters = [ch1.model_copy(update={"id": f"c_{i}", "chapter_number": i, "title": f"Chapter {i} Title", "summary": "Summary " * 15}) for i in range(1, 20)]
    tight_toc = _format_chapters_toc_block(
        b_long.model_copy(update={"chapters": many_chapters}),
        gm_tools_enabled=True,
        max_tokens=180,
    )
    assert tight_toc is not None
    assert "earlier chapter(s) omitted for context budget" in tight_toc

    # 5) .zcc export/import round-trip preserves & remaps chapter_proposals_json
    repo.append_gm_message_pair(
        campaign_id=cid,
        anchor_turn_id=seeded["turns"][-1].id,
        user_content="Save prop",
        user_mentions=[],
        assistant_content="Prop attached.",
        sources=[],
        assistant_chapter_proposals=[ok_prop],
    )
    extracted = extract_campaign_export_bundle(repo, cid, owner_id=user_id, include_gm_chat=True)
    remapped_ids: dict[str, str] = {
        b_long.campaign.world_id: b_long.campaign.world_id,
        b_long.campaign.character_id: b_long.campaign.character_id,
        **{loc.id: loc.id for loc in b_long.visible_locations},
    }
    if b_long.campaign.persona_id:
        remapped_ids[b_long.campaign.persona_id] = b_long.campaign.persona_id
    imported_names, import_errs = ingest_campaigns_atomic(
        repo,
        campaigns_data=[extracted.campaign_payload],
        user_id=user_id,
        id_remap=remapped_ids,
        import_as_standalone=False,
        campaign_private_world_ids=set(),
        campaign_private_char_ids=set(),
    )
    assert import_errs == []
    imported_camp = next(c for c in repo.list_campaigns(owner_id=user_id) if c.name == imported_names[0])
    imp_bundle = repo.get_campaign_state_bundle(imported_camp.id, owner_id=user_id)
    imp_msgs = repo.list_gm_messages_for_branch(imported_camp.id, {t.id for t in imp_bundle.active_branch_turns})
    imp_cprops = [cp for m in imp_msgs for cp in m.chapter_proposals]
    assert len(imp_cprops) >= 1
    assert imp_cprops[0].chapter_id == imp_bundle.chapters[0].id
    assert imp_cprops[0].id != ok_prop.id
