"""Targeted Character Mentions and Mixed Sensory Whisper Engine.

Implements parsing, decomposition, quote normalization, and epistemic history isolation
for @Character Name: directed dialogue and sensory cues across the 5-phase pipeline.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

from app.schemas.character import CharacterRecord
from app.schemas.turn import CharacterWhisper, MentionTargetScope

# Unicode quote normalization map
_SMART_DOUBLE_QUOTES = ("“", "”", "„", "‟", "«", "»")
_SMART_SINGLE_QUOTES = ("‘", "’", "‚", "‛")

_MENTION_LINE_RE = re.compile(r"^@(?P<name>[^:\n]+):(?P<content>.*)$")
_NARRATOR_MENTION_LINE_RE = re.compile(
    r"^[ \t]*@narrator[ \t]*:(?P<content>[^\n]*)$", re.IGNORECASE
)
_XML_BOUNDARY_TAG_RE = re.compile(
    r"<(/?[a-zA-Z][a-zA-Z0-9_:-]*)\b"
)
PROSE_GUIDANCE_MAX_CHARS = 1000
MAX_REMOTE_COMMS_TARGETS_PER_TURN = 3


class DecomposedUserMessage(BaseModel):
    """Complete decomposition of a turn message into shared vs directed slices."""

    raw_message: str
    public_text: str = Field(
        default="",
        description="Shared scene action and dialogue observed by all characters present.",
    )
    whispers: list[CharacterWhisper] = Field(
        default_factory=list,
        description="Ordered list of character-specific directed whispers.",
    )
    whispers_by_character_id: dict[str, CharacterWhisper] = Field(
        default_factory=dict,
        description="Lookup map of merged whispers keyed by character_id.",
    )
    remote_whispers: list[CharacterWhisper] = Field(
        default_factory=list,
        description="Whispers directed to characters not currently in the room.",
    )
    prose_guidance_lines: list[str] = Field(
        default_factory=list,
        description="Ephemeral @narrator: guidance lines stripped from user_message.",
    )
    prose_guidance: str | None = Field(
        default=None,
        description="Merged ephemeral @narrator: guidance for Phase 4 prose generation.",
    )


@runtime_checkable
class MentionParserProtocol(Protocol):
    """Protocol for parsing and decomposing turn messages containing @mentions."""

    def normalize_quotes(self, text: str) -> str:
        """Normalize smart/curly quotes and Unicode variants to standard ASCII straight quotes."""
        ...

    def parse_whisper_content(self, content: str) -> tuple[list[str], list[str]]:
        """Split content after '@Character Name:' into (speech_parts, sensory_parts)."""
        ...

    def decompose_user_message(
        self,
        raw_text: str,
        campaign_characters: list[CharacterRecord],
        present_character_ids: set[str] | None = None,
        *,
        allow_remote_mentions: bool = True,
        always_allow_character_ids: set[str] | None = None,
    ) -> DecomposedUserMessage:
        """Decompose raw user message into public text and character-directed whispers."""
        ...

    def filter_user_message_for_character(
        self,
        user_message: str,
        target_character_id: str,
        campaign_characters: list[CharacterRecord],
    ) -> str:
        """Filter a user message for a specific character's working memory or prompt."""
        ...

    def sanitize_history_for_episodic_summary(
        self,
        user_message: str,
        campaign_characters: list[CharacterRecord],
    ) -> str:
        """Scrub private whispers from user messages before episodic compression."""
        ...


def normalize_quotes(text: str) -> str:
    """Normalize smart/curly quotes and Unicode variants to standard ASCII straight quotes."""
    if not text:
        return ""
    result = text
    for q in _SMART_DOUBLE_QUOTES:
        result = result.replace(q, '"')
    for q in _SMART_SINGLE_QUOTES:
        result = result.replace(q, "'")
    return result


