"""Tests for Prompt Governance, Sparse Storage, m0001 Migration, and Admin System Prompts."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db.migrations.registry import MigrationContext
from app.db.migrations.versions.m0001_prompt_governance_and_system_prompts import (
    MIGRATION as M0001,
)
from app.db.repository import CantinaRepository
from app.prompts import (
    ALL_PROMPT_KEYS,
    FACTORY_DEFAULT_PROMPTS,
    PRESET_FACTORY_DEFAULT_PROMPTS,
    PRESET_PROMPTS_METADATA,
    PRESET_PROMPT_KEYS,
    PROMPT_KEY_ACTOR_ZONE1,
    PROMPT_KEY_CHARACTER_COGNITION,
    PROMPT_KEY_CLERK_INVENTORY,
    PROMPT_KEY_CLERK_MEMORY_COMPACTION,
    PROMPT_KEY_CLERK_POST_TURN,
    PROMPT_KEY_CLERK_SUMMARY,
    PROMPT_KEY_MOVEMENT_PLAN_SUGGEST,
    PROMPT_KEY_PROP_SPAWN,
    PROMPT_KEY_ROUTINE_EXTRACTOR,
    PROMPT_KEY_WIZARD_CHARACTER,
    PROMPT_KEY_WIZARD_CHARACTER_PASS1,
    PROMPT_KEY_WIZARD_CHARACTER_PASS2,
    PROMPT_KEY_WIZARD_CHARACTER_PASS3,
    PROMPT_KEY_WIZARD_WORLD,
    PROMPTS_METADATA,
    SYSTEM_PROMPTS_METADATA,
    SYSTEM_PROMPT_KEYS,
)
from types import SimpleNamespace
from app.schemas.character import (
    BaselinePsyche,
    CharacterWizardDraft,
    CharacterWizardSeed,
    MemoryShard,
)
from app.schemas.world import LocationEdge, LocationNode
from tests.factories import seed_character, seed_world


def test_authoritative_prompt_partition_and_expected_variables() -> None:
    """Verify exact 15 preset + 15 system = 30 prompt partition with unique keys."""
    assert len(PRESET_PROMPT_KEYS) == 15
    assert len(SYSTEM_PROMPT_KEYS) == 15
    assert len(ALL_PROMPT_KEYS) == 30
    assert set(PRESET_PROMPT_KEYS).isdisjoint(set(SYSTEM_PROMPT_KEYS))
    assert set(FACTORY_DEFAULT_PROMPTS.keys()) == set(ALL_PROMPT_KEYS)
    assert len(PRESET_PROMPTS_METADATA) == 15
    assert len(SYSTEM_PROMPTS_METADATA) == 15
    assert len(PROMPTS_METADATA) == 30
    assert {m["key"] for m in PRESET_PROMPTS_METADATA} == set(PRESET_PROMPT_KEYS)
    assert {m["key"] for m in SYSTEM_PROMPTS_METADATA} == set(SYSTEM_PROMPT_KEYS)

    for meta in PROMPTS_METADATA:
        tpl = FACTORY_DEFAULT_PROMPTS[meta["key"]]
        for tag in meta["required_tags"]:
            assert tag in tpl, f"Default for {meta['key']} missing required tag {tag}"

    # Verify newly surfaced dynamic {mode_instruction} placeholders exist in defaults
    for key in (PROMPT_KEY_MOVEMENT_PLAN_SUGGEST, PROMPT_KEY_ROUTINE_EXTRACTOR):
        assert re.search(r"\{mode_instruction\}", FACTORY_DEFAULT_PROMPTS[key])
    assert "{character_name}" in FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_CLERK_MEMORY_COMPACTION]


def test_m0001_compacts_custom_presets_and_is_idempotent(tmp_path: Path) -> None:
    """Verify m0001 creates system_prompt_overrides and strips system keys & unchanged defaults."""
    db_path = tmp_path / "m0001.db"
    repo = CantinaRepository(str(db_path))
    repo.init_db()
    user = repo.create_user(username="miguser", user_id="u_mig")

    # Inject a legacy full-snapshot custom preset with system keys + unchanged defaults + 1 real edit
    legacy_payload = {
        **FACTORY_DEFAULT_PROMPTS,
        PROMPT_KEY_ACTOR_ZONE1: "Custom Noir Actor <cognition></cognition>",
        PROMPT_KEY_CLERK_POST_TURN: "Legacy system prompt edit that should be stripped",
    }
    conn = repo._connect()
    try:
        conn.execute(
            """
            INSERT INTO prompt_presets (id, owner_id, name, description, is_builtin, prompts_json, created_at, updated_at)
            VALUES ('preset_legacy', ?, 'Legacy Full', '', 0, ?, '2026-01-01', '2026-01-01')
            """,
            (user.id, json.dumps(legacy_payload)),
        )
        conn.commit()
        ctx = MigrationContext(conn=conn, media_dir=tmp_path)
        M0001.up(ctx)
        conn.commit()

        row = conn.execute(
            "SELECT prompts_json FROM prompt_presets WHERE id = 'preset_legacy'"
        ).fetchone()
        compacted = json.loads(row["prompts_json"])
        assert compacted == {
            PROMPT_KEY_ACTOR_ZONE1: "Custom Noir Actor <cognition></cognition>"
        }

        # Re-running is a clean idempotent no-op
        M0001.up(ctx)
        conn.commit()
        row2 = conn.execute(
            "SELECT prompts_json FROM prompt_presets WHERE id = 'preset_legacy'"
        ).fetchone()
        assert json.loads(row2["prompts_json"]) == compacted
    finally:
        conn.close()


def test_sparse_preset_storage_and_builtin_reset_guard(tmp_path: Path) -> None:
    """Verify sparse persistence, pruning defaults on update, and built-in reset rejection."""
    repo = CantinaRepository(str(tmp_path / "sparse.db"))
    repo.init_db()
    user = repo.create_user(username="sparseuser", user_id="u_sparse")

    created = repo.create_prompt_preset(
        owner_id=user.id,
        name="Sparse Test",
        prompts={
            PROMPT_KEY_ACTOR_ZONE1: "Custom Actor <cognition></cognition>",
            PROMPT_KEY_CLERK_SUMMARY: PRESET_FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_CLERK_SUMMARY],
        },
    )
    assert created.overridden_keys == [PROMPT_KEY_ACTOR_ZONE1]

    conn = repo._connect()
    try:
        raw = json.loads(
            conn.execute(
                "SELECT prompts_json FROM prompt_presets WHERE id = ?", (created.id,)
            ).fetchone()["prompts_json"]
        )
        assert raw == {PROMPT_KEY_ACTOR_ZONE1: "Custom Actor <cognition></cognition>"}
    finally:
        conn.close()

    # Updating back to factory default prunes key from prompts_json
    pruned = repo.update_prompt_preset(
        created.id,
        prompts={PROMPT_KEY_ACTOR_ZONE1: PRESET_FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_ACTOR_ZONE1]},
        user_id=user.id,
    )
    assert pruned.overridden_keys == []

    # Built-in presets cannot be reset
    with pytest.raises(ValueError, match="Built-in presets cannot be reset"):
        repo.reset_prompt_preset("builtin-novelistic")


def test_policy_toggles_persistence_and_enforcement(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify PUT /api/settings persists 3 toggles and enforces write + runtime policy."""
    client, repo, _ = api_env
    admin_h, _admin_id, _ = api_user_factory("adm", role="admin")
    user_h, user_id, _ = api_user_factory("player1", role="user")

    # Snapshot settings we mutate so global singleton stays clean
    monkeypatch.setattr(settings, "allow_user_prompt_storytelling", True)
    monkeypatch.setattr(settings, "allow_user_prompt_cognition", False)
    monkeypatch.setattr(settings, "allow_user_prompt_wizards", False)

    # 1. Admin saves policy toggles via PUT /api/settings (tests apply_settings copy)
    cur_settings = client.get("/api/settings", headers=admin_h).json()
    cur_settings["allow_user_prompt_storytelling"] = True
    cur_settings["allow_user_prompt_cognition"] = False
    cur_settings["allow_user_prompt_wizards"] = False
    put_res = client.put("/api/settings", json=cur_settings, headers=admin_h)
    assert put_res.status_code == 200
    assert put_res.json()["allow_user_prompt_storytelling"] is True
    assert put_res.json()["allow_user_prompt_cognition"] is False
    assert put_res.json()["allow_user_prompt_wizards"] is False

    # 2. Non-admin cloning builtin-novelistic preserves all 3 storytelling overrides
    clone_res = client.post(
        "/api/prompts/presets",
        json={"name": "User Novel Clone", "base_preset_id": "builtin-novelistic"},
        headers=user_h,
    )
    assert clone_res.status_code == 200
    cloned = clone_res.json()
    assert PROMPT_KEY_ACTOR_ZONE1 in cloned["overridden_keys"]
    assert PROMPT_KEY_CLERK_SUMMARY in cloned["overridden_keys"]

    # 3. Non-admin cannot write Cognition, Wizard, or System keys
    for forbidden_key in (PROMPT_KEY_CHARACTER_COGNITION, PROMPT_KEY_WIZARD_WORLD):
        res = client.put(
            f"/api/prompts/presets/{cloned['id']}",
            json={"prompts": {forbidden_key: "Blocked edit"}},
            headers=user_h,
        )
        assert res.status_code == 403

    sys_key_res = client.put(
        f"/api/prompts/presets/{cloned['id']}",
        json={"prompts": {PROMPT_KEY_CLERK_POST_TURN: "System key"}},
        headers=user_h,
    )
    assert sys_key_res.status_code == 400

    # 4. Admin can still edit all categories on their own custom preset
    adm_preset = client.post(
        "/api/prompts/presets",
        json={
            "name": "Admin All Cats",
            "prompts": {
                PROMPT_KEY_CHARACTER_COGNITION: "Admin cognition",
                PROMPT_KEY_WIZARD_WORLD: "Admin world <WorldWizardDraft>",
            },
        },
        headers=admin_h,
    )
    assert adm_preset.status_code == 200

    # 5. Built-in reset returns 400 via API
    assert (
        client.post("/api/prompts/presets/builtin-default/reset", headers=user_h).status_code
        == 400
    )

    # 6. Runtime filtering & inactive_keys when admin disables storytelling after user customized it
    client.put("/api/prompts/active", json={"preset_id": cloned["id"]}, headers=user_h)
    eff_before = repo.resolve_effective_prompts(user_id=user_id)
    assert eff_before[PROMPT_KEY_ACTOR_ZONE1] == cloned["prompts"][PROMPT_KEY_ACTOR_ZONE1]

    cur_settings2 = client.get("/api/settings", headers=admin_h).json()
    cur_settings2["allow_user_prompt_storytelling"] = False
    assert client.put("/api/settings", json=cur_settings2, headers=admin_h).status_code == 200

    # Runtime silently falls back to Factory Default for disallowed custom override
    eff_after = repo.resolve_effective_prompts(user_id=user_id)
    assert eff_after[PROMPT_KEY_ACTOR_ZONE1] == FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_ACTOR_ZONE1]

    # GET /api/prompts/defaults exposes inactive_keys & can_manage_custom_presets=False
    defaults_user = client.get("/api/prompts/defaults", headers=user_h).json()
    assert defaults_user["edit_permissions"]["can_manage_custom_presets"] is False
    user_preset_view = next(p for p in defaults_user["presets"] if p["id"] == cloned["id"])
    assert PROMPT_KEY_ACTOR_ZONE1 in user_preset_view["inactive_keys"]

    # Built-in presets still apply even when all 3 toggles are OFF
    client.put("/api/prompts/active", json={"preset_id": "builtin-novelistic"}, headers=user_h)
    eff_builtin = repo.resolve_effective_prompts(user_id=user_id)
    assert eff_builtin[PROMPT_KEY_ACTOR_ZONE1] != FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_ACTOR_ZONE1]

    # Non-admin cannot create custom preset when all 3 toggles are OFF, but CAN reset/delete own preset
    assert (
        client.post("/api/prompts/presets", json={"name": "Blocked"}, headers=user_h).status_code
        == 403
    )
    reset_own = client.post(f"/api/prompts/presets/{cloned['id']}/reset", headers=user_h)
    assert reset_own.status_code == 200
    assert reset_own.json()["overridden_keys"] == []


