---
feature: multi-edge-compass-ports
target_version: 0.118.0
document_type: frd
status: completed
last_updated: 2026-12-10
---

# Feature Requirements Document (FRD)
## Multi-Edge Compass Ports, Passage Hub Removal, Minimap Cluster Nodes & Fan-Out Auto-Layout

**Status:** Shipped (`0.118.0`)  
**Worktree / Branch:** `.worktrees/multi-edge-compass-ports` (`feat/multi-edge-compass-ports`)  
**Scope:**
- **Backend:** `backend/app/db/schema.sql`, `backend/app/db/migrations/{legacy_columns,legacy_media}.py`, `backend/app/db/migrations/versions/m0007_remove_location_is_hub.py`, `backend/app/db/{seed,seed_updates}.py`, `backend/app/db/showcase_data/the_green_lie/world.json`, `backend/app/db/repos/world_locations.py`, `backend/app/db/repos/worlds/{create,read,update_graph,save_from_campaign}.py`, `backend/app/db/repos/campaign_map_update.py`, `backend/app/db/repos/campaign_spatial/{edges,hydration}.py`, `backend/app/schemas/world/{entities,drafts,edges_and_directions,validation_and_unsupported,__init__}.py`, `backend/app/services/zcc/{ingest_worlds,campaign_ingest_structure}.py`, `backend/app/wizards/world_wizard.py`, `backend/tests/`
- **Frontend (Map Editor & Auto-Layout):** `frontend/src/types/world.ts`, `frontend/src/components/map/{topologyProjection,multiEdgeSlots,mapAutoLayout,topologySnapshotOps,mapIcons,mapGeometry,mapSearch,MapPaletteBar,TargetEdgeSelector,MapLinkInspectorSection,useTopologyPointerDrag,useTopologyMutations,MapDialogs}.ts(x)`, `frontend/src/components/map/canvas/{canvasTypes,CanvasNodesLayer,CanvasLocationNodes,CanvasHtmlOverlays}.ts(x)`, `frontend/src/components/map/mutations/{useTopologyConnectionMutations,useTopologyEntityMutations,edgeSnapshotOps}.ts`, `frontend/src/components/map/consistency/diagnosticsAndGeometry.ts`, `frontend/src/components/map/dialogs/{EmptyCanvasCreateModal,EmptyCanvasLinkExistingSection,MapIconBrowserModal}.tsx`, `frontend/src/components/map/drawer/{drawerTypes,LocationInspectorForm,ContainerInspectorForm,GhostPortalInspector,MapIconPickerPopover}.ts(x)`, `frontend/src/components/map/view/{TopologyDialogsHost,TopologyDetailsRegion,useTopologyPreviewsAndPersistence}.ts(x)`, `frontend/src/components/map/TopologyHeaderToolbar.tsx`, `frontend/src/components/SpatialTopologyView.tsx`, `frontend/src/components/world/{worldDraftMappers,CodexLocationDetail}.ts(x)`, `frontend/src/components/world/codex/CodexMasterPane.tsx`, `frontend/src/components/world/inspector/WorldInspectorBaseAndMapTabs.tsx`, `frontend/src/styles/13a-parties-and-map-search.css`
- **Frontend (Live Inspector Minimap & Mechanics):** `frontend/src/components/LiveInspector.tsx`, `frontend/src/components/inspector/{InspectorLocationCard,MiniMapPresenceLayer,miniMapGeometry,miniMapClusters,MiniMapClusterPreview}.ts(x)`, `frontend/src/utils/mapPresence.ts`, `frontend/src/styles/06a-inspector-panel-and-lore.css`, `frontend/src/components/world/mechanics/mechanicsCatalog.ts`

---

## 1. Problem Statement & Motivation

Today, SQLite `location_edges` (`backend/app/db/schema.sql`) already permits multiple outgoing edges from the same `from_location_id` sharing a `compass_direction`, and the 5-phase turn pipeline (`context/zone4_ephemeral.py`, `phase1_pre/`, `clerk/`, `movement/`, `parties/`) already processes arbitrary outgoing neighbor lists.

