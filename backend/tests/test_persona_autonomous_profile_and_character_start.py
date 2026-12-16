"""Tests for Increment #2: Persona autonomous profile & direct Cast Character campaign start."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from app.db.repository import CantinaRepository
from app.schemas.character import BaselinePsyche, WorldCastCreatePayload
from app.schemas.import_export import ImportCommitRequest
from app.schemas.party import StartingNpcPartySpec
from app.schemas.persona import (
    PersonaAutonomousProfile,
    PersonaCreatePayload,
    PersonaUpdatePayload,
    has_minimum_autonomous_profile,
)
from app.schemas.world import (
    LocationEdgeDraft,
    LocationNodeDraft,
    WorldGlobalRules,
    WorldWizardDraft,
)
from app.services.import_export_service import (
    _inspect_zcc_archive,
    build_campaign_zcc_export_to_file,
    build_zcc_export,
    commit_staged_import,
)
from tests.factories import seed_character, seed_user


def _sample_autonomous_profile() -> PersonaAutonomousProfile:
    return PersonaAutonomousProfile(
        baseline_psyche=BaselinePsyche(
            mood_label="Focused",
            valence=0.1,
            arousal=0.5,
            core_drive="Uncover who wiped Sector 4.",
            core_fear="Betraying her old crew again.",
            default_want="Check the harbor manifest quietly.",
            default_plan="Blend in near the cargo crane.",
        ),
        core_persona="Pragmatic, sharp-eyed fixer <think>cot leak</think> Age < 30.",
        communication_style=["Clipped <b>radio</b> phrasing", "Dry humor"],
        personality_traits=["Observant", "Guard-up"],
        moral_code=["Never leave a client stranded"],
        quirks_flaws=["Taps a copper coin when lying"],
    )


def test_m0015_migration_upgrades_legacy_personas_table(tmp_path: Path) -> None:
    """m0015 idempotently adds autonomous_profile_json to legacy DBs without losing rows."""
    db_file = tmp_path / "legacy_personas.db"
    repo = CantinaRepository(str(db_file), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    persona = repo.create_persona(
        PersonaCreatePayload(name="Kael", persona_bio="Courier"),
        owner_id=user.id,
    )

    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute("ALTER TABLE personas DROP COLUMN autonomous_profile_json")
        conn.execute(
            "DELETE FROM schema_migrations WHERE version = '0015_persona_autonomous_profile'"
        )
        conn.commit()
    finally:
        conn.close()

    repo.init_db()

    conn = sqlite3.connect(str(db_file))
    try:
        new_cols = {row[1] for row in conn.execute("PRAGMA table_info(personas)").fetchall()}
        assert "autonomous_profile_json" in new_cols
        mig_row = conn.execute(
            "SELECT version FROM schema_migrations WHERE version = '0015_persona_autonomous_profile'"
        ).fetchone()
        assert mig_row is not None
    finally:
        conn.close()

    hydrated = repo.get_persona(persona.id, owner_id=user.id)
    assert hydrated is not None
    assert hydrated.name == "Kael"
    assert hydrated.autonomous_profile is None


def test_persona_autonomous_profile_sanitization_crud_and_snapshot_hydration(
    empty_repo: CantinaRepository,
) -> None:
    """Autonomous profile validates, sanitizes, CRUD-persists, and hydrates into campaign snapshots."""
    assert has_minimum_autonomous_profile(None) is False
    incomplete = PersonaAutonomousProfile(
        baseline_psyche=BaselinePsyche(
            core_drive="Survive",
            core_fear="Exposure",
            default_want="Stay hidden",
            default_plan="Wait",
        ),
        core_persona="   ",
        communication_style=["Direct"],
    )
    assert has_minimum_autonomous_profile(incomplete) is False
    no_style = incomplete.model_copy(update={"core_persona": "Stoic operative", "communication_style": []})
    assert has_minimum_autonomous_profile(no_style) is False

    profile = _sample_autonomous_profile()
    assert has_minimum_autonomous_profile(profile) is True
    assert "<think>" not in profile.core_persona
    assert "Age < 30" in profile.core_persona
    assert profile.communication_style == ["Clipped radio phrasing", "Dry humor"]

    user = seed_user(empty_repo)
    created = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Lyra",
            persona_bio="Harbor runner",
            autonomous_profile=profile,
        ),
        owner_id=user.id,
    )
    assert created.autonomous_profile is not None
    assert created.autonomous_profile.core_persona == profile.core_persona

    # Partial update preserves autonomous_profile
    updated_name = empty_repo.update_persona(
        created.id,
        PersonaUpdatePayload(tagline="Ghost Courier"),
        owner_id=user.id,
    )
    assert updated_name.autonomous_profile == created.autonomous_profile

    # Campaign creation preserves autonomous_profile in snapshot & seeds materialized campaign_persona
    world = empty_repo.create_world_from_draft(
        WorldWizardDraft(
            name="Port Glass",
            global_rules=WorldGlobalRules(
                genre_and_tone="noir",
                setting_overview="Foggy port.",
                tech_or_magic_rules="Analog.",
            ),
            locations=[
                LocationNodeDraft(
                    key="dock",
                    name="Dry Dock",
                    summary="Pier",
                    description="Wet timber.",
                    is_starting_location=True,
                ),
            ],
            edges=[],
            lore_nodes=[],
        ),
        owner_id=user.id,
    )
    npc = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Bram")
    camp = empty_repo.create_campaign(
        name="Night Shift",
        world_id=world.id,
        character_id=npc.id,
        persona_id=created.id,
        owner_id=user.id,
    )
    assert camp.persona_snapshot is not None
    assert camp.persona_snapshot.autonomous_profile == created.autonomous_profile
    assert camp.persona_character_id is not None
    mat_char = empty_repo.get_character(camp.persona_character_id, owner_id=user.id)
    assert mat_char.core_persona == profile.core_persona
    assert mat_char.communication_style == profile.communication_style
    assert mat_char.baseline_psyche.core_drive == profile.baseline_psyche.core_drive

    # Explicit null clears autonomous_profile on master persona
    cleared = empty_repo.update_persona(
        created.id,
        PersonaUpdatePayload(autonomous_profile=None),
        owner_id=user.id,
    )
    assert cleared.autonomous_profile is None


def test_direct_cast_character_campaign_start_library_and_bundled(
    empty_repo: CantinaRepository,
) -> None:
    """Starting with persona_id=None and initial_pov_character_id binds cast actor directly."""
    user = seed_user(empty_repo)
    world = empty_repo.create_world_from_draft(
        WorldWizardDraft(
            name="Iron Spires",
            global_rules=WorldGlobalRules(
                genre_and_tone="steampunk",
                setting_overview="Brass towers.",
                tech_or_magic_rules="Clockwork.",
            ),
            locations=[
                LocationNodeDraft(
                    key="hub",
                    name="Foundry Plaza",
                    summary="Central square",
                    description="Steam vents.",
                    is_starting_location=True,
                ),
                LocationNodeDraft(
                    key="roost",
                    name="Observatory Roost",
                    summary="High tower",
                    description="Telescopes.",
                    is_character_starting_location=True,
                ),
                LocationNodeDraft(
                    key="vault",
                    name="Secret Subvault",
                    summary="Locked",
                    description="Hidden pipes.",
                ),
            ],
            edges=[
                LocationEdgeDraft(
                    from_key="hub",
                    to_key="roost",
                    direction_label="Lift",
                    reverse_direction_label="Down",
                    compass_direction="N",
                ),
                LocationEdgeDraft(
                    from_key="roost",
                    to_key="vault",
                    direction_label="Trapdoor",
                    reverse_direction_label="Up",
                    compass_direction="E",
                    is_secret=True,
                ),
            ],
            lore_nodes=[],
        ),
        owner_id=user.id,
    )
    locs = {loc.name: loc for loc in world.locations}
    kira = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Kira")
    nyx = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Nyx")
    bundled = empty_repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Automaton Bell",
            tagline="Brass observatory sentinel",
            core_persona="Tireless clockwork sentinel guarding the observatory.",
            baseline_psyche=BaselinePsyche(
                core_drive="Protect the lenses",
                core_fear="Rust",
                default_want="Monitor the brass barometer",
                default_plan="Calibrate pressure gauges",
            ),
            default_starting_location_id=locs["Observatory Roost"].id,
        ),
        owner_id=user.id,
    )

    # Validation guardrails
    with pytest.raises(ValueError, match="campaign cast"):
        empty_repo.create_campaign(
            name="Bad POV",
            world_id=world.id,
            character_id=kira.id,
            persona_id=None,
            initial_pov_character_id="char_missing",
            owner_id=user.id,
        )
    with pytest.raises(ValueError, match="initial POV actor"):
        empty_repo.create_campaign(
            name="Bad NPC Party",
            world_id=world.id,
            character_id=kira.id,
            character_ids=[kira.id, nyx.id],
            starting_npc_parties=[StartingNpcPartySpec(member_ids=[kira.id, nyx.id])],
            persona_id=None,
            initial_pov_character_id=kira.id,
            owner_id=user.id,
        )

    # 1. Start directly as Library Cast Character at non-hub location with companion in party
    camp = empty_repo.create_campaign(
        name="Kira Solo Lead",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, nyx.id],
        character_locations={
            kira.id: locs["Observatory Roost"].id,
            nyx.id: locs["Observatory Roost"].id,
        },
        start_in_party_character_ids=[nyx.id],
        persona_id=None,
        initial_pov_character_id=kira.id,
        owner_id=user.id,
    )
    assert camp.persona_id is None
    assert camp.persona_character_id is None
    assert camp.persona_snapshot is None
    assert camp.active_pov_actor_id == kira.id

    conn = empty_repo._connect()
    try:
        cp_count = conn.execute(
            "SELECT COUNT(*) FROM characters WHERE origin_campaign_id = ? AND character_scope = 'campaign_persona'",
            (camp.id,),
        ).fetchone()[0]
        assert cp_count == 0
    finally:
        conn.close()

    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    turn0 = bundle.active_branch_turns[0]
    assert turn0.pov_actor_id == kira.id
    assert bundle.active_location.id == locs["Observatory Roost"].id
    assert bundle.current_world_snapshot.active_location_id == locs["Observatory Roost"].id
    assert set(bundle.present_character_ids) == {nyx.id, bundled.id}
    assert kira.id not in turn0.pre_turn.speaker_order
    # Party + NPC CARE relations target kira.id cleanly (no 'user' sentinel)
    assert bundle.current_world_snapshot.parties[0].member_ids == [kira.id, nyx.id]
    assert bundle.current_world_snapshot.parties[0].leader_id == kira.id
    nyx_st = bundle.character_states[nyx.id]
    assert kira.id in nyx_st.relationship_notes and "user" not in nyx_st.relationship_notes
    assert nyx_st.care_state is not None and kira.id in nyx_st.care_state.relations
    # Active POV discovered_state seeded & scoped (Observatory Roost visited, Secret Subvault hidden)
    kira_disc = bundle.character_states[kira.id].discovered_state
    assert locs["Observatory Roost"].id in kira_disc.visited_location_ids
    assert nyx.id in kira_disc.met_character_ids
    assert kira.id not in kira_disc.met_character_ids
    assert locs["Secret Subvault"].id not in kira_disc.visited_location_ids
    assert all(e.to_location_id != locs["Secret Subvault"].id for e in bundle.visible_edges)

    # 2. Start directly as a world-bundled Cast Character (character_id=None)
    camp_bundled = empty_repo.create_campaign(
        name="Bell Lead",
        world_id=world.id,
        character_id=None,
        persona_id=None,
        initial_pov_character_id=bundled.id,
        include_world_cast=True,
        owner_id=user.id,
    )
    assert camp_bundled.persona_id is None
    assert camp_bundled.persona_character_id is None
    assert camp_bundled.active_pov_actor_id == bundled.id
    bundled_bundle = empty_repo.get_campaign_state_bundle(camp_bundled.id, owner_id=user.id)
    assert bundled_bundle.active_branch_turns[0].pov_actor_id == bundled.id
    assert bundled_bundle.active_location.id == locs["Observatory Roost"].id
    assert bundled.id in bundled_bundle.character_states


def test_zcc_round_trip_autonomous_profile_and_character_start_campaign(
    empty_repo: CantinaRepository,
) -> None:
    """Standalone persona & character-start campaign .zcc archives round-trip cleanly."""
    u1 = seed_user(empty_repo, username="zcc_inc2_a")
    u2 = seed_user(empty_repo, username="zcc_inc2_b")
    profile = _sample_autonomous_profile()
    persona = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Soren",
            persona_bio="Archivist",
            autonomous_profile=profile,
        ),
        owner_id=u1.id,
    )

    # 1. Standalone persona export/import round-trips autonomous_profile
    p_bytes = build_zcc_export(
        empty_repo,
        character_ids=[],
        world_ids=[],
        persona_ids=[persona.id],
        owner_id=u1.id,
    )
    p_staged = Path(empty_repo.media_dir) / "staged_p.zcc"
    p_staged.write_bytes(p_bytes)
    p_inspect = _inspect_zcc_archive(
        empty_repo,
        source=p_staged,
        user_id=u2.id,
        staged_token="tok_p",
    )
    asyncio.run(
        commit_staged_import(
            empty_repo,
            ImportCommitRequest(staged_token=p_inspect.staged_token),
            u2.id,
        )
    )
    u2_personas = [p for p in empty_repo.list_personas(owner_id=u2.id) if p.name == "Soren"]
    assert len(u2_personas) == 1
    assert u2_personas[0].autonomous_profile == persona.autonomous_profile

    # 2. Direct Cast Character campaign export/import preserves persona_id=None & remaps active_pov_actor_id
    world = empty_repo.create_world_from_draft(
        WorldWizardDraft(
            name="Glass Market",
            global_rules=WorldGlobalRules(
                genre_and_tone="cyberpunk",
                setting_overview="Market.",
                tech_or_magic_rules="Cyber.",
            ),
            locations=[
                LocationNodeDraft(
                    key="stalls",
                    name="Neon Stalls",
                    summary="Bazaar",
                    description="Crowded.",
                    is_starting_location=True,
                ),
            ],
            edges=[],
            lore_nodes=[],
        ),
        owner_id=u1.id,
    )
    hero = seed_character(empty_repo, owner_id=u1.id, world_id=world.id, name="Tala")
    camp = empty_repo.create_campaign(
        name="Tala Run",
        world_id=world.id,
        character_id=hero.id,
        persona_id=None,
        initial_pov_character_id=hero.id,
        owner_id=u1.id,
    )
    out_path, _ = build_campaign_zcc_export_to_file(empty_repo, camp.id, owner_id=u1.id)
    try:
        c_inspect = _inspect_zcc_archive(
            empty_repo,
            source=out_path,
            user_id=u2.id,
            staged_token="tok_c",
        )
        asyncio.run(
            commit_staged_import(
                empty_repo,
                ImportCommitRequest(
                    staged_token=c_inspect.staged_token,
                    import_campaign_assets_as_standalone=True,
                ),
                u2.id,
            )
        )
    finally:
        out_path.unlink(missing_ok=True)

    imp_camps = empty_repo.list_campaigns(owner_id=u2.id)
    assert len(imp_camps) == 1
    imp_camp = imp_camps[0]
    assert imp_camp.persona_id is None
    assert imp_camp.persona_character_id is None
    assert imp_camp.persona_snapshot is None
    assert imp_camp.character_id is not None
    assert imp_camp.active_pov_actor_id == imp_camp.character_id
    imp_bundle = empty_repo.get_campaign_state_bundle(imp_camp.id, owner_id=u2.id)
    assert imp_bundle.active_branch_turns[0].pov_actor_id == imp_camp.character_id
