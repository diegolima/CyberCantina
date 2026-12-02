---
feature: character-world-badges-and-filtering
target_version: TBD
document_type: frd
status: under_review
last_updated: 2026-12-02
---

# Feature Requirements Document (FRD)
## Associated World Badges & World Filtering on Character Lists

**Status:** Under Review (`TBD`)  
**Scope:** Frontend (`HomeEntityPickerModal`, `NewCampaignModal` Step 2, `ExportBundleModal`, shared world filter helpers & UI primitives, `App.tsx` world-delete character refresh)  

---

## 1. Problem Statement

Characters in CyberCantina can optionally specify a **Home World Association** (`character.world_id`), which is persisted in SQLite, updated across world Copy-on-Write (CoW) forks, and used for `.zcc` grouping and character editing. However, across the three primary character browsing/selection surfaces:

1. **Home Characters Picker (`HomeEntityPickerModal.tsx`):** Shows character name, tagline, and up to 4 `#tag` chips (gated on `char.tags && char.tags.length > 0`), but gives zero visual indication of which world a character belongs to and offers no way to filter characters by world or find standalone (`world_id == null`) characters. Furthermore, the existing `className="tag-chip"` on character tags has no CSS rule in `frontend/src/styles/`, leaving regular tags unstyled.
2. **New Campaign Wizard — Step 2 (`NewCampaignModal.tsx`):** Asks the player to choose participant characters immediately after selecting a **World Setting** in Step 1, yet displays neither search/world filtering nor each character's home world, nor prioritizes characters associated with Step 1's selected world.
3. **Export Bundle Modal (`ExportBundleModal.tsx`):** Filters characters only by `name` and `tags` (`filterCharacters` in `frontend/src/utils/importExportLogic.ts`), without showing associated-world badges on character cards or supporting world-based filtering before `All` / `None` batch selection.

### Why Derived `[Globe] World Name` Replaces Stored/Slugified `#world-name` Pseudo-Tags
An earlier design suggestion proposed appending a colored `#world-name` pseudo-tag (trimmed, lowercased, whitespace collapsed to `-`) tied to the world's ID. That approach is refined here into a **derived World badge + ID-keyed World filter**:
- **Clarity & no false edit affordance:** Worlds are named entities (`The Green Lie`, `Neo-Veridia`). Rendering `[Globe] The Green Lie` in semantic cyan (`--cyan-*`) separates world provenance from editable `#tag` chips, avoids duplicate `#the-green-lie` pills if a user manually tagged the character, and does not rely on color alone.
- **No lossy display normalization:** Proper-noun capitalization and non-ASCII names stay intact on screen, while forgiving text search still matches both the raw `world.name` and a Unicode-safe normalized hyphenated slug.
- **ID-keyed accuracy:** Deriving the chip and filter strictly from `worldMap.get(char.world_id)` automatically reflects world renames and CoW world forks, disambiguates identically named worlds by `world.id`, and never pollutes `character.tags` or `.zcc` exports.

---

## 2. Goals & Non-Goals

### Goals
1. **Live Derived World Badges:** Render a clickable cyan `[Globe] World Name` chip on character rows/cards across `HomeEntityPickerModal`, `NewCampaignModal` Step 2, and `ExportBundleModal` whenever `char.world_id` resolves in the surface's active `worldMap`.
2. **Consistent World Filtering (`world_id` + Standalone):** Provide a compact World filter `<select>` beside the search bar on all three surfaces, composed via **AND** semantics with text search and toggleable by clicking any row's `[Globe] World Name` chip.
3. **Forgiving Text Search:** Extend character text search across all three surfaces to match `world.name` (case-insensitive raw name and normalized hyphenated slug, with optional leading `#` stripped) alongside character `name`, `tagline` (in `HomeEntityPickerModal` and `NewCampaignModal`, omitted in `ExportBundleModal` to preserve export-search semantics), and regular `tags`.
4. **New Campaign Step 2 Prioritization & Testability:** Sort characters belonging to Step 1's `selectedWorldId` first in Step 2 while keeping the default World filter on `"All worlds"`, and support an optional `initialStep?: CampaignWizardStep` prop (default `1`) so Step 2 can be rendered directly in Node Vitest SSR tests.
5. **Fix Undefined `.tag-chip` Styles & World-Delete State Sync:** Style regular `.tag-chip` badges cleanly in `10-home.css` so cyan world chips stand out, and refresh `characters` alongside `worlds` when deleting a world in `App.tsx`.

