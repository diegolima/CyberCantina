---
feature: editable-container-depth
target_version: 0.132.0
document_type: review
status: completed
last_updated: 2026-12-14
---

# Pre-Implementation Architectural Review
## Editable Container Layer Level (Outside Campaigns)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Pydantic v2 In-Place Mutation Validator Bypass in `apply_world_proposal`
- **Trap:** In `backend/app/engine/workspace_gm/world_proposals.py:732-743`, `apply_world_proposal` mutates existing `LocationContainer` instances in place (`setattr(cont_obj, subkey, ...)`), then passes `containers=containers` into `WorldUpdatePayload`. In Pydantic v2, mutating an already-instantiated `BaseModel` field does **not** re-run its own `@model_validator` (`LocationContainer.validate_lore_depth`) when the outer model validates pre-built `LocationContainer` instances—meaning an L1 container promoted to `depth=2` with non-empty `lore_nodes` could slip past `WorldUpdatePayload` validation unless explicitly re-validated.
- **Mitigation:**
  - Create `validate_combined_world_containers(world_id, containers, locations)` in `backend/app/engine/workspace_gm/world_container_depth.py` that:
    1. Re-validates every container with `LocationContainer.model_validate(c.model_dump())` (triggering `ge=1, le=4` and `validate_lore_depth`).
    2. Calls `validate_container_hierarchy_integrity(world_id=world_id, containers=validated, locations=locations)`.
    3. Converts `ValidationError` / `ValueError` into `ProposalValidationError`.
  - Run `validate_combined_world_containers` both on the simulated post-batch state inside `build_world_proposal` **and** after applying the user's selected items inside `apply_world_proposal`.

### 2. Optimistic Concurrency Gap in `compute_world_snapshot_hash`
- **Trap:** `compute_world_snapshot_hash` (`backend/app/engine/workspace_gm/proposals_common.py:129-151`) hashes container `id`, `depth`, `name`, `description`, `environmental_tags`, and `lore_nodes`, but **omits `parent_container_id` and `icon`**. If an author reparents a container (e.g., moves an L2 container inside an L2 parent) or changes its icon in the Map Editor while a `container.depth` proposal is pending, `apply_world_proposal` would bypass optimistic concurrency (`ProposalConflictError`) and either apply against stale parent bounds or fail with an uncontextualized validation error.
- **Mitigation:**
  - Add `"parent_container_id": cont.parent_container_id` and `"icon": cont.icon` to each serialized container dict in `compute_world_snapshot_hash(world)` (`proposals_common.py`).
  - Cover reparenting and icon edits invalidating `base_snapshot_hash` in `backend/tests/test_workspace_gm_container_depth.py`.

### 3. Workspace GM Batch Ordering, Partial-Checkbox Bypass & Inline Numeric Traps
- **Trap:**
  1. **Staging order & partial lore removals:** If a single `propose_asset_changes` batch lowers `L2 → L1` *and* adds `container.lore_nodes`, or raises `L1 → L2` *and* removes `container.lore_nodes`, or raises parent `L2 → L3` *and* child `L1 → L2`, checking patches one-by-one against pre-batch `world` fails prematurely (`_find_level1_container` checks pre-batch `cont.depth == 1`). Conversely, removing only 1 of 2 lore entries alongside `L1 → L2` must still fail at staging time.
  2. **Partial-checkbox bypass on `container.name` / `description` / `environmental_tags`:** `world_proposals.py:713-732` currently does **not** check `int(cont_obj.depth) == 1` when applying `container.name`, `container.description`, or `container.environmental_tags` (previously only `_build_world_container_change` enforced Level 1 because `depth` was immutable). If a batch proposes `L2 → L1` + `container.description` and the user unchecks `L2 → L1`, applying `container.description` would silently mutate a Level 2 container.
  3. **Apply pass ordering:** In `apply_world_proposal`, applying `container.depth` (`L1 → L2`) before `container.lore_nodes` (`remove_item`) would trigger `Target Level-1 container no longer exists.` (`world_proposals.py:702`).
  4. **Inline numeric floats (`step="any"`):** `WorkspaceGmChangeRow.tsx:200` uses `<input type="number" step="any">`, and `merge_inline_edited_value` (`proposals_common.py:266-283`) accepts `float` values unless explicitly rejected (note: `2.5` returns `2.5`!).
  5. **Duplicate `container.depth` patches:** Multiple `container.depth` patches for the same `target_id` in one batch would generate conflicting checklist rows.
