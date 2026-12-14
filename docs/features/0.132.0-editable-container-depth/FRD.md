---
feature: editable-container-depth
target_version: 0.132.0
document_type: frd
status: completed
last_updated: 2026-12-14
---

# Feature Requirements Document (FRD)
## Editable Container Layer Level (Outside Campaigns)

**Status:** Completed (`v0.132.0`)

---

## 1. Problem Statement & Motivation

CyberCantina organizes Level 0 Locations inside nested spatial containers at Levels 1–4 (`depth: 1 | 2 | 3 | 4`):
- **Level 1 (`Building / Landmark`):** Innermost structure tier that holds Level 0 Locations, supports Container Lore & Secrets (`lore_nodes`), enables Map `MagicWandButton` enrichment, triggers portal auto-promotion prompts, and injects `<parent_container>` ambient descriptions/tags into Phase 2/4 turn prompts.
- **Levels 2–4 (`District / Zone`, `City / Settlement`, `Region / Planet / Realm`):** Macro organizational tiers that group lower-level containers and exterior locations, without container-scoped lore.

Today, a container's `depth` is immutable once created:
1. `ContainerInspectorForm.tsx` renders `Level {selectedContainer.depth} · {depthLabels[selectedContainer.depth]}` solely as a static header badge, with no control to change it.
2. Workspace GM (`backend/app/engine/workspace_gm/world_proposals.py`) lists `"container.depth"` in `_WORLD_FORBIDDEN_FIELDS` and restricts container patches to Level 1 (`_find_level1_container`).

Consequently, when a world author needs to re-tier a map outside of an active campaign (e.g., promoting an L1 structure to an L2 district so sub-buildings can sit inside it, or lowering an empty L3 macro container to L1 so it can carry scoped lore), they must delete and recreate containers and manually re-parent every child node.

---

## 2. Goals & Non-Goals

### Goals
- **G1 — Map Editor UI (`mode === "editor"`):** Expose an interactive segmented `L1 | L2 | L3 | L4` level selector in `ContainerInspectorForm.tsx` whenever editing a world outside an active campaign (both saved worlds in `WorldInspectorModal` and unsaved World Wizard drafts). Keep container depth strictly read-only in active campaigns (`mode === "campaign"`).
- **G2 — Strict Monotonic Hierarchy Bounds:** For any container `C`, compute allowed target levels `[minLevel, maxLevel]` from its immediate hierarchy:
  - `minLevel = maxChildDepth + 1`, where `maxChildDepth = max(child.depth for child in directChildContainers(C))` and `maxChildDepth = 0` when `C` has no child containers (so leaf/location-only containers have `minLevel = 1`).
  - `maxLevel = parent.depth - 1` if `C` has a `parent_container_id`, otherwise `4` at World Root.
  - Levels outside `[minLevel, maxLevel]` remain visible as disabled buttons with descriptive tooltips naming the blocking child or parent container, paired with an inline constraint hint below the segmented control (including when `minLevel === maxLevel`).
- **G3 — Level 1 Lore Guard:** Raising an L1 container (`depth === 1`) to L2–L4 is **blocked** in the Map Editor UI whenever `(selectedContainer.lore_nodes ?? []).length > 0`, with an explicit reason instructing the user to remove or relocate its lore entries first. Display a concise inline hint reminding authors that only Level 1 containers hold Container Lore and inject ambient descriptions/tags into turn prompts.
- **G4 — Smart Default Icon Sync:** When changing `depth` from `oldDepth` to `newDepth`, automatically update `icon` to the new tier's default icon (`building-2` for L1, `map` for L2, `globe-2` for L3/L4) **only** if `icon` is currently null/empty or still matches the old tier's default icon (`getDefaultMapIconKey("container", oldDepth)`). Any custom icon chosen by the user is preserved untouched.
- **G5 — Undo & Spatial Consistency Integration:** Changing a container's level in the Map Editor pushes a single Undo/Redo snapshot (`pushUndo = true`) and routes through `commitGraphWithConsistencyAutoSync` so multi-portal auto-expansion (`scopeLayoutSolver.ts`, which treats `child.depth >= 2` differently from `depth === 1`) stays consistent across L1 ↔ L2+ transitions.
- **G6 — Workspace GM (`propose_asset_changes`) Support:** Remove `"container.depth"` from `_WORLD_FORBIDDEN_FIELDS`, allow `op: "set"` with `value` in `{1, 2, 3, 4}` on containers of **any** depth (`L1–L4`), apply the same smart default-icon sync rule when applying changes, validate the **combined post-batch** hierarchy and lore state at both proposal staging time and user-confirmed apply time, and include `parent_container_id` and `icon` in `compute_world_snapshot_hash` so reparenting or icon edits trigger optimistic concurrency protection cleanly.

