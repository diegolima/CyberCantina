---
feature: prose-tweak-and-replace
target_version: TBD
document_type: frd
status: draft
last_updated: 2026-12-21
---

# Feature Requirements Document (FRD)
## Manual Prose Tweak & Scoped Mass Search/Replace

**Status:** Draft (post-audit; awaiting explicit approval before implementation)  
**Scope:**
- **Backend:**
  - `backend/app/db/schema.sql`, `backend/app/db/migrations/versions/m0020_turn_original_raw_prose.py`
  - `backend/app/schemas/prose_edit.py`, `backend/app/schemas/turn/records_and_requests.py`
  - `backend/app/services/prose_replace.py`
  - `backend/app/services/zcc/campaign_ingest_structure.py` (`campaign_export.py` already uses `SELECT * FROM turn_nodes` — 0 code edits, test coverage only)
  - `backend/app/db/turn_verbatim.py`, `backend/app/db/vector_backfill.py` (`vector_store.py` untouched — 0 LOC added)
  - `backend/app/db/repos/turns/prose_edit.py`, `backend/app/db/repos/turns/props_and_hydration.py` (1-line hydration), `backend/app/db/repos/turns/__init__.py` (`slim_bundle.py` and `repository.py` untouched — 0 code edits)
  - `backend/app/routers/campaign_routes/prose_edit_routes.py`, `backend/app/routers/campaign_routes/__init__.py`, `backend/app/routers/campaigns.py`
