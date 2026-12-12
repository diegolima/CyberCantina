---
feature: lazy-campaign-turns
target_version: 0.125.0
document_type: plan
status: completed
last_updated: 2026-12-12
---

# Implementation Plan — Lazy-Loaded Campaign Chapters, Windowed Turns & Slim Bundle Hydration

**Worktree:** `.worktrees/lazy-campaign-turns` · **Branch:** `feat/lazy-campaign-turns`
**Specs:** [FRD.md](./FRD.md) · [REVIEW.md](./REVIEW.md)

---

## Phase 0 — Zero-Headroom Extractions & Leaf Schema Contracts
Keep all grandfathered files (`crud_and_state.py`, `useCampaignTurnActions.ts`, `ContextHealthModal.tsx`, `StoryChaptersTab.tsx`) strictly `<=` their baseline LOC caps in `scripts/code_budget_baseline.json`:
- [x] **Concrete Headroom Extractions (before integration edits):**
  - `frontend/src/hooks/useCampaignTurnActions.ts` (`863/863`): extract `onTurnSaved` provisional bundle update (`applyProvisionalTurnSaved`) and bookmark patching (`patchTurnBookmarkInBundle`) into `frontend/src/utils/turnDelta.ts` (`>= 20` LOC freed).
  - `frontend/src/components/story/StoryChaptersTab.tsx` (`905/905`): extract markdown download handler and lazy chapter prose hydration into `frontend/src/components/story/useLazyChapterProse.ts` (`>= 25` LOC freed).
  - `frontend/src/components/chat/ContextHealthModal.tsx` (`954/954`): delegate lazy inspection-detail fetching to `frontend/src/components/chat/hooks/useLazyTurnInspection.ts` and move `turnsCount` computation into `contextHealthHelpers.ts` (`<= 0` net LOC).
  - `backend/app/routers/campaign_routes/crud_and_state.py` (`1166/1166`): keep `get_campaign_state` slim dispatch to a 2-line conditional or route through a helper in `schemas_and_gate.py` (`<= 0` net LOC).
- [x] **Backend Leaf Schemas (`backend/app/schemas/turn/slim_bundle.py`, `records_and_requests.py`, `telemetry.py`, `chapter.py`):**
  - Widen `TurnNodeRecord.character_state: CharacterStateSnapshot | None = None` (`FR-1`, `Trap 3`).
  - Add `TurnTreeNodeSummary`, `TurnSpeakerDisplay`, `CampaignTurnWindowMeta`, `ActiveBranchMajorEventRecord`, `ChapterTurnsResponse`, `UnchapteredTurnsWindowResponse`, `TurnInspectionDetailResponse`, `CharacterBondHistoryResponse`, and optional `bundle_mode`, `turn_tree`, `active_branch_major_events`, `turn_window`, `previous_turn_character_states` on `CampaignStateBundle`, plus `is_slim`, `speaker_display`, `recalled_items_count` on `TurnNodeRecord`.
  - Add optional `total_cost_usd: float | None = None` and `paid_call_count: int | None = None` on `TurnTelemetry`.
  - Add `prose_loaded: bool = True`, `has_prose: bool = False` on `CampaignChapterRecord` and `ChapterMarkdownExportResponse` in `backend/app/schemas/chapter.py`.
- [x] **Frontend Leaf Types (`frontend/src/types/turn.ts`, `telemetry.ts`, `chapter.ts`):**
  - Mirror all backend DTOs and widen `TurnNodeRecord.character_state?: CharacterStateSnapshot | null`.
  - Define `MOBILE_UNCHAPTERED_LIMIT = 15`, `DESKTOP_UNCHAPTERED_LIMIT = 25`, and `MOBILE_VIEWPORT_MAX_WIDTH = 820` in `frontend/src/types/turn.ts` (`no-api-upward` safe).
- [x] **Phase 0 Gate:** Run `check_code_budgets.py --check`, `tach check`, `pyright`, and clean-room `tsc`.

