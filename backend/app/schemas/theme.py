"""Leaf Pydantic schemas and built-in presets for customizable UI themes."""

from __future__ import annotations

import re
from typing import Final, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ThemeFontPreset = Literal["tech_sans", "fantasy_serif", "soft_sans"]
ThemeRadiusPreset = Literal["sharp", "balanced", "soft"]
ThemeHeroIcon = Literal[
    "computer",
    "book_open",
    "flame",
    "sparkles",
    "compass",
    "moon",
    "crown",
    "castle",
    "wand",
    "globe",
]
ThemeBackgroundSlot = Literal[
    "home_bg",
    "campaign_chat_bg",
    "campaign_left_pane_bg",
    "campaign_right_pane_bg",
]
ThemeSurfaceGradient = Literal["none", "scifi_grid", "fantasy_hearth", "anime_twilight"]

THEME_BACKGROUND_SLOTS: Final[tuple[ThemeBackgroundSlot, ...]] = (
    "home_bg",
    "campaign_chat_bg",
    "campaign_left_pane_bg",
    "campaign_right_pane_bg",
)
MAX_CUSTOM_THEMES_PER_USER: Final[int] = 25
DEFAULT_THEME_ID: Final[str] = "builtin_scifi"
BUILTIN_THEME_IDS: Final[tuple[str, ...]] = (
    "builtin_scifi",
    "builtin_fantasy",
    "builtin_anime",
)

DEFAULT_ERROR_HEX: Final[str] = "#f43f5e"
PROTECTED_ERROR_HEXES: Final[frozenset[str]] = frozenset({"#f43f5e", "#e11d48", "#ef4444"})
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_BUILTIN_TIMESTAMP = "2026-01-01T00:00:00+00:00"


def _strip_html_tags(text: str) -> str:
    """Strip HTML-like tags (`<tag...>` / `</tag...>`) in guaranteed O(n) time."""
    out: list[str] = []
    cursor = 0
    n = len(text)
    while cursor < n:
        lt = text.find("<", cursor)
        if lt == -1:
            out.append(text[cursor:])
            break
        name_idx = lt + 1
        if name_idx < n and text[name_idx] == "/":
            name_idx += 1
        if name_idx < n and (
            ("a" <= text[name_idx] <= "z") or ("A" <= text[name_idx] <= "Z")
        ):
            gt = text.find(">", name_idx + 1)
            if gt == -1:
                # No closing `>` anywhere in remainder -> no more closed tags can exist.
                out.append(text[cursor:])
                break
            out.append(text[cursor:lt])
            cursor = gt + 1
            continue
        out.append(text[cursor : lt + 1])
        cursor = lt + 1
    return "".join(out)


