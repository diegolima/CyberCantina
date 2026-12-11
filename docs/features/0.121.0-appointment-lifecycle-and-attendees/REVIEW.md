---
feature: appointment-lifecycle-and-attendees
target_version: 0.121.0
document_type: review
status: completed
last_updated: 2026-12-11
---

# Pre-Implementation Review — Appointment Lifecycle & Attendees

**Builds On:** [Character & Party Appointments (`v0.91.0`)](../0.91.0-character-appointments/REVIEW.md)

---

## Settled Decisions (approved 2026-12-11)

All six decisions were accepted as recommended, and the user also accepted the other design choices in the package (two-pass reconciliation, optimistic venue hold with bounded `RELEASE` replay, `travel_group` co-location, same-turn finalization of explicit ends, user-prompt injection of end-op instructions, legacy clamp on load).

| # | Decision | Settled Outcome |
|---|---|---|
| D1 | **Disbanded party attendee semantics.** When the target `party_id` no longer exists, how does `fallback_member_ids` count? | ✅ **Any present member** satisfies presence. No-show attribution only targets fallback members when *none* attended, which avoids penalizing loyal members of a party that split. |
| D2 | **Editing an `ongoing*` appointment.** | ✅ Lock `scheduled_arrival_at`, `location_id`, `meeting_with`, `linger_minutes`, and `grace_minutes` (curated `400`). Allow `label`, **End now**, and delete. Deleting an ongoing entry is treated as **End now** (`manual_end`), so no-show processing still runs. |
| D3 | **Deleting one member of a mirrored group.** | ✅ Deleting/cancelling any member cancels the whole group (one shared commitment). For a pending group this removes the entries without history or consequences; for an ongoing group it means End now for the group. Users who only want to drop one participant edit `meeting_with` instead. |
| D4 | **Route-active owners start meetings only at turn-end position.** | ✅ Accepted. It matches `v0.91.0` and avoids retroactively freezing a unit mid-Route. |
| D5 | **Include history rows in campaign `.zcc` exports.** | ✅ Yes, remapped on import. Rows whose turn wasn't imported are dropped. |
| D6 | **CARE magnitudes.** | ✅ Partial no-show: `warmth/trust mild_neg + grievance slighted`. Stood up: additionally `respect mild_neg`. Temperament and rapport math scales these per character. |

---

## Traps, Edge Cases & Planned Mitigations

### 1. Code-Size Budgets (near-cap & 0-headroom files)
- **Trap:** Several touched files are near `800 LOC` or sit at **0 headroom** against grandfathered caps in `scripts/code_budget_baseline.json`:
  - **0 headroom (must have 0 net LOC growth):** `backend/app/db/repos/campaigns.py` (`1021/1021`, `add_character_to_campaign` `178/178`), `backend/app/routers/campaign_routes/crud_and_state.py` (`1166/1166`), `frontend/src/utils/movementHelpers.ts` (`1027/1027`), and `frontend/src/components/world/codexHelpers.ts` (`1045/1045`).
  - **Near 800 LOC cap:** `movement/routine_advancement.py` **782/800**, `routers/campaign_routes/gm_routes.py` **787/800**, `campaign_spatial/overrides.py` **798/800**, `components/chat/GmMovementProposalCard.tsx` **770/800**, `components/party/ScheduleEditor.tsx` **767/800**, `parties/cognition_prompts.py` **744/800**, `parties/schedule_insight.py` **727/800**, `movement/appointments.py` **725/800**, `movement/advancement.py` **730/800**. Python functions must also stay ≤ 150 LOC.
- **Mitigation:**
  - New modules: `movement/appointment_trace.py`, `movement/appointment_lifecycle.py`, `parties/appointment_cues.py`, `campaign_spatial/appointment_groups.py`, `db/repos/appointment_history.py`, `clerk/appointment_outcomes.py`, `components/party/AppointmentAttendeesPicker.tsx`, `components/chat/GmAppointmentsProposalSection.tsx`, `utils/appointmentAttendeeHelpers.ts`.
  - Pre-emptively extract the appointment-arrival block of `_complete_routine_leg` (and `_resolve_multiday_fast_forward_limit_dt`) out of `routine_advancement.py` into `routine_support.py` to buy headroom before adding trace hooks *(done in Phase 0: 782 → 712 LOC)*.
  - Hooks in near-cap files stay ≤ 10 LOC each. `campaigns.py`, `crud_and_state.py`, `movementHelpers.ts`, and `codexHelpers.ts` stay at **0 net LOC growth** (delegate new logic to `appointment_groups.py` / `appointmentHelpers.ts`).
  - Run `check_code_budgets.py --check` after each phase.

