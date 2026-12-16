"""Confirm, cancel, and player-masking routes for GM Talk spatial access proposals."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import sqlite3

from fastapi import Depends, HTTPException

from app.auth import get_current_user
from app.db.repos.spatial_access_helpers import (
    mutate_actor_item_unlock_links_conn,
    mutate_npc_bypass_links_conn,
    mutate_player_bypass_links_conn,
    update_edge_block_overrides_dict,
    validate_campaign_spatial_link_overrides_conn,
)
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_tools import mask_gm_spatial_access_proposals_for_player
from app.engine.movement import compute_non_secret_reachable_location_ids
from app.errors import DomainForbiddenError
from app.routers.campaign_routes.gm_character_routes import mask_gm_character_proposals_for_bundle
from app.routers.campaign_routes.gm_proposal_routes import _mask_proposals_for_bundle
from app.routers.campaign_routes.guards import (
    campaign_error_boundary,
    owned_campaign_turn_lock,
)
from app.routers.campaign_routes.schemas_and_gate import router
from app.routers.campaign_routes.slim_context import project_campaign_response_for_slim
from app.schemas.actor_identity import is_controlled_actor
from app.schemas.auth import UserProfile
from app.schemas.gm import (
    GmChapterProposal,
    GmCharacterProposal,
    GmChatMessage,
    GmCodexProposal,
    GmMovementProposal,
    GmProposalActionRequest,
    GmSpatialAccessChangeItem,
    GmSpatialAccessProposal,
    GmSpatialAccessProposalConfirmRequest,
    GmSpatialAccessProposalConfirmResponse,
)
from app.schemas.party import MovementLinkOverride, USER_PARTY_MEMBER_ID
from app.schemas.spatial_links import coerce_edge_block_overrides
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import resolve_revealed_edge_pairs


@dataclass
class _GmTurnProposalBundle:
    """Mutable collector for staged proposal cards produced during one GM Talk stream."""

    proposals: list[GmCodexProposal] = field(default_factory=list)
    movement_proposals: list[GmMovementProposal] = field(default_factory=list)
    chapter_proposals: list[GmChapterProposal] = field(default_factory=list)
    spatial_access_proposals: list[GmSpatialAccessProposal] = field(default_factory=list)
    character_proposals: list[GmCharacterProposal] = field(default_factory=list)
    chapter_tool_used: bool = False

    def apply_event(self, ev_kind: str, ev_val: object) -> bool:
        if ev_kind == "proposals":
            self.proposals = list(ev_val)  # type: ignore[arg-type]
        elif ev_kind == "movement_proposals":
            self.movement_proposals = list(ev_val)  # type: ignore[arg-type]
        elif ev_kind == "chapter_proposals":
            self.chapter_proposals = list(ev_val)  # type: ignore[arg-type]
        elif ev_kind == "spatial_access_proposals":
            self.spatial_access_proposals = list(ev_val)  # type: ignore[arg-type]
        elif ev_kind == "character_proposals":
            self.character_proposals = list(ev_val)  # type: ignore[arg-type]
        elif ev_kind == "chapter_tool_used":
            self.chapter_tool_used = bool(ev_val)
        else:
            return False
        return True

    def has_any(self) -> bool:
        return bool(
            self.proposals
            or self.movement_proposals
            or self.chapter_proposals
            or self.spatial_access_proposals
            or self.character_proposals
        )


def mask_gm_messages_for_bundle(
    repo: object,
    bundle: CampaignStateBundle,
    messages: list[GmChatMessage],
    *,
    owner_id: str,
) -> list[GmChatMessage]:
    """Mask movement, spatial access, and character proposals across persisted GM Talk messages."""
    if bundle.campaign.world_settings.unlock_lore or not any(
        m.movement_proposals or m.spatial_access_proposals or m.character_proposals
        for m in messages
    ):
        return messages
    return [
        m.model_copy(
            update={
                "movement_proposals": (
                    _mask_proposals_for_bundle(
                        repo, bundle, m.movement_proposals, owner_id=owner_id
                    )
                    if m.movement_proposals
                    else m.movement_proposals
                ),
                "spatial_access_proposals": (
                    mask_gm_spatial_access_proposals_for_bundle(
                        repo, bundle, m.spatial_access_proposals, owner_id=owner_id
                    )
                    if m.spatial_access_proposals
                    else m.spatial_access_proposals
                ),
                "character_proposals": (
                    mask_gm_character_proposals_for_bundle(
                        repo, bundle, m.character_proposals, owner_id=owner_id
                    )
                    if m.character_proposals
                    else m.character_proposals
                ),
            }
        )
        if (m.movement_proposals or m.spatial_access_proposals or m.character_proposals)
        else m
        for m in messages
    ]


def mask_gm_spatial_access_proposals_for_bundle(
    repo: object,
    bundle: object,
    proposals: list[GmSpatialAccessProposal],
    *,
    owner_id: str,
) -> list[GmSpatialAccessProposal]:
    """Redact spatial access proposals touching undiscovered secret links when GM Mode is OFF."""
    if (
        not isinstance(bundle, CampaignStateBundle)
        or bundle.campaign.world_settings.unlock_lore
        or not proposals
    ):
        return list(proposals)

    valid_turn_ids = {t.id for t in bundle.active_branch_turns}
    try:
        world_rec = repo.get_world(  # type: ignore[attr-defined]
            bundle.campaign.world_id,
            owner_id=owner_id,
            valid_turn_ids=valid_turn_ids,
            campaign_id=bundle.campaign.id,
        )
        full_locs = list(world_rec.locations)
        full_edges = list(world_rec.edges)
    except Exception:
        full_locs = list(bundle.visible_locations)
        full_edges = list(bundle.visible_edges)

    vis = _compute_branch_visibility(bundle)
    snap = bundle.current_world_snapshot
    rev_ids = set(snap.revealed_edge_ids or ())
    rev_pairs = resolve_revealed_edge_pairs(full_edges, rev_ids)
    anchor_loc_id = snap.active_location_id or bundle.active_location.id
    start_id = next(
        (loc.id for loc in full_locs if loc.is_starting_location),
        full_locs[0].id if full_locs else anchor_loc_id,
    )
    non_secret_ids = compute_non_secret_reachable_location_ids(
        full_locs,
        full_edges,
        start_location_id=start_id,
        revealed_edge_ids=rev_ids,
        revealed_edge_pairs=rev_pairs,
        visited_location_ids=snap.visited_location_ids or (),
        current_location_id=anchor_loc_id,
    )
    return mask_gm_spatial_access_proposals_for_player(
        proposals,
        unlock_lore=False,
        edges=full_edges,
        revealed_edge_ids=rev_ids,
        revealed_edge_pairs=rev_pairs,
        non_secret_reachable_ids=non_secret_ids,
        visible_char_ids=set(vis.visible_character_ids),
        persona_character_id=vis.persona_character_id,
        pov_actor_id=vis.pov_actor_id,
    )


def _merge_editable_changes(
    stored: list[GmSpatialAccessChangeItem],
    edited: list[GmSpatialAccessChangeItem] | None,
) -> list[GmSpatialAccessChangeItem]:
    if edited is None:
        return list(stored)
    if len(edited) != len(stored):
        raise HTTPException(
            status_code=422,
            detail="Edited changes must preserve the exact number and order of proposed items.",
        )
    merged: list[GmSpatialAccessChangeItem] = []
    for base, mod in zip(stored, edited, strict=True):
        if (
            mod.id != base.id
            or mod.kind != base.kind
            or mod.from_location_id != base.from_location_id
            or mod.to_location_id != base.to_location_id
            or (mod.actor_id or None) != (base.actor_id or None)
            or (mod.item_id or None) != (base.item_id or None)
        ):
            raise HTTPException(
                status_code=422,
                detail="Only per-change 'include' and 'bidirectional' toggles may be edited before confirming.",
            )
        merged.append(
            base.model_copy(
                update={
                    "include": bool(mod.include),
                    "bidirectional": bool(mod.bidirectional),
                }
            )
        )
    return merged


def _apply_world_lock_change(
    overrides: dict[str, bool],
    *,
    change: GmSpatialAccessChangeItem,
    edges_by_pair: dict[tuple[str, str], bool],
) -> None:
    fwd = (change.from_location_id, change.to_location_id)
    rev = (change.to_location_id, change.from_location_id)
    has_fwd = fwd in edges_by_pair
    has_rev = bool(change.bidirectional) and rev in edges_by_pair
    if not has_fwd and not has_rev:
        raise ValueError("Target map link no longer exists on the active timeline branch.")
    override_val: bool | None = (
        False
        if change.kind == "world_unblocked"
        else (True if change.kind == "world_relocked" else None)
    )
    if has_fwd:
        update_edge_block_overrides_dict(
            overrides,
            from_location_id=change.from_location_id,
            to_location_id=change.to_location_id,
            base_is_blocked=edges_by_pair[fwd],
            override_value=override_val,
        )
    if has_rev:
        update_edge_block_overrides_dict(
            overrides,
            from_location_id=change.to_location_id,
            to_location_id=change.from_location_id,
            base_is_blocked=edges_by_pair[rev],
            override_value=override_val,
        )


def _apply_changes_atomically_conn(
    conn: sqlite3.Connection,
    *,
    bundle: CampaignStateBundle,
    valid_turn_ids: set[str],
    edges_by_pair: dict[tuple[str, str], bool],
    changes: list[GmSpatialAccessChangeItem],
) -> None:
    leaf_turn_id = bundle.campaign.active_leaf_turn_id
    if not leaf_turn_id:
        raise ValueError("Campaign has no active leaf turn.")

    ws_row = conn.execute(
        "SELECT edge_block_overrides_json FROM world_state_snapshots WHERE turn_id = ?",
        (leaf_turn_id,),
    ).fetchone()
    if not ws_row:
        raise KeyError("World snapshot for active turn not found.")
    overrides = coerce_edge_block_overrides(
        json.loads(ws_row["edge_block_overrides_json"] or "{}")
        if ws_row["edge_block_overrides_json"]
        else {}
    )
    touched_world_overrides = False

    for ch in changes:
        if not ch.include:
            continue
        if ch.kind in ("world_unblocked", "world_relocked", "world_lock_reset"):
            _apply_world_lock_change(overrides, change=ch, edges_by_pair=edges_by_pair)
            touched_world_overrides = True
            continue

        link = MovementLinkOverride(
            from_location_id=ch.from_location_id,
            to_location_id=ch.to_location_id,
            bidirectional=ch.bidirectional,
        )
        if ch.kind in ("actor_access_granted", "bind_item_key"):
            validate_campaign_spatial_link_overrides_conn(
                conn,
                world_id=bundle.campaign.world_id,
                valid_turn_ids=valid_turn_ids,
                links=[link],
                unlock_lore=True,
                leaf_turn_id=leaf_turn_id,
            )

        actor_id = ch.actor_id or ""
        if ch.kind in ("actor_access_granted", "actor_access_revoked"):
            grant = ch.kind == "actor_access_granted"
            if is_controlled_actor(
                actor_id,
                bundle.campaign.persona_character_id,
                bundle.campaign.active_pov_actor_id,
            ):
                if (
                    actor_id in (USER_PARTY_MEMBER_ID, "player")
                    or (
                        bundle.campaign.persona_character_id
                        and actor_id == bundle.campaign.persona_character_id
                    )
                ):
                    mutate_player_bypass_links_conn(
                        conn,
                        leaf_turn_id=leaf_turn_id,
                        persona_snapshot=bundle.campaign.persona_snapshot,
                        from_location_id=ch.from_location_id,
                        to_location_id=ch.to_location_id,
                        bidirectional=ch.bidirectional,
                        grant=grant,
                    )
                if actor_id not in (USER_PARTY_MEMBER_ID, "player"):
                    mutate_npc_bypass_links_conn(
                        conn,
                        leaf_turn_id=leaf_turn_id,
                        actor_id=actor_id,
                        from_location_id=ch.from_location_id,
                        to_location_id=ch.to_location_id,
                        bidirectional=ch.bidirectional,
                        grant=grant,
                    )
            else:
                mutate_npc_bypass_links_conn(
                    conn,
                    leaf_turn_id=leaf_turn_id,
                    actor_id=actor_id,
                    from_location_id=ch.from_location_id,
                    to_location_id=ch.to_location_id,
                    bidirectional=ch.bidirectional,
                    grant=grant,
                )
            continue

        if ch.kind in ("bind_item_key", "unbind_item_key"):
            if not actor_id or not ch.item_id:
                raise ValueError("Item key change is missing actor_id or item_id.")
            mutate_actor_item_unlock_links_conn(
                conn,
                leaf_turn_id=leaf_turn_id,
                actor_id=actor_id,
                item_id=ch.item_id,
                from_location_id=ch.from_location_id,
                to_location_id=ch.to_location_id,
                bidirectional=ch.bidirectional,
                bind=(ch.kind == "bind_item_key"),
                persona_snapshot=bundle.campaign.persona_snapshot,
            )

    if touched_world_overrides:
        conn.execute(
            "UPDATE world_state_snapshots SET edge_block_overrides_json = ? WHERE turn_id = ?",
            (json.dumps(overrides), leaf_turn_id),
        )


@router.post(
    "/api/campaigns/{campaign_id}/gm/spatial-access-proposals/{proposal_id}/confirm",
    response_model=GmSpatialAccessProposalConfirmResponse,
)
async def confirm_campaign_gm_spatial_access_proposal(
    campaign_id: str,
    proposal_id: str,
    req: GmSpatialAccessProposalConfirmRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> GmSpatialAccessProposalConfirmResponse:
    """Validate and apply all included spatial access changes atomically in GM Mode."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _):
        with campaign_error_boundary(not_found_detail="Campaign not found."):
            bundle = await asyncio.to_thread(
                repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
            )

        if not bundle.campaign.world_settings.unlock_lore:
            raise HTTPException(
                status_code=403,
                detail="GM Mode (Unlock Lore) must be enabled to confirm spatial access changes.",
            )

        valid_turn_ids = {t.id for t in bundle.active_branch_turns}
        found = repo.get_gm_spatial_access_proposal(
            campaign_id, proposal_id, valid_turn_ids=valid_turn_ids
        )
        if found is None:
            raise HTTPException(
                status_code=404,
                detail="GM spatial access proposal was not found on the active timeline branch.",
            )
        msg_id, existing_prop = found
        if req.proposal_message_id and req.proposal_message_id != msg_id:
            raise HTTPException(
                status_code=400,
                detail="GM spatial access proposal does not belong to the specified message.",
            )
        if existing_prop.masked_secret:
            raise HTTPException(
                status_code=403,
                detail="Secret spatial access proposals cannot be confirmed while masked.",
            )
        if existing_prop.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"GM spatial access proposal has already been {existing_prop.status}.",
            )

        final_changes = _merge_editable_changes(
            existing_prop.draft.changes,
            req.draft.changes if req.draft is not None else None,
        )
        if not any(ch.include for ch in final_changes):
            raise HTTPException(
                status_code=422,
                detail="Select at least one change item before confirming.",
            )

        world = await asyncio.to_thread(
            repo.get_world, bundle.campaign.world_id, valid_turn_ids=valid_turn_ids
        )
        edges_by_pair = {
            (e.from_location_id, e.to_location_id): bool(e.is_blocked) for e in world.edges
        }

        def _commit_atomic() -> GmSpatialAccessProposal | None:
            conn = repo._connect()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                _apply_changes_atomically_conn(
                    conn,
                    bundle=bundle,
                    valid_turn_ids=valid_turn_ids,
                    edges_by_pair=edges_by_pair,
                    changes=final_changes,
                )
                updated_prop = repo.update_gm_spatial_access_proposal_status(
                    campaign_id,
                    proposal_id,
                    "confirmed",
                    valid_turn_ids=valid_turn_ids,
                    final_changes=final_changes,
                    expected_status="pending",
                    conn=conn,
                )
                if updated_prop is None:
                    conn.rollback()
                    return None
                conn.commit()
                return updated_prop
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

        try:
            confirmed_prop = await asyncio.to_thread(_commit_atomic)
        except DomainForbiddenError as exc:
            raise HTTPException(status_code=403, detail=exc.user_message) from exc
        except KeyError as exc:
            raise HTTPException(
                status_code=404,
                detail="Target map snapshot or character state no longer exists.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="One or more spatial access changes reference invalid links, actors, or items.",
            ) from exc

        if confirmed_prop is None:
            raise HTTPException(
                status_code=409,
                detail="GM spatial access proposal is no longer pending.",
            )

        updated_bundle = await asyncio.to_thread(
            repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
        )
        return GmSpatialAccessProposalConfirmResponse(
            bundle=project_campaign_response_for_slim(updated_bundle),
            proposal=confirmed_prop,
        )


