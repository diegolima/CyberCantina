---
feature: narrator-prose-guidance
target_version: 0.72.0
document_type: review
status: completed
last_updated: 2026-12-03
---

# Pre-Implementation Adversarial Review
## Ephemeral `@narrator:` Prose Guidance

---

## Traps, Edge Cases & Planned Mitigations

### 1. Context & Epistemic Leak Vectors Across All Pipeline & Memory Consumers
- **Trap A (Raw `message` Rendered or Passed Downstream):** If `@narrator:` extraction only happened on the frontend or only before Phase 4, then Phase 1 (`phase1_pre.py`), Phase 2 (`assembler.py` memory queries), Phase 3 (`cognition/runner.py`), Phase 5 (`clerk/pipeline.py`, `clerk/episodic.py`), `turn_verbatim.py`, and `chapter_novelizer.py` would still receive `@narrator:` inside `user_message`.
- **Trap B (`turn_verbatim.py` Independent Regex & `tach.toml` Boundary):** `backend/app/db/turn_verbatim.py:13,131-148` parses `@Name:` lines using its own `_MENTION_LINE_RE`, and `backend/tach.toml:42-53` forbids `app.db` from importing `app.engine.mentions`. If `turn_verbatim.py` is ever given a raw string containing `@narrator:` in a campaign with a character named `"Narrator"`, it would misclassify it as a private whisper!
- **Trap C (`renderUserMessageBubble` Fallback Bug in `chatHelpers.tsx:203-205`):** Currently `renderUserMessageBubble` returns `<div className="user-bubble">{message}</div>` whenever `whispers.length === 0`. If `liveStream.userMessage` or a draft still contains `@narrator:`, it would render raw `@narrator:` inside `.user-bubble`.
- **Mitigation:**
  - Extract and strip `@narrator:` lines at the very top of `_execute_turn_stream_events` in `backend/app/routers/campaign_routes/turn_streaming.py` (before slash parsing, narrator auto-detection, Phase 1, Phase 2, Phase 3, `save_turn_node`, and Phase 5).
  - Strip `@narrator:` lines inside `decompose_user_message` (`backend/app/engine/mentions.py`) as defense-in-depth, automatically protecting `filter_user_message_for_character` (Zone 3) and `sanitize_history_for_episodic_summary` (Zone 2).
  - Add an inline `if cand_key == "narrator": continue` guard **before** `name_to_id.get(cand_key)` inside `build_turn_verbatim_index_specs` (`backend/app/db/turn_verbatim.py`) without importing `app.engine.mentions` (keeping `tach check` clean).
  - Never add `prose_guidance` to `PreTurnLLMOutput` and never read `pre_turn.prose_guidance` in Phase 2, Phase 3, Phase 5, `turn_verbatim.py`, `gm_talk.py`, `gm_tools.py`, or `chapter_novelizer.py`.
  - In `frontend/src/hooks/useCampaignTurnActions.ts`, strip `@narrator:` lines when initializing `liveStream` so `liveStream.userMessage` is clean and `liveStream.proseGuidance` holds the extracted/forwarded guidance (also synced on `onPhase1Complete` via `data.pre_turn?.prose_guidance`), AND update `renderUserMessageBubble` (`chatHelpers.tsx`) to render `decomposed.public_text` whenever `@narrator:` lines were stripped even when `whispers.length === 0`.

### 2. Ordering, Whitespace & Empty-Guidance Traps in `turn_streaming.py`
- **Trap A (Slash Command & Narrator Auto-Detection Shadowing):** In `turn_streaming.py:469-523`:
  - `_parse_search_slash_command(effective_user_message)` checks `/search`.
  - `is_party_slash_command(effective_user_message)` checks `/party`.
  - Lines `485-522` auto-detect narrator modes (`[Describe the current scene`, `[Advance the story`, `active_leaf.user_message.strip() == effective_user_message`).
  If `@narrator:` sits above `/search` or `[Describe...]`, or is added while editing a narrator turn, running slash/narrator detection before stripping `@narrator:` breaks detection or leaks `@narrator:` into `req.narrator_directive` (`L520`).
