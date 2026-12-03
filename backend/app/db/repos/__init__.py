"""Domain repository mixins composed into CantinaRepository.

Submodules:
- `base` / `schema_init`: SQLite connection helpers, WAL pragmas, schema DDL init
- `auth_users` / `prompt_presets` / `notes`: Users, WebAuthn/sessions, presets, notes
- `worlds` / `world_locations` / `world_lore_map`: World catalog, spatial containers/nodes/edges
- `characters` / `character_versions` / `personas`: Characters, version snapshots, personas
- `campaigns` / `turns`: Campaign lifecycle, turn tree DAG, episodic chunks, state bundles
- `campaign_spatial` / `campaign_map_update` / `campaign_lore_items`: Runtime map & inventory overrides
"""

from __future__ import annotations

from app.db.repos.base import RepositoryBase
from app.db.repos.schema_init import SchemaInitMixin
from app.db.repos.auth_users import AuthUsersMixin
from app.db.repos.worlds import WorldsMixin
from app.db.repos.world_locations import WorldLocationsMixin
from app.db.repos.characters import CharactersMixin
from app.db.repos.personas import PersonasMixin
from app.db.repos.campaigns import CampaignsMixin
from app.db.repos.chapters import ChapterBoundaryConflictError, ChaptersMixin
from app.db.repos.prompt_presets import PromptPresetsMixin
from app.db.repos.turns import TurnsBranchesMixin
from app.db.repos.campaign_spatial import CampaignMapOpsMixin
from app.db.repos.admin_messages import AdminMessagesMixin
from app.db.repos.chloromancer import ChloromancerMixin
from app.db.repos.gm_chat import GmChatMixin
from app.db.repos.media_assets import MediaAssetsMixin
from app.db.repos.notes import NotesMixin
from app.db.repos.themes import ThemesMixin
from app.db.repos.base import (
    CharacterAlreadyInBranchError,
    ForbiddenMovementPlanError,
    LeafCharacterRemovalForbiddenError,
    STAGED_CHARACTER_OWNERSHIP_TTL_SECONDS,
    UNSET,
    WEBAUTHN_CHALLENGE_TTL_SECONDS,
    _dump_provenance_json,
    _location_lore_vector_fields,
    slugify_tag,
    utc_now_iso,
)
