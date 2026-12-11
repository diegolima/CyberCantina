---
feature: appointment-lifecycle-and-attendees
target_version: TBD
document_type: frd
status: approved
last_updated: 2026-12-11
---

# Feature Requirements Document (FRD)
## Appointment Lifecycle & Attendees (`meeting_with`, Ongoing Statuses, Route Suspension & No-Show Consequences)

**Status:** Approved 2026-12-11 (design and decisions D1–D6 settled; see [REVIEW §Settled Decisions](./REVIEW.md)). Implementation not started.
**Builds On:** [Character & Party Appointments](../0.91.0-character-appointments/FRD.md) (`v0.91.0`), [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md) (completed), [CARE Affective Engine](../../../backend/app/engine/affective/)
**Companion Docs:** [ARCHITECTURE.md](./ARCHITECTURE.md) · [REVIEW.md](./REVIEW.md) · [PLAN.md](./PLAN.md)

---

## 1. Problem Statement

`v0.91.0` appointments model *"be at location X at time T, linger L minutes"*. Two shortcomings show up in play:

1. **Arriving alone counts as completing the appointment.** An NPC who arrives at the Docks and waits through the linger window gets `appointment_completed` even if the person they came to meet never showed up. Nothing in the appointment says *who* it is with, so being stood up has no consequence.
2. **Moving rooms mid-meeting reads as running late.** Once an NPC has arrived (`arrived_at` set), cue evaluation (`evaluate_appointment_schedule_state`) and the UI (`evaluateAppointmentDisplay`) still compare `current_location_id` against `appt.location_id`. If the NPC meets the player at the Docks and they walk to the backroom together, the NPC shows `Appt Xm late` and may even get `excuse_self` back to the empty Docks.

Related gaps:
- A pre-existing patrol Route keeps pulling an NPC away while they are mid-meeting.
- Completed and missed appointments are deleted outright, which leaves no audit trail for debugging and nothing for future features to refer back to.

---

## 2. Goals & Non-Goals

