---
feature: map-move-split-button
target_version: 0.141.0
document_type: frd
status: completed
last_updated: 2026-12-17
---

# Feature Requirements Document (FRD)
## Map Movement Split Button & Right-Pane Exits Consolidation

**Status:** Completed (`0.141.0`)  
**Scope:**
- **Frontend Utils & Helpers:** `frontend/src/utils/mapMovementResolver.ts`, `frontend/src/utils/fastTravelRouting.ts`, `frontend/src/utils/fastTravelHelpers.ts`, `frontend/src/utils/partyHelpers.ts`
- **Frontend Components:** `frontend/src/components/inspector/LocationOverrideButton.tsx`, `frontend/src/components/inspector/useInspectorMapMovement.ts`, `frontend/src/components/inspector/InspectorLocationCard.tsx`, `frontend/src/components/inspector/MiniMapClusterPreview.tsx`, `frontend/src/components/LiveInspector.tsx`, `frontend/src/components/SpatialTopologyView.tsx`, `frontend/src/components/map/view/TopologyDetailsRegion.tsx`, `frontend/src/components/map/MapDetailsDrawer.tsx`, `frontend/src/components/map/drawer/LocationInspectorForm.tsx`, `frontend/src/components/map/drawer/drawerTypes.ts`, `frontend/src/components/ChatStage.tsx`, `frontend/src/components/AppAuthenticatedWorkspace.tsx`, `frontend/src/components/chat/hooks/useTurnSubmission.ts`
- **Styles & Codex Sync:** `frontend/src/styles/06a-inspector-panel-and-lore.css`, `frontend/src/styles/13a-parties-and-map-search.css`, `frontend/src/components/world/mechanics/mechanicsCatalog.ts`, `backend/app/reference/game_mechanics_catalog.json`

---

## 1. Problem Statement

Today, CyberCantina's map and exit controls suffer from two UX mismatches:
1. **GM Override as the default map CTA:** Clicking any location on the Inspector Minimap (`InspectorLocationCard.tsx`), Minimap cluster rows (`MiniMapClusterPreview.tsx`), Full Map desktop drawer (`LocationInspectorForm.tsx`), or Full Map mobile peek bar (`TopologyDetailsRegion.tsx`) presents `LocationOverrideButton` (`Move Scene Here (Override)` / `Move Party Here`) as the primary button. That action executes an out-of-character GM teleport (`__arrival__` with zero elapsed world time, bypassing locks, obstacles, and NPCs) instead of in-character movement.
2. **Duplicate, inverted `Exits (N)` lists:** The right pane renders a collapsible `Exits (N)` accordion (`InspectorLocationCard.tsx`) alongside the Composer's `Exits (N)` popover (`ComposerFooterControls.tsx`). The right-pane list only *selects/previews* a location on click and lacks the Composer menu's Fast Move toggle, `⚡` instant-move cues, effective spatial access badges (key/clearance/escort/branch-unlock), and `Travel to…`. Meanwhile, the Minimap already displays all 1-hop exits via compass-slot grouping (`MiniMapClusterPreview`).

---

## 2. Goals & Non-Goals

### Goals
1. **Unified In-Character Move + Override Split Button across all 4 Campaign Map Surfaces:** Upgrade `LocationOverrideButton.tsx` in place and replace override-only usage on Minimap selected preview, Minimap cluster rows, Full Map desktop drawer, and Full Map mobile peek bar (matching the `isLocationSavedInDb` unsaved-node guard on both desktop drawer and mobile peek bar).
2. **In-Character Default Action across 1-Hop and Distant Locations:**
   - **Connected 1-hop neighbor (revealed edge):** Execute exact `handleQuickExit` parity—instant `⚡` Fast Move when eligible and `Fast Move` is ON; otherwise submit a narrated exit turn (retaining `diceMode: "auto"` when raw `nb.is_blocked` or obstacles exist, while displaying a `Lock` cue strictly from effective access `resolvePlayerMapEdgeAccess(...).status === "blocked"`, alongside existing `Knock`).
   - **Connected 1-hop neighbor via undiscovered secret passage only:** Disable the primary movement half (`"Undiscovered secret passage"` in GM Mode `unlock_lore = true`; neutral `"No known route"` in Player Mode so hidden topology is never leaked), while keeping the chevron half enabled for Override.
   - **Distant location — Fast Travel eligible:** When origin is clear (and not editing an earlier turn) and target is in `routesByLocationId`, trigger multi-hop Fast Travel (`buildTravelToTurnPayload` → `handleSendTurn`) even when the single-exit `Fast Move` toggle is OFF (matching `/travel` and `Travel to…`), labeled `⚡ Travel Here` with compact ETA (`~Nm · K hops`).
   - **Distant location — Fast Travel ineligible, revealed accessible route exists:** Compute the optimal 1st hop via a fallback pathfinder that relaxes **only `visited`** (still excluding undiscovered secret edges and effectively blocked edges, using identical `computeEdgeRoutingWeight` travel-time + 15%-per-obstacle weights and deterministic tie-breakers). Clicking executes exact `handleQuickExit` on hop 1 (Fast Move if hop 1 is Fast-Move-eligible and `Fast Move` is ON, else narrated with distant goal intent: `"...making my way toward <Target>."`), explicitly labeled `Head Toward (via <Next Hop>)` with a tooltip explaining why direct Fast Travel is unavailable.
   - **Distant location — Unreachable:** Disable the primary movement half (`"Blocked passage"`, `"No known route"`, or GM Mode `"Undiscovered secret passage"`) while keeping the chevron half enabled for Override.
