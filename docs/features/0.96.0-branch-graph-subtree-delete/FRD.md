---
feature: branch-graph-subtree-delete
target_version: 0.96.0
document_type: frd
status: completed
last_updated: 2026-12-08
---

# Feature Requirements Document (FRD)
## Branch Graph Subtree Deletion & Alternate-Branch Pruning

**Status:** Completed (`0.96.0`)

---

## 1. Problem Statement & Motivation

Today, [BranchGraphCanvas.tsx](file:///home/diegolima/Git/cybercantina/frontend/src/components/story/BranchGraphCanvas.tsx) is strictly navigation-only (`Zoom to moment`, `Switch to this timeline`, `Branch from here`), while turn deletion in the backend (`delete_last_turn` in `backend/app/db/repos/turns/episodes_and_rollback.py`) is restricted to the active leaf turn (and its childless same-prompt sibling swipes).

As a result, cleaning up an unwanted multi-turn alternate timeline or rolling back several turns requires tediously checking out each leaf tip, deleting turns one by one in Chat, and repeating for every fork. At the same time, introducing raw multi-select or an unguarded subtree delete carries severe risks in CyberCantina because turn deletion is an **irreversible hard delete** with cross-branch `ON DELETE CASCADE` links (`campaign_chapters`, `episodic_chunks`, `gm_chat_messages`) and non-FK turn-anchored state (`vector_entries`, `campaign_character_memories.memory_shards_json`, `lore_nodes`, improvised `location_*`).

This feature adds safe, visually transparent, single-node **Subtree Deletion** directly inside the **Story -> Timelines** Branch Graph—backed by a live blast-radius preview, `--accent-rose` SVG subtree highlighting, strict cross-branch chapter protection, and an optional *"Prune entire alternate branch back to fork"* shortcut inside the confirmation modal.

---

## 2. Goals & Non-Goals

### Goals
- **G1:** Enable deleting any non-root turn node (`depth_index > 0`) directly from the Branch Graph—including active-timeline nodes (rolling `active_leaf_turn_id` back to the surviving parent), alternate-branch nodes, map-move waypoints, and expanded unfollowed swipe nodes.
- **G2:** Provide an in-modal scope switch on alternate-branch nodes strictly downstream of a fork so users can choose between **Delete from Turn #N onward** (default) and **Prune entire alternate branch back to fork**.
- **G3:** Compute a complete backend blast-radius preview before deletion, highlighting every affected node, collapsed episode, and edge in `--accent-rose` on the Branch Graph behind the confirmation modal.
- **G4:** Protect all closed `campaign_chapters` across **both** active and alternate timelines via a hard block (`409 ChapterBoundaryConflictError`), while permitting deletion of bookmarked turns with a prominent warning callout listing each affected bookmark and note preview.
- **G5:** Guarantee complete, chunked database cleanup across `turn_nodes` and all non-FK turn-anchored artifacts (`vector_entries`, memory shards, improvised lore/tombstones, improvised spatial graph, orphan `campaign_characters`), while syncing both `bundle` and `campaignWorld` in the UI without leaving the Story -> Timelines view.
- **G6:** Keep in-app `Game Mechanics` (`mechanicsCatalog.ts`) and planned sibling wiki docs synchronized.

### Non-Goals
- **NG1:** No bulk multi-select tip or multi-node prune mode in this feature.
- **NG2:** No changes to Chat's inline leaf-only `Delete` button (`DELETE /api/campaigns/{id}/turns/last`), which remains a fast single-turn rewind.
- **NG3:** No deletion of `Turn #0` (Opening Scene) and no direct delete button on collapsed Episode summary pseudo-nodes (users expand an episode to choose an exact cut point; however, *"Prune entire alternate branch back to fork"* may walk through collapsed episodes when pruning an alternate branch back to its fork).
- **NG4:** No soft-delete, undo stack, or trash bin for deleted turns.
- **NG5:** No opt-in chapter cascade deletion; users must delete or reopen blocking chapters in the **Chapters** tab first.

---

## 3. Settled Design Decisions

1. **Branch Graph Only (No Multi-Select):** Subtree deletion lives exclusively in **Story -> Timelines** (`BranchGraphCanvas` / `BranchGraphDetailBar`); bulk tip multi-select is out of scope.
2. **Any Non-Root Turn Eligible:** Any turn with `depth_index > 0`—whether on the active timeline or an alternate branch—can be deleted. Deleting an active-timeline node rolls `active_leaf_turn_id` back to `effective_root.parent_turn_id`.
3. **Single `Delete…` Trigger + In-Modal Alternate-Branch Scope Switch:** `BranchGraphDetailBar` shows one red `Delete…` button (plus guarded `Delete`/`Backspace` shortcut). When the selected node sits past a fork on an alternate branch, `BranchGraphDeleteModal` defaults to *"Delete from Turn #N onward"* and offers a toggle to *"Prune entire alternate branch back to fork"*.
4. **Hard Block on Closed Chapters (`409`):** If any turn in the deleted set belongs to a closed `campaign_chapters` row (`start_turn_id` or `end_turn_id`—sufficient because chapters are contiguous branch spans and any subtree intersecting a chapter necessarily hits `end_turn_id` or `start_turn_id`), deletion is unconditionally blocked across both active and alternate timelines. The modal lists every blocking chapter title and timeline and disables Confirm.
5. **Anchored Unfollowed Swipe Sweep (with Single-Swipe Escape Hatch):**
   - For standard/waypoint nodes (`include_anchored_swipes=True`, default): hidden childless unbookmarked sibling swipes sharing `(parent_turn_id, user_message)` with `effective_root` are swept into the deletion **only when** no surviving primary sibling with that same `(parent_turn_id, user_message)` remains outside the deleted set—preventing abandoned swipes from popping out as ghost tips.
   - When the user clicks an explicitly expanded swipe node (`include_anchored_swipes=False`): delete strictly that swipe (and any descendants), leaving its anchor and other sibling swipes untouched.
6. **No Direct Delete on Collapsed Episode Cards:** Collapsed Episode pseudo-nodes omit the `Delete…` button and ignore `Delete`/`Backspace` so users never accidentally wipe an entire summarized span without inspecting the exact cut turn.
7. **Nested Modal + Live `--accent-rose` Graph Highlight + Standard Confirm Button:** `BranchGraphDeleteModal` opens stacked over `StoryModal`, highlights affected nodes/episodes/edges in `--accent-rose` behind a lighter translucent backdrop, displays the backend blast-radius breakdown, and uses a standard red `Delete N turn(s)` confirm button (no extra checkbox gate).
8. **Bookmarked Turns Allowed with Prominent Warning:** Subtree deletion is allowed when bookmarked turns exist inside the subtree, surfaced via a prominent purple/amber warning callout listing each affected `Turn #` and `user_note` preview.
9. **Dual Triggers (`Delete…` Button + Keyboard Shortcut):** Both the detail bar `Delete…` button and `Delete`/`Backspace` (when a deletable node is selected and focus is not inside an input/textarea/select/contenteditable or open modal) open the confirmation modal; never instant-delete.

---

## 4. Functional Requirements

### FR-1: Backend Subtree Resolution, Fork-Root Calculation & Swipe-Sweep Semantics
- **Root Validation:** Target `turn_id` must belong to `campaign_id` (owned by `current_user.id`) and have `depth_index > 0` and `parent_turn_id IS NOT NULL`. Reject `Turn #0` with `400 ValueError`.
- **Visible Non-Swipe Fork-Root Calculation (`prune_branch_root`):**
  - Mirror `branchGraphLayout.ts`'s primary-vs-swipe grouping on `turn_nodes` for the campaign:
    - A child turn is *primary* if it lies on the active branch (`active_branch_turns`), has children of its own, or is bookmarked (`is_bookmarked == 1 and depth_index > 0 and actor_id != '__arrival__'`).
    - Childless unbookmarked inactive siblings sharing `(parent_turn_id, user_message)` collapse to a single visible anchor (their last/latest sibling), with older siblings treated as unfollowed swipes.
  - If `target` is **not** on the active branch and is **not** an unfollowed swipe (`include_anchored_swipes=True` and `target` is visible), compute `prune_branch_root`:
    - Start at `curr = target`.
    - Walk upward to `parent = turn_by_id[curr.parent_turn_id]` while `parent` exists, `parent.depth_index > 0`, `parent.id not in active_branch_set`, and `len(visible_children_by_parent[parent.id]) == 1`.
    - Set `can_prune_whole_branch = (curr.id != target.id)` with `prune_branch_root_turn_id = curr.id` and `prune_branch_root_depth = curr.depth_index`.
  - When `scope == "branch"` and `can_prune_whole_branch` is `True`, `effective_root` becomes `prune_branch_root`; otherwise (`can_prune_whole_branch` is `False`, e.g., active-timeline node, expanded swipe, or node already at its fork root), the backend falls back to `effective_root = target` and echoes `scope = "subtree"` in the response so a crafted `scope="branch"` request can never walk up the active timeline.
- **Recursive Subtree Resolution (`WITH RECURSIVE` CTE):**
  - Collect all descendant turn IDs reachable from `effective_root.id` via `parent_turn_id` within `campaign_id` (always including `effective_root.id` itself).
- **Anchored Unfollowed Swipe Sweep:**
  - When `include_anchored_swipes=True`: inspect siblings of `effective_root` under `effective_root.parent_turn_id` with identical `user_message`. If **no** sibling outside the current `deleted_set` qualifies as a surviving primary sibling (`in active_branch_set`, has children outside `deleted_set`, or `is_bookmarked == 1`), include all childless, unbookmarked siblings matching `(effective_root.parent_turn_id, effective_root.user_message)` into `deleted_ids`.
  - Deduplicate `deleted_ids` deterministically while preserving root-first / depth order.

### FR-2: Backend Preview & Subtree Delete Endpoints + Data Integrity
- **Pydantic Schemas (`backend/app/schemas/turn/delete_preview.py`, re-exported via `app.schemas.turn`):**
  - `TurnDeleteScope = Literal["subtree", "branch"]`
  - `TurnDeleteBookmarkSummary`: `turn_id: str`, `depth_index: int`, `user_note: str`, `notable_event_summary: str`
  - `TurnDeleteBlockingChapter`: `chapter_id: str`, `title: str`, `start_turn_depth: int`, `end_turn_depth: int`, `end_turn_id: str`, `user_edited: bool`, `is_on_active_timeline: bool`
  - `TurnDeletePreviewResponse`:
    - `target_turn_id: str`
    - `effective_root_turn_id: str`
    - `effective_root_depth: int`
    - `surviving_parent_turn_id: str`
    - `surviving_parent_depth: int`
    - `scope: TurnDeleteScope`
    - `can_prune_whole_branch: bool`
    - `prune_branch_root_turn_id: str | None = None`
    - `prune_branch_root_depth: int | None = None`
    - `can_delete: bool`
    - `total_turn_count: int`
    - `visible_turn_count: int`
    - `hidden_swipe_count: int`
    - `active_branch_turn_count: int`
    - `alternate_branch_turn_count: int`
    - `affects_active_timeline: bool`
    - `rollback_target_turn_id: str | None = None`
    - `rollback_target_depth: int | None = None`
    - `removed_tip_count: int`
    - `removed_alternate_tip_count: int`
    - `deleted_turn_ids: list[str]`
    - `bookmarked_turns: list[TurnDeleteBookmarkSummary]`
    - `blocking_chapters: list[TurnDeleteBlockingChapter]`
    - `major_event_count: int`
    - `improvised_location_count: int`
    - `improvised_lore_count: int`
    - `gm_message_count: int`
    - `episodic_chunk_count: int`
  - `TurnSubtreeDeleteRequest`: `scope: TurnDeleteScope = "subtree"`, `include_anchored_swipes: bool = True`
- **REST Endpoints (`backend/app/routers/campaign_routes/turn_delete_routes.py`):**
  - `GET /api/campaigns/{campaign_id}/turns/{turn_id}/delete-preview` (query params `scope: TurnDeleteScope = "subtree"`, `include_anchored_swipes: bool = True`) -> `TurnDeletePreviewResponse` (read-only preview under `get_current_user` ownership check; returns `404` for unknown campaign/turn, `400` for root Turn `#0`).
  - `POST /api/campaigns/{campaign_id}/turns/{turn_id}/delete-subtree` (body `TurnSubtreeDeleteRequest`) -> `CampaignStateBundle` under `campaign_turn_gate.lock_for(campaign_id)`. Returns `409` on `ChapterBoundaryConflictError`, `404` on missing campaign/turn, `400` on invalid root.
  - Existing `DELETE /api/campaigns/{campaign_id}/turns/last` and `DELETE /api/campaigns/{campaign_id}/turns/{turn_id}` remain unchanged for Chat and legacy callers.
- **Chapter Boundary Check Across All Branches:**
  - Query `campaign_chapters` using chunked `_chunked(deleted_ids)` for any row where `campaign_id = ? AND (start_turn_id IN (...) OR end_turn_id IN (...))`.
  - Compute each blocking chapter's `is_on_active_timeline` (both `start_turn_id` and `end_turn_id` in `active_branch_set`), `start_turn_depth`, and `end_turn_depth` for preview display.
  - On delete execution, raise `ChapterBoundaryConflictError` if any blocking chapter exists.
- **Impact Metric Calculation (Preview):**
  - Count `major_event_count` as the deduplicated union (by `lore_node_id` / `turn_id`) of live (non-`deleted`) `post_turn_json.major_event` records across `deleted_ids` and `lore_nodes` where `campaign_id = campaign.id AND is_major_event = 1 AND created_at_turn_id IN deleted_ids`, `improvised_location_count` (`location_nodes` where `world_id = campaign.world_id AND created_at_turn_id IN deleted_ids`), `improvised_lore_count` (`lore_nodes` where `campaign_id = campaign.id AND created_at_turn_id IN deleted_ids`), `gm_message_count` (`gm_chat_messages` where `campaign_id = campaign.id AND anchor_turn_id IN deleted_ids`), and `episodic_chunk_count` (`episodic_chunks` where `campaign_id = campaign.id AND leaf_turn_id IN deleted_ids`).
  - Always populate `surviving_parent_turn_id = effective_root.parent_turn_id` and `surviving_parent_depth = parent.depth_index` (for both active and alternate deletions) so post-delete UI selection never has to reconstruct the parent client-side.
  - Compute `removed_tip_count` (visible non-swipe leaf tips inside `deleted_ids`) and `removed_alternate_tip_count` (those off the active branch).
  - If `active_leaf_turn_id in deleted_set`, set `affects_active_timeline = True`, `rollback_target_turn_id = effective_root.parent_turn_id`, and `rollback_target_depth = parent.depth_index`.
- **Atomic Chunked Deletion Execution (`delete_turn_subtree`):**
  - Inside a single SQLite transaction (`BEGIN IMMEDIATE`):
    1. Recompute `deleted_ids` and chapter conflict check under `campaign_turn_gate` lock so concurrent mutations cannot cause TOCTOU drift.
    2. If `campaign.active_leaf_turn_id in deleted_set`, update `campaigns.active_leaf_turn_id = effective_root.parent_turn_id`.
    3. Run `_prune_deleted_turn_memories_and_spatial_conn(...)` refactored to chunk all `IN (...)` batches via `_chunked()` so arbitrarily large subtrees never hit `SQLITE_MAX_VARIABLE_NUMBER`:
       - Delete non-FK `vector_entries` anchored to `deleted_ids`, **plus** `vector_entries` bound via `location_id` / `container_id` of improvised `location_nodes` / `location_containers` (`created_at_turn_id IN deleted_ids`, matching `_delete_campaign_rows` in `backend/app/db/repos/base.py:460-477`), and prune `superseded_at_turn_id` / `superseded_at_turn_ids_json`.
       - Prune `campaign_character_memories.memory_shards_json`, delete improvised `lore_nodes` and `campaign_lore_tombstones`, and delete `turn_nodes` (cascading snapshots, character states, episodic chunks, and GM Talk messages).
       - Reset `superseded_at_turn_id` on base `location_edges` / `location_nodes`, then delete improvised `location_edges` -> `location_nodes` -> `location_containers`.
       - Clear `campaign_characters.joined_at_turn_id = NULL` (chunked) when `joined_at_turn_id IN deleted_ids` for characters surviving on other branches, then prune orphan `campaign_characters` rows with no remaining `character_states`.
    4. Commit and return fresh `get_campaign_state_bundle(campaign_id, owner_id=owner_id)`.

### FR-3: Branch Graph UI, SVG Subtree Highlighting & Modal UX
- **Detail Bar Trigger (`BranchGraphOverlays.tsx`):**
  - Render a red `Delete…` button (`btn btn-danger`) in `BranchGraphDetailBar` whenever `selectedNode` exists, `selectedNode.kind !== "episode"`, and `selectedNode.depth > 0`.
  - Disable the button when `isMutatingLocked || isSwitching || isDeleting`.
  - Do **not** render a delete button on `kind === "episode"` or `depth === 0`.
- **Keyboard Shortcut (`useBranchGraphViewport.ts`):**
  - Listen for `Delete` / `Backspace` on `window` only while the Timelines view is active, `selectedNode` is eligible (`kind !== "episode"` and `depth > 0`), `!isMutatingLocked`, `!isSwitching`, and the delete confirmation modal is not already open.
  - Ignore events with `metaKey`/`ctrlKey`/`altKey`/`shiftKey`, `defaultPrevented`, or targets inside `input`, `textarea`, `select`, `[contenteditable]`, or nested `[role="dialog"]` outside the Branch Graph.
  - Opens the confirmation modal (never executes an unconfirmed delete).
- **Nested Confirmation Modal (`BranchGraphDeleteModal.tsx`):**
  - Stacked above `StoryModal` (`zIndex: 80`), using `useModalDialog` with `onClose` canceling when not deleting. `StoryModal` passes `disableEscape={isDeleteModalOpen}` to its own `useModalDialog` so `Escape` closes only `BranchGraphDeleteModal`.
  - Uses a lighter translucent backdrop (`background: rgba(2, 6, 23, 0.38)`) and explicitly overrides `.modal-backdrop`'s default `backdrop-filter: blur(4px)` with `backdrop-filter: none` so the `--accent-rose`-highlighted subtree on `BranchGraphSvgStage` remains crisp and clearly visible behind the modal.
  - **Stale Preview Cancellation & In-Modal Error Feedback:** Cancel/ignore stale in-flight preview fetches (using an `AbortController` + request nonce) when toggling scope (`"subtree"` <-> `"branch"`), changing targets, or closing the modal. If `POST .../delete-subtree` fails (e.g., `409` from a concurrent mutation), keep the modal open and display the error inline rather than silently closing.
  - **Scope Switch (Conditional):** When `preview.can_prune_whole_branch` is `True`, displays a clear two-option scope selector:
    - `Delete from Turn #N onward` *(default, `scope="subtree"`)*
    - `Prune entire alternate branch back to fork (from Turn #K)` *(`scope="branch"`)*
    - Switching options re-fetches `delete-preview` for the new scope and updates the SVG highlight + impact counters live.
  - **Impact Breakdown:**
    - Total turns removed (active-branch vs. alternate-branch + unfollowed hidden swipes) and timelines/tips removed.
    - Prominent active-timeline rollback callout (`Active timeline will roll back to Turn #P`) when `preview.affects_active_timeline` is `True`.
    - Prominent bookmark warning callout listing each affected bookmarked turn (`Turn #D` + truncated `user_note` or `notable_event_summary`) when `preview.bookmarked_turns.length > 0`.
    - Artifact summary pills/lines for Major Events, improvised locations, improvised lore, episodic summaries, and GM Talk messages when `> 0`.
  - **Chapter Conflict Blocker:** When `preview.blocking_chapters.length > 0`, displays a red alert box listing every blocking chapter (`Chapter title · Turns X–Y · Active Timeline / Alternate Branch`), instructs the user to delete or reopen those chapters in the **Chapters** tab first, and disables the confirm button (`can_delete === false`).
  - **Confirm Button:** Standard red `Delete N turn(s)` button (`btn btn-danger`), disabled while loading preview, submitting delete, or blocked by chapters.
- **SVG Subtree Highlighting (`BranchGraphSvgStage.tsx`, `BranchGraphTurnNodes.tsx`, `BranchGraphEpisodeNodes.tsx`):**
  - Pass `deleteHighlightSets` (derived from `preview.deleted_turn_ids` while the modal is open) to `BranchGraphSvgStage`.
  - Any visible turn/waypoint/swipe node with `deleteHighlightSets.nodeIds.has(node.id)` renders with `--accent-rose` border/glow (`#fb7185` / `rgba(244, 63, 94, 0.18)`).
  - Any collapsed Episode card whose `episodeGroup.turnIds` intersects `deletedTurnIds` (`deleteHighlightSets.episodeIds.has(node.id)`) renders with `--accent-rose` highlight styling.
  - **Edge Highlighting Invariant:** Highlight an edge `fromId -> toId` **if and only if** `toId` is a highlighted turn/swipe node or highlighted collapsed episode (`highlightedNodeIds.has(edge.toId)`), using `--accent-rose` stroke and `<marker id="branch-arrow-delete">`—never solely because `fromId` is a partially deleted collapsed episode, so surviving outgoing branches are not falsely painted red.
- **Post-Delete State Sync:**
  - `useCampaignTurnActions.ts` exposes `handleDeleteTurnSubtree(turnId, options)` which calls `api.deleteTurnSubtree`, updates `setBundle(updated)`, and refreshes `api.getWorld(updated.campaign.world_id)` (`setCampaignWorld`) so improvised locations/lore deleted with the subtree disappear from the Campaign Map and World Inspector.
  - `BranchGraphCanvas` / `useBranchGraphViewport` stays mounted inside `StoryModal -> Timelines`, closes the delete modal, and re-anchors `selectedNodeId` to `preview.surviving_parent_turn_id` if visible in the rebuilt graph, or otherwise resolves its enclosing collapsed episode via `findContainingEpisodeId(...)` so selection remains at the surviving fork rather than jumping back to `activeLeafId`.

### FR-4: In-App Mechanics & Wiki Sync
- Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`timelines-branching` and `timelines-graph-bookmarks`) to document Branch Graph subtree deletion, alternate-branch pruning, chapter boundary protection, and bookmark warnings, and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.
- Record planned sibling `../cybercantina-wiki` edits (`Live-Inspector-Map-and-Timeline.md` and `Playing-Directing-and-Mechanics.md`) in `PLAN.md` for application at merge time.
