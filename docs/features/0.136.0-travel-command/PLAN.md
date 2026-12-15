---
feature: travel-command
target_version: 0.136.0
document_type: plan
status: completed
last_updated: 2026-12-15
---

# Implementation Plan — Multi-Hop `/travel` Command & `Travel to…` Map Picker

**Feature Spec:** [FRD.md](./FRD.md) | **Architectural Review:** [REVIEW.md](./REVIEW.md)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/travel-command` (`feat/travel-command`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Static Routing, Guardrails & Multi-Hop SSE Execution *(AC-1, AC-2, AC-3, AC-5, AC-6, AC-10)*
*(Preserve `backend/tach.toml` layering and keep all `.py` modules `<= 800` LOC / functions `<= 150` LOC.)*

- [x] **Request Schema & Context Validation (`backend/app/schemas/turn/records_and_requests.py`, `backend/app/routers/campaign_routes/turn_exec/context_setup.py`):**
  - Add `fast_travel_target_location_id: str | None = Field(default=None, max_length=128)` to `TurnSubmitRequest`.
  - Update `_validate_and_finalize_user_message` (`context_setup.py:489–527`) to allow empty/omitted `user_message` when `fast_travel_target_location_id` is set instead of rejecting with HTTP 400 before `try_execute_fast_travel_stage` runs.
- [x] **Static Fast-Travel Routing (`backend/app/engine/fast_travel_routing.py` + `backend/tach.toml`):**
  - Register `app.engine.fast_travel_routing` in `backend/tach.toml` depending strictly on `app.engine.movement`, `app.engine.spatial_access`, and `app.schemas` (no cycle with `app.engine.fast_travel`), and add `app.engine.fast_travel_routing` to `app.engine.fast_travel` and `app.routers` (`backend/tach.toml:554`).
  - Define `MAX_FAST_TRAVEL_HOPS = 32`, `FastTravelValidationError(ValueError)` with static `user_message: str`, and `FastTravelRoutePlan(edges, locations, total_weight_minutes, total_minutes, hops)`.
  - Implement `compute_fast_travel_shortest_path(...)` using directed Dijkstra optimizing `(total_routing_weight_minutes, hop_count, tuple_of_edge_ids)` via `compute_edge_routing_weight` and `derive_travel_minutes`, strictly filtering edges by:
    1. Both endpoints in `visited_location_ids`,
    2. `not edge.is_secret or is_edge_revealed(...)` (even when `unlock_lore == True`),
    3. `not (not edge.is_blocked and edge.obstacles)`,
    4. `resolve_actor_edge_access(...)` traversable (using player items, `player_bypass_blocked_links`, `edge_block_overrides`, and co-located player-party escort clearances).
  - Never inspect intermediate or destination NPC/party occupancy inside static pathfinding (anti-radar invariant).
- [x] **Fast-Travel Origin Check & Post-Tick Destination Appointment Guard (`backend/app/engine/fast_travel.py`):**
  - Add `check_origin_fast_travel_readiness(...)` (reusing `_find_player_party_and_companions`, `_has_ongoing_appointment_at_location`, `_room_has_awake_non_party_cast`) so multi-hop validation and error messages share one source of truth.
  - Add post-tick `_has_ongoing_appointment_at_location(location_id=dest.id, ...)` check inside `simulate_fast_travel_turn(...)` returning `fallback_reason="destination_appointment"`.
  - Allow clean helper for request purity validation shared between single-edge `is_fast_travel_request_eligible` and multi-hop target validation (rejecting simultaneous `fast_travel_edge_id` + `fast_travel_target_location_id` or conflicting modifiers on target travel with curated `FastTravelValidationError`).
- [x] **Multi-Hop Execution Stage & Curated Error Handling (`backend/app/routers/campaign_routes/turn_exec/fast_travel_exec.py`, `types.py`, `turn_streaming.py`):**
  - Handle `FastTravelValidationError` in `types.py:format_sse_error_event` (SSE `error` frame with `exc.user_message`) and `turn_streaming.py:submit_campaign_turn_sync` (HTTP 422 with `exc.user_message`).
  - Extract multi-hop runner in `fast_travel_exec.py`:
    - Plan route upfront with `compute_fast_travel_shortest_path`, enforcing origin readiness + non-empty target route (`<= 32` hops).
    - Loop hops `0 .. n-1`, persisting each clean hop via `_commit_single_fast_travel_hop` (`save_fast_travel_turn` + `aupdate_campaign_character_memories`). Advance loop state in memory (`parent_turn = saved_turn`, `current_player_state = plan.updated_persona_turn_state`, `active_location = plan.destination`, `valid_turn_ids.add(saved_turn.id)`, `branch_turns.append(saved_turn)`) without redundant per-hop `get_world` queries.
    - Emit `fast_travel_hop` (`{ "turn": masked_saved_turn.model_dump() }`) for intermediate hops `0 .. n-2`, and `turn_saved` + `phase5_complete` (with final `state_delta`) for the final clean hop `n-1`.
    - On dynamic block/encounter at hop `i`: yield `fast_travel_fallthrough`, reset transient context fields (`locked_wait_minutes = None`, `locked_wait_target_timestamp = None`, `origin_location_id = None`, `applied_choices = {}`), replace `ctx.req` with a fresh `TurnSubmitRequest(user_message=fallthrough_msg, parent_turn_id=latest_parent.id, dice_mode=fallthrough_dice_mode)`, re-run `prepare_turn_context(ctx)` forwarding any yielded packets via `async for pkt in prepare_turn_context(ctx): yield pkt` so `branch_turns`, `active_location`, `present_characters`, `world`, and `<recent_transit>` reflect all committed hops, and return without setting `ctx.fast_travel_completed` so Phases 1–5 execute on the same SSE stream.
- [x] **Stage 1 Backend Tests (`backend/tests/test_travel_command.py`):**
  - Static Dijkstra fastest-time vs. hop tie-breaker, 32-hop cap, visited/revealed-secret (including GM Mode)/escort/hazard edge filtering, anti-radar immunity to destination occupancy.
  - Upfront curated 422/SSE errors (origin occupied, ongoing appointment, unreachable target, conflicting request fields, negative raw-exception leak checks) plus blank `user_message` API compatibility.
  - Clean multi-hop SSE + sync `/turns` commit count, time/CARE/off-screen simulation progression, Undo latest hop, mid-route awake NPC / arrival / post-tick appointment fall-through preserving prior hops and injecting `<recent_transit>`.
  - Run `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check` and `backend/.venv/bin/pytest backend/tests/test_fast_travel.py backend/tests/test_travel_command.py`.

---

## Stage 2: Frontend Static Reachability, SSE Protocol & `/travel` Slash Command *(AC-1, AC-2, AC-3, AC-4, AC-6, AC-7)*
*(Keep `useCampaignTurnActions.ts <= 826`, `ComposerInputArea.tsx <= 800`, and `slashCommands.ts <= 800`.)*

- [x] **Client Static Reachability & Appointment Warning Helper (`frontend/src/utils/fastTravelRouting.ts`):**
  - Mirror backend Dijkstra + static fast-travel edge filter (`computeFastTravelReachabilityMap`) reusing `WALKING_METERS_PER_MINUTE` / `deriveTravelMinutes` (`frontend/src/utils/spatialDistance.ts`) and `buildRevealedEdgeSetAndPairs` / `isMovementEdgeRevealed` / `parseWorldTimestamp` (`frontend/src/utils/movementHelpers.ts`): compute `routesByLocationId` (`FastTravelRouteSummary` with `locationId`, `pathLocationIds`, `pathEdgeIds`, `travelMinutes`, `hops`, `containerBreadcrumb`), `disabledLocationIds`, `disabledReasonByLocationId` (concise static reason, zero NPC occupancy leaks), and `dimmedContainerIds` (`0` valid descendants).
  - Add `resolveOriginFastTravelBlockReason(...)` reusing `isOriginClearForFastTravelCue` plus a clearer distinction for UI reasons (`origin_occupied` / `ongoing_appointment`) and `world === null` (`"Map data loading"`).
  - Add `findUpcomingAppointmentConflict(...)` filtering strictly player-visible `status === "pending"` appointments whose `scheduled_arrival_at` (parsed via `parseWorldTimestamp`) is reached or passed by `world_timestamp + travelMinutes`.
- [x] **Types, Wire Payload & SSE Delta Handling (`frontend/src/types/turn.ts`, `turnSubmitPayload.ts`, `api/stream.ts`, `utils/turnDelta.ts`, `hooks/useCampaignTurnActions.ts`):**
  - Add `"travel"` to `SlashCommandId` and `"signpost"` to `SlashCommandIconKey` (and optional `targetLocationId?: string | null` / `targetLocationLabel?: string | null` on `ActiveSlashCommand`), plus `"fast_travel_hop"` / `"fast_travel_fallthrough"` SSE event types and `StreamTurnCallbacks`.
  - Add `fastTravelTargetLocationId?: string | null` to `TurnSubmitOptions` and `CampaignTurnSendOptions`; serialize in `buildTurnSubmitPayload` while omitting `override_location_id` when `fastTravelTargetLocationId` is set, and set `isFastTravelPending = Boolean(opts.fastTravelEdgeId || opts.fastTravelTargetLocationId)` in `buildInitialLiveStreamState`.
  - Add `applyFastTravelHop(prevBundle, savedTurn, world)` in `turnDelta.ts` updating `active_branch_turns`, `turn_tree`, `turn_window`, `campaign.active_leaf_turn_id`, `current_world_snapshot`, and `active_location` without clearing `liveStream` or setting `hasTurnSavedRef`; on `fast_travel_fallthrough`, set `isFastTravelPending: false`, update `liveStream.userMessage` and `phaseStatus`.
- [x] **`/travel` Slash Command & Live Destination Filter (`frontend/src/utils/slashCommands.ts`, `SlashCommandPicker.tsx`, `hooks/useComposerSlashAndMentions.ts`, `composer/ComposerInputArea.tsx`, `hooks/useTurnSubmission.ts`):**
  - Register `"travel"` alphabetically in `SLASH_COMMANDS` (after `"search"`, before `"wait"`, `aliases: ["goto"]`, `iconKey: "signpost"` + `Signpost` case in `SlashCommandPicker.tsx:27`) with `isEditingTurn`, `worldReady`, and origin-block checks in `getCommandAvailability`.
  - Extend `SlashCommandPicker.tsx` with `stage="location"` ("Travel Destinations", container breadcrumb + `~Xm · N hops` ETA badge, keyboard Up/Down/Tab/Enter and click selection).
  - Wire `/travel` chip promotion (`composer-slash-pill`), live query filtering, bound `locationId` staging + clearing on edit, early `/travel` interception in `useTurnSubmission.ts:handleSend` (before `extractClientNarratorGuidance` / modifier clearing), exact unambiguous fallback resolution, and dedicated `handleTravelToLocation(locationId)` preserving staged `@narrator`, `Forced` dice, `/choice`, and `pendingLocationOverrideId` untouched (and working regardless of `Fast Move` ON/OFF).
- [x] **Stage 2 Frontend Tests (`frontend/src/utils/__tests__/slashCommands.test.ts`, `frontend/src/utils/__tests__/fastTravelRouting.test.ts`, `frontend/src/components/__tests__/travelCommand.test.tsx`):**
  - Update exact `SLASH_COMMANDS` list assertion in `slashCommands.test.ts:67` to include `"travel"`.
  - Client <-> server Dijkstra parity, static reason checks, zero anti-radar leak, `findUpcomingAppointmentConflict` scoping (`status === "pending"`, `scheduled_arrival_at`).
  - `/travel` chip promotion, `isEditingTurn` / `world === null` / origin-occupied disablement, live-filtered reachable destinations, duplicate-name `locationId` binding, preserved composer modifiers & `pendingLocationOverrideId` omission on wire, and multi-hop `fast_travel_hop` + `fast_travel_fallthrough` (clearing `isFastTravelPending: false`) SSE state transitions.

---

## Stage 3: `Travel to…` Exits Menu Entry, `MapLocationPickerModal` Greying & Codex Sync *(AC-1, AC-2, AC-3, AC-4, AC-8, AC-9)*
*(Keep `ChatStage.tsx <= 800`, `CanvasLocationNodes.tsx <= 800`, `MapLocationPickerModal.tsx <= 800`, and CSS partials `<= 900`.)*

- [x] **Map Picker Fast-Travel Support (`frontend/src/components/map/canvas/canvasTypes.ts`, `CanvasLocationNodes.tsx`, `CanvasNodesLayer.tsx`, `CanvasPickerPreviewLayer.tsx`, `SpatialTopologyCanvas.tsx`, `MapLocationPickerModal.tsx`):**
  - Add optional fast-travel picker props to `MapLocationPickerModal` (`disabledLocationIds?: ReadonlySet<string>`, `disabledReasonByLocationId?: ReadonlyMap<string, string>`, `dimmedContainerIds?: ReadonlySet<string>`, `fastTravelRoutesByLocationId?: ReadonlyMap<string, FastTravelRouteSummary>`, `getSelectionWarning?: (locationId: string) => string | null`).
  - Pass `disabledLocationIds` / `disabledReasonByLocationId` / `dimmedContainerIds` into `SpatialTopologyCanvas` -> `CanvasNodesLayer` -> `CanvasLocationNodes`:
    - Greyed-out regular locations (`CanvasLocationNodes.tsx`) and cross-boundary ghost external nodes (`CanvasNodesLayer.tsx:465–629`) render disabled styling + static reason `<title>`/`aria-disabled`, remain non-confirmable (`canConfirmSingle` rejects them; clicking shows the static reason in the footer instead of allowing confirmation, double-click does not confirm).
    - Search dropdown rows (`MapLocationPickerModal.tsx:431–466`) dim disabled rooms with a concise static reason badge, jump + select without confirming on click, and block Enter auto-confirm when `canConfirmSingle(topId)` is `false`.
    - Greyed-out container supernodes (`CanvasNodesLayer.tsx:250–416`, 0 valid descendants) show muted styling while remaining clickable/drillable to inspect interior rooms.
    - Preview route (`CanvasPickerPreviewLayer`) and footer ETA/hops consume `fastTravelRoutesByLocationId.get(selectedLocId)` directly (exact server parity on path, discrete `deriveTravelMinutes` sum, and 32-hop cap), and footer renders soft amber `selectionWarning` when an upcoming player-visible `pending` appointment falls before/at ETA.
- [x] **`Travel to…` Exits Menu Trigger (`frontend/src/components/chat/composer/ComposerFooterControls.tsx`, `ChatComposer.tsx`, `ChatStage.tsx`, `useTurnSubmission.ts`):**
  - Add `Travel to…` menu entry in `ComposerFooterControls.tsx` `exits-menu` (available even when `Fast Move` toggle is OFF; disabled with tooltip reason when origin is occupied/appointment-blocked, editing a turn, `world === null`, or zero destinations are reachable).
  - Mount the fast-travel `MapLocationPickerModal` inside **`ChatComposer.tsx`** (`443/800` LOC) via bundled `fastMove` props from `useTurnSubmission` (so `ChatStage.tsx` adds `<= 1` line and stays `<= 800` LOC) wired to `handleTravelToLocation(locationId)`.
- [x] **Styles & In-App Codex (`frontend/src/styles/05a-composer-and-wand.css`, `13c-map-location-picker.css`, `frontend/src/components/world/mechanics/mechanicsCatalog.ts`):**
  - Style `.exits-travel-to-item`, `.exits-travel-to-icon`, `.map-picker-search-item--disabled`, `.map-picker-search-reason`, and `.map-picker-soft-warning` cleanly using `00-tokens.css` variables.
  - Document `/travel` (importing live `getSlashCommandSpec("travel")`) and `Travel to…` inside `mechanicsCatalog.ts` in `Game Mechanics`.
- [x] **Stage 3 Frontend Tests:**
  - Extend `travelCommand.test.tsx` to verify `Travel to…` in `Exits` menu (active even with `Fast Move` OFF, disabled when origin occupied / editing / `world === null`), `MapLocationPickerModal` greying on regular rooms, ghost external nodes, and search dropdown rows (plus Enter guard), container dimming, static tooltips, secret-mode enforcement even when `unlockLore=true`, and upcoming `pending` appointment soft warning.

---

## Stage 4: Verification, Architecture Docs & Merge Prep
- [x] **Run Backend Checks (inside `.worktrees/travel-command`):**
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
- [x] **Run Frontend Checks (inside `.worktrees/travel-command`):**
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] **Run Budgets & Regenerate Architecture Docs (inside `.worktrees/travel-command`):**
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

### Planned `../cybercantina-wiki` Updates (Deferred Until Merge Time)
*(Do NOT edit `../cybercantina-wiki` inside the parallel worktree branch; apply and verify at merge time.)*
1. `Playing-Directing-and-Mechanics.md`: Document `/travel [destination]` slash command (live destination filter, shortest-time fast-track execution, mid-route encounter narration fall-through, origin-occupied guard, preserved staged modifiers) and add `/travel` to the slash commands reference table.
2. `Live-Inspector-Map-and-Timeline.md`: Document `Travel to…` from the `Exits` menu and the map picker's fast-travel availability greying, container inspectability, and upcoming appointment conflict warning.
3. `First-Campaign-and-Interface-Tour.md`: Mention `Travel to…` inside the Composer `Exits` flyout overview and multi-hop `/travel` quick navigation.
