"""Cross-turn anti-leak memory, vector verbatim indexing, and .zcc round-trip tests for remote_comms."""

from __future__ import annotations

import json
import zipfile
from typing import Any

import pytest

from app.db.repository import CantinaRepository
from app.db.turn_verbatim import (
    build_turn_verbatim_index_specs,
    collect_missing_turn_verbatim_rows,
    extract_turn_id_from_vector_entry_id,
)
from app.engine.clerk.episodic import compute_episodic_chunk_witnesses
from app.engine.context.lore_scope import (
    did_character_witness_chunk,
    did_character_witness_turn,
)
from app.engine.context.prompt_blocks import (
    format_turn_exchange_for_character,
    format_zone3_working_window_entries,
)
from app.engine.context.zone2_episodic import (
    build_cognition_recent_turns_tail,
    elevate_compacted_episode_turns,
)
from app.engine.phase2_context import resolve_phase2_turn_context
from app.schemas.character import (
    CharacterJoinMetadata,
    CharacterRecord,
    CognitionBlock,
)
from app.schemas.turn import (
    CampaignWorldSettings,
    EpisodicChunkRecord,
    PostTurnStateDelta,
    PreTurnAnalysis,
    RecalledMemoryItem,
)
from app.schemas.world import WorldGlobalRules
from app.services import zcc_campaign_io
from app.services.import_export_service import build_campaign_zcc_export_to_file
from app.services.video_processor import cleanup_staging_paths
from app.services.zcc.campaign_remap_turns import (
    _remap_cognitions_json,
    _remap_post_turn_json,
    _remap_pre_turn_json,
)
from tests.factories import seed_character, seed_linear_world, seed_minimal_scenario


def _seed_two_room_scenario(
    repo: CantinaRepository,
) -> tuple[Any, Any, CharacterRecord, CharacterRecord, str, str]:
    scen = seed_minimal_scenario(repo, character_name="Kira Vance")
    world = scen.world
    loc_bar = next(loc for loc in world.locations if loc.is_starting_location)
    loc_clinic = next(loc for loc in world.locations if loc.id != loc_bar.id)
    nyx = seed_character(
        repo,
        owner_id=scen.user.id,
        world_id=world.id,
        name="Nyx Holloway",
        temperament="calm",
    )
    camp = repo.create_campaign(
        name="Anti-Leak Memory Campaign",
        world_id=world.id,
        character_id=scen.character.id,
        character_ids=[scen.character.id, nyx.id],
        character_locations={scen.character.id: loc_bar.id, nyx.id: loc_clinic.id},
        owner_id=scen.user.id,
    )
    return scen, camp, scen.character, nyx, loc_bar.id, loc_clinic.id