- **Frontend:**
  - `frontend/src/types/proseEdit.ts`, `frontend/src/types/turn.ts`, `frontend/src/types/index.ts`
  - `frontend/src/api/campaigns.ts`
  - `frontend/src/utils/turnDelta.ts`, `frontend/src/utils/turnTree.ts`
  - `frontend/src/components/chat/hooks/useProseEditActions.ts`, `frontend/src/components/chat/hooks/useProseVarietyAutoState.ts`
  - `frontend/src/components/chat/ContextHealthZoneBar.tsx` (`ContextHealthModal.tsx` untouched — 0 LOC added)
  - `frontend/src/components/chat/turnCard/TurnProseEditor.tsx`, `frontend/src/components/chat/TurnCard.tsx`, `frontend/src/components/chat/turnCard/TurnFooterBar.tsx`
  - `frontend/src/components/chat/proseDiagnostics/ProseReplacePanel.tsx`, `frontend/src/components/chat/proseDiagnostics/proseReplaceHelpers.ts`
  - `frontend/src/components/chat/ContextHealthProseTab.tsx`, `frontend/src/components/chat/stage/ChatTurnFeed.tsx`, `frontend/src/components/ChatStage.tsx`
  - `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (+ `backend/app/reference/game_mechanics_catalog.json`)
  - `frontend/src/styles/04h-prose-tweak-and-replace.css`, `frontend/src/styles.css`

---

## 1. Problem Statement

Even with engine-native Actor Prose Samplers (`0.98.0`) and statistical Slop Diagnostics + ephemeral `@narrator:` hints (`0.99.0`), recurring phrases and verbal tics already sitting inside Zone 3 working memory cause LLMs to self-imitate their own recent prose. Players currently have no way to:
1. Polish a single turn's `raw_prose` in place (fixing a pronoun slip, trimming a cliché, smoothing awkward phrasing) without burning a full swipe/regeneration or discarding Phase 5 state.
2. Scrub a stubborn recurring phrase across the active branch's recent unchaptered prose in a controlled, previewed pass—without touching closed chapters or other branches.

---

## 2. Goals & Non-Goals

### Goals
1. **Per-Turn Inline `Tweak`:** Allow players to edit an eligible turn's canonical `raw_prose` inline directly inside `TurnCard`, triggered by a `Tweak` button in `TurnFooterBar`, with permanent one-click **Revert** backed by lazily populated `turn_nodes.original_raw_prose`.
2. **Scoped Mass Search & Replace (`Prose Variety` Tab):** Embed a literal search/replace tool inside **Context Health → Prose Variety**, with one-click **`Replace…`** pre-fill from detected repeated phrases, mannerism variants, and sentence openers.
3. **Closed-Chapter Immutability:** Strictly forbid editing or mass-replacing any turn covered by a closed chapter span (`campaign_chapters`) on **any** branch in the campaign—enforced on the backend (all branches, inclusive span) and mirrored on the frontend (active-branch closed chapters).
4. **Working-Memory-First Scoping:** Default Mass Replace to `(active_branch[-wm_limit:]) \ excluded`, where `wm_limit = resolve_effective_models(current_user.id).working_memory_turns` (`backend/app/dependencies.py:185`, matching Zone 3 slicing in `backend/app/engine/context/assembler.py:226`), with an explicit toggle for **All unchaptered turns on active branch**. Execute preview and apply server-side so lazy-loaded unchaptered turns are never missed.
5. **Fog-of-War & Slim-Bundle Safety:** Return lightweight `TurnProsePatchRecord` deltas (never raw unmasked `TurnNodeRecord` payloads) so client-side slim projections, POV views, and Fog-of-War redactions stay strictly intact.
6. **Derived-Store Consistency & Zero LLM Calls:** Synchronously rebuild and re-embed `turn_verbatim` vector rows for modified turns so Zone 4 RAG recall never resurrects scrubbed tics, and refresh `ProseVarietySummary` + `ContextHealthProseTab` diagnostics immediately—with zero LLM calls and zero Phase 5 re-execution.
7. **Reversible Edits & Dry-Run Control:** Require a dry-run diff preview with per-turn checkboxes and inline per-turn override editing before batch apply, plus one-click in-session **Undo** restoring each touched turn's exact pre-batch `(raw_prose, original_raw_prose)` snapshot.

### Non-Goals
- Re-running Phase 5 (CARE affect, inventory, clerk memories, world snapshots, or `episodic_chunks` never update on prose edits).
- Editing prose inside closed chapters (users edit closed chapter `novel_prose` via the Chapter Markdown Editor).
- Exposing raw user-supplied regex on the server (ReDoS/syntax-breakage hazard).
- Editing cached POV Replay projections (`turn_pov_views.pov_prose`) directly (always edit canonical `turn_nodes.raw_prose`).
- Editing synthetic waypoint turns (`__arrival__`, `__fast_travel__`), turns currently streaming, or turns with `phase5_pending === true` in `telemetry_json`.
- Mutating inactive branches except where an unchaptered turn is intentionally shared as an ancestor across branches (explicitly warned before save/apply).

---

## 3. Eligibility, Immutability & Branching Contracts

| Turn Kind / State | Single-Turn `Tweak` | Mass Search & Replace | Behavior / Enforcement |
| :--- | :--- | :--- | :--- |
| Turn inside closed chapter on **active branch** | **Hidden / Locked** (`409` on backend) | **Excluded** (`skipped_closed_chapter_count`) | Frontend uses `isInsideClosedChapter`; backend enforces inclusive `[start_turn_id, end_turn_id]` span across all timelines. |
| Turn inside closed chapter on **another branch** | **Blocked on Save** (`409`) | **Excluded** (`skipped_closed_chapter_count`) | Avoids extra `/state` query overhead on every load; server rejects with curated message: *"This turn is inside a closed chapter on another timeline and cannot be edited."* surfaced inline in `TurnProseEditor`. |
| Root turn (`depth_index === 0`), unchaptered | **Allowed** | **Allowed** | Eligible when not covered by any closed chapter span. |
| Synthetic turns (`__arrival__`, `__fast_travel__`) | **Blocked** (`400`) | **Excluded** (`skipped_synthetic_count`) | Filtered by `SYNTHETIC_WAYPOINT_ACTORS`. |
| Streaming / `phase5_pending === true` | **Blocked** (`409`) | **Excluded** (`skipped_pending_count`) | Determined by parsing `turn_nodes.telemetry_json` (`TurnTelemetry.phase5_pending`, not a standalone SQL column). |
| Unchaptered shared branch ancestor | **Allowed with warning** | **Allowed with warning** | Client computes `sharedBranchCount` via `countTurnDescendantBranches(bundle.turn_tree, turn.id)` so `TurnProseEditor` shows the amber warning **before** Save. |
| Rewritten POV Replay view (`isRewrittenView === true`) | **Disabled in UI** | Canonical `raw_prose` only | Tooltip: *"Switch to canonical view or original POV to edit prose"*. Canonical edits naturally invalidate cached POV views via `compute_pov_view_source_hash`. |
| Empty / whitespace-only resulting prose | **Rejected** (`422`) | **Flagged & disabled** (`would_become_empty`) | Backend rejects empty trimmed prose on single edit and batch apply; preview keeps offending turns unchecked/disabled until edited inline. |

**Prose Hygiene (`app.services.prose_replace.normalize_manual_prose`):** Run in the **router layer** (`prose_edit_routes.py`, respecting `tach.toml` so `app.db` never imports `app.services`). Converts `\r\n`/`\r` → `\n`, strips NUL and non-printable control characters excluding `\n`/`\t`, and trims outer leading/trailing whitespace without altering intentional Markdown (`*italics*`, quotes, paragraph breaks `\n\n`) or comparison operators (`<`, `>`). Repository layer keeps only a defensive stdlib non-empty check.

---

## 4. Data Model, Migration & `.zcc` Export Contract

### 4.1 SQLite Migration (`m0020_turn_original_raw_prose.py`)
- `version="0020_turn_original_raw_prose"`, `name="turn_original_raw_prose"`, `transactional=True`.
- Idempotent `ALTER TABLE turn_nodes ADD COLUMN original_raw_prose TEXT NULL` (matching `m0019_item_directives.py`).
- Update `backend/app/db/schema.sql` `turn_nodes` definition to include `original_raw_prose TEXT NULL`.

### 4.2 `original_raw_prose` Lifecycle Semantics
- **Freshly generated turns:** `original_raw_prose = NULL`.
- **First edit (single `Tweak` or Mass Replace) where `new_prose != current_raw_prose`:** preserve `original_raw_prose = current_raw_prose` when `original_raw_prose IS NULL`.
- **Subsequent edit restoring text identical to `original_raw_prose`:** clear `original_raw_prose = NULL` (turn is no longer marked edited).
- **Single-turn Revert:** set `raw_prose = original_raw_prose` and `original_raw_prose = NULL`.
- **Batch Undo (`POST .../prose-replace/undo`):** restore every turn in the batch to its exact pre-batch `(raw_prose, original_raw_prose)` snapshot (preserving any manual tweak that existed prior to the batch).

### 4.3 Schemas, Slim Projections & `.zcc` Round-Trip
- Add `original_raw_prose: str | None = None` to `TurnNodeRecord` (`backend/app/schemas/turn/records_and_requests.py`) and `original_raw_prose?: string | null` to frontend `TurnNodeRecord` (`frontend/src/types/turn.ts`).
- `slim_bundle.py` uses `SELECT t.*` and `slim_turn_node` uses `turn.model_copy`, so `original_raw_prose` flows automatically with **0 code edits** in `slim_bundle.py` once `props_and_hydration.py._row_to_turn_node` hydrates it (1 line).
- Define lightweight patch DTO `TurnProsePatchRecord`:
  ```python
  class TurnProsePatchRecord(BaseModel):
      turn_id: str
      campaign_id: str
      depth_index: int
      raw_prose: str
      original_raw_prose: str | None = None
      raw_prose_preview: str = ""
  ```
  `raw_prose_preview` is computed using the existing truncation length (`220` chars, matching `slim_bundle.py:254`).
- `.zcc` campaign export/import:
  - `backend/app/services/zcc/campaign_export.py` already runs `SELECT * FROM turn_nodes` (**0 code edits** needed; verify in tests).
  - `backend/app/services/zcc/campaign_ingest_structure.py` inserts `original_raw_prose` using `t.get("original_raw_prose")` (defaulting to `None` for older `.zcc` archives lacking the column).

---

## 5. Derived-Index Sync (`turn_verbatim`)

On single-turn edit, single-turn revert, mass-replace apply, and mass-replace undo:
1. Call `reindex_turn_verbatim_entries(repo._connect, vs_module._resolve_batch_embeddings, campaign_id=campaign_id, turn_ids=modified_ids)` placed in `backend/app/db/vector_backfill.py` (keeping `vector_store.py` at 0 LOC added and preserving `vs_module.embed_text` monkeypatch seams).
2. Inside `backend/app/db/turn_verbatim.py`, share participant-map and `_parse_verbatim_turn_metadata` logic between `collect_missing_turn_verbatim_rows` and a new `collect_turn_verbatim_rows_for_turn_ids(conn, *, campaign_id, turn_ids)` helper.
3. Delete existing `turn_verbatim` vector rows for the modified `turn_id`(s) (`source_type = 'turn_verbatim'`, `campaign_id = ?`, `anchor_turn_id IN (...)`, also matching `extract_turn_id_from_vector_entry_id` prefixes `turn_`, `turn_priv_`, `turn_remote_`), then embed and insert the freshly built whisper-/remote-comms-safe specs in batch.
4. **Resilience rule:** If embedding generation fails or is temporarily unavailable (e.g., offline model), keep the committed SQLite `turn_nodes` prose update intact, log a sanitized warning, and return `verbatim_reindexed: false` rather than rolling back or leaking raw exception details.
5. **Untouched stores:** `episodic_chunks`, `character_states`, `world_state_snapshots`, `lore_nodes`, and `campaign_chapters` are never modified.
6. **Live Diagnostics Summary:** Recompute `prose_variety_summary: ProseVarietySummary | None` via `build_prose_variety_summary(repo.get_campaign_state_bundle_slim(campaign_id, owner_id=current_user.id))` (from `app.services.prose_auto_guidance`) — **not** `attach_prose_variety_summary`, which returns a full `CampaignStateBundle`.

---

## 6. Backend API Contracts (`backend/app/routers/campaign_routes/prose_edit_routes.py`)

All routes require `get_current_user` and verify campaign ownership (`404` on missing or foreign-owned campaign/turn). Static curated error messages only (no raw `str(exc)` leakage).

### 6.1 `PATCH /api/campaigns/{campaign_id}/turns/{turn_id}/prose`
- **Request (`TurnProseUpdateRequest`):** `{ raw_prose: str }`.
- **Guards:** Router calls `normalize_manual_prose(req.raw_prose)` → `422` if empty. `404` missing campaign/turn; `400` synthetic turn; `409` turn inside any closed chapter across all branches (curated message distinguishing active vs other timeline) or `phase5_pending`.
- **Response (`TurnProseEditResponse`):** `{ turn: TurnProsePatchRecord, prose_variety_summary: ProseVarietySummary | None, shared_branch_warning: str | None, verbatim_reindexed: bool }`.

### 6.2 `POST /api/campaigns/{campaign_id}/turns/{turn_id}/prose/revert`
- **Guards:** `404` missing campaign/turn; `409` turn inside any closed chapter or `phase5_pending`; `400` if `original_raw_prose IS NULL`.
- **Response (`TurnProseEditResponse`):** updated `turn: TurnProsePatchRecord` (`original_raw_prose = None`), refreshed `prose_variety_summary`, `verbatim_reindexed`.

### 6.3 `POST /api/campaigns/{campaign_id}/prose-replace/preview`
- **Request (`ProseReplacePreviewRequest`):**
  - `search_text: str` (`min_length=1`, `max_length=200`)
  - `replace_text: str = ""` (`max_length=500`)
  - `scope: Literal["working_memory", "all_unchaptered"] = "working_memory"`
  - `leaf_turn_id: str | None = None`
  - `whole_word: bool = False`
  - `case_sensitive: bool = False`
  - `preserve_case: bool = True`
- **Behavior:** Server-side read-only dry-run over the active branch (walking `parent_turn_id` from `leaf_turn_id` or `active_leaf_turn_id`, including lazy-loaded turns outside the UI window).
  - Resolves `wm_limit = resolve_effective_models(current_user.id).working_memory_turns`.
  - When `scope == "working_memory"`, slices `branch_turns[-wm_limit:]` (matching `assembler.py:226`); when `scope == "all_unchaptered"`, inspects the full `branch_turns`.
  - Excludes closed-chapter turns (across all branches), synthetic turns, and `phase5_pending` turns, returning accurate skip counts for each.
- **Response (`ProseReplacePreviewResponse`):**
  - `scope`, `working_memory_turns_limit`
  - `scanned_turn_count`, `skipped_closed_chapter_count`, `skipped_synthetic_count`, `skipped_pending_count`, `total_match_count`
  - `matches: list[ProseReplacePreviewTurn]`, each containing:
    - `turn_id`, `depth_index`, `actor_name`, `match_count`
    - `current_raw_prose`, `proposed_raw_prose`
    - `snippets: list[ProseReplaceDiffSnippet]` (`before_prefix`, `before_match`, `before_suffix`, `after_match`)
    - `would_become_empty: bool`
    - `shared_branch_warning: str | None`
    - `already_edited: bool`

### 6.4 `POST /api/campaigns/{campaign_id}/prose-replace/apply`
- **Request (`ProseReplaceApplyRequest`):**
  - `edits: list[ProseReplaceTurnEditItem]` (`1..200` items), each `{ turn_id: str, expected_current_prose: str, new_prose: str }`.
- **Behavior:** Router normalizes every `new_prose` via `normalize_manual_prose` (`422` if any item becomes empty). Executes atomically in a single SQLite transaction:
  - Validates every `turn_id` belongs to campaign, is non-synthetic, not `phase5_pending`, not in any closed chapter across any branch (`409`).
  - Checks `current_raw_prose == expected_current_prose` for optimistic concurrency (`409` if stale, rolling back the whole transaction).
  - Updates `raw_prose` and maintains `original_raw_prose` per §4.2.
  - Captures pre-batch `undo_snapshot: list[ProseReplaceUndoItem]` (`turn_id`, `previous_raw_prose`, `previous_original_raw_prose`).
  - Re-indexes `turn_verbatim` for modified turns after commit.
- **Response (`ProseReplaceApplyResponse`):** `{ updated_turns: list[TurnProsePatchRecord], undo_snapshot: list[ProseReplaceUndoItem], applied_count: int, verbatim_reindexed: bool, prose_variety_summary: ProseVarietySummary | None }`.

### 6.5 `POST /api/campaigns/{campaign_id}/prose-replace/undo`
- **Request (`ProseReplaceUndoRequest`):** `{ items: list[ProseReplaceUndoItem] }` (`1..200` items).
- **Behavior:** Atomically restores each turn's `(raw_prose, original_raw_prose)` after verifying campaign ownership, non-closed-chapter lock (`409`), and non-`phase5_pending` (`409`). Re-indexes `turn_verbatim` for restored turns.
- **Response (`ProseReplaceUndoResponse`):** `{ updated_turns: list[TurnProsePatchRecord], restored_count: int, verbatim_reindexed: bool, prose_variety_summary: ProseVarietySummary | None }`.

---

## 7. Pure Literal Matching Algorithm (`backend/app/services/prose_replace.py`)

Pure Python, zero user regex, zero `py/polynomial-redos` risk, strictly linear `.find()` loop:
- `search_text` length bounded to `1..200`, `replace_text` to `0..500`, full unchaptered prose processed with no silent truncation.
- **Unicode-safe case folding:** When `case_sensitive=False`, build a per-character case-folded string and parallel original-index offset map so `[start, end)` slices always align accurately back to the original string (even for characters whose `.lower()` expands length, e.g., `'İ'`).
- **Whole word (`whole_word=True`):** Accept match span `[start, end)` only if adjacent characters immediately before `start` and after `end` are not word characters (`isalnum()` or `'`).
- **Preserve capitalization (`preserve_case=True` and `not case_sensitive` and `replace_text != ""`):**
  - Matched slice is ALL CAPS (and has `>= 1` alpha char) → `replace_text.upper()`.
  - Matched slice is Title Case (`>= 2` words and every alpha word starts uppercase) → `replace_text` with each word capitalized.
  - Matched slice starts uppercase → capitalize first alpha character of `replace_text`.
  - Otherwise → `replace_text` verbatim.