def test_admin_system_prompts_crud_and_resolution(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    """Verify admin-only System Prompts API, sparse upsert/prune, and server-wide resolution."""
    client, repo, _ = api_env
    admin_h, _admin_id, _ = api_user_factory("sysadm", role="admin")
    user_h, user_id, _ = api_user_factory("normuser", role="user")

    # Non-admins receive 403 on all system prompt endpoints
    assert client.get("/api/admin/system-prompts", headers=user_h).status_code == 403
    assert (
        client.put(
            f"/api/admin/system-prompts/{PROMPT_KEY_PROP_SPAWN}",
            json={"template": "hack"},
            headers=user_h,
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/admin/system-prompts/{PROMPT_KEY_PROP_SPAWN}", headers=user_h
        ).status_code
        == 403
    )
    assert client.post("/api/admin/system-prompts/reset-all", headers=user_h).status_code == 403

    # Unknown key -> 404, blank template -> 400
    assert (
        client.put(
            "/api/admin/system-prompts/nonexistent_key",
            json={"template": "x"},
            headers=admin_h,
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/api/admin/system-prompts/{PROMPT_KEY_PROP_SPAWN}",
            json={"template": "   "},
            headers=admin_h,
        ).status_code
        == 400
    )

    # Admin updates prop_spawn_system -> applies to standard user resolution
    upd = client.put(
        f"/api/admin/system-prompts/{PROMPT_KEY_PROP_SPAWN}",
        json={"template": "Custom Quartermaster Override"},
        headers=admin_h,
    )
    assert upd.status_code == 200
    body = upd.json()
    assert PROMPT_KEY_PROP_SPAWN in body["overrides"]
    assert body["effective"][PROMPT_KEY_PROP_SPAWN] == "Custom Quartermaster Override"
    assert repo.resolve_effective_prompts(user_id=user_id)[PROMPT_KEY_PROP_SPAWN] == "Custom Quartermaster Override"

    # Saving factory default prunes sparse override
    prune = client.put(
        f"/api/admin/system-prompts/{PROMPT_KEY_PROP_SPAWN}",
        json={"template": FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_PROP_SPAWN]},
        headers=admin_h,
    )
    assert prune.status_code == 200
    assert PROMPT_KEY_PROP_SPAWN not in prune.json()["overrides"]

    # Add two overrides, delete one, reset-all clears remainder
    client.put(
        f"/api/admin/system-prompts/{PROMPT_KEY_PROP_SPAWN}",
        json={"template": "Override A"},
        headers=admin_h,
    )
    client.put(
        f"/api/admin/system-prompts/{PROMPT_KEY_ROUTINE_EXTRACTOR}",
        json={"template": "Override B {mode_instruction}"},
        headers=admin_h,
    )
    del_res = client.delete(
        f"/api/admin/system-prompts/{PROMPT_KEY_PROP_SPAWN}", headers=admin_h
    )
    assert del_res.status_code == 200
    assert PROMPT_KEY_PROP_SPAWN not in del_res.json()["overrides"]
    assert PROMPT_KEY_ROUTINE_EXTRACTOR in del_res.json()["overrides"]

    reset_all = client.post("/api/admin/system-prompts/reset-all", headers=admin_h)
    assert reset_all.status_code == 200
    assert reset_all.json()["overrides"] == {}


