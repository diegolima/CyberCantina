---
feature: audit-long-horizon-memory
target_version: 0.57.3
document_type: review
status: completed
last_updated: 2026-11-29
---

# Architecture & Engineering Review — Batch 3 (`CC-09`, `CC-12`–`CC-18`)

## 1. Design Decisions & Mathematical Invariants

### Semigroup-Invariant Bond Relaxation (`CC-14`)
- Previously, `project_care_to_minute` checked `if dt > 1440:` before relaxing `warmth` and `trust` toward `consolidated_warmth` and `consolidated_trust`. Splitting a 2000-minute jump into two 1000-minute steps bypassed bond relaxation entirely while a single 2000-minute jump partially relaxed.
- Removing the 24-hour cliff and computing `phi_bond = math.exp(-LAMBDA_BOND_CONSOLIDATION * dt)` for all `dt > 0` restores exact semigroup invariance (`e^(-λ dt1) * e^(-λ dt2) = e^(-λ (dt1 + dt2))`) with negligible single-turn drift (~0.03% per 10 minutes).
- Combining target-scoped strong consolidation (60% blend on `bonding`/`betrayal`/`vow` mentioning a target) with gentle 10% per-turn consolidation on nonzero Gottman steps ensures both dramatic milestones and 25+ turn gradual relationships persist across multi-week skips without cross-target bleed.

### Tethered, Inertia-Scaled Worldview Drift (`CC-15`)
- Unscaled flat worldview additions allowed a few repeated memories to invert even a `paranoiac` or `confidant` archetype from `-1.0` to `+1.0`.
- Scaling deltas by `(1 - temperament.relational_inertia)`, damping near `±1.0` via Weber-Fechner (`_weber_fechner_step`), clamping to `initial_worldview ± 0.65`, and requiring corroboration on `bonding` shifts keeps trauma/revelations impactful without erasing a character's foundational nature.

### Salience-Aware LOD Eviction & Recall Merging (`CC-09`, `CC-12`)
- Zone 2 Pass 2 previously dropped `ordered` chunks strictly oldest-first, discarding an iconic turn-1 betrayal chunk while preserving routine corridor banter. Sorting eviction candidates by `(is_protected_recent, is_high_salience, salience_score, end_turn_depth)` protects pivotal (`>= 8`) and recent history while preserving chronological narrative order on render.
- Zone 4 previously appended `per_character_recalled_items` after `shared_scene_items`, starving `character_shard` memories of Rank 0 full-form budget whenever shared lore scored lower. `merge_zone4_recalled_items` mirrors cognition's personal-shard protection + descending score order.

### Schema Evolution & RAG Backward Compatibility (`CC-18`)
- `vector_entries.emotional_weight REAL NULL` is nullable so legacy rows (World/Location/Container lore, episodic chunks, turn verbatim, or un-reindexed shards) behave identically (`emotional_boost = 0.0`) unless explicitly weighted.
- Existing databases upgrade cleanly via idempotent `ALTER TABLE vector_entries ADD COLUMN emotional_weight REAL NULL` in `schema_init.py`.
- In `_rank_candidate_rows_hybrid`, the salience bonus applies strictly to `source_type == "character_shard"` with `emotional_weight > 0.5` (capped at `+0.06`), breaking ties in favor of high-impact memories without overriding clear semantic/RRF superiority.

### Objective Stability & Parallel `major_event` Race (`CC-16`, `CC-17`)
- Requiring `refine` without disruption to share content tokens with the prior objective stops LLMs from quietly replacing objectives mid-scene; requiring disruption, age `>= 3`, or negative failure signals for `abandon` prevents single-turn mood whiplash.
- In parallel Phase 5 dispatch, `world_delta` runs concurrently with all character agents; checking `world_delta.major_event` afterwards must re-run not just fast-pathed characters, but also full-path scene characters carrying an active `arc_objective`.
- Computing `char_idle_elapsed` from each NPC's last `state_elapsed_minutes` fixes stale transient physical stances (`prone`, `grappling`, etc.) for NPCs rejoining after off-screen campaign time.
