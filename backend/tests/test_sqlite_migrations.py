"""Tests for the SQLite migration registry and decomposed legacy reconcilers."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys

import pytest

from app.db.migrations import (
    BASELINE_VERSION,
    MigrationContext,
    MigrationSpec,
    apply_pending_migrations,
    discover_migrations,
)
from app.db.migrations import legacy_media
from app.db.repository import CantinaRepository
from tests.factories import seed_character, seed_linear_world, seed_user


def _make_repo(tmp_path: Path, name: str = "test.db") -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / name), media_dir=str(media_dir))
    repo.init_db()
    return repo


def test_fresh_init_stamps_baseline_once_and_creates_legacy_indexes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    # Second init_db must stay completely idempotent
    repo.init_db()

    with sqlite3.connect(repo.db_path) as conn:
        rows = conn.execute("SELECT version, name FROM schema_migrations ORDER BY version").fetchall()
        expected = [(BASELINE_VERSION, "legacy_baseline")] + [
            (m.version, m.name) for m in discover_migrations()
        ]
        assert rows == expected

        indexes = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
    expected_indexes = {
        "idx_worlds_owner",
        "idx_worlds_owner_seed",
        "idx_characters_owner",
        "idx_characters_owner_seed",
        "idx_campaigns_owner",
        "idx_campaigns_persona",
    }
    assert expected_indexes <= indexes


def test_apply_pending_migrations_orders_runs_once_and_rolls_back_on_error(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path)
    executed: list[str] = []

    def _m1(ctx: MigrationContext) -> None:
        executed.append("0001")
        ctx.conn.execute("CREATE TABLE custom_notes (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
        ctx.conn.execute("INSERT INTO custom_notes (id, body) VALUES ('n1', 'hello')")

    def _m2_fk_rebuild(ctx: MigrationContext) -> None:
        executed.append("0002")
        ctx.conn.commit()
        ctx.conn.execute("PRAGMA foreign_keys = OFF;")
        try:
            ctx.conn.execute("BEGIN IMMEDIATE;")
            ctx.conn.execute("CREATE TABLE custom_notes_new (id TEXT PRIMARY KEY, body TEXT NOT NULL, v INTEGER NOT NULL DEFAULT 2)")
            ctx.conn.execute("INSERT INTO custom_notes_new (id, body) SELECT id, body FROM custom_notes")
            ctx.conn.execute("DROP TABLE custom_notes")
            ctx.conn.execute("ALTER TABLE custom_notes_new RENAME TO custom_notes")
            ctx.conn.commit()
        except Exception:
            ctx.conn.rollback()
            raise
        finally:
            ctx.conn.execute("PRAGMA foreign_keys = ON;")

    specs = [
        MigrationSpec(version="0002_rebuild", name="rebuild_notes", up=_m2_fk_rebuild, transactional=False),
        MigrationSpec(version="0001_create", name="create_notes", up=_m1, transactional=True),
    ]

    conn = repo._connect()
    try:
        ctx = MigrationContext(conn=conn, media_dir=Path(repo.media_dir))
        applied = apply_pending_migrations(ctx, migrations=specs)
        assert applied == ["0001_create", "0002_rebuild"]
        assert executed == ["0001", "0002"]

        # Running again is a no-op
        assert apply_pending_migrations(ctx, migrations=specs) == []
        assert executed == ["0001", "0002"]

        # Failing transactional migration rolls back DDL/DML and does not stamp schema_migrations
        def _m3_fail(fail_ctx: MigrationContext) -> None:
            fail_ctx.conn.execute("INSERT INTO custom_notes (id, body, v) VALUES ('n2', 'bad', 2)")
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            apply_pending_migrations(
                ctx,
                migrations=[
                    *specs,
                    MigrationSpec(version="0003_fail", name="failing", up=_m3_fail, transactional=True),
                ],
            )
        versions = [
            r["version"]
            for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
        ]
        expected_versions = sorted(
            [BASELINE_VERSION, *(m.version for m in discover_migrations()), "0001_create", "0002_rebuild"]
        )
        assert versions == expected_versions
        note_ids = [r["id"] for r in conn.execute("SELECT id FROM custom_notes").fetchall()]
        assert note_ids == ["n1"]
    finally:
        conn.close()


def test_apply_pending_migrations_rejects_duplicate_versions(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    conn = repo._connect()
    try:
        ctx = MigrationContext(conn=conn, media_dir=Path(repo.media_dir))
        dup = [
            MigrationSpec(version="0001_a", name="a", up=lambda _c: None),
            MigrationSpec(version="0001_a", name="b", up=lambda _c: None),
        ]
        with pytest.raises(ValueError, match="Duplicate migration version"):
            apply_pending_migrations(ctx, migrations=dup)
    finally:
        conn.close()


def test_discover_migrations_sorts_and_rejects_duplicates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pkg_dir = tmp_path / "fake_mig_versions"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "m0002_second.py").write_text(
        "from app.db.migrations.registry import MigrationSpec\n"
        "MIGRATION = MigrationSpec(version='0002_second', name='second', up=lambda c: None)\n",
        encoding="utf-8",
    )
    (pkg_dir / "m0001_first.py").write_text(
        "from app.db.migrations.registry import MigrationSpec\n"
        "MIGRATION = MigrationSpec(version='0001_first', name='first', up=lambda c: None)\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))

    specs = discover_migrations("fake_mig_versions")
    assert [s.version for s in specs] == ["0001_first", "0002_second"]

    (pkg_dir / "m0003_dup.py").write_text(
        "from app.db.migrations.registry import MigrationSpec\n"
        "MIGRATION = MigrationSpec(version='0001_first', name='dup', up=lambda c: None)\n",
        encoding="utf-8",
    )
    sys.modules.pop("fake_mig_versions.m0003_dup", None)
    with pytest.raises(ValueError, match="Duplicate migration version"):
        discover_migrations("fake_mig_versions")


def test_visited_location_backfill_only_runs_when_column_newly_added(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    world, locs = seed_linear_world(repo, owner_id=user.id, names=("Main Floor", "Backroom Clinic"))
    char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Vesper")
    camp = repo.create_campaign(
        name="Unvisited Room Test",
        world_id=world.id,
        character_id=char.id,
        owner_id=user.id,
        character_locations={char.id: locs[1].id},
        start_focus="world",
    )

    assert camp.active_leaf_turn_id is not None
    # Turn 0 must only include locs[0], NOT off-screen locs[1], across repeat init_db calls
    leaf_before = repo.get_turn_node(camp.active_leaf_turn_id)
    assert leaf_before is not None
    assert leaf_before.world_snapshot.visited_location_ids == [locs[0].id]

    repo.init_db()
    leaf_after_repeat = repo.get_turn_node(camp.active_leaf_turn_id)
    assert leaf_after_repeat is not None
    assert leaf_after_repeat.world_snapshot.visited_location_ids == [locs[0].id]

    # Simulate legacy DB lacking visited_location_ids_json: rebuild table without it, then re-init
    with sqlite3.connect(repo.db_path) as conn:
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.execute("ALTER TABLE world_state_snapshots RENAME TO world_state_snapshots_old")
        conn.execute(
            """
            CREATE TABLE world_state_snapshots (
                turn_id TEXT PRIMARY KEY,
                world_timestamp TEXT NOT NULL,
                active_location_id TEXT NOT NULL,
                scene_flags_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO world_state_snapshots (turn_id, world_timestamp, active_location_id, scene_flags_json)
            SELECT turn_id, world_timestamp, active_location_id, scene_flags_json
            FROM world_state_snapshots_old
            """
        )
        conn.execute("DROP TABLE world_state_snapshots_old")
        conn.commit()
        conn.execute("PRAGMA foreign_keys = ON;")

    repo.init_db()
    leaf_migrated = repo.get_turn_node(camp.active_leaf_turn_id)
    assert leaf_migrated is not None
    assert set(leaf_migrated.world_snapshot.visited_location_ids) == {
        locs[0].id,
        locs[1].id,
    }


def test_legacy_media_migration_preserves_source_files_if_commit_fails(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    world, _ = seed_linear_world(repo, owner_id=user.id)
    char = seed_character(repo, owner_id=user.id, world_id=world.id, name="MediaChar")

    legacy_dir = Path(repo.media_dir) / "characters" / char.id / "portraits"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_file = legacy_dir / "neutral.webp"
    legacy_file.write_bytes(b"RIFFwebpbytes")
    legacy_url = f"/api/media/characters/{char.id}/portraits/neutral.webp"

    with sqlite3.connect(repo.db_path) as conn:
        conn.execute(
            "UPDATE characters SET portraits_json = ? WHERE id = ?",
            (json.dumps({"neutral": legacy_url}), char.id),
        )
        conn.commit()

    class _FailingCommitConn:
        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner

        def execute(self, *args: object, **kwargs: object) -> sqlite3.Cursor:
            return self._inner.execute(*args, **kwargs)  # type: ignore[arg-type]

        def commit(self) -> None:
            raise sqlite3.OperationalError("simulated disk commit failure")

    raw_conn = repo._connect()
    try:
        failing_ctx = MigrationContext(
            conn=_FailingCommitConn(raw_conn),  # type: ignore[arg-type]
            media_dir=Path(repo.media_dir),
        )
        with pytest.raises(sqlite3.OperationalError, match="simulated disk commit failure"):
            legacy_media.migrate_to_unified_media_assets(failing_ctx)
        assert legacy_file.is_file()
    finally:
        raw_conn.rollback()
        raw_conn.close()


def test_apply_pending_migrations_works_without_row_factory_and_rejects_reserved_versions(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path)
    raw_conn = sqlite3.connect(repo.db_path)
    try:
        ctx = MigrationContext(conn=raw_conn, media_dir=Path(repo.media_dir))
        with pytest.raises(ValueError, match="Reserved migration version"):
            apply_pending_migrations(
                ctx,
                migrations=[MigrationSpec(version=BASELINE_VERSION, name="dup", up=lambda _c: None)],
            )
        with pytest.raises(ValueError, match="non-empty"):
            apply_pending_migrations(
                ctx,
                migrations=[MigrationSpec(version="   ", name="blank", up=lambda _c: None)],
            )

        expected_count = str(1 + len(discover_migrations()))
        ran: list[str] = []
        applied = apply_pending_migrations(
            ctx,
            migrations=[
                MigrationSpec(
                    version="0001_plain_conn",
                    name="plain_conn",
                    up=lambda c: ran.append(c.conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0].__str__()),
                )
            ],
        )
        assert applied == ["0001_plain_conn"]
        assert ran == [expected_count]
        # Second call skips already applied version using tuple rows
        assert (
            apply_pending_migrations(
                ctx,
                migrations=[MigrationSpec(version="0001_plain_conn", name="plain_conn", up=lambda _c: ran.append("x"))],
            )
            == []
        )
        assert ran == [expected_count]
    finally:
        raw_conn.close()


def test_world_media_migration_preserves_source_files_if_commit_fails(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo)
    wm_dir = Path(repo.media_dir) / "world_media" / "images"
    wm_dir.mkdir(parents=True, exist_ok=True)
    legacy_wm_file = wm_dir / "scene.webp"
    legacy_wm_file.write_bytes(b"RIFFworld")

    with sqlite3.connect(repo.db_path) as conn:
        conn.execute(
            """
            CREATE TABLE world_media (
                id TEXT PRIMARY KEY,
                owner_id TEXT NULL,
                media_type TEXT NOT NULL,
                filename TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                mime_type TEXT NOT NULL,
                byte_size INTEGER NOT NULL DEFAULT 0,
                is_public INTEGER NOT NULL DEFAULT 0,
                seed_key TEXT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO world_media (id, owner_id, media_type, filename, label, mime_type, byte_size, is_public, seed_key, created_at)
            VALUES ('wm_1', ?, 'image', 'scene.webp', 'Scene', 'image/webp', 9, 0, NULL, '2026-01-01T00:00:00Z')
            """,
            (user.id,),
        )
        conn.commit()

    class _FailFinalCommitConn:
        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner
            self.commits = 0

        def execute(self, *args: object, **kwargs: object) -> sqlite3.Cursor:
            return self._inner.execute(*args, **kwargs)  # type: ignore[arg-type]

        def commit(self) -> None:
            self.commits += 1
            if self.commits >= 2:
                raise sqlite3.OperationalError("simulated world_media commit failure")
            self._inner.commit()

        def rollback(self) -> None:
            self._inner.rollback()

    raw_conn = repo._connect()
    try:
        with pytest.raises(sqlite3.OperationalError, match="simulated world_media commit failure"):
            legacy_media._migrate_legacy_world_media_table(
                _FailFinalCommitConn(raw_conn),  # type: ignore[arg-type]
                Path(repo.media_dir),
            )
        assert legacy_wm_file.is_file()
    finally:
        raw_conn.close()