### Non-Goals
- No SQLite schema changes, backend API changes, or `.zcc` archive format changes (`character.world_id` and `character.tags` remain unchanged on the backend).
- No clickable filtering on regular `#tag` chips (regular `#tag` chips remain display-only).
- No `"Standalone"` chip rendered on individual character rows (standalone characters remain uncluttered on rows and are reachable via the `"Standalone (N)"` option in the World filter dropdown).
- No inclusion of 0-character worlds or `pending_deletion: true` worlds in `NewCampaignModal` Step 2's World filter dropdown.

---

## 3. Core Invariants

1. **Single Source of Truth (`char.world_id` -> `worldMap`):** World badges and filters never read from or mutate `character.tags`. Removing, renaming, or CoW-forking a world immediately updates derived UI state without touching character tags.
2. **Strict ID Keying:** Dropdown option values and chip-click toggle keys use `world.id` (or `STANDALONE_WORLD_FILTER = "__standalone__"`), never display names, ensuring duplicate world names cannot collide.
3. **AND Composition:** When both a World filter and a search query are active, only characters satisfying *both* predicates are shown.
4. **Synchronous Dangling / Deleted World Safety:** If `char.world_id` is `null`, empty, or absent from `worldMap`, the character has no row badge and counts as `Standalone` for filtering. All three surfaces resolve the active filter synchronously via `resolveEffectiveWorldFilter(worldFilter, options)` so if an active `worldFilter` ID disappears from `worldMap` (or `STANDALONE_WORLD_FILTER` is active when `standaloneCount === 0`), filtering degrades immediately to `""` (`All worlds`) on the very first render with zero empty-frame flash.
5. **Selection & Row-Click Isolation:** Clicking a `[Globe] World Name` chip calls `e.stopPropagation()` before invoking `onToggle`, toggling the world filter without opening `CharacterInspectorModal` or toggling selection checkboxes. Hidden selections in `NewCampaignModal` and `ExportBundleModal` are preserved while filtered.

---

## 4. Functional Requirements

