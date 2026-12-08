"""Shared SQLite connection lifecycle and transaction Unit-of-Work manager."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path


class ConnectionManager:
    """Shared SQLite connection, transaction, and WAL maintenance coordinator."""

    def __init__(
        self,
        db_path: str,
        media_dir: str | None = None,
        *,
        connect_fn: Callable[[], sqlite3.Connection] | None = None,
    ) -> None:
        self.db_path = db_path
        self.media_dir = media_dir or str(Path(db_path).resolve().parent / "data" / "media")
        self._connect_fn = connect_fn

    def open_raw_connection(self) -> sqlite3.Connection:
        """Open a SQLite connection configured with CyberCantina PRAGMAs."""
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        return conn

    def connect(self) -> sqlite3.Connection:
        """Open a SQLite connection, honoring any injected/monkeypatched connect_fn."""
        if self._connect_fn is not None:
            return self._connect_fn()
        return self.open_raw_connection()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a SQLite connection and guarantee it is closed on exit."""
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        """Yield a SQLite connection inside a transaction, committing or rolling back atomically."""
        conn = self.connect()
        try:
            if immediate:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def vacuum_and_checkpoint_wal(self) -> tuple[int, int]:
        """Truncate the WAL and run VACUUM to reclaim freed SQLite pages on disk.

        Returns ``(bytes_before, bytes_after)`` of the primary database file.
        """
        db_file = Path(self.db_path)
        bytes_before = db_file.stat().st_size if db_file.exists() else 0
        conn = sqlite3.connect(self.db_path, timeout=30.0, isolation_level=None)
        try:
            conn.execute("PRAGMA busy_timeout = 10000;")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            conn.execute("VACUUM;")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        finally:
            conn.close()
        bytes_after = db_file.stat().st_size if db_file.exists() else 0
        return bytes_before, bytes_after
