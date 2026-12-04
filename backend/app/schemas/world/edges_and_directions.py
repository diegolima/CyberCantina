"""Edge distance, speed, compass direction, and lore-category normalizers."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from typing import Any, Final, Literal, TYPE_CHECKING

from app.schemas.character import sanitize_character_markup

if TYPE_CHECKING:
    from app.schemas.world.entities import LocationEdge


WALKING_METERS_PER_MINUTE: Final[int] = 70


MAX_EDGE_DISTANCE_METERS: Final[int] = 100_000_000


DEFAULT_INTERIOR_DISTANCE_METERS: Final[int] = 20


DEFAULT_EXTERIOR_DISTANCE_METERS: Final[int] = 100


DEFAULT_FALLBACK_DISTANCE_METERS: Final[int] = 50


MIN_EDGE_SPEED_MODIFIER: Final[float] = 0.05


MAX_EDGE_SPEED_MODIFIER: Final[float] = 100.0


DEFAULT_EDGE_SPEED_MODIFIER: Final[float] = 1.0


MAX_EDGE_OBSTACLES: Final[int] = 6


MAX_EDGE_OBSTACLE_LENGTH: Final[int] = 48


MAX_EDGE_TRAVEL_MODE_LENGTH: Final[int] = 40


def coerce_edge_distance_meters(
    value: Any,
    *,
    fallback: int = DEFAULT_FALLBACK_DISTANCE_METERS,
) -> int:
    """Coerce a raw distance value into a bounded positive integer meter count."""
    if value is None or isinstance(value, bool):
        return max(1, min(MAX_EDGE_DISTANCE_METERS, int(fallback)))
    try:
        if isinstance(value, str):
            raw = value.strip().lower()
            if not raw:
                return max(1, min(MAX_EDGE_DISTANCE_METERS, int(fallback)))
            if raw.endswith("km"):
                parsed = float(raw[:-2].strip()) * 1000.0
            elif raw.endswith("k"):
                parsed = float(raw[:-1].strip()) * 1000.0
            elif raw.endswith("m"):
                parsed = float(raw[:-1].strip())
            else:
                parsed = float(raw)
        else:
            parsed = float(value)
    except (TypeError, ValueError):
        return max(1, min(MAX_EDGE_DISTANCE_METERS, int(fallback)))
    if not (parsed == parsed) or parsed == float("inf") or parsed == float("-inf"):
        return max(1, min(MAX_EDGE_DISTANCE_METERS, int(fallback)))
    return max(1, min(MAX_EDGE_DISTANCE_METERS, int(round(parsed))))


def resolve_legacy_edge_distance_meters(
    data: Any,
    *,
    fallback: int = DEFAULT_FALLBACK_DISTANCE_METERS,
) -> Any:
    """Normalize dict payloads carrying `distance_meters` or legacy `travel_minutes`."""
    if not isinstance(data, dict):
        return data
    out = dict(data)
    raw_dist = out.get("distance_meters")
    if raw_dist is not None and not (isinstance(raw_dist, str) and not raw_dist.strip()):
        out["distance_meters"] = coerce_edge_distance_meters(raw_dist, fallback=fallback)
        out.pop("travel_minutes", None)
        return out
    if "travel_minutes" in out and out.get("travel_minutes") is not None:
        raw_min = out.pop("travel_minutes")
        try:
            minutes = float(raw_min)
            if not (minutes == minutes) or minutes == float("inf") or minutes == float("-inf"):
                meters = fallback
            else:
                meters = max(1, int(round(minutes * WALKING_METERS_PER_MINUTE)))
        except (TypeError, ValueError):
            meters = fallback
        out["distance_meters"] = max(1, min(MAX_EDGE_DISTANCE_METERS, meters))
        return out
    out.pop("travel_minutes", None)
    if "distance_meters" in out:
        out["distance_meters"] = max(1, min(MAX_EDGE_DISTANCE_METERS, int(fallback)))
    return out


def extract_edge_distance_meters(
    edge: dict[str, Any],
    *,
    fallback: int = DEFAULT_FALLBACK_DISTANCE_METERS,
) -> int:
    """Resolve `distance_meters` from a dict, converting legacy `travel_minutes` (* 70) once."""
    normalized = resolve_legacy_edge_distance_meters(edge, fallback=fallback)
    return coerce_edge_distance_meters(
        normalized.get("distance_meters"), fallback=fallback
    )


def normalize_edge_speed_modifier(
    raw: Any,
    *,
    fallback: float = DEFAULT_EDGE_SPEED_MODIFIER,
) -> float:
    """Clamp a link speed multiplier into `[0.05, 100.0]`, falling back to `1.0`."""
    safe_fallback = max(
        MIN_EDGE_SPEED_MODIFIER, min(MAX_EDGE_SPEED_MODIFIER, float(fallback))
    )
    if raw is None or isinstance(raw, bool):
        return round(safe_fallback, 4)
    try:
        parsed = float(raw)
    except (TypeError, ValueError):
        return round(safe_fallback, 4)
    if (
        not (parsed == parsed)
        or parsed == float("inf")
        or parsed == float("-inf")
        or parsed <= 0.0
    ):
        return round(safe_fallback, 4)
    return round(
        max(MIN_EDGE_SPEED_MODIFIER, min(MAX_EDGE_SPEED_MODIFIER, parsed)), 4
    )


def normalize_edge_travel_mode(raw: Any) -> str | None:
    """Sanitize an optional link travel mode label (max 40 chars, None if blank)."""
    if raw is None or isinstance(raw, bool):
        return None
    cleaned = sanitize_character_markup(
        str(raw), preserve_italics=False, single_line=True
    )[:MAX_EDGE_TRAVEL_MODE_LENGTH].strip()
    return cleaned or None


def normalize_edge_obstacles(raw: Any) -> list[str]:
    """Sanitize, deduplicate case-insensitively, and cap link obstacle chips (max 6)."""
    if raw is None:
        return []
    if isinstance(raw, str):
        items: Sequence[Any] = [part for part in raw.split(",")]
    elif isinstance(raw, (list, tuple, set)):
        items = list(raw)
    else:
        return []

    cleaned: list[str] = []
    seen_lower: set[str] = set()
    for item in items:
        if item is None or isinstance(item, bool):
            continue
        chip = sanitize_character_markup(
            str(item), preserve_italics=False, single_line=True
        )[:MAX_EDGE_OBSTACLE_LENGTH].strip()
        if not chip:
            continue
        low = chip.casefold()
        if low in seen_lower:
            continue
        seen_lower.add(low)
        cleaned.append(chip)
        if len(cleaned) >= MAX_EDGE_OBSTACLES:
            break
    return cleaned


EdgeDistanceMode = Literal["flexible", "locked", "non_euclidean"]


VALID_EDGE_DISTANCE_MODES: frozenset[str] = frozenset(
    {"flexible", "locked", "non_euclidean"}
)


def normalize_edge_distance_mode(raw: Any) -> EdgeDistanceMode:
    """Normalize an edge distance rule into `flexible`, `locked`, or `non_euclidean`."""
    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        if cleaned in VALID_EDGE_DISTANCE_MODES:
            return cleaned  # type: ignore[return-value]
    return "flexible"


def normalize_edge_is_vertical(raw: Any) -> bool:
    """Normalize an edge vertical-transition flag into a strict boolean."""
    if raw is None or isinstance(raw, bool):
        return bool(raw)
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        return raw.strip().lower() in {"1", "true", "yes"}
    return False


def resolve_legacy_edge_flags(data: Any) -> Any:
    """Normalize first-class link properties and map legacy `is_locked_or_hidden` -> `is_blocked`."""
    if not isinstance(data, dict):
        return data
    out = dict(data)
    if "speed_modifier" in out:
        out["speed_modifier"] = normalize_edge_speed_modifier(out.get("speed_modifier"))
    if "travel_mode" in out:
        out["travel_mode"] = normalize_edge_travel_mode(out.get("travel_mode"))
    if "obstacles" in out:
        out["obstacles"] = normalize_edge_obstacles(out.get("obstacles"))
    elif "obstacles_json" in out:
        raw_obs_json = out.get("obstacles_json")
        if isinstance(raw_obs_json, str):
            try:
                parsed_obs = json.loads(raw_obs_json or "[]")
            except Exception:
                parsed_obs = []
        else:
            parsed_obs = raw_obs_json
        out["obstacles"] = normalize_edge_obstacles(parsed_obs)

    has_legacy = "is_locked_or_hidden" in out
    legacy_val = out.pop("is_locked_or_hidden", None)
    if has_legacy and "is_blocked" not in out and "is_secret" not in out:
        out["is_blocked"] = bool(legacy_val)
        out["is_secret"] = False

    if out.get("is_blocked") is None:
        out["is_blocked"] = False
    else:
        out["is_blocked"] = bool(out["is_blocked"])
    if out.get("is_secret") is None:
        out["is_secret"] = False
    else:
        out["is_secret"] = bool(out["is_secret"])
    out["distance_mode"] = normalize_edge_distance_mode(out.get("distance_mode"))
    out["is_vertical"] = normalize_edge_is_vertical(out.get("is_vertical"))
    return out


def extract_edge_link_fields(
    edge: dict[str, Any],
) -> tuple[float, str | None, list[str], bool, bool]:
    """Extract normalized `(speed_modifier, travel_mode, obstacles, is_blocked, is_secret)` from raw dicts."""
    normalized = resolve_legacy_edge_flags(edge)
    return (
        normalize_edge_speed_modifier(normalized.get("speed_modifier")),
        normalize_edge_travel_mode(normalized.get("travel_mode")),
        normalize_edge_obstacles(normalized.get("obstacles")),
        bool(normalized.get("is_blocked", False)),
        bool(normalized.get("is_secret", False)),
    )


def extract_edge_consistency_fields(
    edge: dict[str, Any],
) -> tuple[EdgeDistanceMode, bool]:
    """Extract normalized `(distance_mode, is_vertical)` from raw dicts."""
    normalized = resolve_legacy_edge_flags(edge)
    return (
        normalize_edge_distance_mode(normalized.get("distance_mode")),
        normalize_edge_is_vertical(normalized.get("is_vertical")),
    )


def canonical_edge_pair_key(from_location_id: str, to_location_id: str) -> tuple[str, str]:
    """Return canonical unordered endpoint pair `(min_id, max_id)` for bidirectional link matching."""
    return (
        (from_location_id, to_location_id)
        if from_location_id <= to_location_id
        else (to_location_id, from_location_id)
    )


def resolve_revealed_edge_pairs(
    edges: Iterable["LocationEdge"],
    revealed_edge_ids: Iterable[str],
) -> set[tuple[str, str]]:
    """Derive canonical endpoint pairs for any edge whose ID is in `revealed_edge_ids`."""
    id_set = {str(eid) for eid in revealed_edge_ids if eid}
    if not id_set:
        return set()
    return {
        canonical_edge_pair_key(edge.from_location_id, edge.to_location_id)
        for edge in edges
        if edge.id in id_set
    }


def is_edge_revealed(
    edge_id: str,
    from_location_id: str,
    to_location_id: str,
    revealed_ids: set[str],
    revealed_pairs: set[tuple[str, str]],
) -> bool:
    """Return True when an edge is revealed directly by ID or symmetrically by endpoint pair."""
    return (
        edge_id in revealed_ids
        or canonical_edge_pair_key(from_location_id, to_location_id) in revealed_pairs
    )


def derive_travel_minutes(
    distance_meters: int,
    speed_modifier: float = DEFAULT_EDGE_SPEED_MODIFIER,
) -> int:
    """Derive rounded integer travel minutes from meters and speed_modifier (min 1)."""
    safe_meters = max(1, int(distance_meters))
    safe_mod = normalize_edge_speed_modifier(speed_modifier)
    return max(1, int(safe_meters / (WALKING_METERS_PER_MINUTE * safe_mod) + 0.5))


def derive_walking_minutes(distance_meters: int) -> int:
    """Derive rounded integer walking minutes from meters at 70 m/min (min 1)."""
    return derive_travel_minutes(distance_meters, DEFAULT_EDGE_SPEED_MODIFIER)


def format_distance_meters(distance_meters: int) -> str:
    """Format meters compactly (`350m`, `1.4km`, `2km`, `125km`)."""
    safe_meters = max(1, int(distance_meters))
    if safe_meters < 1000:
        return f"{safe_meters}m"
    if safe_meters < 100_000:
        km = round(safe_meters / 1000.0, 1)
        if km.is_integer():
            return f"{int(km)}km"
        return f"{km:.1f}km"
    return f"{int(round(safe_meters / 1000.0))}km"


def format_travel_duration(
    distance_meters: int,
    speed_modifier: float = DEFAULT_EDGE_SPEED_MODIFIER,
) -> str:
    """Format speed-adjusted travel duration (`< 1 min`, `~5 min`, `~1h 15min`)."""
    safe_meters = max(1, int(distance_meters))
    safe_mod = normalize_edge_speed_modifier(speed_modifier)
    if (safe_meters / (WALKING_METERS_PER_MINUTE * safe_mod)) < 0.5:
        return "< 1 min"
    mins = derive_travel_minutes(safe_meters, safe_mod)
    if mins < 60:
        return f"~{mins} min"
    hours, rem = divmod(mins, 60)
    if rem == 0:
        return f"~{hours}h"
    return f"~{hours}h {rem}min"


def format_walking_duration(distance_meters: int) -> str:
    """Format canonical walking duration (`< 1 min`, `~5 min`, `~1h 15min`)."""
    return format_travel_duration(distance_meters, DEFAULT_EDGE_SPEED_MODIFIER)


def format_exit_travel_phrase(
    distance_meters: int,
    speed_modifier: float = DEFAULT_EDGE_SPEED_MODIFIER,
    travel_mode: str | None = None,
) -> str:
    """Format mode-aware travel phrase for prompts and UI (`~5 min walk`, `~2 min via Rail`, `~18 min travel`)."""
    safe_mod = normalize_edge_speed_modifier(speed_modifier)
    dur = format_travel_duration(distance_meters, safe_mod)
    mode = normalize_edge_travel_mode(travel_mode)
    if mode:
        return f"{dur} via {mode}"
    if abs(safe_mod - DEFAULT_EDGE_SPEED_MODIFIER) < 0.01:
        return f"{dur} walk"
    return f"{dur} travel"


CompassDirection = Literal["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


SharedLoreCategory = Literal["history", "culture", "faction", "rumor"]


WorldLoreCategory = Literal[
    "history", "culture", "faction", "figure", "rumor", "threat", "artifact"
]


LocationLoreCategory = Literal["history", "culture", "faction", "rumor", "secret"]


AnyLoreCategory = Literal[
    "history", "culture", "faction", "figure", "rumor", "threat", "artifact", "secret"
]


WORLD_LORE_CATEGORIES: tuple[WorldLoreCategory, ...] = (
    "history",
    "culture",
    "faction",
    "figure",
    "rumor",
    "threat",
    "artifact",
)


LOCATION_LORE_CATEGORIES: tuple[LocationLoreCategory, ...] = (
    "history",
    "culture",
    "faction",
    "rumor",
    "secret",
)


_FALLBACK_TAG_STOPWORDS = {
    "the",
    "and",
    "for",
    "from",
    "with",
    "into",
    "over",
    "under",
    "this",
    "that",
    "about",
}


def normalize_lore_category(
    raw: Any,
    *,
    allow_secret: bool,
    allow_artifact: bool | None = None,
    strict: bool = True,
) -> str:
    """Normalize and validate a lore category ('rumour' -> 'rumor')."""
    if allow_artifact is None:
        allow_artifact = not allow_secret

    if not isinstance(raw, str) or not raw.strip():
        if strict:
            raise ValueError("Lore category is required and cannot be empty.")
        return "history"

    cat = raw.strip().lower()
    if cat == "rumour":
        cat = "rumor"

    allowed: set[str] = {"history", "culture", "faction", "rumor"}
    if allow_secret:
        allowed.add("secret")
    if allow_artifact:
        allowed.update({"artifact", "figure", "threat"})

    if cat in allowed:
        return cat

    if not strict:
        legacy_map = {
            "item": "rumor",
            "items": "rumor",
            "artifact": "artifact" if allow_artifact else "rumor",
            "artifacts": "artifact" if allow_artifact else "rumor",
            "rule": "culture",
            "rules": "culture",
            "law": "culture",
            "factions": "faction",
            "figure": "figure" if allow_artifact else "culture",
            "figures": "figure" if allow_artifact else "culture",
            "person": "figure" if allow_artifact else "culture",
            "people": "figure" if allow_artifact else "culture",
            "npc": "figure" if allow_artifact else "culture",
            "npcs": "figure" if allow_artifact else "culture",
            "notable": "figure" if allow_artifact else "culture",
            "rumors": "rumor",
            "rumours": "rumor",
            "threat": "threat" if allow_artifact else "rumor",
            "threats": "threat" if allow_artifact else "rumor",
            "enemy": "threat" if allow_artifact else "rumor",
            "enemies": "threat" if allow_artifact else "rumor",
            "monster": "threat" if allow_artifact else "rumor",
            "monsters": "threat" if allow_artifact else "rumor",
            "hazard": "threat" if allow_artifact else "rumor",
            "hazards": "threat" if allow_artifact else "rumor",
            "danger": "threat" if allow_artifact else "rumor",
            "secret": "secret" if allow_secret else "rumor",
            "secrets": "secret" if allow_secret else "rumor",
        }
        return legacy_map.get(cat, "history")

    allowed_str = ", ".join(sorted(allowed))
    raise ValueError(f"Invalid lore category '{raw}'. Allowed categories: {allowed_str}.")


def synthesize_fallback_tags(title: str, content: str = "") -> list[str]:
    """Deterministically extract 1-3 fallback keywords for legacy DB migration or LLM salvage."""
    candidates = re.findall(r"[a-z0-9]{3,}", f"{title} {content}".lower())
    seen: set[str] = set()
    tags: list[str] = []
    for tok in candidates:
        if tok in _FALLBACK_TAG_STOPWORDS or tok in seen:
            continue
        seen.add(tok)
        tags.append(tok[:64])
        if len(tags) >= 3:
            break
    return tags or ["lore"]


def normalize_and_validate_entity_tags(
    raw_tags: Any,
    *,
    strict: bool = True,
    fallback_title: str = "",
    fallback_content: str = "",
) -> list[str]:
    """Trim, deduplicate case-insensitively, and enforce >= 1 non-empty trigger keyword."""
    if not isinstance(raw_tags, list):
        if strict:
            raise ValueError("entity_tags must be a list of non-empty strings.")
        raw_tags = []

    cleaned: list[str] = []
    seen_lower: set[str] = set()
    for item in raw_tags:
        if not isinstance(item, str):
            if strict:
                raise ValueError("Each entity tag must be a string.")
            continue
        # Collapse whitespace/newlines and cap individual tag length
        tag = re.sub(r"\s+", " ", item).strip()[:64]
        if not tag:
            continue
        low = tag.lower()
        if low in seen_lower:
            continue
        seen_lower.add(low)
        cleaned.append(tag)
        if len(cleaned) >= 20:
            break

    if not cleaned:
        if strict:
            raise ValueError("Each lore entry must include at least 1 non-empty keyword.")
        return synthesize_fallback_tags(fallback_title, fallback_content)

    return cleaned


COMPASS_DIRECTIONS: tuple[CompassDirection, ...] = (
    "N",
    "NE",
    "E",
    "SE",
    "S",
    "SW",
    "W",
    "NW",
)


OPPOSITE_COMPASS: dict[str, CompassDirection] = {
    "N": "S",
    "NE": "SW",
    "E": "W",
    "SE": "NW",
    "S": "N",
    "SW": "NE",
    "W": "E",
    "NW": "SE",
}


COMPASS_PASSAGE_NAMES: dict[str, str] = {
    "N": "North Passage",
    "NE": "Northeast Passage",
    "E": "East Passage",
    "SE": "Southeast Passage",
    "S": "South Passage",
    "SW": "Southwest Passage",
    "W": "West Passage",
    "NW": "Northwest Passage",
}


def normalize_compass_direction(
    raw_dir: str | None = None,
    fallback_text: str = "",
) -> CompassDirection:
    """Normalize a raw compass string or infer one from narrative direction text."""
    if raw_dir:
        cleaned = re.sub(r"[^A-Za-z]", "", raw_dir).upper()
        alias_map: dict[str, CompassDirection] = {
            "N": "N",
            "NORTH": "N",
            "NE": "NE",
            "NORTHEAST": "NE",
            "E": "E",
            "EAST": "E",
            "SE": "SE",
            "SOUTHEAST": "SE",
            "S": "S",
            "SOUTH": "S",
            "SW": "SW",
            "SOUTHWEST": "SW",
            "W": "W",
            "WEST": "W",
            "NW": "NW",
            "NORTHWEST": "NW",
        }
        if cleaned in alias_map:
            return alias_map[cleaned]

    low = f"{raw_dir or ''} {fallback_text}".lower()
    compound_patterns: list[tuple[str, CompassDirection]] = [
        (r"\b(north[\s\-]?east|ne)\b", "NE"),
        (r"\b(north[\s\-]?west|nw)\b", "NW"),
        (r"\b(south[\s\-]?east|se)\b", "SE"),
        (r"\b(south[\s\-]?west|sw)\b", "SW"),
        (r"\b(north|northern|back|rear|behind|upstairs|up|above|mezzanine|roof)\b", "N"),
        (r"\b(east|eastern|right|starboard)\b", "E"),
        (r"\b(south|southern|front|street|outside|downstairs|down|below|basement|sub-basement|hatch|cellar)\b", "S"),
        (r"\b(west|western|left|port|alley|side)\b", "W"),
    ]
    for pat, cdir in compound_patterns:
        if re.search(pat, low):
            return cdir
    return "N"


def pick_available_compass_direction(
    preferred: CompassDirection,
    occupied: set[str],
) -> CompassDirection:
    """Return preferred direction if free, else the nearest unoccupied compass slot."""
    if preferred not in occupied:
        return preferred
    idx = COMPASS_DIRECTIONS.index(preferred)
    n_dirs = len(COMPASS_DIRECTIONS)
    for offset in range(1, n_dirs):
        for sign in (1, -1):
            candidate = COMPASS_DIRECTIONS[(idx + offset * sign) % n_dirs]
            if candidate not in occupied:
                return candidate
    return preferred
