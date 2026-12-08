---
feature: branch-graph-subtree-delete
target_version: TBD
document_type: plan
status: draft
last_updated: 2026-12-08
---

# Implementation Plan — Branch Graph Subtree Deletion & Alternate-Branch Pruning

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/branch-graph-subtree-delete` (`feat/branch-graph-subtree-delete`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Complete pre-implementation adversarial audit and update `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Schemas, Repository Subtree Engine & REST Endpoints
*(Keep all `.py` files `<= 800 LOC`, every function `<= 150 LOC`, compliant with `tach check`, and preserve `app.routers.campaigns` / `app.db.repos.turns` facade re-exports.)*

- [x] Create `backend/app/schemas/turn/delete_preview.py` and re-export in `backend/app/schemas/turn/__init__.py`:
  - `TurnDeleteScope = Literal["subtree", "branch"]`
  - `TurnDeleteBookmarkSummary` (`turn_id`, `depth_index`, `user_note`, `notable_event_summary`)
  - `TurnDeleteBlockingChapter` (`chapter_id`, `title`, `start_turn_depth`, `end_turn_depth`, `end_turn_id`, `user_edited`, `is_on_active_timeline`)
  - `TurnDeletePreviewResponse` (effective root, `surviving_parent_turn_id`, `surviving_parent_depth`, echoed `scope` falling back to `"subtree"` when `can_prune_whole_branch` is `False`, `can_prune_whole_branch`, `prune_branch_root_turn_id`, `prune_branch_root_depth`, `can_delete`, turn/swipe/tip counts, `affects_active_timeline`, `rollback_target_turn_id`, `rollback_target_depth`, `deleted_turn_ids`, `bookmarked_turns`, `blocking_chapters`, and artifact counts for Major Events [deduplicated union of non-`deleted` `post_turn_json.major_event` + `lore_nodes` with `is_major_event = 1`], improvised locations, improvised lore, GM Talk messages, and episodic chunks)
  - `TurnSubtreeDeleteRequest` (`scope: TurnDeleteScope = "subtree"`, `include_anchored_swipes: bool = True`)
- [x] Refactor chunked cleanup in `backend/app/db/repos/turns/episodes_and_rollback.py`:
  - Update `_prune_deleted_turn_memories_and_spatial_conn` to execute in the 4-phase order using `_chunked()` from `backend/app/db/repos/base.py` on every `IN (...)` batch:
    1. Non-FK cleanup: delete `vector_entries` by `anchor_turn_id`, `location_id` (of deleted `location_nodes`), and `container_id` (of deleted `location_containers`); prune `superseded_at_turn_id` / `superseded_at_turn_ids_json`; prune `campaign_character_memories.memory_shards_json`; delete `lore_nodes` (`created_at_turn_id`) and `campaign_lore_tombstones`.
    2. Chunked `DELETE FROM turn_nodes WHERE id IN (...)` (with `PRAGMA foreign_keys = ON`, cascading snapshots, character states, episodic chunks, and GM Talk messages).
    3. Chunked spatial supersession reset (`UPDATE location_edges/location_nodes SET superseded_at_turn_id = NULL`) and FK-ordered `DELETE FROM location_edges` -> `location_nodes` -> `location_containers`.
    4. Chunked `UPDATE campaign_characters SET joined_at_turn_id = NULL WHERE campaign_id = ? AND joined_at_turn_id IN (...)` before deleting orphan `campaign_characters`.
