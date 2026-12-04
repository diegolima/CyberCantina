"""Validation and draft generation for the `propose_movement_plan` GM tool."""

from __future__ import annotations

from typing import Any
import uuid

from app.db.repos.base import utc_now_iso
from app.db.repository import CantinaRepository
from app.engine.gm_talk import _BranchVisibility
from app.engine.gm_tools.definitions import MAX_GM_PROPOSALS_PER_TURN, _facade_attr
from app.engine.gm_tools.movement_queries import (
    _load_unmasked_world_and_leaf,
    _plan_has_secret_stops,
)
from app.engine.movement import is_world_clock_parseable
from app.engine.parties import default_party_name, find_member_party
from app.schemas.character import CharacterRecord
from app.schemas.gm import (
    GmCodexProposal,
    GmMovementPlanAction,
    GmMovementPlanProposalDraft,
    GmMovementProposal,
    GmSourceRef,
)
from app.schemas.party import (
    DEFAULT_DWELL_MINUTES,
    MAX_DWELL_MINUTES,
    MAX_UNIT_SPEED_MODIFIER,
    MIN_UNIT_SPEED_MODIFIER,
    MovementPlan,
    MovementPlanMode,
    PartyRecord,
    RoutineEntry,
    USER_PARTY_MEMBER_ID,
    format_routine_hhmm,
    parse_routine_hhmm,
)
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import LocationNode


def _resolve_allowed_location(token: Any, allowed_locs: dict[str, LocationNode]) -> str | None:
    raw_t = str(token or "").strip()
    if not raw_t:
        return None
    if raw_t in allowed_locs:
        return raw_t
    low = raw_t.casefold()
    for lid in allowed_locs:
        if lid.casefold() == low:
            return lid
    name_hits = [lid for lid, loc in allowed_locs.items() if loc.name.strip().casefold() == low]
    return name_hits[0] if len(name_hits) == 1 else None


def _resolve_movement_unit(
    *,
    unit_kind: str,
    unit_q: str,
    raw_parties: list[PartyRecord],
    npc_parties: list[PartyRecord],
    char_records: dict[str, CharacterRecord],
    raw_states: dict[str, Any],
    sources: list[GmSourceRef],
) -> tuple[str, str, MovementPlan | None, dict[str, Any] | None]:
    if unit_kind == "party":
        ql = unit_q.lower()
        matched_party = next(
            (p for p in npc_parties if p.id.lower() == ql or (p.name and p.name.lower() == ql)),
            None,
        ) or next((p for p in npc_parties if p.name and ql in p.name.lower()), None)
        if matched_party is None:
            return "", "", None, {"status": "validation_error", "error": f"NPC party '{unit_q}' not found on current turn."}
        u_name = matched_party.name or default_party_name(
            matched_party.member_ids, {cid: c.name for cid, c in char_records.items()}
        )
        sources.append(GmSourceRef(kind="character", id=matched_party.leader_id, label=u_name))
        return matched_party.id, u_name, matched_party.movement_plan, None

    ql = unit_q.lower()
    matched_char = next(
        (c for c in char_records.values() if c.id.lower() == ql or c.name.lower() == ql),
        None,
    ) or next((c for c in char_records.values() if ql in c.name.lower()), None)
    if matched_char is None:
        return "", "", None, {"status": "validation_error", "error": f"Character '{unit_q}' not found in campaign."}
    c_party = find_member_party(raw_parties, matched_char.id)
    if c_party is not None:
        if USER_PARTY_MEMBER_ID in c_party.member_ids:
            err_msg = (
                f"{matched_char.name} is currently in the player's party and travels with the player. "
                "They must leave the party before adopting an independent movement plan."
            )
        else:
            err_msg = (
                f"{matched_char.name} belongs to NPC party '{c_party.name or c_party.id}'. "
                "Propose the movement plan with unit_kind='party' for that party instead."
            )
        return "", "", None, {"status": "validation_error", "error": err_msg}
    st = raw_states.get(matched_char.id)
    existing = st.movement_plan if st is not None else None
    sources.append(GmSourceRef(kind="character", id=matched_char.id, label=matched_char.name))
    return matched_char.id, matched_char.name, existing, None


