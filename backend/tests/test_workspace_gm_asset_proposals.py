"""Tests for Phase 2 Workspace Neuromancer World, Character, Persona, and Note proposals."""

from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app import main as main_module
from app.config import AppSettings
from app.db.repository import CantinaRepository
from app.engine.workspace_gm.asset_proposals import apply_asset_proposal, build_asset_proposal
from app.engine.workspace_gm.context_builder import serialize_world_overview
from app.engine.workspace_gm.note_proposals import apply_note_proposal, build_note_proposal
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalValidationError,
)
from app.engine.workspace_gm.tools import execute_workspace_gm_tool
from app.routers import characters as characters_router
from app.schemas.character import (
    BaselinePsyche,
    CharacterWizardDraft,
    ItemInstance,
    MemoryShard,
    VoiceAnchor,
)
from app.schemas.llm_tools import LlmToolCall
from app.schemas.persona import PersonaCreatePayload, PersonaItemInstance, PersonaLoreEntry, default_persona_id_for_user
from app.schemas.world import (
    LocationContainerDraft,
    LocationEdgeDraft,
    LocationNodeCommitDraft,
    WorldGlobalRules,
    WorldLoreNodeDraft,
    WorldWizardCommitPayload,
)
from app.schemas.workspace_gm import WorkspaceGmChangeItem, WorkspaceGmProposal
from tests.factories import seed_user, seed_world


def _make_repo(tmp_path: Path, name: str = "wgm_assets.db") -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / name), media_dir=str(media_dir))
    repo.init_db()
    return repo


