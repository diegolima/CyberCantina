---
feature: schedule-category-import
target_version: 0.111.0
document_type: frd
status: completed
last_updated: 2026-12-10
---

# Feature Requirements Document (FRD)
## Per-Category Schedule Import (`Appointments`, `Routine`, `Route`) & Header Action Consistency

**Status:** Completed (`0.111.0`)  
**Builds On:**
- [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md) (`v0.64.0`–`v0.68.0`)
- [Off-Screen Schedule Refinement](../0.86.0-offscreen-schedule-refinement/FRD.md) (`v0.86.0`)
- [Character Appointments & One-Time Commitments](../0.92.0-character-appointments/FRD.md) (`v0.92.0`)
- [Opt-In Next-Turn Route Departure](../0.97.0-route-next-turn-departure/FRD.md) (`v0.97.0`)

---

## 1. Executive Summary & Problem Statement

### 1.1 Problem Statement
Setting up off-screen schedules across coworkers, guards, patrols, or a new campaign cast is currently repetitive:
- Users must manually recreate identical or near-identical **Routine** checkpoints, **Route** patrols, or shared **Appointments** one unit at a time—even when another character or NPC party in the same campaign (or New Campaign Step 3 draft) already has that schedule configured.
- A naive "copy whole schedule" button on `MovementPlan` causes serious semantic bugs: it drags along personal dated appointments (including past or `arrived_at` entries), character-specific capabilities (`unit_speed_modifier`, `known_secret_links`, `bypass_blocked_links`), and transient runtime transit state (`depart_next_turn`, `waypoints`, `in_transit`, `active_appointment_id`).
- Additionally, `ScheduleEditor` header actions are visually inconsistent and verbose (`"AI Suggest"` in Routine/Route vs. `"Suggest"` in New Campaign Step 3; `"+ New Route on Map"` inside Route's empty-state box vs. `"+ New"` in Appointments' section header).

### 1.2 Proposed Solution
Introduce **per-category copy-by-value Import** across **Appointments**, **Routine**, and **Route**, paired with compact, consistent header actions—implemented **entirely in the frontend** (zero backend API, schema, or SQLite DDL changes, since all campaign character states, parties, and New Campaign Step 3 drafts are already loaded in client memory):
1. **Per-Category `Import` Trigger & Anchored Popover:** Allow copying **Appointments**, **Routine**, or **Route** independently from any other Character (including personal schedules paused while in a party) or NPC Party in the same context, populating **unsaved draft state only** so users can freely customize or **Discard** before saving.
2. **Header Action Alignment & Compact Labels:**
   - Rename `"AI Suggest"` → `"Suggest"` in Routine and Route section headers (matching New Campaign Step 3 while keeping `Sparkles` + `.btn-ai-assist` + descriptive `title`/`aria-label`).
   - Move `"+ New Route on Map"` out of Route's empty-state box into `.schedule-section-actions` as `"+ New"` when `stops.length === 0` (matching Appointments' `"+ New"` header pattern), keeping `"Edit / Pick Stops on Map"` in `.route-table-footer` once stops exist.
3. **Clean Hiding Over Disabled Buttons:** Hide `Import` whenever no eligible copy sources exist for that category (no greyed-out disabled buttons or touch-inaccessible disabled hover tooltips).

---

## 2. Scope, Surfaces & Non-Goals

### 2.1 Covered Surfaces
1. **Campaign `ScheduleEditor` Views** (all callers share `ScheduleEditor.tsx`):
   - **Codex Character Schedule Tab:** `frontend/src/components/world/codexCharacter/CampaignCharacterScheduleTab.tsx` (fed via `CodexCharacterScheduleContext` from `WorldInspectorModal.tsx`).
   - **Party Management Modal:** `frontend/src/components/party/NpcPartiesSection.tsx` (existing NPC party `<ScheduleEditor>` rows) and `frontend/src/components/party/SoloCharactersSection.tsx` (via `MovementPlanEditor.tsx` inside `PartyManagementModal.tsx`).
   - **Mid-Campaign Add Character Modal (`draftMode`):** `frontend/src/components/inspector/AddCampaignCharacterModal.tsx` (allows importing an existing campaign character's or NPC party's schedule onto a newly added character before submitting).
