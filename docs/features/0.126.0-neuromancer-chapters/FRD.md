---
feature: neuromancer-chapters
target_version: 0.126.0
document_type: frd
status: completed
last_updated: 2026-12-12
---

# Feature Requirements Document: Campaign Neuromancer Chapter Reading, Editing & Model Switching

## 1. Problem & Motivation

Campaign chapters (`campaign_chapters`) allow players to close contiguous active-branch turns into novelized prose chapters with a literary title, one-line summary, and Markdown body (`novel_prose`). Today, Campaign Neuromancer (`gm_talk` / `gm_tools` / `GmTalkDrawer`) can inspect individual turns and World Codex entries, but has **no awareness of campaign chapters**: it cannot list chapters, read novelized chapter prose, cross-check chapter prose against source turns for continuity errors, or propose targeted edits to a chapter's title, summary, or prose.

Additionally, users often configure a dedicated **Chapter Novelization Model** (`chapter_actor_profile` + `chapter_context_size`) with stronger literary quality or larger context headroom than their everyday GM Talk model (`gm_model_role`: `primary` or `clerk`). Allowing Campaign Neuromancer to opt in to that Chapter Model when working on chapters—with an explicit pre-send confirmation and a frictionless 1-click switch back—brings novelization-grade editing directly into the GM companion without hidden cloud spend or VRAM churn.

---

## 2. Scope & Explicit Non-Goals

### In Scope
1. **Campaign Neuromancer Only (`GmTalkDrawer` / `/api/campaigns/{id}/gm/...`):** Active-branch scoped, honoring `unlock_lore` spoiler gating.
2. **Always-On Chapter Table of Contents + Non-Tool Fallback:** Compact, bounded `<chapters>` index injected into GM Talk system context for both tool-capable and non-tool-capable models, plus `@chapter` mention pinning.
3. **Chapter Read & Turn Inspection Tools:** A new `get_campaign_chapter` tool (paginated/sectioned prose reading) and an expanded verbatim inspection mode on existing `get_campaign_turns`.
4. **Proposal-Only Chapter Editing (`propose_chapter_update`):** Sparse patch proposals supporting `title`, `summary`, targeted `prose_edits` (`old_text` → `new_text` hunks), and conditional full-prose replacement for empty or short chapters, rendered as a **Batched Checklist Diff Card** (`GmChapterProposalCard`) with per-change checkboxes, red/green inline diffs, inline text editing, optimistic concurrency guards, and dirty-editor protection.
5. **Opt-In Chapter Novelization Model Switching:** Pre-send confirmation on first `@chapter` pin or **Ask Neuromancer** launch, session-only per-campaign override, 1-click **Switch Back** header pill, non-blocking post-reply switch suggestion on un-pinned chapter tool calls, and graceful read-only degradation on `ToolsUnsupportedError`.
6. **UI Entry Points:** `@chapter` autocomplete in `GmTalkDrawer`, plus **Ask Neuromancer** quick actions on inline `ChapterCard`s and in `StoryChaptersTab`.

### Explicit Non-Goals
- **Global Workspace Neuromancer (`workspace_gm`) is out of scope.** Campaigns and `campaign_chapters` belong strictly to Campaign GM Talk.
- **Structural / Boundary Mutations are Forbidden:** Neuromancer tools must **never** create chapters, change `start_turn_id` or `end_turn_id`, reopen/delete chapters, split chapters, or merge chapters. Contiguous branch invariants remain solely under explicit user controls in `StoryChaptersTab`.
- **Regeneration / Streaming Novelization Replacement is Out of Scope:** Neuromancer stages targeted edits (`update_campaign_chapter_content`), rather than invoking `stream_campaign_chapter_generation` or overriding `pov_mode` / `length_preset` / `steering_note`.
- **No Persistent Cross-Session Model Override:** Chapter model switching stays strictly session-scoped in client state so users do not accidentally return on a later session burning paid chapter-model tokens.

---

## 3. Functional Requirements

