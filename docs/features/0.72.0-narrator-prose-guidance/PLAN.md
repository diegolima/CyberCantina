---
feature: narrator-prose-guidance
target_version: 0.72.0
document_type: plan
status: completed
last_updated: 2026-12-03
---

# Implementation Plan — Ephemeral `@narrator:` Prose Guidance

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/narrator-prose-guidance` (`feat/narrator-prose-guidance`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

## Stage 1: Backend Parsing, Schemas & Phase 4 Zone 4 Injection
- [x] **Update `backend/app/engine/mentions.py`:**
  - Add `PROSE_GUIDANCE_MAX_CHARS = 1000` and `_NARRATOR_MENTION_LINE_RE = re.compile(r"^@narrator\s*:\s*(.*)$", re.IGNORECASE)` (linear single-line match).
  - Add `extract_narrator_prose_guidance(raw_text: str) -> tuple[str, str | None, list[str]]` returning `(cleaned_text, merged_guidance_or_none, raw_guidance_lines)` (ignores empty `@narrator:   ` lines when constructing `merged_guidance_or_none`, preserves non-narrator lines in order).
  - Add `sanitize_prose_guidance_for_prompt(guidance: str | None) -> str` stripping control chars (`\x00-\x08\x0b\x0c\x0e-\x1f\x7f`), neutralizing strict XML boundary tags (`</prose_guidance>`, `<prose_guidance>`, `</scene_context>`, `<scene_context>`, `</actor_directive>`, `<actor_directive>`) case-insensitively without mangling comparisons (`dialogue < 3`), trimming whitespace, and capping at `PROSE_GUIDANCE_MAX_CHARS`.
  - Extend `DecomposedUserMessage` with `prose_guidance_lines: list[str] = Field(default_factory=list)` and `prose_guidance: str | None = None`.
  - Update `decompose_user_message` to match `@narrator:` **before** `char_lookup` (giving `@narrator:` precedence over any character named `"Narrator"`), populate `prose_guidance_lines` / `prose_guidance`, and omit `@narrator:` lines from `public_text` and `whispers` (providing defense-in-depth for `filter_user_message_for_character` and `sanitize_history_for_episodic_summary`).
- [x] **Update `backend/app/db/turn_verbatim.py`:**
  - In `build_turn_verbatim_index_specs`, add `if cand_key == "narrator": continue` **before** `name_to_id.get(cand_key)` (without importing `app.engine.mentions`, preserving `backend/tach.toml` boundaries) so raw `@narrator:` lines are never misclassified as character whispers even if a character is named `"Narrator"`.
- [x] **Update `backend/app/schemas/turn.py`:**
  - Add `prose_guidance: str | None = Field(default=None, description=...)` to `PreTurnAnalysis` (do **not** add to `PreTurnLLMOutput`).
  - Add `prose_guidance: str | None = Field(default=None, max_length=1000, description=...)` to `TurnSubmitRequest` plus `@field_validator("prose_guidance", mode="before")` stripping whitespace and coercing blank strings to `None`.
- [x] **Update Zone 4 Prompt Assembly (`backend/app/engine/context/zone4_ephemeral.py`, `backend/app/engine/context/assembler.py`, `backend/app/engine/phase2_context.py`):**
  - Add `prose_guidance: str | None = None` to `build_zone4_ephemeral_tail_frame` (`zone4_ephemeral.py`) and render `<prose_guidance>` right after `{routing_directive_block}` at the tail of `<scene_context>` using `sanitize_prose_guidance_for_prompt(prose_guidance)` (emitting `""` with zero extra newlines when empty).
  - Forward `prose_guidance: str | None = None` in `assemble_four_zone_messages` (`assembler.py`) into `build_zone4_ephemeral_tail_frame`, leaving Zone 1, Zone 2, and Zone 3 untouched.
  - Ensure `backend/app/engine/phase2_context.py` re-exports remain intact.
- [x] **Update `backend/app/routers/campaign_routes/turn_streaming.py`:**
  - Strip `@narrator:` lines from `req.user_message` immediately when setting `effective_user_message` (`L469`, before `_parse_search_slash_command`, narrator auto-detection, and `is_party_slash_command`), capturing `(effective_user_message, extracted_guidance, saw_narrator_line)`.
  - Merge `extracted_guidance` with `req.prose_guidance` (deduplicating identical values, joining distinct parts with `"\n"`, and clamping to `PROSE_GUIDANCE_MAX_CHARS = 1000`).
  - Validate standalone `@narrator:` right after slash/party/choice/narrator resolution: if `(effective_prose_guidance or saw_narrator_line)` and `not effective_user_message` and `not applied_choices` and `effective_party_action is None` and `not is_search_action` and `not is_narrator`, raise `HTTPException(status_code=422, detail="Add an action or dialogue alongside @narrator:, or use /narrate for a Narrator-only turn.")`.
  - Attach `pre_turn.prose_guidance = effective_prose_guidance` after Phase 1 (and in the `is_narrator` `PreTurnAnalysis` constructor) without passing `prose_guidance` to `run_phase1_pre_analysis`, `resolve_phase2_turn_context`, `run_phase3_character_cognition`, `run_phase5_post_turn_clerk`, or `save_turn_node(user_message=...)`.
  - Forward `prose_guidance=effective_prose_guidance` into `_assemble_p4_messages` (covering both primary Phase 4 and `ContentFilterBlockedError` fallback retry).

## Stage 2: Frontend Types, Mention Parsing & Stream Wiring
- [x] **Update `frontend/src/types/mechanics.ts` & `frontend/src/types/turn.ts`:**
  - Add `prose_guidance?: string | null;` to `PreTurnAnalysis` (`mechanics.ts`).
  - Add `prose_guidance?: string | null;` to `TurnSubmitOptions` (`turn.ts`).
  - Add `proseGuidance?: string | null;` to `CampaignTurnSendOptions` and `LiveStreamState` (`turn.ts`).
  - Add optional `prose_guidance?: string | null;` and `narrator_lines?: string[];` to `DecomposedUserMessage` (`turn.ts`) so existing test fixtures remain valid.
- [x] **Update `frontend/src/utils/mentions.ts`:**
  - Add `MentionPickerMode = "whisper" | "narrator_only" | "party_invite" | "party_kick"` and `MentionPickerItem = { kind: "narrator" } | { kind: "character"; character: CharacterRecord }`.
  - Add `buildMentionPickerItems(characters, filterText, mode = "whisper"): MentionPickerItem[]` (pins `{ kind: "narrator" }` first in `"whisper"` mode and exclusively in `"narrator_only"` mode when `filterText` is empty or matches `"narrator"` / `"prose guidance"`; omits in `"party_invite"` / `"party_kick"`).
  - Add `extractClientNarratorGuidance(rawText: string)` returning `{ cleanText, proseGuidance, narratorLines }` (linear line-by-line `@narrator:` match with precedence over character named `"Narrator"`).
  - Add `formatNarratorGuidanceLines(guidance: string): string` (prefixes each non-empty line with `@narrator: `) and `stripNarratorGuidanceLines(rawText: string): string`.
  - Update `decomposeClientUserMessage` to delegate `@narrator:` extraction before `charLookup`, exclude `@narrator:` lines from `public_text` and `whispers`, and always populate `prose_guidance` + `narrator_lines`.
- [x] **Update `frontend/src/hooks/useCampaignTurnActions.ts`:**
  - Extract `@narrator:` lines from `opts.userMessage` when initializing `liveStream` so `liveStream.userMessage` is clean and `liveStream.proseGuidance` holds merged guidance (`opts.proseGuidance` / extracted), and sync `proseGuidance: data.pre_turn?.prose_guidance ?? prev.proseGuidance` in `onPhase1Complete`.
  - Forward `...(opts.proseGuidance ? { prose_guidance: opts.proseGuidance } : {})` in `streamCampaignTurn` payload.

## Stage 3: Frontend Composer, Autocomplete, TurnCard, Codex & Styles
- [x] **Update `frontend/src/components/CharacterMentionPicker.tsx`:**
  - Extend `mode?: MentionPickerMode` (`"whisper" | "narrator_only" | "party_invite" | "party_kick"`) and add optional `onSelectNarrator?: () => void`.
  - Use `buildMentionPickerItems(characters, filterText, mode)` so `@narrator` renders pinned at the top (even when `characters.length === 0` in solo rooms) with amber `Sparkles` icon, label `@narrator`, badge `Prose Guidance · Ephemeral`, and muted subtitle, keeping `selectedIndex` synchronized with `ChatComposer.tsx`.
- [x] **Create `frontend/src/components/chat/ProseGuidancePill.tsx`:**
  - Export `ProseGuidancePill` (`{ guidance: string; defaultExpanded?: boolean }`), rendering a compact muted toggle button (`<Sparkles size={11} /> @narrator guidance` + `ChevronDown`/`ChevronUp`, `aria-expanded`) and `.prose-guidance-body` when expanded (`white-space: pre-wrap`).
- [x] **Update `frontend/src/components/chat/ChatComposer.tsx`:**
  - Keep `filteredMentionCharacters` and `handleRemoveMentionChip` backwards-compatible; add optional `mentionPickerItems?: MentionPickerItem[]`, `onSelectNarrator?: () => void`, and `onRemoveNarratorGuidance?: () => void` (deriving `effectiveMentionItems` via `buildMentionPickerItems` when `mentionPickerItems` is omitted).
  - Update keyboard navigation (`ArrowDown` / `ArrowUp` / `Tab` / `Enter`) to index into `effectiveMentionItems`, invoking `onSelectNarrator()` (or inserting `@narrator: ` fallback) when `picked.kind === "narrator"`.
  - Render `.composer-mention-chips-strip` whenever `decomposedInput.whispers.length > 0 || Boolean(decomposedInput.prose_guidance) || (decomposedInput.narrator_lines?.length ?? 0) > 0`, updating the label (`"Active Cues:"` / `"Prose Guidance:"` / `"Targeted Whispers:"`) and rendering a removable amber `.composer-mention-chip.composer-mention-chip--narrator` chip.
- [x] **Update `frontend/src/components/ChatStage.tsx`:**
  - Wrap `useMagicWand` so `value` receives `stripNarratorGuidanceLines(inputText)`, `onChange` preserves any existing raw `@narrator:` lines, and `disabled` checks `!strippedWandText.trim()`.
  - Compute `cleanEffectiveRawInput` (`extractClientNarratorGuidance(effectiveRawInput).cleanText`) and pass it to `validateSlashCommandInput`, `partyCommandState`, and `choiceSlashWarning`.
  - Compute `mentionPickerItems = useMemo(() => buildMentionPickerItems(mentionPool, mentionQuery, mentionMode), ...)`; update `checkAndTriggerMention` (`L782`) so when `slashOverride !== null` and cursor is on a subsequent line (`lineStartIdx > 0`) starting with `@` (no `:`), it opens the picker in `"narrator_only"` mode; add `handleSelectNarratorMention` and `handleRemoveNarratorGuidance` (clearing `submitSlashError(null)` in both `handleRemoveMentionChip` and `handleRemoveNarratorGuidance`).
  - Keep `decomposedInput` (`L734`) extracting `prose_guidance` and `narrator_lines` even when `activeSlash !== null` (with `whispers: []` when `activeSlash !== null`).
  - Extend `handleInvokeSearch(focus?, proseGuidance?)` and `handleInvokeNarrator(mode, directive?, durationMinutes?, proseGuidance?)` to pass `proseGuidance`.
  - In `handleSend`:
    - Run `extractClientNarratorGuidance(effectiveRawInput)`; block standalone `@narrator:` (when `narratorLines.length > 0` and `!cleanText.trim()` and `decomposedInput.whispers.length === 0` and `totalStagedOptionsCount === 0` and `activeSlash === null`) via `setSubmitSlashError("Add an action or dialogue alongside @narrator:, or use /narrate for a Narrator-only turn.")`.
    - Run slash command detection (`/gm`, `/help`, `/choice`, `/look`, `/search`, `/wait`, `/event`, `/narrate`) on `cleanText.trim()` (never flattening `@narrator:` into `arg`), forwarding `proseGuidance` into `handleInvokeSearch`, `handleInvokeNarrator`, `/narrate` `sendTurnWithRouting`, and `inferNarratorTurnOptions(editingTurn, cleanText.trim())`.
  - In `handleStartEdit`: append `formatNarratorGuidanceLines(turn.pre_turn.prose_guidance)` into `inputText` when `turn.pre_turn?.prose_guidance` is present.
  - In `handleSwipeRegenerate` and `handleRetryWithRoute`: forward `proseGuidance: turn.pre_turn?.prose_guidance ?? null`.
- [x] **Update `frontend/src/components/chat/chatHelpers.tsx`, `TurnCard.tsx`, and `LiveStreamingTurnCard.tsx`:**
  - In `renderUserMessageBubble` (`chatHelpers.tsx`): render `decomposed.public_text` whenever `@narrator:` lines were stripped (`(decomposed.narrator_lines?.length ?? 0) > 0 || Boolean(decomposed.prose_guidance)`) even when `whispers.length === 0`.
  - In `TurnCard.tsx`: render `<ProseGuidancePill guidance={turn.pre_turn.prose_guidance} />` inside `.turn-prompt-slot` below the cue/user-bubble slot when `turn.pre_turn?.prose_guidance` is non-empty.
  - In `LiveStreamingTurnCard.tsx`: render `<ProseGuidancePill guidance={liveStream.proseGuidance} />` beneath the cue/user-bubble slot when `liveStream.proseGuidance` is non-empty.
- [x] **Update `frontend/src/components/chat/SlashHelpTray.tsx`, `frontend/src/components/world/mechanics/mechanicsCatalog.ts` & `backend/app/reference/game_mechanics_catalog.json`:**
  - Document `@narrator: <guidance>` in `SlashHelpTray.tsx` footer.
  - Document `@narrator:` ephemeral Phase 4 prose guidance in `mechanicsCatalog.ts` (`directing-whispers-privacy` and cross-reference in `directing-narrator-clock`), then export `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.