@router.patch("/api/campaigns/{campaign_id}/gm/spatial-access-proposals/{proposal_id}")
async def update_campaign_gm_spatial_access_proposal(
    campaign_id: str,
    proposal_id: str,
    req: GmProposalActionRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, object]:
    """Cancel a pending GM spatial access proposal deterministically on the active branch."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _):
        with campaign_error_boundary(not_found_detail="Campaign not found."):
            bundle = await asyncio.to_thread(
                repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
            )

        valid_turn_ids = {t.id for t in bundle.active_branch_turns}
        found = repo.get_gm_spatial_access_proposal(
            campaign_id, proposal_id, valid_turn_ids=valid_turn_ids
        )
        if found is None:
            raise HTTPException(
                status_code=404,
                detail="GM spatial access proposal was not found on the active timeline branch.",
            )
        _msg_id, existing_prop = found
        if existing_prop.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"GM spatial access proposal has already been {existing_prop.status}.",
            )
        updated = repo.update_gm_spatial_access_proposal_status(
            campaign_id,
            proposal_id,
            req.status,
            valid_turn_ids=valid_turn_ids,
            expected_status="pending",
        )
        if updated is None:
            raise HTTPException(
                status_code=409,
                detail="GM spatial access proposal is no longer pending.",
            )
        masked = mask_gm_spatial_access_proposals_for_bundle(
            repo, bundle, [updated], owner_id=current_user.id
        )[0]
        return {"proposal": masked.model_dump()}