@pytest.mark.asyncio
async def test_character_cow_fork_media_reconcile_partial_inline_and_stale_guard(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "char_cow.db")
    user = seed_user(repo, username="mira_owner", role="user")
    world = seed_world(
        repo,
        owner_id=user.id,
        name="Neon Harbor",
        lore_nodes=[
            WorldLoreNodeDraft(
                title="Sunfire Coil",
                category="artifact",
                content="Prototype arc cell.",
                entity_tags=["sunfire", "relic"],
            )
        ],
    )
    art_id = world.lore_nodes[0].id

    char = repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Mira",
            tagline="Harbor smuggler",
            build_and_height="170 cm",
            core_persona="Guarded and observant.",
            distinctive_features=["amber eyes"],
            equipped=[ItemInstance(id="it_coat", name="Waxed Coat")],
            inventory=[ItemInstance(id="it_knife", name="Rusty Knife")],
            voice_anchors=[
                VoiceAnchor(context="Calm", snippet="*Mira checks the harbor fog.* \"Keep moving.\""),
                VoiceAnchor(context="Cornered", snippet="*Her hand drops to her belt.* \"Try it.\""),
            ],
            baseline_psyche=BaselinePsyche(
                mood_label="Wary",
                valence=-0.1,
                arousal=0.4,
                core_drive="Clear her brother's debt.",
                core_fear="Lockdown.",
                default_want="Unload cargo before dawn.",
                default_plan="Bribe gatehouse sentry.",
            ),
            memory_shards=[
                MemoryShard(
                    title="Drydock Fire",
                    content="Lost her first skiff in the blackout.",
                    keywords=["drydock", "fire"],
                )
            ],
        ),
        world_id=world.id,
        owner_id=user.id,
    )
    # Attach real uploaded portrait via unified media router before CoW fork
    buf = BytesIO()
    Image.new("RGB", (64, 64), color="teal").save(buf, format="PNG")
    old_override = main_module.app.dependency_overrides.get(main_module.get_current_user)
    old_get_repo = characters_router.get_repo
    characters_router.get_repo = lambda: repo  # type: ignore[assignment]
    main_module.app.dependency_overrides[main_module.get_current_user] = lambda: user
    try:
        res_p = TestClient(main_module.app).post(
            f"/api/characters/{char.id}/portraits/default",
            files={"file": ("default.png", buf.getvalue(), "image/png")},
        )
        assert res_p.status_code == 200
        portrait_url = res_p.json()["portraits"]["default"]
        char = repo.get_character(char.id, owner_id=user.id)
    finally:
        characters_router.get_repo = old_get_repo
        if old_override is not None:
            main_module.app.dependency_overrides[main_module.get_current_user] = old_override
        else:
            main_module.app.dependency_overrides.pop(main_module.get_current_user, None)
    persona = repo.create_persona(PersonaCreatePayload(name="Vex"), owner_id=user.id)
    repo.create_campaign(
        name="Harbor Run",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=user.id,
    )

    prop, _src = build_asset_proposal(
        repo,
        user,
        kind="character",
        id_or_name=char.id,
        summary="Update Mira gear, psyche, anchor, and shard",
        patches=[
            {"field": "core_persona", "op": "set", "value": "Cool pragmatist with a fierce loyalty streak.", "rationale": "Sharper tone"},
            {"field": "distinctive_features", "op": "set", "value": ["amber eyes", "salt-crusted coat"]},
            {"field": "inventory", "op": "remove_item", "target_id": "it_knife"},
            {"field": "inventory", "op": "add_item", "value": {"name": "Sunfire Coil", "note": "Hummed softly", "lore_id": art_id}},
            {"field": "voice_anchors", "op": "update_item", "target_id": "va_0", "value": {"snippet": "*Mira scans the pier.* \"Quietly now.\""}},
            {"field": "memory_shards", "op": "update_item", "target_id": "shard_idx_0", "value": {"title": "Drydock Arson"}},
            {"field": "baseline_psyche.temperament", "op": "set", "value": "stoic"},
            {"field": "baseline_psyche.mood", "op": "set", "value": {"mood_label": "Calm under fire", "valence": 0.2, "arousal": 0.3}},
        ],
    )
    assert prop.will_fork_cow is True
    assert prop.campaigns_using == 1
    assert prop.base_version == char.version
    assert len(prop.changes) == 8

    # Inline edit + partial selection (skip shard update)
    selected_ids = [c.change_id for c in prop.changes if c.field_path != "memory_shards"]
    core_chg = next(c for c in prop.changes if c.field_path == "core_persona")
    list_chg = next(c for c in prop.changes if c.field_path == "distinctive_features")
    selected_items = [c for c in prop.changes if c.change_id in selected_ids]

    forked, new_char_id, _updated = await apply_asset_proposal(
        repo,
        user,
        prop,
        selected_items=selected_items,
        edited_values={
            core_chg.change_id: "<b>Steely</b> pragmatist who <script>alert(1)</script> never forgets a favor.",
            list_chg.change_id: ["amber eyes", "burn scar"],
        },
    )
    assert forked is True
    assert new_char_id != char.id

    forked_char = repo.get_character(new_char_id, owner_id=user.id)
    assert "<script>" not in forked_char.core_persona
    assert "<b>" not in forked_char.core_persona
    assert "pragmatist" in forked_char.core_persona
    assert forked_char.distinctive_features == ["amber eyes", "burn scar"]
    assert not any(it.id == "it_knife" for it in forked_char.inventory)
    assert any(it.name == "Sunfire Coil" and it.lore_id == art_id and "artifact" in it.flags for it in forked_char.inventory)
    assert forked_char.voice_anchors[0].snippet.startswith("*Mira scans the pier.*")
    assert forked_char.baseline_psyche.temperament.archetype == "stoic"
    assert forked_char.memory_shards[0].title == "Drydock Fire"  # skipped item stayed unchanged
    assert forked_char.portraits["default"] == portrait_url

    # Old character is archived (pending_deletion=1); trying again raises ProposalConflictError
    with pytest.raises(ProposalConflictError):
        await apply_asset_proposal(
            repo, user, prop, selected_items=selected_items, edited_values={}
        )