def test_witnessing_join_meta_and_chunk_physical_boundary(
    empty_repo: CantinaRepository,
) -> None:
    """did_character_witness_turn honors remote + join cutoffs while chunk witnesses honor physical rules."""
    _scen, camp, kira, nyx, loc_bar_id, loc_clinic_id = _seed_two_room_scenario(empty_repo)
    bundle = empty_repo.get_campaign_state_bundle(camp.id)
    root = bundle.active_branch_turns[-1]

    solo_remote_turn = empty_repo.save_turn_node(
        turn_id="t_solo_rem",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        user_message='@Nyx Holloway: "Status report on clinic?"',
        actor_id="__solo__",
        raw_prose='*Radio crackles.* "Nyx Holloway: Clinic is secure."',
        cognition=CognitionBlock(skipped=True),
        cognitions={nyx.id: CognitionBlock(feeling="Alert", want="Report", plan="Report clear.")},
        pre_turn=PreTurnAnalysis(spatial_intent="stay", remote_comms_character_ids=[nyx.id]),
        world_snapshot=bundle.current_world_snapshot.model_copy(
            update={"turn_id": "t_solo_rem", "active_location_id": loc_bar_id}
        ),
        character_state=bundle.character_states[kira.id].model_copy(
            update={"turn_id": "t_solo_rem", "current_location_id": loc_clinic_id}
        ),
        extra_character_states=[
            bundle.character_states[nyx.id].model_copy(
                update={"turn_id": "t_solo_rem", "current_location_id": loc_clinic_id}
            )
        ],
        recalled_items=[],
    )
    mixed_remote_turn = empty_repo.save_turn_node(
        turn_id="t_mixed_rem",
        campaign_id=camp.id,
        parent_turn_id=solo_remote_turn.id,
        depth_index=2,
        user_message='I nod to Kira.\n@Nyx Holloway: "Lock the vault at 4419." (quiet whisper in ear)',
        actor_id=kira.id,
        raw_prose='*Kira watches you carefully over the counter.* "Understood."',
        cognition=CognitionBlock(feeling="Watchful", want="Observe", plan="Watch."),
        cognitions={
            kira.id: CognitionBlock(feeling="Watchful", want="Observe", plan="Watch."),
            nyx.id: CognitionBlock(feeling="Terse", want="Lock vault", plan="Locking vault 4419."),
        },
        pre_turn=PreTurnAnalysis(spatial_intent="stay", remote_comms_character_ids=[nyx.id]),
        world_snapshot=bundle.current_world_snapshot.model_copy(
            update={"turn_id": "t_mixed_rem", "active_location_id": loc_bar_id}
        ),
        character_state=bundle.character_states[kira.id].model_copy(
            update={"turn_id": "t_mixed_rem", "current_location_id": loc_bar_id}
        ),
        extra_character_states=[
            bundle.character_states[nyx.id].model_copy(
                update={"turn_id": "t_mixed_rem", "current_location_id": loc_clinic_id}
            )
        ],
        recalled_items=[],
    )

    # Nyx witnessed both via remote_comms; arrived after depth 1 blocks turn 1
    assert did_character_witness_turn(solo_remote_turn, nyx.id) is True
    assert did_character_witness_turn(mixed_remote_turn, nyx.id) is True
    assert did_character_witness_turn(solo_remote_turn, kira.id) is False
    late_join = CharacterJoinMetadata(
        entry_mode="arrived",
        joined_at_depth=1,
        joined_at_turn_id="t_solo_rem",
        join_location_id=loc_bar_id,
    )
    assert did_character_witness_turn(solo_remote_turn, nyx.id, late_join) is False
    assert did_character_witness_turn(mixed_remote_turn, nyx.id, late_join) is True

    # Chunk spanning mixed room: physical bystander witness check works without crashing
    chunk = EpisodicChunkRecord(
        id="chk_mix_1",
        campaign_id=camp.id,
        start_turn_depth=2,
        end_turn_depth=2,
        leaf_turn_id=mixed_remote_turn.id,
        summary_text="Room exchange.",
        synopsis_text="Room exchange.",
        witness_character_ids=[kira.id],
        created_at="2026-12-11T09:05:00Z",
    )
    assert did_character_witness_chunk(chunk, kira.id, [mixed_remote_turn]) is True
    assert did_character_witness_chunk(chunk, nyx.id, [mixed_remote_turn]) is False
    # compute_episodic_chunk_witnesses keeps chunk witnesses strictly physical (+ turn POV actor)
    pov_id = bundle.campaign.persona_character_id
    expected_mix = {kira.id, pov_id} if pov_id else {kira.id}
    assert set(compute_episodic_chunk_witnesses([solo_remote_turn, mixed_remote_turn])) == expected_mix
    expected_solo = [pov_id] if pov_id else []
    assert compute_episodic_chunk_witnesses([solo_remote_turn], join_metas={nyx.id: late_join}) == expected_solo


