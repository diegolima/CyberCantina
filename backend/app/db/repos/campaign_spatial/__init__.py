"""Campaign spatial repository mixins compatibility facade."""

from __future__ import annotations

from app.db.repos.campaign_lore_items import CampaignLoreItemsMixin
from app.db.repos.campaign_map_update import CampaignMapUpdateMixin
from app.db.repos.campaign_spatial.edges import CampaignEdgesMixin
from app.db.repos.campaign_spatial.hydration import CampaignSpatialHydrationMixin
from app.db.repos.campaign_spatial.overrides import CampaignOverridesMixin
from app.db.repos.campaign_spatial.parties_and_plans import CampaignPartiesMixin


class CampaignMapOpsMixin(
    CampaignOverridesMixin,
    CampaignPartiesMixin,
    CampaignEdgesMixin,
    CampaignSpatialHydrationMixin,
    CampaignMapUpdateMixin,
    CampaignLoreItemsMixin,
):
    """Compatibility composite combining all campaign spatial, map update, and lore/item mixins."""


__all__ = [
    "CampaignEdgesMixin",
    "CampaignLoreItemsMixin",
    "CampaignMapOpsMixin",
    "CampaignMapUpdateMixin",
    "CampaignOverridesMixin",
    "CampaignPartiesMixin",
    "CampaignSpatialHydrationMixin",
]
