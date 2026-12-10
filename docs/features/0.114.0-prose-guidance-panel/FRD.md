---
feature: prose-guidance-panel
target_version: 0.114.0
document_type: frd
status: completed
last_updated: 2026-12-10
---

# Feature Requirements Document (FRD)
## Ephemeral Prose Guidance Slide-Up Panel

**Status:** Completed (`0.114.0`)  
**Scope:**
- **Backend:** *None* — existing `@narrator:` extraction and Phase 4 `<prose_guidance>` plumbing (`backend/app/engine/mentions.py`, `backend/app/engine/context/zone4_ephemeral.py`, `backend/app/routers/campaign_routes/turn_exec/context_setup.py`) remain intact for direct API callers and pasted raw text. (`backend/app/reference/game_mechanics_catalog.json` is regenerated via `npm --prefix frontend run mechanics:export` to reflect updated in-app mechanics copy.)
- **Frontend:**
  - `frontend/src/types/turn.ts`, `frontend/src/types/index.ts`
  - `frontend/src/utils/proseGuidance.ts` *(keep `frontend/src/utils/mentions.ts` unmodified for existing helper & test compatibility)*
  - `frontend/src/components/chat/hooks/useProseGuidanceState.ts`
  - `frontend/src/components/chat/ProseGuidanceDrawer.tsx` (`ProseGuidanceDrawer` + `ProseGuidanceCollapsedBar`)
  - `frontend/src/components/chat/composer/{composerHelpers.ts,ComposerDrawers.tsx,ComposerInputArea.tsx,ComposerFooterControls.tsx}` *(define optional `proseGuidance?: ChatComposerProseGuidanceProps` matching `gmMode?: ChatComposerGmProps` so existing `<ChatComposer>` test call sites remain valid without boilerplate)*
  - `frontend/src/components/chat/ChatComposer.tsx`, `frontend/src/components/ChatStage.tsx`
  - `frontend/src/components/chat/hooks/{useComposerSlashAndMentions,useTurnSubmission,useTurnEditAndActions,useChatStageEffects}.ts`
  - `frontend/src/components/chat/stage/chatStageHelpers.ts`
  - `frontend/src/components/chat/ContextHealthProseTab.tsx` *(`ContextHealthModal.tsx` requires **zero edits** — `ChatStage.tsx` passes combined `composerInputText`)*
  - `frontend/src/components/world/mechanics/mechanicsCatalog.ts`
  - `frontend/src/styles/{05d-mentions-and-slash,15b-responsive-phone-and-a11y}.css`

---

## 1. Problem Statement

Ephemeral `@narrator:` prose guidance (`v0.72.0`) and one-click corrective hints from **Context Health → Prose Variety** (`0.99.0`) currently live inside the main action composer `textarea` as raw `@narrator: ...` lines accompanied by a non-editable `@narrator` chip in `.composer-mention-chips-strip`:
1. **Composer Clutter:** Applying 2–5 diagnostic hints from **Prose Variety** (or writing multi-line style cues) fills the capped `220px` composer `textarea` with out-of-character `@narrator:` lines, pushing aside the player's actual in-character roleplay text.
2. **Coarse Editing & Invisible Budget:** Removing guidance via the `@narrator` chip wipes *all* guidance at once, and the `1,000`-character `PROSE_GUIDANCE_MAX_CHARS` limit is invisible until an overflow error appears in Context Health.
3. **Fragile String Juggling:** Because `@narrator:` lines share `inputText` with IC prose, `/commands`, and `@Character:` whispers, `ChatStage` and `useComposerSlashAndMentions` must strip and re-splice `@narrator:` lines around Magic Wand enrichment and slash validation.

Moving `@narrator` prose guidance into first-class staged state surfaced via a conditional **collapsed slide-up bar** and an expandable **Prose Guidance slide-up panel** (sharing the `activeTray` slot with `DirectorChoicesDrawer`) keeps the prompt focused on roleplay while making guidance inspectable, individually editable, and budget-transparent.

---

## 2. Goals & Non-Goals

