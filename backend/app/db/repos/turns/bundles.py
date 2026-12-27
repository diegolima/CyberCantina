"""Active branch state bundle assembly, turn deltas, and secret masking filters."""

from __future__ import annotations

from collections.abc import Sequence
import json
from typing import Any

from app.db.repos.base import _chunked
from app.db.repos.character_clone_helpers import parse_character_row_record
from app.db.repos.fog_of_war import resolve_pov_discovered_state_for_turn
from app.db.repos.pov_view_helpers import (
    get_turn_pov_views_conn,
    get_turn_pov_views_for_turns_conn,
    load_active_pov_views,
    select_uncached_pov_replay_turns,
    upsert_turn_pov_view_conn,
)
from app.db.repos.turns.props_and_hydration import resolve_effective_location_props
from app.engine.movement import (
    compute_non_secret_reachable_location_ids,
    get_in_transit_character_ids,
    mask_movement_events_for_player,
    mask_movement_plan_for_player,
)
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, MemoryShard
from app.schemas.persona import PersonaTurnStateSnapshot
from app.schemas.pov import (
    POV_REWRITE_PROMPT_VERSION,
    PovReplayScope,
    TurnPovViewRecord,
    TurnWitnessMode,
)
from app.schemas.turn import (
    CampaignRecord,
    CampaignStateBundle,
    CampaignTurnDelta,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.schemas.world import LocationEdge, is_edge_revealed


class TurnsBundlesMixin:
    """Branch-scoped bundle assembly and player spoiler-masking filters."""

    def _hydrate_branch_world_and_locations(
        self,
        campaign: CampaignRecord,
        valid_turn_ids: set[str],
        leaf_turn: TurnNodeRecord,
    ) -> tuple[Any, Any, list[Any], list[Any]]:
        """Load filtered world, active location, neighbor locations, and visible edges."""
        campaign_id = campaign.id
        world_filtered = self.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids, campaign_id=campaign_id)
        _, pov_disc, pov_active_loc_id = resolve_pov_discovered_state_for_turn(campaign, leaf_turn)
        visited_set = set(pov_disc.visited_location_ids) | (
            {pov_active_loc_id} if pov_active_loc_id else set()
        )
        loc_by_id = {loc.id: loc for loc in world_filtered.locations}
        for loc in world_filtered.locations:
            loc.is_visited = loc.id in visited_set

        if pov_active_loc_id in loc_by_id:
            active_loc = loc_by_id[pov_active_loc_id].model_copy(
                update={"is_visited": True}
            )
        else:
            active_loc = self.get_location(
                pov_active_loc_id,
                campaign_id=campaign_id,
                valid_turn_ids=valid_turn_ids,
            )
            active_loc.is_visited = True

        revealed_ids, revealed_pairs = self._resolve_revealed_edge_state(
            campaign.world_id, pov_disc.revealed_edge_ids
        )
        gm_lore_unlocked = bool(campaign.world_settings.unlock_lore)
        neighbors = [
            nb
            for nb in self.get_neighbor_locations(
                campaign.world_id, active_loc.id, valid_turn_ids=valid_turn_ids, campaign_id=campaign_id
            )
            if gm_lore_unlocked
            or not nb.is_secret
            or is_edge_revealed(nb.edge_id, active_loc.id, nb.destination.id, revealed_ids, revealed_pairs)
        ]
        for nb in neighbors:
            if nb.destination.id in loc_by_id:
                nb.destination = loc_by_id[nb.destination.id].model_copy(
                    update={"lore_nodes": nb.destination.lore_nodes}
                )
            else:
                nb.destination.is_visited = nb.destination.id in visited_set

        visible_edges = [
            edge
            for edge in world_filtered.edges
            if gm_lore_unlocked
            or not edge.is_secret
            or is_edge_revealed(edge.id, edge.from_location_id, edge.to_location_id, revealed_ids, revealed_pairs)
        ]
        return world_filtered, active_loc, neighbors, visible_edges

    def _load_branch_characters_and_persona(
        self,
        campaign: CampaignRecord,
        leaf_turn: TurnNodeRecord,
        active_location_id: str,
        valid_turn_ids: set[str],
    ) -> tuple[list[str], dict[str, CharacterRecord], PersonaTurnStateSnapshot]:
        """Resolve present character IDs, character records, and persona turn state."""
        campaign_id = campaign.id
        active_pov_id = (
            campaign.active_pov_actor_id or campaign.persona_character_id
        )
        conn_ret = self._connect()
        try:
            retired_rows = conn_ret.execute(
                """
                SELECT character_id, retired_at_turn_id
                FROM campaign_characters
                WHERE campaign_id = ? AND COALESCE(is_retired, 0) = 1
                """,
                (campaign_id,),
            ).fetchall()
        finally:
            conn_ret.close()
        retired_ids = {
            str(r["character_id"])
            for r in retired_rows
            if r["retired_at_turn_id"] is None or str(r["retired_at_turn_id"]) in valid_turn_ids
        }
        in_transit_ids = get_in_transit_character_ids(
            leaf_turn.world_snapshot.parties, leaf_turn.character_states
        )
        present_ids = [
            cid
            for cid, st in leaf_turn.character_states.items()
            if st.current_location_id == active_location_id
            and cid not in in_transit_ids
            and cid != active_pov_id
            and cid not in retired_ids
        ]
        char_ids: list[str] = []
        if leaf_turn.character_states:
            if campaign.character_id and campaign.character_id in leaf_turn.character_states:
                char_ids.append(campaign.character_id)
            for cid in leaf_turn.character_states.keys():
                if cid not in char_ids:
                    char_ids.append(cid)
        elif campaign.character_id:
            char_ids.append(campaign.character_id)
        for extra_cid in (campaign.persona_character_id, campaign.active_pov_actor_id):
            if extra_cid and extra_cid not in char_ids:
                char_ids.append(extra_cid)

        char_records: dict[str, CharacterRecord] = {}
        if char_ids:
            conn_ch = self._connect()
            try:
                rows_by_id: dict[str, Any] = {}
                mem_by_char: dict[str, str] = {}
                for batch in _chunked(char_ids):
                    ph = ",".join("?" for _ in batch)
                    for row in conn_ch.execute(
                        f"SELECT * FROM characters WHERE id IN ({ph})", batch
                    ).fetchall():
                        rows_by_id[str(row["id"])] = row
                    for mrow in conn_ch.execute(
                        f"SELECT character_id, memory_shards_json FROM campaign_character_memories WHERE campaign_id = ? AND character_id IN ({ph})",
                        [campaign_id, *batch],
                    ).fetchall():
                        mem_by_char[str(mrow["character_id"])] = mrow["memory_shards_json"]
                parsed_recs: list[CharacterRecord] = []
                for cid in char_ids:
                    row = rows_by_id.get(cid)
                    if row is None:
                        continue
                    row_keys = row.keys()
                    shards_json = (
                        mem_by_char[cid]
                        if cid in mem_by_char
                        else (row["memory_shards_json"] if "memory_shards_json" in row_keys else "[]")
                    )
                    parsed_shards: list[MemoryShard] = []
                    for idx, m in enumerate(json.loads(shards_json or "[]")):
                        shard = MemoryShard.model_validate(m)
                        if not shard.id:
                            shard.id = f"shard_{cid}_{idx}"
                        if self._is_shard_active_on_branch(shard, valid_turn_ids):
                            parsed_shards.append(shard)
                    rec = parse_character_row_record(row, parsed_shards)
                    rec.seed_update = None
                    parsed_recs.append(rec)
                for hydrated in self._hydrate_character_records_conn(conn_ch, parsed_recs):
                    char_records[hydrated.id] = hydrated
            finally:
                conn_ch.close()

        use_legacy_pts = (
            not active_pov_id
            or (campaign.persona_character_id and active_pov_id == campaign.persona_character_id)
        )
        persona_turn_state = (
            self.get_campaign_persona_turn_state(leaf_turn.id, campaign_id=campaign_id)
            if use_legacy_pts
            else None
        )
        if persona_turn_state is None:
            fallback_pov_id = active_pov_id or campaign.persona_character_id
            persona_state = (
                leaf_turn.character_states.get(fallback_pov_id)
                if fallback_pov_id
                else None
            )
            if persona_state is not None:
                from app.schemas.persona import PersonaItemInstance

                persona_turn_state = PersonaTurnStateSnapshot(
                    turn_id=leaf_turn.id,
                    equipped=[
                        PersonaItemInstance.model_validate(it.model_dump())
                        for it in persona_state.equipped
                    ],
                    inventory=[
                        PersonaItemInstance.model_validate(it.model_dump())
                        for it in persona_state.inventory
                    ],
                    physical_stance=persona_state.physical_stance,
                    physical_context=persona_state.physical_context,
                    player_bypass_blocked_links=list(persona_state.bypass_blocked_links),
                )
            else:
                persona_snap = campaign.persona_snapshot
                persona_turn_state = PersonaTurnStateSnapshot(
                    turn_id=leaf_turn.id,
                    equipped=list(persona_snap.equipped) if persona_snap is not None else [],
                    inventory=list(persona_snap.inventory) if persona_snap is not None else [],
                    physical_stance="unspecified",
                    physical_context="",
                )
        return present_ids, char_records, persona_turn_state

    def _build_active_branch_state_fields(
        self,
        campaign: CampaignRecord,
        branch_turns: list[TurnNodeRecord],
    ) -> dict[str, Any]:
        """Assemble branch-scoped live world, location, character, and chunk fields."""
        campaign_id = campaign.id
        valid_turn_ids = {t.id for t in branch_turns}
        leaf_turn = branch_turns[-1]
        gm_lore_unlocked = bool(campaign.world_settings.unlock_lore)

        world_filtered, active_loc, neighbors, visible_edges = (
            self._hydrate_branch_world_and_locations(campaign, valid_turn_ids, leaf_turn)
        )
        all_episodic_chunks = self.list_campaign_episodic_chunks(campaign_id)
        episodic_chunks = [c for c in all_episodic_chunks if c.leaf_turn_id in valid_turn_ids]
        present_ids, char_records, persona_turn_state = self._load_branch_characters_and_persona(
            campaign, leaf_turn, active_loc.id, valid_turn_ids
        )

        leaf_snap = leaf_turn.world_snapshot
        _, pov_disc, pov_active_loc_id = resolve_pov_discovered_state_for_turn(campaign, leaf_turn)
        pov_revealed_props = pov_disc.revealed_prop_ids
        world_filtered.locations = [
            loc.model_copy(
                update={
                    "props": resolve_effective_location_props(
                        loc,
                        leaf_snap,
                        include_hidden=gm_lore_unlocked,
                        preserve_hidden_flag=True,
                        revealed_prop_ids_override=pov_revealed_props,
                    )
                }
            )
            for loc in world_filtered.locations
        ]
        active_loc = active_loc.model_copy(
            update={
                "props": resolve_effective_location_props(
                    active_loc,
                    leaf_snap,
                    include_hidden=gm_lore_unlocked,
                    preserve_hidden_flag=True,
                    revealed_prop_ids_override=pov_revealed_props,
                )
            }
        )
        for nb in neighbors:
            nb.destination = nb.destination.model_copy(
                update={
                    "props": resolve_effective_location_props(
                        nb.destination,
                        leaf_snap,
                        include_hidden=gm_lore_unlocked,
                        preserve_hidden_flag=True,
                        revealed_prop_ids_override=pov_revealed_props,
                    )
                }
            )
        projected_world_snapshot = leaf_snap.model_copy(
            update={
                "active_location_id": pov_active_loc_id,
                "visited_location_ids": list(pov_disc.visited_location_ids),
                "visited_container_ids": list(pov_disc.visited_container_ids),
                "revealed_lore_ids": list(pov_disc.revealed_lore_ids),
                "revealed_edge_ids": list(pov_disc.revealed_edge_ids),
                "revealed_prop_ids": list(pov_disc.revealed_prop_ids),
                "met_character_ids": list(pov_disc.met_character_ids),
            }
        )

        pov_views_by_turn_id = load_active_pov_views(
            self._connect, campaign, branch_turns
        )

        return {
            "campaign": campaign,
            "current_world_snapshot": projected_world_snapshot,
            "current_character_state": leaf_turn.character_state,
            "current_persona_turn_state": persona_turn_state,
            "character_states": leaf_turn.character_states,
            "character_records": char_records,
            "present_character_ids": present_ids,
            "active_location": active_loc,
            "neighbor_locations": neighbors,
            "visible_locations": world_filtered.locations,
            "visible_edges": visible_edges,
            "containers": world_filtered.containers,
            "world_lore_nodes": world_filtered.lore_nodes,
            "episodic_chunks": episodic_chunks,
            "all_episodic_chunks": all_episodic_chunks,
            "chapters": self.list_campaign_chapters_for_branch(campaign_id, branch_turns),
            "pov_views_by_turn_id": pov_views_by_turn_id,
        }

    @staticmethod
    def _filter_turns_hidden_spawned_props(
        turns: list[TurnNodeRecord],
        leaf_snap: WorldStateSnapshot,
        *,
        gm_lore_unlocked: bool,
        pov_revealed_prop_ids: list[str] | None = None,
    ) -> None:
        if gm_lore_unlocked:
            return
        rev_props_set = set(
            pov_revealed_prop_ids
            if pov_revealed_prop_ids is not None
            else (leaf_snap.revealed_prop_ids or [])
        )
        seen_turns: set[int] = set()
        for t in turns:
            if id(t) in seen_turns:
                continue
            seen_turns.add(id(t))
            t_rev = (
                rev_props_set
                if pov_revealed_prop_ids is not None
                else (set(t.world_snapshot.revealed_prop_ids or []) | rev_props_set)
            )
            t.world_snapshot = t.world_snapshot.model_copy(
                update={
                    "spawned_props": [
                        sp
                        for sp in (t.world_snapshot.spawned_props or [])
                        if not sp.is_hidden or sp.id in t_rev
                    ]
                }
            )

    @staticmethod
    def _filter_turns_secret_movement_state(
        turns: list[TurnNodeRecord],
        edges: list[LocationEdge],
        revealed_ids: set[str],
        revealed_pairs: set[tuple[str, str]],
        *,
        gm_lore_unlocked: bool,
        non_secret_reachable_ids: set[str] | None = None,
        secret_location_names: list[str] | None = None,
    ) -> None:
        if gm_lore_unlocked:
            return
        seen_turns: set[int] = set()
        t_rev_ids = set(revealed_ids)
        for t in turns:
            if id(t) in seen_turns:
                continue
            seen_turns.add(id(t))
            if t.world_snapshot.parties:
                t.world_snapshot = t.world_snapshot.model_copy(
                    update={
                        "parties": [
                            p.model_copy(
                                update={
                                    "movement_plan": mask_movement_plan_for_player(
                                        p.movement_plan,
                                        edges=edges,
                                        revealed_edge_ids=t_rev_ids,
                                        revealed_edge_pairs=revealed_pairs,
                                        non_secret_reachable_ids=non_secret_reachable_ids,
                                    )
                                }
                            )
                            if p.movement_plan is not None
                            else p
                            for p in t.world_snapshot.parties
                        ]
                    }
                )
            if t.character_state is not None and t.character_state.movement_plan is not None:
                t.character_state = t.character_state.model_copy(
                    update={
                        "movement_plan": mask_movement_plan_for_player(
                            t.character_state.movement_plan,
                            edges=edges,
                            revealed_edge_ids=t_rev_ids,
                            revealed_edge_pairs=revealed_pairs,
                            non_secret_reachable_ids=non_secret_reachable_ids,
                        )
                    }
                )
            if t.character_states:
                masked_states: dict[str, CharacterStateSnapshot] = {}
                changed_cs = False
                for cid, st in t.character_states.items():
                    if st.movement_plan is not None:
                        changed_cs = True
                        masked_states[cid] = st.model_copy(
                            update={
                                "movement_plan": mask_movement_plan_for_player(
                                    st.movement_plan,
                                    edges=edges,
                                    revealed_edge_ids=t_rev_ids,
                                    revealed_edge_pairs=revealed_pairs,
                                    non_secret_reachable_ids=non_secret_reachable_ids,
                                )
                            }
                        )
                    else:
                        masked_states[cid] = st
                if changed_cs:
                    t.character_states = masked_states
            if t.post_turn and t.post_turn.party_event_delta and t.post_turn.party_event_delta.movement_events:
                masked_evs = mask_movement_events_for_player(
                    t.post_turn.party_event_delta.movement_events,
                    edges=edges,
                    revealed_edge_ids=t_rev_ids,
                    revealed_edge_pairs=revealed_pairs,
                    non_secret_reachable_ids=non_secret_reachable_ids,
                )
                t.post_turn = t.post_turn.model_copy(
                    update={
                        "party_event_delta": t.post_turn.party_event_delta.model_copy(
                            update={"movement_events": masked_evs}
                        )
                    }
                )
            if (
                t.post_turn
                and t.post_turn.fast_travel is not None
                and t.post_turn.fast_travel.missed_appointment_notes
                and secret_location_names
            ):
                masked_notes = []
                for note in t.post_turn.fast_travel.missed_appointment_notes:
                    clean_note = note
                    for s_name in secret_location_names:
                        if s_name and s_name in clean_note:
                            clean_note = clean_note.replace(s_name, "a private venue")
                    masked_notes.append(clean_note)
                if masked_notes != t.post_turn.fast_travel.missed_appointment_notes:
                    t.post_turn = t.post_turn.model_copy(
                        update={
                            "fast_travel": t.post_turn.fast_travel.model_copy(
                                update={"missed_appointment_notes": masked_notes}
                            )
                        }
                    )

    def _mask_secret_movement_for_branch(
        self,
        campaign: CampaignRecord,
        branch_turns: list[TurnNodeRecord],
        turns_to_mask: list[TurnNodeRecord],
        *,
        valid_turn_ids: set[str] | None = None,
    ) -> None:
        if campaign.world_settings.unlock_lore or not branch_turns:
            return
        leaf_turn = branch_turns[-1]
        _, pov_disc, pov_active_loc_id = resolve_pov_discovered_state_for_turn(campaign, leaf_turn)
        eff_valid_turn_ids = valid_turn_ids if valid_turn_ids is not None else {t.id for t in branch_turns}
        world = self.get_world(
            campaign.world_id,
            valid_turn_ids=eff_valid_turn_ids,
            campaign_id=campaign.id,
        )
        revealed_ids, revealed_pairs = self._resolve_revealed_edge_state(
            campaign.world_id,
            pov_disc.revealed_edge_ids,
        )
        start_loc_id = next(
            (loc.id for loc in world.locations if loc.is_starting_location),
            world.locations[0].id if world.locations else pov_active_loc_id,
        )
        non_secret_reachable_ids = compute_non_secret_reachable_location_ids(
            world.locations,
            world.edges,
            start_location_id=start_loc_id,
            revealed_edge_ids=revealed_ids,
            revealed_edge_pairs=revealed_pairs,
            visited_location_ids=pov_disc.visited_location_ids,
            current_location_id=pov_active_loc_id,
        )
        secret_loc_names = sorted(
            {
                loc.name
                for loc in world.locations
                if loc.id not in non_secret_reachable_ids and loc.name
            },
            key=len,
            reverse=True,
        )
        self._filter_turns_secret_movement_state(
            turns_to_mask,
            world.edges,
            revealed_ids,
            revealed_pairs,
            gm_lore_unlocked=False,
            non_secret_reachable_ids=non_secret_reachable_ids,
            secret_location_names=secret_loc_names,
        )

    def mask_turn_node_for_player(
        self,
        campaign: CampaignRecord,
        turn: TurnNodeRecord,
        *,
        branch_turns: list[TurnNodeRecord] | None = None,
    ) -> TurnNodeRecord:
        """Return a Player-Mode masked copy of a single TurnNodeRecord without mutating the input."""
        if campaign.world_settings.unlock_lore:
            return turn
        eff_branch = branch_turns or (
            self.get_branch_turn_chain(campaign.active_leaf_turn_id)
            if campaign.active_leaf_turn_id
            else [turn]
        )
        leaf_snap = eff_branch[-1].world_snapshot if eff_branch else turn.world_snapshot
        _, pov_disc, _ = resolve_pov_discovered_state_for_turn(campaign, eff_branch[-1] if eff_branch else turn)
        masked_copy = turn.model_copy(deep=True)
        self._filter_turns_hidden_spawned_props(
            [masked_copy],
            leaf_snap,
            gm_lore_unlocked=False,
            pov_revealed_prop_ids=pov_disc.revealed_prop_ids,
        )
        self._mask_secret_movement_for_branch(
            campaign,
            eff_branch,
            [masked_copy],
        )
        return masked_copy

    def get_campaign_state_bundle(
        self,
        campaign_id: str,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Assemble the full live state bundle for the active branch."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise RuntimeError(f"Campaign '{campaign_id}' has no root turn")

        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        all_turns = self.list_campaign_turn_nodes(campaign_id)
        self._filter_deleted_turn_media([*branch_turns, *all_turns])
        leaf_turn = branch_turns[-1]
        _, pov_disc, _ = resolve_pov_discovered_state_for_turn(campaign, leaf_turn)
        self._filter_turns_hidden_spawned_props(
            [*branch_turns, *all_turns],
            leaf_turn.world_snapshot,
            gm_lore_unlocked=bool(campaign.world_settings.unlock_lore),
            pov_revealed_prop_ids=pov_disc.revealed_prop_ids,
        )
        self._mask_secret_movement_for_branch(
            campaign,
            branch_turns,
            [*branch_turns, *all_turns],
        )
        fields = self._build_active_branch_state_fields(campaign, branch_turns)
        if len(all_turns) > len(branch_turns):
            fields["pov_views_by_turn_id"] = load_active_pov_views(
                self._connect, campaign, all_turns
            )
        return CampaignStateBundle(
            active_branch_turns=branch_turns,
            all_turn_nodes=all_turns,
            **fields,
        )

    def get_turn_pov_views(
        self,
        campaign_id: str,
        viewer_actor_id: str | None = None,
        *,
        turn_ids: Sequence[str] | None = None,
        owner_id: str | None = None,
    ) -> dict[str, TurnPovViewRecord]:
        """Return cached TurnPovViewRecords keyed by turn_id for a campaign and viewer."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        eff_viewer = (
            viewer_actor_id or campaign.active_pov_actor_id or campaign.persona_character_id or ""
        ).strip()
        if not eff_viewer:
            return {}
        conn = self._connect()
        try:
            return get_turn_pov_views_conn(
                conn,
                campaign_id=campaign_id,
                viewer_actor_id=eff_viewer,
                turn_ids=turn_ids,
            )
        finally:
            conn.close()

    def upsert_turn_pov_view(
        self,
        campaign_id: str,
        *,
        turn_id: str,
        viewer_actor_id: str,
        witness_mode: TurnWitnessMode,
        source_hash: str,
        pov_prose: str | None = None,
        pov_action_summary: str | None = None,
        prompt_version: int = POV_REWRITE_PROMPT_VERSION,
        model_name: str | None = None,
    ) -> TurnPovViewRecord:
        """Persist a single turn_pov_views row atomically for partial-failure resumability."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            record = upsert_turn_pov_view_conn(
                conn,
                campaign_id=campaign_id,
                turn_id=turn_id,
                viewer_actor_id=viewer_actor_id,
                witness_mode=witness_mode,
                source_hash=source_hash,
                pov_prose=pov_prose,
                pov_action_summary=pov_action_summary,
                prompt_version=prompt_version,
                model_name=model_name,
            )
            conn.commit()
            return record
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def list_uncached_pov_replay_turns(
        self,
        campaign_id: str,
        *,
        viewer_actor_id: str | None = None,
        scope: PovReplayScope = "recent_window",
        recent_limit: int = 20,
        before_turn_id: str | None = None,
        owner_id: str | None = None,
    ) -> list[TurnNodeRecord]:
        """Return chronological un-cached witnessed turns on the active branch for POV replay."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            return []
        eff_viewer = (
            viewer_actor_id or campaign.active_pov_actor_id or campaign.persona_character_id or ""
        ).strip()
        if not eff_viewer:
            return []
        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        conn = self._connect()
        try:
            existing = get_turn_pov_views_for_turns_conn(
                conn, eff_viewer, [t.id for t in branch_turns]
            )
        finally:
            conn.close()
        return select_uncached_pov_replay_turns(
            branch_turns,
            existing,
            eff_viewer,
            scope=scope,
            recent_limit=recent_limit,
            before_turn_id=before_turn_id,
            persona_character_id=campaign.persona_character_id,
        )

    def get_campaign_turn_delta(
        self,
        campaign_id: str,
        owner_id: str | None = None,
    ) -> CampaignTurnDelta:
        """Assemble the slim O(1) incremental post-turn state delta without O(N) turn arrays."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise RuntimeError(f"Campaign '{campaign_id}' has no root turn")

        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        leaf_turn = branch_turns[-1]
        _, pov_disc, _ = resolve_pov_discovered_state_for_turn(campaign, leaf_turn)
        self._filter_deleted_turn_media([leaf_turn])
        self._filter_turns_hidden_spawned_props(
            [leaf_turn],
            leaf_turn.world_snapshot,
            gm_lore_unlocked=bool(campaign.world_settings.unlock_lore),
            pov_revealed_prop_ids=pov_disc.revealed_prop_ids,
        )
        self._mask_secret_movement_for_branch(
            campaign,
            branch_turns,
            [leaf_turn],
        )
        fields = self._build_active_branch_state_fields(campaign, branch_turns)
        return CampaignTurnDelta(
            turn=leaf_turn,
            **fields,
        )

    def _filter_deleted_turn_media(self, turns: list[TurnNodeRecord]) -> None:
        """Strip first_visit_media items whose media_assets row or file no longer exists, and hydrate linked videos."""
        referenced_ids: set[str] = set()
        for t in turns:
            if t.post_turn and t.post_turn.first_visit_media:
                for item in t.post_turn.first_visit_media:
                    if item.media_id:
                        referenced_ids.add(item.media_id)
        if not referenced_ids:
            return

        placeholders = ",".join("?" for _ in referenced_ids)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT * FROM media_assets WHERE id IN ({placeholders})",
                list(referenced_ids),
            ).fetchall()
            valid_assets = {
                str(r["id"]): dict(r)
                for r in rows
                if self._asset_file_exists(r)
            }
            videos_by_parent = self.get_linked_videos_map(conn, list(valid_assets.keys()))
        finally:
            conn.close()

        seen_turns: set[int] = set()
        for t in turns:
            if id(t) in seen_turns:
                continue
            seen_turns.add(id(t))
            if t.post_turn and t.post_turn.first_visit_media:
                updated_items = []
                for item in t.post_turn.first_visit_media:
                    asset = valid_assets.get(item.media_id)
                    if asset is None:
                        continue
                    vid = videos_by_parent.get(item.media_id)
                    updated_items.append(
                        item.model_copy(
                            update={
                                "image_url": self.build_public_or_asset_url(asset),
                                "video_url": f"/api/media/assets/{vid['id']}" if vid else None,
                                "video_mime_type": vid["mime_type"] if vid else None,
                            }
                        )
                    )
                t.post_turn.first_visit_media = updated_items
