---
feature: multi-edge-compass-ports
target_version: 0.118.0
document_type: plan
status: completed
last_updated: 2026-12-10
---

# Implementation Plan
## Multi-Edge Compass Ports, Passage Hub Removal, Minimap Cluster Nodes & Fan-Out Auto-Layout

**Related Documents:** [FRD.md](./FRD.md) · [REVIEW.md](./REVIEW.md)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/multi-edge-compass-ports` (`feat/multi-edge-compass-ports`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes & complete Passage Hub (`is_hub`) removal plan to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain final go-ahead before writing production code

---

## Stage 1: Backend Schema Migration (`is_hub` Removal), Improviser & World Persistence
*(Shrink `backend/app/db/repos/world_locations.py` below its `916` LOC baseline; keep `backend/tach.toml` boundaries intact.)*

- [x] Remove `is_hub` from database schema, migrations, seeds, and Pydantic schemas:
  - `backend/app/db/schema.sql`: remove `is_hub INTEGER NOT NULL DEFAULT 0` from `location_nodes`.
  - `backend/app/db/migrations/legacy_media.py`: remove `is_hub` from `location_nodes_migrated` DDL and copied column list.
  - `backend/app/db/migrations/legacy_columns.py`: remove `is_hub` from `location_nodes` additive columns list.
  - Create `backend/app/db/migrations/versions/m0007_remove_location_is_hub.py` (`version="0007_remove_location_is_hub"`, `name="Drop legacy is_hub column and override keys"`, `transactional=True`), auto-discovered by `discover_migrations()` in Phase C of `schema_init.py`:
    - When `"is_hub"` is present in `PRAGMA table_info(location_nodes)`, run `ALTER TABLE location_nodes DROP COLUMN is_hub` (converting all existing `is_hub=1` nodes into standard locations while preserving all other columns & edges).
    - Scrub any `"is_hub"` key from `campaign_spatial_overrides.metadata_override_json` (`NULL` if empty after pop).
  - `backend/app/db/seed.py`, `backend/app/db/seed_updates.py`, `backend/app/db/showcase_data/the_green_lie/world.json`, `backend/app/db/repos/worlds/read.py`, `backend/app/db/repos/campaign_map_update.py`, `backend/app/db/repos/campaign_spatial/{edges,hydration}.py`, `backend/app/services/zcc/{ingest_worlds,campaign_ingest_structure}.py`: remove all `is_hub` SQL columns, dict reads/writes, and hub conditions.
  - `backend/app/schemas/world/entities.py` (`LocationNode`) & `drafts.py` (`LocationNodeDraft`, `_WizardLocationNodeLLMOutput`): remove `is_hub` field.
  - `backend/app/schemas/world/edges_and_directions.py` & `backend/app/schemas/world/__init__.py`: remove dead `COMPASS_PASSAGE_NAMES`.
  - `backend/app/schemas/world/validation_and_unsupported.py`: **keep `"is_hub"` in `CANONICAL_LOCATION_KEYS`** with a legacy comment so importing legacy `.zcc` v1/v2 archives strips `"is_hub"` silently without emitting unsupported-field warnings.
- [x] Update `WorldLocationsMixin.add_improvised_location` and `add_improvised_link` in `backend/app/db/repos/world_locations.py`:
  - Remove the `len(distinct_dest_ids) < 8` cap and the 9th-neighbor Passage Hub creation / recursive hub delegation branch in `add_improvised_location`, and remove `is_hub` from SQL inserts.
  - Remove the `len(distinct_from_dests) >= 8` Passage Hub delegation block in `add_improvised_link`.
  - Preserve explicit `spec.compass_direction` directly even when occupied; invoke `pick_available_compass_direction` only when `spec.compass_direction` is omitted (falling back to `target_dir` / `OPPOSITE_COMPASS[assigned_dir]` when all 8 ports are full).
- [x] Preserve explicit shared `compass_direction` & remove `is_hub` across world save / create / clone / wizard normalization:
  - `backend/app/db/repos/worlds/update_graph.py` (`_insert_updated_edges_conn`): remove `is_hub` SQL writes; preserve explicit `edge.compass_direction` verbatim; call `pick_available_compass_direction` only when `edge.compass_direction` is `None`/omitted.
  - `backend/app/db/repos/worlds/create.py` (`_insert_draft_edges_conn`): remove `is_hub` SQL writes; preserve explicit `edge.compass_direction` on forward edges and use `OPPOSITE_COMPASS[fwd_dir]` directly when explicit or all target ports are full; only spill via `pick_available_compass_direction` when unspecified.
  - `backend/app/db/repos/worlds/save_from_campaign.py` (`_insert_saved_world_edges_conn`): preserve explicit `edge.compass_direction` verbatim without `pick_available_compass_direction`.
  - `backend/app/wizards/world_wizard.py`: remove `is_hub` on wizard drafts (`_fallback_world_expansion` / `_fallback_map_reimagine`) and preserve explicit `edge.compass_direction` in `_normalize_topology`.
- [x] Update & expand backend tests:
  - Strip `is_hub` from backend test fixtures/factories (`factories.py`, `test_interactive_map_editor.py`, `test_layered_lore.py`, etc.).
  - Update `backend/tests/test_engine_and_branches.py:1427-1550` so adding a 9th neighbor and/or multiple neighbors sharing `"N"` attaches directly to the source room without spawning any hub node, and remains branch-safe on checkout/rollback.
  - Add pytest coverage for: (a) `m0007_remove_location_is_hub` idempotency + `init_db` `DROP COLUMN is_hub` + `campaign_spatial_overrides.metadata_override_json` scrubbing on legacy DBs, (b) `.zcc` import of legacy `is_hub: true` nodes converting to standard locations with zero unsupported-field warnings, and (c) `add_improvised_link`, `update_world`, `create_world_from_draft`, and `save_world_from_campaign` preserving multiple edges sharing the same `(from_location_id, compass_direction)`.

---

## Stage 2: Full Map Multi-Edge Ports, Complete Passage Hub Removal & Draft Mapping
*(Strictly respect `topologyProjection.ts <= 1,863` LOC, `MapLinkInspectorSection.tsx <= 1,206` LOC, `CanvasLocationNodes.tsx <= 800` LOC, and `useTopologyPointerDrag.ts <= 800` LOC.)*

- [x] Completely remove `PassageHubCollisionModal`, `is_hub`, and all Passage Hub UI/types/shapes:
  - Delete `PassageHubCollisionModal.tsx`; remove `computeHubCollisionSnapshot` (`topologySnapshotOps.ts`) and all `hubCollisionModal` state/props/handlers across `SpatialTopologyView.tsx`, `useTopologyConnectionMutations.ts`, `useTopologyMutations.ts`, `TopologyDialogsHost.tsx`, `useTopologyPreviewsAndPersistence.ts`, and `MapDialogs.tsx`.
  - Remove `is_hub?: boolean` from `frontend/src/types/world.ts` (`LocationNode`, `LocationNodeDraft`).
  - Remove `"hub"` / `Passage Hub` / `is_hub` UI controls, badges, octagon shapes, search badges, and type branches across:
    - `MapPaletteBar.tsx` (palette shows `+ Location` and `+ Container` only)
    - `EmptyCanvasCreateModal.tsx`, `CanvasHtmlOverlays.tsx`, `LocationInspectorForm.tsx`, `CanvasLocationNodes.tsx`, `InspectorLocationCard.tsx`, `CodexMasterPane.tsx`, `CodexLocationDetail.tsx`, `mapSearch.ts`, `frontend/src/styles/13a-parties-and-map-search.css` (remove `.map-search-badge--hub`)
    - `mapGeometry.ts`, `canvasTypes.ts`, `TopologyDetailsRegion.tsx`, `TopologyDialogsHost.tsx`, `TopologyHeaderToolbar.tsx`, `EmptyCanvasLinkExistingSection.tsx`, `GhostPortalInspector.tsx`, `CanvasNodesLayer.tsx`, `useTopologyPointerDrag.ts`, `useTopologyConnectionMutations.ts`, `useTopologyEntityMutations.ts`, `edgeSnapshotOps.ts`, `topologySnapshotOps.ts`, `topologyProjection.ts`, `worldDraftMappers.ts`, `WorldInspectorBaseAndMapTabs.tsx`.
  - Remove `"hub"` from `MapIconScaleTag` / `kind` unions (`"location" | "container"`) across `mapIcons.ts`, `MapIconPickerPopover.tsx`, `MapIconBrowserModal.tsx`, `drawerTypes.ts`, `ContainerInspectorForm.tsx`, and `LocationInspectorForm.tsx`, while **keeping `"git-branch"` in `mapIcons.ts` under `scales: ["location"]`** (re-labeled `"Branch / Fork"`) so migrated nodes preserve their icon cleanly.
- [x] Remove occupied-slot rejections in edge snapshot & Link Inspector mutations:
  - `frontend/src/components/map/mutations/edgeSnapshotOps.ts`: remove the conflict rejection in `reassignEdgeCompassSlot` (lines 94–106) and the `slotConflict` rejection in `computeEdgePatchSnapshot` (lines 414–425).
  - `frontend/src/components/map/MapLinkInspectorSection.tsx` (`<= 1,206` LOC): change `const isDisabled = isMutatingLocked || Boolean(occupiedBy);` (line 943) to `const isDisabled = isMutatingLocked;` and update the occupied slot title to `"${slot} — shares port with ${occupiedBy} (move port here)"`.
- [x] Update target slot resolution, geometry suggestions & draft mapping:
  - `frontend/src/components/map/multiEdgeSlots.ts` (new leaf helper under `map/`): hold multi-edge port preview & slot/fan helpers so `topologyProjection.ts` stays `<= 1,863` LOC.
  - `frontend/src/components/map/topologyProjection.ts`: update `resolveAutoTargetSlot`, `getLocationOccupiedPorts` (multi-destination summary like `"Admin Wing (+1 more)"`), and `resolvePortConnectionPreview` (delegate to `multiEdgeSlots.ts` so hovering a multi-edge port previews all outgoing links and highlights matching pair keys).
  - `frontend/src/components/map/TargetEdgeSelector.tsx`: replace collision/warning copy with calm informational notice (`"Shares [NE] with: ..."`).
  - `frontend/src/components/map/consistency/diagnosticsAndGeometry.ts` (`suggestNewEdgeGeometry`, lines 256–262) & `frontend/src/components/map/dialogs/EmptyCanvasLinkExistingSection.tsx` (lines 308, 380): keep `resolvedSourceSlot` on `sourceCompass` even when `sourceWasOccupied`, and update helper copy to shared-port phrasing.
  - `frontend/src/components/world/worldDraftMappers.ts`: preserve explicit `compass_direction` values on edges rather than overwriting shared directions via `pickCompassSlot`.
- [x] Upgrade canvas port state & deterministic pointer/touch gestures (`canvasTypes.ts`, `SpatialTopologyCanvas.tsx`, `CanvasNodesLayer.tsx`, `CanvasLocationNodes.tsx`, `CanvasHtmlOverlays.tsx`, `useTopologyPointerDrag.ts`):
  - Change `outgoingEdgeByLocSlot` from `Map<string, LocationEdge>` to `Map<string, LocationEdge[]>`.
  - Render distinct multi-edge badge/ring & multi-destination tooltip on ports with `count >= 2`.
  - Update `hitTestSameLocationPortAt` so all slots `!= fromSlot` return `blocked: false`.
  - Implement deterministic gestures:
    - `count === 1` (desktop): pointer-down starts `portReassignDrag`; moving outside `LOCATION_PORT_RADIUS + 18` in `handleMove` atomically hands off to `linkDrag` preserving pointer/coords/hoverTarget; click (`!hasMoved`) inspects `edge.id`.
    - `count >= 2` (desktop): pointer-down starts `linkDrag`; releasing without drag (`!dropTarget && dist <= 14`) cycles `onSelectEdgePair` across the slot's sorted outgoing edges with a concise `statusNotice`.
    - Touch: `count === 1` arms `armedTouchPort` (tap any other port to reassign, tap same to inspect); thread `onStartTouchPortLink?: (locationId: string, slot: CompassDirection) => void` from `SpatialTopologyView.tsx` → `SpatialTopologyCanvas.tsx` → `CanvasHtmlOverlays.tsx` (`map-touch-port-reassign-bar`, updating text to `"Tap another port to move"`) to render `"+ Link"` and open `EmptyCanvasCreateModal` on `(loc.id, slot)`; `count >= 2` cycles selection and exposes `"+ Link"` in the touch banner.

---

## Stage 3: Live Inspector Minimap `"N locations"` Ghost-Cluster Node
*(Keep `InspectorLocationCard.tsx <= 941` LOC and `LiveInspector.tsx <= 800` LOC by extracting pure helpers and cluster preview UI.)*

- [x] Create `frontend/src/components/inspector/miniMapClusters.ts`:
  - Group all deduplicated 1-hop `bundle.neighbor_locations` by compass slot (`N..NW`) without the `list.length >= 8` truncation and without `pickCompassSlot` spillover.
  - Compute per-slot `MiniMapSlotGroup` descriptors (`kind: "single" | "cluster"`, `slot`, `neighbors`, `minDistanceMeters`, `maxDistanceMeters`, `allBlocked`, `someBlocked`, `allSameContainer`, `anyCrossesContainer`), merged stationary occupants per slot, merged mid-ray transit buckets per slot, and `hoverHighlight` slot resolution.
- [x] Create `frontend/src/components/inspector/MiniMapClusterPreview.tsx`:
  - Render the selected cluster preview inside the preview card directly below the minimap when `{ kind: "cluster", slot }` is active (header `[SW] · N Exits`, compact list of the `N` exits with distance/time, `Via:` label, blocked/obstacle/unvisited/portal cues, `MiniMapSelectedOccupants`, click-to-inspect single location, and compact `LocationOverrideButton`).
- [x] Wire `LiveInspector.tsx`, `InspectorLocationCard.tsx`, `MiniMapPresenceLayer.tsx`, and `frontend/src/styles/06a-inspector-panel-and-lore.css`:
  - Maintain selection state `{ kind: "location"; id: string } | { kind: "cluster"; slot: CompassDirection }` in `LiveInspector.tsx` (resetting on room/campaign change).
  - Pass uncapped `allImmediateNeighbors.map((n) => n.destination.id)` to `computeMinimapHoverHighlight` (`frontend/src/utils/mapPresence.ts`) and populate `miniMapCoords[dest.id]` for all neighbors (cluster members share their slot's `(x, y)`).
  - Update `InspectorLocationCard.tsx` to render stacked dashed `"N locations"` cluster SVG nodes, range ray labels (`SW · 10–15m`), accurate container envelope / boundary ticks (indoor only when `allSameContainer`), and `MiniMapClusterPreview` when selected (regardless of `showExits`), while `Exits (N)` lists every individual exit sorted by `COMPASS_ORDER`.
  - Update `MiniMapPresenceLayer.tsx` to iterate `miniMapSlots` (`<= 8`) rather than raw `immediateNeighbors` so stationary occupant badges, mid-ray transit buckets, and `hoverHighlight` targets merge cleanly per slot.
  - Keep all new props on `InspectorLocationCardProps` (`miniMapSlots?`, `selectedClusterSlot?`, `onSelectClusterSlot?`) and `MiniMapPresenceLayerProps` (`miniMapSlots?`) optional, deriving `miniMapSlots` from `immediateNeighbors` when omitted so existing direct test callers (`mobileCampaignUx.test.tsx`, `offscreenCharacterVisibilityUi.test.tsx`, `minimapDblClickExpand.test.tsx`) keep passing unchanged.

---

## Stage 4: Auto-Layout & Fallback Placement Fan-Out Separation
*(Keep `topologyProjection.ts <= 1,863` LOC; place shared fan-out math in `mapAutoLayout.ts` / `multiEdgeSlots.ts`.)*

- [x] Upgrade `frontend/src/components/map/mapAutoLayout.ts`:
  - Account for canonicalized `u = min(a, b)`, `v = max(a, b)` edge orientation in `reduceVisibleEdgesForAutoLayout`: perform sibling grouping in **BFS spanning-tree parent order** prior to Phase A seeding, grouping each parent `P`'s unseeded children by outward compass sector (`edge.angleUV` if `P === edge.u`, else `edge.angleUV + Math.PI`).
  - Sort each group deterministically by child node ID, compute symmetric angular offsets within `±18°` (`< 22.5°` half-sector) with minimum `>= 9°` spacing even when distances differ (`10m` vs `400m`), compute chord clearance from real `NodeFootprint`s + `AUTO_LAYOUT_BOX_PAD`, and extend `targetLength` outward when `k` siblings saturate the `±18°` arc.
  - Write fanned `(angle, targetLength)` back onto `reducedEdges` respecting `(u, v)` orientation (`angleUV = fannedAngle` if `P === edge.u`, else `fannedAngle + Math.PI`) so both Phase A and Phase B preserve the fan; keep Phase C (AABB separation) as the hard non-overlap guarantee.
- [x] Upgrade unpositioned & ghost fallback placement (`frontend/src/components/map/topologyProjection.ts` calling `multiEdgeSlots.ts` helpers):
  - Replace `pickCompassSlot(item.dir, usedSlots)` spillover in `computeDefaultNodeCoords` with symmetric angular fan-out + minimum separation.
  - Seed shared-anchor, shared-direction auto-placed ghost portals in `computeGhostNodeCoords` with symmetric angular fan-out offsets.

---

## Stage 5: In-App Mechanics Catalog, Tests & Verification Suite
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export` to reflect multi-edge compass ports, Passage Hub removal, `"N locations"` minimap clusters, and fan-out auto-layout.
- [x] Clean `is_hub` from frontend test fixtures across `frontend/src/**/__tests__/*` (verified via clean-room `tsc`) and update affected map/search tests:
  - `frontend/src/components/__tests__/mapEditor.test.tsx` (lines `404, 553, 580, 599, 1119, 1673, 1803–1815, 1898`: remove `PassageHubCollisionModal`, `is_hub`, `getDefaultMapIconKey("hub")`, `"+ Passage Hub"`, `"Create Passage Hub to Share Exit?"`, `"Passage Hub"` in `EmptyCanvasCreateModal`, `{ kind: "hub" }` assertions; update `resolveAutoTargetSlot` assertions; add fan-out auto-layout tests for `k=2`, `k=3`, `k=5`, equal distances, mixed distances `10m` vs `400m`, and cardinal `N`/`S` rays).
  - `frontend/src/components/map/__tests__/mapTopologyDecomposition.test.tsx` (remove `PassageHubCollisionModal` assertions; update `reassignEdgeCompassSlot` shared-slot assertions).
  - `frontend/src/components/__tests__/firstClassMapLinks.test.tsx` (update `reassignEdgeCompassSlot`, `hitTestSameLocationPortAt`, and `resolvePortConnectionPreview` multi-edge tests, plus `count === 1` ring-vs-outward drag handoff and `count >= 2` cycling tests).
  - `frontend/src/components/map/__tests__/spatialConsistencyUi.test.tsx` (update `suggestNewEdgeGeometry` shared-slot assertions).
  - `frontend/src/components/__tests__/mapSearch.test.tsx` (remove `isHub` / `is_hub` badge assertions).
  - `frontend/src/components/__tests__/campaignLoreGmAndMajorEvents.test.tsx` (line `398`: update `"while keeping Passage Hub locked"` test wording).
