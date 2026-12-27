"""Character inventory items, mood presets, and markup sanitization schemas."""

from __future__ import annotations

import hashlib
import html
import json
import re
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.spatial_links import (
    MovementLinkOverride,
    _dedupe_schema_link_overrides,
)


MemoryOrigin = Literal[
    "backstory", "clerk_ephemeral", "clerk_promoted", "compacted"
]


MemorySignificance = Literal[
    "trauma", "bonding", "betrayal", "revelation", "vow", "commitment", "consolidated"
]


ItemFlag = Literal["permanent", "artifact"]


VALID_ITEM_FLAGS: tuple[ItemFlag, ...] = ("permanent", "artifact")


CanonicalOutcomeTier = Literal[
    "Critical Failure",
    "Failure with Consequences",
    "Simple Failure",
    "Clean Success",
    "Critical Success",
]


_ITEM_PREFIX_RE = re.compile(
    r"^\[(?:worn|carried|equipped|held|stashed|clothing|item|object)\]\s*",
    flags=re.IGNORECASE,
)


_ITEM_SUFFIX_RE = re.compile(
    r"\((?:worn|carried|equipped|held|stashed|clothing|item|object)\)$",
    flags=re.IGNORECASE,
)


def strip_item_location_affixes(raw: str) -> str:
    """Collapse whitespace and strip trailing/leading equipment location tags such as [worn] or (carried)."""
    s = re.sub(r"\s+", " ", (raw or "").strip())
    s = _ITEM_PREFIX_RE.sub("", s).strip()
    return _ITEM_SUFFIX_RE.sub("", s).strip()


def normalize_item_key(raw: str) -> str:
    """Normalize an item name for deterministic legacy ID hashing and matching."""
    s = strip_item_location_affixes((raw or "").lower())
    return s or re.sub(r"\s+", " ", (raw or "").strip().lower())


def deterministic_item_id(name: str) -> str:
    """Derive a stable deterministic item ID from normalized item name."""
    norm = normalize_item_key(name)
    digest = hashlib.sha1(norm.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]
    return f"item_{digest}"


