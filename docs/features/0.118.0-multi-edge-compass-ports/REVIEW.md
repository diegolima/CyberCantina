---
feature: multi-edge-compass-ports
target_version: 0.118.0
document_type: review
status: completed
last_updated: 2026-12-10
---

# Pre-Implementation Architectural Review
## Multi-Edge Compass Ports, Passage Hub Removal, Minimap Cluster Nodes & Fan-Out Auto-Layout

**Status:** Shipped (`0.118.0`)  
**Worktree / Branch:** `.worktrees/multi-edge-compass-ports` (`feat/multi-edge-compass-ports`)

---

## 1. Architectural Decision: Multi-Edge Compass Ports & Complete Passage Hub Removal

Two approaches were evaluated after inspecting live worlds in `backend/cybercantina.db` (*St. Jude’s Academy*, *The Green Lie*, *Sword Coast*):

1. **Rejected — Virtual Transparent Junction Nodes:**
   - Treating `is_hub=True` (or a new `is_junction` flag) as a non-physical pass-through node across `get_neighbor_locations`, Zone 4 `<connected_locations>`, Phase 1, Phase 5 Clerk, off-screen movement (`advancement.py`, `routine_advancement.py`), and routine/appointment pickers.
   - **Empirical failure on real map data:** In *St. Jude’s Academy*, `The Great Hall — Junction` (`is_hub=1`) sits between `The Great Hall` (`NE`, `5m`), `Administrative Wing Side Corridor` (`SW`, `15m`), and `Main Stairwell` (`W`, `10m`). Flattening across the junction would invent a **phantom `25m` shortcut** directly between `Administrative Wing Side Corridor` and `Main Stairwell` (bypassing `The Great Hall`), preserve synthetic `+5m` distance inflation, and leave overwritten `"Return to ... — Junction"` labels. Meanwhile, real branching corridors (`Rose Garden — Northern Hedge Corridor`, `The Neon Rust's Sewer Entrance`) are already authored as normal `LocationNode`s (`is_hub=0`).
2. **Selected — First-Class Multi-Edge Compass Ports + Complete Passage Hub (`is_hub`) Removal:**
   - `location_edges` (`backend/app/db/schema.sql`) already allows multiple edges sharing `(from_location_id, compass_direction)`, and the entire simulation pipeline (`zone4_ephemeral.py`, `phase1_pre/`, `clerk/`, `movement/`, `parties/`) already handles arbitrary outgoing neighbor counts.
   - Lifting the 1-edge-per-compass-slot cap across backend persistence, improviser, Full Map editor, and draft mappers—while **completely removing Passage Hubs (`is_hub`)** and converting existing `is_hub=1` nodes in databases/campaigns/`.zcc` archives into standard location nodes—eliminates the conceptual clutter and workaround with zero engine-wide virtual-node tax.

---

## 2. Traps, Edge Cases & Planned Mitigations

### 2.1 Backend World Persistence & Wizard Silent Direction Rewrites
- **Trap:** Even after fixing `world_locations.py` (`add_improvised_location` / `add_improvised_link`), **four other backend persistence paths** still unconditionally call `pick_available_compass_direction(preferred, occ)` and silently overwrite shared compass directions whenever a world is saved, created from draft, cloned from a campaign, or normalized in the wizard:
  - `backend/app/db/repos/worlds/update_graph.py:315-320` (`_insert_updated_edges_conn`, used by `PUT /api/worlds/{world_id}`)
  - `backend/app/db/repos/worlds/create.py:247-250, 278-280` (`_insert_draft_edges_conn`)
  - `backend/app/db/repos/worlds/save_from_campaign.py:150-155` (`_insert_saved_world_edges_conn`)
  - `backend/app/wizards/world_wizard.py:79-88` (`_normalize_topology`)
  *(By contrast, `campaign_map_update.py` and `services/zcc/{ingest_worlds,campaign_ingest_structure}.py` already preserve `compass_direction` verbatim.)*