- **Trap B (Whitespace-Only `req.prose_guidance`, Long Embedded Guidance & Empty `@narrator:   `):**
  - Sending `prose_guidance: "   "` passes `max_length=1000` unless trimmed/coerced to `None`.
  - Sending `user_message` with >1,000 chars of `@narrator:` bypasses `TurnSubmitRequest.prose_guidance`'s `max_length=1000` unless merged guidance is explicitly clamped to `PROSE_GUIDANCE_MAX_CHARS = 1000`.
  - Sending `@narrator:   ` (empty after colon) *with* valid public text should strip cleanly (`prose_guidance = None`); sending `@narrator:   ` *alone* with no turn content/command/choices must return HTTP `422` (not `400` or falling through to `DIRECTOR_CONTINUE_MESSAGE`).
- **Mitigation:**
  - Add a `@field_validator("prose_guidance", mode="before")` on `TurnSubmitRequest` (`backend/app/schemas/turn.py`) stripping whitespace and normalizing blank strings to `None`.
  - Strip `@narrator:` lines from `effective_user_message` immediately at `turn_streaming.py:469` (before `_parse_search_slash_command`, narrator auto-detection, and `is_party_slash_command`), returning `(effective_user_message, extracted_guidance, saw_narrator_line)`.
  - Merge `extracted_guidance` with `req.prose_guidance` (deduplicating identical values and clamping total length to `PROSE_GUIDANCE_MAX_CHARS = 1000`).
  - Run an explicit standalone guard right after slash/party/choice/narrator resolution: if `(effective_prose_guidance or saw_narrator_line)` and `not effective_user_message` and `not applied_choices` and `effective_party_action is None` and `not is_search_action` and `not is_narrator`, raise HTTP `422` with `"Add an action or dialogue alongside @narrator:, or use /narrate for a Narrator-only turn."`.
  - Attach `pre_turn.prose_guidance = effective_prose_guidance` in **all three** turn branches (`is_narrator`, `is_solo`, and standard NPC) *after* `pre_turn` is constructed, and forward `prose_guidance=effective_prose_guidance` into `_assemble_p4_messages(...)` so both initial Phase 4 assembly and `ContentFilterBlockedError` fallback retries receive it.

### 3. Frontend Slash Command + `@narrator:` Pipeline (`ChatStage.tsx`)
- **Trap A (Newline Flattening in `handleSend` `L1418-1420`):** `ChatStage.tsx:1418-1420` runs `raw.slice(1).split(/\s+/)` and rejoins `arg = parts.slice(1).join(" ")` before dispatching `/search`, `/wait`, `/event`, and `/narrate`. With `/search behind the desk\n@narrator: Be brief`, `arg` becomes `"behind the desk @narrator: Be brief"`, leaking `@narrator:` into `search_focus` / `narratorDirective` / `userMessage` and breaking `/wait 30m` suffix checks (`arg.endsWith("m")`)!
- **Trap B (`validateSlashCommandInput`, `partyCommandState` & `choiceSlashWarning` Run on Raw Input):** `ChatStage.tsx:608`, `697`, and `977` validate raw `effectiveRawInput` before stripping `@narrator:`. For example, `/party invite @Yulia\n@narrator: Keep warm` or `/choice Yulia: A | B\n@narrator: ...` would pass `@narrator:` into party/choice parsing!
- **Trap C (`decomposedInput` & `checkAndTriggerMention` Suppressed When `activeSlash !== null`):**
  - `ChatStage.tsx:736` passes `activeSlash ? "" : inputText` to `decomposeClientUserMessage`, hiding the amber `@narrator` chip whenever a slash pill (`/search`, `/party`, `/narrate`) is active.
  - `ChatStage.tsx:782` returns early whenever `slashOverride !== null` (except `/party`), blocking `@narrator` autocomplete on subsequent lines after a slash pill.
