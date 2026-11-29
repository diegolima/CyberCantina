---
feature: episodic-memory-context-health
target_version: 0.58.0
document_type: frd
status: completed
last_updated: 2026-11-29
---

# Feature Requirements Document — Episodic Memory in Context Health & Chapters-First Story Modal

## 1. Overview & Motivation

With User-Defined Campaign Chapters (`v0.55.0`), players now have a dedicated, curated narrative view in `Story → Chapters`. Keeping raw Zone 2 rolling episodic summaries (`episodic_chunks`) inside `Story → Summary` creates two points of friction:

1. **Blurred Mental Models:** `episodic_chunks` are mechanical AI memory compression artifacts (Zone 2 KV-cache / RAG units carrying salience scores, keywords, and witness IDs), not a player-facing story format. Placing them alongside `Chapters` required explicit disclaimers that chapters do not modify rolling summaries.
2. **Stale Story Default:** `Chapters` is already the first tab visually in `StoryModal`, yet `StoryModal`'s default `initialTab` and the sidebar **Story** action still open `"summary"`, and sidebar counters/attention dots still react to `episodic_chunks`.

This feature establishes a clean separation of concerns:
- **Story** becomes purely the player's narrative and timeline navigation workspace (**Chapters** first and default, alongside **Major Events**, **Timelines**, and **Bookmarks**).
- **Context Health** becomes the unified 4-zone AI memory & diagnostics inspector (**Telemetry · Scene & Recall · Episodic Memory · Lore Index**).
- **1-Click Bridge:** `Story → Chapters` keeps a direct 1-click jump to `Context Health → Episodic Memory` so players on unchaptered or long open spans can inspect automatic AI recaps without leaving their flow or duplicating chunk lists.

No backend database schema or REST API changes are required—`CampaignStateBundle` (`episodic_chunks`, `active_branch_turns`, `chapters`) and `appSettings.memory_config` already deliver all required data.

---

## 2. `StoryModal`, Sidebar & `App.tsx` Changes

### 2.1 Remove `Summary` Tab & Make `Chapters` Default (`frontend/src/components/story/StoryModal.tsx`)
- Narrow `StoryModalTab` from `"chapters" | "summary" | "major_events" | "timelines" | "bookmarks"` to:
  - `export type StoryModalTab = "chapters" | "major_events" | "timelines" | "bookmarks";`
- Change `StoryModal`'s default `initialTab` prop from `"summary"` to `"chapters"`.
- Remove the `summary` entry from `STORY_TAB_HELP` (the `memory-3-tier` help link moves into `ContextHealthModal → Episodic Memory`).
- Remove `memoryConfig` prop from `StoryModal` (migrating it to `ContextHealthModal` via `ChatStage`).
- Add optional `onOpenEpisodicMemory?: () => void` prop on `StoryModal` and forward it to `StoryChaptersTab`.

### 2.2 Sidebar Triggers, Badge Count & Attention Dot (`App.tsx` & `AppSidebar.tsx`)
- **`App.tsx` `onOpenStory`:** Open `StoryModal` directly on `"chapters"` (`setStoryModalTab("chapters")`).
- **`AppSidebar.tsx` tooltips:**
  - Story button title: `"Open Story Chapters & Timelines"` (replacing `"Open Story Summary & Branch Graph"`).
  - Attention dot title: `"New major story event recorded this turn"` (replacing `"New story summary generated this turn"`).
- **`App.tsx` `storyMetrics` / `storyCount`:**
  - `storyCount`: Use `(bundle?.chapters?.length ?? 0)` when `> 0`; fall back to `storyMetrics.timelineCount` only when `storyMetrics.timelineCount > 1` and `chapters.length === 0`; otherwise `0` (hide badge). Never fall back to `bundle.episodic_chunks.length`.
  - `storyAttention`: Remove the `episodic_chunks.some((c) => c.leaf_turn_id === lastTurn.id)` trigger. Pulse `storyAttention` **only** when a non-deleted Major Event was recorded on the active leaf turn (`Boolean(lastTurn?.post_turn?.major_event && !lastTurn.post_turn.major_event.deleted)`).