## Phase A — Backend Slim Bundle Projection, Fast State Load & Lazy Endpoints
- [x] **Request Context Middleware (`backend/app/main.py` & `backend/app/routers/campaign_routes/slim_context.py`):**
  - Define `slim_bundle_request_context: ContextVar[SlimBundleRequestOptions | None]` and parse `X-Cantina-Bundle-Mode` (`"slim"`) + `X-Cantina-Unchaptered-Limit` (clamped `[5, 200]`, default `25`) in HTTP middleware (mirroring `relay_tab_context`).
  - Subclass `APIRoute` on `campaigns_router` wrapping endpoint callables *before* `serialize_response` (Trap 2) to project top-level `CampaignStateBundle` returns as well as nested `.bundle` fields on `ChapterCreateResponse` (keeping `.chapter` full), `CampaignWorldLoreEntryUpsertResponse`, and `gm_routes.py` `{"bundle": ...}` dicts.
  - Project SSE `phase5_complete` (`turn_exec/phase5_dispatch.py`: slim `state_delta.chapters`) and chapter SSE `done` (`chapter_routes.py`: slim `bundle` + full `chapter`) using `slim_bundle_request_context.get()`.
  - Keep `repo.get_campaign_state_bundle` untouched for internal callers (`gm_talk`, `gm_codex`, `prose_diagnostics`, `chapters`) and non-slim callers.
- [x] **Repo Slim Projection & Fast SQL Load (`backend/app/db/repos/turns/slim_bundle.py`, wired in `bundles.py` & `props_and_hydration.py`):**
  - Update `_populate_turn_character_states` / hydration helpers to handle `character_state: None` cleanly when slimmed.
  - Implement `build_turn_tree_summary(turn, *, is_on_active_branch)` with server-side `swipe_group_key`, capped previews, location title, timestamp, notable summary, and `has_major_event`.
  - Implement `slim_turn_node(turn)` (sets `character_state=None`, `character_states={}`, `recalled_items=[]`, `recalled_items_count=len(...)`, `speaker_display=...`, retains `cognition`/`cognitions`, and keeps minimal `phase4_prose` call + precomputed `total_cost_usd` & `paid_call_count` + `overall_status` in `telemetry`).
  - Implement `slim_chapter_record(chapter)` (`novel_prose=""`, `prose_loaded=False`, `has_prose=bool(chapter.novel_prose.strip())`).
  - Implement `project_slim_campaign_state_bundle(bundle, *, unchaptered_limit)` and fast `get_slim_campaign_state_bundle(campaign_id, owner_id, unchaptered_limit)` (lightweight CTE `(id, parent_turn_id, depth_index)` for `valid_turn_ids`, `turn_tree`, `active_branch_major_events`, `previous_turn_character_states`, and hydrating full `character_states` only for the latest 2 unchaptered turns with Player Mode masking).
  - Implement `get_chapter_turns(...)`, `get_unchaptered_turns_window(...)` (`before_turn_id`, `limit`, `through_turn_id`), `get_turn_inspection_detail(...)` (returning masked full `turn`, `parent_world_snapshot`, `parent_character_states`, `parent_character_state`), `get_single_chapter(...)`, `export_chapters_markdown(...)`, and `get_character_bond_history(...)`.
- [x] **Lazy Endpoints (`backend/app/routers/campaign_routes/lazy_turns_routes.py`, registered in `campaign_routes/__init__.py`):**
  - Register `GET /api/campaigns/{campaign_id}/chapters/export-markdown` **before** `GET /api/campaigns/{campaign_id}/chapters/{chapter_id}` (Trap 9).
  - Register `GET /api/campaigns/{campaign_id}/chapters/{chapter_id}/turns`.
  - Register `GET /api/campaigns/{campaign_id}/turns/window`.
  - Register `GET /api/campaigns/{campaign_id}/turns/{turn_id}/detail`.
  - Register `GET /api/campaigns/{campaign_id}/characters/{character_id}/bond-history`.
  - Enforce `require_owned_campaign` and full Player Mode masking (`_filter_deleted_turn_media`, `_filter_turns_hidden_spawned_props`, `_mask_secret_movement_for_branch`) on all endpoints (Trap 10).
