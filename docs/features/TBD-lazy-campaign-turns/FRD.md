---
feature: lazy-campaign-turns
target_version: TBD
document_type: frd
status: draft
last_updated: 2026-12-12
---

# Feature Requirements Document (FRD)
## Lazy-Loaded Campaign Chapters, Windowed Turns & Slim Bundle Hydration

**Status:** Draft (pending user approval)
**Companion Docs:** [REVIEW.md](./REVIEW.md) · [PLAN.md](./PLAN.md)

---

## 1. Problem Statement

Long-running campaigns cause mobile browsers (notably Android Chrome / WebView PWAs) to evict and reload the tab whenever the user switches apps (`lmkd` background-tab memory kill). While closed chapters in `ChapterCard` already skip mounting DOM children when collapsed, **all full turn payloads across the entire campaign are still eagerly fetched, parsed, and retained in React state**:

1. **Measured Payload Breakdown (`backend/cybercantina.db`):**
   On a 201-turn campaign (**115 active-branch turns**, **93 turns inside 7 closed chapters**, **22 unchaptered turns**), `GET /api/campaigns/{id}/state` (`bundles.py::get_campaign_state_bundle`) serializes **13.61 MB** of JSON (expanding to ~60–110+ MB of V8 heap plus parse/clone spikes):
   - `all_turn_nodes` (201 full `TurnNodeRecord`s across all branches): **8.52 MB (62.6%)** — duplicates every active-branch turn alongside all dead branches.
   - `active_branch_turns` (115 full `TurnNodeRecord`s, 93 inside collapsed chapters): **4.80 MB (35.2%)**.
   - `chapters` (7 chapters including full `novel_prose`): **105 KB (0.8%)** — also resent on every turn SSE `phase5_complete` delta (`CampaignTurnDelta`).
   - Everything else (`campaign`, `world_lore_nodes`, `visible_locations`, `visible_edges`, `character_records`, `episodic_chunks`, snapshots): **~200 KB (1.4%)**.
2. **Per-Turn Payload Weight:**
   Inside `active_branch_turns` (4.80 MB), actual story prose is only **6%**:
   - `character_states`: **1,495.4 KB (31.2%)**
   - `character_state` (duplicated primary character): **774.5 KB (16.1%)**
   - `telemetry` (multi-phase call arrays + budget reports): **569.2 KB (11.9%)**
   - `recalled_items`: **496.9 KB (10.4%)**
   - `post_turn` + `pre_turn`: **694.3 KB (14.5%)**
   - `raw_prose`: **293.2 KB (6.1%)**
3. **Eager Render & Image Overhead:**
   - `ChatTurnFeed.tsx` evaluates `seg.turns.map(renderTurnItem)` *outside* `ChapterCard`'s `{isExpanded && ...}` guard on every render (including every SSE streaming token tick), allocating and discarding React element trees for every collapsed turn.
   - `TurnCard` is unmemoized and renders turn/arrival `<img>` elements without `loading="lazy" decoding="async"`.

---

## 2. Goals & Non-Goals

