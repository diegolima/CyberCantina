"""Regression and contract tests for Phase 3A ConnectionManager and composed sub-repositories."""

from __future__ import annotations

import ast
import inspect
import sqlite3
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.db.connection import ConnectionManager
from app.db.repository import CantinaRepository
from app.db.subrepos import (
    AdminMessagesRepo,
    ChaptersRepo,
    ChloromancerRepo,
    ComposedRepoFacade,
    GmChatRepo,
    NotesRepo,
    PromptPresetsRepo,
    SystemPromptsRepo,
    ThemesRepo,
    UserModelSettingsRepo,
)
from app.prompts import PRESET_FACTORY_DEFAULT_PROMPTS, PRESET_PROMPT_KEYS, SYSTEM_PROMPT_KEYS
from app.schemas.auth import UserModelSettingsPayload
from app.schemas.theme import THEME_BACKGROUND_SLOTS, ThemeConfig
from app.schemas.turn import CampaignRecord, CampaignStateBundle, TurnNodeRecord
from app.schemas.world import WorldGlobalRules

BACKEND_APP_ROOT = Path(__file__).resolve().parents[1] / "app"


def _init_minimal_sqlite(db_path: Path) -> None:
    """Create a bare SQLite file for standalone ConnectionManager tests."""
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE t_parent (id INTEGER PRIMARY KEY)")
    conn.execute(
        "CREATE TABLE t_child (id INTEGER PRIMARY KEY, parent_id INTEGER REFERENCES t_parent(id))"
    )
    conn.commit()
    conn.close()


def test_connection_manager_pragmas_close_and_atomic_rollback(tmp_path: Path) -> None:
    """ConnectionManager enforces WAL/FK PRAGMAs, closes handles, and rolls back atomically."""
    db_file = tmp_path / "cm_test.db"
    _init_minimal_sqlite(db_file)

    mgr = ConnectionManager(db_path=str(db_file))
    assert mgr.media_dir == str(tmp_path / "data" / "media")

    with mgr.connection() as conn:
        assert conn.row_factory is sqlite3.Row
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal"
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1

    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")

    for immediate in (False, True):
        with mgr.transaction(immediate=immediate) as tx:
            tx.execute("INSERT INTO t_parent (id) VALUES (?)", (10 if immediate else 1,))
        with pytest.raises(RuntimeError, match="boom"), mgr.transaction(immediate=immediate) as tx_fail:
            tx_fail.execute("INSERT INTO t_parent (id) VALUES (?)", (20 if immediate else 2,))
            raise RuntimeError("boom")

        with mgr.connection() as check:
            ids = [r["id"] for r in check.execute("SELECT id FROM t_parent ORDER BY id").fetchall()]
        expected = [1] if not immediate else [1, 10]
        assert ids == expected

    before, after = mgr.vacuum_and_checkpoint_wal()
    assert before >= 0 and after >= 0


def test_standalone_subrepos_without_cantina_repository(
    empty_repo: CantinaRepository,
) -> None:
    """Leaf and callback-injected sub-repositories work cleanly when instantiated standalone."""
    user = empty_repo.create_user(username="standalone_user")
    db = ConnectionManager(db_path=empty_repo.db_path, media_dir=empty_repo.media_dir)

    chloro = ChloromancerRepo(db)
    run = chloro.record_chloromancer_run(
        job_id="cleanup",
        trigger="manual",
        started_at="2026-12-09T00:00:00Z",
        status="ok",
        items_affected=2,
    )
    assert chloro.list_chloromancer_runs(job_id="cleanup")[0]["id"] == run["id"]

    sys_prompts = SystemPromptsRepo(db)
    sys_key = SYSTEM_PROMPT_KEYS[0]
    sys_prompts.upsert_system_prompt_override(sys_key, "Custom override text")
    assert sys_key in sys_prompts.list_system_prompt_overrides()

    ums = UserModelSettingsRepo(db)
    ums.save_user_model_settings(user.id, UserModelSettingsPayload(working_memory_turns=18))
    loaded_ums = ums.get_user_model_settings(user.id)
    assert loaded_ums is not None and loaded_ums.working_memory_turns == 18

    notes = NotesRepo(db)
    note = notes.create_user_note(owner_id=user.id, title="Solo Note", content="Stand alone")
    assert notes.get_user_note(note.id, user.id) is not None

    admin_msgs = AdminMessagesRepo(db)
    msg = admin_msgs.create_admin_message(
        placement="home", title="Notice", message="Standalone", urgency="info"
    )
    assert admin_msgs.get_admin_message(msg["id"]) is not None

    unlinked: list[str] = []
    themes = ThemesRepo(db, unlink_asset_file=lambda row: unlinked.append(str(row["id"])))
    created_theme = themes.create_user_theme(
        user.id, name="Standalone Midnight", config=ThemeConfig()
    )
    assert themes.get_user_theme(user.id, created_theme.id).name == "Standalone Midnight"
    assert unlinked == []

    presets = PromptPresetsRepo(
        db,
        get_campaign=lambda cid: empty_repo.get_campaign(cid),
        get_user_model_settings=ums.get_user_model_settings,
        list_system_prompt_overrides=sys_prompts.list_system_prompt_overrides,
    )
    preset = presets.create_prompt_preset(owner_id=user.id, name="Standalone Preset")
    ums.save_user_model_settings(
        user.id, UserModelSettingsPayload(active_prompt_preset_id=preset.id)
    )
    effective = presets.resolve_effective_prompts(user_id=user.id, is_admin=True)
    assert effective[sys_key] == "Custom override text"

    gm_chat = GmChatRepo(db)
    assert gm_chat.list_all_gm_messages("camp_none") == []