2. **New Campaign Step 3 Starting Routines:**
   - Solo character rows (`soloCharacters`) and draft NPC party cards in `frontend/src/components/newCampaign/NewCampaignPartiesStep.tsx`.
   - In-progress NPC party builder in `frontend/src/components/newCampaign/NewCampaignNpcPartyBuilder.tsx`.
   - Sources are all *other* currently solo characters (`soloCharacters` entries in `charRoutines`) and saved `draftNpcParties` in Step 3 that currently have `>= 1` routine entry configured.

### 2.2 Eligible Sources & Targets
- **Sources & Targets:** Both **Characters** (`unitKind: "solo"`) and **NPC Parties** (`unitKind: "party"`) can serve as sources and targets everywhere `ScheduleEditor` or Step 3 renders.
  - **Self-Exclusion:** A unit never appears in its own `Import` source list (`source.unitKind === unitKind && source.unitId === unitId`).
  - **Player Party Excluded:** The Player Party (`member_ids.includes(USER_PARTY_MEMBER_ID)`) is never listed as a copy source.
  - **Paused-in-Party Characters Included:** Characters whose personal `movement_plan` is currently paused because they belong to the Player Party or an NPC Party (`status` in `PAUSED_IN_PARTY_STATUSES`) **are** included as sources and labeled with a subtle `Paused` badge.
  - **NPC Parties Badged:** NPC Party sources are labeled with a `Party` badge so they remain clearly distinguishable from solo characters.