### Goals
1. **Lazy-Load Closed Chapter Turns + Evict on Collapse:** Omit turns inside closed chapters from the initial `GET /api/campaigns/{id}/state` slim bundle (`ChapterCard` renders from chapter metadata alone). Expanding a chapter fetches `GET /api/campaigns/{id}/chapters/{chapter_id}/turns`; collapsing immediately evicts that chapter's turns from React state (multiple chapters may remain expanded simultaneously if intentionally left open).
2. **Responsive Windowed Unchaptered Stretches:** Load only the latest **15 unchaptered turns on mobile** / **25 unchaptered turns on desktop** by default, with a `"Load earlier turns (N hidden)"` control (`GET /api/campaigns/{id}/turns/window`) that fetches older unchaptered batches on demand while anchoring scroll position.
3. **Lightweight Turn-Tree Index (`turn_tree`):** Replace full `all_turn_nodes` duplication in slim bundles with `turn_tree: list[TurnTreeNodeSummary]` (~30–50 KB) carrying only the topology & preview metadata needed for swipe siblings, child counts, timeline counts, Branch Graph, Bookmarks, continuous-stay calculation (`AddCampaignCharacterModal`), and chapter boundary/split pickers, plus `active_branch_major_events` so Story → Major Events remains complete without expanding closed chapters.
4. **Slim Historical Turns + On-Demand Inspection:** Keep the latest 2 active-branch turns fully hydrated (`is_slim=False`) for instant `LiveInspector` diffs, default-open Cognition, and zero-latency active-turn Context Health. For older loaded turns (`is_slim=True`), make `character_state` nullable (`None`) and strip `character_states`, `character_state`, `recalled_items`, and non-prose `telemetry` while preserving inline `cognition`/`cognitions`, `speaker_display`, `recalled_items_count`, precomputed `telemetry.total_cost_usd` / `paid_call_count`, and single prose-call telemetry summary (`TurnProseModelPill`). Fetch full inspection payload (including parent `world_snapshot` and parent `character_states` / `character_state` for `ClerkChangesModalView` and `CharacterChangesModalView` diffs) on demand via `GET /api/campaigns/{id}/turns/{turn_id}/detail`.
5. **On-Demand Bond History Sparklines:** Provide `GET /api/campaigns/{id}/characters/{character_id}/bond-history` so World Codex relational bond sparklines (`CampaignCharacterStateTab` / `relationalHistory.ts`) remain complete across closed chapters and hidden unchaptered turns without keeping `character_states` in JS memory.
6. **Lazy Chapter `novel_prose`:** Omit `novel_prose` from slim `CampaignStateBundle.chapters` and `CampaignTurnDelta.chapters` (preserving `has_prose` and `prose_loaded`), fetching full prose via `GET /api/campaigns/{id}/chapters/{chapter_id}` when reading/editing in Story → Chapters and via `GET /api/campaigns/{id}/chapters/export-markdown` for Markdown export. Keep full `chapter` payload in `POST /chapters` (`ChapterCreateResponse`) and chapter generation SSE `done` events.
7. **Seamless Deep-Link / Jump-to-Turn UX:** Jumping to any turn from Bookmarks, Major Events, or Branch Graph automatically fetches and expands its containing chapter (or expands the unchaptered window back to that turn), awaits DOM mount, scrolls to it, and highlights it.
8. **Slim-Aware Mutations & Backward Compatibility:** Respect `X-Cantina-Bundle-Mode: slim` + `X-Cantina-Unchaptered-Limit` across **all** top-level and nested `CampaignStateBundle`-returning campaign endpoints (`ChapterCreateResponse.bundle`, `CampaignWorldLoreEntryUpsertResponse.bundle`, `gm_routes.py` `bundle`, and SSE `phase5_complete` / `chapter_done`) so mutations never re-bloat frontend heap, while keeping internal backend callers (`gm_talk`, `gm_codex`, `prose_diagnostics`, `chapters`) and non-slim API/test callers 100% backward compatible.
9. **Zero Visual Compromises + Render/Image Hygiene:** Keep `ThemePaneBackdrop`, portraits, and card visuals unchanged on mobile and desktop; guard `renderTurnItem` behind `isExpanded` in `ChatTurnFeed.tsx`, memoize `TurnCard`, and add `loading="lazy" decoding="async"` to turn/arrival images.

### Non-Goals
- No SQLite schema migrations (`ALTER TABLE`); all new models are read/API projections over existing tables.
- No changes to `.zcc` import/export (which reads SQLite directly on the backend).
- No visual downgrades on mobile (never disable blurred theme backdrops or portraits).
- No auto-collapsing of intentionally expanded chapters on scroll, accordion cap, or `visibilitychange`.
- No changes to the 5-phase turn engine or Zone 1–4 prompt assembly.

---

## 3. Functional Requirements

### FR-1: Slim Bundle Contract, Request Context & Headers (`X-Cantina-Bundle-Mode: slim`, `X-Cantina-Unchaptered-Limit`)
- **Request Headers (sent automatically by `frontend/src/api/client.ts`):**
  - `X-Cantina-Bundle-Mode: slim`
  - `X-Cantina-Unchaptered-Limit: <15 | 25>` (`15` on mobile viewports `typeof window !== "undefined" && window.innerWidth <= 820`, else `25`; backend clamps `[5, 200]`, default `25`).