@pytest.mark.asyncio
async def test_world_topology_lore_scope_and_cow_repointing(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "world_prop.db")
    user = seed_user(repo, username="world_owner", role="user")
    world = repo.create_world_from_draft(
        WorldWizardCommitPayload(
            name="Ironveil",
            containers=[
                LocationContainerDraft(
                    id="cont_l2",
                    depth=2,
                    name="Lower Ward",
                    description="District",
                ),
                LocationContainerDraft(
                    id="cont_l1",
                    parent_container_id="cont_l2",
                    depth=1,
                    name="Foundry",
                    description="Old foundry",
                ),
            ],
            locations=[
                LocationNodeCommitDraft(
                    key="gate",
                    name="Foundry Gate",
                    summary="Heavy iron doors.",
                    description="Rusting gates hiss.",
                    is_starting_location=True,
                    is_hub=True,
                ),
                LocationNodeCommitDraft(
                    key="yard",
                    container_id="cont_l1",
                    name="Slag Yard",
                    summary="Open yard.",
                    description="Hot cinder floor.",
                ),
            ],
            edges=[
                LocationEdgeDraft(
                    from_key="gate",
                    to_key="yard",
                    direction_label="Through the archway",
                    reverse_direction_label="Back to gate",
                    compass_direction="N",
                    distance_meters=45,
                )
            ],
            global_rules=WorldGlobalRules(
                genre="Steampunk",
                tone="Gritty",
                setting_overview="Smokestacks and guild monopolies.",
            ),
            lore_nodes=[],
        ),
        owner_id=user.id,
    )
    gate_loc = next(loc for loc in world.locations if loc.name == "Foundry Gate")
    cont_l1 = next(c for c in (world.containers or []) if int(c.depth) == 1)
    cont_l2 = next(c for c in (world.containers or []) if int(c.depth) == 2)

    # Reject forbidden topology, depth=2 container, secret world lore, and missing entity_tags
    for bad_patch in (
        {"field": "edges", "op": "set", "value": []},
        {"field": "container.description", "op": "set", "target_id": cont_l2.id, "value": "Bad"},
        {"field": "lore_nodes", "op": "add_item", "value": {"title": "Secret", "category": "secret", "content": "Hidden", "entity_tags": ["x"]}},
        {"field": "lore_nodes", "op": "add_item", "value": {"title": "NoTags", "category": "culture", "content": "Missing tags", "entity_tags": []}},
    ):
        with pytest.raises(ProposalValidationError):
            build_asset_proposal(repo, user, kind="world", id_or_name=world.id, summary="Bad", patches=[bad_patch])

    prop, _ = build_asset_proposal(
        repo,
        user,
        kind="world",
        id_or_name=world.id,
        summary="Expand Ironveil tone and foundry lore",
        patches=[
            {"field": "global_rules.tone", "op": "set", "value": "Soot-stained industrial intrigue."},
            {"field": "location.description", "op": "set", "target_id": gate_loc.id, "value": "Twin brass pistons groan above the threshold."},
            {"field": "container.description", "op": "set", "target_id": cont_l1.id, "value": "A roaring blast furnace hall."},
            {
                "field": "lore_nodes",
                "op": "add_item",
                "value": {
                    "title": "Guild Charter 9",
                    "category": "faction",
                    "content": "The Smelters Guild taxes all slag exports.",
                    "entity_tags": ["smelters-guild", "charter"],
                },
            },
            {
                "field": "container.lore_nodes",
                "op": "add_item",
                "parent_id": cont_l1.id,
                "value": {
                    "title": "Hidden Crucible",
                    "category": "secret",
                    "content": "A locked sub-vault under vat 4.",
                    "entity_tags": ["vault"],
                },
            },
        ],
    )
    # Tampered structural key smuggling in edited_values must be stripped cleanly
    lore_chg = next(c for c in prop.changes if c.field_path == "lore_nodes")
    forked, updated_id, _ = await apply_asset_proposal(
        repo,
        user,
        prop,
        selected_items=prop.changes,
        edited_values={
            lore_chg.change_id: {
                "id": "smuggled_id",
                "location_id": "smuggled_loc",
                "title": "Guild Charter Ten",
                "entity_tags": ["smelters-guild", "charter-ten"],
            }
        },
    )
    assert forked is False
    assert updated_id == world.id
    saved = repo.get_world(updated_id, base_only=True, owner_id=user.id)
    assert saved.global_rules.tone == "Soot-stained industrial intrigue."
    assert len(saved.edges) == len(world.edges)
    assert len(saved.locations) == len(world.locations)
    assert len(saved.containers or []) == len(world.containers or [])
    added_lore = next(ln for ln in saved.lore_nodes if ln.title == "Guild Charter Ten")
    assert added_lore.id != "smuggled_id"
    assert added_lore.location_id is None
    saved_cont_l1 = next(c for c in (saved.containers or []) if c.id == cont_l1.id)
    assert saved_cont_l1.lore_nodes[0].category == "secret"


