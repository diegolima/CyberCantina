# Cross-Layer API, Schema & Package Index

## 1. FastAPI Routes <-> Frontend API Client Matrix

| Method | Path | Backend Handler | Response Schema | Frontend Client |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/admin/chloromancer/purge-preview` | `app.routers.admin_housekeeping.admin_chloromancer_purge_preview` | `PurgePreviewResponse` | *(backend-only / test / SSE)* |
| `POST` | `/api/admin/chloromancer/run/{job_id}` | `app.routers.admin_housekeeping.admin_chloromancer_run_job` | `ChloromancerRunRecord` | `frontend/src/api/auth.ts` |
| `GET` | `/api/admin/chloromancer/status` | `app.routers.admin_housekeeping.admin_chloromancer_status` | `ChloromancerStatusResponse` | `frontend/src/api/auth.ts` |
| `POST` | `/api/admin/embeddings/reindex` | `app.routers.settings.reindex_embeddings` | `dict` | `frontend/src/api/settings.ts` |
| `GET` | `/api/admin/embeddings/status` | `app.routers.settings.embedding_status` | `dict` | `frontend/src/api/settings.ts` |
| `POST` | `/api/admin/media/purge` | `app.routers.media.admin_media_purge` | `AdminMediaPurgeResponse` | `frontend/src/api/auth.ts` |
| `GET` | `/api/admin/media/purge-preview` | `app.routers.media.admin_media_purge_preview` | `AdminMediaPurgePreviewResponse` | `frontend/src/api/auth.ts` |
| `GET` | `/api/admin/messages` | `app.routers.admin_messages.admin_list_messages` | `AdminMessageListResponse` | `frontend/src/api/adminMessages.ts` |
| `POST` | `/api/admin/messages` | `app.routers.admin_messages.admin_create_message` | `AdminMessageRecord` | `frontend/src/api/adminMessages.ts` |
| `PUT` | `/api/admin/messages/reorder` | `app.routers.admin_messages.admin_reorder_messages` | `list` | `frontend/src/api/adminMessages.ts` |
| `DELETE` | `/api/admin/messages/{message_id}` | `app.routers.admin_messages.admin_delete_message` | `dict` | `frontend/src/api/adminMessages.ts` |
| `PUT` | `/api/admin/messages/{message_id}` | `app.routers.admin_messages.admin_update_message` | `AdminMessageRecord` | `frontend/src/api/adminMessages.ts` |
| `GET` | `/api/admin/system-prompts` | `app.routers.prompts.get_admin_system_prompts` | `SystemPromptsAdminResponse` | `frontend/src/api/prompts.ts` |
| `POST` | `/api/admin/system-prompts/reset-all` | `app.routers.prompts.reset_all_admin_system_prompts` | `SystemPromptsAdminResponse` | `frontend/src/api/prompts.ts` |
| `DELETE` | `/api/admin/system-prompts/{prompt_key}` | `app.routers.prompts.reset_admin_system_prompt` | `SystemPromptsAdminResponse` | `frontend/src/api/prompts.ts` |
| `PUT` | `/api/admin/system-prompts/{prompt_key}` | `app.routers.prompts.update_admin_system_prompt` | `SystemPromptsAdminResponse` | `frontend/src/api/prompts.ts` |
| `GET` | `/api/admin/users` | `app.routers.auth.admin_list_users` | `list` | `frontend/src/api/auth.ts` |
| `POST` | `/api/admin/users` | `app.routers.auth.admin_create_user` | `UserProfile` | `frontend/src/api/auth.ts` |
| `DELETE` | `/api/admin/users/{user_id}` | `app.routers.auth.admin_delete_user` | `dict` | `frontend/src/api/auth.ts` |
| `POST` | `/api/admin/users/{user_id}/reset-password` | `app.routers.auth.admin_reset_user_password` | `AdminResetPasswordResponse` | `frontend/src/api/auth.ts` |
| `PUT` | `/api/admin/users/{user_id}/username` | `app.routers.auth.admin_change_username` | `UserProfile` | `frontend/src/api/auth.ts` |
| `POST` | `/api/auth/login` | `app.routers.auth.login_with_password` | `AuthSessionResponse` | `frontend/src/api/auth.ts` |
| `POST` | `/api/auth/logout` | `app.routers.auth.logout_user` | `dict` | `frontend/src/api/auth.ts` |
| `POST` | `/api/auth/passkey/login/finish` | `app.routers.auth.finish_passkey_login` | `AuthSessionResponse` | `frontend/src/api/auth.ts` |
| `POST` | `/api/auth/passkey/login/start` | `app.routers.auth.start_passkey_login` | `PasskeyLoginStartResponse` | `frontend/src/api/auth.ts` |
| `POST` | `/api/auth/register` | `app.routers.auth.register_user` | `AuthSessionResponse` | `frontend/src/api/auth.ts` |
| `POST` | `/api/auth/setup` | `app.routers.auth.initial_setup` | `AuthSessionResponse` | `frontend/src/api/auth.ts` |
| `GET` | `/api/auth/status` | `app.routers.auth.get_auth_status` | `AuthStatusResponse` | `frontend/src/api/auth.ts` |
| `GET` | `/api/campaigns` | `app.routers.campaign_routes.crud_and_state.list_campaigns` | `list` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns` | `app.routers.campaign_routes.crud_and_state.create_campaign` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `DELETE` | `/api/campaigns/{campaign_id}` | `app.routers.campaign_routes.crud_and_state.delete_campaign` | `dict` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/chapters` | `app.routers.campaign_routes.chapter_routes.create_campaign_chapter` | `ChapterCreateResponse` | `frontend/src/api/chapters.ts` |
| `POST` | `/api/campaigns/{campaign_id}/chapters/estimate` | `app.routers.campaign_routes.chapter_routes.estimate_campaign_chapter` | `ChapterEstimateResponse` | `frontend/src/api/chapters.ts` |
| `GET` | `/api/campaigns/{campaign_id}/chapters/export-markdown` | `app.routers.campaign_routes.lazy_turns_routes.export_campaign_chapters_markdown` | `ChapterMarkdownExportResponse` | `frontend/src/api/chapters.ts` |
| `DELETE` | `/api/campaigns/{campaign_id}/chapters/{chapter_id}` | `app.routers.campaign_routes.chapter_routes.delete_campaign_chapter` | `CampaignStateBundle` | `frontend/src/api/chapters.ts` |
| `GET` | `/api/campaigns/{campaign_id}/chapters/{chapter_id}` | `app.routers.campaign_routes.lazy_turns_routes.get_campaign_chapter` | `CampaignChapterRecord` | `frontend/src/api/chapters.ts` |
| `PATCH` | `/api/campaigns/{campaign_id}/chapters/{chapter_id}` | `app.routers.campaign_routes.chapter_routes.update_campaign_chapter` | `CampaignStateBundle` | `frontend/src/api/chapters.ts` |
| `PATCH` | `/api/campaigns/{campaign_id}/chapters/{chapter_id}/boundary` | `app.routers.campaign_routes.chapter_routes.update_campaign_chapter_boundary` | `CampaignStateBundle` | `frontend/src/api/chapters.ts` |
| `POST` | `/api/campaigns/{campaign_id}/chapters/{chapter_id}/generate/stream` | `app.routers.campaign_routes.chapter_routes.stream_campaign_chapter_generation` | — | `frontend/src/api/chapters.ts` |
| `POST` | `/api/campaigns/{campaign_id}/chapters/{chapter_id}/merge` | `app.routers.campaign_routes.chapter_routes.merge_campaign_chapters` | `CampaignStateBundle` | `frontend/src/api/chapters.ts` |
| `POST` | `/api/campaigns/{campaign_id}/chapters/{chapter_id}/split` | `app.routers.campaign_routes.chapter_routes.split_campaign_chapter` | `CampaignStateBundle` | `frontend/src/api/chapters.ts` |
| `GET` | `/api/campaigns/{campaign_id}/chapters/{chapter_id}/turns` | `app.routers.campaign_routes.lazy_turns_routes.get_campaign_chapter_turns` | `ChapterTurnsResponse` | `frontend/src/api/chapters.ts` |
| `POST` | `/api/campaigns/{campaign_id}/characters` | `app.routers.campaign_routes.crud_and_state.add_campaign_character` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `DELETE` | `/api/campaigns/{campaign_id}/characters/{character_id}` | `app.routers.campaign_routes.crud_and_state.remove_campaign_character` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `GET` | `/api/campaigns/{campaign_id}/characters/{character_id}/bond-history` | `app.routers.campaign_routes.lazy_turns_routes.get_campaign_character_bond_history` | `CharacterBondHistoryResponse` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/characters/{character_id}/location-override` | `app.routers.campaign_routes.crud_and_state.override_campaign_character_location` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/characters/{character_id}/memories` | `app.routers.campaign_routes.crud_and_state.update_campaign_character_memories` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PATCH` | `/api/campaigns/{campaign_id}/characters/{character_id}/movement-plan` | `app.routers.campaign_routes.crud_and_state.update_campaign_character_movement_plan` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/characters/{character_id}/objective-override` | `app.routers.campaign_routes.crud_and_state.override_campaign_character_objective` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/characters/{character_id}/physical-state-override` | `app.routers.campaign_routes.crud_and_state.override_campaign_character_physical_state` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/checkout` | `app.routers.campaign_routes.crud_and_state.checkout_campaign_branch` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PUT` | `/api/campaigns/{campaign_id}/containers/{container_id}/lore` | `app.routers.campaign_routes.spatial_routes.update_campaign_container_lore` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/edges` | `app.routers.campaign_routes.spatial_routes.connect_campaign_locations` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `DELETE` | `/api/campaigns/{campaign_id}/edges/{edge_id}` | `app.routers.campaign_routes.spatial_routes.remove_campaign_edge` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PATCH` | `/api/campaigns/{campaign_id}/edges/{edge_id}` | `app.routers.campaign_routes.spatial_routes.update_campaign_edge_distance` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/edges/{edge_id}/branch-lock` | `app.routers.campaign_routes.spatial_routes.update_campaign_edge_branch_lock` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/edges/{edge_id}/reveal` | `app.routers.campaign_routes.spatial_routes.toggle_campaign_edge_reveal` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PATCH` | `/api/campaigns/{campaign_id}/gm/chapter-proposals/{proposal_id}` | `app.routers.campaign_routes.gm_chapter_routes.update_campaign_gm_chapter_proposal` | `dict` | *(backend-only / test / SSE)* |
| `POST` | `/api/campaigns/{campaign_id}/gm/chapter-proposals/{proposal_id}/confirm` | `app.routers.campaign_routes.gm_chapter_routes.confirm_campaign_gm_chapter_proposal` | `GmChapterProposalConfirmResponse` | *(backend-only / test / SSE)* |
| `PATCH` | `/api/campaigns/{campaign_id}/gm/character-proposals/{proposal_id}` | `app.routers.campaign_routes.gm_character_routes.update_campaign_gm_character_proposal` | `dict` | *(backend-only / test / SSE)* |
| `POST` | `/api/campaigns/{campaign_id}/gm/character-proposals/{proposal_id}/confirm` | `app.routers.campaign_routes.gm_character_routes.confirm_campaign_gm_character_proposal` | `GmCharacterProposalConfirmResponse` | *(backend-only / test / SSE)* |
| `POST` | `/api/campaigns/{campaign_id}/gm/chat` | `app.routers.campaign_routes.gm_routes.stream_campaign_gm_chat` | — | `frontend/src/api/gm.ts` |
| `POST` | `/api/campaigns/{campaign_id}/gm/codex-draft` | `app.routers.campaign_routes.gm_routes.draft_campaign_gm_codex_entry` | `GmCodexDraftResponse` | `frontend/src/api/gm.ts` |
| `GET` | `/api/campaigns/{campaign_id}/gm/mentions` | `app.routers.campaign_routes.gm_routes.search_campaign_gm_mentions` | `GmMentionsResponse` | *(backend-only / test / SSE)* |
| `DELETE` | `/api/campaigns/{campaign_id}/gm/messages` | `app.routers.campaign_routes.gm_routes.clear_campaign_gm_messages` | `dict` | `frontend/src/api/gm.ts` |
| `GET` | `/api/campaigns/{campaign_id}/gm/messages` | `app.routers.campaign_routes.gm_routes.get_campaign_gm_messages` | `GmMessagesResponse` | `frontend/src/api/gm.ts` |
| `PATCH` | `/api/campaigns/{campaign_id}/gm/movement-proposals/{proposal_id}` | `app.routers.campaign_routes.gm_proposal_routes.update_campaign_gm_movement_proposal` | `dict` | *(backend-only / test / SSE)* |
| `POST` | `/api/campaigns/{campaign_id}/gm/movement-proposals/{proposal_id}/confirm` | `app.routers.campaign_routes.gm_proposal_routes.confirm_campaign_gm_movement_proposal` | `dict` | *(backend-only / test / SSE)* |
| `PATCH` | `/api/campaigns/{campaign_id}/gm/proposals/{proposal_id}` | `app.routers.campaign_routes.gm_routes.update_campaign_gm_proposal` | `dict` | *(backend-only / test / SSE)* |
| `PATCH` | `/api/campaigns/{campaign_id}/gm/spatial-access-proposals/{proposal_id}` | `app.routers.campaign_routes.gm_spatial_access_routes.update_campaign_gm_spatial_access_proposal` | `dict` | *(backend-only / test / SSE)* |
| `POST` | `/api/campaigns/{campaign_id}/gm/spatial-access-proposals/{proposal_id}/confirm` | `app.routers.campaign_routes.gm_spatial_access_routes.confirm_campaign_gm_spatial_access_proposal` | `GmSpatialAccessProposalConfirmResponse` | *(backend-only / test / SSE)* |
| `POST` | `/api/campaigns/{campaign_id}/item-equip` | `app.routers.campaign_routes.crud_and_state.toggle_campaign_item_equip` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/location-override` | `app.routers.campaign_routes.crud_and_state.override_campaign_location` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/locations` | `app.routers.campaign_routes.spatial_routes.create_campaign_linked_location` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PUT` | `/api/campaigns/{campaign_id}/locations/{location_id}/lore` | `app.routers.campaign_routes.spatial_routes.update_campaign_location_lore` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PUT` | `/api/campaigns/{campaign_id}/locations/{location_id}/props` | `app.routers.campaign_routes.spatial_routes.update_campaign_location_props` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PUT` | `/api/campaigns/{campaign_id}/lore` | `app.routers.campaign_routes.spatial_routes.update_campaign_world_lore` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/lore/entries` | `app.routers.campaign_routes.spatial_routes.upsert_campaign_world_lore_entry` | `CampaignWorldLoreEntryUpsertResponse` | `frontend/src/api/gm.ts` |
| `POST` | `/api/campaigns/{campaign_id}/lore/{lore_id}/reveal` | `app.routers.campaign_routes.spatial_routes.toggle_campaign_lore_reveal` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `DELETE` | `/api/campaigns/{campaign_id}/major-events/{turn_id}` | `app.routers.campaign_routes.spatial_routes.delete_campaign_major_event` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PATCH` | `/api/campaigns/{campaign_id}/major-events/{turn_id}` | `app.routers.campaign_routes.spatial_routes.update_campaign_major_event` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PUT` | `/api/campaigns/{campaign_id}/map` | `app.routers.campaign_routes.spatial_routes.update_campaign_map` | `CampaignStateBundle` | `frontend/src/api/worlds.ts` |
| `POST` | `/api/campaigns/{campaign_id}/movement-plan/suggest` | `app.routers.campaign_routes.crud_and_state.suggest_campaign_movement_plan` | `MovementPlanSuggestResponse` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/parties` | `app.routers.campaign_routes.crud_and_state.create_campaign_npc_party` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `DELETE` | `/api/campaigns/{campaign_id}/parties/{party_id}` | `app.routers.campaign_routes.crud_and_state.delete_campaign_party` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/parties/{party_id}/location-override` | `app.routers.campaign_routes.spatial_routes.override_campaign_party_location` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PATCH` | `/api/campaigns/{campaign_id}/parties/{party_id}/movement-plan` | `app.routers.campaign_routes.crud_and_state.update_campaign_party_movement_plan` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/persona-items` | `app.routers.campaign_routes.persona_routes.mutate_campaign_persona_item` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `GET` | `/api/campaigns/{campaign_id}/persona-state` | `app.routers.campaign_routes.crud_and_state.get_campaign_player_turn_state` | `Union` | `frontend/src/api/campaigns.ts` |
| `PUT` | `/api/campaigns/{campaign_id}/player-access` | `app.routers.campaign_routes.spatial_routes.update_campaign_player_access` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/player-physical-state-override` | `app.routers.campaign_routes.crud_and_state.override_campaign_player_physical_state` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `GET` | `/api/campaigns/{campaign_id}/pov/candidates` | `app.routers.campaign_routes.pov_routes.get_campaign_pov_candidates` | `PovCandidatesResponse` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/pov/handover-refine` | `app.routers.campaign_routes.pov_routes.refine_campaign_pov_handover` | `PovHandoverRefineResponse` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/pov/handover-synthesize` | `app.routers.campaign_routes.pov_routes.synthesize_campaign_pov_handover` | `PovHandoverSynthesizeResponse` | `frontend/src/api/campaigns.ts` |
| `PUT` | `/api/campaigns/{campaign_id}/pov/persona-autonomous-profile` | `app.routers.campaign_routes.pov_routes.save_campaign_persona_autonomous_profile_endpoint` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/pov/persona-autonomous-profile/draft` | `app.routers.campaign_routes.pov_routes.draft_campaign_persona_autonomous_profile_endpoint` | `CampaignPersonaAutonomousProfileDraftResponse` | `frontend/src/api/campaigns.ts` |
| `PATCH` | `/api/campaigns/{campaign_id}/pov/replay-mode` | `app.routers.campaign_routes.pov_routes.set_campaign_pov_replay_mode_endpoint` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/pov/replay/stream` | `app.routers.campaign_routes.pov_routes.stream_campaign_pov_replay_endpoint` | — | `frontend/src/api/stream.ts` |
| `POST` | `/api/campaigns/{campaign_id}/pov/switch` | `app.routers.campaign_routes.pov_routes.switch_campaign_pov_endpoint` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PUT` | `/api/campaigns/{campaign_id}/prompt-preset` | `app.routers.prompts.set_campaign_prompt_preset` | `CampaignRecord` | `frontend/src/api/prompts.ts` |
| `POST` | `/api/campaigns/{campaign_id}/props/{prop_id}/reveal` | `app.routers.campaign_routes.spatial_routes.toggle_campaign_prop_reveal` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/props/{prop_id}/transfer` | `app.routers.campaign_routes.spatial_routes.transfer_campaign_prop` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `GET` | `/api/campaigns/{campaign_id}/prose-diagnostics` | `app.routers.campaign_routes.prose_diagnostics_routes.get_campaign_prose_diagnostics` | `ProseDiagnosticsResponse` | *(backend-only / test / SSE)* |
| `POST` | `/api/campaigns/{campaign_id}/prose-replace/apply` | `app.routers.campaign_routes.prose_edit_routes.apply_campaign_prose_replace` | `ProseReplaceApplyResponse` | `frontend/src/api/proseEdit.ts` |
| `POST` | `/api/campaigns/{campaign_id}/prose-replace/preview` | `app.routers.campaign_routes.prose_edit_routes.preview_campaign_prose_replace` | `ProseReplacePreviewResponse` | `frontend/src/api/proseEdit.ts` |
| `POST` | `/api/campaigns/{campaign_id}/prose-replace/undo` | `app.routers.campaign_routes.prose_edit_routes.undo_campaign_prose_replace` | `ProseReplaceUndoResponse` | `frontend/src/api/proseEdit.ts` |
| `POST` | `/api/campaigns/{campaign_id}/save-world` | `app.routers.campaign_routes.save_world_routes.save_world_from_campaign` | `CampaignSaveWorldResponse` | `frontend/src/api/campaigns.ts` |
| `GET` | `/api/campaigns/{campaign_id}/save-world-preview` | `app.routers.campaign_routes.save_world_routes.get_campaign_save_world_preview` | `CampaignSaveWorldPreviewResponse` | `frontend/src/api/campaigns.ts` |
| `GET` | `/api/campaigns/{campaign_id}/state` | `app.routers.campaign_routes.crud_and_state.get_campaign_state` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/turns` | `app.routers.campaign_routes.turn_streaming.submit_campaign_turn_sync` | `CampaignStateBundle` | *(backend-only / test / SSE)* |
| `DELETE` | `/api/campaigns/{campaign_id}/turns/last` | `app.routers.campaign_routes.crud_and_state.delete_campaign_last_turn` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/turns/stream` | `app.routers.campaign_routes.turn_streaming.stream_campaign_turn` | — | `frontend/src/api/stream.ts` |
| `GET` | `/api/campaigns/{campaign_id}/turns/window` | `app.routers.campaign_routes.lazy_turns_routes.get_campaign_unchaptered_turns_window` | `UnchapteredTurnsWindowResponse` | *(backend-only / test / SSE)* |
| `DELETE` | `/api/campaigns/{campaign_id}/turns/{turn_id}` | `app.routers.campaign_routes.crud_and_state.delete_campaign_turn` | `CampaignStateBundle` | *(backend-only / test / SSE)* |
| `PATCH` | `/api/campaigns/{campaign_id}/turns/{turn_id}/bookmark` | `app.routers.campaign_routes.crud_and_state.update_campaign_turn_bookmark` | `TurnNodeRecord` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/turns/{turn_id}/bookmark-summary` | `app.routers.campaign_routes.crud_and_state.summarize_campaign_turn_for_bookmark` | `TurnBookmarkSummaryResponse` | `frontend/src/api/campaigns.ts` |
| `GET` | `/api/campaigns/{campaign_id}/turns/{turn_id}/delete-preview` | `app.routers.campaign_routes.turn_delete_routes.preview_campaign_turn_subtree_delete` | `TurnDeletePreviewResponse` | `frontend/src/api/campaigns.ts` |
| `POST` | `/api/campaigns/{campaign_id}/turns/{turn_id}/delete-subtree` | `app.routers.campaign_routes.turn_delete_routes.delete_campaign_turn_subtree` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `GET` | `/api/campaigns/{campaign_id}/turns/{turn_id}/detail` | `app.routers.campaign_routes.lazy_turns_routes.get_campaign_turn_detail` | `TurnInspectionDetailResponse` | `frontend/src/api/campaigns.ts` |
| `PATCH` | `/api/campaigns/{campaign_id}/turns/{turn_id}/prose` | `app.routers.campaign_routes.prose_edit_routes.update_campaign_turn_prose` | `TurnProseEditResponse` | `frontend/src/api/proseEdit.ts` |
| `POST` | `/api/campaigns/{campaign_id}/turns/{turn_id}/prose/revert` | `app.routers.campaign_routes.prose_edit_routes.revert_campaign_turn_prose` | `TurnProseEditResponse` | `frontend/src/api/proseEdit.ts` |
| `POST` | `/api/campaigns/{campaign_id}/turns/{turn_id}/retry-phase5` | `app.routers.campaign_routes.turn_streaming.retry_turn_phase5` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `PATCH` | `/api/campaigns/{campaign_id}/world-settings` | `app.routers.campaign_routes.crud_and_state.update_campaign_world_settings` | `CampaignStateBundle` | `frontend/src/api/campaigns.ts` |
| `GET` | `/api/characters` | `app.routers.characters.list_characters` | `list` | `frontend/src/api/characters.ts` |
| `DELETE` | `/api/characters/{character_id}` | `app.routers.characters.delete_character` | `dict` | `frontend/src/api/characters.ts` |
| `GET` | `/api/characters/{character_id}` | `app.routers.characters.get_character` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `PUT` | `/api/characters/{character_id}` | `app.routers.characters.update_character` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `POST` | `/api/characters/{character_id}/copy-to-library` | `app.routers.world_cast.copy_character_to_library` | `CharacterRecord` | `frontend/src/api/worldCast.ts` |
| `POST` | `/api/characters/{character_id}/gallery` | `app.routers.characters.upload_character_gallery_image` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `POST` | `/api/characters/{character_id}/gallery/videos` | `app.routers.characters.upload_character_gallery_video` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `DELETE` | `/api/characters/{character_id}/gallery/{image_id}` | `app.routers.characters.delete_character_gallery_image` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `GET` | `/api/characters/{character_id}/gallery/{image_id}/impact` | `app.routers.characters.get_character_gallery_image_impact` | `dict` | `frontend/src/api/characters.ts` |
| `DELETE` | `/api/characters/{character_id}/gallery/{image_id}/video` | `app.routers.characters.delete_character_gallery_video` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `DELETE` | `/api/characters/{character_id}/portraits/{emotion}` | `app.routers.characters.delete_character_portrait` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `POST` | `/api/characters/{character_id}/portraits/{emotion}` | `app.routers.characters.upload_character_portrait` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `POST` | `/api/characters/{character_id}/seed-update` | `app.routers.characters.apply_character_seed_update` | `CharacterSeedUpdateResponse` | `frontend/src/api/characters.ts` |
| `POST` | `/api/characters/{character_id}/seed-update/dismiss` | `app.routers.characters.dismiss_character_seed_update` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `GET` | `/api/characters/{character_id}/versions` | `app.routers.characters.list_character_versions` | `list` | `frontend/src/api/characters.ts` |
| `GET` | `/api/characters/{character_id}/versions/{version}` | `app.routers.characters.get_character_version` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `POST` | `/api/characters/{character_id}/versions/{version}/restore` | `app.routers.characters.restore_character_version` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `POST` | `/api/enrich` | `app.routers.enrich.enrich_text` | `PromptEnrichResponse` | `frontend/src/api/settings.ts` |
| `POST` | `/api/export/bundle` | `app.routers.import_export.export_bundle` | — | `frontend/src/api/importExport.ts` |
| `POST` | `/api/export/campaign/{campaign_id}` | `app.routers.import_export.export_campaign` | — | `frontend/src/api/importExport.ts` |
| `GET` | `/api/export/character/{character_id}` | `app.routers.import_export.export_single_character` | — | `frontend/src/api/importExport.ts` |
| `POST` | `/api/export/character/{character_id}` | `app.routers.import_export.export_single_character_post` | — | `frontend/src/api/importExport.ts` |
| `GET` | `/api/export/theme/{theme_id}` | `app.routers.import_export.export_single_theme` | — | `frontend/src/api/importExport.ts` |
| `POST` | `/api/export/theme/{theme_id}` | `app.routers.import_export.export_single_theme_post` | — | `frontend/src/api/importExport.ts` |
| `GET` | `/api/export/world/{world_id}` | `app.routers.import_export.export_single_world` | — | `frontend/src/api/importExport.ts` |
| `POST` | `/api/export/world/{world_id}` | `app.routers.import_export.export_single_world_post` | — | `frontend/src/api/importExport.ts` |
| `GET` | `/api/health` | `app.routers.settings.health_check` | `dict` | *(backend-only / test / SSE)* |
| `POST` | `/api/import/commit` | `app.routers.import_export.commit_import` | `ImportCommitResponse` | `frontend/src/api/importExport.ts` |
| `POST` | `/api/import/inspect` | `app.routers.import_export.inspect_import` | `ImportInspectResponse` | `frontend/src/api/importExport.ts` |
| `POST` | `/api/import/unlock` | `app.routers.import_export.unlock_import` | `ImportInspectResponse` | `frontend/src/api/importExport.ts` |
| `GET` | `/api/local-relay/status` | `app.routers.local_relay.get_local_relay_status` | `dict` | `frontend/src/api/providers.ts` |
| `WS` | `/api/local-relay/ws` | `app.routers.local_relay.local_relay_ws` | — | *(backend-only / test / SSE)* |
| `POST` | `/api/mechanics/choice-preview` | `app.routers.mechanics.preview_choices` | `ChoicePreviewResponse` | `frontend/src/api/campaigns.ts` |
| `GET` | `/api/media/assets/{asset_id}` | `app.routers.media.get_unified_media_asset` | — | *(backend-only / test / SSE)* |
| `GET` | `/api/media/characters/{character_id}/{category}/{filename}` | `app.routers.characters.get_character_media` | — | *(backend-only / test / SSE)* |
| `GET` | `/api/media/personas/{persona_id}/{category}/{filename}` | `app.routers.personas.get_persona_media` | — | *(backend-only / test / SSE)* |
| `GET` | `/api/media/public/{version_tag}/characters/{seed_slug}/{category}/{filename}` | `app.routers.characters.get_public_character_media` | — | *(backend-only / test / SSE)* |
| `GET` | `/api/media/worlds/{category}/{filename}` | `app.routers.worlds.get_world_media` | — | *(backend-only / test / SSE)* |
| `GET` | `/api/messages/home` | `app.routers.admin_messages.list_home_messages` | `list` | `frontend/src/api/adminMessages.ts` |
| `GET` | `/api/notes` | `app.routers.notes.list_my_notes` | `list` | `frontend/src/api/notes.ts` |
| `POST` | `/api/notes` | `app.routers.notes.create_my_note` | `UserNoteRecord` | `frontend/src/api/notes.ts` |
| `DELETE` | `/api/notes/{note_id}` | `app.routers.notes.delete_my_note` | `dict` | `frontend/src/api/notes.ts` |
| `GET` | `/api/notes/{note_id}` | `app.routers.notes.get_my_note` | `UserNoteRecord` | `frontend/src/api/notes.ts` |
| `PUT` | `/api/notes/{note_id}` | `app.routers.notes.update_my_note` | `UserNoteRecord` | `frontend/src/api/notes.ts` |
| `GET` | `/api/ollama/status` | `app.routers.settings.get_ollama_status` | `OllamaStatusResponse` | *(backend-only / test / SSE)* |
| `GET` | `/api/personas` | `app.routers.personas.list_user_personas` | `list` | `frontend/src/api/personas.ts` |
| `POST` | `/api/personas` | `app.routers.personas.create_persona` | `PersonaRecord` | `frontend/src/api/personas.ts` |
| `POST` | `/api/personas/draft-autonomous-profile` | `app.routers.personas.draft_persona_autonomous_profile_endpoint` | `PersonaAutonomousProfileDraftResponse` | `frontend/src/api/personas.ts` |
| `DELETE` | `/api/personas/{persona_id}` | `app.routers.personas.delete_persona` | — | `frontend/src/api/personas.ts` |
| `GET` | `/api/personas/{persona_id}` | `app.routers.personas.get_persona` | `PersonaRecord` | `frontend/src/api/personas.ts` |
| `PUT` | `/api/personas/{persona_id}` | `app.routers.personas.update_persona` | `PersonaRecord` | `frontend/src/api/personas.ts` |
| `POST` | `/api/personas/{persona_id}/gallery` | `app.routers.personas.upload_persona_gallery_image` | `PersonaRecord` | `frontend/src/api/personas.ts` |
| `POST` | `/api/personas/{persona_id}/gallery/videos` | `app.routers.personas.upload_persona_gallery_video` | `PersonaRecord` | `frontend/src/api/personas.ts` |
| `DELETE` | `/api/personas/{persona_id}/gallery/{image_id}` | `app.routers.personas.delete_persona_gallery_image` | `PersonaRecord` | `frontend/src/api/personas.ts` |
| `GET` | `/api/personas/{persona_id}/gallery/{image_id}/impact` | `app.routers.personas.get_persona_gallery_image_impact` | `dict` | `frontend/src/api/personas.ts` |
| `DELETE` | `/api/personas/{persona_id}/gallery/{image_id}/video` | `app.routers.personas.delete_persona_gallery_video` | `PersonaRecord` | `frontend/src/api/personas.ts` |
| `DELETE` | `/api/personas/{persona_id}/portrait` | `app.routers.personas.delete_persona_portrait` | `PersonaRecord` | `frontend/src/api/personas.ts` |
| `POST` | `/api/personas/{persona_id}/portrait` | `app.routers.personas.upload_persona_portrait` | `PersonaRecord` | `frontend/src/api/personas.ts` |
| `DELETE` | `/api/profile` | `app.routers.auth.delete_my_account` | `dict` | `frontend/src/api/auth.ts` |
| `GET` | `/api/profile` | `app.routers.auth.get_my_profile` | `UserProfile` | `frontend/src/api/auth.ts` |
| `PUT` | `/api/profile` | `app.routers.auth.update_my_profile` | `UserProfile` | `frontend/src/api/auth.ts` |
| `POST` | `/api/profile/delete` | `app.routers.auth.delete_my_account` | `dict` | *(backend-only / test / SSE)* |
| `DELETE` | `/api/profile/models` | `app.routers.settings.reset_profile_models` | `ProfileModelSettingsResponse` | `frontend/src/api/settings.ts` |
| `GET` | `/api/profile/models` | `app.routers.settings.get_profile_models` | `ProfileModelSettingsResponse` | `frontend/src/api/settings.ts` |
| `PUT` | `/api/profile/models` | `app.routers.settings.update_profile_models` | `ProfileModelSettingsResponse` | `frontend/src/api/settings.ts` |
| `POST` | `/api/profile/passkeys/register/finish` | `app.routers.auth.finish_passkey_registration` | `UserProfile` | `frontend/src/api/auth.ts` |
| `POST` | `/api/profile/passkeys/register/start` | `app.routers.auth.start_passkey_registration` | `PasskeyRegisterStartResponse` | `frontend/src/api/auth.ts` |
| `POST` | `/api/profile/passkeys/{credential_id}/delete` | `app.routers.auth.delete_my_passkey` | `UserProfile` | `frontend/src/api/auth.ts` |
| `POST` | `/api/profile/password` | `app.routers.auth.change_my_password` | `AuthStatusResponse` | `frontend/src/api/auth.ts` |
| `POST` | `/api/profile/reset-data` | `app.routers.auth.reset_my_data` | `dict` | `frontend/src/api/auth.ts` |
| `POST` | `/api/profile/restore-defaults` | `app.routers.auth.restore_default_assets` | `RestoreDefaultsResponse` | `frontend/src/api/auth.ts` |
| `GET` | `/api/prompts/active` | `app.routers.prompts.get_active_prompt_preset` | `dict` | `frontend/src/api/prompts.ts` |
| `PUT` | `/api/prompts/active` | `app.routers.prompts.set_active_prompt_preset` | `dict` | `frontend/src/api/prompts.ts` |
| `GET` | `/api/prompts/defaults` | `app.routers.prompts.get_prompt_defaults` | `PromptDefaultsResponse` | `frontend/src/api/prompts.ts` |
| `GET` | `/api/prompts/presets` | `app.routers.prompts.list_prompt_presets` | `list` | `frontend/src/api/prompts.ts` |
| `POST` | `/api/prompts/presets` | `app.routers.prompts.create_prompt_preset` | `PromptPresetRecord` | `frontend/src/api/prompts.ts` |
| `DELETE` | `/api/prompts/presets/{preset_id}` | `app.routers.prompts.delete_prompt_preset` | `dict` | `frontend/src/api/prompts.ts` |
| `GET` | `/api/prompts/presets/{preset_id}` | `app.routers.prompts.get_prompt_preset` | `PromptPresetRecord` | `frontend/src/api/prompts.ts` |
| `PUT` | `/api/prompts/presets/{preset_id}` | `app.routers.prompts.update_prompt_preset` | `PromptPresetRecord` | `frontend/src/api/prompts.ts` |
| `POST` | `/api/prompts/presets/{preset_id}/reset` | `app.routers.prompts.reset_prompt_preset` | `PromptPresetRecord` | `frontend/src/api/prompts.ts` |
| `GET` | `/api/providers` | `app.routers.providers.list_providers` | `list` | `frontend/src/api/providers.ts` |
| `POST` | `/api/providers` | `app.routers.providers.create_provider` | `ProviderResponse` | `frontend/src/api/providers.ts` |
| `POST` | `/api/providers/probe-draft` | `app.routers.providers.probe_draft` | `ProviderProbeResponse` | `frontend/src/api/providers.ts` |
| `DELETE` | `/api/providers/{provider_id}` | `app.routers.providers.delete_provider` | — | `frontend/src/api/providers.ts` |
| `PUT` | `/api/providers/{provider_id}` | `app.routers.providers.update_provider` | `ProviderResponse` | `frontend/src/api/providers.ts` |
| `POST` | `/api/providers/{provider_id}/client-probe` | `app.routers.providers.report_client_probe` | `ProviderProbeResponse` | `frontend/src/api/providers.ts` |
| `POST` | `/api/providers/{provider_id}/probe` | `app.routers.providers.probe_provider` | `ProviderProbeResponse` | *(backend-only / test / SSE)* |
| `POST` | `/api/routing/test` | `app.routers.settings.test_model_routing` | `RoutingTestResponse` | `frontend/src/api/settings.ts` |
| `GET` | `/api/settings` | `app.routers.settings.get_settings` | `AppSettings` | `frontend/src/api/settings.ts` |
| `PUT` | `/api/settings` | `app.routers.settings.update_settings` | `SettingsUpdateResponse` | `frontend/src/api/settings.ts` |
| `GET` | `/api/themes` | `app.routers.themes.list_themes` | `ThemeLibraryResponse` | `frontend/src/api/themes.ts` |
| `POST` | `/api/themes` | `app.routers.themes.create_theme` | `ThemeRecord` | `frontend/src/api/themes.ts` |
| `PUT` | `/api/themes/active` | `app.routers.themes.activate_theme` | `ThemeLibraryResponse` | `frontend/src/api/themes.ts` |
| `DELETE` | `/api/themes/{theme_id}` | `app.routers.themes.delete_theme` | `dict` | `frontend/src/api/themes.ts` |
| `PUT` | `/api/themes/{theme_id}` | `app.routers.themes.update_theme` | `ThemeRecord` | `frontend/src/api/themes.ts` |
| `DELETE` | `/api/themes/{theme_id}/backgrounds/{slot}` | `app.routers.themes.clear_theme_background` | `ThemeRecord` | `frontend/src/api/themes.ts` |
| `POST` | `/api/themes/{theme_id}/backgrounds/{slot}` | `app.routers.themes.upload_theme_background` | `ThemeRecord` | `frontend/src/api/themes.ts` |
| `POST` | `/api/themes/{theme_id}/duplicate` | `app.routers.themes.duplicate_theme` | `ThemeRecord` | `frontend/src/api/themes.ts` |
| `POST` | `/api/wizards/character/commit` | `app.routers.characters.wizard_commit_character` | `CharacterRecord` | `frontend/src/api/characters.ts` |
| `POST` | `/api/wizards/character/draft` | `app.routers.characters.wizard_draft_character` | `CharacterWizardDraft` | `frontend/src/api/characters.ts` |
| `POST` | `/api/wizards/character/extract-features` | `app.routers.characters.extract_character_features` | `CharacterFeatureExtractionResponse` | `frontend/src/api/characters.ts` |
| `POST` | `/api/wizards/character/extract-persona-traits` | `app.routers.characters.extract_character_persona_traits` | `CharacterPersonaExtractionResponse` | `frontend/src/api/characters.ts` |
| `POST` | `/api/wizards/character/extract-quirks` | `app.routers.characters.extract_character_quirks` | `CharacterQuirksExtractionResponse` | `frontend/src/api/characters.ts` |
| `POST` | `/api/wizards/character/import-sillytavern` | `app.routers.characters.wizard_import_sillytavern_card` | `SillyTavernImportResponse` | `frontend/src/api/characters.ts` |
| `POST` | `/api/wizards/world/commit` | `app.routers.worlds.wizard_commit_world` | `WorldRecord` | `frontend/src/api/worlds.ts` |
| `POST` | `/api/wizards/world/draft` | `app.routers.worlds.wizard_draft_world` | `WorldWizardDraft` | `frontend/src/api/worlds.ts` |
| `POST` | `/api/wizards/world/reimagine-map` | `app.routers.worlds.wizard_reimagine_map` | `WorldMapDraft` | `frontend/src/api/worlds.ts` |
| `POST` | `/api/workspace/gm/chat` | `app.routers.workspace_gm.stream_workspace_gm_chat` | — | `frontend/src/api/workspaceGm.ts` |
| `GET` | `/api/workspace/gm/mentions` | `app.routers.workspace_gm.search_workspace_gm_mention_candidates` | `WorkspaceGmMentionsResponse` | *(backend-only / test / SSE)* |
| `DELETE` | `/api/workspace/gm/messages` | `app.routers.workspace_gm.clear_workspace_gm_messages` | `dict` | `frontend/src/api/workspaceGm.ts` |
| `GET` | `/api/workspace/gm/messages` | `app.routers.workspace_gm.get_workspace_gm_messages` | `WorkspaceGmMessagesResponse` | `frontend/src/api/workspaceGm.ts` |
| `POST` | `/api/workspace/gm/proposals/{message_id}/{proposal_id}/apply` | `app.routers.workspace_gm.apply_workspace_gm_proposal` | `WorkspaceGmProposalApplyResponse` | `frontend/src/api/workspaceGm.ts` |
| `POST` | `/api/workspace/gm/proposals/{message_id}/{proposal_id}/dismiss` | `app.routers.workspace_gm.dismiss_workspace_gm_proposal` | `WorkspaceGmProposalActionResponse` | `frontend/src/api/workspaceGm.ts` |
| `GET` | `/api/workspace/gm/status` | `app.routers.workspace_gm.get_workspace_gm_status` | `WorkspaceGmStatusResponse` | *(backend-only / test / SSE)* |
| `GET` | `/api/worlds` | `app.routers.worlds.list_worlds` | `list` | `frontend/src/api/worlds.ts` |
| `DELETE` | `/api/worlds/{world_id}` | `app.routers.worlds.delete_world` | `dict` | `frontend/src/api/worlds.ts` |
| `GET` | `/api/worlds/{world_id}` | `app.routers.worlds.get_world` | `WorldRecord` | `frontend/src/api/worlds.ts` |
| `PUT` | `/api/worlds/{world_id}` | `app.routers.worlds.update_world` | `WorldRecord` | `frontend/src/api/worlds.ts` |
| `GET` | `/api/worlds/{world_id}/cast` | `app.routers.world_cast.list_world_cast` | `list` | `frontend/src/api/worldCast.ts` |
| `POST` | `/api/worlds/{world_id}/cast` | `app.routers.world_cast.create_world_cast_member` | `CharacterRecord` | `frontend/src/api/worldCast.ts` |
| `POST` | `/api/worlds/{world_id}/cast/import-from-library` | `app.routers.world_cast.import_library_character_into_world_cast` | `CharacterRecord` | `frontend/src/api/worldCast.ts` |
| `DELETE` | `/api/worlds/{world_id}/cast/{character_id}` | `app.routers.world_cast.delete_world_cast_member` | `dict` | `frontend/src/api/worldCast.ts` |
| `PUT` | `/api/worlds/{world_id}/cast/{character_id}` | `app.routers.world_cast.update_world_cast_member` | `CharacterRecord` | `frontend/src/api/worldCast.ts` |
| `DELETE` | `/api/worlds/{world_id}/containers/{container_id}` | `app.routers.worlds.delete_world_container` | `WorldRecord` | *(backend-only / test / SSE)* |
| `GET` | `/api/worlds/{world_id}/delete-impact` | `app.routers.worlds.get_world_delete_impact` | `dict` | `frontend/src/api/worlds.ts` |
| `POST` | `/api/worlds/{world_id}/locations/{location_id}/convert-to-container` | `app.routers.worlds.convert_location_to_container` | `WorldRecord` | `frontend/src/api/worlds.ts` |
| `POST` | `/api/worlds/{world_id}/media` | `app.routers.worlds.upload_world_media` | `WorldRecord` | `frontend/src/api/worlds.ts` |
| `PUT` | `/api/worlds/{world_id}/media/reorder` | `app.routers.worlds.reorder_world_media` | `WorldRecord` | `frontend/src/api/worlds.ts` |
| `POST` | `/api/worlds/{world_id}/media/videos` | `app.routers.worlds.upload_world_video` | `WorldRecord` | `frontend/src/api/worlds.ts` |
| `DELETE` | `/api/worlds/{world_id}/media/{media_id}` | `app.routers.worlds.delete_world_media` | `WorldRecord` | `frontend/src/api/worlds.ts` |
| `PATCH` | `/api/worlds/{world_id}/media/{media_id}` | `app.routers.worlds.update_world_media_label` | `WorldRecord` | `frontend/src/api/worlds.ts` |
| `GET` | `/api/worlds/{world_id}/media/{media_id}/impact` | `app.routers.worlds.get_world_media_delete_impact` | `dict` | `frontend/src/api/worlds.ts` |
| `DELETE` | `/api/worlds/{world_id}/media/{media_id}/video` | `app.routers.worlds.delete_world_media_video` | `WorldRecord` | `frontend/src/api/worlds.ts` |
| `POST` | `/api/worlds/{world_id}/movement-plan/suggest` | `app.routers.worlds.suggest_world_movement_plan` | `MovementPlanSuggestResponse` | `frontend/src/api/worlds.ts` |
| `POST` | `/api/worlds/{world_id}/seed-update` | `app.routers.worlds.apply_world_seed_update` | `WorldSeedUpdateResponse` | `frontend/src/api/worlds.ts` |
| `POST` | `/api/worlds/{world_id}/seed-update/dismiss` | `app.routers.worlds.dismiss_world_seed_update` | `WorldRecord` | `frontend/src/api/worlds.ts` |

## 2. SQLite Schema (`backend/app/db/schema.sql`)

```mermaid
erDiagram
    campaigns ||--o{ campaign_appointment_history : references
    campaigns ||--o{ campaign_chapters : references
    turn_nodes ||--o{ campaign_chapters : references
    campaigns ||--o{ campaign_character_memories : references
    characters ||--o{ campaign_character_memories : references
    campaigns ||--o{ campaign_characters : references
    characters ||--o{ campaign_characters : references
    campaigns ||--o{ campaign_container_lore_overrides : references
    location_containers ||--o{ campaign_container_lore_overrides : references
    campaigns ||--o{ campaign_location_lore_overrides : references
    location_nodes ||--o{ campaign_location_lore_overrides : references
    campaigns ||--o{ campaign_lore_tombstones : references
    turn_nodes ||--o{ campaign_lore_tombstones : references
    campaigns ||--o{ campaign_spatial_overrides : references
    turn_nodes ||--o{ campaign_spatial_overrides : references
    characters ||--o{ campaigns : references
    personas ||--o{ campaigns : references
    prompt_presets ||--o{ campaigns : references
    users ||--o{ campaigns : references
    worlds ||--o{ campaigns : references
    characters ||--o{ character_states : references
    location_nodes ||--o{ character_states : references
    turn_nodes ||--o{ character_states : references
    characters ||--o{ character_versions : references
    campaigns ||--o{ characters : references
    location_nodes ||--o{ characters : references
    users ||--o{ characters : references
    worlds ||--o{ characters : references
    campaigns ||--o{ episodic_chunks : references
    turn_nodes ||--o{ episodic_chunks : references
    campaigns ||--o{ gm_chat_messages : references
    turn_nodes ||--o{ gm_chat_messages : references
    location_containers ||--o{ location_containers : references
    media_assets ||--o{ location_containers : references
    worlds ||--o{ location_containers : references
    location_nodes ||--o{ location_edges : references
    worlds ||--o{ location_edges : references
    location_containers ||--o{ location_nodes : references
    media_assets ||--o{ location_nodes : references
    worlds ||--o{ location_nodes : references
    campaigns ||--o{ location_props : references
    location_nodes ||--o{ location_props : references
    worlds ||--o{ location_props : references
    campaigns ||--o{ lore_nodes : references
    location_containers ||--o{ lore_nodes : references
    location_nodes ||--o{ lore_nodes : references
    worlds ||--o{ lore_nodes : references
    media_assets ||--o{ media_assets : references
    users ||--o{ media_assets : references
    turn_nodes ||--o{ persona_turn_states : references
    users ||--o{ personas : references
    campaigns ||--o{ pov_handover_cache : references
    characters ||--o{ pov_handover_cache : references
    turn_nodes ||--o{ pov_handover_cache : references
    users ||--o{ prompt_presets : references
    users ||--o{ providers : references
    users ||--o{ staged_character_ownership : references
    users ||--o{ system_prompt_overrides : references
    campaigns ||--o{ turn_nodes : references
    characters ||--o{ turn_nodes : references
    turn_nodes ||--o{ turn_nodes : references
    characters ||--o{ turn_pov_views : references
    turn_nodes ||--o{ turn_pov_views : references
    prompt_presets ||--o{ user_model_settings : references
    users ||--o{ user_model_settings : references
    users ||--o{ user_notes : references
    users ||--o{ user_passkeys : references
    users ||--o{ user_sessions : references
    users ||--o{ user_themes : references
    users ||--o{ webauthn_challenges : references
    users ||--o{ workspace_gm_messages : references
    media_assets ||--o{ world_media_links : references
    worlds ||--o{ world_media_links : references
    location_nodes ||--o{ world_state_snapshots : references
    turn_nodes ||--o{ world_state_snapshots : references
    users ||--o{ worlds : references
```

| Table | Foreign-Key Parents |
| :--- | :--- |
| `users` | — |
| `user_themes` | `users` |
| `user_passkeys` | `users` |
| `user_sessions` | `users` |
| `prompt_presets` | `users` |
| `system_prompt_overrides` | `users` |
| `user_model_settings` | `prompt_presets`, `users` |
| `worlds` | `users` |
| `media_assets` | `media_assets`, `users` |
| `world_media_links` | `media_assets`, `worlds` |
| `location_containers` | `location_containers`, `media_assets`, `worlds` |
| `location_nodes` | `location_containers`, `media_assets`, `worlds` |
| `location_props` | `campaigns`, `location_nodes`, `worlds` |
| `location_edges` | `location_nodes`, `worlds` |
| `characters` | `campaigns`, `location_nodes`, `users`, `worlds` |
| `character_versions` | `characters` |
| `personas` | `users` |
| `campaigns` | `characters`, `personas`, `prompt_presets`, `users`, `worlds` |
| `campaign_characters` | `campaigns`, `characters` |
| `campaign_character_memories` | `campaigns`, `characters` |
| `lore_nodes` | `campaigns`, `location_containers`, `location_nodes`, `worlds` |
| `campaign_location_lore_overrides` | `campaigns`, `location_nodes` |
| `campaign_container_lore_overrides` | `campaigns`, `location_containers` |
| `turn_nodes` | `campaigns`, `characters`, `turn_nodes` |
| `world_state_snapshots` | `location_nodes`, `turn_nodes` |
| `campaign_lore_tombstones` | `campaigns`, `turn_nodes` |
| `campaign_spatial_overrides` | `campaigns`, `turn_nodes` |
| `character_states` | `characters`, `location_nodes`, `turn_nodes` |
| `pov_handover_cache` | `campaigns`, `characters`, `turn_nodes` |
| `turn_pov_views` | `characters`, `turn_nodes` |
| `persona_turn_states` | `turn_nodes` |
| `episodic_chunks` | `campaigns`, `turn_nodes` |
| `vector_entries` | — |
| `user_notes` | `users` |
| `staged_character_ownership` | `users` |
| `webauthn_challenges` | `users` |
| `app_meta` | — |
| `providers` | `users` |
| `chloromancer_runs` | — |
| `admin_messages` | — |
| `gm_chat_messages` | `campaigns`, `turn_nodes` |
| `workspace_gm_messages` | `users` |
| `campaign_chapters` | `campaigns`, `turn_nodes` |
| `campaign_appointment_history` | `campaigns` |
| `schema_migrations` | — |

## 3. Domain Package File Index

### Backend (`backend/app/`)

#### `app`

| File | Summary |
| :--- | :--- |
| `backend/app/__init__.py` | CyberCantina Backend Application. |

#### `app.auth`

| File | Summary |
| :--- | :--- |
| `backend/app/auth.py` | Authentication, Password Hashing (Argon2id), WebAuthn Passkeys, and 24h Sliding Sessions. |

#### `app.config`

| File | Summary |
| :--- | :--- |
| `backend/app/config.py` | Configuration management for CyberCantina LLM roles and memory settings. |

#### `app.db`

| File | Summary |
| :--- | :--- |
| `backend/app/db/__init__.py` | Database, graph repository, and vector store layer. |
| `backend/app/db/connection.py` | Shared SQLite connection lifecycle and transaction Unit-of-Work manager. |
| `backend/app/db/provider_store.py` | SQLite persistence for LLM providers (tenant-scoped, optimistic concurrency, sealed secrets). |
| `backend/app/db/repository.py` | Branch-aware SQLite repository for Worlds, Characters, Spatial Graph, and Turn Trees. |
| `backend/app/db/seed.py` | Default showcase scenario seeder ('The Green Lie' & 'Yulia Halim'). |
| `backend/app/db/seed_catalog.py` | Central registry and version-check helpers for built-in showcase seeds. |
| `backend/app/db/seed_updates.py` | Player-triggered update and dismissal operations for seeded worlds and characters. |
| `backend/app/db/subrepos/__init__.py` | Composed domain sub-repositories and typed forwarding facade. |
| `backend/app/db/subrepos/admin_messages.py` | Admin communication messages persistence composed sub-repository. |
| `backend/app/db/subrepos/chapters.py` | Branch-aware SQLite persistence for user-defined campaign chapters. |
| `backend/app/db/subrepos/chloromancer.py` | Chloromancer housekeeping run-history composed sub-repository. |
| `backend/app/db/subrepos/facade.py` | Explicit typed forwarding facade delegating composed sub-repository methods. |
| `backend/app/db/subrepos/gm_chat.py` | Branch-aware SQLite persistence for out-of-character Neuromancer GM Talk messages. |
| `backend/app/db/subrepos/notes.py` | User notes persistence composed sub-repository. |
| `backend/app/db/subrepos/prompt_presets.py` | Prompt preset CRUD (sparse preset overrides) and policy-aware effective prompt resolution. |
| `backend/app/db/subrepos/system_prompts.py` | Server-global Admin System Prompt sparse overrides composed sub-repository. |
| `backend/app/db/subrepos/themes.py` | User UI theme library CRUD, active selection, and background asset refcounting. |
| `backend/app/db/subrepos/user_model_settings.py` | Per-user model settings persistence composed sub-repository. |
| `backend/app/db/subrepos/workspace_gm.py` | User-scoped SQLite persistence for out-of-campaign Workspace Neuromancer messages. |
| `backend/app/db/turn_verbatim.py` | Pure verbatim turn vector specification builder, whisper sanitizer, and missing-turn collector. |
| `backend/app/db/vector_backfill.py` | Idempotent async vector backfill helpers for turn_verbatim and legacy location Major Events. |
| `backend/app/db/vector_math.py` | Embedding helpers, lexical TF-IDF activations, MMR, and RRF math. |
| `backend/app/db/vector_store.py` | Hybrid semantic vector store and branch-aware memory retrieval. |

#### `app.db.migrations`

| File | Summary |
| :--- | :--- |
| `backend/app/db/migrations/__init__.py` | SQLite migration registry and legacy schema upgrade helpers. |
| `backend/app/db/migrations/legacy_backfills.py` | Idempotent legacy row backfills and built-in prompt preset synchronization. |
| `backend/app/db/migrations/legacy_columns.py` | Declarative idempotent baseline column and index reconciler. |
| `backend/app/db/migrations/legacy_edges.py` | Legacy `location_edges` schema rebuilds and compass-direction backfills. |
| `backend/app/db/migrations/legacy_lore.py` | Legacy `lore_nodes` schema rebuild and category/tag sanitization. |
| `backend/app/db/migrations/legacy_media.py` | Legacy media_assets unification and theme-scope CHECK migrations. |
| `backend/app/db/migrations/legacy_pre_ddl.py` | Pre-DDL legacy schema upgrades required before executing schema.sql. |
| `backend/app/db/migrations/registry.py` | Append-only numbered SQLite migration registry and execution engine. |
| `backend/app/db/migrations/versions/__init__.py` | Append-only numbered SQLite migrations. |
| `backend/app/db/migrations/versions/m0001_prompt_governance_and_system_prompts.py` | Add server-global system_prompt_overrides table and compact custom presets to sparse diffs. |
| `backend/app/db/migrations/versions/m0002_chapter_actor_profile.py` | Add optional chapter_actor_profile_json column to user_model_settings. |
| `backend/app/db/migrations/versions/m0003_lore_event_timestamp.py` | Add event_timestamp to lore_nodes and backfill legacy Major Event titles/records. |
| `backend/app/db/migrations/versions/m0004_workspace_gm_messages.py` | Create workspace_gm_messages table for out-of-campaign Workspace Neuromancer. |
| `backend/app/db/migrations/versions/m0005_character_default_starting_location.py` | Add default_starting_location_id column to characters. |
| `backend/app/db/migrations/versions/m0006_character_default_routine.py` | Add default_routine_json column to characters. |
| `backend/app/db/migrations/versions/m0007_remove_location_is_hub.py` | Drop legacy is_hub column from location_nodes and scrub override metadata. |
| `backend/app/db/migrations/versions/m0008_appointment_history.py` | Add campaign_appointment_history table for archived terminal appointments. |
| `backend/app/db/migrations/versions/m0009_gm_chapter_proposals.py` | Add chapter_proposals_json column to gm_chat_messages. |
| `backend/app/db/migrations/versions/m0010_world_bundled_characters.py` | Add world-bundled character scope, address aliases, met tracking, and nullable campaign character_id. |
| `backend/app/db/migrations/versions/m0011_spatial_access_core.py` | Add unlocks_links_json, edge_block_overrides_json, and player_bypass_blocked_links_json columns. |
| `backend/app/db/migrations/versions/m0012_gm_spatial_access_proposals.py` | Add spatial_access_proposals_json column to gm_chat_messages. |
| `backend/app/db/migrations/versions/m0013_neuromancer_npc_creation.py` | Add characters.origin_campaign_id and gm_chat_messages.character_proposals_json. |
| `backend/app/db/migrations/versions/m0014_unified_actors_and_fog_of_war.py` | Add campaign_persona scope, actor POV columns, retirement flags, and fog-of-war state. |
| `backend/app/db/migrations/versions/m0015_persona_autonomous_profile.py` | Add personas.autonomous_profile_json column for autonomous Persona handover profiles. |
| `backend/app/db/migrations/versions/m0016_live_viewpoint_switching.py` | Add live POV switching, autonomy stance, paused transit anchor, and handover cache. |
| `backend/app/db/migrations/versions/m0017_turn_pov_views.py` | Add turn_pov_views prefix-invariant POV projection cache table. |
| `backend/app/db/migrations/versions/m0018_pov_replay_mode_default.py` | Update default pov_replay_mode from 'cut' to 'replay' for campaigns without a cut anchor. |
| `backend/app/db/migrations/versions/m0019_item_directives.py` | Add directives column to location_props table. |
| `backend/app/db/migrations/versions/m0020_turn_original_raw_prose.py` | Add nullable original_raw_prose column to turn_nodes table. |

#### `app.db.repos`

| File | Summary |
| :--- | :--- |
| `backend/app/db/repos/__init__.py` | Domain repository mixins composed into CantinaRepository. |
| `backend/app/db/repos/appointment_history.py` | Branch-safe archived appointment history repository mixin. |
| `backend/app/db/repos/arrival_descriptions.py` | Pure helpers for resolving cosmetic first-visit arrival description cards. |
| `backend/app/db/repos/auth_users.py` | Users, passkeys, sessions, and per-user model settings persistence. |
| `backend/app/db/repos/base.py` | Core SQLite connection, media helpers, and vector/provider bindings. |
| `backend/app/db/repos/campaign_bundled_helpers.py` | Lifecycle, met-character tracking, and cleanup helpers for campaign-created bundled cast. |
| `backend/app/db/repos/campaign_defaults.py` | Initial campaign defaults, persona resolution, party normalization, and Turn-0 prose helpers. |
| `backend/app/db/repos/campaign_lore_items/__init__.py` | Campaign item, lore, and location prop repository mixins compatibility facade. |
| `backend/app/db/repos/campaign_lore_items/items.py` | Campaign character/persona inventory item equip/add/update/remove mixin. |
| `backend/app/db/repos/campaign_lore_items/lore.py` | Campaign scoped world/location/container lore update mixins. |
| `backend/app/db/repos/campaign_lore_items/lore_entries.py` | Campaign single-lore entry upserts, reveal toggles, and major-event CRUD. |
| `backend/app/db/repos/campaign_lore_items/persona_items.py` | Campaign player persona inventory item add/equip/unequip/update/remove mixin. |
| `backend/app/db/repos/campaign_lore_items/props.py` | Campaign location prop overrides, reveal toggles, and inventory transfers. |
| `backend/app/db/repos/campaign_map_update.py` | Campaign full map bulk update and spatial synchronization. |
| `backend/app/db/repos/campaign_routine_helpers.py` | Campaign creation and mid-campaign character routine validation/building helpers. |
| `backend/app/db/repos/campaign_spatial/__init__.py` | Campaign spatial repository mixins compatibility facade. |
| `backend/app/db/repos/campaign_spatial/access_overrides.py` | Branch-scoped spatial edge lock overrides and player standing access mixin. |
| `backend/app/db/repos/campaign_spatial/appointment_groups.py` | Repository helpers for appointment runtime restoration, D2 locks, D3 group ops, and mirroring. |
| `backend/app/db/repos/campaign_spatial/edges.py` | Campaign linked-location creation and branch-safe edge CRUD mixin. |
| `backend/app/db/repos/campaign_spatial/hydration.py` | Campaign spatial overrides, Clerk location mutations, and SQLite row mappers. |
| `backend/app/db/repos/campaign_spatial/override_helpers.py` | Low-level SQLite connection persistence helpers for manual spatial/party overrides. |
| `backend/app/db/repos/campaign_spatial/overrides.py` | Campaign location, character relocation, physical state, and objective overrides. |
| `backend/app/db/repos/campaign_spatial/parties_and_plans.py` | NPC party creation/disbanding and campaign movement plan mutations. |
| `backend/app/db/repos/campaign_spatial/plan_merge.py` | Pure helper functions for merging and validating layered MovementPlan updates. |
| `backend/app/db/repos/campaigns.py` | Campaign creation, membership, and prompt preset assignment. |
| `backend/app/db/repos/chapters.py` | Compatibility shim preserving ``ChapterBoundaryConflictError`` import path. |
| `backend/app/db/repos/character_clone_helpers.py` | Extracted character row hydration, SQL insert, and campaign usage helpers. |
| `backend/app/db/repos/character_draft_helpers.py` | Extracted character draft conversion and library/cast cloning helpers. |
| `backend/app/db/repos/character_routine_helpers.py` | Validation, serialization, and remapping helpers for character default routines. |
| `backend/app/db/repos/character_versions.py` | Character updates, version history snapshots/restores, and campaign memory edits. |
| `backend/app/db/repos/characters.py` | Character creation, access checks, media staging, portraits/gallery, and soft-deletion. |
| `backend/app/db/repos/fog_of_war.py` | Deterministic fog-of-war discovery seeding, merging, and legacy fallback helpers. |
| `backend/app/db/repos/legacy_persona_materialization.py` | Lazy `'campaign_persona'` materialization for legacy pre-m0014 campaigns. |
| `backend/app/db/repos/media_assets.py` | Unified media asset persistence, 1:1 linked-video lifecycle, hydration, and admin purge. |
| `backend/app/db/repos/persona_helpers.py` | SQLite row hydration and media-reference helpers for personas. |
| `backend/app/db/repos/personas.py` | Player personas and dynamic campaign persona turn state. |
| `backend/app/db/repos/pov_switch_helpers.py` | Transactional helpers for live POV switching, handover cache, and autonomous persona updates. |
| `backend/app/db/repos/pov_view_helpers.py` | Prefix-invariant turn POV projection persistence and un-cached replay selection. |
| `backend/app/db/repos/schema_init.py` | SQLite DDL initialization and migration orchestrator. |
| `backend/app/db/repos/spatial_access_helpers.py` | Branch-scoped spatial edge lock overrides and standing access SQLite helpers. |
| `backend/app/db/repos/turns/__init__.py` | Turn repository mixins compatibility facade. |
| `backend/app/db/repos/turns/bundles.py` | Active branch state bundle assembly, turn deltas, and secret masking filters. |
| `backend/app/db/repos/turns/episodes_and_rollback.py` | Episodic chunk vector persistence, last-turn deletion, and branch rollback. |
| `backend/app/db/repos/turns/post_clerk.py` | Phase 5 post-clerk turn snapshot and character-state commit mixin. |
| `backend/app/db/repos/turns/props_and_hydration.py` | Location prop resolution and turn/character snapshot hydration. |
| `backend/app/db/repos/turns/prose_edit.py` | Repository mixin for manual prose tweaking, revert, and scoped mass search/replace. |
| `backend/app/db/repos/turns/save_turn.py` | Turn node and initial snapshot persistence mixin. |
| `backend/app/db/repos/turns/slim_bundle.py` | Slim bundle projections, lightweight turn-tree queries, and lazy-loading endpoints. |
| `backend/app/db/repos/turns/slim_projections.py` | Pure projection helpers for slim campaign bundles, turn-tree summaries, and Markdown export. |
| `backend/app/db/repos/turns/subtree_delete.py` | Branch Graph subtree preview and atomic subtree/branch deletion repository mixin. |
| `backend/app/db/repos/world_cast.py` | World-bundled cast CRUD and library cloning repository mixin. |
| `backend/app/db/repos/world_locations.py` | Location containers, neighbors, and improvised location creation. |
| `backend/app/db/repos/worlds/__init__.py` | World repository mixins compatibility facade. |
| `backend/app/db/repos/worlds/cast_lifecycle.py` | World-bundled cast lifecycle helpers for world CoW forks, saves, deletes, and pruning. |
| `backend/app/db/repos/worlds/create.py` | World draft persistence and async pre-embedding creation mixin. |
| `backend/app/db/repos/worlds/history_clock_filter.py` | Pure temporal causality filter for Save World from Campaign history lore. |
| `backend/app/db/repos/worlds/media.py` | World media attachment CRUD, hydration, ownership, and delete-impact queries. |
| `backend/app/db/repos/worlds/read.py` | World read queries, scoped lore/prop hydration, and payload diff helpers. |
| `backend/app/db/repos/worlds/save_from_campaign.py` | Persist an active campaign branch's evolved world state via Save As or CoW Update Existing. |
| `backend/app/db/repos/worlds/save_from_campaign_materialize.py` | Pure materialization and base-world diff helpers for saving a campaign world. |
| `backend/app/db/repos/worlds/save_from_campaign_preview.py` | Preview, eligibility, and spoiler-safe projection helpers for saving a campaign world. |
| `backend/app/db/repos/worlds/update.py` | World CoW update orchestrators and pending-deletion lifecycle operations. |
| `backend/app/db/repos/worlds/update_graph.py` | Connection-scoped world graph and lore replacement helpers for update_world. |

#### `app.dependencies`

| File | Summary |
| :--- | :--- |
| `backend/app/dependencies.py` | Shared dependency injection, configuration resolution, and media utilities. |

#### `app.engine`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/__init__.py` | 4-Phase Agentic Turn Execution Engine. |

#### `app.engine.affective`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/affective/__init__.py` | CARE-v1 affective mathematics, lexical rendering, and post-turn appraisal package. |
| `backend/app/engine/affective/dynamics.py` | Continuous decay, Kalman mood updates, composure masking, and Gottman steps. |
| `backend/app/engine/affective/hydration.py` | Legacy snapshot hydration, seeding, and CARE state materialization. |
| `backend/app/engine/affective/lexical.py` | Lexical rendering (zero-raw-float PAD/CARE/edge descriptions for Zone 4). |
| `backend/app/engine/affective/models.py` | Mathematical constants, dataclasses, and low-level CARE helpers. |
| `backend/app/engine/affective/post_turn.py` | Post-turn CARE appraisal, salience clamping, and witness coupling. |
| `backend/app/engine/affective/target_resolution.py` | Relational target token canonicalization for CARE events and stance updates. |

#### `app.engine.affective_engine`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/affective_engine.py` | CARE-v1 Affective Mathematics, Lexical Rendering, Hydration & Post-Turn Appraisal Engine. |

#### `app.engine.appointment_extractor`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/appointment_extractor/__init__.py` | Opt-in Phase 5 Clerk extraction for explicitly agreed dialogue appointments. |
| `backend/app/engine/appointment_extractor/matching.py` | Pre-filters, attendee token resolution, plan rebuild, and co-present mirroring. |

#### `app.engine.appointment_outcome_effects`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/appointment_outcome_effects.py` | Shared pure appointment-outcome side-effect computation (history rows, no-show memories, CARE). |

#### `app.engine.bundled_activation`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/bundled_activation.py` | Deterministic pre-cognition wake-up gate and visibility promotion helpers for world-bundled cast. |

#### `app.engine.chapter_novelizer`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/chapter_novelizer.py` | Novel chapter transcript preparation, streaming novelization, and metadata synthesis. |

#### `app.engine.chapter_routing`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/chapter_routing.py` | Chapter novelization routing precedence, chapter-default execution, and digest builder. |

#### `app.engine.char_agent`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/char_agent/__init__.py` | Character Post-Turn State & Inventory Arbitration package. |
| `backend/app/engine/char_agent/agent.py` | Heuristic delta extraction and LLM character post-turn state agent. |
| `backend/app/engine/char_agent/inventory.py` | Permanent item locking, character inventory deltas, and contest arbitration. |
| `backend/app/engine/char_agent/matching.py` | Item token matching, mood normalization, and relationship stance formatting. |
| `backend/app/engine/char_agent/prompt_helpers.py` | Extracted Phase 5 character post-turn prompt assembly and invariant helpers. |
| `backend/app/engine/char_agent/remote_comms.py` | Phase 5 remote_comms post-turn character agent, constrained prompt, and invariant lock. |

#### `app.engine.character_agent`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/character_agent.py` | Character State Agent & Inventory Arbitration. |

#### `app.engine.choices`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/choices.py` | Pure engine logic, deterministic condition gating, and compliance for Director Choices. |

#### `app.engine.clerk`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/clerk/__init__.py` | Phase 5 async post-turn clerk & character state package. |
| `backend/app/engine/clerk/actor_disclosures.py` | Generalized pairwise secret disclosure detection and gossip propagation. |
| `backend/app/engine/clerk/appointment_outcomes.py` | Phase 5 Clerk post-lifecycle appointment outcomes: memories, CARE shifts, and history rows. |
| `backend/app/engine/clerk/context.py` | Shared execution context and resolution helpers for the Phase 5 clerk pipeline. |
| `backend/app/engine/clerk/episodic.py` | Episodic chunk witnesses, salience scoring, and structured LLM chunk summarization. |
| `backend/app/engine/clerk/fog_of_war_updates.py` | Per-character Fog-of-War live updates on travel, witnessed reveals, and gossip. |
| `backend/app/engine/clerk/gossip.py` | Scene-flag merging, prose-verified persona gossip exchange, and persona unlock tracking. |
| `backend/app/engine/clerk/heuristics.py` | Offline heuristic post-turn world and spatial/inventory delta extraction. |
| `backend/app/engine/clerk/inventory.py` | Inventory item normalization, removal matching, merging, and heuristic item deltas. |
| `backend/app/engine/clerk/inventory_clerk.py` | Conditional Step-2 structured Inventory Clerk (single owner of item mutations). |
| `backend/app/engine/clerk/inventory_custody.py` | Custody table collection and holder/item normalization for Step-2 Inventory Clerk. |
| `backend/app/engine/clerk/inventory_reconcile.py` | Single-owner Step-2 Inventory Clerk virtual custody simulation and reconciliation. |
| `backend/app/engine/clerk/item_transfers.py` | Phase 5 post-turn tracked item transfers, validation, and room-prop drop spawning. |
| `backend/app/engine/clerk/memories.py` | Heuristic character memory extraction, deduplication, resolution, and compaction. |
| `backend/app/engine/clerk/objectives.py` | Post-turn character Arc Objective transition guardrails. |
| `backend/app/engine/clerk/pipeline.py` | Phase 5 async post-turn clerk orchestrator and passive bystander fast-pathing. |
| `backend/app/engine/clerk/player_inventory.py` | Stage 4A.5 player / active-POV custody hydration and post-turn state settlement. |
| `backend/app/engine/clerk/remote_comms.py` | Phase 5 clerk helpers for dispatching and reconciling remote_comms participants. |
| `backend/app/engine/clerk/spatial_access_mutations.py` | Stage 4A.5 player custody settlement, Clerk candidate context, and spatial access mutations. |
| `backend/app/engine/clerk/spatial_improviser.py` | Phase 5 Stage 0 Step 2: conditional location hydration and mismatch disambiguation. |
| `backend/app/engine/clerk/stage0_dispatch.py` | Phase 5 clerk Stage 0: turn setup, prompt assembly, and parallel/sequential LLM dispatch. |
| `backend/app/engine/clerk/stage1_spatial.py` | Phase 5 clerk Stage 1: spatial transition resolution, duplicate-name guard, and geometry clamping. |
| `backend/app/engine/clerk/stage2_clock_reveals_props.py` | Phase 5 clerk Stage 2: world clock advancement, scene flags, secret/edge reveals, and prop claims. |
| `backend/app/engine/clerk/stage3_inventory_parties.py` | Phase 5 clerk Stage 3: inventory arbitration and deterministic party/spatial reconciliation. |
| `backend/app/engine/clerk/stage4_characters.py` | Phase 5 clerk Stage 4A: CharacterStateSnapshot reconciliation via CARE solver & witness coupling. |
| `backend/app/engine/clerk/stage4_movement_gossip.py` | Phase 5 clerk Stage 4B: off-screen multi-turn movement, party routine extraction, and gossip. |
| `backend/app/engine/clerk/stage5_memories_events_indexing.py` | Phase 5 clerk Stage 5: memory extraction/compaction, Major Events, persistence, and vector indexing. |
| `backend/app/engine/clerk/threshold.py` | Phase 5 clerk helpers for threshold characters, two-hook door enforcement, and admissions. |

#### `app.engine.clerk_placement`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/clerk_placement.py` | Clerk Scene Staging Engine for World-focused Campaign Starts. |

#### `app.engine.cognition`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/cognition/__init__.py` | Phase 3 Character Cognition & Hidden Thought Generation package. |
| `backend/app/engine/cognition/heuristics.py` | Offline heuristic cognition fallback and episodic memory recall selection. |
| `backend/app/engine/cognition/prompt_sections.py` | Extracted Phase 3 cognition prompt-section and post-processing helpers. |
| `backend/app/engine/cognition/remote_comms.py` | Phase 3 remote_comms cognition prompt builder, LLM runner, and heuristic fallback. |
| `backend/app/engine/cognition/runner.py` | Phase 3 character cognition LLM execution and multi-actor orchestration. |
| `backend/app/engine/cognition/threshold.py` | Phase 3 threshold cognition prompt builder, capability clamping, LLM runner, and fallback. |
| `backend/app/engine/cognition/xml_parser.py` | Cognition XML parsing, feeling attribute extraction, and text sanitization. |

#### `app.engine.context`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/context/__init__.py` | Phase 2 context scoping, Zone 1-4 prompt building, and turn bundle assembly. |
| `backend/app/engine/context/assembler.py` | Phase 2 turn context resolver and 4-zone prompt message assembler. |
| `backend/app/engine/context/item_directives.py` | Hold-only NPC item handling directives formatters for Phase 3 Cognition and Zone 4 Ephemeral. |
| `backend/app/engine/context/item_lore.py` | Triggered NPC and player persona item mini-lore and linked World Artifact injection. |
| `backend/app/engine/context/lore_scope.py` | Token budget estimation, actor context ceilings, working windows, container chains, and lore scoping. |
| `backend/app/engine/context/prompt_blocks.py` | Extracted Zone 2/3/4 and container-chain prompt formatting helpers. |
| `backend/app/engine/context/remote_comms.py` | Phase 2 remote_comms resolution, isolated recall, transit grounding, and Zone 4 rendering. |
| `backend/app/engine/context/threshold.py` | Phase 2 & Zone 4 threshold visitor cues, isolated RAG recall, and door-outcome rendering. |
| `backend/app/engine/context/transit_cue.py` | Compact Zone 4 / Phase 3 <recent_transit> cue builder for trailing fast-travel runs. |
| `backend/app/engine/context/zone1_static.py` | Zone 1 KV-cached static system prompt assembly and discovered-persona views. |
| `backend/app/engine/context/zone2_episodic.py` | Zone 2 LOD episodic memory rendering, vector recall packing, and compacted turn elevation. |
| `backend/app/engine/context/zone4_ephemeral.py` | Zone 4 ephemeral tail frame and elapsed snapshot state projection. |

#### `app.engine.fast_travel`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/fast_travel.py` | Pure fast-track exit eligibility evaluation and deterministic in-memory simulation. |

#### `app.engine.fast_travel_routing`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/fast_travel_routing.py` | Static fast-travel subgraph filtering and shortest-path Dijkstra planning. |

#### `app.engine.game_mechanics`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/game_mechanics.py` | Pure static loader, trigger matcher, scorer, and formatters for CyberCantina Game Mechanics. |

#### `app.engine.gm_codex`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/gm_codex.py` | Structured World Codex entry drafting, intent detection, and duplicate checking for GM Talk. |

#### `app.engine.gm_talk`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/gm_talk/__init__.py` | Out-of-character Neuromancer GM Talk engine: mention search, 3-layer spoiler gating, and hybrid RAG. |
| `backend/app/engine/gm_talk/context_builder.py` | Hybrid RAG + prompt assembly and offline fallback for GM Talk. |
| `backend/app/engine/gm_talk/filtering_and_visibility.py` | Linear reasoning-tag filtering and 3-layer active-branch / unlock_lore visibility gating. |
| `backend/app/engine/gm_talk/mentions.py` | Spoiler-gated `@` mention candidate search for GM Talk. |
| `backend/app/engine/gm_talk/serialization.py` | Spoiler-gated formatting and serialization for GM Talk entities, props, and @ pins. |

#### `app.engine.gm_tools`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/gm_tools/__init__.py` | Spoiler-gated read-only campaign tools, World Codex proposal tool, and bounded GM tool loop. |
| `backend/app/engine/gm_tools/chapter_proposals.py` | Validation, snapshot hashing, and hunk application for Campaign Neuromancer chapter proposals. |
| `backend/app/engine/gm_tools/chapter_tools.py` | Chapter reading and proposal-only editing tool handlers for Campaign Neuromancer. |
| `backend/app/engine/gm_tools/character_tools.py` | Campaign GM Talk NPC creation proposal tool handler and Player-Mode masking. |
| `backend/app/engine/gm_tools/definitions.py` | GM Talk tool schemas, prompt addenda, budgets, and status formatting. |
| `backend/app/engine/gm_tools/loop.py` | Tool dispatch execution and bounded multi-round GM Talk tool orchestration loop. |
| `backend/app/engine/gm_tools/movement_proposals.py` | Validation and draft generation for the `propose_movement_plan` GM tool. |
| `backend/app/engine/gm_tools/movement_queries.py` | Spoiler-gated movement inspection, proposal player-masking, and unmasked leaf loading. |
| `backend/app/engine/gm_tools/spatial_access_tools.py` | Spoiler-gated GM spatial access lookup, proposal staging, and player masking. |
| `backend/app/engine/gm_tools/world_and_turns.py` | Codex, campaign turn, entity, game rules, and Codex proposal tool handlers. |

#### `app.engine.llm`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/llm/__init__.py` | Modular LLM client helpers, transports, telemetry, and discovery subpackage. |
| `backend/app/engine/llm/discovery_and_target.py` | Call target resolution, URL normalization, and Ollama discovery/auto-config. |
| `backend/app/engine/llm/errors_and_tools.py` | Error types, safety/tool predicates, tool formatting, and JSON helpers for LLM calls. |
| `backend/app/engine/llm/facade_lookup.py` | Dynamic facade lookup and HTTP client protocol for ``app.engine.llm_client``. |
| `backend/app/engine/llm/telemetry_and_cache.py` | Prompt-cache breakpoint/usage helpers and turn telemetry recording for LLM calls. |
| `backend/app/engine/llm/transport_ollama.py` | Native Ollama (/api/chat) transport helpers with OpenAI-compatible fallthrough. |
| `backend/app/engine/llm/transport_openai.py` | OpenAI-compatible (/chat/completions) non-streaming, tool, and SSE streaming helpers. |
| `backend/app/engine/llm/transport_relay.py` | Browser Ollama / WebGPU local relay transport helpers for LLMClient. |

#### `app.engine.llm_client`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/llm_client.py` | Ollama-first & OpenAI-compatible LLM client facade preserving monkeypatch seams. |

#### `app.engine.mentions`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/mentions.py` | Targeted Character Mentions and Mixed Sensory Whisper Engine. |

#### `app.engine.model_router`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/model_router.py` | Situational model routing engine: fast-triggers, standalone classifier, priority & sticky state. |

#### `app.engine.movement`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/movement/__init__.py` | Deterministic off-screen shortest-path routing, multi-turn movement stepping, and spoiler masking. |
| `backend/app/engine/movement/advancement.py` | Mode 1 manual/patrol single-unit advancement and Mode 2 dispatch wrapper. |
| `backend/app/engine/movement/appointment_lifecycle.py` | Pass 2 multi-unit appointment lifecycle reconciliation, traces, and group end finalization. |
| `backend/app/engine/movement/appointment_replay.py` | Pass-2 trace assembly, bounded RELEASE replay, and post-Pass-2 on-scene unpausing. |
| `backend/app/engine/movement/appointment_trace.py` | Turn-local spatial trace segments and interval queries for Pass 2 appointment lifecycle. |
| `backend/app/engine/movement/appointments.py` | One-time dated appointment scheduling, lookahead conflict checks, and chronological tick logic. |
| `backend/app/engine/movement/excused_departure.py` | Excused departure step helper for overdue Mode 2 units. |
| `backend/app/engine/movement/masking.py` | Player-mode spoiler masking for movement plans, events, and recent arrivals. |
| `backend/app/engine/movement/orchestration.py` | Batch off-screen unit movement advancement, excused departures, and in-transit queries. |
| `backend/app/engine/movement/plan_builder.py` | MovementPlan construction and relocation rerouting. |
| `backend/app/engine/movement/routine_advancement.py` | Mode 2 daily clock routine single-unit advancement. |
| `backend/app/engine/movement/routine_support.py` | Shared Mode 2 tick state, on-scene hold helpers, and edge resolution for routine advancement. |
| `backend/app/engine/movement/routines.py` | Mode 2 daily clock routine schedule evaluation and occurrence rolling. |
| `backend/app/engine/movement/routing.py` | Leaf graph routing primitives, traversability rules, and unit representations. |
| `backend/app/engine/movement/threshold.py` | Off-screen threshold approach routing, waiting-visitor projection, and binary-search /wait clamping. |

#### `app.engine.npc_draft_hydration`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/npc_draft_hydration.py` | Pure schema-only compact NPC Quick-Edit normalization and WorldCastCreatePayload hydration. |

#### `app.engine.parties`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/parties/__init__.py` | Pure deterministic engine helpers for parties, /party slash parsing, co-location, and prompt directives. |
| `backend/app/engine/parties/appointment_cues.py` | Schedule, routine, and appointment cue-line formatting shared by Phase 3 Cognition and Zone 4. |
| `backend/app/engine/parties/cognition_prompts.py` | Phase 3 character cognition party, schedule-cue, invite, and travel-intent prompt rendering. |
| `backend/app/engine/parties/commands.py` | Parsing and validation for `/party` slash commands and PartyActionSpec requests. |
| `backend/app/engine/parties/intent_signals.py` | Travel intent enums, excused departure eligibility, and escort/mention text signals. |
| `backend/app/engine/parties/lifecycle.py` | Core party queries, co-location strictness reconciliation, and membership lifecycle mutations. |
| `backend/app/engine/parties/overrides.py` | Manual location override resolvers for player and individual NPC relocation. |
| `backend/app/engine/parties/reconciliation.py` | Phase 5 spatial destination resolution, party action commit, and movement rerouting. |
| `backend/app/engine/parties/route_departure.py` | Armed Mode 1 Route departure eligibility, suppression guards, and Phase 5 execution. |
| `backend/app/engine/parties/schedule_insight.py` | Two-tier passive schedule insight formatting, redaction, and Zone 4 scoping. |
| `backend/app/engine/parties/zone4_prompts.py` | Zone 4 prose-stage party, schedule-pressure, excused-departure, and movement-resolution rendering. |

#### `app.engine.phase1_pre`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/phase1_pre/__init__.py` | Phase 1: Auxiliary Pre-Turn Analyzer & Native RNG/Dice Mechanics Resolver. |
| `backend/app/engine/phase1_pre/analysis.py` | Async LLM Phase 1 Pre-Turn Analysis orchestration, speaker normalization, and choice resolution. |
| `backend/app/engine/phase1_pre/disclosures_and_dice.py` | Persona secret disclosure detection, native d20 tier classification/rolling, and speaker ordering. |
| `backend/app/engine/phase1_pre/heuristics.py` | Offline deterministic heuristic analyzer and entity keyword prioritization for Phase 1. |
| `backend/app/engine/phase1_pre/threshold.py` | Phase 1 & pre-Phase-1 helpers for bidirectional threshold interactions and /knock. |

#### `app.engine.phase2_context`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/phase2_context.py` | Phase 2: Context Builder, 4-Zone KV-Cache Prompt Assembly & Long-Term Memory Injection. |

#### `app.engine.phase3_actor`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/phase3_actor.py` | Backward-compatibility shim for Phase 3 Actor & Cognition. |

#### `app.engine.phase3_cognition`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/phase3_cognition.py` | Phase 3: Character Cognition & Hidden Thought Generation. |

#### `app.engine.phase4_clerk`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/phase4_clerk.py` | Backward-compatibility shim for Phase 4 Clerk. |

#### `app.engine.phase4_prose`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/phase4_prose.py` | Phase 4: Narrative Prose Generation & Streaming. |

#### `app.engine.phase5_clerk`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/phase5_clerk.py` | Phase 5: Async Post-Turn Clerk & Character State Engine. |

#### `app.engine.pov_handover`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/pov_handover.py` | CARE-v1 one-shot POV handover synthesis, stateless note refinement, and caching keys. |

#### `app.engine.pov_rewriter`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/pov_rewriter.py` | Strict prefix-invariant POV turn rewriter with pre-LLM whisper/cognition/secret sanitization. |

#### `app.engine.prop_spawn`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/prop_spawn.py` | Critical-success situational room prop generation with strict power bounds. |

#### `app.engine.routine_extractor`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/routine_extractor.py` | Constrained Clerk-model routine & route extraction for Magic Wand suggestions and opt-in party splits. |

#### `app.engine.spatial_access`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/spatial_access.py` | Pure effective spatial-access resolver and boundary edge projection helpers. |

#### `app.engine.spatial_geometry`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/spatial_geometry.py` | Pure 2D spatial geometry, visible-path routing, and ReDoS-safe travel cue helpers. |

#### `app.engine.telemetry`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/telemetry.py` | Turn-scoped ContextVar telemetry collector and Context Health classifier. |

#### `app.engine.workspace_gm`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/workspace_gm/__init__.py` | Out-of-campaign Global Workspace Neuromancer engine package. |
| `backend/app/engine/workspace_gm/asset_proposals.py` | Facade dispatching World, Character, and Persona proposals and atomic applies. |
| `backend/app/engine/workspace_gm/availability.py` | Effective GM model availability evaluator for Workspace Neuromancer. |
| `backend/app/engine/workspace_gm/character_lookup.py` | Shared world-aware character lookup and disambiguation helpers for Workspace Neuromancer. |
| `backend/app/engine/workspace_gm/character_proposal_collections.py` | Collection build/apply helpers for Character sparse-patch proposals (items, voice_anchors, memory_shards). |
| `backend/app/engine/workspace_gm/character_proposals.py` | Character sparse-patch proposal builder and atomic CoW applier for Workspace Neuromancer. |
| `backend/app/engine/workspace_gm/config_proposal_admin.py` | Admin global configuration proposal builder and atomic applier. |
| `backend/app/engine/workspace_gm/config_proposal_common.py` | Shared snapshot hashing, hard blocklist, and typed validators for Workspace Neuromancer config proposals. |
| `backend/app/engine/workspace_gm/config_proposal_routing.py` | Shared situational routing (`model_routing.*`) proposal builder and applier for user & admin scopes. |
| `backend/app/engine/workspace_gm/config_proposal_user.py` | User settings (`profile_preferences` & `user_model_settings`) proposal builder and atomic applier. |
| `backend/app/engine/workspace_gm/config_proposals.py` | Unified facade dispatching user and admin configuration proposals and atomic applies. |
| `backend/app/engine/workspace_gm/config_registry.py` | Role-scoped configuration allowlist and secret/path/admin redaction for Workspace Neuromancer. |
| `backend/app/engine/workspace_gm/context_builder.py` | Bounded context assembly, untrusted-asset fencing, and non-tool fallback for Workspace Neuromancer. |
| `backend/app/engine/workspace_gm/map_view.py` | Bounded, hierarchy-aware World map serializer with container filtering and pagination. |
| `backend/app/engine/workspace_gm/mentions.py` | Role-scoped `@` mention search across saved library assets, config sections, and mechanics. |
| `backend/app/engine/workspace_gm/note_proposals.py` | User Note sparse-patch proposal builder and atomic applier for Workspace Neuromancer. |
| `backend/app/engine/workspace_gm/persona_proposals.py` | Persona sparse-patch proposal builder and atomic applier for Workspace Neuromancer. |
| `backend/app/engine/workspace_gm/proposals_common.py` | Shared snapshot hashing, CoW counters, inline-edit merging, and curated proposal errors. |
| `backend/app/engine/workspace_gm/tool_schemas.py` | Role-scoped LLM function-tool definitions for Workspace Neuromancer. |
| `backend/app/engine/workspace_gm/tools.py` | Compact read-only tool definitions, RBAC-enforced executors, and bounded tool loop for Workspace Neuromancer. |
| `backend/app/engine/workspace_gm/world_cast_create_proposals.py` | Workspace Neuromancer world-bundled NPC creation proposal builder and atomic applier. |
| `backend/app/engine/workspace_gm/world_container_depth.py` | Container layer-level (depth 1-4) validation, icon sync, and batch helpers for Workspace GM. |
| `backend/app/engine/workspace_gm/world_proposals.py` | World sparse-patch proposal builder and atomic CoW applier for Workspace Neuromancer. |

#### `app.engine.world_clock`

| File | Summary |
| :--- | :--- |
| `backend/app/engine/world_clock.py` | In-world clock helpers: parsing, describing, advancing, and extracting narrative time hints. |

#### `app.errors`

| File | Summary |
| :--- | :--- |
| `backend/app/errors.py` | Shared leaf domain exception hierarchy for curated HTTP error responses. |

#### `app.housekeeping`

| File | Summary |
| :--- | :--- |
| `backend/app/housekeeping/__init__.py` | Chloromancer background housekeeping scheduler and maintenance jobs. |
| `backend/app/housekeeping/purge_admin_messages.py` | Chloromancer housekeeping job to purge deleted and expired admin messages. |
| `backend/app/housekeeping/purge_inactive.py` | Deterministic inactive-user purge job and dry-run preview for Chloromancer. |
| `backend/app/housekeeping/scheduler.py` | In-process async Chloromancer housekeeping scheduler. |

#### `app.main`

| File | Summary |
| :--- | :--- |
| `backend/app/main.py` | FastAPI entrypoint and application orchestrator for CyberCantina. |

#### `app.prompts`

| File | Summary |
| :--- | :--- |
| `backend/app/prompts/__init__.py` | Prompt presets and templating package for CyberCantina. |
| `backend/app/prompts/defaults.py` | Factory default prompt templates, preset definitions, and metadata for CyberCantina. |
| `backend/app/prompts/metadata.py` | Authoritative prompt scope, category taxonomy, and documentation metadata. |
| `backend/app/prompts/renderer.py` | Template rendering and validation engine for prompts. |
| `backend/app/prompts/system_defaults.py` | Factory default templates for newly surfaced server-global system prompts. |

#### `app.providers`

| File | Summary |
| :--- | :--- |
| `backend/app/providers/__init__.py` | Provider fleet: persistence-independent building blocks (endpoint, resolver, probe, seeder). |
| `backend/app/providers/capability_cache.py` | Process-local TTL/LRU capability cache and non-sampler HTTP 400/422 classification. |
| `backend/app/providers/effective_routing.py` | Resolution helpers for situational routing profiles and optional chapter model overrides. |
| `backend/app/providers/endpoint.py` | Leaf module (no app imports) holding the resolved-endpoint value object. |
| `backend/app/providers/gm_model_routing.py` | Pure resolution helpers for Clerk identity, Chapter profile, and GM Chapter Model overrides. |
| `backend/app/providers/local_relay.py` | In-memory WebSocket relay hub bridging backend LLM calls to browser-local drivers. |
| `backend/app/providers/models.py` | Model catalog parsing shared by probes and the legacy Ollama status call. |
| `backend/app/providers/openai_compat.py` | Generic OpenAI-compatible provider adapter and provider-specific extensions. |
| `backend/app/providers/openrouter_catalog.py` | Global singleton in-memory cache for OpenRouter model catalog. |
| `backend/app/providers/probe.py` | Provider health probing: bounded, single-flight, cached, SSRF-checked, secret-safe. |
| `backend/app/providers/reasoning.py` | Leaf reasoning-effort types, Smart-fast Auto resolution, and provider mapping helpers. |
| `backend/app/providers/references.py` | Find (and clear) everything that points at a provider: system roles and per-user overrides. |
| `backend/app/providers/resolver.py` | Resolve a role profile's ``provider_id`` to a callable endpoint, enforcing visibility at call time. |
| `backend/app/providers/samplers.py` | Leaf module defining Actor prose sampler schemas, canonical presets, and wire capability filtering. |
| `backend/app/providers/seeder.py` | One-way migration: derive providers from the pre-existing actor/clerk/embedding settings. |
| `backend/app/providers/settings_service.py` | Applying admin settings: reference validation, BYOP coupling, revision check, atomic persist. |
| `backend/app/providers/webgpu_catalog.py` | Curated WebGPU (WebLLM) model catalog and context ceilings. |

#### `app.routers`

| File | Summary |
| :--- | :--- |
| `backend/app/routers/__init__.py` | FastAPI APIRouter modules for CyberCantina. |
| `backend/app/routers/admin_housekeeping.py` | Admin housekeeping router for Chloromancer scheduler status, dry-run preview, and manual triggers. |
| `backend/app/routers/admin_messages.py` | Admin Communication Messages router (public Home delivery + admin CRUD/reorder/archive). |
| `backend/app/routers/auth.py` | Authentication, passkeys, user profiles, and admin user management router. |
| `backend/app/routers/campaigns.py` | Campaign Management, Turn Streaming & Spatial State API Router. |
| `backend/app/routers/characters.py` | Characters, versioning, SillyTavern importer, and character media router. |
| `backend/app/routers/enrich.py` | Router for the AI Magic Wand text enrichment service. |
| `backend/app/routers/error_boundary.py` | Shared non-campaign router error translation boundary. |
| `backend/app/routers/import_export.py` | FastAPI router for native CyberCantina archive (.zcc) export, auto-detect inspect, and commit. |
| `backend/app/routers/local_relay.py` | WebSocket endpoint and status API for the browser-local inference relay. |
| `backend/app/routers/mechanics.py` | Mechanics and dice preview API router. |
| `backend/app/routers/media.py` | Unified media asset serving, shared video upload staging helpers, and admin media purge routes. |
| `backend/app/routers/notes.py` | Private user notes router. |
| `backend/app/routers/personas.py` | User personas REST router. |
| `backend/app/routers/prompts.py` | Prompt presets, governance policy, and admin system prompt customization router. |
| `backend/app/routers/providers.py` | Provider fleet API: tenant-scoped CRUD, probing, and policy enforcement. |
| `backend/app/routers/settings.py` | Health, Ollama status, runtime settings, and user model overrides router. |
| `backend/app/routers/sse_keepalive.py` | Non-cancelling SSE keepalive heartbeat wrapper for long-running streaming endpoints. |
| `backend/app/routers/themes.py` | Router for user UI theme library management, activation, and background media uploads. |
| `backend/app/routers/workspace_gm.py` | Global Workspace Neuromancer REST & SSE streaming routes. |
| `backend/app/routers/world_cast.py` | World-bundled cast CRUD and non-destructive library cloning router. |
| `backend/app/routers/worlds.py` | Worlds and world creation wizard router. |

#### `app.routers.campaign_routes`

| File | Summary |
| :--- | :--- |
| `backend/app/routers/campaign_routes/__init__.py` | Campaign REST & SSE endpoints package. |
| `backend/app/routers/campaign_routes/chapter_routes.py` | REST and SSE streaming endpoints for user-defined campaign chapters. |
| `backend/app/routers/campaign_routes/create_helpers.py` | Campaign creation validation helpers extracted from crud_and_state router. |
| `backend/app/routers/campaign_routes/crud_and_state.py` | Campaign CRUD, branching, character membership, inventory equip, and turn deletion endpoints. |
| `backend/app/routers/campaign_routes/gm_chapter_routes.py` | Confirm and cancel REST endpoints for Campaign Neuromancer chapter update proposals. |
| `backend/app/routers/campaign_routes/gm_character_routes.py` | Confirm, cancel, and player-masking routes for GM Talk NPC creation proposals. |
| `backend/app/routers/campaign_routes/gm_proposal_routes.py` | Extracted GM movement proposal masking, confirm, and cancel endpoints. |
| `backend/app/routers/campaign_routes/gm_routes.py` | GM Talk ('Neuromancer') REST & SSE streaming routes. |
| `backend/app/routers/campaign_routes/gm_spatial_access_routes.py` | Confirm, cancel, and player-masking routes for GM Talk spatial access proposals. |
| `backend/app/routers/campaign_routes/guards.py` | Facade-safe campaign ownership checks, concurrency turn locks, and error curation. |
| `backend/app/routers/campaign_routes/lazy_turns_routes.py` | Lazy turn loading, windowing, turn inspection detail, bond history, and chapter prose endpoints. |
| `backend/app/routers/campaign_routes/persona_routes.py` | Campaign player persona inventory endpoints. |
| `backend/app/routers/campaign_routes/pov_routes.py` | Live viewpoint switching, handover synthesis/refinement, and mid-campaign Persona profile routes. |
| `backend/app/routers/campaign_routes/prose_diagnostics_routes.py` | Campaign prose slop diagnostics endpoint and router-layer summary/snooze helpers. |
| `backend/app/routers/campaign_routes/prose_edit_routes.py` | Campaign turn prose tweaking, revert, and scoped literal search/replace routes. |
| `backend/app/routers/campaign_routes/save_world_routes.py` | Campaign endpoints for saving an evolved campaign world into the World Library. |
| `backend/app/routers/campaign_routes/schemas_and_gate.py` | Campaign router instance, request schemas, concurrency turn gate, and monkeypatch resolver. |
| `backend/app/routers/campaign_routes/slim_context.py` | Request-scoped slim bundle projection context and FastAPI APIRoute wrapper. |
| `backend/app/routers/campaign_routes/spatial_routes.py` | Campaign linked-location, edge distance, map layout, and lore endpoints. |
| `backend/app/routers/campaign_routes/turn_delete_routes.py` | Campaign Branch Graph turn-subtree preview and deletion REST endpoints. |
| `backend/app/routers/campaign_routes/turn_exec/__init__.py` | Submodules for decomposed campaign turn execution Stages 0-5. |
| `backend/app/routers/campaign_routes/turn_exec/context_helpers.py` | Extracted helper functions for turn execution context setup and Phase 1 prep. |
| `backend/app/routers/campaign_routes/turn_exec/context_setup.py` | Campaign turn execution setup: branch/room loading, slash commands, and message validation. |
| `backend/app/routers/campaign_routes/turn_exec/fast_travel_exec.py` | Fast-track exit & multi-hop `/travel` execution stage inside the turn pipeline. |
| `backend/app/routers/campaign_routes/turn_exec/phase1_to_3.py` | Campaign turn execution Phases 1-3: routing, pre-analysis, discovery, RAG context, and cognition. |
| `backend/app/routers/campaign_routes/turn_exec/phase4_stream.py` | Campaign turn execution Phase 4: prose streaming, content-filter fallback, and turn save. |
| `backend/app/routers/campaign_routes/turn_exec/phase5_dispatch.py` | Campaign turn execution Phase 5: shielded post-turn clerk worker and Phase 5 retry. |
| `backend/app/routers/campaign_routes/turn_exec/types.py` | Shared execution state, queue sentinels, and facade resolution for campaign turn execution. |
| `backend/app/routers/campaign_routes/turn_streaming.py` | Campaign turn execution pipeline facade, SSE streaming, and synchronous turn submission. |

#### `app.schemas`

| File | Summary |
| :--- | :--- |
| `backend/app/schemas/__init__.py` | Pydantic v2 data contracts for CyberCantina. |
| `backend/app/schemas/actor_identity.py` | Deterministic legacy actor-identity resolution helpers for unified actor IDs. |
| `backend/app/schemas/admin_messages.py` | Pydantic v2 schemas for Admin Communication Messages. |
| `backend/app/schemas/affective.py` | Core Pydantic schemas, enums, and archetype presets for the CARE psychology engine. |
| `backend/app/schemas/appointments.py` | Leaf schemas and write-path validation helpers for dated appointments and attendees. |
| `backend/app/schemas/auth.py` | Pydantic schemas for Multi-User Authentication, WebAuthn Passkeys, Profile, and Admin. |
| `backend/app/schemas/chapter.py` | Leaf schemas for user-defined campaign chapters and novelization. |
| `backend/app/schemas/character/__init__.py` | Character, psyche, memory shard, and cognition schemas. |
| `backend/app/schemas/character/items_and_markup.py` | Character inventory items, mood presets, and markup sanitization schemas. |
| `backend/app/schemas/character/records.py` | Canonical character records, objectives, memory shards, and update payloads. |
| `backend/app/schemas/character/runtime.py` | Runtime character cognition blocks, join metadata, and snapshot contracts. |
| `backend/app/schemas/character/wizard.py` | Character wizard pass outputs, extraction DTOs, and seed conversion. |
| `backend/app/schemas/character/world_cast_payloads.py` | World-bundled cast creation, import, and library copy payload schemas. |
| `backend/app/schemas/enrich.py` | Pydantic schemas for the AI Magic Wand text enrichment endpoint. |
| `backend/app/schemas/gm.py` | Leaf Pydantic v2 schemas for GM Talk ('Neuromancer') out-of-character chat. |
| `backend/app/schemas/gm_spatial_access.py` | Leaf Pydantic v2 schemas for Neuromancer GM Talk spatial access & lock proposals. |
| `backend/app/schemas/housekeeping.py` | Pydantic v2 schemas for Chloromancer housekeeping scheduler and purge previews. |
| `backend/app/schemas/import_export.py` | Schemas for native CyberCantina archive (.zcc) export and import. |
| `backend/app/schemas/json_schema.py` | Shared typed helpers for Pydantic v2 constrained JSON schema generation. |
| `backend/app/schemas/llm_tools.py` | Leaf Pydantic v2 schemas for provider-agnostic LLM tool definitions and calls. |
| `backend/app/schemas/mechanics.py` | Schemas for mechanics checks, previews, and dice calculations. |
| `backend/app/schemas/note.py` | Schemas for User Notes. |
| `backend/app/schemas/party.py` | Leaf schemas for traveling parties, cognitive invite/travel intents, and party events. |
| `backend/app/schemas/persona.py` | User persona, knowledge visibility, and dynamic state schemas. |
| `backend/app/schemas/physical.py` | Leaf physical stance & motion continuity schemas, normalization, and staleness resolution. |
| `backend/app/schemas/pov.py` | Leaf schemas for live viewpoint switching, handover synthesis cache, and autonomy stance. |
| `backend/app/schemas/prompt.py` | Schemas for Prompt Presets, Template Customization, Governance, and Documentation. |
| `backend/app/schemas/prose_diagnostics.py` | Leaf Pydantic v2 schemas for clean-room campaign prose repetition diagnostics. |
| `backend/app/schemas/prose_edit.py` | Leaf Pydantic schemas for manual turn prose editing and scoped mass search/replace. |
| `backend/app/schemas/provider.py` | Pydantic schemas and domain records for LLM providers. |
| `backend/app/schemas/routing.py` | Leaf Pydantic v2 schemas and starter templates for situational model routing. |
| `backend/app/schemas/samplers.py` | Pydantic schema re-exports for Actor prose sampler presets and configuration. |
| `backend/app/schemas/seed.py` | Leaf schemas for showcase/seed update inspection, confirmation, and dismissal. |
| `backend/app/schemas/spatial_links.py` | Leaf spatial link override and directed-edge key schemas. |
| `backend/app/schemas/telemetry.py` | Leaf Pydantic v2 schemas for per-turn LLM token usage and Context Health telemetry. |
| `backend/app/schemas/theme.py` | Leaf Pydantic schemas and built-in presets for customizable UI themes. |
| `backend/app/schemas/turn/__init__.py` | Turn pipeline, mechanics/RNG, state snapshot, and campaign tree schemas. |
| `backend/app/schemas/turn/delete_preview.py` | Schemas for Branch Graph subtree deletion previews and execution requests. |
| `backend/app/schemas/turn/post_turn_deltas.py` | Character post-turn deltas, arbitration rulings, and consolidated state deltas. |
| `backend/app/schemas/turn/post_turn_world.py` | Post-turn improvised topology, extracted memories, and world delta schemas. |
| `backend/app/schemas/turn/pre_turn.py` | Pre-turn analysis, whispers, dice/choice specs, and snapshot preamble schemas. |
| `backend/app/schemas/turn/progress_and_episodes.py` | Turn pipeline SSE progress events and episodic chunk schemas. |
| `backend/app/schemas/turn/records_and_requests.py` | Turn node records, campaign bundles, deltas, and turn submit payloads. |
| `backend/app/schemas/turn/slim_bundle.py` | Leaf schemas for slim campaign bundles, turn-tree summaries, and lazy endpoints. |
| `backend/app/schemas/unsupported.py` | Shared bounded validation helpers for entity unsupported_fields extension containers. |
| `backend/app/schemas/workspace_gm.py` | Leaf Pydantic v2 schemas for Global Workspace Neuromancer out-of-campaign assistant. |
| `backend/app/schemas/world/__init__.py` | World settings, spatial topology graph, and lore schemas. |
| `backend/app/schemas/world/drafts.py` | World wizard seed, LLM output, and topology draft schemas. |
| `backend/app/schemas/world/edges_and_directions.py` | Edge distance, speed, compass direction, and lore-category normalizers. |
| `backend/app/schemas/world/entities.py` | Core persisted world topology, lore, prop, container, and edge entities. |
| `backend/app/schemas/world/lore_timestamps.py` | Pure stdlib helpers for lore `event_timestamp` normalization, formatting, and prefix cleanup. |
| `backend/app/schemas/world/records.py` | Top-level world records, commit payloads, and campaign lore/prop update DTOs. |
| `backend/app/schemas/world/save_from_campaign.py` | Schemas for saving an active campaign's evolved world state to the World Library. |
| `backend/app/schemas/world/validation_and_unsupported.py` | Spatial hierarchy validators, reachability checks, and unsupported-field cleaners. |

#### `app.security`

| File | Summary |
| :--- | :--- |
| `backend/app/security/__init__.py` | Security helpers: secret encryption at rest and outbound URL policy. |
| `backend/app/security/log_sanitize.py` | Log sanitation helpers preventing CR/LF log injection. |
| `backend/app/security/media_path.py` | Safe filesystem path validation and resolution helpers for character media assets. |
| `backend/app/security/rate_limit.py` | Thread-safe, bounded-memory sliding-window rate limiter for auth and upload endpoints. |
| `backend/app/security/secret_box.py` | Encryption at rest for provider credentials (Fernet, auto-generated key file). |
| `backend/app/security/transport.py` | Trusted-proxy transport inspection, client IP extraction, and cookie/HSTS security helpers. |
| `backend/app/security/url_policy.py` | Outbound URL normalization and SSRF policy for provider endpoints. |
| `backend/app/security/zcc_crypto.py` | Streaming authenticated encryption envelope (ZCCENC01) for password-protected .zcc archives. |

#### `app.services`

| File | Summary |
| :--- | :--- |
| `backend/app/services/__init__.py` | Application-layer services orchestrating domain workflows (`import_export_service`). |
| `backend/app/services/import_export_service.py` | Facade for packaging, inspecting, and ingesting CyberCantina archives (.zcc). |
| `backend/app/services/prose_auto_guidance.py` | Deterministic recency-gated Auto Mode selection, snooze/cooldown logic, and summary builder. |
| `backend/app/services/prose_diagnostics.py` | Clean-room statistical analyzer for campaign prose repetition, clichés, openers, Auto Mode, and impact. |
| `backend/app/services/prose_diagnostics_core.py` | Shared linear tokenization, branch resolution, and core extraction for prose diagnostics. |
| `backend/app/services/prose_diagnostics_impact.py` | Deterministic per-turn attribution, branch trends, and before/after effectiveness scoring. |
| `backend/app/services/prose_diagnostics_lexicon.py` | Clean-room static stopwords, abbreviations, and roleplay tic-family lexicons for prose diagnostics. |
| `backend/app/services/prose_diagnostics_scoping.py` | Actor scoping, location-prop exemption, character-card indexing, and Phase 1->4 filtering. |
| `backend/app/services/prose_replace.py` | Pure deterministic prose hygiene and linear literal search/replace engine. |
| `backend/app/services/video_processor.py` | Streaming upload staging, ffprobe container/codec validation, and ffmpeg first-frame extraction. |
| `backend/app/services/zcc/__init__.py` | Modular CyberCantina (.zcc) import, export, staging, and campaign I/O subpackage. |
| `backend/app/services/zcc/campaign_export.py` | Campaign bundle extraction helpers for .zcc v2 archive export. |
| `backend/app/services/zcc/campaign_ingest_state.py` | Campaign runtime snapshot, state, vector, and atomic orchestrator for .zcc import. |
| `backend/app/services/zcc/campaign_ingest_structure.py` | Campaign header, cast, turn tree, improvised spatial, and lore ingestion helpers. |
| `backend/app/services/zcc/campaign_remap_core.py` | Turn graph helpers, entity/spatial ID remappers, and embedding resolution for .zcc campaigns. |
| `backend/app/services/zcc/campaign_remap_turns.py` | Turn JSON, GM proposal, affective state, and cognition ID remappers for .zcc campaigns. |
| `backend/app/services/zcc/exporter.py` | Archive (.zcc) bundle assembly and encryption export helpers. |
| `backend/app/services/zcc/importer.py` | Orchestrator for transactional commit_staged_import of staged .zcc archives. |
| `backend/app/services/zcc/ingest_media_prep.py` | Pre-rendering, quota preflight, and theme media preparation for commit_staged_import. |
| `backend/app/services/zcc/ingest_personas_characters.py` | Persona and character ingestion (conflict handling, CoW fields, and media commits). |
| `backend/app/services/zcc/ingest_themes.py` | Locked UI theme ingestion with quota budgeting, asset refcounting, and fallback colors. |
| `backend/app/services/zcc/ingest_worlds.py` | World, container, location, prop, edge, lore, and media ingestion helpers. |
| `backend/app/services/zcc/inspector.py` | Upload inspection, archive validation, conflict detection, and unlock helpers. |
| `backend/app/services/zcc/media_and_serialization.py` | Media staging, unsupported-field handling, and entity/theme ZCC serializers. |
| `backend/app/services/zcc/staging.py` | Archive ZIP safety guards, upload staging registry, and video staging helpers. |
| `backend/app/services/zcc/world_cast_io.py` | World-bundled cast helpers for .zcc archive export, inspection, and import. |
| `backend/app/services/zcc_campaign_io.py` | Campaign export extraction, active-timeline pruning, and atomic import facade for .zcc v2 archives. |

#### `app.wizards`

| File | Summary |
| :--- | :--- |
| `backend/app/wizards/__init__.py` | AI-driven Character and World Graph Creation Wizards. |
| `backend/app/wizards/character_extractor.py` | Extraction and surgical prose rephrasing for character bio and core persona. |
| `backend/app/wizards/character_wizard.py` | AI Character Generation Wizard & Deterministic Fallbacks. |
| `backend/app/wizards/persona_profile_wizard.py` | Constrained-JSON AI drafter & multi-genre fallback for Persona autonomous profiles. |
| `backend/app/wizards/sillytavern_distiller.py` | Cognitive distillation and world synthesis for SillyTavern character cards. |
| `backend/app/wizards/sillytavern_parser.py` | Parser and normalizer for SillyTavern character cards (V1/V2 JSON and embedded PNGs). |
| `backend/app/wizards/world_wizard.py` | 1.2 World & Spatial Graph Wizard: Generates world rules, connected locations, and lore. |

#### `app.wizards.char_gen`

| File | Summary |
| :--- | :--- |
| `backend/app/wizards/char_gen/__init__.py` | AI Character Creation Wizard (3-Pass Pipeline & Multi-Genre Fallbacks). |
| `backend/app/wizards/char_gen/draft_pipeline.py` | 3-pass AI character draft generation pipeline. |
| `backend/app/wizards/char_gen/genre_profiles.py` | Multi-genre character fallback profiles and sanitization helpers. |
| `backend/app/wizards/char_gen/inference.py` | Deterministic demographic, moral/quirk, dialogue anchor, and offline fallback inference. |

### Frontend (`frontend/src/`)

#### `App`

| File |
| :--- |
| `frontend/src/App.tsx` |

#### `api`

| File |
| :--- |
| `frontend/src/api/adminMessages.ts` |
| `frontend/src/api/auth.ts` |
| `frontend/src/api/campaigns.ts` |
| `frontend/src/api/chapters.ts` |
| `frontend/src/api/characters.ts` |
| `frontend/src/api/client.ts` |
| `frontend/src/api/gm.ts` |
| `frontend/src/api/importExport.ts` |
| `frontend/src/api/index.ts` |
| `frontend/src/api/notes.ts` |
| `frontend/src/api/personas.ts` |
| `frontend/src/api/prompts.ts` |
| `frontend/src/api/proseEdit.ts` |
| `frontend/src/api/providers.ts` |
| `frontend/src/api/settings.ts` |
| `frontend/src/api/stream.ts` |
| `frontend/src/api/themes.ts` |
| `frontend/src/api/workspaceGm.ts` |
| `frontend/src/api/worldCast.ts` |
| `frontend/src/api/worlds.ts` |

#### `components (root)`

| File |
| :--- |
| `frontend/src/components/AppAuthenticatedWorkspace.tsx` |
| `frontend/src/components/AppModals.tsx` |
| `frontend/src/components/AppSidebar.tsx` |
| `frontend/src/components/AuthModals.tsx` |
| `frontend/src/components/CampaignModalsHost.tsx` |
| `frontend/src/components/CharacterMentionPicker.tsx` |
| `frontend/src/components/ChatStage.tsx` |
| `frontend/src/components/CommaSeparatedInput.tsx` |
| `frontend/src/components/DeleteConfirmationModal.tsx` |
| `frontend/src/components/EntityEditorModals.tsx` |
| `frontend/src/components/ExportBundleModal.tsx` |
| `frontend/src/components/ExportCampaignModal.tsx` |
| `frontend/src/components/HomeEntityPickerModal.tsx` |
| `frontend/src/components/HomeScreen.tsx` |
| `frontend/src/components/ImportEntityCountsGrid.tsx` |
| `frontend/src/components/ImportPreviewModal.tsx` |
| `frontend/src/components/ItemUnlockLinksPicker.tsx` |
| `frontend/src/components/LiveInspector.tsx` |
| `frontend/src/components/MagicWandButton.tsx` |
| `frontend/src/components/NewCampaignModal.tsx` |
| `frontend/src/components/NotesDrawer.tsx` |
| `frontend/src/components/PersonaEditorModal.tsx` |
| `frontend/src/components/PersonaMediaTab.tsx` |
| `frontend/src/components/PlayerAccessOverridesPanel.tsx` |
| `frontend/src/components/PromptPresetsManager.tsx` |
| `frontend/src/components/RelaySidebarBadge.tsx` |
| `frontend/src/components/SaveWorldFromCampaignModal.tsx` |
| `frontend/src/components/SeedUpdateModal.tsx` |
| `frontend/src/components/SettingsModal.tsx` |
| `frontend/src/components/SpatialTopologyView.tsx` |
| `frontend/src/components/TagChipsInput.tsx` |
| `frontend/src/components/WizardModals.tsx` |
| `frontend/src/components/newCampaignHelpers.ts` |

#### `components/auth`

| File |
| :--- |
| `frontend/src/components/auth/AdminCommunicationTab.tsx` |
| `frontend/src/components/auth/AdminModal.tsx` |
| `frontend/src/components/auth/AdminModelsTab.tsx` |
| `frontend/src/components/auth/AdminServerConfigTab.tsx` |
| `frontend/src/components/auth/AdminUsersTab.tsx` |
| `frontend/src/components/auth/AuthScreen.tsx` |
| `frontend/src/components/auth/ChapterModelOverrideControl.tsx` |
| `frontend/src/components/auth/FeedbackModal.tsx` |
| `frontend/src/components/auth/InitialSetupScreen.tsx` |
| `frontend/src/components/auth/ModelRoutingPanel.tsx` |
| `frontend/src/components/auth/PasswordField.tsx` |
| `frontend/src/components/auth/ProfileAccountTab.tsx` |
| `frontend/src/components/auth/ProfileAppearanceTab.tsx` |
| `frontend/src/components/auth/ProfileBehaviorCards.tsx` |
| `frontend/src/components/auth/ProfileChapterBehaviorCard.tsx` |
| `frontend/src/components/auth/ProfileModal.tsx` |
| `frontend/src/components/auth/ProfilePreferencesTab.tsx` |
| `frontend/src/components/auth/RoutingRuleEditorModal.tsx` |
| `frontend/src/components/auth/ThemeSchematicPreview.tsx` |
| `frontend/src/components/auth/authValidation.ts` |

#### `components/character`

| File |
| :--- |
| `frontend/src/components/character/CharacterAppearanceTab.tsx` |
| `frontend/src/components/character/CharacterBaseTab.tsx` |
| `frontend/src/components/character/CharacterDefaultRoutineSection.tsx` |
| `frontend/src/components/character/CharacterInspectorModal.tsx` |
| `frontend/src/components/character/CharacterInventoryTab.tsx` |
| `frontend/src/components/character/CharacterMediaTab.tsx` |
| `frontend/src/components/character/CharacterMemoriesTab.tsx` |
| `frontend/src/components/character/CharacterPersonalityTab.tsx` |
| `frontend/src/components/character/CharacterUnsupportedTab.tsx` |
| `frontend/src/components/character/CharacterVoiceTab.tsx` |
| `frontend/src/components/character/characterInspectorHelpers.ts` |
| `frontend/src/components/character/characterMediaUtils.ts` |
| `frontend/src/components/character/index.ts` |
| `frontend/src/components/character/unsupportedFields.ts` |

#### `components/chat`

| File |
| :--- |
| `frontend/src/components/chat/ArrivalDescriptionCards.tsx` |
| `frontend/src/components/chat/ChapterCard.tsx` |
| `frontend/src/components/chat/ChatComposer.tsx` |
| `frontend/src/components/chat/ContextHealthEpisodicTab.tsx` |
| `frontend/src/components/chat/ContextHealthModal.tsx` |
| `frontend/src/components/chat/ContextHealthPill.tsx` |
| `frontend/src/components/chat/ContextHealthProseTab.tsx` |
| `frontend/src/components/chat/ContextHealthRoutingTab.tsx` |
| `frontend/src/components/chat/ContextHealthZoneBar.tsx` |
| `frontend/src/components/chat/DirectorChoicesDrawer.tsx` |
| `frontend/src/components/chat/FastTravelBannerCard.tsx` |
| `frontend/src/components/chat/GmAppointmentsProposalSection.tsx` |
| `frontend/src/components/chat/GmChapterProposalCard.tsx` |
| `frontend/src/components/chat/GmCharacterProposalCard.tsx` |
| `frontend/src/components/chat/GmCodexProposalCard.tsx` |
| `frontend/src/components/chat/GmMarkdown.tsx` |
| `frontend/src/components/chat/GmMentionPopover.tsx` |
| `frontend/src/components/chat/GmMovementProposalCard.tsx` |
| `frontend/src/components/chat/GmProposalResolvedDetails.tsx` |
| `frontend/src/components/chat/GmSpatialAccessProposalCard.tsx` |
| `frontend/src/components/chat/GmTalkDrawer.tsx` |
| `frontend/src/components/chat/LiveStreamingTurnCard.tsx` |
| `frontend/src/components/chat/ProseGuidanceDrawer.tsx` |
| `frontend/src/components/chat/ProseGuidancePill.tsx` |
| `frontend/src/components/chat/ProseVarietyPill.tsx` |
| `frontend/src/components/chat/SlashCommandPicker.tsx` |
| `frontend/src/components/chat/SlashHelpTray.tsx` |
| `frontend/src/components/chat/StandaloneArrivalCard.tsx` |
| `frontend/src/components/chat/TurnBookmarkNoteRow.tsx` |
| `frontend/src/components/chat/TurnCard.tsx` |
| `frontend/src/components/chat/TurnProseModelPill.tsx` |
| `frontend/src/components/chat/TurnSwipeSwitcher.tsx` |
| `frontend/src/components/chat/ViewpointSwitchDrawer.tsx` |
| `frontend/src/components/chat/arrivalHelpers.ts` |
| `frontend/src/components/chat/arrivalMediaHelpers.ts` |
| `frontend/src/components/chat/chatHelpers.tsx` |
| `frontend/src/components/chat/composer/ComposerDrawers.tsx` |
| `frontend/src/components/chat/composer/ComposerFooterControls.tsx` |
| `frontend/src/components/chat/composer/ComposerInputArea.tsx` |
| `frontend/src/components/chat/composer/ComposerRoutingAndSubmitControls.tsx` |
| `frontend/src/components/chat/composer/PassTimeDrawer.tsx` |
| `frontend/src/components/chat/composer/composerHelpers.ts` |
| `frontend/src/components/chat/composer/passTimeHelpers.ts` |
| `frontend/src/components/chat/contextHealthHelpers.ts` |
| `frontend/src/components/chat/hooks/useChatStageEffects.ts` |
| `frontend/src/components/chat/hooks/useComposerSlashAndMentions.ts` |
| `frontend/src/components/chat/hooks/useDirectorChoicesState.ts` |
| `frontend/src/components/chat/hooks/useLazyTurnInspection.ts` |
| `frontend/src/components/chat/hooks/usePovReplayState.ts` |
| `frontend/src/components/chat/hooks/useProseEditActions.ts` |
| `frontend/src/components/chat/hooks/useProseGuidanceState.ts` |
| `frontend/src/components/chat/hooks/useProseVarietyAutoState.ts` |
| `frontend/src/components/chat/hooks/useTurnEditAndActions.ts` |
| `frontend/src/components/chat/hooks/useTurnSubmission.ts` |
| `frontend/src/components/chat/hooks/useViewpointSwitchState.ts` |
| `frontend/src/components/chat/pov/PovAutonomousQuickSetupCard.tsx` |
| `frontend/src/components/chat/pov/PovCutFeedElements.tsx` |
| `frontend/src/components/chat/pov/PovHandoverCard.tsx` |
| `frontend/src/components/chat/proseDiagnostics/ProseAutoModeBar.tsx` |
| `frontend/src/components/chat/proseDiagnostics/ProseGuidanceImpactPanel.tsx` |
| `frontend/src/components/chat/proseDiagnostics/ProseReplacePanel.tsx` |
| `frontend/src/components/chat/proseDiagnostics/ProseTrendSparkline.tsx` |
| `frontend/src/components/chat/proseDiagnostics/ProseTurnPresenceStrip.tsx` |
| `frontend/src/components/chat/proseDiagnostics/proseReplaceHelpers.ts` |
| `frontend/src/components/chat/proseDiagnosticsHelpers.ts` |
| `frontend/src/components/chat/proseTelemetryHelpers.ts` |
| `frontend/src/components/chat/routingHelpers.ts` |
| `frontend/src/components/chat/stage/ChatFeedErrorBanner.tsx` |
| `frontend/src/components/chat/stage/ChatFeedGmTalkDrawer.tsx` |
| `frontend/src/components/chat/stage/ChatStageHeader.tsx` |
| `frontend/src/components/chat/stage/ChatTurnFeed.tsx` |
| `frontend/src/components/chat/stage/chatStageHelpers.ts` |
| `frontend/src/components/chat/turnCard/TurnCognitionDrawer.tsx` |
| `frontend/src/components/chat/turnCard/TurnFooterBar.tsx` |
| `frontend/src/components/chat/turnCard/TurnPreTurnBadges.tsx` |
| `frontend/src/components/chat/turnCard/TurnProseEditor.tsx` |
| `frontend/src/components/chat/turnCard/TurnRetryWithRouteMenu.tsx` |
| `frontend/src/components/chat/turnCard/turnCardHelpers.ts` |
| `frontend/src/components/chat/worldClockDisplay.ts` |

#### `components/inspector`

| File |
| :--- |
| `frontend/src/components/inspector/AddCampaignCharacterModal.tsx` |
| `frontend/src/components/inspector/AgentChangesModal.tsx` |
| `frontend/src/components/inspector/CharacterRow.tsx` |
| `frontend/src/components/inspector/InspectorLocationCard.tsx` |
| `frontend/src/components/inspector/InspectorPrimitives.tsx` |
| `frontend/src/components/inspector/LocationOverrideButton.tsx` |
| `frontend/src/components/inspector/LoreIndexModal.tsx` |
| `frontend/src/components/inspector/MiniMapClusterPreview.tsx` |
| `frontend/src/components/inspector/MiniMapPresenceLayer.tsx` |
| `frontend/src/components/inspector/MiniMapSelectedOccupants.tsx` |
| `frontend/src/components/inspector/agentChanges/CharacterChangesModalView.tsx` |
| `frontend/src/components/inspector/agentChanges/CharacterInventoryAndMemoryCards.tsx` |
| `frontend/src/components/inspector/agentChanges/ClerkChangesModalView.tsx` |
| `frontend/src/components/inspector/agentChanges/ClerkInventoryChangesSection.tsx` |
| `frontend/src/components/inspector/agentChanges/agentChangesShared.tsx` |
| `frontend/src/components/inspector/miniMapClusters.ts` |
| `frontend/src/components/inspector/miniMapGeometry.ts` |
| `frontend/src/components/inspector/useInspectorMapMovement.ts` |

#### `components/map`

| File |
| :--- |
| `frontend/src/components/map/BranchAccessControl.tsx` |
| `frontend/src/components/map/DirectionalBlockControl.tsx` |
| `frontend/src/components/map/MapConsistencyPanel.tsx` |
| `frontend/src/components/map/MapDetailsDrawer.tsx` |
| `frontend/src/components/map/MapDialogs.tsx` |
| `frontend/src/components/map/MapLinkInspectorSection.tsx` |
| `frontend/src/components/map/MapLocationPickerModal.tsx` |
| `frontend/src/components/map/MapLoreFields.tsx` |
| `frontend/src/components/map/MapLoreSection.tsx` |
| `frontend/src/components/map/MapPaletteBar.tsx` |
| `frontend/src/components/map/MapPassagePickerModal.tsx` |
| `frontend/src/components/map/MapPropCampaignForm.tsx` |
| `frontend/src/components/map/MapPropEditorCard.tsx` |
| `frontend/src/components/map/MapPropsSection.tsx` |
| `frontend/src/components/map/PortalPromotionModal.tsx` |
| `frontend/src/components/map/SpatialTopologyCanvas.tsx` |
| `frontend/src/components/map/TargetEdgeSelector.tsx` |
| `frontend/src/components/map/TopologyHeaderToolbar.tsx` |
| `frontend/src/components/map/canvas/CanvasEdgesLayer.tsx` |
| `frontend/src/components/map/canvas/CanvasHtmlOverlays.tsx` |
| `frontend/src/components/map/canvas/CanvasLocationNodes.tsx` |
| `frontend/src/components/map/canvas/CanvasMovementOverlay.tsx` |
| `frontend/src/components/map/canvas/CanvasNodesLayer.tsx` |
| `frontend/src/components/map/canvas/CanvasPickerPreviewLayer.tsx` |
| `frontend/src/components/map/canvas/CanvasPresenceBadge.tsx` |
| `frontend/src/components/map/canvas/canvasTypes.ts` |
| `frontend/src/components/map/canvas/useCanvasPointerGestures.ts` |
| `frontend/src/components/map/consistency/basisAndReconciler.ts` |
| `frontend/src/components/map/consistency/diagnosticsAndGeometry.ts` |
| `frontend/src/components/map/consistency/scopeLayoutSolver.ts` |
| `frontend/src/components/map/consistency/scopeReduction.ts` |
| `frontend/src/components/map/consistency/typesAndAnchors.ts` |
| `frontend/src/components/map/dialogs/EmptyCanvasCreateModal.tsx` |
| `frontend/src/components/map/dialogs/EmptyCanvasLinkExistingSection.tsx` |
| `frontend/src/components/map/dialogs/GroupIntoContainerModal.tsx` |
| `frontend/src/components/map/dialogs/MapContextMenu.tsx` |
| `frontend/src/components/map/dialogs/MapIconBrowserModal.tsx` |
| `frontend/src/components/map/dialogs/StandaloneContainerCreateModal.tsx` |
| `frontend/src/components/map/drawer/ContainerInspectorForm.tsx` |
| `frontend/src/components/map/drawer/GhostPortalInspector.tsx` |
| `frontend/src/components/map/drawer/LocationInspectorFooterSections.tsx` |
| `frontend/src/components/map/drawer/LocationInspectorForm.tsx` |
| `frontend/src/components/map/drawer/MapEntityImageSection.tsx` |
| `frontend/src/components/map/drawer/MapIconPickerPopover.tsx` |
| `frontend/src/components/map/drawer/MapOccupantsSection.tsx` |
| `frontend/src/components/map/drawer/drawerTypes.ts` |
| `frontend/src/components/map/drawer/useDrawerMagicWands.ts` |
| `frontend/src/components/map/mapAutoLayout.ts` |
| `frontend/src/components/map/mapGeometry.ts` |
| `frontend/src/components/map/mapIcons.ts` |
| `frontend/src/components/map/mapSearch.ts` |
| `frontend/src/components/map/mapValidation.ts` |
| `frontend/src/components/map/multiEdgeSlots.ts` |
| `frontend/src/components/map/mutations/edgeSnapshotOps.ts` |
| `frontend/src/components/map/mutations/useTopologyConnectionMutations.ts` |
| `frontend/src/components/map/mutations/useTopologyEdgeMutations.ts` |
| `frontend/src/components/map/mutations/useTopologyEntityMutations.ts` |
| `frontend/src/components/map/passagePickerHelpers.ts` |
| `frontend/src/components/map/spatialConsistency.ts` |
| `frontend/src/components/map/topologyHitTest.ts` |
| `frontend/src/components/map/topologyProjection.ts` |
| `frontend/src/components/map/topologySnapshotOps.ts` |
| `frontend/src/components/map/useTopologyMutations.ts` |
| `frontend/src/components/map/useTopologyPointerDrag.ts` |
| `frontend/src/components/map/view/TopologyDetailsRegion.tsx` |
| `frontend/src/components/map/view/TopologyDialogsHost.tsx` |
| `frontend/src/components/map/view/index.ts` |
| `frontend/src/components/map/view/useTopologyPreviewsAndPersistence.ts` |
| `frontend/src/components/map/view/useTopologyStatusNotice.ts` |
| `frontend/src/components/map/view/useTopologyViewProjections.ts` |
| `frontend/src/components/map/view/useTopologyViewportAndFocus.ts` |

#### `components/models`

| File |
| :--- |
| `frontend/src/components/models/DisclosureSection.tsx` |
| `frontend/src/components/models/IntegerField.tsx` |
| `frontend/src/components/models/ModelCard.tsx` |
| `frontend/src/components/models/ModelDeck.tsx` |
| `frontend/src/components/models/ModelPicker.tsx` |
| `frontend/src/components/models/ModelRoleEditor.tsx` |
| `frontend/src/components/models/NullableSamplerSlider.tsx` |
| `frontend/src/components/models/NumericSliderField.tsx` |
| `frontend/src/components/models/ProseSamplerControl.tsx` |
| `frontend/src/components/models/ReasoningEffortControl.tsx` |
| `frontend/src/components/models/ThemedPickerDropdown.tsx` |
| `frontend/src/components/models/modelFormatting.ts` |
| `frontend/src/components/models/modelLimits.ts` |
| `frontend/src/components/models/modelPickerLogic.ts` |
| `frontend/src/components/models/sliderMath.ts` |

#### `components/newCampaign`

| File |
| :--- |
| `frontend/src/components/newCampaign/NewCampaignIdentitySection.tsx` |
| `frontend/src/components/newCampaign/NewCampaignNpcPartyBuilder.tsx` |
| `frontend/src/components/newCampaign/NewCampaignPartiesStep.tsx` |
| `frontend/src/components/newCampaign/NewCampaignReviewStep.tsx` |
| `frontend/src/components/newCampaign/NewCampaignSetupSteps.tsx` |
| `frontend/src/components/newCampaign/NewCampaignSoloRow.tsx` |
| `frontend/src/components/newCampaign/newCampaignInitializers.ts` |
| `frontend/src/components/newCampaign/step3RoutineHelpers.ts` |
| `frontend/src/components/newCampaign/useNewCampaignState.ts` |

#### `components/party`

| File |
| :--- |
| `frontend/src/components/party/AppointmentAttendeesPicker.tsx` |
| `frontend/src/components/party/AppointmentsSection.tsx` |
| `frontend/src/components/party/MovementPlanEditor.tsx` |
| `frontend/src/components/party/NpcPartiesSection.tsx` |
| `frontend/src/components/party/PartyManagementModal.tsx` |
| `frontend/src/components/party/PartyPlanSummary.tsx` |
| `frontend/src/components/party/PassageOverrideChip.tsx` |
| `frontend/src/components/party/PlayerPartySection.tsx` |
| `frontend/src/components/party/RouteStopsTable.tsx` |
| `frontend/src/components/party/RoutineStopsEditor.tsx` |
| `frontend/src/components/party/ScheduleEditor.tsx` |
| `frontend/src/components/party/ScheduleImportPopover.tsx` |
| `frontend/src/components/party/ScheduleRoutineSection.tsx` |
| `frontend/src/components/party/ScheduleStatusStrip.tsx` |
| `frontend/src/components/party/SoloCharactersSection.tsx` |
| `frontend/src/components/party/TravelSettingsPanel.tsx` |
| `frontend/src/components/party/usePartyManagementState.ts` |
| `frontend/src/components/party/useScheduleImport.ts` |

#### `components/persona`

| File |
| :--- |
| `frontend/src/components/persona/PersonaAppearanceTab.tsx` |
| `frontend/src/components/persona/PersonaAutonomousProfileTab.tsx` |
| `frontend/src/components/persona/personaEditorHelpers.ts` |

#### `components/prompts`

| File |
| :--- |
| `frontend/src/components/prompts/AdminPromptPolicyBar.tsx` |
| `frontend/src/components/prompts/AdminPromptsTab.tsx` |
| `frontend/src/components/prompts/AdminSystemPromptsPanel.tsx` |
| `frontend/src/components/prompts/PromptRoleCard.tsx` |
| `frontend/src/components/prompts/PromptRoleDeck.tsx` |
| `frontend/src/components/prompts/PromptTemplateCard.tsx` |
| `frontend/src/components/prompts/promptRoleDefinitions.ts` |

#### `components/providers`

| File |
| :--- |
| `frontend/src/components/providers/OllamaEnvGuide.tsx` |
| `frontend/src/components/providers/ProviderBadges.tsx` |
| `frontend/src/components/providers/ProviderCard.tsx` |
| `frontend/src/components/providers/ProviderEditor.tsx` |
| `frontend/src/components/providers/ProvidersContext.tsx` |
| `frontend/src/components/providers/ProvidersManager.tsx` |
| `frontend/src/components/providers/providerFormHelpers.ts` |
| `frontend/src/components/providers/wizard/ModelConfigWizardModal.tsx` |
| `frontend/src/components/providers/wizard/WizardConnectStep.tsx` |
| `frontend/src/components/providers/wizard/WizardHostingStep.tsx` |
| `frontend/src/components/providers/wizard/WizardModelsStep.tsx` |
| `frontend/src/components/providers/wizard/WizardReviewStep.tsx` |
| `frontend/src/components/providers/wizard/curatedModelSuggestions.ts` |
| `frontend/src/components/providers/wizard/useModelConfigWizard.ts` |
| `frontend/src/components/providers/wizard/useWizardProviderMatches.ts` |
| `frontend/src/components/providers/wizard/wizardApplyActions.ts` |
| `frontend/src/components/providers/wizard/wizardConnectionActions.ts` |
| `frontend/src/components/providers/wizard/wizardPresets.ts` |
| `frontend/src/components/providers/wizard/wizardStepHelpers.ts` |
| `frontend/src/components/providers/wizard/wizardTypes.ts` |

#### `components/shared`

| File |
| :--- |
| `frontend/src/components/shared/AdminMessageBannerList.tsx` |
| `frontend/src/components/shared/CharacterWorldBadge.tsx` |
| `frontend/src/components/shared/ClickToEditField.tsx` |
| `frontend/src/components/shared/CyberCantinaLogo.tsx` |
| `frontend/src/components/shared/GroupedLocationOptions.tsx` |
| `frontend/src/components/shared/ImageLightboxModal.tsx` |
| `frontend/src/components/shared/InfoTooltip.tsx` |
| `frontend/src/components/shared/MarkdownEditor.tsx` |
| `frontend/src/components/shared/MechanicsHelpButton.tsx` |
| `frontend/src/components/shared/NavigationGuardModal.tsx` |
| `frontend/src/components/shared/PhysicalStateControl.tsx` |
| `frontend/src/components/shared/PwaUpdateBanner.tsx` |
| `frontend/src/components/shared/ServerUnreachableScreen.tsx` |
| `frontend/src/components/shared/SplitActionButton.tsx` |
| `frontend/src/components/shared/SplitSaveButton.tsx` |
| `frontend/src/components/shared/ThemeHeroIconGlyph.tsx` |
| `frontend/src/components/shared/ThemePaneBackdrop.tsx` |
| `frontend/src/components/shared/UnsupportedFieldsTab.tsx` |
| `frontend/src/components/shared/VideoUploadControls.tsx` |
| `frontend/src/components/shared/WorldFilterSelect.tsx` |

#### `components/story`

| File |
| :--- |
| `frontend/src/components/story/BranchGraphCanvas.tsx` |
| `frontend/src/components/story/ChapterCreateModal.tsx` |
| `frontend/src/components/story/ChapterEditWorkspace.tsx` |
| `frontend/src/components/story/ChapterMarkdown.tsx` |
| `frontend/src/components/story/ChapterSubpanels.tsx` |
| `frontend/src/components/story/StoryChaptersNavAndBar.tsx` |
| `frontend/src/components/story/StoryChaptersTab.tsx` |
| `frontend/src/components/story/StoryMajorEventsTab.tsx` |
| `frontend/src/components/story/StoryModal.tsx` |
| `frontend/src/components/story/branchGraph/BranchGraphDeleteModal.tsx` |
| `frontend/src/components/story/branchGraph/BranchGraphEpisodeNodes.tsx` |
| `frontend/src/components/story/branchGraph/BranchGraphOverlays.tsx` |
| `frontend/src/components/story/branchGraph/BranchGraphSvgStage.tsx` |
| `frontend/src/components/story/branchGraph/BranchGraphTurnNodes.tsx` |
| `frontend/src/components/story/branchGraph/branchGraphDeleteHelpers.ts` |
| `frontend/src/components/story/branchGraph/branchGraphTextHelpers.ts` |
| `frontend/src/components/story/branchGraph/useBranchGraphDeleteState.ts` |
| `frontend/src/components/story/branchGraph/useBranchGraphViewport.ts` |
| `frontend/src/components/story/branchGraphLayout.ts` |
| `frontend/src/components/story/chapterHelpers.ts` |
| `frontend/src/components/story/storyBookmarks.ts` |
| `frontend/src/components/story/storyMajorEvents.ts` |
| `frontend/src/components/story/useChapterGenerationStream.ts` |
| `frontend/src/components/story/useLazyChapterProse.ts` |
| `frontend/src/components/story/useStoryChapterBoundaryActions.ts` |
| `frontend/src/components/story/useStoryChapterSync.ts` |

#### `components/wizard`

| File |
| :--- |
| `frontend/src/components/wizard/WorldWizardModal.tsx` |
| `frontend/src/components/wizard/genreFallbacks.ts` |

#### `components/workspaceGm`

| File |
| :--- |
| `frontend/src/components/workspaceGm/WorkspaceGmChangeRow.tsx` |
| `frontend/src/components/workspaceGm/WorkspaceGmDrawer.tsx` |
| `frontend/src/components/workspaceGm/WorkspaceGmMentionPopover.tsx` |
| `frontend/src/components/workspaceGm/WorkspaceGmProposalCard.tsx` |
| `frontend/src/components/workspaceGm/WorkspaceGmTriggerButton.tsx` |
| `frontend/src/components/workspaceGm/index.ts` |

#### `components/world`

| File |
| :--- |
| `frontend/src/components/world/CodexCharacterDetail.tsx` |
| `frontend/src/components/world/CodexLocationDetail.tsx` |
| `frontend/src/components/world/CodexLoreEditor.tsx` |
| `frontend/src/components/world/WorldCastQuickEditor.tsx` |
| `frontend/src/components/world/WorldCastTab.tsx` |
| `frontend/src/components/world/WorldCodexTab.tsx` |
| `frontend/src/components/world/WorldInspectorModal.tsx` |
| `frontend/src/components/world/WorldMediaTab.tsx` |
| `frontend/src/components/world/codex/CodexDetailPane.tsx` |
| `frontend/src/components/world/codex/CodexHubView.tsx` |
| `frontend/src/components/world/codex/CodexMasterPane.tsx` |
| `frontend/src/components/world/codex/CodexMobileTopicsSheet.tsx` |
| `frontend/src/components/world/codex/codexLeaveGuard.ts` |
| `frontend/src/components/world/codex/useWorldCodexData.ts` |
| `frontend/src/components/world/codex/useWorldCodexState.ts` |
| `frontend/src/components/world/codexCastHelpers.ts` |
| `frontend/src/components/world/codexCharacter/ActorDisclosuresCard.tsx` |
| `frontend/src/components/world/codexCharacter/CampaignCharacterInventoryTab.tsx` |
| `frontend/src/components/world/codexCharacter/CampaignCharacterItemEditForm.tsx` |
| `frontend/src/components/world/codexCharacter/CampaignCharacterMediaTab.tsx` |
| `frontend/src/components/world/codexCharacter/CampaignCharacterMemoriesTab.tsx` |
| `frontend/src/components/world/codexCharacter/CampaignCharacterRelocateRow.tsx` |
| `frontend/src/components/world/codexCharacter/CampaignCharacterScheduleTab.tsx` |
| `frontend/src/components/world/codexCharacter/CampaignCharacterStateTab.tsx` |
| `frontend/src/components/world/codexCharacter/CampaignPersonaInventoryTab.tsx` |
| `frontend/src/components/world/codexCharacter/CharacterLocationPill.tsx` |
| `frontend/src/components/world/codexCharacter/CodexCharacterLoreSection.tsx` |
| `frontend/src/components/world/codexCharacter/CodexDossierHeader.tsx` |
| `frontend/src/components/world/codexCharacter/PersonaInventoryItemCard.tsx` |
| `frontend/src/components/world/codexCharacter/RelationalBondChart.tsx` |
| `frontend/src/components/world/codexCharacter/inventoryHelpers.ts` |
| `frontend/src/components/world/codexCharacter/personaKnowledgeHelpers.ts` |
| `frontend/src/components/world/codexCharacter/relationalHistory.ts` |
| `frontend/src/components/world/codexCharacter/useLazyBondHistory.ts` |
| `frontend/src/components/world/codexHelpers.ts` |
| `frontend/src/components/world/inspector/WorldInspectorBaseAndMapTabs.tsx` |
| `frontend/src/components/world/inspector/WorldInspectorChrome.tsx` |
| `frontend/src/components/world/inspector/WorldInspectorSettingsTab.tsx` |
| `frontend/src/components/world/inspector/WorldInspectorSubModals.tsx` |
| `frontend/src/components/world/inspector/WorldSheetDirtyContext.tsx` |
| `frontend/src/components/world/inspector/useWorldInspectorState.ts` |
| `frontend/src/components/world/inspector/worldCastWorkspaceGmProps.ts` |
| `frontend/src/components/world/inspector/worldInspectorActions.ts` |
| `frontend/src/components/world/inspector/worldSheetDirtyRegistry.ts` |
| `frontend/src/components/world/mechanics/CodexMechanicsDetail.tsx` |
| `frontend/src/components/world/mechanics/mechanicsCatalog.ts` |
| `frontend/src/components/world/mechanics/mechanicsHelpers.ts` |
| `frontend/src/components/world/saveWorldFromCampaignHelpers.ts` |
| `frontend/src/components/world/worldDraftMappers.ts` |

#### `hooks`

| File |
| :--- |
| `frontend/src/hooks/gmTalkTypes.ts` |
| `frontend/src/hooks/useAppAuthAndBootstrap.ts` |
| `frontend/src/hooks/useCampaignLazyTurns.ts` |
| `frontend/src/hooks/useCampaignShellModals.ts` |
| `frontend/src/hooks/useCampaignTurnActions.ts` |
| `frontend/src/hooks/useDrawerSwipeDismiss.ts` |
| `frontend/src/hooks/useGmChapterModelSwitch.ts` |
| `frontend/src/hooks/useGmChapterProposals.ts` |
| `frontend/src/hooks/useGmCharacterProposals.ts` |
| `frontend/src/hooks/useGmCodexProposals.ts` |
| `frontend/src/hooks/useGmMovementProposals.ts` |
| `frontend/src/hooks/useGmSpatialAccessProposals.ts` |
| `frontend/src/hooks/useGmTalk.ts` |
| `frontend/src/hooks/useMagicWand.ts` |
| `frontend/src/hooks/useModalDialog.ts` |
| `frontend/src/hooks/useOverlayBackHandler.ts` |
| `frontend/src/hooks/usePwaLifecycle.ts` |
| `frontend/src/hooks/useResponsiveCampaignLayout.ts` |
| `frontend/src/hooks/useSpatialAccessActions.ts` |
| `frontend/src/hooks/useVisualViewport.ts` |
| `frontend/src/hooks/useWorkspaceCatalogAndNotes.ts` |
| `frontend/src/hooks/useWorkspaceGm.ts` |
| `frontend/src/hooks/useWorkspaceGmDrawerResize.ts` |
| `frontend/src/hooks/useWorkspaceGmProposals.ts` |
| `frontend/src/hooks/useWorkspaceModalSync.ts` |
| `frontend/src/hooks/workspaceGmTypes.ts` |

#### `local`

| File |
| :--- |
| `frontend/src/local/credentialVault.ts` |
| `frontend/src/local/ollamaDriver.ts` |
| `frontend/src/local/promptCacheControl.ts` |
| `frontend/src/local/reasoningFallback.ts` |
| `frontend/src/local/remoteCapabilityCache.ts` |
| `frontend/src/local/remoteProviderDriver.ts` |
| `frontend/src/local/samplerFilter.ts` |
| `frontend/src/local/types.ts` |
| `frontend/src/local/webgpu.worker.ts` |
| `frontend/src/local/webgpuCapabilities.ts` |
| `frontend/src/local/webgpuCatalog.ts` |
| `frontend/src/local/webgpuDriver.ts` |

#### `main`

| File |
| :--- |
| `frontend/src/main.tsx` |

#### `providers`

| File |
| :--- |
| `frontend/src/providers/LocalRelayContext.tsx` |
| `frontend/src/providers/NavigationHistoryContext.tsx` |
| `frontend/src/providers/ThemeContext.tsx` |

#### `types`

| File |
| :--- |
| `frontend/src/types/adminMessages.ts` |
| `frontend/src/types/affective.ts` |
| `frontend/src/types/appShell.ts` |
| `frontend/src/types/auth.ts` |
| `frontend/src/types/chapter.ts` |
| `frontend/src/types/character.ts` |
| `frontend/src/types/fastTravel.ts` |
| `frontend/src/types/gm.ts` |
| `frontend/src/types/importExport.ts` |
| `frontend/src/types/index.ts` |
| `frontend/src/types/magicWand.ts` |
| `frontend/src/types/mechanics.ts` |
| `frontend/src/types/navigation.ts` |
| `frontend/src/types/notes.ts` |
| `frontend/src/types/party.ts` |
| `frontend/src/types/persona.ts` |
| `frontend/src/types/physical.ts` |
| `frontend/src/types/pov.ts` |
| `frontend/src/types/prompts.ts` |
| `frontend/src/types/proseDiagnostics.ts` |
| `frontend/src/types/proseEdit.ts` |
| `frontend/src/types/providers.ts` |
| `frontend/src/types/pwa.ts` |
| `frontend/src/types/routing.ts` |
| `frontend/src/types/seed.ts` |
| `frontend/src/types/slimBundle.ts` |
| `frontend/src/types/telemetry.ts` |
| `frontend/src/types/theme.ts` |
| `frontend/src/types/turn.ts` |
| `frontend/src/types/turnDelete.ts` |
| `frontend/src/types/turnInventory.ts` |
| `frontend/src/types/workspaceGm.ts` |
| `frontend/src/types/world.ts` |

#### `utils`

| File |
| :--- |
| `frontend/src/utils/actorIdentity.ts` |
| `frontend/src/utils/adminMessageState.ts` |
| `frontend/src/utils/appShellHelpers.ts` |
| `frontend/src/utils/appointmentAttendeeHelpers.ts` |
| `frontend/src/utils/appointmentHelpers.ts` |
| `frontend/src/utils/bundledCastVisibility.ts` |
| `frontend/src/utils/campaignLayout.ts` |
| `frontend/src/utils/characterWorldFilter.ts` |
| `frontend/src/utils/choiceCommand.ts` |
| `frontend/src/utils/documentTitle.ts` |
| `frontend/src/utils/drawerSwipe.ts` |
| `frontend/src/utils/entityImages.ts` |
| `frontend/src/utils/fastTravelHelpers.ts` |
| `frontend/src/utils/fastTravelRouting.ts` |
| `frontend/src/utils/gmChapterDiff.ts` |
| `frontend/src/utils/gmErrorHelpers.ts` |
| `frontend/src/utils/gmMarkdown.ts` |
| `frontend/src/utils/gmMentions.ts` |
| `frontend/src/utils/importExportLogic.ts` |
| `frontend/src/utils/keyboard.ts` |
| `frontend/src/utils/knockSlashHelpers.ts` |
| `frontend/src/utils/locationGrouping.ts` |
| `frontend/src/utils/mapMovementResolver.ts` |
| `frontend/src/utils/mapPresence.ts` |
| `frontend/src/utils/mapPresenceProjection.ts` |
| `frontend/src/utils/markdownEditor.ts` |
| `frontend/src/utils/mentions.ts` |
| `frontend/src/utils/midCampaignCharacter.ts` |
| `frontend/src/utils/movementHelpers.ts` |
| `frontend/src/utils/narratorCognition.ts` |
| `frontend/src/utils/navigationHistory.ts` |
| `frontend/src/utils/noteSearch.ts` |
| `frontend/src/utils/partyCommand.ts` |
| `frontend/src/utils/partyHelpers.ts` |
| `frontend/src/utils/povDigestHelpers.ts` |
| `frontend/src/utils/povFeedHelpers.ts` |
| `frontend/src/utils/profilePreferences.ts` |
| `frontend/src/utils/promptGovernance.ts` |
| `frontend/src/utils/proseGuidance.ts` |
| `frontend/src/utils/pwa.ts` |
| `frontend/src/utils/reasoningEffort.ts` |
| `frontend/src/utils/samplerPresets.ts` |
| `frontend/src/utils/scheduleHelpers.ts` |
| `frontend/src/utils/scheduleImportHelpers.ts` |
| `frontend/src/utils/serverReachability.ts` |
| `frontend/src/utils/slashCommandRegistry.ts` |
| `frontend/src/utils/slashCommands.ts` |
| `frontend/src/utils/spatialAccessHelpers.ts` |
| `frontend/src/utils/spatialDistance.ts` |
| `frontend/src/utils/themeContrast.ts` |
| `frontend/src/utils/themeRuntime.ts` |
| `frontend/src/utils/turnDelta.ts` |
| `frontend/src/utils/turnStreamProgress.ts` |
| `frontend/src/utils/turnSubmitPayload.ts` |
| `frontend/src/utils/turnTree.ts` |
| `frontend/src/utils/unsupportedFields.ts` |
| `frontend/src/utils/visualViewport.ts` |
| `frontend/src/utils/webgpuProfileSwitch.ts` |
| `frontend/src/utils/workspaceGmHelpers.ts` |
| `frontend/src/utils/workspaceGmProposalHelpers.ts` |

#### `vite-env.d`

| File |
| :--- |
| `frontend/src/vite-env.d.ts` |