class ItemInstance(BaseModel):
    """Structured inventory/equipment item with deterministic legacy-string coercion."""

    id: str = Field(
        default="",
        description="Stable item identifier (deterministic hash when coerced from legacy str).",
    )
    name: str = Field(..., min_length=1, max_length=160)
    note: str = Field(
        default="",
        max_length=300,
        description="Brief player note or mini-lore attached to this item.",
    )
    directives: str = Field(
        default="",
        max_length=300,
        description="Authorial handling instructions injected only when an NPC holds this item.",
    )
    flags: list[ItemFlag] = Field(default_factory=list)
    lore_id: str | None = Field(
        default=None,
        description="Linked World LoreNode ID if flagged as a world artifact.",
    )
    unlocks_links: list[MovementLinkOverride] = Field(
        default_factory=list,
        max_length=32,
        description="Directed or bidirectional blocked links unlocked while holding this item.",
    )
    is_secret: bool = Field(
        default=False,
        description="If True, this item is hidden from other actors until explicitly disclosed.",
    )
    trigger_keywords: list[str] = Field(
        default_factory=list,
        description="Dialogue/prose keywords that can reveal this secret item.",
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_raw_input(cls, data: Any) -> Any:
        if isinstance(data, cls):
            return data
        if isinstance(data, BaseModel):
            data = data.model_dump()
        if isinstance(data, str):
            clean = re.sub(r"\s+", " ", data.strip())[:160]
            if not clean:
                raise ValueError("Item name cannot be empty.")
            return {
                "id": deterministic_item_id(clean),
                "name": clean,
                "note": "",
                "directives": "",
                "flags": [],
                "lore_id": None,
                "trigger_keywords": [],
            }
        if isinstance(data, dict):
            raw_name = str(data.get("name") or "").strip()
            clean_name = re.sub(r"\s+", " ", raw_name)[:160]
            raw_id = str(data.get("id") or "").strip() or (
                deterministic_item_id(clean_name) if clean_name else ""
            )
            raw_note = str(data.get("note") or "").strip()[:300]
            raw_directives = sanitize_character_markup(
                str(data.get("directives") or "").strip(), single_line=True
            )[:300]
            raw_lore = str(data.get("lore_id") or "").strip() or None
            raw_flags_val = data.get("flags")
            raw_flags = raw_flags_val if isinstance(raw_flags_val, list) else []
            dedup_flags: list[str] = []
            for flag in raw_flags:
                if isinstance(flag, str):
                    fc = flag.strip().lower()
                    if fc in VALID_ITEM_FLAGS and fc not in dedup_flags:
                        dedup_flags.append(fc)
            raw_links = data.get("unlocks_links")
            raw_kws_val = data.get("trigger_keywords")
            clean_kws: list[str] = []
            if isinstance(raw_kws_val, list):
                seen_kws: set[str] = set()
                for kw in raw_kws_val:
                    kw_clean = str(kw or "").strip().lower()
                    if kw_clean and kw_clean not in seen_kws:
                        seen_kws.add(kw_clean)
                        clean_kws.append(kw_clean)
            out_dict: dict[str, Any] = {
                **data,
                "id": raw_id,
                "name": clean_name,
                "note": raw_note,
                "directives": raw_directives,
                "flags": dedup_flags,
                "lore_id": raw_lore,
                "unlocks_links": raw_links if isinstance(raw_links, list) else [],
                "trigger_keywords": clean_kws,
            }
            if "is_secret" in data and data.get("is_secret") is not None:
                out_dict["is_secret"] = bool(data.get("is_secret"))
            else:
                out_dict.pop("is_secret", None)
            return out_dict
        return data

    @model_validator(mode="after")
    def _normalize_flag_invariants(self) -> ItemInstance:
        if not self.id or not self.id.strip():
            self.id = deterministic_item_id(self.name)
        self.lore_id = (self.lore_id or "").strip() or None
        self.unlocks_links = _dedupe_schema_link_overrides(self.unlocks_links)[:32]
        dedup_kws: list[str] = []
        seen_kws: set[str] = set()
        for kw in self.trigger_keywords:
            clean_kw = str(kw or "").strip().lower()
            if clean_kw and clean_kw not in seen_kws:
                seen_kws.add(clean_kw)
                dedup_kws.append(clean_kw)
        self.trigger_keywords = dedup_kws
        dedup: list[ItemFlag] = []
        for f in self.flags:
            if f in VALID_ITEM_FLAGS and f not in dedup:
                dedup.append(f)
        if self.lore_id and "artifact" not in dedup:
            dedup.append("artifact")
        elif not self.lore_id and "artifact" in dedup:
            dedup = [f for f in dedup if f != "artifact"]
        self.flags = dedup
        return self

    @classmethod
    def from_raw(
        cls,
        raw: Any,
        *,
        strict_artifact_link: bool = False,
        default_is_secret: bool | None = None,
    ) -> ItemInstance | None:
        """Coerce str | dict | ItemInstance safely, returning None on blank strings."""
        if raw is None:
            return None
        if isinstance(raw, cls):
            if (
                default_is_secret is not None
                and "is_secret" not in raw.model_fields_set
                and raw.is_secret != default_is_secret
            ):
                return raw.model_copy(update={"is_secret": default_is_secret})
            return raw
        if isinstance(raw, BaseModel):
            raw = raw.model_dump()
        if isinstance(raw, str):
            clean = re.sub(r"\s+", " ", raw.strip())[:160]
            if not clean:
                return None
            return cls(
                id=deterministic_item_id(clean),
                name=clean,
                is_secret=bool(default_is_secret) if default_is_secret is not None else False,
            )
        if isinstance(raw, dict):
            raw_name = str(raw.get("name") or "").strip()
            if not raw_name:
                return None
            if strict_artifact_link:
                raw_flags_val = raw.get("flags")
                raw_flags = raw_flags_val if isinstance(raw_flags_val, list) else []
                has_art_flag = any(
                    isinstance(f, str) and f.strip().lower() == "artifact"
                    for f in raw_flags
                )
                raw_lore = str(raw.get("lore_id") or "").strip() or None
                if has_art_flag and not raw_lore:
                    raise ValueError(
                        "Flag 'artifact' requires linking a valid world artifact lore_id."
                    )
            payload = dict(raw)
            if (
                default_is_secret is not None
                and ("is_secret" not in payload or payload.get("is_secret") is None)
            ):
                payload["is_secret"] = default_is_secret
            return cls.model_validate(payload)
        raise ValueError(f"Unsupported item format: {type(raw)}")

    def __str__(self) -> str:
        return self.name

    def __eq__(self, other: object) -> bool:
        if isinstance(other, str):
            return self.name == other
        if isinstance(other, ItemInstance):
            return super().__eq__(other)
        return NotImplemented

    def lower(self) -> str:
        return self.name.lower()

    def strip(self, chars: str | None = None) -> str:
        return self.name.strip(chars)

    def startswith(self, prefix: str | tuple[str, ...]) -> bool:
        return self.name.startswith(prefix)

    def endswith(self, suffix: str | tuple[str, ...]) -> bool:
        return self.name.endswith(suffix)


def coerce_item_list(
    val: Any,
    *,
    strict_artifact_link: bool = False,
    default_is_secret: bool | None = None,
) -> list[ItemInstance]:
    """Coerce heterogeneous list[str | dict | ItemInstance] with intra-list ID disambiguation."""
    if not isinstance(val, list):
        return []
    result: list[ItemInstance] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(val):
        parsed = ItemInstance.from_raw(
            entry,
            strict_artifact_link=strict_artifact_link,
            default_is_secret=default_is_secret,
        )
        if parsed is None:
            continue
        if parsed.id in seen_ids:
            parsed = parsed.model_copy(update={"id": f"{parsed.id}_{idx}"})
        seen_ids.add(parsed.id)
        result.append(parsed)
    return result


class PersonaLoreEntry(BaseModel):
    """A secret backstory, affiliation, or trait possessed by a character or player persona."""

    id: str = Field(
        default="",
        description="Unique identifier, e.g. 'lore_ex_corpo_agent'.",
    )
    title: str = Field(..., min_length=1, max_length=120)
    content: str = Field(..., min_length=1, max_length=1500)
    is_secret: bool = Field(
        default=True,
        description="If True, only characters who have unlocked this entry will recall it.",
    )
    trigger_keywords: list[str] = Field(
        default_factory=list,
        description="Keywords in dialogue/prose that trigger the revelation of this lore.",
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_input(cls, data: Any) -> Any:
        if isinstance(data, cls):
            return data
        if isinstance(data, BaseModel):
            data = data.model_dump()
        if isinstance(data, dict):
            raw_title = str(data.get("title") or "").strip()[:120]
            lore_id = str(data.get("id") or "").strip()
            if not lore_id:
                digest = hashlib.sha1(
                    (raw_title or "lore").lower().encode("utf-8"),
                    usedforsecurity=False,
                ).hexdigest()[:10]
                lore_id = f"lore_{digest}"
            kws = data.get("trigger_keywords")
            if not isinstance(kws, list):
                kws = [raw_title.lower()] if raw_title else []
            seen_kws: set[str] = set()
            clean_kws: list[str] = []
            for k in kws:
                kw_clean = str(k or "").strip().lower()
                if kw_clean and kw_clean not in seen_kws:
                    seen_kws.add(kw_clean)
                    clean_kws.append(kw_clean)
            return {
                **data,
                "id": lore_id,
                "title": raw_title,
                "trigger_keywords": clean_kws,
            }
        return data


def format_item_names(items: Sequence[ItemInstance | str]) -> list[str]:
    """Extract clean display names for prompt formatting and ', '.join(...) call sites."""
    names: list[str] = []
    for it in items:
        label = it.name if isinstance(it, ItemInstance) else str(it).strip()
        if label:
            names.append(label)
    return names


def dump_items_json(items: Sequence[ItemInstance | str]) -> str:
    """Serialize item list to canonical JSON array of ItemInstance dicts for SQLite."""
    coerced = coerce_item_list(list(items))
    return json.dumps([it.model_dump() for it in coerced])


VALID_EMOTIONS = (
    "default",
    "happy",
    "sad",
    "afraid",
    "angry",
    "disgusted",
    "surprised",
    "contempt",
)


BASELINE_MOOD_PRESETS: dict[str, tuple[float, float]] = {
    "Calm & Composed": (0.2, 0.2),
    "Wary & Guarded": (-0.2, 0.4),
    "Melancholy & Subdued": (-0.5, 0.2),
    "Hostile & Tense": (-0.7, 0.8),
    "Uneasy & On-Edge": (-0.4, 0.6),
    "Warm & Receptive": (0.6, 0.3),
    "Elated & Triumphant": (0.8, 0.7),
}


def normalize_starting_mood(
    raw_mood: str | None,
    valence: float | None = None,
    arousal: float | None = None,
) -> tuple[str, float, float]:
    """Snap any raw mood string or coords to one of the 7 canonical baseline presets."""
    if raw_mood and raw_mood in BASELINE_MOOD_PRESETS:
        preset_v, preset_a = BASELINE_MOOD_PRESETS[raw_mood]
        v = valence if valence is not None else preset_v
        a = arousal if arousal is not None else preset_a
        return raw_mood, v, a

    clean = (raw_mood or "").strip().lower()
    if any(k in clean for k in ("wary", "guard", "suspicio", "skeptic", "cautio", "defens")):
        label = "Wary & Guarded"
    elif any(k in clean for k in ("calm", "compos", "steady", "serene", "poised", "relax")):
        label = "Calm & Composed"
    elif any(k in clean for k in ("melanchol", "subdue", "sad", "gloom", "depress", "weary", "sorrow")):
        label = "Melancholy & Subdued"
    elif any(k in clean for k in ("hostil", "tense", "angr", "furious", "aggres", "fuming")):
        label = "Hostile & Tense"
    elif any(k in clean for k in ("uneas", "edge", "nervous", "anxious", "restless", "fear", "alarm")):
        label = "Uneasy & On-Edge"
    elif any(k in clean for k in ("warm", "receptiv", "friend", "kind", "open", "welcom")):
        label = "Warm & Receptive"
    elif any(k in clean for k in ("elat", "triumphant", "joy", "excite", "cheer", "proud")):
        label = "Elated & Triumphant"
    elif valence is not None and arousal is not None:
        best_label = "Calm & Composed"
        best_dist = float("inf")
        for p_label, (pv, pa) in BASELINE_MOOD_PRESETS.items():
            dist = ((valence - pv) ** 2 + (arousal - pa) ** 2) ** 0.5
            if dist < best_dist:
                best_dist = dist
                best_label = p_label
        label = best_label
    else:
        label = "Calm & Composed"

    v, a = BASELINE_MOOD_PRESETS[label]
    return label, v, a


def _split_plan_steps(raw: Any) -> list[str]:
    """Split a string or sequence of tactical plan items into clean standalone step strings."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        items: list[str] = []
        for entry in raw:
            items.extend(_split_plan_steps(str(entry)))
        return items

    text = sanitize_character_markup(str(raw))
    if not text:
        return []
    items = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Split inline merged bullets such as '. - Next step', ' * Next', or ' - Step'
        parts = re.split(
            r"(?<=[.!?;:])\s+-\s+|\s+[•*]\s+|\s+-\s+(?=[A-Z])|\s+(?=\d+[.)]\s+[A-Z])",
            line,
        )
        for part in parts:
            p = part.strip()
            if p:
                items.append(p)
    cleaned: list[str] = []
    for item in items:
        step = re.sub(r"^(?:[-*•]+|\d+[.)])\s*", "", item).strip()
        if step:
            cleaned.append(step)
    return cleaned


def normalize_bullet_plan(plan: str | Sequence[str] | None) -> str:
    """Normalize an action plan into newline-separated '- ' markdown bullet points."""
    steps = _split_plan_steps(plan)
    if not steps:
        return ""
    return "\n".join(f"- {step}" for step in steps)


def _strip_html_comments(text: str) -> str:
    """Remove closed <!-- ... --> HTML comments in linear time without regex backtracking."""
    out: list[str] = []
    pos = 0
    while True:
        start = text.find("<!--", pos)
        if start == -1:
            out.append(text[pos:])
            break
        end = text.find("-->", start + 4)
        if end == -1:
            out.append(text[pos:])
            break
        out.append(text[pos:start])
        pos = end + 3
    return "".join(out)


_REASONING_TAGS: frozenset[str] = frozenset({"think", "thought", "reasoning", "scratchpad"})
_ITALIC_TAGS: frozenset[str] = frozenset({"i", "em"})


def _parse_open_tag_end(
    text: str, lower: str, lt: int, valid_tags: frozenset[str]
) -> tuple[str, int] | None:
    """If text[lt:] starts an opening tag in valid_tags, return (tag, index_after_gt)."""
    n = len(text)
    i = lt + 1
    while i < n and lower[i].isalpha():
        i += 1
    tag = lower[lt + 1 : i]
    if tag not in valid_tags:
        return None
    if i < n and not (lower[i] in (">", "/") or lower[i].isspace()):
        return None
    gt = text.find(">", i)
    if gt == -1:
        return None
    if text.find("<", i, gt) != -1:
        return None
    return tag, gt + 1


def _parse_close_tag_end(
    text: str, lower: str, lt: int, valid_tags: frozenset[str]
) -> tuple[str, int] | None:
    """If text[lt:] starts a closing </tag> in valid_tags, return (tag, index_after_gt)."""
    n = len(text)
    if lt + 2 >= n or text[lt + 1] != "/":
        return None
    i = lt + 2
    while i < n and lower[i].isalpha():
        i += 1
    tag = lower[lt + 2 : i]
    if tag not in valid_tags:
        return None
    while i < n and lower[i].isspace():
        i += 1
    if i < n and text[i] == ">":
        return tag, i + 1
    return None


def _strip_reasoning_blocks(text: str) -> str:
    """Remove closed <think>/<thought>/<reasoning>/<scratchpad> blocks in O(N) time."""
    if "<" not in text:
        return text
    lower = text.lower()
    out: list[str] = []
    pos = 0
    no_close: set[str] = set()
    n = len(text)
    while pos < n:
        lt = text.find("<", pos)
        if lt == -1:
            out.append(text[pos:])
            break
        parsed = _parse_open_tag_end(text, lower, lt, _REASONING_TAGS)
        if parsed is None:
            out.append(text[pos : lt + 1])
            pos = lt + 1
            continue
        tag, body_start = parsed
        if tag in no_close:
            out.append(text[pos : lt + 1])
            pos = lt + 1
            continue
        close_needle = f"</{tag}"
        tag_set = frozenset({tag})
        search = body_start
        close_end = -1
        while True:
            cand = lower.find(close_needle, search)
            if cand == -1:
                break
            close_parsed = _parse_close_tag_end(text, lower, cand, tag_set)
            if close_parsed is not None:
                close_end = close_parsed[1]
                break
            search = cand + 1
        if close_end == -1:
            no_close.add(tag)
            out.append(text[pos : lt + 1])
            pos = lt + 1
            continue
        out.append(text[pos:lt])
        pos = close_end
    return "".join(out)


def _strip_italic_tag_tokens(text: str) -> str:
    """Strip <i>/<em> open and close tags from an inner span in O(N) time."""
    if "<" not in text:
        return text
    lower = text.lower()
    out: list[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        lt = text.find("<", pos)
        if lt == -1:
            out.append(text[pos:])
            break
        parsed_open = _parse_open_tag_end(text, lower, lt, _ITALIC_TAGS)
        if parsed_open is not None:
            out.append(text[pos:lt])
            pos = parsed_open[1]
            continue
        parsed_close = _parse_close_tag_end(text, lower, lt, _ITALIC_TAGS)
        if parsed_close is not None:
            out.append(text[pos:lt])
            pos = parsed_close[1]
            continue
        out.append(text[pos : lt + 1])
        pos = lt + 1
    return "".join(out)


def _convert_italic_tags_to_markdown(text: str) -> str:
    """Convert matched HTML <i>/<em> spans into Markdown *italics* in O(N) time."""
    if "<" not in text:
        return text
    lower = text.lower()
    n = len(text)
    stacks: dict[str, list[tuple[int, int]]] = {t: [] for t in _ITALIC_TAGS}
    matched: list[tuple[int, int, int, int]] = []
    pos = 0
    while pos < n:
        lt = text.find("<", pos)
        if lt == -1:
            break
        parsed_open = _parse_open_tag_end(text, lower, lt, _ITALIC_TAGS)
        if parsed_open is not None:
            tag, body_start = parsed_open
            if text[body_start - 2] != "/":
                stacks[tag].append((lt, body_start))
            pos = body_start
            continue
        parsed_close = _parse_close_tag_end(text, lower, lt, _ITALIC_TAGS)
        if parsed_close is not None:
            tag, close_end = parsed_close
            if stacks[tag]:
                open_start, body_start = stacks[tag].pop()
                matched.append((open_start, body_start, lt, close_end))
            pos = close_end
            continue
        pos = lt + 1

    if not matched:
        return text

    # Keep only outermost non-overlapping spans so nested tags flatten cleanly in O(N).
    matched.sort(key=lambda sp: (sp[0], -sp[3]))
    out: list[str] = []
    cursor = 0
    for open_start, body_start, close_start, close_end in matched:
        if open_start < cursor:
            continue
        out.append(text[cursor:open_start])
        inner = _strip_italic_tag_tokens(text[body_start:close_start])
        out.append(_italic_text_to_markdown(inner))
        cursor = close_end
    out.append(text[cursor:])
    return "".join(out)


_PARAGRAPH_BOUNDARY_RE = re.compile(r"</p\s*>\s*<p\b[^>]*>", re.IGNORECASE)


_PARAGRAPH_TAG_RE = re.compile(r"</?p\b[^>]*>", re.IGNORECASE)


_BR_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)


_LIST_ITEM_OPEN_RE = re.compile(r"<li\b[^>]*>", re.IGNORECASE)


_LIST_ITEM_CLOSE_RE = re.compile(r"</li\s*>", re.IGNORECASE)


_ANY_MARKUP_TAG_RE = re.compile(r"</?[a-zA-Z][a-zA-Z0-9_:-]*(?:\s[^<>]*)?/?>")


# Kept as non-backtracking compatibility exports for app.schemas.character.__init__;
# sanitize_character_markup uses the O(N) .find() scanners above instead.
_REASONING_BLOCK_RE = re.compile(
    r"<(?P<tag>think|thought|reasoning|scratchpad)\b[^<>]*>",
    re.IGNORECASE,
)

_ITALIC_TAG_RE = re.compile(
    r"<(?P<tag>i|em)\b[^<>]*>([^<>]*)</(?P=tag)\s*>",
    re.IGNORECASE,
)


def _italic_match_to_markdown(match: re.Match[str]) -> str:
    """Backward-compatible wrapper converting an HTML italic regex match to Markdown."""
    return _italic_text_to_markdown(match.group(2))


def _italic_text_to_markdown(raw_inner: str) -> str:
    """Convert an HTML <i>/<em> inner string into paragraph-safe Markdown *italics*."""
    if not raw_inner or not raw_inner.strip():
        return ""
    lead_ws_match = re.match(r"^\s*", raw_inner)
    trail_ws_match = re.search(r"\s*$", raw_inner)
    lead_ws = lead_ws_match.group(0) if lead_ws_match else ""
    trail_ws = trail_ws_match.group(0) if trail_ws_match else ""
    core = raw_inner.strip()

    paragraphs = re.split(r"\n{2,}", core)
    wrapped_paras: list[str] = []
    for para in paragraphs:
        p = para.strip()
        if not p:
            continue
        if p.startswith("*") and p.endswith("*") and len(p) > 2:
            wrapped_paras.append(p)
        else:
            p_clean = p.replace("*", "")
            if p_clean:
                wrapped_paras.append(f"*{p_clean}*")
    if not wrapped_paras:
        return ""
    return f"{lead_ws}" + "\n\n".join(wrapped_paras) + f"{trail_ws}"


def sanitize_character_markup(
    text: str,
    *,
    preserve_italics: bool = False,
    single_line: bool = False,
) -> str:
    """Strip LLM-generated HTML/XML tags & entities while preserving prose *italics* when requested."""
    if not text:
        return ""
    cleaned = _strip_html_comments(text)
    cleaned = _strip_reasoning_blocks(cleaned)

    cleaned = _PARAGRAPH_BOUNDARY_RE.sub("\n\n", cleaned)
    cleaned = _PARAGRAPH_TAG_RE.sub("\n\n", cleaned)
    cleaned = _BR_TAG_RE.sub(" " if single_line else "\n", cleaned)
    cleaned = _LIST_ITEM_OPEN_RE.sub("- ", cleaned)
    cleaned = _LIST_ITEM_CLOSE_RE.sub("\n", cleaned)

    if preserve_italics:
        cleaned = _convert_italic_tags_to_markdown(cleaned)

    cleaned = _ANY_MARKUP_TAG_RE.sub("", cleaned)
    cleaned = html.unescape(cleaned).replace("\xa0", " ")

    if single_line:
        return re.sub(r"\s+", " ", cleaned).strip()

    lines = [ln.rstrip() for ln in cleaned.splitlines()]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()
