"""Phase 4 tests for Save World from Campaign promotion of campaign-created bundled cast."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.db.repository import CantinaRepository
from app.schemas.character import BaselinePsyche, CharacterWizardDraft, MemoryShard
from app.schemas.turn import CampaignWorldSettings
from app.schemas.world import CampaignSaveWorldRequest
from tests.factories import seed_character, seed_linear_world


async def test_save_world_from_campaign_promotes_origin_cast_in_both_modes(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    client, repo, media_dir = api_env
    headers, user_id, _ = api_user_factory("save_cast_user")
    world, locs = seed_linear_world(
        repo,
        owner_id=user_id,
        names=("Harbor Gate", "Old Customs"),
        world_name="Port Vesper",
    )
    lead = seed_character(repo, owner_id=user_id, world_id=world.id, name="Lead Detective")
    camp = repo.create_campaign(
        name="Vesper Investigation",
        world_id=world.id,
        character_id=lead.id,
        owner_id=user_id,
    )
    repo.update_campaign_world_settings(camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=user_id)

    # Create an improvised room on the active branch (`created_at_turn_id IS NOT NULL`)
    imp_res = client.post(
        f"/api/campaigns/{camp.id}/locations",
        headers=headers,
        json={
            "name": "Hidden Boathouse",
            "description": "Leaking skiffs bob beneath rafters.",
            "from_location_id": locs[0].id,
            "compass_direction": "N",
            "distance_meters": 60,
        },
    )
    assert imp_res.status_code == 200
    imp_loc_id = next(
        loc["id"]
        for loc in imp_res.json()["visible_locations"]
        if loc["name"] == "Hidden Boathouse"
    )

    # Create a campaign-origin NPC placed in the improvised room with media + shard vector
    origin_npc = await repo.acreate_character_from_draft(
        CharacterWizardDraft(
            name="Boatman Kael",
            tagline="Skiff smuggler",
            address_aliases=["Kael", "The Boatman"],
            core_persona="Speaks softly while mending nets.",
            default_starting_location_id=None,
            baseline_psyche=BaselinePsyche(
                mood_label="Wary",
                core_drive="Protect skiff routes",
                core_fear="Harbor patrol",
                default_want="Hide contraband",
                default_plan="Bribe pier guards",
            ),
            memory_shards=[
                MemoryShard(
                    title="Skiff Stash",
                    content="Hid the brass sextant beneath the boathouse floorboards.",
                    keywords=["sextant", "boathouse"],
                )
            ],
        ),
        world_id=world.id,
        owner_id=user_id,
        character_scope="world_bundled",
        origin_campaign_id=camp.id,
    )
    # Seed a portrait URL for the origin NPC to verify media URL preservation
    portrait_url = "https://example.com/kael_portrait.png"
    repo.update_character_portraits(origin_npc.id, {"default": portrait_url}, owner_id=user_id)

    repo.add_character_to_campaign(
        camp.id,
        origin_npc.id,
        location_id=imp_loc_id,
        entry_mode="arrived",
        owner_id=user_id,
    )

    # 1) Preview reports campaign_created_cast_count == 1
    preview = repo.get_campaign_save_world_preview(camp.id, owner_id=user_id)
    assert preview.campaign_created_cast_count == 1
    assert preview.bundled_cast_count == 0

    # 2) save_as with include_campaign_created_cast=False leaves promoted cast out
    res_off = await repo.asave_world_from_campaign(
        camp.id,
        CampaignSaveWorldRequest(
            mode="save_as",
            name="Port Vesper No Cast",
            include_campaign_created_cast=False,
        ),
        owner_id=user_id,
    )
    assert res_off.world.bundled_cast_count == 0
    assert repo.list_world_cast(res_off.world.id, owner_id=user_id) == []

    # 3) save_as with include_campaign_created_cast=True promotes onto saved world + remaps improvised starting room
    res_on = await repo.asave_world_from_campaign(
        camp.id,
        CampaignSaveWorldRequest(
            mode="save_as",
            name="Port Vesper With Cast",
            include_campaign_created_cast=True,
        ),
        owner_id=user_id,
    )
    assert res_on.world.bundled_cast_count == 1
    saved_cast = repo.list_world_cast(res_on.world.id, owner_id=user_id)
    assert len(saved_cast) == 1
    promoted_sa = saved_cast[0]
    assert promoted_sa.id != origin_npc.id
    assert promoted_sa.name == "Boatman Kael"
    assert promoted_sa.origin_campaign_id is None
    boathouse_sa = next(loc for loc in res_on.world.locations if loc.name == "Hidden Boathouse")
    assert promoted_sa.default_starting_location_id == boathouse_sa.id
    assert promoted_sa.portraits == {"default": portrait_url}
    with repo.db.connection() as conn:
        vec_cnt = conn.execute(
            "SELECT COUNT(*) AS cnt FROM vector_entries WHERE character_id = ? AND source_type = 'character_shard'",
            (promoted_sa.id,),
        ).fetchone()["cnt"]
        assert int(vec_cnt) == 1

    # Original campaign NPC keeps origin_campaign_id intact
    orig_reloaded = repo.get_character(origin_npc.id, owner_id=user_id)
    assert orig_reloaded.origin_campaign_id == camp.id

    # 4) update_existing with include_campaign_created_cast=True promotes onto CoW-updated world as well
    res_upd = await repo.asave_world_from_campaign(
        camp.id,
        CampaignSaveWorldRequest(
            mode="update_existing",
            name="Port Vesper Updated",
            include_campaign_created_cast=True,
        ),
        owner_id=user_id,
    )
    assert res_upd.mode == "update_existing"
    assert res_upd.world.bundled_cast_count == 1
    upd_cast = repo.list_world_cast(res_upd.world.id, owner_id=user_id)
    assert len(upd_cast) == 1
    promoted_upd = upd_cast[0]
    assert promoted_upd.origin_campaign_id is None
    boathouse_upd = next(loc for loc in res_upd.world.locations if loc.name == "Hidden Boathouse")
    assert promoted_upd.default_starting_location_id == boathouse_upd.id

    # 5) Fresh non-frozen campaign with update_existing + include_campaign_created_cast=False excludes origin NPC
    world2, locs2 = seed_linear_world(repo, owner_id=user_id, names=("Pier A", "Pier B"), world_name="Drydock")
    camp2 = repo.create_campaign(
        name="Drydock Run",
        world_id=world2.id,
        character_id=lead.id,
        owner_id=user_id,
    )
    npc2 = await repo.acreate_character_from_draft(
        CharacterWizardDraft(
            name="Watchman Sol",
            tagline="Night watch",
            core_persona="Never sleeps on shift.",
            baseline_psyche=origin_npc.baseline_psyche,
        ),
        world_id=world2.id,
        owner_id=user_id,
        character_scope="world_bundled",
        origin_campaign_id=camp2.id,
    )
    repo.add_character_to_campaign(camp2.id, npc2.id, location_id=locs2[0].id, owner_id=user_id)
    res_upd_off = await repo.asave_world_from_campaign(
        camp2.id,
        CampaignSaveWorldRequest(
            mode="update_existing",
            name="Drydock No Cast",
            include_campaign_created_cast=False,
        ),
        owner_id=user_id,
    )
    assert res_upd_off.mode == "update_existing"
    assert res_upd_off.world.bundled_cast_count == 0
    assert repo.list_world_cast(res_upd_off.world.id, owner_id=user_id) == []