### Goals
1. **Uncluttered Main Prompt:** Stage prose guidance entries outside `inputText` in dedicated `ProseGuidanceEntry[]` state, removing the old `@narrator` chip from `.composer-mention-chips-strip` (which remains strictly for `@Character:` whispers) and removing now-unused `onRemoveNarratorGuidance` / `handleRemoveNarratorGuidance`.
2. **Conditional Collapsed Bar:** Display a slim bar directly above `.composer-card` **only when `nonEmptyCount > 0` and the panel is collapsed**, showing entry count, single-entry preview (when `count === 1`), shared `X / 1000` char budget, quick Clear (`×`), and click-to-expand behavior.
3. **Directly Editable Slide-Up Drawer (`ProseGuidanceDrawer`):** Expand inside the shared `activeTray` slot (`"prose_guidance"`) with numbered inline text inputs, `Enter` to add the next entry, per-row delete, `+ Add guidance`, `Clear All`, live `X / 1000` budget enforcement, and a clear ephemerality note.
4. **Hybrid Frictionless Entry:**
   - One-click hints from **Context Health → Prose Variety** go directly into the staged list (keeping the panel collapsed).
   - Selecting `@narrator` from the `@` mention picker or **`Prose Guidance (Next Turn)…`** from the **Narrator** footer popover opens the expanded panel and focuses a new editable entry input.
   - Manually typing `@narrator: <text>` in the main prompt stages cleanly on newline (`Shift+Enter`, or coarse-pointer newline) or on narrator-only `Send` / `Enter` (mirroring `/choice`), without ever blocking `Enter`-to-send when IC action/whisper text is present.
5. **Consistent Turn Lifecycle:** Apply and clear staged guidance on every turn-sending action (normal Send, slash commands, Narrator popover actions, Search button, Quick Exits), hydrate `Edit Last Turn` into the collapsed bar, and preserve staged guidance across Edit Cancel and aborted/pre-save-failed turn recovery.

### Non-Goals
- Changing backend `PreTurnAnalysis.prose_guidance`, database schemas, or Zone 4 prompt injection semantics.
- Persisting prose guidance across multiple turns (it remains strictly single-turn ephemeral).
- Making the collapsed bar visible when `0` entries are staged (must add zero permanent vertical height when unused).
- Adding a `/guide` slash command (entry is via `@narrator`, **Narrator → Prose Guidance (Next Turn)…**, **Context Health → Prose Variety**, or manual `@narrator:` lines).

---

## 3. Data Model & Pure Utility Contract

### 3.1 Frontend Types (`frontend/src/types/turn.ts`)
- Extend `ComposerTrayId`:
  ```ts
  export type ComposerTrayId =
    | "none"
    | "pass_time"
    | "custom_directive"
    | "choices"
    | "prose_guidance"
    | "slash_help";
  ```
- Add `ProseGuidanceEntry`:
  ```ts
  export interface ProseGuidanceEntry {
    id: string;
    text: string;
  }
  ```
- Re-export `ProseGuidanceEntry` from `frontend/src/types/index.ts`.
- Define optional `ChatComposerProseGuidanceProps` in `frontend/src/components/chat/composer/composerHelpers.ts` (mirroring `ChatComposerGmProps`) and expose `proseGuidance?: ChatComposerProseGuidanceProps` on `ChatComposerProps` and `ComposerDrawersProps`.

### 3.2 Pure Helpers (`frontend/src/utils/proseGuidance.ts`)
All entry manipulation, `\n`-aware budget math, deduplication, mention-trigger cleanup, and inline extraction live in pure functions (importing only from `../types` and `./mentions`):
- `createProseGuidanceEntry(text?: string): ProseGuidanceEntry`
- `cloneProseGuidanceEntries(entries: readonly ProseGuidanceEntry[]): ProseGuidanceEntry[]`
- `pruneEmptyProseGuidanceEntries(entries: readonly ProseGuidanceEntry[]): ProseGuidanceEntry[]`
- `proseGuidanceEntriesFromText(guidance: string | null | undefined): ProseGuidanceEntry[]` — splits non-empty lines when hydrating `turn.pre_turn?.prose_guidance` or staged lines.
- `joinProseGuidanceEntries(entries: readonly ProseGuidanceEntry[]): string` — trims each non-empty entry, joins with `"\n"`, and returns the effective `prose_guidance` string (capped at `PROSE_GUIDANCE_MAX_CHARS = 1000`).
- `getProseGuidanceTotalChars(entries: readonly ProseGuidanceEntry[]): number` — exact length of `joinProseGuidanceEntries(entries)` (including `"\n"` separators between non-empty entries).
- `getMaxLengthForProseGuidanceRow(entries: readonly ProseGuidanceEntry[], targetId: string): number` — computes exact remaining `PROSE_GUIDANCE_MAX_CHARS` allowance for a row given all other non-empty rows and `"\n"` separators, preventing off-by-one overflow.
- `hasStagedProseGuidanceHint(entries: readonly ProseGuidanceEntry[], hintText: string, inlineInputText?: string): boolean` — case-insensitive normalized duplicate check across both staged entries and any inline `@narrator:` lines still inside `inputText`.
- `appendStagedProseGuidanceHint(entries: readonly ProseGuidanceEntry[], hintText: string, inlineInputText?: string): { nextEntries: ProseGuidanceEntry[]; status: AppendNarratorHintStatus }` — appends a normalized hint if non-duplicate and combined staged + inline budget fits within `PROSE_GUIDANCE_MAX_CHARS`.
- `applyTopStagedProseGuidanceHints(entries: readonly ProseGuidanceEntry[], hints: readonly string[], inlineInputText?: string, maxBatch?: number)` — sequential partial-fit batch application returning `{ nextEntries, addedCount, duplicateCount, limitReached }`.
- `stripMentionTriggerLine(rawText: string, cursorPos: number): { nextText: string; nextCursorPos: number }` — strips the active `@...` trigger token on the cursor line when selecting `@narrator` from `CharacterMentionPicker`, collapsing an empty mention line cleanly without leaving dangling blank lines.
- `extractInlineNarratorLineAtCursor(rawText: string, cursorPos: number): { extracted: string | null; nextText: string; nextCursorPos: number; wasNarratorLine: boolean }` — extracts a single `@narrator: <text>` line **only** when the guidance body is non-empty (`trimmed.length > 0`); empty `@narrator:   ` lines are left untouched on newline (`extracted: null`).
- `mergeProseGuidanceForSend(entries: readonly ProseGuidanceEntry[], inlineGuidance: string | null | undefined): string | null` — combines non-empty staged entries first and any remaining inline `@narrator:` lines second, deduplicating case-insensitively via `normalizeNarratorHintText` while preserving order, joining with `"\n"`, and capping at `PROSE_GUIDANCE_MAX_CHARS = 1000`.