- [x] **Update `frontend/src/styles/05-composer-and-slash.css` and `frontend/src/styles/04-chat-and-turns.css` (plus `15-responsive.css` if needed):**
  - `05-composer-and-slash.css`: style `.mention-picker-item--narrator`, `.mention-picker-avatar--narrator`, `.mention-badge-ephemeral`, and `.composer-mention-chip--narrator` using semantic `--amber-*` tokens.
  - `04-chat-and-turns.css`: style `.prose-guidance-pill-wrap`, `.prose-guidance-pill`, and `.prose-guidance-body` using muted/amber tokens, zero `!important`, zero unused classes.

## Stage 4: Tests & Verification
- [x] **Backend tests (`backend/tests/test_narrator_prose_guidance.py` & `backend/tests/test_verbatim_turn_recall_and_ceilings.py`):**
  - Unit tests for `extract_narrator_prose_guidance`, `sanitize_prose_guidance_for_prompt` (XML tag breakout escaping + plain `<` preservation + length cap), `decompose_user_message` precedence over a character named `"Narrator"`, `filter_user_message_for_character`, `sanitize_history_for_episodic_summary`, and `build_turn_verbatim_index_specs` ignoring `@narrator:` even with a `"Narrator"` character.
  - Unit tests for `build_zone4_ephemeral_tail_frame` & `assemble_four_zone_messages` verifying `<prose_guidance>` appears in Zone 4 while Zone 1–3 remain unchanged (and empty when `None`).
  - Turn pipeline integration tests (`submit_campaign_turn_sync` / `stream_campaign_turn`):
    - `@narrator:` stripped from `saved_turn.user_message`, stored on `saved_turn.pre_turn.prose_guidance`, absent from Phase 1/2/3/5 prompts & `turn_verbatim` & subsequent turn Zone 3, present in Phase 4 prompt (including fallback retry).
    - Standalone `@narrator:` (and empty `@narrator:   ` alone) rejected with HTTP `422`.
    - Combinable with `@Character:` whispers, `/search`, `/party`, staged `/choice`, narrator modes, and `req.prose_guidance` on Swipe.