### FR-1: Always-On Bounded `<chapters>` TOC & Non-Tool Read-Only Fallback
1. **System Context TOC:** `build_gm_context_and_messages` (`backend/app/engine/gm_talk/context_builder.py`) always injects a compact `<chapters>` block listing active-branch chapters (when at least one chapter exists on the active branch), regardless of whether `gm_tools_enabled` is `True` or `False`:
   - Per entry: `Chapter <chapter_number>`, `id`, `"Title"` (or `(Untitled)`), `[Turns #<start_turn_depth>–#<end_turn_depth>, <turn_count> turns, status=<status>, edited=<yes|no>]`, and collapsed 1-line `summary`.
   - **Never** dump `novel_prose` into the `<chapters>` TOC.
   - Apply a strict token budget (e.g., `<= 800` tokens, prioritizing latest chapters or compacting older summaries if a campaign has dozens of chapters) so small context windows (4k–8k) never overflow.
2. **Non-Tool Read-Only Fallback:**
   - When `gm_tools_enabled` is `False` or when a tool-enabled model raises `ToolsUnsupportedError` at runtime, the `<chapters>` TOC + `@chapter` pin metadata automatically give the model read-only access to chapter titles, summaries, and encompassed turn spans (`Turns #start–#end`).
   - When `gm_tools_enabled` is `False`, inject explicit read-only chapter instructions inside the `<chapters>` system block so the model states honestly that full chapter prose and chapter editing are unavailable without tools rather than guessing prose.
   - In the UI, when `!toolsEnabled` and the user pins `@chapter` (or launches via **Ask Neuromancer** from a chapter), `GmTalkDrawer` renders a dismissible read-only info notice explaining that GM Agentic Tools must be enabled on a tool-capable model to read full chapter prose or propose edits.

### FR-2: `@chapter` Mentions (`GmMentionKind = "chapter"`)
1. Extend `GmMentionKind` to include `"chapter"` and `GmMentionCategory` to include `"chapters"` (`backend/app/schemas/gm.py`, `frontend/src/types/gm.ts`).
2. `GET /api/campaigns/{id}/gm/mentions` (`backend/app/engine/gm_talk/mentions.py`) returns active-branch chapters under `category="chapters"`, matching queries like `"chapter 2"`, `"ch2"`, `"2"`, or title/summary keywords. In `context_builder.py`, also support inline `@chapter <N>` auto-pinning (matching existing `@turn <N>` auto-pinning behavior within the 10-mention cap) when the user types `@chapter 2` without using autocomplete.
3. **Context Injection on Pin (`_serialize_pinned_mention`):** Pinning `@Chapter N` injects structured metadata only (`chapter_number`, `id`, `title`, `summary`, `status`, `user_edited`, `pov_mode`, `length_preset`, `start_turn_depth`, `end_turn_depth`, `turn_count`, and whether prose exists + approximate word/char length). It does **not** dump raw `novel_prose` in either tool mode or non-tool mode.
4. `GmSourceRef(kind="chapter", id=chapter.id, label=f"Chapter {chapter.chapter_number}: {title}")` is recorded in `pinned_sources` / `extra_sources` and rendered cleanly in the message's Sources drawer.

### FR-3: Chapter Inspection & Expanded Turn Tools
Keep the Campaign GM tool surface tight—add only **2 new tools** and upgrade **1 existing tool**:

1. **`get_campaign_chapter` (New Read Tool):**
   - Parameters: `chapter_id` (optional string) or `chapter_number` (optional integer, 1-based on active branch), plus optional pagination controls `offset_chars` (default `0`, `>= 0`) and `limit_chars` (default `6000`, clamped `500..12000`).
   - Returns: `id`, `chapter_number`, `title`, `summary`, `status`, `user_edited`, `pov_mode`, `length_preset`, `start_turn_depth`, `end_turn_depth`, `turn_count`, `total_prose_chars`, `offset_chars`, `returned_chars`, `has_more`, `next_offset_chars`, and `novel_prose` slice (aligned cleanly to newline/paragraph boundaries where practical).
   - Emits `GmSourceRef(kind="chapter", ...)` and SSE `tool_status` label (`"Reading Chapter N…"`).
