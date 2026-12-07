---
feature: character-appointments
target_version: 0.91.0
document_type: plan
status: completed
last_updated: 2026-12-07
---

# Implementation Plan — Character & Party Appointments

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/character-appointments` (`feat/character-appointments`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

---

## Stage 1: Backend Schemas, `appointments.py` Engine, Lookahead Guard & Masking
*(Enforce strict acyclic intra-package import DAG inside `app/engine/movement/`: `routing.py` → `appointments.py` → `routines.py` → `routine_advancement.py` → `advancement.py` → `plan_builder.py` → `orchestration.py`. Keep `app.schemas` dependent strictly on `app.config` per `backend/tach.toml`.)*
- [x] Extend `backend/app/schemas/party.py`:
  - Add pure stdlib `parse_canonical_world_timestamp` & `format_canonical_world_timestamp` (zero `app.engine` imports!)
  - Add appointment constants (`DEFAULT_APPOINTMENT_LINGER_MINUTES = 30`, `MAX_APPOINTMENT_LINGER_MINUTES = 1440`, `DEFAULT_APPOINTMENT_GRACE_MINUTES = 60`, `MIN_APPOINTMENT_GRACE_MINUTES = 15`, `MAX_APPOINTMENT_GRACE_MINUTES = 180`, `MAX_APPOINTMENTS_PER_PLAN = 24`)
  - Add `AppointmentEntry` (`id`, `scheduled_arrival_at`, `location_id`, `label`, `linger_minutes`, `grace_minutes`, `arrived_at`) and `_sort_and_validate_appointments` (chronological sort, duplicate timestamp rejection, duplicate explicit `id` rejection, 24-cap)
  - Add `appointments: list[AppointmentEntry]` and `active_appointment_id: str | None` to `MovementPlan`, allow `mode == "routine"` whenever `routine_entries` **or** `appointments` is non-empty, preserve `appointments` (including `arrived_at`) across `route_stops` / `routine_entries` edits and `pause_plan_in_party`
  - Add `"appointment_completed"`, `"appointment_missed"`, `"auto_extracted_appointment"` to `MovementEventKind`
- [x] Create `backend/app/engine/movement/appointments.py` (`<= 550 LOC`, importing only `routing.py`, `world_clock.py`, and `schemas`):
  - Chronological appointment state machine (`process_appointment_tick`, `reconcile_held_plan_appointments`, `reconcile_route_appointments_after_tick`)
  - Dynamic departure calculation (`scheduled_arrival_at - travel_minutes`) and Routine lookahead conflict suppression (advancing `cur_clock` to `min(eff_end_dt, appt_dep_dt)` and treating `compute_shortest_path(routine_stop, appt_loc) is None` as conflict)
  - `arrived_at` tracking, `max(scheduled_arrival_at, arrived_at) + linger_minutes` completion, `grace_minutes` chronological miss/expiry (including deleted locations, blocked paths at `min(eff_end_dt, miss_dt)`, and deterministic mid-transit rollback when `leg_finish_dt > miss_dt`), and smart catch-up handoff
  - `evaluate_appointment_schedule_state` for unified `RoutineCueState` (`is_appointment`, `appointment_id`)
- [x] Wire thin delegation hooks (`<= 15 LOC` per near-cap file) in:
  - `backend/app/engine/movement/advancement.py` (`<= 800 LOC`): allow `not plan.route_stops and (plan.mode == "routine" or plan.routine_entries or plan.appointments)`, reconcile appointments after Route ticks (`reconcile_route_appointments_after_tick`), and trigger `_handoff_completed_route_to_routine` when `plan.routine_entries or plan.appointments`
  - `backend/app/engine/movement/routine_advancement.py` (`<= 800 LOC`): bypass multi-day fast-forward when `plan.appointments` is non-empty, integrate `appointments.py` step/finalize/hold hooks, normalize empty appointment-only plans cleanly
  - `backend/app/engine/movement/routines.py` & `plan_builder.py`: delegate appointment cues in `evaluate_routine_schedule_state`, allow appointment-only `build_movement_plan` & `reroute_movement_plan_after_relocation`
  - `backend/app/engine/movement/orchestration.py`: reconcile appointments for skipped `paused_on_scene` units and `paused_in_player_party` / `paused_in_npc_party` members against live post-party locations & `new_world_timestamp`; support appointment-only `execute_excused_departure_step`
  - `backend/app/engine/movement/masking.py` & `__init__.py`: redact secret `appointments` (`SECRET_ROUTINE_LOCATION_SENTINEL`, `label: None`) and `"appointment_completed"` / `"appointment_missed"` / `"auto_extracted_appointment"` `MovementEvent`s; export new helpers cleanly
- [x] Verify Stage 1: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `.venv/bin/pytest tests/test_offscreen_movement.py tests/test_clock_routines.py tests/test_schedule_refinement.py`

---

## Stage 2: Phase 3/Zone 4 Cues, Player-Party Reminders, Miss Memories & Repo/API/GM/`.zcc` Sync
- [x] Update `backend/app/engine/parties/lifecycle.py` (`<= 800 LOC`, `<= 15 LOC` delta):
  - Allow appointment-only plans in `is_unit_eligible_for_excused_departure` (prioritizing due appointments over routine stops)
- [x] Update `backend/app/engine/parties/cognition_prompts.py` & `zone4_prompts.py`:
  - Render `<routine_schedule>` / `<schedule_pressure>` cues for appointments (including date context when on a different date)
  - Inject non-departing personal appointment reminder cues for companions currently in `paused_in_player_party` when upcoming/overdue and not at target room (never unlocking `excuse_self`)
- [x] Update `backend/app/engine/clerk/context.py`, `stage4_movement_gossip.py`, and `stage5_memories_events_indexing.py`:
  - Add `appointment_miss_memory_char_ids: set[str]` and `auto_extract_appointments_enabled: bool = False` to `ClerkTurnContext`
  - In `stage4_movement_gossip.py`, for each character affected by an `appointment_missed` event (solo or NPC party members): hydrate `ctx.raw_shards_by_char[cid] = ctx.repo.get_raw_campaign_character_memories(ctx.campaign_id, cid)` if not already loaded (critical so off-screen characters never lose existing memories!), append branch-safe `MemoryShard` (`origin="clerk_ephemeral"`, `anchor_turn_id=ctx.completed_turn.id`, `created_at_depth=ctx.completed_turn.depth_index`), and record `cid` in `ctx.appointment_miss_memory_char_ids`
  - In `stage5_memories_events_indexing.py:_process_character_memories_and_compaction`, union `modified_char_ids |= ctx.appointment_miss_memory_char_ids` before SQLite persistence and vector indexing
- [x] Add `auto_extract_appointments: bool = False` world/campaign setting:
  - `backend/app/schemas/world/entities.py` (`WorldGlobalRules`), `backend/app/schemas/turn/pre_turn.py` (`CampaignWorldSettings`), `backend/app/routers/campaign_routes/schemas_and_gate.py` (`CampaignWorldSettingsUpdateRequest`), `backend/app/db/schema.sql`, `backend/app/db/repos/campaigns.py`, `backend/app/routers/campaign_routes/crud_and_state.py`, and `backend/app/engine/clerk/stage0_dispatch.py`
- [x] Extend API, Repo & `.zcc` layers:
  - `backend/app/routers/campaign_routes/schemas_and_gate.py`: add `appointments` & `clear_appointments` to `MovementPlanUpdateRequest` (validating via `_sort_and_validate_appointments` and allowing `mode == "routine"` with appointments)
  - `backend/app/db/repos/campaign_spatial/parties_and_plans.py` & `backend/app/db/repos/campaigns.py`: partial merge/persist in `_merge_movement_plan_inputs`, `_validate_and_build_movement_plan`, and `_validate_and_build_movement_plan_from_spec`; parseable-clock & Player-Mode reachability checks (including `inherit_leader_movement_plan` in `_resolve_npc_party_creation_plan`); preserve existing unreachable (secret) appointments on non-`clear` Player-Mode edits; forward in `add_character_to_campaign`
  - `backend/app/services/zcc/campaign_remap_core.py` & `campaign_remap_turns.py`: remap `appointments[*].location_id`, clear `active_appointment_id` if dropped, and preserve appointment-only plans
- [x] Extend GM Talk backend (`backend/app/schemas/gm.py`, `backend/app/engine/gm_talk/serialization.py`, `backend/app/engine/gm_tools/{definitions,movement_queries,movement_proposals}.py`, `backend/app/routers/campaign_routes/gm_routes.py`):
  - Add `"clear_appointments"` to `GmMovementPlanAction`, `appointments: list[AppointmentEntry]` to `GmMovementPlanProposalDraft`, and update `normalized_for_confirmation()`
  - Update `propose_movement_plan` schema (`definitions.py`), `get_movement_plans` & `_plan_has_secret_stops` (`movement_queries.py`), `_format_movement_plan_summary` (`gm_talk/serialization.py`), `propose_movement_plan` (`movement_proposals.py`), `mask_gm_movement_proposals_for_player`, and `confirm_campaign_gm_movement_proposal` (`gm_routes.py`, including 403 guard on `SECRET_ROUTINE_LOCATION_SENTINEL` in `eff_draft.appointments`)
- [x] Verify Stage 2: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `.venv/bin/pytest tests/test_parties.py tests/test_narrative_routines.py`

---

## Stage 3: Opt-In Phase 5 Clerk Dialogue Appointment Extractor & Prompt Governance
- [x] Register `PROMPT_KEY_APPOINTMENT_EXTRACTOR = "appointment_extractor_system"` & `DEFAULT_APPOINTMENT_EXTRACTOR_SYSTEM` across all 7 prompt-governance touchpoints:
  - `backend/app/prompts/system_defaults.py`
  - `backend/app/prompts/defaults.py` (`FACTORY_DEFAULT_PROMPTS`)
  - `backend/app/prompts/metadata.py` (`SYSTEM_PROMPT_KEYS` + `SYSTEM_PROMPTS_METADATA`)
  - `backend/app/prompts/__init__.py`
  - `backend/app/routers/campaign_routes/turn_exec/phase5_dispatch.py`
  - `backend/app/engine/clerk/{context,stage0_dispatch,pipeline}.py` + `backend/app/engine/phase5_clerk.py` (`appointment_extractor_prompt_template`, `resolve_appointment_extractor_fn`)
  - `backend/tests/test_prompt_governance.py` (`13 -> 14` system prompts, `28 -> 29` total prompts)
- [x] Create `backend/app/engine/appointment_extractor.py` (`<= 380 LOC`) & register `app.engine.appointment_extractor` in `backend/tach.toml` (adding it to `app.engine.clerk` `depends_on`):
  - Implement linear deterministic pre-filter `should_run_appointment_extractor(user_message, raw_prose, has_pending_appointments)`
  - Implement Pydantic v2 structured output schema (`AppointmentExtractionResult` / `AppointmentExtractionOp`) with explicit `required_properties`
  - Implement deterministic offline fallback returning `AppointmentExtractionResult(operations=[])`
  - Implement `extract_and_apply_dialogue_appointments(...)` supporting `add`, `reschedule`, and `cancel` across co-present characters and NPC parties, strictly validating `explicitly_agreed`, `allowed_locations`, future timestamp bounds (`> new_timestamp`, `<= +30 days`), duplicate rejection, and existing ID matching, plus `auto_extracted_appointment` `MovementEvent` emission
- [x] Wire Stage 4B hook in `backend/app/engine/clerk/stage4_movement_gossip.py` gated on `ctx.auto_extract_appointments_enabled` + `is_world_clock_parseable(ctx.new_timestamp)` + pre-filter
- [x] Verify Stage 3: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `.venv/bin/pytest tests/test_prompt_governance.py`

---

## Stage 4: Frontend Types, `appointmentHelpers.ts`, `AppointmentsSection.tsx`, Settings & GM Sync
*(Keep grandfathered `frontend/src/utils/movementHelpers.ts` at `<= 1030 LOC` with **0 net LOC growth**; place all appointment display/status helpers in `appointmentHelpers.ts`.)*
- [x] Update `frontend/src/types/party.ts`, `frontend/src/types/gm.ts`, `frontend/src/types/world.ts`, and `frontend/src/types/turn.ts`:
  - Add `AppointmentEntry`, `appointments`, `active_appointment_id`, `clear_appointments`, new `MovementEventKind` literals, `clear_appointments` in `GmMovementPlanAction`, and `auto_extract_appointments` in `WorldGlobalRules` / `CampaignWorldSettings`
- [x] Create `frontend/src/utils/appointmentHelpers.ts` (`<= 250 LOC`):
  - Timestamp parsing/splitting (`YYYY-MM-DD HH:MM`), quick date chips (`Today`, `Tomorrow`, `+2d`), sorting, duplicate & past-time validators, linger/grace presets (`15m`/`30m`/`1h`/`2h`/`3h`), and `evaluateAppointmentDisplay` / `formatAppointmentStatusLabel`
- [x] Create `frontend/src/components/party/AppointmentsSection.tsx` (`<= 380 LOC`):
  - Compact Appointments section placed above Routine in `ScheduleEditor.tsx`: quick date chips, `<input type="date">`, `HH:MM`, `📍` Map Location Picker button (single-stop mode), Activity label, Linger & Grace (`15m`/`30m`/`1h`/`2h`/`3h`) presets, status badge, Delete, `+ New`, `Clear Appointments`, custom-clock fallback notice
- [x] Integrate into `ScheduleEditor.tsx` (`<= 700 LOC`), `ScheduleStatusStrip.tsx`, `PartyPlanSummary.tsx`, `frontend/src/components/world/codexHelpers.ts` (`<= 1051 LOC`), `frontend/src/components/map/drawer/LocationInspectorFooterSections.tsx`, `frontend/src/components/AddCampaignCharacterModal.tsx`, and `frontend/src/components/party/NpcPartiesSection.tsx` (verifying `draftMode` / `onSave` pass-through)
- [x] Thread & expose **"Auto-Extract Appointments from Dialogue"** (`auto_extract_appointments`):
  - `frontend/src/components/world/WorldInspectorModal.tsx`, `frontend/src/components/world/inspector/{useWorldInspectorState,worldInspectorActions,WorldInspectorSettingsTab}.tsx`
- [x] Update `frontend/src/components/chat/GmMovementProposalCard.tsx` (`<= 750 LOC`, reusing `AppointmentsSection` or compact draft rows) to display/edit proposed `appointments` and `clear_appointments`
- [x] Add modular CSS in `frontend/src/styles/{08-world-codex,13-parties-and-map-search,15-responsive}.css` (zero `!important`)
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-parties` & `gm-neuromancer`) and run `npm --prefix frontend run mechanics:export`

