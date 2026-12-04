---
feature: offscreen-character-visibility
target_version: TBD
document_type: plan
status: under_review
last_updated: 2026-12-04
---

# Implementation Plan — Off-Screen Character Visibility & Codex Map Jump

## Phased Implementation Checklist

### Phase 1 — Shared Leaf Types, Visibility & Presence Model (`types/appShell.ts`, `utils/mapPresence.ts`, `codexHelpers.ts`)
- [x] Add shared leaf DTO types in `frontend/src/types/appShell.ts` (zero upward imports; re-exported via `types/index.ts`):
  - [x] `MapExternalFocusRequest`: `{ kind: "location"; id: string; highlightCharacterId?: string; nonce: number } | { kind: "container"; id: string; nonce: number } | { kind: "transit"; fromLocationId: string; toLocationId: string; edgeId?: string; highlightCharacterId?: string; nonce: number }`.
  - [x] `CharacterMapFocusTarget`: `{ kind: "location"; id: string } | { kind: "transit"; fromLocationId: string; toLocationId: string; edgeId?: string }`.
- [x] Create `frontend/src/utils/mapPresence.ts` importing **strictly** from `../types` and `./movementHelpers` (compliant with `dependency-cruiser` `no-utils-local-upward`):
  - [x] `computeVisibleMapPresence(...)`: accepts `locations`, `edges`, `parties`, `characterStates`, `characterRecords`, `activeLocationId`, `unlockLore`, `revealedEdgeIds`, and optional `visitedLocationIds` (defaulting to `locations.filter((l) => l.is_visited).map((l) => l.id)`). Computes `playerReachableIds` via `computeNonSecretReachableLocationIds` when `!unlockLore`, excludes `isCharacterInTransit(...)` characters and the player persona from stationary buckets, validates active transit legs (`waypoints.length >= 2`, both endpoints in `playerReachableIds` when `!unlockLore`, and a visible connecting edge in `edges`), buckets stationary NPCs by `locationId`, aggregates bidirectional transit units by `canonicalPairKey(fromId, toId)`, and exposes per-character visibility/hidden lookup.
  - [x] `projectFullMapPresence(...)`: maps `computeVisibleMapPresence` outputs onto projected nodes (`visibleLocations`, `visibleSupernodes`, `ghostExternalNodes`, and `locationVisibleNodeId`)—rolling stationary descendants + intra-container transit (`visFrom === visTo` inside a supernode) into supernodes, and bucketing inter-node transit units by canonical projected endpoint pair `canonicalPairKey(visFrom, visTo)` for matching against `renderedEdges`.
  - [x] `resolveCharacterMapVisibility(...)`: single helper returning `{ isVisibleOnMap, isInTransit, safeElsewhereLocationName, mapFocusTarget }` for `buildCampaignCharacterEntries`.
  - [x] `computeMinimapHoverHighlight(...)`: resolves hovered/focused `characterId` to `{ kind: "node"; locationId: string } | { kind: "transit-ray"; neighborId: string } | { kind: "route-to"; firstHopNeighborId: string; hopCount: number } | null` via multi-target BFS over visible edges (seeding `[locId]` for stationary targets or `[fromId, toId]` for in-transit targets; preferring unblocked paths first, falling back to blocked visible edges when no unblocked route exists; returning `null` if hidden or unreachable).
  - [x] Perpendicular offset geometry helpers: minimap ray badge offset on opposite normal side of `N · 120m` label clamped inside `[10..320, 10..226]`, and full-map `clipped` edge normal offset (`~16px` when `showLabel` is true, `~10px` when false) clearing distance pills.
- [x] Update `buildCampaignCharacterEntries` in `frontend/src/components/world/codexHelpers.ts` (replacing the 15-line inline `playerReachableIds` block with `resolveCharacterMapVisibility(...)` so `codexHelpers.ts` shrinks below its 1051-LOC baseline):
  - [x] Gate `elsewhereLocationName` when `!unlockLore` and populate `isInTransit` and `mapFocusTarget` on `CodexCampaignCharacterEntry`.
- [x] **Phase 1 Checkpoint**: Run `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)` and `npm --prefix frontend run arch:check` to verify zero layering violations.

