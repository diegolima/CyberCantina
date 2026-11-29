---
feature: verbatim-turn-recall-and-ceilings
target_version: 0.57.0
document_type: frd
status: completed
last_updated: 2026-11-29
---

# Feature Requirements Document — Phase B: Verbatim Turn Recall, Elevation Budgets & OpenAI-Compat Context Ceilings

## 1. Overview & Motivation

Building on `v0.56.0` (Semantic Retrieval Core — default `fastembed` `BAAI/bge-small-en-v1.5`, batched multi-query max-cosine retrieval, incremental branch-safe character shards, and query-first Phase 1 entity ranking), Phase B closes the remaining long-term dialogue and promise recall gaps with zero extra LLM calls per turn:

1. **Coarse Chunk-Only Episodic Recall & Truncated Elevation:** Recalling a specific exchange from hundreds of turns ago currently requires its 6-turn summary chunk to win `rag_top_k=4`. Atomic `event_{turn_id}` rows cannot elevate because their IDs are absent from `chunks_by_id`, and `elevate_compacted_episode_turns()` truncates elevated dialogue to `110` user / `160` prose chars while passing `present_characters` instead of the full campaign roster to whisper filtering.
2. **Rigid `450`-Token Recall Budget & Uncapped Rank-0 Starvation:** Expanding Rank-0 recalled turns to near-verbatim length under a fixed `450`-token `recall_budget_prose_tokens` would evict Ranks 1–4 (lore and character shards) on local `12k` models, whereas `≥32k` models have ample context headroom for richer verbatim recall.
3. **Blind `openai_compat` Context Ceilings:** `resolve_actor_context_ceiling()` currently returns `(None, 0)` for all `openai_compat` endpoints even when `ProviderModelInfo.context_length` is known from probing, persisted `cached_models_json`, or the OpenRouter catalog—skipping overflow protection on smaller OpenAI-compatible servers and blocking context-aware recall budget scaling.

---

## 2. Workstream 1 — Verbatim Turn Indexing (`turn_verbatim`), Whisper Isolation & Backfill

### 2.1 Indexing Committed Turns (`source_type = "turn_verbatim"`)
- **Targets**: `backend/app/engine/clerk/pipeline.py`, `backend/app/db/vector_store.py`, `backend/app/db/schema.sql`, `backend/app/db/repos/turns.py`, `backend/app/db/repos/base.py`, `backend/app/services/zcc_campaign_io.py`.
- **Canonical Vector IDs & Scope**:
  - Skip synthetic `__arrival__` turns (`turn.actor_id == "__arrival__"`).
  - For normal/public/mixed turns: store under `entry_id = f"turn_{turn.id}"`, `source_type = "turn_verbatim"`, `character_id = None`, `anchor_turn_id = turn.id`.
    - Scrub private whispers using `sanitize_history_for_episodic_summary(turn.user_message, all_participants)` before embedding so private `@Character:` whisper text is never embedded into a shared vector row.
    - Embed a clean excerpt (`<= 1,500` chars combined sanitized user text + `raw_prose`) with title `f"Turn {turn.depth_index} ({speaker_label})"`.
  - For **100% private whisper-only turns** (`decomposed.public_text.strip() == ""` and a single targeted whisper character):
    - Store under `entry_id = f"turn_priv_{turn.id}"`, `source_type = "turn_verbatim"`, `character_id = target_char_id`, `anchor_turn_id = turn.id` (embedding the whisper-filtered user text + prose strictly scoped to `target_char_id`).
    - Co-present peers in the same room can NEVER retrieve or score `turn_priv_{turn_id}` entries.
    - (If a turn is whisper-only to multiple distinct characters with zero public text, create one scoped `f"turn_priv_{turn.id}_{cid}"` row per targeted character, or skip shared embedding.)
- **Dynamic Whisper-Safe Re-Hydration**:
  - Never inject raw `vector_entries.content` for `turn_verbatim` directly into NPC prompts. At recall time (Phase 2 / Zone 4), re-hydrate the exact turn from `branch_turns` and filter `user_message` through `filter_user_message_for_character(..., campaign_characters=full_whisper_roster)` for the target character.
- **Branch Deletion & `.zcc` Archive Lifecycle**:
  - `delete_last_turn` (`turns.py`) and campaign deletion (`base.py`) already delete `vector_entries WHERE anchor_turn_id IN (...)`, removing `turn_verbatim` rows automatically on branch delete/undo.
  - `.zcc` export (`zcc_campaign_io.py`): omit `source_type == "turn_verbatim"` rows from exported `vector_entries` to keep archives compact, and rebuild `turn_verbatim` rows cleanly on `.zcc` campaign import in batches using `embed_texts_with_fingerprint(..., is_query=False)`.

