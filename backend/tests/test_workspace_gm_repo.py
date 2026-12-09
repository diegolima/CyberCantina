"""Tests for WorkspaceGmRepo persistence, m0004 migration, and user reset cleanup."""

from __future__ import annotations

from pathlib import Path
import sqlite3

from app.db.migrations import discover_migrations
from app.db.migrations.versions import m0004_workspace_gm_messages as m0004
from app.db.repository import CantinaRepository
from app.schemas.workspace_gm import (
    WorkspaceGmActiveContext,
    WorkspaceGmMentionRef,
    WorkspaceGmSourceRef,
)
from tests.factories import seed_user


def _make_repo(tmp_path: Path, name: str = "wgm.db") -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / name), media_dir=str(media_dir))
    repo.init_db()
    return repo


def test_m0004_migration_creates_workspace_gm_messages_on_legacy_db(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "legacy_m0004.db")
    versions = [m.version for m in discover_migrations()]
    assert m0004.MIGRATION.version in versions

    with sqlite3.connect(repo.db_path) as conn:
        conn.execute("DROP TABLE workspace_gm_messages")
        conn.execute("DELETE FROM schema_migrations WHERE version = ?", (m0004.MIGRATION.version,))
        conn.commit()

    repo.init_db()
    with sqlite3.connect(repo.db_path) as conn:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='workspace_gm_messages'"
        ).fetchone()
        assert row is not None
        mig_row = conn.execute(
            "SELECT version FROM schema_migrations WHERE version = ?",
            (m0004.MIGRATION.version,),
        ).fetchone()
        assert mig_row is not None


def test_workspace_gm_repo_crud_isolation_and_reset_cleanup(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    seed_user(repo, username="alice", user_id="u_alice")
    seed_user(repo, username="bob", user_id="u_bob")

    ctx = WorkspaceGmActiveContext(kind="world", id="w_1", label="Night Harbor")
    mentions = [WorkspaceGmMentionRef(kind="character", id="c_1", label="Vesper")]
    sources = [WorkspaceGmSourceRef(kind="mechanic", id="gm-neuromancer", label="GM Talk (Neuromancer)")]

    u_msg1, a_msg1 = repo.append_workspace_gm_message_pair(
        "u_alice",
        "Summarize @Vesper",
        ctx,
        mentions,
        "Vesper is a covert courier.",
        sources,
    )
    u_msg2, a_msg2 = repo.append_workspace_gm_message_pair(
        "u_alice",
        "Any other details?",
        None,
        [],
        "She works the docks.",
        [],
    )
    repo.append_workspace_gm_message_pair(
        "u_bob",
        "Bob question",
        None,
        [],
        "Bob reply",
        [],
    )

    alice_msgs = repo.list_workspace_gm_messages("u_alice")
    assert [m.id for m in alice_msgs] == [u_msg1.id, a_msg1.id, u_msg2.id, a_msg2.id]
    assert alice_msgs[0].active_context == ctx
    assert alice_msgs[0].mentions == mentions
    assert alice_msgs[1].sources == sources

    bob_msgs = repo.list_workspace_gm_messages("u_bob")
    assert len(bob_msgs) == 2

    # reset_user_data keeps the user row intact and must still wipe workspace_gm_messages
    repo.reset_user_data("u_alice")
    assert repo.list_workspace_gm_messages("u_alice") == []
    assert len(repo.list_workspace_gm_messages("u_bob")) == 2

    deleted = repo.clear_workspace_gm_messages("u_bob")
    assert deleted == 2
    assert repo.list_workspace_gm_messages("u_bob") == []
