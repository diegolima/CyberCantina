"""In-world clock helpers: parsing, describing, advancing, and extracting narrative time hints."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from app.schemas.affective import MAX_TURN_ELAPSED_MINUTES_SANITY

_TIMESTAMP_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")
_CANONICAL_FORMAT = "%Y-%m-%d %H:%M"

# Maximum backwards gap we treat as "the Clerk forgot to roll the date forward" (e.g. 23:00 -> "05:00").
_ROLLOVER_WINDOW = timedelta(days=1)
_CUSTOM_CALENDAR_SUFFIX_RE = re.compile(r"\s*\(\+(\d+)m\)$")


class WaitValidationError(ValueError):
    """Curated user-facing validation error for deterministic /wait or target clock inputs."""

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


@dataclass(frozen=True, slots=True)
class WaitParseResult:
    """Result of resolving a /wait argument or target timestamp."""

    kind: Literal["relative", "absolute", "fallback", "invalid"]
    minutes: int | None = None
    target_timestamp: str | None = None
    error_message: str | None = None


def parse_world_timestamp(timestamp_str: str | None) -> datetime | None:
    """Parse a 'YYYY-MM-DD HH:MM' style timestamp; return None for custom/unparseable calendars."""
    if not timestamp_str:
        return None
    cleaned = timestamp_str.strip()
    for fmt in _TIMESTAMP_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def format_world_timestamp(dt: datetime) -> str:
    return dt.strftime(_CANONICAL_FORMAT)


def extract_world_date_label(timestamp_str: str | None) -> str:
    """Return a clean date-only label ('YYYY-MM-DD' for canonical timestamps, or time-stripped custom calendar)."""
    if not timestamp_str:
        return ""
    dt = parse_world_timestamp(timestamp_str)
    if dt is not None:
        return dt.strftime("%Y-%m-%d")
    cleaned = timestamp_str.strip()
    cleaned = re.sub(r"\s*\(\+\d+m\)$", "", cleaned)
    cleaned = re.sub(r"[\s,T]+\d{1,2}:\d{2}(?::\d{2})?$", "", cleaned)
    return cleaned.strip(" ,-") or timestamp_str.strip()


def time_of_day_label(hour: int) -> str:
    if hour < 5:
        return "late night"
    if hour < 7:
        return "dawn"
    if hour < 12:
        return "morning"
    if hour < 14:
        return "midday"
    if hour < 18:
        return "afternoon"
    if hour < 21:
        return "evening"
    return "night"


def describe_world_timestamp(timestamp_str: str) -> str:
    """Human-readable clock for prompts, e.g. '2094-11-14 23:15 (Saturday, night)'."""
    dt = parse_world_timestamp(timestamp_str)
    if dt is None:
        return timestamp_str
    return f"{format_world_timestamp(dt)} ({dt.strftime('%A')}, {time_of_day_label(dt.hour)})"


def advance_world_timestamp(timestamp_str: str, elapsed_minutes: int) -> str:
    """Advance a 'YYYY-MM-DD HH:MM' timestamp by elapsed_minutes, folding custom calendar suffixes."""
    minutes = max(0, elapsed_minutes)
    dt = parse_world_timestamp(timestamp_str)
    if dt is not None:
        return format_world_timestamp(dt + timedelta(minutes=minutes))
    cleaned = timestamp_str.rstrip()
    m = _CUSTOM_CALENDAR_SUFFIX_RE.search(cleaned)
    if m:
        base = cleaned[: m.start()].rstrip()
        total = int(m.group(1)) + minutes
        return f"{base} (+{total}m)" if total > 0 else base
    if minutes == 0:
        return timestamp_str
    return f"{timestamp_str} (+{minutes}m)"


def format_wait_duration_label(minutes: int) -> str:
    """Format a positive duration in minutes into a concise label like '1h 30m' or '2d 4h'."""
    total = max(1, int(minutes))
    days, rem = divmod(total, 1440)
    hours, mins = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if mins or not parts:
        parts.append(f"{mins}m")
    return " ".join(parts)


def resolve_turn_timestamp(
    current_timestamp: str,
    elapsed_minutes: int,
    explicit_timestamp: str | None = None,
) -> str:
    """Compute the post-turn clock.

    An explicit absolute timestamp (set by the Clerk when the turn states or implies a specific
    time) wins over elapsed_minutes, provided it does not move the clock backwards or jump past
    MAX_TURN_ELAPSED_MINUTES_SANITY. A target up to one day *earlier* than the current time is
    assumed to mean the next occurrence of that time (e.g. 'it's 5am' said at 23:00 -> 05:00 the next day).
    """
    bounded_elapsed = min(max(0, int(elapsed_minutes)), MAX_TURN_ELAPSED_MINUTES_SANITY)
    explicit = (explicit_timestamp or "").strip()
    if explicit:
        cur_dt = parse_world_timestamp(current_timestamp)
        new_dt = parse_world_timestamp(explicit)
        if cur_dt is not None and new_dt is not None:
            if new_dt < cur_dt and cur_dt - new_dt <= _ROLLOVER_WINDOW:
                new_dt += timedelta(days=1)
            if new_dt >= cur_dt:
                diff_minutes = int((new_dt - cur_dt).total_seconds() // 60)
                if diff_minutes <= MAX_TURN_ELAPSED_MINUTES_SANITY:
                    return format_world_timestamp(new_dt)
            # Large backwards jump or hallucinated multi-year typo: ignore and fall back to bounded elapsed.
        elif cur_dt is None:
            # Custom calendar: trust the Clerk's verbatim timestamp.
            return explicit
    return advance_world_timestamp(current_timestamp, bounded_elapsed)


def resolve_bounded_turn_elapsed_minutes(
    *,
    prev_timestamp: str,
    new_timestamp: str,
    clerk_elapsed_minutes: int,
    raw_turn_text: str,
    max_minutes_cap: int = MAX_TURN_ELAPSED_MINUTES_SANITY,
) -> int:
    """Compute calendar-agnostic Δt while rejecting hallucinated multi-year Clerk timestamp typos."""
    cap = max(0, int(max_minutes_cap))
    cur_dt = parse_world_timestamp(prev_timestamp)
    nxt_dt = parse_world_timestamp(new_timestamp)
    if cur_dt is not None and nxt_dt is not None:
        diff = int((nxt_dt - cur_dt).total_seconds() // 60)
        if 0 <= diff <= cap:
            return diff

    hint = extract_time_hint_minutes(raw_turn_text, prev_timestamp)
    if clerk_elapsed_minutes and int(clerk_elapsed_minutes) > 0:
        raw_dt = int(clerk_elapsed_minutes)
    elif hint is not None and hint > 0:
        raw_dt = int(hint)
    else:
        raw_dt = max(0, int(clerk_elapsed_minutes))
    return min(max(0, raw_dt), cap)


# --------------------------------------------------------------------------------------------
# Deterministic time-hint extraction (used by the offline Clerk fallback)
# --------------------------------------------------------------------------------------------

_NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "couple of": 2, "a couple of": 2, "few": 3, "a few": 3, "several": 4,
}
_UNIT_MINUTES = {"minute": 1, "min": 1, "hour": 60, "hr": 60, "day": 1440, "week": 10080}

_NAMED_TIMES = {
    "dawn": (6, 0), "sunrise": (6, 0), "daybreak": (6, 0),
    "morning": (8, 0), "noon": (12, 0), "midday": (12, 0),
    "afternoon": (15, 0), "dusk": (18, 30), "sunset": (18, 30), "nightfall": (19, 0),
    "evening": (19, 0), "night": (22, 0), "midnight": (0, 0),
}

_NUM = r"(\d+|a couple of|couple of|a few|few|several|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_UNIT = r"(minute|min|hour|hr|day|week)s?"

_HALF_HOUR_RE = re.compile(r"\bhalf an hour\b", re.I)
_RELATIVE_LATER_RE = re.compile(
    rf"\b{_NUM}\s+{_UNIT}\s+(?:later|pass(?:es|ed)?|go(?:es)? by|went by|elapse[sd]?)\b", re.I
)
_RELATIVE_FOR_RE = re.compile(
    rf"\b(?:for|after|another|in)\s+(?:about\s+|around\s+|roughly\s+)?{_NUM}\s+{_UNIT}\b", re.I
)
_CLOCK_12H_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?|o'?clock)(?![a-z])", re.I)
_CLOCK_24H_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_OVERNIGHT_RE = re.compile(
    r"\b(?:through the night|all night|overnight|sleep(?:s|ing)? (?:in|till morning|until morning)|"
    r"slept (?:in|till morning|until morning))\b",
    re.I,
)
_NEXT_DAY_RE = re.compile(r"\b(?:the )?(?:next|following) day\b", re.I)
_NAMED_TIME_RE = re.compile(
    r"\b(next|following|until|till|til|by|wait(?:s|ed|ing)? (?:for|until)|it'?s|it is|now|comes?|came|arrives?|arrived|at)\s+"
    r"(?:the\s+)?(dawn|sunrise|daybreak|morning|noon|midday|afternoon|evening|dusk|sunset|nightfall|midnight|night)\b",
    re.I,
)


def _num_value(token: str) -> int:
    token = token.lower().strip()
    if token.isdigit():
        return int(token)
    return _NUMBER_WORDS.get(token, 1)


def _minutes_until(cur: datetime, hour: int, minute: int, *, force_next_day: bool = False) -> int:
    target = cur.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if force_next_day or target <= cur:
        target += timedelta(days=1)
    return int((target - cur).total_seconds() // 60)


def extract_time_hint_minutes(text: str, current_timestamp: str) -> int | None:
    """Return minutes to advance the clock if `text` contains an explicit time cue, else None.

    Recognizes clock times ('it's 5am', 'at 17:30'), named times ('until morning', 'next dawn'),
    overnight cues ('slept through the night'), and relative spans ('two hours later',
    'wait for 20 minutes', 'half an hour'). Absolute cues require a parseable current timestamp.
    """
    if not text:
        return None
    cur = parse_world_timestamp(current_timestamp)

    # 1. Absolute clock time
    if cur is not None:
        m = _CLOCK_12H_RE.search(text)
        if m:
            hour = int(m.group(1))
            minute = int(m.group(2) or 0)
            suffix = m.group(3).lower().replace(".", "")
            if 1 <= hour <= 12 and minute < 60:
                if suffix.startswith("p") and hour != 12:
                    hour += 12
                elif suffix.startswith("a") and hour == 12:
                    hour = 0
                elif suffix.startswith("o"):
                    # "5 o'clock": pick the next occurrence of either AM or PM
                    am = _minutes_until(cur, hour % 12, minute)
                    pm = _minutes_until(cur, hour % 12 + 12, minute)
                    return min(am, pm)
                return _minutes_until(cur, hour, minute)
        m = _CLOCK_24H_RE.search(text)
        if m:
            return _minutes_until(cur, int(m.group(1)), int(m.group(2)))

        # 2. Named times of day
        m = _NAMED_TIME_RE.search(text)
        if m:
            cue = m.group(1).lower()
            hour, minute = _NAMED_TIMES[m.group(2).lower()]
            force_next = cue in {"next", "following"} and m.group(2).lower() != "midnight"
            return _minutes_until(cur, hour, minute, force_next_day=force_next)

        # 3. Overnight cues -> next morning
        if _OVERNIGHT_RE.search(text):
            return _minutes_until(cur, 8, 0)

    # 4. Relative spans
    if _NEXT_DAY_RE.search(text):
        return 1440
    if _HALF_HOUR_RE.search(text):
        return 30
    for regex in (_RELATIVE_LATER_RE, _RELATIVE_FOR_RE):
        m = regex.search(text)
        if m:
            unit = m.group(2).lower()
            return _num_value(m.group(1)) * _UNIT_MINUTES[unit]
    return None


# --------------------------------------------------------------------------------------------
# Anchored /wait interval parser & target timestamp validation
# --------------------------------------------------------------------------------------------

_WAIT_PREFIX_RE = re.compile(r"^(?:wait(?:\s+for)?)\s+(\S[\s\S]*)$", re.I)
_REL_LEAD_RE = re.compile(
    r"^(?:for\s+(?:about|around|roughly)\s+|(?:for|about|around|roughly)\s+)(\S[\s\S]*)$",
    re.I,
)
_ABS_LEAD_RE = re.compile(r"^(?:until|till|til|to|by)\s+(?:the\s+)?(\S[\s\S]*)$", re.I)
_ABS_DAY_LEAD_RE = re.compile(
    r"^(tomorrow|the\s+next\s+day|next\s+day|next|following)\s+(?:the\s+)?(\S[\s\S]*)$",
    re.I,
)
_FULL_CANONICAL_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?$"
)
_EXACT_CLOCK_24H_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_EXACT_CLOCK_12H_RE = re.compile(
    r"^(\d{1,2})(?::([0-5]\d))?\s*(a\.?m\.?|p\.?m\.?|o'?clock)$", re.I
)
_EXACT_OVERNIGHT_RE = re.compile(r"^(?:through the night|all night|overnight)$", re.I)
_WAIT_WORD_SPAN_RE = re.compile(
    r"^(zero|a\s+couple\s+of|couple\s+of|a\s+couple|couple|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+"
    r"(minutes?|mins?|hours?|hrs?|days?|weeks?)$",
    re.I,
)
_WAIT_SEG_RE = re.compile(
    r"(-?\d+(?:\.\d+)?)\s*(weeks?|wks?|w|days?|d|hours?|hrs?|h|minutes?|mins?|m)(?![a-zA-Z])",
    re.I,
)
_WAIT_SEP_RE = re.compile(r"(?:,\s*(?:and\s+)?|\s+and\s+|\s+)", re.I)

_WAIT_IDIOM_MINUTES = {
    "half an hour": 30,
    "half hour": 30,
    "half-hour": 30,
    "a quarter of an hour": 15,
    "quarter of an hour": 15,
    "quarter hour": 15,
    "quarter-hour": 15,
    "half a day": 720,
    "half day": 720,
    "an hour": 60,
    "a hour": 60,
    "a minute": 1,
    "a day": 1440,
    "a week": 10080,
}

_WAIT_WORD_VALUES = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "couple": 2,
    "a couple": 2,
    "couple of": 2,
    "a couple of": 2,
}

_WAIT_UNIT_INFO = {
    "m": ("m", 1),
    "min": ("m", 1),
    "mins": ("m", 1),
    "minute": ("m", 1),
    "minutes": ("m", 1),
    "h": ("h", 60),
    "hr": ("h", 60),
    "hrs": ("h", 60),
    "hour": ("h", 60),
    "hours": ("h", 60),
    "d": ("d", 1440),
    "day": ("d", 1440),
    "days": ("d", 1440),
    "w": ("w", 10080),
    "wk": ("w", 10080),
    "wks": ("w", 10080),
    "week": ("w", 10080),
    "weeks": ("w", 10080),
}


def resolve_target_timestamp_minutes(
    target_timestamp: str, current_timestamp: str | None
) -> WaitParseResult:
    """Validate an explicit canonical target timestamp against `current_timestamp`."""
    cur_dt = parse_world_timestamp(current_timestamp)
    if cur_dt is None:
        return WaitParseResult(
            kind="invalid",
            error_message="Target timestamp requires a canonical YYYY-MM-DD HH:MM world clock.",
        )
    target_dt = parse_world_timestamp(target_timestamp)
    if target_dt is None:
        return WaitParseResult(
            kind="invalid",
            error_message="Target timestamp must be in YYYY-MM-DD HH:MM format.",
        )
    delta = int((target_dt - cur_dt).total_seconds() // 60)
    if delta <= 0:
        return WaitParseResult(
            kind="invalid",
            error_message="Target time must be later than the current world clock.",
        )
    if delta > MAX_TURN_ELAPSED_MINUTES_SANITY:
        return WaitParseResult(
            kind="invalid",
            error_message=f"Wait duration cannot exceed 30 days ({MAX_TURN_ELAPSED_MINUTES_SANITY:,} minutes).",
        )
    return WaitParseResult(
        kind="absolute",
        minutes=delta,
        target_timestamp=format_world_timestamp(target_dt),
    )


def _validate_wait_minutes(
    minutes: int,
    *,
    kind: Literal["relative", "absolute"],
    cur_dt: datetime | None,
) -> WaitParseResult:
    if minutes <= 0:
        return WaitParseResult(
            kind="invalid",
            error_message="Wait duration must be at least 1 minute.",
        )
    if minutes > MAX_TURN_ELAPSED_MINUTES_SANITY:
        return WaitParseResult(
            kind="invalid",
            error_message=f"Wait duration cannot exceed 30 days ({MAX_TURN_ELAPSED_MINUTES_SANITY:,} minutes).",
        )
    target_ts = (
        format_world_timestamp(cur_dt + timedelta(minutes=minutes))
        if cur_dt is not None
        else None
    )
    return WaitParseResult(kind=kind, minutes=minutes, target_timestamp=target_ts)


def _parse_anchored_relative_wait(text: str, cur_dt: datetime | None) -> WaitParseResult | None:
    candidate = text.strip()
    m_lead = _REL_LEAD_RE.match(candidate)
    if m_lead:
        candidate = m_lead.group(1).strip()

    low = " ".join(candidate.lower().split())
    if low in _WAIT_IDIOM_MINUTES:
        return _validate_wait_minutes(_WAIT_IDIOM_MINUTES[low], kind="relative", cur_dt=cur_dt)

    m_word = _WAIT_WORD_SPAN_RE.fullmatch(low)
    if m_word:
        word_tok = " ".join(m_word.group(1).split())
        unit_tok = m_word.group(2)
        qty = _WAIT_WORD_VALUES.get(word_tok)
        unit_info = _WAIT_UNIT_INFO.get(unit_tok)
        if qty is not None and unit_info is not None:
            return _validate_wait_minutes(qty * unit_info[1], kind="relative", cur_dt=cur_dt)

    # Sequential linear scan for single or compound numeric spans like '1h 30m' or '1.5h'.
    pos = 0
    total_minutes = 0.0
    seen_buckets: set[str] = set()
    has_negative = False
    n = len(candidate)
    while pos < n:
        seg = _WAIT_SEG_RE.match(candidate, pos)
        if seg is None:
            return None
        val = float(seg.group(1))
        bucket, mult = _WAIT_UNIT_INFO[seg.group(2).lower()]
        if bucket in seen_buckets:
            return None
        seen_buckets.add(bucket)
        if val < 0:
            has_negative = True
        total_minutes += val * mult
        pos = seg.end()
        if pos >= n:
            break
        sep = _WAIT_SEP_RE.match(candidate, pos)
        if sep is not None:
            pos = sep.end()
            if pos >= n:
                return None
        elif not candidate[pos].isdigit():
            return None

    if not seen_buckets:
        return None
    if has_negative or not math.isfinite(total_minutes) or total_minutes <= 0:
        if not math.isfinite(total_minutes) or total_minutes > MAX_TURN_ELAPSED_MINUTES_SANITY:
            return WaitParseResult(
                kind="invalid",
                error_message="Wait duration cannot exceed 30 days (43,200 minutes).",
            )
        return WaitParseResult(
            kind="invalid",
            error_message="Wait duration must be at least 1 minute.",
        )
    if total_minutes > MAX_TURN_ELAPSED_MINUTES_SANITY:
        return WaitParseResult(
            kind="invalid",
            error_message="Wait duration cannot exceed 30 days (43,200 minutes).",
        )
    return _validate_wait_minutes(int(round(total_minutes)), kind="relative", cur_dt=cur_dt)


def _parse_anchored_absolute_wait(text: str, cur_dt: datetime | None) -> WaitParseResult | None:
    if cur_dt is None:
        return None
    candidate = " ".join(text.strip().split())
    m_lead = _ABS_LEAD_RE.match(candidate)
    if m_lead:
        candidate = m_lead.group(1).strip()

    if _FULL_CANONICAL_TS_RE.fullmatch(candidate):
        return resolve_target_timestamp_minutes(candidate, format_world_timestamp(cur_dt))

    if _EXACT_OVERNIGHT_RE.fullmatch(candidate):
        delta = _minutes_until(cur_dt, 8, 0)
        return _validate_wait_minutes(delta, kind="absolute", cur_dt=cur_dt)

    force_next_day = False
    is_next_keyword = False
    m_day = _ABS_DAY_LEAD_RE.match(candidate)
    if m_day:
        day_kw = " ".join(m_day.group(1).lower().split())
        candidate = m_day.group(2).strip()
        is_next_keyword = day_kw in {"next", "following"}
        force_next_day = day_kw in {"tomorrow", "the next day", "next day"}

    m_24 = _EXACT_CLOCK_24H_RE.fullmatch(candidate)
    if m_24 and not is_next_keyword:
        hour, minute = int(m_24.group(1)), int(m_24.group(2))
        if not force_next_day and hour == cur_dt.hour and minute == cur_dt.minute:
            return WaitParseResult(
                kind="invalid",
                error_message="Target time matches the current clock. Add 'tomorrow' or pick a later time.",
            )
        delta = _minutes_until(cur_dt, hour, minute, force_next_day=force_next_day)
        return _validate_wait_minutes(delta, kind="absolute", cur_dt=cur_dt)

    m_12 = _EXACT_CLOCK_12H_RE.fullmatch(candidate)
    if m_12 and not is_next_keyword:
        hour = int(m_12.group(1))
        minute = int(m_12.group(2) or 0)
        suffix = m_12.group(3).lower().replace(".", "")
        if not (1 <= hour <= 12 and minute < 60):
            return None
        if suffix.startswith("o"):
            am = _minutes_until(cur_dt, hour % 12, minute, force_next_day=force_next_day)
            pm = _minutes_until(cur_dt, hour % 12 + 12, minute, force_next_day=force_next_day)
            return _validate_wait_minutes(min(am, pm), kind="absolute", cur_dt=cur_dt)
        h24 = hour
        if suffix.startswith("p") and hour != 12:
            h24 += 12
        elif suffix.startswith("a") and hour == 12:
            h24 = 0
        if not force_next_day and h24 == cur_dt.hour and minute == cur_dt.minute:
            return WaitParseResult(
                kind="invalid",
                error_message="Target time matches the current clock. Add 'tomorrow' or pick a later time.",
            )
        delta = _minutes_until(cur_dt, h24, minute, force_next_day=force_next_day)
        return _validate_wait_minutes(delta, kind="absolute", cur_dt=cur_dt)

    low = candidate.lower()
    if low in _NAMED_TIMES:
        hour, minute = _NAMED_TIMES[low]
        eff_force_next = force_next_day or (is_next_keyword and low != "midnight")
        if not eff_force_next and hour == cur_dt.hour and minute == cur_dt.minute:
            return WaitParseResult(
                kind="invalid",
                error_message="Target time matches the current clock. Add 'tomorrow' or pick a later time.",
            )
        delta = _minutes_until(cur_dt, hour, minute, force_next_day=eff_force_next)
        return _validate_wait_minutes(delta, kind="absolute", cur_dt=cur_dt)

    return None


def parse_wait_interval_minutes(
    raw_arg: str | None, current_timestamp: str | None
) -> WaitParseResult:
    """Parse an anchored /wait duration or target time; return 'fallback' when Clerk should decide."""
    cleaned = (raw_arg or "").strip().rstrip(".!").strip()
    if not cleaned or cleaned.lower() in {"wait", "wait for"}:
        return WaitParseResult(kind="fallback")
    m_wait = _WAIT_PREFIX_RE.match(cleaned)
    if m_wait:
        cleaned = m_wait.group(1).strip()
    if not cleaned:
        return WaitParseResult(kind="fallback")

    cur_dt = parse_world_timestamp(current_timestamp)
    rel_res = _parse_anchored_relative_wait(cleaned, cur_dt)
    if rel_res is not None:
        return rel_res
    abs_res = _parse_anchored_absolute_wait(cleaned, cur_dt)
    if abs_res is not None:
        return abs_res
    return WaitParseResult(kind="fallback")


_SPELLED_HOUR_WORDS = frozenset(
    {
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
    }
)
_CLOCK_HOUR_DIGITS = frozenset({str(h) for h in range(1, 13)})
_FRACTIONAL_HOUR_TARGETS = (
    _SPELLED_HOUR_WORDS | _CLOCK_HOUR_DIGITS | frozenset({"noon", "midnight"})
)
_SINGLE_MINUTE_WORDS = frozenset({"ten", "fifteen", "twenty", "thirty", "forty", "fifty"})
_ONES_MINUTE_WORDS = frozenset(
    {"one", "two", "three", "four", "five", "six", "seven", "eight", "nine"}
)
_OH_MINUTE_WORDS = frozenset({"oh", "o"})


def _is_tight_clock_sep(gap: str) -> bool:
    return bool(gap) and all(ch in " \t-" for ch in gap)


def has_spelled_clock_time(text: str) -> bool:
    """Linear O(n) single-pass check for spelled-out or dotted clock times."""
    raw = (text or "").lower().replace("\u2019", "'")
    if not raw:
        return False

    tokens: list[tuple[str, str]] = []
    pos = 0
    n_raw = len(raw)
    prev_end = 0
    while pos < n_raw:
        ch = raw[pos]
        if ("a" <= ch <= "z") or ("0" <= ch <= "9") or ch == "'":
            start = pos
            pos += 1
            while pos < n_raw:
                c2 = raw[pos]
                if ("a" <= c2 <= "z") or ("0" <= c2 <= "9") or c2 == "'":
                    pos += 1
                else:
                    break
            word = raw[start:pos].strip("'")
            if word:
                tokens.append((word, raw[prev_end:start]))
                prev_end = pos
        else:
            pos += 1

    n = len(tokens)
    for i, (word, _) in enumerate(tokens):
        if word == "o'clock":
            return True
        if word in _SPELLED_HOUR_WORDS and i + 1 < n and _is_tight_clock_sep(tokens[i + 1][1]):
            nxt = tokens[i + 1][0]
            if nxt in _SINGLE_MINUTE_WORDS:
                if (
                    i + 2 < n
                    and tokens[i + 2][1] == "-"
                    and tokens[i + 2][0] not in _ONES_MINUTE_WORDS
                ):
                    continue
                return True
            if (
                nxt in _OH_MINUTE_WORDS
                and i + 2 < n
                and _is_tight_clock_sep(tokens[i + 2][1])
                and tokens[i + 2][0] in _ONES_MINUTE_WORDS
            ):
                return True
        if (
            word in ("half", "quarter")
            and i + 2 < n
            and _is_tight_clock_sep(tokens[i + 1][1])
            and _is_tight_clock_sep(tokens[i + 2][1])
        ):
            prep = tokens[i + 1][0]
            target = tokens[i + 2][0]
            if word == "half" and prep == "past" and target in _FRACTIONAL_HOUR_TARGETS:
                return True
            if (
                word == "quarter"
                and prep in ("past", "to", "til", "till", "of")
                and target in _FRACTIONAL_HOUR_TARGETS
            ):
                return True
        if (
            word in _SPELLED_HOUR_WORDS
            and i + 1 < n
            and _is_tight_clock_sep(tokens[i + 1][1])
            and tokens[i + 1][0] in ("am", "pm")
        ):
            return True
        if (
            word in (_SPELLED_HOUR_WORDS | _CLOCK_HOUR_DIGITS)
            and i + 2 < n
            and _is_tight_clock_sep(tokens[i + 1][1])
            and tokens[i + 1][0] in ("a", "p")
            and tokens[i + 2][1] == "."
            and tokens[i + 2][0] == "m"
        ):
            return True
        if (
            len(word) >= 2
            and word[:-1] in _CLOCK_HOUR_DIGITS
            and word[-1] in ("a", "p")
            and i + 1 < n
            and tokens[i + 1][1] == "."
            and tokens[i + 1][0] == "m"
        ):
            return True
    return False
