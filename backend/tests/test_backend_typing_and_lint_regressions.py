"""Regression tests for Phase 2C: pyright narrowing fixes, schema parity, and lint upgrades."""

from __future__ import annotations

import hashlib
import socket

import pytest

from app.engine.movement.advancement import _DirectTickState, _finalize_direct_plan
from app.providers.effective_routing import _warning_code_from_unavailable
from app.providers.samplers import normalize_prose_samplers
from app.schemas.character.items_and_markup import deterministic_item_id, normalize_item_key
from app.schemas.party import AppointmentEntry, MovementPlan
from app.schemas.persona import PersonaLoreEntry, deterministic_persona_item_id, normalize_persona_item_key
from app.schemas.turn.post_turn_deltas import CharacterAgentDelta, InventoryArbitrationResult
from app.schemas.turn.post_turn_world import (
    ImprovisedLinkSpec,
    ImprovisedLocationSpec,
    LocationDisambiguationResult,
    MajorEventSpec,
    WorldPostTurnDelta,
)
from app.schemas.turn.pre_turn import (
    _PRE_TURN_LLM_REQUIRED_KEYS,
    CharacterWhisper,
    MentionTargetScope,
    PreTurnLLMOutput,
    PreTurnWithRoutingLLMOutput,
    PropClaim,
)
from app.schemas.world.drafts import LocationEdgeDraft
from app.schemas.world.entities import LocationProp, parse_ghost_coords_json
from app.security import url_policy


def test_constrained_json_schema_required_parity() -> None:
    """Extracted json_schema helpers preserve exact required-property contracts across all 11 models."""
    for model_cls in (
        InventoryArbitrationResult,
        PropClaim,
        ImprovisedLocationSpec,
        MajorEventSpec,
        WorldPostTurnDelta,
        LocationDisambiguationResult,
        LocationEdgeDraft,
    ):
        schema = model_cls.model_json_schema()
        assert schema["required"] == list(schema["properties"].keys())

    agent_schema = CharacterAgentDelta.model_json_schema()
    assert agent_schema["required"] == [
        k
        for k in agent_schema["properties"]
        if k not in ("valence_delta", "arousal_delta", "remote_comms_recap")
    ]

    link_schema = ImprovisedLinkSpec.model_json_schema()
    assert link_schema["required"] == [
        k for k in link_schema["properties"] if k != "clamped_from_meters"
    ]

    pre_schema = PreTurnLLMOutput.model_json_schema()
    assert pre_schema["required"] == [
        k for k in _PRE_TURN_LLM_REQUIRED_KEYS if k in pre_schema["properties"]
    ]

    pre_route_schema = PreTurnWithRoutingLLMOutput.model_json_schema()
    assert pre_route_schema["required"] == [
        k
        for k in (*_PRE_TURN_LLM_REQUIRED_KEYS, "routing_scores")
        if k in pre_route_schema["properties"]
    ]


def test_deterministic_sha1_ids_unchanged_with_usedforsecurity_false() -> None:
    """S324 usedforsecurity=False preserves byte-for-byte deterministic item and persona IDs."""
    item_norm = normalize_item_key("Plasma Pistol")
    expected_item = (
        f"item_{hashlib.sha1(item_norm.encode('utf-8'), usedforsecurity=False).hexdigest()[:10]}"
    )
    assert deterministic_item_id("Plasma Pistol") == expected_item

    persona_norm = normalize_persona_item_key("Station ID Card")
    expected_persona = (
        f"item_{hashlib.sha1(persona_norm.encode('utf-8'), usedforsecurity=False).hexdigest()[:10]}"
    )
    assert deterministic_persona_item_id("Station ID Card") == expected_persona

    lore = PersonaLoreEntry.model_validate({"title": "Station Charter", "content": "Rule 1"})
    expected_lore = (
        f"lore_{hashlib.sha1(b'station charter', usedforsecurity=False).hexdigest()[:10]}"
    )
    assert lore.id == expected_lore


def test_mention_target_scope_strenum_compatibility() -> None:
    """UP042 StrEnum migration preserves enum equality, string behavior, and Pydantic round-trip."""
    assert MentionTargetScope.LOCAL == "local"
    assert str(MentionTargetScope.LOCAL) == "local"
    assert MentionTargetScope.REMOTE.value == "remote"

    whisper = CharacterWhisper.model_validate(
        {
            "character_id": "char_1",
            "character_name": "Nyx",
            "target_scope": "remote",
        }
    )
    assert whisper.target_scope is MentionTargetScope.REMOTE
    assert whisper.model_dump()["target_scope"] == "remote"


def test_effective_routing_warning_code_collapses_not_visible() -> None:
    """not_visible maps to not_found (anti-enumeration) while other UnavailableCodes pass through."""
    assert _warning_code_from_unavailable("not_visible") == "not_found"
    for code in ("not_found", "disabled", "byop_disabled", "browser_storage_disabled", "no_token"):
        assert _warning_code_from_unavailable(code) == code


