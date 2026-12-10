---
feature: prose-guidance-panel
target_version: 0.114.0
document_type: review
status: completed
last_updated: 2026-12-10
---

# Pre-Implementation Architectural Review
## Ephemeral Prose Guidance Slide-Up Panel

**Status:** Completed (`0.114.0`)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Tight CI File-Size Baselines (`scripts/check_code_budgets.py --check`)
- **Trap:** Several files touched by this feature sit at or near their ratcheted CI baseline (`caps.file_loc = 800`, `caps.css_file_loc = 900`):
  - `frontend/src/components/chat/ContextHealthModal.tsx`: **`1003 / 1003` LOC** (baseline-locked; growing by even 1 line fails `check_code_budgets.py --check`).
  - `frontend/src/components/ChatStage.tsx`: **`718 / 800` LOC**.
  - `frontend/src/components/chat/composer/ComposerInputArea.tsx`: **`707 / 800` LOC**.
  - `frontend/src/styles/05d-mentions-and-slash.css`: **`621 / 900` LOC**; `15b-responsive-phone-and-a11y.css`: **`585 / 900` LOC**.
- **Mitigation:**
  - Keep **`ContextHealthModal.tsx` completely unmodified** (`0` LOC growth): `ChatStage.tsx` computes a combined `composerInputText` string (`inputText` + `formatNarratorGuidanceLines(proseGuidance.joinedGuidance)`) and forwards staged-hint callbacks through the existing `onInsertNarratorHint` / `onApplyTopNarratorHints` props.
  - Place pure entry/budget/extraction/trigger-cleanup helpers in `frontend/src/utils/proseGuidance.ts`, hook state in `frontend/src/components/chat/hooks/useProseGuidanceState.ts`, and drawer/bar UI in `frontend/src/components/chat/ProseGuidanceDrawer.tsx`.
  - Group new composer props into an optional `proseGuidance?: ChatComposerProseGuidanceProps` interface in `composerHelpers.ts` (mirroring `gmMode?: ChatComposerGmProps`) so `ChatStage.tsx` and `ChatComposer.tsx` stay compact.
  - Removing the `@narrator` chip block from `ComposerInputArea.tsx` offsets the inline newline extraction logic, keeping `ComposerInputArea.tsx` well under `800` LOC.
  - Place new styles in existing `05d-mentions-and-slash.css` and `15b-responsive-phone-and-a11y.css` (~280–315 LOC headroom each), avoiding a new CSS partial that would require updating `styles.css` and `modalsCodexAndStylesDecomposition.test.tsx`.

### 2. 11 Existing `<ChatComposer>` Test Call Sites & Broken `narratorProseGuidance.test.tsx`
- **Trap:** `ChatComposer` is instantiated across 11 test files (`trackedLocationProps.test.tsx`, `mobileCampaignUx.test.tsx`, `codexGameMechanics.test.tsx`, `modelRouting.test.tsx`, `emptyRoomSolo.test.tsx`, `gmTalkUi.test.tsx`, `narratorProseGuidance.test.tsx`, `uxResiliencePolish.test.tsx`, `turnPipelineUiDecomposition.test.tsx`, `partyUi.test.tsx`, `slashCommandUi.test.tsx`). Making new `ChatComposerProps` required would break clean-room `tsc`, and `narratorProseGuidance.test.tsx:295-297` explicitly asserts `Prose Guidance:` and `composer-mention-chip--narrator`.
- **Mitigation:**
  - Make `proseGuidance?: ChatComposerProseGuidanceProps` optional on `ChatComposerProps` and `ComposerDrawersProps` so all existing test call sites compile unchanged.
  - Update `frontend/src/components/__tests__/narratorProseGuidance.test.tsx` (lines 219–298) to assert the whisper-only chip strip + `ProseGuidanceCollapsedBar` / `ProseGuidanceDrawer` rendering while keeping `SlashHelpTray`'s `@narrator: <guidance>` reference check intact.

