---
feature: ux-polish-header-chapters-passages
target_version: 0.139.0
document_type: frd
status: completed
last_updated: 2026-12-17
---

# Feature Requirements Document (FRD)
## Mobile & Campaign UX Polish: Travel Passages, Unified Header & Chapters Modal

**Status:** Completed (`0.139.0`)  
**Scope:**
- **Frontend:**
  - `frontend/src/utils/scheduleHelpers.ts`, `frontend/src/components/party/{TravelSettingsPanel,ScheduleEditor}.tsx`, `frontend/src/components/party/travelPassageHelpers.ts` (new pure helper), `frontend/src/components/character/CharacterDefaultRoutineSection.tsx`
  - `frontend/src/components/chat/stage/ChatStageHeader.tsx`, `frontend/src/components/chat/{ContextHealthPill,ProseVarietyPill}.tsx`
  - `frontend/src/components/story/{StoryModal,StoryChaptersTab}.tsx`, `frontend/src/components/story/StoryChaptersNavAndBar.tsx` (new extracted subcomponent)
  - `frontend/src/styles.css`, `frontend/src/styles/{04a-chat-stage-and-turns,04c-whispers-and-context-health,04d-prose-diagnostics,05i-viewpoint-switch-drawer,06b-map-links-stance-and-schedule,13f-clock-routines,13g-travel-passage-settings,14a-story-and-branch-graph,14b-campaign-chapters,14d-chapter-markdown-and-editor,15a-responsive-shell-and-mobile,15b-responsive-phone-and-a11y}.css`
  - `frontend/src/components/__tests__/*`
- **Backend:** None (backend `MovementLinkOverride` schema and movement router already support `bidirectional: bool = True | False`).

---

## 1. Problem Statement

Three high-frequency CyberCantina surfaces currently suffer from visual inconsistency, missing directional granularity, or cramped mobile ergonomics:

1. **Travel & Passage Settings (`TravelSettingsPanel.tsx`):**
   - Secret and blocked passage override chips use bare native checkboxes inside unstyled pill borders with no checked/active tint, and the pace numeric `<input>` uses inline styles.
   - Reciprocal edges (`A → B` and `B → A`) render as two separate chips, yet `toggleMovementLinkOverride` in `frontend/src/utils/scheduleHelpers.ts` unconditionally writes `bidirectional: true`. Checking one chip silently toggles both directions, making it impossible to configure a one-way passage override from the UI even though `MovementLinkOverride.bidirectional` supports `false` on the backend.
2. **Campaign Screen Header (`ChatStageHeader.tsx`):**
   - Header controls mix `999px` pills (`ContextHealthPill`, `ProseVarietyPill`), an `8px` rounded-square split chip (`stage-clock-cluster`), and `6px` `.btn` buttons (`Switch POV`, sidebar/inspector toggles) across four inconsistent heights (~20px–34px).
   - On mobile (`<= 820px` and `<= 620px`), the header stacks awkwardly and the collapsed location/presence subline renders as small plain text instead of matching the crisp split-chip hierarchy of the World Clock.
3. **Chapters Modal on Mobile (`StoryModal.tsx`, `StoryChaptersTab.tsx`):**
   - Below `820px`, `.story-chapters-layout` collapses into a single column with the entire vertical `.story-chapters-sidebar` stacked *above* the reader, combined with the desktop toolbar, yellow scope banner, and 4 wrapped action buttons. On phones, the actual chapter prose is pushed into a tiny sliver at the bottom of the screen.

---

## 2. Goals & Non-Goals

### Goals
1. **Travel & Passage Settings Polish & True Directional Overrides:**
   - Group reciprocal passage pairs (`A → B` + `B → A`) within each section into a single split chip `[ ☑ A ↔ B | ▾ ]`.
   - Default-toggle both directions from the main checkbox, expose individual `A → B` and `B → A` checkboxes inside an anchored `.ui-popover` via the `▾` button, show a clear indeterminate/directional collapsed state when only one direction is selected, and fix `scheduleHelpers.ts` to support true `bidirectional: false` overrides with pair normalization.
   - Apply semantic design-token styling (`00-tokens.css`) and remove inline styles.
