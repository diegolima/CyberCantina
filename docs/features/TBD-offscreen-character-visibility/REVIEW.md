---
feature: offscreen-character-visibility
target_version: TBD
document_type: review
status: under_review
last_updated: 2026-12-04
---

# Architectural Review — Off-Screen Character Visibility & Codex Map Jump

## 1. CI Code-Size Budget Constraints & Layering Rules

Several target files are near or already above the 800-LOC CI file budget in `scripts/code_budget_baseline.json` (grandfathered via baseline ratchet—they must **not** grow even 1 LOC above baseline, and files under 800 LOC must stay under 800 LOC):

| File | Current LOC | Baseline Cap | Status / Mitigation |
| :--- | :---: | :---: | :--- |
| `frontend/src/components/map/topologyProjection.ts` | 1863 | 1863 | Keep untouched (rely on `mapPresence.ts` + view projection layer). |
| `frontend/src/components/map/MapLinkInspectorSection.tsx` | 1223 | 1223 | Grandfathered ceiling 1223 — pass `occupantsSection?: React.ReactNode` from `MapDetailsDrawer.tsx` and extract/trim `>=` equal lines inside `MapLinkInspectorSection.tsx` so net LOC stays `<= 1223`. |
| `frontend/src/components/world/CodexCharacterDetail.tsx` | 1203 | 1203 | Grandfathered ceiling 1203 — extract `CharacterLocationPill.tsx` under `codexCharacter/` so net LOC shrinks or stays `<= 1203`. |
| `frontend/src/components/world/codexCharacter/CampaignCharacterStateTab.tsx` | 1091 | 1091 | Grandfathered ceiling 1091 — reuse `CharacterLocationPill.tsx` so net LOC shrinks or stays `<= 1091`. |
| `frontend/src/components/world/codexHelpers.ts` | 1051 | 1051 | Grandfathered ceiling 1051 — replace the 15-line inline `playerReachableIds` computation in `buildCampaignCharacterEntries` with a concise call to `mapPresence.ts` so `codexHelpers.ts` shrinks below 1051. |
| `frontend/src/utils/movementHelpers.ts` | 1030 | 1030 | Keep untouched (import needed helpers into `mapPresence.ts`). |
| `frontend/src/components/inspector/InspectorLocationCard.tsx` | 954 | 954 | Grandfathered ceiling 954 — extract `MiniMapPresenceLayer.tsx` and `MiniMapSelectedOccupants.tsx` so net LOC shrinks or stays `<= 954`. |
| `frontend/src/components/map/canvas/CanvasLocationNodes.tsx` | 767 | 800 | Only 33 LOC headroom — extract `CanvasPresenceBadge.tsx` so it remains comfortably `< 800`. |
| `frontend/src/components/map/drawer/LocationInspectorForm.tsx` | 724 | 800 | 76 LOC headroom — render compact `<MapOccupantsSection ... />` call cleanly well below 800. |
| `frontend/src/components/SpatialTopologyView.tsx` | 672 | 800 | 128 LOC headroom — keep pure focus action resolution in a helper so `SpatialTopologyView.tsx` stays `< 800`. |
| `frontend/src/components/LiveInspector.tsx` | 605 | 800 | 195 LOC headroom — keep visibility & routing math in `frontend/src/utils/mapPresence.ts`. |
| `frontend/src/components/map/canvas/CanvasNodesLayer.tsx` | 547 | 800 | 253 LOC headroom — reuse `CanvasPresenceBadge.tsx` for supernodes and ghost nodes. |
| `frontend/src/components/map/MapDetailsDrawer.tsx` | 310 | 800 | Plenty of headroom — wire `MapOccupantsSection.tsx`. |
| `frontend/src/components/map/canvas/CanvasMovementOverlay.tsx` | 177 | 800 | Plenty of headroom — separate `map-transit-badges` and `gm-movement-overlays`. |

