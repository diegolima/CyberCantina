---
feature: prose-tweak-and-replace
target_version: TBD
document_type: plan
status: draft
last_updated: 2026-12-21
---

# Implementation Plan
## Manual Prose Tweak & Scoped Mass Search/Replace

**Status:** Draft (post-audit; awaiting explicit user approval before Stage 1)  

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/prose-tweak-and-replace` (`feat/prose-tweak-and-replace`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Schema, Migration (`m0020`), Leaf Schemas & Pure Literal Replace Engine
*(Keep `app.schemas.prose_edit` leaf-pure and `app.services.prose_replace` strictly stdlib + `app.schemas`, zero user regex.)*

- [x] Add `original_raw_prose TEXT NULL` to `turn_nodes` in `backend/app/db/schema.sql`.
- [x] Create `backend/app/db/migrations/versions/m0020_turn_original_raw_prose.py` (idempotent `ALTER TABLE` matching `m0019_item_directives.py`, `transactional=True`).
- [x] Add `original_raw_prose: str | None = None` to `TurnNodeRecord` in `backend/app/schemas/turn/records_and_requests.py`.
- [x] Create `backend/app/schemas/prose_edit.py` with leaf Pydantic DTOs:
  - `TurnProsePatchRecord` (`turn_id`, `campaign_id`, `depth_index`, `raw_prose`, `original_raw_prose`, `raw_prose_preview`) — Fog-of-War/slim-safe patch payload
  - `TurnProseUpdateRequest`, `TurnProseEditResponse` (`turn: TurnProsePatchRecord`)
  - `ProseReplaceScope` (`Literal["working_memory", "all_unchaptered"]`)
  - `ProseReplacePreviewRequest`, `ProseReplaceDiffSnippet`, `ProseReplacePreviewTurn`, `ProseReplacePreviewResponse`
  - `ProseReplaceTurnEditItem`, `ProseReplaceApplyRequest`, `ProseReplaceUndoItem`, `ProseReplaceApplyResponse`, `ProseReplaceUndoRequest`, `ProseReplaceUndoResponse`
- [x] Create `backend/app/services/prose_replace.py`:
  - `normalize_manual_prose` (called from router layer, never from `app.db`, per `tach.toml`).
  - Linear literal finder/replacer with Unicode-safe per-character case-folding index map, `whole_word`, `case_sensitive`, `preserve_case`, line-scoped empty-replacement whitespace cleanup (preserving `\n\n`), `would_become_empty` detection, and compact diff snippets.
- [x] Update `.zcc` import in `backend/app/services/zcc/campaign_ingest_structure.py` (2 lines inserting `t.get("original_raw_prose")`, defaulting to `None`). Leave `campaign_export.py` untouched (`SELECT * FROM turn_nodes`).

---

## Stage 2: Shared `turn_verbatim` Collector, Repository Mixin & Vector Re-Index
*(0 LOC added to `vector_store.py`, `slim_bundle.py`, and `repository.py`; 1 line in `props_and_hydration.py`.)*

- [x] Update `backend/app/db/turn_verbatim.py`:
  - Extract shared `collect_turn_verbatim_rows_for_turn_ids(conn, *, campaign_id, turn_ids)` reusing participant-map and `_parse_verbatim_turn_metadata` logic alongside `collect_missing_turn_verbatim_rows`.
- [x] Update `backend/app/db/vector_backfill.py`:
  - Add `async def reindex_turn_verbatim_entries(connect_fn, resolve_embeddings_fn, *, campaign_id, turn_ids) -> bool`: deletes stale `turn_verbatim` rows for `turn_ids` (matching `anchor_turn_id` and `extract_turn_id_from_vector_entry_id` prefixes), rebuilds specs via `collect_turn_verbatim_rows_for_turn_ids`, embeds in batch, inserts new rows, and degrades safely with sanitized warning logs (`False`) on embedding failure.
- [x] Create `backend/app/db/repos/turns/prose_edit.py` (`TurnsProseEditMixin`):
  - `_is_row_phase5_pending(telemetry_json)` — parses `telemetry_json` defensively (`TurnTelemetry.phase5_pending`, no SQL column).
  - `_collect_closed_chapter_turn_ids_conn(conn, campaign_id)` — walks every `campaign_chapters` span across all timelines inclusively with a `visited` cycle guard, returning `{turn_id: is_on_active_branch}` or `(all_closed_ids, active_closed_ids)`.
  - `_count_descendant_branches_conn(conn, campaign_id, turn_id)` — computes shared-branch warning count.
  - `update_turn_prose(...)`, `revert_turn_prose(...)`, `get_prose_replace_candidates(...)` (supporting `leaf_turn_id` + `working_memory_turns` tail slicing), `apply_prose_replace_batch(...)`, `undo_prose_replace_batch(...)` with `original_raw_prose` lifecycle rules, `expected_current_prose` optimistic concurrency, and defensive stdlib non-empty check (no `app.services` import!).
  - Async `reindex_modified_turn_verbatim_entries(campaign_id, turn_ids)` delegating to `vector_backfill.reindex_turn_verbatim_entries` with `vs_module._resolve_batch_embeddings` (`import app.db.vector_store as vs_module`).
- [x] Add 1-line `original_raw_prose` hydration in `backend/app/db/repos/turns/props_and_hydration.py._row_to_turn_node`.
- [x] Register `TurnsProseEditMixin` on `TurnsBranchesMixin` (`backend/app/db/repos/turns/__init__.py`) and on `CantinaRepository` via `backend/app/db/repos/__init__.py` & `backend/app/db/repository.py` (since `CantinaRepository` inherits individual `Turns*Mixin` classes directly).

---

## Stage 3: FastAPI Sub-Router & Facade Re-Exports
*(Leave `crud_and_state.py` untouched.)*

- [x] Create `backend/app/routers/campaign_routes/prose_edit_routes.py`:
  - `PATCH /api/campaigns/{campaign_id}/turns/{turn_id}/prose`
  - `POST /api/campaigns/{campaign_id}/turns/{turn_id}/prose/revert`
  - `POST /api/campaigns/{campaign_id}/prose-replace/preview`
  - `POST /api/campaigns/{campaign_id}/prose-replace/apply`
  - `POST /api/campaigns/{campaign_id}/prose-replace/undo`
  - Normalize prose via `app.services.prose_replace.normalize_manual_prose` in the router (`422` if empty).
  - Resolve `wm_limit = resolve_effective_models(current_user.id).working_memory_turns` and slice `branch_turns[-wm_limit:]` for `scope == "working_memory"`.
  - Enforce `get_current_user`, ownership (`404`), closed-chapter lock across all branches (`409`, curated message distinguishing other timeline), `phase5_pending` (`409`), synthetic guard (`400`), `_resolve_facade_attr("get_repo", get_repo)`, `turn_verbatim` re-indexing, and `build_prose_variety_summary(repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id))`.
  - Return `TurnProsePatchRecord` items (never raw unmasked `TurnNodeRecord`).
- [x] Register and re-export routes in `backend/app/routers/campaign_routes/__init__.py` and `backend/app/routers/campaigns.py`.

---

## Stage 4: Frontend Types, Helpers, API Client & Hooks
*(0 LOC added to `ContextHealthModal.tsx`.)*

- [x] Create `frontend/src/types/proseEdit.ts` (`TurnProsePatchRecord`, request/response DTOs, `ProseReplaceModalConfig`, `TurnFeedProseEditConfig`) and export from `frontend/src/types/index.ts`.
- [x] Add `original_raw_prose?: string | null` to `TurnNodeRecord` in `frontend/src/types/turn.ts`.
- [x] Add `patchTurnProseEditsInBundle(prev, updates, proseVarietySummary?)` in `frontend/src/utils/turnDelta.ts` (next to `patchTurnBookmarkInBundle`).
- [x] Add `countTurnDescendantBranches(turnTree, turnId)` in `frontend/src/utils/turnTree.ts`.
- [x] Add dedicated `frontend/src/api/proseEdit.ts` (`updateTurnProse`, `revertTurnProse`, `previewProseReplace`, `applyProseReplace`, `undoProseReplace`) so `frontend/src/api/campaigns.ts` stays within the `800 LOC` budget (`757 LOC`).
- [x] Expose `bumpDiagnosticsRefreshNonce` from `frontend/src/components/chat/hooks/useProseVarietyAutoState.ts`.
- [x] Add optional `proseReplace?: ProseReplaceModalConfig` onto `ProseVarietyAutoModalConfig` in `frontend/src/components/chat/ContextHealthZoneBar.tsx` (forwarded directly through `ContextHealthModal.tsx:921` with **0 edits** to `ContextHealthModal.tsx`).
- [x] Create `frontend/src/components/chat/hooks/useProseEditActions.ts`:
  - Manages `tweakingTurnId`, save/revert loading & error state, campaign-scoped `lastReplaceUndoSnapshot`.
  - Cancels active composer `Edit Prompt` on `startTweak`, clears `tweakingTurnId` on campaign/leaf change, clears `lastReplaceUndoSnapshot` on campaign switch.
  - Calls `patchTurnProseEditsInBundle` via `onCampaignBundleChange` and invokes `bumpDiagnosticsRefreshNonce()` after every `Tweak`, `Revert`, `Apply`, and `Undo`.

---

## Stage 5: Per-Turn Inline `Tweak` UI & `TurnFooterBar` Disambiguation
*(Respect `TurnCard.tsx` `697/800`, `ChatTurnFeed.tsx` `760/800`, `ChatStage.tsx` `779/800`, and `04d-prose-diagnostics.css` `867/900`.)*

- [x] Create `frontend/src/styles/04h-prose-tweak-and-replace.css` and import it in `frontend/src/styles.css` immediately after `04d-prose-diagnostics.css` (keeping `15a`/`15b` last).
- [x] Create `frontend/src/components/chat/turnCard/TurnProseEditor.tsx`:
  - Auto-growing `<textarea>`, `Save` (`Ctrl/Cmd+Enter`), `Cancel` (`Esc`), `Revert to Original` (when edited), `stopPropagation()` shortcut safety, prose-only disclosure, pre-save shared-ancestor amber warning (`sharedBranchCount > 1`), inline empty/error validation (including cross-branch `409`).
- [x] Update `frontend/src/components/chat/turnCard/TurnFooterBar.tsx`:
  - Add `Tweak` button on eligible unchaptered turns (disabled while busy/streaming/`phase5_pending`/rewritten POV with clear tooltips; hidden inside active-branch closed chapters).
  - Disambiguate existing last-turn `"Edit"` button label/tooltip to `"Edit Prompt"` when `Tweak` is shown.
  - Render compact `Edited` pill + quick `Revert` action when `turn.original_raw_prose` is set.
- [x] Wire `TurnProseEditor` inline inside `frontend/src/components/chat/TurnCard.tsx` (closing `Tweak` automatically if `povDisplay.isRewrittenView` becomes `true`), pass single `proseEdit?: TurnFeedProseEditConfig` prop through `frontend/src/components/chat/stage/ChatTurnFeed.tsx` (`<= 8 LOC` net), and connect `useProseEditActions` + mutual exclusion with `handleStartEdit` in `frontend/src/components/ChatStage.tsx` (`<= 12 LOC` net).

---

## Stage 6: Scoped Mass Search & Replace UI inside `Prose Variety`
*(Keep `ContextHealthProseTab.tsx` well under `800` LOC by extracting panel + helpers.)*

- [x] Create `frontend/src/components/chat/proseDiagnostics/proseReplaceHelpers.ts` (pure helpers for snippet rendering, pre-fill state, override map, checked-turn count).
- [x] Create `frontend/src/components/chat/proseDiagnostics/ProseReplacePanel.tsx`:
  - Search/replace inputs, scope toggle (`Working memory (unchaptered)` default vs `All unchaptered turns on active branch`), matching toggles (`Whole word`, `Case-sensitive`, `Preserve capitalization`), `Preview matches` button (sending active `leafTurnId`).
  - Dry-run diff preview with skipped-closed-chapter count, per-turn checkboxes, `would_become_empty` disablement, before/after snippets, per-turn `Edit inline` override `<textarea>`, `Apply (N turns)`, and post-apply `Undo last replace (N turns)` banner.
- [x] Update `frontend/src/components/chat/ContextHealthProseTab.tsx`:
  - Mount `ProseReplacePanel` inside `Prose Variety`, wired through `proseVarietyAuto?.proseReplace` (`leafTurnId` forwarded to preview).
  - Add one-click `Replace…` buttons on `repeated_phrases`, `mannerism_hits` (with variant chips when multiple observed forms exist), and `sentence_openers` rows to pre-fill and focus `ProseReplacePanel`.

---

## Stage 7: Codex Mechanics Sync, Tests & Full Verification Suite
- [x] Update existing `directing-prose-diagnostics` article in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (keeping `MECHANICS_ARTICLES` count at `28`) and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.
- [x] Update `frontend/src/components/__tests__/modalsCodexAndStylesDecomposition.test.tsx` (`expectedOrder`: insert `["04h-prose-tweak-and-replace.css", "features"]` immediately after `04d-prose-diagnostics.css`).
- [x] Add backend unit/API/migration/ZCC tests (`backend/tests/test_prose_edit_and_replace.py`):
  - [x] `m0020_turn_original_raw_prose` migration & `original_raw_prose` lifecycle (first edit, re-edit, manual restore clears column, single-turn revert, batch undo preserves prior manual edit).
  - [x] Cross-branch closed-chapter locking (boundary AND interior turns, active AND sibling-branch chapters with distinct `409` message), root turn `#0` allowed when unchaptered, synthetic & `telemetry_json.phase5_pending` blocked.
  - [x] Literal replace engine: `whole_word`, `case_sensitive`, `preserve_case` (ALL CAPS, Title Case, sentence start, Unicode `'İ'` index alignment), empty replacement horizontal space cleanup preserving `\n\n`, `would_become_empty` guard.
  - [x] Backend preview/apply/undo: `working_memory` (verifying `resolve_effective_models` override) vs `all_unchaptered` including lazy-loaded turns, `leaf_turn_id` scoping, `expected_current_prose` `409` rollback atomicity, inline override verbatim apply, ownership `404`, and `TurnProsePatchRecord` slim/Fog-of-War response shape.
  - [x] `turn_verbatim` re-indexing (`collect_turn_verbatim_rows_for_turn_ids` + `reindex_turn_verbatim_entries`: old phrase purged, new phrase indexed, whisper/remote-comms privacy preserved, embedding failure degrades safely to `verbatim_reindexed=False`).
  - [x] `.zcc` export/import round-trip preserving `original_raw_prose` and accepting older archives without it.
