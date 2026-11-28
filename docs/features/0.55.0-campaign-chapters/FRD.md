---
feature: campaign-chapters
target_version: 0.55.0
document_type: frd
status: completed
last_updated: 2026-11-28
---

# Feature Requirements Document — User-Defined Campaign Chapters

## 1. Overview & Motivation

Long-running CyberCantina campaigns accumulate dozens or hundreds of turns in `ChatStage`, creating two distinct user problems:

1. **Feed Clutter & DOM Weight:** Reopening a long campaign forces the player to scroll past scores of historical turns before reaching the active scene, while rendering every historical `TurnCard` on mount.
2. **No Readable Story View:** Episodic chunks (`episodic_chunks`) and Major Events (`lore_nodes`) are optimized for AI memory recall and factual world tracking—not for reading the campaign as a cohesive story.

**User-Defined Campaign Chapters** lets players organize completed turns on the active timeline branch into user-curated chapters, collapse them by default in the chat feed, and optionally novelize each chapter into literary Markdown prose using the Actor (Prose) LLM.

### Hard Isolation Invariants (v1)
- Chapters **do not replace** the rolling episodic summarizer (`episodic_chunks`).
- Chapters are stored in their own dedicated table (`campaign_chapters`)—**never** as `lore_nodes` and **never** indexed in `vector_entries` (RAG).
- Chapters are **100% isolated** from Phase 2–4 turn-execution prompts and from Neuromancer GM Talk in v1 so literary rewrites and manual user edits never alter AI memory, world state, or KV-cache prefixes.

---

## 2. Core Data Model & Branch Safety

### 2.1 SQLite Table (`backend/app/db/schema.sql` & `backend/app/db/repos/schema_init.py`)
Add `campaign_chapters` (plus idempotent `CREATE TABLE IF NOT EXISTS` in `schema_init.py`):

- `id TEXT PRIMARY KEY` (e.g., `chap_<hex12>`)
- `campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE`
- `start_turn_id TEXT NOT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE`
- `end_turn_id TEXT NOT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE`
- `title TEXT NOT NULL DEFAULT ''`
- `summary TEXT NOT NULL DEFAULT ''` (one-line evocative summary rendered on the collapsed Chapter Card)
- `novel_prose TEXT NOT NULL DEFAULT ''` (Markdown novel body)
- `status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'generating', 'ready', 'error'))`
- `error_message TEXT NULL`
- `user_edited INTEGER NOT NULL DEFAULT 0`
- `pov_mode TEXT NOT NULL DEFAULT 'third_person' CHECK (pov_mode IN ('third_person', 'first_person', 'second_person'))`
- `length_preset TEXT NOT NULL DEFAULT 'standard' CHECK (length_preset IN ('concise', 'standard', 'detailed'))`
- `steering_note TEXT NOT NULL DEFAULT ''`
- `prose_model_name TEXT NULL`
- `created_at TEXT NOT NULL`
- `updated_at TEXT NOT NULL`

Indexes:
- `idx_campaign_chapters_campaign ON campaign_chapters(campaign_id)`
- `idx_campaign_chapters_end_turn ON campaign_chapters(campaign_id, end_turn_id)`

### 2.2 Leaf Pydantic Schemas (`backend/app/schemas/chapter.py`)
Create a leaf schema module `backend/app/schemas/chapter.py` (no upward imports from `db`, `engine`, or `routers`):
- Enums/Literals:
  - `ChapterStatus = Literal["draft", "generating", "ready", "error"]`
  - `ChapterPovMode = Literal["third_person", "first_person", "second_person"]`
  - `ChapterLengthPreset = Literal["concise", "standard", "detailed"]`
- `CampaignChapterRecord`:
  - Persisted fields (`id`, `campaign_id`, `start_turn_id`, `end_turn_id`, `title`, `summary`, `novel_prose`, `status`, `error_message`, `user_edited`, `pov_mode`, `length_preset`, `steering_note`, `prose_model_name`, `created_at`, `updated_at`)
  - Derived active-branch read fields:
    - `chapter_number: int` (`1..N` computed dynamically along the active branch)
    - `start_turn_depth: int`
    - `end_turn_depth: int`
    - `turn_count: int`
    - `is_latest_on_branch: bool`
