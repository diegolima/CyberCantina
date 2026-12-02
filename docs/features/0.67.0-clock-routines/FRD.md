---
feature: clock-routines
epic: offscreen-movement-and-routines
github_issue: 3
target_version: 0.67.0
document_type: frd
status: completed
last_updated: 2026-12-02
---

# Feature Requirements Document (FRD)
## Clock-Driven Routines & Schedule Pressure

**Status:** Completed (`0.67.0`)  
**Epic:** [Off-Screen Movement & Routines](../../epics/offscreen-movement-and-routines.md)  
**GitHub Issue:** [#3](https://github.com/diegolima/CyberCantina/issues/3)  
**Depends On:**
- [v0.66.0 Deterministic Off-Screen Movement Engine](../0.66.0-offscreen-movement-engine/FRD.md)
- [v0.64.0 Starting Locations & Campaign Parties](../0.64.0-starting-locations-and-parties/FRD.md)
- [v0.37.0 First-Class Map Links](../0.37.0-first-class-map-links/FRD.md)
- [v0.36.0 Metric Spatial Edge Distances](../0.36.0-metric-spatial-distances/FRD.md)

**Explicit Non-Goals (Out of Scope for Feature #3):**
- World or Character template routine editors and quick-fill daily routine presets — routines are **strictly campaign-scoped** (`NewCampaignModal` Step 3 + live `PartyManagementModal`, persisted on turn snapshots and `.zcc` v2 campaigns).
- Autonomous LLM routine extraction on party formation, autonomous on-screen excused departures when overdue, and GM Talk routine mutation tools (deferred to **Feature #4** — [#4](https://github.com/diegolima/CyberCantina/issues/4)).
- Off-screen NPC-vs-NPC encounters, off-screen combat, or off-screen dialogue simulation.

---

## 1. Executive Summary & Problem Statement

### 1.1 Problem Statement
While CyberCantina (`v0.66.0`) moves off-screen NPC parties and solo NPCs along physical edges using elapsed turn minutes (`mode = "manual"`), characters cannot yet follow a daily clock schedule (e.g., open shop at `08:00`, visit Docks at `12:30`, return home at `20:00`). Without clock awareness:
- Characters cannot calculate when to depart ahead of time based on actual route travel minutes.
- Co-located NPCs held in scene past a scheduled commitment have no deterministic awareness of running late.
- Left-behind overdue NPCs cannot smartly decide whether to rush to a still-active stop or skip stale missed stops cleanly.

### 1.2 Proposed Solution
Extend the unified `MovementPlan` schema and pure-Python engine (`backend/app/engine/movement.py`) with **Mode 2 (`mode = "routine"`)**, strictly additive on existing `parties_json` and `character_states.movement_plan_json` persistence (zero SQLite DDL changes):
- **Parseable-Clock Unlock:** Enabled whenever a campaign world has a canonical `YYYY-MM-DD HH:MM` clock (`parse_world_timestamp` in `backend/app/engine/world_clock.py`). Custom-calendar worlds remain on Mode 1 (`manual`) with a clear explanation in the editor, and an active routine pauses gracefully (`status = "blocked"`) if a campaign clock ever becomes unparseable.
- **Chronological 1+ Daily Routine Cycle:** Supports 1+ stops (`target_time="HH:MM"`, `location_id`, optional `label`), auto-sorted `00:00`–`23:59` with unique `target_time` enforcement (`422` on duplicates). Allows saving tight overlaps (travel time > inter-stop gap) with a non-blocking editor warning, departing immediately upon arriving at the previous stop when already past the next departure time.
- **Travel-Time Departure & Smart Catch-Up:** Calculates `travel_minutes` via directed Dijkstra and anchors `scheduled_departure_at = scheduled_arrival_at - travel_minutes`. Enforces node-anchored `in_transit`, on-scene interception, midnight wraparound, multi-day fast-forwarding (when the player is outside the cycle), deleted-target `blocked` protection, and multi-stop smart catch-up.
- **Delay-on-Interaction, `<= 30m` Upcoming Reminders & Derived Objectives:** Holds co-located NPCs (`not in_transit`) past departure while deterministically injecting separate derived routine objectives and schedule-pressure cues (personal framing for solo NPCs with **zero `"party"` leakage**), preserving `PartyRecord.shared_goal` and `CharacterStateSnapshot.arc_objective`. Already standing in the target room stays silent until the next distinct stop approaches.
- **`NewCampaignModal` Step 3 & Complete Spoiler Boundary:** Adds optional solo and NPC party routine setup in Step 3 strictly bounded to the spoiler-safe spawn pool (`starting_location` + `is_character_starting_location`) with Turn 0 spawn authority; redacts unrevealed secret stops *and* their `label`s across Zone 4, Phase 3 Cognition, Player-Mode UI/APIs, SSE deltas, bookmarks, GM Talk, and GM Tools.

---

## 2. Core Invariants

1. **Zero-LLM Deterministic Clock-Routine Engine (Hard):**
   - All departure calculation, midnight wraparound, multi-day fast-forwarding, smart catch-up, delay tracking, upcoming reminders, and derived routine cues execute deterministically in pure Python (`backend/app/engine/movement.py` importing `app.engine.world_clock`, re-exporting `is_world_clock_parseable` / `parse_routine_world_timestamp` so `app.db`, `app.engine.parties`, and `app.routers.campaign_routes` obey `backend/tach.toml`) with zero LLM calls.

2. **Unified Party + Solo Representation Without `"Party"` Leakage (Hard):**
   - `PartyRecord` stays `min_length=2`. Mode 2 `MovementPlan` (`mode = "routine"`) attaches identically to both `PartyRecord.movement_plan` and `CharacterStateSnapshot.movement_plan`, ticked through `_MovementUnit`.
   - Solo NPC schedule-pressure cues, upcoming reminders, derived routine objectives, Live Inspector statuses, and Codex labels must never refer to a solo character as a party or party member.

3. **Additive Two-Mode Schema & Zero SQLite Migration (Hard):**
   - Preserve Mode 1 (`mode = "manual"`) untouched for non-clocked travel and custom-calendar worlds.
   - Mode 2 reuses existing `world_state_snapshots.parties_json` and `character_states.movement_plan_json` columns. Legacy JSON payloads without Mode 2 keys hydrate cleanly with defaults (`routine_entries = []`, `late_by_minutes = 0`, etc.).

4. **Chronological Ordering, Uniqueness & Tight-Overlap Semantics (Hard):**
   - Mode 2 requires `len(routine_entries) >= 1` (`max_length=48`). Single-entry routines act as a daily recurring appointment/return anchor; `2+` entries form a full daily loop.
   - `RoutineEntry.target_time` validates `00:00`–`23:59` and normalizes to zero-padded `HH:MM`. Duplicate `target_time` values in a unit's `routine_entries` are rejected (`422 Unprocessable Entity`).
   - Entries are deterministically sorted ascending by `(hour, minute)`.
   - Tight overlaps (computed shortest-path `travel_minutes` exceeding the interval between consecutive stops or between save time and the first stop) are permitted on save with a non-blocking editor warning, and at runtime trigger immediate departure once at/past `scheduled_departure_at`.

5. **Forward Creation Anchoring, Tight-First-Stop Semantics & Turn 0 Spawn Authority (Hard):**
   - On creation/update at timestamp `now_dt`, `scheduled_arrival_at` is anchored to the **earliest occurrence strictly after `now_dt`** across `routine_entries` (rolling `target_index` cleanly, across midnight onto `now_dt.date() + 1 day` if every stop time is `<= now_dt.time()`). Thus past-arrival stops (e.g., an `08:00` stop when it is `10:00`) never emit bogus retroactive lateness alarms on Turn 0 or right after saving.
   - If an *upcoming* first stop has `scheduled_arrival_at > now_dt` whose computed `departure_dt = scheduled_arrival_at - travel_minutes <= now_dt` (e.g., `18:00` saved at `17:50` with a `20m` walk), `evaluate_routine_schedule_state` and `build_movement_plan` treat it consistently: an off-screen unit departs on Turn 1, and a co-located unit accurately surfaces its travel deadline pressure toward `18:00`.
   - Turn 0 (`create_campaign`) keeps every solo NPC and NPC party anchored at its explicit Step 3 starting `location_id` (`in_transit = False`)—never auto-warping units before gameplay begins.

6. **Delay-on-Interaction, Upcoming (`<= 30m`) Window & Smart Catch-Up (Hard):**
   - **Silent When Already at Stop:** While co-located or off-screen *and* already physically at `routine_entries[target_index].location_id` (`not in_transit`), no upcoming/overdue objective or cue fires for that stop; evaluation looks forward to the next scheduled occurrence (the next daily stop whose `location_id` differs, or tomorrow if `len == 1`).
   - **Co-Located Hold (Clerk Non-Move Evaluation):** When a Mode 2 unit starts the turn co-located with the player (`start_player_location_id`) and stays with the player (`new_player_location_id == unit.current_location_id`), Phase 5 Clerk skips physical movement **but MUST still re-evaluate Mode 2 schedule/delay state against `new_world_timestamp`** so `status = "paused_on_scene"`, `delayed_*`, `late_by_minutes`, and multi-stop rollover update and persist cleanly even on zero-movement turns. Units that moved via `move_to_neighbor` / `follow_player` have their Mode 2 plan re-anchored inside `resolve_phase5_spatial_and_parties(..., world_timestamp=new_world_timestamp)`.
   - **Co-Located Upcoming Window (`0 < departure_delta <= 30m`):** Surface a gentle upcoming reminder and derived routine objective (`"<Label> at <Target> — due by HH:MM"` or `"Go to <Target> — due by HH:MM"`) in Phase 3 Cognition and Zone 4.
   - **Co-Located Delayed Hold (`now_dt > departure_dt`, `not in_transit`):** Hold the unit in place, populate `delayed_target_location_id`, `delayed_target_time`, `delayed_label`, `intended_departure_time`, and `late_by_minutes = floor((now_dt - departure_dt) / 60s)` (minimum `1` minute once strictly past `departure_dt`), and inject an escalated schedule-pressure cue (`"late by Xm..."`).
   - **Multi-Stop Rollover (While Held or Catching Up):** Whenever `now_dt` reaches or passes the *subsequent* stop's `departure_dt`, advance `target_index` and `scheduled_arrival_at` cleanly to the **latest due occurrence** (skipping superseded stale stops) so held cues and smart catch-up departures never reference obsolete stops.
   - **Smart Catch-Up After Player Leaves:** Once `start_location_id != unit.current_location_id`, immediately evaluate the rolled active stop: if inside a missed stop's slot (`now_dt >= active.departure_dt` and before the next stop's departure), depart immediately for that stop; stale stops already past the next stop's `departure_dt` are skipped cleanly.

7. **Goal Preservation (Hard):**
   - Mode 2 routines must **never** overwrite `PartyRecord.shared_goal` or `CharacterStateSnapshot.arc_objective`. Derived routine objectives and lateness cues render as separate auxiliary lines inside Phase 3 Cognition, Zone 4 (`render_zone4_party_and_movement_blocks`), Live Inspector, and Codex Current tab.

8. **Step 3 Spoiler-Safe Spawn Pool vs. Runtime Secret Boundary & Label Redaction (Hard):**
   - **`NewCampaignModal` Step 3 (`crud_and_state.py:create_campaign` + `repos/campaigns.py:create_campaign`):** Enabled ONLY when `parse_world_timestamp(world.global_rules.starting_timestamp) is not None` AND the spoiler-safe spawn pool (`{start_loc.id} | {l.id for l in world.locations if l.is_character_starting_location}`) has `>= 2` locations. Routine stop pickers expose **only** that spawn pool; server `create_campaign` validates **before invoking `generate_clerk_starting_placement` LLM generation** and raises `ForbiddenMovementPlanError` → **`403 Forbidden`** if any Step 3 routine stop falls outside that spawn pool, and `ValueError` → **`422 Unprocessable Entity`** if the clock is unparseable, `len(spawn_pool) < 2`, a solo routine is attached to a character assigned to a party, or `routine_entries` has duplicate times/unknown locations.
   - **Live Runtime Secret Boundary & Label Redaction:** Any `RoutineEntry` whose `location_id` (or `delayed_target_location_id`) is not in `non_secret_reachable_location_ids` when `not unlock_lore` is **secret-gated**:
     - `mask_movement_plan_for_player` redacts secret entries (`location_id = "__secret__"`, `label = None`), preserves `target_index` bounded to `len(masked_entries)` (never clobbering it via Mode 1's `target_location_ids`), redacts `status_reason` whenever any `routine_entries[*].location_id` is outside `non_secret_reachable_ids`, and clears `delayed_target_location_id = None` / `delayed_label = None` when `delayed_target_location_id` is secret while preserving neutral `delayed_target_time` / `intended_departure_time` / `late_by_minutes`.
     - Zone 4 and Phase 3 Cognition redact secret stops & labels even when co-located (`"<Character> needs to leave for an urgent engagement — due by HH:MM (running Xm late)"`), never exposing secret room names or user/GM-authored `label`s to prompts.
     - Frontend `movementHelpers.ts` and `MovementPlanEditor.tsx` explicitly treat `"__secret__"` as a redacted stop (rendering neutral `"Due HH:MM"` / `"Running late"` / `"In transit"` text, never showing raw `"__secret__"`, and excluding `"__secret__"` rows from editable dropdowns).
     - Enforcement spans `get_campaign_state_bundle`, `get_campaign_turn_delta` (SSE `phase5_complete`), `mask_turn_node_for_player` (bookmarks), `gm_talk.py`, and `gm_tools.py` (`get_campaign_entity`).

9. **Midnight Wraparound, Multi-Day Fast-Forward, Deleted Target & Unparseable Clock Fallback (Hard):**
   - `advance_all_offscreen_movements` accepts `prev_world_timestamp` and `new_world_timestamp` alongside `elapsed_minutes`.
   - Daily cycles wrap seamlessly across `23:59 -> 00:00` using concrete `datetime` occurrences rather than naive modulo arithmetic on raw `HH:MM`.
   - When off-screen elapsed time spans `>= 1440m` and `player_location_id` is not on any edge/stop of the routine cycle, skip whole `24h` periods before stepping the final `< 24h` window, bounded by `MIN_EFFECTIVE_LEG_MINUTES = 0.01` and `MAX_TICK_STEPS = 512`.
   - If `routine_entries[target_index].location_id not in valid_location_ids` (e.g., deleted mid-campaign via `PUT /map`), mark `status = "blocked"`, `in_transit = False`, `leg_elapsed_minutes = 0.0`, clear `delayed_*` / `late_by_minutes = 0`, and emit `MovementEvent(kind="blocked")`.
   - If `world_timestamp` becomes unparseable (`None` from `parse_world_timestamp`) while ticking a Mode 2 routine, pause cleanly without moving (`status = "blocked"`, `status_reason = "World clock does not support timed routines"`, `in_transit = False`, `leg_elapsed_minutes = 0.0`).

10. **Membership Transitions, `create_npc_party`, OOC/Map-Move Overrides & `.zcc` Compatibility (Hard):**
    - Inherits Feature #2 membership rules (`paused_in_player_party` on Your Party join + clock-re-anchored resume on leave, optional `inherit_leader_movement_plan` on NPC party creation, leader-transfer retention, `2 -> 1` split transfer, OOC disband clear).
    - `create_npc_party` supports both explicit Mode 2 `movement_plan` payloads (`mode`, `routine_entries`) and `inherit_leader_movement_plan=True` with Player-Mode validation of `raw_leader_plan.routine_entries[*].location_id` (`ForbiddenMovementPlanError` → `403`).
    - All relocation paths—OOC `override_character_location`, player OOC `override_campaign_location`, in-turn instant map-move (`turn_streaming.py` → `resolve_location_override_movement`), and `PATCH .../movement-plan`—thread the active leaf turn's `world_timestamp` (`reroute_movement_plan_after_relocation` bypasses Mode 1's `arrived and not loop` short-circuit for Mode 2), while Cognition & Zone 4 evaluate live against `parent_turn.world_snapshot.world_timestamp`.
    - `.zcc` v2 export/import (`zcc_campaign_io.py`) remaps `routine_entries[*].location_id` and `delayed_target_location_id`, returning `None` if a Mode 2 plan loses all valid `routine_entries` after remap and hydrating pre-Mode-2 archives cleanly.

---

## 3. Functional Requirements

### FR-1: Leaf Schemas (`backend/app/schemas/party.py` & `routers/campaign_routes/schemas_and_gate.py`)
1. Add **`RoutineEntry(BaseModel)`** in `backend/app/schemas/party.py`:
   - `target_time: str` — strictly validated `HH:MM` (`0 <= hour <= 23`, `0 <= minute <= 59`), normalized to zero-padded `f"{hour:02d}:{minute:02d}"`.
   - `location_id: str` — stripped non-empty string.
   - `label: str | None = Field(default=None, max_length=120)` — sanitized/stripped; empty string collapses to `None`.
2. Add **`StartingRoutineSpec(BaseModel)`** in `backend/app/schemas/party.py`:
   - `routine_entries: list[RoutineEntry] = Field(min_length=1, max_length=48)`
   - `unit_speed_modifier: float = Field(default=1.0, ge=0.25, le=10.0)`
   - `@model_validator` enforces unique `target_time` values (`ValueError`) and chronological ascending sort by `(hour, minute)`.
3. Extend **`StartingNpcPartySpec`** with `routine: StartingRoutineSpec | None = None`.
4. Extend **`MovementPlan`** cleanly (all new fields carry safe defaults for legacy JSON compatibility):
   - `routine_entries: list[RoutineEntry] = Field(default_factory=list, max_length=48)`
   - `scheduled_departure_at: str | None = None` (`YYYY-MM-DD HH:MM`)
   - `scheduled_arrival_at: str | None = None` (`YYYY-MM-DD HH:MM`)
   - `delayed_target_location_id: str | None = None`
   - `delayed_target_time: str | None = None` (`HH:MM`)
   - `delayed_label: str | None = None`
   - `intended_departure_time: str | None = None` (`HH:MM`)
   - `late_by_minutes: int = Field(default=0, ge=0)`
   - Update `_normalize_targets_and_state`:
     - When `mode == "routine"`: require `len(routine_entries) >= 1` (`422` via Pydantic if empty), reject duplicate `target_time` entries, sort chronologically, clamp `target_index` within `len(routine_entries)` (default `0`), keep `target_location_ids = []` and `loop = True`.
     - When `mode == "manual"`: clear `routine_entries` and Mode 2 schedule/delay fields (`scheduled_* = None`, `delayed_* = None`, `intended_departure_time = None`, `late_by_minutes = 0`).
5. Extend **`MovementPlanUpdateRequest`** (`schemas_and_gate.py`):
   - `mode: MovementPlanMode = "manual"`
   - `routine_entries: list[RoutineEntry] = Field(default_factory=list, max_length=48)`
   - `@model_validator`: when `not clear` and `mode == "routine"`, require `len(routine_entries) >= 1` and unique `target_time` values (sorted ascending).
6. Extend **`CampaignCreateRequest`** (`schemas_and_gate.py`):
   - `character_routines: dict[str, StartingRoutineSpec] | None = None`

### FR-2: Pure Clock-Routine Engine (`backend/app/engine/movement.py` & `backend/tach.toml`)
1. Register `"app.engine.world_clock"` in `app.engine.movement`'s `depends_on` in `backend/tach.toml` (acyclic: `world_clock` only depends on `app.schemas`) and expose `is_world_clock_parseable(ts)` / `parse_routine_world_timestamp(ts)` from `movement.py` so callers don't need new `tach.toml` edges.
2. Add pure schedule helpers in `movement.py`:
   - `_resolve_next_routine_occurrence(entries, now_dt, *, strictly_after: bool, preferred_index: int | None = None) -> tuple[int, datetime]`
   - `_evaluate_stop_schedule(current_location_id, entry, occurrence_dt, edges, ...) -> tuple[float, datetime, bool, list[str]]`
   - `evaluate_routine_schedule_state(...) -> RoutineCueState` (pure dataclass holding `cue_kind: Literal["none", "upcoming", "overdue"]`, `target_index`, `scheduled_arrival_at`, `scheduled_departure_at`, `intended_departure_time`, `target_location_id`, `target_time`, `label`, `late_by_minutes`, `approaching_minutes`, `is_at_target_room`, `is_secret_target`).
3. Extend `build_movement_plan(...)` with `world_timestamp: str | None = None` and `routine_entries: Sequence[RoutineEntry] = ()`:
   - Mode 2 rejects unparseable `world_timestamp` (`ValueError`).
   - Anchors initial `(target_index, scheduled_arrival_at)` strictly after `now_dt`, computes `scheduled_departure_at`, sets `waypoints`, marks `"paused_on_scene"` if co-located with player (evaluating `delayed_*` consistently if already within travel window) or `"dwelling"` if off-screen (`not in_transit`), or `"blocked"` if unreachable / missing node.
4. Implement `advance_routine_movement_plan(...)` called by `advance_movement_plan` & `advance_all_offscreen_movements(..., prev_world_timestamp=None, new_world_timestamp=None)`:
   - Handles unparseable `prev_world_timestamp` / `new_world_timestamp` by pausing safely (`status = "blocked"`).
   - **Co-located Hold & Delay Update:** When `not in_transit` and co-located with the player across the turn (`id in skip_party_ids/skip_character_ids` OR `loc == new_player_location_id`), never advance spatially, **still evaluate Mode 2 schedule/delay state against `new_world_timestamp`** and return updated `MovementPlan` whenever delay/index fields changed.
   - **Player Interception & Resume:** Once the player leaves (`start_player_location_id != unit.current_location_id`), resume immediately with **smart catch-up** (roll past stale stops whose subsequent stop's `departure_dt <= new_dt`; depart immediately for the active missed stop if still inside its slot, or dwell until `scheduled_departure_at` if in advance).
   - **Multi-Day Fast-Forward + Stepping:** For `elapsed >= 1440m` where `player_location_id` does not touch any edge or stop of the routine cycle, advance the baseline day to `new_dt.date() - 1 day` cleanly before stepping chronologically through remaining occurrences under `MAX_TICK_STEPS = 512`.
   - **Deleted Target & Arrival Transitions:** Deleted `target_location_id` transitions to `blocked` clearing `delayed_*`. Upon reaching `routine_entries[target_index].location_id`, immediately advance `target_index = (target_index + 1) % len(entries)` and `scheduled_arrival_at`; if `scheduled_departure_at <= arrival_clock`, continue departing immediately with remaining turn minutes.
5. Extend `reroute_movement_plan_after_relocation(...)` with `world_timestamp: str | None = None`:
   - For Mode 2: bypass Mode 1's `if plan.status == "arrived" and not plan.loop` short-circuit; recompute `waypoints`, `scheduled_departure_at`, `scheduled_arrival_at`, and clear/re-evaluate `delayed_*` against `world_timestamp` (`blocked` gracefully if `world_timestamp` is unparseable).
6. Extend `mask_movement_plan_for_player(...)` for Mode 2:
   - Map `routine_entries`: if `non_secret_reachable_ids is not None` and `entry.location_id not in non_secret_reachable_ids`, replace with `entry.model_copy(update={"location_id": "__secret__", "label": None})`.
   - Preserve `target_index` clamped to `len(masked_entries) - 1` (not overwritten by `len(filtered_targets) == 0`).
   - Mask `delayed_target_location_id = None` and `delayed_label = None` if `delayed_target_location_id` is secret; redact `status_reason` if any `routine_entries[*].location_id` is secret.

### FR-3: Turn 0 Creation, Phase 5 Clerk, Lifecycle & OOC Overrides
1. **`create_campaign` (`backend/app/routers/campaign_routes/crud_and_state.py` & `backend/app/db/repos/campaigns.py`):**
   - Validate `character_routines` and `starting_npc_parties[*].routine` **in `crud_and_state.py` before `generate_clerk_starting_placement` (L178)** AND inside `repo.create_campaign`: enforce parseable `world.global_rules.starting_timestamp`, `len(spawn_pool) >= 2`, strict spawn-pool membership (`ForbiddenMovementPlanError` → `403`), and solo-vs-party exclusivity (`ValueError` → `422` in `crud_and_state.py`). Catch `ForbiddenMovementPlanError` (`403`) on `repo.create_campaign` as well.
   - Attach anchored Turn 0 Mode 2 plans (`in_transit = False`) onto `root_parties` and `char_states_to_insert`.
2. **Phase 5 Clerk (`backend/app/engine/clerk/pipeline.py`):**
   - Pass `prev_world_timestamp = parent_turn.world_snapshot.world_timestamp` and `new_world_timestamp` to `advance_all_offscreen_movements`, and thread `world_timestamp = new_world_timestamp` into `resolve_phase5_spatial_and_parties` (so units moving via `move_to_neighbor` / `follow_player` or splitting/leaving parties re-anchor Mode 2 cleanly).
   - Allow `advance_all_offscreen_movements` to update delay-only Mode 2 states for co-located units in `pre_on_scene_*` that stayed at `new_location_id` (excluding units that moved via `move_to_neighbor`), persisting via `updated_states_by_char[cid].model_copy(update=...)`.
3. **Membership Transitions, Map-Move & OOC Overrides (`parties.py`, `campaign_spatial.py`, `turn_streaming.py`, `crud_and_state.py`):**
   - Thread `world_timestamp` through all 11 `reroute_movement_plan_after_relocation` sites (`parties.py` 9 sites including `resolve_location_override_movement`, `campaign_spatial.py` `override_character_location` & `create_npc_party`).
   - Update `create_npc_party` & `_validate_and_build_movement_plan` for Mode 2 `routine_entries`, parseable clock `422` guard, and `inherit_leader_movement_plan` Player-Mode `403` check over `raw_leader_plan.routine_entries`.
   - Update `PATCH .../parties/{id}/movement-plan` and `PATCH .../characters/{id}/movement-plan` in `crud_and_state.py` + `campaign_spatial.py` to accept `mode` and `routine_entries` and validate parseable clock (`422` when custom calendar).
   - Ensure `override_campaign_location` and `turn_streaming.py` map-move refresh Mode 2 delay fields immediately when landing on a unit's room.

### FR-4: Zone 4, Phase 3 Cognition, GM Talk & GM Tools
1. Extend `render_cognition_party_context(...)` and `render_zone4_party_and_movement_blocks(...)` (`backend/app/engine/parties.py`, plumbed from `runner.py`, `turn_streaming.py`, `assembler.py`, `zone4_ephemeral.py`) with optional `character_states` (on Zone 4), `world_timestamp`, `world_edges`, `location_names`, and `non_secret_reachable_location_ids`:
   - Keep `shared_goal` and `arc_objective` completely intact.
   - Evaluate live Mode 2 status against `parent_turn.world_snapshot.world_timestamp`:
     - Silent when already at target room.
     - `0 < departure_delta <= 30m`: `"Derived Schedule Objective: <Label at Target / Go to Target> — due by HH:MM (~departing in Xm)."`
     - Overdue (`now_dt > departure_dt`, `not in_transit`): `"Schedule Pressure: Running Xm late for <Label at Target / Target> (due by HH:MM, should have left at HH:MM)."`
   - Solo NPC phrasing uses `"Your schedule:"` / `"<Name>'s schedule:"` with zero `"party"` wording; unrevealed secret stops and `label`s redact to `"an urgent engagement"`.
2. Update `backend/app/engine/gm_talk.py` (`_format_character_detail` & off-screen travel block) and `backend/app/engine/gm_tools.py` (`get_campaign_entity`) for Mode 2 stops, next departure/lateness telemetry in GM Mode, and clean `mask_movement_plan_for_player` delegation in Player Mode.

### FR-5: Server-Side Spoiler Masking & `.zcc` v2
1. Ensure `_filter_turns_secret_movement_state` in `turns.py` (`get_campaign_state_bundle`, `get_campaign_turn_delta`, and `mask_turn_node_for_player` for bookmark responses) preserves Mode 2 masking (`__secret__` + stripped `label` + preserved `target_index` + redacted `delayed_*` / `status_reason`).
2. Update `_remap_movement_plan_dict` in `backend/app/services/zcc_campaign_io.py` to remap `routine_entries[*].location_id` (returning `None` if a Mode 2 plan has zero valid entries left after remap) and `delayed_target_location_id` (clearing `delayed_*` if unmapped), while preserving backward compatibility for legacy `.zcc` archives.

### FR-6: Frontend `MovementPlanEditor` & `NewCampaignModal` Step 3
1. Update TypeScript contracts in `frontend/src/types/{party,turn,index}.ts` (`RoutineEntry`, `StartingRoutineSpec`, Mode 2 `MovementPlan` & `MovementPlanUpdatePayload`, `CampaignCreateRequest.character_routines`, `StartingNpcPartySpec.routine`) and `frontend/src/api/campaigns.ts`.
2. Add pure TypeScript helpers in `frontend/src/utils/movementHelpers.ts`:
   - `parseWorldTimestamp(str): Date | null`, `isWorldClockParseable(str): boolean`, `isSecretRoutineLocationId(id)` (`id === "__secret__"`).
   - `detectRoutineOverlapWarnings(entries, unitSpeed, startLocId, edges, overrides)` using pure client-side shortest-path Dijkstra.
   - `evaluateRoutineSchedulePreview(plan, currentLocationId, worldTimestamp, edges, locNameById, allowedLocationIds)` returning clean Mode 2 `Here` pill descriptors and `Elsewhere` labels (redacting secret/`"__secret__"` destinations to neutral text).
   - Update `formatTransitStatusLabel(plan, locNameById, allowedLocationIds, worldTimestamp?)` and `buildUnitMovementOverlays(...)` (computing Mode 2 shortest-path cycle segments + transit markers cleanly).
3. Upgrade `frontend/src/components/party/MovementPlanEditor.tsx`:
   - Mode toggle (`Manual Waypoints` vs `Daily Clock Routine`) with optional `worldTimestamp?: string | null`; lock Mode 2 with a clear explanation when clock is unparseable.
   - Chronological `HH:MM` + destination + optional `Label` rows, duplicate-time guard, `"__secret__"` redacted-stop filtering & notice (never emitting invalid `"__secret__"` IDs on save), non-blocking tight-overlap warning banner, speed, and link overrides.
4. Upgrade `frontend/src/components/NewCampaignModal.tsx` & `newCampaignHelpers.ts`:
   - Step 3: when `isWorldClockParseable(selectedWorld.global_rules.starting_timestamp)` AND `availableSpawnLocations.length >= 2`, allow optional Daily Routine setup per NPC Party and per Solo Off-Screen Character using `availableSpawnLocations` only, pruning stale routine drafts on world/character/party/spawn changes.

### FR-7: `PartyManagementModal`, Live Inspector, Codex & GM Map
1. **`PartyManagementModal.tsx`:** Thread optional `worldTimestamp` from `App.tsx`; display chronological routine stops and upcoming/overdue badges cleanly (zero `"party"` wording on solo cards).
2. **`LiveInspector.tsx` & `CharacterRow.tsx`:**
   - Add optional `schedulePill?: { label: string; tone: "upcoming" | "overdue"; title?: string } | null` on `CharacterRow.tsx`: rendered on co-present (`isPresent`) rows only when `<= 30m` upcoming (`"Due HH:MM"`) or overdue (`"Late Xm · HH:MM"`), staying hidden when already in the target room.
   - `Elsewhere (N)`: Mode 2 transit or `"Due <Target> · HH:MM"` (`"Due HH:MM"` when masked).
3. **Codex Current Tab (`frontend/src/components/world/codexHelpers.ts`, `CodexCharacterDetail.tsx`, `CampaignCharacterStateTab.tsx`):** Compute `schedulePill` / redacted Mode 2 schedule summary from `bundle.current_world_snapshot.world_timestamp` & `bundle.visible_edges` and render alongside `arc_objective` (strictly masked when `!unlockLore`).
4. **GM Map (`SpatialTopologyCanvas.tsx`, `MapDetailsDrawer.tsx`, `movementHelpers.ts`):** Render GM-Mode-only Mode 2 dashed routine loops via `buildUnitMovementOverlays` and match `ov.plan.routine_entries?.some(e => e.location_id === selectedLocation.id)` in `MapDetailsDrawer.tsx` (`L2727`) with optional `worldTimestamp`. Omit all off-screen map overlays in Player Mode.

### FR-8: In-App Mechanics & User Documentation Sync
1. Update `spatial-parties` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and run `npm --prefix frontend run mechanics:export`.
2. Update `../cybercantina-wiki` (`Playing-Directing-and-Mechanics.md`, `Live-Inspector-Map-and-Timeline.md`, `First-Campaign-and-Interface-Tour.md`) and `docs/epics/offscreen-movement-and-routines.md` **at merge time**.