- **Mitigation:**
  - **Deterministic 3-phase staging in `build_world_proposal`:**
    1. Pre-scan `container.depth` patches (validating integer `1..4`, container existence via `find_world_container_any_depth`, rejecting duplicate `container.depth` per container ID) to construct `post_batch_depths`.
    2. Build change items against `post_batch_depths` (`container.lore_nodes` `remove_item` permitted on any existing container; `container.lore_nodes` `add_item`/`update_item` and `container.name`/`description`/`environmental_tags` permitted when `post_batch_depths[cont.id] == 1`).
    3. Simulate the ordered container mutations (`lore remove_item` → `container.depth` → `lore add_item`/`update_item`) on deep-copied base containers and run `validate_combined_world_containers`.
  - **Ordered 3-pass apply in `apply_world_proposal`:**
    1. Pass 1: `container.lore_nodes` `remove_item` (lookup by `chg.parent_id` without requiring pre-batch `depth == 1`).
    2. Pass 2: `container.depth` `set`, strictly parsed via `parse_container_depth_value` (`not isinstance(val, bool) and isinstance(val, int) and val in (1, 2, 3, 4)`), updating `cont_obj.depth` and syncing `cont_obj.icon` via `sync_default_container_icon_for_depth` (inline-editing back to current depth is a clean no-op).
    3. Pass 3: Remaining `container.lore_nodes` (`add_item` / `update_item`) AND `container.name`, `container.description`, `container.environmental_tags` — explicitly enforcing `int(cont_obj.depth) == 1` (`ProposalValidationError`) so unchecking `L2 → L1` blocks narrative edits cleanly.
    4. Run `validate_combined_world_containers` after all selected items are applied.
  - In `WorkspaceGmChangeRow.tsx:200`: pass `step={change.field_path === "container.depth" ? 1 : "any"}`.

### 4. Silent Lore Stripping Trap on Save (`worldInspectorActions.ts` & `worldDraftMappers.ts`)
- **Trap:** Both `frontend/src/components/world/inspector/worldInspectorActions.ts:589-610` and `frontend/src/components/world/worldDraftMappers.ts:207-222,272-285` unconditionally replace `lore_nodes` with `[]` whenever `cont.depth !== 1`. If the Map Editor UI allowed raising an L1 container with attached lore to L2+, that lore would be silently destroyed on save or draft round-trip.
- **Mitigation:** Enforce the L1 lore guard in `computeContainerDepthOptionsPure` (`mode === "editor"`): any L1 container with `(container.lore_nodes?.length ?? 0) > 0` disables L2–L4 with an explicit tooltip and inline hint telling the user to remove or relocate its lore entries first.

### 5. `patchContainer` Default `pushUndo = false` & Spatial Consistency Auto-Sync
- **Trap:** `useTopologyEntityMutations.ts:149-161` defines `patchContainer(contId, patch, pushUndo = false)` for high-frequency text inputs and calls `commitNextGraph` without running spatial consistency/auto-layout sync. Calling `patchContainer` for a level change would skip Undo history and miss `scopeLayoutSolver.ts:562` (`if (child.depth >= 2 || anchoredChildren.has(child.id)) baseExpanded.add(child.id)`), which changes expansion behavior when crossing L1 ↔ L2+.
- **Mitigation:** Implement a dedicated `handleChangeContainerDepth(contId, nextDepth)` callback in `useTopologyEntityMutations.ts` (with defensive `if (mode !== "editor" || isMutatingLocked) return;` guard, calling `computeChangeContainerDepthSnapshot`) and commit via `commitGraphWithConsistencyAutoSync(result.snapshot, true)`.

