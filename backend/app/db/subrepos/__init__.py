"""Composed domain sub-repositories and typed forwarding facade."""

from __future__ import annotations

from app.db.subrepos.admin_messages import AdminMessagesRepo
from app.db.subrepos.chapters import ChapterBoundaryConflictError, ChaptersRepo
from app.db.subrepos.chloromancer import ChloromancerRepo
from app.db.subrepos.facade import ComposedRepoFacade
from app.db.subrepos.gm_chat import GmChatRepo
from app.db.subrepos.notes import NotesRepo
from app.db.subrepos.prompt_presets import PromptPresetsRepo
from app.db.subrepos.system_prompts import SystemPromptsRepo
from app.db.subrepos.themes import ThemesRepo
from app.db.subrepos.user_model_settings import UserModelSettingsRepo
from app.db.subrepos.workspace_gm import WorkspaceGmRepo

__all__ = [
    "AdminMessagesRepo",
    "ChapterBoundaryConflictError",
    "ChaptersRepo",
    "ChloromancerRepo",
    "ComposedRepoFacade",
    "GmChatRepo",
    "NotesRepo",
    "PromptPresetsRepo",
    "SystemPromptsRepo",
    "ThemesRepo",
    "UserModelSettingsRepo",
    "WorkspaceGmRepo",
]