### Phase 2 — Minimap Presence, Transit & Hover-Highlight (`LiveInspector`, `InspectorLocationCard`, `CharacterRow`)
- [x] Extract `frontend/src/components/inspector/MiniMapPresenceLayer.tsx` and `frontend/src/components/inspector/MiniMapSelectedOccupants.tsx` so `InspectorLocationCard.tsx` stays `<= 954` LOC:
  - [x] Render emerald (`var(--accent-emerald)` / `var(--emerald-fg)` with `var(--bg-deep)` backing) `User` (1) / `Users` (2+) badges at top-left (`pt.x - 11, pt.y - 10`) on visible minimap nodes (`activeLoc` + `immediateNeighbors`) with `<title>` tooltips listing occupant names.
  - [x] Render clamped perpendicularly offset emerald `User` / `Users` transit badges on visible 1-hop minimap rays (bidirectional `activeLoc ↔ neighbor` match, collapsing multiple moving units into `Users`) with `<title>` tooltips.
  - [x] Render minimap hover highlights: solid emerald highlight ring/glow on matching visible node or 1-hop transit ray; highlighted first-hop exit ray + dashed/dotted directional route-to cue for 2+ hop shortest visible path.
  - [x] Render compact **Occupants** list via `MiniMapSelectedOccupants` inside the selected-location summary card for *any* selected minimap location with `>= 1` visible stationary NPC (including `activeLoc`).
- [x] Update `frontend/src/components/inspector/CharacterRow.tsx` with optional `onHoverCharacter?: (characterId: string | null) => void` wired to `onMouseEnter`/`onMouseLeave`/`onFocus`/`onBlur` without interfering with Codex click or leaf `Remove` button.
- [x] Update `frontend/src/components/LiveInspector.tsx`:
  - [x] Track `hoveredCharacterId` state and clear it when `onOpenCharacterInCodex` fires or when `activeLoc.id` / `bundle.campaign.id` changes.
  - [x] Exclude `in_transit` and hidden characters in Player Mode from `presentCharacterLocations`, and pass `hoveredCharacterId` + presence props (optional on `InspectorLocationCardProps`) into `InspectorLocationCard`.

### Phase 3 — Full Map Presence, Projected Transit Unification & Drawer Occupants
- [x] Derive `mapPresence` and `projectedPresence` inside `frontend/src/components/map/view/useTopologyViewProjections.ts` from `workingLocations`, `workingEdges`, `parties`, `characterStates`, `characterRecords`, `activeLoc?.id`, `unlockLore`, `revealedEdgeIds`, and `projectedTopology` (so both `LiveInspector` and `WorldInspectorModal` share identical visibility without needing extra plumbing in `WorldInspectorBaseAndMapTabs.tsx`), and pass optional `projectedPresence`, `renderedEdges`, and `externalFocusHighlight` props into `SpatialTopologyCanvas` / `CanvasMovementOverlay`.
- [x] Create `frontend/src/components/map/canvas/CanvasPresenceBadge.tsx` for reusable emerald `User`/`Users` SVG badges (supporting compact count pills for container supernodes, `<title>` tooltips, and optional `map-focus-highlight-ring` styling).
- [x] Update `frontend/src/components/map/canvas/CanvasLocationNodes.tsx` (keeping well below 800 LOC):
  - [x] Scope the editor `UserCheck` `data-badge="character-spawn"` pin strictly to `mode === "editor"` (remove `|| unlockLore`).
  - [x] Render emerald occupant `User`/`Users` badge at top-left (`pt.x - 17, pt.y - 17`), shifting to mid-left (`pt.x - 17, pt.y - 3`) when `isUnreachable` `!` occupies top-left.
- [x] Update `frontend/src/components/map/canvas/CanvasNodesLayer.tsx`:
  - [x] Render rolled-up emerald `User`/`Users` + numeric count badge on container supernodes (counting descendant stationary NPCs plus visible intra-container in-transit NPCs).
  - [x] Render emerald `User`/`Users` badge on ghost external nodes when visible stationary NPCs occupy the external destination.
- [x] Update `frontend/src/components/map/canvas/CanvasMovementOverlay.tsx` and `SpatialTopologyCanvas.tsx`:
  - [x] Render unified perpendicularly offset mid-link emerald `User`/`Users` transit badges in `data-layer="map-transit-badges"` (class `map-transit-pin`) for projected inter-node transit buckets matched against `renderedEdges` in **both** Player Mode and GM Mode.
  - [x] Keep `data-layer="gm-movement-overlays"` strictly GM-only (`mode === "campaign" && unlockLore`) for dashed `map-movement-route-line` planned routes and cleanly offset GM unit name tags (removing duplicate GM-only circle pins).
