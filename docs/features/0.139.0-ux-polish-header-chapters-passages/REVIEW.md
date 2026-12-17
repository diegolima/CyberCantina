---
feature: ux-polish-header-chapters-passages
target_version: 0.139.0
document_type: review
status: completed
last_updated: 2026-12-17
---

# Pre-Implementation Architectural Review
## Mobile & Campaign UX Polish: Travel Passages, Unified Header & Chapters Modal

**Status:** Completed (`0.139.0`)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Code-Size Budgets (`ScheduleEditor.tsx` at 799 / 800 LOC, `StoryChaptersTab.tsx` at 886 / 886 LOC, `13f-clock-routines.css` at 891 / 900 LOC, `04d-prose-diagnostics.css` at 864 / 900 LOC)
- **Trap:**
  - `frontend/src/components/party/ScheduleEditor.tsx` is at `799 / 800` LOC (not grandfathered in `scripts/code_budget_baseline.json`); adding even 2 lines fails `check_code_budgets.py`.
  - `StoryChaptersTab.tsx` is at `886 / 886` LOC in `scripts/code_budget_baseline.json`.
  - `13f-clock-routines.css` is at `891 / 900` LOC and `04d-prose-diagnostics.css` is at `864 / 900` LOC.
- **Mitigation:**
  - Define `TravelSettingsPanelProps` with `onChangeKnownSecretLinks: (next: MovementLinkOverride[]) => void` and `onChangeBypassBlockedLinks: (next: MovementLinkOverride[]) => void` so `ScheduleEditor.tsx` passes `setKnownSecretLinks` and `setBypassBlockedLinks` directly and removes its unused `toggleMovementLinkOverride` import (net reduction, keeping `ScheduleEditor.tsx <= 798` LOC).
  - Extract the chapter nav strip + mobile bottom action bar into `frontend/src/components/story/StoryChaptersNavAndBar.tsx`, reducing `StoryChaptersTab.tsx` below `800` LOC.
  - Extract `.schedule-settings-*` / `.schedule-override-*` out of `13f-clock-routines.css` and `.schedule-override-chip--key` out of `06b-map-links-stance-and-schedule.css:855` into `frontend/src/styles/13g-travel-passage-settings.css`, import it in `frontend/src/styles.css` (`@layer features` right after `13f-clock-routines.css`), and update `expectedOrder` in `modalsCodexAndStylesDecomposition.test.tsx`.
  - Retain `.routine-days-select` and `height: 30px` in `13f-clock-routines.css` (`mapScheduleCodexUxPolish.test.tsx:228-230`).
  - Keep `04d-prose-diagnostics.css` edits compact (`<= 15` LOC net).

### 2. Unidirectional Override Semantics, Duplicate Edges & Legacy `bidirectional` Defaults
- **Trap:**
  - `toggleMovementLinkOverride` always inserts `bidirectional: true`, ignoring direction.
  - Real data/test fixtures (`scheduleRefinementUi.test.tsx:526-530`) can contain duplicate directed `(from_location_id, to_location_id)` edges in the same section.
  - Legacy or default `MovementLinkOverride` records use `ov.bidirectional !== false` (`spatialAccessHelpers.ts:55`). Checking truthy `ov.bidirectional` directly would drift if a field is omitted at runtime.
  - Checking `A → B` and `B → A` separately without normalization would double-count `"2 overrides"` in the summary.
- **Mitigation:**
  - `groupPassageOverridePairs(edges)` deduplicates identical directed `(from_location_id, to_location_id)` edges first, then pairs true reciprocal `(A → B)` + `(B → A)` edges.
  - All helpers in `scheduleHelpers.ts` / `travelPassageHelpers.ts` treat `ov.bidirectional !== false` as bidirectional.
  - `togglePassageDirectionOverride` splits a bidirectional override into `{ from_location_id: oppositeFrom, to_location_id: oppositeTo, bidirectional: false }` when one direction is unchecked, and merges two complementary `bidirectional: false` overrides back into a single `{ bidirectional: true }` entry when the second direction is checked.
  - Update `scheduleRefinementUi.test.tsx` in Stage 1 alongside `TravelSettingsPanelProps` so intermediate TypeScript checks stay green.

### 3. Split-Chip Accessibility & `.ui-popover` Positioning / Clipping
- **Trap:**
  - Nesting `<button>` inside `<label>` triggers the checkbox when clicking `▾`.
  - `.ui-popover` in `02-primitives.css:239-246` sets background/border/shadow/z-index, **not** `position: absolute`. Inside `overflow-y: auto` modals (`ScheduleEditor`, `CharacterDefaultRoutineSection`), unpositioned or unanchored popovers expand flow or clip against edges (`frontend/AGENTS.md` §2).