### 3. `css:audit` Orphan Class Failure & Reduced-Motion Compliance (`frontend/scripts/audit-css.mjs`)
- **Trap:** `npm --prefix frontend run css:audit` fails if any CSS class in `frontend/src/styles/*.css` is unreferenced in `src/**` (removing the `@narrator` chip from `ComposerInputArea.tsx` orphans `.composer-mention-chip--narrator`), if an `animation` references an undefined `@keyframes`, or if new animated classes omit `@media (prefers-reduced-motion: reduce)`.
- **Mitigation:**
  - Delete `.composer-mention-chip--narrator` and `.composer-mention-chip--narrator .mention-chip-name` from `05d-mentions-and-slash.css` in the same step that removes the chip JSX.
  - Define `@keyframes proseGuidancePulse` cleanly in `05d-mentions-and-slash.css` using theme token colors (`--amber-border`, `--amber-bg-subtle`, zero raw hex/rgb literals).
  - Add `.prose-guidance-drawer-box`, `.prose-guidance-collapsed-bar`, and `.prose-guidance-collapsed-bar--pulse` to `@media (prefers-reduced-motion: reduce)` in `15b-responsive-phone-and-a11y.css`.

### 4. Outer `<form>` Submit Trap & Nested `<button>` Invalid HTML
- **Trap:**
  - `ComposerDrawers` renders inside `<form onSubmit={handleFormSubmit}>` (`ChatComposer.tsx:294`). If `ProseGuidanceDrawer` only prevents `Enter` default when adding a new row succeeds, pressing `Enter` when the `1,000`-char cap is reached bubbles into `<form>` and unexpectedly submits the turn.
  - Making the entire collapsed bar a `<button>` that wraps a `<button>` for `Clear` produces invalid nested `<button>` HTML (broken accessibility & React hydration warnings).
- **Mitigation:**
  - In `ProseGuidanceDrawer` row `<input>` `onKeyDown`, **unconditionally** call `e.preventDefault(); e.stopPropagation();` on `Enter` before checking budget / calling `onAddEntry()`.
  - Render `ProseGuidanceCollapsedBar` as `<div className="prose-guidance-collapsed-bar">` containing a primary expand `<button type="button" className="prose-guidance-collapsed-trigger" aria-expanded="false">` and a sibling clear `<button type="button" className="prose-guidance-collapsed-clear">`.

### 5. `Enter` / `Shift+Enter` / Coarse-Pointer / Mouse-Click `Send` Parity
- **Trap:** `shouldEnterSubmitComposer` submits on desktop `Enter` and inserts a newline on `Shift+Enter` or coarse-pointer `Enter`. Meanwhile, a user who types only `@narrator: Keep dialogue crisp.` and clicks the `Send` button (or presses `Enter` on desktop) hits the same `handleSend` path—handling narrator-only staging only in `onKeyDown` would fail when clicking `Send`.
- **Mitigation:**
  - In `ComposerInputArea.tsx` (`handleStoryKeyDown`), intercept newline insertion (`e.key === "Enter" && (e.shiftKey || isCoarsePointerDevice())`) via `extractInlineNarratorLineAtCursor(inputText, cursorPos)` *only* when the cursor line has non-empty `@narrator: <text>`.
  - Handle narrator-only staging inside `handleSend` (`useTurnSubmission.ts`) alongside `/choice`, `/gm`, and `/help` whenever `extracted.narratorLines.length > 0 && !cleanRaw && decomposedInput.whispers.length === 0 && totalStagedOptionsCount === 0 && activeSlash === null`: non-empty `extracted.proseGuidance` stages into `stagedEntries` and clears `inputText` (keeping the bar collapsed with pulse); empty `@narrator:   ` lines continue to show the existing validation error.
  - Combined IC text + `@narrator:` lines bypass both checks and submit normally via `mergeProseGuidanceForSend`.

### 6. Non-Sending Guardrails in Turn Submission (`mode === "custom"`, bare `/narrate`, `handleInvokeSearch` early returns)
- **Trap:** `handleInvokeNarrator("custom")` merely opens `activeTray = "custom_directive"` without sending a turn; bare `/narrate` opens `custom_directive`; `/gm`, `/help`, and `/choice` open UI modes; and `handleInvokeSearch` returns early if `isBusy || editingTurn || searchCooldownRemaining > 0` or forced dice is `1-20`-invalid. Clearing `stagedEntries` before those guards would silently destroy staged guidance without sending a turn.
- **Mitigation:**
  - In `handleInvokeNarrator`, resolve & clear `stagedEntriesRef.current` **strictly after** `if (mode === "custom") { setActiveTray("custom_directive"); return; }`. (All `PassTimeDrawer` presets, `Until Morning`, and custom `Wait` buttons route through `handleInvokeNarrator("advance", ...)`, so they automatically inherit this!)
  - In `handleInvokeSearch`, resolve & clear `stagedEntriesRef.current` **strictly after** the cooldown/busy/edit and `parsedDice` validation guards.
  - In `handleSendCustomDirective` and `handleQuickExit`, clear `stagedEntries` only after passing `!trimmed || isBusy` / `!isBusy`.
  - In `handleSend`, never clear `stagedEntries` before `/gm`, `/help`, `/choice`, bare `/narrate`, `validateSlashCommandInput`, `partyCommandState.error`, or `parsedDice` validation.

