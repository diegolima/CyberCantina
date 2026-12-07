---
feature: character-appointments
target_version: 0.91.0
document_type: frd
status: completed
last_updated: 2026-12-07
---

# Feature Requirements Document (FRD)
## Character & Party Appointments (One-Time Dated Schedule Interrupts, Lookahead & Dialogue Extraction)

**Status:** Completed (`v0.91.0`)  
**Builds On:** [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md) (`v0.64.0`–`v0.68.0`) & [Off-Screen Schedule Refinement](../../features/0.86.0-offscreen-schedule-refinement/FRD.md) (`v0.86.0`)

---

## 1. Problem Statement

CyberCantina's schedule system (`v0.86.0`) supports two coexisting layers on `MovementPlan`:
1. **Routines (`routine_entries`):** recurring daily/weekday checkpoints (`HH:MM` + `days_of_week`).
2. **Routes (`route_stops`):** immediate ordered waypoints that start traveling right away.

Neither layer models **one-time dated commitments** (*"keep doing your normal day, then meet at the Docks tomorrow at 20:00, wait there for 30 minutes, and afterwards return to your routine—or react if you missed it"*):
- Putting a one-time meeting into a **Route** immediately interrupts the character's Routine right now, walking them to the destination hours or days early and losing all clock urgency (`<schedule_pressure>`, `excuse_self`).
- Putting it into a **Routine** makes it repeat every day or week forever instead of expiring once completed or missed.
- Silently dropping a missed appointment without narrative consequences throws away key roleplay beats when a player detains an NPC, blocks a passage, or sleeps past a rendezvous.

---

## 2. Goals & Non-Goals

### Goals
1. **One-Time Dated `AppointmentEntry` on `MovementPlan`:** Model appointments as dated (`YYYY-MM-DD HH:MM`), single-destination schedule entries shared symmetrically by **solo NPCs and NPC parties**, gated behind `is_world_clock_parseable` (custom non-Gregorian calendars disable appointments cleanly, matching Routines).
2. **Three-Layer Precedence (`Active Route > Due Appointment > Baseline Routine`):** Manual Routes remain an explicit "go here right now" override; Appointments preempt only the baseline Routine once their calculated departure window opens (supporting up to 24 queued appointments per unit, sorted chronologically).
3. **Dynamic Departure, Routine Lookahead & Completion:** Compute `departure_at = scheduled_arrival_at - travel_minutes`, suppress conflicting Routine departures that would prevent arriving on time, hold early arrivals until `scheduled_arrival_at`, complete & remove after `max(scheduled_arrival_at, arrived_at) + linger_minutes` (pausing cleanly while co-located with the player), and resume subsequent Appointments or Routines via smart catch-up.
4. **Chronological Miss/Expiry & Observable Narrative Outcomes:** Evaluate `grace_minutes` (`15..180`, default `60m`) chronologically inside the tick loop (safe across multi-hour sleeps), emit spoiler-masked `MovementEvent`s (`appointment_completed`, `appointment_missed`), and record a branch-safe character memory note when an appointment is missed.
5. **On-Scene Urgency, `excuse_self` & Player-Party Companion Reminders:** Inject `<routine_schedule>` / `<schedule_pressure>` cues and unlock `travel_intent = "excuse_self"` for overdue co-located solo NPCs and NPC parties; inject a **non-departing reminder cue** when a player-party companion (`paused_in_player_party`) has an upcoming/overdue personal appointment (completing normally if the player brings them to the destination in time).
6. **Full v1 Authoring & Opt-In Dialogue Extraction:**
   - Compact **Appointments** section above Routine in `ScheduleEditor.tsx` (Character Dossier `Schedule` tab, `PartyManagementModal`, `AddCampaignCharacterModal`) with quick date chips (`Today`, `Tomorrow`, `+2d`), Map Location Picker integration, and Linger/Grace presets.
   - GM Talk support (`get_movement_plans`, `propose_movement_plan`, `GmMovementProposalCard` at `frontend/src/components/chat/GmMovementProposalCard.tsx`, Player-Mode masking, and GM Talk context serialization).
   - Opt-in Phase 5 Clerk dialogue extraction (`auto_extract_appointments: bool = False`) gated by a deterministic time/cancellation pre-filter (zero extra LLM calls on normal turns), supporting **add, reschedule, and cancel** for co-present characters' appointments and emitting visible `auto_extracted_appointment` `MovementEvent`s.
7. **End-to-End Integrity:** Full Player-Mode `__secret__` masking across plans, events, cues, and GM proposals (while preserving GM-authored secret appointments across Player-Mode edits); campaign `.zcc` remapping; `mechanicsCatalog.ts` and wiki plan sync.