---

## Stage 5: Comprehensive Backend + Frontend Tests, Full Verification Suite & Architecture Docs
- [x] Add backend test suite `backend/tests/test_character_appointments.py` covering:
  - Schema validation (chronological sorting, duplicate timestamp & duplicate `id` rejection, 24-cap, `mode="routine"` on appointment-only plans, `pause_plan_in_party` preservation, `tach.toml` compliance)
  - 3-layer precedence (`Route > Appointment > Routine`), mid-turn Route completion handoff into Appointments, dynamic departure & Routine lookahead conflict suppression (including unreachable return path)
  - `arrived_at` + `linger_minutes` completion, `grace_minutes` chronological miss/expiry across multi-hour sleeps, blocked/deleted destination expiry, mid-transit rollback expiry, on-scene `paused_on_scene` holds, and `paused_in_player_party` / `paused_in_npc_party` reconciliation
  - Phase 3/Zone 4 cues, `excuse_self` eligibility for overdue appointments, player-party non-departing companion reminders, branch-safe missed-appointment `MemoryShard` persistence (including off-screen characters with existing memories!) & rewind
  - Opt-in `auto_extract_appointments` pre-filter (0 LLM calls on normal turns) + `add`/`reschedule`/`cancel` validation + offline fallback, Player-Mode `__secret__` masking & secret-appointment preservation, GM Talk `get_movement_plans`/`propose_movement_plan`/`confirm` 403 guard, `inherit_leader_movement_plan`, and `.zcc` remapping