---

## 3. `Story → Chapters` Bridge & Open-Turns Footer (`StoryChaptersTab.tsx`)

Thread `onOpenEpisodicMemory?: () => void` from `App.tsx` → `StoryModal` → `StoryChaptersTab`:

1. **Toolbar Note Inline Bridge:**
   - Replace plain `"rolling summaries"` text in `"User-curated chapters on the active branch. Chapters do not modify AI memory or rolling summaries."` with an inline clickable button (`"AI episodic memory"`) that invokes `onOpenEpisodicMemory`.
   - Clicking it closes `StoryModal` and opens `ContextHealthModal` directly on `"episodic_memory"` (for the active turn).

2. **Actionable Empty State (`chapters.length === 0`):**
   - Compute open turn count/range on the active branch (via `getEligibleNewChapterEndTurns` / `bundle.active_branch_turns`).
   - **When open non-root turns exist:** Show the unchaptered span (e.g., `Turns #0–#N · M open turns ready to fold into Chapter 1`), the primary **New Chapter** button (when `onOpenNewChapterModal` is provided), and a secondary 1-click **"Inspect AI Episodic Memory"** button (including chunk count when `bundle.episodic_chunks.length > 0`).
   - **When at Turn #0 (no closable turns yet):** Show clear guidance to play a turn first, plus the secondary **"Inspect AI Episodic Memory"** button if `onOpenEpisodicMemory` is provided.

3. **Populated State Trailing Open Turns Footer (`chapters.length > 0`):**
   - When trailing unchaptered turns exist after the latest closed chapter (`canCreateNew`), render a compact **"Open Turns (#start–#end)"** footer card at the bottom of `.story-chapters-sidebar` displaying the open turn count and triggering `onOpenNewChapterModal` on click.
   - Keep raw `episodic_chunks` strictly out of the chapter sidebar/reader—only closed chapters and the open-turns boundary footer live here.

---

## 4. `ContextHealthModal` — New `Episodic Memory` Tab

### 4.1 Tab Placement & Navigation (`frontend/src/components/chat/ContextHealthModal.tsx`)
- Extend `ContextHealthTab`:
  - `export type ContextHealthTab = "telemetry" | "scene_recall" | "episodic_memory" | "lore_index";`
- Place **`Episodic Memory`** as the **3rd tab**:
  - `Telemetry` · `Scene & Recall` · `Episodic Memory` · `Lore Index`