def parse_whisper_content(content: str) -> tuple[list[str], list[str]]:
    """Split content after '@Character Name:' into (speech_parts, sensory_parts).

    Double quotes delimit speech. Content outside quotes represents sensory perception.
    Handles unclosed quotes and whitespace normalization.
    """
    normalized = normalize_quotes(content).strip()
    if not normalized:
        return [], []

    speeches: list[str] = []
    sensory: list[str] = []

    parts = normalized.split('"')
    for idx, raw_part in enumerate(parts):
        part = raw_part.strip()
        if not part:
            continue
        if idx % 2 == 1:
            # Inside quotes (or trailing unclosed quote)
            speeches.append(part)
        else:
            # Outside quotes
            # Strip leading/trailing punctuation artifacts like orphan colons or commas
            cleaned = part.strip()
            while cleaned and cleaned[0] in ",;:":
                cleaned = cleaned[1:].lstrip()
            while cleaned and cleaned[-1] in ",;:":
                cleaned = cleaned[:-1].rstrip()
            if cleaned:
                sensory.append(cleaned)

    return speeches, sensory


def _normalize_name_key(name: str) -> str:
    """Normalize a character name for resilient key matching."""
    return re.sub(r"\s+", " ", name.strip().lower())


def extract_narrator_prose_guidance(
    raw_text: str,
) -> tuple[str, str | None, list[str]]:
    """Extract and strip line-starting ``@narrator:`` directives from raw user text.

    Returns ``(cleaned_text, merged_guidance_or_none, raw_guidance_lines)``.
    Empty or whitespace-only ``@narrator:`` lines are still stripped from
    ``cleaned_text`` and recorded in ``raw_guidance_lines``, while
    ``merged_guidance_or_none`` contains only non-empty guidance lines capped to
    ``PROSE_GUIDANCE_MAX_CHARS``.
    """
    if not raw_text:
        return "", None, []

    kept_lines: list[str] = []
    raw_guidance_lines: list[str] = []
    non_empty_guidance: list[str] = []

    for raw_line in raw_text.splitlines():
        norm_line = normalize_quotes(raw_line)
        narr_match = _NARRATOR_MENTION_LINE_RE.match(norm_line)
        if narr_match:
            raw_guidance_lines.append(raw_line)
            cleaned_content = narr_match.group("content").strip()
            if cleaned_content:
                non_empty_guidance.append(cleaned_content)
            continue
        kept_lines.append(raw_line)

    cleaned_text = "\n".join(kept_lines).strip()
    merged = "\n".join(non_empty_guidance).strip()
    if merged:
        merged = merged[:PROSE_GUIDANCE_MAX_CHARS].strip()
    return cleaned_text, (merged or None), raw_guidance_lines


def merge_prose_guidance(*parts: str | None) -> str | None:
    """Merge and deduplicate optional prose guidance fragments up to ``PROSE_GUIDANCE_MAX_CHARS``."""
    unique_blocks: list[str] = []
    seen: set[str] = set()
    for part in parts:
        if not part:
            continue
        cleaned = str(part).strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        unique_blocks.append(cleaned)
    if not unique_blocks:
        return None
    merged = "\n".join(unique_blocks).strip()
    return merged[:PROSE_GUIDANCE_MAX_CHARS].strip() or None


def sanitize_prose_guidance_for_prompt(guidance: str | None) -> str:
    """Sanitize ephemeral prose guidance before injecting into Zone 4 XML."""
    if not guidance:
        return ""
    text = str(guidance).replace("\r\n", "\n").replace("\r", "\n")
    # Strip ASCII control characters while preserving tabs and newlines
    text = "".join(
        ch for ch in text if ch in ("\n", "\t") or (ord(ch) >= 32 and ord(ch) != 127)
    )
    # Neutralize XML boundary tags that could close or forge Zone 4 sections
    text = _XML_BOUNDARY_TAG_RE.sub(r"&lt;\1", text)
    lines = [line.rstrip() for line in text.split("\n")]
    collapsed: list[str] = []
    blank_run = 0
    for line in lines:
        if not line.strip():
            blank_run += 1
            if blank_run <= 1 and collapsed:
                collapsed.append("")
        else:
            blank_run = 0
            collapsed.append(line)
    result = "\n".join(collapsed).strip()
    if len(result) > PROSE_GUIDANCE_MAX_CHARS:
        result = result[:PROSE_GUIDANCE_MAX_CHARS].rstrip()
    return result


