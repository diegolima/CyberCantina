---
feature: audit-phase1-hygiene-and-triage
target_version: 0.100.0
epic: engineering-hardening-and-guardrails
github_issue: 15
document_type: frd
status: completed
last_updated: 2026-12-08
---

# Feature Requirements Document (FRD)
## Phase 1: Hygiene, Clean-Cap Budgets, Ceiling Splits & Audit Bug Triage

**Status:** Completed (`0.100.0`)  
**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#15](https://github.com/diegolima/CyberCantina/issues/15)

---

## 1. Problem Statement

The `v0.96.0` engineering audit identified immediate structural hygiene gaps and 9 targeted latent defects across CyberCantina's backend and frontend:
1. `scripts/code_budget_baseline.json` carries 35 stale/shrunk entries while several active modules sit 0–40 lines from hard CI caps (`13b-spatial-consistency-and-routines.css` at `1,197/1,200`, `ingest_worlds.py::_insert_world_lore_props_and_edges` at `150/150`, `save_from_campaign_preview.py` at `761/800` with `148`/`146` LOC helpers, `parties/lifecycle.py` at `787/800`, and `mapPresence.ts` at `779/800`).
2. Eight verified latent bugs (`F8 #1–#8`) plus one Escape-vs-Back modal inconsistency (`F6`) create security/concurrency regressions, step-cap exhaustions on long `/wait` turns, unnecessary Clerk LLM triggers, missing search vectors for legacy location major events, and UI data-loss/usability quirks.

---

## 2. Requirements & Acceptance Criteria

### A. Code-Budget `--check-clean-caps`, Ratchet & Ceiling Decompression (`F4`)
- Add `--check-clean-caps` to `scripts/check_code_budgets.py`: validates `--check` regressions AND fails if any baseline entry is deleted or now within global caps (`<=800` code, `<=1200` CSS, `<=150` Python function), while allowing minor line reductions in still-over-cap files without triggering rebase conflicts across parallel worktrees.
- Switch `.github/workflows/ci.yml` from `--check` to `--check-clean-caps`.
- Decompress the 5 tight-ceiling files while preserving all re-exports, facade seams, `tach check`, `arch:check`, and `css:audit`:
  - `frontend/src/styles/13b-spatial-consistency-and-routines.css` -> extract Appointments CSS into `frontend/src/styles/13d-appointments.css` (imported in `frontend/src/styles.css`).
  - `backend/app/services/zcc/ingest_worlds.py` -> extract `_insert_world_edges` helper from `_insert_world_lore_props_and_edges`.
  - `backend/app/db/repos/worlds/save_from_campaign_preview.py` -> extract pure materialization helpers into `save_from_campaign_materialize.py` and keep all functions `<=120` LOC (with compatibility re-exports).
  - `backend/app/engine/parties/lifecycle.py` -> extract travel intent / excuse / escort signal helpers into `backend/app/engine/parties/intent_signals.py` (with compatibility re-exports).
  - `frontend/src/utils/mapPresence.ts` -> extract full-map & minimap badge projection helpers into `frontend/src/utils/mapPresenceProjection.ts` (with compatibility re-exports).
- Run `scripts/check_code_budgets.py --ratchet` so both `--check-clean-caps` and `--strict-ratchet` pass cleanly.

### B. Targeted Bug Triage (`F8 #1–#8` + `F6` Escape-vs-Back)
1. **Subtree Delete Lock/Transaction Hygiene (`F8 #1`):** Verify campaign ownership before acquiring `campaign_turn_gate.lock_for(campaign_id)` in `turn_delete_routes.py`, resolve gate via `_resolve_facade_attr`, and re-read `active_leaf_turn_id` inside `BEGIN IMMEDIATE` in `subtree_delete.py`.
2. **Persona Routes Lock, Error Sanitization & Duplicate-Add 409 (`F8 #2`, `F8 #8`):** Convert `mutate_campaign_persona_item` in `persona_routes.py` to `async def` with ownership-before-lock, facade-resolved `campaign_turn_gate`, `asyncio.to_thread`, and curated static error strings. Raise `DuplicatePersonaItemError` (`409 Conflict`) on same-bucket duplicate `add` in `persona_items.py` while keeping cross-bucket duplicates (`equipped` vs `inventory`) allowed; display the error cleanly in `CampaignPersonaInventoryTab`.
3. **Long `/wait` + Routine + Distant Appointment Fast-Forward (`F8 #3`):** Allow Mode 2 multi-day fast-forward in `routine_advancement.py` when pending appointments exist (provided `not in_transit`, `active_appointment_id is None`, and `appointments[0].arrived_at is None`), clamping the fast-forward ceiling to `min(eff_end_dt, appt_scheduled_dt - max_travel_minutes - 1 day)` and preserving `days_of_week` 7-day cadence multiples.
4. **Manual-Route `paused_on_scene` Appointment Reconciliation (`F8 #4`):** Reconcile appointments on both `paused_on_scene` early-return branches in `advancement.py` when `plan.appointments and new_world_timestamp`.
5. **Appointment Extractor Pre-Filter Gating (`F8 #5`):** Keep explicit clocks/offsets/weekdays unconditional in `should_run_appointment_extractor()`, and move bare atmospheric words (`dawn`, `dusk`, `midnight`, `noon`, `tonight`, `tomorrow`, `this evening`, `next morning`) back under the `_COMMIT_HINTS` gate.
6. **Legacy Location Major Event Vector Backfill & Clock Filter `strict=False` (`F8 #6`):**
   - Pass `strict=False` in `history_clock_filter.py:30`.
   - Create `backend/app/db/vector_backfill.py` with `collect_missing_location_major_event_lore_rows` + async `backfill_missing_location_major_event_vectors` wired into `VectorStore.reembed_stale_entries` and `seeder.py` startup backfill (using meta key `location_major_event_vector_backfill_v1`) without growing `vector_store.py`.
7. **Appointments UI (`F8 #7`):** Preserve `arrived_at` in `AppointmentsSection.tsx` on `label`/`grace_minutes` edits; add a compact collapsible per-row advanced toggle exposing `grace_minutes` (`15–180`, matching backend schema bounds) and a `24h linger` toggle (`1440m`) while keeping `computeLingerFromTimeRange` returning `0m` when `start == end` by default.
8. **`world-sheet-map-return` Escape-vs-Back Consistency (`F6`):** Route `useModalDialog` `onClose` in `useWorldInspectorState.ts` to `handleReturnToCodex` when `activeTab === "map" && Boolean(mapReturnContext)` so Escape matches Browser Back.
