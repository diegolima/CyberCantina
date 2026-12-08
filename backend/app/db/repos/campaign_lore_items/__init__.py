"""Campaign item, lore, and location prop repository mixins compatibility facade."""

from __future__ import annotations

from app.db.repos.campaign_lore_items.items import CampaignItemsMixin
from app.db.repos.campaign_lore_items.lore import CampaignLoreMixin
from app.db.repos.campaign_lore_items.lore_entries import CampaignLoreEntriesMixin
from app.db.repos.campaign_lore_items.persona_items import (
    CampaignPersonaItemsMixin,
    DuplicatePersonaItemError,
)
from app.db.repos.campaign_lore_items.props import CampaignPropsMixin


class CampaignLoreItemsMixin(
    CampaignItemsMixin,
    CampaignLoreMixin,
    CampaignLoreEntriesMixin,
    CampaignPersonaItemsMixin,
    CampaignPropsMixin,
):
    """Compatibility composite combining all campaign item, lore, major-event, and prop mixins."""


__all__ = [
    "CampaignItemsMixin",
    "CampaignLoreEntriesMixin",
    "CampaignLoreItemsMixin",
    "CampaignLoreMixin",
    "CampaignPersonaItemsMixin",
    "CampaignPropsMixin",
    "DuplicatePersonaItemError",
]