def decompose_user_message(
    raw_text: str,
    campaign_characters: list[CharacterRecord],
    present_character_ids: set[str] | None = None,
    *,
    allow_remote_mentions: bool = True,
    always_allow_character_ids: set[str] | None = None,
) -> DecomposedUserMessage:
    """Decompose raw user message into public text and character-directed whispers.

    Strictly matches line-starting `@narrator: <guidance>` (takes precedence over any
    character named 'Narrator') and `@Character Name: <content>` against campaign roster.
    Merges multiple mention lines for the same character.
    Categorizes targets as LOCAL vs REMOTE based on present_character_ids.
    When allow_remote_mentions is False, off-site @Name: lines stay in public_text unless in always_allow_character_ids.
    """
    if not raw_text or not raw_text.strip():
        return DecomposedUserMessage(raw_message=raw_text or "", public_text="")

    always_allow = always_allow_character_ids or set()

    char_lookup: dict[str, CharacterRecord] = {}
    for c in campaign_characters:
        norm_key = _normalize_name_key(c.name)
        if norm_key:
            char_lookup[norm_key] = c

    present_ids = (
        present_character_ids
        if present_character_ids is not None
        else {c.id for c in campaign_characters}
    )

    public_lines: list[str] = []
    # Dict to aggregate multiple lines per character
    whispers_dict: dict[str, CharacterWhisper] = {}
    whispers_order: list[str] = []
    guidance_raw_lines: list[str] = []
    guidance_contents: list[str] = []

    for raw_line in raw_text.splitlines():
        line = normalize_quotes(raw_line)
        narr_match = _NARRATOR_MENTION_LINE_RE.match(line)
        if narr_match:
            guidance_raw_lines.append(raw_line)
            content = narr_match.group("content").strip()
            if content:
                guidance_contents.append(content)
            continue

        match = _MENTION_LINE_RE.match(line)
        if match:
            candidate_name = _normalize_name_key(match.group("name"))
            if candidate_name == "narrator":
                guidance_raw_lines.append(raw_line)
                content = match.group("content").strip()
                if content:
                    guidance_contents.append(content)
                continue
            target_char = char_lookup.get(candidate_name)
            if target_char:
                is_local = target_char.id in present_ids
                if not is_local and not allow_remote_mentions and target_char.id not in always_allow:
                    public_lines.append(raw_line)
                    continue
                content = match.group("content").lstrip()
                speech, sensory = parse_whisper_content(content)
                scope = (
                    MentionTargetScope.LOCAL
                    if is_local
                    else MentionTargetScope.REMOTE
                )

                if target_char.id not in whispers_dict:
                    whispers_dict[target_char.id] = CharacterWhisper(
                        character_id=target_char.id,
                        character_name=target_char.name,
                        target_scope=scope,
                        raw_lines=[raw_line],
                        speech_parts=speech,
                        sensory_parts=sensory,
                    )
                    whispers_order.append(target_char.id)
                else:
                    existing = whispers_dict[target_char.id]
                    existing.raw_lines.append(raw_line)
                    existing.speech_parts.extend(speech)
                    existing.sensory_parts.extend(sensory)
                continue

        # If not matching @narrator or a known campaign character mention, line is public
        public_lines.append(raw_line)

    ordered_whispers = [whispers_dict[cid] for cid in whispers_order]
    remote_whispers = [
        w for w in ordered_whispers if w.target_scope == MentionTargetScope.REMOTE
    ]
    merged_guidance = "\n".join(guidance_contents).strip()
    if merged_guidance:
        merged_guidance = merged_guidance[:PROSE_GUIDANCE_MAX_CHARS].strip()

    return DecomposedUserMessage(
        raw_message=raw_text,
        public_text="\n".join(public_lines).strip(),
        whispers=ordered_whispers,
        whispers_by_character_id=whispers_dict,
        remote_whispers=remote_whispers,
        prose_guidance_lines=guidance_raw_lines,
        prose_guidance=merged_guidance or None,
    )


