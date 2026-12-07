"""Pure stdlib helpers for lore `event_timestamp` normalization, formatting, and prefix cleanup."""

from __future__ import annotations

from datetime import date, datetime
import re
from typing import Any

MAX_LORE_EVENT_TIMESTAMP_LENGTH = 64

_CANONICAL_TIMESTAMP_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
)
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CUSTOM_CALENDAR_SUFFIX_RE = re.compile(r"\s*\(\+\d+m\)$")
_TRAILING_TIME_RE = re.compile(r"[\s,T]+\d{1,2}:\d{2}(?::\d{2})?$")


def normalize_lore_event_timestamp(value: Any, *, strict: bool = True) -> str | None:
    """Normalize an optional lore `event_timestamp` string (blank -> None, clamped or rejected at 64 chars)."""
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    cleaned = " ".join(value.split()).strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_LORE_EVENT_TIMESTAMP_LENGTH:
        if strict:
            raise ValueError(
                f"Lore event timestamp must be at most {MAX_LORE_EVENT_TIMESTAMP_LENGTH} characters."
            )
        return cleaned[:MAX_LORE_EVENT_TIMESTAMP_LENGTH].strip() or None
    return cleaned


def parse_lore_canonical_timestamp(timestamp_str: str | None) -> datetime | None:
    """Parse a canonical `YYYY-MM-DD HH:MM` (or ISO) timestamp; return None for date-only/custom."""
    if not timestamp_str:
        return None
    cleaned = timestamp_str.strip()
    for fmt in _CANONICAL_TIMESTAMP_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def parse_lore_date_only(timestamp_str: str | None) -> date | None:
    """Parse a strict `YYYY-MM-DD` date-only string; return None otherwise."""
    if not timestamp_str:
        return None
    cleaned = timestamp_str.strip()
    if not _DATE_ONLY_RE.match(cleaned):
        return None
    try:
        return date.fromisoformat(cleaned)
    except ValueError:
        return None


def extract_lore_date_label(event_timestamp: str | None) -> str:
    """Extract a concise display date label from `event_timestamp` (canonical or custom calendar)."""
    if not event_timestamp:
        return ""
    cleaned = event_timestamp.strip()
    if not cleaned:
        return ""
    dt = parse_lore_canonical_timestamp(cleaned)
    if dt is not None:
        return dt.strftime("%Y-%m-%d")
    d_only = parse_lore_date_only(cleaned)
    if d_only is not None:
        return d_only.isoformat()
    cleaned = _CUSTOM_CALENDAR_SUFFIX_RE.sub("", cleaned)
    cleaned = _TRAILING_TIME_RE.sub("", cleaned)
    return cleaned.strip(" ,-") or event_timestamp.strip()


def format_lore_display_title(title: str, category: str, event_timestamp: str | None) -> str:
    """Append `[date_label]` to `history` lore titles when `event_timestamp` is present."""
    clean_title = (title or "").strip()
    if category != "history" or not event_timestamp:
        return clean_title
    label = extract_lore_date_label(event_timestamp)
    if not label:
        return clean_title
    return f"{clean_title} [{label}]"


def format_scoped_lore_prompt_lines(lore_nodes: Any, indent: str = "      ") -> str:
    """Format location or container lore entries into Zone 4 XML list lines with history dates."""
    return "\n".join(
        f"{indent}- [{'SECRET — DISCOVERED' if ln.category == 'secret' else ln.category.upper()}] "
        f"{format_lore_display_title(ln.title, ln.category, getattr(ln, 'event_timestamp', None))}: {ln.content}"
        for ln in lore_nodes
    )


def strip_legacy_major_event_date_prefix(
    title: str,
    known_date_label: str | None = None,
) -> tuple[str | None, str]:
    """Linear-time split of a legacy `'<date> - <title>'` prefix; returns `(prefix, clean_title)`."""
    clean_title = (title or "").strip()
    sep_idx = clean_title.find(" - ")
    if sep_idx <= 0:
        return None, clean_title
    prefix = clean_title[:sep_idx].strip()
    remainder = clean_title[sep_idx + 3 :].strip()
    if not prefix or not remainder:
        return None, clean_title

    norm_known = (known_date_label or "").strip()
    is_date_prefix = bool(
        parse_lore_date_only(prefix) is not None
        or parse_lore_canonical_timestamp(prefix) is not None
        or (norm_known and prefix.lower() == norm_known.lower())
    )
    if not is_date_prefix:
        return None, clean_title
    return prefix, remainder