However, upper persistence, editor, and UI layers still enforce an artificial **1-edge-per-compass-slot** restriction via the **Passage Hub (`is_hub`)** construct:
1. **Full Map Editor (`useTopologyConnectionMutations.ts`, `PassageHubCollisionModal.tsx`, `edgeSnapshotOps.ts`, `MapLinkInspectorSection.tsx`):** Linking onto or reassigning an already-occupied compass port either intercepts the link to spawn a synthetic `Passage Hub` ("Junction") node or rejects the port move.
2. **Backend Persistence, Improviser & World Wizard (`world_locations.py`, `worlds/{update_graph,create,save_from_campaign}.py`, `world_wizard.py`):** `add_improvised_location` / `add_improvised_link` cap nodes at 8 distinct neighbors and spawn a directional `Passage Hub` (`is_hub=1`) on the 9th neighbor, while `update_graph.py`, `create.py`, `save_from_campaign.py`, and `world_wizard.py` silently rewrite shared explicit `compass_direction` values via `pick_available_compass_direction` during saves/drafts/copies.
3. **Live Inspector Minimap (`LiveInspector.tsx`, `InspectorLocationCard.tsx`):** Truncates `immediateNeighbors` at `list.length >= 8` and uses `pickCompassSlot` to spill/cap radial slots.

Inspecting real worlds in `backend/cybercantina.db` shows why Passage Hubs (`is_hub`) are a harmful workaround:
- Authors already model real branching corridors as normal `LocationNode`s (e.g., `Rose Garden — Northern Hedge Corridor` in *St. Jude’s Academy*, `The Neon Rust's Sewer Entrance` in *The Green Lie*).
- The sole `is_hub=1` workaround node (`The Great Hall — Junction` in *St. Jude’s Academy*) created **synthetic distance inflation** (`+5m` stub), **mangled return labels** (`"Return to The Great Hall — Junction"`), and a **phantom sibling shortcut** (linking `Administrative Wing Side Corridor` and `Main Stairwell` directly through the junction even though both open onto `The Great Hall`).

Removing both the 1-edge-per-compass-slot restriction and the Passage Hub (`is_hub`) concept altogether—while cleanly migrating existing `is_hub=1` rows and legacy `.zcc` archives into standard location nodes—eliminates the workaround cleanly across the entire stack.

---

## 2. Goals & Non-Goals

### Goals
1. **First-Class Multi-Edge Compass Slots:** Allow any location to hold multiple outgoing/incoming edges on any compass port (`N..NW`) across the Full Map editor, dynamic improviser, world/campaign persistence (`update_graph.py`, `create.py`, `save_from_campaign.py`, `world_wizard.py`), and frontend draft mappers—retiring forced `PassageHubCollisionModal` interception and 9th-neighbor auto-hub spawning.
2. **Complete Removal of Passage Hubs (`is_hub`) & Clean Migration:** Remove the `is_hub` attribute, Passage Hub creation palette/tabs/toggles, and octagon hub rendering across backend and frontend. Automatically convert any existing Passage Hub nodes in SQLite databases (numbered migration `m0007_remove_location_is_hub.py` dropping `is_hub` + scrubbing `campaign_spatial_overrides.metadata_override_json`) and legacy `.zcc` archives (silently stripping `is_hub` without unsupported-field warnings) into standard `LocationNode`s, preserving their IDs, names, descriptions, icons (`"git-branch"` retained as a `"location"` icon), positions, and edges.
3. **Minimap `"N locations"` Ghost-Cluster Node:** Keep the `330×236` radial minimap clean and strictly bounded to the 8 compass directions (`N..NW`) by rendering any slot with `N >= 2` exits as a single stacked ghost-cluster node labeled `"N locations"`, while keeping all exits individually visible in `Exits (N)` and selectable inside the preview card below the minimap, with aggregated occupant/transit presence and hover-route highlights.
4. **Fan-Out Auto-Layout & Minimum Separation:** Upgrade `computeScopedAutoLayout` (`mapAutoLayout.ts`), `computeDefaultNodeCoords`, and `computeGhostNodeCoords` (`topologyProjection.ts`) so siblings sharing a compass direction from the same parent fan out symmetrically within that compass sector with guaranteed minimum footprint clearance—even when distances are identical, similar, or large-degree (`k >= 3`).

### Non-Goals
- **Virtual/transparent junction collapsing** in `get_neighbor_locations`, Zone 4 prompts, Clerk spatial transitions, or off-screen movement.
- **Automatic deletion or graph rewiring of existing junction-named nodes** (existing nodes such as `The Great Hall — Junction` are converted into standard location nodes with `is_hub` stripped so campaigns, branches, and coordinates remain intact; authors can edit or rewire them freely using multi-edge ports).

