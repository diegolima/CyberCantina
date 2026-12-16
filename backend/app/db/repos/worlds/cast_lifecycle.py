"""World-bundled cast lifecycle helpers for world CoW forks, saves, deletes, and pruning."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterable, Mapping
from typing import Any

from app.db.repos.base import (
    _build_character_version_snapshot,
    _remap_character_items_for_world_update,
    _sanitize_character_media,
    slugify_tag,
    utc_now_iso,
)
from app.db.repos.character_clone_helpers import (
    insert_character_row_conn,
    parse_character_row_record,
)
from app.db.repos.character_routine_helpers import (
    remap_and_prune_character_default_routine,
    sanitize_character_default_routine,
    serialize_character_default_routine,
)
from app.schemas.character import MemoryShard, coerce_item_list, normalize_address_aliases


def count_active_bundled_cast_conn(conn: sqlite3.Connection, world_id: str) -> int:
    """Return the count of non-deleted world_bundled characters linked to world_id."""
    row = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM characters
        WHERE world_id = ? AND character_scope = 'world_bundled' AND origin_campaign_id IS NULL AND pending_deletion = 0
        """,
        (world_id,),
    ).fetchone()
    return int(row["cnt"]) if row else 0


def count_active_campaign_created_cast_conn(
    conn: sqlite3.Connection,
    campaign_id: str,
    enrolled_char_ids: Iterable[str],
) -> int:
    """Return the count of non-deleted campaign-origin NPCs active on the branch."""
    ids = [str(cid) for cid in enrolled_char_ids if cid]
    if not ids:
        return 0
    placeholders = ",".join("?" for _ in ids)
    row = conn.execute(
        f"""
        SELECT COUNT(*) AS cnt
        FROM characters
        WHERE id IN ({placeholders})
          AND character_scope = 'world_bundled'
          AND origin_campaign_id = ?
          AND pending_deletion = 0
        """,
        (*ids, campaign_id),
    ).fetchone()
    return int(row["cnt"]) if row else 0


def mark_world_cast_pending_deletion_conn(conn: sqlite3.Connection, world_id: str) -> None:
    """Soft-delete active base world-bundled cast members alongside their parent world."""
    conn.execute(
        """
        UPDATE characters
        SET pending_deletion = 1
        WHERE world_id = ? AND character_scope = 'world_bundled' AND origin_campaign_id IS NULL AND pending_deletion = 0
        """,
        (world_id,),
    )


def prune_unreferenced_world_bundled_cast_conn(
    conn: sqlite3.Connection,
    repo: Any,
    world_id: str,
) -> list[str]:
    """Hard-delete unreferenced world_bundled cast BEFORE deleting the parent world (FK-safe).

    Deleting unreferenced bundled rows before `DELETE FROM worlds` prevents SQLite's
    `ON DELETE SET NULL` from firing `trg_characters_world_bundled_update`.
    """
    rows = conn.execute(
        """
        SELECT c.id
        FROM characters c
        WHERE c.world_id = ?
          AND c.character_scope = 'world_bundled'
          AND NOT EXISTS (
              SELECT 1 FROM campaign_characters cc WHERE cc.character_id = c.id
          )
          AND NOT EXISTS (
              SELECT 1 FROM campaigns camp WHERE camp.character_id = c.id
          )
          AND NOT EXISTS (
              SELECT 1 FROM character_states cs WHERE cs.character_id = c.id
          )
        """,
        (world_id,),
    ).fetchall()

    pruned_ids: list[str] = []
    for r in rows:
        c_id = str(r["id"])
        conn.execute("DELETE FROM vector_entries WHERE character_id = ?", (c_id,))
        conn.execute("DELETE FROM characters WHERE id = ?", (c_id,))
        pruned_ids.append(c_id)
        repo._delete_character_media(c_id)
    if pruned_ids:
        orphan_assets = repo.gc_unreferenced_character_assets(conn)
        for oa in orphan_assets:
            repo._unlink_asset_file(oa)
    return pruned_ids