- [x] Add minimap cluster unit + SSR tests (`frontend/src/components/inspector/__tests__/miniMapClusters.test.tsx`):
  - Verify `>8` exits (`Exits (9)`), `"N locations"` cluster SVG rendering, mixed-container boundary ticks, merged stationary/transit presence, hover route highlights on 9th+ exits, and `MiniMapClusterPreview` rendering even when `showExits=false`.
- [x] Run full verification suite inside `.worktrees/multi-edge-compass-ports`:
  - Backend: `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check` and `backend/.venv/bin/pytest backend/tests`
  - Frontend: `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - Budgets & Arch docs: `backend/.venv/bin/python scripts/check_code_budgets.py --check` and `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Stage 6: Planned Sibling Wiki Updates (Deferred Until Merge Time)
*(Per `AGENTS.md`, apply and verify in `../cybercantina-wiki` on `master` only when merging `feat/multi-edge-compass-ports` to `main`.)*
- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: Update the Minimap & Full Map Editor sections to document multi-edge compass slots (sharing any `N..NW` direction directly, with Passage Hubs retired), `"N locations"` minimap cluster nodes with inline cluster preview & merged presence, and fan-out auto-layout.
- [x] `../cybercantina-wiki/Authoring-Worlds-Characters-and-Personas.md`: Update world map authoring guidance regarding shared compass exits and the removal of Passage Hubs.
- [x] `../cybercantina-wiki/Importing-and-Exporting.md`: Document that legacy `.zcc` archives carrying `is_hub` locations automatically convert them into standard locations on import without warnings.
- [x] Verify `../cybercantina-wiki/_Sidebar.md` and `Home.md` remain accurate.
