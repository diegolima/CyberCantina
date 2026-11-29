"""Character updates, version history snapshots/restores, and campaign memory edits."""

from __future__ import annotations

import json
from typing import Any
import uuid
import numpy as np
from app.db.vector_store import (
    _resolve_batch_embeddings,
    combine_entry_text,
    current_embedding_fingerprint,
)
from app.schemas.character import (
    CharacterRecord,
    CharacterUpdatePayload,
    CharacterVersionSummary,
    ItemInstance,
    MemoryShard,
    canonicalize_legacy_fields_into_unsupported,
    dump_items_json,
    merge_superseded_turn_ids,
)
from app.schemas.turn import CampaignStateBundle
from app.db.repos.base import (
    _validate_world_artifact_lore_id,
    _sanitize_character_media,
    slugify_tag,
    utc_now_iso,
)


class CharacterVersionsMixin:
    """Character updates, version history snapshots/restores, and campaign memory edits."""

    def get_campaign_character_memories(
        self,
        campaign_id: str,
        character_id: str,
        valid_turn_ids: set[str] | None = None,
    ) -> list[MemoryShard] | None:
        """Return campaign-scoped memory shards for a character if customized, or None."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT memory_shards_json FROM campaign_character_memories WHERE campaign_id = ? AND character_id = ?",
                (campaign_id, character_id),
            ).fetchone()
            if not row:
                return None
            result: list[MemoryShard] = []
            for idx, m in enumerate(json.loads(row["memory_shards_json"] or "[]")):
                shard = MemoryShard.model_validate(m)
                if not shard.id:
                    shard.id = f"shard_{character_id}_{idx}"
                if self._is_shard_active_on_branch(shard, valid_turn_ids):
                    result.append(shard)
            return result
        finally:
            conn.close()

    def get_raw_campaign_character_memories(
        self, campaign_id: str, character_id: str
    ) -> list[MemoryShard]:
        """Return all stored campaign memory shards (across all branches), or initialized from base character."""
        existing = self.get_campaign_character_memories(
            campaign_id, character_id, valid_turn_ids=None
        )
        if existing is not None:
            return existing
        base_char = self.get_character(character_id)
        return [
            shard.model_copy(
                update={"id": shard.id or f"shard_{character_id}_{idx}"}
            )
            for idx, shard in enumerate(base_char.memory_shards)
        ]

    @staticmethod
    def _canonical_campaign_shard_vector_id(
        campaign_id: str, character_id: str, shard_id: str
    ) -> str:
        return f"shard_{campaign_id}_{character_id}_{shard_id}"

    def _prepare_final_campaign_shards(
        self,
        *,
        campaign: Any,
        character_id: str,
        memory_shards: list[MemoryShard],
        preserve_other_branches: bool,
    ) -> list[MemoryShard]:
        """Assign stable non-empty IDs and merge inactive sibling-branch shards when requested."""
        final_shards: list[MemoryShard] = []
        used_ids: set[str] = set()
        for idx, s in enumerate(memory_shards):
            cand_id = (s.id or "").strip()
            if not cand_id or cand_id in used_ids:
                cand_id = f"shard_{character_id}_{idx}"
                while cand_id in used_ids:
                    cand_id = f"shard_{character_id}_{idx}_{uuid.uuid4().hex[:6]}"
                s = s.model_copy(update={"id": cand_id})
            used_ids.add(cand_id)
            final_shards.append(s)

        if preserve_other_branches and campaign.active_leaf_turn_id:
            branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
            valid_turn_ids = {t.id for t in branch_turns}
            raw_existing = self.get_campaign_character_memories(
                campaign.id, character_id, valid_turn_ids=None
            )
            if raw_existing:
                active_ids = {s.id for s in final_shards if s.id}
                for raw_shard in raw_existing:
                    if (
                        not self._is_shard_active_on_branch(raw_shard, valid_turn_ids)
                        and raw_shard.id not in active_ids
                    ):
                        final_shards.append(raw_shard)
                        if raw_shard.id:
                            active_ids.add(raw_shard.id)
        return final_shards

    def update_campaign_character_memories(
        self,
        campaign_id: str,
        character_id: str,
        memory_shards: list[MemoryShard],
        shard_embeddings: dict[str, tuple[np.ndarray, str]] | dict[int, np.ndarray] | None = None,
        owner_id: str | None = None,
        preserve_other_branches: bool = True,
    ) -> CampaignStateBundle:
        """Persist campaign-scoped character memories and incrementally sync vector entries."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        # Ensure character exists
        self.get_character(character_id)
        now = utc_now_iso()

        final_shards = self._prepare_final_campaign_shards(
            campaign=campaign,
            character_id=character_id,
            memory_shards=memory_shards,
            preserve_other_branches=preserve_other_branches,
        )
        shards_json = json.dumps([m.model_dump() for m in final_shards])
        current_fp = current_embedding_fingerprint()

        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO campaign_character_memories (campaign_id, character_id, memory_shards_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(campaign_id, character_id) DO UPDATE SET
                    memory_shards_json = excluded.memory_shards_json,
                    updated_at = excluded.updated_at
                """,
                (campaign_id, character_id, shards_json, now),
            )
            existing_rows = conn.execute(
                """
                SELECT id, title, content, keywords_json, embedding_blob, embedding_fingerprint,
                       anchor_turn_id, superseded_at_turn_id, superseded_at_turn_ids_json,
                       emotional_weight
                FROM vector_entries
                WHERE campaign_id = ? AND character_id = ? AND source_type = 'character_shard'
                """,
                (campaign_id, character_id),
            ).fetchall()

            existing_by_id = {r["id"]: r for r in existing_rows}
            existing_by_content: dict[tuple[str, str, str], tuple[np.ndarray, str]] = {}
            for r in existing_rows:
                r_fp = r["embedding_fingerprint"]
                r_blob = r["embedding_blob"]
                if r_fp == current_fp and r_blob:
                    vec = np.frombuffer(r_blob, dtype=np.float32).copy()
                    if vec.size > 0:
                        existing_by_content[(r["title"], r["content"], r["keywords_json"])] = (vec, r_fp)

            desired_ids = {
                self._canonical_campaign_shard_vector_id(campaign_id, character_id, str(shard.id))
                for shard in final_shards
            }
            stale_ids = [rid for rid in existing_by_id if rid not in desired_ids]
            if stale_ids:
                placeholders = ",".join("?" for _ in stale_ids)
                conn.execute(
                    f"DELETE FROM vector_entries WHERE id IN ({placeholders})",
                    stale_ids,
                )

            for idx, shard in enumerate(final_shards):
                shard_key = str(shard.id)
                vec_id = self._canonical_campaign_shard_vector_id(
                    campaign_id, character_id, shard_key
                )
                kw_json = json.dumps(shard.keywords)
                content_key = (shard.title, shard.content, kw_json)
                clean_sup_ids = merge_superseded_turn_ids(None, shard.superseded_at_turn_ids)
                sup_ids_json = json.dumps(clean_sup_ids) if clean_sup_ids else None

                existing_row = existing_by_id.get(vec_id)
                clean_ew = round(max(0.0, min(1.0, float(shard.emotional_weight))), 4)
                existing_ew = existing_row["emotional_weight"] if existing_row is not None else None
                if (
                    existing_row is not None
                    and existing_row["embedding_fingerprint"] == current_fp
                    and existing_row["embedding_blob"]
                    and (existing_row["title"], existing_row["content"], existing_row["keywords_json"]) == content_key
                    and existing_row["anchor_turn_id"] == shard.anchor_turn_id
                    and existing_row["superseded_at_turn_id"] == shard.superseded_at_turn_id
                    and existing_row["superseded_at_turn_ids_json"] == sup_ids_json
                    and existing_ew == clean_ew
                ):
                    continue

                precomputed_vec: np.ndarray | None = None
                precomputed_fp: str | None = None
                if shard_embeddings:
                    if shard_key in shard_embeddings:
                        val = shard_embeddings[shard_key]  # type: ignore[index]
                        if isinstance(val, tuple):
                            precomputed_vec, precomputed_fp = val
                        else:
                            precomputed_vec = val
                    elif idx in shard_embeddings:
                        val_i = shard_embeddings[idx]  # type: ignore[index]
                        if isinstance(val_i, tuple):
                            precomputed_vec, precomputed_fp = val_i
                        else:
                            precomputed_vec = val_i

                if precomputed_vec is None and content_key in existing_by_content:
                    precomputed_vec, precomputed_fp = existing_by_content[content_key]

                self.vector_store.upsert_entry(
                    entry_id=vec_id,
                    source_type="character_shard",
                    character_id=character_id,
                    world_id=campaign.world_id,
                    campaign_id=campaign_id,
                    anchor_turn_id=shard.anchor_turn_id,
                    superseded_at_turn_id=shard.superseded_at_turn_id,
                    superseded_at_turn_ids=clean_sup_ids,
                    title=shard.title,
                    content=shard.content,
                    keywords=shard.keywords,
                    embedding=precomputed_vec,
                    embedding_fingerprint=precomputed_fp,
                    emotional_weight=shard.emotional_weight,
                    conn=conn,
                )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    async def aupdate_campaign_character_memories(
        self,
        campaign_id: str,
        character_id: str,
        memory_shards: list[MemoryShard],
        owner_id: str | None = None,
        preserve_other_branches: bool = True,
    ) -> CampaignStateBundle:
        """Asynchronously compute embeddings only for new, edited, or stale campaign memory shards."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        final_shards = self._prepare_final_campaign_shards(
            campaign=campaign,
            character_id=character_id,
            memory_shards=memory_shards,
            preserve_other_branches=preserve_other_branches,
        )
        current_fp = current_embedding_fingerprint()
        cached_keys: set[tuple[str, str, str]] = set()
        if final_shards:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT title, content, keywords_json, embedding_blob, embedding_fingerprint
                    FROM vector_entries
                    WHERE campaign_id = ? AND character_id = ? AND source_type = 'character_shard'
                    """,
                    (campaign_id, character_id),
                ).fetchall()
                for r in rows:
                    if r["embedding_fingerprint"] == current_fp and r["embedding_blob"]:
                        cached_keys.add((r["title"], r["content"], r["keywords_json"]))
            finally:
                conn.close()

        shards_to_embed = [
            shard
            for shard in final_shards
            if (shard.title, shard.content, json.dumps(shard.keywords)) not in cached_keys
        ]
        shard_embeddings: dict[str, tuple[np.ndarray, str]] = {}
        if shards_to_embed:
            texts = [
                combine_entry_text(shard.title, shard.content, shard.keywords)
                for shard in shards_to_embed
            ]
            computed_vecs, actual_fp = await _resolve_batch_embeddings(texts, is_query=False)
            for shard, vec in zip(shards_to_embed, computed_vecs, strict=True):
                shard_embeddings[str(shard.id)] = (vec, actual_fp)

        return self.update_campaign_character_memories(
            campaign_id=campaign_id,
            character_id=character_id,
            memory_shards=final_shards,
            shard_embeddings=shard_embeddings,
            owner_id=owner_id,
            preserve_other_branches=False,
        )

    def update_character(
        self,
        character_id: str,
        payload: CharacterUpdatePayload,
        shard_embeddings: dict[int, np.ndarray] | None = None,
        owner_id: str | None = None,
    ) -> CharacterRecord:
        """Update a character in-place if unused, or silently fork a new Copy-on-Write version if used by campaigns."""
        orig = self.get_character(character_id, owner_id=owner_id)
        now = utc_now_iso()
        target_world_id = payload.world_id if payload.world_id is not None else orig.world_id

        conn = self._connect()
        copied_media_for: str | None = None
        try:
            c_owner_row = conn.execute(
                "SELECT owner_id, seed_key, seed_version, seed_modified, dismissed_seed_version FROM characters WHERE id = ?",
                (character_id,),
            ).fetchone()
            c_owner_keys = c_owner_row.keys() if c_owner_row else ()
            effective_owner_id = (
                c_owner_row["owner_id"]
                if c_owner_row and "owner_id" in c_owner_keys
                else owner_id
            )
            seed_key = c_owner_row["seed_key"] if c_owner_row else None
            seed_version = c_owner_row["seed_version"] if c_owner_row else None
            prev_seed_modified = int(c_owner_row["seed_modified"] or 0) if c_owner_row else 0
            next_seed_modified = 1 if seed_key else prev_seed_modified
            dismissed_seed_version = (
                c_owner_row["dismissed_seed_version"]
                if c_owner_row and "dismissed_seed_version" in c_owner_keys
                else None
            )

            usage_row = conn.execute(
                """
                SELECT COUNT(DISTINCT campaign_id) AS cnt
                FROM (
                    SELECT campaign_id FROM campaign_characters WHERE character_id = ?
                    UNION
                    SELECT id AS campaign_id FROM campaigns WHERE character_id = ?
                )
                """,
                (character_id, character_id),
            ).fetchone()
            campaigns_using = int(usage_row["cnt"]) if usage_row else 0

            # Cache existing shard vector blobs matching the active embedding space
            current_fp = current_embedding_fingerprint()
            vec_rows = conn.execute(
                """
                SELECT title, content, keywords_json, embedding_blob, embedding_fingerprint
                FROM vector_entries
                WHERE character_id = ? AND source_type = 'character_shard'
                """,
                (character_id,),
            ).fetchall()
            existing_shard_blobs: dict[tuple[str, str, str], bytes] = {
                (r["title"], r["content"], r["keywords_json"]): bytes(r["embedding_blob"])
                for r in vec_rows
                if r["embedding_fingerprint"] == current_fp and r["embedding_blob"]
            }

            orig_lore_ids = {
                it.lore_id
                for it in [*orig.equipped, *orig.inventory]
                if it.lore_id
            }

            def _sanitize_world_character_items(items: list[ItemInstance]) -> list[ItemInstance]:
                cleaned_list: list[ItemInstance] = []
                for it in items:
                    if it.lore_id:
                        if target_world_id != orig.world_id and it.lore_id in orig_lore_ids:
                            try:
                                _validate_world_artifact_lore_id(conn, target_world_id, it.lore_id)
                            except ValueError:
                                it = it.model_copy(
                                    update={
                                        "lore_id": None,
                                        "flags": [f for f in it.flags if f != "artifact"],
                                    }
                                )
                        else:
                            _validate_world_artifact_lore_id(conn, target_world_id, it.lore_id)
                    cleaned_list.append(it)
                return cleaned_list

            clean_equipped_items = _sanitize_world_character_items(payload.equipped)
            clean_inventory_items = _sanitize_world_character_items(payload.inventory)

            equipped_json = dump_items_json(clean_equipped_items)
            inventory_json = dump_items_json(clean_inventory_items)
            voice_json = json.dumps([v.model_dump() for v in payload.voice_anchors])
            psyche_json = payload.baseline_psyche.model_dump_json()
            shards_json = json.dumps([m.model_dump() for m in payload.memory_shards])
            clean_tags = [slugify_tag(t) for t in payload.tags if t and t.strip()]
            tags_json = json.dumps(clean_tags)
            creator_str = payload.creator.strip()
            creator_notes_str = payload.creator_notes.strip()
            portraits_dict = (
                payload.portraits
                if "portraits" in payload.model_fields_set
                else orig.portraits
            )
            gallery_list = (
                payload.gallery
                if "gallery" in payload.model_fields_set
                else orig.gallery
            )
            clean_p, clean_g = _sanitize_character_media(portraits_dict, gallery_list)
            if owner_id is not None:
                urls_to_check: list[str | None] = list(clean_p.values())
                for img in clean_g:
                    urls_to_check.append(img.url)
                    if img.video_url:
                        urls_to_check.append(img.video_url)
                self.assert_user_can_reference_media_urls(
                    owner_id, urls_to_check, conn=conn
                )

            max_ver_row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS max_v FROM character_versions WHERE character_id = ?",
                (character_id,),
            ).fetchone()
            highest_version = max(orig.version, max_ver_row["max_v"] if max_ver_row else 0)
            new_version = highest_version + 1

            clean_phys, clean_mods, clean_unsupported = canonicalize_legacy_fields_into_unsupported(
                character_bio=payload.character_bio,
                physical_appearance=payload.physical_appearance,
                modifications=payload.modifications,
                unsupported_fields=payload.unsupported_fields,
            )
            distinctive_features_json = json.dumps(payload.distinctive_features)
            mannerisms_json = json.dumps(payload.mannerisms)
            modifications_json = json.dumps(clean_mods)
            personality_traits_json = json.dumps(payload.personality_traits)
            moral_code_json = json.dumps(payload.moral_code)
            quirks_flaws_json = json.dumps(payload.quirks_flaws)
            communication_style_json = json.dumps(payload.communication_style)
            unsupported_fields_json = json.dumps(clean_unsupported)

            if not seed_key:
                next_seed_modified = prev_seed_modified
            elif prev_seed_modified:
                next_seed_modified = 1
            else:
                orig_gallery_cmp = [(img.id, img.url, img.caption, img.created_at) for img in orig.gallery]
                new_gallery_cmp = [(img.id, img.url, img.caption, img.created_at) for img in clean_g]
                char_changed = (
                    target_world_id != orig.world_id
                    or payload.name != orig.name
                    or payload.tagline != orig.tagline
                    or payload.species != orig.species
                    or payload.sex != orig.sex
                    or payload.pronouns != orig.pronouns
                    or payload.age != orig.age
                    or payload.character_bio != orig.character_bio
                    or clean_phys != (orig.physical_appearance or "")
                    or payload.build_and_height != orig.build_and_height
                    or list(payload.distinctive_features) != list(orig.distinctive_features)
                    or payload.posture != orig.posture
                    or list(payload.mannerisms) != list(orig.mannerisms)
                    or list(clean_mods) != list(orig.modifications or [])
                    or payload.visual_aesthetic != orig.visual_aesthetic
                    or list(payload.personality_traits) != list(orig.personality_traits)
                    or payload.core_persona != orig.core_persona
                    or list(payload.moral_code) != list(orig.moral_code)
                    or list(payload.quirks_flaws) != list(orig.quirks_flaws)
                    or list(payload.communication_style) != list(orig.communication_style)
                    or payload.initial_message != orig.initial_message
                    or [it.model_dump() for it in clean_equipped_items] != [it.model_dump() for it in orig.equipped]
                    or [it.model_dump() for it in clean_inventory_items] != [it.model_dump() for it in orig.inventory]
                    or [v.model_dump() for v in payload.voice_anchors] != [v.model_dump() for v in orig.voice_anchors]
                    or payload.baseline_psyche.model_dump() != orig.baseline_psyche.model_dump()
                    or [m.model_dump() for m in payload.memory_shards] != [m.model_dump() for m in orig.memory_shards]
                    or clean_tags != list(orig.tags)
                    or creator_str != (orig.creator or "")
                    or creator_notes_str != (orig.creator_notes or "")
                    or clean_p != (orig.portraits or {})
                    or new_gallery_cmp != orig_gallery_cmp
                    or clean_unsupported != (orig.unsupported_fields or {})
                )
                next_seed_modified = 1 if char_changed else 0

            if campaigns_using == 0:
                # In-place update (zero active campaigns reference this character)
                target_char_id = character_id
                reconciled_p, reconciled_g = self._reconcile_character_media_for_id(
                    character_id, target_char_id, clean_p, clean_g
                )
                portraits_json = json.dumps(reconciled_p)
                gallery_json = json.dumps([img.model_dump() for img in reconciled_g])
                conn.execute(
                    """
                    UPDATE characters
                    SET world_id = ?, name = ?, tagline = ?, species = ?, sex = ?, pronouns = ?, age = ?,
                        character_bio = ?, physical_appearance = ?, build_and_height = ?, distinctive_features_json = ?,
                        posture = ?, mannerisms_json = ?, modifications_json = ?, visual_aesthetic = ?,
                        personality_traits_json = ?, core_persona = ?, moral_code_json = ?, quirks_flaws_json = ?,
                        communication_style_json = ?, initial_message = ?, equipped_json = ?, inventory_json = ?,
                        voice_anchors_json = ?, baseline_psyche_json = ?, memory_shards_json = ?,
                        tags_json = ?, creator = ?, creator_notes = ?,
                        portraits_json = ?, gallery_json = ?, unsupported_fields_json = ?,
                        seed_modified = ?, version = ?
                    WHERE id = ?
                    """,
                    (
                        target_world_id,
                        payload.name,
                        payload.tagline,
                        payload.species,
                        payload.sex,
                        payload.pronouns,
                        payload.age,
                        payload.character_bio,
                        clean_phys,
                        payload.build_and_height,
                        distinctive_features_json,
                        payload.posture,
                        mannerisms_json,
                        modifications_json,
                        payload.visual_aesthetic,
                        personality_traits_json,
                        payload.core_persona,
                        moral_code_json,
                        quirks_flaws_json,
                        communication_style_json,
                        payload.initial_message,
                        equipped_json,
                        inventory_json,
                        voice_json,
                        psyche_json,
                        shards_json,
                        tags_json,
                        creator_str,
                        creator_notes_str,
                        portraits_json,
                        gallery_json,
                        unsupported_fields_json,
                        next_seed_modified,
                        new_version,
                        target_char_id,
                    ),
                )
                conn.execute(
                    "DELETE FROM vector_entries WHERE character_id = ? AND source_type = 'character_shard'",
                    (target_char_id,),
                )

                version_snapshot = {
                    "id": target_char_id,
                    "world_id": target_world_id,
                    "name": payload.name,
                    "tagline": payload.tagline,
                    "species": payload.species,
                    "sex": payload.sex,
                    "pronouns": payload.pronouns,
                    "age": payload.age,
                    "character_bio": payload.character_bio,
                    "physical_appearance": clean_phys,
                    "build_and_height": payload.build_and_height,
                    "distinctive_features": list(payload.distinctive_features),
                    "posture": payload.posture,
                    "mannerisms": list(payload.mannerisms),
                    "modifications": list(clean_mods),
                    "visual_aesthetic": payload.visual_aesthetic,
                    "personality_traits": list(payload.personality_traits),
                    "core_persona": payload.core_persona,
                    "moral_code": list(payload.moral_code),
                    "quirks_flaws": list(payload.quirks_flaws),
                    "communication_style": list(payload.communication_style),
                    "initial_message": payload.initial_message,
                    "equipped": [it.model_dump() for it in clean_equipped_items],
                    "inventory": [it.model_dump() for it in clean_inventory_items],
                    "voice_anchors": [v.model_dump() for v in payload.voice_anchors],
                    "baseline_psyche": json.loads(payload.baseline_psyche.model_dump_json()),
                    "memory_shards": [m.model_dump() for m in payload.memory_shards],
                    "tags": clean_tags,
                    "creator": creator_str,
                    "creator_notes": creator_notes_str,
                    "unsupported_fields": clean_unsupported,
                    "version": new_version,
                    "pending_deletion": False,
                    "created_at": now,
                }
                conn.execute(
                    """
                    INSERT INTO character_versions (id, character_id, version, data_json, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (f"cver_{target_char_id}_{new_version}", target_char_id, new_version, json.dumps(version_snapshot), now),
                )
            else:
                # Silent Copy-on-Write fork: freeze old character for running campaigns & mark pending_deletion = 1
                conn.execute(
                    "UPDATE characters SET pending_deletion = 1 WHERE id = ?",
                    (character_id,),
                )
                target_char_id = f"char_{uuid.uuid4().hex[:10]}"
                reconciled_p, reconciled_g = self._reconcile_character_media_for_id(
                    character_id, target_char_id, clean_p, clean_g
                )
                portraits_json = json.dumps(reconciled_p)
                gallery_json = json.dumps([img.model_dump() for img in reconciled_g])
                conn.execute(
                    """
                    INSERT INTO characters (
                        id, owner_id, world_id, name, tagline, species, sex, pronouns, age,
                        character_bio, physical_appearance, build_and_height, distinctive_features_json,
                        posture, mannerisms_json, modifications_json, visual_aesthetic,
                        personality_traits_json, core_persona, moral_code_json, quirks_flaws_json,
                        communication_style_json, initial_message, equipped_json, inventory_json,
                        voice_anchors_json, baseline_psyche_json, memory_shards_json,
                        tags_json, creator, creator_notes,
                        portraits_json, gallery_json, unsupported_fields_json,
                        seed_key, seed_version, seed_modified, dismissed_seed_version, version,
                        pending_deletion, created_at
                    )
                    VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?, ?, ?,
                        0, ?
                    )
                    """,
                    (
                        target_char_id,
                        effective_owner_id,
                        target_world_id,
                        payload.name,
                        payload.tagline,
                        payload.species,
                        payload.sex,
                        payload.pronouns,
                        payload.age,
                        payload.character_bio,
                        clean_phys,
                        payload.build_and_height,
                        distinctive_features_json,
                        payload.posture,
                        mannerisms_json,
                        modifications_json,
                        payload.visual_aesthetic,
                        personality_traits_json,
                        payload.core_persona,
                        moral_code_json,
                        quirks_flaws_json,
                        communication_style_json,
                        payload.initial_message,
                        equipped_json,
                        inventory_json,
                        voice_json,
                        psyche_json,
                        shards_json,
                        tags_json,
                        creator_str,
                        creator_notes_str,
                        portraits_json,
                        gallery_json,
                        unsupported_fields_json,
                        seed_key,
                        seed_version,
                        next_seed_modified,
                        dismissed_seed_version,
                        new_version,
                        now,
                    ),
                )

                # Copy previous version snapshots into target_char_id so historical versions are accessible
                old_vers = conn.execute(
                    "SELECT version, data_json, created_at FROM character_versions WHERE character_id = ? ORDER BY version ASC",
                    (character_id,),
                ).fetchall()
                for ov in old_vers:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO character_versions (id, character_id, version, data_json, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (f"cver_{target_char_id}_{ov['version']}", target_char_id, ov["version"], ov["data_json"], ov["created_at"]),
                    )

                version_snapshot = {
                    "id": target_char_id,
                    "world_id": target_world_id,
                    "name": payload.name,
                    "tagline": payload.tagline,
                    "species": payload.species,
                    "sex": payload.sex,
                    "pronouns": payload.pronouns,
                    "age": payload.age,
                    "character_bio": payload.character_bio,
                    "physical_appearance": clean_phys,
                    "build_and_height": payload.build_and_height,
                    "distinctive_features": list(payload.distinctive_features),
                    "posture": payload.posture,
                    "mannerisms": list(payload.mannerisms),
                    "modifications": list(clean_mods),
                    "visual_aesthetic": payload.visual_aesthetic,
                    "personality_traits": list(payload.personality_traits),
                    "core_persona": payload.core_persona,
                    "moral_code": list(payload.moral_code),
                    "quirks_flaws": list(payload.quirks_flaws),
                    "communication_style": list(payload.communication_style),
                    "initial_message": payload.initial_message,
                    "equipped": [it.model_dump() for it in clean_equipped_items],
                    "inventory": [it.model_dump() for it in clean_inventory_items],
                    "voice_anchors": [v.model_dump() for v in payload.voice_anchors],
                    "baseline_psyche": json.loads(payload.baseline_psyche.model_dump_json()),
                    "memory_shards": [m.model_dump() for m in payload.memory_shards],
                    "tags": clean_tags,
                    "creator": creator_str,
                    "creator_notes": creator_notes_str,
                    "unsupported_fields": clean_unsupported,
                    "version": new_version,
                    "pending_deletion": False,
                    "created_at": now,
                }
                conn.execute(
                    """
                    INSERT INTO character_versions (id, character_id, version, data_json, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (f"cver_{target_char_id}_{new_version}", target_char_id, new_version, json.dumps(version_snapshot), now),
                )

            for idx, shard in enumerate(payload.memory_shards):
                shard_id = f"shard_{target_char_id}_{idx}"
                kw_json = json.dumps(shard.keywords)
                blob_key = (shard.title, shard.content, kw_json)
                if blob_key in existing_shard_blobs:
                    conn.execute(
                        """
                        INSERT INTO vector_entries (
                            id, source_type, world_id, character_id, campaign_id,
                            anchor_turn_id, title, content, keywords_json, embedding_blob, embedding_fingerprint,
                            emotional_weight
                        )
                        VALUES (?, 'character_shard', ?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            shard_id,
                            target_world_id,
                            target_char_id,
                            shard.title,
                            shard.content,
                            kw_json,
                            existing_shard_blobs[blob_key],
                            current_fp,
                            round(max(0.0, min(1.0, float(shard.emotional_weight))), 4),
                        ),
                    )
                else:
                    precomputed = shard_embeddings.get(idx) if shard_embeddings else None
                    pre_vec: np.ndarray | None = None
                    pre_fp: str | None = None
                    if isinstance(precomputed, tuple):
                        pre_vec, pre_fp = precomputed
                    elif precomputed is not None:
                        pre_vec = precomputed
                    self.vector_store.upsert_entry(
                        entry_id=shard_id,
                        source_type="character_shard",
                        character_id=target_char_id,
                        world_id=target_world_id,
                        title=shard.title,
                        content=shard.content,
                        keywords=shard.keywords,
                        embedding=pre_vec,
                        embedding_fingerprint=pre_fp,
                        emotional_weight=shard.emotional_weight,
                        conn=conn,
                    )

            conn.commit()
            copied_media_for = None
        except Exception:
            if copied_media_for:
                self._delete_character_media(copied_media_for)
            raise
        finally:
            conn.close()

        return self.get_character(target_char_id)

    async def aupdate_character(
        self,
        character_id: str,
        payload: CharacterUpdatePayload,
        owner_id: str | None = None,
    ) -> CharacterRecord:
        """Asynchronously pre-compute embeddings for new/modified memory shards and update character."""
        shard_embeddings: dict[int, tuple[np.ndarray, str]] = {}
        if payload.memory_shards:
            current_fp = current_embedding_fingerprint()
            cached_keys: set[tuple[str, str, str]] = set()
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT title, content, keywords_json, embedding_blob, embedding_fingerprint
                    FROM vector_entries
                    WHERE character_id = ? AND source_type = 'character_shard'
                    """,
                    (character_id,),
                ).fetchall()
                for r in rows:
                    if r["embedding_fingerprint"] == current_fp and r["embedding_blob"]:
                        cached_keys.add((r["title"], r["content"], r["keywords_json"]))
            finally:
                conn.close()

            to_embed: list[tuple[int, str]] = [
                (idx, combine_entry_text(shard.title, shard.content, shard.keywords))
                for idx, shard in enumerate(payload.memory_shards)
                if (shard.title, shard.content, json.dumps(shard.keywords)) not in cached_keys
            ]
            if to_embed:
                computed_vecs, actual_fp = await _resolve_batch_embeddings(
                    [txt for _idx, txt in to_embed], is_query=False
                )
                for (idx, _txt), vec in zip(to_embed, computed_vecs, strict=True):
                    shard_embeddings[idx] = (vec, actual_fp)
        return self.update_character(
            character_id,
            payload,
            shard_embeddings=shard_embeddings,  # type: ignore[arg-type]
            owner_id=owner_id,
        )

    def list_character_versions(
        self, character_id: str, owner_id: str | None = None
    ) -> list[CharacterVersionSummary]:
        """Return a list of all historical versions for the specified character, newest first."""
        self.get_character(character_id, owner_id=owner_id)
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT id, character_id, version, created_at
                FROM character_versions
                WHERE character_id = ?
                ORDER BY version DESC
                """,
                (character_id,),
            ).fetchall()
            return [
                CharacterVersionSummary(
                    id=r["id"],
                    character_id=r["character_id"],
                    version=r["version"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]
        finally:
            conn.close()

    def get_character_version(
        self, character_id: str, version: int, owner_id: str | None = None
    ) -> CharacterRecord:
        """Return the complete CharacterRecord reconstructed from historical snapshot."""
        current_char = self.get_character(character_id, owner_id=owner_id)
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT data_json
                FROM character_versions
                WHERE character_id = ? AND version = ?
                """,
                (character_id, version),
            ).fetchone()
            if not row:
                raise KeyError(f"Version {version} for character '{character_id}' not found")
            data = json.loads(row["data_json"])
            # Keep media assets static to the character
            data["portraits"] = current_char.portraits
            data["gallery"] = [img.model_dump() for img in current_char.gallery]
            return CharacterRecord.model_validate(data)
        finally:
            conn.close()

    def restore_character_version(
        self, character_id: str, version: int, owner_id: str | None = None
    ) -> CharacterRecord:
        """Restore a historical snapshot by making it the active version without creating a new version entry."""
        snap = self.get_character_version(character_id, version, owner_id=owner_id)
        current_char = self.get_character(character_id, owner_id=owner_id)
        now = utc_now_iso()

        conn = self._connect()
        copied_media_for: str | None = None
        try:
            c_owner_row = conn.execute(
                "SELECT owner_id, seed_key, seed_version, seed_modified, dismissed_seed_version FROM characters WHERE id = ?",
                (character_id,),
            ).fetchone()
            c_owner_keys = c_owner_row.keys() if c_owner_row else ()
            effective_owner_id = (
                c_owner_row["owner_id"]
                if c_owner_row and "owner_id" in c_owner_keys
                else owner_id
            )
            seed_key = c_owner_row["seed_key"] if c_owner_row else None
            seed_version = c_owner_row["seed_version"] if c_owner_row else None
            prev_seed_modified = int(c_owner_row["seed_modified"] or 0) if c_owner_row else 0
            next_seed_modified = 1 if seed_key else prev_seed_modified
            dismissed_seed_version = (
                c_owner_row["dismissed_seed_version"]
                if c_owner_row and "dismissed_seed_version" in c_owner_keys
                else None
            )

            usage_row = conn.execute(
                """
                SELECT COUNT(DISTINCT campaign_id) AS cnt
                FROM (
                    SELECT campaign_id FROM campaign_characters WHERE character_id = ?
                    UNION
                    SELECT id AS campaign_id FROM campaigns WHERE character_id = ?
                )
                """,
                (character_id, character_id),
            ).fetchone()
            campaigns_using = int(usage_row["cnt"]) if usage_row else 0

            # Prepare serialized fields from snap
            equipped_json = dump_items_json(snap.equipped)
            inventory_json = dump_items_json(snap.inventory)
            voice_json = json.dumps([v.model_dump() for v in snap.voice_anchors])
            psyche_json = snap.baseline_psyche.model_dump_json()
            shards_json = json.dumps([m.model_dump() for m in snap.memory_shards])
            clean_tags = [slugify_tag(t) for t in snap.tags if t and t.strip()]
            tags_json = json.dumps(clean_tags)
            distinctive_features_json = json.dumps(snap.distinctive_features)
            mannerisms_json = json.dumps(snap.mannerisms)
            modifications_json = json.dumps(snap.modifications)
            personality_traits_json = json.dumps(snap.personality_traits)
            moral_code_json = json.dumps(snap.moral_code)
            quirks_flaws_json = json.dumps(snap.quirks_flaws)
            communication_style_json = json.dumps(snap.communication_style)
            clean_p, clean_g = _sanitize_character_media(
                current_char.portraits, current_char.gallery
            )
            unsupported_fields_json = json.dumps(snap.unsupported_fields or {})

            if campaigns_using == 0:
                target_char_id = character_id
                reconciled_p, reconciled_g = self._reconcile_character_media_for_id(
                    character_id, target_char_id, clean_p, clean_g
                )
                portraits_json = json.dumps(reconciled_p)
                gallery_json = json.dumps([img.model_dump() for img in reconciled_g])
                conn.execute(
                    """
                    UPDATE characters
                    SET world_id = ?, name = ?, tagline = ?, species = ?, sex = ?, pronouns = ?, age = ?,
                        character_bio = ?, physical_appearance = ?, build_and_height = ?, distinctive_features_json = ?,
                        posture = ?, mannerisms_json = ?, modifications_json = ?, visual_aesthetic = ?,
                        personality_traits_json = ?, core_persona = ?, moral_code_json = ?, quirks_flaws_json = ?,
                        communication_style_json = ?, initial_message = ?, equipped_json = ?, inventory_json = ?,
                        voice_anchors_json = ?, baseline_psyche_json = ?, memory_shards_json = ?,
                        tags_json = ?, creator = ?, creator_notes = ?,
                        portraits_json = ?, gallery_json = ?, unsupported_fields_json = ?,
                        seed_modified = ?, version = ?
                    WHERE id = ?
                    """,
                    (
                        snap.world_id,
                        snap.name,
                        snap.tagline,
                        snap.species,
                        snap.sex,
                        snap.pronouns,
                        snap.age,
                        snap.character_bio,
                        snap.physical_appearance,
                        snap.build_and_height,
                        distinctive_features_json,
                        snap.posture,
                        mannerisms_json,
                        modifications_json,
                        snap.visual_aesthetic,
                        personality_traits_json,
                        snap.core_persona,
                        moral_code_json,
                        quirks_flaws_json,
                        communication_style_json,
                        snap.initial_message,
                        equipped_json,
                        inventory_json,
                        voice_json,
                        psyche_json,
                        shards_json,
                        tags_json,
                        snap.creator,
                        snap.creator_notes,
                        portraits_json,
                        gallery_json,
                        unsupported_fields_json,
                        next_seed_modified,
                        snap.version,
                        target_char_id,
                    ),
                )
                conn.execute(
                    "DELETE FROM vector_entries WHERE character_id = ? AND source_type = 'character_shard'",
                    (target_char_id,),
                )
            else:
                # Copy-on-Write fork for running campaigns
                conn.execute(
                    "UPDATE characters SET pending_deletion = 1 WHERE id = ?",
                    (character_id,),
                )
                target_char_id = f"char_{uuid.uuid4().hex[:10]}"
                reconciled_p, reconciled_g = self._reconcile_character_media_for_id(
                    character_id, target_char_id, clean_p, clean_g
                )
                portraits_json = json.dumps(reconciled_p)
                gallery_json = json.dumps([img.model_dump() for img in reconciled_g])
                conn.execute(
                    """
                    INSERT INTO characters (
                        id, owner_id, world_id, name, tagline, species, sex, pronouns, age,
                        character_bio, physical_appearance, build_and_height, distinctive_features_json,
                        posture, mannerisms_json, modifications_json, visual_aesthetic,
                        personality_traits_json, core_persona, moral_code_json, quirks_flaws_json,
                        communication_style_json, initial_message, equipped_json, inventory_json,
                        voice_anchors_json, baseline_psyche_json, memory_shards_json,
                        tags_json, creator, creator_notes,
                        portraits_json, gallery_json, unsupported_fields_json,
                        seed_key, seed_version, seed_modified, dismissed_seed_version, version,
                        pending_deletion, created_at
                    )
                    VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?, ?, ?,
                        0, ?
                    )
                    """,
                    (
                        target_char_id,
                        effective_owner_id,
                        snap.world_id,
                        snap.name,
                        snap.tagline,
                        snap.species,
                        snap.sex,
                        snap.pronouns,
                        snap.age,
                        snap.character_bio,
                        snap.physical_appearance,
                        snap.build_and_height,
                        distinctive_features_json,
                        snap.posture,
                        mannerisms_json,
                        modifications_json,
                        snap.visual_aesthetic,
                        personality_traits_json,
                        snap.core_persona,
                        moral_code_json,
                        quirks_flaws_json,
                        communication_style_json,
                        snap.initial_message,
                        equipped_json,
                        inventory_json,
                        voice_json,
                        psyche_json,
                        shards_json,
                        tags_json,
                        snap.creator,
                        snap.creator_notes,
                        portraits_json,
                        gallery_json,
                        unsupported_fields_json,
                        seed_key,
                        seed_version,
                        next_seed_modified,
                        dismissed_seed_version,
                        snap.version,
                        now,
                    ),
                )

                # Copy all historical versions (including v3) to the new entity
                old_vers = conn.execute(
                    "SELECT version, data_json, created_at FROM character_versions WHERE character_id = ? ORDER BY version ASC",
                    (character_id,),
                ).fetchall()
                for ov in old_vers:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO character_versions (id, character_id, version, data_json, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (f"cver_{target_char_id}_{ov['version']}", target_char_id, ov["version"], ov["data_json"], ov["created_at"]),
                    )

            # Re-index vector entries for snap memory shards
            for idx, shard in enumerate(snap.memory_shards):
                shard_id = f"shard_{target_char_id}_{idx}"
                conn.execute(
                    """
                    INSERT INTO vector_entries (
                        id, source_type, world_id, character_id, campaign_id,
                        anchor_turn_id, title, content, keywords_json, embedding_blob, emotional_weight
                    )
                    VALUES (?, 'character_shard', ?, ?, NULL, NULL, ?, ?, ?, ?, ?)
                    """,
                    (
                        shard_id,
                        snap.world_id,
                        target_char_id,
                        shard.title,
                        shard.content,
                        json.dumps(shard.keywords),
                        b"",
                        round(max(0.0, min(1.0, float(shard.emotional_weight))), 4),
                    ),
                )
            conn.commit()
            copied_media_for = None
        except Exception:
            if copied_media_for:
                self._delete_character_media(copied_media_for)
            raise
        finally:
            conn.close()

        return self.get_character(target_char_id, owner_id=owner_id)

    async def arestore_character_version(
        self, character_id: str, version: int, owner_id: str | None = None
    ) -> CharacterRecord:
        """Asynchronously restore a historical snapshot as active version."""
        return self.restore_character_version(character_id, version, owner_id=owner_id)
