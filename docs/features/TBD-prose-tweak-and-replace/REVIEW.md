---
feature: prose-tweak-and-replace
target_version: TBD
document_type: review
status: draft
last_updated: 2026-12-21
---

# Pre-Implementation Architectural Review
## Manual Prose Tweak & Scoped Mass Search/Replace

**Status:** Draft (post-audit; awaiting explicit approval before implementation)  

---

## Traps, Edge Cases & Planned Mitigations

### 1. Fog-of-War Redaction & Slim-Bundle Projection Preservation
- **Trap:** `bundle.active_branch_turns` on the client holds slim, POV-projected, Fog-of-War-redacted `TurnNodeRecord` objects (`is_slim=True`, `speaker_display`, `recalled_items_count`, masked `character_states`). Returning raw `TurnNodeRecord` from edit/revert/apply/undo endpoints and swapping whole turn objects into React state would leak unmasked Fog-of-War data and wipe slim fields.
- **Mitigation:**
  - Return lightweight `TurnProsePatchRecord` (`turn_id`, `campaign_id`, `depth_index`, `raw_prose`, `original_raw_prose`, `raw_prose_preview`) instead of `TurnNodeRecord`.
  - Patch client state strictly through `patchTurnProseEditsInBundle(prev, updates, proseVarietySummary)` in `frontend/src/utils/turnDelta.ts` (next to `patchTurnBookmarkInBundle`), touching only `raw_prose`, `original_raw_prose`, `turn_tree[].raw_prose_preview`, and `prose_variety_summary`, delivered via `onCampaignBundleChange`.

### 2. Cross-Branch Closed Chapters, Interior Spans & Pre-Save Shared-Ancestor Count
- **Trap:**
  1. `subtree_delete._collect_blocking_chapters_conn` (`backend/app/db/repos/turns/subtree_delete.py:142-164`) checks only `start_turn_id IN (...) OR end_turn_id IN (...)` — missing interior turns strictly inside a chapter span.
  2. Checking only active-branch chapters misses turns inside closed chapters on sibling/alternate branches.
  3. `TurnCard` only receives `hasDescendants: boolean` and direct `childCountByTurnId`, not total descendant branch count, so it couldn't warn *"Shared with N branches"* before Save.
  4. `ChatTurnFeed` only computes `isInsideClosedChapter` from `bundle.chapters` (active-branch chapters).
- **Mitigation:**
  - Implement `_collect_closed_chapter_turn_ids_conn(conn, campaign_id)` in `backend/app/db/repos/turns/prose_edit.py`, walking `parent_turn_id` backwards from every campaign chapter's `end_turn_id` through `start_turn_id` inclusive (with a `visited` cycle guard) across **all** timelines.
  - Add pure helper `countTurnDescendantBranches(turnTree, turnId)` in `frontend/src/utils/turnTree.ts` so `TurnProseEditor` renders the amber shared-branch warning **before** Save.
  - Hide `Tweak` upfront on active-branch closed chapters (`isInsideClosedChapter`), and surface rare cross-branch `409` locks inline with a curated message (*"This turn is inside a closed chapter on another timeline and cannot be edited."*) without adding extra queries to every `/state` fetch.

### 3. `phase5_pending` Lives in `telemetry_json` (Not a SQL Column)
- **Trap:** `turn_nodes` has no `phase5_pending` column in `schema.sql`. Attempting `SELECT phase5_pending FROM turn_nodes` will crash with `OperationalError`.
- **Mitigation:** Parse `turn_nodes.telemetry_json` via a defensive `_is_row_phase5_pending(telemetry_json)` helper in `backend/app/db/repos/turns/prose_edit.py` (checking `bool(data.get("phase5_pending"))` on `TurnTelemetry` JSON, `backend/app/schemas/telemetry.py:106`).