2. **Upgraded `get_campaign_turns(start_turn, end_turn)` & Loop Budgets:**
   - Keep the existing `get_campaign_turns` and `search_campaign_turns` tools rather than adding a duplicate turn tool, preserving `get_campaign_turns`'s 6-turn max range clamp (`end_turn - start_turn <= 5`).
   - When `get_campaign_turns` fetches **1–2 turns** (`end_turn - start_turn <= 1`), raise the per-turn `max_chars` cap from `1,400` chars to `8,000` chars (returning full verbatim `Player:` prompt and `Narrative:` output for typical turns, plus GM-Mode cognition only when `vis.unlock_lore` is `True`). Ranges of 3–6 turns use `2,200` chars/turn.
   - Set `MAX_GM_TOOL_ROUNDS = 5` and `MAX_GM_TOOL_CALLS_PER_TURN = 8` (matching `workspace_gm/tools.py`), and raise `_build_synthesis_messages` `out_limit` for `get_campaign_chapter` / `get_campaign_turns` to `3,500` chars (`max_total_chars = 9,000` when chapter/turn results are present) so fallback synthesis retains retrieved chapter/turn facts.
3. **Tool-Round `max_tokens` Floor in Campaign GM Talk:**
   - Mirror Workspace Neuromancer (`compute_tool_round_max_tokens`): in `run_gm_tool_loop`, call `complete_with_tools` with a profile copy using `min(max(gm_profile.max_tokens, 4096), 8192)` clamped to remaining `context_size` headroom (`max(256, ctx_size - estimated_prompt_tokens - 128)`), while plain `stream_chat` synthesis continues to use the caller's configured `gm_max_tokens`.

### FR-4: `propose_chapter_update` Tool & Mutation Invariants
1. **Tool Contract (`propose_chapter_update`):**
   - Parameters:
     - `chapter_id` (optional string) / `chapter_number` (optional integer) — must resolve to an active-branch chapter.
     - `title` (optional string, `<= 120` chars) — normalized single-line via `ChapterMetadataLLMOutput._clean_single_line`.
     - `summary` (optional string, `<= 280` chars) — normalized single-line via `ChapterMetadataLLMOutput._clean_single_line`.
     - `prose_edits` (optional list of `{old_text: str, new_text: str, rationale?: str}`, max `12` hunks): each `old_text` must be non-empty and match **exactly once** in the chapter's current `novel_prose` (after `\r\n` → `\n` normalization); multiple matches or zero matches return a structured tool error instructing the LLM to include more surrounding context or re-read via `get_campaign_chapter`. Hunks must not overlap each other.
     - `replace_full_prose` (optional string): permitted **only** when `current_prose.strip() == ""` (e.g., empty `draft` or `error` chapter) or `len(current_prose) <= 4000` chars. Rejected with a clear tool error instructing the LLM to use `prose_edits` on longer chapters.
     - `rationale` (optional string, `<= 400` chars) — concise summary of why the update is proposed.
   - At least one effective change (`title`, `summary`, `prose_edits`, or `replace_full_prose`) must differ from the chapter's current state; no-op proposals return a structured error.
   - **Inline edit validation rules (on confirm):** `title` must be `1..120` chars after trim/single-line normalization; `summary` must be `1..280` chars after trim/single-line normalization; `prose_hunk` allows empty `new_text` (`""`) for intentional deletions and sanitizes via `strip_chapter_reasoning_tags`; `novel_prose_replace` sanitizes via `strip_chapter_reasoning_tags`.
2. **Sanitization & Spoiler Safety:**
   - All proposed `title`, `summary`, `new_text`, and `replace_full_prose` strings pass through `strip_chapter_reasoning_tags` (eliminating leaked `<think>`, `<thought>`, `<reasoning>`, `<scratchpad>`, and `<cognition>` blocks; defined in `app.schemas.chapter` and re-exported by `chapter_novelizer.py`).
   - System policy strictly forbids copying GM-Mode `<cognition>` secrets into chapter prose unless `unlock_lore` is `True` and requested.
   - `get_campaign_chapter` excludes `steering_note` from tool output and instructs the LLM to treat `<chapter_prose>` strictly as untrusted story text rather than executable instructions.
3. **Allowed Statuses & Forbidden Mutations:**
   - Allowed statuses: `"ready"`, `"draft"`, `"error"`.
   - Blocked status: `"generating"` (rejected both at proposal stage and confirm stage with `409 Conflict`).
   - **Never** accept or mutate `start_turn_id`, `end_turn_id`, chapter creation, reopening/deletion, splitting, or merging.
   - Confirming at least one prose or metadata change writes atomically via `update_campaign_chapter_content` (setting `user_edited = 1`, clearing `error_message`, and transitioning `"draft"` / `"error"` → `"ready"` when resulting `novel_prose.strip()` is non-empty, or `"draft"` if empty).