2. **Unified Campaign Header & Mobile 3-Line Layout:**
   - Standardize all campaign header controls (`Sidebar Toggle`, `ContextHealthPill`, `ProseVarietyPill`, `WorldClock`, `Switch POV`, `Inspector Toggle`, and the `[ Location | # here ]` split chip) on the World Clock's rounded-square visual (`--radius-md`, dark surface / semantic accent border) and one uniform height (`30px`).
   - Implement a clean 3-line mobile (`<= 820px`) header layout that prevents horizontal overflow on 360px–390px viewports and upgrades `.stage-context-subline` into a `[ MapPin Location | # here ]` split chip (used on mobile Line 3 and desktop when `!isInspectorOpen`).
3. **Usable Mobile Chapters Reader (`<= 820px`):**
   - Keep `StoryModal`'s 4 tabs (`Chapters`, `Major Events`, `Timelines`, `Bookmarks`) in a compact single-row scrollable header bar with the close `X` pinned top-right.
   - Replace the vertical chapter list on mobile with a horizontally scrollable `Ch. 1 | Ch. 2 | …` strip (with auto-scroll to active chapter, status indicators, and optional `+ Open` chip), hide the scope banner once chapters exist, let reader metadata/actions scroll with the prose, and place `[ Ask Neuromancer ] [ New Chapter ] [ Export ]` in a sticky mobile bottom bar (hidden during Edit mode and empty states).

### Non-Goals
- Changing desktop (`> 820px`) 2-column `StoryChaptersTab` sidebar/reader layout.
- Modifying backend movement schemas, campaign APIs, or adding new database fields.
- Changing the World Clock click behavior or adding separate navigation targets to the two halves of the `[ Location | # here ]` chip.

---

## 3. Detailed Functional & Visual Specifications

### 3.1 Pillar 1 — Travel & Passage Settings

1. **Grouping & Pairing Logic (per section: `Known Secret Passages` and `Bypass Blocked Passages`):**
   - Deduplicate identical directed `(from_location_id, to_location_id)` edges within the section's eligible edge list first (so duplicate parallel edge records never render duplicate chips or misclassify pairs).
   - Pair deduplicated reciprocal edges sharing unordered endpoints `{min(from, to), max(to, from)}` whenever **both** `A → B` and `B → A` are present in that section's eligible edge list.
   - Preserve deterministic ordering by first appearance in the edge list.
   - Edges with only one eligible direction in that section (e.g., genuine one-way edges, or links where only one direction is currently blocked) render as a single non-expandable chip (`A → B`) with **no** `▾` expand button.
2. **Prop Contract & Split Chip Anatomy:**
   - Update `TravelSettingsPanelProps` to replace `onToggleSecretLink` / `onToggleBlockedLink` with list-level callbacks:
     - `onChangeKnownSecretLinks: (next: MovementLinkOverride[]) => void`
     - `onChangeBypassBlockedLinks: (next: MovementLinkOverride[]) => void`
   - Render paired entries as a split chip container (`--radius-md`, `--surface-glass-2` / `--bg-deep`, `1px` border) with two **sibling** interactive controls (never `<button>` nested inside `<label>`):
     - **Left toggle (`<label>` + `<input type="checkbox">`):** Displays the checkbox and label.
       - State `"both"`: checkbox `checked={true}`, `indeterminate={false}`, label `A ↔ B`.
       - State `"none"`: checkbox `checked={false}`, `indeterminate={false}`, label `A ↔ B`.
       - State `"forward_only"`: checkbox `checked={false}`, `indeterminate={true}`, `aria-checked="mixed"`, label `A → B` (with partial-override accent styling).
       - State `"reverse_only"`: checkbox `checked={false}`, `indeterminate={true}`, `aria-checked="mixed"`, label `B → A` (with partial-override accent styling).
     - **Right expand trigger (`<button type="button">` with `ChevronDown` / `ChevronUp`):** Separate sibling button inside the chip (`aria-expanded`, `aria-haspopup="true"`, `aria-label="Choose directions for A ↔ B"`).
3. **Toggle & Normalization Semantics (`scheduleHelpers.ts`):**
   - All override matching must treat `ov.bidirectional !== false` as bidirectional (consistent with `spatialAccessHelpers.ts` and Pydantic defaults).
   - **Main checkbox toggle (`togglePassagePairOverride`):**
     - When state is `"none"`, `"forward_only"`, or `"reverse_only"` → select **both** directions as a single normalized `{ from_location_id: A, to_location_id: B, bidirectional: true }` entry (replacing any single-direction entry for that pair).
     - When state is `"both"` → remove all overrides matching `{A, B}`.
   - **Individual direction toggle (`togglePassageDirectionOverride`):**
     - If currently covered by a bidirectional override (`ov.bidirectional !== false`): split it into a single `{ from_location_id: oppositeFrom, to_location_id: oppositeTo, bidirectional: false }` override for the remaining direction.
     - If currently `forward_only` and toggling the active direction off: remove it (`none`).
     - If currently `forward_only` and toggling the inactive direction `B → A` on: normalize both into a single `{ from_location_id: A, to_location_id: B, bidirectional: true }` entry so `activeOverrideCount` in the accordion summary (`N overrides`) counts the pair as `1`, not `2`.
     - If currently `none`: add `{ from_location_id: clickedFrom, to_location_id: clickedTo, bidirectional: false }`.
