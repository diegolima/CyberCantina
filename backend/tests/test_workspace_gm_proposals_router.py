"""Router, SSE proposal staging, apply/dismiss REST, and negative leak tests for Phase 2 Workspace GM."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient

from app import main as main_module
from app.auth import get_current_user
from app.config import ModelProfile, settings
from app.db.repository import CantinaRepository
from app.engine.workspace_gm import (
    build_workspace_gm_context,
    build_workspace_gm_tool_definitions,
)
from app.routers import workspace_gm as workspace_gm_router
from app.schemas.character import (
    BaselinePsyche,
    CharacterWizardDraft,
    ItemInstance,
    MemoryShard,
    VoiceAnchor,
)
from app.schemas.llm_tools import LlmToolCall, LlmToolCompletionResult
from app.schemas.persona import PersonaCreatePayload
from app.schemas.world import LocationNodeDraft, WorldGlobalRules, WorldLoreNodeDraft
from app.schemas.workspace_gm import WorkspaceGmActiveContext, WorkspaceGmMentionRef
from tests.factories import seed_user, seed_world


def _make_repo(tmp_path: Path) -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / "proposals_router.db"), media_dir=str(media_dir))
    repo.init_db()
    return repo


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_name = "message"
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_line += line.split(":", 1)[1].strip()
        if data_line:
            events.append((ev_name, json.loads(data_line)))
    return events


def _seed_env(tmp_path: Path) -> tuple[CantinaRepository, Any, Any, Any, Any, Any, Any, Any]:
    repo = _make_repo(tmp_path)
    user = seed_user(repo, username="author_one", role="user", user_id="u_author_1")
    other = seed_user(repo, username="author_two", role="user", user_id="u_author_2")
    prov = repo.providers.create(
        name="Mock Ollama",
        type="ollama",
        scope="system",
        owner_id=None,
        color="cyan",
        is_enabled=True,
        base_url="http://127.0.0.1:11434/v1",
        bearer_token=None,
        network_restricted=False,
    )
    repo.providers.record_probe(prov.id, models=None, error_code=None, probed_at="2026-12-09T10:00:00Z")
    world = seed_world(
        repo,
        owner_id=user.id,
        name="Kestrel Station",
        locations=[
            LocationNodeDraft(
                key="dock",
                name="Docking Ring",
                summary="Zero-g cargo bay.",
                description="Mag-boots clank across scarred plating.",
                environmental_tags=["airlock"],
                starting_message="Dock alarms hum gently.",
                is_starting_location=True,
                is_hub=True,
            )
        ],
        global_rules=WorldGlobalRules(
            genre="Hard Sci-Fi",
            tone="Tense",
            setting_overview="An aging orbital depot.",
        ),
        lore_nodes=[
            WorldLoreNodeDraft(
                title="Plasma Torch",
                category="artifact",
                content="Compact cutter.",
                entity_tags=["tool", "torch"],
            )
        ],
    )
    char = repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Kael",
            tagline="Deck engineer",
            core_persona="Methodical under pressure.",
            equipped=[ItemInstance(id="it_suit", name="EVA Suit", note="Patched knees")],
            voice_anchors=[VoiceAnchor(context="Alert", snippet="\"Check the seals.\"")],
            baseline_psyche=BaselinePsyche(
                mood_label="Focused",
                valence=0.1,
                arousal=0.4,
                core_drive="Keep the ring pressurized.",
                core_fear="Hull failure.",
                default_want="Inspect seal rings.",
                default_plan="Run diagnostics.",
            ),
            memory_shards=[MemoryShard(title="Hull Breach", content="Sealed deck 4.", keywords=["hull"])],
        ),
        world_id=world.id,
        owner_id=user.id,
    )
    persona = repo.create_persona(
        PersonaCreatePayload(name="Commander", tagline="Station chief", age="42", age_is_secret=True),
        owner_id=user.id,
    )
    eff = SimpleNamespace(
        actor=ModelProfile(provider_id=prov.id, model="qwen2.5:14b", max_tokens=1024, context_size=12288),
        clerk=ModelProfile(provider_id=prov.id, model="qwen2.5:14b"),
        chapter_actor_profile=None,
        clerk_mirrors_actor=False,
        working_memory_turns=12,
        min_working_memory_turns=4,
        lod_summary_chunks=6,
        lod_importance_bonus=2,
        zone2_budget_share_pct=45,
        recall_budget_prose_tokens=450,
        recall_budget_cognition_tokens=450,
        max_scene_flags=10,
        chapter_max_tokens=4096,
        chapter_context_size=None,
        chapter_temperature=0.7,
        gm_model_role="primary",
        gm_temperature=0.5,
        gm_max_tokens=1024,
        gm_tools_enabled=True,
    )
    return repo, user, other, prov, world, char, persona, eff


def test_context_serializes_item_voice_shard_ids_and_7_tools(tmp_path: Path) -> None:
    repo, user, _other, _prov, world, char, persona, eff = _seed_env(tmp_path)
    tools = build_workspace_gm_tool_definitions(is_admin=False)
    names = {t.name for t in tools}
    assert len(tools) == 7
    assert {"propose_asset_changes", "propose_note_change", "propose_config_changes"} <= names

    prep = build_workspace_gm_context(
        repo,
        user=user,
        eff=eff,
        app_settings=workspace_gm_router.settings,
        user_message="Review Kael and Kestrel Station.",
        active_context=WorkspaceGmActiveContext(kind="character", id=char.id, label=char.name),
        mentions=[WorkspaceGmMentionRef(kind="world", id=world.id, label=world.name)],
        context_size=12288,
        gm_max_tokens=1024,
        gm_tools_enabled=True,
    )
    sys_msg = prep.messages[0]["content"]
    assert "it_suit" in sys_msg
    assert "va_0" in sys_msg
    shard_tid = char.memory_shards[0].id or "shard_idx_0"
    assert shard_tid in sys_msg
    assert world.name in sys_msg


def test_sse_proposal_staging_dedupe_apply_cow_dismiss_and_negative_leak(
    tmp_path: Path, monkeypatch
) -> None:
    repo, user, other, _prov, world, char, persona, eff = _seed_env(tmp_path)
    # Create campaign using char so /apply triggers CoW fork!
    repo.create_campaign(
        name="Orbital Shift",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=user.id,
    )
    note1 = repo.create_user_note(owner_id=user.id, title="Shift Log", content="Initial", tags=["ops"])
    note2 = repo.create_user_note(owner_id=user.id, title="Airlock List", content="Check valves", tags=["ops"])

    monkeypatch.setattr(workspace_gm_router, "get_repo", lambda: repo)
    monkeypatch.setattr(workspace_gm_router, "resolve_effective_models", lambda _uid: eff)
    monkeypatch.setattr(workspace_gm_router, "get_effective_agent_dispatch_mode", lambda _uid: "sequential")
    monkeypatch.setattr(workspace_gm_router, "get_effective_persona_disclosure_mode", lambda _uid: "llm_intent")
    monkeypatch.setattr(settings, "db_path", repo.db_path)

    client = TestClient(main_module.app)
    main_module.app.dependency_overrides[get_current_user] = lambda: user

    try:
        # 1. Stage 4 tool calls in one turn: duplicate char proposal dropped, 4th unique dropped at cap=3
        calls_seen_max: list[int | None] = []
        round_idx = 0

        async def _fake_tools(*_args, **kwargs):
            nonlocal round_idx
            calls_seen_max.append(kwargs.get("max_tokens"))
            round_idx += 1
            if round_idx == 1:
                return LlmToolCompletionResult(
                    content="",
                    tool_calls=[
                        LlmToolCall(
                            id="c1",
                            name="propose_asset_changes",
                            arguments={
                                "kind": "character",
                                "id_or_name": char.id,
                                "summary": "Polish Kael tagline and persona",
                                "patches": [
                                    {"field": "tagline", "op": "set", "value": "Senior deck engineer", "rationale": "Reflect seniority"},
                                    {"field": "core_persona", "op": "set", "value": "Steady and dry-humored under crisis.", "rationale": "Stronger voice"},
                                ],
                            },
                        ),
                        LlmToolCall(
                            id="c2_dup",
                            name="propose_asset_changes",
                            arguments={
                                "kind": "character",
                                "id_or_name": char.id,
                                "summary": "Duplicate character call",
                                "patches": [
                                    {"field": "age", "op": "set", "value": "38", "rationale": "Dup"},
                                ],
                            },
                        ),
                        LlmToolCall(
                            id="c3_note1",
                            name="propose_note_change",
                            arguments={
                                "mode": "update",
                                "note_id_or_title": note1.id,
                                "summary": "Update Shift Log",
                                "content": "Checked main thruster.",
                            },
                        ),
                        LlmToolCall(
                            id="c4_persona",
                            name="propose_asset_changes",
                            arguments={
                                "kind": "persona",
                                "id_or_name": persona.id,
                                "summary": "Update Commander tagline",
                                "patches": [
                                    {"field": "tagline", "op": "set", "value": "Veteran station chief", "rationale": "Richer title"},
                                ],
                            },
                        ),
                        LlmToolCall(
                            id="c5_over_cap",
                            name="propose_note_change",
                            arguments={
                                "mode": "update",
                                "note_id_or_title": note2.id,
                                "summary": "Should exceed cap",
                                "content": "Ignored over cap.",
                            },
                        ),
                    ],
                )
            return LlmToolCompletionResult(content="", tool_calls=[])

        monkeypatch.setattr(workspace_gm_router.llm_client, "complete_with_tools", _fake_tools)

        res_chat = client.post("/api/workspace/gm/chat", json={"message": "Stage proposals for my assets."})
        assert res_chat.status_code == 200
        assert calls_seen_max[0] == 2048
        events = _parse_sse(res_chat.text)
        prop_events = [v for k, v in events if k == "proposal"]
        assert len(prop_events) == 3  # 1 char + 1 note1 + 1 persona (dup + 4th dropped)
        done_ev = next(v for k, v in events if k == "done")
        asst_msg = done_ev["assistant_message"]
        assert len(asst_msg["proposals"]) == 3
        assert "Staged 3 change proposal(s)" in asst_msg["content"]

        char_prop = next(p for p in asst_msg["proposals"] if p["target_kind"] == "character")
        note_prop = next(p for p in asst_msg["proposals"] if p["target_kind"] == "note")
        persona_prop = next(p for p in asst_msg["proposals"] if p["target_kind"] == "persona")
        assert char_prop["will_fork_cow"] is True

        # 2. Apply partial selection + inline edit on Character (CoW fork)
        first_chg = char_prop["changes"][0]["change_id"]
        res_apply = client.post(
            f"/api/workspace/gm/proposals/{asst_msg['id']}/{char_prop['proposal_id']}/apply",
            json={
                "selected_change_ids": [first_chg],
                "edited_values": {first_chg: "Chief orbital engineer"},
            },
        )
        assert res_apply.status_code == 200
        apply_body = res_apply.json()
        assert apply_body["forked"] is True
        assert apply_body["target_id"] != char.id
        assert apply_body["proposal"]["status"] == "partially_applied"
        assert apply_body["updated_asset"]["tagline"] == "Chief orbital engineer"
        assert apply_body["updated_asset"]["core_persona"] == "Methodical under pressure."

        # Double-apply rejected with HTTP 409
        res_double = client.post(
            f"/api/workspace/gm/proposals/{asst_msg['id']}/{char_prop['proposal_id']}/apply",
            json={"selected_change_ids": [first_chg], "edited_values": {}},
        )
        assert res_double.status_code == 409

        # 3. Dismiss Persona proposal cleanly, then verify double-dismiss returns 409
        res_dismiss = client.post(
            f"/api/workspace/gm/proposals/{asst_msg['id']}/{persona_prop['proposal_id']}/dismiss"
        )
        assert res_dismiss.status_code == 200
        assert res_dismiss.json()["proposal"]["status"] == "dismissed"
        res_dismiss2 = client.post(
            f"/api/workspace/gm/proposals/{asst_msg['id']}/{persona_prop['proposal_id']}/dismiss"
        )
        assert res_dismiss2.status_code == 409

        # 4. Cross-user access denied with 404 (not leaking existence)
        main_module.app.dependency_overrides[get_current_user] = lambda: other
        res_other = client.post(
            f"/api/workspace/gm/proposals/{asst_msg['id']}/{note_prop['proposal_id']}/dismiss"
        )
        assert res_other.status_code == 404
        main_module.app.dependency_overrides[get_current_user] = lambda: user

        # 5. External edit triggers HTTP 409 optimistic concurrency conflict on Note
        repo.update_user_note(note1.id, user.id, content="Edited externally")
        res_stale = client.post(
            f"/api/workspace/gm/proposals/{asst_msg['id']}/{note_prop['proposal_id']}/apply",
            json={
                "selected_change_ids": [note_prop["changes"][0]["change_id"]],
                "edited_values": {},
            },
        )
        assert res_stale.status_code == 409

        # 6. Negative raw-exception leak test on unexpected apply failure
        def _boom_note_apply(*_args, **_kwargs):
            raise RuntimeError("INTERNAL_SQL_SECRET_KEY_LEAK")

        monkeypatch.setattr(workspace_gm_router, "apply_note_proposal", _boom_note_apply)
        res_leak = client.post(
            f"/api/workspace/gm/proposals/{asst_msg['id']}/{note_prop['proposal_id']}/apply",
            json={
                "selected_change_ids": [note_prop["changes"][0]["change_id"]],
                "edited_values": {},
            },
        )
        assert res_leak.status_code == 500
        assert res_leak.json()["detail"] == "Failed to apply selected changes. Please review and try again."
        assert "INTERNAL_SQL_SECRET_KEY_LEAK" not in res_leak.text
    finally:
        main_module.app.dependency_overrides.clear()
