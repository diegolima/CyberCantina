---
feature: neuromancer-chapters
target_version: 0.126.0
document_type: plan
status: completed
last_updated: 2026-12-12
---

# Implementation Plan: Campaign Neuromancer Chapter Reading, Editing & Model Switching

## 1. Phase Breakdown

### Phase 1: Schemas, Migration, `gm_chat` Persistence & Facade Wiring
- [x] Move/extract `ChapterTagStreamFilter` and `strip_chapter_reasoning_tags` into leaf `backend/app/schemas/chapter.py`, and re-export them from `backend/app/engine/chapter_novelizer.py` so `gm_tools` uses `app.schemas.chapter` without violating `backend/tach.toml`.
- [x] Update `backend/app/schemas/gm.py`:
  - Extend `GmMentionKind` (`"chapter"`) and `GmMentionCategory` (`"chapters"`).
  - Add `GmModelOverride = Literal["default", "chapter"]` and `model_override: GmModelOverride = "default"` on `GmChatRequest`.
  - Add `GmChapterProseEditInput`, `GmChapterChangeField = Literal["title", "summary", "prose_hunk", "novel_prose_replace"]`, `GmChapterChangeItem` (including `applied: bool = False`, `context_before: str = ""`, `context_after: str = ""`), `GmChapterProposal`, `GmChapterProposalConfirmRequest`, and `GmChapterProposalConfirmResponse` (`bundle: CampaignStateBundle`, `proposal: GmChapterProposal`, `chapter: CampaignChapterRecord`).
  - Add `chapter_proposals: list[GmChapterProposal] = Field(default_factory=list)` to `GmChatMessage`.
  - Add `chapter_model_available: bool = False`, `chapter_model_name: str = ""`, `chapter_model_context_size: int | None = None`, and `chapter_model_warning: str | None = None` to `GmMessagesResponse`.
- [x] Update `backend/app/db/schema.sql` (`gm_chat_messages.chapter_proposals_json TEXT NOT NULL DEFAULT '[]'`).
- [x] Add migration `backend/app/db/migrations/versions/m0009_gm_chapter_proposals.py` (`version="0009_gm_chapter_proposals"`) adding `chapter_proposals_json` safely if missing.
- [x] Update `backend/app/db/subrepos/gm_chat.py` and `backend/app/db/subrepos/facade.py`:
  - Parse `chapter_proposals_json` in `_row_to_gm_message` guarded by `"chapter_proposals_json" in row_keys` (matching `proposals_json` / `movement_proposals_json`).
  - Support `assistant_chapter_proposals` in `append_gm_message_pair`.
  - Add `get_gm_chapter_proposal(campaign_id, proposal_id, *, valid_turn_ids)` and `update_gm_chapter_proposal_status(campaign_id, proposal_id, status, *, valid_turn_ids, final_changes=None, expected_status="pending")` in `gm_chat.py`, and expose them on `RepositoryFacadeMixin` in `backend/app/db/subrepos/facade.py` (preserving `CantinaRepository` delegation).

### Phase 2: Context Builder, `@chapter` Mentions, Chapter Tools & Loop Budgets
- [x] `backend/app/engine/gm_talk/context_builder.py` & `serialization.py`:
  - Add `_format_chapters_toc_block(bundle, *, gm_tools_enabled: bool, max_tokens: int = 800)` injecting `<chapters>` TOC into `build_gm_context_and_messages` for **both** tool-enabled and non-tool modes (never dumping `novel_prose`; appending explicit read-only instructions when `not gm_tools_enabled`).
  - Add inline `@chapter (\d+)\b` auto-pinning in `_collect_gm_pinned_mentions` (matching existing `@turn (\d+)\b` auto-pinning within the 10-mention cap).
  - Extend `_serialize_pinned_mention` in `serialization.py` to support `ref.kind == "chapter"` (metadata, summary, turn span, POV/length preset, word/char count; no prose dump).
- [x] `backend/app/engine/gm_talk/mentions.py`:
  - Add `_collect_chapter_mentions` supporting queries like `"chapter 2"`, `"ch2"`, `"2"`, or chapter title/summary substrings under `category="chapters"`.