- Show a count badge (`context-health-tab-count`) on the `Episodic Memory` tab reflecting the scoped chunk count when `bundle || inspectedTurn` is present.
- Pass `memoryConfig?: { working_memory_turns: number; episodic_chunk_size: number }` from `App.tsx` → `ChatStage.tsx` → `ContextHealthModal.tsx`.
- Include a `MechanicsHelpButton` inside the `Episodic Memory` tab header linking to `topicId="memory-3-tier"` (`"How the AI Remembers (3-Tier Memory)"`) using `handleOpenHelpFromModal` (mirroring `Scene & Recall`'s `memory-lore-flags` button).

### 4.2 Historical-Turn Scoping (`frontend/src/components/chat/contextHealthHelpers.ts`)
Add pure helper functions in `contextHealthHelpers.ts`:
- **Active-as-of-turn filtering:**
  - Build a `turnDepthById` map from `bundle.active_branch_turns`.
  - When inspecting a historical turn (`isHistoricalTurn === true` and `inspectedTurn` is provided), filter `bundle.episodic_chunks` to chunks that existed as of `inspectedTurn`:
    - If `turnDepthById.has(chunk.leaf_turn_id)`, include iff `turnDepthById.get(chunk.leaf_turn_id)! <= inspectedTurn.depth_index`.
    - Otherwise (fallback if `leaf_turn_id` is absent from the active branch map), include iff `chunk.end_turn_depth <= inspectedTurn.depth_index`.
  - Compute `laterChunksCount = totalBranchChunks - scopedChunks.length`.
  - When `isHistoricalTurn && laterChunksCount > 0`, render an inline scope notice (e.g., *"Showing N episodic chunks active as of Turn #D (M later chunks exist on this branch)."*).
- **Latest-turn / branch view:** Show all active-branch `episodic_chunks` with branch stats (`active_branch_turns.length` turns, and `working_memory_turns` / `episodic_chunk_size` cadence when `memoryConfig` is present).
- Keep the `{episodicChunksCount} episodic chunks` summary stat in `Scene & Recall` consistent with the scoped count (or clearly scoped to the inspected turn).

### 4.3 Diagnostic Chunk Cards & Witness Resolution
- Sort scoped chunks chronologically by `(start_turn_depth, end_turn_depth)`.
- Render each chunk as a diagnostic card containing:
  - **Header row:** Turn range (`Turns {start}–{end}`), optional `chunk.title` (when non-empty), and compact `Salience {score}/10` badge (when `typeof chunk.salience_score === "number"`, highlighting high-salience `>= 8`).
  - **Body:** `chunk.summary_text`.
  - **Metadata footer** (rendered only when witnesses or keywords are non-empty):
    - **Witnesses:** Resolved display names from `chunk.witness_character_ids` via a pure helper merging `characters` prop, `bundle?.character_records`, and `bundle?.campaign.persona_snapshot` (when ID matches `bundle?.campaign.persona_id`).
    - **Keywords:** `chunk.keywords` rendered as compact tag chips.
- **Empty state:** When `scopedChunks.length === 0`, explain why no chunks exist yet (for the branch or as of historical Turn #D), referencing `memoryConfig.working_memory_turns` and `memoryConfig.episodic_chunk_size` when provided.

---

## 5. Cross-Modal Coordination (`App.tsx` ↔ `ChatStage.tsx`)

- Add `contextHealthRequest?: { tab: ContextHealthTab; nonce: number } | null` and `memoryConfig?: { working_memory_turns: number; episodic_chunk_size: number }` props to `ChatStage.tsx`.
- In `ChatStage.tsx`:
  - Maintain `contextHealthInitialTab: ContextHealthTab` (default `"telemetry"`).
  - Opening from the header `ContextHealthPill` or a turn card's inspect button explicitly sets `contextHealthInitialTab = "telemetry"`.
  - Observing a new `contextHealthRequest` resets `inspectedTelemetryTurnId = null`, sets `contextHealthInitialTab = contextHealthRequest.tab`, and sets `isContextHealthOpen = true`.
  - Closing `ContextHealthModal` resets `isContextHealthOpen = false`, `inspectedTelemetryTurnId = null`, and `contextHealthInitialTab = "telemetry"`.
- In `App.tsx`:
  - `handleOpenEpisodicMemoryFromStory` closes `StoryModal` (`setStoryModalTab(null)`) and triggers `setContextHealthRequest({ tab: "episodic_memory", nonce: Date.now() })`.

---

## 6. Documentation & In-App Game Mechanics Sync

- **In-App Game Mechanics Codex (`frontend/src/components/world/mechanics/mechanicsCatalog.ts` & `backend/app/reference/game_mechanics_catalog.json`):**
  - Update `memory-context-health` to document all 4 tabs (`Telemetry`, `Scene & Recall`, `Episodic Memory`, and `Lore Index`).
  - Update `memory-3-tier` to direct players to `Context Health → Episodic Memory` to inspect sealed Zone 2 episodic chunks.
  - Update `timelines-chapters` to reflect `Story → Chapters` as the default Story tab and mention the 1-click link to `Context Health → Episodic Memory`.
  - Regenerate `backend/app/reference/game_mechanics_catalog.json` using `node frontend/scripts/export-mechanics-catalog.mjs`.
- **User-Facing Wiki (`../cybercantina-wiki`):**
  - Deferred to merge time per repository workflow (`AGENTS.md`); planned updates are tracked in `PLAN.md`.