---

## 3. Functional Requirements

### 3.1 Backend Schema Migration, Dynamic Improviser & World Persistence
1. **Schema Cleanup & Versioned Migration (`backend/app/db/`):**
   - Remove `is_hub INTEGER NOT NULL DEFAULT 0` from `backend/app/db/schema.sql`, `backend/app/db/migrations/legacy_columns.py`, and `backend/app/db/migrations/legacy_media.py` (`location_nodes_migrated` DDL and column copy list).
   - Add an idempotent numbered migration module `backend/app/db/migrations/versions/m0007_remove_location_is_hub.py` (`version="0007_remove_location_is_hub"`, `name="Drop legacy is_hub column and override keys"`, `transactional=True`), auto-discovered by `discover_migrations()` in Phase C of `schema_init.py`:
     - If `"is_hub"` exists in `PRAGMA table_info(location_nodes)`, execute `ALTER TABLE location_nodes DROP COLUMN is_hub` so every existing `is_hub = 1` row becomes a standard `LocationNode` with all spatial data and edges intact.
     - Scrub `"is_hub"` from `campaign_spatial_overrides.metadata_override_json` for any row matching `metadata_override_json LIKE '%"is_hub"%'` (parse JSON, pop `"is_hub"`, and write `NULL` if empty else serialized JSON).
   - Remove all `is_hub` reads, writes, and conditionals from `seed.py`, `seed_updates.py`, `showcase_data/the_green_lie/world.json`, `repos/world_locations.py`, `repos/worlds/{create,read,update_graph,save_from_campaign}.py`, `repos/campaign_map_update.py`, `repos/campaign_spatial/{edges,hydration}.py`, `services/zcc/{ingest_worlds,campaign_ingest_structure}.py`, and `wizards/world_wizard.py`.
2. **Pydantic Schemas, Dead Constants & `.zcc` Import Tolerance (`backend/app/schemas/world/`):**
   - Remove `is_hub` from `LocationNode` (`entities.py`) and `LocationNodeDraft` / `_WizardLocationNodeLLMOutput` (`drafts.py`), and remove dead `COMPASS_PASSAGE_NAMES` from `edges_and_directions.py` and `schemas/world/__init__.py`.
   - **Retain `"is_hub"` in `CANONICAL_LOCATION_KEYS` (`validation_and_unsupported.py`)** as a recognized legacy key (matching `travel_minutes` and `is_locked_or_hidden`) so importing legacy `.zcc` v1/v2 archives or JSON payloads containing `"is_hub": true/false` cleanly strips `is_hub` and imports those nodes as standard locations without emitting unsupported-field warnings.
3. **`WorldLocationsMixin.add_improvised_location` & `add_improvised_link` (`backend/app/db/repos/world_locations.py`):**
   - In `add_improvised_location`: remove the `len(distinct_dest_ids) < 8` cap and the entire 9th-neighbor Passage Hub creation / recursive hub delegation branch. When `spec.compass_direction` is explicitly set, normalize and use `target_dir` directly even if occupied (with `rev_dir = OPPOSITE_COMPASS[target_dir]`); when omitted, prefer an unoccupied slot via `pick_available_compass_direction` if one is free, falling back to `target_dir` directly once all 8 slots are occupied.
   - In `add_improvised_link`: remove the `len(distinct_from_dests) >= 8` hub-delegation block and attach directly between `from_location_id` and `to_location_id`, preserving explicit `spec.compass_direction` even when occupied and falling back to `pick_available_compass_direction` only when unspecified.
4. **World Save / Create / Save-From-Campaign / Wizard Persistence:**
   - Update `backend/app/db/repos/worlds/update_graph.py` (`_insert_updated_edges_conn`), `backend/app/db/repos/worlds/create.py` (`_insert_draft_edges_conn`), `backend/app/db/repos/worlds/save_from_campaign.py` (`_insert_saved_world_edges_conn`), and `backend/app/wizards/world_wizard.py` (`_normalize_topology`):
     - Whenever `edge.compass_direction` is explicitly set, normalize and preserve it verbatim without calling `pick_available_compass_direction`.
     - Only invoke `pick_available_compass_direction` when `edge.compass_direction` is `None`/omitted (for bidirectional reverse edges in `create.py`, use `OPPOSITE_COMPASS[fwd_dir]` directly when `edge.compass_direction` was explicit or when all 8 target ports are full).
     - *(Note: `campaign_map_update.py` and `services/zcc/{ingest_worlds,campaign_ingest_structure}.py` already preserve `compass_direction` verbatim.)*
