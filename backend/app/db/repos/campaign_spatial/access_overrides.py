"""Branch-scoped spatial edge lock overrides and player standing access mixin."""

from __future__ import annotations

import json
from typing import Any

from app.db.repos.base import UNSET
from app.db.repos.spatial_access_helpers import (  # noqa: F401
    mutate_actor_item_unlock_links_conn,
    mutate_npc_bypass_links_conn,
    mutate_player_bypass_links_conn,
    update_edge_block_overrides_dict,
    validate_campaign_spatial_link_overrides_conn,
    walk_campaign_branch_turn_ids_conn,
    write_player_bypass_links_conn,
)
from app.schemas.party import MovementLinkOverride
from app.schemas.spatial_links import coerce_edge_block_overrides
from app.schemas.turn import CampaignStateBundle


class CampaignAccessOverridesMixin:
    """GM Mode branch-scoped edge lock overrides and player standing access updates."""

    def set_campaign_edge_block_override(
        self: Any,
        campaign_id: str,
        edge_id: str,
        *,
        primary_override: bool | None | Any = UNSET,
        reciprocal_override: bool | None | Any = UNSET,
        apply_both: bool = False,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Set or reset branch-scoped `edge_block_overrides` without mutating base edges (GM Mode)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        self._require_gm_lore_unlocked(campaign)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        leaf_turn_id = campaign.active_leaf_turn_id

        branch_turns = self.get_branch_turn_chain(leaf_turn_id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids)
        primary = next((e for e in world.edges if e.id == edge_id), None)
        if primary is None:
            raise KeyError(f"Edge '{edge_id}' not found in campaign '{campaign_id}'")
        reciprocal = next(
            (
                e
                for e in world.edges
                if e.from_location_id == primary.to_location_id
                and e.to_location_id == primary.from_location_id
            ),
            None,
        )

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            ws_row = conn.execute(
                "SELECT edge_block_overrides_json FROM world_state_snapshots WHERE turn_id = ?",
                (leaf_turn_id,),
            ).fetchone()
            if not ws_row:
                raise KeyError(f"World snapshot for turn '{leaf_turn_id}' not found")
            overrides = coerce_edge_block_overrides(
                json.loads(ws_row["edge_block_overrides_json"] or "{}")
                if ws_row["edge_block_overrides_json"]
                else {}
            )
            if primary_override is not UNSET:
                update_edge_block_overrides_dict(
                    overrides,
                    from_location_id=primary.from_location_id,
                    to_location_id=primary.to_location_id,
                    base_is_blocked=bool(primary.is_blocked),
                    override_value=primary_override,
                )
            if reciprocal is not None:
                eff_rec = primary_override if apply_both else reciprocal_override
                if eff_rec is not UNSET:
                    update_edge_block_overrides_dict(
                        overrides,
                        from_location_id=reciprocal.from_location_id,
                        to_location_id=reciprocal.to_location_id,
                        base_is_blocked=bool(reciprocal.is_blocked),
                        override_value=eff_rec,
                    )
            conn.execute(
                "UPDATE world_state_snapshots SET edge_block_overrides_json = ? WHERE turn_id = ?",
                (json.dumps(overrides), leaf_turn_id),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def update_campaign_player_bypass_links(
        self: Any,
        campaign_id: str,
        bypass_blocked_links: list[MovementLinkOverride],
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Replace player standing `player_bypass_blocked_links` on the active leaf turn (GM Mode)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        self._require_gm_lore_unlocked(campaign)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        leaf_turn_id = campaign.active_leaf_turn_id

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            valid_turn_ids = walk_campaign_branch_turn_ids_conn(
                conn, campaign_id=campaign_id, leaf_turn_id=leaf_turn_id
            )
            validated = validate_campaign_spatial_link_overrides_conn(
                conn,
                world_id=campaign.world_id,
                valid_turn_ids=valid_turn_ids,
                links=list(bypass_blocked_links),
                unlock_lore=bool(campaign.world_settings.unlock_lore),
                leaf_turn_id=leaf_turn_id,
                max_items=64,
            )
            write_player_bypass_links_conn(
                conn,
                leaf_turn_id=leaf_turn_id,
                persona_snapshot=campaign.persona_snapshot,
                bypass_blocked_links=validated,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
