"""Runtime character cognition blocks, join metadata, and snapshot contracts."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.affective import (
    AffectiveCareState,
    AgencyLevel,
    CategoricalFeelingImpulse,
    CopingLevel,
    FeelingTone,
    INTENSITY_TO_AROUSAL,
    IntensityLevel,
    TONE_TO_VALENCE,
    ThreatLevel,
    coerce_agency_level,
    coerce_coping_level,
    coerce_feeling_tone,
    coerce_intensity_level,
    coerce_threat_level,
    impulse_from_legacy_floats,
)
from app.schemas.character.items_and_markup import (
    CanonicalOutcomeTier,
    ItemInstance,
    coerce_item_list,
)
from app.schemas.character.records import CharacterObjective
from app.schemas.pov import AutonomyStance
from app.schemas.party import (
    MovementPlan,
    PartyInviteDecision,
    TravelIntent,
)
from app.schemas.spatial_links import (
    DoorDecision,
    MovementLinkOverride,
    _dedupe_schema_link_overrides,
)
from app.schemas.physical import (
    PhysicalStance as PhysicalStance,
    normalize_physical_stance,
    sanitize_physical_context,
)


_AFFECTIVE_ALIAS_TO_CANON: tuple[tuple[str, str], ...] = (
    ("tone", "feeling_tone"),
    ("intensity", "feeling_intensity"),
    ("agency", "feeling_agency"),
    ("threat", "scene_threat"),
    ("coping", "scene_coping"),
)
_COG_WRAPPER_MARKERS: frozenset[str] = frozenset(
    {"recall", "feeling", "feeling_tone", "tone", "want", "plan"}
)


def _is_missing_or_blank(val: Any) -> bool:
    return val is None or (isinstance(val, str) and not val.strip())


def _extract_bullet_item_text(item: Any) -> str:
    if isinstance(item, Mapping):
        for key in ("text", "action", "bullet", "description", "summary", "content", "step"):
            v = item.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()
        parts = [str(v).strip() for v in item.values() if isinstance(v, str) and v.strip()]
        return " ".join(parts)
    if item is None:
        return ""
    return str(item).strip()


def _coerce_bullet_field(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, (list, tuple)):
        lines: list[str] = []
        for item in val:
            txt = _extract_bullet_item_text(item).lstrip("-*• \t").strip()
            if txt:
                lines.append(f"- {txt}")
        return "\n".join(lines)
    if isinstance(val, Mapping):
        lines = [
            f"- {str(v).strip().lstrip('-*• ').strip()}"
            for v in val.values()
            if v is not None and str(v).strip()
        ]
        return "\n".join(lines)
    return val if isinstance(val, str) else str(val)


def _coerce_inline_text_field(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, (list, tuple)):
        return " ".join(str(x).strip() for x in val if x is not None and str(x).strip())
    return val if isinstance(val, str) else str(val)


class CognitionBlock(BaseModel):
    """Structured multi-step thinking emitted in Phase 3 before narrative prose."""

    recall: str = Field(
        default="",
        description="Up to 2-3 concise bullet points recalling immediate trigger, key backstory, or secret relevant right now (strictly under 12 words per bullet; never pad with filler).",
    )
    feeling: str = Field(
        default="",
        description="1 concise evocative sentence (under 20 words) capturing internal emotional state right now, anchored to <internal_affective_state>.",
    )
    feeling_tone: FeelingTone = Field(
        default="neutral",
        description="Primary affective tone right now.",
    )
    feeling_intensity: IntensityLevel = Field(
        default="moderate",
        description="Emotional activation/intensity level right now.",
    )
    feeling_agency: AgencyLevel = Field(
        default="steady",
        description="Sense of personal control, leverage, or dominance right now.",
    )
    scene_threat: ThreatLevel = Field(
        default="none",
        description="Immediate physical or social danger perceived in the scene.",
    )
    scene_coping: CopingLevel = Field(
        default="adequate",
        description="Assessed tactical ability to handle the situation.",
    )
    valence: float = Field(default=0.0, ge=-1.0, le=1.0)
    arousal: float = Field(default=0.5, ge=0.0, le=1.0)
    feeling_impulse: CategoricalFeelingImpulse | None = Field(
        default=None,
        description="Parsed categorical affective appraisal from Phase 3.",
    )
    want: str = Field(
        default="",
        description="1 singular sentence (under 20 words) defining immediate scene objective.",
    )
    selected_choice: str | None = Field(
        default=None,
        description="The choice selected from the Director options, or null if none.",
    )
    choice_compliance: Literal["complied", "coerced"] | None = Field(
        default=None,
        description="Compliance state of character choice execution.",
    )
    choice_compliance_note: str | None = Field(
        default=None,
        description="Human-readable reason for choice coercion, if any.",
    )
    plan: str = Field(
        default="",
        description="2-3 brief sequential bullet points (under 15 words each) outlining immediate physical action and dialogue, adhering strictly to the Object Interaction Hierarchy and roll outcome.",
    )
    skipped: bool = Field(
        default=False,
        description="True if the model omitted the <cognition> block and streamed prose directly.",
    )
    roll_outcome_tier: CanonicalOutcomeTier | None = Field(
        default=None,
        description="Mechanical check outcome tier resolved for this character this turn.",
    )
    travel_intent: TravelIntent = Field(
        default="default",
        description="Spatial movement intent when travel or overdue schedule pressure occurs ('default', 'stay_behind', 'follow_player', or 'excuse_self').",
    )
    party_invite_decision: PartyInviteDecision | None = Field(
        default=None,
        description="Authentic party invitation response ('accept' or 'refuse') when invited to join a party this turn.",
    )
    door_decision: DoorDecision | None = Field(
        default=None,
        description=(
            "Threshold door decision ('admit_once', 'unlock_door', 'step_out', "
            "'talk_through_door', or 'ignore_silent') when responding across a locked door."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize_raw_cognition_payload(cls, data: Any) -> Any:
        if not isinstance(data, Mapping):
            return data
        d = dict(data)
        if len(d) == 1:
            only_k, only_v = next(iter(d.items()))
            if (
                isinstance(only_k, str)
                and only_k.strip().lower() in ("cognition", "cognition_block", "cognitionblock")
                and isinstance(only_v, Mapping)
                and any(k in only_v for k in _COG_WRAPPER_MARKERS)
            ):
                d = dict(only_v)

        raw_feeling = d.get("feeling")
        if isinstance(raw_feeling, Mapping):
            extracted = ""
            for key in ("text", "summary", "description", "feeling"):
                cand = raw_feeling.get(key)
                if isinstance(cand, str) and cand.strip():
                    extracted = cand.strip()
                    break
            d["feeling"] = extracted
            for alias, canon in _AFFECTIVE_ALIAS_TO_CANON:
                nested_val = raw_feeling.get(canon) if not _is_missing_or_blank(raw_feeling.get(canon)) else raw_feeling.get(alias)
                if not _is_missing_or_blank(nested_val) and _is_missing_or_blank(d.get(canon)):
                    d[canon] = nested_val

        for alias, canon in _AFFECTIVE_ALIAS_TO_CANON:
            if alias in d and not _is_missing_or_blank(d[alias]) and _is_missing_or_blank(d.get(canon)):
                d[canon] = d[alias]

        for field_name in ("recall", "plan"):
            if field_name in d:
                d[field_name] = _coerce_bullet_field(d[field_name])

        for field_name in ("feeling", "want"):
            if field_name in d:
                d[field_name] = _coerce_inline_text_field(d[field_name])

        if "skipped" in d:
            sk = d["skipped"]
            if sk is None:
                d["skipped"] = False
            elif isinstance(sk, str):
                d["skipped"] = sk.strip().lower() in ("true", "1", "yes")
        return d

    @field_validator("door_decision", mode="before")
    @classmethod
    def _coerce_door_decision(cls, v: Any) -> DoorDecision | None:
        if v is None:
            return None
        if isinstance(v, str):
            low = v.strip().lower().replace("-", "_").replace(" ", "_")
            if low in (
                "admit_once",
                "unlock_door",
                "step_out",
                "talk_through_door",
                "ignore_silent",
            ):
                return low  # type: ignore[return-value]
            spaced = " ".join(v.strip().lower().replace("_", " ").replace("-", " ").split())
            if any(kw in spaced for kw in ("admit", "let in", "invite in", "usher")):
                return "admit_once"
            if any(kw in spaced for kw in ("unlock", "unbolt", "unlatch", "open door")):
                return "unlock_door"
            if any(kw in spaced for kw in ("step out", "come out", "walk out", "exit")):
                return "step_out"
            if any(kw in spaced for kw in ("no answer", "don't answer", "do not answer", "ignore", "silent", "quiet", "hide")):
                return "ignore_silent"
            if any(kw in spaced for kw in ("talk", "speak", "answer", "reply", "call")):
                return "talk_through_door"
        return None

    @field_validator("travel_intent", mode="before")
    @classmethod
    def _coerce_travel_intent(cls, v: Any) -> TravelIntent:
        if isinstance(v, str):
            low = v.strip().lower()
            if low in ("default", "stay_behind", "follow_player", "excuse_self"):
                return low  # type: ignore[return-value]
            if any(
                kw in low
                for kw in ("follow", "lead", "guid", "escort", "accompan", "together")
            ):
                return "follow_player"
        return "default"

    @field_validator("party_invite_decision", mode="before")
    @classmethod
    def _coerce_party_invite_decision(cls, v: Any) -> PartyInviteDecision | None:
        if v is None:
            return None
        if isinstance(v, str):
            low = v.strip().lower()
            if low in ("accept", "refuse"):
                return low  # type: ignore[return-value]
        return None

    @field_validator("roll_outcome_tier", mode="before")
    @classmethod
    def _coerce_roll_outcome(cls, v: Any) -> CanonicalOutcomeTier | None:
        if not v:
            return None
        s = str(v).strip().lower()
        mapping: dict[str, CanonicalOutcomeTier] = {
            "critical failure": "Critical Failure",
            "failure with consequences": "Failure with Consequences",
            "simple failure": "Simple Failure",
            "clean success": "Clean Success",
            "critical success": "Critical Success",
        }
        return mapping.get(s)

    @field_validator("feeling_tone", mode="before")
    @classmethod
    def _coerce_tone(cls, v: Any) -> FeelingTone:
        return coerce_feeling_tone(v)

    @field_validator("feeling_intensity", mode="before")
    @classmethod
    def _coerce_intensity(cls, v: Any) -> IntensityLevel:
        return coerce_intensity_level(v)

    @field_validator("feeling_agency", mode="before")
    @classmethod
    def _coerce_agency(cls, v: Any) -> AgencyLevel:
        return coerce_agency_level(v)

    @field_validator("scene_threat", mode="before")
    @classmethod
    def _coerce_threat(cls, v: Any) -> ThreatLevel:
        return coerce_threat_level(v)

    @field_validator("scene_coping", mode="before")
    @classmethod
    def _coerce_coping(cls, v: Any) -> CopingLevel:
        return coerce_coping_level(v)

    @model_validator(mode="after")
    def _sync_affective_cognition(self) -> CognitionBlock:
        categorical_keys = {
            "feeling_tone",
            "feeling_intensity",
            "feeling_agency",
            "scene_threat",
            "scene_coping",
        }
        has_cat_set = bool(self.model_fields_set & categorical_keys)
        has_legacy_float_set = bool(self.model_fields_set & {"valence", "arousal"})

        if self.feeling_impulse is not None:
            if "valence" not in self.model_fields_set:
                self.valence = round(
                    self.feeling_impulse.legacy_valence
                    if (
                        self.feeling_impulse.used_legacy_float_fallback
                        and self.feeling_impulse.legacy_valence is not None
                    )
                    else TONE_TO_VALENCE[self.feeling_impulse.tone],
                    2,
                )
            if "arousal" not in self.model_fields_set:
                self.arousal = round(
                    self.feeling_impulse.legacy_arousal
                    if (
                        self.feeling_impulse.used_legacy_float_fallback
                        and self.feeling_impulse.legacy_arousal is not None
                    )
                    else INTENSITY_TO_AROUSAL[self.feeling_impulse.intensity],
                    2,
                )
            if not has_cat_set:
                self.feeling_tone = self.feeling_impulse.tone
                self.feeling_intensity = self.feeling_impulse.intensity
                self.feeling_agency = self.feeling_impulse.agency
                self.scene_threat = self.feeling_impulse.threat
                self.scene_coping = self.feeling_impulse.coping
        elif has_cat_set and not has_legacy_float_set:
            self.valence = round(TONE_TO_VALENCE[self.feeling_tone], 2)
            self.arousal = round(INTENSITY_TO_AROUSAL[self.feeling_intensity], 2)
            if not self.skipped:
                self.feeling_impulse = CategoricalFeelingImpulse(
                    tone=self.feeling_tone,
                    intensity=self.feeling_intensity,
                    agency=self.feeling_agency,
                    threat=self.scene_threat,
                    coping=self.scene_coping,
                )
        elif has_legacy_float_set and not has_cat_set:
            imp = impulse_from_legacy_floats(self.valence, self.arousal)
            self.feeling_tone = imp.tone
            self.feeling_intensity = imp.intensity
            self.feeling_agency = imp.agency
            self.scene_threat = imp.threat
            self.scene_coping = imp.coping
            if not self.skipped:
                self.feeling_impulse = imp
        elif has_cat_set and has_legacy_float_set:
            if not self.skipped:
                self.feeling_impulse = CategoricalFeelingImpulse(
                    tone=self.feeling_tone,
                    intensity=self.feeling_intensity,
                    agency=self.feeling_agency,
                    threat=self.scene_threat,
                    coping=self.scene_coping,
                )
        return self

    def to_feeling_impulse(self) -> CategoricalFeelingImpulse:
        """Return validated CategoricalFeelingImpulse for provisional previews and Phase 5 fusion."""
        if self.feeling_impulse is not None:
            return self.feeling_impulse
        return CategoricalFeelingImpulse(
            tone=self.feeling_tone,
            intensity=self.feeling_intensity,
            agency=self.feeling_agency,
            threat=self.scene_threat,
            coping=self.scene_coping,
        )


CharacterJoinEntryMode = Literal["arrived", "present_for_stay"]


class CharacterJoinMetadata(BaseModel):
    """Branch-scoped mid-campaign join provenance and epistemic witness cutoff."""

    joined_at_turn_id: str
    joined_at_depth: int = Field(ge=0)
    join_location_id: str
    entry_mode: CharacterJoinEntryMode = "arrived"
    witness_from_turn_id: str | None = None
    witness_from_depth: int | None = Field(default=None, ge=0)
    arrival_cue_pending: bool = False

    def without_pending_arrival_cue(self) -> CharacterJoinMetadata:
        """Return a copy with arrival_cue_pending cleared once consumed on a child turn."""
        if not self.arrival_cue_pending:
            return self
        return self.model_copy(update={"arrival_cue_pending": False})


def _dedupe_str_list(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple, set)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for val in raw:
        clean = str(val or "").strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        out.append(clean)
    return out


class CharacterDiscoveredState(BaseModel):
    """Per-actor branch-scoped fog-of-war / epistemic discovery ledger."""

    visited_location_ids: list[str] = Field(default_factory=list)
    visited_container_ids: list[str] = Field(default_factory=list)
    revealed_lore_ids: list[str] = Field(default_factory=list)
    revealed_edge_ids: list[str] = Field(default_factory=list)
    revealed_prop_ids: list[str] = Field(default_factory=list)
    met_character_ids: list[str] = Field(default_factory=list)

    @field_validator(
        "visited_location_ids",
        "visited_container_ids",
        "revealed_lore_ids",
        "revealed_edge_ids",
        "revealed_prop_ids",
        "met_character_ids",
        mode="before",
    )
    @classmethod
    def _clean_id_lists(cls, val: Any) -> list[str]:
        return _dedupe_str_list(val)


class CharacterStateSnapshot(BaseModel):
    """Turn-indexed affective, spatial, inventory, and motivational state of a character."""

    turn_id: str
    character_id: str
    current_location_id: str
    mood_label: str
    valence: float = Field(default=0.0, ge=-1.0, le=1.0)
    arousal: float = Field(default=0.4, ge=0.0, le=1.0)
    active_want: str
    active_plan: str
    arc_objective: CharacterObjective | None = Field(
        default=None,
        description="Active multi-scene arc objective persisted per turn snapshot.",
    )
    movement_plan: MovementPlan | None = Field(
        default=None,
        description="Solo NPC off-screen navigation plan & transit state (null when inactive or party-bound).",
    )
    join_meta: CharacterJoinMetadata | None = Field(
        default=None,
        description="Branch-scoped mid-campaign join metadata & epistemic witness cutoff.",
    )
    relationship_notes: dict[str, str] = Field(default_factory=dict)
    equipped: list[ItemInstance] = Field(default_factory=list)
    inventory: list[ItemInstance] = Field(default_factory=list)
    unlocked_persona_keys: list[str] = Field(default_factory=list)
    persona_knowledge_provenance: dict[str, Any] = Field(default_factory=dict)
    bypass_blocked_links: list[MovementLinkOverride] = Field(
        default_factory=list,
        max_length=64,
        description="Standing non-item clearances across blocked links for this actor on this branch.",
    )
    discovered_state: CharacterDiscoveredState = Field(
        default_factory=CharacterDiscoveredState,
        description="Per-actor fog-of-war discovery ledger at this turn.",
    )
    actor_disclosures: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Secrets belonging to other actors disclosed to this character, keyed by subject actor ID.",
    )
    actor_disclosure_provenance: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="Pairwise provenance for disclosed secrets keyed by '<subject_actor_id>:<secret_key>' (or legacy '<secret_key>').",
    )
    care_state: AffectiveCareState | None = Field(
        default=None,
        description="Self-contained 4-layer CARE affective and relational snapshot.",
    )
    physical_stance: PhysicalStance = Field(
        default="unspecified",
        description="Current bodily stance at the end of this turn.",
    )
    physical_context: str = Field(
        default="",
        description="Concise micro-spatial/body context (orientation, cover, hands/contact).",
    )
    autonomy_stance: AutonomyStance = Field(
        default="autonomous",
        description="AI-control autonomy guardrail after POV handover ('autonomous' | 'cautious').",
    )
    handover_seeded_at_turn_id: str | None = Field(
        default=None,
        description="Leaf turn ID where this actor last received an AI handover state seed.",
    )
    paused_transit_from_location_id: str | None = Field(
        default=None,
        description="Origin location ID captured if mid-leg transit was anchored upon switching POV to this actor.",
    )

    @field_validator("equipped", mode="before")
    @classmethod
    def _coerce_equipped_items(cls, val: Any) -> list[ItemInstance]:
        return coerce_item_list(val, default_is_secret=False)

    @field_validator("inventory", mode="before")
    @classmethod
    def _coerce_inventory_items(cls, val: Any) -> list[ItemInstance]:
        return coerce_item_list(val, default_is_secret=True)

    @field_validator("discovered_state", mode="before")
    @classmethod
    def _coerce_discovered_state(cls, val: Any) -> CharacterDiscoveredState:
        if isinstance(val, CharacterDiscoveredState):
            return val
        if isinstance(val, Mapping):
            return CharacterDiscoveredState.model_validate(dict(val))
        return CharacterDiscoveredState()

    @field_validator("actor_disclosures", mode="before")
    @classmethod
    def _coerce_actor_disclosures(cls, val: Any) -> dict[str, list[str]]:
        if not isinstance(val, Mapping):
            return {}
        out: dict[str, list[str]] = {}
        for raw_subject, raw_keys in val.items():
            subject = str(raw_subject or "").strip()
            if not subject:
                continue
            cleaned_keys = _dedupe_str_list(raw_keys)
            if cleaned_keys:
                out[subject] = cleaned_keys
        return out

    @field_validator("actor_disclosure_provenance", mode="before")
    @classmethod
    def _coerce_actor_disclosure_provenance(cls, val: Any) -> dict[str, dict[str, Any]]:
        if not isinstance(val, Mapping):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for raw_key, raw_meta in val.items():
            clean_key = str(raw_key or "").strip()
            if clean_key and isinstance(raw_meta, Mapping):
                out[clean_key] = dict(raw_meta)
        return out

    @model_validator(mode="after")
    def _normalize_bypass_links(self) -> CharacterStateSnapshot:
        self.bypass_blocked_links = _dedupe_schema_link_overrides(
            self.bypass_blocked_links
        )[:64]
        return self

    @field_validator("physical_stance", mode="before")
    @classmethod
    def _coerce_physical_stance(cls, val: Any) -> PhysicalStance:
        return normalize_physical_stance(val)

    @field_validator("physical_context", mode="before")
    @classmethod
    def _coerce_physical_context(cls, val: Any) -> str:
        return sanitize_physical_context(val)

    @field_validator("arc_objective", mode="before")
    @classmethod
    def _coerce_arc_objective(cls, val: Any) -> CharacterObjective | None:
        return CharacterObjective.from_raw(val)