- **Empty replacement cleanup (`replace_text == ""`):** On lines containing a deletion, collapse consecutive horizontal spaces (`"  "` → `" "`), trim stray leading space before punctuation (`,`, `.`, `;`, `:`, `!`, `?`), and trim leading/trailing horizontal spaces per modified line without collapsing paragraph newlines (`\n\n`). Flag `would_become_empty = True` if the final trimmed prose is empty.
- **Diff snippets:** Up to 3 compact snippets per turn (`~40` chars prefix/suffix context around each match).

---

## 8. Frontend UX Contracts

### 8.1 Bundle Patching & State Ownership
- Add pure helper `patchTurnProseEditsInBundle(prev, updates, proseVarietySummary?)` in `frontend/src/utils/turnDelta.ts` (next to `patchTurnBookmarkInBundle`).
  - Patches **only** `raw_prose` and `original_raw_prose` on matching turns in `active_branch_turns` and `all_turn_nodes` (preserving `is_slim`, `speaker_display`, `recalled_items_count`, and Fog-of-War masked `character_states`).
  - Patches `raw_prose_preview` on matching `turn_tree` entries (including turns outside the loaded lazy window).
  - Updates `prose_variety_summary` when provided.
- Deliver via `ChatStage`'s existing `onCampaignBundleChange` prop (`AppAuthenticatedWorkspace.tsx:355` → `setBundle`).
- Expose `bumpDiagnosticsRefreshNonce` from `useProseVarietyAutoState.ts` and call it after every single-turn `Tweak`, `Revert`, `Apply`, and `Undo` so `ContextHealthProseTab` re-fetches immediately.