### 2. `tach` Layering — CARE Must Not Enter `app.engine.movement`
- **Trap:** `app.engine.movement` depends only on `world_clock` and `schemas` (`backend/tach.toml:104-108`). Applying `apply_gottman_relational_event` inside lifecycle reconciliation would fail `tach check`.
- **Mitigation:** the engine returns plain `AppointmentOutcome` dataclasses. All memory, CARE, and history work lives in `app.engine.clerk.appointment_outcomes` (clerk already depends on `affective_engine`). The new `db/repos/appointment_history.py` lives inside `app.db` (no new tach module).

### 3. Sequential Off-Screen Tick Race (false misses on co-arrival)
- **Trap:** `advance_all_offscreen_movements` ticks parties, then solos, one unit at a time over the full window (`orchestration.py:599-663`). Evaluating co-presence inside a unit's tick reads other units' **pre-turn** locations.
- **Mitigation:** two-pass design. Pass 1 only moves and records traces; Pass 2 evaluates all appointments against interval traces after every unit has moved ([ARCHITECTURE §4](./ARCHITECTURE.md)).

### 4. Pass 1 Currently Completes/Removes Appointments Mid-Tick
- **Trap:** `_step_at_appointment_room` (`appointments.py:421-462`), `_complete_routine_leg` (`routine_advancement.py:133-179`), and `reconcile_held_plan_appointments` (`appointments.py:663-722`) emit `appointment_completed` and drop entries during the tick, before attendee presence can be known.
- **Mitigation:** Pass 1 marks entries *provisionally finished* (skipped without removal) and holds optimistically at the venue until `end_at`. Pass 2 owns every lifecycle event, archive, and `RELEASE` replay. Keep `reconcile_held_plan_appointments` as a thin alias that delegates to the Pass 2 single-unit path, so existing test seams still work.

### 5. `MovementPlan` Normalization Clears Appointment Pointers When a Route Exists
- **Trap:** `_normalize_targets_and_state` sets `active_appointment_id = None` whenever `route_stops` is non-empty (`party.py:444-462`). That would erase the ongoing pointer under a suspended Route.
- **Mitigation:** keep `active_appointment_id` and `route_suspended_by_appointment_id` when the referenced entry is `ongoing*`. Add unit tests for Route + ongoing normalization round-trips.

### 6. `pause_plan_in_party` / Unpause / `plan_builder.py` Resetting Runtime State
- **Trap:** `pause_plan_in_party` resets `active_appointment_id` (`party.py:109-123`). `_unpause_plan_after_player_exit` (`orchestration.py:288-331`) and `plan_builder.py` (`build_movement_plan`, `_make_static_routed_plan`, `_build_routed_plan_fields`, `reroute_movement_plan_after_relocation`) rebuild plan fields from scratch. Any of them could drop `route_suspended_by_appointment_id` or `active_appointment_id` for an ongoing meeting on companions, members of an NPC party, or relocated units. Moreover, running `_unpause_plan_after_player_exit` during Pass 1 skip handling (before Pass 2 reconciles ongoing/separation) would unpause or reroute units prematurely.
- **Mitigation:** these helpers must never touch `AppointmentEntry.status` or other runtime fields, and must preserve `route_suspended_by_appointment_id` and `active_appointment_id` when pointing to an `ongoing*` entry (re-deriving `active_appointment_id` from the first `ongoing*` entry after pausing). Move `_unpause_plan_after_player_exit` to execute **after** Pass 2, skipping units that have an `ongoing*` appointment.

### 7. Legacy Snapshots (`linger_minutes = 0`, `grace > linger`) & Default Constant Mismatch
- **Trap:** `v0.91.0` allowed linger `0` and `grace 60` with linger `30`. Raising field minimums would make old `movement_plan_json` rows and `world_snapshot.parties` fail validation, which breaks campaign loads. Additionally, `DEFAULT_APPOINTMENT_GRACE_MINUTES = 60` currently exceeds `DEFAULT_APPOINTMENT_LINGER_MINUTES = 30` in both `schemas/party.py:19-23` and `appointmentHelpers.ts:20-24`, so any default-constructed `AppointmentEntry` would immediately violate `grace_minutes <= linger_minutes`.
- **Mitigation:** lower `DEFAULT_APPOINTMENT_GRACE_MINUTES` to `30` (backend + frontend), update Phase-1-impacted existing tests asserting `linger_minutes=0` or default `grace_minutes=60`, and add a `mode="before"` validator clamping legacy values on load. Overlap validation runs only on the write paths (API, GM confirm, extractor, mirroring) and never inside `MovementPlan` load validation. Regression test: deserialize a stored `v0.91.0` fixture.

