---
feature: character-world-badges-and-filtering
target_version: 0.69.0
document_type: plan
status: completed
last_updated: 2026-12-02
---

# Implementation Plan — Associated World Badges & World Filtering on Character Lists

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/character-world-badges-and-filtering` (`feat/character-world-badges-and-filtering`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

## Stage 1: Pure World-Filter Helpers & Backwards-Compatible Export Filtering
- [x] Create `frontend/src/utils/characterWorldFilter.ts` (leaf `../types` imports only, compliant with `frontend/.dependency-cruiser.cjs`):
  - Export `STANDALONE_WORLD_FILTER = "__standalone__"` and `CharacterWorldFilterValue = string`
  - Export `normalizeWorldSearchSlug(name: string): string` using exact Unicode-safe normalization (`name.trim().toLowerCase().replace(/\s+/g, "-").replace(/-+/g, "-").replace(/^-+|-+$/g, "")`)
  - Export `buildWorldMap(worlds: readonly WorldRecord[]): Map<string, WorldRecord>`
  - Export `buildCharacterWorldFilterOptions(characters, worldMap, preferredWorldId?)` returning `{ hasAnyWorldAssociation, worlds, standaloneCount }` (`count >= 1` worlds only; puts `preferredWorldId` first when present, then sorts remaining worlds case-insensitively by `name` with `id` tie-breaker)
  - Export `resolveEffectiveWorldFilter(worldFilter, options): CharacterWorldFilterValue` synchronously dropping stale/deleted `world.id`s or `STANDALONE_WORLD_FILTER` when `standaloneCount === 0`
  - Export `matchesCharacterWorldSearch(world, rawQuery)` matching both raw `world.name` and `normalizeWorldSearchSlug(world.name)` (stripping optional leading `#`)
  - Export `filterCharactersWithWorld(characters, worldMap, { query, worldFilter, includeTagline })` composing `worldFilter` and text search (`name`, optional `tagline`, `tags` with `#` stripped, and `matchesCharacterWorldSearch`) with AND logic
  - Export `prioritizeCharactersByWorld(characters, preferredWorldId)` for non-mutating stable partition placing Step 1's `selectedWorldId` characters first
- [x] Extend `filterCharacters` in `frontend/src/utils/importExportLogic.ts`:
  - Signature `filterCharacters(characters, query, worlds?, worldFilter?)`: keeps 2-arg callers unchanged and delegates to `filterCharactersWithWorld` with `includeTagline: false` when `worlds` or `worldFilter` are supplied

## Stage 2: Shared UI Primitives & Modular CSS
- [x] Create `frontend/src/components/shared/CharacterWorldBadge.tsx`:
  - Native `<button type="button">` displaying `<Globe size={11} />` + `<span className="character-world-badge-label">{worldName}</span>`
  - Props: `worldId`, `worldName`, `active?`, `compact?`, `onToggle?`
  - Sets `aria-pressed={active}`, `aria-label`, and `title`; calls `e.stopPropagation()` inside `onClick` before invoking `onToggle?.(worldId)`
- [x] Create `frontend/src/components/shared/WorldFilterSelect.tsx`:
  - Renders `<select className="world-filter-select ..." aria-label="Filter characters by world">` when `options.hasAnyWorldAssociation` is `true` (returns `null` when `false`)
  - Props: `value`, `options`, `onChange`, `highlightedWorldId?`, `compact?`
  - Renders `All worlds`, `${name}${id === highlightedWorldId ? " (Selected)" : ""} (${count})`, and `Standalone (${standaloneCount})` when `standaloneCount > 0`
- [x] Add modular CSS (zero `!important`, zero unused classes so `css:audit` passes):
  - `frontend/src/styles/02-primitives.css`: self-contained `.character-filter-row`, `.world-filter-select` (and `.world-filter-select--compact` if emitted by `compact`), `.character-world-badge`, `.character-world-badge--compact`, `.character-world-badge.is-active`, `.character-world-badge-label` using `--cyan-*` semantic tokens from `00-tokens.css` (do NOT combine `.world-filter-select` with `.field-select`)
  - `frontend/src/styles/10-home.css`: define `.tag-chip` neutral pill styling (`--surface-glass-2`, `--border-subtle`, `--text-secondary`) so regular `#tag` chips in `HomeEntityPickerModal` contrast clearly with `.character-world-badge`
  - `frontend/src/styles/15-responsive.css`: include `.world-filter-select` in the `font-size: 16px` mobile iOS zoom-prevention rule (`L457`), stack/wrap `.character-filter-row` and `.world-filter-select` under `@media (max-width: 620px)`, and constrain `.character-world-badge-label` `max-width` on mobile

