"""Spoiler-gated GM spatial access lookup, proposal staging, and player masking."""

from __future__ import annotations

import uuid
from typing import Any

from app.db.repository import CantinaRepository, utc_now_iso
from app.engine.gm_talk import _BranchVisibility, is_party_visible_to_gm
from app.engine.gm_tools.movement_queries import _load_unmasked_world_and_leaf
from app.engine.spatial_access import (
    collect_item_unlock_overrides,
    resolve_actor_edge_access,
    resolve_effective_edge_blocked,
)
from app.schemas.actor_identity import is_controlled_actor
from app.schemas.character import ItemInstance
from app.schemas.gm import GmSourceRef
from app.schemas.gm_spatial_access import (
    GmSpatialAccessChangeItem,
    GmSpatialAccessChangeKind,
    GmSpatialAccessProposal,
    GmSpatialAccessProposalDraft,
)
from app.schemas.party import MovementLinkOverride, USER_PARTY_MEMBER_ID
from app.schemas.persona import PersonaItemInstance
from app.schemas.spatial_links import directed_edge_key
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import LocationEdge, LocationNode, is_edge_revealed, resolve_revealed_edge_pairs

_VALID_ACCESS_KINDS: tuple[GmSpatialAccessChangeKind, ...] = (
    "world_unblocked",
    "world_relocked",
    "world_lock_reset",
    "actor_access_granted",
    "actor_access_revoked",
    "bind_item_key",
    "unbind_item_key",
)


def _visible_edge_set(
    edges: list[LocationEdge],
    *,
    unlock_lore: bool,
    revealed_ids: set[str],
    revealed_pairs: set[tuple[str, str]],
    reachable_ids: set[str],
) -> list[LocationEdge]:
    if unlock_lore:
        return list(edges)
    return [
        e
        for e in edges
        if (
            (not e.is_secret or is_edge_revealed(e.id, e.from_location_id, e.to_location_id, revealed_ids, revealed_pairs))
            and e.from_location_id in reachable_ids
            and e.to_location_id in reachable_ids
        )
    ]


def _visible_character_ids(bundle: CampaignStateBundle, vis: _BranchVisibility) -> set[str]:
    if vis.unlock_lore:
        return set(bundle.character_records.keys())
    return set(vis.visible_character_ids)


def _edge_is_secret_hidden(
    edges: list[LocationEdge],
    *,
    from_location_id: str,
    to_location_id: str,
    bidirectional: bool,
    revealed_ids: set[str],
    revealed_pairs: set[tuple[str, str]],
    reachable_ids: set[str],
) -> bool:
    if from_location_id not in reachable_ids or to_location_id not in reachable_ids:
        return True
    fwd = [e for e in edges if e.from_location_id == from_location_id and e.to_location_id == to_location_id]
    rev = (
        [e for e in edges if e.from_location_id == to_location_id and e.to_location_id == from_location_id]
        if bidirectional
        else []
    )
    for e in (*fwd, *rev):
        if e.is_secret and not is_edge_revealed(e.id, e.from_location_id, e.to_location_id, revealed_ids, revealed_pairs):
            return True
    return False