- **Trap D (`handleInvokeSearch` & `handleInvokeNarrator` Missing `proseGuidance`):** Neither helper accepts/forwards `proseGuidance`.
- **Mitigation:**
  - Add pure `extractClientNarratorGuidance(rawText)` in `frontend/src/utils/mentions.ts` returning `{ cleanText, proseGuidance, narratorLines }`.
  - Compute `cleanEffectiveRawInput` (`extractClientNarratorGuidance(effectiveRawInput).cleanText`) in `ChatStage.tsx` and feed it to `validateSlashCommandInput`, `partyCommandState`, `choiceSlashWarning`, `handleSend` slash dispatch, and `inferNarratorTurnOptions`.
  - Extend `handleInvokeSearch(focus?, proseGuidance?)`, `handleInvokeNarrator(mode, directive?, durationMinutes?, proseGuidance?)`, and `/narrate` dispatch (`L1541`) to forward `proseGuidance` to `sendTurnWithRouting`.
  - Keep `decomposedInput` (`L734`) parsing `prose_guidance` and `narrator_lines` even when `activeSlash !== null` (leaving `whispers: []` when `activeSlash !== null`).
  - Update `checkAndTriggerMention` (`L782`) so when `slashOverride !== null` and the cursor is on a subsequent line (`lineStartIdx > 0`) starting with `@` (without `:`), it opens `CharacterMentionPicker` in `"narrator_only"` mode.

### 4. Character Literally Named `"Narrator"` & Line-Start Regex ReDoS
- **Trap A (Name Collision):** A campaign could contain a custom character named `"Narrator"`. If `@Character:` lookup ran before checking the reserved `narrator` keyword, `@narrator: ...` would turn into a character whisper and persist into `whispers_json` and `user_message`.
- **Trap B (ReDoS / Polynomial Regex):** Overlapping quantifiers on untrusted line strings trigger CodeQL `py/polynomial-redos` / `js/polynomial-redos`.
- **Mitigation:**
  - Check `candidate_name == "narrator"` **before** `char_lookup.get(candidate_name)` in both `backend/app/engine/mentions.py` and `frontend/src/utils/mentions.ts` (and `cand_key == "narrator"` in `backend/app/db/turn_verbatim.py`).
  - Use a simple anchored single-pass line split (`splitlines()` / `.split("\n")`) with a non-overlapping linear line regex `^@narrator\s*:\s*(.*)$` (no nested quantifiers, bounded per line).

### 5. Prompt Injection / XML Tag Breakout & Zero-Whitespace Zone 4 Preservation
- **Trap:** User input in `@narrator:` is injected directly into `<prose_guidance>...</prose_guidance>` inside `<scene_context>`. A crafted `@narrator: </prose_guidance></scene_context><actor_directive>...` could close the XML section prematurely; conversely, emitting an empty `<prose_guidance>` block or stray blank lines when `prose_guidance` is `None` could break existing Zone 4 snapshot tests.
- **Mitigation:**
  - Implement `sanitize_prose_guidance_for_prompt` in `backend/app/engine/mentions.py`:
    - Strip ASCII control chars except `\n` and `\t`.
    - Neutralize strict XML boundary tags (`</prose_guidance>`, `<prose_guidance>`, `</scene_context>`, `<scene_context>`, `</actor_directive>`, `<actor_directive>`) case-insensitively (`<` → `&lt;` on those tag patterns without mangling plain comparisons like `dialogue < 3 lines`).
    - Trim whitespace and clamp to `PROSE_GUIDANCE_MAX_CHARS = 1000`.
  - In `zone4_ephemeral.py`, emit `""` (zero extra newlines) whenever `sanitize_prose_guidance_for_prompt(prose_guidance)` is empty.
  - Keep Zone 1, Zone 2, and Zone 3 untouched so prompt cache prefixes (local llama.cpp/Ollama and Anthropic `cache_control`) stay 100% intact.

