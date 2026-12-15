---
feature: travel-command
target_version: 0.136.0
document_type: review
status: completed
last_updated: 2026-12-15
---

# Pre-Implementation Architectural Review
## Multi-Hop `/travel` Command & `Travel to…` Map Picker

**Feature Spec:** [FRD.md](./FRD.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Code-Size Budget Ceilings (`scripts/check_code_budgets.py`)
Several target modules have tight CI line budgets:
- `frontend/src/components/ChatStage.tsx`: **797 LOC** (cap `800`, 3 LOC headroom)
- `frontend/src/hooks/useCampaignTurnActions.ts`: **810 LOC** (baseline cap `826`, 16 LOC headroom)
- `frontend/src/components/map/canvas/CanvasLocationNodes.tsx`: **773 LOC** (cap `800`, 27 LOC headroom)
- `frontend/src/components/chat/composer/ComposerInputArea.tsx`: **756 LOC** (cap `800`, 44 LOC headroom)
- `frontend/src/utils/slashCommands.ts`: **724 LOC** (cap `800`, 76 LOC headroom)
- `backend/app/engine/fast_travel.py`: **687 LOC** (cap `800`)
- `frontend/src/components/map/MapLocationPickerModal.tsx`: **685 LOC** (cap `800`)
- `frontend/src/styles/05a-composer-and-wand.css`: **498 LOC** (cap `900`) & `13c-map-location-picker.css`: **247 LOC** (cap `900`)

**Mitigation:**
- Place multi-hop Dijkstra + static subgraph evaluation in new dedicated modules (`backend/app/engine/fast_travel_routing.py`, `frontend/src/utils/fastTravelRouting.ts`) and keep the `/travel` destination live-filter UI in its own component (`frontend/src/components/chat/TravelDestinationPicker.tsx`) rather than bloating `ComposerInputArea.tsx`.
- Mount the fast-travel `MapLocationPickerModal` directly inside `ChatComposer.tsx` (`443/800` LOC) via the bundled `fastMove` prop from `useTurnSubmission`, so `ChatStage.tsx` (`797/800` LOC) adds at most `<= 1` line.
- Put `applyFastTravelHop` delta helper in `frontend/src/utils/turnDelta.ts` (`441/800`) so `useCampaignTurnActions.ts` stays well below `826` LOC.

---

### 2. Multi-Hop SSE Lifecycle (`onTurnSaved` / `onPhase5Complete` Premature Teardown & `isFastTravelPending`)
- **Trap:** In `useCampaignTurnActions.ts` (lines 238–291), `onTurnSaved` sets `hasTurnSavedRef.current = true`, clears `liveStream` (`setLiveStream(null)`), and flips `isStreaming` to `false`; `onPhase5Complete` ends Phase 4 progress and triggers `await api.getWorld(worldId)`. Emitting `turn_saved` + `phase5_complete` on intermediate fast-travel hops would tear down the streaming card before hop `k`'s fall-through narration starts, mark a failed stream as post-save retryable with the wrong turn, and fire redundant `getWorld` fetches per hop. Furthermore, `buildInitialLiveStreamState` (`turnSubmitPayload.ts:71`) currently sets `isFastTravelPending = Boolean(opts.fastTravelEdgeId)` only, and `LiveStreamingTurnCard` stays hidden in `ChatTurnFeed.tsx:439` while `isFastTravelPending` is `true` — so falling through without clearing `isFastTravelPending` would suppress live Phase 1–5 streaming prose!
- **Mitigation:**
  - Set `isFastTravelPending = Boolean(opts.fastTravelEdgeId || opts.fastTravelTargetLocationId)` in `buildInitialLiveStreamState` (`turnSubmitPayload.ts:71`).
  - Introduce `fast_travel_hop` (`{ turn }`) for intermediate hops `0 .. n-2`, handled by `applyFastTravelHop(prevBundle, savedTurn, world)` in `turnDelta.ts` updating `active_branch_turns`, `turn_tree`, `turn_window`, `campaign.active_leaf_turn_id`, `current_world_snapshot`, and `active_location` without clearing `liveStream` or setting `hasTurnSavedRef.current = true` (so any subsequent error/retry resumes cleanly from the latest committed hop).
  - Introduce `fast_travel_fallthrough` (`{ user_message, from_location_id, to_location_id, edge_id, completed_hops }`) to flip `isFastTravelPending: false`, update `liveStream.userMessage` to the fall-through text, and set `phaseStatus` right before Phase 1–5 begins streaming.
  - Emit standard `turn_saved` + `phase5_complete` strictly on the terminal turn (either the final clean hop `n-1` or the fall-through narrated turn).

---

### 3. Stale `TurnExecutionContext` on Mid-Route Fall-Through & Blank `user_message` Validation
- **Trap A (`TurnExecutionContext` Re-Entry):** `try_execute_fast_travel_stage` runs after `prepare_turn_context(ctx)`. If hops `0 .. k-1` succeed and commit turns to SQLite before hop `k` hits an encounter at `B`, returning `fast_travel_completed = False` with the original `ctx` leaves `ctx.parent_turn`, `ctx.branch_turns`, `ctx.active_location`, `ctx.present_characters`, `ctx.current_player_state`, `ctx.world`, and `ctx.recent_arrivals_cue` (`<recent_transit>`) pointing to the stale origin turn. Note also that `prepare_turn_context` (`context_setup.py:669–673`) CAN yield `choices_adjusted` packets if any non-present choices were filtered, and mutates `ctx.locked_wait_*`, `ctx.origin_location_id`, and `ctx.applied_choices`.
- **Trap B (Empty `user_message` HTTP 400 on `/travel` API):** `prepare_turn_context` runs *before* `try_execute_fast_travel_stage`, and `_validate_and_finalize_user_message` (`context_setup.py:489–527`) raises HTTP 400 `"User message cannot be empty"` when `user_message` is empty unless explicitly handled (single-edge quick-exit didn't hit it only because the UI always sent a synthesized sentence, whereas direct API callers sending `fast_travel_target_location_id` without `user_message` would fail with 400).
- **Mitigation:**
  - In `_validate_and_finalize_user_message` (`context_setup.py`), handle `elif (ctx.req.fast_travel_target_location_id or "").strip() and not (ctx.req.fast_travel_edge_id or "").strip():` alongside synthetic message placeholders so blank API `user_message` requests reach `try_execute_fast_travel_stage` cleanly.
  - On mid-route fall-through in `fast_travel_exec.py`, reset transient fields (`ctx.locked_wait_minutes = None`, `ctx.locked_wait_target_timestamp = None`, `ctx.origin_location_id = None`, `ctx.applied_choices = {}`), construct a fresh `TurnSubmitRequest(user_message=fallthrough_msg, parent_turn_id=latest_parent.id, dice_mode=fallthrough_dice_mode)`, set `ctx.req`, and forward packets via `async for pkt in prepare_turn_context(ctx): yield pkt` before returning `fast_travel_completed = False`. That refreshes `branch_turns`, `active_location`, `present_characters`, and `<recent_transit>` cleanly through the single authoritative path.

---

### 4. Post-Tick Ongoing Appointment Blind Spot at Destination
- **Trap:** `simulate_fast_travel_turn` checks `_has_ongoing_appointment_at_location` at `active_location.id` before ticking (line 619), and checks `_room_has_awake_non_party_cast` and `arrived_at_player_location` at `dest.id` after ticking (lines 679–685). However, it does not re-check `_has_ongoing_appointment_at_location(location_id=dest.id, ...)` after advancing the clock! If a scheduled appointment starts at `dest.id` at arrival time with only a `world_bundled` or player-side trigger, a multi-hop trek passing through `dest.id` could skip the ongoing appointment.
- **Mitigation:** Call `_has_ongoing_appointment_at_location(location_id=dest.id, parties=sc.sim_parties, char_states=sc.sim_states, player_party_id=player_party.id if player_party else None, companion_ids=companion_set)` after `_finalize_fast_travel_ends(sc)` and return `FastTravelAttemptResult(eligible=False, fallback_reason="destination_appointment")`.

---

### 5. `MapLocationPickerModal` Route Preview Parity, Ghost Nodes & Search Dropdown
- **Trap:** `MapLocationPickerModal` currently derives `filteredLocations` using `computeNonSecretReachableLocationIds` only when `!unlockLore`, and computes `effectiveFilteredEdges` using `resolveUnitTraversableEdges` + `computeRouteLegEstimate` (`scheduleHelpers.ts:327`). That diverges from `/travel` in four ways: (a) it does **not** exclude unvisited endpoints or unblocked edges with `obstacles`; (b) in GM Mode (`unlockLore=True`), `computeRouteLegEstimate` traverses unrevealed secrets; (c) `computeRouteLegEstimate` has no 32-hop cap, optimizes float minutes without the hop-count tie-breaker, and omits per-hop integer rounding (`deriveTravelMinutes`); and (d) `MapLocationPickerModal` also renders container supernodes (`CanvasNodesLayer.tsx:250–416`), cross-boundary ghost external nodes (`CanvasNodesLayer.tsx:465–629`), and a quick-search dropdown (`MapLocationPickerModal.tsx:431–466`) where Enter on `searchResults[0]` or clicking a disabled node still needs guarding.
- **Mitigation:**
  - Pass precomputed fast-travel props to `MapLocationPickerModal`: `disabledLocationIds`, `disabledReasonByLocationId`, `dimmedContainerIds`, `fastTravelRoutesByLocationId` (`ReadonlyMap<string, FastTravelRouteSummary>`), and `getSelectionWarning`.
  - When `fastTravelRoutesByLocationId` is supplied, both `singleEstimate` and `CanvasPickerPreviewLayer` render the exact `pathLocationIds`, discrete `travelMinutes`, and `hops` directly from `fastTravelRoutesByLocationId.get(selectedLocId)` instead of calling `computeRouteLegEstimate`.
  - Apply disabled styling, static reason `<title>`/`aria-disabled`, and non-confirmability uniformly across regular `CanvasLocationNodes`, cross-boundary ghost external nodes in `CanvasNodesLayer.tsx:465–629`, and search dropdown rows in `MapLocationPickerModal.tsx:431–466` (jumping to container + showing footer static reason on click; blocking Enter confirm when `canConfirmSingle(topId)` is `false`). Apply dimmed styling to container supernodes (`CanvasNodesLayer.tsx:250–416`) when `dimmedContainerIds.has(sn.container.id)` while keeping them drillable.

---

### 6. Preserving Staged Composer Modifiers & `pendingLocationOverrideId` + `handleSend` Interception Order
- **Trap:** Calling `handleQuickExit` or `handleSend`'s standard submit path clears `stagedProseGuidance`, `stagedChoices`, and resets `diceMode`/`diceOverride`. Furthermore: (a) `buildTurnSubmitPayload` (`turnSubmitPayload.ts:29`) unconditionally attaches `override_location_id: pendingLocationOverrideId`, which would fail server fast-travel request purity validation if a user had relocated the map pin earlier; and (b) in `useTurnSubmission.ts:handleSend` (`lines 390–450`), inline `@narrator:` extraction and slash command validation run early, so `/travel` interception must happen cleanly after command validation without touching `stagedProseGuidance`, `stagedChoices`, `diceMode`, or `pendingLocationOverrideId`.
- **Mitigation:**
  - Use a dedicated `handleTravelToLocation(targetLocationId)` helper in `useTurnSubmission.ts` that sends `fastTravelTargetLocationId: targetLocationId` with `diceMode: "disabled"`, omitting `proseGuidance`, `characterChoices`, `whispers`, and leaving `stagedProseGuidance`, `stagedChoices`, `diceMode`/`diceOverride`, and `pendingLocationOverrideId` completely untouched; only reset `/travel` slash UI state and popovers.
  - Update `buildTurnSubmitPayload` (`turnSubmitPayload.ts:29`) so `override_location_id` is omitted (`undefined`) when `opts.fastTravelTargetLocationId` is set.
  - Intercept `/travel` in `useTurnSubmission.ts:handleSend` cleanly before any `clearStagedProseGuidance` or `setStagedChoices` calls.

---

### 7. Duplicate Room Names, Exact Binding & Sync Validation Errors
- **Trap:** Worlds with multi-floor buildings or containers frequently have rooms sharing names (e.g., `"Hallway"`). Matching `/travel` by display name alone causes wrong-floor routing or silently picks an arbitrary match. Additionally, CodeQL `py/stack-trace-exposure` forbids passing raw `str(exc)` in SSE or HTTP error payloads.
- **Mitigation:**
  - Selecting a destination in `/travel`'s popover stores `{ locationId, label }` on active slash command state (`targetLocationId`), rendering the container breadcrumb alongside the bound pill/hint; any edit to the text clears `targetLocationId` and re-opens the filter. Free-text Enter/Send without an explicit pick succeeds only on an unambiguous exact case-insensitive reachable name match, otherwise renders an inline validation/disambiguation message.
  - Raise `FastTravelValidationError(user_message=...)` with static curated messages on server validation failures, handled explicitly in `types.py:format_sse_error_event` and `turn_streaming.py:submit_campaign_turn_sync` (HTTP 422), and add negative leak tests verifying curated strings and absence of raw exception/traceback text.

---

### 8. Per-Hop Loop State, Sync `/turns` & Acyclic `tach.toml` Layering
- **Trap:** Reloading `get_world(...)` from SQLite inside every hop wastes DB queries (note `save_fast_travel_turn` already returns a hydrated `TurnNodeRecord`, and `plan.updated_persona_turn_state` & `plan.destination` are already in memory). Also, in `backend/tach.toml`, the router module path is `app.routers` (line 554), not `app.routers.campaign_routes`, and `app.engine.fast_travel_routing` must remain strictly acyclic below `app.engine.fast_travel` without importing `app.engine.fast_travel`.
- **Mitigation:**
  - Execute each hop through `simulate_fast_travel_turn` with `req = TurnSubmitRequest(user_message=..., fast_travel_edge_id=edge.id, dice_mode="disabled")` built per hop against the in-memory updated `parent_turn` (returned by `save_fast_travel_turn`), `plan.updated_persona_turn_state`, `plan.destination`, `valid_turn_ids.add(saved_turn.id)`, and `branch_turns.append(saved_turn)`.
  - Ensure `POST /api/campaigns/{campaign_id}/turns` drains the generator cleanly and returns the final `CampaignStateBundle`.
  - Declare `app.engine.fast_travel_routing` in `backend/tach.toml` depending only on `app.engine.movement`, `app.engine.spatial_access`, and `app.schemas`, and add `app.engine.fast_travel_routing` to `app.engine.fast_travel` and `app.routers`.

---

### 9. Upcoming Appointment Warning Scope & Schema Fields
- **Trap:** Inspecting arbitrary off-screen NPC appointments when rendering `Travel to…` warnings in `MapLocationPickerModal` would leak private NPC schedules. Note also the real schema (`frontend/src/types/party.ts:61,75`) uses `status === "pending"` and field `scheduled_arrival_at` (not `"upcoming"` / `scheduled_time`).
- **Mitigation:** `findUpcomingAppointmentConflict` only considers appointments with `status === "pending"` and `scheduled_arrival_at` parseable via `parseWorldTimestamp` (`frontend/src/utils/movementHelpers.ts`) belonging to the player party (`member_ids.includes("user")`) or co-located party companions, or any appointment where `meeting_with` explicitly references `"player"` / `playerPartyId` / a co-located companion, keeping NPC-private appointments hidden.

---

### 10. Exhaustive Type Switches & Existing `SLASH_COMMANDS` Registry Tests
- **Trap:** Adding `"travel"` to `SlashCommandId` and `SLASH_COMMANDS` breaks existing exact-list assertions in `frontend/src/utils/__tests__/slashCommands.test.ts:67` (`expect(SLASH_COMMANDS.map((c) => c.name)).toEqual([...])`), and adding a new icon key requires handling it in the exhaustive `switch (iconKey)` inside `frontend/src/components/chat/SlashCommandPicker.tsx:27` (plus keeping `SLASH_COMMANDS` strictly alphabetical).
- **Mitigation:** Add `"signpost"` to `SlashCommandIconKey` (rendering `<Signpost>` from `lucide-react` in `SlashCommandPicker.tsx:27`), insert `"travel"` alphabetically between `"search"` and `"wait"` in `SLASH_COMMANDS`, and update `frontend/src/utils/__tests__/slashCommands.test.ts:67` alongside new `/travel` tests.