def test_themes_post_commit_unlink_and_shared_conn_atomicity(
    empty_repo: CantinaRepository,
) -> None:
    """Shared *_conn helpers borrow caller conn without closing, and unlink runs strictly post-commit."""
    user = empty_repo.create_user(username="conn_user")
    db = ConnectionManager(db_path=empty_repo.db_path, media_dir=empty_repo.media_dir)
    unlinked: list[str] = []
    themes = ThemesRepo(db, unlink_asset_file=lambda row: unlinked.append(str(row["id"])))

    theme = themes.create_user_theme(user.id, name="Asset Theme", config=ThemeConfig())
    themes.set_theme_background_asset(
        user.id,
        theme.id,
        THEME_BACKGROUND_SLOTS[0],
        asset_id="asset_thm_1",
        filename="bg.webp",
        mime_type="image/webp",
        byte_size=128,
    )

    chapters = ChaptersRepo(
        db,
        get_campaign=lambda cid, owner_id=None: empty_repo.get_campaign(cid, owner_id=owner_id),
        get_branch_turn_chain=lambda lid, campaign_id=None: empty_repo.get_branch_turn_chain(
            lid, campaign_id=campaign_id
        ),
        get_campaign_state_bundle=lambda cid, owner_id=None: empty_repo.get_campaign_state_bundle(
            cid, owner_id=owner_id
        ),
    )

    with pytest.raises(RuntimeError, match="abort_shared_txn"), db.transaction(immediate=True) as shared_conn:
        assert themes.count_theme_asset_references(user.id, "asset_thm_1", conn=shared_conn) == 1
        chapters.list_campaign_chapters_for_branch_conn(shared_conn, "nonexistent", [])
        # Caller connection remains open across *_conn calls
        assert shared_conn.execute("SELECT 1").fetchone()[0] == 1
        shared_conn.execute(
            "DELETE FROM user_themes WHERE id = ? AND owner_id = ?", (theme.id, user.id)
        )
        raise RuntimeError("abort_shared_txn")

    # Rollback preserved theme & avoided disk unlink
    assert themes.get_user_theme(user.id, theme.id).name == "Asset Theme"
    assert unlinked == []
    # Successful delete commits DB removal and then triggers post-commit disk unlink
    assert themes.delete_user_theme(user.id, theme.id) is True
    assert unlinked == ["asset_thm_1"]


def test_cantina_repository_mro_parity_and_no_method_collisions() -> None:
    """CantinaRepository drops all 9 retired domain mixins, uses explicit forwarders, and has zero collisions."""
    retired = {
        "AdminMessagesMixin",
        "NotesMixin",
        "ThemesMixin",
        "ChloromancerMixin",
        "GmChatMixin",
        "ChaptersMixin",
        "SystemPromptsMixin",
        "PromptPresetsMixin",
        "UserModelSettingsMixin",
    }
    mro = CantinaRepository.__mro__
    assert len(mro) == len(set(mro))
    assert len(CantinaRepository.__bases__) == 31
    assert len(mro) == 35
    assert ComposedRepoFacade in CantinaRepository.__bases__
    assert not hasattr(ComposedRepoFacade, "__getattr__")
    assert not hasattr(CantinaRepository, "__getattr__")

    mro_names = {cls.__name__ for cls in mro}
    assert mro_names.isdisjoint(retired)

    subrepo_classes = (
        ChloromancerRepo,
        SystemPromptsRepo,
        UserModelSettingsRepo,
        NotesRepo,
        AdminMessagesRepo,
        GmChatRepo,
        ThemesRepo,
        PromptPresetsRepo,
        ChaptersRepo,
    )
    for repo_cls in subrepo_classes:
        for name, member in inspect.getmembers(repo_cls, predicate=inspect.isfunction):
            if name.startswith("_") and name != "_resolve_is_admin":
                continue
            if name.endswith("_conn"):
                continue
            facade_fn = getattr(CantinaRepository, name, None)
            assert callable(facade_fn), f"CantinaRepository missing forwarder for {repo_cls.__name__}.{name}"
            src_params = [p for p in inspect.signature(member).parameters if p != "self"]
            dst_params = [p for p in inspect.signature(facade_fn).parameters if p != "self"]
            assert dst_params == src_params, (
                f"Signature mismatch on {name}: facade={dst_params} vs {repo_cls.__name__}={src_params}"
            )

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

    facade_tree = ast.parse((BACKEND_APP_ROOT / "db" / "subrepos" / "facade.py").read_text(encoding="utf-8"))
    for node in facade_tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "ComposedRepoFacade":
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not item.name.startswith("__"):
                    seen_methods[item.name].append("subrepos/facade.py:ComposedRepoFacade")

    collisions = {k: v for k, v in seen_methods.items() if len(v) > 1}
    assert collisions == {}


