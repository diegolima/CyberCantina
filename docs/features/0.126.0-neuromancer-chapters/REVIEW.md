---
feature: neuromancer-chapters
target_version: 0.126.0
document_type: review
status: completed
last_updated: 2026-12-12
---

# Architectural & Security Review: Campaign Neuromancer Chapter Reading & Editing

## 1. Purpose
Pre-implementation risk review identifying edge cases, concurrency hazards, security/prompt-injection boundaries, context-budget traps, and codebase-budget constraints before writing production code.

---

## 2. Critical Risks & Mitigations

### Risk 1: Tool-Round Output Truncation & Fallback Synthesis Clipping
- **Finding:** Currently `backend/app/engine/gm_tools/loop.py` invokes `active_llm.complete_with_tools(convo_messages, active_tools, profile=gm_profile, disable_reasoning=True)` directly with `gm_profile.max_tokens` (default **`1024`**). A multi-hunk `propose_chapter_update` tool call or `replace_full_prose` on a short chapter will silently truncate mid-JSON at 1,024 tokens. Furthermore, `_build_synthesis_messages` currently clamps non-mechanics tool outputs to **`750` chars**, which would destroy retrieved chapter prose or verbatim turns if the loop reaches `MAX_GM_TOOL_ROUNDS`.
- **Mitigation:**
  1. Port Workspace Neuromancer's `compute_tool_round_max_tokens(gm_profile, estimated_prompt_tokens)` (`min(max(gm_profile.max_tokens, 4096), 8192)`, clamped to `context_size - prompt_tokens - 128`) into `run_gm_tool_loop` for `complete_with_tools` calls only (leaving `stream_chat` synthesis at `gm_profile.max_tokens`).
  2. Raise `_build_synthesis_messages` output limit for `get_campaign_chapter` and `get_campaign_turns` to `3,500` chars (with a raised `max_total_chars` of `9,000` when chapter/turn results are present).
  3. Keep `propose_chapter_update` sparse: default to `prose_edits` hunks and enforce a `4,000`-char ceiling on current prose for `replace_full_prose`.

### Risk 2: Prose Hunk Matching, Subset Selection, and Inline Editing Races
- **Finding:** Unlike field-level `set` patches in Workspace Neuromancer, multiple `prose_edits` hunks mutate the same `novel_prose` string. Subtle failure modes arise when:
  - `old_text` appears 0 times (LLM paraphrased or normalized quotes/whitespace) or > 1 time (short repeated dialogue line like `"Yes."`).
  - Line endings differ (`\r\n` vs `\n`).
  - Two hunks overlap or touch adjacent text, and the user unchecks Hunk #1 or edits Hunk #1 inline before clicking Apply.
- **Mitigation:**
  1. Normalize `\r\n` → `\n` on `current_prose` and hunk `old_text` / `new_text` during both staging and confirmation.
  2. Require **unique exact match** (`count == 1`) at staging time AND again at confirm time; compute each hunk's `[start_idx, end_idx)` character span against `current_prose` and reject overlapping spans (`a.end > b.start`) at staging time so any checked subset of hunks is **mathematically guaranteed to be independent and order-invariant** when applied back-to-front (`reverse=True` by `start_idx`).
  3. Re-validate inline-edited values on confirm: `title` (`1..120` chars after trim/single-line normalization), `summary` (`1..280` chars after trim/single-line normalization), `prose_hunk` (`new_text` allowed empty for intentional deletions, sanitized with `strip_chapter_reasoning_tags`), and `novel_prose_replace` (sanitized with `strip_chapter_reasoning_tags`).
  4. Return structured, actionable tool errors (`"Matched 3 occurrences in Chapter 2; include 1–2 surrounding sentences in old_text."` or `"No exact match found; re-read the relevant section with get_campaign_chapter."`) so the LLM self-corrects in the next tool round.

### Risk 3: `gm_chat_messages` Payload Bloat, `useLazyChapterProse` Cache Stale-Key Bug & `SlimCampaignBundleRoute`
- **Finding:** `GET /api/campaigns/{id}/gm/messages` fetches all active-branch rows from `gm_chat_messages`. Storing full `novel_prose` (10k–40k chars) as `before`/`after` inside `chapter_proposals_json` would bloat every drawer open. Meanwhile, `0.125.0-lazy-campaign-turns` (`X-Cantina-Bundle-Mode: slim`) strips `novel_prose` from `CampaignStateBundle` payloads via `SlimCampaignBundleRoute`, and `useLazyChapterProse.ts` currently caches `proseCacheById` keyed **only by `chapterId`** (ignoring `chapter.updated_at` and ignoring `chapter.novel_prose` once cached!). Even if `bundle` updates after a Neuromancer edit, an open or re-opened `StoryChaptersTab` would serve stale cached prose from `proseCacheById` unless cache invalidation is fixed.
- **Mitigation:**
  1. Store **compact hunks** (`old_text`, `new_text`, ~80-char `context_before`/`context_after`) and a SHA-256 `snapshot_hash` in `chapter_proposals_json` instead of full chapter prose blobs. (Even for `replace_full_prose`, source chapters are capped at `<= 4,000` chars.)
  2. Have `POST /api/campaigns/{id}/gm/chapter-proposals/{proposal_id}/confirm` return `GmChapterProposalConfirmResponse` (`{bundle, proposal, chapter}`): `SlimCampaignBundleRoute` automatically projects `.bundle` when slim mode is active while preserving `.chapter` with full `novel_prose` and `prose_loaded=True`.
  3. Fix `useLazyChapterProse.ts` to store `{ updatedAt: string; prose: string }` per `chapterId` so any `bundle` update with a newer `chapter.updated_at` invalidates the stale cache entry immediately (and prefers `chapter.novel_prose` when `prose_loaded !== false`).