- [x] **Phase A Gate:** Run `ruff`, `pyright`, `tach check`, `check_code_budgets.py --check`, and backend tests for slim bundle sizes, route precedence, Player Mode masking, nested bundle routes, and backward compatibility.

## Phase B — Frontend API Headers, Turn-Tree Utilities & Lazy Turn Hook
- [x] **API Headers & Client Methods (`frontend/src/api/client.ts`, `campaigns.ts`, `chapters.ts`):**
  - Update `buildAuthHeaders` in `client.ts` to attach `X-Cantina-Bundle-Mode: slim` and `X-Cantina-Unchaptered-Limit` (`15` when `typeof window !== "undefined" && window.innerWidth <= MOBILE_VIEWPORT_MAX_WIDTH`, else `25`).
  - Add `getChapterTurns`, `getUnchapteredTurnsWindow`, `getTurnInspectionDetail`, `getCharacterBondHistory`, `getCampaignChapter`, and `exportCampaignChaptersMarkdown`.
- [x] **Turn-Tree Utilities (`frontend/src/utils/turnTree.ts`):**
  - Define `TurnTreeNodeLike` satisfied by both `TurnTreeNodeSummary` and `TurnNodeRecord`.
  - Provide `getTurnTreeNodes`, `getActiveBranchTreeNodes`, `getSwipeGroupKey`, `getTurnPreviewText`, `getTurnLocationLabel`, and `findChapterForTurnIdInTree` (pure utility, zero component imports so `src/hooks/` can import it safely).
  - Update `computeTurnTreeMeta` (`chatStageHelpers.ts`), `countVisibleTimelines`, `storyBookmarks.ts`, `BranchGraph` (`useBranchGraphViewport.ts`, `BranchGraphOverlays.tsx`, `BranchGraphTurnNodes.tsx`, `branchGraphDeleteHelpers.ts`), `chapterHelpers.ts` (all 5 chapter boundary/split/open-span helpers), `ChapterCreateModal.tsx`, `TurnSwipeSwitcher.tsx` (edit detection via `swipe_group_key`), and `computeContinuousStayInfo` (`midCampaignCharacter.ts` + `CampaignModalsHost.tsx:370`).
- [x] **Delta, Provisional Save & Lazy Chapter State (`frontend/src/utils/turnDelta.ts`, `useCampaignTurnActions.ts`, `useCampaignLazyTurns.ts`):**
  - Update `applyProvisionalTurnSaved`, `applyPhase5TurnDelta`, and `patchTurnBookmarkInBundle` in `turnDelta.ts` to keep `all_turn_nodes: []` in slim mode, upsert `turn_tree`, append/update `active_branch_turns`, and client-slim turns older than the newest 2 (`slimTurnForFeed`).
  - Implement `useCampaignLazyTurns.ts`:
    - Manage `expandedChapterIds`, `loadedChaptersById` (evict immediately on collapse + abort in-flight fetch), `chapterLoadingIds`, `chapterErrorsById`.
    - `loadEarlierUnchapteredTurns` (prepends window batch and updates `bundle.turn_window`).
    - `ensureTurnLoaded(turnId)` (expands & fetches containing chapter or `turns/window?through_turn_id=...`).
    - `patchLoadedTurn(turnId, updater)` (syncs bookmark/note edits into expanded chapter turns).
    - Reconcile/evict stale chapter turn slices when `bundle.chapters` spans change or `(campaign.id, active_leaf_turn_id)` changes (Trap 10).
- [x] **Phase B Gate:** Run `lint`, clean-room `tsc`, `arch:check`, and Vitest unit tests for `turnTree`, `turnDelta`, and `useCampaignLazyTurns`.

