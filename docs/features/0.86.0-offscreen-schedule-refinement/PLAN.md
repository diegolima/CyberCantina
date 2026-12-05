---
feature: offscreen-schedule-refinement
target_version: 0.86.0
document_type: plan
status: completed
last_updated: 2026-12-05
---

# Implementation Plan — Off-Screen Schedule Refinement

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/offscreen-schedule-refinement` (`feat/offscreen-schedule-refinement`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

---

## Stage 1: Backend Schemas, Weekday Recurrence, Layered Advancement & Masking
*(All new parameters on `build_movement_plan` and `reroute_movement_plan_after_relocation` keep backward-compatible defaults so existing Stage 1 tests remain green before Stage 2 updates callers.)*
- [x] Extend `backend/app/schemas/party.py`:
  - Add `PAUSED_IN_PARTY_STATUSES = ("paused_in_player_party", "paused_in_npc_party")`, `is_plan_paused_in_party(plan)`, and `"paused_in_npc_party"` in `MovementPlanStatus`
  - Add `days_of_week: list[int] | None = None` (`0=Mon..6=Sun`, normalized empty/7-day → `None`) to `RoutineEntry`
  - Update `_sort_and_validate_routine_entries` to reject intersecting `(target_time, days_of_week)` entries and sort deterministically by `(hour, minute, min_day)`
  - Add `RouteStop(location_id, label, linger_minutes)` leaf model
  - Add `route_stops: list[RouteStop]` to `MovementPlan`, hydrate legacy `target_location_ids` + `dwell_minutes`, collapse consecutive identical `location_id` stops, mirror `target_location_ids` & derived `mode`, and preserve `routine_entries` alongside `route_stops`
- [x] Update `backend/app/engine/movement/routines.py` & `routine_advancement.py`:
  - Implement `_entry_matches_date`, weekday-matching `0..7` day scan in `_find_earliest_occurrence_strictly_after` and `_next_occurrence_after`, 7-day-multiple fast-forward in `_resolve_anchor_occurrence`, weekday-aware `_roll_to_active_routine_occurrence` & `_routine_cycle_touches_player`, and check `PAUSED_IN_PARTY_STATUSES` in `advance_routine_movement_plan` (`L653`)
- [x] Update `backend/app/engine/movement/advancement.py` & `plan_builder.py`:
  - Refactor `_complete_direct_leg`, `_step_direct_tick`, `_step_direct_dwell`, and `_compute_cycle_duration_without_player` to execute `route_stops` with per-stop `linger_minutes` (keeping `target_index = i` while dwelling at stop `i`, handling stop `0` linger when starting at `route_stops[0].location_id`, and clearing stale `delayed_*` cues)
  - On non-looping Route final stop + linger completion: clear `route_stops`, compute exact mid-turn handoff timestamp (`anchor_clock + timedelta(minutes=(elapsed_minutes - state.remaining))`), emit arrival event, and invoke `advance_routine_movement_plan` for `state.remaining` minutes (or reroute smart catch-up) when `routine_entries` exists on a parseable clock; otherwise settle in `"arrived"`
  - Check `PAUSED_IN_PARTY_STATUSES` in `advance_movement_plan` (`L447`) and `reroute_movement_plan_after_relocation` (`plan_builder.py:414`), and keep `build_movement_plan(..., route_stops: Sequence[RouteStop] = ())` backward-compatible
- [x] Update `backend/app/engine/movement/masking.py`:
  - Redact unreachable/secret `route_stops` (`SECRET_ROUTINE_LOCATION_SENTINEL`, `label: None`) alongside `routine_entries` and `waypoints`
- [x] Verify Stage 1: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `.venv/bin/pytest tests/test_offscreen_movement.py tests/test_clock_routines.py`

---

## Stage 2: Full Party Pause/Resume Lifecycle, Repo Mutations, `.zcc` & AI/GM Sync
- [x] Update **all** party pause/wipe/guard sites across engine & repos:
  - `backend/app/engine/parties/lifecycle.py`: replace `_pause_plan_in_player_party` with `_pause_plan_in_party(plan, status)` (keeping `_pause_plan_in_player_party` wrapper), check `PAUSED_IN_PARTY_STATUSES` in `is_unit_eligible_for_excused_departure` (`L111`) and require `not plan.route_stops` (excused departures strictly Routine-only)
  - `backend/app/engine/movement/orchestration.py`: replace `npc_party_member_ids` `= None` wipe (`L410-414`) with `_pause_plan_in_party(..., "paused_in_npc_party")`, pause `player_party_member_ids` as `"paused_in_player_party"`, and skip `PAUSED_IN_PARTY_STATUSES` in `execute_excused_departure_step` (`L41`), `get_in_transit_character_ids` (`L144-158`), and `_advance_solo_units` (`L274-354`)
  - `backend/app/engine/parties/overrides.py` (`L208-239`), `reconciliation.py` (`L533-548`), `cognition_prompts.py` (`L124`), and `backend/app/engine/gm_talk/serialization.py` (`L90`): replace NPC-party `= None` wipes with `_pause_plan_in_party(..., "paused_in_npc_party")`, resume both `PAUSED_IN_PARTY_STATUSES` on departure (`force_resume=True`), and apply `split_transfers[cid]` **only** when `prior_plan is None`
  - `backend/app/db/repos/campaign_spatial/overrides.py` (`L444-460`): replace NPC-party `= None` wipe with paused `"paused_in_npc_party"` and resume both `PAUSED_IN_PARTY_STATUSES`
- [x] Update `backend/app/db/repos/campaign_spatial/parties_and_plans.py`, `campaigns.py`, and `backend/app/routers/campaign_routes/schemas_and_gate.py` + `crud_and_state.py`:
  - `parties_and_plans.py`:
    - `create_npc_party` (`L325-329`): pause members' personal plans (`"paused_in_npc_party"`) instead of setting `movement_plan_json = NULL`
    - `_resolve_npc_party_creation_plan` (`L185-240`): forward `route_stops`, and in Player Mode (`not unlock_lore`) validate **both** `raw_leader_plan.route_stops` AND `raw_leader_plan.routine_entries` against `reachable` regardless of `mode`
    - `disband_party` (`L481-522`): load branch world/edges and unpause+reroute every disbanded member's `paused_in_npc_party` personal schedule in `character_states.movement_plan_json` (`force_resume=True`)
    - `update_character_movement_plan` (`L436-440`): allow saving/clearing a character's personal schedule even while in a Player or NPC party (persisting in paused state)
    - `_validate_and_build_movement_plan`: implement explicit `clear` / `clear_route` / `clear_routine` / partial layer merge + legacy `target_location_ids` hydration
  - `campaigns.py` (`add_campaign_character`, `L656-669`): forward `route_stops` / `clear_*` cleanly
  - `schemas_and_gate.py` (`MovementPlanUpdateRequest`, `L99-129`): add `route_stops`, `clear_route`, `clear_routine`, nullable partial fields, and replace duplicate HH:MM validator with `_sort_and_validate_routine_entries`
- [x] Update `backend/app/services/zcc/campaign_remap_core.py` & `campaign_remap_turns.py`:
  - Remap `route_stops[*].location_id` (adjusting `target_index` / transit state safely) and preserve `days_of_week` and `linger_minutes` in `_remap_movement_plan_dict` and `_remap_gm_movement_proposals_json`
- [x] Update `backend/app/schemas/gm.py`, `backend/app/engine/gm_tools/{definitions,movement_queries,movement_proposals}.py`, `backend/app/routers/campaign_routes/gm_routes.py`, and `backend/app/engine/routine_extractor.py`:
  - Extend `GmMovementPlanProposalDraft` with `route_stops: list[RouteStop]` and `action: Literal["set", "clear", "clear_route", "clear_routine"]`
  - Update `get_movement_plans` & `propose_movement_plan` (+ Player-Mode masking + `confirm` handler) to read/propose layered `routine_entries` (`days_of_week`) + `route_stops` (`linger_minutes`, `label`), allowing personal-schedule proposals for in-party characters with a clear paused-status `validation_warning`
  - Extend Clerk AI Suggest (`routine_extractor.py`, `MovementPlanSuggestRequest`/`Response`) with `preferred_layer`, weekday `days_of_week`, and `route_stops`
- [x] Verify Stage 2: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `.venv/bin/pytest tests/test_parties.py tests/test_offscreen_movement.py tests/test_clock_routines.py tests/test_narrative_routines.py`

---

## Stage 3: Frontend Types, `scheduleHelpers.ts` & Specialized Map Location Picker Modal
- [x] Update `frontend/src/types/party.ts`, `frontend/src/types/appShell.ts`, and `frontend/src/types/gm.ts`:
  - Add `days_of_week`, `RouteStop`, `route_stops`, `"paused_in_npc_party"`, `PAUSED_IN_PARTY_STATUSES`, `clear_route`/`clear_routine` in `MovementPlanUpdatePayload`, `GmMovementPlanProposalDraft` updates, `MovementPlanSuggestPayload`/`Response` updates, and `"schedule"` in `CodexCharacterSubtab` (single definition in `appShell.ts`)
- [x] Create **`frontend/src/utils/scheduleHelpers.ts`** (`<= 350 LOC`; keeps grandfathered `movementHelpers.ts` at `<= 1030 LOC`):
  - Weekday matching (`matchesRoutineDayOfWeek`, preset detection/labels for `Every Day` / `Weekdays` / `Weekends` / single days / custom), `(target_time, days_of_week)` overlap detection, human-readable linger formatting/parsing (`Pass through`, `10m`, `1h 30m`, `24h`), and Dijkstra shortest-path ETA + hop helpers for Route rows & Map Picker previews
  - Update `movementHelpers.ts` (`formatTransitStatusLabel`, `buildUnitMovementOverlays`) within its 1030-LOC budget to render `"paused_in_npc_party"` and omit `PAUSED_IN_PARTY_STATUSES` solo plans from map overlays
- [x] Wire picker hooks into `SpatialTopologyCanvas` & build **`frontend/src/components/map/MapLocationPickerModal.tsx`** + **`frontend/src/components/map/canvas/CanvasPickerPreviewLayer.tsx`** (all new files `<= 450 LOC`; `CanvasLocationNodes.tsx` stays `<= 775 LOC`):
  - Add optional `pickerMode`, `onPickerLocationClick`, `onPickerLocationDoubleClick`, and `pickerPreviewOverlay` on `SpatialTopologyCanvasProps` (`canvasTypes.ts`)
  - In `useCanvasPointerGestures.ts`, when `pickerMode` is true: tapping a container calls `drillIntoContainer(id)` immediately and tapping a location calls `onPickerLocationClick?.(id)`
  - In `CanvasLocationNodes.tsx`, fire `onPickerLocationDoubleClick?.(loc.id)` on double-click when `pickerMode` is true (`<= 10 LOC`)
  - In `CanvasPickerPreviewLayer.tsx`, render origin ring, chained Dijkstra leg polylines, and numbered multi-stop badges (`1`, `2`, `3`)
  - In `MapLocationPickerModal.tsx`: filter both `locations` and visible `containers` (with reachable descendants) strictly to `reachableIds` when `unlockLore == false`, power live search via `filterAndRankMapSearchResults` filtered to `kind === "location"` + breadcrumbs, support single-stop preview/confirm (double-click / `Enter` fast confirm) and sequential multi-stop picking tray (`Undo Last`, `Clear`, `Confirm N Stops`), and register `useOverlayBackHandler` (`id: "map-location-picker"`)
- [x] Verify Stage 3: `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)` and `npm --prefix frontend run arch:check`

---

## Stage 4: Unified `ScheduleEditor`, Character Dossier Tab, Party Management & Sync
- [x] Create modular schedule components under `frontend/src/components/party/` (`<= 450 LOC` each):
  - `ScheduleEditor.tsx` (status strip, Routine table, Route table, collapsible Travel Settings, explicit Save/Discard bar when `!draftMode` and `onDraftChange` emission when `draftMode`, Map Location Picker modal host)
  - `ScheduleStatusStrip.tsx` (clickable `Current Location` pill, Gregorian weekday+clock, live status pill)
  - `RouteStopsTable.tsx` (destination pill opening Map Picker, activity, auto-computed `Travel` ETA + hops or `Hidden`, human-readable `Linger`, status badge, `↑`/`↓` reorder, delete, `+ New` multi-stop picker trigger, `Loop`, `Clear Route`, `AI Suggest`)
  - Upgrade `RoutineStopsEditor.tsx` with `days_of_week` preset dropdown + `M T W T F S S` custom chips + `(time, day)` overlap validation + optional Map Location Picker button (`onPickLocation`)
  - Slim `MovementPlanEditor.tsx` (from `844 LOC` to a `<= 120 LOC` compatibility wrapper delegating to `ScheduleEditor.tsx`)
  - Update `PartyPlanSummary.tsx` to handle `"paused_in_npc_party"` and show secondary `then Routine` badge when a Route overrides a Routine
- [x] Wire Character Dossier `Schedule` tab & bidirectional Party Management navigation:
  - Create `frontend/src/components/world/codexCharacter/CampaignCharacterScheduleTab.tsx` (in-party warning banner for Player vs NPC party + dirty-guarded quick-link + `ScheduleEditor`)
  - Update `useShellModals.ts` + `CampaignModalsHost.tsx`: add `partyModalFocusPartyId`, `partyModalFocusNonce`, `handleOpenPartyModal(partyId?)`, `handleOpenCharacterSchedule(characterId)`
  - Thread `visitedLocationIds`, `edges`, `revealedEdgeIds`, `parties`, `worldTimestamp`, `onPatchCharacterMovementPlan`, `onSuggestMovementPlan`, `onOpenPartyModal` through `WorldInspectorModal.tsx` (`worldInspectorActions.ts` / `useWorldInspectorState.ts`) → `WorldCodexTab.tsx` / `useWorldCodexData.ts` → `CodexDetailPane.tsx` → `CodexCharacterDetail.tsx` (`<= 1203 LOC`, re-exporting `CodexCharacterSubtab` from `types/appShell.ts`, adding `Schedule` tab in `Live` row)
  - Update `PartyManagementModal.tsx` (`<= 350 LOC`), `usePartyManagementState.ts`, `NpcPartiesSection.tsx` (embedding `ScheduleEditor` + auto-expanding `initialFocusPartyId`), and `SoloCharactersSection.tsx` (compact overview + **`Manage Schedule →`** button calling `onOpenCharacterSchedule`)
- [x] Sync `AddCampaignCharacterModal.tsx` (using `ScheduleEditor` in `draftMode` under `!isSameRoom && locationId`) and `GmMovementProposalCard.tsx` (layered `RouteStop` + weekday `RoutineStopsEditor` + `clear_route`/`clear_routine` actions)
- [x] Add modular CSS in `frontend/src/styles/{08-world-codex,13-parties-and-map-search,15-responsive}.css` (zero `!important`)
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-parties` & `gm-neuromancer`) and run `npm --prefix frontend run mechanics:export`

