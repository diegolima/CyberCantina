---
feature: lazy-campaign-turns
target_version: 0.125.0
document_type: review
status: completed
last_updated: 2026-12-12
---

# Pre-Implementation Architectural Review
## Lazy-Loaded Campaign Chapters, Windowed Turns & Slim Bundle Hydration

**Companion Docs:** [FRD.md](./FRD.md) · [PLAN.md](./PLAN.md)

---

## Settled Decisions (from `/grill-me` Design Interview, 2026-12-12)

| # | Decision | Settled Outcome |
|---|---|---|
| D1 | **Optimization Scope** | Full 3-layer reduction: lazy-load collapsed chapter turns + replace `all_turn_nodes` with lightweight `turn_tree` index + slim historical inspection payloads on demand. |
| D2 | **Chapter Memory Lifecycle** | Evict on collapse — drop a chapter's loaded turns from React state immediately upon collapsing; allow multiple chapters to stay expanded if intentionally left open. |
| D3 | **Unchaptered Window** | Responsive default window: **15 unchaptered turns on mobile** / **25 on desktop**, with a `"Load earlier turns (N hidden)"` batch loader above them. |
| D4 | **Deep-Link / Jump-to-Turn** | Auto-fetch and expand on jump — jumping from Bookmarks, Major Events, or Branch Graph fetches the containing chapter (or expands the unchaptered window), expands it, and scrolls/highlights the target turn. |
| D5 | **Chapter `novel_prose`** | Lazy-load `novel_prose` too — omit from slim `CampaignStateBundle.chapters` and SSE `CampaignTurnDelta.chapters`; fetch on demand in Story reader and Markdown export. |
| D6 | **Visual Fidelity & Render Hygiene** | Zero visual compromises on mobile or desktop (`ThemePaneBackdrop` and portraits preserved); add lazy image decoding, `TurnCard` memoization, and skip `renderTurnItem` for collapsed chapters. |

---

## Architectural Traps, Edge Cases & Planned Mitigations

### Trap 1 — Zero-Headroom Code-Size Budgets (`scripts/code_budget_baseline.json`), `tach.toml` & `.dependency-cruiser.cjs`
- **Trap:** Several core files in the target path sit at **0 net LOC headroom** or very close to the 800-LOC ceiling, and `.dependency-cruiser.cjs` enforces strict layer bans (`no-api-upward`: `src/api/` cannot import `src/utils/`; `no-hooks-to-components`: `src/hooks/` cannot import `src/components/`):
  - **Grandfathered (0 headroom):** `backend/app/routers/campaign_routes/crud_and_state.py` (**1166/1166**), `frontend/src/hooks/useCampaignTurnActions.ts` (**863/863**), `frontend/src/components/chat/ContextHealthModal.tsx` (**954/954**), `frontend/src/components/story/StoryChaptersTab.tsx` (**905/905**).
  - **Near 800 LOC:** `backend/app/routers/campaign_routes/chapter_routes.py` (**732**), `frontend/src/components/ChatStage.tsx` (**771**), `frontend/src/components/LiveInspector.tsx` (**760**).
- **Mitigation:**
  - Execute concrete Phase 0 extractions before editing grandfathered files (freeing `>= 20` LOC in `useCampaignTurnActions.ts`, `>= 25` LOC in `StoryChaptersTab.tsx`, keeping `ContextHealthModal.tsx` and `crud_and_state.py` `<=` baseline).
  - Place substantial new code in dedicated modules:
    - Backend: `backend/app/schemas/turn/slim_bundle.py`, `backend/app/db/repos/turns/slim_bundle.py`, `backend/app/routers/campaign_routes/lazy_turns_routes.py`.
    - Frontend: `frontend/src/utils/turnTree.ts`, `frontend/src/hooks/useCampaignLazyTurns.ts`, `frontend/src/components/chat/hooks/useLazyTurnInspection.ts`, `frontend/src/components/story/useLazyChapterProse.ts`, `frontend/src/components/world/codexCharacter/useLazyBondHistory.ts`.
  - Keep `MOBILE_MAX_WIDTH = 820`, `MOBILE_UNCHAPTERED_LIMIT = 15`, `DESKTOP_UNCHAPTERED_LIMIT = 25` in leaf `frontend/src/types/turn.ts` (so `src/api/client.ts` does not violate `no-api-upward`), guard `typeof window !== "undefined"` for Node-only Vitest, and place `findChapterForTurnIdInTree` in `src/utils/turnTree.ts` (so `src/hooks/useCampaignLazyTurns.ts` does not violate `no-hooks-to-components`).
  - Verify with `tach check`, `npm --prefix frontend run arch:check`, `check_code_budgets.py --check`, and clean-room `tsc`.