def test_zone3_mixed_storyteller_and_elevation_anti_leak_rendering(
    empty_repo: CantinaRepository,
) -> None:
    """Mixed-room Zone 3 & Storyteller render safe remote recaps while hiding co-present room prose."""
    _scen, camp, kira, nyx, loc_bar_id, loc_clinic_id = _seed_two_room_scenario(empty_repo)
    bundle = empty_repo.get_campaign_state_bundle(camp.id)
    root = bundle.active_branch_turns[-1]

    # Mixed turn at loc_bar: Kira physically present, Nyx called remotely
    mixed_turn = empty_repo.save_turn_node(
        turn_id="t_mix_leak",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        user_message=(
            'I hand Kira the secret ledger inside the bar.\n'
            '@Nyx Holloway: "Meet me at the dockside clinic." (static burst in Nyx headset)'
        ),
        actor_id=kira.id,
        raw_prose='*Kira slips the ledger under the bar.* "Keep the bar door bolted."',
        cognition=CognitionBlock(feeling="Secretive", want="Hide ledger", plan="Lock ledger."),
        cognitions={
            kira.id: CognitionBlock(feeling="Secretive", want="Hide ledger", plan="Lock ledger."),
            nyx.id: CognitionBlock(feeling="Ready", want="Prep clinic", plan="Prep dockside clinic."),
        },
        pre_turn=PreTurnAnalysis(spatial_intent="stay", remote_comms_character_ids=[nyx.id]),
        post_turn=PostTurnStateDelta(
            elapsed_minutes=2,
            transition_type="stay",
            remote_comms_recaps={nyx.id: "Confirmed dockside clinic meetup over radio."},
        ),
        world_snapshot=bundle.current_world_snapshot.model_copy(
            update={"turn_id": "t_mix_leak", "active_location_id": loc_bar_id}
        ),
        character_state=bundle.character_states[kira.id].model_copy(
            update={"turn_id": "t_mix_leak", "current_location_id": loc_bar_id}
        ),
        extra_character_states=[
            bundle.character_states[nyx.id].model_copy(
                update={"turn_id": "t_mix_leak", "current_location_id": loc_clinic_id}
            )
        ],
        recalled_items=[],
    )

    # 1) Direct exchange formatter for off-site Nyx must hide Kira's ledger prose
    vis_u, vis_p, speaker_lbl, is_mixed = format_turn_exchange_for_character(
        mixed_turn,
        target_character_id=nyx.id,
        whisper_roster=[kira, nyx],
        character_name_map={kira.id: kira.name, nyx.id: nyx.name},
    )
    assert is_mixed is True
    assert speaker_lbl == nyx.name
    assert "ledger" not in vis_u and "ledger" not in vis_p
    assert "[Remote Comms Recap]" in vis_p
    assert "Confirmed dockside clinic meetup" in vis_p

    # 2) Storyteller voice with zero physical cast present (Nyx present now after travel, Kira absent)
    z3_entries = format_zone3_working_window_entries(
        working_window=[mixed_turn],
        present_characters=[nyx],
        zone_pov_char=nyx,
        character=nyx,
        character_name_map={kira.id: kira.name, nyx.id: nyx.name},
        narrative_voice="storyteller",
        is_narrator=False,
        eff_is_solo=False,
        was_present_fn=lambda t, cid: cid == kira.id,
    )
    assert len(z3_entries) == 1
    assert "ledger" not in z3_entries[0][0]["content"]
    assert "ledger" not in z3_entries[0][1]["content"]
    assert "[Remote Comms Recap]" in z3_entries[0][1]["content"]

    # 3) Cognition tail for Nyx uses the same anti-leak recap
    tail = build_cognition_recent_turns_tail(
        [mixed_turn],
        [],
        nyx.id,
        present_characters=[nyx],
        character_name_map={kira.id: kira.name, nyx.id: nyx.name},
    )
    assert "[Remote Comms Recap]" in tail
    assert "ledger" not in tail

    # 4) Dynamic elevation of turn_remote_{turn_id}::{nyx.id} hides Kira's secret ledger prose
    elevated = elevate_compacted_episode_turns(
        recalled_items=[
            RecalledMemoryItem(
                id=f"turn_remote_{mixed_turn.id}::{nyx.id}",
                source_type="turn_verbatim",
                title="Turn 1 Call",
                content="Old content",
                score=0.9,
            )
        ],
        episodic_chunks=[],
        branch_turns=[mixed_turn],
        queries=["clinic"],
        mentioned_entities=["Nyx Holloway"],
        target_character_id=nyx.id,
        present_characters=[nyx],
        character_name_map={kira.id: kira.name, nyx.id: nyx.name},
        working_memory_turns=0,
    )
    assert len(elevated) == 1
    assert "Confirmed dockside clinic meetup" in elevated[0].content
    assert "ledger" not in elevated[0].content


