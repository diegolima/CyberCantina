"""Core SQLite connection, media helpers, and vector/provider bindings."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import sqlite3
from datetime import datetime, UTC
from pathlib import Path
from typing import Any
import numpy as np
from app.db.connection import ConnectionManager
from app.db.provider_store import ProviderStore
from app.db.vector_math import (
    _location_lore_vector_fields as _location_lore_vector_fields,
    format_lore_vector_fields as format_lore_vector_fields,
)
from app.db.vector_store import VectorStore
from app.errors import DomainConflictError, DomainForbiddenError
from app.schemas.affective import AffectiveCareState
from app.schemas.character import (
    CharacterJoinMetadata,
    CharacterObjective,
    GalleryImage,
    ItemInstance,
    VALID_EMOTIONS,
    coerce_item_list,
    dump_items_json,
    normalize_item_key,
)
from app.schemas.party import MovementPlan
from app.security.log_sanitize import sanitize_log_value
from app.security.media_path import (
    PathTraversalError,
    safe_resolve_character_media_dir,
    safe_resolve_world_media_file_path,
)


def world_media_category_dir(media_type: str) -> str:
    """Map logical world media_type ('image' | 'audio') to its disk/URL category folder."""
    return "audio" if media_type == "audio" else "images"


def build_world_media_url(media_type: str, filename: str) -> str:
    """Return canonical API URL for a world media asset."""
    return f"/api/media/worlds/{world_media_category_dir(media_type)}/{filename}"


logger = logging.getLogger("cybercantina.db.repository")

UNSET: Any = object()

def _parse_care_state_json(raw_json: str | None) -> AffectiveCareState | None:
    """Deserialize affective_state_json column, returning None for empty/legacy '{}' rows."""
    if not raw_json:
        return None
    stripped = raw_json.strip()
    if not stripped or stripped == "{}":
        return None
    try:
        return AffectiveCareState.model_validate_json(stripped)
    except Exception:
        return None

def _dump_care_state_json(care_state: AffectiveCareState | None) -> str:
    """Serialize optional AffectiveCareState for SQLite persistence."""
    if care_state is None:
        return "{}"
    return care_state.model_dump_json()


def _parse_arc_objective_json(raw_json: str | None) -> CharacterObjective | None:
    """Deserialize arc_objective_json column, returning None for NULL/empty/invalid rows."""
    if not raw_json:
        return None
    stripped = raw_json.strip()
    if not stripped or stripped in ("{}", "null", "None"):
        return None
    try:
        data = json.loads(stripped)
        return CharacterObjective.from_raw(data)
    except Exception:
        return CharacterObjective.from_raw(stripped)


def _dump_arc_objective_json(objective: CharacterObjective | None) -> str | None:
    """Serialize optional CharacterObjective for SQLite persistence (NULL when absent)."""
    if objective is None:
        return None
    return objective.model_dump_json()


def _parse_movement_plan_json(raw_json: str | None) -> MovementPlan | None:
    """Deserialize movement_plan_json column, returning None for NULL/empty/invalid rows."""
    if not raw_json:
        return None
    stripped = raw_json.strip()
    if not stripped or stripped in ("{}", "null", "None"):
        return None
    try:
        return MovementPlan.model_validate_json(stripped)
    except Exception:
        return None


def _dump_movement_plan_json(plan: MovementPlan | None) -> str | None:
    """Serialize optional MovementPlan for SQLite persistence (NULL when absent)."""
    if plan is None:
        return None
    return plan.model_dump_json()


def _parse_join_meta_json(raw_json: str | None) -> CharacterJoinMetadata | None:
    """Deserialize join_meta_json column, returning None for NULL/empty/invalid rows."""
    if not raw_json:
        return None
    stripped = raw_json.strip()
    if not stripped or stripped in ("{}", "null", "None"):
        return None
    try:
        return CharacterJoinMetadata.model_validate_json(stripped)
    except Exception:
        return None


def _dump_join_meta_json(meta: CharacterJoinMetadata | None) -> str | None:
    """Serialize optional CharacterJoinMetadata for SQLite persistence (NULL when absent)."""
    if meta is None:
        return None
    return meta.model_dump_json()


class ForbiddenMovementPlanError(DomainForbiddenError):
    """Raised when a Player Mode request attempts secret routing or hidden link overrides."""

    default_detail = "Secret locations, secret links, or link overrides require GM Mode."


class CharacterAlreadyInBranchError(DomainConflictError):
    """Raised when attempting to add a character already present on the active branch."""

    default_detail = "Character is already active on this branch."


class LeafCharacterRemovalForbiddenError(DomainConflictError):
    """Raised when attempting to undo-remove a character ineligible on the active leaf turn."""

    default_detail = "Only characters added on the active leaf turn can be removed."

def _dump_provenance_json(prov: dict[str, Any] | None) -> str:
    """Serialize persona knowledge provenance dict for SQLite persistence."""
    if not prov:
        return "{}"
    serializable: dict[str, Any] = {}
    for k, v in prov.items():
        if hasattr(v, "model_dump"):
            serializable[k] = v.model_dump()
        elif hasattr(v, "dict"):
            serializable[k] = v.dict()
        else:
            serializable[k] = v
    return json.dumps(serializable)

def _validate_world_artifact_lore_id(
    conn: sqlite3.Connection,
    world_id: str | None,
    lore_id: str | None,
) -> None:
    """Ensure lore_id points to a world-level 'artifact' LoreNode belonging to world_id."""
    if not lore_id:
        return
    if not world_id:
        raise ValueError(
            "Cannot link a world artifact lore entry to a character without an assigned world."
        )
    row = conn.execute(
        "SELECT world_id, location_id, container_id, category FROM lore_nodes WHERE id = ?",
        (lore_id,),
    ).fetchone()
    if (
        not row
        or row["world_id"] != world_id
        or row["location_id"] is not None
        or row["container_id"] is not None
        or row["category"] != "artifact"
    ):
        raise ValueError(
            f"Lore entry '{lore_id}' is not a valid world-level 'artifact' lore entry for world '{world_id}'."
        )


def _normalize_optional_location_id(location_id: str | None) -> str | None:
    """Normalize a nullable location ID by stripping whitespace and converting blanks to None."""
    return (str(location_id).strip() or None) if location_id is not None else None


def _validate_world_character_starting_location_id(
    conn: sqlite3.Connection,
    world_id: str | None,
    location_id: str | None,
) -> str | None:
    """Ensure location_id is a base Character Starting Location belonging to world_id."""
    clean_id = _normalize_optional_location_id(location_id)
    if clean_id is None:
        return None
    if not world_id:
        raise ValueError(
            "Cannot set a default starting location on a character without an assigned world."
        )
    row = conn.execute(
        """
        SELECT world_id, created_at_turn_id, superseded_at_turn_id,
               is_starting_location, is_character_starting_location
        FROM location_nodes
        WHERE id = ?
        """,
        (clean_id,),
    ).fetchone()
    if (
        not row
        or row["world_id"] != world_id
        or row["created_at_turn_id"] is not None
        or row["superseded_at_turn_id"] is not None
        or bool(row["is_starting_location"])
        or not bool(row["is_character_starting_location"])
    ):
        raise ValueError(
            f"Location '{clean_id}' is not a valid character starting location for world '{world_id}'."
        )
    return clean_id


def _sanitize_world_character_starting_location_id(
    conn: sqlite3.Connection,
    world_id: str | None,
    location_id: str | None,
) -> str | None:
    """Return location_id if valid as a character starting location in world_id, else None."""
    try:
        return _validate_world_character_starting_location_id(conn, world_id, location_id)
    except ValueError:
        return None


def _resolve_character_update_world_and_default_loc(
    conn: sqlite3.Connection,
    orig: Any,
    payload: Any,
) -> tuple[str | None, str | None]:
    """Resolve and validate (target_world_id, target_default_starting_location_id) for update_character."""
    fields_set = getattr(payload, "model_fields_set", set())
    if "world_id" in fields_set:
        raw_world = getattr(payload, "world_id", None)
        target_world_id = str(raw_world).strip() or None if isinstance(raw_world, str) else raw_world
    else:
        target_world_id = orig.world_id

    orig_default_loc = _normalize_optional_location_id(getattr(orig, "default_starting_location_id", None))
    if "default_starting_location_id" in fields_set:
        raw_loc = _normalize_optional_location_id(getattr(payload, "default_starting_location_id", None))
        if target_world_id != orig.world_id and raw_loc is not None and raw_loc == orig_default_loc:
            return target_world_id, _sanitize_world_character_starting_location_id(conn, target_world_id, raw_loc)
    elif target_world_id != orig.world_id:
        raw_loc = None
    else:
        raw_loc = orig_default_loc

    return target_world_id, _validate_world_character_starting_location_id(conn, target_world_id, raw_loc)


def _build_character_version_snapshot(
    *,
    character_id: str,
    world_id: str | None,
    default_starting_location_id: str | None,
    default_routine: Any = None,
    source: Any,
    physical_appearance: str,
    modifications: list[str],
    equipped: list[Any],
    inventory: list[Any],
    tags: list[str],
    creator: str,
    creator_notes: str,
    unsupported_fields: dict[str, Any],
    version: int,
    created_at: str,
) -> dict[str, Any]:
    """Build a serializable CharacterRecord-compatible version snapshot dictionary."""
    return {
        "id": character_id,
        "world_id": world_id,
        "default_starting_location_id": default_starting_location_id,
        "default_routine": (
            default_routine.model_dump()
            if hasattr(default_routine, "model_dump")
            else default_routine
        ),
        "name": source.name,
        "tagline": source.tagline,
        "species": source.species,
        "sex": source.sex,
        "pronouns": source.pronouns,
        "age": source.age,
        "character_bio": source.character_bio,
        "physical_appearance": physical_appearance,
        "build_and_height": source.build_and_height,
        "distinctive_features": list(source.distinctive_features),
        "posture": source.posture,
        "mannerisms": list(source.mannerisms),
        "modifications": list(modifications),
        "visual_aesthetic": source.visual_aesthetic,
        "personality_traits": list(source.personality_traits),
        "core_persona": source.core_persona,
        "moral_code": list(source.moral_code),
        "quirks_flaws": list(source.quirks_flaws),
        "communication_style": list(source.communication_style),
        "initial_message": source.initial_message,
        "equipped": [it.model_dump() for it in equipped],
        "inventory": [it.model_dump() for it in inventory],
        "voice_anchors": [v.model_dump() for v in source.voice_anchors],
        "baseline_psyche": json.loads(source.baseline_psyche.model_dump_json()),
        "memory_shards": [m.model_dump() for m in source.memory_shards],
        "tags": list(tags),
        "creator": creator,
        "creator_notes": creator_notes,
        "unsupported_fields": dict(unsupported_fields),
        "version": version,
        "pending_deletion": False,
        "created_at": created_at,
    }

def _remap_character_items_for_world_update(
    raw_json: str,
    artifact_id_map: dict[str, str],
    valid_artifact_ids: set[str],
) -> tuple[str, bool]:
    """Remap or clear ItemInstance.lore_id after an in-place world edit or Copy-on-Write world fork."""
    items = coerce_item_list(json.loads(raw_json or "[]"))
    changed = False
    updated: list[ItemInstance] = []
    for it in items:
        if it.lore_id:
            if it.lore_id in artifact_id_map:
                mapped = artifact_id_map[it.lore_id]
                if mapped != it.lore_id:
                    it = it.model_copy(update={"lore_id": mapped})
                    changed = True
            elif it.lore_id not in valid_artifact_ids:
                next_flags = [f for f in it.flags if f != "artifact"]
                it = it.model_copy(update={"lore_id": None, "flags": next_flags})
                changed = True
        updated.append(it)
    return dump_items_json(updated), changed

def _merge_live_clerk_state_items(
    clerk_equipped: list[ItemInstance],
    clerk_inventory: list[ItemInstance],
    live_equipped: list[ItemInstance],
    live_inventory: list[ItemInstance],
) -> tuple[list[ItemInstance], list[ItemInstance]]:
    """Overlay live manual metadata edits and preserve live permanent items during Phase 5 post-clerk commit."""
    clerk_equipped = coerce_item_list(list(clerk_equipped))
    clerk_inventory = coerce_item_list(list(clerk_inventory))
    live_equipped = coerce_item_list(list(live_equipped))
    live_inventory = coerce_item_list(list(live_inventory))
    live_by_id: dict[str, ItemInstance] = {}
    live_by_key: dict[str, ItemInstance] = {}
    for li in [*live_equipped, *live_inventory]:
        live_by_id[li.id] = li
        k = normalize_item_key(li.name)
        if k and k not in live_by_key:
            live_by_key[k] = li

    def _overlay(items: list[ItemInstance]) -> list[ItemInstance]:
        out: list[ItemInstance] = []
        for it in items:
            live = live_by_id.get(it.id) or live_by_key.get(normalize_item_key(it.name))
            if live is not None:
                it = it.model_copy(
                    update={
                        "id": live.id,
                        "note": live.note,
                        "flags": list(live.flags),
                        "lore_id": live.lore_id,
                    }
                )
            out.append(it)
        return out

    merged_eq = _overlay(clerk_equipped)
    merged_inv = _overlay(clerk_inventory)

    present_ids = {x.id for x in [*merged_eq, *merged_inv]}
    present_keys = {normalize_item_key(x.name) for x in [*merged_eq, *merged_inv]}

    for li in live_equipped:
        k = normalize_item_key(li.name)
        if "permanent" in li.flags and li.id not in present_ids and k not in present_keys:
            merged_eq.append(li)
            present_ids.add(li.id)
            present_keys.add(k)
    for li in live_inventory:
        k = normalize_item_key(li.name)
        if "permanent" in li.flags and li.id not in present_ids and k not in present_keys:
            merged_inv.append(li)
            present_ids.add(li.id)
            present_keys.add(k)

    return merged_eq, merged_inv

def _sanitize_character_media(
    portraits: dict[str, str] | None, gallery: list[GalleryImage] | None
) -> tuple[dict[str, str], list[GalleryImage]]:
    """Filter out hallucinated LLM keys and ensure only valid emotion keys and media URLs persist."""
    clean_portraits: dict[str, str] = {}
    if portraits and isinstance(portraits, dict):
        for emotion, url in portraits.items():
            clean_emotion = str(emotion).strip().lower()
            if clean_emotion in VALID_EMOTIONS and isinstance(url, str):
                u = url.strip()
                if (
                    u.startswith("/api/media/")
                    or u.startswith("http://")
                    or u.startswith("https://")
                ):
                    clean_portraits[clean_emotion] = u

    clean_gallery: list[GalleryImage] = []
    if gallery and isinstance(gallery, list):
        for img in gallery:
            if isinstance(img, GalleryImage) and isinstance(img.url, str):
                u = img.url.strip()
                if (
                    u.startswith("/api/media/")
                    or u.startswith("http://")
                    or u.startswith("https://")
                ):
                    clean_gallery.append(img)
            elif isinstance(img, dict) and isinstance(img.get("url"), str):
                u = str(img["url"]).strip()
                if (
                    u.startswith("/api/media/")
                    or u.startswith("http://")
                    or u.startswith("https://")
                ):
                    clean_gallery.append(GalleryImage(**img))

    return clean_portraits, clean_gallery


def _is_valid_media_url(url: str) -> bool:
    u = url.strip()
    return u.startswith("/api/media/") or u.startswith("http://") or u.startswith("https://")


def _sanitize_persona_media(
    portrait_url: str | None, gallery: list[GalleryImage] | None
) -> tuple[str | None, list[GalleryImage]]:
    """Filter persona portrait URL and gallery entries to safe media URLs."""
    clean_portrait: str | None = None
    if isinstance(portrait_url, str) and portrait_url.strip() and _is_valid_media_url(portrait_url):
        clean_portrait = portrait_url.strip()

    clean_gallery: list[GalleryImage] = []
    if gallery and isinstance(gallery, list):
        for img in gallery:
            if isinstance(img, GalleryImage) and isinstance(img.url, str) and _is_valid_media_url(img.url):
                clean_gallery.append(img.model_copy(update={"url": img.url.strip()}))
            elif isinstance(img, dict) and isinstance(img.get("url"), str) and _is_valid_media_url(str(img["url"])):
                clean_gallery.append(GalleryImage(**{**img, "url": str(img["url"]).strip()}))

    return clean_portrait, clean_gallery

def slugify_tag(text: str) -> str:
    """Normalize tag string to lowercase kebab-case matching frontend slugifyTag."""
    cleaned = re.sub(r"[^\w\s-]", "", text.strip().lower())
    return re.sub(r"\s+", "-", cleaned)

_EMBED_SEMAPHORE = asyncio.Semaphore(8)

async def _compute_missing_embeddings(
    items: list[tuple[tuple[str, str, str], str]],
    existing_blobs: dict[tuple[str, str, str], bytes],
) -> dict[tuple[str, str, str], np.ndarray]:
    """Compute embeddings with bounded concurrency strictly for uncached (title, content, keywords_json) keys."""
    unique_missing: dict[tuple[str, str, str], str] = {}
    for cache_key, combined_text in items:
        if cache_key not in existing_blobs and cache_key not in unique_missing:
            unique_missing[cache_key] = combined_text
    if not unique_missing:
        return {}

    async def _embed_one(key: tuple[str, str, str], text: str) -> tuple[tuple[str, str, str], np.ndarray]:
        async with _EMBED_SEMAPHORE:
            import app.db.repository as repo_mod

            vec = await repo_mod.embed_text(text)
            return key, vec

    pairs = await asyncio.gather(*(_embed_one(k, txt) for k, txt in unique_missing.items()))
    return dict(pairs)

def utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _chunked(items: list[str], size: int = 500) -> list[list[str]]:
    """Split a list of IDs into SQLite parameter-safe batches."""
    return [items[i : i + size] for i in range(0, len(items), size)]


def _prune_vector_superseded_turn_ids(
    conn: sqlite3.Connection,
    turn_ids: list[str],
    *,
    campaign_id: str | None = None,
) -> None:
    """Clear or prune deleted turn_ids from vector_entries supersession columns."""
    if not turn_ids:
        return
    deleted_set = set(turn_ids)
    for batch in _chunked(turn_ids):
        placeholders = ",".join("?" for _ in batch)
        if campaign_id is not None:
            conn.execute(
                f"UPDATE vector_entries SET superseded_at_turn_id = NULL WHERE campaign_id = ? AND superseded_at_turn_id IN ({placeholders})",
                [campaign_id, *batch],
            )
        else:
            conn.execute(
                f"UPDATE vector_entries SET superseded_at_turn_id = NULL WHERE superseded_at_turn_id IN ({placeholders})",
                batch,
            )

    if campaign_id is not None:
        rows = conn.execute(
            "SELECT id, superseded_at_turn_ids_json FROM vector_entries WHERE campaign_id = ? AND superseded_at_turn_ids_json IS NOT NULL",
            (campaign_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, superseded_at_turn_ids_json FROM vector_entries WHERE superseded_at_turn_ids_json IS NOT NULL"
        ).fetchall()

    for row in rows:
        try:
            raw_list = json.loads(row["superseded_at_turn_ids_json"] or "[]")
        except Exception:
            raw_list = []
        if not isinstance(raw_list, list):
            continue
        filtered = [tid for tid in raw_list if isinstance(tid, str) and tid not in deleted_set]
        if len(filtered) != len(raw_list):
            next_json = json.dumps(filtered) if filtered else None
            conn.execute(
                "UPDATE vector_entries SET superseded_at_turn_ids_json = ? WHERE id = ?",
                (next_json, row["id"]),
            )


def _delete_campaign_rows(conn: sqlite3.Connection, campaign_id: str) -> None:
    """Delete a campaign, its turn tree, episodic/location vectors, and campaign-improvised spatial graph."""
    turn_ids = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM turn_nodes WHERE campaign_id = ?", (campaign_id,)
        ).fetchall()
    ]

    # 1. Remove campaign-scoped vector entries and vectors bound to improvised locations/containers/turns
    conn.execute("DELETE FROM vector_entries WHERE campaign_id = ?", (campaign_id,))
    if turn_ids:
        for batch in _chunked(turn_ids):
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM vector_entries WHERE anchor_turn_id IN ({placeholders})",
                batch,
            )
            conn.execute(
                f"""
                DELETE FROM vector_entries
                WHERE location_id IN (
                    SELECT id FROM location_nodes WHERE created_at_turn_id IN ({placeholders})
                )
                """,
                batch,
            )
            conn.execute(
                f"""
                DELETE FROM vector_entries
                WHERE container_id IN (
                    SELECT id FROM location_containers WHERE created_at_turn_id IN ({placeholders})
                )
                """,
                batch,
            )

    # 2. Delete the campaign first so ON DELETE CASCADE removes turn_nodes, world_state_snapshots,
    #    and character_states before we remove improvised location_nodes referenced by those snapshots.
    conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))

    # 3. Restore any base-world rows superseded during this campaign, then delete improvised spatial rows
    if turn_ids:
        for batch in _chunked(turn_ids):
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"UPDATE location_edges SET superseded_at_turn_id = NULL WHERE superseded_at_turn_id IN ({placeholders})",
                batch,
            )
            conn.execute(
                f"UPDATE location_nodes SET superseded_at_turn_id = NULL WHERE superseded_at_turn_id IN ({placeholders})",
                batch,
            )
        _prune_vector_superseded_turn_ids(conn, turn_ids)
        for batch in _chunked(turn_ids):
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM location_edges WHERE created_at_turn_id IN ({placeholders})",
                batch,
            )
        for batch in _chunked(turn_ids):
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM location_nodes WHERE created_at_turn_id IN ({placeholders})",
                batch,
            )
        for batch in _chunked(turn_ids):
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM location_containers WHERE created_at_turn_id IN ({placeholders})",
                batch,
            )

STAGED_CHARACTER_OWNERSHIP_TTL_SECONDS = 3600  # 1 hour for uncommitted character drafts

WEBAUTHN_CHALLENGE_TTL_SECONDS = 300  # 5 minutes


_CHARACTER_MEDIA_URL_RE = re.compile(
    r"/api/media/characters/([^/]+)/(portraits|gallery)/([^/?#]+)"
)
_PUBLIC_CHARACTER_MEDIA_URL_RE = re.compile(
    r"/api/media/public/(v\d+)/characters/([^/]+)/(portraits|gallery)/([^/?#]+)"
)


def is_public_character_media_url(url: str | None) -> bool:
    """Return True when url points to a shared read-only public character media asset."""
    return bool(_PUBLIC_CHARACTER_MEDIA_URL_RE.search(url or ""))


class RepositoryBase:
    """Core SQLite connection, media helpers, and vector/provider bindings."""

    def __init__(self, db_path: str, media_dir: str | None = None) -> None:
        self.db_path = db_path
        self.media_dir = media_dir or str(Path(db_path).resolve().parent / "data" / "media")
        self.db = ConnectionManager(
            db_path=self.db_path,
            media_dir=self.media_dir,
            connect_fn=self._open_connection_via_facade,
        )
        self.vector_store = VectorStore(db_path)

    def _copy_character_media(self, src_character_id: str, dst_character_id: str) -> None:
        """Deprecated no-op: unified media_assets shares assets without CoW file duplication."""
        return

    def _delete_character_media(self, character_id: str) -> None:
        """Safely remove a character's legacy static media directory from disk if present."""
        try:
            c_media = safe_resolve_character_media_dir(self.media_dir, character_id)
            if c_media.exists():
                shutil.rmtree(c_media, ignore_errors=True)
        except Exception as exc:
            logger.warning(
                "Skipped deleting character media for '%s': %s",
                sanitize_log_value(character_id),
                sanitize_log_value(exc),
            )

    def _world_media_file_exists(self, media_type: str, filename: str) -> bool:
        """Return True when a world media asset file exists within assets/ or legacy worlds/ dir."""
        cat = "videos" if media_type == "video" else ("audio" if media_type == "audio" else "images")
        try:
            from app.security.media_path import safe_resolve_asset_file_path

            asset_path = safe_resolve_asset_file_path(self.media_dir, cat, filename)
            if asset_path.is_file():
                return True
        except (PathTraversalError, ValueError):
            pass
        if cat in ("images", "audio"):
            try:
                fpath = safe_resolve_world_media_file_path(
                    self.media_dir, world_media_category_dir(media_type), filename
                )
                return fpath.is_file()
            except (PathTraversalError, ValueError):
                return False
        return False

    def _delete_world_media_file(self, media_type: str, filename: str) -> None:
        """Safely unlink a single world media asset file from assets/ or legacy worlds/ dir."""
        cat = "videos" if media_type == "video" else ("audio" if media_type == "audio" else "images")
        try:
            from app.security.media_path import safe_resolve_asset_file_path

            asset_path = safe_resolve_asset_file_path(self.media_dir, cat, filename)
            if asset_path.is_file():
                asset_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.warning(
                "Skipped deleting asset media '%s': %s",
                sanitize_log_value(filename),
                sanitize_log_value(exc),
            )
        if cat in ("images", "audio"):
            try:
                fpath = safe_resolve_world_media_file_path(
                    self.media_dir, world_media_category_dir(media_type), filename
                )
                if fpath.is_file():
                    fpath.unlink(missing_ok=True)
            except Exception as exc:
                logger.warning(
                    "Skipped deleting world media '%s': %s",
                    sanitize_log_value(filename),
                    sanitize_log_value(exc),
                )

    def _reconcile_media_url(
        self,
        url: str,
        *,
        expected_category: str,
        source_char_id: str,
        target_char_id: str,
    ) -> str:
        """Preserve shared /api/media/assets/* and /api/media/public/* URLs without CoW copying."""
        return url

    def _reconcile_character_media_for_id(
        self,
        source_char_id: str,
        target_char_id: str,
        portraits: dict[str, str],
        gallery: list[GalleryImage],
    ) -> tuple[dict[str, str], list[GalleryImage]]:
        """Rewrite forked or inherited local character media URLs to target_char_id."""
        reconciled_portraits = {
            emotion: self._reconcile_media_url(
                url,
                expected_category="portraits",
                source_char_id=source_char_id,
                target_char_id=target_char_id,
            )
            for emotion, url in portraits.items()
        }
        reconciled_gallery = [
            img.model_copy(
                update={
                    "url": self._reconcile_media_url(
                        img.url,
                        expected_category="gallery",
                        source_char_id=source_char_id,
                        target_char_id=target_char_id,
                    )
                }
            )
            for img in gallery
        ]
        return reconciled_portraits, reconciled_gallery

    @property
    def providers(self) -> ProviderStore:
        """Provider persistence bound to this repository's database."""
        return ProviderStore(self.db_path, db=self.db)

    def _open_connection_via_facade(self) -> sqlite3.Connection:
        return self._connect()

    def _connect(self) -> sqlite3.Connection:
        return self.db.open_raw_connection()

    def vacuum_and_checkpoint_wal(self) -> tuple[int, int]:
        """Truncate the WAL and run VACUUM to reclaim freed SQLite pages on disk.

        Returns ``(bytes_before, bytes_after)`` of the primary database file.
        """
        return self.db.vacuum_and_checkpoint_wal()
