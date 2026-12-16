"""Explicit typed forwarding facade delegating composed sub-repository methods."""

from __future__ import annotations

import sqlite3
from typing import Any, Literal

from app.db.subrepos.admin_messages import AdminMessagesRepo
from app.db.subrepos.chapters import ChaptersRepo
from app.db.subrepos.chloromancer import ChloromancerRepo
from app.db.subrepos.gm_chat import GmChatRepo
from app.db.subrepos.notes import NotesRepo
from app.db.subrepos.prompt_presets import PromptPresetsRepo
from app.db.subrepos.system_prompts import SystemPromptsRepo
from app.db.subrepos.themes import ThemesRepo
from app.db.subrepos.user_model_settings import UserModelSettingsRepo
from app.db.subrepos.workspace_gm import WorkspaceGmRepo
from app.schemas.auth import UserModelSettingsPayload
from app.schemas.chapter import (
    CampaignChapterRecord,
    ChapterLengthPreset,
    ChapterMergeDirection,
    ChapterPovMode,
    ChapterStatus,
)
from app.schemas.gm import (
    GmChapterChangeItem,
    GmChapterProposal,
    GmCharacterProposal,
    GmCharacterProposalDraft,
    GmChatMessage,
    GmCodexProposal,
    GmCodexProposalStatus,
    GmMentionRef,
    GmMovementPlanProposalDraft,
    GmMovementProposal,
    GmSourceRef,
    GmSpatialAccessChangeItem,
    GmSpatialAccessProposal,
    GmSpatialAccessProposalStatus,
)
from app.schemas.note import UserNoteRecord
from app.schemas.prompt import PromptPresetRecord, SystemPromptOverrideRecord
from app.schemas.theme import ThemeBackgroundSlot, ThemeConfig, ThemeRecord
from app.schemas.turn import CampaignStateBundle, TurnNodeRecord
from app.schemas.world import WorldLoreNodeDraft
from app.schemas.workspace_gm import (
    WorkspaceGmActiveContext,
    WorkspaceGmMentionRef,
    WorkspaceGmMessage,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)