5. **World Draft Mapping (`frontend/src/components/world/worldDraftMappers.ts`):**
   - Preserve explicit `compass_direction` values on `LocationEdgeDraft` -> `LocationEdge` mappings instead of overwriting a shared direction via `pickCompassSlot`. Only call `pickCompassSlot` when `edge.compass_direction` is missing/null. Remove `is_hub` mapping.

### 3.2 Full Map Editor Multi-Edge Ports, Passage Hub UI Removal & Connection Flow
1. **Complete Removal of Passage Hubs (`is_hub` & `PassageHubCollisionModal`):**
   - Delete `PassageHubCollisionModal.tsx` and remove `computeHubCollisionSnapshot` (`topologySnapshotOps.ts`) and all `hubCollisionModal` state/props/handlers across `SpatialTopologyView.tsx`, `useTopologyConnectionMutations.ts`, `useTopologyMutations.ts`, `TopologyDialogsHost.tsx`, `useTopologyPreviewsAndPersistence.ts`, and `MapDialogs.tsx`.
   - Remove `is_hub?: boolean` from `frontend/src/types/world.ts` (`LocationNode`, `LocationNodeDraft`) and remove all `"hub"` / `Passage Hub` / `is_hub` UI controls, badges, octagon shapes, and types across:
     - `MapPaletteBar.tsx` (remove `"hub"` from `PaletteItemKind` so palette shows `+ Location` and `+ Container`)
     - `EmptyCanvasCreateModal.tsx`, `CanvasHtmlOverlays.tsx`, `LocationInspectorForm.tsx` (remove `Passage Hub` tab, legend item, quick-add button, badge, and checkbox)
     - `CanvasLocationNodes.tsx`, `InspectorLocationCard.tsx` (remove octagon rendering, hub radius, and `HUB` badge), `CodexMasterPane.tsx`, `CodexLocationDetail.tsx`, `mapSearch.ts` (`isHub`), `frontend/src/styles/13a-parties-and-map-search.css` (`.map-search-badge--hub`)
     - `mapGeometry.ts`, `canvasTypes.ts`, `TopologyDetailsRegion.tsx`, `TopologyDialogsHost.tsx`, `TopologyHeaderToolbar.tsx`, `EmptyCanvasLinkExistingSection.tsx`, `GhostPortalInspector.tsx`, `CanvasNodesLayer.tsx`, `useTopologyPointerDrag.ts`, `useTopologyConnectionMutations.ts`, `useTopologyEntityMutations.ts`, `edgeSnapshotOps.ts`, `topologySnapshotOps.ts`, `topologyProjection.ts`, `WorldInspectorBaseAndMapTabs.tsx`.
   - Remove `"hub"` from `MapIconScaleTag` / `kind` unions (`"location" | "container"`) across `mapIcons.ts`, `MapIconPickerPopover.tsx`, `MapIconBrowserModal.tsx`, `drawerTypes.ts`, `ContainerInspectorForm.tsx`, and `LocationInspectorForm.tsx`, while **keeping the `"git-branch"` icon entry in `mapIcons.ts` under `scales: ["location"]`** (re-labeled `"Branch / Fork"`) so any legacy migrated node whose persisted `icon` is `"git-branch"` renders cleanly.
2. **Allow Shared Compass Slots in Edge Mutations & Link Inspector:**
   - `frontend/src/components/map/mutations/edgeSnapshotOps.ts`:
     - In `reassignEdgeCompassSlot`: remove the occupied-slot conflict rejection so an edge can be reassigned onto any compass slot (including already-occupied slots).
     - In `computeEdgePatchSnapshot`: remove the `slotConflict` rejection for both `compass_direction` and `reciprocal_compass_direction` patches.
   - `frontend/src/components/map/MapLinkInspectorSection.tsx`:
     - In `renderCompassRow`, change `const isDisabled = isMutatingLocked || Boolean(occupiedBy);` (line 943) to `const isDisabled = isMutatingLocked;` and update the occupied button title from `"occupied by ..."` to `"${slot} — shares port with ${occupiedBy} (move port here)"` (keeping net LOC `<= 1,206`).