- `ChapterMetadataLLMOutput`: flat required fields `title: str` and `summary: str` (with `model_config` `json_schema_extra` / `required_properties` for constrained local decoders).
- Request / Response DTOs:
  - `ChapterEstimateRequest` (`end_turn_id: str`, `pov_mode`, `length_preset`, `steering_note`)
  - `ChapterEstimateResponse` (`start_turn_id`, `end_turn_id`, `start_turn_depth`, `end_turn_depth`, `turn_count`, `estimated_input_tokens`, `input_budget_tokens`, `will_chunk`, `chunk_count`, `effective_context_size`, `chapter_max_tokens`)
  - `ChapterCreateRequest` (`end_turn_id: str`, `title: str | None = None`, `summary: str | None = None`, `novel_prose: str | None = None`, `pov_mode`, `length_preset`, `steering_note`, `generate: bool = True`)
  - `ChapterGenerateRequest` (`pov_mode`, `length_preset`, `steering_note`, `keep_existing_title: bool = False`, `overwrite_user_edits: bool = False`)
  - `ChapterUpdateRequest` (`title: str | None = None`, `summary: str | None = None`, `novel_prose: str | None = None`)
  - `ChapterBoundaryUpdateRequest` (`end_turn_id: str`)
  - `ChapterSplitRequest` (`split_after_turn_id: str`)
  - `ChapterMergeRequest` (`merge_with: Literal["prev", "next"]`)

### 2.3 Active-Branch Bundle Integration (`backend/app/schemas/turn.py`, `frontend/src/types/turn.ts`)
- Add `chapters: list[CampaignChapterRecord] = Field(default_factory=list)` to `CampaignStateBundle`.
- **Branch visibility rule:** Because `turn_nodes` is a rooted tree, a chapter belongs to the active branch if and only if both `start_turn_id` and `end_turn_id` appear in `active_branch_turns` with `start_turn_depth <= end_turn_depth`.
- **Dynamic numbering:** Active-branch chapters are sorted chronologically by `start_turn_depth` and assigned `chapter_number = 1, 2, ..., N` dynamically on read, so diverging branches never collide on chapter numbers.

---

## 3. Strict Contiguity, Turn #0 & Boundary Lifecycle

1. **Strictly Contiguous from Turn #0:**
   - Chapter 1 always starts at **Turn #0** (`start_turn_id` = root turn of the campaign), collapsing cleanly from the opening scene.
   - Each subsequent closed chapter starts immediately at the turn following the previous chapter's `end_turn_id` along the active branch.
   - Overlaps and gaps between closed chapters are forbidden; turns after the final closed chapter remain open/unchaptered.
   - Creating a chapter requires at least 1 non-root turn on the branch (`end_turn_depth >= 1`).