## Phase C — Chat Feed Lazy Chapters, Unchaptered Window & Render/Image Hygiene
- [x] **Chat Stage & Feed (`ChatStage.tsx`, `ChatTurnFeed.tsx`, `ChapterCard.tsx`, `chapterHelpers.ts`, `LiveInspector.tsx`):**
  - Update `groupBranchTurnsByChapters` to emit closed `{ kind: "chapter", chapter, turns: loadedChaptersById[chapter.id] ?? [] }` segments directly from `bundle.chapters` in slim mode, followed by the `"Load earlier turns (N hidden)"` bar (`bundle.turn_window?.has_more_earlier`) and loaded unchaptered turns.
  - Preserve scroll position via `useLayoutEffect` (`scrollTop += nextScrollHeight - prevScrollHeight`) when earlier unchaptered turns prepend into `turnFeedRef`.
  - Render inline loading spinner / retry button inside `ChapterCard` while expanding; evaluate `chapterTurns.map((item) => renderTurnItem(...))` **only** when `isExpanded` is `true`.
  - Update `LiveInspector.tsx` to fall back to `bundle.previous_turn_character_states` when `active_branch_turns.length < 2` (Trap 4).
- [x] **Turn Card, Badges, Model Pill & Image Hygiene (`TurnCard.tsx`, `TurnPreTurnBadges.tsx`, `TurnFooterBar.tsx`, `proseTelemetryHelpers.ts`, `ArrivalDescriptionCards.tsx`):**
  - Fix `isLastTurn` and `defaultCogOpen` (`ChatTurnFeed.tsx`, `TurnCard.tsx`, `useChatStageEffects.ts`) to match `turn.id === lastTurnId` instead of array index vs. `depth_index` (Trap 7).
  - Read `turn.speaker_display` in `TurnCard.tsx`, `turn.recalled_items_count` in `TurnPreTurnBadges.tsx`, and `telemetry.total_cost_usd` / `paid_call_count` in `computeTurnTotalCostUsd` (`proseTelemetryHelpers.ts`).
  - Guard `turn.character_state` optionality (`TurnCard.tsx`, `useCampaignTurnActions.ts`, `relationalHistory.ts`).
  - Wrap `TurnCard` in `React.memo` and add `loading="lazy" decoding="async"` on `TurnCard.tsx` and `ArrivalDescriptionCards.tsx` images.
- [x] **Phase C Gate:** Verify collapsed-chapter zero-`renderTurnItem` guard, evict-on-collapse DOM & state cleanup, scroll anchoring, and `LiveInspector` diffs.

## Phase D — On-Demand Inspection, Bond History, Lazy Story `novel_prose` & Jump-to-Turn
- [x] **On-Demand Turn Inspection (`useLazyTurnInspection.ts`, `TurnPreTurnBadges.tsx`, `AgentChangesModal.tsx`, `ContextHealthModal.tsx`):**
  - Fetch `getTurnInspectionDetail(campaignId, turnId)` on demand when expanding **Recalled Memories** on a slim turn, opening **Agent Changes** (`AgentChangesModal.tsx`), or opening **Context Health** (`ContextHealthModal.tsx`) for a slim turn; pass fetched `parent_world_snapshot` & `parent_character_states` to `ClerkChangesModalView` and `CharacterChangesModalView` (Trap 8).
  - Update `ContextHealthModal.tsx:287` `turnsCount` to use `getActiveBranchTreeNodes(bundle).length`.
  - Clear modal-local inspection detail state when closed/collapsed so memory does not accumulate.
- [x] **On-Demand Bond History (`useLazyBondHistory.ts`, `CampaignCharacterStateTab.tsx`):**
  - Fetch `getCharacterBondHistory(campaignId, characterId)` on demand in slim mode, keeping `extractBondHistorySeries(activeBranchTurns)` fallback for full mode/tests.
- [x] **Lazy Story Reader `novel_prose` & Major Events (`useLazyChapterProse.ts`, `StoryChaptersTab.tsx`, `StoryModal.tsx`, `storyMajorEvents.ts`):**
  - Fetch `getCampaignChapter` on demand when selecting a chapter; gate **Edit** while `has_prose && !prose_loaded` is still loading; update cache from `ChapterCreateResponse`, SSE `done` `chapter`, and `PATCH` saves; clear cache when `StoryModal` closes (Trap 9).
  - Wire `"Download All as Markdown"` to `exportCampaignChaptersMarkdown`.
  - Wire `storyMajorEvents.ts` to read `bundle.active_branch_major_events` when present.