- **Mitigation:** In all four backend paths, normalize and preserve explicit `edge.compass_direction` directly without invoking `pick_available_compass_direction`; only run `pick_available_compass_direction` when `edge.compass_direction` is `None`/omitted (and in `create.py`, use `OPPOSITE_COMPASS[fwd_dir]` directly for the reverse edge when `edge.compass_direction` was explicit or all 8 target ports are occupied). Add Stage 1 backend tests verifying multi-edge shared-slot round-trips on `update_world`, `create_world_from_draft`, and `save_world_from_campaign`.

### 2.2 Versioned `is_hub` Stripping Migration & Legacy `.zcc` Import Hygiene
- **Trap:**
  1. Existing SQLite DBs (including `backend/cybercantina.db` and user instances) have `location_nodes.is_hub` columns with `is_hub=1` rows and may carry `"is_hub": true/false` overrides inside `campaign_spatial_overrides.metadata_override_json` (`schema.sql:466`, `hydration.py`, `campaign_map_update.py`).
  2. `backend/app/db/migrations/legacy_media.py` rebuilds `location_nodes` via `location_nodes_migrated` with an explicit column list including `is_hub`; leaving `is_hub` there while dropping it from `schema.sql` would break legacy DB upgrades.
  3. Existing `.zcc` v1/v2 archives and world JSONs carry `"is_hub": true/false`. If `"is_hub"` is removed from `LocationNode` **and** deleted from `CANONICAL_LOCATION_KEYS` (`validation_and_unsupported.py`), importing any existing `.zcc` archive would falsely emit unsupported-field warnings!
  4. Migrated Passage Hub nodes (e.g., `The Great Hall — Junction`) may still have `icon = "git-branch"` in SQLite; if `"git-branch"` is deleted or excluded from `"location"` scale in `mapIcons.ts`, those migrated nodes would fail icon validation/rendering.
- **Mitigation:**
  - Verify zero SQLite indexes or triggers reference `is_hub` (`schema.sql` has none), then add an idempotent numbered migration module `backend/app/db/migrations/versions/m0007_remove_location_is_hub.py` (`version="0007_remove_location_is_hub"`, `transactional=True`), auto-discovered by `discover_migrations()` in Phase C of `schema_init.py`. It runs `ALTER TABLE location_nodes DROP COLUMN is_hub` when present (Python 3.14 ships SQLite >= 3.45, well above 3.35 `DROP COLUMN` support) and scrubs `"is_hub"` keys from `campaign_spatial_overrides.metadata_override_json` (setting `metadata_override_json = NULL` when empty). Note this works cleanly across brand-new DBs, post-`legacy_media` rebuilt DBs, and existing modern DBs.
  - Remove `is_hub` from `legacy_media.py` (`location_nodes_migrated` DDL and column copy list) and remove `is_hub` columns/fields from `schema.sql`, `legacy_columns.py`, `seed.py`, `seed_updates.py`, `showcase_data/the_green_lie/world.json`, `repos/`, `zcc/` ingest, and Pydantic models (`LocationNode`, `LocationNodeDraft`, `_WizardLocationNodeLLMOutput`), plus dead `COMPASS_PASSAGE_NAMES` (`edges_and_directions.py`, `__init__.py`).
  - **Keep `"is_hub"` inside `CANONICAL_LOCATION_KEYS` (`validation_and_unsupported.py`)** as a recognized legacy key (just like `travel_minutes` and `is_locked_or_hidden`) so legacy `.zcc` / JSON imports silently drop `is_hub` and convert those nodes into standard locations with zero warnings.
  - Keep `"git-branch"` in `mapIcons.ts` under `scales: ["location"]` (re-labeled `"Branch / Fork"`) while removing the `"hub"` scale and all hub UI/badge/octagon code.

