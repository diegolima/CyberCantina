---
feature: branch-graph-subtree-delete
target_version: 0.96.0
document_type: review
status: completed
last_updated: 2026-12-08
---

# Pre-Implementation Architectural Review
## Branch Graph Subtree Deletion & Alternate-Branch Pruning

---

## Traps, Edge Cases & Planned Mitigations

### 1. SQLite `ON DELETE CASCADE` Bypassing Non-FK Cleanup
- **Trap:** `turn_nodes.parent_turn_id` (`backend/app/db/schema.sql:406`) is declared with `REFERENCES turn_nodes(id) ON DELETE CASCADE`. If subtree deletion runs `DELETE FROM turn_nodes WHERE id = ?` on only the root turn ID, SQLite cascades away all descendant `turn_nodes` rows—leaving behind orphaned `vector_entries` (`anchor_turn_id` has no FK, plus `location_id`/`container_id` entries bound to improvised `location_nodes`/`location_containers`), stale `superseded_at_turn_id` / `superseded_at_turn_ids_json` markers, `campaign_character_memories.memory_shards_json` shards anchored to deleted descendants, improvised `lore_nodes` (`created_at_turn_id`), `location_edges` / `location_nodes` / `location_containers`, dangling `campaign_characters.joined_at_turn_id` values on surviving multi-branch characters, and orphan `campaign_characters`.
- **Mitigation:** Resolve the complete recursive subtree (`WITH RECURSIVE` CTE over `turn_nodes(parent_turn_id)`) + eligible anchored unfollowed swipes **upfront** before executing any `DELETE`, delete `vector_entries` bound to improvised `location_nodes` / `location_containers` (`created_at_turn_id IN deleted_ids`, matching `_delete_campaign_rows` in `backend/app/db/repos/base.py:460-477`), clear `campaign_characters.joined_at_turn_id = NULL` when `joined_at_turn_id IN deleted_ids`, and pass the full `deleted_ids` list into `_prune_deleted_turn_memories_and_spatial_conn`.

### 2. SQLite Variable Limit (`SQLITE_MAX_VARIABLE_NUMBER`) & Deterministic Chunked Deletion Order
- **Trap:** `_prune_deleted_turn_memories_and_spatial_conn` (`backend/app/db/repos/turns/episodes_and_rollback.py:255-350`) currently builds raw `IN ({placeholders})` clauses in a single statement, assuming only a handful of sibling swipes are deleted at once. Deleting a deep subtree of hundreds of turns in one query can exceed SQLite's parameter limit (999 / 32,766 depending on build).
- **Mitigation:** Chunk every `IN (...)` batch in `_prune_deleted_turn_memories_and_spatial_conn` and in the new `campaign_chapters` / preview queries using `_chunked()` from `backend/app/db/repos/base.py` (while checking `campaign_character_memories` JSON in Python against `deleted_set = set(deleted_ids)`). Execute inside `BEGIN IMMEDIATE` in this exact 4-phase order:
  1. Non-FK cleanup over chunked `deleted_ids`: delete `vector_entries` by `anchor_turn_id`, `location_id` (of deleted `location_nodes`), and `container_id` (of deleted `location_containers`); prune `superseded_at_turn_id` / `superseded_at_turn_ids_json`; prune `campaign_character_memories.memory_shards_json`; delete `lore_nodes` (`created_at_turn_id`) and `campaign_lore_tombstones`.
  2. Chunked `DELETE FROM turn_nodes WHERE id IN (...)` (with `PRAGMA foreign_keys = ON`, cascading `world_state_snapshots`, `character_states`, `persona_turn_states`, `episodic_chunks`, and `gm_chat_messages`; already-cascaded rows in later chunks are 0-row no-ops).
  3. Chunked spatial supersession reset (`UPDATE location_edges/location_nodes SET superseded_at_turn_id = NULL`) followed by FK-ordered `DELETE FROM location_edges` -> `location_nodes` -> `location_containers`.
  4. Chunked `UPDATE campaign_characters SET joined_at_turn_id = NULL WHERE campaign_id = ? AND joined_at_turn_id IN (...)` followed by orphan `campaign_characters` deletion.

### 3. Hidden Cross-Branch `campaign_chapters` Destruction
- **Trap:** `campaign_chapters` (`backend/app/db/schema.sql:664-668`) declares `start_turn_id` and `end_turn_id` with `REFERENCES turn_nodes(id) ON DELETE CASCADE`, whereas `ChaptersMixin` (`backend/app/db/repos/chapters.py:45-74`) only projects chapters on the currently active branch in the **Chapters** tab. Deleting an interior node or pruning an alternate branch could silently wipe user-edited chapters (`novel_prose`, `user_edited = 1`) living on another timeline that the user cannot see.
- **Mitigation:** Check `campaign_chapters` across the **entire** `deleted_ids` set (`start_turn_id IN (...) OR end_turn_id IN (...)`) in both preview and delete execution. Because every chapter is a contiguous span on a single branch and any subtree intersecting that span necessarily includes its `end_turn_id` (and possibly `start_turn_id`), checking `start_turn_id` and `end_turn_id` against `deleted_ids` catches every intersecting chapter across all timelines. Hard-block with `409 ChapterBoundaryConflictError` on delete and list every blocking chapter (`title`, `start_turn_depth`, `end_turn_depth`, `is_on_active_timeline`) in `TurnDeletePreviewResponse.blocking_chapters`.

