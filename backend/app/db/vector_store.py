"""Hybrid semantic vector store and branch-aware memory retrieval."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
import json
import sqlite3
import sys
from typing import Any

import numpy as np

from app.config import settings
from app.db.turn_verbatim import (
    collect_missing_turn_verbatim_rows,
    extract_turn_id_from_vector_entry_id,
)
from app.db.vector_math import (  # noqa: F401
    FASTEMBED_MODEL_NAME,
    ScopedMemoryRecallBundle,
    _WORD_RE,
    _FASTEMBED_MODEL,
    _STOPWORDS,
    _tokenize,
    build_short_memory_content,
    compute_corpus_idf,
    extract_context_activations,
    mmr_select,
    fuse_rrf,
    compute_dynamic_max,
    compute_local_hash_embedding,
    current_embedding_fingerprint,
    embed_text,
    embed_texts,
    embed_texts_with_fingerprint,
    embed_texts_with_fingerprint_sync,
    embed_text_with_fingerprint_sync,
    combine_entry_text,
    embed_text_sync,
)
from app.schemas.character import merge_superseded_turn_ids
from app.schemas.turn import RecalledMemoryItem

_DEFAULT_EMBED_TEXT = embed_text
_DEFAULT_EMBED_TEXTS = embed_texts
_DEFAULT_EMBED_TEXTS_WITH_FP = embed_texts_with_fingerprint


def _row_superseded_turn_ids(row: sqlite3.Row, row_keys: Any) -> list[str]:
    scalar_sup = row["superseded_at_turn_id"] if "superseded_at_turn_id" in row_keys else None
    raw_list_json = row["superseded_at_turn_ids_json"] if "superseded_at_turn_ids_json" in row_keys else None
    parsed_list: list[str] = []
    if isinstance(raw_list_json, str) and raw_list_json.strip():
        try:
            loaded = json.loads(raw_list_json)
            if isinstance(loaded, list):
                parsed_list = [str(x) for x in loaded if isinstance(x, str)]
        except Exception:
            parsed_list = []
    return merge_superseded_turn_ids(scalar_sup, parsed_list)


async def _resolve_batch_embeddings(
    texts: Sequence[str],
    *,
    is_query: bool = False,
) -> tuple[list[np.ndarray], str]:
    """Compute batch embeddings while honoring monkeypatched embed_text seams on vector_store/repository."""
    text_list = [str(t) for t in texts]
    if not text_list:
        return [], current_embedding_fingerprint()

    repo_mod = sys.modules.get("app.db.repository")
    repo_embed_text = getattr(repo_mod, "embed_text", _DEFAULT_EMBED_TEXT) if repo_mod is not None else _DEFAULT_EMBED_TEXT
    if embed_text is not _DEFAULT_EMBED_TEXT:
        vecs = [await embed_text(t) for t in text_list]
        return vecs, current_embedding_fingerprint()
    if repo_embed_text is not _DEFAULT_EMBED_TEXT:
        vecs = [await repo_embed_text(t) for t in text_list]
        return vecs, current_embedding_fingerprint()
    if embed_texts_with_fingerprint is not _DEFAULT_EMBED_TEXTS_WITH_FP:
        return await embed_texts_with_fingerprint(text_list, is_query=is_query)
    if embed_texts is not _DEFAULT_EMBED_TEXTS:
        vecs = await embed_texts(text_list, is_query=is_query)
        return vecs, current_embedding_fingerprint()
    return await _DEFAULT_EMBED_TEXTS_WITH_FP(text_list, is_query=is_query)


class VectorStore:
    """SQLite-backed hybrid vector + keyword memory store with branch-isolation."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def upsert_entry(
        self,
        *,
        entry_id: str,
        source_type: str,
        title: str,
        content: str,
        keywords: list[str] | None = None,
        world_id: str | None = None,
        location_id: str | None = None,
        container_id: str | None = None,
        character_id: str | None = None,
        campaign_id: str | None = None,
        anchor_turn_id: str | None = None,
        superseded_at_turn_id: str | None = None,
        superseded_at_turn_ids: list[str] | None = None,
        embedding: np.ndarray | None = None,
        embedding_fingerprint: str | None = None,
        emotional_weight: float | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        """Insert or update a vector memory entry."""
        kw_list = keywords or []
        combined_text = combine_entry_text(title, content, kw_list)
        if embedding is not None:
            vec = embedding
            actual_fp = embedding_fingerprint or current_embedding_fingerprint()
        else:
            vec, actual_fp = embed_text_with_fingerprint_sync(combined_text, is_query=False)
            if embedding_fingerprint is not None:
                actual_fp = embedding_fingerprint
        blob = vec.astype(np.float32).tobytes()
        clean_sup_ids = merge_superseded_turn_ids(None, superseded_at_turn_ids)
        sup_ids_json = json.dumps(clean_sup_ids) if clean_sup_ids else None
        clean_ew = (
            round(max(0.0, min(1.0, float(emotional_weight))), 4)
            if emotional_weight is not None
            else None
        )

        owns_conn = conn is None
        active_conn = conn or self._connect()
        try:
            active_conn.execute(
                """
                INSERT INTO vector_entries (
                    id, source_type, world_id, location_id, container_id, character_id, campaign_id,
                    anchor_turn_id, superseded_at_turn_id, superseded_at_turn_ids_json,
                    title, content, keywords_json, embedding_blob, embedding_fingerprint,
                    emotional_weight
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    source_type = excluded.source_type,
                    world_id = excluded.world_id,
                    location_id = excluded.location_id,
                    container_id = excluded.container_id,
                    campaign_id = excluded.campaign_id,
                    title = excluded.title,
                    content = excluded.content,
                    keywords_json = excluded.keywords_json,
                    embedding_blob = excluded.embedding_blob,
                    embedding_fingerprint = excluded.embedding_fingerprint,
                    anchor_turn_id = excluded.anchor_turn_id,
                    superseded_at_turn_id = excluded.superseded_at_turn_id,
                    superseded_at_turn_ids_json = excluded.superseded_at_turn_ids_json,
                    emotional_weight = excluded.emotional_weight
                """,
                (
                    entry_id,
                    source_type,
                    world_id,
                    location_id,
                    container_id,
                    character_id,
                    campaign_id,
                    anchor_turn_id,
                    superseded_at_turn_id,
                    sup_ids_json,
                    title,
                    content,
                    json.dumps(kw_list),
                    blob,
                    actual_fp,
                    clean_ew,
                ),
            )
            if owns_conn:
                active_conn.commit()
        finally:
            if owns_conn:
                active_conn.close()

    async def aupsert_entry(
        self,
        *,
        entry_id: str,
        source_type: str,
        title: str,
        content: str,
        keywords: list[str] | None = None,
        world_id: str | None = None,
        location_id: str | None = None,
        container_id: str | None = None,
        character_id: str | None = None,
        campaign_id: str | None = None,
        anchor_turn_id: str | None = None,
        superseded_at_turn_id: str | None = None,
        superseded_at_turn_ids: list[str] | None = None,
        embedding: np.ndarray | None = None,
        embedding_fingerprint: str | None = None,
        emotional_weight: float | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        """Asynchronously compute the embedding using embed_text and upsert a vector memory entry."""
        kw_list = keywords or []
        combined_text = combine_entry_text(title, content, kw_list)
        if embedding is not None:
            vec = embedding
            actual_fp = embedding_fingerprint or current_embedding_fingerprint()
        else:
            vecs, actual_fp = await _resolve_batch_embeddings([combined_text], is_query=False)
            vec = vecs[0]
            if embedding_fingerprint is not None:
                actual_fp = embedding_fingerprint
        self.upsert_entry(
            entry_id=entry_id,
            source_type=source_type,
            title=title,
            content=content,
            keywords=kw_list,
            world_id=world_id,
            location_id=location_id,
            container_id=container_id,
            character_id=character_id,
            campaign_id=campaign_id,
            anchor_turn_id=anchor_turn_id,
            superseded_at_turn_id=superseded_at_turn_id,
            superseded_at_turn_ids=superseded_at_turn_ids,
            embedding=vec,
            embedding_fingerprint=actual_fp,
            emotional_weight=emotional_weight,
            conn=conn,
        )

    def count_stale_entries(self) -> int:
        """Rows embedded under a fingerprint other than the active one (excludes legacy NULL rows)."""
        conn = self._connect()
        try:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM vector_entries WHERE embedding_fingerprint IS NOT NULL AND embedding_fingerprint != ?",
                    (current_embedding_fingerprint(),),
                ).fetchone()[0]
            )
        finally:
            conn.close()

    def stamp_unstamped_entries(self) -> int:
        """One-shot migration: legacy NULL rows are assumed to belong to the active embedding space."""
        conn = self._connect()
        try:
            cur = conn.execute(
                "UPDATE vector_entries SET embedding_fingerprint = ? WHERE embedding_fingerprint IS NULL",
                (current_embedding_fingerprint(),),
            )
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()

    async def reindex(
        self,
        progress: "Callable[[int, int], None] | None" = None,
        *,
        batch_size: int = 64,
    ) -> int:
        """Re-embed every row not in the active embedding space in batches. Returns the number of rows updated."""
        fingerprint = current_embedding_fingerprint()
        conn = self._connect()
        try:
            todo = conn.execute(
                """
                SELECT id, title, content, keywords_json FROM vector_entries
                WHERE embedding_fingerprint IS NULL OR embedding_fingerprint != ?
                """,
                (fingerprint,),
            ).fetchall()
        finally:
            conn.close()
        done = 0
        total = len(todo)
        step = max(1, batch_size)
        for start in range(0, total, step):
            batch = todo[start : start + step]
            texts = [
                combine_entry_text(row["title"], row["content"], json.loads(row["keywords_json"] or "[]"))
                for row in batch
            ]
            vecs, actual_fp = await _resolve_batch_embeddings(texts, is_query=False)
            write = self._connect()
            try:
                for row, vec in zip(batch, vecs, strict=True):
                    write.execute(
                        "UPDATE vector_entries SET embedding_blob = ?, embedding_fingerprint = ? WHERE id = ?",
                        (vec.astype(np.float32).tobytes(), actual_fp, row["id"]),
                    )
                write.commit()
            finally:
                write.close()
            done += len(batch)
            if progress is not None:
                progress(done, total)
        done += await self.backfill_missing_turn_verbatim(batch_size=batch_size)
        return done

    async def backfill_missing_turn_verbatim(
        self,
        *,
        campaign_id: str | None = None,
        batch_size: int = 8,
        embed_batch: Callable[[Sequence[str]], Awaitable[tuple[list[np.ndarray], str]]] | None = None,
    ) -> int:
        """Index committed non-arrival turns missing turn_verbatim entries in batches."""
        conn = self._connect()
        try:
            try:
                missing = collect_missing_turn_verbatim_rows(conn, campaign_id=campaign_id)
            except sqlite3.OperationalError:
                return 0
        finally:
            conn.close()

        if not missing:
            return 0

        inserted = 0
        step = max(1, batch_size)
        for start in range(0, len(missing), step):
            batch = missing[start : start + step]
            texts = [
                combine_entry_text(spec.title, spec.content, spec.keywords)
                for _cid, _wid, spec in batch
            ]
            if embed_batch is not None:
                vecs, actual_fp = await embed_batch(texts)
            else:
                vecs, actual_fp = await _resolve_batch_embeddings(texts, is_query=False)
            write = self._connect()
            try:
                for (tv_cid, tv_wid, spec), vec in zip(batch, vecs, strict=True):
                    cur = write.execute(
                        """
                        INSERT OR IGNORE INTO vector_entries (
                            id, source_type, world_id, character_id, campaign_id,
                            anchor_turn_id, title, content, keywords_json,
                            embedding_blob, embedding_fingerprint
                        )
                        VALUES (?, 'turn_verbatim', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            spec.entry_id,
                            tv_wid,
                            spec.character_id,
                            tv_cid,
                            spec.anchor_turn_id,
                            spec.title,
                            spec.content,
                            json.dumps(spec.keywords),
                            np.asarray(vec, dtype=np.float32).tobytes(),
                            actual_fp,
                        ),
                    )
                    inserted += int(cur.rowcount or 0)
                write.commit()
            finally:
                write.close()
            await asyncio.sleep(0.05)
        return inserted

    @staticmethod
    def _load_overridden_location_ids(conn: sqlite3.Connection, campaign_id: str) -> set[str]:
        if not campaign_id:
            return set()
        try:
            rows = conn.execute(
                "SELECT location_id FROM campaign_location_lore_overrides WHERE campaign_id = ?",
                (campaign_id,),
            ).fetchall()
            return {r["location_id"] for r in rows}
        except sqlite3.OperationalError:
            return set()

    @staticmethod
    def _load_overridden_container_ids(conn: sqlite3.Connection, campaign_id: str) -> set[str]:
        if not campaign_id:
            return set()
        try:
            rows = conn.execute(
                "SELECT container_id FROM campaign_container_lore_overrides WHERE campaign_id = ?",
                (campaign_id,),
            ).fetchall()
            return {r["container_id"] for r in rows}
        except sqlite3.OperationalError:
            return set()

    @staticmethod
    def _load_tombstoned_lore_ids(
        conn: sqlite3.Connection, campaign_id: str, valid_turns: set[str]
    ) -> set[str]:
        if not campaign_id or not valid_turns:
            return set()
        try:
            placeholders = ",".join("?" for _ in valid_turns)
            rows = conn.execute(
                f"SELECT lore_id FROM campaign_lore_tombstones WHERE campaign_id = ? AND turn_id IN ({placeholders})",
                [campaign_id, *valid_turns],
            ).fetchall()
            return {r["lore_id"] for r in rows}
        except sqlite3.OperationalError:
            return set()

    @staticmethod
    def _is_scoped_lore_row_eligible(
        row: sqlite3.Row,
        *,
        row_keys: list[str] | Any,
        scope_column: str,
        exclude_scope_id: str | None,
        overridden_scope_ids: set[str],
        campaign_id: str,
    ) -> bool:
        """Check whether a location_lore or container_lore vector row applies to this query/branch."""
        row_scope_id = row[scope_column] if scope_column in row_keys else None
        row_camp = row["campaign_id"] or ""
        if exclude_scope_id and row_scope_id == exclude_scope_id:
            return False
        if row_scope_id in overridden_scope_ids:
            return row_camp == campaign_id
        return not row_camp or row_camp == campaign_id

    @staticmethod
    def _normalize_effective_queries(
        queries: Sequence[str],
        mentioned_entities: Sequence[str],
    ) -> tuple[list[str], str]:
        """Deduplicate non-empty queries while preserving order; fallback to mentioned_entities."""
        effective_queries: list[str] = []
        seen_q: set[str] = set()
        for q in queries:
            clean_q = q.strip()
            if clean_q and clean_q not in seen_q:
                seen_q.add(clean_q)
                effective_queries.append(clean_q)
        if not effective_queries and mentioned_entities:
            ent_query = " ".join(e.strip() for e in mentioned_entities if e and e.strip())
            if ent_query:
                effective_queries.append(ent_query)
        return effective_queries, " ".join(effective_queries)

    def _rank_candidate_rows_hybrid(
        self,
        candidate_rows: list[sqlite3.Row],
        *,
        query_text: str,
        query_vec: np.ndarray | None = None,
        query_vecs: Sequence[np.ndarray] | None = None,
        effective_queries: Sequence[str] | None = None,
        queries: Sequence[str],
        mentioned_entities: Sequence[str],
        recent_turn_texts: Sequence[str] | None = None,
        remote_lore_min_cosine: float = 0.35,
    ) -> tuple[list[tuple[RecalledMemoryItem, sqlite3.Row]], list[str], list[str], float]:
        """Rank pre-filtered SQLite candidate rows using BM25/IDF lexical scoring + max-cosine MMR + RRF (k=60)."""
        if not candidate_rows:
            return [], [], [], 0.0

        active_query_vecs: list[np.ndarray] = (
            list(query_vecs)
            if query_vecs is not None
            else ([query_vec] if query_vec is not None else [])
        )
        if not active_query_vecs:
            return [], [], [], 0.0
        sub_query_texts = list(effective_queries) if effective_queries is not None else [query_text]

        token_weights, entity_phrases = extract_context_activations(
            queries, mentioned_entities, recent_turn_texts
        )
        # Ensure raw query tokens also participate even if stopword-heavy
        for qtok in _tokenize(query_text):
            if qtok not in token_weights and qtok not in _STOPWORDS:
                token_weights[qtok] = 1.0

        pre_scored: list[dict] = []
        for row in candidate_rows:
            stype = row["source_type"]
            vec = np.frombuffer(row["embedding_blob"], dtype=np.float32)
            per_q_sims: list[float] = []
            for qi, qv in enumerate(active_query_vecs):
                if vec.shape == qv.shape:
                    per_q_sims.append(float(np.dot(qv, vec)))
                else:
                    q_str = sub_query_texts[qi] if qi < len(sub_query_texts) else query_text
                    fallback_q = compute_local_hash_embedding(q_str, dims=vec.shape[0])
                    per_q_sims.append(float(np.dot(fallback_q, vec)))
            cosine_sim = max(per_q_sims) if per_q_sims else 0.0

            keywords: list[str] = json.loads(row["keywords_json"] or "[]")
            kw_lower = {k.lower() for k in keywords if isinstance(k, str)}
            title_str = row["title"] or ""
            content_str = row["content"] or ""
            kw_or_title_tokens = set(_tokenize(title_str)) | {
                tok for kw in keywords if isinstance(kw, str) for tok in _tokenize(kw)
            }
            doc_tokens = set(_tokenize(f"{title_str} {content_str}")) | kw_lower | kw_or_title_tokens

            entity_boost = 0.0
            title_low = title_str.lower()
            content_low = content_str.lower()
            for ent in entity_phrases:
                if ent in kw_lower or ent in title_low or ent in content_low:
                    entity_boost += 0.35

            overlap_count = len(set(token_weights.keys()) & doc_tokens)

            # Remote location/container lore is surfaced ONLY when brought up during conversation/interaction
            if (
                stype in ("location_lore", "container_lore")
                and entity_boost == 0.0
                and overlap_count == 0
                and cosine_sim < remote_lore_min_cosine
            ):
                continue

            row_keys = row.keys()
            raw_ew = row["emotional_weight"] if "emotional_weight" in row_keys else None
            emotional_boost = (
                max(0.0, (min(1.0, max(0.0, float(raw_ew))) - 0.5) * 0.12)
                if (stype == "character_shard" and raw_ew is not None)
                else 0.0
            )
            pre_scored.append(
                {
                    "id": row["id"],
                    "row": row,
                    "vec": vec,
                    "cosine_sim": cosine_sim,
                    "per_q_sims": per_q_sims,
                    "doc_tokens": doc_tokens,
                    "kw_or_title_tokens": kw_or_title_tokens,
                    "entity_boost": entity_boost,
                    "overlap_count": overlap_count,
                    "emotional_boost": emotional_boost,
                }
            )

        if not pre_scored:
            return [], [], [], 0.0

        idf_map = compute_corpus_idf([c["doc_tokens"] for c in pre_scored])

        for c in pre_scored:
            matched_tokens = c["doc_tokens"] & set(token_weights.keys())
            bm25_idf_sum = 0.0
            for tok in matched_tokens:
                w = token_weights[tok]
                tok_idf = max(0.35, idf_map.get(tok, 0.5))
                field_mult = 1.35 if tok in c["kw_or_title_tokens"] else 1.0
                bm25_idf_sum += w * tok_idf * field_mult
            c["bm25_idf_sum"] = bm25_idf_sum
            c["lexical_rank_score"] = bm25_idf_sum + (c["entity_boost"] * 4.0)

        # Ranker 1: BM25/IDF + Entity Match
        lexical_pool = [c for c in pre_scored if c["lexical_rank_score"] > 0.0]
        lexical_pool.sort(
            key=lambda c: (c["lexical_rank_score"], c["cosine_sim"], c["emotional_boost"]),
            reverse=True,
        )
        keyword_ranked = [c["id"] for c in lexical_pool]
        top_keyword_score = lexical_pool[0]["lexical_rank_score"] if lexical_pool else 0.0

        # Ranker 2: Max-Cosine Similarity + Sub-Query Seeded MMR Diversity
        cosine_sorted = sorted(
            pre_scored,
            key=lambda c: (c["cosine_sim"], c["emotional_boost"]),
            reverse=True,
        )
        mmr_pool_size = min(len(cosine_sorted), 16)
        mmr_pool: list[dict] = []
        mmr_pool_ids: set[str] = set()
        if len(active_query_vecs) > 1:
            per_q_ranked = [
                sorted(pre_scored, key=lambda c, idx=qi: c["per_q_sims"][idx], reverse=True)
                for qi in range(len(active_query_vecs))
            ]
            for slot in range(2):
                for ranked_for_q in per_q_ranked:
                    if len(mmr_pool) >= mmr_pool_size:
                        break
                    if slot < len(ranked_for_q):
                        cand = ranked_for_q[slot]
                        if cand["id"] not in mmr_pool_ids:
                            mmr_pool.append(cand)
                            mmr_pool_ids.add(cand["id"])
        for cand in cosine_sorted:
            if len(mmr_pool) >= mmr_pool_size:
                break
            if cand["id"] not in mmr_pool_ids:
                mmr_pool.append(cand)
                mmr_pool_ids.add(cand["id"])

        mmr_target_k = min(len(mmr_pool), 10)
        mmr_selected = mmr_select(
            [(c["id"], c["cosine_sim"], c["vec"]) for c in mmr_pool],
            top_k=mmr_target_k,
            lambda_mult=0.7,
        )
        mmr_ids = [cid for cid, _sim in mmr_selected]
        mmr_seen = set(mmr_ids)
        embedding_ranked = mmr_ids + [
            c["id"] for c in cosine_sorted if c["id"] not in mmr_seen
        ]

        # Reciprocal Rank Fusion (k=60)
        fused_pairs = fuse_rrf(keyword_ranked, embedding_ranked, k=60)
        rrf_map = {cid: rrf_val for cid, rrf_val in fused_pairs}
        rrf_rank_map = {cid: idx for idx, (cid, _val) in enumerate(fused_pairs)}
        max_rrf = 2.0 / 61.0

        for c in pre_scored:
            rrf_norm = rrf_map.get(c["id"], 0.0) / max_rrf
            lexical_boost = min(0.30, c["bm25_idf_sum"] * 0.06 + c["overlap_count"] * 0.03)
            c["raw_score"] = (
                0.45 * c["cosine_sim"]
                + 0.55 * rrf_norm
                + c["entity_boost"]
                + lexical_boost
                + c["emotional_boost"]
            )

        ordered_candidates = sorted(
            pre_scored,
            key=lambda c: (
                c["raw_score"],
                -rrf_rank_map.get(c["id"], 99999),
                c["lexical_rank_score"],
                c["cosine_sim"],
                c["emotional_boost"],
            ),
            reverse=True,
        )

        results: list[tuple[RecalledMemoryItem, sqlite3.Row]] = []
        prev_score: float | None = None
        for c in ordered_candidates:
            row = c["row"]
            raw_score = c["raw_score"]
            if prev_score is not None and raw_score >= prev_score:
                raw_score = max(0.0001, prev_score - 0.0001)
            final_score = round(raw_score, 4)
            prev_score = final_score

            item = RecalledMemoryItem(
                id=row["id"],
                source_type=row["source_type"],
                title=row["title"],
                content=row["content"],
                short_content=build_short_memory_content(row["title"], row["content"]),
                render_form="full",
                score=final_score,
            )
            results.append((item, row))

        return results, keyword_ranked, embedding_ranked, top_keyword_score

    @staticmethod
    def _select_balanced_recalled_items(
        eligible_pairs: Sequence[tuple[RecalledMemoryItem, sqlite3.Row]],
        eff_limit: int,
        *,
        episodic_chunk_spans: Mapping[str, tuple[int, int]] | None = None,
        turn_depth_by_id: Mapping[str, int] | None = None,
    ) -> list[RecalledMemoryItem]:
        """Deduplicate overlapping turn/chunk memories and reserve a non-episodic slot when available."""
        if eff_limit <= 0 or not eligible_pairs:
            return []

        episodic_types = {"episodic_chunk", "turn_verbatim"}
        has_non_episodic = any(
            item.source_type not in episodic_types for item, _row in eligible_pairs
        )
        episodic_cap = (
            min(eff_limit, max(2, eff_limit - 1)) if has_non_episodic else eff_limit
        )

        seen_turn_ids: set[str] = set()
        seen_turn_depths: set[int] = set()
        seen_chunk_spans: list[tuple[int, int]] = []

        def _is_episodic_duplicate(item: RecalledMemoryItem) -> bool:
            tid = extract_turn_id_from_vector_entry_id(item.id, item.source_type)
            if tid:
                if tid in seen_turn_ids:
                    return True
                depth = turn_depth_by_id.get(tid) if turn_depth_by_id else None
                if depth is not None and any(lo <= depth <= hi for lo, hi in seen_chunk_spans):
                    return True
                return False
            if item.source_type == "episodic_chunk" and episodic_chunk_spans:
                span = episodic_chunk_spans.get(item.id)
                if span is not None:
                    lo, hi = span
                    if any(lo <= d <= hi for d in seen_turn_depths):
                        return True
                    if any(not (hi < s_lo or lo > s_hi) for s_lo, s_hi in seen_chunk_spans):
                        return True
            return False

        def _mark_episodic_selected(item: RecalledMemoryItem) -> None:
            tid = extract_turn_id_from_vector_entry_id(item.id, item.source_type)
            if tid:
                seen_turn_ids.add(tid)
                depth = turn_depth_by_id.get(tid) if turn_depth_by_id else None
                if depth is not None:
                    seen_turn_depths.add(depth)
            elif item.source_type == "episodic_chunk" and episodic_chunk_spans:
                span = episodic_chunk_spans.get(item.id)
                if span is not None:
                    seen_chunk_spans.append(span)

        selected: list[RecalledMemoryItem] = []
        deferred_episodic: list[RecalledMemoryItem] = []
        episodic_count = 0

        for item, _row in eligible_pairs:
            if len(selected) >= eff_limit:
                break
            if item.source_type in episodic_types:
                if _is_episodic_duplicate(item):
                    continue
                if episodic_count >= episodic_cap:
                    deferred_episodic.append(item)
                    continue
                selected.append(item)
                episodic_count += 1
                _mark_episodic_selected(item)
            else:
                selected.append(item)

        if len(selected) < eff_limit and deferred_episodic:
            for item in deferred_episodic:
                if len(selected) >= eff_limit:
                    break
                if _is_episodic_duplicate(item):
                    continue
                selected.append(item)
                _mark_episodic_selected(item)

        return selected

    async def search_memories(
        self,
        *,
        queries: list[str],
        mentioned_entities: list[str],
        world_id: str,
        character_id: str,
        campaign_id: str,
        valid_branch_turn_ids: Iterable[str],
        exclude_location_id: str | None = None,
        overridden_location_ids: set[str] | None = None,
        exclude_container_id: str | None = None,
        overridden_container_ids: set[str] | None = None,
        character_present_turn_ids: Iterable[str] | None = None,
        exclude_turn_ids: Iterable[str] | None = None,
        episodic_chunk_spans: Mapping[str, tuple[int, int]] | None = None,
        turn_depth_by_id: Mapping[str, int] | None = None,
        recent_turn_texts: Sequence[str] | None = None,
        use_dynamic_max: bool = False,
        top_k: int = 4,
    ) -> list[RecalledMemoryItem]:
        """Perform branch-safe hybrid BM25/IDF + MMR + RRF search across world, location, container, shard, and episodic scopes."""
        valid_turns = set(valid_branch_turn_ids)
        excluded_turns = set(exclude_turn_ids) if exclude_turn_ids is not None else set()
        present_turns = (
            set(character_present_turn_ids)
            if character_present_turn_ids is not None
            else None
        )
        effective_queries, query_text = self._normalize_effective_queries(queries, mentioned_entities)
        if not effective_queries:
            return []

        query_vecs, active_query_fp = await _resolve_batch_embeddings(effective_queries, is_query=True)
        remote_lore_min_cosine = 0.35 if active_query_fp.startswith("local_hash|") else 0.70

        conn = self._connect()
        try:
            overridden_locs = (
                overridden_location_ids
                if overridden_location_ids is not None
                else self._load_overridden_location_ids(conn, campaign_id)
            )
            overridden_conts = (
                overridden_container_ids
                if overridden_container_ids is not None
                else self._load_overridden_container_ids(conn, campaign_id)
            )
            tombstoned_lore_ids = self._load_tombstoned_lore_ids(conn, campaign_id, valid_turns)
            has_campaign_shards = conn.execute(
                """
                SELECT 1 FROM vector_entries
                WHERE campaign_id = ? AND character_id = ? AND source_type = 'character_shard'
                LIMIT 1
                """,
                (campaign_id, character_id),
            ).fetchone() is not None

            if has_campaign_shards:
                char_clause = "(character_id = ? AND campaign_id = ? AND source_type = 'character_shard')"
                params = (
                    world_id,
                    campaign_id,
                    world_id,
                    campaign_id,
                    world_id,
                    campaign_id,
                    character_id,
                    campaign_id,
                    campaign_id,
                )
            else:
                char_clause = "(character_id = ? AND (campaign_id IS NULL OR campaign_id = '') AND source_type = 'character_shard')"
                params = (
                    world_id,
                    campaign_id,
                    world_id,
                    campaign_id,
                    world_id,
                    campaign_id,
                    character_id,
                    campaign_id,
                )

            rows = conn.execute(
                f"""
                SELECT id, source_type, location_id, container_id, character_id, campaign_id,
                       anchor_turn_id, superseded_at_turn_id, superseded_at_turn_ids_json,
                       title, content, keywords_json, embedding_blob, embedding_fingerprint,
                       emotional_weight
                FROM vector_entries
                WHERE (world_id = ? AND source_type = 'lore' AND (campaign_id IS NULL OR campaign_id = '' OR campaign_id = ?))
                   OR (world_id = ? AND source_type = 'location_lore' AND (campaign_id IS NULL OR campaign_id = '' OR campaign_id = ?))
                   OR (world_id = ? AND source_type = 'container_lore' AND (campaign_id IS NULL OR campaign_id = '' OR campaign_id = ?))
                   OR {char_clause}
                   OR (campaign_id = ? AND source_type IN ('episodic_chunk', 'turn_verbatim'))
                """,
                params,
            ).fetchall()
        finally:
            conn.close()

        candidate_rows: list[sqlite3.Row] = []
        for row in rows:
            row_fp = row["embedding_fingerprint"]
            if row_fp is not None and row_fp != active_query_fp:
                continue  # embedded in a different vector space: stale until reindexed, never garbage-scored
            anchor_turn = row["anchor_turn_id"]
            row_keys = row.keys()
            superseded_turns = _row_superseded_turn_ids(row, row_keys)
            # Enforce strict timeline branch isolation for turn-anchored or superseded memories
            if anchor_turn is not None and anchor_turn not in valid_turns:
                continue
            if any(tid in valid_turns for tid in superseded_turns):
                continue

            stype = row["source_type"]
            if stype in ("lore", "location_lore", "container_lore") and row["id"] in tombstoned_lore_ids:
                continue
            if stype == "location_lore":
                if not self._is_scoped_lore_row_eligible(
                    row,
                    row_keys=row_keys,
                    scope_column="location_id",
                    exclude_scope_id=exclude_location_id,
                    overridden_scope_ids=overridden_locs,
                    campaign_id=campaign_id,
                ):
                    continue
            elif stype == "container_lore":
                if not self._is_scoped_lore_row_eligible(
                    row,
                    row_keys=row_keys,
                    scope_column="container_id",
                    exclude_scope_id=exclude_container_id,
                    overridden_scope_ids=overridden_conts,
                    campaign_id=campaign_id,
                ):
                    continue

            # Enforce working-window exclusion, whisper privacy, and spatial room isolation
            if stype == "turn_verbatim":
                tid = extract_turn_id_from_vector_entry_id(row["id"], "turn_verbatim") or anchor_turn
                if tid and tid in excluded_turns:
                    continue
                row_cid = row["character_id"]
                if row_cid and row_cid != character_id:
                    continue
                if (
                    anchor_turn is not None
                    and present_turns is not None
                    and anchor_turn not in present_turns
                    and row_cid != character_id
                ):
                    continue
            elif (
                stype == "episodic_chunk"
                and anchor_turn is not None
                and present_turns is not None
                and anchor_turn not in present_turns
                and row["character_id"] != character_id
            ):
                continue

            candidate_rows.append(row)

        ranked_pairs, kw_ranked, emb_ranked, top_kw_score = self._rank_candidate_rows_hybrid(
            candidate_rows,
            query_text=query_text,
            query_vecs=query_vecs,
            effective_queries=effective_queries,
            queries=queries,
            mentioned_entities=mentioned_entities,
            recent_turn_texts=recent_turn_texts,
            remote_lore_min_cosine=remote_lore_min_cosine,
        )
        eff_limit = (
            compute_dynamic_max(kw_ranked, emb_ranked, top_k, top_kw_score)
            if use_dynamic_max
            else top_k
        )
        return self._select_balanced_recalled_items(
            ranked_pairs,
            eff_limit,
            episodic_chunk_spans=episodic_chunk_spans,
            turn_depth_by_id=turn_depth_by_id,
        )

    async def search_memories_for_characters(
        self,
        *,
        queries: list[str],
        mentioned_entities: list[str],
        world_id: str,
        campaign_id: str,
        character_ids: list[str],
        valid_branch_turn_ids: Iterable[str],
        exclude_location_id: str | None = None,
        overridden_location_ids: set[str] | None = None,
        exclude_container_id: str | None = None,
        overridden_container_ids: set[str] | None = None,
        present_turn_ids_by_char: Mapping[str, set[str]] | None = None,
        character_witnessed_turn_ids: Mapping[str, set[str]] | None = None,
        exclude_turn_ids: Iterable[str] | None = None,
        exclude_turn_ids_by_char: Mapping[str, Iterable[str]] | None = None,
        episodic_chunk_spans: Mapping[str, tuple[int, int]] | None = None,
        episodic_chunk_witnesses: Mapping[str, Iterable[str]] | None = None,
        turn_depth_by_id: Mapping[str, int] | None = None,
        recent_turn_texts: Sequence[str] | None = None,
        use_dynamic_max: bool = False,
        top_k: int = 4,
    ) -> ScopedMemoryRecallBundle:
        """
        Embed queries once, query SQLite once across all present characters,
        and partition memories strictly by character epistemic scope.
        """
        witnessed_by_char = (
            present_turn_ids_by_char
            if present_turn_ids_by_char is not None
            else (character_witnessed_turn_ids or {})
        )
        valid_turns = set(valid_branch_turn_ids)
        shared_excluded_turns = set(exclude_turn_ids) if exclude_turn_ids is not None else set()
        char_set = set(character_ids)
        effective_queries, query_text = self._normalize_effective_queries(queries, mentioned_entities)
        if not effective_queries:
            return ScopedMemoryRecallBundle(
                shared_scene_items=[],
                by_character={cid: [] for cid in character_ids},
            )

        query_vecs, active_query_fp = await _resolve_batch_embeddings(effective_queries, is_query=True)
        remote_lore_min_cosine = 0.35 if active_query_fp.startswith("local_hash|") else 0.70

        conn = self._connect()
        try:
            overridden_locs = (
                overridden_location_ids
                if overridden_location_ids is not None
                else self._load_overridden_location_ids(conn, campaign_id)
            )
            overridden_conts = (
                overridden_container_ids
                if overridden_container_ids is not None
                else self._load_overridden_container_ids(conn, campaign_id)
            )
            tombstoned_lore_ids = self._load_tombstoned_lore_ids(conn, campaign_id, valid_turns)
            chunk_witnesses_by_id: dict[str, set[str]] = {}
            if episodic_chunk_witnesses is not None:
                chunk_witnesses_by_id = {
                    chunk_id: set(wids) for chunk_id, wids in episodic_chunk_witnesses.items()
                }
            else:
                chunk_rows = conn.execute(
                    "SELECT id, witness_character_ids_json FROM episodic_chunks WHERE campaign_id = ?",
                    (campaign_id,),
                ).fetchall()
                for crow in chunk_rows:
                    try:
                        raw_w = json.loads(crow["witness_character_ids_json"] or "[]")
                        if isinstance(raw_w, list):
                            chunk_witnesses_by_id[crow["id"]] = {
                                str(w) for w in raw_w if isinstance(w, str) and w.strip()
                            }
                    except Exception:
                        chunk_witnesses_by_id[crow["id"]] = set()
            chars_with_camp_shards: set[str] = set()
            shard_clause = ""
            shard_params: tuple[str, ...] = ()
            if char_set:
                placeholders = ",".join("?" for _ in char_set)
                camp_shard_rows = conn.execute(
                    f"""
                    SELECT DISTINCT character_id FROM vector_entries
                    WHERE campaign_id = ? AND source_type = 'character_shard' AND character_id IN ({placeholders})
                    """,
                    (campaign_id, *char_set),
                ).fetchall()
                chars_with_camp_shards = {r["character_id"] for r in camp_shard_rows}
                shard_clause = f" OR (source_type = 'character_shard' AND character_id IN ({placeholders}))"
                shard_params = tuple(char_set)

            rows = conn.execute(
                f"""
                SELECT id, source_type, location_id, container_id, character_id, campaign_id,
                       anchor_turn_id, superseded_at_turn_id, superseded_at_turn_ids_json,
                       title, content, keywords_json, embedding_blob, embedding_fingerprint,
                       emotional_weight
                FROM vector_entries
                WHERE (world_id = ? AND source_type = 'lore' AND (campaign_id IS NULL OR campaign_id = '' OR campaign_id = ?))
                   OR (world_id = ? AND source_type = 'location_lore' AND (campaign_id IS NULL OR campaign_id = '' OR campaign_id = ?))
                   OR (world_id = ? AND source_type = 'container_lore' AND (campaign_id IS NULL OR campaign_id = '' OR campaign_id = ?))
                   {shard_clause}
                   OR (campaign_id = ? AND source_type IN ('episodic_chunk', 'turn_verbatim'))
                """,
                (world_id, campaign_id, world_id, campaign_id, world_id, campaign_id, *shard_params, campaign_id),
            ).fetchall()
        finally:
            conn.close()

        candidate_rows: list[sqlite3.Row] = []
        for row in rows:
            row_fp = row["embedding_fingerprint"]
            if row_fp is not None and row_fp != active_query_fp:
                continue  # embedded in a different vector space: stale until reindexed, never garbage-scored
            anchor_turn = row["anchor_turn_id"]
            row_keys = row.keys()
            superseded_turns = _row_superseded_turn_ids(row, row_keys)
            if anchor_turn is not None and anchor_turn not in valid_turns:
                continue
            if any(tid in valid_turns for tid in superseded_turns):
                continue

            stype = row["source_type"]
            if stype in ("lore", "location_lore", "container_lore") and row["id"] in tombstoned_lore_ids:
                continue
            if stype == "location_lore":
                if not self._is_scoped_lore_row_eligible(
                    row,
                    row_keys=row_keys,
                    scope_column="location_id",
                    exclude_scope_id=exclude_location_id,
                    overridden_scope_ids=overridden_locs,
                    campaign_id=campaign_id,
                ):
                    continue
            elif stype == "container_lore":
                if not self._is_scoped_lore_row_eligible(
                    row,
                    row_keys=row_keys,
                    scope_column="container_id",
                    exclude_scope_id=exclude_container_id,
                    overridden_scope_ids=overridden_conts,
                    campaign_id=campaign_id,
                ):
                    continue
            elif stype == "character_shard":
                row_cid = row["character_id"]
                row_camp = row["campaign_id"] or ""
                if row_cid in chars_with_camp_shards:
                    if row_camp != campaign_id:
                        continue
                else:
                    if row_camp:
                        continue

            candidate_rows.append(row)

        scored_candidates, kw_ranked, emb_ranked, top_kw_score = self._rank_candidate_rows_hybrid(
            candidate_rows,
            query_text=query_text,
            query_vecs=query_vecs,
            effective_queries=effective_queries,
            queries=queries,
            mentioned_entities=mentioned_entities,
            recent_turn_texts=recent_turn_texts,
            remote_lore_min_cosine=remote_lore_min_cosine,
        )
        eff_limit = (
            compute_dynamic_max(kw_ranked, emb_ranked, top_k, top_kw_score)
            if use_dynamic_max
            else top_k
        )

        # 1. Shared scene items: world lore + referenced remote location/container lore + witnessed public episodic/turn memories
        shared_eligible: list[tuple[RecalledMemoryItem, sqlite3.Row]] = []
        if not char_set:
            all_present_turn_ids = valid_turns
        else:
            all_present_turn_ids = (
                set().union(*witnessed_by_char.values()) if witnessed_by_char else set()
            )

        for item, row in scored_candidates:
            stype = row["source_type"]
            if stype in ("lore", "location_lore", "container_lore"):
                shared_eligible.append((item, row))
            elif stype == "episodic_chunk":
                if not char_set:
                    shared_eligible.append((item, row))
                elif row["id"] in chunk_witnesses_by_id:
                    if chunk_witnesses_by_id[row["id"]] & char_set:
                        shared_eligible.append((item, row))
                else:
                    anchor_turn = row["anchor_turn_id"]
                    if anchor_turn is None or anchor_turn in all_present_turn_ids:
                        shared_eligible.append((item, row))
            elif stype == "turn_verbatim":
                if row["character_id"]:
                    continue  # Whisper-private verbatim turns never enter shared scene recall
                tid = extract_turn_id_from_vector_entry_id(row["id"], "turn_verbatim") or row["anchor_turn_id"]
                if tid and tid in shared_excluded_turns:
                    continue
                anchor_turn = row["anchor_turn_id"]
                if anchor_turn is None or anchor_turn in all_present_turn_ids:
                    shared_eligible.append((item, row))

        shared_scene_items = self._select_balanced_recalled_items(
            shared_eligible,
            eff_limit,
            episodic_chunk_spans=episodic_chunk_spans,
            turn_depth_by_id=turn_depth_by_id,
        )

        # 2. Per-character items: strictly partitioned by character epistemic scope
        by_char: dict[str, list[RecalledMemoryItem]] = {cid: [] for cid in character_ids}
        for cid in character_ids:
            char_witnessed_turns = witnessed_by_char.get(cid, set())
            char_excluded_turns = set(shared_excluded_turns)
            if exclude_turn_ids_by_char and cid in exclude_turn_ids_by_char:
                char_excluded_turns.update(exclude_turn_ids_by_char[cid])
            char_eligible: list[tuple[RecalledMemoryItem, sqlite3.Row]] = []
            for item, row in scored_candidates:
                stype = row["source_type"]
                row_cid = row["character_id"]
                if stype in ("lore", "location_lore", "container_lore"):
                    char_eligible.append((item, row))
                elif stype == "character_shard":
                    if row_cid == cid:
                        char_eligible.append((item, row))
                elif stype == "episodic_chunk":
                    if row["id"] in chunk_witnesses_by_id:
                        if cid in chunk_witnesses_by_id[row["id"]]:
                            char_eligible.append((item, row))
                    else:
                        anchor_turn = row["anchor_turn_id"]
                        if anchor_turn is None or anchor_turn in char_witnessed_turns or row_cid == cid:
                            char_eligible.append((item, row))
                elif stype == "turn_verbatim":
                    if row_cid and row_cid != cid:
                        continue
                    tid = extract_turn_id_from_vector_entry_id(row["id"], "turn_verbatim") or row["anchor_turn_id"]
                    if tid and tid in char_excluded_turns:
                        continue
                    anchor_turn = row["anchor_turn_id"]
                    if anchor_turn is None or anchor_turn in char_witnessed_turns or row_cid == cid:
                        char_eligible.append((item, row))
            by_char[cid] = self._select_balanced_recalled_items(
                char_eligible,
                eff_limit,
                episodic_chunk_spans=episodic_chunk_spans,
                turn_depth_by_id=turn_depth_by_id,
            )

        return ScopedMemoryRecallBundle(
            shared_scene_items=shared_scene_items,
            by_character=by_char,
        )