### Non-Goals
- **NG1:** Do **not** allow container depth changes during active campaigns (`mode === "campaign"` in UI or `backend/app/db/repos/campaign_map_update.py`).
- **NG2:** Do **not** add depth-switching items to `MapContextMenu.tsx` (keep level editing scoped to `ContainerInspectorForm.tsx`).
- **NG3:** Do **not** auto-reparent containers to World Root or cascade depth changes automatically across parent/child containers in the Map Editor UI.
- **NG4:** Do **not** add L0 Location ↔ L1 Container conversion changes (existing conversion flow stays untouched) or SQLite schema migrations (`containers.depth` already stores `1..4`).

---

## 3. Functional Requirements

### FR-1: Pure Hierarchy Bounds & Depth Mutation Helpers (`frontend/src/components/map/topologySnapshotOps.ts`)
- Add `ContainerDepthOptionState` and `ContainerDepthOptionsResult` types and `computeContainerDepthOptionsPure(params)`:
  - Inputs: `{ container: LocationContainer; containers: readonly LocationContainer[] }`.
  - Compute `directChildren = containers.filter(c => c.parent_container_id === container.id)` and `maxChildDepth = max(c.depth)` (`0` if empty). Collect `blockingChildren = directChildren.filter(c => c.depth === maxChildDepth)`.
  - `minLevel = Math.min(4, maxChildDepth + 1) as 1 | 2 | 3 | 4`.
  - Resolve `parent = container.parent_container_id ? containers.find(c => c.id === container.parent_container_id) : undefined`.
  - `maxLevel = Math.max(1, parent ? parent.depth - 1 : 4) as 1 | 2 | 3 | 4`.
  - Check `loreCount = container.lore_nodes?.length ?? 0` and `hasLore = loreCount > 0`.
  - Deterministic child-floor reason helper:
    - If `blockingChildren.length === 1`: `Contains L${maxChildDepth} "${blockingChildren[0].name}" — lower or move it out first.`
    - If `blockingChildren.length > 1`: `Contains ${blockingChildren.length} L${maxChildDepth} containers (e.g., "${blockingChildren[0].name}") — lower or move them out first.`
  - For each target depth `d` in `[1, 2, 3, 4]`, evaluate block reasons in strict priority order:
    1. If `d === container.depth`: `{ depth: d, allowed: true }` (active tier is always safe/clickable as a no-op even if an external draft ever carried corrupted bounds).
    2. Else if `d < minLevel`: `{ depth: d, allowed: false, reason: childFloorReason }`.
    3. Else if `d > maxLevel && parent`: `{ depth: d, allowed: false, reason: Inside L${parent.depth} "${parent.name}" — move out or raise "${parent.name}" first. }`.
    4. Else if `container.depth === 1 && d > 1 && hasLore`: `{ depth: d, allowed: false, reason: Remove or relocate this container's ${loreCount} lore ${loreCount === 1 ? "entry" : "entries"} before raising above Level 1. }`.
    5. Else: `{ depth: d, allowed: true }`.
  - Return `{ minLevel, maxLevel, hasLore, loreCount, options, constraintHint }`:
    - `constraintHint` prioritizes: (a) locked range (`minLevel >= maxLevel`) naming blocking child/parent, (b) L1 lore guard (`container.depth === 1 && hasLore`), (c) active child floor / parent ceiling summary, or (d) default reminder that only L1 containers carry Container Lore and scene ambiance.