def mask_gm_spatial_access_proposals_for_player(
    proposals: list[GmSpatialAccessProposal],
    *,
    unlock_lore: bool,
    edges: list[LocationEdge],
    revealed_edge_ids: set[str],
    revealed_edge_pairs: set[tuple[str, str]],
    non_secret_reachable_ids: set[str],
    visible_char_ids: set[str],
    persona_character_id: str | None = None,
    pov_actor_id: str | None = None,
) -> list[GmSpatialAccessProposal]:
    """Redact spatial access proposals touching unrevealed secret links or hidden NPCs in Player Mode."""
    if unlock_lore or not proposals:
        return list(proposals)
    eff_ctrl_persona = (
        persona_character_id
        if (not pov_actor_id or pov_actor_id == persona_character_id)
        else None
    )
    masked: list[GmSpatialAccessProposal] = []
    for prop in proposals:
        touches_secret = False
        for ch in prop.draft.changes:
            if (
                ch.actor_id
                and not is_controlled_actor(ch.actor_id, eff_ctrl_persona, pov_actor_id)
                and ch.actor_id not in visible_char_ids
            ):
                touches_secret = True
                break
            if _edge_is_secret_hidden(
                edges,
                from_location_id=ch.from_location_id,
                to_location_id=ch.to_location_id,
                bidirectional=ch.bidirectional,
                revealed_ids=revealed_edge_ids,
                revealed_pairs=revealed_edge_pairs,
                reachable_ids=non_secret_reachable_ids,
            ):
                touches_secret = True
                break
        if not touches_secret and not prop.masked_secret:
            masked.append(prop)
            continue
        redacted_draft = GmSpatialAccessProposalDraft(
            summary="Hidden spatial access update (enable GM Mode to view)",
            rationale="",
            changes=[],
            source_turns=[],
        )
        masked.append(prop.model_copy(update={"draft": redacted_draft, "masked_secret": True}))
    return masked


def _actor_items_and_bypass(
    bundle: CampaignStateBundle,
    *,
    actor_id: str,
    raw_states: dict[str, Any],
) -> tuple[str, list[ItemInstance | PersonaItemInstance], list[MovementLinkOverride]]:
    persona_char_id = getattr(bundle.campaign, "persona_character_id", None)
    active_pov_id = getattr(bundle.campaign, "active_pov_actor_id", None)
    is_persona_pov = not active_pov_id or (
        persona_char_id is not None and active_pov_id == persona_char_id
    )
    if actor_id == USER_PARTY_MEMBER_ID or (is_persona_pov and persona_char_id and actor_id == persona_char_id):
        pts = bundle.current_persona_turn_state
        p_rec = bundle.campaign.persona_snapshot
        st_p = raw_states.get(actor_id)
        name = p_rec.name if p_rec else "Player"
        eq = list(st_p.equipped if st_p else (pts.equipped if pts else (p_rec.equipped if p_rec else [])))
        inv = list(st_p.inventory if st_p else (pts.inventory if pts else (p_rec.inventory if p_rec else [])))
        bypass = list(
            (st_p.bypass_blocked_links if (st_p and st_p.bypass_blocked_links) else None)
            or (pts.player_bypass_blocked_links if pts else [])
        )
        return name, [*eq, *inv], bypass

    c_rec = bundle.character_records.get(actor_id)
    st = raw_states.get(actor_id)
    name = c_rec.name if c_rec else actor_id
    eq_c = list(st.equipped if st else (c_rec.equipped if c_rec else []))
    inv_c = list(st.inventory if st else (c_rec.inventory if c_rec else []))
    bypass_c = list(
        st.bypass_blocked_links
        if (st and st.bypass_blocked_links)
        else (st.movement_plan.bypass_blocked_links if (st and st.movement_plan) else [])
    )
    return name, [*eq_c, *inv_c], bypass_c


def _resolve_location_ref(
    token: Any,
    *,
    visible_locs: dict[str, LocationNode],
) -> LocationNode | None:
    raw = str(token or "").strip()
    if not raw:
        return None
    if raw in visible_locs:
        return visible_locs[raw]
    low = raw.casefold()
    for loc in visible_locs.values():
        if loc.id.casefold() == low:
            return loc
    exact = [loc for loc in visible_locs.values() if loc.name.strip().casefold() == low]
    return exact[0] if len(exact) == 1 else None