def test_schema_and_sampler_edge_case_guards() -> None:
    """Verify narrowed coordinate, prop flags, and sampler normalization guards."""
    coords = parse_ghost_coords_json(
        {
            "loc_valid": {"x": 12.5, "y": -4},
            "loc_none": {"x": None, "y": 5},
            "loc_bool": {"x": True, "y": 1},
            "loc_empty": {},
        }
    )
    assert set(coords.keys()) == {"loc_valid"}
    assert coords["loc_valid"].x == 12.5
    assert coords["loc_valid"].y == -4.0

    prop = LocationProp.model_validate({"name": " Brass Key ", "flags": None})
    assert prop.name == "Brass Key"
    assert prop.flags == []

    assert normalize_prose_samplers({"preset": "default"}) is None
    assert normalize_prose_samplers({"preset": "custom"}) is None
    balanced = normalize_prose_samplers({"preset": "balanced"})
    assert balanced is not None
    assert balanced.preset == "balanced"


@pytest.mark.asyncio
async def test_url_policy_resolve_skips_non_string_sockaddr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """url_policy._resolve ignores non-string sockaddr entries and strips IPv6 zone suffixes."""
    url_policy._DNS_CACHE.clear()

    class _FakeLoop:
        async def getaddrinfo(self, *_args: object, **_kwargs: object):
            return [
                (socket.AF_UNSPEC, socket.SOCK_STREAM, 0, "", (123, b"raw")),
                (socket.AF_INET6, socket.SOCK_STREAM, 0, "", ("fe80::1%eth0", 443, 0, 0)),
                (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 443)),
            ]

    monkeypatch.setattr(url_policy.asyncio, "get_running_loop", lambda: _FakeLoop())
    resolved = await url_policy._resolve("example.test")
    assert resolved == ["93.184.216.34", "fe80::1"]


def test_finalize_direct_plan_handles_routine_handoff_none() -> None:
    """_finalize_direct_plan cleanly returns a tuple typed for optional MovementPlan."""
    state = _DirectTickState(
        unit_kind="solo",
        unit_id="char_1",
        unit_name="Nyx",
        party_id=None,
        character_id="char_1",
        targets=["loc_a"],
        route_stops=[],
        eff_loop=False,
        loc="loc_a",
        initial_loc="loc_a",
        status="arrived",
        status_reason=None,
        target_index=0,
        waypoints=["loc_a"],
        leg_elapsed=0.0,
        dwell_remaining=0.0,
        in_transit=False,
        remaining=0.0,
        completed_route=False,
    )
    plan = MovementPlan(mode="manual", target_location_ids=["loc_a"], waypoints=["loc_a"])
    loc, next_plan, events = _finalize_direct_plan(
        state=state,
        plan=plan,
        edges=[],
        valid_location_ids={"loc_a"},
        location_names={"loc_a": "Dock"},
        elapsed_minutes=5.0,
        new_player_location_id="loc_b",
        prev_world_timestamp="2026-01-01 10:00",
        new_world_timestamp="2026-01-01 10:05",
    )
    assert loc == "loc_a"
    assert next_plan is not None
    assert events == []

    # Completed route with only an expired appointment hands back None (lines 530-531)
    handoff_state = _DirectTickState(
        unit_kind="solo",
        unit_id="char_1",
        unit_name="Nyx",
        party_id=None,
        character_id="char_1",
        targets=["loc_a"],
        route_stops=[],
        eff_loop=False,
        loc="loc_a",
        initial_loc="loc_a",
        status="arrived",
        status_reason=None,
        target_index=0,
        waypoints=["loc_a"],
        leg_elapsed=0.0,
        dwell_remaining=0.0,
        in_transit=False,
        remaining=0.0,
        completed_route=True,
    )
    expired_plan = MovementPlan(
        mode="manual",
        target_location_ids=["loc_a"],
        waypoints=["loc_a"],
        appointments=[
            AppointmentEntry(
                id="appt_expired",
                scheduled_arrival_at="2026-01-01 08:00",
                location_id="loc_b",
                grace_minutes=15,
                linger_minutes=15,
            )
        ],
    )
    h_loc, h_plan, _h_events = _finalize_direct_plan(
        state=handoff_state,
        plan=expired_plan,
        edges=[],
        valid_location_ids={"loc_a", "loc_b"},
        location_names={"loc_a": "Dock", "loc_b": "Market"},
        elapsed_minutes=5.0,
        new_player_location_id="loc_b",
        prev_world_timestamp="2026-01-01 10:00",
        new_world_timestamp="2026-01-01 10:05",
    )
    assert h_loc == "loc_a"
    assert h_plan is None