### Non-Goals
- Multi-stop timed Routes (a `RouteStop` sequence with a scheduled arrival timestamp on the final stop).
- Configuring Turn 0 Appointments inside `NewCampaignModal` (keeps campaign setup lean and spoiler-safe on starting locations).
- Autonomous `excuse_self` walk-outs by companions traveling in the player's party.
- Appointments on custom non-Gregorian world clocks (`parse_world_timestamp(...) is None`).

---

## 3. Functional Requirements

### FR-1: `AppointmentEntry` Schema, `MovementPlan` Layering & Campaign Setting

#### FR-1.1 `AppointmentEntry` & `MovementPlan` (`backend/app/schemas/party.py`, `frontend/src/types/party.ts`)
- **Layering Boundary (`tach.toml`):** `app.schemas` depends strictly on `app.config` (`backend/tach.toml`). Do **not** import `app.engine.world_clock` into `backend/app/schemas/party.py`. Define pure stdlib helpers `parse_canonical_world_timestamp(raw: str | None) -> datetime | None` and `format_canonical_world_timestamp(dt: datetime) -> str` inside `backend/app/schemas/party.py` supporting the same canonical formats (`%Y-%m-%d %H:%M`, `%Y-%m-%dT%H:%M`, `%Y-%m-%d %H:%M:%S`, `%Y-%m-%dT%H:%M:%S`).
- Define canonical constants:
  - `DEFAULT_APPOINTMENT_LINGER_MINUTES = 30`, `MAX_APPOINTMENT_LINGER_MINUTES = 1440`
  - `DEFAULT_APPOINTMENT_GRACE_MINUTES = 60`, `MIN_APPOINTMENT_GRACE_MINUTES = 15`, `MAX_APPOINTMENT_GRACE_MINUTES = 180`
  - `MAX_APPOINTMENTS_PER_PLAN = 24`
- Define leaf schema `AppointmentEntry(BaseModel)`:
  - `id: str` — unique per-entry identifier. If omitted or whitespace-blank, deterministically generate `f"appt_{uuid.uuid4().hex[:8]}"`. Explicit duplicate `id`s within the same plan are rejected with `ValueError`.
  - `scheduled_arrival_at: str` — canonical `YYYY-MM-DD HH:MM` timestamp, validated and normalized via `parse_canonical_world_timestamp` / `format_canonical_world_timestamp` (`ValueError` if invalid).
  - `location_id: str` — non-empty destination location ID (or `SECRET_ROUTINE_LOCATION_SENTINEL` when masked in Player Mode).
  - `label: str | None = Field(default=None, max_length=120)` — optional single-line activity/purpose label (whitespace-normalized).
  - `linger_minutes: int = Field(default=30, ge=0, le=1440)` — how long the unit stays at the destination from `max(scheduled_arrival_at, arrived_at)` before completing and removing the appointment.
  - `grace_minutes: int = Field(default=60, ge=15, le=180)` — how long after `scheduled_arrival_at` an unreached appointment remains valid before expiring as missed.
  - `arrived_at: str | None = None` — runtime canonical `YYYY-MM-DD HH:MM` timestamp recorded once the unit first reaches `location_id` at or before `scheduled_arrival_at + grace_minutes` (validated/normalized via `parse_canonical_world_timestamp` / `format_canonical_world_timestamp` if non-empty, else `None`).
- Implement `_sort_and_validate_appointments(entries: Sequence[AppointmentEntry]) -> list[AppointmentEntry]`:
  - Enforce `len(entries) <= MAX_APPOINTMENTS_PER_PLAN` (`24`).
  - Reject exact duplicate `scheduled_arrival_at` timestamps across entries in the same plan (`ValueError`).
  - Reject duplicate explicit `id`s within the same plan (`ValueError`).
  - Sort entries chronologically by parsed `scheduled_arrival_at` ascending.
- Extend `MovementPlan`:
  - Add `appointments: list[AppointmentEntry] = Field(default_factory=list, max_length=24)`.
  - Add `active_appointment_id: str | None = None` (cleared when no matching appointment exists in `appointments` or when `route_stops` is active).
  - Preserve `appointments` alongside `route_stops` and `routine_entries` in `_normalize_targets_and_state` (never wipe `appointments` when `route_stops` or `routine_entries` are edited or cleared).
  - **Clock-mode normalization:** Allow `mode = "routine"` whenever `routine_entries` **or** `appointments` is non-empty (only raise `"Daily routines require at least one scheduled stop."` when `mode == "routine"` and **both** `routine_entries` and `appointments` are empty). When `route_stops` is non-empty, `mode` resolves to `"manual"` while preserving both `routine_entries` and `appointments`.
  - Update `pause_plan_in_party(plan, party_status)`: keep `appointments` (including any recorded `arrived_at`) intact; check `if not plan.route_stops and not plan.routine_entries and not plan.appointments: return plan`; reset transient movement fields (`in_transit`, `leg_elapsed_minutes`, `dwell_remaining_minutes`, `delayed_*`, `late_by_minutes`, `active_appointment_id=None`).