---

## Stage 5: Comprehensive Tests, Verification & Architecture Docs
- [x] Backend tests (`backend/tests/test_schedule_refinement.py` + updates to existing movement/party tests):
  - Weekday recurrence validation, `(time, day)` overlap rejection, sparse 7-day rollover & smart catch-up parity
  - Layered Route + Routine precedence, per-stop `linger_minutes` on intermediate and final stops (`target_index` stays on dwelling stop), mid-turn Route completion handoff → Routine smart catch-up, looping Route override, Routine-only `"excuse_self"` gating
  - Party membership pause/resume across **all** paths (`create_npc_party`, `advance_all_offscreen_movements`, `disband_party`, `resolve_location_override_movement`, `resolve_phase5_spatial_and_parties`, `override_character_location`, `update_character_movement_plan` while in party, `split_transfers` precedence)
  - Player-mode masking on `route_stops`, `inherit_leader_movement_plan` dual-layer secret check, GM tools/proposals, `.zcc` round-trip remapping, and legacy `MovementPlan` hydration
- [x] Frontend Vitest suites (`frontend/src/components/__tests__/scheduleRefinementUi.test.tsx` + updates to existing UI tests):
  - `CodexCharacterDetail` `Schedule` tab, in-party warning banners (Player vs NPC party) & quick-link navigation
  - `ScheduleEditor`, `RouteStopsTable`, `RoutineStopsEditor` (weekday presets/custom chips, overlap warning, per-stop linger formatting, ETA/hops, dirty Save/Discard bar, `Clear Route`, `Loop`, `draftMode`)
  - `MapLocationPickerModal` + `CanvasPickerPreviewLayer` (Player-Mode secret filtering in live search & containers, container drill-down vs Level 0 select, single-stop preview/confirm, sequential multi-stop picking)
  - `PartyManagementModal` NPC party `ScheduleEditor` (`initialFocusPartyId`), `SoloCharactersSection` `Manage Schedule →` jump, and `PartyManagementModal.tsx <= 350 LOC` assertion
- [x] Run full verification suite inside `.worktrees/offscreen-schedule-refinement/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check` (if routes/modules/docstrings changed)

---

## Planned `../cybercantina-wiki` Updates (Apply at Merge Time)
- [x] **`Live-Inspector-Map-and-Timeline.md`**: Document the new Character Dossier `Schedule` tab (`Current | Inventory | Memories | Schedule`), the in-party warning banners & bidirectional quick-links to/from Party Management, the unified NPC Party Schedule view, and the Map Location Picker (live cross-depth search, container drill-down, path/ETA preview, and sequential multi-stop picking for Routes).
- [x] **`Playing-Directing-and-Mechanics.md`**: Document the layered Routine + Route model (Routine as baseline, Route as temporary override with per-stop linger and optional loop, automatic Route → Routine smart catch-up handoff), weekday recurrence (`Every Day`, `Weekdays`, `Weekends`, custom days), Routine-only excused departures, and non-destructive pausing/resuming of personal schedules inside both Player and NPC parties.
- [x] **`First-Campaign-and-Interface-Tour.md`**: Update the Character Dossier Live tabs overview and Party Management tour to reference the `Schedule` tab and quick-links.