- Add `computeChangeContainerDepthSnapshot(params)`:
  - Inputs: `{ contId: string; nextDepth: 1 | 2 | 3 | 4; workingContainers: LocationContainer[]; workingLocations: LocationNode[]; workingEdges: LocationEdge[] }`.
  - Find `target`; if missing or `nextDepth === target.depth`, return `{ allowed: false }`.
  - Re-check `computeContainerDepthOptionsPure` for `nextDepth`; if `!opt.allowed`, return `{ allowed: false, reason: opt.reason }`.
  - Compute `nextIcon`: if `!target.icon || target.icon === getDefaultMapIconKey("container", target.depth)`, set to `getDefaultMapIconKey("container", nextDepth)`; otherwise keep `target.icon`.
  - Return `{ allowed: true, snapshot: { containers: updatedContainers, locations: workingLocations, edges: workingEdges } }`.

### FR-2: Map Editor Mutation Wiring & UI (`ContainerInspectorForm.tsx` & Drawer Pipeline)
- In `useTopologyEntityMutations.ts` (already re-exported via `...entityMutations` in `useTopologyMutations.ts`):
  - Expose `handleChangeContainerDepth(contId: string, nextDepth: 1 | 2 | 3 | 4)`:
    - Defensively return early if `mode !== "editor" || isMutatingLocked`.
    - Call `computeChangeContainerDepthSnapshot`; if `!result.allowed`, set `statusNotice` when `result.reason` is present and return without pushing Undo.
    - Otherwise commit via `commitGraphWithConsistencyAutoSync(result.snapshot, true)` so Undo history records a single snapshot and spatial layout/consistency recalculates cleanly.
- Wire `onChangeContainerDepth={mut.handleChangeContainerDepth}` from `SpatialTopologyView.tsx` (packed concisely to stay within the `800 LOC` file budget; `SpatialTopologyView.tsx` is at `798 LOC`) → `TopologyDetailsRegion.tsx` → `MapDetailsDrawer.tsx` → `drawerTypes.ts` → `ContainerInspectorForm.tsx`.
- In `MapDetailsDrawer.tsx` (which already receives `containers` and `selectedContainer`), compute `depthOptions` via `useMemo(() => (mode === "editor" && selectedContainer ? computeContainerDepthOptionsPure({ container: selectedContainer, containers }) : null), [mode, selectedContainer, containers])` and pass `depthOptions` + `onChangeContainerDepth` into `ContainerInspectorForm.tsx` (avoiding extra `getContainerDepthOptions` prop-drilling through `SpatialTopologyView.tsx`).
- In `ContainerInspectorForm.tsx`:
  - Keep the top `Level {depth} · {depthLabels[depth]}` badge in all modes.
  - When `mode === "editor"` and `depthOptions` is present, render a dedicated **Container Layer Level** `field-group` containing:
    - Label + active tier name (`L{depth} · {depthLabels[depth]}`).
    - Segmented `L1 | L2 | L3 | L4` button row (`.map-depth-segmented`), with `aria-pressed={d === selectedContainer.depth}`, `disabled={isMutatingLocked || (!opt.allowed && d !== selectedContainer.depth)}`, and `title={opt.reason}` on disabled options. Clicking the currently active level is a safe no-op (`if (d !== selectedContainer.depth) onChangeContainerDepth?.(selectedContainer.id, d)`).
    - Inline `.map-depth-hint` displaying `depthOptions.constraintHint`.
  - When `mode === "campaign"`, omit the level-switcher control and keep the existing read-only behavior unchanged.