**Critical Layering Rule (`frontend/.dependency-cruiser.cjs`)**:
- Rule `no-utils-local-upward` (`frontend/.dependency-cruiser.cjs`, lines 38–47) forbids **all** imports from `src/utils/` to `src/(api|components|hooks|providers|App.tsx|main.tsx)`—**including `import type`**, because `no-utils-local-upward` does NOT specify `dependencyTypesNot: ["type-only"]`.
- Therefore `frontend/src/utils/mapPresence.ts` must import **only** from `../types` and sibling `../utils/` (such as `./movementHelpers`). It must **never** import from `components/map/topologyProjection.ts` or any React component.
- Place shared focus/presence DTO types (`MapExternalFocusRequest`, `CharacterMapFocusTarget`) in the leaf `frontend/src/types/appShell.ts` (re-exported via `types/index.ts` as needed) so `utils/`, `components/world/`, and `components/map/` share them without violating `no-utils-local-upward` or `no-types-outgoing`.

---

## 2. Spoiler-Leak, Plumbing & State Consistency Traps

### Trap A: Existing `elsewhereLocationName` Leak in `codexHelpers.ts`
- **Finding**: In `frontend/src/components/world/codexHelpers.ts`, `buildCampaignCharacterEntries` computes `playerReachableIds` via `computeNonSecretReachableLocationIds` and passes it to `evaluateRoutinePlanDisplay` / `formatTransitStatusLabel`, **but** sets `elsewhereLocationName: locNames.get(state.current_location_id)` unconditionally.
- **Impact**: If an NPC is in a secret-only location when `!unlock_lore`, `Elsewhere` and Codex currently show the secret room's name. Omitting them from the map while keeping `elsewhereLocationName` would contradict the map and leak the secret.
- **Fix**: Gate `elsewhereLocationName` in `buildCampaignCharacterEntries` using `resolveCharacterMapVisibility(...)` from `mapPresence.ts` so `!playerReachableIds || playerReachableIds.has(state.current_location_id)` is enforced once at the source for `LiveInspector`, `CodexCharacterDetail`, `CampaignCharacterStateTab`, and `CodexMasterPane`.

### Trap B: `in_transit` + Secret-Leg Truncation Fallback
- **Finding**: On the backend (`backend/app/engine/movement/masking.py`), `mask_movement_plan_for_player` truncates `plan.waypoints` to `< 2` entries when the active leg crosses an undiscovered secret edge or enters an unreachable location, while leaving `plan.in_transit = True`.
- **Impact**: `LiveInspector.tsx` currently constructs `presentCharacterLocations` by mapping *every* `characterRows` entry—including `in_transit` characters—to `row.state.current_location_id`. If map occupant badges read that map directly, an NPC in transit across a secret (or normal!) link would falsely appear stationary at their origin room.
- **Fix**:
  1. Never include `isCharacterInTransit(...)` characters in stationary `presentCharacterLocations` or stationary location counts.
  2. Never fall back to `current_location_id` when `plan.in_transit === true`. Only plot a transit marker when `plan.waypoints.length >= 2`, both `fromId = waypoints[0]` and `toId = waypoints[1]` pass `playerReachableIds` (when `!unlock_lore`), and a visible edge connects `fromId` and `toId`.

### Trap C: Client Hover-Routing BFS Graph Boundary
- **Finding**: `computeShortestPathForPlan` in `movementHelpers.ts` skips `edge.is_secret` unless listed in `knownSecretLinks`, and returns `null` if blocked unless `bypassBlockedLinks` allows it.
- **Impact**: For player minimap hover-routing ("which exit leads toward Vex?"), a player may need a route hint even if a visible corridor is temporarily locked/blocked (when no unblocked path exists), **but must never** route across undiscovered secret edges or to a hidden location.
- **Fix**: Implement a dedicated `computeMinimapHoverHighlight` helper in `mapPresence.ts` that:
  - Returns `null` immediately if the target character is hidden in Player Mode.
  - Filters edges to **visible edges only** (non-secret or revealed when `!unlockLore`).
  - Runs a 2-pass BFS (unblocked visible edges first; fallback to all visible edges including blocked ones only if no unblocked path exists) from `activeLoc.id` to target seed(s): `[locId]` for stationary characters, or both visible endpoints `[u, v]` for an in-transit character so the route points toward the nearer endpoint.

