---
feature: audit-long-horizon-memory
target_version: 0.57.3
document_type: plan
status: completed
last_updated: 2026-11-29
---

# Implementation Plan — Batch 3 (`CC-09`, `CC-12`, `CC-13`, `CC-14`, `CC-15`, `CC-16`, `CC-17`, `CC-18`)

## Step 1: Worktree & Feature Package
- [x] Create isolated worktree `.worktrees/audit-long-horizon-memory` on branch `fix/audit-long-horizon-memory`
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md` under `docs/features/TBD-audit-long-horizon-memory/`

## Step 2: `CC-09` & `CC-12` — Zone 2 LOD Eviction & Zone 4 Recall Merge
- [x] Update `render_zone2_lod_episodic_summary` in `backend/app/engine/context/zone2_episodic.py` to demote/drop lowest-salience oldest chunks first while protecting `salience_score >= 8` and newest 2 chunks until last, preserving chronological rendering
- [x] Add `merge_zone4_recalled_items` in `backend/app/engine/context/zone2_episodic.py` (re-exported via `phase2_context.py`) and wire it into `backend/app/routers/campaign_routes/turn_streaming.py` for score-sorted, personal-shard-protected Zone 4 recall

## Step 3: `CC-13` — Turn 0 Episodic Chunk Coverage
- [x] Change `max_summarized_depth` fallback default from `0` to `-1` in `backend/app/engine/clerk/pipeline.py`

## Step 4: `CC-14` & `CC-15` — CARE Bond Consolidation & Worldview Stability
- [x] Remove `if dt > 1440:` gate in `project_care_to_minute` (`backend/app/engine/affective/dynamics.py`) for continuous semigroup bond relaxation across all `dt > 0`
- [x] Scope `consolidate_anchor` per memory-referenced target and add ~10% gradual consolidation on nonzero Gottman turns in `resolve_post_turn_care_state` (`backend/app/engine/affective/post_turn.py`)
- [x] Scale `_apply_worldview_memory_shifts` by `(1 - relational_inertia)`, apply Weber-Fechner boundary damping, enforce `±0.65` tether from `initial_worldview`, and require corroboration for `bonding` worldview shifts

## Step 5: `CC-16` & `CC-17` — Objective Stability, Parallel `major_event` & Off-Screen Idle Stance
- [x] Enforce content-token overlap on non-disrupted `refine` and disruption/age/failure gate on `abandon` in `resolve_post_turn_arc_objective` (`backend/app/engine/clerk/pipeline.py`)
- [x] Propagate `world_delta.major_event` `disruption_note` to non-fast-pathed scene characters with active `arc_objective` in parallel Phase 5 dispatch
- [x] Pass per-character `char_idle_elapsed` into `resolve_post_turn_physical_state` across narrator and standard scene loops (`backend/app/engine/clerk/pipeline.py`)

## Step 6: `CC-18` — Batched Ephemeral Compaction, Permanent Shard Cap & `emotional_weight` RAG
- [x] Batch ephemeral compaction in `pipeline.py` (`>= 3` aged shards or age `>= lifespan_limit + 20`) and cap active `compacted` shards (`> 20` -> re-consolidate oldest batch)
- [x] Add `emotional_weight REAL NULL` to `vector_entries` in `backend/app/db/schema.sql` and idempotent migration in `backend/app/db/repos/schema_init.py`
- [x] Persist `emotional_weight` across `VectorStore.upsert_entry` / `aupsert_entry` and all `character_shard` callers (`characters.py`, `character_versions.py`), and apply subtle `<= +0.06` salience boost/tie-break in `vector_store.py`

## Step 7: In-App Mechanics Sync, Architecture Docs, Tests & Full Verification
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and export `backend/app/reference/game_mechanics_catalog.json`
- [x] Add regression tests in `backend/tests/test_audit_batch3_long_horizon.py` covering `CC-09`, `CC-12`, `CC-13`, `CC-14`, `CC-15`, `CC-16`, `CC-17`, `CC-18`
- [x] Regenerate & verify architecture docs (`scripts/generate_arch_docs.py` & `--check`)
- [x] Run backend (`ruff`, `tach`, `pytest`) and frontend (`arch:check`, `css:audit`, `mechanics:check`, `build`, `test`) verification suites

## Planned Sibling Wiki Updates (Apply at Merge Time)
- Update `../cybercantina-wiki/Architecture-CARE-Affective-Engine.md` (continuous 14-day bond relaxation without 24h cliff, target-scoped + gradual anchor consolidation, inertia-scaled/tethered/corroborated worldview shifts).
- Update `../cybercantina-wiki/Playing-Directing-and-Mechanics.md` (Turn 0 episodic chunk coverage, salience-aware Zone 2 eviction, batched ephemeral + permanent compacted-shard cap, `emotional_weight` RAG boost, objective refine/abandon stability, off-screen stance recovery).
- Update `../cybercantina-wiki/Architecture-Turn-Pipeline.md` (Zone 4 personal-shard-protected recall merge and parallel Phase 5 Major Event disruption propagation).