3. **Flat `Override (Teleport)` Portal Menu:** Demote GM Override into the right chevron dropdown rendered via `createPortal(..., document.body)` with `position: fixed` (auto-flipping upward when `menuPlacement="up"` on the mobile peek bar or near the bottom viewport edge). Solo shows `Move Scene Here (Override)`; co-located party shows `Move Party Here`, `Move Alone`, and `Move Selected…` (preserving the inline companion checklist). Keep the chevron half enabled even when the primary half is disabled (disabled only during `isOverriding` or `isMutatingLocked`).
4. **Full Map Modal Lifecycle & Composer Boundary:** Auto-close the Full Map modal when triggering an in-character action (`Go` / `Travel` / `Head Toward`), respecting the unsaved map-edit dirty guard (`requestFullMapClose` + `pendingFullMapAfterCloseRef`); keep the Full Map modal open on GM Override; keep `Travel to…` in Composer Exits unchanged. Map-initiated turns dispatch directly via `turnActions.handleSendTurn` (mirroring `onKnockExit`) without reading or clearing composer draft text, staged choices, or `nextTurnRouteOverride`.
5. **Remove Right-Pane `Exits (N)` List:** Remove the collapsible `Exits (N)` accordion from `InspectorLocationCard.tsx` and the unused `map.exits` persistent state in `LiveInspector.tsx` (plus dead `.exit-pill` CSS, while preserving `.exits-toggle` for `ContextHealthModal.tsx`), leaving Composer `Exits (N)` below the prompt as the single exits list.
6. **Minimap Ergonomics & Parity Polish:** Add keyboard accessibility (`tabIndex={0}`, `role="button"`, `Enter`/`Space` selection) to minimap SVG nodes/clusters, and add `Knock` parity for blocked exits inside `MiniMapClusterPreview.tsx` (gated via `isNeighborVisibleAndBlocked`).
7. **Documentation & Codex Sync:** Update `mechanicsCatalog.ts` (`spatial-containers-hierarchy`, `spatial-links-travel`, `manual-overrides`), regenerate `backend/app/reference/game_mechanics_catalog.json` via `mechanics:export`, and record planned `../cybercantina-wiki` updates in `PLAN.md`.

### Non-Goals
- No backend API or SQLite schema changes (all movement reuses existing `TurnSubmitRequest` fields `fast_travel_edge_id`, `fast_travel_target_location_id`, `dice_mode`, `user_message`, and the existing `/override-location` endpoint).
- Do not remove `Travel to…` (`MapLocationPickerModal`) from Composer Exits.
- Do not expand the Inspector Minimap beyond 1-hop immediate neighbors.
- Do not modify World Editor (non-campaign) map mode.

---

## 3. Functional Requirements & State Matrix

### 3.1 Primary Button State Matrix

