---
feature: chapter-markdown-editor
target_version: 0.84.0
document_type: frd
status: completed
last_updated: 2026-12-04
---

# Feature Requirements Document — Chapter Markdown Reader & Editor

## 1. Overview & Motivation

CyberCantina's Campaign Chapters (`v0.55.0`) target 500–3,200+ words of literary novel prose per chapter, and the novelizer prompt (`DEFAULT_CHAPTER_NOVELIZER_SYSTEM`) plus chapter merge (`\n\n---\n\n`) explicitly produce Markdown (`**bold**`, `*italics*`, `* * *` scene breaks, `###` headings, `>` blockquotes). However, `StoryChaptersTab.tsx` currently has two UX and rendering gaps:

1. **Broken Chapter Markdown Rendering:** Both steady-state reading and live SSE chapter streaming render through `renderFormattedProse` (`frontend/src/components/chat/chatHelpers.tsx`), a single-regex splitter (`text.split(/(\*[^*]+\*)/g)`) that only understands single-asterisk italics. `**bold**` renders as `*<em>bold</em>*`, `* * *` scene breaks mangle into literal asterisks, and `---`, `###` headings, `>` blockquotes, and lists render as raw punctuation.
2. **Cramped Plain-Textarea Editing Without Safety Nets:** Editing a chapter uses a fixed `rows={14}` `<textarea>` stacked beneath Chapter Title and Summary fields inside a narrow pane beside the 230px chapter sidebar, with no formatting toolbar, no Markdown preview, no word count / reading time, and no unsaved-changes guard (clicking `Cancel`, pressing `Escape`, clicking the backdrop, pressing browser Back, or switching `StoryModal` tabs silently discards edits).

This feature upgrades the **Chapters reader and editor** (`StoryChaptersTab` + `StoryModal`) with a hardened, book-styled Markdown renderer (`ChapterMarkdown`) and a reusable, zero-dependency literary Markdown source editor (`MarkdownEditor`), while keeping `TurnCard`, `NotesDrawer`, World Lore, and backend APIs/schemas untouched.

### Hard Scope & Invariants
- **Zero new npm dependencies:** Reuse existing `react-markdown`, `remark-gfm`, `remark-breaks`, `lucide-react`, and `normalizeGmMarkdownInput`.
- **Zero backend changes:** `PATCH /api/campaigns/{campaign_id}/chapters/{chapter_id}` already persists `title`, `summary`, and `novel_prose` directly to SQLite (`campaign_chapters`) on save (`user_edited = 1`) independently of taking turns, surviving browser close and `.zcc` export/import.
- **Chapters-only scope:** `TurnCard.tsx`, `NotesDrawer.tsx`, and World Lore editors remain out of scope, though `MarkdownEditor` and `markdownEditor.ts` live in shared/utils layers for clean future reuse.

---

## 2. Hardened Book-Like Chapter Renderer (`ChapterMarkdown`)

Replace `renderFormattedProse` in `StoryChaptersTab.tsx` (for both persisted `selectedChapter.novel_prose` and live SSE `streamProse`) with a dedicated `ChapterMarkdown` component (`frontend/src/components/story/ChapterMarkdown.tsx`):

1. **Security & `remark-gfm` Parity (Matching `GmMarkdown.tsx`):**
   - Preprocess prose with linear-time `normalizeGmMarkdownInput` (`frontend/src/utils/gmMarkdown.ts`) so stray local-LLM inline tags (`<i>`, `<em>`, `<b>`, `<strong>`, `<br>`) normalize cleanly into Markdown while literal angle-bracket text (`<world>`, `Age < 30`) stays intact.
   - Render with `react-markdown` (`remarkPlugins={[remarkGfm, remarkBreaks]}`), **no raw HTML passthrough** (`rehype-raw` is never used), `urlTransform={() => ""}`, links (`<a>`) rendered as plain text, images (`<img>`) rendered as `[Image: alt]` text fallbacks, disabled read-only `input[type="checkbox"]` rendering for GFM task items, and an overflow-safe `table` wrapper (`.chapter-md-table-wrap` / `.chapter-md-table`)—protecting users opening imported `.zcc` campaigns from external tracking pixels, interactive checkboxes, wide-table overflow, or untrusted links.
   - Wrap in `React.memo` with module-level stable `REMARK_PLUGINS` and `CHAPTER_MARKDOWN_COMPONENTS` constants so streaming SSE token updates remain fast.
