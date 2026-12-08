"""Campaign player persona inventory endpoints."""

from __future__ import annotations

import asyncio

from fastapi import Depends, HTTPException

from app.auth import get_current_user
from app.db.repository import UNSET, DuplicatePersonaItemError
from app.dependencies import get_repo
from app.routers.campaign_routes.schemas_and_gate import (
    PersonaItemActionRequest,
    _resolve_facade_attr,
    campaign_turn_gate,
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
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        await asyncio.to_thread(repo.get_campaign, campaign_id, owner_id=current_user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Campaign not found.") from exc

    fields_set = req.model_fields_set
    gate = _resolve_facade_attr("campaign_turn_gate", campaign_turn_gate)
    async with gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().mutate_campaign_persona_item,
                campaign_id,
                item=req.item,
                item_id=req.item_id,
                action=req.action,
                target=req.target,
                new_name=req.new_name if "new_name" in fields_set else UNSET,
                note=req.note if "note" in fields_set else UNSET,
                flags=req.flags if "flags" in fields_set else UNSET,
                lore_id=req.lore_id if "lore_id" in fields_set else UNSET,
                is_secret=req.is_secret if "is_secret" in fields_set else UNSET,
                trigger_keywords=(
                    req.trigger_keywords if "trigger_keywords" in fields_set else UNSET
                ),
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail="Campaign, turn, or persona item not found."
            ) from exc
        except DuplicatePersonaItemError as exc:
            raise HTTPException(
                status_code=409,
                detail="An item with that name already exists in that section.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="Invalid persona item update request."
            ) from exc