## Stage 3: Surface Integrations & World-Delete State Sync
- [x] Update `frontend/src/components/HomeEntityPickerModal.tsx`:
  - Add `worldFilter` state (`""` default), reset `worldFilter` to `""` on `category` change, compute `worldFilterOptions` and `effectiveWorldFilter = resolveEffectiveWorldFilter(worldFilter, worldFilterOptions)` synchronously
  - Mount `WorldFilterSelect` beside the Characters search bar inside `.character-filter-row` when `category === "characters"`
  - When `category === "characters"`, use placeholder `"Search characters, tags, or worlds..."` and show `.ui-search-clear` button when `searchQuery` is non-empty
  - Update `filteredItems` for `"characters"` to call `filterCharactersWithWorld(characters, worldMap, { query: searchQuery, worldFilter: effectiveWorldFilter, includeTagline: true })`
  - Update row chip container (`L390`) condition to `Boolean(associatedWorld || (char.tags && char.tags.length > 0))` so world-linked characters with `tags: []` still render `<CharacterWorldBadge>`, placing `<CharacterWorldBadge>` **before and outside** `char.tags.slice(0, 4)` and keeping `.tag-chip` regular tags display-only
  - Update empty state (`L263`) to check `hasActiveFilter = Boolean(searchQuery.trim() || (category === "characters" && effectiveWorldFilter))`, showing a filter-aware empty message + `"Clear filters"` button instead of `"No characters created yet"`
- [x] Update `frontend/src/components/NewCampaignModal.tsx` (Step 2: Select Characters):
  - Add optional `initialStep?: CampaignWizardStep` to `NewCampaignModalProps` (`useState<CampaignWizardStep>(initialStep ?? 1)`) for backwards-compatible direct Step 2 rendering in tests
  - Build `selectableWorldMap` strictly from `selectableWorlds` (`worlds.filter((w) => !w.pending_deletion)`) so archived worlds never leak onto Step 2 badges or options
  - Add `charSearch` and `charWorldFilter` state (`""` default), and reset `charWorldFilter` to `""` in `handleWorldChange` (`L367`)
  - Compute `charWorldFilterOptions = buildCharacterWorldFilterOptions(selectableCharacters, selectableWorldMap, selectedWorldId)` and `effectiveCharWorldFilter = resolveEffectiveWorldFilter(charWorldFilter, charWorldFilterOptions)` synchronously
  - Sort `selectableCharacters` via `prioritizeCharactersByWorld(selectableCharacters, selectedWorldId)` and filter via `filterCharactersWithWorld(..., { query: charSearch, worldFilter: effectiveCharWorldFilter, includeTagline: true })`
  - When `selectableCharacters.length > 0`, render `.character-filter-row` with search input (`"Search characters, tags, or worlds..."` + `.ui-search-clear`) + `<WorldFilterSelect compact highlightedWorldId={selectedWorldId} />`
  - Render clickable `<CharacterWorldBadge compact>` on each Step 2 character card (`stopPropagation()` inside badge keeps checkbox selection untouched), preserve `selectedCharIds` across filtering, keep the `selectedCharIds.length === 0` warning independent of active filter, and show a `"Clear filters"` empty state when filtered results are empty
- [x] Update `frontend/src/components/ExportBundleModal.tsx`:
  - Add `charWorldFilter` state, compute `worldMap`, `charWorldFilterOptions`, and `effectiveCharWorldFilter = resolveEffectiveWorldFilter(charWorldFilter, charWorldFilterOptions)` synchronously
  - Pass `worlds` and `effectiveCharWorldFilter` to `filterCharacters(characters, charSearch, worlds, effectiveCharWorldFilter)`
  - Mount `<WorldFilterSelect compact />` inside the Characters header filter group (`L493`, wrapping gracefully), update search placeholder (`L499`) to `"Search name, tag, or world..."`, and update `All` / `None` `title` checks (`L518, L526`) to use `Boolean(charSearch.trim() || effectiveCharWorldFilter)`
  - Update character card content wrapper (`L568`) to `flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 3` (and raise grid `maxHeight` from `140` to `190` px), rendering clickable `<CharacterWorldBadge compact>` alongside `#tags` / `tagline`
  - Update empty state (`L585`) so an active `effectiveCharWorldFilter` with empty `charSearch` shows a filter-aware message + `"Clear filters"` button instead of `No characters matching ""`