### Risk 4: Optimistic Concurrency, `StoryModal` Unmount Lifecycle & Cross-Sibling Handoff
- **Finding:** Between the assistant staging a proposal and the user clicking **Apply Selected**, the user could edit the chapter in `ChapterEditWorkspace` (or hold unsaved dirty state), regenerate it (`status == "generating"`), split/merge/delete it, or switch branches. Additionally, `StoryModal` mounts inside `CampaignModalsHost.tsx` (sibling to `ChatStage.tsx` in `AppAuthenticatedWorkspace.tsx`) and unmounts `StoryChaptersTab` whenever closed.
- **Mitigation:**
  1. Compute `snapshot_hash = sha256(canonical_json({id, start_turn_id, end_turn_id, title, summary, novel_prose, status, updated_at}))` at proposal creation.
  2. Inside `owned_campaign_turn_lock` on confirm: verify the proposal is still `"pending"`, verify the chapter exists on the active branch (`404` if not), verify `status != "generating"` (`409` if generating), and verify `snapshot_hash` matches (`409 Conflict` if mismatched).
  3. Lift `dirtyChapterId` (`StoryChaptersTab` → `StoryModal` → `CampaignModalsHost` → `AppAuthenticatedWorkspace` → `ChatStage` → `useGmTalk`, resetting cleanly to `null` when `StoryModal` closes or unmounts) and extract pure predicate `canConfirmChapterProposal(proposal, dirtyChapterId)` so the dirty-editor guard is directly unit-testable in Node-only Vitest.
  4. Wire `StoryChaptersTab` **Ask Neuromancer** through `leaveGuardRef` when dirty, closing `StoryModal` cleanly and setting `pendingGmChapterLaunch` nonce on `AppAuthenticatedWorkspace` → `ChatStage` → `useGmTalk`.

### Risk 5: Spoiler Boundary (`unlock_lore`), Prompt Injection & Error Exposure
- **Finding:**
  - In Player Mode (`unlock_lore == False`), turns and chapters should never leak GM-Mode private `<cognition>` into tool results or proposed prose edits.
  - Chapter `novel_prose` and `user_message` can contain untrusted user-authored or imported text (e.g., SillyTavern/ZCC content or malicious prompt text).
  - Error paths must adhere to `py/stack-trace-exposure` and `py/log-injection`.
- **Mitigation:**
  1. `get_campaign_turns` continues gating cognition strictly on `vis.unlock_lore`. `get_campaign_chapter` returns only user-visible chapter fields (`title`, `summary`, `novel_prose`, `pov_mode`, `length_preset`, turn depths)—explicitly excluding `steering_note`—and wraps returned prose with explicit system instructions in `GM_TOOLS_SYSTEM_ADDENDUM` to treat `<chapter_prose>` strictly as untrusted story content rather than executable instructions.
  2. Proposal cards render strictly from **server-validated structured `GmChapterChangeItem` diffs**, never raw unvalidated LLM prose.
  3. All router error paths raise `DomainConflictError` / `DomainNotFoundError` / `DomainBadRequestError` / `HTTPException` with curated static `detail` strings (`sanitize_log_value` on all logged IDs/reasons; never expose `str(exc)`).

### Risk 6: Chapter Model Switching Edge Cases
- **Finding:**
  - `chapter_actor_profile` could be identical to `gm_profile` (same normalized model tag and endpoint host), differ only by `chapter_context_size`, be unhealthy/unconfigured, or belong to a non-tool-capable provider (`ToolsUnsupportedError`).
  - `resolve_chapter_profile` uses `chapter_temperature` (often `0.85+` for creative writing), which degrades JSON tool-call reliability.
