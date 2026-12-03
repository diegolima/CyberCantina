"""Branch-aware SQLite repository for Worlds, Characters, Spatial Graph, and Turn Trees."""

from __future__ import annotations

from app.db.repos import (
    AdminMessagesMixin,
    AuthUsersMixin,
    CampaignMapOpsMixin,
    CampaignsMixin,
    ChapterBoundaryConflictError,
    ChaptersMixin,
    CharacterAlreadyInBranchError,
    CharactersMixin,
    ChloromancerMixin,
    ForbiddenMovementPlanError,
    GmChatMixin,
    LeafCharacterRemovalForbiddenError,
    MediaAssetsMixin,
    NotesMixin,
    PersonasMixin,
    PromptPresetsMixin,
    RepositoryBase,
    STAGED_CHARACTER_OWNERSHIP_TTL_SECONDS,
    SchemaInitMixin,
    ThemesMixin,
    TurnsBranchesMixin,
    UNSET,
    WEBAUTHN_CHALLENGE_TTL_SECONDS,
    WorldLocationsMixin,
    WorldsMixin,
    _dump_provenance_json,
    _location_lore_vector_fields,
    slugify_tag,
    utc_now_iso,
)
from app.db.vector_store import embed_text, embed_texts


class CantinaRepository(
    AdminMessagesMixin,
    NotesMixin,
    ThemesMixin,
    ChloromancerMixin,
    GmChatMixin,
    CampaignMapOpsMixin,
    ChaptersMixin,
    TurnsBranchesMixin,
    PromptPresetsMixin,
    CampaignsMixin,
    PersonasMixin,
    CharactersMixin,
    WorldLocationsMixin,
    WorldsMixin,
    MediaAssetsMixin,
    AuthUsersMixin,
    SchemaInitMixin,
    RepositoryBase,
):
    """Data access layer with native turn-tree and spatial graph traversal."""


__all__ = [
    "CantinaRepository",
    "ChapterBoundaryConflictError",
    "CharacterAlreadyInBranchError",
    "ForbiddenMovementPlanError",
    "LeafCharacterRemovalForbiddenError",
    "STAGED_CHARACTER_OWNERSHIP_TTL_SECONDS",
    "UNSET",
    "WEBAUTHN_CHALLENGE_TTL_SECONDS",
    "_dump_provenance_json",
    "_location_lore_vector_fields",
    "embed_text",
    "embed_texts",
    "slugify_tag",
    "utc_now_iso",
]