### 2.3 Frontend Occupied-Port Blockers, Link Inspector & Deterministic Gestures
- **Trap:** Beyond `useTopologyConnectionMutations.ts`, **five other frontend locations** block or break multi-edge compass slots:
  1. `edgeSnapshotOps.ts:94-106` (`reassignEdgeCompassSlot`) rejects reassigning onto an occupied port.
  2. `edgeSnapshotOps.ts:414-425` (`computeEdgePatchSnapshot`) rejects `compass_direction` / `reciprocal_compass_direction` patches on `slotConflict`.
  3. `MapLinkInspectorSection.tsx:943` disables every occupied compass button (`const isDisabled = isMutatingLocked || Boolean(occupiedBy);`).
  4. `diagnosticsAndGeometry.ts:256-262` (`suggestNewEdgeGeometry`) spills `resolvedSourceSlot` away from `sourceCompass` whenever `sourceOccupiedPorts` contains it, and `EmptyCanvasLinkExistingSection.tsx:308,380` labels it as avoided.
  5. `topologyProjection.ts:263-385` (`resolvePortConnectionPreview`) uses singular `edges.find(...)` and returns one `edgePairKey`, failing to preview or highlight multi-edge ports.
  - Additionally, occupied-port pointer gestures must distinguish dragging a single edge to another slot from dragging outward to create a 2nd/3rd link, and clicking/tapping a `count >= 2` port must work cleanly without extra modals.
- **Mitigation:**
  - Remove the `reassignEdgeCompassSlot` / `computeEdgePatchSnapshot` occupied-slot rejections and remove `Boolean(occupiedBy)` from `MapLinkInspectorSection.tsx` `isDisabled` (net LOC stays `<= 1,206`).
  - Keep `resolvedSourceSlot = sourceCompass` in `suggestNewEdgeGeometry` when geometrically implied, and update `resolvePortConnectionPreview` (via `multiEdgeSlots.ts` to protect `topologyProjection.ts` LOC) to summarize all outgoing edges on `(locationId, slot)`.
  - Enforce one deterministic gesture contract in `CanvasLocationNodes.tsx`, `useTopologyPointerDrag.ts`, and `CanvasHtmlOverlays.tsx`:
    - *`count === 1` (desktop):* Pointer-down starts `portReassignDrag`; inside `LOCATION_PORT_RADIUS + 18` of node center, drop on any slot `!= fromSlot` reassigns (`hitTestSameLocationPortAt` returns `blocked: false` for all slots `!= fromSlot`); crossing outside `LOCATION_PORT_RADIUS + 18` in `handleMove` atomically hands off to `linkDrag` preserving pointer/coords/hoverTarget; click (`!hasMoved`) calls `onSelectEdgePair(edge.id)`.
    - *`count >= 2` (desktop):* Pointer-down starts `linkDrag` from `(loc.id, slot)`; drag `> 14px` creates/opens modal; release without drag (`!dropTarget && dist <= 14`) cycles `onSelectEdgePair` deterministically across sorted outgoing edges on that port with a `statusNotice`.
    - *Mobile / Touch:* `count === 1` arms `armedTouchPort` (tap any other port to reassign, tap same to inspect); thread a new optional callback `onStartTouchPortLink?: (locationId: string, slot: CompassDirection) => void` from `SpatialTopologyView.tsx` → `SpatialTopologyCanvas.tsx` → `CanvasHtmlOverlays.tsx` (`map-touch-port-reassign-bar`) to update banner copy (`"Tap another port to move"`) and render a `"+ Link"` button that clears `armedTouchPort` and opens `EmptyCanvasCreateModal` anchored on `(loc.id, slot)`; `count >= 2` cycles/inspects and exposes `"+ Link"` in the touch banner.

### 2.4 Minimap `"N locations"` Cluster Node: Visual Distinction, Mixed Containers & Presence Coupling
- **Trap:**
  - Unvisited single locations already use `strokeDasharray="2 2"` (`InspectorLocationCard.tsx`), and Full Map "ghosts" mean cross-container portals.
  - A cluster slot may mix indoor (`activeCont`) and external rooms, or mix blocked and open exits.
  - `LiveInspector.tsx` passes `immediateNeighbors.map((n) => n.destination.id)` to `computeMinimapHoverHighlight` (`mapPresence.ts`); if capped at 8, hovering an NPC at a 9th+ neighbor produces no highlight. Meanwhile, `MiniMapPresenceLayer.tsx` iterates `immediateNeighbors` keyed by `miniMapCoords[loc.id]`; if 2+ rooms share a slot coordinate, unmerged badges draw on top of each other.
  - `showExits` defaults to `false`, so clicking a cluster node only to scroll a collapsed list would hide its exits.
  - Three existing frontend test suites (`mobileCampaignUx.test.tsx:837`, `offscreenCharacterVisibilityUi.test.tsx:309,354`, `minimapDblClickExpand.test.tsx:452,493`) instantiate `InspectorLocationCard` directly without `LiveInspector`. Making new cluster props required would break them.