def _copy_character_shard_vectors_conn(
    conn: sqlite3.Connection,
    repo: Any,
    *,
    old_id: str,
    new_id: str,
    target_world_id: str,
    shards: list[MemoryShard],
) -> None:
    """Copy existing character_shard vectors to new_id without re-embedding when available."""
    old_vec_rows = conn.execute(
        """
        SELECT title, content, keywords_json, embedding_blob, emotional_weight, embedding_fingerprint
        FROM vector_entries
        WHERE character_id = ? AND source_type = 'character_shard'
        """,
        (old_id,),
    ).fetchall()
    vec_by_key = {
        (r["title"], r["content"], r["keywords_json"]): (
            r["embedding_blob"],
            r["embedding_fingerprint"] if "embedding_fingerprint" in r.keys() else "",
        )
        for r in old_vec_rows
        if r["embedding_blob"]
    }
    for idx, shard in enumerate(shards):
        shard_id = f"shard_{new_id}_{idx}"
        kw_json = json.dumps(shard.keywords)
        hit = vec_by_key.get((shard.title, shard.content, kw_json))
        if hit is not None:
            blob, fp = hit
            conn.execute(
                """
                INSERT INTO vector_entries (
                    id, source_type, world_id, character_id, campaign_id,
                    anchor_turn_id, title, content, keywords_json, embedding_blob,
                    embedding_fingerprint, emotional_weight
                )
                VALUES (?, 'character_shard', ?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?)
                """,
                (shard_id, target_world_id, new_id, shard.title, shard.content, kw_json, blob, fp or "", float(shard.emotional_weight)),
            )
        else:
            repo.vector_store.upsert_entry(
                entry_id=shard_id,
                source_type="character_shard",
                world_id=target_world_id,
                character_id=new_id,
                title=shard.title,
                content=shard.content,
                keywords=shard.keywords,
                emotional_weight=shard.emotional_weight,
                embedding=None,
                conn=conn,
            )