- [x] Create `frontend/src/components/map/drawer/MapOccupantsSection.tsx` and integrate it (via optional props) into:
  - [x] `MapDetailsDrawer.tsx` + `LocationInspectorForm.tsx` (keeping `< 800` LOC) for selected locations.
  - [x] `ContainerInspectorForm.tsx` for selected containers/supernodes (stationary + intra-container transit occupants with room/transit context).
  - [x] `GhostPortalInspector.tsx` for selected ghost external nodes.
  - [x] `MapLinkInspectorSection.tsx` via an optional `occupantsSection?: React.ReactNode` prop passed from `MapDetailsDrawer.tsx`, trimming/extracting `>=` equal lines inside `MapLinkInspectorSection.tsx` so it stays `<= 1223` LOC.
- [x] **Phase 3 Checkpoint**: Run `backend/.venv/bin/python scripts/check_code_budgets.py --check` and `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`.

### Phase 4 — Codex Clickable Location Pill & Extended Map Focus (`transit` + highlight)
- [x] Create `frontend/src/components/world/codexCharacter/CharacterLocationPill.tsx` unifying `Present` / `Elsewhere: <Location>` / `In Transit` wording:
  - [x] Render as `<button type="button">` with trailing affordance icon (`ArrowUpRight` / `Compass`), hover/focus styling, and `aria-label` / `title` when `isCampaignMode && mapFocusTarget && onOpenOnMap` is provided.
  - [x] Render as static non-clickable `<span>` when hidden in Player Mode (`mapFocusTarget === null`) or outside campaign mode.
- [x] Replace inline presence pills in `CodexCharacterDetail.tsx` (`<= 1203` LOC) and `CampaignCharacterStateTab.tsx` (`<= 1091` LOC) with `CharacterLocationPill`; leave `CodexMasterPane.tsx` completely untouched.
- [x] Thread `onOpenOnMap` (`MapExternalFocusRequest` intent without nonce) through `WorldInspectorModal.tsx`, `useWorldInspectorState.ts` (`externalMapFocus: MapExternalFocusRequest | null`), `useWorldCodexData.ts`, `WorldCodexTab.tsx`, and **both** `<CodexCharacterDetail>` render sites in `CodexDetailPane.tsx` (global search at line 316 AND `major_characters` at line 471), keeping `CodexLocationDetail` location/container jumps intact and all new props optional.
- [x] Update `SpatialTopologyView.tsx` and `useTopologyViewportAndFocus.ts`:
  - [x] Extract pure exported `resolveExternalFocusAction(...)` helper handling `"location"`, `"container"`, and `"transit"` (covering all 3 endpoint projection cases: sibling node, collapsed child supernode, cross-boundary ghost external node).
  - [x] Initialize `selectedLocId` to `null` on mount if `props.externalFocusRequest?.kind === "transit"` (preventing the `line 188` selection-clear race), and clear `selectedLocId`/`selectedContainerId`/`selectedGhostLocId` inside the `"transit"` focus path before setting `selectedEdgeState`.
  - [x] Extend `pendingCenterTarget` to `{ kind: "node"; id: string; nonce: number } | { kind: "midpoint"; fromId: string; toId: string; nonce: number }` resolving endpoints across `fullMapCoords`, `ghostCoords`, and `projectedTopology.locationVisibleNodeId`.
  - [x] Wire deterministic `externalFocusHighlight` state (rendered with `map-focus-highlight-ring` on target node or transit badge/edge, cleared on any subsequent manual selection change, `drillIntoContainer`, or modal close).
- [x] Add styles in `frontend/src/styles/06b-map-links-stance-and-schedule.css` and `frontend/src/styles/12b-codex-character-and-mechanics.css` using `00-tokens.css` variables (zero `!important`).