- **Request-Scoped Boundary Projection:**
  - `backend/app/main.py` HTTP middleware reads `X-Cantina-Bundle-Mode` and `X-Cantina-Unchaptered-Limit` into a request-scoped `ContextVar` (`slim_bundle_request_context`, mirroring `relay_tab_context`).
  - `repo.get_campaign_state_bundle(...)` remains untouched and returns full bundles for all internal backend callers (`gm_talk`, `gm_codex`, `prose_diagnostics`, `chapters`) and non-slim API/test callers.
  - A custom `APIRoute` on `campaigns_router` wraps endpoint callables *before* FastAPI `serialize_response` (never in `get_route_handler` after serialization) to project top-level `CampaignStateBundle` returns as well as nested `bundle` fields on `ChapterCreateResponse` (keeping `ChapterCreateResponse.chapter` full), `CampaignWorldLoreEntryUpsertResponse`, and `gm_routes.py` `{"bundle": ...}` payloads.
  - `GET /api/campaigns/{id}/state` uses a fast SQL path (`repo.get_slim_campaign_state_bundle`) when `slim` is active, hydrating full `character_states` only for the latest 2 turns (plus `previous_turn_character_states` when needed).
- **New/Extended Schemas (`backend/app/schemas/turn/slim_bundle.py`, `records_and_requests.py`, `telemetry.py`, `chapter.py`, mirrored in `frontend/src/types/`):**
  - **Nullable `TurnNodeRecord.character_state`:** Widen `TurnNodeRecord.character_state: CharacterStateSnapshot | None = None` (`character_state?: CharacterStateSnapshot | null` in TS) so slimmed turns omit `character_state` cleanly without stub objects.
  - `TurnTreeNodeSummary`: lightweight per-node summary (`id`, `parent_turn_id`, `depth_index`, `actor_id`, `created_at`, `is_bookmarked`, `user_note`, `user_message_preview`, `raw_prose_preview`, `swipe_group_key`, `active_location_id`, `first_visit_location_title`, `world_timestamp`, `notable_event_summary`, `has_major_event`, `is_on_active_branch`).
  - `TurnSpeakerDisplay`: `{ active_emotion, outward_demeanor, mood_label }` so historical `TurnCard` speaker headers render portraits & demeanor without `character_states`.
  - `CampaignTurnWindowMeta`: `{ unchaptered_total_count, loaded_unchaptered_count, hidden_unchaptered_count, oldest_loaded_turn_id, has_more_earlier }`.
  - `ActiveBranchMajorEventRecord`: `{ turn_id, depth_index, major_event }` for Story → Major Events parity across closed/unloaded chapters.
  - `TurnTelemetry` additive optional summary fields: `total_cost_usd: float | None = None`, `paid_call_count: int | None = None` so `TurnProseModelPill` shows exact multi-phase turn cost after non-prose phases are stripped.
  - Additive optional fields on `TurnNodeRecord` (`is_slim: bool = False`, `speaker_display: TurnSpeakerDisplay | None = None`, `recalled_items_count: int | None = None`), `CampaignChapterRecord` (`prose_loaded: bool = True`, `has_prose: bool = False`), and `CampaignStateBundle` (`bundle_mode: Literal["full", "slim"] = "full"`, `turn_tree: list[TurnTreeNodeSummary] = []`, `active_branch_major_events: list[ActiveBranchMajorEventRecord] = []`, `turn_window: CampaignTurnWindowMeta | None = None`, `previous_turn_character_states: dict[str, CharacterStateSnapshot] = {}`).
  - Response DTOs: `ChapterTurnsResponse`, `UnchapteredTurnsWindowResponse`, `TurnInspectionDetailResponse`, `ChapterMarkdownExportResponse`, `CharacterBondHistoryResponse`.
- **Slim Mode Behavior:**
  - `all_turn_nodes = []`, `turn_tree` contains all campaign turns as `TurnTreeNodeSummary`.
  - `active_branch_turns` contains only the latest `unchaptered_limit` unchaptered turns (excluding turns inside closed chapters); the newest 2 active-branch turns remain fully hydrated (`is_slim=False`), and older loaded turns are slimmed (`is_slim=True`).
  - `previous_turn_character_states` carries the `character_states` of the turn immediately preceding the active leaf (even if that turn sits inside a newly closed chapter or outside the loaded window) so `LiveInspector` mood-shift diffs always work.
  - `chapters` omits `novel_prose` (`""`), setting `prose_loaded=False` and `has_prose=bool(novel_prose.strip())`.
  - SSE `phase5_complete` (`CampaignTurnDelta`) omits `chapters[].novel_prose` when slim mode is active; chapter generation SSE `done` projects `bundle` slim while emitting full `chapter` (`novel_prose` intact).
- **Full Mode Backward Compatibility:** When `X-Cantina-Bundle-Mode` is absent or `"full"`, endpoints return the complete un-slimmed `CampaignStateBundle` (`bundle_mode="full"`).