- [x] Create `backend/app/db/repos/turns/subtree_delete.py` (`TurnsSubtreeDeleteMixin`) and mix into `TurnsBranchesMixin` in `backend/app/db/repos/turns/__init__.py` (plus `backend/app/db/repos/__init__.py` & `backend/app/db/repository.py`):
  - Implement shared subtree resolution helpers:
    - Validate `campaign_id`, ownership (`owner_id`), `turn_id` membership, and `depth_index > 0` (`ValueError` on `Turn #0`).
    - Compute primary vs. unfollowed swipe grouping matching `branchGraphLayout.ts` to find `prune_branch_root` for alternate-branch nodes past a fork (`can_prune_whole_branch`); fall back to `effective_root = target` and echo `scope = "subtree"` whenever `scope == "branch"` is requested on a node with `can_prune_whole_branch == False`.
    - Resolve recursive descendant IDs from `effective_root` via `WITH RECURSIVE` CTE over `turn_nodes(parent_turn_id)`.
    - Sweep childless unbookmarked sibling swipes matching `(effective_root.parent_turn_id, effective_root.user_message)` when `include_anchored_swipes=True` and no surviving primary sibling exists outside `deleted_set`.
    - Inspect `campaign_chapters` across all chunked `deleted_ids` (`start_turn_id IN (...) OR end_turn_id IN (...)`) on both active and alternate timelines (including `end_turn_id` and `user_edited`).
    - Compute `major_event_count` as the deduplicated union (by `lore_node_id` / `turn_id`) of live (non-`deleted`) `post_turn_json.major_event` records and `lore_nodes` (`campaign_id = ? AND is_major_event = 1 AND created_at_turn_id IN ...`).
  - Implement `preview_turn_subtree_delete(campaign_id, turn_id, *, scope="subtree", include_anchored_swipes=True, owner_id=None) -> TurnDeletePreviewResponse`.
  - Implement `delete_turn_subtree(campaign_id, turn_id, *, scope="subtree", include_anchored_swipes=True, owner_id=None) -> CampaignStateBundle`:
    - Re-resolve `deleted_ids` inside `BEGIN IMMEDIATE`, enforce `ChapterBoundaryConflictError` (`409`) if any chapter intersects `deleted_ids`, roll back `campaigns.active_leaf_turn_id` to `effective_root.parent_turn_id` when `active_leaf_turn_id in deleted_set`, call `_prune_deleted_turn_memories_and_spatial_conn`, commit, and return `get_campaign_state_bundle(...)`.
- [x] Create `backend/app/routers/campaign_routes/turn_delete_routes.py`, import it in `backend/app/routers/campaign_routes/__init__.py`, and re-export in `backend/app/routers/campaigns.py`:
  - Import the shared `router`, `campaign_turn_gate`, and `_resolve_facade_attr` from `app.routers.campaign_routes.schemas_and_gate` (matching `persona_routes.py`), resolving `get_repo` via `_resolve_facade_attr("get_repo", get_repo)()`.
  - `GET /api/campaigns/{campaign_id}/turns/{turn_id}/delete-preview` -> `TurnDeletePreviewResponse` (mapping domain `KeyError` -> `404`, `ValueError` -> `400`).
  - `POST /api/campaigns/{campaign_id}/turns/{turn_id}/delete-subtree` -> `CampaignStateBundle` under `campaign_turn_gate.lock_for(campaign_id)` (mapping domain `KeyError` -> `404`, `ChapterBoundaryConflictError` -> `409`, `ValueError` -> `400`).

---

## Stage 2: Frontend Types, API Client & Campaign Action Wiring
*(Keep all `.ts`/`.tsx` files `<= 800 LOC` and compliant with `npm run arch:check` and clean-room `tsc`.)*

- [x] Add `frontend/src/types/turnDelete.ts` and re-export in `frontend/src/types/index.ts` (avoiding `turn.ts` 800-LOC cap):
  - Add `TurnDeleteScope`, `TurnDeleteBookmarkSummary`, `TurnDeleteBlockingChapter` (including `end_turn_id`, `user_edited`), `TurnDeletePreviewResponse` (including `surviving_parent_turn_id`, `surviving_parent_depth`), and `TurnSubtreeDeleteOptions`.
- [x] Update `frontend/src/api/campaigns.ts`:
  - Add `previewTurnSubtreeDelete(campaignId, turnId, options)` calling `GET /api/campaigns/${campaignId}/turns/${turnId}/delete-preview` (supporting optional `AbortSignal`).
  - Add `deleteTurnSubtree(campaignId, turnId, options)` calling `POST /api/campaigns/${campaignId}/turns/${turnId}/delete-subtree`.
- [x] Update `frontend/src/hooks/useCampaignTurnActions.ts` (note: `1040 / 1076` LOC ratcheted budget — keep `handleDeleteTurnSubtree` compact at <= ~15 LOC):
  - Add `handleDeleteTurnSubtree(turnId, options)` that calls `api.deleteTurnSubtree`, clears `pendingLocationOverrideId`, updates `setBundle(updated)`, and refreshes `api.getWorld(updated.campaign.world_id)` (`setCampaignWorld`) so pruned improvised locations/lore update immediately.
- [x] Wire optional `onDeleteTurnSubtree?` directly from `frontend/src/components/CampaignModalsHost.tsx` (`turnActions.handleDeleteTurnSubtree`, `App.tsx` needs no changes) -> `frontend/src/components/story/StoryModal.tsx` -> `frontend/src/components/story/BranchGraphCanvas.tsx` so existing test callers without the prop keep compiling cleanly at every step.

---

## Stage 3: Branch Graph UI, Subtree Highlighting & Nested Confirmation Modal
*(Keep CSS in modular partial `frontend/src/styles/14a-branch-graph-and-bookmarks.css`, zero `!important`, and obey global shortcut input/modal guards.)*