2. **Book-Like Typography & CSS Block Integrity:**
   - Remove `white-space: pre-wrap` from `.story-chapter-prose-body` (use `white-space: normal` while `remark-breaks` handles single-newline line breaks) so HTML block margins from `react-markdown` are never doubled by literal source newlines.
   - Centered comfortable reading measure (`~68ch`) inside `.story-chapters-reader` (and full-width inside Split preview pane), with relaxed line height and literary paragraph spacing.
   - Ornamental centered scene-break divider for `<hr>` (`* * *` / `---`), using theme CSS tokens rather than hardcoded colors.
   - Atmospheric indented `<blockquote>` styling for epigraphs, letters, and excerpts, plus clean `###` / `####` scene headings.

---

## 3. Reusable Literary Markdown Editor (`MarkdownEditor`) & Pure Helpers

Create pure helpers in `frontend/src/utils/markdownEditor.ts` and a reusable controlled component in `frontend/src/components/shared/MarkdownEditor.tsx`:

1. **Enhanced Native `<textarea>` Source Paradigm:**
   - Keeps raw Markdown source lossless (no WYSIWYG AST re-serialization surprises or accidental `user_edited = true` drift), preserves native browser undo/redo, inherits all user CSS themes automatically, and stays testable in Node-only Vitest.
2. **Literary-Focused Formatting Toolbar & Keyboard Shortcuts:**
   - **Bold** (`**text**`, `Ctrl/Cmd+B`) — wraps/unwraps selection, or inserts `****` / placeholder with caret inside.
   - **Italic** (`*text*`, `Ctrl/Cmd+I`) — wraps/unwraps selection while inspecting surrounding `**` / `***` boundaries so toggling italic inside or around `**bold**` never corrupts bold syntax, and `***bold italic***` unwraps cleanly.
   - **Strikethrough** (`~~text~~`)
   - **Scene Heading** — cycles line prefix `plain` → `### ` → `#### ` → `plain`. Strictly scoped to `###` / `####` so chapter content never collides with `# <Campaign>` and `## Chapter N: <Title>` generated by `formatCampaignStoryMarkdown` on `Export Story (.md)`.
   - **Blockquote / Epigraph** — toggles `> ` prefix on selected lines.
   - **Bullet List** — toggles `- ` prefix on selected lines.
   - **Numbered List** — toggles `1. `, `2. `, ... prefixes on selected lines.
   - **Insert Scene Break** — inserts `* * *` cleanly at the caret/selection with surrounding paragraph separation and without leaving stray extra blank lines.
   - **Toolbar Focus & Selection Ergonomics:** Toolbar buttons call `onMouseDown={(e) => e.preventDefault()}` so clicking formatting controls never steals `<textarea>` focus or clears visual selection; after toolbar/shortcut transforms, restore selection (`selectionStart` / `selectionEnd`) and preserve `scrollTop`.
3. **Workspace View Modes (`Write` / `Preview` / `Split`) & Scroll Sync:**
   - Segmented mode switcher: **`Write`** | **`Preview`** | **`Split`**.
   - **Default & Responsive Persistence:** Import `MOBILE_MAX_WIDTH` (`820`) from `frontend/src/utils/campaignLayout.ts` and track narrow viewports reactively via an SSR-safe `window.matchMedia("(max-width: 820px)")` check (`typeof window !== "undefined"`). Opens in **`Split`** on desktop (`> 820px`) and **`Write`** on narrow viewports (`<= 820px`), persisting the user's explicit mode selection in `localStorage` (`cybercantina.chapterEditorMode`) wrapped in `try/catch`. On narrow viewports (`<= 820px`), `Split` is hidden/disabled and automatically falls back to `Write` (or `Preview` if chosen) without overwriting the saved desktop preference.
   - **Proportional Scroll Sync:** In `Split` mode, scrolling the `Write` textarea proportionally syncs the `Preview` pane (`preview.scrollTop = ratio * (preview.scrollHeight - preview.clientHeight)`), guarded cleanly when either pane has no overflow (`maxScroll <= 0`).
4. **Live Word Count & Estimated Reading Time:**
   - Pure helper `computeProseStats(markdown)` returning `{ wordCount, readingMinutes }` (strips Markdown punctuation tokens/scene-break markers cleanly; `readingMinutes = wordCount > 0 ? Math.max(1, Math.ceil(wordCount / 200)) : 0`).
   - Displayed in **both**:
     - The **reader header kicker** (e.g., `1,420 words · 8 min read`) whenever a chapter has prose.
     - The **editor status bar** (updating live as the user types).