### 8. Client-Supplied Runtime Fields
- **Trap:** `ScheduleEditor` round-trips the whole `appointments` list. A stale tab could overwrite server-side `status`, `started_at`, or `attended_ids` (or forge `ongoing`).
- **Mitigation:** in `_merge_movement_plan_inputs`, server-side runtime fields (`status`, `arrived_at`, `started_at`, `attended_ids`, `separated_since_at`, `end_requested_at`, `end_request_reason`, `group_id`) are always restored from the existing entry by `id`. New entries start `pending` with runtime fields cleared. Locked fields on `ongoing*` entries are enforced server-side (D2).

### 9. Mirroring Atomicity, Secrets & Cross-Unit Writes
- **Trap:** mirroring writes several units' plans (`character_states.movement_plan_json` and party plans inside the leaf turn's `world_snapshot`). A partial failure leaves orphaned group members. In Player Mode, mirroring could create entries at hidden venues. Group-wide deletion (D3) could also silently remove hidden mirrors that the player cannot see.
- **Mitigation:** compute and validate every target plan first (overlaps, reachability, participant existence), then write all of them in one SQLite transaction. Use curated `400`/`403` messages and never raw `str(exc)`. Skip or reject mirroring for hidden venues when `not unlock_lore`. Party plans are rewritten through the existing party-plan update path. Group deletions and propagated edits apply to the full group in one transaction, including entries on units the player cannot currently see (the group is one commitment, and its venue is already player-visible if the player could edit it).

### 10. Off-Screen CARE / Memory Persistence for Observers
- **Trap:** Stage 4A only reconciles scene characters. `ensure_snapshot_care_state` prunes relations whose target is outside `allowed_target_ids` (`affective/hydration.py:193-213`). Off-screen observer snapshots may be missing from `ctx.updated_states_by_char`, in which case Stage 5 never persists them.
- **Mitigation:** hydrate from `ctx.updated_states_by_char` → `completed_turn.character_states` → `prev_states_by_char`. Project CARE to `new_campaign_elapsed`, apply the event, `materialize_snapshot_with_care`, and write the result back to `ctx.updated_states_by_char`. Validate on write that `meeting_with` targets are campaign participants (so they sit inside the `"user"` + known-participants allowed set). Union observer IDs into `ctx.appointment_miss_memory_char_ids` so memories persist (existing Stage 5 hook).

### 11. Double Penalties
- **Trap A (Stage 4A overlap):** on-scene dialogue about the no-show may already have produced `relational_events` toward the same target this turn.
- **Trap B (mirrored groups):** two mirrored entries could both attribute the same no-show.
- **Trap C (legacy missed memory):** `_record_missed_appointment_memories` writes a "missed appointment" memory for every `appointment_missed` event, so stood-up owners would get two memories.
- **Mitigation:** for Trap A, skip the CARE shift when `ctx.char_deltas[observer].relational_events` already targets the canonical key. For Trap B, dedupe by `(observer, target, turn)`. For Trap C, restrict the legacy memory to subtype `missed_no_arrival` and `missed_location_deleted`; stood-up owners get the no-show memory instead.

### 12. Early-End Check & Prompt Governance
- **Trap:** adding an always-on LLM call adds latency. Changing the `appointment_extractor_system` default prompt doesn't help users with a customized prompt, and adding a new prompt key breaks the exact counts in `test_prompt_governance.py` (`14` system / `29` total).
- **Mitigation:** use a deterministic linear farewell pre-filter (`.find()` loops, no overlapping-quantifier regex, per CodeQL ReDoS guidance). Share the single extractor call when both checks are eligible. Inject the end-op instructions and the `Ongoing Appointments:` block into the **user** prompt. Keep the prompt keys unchanged. When `auto_extract_appointments` is off, drop `add/reschedule/cancel` during post-validation. Pass explicit `required_properties` for every op field.