- [x] Create pure helper module `frontend/src/components/story/branchGraph/branchGraphDeleteHelpers.ts`:
  - `isDeletableBranchGraphNode(node: BranchGraphNode | null): boolean` (`node !== null && node.kind !== "episode" && node.depth > 0`)
  - `shouldHandleBranchGraphDeleteKey(event: KeyboardEvent, opts: { isOpen: boolean; isMutatingLocked: boolean; isSwitching: boolean; isDeleteModalOpen: boolean; selectedNode: BranchGraphNode | null }): boolean` (ignores modifiers, `defaultPrevented`, `input`/`textarea`/`select`/`[contenteditable]`, or when modal/lock active)
  - `buildDeleteHighlightSets(model: BranchGraphModel, deletedTurnIds: readonly string[]): { nodeIds: Set<string>; episodeIds: Set<string>; edgeIds: Set<string> }` (collects deleted visible turns/swipes + collapsed episodes whose `turnIds` intersect `deletedTurnIds`, and highlights edge `e` **strictly when `highlightedNodeIds.has(e.toId)`** — never via `e.fromId`, so surviving branches from a partially-deleted collapsed episode stay unhighlighted)
  - `resolvePostDeleteSelectionId(preview: TurnDeletePreviewResponse, updatedBundle: CampaignStateBundle, episodeExpandOverrides: Record<string, boolean>): string | null` (resolves `preview.surviving_parent_turn_id` or maps it via `findContainingEpisodeId` when it lives inside a collapsed episode, preventing selection from jumping to `activeLeafId`)
- [x] Create controlled presentational `frontend/src/components/story/branchGraph/BranchGraphDeleteModal.tsx`:
  - Accepts explicit props (`targetNode`, `preview`, `isLoadingPreview`, `previewError`, `deleteError`, `scope`, `isDeleting`, `onScopeChange`, `onCancel`, `onConfirm`) so SSR Vitest can test all states cleanly.
  - Nested modal at `zIndex: 80` using `useModalDialog` (`disableEscape: isDeleting`), with `.branch-graph-delete-backdrop` overriding `backdrop-filter: none` and lighter translucent background (`rgba(2, 6, 23, 0.38)`), stopping backdrop click propagation so `StoryModal` stays open.
  - Displays loading, preview error, and in-modal `deleteError` feedback (keeping modal open on submit failure).
  - Renders scope switch (`Delete from Turn #N onward` vs. `Prune entire alternate branch back to fork (from Turn #K)`) when `preview.can_prune_whole_branch` is `true`, invoking `onScopeChange` to re-fetch preview live.
  - Renders impact breakdown (total/active/alternate turns, unfollowed swipes, timelines removed, active rollback target `Turn #P`, Major Events, improvised locations/lore, episodic summaries, GM Talk messages).
  - Renders prominent bookmark warning callout listing `Turn #` and `user_note` / `notable_event_summary` preview when `bookmarked_turns.length > 0`.
  - Renders chapter-conflict blocker listing every `blocking_chapters` entry (title, `Turns X–Y`, active vs. alternate timeline label) and disables Confirm whenever `blocking_chapters.length > 0`.
  - Standard red `Delete N turn(s)` confirm button (`btn btn-danger`).
- [x] Wire triggers, SVG highlights, stale-preview cancellation (`useBranchGraphDeleteState.ts`), and post-delete selection across Branch Graph components:
  - `BranchGraphOverlays.tsx` (`BranchGraphDetailBar`): add red `Delete…` button (`btn btn-danger`) when `isDeletableBranchGraphNode(selectedNode)` and `onRequestDelete` is provided (absent on `Turn #0` and `kind === "episode"`), disabled when `isMutatingLocked || isSwitching || isDeleting`.
  - `BranchGraphSvgStage.tsx`: add `<marker id="branch-arrow-delete">` and `branch-edge--delete` stroke (`#fb7185`) when `deleteHighlightSets.edgeIds.has(edge.id)`.
  - `BranchGraphTurnNodes.tsx`: accept `isDeleteHighlighted` and apply `--accent-rose` stroke/fill + `data-delete-highlighted` on **both** the `kind === "waypoint"` early return and standard/swipe cards.
  - `BranchGraphEpisodeNodes.tsx`: accept `isDeleteHighlighted` and override inline card `fill`, stacked backing rect stroke, and header accent + `data-delete-highlighted` when `deleteHighlightSets.episodeIds.has(node.id)`.
  - `useBranchGraphViewport.ts` & `BranchGraphCanvas.tsx`: manage `deleteModalTarget`, `AbortController` + request-nonce guarded `previewTurnSubtreeDelete` fetches, `scope` state, `deleteError`, guarded `Delete`/`Backspace` listener, and post-delete `selectedNodeId` re-anchoring via `resolvePostDeleteSelectionId`.
  - `StoryModal.tsx`: track `isDeleteModalOpen` callback from `BranchGraphCanvas` and pass `disableEscape={isDeleteModalOpen}` to `StoryModal`'s `useModalDialog` so `Escape` closes only `BranchGraphDeleteModal`.