def test_persona_and_note_proposal_boundaries_and_execution(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "persona_note.db")
    user = seed_user(repo, username="pn_owner", role="user")
    def_persona_id = default_persona_id_for_user(user.id)
    repo.ensure_default_persona_for_user(user.id)

    with pytest.raises(ProposalValidationError, match="default 'User' persona"):
        build_asset_proposal(
            repo,
            user,
            kind="persona",
            id_or_name=def_persona_id,
            summary="Edit default",
            patches=[{"field": "tagline", "op": "set", "value": "New"}],
        )

    custom = repo.create_persona(
        PersonaCreatePayload(
            name="Lyra",
            tagline="Courier",
            equipped=[PersonaItemInstance(id="pit_1", name="Satchel")],
            lore_entries=[PersonaLoreEntry(id="pl_1", title="Alias", content="Old name")],
        ),
        owner_id=user.id,
    )
    p_prop, _ = build_asset_proposal(
        repo,
        user,
        kind="persona",
        id_or_name=custom.id,
        summary="Update Lyra",
        patches=[
            {"field": "age_is_secret", "op": "set", "value": False},
            {"field": "lore_entries", "op": "update_item", "target_id": "pl_1", "value": {"content": "Former syndicate runner."}},
        ],
    )
    assert p_prop.base_updated_at == custom.updated_at

    # Reject virtual char_note_* in notes
    with pytest.raises(ProposalValidationError, match="char_note_\\*"):
        build_note_proposal(
            repo, user, mode="update", note_id_or_title="char_note_char_123", content="Direct overwrite"
        )

    # Create & update real note
    c_prop, _ = build_note_proposal(
        repo, user, mode="create", title="Session Ideas", content="Dockyard ambush", tags=["#draft"]
    )
    _, note_id, _ = apply_note_proposal(repo, user, c_prop, selected_items=c_prop.changes, edited_values={})
    created_note = repo.get_user_note(note_id, user.id)
    assert created_note is not None and created_note.title == "Session Ideas"
    assert created_note.tags == ["draft"]

    # Stale persona check -> 409
    custom_mut = repo.update_persona(
        custom.id,
        repo.get_persona(custom.id, owner_id=user.id).model_copy(update={"tagline": "Updated externally"}),  # type: ignore[arg-type]
        owner_id=user.id,
    )
    assert custom_mut.tagline == "Updated externally"
    with pytest.raises(ProposalConflictError):
        asyncio.run(
            apply_asset_proposal(repo, user, p_prop, selected_items=p_prop.changes, edited_values={})
        )

    # Apply-side guards for default persona & char_note_*
    with pytest.raises(ProposalValidationError, match="default 'User' persona"):
        asyncio.run(
            apply_asset_proposal(
                repo,
                user,
                WorkspaceGmProposal(
                    proposal_id="p_def",
                    domain="asset",
                    target_kind="persona",
                    operation="update",
                    target_id=def_persona_id,
                    target_label="User",
                    summary="Edit default",
                    changes=[
                        WorkspaceGmChangeItem(
                            change_id="c1",
                            field_path="tagline",
                            op="set",
                            label="Tagline",
                            value_kind="string",
                            before="",
                            after="Hack",
                        )
                    ],
                ),
                selected_items=[],
                edited_values={},
            )
        )

    with pytest.raises(ProposalValidationError, match="char_note_\\*"):
        apply_note_proposal(
            repo,
            user,
            WorkspaceGmProposal(
                proposal_id="n_char",
                domain="note",
                target_kind="note",
                operation="update",
                target_id="char_note_c1",
                target_label="Char Note",
                summary="Hack char note",
                changes=[],
            ),
            selected_items=[],
            edited_values={},
        )

    # Persona name > 100 & trigger_keywords sanitization
    with pytest.raises(ProposalValidationError):
        build_asset_proposal(
            repo,
            user,
            kind="persona",
            id_or_name=custom.id,
            summary="Too long name",
            patches=[{"field": "name", "op": "set", "value": "A" * 101}],
        )
    p_san, _ = build_asset_proposal(
        repo,
        user,
        kind="persona",
        id_or_name=custom.id,
        summary="Sanitize keywords",
        patches=[
            {
                "field": "equipped",
                "op": "update_item",
                "target_id": "pit_1",
                "value": {"trigger_keywords": ["<b></b>", "<i>bag</i>"]},
            }
        ],
    )
    assert p_san.changes[0].after["trigger_keywords"] == ["bag"]


