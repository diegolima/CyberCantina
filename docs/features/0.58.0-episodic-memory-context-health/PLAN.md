---
feature: episodic-memory-context-health
target_version: 0.58.0
document_type: plan
status: completed
last_updated: 2026-11-29
---

# Implementation Plan — Episodic Memory in Context Health & Chapters-First Story Modal

## Step 1: Worktree & Feature Spec Package
- [x] Create isolated worktree `.worktrees/episodic-memory-context-health` on branch `feat/episodic-memory-context-health`
- [x] Author `FRD.md` (`docs/features/TBD-episodic-memory-context-health/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-episodic-memory-context-health/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-episodic-memory-context-health/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Pure Helpers (`contextHealthHelpers.ts` & `chapterHelpers.ts`)
- [x] Add pure episodic-memory scoping & sorting helpers to `frontend/src/components/chat/contextHealthHelpers.ts`:
  - Build `turnDepthById` from `active_branch_turns` and filter `episodic_chunks` by `leaf_turn_id` depth `<= inspectedTurn.depth_index` (with `end_turn_depth <= inspectedTurn.depth_index` fallback) when `isHistoricalTurn` is true
  - Return `{ chunks, totalBranchCount, laterChunksCount }` sorted chronologically by `(start_turn_depth, end_turn_depth)`
  - Add pure witness-name resolution helper merging `characters`, `bundle?.character_records`, and `bundle?.campaign.persona_snapshot`
- [x] Add pure open-turn range helper to `frontend/src/components/story/chapterHelpers.ts` to compute the trailing unchaptered turn span (`startTurnDepth`, `endTurnDepth`, `turnCount`) for empty-state and sidebar footer rendering

## Step 3: `ContextHealthModal` `Episodic Memory` Tab
- [x] Extend `ContextHealthTab` in `frontend/src/components/chat/ContextHealthModal.tsx` to `"telemetry" | "scene_recall" | "episodic_memory" | "lore_index"`
- [x] Add `memoryConfig?: { working_memory_turns: number; episodic_chunk_size: number }` prop to `ContextHealthModalProps`
- [x] Render **`Episodic Memory`** as the 3rd tab with a scoped count badge, `MechanicsHelpButton` (`topicId="memory-3-tier"`), historical-turn scope note when `laterChunksCount > 0`, and diagnostic chunk cards (`Turns start–end`, optional `title`, `Salience N/10` badge, `summary_text`, witness chips, keyword chips)
- [x] Update `Scene & Recall` episodic chunk stat to stay consistent with scoped counts
- [x] Add CSS styles for `.context-health-episodic-*` diagnostic cards and responsive 4-tab layout in `frontend/src/styles/04-chat-and-turns.css` and `frontend/src/styles/15-responsive.css`

## Step 4: `StoryModal` Cleanup, `StoryChaptersTab` Bridge & Open-Turns Footer
- [x] Update `frontend/src/components/story/StoryModal.tsx`:
  - Remove `"summary"` from `StoryModalTab` (`"chapters" | "major_events" | "timelines" | "bookmarks"`) and `STORY_TAB_HELP`
  - Change default `initialTab` to `"chapters"`
  - Remove `memoryConfig` prop and add `onOpenEpisodicMemory?: () => void` forwarded to `StoryChaptersTab`
- [x] Update `frontend/src/components/story/StoryChaptersTab.tsx`:
  - Make `"AI episodic memory"` in the toolbar scope note an inline clickable button calling `onOpenEpisodicMemory`
  - Upgrade `chapters.length === 0` empty state to show open turn range/count, primary **New Chapter** CTA, and secondary 1-click **"Inspect AI Episodic Memory"** button (with chunk count when available)
  - Add compact **"Open Turns (#start–#end)"** sidebar footer when `chapters.length > 0` and trailing unchaptered turns exist
- [x] Add Story bridge & open-turns footer styles in `frontend/src/styles/14-story-and-bookmarks.css`

## Step 5: `App.tsx`, `ChatStage.tsx` & `AppSidebar.tsx` Wiring
- [x] Update `frontend/src/App.tsx`:
  - Change `onOpenStory` to `setStoryModalTab("chapters")`
  - Re-point `storyCount` to `(bundle?.chapters?.length ?? 0) > 0 ? bundle.chapters.length : (storyMetrics.timelineCount > 1 ? storyMetrics.timelineCount : 0)`
  - Re-point `storyAttention` to non-deleted Major Events on the active leaf turn (dropping the `episodic_chunks` trigger)
  - Pass `onOpenEpisodicMemory` to `StoryModal` (closing `StoryModal` and dispatching `contextHealthRequest` `{ tab: "episodic_memory", nonce }`), and pass `contextHealthRequest` + `memoryConfig` to `ChatStage` (removing `memoryConfig` from `StoryModal`)
- [x] Update `frontend/src/components/ChatStage.tsx`:
  - Accept `contextHealthRequest` and `memoryConfig` props and pass `initialTab={contextHealthInitialTab}` and `memoryConfig` to `ContextHealthModal`
  - Explicitly reset `contextHealthInitialTab` to `"telemetry"` on header pill click, turn-card inspect click, and modal close
- [x] Update `frontend/src/components/AppSidebar.tsx` tooltips (`"Open Story Chapters & Timelines"` and `"New major story event recorded this turn"`)

## Step 6: In-App Game Mechanics Codex Sync
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`memory-context-health`, `memory-3-tier`, `timelines-chapters`)
- [x] Regenerate `backend/app/reference/game_mechanics_catalog.json` via `node frontend/scripts/export-mechanics-catalog.mjs`

## Step 7: Tests & Full Verification Gate
- [x] Update and expand Vitest specs:
  - `frontend/src/components/__tests__/contextHealth.test.tsx`: 4 tabs, `Episodic Memory` tab diagnostic card rendering, historical-turn `leaf_turn_id` scoping, and witness resolution
  - `frontend/src/components/__tests__/branchGraphAndStory.test.tsx`: `StoryModal` defaults to `"chapters"`, 4 tabs (no `"summary"`), and `BranchGraphCanvas` episodic clustering remains intact
  - `frontend/src/components/__tests__/campaignChapters.test.tsx`: `StoryChaptersTab` empty state, inline toolbar link, trailing open-turns sidebar footer, and `onOpenEpisodicMemory` callback
  - `frontend/src/components/__tests__/codexGameMechanics.test.tsx`: updated `StoryModal` and `ContextHealthModal` 4-tab/help assertions
- [x] Run full verification gate inside `.worktrees/episodic-memory-context-health`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Step 8: Planned `../cybercantina-wiki` Updates (Applied at Merge Time)
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: update **Story** modal description (4 tabs with **Chapters** primary/default: Chapters, Major Events, Timelines, Bookmarks) and **Context Health** description (4 tabs including **Episodic Memory**).
- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: update Section 4 (`Story Modal`) to `Chapters`, `Major Events`, `Timelines` & `Bookmarks`, document the 1-click **Episodic Memory** bridge from `Story → Chapters`, and move the Zone 2 Episodic Summaries documentation into Section 5 (`Context Health`) alongside `Telemetry`, `Scene & Recall`, and `Lore Index`.
- [x] `../cybercantina-wiki/Context-Sizing-and-Performance.md`: update Section 4 (`Monitoring Context Health & Per-Phase Token Usage`) from 3-tab to 4-tab modal and document inspecting Zone 2 rolling summaries in `Context Health → Episodic Memory` (including historical-turn scoping).