### Trap 2 — FastAPI `APIRoute` vs. Response Serialization, Nested Bundles, SSE & Internal Backend Callers
- **Trap:**
  1. `repo.get_campaign_state_bundle` is called by internal engines (`gm_talk/context_builder.py`, `gm_codex.py`, `gm_talk/mentions.py`, `prose_diagnostics_routes.py`, `db/subrepos/chapters.py`) — using a global `ContextVar` inside `repo.get_campaign_state_bundle` would break them.
  2. Standard `APIRoute.get_route_handler()` wraps the endpoint *after* FastAPI has already serialized the Pydantic return value to JSON bytes, so it cannot project Python models cheaply.
  3. Several routes return **nested** bundles (`ChapterCreateResponse.bundle` in `chapter_routes.py:84`, `CampaignWorldLoreEntryUpsertResponse.bundle` in `schemas_and_gate.py:339`, `{"bundle": ...}` in `gm_routes.py:733`), and SSE streams emit `CampaignTurnDelta` (`phase5_dispatch.py:173`) and `chapter_done` (`chapter_routes.py:451,580`).
- **Mitigation:**
  - Read `X-Cantina-Bundle-Mode` and `X-Cantina-Unchaptered-Limit` in `backend/app/main.py` HTTP middleware into `slim_bundle_request_context: ContextVar[SlimBundleOptions | None]` (mirrored from `relay_tab_context`).
  - Subclass `APIRoute` on `campaigns_router` overriding route wrapping *around `dependant.call` / endpoint function before `serialize_response`* (or decorate campaign response projection via `project_campaign_response_for_request`) to project:
    - Top-level `CampaignStateBundle` returns;
    - Nested `ChapterCreateResponse.bundle` (keeping `.chapter` full with `novel_prose`), `CampaignWorldLoreEntryUpsertResponse.bundle`, and `dict["bundle"]` in `gm_routes.py`.
  - Explicitly project SSE payloads in `phase5_dispatch.py` (`state_delta.chapters` slimmed when slim context is active) and `chapter_routes.py` (`done` emits slim `"bundle"` AND full `"chapter"`).
  - In `GET /api/campaigns/{id}/state` (`crud_and_state.py`), branch on `slim_bundle_request_context.get()` to call `repo.get_slim_campaign_state_bundle(...)` directly (fast SQL path without hydrating historical turns).

### Trap 3 — `TurnNodeRecord.character_state` Nullability Under Pydantic v2, `pyright` & `tsc`
- **Trap:** `TurnNodeRecord.character_state` is currently non-optional (`CharacterStateSnapshot` in `records_and_requests.py:68` and `frontend/src/types/turn.ts`). Slimming older turns by stripping `character_state` would fail Pydantic validation and TypeScript compilation unless widened.
- **Mitigation:** Widen `TurnNodeRecord.character_state: CharacterStateSnapshot | None = None` (`character_state?: CharacterStateSnapshot | null` in TS), update null-sensitive consumers (`useCampaignTurnActions.ts:279` fallback to `prev.current_character_state`, `TurnCard.tsx:274` optional chain + `speaker_display`, `relationalHistory.ts:81`, `bundles.py`, `props_and_hydration.py`), and verify via `pyright` and clean-room `tsc`.