### Trap D: Asymmetric 1-Way Links vs. Bidirectional Minimap Rays
- **Finding**: `bundle.neighbor_locations` lists **outgoing** edges from `activeLoc` (up to 8 compass slots via `pickCompassSlot`).
- **Impact**:
  - If an NPC is traveling `neighbor -> activeLoc` along a bidirectional passage, the minimap only draws the `activeLoc -> neighbor` ray. Matching must be **undirected** (`canonicalPairKey(activeLoc.id, nb.destination.id)`), collapsing units moving in either direction onto that ray.
  - If a strictly 1-way incoming link (`neighbor -> activeLoc` with no `activeLoc -> neighbor` edge) exists, there is no ray drawn on the minimap; omit the minimap ray badge cleanly (while the full map still draws the directed edge and its transit badge).

### Trap E: `CodexCharacterDetail` Lacks Graph Inputs & Dual Render Sites in `CodexDetailPane`
- **Finding**: `CodexCharacterDetail.tsx` receives `locations`, `characterEntry`, and `unlockLore`, **not** `edges`, `parties`, or `revealedEdgeIds`. Additionally, `CodexDetailPane.tsx` renders `<CodexCharacterDetail>` in **two** separate code paths:
  1. Global search hit branch (`isGlobalSearchMode` at line 316).
  2. `activeSection === "major_characters"` branch (at line 471).
- **Impact**: Computing `isInTransit` or Player-Mode transit focus inside `CodexCharacterDetail` would be impossible without threading raw graph props through 4 components, and wiring `onOpenOnMap` / `isCampaignMode` on only one branch would leave global search broken.
- **Fix**: Precompute `isInTransit` and `mapFocusTarget: CharacterMapFocusTarget | null` inside `buildCampaignCharacterEntries` (`codexHelpers.ts`), attach them to `CodexCampaignCharacterEntry`, and pass `isCampaignMode` + `onOpenOnMap` at **both** `<CodexCharacterDetail>` render sites in `CodexDetailPane.tsx`.

### Trap F: Missing `revealedEdgeIds` & `renderedEdges` in `SpatialTopologyCanvas` / `CanvasMovementOverlay`
- **Finding**: `SpatialTopologyCanvasProps` (`canvasTypes.ts`) currently does **not** accept `revealedEdgeIds`, and `CanvasMovementOverlay` does **not** receive `renderedEdges` (or `visitedLocationIds`). Meanwhile `WorldInspectorBaseAndMapTabs.tsx` omits `presentCharacterLocations` altogether.
- **Impact**: If `CanvasMovementOverlay` independently tried to recompute `playerReachableIds` without `revealedEdgeIds`, secret revealed edges would be misclassified; if it positioned pins without `renderedEdges` `clipped` coordinates, mid-link pins wouldn't match aggregated supernode or clipped edge segments.
- **Fix**: Compute `mapPresence` once inside `useTopologyViewProjections.ts` (using `workingLocations`, `workingEdges`, `parties`, `characterStates`, `characterRecords`, `activeLoc?.id`, `unlockLore`, `revealedEdgeIds`, and `projectedTopology`), deriving `visitedLocationIds` from `workingLocations.filter(l => l.is_visited).map(l => l.id)` (unioned with `activeLoc?.id`) so both `LiveInspector` and `WorldInspectorModal` share identical parity. Pass `mapPresence` and `renderedEdges` into `SpatialTopologyCanvas` / `CanvasMovementOverlay`.

---

## 3. SVG Geometry & Visual Collision Review

### Minimap (`330 × 236` viewBox in `InspectorLocationCard.tsx`)
- **Occupied regions**:
  - Center node: `24×24` (`r=13` hub), neighbor nodes: `20×20` (`r=11` hub).
  - Top-right corner (`pt.x + 11, pt.y - 10`): cyan portal diamond (`isPortal`).
  - Bottom (`pt.y + 18` / `21` and `pt.y + 27`): `shortName` and `[Container]`/`[Outside]` labels.
  - Ray midpoints: `N · 120m` text at `(midX, midY)` with vertical/horizontal offsets, plus `computeBoundaryMarkerTicks` at 32%–68% of the ray.