- **Mitigation:**
  - Render `N >= 2` slots as a **stacked double-card** silhouette (offset back card + dashed front rect + count pill/icon + `"N locations"` label).
  - Include a cluster in `sameContainerPts` (amber indoor envelope) **only if all** `N` destinations belong to `activeCont`; otherwise keep it outside with a boundary tick whenever any exit crosses containers.
  - Mark the cluster ray blocked only when **all** exits in the slot are blocked (subtle partial indicator when mixed), formatting distance as `{slot} · {min}–{max}` (or single value when equal).
  - In `LiveInspector.tsx` + `miniMapClusters.ts`: compute uncapped `allImmediateNeighbors` (fed to `computeMinimapHoverHighlight`) and `miniMapSlots` (`<= 8` slot descriptors). Populate `miniMapCoords[dest.id]` for all neighbors, and iterate `miniMapSlots` inside `MiniMapPresenceLayer.tsx` so stationary occupant badges, mid-ray transit buckets, and `hoverHighlight` targets merge structurally per slot with destination-specific tooltips.
  - Keep all new props on `InspectorLocationCardProps` (`miniMapSlots?: MiniMapSlotGroup[]`, `selectedClusterSlot?: CompassDirection | null`, `onSelectClusterSlot?: (slot: CompassDirection | null) => void`) and `MiniMapPresenceLayerProps` (`miniMapSlots?: MiniMapSlotGroup[]`) **optional**, computing `miniMapSlots` from `immediateNeighbors` when omitted.
  - Extend selection state to `{ kind: "location"; id: string } | { kind: "cluster"; slot: CompassDirection }` and render `MiniMapClusterPreview.tsx` directly inside the preview card below the minimap when a cluster is selected, regardless of `showExits`.

### 2.5 Auto-Layout `u = min(a, b)` Orientation Trap & Cardinal Ray Overlap
- **Trap:** In `mapAutoLayout.ts`, `reduceVisibleEdgesForAutoLayout` canonicalizes unordered pairs as `u = min(sourceNodeId, targetNodeId)`, `v = max(sourceNodeId, targetNodeId)`, so outgoing siblings from a parent `P` may appear with either `edge.u === P` or `edge.v === P`. Furthermore, `computeAutoLayoutEdgeLength` clamps short edges to `AUTO_LAYOUT_MIN_SPAN = 150`, causing Phase A and Phase B to pull same-direction siblings to the exact same `(x, y)` before Phase C splits `dx == 0, dy == 0` purely along `Y` (stacking nodes over lines/badges on `N`/`S` rays or skewing diagonals). Meanwhile `computeDefaultNodeCoords` (`topologyProjection.ts`) uses `pickCompassSlot`, spilling a second `SW` room into `S` or `W`.
- **Mitigation:**
  - Perform sibling grouping in **BFS spanning-tree parent order** before Phase A: for each parent `P`, collect its unseeded children, group by outward compass sector (`edge.angleUV` if `P === edge.u`, else `edge.angleUV + Math.PI`), sort deterministically by child node ID, and assign symmetric angular offsets capped at `±18°` (`< 22.5°` half-sector) with minimum `>= 9°` spacing even when distances differ (`10m` vs `400m`), extending `targetLength` outward when `k` siblings saturate the `±18°` chord budget.
  - Write fanned `(angle, targetLength)` back into `reducedEdges` respecting `(u, v)` orientation (`angleUV = fannedAngle` if `P === edge.u`, else `fannedAngle + Math.PI`) so both Phase A and Phase B preserve the fan, while Phase C provides final AABB separation.
  - Mirror symmetric fan-out into `computeDefaultNodeCoords` and `computeGhostNodeCoords` (extracted into `multiEdgeSlots.ts` or `mapAutoLayout.ts` to respect `topologyProjection.ts` LOC budget).