def _clone_single_bundled_member_conn(
    conn: sqlite3.Connection,
    repo: Any,
    row: sqlite3.Row,
    *,
    target_world_id: str,
    owner_id: str | None,
    loc_id_map: Mapping[str, str],
    valid_loc_ids: set[str],
    valid_edge_pairs: set[tuple[str, str]],
    art_map: Mapping[str, str],
    valid_arts: set[str],
    remap_artifacts: bool,
    ts: str,
    starting_location_override_id: str | None = None,
) -> tuple[str, str]:
    """Clone one world_bundled row + version snapshot + vectors onto target_world_id."""
    old_id = str(row["id"])
    row_keys = row.keys()
    parsed_shards = [
        MemoryShard.model_validate(m)
        for m in json.loads((row["memory_shards_json"] if "memory_shards_json" in row_keys else "[]") or "[]")
    ]
    src_rec = parse_character_row_record(row, parsed_shards)
    new_id = f"char_{uuid.uuid4().hex[:10]}"

    eff_owner = owner_id if owner_id is not None else (row["owner_id"] if "owner_id" in row_keys else None)
    raw_default_loc = (
        starting_location_override_id
        if starting_location_override_id is not None
        else src_rec.default_starting_location_id
    )
    mapped_loc = loc_id_map.get(raw_default_loc) if raw_default_loc else None
    next_default_loc = mapped_loc if mapped_loc in valid_loc_ids else None

    next_routine = None
    if src_rec.default_routine is not None:
        remapped_json = remap_and_prune_character_default_routine(
            serialize_character_default_routine(src_rec.default_routine),
            valid_loc_ids=valid_loc_ids,
            valid_edge_pairs=valid_edge_pairs,
            loc_id_map=loc_id_map,
        )
        if remapped_json:
            next_routine = sanitize_character_default_routine(
                conn, target_world_id, json.loads(remapped_json)
            )
    next_routine_json = serialize_character_default_routine(next_routine)

    raw_eq_json = (row["equipped_json"] if "equipped_json" in row_keys else "[]") or "[]"
    raw_inv_json = (row["inventory_json"] if "inventory_json" in row_keys else "[]") or "[]"
    loc_map_dict = dict(loc_id_map) if loc_id_map is not None else None
    if remap_artifacts or loc_map_dict is not None or valid_edge_pairs:
        remapped_eq_json, _ = _remap_character_items_for_world_update(
            raw_eq_json,
            art_map,
            valid_arts,
            loc_id_map=loc_map_dict,
            valid_edge_pairs=valid_edge_pairs,
            remap_lore=remap_artifacts,
        )
        remapped_inv_json, _ = _remap_character_items_for_world_update(
            raw_inv_json,
            art_map,
            valid_arts,
            loc_id_map=loc_map_dict,
            valid_edge_pairs=valid_edge_pairs,
            remap_lore=remap_artifacts,
        )
    else:
        remapped_eq_json = raw_eq_json
        remapped_inv_json = raw_inv_json
    remapped_eq_items = coerce_item_list(json.loads(remapped_eq_json))
    remapped_inv_items = coerce_item_list(json.loads(remapped_inv_json))

    clean_p, clean_g = _sanitize_character_media(src_rec.portraits, src_rec.gallery)
    rec_p, rec_g = repo._reconcile_character_media_for_id(old_id, new_id, clean_p, clean_g)
    clean_tags = [slugify_tag(t) for t in src_rec.tags if t and t.strip()]
    clean_aliases = normalize_address_aliases(src_rec.address_aliases)

    cloned_draft = src_rec.model_copy(
        update={
            "default_starting_location_id": next_default_loc,
            "default_routine": next_routine,
            "equipped": remapped_eq_items,
            "inventory": remapped_inv_items,
            "portraits": rec_p,
            "gallery": rec_g,
            "tags": clean_tags,
            "address_aliases": clean_aliases,
        }
    )
    insert_character_row_conn(
        conn,
        character_id=new_id,
        owner_id=eff_owner,
        character_scope="world_bundled",
        world_id=target_world_id,
        default_loc_id=next_default_loc,
        default_routine_json=next_routine_json,
        draft=cloned_draft,
        equipped_json=remapped_eq_json,
        inventory_json=remapped_inv_json,
        clean_tags=clean_tags,
        address_aliases_json=json.dumps(clean_aliases),
        creator_str=(src_rec.creator or "").strip(),
        creator_notes_str=(src_rec.creator_notes or "").strip(),
        portraits_json=json.dumps(rec_p),
        gallery_json=json.dumps([img.model_dump() for img in rec_g]),
        now=ts,
    )

    snap = _build_character_version_snapshot(
        character_id=new_id,
        character_scope="world_bundled",
        world_id=target_world_id,
        default_starting_location_id=next_default_loc,
        default_routine=next_routine,
        source=cloned_draft,
        physical_appearance=cloned_draft.physical_appearance,
        modifications=list(cloned_draft.modifications),
        equipped=cloned_draft.equipped,
        inventory=cloned_draft.inventory,
        tags=clean_tags,
        address_aliases=clean_aliases,
        creator=(cloned_draft.creator or "").strip(),
        creator_notes=(cloned_draft.creator_notes or "").strip(),
        unsupported_fields=cloned_draft.unsupported_fields or {},
        version=1,
        created_at=ts,
    )
    conn.execute(
        "INSERT INTO character_versions (id, character_id, version, data_json, created_at) VALUES (?, ?, 1, ?, ?)",
        (f"cver_{new_id}_1", new_id, json.dumps(snap), ts),
    )

    _copy_character_shard_vectors_conn(
        conn,
        repo,
        old_id=old_id,
        new_id=new_id,
        target_world_id=target_world_id,
        shards=cloned_draft.memory_shards,
    )
    return old_id, new_id


