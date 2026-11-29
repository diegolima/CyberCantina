"""Batch 4 Audit Regression Tests — CC-20 (ceilings, vector index, single SSE delta)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import ModelProfile
from app.db.repository import CantinaRepository
from app.engine.context.lore_scope import (
    DEFAULT_OPENAI_COMPAT_SAFETY_CEILING,
    resolve_actor_context_ceiling,
)
from app.main import _execute_turn_stream_events
from app.providers.endpoint import ResolvedEndpoint
from app.providers.probe import probe_service
from app.schemas.provider import ProviderModelInfo
from app.schemas.turn import CampaignStateBundle, CampaignTurnDelta, TurnSubmitRequest
from tests.factories import seed_minimal_scenario


def test_cc20_openai_compat_safety_ceiling_65536() -> None:
    """Unprobed OpenAI-compat providers return (65536, reserved_out) rather than (None, 0) or legacy 12288."""
    assert DEFAULT_OPENAI_COMPAT_SAFETY_CEILING == 65_536

    for ptype in ("openai_compat", "openrouter", "nanogpt", "aihorde"):
        profile = ModelProfile(
            provider_id=f"prov_{ptype}",
            model="unprobed/custom-model",
            context_size=12288,
            max_tokens=2048,
            resolved=ResolvedEndpoint(
                provider_id=f"prov_{ptype}",
                type=ptype,
                root_url="https://example.com/v1",
            ),
        )
        assert resolve_actor_context_ceiling(profile) == (65_536, 2048)

    # Probed context length still overrides the safety ceiling
    probe_service._cache[("prov_probed", 1)] = (
        9999999999.0,
        SimpleNamespace(
            models=[ProviderModelInfo(name="deepseek/chat", context_length=131_072)]
        ),
    )
    try:
        probed = ModelProfile(
            provider_id="prov_probed",
            model="deepseek/chat",
            context_size=12288,
            max_tokens=1536,
            resolved=ResolvedEndpoint(
                provider_id="prov_probed",
                type="openai_compat",
                root_url="https://example.com/v1",
            ),
        )
        assert resolve_actor_context_ceiling(probed) == (131_072, 1536)
    finally:
        probe_service.invalidate("prov_probed")


def test_cc20_vector_entries_campaign_source_index_fresh_and_migrated(tmp_path: Path) -> None:
    """idx_vector_entries_campaign_source exists on fresh DBs and is created idempotently on legacy DBs."""
    fresh_db = tmp_path / "fresh.sqlite"
    CantinaRepository(db_path=str(fresh_db)).init_db()
    with sqlite3.connect(fresh_db) as conn:
        idx_row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_vector_entries_campaign_source'"
        ).fetchone()
    assert idx_row is not None

    # Simulate legacy DB with vector_entries missing the new index
    legacy_db = tmp_path / "legacy.sqlite"
    CantinaRepository(db_path=str(legacy_db)).init_db()
    with sqlite3.connect(legacy_db) as conn:
        conn.execute("DROP INDEX IF EXISTS idx_vector_entries_campaign_source")
        conn.commit()
    CantinaRepository(db_path=str(legacy_db)).init_db()
    with sqlite3.connect(legacy_db) as conn:
        migrated_idx = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_vector_entries_campaign_source'"
        ).fetchone()
    assert migrated_idx is not None


@pytest.mark.asyncio
async def test_cc20_single_phase5_complete_slim_delta_and_sync_full_bundle(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    """Stream emits phase5_complete once with slim state_delta (no phase4_* duplicates), while sync POST returns full bundle."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("cc20_user", role="admin")
    client.headers.update(headers)
    scenario = seed_minimal_scenario(repo, owner_id=user_id, character_name="Vesper")
    camp_id = scenario.campaign.id

    events: list[dict] = []
    async for packet in _execute_turn_stream_events(
        campaign_id=camp_id,
        req=TurnSubmitRequest(user_message="", narrative_mode="advance", duration_minutes=15),
    ):
        events.append(packet)

    event_names = [e["event"] for e in events]
    assert event_names.count("phase5_complete") == 1
    assert "phase4_complete" not in event_names

    p5_complete = next(e for e in events if e["event"] == "phase5_complete")["data"]
    assert "turn" in p5_complete
    assert "state_delta" in p5_complete
    assert "state_bundle" not in p5_complete
    delta_payload = p5_complete["state_delta"]
    assert "active_branch_turns" not in delta_payload
    assert "all_turn_nodes" not in delta_payload

    parsed_delta = CampaignTurnDelta.model_validate(delta_payload)
    full_bundle = repo.get_campaign_state_bundle(camp_id, owner_id=user_id)
    assert parsed_delta.turn.id == full_bundle.active_branch_turns[-1].id
    assert parsed_delta.current_world_snapshot == full_bundle.current_world_snapshot
    assert parsed_delta.current_character_state == full_bundle.current_character_state
    assert parsed_delta.active_location.id == full_bundle.active_location.id
    assert parsed_delta.present_character_ids == full_bundle.present_character_ids

    # Sync REST endpoint still returns full CampaignStateBundle with turn arrays
    sync_resp = client.post(
        f"/api/campaigns/{camp_id}/turns",
        json={"user_message": "", "narrative_mode": "advance", "duration_minutes": 10},
    )
    assert sync_resp.status_code == 200
    sync_bundle = CampaignStateBundle.model_validate(sync_resp.json())
    assert len(sync_bundle.active_branch_turns) >= 3
    assert len(sync_bundle.all_turn_nodes) >= 3
