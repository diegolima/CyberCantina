---
feature: clock-routines
epic: offscreen-movement-and-routines
github_issue: 3
target_version: TBD
document_type: plan
status: draft
last_updated: 2026-12-02
---

# Implementation Plan — Clock-Driven Routines & Schedule Pressure

**Epic:** [Off-Screen Movement & Routines](../../epics/offscreen-movement-and-routines.md)  
**GitHub Issue:** [#3](https://github.com/diegolima/CyberCantina/issues/3)

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/clock-routines` (`feat/clock-routines`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md` (updated after adversarial pre-implementation audit)
- [x] Obtain explicit user approval before editing production code

## Stage 1: Backend Leaf Schemas, `tach.toml` & Pure Clock-Routine Engine
- [x] Extend `backend/app/schemas/party.py`:
  - Add `RoutineEntry` (`target_time` validated & normalized `HH:MM`, `location_id`, `label: str | None`) and `StartingRoutineSpec` (`routine_entries`, `unit_speed_modifier`)
  - Add `routine: StartingRoutineSpec | None = None` to `StartingNpcPartySpec`
  - Extend `MovementPlan` with `routine_entries`, `scheduled_departure_at`, `scheduled_arrival_at`, `delayed_target_location_id`, `delayed_target_time`, `delayed_label`, `intended_departure_time`, `late_by_minutes` and `@model_validator` rules (`mode == "routine"` requires non-empty unique `target_time` sorted ascending and clears `target_location_ids`; `mode == "manual"` clears Mode 2 schedule/delay fields; legacy JSON without Mode 2 keys hydrates cleanly)
- [x] Update `backend/tach.toml`: add ONLY `"app.engine.world_clock"` to `app.engine.movement`'s `depends_on` (preserving acyclic boundaries cleanly)
- [x] Implement Mode 2 in `backend/app/engine/movement.py`:
  - Export `is_world_clock_parseable` / `parse_routine_world_timestamp` wrappers from `world_clock` so `app.db`, `app.engine.parties`, and `app.routers.campaign_routes` stay `tach`-compliant without extra dependency edges
  - `_resolve_next_routine_occurrence(...)` across midnight boundaries & strict forward creation anchoring (`scheduled_arrival_at > now_dt`)
  - `evaluate_routine_schedule_state(...) -> RoutineCueState` (already-at-target silence, `<= 30m` upcoming window, overdue `late_by_minutes`, multi-stop rollover skipping stale superseded stops, secret-target check)
  - `build_movement_plan(...)` Mode 2 support (`world_timestamp`, unparseable clock `ValueError`, consistent upcoming tight-window evaluation, deleted-target `blocked` guard)
  - `advance_routine_movement_plan(...)` & `advance_all_offscreen_movements(..., prev_world_timestamp=None, new_world_timestamp=None, delay_check_party_ids=(), delay_check_character_ids=())`:
    - Co-located Mode 2 units in `skip_*` that remained at `new_player_location_id` refresh `status = "paused_on_scene"`, `delayed_*`, `late_by_minutes`, and multi-stop rollover against `new_world_timestamp` with zero physical movement
    - Smart catch-up once the player leaves (`paused_on_scene` resume: skip stale stops past next departure, or depart immediately if inside missed slot)
    - Multi-day `>= 1440m` fast-forward ONLY when `player_location_id` is absent from all cycle legs/stops; edge-by-edge stepping & immediate chained departure on tight overlaps (`scheduled_departure_at <= arrival_clock`) under `MIN_EFFECTIVE_LEG_MINUTES = 0.01` and `MAX_TICK_STEPS = 512`
    - Deleted target mid-campaign transitions to `blocked` clearing `delayed_*`; unparseable live clock pauses gracefully (`blocked`)
  - `reroute_movement_plan_after_relocation(..., world_timestamp=None)` Mode 2 support (bypass Mode 1's `status == "arrived" and not plan.loop` early return for `mode == "routine"`, recompute `scheduled_*` and re-evaluate delay cleanly)
  - `mask_movement_plan_for_player(...)` Mode 2 support: redact BOTH `location_id` (`"__secret__"`) AND `label` (`None`) on entries outside `non_secret_reachable_ids`, preserve `target_index` clamped to `len(masked_entries)` (never clobbered by `len(filtered_targets) == 0`), clear secret `delayed_target_location_id` / `delayed_label`, and redact `status_reason` if any `routine_entries[*].location_id` is secret
- [x] Verify Stage 1: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and Mode 2 unit tests pass

## Stage 2: Turn 0 Creation, Phase 5 Clerk, All Relocation Hooks, Cognition & Zone 4
- [x] Extend `create_campaign` (`backend/app/db/repos/campaigns.py`) with `character_routines: dict[str, StartingRoutineSpec] | None = None` and `StartingNpcPartySpec.routine`:
  - Validate parseable `world.global_rules.starting_timestamp`, `len(spawn_pool) >= 2`, strict Step 3 spawn-pool membership (`ForbiddenMovementPlanError` from `app.db.repos.base` → `403`), solo-vs-party exclusivity & valid locations (`ValueError` → `422`), and attach anchored Turn 0 plans (`in_transit = False`, no Turn 0 warping) onto `root_parties` & `char_states_to_insert`
- [x] Update `backend/app/engine/parties.py`:
  - Add `world_timestamp: str | None = None` to `resolve_phase5_spatial_and_parties` and `resolve_location_override_movement`, plus thread `world_timestamp` into all 9 `reroute_movement_plan_after_relocation` sites in `parties.py` (player-party pause/resume, `2 -> 1` split transfer, room splits, map-move / OOC teleport landing on unit room re-evaluating Mode 2 delay)
  - Extend `render_cognition_party_context(...)` (`world_timestamp`, `world_edges`, `location_names`, `non_secret_reachable_location_ids`) and `render_zone4_party_and_movement_blocks(...)` (`character_states`, `world_timestamp`, `world_edges`, `location_names`, `non_secret_reachable_location_ids`) with optional kwargs: evaluate live Mode 2 status against `world_timestamp`, preserve `shared_goal`/`arc_objective`, emit `<= 30m` upcoming & overdue cues using strictly personal framing for solo NPCs (zero `"party"`), and redact secret targets & labels to `"an urgent engagement"`
- [x] Update `backend/app/engine/clerk/pipeline.py`:
  - Pass `prev_world_timestamp = parent_turn.world_snapshot.world_timestamp`, `new_world_timestamp`, and on-scene non-moving unit sets into `advance_all_offscreen_movements` (distinguishing units that left via `move_to_neighbor` / `follow_player` whose plans were handled in `resolve_phase5_spatial_and_parties`)
  - Persist/merge delay-only `movement_plan` updates cleanly into `updated_states_by_char` via `model_copy(update=...)`
- [x] Plumb `world_timestamp`, `character_states`, `world_edges`, `location_names`, and `non_secret_reachable_location_ids` from:
  - `backend/app/engine/cognition/runner.py` & `backend/app/routers/campaign_routes/turn_streaming.py` (including passing `world_timestamp` into `resolve_location_override_movement` at `L278`)
  - `backend/app/engine/context/assembler.py` (`assemble_turn_context` & `assemble_narrator_context`) & `backend/app/engine/context/zone4_ephemeral.py`
- [x] Update `backend/app/db/repos/campaign_spatial.py`: thread `world_timestamp = leaf_turn.world_snapshot.world_timestamp` into `override_character_location`, `override_campaign_location`, `create_npc_party`, `_validate_and_build_movement_plan`, `update_party_movement_plan`, and `update_character_movement_plan`; enforce parseable clock (`422` when `mode == "routine"` on custom calendar) and validate `raw_leader_plan.routine_entries[*].location_id` & overrides on `inherit_leader_movement_plan` in Player Mode (`ForbiddenMovementPlanError` → `403`)
- [x] Verify Stage 2: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and Clerk/Turn 0/Relocation/Cognition/Zone 4 tests pass

## Stage 3: Campaign API, Complete Spoiler Masking, GM Tools & `.zcc` v2
- [x] Extend `CampaignCreateRequest` (`character_routines`) and `MovementPlanUpdateRequest` (`mode`, `routine_entries`) in `backend/app/routers/campaign_routes/schemas_and_gate.py`
- [x] Update `backend/app/routers/campaign_routes/crud_and_state.py`:
  - In `create_campaign`: validate `req.character_routines` & `req.starting_npc_parties[*].routine` **BEFORE line 178 (`generate_clerk_starting_placement` LLM call)** raising `403` for out-of-spawn-pool stops and `422` for unparseable clock / `< 2` spawn pool / party conflict / unknown character, and catch `ForbiddenMovementPlanError` (`403`) on `repo.create_campaign`
  - Thread `mode` & `routine_entries` in `update_campaign_party_movement_plan` and `update_campaign_character_movement_plan` (`L500, L540`)
- [x] Verify/extend complete Player-Mode masking:
  - `backend/app/db/repos/turns.py` (`_filter_turns_secret_movement_state` across `get_campaign_state_bundle`, `get_campaign_turn_delta`, and `mask_turn_node_for_player` for bookmark responses)
  - `backend/app/engine/gm_talk.py` (`_format_character_detail` `L746` & off-screen block `L1321`: show Mode 2 stops, next departure & `late_by_minutes` in GM Mode; neutral masked status in Player Mode)
  - `backend/app/engine/gm_tools.py` (`get_campaign_entity` `L513`: delegate Player-Mode `movement_plan` serialization to `mask_movement_plan_for_player(...).model_dump()`)
- [x] Update `_remap_movement_plan_dict` in `backend/app/services/zcc_campaign_io.py`: remap `routine_entries[*].location_id` and `delayed_target_location_id` (returning `None` if a Mode 2 plan has zero valid entries left after remap; clearing `delayed_*` if delayed target unmapped; preserving pre-Mode-2 `.zcc` compatibility)
- [x] Verify Stage 3: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and API/masking/GM/`.zcc` tests pass

## Stage 4: Frontend Types, Pure Helpers, `MovementPlanEditor` & `NewCampaignModal` Step 3
- [x] Update TypeScript types in `frontend/src/types/{party,turn,index}.ts` (`RoutineEntry`, `StartingRoutineSpec`, Mode 2 `MovementPlan` & `MovementPlanUpdatePayload`, `CampaignCreateRequest.character_routines`, `StartingNpcPartySpec.routine`) and `frontend/src/api/campaigns.ts`
- [x] Extend pure downward-only `frontend/src/utils/movementHelpers.ts` (zero `src/components/` imports):
  - `parseWorldTimestamp`, `isWorldClockParseable`, `isSecretRoutineLocationId`
  - `detectRoutineOverlapWarnings` (client-side Dijkstra shortest-path durations & overlap warnings)
  - `evaluateRoutineSchedulePreview` & `computeCharacterSchedulePill` (already-at-target silence, `<= 30m` `"Due HH:MM"`, overdue `"Late Xm · HH:MM"`, secret/`"__secret__"` redaction)
  - Update `formatTransitStatusLabel(plan, locNameById, allowedLocationIds, worldTimestamp?)` for Mode 2 (`"Due <Target> · HH:MM"` / `"Due HH:MM"`, never `"Waiting (1m)"` or `"__secret__"`) and `buildUnitMovementOverlays` for Mode 2 dashed cycle edges
- [x] Upgrade `frontend/src/components/party/MovementPlanEditor.tsx`:
  - Mode toggle (`Manual Waypoints` vs `Daily Clock Routine`) with optional `worldTimestamp?: string | null` and clear lock explanation on custom calendars
  - Chronological `HH:MM` + destination + optional `Label` rows, duplicate-time guard, `"__secret__"` filtering + redacted-stop notice before save, non-blocking tight-overlap warning banner, speed, and link overrides
- [x] Upgrade `frontend/src/components/NewCampaignModal.tsx` & `newCampaignHelpers.ts`:
  - Step 3 optional Daily Routine builder on NPC Parties and Solo Off-Screen Characters (shown/enabled when starting clock is parseable and `availableSpawnLocations.length >= 2`; stop dropdowns restricted strictly to `availableSpawnLocations`; auto-reconciled on world/character/party/spawn edits)
- [x] Verify Stage 4: `npm --prefix frontend run arch:check && npm --prefix frontend run build && npm --prefix frontend test`

## Stage 5: `PartyManagementModal`, Live Inspector, Codex, GM Map, CSS & Mechanics Docs
- [x] Thread optional `worldTimestamp` from `frontend/src/App.tsx` to `PartyManagementModal`, `LiveInspector`, `WorldInspectorModal`, and `SpatialTopologyView`
- [x] Update `frontend/src/components/party/PartyManagementModal.tsx` with `worldTimestamp` prop, chronological routine summary, upcoming/overdue badges (zero `"party"` wording on solo cards), and live Mode 2 editing
- [x] Update `frontend/src/components/inspector/{LiveInspector,CharacterRow}.tsx`:
  - Add optional `schedulePill` prop on `CharacterRow.tsx` (`Here`: compact `"Due HH:MM"` / `"Late Xm · HH:MM"` only when not already in target room; secret target tooltips redacted in Player Mode)
  - `Elsewhere (N)`: Mode 2 transit or `"Due <Target> · HH:MM"` (`"Due HH:MM"` when masked)
- [x] Update Codex state chain (`frontend/src/components/world/codexHelpers.ts` `buildCampaignCharacterEntries` → `CodexCharacterDetail.tsx` → `frontend/src/components/world/codexCharacter/CampaignCharacterStateTab.tsx`) to pass/render `schedulePill` and Mode 2 schedule summary alongside `arc_objective` (strictly masked when `!unlockLore`)
- [x] Update GM Map (`frontend/src/components/map/MapDetailsDrawer.tsx` `L2727` matching `ov.plan.routine_entries?.some(e => e.location_id === selectedLocation.id)` with optional `worldTimestamp`, plus `SpatialTopologyCanvas.tsx` rendering dashed routine cycles via `buildUnitMovementOverlays` strictly when `unlockLore === true`)
- [x] Add modular CSS in `frontend/src/styles/{06-inspector-and-lore,13-parties-and-map-search}.css` (zero `!important`, `css:audit` clean)
- [x] Update `spatial-parties` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and run `npm --prefix frontend run mechanics:export`

## Stage 6: Verification Matrix & Planned Merge-Time Docs
- [x] Comprehensive backend suite (`backend/tests/test_clock_routines.py` + full `backend/tests` run):
  - `RoutineEntry` time validation, duplicate-time `422`, chronological sorting, custom-calendar `422` & runtime graceful pause
  - `create_campaign` Step 3 pre-LLM `403`/`422` gates & Turn 0 anchor (no warping, forward-anchored lateness rules); `create_npc_party` explicit Mode 2 + `inherit_leader_movement_plan` Player-Mode `403` guard
  - Departure ahead of arrival by Dijkstra `travel_minutes`, midnight wraparound, multi-day `1440m+` fast-forward with/without player-on-cycle interception, tight overlaps departing immediately, deleted target `blocked` guard
  - Co-located `skip_*` hold updating `delayed_*` / `late_by_minutes`, already-at-target silence, `<= 30m` upcoming reminder, multi-stop rollover skipping stale stops, smart catch-up once player leaves, solo vs party zero `"party"` leakage
  - Complete secret stop + `"__secret__"` + `label` redaction across Cognition, Zone 4, `get_campaign_state_bundle`, `get_campaign_turn_delta` (SSE), `mask_turn_node_for_player` (bookmarks), `gm_talk`, and `gm_tools`
  - All 11 relocation sites, OOC overrides, in-turn map-move (`resolve_location_override_movement`), player-party pause/resume, `2 -> 1` split transfer, and `.zcc` v2 export/import remapping (including empty-after-remap `None` guard)
- [x] Comprehensive frontend suite (`arch:check`, `css:audit`, `build`, `vitest` covering `movementHelpers.ts`, `NewCampaignModal` Step 3 reconciliation, `MovementPlanEditor` Mode 1/2 + `"__secret__"` handling + overlap warnings, `PartyManagementModal`, `CharacterRow` `Here`/`Elsewhere` pills, `CodexCharacterDetail` / `CampaignCharacterStateTab`, `MapDetailsDrawer` Mode 2 GM-only filter & projection)
- [ ] *(Optional before merge)* Live Playwright E2E check on isolated port
- [x] Regenerate & verify architecture docs: `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [ ] **Planned Merge-Time Documentation Updates** *(deferred until merge to keep parallel worktrees conflict-free)*:
  - `docs/epics/offscreen-movement-and-routines.md`: mark Feature #3 row `completed`, link `docs/features/<semver>-clock-routines/FRD.md`, record any newly settled invariants.
  - `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: document optional Step 3 Daily Routine setup (parseable clock + `>= 2` spawn locations prerequisite).
  - `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: document Mode 2 clock routines (`HH:MM` stops, custom-calendar Mode 1 fallback), `<= 30m` upcoming reminders, delay-on-interaction lateness cues, smart catch-up, and secret-stop redaction.
  - `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: document Live Inspector `Here` upcoming/overdue pills, `Elsewhere` next-stop labels, Codex Current schedule display, and GM Map routine loop overlays.