3. **Target Port Selection & Geometry Suggestion (`topologyProjection.ts`, `TargetEdgeSelector.tsx`, `consistency/diagnosticsAndGeometry.ts`, `EmptyCanvasLinkExistingSection.tsx`):**
   - Update `resolveAutoTargetSlot(sourceSlot, targetOccupied, explicitTargetSlot)`:
     - Explicit selection returns `{ slot: explicitTargetSlot, collides: targetOccupied.has(explicitTargetSlot), isFallback: false }` and **never blocks** connection creation (`collides` is informational meaning "shares port with existing exit(s)").
     - Auto selection prefers `OPPOSITE_COMPASS[sourceSlot]` if free, else nearest unoccupied slot (`isFallback: true`), else `OPPOSITE_COMPASS[sourceSlot]` (`collides: true, isFallback: false`) — always permitting creation.
   - Update `getLocationOccupiedPorts` (multi-destination summary like `"Admin Wing"` or `"Admin Wing (+1 more)"` when `count >= 2`) and `TargetEdgeSelector.tsx` (replace collision warning copy with calm informational notice `"Shares [NE] with: ..."`).
   - Update `suggestNewEdgeGeometry` (`diagnosticsAndGeometry.ts`) and `EmptyCanvasLinkExistingSection.tsx`: keep `resolvedSourceSlot` on the geometrically implied `sourceCompass` even when `sourceWasOccupied`, and update helper copy to shared-port phrasing.
4. **Multi-Edge Port State, Preview & Canvas Pointer Gestures (`canvasTypes.ts`, `multiEdgeSlots.ts`, `SpatialTopologyCanvas.tsx`, `CanvasNodesLayer.tsx`, `CanvasLocationNodes.tsx`, `CanvasHtmlOverlays.tsx`, `useTopologyPointerDrag.ts`):**
   - Change `outgoingEdgeByLocSlot` from `Map<string, LocationEdge>` to `Map<string, LocationEdge[]>`.
   - Update `resolvePortConnectionPreview` (`topologyProjection.ts` / `multiEdgeSlots.ts`) to inspect **all** outgoing edges on `(locationId, slot)` rather than `edges.find(...)`, returning a multi-destination summary tooltip and matching all `edgePairKeys` on that port when hovered.
   - **Occupied Port Visuals (`CanvasLocationNodes.tsx`):**
     - `count === 1`: Existing cyan occupied port dot + tooltip (`"SW → Admin Wing — drag port to move, drag outward to add link, click to inspect"`).
     - `count >= 2`: Distinct double-ring / count-badged port dot (showing `2`, `3`, …) + tooltip listing all destinations on that port (`"SW (2): Admin Wing, Main Stairwell — drag outward to add link, click to cycle links"`).
   - **Deterministic Occupied Port Pointer Contract (`useTopologyPointerDrag.ts`, `CanvasLocationNodes.tsx`, `CanvasHtmlOverlays.tsx`):**
     - *`count === 1` (Desktop):* Pointer-down starts `portReassignDrag`. Within `LOCATION_PORT_RADIUS + 18` of node center, drop on any slot `!= fromSlot` reassigns (`hitTestSameLocationPortAt` always returns `blocked: false` for slots `!= fromSlot`). Crossing outside `LOCATION_PORT_RADIUS + 18` in `handleMove` atomically hands off to `linkDrag` (`setPortReassignDrag(null)` + `setLinkDrag(...)` preserving `pointerId`, `pointerType`, `startX`, `startY`, `currX`, `currY`, and live `hoverTarget`). Clicking without drag (`!hasMoved`) calls `onSelectEdgePair(edge.id)`.
     - *`count >= 2` (Desktop):* Pointer-down starts `linkDrag` directly from `(loc.id, slot)`. Dragging `> 14px` creates a new link (or opens `EmptyCanvasCreateModal` on open canvas). Releasing without drag (`!dropTarget && dist <= 14`) cycles `onSelectEdgePair` deterministically across sorted outgoing edges on that slot and sets a concise `statusNotice` (`"SW (1/2): Selected link to Admin Wing — click port again to cycle"`).
     - *Mobile / Touch:* On `count === 1`, tapping arms `armedTouchPort` (tapping any other port reassigns even if occupied; tapping same port inspects). Thread a new optional callback `onStartTouchPortLink?: (locationId: string, slot: CompassDirection) => void` from `SpatialTopologyView.tsx` → `SpatialTopologyCanvas.tsx` → `CanvasHtmlOverlays.tsx` (`map-touch-port-reassign-bar`) to update the prompt text (`"Tap another port to move"`) and render a `"+ Link"` button that clears `armedTouchPort` and opens `EmptyCanvasCreateModal` anchored on `(loc.id, slot)`. On `count >= 2`, tapping cycles selection across the slot's edges and surfaces the `"+ Link"` action in the touch banner.