- [x] Add frontend Vitest suite `frontend/src/components/__tests__/characterAppointmentsUi.test.tsx` covering:
  - `appointmentHelpers.ts` (quick dates, duplicate/past detection, sorting, presets, display status)
  - `AppointmentsSection` + `ScheduleEditor` (placed above Routine, dirty Save/Discard, `clear_appointments`, `draftMode`, custom-clock notice, `__secret__` masking)
  - `PartyPlanSummary`, `ScheduleStatusStrip`, `GmMovementProposalCard` (`components/chat/`), and `WorldInspectorSettingsTab` (`auto_extract_appointments` toggle)
- [x] Run full verification suite inside `.worktrees/character-appointments/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned `../cybercantina-wiki` Updates (Apply at Merge Time)
- [x] **`Playing-Directing-and-Mechanics.md`**: Document **Appointments** (one-time dated commitments `YYYY-MM-DD HH:MM`), the 3-layer precedence (`Route > Appointment > Routine`), dynamic departure & Routine lookahead conflict suppression, per-appointment `linger_minutes` & `grace_minutes`, missed-appointment character memories, on-scene `excuse_self` vs. player-party non-departing companion reminders, and the opt-in `Auto-Extract Appointments` setting.
- [x] **`Live-Inspector-Map-and-Timeline.md`**: Document the compact **Appointments** section above Routine inside the Character Dossier `Schedule` tab and `Party Management` modal (quick date chips, Map Picker, Linger & Miss-after presets), GM Talk appointment proposals, and the Campaign Settings `Auto-Extract Appointments` toggle.
- [x] **`First-Campaign-and-Interface-Tour.md`**: Add a brief mention of Appointments in the Character Dossier `Schedule` tab tour.
