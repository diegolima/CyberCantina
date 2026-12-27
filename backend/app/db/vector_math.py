"""Embedding helpers, lexical TF-IDF activations, MMR, and RRF math."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Sequence
import hashlib
import logging
import math
import os
import re
import threading
from dataclasses import dataclass
from typing import Any, Literal

import httpx
import numpy as np

from app.config import settings
from app.providers.openai_compat import get_openai_compat_provider
from app.providers.probe import bearer_headers
from app.providers.resolver import resolve_system_profile
from app.schemas.turn import RecalledMemoryItem
from app.schemas.world import format_lore_display_title

logger = logging.getLogger("cybercantina.db.vector_math")

FASTEMBED_MODEL_NAME = "BAAI/bge-small-en-v1.5"


@dataclass(frozen=True)
class ScopedMemoryRecallBundle:
    """Scoped memory retrieval results partitioned between shared room items and private character memories."""

    shared_scene_items: list[RecalledMemoryItem]
    by_character: dict[str, list[RecalledMemoryItem]]


_WORD_RE = re.compile(r"[a-z0-9_']+", re.IGNORECASE)
_FASTEMBED_MODEL: Any = None
_FASTEMBED_LOCK = threading.Lock()

_STOPWORDS: frozenset[str] = frozenset(
    {
        "a", "about", "above", "after", "again", "against", "all", "am", "an", "and",
        "any", "are", "as", "at", "be", "because", "been", "before", "being", "below",
        "between", "both", "but", "by", "can", "could", "did", "do", "does", "doing",
        "down", "during", "each", "few", "for", "from", "further", "had", "has", "have",
        "having", "he", "her", "here", "hers", "herself", "him", "himself", "his", "how",
        "i", "if", "in", "into", "is", "it", "its", "itself", "just", "me", "more",
        "most", "my", "myself", "no", "nor", "not", "now", "of", "off", "on", "once",
        "only", "or", "other", "our", "ours", "ourselves", "out", "over", "own", "same",
        "she", "should", "so", "some", "such", "than", "that", "the", "their", "theirs",
        "them", "themselves", "then", "there", "these", "they", "this", "those", "through",
        "to", "too", "under", "until", "up", "very", "was", "we", "were", "what", "when",
        "where", "which", "while", "who", "whom", "why", "will", "with", "would", "you",
        "your", "yours", "yourself", "yourselves",
    }
)


def _tokenize(text: str) -> list[str]:
    return [tok.lower() for tok in _WORD_RE.findall(text)]


def build_short_memory_content(title: str, content: str, max_chars: int = 140) -> str:
    """Extract a compact 1-line synopsis from memory content for two-form budget packing."""
    cleaned = " ".join((content or "").replace("\r", " ").replace("\n", " ").split()).strip()
    if not cleaned:
        return (title or "").strip()[:max_chars]
    first_sent = cleaned.split(". ")[0].strip()
    if first_sent and not first_sent.endswith((".", "!", "?")):
        first_sent += "."
    candidate = first_sent if first_sent else cleaned
    if len(candidate) <= max_chars:
        return candidate
    return candidate[: max_chars - 1].rstrip() + "…"


def compute_corpus_idf(doc_token_sets: Sequence[set[str]]) -> dict[str, float]:
    """Compute BM25-style inverse document frequency across candidate documents."""
    n_docs = len(doc_token_sets)
    if n_docs == 0:
        return {}
    df_counts: dict[str, int] = {}
    for tok_set in doc_token_sets:
        for tok in tok_set:
            df_counts[tok] = df_counts.get(tok, 0) + 1
    idf: dict[str, float] = {}
    for tok, df in df_counts.items():
        idf[tok] = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
    return idf


def extract_context_activations(
    queries: Sequence[str],
    mentioned_entities: Sequence[str],
    recent_turn_texts: Sequence[str] | None = None,
) -> tuple[dict[str, float], set[str]]:
    """Build recency-graded lexical activation weights across entities, queries, and recent turns.

    Weights:
    - Mentioned entities: 1.5
    - Explicit search queries & current user message: 1.0
    - Recent 2 turns: 0.65
    - Older working window turns: 0.25
    """
    token_weights: dict[str, float] = {}
    entity_phrases: set[str] = set()

    def _add_tokens(text: str, weight: float, allow_stopwords: bool = False) -> None:
        for tok in _tokenize(text):
            if len(tok) < 2:
                continue
            if not allow_stopwords and tok in _STOPWORDS:
                continue
            if weight > token_weights.get(tok, 0.0):
                token_weights[tok] = weight

    for ent in mentioned_entities:
        clean_ent = ent.strip().lower()
        if not clean_ent:
            continue
        entity_phrases.add(clean_ent)
        _add_tokens(clean_ent, 1.5, allow_stopwords=False)

    for q in queries:
        if q and q.strip():
            _add_tokens(q, 1.0, allow_stopwords=False)

    if recent_turn_texts:
        older_turns = recent_turn_texts[:-2]
        recent_two = recent_turn_texts[-2:]
        for txt in older_turns:
            if txt:
                _add_tokens(txt, 0.25, allow_stopwords=False)
        for txt in recent_two:
            if txt:
                _add_tokens(txt, 0.65, allow_stopwords=False)

    return token_weights, entity_phrases


def mmr_select(
    pool: Sequence[tuple[str, float, np.ndarray]],
    top_k: int,
    lambda_mult: float = 0.7,
) -> list[tuple[str, float]]:
    """Greedy Maximal Marginal Relevance (MMR) selection over (entry_id, cosine_sim, unit_vec).

    Always seeds with the top-1 cosine similarity item so the strongest semantic match is never lost.
    """
    if not pool or top_k <= 0:
        return []
    ordered_pool = sorted(pool, key=lambda x: x[1], reverse=True)
    selected: list[tuple[str, float, np.ndarray]] = [ordered_pool[0]]
    remaining = list(ordered_pool[1:])

    while remaining and len(selected) < top_k:
        best_idx = 0
        best_mmr = -1e9
        for idx, (_cid, cos_sim, vec) in enumerate(remaining):
            max_sim_to_selected = 0.0
            for _scid, _scos, svec in selected:
                if vec.shape == svec.shape:
                    sim = float(np.dot(vec, svec))
                    if sim > max_sim_to_selected:
                        max_sim_to_selected = sim
            mmr_val = lambda_mult * cos_sim - (1.0 - lambda_mult) * max_sim_to_selected
            if mmr_val > best_mmr:
                best_mmr = mmr_val
                best_idx = idx
        selected.append(remaining.pop(best_idx))

    return [(cid, cos_sim) for cid, cos_sim, _vec in selected]


def fuse_rrf(
    keyword_ranked: Sequence[str],
    embedding_ranked: Sequence[str],
    k: int = 60,
    kw_weight: float = 1.0,
    emb_weight: float = 1.0,
) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion (RRF) combining lexical and semantic rank lists without weight-tuning brittleness."""
    scores: dict[str, float] = {}
    first_rank: dict[str, int] = {}

    for rank_idx, doc_id in enumerate(keyword_ranked, start=1):
        scores[doc_id] = scores.get(doc_id, 0.0) + kw_weight / float(k + rank_idx)
        first_rank[doc_id] = min(first_rank.get(doc_id, rank_idx), rank_idx)

    for rank_idx, doc_id in enumerate(embedding_ranked, start=1):
        scores[doc_id] = scores.get(doc_id, 0.0) + emb_weight / float(k + rank_idx)
        first_rank[doc_id] = min(first_rank.get(doc_id, rank_idx), rank_idx)

    fused = sorted(
        scores.items(),
        key=lambda pair: (pair[1], -first_rank.get(pair[0], 9999)),
        reverse=True,
    )
    return fused


