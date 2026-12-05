---
feature: offscreen-schedule-refinement
target_version: 0.86.0
document_type: review
status: completed
last_updated: 2026-12-05
---

# Pre-Implementation Review — Off-Screen Schedule Refinement

**Builds On:** [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Backward Compatibility, Dual-Track State & Final-Stop Linger State Machine
- **Trap A (Legacy Snapshots & Tests):** Existing SQLite `character_states.movement_plan_json`, `world_state_snapshots.parties_json`, `.zcc` exports, and test suites construct `MovementPlan(mode="manual", target_location_ids=[...], dwell_minutes=15)` or `MovementPlan(mode="routine", routine_entries=[...])` without `route_stops` or `days_of_week`. Currently `MovementPlan._normalize_targets_and_state` (`backend/app/schemas/party.py:161-204`) wipes `routine_entries` whenever `mode != "routine"` and wipes `target_location_ids` whenever `mode == "routine"`.
- **Trap B (Final-Stop Linger & Premature `target_index` Advance in `advancement.py`):** Currently `advancement.py:275-286` and `350-356` skip dwelling completely on the final non-looping stop (`if not state.eff_loop and state.target_index >= len(state.targets) - 1: state.status = "arrived"`), and `advancement.py:287-295` increments `target_index` *before* entering `"dwelling"`. Under per-stop `linger_minutes`, arriving at stop `i` (intermediate OR final) must dwell at `target_index = i` for `route_stops[i].linger_minutes` so the UI highlights stop `i` as `Lingering`, and only advance `target_index` (or complete the Route → hand off to Routine) inside `_step_direct_dwell` when `dwell_remaining <= 1e-9`! Likewise `_compute_cycle_duration_without_player` (`advancement.py:112`) currently adds flat `plan.dwell_minutes` instead of `route_stops[idx].linger_minutes`.
- **Trap C (Mid-Turn Route → Routine Handoff Clock & State Reset):** When a non-looping Route finishes mid-turn on a long time skip, handing off to `routine_entries` must pass the exact mid-turn handoff timestamp (`anchor_clock + timedelta(minutes=(elapsed_minutes - state.remaining))`) and `state.remaining` minutes into `advance_routine_movement_plan`, after clearing `route_stops`, `target_location_ids`, `loop`, `dwell_remaining_minutes`, and stale `delayed_*` cues.
- **Mitigation:**
  - Hydrate legacy `target_location_ids` + `dwell_minutes` into `route_stops` inside `MovementPlan._normalize_targets_and_state` when `route_stops` is empty, mirror `target_location_ids` from `route_stops`, derive effective `mode` without deleting `routine_entries`, and keep `build_movement_plan` / `reroute_movement_plan_after_relocation` backward-compatible with default keyword args.
  - Refactor `_complete_direct_leg`, `_step_direct_tick`, `_step_direct_dwell`, and `_compute_cycle_duration_without_player` in `advancement.py` to keep `target_index = i` during stop `i`'s `linger_minutes`, handle `route_stops[0].linger_minutes > 0` when starting at `route_stops[0].location_id`, and hand off cleanly to `advance_routine_movement_plan` at the exact mid-turn timestamp when the final non-looping stop's linger completes.

### 2. Weekday Routine Rollover, Sparse Schedules & Overlap Validation
- **Trap A (Sparse Weekday Schedules & 7-Day Parity):** Existing `routines.py` (`_find_earliest_occurrence_strictly_after`, `_next_occurrence_after`, `_resolve_anchor_occurrence`) assumes every `RoutineEntry` fires daily (`timedelta(days=1)`). For a `Sundays`-only entry (`days_of_week=[6]`), the next occurrence is up to **7 days** away, and `_resolve_anchor_occurrence`'s old `days_behind = int(... // 86400)` shift (`routines.py:109`) breaks weekday parity!
- **Trap B (`Every Day` vs. Specific Day Overlap & Duplicated Validator):** A naive time-string check misses overlaps between `days_of_week=None` (`Every Day`) and `[6]` (`Sundays`), or `[0..4]` (`Weekdays`) and `[0]` (`Mondays`). Also, `schemas_and_gate.py:110-129` duplicates the `HH:MM` uniqueness validator separately from `schemas/party.py:99-111`.
- **Mitigation:**
  - Normalize `[0,1,2,3,4,5,6]` and `[]` to `None`, validate `(target_time, days_of_week)` non-overlap via 7-day set intersection in `_sort_and_validate_routine_entries` (`schemas/party.py`), and delegate `MovementPlanUpdateRequest` (`schemas_and_gate.py`) to that single canonical validator.
  - Scan `0..7` days forward in `_find_earliest_occurrence_strictly_after` and `_next_occurrence_after` to match `candidate.weekday()`, and fast-forward `_resolve_anchor_occurrence` strictly in **7-day multiples** (`weeks_behind * 7` days) in `O(1)` time.
  - Place matching frontend weekday & overlap helpers in `frontend/src/utils/scheduleHelpers.ts`.

### 3. Comprehensive Party Pause/Resume Coverage (All 4 Wipe Sites + All 6 Pause-Guard Sites)
- **Trap A (Missed Wipe Sites & `disband_party`):** Solo plans are wiped not only in `orchestration.py:410-414` and `create_npc_party` (`parties_and_plans.py:325-329`), but also in **three other backend call sites**:
  - `backend/app/engine/parties/overrides.py:208-210` (`resolve_location_override_movement`)
  - `backend/app/engine/parties/reconciliation.py:533-534` (`resolve_phase5_spatial_and_parties`)
  - `backend/app/db/repos/campaign_spatial/overrides.py:444-446` (`override_character_location`)
  And `disband_party` (`parties_and_plans.py:481-522`) never touches `character_states` at all, so disbanded NPC members' `paused_in_npc_party` schedules would stay permanently frozen!
- **Trap B (Missed `"paused_in_player_party"`-Only Checks):** Six engine/repo/UI guards hardcode `"paused_in_player_party"` explicitly instead of checking both party-pause statuses: `orchestration.py:41`, `plan_builder.py:414`, `advancement.py:447`, `routine_advancement.py:653`, `lifecycle.py:111`, `cognition_prompts.py:124`, `gm_talk/serialization.py:90`, `overrides.py:230`, `reconciliation.py:542`, and `campaign_spatial/overrides.py:456`.
- **Trap C (Disband / Split Plan Collision):** `split_transfers` (`lifecycle.py:338-353`, `504-510`) transfers an NPC party's plan onto a newly solo member, which would clobber that member's preserved personal schedule if checked ahead of `prior_plan`.
- **Mitigation:**
  - Define canonical `PAUSED_IN_PARTY_STATUSES = ("paused_in_player_party", "paused_in_npc_party")` + `is_plan_paused_in_party` in `schemas/party.py` and `_pause_plan_in_party(plan, status)` in `parties/lifecycle.py`.
  - Update **every single one** of the 4 wipe sites and 10 pause-check sites listed above so NPC-party membership transitions solo plans to `"paused_in_npc_party"` (never `None`), `get_in_transit_character_ids` and `_advance_solo_units` ignore all `PAUSED_IN_PARTY_STATUSES`, `disband_party` unpauses+reroutes members' personal plans in SQLite (`force_resume=True`), and `split_transfers` only applies when `prior_plan is None`.
  - Allow `update_character_movement_plan` (`parties_and_plans.py:436-440`) and `propose_movement_plan` (`movement_proposals.py:88-100`) to edit/propose a character's personal schedule while in a party (persisting in paused state with a clear UI/warning notice).

### 4. Player-Mode Spoiler Masking Across Engine, `inherit_leader_movement_plan`, GM Proposals & Map Picker
- **Trap A (`inherit_leader_movement_plan` Bypass):** `_resolve_npc_party_creation_plan` (`parties_and_plans.py:223-233`) checks `raw_leader_plan.routine_entries` **only when `raw_leader_plan.mode == "routine"`**. Under layered plans, a leader with a public Route over a secret Routine would bypass the Player-Mode check and inherit the secret Routine into the new party!
- **Trap B (Route Stops & Map Picker Search/Container Oracle):** `mask_movement_plan_for_player` (`masking.py`) does not yet mask `route_stops` (`location_id`, `label`), and `MapLocationPickerModal` would leak secret rooms or secret-only containers if unfiltered `locations`/`containers` are passed to `SpatialTopologyCanvas` or `filterAndRankMapSearchResults` (`mapSearch.ts`).
- **Mitigation:**
  - In `_resolve_npc_party_creation_plan` (`parties_and_plans.py:223-233`), validate **both** `raw_leader_plan.route_stops` AND `raw_leader_plan.routine_entries` against `reachable` when `not unlock_lore`, regardless of active track.
  - Mask secret `route_stops` (`SECRET_ROUTINE_LOCATION_SENTINEL`, `label: None`) in `mask_movement_plan_for_player` and `mask_gm_movement_proposals_for_player`, and display `Hidden` (no ETA/hops) in `ScheduleEditor`.
  - In `MapLocationPickerModal`, intersect both `locations` and visible `containers` (retaining containers that hold >= 1 reachable descendant) with `reachableIds` when `unlockLore == false`, and filter `filterAndRankMapSearchResults` strictly to `kind === "location"` within that reachable pool.

### 5. Frontend Prop Threading, `SpatialTopologyCanvas` Picker Mode & Nested Overlay Hygiene
- **Trap A (Missing Prop Chain Into `WorldCodexTab`):** Today `WorldInspectorModal` / `WorldCodexTab` / `useWorldCodexData` do **not** receive `visitedLocationIds`, `onPatchCharacterMovementPlan`, `onSuggestMovementPlan`, or `onOpenPartyModal`, and `WorldCodexTab` does not receive `edges`, `revealedEdgeIds`, `parties`, or `worldTimestamp`.
- **Trap B (`SpatialTopologyCanvas` Edit Coupling & Gesture Conflict):** `SpatialTopologyCanvas` runs `useCanvasPointerGestures` and `CanvasLocationNodes` / `CanvasNodesLayer` assuming drag/selection behavior (single-click container selects container rather than drilling, double-click container drills; location double-click does nothing).
- **Trap C (Nested `Esc`/Back & Dirty Cross-Modal Navigation):** Pressing `Esc` inside `MapLocationPickerModal` over `WorldInspectorModal` or `PartyManagementModal` must not dismiss the parent modal or drop dirty schedule edits; clicking `Open Party Schedule →` while dirty must prompt before switching modals.
- **Mitigation:**
  - Wire `partyModalFocusPartyId`, `partyModalFocusNonce`, `handleOpenPartyModal`, and `handleOpenCharacterSchedule` in `useShellModals.ts` + `CampaignModalsHost.tsx`, and thread all spatial/mutation props cleanly through `WorldInspectorModal` → `WorldCodexTab` / `useWorldCodexData` → `CodexDetailPane` → `CodexCharacterDetail` → `CampaignCharacterScheduleTab`.
  - Add minimal opt-in picker hooks to `SpatialTopologyCanvasProps` (`pickerMode`, `onPickerLocationClick`, `onPickerLocationDoubleClick`, `pickerPreviewOverlay`): in `useCanvasPointerGestures.ts`, tapping a container in `pickerMode` drills immediately and tapping a location calls `onPickerLocationClick`; in `CanvasLocationNodes.tsx`, double-click calls `onPickerLocationDoubleClick`; render all origin rings, chained Dijkstra legs, and `1/2/3` badges in a separate sibling `CanvasPickerPreviewLayer.tsx`.
  - Register `MapLocationPickerModal` with `useOverlayBackHandler` (`id: "map-location-picker"`) and guard dirty schedule state on cross-modal jumps.

### 6. Grandfathered Code-Budget Ceilings (`scripts/code_budget_baseline.json`) & Architecture Docs
- **Trap:** `scripts/check_code_budgets.py` enforces `<= 800 LOC` for new files and **strict non-growth** on grandfathered files in `scripts/code_budget_baseline.json`:
  - `CodexCharacterDetail.tsx`: **1203 LOC** (currently at cap!)
  - `movementHelpers.ts`: **1030 LOC** (currently at cap!)
  - `MovementPlanEditor.tsx`: **844 LOC** (currently at cap!)
  - `codexHelpers.ts`: **1051 LOC** (currently at cap!)
  - `CanvasLocationNodes.tsx`: **760 LOC** (only 40 LOC below 800-LOC cap!)
  - `PartyManagementModal.tsx`: **350 LOC** test assertion in `modalsCodexAndStylesDecomposition.test.tsx:516`!
  - `CampaignCharacterStateTab.tsx`: **1091 LOC** (at cap!)
- **Mitigation:**
  - Place ALL new frontend schedule/weekday/linger/Dijkstra-ETA pure logic in **`frontend/src/utils/scheduleHelpers.ts`** (`<= 350 LOC`), leaving `movementHelpers.ts` at `<= 1030 LOC`.
  - Implement `CampaignCharacterScheduleTab.tsx`, `ScheduleEditor.tsx`, `RouteStopsTable.tsx`, `ScheduleStatusStrip.tsx`, `TravelSettingsPanel.tsx`, `MapLocationPickerModal.tsx`, and `CanvasPickerPreviewLayer.tsx` as focused modules (`<= 450 LOC` each).
  - Replace `MovementPlanEditor.tsx`'s body with a thin compatibility wrapper (`<= 120 LOC`) delegating to `ScheduleEditor.tsx` (reducing baseline LOC cleanly!).
  - Keep `CodexCharacterDetail.tsx <= 1203 LOC` (remove duplicate `CodexCharacterSubtab` type definition by re-exporting from `types/appShell.ts`, and mount `CampaignCharacterScheduleTab`), keep `CanvasLocationNodes.tsx <= 775 LOC`, keep `PartyManagementModal.tsx <= 350 LOC`, keep Python functions `<= 150 LOC`, and run `check_code_budgets.py --check` + `generate_arch_docs.py --check` after adding new modules.

### 7. `.zcc` Remapping, UI Status Surfaces & Clean-Room Verification
- **Mitigation:**
  - Update `_remap_movement_plan_dict` (`campaign_remap_core.py`) and `_remap_gm_movement_proposals_json` (`campaign_remap_turns.py`) to remap `route_stops[*].location_id` and preserve `days_of_week` + `linger_minutes`.
  - Update `PartyPlanSummary.tsx` & `buildUnitMovementOverlays` (`movementHelpers.ts`) so active Routes with a baseline Routine show a secondary indicator (`then Routine`), `"paused_in_npc_party"` renders cleanly, and paused personal schedules never render ghost polylines on the map.
  - Keep CSS strictly inside `08-world-codex.css`, `13-parties-and-map-search.css`, and `15-responsive.css` with zero `!important`, verify clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, and `pytest`, and defer `../cybercantina-wiki` edits until merge time.
