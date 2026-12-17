---
feature: ux-polish-header-chapters-passages
target_version: 0.139.0
document_type: plan
status: completed
last_updated: 2026-12-17
---

# Implementation Plan
## Mobile & Campaign UX Polish: Travel Passages, Unified Header & Chapters Modal

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/ux-polish-header-chapters-passages` (`feat/ux-polish-header-chapters-passages`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Travel & Passage Settings Styling, Paired Chips & Directional Overrides
*(Respect `ScheduleEditor.tsx <= 800` LOC and `13f-clock-routines.css <= 900` LOC; keep TypeScript green within this stage.)*

- [x] Add pure directional override & pair-grouping helpers in `frontend/src/utils/scheduleHelpers.ts` (and `frontend/src/components/party/travelPassageHelpers.ts` if needed):
  - All override matchers must treat `ov.bidirectional !== false` as bidirectional.
  - `groupPassageOverridePairs(edges)` — deduplicates identical directed `(from_location_id, to_location_id)` edges within a section first, then groups reciprocal `(A → B)` + `(B → A)` edges into paired entries while preserving genuinely one-way eligible edges as standalone entries.
  - `getPassagePairSelectionState(list, forwardEdge, reverseEdge)` — returns `"none" | "both" | "forward_only" | "reverse_only"`.
  - `togglePassagePairOverride(list, forwardEdge, reverseEdge)` — promotes `"none" | "forward_only" | "reverse_only"` to a single normalized `{ bidirectional: true }` entry; clears `"both"`.
  - `togglePassageDirectionOverride(list, fromId, toId, oppositeExists)` — splits bidirectional overrides when one side is unchecked into `{ from_location_id: oppositeFrom, to_location_id: oppositeTo, bidirectional: false }`, and merges complementary `bidirectional: false` entries back into a single `bidirectional: true` entry.
- [x] Refactor `frontend/src/components/party/TravelSettingsPanel.tsx`:
  - Replace `onToggleSecretLink` / `onToggleBlockedLink` props with `onChangeKnownSecretLinks: (next: MovementLinkOverride[]) => void` and `onChangeBypassBlockedLinks: (next: MovementLinkOverride[]) => void`.
  - Render paired passages as split chips `[ ☑ A ↔ B | ▾ ]` with **sibling** `<label>` checkbox and `<button type="button">` expand chevron (never nested interactive elements).
  - Sync `indeterminate` + `aria-checked="mixed"` + dynamic directional arrow (`A → B` or `B → A`) when partially selected.
  - Render `.ui-popover` direction picker (`A → B`, `B → A`) with `.has-active-popover` elevation, edge-aware alignment, outside-click/Escape dismissal, and `isLocked` disabling.
  - Render non-paired one-way edges as plain single-direction chips without `▾`.
  - Replace inline styles on the pace `<input>` with a CSS class.
- [x] Update callers `frontend/src/components/party/ScheduleEditor.tsx` (passing `setKnownSecretLinks` / `setBypassBlockedLinks` directly and removing the unused `toggleMovementLinkOverride` import so `ScheduleEditor.tsx <= 798` LOC) and `frontend/src/components/character/CharacterDefaultRoutineSection.tsx`, plus update `TravelSettingsPanel` props in `frontend/src/components/__tests__/scheduleRefinementUi.test.tsx` in this same stage so `tsc` stays green.
- [x] Extract `.schedule-settings-*` / `.schedule-override-*` from `13f-clock-routines.css` (retaining `.routine-days-select` and `height: 30px`) and `.schedule-override-chip--key` from `06b-map-links-stance-and-schedule.css` into `frontend/src/styles/13g-travel-passage-settings.css` (with explicit `position: absolute; top: calc(100% + 4px);` on `.schedule-override-popover`, right-edge alignment modifier, and semantic tokens), register `13g-travel-passage-settings.css` in `frontend/src/styles.css` (`@layer features` right after `13f-clock-routines.css`), and update `expectedOrder` in `frontend/src/components/__tests__/modalsCodexAndStylesDecomposition.test.tsx`.

---

## Stage 2: Unified Campaign Screen Header & Mobile 3-Line Layout
*(Keep `04d-prose-diagnostics.css <= 900` LOC, preserve existing `.stage-context-subline` / `.stage-header-badges` / `.stage-clock-date` / `.stage-turn-word` selectors, and remove obsolete CSS rules so `css:audit` stays clean.)*

- [x] Update `frontend/src/components/chat/stage/ChatStageHeader.tsx`:
  - Structure `.stage-header` with 4 direct grid children (`.stage-header-brand`, `.stage-header-controls`, `.stage-inspector-toggle`, `.stage-context-subline`, plus `.stage-header--no-inspector` modifier when `onToggleInspector` is omitted).
  - Unify control heights (`--stage-header-control-height: 30px`) and rounded-square `--radius-md` aesthetics across sidebar toggle, `ContextHealthPill`, `ProseVarietyPill`, `stage-clock-cluster`, `stage-pov-switch-btn`, `stage-inspector-toggle`, and `.stage-context-subline`.
  - Restyle `.stage-context-subline` (keeping `.stage-context-subline--interactive`, `.stage-context-subline-icon`, `.stage-context-subline-location`, `.stage-context-subline-presence`, `.is-alone`) into the `[ MapPin Location | # here ]` split chip with `.stage-context-subline-divider`, rendered when `!isInspectorOpen` on both desktop and mobile Line 3.
- [x] Update `frontend/src/components/chat/ContextHealthPill.tsx` and `frontend/src/components/chat/ProseVarietyPill.tsx` styles in `04c-whispers-and-context-health.css` (harmonizing its `@media (max-width: 820px)` override with `15a`/`15b`) and `04d-prose-diagnostics.css` to adopt `--radius-md` (`8px`), `30px` uniform height, and crisp semantic borders matching `stage-clock-cluster`.
- [x] Update `04a-chat-stage-and-turns.css`, `05i-viewpoint-switch-drawer.css`, `15a-responsive-shell-and-mobile.css`, and `15b-responsive-phone-and-a11y.css`:
  - Implement desktop + mobile 3-line grid areas (`"brand inspector"` / `"controls controls"` / `"location location"`), `30px` sizing, `.stage-pov-switch-label` mobile cap (`max-width: 78px` on `<= 620px`), and `.stage-context-subline` truncation/divider rules.
  - Delete replaced `.stage-header-left`, `.stage-header-main`, `.stage-title-row`, `.stage-header-actions`, and `.stage-context-subline-sep` CSS rules so `css:audit` finds zero orphan classes.

---

## Stage 3: Mobile Chapters Modal & `StoryModal` Polish
*(Shrink `StoryChaptersTab.tsx` below 800 LOC by extracting `StoryChaptersNavAndBar.tsx`.)*

- [x] Extract `frontend/src/components/story/StoryChaptersNavAndBar.tsx`:
  - Chapter list strip (`Ch. 1`, `Ch. 2`, … with status indicator dots and trailing `Open Turns` / `+ Open` `.story-chapter-open-footer` chip when `openTurnSpan` exists) + SSR-safe `scrollIntoView?.({ inline: "center", block: "nearest" })` on the active chip.
  - Mobile sticky bottom action bar (`.story-chapters-mobile-bar`: `[ Ask Neuromancer ] [ New Chapter ] [ Export ]`), visible on `<= 820px` only when `chapters.length > 0 && !isEditing` and disabled appropriately while `isSelectedStreaming` is true.
- [x] Update `frontend/src/components/story/StoryChaptersTab.tsx` to integrate `StoryChaptersNavAndBar.tsx`, add `.story-chapters-panel--has-chapters` when `chapters.length > 0`, add `.story-chapter-reader-ask-btn` to the reader-header `Ask Neuromancer` button (keeping `data-story-chapter-ask-gm`), and keep desktop `> 820px` behavior + SSR output intact.
- [x] Update `frontend/src/components/story/StoryModal.tsx`:
  - Add `.story-modal-close-btn` to the close `<button>` (removing inline `style={{ padding: "6px" }}`) so mobile CSS Grid pins `X` to the top-right corner above the tabs.
- [x] Update `14a-story-and-branch-graph.css` (removing the old `@media (max-width: 820px)` `.story-modal-header` rule), `14b-campaign-chapters.css`, `14d-chapter-markdown-and-editor.css` (if needed alongside `15a`), `15a-responsive-shell-and-mobile.css`, and `15b-responsive-phone-and-a11y.css`:
  - Grid `.story-modal-header` (`"title close"` / `"tabs tabs"`) on `<= 820px` and keep all 4 Story tabs (`Chapters`, `Major Events`, `Timelines`, `Bookmarks`) in a single horizontally scrollable row with edge-fade cues.
  - Switch `.story-chapters-layout` on `<= 820px` to `display: flex; flex-direction: column; flex: 1 1 auto; min-height: 0; overflow: hidden;`, make `.story-chapters-sidebar` horizontal (`touch-action: pan-x; scroll-snap-type: x proximity;`), override `.story-chapter-open-footer` inline for the horizontal strip, hide `.story-chapters-panel--has-chapters .story-summary-scope-note`, `.story-chapters-panel--has-chapters .story-chapters-toolbar`, `.story-chapter-nav-title`, `.story-chapter-nav-span`, `.story-chapter-open-sub`, and `.story-chapter-reader-ask-btn` on `<= 820px`, and style `.story-chapters-mobile-bar` with safe-area bottom padding.

---

## Stage 4: Tests & Full Verification
- [x] Add/update unit & SSR tests covering all requirements & regressions:
  - `frontend/src/components/__tests__/scheduleRefinementUi.test.tsx` (paired split chips, duplicate directed-edge deduplication, `bidirectional: false` splitting & normalization, one-way non-expandable chips, indeterminate/mixed state, `bidirectional !== false` legacy compatibility).
  - `frontend/src/components/__tests__/mobileCampaignUx.test.tsx` (`.stage-header` 4-area structure, `.stage-context-subline` split chip, `.stage-clock-date` / `.stage-turn-word` retention, `StoryModal` `.story-modal-close-btn` & 4 tabs, `.story-chapters-mobile-bar`).
  - `frontend/src/components/__tests__/campaignChapters.test.tsx` & `branchGraphAndStory.test.tsx` (verify existing chapter & 4-tab StoryModal assertions remain green, plus `.story-chapters-mobile-bar` hidden during `isEditing` and empty state).
  - Confirm `responsiveCampaignPanels.test.tsx`, `emptyRoomSolo.test.tsx`, `gmChaptersUi.test.tsx`, `lazyCampaignTurns.test.tsx`, `characterDefaultRoutinesUi.test.tsx`, `mapScheduleCodexUxPolish.test.tsx`, and `modalsCodexAndStylesDecomposition.test.tsx` all pass.
- [x] Run full verification suite inside `.worktrees/ux-polish-header-chapters-passages`:
  - Backend: `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check` and `backend/.venv/bin/pytest backend/tests`
  - Frontend: `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - Budgets & Arch Docs: `backend/.venv/bin/python scripts/check_code_budgets.py --check` and `backend/.venv/bin/python scripts/generate_arch_docs.py --check` (or regenerate `docs/architecture/` if module inventory changed).

---

## Planned Wiki Updates (Deferred Until Merge Step)
- Inspect and update the following pages in `../cybercantina-wiki` at merge time (kept untouched inside the worktree):
  - `First-Campaign-and-Interface-Tour.md` — document the unified campaign header controls, the `[ Location | # here ]` split chip, and the 3-line mobile header layout.
  - `Live-Inspector-Map-and-Timeline.md` — document the mobile Chapters modal horizontal strip + bottom action bar, and directional (`A → B` / `B → A`) secret/blocked passage overrides in Travel & Passage Settings.
  - `Playing-Directing-and-Mechanics.md` — verify whether Travel & Passage Settings directional overrides are referenced and update if needed.
