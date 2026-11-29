---
feature: episodic-memory-context-health
target_version: 0.58.0
document_type: review
status: completed
last_updated: 2026-11-29
---

# Pre-Implementation Architectural Review — Episodic Memory in Context Health & Chapters-First Story Modal

## Architectural Traps & Mitigations

### 1. Historical-Turn Chunk Scoping Accuracy (`leaf_turn_id` vs. `end_turn_depth`)
- **Trap:** Filtering `bundle.episodic_chunks` strictly by `chunk.end_turn_depth <= inspectedTurn.depth_index` over-includes chunks on historical turns. Because Zone 2 summarization only triggers once `active_branch_turns` exceeds `working_memory_turns` (e.g., Turns `1–6` is summarized only when Turn `18` commits with `working_memory_turns = 12`), inspecting Turn `#8` would falsely display a `Turns 1–6` episodic chunk that did not yet exist in Zone 2 on Turn `#8`.
- **Mitigation:**
  - Build a `turnDepthById` lookup map from `bundle.active_branch_turns`.
  - In the pure scoping helper (`frontend/src/components/chat/contextHealthHelpers.ts`), check `turnDepthById.has(chunk.leaf_turn_id)`: when present, include the chunk iff `turnDepthById.get(chunk.leaf_turn_id)! <= inspectedTurn.depth_index` (matching backend `get_branch_episodic_chunks` ancestry semantics); only fall back to `chunk.end_turn_depth <= inspectedTurn.depth_index` when `leaf_turn_id` is absent from the map.
  - Note clearly in the historical scope banner how many later chunks exist on the branch (`laterChunksCount`) so users understand why older turns show fewer (or zero) Zone 2 chunks.

### 2. Cross-Modal State Coordination & Back-Button Overlay Stack
- **Trap:**
  - Opening `ContextHealthModal` from inside `StoryModal` without closing `StoryModal` stacks two modal overlays (`z-index`), causing competing `useModalDialog` focus traps and `useOverlayBackHandler` Escape/back-navigation collisions.
  - Leaving `contextHealthInitialTab` stuck at `"episodic_memory"` after closing would make subsequent clicks on the header `ContextHealthPill` or a turn card's `Inspect all 4 phases` button open the wrong tab.
- **Mitigation:**
  - Always close `StoryModal` (`setStoryModalTab(null)`) in the same `App.tsx` callback that dispatches `contextHealthRequest` to `ChatStage`.
  - Keep `ContextHealthModal`'s single `useOverlayBackHandler` registration in `ChatStage.tsx`.
  - Explicitly set `contextHealthInitialTab = "telemetry"` when opening from `ContextHealthPill` or a turn card, and reset `contextHealthInitialTab = "telemetry"` + `inspectedTelemetryTurnId = null` when `ContextHealthModal` closes.

### 3. Witness Character Name Resolution
- **Trap:** `EpisodicChunkRecord.witness_character_ids` stores character IDs that may belong to active-scene NPCs (`characters` prop), campaign-wide characters (`bundle.character_records`), the player's persona (`bundle.campaign.persona_id`), or legacy/deleted/unloaded entities. Rendering raw UUID/slug IDs degrades readability, while dropping unknown IDs hides diagnostic detail.
- **Mitigation:**
  - Extract a pure witness-resolution helper in `contextHealthHelpers.ts` that indexes names from `characters`, `Object.values(bundle?.character_records ?? {})`, and `bundle?.campaign.persona_snapshot` (when `bundle?.campaign.persona_id` matches).
  - Deduplicate resolved witness IDs per chunk and render human-readable names (falling back cleanly to the ID or `"Unknown"` only if no record matches).

### 4. Sidebar Badge, Attention Dot & Test Regression Surface
- **Trap:**
  - `App.tsx` currently sets `storyAttention` whenever `episodic_chunks.some((c) => c.leaf_turn_id === lastTurn.id)` and falls back `storyCount` to `bundle.episodic_chunks.length`—which would pulse/badge **Story** (`0` chapters) for an internal Context Health artifact.
  - Existing Vitest suites (`branchGraphAndStory.test.tsx`, `codexGameMechanics.test.tsx`, `contextHealth.test.tsx`, `campaignChapters.test.tsx`) explicitly assert `StoryModal` `initialTab="summary"` and 3 tabs in `ContextHealthModal`.
- **Mitigation:**
  - Re-point `storyCount` to `(bundle?.chapters?.length ?? 0) > 0 ? bundle.chapters.length : (storyMetrics.timelineCount > 1 ? storyMetrics.timelineCount : 0)` and limit `storyAttention` to non-deleted Major Events on the latest turn.
  - Update existing tests to reflect the 4-tab `StoryModal` (default `"chapters"`) and 4-tab `ContextHealthModal`, and add unit/SSR assertions for `contextHealthHelpers` scoping, witness resolution, `StoryChaptersTab` open-turns footer, and the 1-click `onOpenEpisodicMemory` bridge.

### 5. CSS Audit, Modular Stylesheets & Responsive 4-Tab Overflow
- **Trap:** Adding a 4th tab (`Episodic Memory`) to `.context-health-tabs` can crowd or wrap poorly on narrow viewports (`<= 620px`), and introducing inline hex colors or `!important` fails `npm run css:audit`.
- **Mitigation:**
  - Add episodic card and metadata chip styles in `frontend/src/styles/04-chat-and-turns.css` and Story bridge/open-turns footer styles in `frontend/src/styles/14-story-and-bookmarks.css` using `00-tokens.css` semantic variables exclusively.
  - Verify `.context-health-tabs` responsive wrapping/scrolling rules in `frontend/src/styles/04-chat-and-turns.css` and `frontend/src/styles/15-responsive.css` against `620px` / `820px` / `1100px` breakpoints.

### 6. Branch Graph & Codex JSON Sync Independence
- **Trap:**
  - Removing `Summary` from `StoryModal` might tempt removing `episodic_chunks` from `StoryModal` props or `BranchGraphCanvas`, breaking `Timelines` episode clustering.
  - Editing `mechanicsCatalog.ts` without regenerating `backend/app/reference/game_mechanics_catalog.json` drifts the backend reference export.
- **Mitigation:**
  - Keep `BranchGraphCanvas.tsx` wired to `bundle.episodic_chunks` / `bundle.all_episodic_chunks` unchanged so timeline clustering stays intact.
  - Run `node frontend/scripts/export-mechanics-catalog.mjs` after updating `mechanicsCatalog.ts` so `backend/app/reference/game_mechanics_catalog.json` stays synchronized.