### FR-3: Workspace GM (`propose_asset_changes`) Support (`world_container_depth.py`, `world_proposals.py`, `proposals_common.py`, `tool_schemas.py`, `WorkspaceGmChangeRow.tsx`)
- **Snapshot Hash Integrity (`proposals_common.py`):**
  - Include `"parent_container_id": cont.parent_container_id` and `"icon": cont.icon` inside each container entry in `compute_world_snapshot_hash(world)` so reparenting or changing a container's icon in the Map Editor triggers `ProposalConflictError` cleanly instead of bypassing optimistic concurrency.
- **Staging & Validation (`world_container_depth.py` + `world_proposals.py`):**
  - Remove `"container.depth"` from `_WORLD_FORBIDDEN_FIELDS`.
  - Support `field="container.depth"`, `op="set"`, `target_id=<container_id>` for any base container in `world.containers` regardless of current depth (`1..4`).
  - Strictly validate `value` via `parse_container_depth_value(value)`: must be an `int` (and `not isinstance(value, bool)`) in `{1, 2, 3, 4}`; reject booleans, floats, strings, and out-of-range integers with `ProposalValidationError`.
  - Emit a `WorkspaceGmChangeItem` with `value_kind="number"`, `min_value=1`, `max_value=4`, `editable_inline=True`, `before=int(cont.depth)`, `after=next_depth`, `label=f"{cont.name} — Layer Level (L1–L4)"` (returning `None` when `next_depth == int(cont.depth)`).
  - **Deterministic 3-Phase Staging (`build_world_proposal`):**
    1. **Phase A (Pre-scan depths):** Scan `patches` for `field == "container.depth"` (`op == "set"`), verify `target_id` exists via `find_world_container_any_depth`, validate `value` via `parse_container_depth_value`, reject duplicate `container.depth` patches targeting the same container ID, and build `post_batch_depths: dict[str, int]` starting from `{c.id: int(c.depth) for c in base_containers}` updated with all proposed depths.
    2. **Phase B (Build change items using `post_batch_depths`):** Route `post_batch_depths` into `_build_world_single_change`:
       - For `container.lore_nodes`: allow `op == "remove_item"` on any existing base container (regardless of pre-batch or post-batch depth); require `post_batch_depths[cont.id] == 1` for `op in ("add_item", "update_item")`.
       - For `container.name`, `container.description`, `container.environmental_tags`: require `post_batch_depths[cont.id] == 1`.
    3. **Phase C (Combined post-batch simulation & validation):** Whenever `changes` contains any `container.depth` or `container.lore_nodes` item, simulate the ordered passes (`container.lore_nodes` `remove_item` → `container.depth` → `container.lore_nodes` `add_item`/`update_item`) on deep-copied base containers and run `validate_combined_world_containers(world.id, simulated_containers, base_locations)` (which runs `LocationContainer.model_validate` on each container + `validate_container_hierarchy_integrity`), catching partial lore removals (e.g., removing 1 of 2 lore entries + `L1 → L2`) or hierarchy inversions at staging time.
- **Ordered Apply & Re-Validation (`apply_world_proposal`):**
  - Apply non-container edits (`name`, `global_rules.*`, `lore_nodes`, `location.*`), and execute selected `container.*` edits in three deterministic passes:
    1. **Pass 1:** `container.lore_nodes` `op == "remove_item"` (lookup by `chg.parent_id` without requiring pre-batch `depth == 1`).
    2. **Pass 2:** `container.depth` `op == "set"`, validating `eff_val` strictly via `parse_container_depth_value(eff_val)` (rejecting inline floats like `2.5` or out-of-range ints), updating `cont_obj.depth`, and syncing `cont_obj.icon` via `sync_default_container_icon_for_depth` (`DEFAULT_CONTAINER_ICON_BY_DEPTH = {1: "building-2", 2: "map", 3: "globe-2", 4: "globe-2"}`). Inline-editing back to the container's current depth (`1 → 1`) is a valid no-op.
    3. **Pass 3:** Remaining `container.lore_nodes` (`add_item` / `update_item`) AND `container.name`, `container.description`, `container.environmental_tags` — explicitly enforcing `int(cont_obj.depth) == 1` (raising `ProposalValidationError` if false, preventing partial-checkbox bypass when `L2 → L1` is unchecked).
  - Run `validate_combined_world_containers(orig.id, containers, locations)` before constructing `WorldUpdatePayload` and calling `await repo.aupdate_world(...)`.