### 2.2 One-Shot Background Startup Backfill & Manual Reindex Backfill
- **Targets**: `backend/app/providers/seeder.py`, `backend/app/main.py`, `backend/app/db/vector_store.py`.
- Add `ensure_turn_verbatim_backfill(repo, ...)` guarded by `app_meta` key `turn_verbatim_backfilled_v1` (and test opt-out env var `CYBERCANTINA_DISABLE_AUTO_TURN_BACKFILL`):
  - In `main.py` `lifespan`, chain `ensure_turn_verbatim_backfill` **after** any `fastembed_migration_task` finishes so existing turns are embedded once directly into the final vector space.
  - Scan existing non-arrival `turn_nodes` across campaigns lacking a corresponding `turn_{id}` / `turn_priv_{id}%` row in `vector_entries`, prepare whisper-safe excerpts using campaign participants, and batch-embed via `embed_texts_with_fingerprint(..., is_query=False)` in chunks of 64 off the event loop before stamping `turn_verbatim_backfilled_v1 = "1"`.
- Also extend `VectorStore.reindex()` (`POST /api/admin/embeddings/reindex`) to backfill any missing `turn_verbatim` rows alongside re-embedding stale entries.

---

## 3. Workstream 2 — Active Zone 3 Exclusion, Overlap Deduplication, Source Balance & GM Talk

- **Targets**: `backend/app/db/vector_store.py`, `backend/app/engine/context/assembler.py`, `backend/app/engine/gm_talk.py`.
- **Active Zone 3 Exclusion (`exclude_turn_ids` / `exclude_turn_ids_by_char`)**:
  - Add optional `exclude_turn_ids: Iterable[str] | None = None` to `search_memories` and `exclude_turn_ids_by_char: Mapping[str, set[str]] | None = None` to `search_memories_for_characters`.
  - In `assembler.py` (`resolve_phase2_turn_context`), compute each present character's active Zone 3 working-window turn IDs (`get_character_working_window`) and pass them so `turn_verbatim` hits for turns already verbatim in Zone 3 are excluded from RAG recall (for `shared_scene_items`, exclude turns present in all active speakers' Zone 3 windows or the primary speaker's window).
- **Strict Epistemic Isolation for `turn_verbatim`**:
  - In `search_memories_for_characters`:
    - `turn_verbatim` rows with `character_id` set (`turn_priv_*`) are admitted **only** into `by_char[cid]` when `row["character_id"] == cid` (and never into `shared_scene_items`).
    - `turn_verbatim` rows with `character_id IS NULL` (`turn_*`) are admitted into `shared_scene_items` when `anchor_turn in all_present_turn_ids`, and into `by_char[cid]` strictly when `anchor_turn in char_witnessed_turns`.
- **Turn/Span Deduplication & Soft Non-Episodic Slot Protection**:
  - Add a shared selection/deduplication helper in `vector_store.py`:
    - When assembling `[:eff_limit]` for `shared_scene_items` or `by_char[cid]`, deduplicate overlapping `turn_verbatim` (`anchor_turn_id`), `event_{turn_id}` (`anchor_turn_id`), and `episodic_chunk` hits covering that `turn_id`'s depth span—retaining the highest-ranked hit so one exchange never consumes multiple `rag_top_k` slots.
    - Soft-cap combined episodic/turn hits (`episodic_chunk` + `turn_verbatim`) to `max(2, eff_limit - 1)` whenever eligible `lore` / `location_lore` / `container_lore` / `character_shard` candidates exist in the scored pool, guaranteeing at least 1 slot for world lore or personal character shards.
- **GM Talk Integration (`gm_talk.py`)**:
  - Surface `turn_verbatim` hits in GM Talk (`_gather_rag_context` / equivalent block), deduplicated against `episodic_chunk` hits, formatted as `- [Turn {depth} Recap] {title}: {excerpt}` with `GmSourceRef(kind="episodic", id=hit.id, label=hit.title or "Turn")`.

---

## 4. Workstream 3 — Dynamic Elevation Upgrade, `event_{turn_id}` Mapping & Context-Aware Recall Budgets

- **Targets**: `backend/app/engine/context/zone2_episodic.py`, `backend/app/engine/context/assembler.py`, `backend/app/engine/cognition/heuristics.py`, `backend/app/routers/campaign_routes/turn_streaming.py`, `backend/app/dependencies.py`.
- **Full Whisper Roster Fix (`elevate_compacted_episode_turns`)**:
  - Build the full campaign whisper roster from `character_name_map` + `present_characters` (matching `build_cognition_recent_turns_tail`) so private whispers directed to departed characters are always stripped.