- [x] Update `frontend/src/App.tsx`:
  - In `handleConfirmDelete` (`deleteTarget.kind === "world"`, `L899-905`), fetch `api.listWorlds()` and `api.listCharacters()` in parallel and update both `setWorlds(updatedWorlds)` and `setCharacters(updatedChars)`

## Stage 4: Verification Matrix & Architecture Docs
- [x] Create `frontend/src/utils/__tests__/characterWorldFilter.test.ts` and extend `frontend/src/utils/__tests__/importExportLogic.test.ts`:
  - `normalizeWorldSearchSlug` test vectors (`"  The   Green  Lie  "` -> `"the-green-lie"`, `"Sector 7 - Lower"` -> `"sector-7-lower"`, `"  --Neo  Veridia--  "` -> `"neo-veridia"`, `"東京 サイバー"` -> `"東京-サイバー"`)
  - `buildCharacterWorldFilterOptions` (counts, 0-character exclusion, `hasAnyWorldAssociation: false`, `Standalone` count, dangling `world_id` counted as standalone, `preferredWorldId` sorted first, duplicate world names kept distinct by `id`)
  - `resolveEffectiveWorldFilter` (clears deleted/stale `world.id` and `STANDALONE_WORLD_FILTER` when `standaloneCount === 0`, preserves valid selections)
  - `filterCharactersWithWorld` (AND composition, `#`-prefixed query, slug search, `includeTagline` true vs false, world rename/repoint reflection)
  - `prioritizeCharactersByWorld` (non-mutating stable partition with Step 1 `selectedWorldId` first)
  - Backwards compatibility of 2-arg `filterCharacters` in `importExportLogic.test.ts` plus world-filter/world-name cases
- [x] Create `frontend/src/components/__tests__/characterWorldFilteringUi.test.tsx` (Node-only Vitest + `ReactDOMServer.renderToStaticMarkup` + direct handler verification):
  - `CharacterWorldBadge`: SSR assertions (`type="button"`, `aria-pressed`, `Globe` icon, world title), plus direct `onClick` handler verification confirming `stopPropagation()` is called before `onToggle(worldId)`
  - `HomeEntityPickerModal`: renders `[Globe] World Name` badge even when `char.tags` is `[]`, renders world badge outside `slice(0, 4)` when `char.tags` has 5+ items, omits badge for standalone characters, renders `WorldFilterSelect` only when ≥1 character has a world, and leaves regular `.tag-chip` tags non-interactive
  - `NewCampaignModal` (`initialStep={2}`): verifies Step 1 `selectedWorldId` characters sort before other characters, `pending_deletion: true` worlds do not appear on badges or dropdown options, `WorldFilterSelect` shows `(Selected)` on Step 1's world while defaulting to `"All worlds"`, and search + world badges render cleanly
  - `ExportBundleModal`: renders `WorldFilterSelect`, updated placeholder, and world badges on character cards
- [x] Run full frontend checks & regenerate architecture docs:
  - `npm --prefix frontend run arch:check`
  - `npm --prefix frontend run css:audit`
  - `npm --prefix frontend run build`
  - `npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Stage 5: Post-Implementation Audit Fixes & `../cybercantina-wiki` Updates
- [x] Implement post-implementation adversarial audit fixes (linear slug trimming in `normalizeWorldSearchSlug`, `!options.hasAnyWorldAssociation` guard in `resolveEffectiveWorldFilter`, `!w.pending_deletion` world filtering in `HomeEntityPickerModal` & `ExportBundleModal`, `Enter` submit guard & `.ui-search-wrap--export` `min-width` in `ExportBundleModal`, combined search+world empty-state messages, and regression tests)
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`:
  - Document the cyan world badge and World filter dropdown in the Home **Characters** browser and the Step 1 world prioritization + World filter in **New Campaign → Step 2**.
- [x] `../cybercantina-wiki/Authoring-Worlds-Characters-and-Personas.md`:
  - Note that setting **Home World Association** on a character surfaces a live-updating world badge and enables filtering across Home, New Campaign, and Export Bundle lists without modifying manual `#tags`.
- [x] `../cybercantina-wiki/Importing-and-Exporting.md`:
  - Document filtering characters by associated world (and `Standalone`) in **Export Bundle** before using `All` / `None` batch selection.
- [x] Verify wiki edits with `git -C ../cybercantina-wiki diff` at merge time.