- [x] `backend/app/engine/gm_tools/chapter_proposals.py` (new module):
  - `compute_chapter_snapshot_hash(chapter)` over `{id, start_turn_id, end_turn_id, title, summary, novel_prose, status, updated_at}`.
  - `validate_and_stage_chapter_proposal(...)`: resolves active-branch chapter (`status != "generating"`), validates `title`/`summary` length (`<= 120` / `<= 280`, non-empty) + single-line sanitization, strips reasoning tags via `app.schemas.chapter.strip_chapter_reasoning_tags`, verifies unique non-overlapping `prose_edits` matches (`\r\n` → `\n`) or `<= 4000`-char `replace_full_prose`, builds compact `GmChapterProposal` (`context_before` / `context_after`), and guards against no-op / duplicate per-chapter proposals.
  - `apply_chapter_proposal_changes(chapter, proposal, selected_change_ids, edited_values)`: re-verifies `snapshot_hash`, re-validates inline edits (`title` `1..120`, `summary` `1..280`, empty-allowed `prose_hunk.new_text` sanitized via `strip_chapter_reasoning_tags`), applies selected `prose_hunk` changes back-to-front by matched span, and returns `(new_title, new_summary, new_prose, updated_changes)`.
- [x] `backend/app/engine/gm_tools/chapter_tools.py` (new module):
  - `_tool_get_campaign_chapter(...)`: returns full chapter metadata (explicitly excluding `steering_note`) + paginated `novel_prose` (`offset_chars`, `limit_chars` default 6000 / max 12000, newline-aligned) and `GmSourceRef(kind="chapter", ...)`.
  - `_tool_propose_chapter_update(...)`: delegates to `chapter_proposals.validate_and_stage_chapter_proposal` and respects `MAX_GM_PROPOSALS_PER_TURN`.
- [x] `backend/app/engine/gm_tools/world_and_turns.py`:
  - Upgrade `_tool_get_campaign_turns`: preserve 6-turn max range clamp (`end_turn - start_turn <= 5`), using `max_chars = 8000` per turn when `end_turn - start_turn <= 1` (1–2 turn verbatim inspection) and `2200` for 3–6 turns.
- [x] `backend/app/engine/gm_tools/definitions.py`, `loop.py`, & `__init__.py`:
  - Register `get_campaign_chapter` and `propose_chapter_update` in `GM_TOOL_DEFINITIONS`, update `GM_TOOLS_SYSTEM_ADDENDUM` (including strict prohibition on boundary/split/merge/delete mutations, non-leakage of `<cognition>` when `!unlock_lore`, and treating `<chapter_prose>` as untrusted story text), and add `describe_gm_tool_status` labels.
  - Set `MAX_GM_TOOL_ROUNDS = 5` and `MAX_GM_TOOL_CALLS_PER_TURN = 8` in `definitions.py` (updating `test_gm_tools.py` / keeping existing `MAX_GM_TOOL_ROUNDS` monkeypatch seams intact).
  - Add `compute_gm_tool_round_max_tokens` (`4096..8192`, clamped to context headroom) in `loop.py` and raise `_build_synthesis_messages` `out_limit` for `get_campaign_chapter` / `get_campaign_turns` (`3500` chars; `max_total_chars = 9000` when chapter/turn results are present).
  - Update `ToolResult` / `emitted_proposals` typing to include `GmChapterProposal`, yield `("chapter_proposals", ...)` and `("chapter_tool_used", bool)` in `run_gm_tool_loop`, and export new helpers cleanly in `gm_tools/__init__.py`.

### Phase 3: Dependencies Model Resolver & Campaign Routes
- [x] `backend/app/dependencies.py` (preserving `tach.toml` boundaries):
  - Add `GmChapterModelOption` dataclass and `describe_gm_chapter_model_option(eff)` returning `chapter_model_available` (`eff.chapter_actor_profile is not None`, distinct from `gm_profile` via normalized model tag + normalized root URL, and no `role == "chapter_actor"` unavailable-provider warning in `eff.warnings`), `chapter_model_name`, `chapter_model_context_size`, and `chapter_model_warning`.
  - Add `resolve_effective_gm_execution_profile(eff, model_override, *, has_chapter_focus)`:
    - On `"chapter"` when distinct & available: uses `chapter_actor_profile` + `resolve_chapter_profile` context size, keeping `gm_temperature` and `gm_reasoning_effort` (and returning fallback notice if unavailable).
    - On `"default"` when same model+endpoint has larger `chapter_context_size` and `has_chapter_focus` is `True`: adopts `max(gm_profile.context_size, chapter_context_size)` without nagging.