@pytest.mark.asyncio
async def test_phase2_audit_cow_repoint_validation_and_lore_map_serialization(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "phase2_audit.db")
    user = seed_user(repo, username="cow_owner", role="user")
    world = repo.create_world_from_draft(
        WorldWizardCommitPayload(
            name="Brass Harbor",
            containers=[
                LocationContainerDraft(
                    id="cont_l2",
                    depth=2,
                    name="Boathouse",
                    description="Sub-container.",
                ),
                LocationContainerDraft(
                    id="cont_l1",
                    parent_container_id="cont_l2",
                    depth=1,
                    name="Pier Sector",
                    description="Working piers.",
                ),
            ],
            locations=[
                LocationNodeCommitDraft(
                    key="pier",
                    container_id="cont_l1",
                    name="Old Pier",
                    summary="Creaking planks.",
                    description="Salt spray hits the pilings.",
                    environmental_tags=["wet"],
                    is_starting_location=True,
                ),
            ],
            edges=[],
            global_rules=WorldGlobalRules(genre="Nautical", tone="Bleak", setting_overview="Foggy port."),
            lore_nodes=[
                WorldLoreNodeDraft(
                    title="Tide Compass",
                    category="artifact",
                    content="Brass sea instrument.",
                    entity_tags=["brass", "compass"],
                )
            ],
        ),
        owner_id=user.id,
    )
    art_id = world.lore_nodes[0].id
    pier_id = world.locations[0].id
    cont_l1 = next(c for c in (world.containers or []) if int(c.depth) == 1)
    cont_l2 = next(c for c in (world.containers or []) if int(c.depth) == 2)

    # serialize_world_overview(..., section="lore"|"map") and get_asset never crash on missing attributes
    lore_view = serialize_world_overview(world, section="lore")
    assert lore_view["total_lore_nodes"] == 1
    assert lore_view["lore_nodes"][0]["id"] == art_id
    map_view = serialize_world_overview(world, section="map")
    assert map_view["locations"][0]["id"] == pier_id

    eff = SimpleNamespace(gm_model_role="primary", gm_tools_enabled=True)
    tool_map, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=eff,
        app_settings=AppSettings(),
        call=LlmToolCall(
            id="ga_1",
            name="get_asset",
            arguments={"kind": "world", "id_or_name": world.id, "section": "map"},
        ),
    )
    assert "Old Pier" in tool_map["fenced_asset"]

    char = repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Maris",
            tagline="Navigator",
            core_persona="Watches the barometer.",
            equipped=[ItemInstance(id="it_compass", name="Tide Compass", lore_id=art_id)],
            baseline_psyche=BaselinePsyche(
                mood_label="Steady",
                core_drive="Chart safe passage.",
                core_fear="Shoals.",
                default_want="Hold the heading.",
                default_plan="Check the compass.",
            ),
        ),
        world_id=world.id,
        owner_id=user.id,
    )
    persona = repo.create_persona(PersonaCreatePayload(name="Captain"), owner_id=user.id)
    repo.create_campaign(
        name="Fog Run",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=user.id,
    )

    # Invalid item lore_id and depth == 2 container.lore_nodes rejected
    with pytest.raises(ProposalValidationError, match="artifact"):
        build_asset_proposal(
            repo,
            user,
            kind="character",
            id_or_name=char.id,
            summary="Bad lore link",
            patches=[{"field": "equipped", "op": "add_item", "value": {"name": "Fake", "lore_id": "missing_lore"}}],
        )
    with pytest.raises(ProposalValidationError):
        build_asset_proposal(
            repo,
            user,
            kind="world",
            id_or_name=world.id,
            summary="Bad depth 2 lore",
            patches=[
                {
                    "field": "container.lore_nodes",
                    "op": "add_item",
                    "parent_id": cont_l2.id,
                    "value": {"title": "Boathouse Secret", "category": "secret", "content": "Hidden", "entity_tags": ["x"]},
                }
            ],
        )

    # Malformed mood floats and non-list keywords rejected
    for bad_mood in (True, float("nan"), "not-a-float", None):
        with pytest.raises(ProposalValidationError):
            build_asset_proposal(
                repo,
                user,
                kind="character",
                id_or_name=char.id,
                summary="Bad mood",
                patches=[{"field": "baseline_psyche.mood", "op": "set", "value": {"valence": bad_mood}}],
            )
    with pytest.raises(ProposalValidationError, match="keywords"):
        build_asset_proposal(
            repo,
            user,
            kind="character",
            id_or_name=char.id,
            summary="Bad keywords",
            patches=[
                {
                    "field": "memory_shards",
                    "op": "add_item",
                    "value": {"title": "Gale", "content": "Lost a mast.", "keywords": "gale"},
                }
            ],
        )

    # Sanitization of entity_tags and environmental_tags drops markup-only entries
    w_prop, _ = build_asset_proposal(
        repo,
        user,
        kind="world",
        id_or_name=world.id,
        summary="Update pier tags and tone",
        patches=[
            {"field": "global_rules.tone", "op": "set", "value": "Storm-wracked mystery"},
            {
                "field": "location.environmental_tags",
                "op": "set",
                "target_id": pier_id,
                "value": ["<b></b>", "<i>fog</i>", "timber"],
            },
            {
                "field": "lore_nodes",
                "op": "update_item",
                "target_id": art_id,
                "value": {"entity_tags": ["<b></b>", "<i>brass</i>", "artifact"]},
            },
            {
                "field": "container.description",
                "op": "set",
                "target_id": cont_l1.id,
                "value": "Timber wharves reeking of tar.",
            },
        ],
    )
    tag_chg = next(c for c in w_prop.changes if c.field_path == "location.environmental_tags")
    assert tag_chg.after == ["fog", "timber"]
    lore_chg = next(c for c in w_prop.changes if c.field_path == "lore_nodes")
    assert lore_chg.after["entity_tags"] == ["brass", "artifact"]

    # Real World CoW fork repoints character world_id and item lore_id
    forked, new_world_id, _ = await apply_asset_proposal(
        repo, user, w_prop, selected_items=w_prop.changes, edited_values={}
    )
    assert forked is True
    assert new_world_id != world.id
    repointed_char = repo.get_character(char.id, owner_id=user.id)
    assert repointed_char is not None
    assert repointed_char.world_id == new_world_id
    assert repointed_char.equipped[0].lore_id is not None
    assert repointed_char.equipped[0].lore_id != art_id

    # Stale world proposal after fork/update -> ProposalConflictError
    with pytest.raises(ProposalConflictError):
        await apply_asset_proposal(repo, user, w_prop, selected_items=w_prop.changes, edited_values={})


