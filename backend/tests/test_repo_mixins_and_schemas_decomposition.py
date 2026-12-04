"""Regression tests for Increment #7 repository mixin & schema subpackage decomposition."""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path

import numpy as np
import pytest

from app.db.repository import CantinaRepository
from app.schemas.world import WorldGlobalRules


BACKEND_APP_ROOT = Path(__file__).resolve().parents[1] / "app"


def _top_level_imported_submodules(tree: ast.Module, package_prefix: str) -> set[str]:
    """Return runtime intra-package imports excluding if TYPE_CHECKING blocks."""
    deps: set[str] = set()
    for node in tree.body:
        if (
            isinstance(node, ast.If)
            and isinstance(node.test, ast.Name)
            and node.test.id == "TYPE_CHECKING"
        ):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.ImportFrom) and sub.module and sub.module.startswith(package_prefix):
                deps.add(sub.module)
    return deps


def test_schema_subpackages_preserve_all_exports_and_transitive_reexports() -> None:
    """All 3 schema subpackages preserve their full __all__ contracts and transitive re-exports."""
    import app.schemas.character as char_mod
    import app.schemas.mechanics as mechanics_mod
    import app.schemas.turn as turn_mod
    import app.schemas.world as world_mod
    from app.schemas.turn import (
        CanonicalOutcomeTier,
        CharacterStateSnapshot,
        RelationalEventSpec,
        TurnTelemetry,
    )

    assert len(set(char_mod.__all__)) == 62
    assert len(set(world_mod.__all__)) == 99
    assert len(set(turn_mod.__all__)) == 71  # 67 defined + 4 transitive

    for mod in (char_mod, world_mod, turn_mod):
        for sym in mod.__all__:
            assert hasattr(mod, sym), f"{mod.__name__} missing exported symbol {sym}"

    # Verify transitive foreign re-exports match their canonical origin classes and mechanics module
    assert CanonicalOutcomeTier is char_mod.CanonicalOutcomeTier
    assert CharacterStateSnapshot is char_mod.CharacterStateSnapshot
    assert hasattr(mechanics_mod, "CanonicalOutcomeTier")
    assert RelationalEventSpec is not None
    assert TurnTelemetry is not None


def test_repo_subpackages_preserve_all_exports_and_compat_composites() -> None:
    """All 4 repo subpackages and db.repos expose all focused mixins, composites, and helpers."""
    import app.db.repos as repos_mod
    import app.db.repos.campaign_lore_items as lore_items_mod
    import app.db.repos.campaign_spatial as spatial_mod
    import app.db.repos.turns as turns_mod
    import app.db.repos.worlds as worlds_mod

    for mod, expected in [
        (
            worlds_mod,
            [
                "WorldsMixin",
                "WorldsReadMixin",
                "WorldsCreateMixin",
                "WorldsUpdateGraphMixin",
                "WorldsUpdateMixin",
                "WorldsMediaMixin",
                "_canonical_lore_tuples",
                "_world_payload_differs",
                "utc_now_iso",
            ],
        ),
        (
            turns_mod,
            [
                "TurnsBranchesMixin",
                "TurnsHydrationMixin",
                "TurnsSaveMixin",
                "TurnsPostClerkMixin",
                "TurnsEpisodesRollbackMixin",
                "TurnsBundlesMixin",
                "resolve_effective_location_props",
                "_redact_unrevealed_props_from_location",
                "_merge_spawned_props",
                "embed_text",
            ],
        ),
        (
            spatial_mod,
            [
                "CampaignMapOpsMixin",
                "CampaignOverridesMixin",
                "CampaignPartiesMixin",
                "CampaignEdgesMixin",
                "CampaignSpatialHydrationMixin",
                "CampaignMapUpdateMixin",
                "CampaignLoreItemsMixin",
            ],
        ),
        (
            lore_items_mod,
            [
                "CampaignLoreItemsMixin",
                "CampaignItemsMixin",
                "CampaignLoreMixin",
                "CampaignLoreEntriesMixin",
                "CampaignPropsMixin",
            ],
        ),
    ]:
        for name in expected:
            assert hasattr(mod, name), f"{mod.__name__} missing {name}"

    for composite in ("WorldsMixin", "TurnsBranchesMixin", "CampaignMapOpsMixin", "CampaignLoreItemsMixin"):
        assert hasattr(repos_mod, composite)
    assert hasattr(repos_mod, "CampaignMapUpdateMixin")