- [x] Add frontend unit & SSR tests (`frontend/src/components/chat/__tests__/proseTweakAndReplace.test.tsx`):
  - [x] `patchTurnProseEditsInBundle` (preserves `is_slim`, `speaker_display`, masked `character_states`; updates `turn_tree[].raw_prose_preview` and `prose_variety_summary`) and `countTurnDescendantBranches`.
  - [x] `TurnFooterBar` (`Tweak` shown/hidden/disabled for unchaptered, active-branch closed chapter, `phase5_pending`, rewritten POV; `Edit Prompt` disambiguation; `Edited` pill + `Revert`).
  - [x] `TurnProseEditor` SSR states (normal, edited with Revert button, pre-save shared-branch warning, cross-branch `409` error message, prose-only disclosure).
  - [x] `ProseReplacePanel` & `proseReplaceHelpers` (pre-fill from diagnostics rows, scope toggle, skipped-closed-chapter count, `would_become_empty` disabled checkbox, inline override state, batch Undo banner).
- [x] Run full verification suite inside `.worktrees/prose-tweak-and-replace`:
  - [x] `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - [x] `backend/.venv/bin/pytest backend/tests`
  - [x] `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - [x] `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - [x] `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Stage 8: Planned Sibling Wiki Updates (Deferred Until Merge Time)
*(Per `AGENTS.md`, apply and verify in `../cybercantina-wiki` on `master` only when merging `feat/prose-tweak-and-replace` to `main`.)*
- [ ] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md` — document per-turn inline `Tweak` prose polish, `Edit Prompt` vs `Tweak`, `Edited` badge & one-click `Revert`, strictly prose-only contract, shared-branch warning, POV Replay canonical-only rule, and closed-chapter immutability.
- [ ] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md` — document Scoped Mass Search & Replace inside **Context Health → Prose Variety** (`Working memory` vs `All unchaptered turns` scope, `Replace…` pre-fill from diagnostics rows, literal matching options, dry-run diff preview with inline overrides, skipped closed-chapter counts, and in-session Undo).
- [ ] `../cybercantina-wiki/Importing-and-Exporting.md` — note that `.zcc` campaign archives preserve `original_raw_prose` for manually edited turns (while remaining backward-compatible with older archives).
- [ ] Verify `../cybercantina-wiki/_Sidebar.md` and `Home.md` remain accurate.
