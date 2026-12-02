---
feature: character-world-badges-and-filtering
target_version: 0.69.0
document_type: review
status: completed
last_updated: 2026-12-02
---

# Pre-Implementation Review — Associated World Badges & World Filtering on Character Lists

---

## Traps, Edge Cases & Planned Mitigations

### 1. World Copy-on-Write (CoW) Forks, Deletion Client-State Sync & Stale Filters
- **Trap A (Deletion Sync):** When a world referenced by an active campaign is edited, `backend/app/db/repos/worlds.py:1442-1451` forks a new `world.id` and repoints active (`pending_deletion = 0`) characters (`UPDATE characters SET world_id = ? WHERE world_id = ? AND pending_deletion = 0`). `AppModals.tsx:412-418` (`inspectingWorld.onSaved`) and `App.tsx:266-271` (`handleConfirmSeedUpdate`) already refresh both `api.listWorlds()` and `api.listCharacters()`. However, `App.tsx:899-905` (`handleConfirmDelete` for `deleteTarget.kind === "world"`) only calls `api.listWorlds()`, leaving `characters` in React state holding stale `world_id` values pointing to the deleted world.
- **Trap B (Empty Flash / Stuck Filter):** Relying on a post-render `useEffect` to clear a stale `worldFilter` (after a world is deleted/forked or `standaloneCount` drops to `0`) produces an empty flash frame or leaves `NewCampaignModal` / `ExportBundleModal` stuck on 0 results if `useEffect` was only wired in `HomeEntityPickerModal`.
- **Mitigation:**
  - Update `handleConfirmDelete` (`deleteTarget.kind === "world"`) in `frontend/src/App.tsx:899-905` to refresh `api.listWorlds()` and `api.listCharacters()` in parallel (mirroring `inspectingWorld.onSaved`).
  - Implement pure `resolveEffectiveWorldFilter(worldFilter, options)` in `frontend/src/utils/characterWorldFilter.ts` and call it synchronously during render in **all three** modals (`HomeEntityPickerModal`, `NewCampaignModal`, `ExportBundleModal`), treating dangling `world_id`s as `Standalone` and degrading invalid `worldFilter` IDs immediately to `""` (`All worlds`).

### 2. Unicode & Punctuation Edge Cases in Forgiving Text Search
- **Trap:** The existing `slugifyTag` helper in `frontend/src/utils/noteSearch.ts:3-9` strips `[^\w\s-]`, which is ASCII-only in JavaScript (`\w` = `[A-Za-z0-9_]`). Applying that regex to a non-ASCII world name (e.g., `"東京 サイバー"`, `"Кибер-Сити"`) would strip characters or collapse the entire name to `""`, while `"Sector 7 - Lower"` turns into `"sector-7---lower"` if consecutive hyphens aren't collapsed.
- **Mitigation:**
  - Implement `normalizeWorldSearchSlug(name: string)` in `frontend/src/utils/characterWorldFilter.ts` as:
    `name.trim().toLowerCase().replace(/\s+/g, "-").replace(/-+/g, "-").replace(/^-+|-+$/g, "")` (preserving non-ASCII Unicode letters/digits).
  - Match `world.name` in `matchesCharacterWorldSearch` against both raw lowercased name and `normalizeWorldSearchSlug(world.name)` (after stripping optional leading `#` on the query).

### 3. Click Propagation & Button Semantics Inside Clickable Cards
- **Trap:** All three surfaces wrap each character row/card in an interactive click container:
  - `HomeEntityPickerModal.tsx:370-376`: `<div className="home-picker-item" onClick={...}>` opens `CharacterInspectorModal`.
  - `NewCampaignModal.tsx:1042-1044`: `<div onClick={() => handleToggleChar(char.id)}>` toggles participant selection.
  - `ExportBundleModal.tsx:548-550`: `<div onClick={() => toggleChar(c.id)}>` toggles export bundle selection.
  Mounting a clickable badge without `e.stopPropagation()` (or as a non-button `<span>`) breaks keyboard accessibility and triggers row open/selection toggles when filtering.
- **Mitigation:**
  - Implement `CharacterWorldBadge` as a native `<button type="button">` that always calls `e.stopPropagation()` before invoking `onToggle?.(worldId)`, with `aria-pressed={active}` and explicit `title`/`aria-label`.