### 3.3 Live Inspector Minimap `"N locations"` Ghost-Cluster Node
1. **Unbounded Neighbor Grouping (`LiveInspector.tsx`, `miniMapClusters.ts`):**
   - Remove the `if (list.length >= 8) break` truncation in `LiveInspector.tsx` so **every** distinct 1-hop destination from `activeLoc` is preserved in `allImmediateNeighbors`.
   - Assign each unique destination its normalized `compass_direction` directly (without `pickCompassSlot` spillover across slots); fall back to `inferCompassDirection(null, nb.direction_label)` only if `compass_direction` is missing/null.
   - Group neighbors by slot via `miniMapClusters.ts` into `miniMapSlots` (`<= 8` entries in `COMPASS_ORDER`):
     - **Exits List (`Exits (N)`):** Renders every individual outgoing exit in `allImmediateNeighbors` sorted by `COMPASS_ORDER`, showing `[slot] → Name`, distance/time, `Via: ...`, blocked, and obstacle cues.
     - **Minimap Radial Slots (`<= 8` nodes around `activeLoc`):**
       - `slotNeighbors.length === 1`: Renders identically to today's single-location node & ray.
       - `slotNeighbors.length >= 2`: Renders **one stacked ghost-cluster node** at that slot's radial `(x, y)` coordinate:
         - **Visuals:** Subtle offset back-card behind a dashed rounded rect (`strokeDasharray="3 2"`), branch/stack icon (`Layers` / `GitBranch`) + crisp count pill (`N`), and `"N locations"` label underneath (`2 locations`, `3 locations`, etc.). Distinct from single unvisited nodes and from full-map cross-container ghost portals.
         - **Ray Label & Blocked State:** Displays `{slot} · {minDist}–{maxDist}` (or `{slot} · {dist}` when equal). Styled as blocked (`#fb7185` / dashed) only when **all** exits in the cluster are blocked, with a subtle partial-blocked indicator when only some are blocked.
         - **Container Envelope & Boundary Ticks:** Included inside `activeCont`'s amber union envelope only when **all** `N` destinations share `activeCont` (`isSameContainerLocation`). When all are external, stays outside with a standard boundary tick. When **mixed** (some inside `activeCont`, some outside), stays outside the amber envelope with a boundary tick so external destinations are never falsely framed as indoors.
2. **Cluster Selection & Preview Card (`InspectorLocationCard.tsx`, `MiniMapClusterPreview.tsx`):**
   - Extend selection state in `LiveInspector.tsx` to `{ kind: "location"; id: string } | { kind: "cluster"; slot: CompassDirection }` (resetting to `{ kind: "location"; id: activeLoc.id }` on room/campaign change).
   - Clicking a `"N locations"` cluster node selects `{ kind: "cluster", slot }`, rendering `MiniMapClusterPreview` directly inside the **preview card below the minimap**—visible immediately even when `showExits` is collapsed—with header `[SW] · N Exits` and compact rows for all `N` exits (name, distance/time, `Via:` label, blocked/obstacle/unvisited/portal cues, `MiniMapSelectedOccupants`, click-to-inspect single location, and compact `LocationOverrideButton`).
   - Double-clicking (or touch double-tapping) the `"N locations"` cluster node opens the Full Map centered on `activeLoc`.