- [x] Create `backend/app/routers/campaign_routes/gm_chapter_routes.py`:
  - `POST /api/campaigns/{campaign_id}/gm/chapter-proposals/{proposal_id}/confirm` (`response_model=GmChapterProposalConfirmResponse`, under `owned_campaign_turn_lock`, returning `{bundle, proposal, chapter}` where `SlimCampaignBundleRoute` projects `bundle` and keeps full `chapter` with `prose_loaded=True`).
  - `PATCH /api/campaigns/{campaign_id}/gm/chapter-proposals/{proposal_id}` (`GmProposalActionRequest(status="cancelled")`).
  - Extract movement-proposal routes or shared GM stream helpers from `gm_routes.py` into `gm_chapter_routes.py` (or `gm_proposal_routes.py`) if needed so `gm_routes.py` stays well under `800` LOC (currently 791 LOC).
- [x] Update `backend/app/routers/campaign_routes/gm_routes.py`:
  - Populate `chapter_model_available`, `chapter_model_name`, `chapter_model_context_size`, and `chapter_model_warning` in `GET /api/campaigns/{id}/gm/messages`.
  - Resolve `req.model_override` via `resolve_effective_gm_execution_profile` in `POST /api/campaigns/{id}/gm/chat`, emit `model_override` in SSE `meta`, handle `ToolsUnsupportedError` cleanly with `notice` including `code="chapter_model_tools_unsupported"` when `model_override == "chapter"`, update empty-text check & fallback prose for `chapter_proposals`, persist `assistant_chapter_proposals`, emit `chapter_proposal` SSE events, and emit `chapter_model_hint` SSE event when `model_override == "default"`, `chapter_model_available` is `True`, and `chapter_tool_used` is `True`.
- [x] Re-export new route callables from `backend/app/routers/campaign_routes/__init__.py` and `backend/app/routers/campaigns.py`.

### Phase 4: Frontend Types, API Client, Mention Exhaustiveness, Diff Utility & Hooks
- [x] `frontend/src/types/gm.ts`:
  - Add `"chapter"` to `GmMentionKind`, `"chapters"` to `GmMentionCategory`, `GmModelOverride`, `GmChapterChangeField`, `GmChapterChangeItem`, `GmChapterProposal`, `GmChapterProposalConfirmPayload`, `GmChapterProposalConfirmResponse`, `GmStreamChapterProposalEvent`, `GmStreamChapterModelHintEvent`, and optional `code?: string` on `GmStreamNoticeEvent`.
  - Extend `GmChatMessage`, `GmMessagesResponse`, and `GmModelMeta` (including `modelOverride`, `chapterModelAvailable`, `chapterModelName`, `chapterModelContextSize`, `chapterModelWarning`).
- [x] Update `@chapter` mention consumers atomically with `types/gm.ts` (keeping `tsc` green):
  - `frontend/src/utils/gmMentions.ts`: add `"chapters"` entry to `GM_MENTION_CATEGORIES` AND update `CATEGORY_PREFIX_RE` to include `chapters`.
  - `frontend/src/components/chat/GmMentionPopover.tsx`: add `case "chapters":` in `CategoryIcon`.
  - `frontend/src/utils/__tests__/gmMentions.test.ts`: include `"chapters"` in expected `GM_MENTION_CATEGORIES`.
- [x] `frontend/src/api/gm.ts`:
  - Extend `gmApi.streamGmChat` payload with optional `model_override?: GmModelOverride`, pass `code` through `onNotice?: (detail: string, code?: string) => void`, and parse `chapter_proposal` (`onChapterProposal`) and `chapter_model_hint` (`onChapterModelHint`) SSE events.
  - Add `confirmGmChapterProposal` (`POST .../gm/chapter-proposals/{id}/confirm`) and `cancelGmChapterProposal` (`PATCH .../gm/chapter-proposals/{id}`).
- [x] `frontend/src/utils/gmChapterDiff.ts` (new pure utility):
  - Line/word diff builder (`computeLineDiffOps` / `buildChapterChangeDiffRows`) for rendering compact unified red/green hunks in `GmChapterProposalCard`.
  - `validateChapterInlineEdit(field, value)` and pure dirty-editor guard predicate `canConfirmChapterProposal(proposal, dirtyChapterId)`.
