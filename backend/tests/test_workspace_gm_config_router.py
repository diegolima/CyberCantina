"""Router, SSE staging, REST apply/RBAC/CAS, and negative leak tests for Phase 3 Workspace GM config proposals."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app import main as main_module
from app.auth import get_current_user
from app.config import AppSettings, ModelProfile, ModelRoutingConfig, settings as global_settings
from app.db.repository import CantinaRepository
from app.engine.workspace_gm import build_workspace_gm_tool_definitions
from app.routers import workspace_gm as workspace_gm_router
from app.schemas.llm_tools import LlmToolCall, LlmToolCompletionResult
from app.schemas.provider import ProviderProbeResponse
from tests.factories import seed_user


def _make_repo(tmp_path: Path) -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / "cfg_router.db"), media_dir=str(media_dir))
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


def _restore_settings(snapshot: AppSettings) -> None:
    for fname in AppSettings.model_fields:
        if fname not in ("db_path", "media_dir"):
            setattr(global_settings, fname, getattr(snapshot, fname))


def test_tool_schema_omits_admin_sections_for_standard_user() -> None:
    user_tools = {t.name: t for t in build_workspace_gm_tool_definitions(is_admin=False)}
    admin_tools = {t.name: t for t in build_workspace_gm_tool_definitions(is_admin=True)}

    assert len(user_tools) == 8
    assert len(admin_tools) == 8
    assert "propose_world_cast_create" in user_tools

    user_enum = user_tools["propose_config_changes"].parameters["properties"]["section"]["enum"]
    admin_enum = admin_tools["propose_config_changes"].parameters["properties"]["section"]["enum"]

    assert set(user_enum) == {"profile_preferences", "user_model_settings"}
    assert "global_models" in admin_enum
    assert "chloromancer_settings" in admin_enum
    assert "global_models" not in user_enum


def test_sse_config_proposals_apply_role_demotion_conflict_and_leak_hygiene(
    tmp_path: Path, monkeypatch: Any
) -> None:
    snapshot = global_settings.model_copy(deep=True)
    try:
        repo = _make_repo(tmp_path)
        player = seed_user(repo, username="cfg_user", role="user", user_id="u_cfg_user")
        admin = seed_user(repo, username="cfg_admin", role="admin", user_id="u_cfg_admin")
        prov = repo.providers.create(
            name="Cfg Ollama",
            type="ollama",
            scope="system",
            owner_id=None,
            color="cyan",
            is_enabled=True,
            base_url="http://127.0.0.1:11434/v1",
            bearer_token=None,
            network_restricted=False,
        )
        repo.providers.record_probe(
            prov.id, models=None, error_code=None, probed_at="2026-12-09T12:00:00Z"
        )
        global_settings.settings_revision = 0
        global_settings.gm_tools_enabled = True
        global_settings.gm_model_role = "primary"
        global_settings.actor_profile = ModelProfile(provider_id=prov.id, model="llama3.1:8b")
        global_settings.clerk_profile = ModelProfile(provider_id=prov.id, model="llama3.1:8b")
        global_settings.model_routing = ModelRoutingConfig()

        monkeypatch.setattr(global_settings, "db_path", repo.db.db_path)
        monkeypatch.setattr(
            "app.engine.workspace_gm.config_proposal_admin.persist_settings",
            lambda _cfg: None,
        )
        monkeypatch.setattr("app.routers.workspace_gm.get_repo", lambda: repo)
        monkeypatch.setattr("app.dependencies.get_repo", lambda: repo)

        async def _healthy_probe(*_args: Any, **_kwargs: Any) -> ProviderProbeResponse:
            return ProviderProbeResponse(
                reachable=True,
                protocol="ollama_native",
                probed_at="2026-12-09T12:00:00Z",
            )

        monkeypatch.setattr("app.engine.workspace_gm.availability.probe_service.probe", _healthy_probe)
        monkeypatch.setattr("app.engine.workspace_gm.availability.probe_service.user_limiter.check", lambda _key: None)

        active_user = admin

        class _FakeLlm:
            def __init__(self) -> None:
                self.round = 0

            async def complete_with_tools(self, _messages: Any, _tools: Any, **_kw: Any) -> LlmToolCompletionResult:
                self.round += 1
                if self.round == 1:
                    if active_user.role == "admin":
                        return LlmToolCompletionResult(
                            content="",
                            tool_calls=[
                                LlmToolCall(
                                    id="tc_gm",
                                    name="propose_config_changes",
                                    arguments={
                                        "section": "gm_settings",
                                        "summary": "Switch Neuromancer role to clerk.",
                                        "patches": [
                                            {
                                                "field": "gm_model_role",
                                                "op": "set",
                                                "value": "clerk",
                                                "rationale": "Faster responses",
                                            }
                                        ],
                                    },
                                ),
                                LlmToolCall(
                                    id="tc_mod",
                                    name="propose_config_changes",
                                    arguments={
                                        "section": "global_models",
                                        "summary": "Switch actor model to qwen2.5:14b.",
                                        "patches": [
                                            {
                                                "field": "actor_profile.provider_model",
                                                "op": "set",
                                                "value": {
                                                    "provider_id": prov.id,
                                                    "model": "qwen2.5:14b",
                                                },
                                                "rationale": "Higher prose quality",
                                            }
                                        ],
                                    },
                                ),
                            ],
                        )
                    return LlmToolCompletionResult(
                        content="",
                        tool_calls=[
                            LlmToolCall(
                                id="tc_pref",
                                name="propose_config_changes",
                                arguments={
                                    "section": "profile_preferences",
                                    "summary": "Set GM temperature to 0.35.",
                                    "patches": [
                                        {
                                            "field": "gm_temperature",
                                            "op": "set",
                                            "value": 0.35,
                                            "rationale": "More deterministic",
                                        }
                                    ],
                                },
                            )
                        ],
                    )
                return LlmToolCompletionResult(content="Staged configuration proposals.", tool_calls=[])

            async def stream_chat(self, *_args: Any, **_kwargs: Any):
                if False:
                    yield ""

        fake_llm = _FakeLlm()
        monkeypatch.setattr(workspace_gm_router, "llm_client", fake_llm)
        main_module.app.dependency_overrides[get_current_user] = lambda: active_user
        client = TestClient(main_module.app)

        try:
            # 1) Admin stages two config proposals over SSE
            resp = client.post(
                "/api/workspace/gm/chat",
                json={"message": "Switch GM to clerk and Actor to qwen2.5:14b"},
            )
            assert resp.status_code == 200
            events = _parse_sse(resp.text)
            prop_events = [d for ev, d in events if ev == "proposal"]
            done_data = next(d for ev, d in events if ev == "done")
            msg_id = done_data["assistant_message"]["id"]
            assert len(prop_events) == 2
            gm_prop = next(p for p in prop_events if p["target_id"] == "gm_settings")
            mod_prop = next(p for p in prop_events if p["target_id"] == "global_models")

            # 2) Admin applies global_models coupled {provider_id, model} -> settings_revision 0 -> 1
            apply_mod = client.post(
                f"/api/workspace/gm/proposals/{msg_id}/{mod_prop['proposal_id']}/apply",
                json={"selected_change_ids": [mod_prop["changes"][0]["change_id"]], "edited_values": {}},
            )
            assert apply_mod.status_code == 200
            assert global_settings.actor_profile.model == "qwen2.5:14b"
            assert global_settings.settings_revision == 1

            # 3) Applying gm_prop (base_version=0) fails 409 because settings_revision moved 0 -> 1
            stale_gm = client.post(
                f"/api/workspace/gm/proposals/{msg_id}/{gm_prop['proposal_id']}/apply",
                json={"selected_change_ids": [gm_prop["changes"][0]["change_id"]], "edited_values": {}},
            )
            assert stale_gm.status_code == 409

            # 4) Mid-flight role demotion on pending gm_prop -> HTTP 403
            demoted_admin = admin.model_copy(update={"role": "user"})
            active_user = demoted_admin
            demoted_resp = client.post(
                f"/api/workspace/gm/proposals/{msg_id}/{gm_prop['proposal_id']}/apply",
                json={"selected_change_ids": [gm_prop["changes"][0]["change_id"]], "edited_values": {}},
            )
            assert demoted_resp.status_code == 403
            assert "Administrator privileges" in demoted_resp.json()["detail"]

            # 5) Standard user stages and applies profile_preferences
            active_user = player
            fake_llm.round = 0
            u_resp = client.post(
                "/api/workspace/gm/chat",
                json={"message": "Set my gm temperature to 0.35"},
            )
            assert u_resp.status_code == 200
            u_events = _parse_sse(u_resp.text)
            u_done = next(d for ev, d in u_events if ev == "done")
            u_prop = u_done["assistant_message"]["proposals"][0]
            u_msg_id = u_done["assistant_message"]["id"]

            u_apply = client.post(
                f"/api/workspace/gm/proposals/{u_msg_id}/{u_prop['proposal_id']}/apply",
                json={"selected_change_ids": [u_prop["changes"][0]["change_id"]], "edited_values": {}},
            )
            assert u_apply.status_code == 200
            saved_user = repo.get_user_model_settings(player.id)
            assert saved_user is not None
            assert saved_user.gm_temperature == 0.35

            # 5b) Tampered out-of-range edited_values rejected cleanly with HTTP 400
            fake_llm.round = 0
            bad_resp = client.post(
                "/api/workspace/gm/chat",
                json={"message": "Set gm temperature for tamper check"},
            )
            bad_done = next(d for ev, d in _parse_sse(bad_resp.text) if ev == "done")
            bad_prop = bad_done["assistant_message"]["proposals"][0]
            bad_msg_id = bad_done["assistant_message"]["id"]
            tamper_apply = client.post(
                f"/api/workspace/gm/proposals/{bad_msg_id}/{bad_prop['proposal_id']}/apply",
                json={
                    "selected_change_ids": [bad_prop["changes"][0]["change_id"]],
                    "edited_values": {bad_prop["changes"][0]["change_id"]: 9.9},
                },
            )
            assert tamper_apply.status_code == 400

            # 6) Negative raw-exception leak test on /apply
            fake_llm.round = 0
            u_resp2 = client.post(
                "/api/workspace/gm/chat",
                json={"message": "Set gm temperature again"},
            )
            u_done2 = next(d for ev, d in _parse_sse(u_resp2.text) if ev == "done")
            u_prop2 = u_done2["assistant_message"]["proposals"][0]
            u_msg2 = u_done2["assistant_message"]["id"]

            def _boom(*_args: Any, **_kwargs: Any) -> Any:
                raise RuntimeError("SECRET_INTERNAL_TRACE_MARKER_XYZ")

            monkeypatch.setattr(workspace_gm_router, "apply_config_proposal", _boom)
            leak_resp = client.post(
                f"/api/workspace/gm/proposals/{u_msg2}/{u_prop2['proposal_id']}/apply",
                json={"selected_change_ids": [u_prop2["changes"][0]["change_id"]], "edited_values": {}},
            )
            assert leak_resp.status_code == 500
            assert leak_resp.json()["detail"] == "Failed to apply selected changes. Please review and try again."
            assert "SECRET_INTERNAL_TRACE_MARKER_XYZ" not in leak_resp.text
        finally:
            main_module.app.dependency_overrides.clear()
    finally:
        _restore_settings(snapshot)