- Extend `MovementEventKind`:
  - Add `"appointment_completed"`, `"appointment_missed"`, and `"auto_extracted_appointment"`.

#### FR-1.2 API Partial-Update & Repo Persistence (`schemas_and_gate.py`, `parties_and_plans.py`, `campaigns.py`)
- Extend `MovementPlanUpdateRequest` (`backend/app/routers/campaign_routes/schemas_and_gate.py`) & `MovementPlanUpdatePayload` (`frontend/src/types/party.ts`):
  - Add `clear_appointments: bool = False` and `appointments: list[AppointmentEntry] | None = None`.
  - Validate `appointments` via `_sort_and_validate_appointments` in `_validate_routine_mode`, and allow `mode == "routine"` when `appointments` is non-empty.
- Update `parties_and_plans.py`:
  - `_merge_movement_plan_inputs`: handle `clear_appointments` (`[]`), `appointments is not None` (replace), and `appointments is None` (preserve `existing_plan.appointments`). Persist `None` only when `eff_stops`, `eff_routine`, and `eff_appointments` are all empty.
  - `_validate_and_build_movement_plan` & `_validate_and_build_movement_plan_from_spec`:
    - Require `is_world_clock_parseable(world_ts)` whenever `eff_appointments` is non-empty.
    - Validate every `appt.location_id` exists in `valid_ids` and (when `not unlock_lore`) is inside `reachable` (raising `ForbiddenMovementPlanError` if an incoming entry is `SECRET_ROUTINE_LOCATION_SENTINEL` or outside `reachable`).
    - **Player-Mode Secret Appointment Preservation:** When `not unlock_lore` and `existing_plan` contains hidden (`not in reachable`) appointments, and `not clear`: preserve those existing hidden appointments on both partial saves and `clear_appointments` updates (merging them back with validated public appointments and rejecting duplicate timestamps cleanly), so editing public appointments in Player Mode never silently destroys GM-authored secret appointments.
  - `_resolve_npc_party_creation_plan` (`inherit_leader_movement_plan=True`): validate `raw_leader_plan.appointments` against `reachable` in Player Mode (`not unlock_lore`) alongside `route_stops` and `routine_entries`, and forward `appointments` into the party's plan.
  - `campaigns.py:add_character_to_campaign`: forward `appointments` / `clear_appointments` from `MovementPlanUpdateRequest` cleanly.

#### FR-1.3 Campaign Setting `auto_extract_appointments`
- Add `auto_extract_appointments: bool = Field(default=False, ...)` to:
  - `WorldGlobalRules` (`backend/app/schemas/world/entities.py`)
  - `CampaignWorldSettings` (`backend/app/schemas/turn/pre_turn.py`)
  - `CampaignWorldSettingsUpdateRequest` (`backend/app/routers/campaign_routes/schemas_and_gate.py`)
  - `backend/app/db/schema.sql` default `world_settings_json` + `backend/app/db/repos/campaigns.py` (`create_campaign` / `update_campaign_world_settings`) + `backend/app/routers/campaign_routes/crud_and_state.py`
  - `frontend/src/types/{world,turn}.ts`, `frontend/src/components/world/WorldInspectorModal.tsx`, `frontend/src/components/world/inspector/{useWorldInspectorState,worldInspectorActions,WorldInspectorSettingsTab}.tsx`

---

### FR-2: Chronological Tick Engine, Precedence, Lookahead Guard & Party Reconciliation

Create **`backend/app/engine/movement/appointments.py`** to keep `advancement.py` (`782 LOC`), `routine_advancement.py` (`790 LOC`), and `lifecycle.py` (`783 LOC`) safely below `800 LOC`. Enforce a strict acyclic intra-package dependency order:
`routing.py` → `appointments.py` → `routines.py` → `routine_advancement.py` → `advancement.py` → `plan_builder.py` → `orchestration.py`.