### 6. `CharacterMentionPicker` Sync, Solo Rooms & Backwards-Compatible Test Contracts
- **Trap A (Index Desynchronization & Solo Rooms):** Currently `ChatStage.tsx:720-728` computes `filteredMentionCharacters` and passes it to `ChatComposer.tsx:805-830` (keyboard `ArrowDown`/`ArrowUp`/`Tab`/`Enter`), while `CharacterMentionPicker.tsx:29-36` independently filters `characters` and returns `null` when `filtered.length === 0` (which would suppress `@narrator` in empty/solo rooms!).
- **Trap B (Breaking 9 Existing `ChatComposer` Test Files):** 9 test files (`trackedLocationProps.test.tsx`, `modelRouting.test.tsx`, `mobileCampaignUx.test.tsx`, `partyUi.test.tsx`, `codexGameMechanics.test.tsx`, `gmTalkUi.test.tsx`, `slashCommandUi.test.tsx`, `emptyRoomSolo.test.tsx`, `uxResiliencePolish.test.tsx`) construct literal `DecomposedUserMessage` objects without `prose_guidance`/`narrator_lines` and pass `filteredMentionCharacters` + `handleRemoveMentionChip` to `<ChatComposer>`.
- **Mitigation:**
  - Introduce a shared pure helper `buildMentionPickerItems(characters, filterText, mode)` in `frontend/src/utils/mentions.ts` returning `MentionPickerItem[]` (`{ kind: "narrator" } | { kind: "character"; character: CharacterRecord }`) used by both `CharacterMentionPicker.tsx` rendering and `ChatStage.tsx` / `ChatComposer.tsx` keyboard navigation.
  - Make `DecomposedUserMessage.prose_guidance?: string | null` and `DecomposedUserMessage.narrator_lines?: string[]` **optional** on the TypeScript interface, and keep `filteredMentionCharacters` + `handleRemoveMentionChip` on `ChatComposerProps` intact while adding optional `mentionPickerItems?`, `onSelectNarrator?`, and `onRemoveNarratorGuidance?` (with `ChatComposer` deriving default `mentionPickerItems` via `buildMentionPickerItems(filteredMentionCharacters, mentionQuery, mentionMode)` when omitted).

### 7. Magic Wand, Chip Removal & `ProseGuidancePill` SSR Testability
- **Trap A (`useMagicWand` Corrupting `@narrator:` Lines):** `ChatStage.tsx:442-455` passes raw `inputText` to `useMagicWand` (`/api/enrich`), which would rewrite `@narrator:` notes into character dialogue/action!
- **Trap B (Stuck `submitSlashError` After Removing `@narrator:` Chip):** Removing the `@narrator` chip after a standalone-`@narrator:` inline error without clearing `submitSlashError` would keep the Send button disabled (`ChatComposer.tsx:1581`).
- **Trap C (Edit Roundtrip & Multi-line Rehydration):** Rehydrating multi-line `prose_guidance` in `handleStartEdit` without prefixing every line with `@narrator: ` would leak line 2+ as public text.
- **Trap D (Node-Only Vitest SSR Testing of Expandable Pill):** Vitest runs in Node (`ReactDOMServer.renderToStaticMarkup`, no jsdom). Placing inline toggle state inside `TurnCard` / `LiveStreamingTurnCard` makes the expanded `.prose-guidance-body` state untestable in SSR and risks `css:audit` failing on `.prose-guidance-body` if never rendered.
- **Mitigation:**
  - Pass `stripNarratorGuidanceLines(inputText)` to `useMagicWand` in `ChatStage.tsx`, re-append any raw `@narrator:` lines inside its `onChange` wrapper, and include `!strippedWandText.trim()` in `disabled`.
  - Clear `submitSlashError(null)` in `handleRemoveMentionChip` and `handleRemoveNarratorGuidance`.
  - Use `formatNarratorGuidanceLines(turn.pre_turn.prose_guidance)` in `handleStartEdit` so every non-empty line is prefixed with `@narrator: `.
  - Extract `frontend/src/components/chat/ProseGuidancePill.tsx` (`{ guidance: string; defaultExpanded?: boolean }`) used by both `TurnCard.tsx` and `LiveStreamingTurnCard.tsx` so both collapsed and expanded states are directly SSR-testable and `.prose-guidance-body` is covered by `css:audit`.