4. **Direction Popover:**
   - Clicking `▾` opens a compact `.ui-popover` anchored cleanly to the chip (`position: absolute; top: calc(100% + 4px);`, elevated via `.has-active-popover` so it is never clipped or covered by sibling groups, with edge-aware horizontal alignment `left: 0` / `right: 0` and Escape/outside-click dismissal).
   - Popover contains two labeled checkbox rows: `A → B` and `B → A`, disabled cleanly when `isLocked` is true.
5. **Styling Tokens:**
   - Replace inline `style={{ width: 72, ... }}` on the pace input with a dedicated CSS class in `13g-travel-passage-settings.css`.
   - Consolidate `.schedule-settings-*` / `.schedule-override-*` (from `13f-clock-routines.css`) and `.schedule-override-chip--key` (from `06b-map-links-stance-and-schedule.css`) into `13g-travel-passage-settings.css`, using semantic tokens (`--amber-*`, `--violet-*`, `--surface-glass-*`, `--border-subtle`, `--radius-md`), distinct unchecked / checked / partial / key-grant chip states, hover/`:focus-visible` rings, and disabled styling.

---

### 3.2 Pillar 2 — Campaign Screen Header (`ChatStageHeader.tsx`)

1. **Shared Rounded-Square Control System:**
   - Define `--stage-header-control-height: 30px` inside `04a-chat-stage-and-turns.css`.
   - All header action controls share `height: 30px; min-height: 30px; box-sizing: border-box; border-radius: var(--radius-md);` and matching dark-surface + 1px semantic border visual grammar:
     - Sidebar toggle (`☰`, `.stage-panel-toggle`)
     - `ContextHealthPill` (`border-radius: var(--radius-md)` replacing `999px`; preserves healthy/warning/critical dot, label on desktop, 5 microbars, and status border/tint)
     - `ProseVarietyPill` (`border-radius: var(--radius-md)` replacing `999px`; preserves amber alert and violet auto-active tints)
     - `stage-clock-cluster` (`[ Clock | Turn #N ]`)
     - `stage-pov-switch-btn` (`[ ⇄ Active POV ]`, `--violet-*` tint)
     - `stage-inspector-toggle` (`.stage-panel-toggle`)
     - Split Location & Presence chip (`.stage-context-subline`, `--cyan-*` icon/presence accents)
2. **Split Location & Presence Chip (`.stage-context-subline`, rendered when `!isInspectorOpen`):**
   - Retain existing `.stage-context-subline`, `.stage-context-subline--interactive`, `.stage-context-subline-icon`, `.stage-context-subline-location`, `.stage-context-subline-presence`, and `.is-alone` classes (preserving existing test contracts), and restyle `.stage-context-subline` as a two-cell split chip matching `stage-clock-cluster` (`--bg-deep`, `1px` border, `var(--radius-md)`, `1px` internal `.stage-context-subline-divider` replacing `.stage-context-subline-sep`, `30px` height):
     - Single interactive `<button type="button">` when `onToggleInspector` is provided (or `<div>` when omitted).
     - Left segment (`.stage-context-subline-location` with `<MapPin size={12} />`): `flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;`.
     - Vertical `1px` divider (`.stage-context-subline-divider`).
     - Right segment (`.stage-context-subline-presence`): `{collapsedPresenceLabel}` (`"Alone"` with `.is-alone` cyan emphasis, or `"N here"`) with `flex-shrink: 0; white-space: nowrap;`.
   - Rendered on **both** desktop (compact `width: fit-content; max-width: 100%;` in the location grid area when `!isInspectorOpen`) and mobile (Line 3 full-width when `!isInspectorOpen`).
