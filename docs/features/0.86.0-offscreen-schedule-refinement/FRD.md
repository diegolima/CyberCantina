---
feature: offscreen-schedule-refinement
target_version: 0.86.0
document_type: frd
status: completed
last_updated: 2026-12-05
---

# Feature Requirements Document (FRD)
## Off-Screen Schedule Refinement (Layered Routine + Route, Party Lifecycle, Dossier Tab & Map Location Picker)

**Status:** Completed (`v0.86.0`)  
**Builds On:** [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md) (`v0.64.0`–`v0.68.0`)

---

## 1. Problem Statement

The off-screen movement and routine foundation (`v0.64.0`–`v0.68.0`) gives NPCs and NPC parties deterministic graph navigation, clock-driven daily routines, excused departures, and GM Talk tools. However, day-to-day authoring and management currently suffer from four UX and functional gaps:

1. **Solo character schedules are buried:** Individual NPC movement plans live inside a collapsed **Solo Characters** accordion inside `PartyManagementModal`, rather than in the character's own dossier where players naturally inspect a character's live state, inventory, and memories.
2. **Routes and Routines are mutually exclusive (`mode == "manual" | "routine"`):** Switching a unit onto a one-off errand wipes its recurring `routine_entries`, and switching back to a routine wipes its route. Moreover, manual routes support only a single global `dwell_minutes` rather than per-stop linger durations or per-stop activity labels, and routines lack day-of-week recurrence (`Every Day`, `Weekdays`, `Weekends`, `Sundays`, custom days).
3. **NPC party membership destroys personal schedules:** Joining the player's party pauses a solo character's plan (`paused_in_player_party`), whereas belonging to an NPC party causes `create_npc_party` (`parties_and_plans.py`), `advance_all_offscreen_movements` (`orchestration.py`), `resolve_location_override_movement` (`parties/overrides.py`), `resolve_phase5_spatial_and_parties` (`parties/reconciliation.py`), and `override_character_location` (`campaign_spatial/overrides.py`) to wipe `movement_plan = None`. Leaving or disbanding an NPC party never restores the character's original personal schedule.
4. **Flat `<select>` location pickers break down on multi-level maps:** Choosing destinations in large hierarchical worlds (`District → Building → Floor → Room`) via dropdowns obscures spatial context, distance/travel time, and homonymous room names.

---

## 2. Goals & Non-Goals

### Goals
1. **Layered `MovementPlan` (Baseline Routine + Active Route Override):** Allow every solo character and NPC party to hold *both* a persistent weekday-aware **Routine** and an optional ordered **Route** (with per-stop `label` and `linger_minutes`, plus route-level `loop` and one-click `Clear Route`). Active Routes take precedence over Routines and hand back via **smart catch-up** once the final stop and its linger complete.
2. **Weekday Recurrence on Gregorian Clocks:** Extend `RoutineEntry` with `days_of_week` (`Every Day`, `Weekdays`, `Weekends`, single weekdays, or custom `M T W T F S S` masks), validating `(target_time, day_of_week)` non-overlap inline while preserving full backward compatibility with legacy daily routines and custom-calendar worlds.
3. **Non-Destructive Party Schedule Lifecycle:** Preserve and pause personal schedules (`paused_in_player_party` / `paused_in_npc_party`) across *both* Player and NPC parties, keep them editable in the Character Dossier with a clear warning banner and quick-link to Party Management, and automatically resume them when the character leaves or the party disbands.
4. **Unified `Schedule` Tab & Shared Editor:** Add a `Schedule` tab to the `Live` row in `CodexCharacterDetail`, reuse the exact same `ScheduleEditor` inside `PartyManagementModal` for NPC parties, and slim `Solo Characters` in `PartyManagementModal` down to a compact overview with a **`Manage Schedule →`** jump into the character's dossier.
5. **Specialized Map Location Picker (Single-Stop & Multi-Stop):** Replace Routine/Route location `<select>` dropdowns in active campaign surfaces with a lightweight Map Picker modal reusing `SpatialTopologyCanvas` and ranked cross-depth live search (`mapSearch.ts`), supporting click-to-drill containers, single-stop Dijkstra path/ETA preview + confirm, and sequential multi-stop picking (`1 → 2 → 3`) for Routes.
6. **End-to-End Sync:** Propagate the layered Routine + Route model, weekday recurrence, and Map Picker across `RoutineStopsEditor` (`NewCampaignModal`, `GmMovementProposalCard`), `AddCampaignCharacterModal`, GM Talk tools (`get_movement_plans`, `propose_movement_plan`), Clerk AI Suggest (`routine_extractor.py`), `.zcc` import/export, Player-Mode masking, and `mechanicsCatalog.ts`.

