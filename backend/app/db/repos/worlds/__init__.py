"""World repository mixins compatibility facade."""

from __future__ import annotations

from app.db.repos.base import utc_now_iso
from app.db.repos.worlds.create import WorldsCreateMixin
from app.db.repos.worlds.media import WorldsMediaMixin
from app.db.repos.worlds.read import (
    WorldsReadMixin,
    _canonical_lore_tuples,
    _world_payload_differs,
)
from app.db.repos.worlds.save_from_campaign import (
    SaveWorldValidationError,
    WorldsSaveFromCampaignMixin,
)
from app.db.repos.worlds.update import WorldsUpdateMixin
from app.db.repos.worlds.update_graph import WorldsUpdateGraphMixin


class WorldsMixin(
    WorldsSaveFromCampaignMixin,
    WorldsMediaMixin,
    WorldsUpdateMixin,
    WorldsUpdateGraphMixin,
    WorldsCreateMixin,
    WorldsReadMixin,
):
    """Compatibility composite combining all world repository mixins."""


__all__ = [
    "SaveWorldValidationError",
    "WorldsCreateMixin",
    "WorldsMediaMixin",
    "WorldsMixin",
    "WorldsReadMixin",
    "WorldsSaveFromCampaignMixin",
    "WorldsUpdateGraphMixin",
    "WorldsUpdateMixin",
    "_canonical_lore_tuples",
    "_world_payload_differs",
    "utc_now_iso",
]
