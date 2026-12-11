---
feature: appointment-lifecycle-and-attendees
target_version: 0.121.0
document_type: plan
status: completed
last_updated: 2026-12-11
---

# Implementation Plan — Appointment Lifecycle & Attendees

**Worktree:** `.worktrees/appointment-lifecycle-and-attendees` · **Branch:** `feat/appointment-lifecycle-and-attendees`
**Specs:** [FRD](./FRD.md) · [ARCHITECTURE](./ARCHITECTURE.md) · [REVIEW](./REVIEW.md)

> [!NOTE]
> Implemented and verified in `0.121.0` (decisions D1–D6 settled; Phases 0–9 + adversarial audit complete).

---

## Phase 0 — Headroom Refactors (no behaviour change) ✅
- [x] Extract the appointment-arrival block of `_complete_routine_leg` from `routine_advancement.py` into a helper. Landed as `_record_routine_leg_appointment_arrival` in `movement/routine_support.py` (it owns `_RoutineTickState`; `appointments.py` cannot import it without breaking the movement DAG), alongside `_resolve_multiday_fast_forward_limit_dt`. `routine_advancement.py`: 782 → 712 LOC (target ≤ 760).
- [x] Extract appointment cue formatting out of `parties/cognition_prompts.py` into new `parties/appointment_cues.py` (`_format_routine_schedule_cue_line`, `_format_player_party_appointment_reminder`; re-exported from `cognition_prompts.py`, imported directly by `zone4_prompts.py`). `cognition_prompts.py`: 744 → 604 LOC.
- [x] Extract the appointment block of `GmMovementProposalCard.tsx` into `GmAppointmentsProposalSection.tsx`. Card: 770 → 764 LOC.
- [x] Run the full backend and frontend suites to confirm zero behaviour change. Run `check_code_budgets.py --check` and `generate_arch_docs.py`.

## Phase 1 — Schema & Validation ✅
- [x] `schemas/party.py`: add `AppointmentAttendee`; extend `AppointmentEntry` (`meeting_with`, `status`, `group_id`, `started_at`, `attended_ids`, `separated_since_at`, `end_requested_at`, `end_request_reason`, `meeting_with_hidden`); add `MovementPlan.route_suspended_by_appointment_id`, `MIN_APPOINTMENT_LINGER_MINUTES = 15`, `DEFAULT_APPOINTMENT_GRACE_MINUTES = 30`, `APPOINTMENT_EARLY_START_MINUTES = 15`, `APPOINTMENT_SEPARATION_GRACE_MINUTES = 15`, the legacy-clamp `mode="before"` validator, self-reference and duplicate-key normalization, and the new `MovementEventKind`s. Update `_normalize_targets_and_state` and `pause_plan_in_party` to preserve `AppointmentEntry` runtime fields, `route_suspended_by_appointment_id`, and `active_appointment_id` for `ongoing*` entries (Traps 5–6).
- [x] `movement/plan_builder.py`: update `build_movement_plan`, `_make_static_routed_plan`, `_build_routed_plan_fields`, and `reroute_movement_plan_after_relocation` to preserve `route_suspended_by_appointment_id` and `active_appointment_id` for `ongoing*` entries (Trap 6).
- [x] Write-path helpers: `validate_appointment_windows_no_overlap` (ignoring entries with `end_requested_at` set), `validate_meeting_with_targets` (participants and parties exist).
- [x] `frontend/src/types/party.ts`: mirror `AppointmentAttendee`, `AppointmentEntry`, `MovementPlan.route_suspended_by_appointment_id`, and the new `MovementEventKind`s; update `DEFAULT_APPOINTMENT_GRACE_MINUTES = 30` in `appointmentHelpers.ts`.
- [x] Update existing Phase-1-impacted tests (`test_character_appointments.py`, `test_character_schedule_insight.py`, `test_backend_typing_and_lint_regressions.py`, `characterAppointmentsUi.test.tsx`) for `DEFAULT_APPOINTMENT_GRACE_MINUTES = 30` and `MIN_APPOINTMENT_LINGER_MINUTES = 15` so Phase 1 exits 100% green.
- [x] Tests: legacy fixture load, clamp, attendee normalization, overlap rejection (including skipping `end_requested_at` entries), and Route + ongoing + `pause_plan_in_party` + `plan_builder` preservation round-trips.

