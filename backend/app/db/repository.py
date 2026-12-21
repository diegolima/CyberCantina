"""Branch-aware SQLite repository for Worlds, Characters, Spatial Graph, and Turn Trees."""

from __future__ import annotations

from app.db.repos import (
    ActivePovRemovalForbiddenError,
    AppointmentHistoryMixin,
    AuthUsersMixin,
    CampaignAccessOverridesMixin,
    CampaignEdgesMixin,
    CampaignItemsMixin,
    CampaignLoreEntriesMixin,
    CampaignLoreMixin,
    CampaignMapUpdateMixin,
    CampaignOverridesMixin,
    CampaignPartiesMixin,
    CampaignPersonaItemsMixin,
    CampaignPropsMixin,
    CampaignSpatialHydrationMixin,
    CampaignsMixin,
    ChapterBoundaryConflictError,
    CharacterAlreadyInBranchError,
    CharactersMixin,
    DuplicatePersonaItemError,
    ForbiddenMovementPlanError,
    LeafCharacterRemovalForbiddenError,
    MediaAssetsMixin,
    PersonaAutonomousProfileIncompleteError,
    PersonaRemovalForbiddenError,
    PersonasMixin,
    RepositoryBase,
    STAGED_CHARACTER_OWNERSHIP_TTL_SECONDS,
    SaveWorldValidationError,
    SchemaInitMixin,
    TurnsBundlesMixin,
    TurnsEpisodesRollbackMixin,
    TurnsHydrationMixin,
    TurnsPostClerkMixin,
    TurnsProseEditMixin,
    TurnsSaveMixin,
    TurnsSlimBundleMixin,
    TurnsSubtreeDeleteMixin,
    UNSET,
    WEBAUTHN_CHALLENGE_TTL_SECONDS,
    WorldLocationsMixin,
    WorldsCreateMixin,
    WorldsMediaMixin,
    WorldsReadMixin,
    WorldsSaveFromCampaignMixin,
    WorldsUpdateGraphMixin,
    WorldsUpdateMixin,
    _dump_provenance_json,
    _location_lore_vector_fields,
    format_lore_vector_fields,
    slugify_tag,
    utc_now_iso,
)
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
    WorkspaceGmRepo,
)
from app.db.vector_store import embed_text, embed_texts


class CantinaRepository(
    ComposedRepoFacade,
    AppointmentHistoryMixin,
    CampaignAccessOverridesMixin,
    CampaignOverridesMixin,
    CampaignPartiesMixin,
    CampaignEdgesMixin,
    CampaignSpatialHydrationMixin,
    CampaignMapUpdateMixin,
    CampaignItemsMixin,
    CampaignLoreMixin,
    CampaignLoreEntriesMixin,
    CampaignPersonaItemsMixin,
    CampaignPropsMixin,
    TurnsBundlesMixin,
    TurnsEpisodesRollbackMixin,
    TurnsPostClerkMixin,
    TurnsProseEditMixin,
    TurnsSaveMixin,
    TurnsSlimBundleMixin,
    TurnsSubtreeDeleteMixin,
    TurnsHydrationMixin,
    CampaignsMixin,
    PersonasMixin,
    CharactersMixin,
    WorldLocationsMixin,
    WorldsSaveFromCampaignMixin,
    WorldsMediaMixin,
    WorldsUpdateMixin,
    WorldsUpdateGraphMixin,
    WorldsCreateMixin,
    WorldsReadMixin,
    MediaAssetsMixin,
    AuthUsersMixin,
    SchemaInitMixin,
    RepositoryBase,
):
    """Data access layer with native turn-tree and spatial graph traversal."""

    def __init__(self, db_path: str, media_dir: str | None = None) -> None:
        super().__init__(db_path, media_dir=media_dir)
        self.chloromancer = ChloromancerRepo(self.db)
        self.system_prompts = SystemPromptsRepo(self.db)
        self.user_model_settings = UserModelSettingsRepo(self.db)
        self.notes = NotesRepo(self.db)
        self.admin_messages = AdminMessagesRepo(self.db)
        self.gm_chat = GmChatRepo(self.db)
        self.workspace_gm = WorkspaceGmRepo(self.db)
        self.themes = ThemesRepo(
            self.db,
            unlink_asset_file=lambda row: self._unlink_asset_file(row),
        )
        self.prompt_presets = PromptPresetsRepo(
            self.db,
            get_campaign=lambda cid: self.get_campaign(cid),
            get_user_model_settings=lambda uid: self.get_user_model_settings(uid),
            list_system_prompt_overrides=lambda: self.list_system_prompt_overrides(),
        )
        self.chapters = ChaptersRepo(
            self.db,
            get_campaign=lambda cid, owner_id=None: self.get_campaign(cid, owner_id=owner_id),
            get_branch_turn_chain=lambda leaf_id, campaign_id=None: self.get_branch_turn_chain(
                leaf_id, campaign_id=campaign_id
            ),
            get_campaign_state_bundle=lambda cid, owner_id=None: self.get_campaign_state_bundle(
                cid, owner_id=owner_id
            ),
        )


__all__ = [
    "ActivePovRemovalForbiddenError",
    "CantinaRepository",
    "ChapterBoundaryConflictError",
    "CharacterAlreadyInBranchError",
    "DuplicatePersonaItemError",
    "ForbiddenMovementPlanError",
    "LeafCharacterRemovalForbiddenError",
    "PersonaAutonomousProfileIncompleteError",
    "PersonaRemovalForbiddenError",
    "STAGED_CHARACTER_OWNERSHIP_TTL_SECONDS",
    "SaveWorldValidationError",
    "UNSET",
    "WEBAUTHN_CHALLENGE_TTL_SECONDS",
    "_dump_provenance_json",
    "_location_lore_vector_fields",
    "format_lore_vector_fields",
    "embed_text",
    "embed_texts",
    "slugify_tag",
    "utc_now_iso",
]