- **`event_{turn_id}` & `turn_verbatim` Elevation / Re-Hydration**:
  - Map `event_{turn_id}` items (`item.id.startswith("event_")`) to their matching `TurnNodeRecord` in `branch_turns` (strictly enforcing `was_character_present_on_turn` for `target_character_id`) so atomic event hits elevate cleanly.
  - Re-hydrate `turn_verbatim` items (`source_type == "turn_verbatim"`, resolving `turn_id` from `turn_` / `turn_priv_` ID or metadata) from `branch_turns` with strict `was_character_present_on_turn` + `filter_user_message_for_character` isolation.
  - **Dual-Length Rendering (Prose vs. Cognition)**:
    - Support `elevated_turn_char_limit: int` in `elevate_compacted_episode_turns`:
      - For Phase 4 Actor Prose (`<32k` contexts): ~500 chars total snippet (~150 user / ~350 prose); for `≥32k` contexts: ~1,100 chars total snippet (~300 user / ~800 prose).
      - **Replace** the verbose chunk summary text with a concise header (`[Episode Turns X–Y · Turn N Recall] ...`) instead of appending onto a 320-token summary.
    - Keep Phase 3 Cognition items compact (~300 chars) by passing/packing compact `cognition` forms (`short_content` / 300-char cap) before `select_cognition_recalled_items` so the 8k Clerk Cognition budget (`450` tok) stays uncluttered.
- **Context-Aware `recall_budget_prose_tokens` Auto-Scaling & Rank-0 Share Cap**:
  - Add pure helper `resolve_effective_recall_prose_budget(configured_budget: int, *, has_user_override: bool, actor_context_ceiling: int | None) -> int`:
    - If `has_user_override` is `True` OR `configured_budget != 450`: return `configured_budget` untouched.
    - Else if `actor_context_ceiling is not None and actor_context_ceiling >= 65536`: return `1200`.
    - Else if `actor_context_ceiling is not None and actor_context_ceiling >= 32768`: return `900`.
    - Else: return `450`.
  - In `pack_recalled_items_to_budget(..., prefer_short_first=False)`:
    - When `len(prepared) > 1`, cap Rank 0's token footprint to at most `max(120, int(token_budget * 0.55))` (trimming Rank 0's `full` content cleanly at word boundary if it exceeds the share cap) so Rank 0 never starves Ranks 1–4 on local `450`-token budgets.

---

## 5. Workstream 4 — Probed & Persisted `openai_compat` Context Ceilings

- **Targets**: `backend/app/engine/context/lore_scope.py`, `backend/app/routers/campaign_routes/turn_streaming.py`, `backend/app/dependencies.py`.
- Update `resolve_actor_context_ceiling(actor_profile: ModelProfile, *, provider_store: ProviderStore | None = None) -> tuple[int | None, int]`:
  - For `openai_compat`, `openrouter`, `aihorde`, `nanogpt`, or `ollama` using `openai_compat` protocol:
    1. If `endpoint.type == "openrouter"`, look up `model` in `openrouter_catalog_service.get_cached_models_sync()`.
    2. Otherwise/fallback, look up `probe_service.get_cached_model_context_length(endpoint.provider_id, actor_profile.model)`.
    3. If not in the short-TTL live probe cache, fall back to persisted `ProviderRecord.cached_models` via `provider_store` (defaulting cleanly via `get_repo().providers` or injected `provider_store` in `turn_streaming.py`).
    4. If a positive `context_length` is found: return `(int(context_length), int(getattr(actor_profile, "max_tokens", 0) or 0))`.
    5. If `context_length` is unknown (`None`): return `(None, 0)` (NEVER clamping cloud endpoints to Ollama's `12288` default `context_size`).
- Defer any tight `zone2_max_tokens` soft cap until Tier 2 Act/Chapter rollups exist so large-context cloud models retain chronological Zone 2 history and KV-cache prefix stability.

---

## 6. Codex Sync & Verification Scope

- **Codex Mechanics**: Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and export `backend/app/reference/game_mechanics_catalog.json` (`npm --prefix frontend run mechanics:export`) to document `turn_verbatim` indexing, `event_{turn_id}` elevation, `32k`/`64k` auto-scaled recall prose budgets + Rank-0 share cap, and probed `openai_compat` context ceilings.
- **Required Checks**:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests` (offline-safe, zero network downloads)
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run mechanics:check && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