### Non-Goals
- Multiple simultaneously queued named Routes (`Route A → Route B → Route C`); one active Route with ordered stops (plus per-stop linger) handles multi-leg journeys cleanly without `From` drift or two-level nesting ambiguity.
- Autonomous excused departures on active Routes (`travel_intent = "excuse_self"` stays strictly Routine-only; active Routes pause while co-located with the player).
- Separate "Pause Route" toggle (one-click `Clear Route` removes the override cleanly).
- Opening the full Map Picker before Turn 0 inside `NewCampaignModal` (pre-campaign placement must stay restricted to `is_starting_location` + `is_character_starting_location` dropdowns to prevent world-topology spoilers).

---

## 3. Functional Requirements

### FR-1: Layered `MovementPlan` Schema & API Update Semantics

#### FR-1.1 Weekday-Aware `RoutineEntry` (`backend/app/schemas/party.py`, `frontend/src/types/party.ts`)
- Extend `RoutineEntry` with:
  ```python
  days_of_week: list[int] | None = None  # 0=Monday .. 6=Sunday; None == Every Day
  ```
- Normalization (`@model_validator(mode="after")`):
  - If `days_of_week` is provided, validate every integer is in `0..6`, sort and deduplicate.
  - Normalize empty or full 7-day `[0, 1, 2, 3, 4, 5, 6]` lists to `None` (canonical `Every Day`) so legacy snapshots and newly created `Every Day` entries serialize identically.
- Overlap validation (`_sort_and_validate_routine_entries` — single canonical source shared with `MovementPlanUpdateRequest`):
  - Expand `days_of_week or [0, 1, 2, 3, 4, 5, 6]` into a 7-day set per entry.
  - Reject any two entries whose `target_time` (`HH:MM`) matches AND whose day sets intersect (e.g., `10:00` on `Weekdays` + `10:00` on `Sundays` is valid; `10:00` on `Every Day` + `10:00` on `Sundays` raises `ValueError`).
  - Sort deterministically by `(hour, minute, min(days_or_0))`.

#### FR-1.2 Per-Stop `RouteStop`, Coexisting Tracks & Update Contract
- Add leaf schema `RouteStop(BaseModel)`:
  - `location_id: str` (non-empty)
  - `label: str | None = Field(default=None, max_length=120)` (sanitized single-line via `sanitize_character_markup` / whitespace normalization)
  - `linger_minutes: int = Field(default=0, ge=0, le=MAX_DWELL_MINUTES)` (`0..10080`)