- **Safe placement**:
  - **Node occupant badge**: Top-left (`pt.x - 11, pt.y - 10`, compact badge with `User`/`Users` icon). Zero overlap with portal diamond or bottom labels.
  - **Transit ray badge**: Offset perpendicularly `~10–12px` away from `(midX, midY)` on the **opposite normal side** of the ray's `N · 120m` label (for `N`/`S` where text is at `midX + 8`, offset the transit badge left `midX - 10`; for horizontal/diagonal rays where text is above at `midY - 4`, offset below by `+10px` along the perpendicular normal). Clamp coordinates inside `[10..320, 10..226]` so badges near edges never clip.
  - **Hover highlights**: Render highlight ring behind the node icon/badge, and for 2+ hop route-to, render an emerald glow/dashed overlay along the first-hop ray + subtle directional cue near the exit.

### Full Spatial Map (`SpatialTopologyCanvas` + `CanvasLocationNodes` + `CanvasNodesLayer` + `CanvasMovementOverlay`)
- **Occupied corners on `36×36` location tile (`LOCATION_TILE_HALF = 18`)**:
  - Top-right (`+17, -17`): cyan portal diamond (`DoorOpen`).
  - Bottom-left (`-17, +14`): cyan anchor pin (`Anchor`, `editor || unlockLore`).
  - Bottom-right (`+17, +14`): emerald `UserCheck` character spawn pin (`editor || unlockLore`).
  - Top-left (`-17, -17`): amber `!` unreachable warning dot (`isUnreachable`).
- **Resolution**:
  - Scope `is_character_starting_location` (`UserCheck`, `data-badge="character-spawn"`) strictly to `mode === "editor"` (remove `|| unlockLore`), eliminating emerald-on-emerald confusion in Campaign Mode.
  - Place live occupant `User`/`Users` badge at **top-left (`pt.x - 17, pt.y - 17`)**—and when `isUnreachable` is also true on that node, keep `!` at `(-17, -17)` and shift the occupant badge to **mid-left (`pt.x - 17, pt.y - 3`)** (clear of `!` above and `Anchor` at `+14` below).
- **Container Supernodes (`148 × 50` card)**:
  - Place an emerald occupant pill (`User`/`Users` + numeric count, counting descendant stationary NPCs + visible intra-container in-transit NPCs) at the top-right beside `L{depth}` or bottom-center/right clear of `ContIcon`, `L{depth}`, name, and subtitle.
- **Ghost External Nodes (`132 × 42` card)**:
  - Place compact emerald `User`/`Users` badge on the **top-right corner** (`pt.x + GHOST_CARD_W / 2 - 4, pt.y - GHOST_CARD_H / 2 + 4`), clear of the left icon and two text lines.
- **Projected Mid-Link Transit Badges & `CanvasMovementOverlay` Reconciliation**:
  - Full-map opaque distance pills sit at `(clipped.midX, clipped.midY)`.
  - Resolve each visible transit unit's endpoints (`fromId`, `toId`) onto visible projected node IDs (`fullMapCoords`, `ghostCoords`, or `projectedTopology.locationVisibleNodeId`). If `visFrom === visTo` inside a collapsed supernode, roll into that supernode's occupant count. Otherwise, bucket units by undirected projected pair `canonicalPairKey(visFrom, visTo)` and attach each bucket to its matching `renderedEdges` entry (`clipped`), offsetting the unified emerald `User`/`Users` badge perpendicularly clear of the distance badge (`~16px` normal offset when `showLabel` is true, `~10px` when `showLabel` is false) inside `data-layer="map-transit-badges"` (class `map-transit-pin`).
  - Keep `data-layer="gm-movement-overlays"` strictly GM-only (`mode === "campaign" && unlockLore`) for dashed `map-movement-route-line` routes and GM unit labels (omitting duplicate GM circle pins so Player Mode never sees `gm-movement-overlays` and GM Mode never gets double pins).

---

## 4. Extended Map Focus Races, Stuck Hover & Lifecycle

1. **Selection-Clear Race on Mount (`SpatialTopologyView.tsx` + `useTopologyViewportAndFocus.ts`)**:
   - `SpatialTopologyView.tsx:280` initializes `selectedLocId` to `activeLocationId` (non-null).
   - `useTopologyViewportAndFocus.ts:188-192` runs an effect: `if (selectedLocId || selectedContainerId || selectedGhostLocId) setSelectedEdgeState(null);`.
   - When switching from Codex → Map tab with `externalFocusRequest.kind === "transit"`, if `selectedLocId` starts as `activeLocationId`, the mount effect race can wipe `selectedEdgeState`.
   - **Mitigation**: Initialize `selectedLocId` to `null` when `props.externalFocusRequest?.kind === "transit"`, and in `resolveExternalFocusAction` / the `externalFocusRequest` effect, clear `selectedLocId`, `selectedContainerId`, and `selectedGhostLocId` whenever applying `"transit"` focus.