3. **4-Child CSS Grid Header Layout (Desktop & Mobile `<= 820px`):**
   - `.stage-header` uses CSS Grid with 4 direct children (and `.stage-header--no-inspector` modifier when `onToggleInspector` is omitted so no phantom column gap appears):
     1. `.stage-header-brand` (`grid-area: brand`): optional `[☰]` `.stage-panel-toggle` + `<h1 className="stage-campaign-title">`
     2. `.stage-header-controls` (`grid-area: controls`): `ContextHealthPill` + `ProseVarietyPill` + `.stage-header-badges` (`stage-clock-cluster`) + `stage-pov-switch-btn`
     3. `.stage-inspector-toggle` (`grid-area: inspector`, rendered when `onToggleInspector` is provided)
     4. `.stage-context-subline` (`grid-area: location`, rendered when `!isInspectorOpen`)
   - **Desktop (`> 820px`):**
     - `grid-template-columns: minmax(0, 1fr) auto auto; grid-template-areas: "brand controls inspector" "location controls inspector";` (with `stage-header--no-inspector` omitting the `inspector` column).
   - **Mobile (`<= 820px`):**
     - `grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: "brand inspector" "controls controls" "location location";` (with `stage-header--no-inspector` using `minmax(0, 1fr)`).
     - **Line 1:** `[☰]` + truncated `Campaign Title` (`0.9rem`) + `[Inspector]`
     - **Line 2:** `ContextHealthPill` + `ProseVarietyPill` (only when active) + `stage-clock-cluster` + `stage-pov-switch-btn` — tight `gap: 6px`, all `30px` height, with `.stage-pov-switch-label` flex-truncating (`max-width: 78px` on `<= 620px`) so all controls fit cleanly on 360px–390px phones without wrapping or clipping.
     - **Line 3 (when `!isInspectorOpen`):** Full-width `[ MapPin Location | # here ]` split chip at `30px` height.
   - Preserve `.stage-clock-date` and `.stage-turn-word` spans (hidden via CSS on `<= 620px`) for existing responsive test compatibility.

---

### 3.3 Pillar 3 — Chapters Modal on Mobile (`<= 820px`)

1. **`StoryModal.tsx` Mobile Chrome (`<= 820px`):**
   - **Grid Header Layout:** Use CSS Grid on `.story-modal-header` in `15a-responsive-shell-and-mobile.css` (`grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: "title close" "tabs tabs";`) with `.story-modal-close-btn` (`32px × 32px` rounded-square `X`, replacing inline `style={{ padding: "6px" }}`) pinned top-right so tabs never push `X` down.
   - **Title Row:** Compact `ScrollText` icon + `Story` title + `MechanicsHelpButton` (`?`), single-line truncated `bundle.campaign.name` subtitle underneath.
   - **4-Tab Bar:** Keep all 4 tabs (`Chapters`, `Major Events`, `Timelines`, `Bookmarks`) in a single non-wrapping horizontally scrollable strip (`flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none;`) with compact padding/font-size and subtle edge-fade cue on overflow so `Bookmarks` remains accessible and tabs never wrap onto two lines.