### FR-1: Shared Pure World-Filter Utilities (`frontend/src/utils/characterWorldFilter.ts`)
- Import only leaf `../types` (`CharacterRecord`, `WorldRecord`) so `frontend/.dependency-cruiser.cjs` layering rules pass cleanly.
- Export:
  - `STANDALONE_WORLD_FILTER = "__standalone__"`
  - `CharacterWorldFilterValue = string` (`""` for all, `STANDALONE_WORLD_FILTER`, or a `world.id`)
  - `buildWorldMap(worlds: readonly WorldRecord[]): Map<string, WorldRecord>`
  - `normalizeWorldSearchSlug(name: string): string`:
    - Algorithm (exact, Unicode-safe):
      `name.trim().toLowerCase().replace(/\s+/g, "-").replace(/-+/g, "-").replace(/^-+|-+$/g, "")`
    - Preserves non-ASCII Unicode letters/digits (unlike `noteSearch.ts`'s `[^\w\s-]`).
    - Concrete test vectors:
      - `"  The   Green  Lie  "` -> `"the-green-lie"`
      - `"Sector 7 - Lower"` -> `"sector-7-lower"`
      - `"  --Neo  Veridia--  "` -> `"neo-veridia"`
      - `"東京 サイバー"` -> `"東京-サイバー"`
  - `matchesCharacterWorldSearch(world: WorldRecord | undefined, rawQuery: string): boolean`:
    - When `world` is present and `rawQuery.trim()` is non-empty:
      - Lowercase trimmed query (`q`), and strip optional leading `#` (`cleanQ = q.startsWith("#") ? q.slice(1).trim() : q`).
      - Match if `world.name.toLowerCase().includes(q)` or `(cleanQ.length > 0 && world.name.toLowerCase().includes(cleanQ))`.
      - Also compute `slugQ = normalizeWorldSearchSlug(cleanQ)` and match if `slugQ.length > 0 && normalizeWorldSearchSlug(world.name).includes(slugQ)`.
  - `buildCharacterWorldFilterOptions(characters, worldMap, preferredWorldId?)`:
    - Returns `{ hasAnyWorldAssociation: boolean; worlds: Array<{ id: string; name: string; count: number }>; standaloneCount: number }`.
    - Counts only characters present in `characters`.
    - `worlds` contains only worlds with `count >= 1` resolved in `worldMap`, sorted with `preferredWorldId` (when provided and present in the non-empty worlds) placed first, and remaining worlds sorted case-insensitively by `name` (tie-breaking by `id`).
    - `hasAnyWorldAssociation` is `worlds.length > 0`.
  - `resolveEffectiveWorldFilter(worldFilter, options): CharacterWorldFilterValue`:
    - Pure synchronous guard: returns `""` if `!worldFilter`; returns `STANDALONE_WORLD_FILTER` only when `worldFilter === STANDALONE_WORLD_FILTER && options.standaloneCount > 0` (else `""`); returns `worldFilter` only when `options.worlds.some((w) => w.id === worldFilter)` (else `""`).
  - `filterCharactersWithWorld(characters, worldMap, { query, worldFilter, includeTagline })`:
    - Filters by `effectiveWorldFilter` (`""` = any, `STANDALONE_WORLD_FILTER` = `!char.world_id || !worldMap.has(char.world_id)`, else `char.world_id === worldFilter`) AND by `query` across `name`, optional `tagline` (`includeTagline === true`), `tags` (both raw `q` and `#`-stripped `cleanQ`), and `matchesCharacterWorldSearch(worldMap.get(char.world_id), query)`.
  - `prioritizeCharactersByWorld(characters, preferredWorldId)`:
    - Non-mutating stable partition placing characters whose `world_id === preferredWorldId` first while preserving relative order inside both groups.

### FR-2: Shared Presentational Components (`frontend/src/components/shared/`)
- **`CharacterWorldBadge.tsx`:**
  - Renders `<button type="button" className={...}>` with `<Globe size={11} />` and `<span className="character-world-badge-label">{worldName}</span>`.
  - Props: `worldId: string`, `worldName: string`, `active?: boolean`, `compact?: boolean`, `onToggle?: (worldId: string) => void`.
  - Sets `aria-pressed={active}`, `aria-label={active ? \`Clear world filter: ${worldName}\` : \`Filter by world: ${worldName}\`}`, and `title={active ? \`Clear world filter: ${worldName}\` : \`Filter by world: ${worldName}\`}`.
  - Inside `onClick`, always calls `e.stopPropagation()` before invoking `onToggle?.(worldId)`.
  - Uses cyan semantic tokens (`--cyan-bg`, `--cyan-bg-hover`, `--cyan-border`, `--cyan-fg`, `--accent-cyan`) and truncates long world names via `max-width` + `text-overflow: ellipsis`.
- **`WorldFilterSelect.tsx`:**
  - Renders `<select className="world-filter-select ..." aria-label="Filter characters by world">` when `options.hasAnyWorldAssociation` is `true` (returns `null` when `false`).
  - Props: `value: CharacterWorldFilterValue`, `options: CharacterWorldFilterOptions`, `onChange: (next: CharacterWorldFilterValue) => void`, `highlightedWorldId?: string`, `compact?: boolean`.
  - Options:
    1. `All worlds` (`value=""`)
    2. Each `{ id, name, count }` rendered as `${name}${id === highlightedWorldId ? " (Selected)" : ""} (${count})`
    3. `Standalone (${standaloneCount})` (`value="__standalone__"`) when `standaloneCount > 0`.
  - Styled as a self-contained primitive in `02-primitives.css` (NOT combined with `.field-select`, which loads later in `07-modals-and-forms.css`).

### FR-3: Surface Integrations

#### FR-3.1 `HomeEntityPickerModal.tsx` (Home → Characters)
- Resolve `effectiveWorldFilter = resolveEffectiveWorldFilter(worldFilter, worldFilterOptions)` synchronously; also reset `worldFilter` to `""` when switching `category`.
- Render `WorldFilterSelect` beside the existing search bar inside `.character-filter-row` when `category === "characters"` and `hasAnyWorldAssociation` is `true`.
- When `category === "characters"`, use search placeholder `"Search characters, tags, or worlds..."` and show a `.ui-search-clear` button when `searchQuery` is non-empty.
- Update `filteredItems` for `"characters"` to use `filterCharactersWithWorld(characters, worldMap, { query: searchQuery, worldFilter: effectiveWorldFilter, includeTagline: true })`.
- On each character row:
  - Resolve `associatedWorld = char.world_id ? worldMap.get(char.world_id) : undefined`.
  - Change the chip-row outer condition from `char.tags && char.tags.length > 0` to `Boolean(associatedWorld || (char.tags && char.tags.length > 0))` so world-linked characters with `tags: []` still render their `<CharacterWorldBadge>`.
  - Render `<CharacterWorldBadge>` **before and outside** `char.tags.slice(0, 4)` so up to 4 regular `#tag` chips always remain visible alongside the world badge.
  - Keep regular `.tag-chip` tags display-only and define `.tag-chip` in `frontend/src/styles/10-home.css` with subtle neutral styling (`--surface-glass-2`, `--border-subtle`, `--text-secondary`) so cyan world chips stand out clearly.
- Update the modal empty state (`HomeEntityPickerModal.tsx:263`): check `hasActiveFilter = Boolean(searchQuery.trim() || (category === "characters" && effectiveWorldFilter))`. When `hasActiveFilter` is `true`, display a filter-aware empty message and a `"Clear filters"` button instead of `"No characters created yet"` + `"Create First Character"`.

#### FR-3.2 `NewCampaignModal.tsx` (Step 2: Select Characters)
- Add optional `initialStep?: CampaignWizardStep` to `NewCampaignModalProps` (`useState<CampaignWizardStep>(initialStep ?? 1)`), preserving `1` as default for all existing callers while enabling direct Step 2 SSR testing.
- Build `selectableWorldMap` strictly from `selectableWorlds` (`worlds.filter((w) => !w.pending_deletion)`) so archived/deleted worlds never leak onto Step 2 badges or filter options.
- Add `charSearch` and `charWorldFilter` state (defaulting `charWorldFilter` to `""` / `All worlds`), and reset `charWorldFilter` to `""` inside `handleWorldChange` whenever the Step 1 world changes.
- Resolve `effectiveCharWorldFilter = resolveEffectiveWorldFilter(charWorldFilter, charWorldFilterOptions)` synchronously.
- Sort `selectableCharacters` via `prioritizeCharactersByWorld(selectableCharacters, selectedWorldId)` so characters tied to Step 1's chosen World Setting appear first, then filter via `filterCharactersWithWorld(..., { query: charSearch, worldFilter: effectiveCharWorldFilter, includeTagline: true })`.
- When `selectableCharacters.length > 0`, render a search (`"Search characters, tags, or worlds..."` + clear button) + `WorldFilterSelect` (`highlightedWorldId={selectedWorldId}`) toolbar above the Step 2 grid.
- Render clickable `<CharacterWorldBadge compact>` inside each Step 2 character card (`onToggle` calls `e.stopPropagation()` so checkbox selection is untouched).
- Keep `selectedCharIds` intact when characters are temporarily filtered out, keep the `selectedCharIds.length === 0` validation warning independent of active filters, and render a `"Clear filters"` empty state when `selectableCharacters.length > 0` and filtered results are empty.

#### FR-3.3 `ExportBundleModal.tsx` (Characters Section)
- Extend `filterCharacters` in `frontend/src/utils/importExportLogic.ts` backwards-compatibly:
  `filterCharacters(characters, query, worlds?, worldFilter?)` — when `worlds` and `worldFilter` are omitted, existing 2-arg callers continue to behave identically; when provided, delegates to `filterCharactersWithWorld` with `includeTagline: false` (matching `name`, `tags`, and associated `world.name`/slug while preserving existing export-search semantics).
- Add `charWorldFilter` state, compute `worldMap`, `charWorldFilterOptions`, and `effectiveCharWorldFilter = resolveEffectiveWorldFilter(charWorldFilter, charWorldFilterOptions)`.
- Mount `WorldFilterSelect` (`compact`) beside the Characters search bar (wrapping cleanly alongside `.ui-search-wrap--export` and `All` / `None` buttons), update search placeholder (`L499`) to `"Search name, tag, or world..."`, and update `All` / `None` `title` attributes (`L518, L526`) to check `Boolean(charSearch.trim() || effectiveCharWorldFilter)`.
- Pass `worlds` and `effectiveCharWorldFilter` into `filterCharacters(characters, charSearch, worlds, effectiveCharWorldFilter)`.
- Update character card content wrapper (`L568`) to `flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 3` (and raise the grid container `maxHeight` from `140` to `190` px so badges + tags/tagline fit cleanly), rendering clickable `<CharacterWorldBadge compact>` alongside existing `#tags` / `tagline` text; keep `All` / `None` operating on `visibleChars` while preserving hidden selections in `selectedCharIds`.
- Update the empty state (`L585`) so an active `effectiveCharWorldFilter` with empty `charSearch` shows a clear filter-aware message + `"Clear filters"` button instead of `No characters matching ""`.

#### FR-3.4 `App.tsx` Client State Sync on World Deletion
- In `frontend/src/App.tsx:899-905` (`handleConfirmDelete` for `deleteTarget.kind === "world"`), fetch both `api.listWorlds()` and `api.listCharacters()` in parallel and update both `setWorlds(updatedWorlds)` and `setCharacters(updatedChars)` (matching `WorldInspectorModal` `onSaved` and `handleConfirmSeedUpdate`), preventing stale `world_id` references in client state after world deletion.

---

## 5. Visual, Accessibility & Responsive Requirements
- **Color & Icon Distinction:** Associated world badges use `--cyan-bg` / `--cyan-border` / `--cyan-fg` (`--cyan-bg-hover` on hover, stronger `--cyan-bg-hover` + `--accent-cyan` border when `aria-pressed="true"`), paired with `<Globe size={11} />`, visually separated from neutral `.tag-chip` regular tags.
- **Zero `!important` & CSS Audit Compliance:** Follow `frontend/AGENTS.md` and `npm --prefix frontend run css:audit` rules: add styles to `02-primitives.css`, `10-home.css`, and `15-responsive.css` without `!important`, and ensure every CSS class declared in `styles/*.css` is directly referenced in production TS/TSX (no unused modifier classes).
- **Responsive Layout (`<= 620px`) & iOS Zoom Guard:** Search bar and `WorldFilterSelect` wrap/stack cleanly (`flex-wrap: wrap` / `100%` width under `@media (max-width: 620px)` in `15-responsive.css`), `.world-filter-select` is included in the mobile `font-size: 16px` zoom-prevention rule (`15-responsive.css:457`), and `.character-world-badge-label` truncates with `text-overflow: ellipsis` + `max-width`.
- **Accessibility:** World filter `<select>` has an explicit `aria-label`; clickable world badges are native `<button type="button">` elements with `aria-pressed={active}` and descriptive `title` / `aria-label`.

---

## 6. Acceptance Criteria
1. Characters with a valid `world_id` display a cyan `[Globe] World Name` badge in `HomeEntityPickerModal`, `NewCampaignModal` Step 2, and `ExportBundleModal` (even when `char.tags` is empty `[]`); standalone or `pending_deletion`-linked characters do not.
2. Regular `#tag` chips in `HomeEntityPickerModal` render with proper `.tag-chip` pill styling, stay display-only, and up to 4 regular tags still appear alongside the world badge.
3. Selecting a world (or `Standalone`) in the World filter dropdown or clicking a character's `[Globe] World Name` badge filters the character list by `world_id` and composes with the search query via AND logic across all three surfaces.
4. Typing either `"The Green Lie"` or `"the-green-lie"` (or `"#the-green-lie"`) into the character search bar matches characters associated with `"The Green Lie"`, including Unicode world names.
5. Renaming or CoW-forking a world updates the badge and dropdown label automatically on all character lists; deleting a world refreshes `characters` and drops the deleted world badge/option without leaving an empty dead-end filter.
6. In `NewCampaignModal` Step 2, characters belonging to Step 1's selected world appear first while the default filter remains `"All worlds"`, and switching Step 1's world resets any stale Step 2 world filter.
7. All checks pass: `npm --prefix frontend run arch:check`, `npm --prefix frontend run css:audit`, `npm --prefix frontend run build`, `npm --prefix frontend test`, and `backend/.venv/bin/python scripts/generate_arch_docs.py --check`.