### 4. `tach.toml` Layer Boundary (`app.db` Must Not Import `app.services`)
- **Trap:** `backend/tach.toml:46-59` forbids `app.db` from depending on `app.services`. Importing `normalize_manual_prose` inside `backend/app/db/repos/turns/prose_edit.py` will fail `tach check`.
- **Mitigation:**
  - Run `normalize_manual_prose` inside `app.routers.campaign_routes.prose_edit_routes` (which may import both `app.services` and `app.db`) before calling repo mutation methods.
  - Keep only a defensive stdlib non-empty check inside `backend/app/db/repos/turns/prose_edit.py`.

### 5. Working-Memory Window Slicing, Lazy-Loaded Turns & `leafTurnId` Parity
- **Trap:**
  1. Campaigns with long unchaptered tails paginate earlier turns (`turn_window.hidden_unchaptered_count`). Client-side replace would silently miss older turns.
  2. `ContextHealthProseTab` scopes diagnostics to `leafTurnId = inspectedTurn?.id ?? bundle.campaign.active_leaf_turn_id`. If Mass Replace ignored `leafTurnId`, it could preview/edit a different branch leaf than the diagnostics shown.
  3. Calling `attach_prose_variety_summary(bundle)` does not fit response DTOs that return `TurnProsePatchRecord` lists rather than a `CampaignStateBundle`.
- **Mitigation:**
  - Resolve `wm_limit = resolve_effective_models(current_user.id).working_memory_turns` (`backend/app/dependencies.py:185`), slice `branch_turns[-wm_limit:]` (matching `backend/app/engine/context/assembler.py:226`), and pass `ContextHealthProseTab`'s `leafTurnId` into `POST .../prose-replace/preview`.
  - Compute `prose_variety_summary` via `build_prose_variety_summary(repo.get_campaign_state_bundle_slim(campaign_id, owner_id=current_user.id))` (from `app.services.prose_auto_guidance`).
  - Expose `bumpDiagnosticsRefreshNonce` from `useProseVarietyAutoState.ts` and invoke it after every `Tweak`, `Revert`, `Apply`, and `Undo`.

### 6. Stale `turn_verbatim` Vector Resurrection & Duplicate Metadata Logic
- **Trap:**
  1. Updating `turn_nodes.raw_prose` without re-indexing `vector_entries` (`source_type = 'turn_verbatim'`) lets Zone 4 recall resurrect scrubbed clichés—and naive re-indexing risks dropping whisper/remote-comms privacy isolation.
  2. `collect_missing_turn_verbatim_rows` (`backend/app/db/turn_verbatim.py:393`) filters with `NOT EXISTS`, so re-indexing cannot call it directly without duplicating ~90 lines of participant/whisper metadata loading.
  3. `backend/app/db/vector_store.py` is at its exact baseline cap (`1177 / 1177 LOC`).
- **Mitigation:**
  - Extract shared helper `collect_turn_verbatim_rows_for_turn_ids(conn, *, campaign_id, turn_ids)` in `backend/app/db/turn_verbatim.py` sharing participant-map and `_parse_verbatim_turn_metadata` logic with `collect_missing_turn_verbatim_rows`.
  - Add `async def reindex_turn_verbatim_entries(...)` in `backend/app/db/vector_backfill.py` (leaving `vector_store.py` at **0 LOC added**), called from `TurnsProseEditMixin` with `vs_module._resolve_batch_embeddings` (preserving the `vs_module.embed_text` monkeypatch seam).
  - Wrap embedding calls so failures degrade cleanly (`verbatim_reindexed: false`, sanitized warning log) without rolling back the committed prose update.

### 7. Editor Mutual Exclusion, POV Replay & Stale UI State
- **Trap:**
  - Opening `Tweak` while composer `Edit Prompt` is active creates conflicting editing states.
  - Switching campaigns, checking out a different leaf, or switching back to a rewritten POV Replay view (`isRewrittenView === true`) could leave a stale inline editor or wrong-campaign `lastReplaceUndoSnapshot` alive.
- **Mitigation:**
  - Opening `Tweak` calls `onCancelEdit()`, and starting `Edit Prompt` closes active `Tweak`.
  - Reset `tweakingTurnId` on campaign change or active leaf checkout; clear `lastReplaceUndoSnapshot` on campaign switch; close `Tweak` on a card if `povDisplay.isRewrittenView` becomes `true`.
  - Disable `Tweak` on rewritten POV Replay cards with tooltip *"Switch to canonical view or original POV to edit prose"*.

