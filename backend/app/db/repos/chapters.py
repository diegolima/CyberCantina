"""Compatibility shim preserving ``ChapterBoundaryConflictError`` import path."""

from __future__ import annotations

from app.db.subrepos.chapters import ChapterBoundaryConflictError

__all__ = ["ChapterBoundaryConflictError"]