### 4. Anchored Unfollowed Swipe Edge Cases (Ghost Tips vs. Surviving Siblings vs. Expanded Swipe Selection)
- **Trap:** `branchGraphLayout.ts:464-531` hides childless unbookmarked inactive siblings that share `(parent_turn_id, user_message)` with a primary turn or newer swipe anchor.
  - If subtree deletion leaves those hidden swipes behind when deleting their anchor, they suddenly resurface as new visible tips after deletion.
  - Conversely, if the user deleted an alternate branch while a *different* primary sibling (e.g., on the active branch) still shares `(parent_turn_id, user_message)`, sweeping all matching childless swipes would unexpectedly wipe swipes still anchored to the surviving primary node.
  - Finally, if the user explicitly toggled **Show swipes** and clicked an expanded swipe node (`kind === "swipe"`), sweeping its sibling anchor would destroy the main timeline!
- **Mitigation:**
  - When `include_anchored_swipes=True` (default for non-swipe nodes), collect childless unbookmarked siblings matching `(effective_root.parent_turn_id, effective_root.user_message)` **only if** no sibling outside the current `deleted_set` qualifies as a surviving primary sibling (`in active_branch_set`, has non-deleted children, or `is_bookmarked == 1`).
  - When the user triggers deletion on an expanded swipe node (`selectedNode.isExpandedSwipe === true`), pass `include_anchored_swipes=False` so only that swipe (and any descendants) is deleted.
  - In `can_prune_whole_branch` / fork-root calculation, mirror `branchGraphLayout.ts`'s exact primary-vs-swipe grouping when counting visible children per parent so hidden swipes do not falsely stop fork-root upward traversal.

### 5. Foreign-Key Delete Order & Improvised Spatial Graph Sync (`campaignWorld`)
- **Trap:** `world_state_snapshots.active_location_id` and `character_states.current_location_id` have `REFERENCES location_nodes(id)` without `ON DELETE CASCADE` (`backend/app/db/schema.sql:430,473`). Deleting `location_nodes` before deleting `turn_nodes` fails with `FOREIGN KEY constraint failed`. Additionally, deleting turns that created improvised locations/edges updates the world graph on the backend, so leaving stale `campaignWorld` state in React would show phantom rooms on the Campaign Map.
- **Mitigation:** Preserve `_prune_deleted_turn_memories_and_spatial_conn`'s strict order (`turn_nodes` deleted before `location_edges`, `location_nodes`, `location_containers`), and in `useCampaignTurnActions.ts` reload `api.getWorld(updated.campaign.world_id)` after `api.deleteTurnSubtree` (matching `handleDeleteLastTurn` at `useCampaignTurnActions.ts:921-925`).

### 6. Nested Modal `Escape` Handling, Backdrop Blur, Preview Races & Keyboard Focus Guards
- **Trap:** `StoryModal` (`zIndex: 75`) registers `useModalDialog` (`frontend/src/hooks/useModalDialog.ts`), and `BranchGraphDeleteModal` mounts inside/over it. Meanwhile, `.modal-backdrop` (`frontend/src/styles/07a-modals-forms-and-auth.css:4-13`) sets `backdrop-filter: blur(4px)`, which blurs the SVG graph behind the confirmation modal. Rapidly toggling *"Delete from here"* vs. *"Prune entire alternate branch"* can also race async preview requests, and unguarded `Delete`/`Backspace` shortcuts can fire inside inputs or while submitting.
- **Mitigation:**
  - Mount `BranchGraphDeleteModal` at `zIndex: 80` using `useModalDialog({ isOpen, onClose, disableEscape: isDeleting, dialogRef })`, pass `disableEscape={isDeleteModalOpen}` to `StoryModal`'s `useModalDialog`, and apply a dedicated `.branch-graph-delete-backdrop` modifier with `backdrop-filter: none` and `background: rgba(2, 6, 23, 0.38)` so the `--accent-rose` highlight stays sharp.
  - Guard async `previewTurnSubtreeDelete` fetches with an `AbortController` and monotonic request nonce so stale scope responses never overwrite newer ones; on `deleteTurnSubtree` failure, keep the modal open and render the error inline.
  - Guard the `Delete`/`Backspace` listener in `useBranchGraphViewport.ts` to ignore `defaultPrevented`, modifier keys (`metaKey`/`ctrlKey`/`altKey`/`shiftKey`), `isMutatingLocked`, `isSwitching`, open delete modal, and events originating inside `input`, `textarea`, `select`, `[contenteditable]`, or unrelated dialogs (matching the global canvas shortcut rule in `AGENTS.md`).

