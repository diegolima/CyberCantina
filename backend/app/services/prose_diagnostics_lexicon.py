"""Clean-room static stopwords, abbreviations, and roleplay tic-family lexicons for prose diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

ABBREVIATIONS: Final[frozenset[str]] = frozenset(
    ["mr.", "mrs.", "ms.", "dr.", "prof.", "sr.", "jr.", "st.", "vs.", "etc.", "e.g.", "i.e."]
)

STOPWORDS: Final[frozenset[str]] = frozenset(
    ["a", "about", "above", "after", "again", "against", "all", "am", "an", "and", "any", "are", "as", "at", "be", "because", "been", "before", "being", "below", "between", "both", "but", "by", "can", "could", "did", "do", "does", "doing", "down", "during", "each", "few", "for", "from", "further", "had", "has", "have", "having", "he", "he'd", "he'll", "he's", "her", "here", "hers", "herself", "him", "himself", "his", "how", "i", "i'd", "i'll", "i'm", "i've", "if", "in", "into", "is", "it", "it's", "its", "itself", "just", "let", "like", "me", "more", "most", "my", "myself", "no", "nor", "not", "now", "of", "off", "on", "once", "only", "or", "other", "our", "ours", "ourselves", "out", "over", "own", "same", "she", "she'd", "she'll", "she's", "should", "so", "some", "such", "than", "that", "that's", "the", "their", "theirs", "them", "themselves", "then", "there", "these", "they", "they'd", "they'll", "they're", "they've", "this", "those", "through", "to", "too", "under", "until", "up", "very", "was", "we", "we'd", "we'll", "we're", "we've", "were", "what", "when", "where", "which", "while", "who", "whom", "why", "will", "with", "would", "you", "you'd", "you'll", "you're", "you've", "your", "yours", "yourself", "yourselves"]
)


@dataclass(frozen=True)
class MannerismFamilySpec:
    """Single roleplay cliché / body-language tic family matched via token sequences."""

    family_id: str
    family_label: str
    variants: tuple[tuple[str, ...], ...]
    hint_template: str


MANNERISM_FAMILIES: Final[tuple[MannerismFamilySpec, ...]] = (
    MannerismFamilySpec(
        family_id="breath_exhale",
        family_label="Breath & Sigh Tics",
        variants=(
            ("let", "out", "a", "breath"),
            ("let", "out", "a", "long", "breath"),
            ("let", "out", "a", "slow", "breath"),
            ("released", "a", "breath"),
            ("released", "the", "breath"),
            ("breath", "she", "didn't", "know"),
            ("breath", "he", "didn't", "know"),
            ("breath", "they", "didn't", "know"),
            ("breath", "hitched"),
            ("sharp", "intake", "of", "breath"),
        ),
        hint_template="Vary physical beats instead of repeating breath or sigh cues; show tension through action or dialogue.",
    ),
    MannerismFamilySpec(
        family_id="gaze_eyes",
        family_label="Gaze & Eye-Lock Cues",
        variants=(
            ("eyes", "widened"),
            ("eyes", "narrowed"),
            ("gaze", "lingered"),
            ("gaze", "flickered"),
            ("held", "her", "gaze"),
            ("held", "his", "gaze"),
            ("held", "their", "gaze"),
            ("met", "her", "gaze"),
            ("met", "his", "gaze"),
            ("met", "their", "gaze"),
            ("eyes", "darkened"),
        ),
        hint_template="Reduce repetitive gaze and eye-flicker beats; convey attention via posture, hands, or spoken timing.",
    ),
    MannerismFamilySpec(
        family_id="jaw_tension",
        family_label="Jaw & Knuckle Tension",
        variants=(
            ("jaw", "tightened"),
            ("clenched", "jaw"),
            ("jaw", "clenched"),
            ("knuckles", "whitened"),
            ("shoulders", "tensed"),
            ("fists", "clenched"),
            ("muscles", "tensed"),
        ),
        hint_template="Use varied body-language reactions instead of repeating jaw, fist, or knuckle tension cues.",
    ),
    MannerismFamilySpec(
        family_id="voice_hush",
        family_label="Whisper & Murmur Beats",
        variants=(
            ("barely", "above", "a", "whisper"),
            ("barely", "a", "whisper"),
            ("low", "murmur"),
            ("murmured", "softly"),
            ("dropped", "to", "a", "whisper"),
            ("voice", "dropped", "low"),
        ),
        hint_template="Vary vocal delivery instead of defaulting to hushed whispers or low murmurs.",
    ),
    MannerismFamilySpec(
        family_id="beat_silence",
        family_label="Silence & Pause Fillers",
        variants=(
            ("silence", "stretched"),
            ("heavy", "silence"),
            ("beat", "of", "silence"),
            ("for", "a", "long", "moment"),
            ("for", "a", "fraction", "of", "a", "second"),
            ("thick", "silence"),
        ),
        hint_template="Keep pacing crisp without leaning on stretched-silence or long-moment pause fillers.",
    ),
    MannerismFamilySpec(
        family_id="shiver_spine",
        family_label="Spine & Chill Sensations",
        variants=(
            ("shiver", "ran", "down"),
            ("chill", "ran", "down"),
            ("sent", "a", "shiver"),
            ("cold", "knot"),
            ("stomach", "dropped"),
        ),
        hint_template="Ground fear or surprise in concrete external details instead of spine-shiver or stomach-drop clichés.",
    ),
    MannerismFamilySpec(
        family_id="half_smile",
        family_label="Faint Smile & Lip Quirks",
        variants=(
            ("quirk", "of", "lips"),
            ("ghost", "of", "a", "smile"),
            ("faint", "smile"),
            ("smirk", "tugged"),
            ("corner", "of", "her", "lips"),
            ("corner", "of", "his", "lips"),
            ("corner", "of", "their", "lips"),
        ),
        hint_template="Replace recurring faint-smile and lip-quirk tics with distinct expressions or concrete gestures.",
    ),
    MannerismFamilySpec(
        family_id="electricity_air",
        family_label="Charged Atmosphere Clichés",
        variants=(
            ("air", "crackled"),
            ("tension", "hung"),
            ("palpable", "tension"),
            ("charged", "silence"),
            ("thick", "with", "tension"),
        ),
        hint_template="Show interpersonal friction through specific behavior rather than describing the air as charged or thick.",
    ),
    MannerismFamilySpec(
        family_id="nod_slow",
        family_label="Slow & Curt Nod Beats",
        variants=(
            ("slow", "nod"),
            ("gave", "a", "curt", "nod"),
            ("offered", "a", "small", "nod"),
            ("gave", "a", "small", "nod"),
        ),
        hint_template="Avoid filling turns with small or curt nods; use spoken answers or decisive physical follow-through.",
    ),
    MannerismFamilySpec(
        family_id="voice_rough",
        family_label="Throat & Swallow Tics",
        variants=(
            ("voice", "rough"),
            ("throat", "tight"),
            ("swallowed", "hard"),
            ("tongue", "clicked"),
            ("cleared", "her", "throat"),
            ("cleared", "his", "throat"),
            ("cleared", "their", "throat"),
        ),
        hint_template="Vary vocal hesitation cues instead of repeating tight-throat or hard-swallow beats.",
    ),
)

VARIANT_INDEX: Final[dict[tuple[str, ...], MannerismFamilySpec]] = {
    variant: spec for spec in MANNERISM_FAMILIES for variant in spec.variants
}
VARIANT_LENGTHS: Final[tuple[int, ...]] = tuple(
    sorted({len(v) for v in VARIANT_INDEX}, reverse=True)
)