---

## 4. UX & Interaction Flows

### 4.1 Hybrid Entry & Staging
1. **Context Health (`Prose Variety` tab):**
   - `+ @narrator:` and **Add Top Hints to @narrator:** insert directly into `stagedEntries` via `useProseGuidanceState` (using `stagedEntriesRef` so sequential bulk adds stay consistent) without mutating `inputText`.
   - The panel remains **collapsed** (`activeTray` unchanged); `ProseGuidanceCollapsedBar` appears (or increments) above `.composer-card`.
   - `ChatStage.tsx` passes combined `composerInputText` (`inputText` + `formatNarratorGuidanceLines(proseGuidance.joinedGuidance)`) to `ContextHealthModal`, keeping `ContextHealthModal.tsx` untouched (`1003 / 1003` LOC) while `✓ Added` badges check both `stagedEntries` and any inline `@narrator:` text in `inputText`.
2. **`@narrator` in `@` Mention Picker:**
   - Selecting `@narrator` strips the active `@...` token on the cursor line via `stripMentionTriggerLine`, closes the mention picker, calls `openPanelForNewEntry()` (`activeTray = "prose_guidance"`), appends & focuses a new empty editable row if `totalChars < PROSE_GUIDANCE_MAX_CHARS` (or focuses the last existing row and surfaces the `1000`-char cap notice if already at cap).
3. **Narrator Footer Popover (`ComposerFooterControls.tsx`):**
   - Adds a visually separated menu item below a subtle divider at the bottom of the Narrator menu:
     - **Prose Guidance (Next Turn)…** (`Sparkles` icon, subtitle `Steer style or pacing for next turn only`)
   - Clicking it closes `activePopover` and calls `openPanelForNewEntry()` (`activeTray = "prose_guidance"`), appending/focusing a new row when under cap.
4. **Manual `@narrator: <text>` Typing in Main Prompt:**
   - **Newline commit (`Shift+Enter` on desktop, or `Enter` on coarse pointer inserting a newline):** Inspect the line under `selectionStart` via `extractInlineNarratorLineAtCursor(inputText, cursorPos)`. If it is a non-empty `@narrator: <text>` line, prevent default newline insertion, stage `<text>` into `stagedEntries` (if `limit_reached`, keep the line in `inputText` and show an inline cap notice; if `added` or `duplicate`, strip the line, update `inputText` + cursor position, keep the panel **collapsed**, and increment `pulseNonce` so `ProseGuidanceCollapsedBar` pulses briefly). Empty `@narrator:   ` lines are left untouched.
   - **Narrator-only commit via `handleSend` (desktop `Enter` + Send button parity):** When `handleSend` runs (via desktop `Enter` or clicking/tapping `Send`) and `inputText` contains *only* `@narrator:` lines (no `cleanRaw`, no `whispers`, `totalStagedOptionsCount === 0`, `activeSlash === null`):
     - If non-empty `@narrator:` lines exist, stage them into `stagedEntries` via `stageInlineLines`, clear `inputText` on success (or preserve `inputText` and surface the inline cap notice if `limit_reached`), keep the panel **collapsed** with the bar pulse, and do **not** submit or show an error (mirroring `/choice`).
     - If only empty/whitespace `@narrator:` lines exist (`extracted.proseGuidance === null`), preserve the existing validation error (`"Add an action or dialogue alongside @narrator:, or use /narrate for a Narrator-only turn."`).
   - **Combined `Enter` / `Send`:** If IC action text, `@Character:` whispers, `activeSlash`, or `stagedChoices` are present alongside an inline `@narrator:` line, `handleSend` submits immediately without blocking, merging `stagedEntries` + inline `@narrator:` lines cleanly via `mergeProseGuidanceForSend`.