2. **Special Turns (`__arrival__` and Turn #0):**
   - `__arrival__` (standalone map-move) turns within `[start_turn_id .. end_turn_id]` fold inside the chapter span cleanly and render as brief scene-transition cues rather than full dialogue turns in the novelizer transcript.
   - Turn #0 (`depth_index == 0`) is included as the opening scene in Chapter 1's transcript and collapsed span.
3. **Boundary Mutations (via `Story → Chapters`):**
   - **Reopen / Delete:** Permitted **only** on the **latest** closed chapter on the active branch (`is_latest_on_branch == True`). Deleting a chapter unfolds its turns back into the chat feed without deleting any turns.
   - **Merge:** Any chapter may be merged into its immediate `prev` or `next` neighbor on the branch. Merge concatenates existing prose cleanly (with a `\n\n---\n\n` separator if both have prose) or prompts the user to regenerate, and preserves `user_edited` if either side had manual edits.
   - **Split:** Any chapter spanning `>= 2` turns (with `split_after_turn_depth >= start_turn_depth` and `< end_turn_depth`, and for Chapter 1 not splitting Turn #0 into an empty/root-only chapter unless valid—specifically `split_after_turn_depth >= 1` when `start_turn_depth == 0`) can be split into two contiguous chapters at a chosen interior turn.
   - **Adjust End Boundary:**
     - The latest chapter's `end_turn_id` can move forward into unchaptered turns or backward (keeping at least 1 non-root turn).
     - Moving an interior chapter's `end_turn_id` shifts the boundary between it and its immediate `next` neighbor atomically so contiguity holds without gaps.
4. **Branching & Swiping Inside a Closed Chapter:**
   - Users may expand a collapsed chapter in chat and click **Branch** or **Swipe** on any turn inside it. Switching to a branch before that chapter's `end_turn_id` hides the chapter on the new branch while preserving it intact on the original branch.
5. **Turn Deletion Guard (`delete_campaign_last_turn` / `delete_campaign_turn`):**
   - Deleting a turn that is referenced as any chapter's `end_turn_id` is **blocked** (`409 Conflict` with a clear message instructing the user to reopen or adjust the chapter first).
   - `TurnCard.tsx` disables the last-turn `Delete` button with an explanatory tooltip when that turn closes a chapter.

---

## 4. Dedicated Token & Sampling Configuration

Mirror the existing `gm_*` overrides across `AppSettings` (`backend/app/config.py`), `user_model_settings` (`backend/app/db/schema.sql`, `schema_init.py`, `auth_users.py`), `backend/app/schemas/auth.py`, `backend/app/dependencies.py`, `backend/app/routers/settings.py`, and frontend Admin / Profile settings UI:

- `chapter_max_tokens: int = 4096` (`ge=512, le=16384`) — dedicated output token cap for chapter novelization.
- `chapter_context_size: int | None = None` (`None` = inherit `actor_profile.context_size`; when overridden, `ge=4096, le=131072`) — avoids unexpected Ollama `num_ctx` VRAM reloads/OOMs by default while allowing cloud API or high-VRAM users to raise the input window exclusively for chapters. Includes a helper tooltip noting Ollama KV-cache reload behavior when overridden.
- `chapter_temperature: float = 0.7` (`ge=0.0, le=2.0`) — dedicated sampling temperature for chapter novelization.

Expose `resolve_chapter_profile(eff: EffectiveModelSettings) -> ModelProfile` in `backend/app/dependencies.py` (returning `actor_profile` updated with `max_tokens=eff.chapter_max_tokens`, `temperature=eff.chapter_temperature`, and `context_size=eff.chapter_context_size or actor_profile.context_size`).

---

## 5. Novel Generation Pipeline, Prompts & Overflow Fallback

### 5.1 Customizable Prompt Templates (`backend/app/prompts/defaults.py`)
Register two new keys in `ALL_PROMPT_KEYS`, `DEFAULT_PROMPTS`, and `PROMPT_TEMPLATE_METADATA`:
- `PROMPT_KEY_CHAPTER_NOVELIZER = "chapter_novelizer_system"` — instructs the Actor (Prose) model to adapt interactive RPG turns into literary Markdown prose with sensory continuity, clean dialogue attribution, POV adherence (`{pov_directive}`), target length guidance (`{length_directive}`), optional user steering (`{steering_directive}`), and strict exclusion of meta/dice/UI artifacts.
- `PROMPT_KEY_CHAPTER_METADATA = "chapter_metadata_system"` — instructs the Clerk model to return `ChapterMetadataLLMOutput` (`title`: 2–7 word evocative chapter title; `summary`: single crisp 15–25 word evocative sentence for the collapsed Chapter Card).

### 5.2 Transcript Preparation (`backend/app/engine/chapter_novelizer.py`)
- Convert `[start_turn .. end_turn]` into a clean chronological scene transcript:
  - Map the player's actions/dialogue to the active Persona's `name` / `pronouns` (fallback `"the protagonist"` / `"they"`).
  - Omit `<cognition>` blocks, private NPC whispers (`whispers`), mechanical dice-roll banners, and raw OOC `[cue]` brackets.
  - Summarize `__arrival__` turns and first-visit arrival cards concisely as scene transitions.
- Compute `input_budget = max(1024, effective_context_size - chapter_max_tokens - prompt_overhead_tokens)` and compare against the formatted transcript token estimate.

### 5.3 Two-Part Generation & Multi-Chunk Overflow Fallback
1. **Actor (Prose) Streaming (`LLMClient.stream_chat`):**
   - Extend `LLMClient.stream_chat` to honor explicit `profile` overrides cleanly across all drivers (native Ollama `num_ctx`/`num_predict`, OpenAI-compat, OpenRouter, local relay).
   - **Single-pass mode** (when transcript fits `input_budget`): stream Markdown prose directly via SSE (`delta` events), deterministically stripping any leaked `<think>`, `<thought>`, `<reasoning>`, `<scratchpad>`, or `<cognition>` tags in a linear/ReDoS-safe stream filter.
   - **Multi-chunk mode** (automatic fallback when `estimated_input_tokens > input_budget`): partition the turn span into budget-safe contiguous scenes, draft each scene sequentially (passing a compact continuity tail from the previous drafted section), emit `phase` progress updates (`Drafting section 1/3...`), and stream/assemble the cohesive Markdown body.
2. **Clerk Structured Metadata Pass:**
   - After prose completes, call `complete_structured` with `ChapterMetadataLLMOutput` and explicit `required_properties=["title", "summary"]` (preserving user-supplied title if `keep_existing_title` or custom title was provided; deterministic fallback if Clerk fails or offline fallback is active).

### 5.4 Resilient SSE Lifecycle & Cancellation
- Confirming creation with generation persists the chapter row immediately (`status = 'generating'`), then opens the SSE stream (`POST /api/campaigns/{campaign_id}/chapters/{chapter_id}/generate/stream`) into `Story → Chapters`.
- A **Stop / Cancel** control aborts the stream cleanly; on cancellation or LLM failure, the chapter boundary stays intact (`status = 'draft'` on cancel with any partial text saved, or `status = 'error'` with a safe error message), allowing the user to **Retry** or edit manually.

---

## 6. UI/UX Requirements

### 6.1 Story Modal `Chapters` Tab (`frontend/src/components/story/StoryModal.tsx`)
- Add `"chapters"` as the leading tab in `StoryModal` (`StoryModalTab = "chapters" | "summary" | "major_events" | "timelines" | "bookmarks"`), paired with `MechanicsHelpButton` (`topicId="timelines-chapters"`).
- Layout:
  - Left/top chapter index listing active-branch chapters (`Chapter N — Title`, turn span `#0–#12`, status pill if `generating`/`draft`/`error`) + **New Chapter** action (contiguous end-turn selector from remaining open turns) + **Export Story (.md)** button.
  - Main reader/editor pane:
    - Live streaming view with progress banner (`Generating Chapter N...` / `Section 1/3`) and **Stop** button while `status === 'generating'`.
    - Clean formatted Markdown novel reader (`renderFormattedProse` / chapter reader styling) + **Edit** toggle for `Title`, one-line `Summary`, and Markdown `Novel Prose` (marks `user_edited = true`).
    - Actions: **Regenerate** (opens quick options for steering note, POV, length, and confirms overwrite if `user_edited` is true), **Split** (pick interior turn), **Merge** (with previous or next chapter), **Adjust End Turn**, and **Reopen Chapter** (enabled on latest chapter only).

### 6.2 Turn Card Shortcut & Shared Create/Close Modal
- In `TurnCard.tsx`, render a compact **Close Chapter** icon button beside the top-left Bookmark button **only** on unchaptered, non-root, non-arrival turns.
- Clicking it (or clicking **New Chapter** in `Story → Chapters`) opens a shared lightweight **Close / Create Chapter Modal** (`frontend/src/components/story/ChapterCreateModal.tsx`):
  - Displays the locked contiguous turn range (`Turns #start–#end`, turn count) and an input-token estimate badge (indicating `Single-pass` vs. `Auto multi-chunk (N sections)`).
  - Optional custom `Title`, optional `Steering Note` (e.g., *"tighter pacing, focus on the interrogation"*), `POV` selector (`3rd person past` default / `1st person` / `2nd person`), and `Length` selector (`Concise` / `Standard` / `Detailed`).
  - Two primary actions: **"Generate with Prose LLM"** (persists + opens `Story → Chapters` live stream) and **"Create Manual / Fold Only"** (persists `status = 'draft'` immediately and collapses in chat).

### 6.3 Chat Feed Folding (`ChatStage.tsx` & `ChapterCard.tsx`)
- On campaign load (and campaign switch), all closed chapters render **collapsed by default** via ephemeral React state (`Record<string, boolean>`, never stored in DB)—even when the active leaf turn sits inside the final closed chapter.
- **Chapter Card (`ChapterCard.tsx`)**:
  - Compact header bar showing `Chapter N`, `Title`, turn span badge (`Turns #0–#14 · 15 turns`), status indicator (if `generating`/`draft`/`error`), and **one-line evocative `Summary`**.
  - Primary controls: **Expand / Collapse** button (toggles inline rendering of all `TurnCard`s in that chapter) and **Open Chapter** button (opens `StoryModal` directly to `chapters` tab focused on that chapter).
- **Auto-Expand on Jump-to-Turn:** When `scrollTargetTurn` targets any turn inside a collapsed chapter (from Bookmarks, Major Events, or the Branch Graph), `ChatStage` automatically sets that chapter expanded before scrolling to and highlighting the target turn.

---

## 7. Export, Import & Documentation

- **`.zcc` Campaign Export/Import (`backend/app/services/zcc_campaign_io.py`):**
  - Export `campaign_chapters` in the campaign manifest JSON.
  - Remap `start_turn_id` and `end_turn_id` using `turn_id_map` on import; skip gracefully when importing older `.zcc` archives without `campaign_chapters`.
- **Story Markdown Export:**
  - Pure frontend helper `formatCampaignStoryMarkdown(campaignName, chapters)` concatenating active-branch chapters (`# <Campaign Name>`, `## Chapter N: Title`, `*Summary*`, prose body) into a downloadable `.md` file.
- **In-App Game Mechanics Codex:**
  - Add `timelines-chapters` to `MechanicsTopicId` (`frontend/src/types/mechanics.ts`), `frontend/src/components/world/mechanics/mechanicsCatalog.ts`, and `backend/app/reference/game_mechanics_catalog.json`.
- **User-Facing Wiki (`../cybercantina-wiki`):**
  - Planned updates recorded in `PLAN.md` and applied at merge time.
