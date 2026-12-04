---
feature: chapter-markdown-editor
target_version: 0.84.0
document_type: plan
status: completed
last_updated: 2026-12-04
---

# Implementation Plan — Chapter Markdown Reader & Editor

## Step 1: Worktree & Feature Spec Package
- [x] Create isolated worktree `.worktrees/chapter-markdown-editor` on branch `feat/chapter-markdown-editor`
- [x] Author `FRD.md` (`docs/features/TBD-chapter-markdown-editor/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-chapter-markdown-editor/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-chapter-markdown-editor/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Pure Markdown Editor & Prose Stats Utilities
- [x] Create `frontend/src/utils/markdownEditor.ts` (may import only `./campaignLayout` and types — satisfies `no-utils-local-upward`):
  - `applyInlineMarkdownFormat(value, selectionStart, selectionEnd, marker, placeholder)` supporting `**`, `*`, `~~` wrap/unwrap, explicitly checking surrounding `**` / `***` boundaries so `*` never corrupts `**bold**` or `***bold italic***`
  - `toggleLineMarkdownPrefix(value, selectionStart, selectionEnd, kind)` supporting blockquote (`>`), bullet list (`- `), numbered list (`1. `..`N. `), and scene-heading cycle (`plain` → `### ` → `#### ` → `plain`)
  - `insertSceneBreak(value, selectionStart, selectionEnd)` inserting `* * *` with clean paragraph spacing
  - `computeProseStats(markdown)` returning `{ wordCount, readingMinutes }` (ignoring standalone `* * *` / `---` dividers and Markdown syntax tokens; `Math.max(1, Math.ceil(wordCount / 200))` when non-empty)
  - `loadStoredMarkdownEditorMode` / `saveStoredMarkdownEditorMode` (`localStorage` key `cybercantina.chapterEditorMode`, SSR-safe + `try/catch`) and `resolveEffectiveEditorMode(preferredMode, isNarrowViewport)` using `MOBILE_MAX_WIDTH` (`820`) from `./campaignLayout`

## Step 3: Hardened Book-Styled Chapter Renderer (`ChapterMarkdown`)
- [x] Create `frontend/src/components/story/ChapterMarkdown.tsx`:
  - `React.memo` component with module-scope `REMARK_PLUGINS = [remarkGfm, remarkBreaks]` and `CHAPTER_MARKDOWN_COMPONENTS` using `normalizeGmMarkdownInput`
  - Full security & `remark-gfm` parity with `GmMarkdown.tsx`: `urlTransform={() => ""}`, plain-text `a` renderer, `[Image: alt]` fallback for `img`, disabled read-only `input[type="checkbox"]`, overflow-safe `table` wrapper (`.chapter-md-table-wrap` / `.chapter-md-table`), and zero raw HTML passthrough
  - `variant?: "reader" | "preview"` class support (`chapter-markdown` / `chapter-markdown--reader` with `~68ch` centered reading measure)

## Step 4: Reusable Literary Markdown Editor (`MarkdownEditor`)
- [x] Create `frontend/src/components/shared/MarkdownEditor.tsx`:
  - Literary toolbar: Bold (`Ctrl/Cmd+B`), Italic (`Ctrl/Cmd+I`), Strikethrough, Scene Heading (`###`/`####`), Blockquote (`>`), Bullet List, Numbered List, Insert Scene Break (`* * *`)
  - `onMouseDown={(e) => e.preventDefault()}` on every toolbar button so `<textarea>` keeps focus & selection
  - View mode switcher (`Write` | `Preview` | `Split`), hiding `Split` reactively on `<= 820px` via SSR-safe `window.matchMedia` listener
  - Controlled `<textarea>` with `requestAnimationFrame` restoration of `selectionStart` / `selectionEnd` and `scrollTop` after toolbar/shortcut edits, plus `Ctrl/Cmd+S` save callback
  - Live `ChapterMarkdown` preview pane (`variant="preview"`) with proportional Write → Preview scroll sync (`maxSrc > 0` guard, active only in `Split` mode)
  - Editor status bar displaying live word count & reading time (`computeProseStats`) plus `"Saved"` / `"Unsaved changes"` feedback

## Step 5: `StoryChaptersTab.tsx` & `StoryModal.tsx` Integration
- [x] Update `frontend/src/components/story/StoryChaptersTab.tsx` (with `ChapterEditWorkspace.tsx` & `ChapterSubpanels.tsx` extracted to stay well under the 993 baseline):
  - Replace `renderFormattedProse` with `ChapterMarkdown` (`variant="reader"`) for both steady-state prose and live SSE `streamProse`
  - Show word count & reading time in the chapter reader header kicker when prose is non-empty
  - Auto-hide the 230px chapter sidebar during Edit mode (`story-chapters-layout--editing`) and auto-close `showBoundaryTools`; disable `Boundaries`, `New Chapter`, and `Export Story (.md)` with explanatory tooltips while `isEditing` is true
  - Move Chapter Title and One-Line Summary into a compact collapsible metadata strip above `MarkdownEditor` (collapsed by default when `selectedChapter.title.trim()` is non-empty, expanded by default when empty)
  - Compute `isDirty` against `selectedChapter`; disable `Save` & `Save & Close` when `!isDirty` or `busyAction`
  - Wire `Ctrl/Cmd+S` / `Save` for in-place saving (syncing `editTitle`/`editSummary` to trimmed values and showing `"Saved"` indicator) and `Save & Close` to save and exit Edit mode; if `Save & Leave` fails, stay in Edit mode, preserve draft, surface `errorMsg`, and clear pending exit action
  - Render an inline unsaved-changes confirmation banner (`Keep Editing`, `Discard Changes`, `Save & Leave`) handling `Cancel`, `Regenerate`, `onOpenEpisodicMemory`, browser Back (`useOverlayBackHandler` with `id: "story-chapter-editor"`, `isOpen: isEditing`, `priority: 1`), and `StoryModal` close/tab/help requests
  - Register a `window` `beforeunload` listener while `isEditing && isDirty`
  - Accept optional test-only initial state props (`initialIsEditing?: boolean`, `initialShowUnsavedBanner?: boolean`) matching `StoryModal.tsx` conventions
- [x] Update `frontend/src/components/story/StoryModal.tsx` (strictly keeping `<= 800 LOC`, `<= 15 LOC` net growth):
  - Wire a single `chapterGuardRef` + `runIfChapterClean(action)` bridge covering `onClose` (`Escape`, backdrop click, header `X`), all 4 tab buttons, and `onOpenMechanicsHelp` when `activeTab === "chapters"`

## Step 6: Styling & Responsive Polish
- [x] Update `frontend/src/styles/14b-campaign-chapters.css` using `00-tokens.css` variables (zero hardcoded hex, zero `!important`):
  - Remove `white-space: pre-wrap` from `.story-chapter-prose-body` (use `white-space: normal`)
  - Remove obsolete `.story-chapter-prose-textarea` (and any unused `.story-chapter-edit-form` rules) so `css:audit` finds 0 orphan classes
  - Add book-like `.chapter-markdown` typography (`~68ch` centered measure in reader, ornamental centered `<hr>` scene break divider, styled epigraph `<blockquote>`, `h3`/`h4` scene headings, `.chapter-md-table-wrap` / `.chapter-md-table`, read-only checkbox styles)
  - Add `.story-chapters-layout--editing`, `.story-chapters-reader--editing`, `.md-editor-*` toolbar/mode pills/split grid/textarea/preview/status bar, `.story-chapter-meta-collapse` strip, and `.story-chapter-unsaved-banner`
- [x] Update `frontend/src/styles/15-responsive.css` using only canonical `@media (max-width: 820px)` / `(max-width: 620px)` queries (stacking toolbar/footer cleanly, collapsing Split mode below `820px`)

## Step 7: In-App Game Mechanics Sync & Planned Wiki Updates
- [x] Update `timelines-chapters` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`
- [x] Planned sibling wiki updates (to apply in `../cybercantina-wiki` at merge time, keeping parallel worktrees conflict-free):
  - `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md` — document the Chapter Markdown reader typography/word-count stats and the literary Markdown editor (`Write` / `Preview` / `Split` modes, formatting toolbar & `Ctrl/Cmd+B`/`I`/`S` shortcuts, collapsible Title/Summary strip, and unsaved-changes guard)
  - `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md` — briefly mention the Markdown chapter reader/editor in the Story → Chapters bullet

## Step 8: Tests & Full Verification Suite
- [x] Add unit tests (`frontend/src/utils/__tests__/markdownEditor.test.ts`) for `applyInlineMarkdownFormat` (including `*` vs `**` vs `***` boundaries), `toggleLineMarkdownPrefix` (`###`/`####` cycle, `>`, `- `, `1. `), `insertSceneBreak`, `computeProseStats` (empty, dividers, formatting tokens, reading-minute rounding), and SSR-safe `localStorage` / `resolveEffectiveEditorMode` clamping
- [x] Add SSR / UI tests in `frontend/src/components/__tests__/campaignChapters.test.tsx` covering `ChapterMarkdown` (`**bold**`, `* * *` scene breaks, blockquotes, `###` headings, GFM table/checkbox, blocked links/images/raw HTML), `MarkdownEditor` (toolbar, mode switcher, stats), and `StoryChaptersTab` / `StoryModal` (reader word-count/reading-time, `initialIsEditing` layout with disabled `Boundaries`/`New Chapter`/`Export Story (.md)`, and `initialShowUnsavedBanner` inline guard), keeping all existing `campaignChapters.test.tsx` assertions green
- [x] Run required checks inside `.worktrees/chapter-markdown-editor` (regenerating architecture docs before `--check` because 3 new frontend modules are added):
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
  - `npm --prefix frontend run mechanics:check`
  - `npm --prefix frontend run arch:check`
  - `npm --prefix frontend run css:audit`
  - `npm --prefix frontend run build`
  - `npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `backend/.venv/bin/pytest backend/tests`