### 4.2 Collapsed Slide-Up Bar (`ProseGuidanceCollapsedBar`)
- Rendered inside `ComposerDrawers` immediately above `.composer-card` when `!isGmActive && nonEmptyCount > 0 && activeTray !== "prose_guidance"`.
- Valid non-nested HTML structure:
  - Outer `<div className={...prose-guidance-collapsed-bar...}>`
  - Primary sibling expand `<button type="button" className="prose-guidance-collapsed-trigger" aria-expanded="false" onClick={onExpand}>`:
    - `Sparkles` icon + **`Prose Guidance`** + count badge **`(N)`**
    - Truncated single-line preview when `N === 1`
    - **`X/1000`** budget readout + **`ChevronUp`** (`Expand`)
  - Sibling **`Clear`** `<button type="button" className="prose-guidance-collapsed-clear" onClick={onClearAll} aria-label="Clear prose guidance">` (`X` icon).
- Clicking the trigger expands `activeTray = "prose_guidance"` via `expandPanel()` **without** appending a spurious blank row.
- Brief highlight pulse plays (`prose-guidance-collapsed-bar--pulse`) whenever `pulseNonce` increments from an inline `@narrator:` extraction.

### 4.3 Expanded Slide-Up Panel (`ProseGuidanceDrawer`)
- Rendered inside `ComposerDrawers` when `!isGmActive && activeTray === "prose_guidance"` (mutually exclusive with `choices`, `pass_time`, `custom_directive`, `slash_help`; closes on `Escape`, prunes blank rows, and returns focus to `textareaRef`).
- Header:
  - `Sparkles` icon + **`Prose Guidance (Next Turn Only)`** + `<MechanicsHelpButton topicId="directing-prose-diagnostics" />`
  - Right cluster: live **`X / 1000`** budget indicator, **`Clear All`** (when `entries.length > 0`), and Collapse (`ChevronDown` / `X`) button.
- Body:
  - Numbered editable rows (`1.`, `<input type="text">` with dynamic `maxLength` per `getMaxLengthForProseGuidanceRow`, per-row `Trash2` remove button).
  - Row `<input>` `onKeyDown`:
    - On `Enter`: **unconditionally** call `e.preventDefault(); e.stopPropagation();` (even when `totalChars >= PROSE_GUIDANCE_MAX_CHARS`, so `Enter` never submits the outer `<form>`), and add & focus a new row when budget permits.
    - On `Escape`: `e.preventDefault(); e.stopPropagation();` close the drawer, prune blank rows, and focus `textareaRef`.
  - Footer row: **`+ Add guidance`** button (disabled when `totalChars >= PROSE_GUIDANCE_MAX_CHARS`) + inline cap notice (when `guidanceNotice` is active) + subtle ephemerality caption: *"Applies to next turn only — not kept in future LLM context."*
- **Blank Row Pruning:** Empty/whitespace-only rows are kept while actively editing inside the open drawer, and automatically pruned whenever `activeTray` leaves `"prose_guidance"` or before sending.

### 4.4 Turn Lifecycle, Edit Mode & Edge Cases
- **Universal Next-Turn Consumption & Non-Sending Guardrails:**
  - `handleSend`: merges `stagedEntriesRef.current` + inline `extracted.proseGuidance`, forwards `proseGuidance`, and clears `stagedEntries` only when submitting (never on narrator-only staging, validation errors, `/gm`, `/help`, `/choice`, or bare `/narrate` opening `custom_directive`).
  - `handleInvokeNarrator`: strictly **after** `if (mode === "custom") { setActiveTray("custom_directive"); return; }`, merges `stagedEntriesRef.current` with any passed `proseGuidance`, forwards it, and clears `stagedEntries` (covering `Look Around`, `Pass Time` presets/custom wait in `PassTimeDrawer`, `Complication`, `/look`, `/wait`, `/event`).
  - `handleInvokeSearch`: strictly **after** early-return guards (`isBusy || Boolean(editingTurn) || searchCooldownRemaining > 0` and invalid forced dice), merges `stagedEntriesRef.current` with passed `proseGuidance` and clears `stagedEntries`.
  - `handleQuickExit`: strictly **after** `!isBusy`, merges `stagedEntriesRef.current` (plus any inline guidance if not cleared) and clears `stagedEntries`.
  - `handleSendCustomDirective`: strictly **after** `!trimmed || isBusy`, merges `stagedEntriesRef.current` and clears `stagedEntries`.
