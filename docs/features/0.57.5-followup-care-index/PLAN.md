---
feature: followup-care-index
target_version: 0.57.5
document_type: plan
status: completed
last_updated: 2026-11-29
---

# Implementation Plan — Follow-Up Batch A (`CC-F1`, `CC-F2`, `CC-F3` Part 1)

## Step 1: Worktree & Feature Package
- [x] Create isolated worktree `.worktrees/followup-care-index` on branch `fix/followup-care-index`
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md` under `docs/features/TBD-followup-care-index/`

## Step 2: `CC-F1` — Monotonic Gottman Stranger Thaw & Proud Rival Warmth Resistance
- [x] Update `_gottman_influence` (`GOTTMAN_STRANGER_THAW_SLOPE_FRAC = 0.14`, monotonic `max(base, s_pos * 0.14 * u)`) and move `proud_rival` `0.45 *` warmth resistance post-influence in `backend/app/engine/affective/dynamics.py`
- [x] Update `test_paranoiac_stranger_thaws_slowly_while_grievance_reengages_dead_zone` in `backend/tests/test_affective_engine_math.py`

## Step 3: `CC-F2` — Strict Reconciliation Corroboration & Post-Corroboration Worldview Order
- [x] Add `roll_check_role: CheckRole | None = None` to `MechanicalTurnSignals` (`backend/app/engine/affective/models.py`) and pass `char_roll.check_role if char_roll else None` in `backend/app/engine/clerk/pipeline.py`
- [x] Replace `_SEVERE_RECONCILIATION_NOTE_KEYWORDS` with strict word-bounded `_SEVERE_RECONCILIATION_NOTE_RE`, add `_has_player_favorable_roll_success`, require objective/target-scoped costly evidence in `_corroborate_relational_event_severity`, and reorder `resolve_post_turn_care_state` so `_corroborate_relational_event_severity` precedes `turn_bonding_corroborated` & `_apply_worldview_memory_shifts` (`backend/app/engine/affective/post_turn.py`)
- [x] Sync `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`care-dyadic-bonds`) and export `backend/app/reference/game_mechanics_catalog.json`

## Step 4: `CC-F3` Part 1 — `idx_vector_entries_source_char` Index
- [x] Add `CREATE INDEX IF NOT EXISTS idx_vector_entries_source_char ON vector_entries(source_type, character_id);` in `backend/app/db/schema.sql` and `backend/app/db/repos/schema_init.py`

## Step 5: Tests, Architecture Docs & Full Verification
- [x] Add regression tests in `backend/tests/test_followup_batchA_care_index.py`
- [x] Regenerate & verify architecture docs (`scripts/generate_arch_docs.py` & `--check`)
- [x] Run full backend (`ruff`, `tach`, `pytest`) and frontend (`arch:check`, `css:audit`, `mechanics:check`, `build`, `test`) suites

## Planned Sibling Wiki Updates (Apply at Merge Time)
- Update `../cybercantina-wiki/Architecture-Affective-Engine.md` (or CARE mechanics guide): note strictly monotonic `GOTTMAN_STRANGER_THAW_SLOPE_FRAC = 0.14` stranger thaw, post-influence `proud_rival` warmth resistance, non-circular reconciliation corroboration (`items_obtained`, strict word-bounded restitution/sacrifice phrasing, player-favorable `active_attempt`/`scene_hazard` rolls, target-scoped costly `vow` memories), and post-corroboration Layer 1 worldview order.
- Update `../cybercantina-wiki/Architecture-Context-Memory-and-State.md`: document `idx_vector_entries_source_char ON vector_entries(source_type, character_id)` for `MULTI-INDEX OR` per-character memory queries.