#### FR-2.1 Precedence (`Active Manual Route > Due Appointment > Baseline Routine`)
- **When `plan.route_stops` is non-empty:**
  - The manual Route executes first via `advance_movement_plan` (`advancement.py`).
  - If `plan.appointments` is non-empty and `new_world_timestamp` is parseable:
    - When a non-looping Route finishes mid-turn (`_handoff_completed_route_to_routine`), hand off to `advance_routine_movement_plan` whenever `plan.routine_entries` **or** `plan.appointments` is non-empty (using the exact `handoff_dt` timestamp so remaining turn time executes any due appointment).
    - Otherwise (Route still active or finished at turn end), call `reconcile_route_appointments_after_tick` at `end_dt` against `state.loc`: record `arrived_at` if `state.loc == appt.location_id` at or before `miss_dt` (completing if `end_dt >= complete_dt`), and expire any unreached appointment whose `miss_dt < end_dt` (`appointment_missed`).
- **When `plan.route_stops` is empty and (`plan.appointments` or `plan.routine_entries`) is non-empty:**
  - `advance_movement_plan` dispatches to `advance_routine_movement_plan`, which integrates `appointments.py` chronologically into the simulated clock loop (`cur_clock -> eff_end_dt`).
  - Bypass the `>= 48h` multi-day/multi-week Routine fast-forward (`_step_routine_tick`) whenever `plan.appointments` is non-empty so multi-day skips never jump past scheduled appointments.

#### FR-2.2 Chronological Appointment State Machine (Inside Tick Loop)
At each step of the simulated clock (`cur_clock`), inspect the earliest pending appointment `appt = appointments[0]`:
1. **Deleted Location / Miss Expiry Check:**
   - If `appt.location_id not in valid_location_ids`: remove `appt`, emit `MovementEvent(kind="appointment_missed", note="... target location no longer exists.")`, clear `active_appointment_id` (and reset `in_transit`/`leg_elapsed` if `active_appointment_id == appt.id`), and continue loop.
   - Let `sched_dt = parse_world_timestamp(appt.scheduled_arrival_at)` and `miss_dt = sched_dt + timedelta(minutes=appt.grace_minutes)`.
   - **Mid-transit expiry resolution (`in_transit == True` and `active_appointment_id == appt.id`):** compute `leg_finish_dt = cur_clock + timedelta(minutes=needed)`.
     - If `v == appt.location_id` and `leg_finish_dt <= miss_dt` and `leg_finish_dt <= eff_end_dt`: complete edge `u -> v` normally so arrival sets `arrived_at`.
     - If `appt.arrived_at is None` and `leg_finish_dt > miss_dt` and `eff_end_dt > miss_dt`: advance `cur_clock = miss_dt`, roll back cleanly to node-anchored `state.loc` (`in_transit = False`, `leg_elapsed = 0.0`, `waypoints = [state.loc]`), remove `appt`, clear `active_appointment_id`, emit `MovementEvent(kind="appointment_missed", ...)`, and continue ticking toward the next appointment or Routine.
   - **Stationary / general expiry check:** If `appt.arrived_at is None` and `cur_clock > miss_dt`: remove `appt`, emit `MovementEvent(kind="appointment_missed", ...)`, clear `active_appointment_id`, and continue loop.
2. **At Destination (`loc == appt.location_id` and `not in_transit`):**
   - If `appt.arrived_at is None` (only reachable when `cur_clock <= miss_dt`): record `appt.arrived_at = format_world_timestamp(cur_clock)`.
   - Compute `arr_anchor = max(sched_dt, parse_world_timestamp(appt.arrived_at))` and `complete_dt = arr_anchor + timedelta(minutes=appt.linger_minutes)`.
   - If `cur_clock < complete_dt`:
     - Hold at `loc` (`active_appointment_id = appt.id`).
     - If `eff_end_dt < complete_dt`: advance `cur_clock = eff_end_dt`, set `status = "dwelling"`, and exit tick loop (continuing linger on future turns).
     - Otherwise advance `cur_clock = complete_dt` and fall through to completion.
   - Once `cur_clock >= complete_dt`:
     - Remove `appt`, clear `active_appointment_id`, emit `MovementEvent(kind="appointment_completed", ...)`.
     - Continue ticking for any remaining `appointments` or `routine_entries` up to `eff_end_dt`.
