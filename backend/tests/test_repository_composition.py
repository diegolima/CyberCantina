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
from app.db.provider_store import ProviderStore
from app.db.repository import CantinaRepository
from app.db.subrepos import (
    AdminMessagesRepo,
    ChapterBoundaryConflictError,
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
from app.schemas.world import LocationNodeDraft, WorldGlobalRules, WorldWizardDraft
from tests.factories import seed_character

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

    with ProviderStore(db_path=str(db_file))._connect() as pconn:
        assert str(pconn.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal"
        assert pconn.execute("PRAGMA synchronous").fetchone()[0] == 1

    for immediate in (False, True):
        with mgr.transaction(immediate=immediate) as tx:
            # Verify BEGIN IMMEDIATE eagerly acquires transaction state before any DML.
            assert tx.in_transaction is immediate
            tx.execute("INSERT INTO t_parent (id) VALUES (?)", (10 if immediate else 1,))
        with pytest.raises(RuntimeError, match="boom"), mgr.transaction(immediate=immediate) as tx_fail:
            tx_fail.execute("INSERT INTO t_parent (id) VALUES (?)", (20 if immediate else 2,))
            raise RuntimeError("boom")

        with mgr.connection() as check:
            ids = [r["id"] for r in check.execute("SELECT id FROM t_parent ORDER BY id").fetchall()]
        expected = [1] if not immediate else [1, 10]
        assert ids == expected

    class _AbortBase(BaseException):
        pass

    with pytest.raises(_AbortBase), mgr.transaction(immediate=True) as tx_base:
        tx_base.execute("INSERT INTO t_parent (id) VALUES (?)", (30,))
        raise _AbortBase("base_abort")

    with pytest.raises(RuntimeError, match="before_dml"), mgr.transaction(immediate=False) as tx_clean:
        assert tx_clean.in_transaction is False
        raise RuntimeError("before_dml")

    with mgr.connection() as check:
        assert [r["id"] for r in check.execute("SELECT id FROM t_parent ORDER BY id").fetchall()] == [1, 10]

    before, after = mgr.vacuum_and_checkpoint_wal()
    assert before >= 0 and after >= 0


def _seed_campaign_with_turn1(repo: CantinaRepository, owner_id: str) -> tuple[str, str, str]:
    world = repo.create_world_from_draft(
        WorldWizardDraft(
            name="Composition World",
            global_rules=WorldGlobalRules(genre="Noir", tone="Taut", setting_overview="Harbor."),
            locations=[
                LocationNodeDraft(
                    key="dock", name="Dock", summary="Dock.", description="Dock.", is_starting_location=True
                )
            ],
            edges=[],
            lore_nodes=[],
        ),
        owner_id=owner_id,
    )
    char = seed_character(repo, owner_id=owner_id, world_id=world.id)
    camp = repo.create_campaign(name="Test Camp", world_id=world.id, character_id=char.id, owner_id=owner_id)
    root_id = camp.active_leaf_turn_id
    assert root_id is not None
    root = repo.get_turn_node(root_id)
    t1 = repo.save_turn_node(
        turn_id=f"t1_{camp.id}",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        user_message="Advance turn.",
        actor_id=root.actor_id,
        raw_prose="Rain falls over the dock.",
        cognition=root.cognition,
        pre_turn=root.pre_turn,
        world_snapshot=root.world_snapshot,
        character_state=root.character_state,
        recalled_items=[],
    )
    repo.checkout_turn_branch(camp.id, t1.id)
    return camp.id, root_id, t1.id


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

    camp_id, root_turn_id, t1_id = _seed_campaign_with_turn1(empty_repo, user.id)
    gm_chat = GmChatRepo(db)
    user_msg, asst_msg = gm_chat.append_gm_message_pair(
        campaign_id=camp_id,
        anchor_turn_id=t1_id,
        user_content="Check pacing",
        user_mentions=[],
        assistant_content="Steady tension.",
        sources=[],
    )
    all_gm = gm_chat.list_all_gm_messages(camp_id)
    branch_gm = gm_chat.list_gm_messages_for_branch(camp_id, {t1_id})
    assert [m["id"] for m in all_gm] == [user_msg.id, asst_msg.id]
    assert [m.id for m in branch_gm] == [user_msg.id, asst_msg.id]

    bundle_checks: list[bool] = []

    def _bundle_after_commit(cid: str, owner_id: str | None = None):
        with db.connection() as probe:
            bundle_checks.append(probe.in_transaction)
        return empty_repo.get_campaign_state_bundle(cid, owner_id=owner_id)

    chapters = ChaptersRepo(
        db,
        get_campaign=lambda cid, owner_id=None: empty_repo.get_campaign(cid, owner_id=owner_id),
        get_branch_turn_chain=lambda lid, campaign_id=None: empty_repo.get_branch_turn_chain(
            lid, campaign_id=campaign_id
        ),
        get_campaign_state_bundle=_bundle_after_commit,
    )
    created_chap, _bundle = chapters.create_campaign_chapter(
        camp_id, t1_id, owner_id=user.id, title="Opening", summary="Dock arrival", generate=False
    )
    assert created_chap.start_turn_id == root_turn_id
    assert bundle_checks == [False]


def test_themes_post_commit_unlink_and_shared_conn_atomicity(
    empty_repo: CantinaRepository,
) -> None:
    """Shared *_conn helpers borrow caller conn without closing, and unlink runs strictly post-commit."""
    user = empty_repo.create_user(username="conn_user")
    db = ConnectionManager(db_path=empty_repo.db_path, media_dir=empty_repo.media_dir)
    unlinked: list[tuple[str, int, int]] = []

    theme: ThemeConfig | None = None

    def _verify_committed_then_unlink(row: sqlite3.Row) -> None:
        with db.connection() as post_conn:
            theme_left = post_conn.execute(
                "SELECT COUNT(*) FROM user_themes WHERE id = ?", (deleted_theme_id,)
            ).fetchone()[0]
            asset_left = post_conn.execute(
                "SELECT COUNT(*) FROM media_assets WHERE id = ?", (str(row["id"]),)
            ).fetchone()[0]
        unlinked.append((str(row["id"]), int(theme_left), int(asset_left)))

    themes = ThemesRepo(db, unlink_asset_file=_verify_committed_then_unlink)

    theme_rec = themes.create_user_theme(user.id, name="Asset Theme", config=ThemeConfig())
    deleted_theme_id = theme_rec.id
    _ = theme
    themes.set_theme_background_asset(
        user.id,
        theme_rec.id,
        THEME_BACKGROUND_SLOTS[0],
        asset_id="asset_thm_1",
        filename="bg.webp",
        mime_type="image/webp",
        byte_size=128,
    )

    camp_id, _root_id, t1_id = _seed_campaign_with_turn1(empty_repo, user.id)
    branch_turns = empty_repo.get_branch_turn_chain(t1_id, campaign_id=camp_id)
    assert len(branch_turns) >= 2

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
        assert chapters.list_campaign_chapters_for_branch_conn(shared_conn, camp_id, branch_turns) == []
        # Caller connection stays open inside the same active transaction after non-empty *_conn query.
        assert shared_conn.in_transaction is True
        assert shared_conn.execute("SELECT 1").fetchone()[0] == 1
        shared_conn.execute(
            "DELETE FROM user_themes WHERE id = ? AND owner_id = ?", (theme_rec.id, user.id)
        )
        raise RuntimeError("abort_shared_txn")

    # Failed delete_user_theme DB trigger rolls back deletes and skips post-commit disk unlink.
    with db.transaction() as trig_conn:
        trig_conn.execute(
            """
            CREATE TRIGGER abort_media_asset_delete BEFORE DELETE ON media_assets
            BEGIN
                SELECT RAISE(ABORT, 'disk_unlink_must_not_run');
            END;
            """
        )
    with pytest.raises(sqlite3.IntegrityError, match="disk_unlink_must_not_run"):
        themes.delete_user_theme(user.id, theme_rec.id)
    assert themes.get_user_theme(user.id, theme_rec.id).name == "Asset Theme"
    assert unlinked == []

    with db.transaction() as trig_conn:
        trig_conn.execute("DROP TRIGGER abort_media_asset_delete")

    # Successful delete commits DB removal before triggering post-commit disk unlink.
    assert themes.delete_user_theme(user.id, theme_rec.id) is True
    assert unlinked == [("asset_thm_1", 0, 0)]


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
    assert len(CantinaRepository.__bases__) == 34  # 33 + CampaignAccessOverridesMixin
    assert len(mro) == 40  # 39 + CampaignAccessOverridesMixin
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
            src_params = [
                (k, p.kind, p.default)
                for k, p in inspect.signature(member).parameters.items()
                if k != "self"
            ]
            dst_params = [
                (k, p.kind, p.default)
                for k, p in inspect.signature(facade_fn).parameters.items()
                if k != "self"
            ]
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
    user_preset = empty_repo.create_prompt_preset(
        owner_id=user.id,
        name="User Settings Preset",
        prompts={**PRESET_FACTORY_DEFAULT_PROMPTS, preset_key: "Patched User Settings Prompt"},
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

    # Public ChaptersRepo call observes patched repo.get_campaign (active_leaf_turn_id=None -> boundary error).
    with pytest.raises(ChapterBoundaryConflictError, match="Turn #0"):
        empty_repo.validate_next_chapter_span("camp_fake", "turn_1")

    # Class-level CantinaRepository.get_campaign monkeypatch also reaches ChaptersRepo.
    monkeypatch.undo()
    monkeypatch.setattr(
        CantinaRepository,
        "get_campaign",
        lambda self, cid, owner_id=None: SimpleNamespace(
            id=cid,
            prompt_preset_id=custom_preset.id,
            active_leaf_turn_id=None,
        ),
    )
    with pytest.raises(ChapterBoundaryConflictError, match="Turn #0"):
        empty_repo.validate_next_chapter_span("camp_cls_fake", "turn_1")

    # Dynamic repo.get_user_model_settings monkeypatch reaches PromptPresetsRepo.resolve_effective_prompts.
    monkeypatch.setattr(
        empty_repo,
        "get_user_model_settings",
        lambda uid: UserModelSettingsPayload(active_prompt_preset_id=user_preset.id),
    )
    resolved_user = empty_repo.resolve_effective_prompts(user_id=user.id, is_admin=True)
    assert resolved_user[preset_key] == "Patched User Settings Prompt"
