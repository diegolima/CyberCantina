"""Tests for Phase 2 Workspace Neuromancer proposal schemas, persistence, CoW counters, and snapshot hashes."""

from __future__ import annotations

from pathlib import Path
import pytest

from app.db.repository import CantinaRepository
from app.engine.workspace_gm.proposals_common import (
    ProposalValidationError,
    compute_character_snapshot_hash,
    compute_note_snapshot_hash,
    compute_persona_snapshot_hash,
    compute_world_snapshot_hash,
    merge_inline_edited_value,
)
from app.schemas.character import CharacterWizardDraft, BaselinePsyche
from app.schemas.persona import PersonaCreatePayload
from app.schemas.workspace_gm import (
    WorkspaceGmChangeItem,
    WorkspaceGmProposal,
)
from tests.factories import seed_user, seed_world


def _make_repo(tmp_path: Path, name: str = "wgm_p2_repo.db") -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / name), media_dir=str(media_dir))
    repo.init_db()
    return repo


def test_proposal_persistence_roundtrip_and_owner_isolation(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    alice = seed_user(repo, username="alice_p2", role="user")
    bob = seed_user(repo, username="bob_p2", role="user")

    proposal = WorkspaceGmProposal(
        proposal_id="prop_001",
        domain="asset",
        target_kind="character",
        operation="update",
        target_id="char_1",
        target_label="Mira",
        summary="Tighten demeanor",
        will_fork_cow=False,
        campaigns_using=0,
        base_snapshot_hash="abc123",
        base_version=1,
        changes=[
            WorkspaceGmChangeItem(
                change_id="chg_01",
                field_path="core_persona",
                op="set",
                label="Core Persona",
                value_kind="multiline",
                before="Old persona",
                after="Focused street medic with dry humor.",
                editable_inline=True,
                rationale="Sharpens voice.",
            )
        ],
    )

    _u_msg, a_msg = repo.append_workspace_gm_message_pair(
        user_id=alice.id,
        user_content="Tighten Mira",
        active_context=None,
        user_mentions=[],
        assistant_content="Proposed a revision.",
        sources=[],
        assistant_proposals=[proposal],
    )
    assert len(a_msg.proposals) == 1
    assert a_msg.proposals[0].proposal_id == "prop_001"

    fetched = repo.get_workspace_gm_message(alice.id, a_msg.id)
    assert fetched is not None
    assert fetched.proposals[0].changes[0].after == "Focused street medic with dry humor."
    assert repo.get_workspace_gm_message(bob.id, a_msg.id) is None

    updated_prop = fetched.proposals[0].model_copy(update={"status": "dismissed"})
    saved = repo.update_workspace_gm_message_proposals(alice.id, a_msg.id, [updated_prop])
    assert saved is not None
    assert saved.proposals[0].status == "dismissed"
    assert repo.update_workspace_gm_message_proposals(bob.id, a_msg.id, [updated_prop]) is None


def test_cow_counters_and_canonical_snapshot_hashes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "cow_hash.db")
    user = seed_user(repo, username="hash_user", role="user")
    world = seed_world(repo, owner_id=user.id, name="Vespera")
    char = repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Kael",
            tagline="Scout",
            core_persona="Alert and laconic.",
            baseline_psyche=BaselinePsyche(
                core_drive="Survive",
                core_fear="Betrayal",
                default_want="Scout the ridge",
                default_plan="Stay hidden",
            ),
        ),
        world_id=world.id,
        owner_id=user.id,
    )
    persona = repo.create_persona(PersonaCreatePayload(name="Runner"), owner_id=user.id)
    note = repo.create_user_note(owner_id=user.id, title="Draft", content="Body", tags=["lore"])

    assert repo.count_campaigns_using_world(world.id) == 0
    assert repo.count_campaigns_using_character(char.id) == 0

    w_hash_1 = compute_world_snapshot_hash(world)
    c_hash_1 = compute_character_snapshot_hash(char)
    p_hash_1 = compute_persona_snapshot_hash(persona)
    n_hash_1 = compute_note_snapshot_hash(note)

    assert w_hash_1 == compute_world_snapshot_hash(world)
    assert c_hash_1 == compute_character_snapshot_hash(char)
    assert p_hash_1 == compute_persona_snapshot_hash(persona)
    assert n_hash_1 == compute_note_snapshot_hash(note)

    world_mod = world.model_copy(update={"name": "Vespera Prime"})
    assert compute_world_snapshot_hash(world_mod) != w_hash_1

    camp = repo.create_campaign(
        name="Test Run",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=user.id,
    )
    assert camp.id
    assert repo.count_campaigns_using_world(world.id) == 1
    assert repo.count_campaigns_using_character(char.id) == 1


def test_merge_inline_edited_value_strips_structural_keys() -> None:
    obj_change = WorkspaceGmChangeItem(
        change_id="chg_obj",
        field_path="lore_nodes",
        op="add_item",
        label="Add Lore Node",
        value_kind="object",
        before=None,
        after={
            "id": "lore_new_01",
            "location_id": None,
            "container_id": None,
            "title": "Old Title",
            "category": "culture",
            "content": "Old Content",
            "entity_tags": ["guild"],
        },
        editable_inline=True,
    )
    merged = merge_inline_edited_value(
        obj_change,
        {
            "chg_obj": {
                "id": "tampered_id",
                "location_id": "loc_999",
                "title": "Edited Title",
                "content": "Edited Content",
            }
        },
    )
    assert merged["id"] == "lore_new_01"
    assert merged["location_id"] is None
    assert merged["title"] == "Edited Title"
    assert merged["content"] == "Edited Content"

    remove_change = WorkspaceGmChangeItem(
        change_id="chg_del",
        field_path="inventory",
        op="remove_item",
        label="Remove Item",
        value_kind="object",
        before={"id": "it_1", "name": "Dagger"},
        after=None,
        editable_inline=False,
    )
    with pytest.raises(ProposalValidationError):
        merge_inline_edited_value(remove_change, {"chg_del": {"name": "Hack"}})