def test_cantina_repository_mro_is_linear_and_collision_free() -> None:
    """CantinaRepository has unique MRO bases without composite wrappers or colliding mixin methods."""
    import app.db.repos as repos_mod

    mro = CantinaRepository.__mro__
    assert len(mro) == len(set(mro))
    for composite in (
        repos_mod.WorldsMixin,
        repos_mod.TurnsBranchesMixin,
        repos_mod.CampaignMapOpsMixin,
        repos_mod.CampaignLoreItemsMixin,
    ):
        assert composite not in mro
    assert mro.count(repos_mod.CampaignMapUpdateMixin) == 1

    # Zero method-name shadowing across concrete mixin modules (excluding __init__ compatibility files)
    seen_methods: dict[str, list[str]] = defaultdict(list)
    repos_dir = BACKEND_APP_ROOT / "db" / "repos"
    for py_file in sorted(repos_dir.rglob("*.py")):
        if py_file.name == "__init__.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not item.name.startswith("__"):
                        seen_methods[item.name].append(f"{py_file.relative_to(repos_dir)}:{node.name}")

    collisions = {k: v for k, v in seen_methods.items() if len(v) > 1}
    assert collisions == {}


def _assert_acyclic_package(pkg_prefix: str, pkg_dir: Path) -> None:
    """Assert that runtime intra-package imports under pkg_dir form a strict DAG."""
    graph: dict[str, set[str]] = {}
    for py_file in sorted(pkg_dir.glob("*.py")):
        if py_file.name == "__init__.py":
            continue
        mod_name = f"{pkg_prefix}.{py_file.stem}"
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        graph[mod_name] = _top_level_imported_submodules(tree, pkg_prefix + ".")

    color: dict[str, int] = {m: 0 for m in graph}

    def _visit(m: str) -> None:
        color[m] = 1
        for dep in graph.get(m, ()):
            assert color.get(dep, 2) != 1, f"Cycle detected in {pkg_prefix}: {m} -> {dep}"
            if color.get(dep, 2) == 0:
                _visit(dep)
        color[m] = 2

    for mod_name in graph:
        if color[mod_name] == 0:
            _visit(mod_name)


def test_all_seven_subpackages_have_acyclic_runtime_imports() -> None:
    """Verify strict acyclic intra-package runtime import graphs across all 7 subpackages."""
    packages = [
        ("app.schemas.character", BACKEND_APP_ROOT / "schemas" / "character"),
        ("app.schemas.world", BACKEND_APP_ROOT / "schemas" / "world"),
        ("app.schemas.turn", BACKEND_APP_ROOT / "schemas" / "turn"),
        ("app.db.repos.worlds", BACKEND_APP_ROOT / "db" / "repos" / "worlds"),
        ("app.db.repos.turns", BACKEND_APP_ROOT / "db" / "repos" / "turns"),
        ("app.db.repos.campaign_spatial", BACKEND_APP_ROOT / "db" / "repos" / "campaign_spatial"),
        ("app.db.repos.campaign_lore_items", BACKEND_APP_ROOT / "db" / "repos" / "campaign_lore_items"),
    ]
    for pkg_prefix, pkg_dir in packages:
        _assert_acyclic_package(pkg_prefix, pkg_dir)