### 7. Partially-Deleted Collapsed Episode Edges, SVG Node Rendering & Selection Jump
- **Trap:**
  1. When *"Prune entire alternate branch back to fork"* walks upward through turns inside a collapsed Episode card, the individual deleted turn nodes are not mounted on `BranchGraphSvgStage`. Crucially, if that collapsed episode contains both a surviving branch and a pruned branch, highlighting outgoing edges based on `fromId` would falsely paint surviving branches red.
  2. `BranchGraphEpisodeNode` (`BranchGraphEpisodeNodes.tsx:98-106`) hardcodes its `fill` inline without a `fillColor` prop, `BranchGraphTurnNode` (`BranchGraphTurnNodes.tsx:30-69`) has an early `return` for `kind === "waypoint"`, and `BranchGraphSvgStage` only defines default/active/selected arrow markers.
  3. In `useBranchGraphViewport.ts:172-177`, `effectiveSelectedId` falls back to `activeLeafId` whenever `selectedNodeId` is missing from `model.nodeById`. Setting `selectedNodeId` to `surviving_parent_turn_id` after deleting a branch off a collapsed episode would silently jump selection away from the fork back to `activeLeafId`!
- **Mitigation:**
  - In `buildDeleteHighlightSets`, highlight collapsed Episode cards whose `episodeGroup.turnIds` intersect `deletedTurnIds`, and highlight an edge `e` **strictly when `highlightedNodeIds.has(e.toId)`** (never via `e.fromId`), using `<marker id="branch-arrow-delete">` in `BranchGraphSvgStage.tsx`.
  - Pass explicit `isDeleteHighlighted` props to both `BranchGraphTurnNode` (handling both the `waypoint` early return and standard/swipe cards + `data-delete-highlighted`) and `BranchGraphEpisodeNode` (overriding inline `fill`, stacked backing rect, and header accent + `data-delete-highlighted`).
  - In `resolvePostDeleteSelectionId` (`useBranchGraphViewport.ts`), after `deleteTurnSubtree` succeeds, map `preview.surviving_parent_turn_id` through `findContainingEpisodeId` when it is absent from `model.nodeById` (inside a collapsed episode) so selection stays anchored at the surviving parent/episode.

### 8. Code-Size Budgets, Facade Seams, `mechanics:export` & Node-Only Vitest Testability
- **Trap:**
  - Existing files are near or above the 800-LOC CI budget and tightly ratcheted in `scripts/code_budget_baseline.json`: `crud_and_state.py` (1,233 / 1,252), `branchGraphLayout.ts` (1,313 / 1,313 — **0 headroom**), `useCampaignTurnActions.ts` (1,040 / 1,076 — **only 36 LOC headroom**), and `14a-branch-graph-and-bookmarks.css` (939 / 1,200).
  - `CampaignModalsHost.tsx` already receives `turnActions` (`App.tsx` needs zero edits).
  - `turn_delete_routes.py` must attach to the shared `router` and `_resolve_facade_attr` in `schemas_and_gate.py` (matching `persona_routes.py`) so monkeypatching `app.routers.campaigns.get_repo` in tests works.
  - `mechanics:check` verifies `backend/app/reference/game_mechanics_catalog.json` against `mechanicsCatalog.ts`; editing `mechanicsCatalog.ts` alone fails CI unless `mechanics:export` is run.
  - Frontend Vitest runs in Node without `jsdom` (`renderToStaticMarkup`), so making `onDeleteTurnSubtree` required on `StoryModalProps` or fetching inside `BranchGraphDeleteModal` would break existing tests or leave modal states untestable.
- **Mitigation:**
  - Put new logic in focused new modules (`backend/app/schemas/turn/delete_preview.py`, `backend/app/db/repos/turns/subtree_delete.py`, `backend/app/routers/campaign_routes/turn_delete_routes.py`, `frontend/src/components/story/branchGraph/branchGraphDeleteHelpers.ts`, `frontend/src/components/story/branchGraph/BranchGraphDeleteModal.tsx`), keeping `useCampaignTurnActions.ts` additions <= ~15 LOC (staying below 1,076 LOC) and `branchGraphLayout.ts` untouched.
  - Wire `onDeleteTurnSubtree?` as an **optional** prop from `CampaignModalsHost.tsx` -> `StoryModal.tsx` -> `BranchGraphCanvas.tsx`, and keep `BranchGraphDeleteModal` a controlled presentational component (receiving `preview`, `isLoadingPreview`, `previewError`, `deleteError`, `scope`, `isDeleting`) so SSR Vitest can test every state cleanly.
  - Run `npm --prefix frontend run mechanics:export` after editing `mechanicsCatalog.ts`, and verify `tach check`, `npm run arch:check`, `scripts/check_code_budgets.py --check`, and `scripts/generate_arch_docs.py --check`.