def _resolve_actor_ref(
    token: Any,
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    visible_char_ids: set[str],
) -> tuple[str | None, str | None, str | None]:
    raw = str(token or "").strip()
    if not raw:
        return None, None, "Actor ID or name is required."
    low = raw.casefold()
    persona_char_id = getattr(bundle.campaign, "persona_character_id", None)
    eff_pov_id = vis.pov_actor_id or persona_char_id
    pov_rec = bundle.character_records.get(eff_pov_id) if eff_pov_id else None
    p_name = (
        pov_rec.name
        if (not vis.is_persona_pov and pov_rec is not None)
        else (
            bundle.campaign.persona_snapshot.name
            if bundle.campaign.persona_snapshot
            else (pov_rec.name if pov_rec is not None else "Player")
        )
    )
    if low in (USER_PARTY_MEMBER_ID, "player", "persona", "user", p_name.strip().casefold()) or (
        eff_pov_id and low == eff_pov_id.casefold()
    ):
        return (eff_pov_id or USER_PARTY_MEMBER_ID), p_name, None
    for cid in visible_char_ids:
        rec = bundle.character_records.get(cid)
        if rec and (cid == raw or cid.casefold() == low):
            return cid, rec.name, None
    name_hits = [
        (cid, bundle.character_records[cid].name)
        for cid in visible_char_ids
        if cid in bundle.character_records and bundle.character_records[cid].name.strip().casefold() == low
    ]
    if len(name_hits) == 1:
        return name_hits[0][0], name_hits[0][1], None
    if len(name_hits) > 1:
        return None, None, f"Ambiguous character name '{raw}'; pass the exact character ID."
    _ = vis
    return None, None, f"Character '{raw}' not found or hidden in Player Mode."