@pytest.mark.asyncio
async def test_newly_surfaced_engine_prompts_and_wizard_override_gating(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify newly surfaced engine prompts honor overrides and 3-pass wizard stays unshadowed."""
    from app.engine.clerk.memories import compact_character_memories
    from app.engine.prop_spawn import CritAutoSpawnPropLLMOutput, generate_crit_auto_spawn_prop
    from app.engine.routine_extractor import (
        ExtractedMovementPlanLLMOutput,
        extract_party_routine_from_turn,
        suggest_unit_movement_plan,
    )
    from app.wizards.char_gen import draft_pipeline

    repo = CantinaRepository(str(tmp_path / "wiring.db"))
    repo.init_db()
    user = repo.create_user(username="wireuser", user_id="u_wire")
    world = seed_world(repo, owner_id=user.id)
    char = seed_character(repo, owner_id=user.id, world_id=world.id)

    captured_systems: list[str] = []

    class _FakeLLM:
        async def complete_structured(self, messages, schema_cls, **_kwargs):
            captured_systems.append(messages[0]["content"])
            if schema_cls is CritAutoSpawnPropLLMOutput:
                return CritAutoSpawnPropLLMOutput(
                    name="Brass Keyring Tag",
                    tier="clue",
                    note="Stamped 4B",
                )
            if schema_cls is ExtractedMovementPlanLLMOutput:
                return ExtractedMovementPlanLLMOutput(
                    has_routine=False,
                    mode="manual",
                    rationale="No route",
                )
            return schema_cls(
                title="Shared Memory",
                content="They remembered the oath. They kept watch.",
                keywords=["oath"],
                emotional_weight=0.8,
            )

    monkeypatch.setattr("app.engine.prop_spawn.llm_client", _FakeLLM())
    monkeypatch.setattr("app.engine.clerk.memories.llm_client", _FakeLLM())

    # 1. Prop spawn honors custom template
    loc = world.locations[0]
    turn = SimpleNamespace(user_message="Search", raw_prose="You search.")
    await generate_crit_auto_spawn_prop(
        active_location=loc,
        world=world,
        recent_turns=[turn],  # type: ignore[list-item]
        prompt_template="CUSTOM PROP QUARTERMASTER",
    )
    assert captured_systems[-1] == "CUSTOM PROP QUARTERMASTER"

    # 2. Memory compaction renders custom template with {character_name}
    shards = [
        MemoryShard(id="m1", title="A", content="One", keywords=["k"]),
        MemoryShard(id="m2", title="B", content="Two", keywords=["k"]),
    ]
    await compact_character_memories(
        shards,
        char,
        prompt_template="CUSTOM COMPACT FOR {character_name}",
    )
    assert captured_systems[-1] == f"CUSTOM COMPACT FOR {char.name}"

    # 3. Routine extractor & movement plan suggest render {mode_instruction}
    fake_routine_llm = _FakeLLM()
    loc2 = LocationNode(id="loc_b", name="Alley", summary="Dark alley", description="Dark alley")
    edge = LocationEdge(
        id="e1",
        world_id=world.id,
        from_location_id=loc.id,
        to_location_id=loc2.id,
        direction_label="North",
        distance_meters=50,
    )
    await suggest_unit_movement_plan(
        unit_kind="character",
        unit_name=char.name,
        character_summaries=[char.name],
        allowed_locations=[loc, loc2],
        edges=[edge],
        world_timestamp="Day 1 10:00",
        llm_client_override=fake_routine_llm,
        prompt_template="CUSTOM SUGGEST: {mode_instruction}",
    )
    assert captured_systems[-1].startswith("CUSTOM SUGGEST: Produce a realistic")

    await extract_party_routine_from_turn(
        party_name="Watch",
        member_names=[char.name],
        party_location_id=loc.id,
        shared_goal="Patrol",
        user_message="They leave",
        turn_prose="They walk rounds.",
        allowed_locations=[loc, loc2],
        edges=[edge],
        world_timestamp="Day 1 10:00",
        llm_client_override=fake_routine_llm,
        prompt_template="CUSTOM ROUTINE: {mode_instruction}",
    )
    assert "CUSTOM ROUTINE:" in captured_systems[-1]
    assert "{mode_instruction}" not in captured_systems[-1]

    # 4. Character wizard 3-pass templates vs legacy monolithic override gating
    pass_systems: list[str] = []

    class _FakeWizardLLM:
        async def complete_structured(self, messages, schema_cls, **_kwargs):
            pass_systems.append(messages[0]["content"])
            name = schema_cls.__name__
            if name == "CharacterWizardPass1LLMOutput":
                return schema_cls(name="Vera")
            if name == "CharacterWizardPass2LLMOutput":
                return schema_cls(core_persona="Sharp and steady.")
            if name == "CharacterWizardPass3LLMOutput":
                return schema_cls(initial_message="*Vera adjusts her coat.* \"Speak.\"")
            return schema_cls(
                name="LegacyVera",
                tagline="Scout",
                core_persona="Legacy.",
                baseline_psyche=BaselinePsyche(
                    core_drive="Survive",
                    core_fear="Capture",
                    default_want="Intel",
                    default_plan="- Watch",
                ),
            )

    monkeypatch.setattr(draft_pipeline, "llm_client", _FakeWizardLLM())
    seed = CharacterWizardSeed(name="Vera", archetype="Scout", role_in_story="Ally")

    # Without monolithic override -> resolve_character_wizard_prompt_kwargs keeps prompt_template=None so 3-pass runs
    assert repo.has_system_prompt_override(PROMPT_KEY_WIZARD_CHARACTER) is False
    kwargs_no_legacy = draft_pipeline.resolve_character_wizard_prompt_kwargs(repo, user.id)
    assert kwargs_no_legacy["prompt_template"] is None
    assert kwargs_no_legacy["pass1_prompt_template"] == FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_WIZARD_CHARACTER_PASS1]
    assert kwargs_no_legacy["pass2_prompt_template"] == FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_WIZARD_CHARACTER_PASS2]
    assert kwargs_no_legacy["pass3_prompt_template"] == FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_WIZARD_CHARACTER_PASS3]

    # Saving exact factory default for wizard_character_system prunes override and stays on 3-pass
    repo.upsert_system_prompt_override(
        PROMPT_KEY_WIZARD_CHARACTER,
        FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_WIZARD_CHARACTER],
    )
    assert repo.has_system_prompt_override(PROMPT_KEY_WIZARD_CHARACTER) is False
    kwargs_pruned_legacy = draft_pipeline.resolve_character_wizard_prompt_kwargs(repo, user.id)
    assert kwargs_pruned_legacy["prompt_template"] is None

    draft = await draft_pipeline.generate_character_draft(
        seed,
        world=world,
        prompt_template=kwargs_pruned_legacy["prompt_template"],
        pass1_prompt_template="PASS1 CUSTOM",
        pass2_prompt_template="PASS2 CUSTOM",
        pass3_prompt_template="PASS3 CUSTOM",
    )
    assert isinstance(draft, CharacterWizardDraft)
    assert pass_systems == ["PASS1 CUSTOM", "PASS2 CUSTOM", "PASS3 CUSTOM"]

    # With explicit wizard_character_system override -> resolve_character_wizard_prompt_kwargs routes to monolithic legacy fallback
    repo.upsert_system_prompt_override(PROMPT_KEY_WIZARD_CHARACTER, "LEGACY OVERRIDE")
    assert repo.has_system_prompt_override(PROMPT_KEY_WIZARD_CHARACTER) is True
    kwargs_with_legacy = draft_pipeline.resolve_character_wizard_prompt_kwargs(repo, user.id)
    assert kwargs_with_legacy["prompt_template"] == "LEGACY OVERRIDE"
    pass_systems.clear()
    await draft_pipeline.generate_character_draft(
        seed,
        world=world,
        **kwargs_with_legacy,
    )
    assert pass_systems == ["LEGACY OVERRIDE"]


def test_phase5_optional_prompt_kwargs_signature_guard() -> None:
    """Verify narrow monkeypatched phase5_runner functions do not receive unsupported kwargs."""
    from app.routers.campaign_routes.turn_exec.phase5_dispatch import (
        _attach_optional_prompt_kwargs,
    )

    def _narrow_runner(*, repo):
        return None

    def _wide_runner(
        *,
        improvise_location_prompt_template=None,
        memory_compaction_prompt_template=None,
        routine_extractor_prompt_template=None,
        appointment_extractor_prompt_template=None,
    ):
        return None

    prompts = {
        "clerk_improvise_location_system": "IMP",
        "clerk_memory_compaction_system": "MEM",
        "routine_extractor_system": "ROU",
        "appointment_extractor_system": "APP",
    }
    kw_narrow: dict[str, Any] = {}
    _attach_optional_prompt_kwargs(_narrow_runner, kw_narrow, prompts)
    assert kw_narrow == {}

    kw_wide: dict[str, Any] = {}
    _attach_optional_prompt_kwargs(_wide_runner, kw_wide, prompts)
    assert kw_wide == {
        "improvise_location_prompt_template": "IMP",
        "memory_compaction_prompt_template": "MEM",
        "routine_extractor_prompt_template": "ROU",
        "appointment_extractor_prompt_template": "APP",
    }


def test_clone_filtering_preset_inspection_and_fail_closed_resolution(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cover clone stripping for built-in & custom presets, GET preset inactive_keys, 404 DELETE, enabled toggles, and unknown user fail-closed resolution."""
    client, repo, _ = api_env
    admin_h, _admin_id, _ = api_user_factory("adm2", role="admin")
    user_h, user_id, _ = api_user_factory("usr2", role="user")

    monkeypatch.setattr(settings, "allow_user_prompt_storytelling", True)
    monkeypatch.setattr(settings, "allow_user_prompt_cognition", False)
    monkeypatch.setattr(settings, "allow_user_prompt_wizards", False)

    # 1. DELETE /api/admin/system-prompts/unknown -> 404
    assert (
        client.delete("/api/admin/system-prompts/unknown_prompt_key", headers=admin_h).status_code
        == 404
    )

    # 2. Admin enables Cognition + Wizards, disables Storytelling -> non-admin cloning custom OR built-in strips storytelling
    adm_custom = client.post(
        "/api/prompts/presets",
        json={
            "name": "Mixed Source",
            "prompts": {
                PROMPT_KEY_ACTOR_ZONE1: "Story Override <cognition></cognition>",
                PROMPT_KEY_CHARACTER_COGNITION: "Cog Override",
            },
        },
        headers=admin_h,
    ).json()

    cur_s = client.get("/api/settings", headers=admin_h).json()
    cur_s["allow_user_prompt_storytelling"] = False
    cur_s["allow_user_prompt_cognition"] = True
    cur_s["allow_user_prompt_wizards"] = True
    assert client.put("/api/settings", json=cur_s, headers=admin_h).status_code == 200

    # Non-admin clones builtin-novelistic (which has storytelling overrides) -> storytelling stripped!
    cloned_builtin = client.post(
        "/api/prompts/presets",
        json={"name": "User Clone Of Builtin", "base_preset_id": "builtin-novelistic"},
        headers=user_h,
    )
    assert cloned_builtin.status_code == 200
    assert cloned_builtin.json()["overridden_keys"] == []
    assert cloned_builtin.json()["inactive_keys"] == []

    # Non-admin can write Cognition & Wizard overrides now that toggles are enabled, and they resolve at runtime
    upd_user = client.put(
        f"/api/prompts/presets/{cloned_builtin.json()['id']}",
        json={
            "prompts": {
                PROMPT_KEY_CHARACTER_COGNITION: "User Allowed Cog",
                PROMPT_KEY_WIZARD_WORLD: "User Allowed World <WorldWizardDraft>",
            }
        },
        headers=user_h,
    )
    assert upd_user.status_code == 200
    assert set(upd_user.json()["overridden_keys"]) == {
        PROMPT_KEY_CHARACTER_COGNITION,
        PROMPT_KEY_WIZARD_WORLD,
    }
    client.put(
        "/api/prompts/active",
        json={"preset_id": cloned_builtin.json()["id"]},
        headers=user_h,
    )
    resolved_user = repo.resolve_effective_prompts(user_id=user_id)
    assert resolved_user[PROMPT_KEY_CHARACTER_COGNITION] == "User Allowed Cog"
    assert resolved_user[PROMPT_KEY_WIZARD_WORLD] == "User Allowed World <WorldWizardDraft>"

    # Re-disable Cognition & Wizards and re-enable Storytelling, then verify GET /api/prompts/presets & /{id} report inactive_keys
    cur_s["allow_user_prompt_storytelling"] = True
    cur_s["allow_user_prompt_cognition"] = False
    cur_s["allow_user_prompt_wizards"] = False
    assert client.put("/api/settings", json=cur_s, headers=admin_h).status_code == 200

    list_res = client.get("/api/prompts/presets", headers=user_h)
    assert list_res.status_code == 200
    listed_item = next(p for p in list_res.json() if p["id"] == cloned_builtin.json()["id"])
    assert set(listed_item["inactive_keys"]) == {
        PROMPT_KEY_CHARACTER_COGNITION,
        PROMPT_KEY_WIZARD_WORLD,
    }

    get_res = client.get(f"/api/prompts/presets/{cloned_builtin.json()['id']}", headers=user_h)
    assert get_res.status_code == 200
    assert set(get_res.json()["inactive_keys"]) == {
        PROMPT_KEY_CHARACTER_COGNITION,
        PROMPT_KEY_WIZARD_WORLD,
    }

    # Non-admin cloning a custom preset with disabled categories strips those categories cleanly
    cur_s["allow_user_prompt_storytelling"] = False
    cur_s["allow_user_prompt_cognition"] = True
    assert client.put("/api/settings", json=cur_s, headers=admin_h).status_code == 200
    # Make adm_custom owned by user_id? No, user cannot clone another user's custom preset; test user's own preset instead:
    client.put("/api/settings", json={**cur_s, "allow_user_prompt_storytelling": True, "allow_user_prompt_cognition": True}, headers=admin_h)
    user_mixed = client.post(
        "/api/prompts/presets",
        json={
            "name": "User Mixed",
            "prompts": {
                PROMPT_KEY_ACTOR_ZONE1: "Story A <cognition></cognition>",
                PROMPT_KEY_CHARACTER_COGNITION: "Cog A",
            },
        },
        headers=user_h,
    ).json()
    client.put("/api/settings", json={**cur_s, "allow_user_prompt_storytelling": False, "allow_user_prompt_cognition": True}, headers=admin_h)
    cloned_custom = client.post(
        "/api/prompts/presets",
        json={"name": "Filtered Custom Clone", "base_preset_id": user_mixed["id"]},
        headers=user_h,
    )
    assert cloned_custom.status_code == 200
    assert cloned_custom.json()["overridden_keys"] == [PROMPT_KEY_CHARACTER_COGNITION]
    assert adm_custom["id"]  # silence unused warning

    # Unknown user_id must fail-closed to non-admin permissions in _resolve_is_admin
    assert repo._resolve_is_admin("nonexistent_user_id", None) is False
    assert repo._resolve_is_admin(None, None) is True


@pytest.mark.asyncio
async def test_clerk_prepare_context_fallback_and_narrow_routine_extractor_guard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify prepare_clerk_context loads system prompt overrides and narrow extract_fn avoids TypeError."""
    from app.engine.clerk import stage4_movement_gossip
    from app.engine.clerk.context import ClerkTurnContext
    from app.engine.clerk.stage0_dispatch import prepare_clerk_context
    from app.schemas.party import PartyEventDelta, PartyRecord
    from tests.factories import seed_minimal_scenario

    repo = CantinaRepository(str(tmp_path / "clerk_fallback.db"))
    repo.init_db()
    bundle = seed_minimal_scenario(repo)
    loc_a, loc_b, _loc_c = bundle.locations
    char = bundle.character
    char2 = seed_character(repo, name="Patrol Mate", owner_id=bundle.user.id, world_id=bundle.world.id)

    repo.upsert_system_prompt_override(PROMPT_KEY_CLERK_MEMORY_COMPACTION, "SYS COMPACT OVERRIDE")
    repo.upsert_system_prompt_override(PROMPT_KEY_ROUTINE_EXTRACTOR, "SYS ROUTINE OVERRIDE")
    repo.upsert_system_prompt_override(PROMPT_KEY_CLERK_INVENTORY, "SYS INVENTORY OVERRIDE")

    from app.routers.campaign_routes.turn_exec.phase5_dispatch import _attach_optional_prompt_kwargs

    def _stub_phase5(*, inventory_prompt_template: str | None = None, **_kw: Any) -> None:
        return None

    attached: dict[str, Any] = {"world_id": bundle.world.id}
    _attach_optional_prompt_kwargs(
        _stub_phase5,
        attached,
        {PROMPT_KEY_CLERK_INVENTORY: "ATTACHED INV"},
    )
    assert attached["inventory_prompt_template"] == "ATTACHED INV"

    turns = repo.list_campaign_turn_nodes(bundle.campaign.id)
    assert turns
    turn = turns[-1]

    ctx = ClerkTurnContext(
        repo=repo,
        campaign_id=bundle.campaign.id,
        world_id=bundle.world.id,
        character=char,
        completed_turn=turn,
        active_location=loc_a,
        neighbors=[],
        present_characters=[char, char2],
        all_participants=[char, char2],
    )
    await prepare_clerk_context(ctx)
    assert ctx.memory_compaction_prompt_template == "SYS COMPACT OVERRIDE"
    assert ctx.routine_extractor_prompt_template == "SYS ROUTINE OVERRIDE"
    assert ctx.inventory_prompt_template == "SYS INVENTORY OVERRIDE"

    # Narrow monkeypatched extract_fn (no prompt_template param or **kwargs) must not raise TypeError
    called: list[str] = []

    async def _narrow_extract_fn(
        party_name: str,
        member_names: list[str],
        party_location_id: str,
        shared_goal: str,
        user_message: str,
        turn_prose: str,
        allowed_locations: list[Any],
        edges: list[Any],
        world_timestamp: str,
        clerk_profile: Any = None,
    ) -> SimpleNamespace:
        called.append(party_name)
        return SimpleNamespace(has_routine=False)

    monkeypatch.setattr(stage4_movement_gossip, "resolve_routine_extractor_fn", lambda: _narrow_extract_fn)
    party = PartyRecord(
        id="p1",
        name="Watch",
        member_ids=[char.id, char2.id],
        location_id=loc_a.id,
        shared_goal="Patrol",
    )
    ctx.world_rec = bundle.world
    ctx.auto_extract_enabled = True
    ctx.new_location_id = loc_a.id
    ctx.new_timestamp = "2094-11-14 23:20"
    ctx.char_name_map = {char.id: char.name, char2.id: char2.name}
    ctx.party_event_delta = PartyEventDelta(formed_party_ids=[party.id])
    ctx.updated_world_snapshot = turn.world_snapshot.model_copy(
        update={
            "active_location_id": loc_a.id,
            "visited_location_ids": [loc_a.id, loc_b.id],
            "revealed_edge_ids": [e.id for e in bundle.world.edges],
            "parties": [party],
        }
    )
    await stage4_movement_gossip._extract_auto_routines_for_new_parties(ctx, [])
    assert called == ["Watch"]