### 13. Player Presence Model, Pre-Turn Overwrites & Separation False Positives
- **Trap:** the player's minute-level path inside a turn is unknown, and a 30-minute walk *together* would show both units in transit (reading as separated for 30 minutes). Furthermore, `stage4_movement_gossip.py:434-435` overwrites `offscreen_input_states[cid].current_location_id` with `ctx.resolved_end_locs[cid]` **before** calling orchestration, which would erase pre-turn positions of non-party escorts and party followers before Pass 2 builds their traces.
- **Mitigation:** add a `travel_group` to trace segments (followers and player-party members share `travel_group="player"`, NPC party members share their party's group; units in transit with the same group count as co-located). Pass explicit `start_char_locations` (pre-turn) and `player_follower_char_ids` from `stage4_movement_gossip.py` into `advance_all_offscreen_movements_with_appointments`.

### 14. Schedule Import / Copy (`ScheduleImportPopover`, `useScheduleImport`)
- **Trap:** copying appointments from another unit would duplicate `group_id`, runtime fields, and attendees that now reference the copying unit itself.
- **Mitigation:** strip runtime fields and `group_id`, drop self-referencing attendees, and regenerate `id`s on import. Extend `applyAppointmentRowPatch` to clear runtime fields whenever time, location, or linger changes.

### 15. Rollback, Branching & Idempotency of History
- **Trap:** retrying Phase 5 or regenerating a turn could insert duplicate history rows. Rolling back or deleting a subtree would leave orphaned rows.
- **Mitigation:** deterministic row IDs with upsert. Delete rows in `episodes_and_rollback.py` and `subtree_delete.py` using the existing `created_at_turn_id IN (...)` pattern. Reads are filtered by branch path turn IDs.

### 16. Masking & Spoilers
- **Trap:** attendee names could reveal who a secret meeting is with, `route_suspended_by_appointment_id` could point to a secret appointment, and new event kinds could leak hidden venue IDs.
- **Mitigation:** `mask_movement_plan_for_player` and the GM proposal masking replace `meeting_with` with `[]` plus `meeting_with_hidden: true`, and clear `route_suspended_by_appointment_id` when the referenced appointment is secret. The new event kinds go through `mask_movement_events_for_player`. Cues use *"someone"* for secret venues. Player-Mode saves preserve hidden attendees on hidden appointments (extends the existing secret-preservation merge).

### 17. CodeQL, Error Hygiene & `campaign_error_boundary` (`value_error_status=422`)
- **Trap:** both `crud_and_state.py:653-689` and `gm_routes.py:694-699` wrap repository plan mutations in `campaign_error_boundary(..., bad_request_detail="...", value_error_status=422)`, which swallows plain `ValueError` into a generic `422` instead of returning a curated `400`.
- **Mitigation:** raise `DomainBadRequestError` (from `app.errors`, which `campaign_error_boundary` re-raises as HTTP `400` with its curated `detail`) for locked ongoing fields, overlapping windows, self-reference, unknown attendees, and mirror target overlaps—never raw `ValueError` or `str(exc)` in HTTP payloads. Pass logged IDs and labels through `sanitize_log_value`. Assert exact curated `detail` strings in negative API tests.

### 18. `.zcc` Importer Does Not Remap `party.id` in `id_remap`
- **Trap:** `_remap_party_dict` (`campaign_remap_core.py:271-283`) preserves `party.id` verbatim and never adds party IDs to `id_remap`. Dropping `meeting_with` party attendees or `unit_kind="party"` history rows whenever `party_id not in id_remap` would silently wipe every party attendee and party history row on `.zcc` import.
- **Mitigation:** keep `kind == "player"` and `kind == "party"` IDs verbatim in `_remap_movement_plan_dict` and `_remap_gm_movement_proposals_json`, remapping only `kind == "character"` IDs and `fallback_member_ids` (keeping `"user"`). In history import, remap `unit_id` only when `unit_kind == "solo"` and remap `character:<old_id>` tokens inside `attended_keys_json` / `no_show_keys_json` while preserving `"player"` and `"party:<id>"` verbatim.

### 19. `clear=True` / `clear_appointments=True` & `end_requested_at` Cue Conflicts
- **Trap:** `parties_and_plans.py:456,540` short-circuits `clear=True` to `next_plan = None` without entering `_validate_and_build_movement_plan`, which would silently discard `ongoing*` appointments (skipping D2/D3 `manual_end` and no-show CARE) and orphan mirrored groups. Separately, when an entry has `end_requested_at` set (e.g. `route_override` with `depart_next_turn=True`), Cognition/Zone 4 would emit contradictory *"staying together"* and *"exit now"* prompts if cues ignore `end_requested_at`.
- **Mitigation:** route `clear=True` and `clear_appointments=True` through `appointment_groups.py` so pending entries delete group-wide and `ongoing*` entries convert to group-wide `manual_end` (retained until next turn's archival). Treat any entry with `end_requested_at is not None` as ending/inactive in `evaluate_appointment_schedule_state`, `_sync_routine_hold_plan`, `is_unit_eligible_for_excused_departure`, and `is_unit_eligible_for_armed_route_departure`.

---

## Verification Focus
- Property-style tests for Pass 2: randomized tick orders produce identical outcomes.
- Long-skip scenarios: 8 h and 48 h skips, with multi-appointment queues.
- A legacy fixture deserializes cleanly.
- End-to-end Clerk test: stood-up off-screen observer gets a memory and a CARE edge change, both persisted.
- Frontend: pure-helper tests for status labels (no `late` while ongoing), attendee chip helpers, preset filtering, and import sanitization, plus `renderToStaticMarkup` snapshots of the picker and badges.