3. **Aggregated Presence & Hover Highlights (`LiveInspector.tsx`, `MiniMapPresenceLayer.tsx`, `miniMapClusters.ts`):**
   - Keep `miniMapCoords[dest.id]` populated for every neighbor in `allImmediateNeighbors` (all cluster members share that slot's `(x, y)`).
   - Pass `allImmediateNeighbors.map((n) => n.destination.id)` (uncapped) to `computeMinimapHoverHighlight` (`frontend/src/utils/mapPresence.ts`) so hovering an NPC at a 9th+ neighbor still highlights the cluster node/ray.
   - Update `MiniMapPresenceLayer.tsx` to iterate `miniMapSlots` (`<= 8`) rather than raw `immediateNeighbors`:
     - Merge stationary occupants across all `N` destinations of a cluster into one combined emerald presence badge (`Users` icon + total count, tooltip listing occupants per room).
     - Merge `activeLoc ↔ dest` transit buckets across all `N` exits of a cluster onto one mid-ray badge on that slot's ray.
     - Resolve `hoverHighlight` (`node`, `transit-ray`, `route-to`) targeting any member of a cluster onto that cluster's node/ray with exact destination tooltips (`"1 hop via Main Stairwell"`).
   - **Backwards-Compatible Props:** Keep all new props on `InspectorLocationCardProps` (`miniMapSlots?: MiniMapSlotGroup[]`, `selectedClusterSlot?: CompassDirection | null`, `onSelectClusterSlot?: (slot: CompassDirection | null) => void`) and `MiniMapPresenceLayerProps` (`miniMapSlots?: MiniMapSlotGroup[]`) optional, deriving `miniMapSlots` automatically from `immediateNeighbors` when omitted so existing direct test callers stay unbroken.

### 3.4 Map Auto-Layout & Fallback Placement Separation
1. **Symmetric Angular Fan-Out in `computeScopedAutoLayout` (`frontend/src/components/map/mapAutoLayout.ts`):**
   - Account for `reduceVisibleEdgesForAutoLayout` canonicalizing unordered pairs as `u = min(a, b)`, `v = max(a, b)` (so outgoing siblings from parent `P` may appear with `edge.u === P` or `edge.v === P`).
   - Perform sibling fan-out in **BFS spanning-tree parent order** prior to Phase A seeding:
     - For each parent `P`, collect its unseeded BFS children and group them by outward compass sector (`edge.angleUV` if `P === edge.u`, else `edge.angleUV + Math.PI`).
     - Whenever a group has `k >= 2` siblings, sort deterministically by child node ID and compute symmetric angular offsets around the sector center angle:
       - Compute required chord separation `minChord = maxSiblingSpan + AUTO_LAYOUT_BOX_PAD` from real `NodeFootprint`s (`halfW`, `halfH`).
       - Clamp half-spread to `maxHalfAngle = 18°` (`< 22.5°` half-sector) so siblings remain visually inside their compass wedge.
       - Apply minimum angular separation (`>= 9°`) even when distances differ (`10m` vs `400m`), so closer nodes stay clear of farther edge lines/badges.
       - When `k` siblings at their base `targetLength` cannot achieve `minChord` within `±18°`, extend `targetLength` outward (`requiredRadius >= ((k - 1) * minChord) / (2 * maxHalfAngle)`) so all `k` siblings separate cleanly inside the wedge.
     - Write fanned `(angle, targetLength)` back into `ReducedLayoutEdge` respecting `(u, v)` orientation (`angleUV = fannedAngle` if `P === edge.u`, else `fannedAngle + Math.PI`) so both Phase A and Phase B preserve the fan; keep Phase C (AABB separation) as the hard non-overlap guarantee.
2. **Unpositioned Fallback & Ghost Portal Placement (`frontend/src/components/map/topologyProjection.ts` / `multiEdgeSlots.ts`):**
   - In `computeDefaultNodeCoords`: replace `pickCompassSlot(item.dir, usedSlots)` spillover with symmetric angular fan-out + minimum footprint/radius separation per `(parent, dir)` group.
   - In `computeGhostNodeCoords`: seed shared-anchor, shared-direction auto-placed ghost nodes with symmetric angular fan-out offsets so auto-placed ghosts stay cleanly separated in their proper compass direction.

### 3.5 In-App Codex Game Mechanics & Documentation
- Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export` to reflect multi-edge compass ports, Passage Hub retirement, `"N locations"` minimap clusters, and fan-out auto-layout.
- Update sibling wiki pages (`../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`, `../cybercantina-wiki/Authoring-Worlds-Characters-and-Personas.md`, and `../cybercantina-wiki/Importing-and-Exporting.md`) at merge time per `AGENTS.md`.