def _normalize_hex_color(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Color must be a #RRGGBB hex string.")
    cleaned = value.strip()
    if not _HEX_COLOR_RE.fullmatch(cleaned):
        raise ValueError("Color must match #RRGGBB.")
    return cleaned.lower()


def sanitize_plain_label(value: str) -> str:
    """Strip ASCII control characters and HTML tags, collapsing excess whitespace."""
    if not isinstance(value, str):
        raise ValueError("Label must be a string.")
    no_ctrl = "".join(ch if (ch >= " " or ch == "\t") else " " for ch in value)
    no_tags = _strip_html_tags(no_ctrl)
    return " ".join(no_tags.split()).strip()


_sanitize_plain_label = sanitize_plain_label


class ThemeColors(BaseModel):
    """Dark-calibrated semantic color palette for a UI theme."""

    bg_deep: str = "#0b0e14"
    bg_panel: str = "#111621"
    bg_card: str = "#171e2c"
    border_subtle: str = "#252f42"
    accent_primary: str = "#f59e0b"
    accent_secondary: str = "#06b6d4"
    accent_error: str = DEFAULT_ERROR_HEX

    @field_validator(
        "bg_deep",
        "bg_panel",
        "bg_card",
        "border_subtle",
        "accent_primary",
        "accent_secondary",
        "accent_error",
        mode="before",
    )
    @classmethod
    def _validate_hex(cls, value: str) -> str:
        return _normalize_hex_color(value)

    @field_validator("accent_error", mode="after")
    @classmethod
    def _clamp_protected_error_color(cls, value: str) -> str:
        return value if value in PROTECTED_ERROR_HEXES else DEFAULT_ERROR_HEX


class ThemeBackgroundSlotConfig(BaseModel):
    """Per-pane background slot configuration with mandatory solid fallback color."""

    fallback_color: str = "#0b0e14"
    image_asset_id: str | None = None
    image_url: str | None = None
    dim_opacity: float = Field(default=0.70, ge=0.0, le=0.95)
    blur_px: int = Field(default=0, ge=0, le=16)

    @field_validator("fallback_color", mode="before")
    @classmethod
    def _validate_fallback(cls, value: str) -> str:
        return _normalize_hex_color(value)

    @field_validator("image_asset_id", mode="before")
    @classmethod
    def _clean_asset_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None


class ThemeBackgrounds(BaseModel):
    """Four high-impact pane background image slots."""

    home_bg: ThemeBackgroundSlotConfig = Field(
        default_factory=lambda: ThemeBackgroundSlotConfig(fallback_color="#0b0e14")
    )
    campaign_chat_bg: ThemeBackgroundSlotConfig = Field(
        default_factory=lambda: ThemeBackgroundSlotConfig(fallback_color="#0b0e14")
    )
    campaign_left_pane_bg: ThemeBackgroundSlotConfig = Field(
        default_factory=lambda: ThemeBackgroundSlotConfig(fallback_color="#111621")
    )
    campaign_right_pane_bg: ThemeBackgroundSlotConfig = Field(
        default_factory=lambda: ThemeBackgroundSlotConfig(fallback_color="#111621")
    )


class ThemeAtmosphere(BaseModel):
    """Typography, corner radius, surface translucency, and preset gradient key."""

    card_opacity: float = Field(default=0.94, ge=0.55, le=1.0)
    font_preset: ThemeFontPreset = "tech_sans"
    radius_preset: ThemeRadiusPreset = "balanced"
    surface_gradient: ThemeSurfaceGradient = "none"


class ThemeLabels(BaseModel):
    """Allowlisted non-critical Home hero copy and icon."""

    home_title: str = Field(default="Control Deck", min_length=1, max_length=32)
    home_subtitle: str = Field(
        default=(
            "Welcome to your central control deck. Explore worlds, manage characters, "
            "configure personas, or dive straight into active campaigns."
        ),
        min_length=1,
        max_length=160,
    )
    home_icon: ThemeHeroIcon = "computer"

    @model_validator(mode="before")
    @classmethod
    def _sanitize_labels(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if "home_title" in out and isinstance(out["home_title"], str):
            out["home_title"] = _sanitize_plain_label(out["home_title"])[:32]
        if "home_subtitle" in out and isinstance(out["home_subtitle"], str):
            out["home_subtitle"] = _sanitize_plain_label(out["home_subtitle"])[:160]
        return out


class ThemeConfig(BaseModel):
    """Complete declarative theme payload (strict schema, zero raw CSS)."""

    colors: ThemeColors = Field(default_factory=ThemeColors)
    backgrounds: ThemeBackgrounds = Field(default_factory=ThemeBackgrounds)
    atmosphere: ThemeAtmosphere = Field(default_factory=ThemeAtmosphere)
    labels: ThemeLabels = Field(default_factory=ThemeLabels)


class ThemeRecord(BaseModel):
    """Stored or built-in theme returned to API callers."""

    id: str
    name: str = Field(..., min_length=1, max_length=60)
    description: str = Field(default="", max_length=200)
    is_builtin: bool = False
    config: ThemeConfig = Field(default_factory=ThemeConfig)
    created_at: str
    updated_at: str


class ThemeLibraryResponse(BaseModel):
    """Active theme ID plus all built-in and user-saved themes."""

    active_theme_id: str = DEFAULT_THEME_ID
    themes: list[ThemeRecord] = Field(default_factory=list)


class ThemeCreateRequest(BaseModel):
    """Payload to create a new custom theme."""

    name: str = Field(..., min_length=1, max_length=60)
    description: str = Field(default="", max_length=200)
    config: ThemeConfig = Field(default_factory=ThemeConfig)
    activate: bool = False

    @field_validator("name", "description", mode="before")
    @classmethod
    def _sanitize_meta(cls, value: str) -> str:
        return _sanitize_plain_label(value)


class ThemeUpdateRequest(BaseModel):
    """Payload to update a custom theme's metadata, tokens, atmosphere, or labels."""

    name: str | None = Field(default=None, min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=200)
    config: ThemeConfig | None = None

    @field_validator("name", "description", mode="before")
    @classmethod
    def _sanitize_meta(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _sanitize_plain_label(value)


class ThemeDuplicateRequest(BaseModel):
    """Optional overrides when duplicating an existing or built-in theme."""

    name: str | None = Field(default=None, min_length=1, max_length=60)
    activate: bool = False

    @field_validator("name", mode="before")
    @classmethod
    def _sanitize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _sanitize_plain_label(value)


class ThemeActivateRequest(BaseModel):
    """Payload to switch the caller's active theme."""

    theme_id: str = Field(..., min_length=1, max_length=120)


BUILTIN_THEMES: Final[tuple[ThemeRecord, ...]] = (
    ThemeRecord(
        id="builtin_scifi",
        name="CyberCantina (Sci-Fi)",
        description="Default deep navy-slate terminal aesthetic with amber and cyan highlights.",
        is_builtin=True,
        config=ThemeConfig(
            colors=ThemeColors(
                bg_deep="#0b0e14",
                bg_panel="#111621",
                bg_card="#171e2c",
                border_subtle="#252f42",
                accent_primary="#f59e0b",
                accent_secondary="#06b6d4",
                accent_error="#f43f5e",
            ),
            backgrounds=ThemeBackgrounds(
                home_bg=ThemeBackgroundSlotConfig(fallback_color="#0b0e14"),
                campaign_chat_bg=ThemeBackgroundSlotConfig(fallback_color="#0b0e14"),
                campaign_left_pane_bg=ThemeBackgroundSlotConfig(fallback_color="#111621"),
                campaign_right_pane_bg=ThemeBackgroundSlotConfig(fallback_color="#111621"),
            ),
            atmosphere=ThemeAtmosphere(
                card_opacity=1.0,
                font_preset="tech_sans",
                radius_preset="balanced",
                surface_gradient="none",
            ),
            labels=ThemeLabels(
                home_title="Control Deck",
                home_subtitle=(
                    "Welcome to your central control deck. Explore worlds, manage characters, "
                    "configure personas, or dive straight into active campaigns."
                ),
                home_icon="computer",
            ),
        ),
        created_at=_BUILTIN_TIMESTAMP,
        updated_at=_BUILTIN_TIMESTAMP,
    ),
    ThemeRecord(
        id="builtin_fantasy",
        name="Candlelit Grimoire (Fantasy)",
        description="Warm obsidian and aged leather surfaces with burnished gold, sage accents, and serif headings.",
        is_builtin=True,
        config=ThemeConfig(
            colors=ThemeColors(
                bg_deep="#120f0d",
                bg_panel="#1b1613",
                bg_card="#241e19",
                border_subtle="#3d3126",
                accent_primary="#d4a04a",
                accent_secondary="#5fa88e",
                accent_error="#e11d48",
            ),
            backgrounds=ThemeBackgrounds(
                home_bg=ThemeBackgroundSlotConfig(fallback_color="#120f0d"),
                campaign_chat_bg=ThemeBackgroundSlotConfig(fallback_color="#120f0d"),
                campaign_left_pane_bg=ThemeBackgroundSlotConfig(fallback_color="#1b1613"),
                campaign_right_pane_bg=ThemeBackgroundSlotConfig(fallback_color="#1b1613"),
            ),
            atmosphere=ThemeAtmosphere(
                card_opacity=0.95,
                font_preset="fantasy_serif",
                radius_preset="balanced",
                surface_gradient="fantasy_hearth",
            ),
            labels=ThemeLabels(
                home_title="Chronicle Hall",
                home_subtitle=(
                    "Gather your worlds, characters, and personas, or step back into an active chronicle."
                ),
                home_icon="book_open",
            ),
        ),
        created_at=_BUILTIN_TIMESTAMP,
        updated_at=_BUILTIN_TIMESTAMP,
    ),
    ThemeRecord(
        id="builtin_anime",
        name="Sakura Twilight (Anime)",
        description="Twilight indigo surfaces with periwinkle and sakura accents, soft corners, and visual-novel atmosphere.",
        is_builtin=True,
        config=ThemeConfig(
            colors=ThemeColors(
                bg_deep="#10101e",
                bg_panel="#18172b",
                bg_card="#22203a",
                border_subtle="#393560",
                accent_primary="#818cf8",
                accent_secondary="#f472b6",
                accent_error="#ef4444",
            ),
            backgrounds=ThemeBackgrounds(
                home_bg=ThemeBackgroundSlotConfig(fallback_color="#10101e"),
                campaign_chat_bg=ThemeBackgroundSlotConfig(fallback_color="#10101e"),
                campaign_left_pane_bg=ThemeBackgroundSlotConfig(fallback_color="#18172b"),
                campaign_right_pane_bg=ThemeBackgroundSlotConfig(fallback_color="#18172b"),
            ),
            atmosphere=ThemeAtmosphere(
                card_opacity=0.90,
                font_preset="soft_sans",
                radius_preset="soft",
                surface_gradient="anime_twilight",
            ),
            labels=ThemeLabels(
                home_title="Story Studio",
                home_subtitle=(
                    "Explore your worlds, craft characters and personas, or jump straight into your next scene."
                ),
                home_icon="sparkles",
            ),
        ),
        created_at=_BUILTIN_TIMESTAMP,
        updated_at=_BUILTIN_TIMESTAMP,
    ),
)

_BUILTIN_BY_ID: Final[dict[str, ThemeRecord]] = {t.id: t for t in BUILTIN_THEMES}


def get_builtin_theme(theme_id: str) -> ThemeRecord | None:
    """Return a deep copy of a built-in preset by ID, or None if not built-in."""
    preset = _BUILTIN_BY_ID.get(theme_id)
    return preset.model_copy(deep=True) if preset is not None else None