def _tool_get_spatial_access(
    repo: CantinaRepository,
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    args: dict[str, Any],
) -> tuple[dict[str, Any], list[GmSourceRef], None]:
    """Read-only lookup of effective edge locks, branch overrides, clearances, and item keys."""
    full_locs, edges, _active_loc_id, raw_snap, raw_states, reachable_ids = _load_unmasked_world_and_leaf(
        repo, bundle=bundle, vis=vis
    )
    visible_locs = {l.id: l for l in full_locs if vis.unlock_lore or l.id in reachable_ids}
    rev_ids: set[str] = (
        {str(x) for x in (raw_snap.revealed_edge_ids or ()) if x}
        if vis.unlock_lore
        else set(vis.revealed_edge_ids)
    )
    rev_pairs = resolve_revealed_edge_pairs(edges, rev_ids)
    visible_edges = _visible_edge_set(
        edges,
        unlock_lore=vis.unlock_lore,
        revealed_ids=rev_ids,
        revealed_pairs=rev_pairs,
        reachable_ids=reachable_ids,
    )
    visible_cids = _visible_character_ids(bundle, vis)
    overrides = dict(raw_snap.edge_block_overrides or {})

    loc_filter = str(args.get("location_query") or args.get("location_id_or_name") or "").strip().casefold()
    edge_filter = str(args.get("edge_id") or "").strip()
    actor_filter = str(args.get("actor_query") or args.get("actor_id_or_name") or "").strip()

    player_actor_key = vis.pov_actor_id or getattr(bundle.campaign, "persona_character_id", None) or USER_PARTY_MEMBER_ID
    eff_ctrl_persona = vis.persona_character_id if vis.is_persona_pov else None
    target_actor_ids: list[str] = [
        player_actor_key,
        *[cid for cid in sorted(visible_cids) if cid != player_actor_key],
    ]
    sources: list[GmSourceRef] = []
    if actor_filter:
        aid, aname, err = _resolve_actor_ref(
            actor_filter, bundle=bundle, vis=vis, visible_char_ids=visible_cids
        )
        if err or aid is None:
            return {"error": err or f"Actor '{actor_filter}' not found."}, sources, None
        target_actor_ids = [aid]
        if not is_controlled_actor(aid, eff_ctrl_persona, vis.pov_actor_id) and aname:
            sources.append(GmSourceRef(kind="character", id=aid, label=aname))

    actor_profiles: list[tuple[str, str, list[ItemInstance | PersonaItemInstance], list[MovementLinkOverride], list[MovementLinkOverride]]] = []
    for aid in target_actor_ids:
        aname, items, bypass = _actor_items_and_bypass(bundle, actor_id=aid, raw_states=raw_states)
        item_ovs = collect_item_unlock_overrides(items)
        actor_profiles.append((aid, aname, items, bypass, item_ovs))

    edge_payloads: list[dict[str, Any]] = []
    for edge in visible_edges:
        if edge_filter and edge.id != edge_filter:
            continue
        src_loc = visible_locs.get(edge.from_location_id)
        dst_loc = visible_locs.get(edge.to_location_id)
        if loc_filter:
            src_hit = edge.from_location_id.casefold() == loc_filter or (src_loc is not None and loc_filter in src_loc.name.casefold())
            dst_hit = edge.to_location_id.casefold() == loc_filter or (dst_loc is not None and loc_filter in dst_loc.name.casefold())
            if not src_hit and not dst_hit:
                continue
        dkey = directed_edge_key(edge.from_location_id, edge.to_location_id)
        eff_blocked = resolve_effective_edge_blocked(
            edge.from_location_id,
            edge.to_location_id,
            bool(edge.is_blocked),
            overrides,
        )
        has_override = dkey in overrides
        actor_access: list[dict[str, Any]] = []
        for aid, aname, items, bypass, _item_ovs in actor_profiles:
            res = resolve_actor_edge_access(
                edge.from_location_id,
                edge.to_location_id,
                base_is_blocked=bool(edge.is_blocked),
                edge_block_overrides=overrides,
                actor_items=items,
                actor_bypass_links=bypass,
            )
            if actor_filter or res.status != ("blocked" if eff_blocked else "open"):
                actor_access.append(
                    {
                        "actor_id": aid,
                        "actor_name": aname,
                        "status": res.status,
                        "grant_source": res.grant_source,
                        "via_item_name": res.via_item_name,
                    }
                )
        edge_payloads.append(
            {
                "edge_id": edge.id,
                "from_location_id": edge.from_location_id,
                "from_location_name": src_loc.name if src_loc else edge.from_location_id,
                "to_location_id": edge.to_location_id,
                "to_location_name": dst_loc.name if dst_loc else edge.to_location_id,
                "base_is_blocked": bool(edge.is_blocked),
                "branch_override": overrides.get(dkey),
                "has_branch_override": has_override,
                "effective_is_blocked": eff_blocked,
                "obstacles": list(edge.obstacles),
                "actor_access": actor_access,
            }
        )
        if len(edge_payloads) >= 40:
            break

    held_keys_by_actor: list[dict[str, Any]] = []
    for aid, aname, items, bypass, _ in actor_profiles:
        key_items = [
            {
                "item_id": it.id,
                "item_name": it.name,
                "unlocks_links": [ov.model_dump() for ov in (getattr(it, "unlocks_links", None) or [])],
            }
            for it in items
            if getattr(it, "unlocks_links", None)
        ]
        if actor_filter or bypass or key_items:
            held_keys_by_actor.append(
                {
                    "actor_id": aid,
                    "actor_name": aname,
                    "standing_clearances": [ov.model_dump() for ov in bypass],
                    "key_items": key_items,
                }
            )

    _ = is_party_visible_to_gm
    return (
        {
            "unlock_lore_enabled": vis.unlock_lore,
            "branch_override_count": len(overrides),
            "edges": edge_payloads,
            "actors": held_keys_by_actor,
        },
        sources,
        None,
    )


