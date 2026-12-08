---
feature: audit-phase1-hygiene-and-triage
target_version: 0.100.0
epic: engineering-hardening-and-guardrails
github_issue: 15
document_type: plan
status: completed
last_updated: 2026-12-08
---

# Implementation Plan
## Phase 1: Hygiene, Clean-Cap Budgets, Ceiling Splits & Audit Bug Triage

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#15](https://github.com/diegolima/CyberCantina/issues/15)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/audit-phase1-hygiene-and-triage` (`feat/audit-phase1-hygiene-and-triage`)
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Pre-approved via `/grill-me` interview

---

## Stage 1: Budget Clean-Caps Mode, Ratchet & Ceiling Decompression (`F4`)
- [x] Add `--check-clean-caps` mode to `scripts/check_code_budgets.py` (and unit tests) + update `.github/workflows/ci.yml` to run `--check-clean-caps`.
- [x] Split `frontend/src/styles/13b-spatial-consistency-and-routines.css` (`1,197/1,200`) -> extract Appointments styles into `frontend/src/styles/13d-appointments.css` and import in `frontend/src/styles.css`.
- [x] Split `backend/app/services/zcc/ingest_worlds.py::_insert_world_lore_props_and_edges` (`150/150`) -> extract `_insert_world_edges`.
- [x] Split `backend/app/db/repos/worlds/save_from_campaign_preview.py` (`761/800`; `148`/`146` LOC fns) -> extract materialization helpers into `save_from_campaign_materialize.py` with compatibility re-exports.
- [x] Split `backend/app/engine/parties/lifecycle.py` (`787/800`) -> extract intent/excuse/escort signal helpers into `backend/app/engine/parties/intent_signals.py` with compatibility re-exports.
- [x] Split `frontend/src/utils/mapPresence.ts` (`779/800`) -> extract full-map & minimap projection/badge helpers into `frontend/src/utils/mapPresenceProjection.ts` with compatibility re-exports.
- [x] Run `scripts/check_code_budgets.py --ratchet`.

---

## Stage 2: Targeted Audit Bug Fixes (`F8 #1–#8` + `F6` Escape-vs-Back)
- [x] `F8 #1`: Update `turn_delete_routes.py` (ownership pre-lock + facade `_resolve_facade_attr` gate) and `subtree_delete.py` (re-read `active_leaf_turn_id` inside `BEGIN IMMEDIATE`) + regression tests.
- [x] `F8 #2` & `#8`: Add `DuplicatePersonaItemError` (`409 Conflict`) for same-bucket duplicate add in `persona_items.py` (keeping cross-bucket allowed); convert `persona_routes.py` to `async def` with ownership pre-lock, facade gate, and curated errors + regression tests.
- [x] `F8 #3`: Re-enable Mode 2 multi-day fast-forward with pending appointments in `routine_advancement.py` bounded by `min(eff_end_dt, appt_scheduled_dt - max_travel_minutes - 1 day)` preserving `days_of_week` 7-day multiples + regression tests.
- [x] `F8 #4`: Reconcile appointments on `paused_on_scene` early-return branches in `advancement.py` + regression tests.
- [x] `F8 #5`: Move bare atmospheric words out of `_EXPLICIT_TEMPORAL_TOKENS` back under `_COMMIT_HINTS` in `appointment_extractor.py` + regression tests.
- [x] `F8 #6`: Pass `strict=False` in `history_clock_filter.py:30`; add `backend/app/db/vector_backfill.py` + wire `backfill_missing_location_major_event_vectors` into `VectorStore.reembed_stale_entries` & `seeder.py` startup backfill (`location_major_event_vector_backfill_v1`) without growing `vector_store.py` + regression tests.
- [x] `F8 #7`: Preserve `arrived_at` on `label`/`grace_minutes` edits in `AppointmentsSection.tsx`, add collapsible per-row advanced options (`grace_minutes` `15–180`, `24h linger` toggle while keeping `0m` default) + Vitest tests.
- [x] `F6` Quick Win: Route `useModalDialog` `onClose` in `useWorldInspectorState.ts` to `handleReturnToCodex` when `activeTab === "map" && Boolean(mapReturnContext)` + Vitest tests.

---

## Stage 3: Verification & Planned Wiki Updates
- [x] Re-run `scripts/check_code_budgets.py --ratchet`, `--check-clean-caps`, and `--strict-ratchet`.
- [x] Regenerate & verify `scripts/generate_arch_docs.py --check`.
- [x] Run full backend & frontend verification suites.
- [x] **Planned `../cybercantina-wiki` updates (apply at merge time):**
  - `Live-Inspector-Map-and-Timeline.md`: Document the collapsible per-row advanced options on Appointments (`Grace period (min)` and `24h linger` toggle alongside keeping `0m` when start equals end) and clarify that editing an appointment's activity label no longer clears its arrived state.
  - `Playing-Directing-and-Mechanics.md`: Note that adding a duplicate item name inside the same Persona Inventory/Equipped bucket returns a conflict error (while keeping an identically named spare copy in the other bucket remains supported), and confirm Escape returns to Codex when jumping from Codex to the Map tab.
  - `Developer-Guide-and-Roadmap.md`: Document `scripts/check_code_budgets.py --check-clean-caps` in the CI section.