- [x] Create `frontend/src/hooks/useGmChapterModelSwitch.ts` and `frontend/src/hooks/useGmChapterProposals.ts`, and integrate into `frontend/src/hooks/useGmTalk.ts` (keeping `useGmTalk.ts <= 990` LOC):
  - Session-only per-campaign state tracking `chapterModelOverride` (`"default" | "chapter"`), `chapterPromptDecision` (`"undecided" | "accepted" | "declined"`), `pendingChapterSwitchPrompt`, `chapterModelHint`, and `readOnlyChapterNotice` (shown when `!toolsEnabled` + `@chapter` pin/launch). Reset cleanly on Clear Chat, campaign switch, or Switch Back.
  - Intercept `sendMessage` when `chapter_model_available && chapterPromptDecision === "undecided"` and mentions include `"chapter"` to surface the pre-send prompt (`confirmUseChapterModelAndSend` / `keepDefaultModelAndSend`).
  - Handle `confirmChapterProposal` (enforcing `canConfirmChapterProposal` against `dirtyChapterId`, syncing `onCampaignBundleChange(res.bundle)` and `onChapterUpdated?.(res.chapter)`) and `cancelChapterProposal`.

### Phase 5: Frontend UI, Cross-Sibling Handoff, `useLazyChapterProse` Cache Fix & CSS
- [x] `frontend/src/components/chat/GmChapterProposalCard.tsx` (new component):
  - Batched Checklist Card matching `WorkspaceGmProposalCard`: target chapter badge, overall rationale, Select All / Clear controls, per-item checkboxes (`title`, `summary`, each `prose_hunk` / `novel_prose_replace`), inline red/green hunk diff preview (`gmChapterDiff.ts`), inline Edit mode (`120` / `280` counters), dirty-editor error display, **Apply Selected (K)** / **Dismiss**, and **Open Chapter** jump link (`onOpenChapter`).
- [x] `frontend/src/components/chat/GmTalkDrawer.tsx`:
  - Render active `Chapter Model: <name>` header pill + 1-click **Switch Back** button when `modelOverride === "chapter"`.
  - Render pre-send Chapter Model opt-in banner above composer (`[Use Chapter Model & Send]` / `[Keep <regular> & Send]`), post-reply `chapterModelHint` switch pill, `ToolsUnsupportedError` Read-Only warning with 1-click **Switch Back**, and dismissible `!toolsEnabled` read-only info notice when `@chapter` is pinned.
  - Render `GmChapterProposalCard` inside assistant messages.
- [x] Fix `frontend/src/components/story/useLazyChapterProse.ts`:
  - Key cache entries as `{ updatedAt: string; prose: string }` per `chapterId` so bundle updates with a newer `chapter.updated_at` invalidate stale cached prose immediately (and prefer `chapter.novel_prose` when `prose_loaded !== false`).
- [x] Wire **Ask Neuromancer**, **Open Chapter**, and `dirtyChapterId` across the component tree:
  - `ChapterCard.tsx` & `ChatTurnFeed.tsx`: add compact **Ask Neuromancer** action on `ChapterCard` (calls `onAskNeuromancer(chapter)` → opens `GmTalkDrawer` with `@Chapter N` pinned) and forward `onOpenInStory` to `GmTalkDrawer`'s `onOpenChapter`.
  - `StoryChaptersTab.tsx` & `StoryModal.tsx`: add **Ask Neuromancer** button in reader/header toolbar (routed through `leaveGuardRef` when `isDirty`, invoking `onAskNeuromancerChapter(chapter)` when clean so `StoryModal` closes), and report `dirtyChapterId` (`isEditing && isDirty ? selectedChapter.id : null`) upward (resetting to `null` when `StoryModal` closes or unmounts).
  - `CampaignModalsHost.tsx`, `AppAuthenticatedWorkspace.tsx`, & `ChatStage.tsx`: thread `dirtyChapterId` and `pendingGmChapterLaunch` nonce (`{ chapterId, chapterNumber, title, nonce }`) from `StoryModal` → `AppAuthenticatedWorkspace` → `ChatStage` → `useGmTalk`, and pass `chapterSyncOverride` / updated `bundle` cleanly.
- [x] `frontend/src/styles/05g-gm-chapter-proposals.css` + `frontend/src/styles.css`:
  - Add diff card, hunk red/green highlight, pre-send model-switch prompt, and header pill styles in `05g-gm-chapter-proposals.css` under `@layer features` before `15a`/`15b` (keeping `05b-gm-talk-drawer.css <= 900` LOC).

