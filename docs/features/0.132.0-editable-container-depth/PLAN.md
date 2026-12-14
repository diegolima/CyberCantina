---
feature: editable-container-depth
target_version: 0.132.0
document_type: plan
status: completed
last_updated: 2026-12-14
---

# Implementation Plan — Editable Container Layer Level (Outside Campaigns)

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/editable-container-depth` (`feat/editable-container-depth`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Workspace GM Container Depth Support
*(Keep `world_proposals.py <= 800 LOC`, every Python function `<= 150 LOC`, and `tach check` clean.)*

- [x] Update `backend/app/engine/workspace_gm/proposals_common.py`:
  - Include `"parent_container_id": cont.parent_container_id` and `"icon": cont.icon` on each container entry in `compute_world_snapshot_hash(world)` so reparenting or icon changes invalidate stale pending proposals with `ProposalConflictError`.
- [x] Create `backend/app/engine/workspace_gm/world_container_depth.py` (`<= 250 LOC`, functions `<= 100 LOC`):
  - Define `DEFAULT_CONTAINER_ICON_BY_DEPTH = {1: "building-2", 2: "map", 3: "globe-2", 4: "globe-2"}`.
  - `find_world_container_any_depth(world, cont_id)`: locate any base container (L1–L4, excluding `created_at_turn_id`) by ID, raising `ProposalValidationError` / `ProposalNotFoundError` cleanly.
  - `parse_container_depth_value(value)`: strictly accept integer values (`not isinstance(value, bool) and isinstance(value, int)`) in `{1, 2, 3, 4}` (rejecting booleans, floats, strings, and out-of-range integers) with `ProposalValidationError`.
  - `sync_default_container_icon_for_depth(cont, old_depth, new_depth)`: update `cont.icon` to `DEFAULT_CONTAINER_ICON_BY_DEPTH[new_depth]` only when `cont.icon` is `None`/empty or equals `DEFAULT_CONTAINER_ICON_BY_DEPTH[old_depth]`; preserve custom icons.
  - `build_container_depth_change_item(world, *, target_id, value, rationale, change_id)`: construct a `WorkspaceGmChangeItem` (`field_path="container.depth"`, `op="set"`, `value_kind="number"`, `min_value=1`, `max_value=4`, `editable_inline=True`, `before=int(cont.depth)`, `after=new_depth`, returning `None` when `new_depth == int(cont.depth)`).
  - `validate_combined_world_containers(world_id, containers, locations)`: re-validate each container via `LocationContainer.model_validate(c.model_dump())` (so `validate_lore_depth` runs after in-place edits) and call `validate_container_hierarchy_integrity(world_id=world_id, containers=validated, locations=locations)`, converting `ValidationError` / `ValueError` into `ProposalValidationError`.
  - `prescan_world_post_batch_depths(world, patches)` & `simulate_world_container_batch(world, changes, *, apply_lore_edit_fn)`: compute `post_batch_depths` (rejecting duplicate `container.depth` patches on the same container ID) and simulate ordered passes (`lore remove_item` → `container.depth` → `lore add_item`/`update_item`) on deep-copied base containers for staging-time `validate_combined_world_containers`.
  - `partition_world_container_changes(selected_items)`: partition selected `container.*` items for `apply_world_proposal` into `(lore_removals, depth_changes, remaining_container_changes)`.
- [x] Update `backend/app/engine/workspace_gm/world_proposals.py`:
  - Remove `"container.depth"` from `_WORLD_FORBIDDEN_FIELDS`.
  - Implement 3-phase staging in `build_world_proposal`:
    1. **Phase A:** Call `prescan_world_post_batch_depths(world, patches)` to validate `container.depth` values/targets/duplicates and build `post_batch_depths`.
    2. **Phase B:** Route `post_batch_depths` into `_build_world_single_change` → `_build_world_lore_change` (allowing `container.lore_nodes` `remove_item` on any existing base container; requiring `post_batch_depths[cont.id] == 1` for `add_item`/`update_item`) and `_build_world_container_change` (requiring `post_batch_depths[cont.id] == 1` for `container.name`, `container.description`, `container.environmental_tags`). Route `field == "container.depth"` to `build_container_depth_change_item`.
    3. **Phase C:** Whenever `changes` contains any `container.depth` or `container.lore_nodes` item, run `simulate_world_container_batch` + `validate_combined_world_containers`.
  - Update `apply_world_proposal` to apply `container.*` changes in 3 ordered passes via `partition_world_container_changes`:
    1. **Pass 1:** `container.lore_nodes` `remove_item` (lookup by `chg.parent_id` without requiring pre-batch `depth == 1`).
    2. **Pass 2:** `container.depth` `set`, validated strictly via `parse_container_depth_value`, updating `cont_obj.depth` and syncing `cont_obj.icon` via `sync_default_container_icon_for_depth` (inline-editing back to current depth is a clean no-op).
    3. **Pass 3:** Remaining `container.lore_nodes` (`add_item` / `update_item`) AND `container.name`, `container.description`, `container.environmental_tags` — explicitly enforcing `int(cont_obj.depth) == 1` (`ProposalValidationError`) so unchecking `L2 → L1` cannot bypass Level 1 gating.
    4. Run `validate_combined_world_containers(orig.id, containers, locations)` before `WorldUpdatePayload` and `await repo.aupdate_world(...)`.
- [x] Update `backend/app/engine/workspace_gm/tool_schemas.py`:
  - Document `container.depth` (`1`–`4`) in `propose_asset_changes` field guidance and clarify that `target_id` accepts any container ID (`L1–L4`) for `container.depth` while `container.lore_nodes` and narrative container fields remain scoped to `depth=1`.

---

## Stage 2: Frontend Pure Helpers, Map Editor UI & Workspace GM Row Polish
*(Keep `SpatialTopologyView.tsx <= 800 LOC` [currently 798 LOC], all `.ts`/`.tsx` files `<= 800 LOC`, CSS partials `<= 900 LOC` inside `@layer features`, clean-room `tsc` passing, and `mechanics:check` passing.)*

- [x] Update `frontend/src/components/map/topologySnapshotOps.ts`:
  - Add `ContainerDepthOptionState`, `ContainerDepthOptionsResult`, and `computeContainerDepthOptionsPure({ container, containers })`:
    - `minLevel = Math.min(4, maxChildDepth + 1)` (`1` when no child containers exist).
    - `maxLevel = Math.max(1, parent ? parent.depth - 1 : 4)`.
    - Enforce deterministic block-reason precedence: active depth always allowed (safe no-op) → child floor (`d < minLevel`, with singular/plural multi-child wording) → parent ceiling (`d > maxLevel`) → L1 lore guard (`container.depth === 1 && d > 1 && loreCount > 0`), plus concise `constraintHint`.
  - Add `computeChangeContainerDepthSnapshot({ contId, nextDepth, workingContainers, workingLocations, workingEdges })`:
    - Validate via `computeContainerDepthOptionsPure`; update `depth` and sync `icon` via `getDefaultMapIconKey` only when `icon` is unset or matches the old tier's default icon; preserve custom icons.
- [x] Update `frontend/src/components/map/mutations/useTopologyEntityMutations.ts` (already spread into `useTopologyMutations.ts` return object — no edits needed to `useTopologyMutations.ts`):
  - Add `handleChangeContainerDepth(contId, nextDepth)` guarded by `if (mode !== "editor" || isMutatingLocked) return;` and committing via `commitGraphWithConsistencyAutoSync(result.snapshot, true)`.
- [x] Wire `onChangeContainerDepth` cleanly without exceeding `SpatialTopologyView.tsx` `800 LOC` cap:
  - `frontend/src/components/SpatialTopologyView.tsx`: pass `onChangeContainerDepth={mut.handleChangeContainerDepth}` packed onto an existing `<TopologyDetailsRegion>` prop line (e.g., line 787) so `SpatialTopologyView.tsx` remains `<= 798 LOC`.
  - `frontend/src/components/map/view/TopologyDetailsRegion.tsx`: accept `onChangeContainerDepth` and forward to `<MapDetailsDrawer>`.
  - `frontend/src/components/map/drawer/drawerTypes.ts`: add `onChangeContainerDepth?: (contId: string, nextDepth: 1 | 2 | 3 | 4) => void;` on `MapDetailsDrawerProps`.
  - `frontend/src/components/map/MapDetailsDrawer.tsx`: compute `depthOptions` via `useMemo(() => (mode === "editor" && selectedContainer ? computeContainerDepthOptionsPure({ container: selectedContainer, containers }) : null), [mode, selectedContainer, containers])` and pass `depthOptions` + `onChangeContainerDepth` into `<ContainerInspectorForm>`.
- [x] Update `frontend/src/components/map/drawer/ContainerInspectorForm.tsx`:
  - Accept `depthOptions?: ContainerDepthOptionsResult | null` and `onChangeContainerDepth?: (contId: string, nextDepth: 1 | 2 | 3 | 4) => void`.
  - In `mode === "editor"` (when `depthOptions` is present), render the **Container Layer Level** segmented `L1 | L2 | L3 | L4` button row with active tier label, `aria-pressed`, disabled-button tooltips (`title={opt.reason}`), safe no-op when clicking active level, and inline `.map-depth-hint` (`depthOptions.constraintHint`).
  - Keep `mode === "campaign"` strictly read-only (header badge only, no switcher).
- [x] Update `frontend/src/styles/13e-map-canvas-controls.css`:
  - Add `.map-depth-segmented`, `.map-depth-btn`, `.map-depth-btn.is-active`, and `.map-depth-hint` using tokens from `00-tokens.css` (zero `!important`).
- [x] Update `frontend/src/components/workspaceGm/WorkspaceGmChangeRow.tsx`:
  - Pass `step={change.field_path === "container.depth" ? 1 : "any"}` on the numeric editor input so integer level steps work cleanly.
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts`:
  - Update `spatial-hierarchy-portals` (`howItChanges`) to note that container layer levels (`L1–L4`) can be adjusted in the World Map Editor outside campaigns within parent/child hierarchy and Level 1 lore bounds.