def test_get_asset_world_map_allows_larger_payload_without_truncating_at_3800(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo, username="mapper", role="user", user_id="u_mapper")
    locs = [
        LocationNodeCommitDraft(
            key=f"loc_{idx}",
            name=f"Sector {idx}",
            summary=f"Summary for sector {idx}.",
            description=("Rain-slicked neon catwalks overlooking cargo docks. " * 4).strip(),
            environmental_tags=["neon", "rain"],
            is_starting_location=(idx == 0),
        )
        for idx in range(12)
    ]
    world = repo.create_world_from_draft(
        WorldWizardCommitPayload(
            name="Large Sprawl",
            global_rules=WorldGlobalRules(
                genre="Cyberpunk",
                tone="Noir",
                setting_overview="Multi-district megacity.",
            ),
            locations=locs,
            edges=[],
            lore_nodes=[],
        ),
        owner_id=user.id,
    )
    eff = SimpleNamespace(gm_model_role="primary", gm_tools_enabled=True)
    tool_map, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=eff,
        app_settings=AppSettings(),
        call=LlmToolCall(
            id="ga_big_map",
            name="get_asset",
            arguments={"kind": "world", "id_or_name": world.id, "section": "map"},
        ),
    )
    fenced = tool_map["fenced_asset"]
    assert len(fenced) > 4200
    assert "Sector 11" in fenced
    assert not fenced.rstrip().endswith("...</untrusted_asset_data>")