| State | Condition | Full Label (`InspectorLocationCard` / `LocationInspectorForm` / Peek) | Compact / Cluster Label (`MiniMapClusterPreview`) | Icon / Visual Cue | Primary Disabled? | Chevron Disabled? | Primary Click Behavior |
|---|---|---|---|---|---|---|---|
| **Adjacent Fast Move** | 1-hop revealed edge & `isExitFastTravelCueEligible` is true (with `hasClientBypass: false`) | `Go Here` | `Go` | `⚡` (`Zap`) | No (unless `isMoveBusy` / `isEditingTurn`) | Only if `isOverriding \|\| isMutatingLocked` | Instant Fast Move (`fastTravelEdgeId`, zero LLM call) |
| **Adjacent Narrated / Blocked** | 1-hop revealed edge, Fast Move off/ineligible (incl. effectively blocked passage or occupied room) | `Go Here` | `Go` | Walk/Nav icon (or `Lock` cue if `effectiveAccess.status === "blocked"`) | No (unless `isMoveBusy` / `isEditingTurn`) | Only if `isOverriding \|\| isMutatingLocked` | Narrated `handleQuickExit` (`diceMode: "auto"` when raw `nb.is_blocked` or obstacles exist) |
| **Distant Fast Travel** | Multi-hop target, origin clear (`!travelUnavailableReason` incl. `!isEditingTurn`), target in `routesByLocationId` | `Travel Here` + compact ETA `~Nm · K hops` | N/A (1-hop only) | `⚡` (`Zap`) | No (unless `isMoveBusy`) | Only if `isOverriding \|\| isMutatingLocked` | Multi-hop Fast Travel (`buildTravelToTurnPayload`, auto-closes Full Map via dirty guard) |
| **Distant Fallback Step** | Multi-hop target ineligible for Fast Travel (and `!isEditingTurn`), revealed accessible route exists (relaxing `visited` only) | `Head Toward (via <Next Hop>)` | N/A (1-hop only) | Route/Arrow icon + reason tooltip | No (unless `isMoveBusy`) | Only if `isOverriding \|\| isMutatingLocked` | Executes 1-hop `handleQuickExit` toward `<Next Hop>` (Fast Move if hop 1 eligible & ON; else narrated `"...making my way toward <Target>."`), auto-closes Full Map |
| **Disabled: Busy / Editing** | `isMoveBusy` (`isStreaming \|\| isPhase4Running \|\| isMutatingLocked`) or `isEditingTurn` | Preserves resolved label (`Relocating...` if overriding) | Preserves resolved label | Spinner / muted (`"Unavailable while editing"` tooltip when editing) | **Yes** | Only if `isOverriding \|\| isMutatingLocked` | Disabled (chevron Override remains usable unless mutating/overriding) |
| **Disabled: Unreachable / Secret** | Disconnected, effectively blocked mid-route (distant), or 1-hop/distant reachable only via unrevealed secret edge | `Unavailable` (GM Mode secret-only: `Secret Passage`) | `Unavailable` | `Lock` / `EyeOff` + tooltip (`"Undiscovered secret passage"` when `unlock_lore` else `"No known route"` / `"Blocked passage"`) | **Yes** | Only if `isOverriding \|\| isMutatingLocked` | Disabled; user opens chevron for `Override (Teleport)` |

*(Note: Clicking any in-character primary move on the Full Map modal closes the modal via the dirty-edit guard before executing the move; clicking GM Override in the chevron menu keeps the Full Map modal open.)*

### 3.2 Shared Helper & Component Contracts
1. **`frontend/src/utils/mapMovementResolver.ts`**
   - `computeRelaxedRouteFirstHop(...)`: Runs Dijkstra over `resolveCampaignFastTravelTopology(bundle, world)` edges filtering strictly by revealed edges (`isMovementEdgeRevealed`) and `resolvePlayerMapEdgeAccess(...).traversable` (relaxing **only** `visitedIds` and the 32-hop cap), using exported `computeEdgeRoutingWeight` and deterministic `compareHeapItems` tie-breakers from `fastTravelRouting.ts`. Also evaluates whether an unrevealed secret path exists when no revealed accessible route reaches the target (surfaced only when `unlockLore === true`).
   - `resolveMapMoveAction(...)`: Pure resolver accepting `{ bundle, world, targetLocationId, coLocatedPartyNpcs, fastMoveEnabled, isEditingTurn, travelUnavailableReason, reachability }` (with `hasClientBypass` fixed `false` for map-initiated moves). Must inspect **all** matching edges from `activeLoc.id` to `targetLocationId` in `bundle.neighbor_locations` (and `visible_edges`) against `isMovementEdgeRevealed`, preferring: (1) revealed accessible edge → (2) revealed blocked edge → (3) unrevealed secret edge, so a revealed route is never shadowed by an unrevealed secret edge in GM Mode.