### Phase 5 — Tests, Existing-Test Updates & In-App Mechanics Sync
- [x] Update `frontend/src/components/__tests__/startingLocationsAndPartiesUi.test.tsx:314` so campaign GM mode asserts `.not.toContain('data-badge="character-spawn"')` while `editor` mode still asserts `.toContain('data-badge="character-spawn"')`.
- [x] Verify and extend `frontend/src/components/__tests__/offscreenMovementUi.test.tsx:529-536` so Player Mode continues omitting `data-layer="gm-movement-overlays"` while rendering `data-layer="map-transit-badges"` / `map-transit-pin` for visible transit legs, and GM Mode keeps `gm-movement-overlays`, `map-movement-route-line`, and unified `map-transit-pin`.
- [x] Add pure unit tests in `frontend/src/utils/__tests__/mapPresence.test.ts` covering:
  - [x] Player-Mode masking of secret-only rooms and secret transit links (including `in_transit` with `< 2` waypoints), plus inclusion of unvisited reachable rooms.
  - [x] Exclusion of `in_transit` characters and player persona from stationary counts.
  - [x] `0` / `1` (`User`) / `2+` (`Users`) thresholds across locations, supernodes (with intra-container transit rollup), ghost nodes, and projected-endpoint-collapsed links.
  - [x] Minimap hover highlight: direct node, bidirectional 1-hop transit ray, 2+-hop multi-target BFS (stationary & in-transit, unblocked preference + blocked fallback), coordinate clamping, and hidden/unreachable `null`.
  - [x] `resolveExternalFocusAction` for `"location"`, `"container"`, and all 3 `"transit"` projection cases (sibling, child supernode, ghost external node).
- [x] Add SSR Vitest tests (`ReactDOMServer.renderToStaticMarkup`) covering:
  - [x] `InspectorLocationCard` minimap occupant badges, transit ray badges, hover highlights, and `MiniMapSelectedOccupants` (including `activeLoc`).
  - [x] `SpatialTopologyCanvas` + `MapDetailsDrawer` occupants (locations, supernodes, ghosts, links) and `map-focus-highlight-ring` in both `LiveInspector` and `WorldInspectorModal` Map tab parity.
  - [x] `CharacterLocationPill` clickable `<button>` vs. hidden static `<span>`, unified `In Transit` label, `CodexDetailPane` both render sites, `CodexMasterPane` staying static, and `buildCampaignCharacterEntries` gating `elsewhereLocationName`.
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-parties` and `spatial-links-travel`) concisely to document off-screen presence icons, minimap hover route-to, Player-Mode secret masking, and clickable Codex location pills.

---

## Planned Wiki Updates (Deferred to Merge Time in `../cybercantina-wiki`)

Per repository worktree protocol, do **not** edit `../cybercantina-wiki` inside the feature branch. Apply and commit these updates when merging to `main`:

1. **`Live-Inspector-Map-and-Timeline.md`**:
   - Document emerald `User` / `Users` occupant badges on the minimap and full spatial map (locations, collapsed container supernodes, ghost external nodes).
   - Document perpendicularly offset mid-link in-transit badges and unified Player-Mode vs. GM-Mode overlays (GM Mode additionally retains dashed multi-hop planned routes and unit tags).
   - Document hovering/focusing a character in `Here` or `Elsewhere` to highlight their location, transit ray, or shortest visible exit route on the minimap, plus inspecting occupant names via tooltips, the minimap summary card, and the full-map details drawer.
   - Document Player-Mode visibility boundaries (visible in reachable non-secret locations; hidden in secret-only rooms or undiscovered secret links when GM Mode is off).
2. **`First-Campaign-and-Interface-Tour.md`**:
   - Note the clickable `Present` / `Elsewhere` / `In Transit` pill in the Codex character dossier header and Current State tab that jumps directly to the Map tab focused on that character.
   - Note hover-highlighting from `Here` / `Elsewhere` onto the minimap.
3. **`Playing-Directing-and-Mechanics.md`**:
   - Align off-screen NPC movement & secret-passage visibility notes with the unified Player-Mode spoiler boundary across `Elsewhere`, Codex, minimap, and full map.

---

## Verification Matrix

Run inside `.worktrees/offscreen-character-visibility/` before handoff:
- [x] `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
- [x] `npm --prefix frontend run mechanics:check`
- [x] `npm --prefix frontend run arch:check`
- [x] `npm --prefix frontend run css:audit`
- [x] `npm --prefix frontend run build`
- [x] `npm --prefix frontend test`
- [x] `backend/.venv/bin/python scripts/check_code_budgets.py --check`
- [x] `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] (If any backend files are touched) `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `backend/.venv/bin/pytest backend/tests`