- Extend `MovementPlan`:
  - Add `route_stops: list[RouteStop] = Field(default_factory=list, max_length=64)`.
  - Preserve `routine_entries: list[RoutineEntry] = Field(default_factory=list, max_length=48)` alongside `route_stops` — **never** wipe `routine_entries` when `route_stops` is populated, and **never** wipe `route_stops` when `routine_entries` is populated.
  - **Legacy Hydration & Mirroring:**
    - When `route_stops` is empty and `target_location_ids` is non-empty (pre-refinement SQLite snapshots, `.zcc` exports, or legacy callers), hydrate:
      `route_stops = [RouteStop(location_id=tid, linger_minutes=self.dwell_minutes) for tid in collapsed_targets]`.
    - Mirror `target_location_ids = [s.location_id for s in self.route_stops]` and derive effective `mode = "manual" if self.route_stops else "routine"` whenever `route_stops` or `routine_entries` exist so legacy readers (`PartyPlanSummary`, overlays, tests) remain compatible.
  - Collapse consecutive identical `location_id` entries when normalizing `route_stops` (preserving the first stop's `linger_minutes` / `label`), while permitting non-consecutive round-trips (`A → B → A`).
  - Define canonical `PAUSED_IN_PARTY_STATUSES = ("paused_in_player_party", "paused_in_npc_party")` in `backend/app/schemas/party.py` (and matching constant/helper in `frontend/src/types/party.ts`), adding `"paused_in_npc_party"` to `MovementPlanStatus`.
- **API Partial vs. Full-Replace Semantics (`MovementPlanUpdateRequest` in `schemas_and_gate.py` & `MovementPlanUpdatePayload` in `party.ts`):**
  - Fields:
    - `clear: bool = False` (clears entire plan → `None`)
    - `clear_route: bool = False` (clears `route_stops`, preserves existing `routine_entries`)
    - `clear_routine: bool = False` (clears `routine_entries`, preserves existing `route_stops`)
    - `route_stops: list[RouteStop] | None = None` (`None` = keep existing unless `clear_route=True`; `[]` = clear route; non-empty = replace route)
    - `routine_entries: list[RoutineEntry] | None = None` (`None` = keep existing unless `clear_routine=True`; `[]` = clear routine; non-empty = replace routine; validated via `_sort_and_validate_routine_entries`)
    - Legacy optional fields: `mode: MovementPlanMode | None = None`, `target_location_ids: list[str] | None = None`, `loop: bool | None = None`, `dwell_minutes: int | None = None`, `unit_speed_modifier: float | None = None`, `known_secret_links: list[MovementLinkOverride] | None = None`, `bypass_blocked_links: list[MovementLinkOverride] | None = None`.
  - Resolution rules in `update_party_movement_plan` / `update_character_movement_plan`:
    - If `clear=True`, persist `None`.
    - Otherwise merge onto existing plan (if any): apply `clear_route` / `clear_routine`, replace `route_stops` / `routine_entries` if provided (or hydrate `route_stops` from legacy `target_location_ids` + `dwell_minutes` when `mode == "manual"` or `target_location_ids` is provided without `route_stops`), and preserve unspecified layers.
    - If both resulting `route_stops` and `routine_entries` are empty, persist `None`.
    - Remove the duplicate HH:MM validator in `schemas_and_gate.py` and delegate routine validation to `_sort_and_validate_routine_entries` from `app.schemas.party`.

---

### FR-2: Engine Precedence, Per-Stop Linger & Smart Catch-Up Handoff

#### FR-2.1 Active Track Precedence & State-Machine Invariants (`advancement.py`, `plan_builder.py`)
- **If `plan.route_stops` is non-empty:** the **Route** track governs movement (`mode == "manual"`).
  - **Per-stop linger & accurate `target_index`:** When arriving at stop `i` (`route_stops[i]`), read `linger = route_stops[i].linger_minutes` (for **both** intermediate stops and the final stop!).
    - If `linger > 0`: stay anchored at `target_index = i` with `status = "dwelling"` and `dwell_remaining_minutes = float(linger)` (so the UI highlights stop `i` as `Lingering`, never the next stop prematurely!). Only advance `target_index` (or complete the Route if `not loop and i == len(route_stops) - 1`) inside `_step_direct_dwell` once `dwell_remaining_minutes <= 1e-9`.
    - If `linger == 0`: immediately advance `target_index` (or complete the Route on the final non-looping stop).
    - When building/starting a Route whose first stop `route_stops[0].location_id == current_location_id` has `linger_minutes > 0`, start in `status = "dwelling"` at `target_index = 0` with `dwell_remaining_minutes = float(linger_minutes)` rather than skipping stop `0`'s linger.
    - Update `_compute_cycle_duration_without_player` (`advancement.py`) to sum each stop's `route_stops[idx].linger_minutes` rather than global `plan.dwell_minutes`.
  - While Route is active, clear stale routine delay fields (`delayed_target_location_id = None`, `delayed_target_time = None`, `delayed_label = None`, `intended_departure_time = None`, `late_by_minutes = 0`, `scheduled_departure_at = None`, `scheduled_arrival_at = None`).
  - When co-located with the player at turn start or intercepted mid-route, Route pauses with `status = "paused_on_scene"` and resumes when the player leaves. Excused departures (`travel_intent = "excuse_self"`) are **never** unlocked while `route_stops` is non-empty.
  - When `loop == True` (`len(unique_stops) >= 2`), Route loops indefinitely across `route_stops`, overriding `routine_entries` until cleared.
- **When a non-looping Route finishes its final stop (after its `linger_minutes` reaches `0`):**
  - If `plan.routine_entries` is non-empty and `is_world_clock_parseable(new_world_timestamp or prev_world_timestamp)`:
    - Emit the final stop's `"arrived_destination"` event (if not already emitted on arrival before linger).
    - Clear `route_stops = []`, `target_location_ids = []`, `loop = False`, `dwell_remaining_minutes = 0.0`.
    - Compute the exact mid-turn handoff timestamp (`handoff_ts = anchor_clock + timedelta(minutes=(elapsed_minutes - remaining))`) and immediately hand off to `routine_entries` via **smart catch-up** (`advance_routine_movement_plan` for the remaining `state.remaining` minutes, or `reroute_movement_plan_after_relocation` from the Route's final location when `state.remaining <= 1e-9`).
  - Otherwise (no valid Routine, or unparseable clock): settle with `status = "arrived"` at the final stop.

#### FR-2.2 Weekday-Aware Routine Evaluation (`routines.py`, `routine_advancement.py`)
- Add `_entry_matches_date(entry: RoutineEntry, target_date: date) -> bool` checking `entry.days_of_week is None or target_date.weekday() in entry.days_of_week`.
- Update `_find_earliest_occurrence_strictly_after` and `_next_occurrence_after`:
  - Scan up to `7` calendar days forward (`delta_days in 0..7`) to find the next valid `(entry_idx, occurrence_dt)` where `_entry_matches_date(entry, occurrence_dt.date())` and `occurrence_dt > current_dt`.
- Update `_resolve_anchor_occurrence`:
  - Fast-forward multi-day/multi-week skips in **7-day multiples** (`weeks_behind * 7` days) when `now_dt > parsed + timedelta(days=7)` so weekday alignment is preserved in `O(1)` time.
- Update `evaluate_routine_schedule_state`, `_roll_to_active_routine_occurrence`, and `_routine_cycle_touches_player` to respect weekday matching.

---

### FR-3: Party Membership Lifecycle (Preserve & Pause Everywhere)

- Define `PAUSED_IN_PARTY_STATUSES = ("paused_in_player_party", "paused_in_npc_party")` and `is_plan_paused_in_party(plan)`.
- Replace `_pause_plan_in_player_party` with `_pause_plan_in_party(plan, status)` (retaining `_pause_plan_in_player_party` as a thin wrapper for compatibility) setting `status = "paused_in_player_party" | "paused_in_npc_party"`, `in_transit = False`, `leg_elapsed_minutes = 0.0`, `dwell_remaining_minutes = 0.0`, and clearing `delayed_*` cues while preserving `routine_entries`, `route_stops`, `loop`, `unit_speed_modifier`, and link overrides.
- Update **all** solo-plan wipe and pause-guard sites so personal schedules are never wiped when belonging to an NPC party and never tick/block while paused in any party:
  1. `backend/app/engine/movement/orchestration.py`: remove `npc_party_member_ids` `= None` wipe; pause solo plans for `npc_party_member_ids` as `"paused_in_npc_party"` and `player_party_member_ids` as `"paused_in_player_party"`; skip all `PAUSED_IN_PARTY_STATUSES` in `execute_excused_departure_step`, `get_in_transit_character_ids`, and `_advance_solo_units`.
  2. `backend/app/engine/movement/advancement.py`, `routine_advancement.py`, and `plan_builder.py`: check `PAUSED_IN_PARTY_STATUSES` everywhere `"paused_in_player_party"` is currently checked.
  3. `backend/app/engine/parties/lifecycle.py`, `reconciliation.py`, `overrides.py`, `cognition_prompts.py`, and `backend/app/engine/gm_talk/serialization.py`:
     - Replace `updated_char_plans_out[cid] = None` for NPC-party members with `_pause_plan_in_party(prior_plan, "paused_in_npc_party")`.
     - When a character leaves any party or an NPC party splits/disbands leaving them solo: if they have a preserved personal plan (`prior_plan is not None`), unpause & reroute it (`force_resume=True`); only apply `split_transfers[cid]` if `prior_plan is None`.
  4. `backend/app/db/repos/campaign_spatial/parties_and_plans.py` & `overrides.py`:
     - In `create_npc_party`: pause members' existing personal plans (`"paused_in_npc_party"`) instead of setting `movement_plan_json = NULL`.
     - In `_resolve_npc_party_creation_plan` (`inherit_leader_movement_plan=True`): in Player Mode (`not unlock_lore`), validate **both** `raw_leader_plan.route_stops` AND `raw_leader_plan.routine_entries` against `reachable` regardless of active `mode`.
     - In `disband_party`: load branch world/edges and unpause+reroute every disbanded member's `paused_in_npc_party` personal schedule in `character_states.movement_plan_json` (`force_resume=True`).
     - In `override_character_location`: pause NPC-party member plans instead of wiping, and resume both `PAUSED_IN_PARTY_STATUSES` when becoming solo.
     - In `update_character_movement_plan`: allow saving/clearing a character's personal schedule even while they belong to a Player or NPC party (persisting immediately in `"paused_in_player_party"` or `"paused_in_npc_party"` state).

---

### FR-4: Unified `Schedule` UI, Dossier Tab, Party Warnings & Navigation

#### FR-4.1 Character Dossier `Schedule` Tab & Complete Prop Threading
- Define `"schedule"` once in `CodexCharacterSubtab` (`frontend/src/types/appShell.ts`) and re-export it from `CodexCharacterDetail.tsx`.
- Add **`Schedule`** (`CalendarClock` / `Clock` icon) as the 4th tab in the **`Live`** row of `CodexCharacterDetail.tsx` (`Current | Inventory | Memories | Schedule`), shown when `state` exists, mounting `CampaignCharacterScheduleTab.tsx` (`frontend/src/components/world/codexCharacter/CampaignCharacterScheduleTab.tsx`).
- Thread all required props cleanly:
  - `useShellModals.ts` + `CampaignModalsHost.tsx`: add `partyModalFocusPartyId`, `partyModalFocusNonce`, `handleOpenPartyModal(partyId?: string | null)` (closes Codex, opens `PartyManagementModal` focused on `partyId`), and `handleOpenCharacterSchedule(characterId: string)` (closes `PartyManagementModal`, opens Codex to `{ kind: "character", characterId, initialSubtab: "schedule" }`).
  - Thread `visitedLocationIds`, `onPatchCharacterMovementPlan`, `onSuggestMovementPlan`, and `onOpenPartyModal` from `CampaignModalsHost.tsx` → `WorldInspectorModal.tsx` / `worldInspectorActions.ts` → `WorldCodexTab.tsx` / `useWorldCodexData.ts` (forwarding `edges`, `revealedEdgeIds`, `visitedLocationIds`, `parties`, `worldTimestamp`) → `CodexDetailPane.tsx` → `CodexCharacterDetail.tsx` → `CampaignCharacterScheduleTab.tsx`.

#### FR-4.2 In-Party Warning Banners & Solo Characters Overview
- **In-Party Warning Banner** in `CampaignCharacterScheduleTab.tsx`:
  - **NPC Party member:** Amber warning banner: *"Paused while in **{Party Name}**. Personal routine and route are ignored until {Character Name} leaves the party, and will resume automatically if they do."* + **`Open {Party Name} Schedule →`** button (guards dirty edits before switching modals to `PartyManagementModal` with that party's Schedule expanded).
  - **Player Party member:** Amber/info banner: *"Paused while traveling with your party. Personal routine and route are ignored while in your party, and will resume automatically if {Character Name} leaves."* + **`Manage Party →`** button.
- **`SoloCharactersSection.tsx` in `PartyManagementModal`:**
  - Compact overview row per solo character: name, current location, `PartyPlanSummary` pill, quick relocate control, and **`Manage Schedule →`** button invoking `onOpenCharacterSchedule(ch.id)` (keeping optional prop compatibility for standalone tests).

#### FR-4.3 Shared `ScheduleEditor` Layout (`frontend/src/components/party/ScheduleEditor.tsx`)
- Must support both persisted edit mode (`onSave`) and `draftMode?: boolean` + `onDraftChange?: (payload: MovementPlanUpdatePayload | null) => void` (for `AddCampaignCharacterModal` & `+ Create NPC Party`, hiding the Save/Discard bar in `draftMode`).
- Layout:
  1. **Top Status Strip** (`ScheduleStatusStrip.tsx`): Clickable `Current Location` (`CharacterLocationPill` / map jump), current in-world weekday & time (e.g., `Tue 08:15` on Gregorian clocks), and live execution badge (`Following Route · In transit → Location C (42%)`, `Lingering at Location C (18m left)`, `Paused on scene`, `Running 20m late`, `Paused in NPC party`, `Paused in player party`, `Blocked`, `Idle`).
  2. **Routine Table** (`RoutineStopsEditor.tsx`): `Time` (`HH:MM`), `Location` (`📍` Map Picker button), `Activity`, `Recurrence` (`Every Day`, `Weekdays`, `Weekends`, `Mondays`..`Sundays`, `Custom days…` revealing `M T W T F S S` chips), Delete + **`+ New`** (opens single-stop Map Picker or adds row) + **`AI Suggest`** (`Sparkles`). Inline `(time, day)` overlap validation; calm notice on non-Gregorian custom calendars.
  3. **Route Table** (`RouteStopsTable.tsx`): `Destination` (`📍` Map Picker button), `Activity`, auto-computed `Travel` ETA + hops (e.g., `~14m · 2 hops`, or `Hidden` in Player Mode), human-readable `Linger` (`Pass through`, `10m`, `1h 30m`, `24h`), `Status` badge (`In transit` / `Lingering` / `Queued` / `Paused` / `Blocked`), reorder `↑`/`↓`, Delete + **`+ New`** (opens **multi-stop Map Picker**!), **`Loop route`** checkbox (with note that looping overrides Routine until cleared), **`Clear Route`** button, and **`AI Suggest`** (`Sparkles`).
  4. **Collapsible `Travel Settings` Footer**: `unit_speed_modifier` (`0.25x`–`10x`) and GM-only `bypass_blocked_links` / `known_secret_links` overrides.
  5. **Explicit Save / Discard Bar**: Tracks dirty state cleanly, prevents partial-edit reroutes, respects `isMutatingLocked` and Player-Mode `__secret__` masking.
- Keep `PartyPlanSummary.tsx` & `buildUnitMovementOverlays`: show secondary indicator when a baseline Routine sits behind an active Route (e.g., `then Routine`), format `paused_in_npc_party`, and omit `PAUSED_IN_PARTY_STATUSES` solo plans from map overlays.

---

### FR-5: Specialized Map Location Picker Modal (`frontend/src/components/map/MapLocationPickerModal.tsx`)

- **Lightweight Picker Shell:**
  - Reuses `SpatialTopologyCanvas` (in `pickerMode`, with `isMutatingLocked={true}`, stripping `MapPaletteBar`, `TopologyDetailsRegion`, `MapConsistencyPanel`, node dragging, edge editing, and context menus) + slim picker header with breadcrumb trail and live search bar.
  - Registers with `useOverlayBackHandler` (`id: "map-location-picker"`) so `Esc` / Back closes **only** the picker without dismissing the underlying Codex / Party / Add Character modal.
- **Live Cross-Depth Search Bar:**
  - Powered by `filterAndRankMapSearchResults` (`mapSearch.ts`), restricted in picker mode to selectable **Level 0 locations** with container breadcrumbs (`Back Room · Cantina › Ground Floor`).
  - Strictly spoiler-filtered in Player Mode (`unlockLore == false`): both searchable locations and visible containers (those with at least one reachable descendant) intersect `reachableIds`.
  - Selecting a search result focuses & pans to it; pressing `Enter` on the highlighted search match fast-confirms in single-stop mode or appends in multi-stop mode.
- **Container Drill-Down vs. Location Selection:**
  - Single-clicking a Level 1–4 Container in `pickerMode` drills into it (`drillIntoContainer`); containers can never be confirmed as destinations.
  - Single-clicking a Level 0 Location selects it (single-stop) or appends it (multi-stop).
- **Single-Stop Mode** (editing an existing Routine/Route stop or adding a Routine stop):
  - Highlights shortest Dijkstra path from `originLocationId` → selected candidate via `CanvasPickerPreviewLayer.tsx` (`pickerPreviewOverlay`), displaying `From: Market Square → Docks · ~18m (3 hops)` (or `Unreachable with current path rules`) in the footer with **Confirm** / **Cancel**. Double-clicking a Level 0 location fast-confirms.
- **Sequential Multi-Stop Mode** (clicking **`+ New`** on the Route section):
  - Clicking Level 0 locations (or choosing search matches) appends ordered stops (`1 → 2 → 3`), rendering numbered badges + chained Dijkstra legs (`Origin → 1 → 2 → 3`) via `CanvasPickerPreviewLayer.tsx`.
  - Footer tray shows removable stop chips, cumulative/per-leg ETA, **`Undo Last`**, **`Clear`**, and **`Confirm N Stops`**.
- **Pre-Campaign Exception:** `NewCampaignModal` continues using `<select>` dropdowns limited to `is_starting_location` + `is_character_starting_location` so unvisited topology is never exposed before Turn 0.

---

### FR-6: Full End-to-End Sync

1. **`RoutineStopsEditor.tsx`:** Upgraded with `days_of_week` recurrence + `(time, day)` overlap validation (shared by `ScheduleEditor`, `NewCampaignModal`, and `GmMovementProposalCard`).
2. **`AddCampaignCharacterModal.tsx` & `campaigns.py:add_campaign_character`:** Uses `ScheduleEditor` in `draftMode` (retaining `!isSameRoom && locationId` guard) and forwards `route_stops` cleanly.
3. **GM Talk (`backend/app/schemas/gm.py`, `backend/app/engine/gm_tools/`, `GmMovementProposalCard.tsx`):**
   - Extend `GmMovementPlanProposalDraft` with `route_stops: list[RouteStop]`, `action: Literal["set", "clear", "clear_route", "clear_routine"]`, and update `get_movement_plans`, `propose_movement_plan`, `mask_gm_movement_proposals_for_player`, and `confirm_campaign_gm_movement_proposal`.
   - Allow `propose_movement_plan(unit_kind="character")` to propose/update personal schedules even when the character is currently in a party, surfacing a clear `validation_warning` (*"{Name} is currently in {Party}; this personal schedule will remain paused until they leave."*) and persisting in paused state.
4. **Clerk AI Suggest (`backend/app/engine/routine_extractor.py`, `MovementPlanSuggestRequest`/`Response`):** Support `preferred_layer: Literal["routine", "route"] | None`, weekday `days_of_week` on routine entries, and `route_stops` (`linger_minutes`, `label`).
5. **`.zcc` Import/Export & Player-Mode Masking:** Update `_remap_movement_plan_dict` (`campaign_remap_core.py`), `_remap_gm_movement_proposals_json` (`campaign_remap_turns.py`), and `mask_movement_plan_for_player` (`masking.py`) for `route_stops` and `days_of_week`.
6. **In-App `Game Mechanics` Catalog (`mechanicsCatalog.ts`):** Update `spatial-parties` and `gm-neuromancer` and regenerate `mechanics:export`.
