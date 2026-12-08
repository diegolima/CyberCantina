"""Domain repository mixins composed into CantinaRepository."""

from __future__ import annotations

from app.db.repos.admin_messages import AdminMessagesMixin
from app.db.repos.auth_users import AuthUsersMixin
from app.db.repos.base import (
    CharacterAlreadyInBranchError,
    ForbiddenMovementPlanError,
    LeafCharacterRemovalForbiddenError,
    RepositoryBase,
    STAGED_CHARACTER_OWNERSHIP_TTL_SECONDS,
    UNSET,
    WEBAUTHN_CHALLENGE_TTL_SECONDS,
    _dump_provenance_json,
    _location_lore_vector_fields,
    format_lore_vector_fields,
    slugify_tag,
    utc_now_iso,
)
from app.db.repos.campaign_lore_items import (
    CampaignItemsMixin,
    CampaignLoreEntriesMixin,
    CampaignLoreItemsMixin,
    CampaignLoreMixin,
    CampaignPersonaItemsMixin,
    CampaignPropsMixin,
    DuplicatePersonaItemError,
)
from app.db.repos.campaign_map_update import CampaignMapUpdateMixin
from app.db.repos.campaign_spatial import (
    CampaignEdgesMixin,
    CampaignMapOpsMixin,
    CampaignOverridesMixin,
    CampaignPartiesMixin,
    CampaignSpatialHydrationMixin,
)
from app.db.repos.campaigns import CampaignsMixin
from app.db.repos.chapters import ChapterBoundaryConflictError, ChaptersMixin
from app.db.repos.character_versions import CharacterVersionsMixin
from app.db.repos.characters import CharactersMixin
from app.db.repos.chloromancer import ChloromancerMixin
from app.db.repos.gm_chat import GmChatMixin
from app.db.repos.media_assets import MediaAssetsMixin
from app.db.repos.notes import NotesMixin
from app.db.repos.personas import PersonasMixin
from app.db.repos.prompt_presets import PromptPresetsMixin
from app.db.repos.schema_init import SchemaInitMixin
from app.db.repos.system_prompts import SystemPromptsMixin
from app.db.repos.themes import ThemesMixin
from app.db.repos.turns import (
    TurnsBranchesMixin,
    TurnsBundlesMixin,
    TurnsEpisodesRollbackMixin,
    TurnsHydrationMixin,
    TurnsPostClerkMixin,
    TurnsSaveMixin,
    TurnsSubtreeDeleteMixin,
)
from app.db.repos.world_locations import WorldLocationsMixin
from app.db.repos.worlds import (
    SaveWorldValidationError,
    WorldsCreateMixin,
    WorldsMediaMixin,
    WorldsMixin,
    WorldsReadMixin,
    WorldsSaveFromCampaignMixin,
    WorldsUpdateGraphMixin,
    WorldsUpdateMixin,
)

__all__ = [
    "AdminMessagesMixin", "AuthUsersMixin", "CampaignEdgesMixin", "CampaignItemsMixin",
    "CampaignLoreEntriesMixin", "CampaignLoreItemsMixin", "CampaignLoreMixin",
    "CampaignMapOpsMixin", "CampaignMapUpdateMixin", "CampaignOverridesMixin",
    "CampaignPartiesMixin", "CampaignPersonaItemsMixin", "CampaignPropsMixin", "CampaignSpatialHydrationMixin",
    "CampaignsMixin", "ChapterBoundaryConflictError", "ChaptersMixin",
    "CharacterAlreadyInBranchError", "CharacterVersionsMixin", "CharactersMixin",
    "ChloromancerMixin", "DuplicatePersonaItemError", "ForbiddenMovementPlanError", "GmChatMixin",
    "LeafCharacterRemovalForbiddenError", "MediaAssetsMixin", "NotesMixin", "PersonasMixin",
    "PromptPresetsMixin", "RepositoryBase", "STAGED_CHARACTER_OWNERSHIP_TTL_SECONDS",
    "SaveWorldValidationError", "SchemaInitMixin", "SystemPromptsMixin", "ThemesMixin", "TurnsBranchesMixin", "TurnsBundlesMixin",
    "TurnsEpisodesRollbackMixin", "TurnsHydrationMixin", "TurnsPostClerkMixin",
    "TurnsSaveMixin", "TurnsSubtreeDeleteMixin", "UNSET", "WEBAUTHN_CHALLENGE_TTL_SECONDS", "WorldLocationsMixin",
    "WorldsCreateMixin", "WorldsMediaMixin", "WorldsMixin", "WorldsReadMixin",
    "WorldsSaveFromCampaignMixin", "WorldsUpdateGraphMixin", "WorldsUpdateMixin", "_dump_provenance_json",
    "_location_lore_vector_fields", "format_lore_vector_fields", "slugify_tag", "utc_now_iso",
]
