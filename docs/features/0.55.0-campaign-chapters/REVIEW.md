---
feature: campaign-chapters
target_version: 0.55.0
document_type: review
status: completed
last_updated: 2026-11-28
---

# Pre-Implementation Architectural Review — User-Defined Campaign Chapters

## Architectural Traps & Mitigations

### 1. Strict RAG, Lore & Turn-Execution Isolation
- **Trap:** Storing chapters in `lore_nodes` or indexing chapter prose into `vector_entries` would cause novelized literary prose (and user-edited retcons) to surface during semantic memory recall, inflate Zone 2 token usage, pollute World Codex counts, and leak 3rd-person narrative into 2nd-person RP turns.
- **Mitigation:**
  - Persist chapters exclusively in a dedicated `campaign_chapters` SQLite table (`backend/app/db/schema.sql`).
  - Never create `lore_nodes` or `vector_entries` rows for chapters, and never inject `campaign_chapters` into `phase2_context`, `phase3_cognition`, `phase5_clerk`, or `gm_talk` in v1.

### 2. Local Ollama `num_ctx` Reload & VRAM OOM Trap
- **Trap:** `LLMClient` forwards `profile.context_size` as `options.num_ctx` to native Ollama (`backend/app/engine/llm_client.py`). If normal RP uses `12288` and chapter generation hardcodes a larger `chapter_context_size` (e.g., `32768`), Ollama unloads and reloads the model in VRAM on chapter generation and *again* on the next RP turn—causing 15–30s stalls or GPU OOMs.
- **Mitigation:**
  - Default `chapter_context_size` to `None` ("Inherit Actor context size") across `AppSettings`, `user_model_settings`, and UI settings.
  - Allow explicit overrides (`4096–131072`) for cloud APIs or high-VRAM setups, paired with a clear UI hint warning local Ollama users about KV-cache reallocation.
  - Keep `chapter_max_tokens` separate (default `4096`, range `512–16384`) and pass an explicit `resolve_chapter_profile()` `ModelProfile` to `LLMClient.stream_chat` so regular RP `actor_profile.max_tokens` (`1024`) stays untouched.

### 3. Cramming Long Novel Prose Into Constrained JSON Schemas
- **Trap:** Requesting `{title, summary, novel_prose}` inside `complete_structured` fails frequently on local 12B models (unclosed strings/escapes across 1,500+ words, `max_tokens` exhaustion, and zero streaming feedback during 30–60s generations).
- **Mitigation:**
  - Split generation into two clean steps:
    1. **Actor (Prose) LLM** streams plain Markdown prose directly via `LLMClient.stream_chat`.
    2. **Clerk LLM** runs a fast `complete_structured` call on `ChapterMetadataLLMOutput` with explicit `required_properties=["title", "summary"]` to produce the short title and 1-line summary (with deterministic fallback if offline or error).

### 4. Turn-Tree Contiguity, Branch Safety & Turn Deletion Integrity
- **Trap:**
  - Relying on `depth_index` integers breaks across sibling branches (`depth_index` 1..N is non-unique per campaign).
  - Storing a static unique `chapter_number` per campaign collides across diverging branches.
  - Allowing `delete_campaign_last_turn` on a turn that closes a chapter would silently trigger `ON DELETE CASCADE` on `campaign_chapters`, destroying the chapter and any manual user edits.
- **Mitigation:**
  - Anchor chapters by `(start_turn_id, end_turn_id)` and filter on read against `active_branch_turns` (requiring `start_turn_id` to be an ancestor of `end_turn_id` on the active branch).
  - Compute `chapter_number` (`1..N`) and `is_latest_on_branch` dynamically on read along the active branch.
  - Enforce strict contiguity from Turn #0 on every `create`, `split`, `merge`, and `boundary` update inside an explicit SQLite transaction (`BEGIN IMMEDIATE`).
  - Guard `delete_campaign_last_turn` and `delete_campaign_turn` (`backend/app/db/repos/turns.py` / `crud_and_state.py`) to reject (`409 Conflict`) deleting any turn referenced as `end_turn_id` in `campaign_chapters`, and disable the `TurnCard` Delete button with a clear tooltip.

### 5. Streaming Cancellation, Error Exposure & Gate Locking
- **Trap:**
  - Holding `campaign_turn_gate` across a 60-second multi-chunk novelization stream blocks legitimate state checks or risks lock contention on abort.
  - Returning raw `str(exc)` in SSE error payloads triggers CodeQL `py/stack-trace-exposure`, and uncleaned dynamic IDs in logs trigger `py/log-injection`.