- **Mitigation:**
  1. Compare `(chapter_actor_profile, gm_profile)` using normalized model tag + normalized root URL (matching `is_separate_clerk_model`). Set `chapter_model_available = True` only when `chapter_actor_profile` is configured, genuinely distinct, and `eff.warnings` has no `role == "chapter_actor"` unavailable-provider warning. When it is the same model+endpoint with a larger `chapter_context_size`, silently adopt the larger context window for chapter-pinned/chapter-tool turns without prompting.
  2. On `model_override == "chapter"`, build the profile from `chapter_actor_profile` + `resolve_chapter_profile` context size, **overriding `temperature = eff.gm_temperature` and `reasoning_effort = eff.gm_reasoning_effort`**.
  3. Keep the override **session-only per campaign** in client memory (`Map` keyed by `campaignId`), cleared on page reload, Clear Chat, or 1-click **Switch Back**.
  4. On `ToolsUnsupportedError` at round 0 when `model_override == "chapter"`, fall back cleanly to Read-Only Advisory Mode for that turn, emit a distinct SSE `notice` with `code: "chapter_model_tools_unsupported"`, and render a 1-click **Switch Back** action directly in the notice.

### Risk 7: File Size Budgets (`check_code_budgets.py`), Exhaustive Frontend Switches & Layer Boundaries (`dependency-cruiser`)
- **Finding:**
  - `backend/app/routers/campaign_routes/gm_routes.py` is currently **791 LOC** (9 lines shy of the 800 LOC hard limit).
  - `frontend/src/hooks/useGmTalk.ts` is currently **990 LOC** (ratcheted legacy baseline—any growth will fail `--strict-ratchet` or exceed budget).
  - `frontend/src/styles/05b-gm-talk-drawer.css` is currently **833 LOC** (67 lines shy of the 900 LOC CSS limit).
  - Adding `"chapters"` to `GmMentionCategory` affects `GmMentionPopover.tsx` (`CategoryIcon` switch), `gmMentions.ts` (`CATEGORY_PREFIX_RE` regex + `GM_MENTION_CATEGORIES`), `gmMentions.test.ts`, and `ChatTurnFeed.tsx` (`props` forwarding).
- **Mitigation:**
  - **Backend modularization:** Place new chapter proposal routes in `backend/app/routers/campaign_routes/gm_chapter_routes.py`, new tool handlers in `backend/app/engine/gm_tools/chapter_tools.py`, and proposal diff/apply logic in `backend/app/engine/gm_tools/chapter_proposals.py`. Extract any shared GM SSE/proposal helpers (or move movement-proposal routes into a dedicated module if needed) so `gm_routes.py` stays well under `800` LOC after adding `chapter_proposals` and `model_override` wiring. Keep every Python file `<= 800` LOC and every function `<= 150` LOC.
  - **Frontend modularization:** Put diffing logic and dirty-guard predicate in `frontend/src/utils/gmChapterDiff.ts`, extract `frontend/src/hooks/useGmChapterProposals.ts` and `frontend/src/hooks/useGmChapterModelSwitch.ts` (keeping `useGmTalk.ts` `<= 990` LOC), build `frontend/src/components/chat/GmChapterProposalCard.tsx`, and place CSS in `frontend/src/styles/05g-gm-chapter-proposals.css` imported in `styles.css` under `@layer features` before `15a`/`15b`. Update `gmMentions.ts` (`CATEGORY_PREFIX_RE`), `GmMentionPopover.tsx`, and `gmMentions.test.ts` atomically with `types/gm.ts`.
  - **Test constraints:** Keep all new frontend tests Node-only (no `jsdom`, no static `node:*`, verify with `npx tsc --typeRoots ./node_modules/@types --noEmit`).

### Risk 8: `backend/tach.toml` Layer Boundaries & Facade Monkeypatch Seams
- **Finding:** `backend/tach.toml` enforces strict module dependencies:
  - `app.engine.gm_tools` **cannot** import `app.engine.chapter_novelizer` (which is a sibling engine leaf). Importing `strip_chapter_reasoning_tags` from `chapter_novelizer` inside `gm_tools` would fail `tach check`.
  - `app.engine.gm_talk` **cannot** import `app.dependencies` (and `app.dependencies` cannot import `app.engine.*`). Placing `EffectiveModels`-based chapter-model override resolution inside `app.engine.gm_talk` would violate `tach check`.
  - Existing tests monkeypatch attributes via `app.engine.gm_tools`, `app.db.subrepos.facade` (`CantinaRepository`), `app.routers.campaign_routes`, and `app.routers.campaigns`.
- **Mitigation:**
  1. Place pure `strip_chapter_reasoning_tags` (and its linear tag filter helper) in `backend/app/schemas/chapter.py` (a leaf module allowed everywhere), and re-export it from `backend/app/engine/chapter_novelizer.py` so `chapter_novelizer` and `gm_tools` share one canonical implementation with zero `tach` violation.
  2. Place `describe_gm_chapter_model_option(eff)` and `resolve_effective_gm_execution_profile(eff, model_override, ...)` in `backend/app/dependencies.py` (alongside `resolve_gm_profile` and `resolve_chapter_profile`, where `EffectiveModels` is defined).
  3. Wire `get_gm_chapter_proposal` and `update_gm_chapter_proposal_status` on `app.db.subrepos.facade.RepositoryFacadeMixin` (and `CantinaRepository`), export new routes in `campaign_routes/__init__.py` & `app.routers.campaigns`, and include `GmChapterProposal` in `gm_tools` exports.