- **Mitigation:**
  - Render `<label>` (checkbox + arrow text) and `<button type="button">` (`▾`) as **siblings** inside `.schedule-override-split-chip`.
  - Sync `inputRef.indeterminate = true` + `aria-checked="mixed"` when state is `"forward_only"` or `"reverse_only"`.
  - In `13g-travel-passage-settings.css`, give `.schedule-override-popover` `position: absolute; top: calc(100% + 4px); left: 0; min-width: 190px; max-width: min(260px, calc(100vw - 32px));` with edge-aware `.schedule-override-popover--align-right` (`left: auto; right: 0;`), elevate the chip wrapper with `.has-active-popover` (`z-index: 100`), and dismiss on Escape / outside pointerdown.

### 4. Preserving `.stage-context-subline` Test Contracts, Clean CSS Grid & `css:audit`
- **Trap:**
  - `responsiveCampaignPanels.test.tsx:276-278,302` and `emptyRoomSolo.test.tsx:292,310` assert `stage-header-badges`, `stage-context-subline`, `stage-context-subline--interactive`, and `is-alone` in `ChatStageHeader` SSR output. Renaming `.stage-context-subline` to `.stage-location-cluster` would break existing tests.
  - Putting `ContextHealthPill`, `ProseVarietyPill`, `WorldClock`, `Switch POV`, `[☰]`, and `[Inspector]` all on Line 2 overflows 360px–390px screens.
  - `04c-whispers-and-context-health.css:300-308` contains its own `@media (max-width: 820px)` `.context-health-pill` rule, and `15a` contains `.stage-header-left` / `.stage-header-main` / `.stage-title-row` / `.stage-header-actions`. Leaving unused selectors triggers `css:audit` orphan-class failures.
- **Mitigation:**
  - Restyle `.stage-context-subline` itself into the rounded-square split chip (keeping `.stage-context-subline`, `.stage-context-subline--interactive`, `.stage-context-subline-icon`, `.stage-context-subline-location`, `.stage-context-subline-presence`, `.is-alone`, replacing `.stage-context-subline-sep` with `.stage-context-subline-divider` and removing the old `.stage-context-subline-sep` CSS rule).
  - Structure `.stage-header` as a 4-child CSS Grid (`.stage-header-brand`, `.stage-header-controls`, `.stage-inspector-toggle`, `.stage-context-subline`, plus `.stage-header--no-inspector` when `onToggleInspector` is omitted), placing `[☰]` + title + `[Inspector]` on Line 1 on mobile and capping `.stage-pov-switch-label` (`max-width: 78px`) at `<= 620px`.
  - Delete replaced `.stage-header-left`, `.stage-header-main`, `.stage-title-row`, `.stage-header-actions`, and `.stage-context-subline-sep` CSS rules and consolidate mobile `.context-health-pill` overrides cleanly so `css:audit` passes with zero orphans.
  - Preserve `.stage-clock-date` and `.stage-turn-word` spans in JSX (`mobileCampaignUx.test.tsx:648,668`).

### 5. `StoryModal` Header DOM Order, `min-height: 360px` Trap & Mobile SSR Parity
- **Trap:**
  - In `StoryModal.tsx:242-341`, `.story-modal-tabs` sits between `.story-modal-title-group` and the `X` close button, so `flex-wrap: wrap` at `14a-story-and-branch-graph.css:429` pushes `X` below the tabs on mobile.
  - `.story-chapters-layout` in `14b-campaign-chapters.css:228` sets `min-height: 360px`, which can push a sticky mobile bottom bar off short phone screens, and `.story-chapter-open-footer` in `14d-chapter-markdown-and-editor.css:472` has `margin-top: 4px`.
  - Removing desktop toolbar/scope text/open-footer subtext conditionally in JSX breaks existing Node SSR assertions in `campaignChapters.test.tsx:376-381`, while keeping `Ask Neuromancer` visible in both the reader header and the mobile bottom bar duplicates the CTA on phones.
- **Mitigation:**
  - Add `.story-modal-close-btn` to the close `<button>` (removing inline `style={{ padding: "6px" }}`), remove the `@media (max-width: 820px)` `.story-modal-header` rule from `14a-story-and-branch-graph.css:428-435`, and style `.story-modal-header` on `<= 820px` in `15a-responsive-shell-and-mobile.css` as CSS Grid (`grid-template-areas: "title close" "tabs tabs"`).
  - On `<= 820px` in `15a-responsive-shell-and-mobile.css`: switch `.story-chapters-layout` to `display: flex; flex-direction: column; flex: 1 1 auto; min-height: 0; overflow: hidden;`, override `.story-chapter-open-footer` (`margin-top: 0; flex-shrink: 0; white-space: nowrap;`), hide `.story-chapters-panel--has-chapters .story-summary-scope-note`, `.story-chapters-panel--has-chapters .story-chapters-toolbar`, `.story-chapter-nav-title`, `.story-chapter-nav-span`, `.story-chapter-open-sub`, and `.story-chapter-reader-ask-btn` via CSS rather than dropping DOM nodes.
  - Render `.story-chapters-mobile-bar` strictly when `chapters.length > 0 && !isEditing` (disabled while `isSelectedStreaming` so `Stop` stays the active control in the reader header).
  - Guard `activeChipRef.current?.scrollIntoView?.({ inline: "center", block: "nearest", behavior: "smooth" })` inside `useEffect` for Node-only Vitest SSR safety.