### FR-2: Lazy Chapter Turns (`GET /api/campaigns/{id}/chapters/{chapter_id}/turns`) & Evict-on-Collapse
- Returns `ChapterTurnsResponse` (`{ chapter_id, turns }`) containing slimmed `TurnNodeRecord`s (`is_slim=True`, preserving `is_slim=False` if a turn is among the latest 2 active-branch turns) for `[chapter.start_turn_id .. chapter.end_turn_id]` on the active branch, enforcing ownership (`require_owned_campaign`) and Player Mode masking (`_filter_deleted_turn_media`, `_filter_turns_hidden_spawned_props`, `_mask_secret_movement_for_branch`).
- **Frontend Lifecycle:**
  - Expanding a `ChapterCard` fetches turns on demand and displays inline loading / retryable error states inside the card body.
  - Collapsing a `ChapterCard` immediately deletes that chapter's turns from React state and aborts any in-flight fetch for that chapter.
  - Multiple chapters may remain expanded simultaneously if the user leaves them open.
  - When `bundle.chapters` updates (split, merge, boundary edit, chapter delete, or branch checkout), stale chapter turn entries are reconciled/pruned so no orphaned turns remain.
  - `groupBranchTurnsByChapters` in slim mode emits closed `{ kind: "chapter", chapter, turns: loadedChaptersById[chapter.id] ?? [] }` segments directly from `bundle.chapters` even though closed-chapter turns are absent from `bundle.active_branch_turns`, followed by the `"Load earlier turns"` control and loaded unchaptered turns.

### FR-3: Responsive Unchaptered Window (`GET /api/campaigns/{id}/turns/window`)
- Query params: `before_turn_id: str | None = None`, `limit: int = 25` (clamped `[1, 100]`), `through_turn_id: str | None = None`.
- Returns `UnchapteredTurnsWindowResponse` (`{ turns, turn_window }`) with slimmed older unchaptered turns, Player-Mode masked.
- In `ChatTurnFeed.tsx`, when `turn_window.has_more_earlier` is `true`, render a `"Load earlier turns (N hidden)"` bar above the first loaded unchaptered turn (below closed chapters). Clicking it fetches the next batch (`before_turn_id = oldest_loaded_turn_id`, `limit = responsiveLimit`), prepends them cleanly, and preserves scroll offset via `useLayoutEffect` (`scrollTop += nextScrollHeight - prevScrollHeight`).

### FR-4: Lightweight Turn-Tree Index (`turn_tree`) & Consumer Parity
- Compute `siblingsByParent`, `childCountByParent`, `activeLeafContinuationCount` (`computeTurnTreeMeta`), and `countVisibleTimelines` from `bundle.turn_tree` when present (falling back to `all_turn_nodes`).
- Accept `TurnTreeNodeLike` (`TurnTreeNodeSummary | TurnNodeRecord`) in `storyBookmarks.ts`, `BranchGraph`, `chapterHelpers.ts` (`getNextChapterStartTurn`, `getEligibleNewChapterEndTurns`, `getOpenChapterTurnSpan`, `getEligibleSplitAfterTurns`, `getEligibleBoundaryEndTurns`, `findChapterForTurnId`), `ChapterCreateModal.tsx`, `StoryChaptersTab.tsx`, `TurnSwipeSwitcher.tsx`, and `computeContinuousStayInfo` (`midCampaignCharacter.ts`, passed from `CampaignModalsHost.tsx`).
  - `TurnSwipeSwitcher.tsx` (`buildSwipePreviewText`) detects edited prompts via `swipe_group_key` comparison (`sibling.swipe_group_key !== firstSibling.swipe_group_key`) rather than truncated `user_message_preview` comparison.
- `storyMajorEvents.ts` reads `bundle.active_branch_major_events` when present in slim mode so Story → Major Events displays all campaign major events even when chapters are collapsed/unloaded.
- `ContextHealthModal.tsx` computes `turnsCount` from `getActiveBranchTreeNodes(bundle).length` instead of `bundle.active_branch_turns.length`.

### FR-5: Slim Historical Turns & On-Demand Inspection (`GET /api/campaigns/{id}/turns/{turn_id}/detail`)
- Slimmed turns (`is_slim=True`) strip `character_states`, `character_state` (`None`), `recalled_items`, and non-prose `telemetry` phases, keeping:
  - `cognition` / `cognitions` / `cognition_character_names` (Cognition drawer stays instant).
  - `speaker_display` (for `TurnCard` speaker portrait & demeanor).
  - `recalled_items_count` (for `TurnPreTurnBadges` `"N Recalled"` badge).
  - Minimal `telemetry.phases.phase4_prose` single-call summary + `total_cost_usd` / `paid_call_count` / `overall_status` (for `TurnProseModelPill`).