### Phase 6: Tests, Mechanics Catalog & Verification
- [x] Backend tests (`backend/tests/test_gm_chapters.py`):
  - `<chapters>` TOC generation + token budget truncation + non-tool read-only policy text.
  - `@chapter` mention search, inline `@chapter N` auto-pinning, & metadata-only pin serialization.
  - `get_campaign_chapter` pagination (excluding `steering_note`) + `get_campaign_turns` 1–2 turn verbatim (`8000` chars) vs 3–6 turn budget (`2200` chars) + `unlock_lore` gating.
  - `propose_chapter_update` validation (unique match, multi-match error, overlap rejection, `<= 4000` full-replace gate, reasoning tag stripping, `generating` block, zero boundary mutation).
  - Confirm/cancel routes (`409` stale snapshot hash, `409` generating, `404` wrong branch, partial checkbox selection, empty-string hunk deletion, inline edit bounds, `user_edited=1`, `draft`/`error` → `ready`, `GmChapterProposalConfirmResponse` slim bundle + full `chapter`).
  - Chapter Model override (`describe_gm_chapter_model_option`, `model_override="chapter"` keeps `gm_temperature`, same-model context boost, `ToolsUnsupportedError` fallback notice `code="chapter_model_tools_unsupported"`, un-pinned `chapter_model_hint` SSE event).
- [x] Frontend Node-only Vitest tests (`frontend/src/components/__tests__/gmChaptersUi.test.tsx` + `gmMentions.test.ts`):
  - Pure diff helper (`gmChapterDiff.ts`) & `canConfirmChapterProposal` dirty-guard tests.
  - `useLazyChapterProse` cache invalidation test on `chapter.updated_at` change (via pure helper if extracted or unit-tested logic).
  - `GmChapterProposalCard` SSR markup tests (pending diff hunks, checkboxes, applied summary, error banner, Open Chapter link).
  - `GmTalkDrawer` SSR tests for Chapter Model header pill (`Switch Back`), pre-send prompt, un-pinned suggestion pill, `!toolsEnabled` read-only notice, and `ToolsUnsupportedError` warning.
  - `ChapterCard` & `StoryChaptersTab` **Ask Neuromancer** action markup tests.
  - Clean-room TypeScript check (`npx tsc --typeRoots ./node_modules/@types --noEmit`).
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (under `timelines-chapters` and `gm-neuromancer` topics) to document chapter reading/editing, `@chapter`, non-tool fallback, and Chapter Model switching.
- [x] Regenerate architecture docs (`backend/.venv/bin/python scripts/generate_arch_docs.py`).

---

## 2. Verification Matrix (Must Pass Before Completion)
- [x] `cd backend && .venv/bin/ruff check app tests`
- [x] `cd backend && .venv/bin/pyright --pythonpath .venv/bin/python`
- [x] `cd backend && .venv/bin/tach check`
- [x] `backend/.venv/bin/pytest backend/tests`
- [x] `npm --prefix frontend run lint`
- [x] `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
- [x] `npm --prefix frontend run mechanics:check`
- [x] `npm --prefix frontend run arch:check`
- [x] `npm --prefix frontend run css:audit`
- [x] `npm --prefix frontend run build`
- [x] `npm --prefix frontend test`
- [x] `backend/.venv/bin/python scripts/check_code_budgets.py --check`
- [x] `backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## 3. Planned User-Facing Wiki Updates (`../cybercantina-wiki`, Deferred Until Merge)
Per project worktree hygiene, edits to `../cybercantina-wiki` (`master`) will be applied and verified at merge time:
- [x] **`Playing-Directing-and-Mechanics.md`**: Document `@chapter` mentions in Campaign Neuromancer, reading/cross-checking chapters against turns, reviewing/editing targeted hunk diffs in the Batched Checklist Card, and read-only TOC fallback for non-tool models.
- [x] **`Live-Inspector-Map-and-Timeline.md`**: Document the **Ask Neuromancer** quick action on inline `ChapterCard`s and in `Story → Chapters`, plus the unsaved-edits guard when `ChapterEditWorkspace` is open.
- [x] **`Providers-Models-and-Embeddings.md`**: Document how Campaign Neuromancer optionally switches to the configured **Chapter Novelization Model** (`chapter_actor_profile`) via pre-send confirmation, session-only override, 1-click **Switch Back**, and `ToolsUnsupportedError` read-only fallback.
