---
feature: appointment-lifecycle-and-attendees
target_version: 0.121.0
document_type: architecture
status: completed
last_updated: 2026-12-11
---

# Architecture — Appointment Lifecycle & Attendees

## 1. Module Layout & Dependency Direction

```mermaid
flowchart TD
    schemas["app.schemas.party (AppointmentEntry, AppointmentAttendee, MovementPlan)"]
    trace["movement/appointment_trace.py (TraceSegment, collectors, interval math)"]
    lifecycle["movement/appointment_lifecycle.py (Pass 2 state machine, outcomes)"]
    appts["movement/appointments.py (Pass 1 travel + occupancy hold)"]
    ra["movement/routine_advancement.py"]
    adv["movement/advancement.py"]
    pb["movement/plan_builder.py (preserve ongoing + suspended route)"]
    mask["movement/masking.py (redact hidden attendees + events)"]
    orch["movement/orchestration.py (+ two-pass entrypoint)"]
    cues["parties/appointment_cues.py (waiting / ongoing cues)"]
    groups["db/repos/campaign_spatial/appointment_groups.py (mirroring, route override, end now)"]
    hist["db/repos/appointment_history.py"]
    outcomes["clerk/appointment_outcomes.py (memories, CARE, history rows)"]
    ext["appointment_extractor.py (+ end op, meeting_with)"]

    schemas --> trace --> appts --> ra --> adv --> pb --> orch
    schemas --> mask --> orch
    trace --> lifecycle --> orch
    lifecycle --> cues
    orch --> outcomes
    ext --> outcomes
    groups --> hist
```

- `app.engine.movement` stays CARE-free (`tach`: it depends only on `world_clock` and `schemas`). All CARE and memory work happens in `app.engine.clerk` (which already depends on `affective_engine`).
- New intra-package order: `routing → appointment_trace → appointments → routines → routine_advancement → advancement → plan_builder → appointment_lifecycle → orchestration`.

---

## 2. Data Model

```mermaid
classDiagram
    class AppointmentEntry {
      id
      scheduled_arrival_at
      location_id
      label
      linger_minutes >= 15
      grace_minutes (15..linger)
      meeting_with: AppointmentAttendee[]
      status: pending|ongoing_partial|ongoing
      group_id
      arrived_at
      started_at
      attended_ids: str[]
      separated_since_at
      end_requested_at
      end_request_reason
      meeting_with_hidden: bool
    }
    class AppointmentAttendee {
      kind: player|character|party
      id
      fallback_member_ids: str[]
      key()
    }
    class MovementPlan {
      appointments: AppointmentEntry[]
      active_appointment_id
      route_suspended_by_appointment_id
    }
    MovementPlan "1" --> "*" AppointmentEntry
    AppointmentEntry "1" --> "*" AppointmentAttendee
```

Derived windows (pure helpers in `appointment_trace.py`; `DEFAULT_APPOINTMENT_GRACE_MINUTES = 30` matching `DEFAULT_APPOINTMENT_LINGER_MINUTES = 30`):

| Name | Formula |
|---|---|
| `start_window_at` | `scheduled − 15m` |
| `miss_at` | `scheduled + grace_minutes` |
| `end_at` | `scheduled + linger_minutes` |

---

## 3. State Machine

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> ongoing: window open, owner at venue, all attendees present (or none listed)
    pending --> ongoing_partial: window open, owner at venue, some attendees present
    ongoing_partial --> ongoing: all attendee keys in attended_ids
    pending --> missed: t > miss_at, never started
    ongoing --> completed: end_at / separation 15m / explicit / manual / route override
    ongoing_partial --> completed: end_at / separation 15m / explicit / manual / route override
    completed --> [*]: archived to campaign_appointment_history
    missed --> [*]: archived to campaign_appointment_history
```

Terminal outcome record (`AppointmentOutcome`, an engine dataclass that is not persisted on the plan):
`unit_kind, unit_id, appointment (frozen copy), outcome: completed|missed, subtype: scheduled_end|separation|explicit_end|manual_end|route_override|missed_no_arrival|missed_stood_up|missed_location_deleted, terminal_at, present_owner_char_ids, attended_keys, no_show_keys, observers`.

---

## 4. Two-Pass Off-Screen Reconciliation

```mermaid
sequenceDiagram
    participant S4B as Clerk Stage 4B
    participant O as orchestration
    participant P1 as Pass 1 (tick)
    participant P2 as Pass 2 (lifecycle)
    participant X as extractor (+end)
    participant OC as appointment_outcomes

    S4B->>O: advance_all_offscreen_movements_with_appointments()
    O->>P1: tick parties, solos (trace collectors for relevant units)
    P1-->>O: locations, plans, movement events, traces
    O->>P2: reconcile_appointment_lifecycles(traces, player trace, plans)
    P2-->>O: updated plans, lifecycle events, outcomes, release requests
    O->>P1: RELEASE replay (<= 1 per unit) from release_dt to new_ts
    O-->>S4B: OffscreenAdvanceResult
    S4B->>X: on-scene extraction / end check (pre-filtered)
    X-->>S4B: end requests (finalized immediately) and add/reschedule/cancel
    S4B->>OC: process outcomes (memories, CARE, history rows)