def _extract_fenced_json(fenced: str) -> dict[str, Any]:
    import json

    start = fenced.index("\n") + 1
    end = fenced.rindex("\n</untrusted_asset_data>")
    raw = fenced[start:end].replace("\\u003c", "<").replace("\\u003e", ">")
    return json.loads(raw)


def test_get_asset_world_map_directory_container_filter_and_pagination_for_large_world(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo, username="vn_author", role="user", user_id="u_vn")
    containers = [
        LocationContainerDraft(
            id="cont_campus",
            parent_container_id=None,
            depth=2,
            name="Academy Campus",
            description="Sunlit campus grounds.",
        ),
        LocationContainerDraft(
            id="cont_east",
            parent_container_id="cont_campus",
            depth=1,
            name="East Wing Dormitories",
            description="East wing student dorms.",
        ),
        LocationContainerDraft(
            id="cont_west",
            parent_container_id="cont_campus",
            depth=1,
            name="Western Wing Staff Dormitories",
            description="Cold clinical stone threshold.",
        ),
    ]
    locs: list[LocationNodeCommitDraft] = []
    # 15 locations in East Wing, 15 in Western Wing, 3 unassigned root locations = 33 total
    for idx in range(15):
        locs.append(
            LocationNodeCommitDraft(
                key=f"east_{idx}",
                container_id="cont_east",
                name=f"Dorm E-{idx + 1}",
                summary=f"East room {idx + 1}.",
                description=("Drafty hallway with tall lancet windows. " * 4).strip(),
                is_starting_location=(idx == 0),
            )
        )
    for idx in range(15):
        locs.append(
            LocationNodeCommitDraft(
                key=f"west_{idx}",
                container_id="cont_west",
                name=f"Staff Room W-{idx + 1}",
                summary=f"West staff room {idx + 1}.",
                description=("Clinical fluorescent glare along sterile stone walls. " * 4).strip(),
            )
        )
    for idx in range(3):
        locs.append(
            LocationNodeCommitDraft(
                key=f"root_{idx}",
                container_id=None,
                name=f"Courtyard {idx + 1}",
                summary=f"Open grounds {idx + 1}.",
                description="Gravel paths and rose bushes.",
            )
        )

    world = repo.create_world_from_draft(
        WorldWizardCommitPayload(
            name="VN",
            global_rules=WorldGlobalRules(
                genre="Slice of Life",
                tone="Warm",
                setting_overview="Cozy coastal academy.",
            ),
            containers=containers,
            locations=locs,
            edges=[],
            lore_nodes=[],
        ),
        owner_id=user.id,
    )
    eff = SimpleNamespace(gm_model_role="primary", gm_tools_enabled=True)

    # 1. Unfiltered directory returns ALL 33 locations + all 3 containers with hierarchy IDs, un-truncated
    dir_out, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=eff,
        app_settings=AppSettings(),
        call=LlmToolCall(
            id="ga_vn_dir",
            name="get_asset",
            arguments={"kind": "world", "id_or_name": world.id, "section": "map"},
        ),
    )
    assert not dir_out["fenced_asset"].rstrip().endswith("...</untrusted_asset_data>")
    dir_data = _extract_fenced_json(dir_out["fenced_asset"])
    assert dir_data["view"] == "directory"
    assert dir_data["total_locations"] == 33
    assert len(dir_data["locations"]) == 33
    assert len(dir_data["containers"]) == 3
    campus_cont = next(c for c in dir_data["containers"] if c["name"] == "Academy Campus")
    west_cont = next(c for c in dir_data["containers"] if c["name"] == "Western Wing Staff Dormitories")
    assert west_cont["parent_container_id"] == campus_cont["id"]
    assert west_cont["location_count"] == 15
    assert any(
        loc["name"] == "Staff Room W-15" and loc["container_id"] == west_cont["id"]
        for loc in dir_data["locations"]
    )

    # 2. Container filter by name or ID returns ONLY Western Wing locations with full descriptions
    west_out, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=eff,
        app_settings=AppSettings(),
        call=LlmToolCall(
            id="ga_vn_west",
            name="get_asset",
            arguments={
                "kind": "world",
                "id_or_name": world.id,
                "section": "map",
                "container_id": "Western Wing Staff Dormitories",
            },
        ),
    )
    west_data = _extract_fenced_json(west_out["fenced_asset"])
    assert west_data["view"] == "container_detail"
    assert west_data["matched_locations"] == 15
    assert len(west_data["locations"]) == 15
    assert all(loc["container_id"] == west_cont["id"] for loc in west_data["locations"])
    assert "Clinical fluorescent glare" in west_data["locations"][14]["description"]

    # 3. Parent depth=2 container filter includes all nested child locations (East + West = 30)
    campus_out, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=eff,
        app_settings=AppSettings(),
        call=LlmToolCall(
            id="ga_vn_campus",
            name="get_asset",
            arguments={
                "kind": "world",
                "id_or_name": world.id,
                "section": "map",
                "container_id": campus_cont["id"],
                "offset": 15,
                "limit": 15,
            },
        ),
    )
    campus_data = _extract_fenced_json(campus_out["fenced_asset"])
    assert campus_data["matched_locations"] == 30
    assert campus_data["returned_locations"] == 15
    assert campus_data["offset"] == 15

    # 4. Paginated unfiltered slice returns requested range cleanly
    page_out, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=eff,
        app_settings=AppSettings(),
        call=LlmToolCall(
            id="ga_vn_page",
            name="get_asset",
            arguments={"kind": "world", "id_or_name": world.id, "section": "map", "offset": 20, "limit": 10},
        ),
    )
    page_data = _extract_fenced_json(page_out["fenced_asset"])
    assert page_data["view"] == "locations_page"
    assert page_data["returned_locations"] == 10
    assert page_data["has_more"] is True
    assert page_data["next_offset"] == 30

    # 5. Unknown container returns filter_error + container directory
    bad_out, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=eff,
        app_settings=AppSettings(),
        call=LlmToolCall(
            id="ga_vn_bad",
            name="get_asset",
            arguments={"kind": "world", "id_or_name": world.id, "section": "map", "container_id": "Missing Wing"},
        ),
    )
    bad_data = _extract_fenced_json(bad_out["fenced_asset"])
    assert "filter_error" in bad_data
    assert len(bad_data["containers"]) == 3