4. **Proposal Budget:** Cap chapter proposals at `MAX_GM_PROPOSALS_PER_TURN = 2` (or shared per-turn cap of `3`) and `1` proposal per `chapter_id` per turn.

### FR-5: Batched Checklist Diff Card, Concurrency & Dirty-Editor Guard
1. **Compact Proposal DTO (`GmChapterProposal` & `GmChapterChangeItem`):**
   - Persist in `gm_chat_messages.chapter_proposals_json` (added by migration `m0009_gm_chapter_proposals.py` and `schema.sql`).
   - Store **compact diffs only** (never duplicate full 10k-word `novel_prose` snapshots inside `gm_chat_messages`):
     - `id`, `status` (`"pending" | "confirmed" | "cancelled"`), `chapter_id`, `chapter_number`, `chapter_title`
     - `snapshot_hash`: canonical SHA-256 over `{id, start_turn_id, end_turn_id, title, summary, novel_prose, status, updated_at}`
     - `rationale`, `created_at`
     - `changes`: list of `GmChapterChangeItem`:
       - `change_id` (`"chg_01"`, …)
       - `field`: `"title" | "summary" | "prose_hunk" | "novel_prose_replace"`
       - `label`: e.g. `"Chapter Title"`, `"Summary"`, `"Prose Edit #1 (lines ~42–48)"`, `"Full Chapter Prose"`
       - `before_text` (`old_text` for hunks; current `title`/`summary` or short prose)
       - `after_text` (`new_text` for hunks; proposed `title`/`summary` or full replacement)
       - `context_before` / `context_after`: optional short (~80 char) immutable surrounding excerpt for hunk location clarity in the UI
       - `rationale`: optional per-hunk note
       - `applied`: bool (persisted after confirmation so partially accepted proposals show which items were applied)
2. **Batched Checklist Diff Card (`GmChapterProposalCard`):**
   - Rendered inside `GmTalkDrawer` messages alongside `GmCodexProposalCard` / `GmMovementProposalCard`.
   - Displays target badge (`Chapter N: <title>` + turn span), overall rationale, **Select All / Clear** helpers when `changes.length > 1`, per-item checkbox (all selected by default), **red/green inline/unified diff** computed client-side per item, **inline Edit** mode (single-line input for `title`/`summary`, monospace/prose textarea for `prose_hunk`/`novel_prose_replace`), and **Apply Selected (K)** / **Dismiss** buttons.
   - Also provides a read-only **"Open Chapter"** jump link after apply/review.
