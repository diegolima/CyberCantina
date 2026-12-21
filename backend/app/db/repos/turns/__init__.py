"""Turn repository mixins compatibility facade."""

from __future__ import annotations

from app.db.repos.turns.bundles import TurnsBundlesMixin
from app.db.repos.turns.episodes_and_rollback import TurnsEpisodesRollbackMixin
from app.db.repos.turns.post_clerk import TurnsPostClerkMixin
from app.db.repos.turns.prose_edit import TurnsProseEditMixin
from app.db.repos.turns.props_and_hydration import (
    TurnsHydrationMixin,
    _merge_spawned_props,
    _redact_unrevealed_props_from_location,
    resolve_effective_location_props,
)
from app.db.repos.turns.save_turn import TurnsSaveMixin
from app.db.repos.turns.slim_bundle import TurnsSlimBundleMixin
from app.db.repos.turns.subtree_delete import TurnsSubtreeDeleteMixin
from app.db.vector_store import embed_text


class TurnsBranchesMixin(
    TurnsBundlesMixin,
    TurnsEpisodesRollbackMixin,
    TurnsPostClerkMixin,
    TurnsProseEditMixin,
    TurnsSaveMixin,
    TurnsHydrationMixin,
    TurnsSlimBundleMixin,
    TurnsSubtreeDeleteMixin,
):
    """Compatibility composite combining all turn/branch repository mixins."""


__all__ = [
    "TurnsBranchesMixin",
    "TurnsBundlesMixin",
    "TurnsEpisodesRollbackMixin",
    "TurnsHydrationMixin",
    "TurnsPostClerkMixin",
    "TurnsProseEditMixin",
    "TurnsSaveMixin",
    "TurnsSlimBundleMixin",
    "TurnsSubtreeDeleteMixin",
    "_merge_spawned_props",
    "_redact_unrevealed_props_from_location",
    "embed_text",
    "resolve_effective_location_props",
]
