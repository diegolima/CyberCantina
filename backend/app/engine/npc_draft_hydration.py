"""Pure schema-only compact NPC Quick-Edit normalization and WorldCastCreatePayload hydration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.affective import coerce_temperament_archetype
from app.schemas.character import (
    ItemInstance,
    MemoryShard,
    VoiceAnchor,
    WorldCastCreatePayload,
    coerce_item_list,
    normalize_address_aliases,
    sanitize_character_markup,
)

TEMPERAMENT_ARCHETYPE_VALUES: tuple[str, ...] = (
    "balanced",
    "stoic",
    "volatile",
    "confidant",
    "paranoiac",
    "proud_rival",
)


def _clean_single_line(raw: Any, max_len: int) -> str:
    if raw is None:
        return ""
    return sanitize_character_markup(str(raw), single_line=True)[:max_len].strip()


def _clean_string_list(raw: Any, *, max_items: int = 8, max_len: int = 80) -> list[str]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        clean = _clean_single_line(item, max_len)
        if not clean:
            continue
        key = clean.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(clean)
        if len(out) >= max_items:
            break
    return out


def coerce_voice_anchors(raw: Any, *, max_items: int = 3) -> list[VoiceAnchor]:
    """Normalize LLM or form voice anchor inputs into validated `VoiceAnchor` items."""
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return []
    out: list[VoiceAnchor] = []
    for entry in raw:
        if isinstance(entry, VoiceAnchor):
            ctx = _clean_single_line(entry.context, 80) or "In scene"
            snip = sanitize_character_markup(entry.snippet, preserve_italics=True)[:400].strip()
        elif isinstance(entry, Mapping):
            ctx = _clean_single_line(entry.get("context") or "In scene", 80) or "In scene"
            snip = sanitize_character_markup(
                str(entry.get("snippet") or entry.get("line") or entry.get("quote") or ""),
                preserve_italics=True,
            )[:400].strip()
        elif isinstance(entry, str):
            ctx = "In scene"
            snip = sanitize_character_markup(entry, preserve_italics=True)[:400].strip()
        else:
            continue
        if not snip:
            continue
        out.append(VoiceAnchor(context=ctx, snippet=snip))
        if len(out) >= max_items:
            break
    return out


def coerce_memory_shards(raw: Any, *, max_items: int = 4) -> list[MemoryShard]:
    """Normalize LLM or form memory shard inputs into validated `MemoryShard` items."""
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return []
    out: list[MemoryShard] = []
    for idx, entry in enumerate(raw):
        if isinstance(entry, MemoryShard):
            title = _clean_single_line(entry.title, 100) or f"Memory {idx + 1}"
            content = sanitize_character_markup(entry.content)[:600].strip()
            keywords = _clean_string_list(entry.keywords, max_items=6, max_len=40)
            weight = float(entry.emotional_weight)
        elif isinstance(entry, Mapping):
            title = _clean_single_line(entry.get("title") or f"Memory {idx + 1}", 100) or f"Memory {idx + 1}"
            content = sanitize_character_markup(
                str(entry.get("content") or entry.get("summary") or "")
            )[:600].strip()
            keywords = _clean_string_list(entry.get("keywords"), max_items=6, max_len=40)
            try:
                weight = float(entry.get("emotional_weight", 0.7))
            except (TypeError, ValueError):
                weight = 0.7
            weight = max(0.0, min(1.0, weight))
        elif isinstance(entry, str):
            title = f"Memory {idx + 1}"
            content = sanitize_character_markup(entry)[:600].strip()
            keywords = []
            weight = 0.7
        else:
            continue
        if not content:
            continue
        out.append(
            MemoryShard(
                title=title,
                content=content,
                keywords=keywords,
                emotional_weight=weight,
                origin="backstory",
            )
        )
        if len(out) >= max_items:
            break
    return out


class CompactNpcDraftFields(BaseModel):
    """Canonical compact Quick-Edit character draft shared by Campaign & Workspace Neuromancer."""

    name: str = Field(..., min_length=1, max_length=120)
    tagline: str = Field(..., min_length=1, max_length=240)
    address_aliases: list[str] = Field(default_factory=list, max_length=20)
    species: str = Field(default="Human", max_length=80)
    pronouns: str = Field(default="", max_length=40)
    sex: str = Field(default="", max_length=40)
    age: str = Field(default="", max_length=40)
    core_persona: str = Field(..., min_length=1, max_length=2000)
    voice_anchors: list[VoiceAnchor] = Field(default_factory=list)
    temperament_archetype: str = Field(default="balanced")
    distinctive_features: list[str] = Field(default_factory=list)
    personality_traits: list[str] = Field(default_factory=list)
    communication_style: list[str] = Field(default_factory=list)
    equipped: list[ItemInstance] = Field(default_factory=list)
    memory_shards: list[MemoryShard] = Field(default_factory=list)


def normalize_compact_npc_fields(raw: Mapping[str, Any]) -> CompactNpcDraftFields:
    """Normalize raw tool arguments or edited draft fields into `CompactNpcDraftFields`."""
    name = _clean_single_line(raw.get("name"), 120)
    if not name:
        raise ValueError("Character name is required.")
    tagline = _clean_single_line(raw.get("tagline"), 240)
    if not tagline:
        raise ValueError("Character tagline is required.")
    core_persona = sanitize_character_markup(str(raw.get("core_persona") or ""))[:2000].strip()
    if not core_persona:
        raise ValueError("Character core_persona is required.")

    raw_aliases = raw.get("address_aliases")
    aliases = normalize_address_aliases(
        raw_aliases if isinstance(raw_aliases, (list, tuple)) else []
    )
    species = _clean_single_line(raw.get("species"), 80) or "Human"
    pronouns = _clean_single_line(raw.get("pronouns"), 40)
    sex = _clean_single_line(raw.get("sex"), 40)
    age = _clean_single_line(raw.get("age"), 40)
    temperament = coerce_temperament_archetype(raw.get("temperament_archetype") or "balanced")

    raw_equipped = raw.get("equipped")
    equipped_items = coerce_item_list(
        list(raw_equipped) if isinstance(raw_equipped, (list, tuple)) else [],
        strict_artifact_link=False,
    )[:6]
    # Campaign/Workspace quick creation does not link world artifacts by default
    cleaned_equipped = [
        it.model_copy(update={"lore_id": None, "unlocks_links": []})
        if (it.lore_id or it.unlocks_links)
        else it
        for it in equipped_items
    ]

    return CompactNpcDraftFields(
        name=name,
        tagline=tagline,
        address_aliases=aliases,
        species=species,
        pronouns=pronouns,
        sex=sex,
        age=age,
        core_persona=core_persona,
        voice_anchors=coerce_voice_anchors(raw.get("voice_anchors"), max_items=3),
        temperament_archetype=temperament,
        distinctive_features=_clean_string_list(raw.get("distinctive_features"), max_items=6, max_len=80),
        personality_traits=_clean_string_list(raw.get("personality_traits"), max_items=6, max_len=60),
        communication_style=_clean_string_list(raw.get("communication_style"), max_items=6, max_len=60),
        equipped=cleaned_equipped,
        memory_shards=coerce_memory_shards(raw.get("memory_shards"), max_items=4),
    )


def hydrate_quick_edit_world_cast_payload(
    source: CompactNpcDraftFields | Mapping[str, Any],
    *,
    default_starting_location_id: str | None = None,
) -> WorldCastCreatePayload:
    """Convert normalized compact Quick-Edit fields into a validated `WorldCastCreatePayload`."""
    fields = (
        source
        if isinstance(source, CompactNpcDraftFields)
        else normalize_compact_npc_fields(source)
    )
    return WorldCastCreatePayload(
        name=fields.name,
        tagline=fields.tagline,
        address_aliases=list(fields.address_aliases),
        core_persona=fields.core_persona,
        voice_anchors=[v.model_copy(deep=True) for v in fields.voice_anchors],
        temperament_archetype=coerce_temperament_archetype(fields.temperament_archetype),
        default_starting_location_id=default_starting_location_id,
        default_routine=None,
        species=fields.species or "Human",
        sex=fields.sex,
        pronouns=fields.pronouns,
        age=fields.age,
        distinctive_features=list(fields.distinctive_features),
        personality_traits=list(fields.personality_traits),
        communication_style=list(fields.communication_style),
        equipped=[it.model_copy(deep=True) for it in fields.equipped],
        memory_shards=[m.model_copy(deep=True) for m in fields.memory_shards],
    )