2. **`frontend/src/utils/fastTravelHelpers.ts`**
   - Add `subscribeFastMoveExitsPreference(listener)` notified by `saveFastMoveExitsPreference` (plus `window` `"storage"` event listener) so toggling `Fast Move` inside Composer Exits updates `LiveInspector` / Minimap / Full Map `⚡` cues immediately.
   - Extract shared `buildQuickExitTurnPayload(...)` and `buildTravelToTurnPayload(...)` helpers used by both `useTurnSubmission.ts` and `useInspectorMapMovement.ts` / `AppAuthenticatedWorkspace.tsx`. Keep `diceMode` parity (`nb.is_blocked || (nb.obstacles?.length ?? 0) > 0 ? "auto" : "disabled"` for narrated/raw-blocked quick exits; `"disabled"` for Fast Travel).
3. **`frontend/src/utils/partyHelpers.ts`**
   - Extend `formatQuickExitMessage(nb, hasCoLocatedParty, towardDestinationName?)`: when `towardDestinationName` is provided (for a narrated distant fallback step), emit `"Let's head through the <dir> into <Next Hop>, making our way toward <Target>."` (party) or `"I head through the <dir> into <Next Hop>, making my way toward <Target>."` (solo).
   - Keep `getLocationOverridePrimaryLabel(hasCoLocatedParty)` intact for `LocationOverrideButton` override labels and `partyHelpers.test.ts` parity.
4. **`frontend/src/components/inspector/LocationOverrideButton.tsx`**
   - Upgraded in place with optional `moveAction?: ResolvedMapMoveAction`, `onExecuteMove?: () => void`, `isMoveBusy?: boolean`, and `menuPlacement?: "down" | "up"`. When `moveAction` is provided (all 4 campaign map surfaces), renders the always-split `[ Primary Move | ▾ ]` control with inline-safe auto-width and a `createPortal` `Override (Teleport)` menu; when omitted, preserves legacy override-only rendering.
5. **`frontend/src/components/inspector/useInspectorMapMovement.ts`**
   - Encapsulates `fastMoveEnabled` subscription, `travelReachability` / `travelUnavailableReason`, `resolveMoveAction(targetLocId)`, `executeMapMove(targetLocId, closeFullMap?)`, and a compact `MapMoveController` passed to `InspectorLocationCard`, `MiniMapClusterPreview`, and `SpatialTopologyView` (preserving 800-LOC budgets in `LiveInspector.tsx` and `SpatialTopologyView.tsx`).

---

## 4. Acceptance Criteria
- Clicking the primary half of the split button on a connected 1-hop minimap node or cluster row executes the exit move (Fast Move when eligible & ON, narrated turn otherwise, `diceMode: "auto"` when raw `nb.is_blocked` or obstacles exist, Lock cue strictly from `resolvePlayerMapEdgeAccess`).
- Clicking the chevron half opens the flat `Override (Teleport)` portal menu (with `Move Party Here` / `Move Alone` / `Move Selected…` when co-located with party companions, or `Move Scene Here (Override)` when solo), even when the primary half is disabled or inside `.minimap-cluster-list` / `.map-mobile-peek-bar`.
- Undiscovered secret-only 1-hop exits in GM Mode (`unlock_lore = true`) disable the primary half with `"Undiscovered secret passage"` while keeping Override enabled in the chevron; Player Mode (`unlock_lore = false`) never leaks secret existence.
- On the Full Map (desktop drawer and mobile peek bar, gated on `isLocationSavedInDb`), reachable visited distant locations show `⚡ Travel Here` (`~Nm · K hops`) and run multi-hop Fast Travel even if `Fast Move` is OFF; ineligible distant locations with a revealed accessible path show `Head Toward (via <Next Hop>)` and execute hop 1; unreachable distant locations disable the primary half while keeping Override enabled.
- Editing an earlier turn in `ChatStage` (`isEditingTurn = true`) disables primary in-character map moves with `"Unavailable while editing"` while keeping chevron Override available.
- Triggering an in-character move from the Full Map auto-closes the modal (respecting the unsaved map-edit dirty guard); GM Override keeps it open.
- Mobile peek bar split-button dropdown opens upward without viewport clipping.
- Right-pane `Exits (N)` accordion, `map.exits` persistent state, and unused `.exit-pill` CSS are removed while `.exits-toggle` stays intact for `ContextHealthModal.tsx`; Composer `Exits (N)` remains below the prompt with `Travel to…` intact.
- Minimap SVG nodes and clusters are keyboard-accessible (`tabIndex={0}`, `role="button"`, `Enter`/`Space`), and blocked exits inside `MiniMapClusterPreview` render a `Knock` action.
- All frontend checks (`lint`, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `test`), `check_code_budgets.py --check` (with resolved `InspectorLocationCard.tsx` ratcheted out of `code_budget_baseline.json`), and `generate_arch_docs.py --check` pass.