### Trap 4 — `LiveInspector` Previous-Turn Diff When Only 1 Unchaptered Turn Exists
- **Trap:** `LiveInspector.tsx:264-275` compares `leafTurn` against `prevTurn = turns[turns.length - 2]` for mood-shift highlights. When only 1 unchaptered turn exists after closing a chapter, `active_branch_turns` has length 1.
- **Mitigation:** Keep the latest **2** active-branch turns un-slimmed (`is_slim=False`), and always populate `bundle.previous_turn_character_states` (from `branch_turns[-2].character_states` on the backend) so `LiveInspector` diffs remain accurate even immediately after closing a chapter.

### Trap 5 — `TurnCard` Speaker Portraits/Demeanor, `TurnPreTurnBadges` & `TurnProseModelPill` on Slimmed Turns
- **Trap:** `TurnCard.tsx:272-330` reads `active_emotion`, `outward_demeanor`, and `mood_label` from `turn.character_states[actorId]`; `TurnProseModelPill.tsx:51,88` reads `getProseCallTelemetry(turn.telemetry)` and `computeTurnTotalCostUsd(turn.telemetry)` (summing across all 4 phases); `TurnPreTurnBadges.tsx:160` reads `turn.recalled_items.length`.
- **Mitigation:** Populate `turn.speaker_display`, `turn.recalled_items_count`, and retain a minimal 1-call `phase4_prose` telemetry entry + precomputed `telemetry.total_cost_usd` & `telemetry.paid_call_count` + `overall_status` when slimming a turn. Update `TurnCard`, `TurnPreTurnBadges`, `TurnProseModelPill`, and `computeTurnTotalCostUsd` (`proseTelemetryHelpers.ts`) to prefer those compact fields with fallback to the full fields.

### Trap 6 — `applyPhase5TurnDelta`, `onTurnSaved` & Bookmark Patching Across `turn_tree` + Expanded Chapters
- **Trap:** `useCampaignTurnActions.ts:250-286` (`onTurnSaved`) and `turnDelta.ts` (`applyPhase5TurnDelta`) append to `all_turn_nodes` and reconstruct branches via `buildBranchChain(all_turn_nodes, finalTurn)`. Additionally, `handleUpdateTurnBookmark` (`useCampaignTurnActions.ts:771-772`) only patches `active_branch_turns` / `all_turn_nodes`, missing expanded chapter turns in `useCampaignLazyTurns` and `turn_tree`.
- **Mitigation:**
  - Extract `applyProvisionalTurnSaved`, `applyPhase5TurnDelta`, and `patchTurnBookmarkInBundle` into `frontend/src/utils/turnDelta.ts` so both provisional saves and Phase 5 completion keep `all_turn_nodes: []` in slim mode, upsert `TurnTreeNodeSummary` into `turn_tree`, append/update `active_branch_turns`, and client-slim turns older than the newest 2 (`slimTurnForFeed`).
  - Route bookmark/note updates through `useCampaignLazyTurns.patchLoadedTurn` so open expanded chapters stay in sync too.

### Trap 7 — Feed Segmentation, Chapter Pickers, Index-vs-Depth Mismatch & Hidden Turn Consumers
- **Trap:**
  1. `ChatTurnFeed.tsx:169,173` and `TurnCard.tsx:202` compare `turnIdx` / `turn.depth_index` to `bundle.active_branch_turns.length - 1`, which breaks whenever closed chapters or earlier unchaptered turns are omitted.
  2. `groupBranchTurnsByChapters` (`chapterHelpers.ts:34-87`) builds chapter segments by finding `start_turn_id..end_turn_id` inside `bundle.active_branch_turns` — in slim mode, closed-chapter turns are absent from `active_branch_turns`, so closed `ChapterCard`s would disappear completely unless fixed!
  3. All 5 chapter pickers (`getNextChapterStartTurn`, `getEligibleNewChapterEndTurns`, `getOpenChapterTurnSpan`, `getEligibleSplitAfterTurns`, `getEligibleBoundaryEndTurns`, `findChapterForTurnId`), `TurnSwipeSwitcher` (`buildSwipePreviewText` comparing truncated `user_message_preview`), `AddCampaignCharacterModal` (`computeContinuousStayInfo`), `ContextHealthModal.tsx:287` (`turnsCount`), and `CampaignCharacterStateTab` (`extractBondHistorySeries`) read full turn fields across the branch.