def _parse_single_proposed_access_change(
    idx: int,
    raw_ch: dict[str, Any],
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    visible_locs: dict[str, LocationNode],
    visible_cids: set[str],
    edges: list[LocationEdge],
    edge_lookup: dict[tuple[str, str], LocationEdge],
    rev_ids: set[str],
    rev_pairs: set[tuple[str, str]],
    reachable_ids: set[str],
    raw_states: dict[str, Any],
    sources: list[GmSourceRef],
) -> tuple[GmSpatialAccessChangeItem | None, dict[str, Any] | None]:
    kind = str(raw_ch.get("kind") or "").strip()
    if kind not in _VALID_ACCESS_KINDS:
        return None, {"status": "validation_error", "error": f"Unsupported change kind '{kind}'."}
    from_loc = _resolve_location_ref(
        raw_ch.get("from_location_id") or raw_ch.get("from_location"), visible_locs=visible_locs
    )
    to_loc = _resolve_location_ref(
        raw_ch.get("to_location_id") or raw_ch.get("to_location"), visible_locs=visible_locs
    )
    if from_loc is None or to_loc is None:
        return None, {
            "status": "validation_error",
            "error": "Both from_location_id and to_location_id must reference visible active-branch locations.",
        }
    bidirectional = bool(raw_ch.get("bidirectional", True))
    if (from_loc.id, to_loc.id) not in edge_lookup and (
        not bidirectional or (to_loc.id, from_loc.id) not in edge_lookup
    ):
        return None, {
            "status": "validation_error",
            "error": f"No active map link connects '{from_loc.name}' and '{to_loc.name}'.",
        }
    if not vis.unlock_lore and _edge_is_secret_hidden(
        edges,
        from_location_id=from_loc.id,
        to_location_id=to_loc.id,
        bidirectional=bidirectional,
        revealed_ids=rev_ids,
        revealed_pairs=rev_pairs,
        reachable_ids=reachable_ids,
    ):
        return None, {
            "status": "forbidden",
            "error": "Secret or unrevealed passages cannot be targeted while GM Mode (Unlock Lore) is disabled.",
        }

    actor_id: str | None = None
    actor_name: str | None = None
    item_id: str | None = None
    item_name: str | None = None
    if kind in ("actor_access_granted", "actor_access_revoked", "bind_item_key", "unbind_item_key"):
        aid, aname, a_err = _resolve_actor_ref(
            raw_ch.get("actor_id") or raw_ch.get("actor"),
            bundle=bundle,
            vis=vis,
            visible_char_ids=visible_cids,
        )
        if a_err or aid is None:
            return None, {"status": "validation_error", "error": a_err or "Valid actor_id is required."}
        actor_id, actor_name = aid, aname
        if not is_controlled_actor(aid, vis.persona_character_id, vis.pov_actor_id) and aname:
            sources.append(GmSourceRef(kind="character", id=aid, label=aname))
        if kind in ("bind_item_key", "unbind_item_key"):
            _, actor_items, _ = _actor_items_and_bypass(bundle, actor_id=aid, raw_states=raw_states)
            raw_item_tok = str(raw_ch.get("item_id") or raw_ch.get("item_name") or "").strip()
            if not raw_item_tok:
                return None, {"status": "validation_error", "error": f"item_id or item_name is required for {kind}."}
            matched_it = next((it for it in actor_items if it.id == raw_item_tok), None)
            if matched_it is None:
                name_hits = [it for it in actor_items if it.name.strip().casefold() == raw_item_tok.casefold()]
                if len(name_hits) == 1:
                    matched_it = name_hits[0]
                elif len(name_hits) > 1:
                    return None, {"status": "validation_error", "error": f"Multiple items named '{raw_item_tok}'; pass item_id."}
            if matched_it is None:
                return None, {"status": "validation_error", "error": f"Item '{raw_item_tok}' not found on '{actor_name}'."}
            item_id = matched_it.id
            item_name = matched_it.name

    sources.append(GmSourceRef(kind="location", id=from_loc.id, label=from_loc.name))
    sources.append(GmSourceRef(kind="location", id=to_loc.id, label=to_loc.name))
    return (
        GmSpatialAccessChangeItem(
            id=f"sachg_{idx}_{uuid.uuid4().hex[:8]}",
            kind=kind,  # type: ignore[arg-type]
            from_location_id=from_loc.id,
            to_location_id=to_loc.id,
            from_location_name=from_loc.name,
            to_location_name=to_loc.name,
            bidirectional=bidirectional,
            actor_id=actor_id,
            actor_name=actor_name,
            item_id=item_id,
            item_name=item_name,
            include=True,
        ),
        None,
    )


