---
feature: audit-long-horizon-memory
target_version: 0.57.3
document_type: frd
status: completed
last_updated: 2026-11-29
---

# Feature Requirements Document — Batch 3: Long-Horizon Memory, CARE Drift & Objective Stability (`CC-09`, `CC-12`, `CC-13`, `CC-14`, `CC-15`, `CC-16`, `CC-17`, `CC-18`)

## 1. Overview & Scope

This package resolves Batch 3 audit findings targeting multi-session / long-horizon memory retention, CARE bond & worldview stability, objective anti-thrashing, parallel major-event disruption propagation, and off-screen physical stance recovery:

1. **`CC-09` — Salience-Aware Zone 2 LOD Eviction:**
   - Update `render_zone2_lod_episodic_summary` (`backend/app/engine/context/zone2_episodic.py`) so tight token budgets demote/drop low-salience old chunks before high-salience (`salience_score >= 8`) chunks and protect the newest 2 chunks until last, while keeping surviving chunks ordered chronologically.

2. **`CC-12` — Score-Sorted + Personal-Shard-Protected Zone 4 Recall Merge:**
   - Add `merge_zone4_recalled_items` (`backend/app/engine/context/zone2_episodic.py`, re-exported via `phase2_context.py`) and wire it into `turn_streaming.py` (replacing naive `shared + personal` concatenation) so higher-scoring `character_shard` memories can claim Rank 0 (full-form priority) while reserving personal shard quota against shared-lore starvation.

3. **`CC-13` — Include Turn 0 in Episodic Chunk Coverage:**
   - Change `max_summarized_depth = max((c.end_turn_depth for c in existing_chunks), default=0)` in `backend/app/engine/clerk/pipeline.py` to `default=-1` so the opening scene turn (`depth_index == 0`) is included in the first episodic chunk once it exits working memory.

4. **`CC-14` — Continuous Bond Relaxation + Target-Scoped & Gradual Anchor Consolidation:**
   - Remove the `if dt > 1440:` step-cliff in `project_care_to_minute` (`backend/app/engine/affective/dynamics.py`), applying continuous 14-day exponential bond relaxation (`phi_bond = exp(-LAMBDA_BOND_CONSOLIDATION * dt)`) for all `dt > 0` to restore strict semigroup invariance.
   - Scope strong anchor consolidation (`0.40 * consolidated + 0.60 * current`) in `resolve_post_turn_care_state` (`backend/app/engine/affective/post_turn.py`) per target referenced by a `bonding`/`betrayal`/`vow` memory (instead of character-wide across all targets updated on the turn).
   - Add gentle per-turn anchor consolidation (`0.90 * consolidated + 0.10 * current`) whenever a gradual relational turn produces real warmth/trust movement (`abs(u_w) > 1e-4 or abs(u_t) > 1e-4`), so sustained friendships/estrangements survive multi-day time skips without snapping back to Turn-0 stranger priors.

5. **`CC-15` — Inertia-Scaled, Weber-Fechner Damped, Tethered & Corroborated Worldview Shifts:**
   - Scale `_apply_worldview_memory_shifts` (`backend/app/engine/affective/post_turn.py`) by `(1 - temperament.relational_inertia)`, apply Weber-Fechner boundary damping (`_weber_fechner_step`), clamp each axis within `±0.65` of `initial_worldview`, and gate `bonding` worldview shifts on corroboration (or explicit rescue/sacrifice/oath cues).

6. **`CC-16` — Objective Anti-Thrashing & Parallel Major-Event Disruption Propagation:**
   - Guard `resolve_post_turn_arc_objective` (`backend/app/engine/clerk/pipeline.py`) so `refine` without disruption requires shared lexical content tokens with the previous objective (else coerced to `keep`), and `abandon` requires disruption, age `>= 3` turns, or `strong_neg` / failure roll (else coerced to `keep`).
   - In parallel Phase 5 dispatch (`pipeline.py`), propagate `world_delta.major_event` `disruption_note` to non-fast-pathed scene characters with an active `arc_objective` (as well as fast-pathed characters).

7. **`CC-17` — Off-Screen NPC Physical Stance Idle Elapsed Time:**
   - Pass per-character `char_idle_elapsed = max(turn_elapsed, new_campaign_elapsed - prior_care.state_elapsed_minutes)` to `resolve_post_turn_physical_state` in both the narrator non-static branch and the standard scene character loop (`backend/app/engine/clerk/pipeline.py`), allowing stale transient stances (`prone`, `grappling`, etc.) on returning off-screen NPCs to recover naturally.

8. **`CC-18` — Batched Ephemeral Compaction, Permanent Shard Cap & `emotional_weight` RAG Scoring:**
   - Batch ephemeral shard compaction (`pipeline.py`) until `len(aged_shards) >= 3` or max age `>= lifespan_limit + 20`.
   - Enforce an active `origin == "compacted"` shard cap (`> 20`), re-consolidating the oldest batch down to ~15 active compacted shards.
   - Add nullable `emotional_weight REAL NULL` to `vector_entries` (`schema.sql` + idempotent migration in `schema_init.py`), persist `shard.emotional_weight` across all `character_shard` upsert sites, and apply a subtle `character_shard` salience boost/tie-break (`<= +0.06`) in hybrid RAG scoring (`vector_store.py`).

9. **In-App Codex Mechanics Sync:**
   - Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and re-export `backend/app/reference/game_mechanics_catalog.json`.

---

## 2. Out of Scope / Deferred

- Batch 4 (`CC-20`: token safety ceilings, `idx_vector_entries_campaign_source` index, SSE payload deduplication/delta streaming) is deferred to the next sequential worktree.
