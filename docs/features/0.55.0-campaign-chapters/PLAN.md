---
feature: campaign-chapters
target_version: 0.55.0
document_type: plan
status: completed
last_updated: 2026-11-28
---

# Implementation Plan — User-Defined Campaign Chapters

## Step 1: Worktree & Feature Spec Package
- [x] Create isolated worktree `.worktrees/campaign-chapters` on branch `feat/campaign-chapters`
- [x] Author `FRD.md` (`docs/features/TBD-campaign-chapters/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-campaign-chapters/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-campaign-chapters/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Database Schema, Migration & Repository (`ChaptersMixin`)
- [x] Add `campaign_chapters` table & indexes to `backend/app/db/schema.sql`, and `chapter_max_tokens`, `chapter_context_size`, `chapter_temperature` columns to `user_model_settings`
- [x] Add idempotent `CREATE TABLE IF NOT EXISTS campaign_chapters` + `ALTER TABLE user_model_settings ADD COLUMN ...` migrations in `backend/app/db/repos/schema_init.py`
- [x] Create `backend/app/db/repos/chapters.py` (`ChaptersMixin`) and wire into `backend/app/db/repos/__init__.py` and `CantinaRepository`:
  - `list_campaign_chapters_for_branch(campaign_id, branch_turns)` with dynamic `chapter_number` and `is_latest_on_branch`
  - `create_campaign_chapter(...)` enforcing strict contiguity from Turn #0 and branch ancestor validity
  - `update_campaign_chapter_content(...)`, `update_campaign_chapter_generation(...)`
  - `update_campaign_chapter_boundary(...)`, `split_campaign_chapter(...)`, `merge_campaign_chapters(...)`, `delete_latest_campaign_chapter(...)`
- [x] Wire `chapters` into `get_campaign_state_bundle` (`backend/app/db/repos/turns.py`) and guard `delete_campaign_last_turn` / `delete_campaign_turn` when a turn is a chapter's `end_turn_id`

## Step 3: Backend Leaf Schemas, Dedicated Chapter Settings & Prompt Templates
- [x] Create leaf schema module `backend/app/schemas/chapter.py` (`CampaignChapterRecord`, `ChapterMetadataLLMOutput`, request/response schemas) and add `chapters: list[CampaignChapterRecord]` to `CampaignStateBundle` (`backend/app/schemas/turn.py`)
- [x] Add `chapter_max_tokens` (default `4096`, `512–16384`), `chapter_context_size` (default `None`, `4096–131072`), and `chapter_temperature` (default `0.7`, `0.0–2.0`) to:
  - `backend/app/config.py` (`AppSettings`)
  - `backend/app/schemas/auth.py` (`UserModelSettingsPayload`, `ProfileModelSettingsResponse`)
  - `backend/app/db/repos/auth_users.py`
  - `backend/app/dependencies.py` (`EffectiveModels` + `resolve_chapter_profile`)
  - `backend/app/routers/settings.py`
- [x] Add `PROMPT_KEY_CHAPTER_NOVELIZER` (`chapter_novelizer_system`) and `PROMPT_KEY_CHAPTER_METADATA` (`chapter_metadata_system`) to `backend/app/prompts/defaults.py` (`ALL_PROMPT_KEYS`, `FACTORY_DEFAULT_PROMPTS`, `PROMPTS_METADATA`)

## Step 4: Novelization Engine & Streaming Overrides
- [x] Verify `LLMClient.stream_chat` (`backend/app/engine/llm_client.py`) applies `profile` `max_tokens`, `context_size`, and `temperature` overrides across all drivers
- [x] Create `backend/app/engine/chapter_novelizer.py` (and register in `backend/tach.toml`):
  - Clean transcript builder (Turn #0 + `__arrival__` transitions, persona name/pronoun mapping, stripping `<cognition>`, whispers, dice banners, and raw `[cue]` brackets)
  - Token estimator & chunk planner (`estimate_chapter_generation`)
  - Linear ReDoS-safe reasoning/tag sanitizer for streamed Markdown prose
  - Single-pass SSE prose streamer + automatic multi-chunk drafting & stitching fallback when `estimated_input_tokens > input_budget`
  - Fast Clerk `complete_structured` metadata pass (`ChapterMetadataLLMOutput` with explicit `required_properties=["title", "summary"]`) + offline heuristic fallback

## Step 5: REST & SSE Chapter Routes & `.zcc` Campaign Import/Export
- [x] Create `backend/app/routers/campaign_routes/chapter_routes.py` (wired in `campaign_routes/__init__.py` and `backend/tach.toml`) exposing:
  - `POST /api/campaigns/{campaign_id}/chapters/estimate`
  - `POST /api/campaigns/{campaign_id}/chapters`
  - `POST /api/campaigns/{campaign_id}/chapters/{chapter_id}/generate/stream` (SSE streaming with cancel/error draft persistence and `sanitize_log_value` / safe error payloads)
  - `PATCH /api/campaigns/{campaign_id}/chapters/{chapter_id}`
  - `PATCH /api/campaigns/{campaign_id}/chapters/{chapter_id}/boundary`
  - `POST /api/campaigns/{campaign_id}/chapters/{chapter_id}/split`
  - `POST /api/campaigns/{campaign_id}/chapters/{chapter_id}/merge`
  - `DELETE /api/campaigns/{campaign_id}/chapters/{chapter_id}`
- [x] Surface `409 Conflict` cleanly on `delete_campaign_last_turn` / `delete_campaign_turn` when deleting a chapter-closing turn
- [x] Update `backend/app/services/zcc_campaign_io.py` to export `campaign_chapters` and remap `start_turn_id` / `end_turn_id` via `id_remap` on `.zcc` campaign import

## Step 6: Frontend Types, API, Settings UI & Pure Chapter Helpers
- [x] Create `frontend/src/types/chapter.ts` and update `frontend/src/types/turn.ts` (`CampaignStateBundle.chapters`), `frontend/src/types/auth.ts`, `frontend/src/types/providers.ts`, and `frontend/src/types/index.ts`
- [x] Create `frontend/src/api/chapters.ts` (estimate, create, SSE stream with `AbortController`, update, boundary, split, merge, delete) and export via `frontend/src/api/index.ts`
- [x] Wire `chapter_max_tokens`, `chapter_context_size`, and `chapter_temperature` into `AdminModelsTab.tsx`, `ProfileBehaviorCards.tsx`, `ProfilePreferencesTab.tsx`, and `frontend/src/utils/profilePreferences.ts` (including local Ollama `num_ctx` reload tooltip)
- [x] Create pure helpers `frontend/src/components/story/chapterHelpers.ts` (feed grouping into contiguous `ChapterFeedSegment` + open turns, `findChapterForTurnId`, contiguous boundary validation, `formatCampaignStoryMarkdown`)

## Step 7: Chat Feed Folding, Turn Card Shortcut & Create Modal
- [x] Create `frontend/src/components/chat/ChapterCard.tsx` displaying `Chapter N`, `Title`, 1-line evocative `Summary`, turn span badge, status indicator, **Expand / Collapse**, and **Open Chapter**
- [x] Create `frontend/src/components/story/ChapterCreateModal.tsx` (contiguous range summary, token/chunk estimate badge, optional title/steering, POV & length selectors, **"Generate with Prose LLM"** vs. **"Create Manual / Fold Only"**)
- [x] Update `TurnCard.tsx`:
  - Add compact **Close Chapter** icon beside the top-left Bookmark button (only on unchaptered, non-root, non-arrival turns)
  - Disable `Delete` with tooltip when the last turn closes a chapter
- [x] Update `ChatStage.tsx` & `App.tsx`:
  - Render closed chapters collapsed by default via ephemeral React state (reset on campaign switch)
  - Auto-expand containing chapter when `scrollTargetTurn` navigates to a turn inside a collapsed chapter
  - Add chapter styling in `frontend/src/styles/14-story-and-bookmarks.css`, `09-providers-and-models.css`, and `15-responsive.css`

## Step 8: Story Modal `Chapters` Tab & In-App Game Mechanics Sync
- [x] Update `frontend/src/components/story/StoryModal.tsx` & create `StoryChaptersTab.tsx`:
  - Add `"chapters"` tab with live SSE streaming reader, **Stop**, inline editing (`Title`, `Summary`, Markdown `Novel Prose`), **Regenerate** (with `user_edited` overwrite confirmation), **Split**, **Merge**, **Move End Turn**, **Reopen Chapter**, **New Chapter** picker, and **Export Story (.md)**
- [x] Update `frontend/src/types/mechanics.ts` (`MechanicsTopicId`), `frontend/src/components/world/mechanics/mechanicsCatalog.ts`, and `backend/app/reference/game_mechanics_catalog.json` with `timelines-chapters`

## Step 9: Tests & Full Verification Gate
- [x] Backend pytest suite (`backend/tests/test_campaign_chapters.py`)
- [x] Frontend Vitest suite (`frontend/src/components/__tests__/campaignChapters.test.tsx`)
- [x] Run required checks inside `.worktrees/campaign-chapters`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Step 10: Planned `../cybercantina-wiki` Updates (Applied at Merge Time)
- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: document `Story → Chapters`, inline collapsible Chapter Cards in chat, Turn Card Close Chapter shortcut, Split/Merge/Adjust/Reopen, and Export Story (`.md`).
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: note default-collapsed Chapter Cards in long campaigns and quick access to `Story → Chapters`.
- [x] `../cybercantina-wiki/Context-Sizing-and-Performance.md` & `../cybercantina-wiki/Providers-Models-and-Embeddings.md`: document `chapter_max_tokens`, `chapter_context_size` (with Ollama `num_ctx` VRAM guidance), `chapter_temperature`, and automatic multi-chunk fallback.
- [x] `../cybercantina-wiki/Prompt-Customization-and-Presets.md`: document the customizable `chapter_novelizer_system` and `chapter_metadata_system` prompt templates.
- [x] `../cybercantina-wiki/Importing-and-Exporting.md`: document `.zcc` campaign chapter round-tripping and Story Markdown export.