### 8.2 Per-Turn Inline `Tweak` (`TurnFooterBar.tsx` + `TurnProseEditor.tsx`)
- In `TurnFooterBar`:
  - Show **`Tweak`** button (subtle pencil icon) on non-synthetic turns that are not inside an active-branch closed chapter (`!isInsideClosedChapter`).
  - Disable `Tweak` while busy/streaming/`phase5_pending`, or when viewing a rewritten POV Replay card (`povDisplay.isRewrittenView`), with clear descriptive tooltips.
  - Disambiguate the existing last-turn user-message button label/tooltip from `"Edit"` to **`"Edit Prompt"`** whenever `Tweak` is shown.
- On edited turns (`Boolean(turn.original_raw_prose)`):
  - Show a compact **`Edited`** pill in the turn metadata row with a quick **Revert** action.
- Clicking **`Tweak`** swaps `.prose-body` inline for `<TurnProseEditor>`:
  - **Mutual exclusion & cleanup:** Opening `Tweak` cancels active composer `Edit Prompt` (`onCancelEdit()`), and starting `Edit Prompt` closes active `Tweak`. Switching campaigns or checking out a different active leaf resets `tweakingTurnId`. Switching back to a rewritten POV Replay view (`povDisplay.isRewrittenView`) closes `Tweak` on that card.
  - Auto-growing `<textarea>` seeded with canonical `turn.raw_prose`.
  - Keyboard shortcuts: **`Ctrl/Cmd+Enter`** to Save, **`Esc`** to Cancel (`stopPropagation()` so global shortcuts never fire).
  - Footer controls: **`Save`**, **`Cancel`**, and **`Revert to Original`** (when `original_raw_prose` is present).
  - Persistent concise inline note: *"Edits prose only — mood, inventory, and world state stay unchanged."*
  - Pre-save inline amber warning when `sharedBranchCount > 1` (via `countTurnDescendantBranches(bundle.turn_tree, turn.id)`): *"Shared with N branches — this edit updates all of them."*
  - Inline validation error if trimmed prose is empty, and clean API error surfacing (including cross-branch closed-chapter `409`).