- **Schema & UI Polish:**
  - Update `tool_schemas.py` (`propose_asset_changes`) to document `container.depth` (`1`–`4`) and clarify that `target_id` accepts any container ID (L1–L4) for `container.depth`, while `container.lore_nodes` and narrative container fields remain scoped to `depth=1`.
  - Update `WorkspaceGmChangeRow.tsx` to pass `step={change.field_path === "container.depth" ? 1 : "any"}` on the numeric input.

### FR-4: Persistence & CoW World Updates
- `WorldUpdatePayload` (`validate_container_hierarchy_integrity` + `LocationContainer.validate_lore_depth`) and `WorldsUpdateMixin.update_world` (`sorted(payload.containers, key=lambda c: c.depth, reverse=True)`) already support arbitrary valid depth changes on save (both in-place and Copy-on-Write when campaigns reference the world).
- `useTopologyPreviewsAndPersistence.ts:446-475` (`capturePendingSelectionSnapshot`) already captures `workingContainers` (including modified `depth`) before save, preserving container selection on Map Editor Save.

### FR-5: In-App Mechanics Catalog Sync
- Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-hierarchy-portals`) with a concise bullet noting that container layer levels (`L1–L4`) can be adjusted in the World Map Editor outside campaigns (within parent/child hierarchy and Level 1 lore bounds).

---

## 4. Acceptance Criteria

1. **Map Editor Bounds:** In `mode === "editor"`, selecting an L2 container inside an L3 parent with an L1 child disables `L1`, `L3`, and `L4` with tooltips naming the blocking child (`L1`) and parent (`L3`), and displays an inline constraint hint. Multiple blocking children at `maxChildDepth` surface a clean pluralized reason.
2. **Leaf Container Floor:** An empty container or container holding only Level 0 locations (`N = 0`) allows lowering all the way to `L1`.
3. **Root Container Ceiling:** A container at World Root allows raising up to `L4` (subject to the L1 lore guard).
4. **L1 Lore Guard:** Raising an L1 container with `lore_nodes.length > 0` to L2–L4 is disabled in the UI with a clear tooltip/hint explaining why; once its lore entries are removed, L2–L4 becomes selectable.
5. **Default Icon Sync:** Changing `L1 → L2` on a container with default `"building-2"` (or `null`) updates its icon to `"map"` (and `"globe-2"` at L3/L4); changing a container with a custom icon (e.g., `"castle"`) preserves `"castle"`.
6. **Undo & Campaign Isolation:** Level changes in `mode === "editor"` can be undone/redone cleanly in one step; in `mode === "campaign"`, the level switcher is absent and `campaign_map_update.py` still rejects depth edits.
7. **Workspace GM Proposals:** Neuromancer can propose `container.depth` changes (single or multi-container batches such as parent `L2 → L3` + child `L1 → L2`, lore removal + `L1 → L2`, or `L2 → L1` + lore add); partial lore removal (`1 of 2`) is rejected at staging time; unchecking `L2 → L1` while leaving `container.description` or `container.lore_nodes` checked is rejected on apply; inline float/out-of-range edits are rejected; reparenting or icon changes invalidate `base_snapshot_hash` (`ProposalConflictError`); and valid applications persist via CoW-safe `aupdate_world`.