### 4. `HomeEntityPickerModal` Empty-Tags Gate (`L390`), `slice(0, 4)` Cap & Missing `.tag-chip` CSS
- **Trap A (World Badge Hidden When `tags` Is Empty):** `HomeEntityPickerModal.tsx:390` wraps the chip row in `{char.tags && char.tags.length > 0 && (...)}`. Placing `<CharacterWorldBadge>` inside that existing conditional would hide the world badge for every character that has a `world_id` but `tags: []`!
- **Trap B (Undefined `.tag-chip` CSS):** `HomeEntityPickerModal.tsx:393` uses `className="tag-chip"`, which has zero matching CSS rules in `frontend/src/styles/` (only `.tag-chip-pill` in `06-inspector-and-lore.css` exists).
- **Trap C (Empty State False Message `L263`):** `HomeEntityPickerModal.tsx:263` checks only `searchQuery.trim()`. When `worldFilter` is active and `searchQuery` is `""` (or yields 0 matches), it would falsely render `"No characters created yet."` + `"Create First Character"`.
- **Mitigation:**
  - Change `HomeEntityPickerModal.tsx:390` outer condition to `(associatedWorld || (char.tags && char.tags.length > 0))` and render `<CharacterWorldBadge>` **before and outside** `char.tags.slice(0, 4)`.
  - Define `.tag-chip` in `frontend/src/styles/10-home.css` with subtle neutral styling (`--surface-glass-2`, `--border-subtle`, `--text-secondary`) so cyan `.character-world-badge` stands out clearly.
  - Update `HomeEntityPickerModal.tsx:263` to check `hasActiveFilter = Boolean(searchQuery.trim() || (category === "characters" && effectiveWorldFilter))`, rendering a filter-aware empty message + `"Clear filters"` button.

### 5. `NewCampaignModal` Step 2 `initialStep` Testability, `pending_deletion` Leak & World Switching
- **Trap A (Untestable Step 2 in Node SSR Vitest):** `NewCampaignModal.tsx:146` hardcodes `useState<CampaignWizardStep>(1)` with no `initialStep` prop. Because Vitest runs in Node (`ReactDOMServer.renderToStaticMarkup`, no jsdom), Step 2 cannot be rendered or asserted in tests unless an optional `initialStep?: CampaignWizardStep` prop exists.
- **Trap B (`pending_deletion` World Leak):** `NewCampaignModal.tsx:143` filters `selectableWorlds = worlds.filter((w) => !w.pending_deletion)`. Building `worldMap` from raw `worlds` instead of `selectableWorlds` would show archived `pending_deletion: true` worlds in Step 2 badges and dropdown options.
- **Trap C (Stale Filter on Step 1 World Change):** Switching `selectedWorldId` in `handleWorldChange` (`NewCampaignModal.tsx:367`) while `charWorldFilter` is set to the old world would leave Step 2 confusingly pre-filtered to the previous world.
- **Mitigation:**
  - Add optional `initialStep?: CampaignWizardStep` (default `1`) to `NewCampaignModalProps` so existing callers are untouched and Step 2 is directly SSR-testable.
  - Build `selectableWorldMap` strictly from `selectableWorlds`.
  - Reset `charWorldFilter` to `""` inside `handleWorldChange` (`NewCampaignModal.tsx:367`), sort `selectableCharacters` via pure `prioritizeCharactersByWorld(selectableCharacters, selectedWorldId)`, and label `highlightedWorldId={selectedWorldId}` in `WorldFilterSelect` (`" (Selected)"`).

### 6. `ExportBundleModal` Backwards Compatibility, Empty State, Tooltips & Card Layout
- **Trap A (`filterCharacters` Signature & `tagline`):** `frontend/src/utils/__tests__/importExportLogic.test.ts:274-301` tests `filterCharacters(characters, query)` with 2 args (`name` + `tags`, not `tagline`).
- **Trap B (`ExportBundleModal.tsx:499, 518, 526, 568, 585` UI Gaps):**
  - Line `499` placeholder says `"Search name or tag..."` instead of mentioning world.
  - Lines `518, 526` `All`/`None` button `title` checks only `charSearch`, ignoring `charWorldFilter`.
  - Line `585` empty state renders ``No characters matching "${charSearch}".``, producing `No characters matching "".` when filtered by world with an empty search input!
  - Line `568` wraps card content in `<div style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>` inside a `maxHeight: 140` grid, which clips or misaligns a `<button>` world badge alongside `#tags`/`tagline`.