def test_pydantic_v2_models_resolve_forward_refs_and_json_schemas() -> None:
    """Instantiate cross-module models, run to_draft/validation helpers, and build JSON schemas."""
    from app.schemas.character import (
        BaselinePsyche,
        CharacterRecord,
        CharacterStateSnapshot,
        CharacterWizardLLMOutput,
    )
    from app.schemas.turn import CampaignStateBundle, PreTurnAnalysis, TurnNodeRecord, TurnSubmitRequest
    from app.schemas.world import LocationProp, WorldRecord, WorldWizardCommitPayload

    for model_cls in (
        CharacterRecord,
        CharacterStateSnapshot,
        CharacterWizardLLMOutput,
        WorldWizardCommitPayload,
        WorldRecord,
        PreTurnAnalysis,
        TurnNodeRecord,
        CampaignStateBundle,
        TurnSubmitRequest,
    ):
        schema = model_cls.model_json_schema()
        assert isinstance(schema, dict)

    llm_out = CharacterWizardLLMOutput(
        name="Lyra",
        tagline="Quick-witted dock smuggler",
        core_persona="Pragmatic and guarded.",
        baseline_psyche=BaselinePsyche(
            core_drive="Stay free",
            core_fear="Betrayal",
            default_want="Secure safe cargo",
            default_plan="Watch the pier",
        ),
        bio="Short bio.",
        appearance="Tall.",
        equipped=["Jacket"],
        inventory=["Commlink"],
    )
    draft = llm_out.to_draft()
    assert draft.name == "Lyra"

    commit = WorldWizardCommitPayload.model_validate(
        {
            "name": "Dockyard",
            "global_rules": {
                "genre": "Sci-Fi",
                "tone": "Noir",
                "setting_overview": "Rain-slick orbital docks.",
            },
            "containers": [],
            "locations": [
                {
                    "key": "dock",
                    "name": "Dock 4",
                    "summary": "Rainy pier",
                    "description": "Oil and neon.",
                    "is_starting_location": True,
                    "props": [LocationProp(name="Crate").model_dump()],
                }
            ],
            "edges": [],
            "lore_nodes": [],
        }
    )
    assert commit.locations[0].props[0].name == "Crate"
    req = TurnSubmitRequest(user_message="Look around")
    assert req.user_message == "Look around"