### 7. 1,000-Char Budget Math (`\n` Separators) & `stripMentionTriggerLine` Cursor Hygiene
- **Trap:**
  - Summing row lengths without `"\n"` separators causes combined `proseGuidance` to overshoot `PROSE_GUIDANCE_MAX_CHARS = 1000`.
  - Selecting `@narrator` from `CharacterMentionPicker` via `handleSelectNarratorMention` when the user typed `@nar` on a second line after IC text leaves a trailing `\n` or dangling whitespace if stripped carelessly.
- **Mitigation:**
  - Compute total length via `joinProseGuidanceEntries(entries).length` and per-row `maxLength` via `getMaxLengthForProseGuidanceRow(entries, row.id)` accounting for `"\n"` separators between non-empty entries.
  - Check duplicates & combined cap across **both** `stagedEntries` and any inline `@narrator:` text in `inputText`.
  - Implement pure `stripMentionTriggerLine(rawText, cursorPos)` to remove the active `@...` token on the cursor line and collapse empty line remnants cleanly without leaving trailing newlines.

### 8. Stale Refs, `Edit Last Turn` Stashing/Cancel & `Escape` Focus Return
- **Trap:**
  - Sequential bulk adds (`applyTopDiagnosticHints`), async `restoreDraftIfEmpty`, and `handleInvokeNarrator`/`handleQuickExit` can read stale state unless backed by a synchronous ref.
  - `handleStartEdit` (`useTurnEditAndActions.ts:84-89`) currently skips stashing `stashedDraftRef` if `inputText`, `activeSlash`, and `stagedChoices` are empty—ignoring staged prose guidance. Likewise, `handleCancelEdit`'s `else` branch must clear `stagedEntries`.
  - Opening `ProseGuidanceDrawer` via `@narrator` / **Narrator** menu inserts an empty editing row, whereas clicking `ProseGuidanceCollapsedBar` should expand without inserting a blank row; closing the tray via `Escape` (either inside a drawer `<input>` or at document level in `ChatStage.tsx`) should prune blank rows and return focus to `textareaRef`.
- **Mitigation:**
  - Maintain synchronous `stagedEntriesRef` inside `useProseGuidanceState` alongside `useCallback`-stabilized setters (`clearAll`, `hydrateFromGuidance`, `restoreEntries`, `pruneEmptyEntries`).
  - Split `openPanelForNewEntry` (used by `@narrator` picker & **Narrator** menu: appends/focuses new row if under cap) from `expandPanel` (used by `ProseGuidanceCollapsedBar`: expands existing rows cleanly).
  - Prune empty rows whenever `activeTray` transitions away from `"prose_guidance"`.
  - Include `nonEmptyProseGuidanceCount > 0` in `handleStartEdit`'s stashing guard and call `clearAll()` in `handleCancelEdit`'s `else` branch.
  - Handle `Escape` in `ProseGuidanceDrawer` AND in `ChatStage.tsx`'s `useEffect` (`else if (activeTray !== "none") { const prev = activeTray; setActiveTray("none"); if (prev === "prose_guidance") textareaRef.current?.focus(); }`).

### 9. Node-Only Vitest SSR & Mechanics Catalog Sync
- **Trap:** `proseDiagnostics.test.tsx` tests `applyTopNarratorHints` (`proseDiagnosticsHelpers.ts`) and `mentions.test.ts` tests `mentions.ts` helpers; `mechanics:check` and `test_gm_mechanics.py` enforce sync between `mechanicsCatalog.ts` and `backend/app/reference/game_mechanics_catalog.json` (`27` articles).
- **Mitigation:**
  - Keep `frontend/src/utils/mentions.ts` and `applyTopNarratorHints` in `proseDiagnosticsHelpers.ts` intact; add new pure tests in `proseGuidance.test.ts` and Node-only SSR tests (`renderToStaticMarkup`) in `proseGuidanceDrawer.test.tsx`.
  - Update `directing-whispers-mentions` and `directing-prose-diagnostics` inside `mechanicsCatalog.ts` (preserving exact count `27`) and run `npm --prefix frontend run mechanics:export`.