- [x] Add modular CSS for delete highlights, `.branch-graph-delete-backdrop`, and modal impact/callout blocks in `frontend/src/styles/14a-branch-graph-and-bookmarks.css` (currently `939 / 1200` LOC cap).

---

## Stage 4: Mechanics Catalog, Planned Wiki Updates, Tests & Verification
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`timelines-branching` and `timelines-graph-bookmarks`) with concise mechanics entries covering Branch Graph subtree deletion, alternate-branch pruning, chapter boundary blocks, and bookmark warnings, then run `npm --prefix frontend run mechanics:export` to regenerate `backend/app/reference/game_mechanics_catalog.json`.
- [ ] **Planned Sibling Wiki Updates (deferred to merge time so parallel worktrees never collide):**
  - `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: update the **Story Modal -> Timelines (Branch Graph)** section to document selecting any non-root turn node (or pressing `Delete`/`Backspace`) to open the Subtree Delete modal, live `--accent-rose` blast-radius highlighting, *"Prune entire alternate branch back to fork"* scope toggle on alternate branches, active-timeline rollback behavior, bookmark warnings, and closed-chapter blocking across active/alternate timelines.
  - `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: update the **Branching, Rewinding & Deleting** mechanics section to contrast Chat's single-turn rewind (`Delete`) with Branch Graph subtree deletion and note that closed chapters on any branch must be reopened/deleted in the **Chapters** tab first.
- [x] Add/update backend pytest tests (`backend/tests/test_branch_graph_subtree_delete.py`):
  - Preview & delete of single alternate leaf, interior alternate branch node, and *"Prune entire alternate branch back to fork"* (`scope="branch"`), plus `scope="branch"` fallback to `"subtree"` on active-timeline nodes and expanded swipes.
  - Active-timeline interior delete rolling `active_leaf_turn_id` back to `effective_root.parent_turn_id` and verifying `surviving_parent_turn_id` on alternate-branch previews.
  - Anchored unfollowed swipe sweep (swept when no surviving primary sibling shares `(parent_turn_id, user_message)`, preserved when a surviving primary sibling exists, and single-swipe deletion when `include_anchored_swipes=False`).
  - `Turn #0` rejection (`400`), unknown turn (`404`), `409 ChapterBoundaryConflictError` when an active OR hidden alternate-branch chapter touches any turn in the subtree, and `major_event_count` excluding soft-deleted Major Events while counting GM-created `is_major_event` lore.
  - Full cleanup verification across `vector_entries` (including `location_id` / `container_id` vectors on deleted improvised spatial rows), `superseded_at_turn_ids_json`, `campaign_character_memories`, improvised `lore_nodes` / `campaign_lore_tombstones`, improvised `location_nodes` / `location_edges` / `location_containers`, `episodic_chunks`, `gm_chat_messages`, surviving character `campaign_characters.joined_at_turn_id` clearing, and orphan `campaign_characters` pruning (including large subtrees exercising `_chunked()`).
- [x] Add/update frontend Vitest tests (`frontend/src/components/__tests__/branchGraphSubtreeDelete.test.tsx`):
  - `Delete…` button visibility rules (shown on non-root turns/waypoints/expanded swipes; omitted on `Turn #0` and collapsed Episode cards).
  - `shouldHandleBranchGraphDeleteKey` guards (blocks inputs, textareas, modifiers, locked state, open modal, Episode cards, `Turn #0`; allows eligible nodes).
  - `buildDeleteHighlightSets` highlighting turns, collapsed episodes containing pruned turns, and incoming/internal edges while **not** highlighting surviving outgoing edges from a partially-deleted collapsed episode.
  - `resolvePostDeleteSelectionId` selecting the containing collapsed episode when `surviving_parent_turn_id` lives inside a collapsed episode.
  - `BranchGraphTurnNode` (`waypoint` + standard) and `BranchGraphEpisodeNode` `data-delete-highlighted` SSR rendering.
  - Controlled `BranchGraphDeleteModal` SSR rendering across loading, preview error, `deleteError`, active rollback warning, bookmark callout, alternate-branch scope toggle, and chapter-conflict blocker disabling Confirm.
- [x] Regenerate & verify architecture docs: `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`.
- [x] Run full verification suite inside `.worktrees/branch-graph-subtree-delete/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