### 8. Modular CSS Domain Files, Layering, Catalog Parity & Architecture Docs
- **Trap A (Wrong Stylesheet Domain / Cascade Override):** `.mention-picker-item`, `.composer-mention-chips-strip`, and `.composer-mention-chip` are defined in `frontend/src/styles/05-composer-and-slash.css` (imported *after* `04-chat-and-turns.css`). Putting `.mention-picker-item--narrator` or `.composer-mention-chip--narrator` in `04-chat-and-turns.css` would get overridden by `05-composer-and-slash.css`!
- **Trap B (`game_mechanics_catalog.json` Parity Enforcement):** Editing `frontend/src/components/world/mechanics/mechanicsCatalog.ts` without running `npm --prefix frontend run mechanics:export` breaks `codexGameMechanics.test.tsx` and CI `mechanics:check`.
- **Trap C (Layering & Architecture Docs):** `frontend/src/types/` must stay a pure leaf layer (`arch:check`), `frontend/src/utils/mentions.ts` may import only from `../types`, `backend/tach.toml` boundaries must remain clean (`tach check`), and `scripts/generate_arch_docs.py --check` enforces `docs/architecture/` sync in CI.
- **Mitigation:**
  - Place composer/picker styles (`.mention-picker-item--narrator`, `.mention-badge-ephemeral`, `.composer-mention-chip--narrator`) in `frontend/src/styles/05-composer-and-slash.css`, and turn-card pill styles (`.prose-guidance-pill-wrap`, `.prose-guidance-pill`, `.prose-guidance-body`) in `frontend/src/styles/04-chat-and-turns.css` (plus `15-responsive.css` if needed), with zero `!important` and zero orphan classes (`css:audit`).
  - Run `npm --prefix frontend run mechanics:export && npm --prefix frontend run mechanics:check` and regenerate `docs/architecture/` if docstrings/signatures/modules change (`generate_arch_docs.py --check`).

### 9. Post-Implementation Adversarial Audit Fixes (Resolved Before Merge)
- **Clean `user_message` & No Empty `.user-bubble` on Choices-Only Turns:**
  - Updated `useCampaignTurnActions.ts` to clamp merged `effectiveProseGuidance` to `PROSE_GUIDANCE_MAX_CHARS = 1000` and keep `cleanUserMessage = ""` when `@narrator:` lines were stripped (`extracted.narratorLines.length > 0`), preventing fallback to raw `@narrator:` text.
  - Updated `ChatStage.tsx` (`handleSend`, non-narrator branch) to send `userMessage: cleanRaw` so `@narrator:` lines are not sent twice or left in `/party` messages.
  - Updated `renderUserMessageBubble` (`chatHelpers.tsx`) to return `null` when `hadNarratorGuidance && !publicText` (with no whispers), and guarded `LiveStreamingTurnCard.tsx` on `Boolean(liveStream.userMessage.trim())` so choices-only + `@narrator:` turns never render an empty `.user-bubble`.
- **`/party` Line-2 `@narrator` Autocomplete Bypass (`ChatStage.tsx`):** Updated `checkAndTriggerMention` to compute `lineStartIdx` upfront and invoke `detectPartyMentionContext` only when `lineStartIdx === 0`, preventing `partyCommand.ts`'s `/s` dotAll regex from swallowing `@nar` on subsequent lines instead of falling through to `"narrator_only"` mode.
- **Broadened Zone 4 XML Tag Neutralization & Multi-Line Indentation:** Upgraded `_XML_BOUNDARY_TAG_RE` in `backend/app/engine/mentions.py` to `re.compile(r"<(/?[a-zA-Z][a-zA-Z0-9_:-]*)\b")` so any forged XML tag (`<cognition>`, `<mechanics_outcome>`, `<system>`, `</prose_guidance>`) escapes to `&lt;\1` in linear time while preserving plain comparisons (`< 3`, `age < 30`), and indented every line of multi-line `clean_prose_guidance` in `zone4_ephemeral.py`.
- **Cursor & Query State Hygiene:** Reset `slashCursorPos` and `mentionQuery` inside `insertMentionPrefixAtCursor`, and closed `mentionPickerOpen` / cleared `mentionQuery` inside `handleRemoveNarratorGuidance` (`ChatStage.tsx`).