### 2.6 Code-Size Budgets & Existing Test Impact Matrix
- **Trap (Code Budgets in `scripts/code_budget_baseline.json`):**
  - `topologyProjection.ts`: `1,863 / 1,863` LOC (zero headroom)
  - `MapLinkInspectorSection.tsx`: `1,205 / 1,206` LOC (`+1` LOC ceiling)
  - `InspectorLocationCard.tsx`: `941 / 941` LOC (zero headroom — shrinks substantially after removing `is_hub` octagon/badges)
  - `world_locations.py`: `916 / 916` LOC (zero headroom — shrinks substantially after removing 9th-neighbor hub code & `is_hub`)
  - `CanvasLocationNodes.tsx`: `769 / 800` (shrinks after removing `is_hub` octagon rendering), `useTopologyPointerDrag.ts`: `748 / 800`, `LiveInspector.tsx`: `737 / 800`
- **Mitigation:** Place new helpers/components in `frontend/src/components/map/multiEdgeSlots.ts`, `frontend/src/components/inspector/miniMapClusters.ts`, and `frontend/src/components/inspector/MiniMapClusterPreview.tsx` (`<= 800` LOC each), keep `MapLinkInspectorSection.tsx` net delta `<= 0` LOC, and keep `topologyProjection.ts <= 1,863` LOC.
- **Trap (Existing Tests Asserting Retired Behavior or `is_hub` Fixtures):**
  1. **Backend:** `backend/tests/test_engine_and_branches.py:1427-1550` (9th-neighbor Passage Hub creation), `test_interactive_map_editor.py:485,537` (`is_hub`), `test_layered_lore.py:142,366,527,593` (`is_hub`), plus ~24 other backend test files passing `is_hub=...` in `LocationNodeDraft`/`LocationNode`/raw SQL `INSERT`s (will fail Pydantic / SQLite once `is_hub` is removed from schemas & `location_nodes`).
  2. **Frontend:**
     - `frontend/src/components/__tests__/mapEditor.test.tsx:404,553,580,599,1119,1673,1803-1815,1898` (imports/renders `PassageHubCollisionModal`, asserts `getDefaultMapIconKey("hub")`, `"+ Passage Hub"`, `"Create Passage Hub to Share Exit?"`, `"Passage Hub"` in `EmptyCanvasCreateModal`, `computeRayShapeExitDistance(..., { kind: "hub" })`, `inferMapIconKey({ kind: "hub", ... })`, `resolveAutoTargetSlot`, `is_hub` fixtures)
     - `frontend/src/components/map/__tests__/mapTopologyDecomposition.test.tsx` (imports/renders `PassageHubCollisionModal`, tests `reassignEdgeCompassSlot`)
     - `frontend/src/components/__tests__/firstClassMapLinks.test.tsx` (asserts `reassignEdgeCompassSlot` blocks on `"S"`, `hitTestSameLocationPortAt` returns `blocked: true`, tests `resolvePortConnectionPreview`)
     - `frontend/src/components/map/__tests__/spatialConsistencyUi.test.tsx` (asserts `suggestNewEdgeGeometry` `sourceWasOccupied`)
     - `frontend/src/components/__tests__/mapSearch.test.tsx` (`isHub` / `is_hub` badge)
     - `frontend/src/components/__tests__/campaignLoreGmAndMajorEvents.test.tsx:398` (test title `"while keeping Passage Hub locked"`)
     - ~24 frontend test files passing `is_hub: true/false` in `LocationNode` / `LocationNodeDraft` fixtures (caught deterministically by `npx tsc --typeRoots ./node_modules/@types --noEmit`).
- **Mitigation:** Cleanly strip `is_hub` across all test fixtures/SQLite test DDL (adding an explicit `m0007_remove_location_is_hub` idempotency + legacy-DB + `.zcc` `"is_hub"` stripping migration test!), update all six map/search/GM test suites to match the new multi-edge / Passage-Hub-free contracts, and verify via full `pytest`, clean-room `tsc`, `vitest`, and `check_code_budgets.py --check`.