def format_overheard_remote_speech(
    decomposed: DecomposedUserMessage | None,
    *,
    remote_character_ids: set[str] | None = None,
) -> str:
    """Format quoted speech spoken aloud by the player to off-site remote comms targets.

    Local bystanders hear only the player's spoken words (never unquoted sensory cues).
    """
    if decomposed is None or not decomposed.remote_whispers:
        return ""
    lines: list[str] = []
    for rw in decomposed.remote_whispers:
        if remote_character_ids is not None and rw.character_id not in remote_character_ids:
            continue
        if not rw.speech_parts:
            continue
        speech_str = " ".join(f'"{s}"' for s in rw.speech_parts)
        lines.append(f"[Player on comms to {rw.character_name}]: {speech_str}")
    return "\n".join(lines).strip()


def filter_user_message_for_character(
    user_message: str,
    target_character_id: str,
    campaign_characters: list[CharacterRecord],
    *,
    present_character_ids: set[str] | None = None,
    remote_character_ids: set[str] | None = None,
) -> str:
    """Filter a user message for a specific character's working memory or prompt.

    - Remote-only targets receive strictly their own directed lines (never room public_text).
    - Locally present characters receive public_text, their own directed lines, and quoted
      spoken dialogue directed to remote comms targets (never unquoted remote sensory cues
      or local whispers addressed to other co-present characters).
    - When only ``remote_character_ids`` is known (history rendering), everyone else in
      ``campaign_characters`` is treated as present so remote lines decompose as comms.
    """
    eff_present_ids = present_character_ids
    if eff_present_ids is None and remote_character_ids:
        eff_present_ids = {c.id for c in campaign_characters} - set(remote_character_ids)
    decomposed = decompose_user_message(
        user_message,
        campaign_characters=campaign_characters,
        present_character_ids=eff_present_ids,
    )
    target_whisper = decomposed.whispers_by_character_id.get(target_character_id)
    is_remote_target = bool(
        (remote_character_ids is not None and target_character_id in remote_character_ids)
        or (
            present_character_ids is not None
            and target_character_id not in present_character_ids
        )
    )
    if is_remote_target:
        return "\n".join(target_whisper.raw_lines).strip() if target_whisper else ""

    retained_parts: list[str] = []
    if decomposed.public_text:
        retained_parts.append(decomposed.public_text)

    if target_whisper:
        retained_parts.extend(target_whisper.raw_lines)

    eff_remote_ids = remote_character_ids
    if eff_remote_ids is None and present_character_ids is not None:
        eff_remote_ids = {
            w.character_id
            for w in decomposed.remote_whispers
            if w.character_id not in present_character_ids
        }
    if eff_remote_ids:
        overheard = format_overheard_remote_speech(
            decomposed, remote_character_ids=eff_remote_ids
        )
        if overheard:
            retained_parts.append(overheard)

    return "\n".join(retained_parts).strip()


def sanitize_history_for_episodic_summary(
    user_message: str,
    campaign_characters: list[CharacterRecord],
) -> str:
    """Scrub private whispers from user messages before episodic compression.

    Ensures private sensory whispers do not leak into global storyline chunks.
    Retains public text and spoken dialogue in mentions, while scrubbing sensory cues.
    """
    decomposed = decompose_user_message(
        user_message,
        campaign_characters=campaign_characters,
    )
    summary_parts: list[str] = []
    if decomposed.public_text:
        summary_parts.append(decomposed.public_text)

    # Retain spoken speech (public dialogue) while dropping sensory whispers
    for whisper in decomposed.whispers:
        if whisper.speech_parts:
            speech_str = " ".join(f'"{s}"' for s in whisper.speech_parts)
            summary_parts.append(f"[{whisper.character_name}]: {speech_str}")

    return "\n".join(summary_parts).strip()


def build_full_whisper_roster(
    present_characters: Sequence[CharacterRecord] | None,
    character_name_map: Mapping[str, str] | None,
) -> list[CharacterRecord]:
    """Assemble full campaign character roster from present objects + name map for whisper filtering."""
    roster: list[CharacterRecord] = list(present_characters or [])
    seen_ids = {c.id for c in roster}
    for cid, cname in (character_name_map or {}).items():
        if not cid or not cname or cid in seen_ids or cid.startswith("__"):
            continue
        roster.append(CharacterRecord.model_construct(id=cid, name=cname))
        seen_ids.add(cid)
    return roster