### 8. ReDoS (`py/polynomial-redos`), Unicode Case-Folding & Batch Concurrency
- **Trap:**
  - User-supplied regexes trigger ReDoS; Python `str.lower()` can change string lengths for rare Unicode chars (e.g., `'İ'` → `'i\u0307'`), breaking slice offsets.
  - Stale previews can overwrite concurrent edits; empty replacements can create double spaces or blank turns.
- **Mitigation:**
  - Pure literal `.find()` scans only (zero user regex); bound `search_text` (`1..200`) and `replace_text` (`0..500`).
  - Maintain a per-character case-folded string + original index map when `case_sensitive=False`.
  - Enforce `expected_current_prose` optimistic concurrency inside a single SQLite transaction (`409` rollback on mismatch).
  - Clean horizontal spaces and stray space before punctuation only on modified lines (preserving `\n\n`); flag `would_become_empty` in preview and reject empty prose server-side (`422`).

### 9. Exact Code-Size Budgets & Zero-LOC Files (`scripts/code_budget_baseline.json`)
- **Zero-LOC capped files (must NOT be modified):**
  - `backend/app/db/vector_store.py` (`1177 / 1177 LOC`) → put `reindex_turn_verbatim_entries` in `backend/app/db/vector_backfill.py` (`230 LOC`).
  - `frontend/src/components/chat/ContextHealthModal.tsx` (`940 / 940 LOC`) → add optional `proseReplace?: ProseReplaceModalConfig` onto `ProseVarietyAutoModalConfig` in `ContextHealthZoneBar.tsx` (`105 LOC`), already forwarded straight to `ContextHealthProseTab`.
  - `backend/app/routers/campaign_routes/crud_and_state.py` (`1060 / 1060 LOC`) → add new `backend/app/routers/campaign_routes/prose_edit_routes.py`.
- **Zero-edit files (already pass columns/inheritance through):**
  - `backend/app/services/zcc/campaign_export.py` (`SELECT * FROM turn_nodes`), `backend/app/db/repos/turns/slim_bundle.py` (`SELECT t.*` + `model_copy`), `backend/app/db/repository.py` (inherits `TurnsBranchesMixin`).
- **Tight files (keep edits minimal):**
  - `props_and_hydration.py` (`790/800`) — 1 line in `_row_to_turn_node`.
  - `campaign_ingest_structure.py` (`790/800`) — 2 lines adding `original_raw_prose`.
  - `ChatStage.tsx` (`779/800`) — extract state into `useProseEditActions.ts`, pass single `proseEdit` config object (`<= 12 LOC` net).
  - `ChatTurnFeed.tsx` (`760/800`) — forward single `proseEdit` config object (`<= 8 LOC` net).
  - `TurnCard.tsx` (`697/800`) — extract inline editor to `turnCard/TurnProseEditor.tsx`.
  - `ContextHealthProseTab.tsx` (`750/800`) — extract panel to `proseDiagnostics/ProseReplacePanel.tsx` + `proseReplaceHelpers.ts`.
  - `04d-prose-diagnostics.css` (`867/900`) — add `frontend/src/styles/04h-prose-tweak-and-replace.css` after `04d-prose-diagnostics.css` in `styles.css`.

### 10. Existing Tests & Codex Mechanics Guards
- `frontend/src/components/__tests__/modalsCodexAndStylesDecomposition.test.tsx`: insert `["04h-prose-tweak-and-replace.css", "features"]` immediately after `04d-prose-diagnostics.css`.
- Update existing `directing-prose-diagnostics` article in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (keep `MECHANICS_ARTICLES` count at `28`) + run `npm --prefix frontend run mechanics:export`.
- `backend/tests/test_sqlite_migrations.py`: migration ordering & schema parity for `m0020_turn_original_raw_prose.py`.
- Node-only Vitest SSR assertions (`renderToStaticMarkup`) + clean-room `npx tsc --typeRoots ./node_modules/@types --noEmit`.
