"""Campaign GM Talk NPC creation proposal tool handler and Player-Mode masking."""

from __future__ import annotations

from typing import Any
import uuid

from app.db.repos.base import utc_now_iso
from app.engine.gm_talk import _BranchVisibility
from app.engine.gm_tools.definitions import MAX_GM_PROPOSALS_PER_TURN, _facade_attr
from app.engine.npc_draft_hydration import normalize_compact_npc_fields
from app.schemas.character import sanitize_character_markup
from app.schemas.gm import (
    GmCharacterProposal,
    GmCharacterProposalDraft,
    GmSourceRef,
)
from app.schemas.turn import CampaignStateBundle

DUPLICATE_NPC_WARNING_MSG = (
    "A character with a matching name or alias already exists in this campaign's cast. "
    "You can rename this NPC or confirm anyway."
)


def check_campaign_duplicate_npc_warning(
    bundle: CampaignStateBundle,
    *,
    name: str,
    address_aliases: list[str] | tuple[str, ...] = (),
) -> str | None:
    """Return a non-spoiler warning if proposed name/aliases collide with any enrolled branch cast."""
    candidate_keys = {name.strip().casefold()}
    for alias in address_aliases:
        clean_a = str(alias or "").strip().casefold()
        if clean_a:
            candidate_keys.add(clean_a)
    candidate_keys.discard("")
    if not candidate_keys:
        return None

    leaf_turn = bundle.active_branch_turns[-1] if bundle.active_branch_turns else None
    enrolled_ids = set(leaf_turn.character_states.keys()) if leaf_turn else set(bundle.character_records.keys())
    for cid in enrolled_ids:
        char = bundle.character_records.get(cid)
        if char is None or char.pending_deletion:
            continue
        existing_keys = {char.name.strip().casefold()}
        for a in char.address_aliases or ():
            ca = str(a or "").strip().casefold()
            if ca:
                existing_keys.add(ca)
        if candidate_keys & existing_keys:
            return DUPLICATE_NPC_WARNING_MSG
    return None


def _resolve_proposal_location(
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    raw_location: str | None,
) -> tuple[str | None, str, str | None]:
    """Resolve location query against active branch locations, enforcing Player Mode reachability."""
    q = (raw_location or "").strip()
    if not q:
        active = bundle.active_location
        return active.id, active.name, None

    permitted_locs = [
        loc
        for loc in vis.loc_by_id.values()
        if vis.unlock_lore or loc.id in vis.non_secret_reachable_ids
    ]
    matched = next((loc for loc in permitted_locs if loc.id == q), None)
    if matched is None:
        q_cf = q.casefold()
        matched = next((loc for loc in permitted_locs if loc.name.strip().casefold() == q_cf), None)
    if matched is None:
        q_cf = q.casefold()
        matched = next((loc for loc in permitted_locs if q_cf in loc.name.casefold()), None)
    if matched is not None:
        return matched.id, matched.name, None

    # Distinguish hidden secret location vs unknown
    if not vis.unlock_lore:
        hidden_match = next(
            (
                loc
                for loc in vis.loc_by_id.values()
                if loc.id == q or loc.name.strip().casefold() == q.casefold()
            ),
            None,
        )
        if hidden_match is not None:
            return (
                None,
                "",
                "That location is hidden or unreachable in Player Mode. Choose a reachable location or enable GM Mode.",
            )
    return None, "", f"Location '{q}' was not found on the active campaign map."


def mask_gm_character_proposals_for_player(
    proposals: list[GmCharacterProposal],
    *,
    unlock_lore: bool,
    non_secret_reachable_ids: set[str],
) -> list[GmCharacterProposal]:
    """Redact secret placement location details from NPC proposals when GM Mode is OFF."""
    if unlock_lore or not proposals:
        return list(proposals)
    masked: list[GmCharacterProposal] = []
    for prop in proposals:
        loc_id = (prop.draft.location_id or "").strip()
        if (loc_id and loc_id in non_secret_reachable_ids) and not prop.masked_secret:
            masked.append(prop)
            continue
        redacted_draft = prop.draft.model_copy(
            update={
                "location_id": "",
                "location_name": "Hidden location (GM Mode required)",
                "entry_mode": "arrived",
                "suppress_arrival_cue": False,
            }
        )
        masked.append(prop.model_copy(update={"draft": redacted_draft, "masked_secret": True}))
    return masked