def compute_dynamic_max(
    keyword_ranked: Sequence[str],
    embedding_ranked: Sequence[str],
    base_top_k: int,
    top_keyword_score: float,
) -> int:
    """Consensus-driven recall ceiling based on agreement between lexical and embedding rankers."""
    if base_top_k <= 0:
        return 0
    if not keyword_ranked and not embedding_ranked:
        return base_top_k

    if (
        keyword_ranked
        and embedding_ranked
        and keyword_ranked[0] == embedding_ranked[0]
        and top_keyword_score >= 3.0
    ):
        return min(base_top_k + 2, 10)

    kw_top3 = set(keyword_ranked[:3])
    emb_top3 = set(embedding_ranked[:3])
    overlap_top3 = len(kw_top3 & emb_top3)
    if overlap_top3 >= 2:
        return min(base_top_k + 1, 8)

    if top_keyword_score < 1.2 and overlap_top3 == 0 and base_top_k > 2:
        return max(2, base_top_k - 1)

    return base_top_k


def compute_local_hash_embedding(text: str, dims: int = 384) -> np.ndarray:
    """Compute a normalized n-gram + word feature-hashed embedding vector."""
    if dims <= 0:
        return np.zeros(0, dtype=np.float32)
    vec = np.zeros(dims, dtype=np.float32)
    tokens = _tokenize(text)
    if not tokens:
        return vec

    # Unigrams, bigrams, and character 4-grams for morphological resilience
    features: list[tuple[str, float]] = []
    for i, tok in enumerate(tokens):
        features.append((f"w:{tok}", 1.5))
        if i + 1 < len(tokens):
            features.append((f"bi:{tok}_{tokens[i + 1]}", 1.2))
        if len(tok) >= 4:
            for j in range(len(tok) - 3):
                features.append((f"c4:{tok[j : j + 4]}", 0.5))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dims
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * weight

    norm = float(np.linalg.norm(vec))
    if norm > 1e-8:
        vec /= norm
    return vec


