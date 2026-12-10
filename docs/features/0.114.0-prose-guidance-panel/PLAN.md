---
feature: prose-guidance-panel
target_version: 0.114.0
document_type: plan
status: completed
last_updated: 2026-12-10
---

# Implementation Plan
## Ephemeral Prose Guidance Slide-Up Panel

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/prose-guidance-panel` (`feat/prose-guidance-panel`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Types & Pure Prose Guidance Utilities
*(Respect `frontend/.dependency-cruiser.cjs`: `src/types/` has zero outgoing deps; `src/utils/` imports only `src/types/` and sibling utilities. Keep `frontend/src/utils/mentions.ts` and `applyTopNarratorHints` in `proseDiagnosticsHelpers.ts` intact for existing unit tests.)*

- [x] Update `frontend/src/types/turn.ts` and `frontend/src/types/index.ts`:
  - Add `"prose_guidance"` to `ComposerTrayId`.
  - Define and export `ProseGuidanceEntry { id: string; text: string }`.
- [x] Create `frontend/src/utils/proseGuidance.ts`:
  - Implement `createProseGuidanceEntry`, `cloneProseGuidanceEntries`, `pruneEmptyProseGuidanceEntries`, `proseGuidanceEntriesFromText`, `joinProseGuidanceEntries`, `getProseGuidanceTotalChars`, `getMaxLengthForProseGuidanceRow` (accounting for `"\n"` separators between non-empty rows under `PROSE_GUIDANCE_MAX_CHARS = 1000`).
  - Implement `hasStagedProseGuidanceHint`, `appendStagedProseGuidanceHint`, and `applyTopStagedProseGuidanceHints` (evaluating duplicates and combined budget across both staged entries and optional inline `@narrator:` text in `inputText`).
  - Implement `stripMentionTriggerLine(rawText, cursorPos)` (cleans `@...` trigger on cursor line without leaving trailing blank lines when selecting `@narrator` from `CharacterMentionPicker`).
  - Implement `extractInlineNarratorLineAtCursor(rawText, cursorPos)` (extracts non-empty `@narrator: <text>` lines on newline, leaving empty `@narrator:   ` lines untouched) and `mergeProseGuidanceForSend(entries, inlineGuidance)` (preserves staged-first order, case-insensitive deduplication, `"\n"` join, and `1000`-char cap).

---

## Stage 2: State Hook, Drawer & Collapsed Bar Components + Styles
*(Keep all production files within CI budgets: `<= 800` LOC `.ts`/`.tsx`, `<= 900` LOC CSS partial, and satisfy `css:audit` orphan-class and reduced-motion rules.)*

- [x] Create `frontend/src/components/chat/hooks/useProseGuidanceState.ts`:
  - Manage `stagedEntries`, synchronous `stagedEntriesRef`, `pulseNonce`, `guidanceNotice`, and row input ref registration / pending focus ID for auto-focusing newly opened or added rows.
  - Distinguish `expandPanel()` (opens `activeTray = "prose_guidance"` for existing entries without adding a blank row) from `openPanelForNewEntry()` (opens drawer and appends/focuses a new blank row if `totalChars < PROSE_GUIDANCE_MAX_CHARS`, or focuses last row + sets cap notice if at cap).
  - Provide `useCallback`-stabilized `addEntry`, `updateEntry`, `removeEntry`, `clearAll`, `hydrateFromGuidance`, `restoreEntries`, `stageInlineLines`, `insertDiagnosticHint`, `applyTopDiagnosticHints`, and `consumeForSend()` / `getMergedForSend(inlineGuidance)`.
  - Automatically prune empty/whitespace-only rows whenever `activeTray` transitions away from `"prose_guidance"`.
- [x] Create `frontend/src/components/chat/ProseGuidanceDrawer.tsx`:
  - Export `ProseGuidanceCollapsedBar`: rendered when `nonEmptyCount > 0` and `activeTray !== "prose_guidance"`, using valid non-nested HTML (`<div className="prose-guidance-collapsed-bar">` with sibling expand `<button type="button" aria-expanded="false">` and clear `<button type="button">`), displaying Sparkles icon, `Prose Guidance (N)` badge, single-line truncated preview when `N === 1`, `X / 1000` budget counter, and `.prose-guidance-collapsed-bar--pulse` highlight when `pulseNonce > 0`.
  - Export `ProseGuidanceDrawer`: expanded slide-up panel inside `activeTray === "prose_guidance"` with header (`Sparkles`, `Prose Guidance (Next Turn Only)`, `<MechanicsHelpButton topicId="directing-prose-diagnostics" />`, `X / 1000`, `Clear All`, Collapse button), directly editable numbered rows (`input` with dynamic `maxLength` via `getMaxLengthForProseGuidanceRow`, per-row `Trash2`), `+ Add guidance` button, inline `guidanceNotice` alert (when set), and ephemerality caption.
  - Row `<input>` `onKeyDown`: unconditionally `e.preventDefault(); e.stopPropagation();` on `Enter` (even at `1,000`-char cap so `Enter` never submits the outer `<form>`), adding/focusing a new row when budget permits; on `Escape`, `e.preventDefault(); e.stopPropagation();` collapse drawer, prune blank rows, and focus `textareaRef`.
- [x] Update `frontend/src/components/chat/composer/composerHelpers.ts`:
  - Define and export `ChatComposerProseGuidanceProps` (mirroring `ChatComposerGmProps`). Keep `isComposerSendDisabled` unchanged so guidance-only remains disabled.
- [x] Update `frontend/src/styles/05d-mentions-and-slash.css` and `frontend/src/styles/15b-responsive-phone-and-a11y.css`:
  - Delete now-orphaned `.composer-mention-chip--narrator` and `.composer-mention-chip--narrator .mention-chip-name` rules from `05d-mentions-and-slash.css`.
  - Add `.prose-guidance-collapsed-bar` (+ `--pulse` and `@keyframes proseGuidancePulse` using CSS variables only) and `.prose-guidance-drawer-box` styles in `05d-mentions-and-slash.css`.
  - Add mobile responsive rules (`<= 620px`) and register `.prose-guidance-drawer-box`, `.prose-guidance-collapsed-bar`, `.prose-guidance-collapsed-bar--pulse` under `@media (prefers-reduced-motion: reduce)` in `15b-responsive-phone-and-a11y.css`.

---

## Stage 3: Composer, Turn Lifecycle, Edit Mode & Context Health Wiring
*(Keep `ContextHealthModal.tsx` at `1003 / 1003` LOC with **zero edits**, `ChatStage.tsx <= 800` LOC, and `ComposerInputArea.tsx <= 800` LOC.)*

- [x] Update `frontend/src/components/chat/composer/ComposerDrawers.tsx`:
  - Accept optional `proseGuidance?: ChatComposerProseGuidanceProps`.
  - When `!isGmActive`: render `ProseGuidanceCollapsedBar` directly above `.composer-card` when `nonEmptyCount > 0 && activeTray !== "prose_guidance"`, and render `ProseGuidanceDrawer` when `activeTray === "prose_guidance"`. (When `isGmActive`, `ComposerDrawers` continues returning `null` so GM Talk hides both cleanly while preserving state.)
- [x] Update `frontend/src/components/chat/composer/ComposerFooterControls.tsx`:
  - Accept optional `onOpenProseGuidance?: () => void`.
  - Add a visually separated `Prose Guidance (Next Turn)…` item at the bottom of the `Narrator` flyout menu (`setActivePopover("none")` + `onOpenProseGuidance?.()`).
- [x] Update `frontend/src/components/chat/composer/ComposerInputArea.tsx`:
  - Remove the `@narrator` chip block and dead `onRemoveNarratorGuidance` prop; `.composer-mention-chips-strip` renders strictly when `hasWhispers` is true.
  - On `Shift+Enter` (or coarse-pointer `Enter` inserting a newline) in `handleStoryKeyDown`, inspect cursor line via `extractInlineNarratorLineAtCursor`: if non-empty `@narrator: <text>`, prevent newline, stage via `onStageInlineNarratorLine`, update `inputText` + cursor (unless `limit_reached`), and keep the panel collapsed with pulse.
  - Render inline `guidanceNotice` banner if staging hit the `1,000`-char cap.
- [x] Update `frontend/src/components/chat/ChatComposer.tsx`:
  - Accept optional `proseGuidance?: ChatComposerProseGuidanceProps` and remove `onRemoveNarratorGuidance`.
  - Wire `proseGuidance` into `ComposerDrawers`, `ComposerInputArea`, and `ComposerFooterControls` (`onOpenProseGuidance`), and route `handleSelectNarratorFallback` to `proseGuidance?.onOpenForNewEntry`.
- [x] Update `frontend/src/components/chat/hooks/useComposerSlashAndMentions.ts`:
  - Accept optional `onOpenProseGuidance?: () => void`.
  - Update `handleSelectNarratorMention` to strip the `@...` trigger on the cursor line via `stripMentionTriggerLine`, close the mention picker, and invoke `onOpenProseGuidance?.()`. Remove dead `handleRemoveNarratorGuidance`.
- [x] Update `frontend/src/components/chat/hooks/useTurnSubmission.ts`:
  - Accept `stagedProseGuidanceRef`, `stageInlineProseGuidance`, `clearStagedProseGuidance`, and `restoreStagedProseGuidance`.
  - In `handleSend`: when `extracted.narratorLines.length > 0 && !cleanRaw && decomposedInput.whispers.length === 0 && totalStagedOptionsCount === 0 && activeSlash === null`, stage non-empty `extracted.proseGuidance` lines into `stagedEntries` and clear `inputText` (keeping the bar collapsed with pulse; show cap notice if `limit_reached`, or show the existing error if all `@narrator:` lines were empty).
  - Merge `stagedProseGuidanceRef.current` + inline `proseGuidance` via `mergeProseGuidanceForSend` and clear `stagedEntries` **only when actually sending**:
    - `handleSend` (standard submit, `narratorOpts.isNarrator`, `/narrate <arg>`, while preserving staged entries on `/gm`, `/help`, `/choice`, bare `/narrate`, validation errors, and `parsedDice` errors),
    - `handleInvokeNarrator` (**strictly after** `if (mode === "custom") { setActiveTray("custom_directive"); return; }`, covering `Look Around`, `Pass TimeDrawer` presets/custom wait, `Complication`, `/look`, `/wait`, `/event`),
    - `handleInvokeSearch` (**strictly after** early-return guards and `parsedDice` check),
    - `handleQuickExit` (after `!isBusy`),
    - `handleSendCustomDirective` (after `!trimmed || isBusy`).
  - Snapshot and restore `stagedProseGuidance` in `draftSnapshot` / `restoreDraftIfEmpty` (checking `stagedProseGuidanceRef.current.length === 0`).
- [x] Update `frontend/src/components/chat/stage/chatStageHelpers.ts`, `frontend/src/components/chat/hooks/useTurnEditAndActions.ts`, and `frontend/src/components/chat/hooks/useChatStageEffects.ts`:
  - Add `stagedProseGuidance: ProseGuidanceEntry[]` to `StashedComposerDraft`.
  - In `handleStartEdit`: include `nonEmptyProseGuidanceCount > 0` in the stashing guard; hydrate `turn.pre_turn?.prose_guidance` into `stagedEntries` via `hydrateFromGuidance` (collapsed) and set `inputText = turn.user_message` directly without `@narrator:` concatenation.
  - In `handleCancelEdit`: restore `stagedProseGuidance` from `stashedDraftRef.current` or call `clearStagedProseGuidance()` in the `else` branch.
  - In `useChatStageEffects.ts`: call `clearStagedProseGuidance()` when switching campaigns or changing active branch leaf turn.
- [x] Update `frontend/src/components/ChatStage.tsx` and `frontend/src/components/chat/ContextHealthProseTab.tsx` *(zero edits to `ContextHealthModal.tsx`)*:
  - Wire `useProseGuidanceState` in `ChatStage.tsx`, passing `proseGuidance` to `ChatComposer`, `onOpenProseGuidance` to `useComposerSlashAndMentions`, and focus-return to `textareaRef` when `Escape` closes `activeTray === "prose_guidance"`.
  - In `ChatStage.tsx`, pass combined `composerInputText` (`inputText` + `formatNarratorGuidanceLines(proseGuidance.joinedGuidance)`) and staged-hint callbacks (`proseGuidance.insertDiagnosticHint`, `proseGuidance.applyTopDiagnosticHints`) to `ContextHealthModal`.
  - In `ContextHealthProseTab.tsx`, refine `limitNotice` copy to reference Prose Guidance entries (`PROSE_GUIDANCE_MAX_CHARS = 1000`) while preserving its existing props and `hasNarratorGuidanceHint(composerInputText, hintText)` contract.

---

## Stage 4: Codex Mechanics Sync, Tests & Full Verification
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`directing-whispers-mentions`, `directing-prose-diagnostics`) to document the conditional Prose Guidance bar/drawer, Narrator menu entry, `@narrator` / `Shift+Enter` hybrid staging, and Context Health integration (article count stays at `27`).
- [x] Regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.
- [x] Update `frontend/src/components/__tests__/narratorProseGuidance.test.tsx`:
  - Update the old `.composer-mention-chip--narrator` assertion (lines 219–298) to verify whisper-only chip strip + `ProseGuidanceCollapsedBar` / `ProseGuidanceDrawer` rendering while preserving `SlashHelpTray` `@narrator: <guidance>` and `TurnCard` / `LiveStreamingTurnCard` `ProseGuidancePill` assertions.
- [x] Add `frontend/src/utils/__tests__/proseGuidance.test.ts`:
  - Test entry helpers, `\n`-aware `getProseGuidanceTotalChars` and `getMaxLengthForProseGuidanceRow`, `hasStagedProseGuidanceHint` / `appendStagedProseGuidanceHint` / `applyTopStagedProseGuidanceHints` across staged + inline text, `stripMentionTriggerLine`, `extractInlineNarratorLineAtCursor` (including leaving empty `@narrator:   ` untouched), and `mergeProseGuidanceForSend` deduplication/order/cap.
- [x] Add `frontend/src/components/chat/__tests__/proseGuidanceDrawer.test.tsx`:
  - Node-only SSR (`ReactDOMServer.renderToStaticMarkup`) tests covering:
    - `ProseGuidanceCollapsedBar` hidden when `0` entries, count + 1-entry preview + `X/1000` when `1`, count without single preview when `> 1`, `--pulse` class, and non-nested expand + clear `<button>` structure.
    - `ProseGuidanceDrawer` numbered editable rows, `Clear All`, `X / 1000` counter, `+ Add guidance` disabled at cap, `guidanceNotice` banner, `<MechanicsHelpButton topicId="directing-prose-diagnostics" />`, and ephemerality caption.
    - `ComposerDrawers` rendering collapsed bar vs expanded drawer vs `isGmActive` hiding, `ComposerFooterControls` Narrator popover `Prose Guidance (Next Turn)…` item, and `ComposerInputArea` whisper-only chip strip.
- [x] Run full verification suite inside `.worktrees/prose-guidance-panel`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest -n auto backend/tests`
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Stage 5: Planned Sibling Wiki Updates (Deferred Until Merge Time)
*(Per `AGENTS.md`, apply and verify in `../cybercantina-wiki` on `master` only when merging `feat/prose-guidance-panel` to `main`.)*
- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md` (Ephemeral Prose Guidance `@narrator:`): Document the conditional collapsed Prose Guidance bar above the composer, click-to-expand inline row editor (`1,000`-char shared budget), hybrid `@narrator` / **Narrator → Prose Guidance (Next Turn)…** / `Shift+Enter` staging, universal next-turn consumption across quick actions, and Edit Last Turn collapsed rehydration.
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md` (Action Composer): Update the composer description to reference the conditional Prose Guidance bar/drawer and Narrator popover entry alongside Director Choices.
- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md` (Prose Variety Tab): Note that `+ @narrator:` and **Add Top Hints** stage straight into the collapsed Prose Guidance bar above the composer.
- [x] Verify `../cybercantina-wiki/_Sidebar.md` and `Home.md` remain accurate.