2. **`pendingCenterTarget` Midpoint Support**:
   - `pendingCenterTarget` (`useTopologyViewportAndFocus.ts:221-236`) currently only resolves a single `fullMapCoords[id]` node.
   - **Mitigation**: Extend `pendingCenterTarget` to `{ kind: "node"; id: string; nonce: number } | { kind: "midpoint"; fromId: string; toId: string; nonce: number }`. After drilling into `fromLocationId`'s container, resolve each endpoint via `fullMapCoords[id] ?? ghostCoords[id] ?? fullMapCoords[projectedTopology.locationVisibleNodeId?.[id]]` (covering all 3 projection cases: sibling node, collapsed child supernode, or cross-boundary ghost node) and pan to `(-(p1.x + p2.x) / 2, -(p1.y + p2.y) / 2)`.
3. **Deterministic Focus Highlight Lifecycle**:
   - Set `externalFocusHighlight` synchronously when handling `externalFocusRequest` (carrying `highlightCharacterId` → target location/supernode/ghost or transit pair), render a deterministic `map-focus-highlight-ring` class on the focused SVG element (testable in SSR Vitest without `setTimeout`), and clear it on any manual node/edge selection change, `drillIntoContainer`, or modal close.
4. **Stuck Hover State in `LiveInspector.tsx`**:
   - Clear `hoveredCharacterId` when clicking a `CharacterRow` to open the Codex (`onOpenCharacterInCodex`) or whenever `activeLoc.id` / `bundle.campaign.id` changes.

---

## 5. Existing Test Contracts, Optional Props & Node-Only Testability

1. **Existing Test Contracts Directly Impacted**:
   - `frontend/src/components/__tests__/startingLocationsAndPartiesUi.test.tsx:314`: currently asserts `expect(renderCanvas("campaign", true)).toContain('data-badge="character-spawn"')`. Under FRD §3.3 (suppressing the editor's emerald `UserCheck` spawn pin in `mode === "campaign"` so it never collides with live occupant badges), this line must be updated to `not.toContain('data-badge="character-spawn"')` while keeping `editor` mode `toContain` and `CodexLocationDetail` checks intact.
   - `frontend/src/components/__tests__/offscreenMovementUi.test.tsx:529-536`: asserts `playerCanvasHtml` does NOT contain `data-layer="gm-movement-overlays"` and `gmCanvasHtml` contains `data-layer="gm-movement-overlays"`, `map-movement-route-line`, and `map-transit-pin`. Separating `data-layer="map-transit-badges"` (Player & GM, containing `map-transit-pin`) from `data-layer="gm-movement-overlays"` (GM-only, containing `map-movement-route-line` and GM labels) preserves all existing assertions cleanly while allowing Player-Mode transit coverage to be added.
2. **Non-Breaking Optional Props**:
   - Keep every newly added prop on `SpatialTopologyCanvasProps`, `CharacterRowProps`, `CodexCharacterDetailProps`, `MapDetailsDrawerProps`, `InspectorLocationCardProps`, and `CodexDetailPaneProps` **optional** with safe defaults so existing callers and test fixtures compile at every intermediate phase.
3. **Node-Only Vitest Testability (`useEffect` Free)**:
   - Because Vitest runs in Node without `jsdom` (`ReactDOMServer.renderToStaticMarkup` does not execute `useEffect`), extract `resolveExternalFocusAction(...)` as a pure exported function so all 3 `"transit"` projection cases, `"location"` focus, and `"container"` focus are directly unit-tested alongside `mapPresence.ts`.
   - Validate all edits with `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`, `npm --prefix frontend run arch:check`, `npm --prefix frontend run css:audit`, `backend/.venv/bin/python scripts/check_code_budgets.py --check`, and `npm --prefix frontend test`.