def _normalize_vector(raw: Any) -> np.ndarray:
    arr = np.asarray(raw, dtype=np.float32)
    if not np.isfinite(arr).all():
        raise ValueError("Embedding vector contains non-finite values.")
    norm = float(np.linalg.norm(arr))
    if norm > 1e-8:
        arr = arr / norm
    return arr


def _normalize_batch(raw_vectors: Iterable[Any]) -> list[np.ndarray]:
    return [_normalize_vector(v) for v in raw_vectors]


def reset_fastembed_model_cache() -> None:
    """Clear the cached fastembed TextEmbedding instance (intended for tests)."""
    global _FASTEMBED_MODEL
    with _FASTEMBED_LOCK:
        _FASTEMBED_MODEL = None


def _resolve_fastembed_threads() -> int:
    """Return bounded ONNX Runtime intra-op thread count so small hosts stay responsive."""
    raw = os.environ.get("CYBERCANTINA_FASTEMBED_THREADS", "").strip()
    if raw:
        try:
            parsed = int(raw)
            if parsed > 0:
                return parsed
        except ValueError:
            pass
    return min(2, max(1, os.cpu_count() or 1))


def _resolve_fastembed_batch_size() -> int:
    """Return bounded ONNX inference batch size (default 2) to prevent OOM spikes on 1 GB hosts."""
    raw = os.environ.get("CYBERCANTINA_FASTEMBED_BATCH_SIZE", "").strip()
    if raw:
        try:
            parsed = int(raw)
            if parsed > 0:
                return parsed
        except ValueError:
            pass
    return 2


def _get_fastembed_model() -> Any:
    """Thread-safe lazy loader for the pinned ONNX TextEmbedding model."""
    global _FASTEMBED_MODEL
    with _FASTEMBED_LOCK:
        if _FASTEMBED_MODEL is None:
            from fastembed import TextEmbedding  # type: ignore

            cache_dir = os.environ.get("FASTEMBED_CACHE_PATH", "").strip() or None
            kwargs: dict[str, Any] = {
                "model_name": FASTEMBED_MODEL_NAME,
                "threads": _resolve_fastembed_threads(),
            }
            if cache_dir is not None:
                kwargs["cache_dir"] = cache_dir
            _FASTEMBED_MODEL = TextEmbedding(**kwargs)
        return _FASTEMBED_MODEL


def load_fastembed_model_sync() -> bool:
    """Attempt to import and initialize the pinned fastembed model synchronously."""
    try:
        _get_fastembed_model()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.info("FastEmbed model '%s' unavailable (%s); staying on fallback.", FASTEMBED_MODEL_NAME, exc)
        return False