3. **Not At Destination (`loc != appt.location_id`):**
   - Compute `dep_dt, ok, wps, err = _evaluate_appointment_departure(...)` (`sched_dt - travel_minutes(loc -> appt.location_id)`).
   - **If `not ok` (unreachable/blocked):**
     - If `cur_clock >= sched_dt` or `not routine_entries` or `dep_dt is None`: set `status = "blocked"`, `active_appointment_id = appt.id`, emit `"blocked"` once, and advance `cur_clock` to `min(eff_end_dt, miss_dt)`. If `eff_end_dt > miss_dt`, expire `appt` at `miss_dt` (`appointment_missed`), clear `"blocked"`, and continue ticking!
   - **If `ok` and `cur_clock >= dep_dt` (Appointment is Due):**
     - Preempt any Routine stop: set `active_appointment_id = appt.id` and travel edge-by-edge via Dijkstra toward `appt.location_id` (halting on `new_player_location_id` interception with `status = "paused_on_scene"`).
   - **If `ok` and `cur_clock < dep_dt` (Before Departure Window):**
     - If `routine_entries` is empty: advance `cur_clock = min(eff_end_dt, dep_dt)`, `status = "dwelling"`, and continue if `cur_clock < eff_end_dt` else exit.
     - If `routine_entries` is non-empty: evaluate next Routine stop `(r_idx, r_arr_dt)` and its departure `r_dep_dt`.
     - **Routine Lookahead Conflict Guard:**
       - Compute `start_r = max(cur_clock, r_dep_dt)`, `t1 = travel_minutes(loc -> r_entry.location_id)`, and `t2 = travel_minutes(r_entry.location_id -> appt.location_id)`.
       - If `t2 is None` or `start_r + timedelta(minutes=(t1 or 0.0) + t2) > sched_dt`: suppress that conflicting Routine departure—dwell at `loc` by advancing `cur_clock = min(eff_end_dt, dep_dt)` (`status = "dwelling"`), returning `False` if `eff_end_dt <= dep_dt` or continuing at `dep_dt` to depart for `appt`!

#### FR-2.3 Co-Located On-Scene Holds & Party-Paused Plans (`orchestration.py`, `appointments.py`)
- **On-scene co-located units (`paused_on_scene`):**
  - Whether skipped in `orchestration.py` (`skip_party_ids` / `skip_character_ids`) or held via `_should_hold_routine_on_scene`, reconcile `appointments` against `new_world_timestamp`:
    - If `loc == appt.location_id` and `new_dt <= miss_dt`: set `arrived_at` if missing; if `new_dt >= complete_dt`, remove `appt`, emit `appointment_completed`, and clear `active_appointment_id`.
    - If `loc != appt.location_id` and `appt.arrived_at is None` and `new_dt > miss_dt`: remove `appt` and emit `appointment_missed`.
- **Party-paused personal plans (`paused_in_player_party` & `paused_in_npc_party`):**
  - In `advance_all_offscreen_movements` (`orchestration.py`), never move the member off-party, **and** reconcile their personal `appointments` against their live post-party location (`moved_char_locations.get(cid, snap.current_location_id)`) and `new_world_timestamp`:
    - If the party brought them to `appt.location_id` at or before `miss_dt`, record `arrived_at` and complete once `complete_dt` passes (`appointment_completed`).
    - If `new_dt > miss_dt` and `appt.arrived_at is None`, remove the expired appointment and emit `appointment_missed` (retaining `paused_in_*_party` status if other entries remain).
- **Cleanup when empty:** If a `MovementPlan` had only `appointments` (no `route_stops`, no `routine_entries`) and its last appointment completes or expires, normalize the updated `MovementPlan` to `None` (persisted cleanly as `NULL`).

---

### FR-3: Phase 3 Cognition, Zone 4, `excuse_self` & Miss Memory Persistence

#### FR-3.1 Unified Schedule Pressure & `excuse_self` (`appointments.py`, `routines.py`, `lifecycle.py`, `cognition_prompts.py`, `zone4_prompts.py`)
- Extend `RoutineCueState` with `is_appointment: bool = False` and `appointment_id: str | None = None`.
- In `evaluate_routine_schedule_state` (delegating to `evaluate_appointment_schedule_state` in `appointments.py` when `plan.appointments` is non-empty and `not plan.route_stops`):
  - If the unit is already at `appt.location_id` within `[arrived_at, complete_dt]`, return `is_at_target_room=True` (`cue_kind="none"`).
  - Otherwise, if the earliest pending appointment is due (`overdue`) or within `UPCOMING_ROUTINE_WINDOW_MINUTES` (`30m`) of `dep_dt`, return the appointment cue ahead of any Routine stop (formatting `target_time` with date when on a different date than `now_dt`, e.g. `2094-11-15 20:00`).
- In `is_unit_eligible_for_excused_departure` (`lifecycle.py`) & `execute_excused_departure_step` (`orchestration.py`):
  - Allow eligibility when `plan` has `routine_entries` **or** `appointments` (and `not plan.route_stops`, `not is_plan_paused_in_party(plan)`), prioritizing overdue appointments over routine stops (`cue.is_appointment` -> target is `appt.location_id`).
  - Ensure `execute_excused_departure_step` steps off-scene cleanly toward the due appointment even when `routine_entries` is empty.