---

## Stage 3: Automated Tests
- [x] Backend pytest (`backend/tests/test_workspace_gm_container_depth.py`):
  - Workspace GM `container.depth`: single-container promotion/demotion (`L1 ↔ L2 ↔ L3 ↔ L4`), duplicate `container.depth` patch rejection, child floor `N+1` rejection, parent ceiling `parent.depth - 1` rejection, multi-container batch (`parent L2→L3` + `child L1→L2`), `container.lore_nodes` `remove_item` + `L1→L2` batch, partial lore removal (`1 of 2`) rejection at staging time, `L2→L1` + `container.lore_nodes` `add_item` batch, unchecking `L2→L1` while leaving `container.description` or `container.lore_nodes` checked rejected on apply, lore guard blocking `L1→L2` with remaining lore, default icon sync vs custom icon preservation, float/boolean/out-of-range inline edit rejection, inline no-op edit (`1→1`), `compute_world_snapshot_hash` conflict when parent or icon changes while pending, and `PUT /api/worlds/{world_id}` CoW round-trip persistence after changing container depth.
- [x] Frontend Vitest (`frontend/src/components/map/__tests__/containerDepthEditor.test.tsx`):
  - Pure unit tests for `computeContainerDepthOptionsPure` & `computeChangeContainerDepthSnapshot` (root `1..4`, nested parent ceiling, leaf/L0-only `N=0` → `L1`, child container `N+1` floor, pluralized multi-child blocking message, `minLevel === maxLevel` locked state, L1 lore guard blocking L2–L4, default vs custom icon sync, active-depth no-op).
  - SSR render tests for `ContainerInspectorForm` in `mode="editor"` (buttons enabled/disabled states, tooltips, hint) vs `mode="campaign"` (no switcher rendered), plus `useTopologyMutations` Undo/Redo and spatial consistency integration.

---

## Stage 4: Verification, Architecture Docs & Planned Wiki Updates (Deferred to Merge)
- [x] Run backend checks:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
- [x] Run frontend checks:
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] Run code-size budgets and architecture doc check:
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] **Planned `../cybercantina-wiki` updates (apply at merge time, not inside worktree):**
  - `Authoring-Worlds-Characters-and-Personas.md`: document changing container layer levels (`L1–L4`) in the World Map Editor and via Workspace Neuromancer, covering parent/child bounds, Level 1 lore restrictions, and default icon behavior.
  - `Live-Inspector-Map-and-Timeline.md`: note that container layer levels remain locked during active campaigns and are editable in the World Inspector outside campaigns.