```

### 4.1 Pass 1 changes (occupancy semantics)
For the earliest *provisionally live* appointment at `cur_clock`:
- **Provisionally finished:** skip it in Pass 1 (no removal) when `end_requested_at` is set, when `arrived_at` is set and `cur_clock ≥ end_at`, or when `arrived_at` is unset and `cur_clock > miss_at`.
- **At venue (pending or ongoing):** record `arrived_at` if it is unset and `cur_clock ≤ miss_at`, then hold until `min(end_at, eff_end_dt)`. This is *optimistic*: it assumes the meeting happens, and Pass 2 releases the unit early if it doesn't.
- **`ongoing*` away from the venue** (relocated together): hold at the current location until `min(end_at, eff_end_dt)`. No travel toward the venue.
- **`route_suspended_by_appointment_id` set:** `advance_movement_plan` short-circuits to the hold path, and the Route state is untouched.
- Travel, departure lookahead, blocked handling, and mid-transit expiry are unchanged (they already work off `miss_at`).
- Pass 1 emits only movement events (`moved`, `in_transit`, `arrived_*`, `blocked`, `rerouted`). Lifecycle events come from Pass 2.

### 4.2 Location traces
```text
TraceSegment(location_id: str | None, travel_group: str | None, from_dt, to_dt)
```
- **Ticked units:** `_RoutineTickState` / `_DirectTickState` append segments whenever `loc` or `in_transit` changes (through an optional `trace_sink`). `_DirectTickState` derives time as `start_dt + (elapsed − remaining)`.
- **Untouched units:** a single constant segment using `start_char_locations[cid]` (pre-turn locations captured in `stage4_movement_gossip.py` before `resolved_end_locs` overwrites `offscreen_input_states`, so Pass 2 sees actual pre-turn → post-turn movement).
- **NPC party members:** inherit the party trace (`travel_group = party_id`).
- **Player:** at `start_player_location_id` over `(−∞, prev_ts]`, in transit (`travel_group="player"`) over `(prev_ts, new_ts)`, at `new_player_location_id` from `new_ts`. When the player didn't move, it is one constant segment.
- **Followers (`player_follower_char_ids`):** player-party members and non-party escorts who moved with the player from `start_player_location_id` to `new_player_location_id` share the player trace and `travel_group="player"`.
- **Entrypoint inputs:** `advance_all_offscreen_movements_with_appointments` accepts `start_char_locations: Mapping[str, str]` and `player_follower_char_ids: set[str]` explicitly.
- **Co-location predicate:** same non-null `location_id`, or both in transit with the same non-null `travel_group`.

### 4.3 Pass 2 algorithm (per active entry, chronological)
1. Clip the evaluation window to `[max(prev_ts, start_window_at), min(new_ts, end_at)]`. Respect existing `started_at`, `attended_ids`, and `separated_since_at` carried over from earlier turns.
   - Party attendee presence (D1): the party's own trace when it exists; otherwise present whenever **any** `fallback_member_ids` member (excluding the owner) is present.
2. If `location_id` was deleted, the outcome is `missed_location_deleted` at `prev_ts`.
3. **If pending:** find the earliest `t₀` in the window where the owner is at the venue (not in transit) and at least one attendee is present (or `meeting_with` is empty).
   - For route-active owners, only `t₀ = new_ts` is considered (D4).
   - If `t₀ ≤ miss_at`, set `started_at = t₀`, add the present keys to `attended_ids`, and set the status to `ongoing` or `ongoing_partial`. Emit `appointment_started` or `appointment_partial_started`.
   - If no `t₀` is found and `new_ts > miss_at`, the outcome is `missed` at `miss_at`: `missed_stood_up` if `arrived_at` is set, otherwise `missed_no_arrival`. When the owner was held at the venue past `miss_at`, also emit a `RELEASE(miss_at)`.
4. **If ongoing\*:**
   - Sweep segment boundaries after `started_at`. Add attendees co-located with the owner, or arrived at the venue inside `[start_window_at, end_at]`, to `attended_ids`. Promote to `ongoing` when all keys have attended (`appointment_promoted`).
   - Track `separated_since_at`: set it when zero attendees are co-located, clear it on rejoin.
   - The terminal time is the earliest of `end_requested_at`, `separated_since_at + 15m`, and `end_at`, provided it is `≤ new_ts`.
   - On termination, emit `appointment_completed` (or `appointment_ended_early`) and emit `RELEASE(terminal_at)` when `terminal_at < new_ts`.
5. **Group propagation:** an `end_requested_at` on any entry in a group is copied to every entry with that `group_id` before step 4 runs.
6. **Archive & post-Pass 2 unpause:** remove the entry from the plan, clear `active_appointment_id` / `route_suspended_by_appointment_id` when they point at it, and normalize the plan to `None` when no layers remain (keeping paused-in-party statuses). `_unpause_plan_after_player_exit` runs **after** Pass 2 (not during Pass 1 skip handling) and skips unpausing while any appointment is `ongoing*`.

### 4.4 Known simplification (documented non-goal)
A `RELEASE` replay changes one unit's trace after `release_dt`. Pass 2 is not re-run against the replayed trace within the same turn, so for example a released unit wandering into another pending appointment's venue later in the same skip is only picked up on the next turn. The replay is bounded to one per unit per turn so the turn stays deterministic and terminates.

---

## 5. Persistence

### 5.1 DDL (`schema.sql` + `m0008_appointment_history.py`)
```sql
CREATE TABLE IF NOT EXISTS campaign_appointment_history (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    created_at_turn_id TEXT NOT NULL,
    unit_kind TEXT NOT NULL CHECK(unit_kind IN ('solo', 'party')),
    unit_id TEXT NOT NULL,
    appointment_id TEXT NOT NULL,
    group_id TEXT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('completed', 'missed')),
    outcome_subtype TEXT NOT NULL,
    location_id TEXT NOT NULL,
    scheduled_arrival_at TEXT NOT NULL,
    terminal_at TEXT NOT NULL,
    started_at TEXT NULL,
    appointment_json TEXT NOT NULL CHECK(json_valid(appointment_json)),
    attended_keys_json TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(attended_keys_json)),
    no_show_keys_json TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(no_show_keys_json)),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_appt_history_campaign_turn
    ON campaign_appointment_history(campaign_id, created_at_turn_id);
