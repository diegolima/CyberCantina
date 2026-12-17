"""Campaign player persona inventory endpoints."""

from __future__ import annotations

import asyncio

from fastapi import Depends

from app.auth import get_current_user
from app.db.repository import UNSET
from app.routers.campaign_routes.guards import (
    campaign_error_boundary,
    owned_campaign_turn_lock,
)
from app.routers.campaign_routes.schemas_and_gate import (
    PersonaItemActionRequest,
    router,
)
from app.schemas.auth import UserProfile
from app.schemas.turn import CampaignStateBundle


@router.post("/api/campaigns/{campaign_id}/persona-items", response_model=CampaignStateBundle)
async def mutate_campaign_persona_item(
    campaign_id: str,
    req: PersonaItemActionRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Equip, unequip, remove, add, or update a player persona item on the active leaf turn (applies next turn)."""
    fields_set = req.model_fields_set
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _campaign):
        with campaign_error_boundary(
            not_found_detail="Campaign, turn, or persona item not found.",
            bad_request_detail="Invalid persona item update request.",
            conflict_detail="An item with that name already exists in that section.",
        ):
            return await asyncio.to_thread(
                repo.mutate_campaign_persona_item,
                campaign_id,
                item=req.item,
                item_id=req.item_id,
                action=req.action,
                target=req.target,
                new_name=req.new_name if "new_name" in fields_set else UNSET,
                note=req.note if "note" in fields_set else UNSET,
                directives=req.directives if "directives" in fields_set else UNSET,
                flags=req.flags if "flags" in fields_set else UNSET,
                lore_id=req.lore_id if "lore_id" in fields_set else UNSET,
                unlocks_links=req.unlocks_links if "unlocks_links" in fields_set else UNSET,
                is_secret=req.is_secret if "is_secret" in fields_set else UNSET,
                trigger_keywords=(
                    req.trigger_keywords if "trigger_keywords" in fields_set else UNSET
                ),
                owner_id=current_user.id,
            )
