---
feature: chapter-markdown-editor
target_version: 0.84.0
document_type: review
status: completed
last_updated: 2026-12-04
---

# Pre-Implementation Architectural Review — Chapter Markdown Reader & Editor

## Architectural Traps & Mitigations

### 1. Security & `remark-gfm` Parity in Imported `.zcc` Chapter Prose
- **Trap:** Allowing raw HTML passthrough, clickable arbitrary links (`javascript:`/`data:`), external `<img>` loads, interactive GFM task checkboxes, or uncontained wide Markdown tables inside `ChapterMarkdown` creates XSS, tracking-pixel, and horizontal-overflow risks when opening imported `.zcc` campaigns.
- **Mitigation:**
  - Mirror `GmMarkdown.tsx` (`frontend/src/components/chat/GmMarkdown.tsx`) in `ChapterMarkdown.tsx`: preprocess with linear-time `normalizeGmMarkdownInput`, pass `remarkPlugins={[remarkGfm, remarkBreaks]}`, **never** add `rehype-raw`, set `urlTransform={() => ""}`, render `<a>` as plain text children, render `<img>` as `[Image: alt]` spans, render `input[type="checkbox"]` as disabled `readOnly`, and wrap `<table>` in `.chapter-md-table-wrap` (`overflow-x: auto`).

### 2. Code-Size Budgets (`StoryModal.tsx` Hard 800-LOC Ceiling & `StoryChaptersTab.tsx`)
- **Trap:** `StoryModal.tsx` is 778 LOC and is **not** grandfathered in `scripts/code_budget_baseline.json`, leaving only **22 LOC** of headroom before `scripts/check_code_budgets.py --check` fails. `StoryChaptersTab.tsx` is 909 LOC (baseline 993). Adding toolbar logic, text transforms, stats, or verbose guard plumbing inline would blow past the budget.
- **Mitigation:**
  - Extract pure text transforms, word-count/reading-time math, and `localStorage` mode resolution into `frontend/src/utils/markdownEditor.ts`.
  - Extract the hardened renderer into `frontend/src/components/story/ChapterMarkdown.tsx` and the reusable editor into `frontend/src/components/shared/MarkdownEditor.tsx`.
  - Keep `StoryModal.tsx` changes to a minimal `chapterGuardRef` + `runIfChapterClean(action)` bridge (`<= 15 LOC` net delta, strictly keeping `StoryModal.tsx <= 800 LOC`) while shrinking `StoryChaptersTab.tsx` well below its baseline.

### 3. Selection Preservation, Toolbar Focus & Italic/Bold Boundary Collisions in `<textarea>`
- **Trap:**
  - Clicking a `<button>` in the editor toolbar steals focus and clears the visual selection in `<textarea>` before `onClick` reads `selectionStart`/`selectionEnd`, or jumps the scroll position to the cursor on long chapters.
  - Naive italic (`*`) wrapping/unwrapping collides with `**bold**` and `***bold italic***`.
  - Mutating `<textarea>` state from toolbar buttons without restoring selection jumps the caret to the end of a 2,000-word chapter.
- **Mitigation:**
  - Model every formatting operation in `frontend/src/utils/markdownEditor.ts` as a pure function `(value, selectionStart, selectionEnd) => { value, selectionStart, selectionEnd }`, explicitly checking adjacent `*` counts so `*` never splits or strips `**` / `***` markers.
  - Attach `onMouseDown={(e) => e.preventDefault()}` to every formatting toolbar button so `<textarea>` keeps focus and selection intact.
  - Restore focus, `setSelectionRange(next.selectionStart, next.selectionEnd)`, and `textarea.scrollTop` inside `requestAnimationFrame`, and ensure `Ctrl/Cmd+B`, `Ctrl/Cmd+I`, and `Ctrl/Cmd+S` call `e.preventDefault()`.

### 4. Heading Hierarchy Collision on `Export Story (.md)`
- **Trap:** `formatCampaignStoryMarkdown` (`frontend/src/components/story/chapterHelpers.ts`) emits `# <Campaign Name>` and `## Chapter N: <Title>`. Offering `#` / `##` heading buttons in the chapter editor lets authors break the exported novella outline.
- **Mitigation:**
  - Scope the editor's Scene Heading control strictly to `###` and `####` (cycling `plain` → `### ` → `#### ` → `plain`) and render `h3`/`h4` with balanced literary styling in `ChapterMarkdown`.

### 5. All Unsaved-Changes Bypass Paths Beyond `Escape`
- **Trap:** Guarding only `Cancel` and `Escape` misses five real codebase exit/mutation paths that silently drop or corrupt unsaved edits:
  1. **Browser Back button:** `useCampaignShellModals.ts:81-89` registers `useOverlayBackHandler({ id: "story-modal", priority: 0 })`, which unmounts `StoryModal` directly via `setStoryModalTab(null)`.
  2. **`AI episodic memory` link:** `onOpenEpisodicMemory` inside `.story-chapters-toolbar` calls `CampaignModalsHost.tsx:118-126`, unmounting `StoryModal` immediately.
  3. **`MechanicsHelpButton` (`?`) in `StoryModal` header:** `onOpenMechanicsHelp` calls `handleOpenMechanicsGuide` (`useCampaignShellModals.ts:128-139`), which closes `StoryModal` immediately.
  4. **Mid-edit chapter mutations/exports:** `Boundaries` (`Split`/`Merge`/`Reopen`), `New Chapter`, and `Export Story (.md)` stay clickable if left enabled while `isEditing` is true, mutating/deleting the edited chapter or resetting `isEditing` via `pendingChapterStream`.
  5. **`Save & Leave` failure or untrimmed `Save` baseline drift:** If `PATCH` fails during `Save & Leave`, proceeding with the pending exit loses edits; if in-place `Save` doesn't sync `editTitle`/`editSummary` to the trimmed server values, trailing spaces keep `isDirty` stuck `true`.