def clone_world_bundled_cast_conn(
    conn: sqlite3.Connection,
    repo: Any,
    *,
    source_world_id: str,
    target_world_id: str,
    owner_id: str | None = None,
    loc_id_map: Mapping[str, str],
    valid_loc_ids: set[str],
    valid_edge_pairs: set[tuple[str, str]],
    artifact_id_map: Mapping[str, str] | None = None,
    valid_artifact_ids: set[str] | None = None,
    mark_source_pending_deletion: bool = False,
    filter_char_ids: Iterable[str] | None = None,
    now: str | None = None,
) -> dict[str, str]:
    """Clone active world_bundled characters from source_world_id onto target_world_id."""
    ts = now or utc_now_iso()
    rows = conn.execute(
        """
        SELECT *
        FROM characters
        WHERE world_id = ? AND character_scope = 'world_bundled' AND origin_campaign_id IS NULL AND pending_deletion = 0
        ORDER BY created_at ASC, rowid ASC
        """,
        (source_world_id,),
    ).fetchall()
    allowed_filter = {str(cid) for cid in filter_char_ids} if filter_char_ids is not None else None
    remap_artifacts = artifact_id_map is not None or valid_artifact_ids is not None
    art_map = dict(artifact_id_map or {})
    valid_arts = set(valid_artifact_ids) if valid_artifact_ids is not None else set(art_map.values())
    cloned_map: dict[str, str] = {}

    for row in rows:
        if allowed_filter is not None and str(row["id"]) not in allowed_filter:
            continue
        old_id, new_id = _clone_single_bundled_member_conn(
            conn,
            repo,
            row,
            target_world_id=target_world_id,
            owner_id=owner_id,
            loc_id_map=loc_id_map,
            valid_loc_ids=valid_loc_ids,
            valid_edge_pairs=valid_edge_pairs,
            art_map=art_map,
            valid_arts=valid_arts,
            remap_artifacts=remap_artifacts,
            ts=ts,
        )
        cloned_map[old_id] = new_id

    if mark_source_pending_deletion and cloned_map:
        for old_cid in cloned_map:
            conn.execute("UPDATE characters SET pending_deletion = 1 WHERE id = ?", (old_cid,))
    return cloned_map


def clone_campaign_created_cast_conn(
    conn: sqlite3.Connection,
    repo: Any,
    *,
    campaign_id: str,
    target_world_id: str,
    owner_id: str | None = None,
    leaf_character_locations: Mapping[str, str | None],
    loc_id_map: Mapping[str, str],
    valid_loc_ids: set[str],
    valid_edge_pairs: set[tuple[str, str]],
    artifact_id_map: Mapping[str, str] | None = None,
    valid_artifact_ids: set[str] | None = None,
    now: str | None = None,
) -> dict[str, str]:
    """Promote active-branch campaign-created NPCs onto target_world_id as base world_bundled cast."""
    enrolled_ids = [str(cid) for cid in leaf_character_locations if cid]
    if not enrolled_ids:
        return {}
    placeholders = ",".join("?" for _ in enrolled_ids)
    rows = conn.execute(
        f"""
        SELECT *
        FROM characters
        WHERE id IN ({placeholders})
          AND character_scope = 'world_bundled'
          AND origin_campaign_id = ?
          AND pending_deletion = 0
        ORDER BY created_at ASC, rowid ASC
        """,
        (*enrolled_ids, campaign_id),
    ).fetchall()
    ts = now or utc_now_iso()
    remap_artifacts = artifact_id_map is not None or valid_artifact_ids is not None
    art_map = dict(artifact_id_map or {})
    valid_arts = set(valid_artifact_ids) if valid_artifact_ids is not None else set(art_map.values())
    cloned_map: dict[str, str] = {}

    for row in rows:
        old_id = str(row["id"])
        _, new_id = _clone_single_bundled_member_conn(
            conn,
            repo,
            row,
            target_world_id=target_world_id,
            owner_id=owner_id,
            loc_id_map=loc_id_map,
            valid_loc_ids=valid_loc_ids,
            valid_edge_pairs=valid_edge_pairs,
            art_map=art_map,
            valid_arts=valid_arts,
            remap_artifacts=remap_artifacts,
            ts=ts,
            starting_location_override_id=leaf_character_locations.get(old_id),
        )
        cloned_map[old_id] = new_id
    return cloned_map