### Goals
1. **`meeting_with` attendees:** an optional list on every appointment. It can mix the **player** (canonical `"user"`, shown with the active persona's name), **characters**, and **parties** (dynamic `party_id` with a member snapshot to fall back on).
2. **Deterministic lifecycle:** active statuses `pending` → `ongoing_partial` ⇄ `ongoing`, and terminal outcomes `completed` / `missed`. All of these are driven by the movement engine and are safe across long time skips and off-screen ticks.
3. **Hard wall-clock windows:** `start_window_at = scheduled − 15m`, `miss_at = scheduled + grace`, `end_at = scheduled + linger`, with `15 ≤ grace ≤ linger`.
4. **Suspension & unbinding while ongoing:** routines and pre-existing Routes are suspended. The owner is no longer tied to `appt.location_id` (no `Appt late`, no `excuse_self`) as long as they stay with the attendees. A 15-minute separation grace applies when attendees leave them.
5. **Reciprocal mirroring:** a linked appointment (shared `group_id`) is created on each NPC or NPC-party attendee, so they also travel to the venue and pause their own routines.
6. **Early end:** an always-available, pre-filtered on-scene Clerk check for explicit wrap-ups, plus a manual **End now** action. Saving a new Route also ends an ongoing appointment.
7. **No-show consequences:** for `ongoing_partial` completions and stood-up `missed` appointments, present NPC participants get an ephemeral memory plus a deterministic CARE relational event (`apply_gottman_relational_event`) toward each no-show.
8. **Branch-safe history:** terminal appointments are archived to a new `campaign_appointment_history` table. It is hidden from the UI in v1 but queryable, exported in `.zcc`, and cleaned up on rollback.
9. **End-to-end coverage:** Schedule UI, GM Talk, the Dialogue Extractor, Phase 3 Cognition / Zone 4 cues, Player-Mode masking, `.zcc` remapping, `mechanicsCatalog.ts`, and the wiki.

### Non-Goals
- A UI for browsing appointment history (the data is stored but not shown).
- Recurring appointments with attendees. Routines remain attendee-free.
- Arbitrary persona IDs as targets. Only the campaign's single active persona (`"user"`) can be an attendee.
- Cascading re-reconciliation chains within one long time skip (see [ARCHITECTURE.md §4.4](./ARCHITECTURE.md)).
- Appointments on non-Gregorian world clocks (unchanged from `v0.91.0`).
- Treating companions in the player's party as autonomous walk-outs (unchanged; they get reminder cues only).

---

## 3. Functional Requirements

### FR-1: Schema (`backend/app/schemas/party.py`, `frontend/src/types/party.ts`)

#### FR-1.1 `AppointmentAttendee`
- `kind: Literal["player", "character", "party"]`
- `id: str`. Forced to `"user"` when `kind == "player"`. Otherwise it must be a non-empty character or party ID.
- `fallback_member_ids: list[str] = []` (max 16). Used only when `kind == "party"`. It is a snapshot of the party's `member_ids` at creation or edit time, with the appointment owner excluded. It may include `"user"`.
- Derived `key` property: `"player"`, `"character:<id>"`, or `"party:<id>"`. Attendance tracking uses these keys.

#### FR-1.2 `AppointmentEntry` extensions
| Field | Type | Notes |
|---|---|---|
| `meeting_with` | `list[AppointmentAttendee]` (max 8) | Empty means a solo appointment. Duplicate keys are deduped. |
| `status` | `Literal["pending", "ongoing_partial", "ongoing"] = "pending"` | Only active statuses live on the plan. |
| `group_id` | `str \| None` | Links mirrored entries. Format: `apptgrp_<hex8>`. |
| `started_at` | `str \| None` | Canonical timestamp of the first `pending → ongoing*` transition. |
| `attended_ids` | `list[str]` | Cumulative attendee keys seen co-located during the active window. |
| `separated_since_at` | `str \| None` | Set when all attendees separate from an ongoing owner. Cleared when someone rejoins. |
| `end_requested_at` | `str \| None` | Set by explicit/manual end or a Route override. Finalized by the next reconciliation. |
| `end_request_reason` | `Literal["explicit_end", "manual_end", "route_override"] \| None` | |
| `meeting_with_hidden` | `bool = False` | Runtime display-only flag set by Player-Mode masking when the appointment's venue is secret and `meeting_with` is redacted to `[]`. Never persisted as `True`. |
| `arrived_at` | *(existing)* | Meaning narrows to *"owner first reached the venue at or before `miss_at`"*. Used to detect being stood up. |

#### FR-1.3 Timing constants & validation
- `MIN_APPOINTMENT_LINGER_MINUTES = 15` (was effectively `0`). `MAX_APPOINTMENT_LINGER_MINUTES = 1440` (unchanged).
- `DEFAULT_APPOINTMENT_GRACE_MINUTES = 30` (lowered from `60`, matching `DEFAULT_APPOINTMENT_LINGER_MINUTES = 30` so default-constructed `AppointmentEntry` instances satisfy `15 ≤ grace_minutes ≤ linger_minutes` on both backend `schemas/party.py` and frontend `utils/appointmentHelpers.ts`).
- `APPOINTMENT_EARLY_START_MINUTES = 15`. `APPOINTMENT_SEPARATION_GRACE_MINUTES = 15`.
- Write-path invariant: `MIN_APPOINTMENT_GRACE_MINUTES (15) ≤ grace_minutes ≤ linger_minutes`.
- **Legacy-safe load:** a `model_validator(mode="before")` clamps `linger_minutes < 15 → 15` and `grace_minutes > linger_minutes → linger_minutes` *before* field constraints run, so `v0.91.0` snapshots stored in `character_states.movement_plan_json` and `world_snapshot.parties` never fail to deserialize.
- New write-path validation (API, GM confirm, extractor, mirroring), **never** applied on load: within a single unit, appointment windows `[start_window_at, end_at)` must not overlap (ignoring entries whose `end_requested_at` is already set, since ending entries awaiting next turn's archival must not block new appointments).
- **Locked fields while ongoing (settled D2):** once an entry is `ongoing_partial` or `ongoing`, `scheduled_arrival_at`, `location_id`, `meeting_with`, `linger_minutes`, and `grace_minutes` are rejected on write with a curated `400`. Only `label` stays editable. **End now** and **delete** are allowed, and deleting an ongoing entry is treated exactly like **End now** (`end_request_reason = "manual_end"`), so no-show processing still runs.
- Self-reference rejection: `meeting_with` may not contain the owner's own character ID or the owner party's own ID.
- `meeting_with` character and party IDs must reference current campaign participants or parties on write.
- **HTTP error contract:** write-path rejections (locked ongoing fields, overlapping windows, self-reference, unknown attendee, mirror target overlap) must raise `DomainBadRequestError` (from `app.errors`, returning HTTP `400` with a curated `detail` through `campaign_error_boundary`, not raw `ValueError` which `campaign_error_boundary(..., value_error_status=422)` translates into a generic `422`).

#### FR-1.4 `MovementPlan` extension
- `route_suspended_by_appointment_id: str | None = None`. Set by reconciliation when an appointment becomes ongoing while `route_stops` is non-empty. Cleared when that appointment is archived, or when any new `route_stops` are written.
- `_normalize_targets_and_state` must **not** clear `active_appointment_id` / `route_suspended_by_appointment_id` while the referenced appointment is `ongoing*`, even when `route_stops` is non-empty.

#### FR-1.5 `MovementEventKind` additions
`appointment_started`, `appointment_partial_started`, `appointment_promoted`, `appointment_ended_early`. The existing `appointment_completed` / `appointment_missed` are kept.

---

### FR-2: Lifecycle & Two-Pass Reconciliation (`backend/app/engine/movement/`)

Full algorithm: [ARCHITECTURE.md §3–§4](./ARCHITECTURE.md).

#### FR-2.1 State machine (evaluated at world time `t`)
- **Presence (pending):** the owner is at `appt.location_id` and not `in_transit`. An attendee is present when it is at `appt.location_id` (not `in_transit`).
- **Presence (ongoing\*):** an attendee is present when co-located with the owner's *current* location, which lets everyone relocate together. Units travelling together (same `travel_group`, e.g. both following the player or members of one NPC party) count as co-located while in transit.
- **Attendance credit:** an attendee key joins `attended_ids` the first time it is present by either rule above, *or* when it reaches `appt.location_id` within `[start_window_at, end_at]` even after the owner has left (it honoured the commitment, so it is never treated as a no-show).
- **Party attendee presence:** the party exists, is at the location, and is not `in_transit`. If the party no longer exists, it counts as present when **any** `fallback_member_ids` member (excluding the owner) is present *(settled **D1**)*. Any `meeting_with` character ID no longer present in `character_states` (e.g., removed from the campaign) is gracefully treated as absent without crashing.
- `pending → ongoing`: `start_window_at ≤ t ≤ miss_at`, owner present, and (`meeting_with` is empty OR all attendees are present).
- `pending → ongoing_partial`: same window, owner present, `meeting_with` is non-empty, and at least one but not all attendees are present.
- `ongoing_partial → ongoing`: every attendee key ∈ `attended_ids` (cumulative, so a latecomer who leaves early still counts).
- `pending → missed`: `t > miss_at` and the appointment never started. Subtype `missed_stood_up` applies when `arrived_at` is set, otherwise `missed_no_arrival`. A deleted location gives `missed_location_deleted`.
- `ongoing* → completed`, with `end_reason ∈`
  - `scheduled_end` (`t ≥ end_at`)
  - `separation` (`separated_since_at + 15m ≤ t`; only when `meeting_with` is non-empty)
  - `explicit_end` (Clerk early-end)
  - `manual_end` (**End now**)
  - `route_override` (a new Route was saved)
- **Group propagation:** `explicit_end` / `manual_end` / `route_override` on any mirrored entry ends every entry sharing its `group_id`. `scheduled_end` and `separation` are evaluated per entry.

#### FR-2.2 Pass 1 — movement with appointment occupancy
- Appointment travel and departure lookahead are unchanged (`Route > Pending Appointment > Routine`).
- After reaching the venue, the owner **holds there until `end_at`**, for both pending and solo appointments. A pending owner no longer abandons the venue mid-tick at `miss_at`; status decisions move to Pass 2.
- A unit whose plan has an `ongoing*` appointment (or a non-null `route_suspended_by_appointment_id`) is **held** where it is. Routines and Routes do not advance until `end_at`, `end_requested_at`, or turn end, whichever comes first.
- Entries with `end_requested_at` set are skipped from the start of the tick.
- Pass 1 **never** emits appointment lifecycle events and **never** removes appointment entries. Pass 2 owns both.
- Each ticked unit records a turn-local **location trace** (`list[TraceSegment(location_id | None, travel_group | None, from_dt, to_dt)]`, where `location_id=None` means in transit), but only for appointment-relevant units (owners with active entries plus their expanded attendees), through an optional collector, so existing signatures and return tuples stay unchanged.

#### FR-2.3 Pass 2 — `reconcile_appointment_lifecycles(...)`
- Runs once, after **all** units (parties, solo NPCs, on-scene skipped units, and members paused in a party) have finished Pass 1. This removes the iteration-order race where co-arrivals get falsely marked missed.
- Builds traces for units that weren't ticked: they stay constant over `[prev_ts, new_ts]`. Party members inherit their party's trace, and companions in the player's party inherit the player's.
- **Player trace (conservative):** the player is treated as at `start_player_location_id` until `prev_ts` and at `new_player_location_id` from `new_ts`. In other words they *depart* at turn start and *arrive* at turn end.
- Walks each appointment's window chronologically using interval intersection. It derives `started_at`, `attended_ids`, `separated_since_at`, and the terminal outcome and time.
- Emits lifecycle `MovementEvent`s and returns `AppointmentOutcome` records (terminal outcomes plus the no-show attribution) to the Clerk.
- **Route-active owners (settled D4):** while a unit is executing an active Route, its pending appointment's start condition is evaluated **only at `new_ts`** (end-of-turn position, matching `v0.91.0` semantics). This avoids retroactively freezing a unit mid-Route.
- **Corrective `RELEASE` replay** (bounded to one per unit per turn): when Pass 1 optimistically held a unit at the venue (or in a meeting) but Pass 2 ends the appointment before `new_ts` (missed after waiting, separation, or a requested end), Pass 1 is re-run for that unit from the release time to `new_ts` with the archived entry removed.
- Replaces `reconcile_held_plan_appointments` / `reconcile_route_appointments_after_tick`. Keep thin compatibility aliases for test seams.
- `_unpause_plan_after_player_exit` runs **after** Pass 2 (never before) and must not unpause or reroute a unit while an appointment is `ongoing*` (including during the 15-minute separation grace).

#### FR-2.4 Orchestration API
- Add `advance_all_offscreen_movements_with_appointments(...) -> OffscreenAdvanceResult`. The result is a dataclass with `parties`, `char_plans`, `moved_char_locations`, `events`, and `appointment_outcomes`.
- Keep `advance_all_offscreen_movements(...)` as a facade that returns the existing 4-tuple, so tests and callers keep working.

---

### FR-3: Route Suspension & Precedence
1. `Active Route > Pending Appointment > Baseline Routine` still governs **travel**.
2. When an appointment becomes `ongoing*` while `route_stops` is non-empty, set `route_suspended_by_appointment_id`. The Route resumes from its current `target_index` once the appointment is archived.
3. Writing **new or edited** `route_stops` (Schedule UI, GM Talk confirm, `/party`-driven plans, add-character spec) while any appointment is `ongoing*` sets `end_requested_at = now` with `end_request_reason = "route_override"` on that appointment, and on its mirrored group. It also clears `route_suspended_by_appointment_id`, so the new Route takes control on the next tick.
4. **`clear=True` / `clear_appointments=True` semantics:** on `update_character_movement_plan` / `update_party_movement_plan`, pending appointments are removed (propagating group deletions per D3); any `ongoing*` appointments are **not** silently deleted—they are converted to group-wide `end_requested_at = now, end_request_reason = "manual_end"` (D2) and retained on the plan until next turn's archival (while clearing `route_stops` / `routine_entries` as requested).

---

### FR-4: Reciprocal Mirroring (`backend/app/db/repos/campaign_spatial/appointment_groups.py`)
1. `MovementPlanUpdateRequest` and `GmMovementPlanProposalDraft` gain `mirror_to_attendees: bool = True`. The Schedule UI toggle defaults **ON** when `meeting_with` contains an NPC or an NPC party. Dialogue-extracted appointments always mirror.
2. Mirroring creates an entry on each NPC character and NPC-party attendee, in the same SQLite transaction as the owner's save:
   - same `group_id`, `scheduled_arrival_at`, `location_id`, `label`, `linger_minutes`, `grace_minutes`
   - `meeting_with` = owner + the other attendees, minus the mirror's own unit
   - Targets without a plan get an appointment-only plan. Members of an NPC party and companions in the player's party get the entry on their *personal* plan, which keeps its paused status.
3. **Propagation:** time, location, label, linger, and grace edits on any grouped entry apply to every group member. Editing `meeting_with` adds mirrors for newly added NPC attendees and removes mirrors for removed ones. This is the supported way to drop a single participant.
4. **Group deletion (settled D3):** deleting or cancelling any member of a group deletes or cancels **every** entry sharing its `group_id`, because they are one shared commitment.
   - Pending group: all entries are removed. Cancellations are not archived to history and have no no-show consequences, same as `v0.91.0` cancels.
   - Ongoing group: deleting is treated as **End now** for the whole group (D2), so it is finalized and archived as `completed / manual_end` on the next turn.
5. If a mirror target has an overlapping window, the whole save is rejected with a curated `400` naming the target. No partial writes.
6. **Player Mode:** mirroring never writes hidden or secret appointments. Mirrors of an appointment whose venue is hidden are only created when lore is unlocked.

---

### FR-5: Early End
1. **Manual End now:** `MovementPlanUpdateRequest.end_appointment_id: str | None`. `MovementPlanUpdateRequest` allows standalone `{ end_appointment_id: "<id>" }` requests without requiring other layers. It sets `end_requested_at` (current leaf world timestamp) and `end_request_reason = "manual_end"` on that entry and its group. The next turn finalizes it. Because world time does not advance between turns, the outcome is identical.
2. **On-scene Clerk check (always available, independent of `auto_extract_appointments`):**
   - **Gate:** non-narrator turn, parseable clock, at least one co-present unit with an `ongoing*` appointment, and a deterministic linear farewell/wrap-up pre-filter (`should_run_appointment_end_check`: e.g. *goodbye, farewell, gotta go, I should go, let's wrap, that's all for now, until next time, take care, head out, call it a night, we're done here*). Zero LLM calls on turns that don't pass.
   - Shares one structured call with dialogue extraction whenever both are eligible. `AppointmentExtractionOp.op` gains `"end"`.
   - **End-only mode:** when `auto_extract_appointments` is off, any `add` / `reschedule` / `cancel` ops are discarded during post-validation.
   - The end-op instructions are injected in the **user** prompt block (`Ongoing Appointments:` section), so customized `appointment_extractor_system` prompts still work and the prompt-governance key counts stay the same.
   - An `end` op is accepted only when `explicitly_agreed` is true and `appointment_id` matches an `ongoing*` entry on a co-present unit. It sets `end_requested_at = new_timestamp`, `reason = "explicit_end"`, propagates `end_requested_at` / `end_request_reason` to **all** members sharing `group_id` (including off-screen characters/parties loaded from turn state), and is **finalized in the same Phase 5 pass** (before no-show processing), so the meeting ends on the turn it was wrapped up.
   - **Offline / no provider:** deterministic no-op. Manual End now still works.

---

### FR-6: No-Show Memories & CARE Relational Events (`backend/app/engine/clerk/appointment_outcomes.py`)
1. **Triggers:** an `ongoing_partial` entry reaches a terminal `completed` outcome with absent attendees, or an entry ends `missed_stood_up` (owner waited at the venue and nobody came).
2. **No-show targets:** `meeting_with` keys not in `attended_ids`, expanded to CARE relation keys:
   - player → `"user"`
   - character → its ID
   - party → current `member_ids` if the party exists, otherwise `fallback_member_ids`. Under D1, a disbanded party counts as attended if any fallback member was present, so its members are only targets when **none** of them attended.
3. **Observers:** non-player participants who were present.
   - The owner's character, or the owner party's member characters.
   - Attended character attendees.
   - Members of attended parties.
   - For `missed_stood_up`, the owner side only.
   - An observer is never its own target.
4. **Dedup:** once per `(observer_id, target_id, completed_turn.id)` across all entries in the turn, including mirrored groups.
5. **Memory:** an `origin="clerk_ephemeral"` `MemoryShard` per `(observer, target)`, deterministic ID `mem_appt_noshow_<observer>_<turn>_<sha8(target)>`, `significance="commitment"`, title *"<Target> missed our meeting at <Venue>"*. When the venue is not in `non_secret_reachable_ids` (computed via `_resolve_allowed_routine_locations(ctx)`, unrestricted when `ctx.gm_unlocked_spatial` is true), *"a private venue"* is used instead. Off-screen observers get their existing shards hydrated before appending (same pattern as `_record_missed_appointment_memories`).
6. **CARE (magnitudes settled D6):** a deterministic `RelationalEventSpec` is applied through `apply_gottman_relational_event` to the observer's edge toward each target:
   - partial no-show: `warmth=mild_neg, trust=mild_neg, respect=none, grievance=slighted`
   - stood up: `warmth=mild_neg, trust=mild_neg, respect=mild_neg, grievance=slighted`
   - `note="Missed scheduled meeting at <venue>"`
   Temperament, rapport, and Gottman thresholds produce character-specific magnitudes. `materialize_snapshot_with_care` automatically projects non-empty `edge.episodic_note` into `relationship_notes[target]`.
7. **Double-jeopardy guard:** skip the CARE shift (but still write the memory) when the Stage 4A `ctx.char_deltas[observer].relational_events` already contains a canonical event toward that target this turn.
8. **Runs after Stage 4B** (movement and Pass 2). Off-screen observer snapshots are hydrated from `prev_states_by_char` / `completed_turn.character_states`, re-materialized with `materialize_snapshot_with_care`, and written to `ctx.updated_states_by_char` so Stage 5 persists them.

---

### FR-7: Branch-Safe History (`campaign_appointment_history`)
1. A new numbered migration `m0008_appointment_history` plus `schema.sql` DDL ([ARCHITECTURE.md §5](./ARCHITECTURE.md)). Rows are anchored by `created_at_turn_id`.
2. Rows have deterministic IDs (`ah_<sha16(campaign|turn|unit|appointment)>`) and use upsert, so re-running Phase 5 for the same turn is idempotent.
3. Branch-filtered reads (branch path turn IDs). Rows are deleted in `episodes_and_rollback.py` and `subtree_delete.py` alongside the other `created_at_turn_id` tables.
4. Campaign `.zcc` export/import includes the rows (settled D5), remapping turn, character, and location IDs (dropping rows whose `created_at_turn_id` was not imported). Because `_remap_party_dict` preserves `party.id` verbatim rather than inserting it into `id_remap`, `unit_id` is remapped only when `unit_kind == "solo"` (kept verbatim for `"party"`), and `character:<old_id>` tokens inside `attended_keys_json` / `no_show_keys_json` are remapped while `"player"` and `"party:<id>"` are preserved verbatim.
5. No UI in v1. A repository read method (`list_campaign_appointment_history(campaign_id, *, unit_id=None, limit=…)`) is available for debugging and future features.

---

### FR-8: Prompt Cues — Phase 3 Cognition & Zone 4 (`backend/app/engine/parties/appointment_cues.py`)
| Situation | Cue |
|---|---|
| Pending, at the venue, waiting | `Waiting at <Venue> for <Names> (scheduled HH:MM; gives up at HH:MM).` |
| `ongoing` | `In an ongoing meeting with <Names> until HH:MM — routine paused; staying together is natural.` |
| `ongoing_partial` | `In a meeting with <Present> until HH:MM; still expecting <Absent>.` |
| Companion in the player's party, mirrored entry pending | Existing reminder cue, now naming the attendees |
| Companion in the player's party, ongoing | `Meeting with <Names> in progress (until HH:MM).` |

- While any appointment is `ongoing*`, `is_unit_eligible_for_excused_departure` returns `False`, and overdue/late cues are suppressed.
- Entries with `end_requested_at is not None` are treated as **ending/inactive** in Phase 3 Cognition, Zone 4, `is_unit_eligible_for_excused_departure`, `is_unit_eligible_for_armed_route_departure`, `evaluate_appointment_schedule_state`, and `_sync_routine_hold_plan` (so a new Route with `depart_next_turn=True` or a manual End now never produces conflicting *"staying together"* + *"exit now"* prompts).
- Attendee names are HTML-escaped. The player is shown with the persona label.
- When the venue is secret, attendee names are omitted (*"someone"*), consistent with how secret locations are redacted.

---

### FR-9: Frontend (`AppointmentsSection.tsx`, new `AppointmentAttendeesPicker.tsx`, `appointmentHelpers.ts`)
1. **Per-row attendees:** a chip picker for Player (persona name), characters (campaign participants), and parties (with a member preview). Uses chip semantics (no comma-joined inputs). Includes the **Mirror to invited NPCs** toggle. `ScheduleEditorProps` (and its 4 production mount sites: `CampaignCharacterScheduleTab.tsx`, `SoloCharactersSection.tsx` via `MovementPlanEditor.tsx`, `NpcPartiesSection.tsx` inline + create-party draft, and `AddCampaignCharacterModal.tsx`) plus `GmMovementProposalCard` / `GmTalkDrawer.tsx` receive attendee options (`participants`, `parties`, `personaName`).
2. **Status badges:** `Scheduled`, `Waiting`, `Ongoing`, `Ongoing (partial)`, `Ending…` (when `end_requested_at` is set). An **End now** button appears on `ongoing*` rows (`--accent-amber`, not rose). Masked entries with `meeting_with_hidden === true` display a compact hidden-attendees badge.
   - On `ongoing*` rows, the date, time, location, attendee, linger, and grace controls are read-only (D2). Deleting such a row asks for confirmation as *"End this meeting now?"*.
   - Deleting a grouped row shows a hint that the appointment is removed for every participant (D3).
3. **Presets:** the linger `0m` option is removed. Grace presets are filtered to `≤ linger`. Inline validation covers overlapping windows and self-reference.
4. `evaluateAppointmentDisplay` / `formatAppointmentStatusLabel` are status-aware. They never show `Appt late` / `Overdue` while `ongoing*`, and they show *"In meeting with …"* labels.
5. **`movementHelpers.ts` gets 0 net LOC growth** (it is at its grandfathered cap). All new logic goes in `appointmentHelpers.ts` or new helper modules.
6. **GM Talk:** `GmMovementProposalCard.tsx` renders `meeting_with` and the mirror flag through a small extracted component.

---

### FR-10: GM Talk & Dialogue Extractor
- `propose_movement_plan` tool schema: `appointments[*].meeting_with` and `mirror_to_attendees`. `get_movement_plans` and `_format_movement_plan_summary` serialize attendees and statuses.
- `confirm_campaign_gm_movement_proposal` routes through the same mirroring and route-override helpers.
- `AppointmentExtractionOp` gains `meeting_with: list[str]` (attendee tokens: `"user"`, a character ID, or `party:<id>`), with all properties required in the JSON schema. Post-validation resolves the tokens against co-present units and known participants. Dialogue-created appointments default to the agreeing co-present participants, and auto-mirror only onto **co-present** NPC / NPC-party attendees (never absent NPCs merely mentioned in conversation).

---

### FR-11: Masking, `.zcc` & Mechanics Catalog
- `mask_movement_plan_for_player` and `mask_gm_movement_proposals_for_player` redact `meeting_with` (replacing it with `[]` and setting `meeting_with_hidden: true`) and clear `route_suspended_by_appointment_id` whenever the appointment's location is masked. New lifecycle events are masked like the existing appointment events.
- `_remap_movement_plan_dict` and `_remap_gm_movement_proposals_json` remap `kind == "character"` attendee IDs and `party` `fallback_member_ids` via `id_remap` (preserving `"user"` and dropping unimported character IDs), while keeping `kind == "player"` and `kind == "party"` IDs verbatim (`party.id` is preserved verbatim by `_remap_party_dict` and is not in `id_remap`; validate `party.id` only against observed imported party IDs if pruning, never dropping it for absence from `id_remap`).
- `mechanicsCatalog.ts`: update `spatial-parties` (attendees, statuses, windows, suspension, mirroring, End now) and `care-dyadic-bonds` (no-show relational events), then run `mechanics:export` / `mechanics:check`.

---

## 4. Acceptance Criteria (Summary)
1. Two off-screen NPCs with mirrored appointments who arrive at the venue on the same turn both become `ongoing`, regardless of tick order.
2. An NPC waiting at the venue with nobody arriving is archived as `missed_stood_up` at `miss_at`, gets a no-show memory and CARE event toward each attendee, and resumes its routine from `miss_at`, including across 8-hour skips.
3. Player and NPC meet and then walk together to another room: no `Appt late`, no `excuse_self`, and the status stays `ongoing` until `end_at`.
4. The player walks out alone: the appointment completes with `end_reason="separation"` 15 minutes later.
5. A patrol Route resumes after the meeting. Saving a new Route mid-meeting ends the appointment (`route_override`).
6. `ongoing_partial` promotes to `ongoing` when the latecomer arrives, and a latecomer who leaves early is not penalized.
7. Legacy `v0.91.0` snapshots with `linger_minutes=0` load without errors.
8. Rolling back a turn removes its history rows. Re-running Phase 5 creates no duplicates.
9. All required backend/frontend checks, code budgets, and architecture docs pass.