def _tool_propose_spatial_access_change(
    repo: CantinaRepository,
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    args: dict[str, Any],
    emitted_proposals: list[Any],
) -> tuple[dict[str, Any], list[GmSourceRef], GmSpatialAccessProposal | None]:
    """Validate and stage one non-mutating spatial access/lock confirmation card."""
    if any(isinstance(p, GmSpatialAccessProposal) for p in emitted_proposals):
        return (
            {
                "status": "duplicate_skipped",
                "note": "A spatial access proposal card has already been staged in this turn.",
            },
            [],
            None,
        )

    summary = " ".join(str(args.get("summary") or "").split())[:200]
    rationale = " ".join(str(args.get("rationale") or "").split())[:600]
    raw_changes = args.get("changes")
    raw_source_turns = args.get("source_turns")
    source_turns: list[int] = []
    if isinstance(raw_source_turns, list):
        for st in raw_source_turns[:12]:
            try:
                tnum = int(st)
            except (TypeError, ValueError):
                continue
            if tnum >= 0 and tnum not in source_turns:
                source_turns.append(tnum)

    if not summary:
        return {"status": "validation_error", "error": "summary is required."}, [], None
    if not isinstance(raw_changes, list) or not raw_changes:
        return {"status": "validation_error", "error": "At least one change entry is required."}, [], None

    full_locs, edges, _active_loc_id, raw_snap, raw_states, reachable_ids = _load_unmasked_world_and_leaf(
        repo, bundle=bundle, vis=vis
    )
    visible_locs = {l.id: l for l in full_locs if vis.unlock_lore or l.id in reachable_ids}
    visible_cids = _visible_character_ids(bundle, vis)
    rev_ids: set[str] = (
        {str(x) for x in (raw_snap.revealed_edge_ids or ()) if x}
        if vis.unlock_lore
        else set(vis.revealed_edge_ids)
    )
    rev_pairs = resolve_revealed_edge_pairs(edges, rev_ids)
    edge_lookup = {(e.from_location_id, e.to_location_id): e for e in edges}

    sources: list[GmSourceRef] = []
    parsed_changes: list[GmSpatialAccessChangeItem] = []
    for idx, raw_ch in enumerate(raw_changes[:12]):
        if not isinstance(raw_ch, dict):
            continue
        item, err = _parse_single_proposed_access_change(
            idx,
            raw_ch,
            bundle=bundle,
            vis=vis,
            visible_locs=visible_locs,
            visible_cids=visible_cids,
            edges=edges,
            edge_lookup=edge_lookup,
            rev_ids=rev_ids,
            rev_pairs=rev_pairs,
            reachable_ids=reachable_ids,
            raw_states=raw_states,
            sources=sources,
        )
        if err is not None:
            return err, sources, None
        if item is not None:
            parsed_changes.append(item)

    if not parsed_changes:
        return {"status": "validation_error", "error": "No valid spatial access changes supplied."}, sources, None

    prop = GmSpatialAccessProposal(
        id=f"saprop_{uuid.uuid4().hex[:12]}",
        status="pending",
        draft=GmSpatialAccessProposalDraft(
            summary=summary,
            rationale=rationale,
            changes=parsed_changes,
            source_turns=source_turns,
        ),
        masked_secret=False,
        created_at=utc_now_iso(),
    )
    return (
        {
            "status": "proposal_ready",
            "proposal_id": prop.id,
            "summary": prop.draft.summary,
            "change_count": len(parsed_changes),
            "note": (
                "Editable spatial access confirmation card is ready for the player. "
                "No lock or key state has changed until they confirm in GM Mode."
            ),
        },
        sources,
        prop,
    )