#### FR-3.2 Player-Party Companion Reminder Cue (`cognition_prompts.py`, `zone4_prompts.py`)
- When a character belongs to the Player's party (`USER_PARTY_MEMBER_ID in char_party.member_ids`) and their personal `character_state.movement_plan` has `appointments` (and `not route_stops`):
  - Evaluate `evaluate_appointment_schedule_state` on their personal plan at `char_party.location_id`.
  - If `cue.cue_kind in ("upcoming", "overdue")` and `not cue.is_at_target_room`:
    - Render a concise reminder in Phase 3 Cognition (`<routine_schedule>`) and Zone 4 (`<schedule_pressure>`):
      `Personal Appointment Reminder (traveling with {player_label}): {cue_summary} — Mention or remind {player_label} in dialogue if relevant, without autonomously leaving the party.`
    - Strictly **never** unlock `travel_intent = "excuse_self"` for player-party members.

#### FR-3.3 Branch-Safe Memory Persistence on Missed Appointment (`stage4_movement_gossip.py`, `stage5_memories_events_indexing.py`)
- Add `appointment_miss_memory_char_ids: set[str] = field(default_factory=set)` to `ClerkTurnContext` (`backend/app/engine/clerk/context.py`).
- In `stage4_movement_gossip.py`, inspect emitted `appointment_missed` `MovementEvent`s:
  - Resolve affected character IDs: `[ev.character_id]` for `unit_kind == "solo"`, or `party.member_ids` (excluding `"user"`) for `unit_kind == "party"`.
  - For each affected `cid`:
    - **Critical existing-shard hydration:** Because `stage0_dispatch.py` loads `ctx.raw_shards_by_char` **only** for `ctx.scene_characters`, if `cid not in ctx.raw_shards_by_char`, load `ctx.raw_shards_by_char[cid] = ctx.repo.get_raw_campaign_character_memories(ctx.campaign_id, cid)` before appending so existing memories across other branches are never overwritten!
    - Append a deduplicated `MemoryShard` (`id=f"mem_appt_miss_{cid}_{ctx.completed_turn.id}_{idx}"`, `origin="clerk_ephemeral"`, `significance="episodic"`, `emotional_weight=0.55`, `anchor_turn_id=ctx.completed_turn.id`, `created_at_depth=ctx.completed_turn.depth_index`, concise title/content naming location, scheduled time, and label).
    - Add `cid` to `ctx.appointment_miss_memory_char_ids`.
- In `stage5_memories_events_indexing.py:_process_character_memories_and_compaction`, union `modified_char_ids |= ctx.appointment_miss_memory_char_ids` so SQLite persistence (`aupdate_campaign_character_memories`) and vector indexing run for both co-present and off-screen characters cleanly.

---

### FR-4: Opt-In Phase 5 Clerk Dialogue Appointment Extraction (`auto_extract_appointments`)

Create **`backend/app/engine/appointment_extractor.py`** and register `PROMPT_KEY_APPOINTMENT_EXTRACTOR = "appointment_extractor_system"` + `DEFAULT_APPOINTMENT_EXTRACTOR_SYSTEM` across all prompt-governance files (`system_defaults.py`, `defaults.py`, `metadata.py`, `__init__.py`, `phase5_dispatch.py`, `clerk/{context,stage0_dispatch,pipeline}.py`, `phase5_clerk.py`, and `test_prompt_governance.py`). Register `app.engine.appointment_extractor` in `backend/tach.toml` (added to `app.engine.clerk` `depends_on`).

#### FR-4.1 Zero-Latency Deterministic Pre-Filter
In `stage4_movement_gossip.py`, invoke extraction **only** when ALL of the following hold:
1. `ctx.auto_extract_appointments_enabled` is `True` (populated in `stage0_dispatch.py` from `campaign.world_settings.auto_extract_appointments`).
2. `not ctx.is_narrator_turn` and `len(ctx.scene_characters) > 0` and `ctx.world_rec is not None`.
3. `is_world_clock_parseable(ctx.new_timestamp)` is `True`.
4. Deterministic linear text pre-filter `should_run_appointment_extractor(user_message, raw_prose, has_pending_appointments)` returns `True`:
   - Matches concrete time/date cues in `user_message` or `raw_prose`: clock times (`HH:MM`, `am/pm`, `o'clock`), named/day-relative cues (`tomorrow`, `tonight`, `this evening`, `next morning`, `next <weekday>`, `noon`, `midnight`, `dawn`, `dusk`), or explicit relative offsets (`in N hours/minutes/days`, `by <time>`); **OR**
   - Matches cancellation/reschedule cues (`cancel`, `call off`, `called off`, `postpone`, `reschedule`, `push back`, `rain check`, `can't make it`, `won't make it`, `forget the meeting`) **when** at least one co-present character (or their co-present NPC party) currently holds a pending appointment.