- [x] **Seamless Jump-to-Turn (`useChatStageEffects.ts`, `useCampaignShellModals.ts`):**
  - Update `scrollTargetTurn` effect to `await ensureTurnLoaded(targetId)` (with cancellation), wait for `[data-turn-id]` mount in DOM, and then `scrollIntoView` + highlight.
- [x] **Phase D Gate:** Run `lint`, clean-room `tsc`, `arch:check`, `css:audit`, `build`, and `vitest`.

## Phase E — Comprehensive Tests, Architecture Docs & Full Verification
- [x] **Backend tests (`backend/tests/`):**
  - Slim bundle payload reduction & schema assertions (`all_turn_nodes == []`, `turn_tree` populated, latest 2 turns full, older turns slimmed with `character_state=None`, `speaker_display`, `recalled_items_count`, `total_cost_usd`, `chapters[].novel_prose == ""`, `previous_turn_character_states` present).
  - Route precedence test (`GET .../chapters/export-markdown` returns 200 and does not collide with `chapters/{chapter_id}`).
  - Lazy endpoints (`chapters/{id}/turns`, `turns/window` `before_turn_id` & `through_turn_id`, `turns/{id}/detail` including `parent_world_snapshot`, `chapters/{id}`, `chapters/export-markdown`, `bond-history`): ownership checks + full Player Mode masking parity.
  - Top-level & nested mutation routes (`ChapterCreateResponse`, `CampaignWorldLoreEntryUpsertResponse`, `gm_routes.py`) + SSE `phase5_complete` & chapter `done` preserving slim mode when `X-Cantina-Bundle-Mode: slim` is sent, and full backward compatibility when omitted.
- [x] **Frontend tests (`frontend/src/`):**
  - `ChapterCard` expand fetches turns and collapse immediately evicts turns from state; multiple chapters remain open simultaneously.
  - Responsive unchaptered window (15 mobile / 25 desktop) + `"Load earlier turns"` batch prepend + scroll anchoring.
  - Deep-link jump-to-turn auto-fetches & expands closed chapters / hidden unchaptered turns before scrolling.
  - Slim turn inspection on-demand hydration (Recalled Memories, Agent Changes with `parent_world_snapshot`, Context Health `turnsCount`), Bond History sparkline fetch, and `TurnCard` speaker display / `total_cost_usd` / `isLastTurn` after chapter close.
  - Story reader lazy `novel_prose` load, Edit guard while loading, Markdown export endpoint call, `StoryMajorEvents` from `active_branch_major_events`, `TurnSwipeSwitcher` `swipe_group_key`, `computeContinuousStayInfo` via `turn_tree`, and collapsed-chapter zero-`renderTurnItem` guard.
- [x] **Architecture Docs & Full CI Verification Matrix:**
  ```bash
  backend/.venv/bin/python scripts/generate_arch_docs.py
  backend/.venv/bin/python scripts/generate_arch_docs.py --check
  backend/.venv/bin/python scripts/check_code_budgets.py --check
  cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check
  backend/.venv/bin/pytest backend/tests
  npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) \
    && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check \
    && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test
  ```

---

## Planned Wiki Updates (Applied at Merge)

Per `AGENTS.md`, `../cybercantina-wiki` edits are deferred until merge time to prevent parallel worktree collisions:

1. `../cybercantina-wiki/Context-Sizing-and-Performance.md` — Add a short **Long Campaigns & Mobile Memory** section explaining that closed chapters, older unchaptered turns, full per-turn inspection details, and chapter novel prose load on demand (and release memory when collapsed) to keep mobile tabs fast and avoid background-tab eviction.
2. `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md` — Document that closed chapters load their turns when expanded (or automatically when jumping to a turn from Bookmarks, Major Events, or the Branch Graph), that long unchaptered stretches show a `"Load earlier turns"` loader, and that chapter novel prose loads on demand in the Story reader.