def _tool_propose_campaign_npc(
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    args: dict[str, Any],
    emitted_proposals: list[Any],
) -> tuple[dict[str, Any], list[GmSourceRef], GmCharacterProposal | None]:
    max_props = int(_facade_attr("MAX_GM_PROPOSALS_PER_TURN", MAX_GM_PROPOSALS_PER_TURN))
    if len(emitted_proposals) >= max_props:
        return (
            {"error": f"Maximum of {max_props} proposals reached for this GM turn."},
            [],
            None,
        )

    try:
        compact = normalize_compact_npc_fields(args)
    except ValueError as exc:
        return {"error": str(exc)}, [], None

    raw_loc = str(args.get("location_id") or args.get("location_name") or "").strip() or None
    loc_id, loc_name, loc_err = _resolve_proposal_location(bundle, vis, raw_loc)
    if loc_err or not loc_id:
        return {"error": loc_err or "Invalid placement location."}, [], None

    active_loc_id = bundle.active_location.id
    raw_entry = str(args.get("entry_mode") or "arrived").strip().lower()
    entry_mode = "present_for_stay" if (raw_entry == "present_for_stay" and loc_id == active_loc_id) else "arrived"
    suppress_cue = bool(args.get("suppress_arrival_cue", False)) and (
        loc_id == active_loc_id and entry_mode == "arrived"
    )

    valid_depths = {t.depth_index for t in bundle.active_branch_turns}
    source_turns: list[int] = []
    for raw_t in args.get("source_turns") or []:
        try:
            td = int(raw_t)
        except (TypeError, ValueError):
            continue
        if td in valid_depths and td not in source_turns:
            source_turns.append(td)

    def _opt_clean(key: str, max_len: int) -> str | None:
        val = args.get(key)
        if not isinstance(val, str):
            return None
        clean = sanitize_character_markup(val, single_line=(max_len <= 400))[:max_len].strip()
        return clean or None

    arc_summary = _opt_clean("arc_objective_summary", 240)
    arc_deadline = _opt_clean("arc_objective_deadline", 80) if arc_summary else None
    draft = GmCharacterProposalDraft(
        name=compact.name,
        tagline=compact.tagline,
        address_aliases=list(compact.address_aliases),
        species=compact.species,
        pronouns=compact.pronouns,
        sex=compact.sex,
        age=compact.age,
        core_persona=compact.core_persona,
        voice_anchors=list(compact.voice_anchors),
        temperament_archetype=compact.temperament_archetype,
        distinctive_features=list(compact.distinctive_features),
        personality_traits=list(compact.personality_traits),
        communication_style=list(compact.communication_style),
        equipped=list(compact.equipped),
        memory_shards=list(compact.memory_shards),
        location_id=loc_id,
        location_name=loc_name,
        entry_mode=entry_mode,
        suppress_arrival_cue=suppress_cue,
        arc_objective_summary=arc_summary,
        arc_objective_deadline=arc_deadline,
        active_want=_opt_clean("active_want", 400),
        active_plan=_opt_clean("active_plan", 800),
        source_turns=source_turns[:20],
        rationale=_opt_clean("rationale", 600) or "",
    )
    dup_warning = check_campaign_duplicate_npc_warning(
        bundle, name=draft.name, address_aliases=draft.address_aliases
    )
    prop = GmCharacterProposal(
        id=f"cprop_{uuid.uuid4().hex[:12]}",
        status="pending",
        draft=draft,
        duplicate_name_warning=dup_warning,
        created_at=utc_now_iso(),
    )
    sources: list[GmSourceRef] = [GmSourceRef(kind="location", id=loc_id, label=loc_name)]
    for t in bundle.active_branch_turns:
        if t.depth_index in source_turns:
            sources.append(GmSourceRef(kind="turn", id=t.id, label=f"Turn {t.depth_index}"))

    return (
        {
            "staged": True,
            "proposal_id": prop.id,
            "name": draft.name,
            "location": loc_name,
            "entry_mode": draft.entry_mode,
            "suppress_arrival_cue": draft.suppress_arrival_cue,
            "duplicate_name_warning": dup_warning,
        },
        sources,
        prop,
    )