#### FR-4.2 Structured Extraction Schema, Strict Post-Validation & Offline Fallback
- Define `AppointmentExtractionOp(BaseModel)` & `AppointmentExtractionResult(BaseModel)` with `ConfigDict(json_schema_extra=...)` and pass explicit `required_properties` to `complete_structured` (per `AGENTS.md` Pydantic v2 rule):
  - `action: Literal["add", "reschedule", "cancel"]`
  - `target_kind: Literal["character", "party"]`
  - `target_id: str`
  - `existing_appointment_id: str | None`
  - `location_id: str | None`
  - `scheduled_arrival_at: str | None` (`YYYY-MM-DD HH:MM`)
  - `label: str | None`
  - `linger_minutes: int | None`
  - `grace_minutes: int | None`
  - `explicitly_agreed: bool`
- **Offline/No-Provider Fallback:** Deterministically return `AppointmentExtractionResult(operations=[])` (safe no-op when no LLM client/provider is configured; never fabricates appointments offline and never crashes).
- **Deterministic Post-Validation:**
  - Ignore any op where `explicitly_agreed` is `False` or `target_id` is not a co-present character / co-present NPC party.
  - For a character in the **player's party**, apply `"add"` / `"reschedule"` / `"cancel"` to their personal `character_state.movement_plan` (retaining `paused_in_player_party` status). For a member of a co-present **NPC party**, target the party when `target_kind == "party"` or their personal plan when `target_kind == "character"` (retaining `paused_in_npc_party`).
  - For `add` / `reschedule`:
    - Require `location_id` resolved against `allowed_locations` (strictly spoiler-filtered via `_resolve_allowed_routine_locations` in Player Mode).
    - Require valid `scheduled_arrival_at` strictly `> new_timestamp` and `<= new_timestamp + 30 days`.
    - Clamp `linger_minutes` (`0..1440`, default `30`) and `grace_minutes` (`15..180`, default `60`).
    - Reject duplicate timestamps on the target unit.
  - For `reschedule` / `cancel`: require `existing_appointment_id` matches an existing appointment on the target unit.
  - Apply mutations onto `ctx.updated_world_snapshot.parties` / `ctx.updated_states_by_char` / `tick_char_plans` (constructing an appointment-only `MovementPlan` if the unit had `None`, or setting `None` if the last appointment was canceled and `route_stops`/`routine_entries` are empty) and emit visible spoiler-masked `MovementEvent(kind="auto_extracted_appointment", ...)` + `party_event_delta.notes` summary.

---

### FR-5: Frontend UI, GM Talk & Settings Integration

1. **Pure Helper Module (`frontend/src/utils/appointmentHelpers.ts`, `<= 250 LOC`):**
   - `parseWorldTimestampParts(ts)` / `formatWorldTimestampParts(dateStr, hhmmStr)`
   - `computeQuickDateOptions(worldTimestamp)` (`Today`, `Tomorrow`, `+2d` ISO dates)
   - `sortAppointmentsChronologically`, `findDuplicateAppointmentTimestamps`, `isPastAppointmentTimestamp`
   - `APPOINTMENT_LINGER_PRESETS` (`Pass through` `0`, `15m`, `30m`, `1h`, `2h`) and `APPOINTMENT_GRACE_PRESETS` (`15m`, `30m`, `1h`, `2h`, `3h`)
   - `evaluateAppointmentDisplay` / `formatAppointmentStatusLabel` (used directly by `ScheduleStatusStrip.tsx`, `PartyPlanSummary.tsx`, `codexHelpers.ts`, and `LocationInspectorFooterSections.tsx` so `movementHelpers.ts` stays at `<= 1030 LOC` with **0 net LOC growth**!).

