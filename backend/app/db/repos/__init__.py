"""Domain repository mixins composed into CantinaRepository."""

from __future__ import annotations

from app.db.repos.appointment_history import AppointmentHistoryMixin
from app.db.repos.auth_users import AuthUsersMixin
from app.db.repos.base import (
    ActivePovRemovalForbiddenError,
    CharacterAlreadyInBranchError,
    ForbiddenMovementPlanError,
    LeafCharacterRemovalForbiddenError,
    PersonaAutonomousProfileIncompleteError,
    PersonaRemovalForbiddenError,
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
    CampaignAccessOverridesMixin,
    CampaignEdgesMixin,
    CampaignMapOpsMixin,
    CampaignOverridesMixin,
    CampaignPartiesMixin,
    CampaignSpatialHydrationMixin,
)
from app.db.repos.campaigns import CampaignsMixin
from app.db.repos.chapters import ChapterBoundaryConflictError
from app.db.repos.character_versions import CharacterVersionsMixin
from app.db.repos.characters import CharactersMixin
from app.db.repos.media_assets import MediaAssetsMixin
from app.db.repos.personas import PersonasMixin
from app.db.repos.schema_init import SchemaInitMixin
from app.db.repos.turns import (
    TurnsBranchesMixin,
    TurnsBundlesMixin,
    TurnsEpisodesRollbackMixin,
    TurnsHydrationMixin,
    TurnsPostClerkMixin,
    TurnsProseEditMixin,
    TurnsSaveMixin,
    TurnsSlimBundleMixin,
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
    "ActivePovRemovalForbiddenError",
    "AppointmentHistoryMixin", "AuthUsersMixin", "CampaignAccessOverridesMixin", "CampaignEdgesMixin", "CampaignItemsMixin",
    "CampaignLoreEntriesMixin", "CampaignLoreItemsMixin", "CampaignLoreMixin",
    "CampaignMapOpsMixin", "CampaignMapUpdateMixin", "CampaignOverridesMixin",
    "CampaignPartiesMixin", "CampaignPersonaItemsMixin", "CampaignPropsMixin", "CampaignSpatialHydrationMixin",
    "CampaignsMixin", "ChapterBoundaryConflictError",
    "CharacterAlreadyInBranchError", "CharacterVersionsMixin", "CharactersMixin",
    "DuplicatePersonaItemError", "ForbiddenMovementPlanError",
    "LeafCharacterRemovalForbiddenError", "MediaAssetsMixin", "PersonaAutonomousProfileIncompleteError", "PersonaRemovalForbiddenError", "PersonasMixin",
    "RepositoryBase", "STAGED_CHARACTER_OWNERSHIP_TTL_SECONDS",
    "SaveWorldValidationError", "SchemaInitMixin", "TurnsBranchesMixin", "TurnsBundlesMixin",
    "TurnsEpisodesRollbackMixin", "TurnsHydrationMixin", "TurnsPostClerkMixin", "TurnsProseEditMixin",
    "TurnsSaveMixin", "TurnsSlimBundleMixin", "TurnsSubtreeDeleteMixin", "UNSET", "WEBAUTHN_CHALLENGE_TTL_SECONDS", "WorldLocationsMixin",
    "WorldsCreateMixin", "WorldsMediaMixin", "WorldsMixin", "WorldsReadMixin",
    "WorldsSaveFromCampaignMixin", "WorldsUpdateGraphMixin", "WorldsUpdateMixin", "_dump_provenance_json",
    "_location_lore_vector_fields", "format_lore_vector_fields", "slugify_tag", "utc_now_iso",
]