def test_monkeypatch_seams_across_composed_facade_and_collaborators(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Instance and class monkeypatches on _connect, forwarded methods, and collaborators propagate cleanly."""
    from app.schemas.world import LocationNodeDraft, WorldWizardDraft

    user = empty_repo.create_user(username="seam_tester")

    # 1. Instance-level _connect monkeypatch reaches composed sub-repos AND repo.providers
    connect_calls = 0
    orig_connect = empty_repo._connect

    def _spy_instance_connect() -> sqlite3.Connection:
        nonlocal connect_calls
        connect_calls += 1
        return orig_connect()

    monkeypatch.setattr(empty_repo, "_connect", _spy_instance_connect)
    empty_repo.list_user_notes(user.id)
    assert connect_calls == 1
    empty_repo.providers.get_meta("nonexistent_key")
    assert connect_calls == 2

    # 2. Class-level _connect monkeypatch also propagates via ConnectionManager._connect_fn
    monkeypatch.undo()
    class_connect_calls = 0
    orig_cls_connect = CantinaRepository._connect

    def _spy_class_connect(self: CantinaRepository) -> sqlite3.Connection:
        nonlocal class_connect_calls
        class_connect_calls += 1
        return orig_cls_connect(self)

    monkeypatch.setattr(CantinaRepository, "_connect", _spy_class_connect)
    empty_repo.list_active_admin_messages()
    assert class_connect_calls == 1
    empty_repo.providers.get_meta("nonexistent_key")
    assert class_connect_calls == 2

    # 3. Class-level monkeypatch on forwarded sub-repo methods works directly
    called_forwarded: list[str] = []
    monkeypatch.setattr(
        CantinaRepository,
        "reorder_admin_messages",
        lambda self, **kw: called_forwarded.append(str(kw["urgency"])) or [],
    )
    monkeypatch.setattr(
        CantinaRepository,
        "update_user_theme",
        lambda self, uid, tid, **kw: called_forwarded.append(f"theme:{tid}"),
    )
    monkeypatch.setattr(
        CantinaRepository,
        "update_prompt_preset",
        lambda self, pid, **kw: called_forwarded.append(f"preset:{pid}"),
    )
    empty_repo.reorder_admin_messages(urgency="info", ordered_ids=[])
    empty_repo.update_user_theme(user.id, "thm_1")
    empty_repo.update_prompt_preset("preset_1")
    assert called_forwarded == ["info", "theme:thm_1", "preset:preset_1"]

    # 4. Dynamic collaborator monkeypatches on repo propagate into PromptPresetsRepo and ChaptersRepo
    preset_key = PRESET_PROMPT_KEYS[0]
    custom_preset = empty_repo.create_prompt_preset(
        owner_id=user.id,
        name="Override Preset",
        prompts={**PRESET_FACTORY_DEFAULT_PROMPTS, preset_key: "Patched Campaign Prompt"},
    )
    monkeypatch.setattr(
        empty_repo,
        "get_campaign",
        lambda cid, owner_id=None: SimpleNamespace(
            id=cid,
            prompt_preset_id=custom_preset.id,
            active_leaf_turn_id=None,
        ),
    )
    resolved = empty_repo.prompt_presets.resolve_effective_prompts(
        user_id=user.id, campaign_id="camp_fake", is_admin=True
    )
    assert resolved[preset_key] == "Patched Campaign Prompt"

    world = empty_repo.create_world_from_draft(
        WorldWizardDraft(
            name="Chap World",
            global_rules=WorldGlobalRules(genre="Noir", tone="Dark", setting_overview="Rain."),
            locations=[
                LocationNodeDraft(
                    key="hub", name="Hub", summary="Hub.", description="Hub.", is_starting_location=True
                )
            ],
            edges=[],
            lore_nodes=[],
        ),
        owner_id=user.id,
    )
    assert empty_repo.chapters._get_campaign("camp_fake").id == "camp_fake"
    assert isinstance(CampaignRecord, type)
    assert isinstance(CampaignStateBundle, type)
    assert isinstance(TurnNodeRecord, type)
    assert world.name == "Chap World"