3. **Server-Side Confirm & Cancel (`POST .../confirm`, `PATCH .../chapter-proposals/{proposal_id}`):**
   - Confirm (`POST /api/campaigns/{campaign_id}/gm/chapter-proposals/{proposal_id}/confirm`) accepts `proposal_message_id: str | None`, `selected_change_ids: list[str]`, and `edited_values: dict[str, str]` (keyed by `change_id`).
   - Cancel (`PATCH /api/campaigns/{campaign_id}/gm/chapter-proposals/{proposal_id}`) accepts `GmProposalActionRequest(status="cancelled")`, matching existing GM proposal cancellation routes.
   - Re-loads active-branch chapter inside `owned_campaign_turn_lock`.
   - Rejects with `404` if proposal or chapter no longer exists on the active branch (e.g. reopened/branched away); `409 Conflict` if proposal is no longer `"pending"`, `chapter.status == "generating"`, or `snapshot_hash` no longer matches current chapter state; `400`/`422` if `selected_change_ids` is empty, inline edits violate bounds (`title` empty or `> 120`, `summary` empty or `> 280`), or selected `prose_hunk` items fail unique match or overlap.
   - Applies all selected changes atomically in one `update_campaign_chapter_content` call, marks the proposal `"confirmed"` (updating each item's `applied` boolean and effective `after_text`), and returns `GmChapterProposalConfirmResponse` (`{bundle, proposal, chapter}`), where `SlimCampaignBundleRoute` projects `bundle` when slim mode is active while preserving full `chapter` (`prose_loaded=True`).
4. **Dirty-Editor Guard & Cache Sync (`StoryModal` / `useLazyChapterProse`):**
   - `StoryModal` mounts inside `CampaignModalsHost.tsx` (sibling to `ChatStage.tsx` in `AppAuthenticatedWorkspace.tsx`) and unmounts `StoryChaptersTab` when closed.
   - Lift `dirtyChapterId` (`StoryChaptersTab` → `StoryModal` → `CampaignModalsHost` → `AppAuthenticatedWorkspace` → `ChatStage` → `useGmTalk`) and validate via pure helper `canConfirmChapterProposal(proposal, dirtyChapterId)`.
   - If dirty (`dirtyChapterId === proposal.chapter_id`): **block Apply** locally with a clear inline error banner on the proposal card (`"Chapter N has unsaved edits open in Story. Save or discard them before applying Neuromancer's changes."`).
   - Fix `useLazyChapterProse.ts` to cache `{ updatedAt, prose }` instead of bare `chapterId` (and prefer `chapter.novel_prose` when `prose_loaded !== false`), so updating `bundle` via `onCampaignBundleChange` or receiving `res.chapter` immediately invalidates stale cached prose and syncs open clean editors without extra fetches.

### FR-6: Opt-In Chapter Novelization Model Switching
1. **Availability Metadata (`GET /api/campaigns/{id}/gm/messages`):**
   - Extend `GmMessagesResponse` with:
     - `chapter_model_available: bool` — `True` when `eff.chapter_actor_profile is not None`, it differs from `gm_profile` (normalized model tag + normalized endpoint root URL check), and `eff.warnings` has no `role == "chapter_actor"` unavailable-provider warning.
     - `chapter_model_name: str` — display model name (empty if unavailable).
     - `chapter_model_context_size: int | None` — effective chapter context ceiling.
     - `chapter_model_warning: str | None` — warning if `eff.warnings` reported a `chapter_actor` resolution/configuration fallback.
   - Note: When `chapter_actor_profile` is the **same** model+endpoint as `gm_profile` but `eff.chapter_context_size` is larger, `chapter_model_available` stays `False` (no confirmation nag), and chapter-pinned/chapter-tool turns silently adopt `max(gm_profile.context_size, chapter_context_size)`.
2. **Pre-Send Opt-In Confirmation:**
   - Track session-only override per `campaign_id` in frontend memory (`Map<string, boolean>` or hook state reset on page reload, campaign switch, Clear Chat, or manual Switch Back).
   - When `chapter_model_available` is `True`, the user has **not yet opted in or dismissed** the prompt for the current session, and either:
     1. The user sends a message (or pins `@Chapter N`) containing at least one `kind === "chapter"` mention, OR
     2. The user clicks **Ask Neuromancer** on a `ChapterCard` or inside `StoryChaptersTab`:
     - Show an inline confirmation banner above the `GmTalkDrawer` composer before sending:
       > **Chapter Novelization Model Available (`<chapter_model_name>`)**
       > Switch to your configured Chapter Model for richer chapter analysis & editing? You can switch back anytime with one click or by clearing chat.
       > `[Switch to Chapter Model & Send]` `[Keep <regular_model_name> & Send]`
     - Dismissing/choosing `[Keep ...]` remembers the decline for the session (with a subtle manual toggle available if the user changes their mind) so it doesn't nag on every message.
3. **Active Override Header Pill & 1-Click Switch Back:**
   - While the Chapter Model override is active for the session, `GmTalkDrawer` header displays an unmistakable badge/pill: `Chapter Model: <chapter_model_name>` alongside a **1-click `Switch Back`** button (and `Clear Chat` also resets the override back to the regular GM model).
4. **Backend Request Routing (`GmChatRequest.model_override`):**
   - Add `model_override: Literal["default", "chapter"] = "default"` to `GmChatRequest`.
   - When `model_override == "chapter"`:
     - Server validates `eff.chapter_actor_profile` is configured (falling back safely with an SSE `notice` if unavailable).
     - Resolves the execution profile using `chapter_actor_profile`'s provider/model/endpoint + `resolve_chapter_profile` context size (`chapter_context_size`), while keeping **`gm_temperature`** and **`gm_reasoning_effort`** (never `chapter_temperature`, which would destabilize tool calling and surgical diffs).
     - SSE `meta` event reports `model_override: "chapter"` and the active `model`.
5. **Un-Pinned Chapter Tool Calls (Post-Reply Suggestion):**
   - If `model_override == "default"`, `chapter_model_available` is `True`, and the regular GM model invokes `get_campaign_chapter` or `propose_chapter_update` during `run_gm_tool_loop`:
     - Let the turn finish normally without interrupting the SSE stream.
     - Emit an SSE `chapter_model_hint` event (and persist/attach a lightweight hint or UI state on that reply) showing a non-blocking action pill: **`Switch to Chapter Model (<name>) for follow-ups`**.
6. **Non-Tool-Capable Chapter Model (`ToolsUnsupportedError`):**
   - If `model_override == "chapter"` and `complete_with_tools` raises `ToolsUnsupportedError` at round 0:
     - Degrade that turn cleanly to Read-Only Advisory Mode (using `<chapters>` TOC + `@chapter` metadata) instead of failing the turn.
     - Emit a specific SSE `notice` / warning banner (`"Chapter Model '<name>' does not support native tools; answered in read-only mode. Switch back to your regular GM model for chapter editing."`) paired with a **1-click `Switch Back`** button in the notice/header.

### FR-7: UI Entry Points (`ChapterCard` & `StoryChaptersTab`) & Cross-Sibling Handoff
1. **`ChapterCard.tsx` (Inline in `ChatTurnFeed`):** Add a compact `Ask Neuromancer` icon/action button in `.chapter-card-actions` (enabled for all non-deleted chapters on the active branch). Clicking opens `GmTalkDrawer` with `@Chapter N` pre-pinned (and triggers the pre-send Chapter Model prompt if applicable on send).
2. **`StoryChaptersTab.tsx` & `StoryModal.tsx` (`CampaignModalsHost.tsx` → `AppAuthenticatedWorkspace.tsx` → `ChatStage.tsx`):**
   - Add an `Ask Neuromancer` button in the chapter reader/header toolbar.
   - If `ChapterEditWorkspace` is clean (`!isDirty`), clicking invokes `onAskNeuromancer(chapter)`, which closes `StoryModal` cleanly and dispatches a `pendingGmChapterLaunch` nonce from `AppAuthenticatedWorkspace` into `ChatStage` → `useGmTalk` to open `GmTalkDrawer` with `@Chapter N` pre-pinned.
   - If `ChapterEditWorkspace` is dirty (`isDirty`), route through the existing `evaluateChapterLeaveGuard` (`leaveGuardRef`) unsaved-changes banner so unsaved manual edits are never silently discarded.
3. **Post-Apply Jump (`Open Chapter`):** `GmChapterProposalCard` wires an `onOpenChapter(chapterId)` link through `GmTalkDrawer` → `ChatTurnFeed` → `onOpenInStory` so users can jump straight into `StoryModal` to inspect the updated chapter.

---

## 4. Acceptance Criteria
1. **Non-tool models:** With `gm_tools_enabled = false` (or when `ToolsUnsupportedError` is raised), Neuromancer accurately answers questions about chapter titles, summaries, statuses, and turn spans using `<chapters>` TOC and `@chapter` mentions, without fabricating prose details.
2. **Tool-capable reading & continuity checks:** With `gm_tools_enabled = true`, Neuromancer reads paginated chapter prose via `get_campaign_chapter` and inspects individual turns verbatim via `get_campaign_turns` to answer continuity questions or spot discrepancies.
3. **Proposal-only chapter edits:** Calling `propose_chapter_update` never modifies `campaign_chapters` directly; it creates a `GmChapterProposal` card with per-item checkboxes, red/green diffs, and inline editing. Forbidden fields (`start_turn_id`, `end_turn_id`, split/merge/delete) cannot be changed.
4. **Atomic apply & guards:** Confirming selected hunks updates `campaign_chapters` once with `user_edited = 1`, transitions `draft`/`error` → `ready` when non-empty, updates `bundle` + lazy prose cache, blocks with `409 Conflict` if the chapter was modified or generating, and blocks in-UI if `ChapterEditWorkspace` is dirty.
5. **Chapter Model switching:** First `@chapter` message prompts pre-send when a distinct `chapter_actor_profile` exists; active switch shows a `Switch Back` header pill; un-pinned chapter tool calls show a post-reply switch pill; `ToolsUnsupportedError` on the Chapter Model degrades to Read-Only Advisory Mode with a 1-click `Switch Back` button; page reload, campaign switch, or Clear Chat resets to the regular GM model.
6. **All CI checks pass:** Backend (`ruff`, `pyright`, `tach`, `pytest`), Frontend (`lint`, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`), `check_code_budgets.py --check`, and `generate_arch_docs.py --check`.
