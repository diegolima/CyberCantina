---
feature: verbatim-turn-recall-and-ceilings
target_version: 0.57.0
document_type: review
status: completed
last_updated: 2026-11-29
---

# Pre-Implementation Architectural Review — Phase B: Verbatim Turn Recall, Elevation Budgets & OpenAI-Compat Context Ceilings

## Architectural Traps & Mitigations

### 1. Whisper & Epistemic Privacy Leaks in `turn_verbatim` and Dynamic Elevation
- **Trap:** Storing raw `user_message + raw_prose` in `vector_entries` leaks `@Character:` directed whispers to co-present peers whenever `search_memories_for_characters` checks `anchor_turn in char_witnessed_turns`. Additionally, `elevate_compacted_episode_turns` (`zone2_episodic.py:550-554`) currently passes `present_characters` instead of the full campaign roster to `filter_user_message_for_character`, failing to strip whispers targeting characters who left the room on later turns.
- **Mitigation:**
  - Strip private whispers via `sanitize_history_for_episodic_summary` before indexing public `turn_{turn.id}` rows (`character_id = None`).
  - Scope 100% private whisper-only turns (`public_text == ""`) under `turn_priv_{turn.id}` with `character_id = target_char_id`, and ensure `search_memories_for_characters` routes `character_id`-scoped `turn_verbatim` rows exclusively to that character (never via `anchor_turn in char_witnessed_turns` or `shared_scene_items`).
  - Never inject raw `vector_entries.content` for `turn_verbatim` into character prompts; re-hydrate dynamically from `branch_turns` using the full campaign whisper roster synthesized from `character_name_map` + `present_characters`.

### 2. Zone 3 Self-Duplication & `rag_top_k` Crowding
- **Trap:** Indexing every committed turn immediately means the newest 12 turns—which are already rendered verbatim in Zone 3 Working Memory—would routinely outscore older memories and consume `rag_top_k = 4` slots. Worse, `episodic_chunk`, `event_{turn_id}`, and `turn_verbatim` for the same turn could occupy 3 of the 4 slots simultaneously, crowding out world lore and character shards.
- **Mitigation:**
  - Pass `exclude_turn_ids` / `exclude_turn_ids_by_char` (built from each character's active Zone 3 working window) into `VectorStore.search_memories*` so turns currently in Zone 3 are excluded from `turn_verbatim` hits.
  - Deduplicate overlapping `turn_verbatim`, `event_{turn_id}`, and `episodic_chunk` hits by `turn_id` and chunk depth span before slicing `[:eff_limit]`.
  - Soft-cap combined episodic/turn hits to `max(2, eff_limit - 1)` whenever eligible `lore`, `location_lore`, `container_lore`, or `character_shard` hits exist.

### 3. Rank-0 Budget Starvation & Phase 3 Cognition Bloat
- **Trap:** `pack_recalled_items_to_budget(..., prefer_short_first=False)` unconditionally admits Rank 0 in `full` form. Appending a 1,200-char verbatim snippet onto a 200-token chunk summary produces a ~550-token Rank-0 item that exceeds the default `recall_budget_prose_tokens = 450` alone, evicting all lore and character shards for local `12k` users. Meanwhile, running verbose elevation before Phase 3 Cognition risks bloating the `8k` Clerk prompt.
- **Mitigation:**
  - Replace the chunk summary body when elevating (`[Episode Turns X–Y · Turn N Recall] ...`) rather than appending onto it.
  - Enforce a `<= 55%` Rank-0 token share cap inside `pack_recalled_items_to_budget` when multiple items exist so Ranks 1–4 always retain room.
  - Keep Phase 3 Cognition items compact (~300 chars) while scaling Phase 4 Actor Prose elevation (`~500` chars `<32k`, `~1,100` chars `≥32k`) and auto-scaling `recall_budget_prose_tokens` (`450` -> `900` at `>=32k`, `1200` at `>=64k`) only when neither user override nor custom admin budget is set.

### 4. Startup Ordering (`fastembed` Migration -> `turn_verbatim` Backfill)
- **Trap:** Running `turn_verbatim` backfill concurrently with `ensure_fastembed_default_and_migrate` (`v0.56.0`) would embed historical turns under `local_hash` right before swapping the DB to `fastembed`, or run twice.
- **Mitigation:**
  - Chain `ensure_turn_verbatim_backfill` **after** `await fastembed_migration_task` inside a non-blocking startup wrapper (or wait for `fastembed_migration_task` inside the backfill coroutine), guarded by `app_meta` key `turn_verbatim_backfilled_v1` and `CYBERCANTINA_DISABLE_AUTO_TURN_BACKFILL` in `tests/conftest.py`.
  - Also backfill missing `turn_verbatim` rows during manual `VectorStore.reindex()`.

### 5. `openai_compat` Context Ceilings: Unknown Lengths & Persisted Cache
- **Trap:** `AppSettings.enforce_byop_coupling` backfills `actor_profile.context_size = 12288` even on `openai_compat` profiles. Falling back to `actor_profile.context_size` when `/v1/models` omits `context_length` (e.g., direct OpenAI API) would wrongly clamp 128k cloud models to 12k! Also, `probe_service._cache` has a 10-second TTL, so after a server restart `get_cached_model_context_length` returns `None` until the first probe tick unless persisted `ProviderRecord.cached_models` is checked. Finally, existing unit tests (`test_openai_compat_provider.py`, `test_nanogpt_provider.py`) assert `resolve_actor_context_ceiling(profile) == (None, 0)` when no probed/persisted `context_length` is present.
- **Mitigation:**
  - Check OpenRouter catalog -> live `probe_service` cache -> persisted `ProviderRecord.cached_models` -> return `(None, 0)` when `context_length` is unknown (never falling back to `actor_profile.context_size` for `openai_compat`).
  - Defer any tight `zone2_max_tokens` cap until Tier 2 Act/Chapter rollups exist to avoid dropping chronological Zone 2 history or thrashing KV caches.

### 6. `.zcc` Archive Size & Re-Embedding on Import
- **Mitigation:** Omit `turn_verbatim` rows during `.zcc` campaign export so archive sizes stay lean, and rebuild `turn_verbatim` embeddings cleanly in one batch on `.zcc` import (`zcc_campaign_io.py`).

### 7. Layer Boundaries (`tach.toml`) & Architecture Docs
- **Mitigation:** Keep pure ceiling/budget logic in `engine/context/lore_scope.py` and `engine/context/zone2_episodic.py`, turn indexing helpers in `db/repos/turns.py` / `engine/clerk/pipeline.py`, and re-run `tach check`, `ruff check`, `arch:check`, and `scripts/generate_arch_docs.py --check`.