@pytest.mark.parametrize(
    "patch_target",
    [
        "app.db.repository.embed_text",
        "app.db.vector_store.embed_text",
        "app.db.repos.turns.embed_text",
    ],
)
async def test_asave_episodic_chunk_honors_all_embed_text_monkeypatch_facades(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
    patch_target: str,
) -> None:
    """Patching embed_text on repository, vector_store, or repos.turns applies independently."""
    import app.db.repos.worlds as worlds_mod
    from app.schemas.character import CharacterStateSnapshot, CognitionBlock
    from app.schemas.turn import PreTurnAnalysis, WorldStateSnapshot
    from app.schemas.world import LocationNodeDraft, WorldWizardDraft

    monkeypatch.setattr(worlds_mod, "utc_now_iso", lambda: "2026-12-04T00:00:00Z")
    user_id = empty_repo.create_user(username="tester").id
    world = empty_repo.create_world_from_draft(
        WorldWizardDraft(
            name="Seam World",
            global_rules=WorldGlobalRules(
                genre="Noir",
                tone="Tense",
                setting_overview="Neon docks at midnight.",
            ),
            locations=[
                LocationNodeDraft(
                    key="hub",
                    name="Central Hub",
                    summary="Rainy hub.",
                    description="Rainy plaza.",
                    is_starting_location=True,
                )
            ],
            edges=[],
            lore_nodes=[],
        ),
        owner_id=user_id,
    )
    assert world.created_at == "2026-12-04T00:00:00Z"

    from app.schemas.character import BaselinePsyche, CharacterWizardDraft

    char_rec = empty_repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Rook",
            tagline="City courier",
            core_persona="Quick and observant.",
            baseline_psyche=BaselinePsyche(
                core_drive="Survive",
                core_fear="Capture",
                default_want="Deliver package",
                default_plan="Stick to alleys",
            ),
            bio="Fast.",
            appearance="Coat.",
        ),
        world_id=world.id,
        owner_id=user_id,
    )
    camp = empty_repo.create_campaign(
        name="Seam Camp",
        world_id=world.id,
        character_id=char_rec.id,
        owner_id=user_id,
    )
    empty_repo.save_turn_node(
        turn_id="turn_leaf_1",
        campaign_id=camp.id,
        parent_turn_id=camp.active_leaf_turn_id,
        depth_index=1,
        user_message="Check dock",
        actor_id=char_rec.id,
        raw_prose="Rook checks the dock.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(active_speaker_id=char_rec.id),
        world_snapshot=WorldStateSnapshot(
            turn_id="turn_leaf_1",
            active_location_id=world.locations[0].id,
            world_timestamp="Day 1, 10:00",
        ),
        character_state=CharacterStateSnapshot(
            turn_id="turn_leaf_1",
            character_id=char_rec.id,
            current_location_id=world.locations[0].id,
            mood_label="alert",
            active_want="Deliver package",
            active_plan="Watch the pier",
        ),
        recalled_items=[],
    )

    seen_calls: list[str] = []

    async def _fake_embed(text: str) -> np.ndarray:
        seen_calls.append(text)
        return np.ones(8, dtype=np.float32)

    monkeypatch.setattr(patch_target, _fake_embed)
    chunk = await empty_repo.asave_episodic_chunk(
        campaign_id=camp.id,
        world_id=world.id,
        character_id=char_rec.id,
        start_turn_depth=0,
        end_turn_depth=1,
        leaf_turn_id="turn_leaf_1",
        summary_text="Rook inspected Dock 4.",
        title="Dock Inspection",
        keywords=["dock"],
    )
    assert chunk.summary_text == "Rook inspected Dock 4."
    assert len(seen_calls) == 1
    assert "Dock Inspection" in seen_calls[0]


async def test_async_world_create_and_update_embed_text_monkeypatch(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """acreate_world_from_draft and aupdate_world route uncached lore embeddings via repository.embed_text."""
    from app.schemas.world import LocationNodeDraft, LoreNode, WorldLoreNodeDraft, WorldUpdatePayload, WorldWizardDraft

    calls: list[str] = []

    async def _fake_embed(text: str) -> np.ndarray:
        calls.append(text)
        return np.ones(8, dtype=np.float32)

    monkeypatch.setattr("app.db.repository.embed_text", _fake_embed)
    world = await empty_repo.acreate_world_from_draft(
        WorldWizardDraft(
            name="Async World",
            global_rules=WorldGlobalRules(
                genre="Noir",
                tone="Tense",
                setting_overview="Cold harbor sector.",
            ),
            locations=[
                LocationNodeDraft(
                    key="hub",
                    name="Pier 1",
                    summary="Cold pier.",
                    description="Misty pier.",
                    is_starting_location=True,
                )
            ],
            edges=[],
            lore_nodes=[
                WorldLoreNodeDraft(title="Guild Charter", category="history", content="Old charter.", entity_tags=["guild"])
            ],
        )
    )
    assert len(calls) == 1
    assert "Guild Charter" in calls[0]

    calls.clear()
    updated = await empty_repo.aupdate_world(
        world.id,
        WorldUpdatePayload(
            name="Async World v2",
            global_rules=world.global_rules,
            locations=world.locations,
            edges=world.edges,
            containers=world.containers,
            lore_nodes=[
                *world.lore_nodes,
                LoreNode(
                    id="new_curfew",
                    world_id=world.id,
                    title="Harbor Curfew",
                    category="history",
                    content="Curfew at midnight.",
                    entity_tags=["curfew"],
                ),
            ],
        ),
    )
    assert updated.name == "Async World v2"
    assert len(calls) == 1
    assert "Harbor Curfew" in calls[0]