## Phase 2 — Pass 1 Occupancy & Traces (intermediate build stays green) ✅
- [x] `movement/appointment_trace.py`: `TraceSegment`, `TraceSink`, interval queries (`location_at`, `co_located_intervals`, `first_presence_at`), and window helpers.
- [x] `appointments.py`, `routine_advancement.py`, `advancement.py`: add optional `trace_sink` and `defer_lifecycle_to_pass2: bool = False` (default `False` during Phase 2 so existing single-unit tests remain green before Pass 2 lands!). Under `defer_lifecycle_to_pass2=True`: provisional-finish skip, optimistic hold until `end_at`, ongoing hold at any location, skip entries with `end_requested_at`, short-circuit to hold when `route_suspended_by_appointment_id` is set, and suppress in-tick completion/event emission.
- [x] Tests: hold semantics, trace correctness (routine, route, in-transit, party), `defer_lifecycle_to_pass2=True` skips longer than 48 h, and existing single-unit tests passing with `defer_lifecycle_to_pass2=False`.

## Phase 3 — Pass 2 Lifecycle, Orchestration & Masking ✅
- [x] `movement/appointment_lifecycle.py`: `reconcile_appointment_lifecycles` (state machine, attendance, removed-character attendee gracefully ignored, separation, group end propagation, archive) returning `AppointmentOutcome`s plus `ReleaseRequest`s. Add the `finalize_requested_appointment_ends` helper.
- [x] `orchestration.py`: `advance_all_offscreen_movements_with_appointments` passing `defer_lifecycle_to_pass2=True`, `start_char_locations`, and `player_follower_char_ids` (trace collection for relevant units, player and follower traces, Pass 2, bounded `RELEASE` replay), moving `_unpause_plan_after_player_exit` to run **after** Pass 2 (skipping `ongoing*` units). Remove the now-dead legacy `defer_lifecycle_to_pass2=False` in-tick completion branch from `appointments.py` once Pass 2 handles all paths. Keep the `advance_all_offscreen_movements` facade returning the 4-tuple and `reconcile_held_plan_appointments` as an alias delegating to Pass 2.
- [x] `movement/masking.py` (Trap 16): redact `meeting_with` + set `meeting_with_hidden=True` + clear `route_suspended_by_appointment_id` on secret appointments in `mask_movement_plan_for_player`; add the 4 new `MovementEventKind`s to `mask_movement_events_for_player`.
- [x] Tests: tick-order invariance (shuffled unit order), co-arrival, stood up, partial → promoted, a latecomer who leaves early, removed-character attendee ignored, separation (alone vs. together), the 15-minute early window (14:00 co-location does not start a 20:00 meeting), route-active turn-end start (D4), Route suspension and resumption, deleted venue, mirrored-group end propagation, replay bound, post-Pass 2 unpause, and masking of hidden attendees/events/suspended routes.