- `GET /api/campaigns/{id}/turns/{turn_id}/detail` returns `TurnInspectionDetailResponse` (`{ turn, parent_world_snapshot, parent_character_states, parent_character_state }`) with full Player Mode masking so both `CharacterChangesModalView` and `ClerkChangesModalView` (`"From <Location> → <Location>"` and previous timestamp) render accurately on any turn.
- Opening Cognition stays instant; opening **Recalled Memories**, **Agent Changes**, or **Context Health** on a slim turn fetches detail on demand with a loading state; modal-local detail state clears on close/collapse so inspected payloads do not accumulate in heap.

### FR-6: Lazy Chapter `novel_prose` (`GET /api/campaigns/{id}/chapters/{chapter_id}` & `GET /api/campaigns/{id}/chapters/export-markdown`)
- Register `GET /api/campaigns/{id}/chapters/export-markdown` **before** `GET /api/campaigns/{id}/chapters/{chapter_id}` in `lazy_turns_routes.py` so `"export-markdown"` never matches `{chapter_id}`.
- `StoryChaptersTab` renders its chapter list from slim `bundle.chapters` metadata.
- Selecting a chapter fetches `GET /api/campaigns/{id}/chapters/{chapter_id}` to populate `novel_prose` (showing a loading state while fetching; gating **Edit** while `has_prose && !prose_loaded` is still loading so empty strings can never overwrite persisted prose; updating local prose cache from `ChapterCreateResponse`, chapter SSE `done` `chapter`, and manual `PATCH /chapters/{id}` saves). Closing `StoryModal` clears the fetched prose cache.
- Clicking `"Download All as Markdown"` calls `GET /api/campaigns/{id}/chapters/export-markdown` (`{ filename, markdown }`) to build the full novella download without keeping all chapters' prose resident in `bundle`.

### FR-7: Seamless Deep-Link / Jump-to-Turn
- Navigating to a turn from Bookmarks, Major Events, or Branch Graph (`scrollTargetTurn` / `handleZoomToStoryTurn`):
  1. If the turn is already mounted in the feed -> expand/scroll & highlight immediately.
  2. If the turn belongs to a closed chapter (`findChapterForTurnIdInTree` in `utils/turnTree.ts`) -> `await ensureTurnLoaded(turnId)` fetches that chapter's turns and marks the chapter expanded, then an effect waits for `[data-turn-id]` to mount in the DOM before scrolling & highlighting (with cancellation if superseded).
  3. If the turn is an older hidden unchaptered turn -> `await ensureTurnLoaded(turnId)` calls `turns/window?through_turn_id=<turnId>` and prepends the missing window turns, then scrolls & highlights once mounted.

### FR-8: Render & Image Hygiene
- In `ChatTurnFeed.tsx`, evaluate `chapterTurns.map((item) => renderTurnItem(...))` **only** when `isExpanded` is `true`.
- Wrap `TurnCard` in `React.memo` and stabilize feed handler props so live SSE streaming tokens only re-render `LiveStreamingTurnCard`.
- Add `loading="lazy" decoding="async"` to turn speaker/persona `<img />` elements in `TurnCard.tsx` and arrival media `<img />` elements in `ArrivalDescriptionCards.tsx`.

### FR-9: On-Demand Bond History Sparklines (`GET /api/campaigns/{id}/characters/{character_id}/bond-history`)
- Returns active-branch relational history series (`CharacterBondHistoryResponse`: `{ character_id, series_by_target }`) queried directly from `character_states` joined to the active-branch CTE (enforcing `require_owned_campaign`), keeping payload size to a few KB even at 200+ turns.
- `CampaignCharacterStateTab.tsx` fetches bond history on demand when `bundle.bundle_mode === "slim"` (falling back to `extractBondHistorySeries(activeBranchTurns)` in full mode / unit tests).

### FR-10: Verification & Acceptance Criteria
- On the 201-turn campaign in `backend/cybercantina.db`, slim `GET /api/campaigns/{id}/state` JSON size drops from **13.61 MB** to **< 0.5 MB** (~95%+ reduction).
- All existing and new backend (`ruff`, `pyright`, `tach`, `pytest`) and frontend (`lint`, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`) checks pass, alongside `scripts/check_code_budgets.py --check` and `scripts/generate_arch_docs.py --check`.