- **Mitigation:**
  - Acquire `campaign_turn_gate` only during the brief initial chapter row creation (`status='generating'`) and final persistence/status update (`ready`/`draft`/`error`), validating that `end_turn_id` still exists before committing.
  - Handle `asyncio.CancelledError` / client disconnect cleanly in the SSE generator, persisting `status='draft'` (preserving partial streamed text if substantial, or keeping prior prose on regenerate) so the chapter boundary is never lost.
  - Sanitize all logged identifiers with `sanitize_log_value` (`backend/app/security/log_sanitize.py`) and emit only safe, bounded error messages in SSE `error` packets and `error_message`.

### 6. ReDoS-Safe Deterministic Sanitization & Multi-Chunk Stitching
- **Trap:** Leaked `<think>` / `<thought>` / `<cognition>` tags or `[cue]` markers stripped with greedy/overlapping regexes (`<tag>(.*?)</tag>` or `\s*(.*?)`) risk `py/polynomial-redos` on long chapters, and naive `[^>]+` strips literal `<` comparisons.
- **Mitigation:**
  - Reuse/extend linear `.find()`-based tag stripping (mirroring `ReasoningTagStreamFilter` in `gm_talk.py` and strict HTML tag matching in `backend/app/schemas/`).
  - Reserve generous token headroom (`prompt_overhead + continuity_tail + chapter_max_tokens`) when computing `input_budget`, and enforce a deterministic cap on single-turn oversize truncation so a pathological 10k-token turn never loops infinitely in chunking.

### 7. `ChatStage` Collapse State & Deep-Link Scroll Interactions
- **Trap:**
  - Collapsing closed chapters by default breaks `scrollTargetTurn` navigation from Bookmarks, Major Events, and the Branch Graph if the target `TurnCard` is unmounted inside a collapsed chapter.
  - Keeping collapse state in the database would violate "collapsed by default on campaign open".
  - Rendering `TurnCard` `isLastTurn` checks against a subset array instead of `bundle.active_branch_turns` would hide `Edit`/`Delete` on the leaf turn when its chapter is expanded.
- **Mitigation:**
  - Store `expandedChapterIds: Record<string, boolean>` strictly in ephemeral React state in `ChatStage.tsx`, resetting cleanly when `bundle.campaign.id` changes.
  - In `ChatStage.tsx`, when `scrollTargetTurn` changes, look up whether `scrollTargetTurn.turnId` falls inside a closed chapter and automatically set `expandedChapterIds[chapter.id] = true` before running `scrollIntoView`.
  - Pass the full `bundle.active_branch_turns` index (`turnIdx`) into `TurnCard` even when rendered inside an expanded `ChapterCard`, and render `__arrival__` turns inside expanded chapters via `TurnCard` identically to unchaptered turns.

### 8. Layering (`tach.toml`), Architecture Docs, CSS Audit & Node-Only Vitest
- **Trap:**
  - Importing `app.db` or `app.engine` from `backend/app/schemas/chapter.py` fails `tach check`.
  - Adding new routes in `chapter_routes.py` without regenerating `docs/architecture/` fails `generate_arch_docs.py --check`.
  - Inline hex colors or `!important` fail `npm run css:audit`; DOM-dependent tests fail in Node-only Vitest.
- **Mitigation:**
  - Keep `backend/app/schemas/chapter.py` strictly leaf-layered (`depends_on = ["app.config"]` via `app.schemas`).
  - Register `app.engine.chapter_novelizer` and `app.routers.campaign_routes.chapter_routes` in `backend/tach.toml`, export `ChaptersMixin` in `backend/app/db/repos/__init__.py`, and import `chapter_routes` in `backend/app/routers/campaign_routes/__init__.py`.
  - Place new CSS rules in `frontend/src/styles/14-story-and-bookmarks.css`, `04-chat-and-turns.css`, and `15-responsive.css` using `00-tokens.css` variables.
  - Keep pure chapter layout/range/Markdown-export logic in `frontend/src/components/story/chapterHelpers.ts` tested with Vitest + `ReactDOMServer.renderToStaticMarkup` for `ChapterCard`, `ChapterCreateModal`, and `StoryModal`.