- **Mitigation:**
  - Keep `filterCharacters(characters, query, worlds?, worldFilter?)` backwards-compatible, passing `includeTagline: false` to `filterCharactersWithWorld`.
  - Update `ExportBundleModal.tsx` placeholder (`"Search name, tag, or world..."`), `All`/`None` `title` checks (`Boolean(charSearch.trim() || effectiveCharWorldFilter)`), empty state (filter-aware message + `"Clear filters"`), card content wrapper (`flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 3`), and grid `maxHeight: 190` with header filter wrapping.

### 7. Duplicate World Names & Dropdown Clutter
- **Trap:** Two worlds can share the same display `name` (e.g., `"The Sprawl"` original + `"The Sprawl"` copy). Filtering by normalized name string would merge unrelated worlds, while listing 0-character worlds would clutter the dropdown.
- **Mitigation:**
  - Key `WorldFilterSelect` options and chip toggles strictly by `world.id` (and `STANDALONE_WORLD_FILTER = "__standalone__"`).
  - Include only worlds with `count >= 1` in `buildCharacterWorldFilterOptions`, and hide `WorldFilterSelect` when `hasAnyWorldAssociation` is `false`.

### 8. CSS Cascade Order (`02-primitives.css` vs `07-modals-and-forms.css`), Mobile iOS Zoom Guard & `css:audit`
- **Trap A (Stylesheet Cascade Override):** `frontend/src/styles.css` imports `02-primitives.css` *before* `07-modals-and-forms.css`. Giving `<WorldFilterSelect>` both `.field-select` (defined in `07-modals-and-forms.css:156` with `width: 100%; padding: 8px 11px; font-size: 0.85rem;`) and `.world-filter-select` (in `02-primitives.css`) would cause `.field-select` to override `.world-filter-select`!
- **Trap B (Mobile iOS Auto-Zoom & Overflow):** Under `@media (max-width: 620px)` in `15-responsive.css:457`, inputs/selects use `font-size: 16px` to prevent iOS Safari zoom on focus, and narrow cards can overflow without `flex-wrap` and badge truncation.
- **Trap C (`css:audit` Orphan Class Failure):** `frontend/scripts/audit-css.mjs:274-280` fails the build if any CSS class defined in `styles/*.css` is not referenced verbatim in production TS/TSX string tokens (e.g., an unused `.world-filter-select--compact` modifier if `compact` wasn't passed or used).
- **Mitigation:**
  - Make `.world-filter-select` a **self-contained** primitive in `02-primitives.css` (do NOT combine it with `.field-select`), and ensure every CSS class and modifier added to `02-primitives.css` / `10-home.css` / `15-responsive.css` is actively emitted in production TSX.
  - Add `.world-filter-select` to `15-responsive.css:457`'s `font-size: 16px` mobile rule and add `@media (max-width: 620px)` stacking rules for `.character-filter-row` and narrower `.character-world-badge-label` `max-width`.
  - Keep `characterWorldFilter.ts` importing only `../types` (`arch:check`) and regenerate `docs/architecture/` via `scripts/generate_arch_docs.py` (enforced in CI via `--check`).

### 9. Post-Implementation Adversarial Audit Fixes (Resolved Before Merge)
- **Linear Slug Trimming (`js/polynomial-redos`):** Replaced `.replace(/^-+|-+$/g, "")` in `normalizeWorldSearchSlug` (`characterWorldFilter.ts`) with linear `startsWith("-")` / `endsWith("-")` slicing after `.replace(/\s+/g, "-").replace(/-+/g, "-")`.
- **Hidden-Dropdown `STANDALONE_WORLD_FILTER` Guard:** Updated `resolveEffectiveWorldFilter` (`characterWorldFilter.ts`) to return `""` whenever `!options.hasAnyWorldAssociation`, preventing a character list from staying filtered to `"__standalone__"` after `WorldFilterSelect` hides.
- **`pending_deletion` Exclusion in Home & Export:** Filtered `worlds` with `!w.pending_deletion` in `HomeEntityPickerModal` (`characterWorldMap`) and `ExportBundleModal` (`activeWorlds`), matching `NewCampaignModal`.
- **Export Form `Enter` Trap & Search Width:** Prevented `Enter` inside `ExportBundleModal`'s Characters search input from submitting `<form onSubmit={handleExport}>`, added `min-width: 130px` on `.ui-search-wrap--export`, and updated combined search + world-filter empty-state copy across all three modals.