CREATE INDEX IF NOT EXISTS idx_appt_history_unit
    ON campaign_appointment_history(campaign_id, unit_id, terminal_at);
```

### 5.2 Write path
- `appointment_outcomes.py` builds the rows into `ctx.appointment_history_rows`.
- Stage 5 upserts them (`INSERT … ON CONFLICT(id) DO UPDATE`) **atomically inside `ctx.repo.update_turn_post_clerk(...)`** (`backend/app/db/repos/turns/post_clerk.py`) in the same SQLite transaction as turn state.
- Row ID: `ah_` + `sha256(campaign|turn|unit|appointment)[:16]`.

### 5.3 Lifecycle hooks
- `episodes_and_rollback.py` and `subtree_delete.py` delete rows whose `created_at_turn_id` is in the removed set.
- Campaign `.zcc` export includes the rows (D5). Because `_remap_party_dict` preserves `party.id` verbatim (never inserting it into `id_remap`), import remaps `created_at_turn_id` and `location_id` (dropping rows whose turn wasn't imported), remaps `unit_id` only when `unit_kind == "solo"` (keeping `"party"` verbatim), remaps `character:<old_id>` tokens in `attended_keys_json` / `no_show_keys_json` (keeping `"player"` and `"party:<id>"` verbatim), and remaps `kind == "character"` and `fallback_member_ids` (keeping `"user"`) inside `appointment_json`.

---

## 6. Clerk Stage 4B Ordering (post-change)

```text
advance_movements_routines_and_gossip(ctx):
  1. OffscreenAdvanceResult = advance_all_offscreen_movements_with_appointments(...)   # Pass 1 + Pass 2 + RELEASE
  2. _extract_auto_routines_for_new_parties(...)                                       # unchanged
  3. _sync_touched_character_movement_states(...)                                      # unchanged
  4. _extract_dialogue_appointments_and_end_requests(...)                              # end check always-on (pre-filtered)
  5. finalize_requested_appointment_ends(...)  # propagates end_requested_at across group_id (incl. off-screen units) -> extra AppointmentOutcomes at new_ts
  6. process_appointment_outcomes(ctx, outcomes)                                       # memories + CARE + history rows
  7. _record_missed_appointment_memories(...)                                          # kept for missed_no_arrival (owner-only)
  8. gossip (unchanged)
```

`process_appointment_outcomes` uses `ctx.char_deltas` (Stage 4A) for the double-jeopardy check. It hydrates off-screen observer snapshots and adds their IDs to `ctx.appointment_miss_memory_char_ids`, which Stage 5 already unions into `modified_char_ids`.
