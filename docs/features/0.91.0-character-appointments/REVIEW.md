---
feature: character-appointments
target_version: 0.91.0
document_type: review
status: completed
last_updated: 2026-12-07
---

# Pre-Implementation Review — Character & Party Appointments

**Builds On:** [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md) & [Off-Screen Schedule Refinement](../0.86.0-offscreen-schedule-refinement/FRD.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Code-Size Budgets & Near-Cap Files (`scripts/code_budget_baseline.json`)
- **Trap:** Several core movement, route, and UI files sit right against the `800 LOC` cap or grandfathered ceilings in `scripts/code_budget_baseline.json`:
  - `backend/app/engine/movement/advancement.py`: **782 / 800 LOC**
  - `backend/app/engine/movement/routine_advancement.py`: **790 / 800 LOC**
  - `backend/app/engine/parties/lifecycle.py`: **783 / 800 LOC**
  - `backend/app/routers/campaign_routes/gm_routes.py`: **776 / 800 LOC** (grandfathered cap `813`)
  - `frontend/src/components/party/ScheduleEditor.tsx`: **639 / 800 LOC**
  - `frontend/src/components/chat/GmMovementProposalCard.tsx`: **675 / 800 LOC** (note: `components/gm/` does not exist)
  - `frontend/src/utils/movementHelpers.ts`: **1027 / 1030 LOC** (only **3 lines** of headroom!)
  - Grandfathered ceilings: `campaigns.py` (`1091`), `crud_and_state.py` (`1252`), `CodexCharacterDetail.tsx` (`1203`), `PartyManagementModal.tsx` (`350` in UI test).
  - Python functions must stay `<= 150 LOC`.
- **Mitigation:**
  - Isolate all appointment state-machine math, lookahead checks, in-tick reconciliation, and cue evaluation in a new **`backend/app/engine/movement/appointments.py`** (`<= 550 LOC`). Keep delegation hooks in `advancement.py`, `routine_advancement.py`, and `lifecycle.py` to `<= 15 LOC` each.
  - Isolate opt-in dialogue extraction in **`backend/app/engine/appointment_extractor.py`** (`<= 380 LOC`).
  - Keep `frontend/src/utils/movementHelpers.ts` at **0 net LOC growth** (`<= 1030 LOC`); place all appointment parsing, presets, validation, and display-status logic in **`frontend/src/utils/appointmentHelpers.ts`** (`<= 250 LOC`), imported directly by `ScheduleStatusStrip.tsx`, `PartyPlanSummary.tsx`, `codexHelpers.ts`, and `LocationInspectorFooterSections.tsx`.
  - Implement the Appointments UI in **`frontend/src/components/party/AppointmentsSection.tsx`** (`<= 380 LOC`), reused in `ScheduleEditor.tsx` (`<= 700 LOC`) and `frontend/src/components/chat/GmMovementProposalCard.tsx` (`<= 750 LOC`).
  - Run `scripts/check_code_budgets.py --check` and `scripts/generate_arch_docs.py --check` after adding new modules.

---

### 2. `tach.toml` Architecture Boundaries & Intra-Package Acyclic Import DAG
- **Trap A (`app.schemas` → `app.engine` Forbidden):** `backend/tach.toml:28-31` restricts `app.schemas` to `depends_on = ["app.config"]`. Importing `app.engine.world_clock` from `backend/app/schemas/party.py` to validate `AppointmentEntry.scheduled_arrival_at` fails `tach check` immediately.
- **Trap B (Unregistered `app.engine.appointment_extractor`):** Adding `backend/app/engine/appointment_extractor.py` and importing it from `clerk/context.py` / `clerk/stage4_movement_gossip.py` without declaring it in `backend/tach.toml` (and adding it to `app.engine.clerk` `depends_on`) fails `tach check`.
- **Trap C (Intra-Package Circular Imports in `app.engine.movement`):** If `appointments.py` imports `routines.py` or `routine_advancement.py` while `routines.py` / `routine_advancement.py` also import `appointments.py`, circular import errors occur at module load time.
- **Mitigation:**
  - Implement pure stdlib `parse_canonical_world_timestamp` / `format_canonical_world_timestamp` inside leaf `backend/app/schemas/party.py` with zero engine imports.
  - Register `[[modules]] path = "app.engine.appointment_extractor"` in `backend/tach.toml` and add `"app.engine.appointment_extractor"` to `app.engine.clerk` (and `app.engine.phase5_clerk`) `depends_on`.
  - Enforce a strict acyclic import DAG inside `backend/app/engine/movement/`:
    `routing.py` → `appointments.py` (imports only `routing.py`, `world_clock.py`, `schemas`) → `routines.py` (imports `routing.py`, `appointments.py`) → `routine_advancement.py` → `advancement.py` → `plan_builder.py` → `orchestration.py`.

---

### 3. Multi-Day Routine Fast-Forward Jumping Over Appointments (`routine_advancement.py:424-444`)
- **Trap:** `_step_routine_tick` (`backend/app/engine/movement/routine_advancement.py:424-444`) fast-forwards time skips `>= 2880.0` minutes (48 hours) in daily or 7-day multiples when the player is not on the Routine cycle. If a character has an Appointment 36 hours or 3 days in the future during a multi-day sleep/travel skip, fast-forwarding will jump straight past the appointment!
- **Mitigation:** Bypass the multi-day fast-forward in `_step_routine_tick` whenever `plan.appointments` is non-empty, ensuring every pending appointment executes chronologically inside the tick loop.

---

### 4. Appointment-Only Plans (`routine_entries == []`, `route_stops == []`, `appointments != []`)
- **Trap:** Today `MovementPlan._normalize_targets_and_state` (`backend/app/schemas/party.py:287-288`) raises `ValueError("Daily routines require at least one scheduled stop.")` if `mode == "routine"` and `routine_entries` is empty. Additionally, multiple engine functions bail out early whenever `not plan.routine_entries`:
  - `advance_movement_plan` (`advancement.py:684`)
  - `advance_routine_movement_plan` (`routine_advancement.py:679`)
  - `evaluate_routine_schedule_state` (`routines.py:432`)
  - `reroute_movement_plan_after_relocation` (`plan_builder.py:503-505`)
  - `is_unit_eligible_for_excused_departure` (`lifecycle.py:119`)
  - `execute_excused_departure_step` (`orchestration.py:48`)
  - `pause_plan_in_party` (`schemas/party.py:68`)
- **Mitigation:**
  - Allow `mode == "routine"` whenever `routine_entries` **or** `appointments` is non-empty in both `MovementPlan` (`party.py`) and `MovementPlanUpdateRequest` (`schemas_and_gate.py`).
  - Update all 7 guard sites listed above so appointment-only plans run cleanly on the clock engine, evaluate `<routine_schedule>` cues, unlock `excuse_self`, pause/resume in parties, and normalize to `None` once the final appointment completes or expires and `routine_entries` is empty.

---

### 5. On-Scene, In-Party & Cross-Turn Linger Completion vs. False Misses
- **Trap A (Arrived On Time, Player Arrives or Turn Ends Mid-Linger):** Suppose an NPC has an `18:00` appointment (`linger_minutes=30`, `grace_minutes=60`) and arrives at `18:00`. At `18:10`, the player enters the room (`paused_on_scene`) or the turn ends. On a subsequent turn at `19:30` (`> 18:00 + 60m`), a naive check comparing `cur_clock > scheduled_arrival_at + grace_minutes` would falsely mark the appointment **missed** even though the NPC was already waiting at the destination!
- **Trap B (In-Party Companion Brought to Appointment Location):** If a companion with `paused_in_player_party` is brought by the player to `appt.location_id` at `18:15`, they attended the appointment—it must NOT expire as missed at `19:05`.
- **Trap C (Skipped Units in `orchestration.py`):** Pre-on-scene units (`skip_party_ids` / `skip_character_ids`) and `paused_in_*_party` units currently skip `advance_movement_plan` altogether (`orchestration.py:225-243`, `317-332`, `421-433`).
- **Mitigation:**
  - Persist `arrived_at: str | None` on `AppointmentEntry` the moment the unit is co-located at `appt.location_id` (`not in_transit`) at or before `scheduled_arrival_at + grace_minutes`. Once `arrived_at` is set, the appointment can **never** transition to missed; it completes as `appointment_completed` once `cur_clock >= max(scheduled_arrival_at, arrived_at) + linger_minutes`.
  - In `orchestration.py`, run lightweight `reconcile_held_plan_appointments` on skipped `paused_on_scene` units and on `paused_in_player_party` / `paused_in_npc_party` members against their live post-party location (`moved_char_locations.get(cid, snap.current_location_id)`) and `new_world_timestamp`.

---

### 6. Routine Lookahead Conflict Guard, Blocked Paths & Mid-Transit Expiry
- **Trap A (Infinite Dwell / Zero-Advance Loop):** When suppressing a conflicting Routine departure at `cur_clock < appt_dep_dt`, if `_step_routine_tick` fails to advance `cur_clock` to `min(eff_end_dt, appt_dep_dt)`, the `while state.cur_clock < state.eff_end_dt` loop will spin up to `MAX_TICK_STEPS` (512 iterations).
- **Trap B (Unreachable Return Path from Routine Stop):** If `loc -> routine_stop` and `loc -> appt_loc` exist, **but** `routine_stop -> appt_loc` is `None`, following the Routine traps the character away from the appointment.
- **Trap C (Blocked or Mid-Transit Expiry):** If an appointment becomes unreachable (`blocked`) at `T - 20m` or the unit is `in_transit` when `miss_dt` passes during a long skip, failing to advance `cur_clock` / roll back `in_transit` stalls the unit forever.
- **Mitigation:**
  - Always advance `cur_clock` explicitly to `min(eff_end_dt, appt_dep_dt)` when holding for an upcoming appointment, returning `False` from `_step_routine_tick` if `eff_end_dt <= appt_dep_dt` and continuing from `appt_dep_dt` otherwise. Treat `compute_shortest_path(routine_stop, appt_loc) is None` as a conflict.
  - Deleted `location_id`: expire immediately as `appointment_missed`. Blocked path: hold `status = "blocked"` until `min(eff_end_dt, miss_dt)` and expire at `miss_dt` (`appointment_missed`), resuming Routine/next appointment.
  - Mid-transit expiry when `active_appointment_id == appt.id`: compute `leg_finish_dt = cur_clock + timedelta(minutes=needed)`. Complete edge `u -> v` normally if `v == appt.location_id` and `leg_finish_dt <= miss_dt <= eff_end_dt`; otherwise if `eff_end_dt > miss_dt` and `leg_finish_dt > miss_dt`, advance `cur_clock = miss_dt`, roll back to node-anchored `state.loc` (`in_transit=False`, `leg_elapsed=0.0`, `waypoints=[state.loc]`), expire `appt`, clear `active_appointment_id`, emit `appointment_missed`, and continue ticking.

---

### 7. Off-Screen Missed-Appointment Memory Data Loss & Non-Persistence (`stage0_dispatch.py` / `stage5_memories_events_indexing.py`)
- **Trap:** `stage0_dispatch.py:342-347` populates `ctx.raw_shards_by_char` **only** for `ctx.scene_characters`. Meanwhile `stage5_memories_events_indexing.py:117-124` builds `modified_char_ids` **only** from `ctx.scene_characters`, and lines `415-421` overwrite SQLite with `aupdate_campaign_character_memories(..., memory_shards=ctx.raw_shards_by_char[cid], preserve_other_branches=False)`. Appending a miss `MemoryShard` for an off-screen character without loading their existing shards first would wipe all existing memories across all branches; omitting them from `modified_char_ids` would silently drop the write altogether!
- **Mitigation:**
  - Add `appointment_miss_memory_char_ids: set[str] = field(default_factory=set)` to `ClerkTurnContext` (`clerk/context.py`).
  - In `stage4_movement_gossip.py`, for every `cid` affected by an `appointment_missed` event: if `cid not in ctx.raw_shards_by_char`, **load** `ctx.raw_shards_by_char[cid] = ctx.repo.get_raw_campaign_character_memories(ctx.campaign_id, cid)` first, append the deduplicated `MemoryShard` (`origin="clerk_ephemeral"`, `anchor_turn_id=ctx.completed_turn.id`, `created_at_depth=ctx.completed_turn.depth_index`), and record `cid` in `ctx.appointment_miss_memory_char_ids`.
  - In `stage5_memories_events_indexing.py:_process_character_memories_and_compaction`, union `modified_char_ids |= ctx.appointment_miss_memory_char_ids` before SQLite persistence and vector indexing.
  - Mask `appointment_completed`, `appointment_missed`, and `auto_extracted_appointment` `MovementEvent`s in `masking.py` whenever touching unrevealed secret locations.

---

### 8. Prompt Governance Registration & Exact-Count Assertions (`test_prompt_governance.py`)
- **Trap:** `backend/tests/test_prompt_governance.py:53-65` asserts exact counts (`len(SYSTEM_PROMPT_KEYS) == 13`, `len(ALL_PROMPT_KEYS) == 28`, `len(SYSTEM_PROMPTS_METADATA) == 13`, `len(PROMPTS_METADATA) == 28`). Adding `PROMPT_KEY_APPOINTMENT_EXTRACTOR` in `system_defaults.py` alone leaves it unregistered in prompt governance and breaks `test_prompt_governance.py` (or breaks `phase5_dispatch` override injection).
- **Mitigation:**
  - Wire `PROMPT_KEY_APPOINTMENT_EXTRACTOR = "appointment_extractor_system"` across all 7 required touchpoints:
    1. `backend/app/prompts/system_defaults.py`
    2. `backend/app/prompts/defaults.py` (`FACTORY_DEFAULT_PROMPTS`)
    3. `backend/app/prompts/metadata.py` (`SYSTEM_PROMPT_KEYS` + `SYSTEM_PROMPTS_METADATA`)
    4. `backend/app/prompts/__init__.py`
    5. `backend/app/routers/campaign_routes/turn_exec/phase5_dispatch.py`
    6. `backend/app/engine/clerk/{context,stage0_dispatch,pipeline}.py` + `phase5_clerk.py` (`appointment_extractor_prompt_template`, `auto_extract_appointments_enabled`, `resolve_appointment_extractor_fn`)
    7. `backend/tests/test_prompt_governance.py` (`13 -> 14`, `28 -> 29`)

---

### 9. Opt-In Phase 5 Dialogue Extractor Guardrails & Pydantic v2 `required`
- **Trap:** Running an extra LLM call on every turn or extracting casual banter (*"let's meet up sometime"*) hurts latency and pollutes schedules; local 12B models drop fields with defaults unless `required_properties` is explicitly passed.
- **Mitigation:**
  - Gate strictly on `auto_extract_appointments == True`, parseable clock, non-narrator turn with co-present characters, and deterministic linear regex pre-filter `should_run_appointment_extractor` (0 extra LLM calls on normal turns).
  - Pass explicit `required_properties` to `complete_structured`.
  - Offline/no-provider fallback deterministically returns `AppointmentExtractionResult(operations=[])` (never fabricates appointments offline).
  - Deterministically discard any operation with `explicitly_agreed=False`, invalid/secret `location_id` (via `_resolve_allowed_routine_locations`), timestamp `<= ctx.new_timestamp` or `> ctx.new_timestamp + 30 days`, duplicate timestamp, or unmatched `existing_appointment_id` for `reschedule`/`cancel`.
  - Emit visible `auto_extracted_appointment` `MovementEvent`s and turn notes.

---

### 10. Player-Mode Secret Preservation, GM Talk, `.zcc` Remapping & Clean-Room Frontend
- **Trap A (Player-Mode Silent Deletion of GM Secret Appointments):** `ScheduleEditor.tsx:222-227` strips `SECRET_ROUTINE_LOCATION_SENTINEL` items before calling `onSave`, while `parties_and_plans.py:214-225` rejects unreachable targets with 403. If `parties_and_plans.py` replaces `appointments` blindly with the frontend's visible list, saving a public appointment in Player Mode silently destroys GM-authored secret appointments!
- **Trap B (Missed GM Talk / Serialization / Proposal Confirm / `.zcc` Call Sites):** `gm_talk/serialization.py:_format_movement_plan_summary`, `gm_tools/movement_queries.py:_plan_has_secret_stops`, `schemas/gm.py:normalized_for_confirmation`, `gm_routes.py:confirm_campaign_gm_movement_proposal` (L661-668), and `parties_and_plans.py:_validate_and_build_movement_plan_from_spec` all inspect/forward plan layers explicitly.
- **Mitigation:**
  - In `parties_and_plans.py:_validate_and_build_movement_plan`, when `not unlock_lore`: reject incoming secret/unreachable appointments with `ForbiddenMovementPlanError` (403), and when `not clear`, preserve existing unreachable (`not in reachable`) appointments from `existing_plan.appointments` by merging them back with validated public appointments (rejecting timestamp collisions cleanly).
  - Validate `raw_leader_plan.appointments` against `reachable` in `_resolve_npc_party_creation_plan`, mask secret `appointments` in `mask_movement_plan_for_player` and `mask_gm_movement_proposals_for_player`, enforce the 403 sentinel check in `gm_routes.py:confirm_campaign_gm_movement_proposal`, update `gm_talk/serialization.py` & `movement_queries.py`, and remap `appointments[*].location_id` in `_remap_movement_plan_dict` (`campaign_remap_core.py`) and `_remap_gm_movement_proposals_json` (`campaign_remap_turns.py`).
  - Keep CSS strictly inside `08-world-codex.css`, `13-parties-and-map-search.css`, and `15-responsive.css` with zero `!important`, and run clean-room `tsc` (`--typeRoots ./node_modules/@types`), `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`, `ruff`, `tach`, `pytest`, `check_code_budgets.py`, and `generate_arch_docs.py`.