- **Send Button Guard:** `isComposerSendDisabled` remains disabled if *only* `stagedEntries` are populated (`!inputText.trim() && !activeSlash && totalStagedOptionsCount === 0`), matching the backend requirement that `@narrator:` guidance cannot execute alone without action/choice/command.
- **GM Talk Mode:** `ComposerDrawers` returns `null` when `isGmActive`, hiding both the collapsed bar and drawer during GM Talk while preserving `stagedEntries` intact until returning to Story mode.
- **Edit Last Turn (`useTurnEditAndActions.ts`):**
  - `handleStartEdit` includes `nonEmptyProseGuidanceCount > 0` in the stashing guard (`stashedDraftRef.current`).
  - Hydrates `turn.pre_turn?.prose_guidance` lines into `stagedEntries` via `proseGuidanceEntriesFromText` **collapsed** (showing `ProseGuidanceCollapsedBar` even if `DirectorChoicesDrawer` auto-opens), keeping `inputText = turn.user_message`.
  - `handleCancelEdit` restores `stagedProseGuidance` from `stashedDraftRef.current`, or calls `clearStagedProseGuidance()` in its `else` branch.
- **Abort Recovery & Navigation Resets:** `draftSnapshot` / `restoreDraftIfEmpty` in `useTurnSubmission.ts` snapshot and restore `stagedProseGuidance` (checking `stagedProseGuidanceRef.current.length === 0`); switching campaigns or changing active branch leaf turn (`useChatStageEffects.ts`) clears `stagedEntries`.
- **Mention Chip Strip & CSS Audit Hygiene:** Remove the `@narrator` chip block from `ComposerInputArea.tsx` (`.composer-mention-chips-strip` renders strictly for `hasWhispers`), delete orphaned `.composer-mention-chip--narrator` rules from `05d-mentions-and-slash.css`, define the pulse `@keyframes`, and add `.prose-guidance-drawer-box`, `.prose-guidance-collapsed-bar`, and `.prose-guidance-collapsed-bar--pulse` to `@media (prefers-reduced-motion: reduce)` in `15b-responsive-phone-and-a11y.css`.

---

## 5. Acceptance Criteria

1. Adding hints from **Context Health → Prose Variety** (`+ @narrator:` or `Add Top Hints`) populates staged Prose Guidance without modifying `inputText` and keeps the panel collapsed with the count bar visible above the composer.
2. Clicking the collapsed bar expands `ProseGuidanceDrawer` without inserting spurious blank rows, allowing inline editing of entries, adding new rows (`+ Add guidance` or `Enter` without ever submitting the outer form), deleting individual rows, and clearing all entries while enforcing the `1,000`-character combined limit (including `\n` separators).
3. Selecting `@narrator` in the `@` picker (stripping the `@...` trigger cleanly) or **Narrator → Prose Guidance (Next Turn)…** opens the expanded panel and focuses a new entry input; pressing `Escape` collapses the panel, prunes blank rows, and returns focus to the main textarea.
4. Typing `@narrator: <text>` in the main prompt stages non-empty lines into the collapsed panel on `Shift+Enter` (or on `Enter` / `Send` when only `@narrator:` lines exist), while `Enter` with IC text + `@narrator:` submits immediately without blocking.
5. Every actual turn-sending action (Send, slash commands, Narrator actions, Search, Quick Exits) forwards merged `proseGuidance` and clears staged entries afterward, while non-sending actions (`/gm`, `/help`, `/choice`, bare `/narrate`, opening `Custom Directive`, guarded early returns) preserve staged entries.
6. Clicking **Edit Last Turn** on a turn with saved `prose_guidance` hydrates entries into the collapsed bar rather than raw `@narrator:` lines in `inputText`, and cancelling Edit restores or clears staged guidance properly.
7. All existing and new backend + frontend checks pass (`ruff`, `pyright --pythonpath .venv/bin/python`, `tach`, `pytest`, `eslint`, clean-room `tsc --typeRoots ./node_modules/@types --noEmit`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`, `check_code_budgets.py --check`, `generate_arch_docs.py --check`).