- **Mitigation:**
  - Route `StoryModal` `onClose` (`Escape`, backdrop click, header `X`), all 4 tab buttons, and `onOpenMechanicsHelp` through `runIfChapterClean(action)`.
  - Inside `StoryChaptersTab`, register `useOverlayBackHandler({ id: "story-chapter-editor", isOpen: isEditing, priority: 1, onClose: ... })` so Back triggers the dirty guard when dirty (or exits edit mode cleanly when clean) without closing `StoryModal`.
  - Auto-close `showBoundaryTools` on entering Edit mode, disable `Boundaries`, `New Chapter`, and `Export Story (.md)` with tooltips while `isEditing` is true, and route `onOpenEpisodicMemory` and `Regenerate` through `runIfChapterClean`.
  - On in-place `Save`, sync `editTitle`/`editSummary` to trimmed values and show `"Saved"`. On `Save & Leave` failure, stay in Edit mode, preserve draft text, surface `errorMsg`, and clear `pendingExitAction`.

### 6. Split-Mode Scroll Sync Jitter, Reactive Breakpoint Collapse & SSR Safety
- **Trap:** Syncing `Preview` scroll from `Write` scroll with unguarded ratios divides by zero on short chapters (`scrollHeight <= clientHeight`), reading `window.matchMedia` or `localStorage` unconditionally crashes SSR (`renderToStaticMarkup`), and a static initial width check ignores browser resize across `820px`.
- **Mitigation:**
  - Guard scroll sync (`const maxSrc = src.scrollHeight - src.clientHeight; if (maxSrc <= 0) return;`) and only bind when `effectiveMode === "split"`.
  - Reuse `MOBILE_MAX_WIDTH` (`820`) from `frontend/src/utils/campaignLayout.ts`, subscribe to `window.matchMedia("(max-width: 820px)")` inside `useEffect` (defaulting safely when `typeof window === "undefined"`), and wrap `localStorage` get/set in `try/catch`.

### 7. Streaming Performance During Chapter SSE Generation
- **Trap:** Chapter SSE streaming fires `token` deltas rapidly. Re-creating `remarkPlugins` arrays or `components` maps on every render forces `react-markdown` to tear down and rebuild its processor repeatedly.
- **Mitigation:**
  - Define `REMARK_PLUGINS` and `CHAPTER_MARKDOWN_COMPONENTS` at module scope and wrap `ChapterMarkdown` in `React.memo`, matching `GmMarkdown.tsx`.

### 8. CSS `pre-wrap` Conflict, `css:audit` Orphan Classes, Arch Docs & Node-Only Vitest Testability
- **Trap:**
  - `.story-chapter-prose-body` (`14b-campaign-chapters.css:390`) currently sets `white-space: pre-wrap`, which doubles vertical spacing around HTML blocks emitted by `react-markdown`.
  - `14b-campaign-chapters.css:380` defines `.story-chapter-prose-textarea` (and `.story-chapter-edit-form:374`); replacing the raw `<textarea>` without removing unused classes causes `npm --prefix frontend run css:audit` (`frontend/scripts/audit-css.mjs:318-325`) to fail with exit code 1 (`orphan CSS class(es)`).
  - `audit-css.mjs` fails on undefined `@keyframes`, unguarded undefined `var(--*)`, and orphan CSS classes, and warns on non-canonical `@media` queries; `rawColors` and `!important` must remain `0`.
  - Adding 3 new frontend modules without regenerating `docs/architecture/` fails `generate_arch_docs.py --check`.
  - Node-only Vitest (`renderToStaticMarkup`) cannot click the `Edit` button to inspect Edit mode or the inline unsaved-changes banner.
- **Mitigation:**
  - Remove `white-space: pre-wrap` from `.story-chapter-prose-body` and remove `.story-chapter-prose-textarea` / unused `.story-chapter-edit-form` rules from `14b-campaign-chapters.css`.
  - Use only `00-tokens.css` variables and canonical `@media (max-width: 820px)` / `(max-width: 620px)` queries.
  - Run `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check` after adding new modules.
  - Add optional test-friendly initial state props on `StoryChaptersTab` (`initialIsEditing?: boolean`, `initialShowUnsavedBanner?: boolean`, matching `StoryModal.tsx`'s `initialSelectedNodeId` / `initialExpandedMajorEventKey` pattern) so Node Vitest SSR tests deterministically verify Edit mode, `MarkdownEditor`, and the unsaved-changes banner.