### 8.3 Scoped Mass Search & Replace (`ContextHealthProseTab.tsx` + `ProseReplacePanel.tsx`)
- Pass config via optional `proseReplace?: ProseReplaceModalConfig` on `ProseVarietyAutoModalConfig` (`ContextHealthZoneBar.tsx`) — **0 LOC added** to `ContextHealthModal.tsx`.
- Integrated collapsible/expandable **`Find & Replace`** section inside **Context Health → Prose Variety** (one click from header `ProseVarietyPill`).
- Always pass `ContextHealthProseTab`'s active `leafTurnId` into `POST .../prose-replace/preview` so Mass Replace operates on the same branch leaf being inspected in `Prose Variety`.
- **One-click pre-fill from diagnostics:**
  - Each `repeated_phrases` row gets a **`Replace…`** button pre-filling `search_text = item.phrase`.
  - Each `mannerism_hits` row gets a **`Replace…`** button (with variant chips when `matched_variants.length > 1` so users can switch between observed forms).
  - Each `sentence_openers` row gets a **`Replace…`** button pre-filling `search_text = item.opener`.
  - Pre-filling expands `ProseReplacePanel`, scrolls it into view, and focuses the replacement input.
- **Controls:**
  - `Search for` (literal text, `1..200` chars) & `Replace with` (`0..500` chars).
  - Scope toggle: **`Working memory (unchaptered)`** (default) vs **`All unchaptered turns on active branch`**.
  - Matching toggles: **`Whole word`**, **`Case-sensitive`**, **`Preserve capitalization`**.
  - **`Preview matches`** button triggers `POST .../prose-replace/preview`.
- **Mandatory Dry-Run Preview & Inline Overrides:**
  - Summary banner showing `M` matches across `K` turns, plus explicit skip counts (e.g., *"7 turns skipped in closed chapters"*).
  - Per-turn card with include checkbox (unchecked and disabled when `would_become_empty`), turn `#depth`, speaker name, match count, optional `Edited` / `Shared branch` badges, before/after diff snippets (`-` rose / `+` emerald), and **`Edit inline`** toggle revealing a `<textarea>` seeded with `proposed_raw_prose`.
  - **`Apply (N turns)`** sends only checked turns with their current `new_prose` (either `proposed_raw_prose` or inline override).
- **Post-Apply Feedback & In-Session Undo:**
  - Applies `patchTurnProseEditsInBundle` immediately and calls `bumpDiagnosticsRefreshNonce()`.
  - Displays a persistent in-session banner: **`Replaced in N turns`** with one-click **`Undo last replace`** (`POST .../prose-replace/undo`).
  - Clears `lastReplaceUndoSnapshot` on campaign switch.