2. **`AppointmentsSection.tsx` (`frontend/src/components/party/AppointmentsSection.tsx`, `<= 380 LOC`):**
   - Placed **immediately above** the Routine section inside `ScheduleEditor.tsx` (below `ScheduleStatusStrip` and AI rationale).
   - Header: `CalendarCheck` / `Clock` icon, `Appointments` title, subtitle (`One-time dated meetings · preempt Routine when due`), **`+ New`** button (opens `MapLocationPickerModal` single-stop picker or adds entry), and **`Clear Appointments`** button.
   - Per-row compact controls:
     - Quick date chips (`Today`, `Tomorrow`, `+2d`) + `<input type="date">` + `HH:MM` input + past-date & duplicate-timestamp warnings.
     - `📍` Location pill opening `MapLocationPickerModal` (single-stop mode with Dijkstra ETA preview from `currentLocationId`), or `Hidden` badge when `SECRET_ROUTINE_LOCATION_SENTINEL` in Player Mode.
     - Activity `label` input (`placeholder="e.g. Meet at Docks"`).
     - `Linger` preset `<select>` and `Miss after` (`grace_minutes`) preset `<select>`.
     - Status badge (`On route`, `Lingering`, `Upcoming`, `Blocked`, `Scheduled`) + Delete button.
   - Custom-calendar notice when `!clockParseable` (`Appointments require a YYYY-MM-DD HH:MM world clock.`).
   - Works identically in persisted mode (`ScheduleEditor` Save/Discard bar tracks dirty state for `appointments`, sends `appointments` and `clear_appointments`) and `draftMode` (`AddCampaignCharacterModal`, `NpcPartiesSection` `+ Create NPC Party`). `NewCampaignModal` stays Routine-only.

3. **Status Summaries, Codex Helpers & Campaign Settings:**
   - Update `ScheduleStatusStrip.tsx`, `PartyPlanSummary.tsx`, `frontend/src/components/world/codexHelpers.ts`, and `frontend/src/components/map/drawer/LocationInspectorFooterSections.tsx` to display appointment badges/statuses cleanly via `appointmentHelpers.ts` (without modifying `movementHelpers.ts`'s LOC ceiling).
   - Update `WorldInspectorModal.tsx`, `useWorldInspectorState.ts`, `worldInspectorActions.ts`, and `WorldInspectorSettingsTab.tsx` to expose **"Auto-Extract Appointments from Dialogue"** (`auto_extract_appointments`) alongside `auto_extract_party_routines`.

4. **GM Talk (`schemas/gm.py`, `gm_talk/serialization.py`, `gm_tools/`, `gm_routes.py`, `frontend/src/components/chat/GmMovementProposalCard.tsx`):**
   - Extend `GmMovementPlanAction` with `"clear_appointments"`.
   - Extend `GmMovementPlanProposalDraft` (+ `normalized_for_confirmation()`) and `propose_movement_plan` tool schema (`definitions.py`) with `appointments: list[AppointmentEntry]`.
   - Update `get_movement_plans` & `_plan_has_secret_stops` (`movement_queries.py`), `_format_movement_plan_summary` (`gm_talk/serialization.py`), `propose_movement_plan` (`movement_proposals.py`), and `confirm_campaign_gm_movement_proposal` (`gm_routes.py`, including 403 guard on `SECRET_ROUTINE_LOCATION_SENTINEL` in `eff_draft.appointments`).
   - Update `mask_gm_movement_proposals_for_player` (`movement_queries.py`) to redact secret `appointments` in persisted proposal cards when GM Mode is Off.
   - Update `frontend/src/types/gm.ts` and `frontend/src/components/chat/GmMovementProposalCard.tsx` (staying well below `800 LOC`) to render/edit proposed `appointments` and `clear_appointments`.

---

### FR-6: Spoiler Masking, `.zcc` Remapping & Mechanics Catalog

- **`backend/app/engine/movement/masking.py`:**
  - `mask_movement_plan_for_player`: mask any `appt` whose `location_id not in non_secret_reachable_ids` to `location_id = SECRET_ROUTINE_LOCATION_SENTINEL`, `label = None`; clear `active_appointment_id` if pointing to a masked appointment; set `masked_reason = "Route currently blocked."` if `status_reason` references a hidden location.
  - `mask_movement_events_for_player`: handle `"appointment_completed"`, `"appointment_missed"`, and `"auto_extracted_appointment"` cleanly when `from_location_id` or `to_location_id` touches unrevealed secret nodes (redacting location IDs and producing generic spoiler-safe `note` text).
- **`backend/app/services/zcc/campaign_remap_core.py` & `campaign_remap_turns.py`:**
  - Remap `appointments[*].location_id` in `_remap_movement_plan_dict` (retaining plan whenever `remapped_appointments` is non-empty even if `route_stops` and `routine_entries` are empty) and clear `active_appointment_id` if that appointment's location was dropped.
  - Remap `appointments[*].location_id` in `_remap_gm_movement_proposals_json`.
- **`frontend/src/components/world/mechanics/mechanicsCatalog.ts`:**
  - Update `spatial-parties` and `gm-neuromancer` topics to explain Appointments, 3-layer precedence (`Route > Appointment > Routine`), linger & grace windows, missed-appointment memories, player-party reminders, and `auto_extract_appointments`, and run `npm --prefix frontend run mechanics:export`.