---

## 4. Chapter Edit Workspace, Save Semantics & Unsaved-Changes Protection

Update `StoryChaptersTab.tsx` and `StoryModal.tsx`:

1. **Focused Full-Width Editing Layout:**
   - Entering Edit mode **auto-hides the 230px chapter sidebar** (`.story-chapters-layout--editing`) and auto-closes `showBoundaryTools` so desktop `Split` view gets the full `~1060px` `StoryModal` width.
   - **Chapter Title** and **One-Line Card Summary** move into a compact **collapsible metadata strip** above `MarkdownEditor`: **collapsed by default** when `selectedChapter.title.trim()` is non-empty (showing title/summary preview + expand/collapse toggle), and **expanded by default** when `selectedChapter.title.trim()` is empty (e.g., a brand-new `Create Manual / Fold Only` draft), letting the Markdown editor flex-fill the modal height cleanly.
   - While `isEditing` is true, disable **`Boundaries`**, **`New Chapter`**, and **`Export Story (.md)`** with explanatory tooltips (`Finish or cancel chapter editing first`) so chapter spans cannot be mutated, overwritten by a new stream, or exported stale mid-edit.
2. **Save Semantics & No-Op Prevention:**
   - Track `isDirty` against the persisted chapter baseline (`editTitle.trim() !== selectedChapter.title.trim() || editSummary.trim() !== selectedChapter.summary.trim() || editProse !== selectedChapter.novel_prose`).
   - Disable **Save** and **Save & Close** when `!isDirty` or `busyAction` is true so opening Edit mode without changes never fires `PATCH` or flips `user_edited = true`.
   - **`Ctrl/Cmd+S`** (and a compact **`Save`** button) saves in-place without closing Edit mode, syncs `editTitle` and `editSummary` to the trimmed values persisted by the server so `isDirty` immediately returns to `false`, and displays a `"Saved"` indicator in the editor status bar until the next edit.
   - **`Save & Close`** saves via `PATCH /api/campaigns/{campaign_id}/chapters/{chapter_id}` and exits back to Read mode.
   - If **`Save & Leave`** fails during an exit confirmation, stay in Edit mode, preserve the draft text, surface `errorMsg`, and cancel the pending exit action without losing edits.
   - Because `PATCH` commits directly to SQLite (`campaign_chapters`), saved edits persist across browser closes/reloads without requiring a new turn.
3. **Comprehensive Unsaved-Changes Guards (No `window.confirm()`):**
   - When `isEditing && isDirty`, attempting any exit triggers an **inline confirmation banner** inside the editor workspace offering **`Keep Editing`**, **`Discard Changes`**, and **`Save & Leave`**:
     - Clicking **`Cancel Edit`** / **`Cancel`**
     - Pressing **`Escape`** (intercepted via `StoryModal` `onClose` guard)
     - Clicking the **`StoryModal` backdrop** or header **`X`** close button
     - Switching **`StoryModal` tabs** (`Chapters` / `Major Events` / `Timelines` / `Bookmarks`)
     - Pressing **browser Back** while editing — `StoryChaptersTab` registers a higher-priority `useOverlayBackHandler({ id: "story-chapter-editor", isOpen: isEditing, priority: 1, ... })` so Back intercepts edit mode before `useCampaignShellModals`'s `priority: 0` `"story-modal"` handler can close `StoryModal`
     - Clicking **`AI episodic memory`** (`onOpenEpisodicMemory` in `.story-chapters-toolbar`, which closes `StoryModal` to open Context Health)
     - Clicking **`MechanicsHelpButton` `?`** (`onOpenMechanicsHelp` in `StoryModal` header, which closes `StoryModal` to open Codex)
     - Clicking **`Regenerate`** while editing
   - Confirming **`Discard Changes`** or **`Save & Leave`** (once `PATCH` succeeds) executes the pending action.
   - Register a `window` `beforeunload` listener whenever `isEditing && isDirty` so attempting to close or reload the browser tab before saving triggers the native browser prompt.

---

## 5. In-App Game Mechanics & Wiki Sync

1. Update `timelines-chapters` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` to document the Markdown chapter reader (`ChapterMarkdown`) and literary editor (`Write` / `Preview` / `Split`, formatting toolbar/shortcuts, live word count & reading time, unsaved-changes guard), and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.
2. Record planned sibling wiki updates (`../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md` and `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`) in `PLAN.md` to be applied at merge time.
