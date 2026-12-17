"""Leaf schemas for live viewpoint switching, handover synthesis cache, and autonomy stance."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.character.items_and_markup import sanitize_character_markup

AutonomyStance = Literal["autonomous", "cautious"]
PovReplayMode = Literal["cut", "replay"]
TurnWitnessMode = Literal["native", "witnessed", "unwitnessed"]
PovReplayScope = Literal["recent_window", "earlier_backfill", "all_from_cut"]

POV_REWRITE_PROMPT_VERSION = 3
_WAYPOINT_ACTORS: frozenset[str] = frozenset({"__arrival__", "__fast_travel__"})


class PovHandoverBondDraft(BaseModel):
    """Editable relational bond snapshot carried over when handing a POV actor to AI control."""

    target_actor_id: str
    target_name: str = ""
    warmth: float = Field(default=0.0, ge=-1.0, le=1.0)
    trust: float = Field(default=0.0, ge=-1.0, le=1.0)
    respect: float = Field(default=0.0, ge=-1.0, le=1.0)
    grievance: float = Field(default=0.0, ge=0.0, le=1.0)
    obligation: float = Field(default=0.0, ge=-1.0, le=1.0)
    relationship_note: str = Field(default="", max_length=240)

    @model_validator(mode="after")
    def _sanitize_text(self) -> PovHandoverBondDraft:
        self.target_actor_id = str(self.target_actor_id or "").strip()
        self.target_name = sanitize_character_markup(self.target_name or "", single_line=True)
        self.relationship_note = sanitize_character_markup(
            self.relationship_note or "", single_line=True
        )[:240]
        return self


class PovHandoverDraft(BaseModel):
    """Editable CARE mood, bonds, goals, and autonomy stance seeded on POV handover."""

    mood_label: str = Field(default="Composed", max_length=120)
    valence: float = Field(default=0.0, ge=-1.0, le=1.0)
    arousal: float = Field(default=0.4, ge=0.0, le=1.0)
    active_want: str = Field(default="", max_length=500)
    active_plan: str = Field(default="", max_length=500)
    bonds: list[PovHandoverBondDraft] = Field(default_factory=list)
    autonomy_stance: AutonomyStance = "autonomous"

    @model_validator(mode="after")
    def _sanitize_fields(self) -> PovHandoverDraft:
        self.mood_label = (
            sanitize_character_markup(self.mood_label or "", single_line=True)[:120]
            or "Composed"
        )
        self.active_want = sanitize_character_markup(self.active_want or "")[:500]
        self.active_plan = sanitize_character_markup(self.active_plan or "")[:500]
        deduped: list[PovHandoverBondDraft] = []
        seen: set[str] = set()
        for bond in self.bonds:
            if not bond.target_actor_id or bond.target_actor_id in seen:
                continue
            seen.add(bond.target_actor_id)
            deduped.append(bond)
        self.bonds = deduped
        return self


class PovHandoverCacheEntry(BaseModel):
    """Target-independent cached handover synthesis keyed by (campaign_id, turn_id, outgoing_actor_id)."""

    campaign_id: str
    turn_id: str
    outgoing_actor_id: str
    draft: PovHandoverDraft
    source_hash: str
    model_name: str = ""
    created_at: str


class TurnPovViewRecord(BaseModel):
    """Prefix-invariant per-(turn_id, viewer_actor_id) POV projection row."""

    turn_id: str
    viewer_actor_id: str
    witness_mode: TurnWitnessMode
    pov_prose: str | None = None
    pov_action_summary: str | None = None
    source_hash: str
    prompt_version: int = POV_REWRITE_PROMPT_VERSION
    model_name: str | None = None
    created_at: str


def classify_turn_witness_mode(
    turn: Any,
    viewer_actor_id: str | None,
    persona_character_id: str | None = None,
) -> TurnWitnessMode:
    """Classify whether `viewer_actor_id` experienced `turn` natively, witnessed it, or was offscreen."""
    clean_viewer = (viewer_actor_id or "").strip()
    depth_index = int(getattr(turn, "depth_index", 0) or 0)
    if not clean_viewer or depth_index == 0:
        return "native"
    raw_turn_pov = (getattr(turn, "pov_actor_id", None) or "").strip()
    clean_persona = (persona_character_id or "").strip()
    if raw_turn_pov.lower() in ("player", "user"):
        turn_pov = clean_persona
    else:
        turn_pov = raw_turn_pov or clean_persona
    if turn_pov and turn_pov == clean_viewer:
        return "native"

    actor_id = str(getattr(turn, "actor_id", "") or "")
    is_non_waypoint = actor_id not in _WAYPOINT_ACTORS
    char_states = getattr(turn, "character_states", None) or {}
    viewer_state = char_states.get(clean_viewer)
    if viewer_state is None:
        single_state = getattr(turn, "character_state", None)
        if single_state is not None and getattr(single_state, "character_id", None) == clean_viewer:
            viewer_state = single_state

    pre_turn = getattr(turn, "pre_turn", None)
    remote_ids = getattr(pre_turn, "remote_comms_character_ids", None) or ()
    threshold_ids = getattr(pre_turn, "threshold_target_character_ids", None) or ()
    is_remote = is_non_waypoint and (clean_viewer in remote_ids or clean_viewer in threshold_ids)

    world_snapshot = getattr(turn, "world_snapshot", None)
    active_loc_id = getattr(world_snapshot, "active_location_id", None) if world_snapshot else None

    join_meta = getattr(viewer_state, "join_meta", None) if viewer_state is not None else None
    if join_meta is not None:
        joined_at = int(getattr(join_meta, "joined_at_depth", 0) or 0)
        entry_mode = getattr(join_meta, "entry_mode", "arrived")
        if entry_mode == "arrived":
            if depth_index <= joined_at:
                return "unwitnessed"
        elif depth_index <= joined_at:
            w_from = getattr(join_meta, "witness_from_depth", None)
            j_loc = getattr(join_meta, "join_location_id", None)
            if (
                not is_non_waypoint
                or w_from is None
                or depth_index < int(w_from)
                or (j_loc and active_loc_id != j_loc and not is_remote)
            ):
                return "unwitnessed"
            return "witnessed"

    parties = (getattr(world_snapshot, "parties", None) or ()) if world_snapshot else ()
    plan = getattr(viewer_state, "movement_plan", None) if viewer_state is not None else None
    in_transit_by_plan = bool(getattr(plan, "in_transit", False))
    in_transit_by_party = any(
        clean_viewer in (getattr(p, "member_ids", None) or ())
        and bool(getattr(getattr(p, "movement_plan", None), "in_transit", False))
        for p in parties
    )
    is_viewer_in_transit = actor_id != clean_viewer and (in_transit_by_plan or in_transit_by_party)

    viewer_loc_id = getattr(viewer_state, "current_location_id", None) if viewer_state is not None else None
    if not is_viewer_in_transit and (
        actor_id == clean_viewer
        or (bool(viewer_loc_id and active_loc_id) and viewer_loc_id == active_loc_id)
    ):
        return "witnessed"

    if not is_non_waypoint:
        return "unwitnessed"
    if is_remote:
        return "witnessed"

    cognitions = getattr(turn, "cognitions", None) or {}
    viewer_cog = cognitions.get(clean_viewer)
    if viewer_cog is not None and not bool(getattr(viewer_cog, "skipped", False)):
        return "witnessed"
    return "unwitnessed"


def compute_pov_view_source_hash(
    turn: Any,
    viewer_actor_id: str,
    *,
    witness_mode: TurnWitnessMode | None = None,
    ancestor_turns: Sequence[Any] | None = None,
    prompt_version: int = POV_REWRITE_PROMPT_VERSION,
    persona_character_id: str | None = None,
) -> str:
    """Compute a strictly prefix-invariant SHA-256 hash for `(turn, viewer_actor_id)`."""
    clean_viewer = (viewer_actor_id or "").strip()
    eff_mode = witness_mode or classify_turn_witness_mode(
        turn, clean_viewer, persona_character_id=persona_character_id
    )
    turn_id = str(getattr(turn, "id", "") or "")
    depth_index = int(getattr(turn, "depth_index", 0) or 0)

    char_states = getattr(turn, "character_states", None) or {}
    viewer_state = char_states.get(clean_viewer)
    viewer_cog = (getattr(turn, "cognitions", None) or {}).get(clean_viewer)
    received_whispers = [
        {
            "character_id": getattr(w, "character_id", None),
            "target_scope": str(getattr(w, "target_scope", "") or ""),
            "raw_lines": list(getattr(w, "raw_lines", None) or ()),
            "speech_parts": list(getattr(w, "speech_parts", None) or ()),
            "sensory_parts": list(getattr(w, "sensory_parts", None) or ()),
        }
        for w in (getattr(turn, "whispers", None) or ())
        if getattr(w, "character_id", None) == clean_viewer
    ]

    world_snapshot = getattr(turn, "world_snapshot", None)
    prefix_digest: list[dict[str, Any]] = []
    if ancestor_turns:
        sorted_ancestors = sorted(
            (
                a
                for a in ancestor_turns
                if getattr(a, "id", None) != turn_id
                and int(getattr(a, "depth_index", 0) or 0) < depth_index
            ),
            key=lambda a: (int(getattr(a, "depth_index", 0) or 0), str(getattr(a, "id", ""))),
        )
        for anc in sorted_ancestors:
            prefix_digest.append(
                {
                    "id": str(getattr(anc, "id", "") or ""),
                    "depth_index": int(getattr(anc, "depth_index", 0) or 0),
                    "actor_id": str(getattr(anc, "actor_id", "") or ""),
                    "pov_actor_id": getattr(anc, "pov_actor_id", None),
                    "user_message": str(getattr(anc, "user_message", "") or ""),
                    "raw_prose": str(getattr(anc, "raw_prose", "") or ""),
                }
            )

    payload = {
        "prompt_version": int(prompt_version),
        "viewer_actor_id": clean_viewer,
        "witness_mode": eff_mode,
        "turn_id": turn_id,
        "parent_turn_id": getattr(turn, "parent_turn_id", None),
        "depth_index": depth_index,
        "actor_id": str(getattr(turn, "actor_id", "") or ""),
        "pov_actor_id": getattr(turn, "pov_actor_id", None),
        "user_message": str(getattr(turn, "user_message", "") or ""),
        "raw_prose": str(getattr(turn, "raw_prose", "") or ""),
        "active_location_id": getattr(world_snapshot, "active_location_id", None) if world_snapshot else None,
        "world_timestamp": getattr(world_snapshot, "world_timestamp", None) if world_snapshot else None,
        "viewer_state": {
            "location": getattr(viewer_state, "current_location_id", None) if viewer_state else None,
            "mood": getattr(viewer_state, "mood_label", None) if viewer_state else None,
            "active_want": getattr(viewer_state, "active_want", None) if viewer_state else None,
            "active_plan": getattr(viewer_state, "active_plan", None) if viewer_state else None,
            "disclosures": getattr(viewer_state, "actor_disclosures", {}) if viewer_state else {},
            "autonomy_stance": getattr(viewer_state, "autonomy_stance", None) if viewer_state else None,
        },
        "viewer_cognition": (
            {
                "feeling": getattr(viewer_cog, "feeling", ""),
                "recall": getattr(viewer_cog, "recall", ""),
                "want": getattr(viewer_cog, "want", ""),
                "plan": getattr(viewer_cog, "plan", ""),
            }
            if viewer_cog is not None and not bool(getattr(viewer_cog, "skipped", False))
            else None
        ),
        "received_whispers": received_whispers,
        "ancestor_prefix": prefix_digest,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