2. **Mobile `StoryChaptersTab.tsx` + `StoryChaptersNavAndBar.tsx` (`<= 820px`):**
   - **CSS-Driven Chrome Compression (Preserving Desktop & SSR Parity):**
     - Hide `.story-summary-scope-note` on `<= 820px` when `chapters.length > 0` via `.story-chapters-panel--has-chapters` modifier (retain it in `StoryChaptersEmptyCard` and on desktop).
     - Hide `.story-chapters-toolbar` on `<= 820px` when `chapters.length > 0` via CSS (its `New Chapter` and `Export Story (.md)` actions appear in the mobile bottom bar, while SSR output remains intact for desktop/existing tests).
     - Override `.story-chapters-layout` on `<= 820px` from `display: grid; grid-template-columns: 1fr; min-height: 360px;` to `display: flex; flex-direction: column; flex: 1 1 auto; min-height: 0; overflow: hidden;` so the sticky bottom bar is never pushed below short viewports.
   - **Horizontal Scrollable Chapter Strip (`.story-chapters-sidebar`):**
     - When `chapters.length > 0 && !isEditing`, render horizontally on `<= 820px`: `display: flex; flex-direction: row; flex-wrap: nowrap; overflow-x: auto; scroll-snap-type: x proximity; touch-action: pan-x; scrollbar-width: none; flex-shrink: 0;`.
     - Compact tab items (`Ch. 1`, `Ch. 2`, …) with `flex-shrink: 0; white-space: nowrap; scroll-snap-align: center;`, hiding desktop-only `.story-chapter-nav-title`, `.story-chapter-nav-span`, and `.story-chapter-open-sub` via CSS on `<= 820px`, adding active amber highlight and a subtle status indicator dot when `Writing…` (cyan), `Draft` (muted), or `Error` (rose).
     - Override `.story-chapter-open-footer` (from `14d-chapter-markdown-and-editor.css`) on `<= 820px` (`margin-top: 0; flex-shrink: 0; white-space: nowrap;`) so the trailing `Open Turns` (`+ Open`) chip sits inline at the end of the horizontal strip.
     - Automatically scroll the active chapter button into view (`activeChipRef.current?.scrollIntoView?.({ inline: "center", block: "nearest" })`) inside `useEffect` on mount/tab-open and chapter change.
     - Hide the chapter strip when `isEditing` is true (mirroring desktop).
   - **Maximized Scrollable Reader (`.story-chapters-reader`):**
     - Takes `flex: 1 1 auto; min-height: 0; overflow-y: auto;`.
     - Chapter kicker, title, summary, and compact per-chapter actions (`Edit`, `Generate`/`Regenerate`, `Boundaries`, or `Stop` while streaming) live inside the scrollable reader header so prose fills the viewport cleanly as the user scrolls.
     - Mark the reader-header `Ask Neuromancer` button with `.story-chapter-reader-ask-btn` (keeping `data-story-chapter-ask-gm={selectedChapter.id}`) and hide `.story-chapter-reader-ask-btn` on `<= 820px` via CSS so mobile users do not see duplicate `Ask Neuromancer` buttons above and below the prose.
   - **Sticky Mobile Bottom Action Bar (`.story-chapters-mobile-bar`):**
     - Rendered at the bottom of `.story-chapters-panel` (`display: none` on desktop `> 820px`; `display: flex` on `<= 820px` only when `chapters.length > 0 && !isEditing`).
     - Three balanced rounded buttons matching the wireframe:
       - `Ask Neuromancer` (omitted if `onAskNeuromancerChapter` is unset; disabled during `busyAction` or `Boolean(streamingChapterId)`)
       - `New Chapter` (omitted if `onOpenNewChapterModal` is unset; respects `canCreateNew` / `isMutatingLocked` / streaming disabled state)
       - `Export` (`handleExportMarkdown`, disabled during `isExportingMarkdown` or `Boolean(streamingChapterId)`)
     - While `isSelectedStreaming` is true, `Stop` remains accessible in the reader header while the bottom bar actions remain disabled.
     - Safe-area bottom padding (`padding-bottom: max(8px, env(safe-area-inset-bottom))`).
     - Hidden in `isEditing` mode so it never collides with `ChapterEditWorkspace`'s Save/Cancel bar or the virtual keyboard.

---

## 4. Acceptance Criteria

1. In `TravelSettingsPanel`, reciprocal secret/blocked passages group (after deduplicating identical directed edges) into single `[ ☑ A ↔ B | ▾ ]` split chips; ticking toggles both directions; expanding `▾` toggles `A → B` or `B → A` independently via `MovementLinkOverride.bidirectional = false`; partial selection renders indeterminate + directional arrow (`A → B` / `B → A`); selecting both normalizes to a single `bidirectional: true` entry; one-way eligible links render without `▾`.
2. `ChatStageHeader` controls (`☰`, Context Health, Prose Variety, World Clock, Switch POV, Inspector toggle, and `.stage-context-subline` `[ Location | # here ]` split chip) share uniform `30px` height and `--radius-md` rounded-square styling; on `<= 820px`, Line 1 holds `[☰] Title [Inspector]`, Line 2 holds status/clock/POV controls without horizontal overflow down to 360px, and Line 3 holds `[ Location | # here ]` when `!isInspectorOpen`.
3. On `<= 820px`, `StoryModal` shows a compact header with `X` pinned top-right, single-row 4-tab bar (including `Bookmarks`), horizontal scrollable `Ch. N` strip auto-scrolled to the selected chapter, `flex` scrollable reader (`min-height: 0`), and sticky bottom bar `[ Ask Neuromancer ] [ New Chapter ] [ Export ]` (hidden during `isEditing` and empty state, with `.story-chapter-reader-ask-btn` hidden on mobile to prevent duplication). Desktop `> 820px` layouts remain intact.
4. All backend & frontend CI checks pass, including `check_code_budgets.py --check` (`ScheduleEditor.tsx <= 800`, `StoryChaptersTab.tsx <= 886`, all CSS partials `<= 900`), clean-room `tsc --typeRoots ./node_modules/@types --noEmit`, `css:audit`, `arch:check`, `mechanics:check`, `build`, and `vitest`.