def _embed_fastembed_sync(texts: list[str], *, is_query: bool = False) -> list[np.ndarray]:
    model = _get_fastembed_model()
    batch_size = _resolve_fastembed_batch_size()
    if is_query and hasattr(model, "query_embed"):
        raw_iter = model.query_embed(texts, batch_size=batch_size)
    elif not is_query and hasattr(model, "passage_embed"):
        raw_iter = model.passage_embed(texts, batch_size=batch_size)
    else:
        raw_iter = model.embed(texts, batch_size=batch_size)
    vecs = _normalize_batch(list(raw_iter))
    if len(vecs) != len(texts):
        raise ValueError(f"FastEmbed returned {len(vecs)} vectors for {len(texts)} inputs")
    return vecs


def current_embedding_fingerprint() -> str:
    """Identify the active embedding space; vectors from different fingerprints are not comparable."""
    profile = settings.embedding_profile
    if profile.mode == "local_hash":
        return f"local_hash|{profile.dimensions}"
    if profile.mode == "fastembed":
        return f"fastembed|{FASTEMBED_MODEL_NAME}"
    return f"openai_compat|{profile.provider_id or profile.base_url}|{profile.model}"


async def embed_texts_with_fingerprint(
    texts: Sequence[str],
    *,
    is_query: bool = False,
) -> tuple[list[np.ndarray], str]:
    """Generate normalized float32 embeddings in batch and return the actual space fingerprint produced.

    If a neural provider or fastembed fails at runtime and falls back to local_hash, the returned
    fingerprint reflects ``local_hash|{dims}`` so callers never poison the vector store with mismatched
    space stamps.
    """
    profile = settings.embedding_profile
    dims = profile.dimensions
    text_list = [str(t) for t in texts]
    if not text_list:
        return [], current_embedding_fingerprint()

    local_fp = f"local_hash|{dims}"

    if profile.mode == "openai_compat":
        try:
            endpoint = resolve_system_profile(profile, "embedding") if profile.provider_id else None  # type: ignore[arg-type]
            if endpoint is not None:
                base = endpoint.root_url.rstrip("/")
                token = endpoint.bearer_token
            else:
                base = profile.base_url.rstrip("/")
                token = profile.api_key if profile.api_key not in ("", "ollama") else None
            adapter = get_openai_compat_provider(endpoint.type) if endpoint is not None else None
            if adapter is not None:
                v1_url = endpoint.root_url.rstrip("/")
                root_url = v1_url
                native_headers = {}
                headers = adapter.build_probe_headers(token)
                embeddings_endpoint = adapter.embeddings_url(v1_url)
            else:
                root_url = base[: -len("/v1")].rstrip("/") if base.endswith("/v1") else base
                v1_url = base if base.endswith("/v1") else f"{base}/v1"
                native_headers = bearer_headers(token)
                headers = {"Authorization": f"Bearer {token or 'ollama'}"}
                embeddings_endpoint = f"{v1_url}/embeddings"

            input_payload: str | list[str] = text_list[0] if len(text_list) == 1 else text_list
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
                # 1. Try native Ollama /api/embed (skip for OpenAI-compatible providers)
                if adapter is None:
                    ollama_resp = await client.post(
                        f"{root_url}/api/embed",
                        headers=native_headers,
                        json={"model": profile.model, "input": input_payload},
                    )
                    if ollama_resp.status_code == 200:
                        data = ollama_resp.json()
                        embeddings = data.get("embeddings") or []
                        if len(embeddings) == len(text_list):
                            return _normalize_batch(embeddings), current_embedding_fingerprint()

                # 2. Fallback to OpenAI-compatible /embeddings
                resp = await client.post(
                    embeddings_endpoint,
                    headers=headers,
                    json={"model": profile.model, "input": input_payload},
                )
                resp.raise_for_status()
                data = resp.json()
                raw_items = list(data.get("data") or [])
                if raw_items and isinstance(raw_items[0], dict) and "index" in raw_items[0]:
                    raw_items.sort(key=lambda item: int(item.get("index", 0)))
                if len(raw_items) != len(text_list):
                    raise ValueError(
                        f"Embeddings endpoint returned {len(raw_items)} items for {len(text_list)} inputs"
                    )
                return _normalize_batch(item["embedding"] for item in raw_items), current_embedding_fingerprint()
        except Exception:
            # Graceful fallback to local hash embedding with honest local_hash fingerprint
            return [compute_local_hash_embedding(t, dims=dims) for t in text_list], local_fp

    if profile.mode == "fastembed":
        try:
            vecs = await asyncio.to_thread(_embed_fastembed_sync, text_list, is_query=is_query)
            return vecs, f"fastembed|{FASTEMBED_MODEL_NAME}"
        except Exception:
            return [compute_local_hash_embedding(t, dims=dims) for t in text_list], local_fp

    return [compute_local_hash_embedding(t, dims=dims) for t in text_list], local_fp