## Phase 4 — Persistence: History, Mirroring, Route Override, End Now ✅
- [x] `schema.sql` + `migrations/versions/m0008_appointment_history.py`. Add `db/repos/appointment_history.py` (`AppointmentHistoryMixin`: upsert, branch-filtered list), register it in `backend/app/db/repository.py:CantinaRepository`, and wire atomic history upsert inside `backend/app/db/repos/turns/post_clerk.py:update_turn_post_clerk`.
- [x] Rollback and subtree-delete cleanup in `episodes_and_rollback.py` and `subtree_delete.py`.
- [x] `campaign_spatial/appointment_groups.py`: mirror creation and propagation (time, location, label, linger, grace), group-wide deletion (D3: pending → remove all without history; ongoing → group End now), `meeting_with` diff handling, `clear=True` / `clear_appointments=True` handling (Trap 19), single-transaction writes, secret guards, and `sanitize_log_value` on logged IDs/labels.
- [x] `plan_merge.py` / `parties_and_plans.py`: restore runtime fields from the server, lock ongoing fields (D2: time, location, attendees, linger, grace → raise `DomainBadRequestError` for curated `400`; delete of an ongoing entry → `manual_end`), raise `DomainBadRequestError` (never raw `ValueError`, Trap 17) for overlap / self-reference / unknown attendee / mirror overlap, apply route override on new `route_stops`, and handle `end_appointment_id` and `clear=True` / `clear_appointments=True`.
- [x] `schemas_and_gate.py`: `MovementPlanUpdateRequest` (`mirror_to_attendees`, `end_appointment_id`, standalone `end_appointment_id` allowed in `_validate_routine_mode`, forwarded in `to_repo_kwargs()`). Keep `crud_and_state.py` (`1166/1166`) and `campaigns.py:add_character_to_campaign` (`178/178`, `1021/1021`) at **0 net LOC growth** by delegating mirroring/spec handling to `appointment_groups.py`.
- [x] `.zcc` (D5, Trap 18): export/import `campaign_appointment_history` in `backend/app/services/zcc/campaign_export.py` and `campaign_ingest_state.py` (drop rows whose turn wasn't imported; remap `unit_id` only when `unit_kind == "solo"`, keeping `"party"` verbatim; remap `character:<id>` in `attended_keys_json` / `no_show_keys_json` while keeping `"player"` and `"party:<id>"` verbatim). In `campaign_remap_core.py` and `campaign_remap_turns.py`, remap `kind == "character"` and `fallback_member_ids` (keeping `"user"`) while keeping `"player"` and `kind == "party"` IDs verbatim (`party.id` is not in `id_remap`).
- [x] Tests: migration idempotency, rollback deletes rows, upsert idempotency, atomic mirroring rejection on target overlap, Player-Mode secret preservation with attendees, rejection of forged runtime fields, locked-field `400`s and overlap/self-ref/unknown `400`s asserting exact curated `detail` strings (Trap 17), deleting an ongoing entry → `manual_end`, `clear=True` / `clear_appointments=True` on ongoing vs. pending entries, group-wide deletion of pending and ongoing groups, route override, standalone End now, and `.zcc` round-trip with party attendees and party history rows.

## Phase 5 — Clerk: Early End, Outcomes, CARE & Memories ✅
- [x] `appointment_extractor.py`: `end` op, `meeting_with` tokens, an end-only mode, the `Ongoing Appointments:` user-prompt block, `should_run_appointment_end_check` (linear `.find()` pre-filter), `required_properties`, `sanitize_log_value`, and auto-mirroring strictly onto **co-present** NPC / NPC-party attendees.
- [x] `stage4_movement_gossip.py`: capture `start_char_locations` before `resolved_end_locs` overwrite (Trap 13) and compute `player_follower_char_ids`; switch to `advance_all_offscreen_movements_with_appointments`; always-on gated end check; `finalize_requested_appointment_ends` (loading and propagating `end_requested_at` across all members of `group_id`, including off-screen units); then `process_appointment_outcomes`. Restrict the legacy missed memory to non-stood-up subtypes.
- [x] `clerk/appointment_outcomes.py`: observer/target resolution (D1: disbanded party attended if any fallback member was present; fallback members are targets only when none attended), dedup, `MemoryShard`s (using `non_secret_reachable_ids` from `_resolve_allowed_routine_locations(ctx)` for `"a private venue"` redaction), deterministic `RelationalEventSpec` (D6 magnitudes) → `apply_gottman_relational_event`, Stage 4A double-jeopardy skip, off-screen snapshot hydration and materialization (`materialize_snapshot_with_care`), and history rows into `ctx.appointment_history_rows`.
- [x] `clerk/context.py` (new ctx fields) and `stage5_memories_events_indexing.py` (pass `ctx.appointment_history_rows` into `ctx.repo.update_turn_post_clerk(...)`).
- [x] Tests: offline no-op, pre-filter negatives and positives (including ReDoS-safe inputs), end-only mode discarding adds, co-present-only extractor mirroring, explicit end propagated to off-screen group members and finalized in the same turn, CARE edge deltas differing by temperament (confidant vs. paranoiac), double-jeopardy skip, off-screen persistence, secret-venue redaction, and dedup across mirrored groups.

## Phase 6 — Prompt Cues ✅
- [x] `parties/appointment_cues.py`: waiting, ongoing, ongoing-partial, and party-companion cues. Wire them into `cognition_prompts.py`, `zone4_prompts.py`, and `schedule_insight.py`.
- [x] `movement/appointments.py` (`evaluate_appointment_schedule_state`), `movement/routine_support.py` (`_sync_routine_hold_plan`), and `parties/intent_signals.py` (`is_unit_eligible_for_excused_departure`, re-exported via `lifecycle.py`): suppress overdue/late/`excuse_self` while `ongoing*`, AND treat `end_requested_at is not None` as ending/inactive (Trap 19, preventing conflicting *"staying together"* + *"exit now"* prompts when `depart_next_turn=True`).
- [x] Tests: cue rendering, HTML escaping, secret venue → *"someone"*, no late cue after relocating together, and no conflicting ongoing cue when `end_requested_at` is set alongside `depart_next_turn=True`.

## Phase 7 — GM Talk ✅
- [x] `schemas/gm.py`, `frontend/src/types/gm.ts` (`mirror_to_attendees?: boolean` on `GmMovementPlanProposalDraft`), `gm_tools/definitions.py`, `movement_proposals.py`, `movement_queries.py`, `gm_talk/serialization.py`, `gm_routes.py` (confirm through `appointment_groups` helpers, keeping `gm_routes.py` ≤ 800 LOC). Mask `meeting_with` (setting `meeting_with_hidden=True`) and `route_suspended_by_appointment_id` on hidden venues.
- [x] Tests: proposal with attendees → confirm → mirrored plans; Player-Mode masking.

## Phase 8 — Frontend ✅
- [x] `utils/appointmentAttendeeHelpers.ts` (chip options, labels, import sanitization, preset filtering). Status-aware `appointmentHelpers.ts` (`Waiting` / `Ongoing` / `Ongoing (partial)` / `Ending…`, never late while ongoing). Remove the `0m` linger preset. **0 net LOC** in `movementHelpers.ts` (`1027/1027`) and `codexHelpers.ts` (`1045/1045`).
- [x] `AppointmentAttendeesPicker.tsx` (chips, Player/character/party sources, mirror toggle). `AppointmentsSection.tsx` (badges, hidden-attendees badge when `meeting_with_hidden === true`, End now in `--accent-amber`, read-only time/location/attendee/linger/grace controls on ongoing rows (D2), *"End this meeting now?"* confirmation when deleting an ongoing row, group-deletion hint on mirrored rows (D3), validation messages).
- [x] `ScheduleEditor.tsx` (`ScheduleEditorProps` accepting `participants`, `parties`, `personaName`; payload `mirror_to_attendees`, `end_appointment_id`) and wire all 4 production mount sites (`CampaignCharacterScheduleTab.tsx`, `SoloCharactersSection.tsx` via `MovementPlanEditor.tsx`, `NpcPartiesSection.tsx` inline + create-party draft, `AddCampaignCharacterModal.tsx`). Sanitize copies in `useScheduleImport.ts`. Update `PartyPlanSummary.tsx`, `ScheduleStatusStrip.tsx`, and `LocationInspectorFooterSections.tsx` labels.
- [x] Wire `GmAppointmentsProposalSection.tsx` into `GmMovementProposalCard.tsx` and pass participant/party name lookup maps from `GmTalkDrawer.tsx`.
- [x] CSS in `13d-appointments.css` (≤ 900 LOC, tokens and primitives, no `!important`). Responsive rules in `15a/15b` if needed.
- [x] `mechanicsCatalog.ts` (`spatial-parties`, `care-dyadic-bonds`) + `mechanics:export`.
- [x] Tests (Node-only Vitest): helper unit tests, `renderToStaticMarkup` snapshots (including `meeting_with_hidden`, locked ongoing controls, and `GmTalkDrawer` / `GmMovementProposalCard` attendee names). Clean-room `tsc`.

## Phase 9 — Docs & Verification ✅
- [x] Regenerate `docs/architecture/` (`generate_arch_docs.py` + `--check`).
- [x] Run the full required checks (below).
- [x] Present the review summary and wait for go-ahead.

---

## Verification Matrix (Required Checks)
```bash
cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check
backend/.venv/bin/pytest backend/tests
npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) \
  && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check \
  && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test
backend/.venv/bin/python scripts/check_code_budgets.py --check
backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check
```

---

## Planned Wiki Updates (`../cybercantina-wiki`, applied at merge time)
| Page | Section / Change |
|---|---|
| `Playing-Directing-and-Mechanics.md` | Appointments: attendees (`Meeting with`), statuses (Scheduled / Waiting / Ongoing / Ongoing (partial) / Completed / Missed), the 15-minute early start, grace ≤ duration, routine and Route suspension while ongoing, moving together vs. walking out (15-minute separation), End now, explicit wrap-ups, and no-show consequences (memories plus relationship impact). |
| `Live-Inspector-Map-and-Timeline.md` | Schedule tab: attendee picker, mirror toggle, status badges, End now, no `0m` linger, overlap validation. |
| `First-Campaign-and-Interface-Tour.md` | Brief mention of attendee chips and status badges in the Schedule section tour. |
| `Architecture-CARE-Affective-Engine.md` | Deterministic no-show relational events (partial vs. stood up) and temperament scaling. |
| `Importing-and-Exporting.md` | Campaign `.zcc` now carries appointment attendees and appointment history. |

---

## Progress Log
- 2026-12-11 — Worktree created. Feature package drafted (FRD, ARCHITECTURE, REVIEW, PLAN).
- 2026-12-11 — Package approved. D1–D6 settled as recommended (D2 lock extended to linger/grace; D3 group deletion semantics specified). Other design choices accepted. Implementation on hold until explicit go-ahead.
- 2026-12-11 — Pre-implementation adversarial audit completed; 16 codebase/traceability/trap/ordering findings resolved across FRD, ARCHITECTURE, REVIEW, and PLAN (default grace alignment, `DomainBadRequestError` contract, `.zcc` verbatim `party.id` handling, atomic history upsert in `post_clerk.py`, `start_char_locations` trace input, Phase 2 `defer_lifecycle_to_pass2` green-build gate, `plan_builder.py` / `masking.py` / `routine_support.py` / frontend mount wiring, and budget check flag fix). Implementation remains on hold.
- 2026-12-11 — Phases 0–9 implemented, post-implementation adversarial audit (8 fixes + negative-case test coverage) verified green (1119 backend tests, 842 frontend tests), and feature package finalized as `0.121.0`.