- **Mitigation:**
  - Compute `isLastTurn` and `defaultCogOpen` strictly by identity (`!isRoot && turn.id === lastTurnId`).
  - In `groupBranchTurnsByChapters`, when `bundle_mode === "slim"` (or `loadedChaptersById` is passed), emit `{ kind: "chapter", chapter, turns: loadedChaptersById[chapter.id] ?? [] }` directly from `bundle.chapters`, followed by the `"Load earlier turns"` bar and loaded unchaptered turns.
  - Define `TurnTreeNodeLike` in `frontend/src/utils/turnTree.ts`; update all chapter pickers, `TurnSwipeSwitcher` (via `swipe_group_key`), `computeContinuousStayInfo`, `ContextHealthModal.turnsCount`, `storyBookmarks.ts`, and `BranchGraph` to use `turn_tree`.
  - Add `GET /api/campaigns/{id}/characters/{character_id}/bond-history` for `CampaignCharacterStateTab` in slim mode.

### Trap 8 — Inspection Modals (`ClerkChangesModalView` & `CharacterChangesModalView`) Need Parent World + Character Snapshots
- **Trap:** `ClerkChangesModalView.tsx:51,65` reads `parentTurn.world_snapshot.world_timestamp` and `parentTurn.world_snapshot.active_location_id`, while `CharacterChangesModalView.tsx:41` reads `parentTurn.character_states[charId]`. For the first turn of a chapter or the oldest loaded unchaptered turn, `parentTurn` is not in memory (or is slimmed).
- **Mitigation:** `GET /api/campaigns/{id}/turns/{turn_id}/detail` returns `{ turn, parent_world_snapshot, parent_character_states, parent_character_state }` (all Player-Mode masked), and `AgentChangesModal` / `useLazyTurnInspection` passes those parent fields directly into `ClerkChangesModalView` and `CharacterChangesModalView`.

### Trap 9 — FastAPI Route Collision & Story Reader Prose Overwrite Race
- **Trap:**
  1. Registering `GET .../chapters/{chapter_id}` before `GET .../chapters/export-markdown` causes FastAPI to match `"export-markdown"` as `chapter_id` and return 404.
  2. In `StoryChaptersTab`, clicking **Edit** while `novel_prose` is still lazy-loading (`has_prose && !prose_loaded`) would open an empty editor and risk overwriting persisted prose.
- **Mitigation:**
  1. Register `/chapters/export-markdown` **before** `/chapters/{chapter_id}` in `lazy_turns_routes.py` (with an explicit pytest test).
  2. Gate the **Edit** button on `!(selectedChapter.has_prose && !isProseLoaded)` while loading, include full `"chapter"` in chapter SSE `done` and `POST /chapters`, and update `useLazyChapterProse` cache on manual `PATCH` saves.

### Trap 10 — Player Mode Security Masking, Async Races & Scroll Anchoring
- **Trap:**
  1. Lazy endpoints could leak unrevealed secret edges, hidden spawned props, or deleted media if they skip Player Mode masking.
  2. Rapid expand/collapse, branch checkout, or campaign switch can race in-flight chapter/window fetches.
  3. `"Load earlier turns"` prepending turns without scroll anchoring jumps the user's viewport to the top; `scrollTargetTurn` firing before async chapter fetch completes fails to scroll.
- **Mitigation:**
  1. Enforce `require_owned_campaign` and run `_filter_deleted_turn_media`, `_filter_turns_hidden_spawned_props`, and `_mask_secret_movement_for_branch` on every new endpoint (`chapters/{id}/turns`, `turns/window`, `turns/{id}/detail`, `chapters/{id}`, `chapters/export-markdown`, `bond-history`).
  2. Maintain per-chapter `AbortController`s + `(campaignId, activeLeafTurnId)` generation guard in `useCampaignLazyTurns`; abort & discard stale responses on collapse, checkout, or campaign change.
  3. Preserve scroll offset in `useLayoutEffect` (`scrollTop += nextScrollHeight - prevScrollHeight`) on unchaptered prepend; `await ensureTurnLoaded(targetId)` and run scroll-into-view after the target `[data-turn-id]` commits to DOM.