class ComposedRepoFacade:
    """Explicit typed forwarding methods for Wave 1 composed domain sub-repositories."""

    chloromancer: ChloromancerRepo
    system_prompts: SystemPromptsRepo
    user_model_settings: UserModelSettingsRepo
    notes: NotesRepo
    admin_messages: AdminMessagesRepo
    gm_chat: GmChatRepo
    workspace_gm: WorkspaceGmRepo
    themes: ThemesRepo
    prompt_presets: PromptPresetsRepo
    chapters: ChaptersRepo

    # ------------------------------------------------------------------ Chloromancer
    def record_chloromancer_run(
        self,
        *,
        job_id: str,
        trigger: str,
        started_at: str,
        finished_at: str | None = None,
        status: str,
        items_affected: int = 0,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self.chloromancer.record_chloromancer_run(
            job_id=job_id,
            trigger=trigger,
            started_at=started_at,
            finished_at=finished_at,
            status=status,
            items_affected=items_affected,
            details=details,
        )

    def list_chloromancer_runs(
        self, *, job_id: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        return self.chloromancer.list_chloromancer_runs(job_id=job_id, limit=limit)

    # ------------------------------------------------------------------ System Prompts
    def list_system_prompt_overrides(self) -> dict[str, SystemPromptOverrideRecord]:
        return self.system_prompts.list_system_prompt_overrides()

    def get_system_prompt_override(self, prompt_key: str) -> SystemPromptOverrideRecord | None:
        return self.system_prompts.get_system_prompt_override(prompt_key)

    def has_system_prompt_override(self, prompt_key: str) -> bool:
        return self.system_prompts.has_system_prompt_override(prompt_key)

    def upsert_system_prompt_override(
        self, prompt_key: str, template: str, *, updated_by: str | None = None
    ) -> SystemPromptOverrideRecord | None:
        return self.system_prompts.upsert_system_prompt_override(
            prompt_key, template, updated_by=updated_by
        )

    def delete_system_prompt_override(self, prompt_key: str) -> bool:
        return self.system_prompts.delete_system_prompt_override(prompt_key)

    def reset_all_system_prompt_overrides(self) -> int:
        return self.system_prompts.reset_all_system_prompt_overrides()

    # ------------------------------------------------------------------ User Model Settings
    def get_user_model_settings_with_meta(
        self, user_id: str
    ) -> tuple[UserModelSettingsPayload | None, str | None]:
        return self.user_model_settings.get_user_model_settings_with_meta(user_id)

    def get_user_model_settings(self, user_id: str) -> UserModelSettingsPayload | None:
        return self.user_model_settings.get_user_model_settings(user_id)

    def save_user_model_settings(
        self, user_id: str, payload: UserModelSettingsPayload
    ) -> UserModelSettingsPayload:
        return self.user_model_settings.save_user_model_settings(user_id, payload)

    def delete_user_model_settings(self, user_id: str) -> None:
        self.user_model_settings.delete_user_model_settings(user_id)

    # ------------------------------------------------------------------ Notes
    def list_user_notes(self, owner_id: str) -> list[UserNoteRecord]:
        return self.notes.list_user_notes(owner_id)

    def get_user_note(self, note_id: str, owner_id: str) -> UserNoteRecord | None:
        return self.notes.get_user_note(note_id, owner_id)

    def create_user_note(
        self,
        *,
        owner_id: str,
        title: str = "",
        content: str = "",
        tags: list[str] | None = None,
        is_starred: bool = False,
        note_id: str | None = None,
    ) -> UserNoteRecord:
        return self.notes.create_user_note(
            owner_id=owner_id,
            title=title,
            content=content,
            tags=tags,
            is_starred=is_starred,
            note_id=note_id,
        )

    def update_user_note(
        self,
        note_id: str,
        owner_id: str,
        *,
        title: str | None = None,
        content: str | None = None,
        tags: list[str] | None = None,
        is_starred: bool | None = None,
    ) -> UserNoteRecord | None:
        return self.notes.update_user_note(
            note_id, owner_id, title=title, content=content, tags=tags, is_starred=is_starred
        )

    def delete_user_note(self, note_id: str, owner_id: str) -> bool:
        return self.notes.delete_user_note(note_id, owner_id)

    # ------------------------------------------------------------------ Admin Messages
    def list_active_admin_messages(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        return self.admin_messages.list_active_admin_messages(now_iso)

    def list_archived_admin_messages(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        return self.admin_messages.list_archived_admin_messages(now_iso)

    def list_visible_admin_messages(
        self, placement_target: Literal["login", "home"], now_iso: str | None = None
    ) -> list[dict[str, Any]]:
        return self.admin_messages.list_visible_admin_messages(placement_target, now_iso)

    def get_admin_message(
        self, message_id: str, now_iso: str | None = None
    ) -> dict[str, Any] | None:
        return self.admin_messages.get_admin_message(message_id, now_iso)

    def create_admin_message(
        self,
        *,
        placement: str,
        title: str,
        message: str,
        urgency: str = "info",
        dismissable: bool = True,
        starts_at: str | None = None,
        expires_at: str | None = None,
        now_iso: str | None = None,
    ) -> dict[str, Any]:
        return self.admin_messages.create_admin_message(
            placement=placement,
            title=title,
            message=message,
            urgency=urgency,
            dismissable=dismissable,
            starts_at=starts_at,
            expires_at=expires_at,
            now_iso=now_iso,
        )

    def update_admin_message(
        self,
        message_id: str,
        *,
        placement: str,
        title: str,
        message: str,
        urgency: str,
        dismissable: bool,
        starts_at: str | None,
        expires_at: str | None,
        now_iso: str | None = None,
    ) -> dict[str, Any] | None:
        return self.admin_messages.update_admin_message(
            message_id,
            placement=placement,
            title=title,
            message=message,
            urgency=urgency,
            dismissable=dismissable,
            starts_at=starts_at,
            expires_at=expires_at,
            now_iso=now_iso,
        )

    def soft_delete_admin_message(self, message_id: str, now_iso: str | None = None) -> bool:
        return self.admin_messages.soft_delete_admin_message(message_id, now_iso)

    def reorder_admin_messages(
        self, *, urgency: str, ordered_ids: list[str], now_iso: str | None = None
    ) -> list[dict[str, Any]]:
        return self.admin_messages.reorder_admin_messages(
            urgency=urgency, ordered_ids=ordered_ids, now_iso=now_iso
        )

    def purge_expired_and_deleted_admin_messages(self, cutoff_iso: str) -> dict[str, int]:
        return self.admin_messages.purge_expired_and_deleted_admin_messages(cutoff_iso)

    # ------------------------------------------------------------------ GM Chat
    def list_gm_messages_for_branch(
        self, campaign_id: str, valid_turn_ids: set[str] | list[str]
    ) -> list[GmChatMessage]:
        return self.gm_chat.list_gm_messages_for_branch(campaign_id, valid_turn_ids)

    def get_gm_message(self, campaign_id: str, message_id: str) -> GmChatMessage | None:
        return self.gm_chat.get_gm_message(campaign_id, message_id)

    def append_gm_message_pair(
        self,
        campaign_id: str,
        anchor_turn_id: str | None,
        user_content: str,
        user_mentions: list[GmMentionRef],
        assistant_content: str,
        sources: list[GmSourceRef],
        assistant_proposals: list[GmCodexProposal] | None = None,
        assistant_movement_proposals: list[GmMovementProposal] | None = None,
        assistant_chapter_proposals: list[GmChapterProposal] | None = None,
        assistant_spatial_access_proposals: list[GmSpatialAccessProposal] | None = None,
        assistant_character_proposals: list[GmCharacterProposal] | None = None,
    ) -> tuple[GmChatMessage, GmChatMessage]:
        return self.gm_chat.append_gm_message_pair(
            campaign_id, anchor_turn_id, user_content, user_mentions, assistant_content, sources,
            assistant_proposals=assistant_proposals,
            assistant_movement_proposals=assistant_movement_proposals,
            assistant_chapter_proposals=assistant_chapter_proposals,
            assistant_spatial_access_proposals=assistant_spatial_access_proposals,
            assistant_character_proposals=assistant_character_proposals,
        )

    def attach_gm_message_proposal(
        self, campaign_id: str, message_id: str, proposal: GmCodexProposal
    ) -> GmChatMessage:
        return self.gm_chat.attach_gm_message_proposal(campaign_id, message_id, proposal)

    def update_gm_proposal_status(
        self,
        campaign_id: str,
        proposal_id: str,
        status: GmCodexProposalStatus,
        *,
        saved_lore_id: str | None = None,
        replace_lore_id: str | None = None,
        final_draft: WorldLoreNodeDraft | None = None,
    ) -> GmCodexProposal | None:
        return self.gm_chat.update_gm_proposal_status(
            campaign_id,
            proposal_id,
            status,
            saved_lore_id=saved_lore_id,
            replace_lore_id=replace_lore_id,
            final_draft=final_draft,
        )

    def clear_gm_messages_for_branch(
        self, campaign_id: str, valid_turn_ids: set[str] | list[str]
    ) -> int:
        return self.gm_chat.clear_gm_messages_for_branch(campaign_id, valid_turn_ids)

    def get_gm_movement_proposal(
        self,
        campaign_id: str,
        proposal_id: str,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
    ) -> tuple[str, GmMovementProposal] | None:
        return self.gm_chat.get_gm_movement_proposal(
            campaign_id, proposal_id, valid_turn_ids=valid_turn_ids
        )

    def update_gm_movement_proposal_status(
        self,
        campaign_id: str,
        proposal_id: str,
        status: GmCodexProposalStatus,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
        final_draft: GmMovementPlanProposalDraft | None = None,
        expected_status: GmCodexProposalStatus | None = None,
    ) -> GmMovementProposal | None:
        return self.gm_chat.update_gm_movement_proposal_status(
            campaign_id,
            proposal_id,
            status,
            valid_turn_ids=valid_turn_ids,
            final_draft=final_draft,
            expected_status=expected_status,
        )

    def get_gm_chapter_proposal(
        self,
        campaign_id: str,
        proposal_id: str,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
    ) -> tuple[str, GmChapterProposal] | None:
        return self.gm_chat.get_gm_chapter_proposal(
            campaign_id, proposal_id, valid_turn_ids=valid_turn_ids
        )

    def update_gm_chapter_proposal_status(
        self,
        campaign_id: str,
        proposal_id: str,
        status: GmCodexProposalStatus,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
        final_changes: list[GmChapterChangeItem] | None = None,
        expected_status: GmCodexProposalStatus | None = None,
    ) -> GmChapterProposal | None:
        return self.gm_chat.update_gm_chapter_proposal_status(
            campaign_id,
            proposal_id,
            status,
            valid_turn_ids=valid_turn_ids,
            final_changes=final_changes,
            expected_status=expected_status,
        )

    def get_gm_spatial_access_proposal(
        self,
        campaign_id: str,
        proposal_id: str,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
    ) -> tuple[str, GmSpatialAccessProposal] | None:
        return self.gm_chat.get_gm_spatial_access_proposal(
            campaign_id, proposal_id, valid_turn_ids=valid_turn_ids
        )

    def update_gm_spatial_access_proposal_status(
        self,
        campaign_id: str,
        proposal_id: str,
        status: GmSpatialAccessProposalStatus,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
        final_changes: list[GmSpatialAccessChangeItem] | None = None,
        expected_status: GmSpatialAccessProposalStatus | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> GmSpatialAccessProposal | None:
        return self.gm_chat.update_gm_spatial_access_proposal_status(
            campaign_id,
            proposal_id,
            status,
            valid_turn_ids=valid_turn_ids,
            final_changes=final_changes,
            expected_status=expected_status,
            conn=conn,
        )

    def get_gm_character_proposal(
        self, campaign_id: str, proposal_id: str, *, valid_turn_ids: set[str] | list[str] | None = None
    ) -> tuple[str, GmCharacterProposal] | None:
        return self.gm_chat.get_gm_character_proposal(campaign_id, proposal_id, valid_turn_ids=valid_turn_ids)

    def update_gm_character_proposal_status(
        self, campaign_id: str, proposal_id: str, status: GmCodexProposalStatus, *,
        valid_turn_ids: set[str] | list[str] | None = None, final_draft: GmCharacterProposalDraft | None = None,
        created_character_id: str | None = None, duplicate_name_warning: str | None = None,
        resolved_at: str | None = None, expected_status: GmCodexProposalStatus | None = None,
    ) -> GmCharacterProposal | None:
        return self.gm_chat.update_gm_character_proposal_status(
            campaign_id, proposal_id, status, valid_turn_ids=valid_turn_ids,
            final_draft=final_draft, created_character_id=created_character_id,
            duplicate_name_warning=duplicate_name_warning, resolved_at=resolved_at, expected_status=expected_status,
        )

    def list_all_gm_messages(self, campaign_id: str) -> list[dict[str, Any]]:
        return self.gm_chat.list_all_gm_messages(campaign_id)

    # ------------------------------------------------------------------ Workspace GM
    def list_workspace_gm_messages(
        self, user_id: str, *, limit: int = 100
    ) -> list[WorkspaceGmMessage]:
        return self.workspace_gm.list_workspace_gm_messages(user_id, limit=limit)

    def get_workspace_gm_message(
        self, user_id: str, message_id: str
    ) -> WorkspaceGmMessage | None:
        return self.workspace_gm.get_workspace_gm_message(user_id, message_id)

    def append_workspace_gm_message_pair(
        self,
        user_id: str,
        user_content: str,
        active_context: WorkspaceGmActiveContext | None,
        user_mentions: list[WorkspaceGmMentionRef],
        assistant_content: str,
        sources: list[WorkspaceGmSourceRef],
        assistant_proposals: list[WorkspaceGmProposal] | None = None,
    ) -> tuple[WorkspaceGmMessage, WorkspaceGmMessage]:
        return self.workspace_gm.append_workspace_gm_message_pair(
            user_id,
            user_content,
            active_context,
            user_mentions,
            assistant_content,
            sources,
            assistant_proposals=assistant_proposals,
        )

    def update_workspace_gm_message_proposals(
        self,
        user_id: str,
        message_id: str,
        proposals: list[WorkspaceGmProposal],
    ) -> WorkspaceGmMessage | None:
        return self.workspace_gm.update_workspace_gm_message_proposals(
            user_id, message_id, proposals
        )

    def clear_workspace_gm_messages(self, user_id: str) -> int:
        return self.workspace_gm.clear_workspace_gm_messages(user_id)

    # ------------------------------------------------------------------ Themes
    def count_theme_asset_references(
        self, owner_id: str, asset_id: str, *, conn: sqlite3.Connection | None = None
    ) -> int:
        return self.themes.count_theme_asset_references(owner_id, asset_id, conn=conn)

    def get_active_theme_id(self, user_id: str) -> str:
        return self.themes.get_active_theme_id(user_id)

    def list_user_themes(self, user_id: str) -> list[ThemeRecord]:
        return self.themes.list_user_themes(user_id)

    def get_user_theme(self, user_id: str, theme_id: str) -> ThemeRecord:
        return self.themes.get_user_theme(user_id, theme_id)

    def set_active_theme_id(self, user_id: str, theme_id: str) -> str:
        return self.themes.set_active_theme_id(user_id, theme_id)

    def create_user_theme(
        self,
        user_id: str,
        *,
        name: str,
        description: str = "",
        config: ThemeConfig,
        activate: bool = False,
        theme_id: str | None = None,
    ) -> ThemeRecord:
        return self.themes.create_user_theme(
            user_id,
            name=name,
            description=description,
            config=config,
            activate=activate,
            theme_id=theme_id,
        )

    def duplicate_theme(
        self,
        user_id: str,
        source_theme_id: str,
        *,
        name: str | None = None,
        activate: bool = False,
    ) -> ThemeRecord:
        return self.themes.duplicate_theme(user_id, source_theme_id, name=name, activate=activate)

    def update_user_theme(
        self,
        user_id: str,
        theme_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        config: ThemeConfig | None = None,
        allow_asset_replace: bool = False,
    ) -> ThemeRecord:
        return self.themes.update_user_theme(
            user_id,
            theme_id,
            name=name,
            description=description,
            config=config,
            allow_asset_replace=allow_asset_replace,
        )

    def delete_user_theme(self, user_id: str, theme_id: str) -> bool:
        return self.themes.delete_user_theme(user_id, theme_id)

    def set_theme_background_asset(
        self,
        user_id: str,
        theme_id: str,
        slot: ThemeBackgroundSlot,
        *,
        asset_id: str,
        filename: str,
        mime_type: str,
        byte_size: int,
    ) -> ThemeRecord:
        return self.themes.set_theme_background_asset(
            user_id,
            theme_id,
            slot,
            asset_id=asset_id,
            filename=filename,
            mime_type=mime_type,
            byte_size=byte_size,
        )

    def clear_theme_background_asset(
        self, user_id: str, theme_id: str, slot: ThemeBackgroundSlot
    ) -> ThemeRecord:
        return self.themes.clear_theme_background_asset(user_id, theme_id, slot)

    # ------------------------------------------------------------------ Prompt Presets
    def list_prompt_presets(
        self, user_id: str | None = None, *, disallowed_categories: set[str] | None = None
    ) -> list[PromptPresetRecord]:
        return self.prompt_presets.list_prompt_presets(
            user_id, disallowed_categories=disallowed_categories
        )

    def get_prompt_preset(
        self, preset_id: str, *, disallowed_categories: set[str] | None = None
    ) -> PromptPresetRecord | None:
        return self.prompt_presets.get_prompt_preset(
            preset_id, disallowed_categories=disallowed_categories
        )

    def create_prompt_preset(
        self,
        *,
        owner_id: str | None,
        name: str,
        description: str = "",
        prompts: dict[str, str] | None = None,
        is_builtin: bool = False,
        preset_id: str | None = None,
    ) -> PromptPresetRecord:
        return self.prompt_presets.create_prompt_preset(
            owner_id=owner_id,
            name=name,
            description=description,
            prompts=prompts,
            is_builtin=is_builtin,
            preset_id=preset_id,
        )

    def update_prompt_preset(
        self,
        preset_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        prompts: dict[str, str] | None = None,
        user_id: str | None = None,
    ) -> PromptPresetRecord:
        return self.prompt_presets.update_prompt_preset(
            preset_id, name=name, description=description, prompts=prompts, user_id=user_id
        )

    def delete_prompt_preset(self, preset_id: str, user_id: str | None = None) -> bool:
        return self.prompt_presets.delete_prompt_preset(preset_id, user_id=user_id)

    def set_user_active_prompt_preset(self, user_id: str, preset_id: str | None) -> None:
        self.prompt_presets.set_user_active_prompt_preset(user_id, preset_id)

    def reset_prompt_preset(self, preset_id: str, user_id: str | None = None) -> PromptPresetRecord:
        return self.prompt_presets.reset_prompt_preset(preset_id, user_id=user_id)

    def _resolve_is_admin(self, user_id: str | None, is_admin: bool | None) -> bool:
        return self.prompt_presets._resolve_is_admin(user_id, is_admin)

    def resolve_effective_prompts(
        self,
        user_id: str | None = None,
        campaign_id: str | None = None,
        *,
        is_admin: bool | None = None,
    ) -> dict[str, str]:
        return self.prompt_presets.resolve_effective_prompts(
            user_id=user_id, campaign_id=campaign_id, is_admin=is_admin
        )

    # ------------------------------------------------------------------ Chapters
    def list_campaign_chapters_for_branch(
        self, campaign_id: str, branch_turns: list[TurnNodeRecord]
    ) -> list[CampaignChapterRecord]:
        return self.chapters.list_campaign_chapters_for_branch(campaign_id, branch_turns)

    def get_campaign_chapter_on_branch(
        self, campaign_id: str, chapter_id: str, branch_turns: list[TurnNodeRecord]
    ) -> CampaignChapterRecord | None:
        return self.chapters.get_campaign_chapter_on_branch(campaign_id, chapter_id, branch_turns)

    def validate_next_chapter_span(
        self, campaign_id: str, end_turn_id: str, *, owner_id: str | None = None
    ) -> tuple[TurnNodeRecord, TurnNodeRecord, list[TurnNodeRecord]]:
        return self.chapters.validate_next_chapter_span(
            campaign_id, end_turn_id, owner_id=owner_id
        )

    def create_campaign_chapter(
        self,
        campaign_id: str,
        end_turn_id: str,
        *,
        owner_id: str | None = None,
        title: str | None = None,
        summary: str | None = None,
        novel_prose: str | None = None,
        pov_mode: ChapterPovMode = "third_person",
        length_preset: ChapterLengthPreset = "standard",
        steering_note: str = "",
        generate: bool = True,
    ) -> tuple[CampaignChapterRecord, CampaignStateBundle]:
        return self.chapters.create_campaign_chapter(
            campaign_id,
            end_turn_id,
            owner_id=owner_id,
            title=title,
            summary=summary,
            novel_prose=novel_prose,
            pov_mode=pov_mode,
            length_preset=length_preset,
            steering_note=steering_note,
            generate=generate,
        )

    def update_campaign_chapter_content(
        self,
        campaign_id: str,
        chapter_id: str,
        *,
        owner_id: str | None = None,
        title: str | None = None,
        summary: str | None = None,
        novel_prose: str | None = None,
    ) -> CampaignStateBundle:
        return self.chapters.update_campaign_chapter_content(
            campaign_id,
            chapter_id,
            owner_id=owner_id,
            title=title,
            summary=summary,
            novel_prose=novel_prose,
        )

    def update_campaign_chapter_generation(
        self,
        campaign_id: str,
        chapter_id: str,
        *,
        status: ChapterStatus,
        title: str | None = None,
        summary: str | None = None,
        novel_prose: str | None = None,
        error_message: str | None = None,
        clear_error: bool = False,
        user_edited: bool | None = None,
        pov_mode: ChapterPovMode | None = None,
        length_preset: ChapterLengthPreset | None = None,
        steering_note: str | None = None,
        prose_model_name: str | None = None,
    ) -> None:
        self.chapters.update_campaign_chapter_generation(
            campaign_id,
            chapter_id,
            status=status,
            title=title,
            summary=summary,
            novel_prose=novel_prose,
            error_message=error_message,
            clear_error=clear_error,
            user_edited=user_edited,
            pov_mode=pov_mode,
            length_preset=length_preset,
            steering_note=steering_note,
            prose_model_name=prose_model_name,
        )

    def update_campaign_chapter_boundary(
        self,
        campaign_id: str,
        chapter_id: str,
        new_end_turn_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        return self.chapters.update_campaign_chapter_boundary(
            campaign_id, chapter_id, new_end_turn_id, owner_id=owner_id
        )

    def split_campaign_chapter(
        self,
        campaign_id: str,
        chapter_id: str,
        split_after_turn_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        return self.chapters.split_campaign_chapter(
            campaign_id, chapter_id, split_after_turn_id, owner_id=owner_id
        )

    def merge_campaign_chapters(
        self,
        campaign_id: str,
        chapter_id: str,
        merge_with: ChapterMergeDirection,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        return self.chapters.merge_campaign_chapters(
            campaign_id, chapter_id, merge_with, owner_id=owner_id
        )

    def delete_latest_campaign_chapter(
        self,
        campaign_id: str,
        chapter_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        return self.chapters.delete_latest_campaign_chapter(
            campaign_id, chapter_id, owner_id=owner_id
        )