def _build_validated_routine_draft(
    args: dict[str, Any],
    *,
    unit_kind: str,
    unit_id: str,
    unit_name: str,
    speed: float,
    rationale: str,
    allowed_locs: dict[str, LocationNode],
) -> tuple[GmMovementPlanProposalDraft | None, dict[str, Any] | None]:
    raw_entries = args.get("routine_entries")
    if not isinstance(raw_entries, list) or not raw_entries:
        return None, {"status": "validation_error", "error": "Mode 2 routine proposals require non-empty `routine_entries`."}
    by_min: dict[int, RoutineEntry] = {}
    rejected_locs: list[str] = []
    for item in raw_entries[:24]:
        if not isinstance(item, dict):
            continue
        raw_loc = item.get("location_id")
        resolved_loc = _resolve_allowed_location(raw_loc, allowed_locs)
        if not resolved_loc:
            rejected_locs.append(str(raw_loc or ""))
            continue
        try:
            hh, mm = parse_routine_hhmm(str(item.get("target_time") or ""))
        except ValueError:
            return None, {
                "status": "validation_error",
                "error": f"Invalid routine target_time '{item.get('target_time')}'; expected HH:MM.",
            }
        mk = hh * 60 + mm
        if mk in by_min:
            return None, {
                "status": "validation_error",
                "error": f"Duplicate routine time '{format_routine_hhmm(hh, mm)}'; every checkpoint needs a unique HH:MM.",
            }
        lbl = " ".join(str(item.get("label") or "").split())[:120] or None
        by_min[mk] = RoutineEntry(
            target_time=format_routine_hhmm(hh, mm),
            location_id=resolved_loc,
            label=lbl,
        )
    if rejected_locs:
        return None, {
            "status": "validation_error",
            "error": "One or more routine locations are unknown or locked behind secret passages in Player Mode.",
            "rejected_locations": rejected_locs,
            "available_locations": [{"id": lid, "name": loc.name} for lid, loc in allowed_locs.items()],
        }
    sorted_entries = [by_min[k] for k in sorted(by_min.keys())]
    if not sorted_entries:
        return None, {"status": "validation_error", "error": "No valid routine_entries remained after validation."}
    return (
        GmMovementPlanProposalDraft(
            unit_kind=unit_kind,  # type: ignore[arg-type]
            unit_id=unit_id,
            unit_name=unit_name,
            action="set",
            mode="routine",
            routine_entries=sorted_entries,
            unit_speed_modifier=speed,
            rationale=rationale,
        ),
        None,
    )


def _build_validated_manual_draft(
    args: dict[str, Any],
    *,
    unit_kind: str,
    unit_id: str,
    unit_name: str,
    speed: float,
    dwell: int,
    loop: bool,
    rationale: str,
    allowed_locs: dict[str, LocationNode],
) -> tuple[GmMovementPlanProposalDraft | None, dict[str, Any] | None]:
    raw_targets = args.get("target_location_ids")
    raw_entries = args.get("routine_entries")
    candidate_tokens: list[Any] = (
        list(raw_targets)
        if isinstance(raw_targets, list) and raw_targets
        else (
            [e.get("location_id") for e in raw_entries if isinstance(e, dict)]
            if isinstance(raw_entries, list)
            else []
        )
    )
    resolved_targets: list[str] = []
    rejected_locs: list[str] = []
    for tok in candidate_tokens[:16]:
        rl = _resolve_allowed_location(tok, allowed_locs)
        if not rl:
            rejected_locs.append(str(tok or ""))
        elif not resolved_targets or resolved_targets[-1] != rl:
            resolved_targets.append(rl)
    if rejected_locs:
        return None, {
            "status": "validation_error",
            "error": "One or more waypoints are unknown or locked behind secret passages in Player Mode.",
            "rejected_locations": rejected_locs,
            "available_locations": [{"id": lid, "name": loc.name} for lid, loc in allowed_locs.items()],
        }
    if not resolved_targets:
        return None, {
            "status": "validation_error",
            "error": "Manual route proposals require non-empty `target_location_ids`.",
        }
    return (
        GmMovementPlanProposalDraft(
            unit_kind=unit_kind,  # type: ignore[arg-type]
            unit_id=unit_id,
            unit_name=unit_name,
            action="set",
            mode="manual",
            target_location_ids=resolved_targets,
            loop=bool(loop and len(set(resolved_targets)) >= 2),
            dwell_minutes=dwell,
            unit_speed_modifier=speed,
            rationale=rationale,
        ),
        None,
    )