@pytest.mark.asyncio
async def test_phase2_assembler_physical_witness_filter_and_verbatim_backfill(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Phase 2 excludes non-physical turns from vector witness sets and turn_verbatim handles turn_remote_."""
    scen, camp, kira, nyx, loc_bar_id, loc_clinic_id = _seed_two_room_scenario(empty_repo)
    bundle = empty_repo.get_campaign_state_bundle(camp.id)
    root = bundle.active_branch_turns[-1]

    # Turn 1: Kira alone calls Nyx over comms (Kira physically at loc_bar, Nyx physically at loc_clinic)
    t_remote = empty_repo.save_turn_node(
        turn_id="t_verb_rem_1",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        user_message='I whisper to Kira?\n@Nyx Holloway: "Check sub-level 2!" (only Nyx hears static)',
        actor_id=kira.id,
        raw_prose='*Kira waits by the counter.* "Static cleared."',
        cognition=CognitionBlock(feeling="Calm", want="Wait", plan="Wait."),
        cognitions={
            kira.id: CognitionBlock(feeling="Calm", want="Wait", plan="Wait."),
            nyx.id: CognitionBlock(feeling="Alert", want="Scan sub-level 2", plan="Scanning sub-level 2."),
        },
        pre_turn=PreTurnAnalysis(spatial_intent="stay", remote_comms_character_ids=[nyx.id]),
        post_turn=PostTurnStateDelta(
            elapsed_minutes=3,
            transition_type="stay",
            remote_comms_recaps={nyx.id: "Scanned sub-level 2 vents over radio."},
        ),
        world_snapshot=bundle.current_world_snapshot.model_copy(
            update={"turn_id": "t_verb_rem_1", "active_location_id": loc_bar_id}
        ),
        character_state=bundle.character_states[kira.id].model_copy(
            update={"turn_id": "t_verb_rem_1", "current_location_id": loc_bar_id}
        ),
        extra_character_states=[
            bundle.character_states[nyx.id].model_copy(
                update={"turn_id": "t_verb_rem_1", "current_location_id": loc_clinic_id}
            )
        ],
        recalled_items=[],
    )

    specs = build_turn_verbatim_index_specs(
        turn_id=t_remote.id,
        depth_index=1,
        actor_id=kira.id,
        speaker_label=kira.name,
        user_message=t_remote.user_message,
        raw_prose=t_remote.raw_prose,
        participant_names_by_id={kira.id: kira.name, nyx.id: nyx.name},
        mentioned_entities=[],
        remote_comms_character_ids=[nyx.id],
        remote_comms_recaps={nyx.id: "Scanned sub-level 2 vents over radio."},
        remote_cognitions=t_remote.cognitions,
    )
    remote_specs = [s for s in specs if s.entry_id.startswith("turn_remote_")]
    assert len(remote_specs) == 1
    assert remote_specs[0].entry_id == f"turn_remote_{t_remote.id}::{nyx.id}"
    assert remote_specs[0].character_id == nyx.id
    assert "Scanned sub-level 2 vents" in remote_specs[0].content
    assert "Static cleared." not in remote_specs[0].content
    assert extract_turn_id_from_vector_entry_id(remote_specs[0].entry_id, "turn_verbatim") == t_remote.id

    conn = empty_repo._connect()
    try:
        missing = collect_missing_turn_verbatim_rows(conn, campaign_id=camp.id)
    finally:
        conn.close()
    assert any(spec.entry_id == f"turn_remote_{t_remote.id}::{nyx.id}" for _c, _w, spec in missing)

    # Now verify assembler passes STRICTLY physical turn IDs as witnessed sets for Nyx at turn 2
    captured_kwargs: dict[str, Any] = {}
    orig_search = empty_repo.vector_store.search_memories_for_characters

    async def spy_search(**kwargs: Any) -> Any:
        captured_kwargs.update(kwargs)
        return await orig_search(**kwargs)

    monkeypatch.setattr(empty_repo.vector_store, "search_memories_for_characters", spy_search)
    updated_bundle = empty_repo.get_campaign_state_bundle(camp.id)
    loc_bar = next(l for l in updated_bundle.visible_locations if l.id == loc_bar_id)
    await resolve_phase2_turn_context(
        repo=empty_repo,
        campaign_id=camp.id,
        world=scen.world,
        branch_turns=updated_bundle.active_branch_turns,
        pre_turn=PreTurnAnalysis(spatial_intent="stay", remote_comms_character_ids=[nyx.id]),
        user_message='@Nyx Holloway: "Anything else?"',
        active_location=loc_bar,
        neighbors=updated_bundle.neighbor_locations,
        present_characters=[nyx],  # Suppose Nyx later arrived at Turn 2; Turn 1 was remote-only!
        character_name_map={kira.id: kira.name, nyx.id: nyx.name},
        episodic_chunks=updated_bundle.episodic_chunks,
        remote_comms_characters=[],
    )
    assert captured_kwargs, "Phase 2 must run shared per-character vector recall"
    nyx_witnessed = captured_kwargs["character_witnessed_turn_ids"][nyx.id]
    assert t_remote.id not in nyx_witnessed


def test_world_rules_propagate_remote_comms_settings_to_new_campaigns(
    empty_repo: CantinaRepository,
) -> None:
    """WorldGlobalRules remote_comms_* defaults are copied (and sanitized) into new campaigns."""
    scen, _camp, _kira, _nyx, _bar, _clinic = _seed_two_room_scenario(empty_repo)
    world2, locs2 = seed_linear_world(
        empty_repo,
        owner_id=scen.user.id,
        world_name="Unwired Valley",
        global_rules=WorldGlobalRules(
            genre="Frontier",
            setting_overview="Pre-radio frontier.",
            remote_comms_enabled=False,
            remote_comms_medium='Sending "Stone" <b>',
        ),
    )
    hero = seed_character(empty_repo, owner_id=scen.user.id, world_id=world2.id, name="Ada Thorn")
    camp2 = empty_repo.create_campaign(
        name="Unwired Run",
        world_id=world2.id,
        character_id=hero.id,
        character_ids=[hero.id],
        character_locations={hero.id: locs2[0].id},
        owner_id=scen.user.id,
    )
    ws = empty_repo.get_campaign_state_bundle(camp2.id).campaign.world_settings
    assert ws.remote_comms_enabled is False
    assert ws.remote_comms_medium == "Sending Stone b"
    assert not any(ch in ws.remote_comms_medium for ch in '<>"')


def test_zcc_remapping_and_campaign_export_round_trip(
    empty_repo: CantinaRepository,
) -> None:
    """Verify .zcc remapping preserves remote_comms metadata and world settings end-to-end."""
    scen, camp, kira, nyx, loc_bar_id, loc_clinic_id = _seed_two_room_scenario(empty_repo)
    empty_repo.update_campaign_world_settings(
        camp.id,
        CampaignWorldSettings(
            remote_comms_enabled=False,
            remote_comms_medium="encrypted burner",
        ),
    )

    bundle = empty_repo.get_campaign_state_bundle(camp.id)
    root = bundle.active_branch_turns[-1]
    t_rem = empty_repo.save_turn_node(
        turn_id="t_zcc_rem",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        user_message='@Nyx Holloway: "Archive check."',
        actor_id="__solo__",
        raw_prose='"Nyx Holloway: Archive intact."',
        cognition=CognitionBlock(skipped=True),
        cognitions={nyx.id: CognitionBlock(feeling="Calm", want="Verify", plan="Done.")},
        cognition_character_names={nyx.id: nyx.name},
        pre_turn=PreTurnAnalysis(spatial_intent="stay", remote_comms_character_ids=[nyx.id]),
        post_turn=PostTurnStateDelta(
            elapsed_minutes=1,
            transition_type="stay",
            character_names={nyx.id: nyx.name},
            remote_comms_recaps={nyx.id: "Verified archive integrity."},
        ),
        world_snapshot=bundle.current_world_snapshot.model_copy(
            update={"turn_id": "t_zcc_rem", "active_location_id": loc_bar_id}
        ),
        character_state=bundle.character_states[kira.id].model_copy(
            update={"turn_id": "t_zcc_rem", "current_location_id": loc_clinic_id}
        ),
        extra_character_states=[
            bundle.character_states[nyx.id].model_copy(
                update={"turn_id": "t_zcc_rem", "current_location_id": loc_clinic_id}
            )
        ],
        recalled_items=[],
    )

    id_remap = {nyx.id: "char_new_nyx", kira.id: "char_new_kira"}
    remapped_pre = json.loads(
        _remap_pre_turn_json(t_rem.pre_turn.model_dump_json(), id_remap)
    )
    assert remapped_pre["remote_comms_character_ids"] == ["char_new_nyx"]
    remapped_post = json.loads(
        _remap_post_turn_json(t_rem.post_turn.model_dump_json(), id_remap)  # type: ignore[union-attr]
    )
    assert remapped_post["remote_comms_recaps"] == {"char_new_nyx": "Verified archive integrity."}
    remapped_cogs = json.loads(
        _remap_cognitions_json(
            json.dumps(
                {
                    "cognitions": {nyx.id: {"feeling": "Calm"}},
                    "character_names": {nyx.id: nyx.name},
                }
            ),
            id_remap,
        )
        or "{}"
    )
    assert "char_new_nyx" in remapped_cogs["cognitions"]
    assert remapped_cogs["character_names"]["char_new_nyx"] == nyx.name

    extracted = zcc_campaign_io.extract_campaign_export_bundle(
        repo=empty_repo,
        campaign_id=camp.id,
        owner_id=scen.user.id,
    )
    exported_ws = json.loads(extracted.campaign_payload["world_settings_json"])
    assert exported_ws["remote_comms_enabled"] is False
    assert exported_ws["remote_comms_medium"] == "encrypted burner"

    archive_path, _camp_name = build_campaign_zcc_export_to_file(
        repo=empty_repo,
        campaign_id=camp.id,
        owner_id=scen.user.id,
    )
    try:
        assert archive_path.exists()
        with zipfile.ZipFile(archive_path) as zf:
            archived_campaigns = json.loads(zf.read("campaigns.json"))
        assert len(archived_campaigns) == 1
        archived_turn = next(
            t for t in archived_campaigns[0]["turns"] if t["id"] == t_rem.id
        )
        assert json.loads(archived_turn["pre_turn_json"])["remote_comms_character_ids"] == [nyx.id]
        assert json.loads(archived_turn["post_turn_json"])["remote_comms_recaps"] == {
            nyx.id: "Verified archive integrity."
        }
        remapped_names, errs = zcc_campaign_io.ingest_campaigns_atomic(
            empty_repo,
            campaigns_data=archived_campaigns,
            user_id=scen.user.id,
            id_remap={
                scen.world.id: scen.world.id,
                kira.id: kira.id,
                nyx.id: nyx.id,
                loc_bar_id: loc_bar_id,
                loc_clinic_id: loc_clinic_id,
            },
            import_as_standalone=False,
            campaign_private_world_ids=set(),
            campaign_private_char_ids=set(),
        )
        assert not errs
        assert len(remapped_names) == 1
        reimported_camp = next(
            c for c in empty_repo.list_campaigns(owner_id=scen.user.id) if c.id != camp.id
        )
        reimported_bundle = empty_repo.get_campaign_state_bundle(
            reimported_camp.id, owner_id=scen.user.id
        )
        assert reimported_bundle.campaign.world_settings.remote_comms_enabled is False
        assert reimported_bundle.campaign.world_settings.remote_comms_medium == "encrypted burner"
        reimported_turn = next(
            t for t in reimported_bundle.active_branch_turns if t.depth_index == 1
        )
        assert reimported_turn.pre_turn.remote_comms_character_ids == [nyx.id]
        assert reimported_turn.post_turn is not None
        assert reimported_turn.post_turn.remote_comms_recaps == {
            nyx.id: "Verified archive integrity."
        }
    finally:
        cleanup_staging_paths(archive_path)