### 2.3 Explicit Non-Goals
- No live-linked or shared-reference schedules (lockstep group movement already exists via NPC Parties).
- No in-campaign Create-NPC-Party inline builder changes (`NpcPartiesSection.tsx`'s creation form already provides `"Inherit leader's movement plan"` and a separate draft suggestion flow).
- No copying of **Travel Settings** (`unit_speed_modifier`, `known_secret_links`, `bypass_blocked_links`).
- No copying of **runtime/transit fields** (`depart_next_turn`, `target_index`, `waypoints`, `in_transit`, `leg_elapsed_minutes`, `dwell_remaining_minutes`, `status`, `status_reason`, `active_appointment_id`, `scheduled_departure_at`, `scheduled_arrival_at`, `delayed_*`, `late_by_minutes`).
- No backend REST endpoints, schemas, or `.zcc` format changes.
- No cross-campaign or world-catalog schedule template library.

---

## 3. Header Layout, Visibility & Label Consistency

### 3.1 Appointments (`AppointmentsSection.tsx`)
- **Header Actions Order:** `[+ New]` `[Import]` `[Clear Appointments]` (when `appointments.length > 0`).
- **`Import` Visibility:** Shown when **all** hold:
  1. `clockParseable` is `true`
  2. Current target has `< MAX_APPOINTMENTS_PER_UNIT` (`24`) appointments
  3. Total **non-conflicting** importable upcoming visible appointments across all other units is `>= 1`.
- **Non-Empty Target Support:** Unlike Routine and Route, Appointments `Import` remains available even when the target already has appointments, allowing users to append shared commitments (e.g., inviting multiple characters to the same event).

### 3.2 Routine (`ScheduleRoutineSection.tsx` & New Campaign Step 3)
- **Header Actions Order (`ScheduleEditor`):** `[Import]` `[✨ Suggest]` `[Clear Routine]` (when `routineEntries.length > 0`).
- **Button Label:** Rename `"AI Suggest"` → `"Suggest"` in `ScheduleRoutineSection` while retaining `Sparkles` icon, `.btn-ai-assist`, and descriptive `title="Suggest daily routine with AI"`. (Existing `"Suggest Routine"` labels on Step 3 NPC party buttons remain unchanged.)
- **`Import` Visibility (`ScheduleEditor`):** Shown when **all** hold:
  1. `clockParseable` is `true`
  2. Current target's `routineEntries.length === 0` (explicitly counting hidden `SECRET_ROUTINE_LOCATION_SENTINEL` `"__secret__"` entries too, so a Player-Mode user can never overwrite hidden GM-authored routine stops via Import)
  3. At least one other unit has `>= 1` visible routine stop.
- **New Campaign Step 3 (`NewCampaignPartiesStep.tsx` & `NewCampaignNpcPartyBuilder.tsx`):**
  - Place `[Import]` next to `[✨ Suggest]` / `[✨ Suggest Routine]` when the unit/draft party currently has `0` routine stops and at least one other solo character or saved draft NPC party in Step 3 has `>= 1` routine stop.
  - Selecting a source populates the unit's `routine_entries` (preserving its existing `unit_speed_modifier` or defaulting to `1.0`), clears any stale suggestion notice/error for that key, and auto-expands its `RoutineStopsEditor` (`onSetOpenRoutineKey(...)`), matching `Suggest`.

### 3.3 Route (`RouteStopsTable.tsx`)
- **Header Actions Order:** `[+ New]` (when `stops.length === 0`) `[Import]` (when `stops.length === 0`) `[✨ Suggest]` `[Clear Route]` (when `stops.length > 0`).
- **Button Labels:**
  - Rename `"AI Suggest"` → `"Suggest"` (retain `Sparkles` icon, `.btn-ai-assist`, and `title="Draft an ordered Route with AI"`).
  - Move `"+ New Route on Map"` from `.schedule-empty-route` into `.schedule-section-actions` as `"+ New"` when `stops.length === 0` (matching Appointments' `.btn.btn-secondary.btn-sm` + `Plus` icon format, with `title="Pick route stops on the map"`).
  - Keep concise helper text in `.schedule-empty-route` when `stops.length === 0`.
  - Keep `"Edit / Pick Stops on Map"` in `.route-table-footer` once `stops.length > 0`.
- **`Import` Visibility:** Shown when **both** hold:
  1. Current target's `stops.length === 0` (explicitly counting hidden `"__secret__"` sentinels)
  2. At least one other unit has `>= 1` visible route stop.

---

## 4. Category-Specific Copy & Sanitization Invariants

### 4.1 Appointments Import
- **Eligibility & Sanitization per Appointment:** An appointment from a source is eligible if and only if:
  1. `location_id` is not `SECRET_ROUTINE_LOCATION_SENTINEL` (`"__secret__"`) and (when `!unlockLore`) is inside `allowedLocationIds`.
  2. `arrived_at` is null/empty (completed/arrived appointments are never copied).
  3. Whenever `parseWorldTimestamp(worldTimestamp)` is non-null (including `AddCampaignCharacterModal`'s `draftMode = true` when a live campaign clock is present), `scheduled_arrival_at` is strictly in the future relative to `worldTimestamp`; past/overdue appointments are excluded so importing never introduces `getAppointmentValidationError` or backend `422` blockers.
- **Timestamp Conflict Handling:**
  - Canonicalize each timestamp via `formatUtcTimestamp(parseWorldTimestamp(ts))` (matching `findDuplicateAppointmentIndexes` in `appointmentHelpers.ts`) and compare against the target's existing appointments (and earlier rows inside an `All (N)` batch).
  - Once total non-conflicting importable appointments across all sources is `>= 1`, the popover lists every source that has `>= 1` valid upcoming visible appointment: rows whose canonical timestamp already exists on the target are rendered disabled and marked `"Already scheduled"` (not selectable individually and skipped by `All`), and **`All (N)`** is shown only when that source has `>= 2` non-conflicting upcoming appointments.
- **Fresh IDs, Reset State & Cap:**
  - Imported entries receive fresh unique IDs (`appt_imp_<base36>_<idx>_<seq>`), `arrived_at: null`, `label: a.label?.trim() || null`, normalized `linger_minutes` / `grace_minutes`, and are merged + sorted via `sortAppointments`.
  - Never exceed `MAX_APPOINTMENTS_PER_UNIT` (`24`); if `All (N)` would exceed remaining capacity, append up to remaining slots and surface a skipped-item notice.
  - Sources with zero valid upcoming visible appointments are excluded from the Appointment picker.

### 4.2 Routine Import
- **Copied Fields:** Visible `routine_entries` only — `{ target_time, location_id, label: e.label?.trim() || null, days_of_week }`, normalized & sorted via `sortRoutineEntriesWithDays`.
- **Excluded Entries:** Strip `"__secret__"` sentinels and (when `!unlockLore`) any stop whose `location_id` is outside `allowedLocationIds` (or in New Campaign Step 3, outside `availableSpawnLocations`). Sources with `0` remaining visible stops are excluded from the picker.
- **Unchanged Target Fields:** Target keeps its own `speedInput`, `knownSecretLinks`, `bypassBlockedLinks`, `appointments`, `routeStops`, `loop`, and `departNextTurn`.

### 4.3 Route Import
- **Copied Fields:** Visible `route_stops` (`{ location_id, label: s.label?.trim() || null, linger_minutes }`) **plus `loop` (`Loop Patrol`)**.
  - If filtering secret/unreachable stops reduces distinct visible locations to `< 2`, coerce `loop = false` (matching `buildValidatedPayload` in `ScheduleEditor.tsx`).
- **Reset Runtime Flags:** Always force `departNextTurn = false`. Never copy `target_index`, `waypoints`, `in_transit`, `leg_elapsed_minutes`, `dwell_remaining_minutes`, `status`, `status_reason`, `unit_speed_modifier`, or link overrides.
- **Excluded Entries:** Strip `"__secret__"` and (when `!unlockLore`) stops outside `allowedLocationIds`. Sources with `0` remaining visible stops are excluded from the picker.

---

## 5. Picker UX, Draft Semantics & Transparency

1. **Button & Popover Anatomy:**
   - Trigger button: `<Copy size={12} /> <span>Import</span>` (`className="btn btn-secondary btn-sm"`), disabled when `isLocked`.
   - Anchored popover (`.ui-popover` + schedule-import modifiers, right-aligned inside `.schedule-section-actions`, elevating parent `.schedule-section.has-active-popover` to `z-index: 100` per `frontend/AGENTS.md` §2).
   - Popover header states the category explicitly:
     - `"Copy appointments from…"`
     - `"Copy routine from…"`
     - `"Copy route from…"`
2. **Source Row Previews:**
   - **Routine:** Unit name + optional `Party` / `Paused` badges + summary (e.g., `3 stops · 08:00–22:00`).
   - **Route:** Unit name + optional `Party` / `Paused` badges + summary (e.g., `4 stops · Loop · Tavern → Docks → +2` or `2 stops · Tavern → Docks`).
   - **Appointments:** Grouped by source unit (unit name + optional `Party` / `Paused` badges + **`All (N)`** button when `>= 2` non-conflicting importable appointments exist). Under each source, list each upcoming visible appointment row showing date/time, location name, optional label, and `"Already scheduled"` badge if conflicting.
3. **Dismissal & Draft Isolation:**
   - Popover closes on `Escape`, outside click (`mousedown`), or selection (immediately for Routine/Route and `All (N)`; for single-appointment click, closes immediately after importing).
   - Every import mutates **local draft state only** (`isDirty` becomes `true` in campaign `ScheduleEditor`; `onDraftChange` updates in `draftMode`; Step 3 draft state updates in New Campaign). Users can customize stops before saving or click **Discard** to revert cleanly.
4. **Skipped-Entry Feedback & Notice Lifecycle:**
   - Whenever an import omits source entries (e.g., hidden secret stops in Player Mode, past/completed appointments, duplicate timestamps skipped by `All (N)`, or entries truncated by the 24-appointment limit), show a concise dismissible inline notice in `ScheduleEditor` (and Step 3 if applicable) explaining what was omitted.
   - In `ScheduleEditor`, clear `importNotice` automatically on `unitId`/saved-plan switch (`currentIdentity`), `Discard`, `Save Schedule`, `Suggest`, a subsequent import, or clicking its dismiss (`×`) button.