def _tool_propose_movement_plan(
    repo: CantinaRepository,
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    args: dict[str, Any],
    emitted_proposals: list[GmCodexProposal | GmMovementProposal],
) -> tuple[dict[str, Any], list[GmSourceRef], GmMovementProposal | None]:
    sources: list[GmSourceRef] = []
    max_props = int(_facade_attr("MAX_GM_PROPOSALS_PER_TURN", MAX_GM_PROPOSALS_PER_TURN))
    if len(emitted_proposals) >= max_props:
        return (
            {"status": "limit_reached", "error": f"Maximum of {max_props} proposals per turn reached."},
            sources,
            None,
        )

    full_locs, _edges, _active_loc_id, raw_snap, raw_states, reachable_ids = (
        _load_unmasked_world_and_leaf(repo, bundle=bundle, vis=vis)
    )
    allowed_locs = {loc.id: loc for loc in full_locs if vis.unlock_lore or loc.id in reachable_ids}
    raw_parties = list(raw_snap.parties or [])
    npc_parties = [p for p in raw_parties if USER_PARTY_MEMBER_ID not in p.member_ids]

    unit_kind = str(args.get("unit_kind") or "").strip().lower()
    unit_q = str(args.get("unit_id_or_name") or "").strip()
    action_raw = str(args.get("action") or "set").strip().lower()
    if unit_kind not in ("party", "character"):
        return {"status": "validation_error", "error": "unit_kind must be 'party' or 'character'."}, sources, None
    if not unit_q or unit_q.lower() == USER_PARTY_MEMBER_ID:
        return {"status": "validation_error", "error": "Must name a valid NPC party or solo character."}, sources, None
    if action_raw not in ("set", "clear"):
        action_raw = "set"
    action: GmMovementPlanAction = action_raw  # type: ignore[assignment]

    unit_id, unit_name, existing_raw_plan, unit_err = _resolve_movement_unit(
        unit_kind=unit_kind,
        unit_q=unit_q,
        raw_parties=raw_parties,
        npc_parties=npc_parties,
        char_records=bundle.character_records,
        raw_states=raw_states,
        sources=sources,
    )
    if unit_err is not None:
        return unit_err, sources, None

    has_hidden = (not vis.unlock_lore) and _plan_has_secret_stops(
        existing_raw_plan, non_secret_reachable_ids=reachable_ids
    )
    rationale = " ".join(str(args.get("rationale") or "").split())[:400]
    clock_parseable = is_world_clock_parseable(raw_snap.world_timestamp)
    validation_warning: str | None = None

    if action == "clear":
        draft = GmMovementPlanProposalDraft(
            unit_kind=unit_kind,  # type: ignore[arg-type]
            unit_id=unit_id,
            unit_name=unit_name,
            action="clear",
            mode=existing_raw_plan.mode if existing_raw_plan is not None else ("routine" if clock_parseable else "manual"),
            rationale=rationale,
        )
    else:
        req_mode_raw = str(args.get("mode") or ("routine" if clock_parseable else "manual")).strip().lower()
        eff_mode: MovementPlanMode = "manual" if req_mode_raw == "manual" else "routine"
        if eff_mode == "routine" and not clock_parseable:
            eff_mode = "manual"
            validation_warning = (
                "Custom/unparseable calendar: converted Mode 2 routine proposal to Mode 1 manual waypoints."
            )
        try:
            speed = round(
                max(MIN_UNIT_SPEED_MODIFIER, min(MAX_UNIT_SPEED_MODIFIER, float(args.get("unit_speed_modifier") or 1.0))),
                2,
            )
        except (TypeError, ValueError):
            speed = 1.0
        try:
            dwell = max(0, min(MAX_DWELL_MINUTES, int(round(float(args.get("dwell_minutes") or DEFAULT_DWELL_MINUTES)))))
        except (TypeError, ValueError):
            dwell = DEFAULT_DWELL_MINUTES
        loop = bool(args.get("loop", False))

        if eff_mode == "routine":
            maybe_draft, err_payload = _build_validated_routine_draft(
                args,
                unit_kind=unit_kind,
                unit_id=unit_id,
                unit_name=unit_name,
                speed=speed,
                rationale=rationale,
                allowed_locs=allowed_locs,
            )
        else:
            maybe_draft, err_payload = _build_validated_manual_draft(
                args,
                unit_kind=unit_kind,
                unit_id=unit_id,
                unit_name=unit_name,
                speed=speed,
                dwell=dwell,
                loop=loop,
                rationale=rationale,
                allowed_locs=allowed_locs,
            )
        if err_payload is not None or maybe_draft is None:
            return err_payload or {"status": "validation_error", "error": "Invalid movement plan."}, sources, None
        draft = maybe_draft

    mprop = GmMovementProposal(
        id=f"mprop_{uuid.uuid4().hex[:12]}",
        status="pending",
        draft=draft,
        has_hidden_secret_stops=has_hidden,
        validation_warning=validation_warning,
        created_at=utc_now_iso(),
    )
    return (
        {
            "status": "proposal_ready",
            "proposal_id": mprop.id,
            "unit_kind": draft.unit_kind,
            "unit_id": draft.unit_id,
            "unit_name": draft.unit_name,
            "action": draft.action,
            "mode": draft.mode,
            "has_hidden_secret_stops": has_hidden,
            "validation_warning": validation_warning,
            "note": (
                "Editable movement plan confirmation card is ready for the player. "
                "It is NOT applied until they click Confirm."
            ),
        },
        sources,
        mprop,
    )