async def embed_texts(texts: Sequence[str], *, is_query: bool = False) -> list[np.ndarray]:
    """Generate normalized float32 embeddings in batch according to the active EmbeddingProfile."""
    vecs, _fp = await embed_texts_with_fingerprint(texts, is_query=is_query)
    return vecs


async def embed_text(text: str, *, is_query: bool = False) -> np.ndarray:
    """Generate a normalized float32 embedding according to the active EmbeddingProfile."""
    vecs, _fp = await embed_texts_with_fingerprint([text], is_query=is_query)
    return vecs[0]


def combine_entry_text(title: str, content: str, keywords: list[str] | None = None) -> str:
    """Format entry fields into the canonical text string used for vector embedding."""
    kw_list = keywords or []
    return f"{title}. {content}. {' '.join(kw_list)}"


def embed_texts_with_fingerprint_sync(
    texts: Sequence[str],
    *,
    is_query: bool = False,
) -> tuple[list[np.ndarray], str]:
    """Synchronous batched embedding helper returning vectors and the actual fingerprint produced."""
    profile = settings.embedding_profile
    text_list = [str(t) for t in texts]
    if not text_list:
        return [], current_embedding_fingerprint()
    if profile.mode == "local_hash":
        return (
            [compute_local_hash_embedding(t, dims=profile.dimensions) for t in text_list],
            f"local_hash|{profile.dimensions}",
        )
    if profile.mode == "fastembed":
        try:
            vecs = _embed_fastembed_sync(text_list, is_query=is_query)
            return vecs, f"fastembed|{FASTEMBED_MODEL_NAME}"
        except Exception:
            return (
                [compute_local_hash_embedding(t, dims=profile.dimensions) for t in text_list],
                f"local_hash|{profile.dimensions}",
            )

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(
                lambda: asyncio.run(embed_texts_with_fingerprint(text_list, is_query=is_query))
            ).result()
    return asyncio.run(embed_texts_with_fingerprint(text_list, is_query=is_query))


def embed_text_with_fingerprint_sync(text: str, *, is_query: bool = False) -> tuple[np.ndarray, str]:
    """Synchronous embedding helper returning both vector and the actual fingerprint produced."""
    vecs, fp = embed_texts_with_fingerprint_sync([text], is_query=is_query)
    return vecs[0], fp


def embed_text_sync(text: str, *, is_query: bool = False) -> np.ndarray:
    """Synchronous embedding helper respecting the active EmbeddingProfile."""
    vec, _fp = embed_text_with_fingerprint_sync(text, is_query=is_query)
    return vec


def _location_lore_vector_fields(
    location_name: str, lore_title: str, entity_tags: list[str]
) -> tuple[str, list[str]]:
    """Build disambiguated vector title and keyword list including the location name."""
    vec_title = f"{location_name} — {lore_title}"
    seen_low: set[str] = set()
    vec_keywords: list[str] = []
    for kw in [location_name, *entity_tags]:
        cleaned = kw.strip()
        if cleaned and cleaned.lower() not in seen_low:
            seen_low.add(cleaned.lower())
            vec_keywords.append(cleaned)
    return vec_title, vec_keywords


def format_lore_vector_fields(
    scope_kind: Literal["world", "location", "container"],
    scope_name: str,
    title: str,
    category: str,
    event_timestamp: str | None,
    entity_tags: list[str],
) -> tuple[str, list[str]]:
    """Build canonical vector title (with `[date]` for history lore) and scope-enriched keywords."""
    display_title = format_lore_display_title(title, category, event_timestamp)
    if scope_kind == "world":
        return display_title, list(entity_tags)
    return _location_lore_vector_fields(scope_name, display_title, entity_tags)