- [x] **Frontend tests (`frontend/src/utils/__tests__/mentions.test.ts` & `frontend/src/components/__tests__/narratorProseGuidance.test.tsx`):**
  - `mentions.test.ts`: `@narrator:` extraction, case-insensitivity, precedence over `"Narrator"` character, `buildMentionPickerItems` (whisper, `narrator_only`, `party_*`, empty/solo room), `extractClientNarratorGuidance`, `formatNarratorGuidanceLines`, `stripNarratorGuidanceLines`.
  - `narratorProseGuidance.test.tsx` (Node Vitest + `ReactDOMServer.renderToStaticMarkup`): `CharacterMentionPicker` (pinned `@narrator` in solo/empty room, `narrator_only`, excluded in party mode), `ChatComposer` (amber `@narrator` chip & dynamic label), `ProseGuidancePill` (collapsed & `defaultExpanded`), and `TurnCard` / `LiveStreamingTurnCard` (clean user bubble + `@narrator guidance` pill).
- [x] **Run full verification suite inside `.worktrees/narrator-prose-guidance`:**
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run mechanics:export && npm --prefix frontend run mechanics:check`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Stage 5: Planned Sibling Wiki Updates (Applied at Merge Time)
- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: Add a dedicated subsection alongside `@Character:` whispers & Narrator commands explaining `@narrator: <guidance>` syntax, Phase 4 ephemeral scope, standalone vs `/narrate`, and Edit/Swipe behavior.
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: Note `@narrator` in the `@` mention picker, amber composer chip, and expandable `@narrator guidance` pill on TurnCard.
- [x] `../cybercantina-wiki/Architecture-Context-Memory-and-State.md`: Document `<prose_guidance>` in Zone 4's ephemeral tail frame and its exclusion from `user_message`, Zone 1–3, CARE, and `turn_verbatim`.