### 6. Selection Preservation Across CoW World Save & Graph Equality (Verified Reality)
- **Verified Behavior:**
  1. `useTopologyPreviewsAndPersistence.ts:446-475` (`capturePendingSelectionSnapshot`) runs at Map Editor Save time and snapshots live `workingContainers` (including updated `depth` and `parent_container_id`), and `useTopologyViewportAndFocus.ts:375,393` matches saved containers by `(name, depth, parent_container_id)`. Thus saving via the Map Editor Save button preserves container selection across CoW saves (note: saving via `WorldInspectorModal`'s outer modal footer button already bypasses `capturePendingSelectionSnapshot` for all container edits and is unchanged).
  2. `areGraphSnapshotsEqual` (`topologyProjection.ts:1064,1069`) already compares `x.depth !== y.depth` and `(x.icon ?? null) !== (y.icon ?? null)`, so Undo/Redo and dirty-state tracking work automatically.
  3. `backend/app/engine/workspace_gm/context_builder.py:203-211` and `map_view.py:89-117` already serialize `id`, `name`, `depth`, and `parent_container_id` for all L1–L4 containers (no Workspace GM read-path changes needed), and `backend/tests/test_workspace_gm_asset_proposals.py:258-266` does not assert `container.depth` is forbidden.

### 7. Code-Size Budgets, Layering & Test Environment Constraints
- **Baseline Check (`scripts/check_code_budgets.py`):**
  - `frontend/src/components/SpatialTopologyView.tsx`: **`798 / 800` LOC (critical — only 2 LOC headroom!)**
  - `backend/app/engine/workspace_gm/world_proposals.py`: `748 / 800` LOC (52 LOC headroom; `apply_world_proposal` is ~141 LOC).
  - `backend/app/engine/workspace_gm/proposals_common.py`: `316 / 800` LOC.
  - `frontend/src/components/map/drawer/ContainerInspectorForm.tsx`: `489 / 800` LOC.
  - `frontend/src/components/map/topologySnapshotOps.ts`: `386 / 800` LOC.
  - `frontend/src/components/map/mutations/useTopologyEntityMutations.ts`: `656 / 800` LOC.
  - `frontend/src/components/map/MapDetailsDrawer.tsx`: `389 / 800` LOC.
  - `frontend/src/components/map/view/TopologyDetailsRegion.tsx`: `569 / 800` LOC.
  - `frontend/src/styles/13e-map-canvas-controls.css`: `433 / 900` LOC.
- **Mitigation:**
  - **Do not** prop-drill `getContainerDepthOptions` through `SpatialTopologyView.tsx`. Compute `depthOptions` inside `MapDetailsDrawer.tsx` via `useMemo` from its existing `mode`, `selectedContainer`, and `containers` props, and pass only `onChangeContainerDepth={mut.handleChangeContainerDepth}` in `SpatialTopologyView.tsx` packed onto existing line 787 (`handleDeleteContainer={mut.handleDeleteContainer} onChangeContainerDepth={mut.handleChangeContainerDepth}`), keeping `SpatialTopologyView.tsx` at `<= 798 / 800` LOC! (`useTopologyMutations.ts:231` already spreads `...entityMutations`, so it requires zero edits.)
  - Extract Workspace GM container-depth helpers into `backend/app/engine/workspace_gm/world_container_depth.py` (`<= 250 LOC`, all functions `<= 100 LOC`) so `world_proposals.py` stays well under `800 LOC` and every function stays `<= 150 LOC`. Verify `tach check` remains clean (`world_container_depth.py` only imports from `app.schemas.*` and sibling `proposals_common`).
  - Keep `frontend/src/styles/13e-map-canvas-controls.css` strictly inside `@layer features`, using semantic tokens from `00-tokens.css` and zero `!important`.
  - Keep Vitest tests compatible with Node-only SSR (`ReactDOMServer.renderToStaticMarkup` + pure helper unit tests, zero `jsdom` or static `node:*` imports) and verify clean-room `tsc` (`npx tsc --typeRoots ./node_modules/@types --noEmit`) plus `tach check`, `arch:check`, `mechanics:check`, and `css:audit`.
