"""SQLite row hydration and media-reference helpers for personas."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from app.db.repos.base import _sanitize_persona_media
from app.schemas.persona import (
    PersonaAutonomousProfile,
    PersonaItemInstance,
    PersonaLoreEntry,
    PersonaRecord,
    sanitize_persona_unsupported_fields,
)

_PERSONA_MEDIA_URL_RE = re.compile(
    r"^/api/media/personas/([a-zA-Z0-9_-]+)/(portraits|gallery)/([a-zA-Z0-9_.-]+)$"
)


def _parse_persona_media_url(url: str | None) -> tuple[str, str, str] | None:
    if not isinstance(url, str):
        return None
    m = _PERSONA_MEDIA_URL_RE.fullmatch(url.strip())
    if not m:
        return None
    return m.group(1), m.group(2), m.group(3)


def _extract_refs_from_persona_fields(
    portrait_url: str | None, gallery_raw: Any
) -> set[tuple[str, str, str]]:
    refs: set[tuple[str, str, str]] = set()
    p_ref = _parse_persona_media_url(portrait_url)
    if p_ref:
        refs.add(p_ref)
    if isinstance(gallery_raw, list):
        for item in gallery_raw:
            url = item.get("url") if isinstance(item, dict) else getattr(item, "url", None)
            g_ref = _parse_persona_media_url(url)
            if g_ref:
                refs.add(g_ref)
    return refs


def _extract_refs_from_snapshot_json(snapshot_json: str | None) -> set[tuple[str, str, str]]:
    if not snapshot_json:
        return set()
    try:
        data = json.loads(snapshot_json)
    except Exception:
        return set()
    if not isinstance(data, dict):
        return set()
    return _extract_refs_from_persona_fields(
        data.get("portrait_url"),
        data.get("gallery"),
    )


def parse_persona_row_record(r: sqlite3.Row) -> PersonaRecord:
    """Hydrate a PersonaRecord from a SQLite personas row."""
    r_keys = r.keys()
    equipped_raw = json.loads(
        r["equipped_json"] if "equipped_json" in r_keys and r["equipped_json"] else "[]"
    )
    inventory_raw = json.loads(
        r["inventory_json"] if "inventory_json" in r_keys and r["inventory_json"] else "[]"
    )
    lore_raw = json.loads(
        r["lore_entries_json"] if "lore_entries_json" in r_keys and r["lore_entries_json"] else "[]"
    )
    tags_raw = json.loads(
        r["tags_json"] if "tags_json" in r_keys and r["tags_json"] else "[]"
    )
    features_raw = json.loads(
        r["distinctive_features_json"]
        if "distinctive_features_json" in r_keys and r["distinctive_features_json"]
        else "[]"
    )
    unsupported_raw = json.loads(
        r["unsupported_fields_json"]
        if "unsupported_fields_json" in r_keys and r["unsupported_fields_json"]
        else "{}"
    )
    gallery_raw = json.loads(
        r["gallery_json"] if "gallery_json" in r_keys and r["gallery_json"] else "[]"
    )
    raw_portrait = r["portrait_url"] if "portrait_url" in r_keys and r["portrait_url"] else None
    clean_portrait, clean_gallery = _sanitize_persona_media(raw_portrait, gallery_raw)
    persona_bio = r["persona_bio"] if "persona_bio" in r_keys and r["persona_bio"] else ""
    raw_physical = (
        r["physical_appearance"]
        if "physical_appearance" in r_keys and r["physical_appearance"]
        else ""
    )
    unsupported_fields = sanitize_persona_unsupported_fields(unsupported_raw)
    if (
        raw_physical.strip()
        and raw_physical.strip() != persona_bio.strip()
        and "physical_appearance" not in unsupported_fields
    ):
        unsupported_fields = sanitize_persona_unsupported_fields(
            {**unsupported_fields, "physical_appearance": raw_physical.strip()}
        )
    raw_autonomous = (
        r["autonomous_profile_json"]
        if "autonomous_profile_json" in r_keys and r["autonomous_profile_json"]
        else None
    )
    autonomous_profile: PersonaAutonomousProfile | None = None
    if raw_autonomous:
        try:
            autonomous_profile = PersonaAutonomousProfile.model_validate_json(raw_autonomous)
        except Exception:
            autonomous_profile = None
    return PersonaRecord(
        id=r["id"],
        owner_id=r["owner_id"] if "owner_id" in r_keys else None,
        name=r["name"],
        tagline=r["tagline"] if "tagline" in r_keys and r["tagline"] else "",
        species=r["species"] if "species" in r_keys and r["species"] else "Human",
        age=r["age"] if "age" in r_keys else None,
        age_is_secret=bool(r["age_is_secret"]) if "age_is_secret" in r_keys else True,
        sex=r["sex"] if "sex" in r_keys and r["sex"] else "",
        pronouns=r["pronouns"] if "pronouns" in r_keys and r["pronouns"] else "",
        persona_bio=persona_bio,
        tags=[str(t) for t in tags_raw if str(t).strip()],
        build_and_height=(
            r["build_and_height"] if "build_and_height" in r_keys and r["build_and_height"] else ""
        ),
        distinctive_features=[str(f) for f in features_raw if str(f).strip()],
        physical_appearance=raw_physical,
        equipped=[PersonaItemInstance.model_validate(it) for it in equipped_raw],
        inventory=[PersonaItemInstance.model_validate(it) for it in inventory_raw],
        lore_entries=[PersonaLoreEntry.model_validate(entry) for entry in lore_raw],
        portrait_url=clean_portrait,
        gallery=clean_gallery,
        unsupported_fields=unsupported_fields,
        autonomous_profile=autonomous_profile,
        created_at=r["created_at"],
        updated_at=r["updated_at"] if "updated_at" in r_keys else r["created_at"],
    )
