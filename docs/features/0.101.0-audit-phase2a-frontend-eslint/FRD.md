---
feature: audit-phase2a-frontend-eslint
target_version: 0.101.0
epic: engineering-hardening-and-guardrails
github_issue: 16
document_type: frd
status: completed
last_updated: 2026-12-08
---

# Feature Requirements Document (FRD)
## Phase 2A: Frontend ESLint & React Hooks Safety (`F2`)

**Status:** Completed (`0.101.0`)  
**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#16](https://github.com/diegolima/CyberCantina/issues/16)

---

## 1. Problem Statement

The frontend currently checks types (`tsc`), module layer boundaries (`depcruise` via `arch:check`), CSS tokens/classes/keyframes (`css:audit`), and mechanics catalog sync (`mechanics:check`), plus Vitest and Playwright smoke tests — **but has no ESLint runner**. As a result:
1. All `9` existing `react-hooks/exhaustive-deps` suppression comments across `frontend/src` are unverified by CI tooling, hiding a confirmed stale-form bug at `frontend/src/components/story/StoryChaptersTab.tsx:199` (where editing or regenerating the currently selected chapter leaves stale `regenPov`, `regenLength`, `regenSteering`, `boundaryEndTurnId`, and `splitAfterTurnId` state because the effect depends only on `selectedChapter?.id`).
2. Future React hook rule violations (`rules-of-hooks`), stale closures, unused suppressions, `@ts-*` directive escapes, and accidental correctness bugs can land in `frontend/src` undetected.

---

## 2. Inherited Epic Contracts

From [engineering-hardening-and-guardrails.md](../../epics/engineering-hardening-and-guardrails.md):
- **Correctness-Only ESLint v9:** Add correctness-focused ESLint (`react-hooks` + high-signal TypeScript bugs) with **zero Prettier or formatting-only rules** so `159k+` TS/TSX LOC is never churned for style.
- **Code-Budget Clean-Caps Contract:** Stay compliant with `scripts/check_code_budgets.py --check-clean-caps` (`<= 800 LOC` `.ts`/`.tsx`, zero net growth on all `30` grandfathered frontend files in `scripts/code_budget_baseline.json`, and run `--ratchet` if any baseline entry drops `<= 800` LOC).
- **Clean-Room TypeScript & Node-Only Vitest:** Keep `npx tsc --typeRoots ./node_modules/@types --noEmit` and `npm --prefix frontend run typecheck:e2e` passing cleanly without `@types/node` leakage or static `node:*` imports inside `frontend/src/**`. Because Vitest runs in Node without `jsdom`/`@testing-library/react`, hook state transitions must be extracted into pure helpers for direct unit testing rather than relying solely on `renderToStaticMarkup`.

---

## 3. Requirements & Acceptance Criteria

### A. Correctness-Only ESLint v9 Flat Config (`frontend/eslint.config.mjs`) & Script
- Add devDependencies to `frontend/package.json` compatible with Node `22` (Docker/CI) and `typescript: ^5.4.5`:
  - `eslint` (`^9.39.5`)
  - `@eslint/js` (`^9.39.5`)
  - `typescript-eslint` (`^8.75.0`)
  - `eslint-plugin-react-hooks` (`^7.1.1`)
  - `globals` (`^17.15.0`)
- Create `frontend/eslint.config.mjs` using ESLint v9 flat config:
  - Scope linting to `src/**/*.{ts,tsx}` and ignore `dist/**`, `node_modules/**`, `playwright-report/**`, `test-results/**`, `public/**`, and `e2e/**`. (Playwright fixture callbacks use a `use()` parameter that triggers false positives under `react-hooks/rules-of-hooks`, so React hooks rules must not apply to `e2e/**`.)
  - Set `linterOptions: { reportUnusedDisableDirectives: "error" }`.
  - Compose `@eslint/js` `configs.recommended` + `...tseslint.configs.recommended` (non-type-checked), followed **afterward** by our override block configuring `languageOptions: { ecmaVersion: 2022, globals: globals.browser }`, explicit `react-hooks` plugin registration enabling **only**:
    - `"react-hooks/rules-of-hooks": "error"`
    - `"react-hooks/exhaustive-deps": "error"`
    (Explicitly do **not** spread `eslint-plugin-react-hooks` v7 React 19 Compiler presets, which produce false positives on React 18 patterns.)
  - Apply focused correctness overrides (ordered after `...tseslint.configs.recommended` so overrides take effect):
    - `"@typescript-eslint/no-explicit-any": "off"` (`127` existing occurrences across `41` files; out of scope for Phase 2A).
    - `"@typescript-eslint/no-unused-vars": "off"` (already enforced authoritatively by `tsconfig.json` `noUnusedLocals` and `noUnusedParameters`).
    - `"@typescript-eslint/ban-ts-comment": "error"` (`0` current occurrences).
    - `"no-empty": ["error", { "allowEmptyCatch": true }]`.
    - Zero Prettier or stylistic/formatting rules.
- Add `"lint": "eslint --max-warnings=0 src"` to `frontend/package.json` scripts.

### B. Audit & Resolution of All 9 `react-hooks/exhaustive-deps` Suppressions
Resolve all `9` existing `react-hooks/exhaustive-deps` suppressions across `7` files so **0** `react-hooks/exhaustive-deps` disable comments remain in `frontend/src`:

1. **`frontend/src/components/story/StoryChaptersTab.tsx:199` (*Confirmed Bug*)**
   - Preserve the existing `prevChapterIdRef` mount guard (`useRef(selectedChapter?.id ?? null)`) so `initialIsEditing` / `initialShowUnsavedBanner` are not wiped on initial mount.
   - Separate three responsibilities cleanly via pure helpers extracted to `frontend/src/components/story/chapterHelpers.ts`:
     1. *Chapter-switch reset* (when `selectedChapter?.id` changes or becomes `null`): reset `isEditing`, `showMetaFields`, `savedJustNow`, `pendingExitAction`, `showRegenPanel`, `confirmOverwriteEdits`, `confirmReopen`, and `regenRouteOverride`.
     2. *Regen-metadata sync* (keyed on primitive fields `[selectedChapter?.id, selectedChapter?.pov_mode, selectedChapter?.length_preset, selectedChapter?.steering_note]`): refresh `regenPov`, `regenLength`, `regenSteering`, and `regenRouteOverride("auto")` only when chapter identity or persisted regen metadata actually changes — never overwriting user-typed `regenSteering`/options on unrelated bundle object updates or closing open regen/boundary panels on in-place edits (`handleApplyBoundary`, chapter save).
     3. *Boundary/split sync* (keyed on `[selectedChapter?.id, selectedChapter?.start_turn_id, selectedChapter?.end_turn_id, bundle.active_branch_turns]`): update `boundaryEndTurnId` to `selectedChapter.end_turn_id` and compute `splitAfterTurnId` via a pure helper (`resolveNextSplitAfterTurnId`, preserving the current `splitAfterTurnId` if still eligible within the same chapter and falling back to `splitOpts[0]?.id ?? ""`).
   - Add Vitest unit tests in `frontend/src/components/__tests__/campaignChapters.test.tsx` asserting the extracted pure helpers directly (Node-only Vitest does not execute `useEffect`), covering chapter switch, in-place chapter regeneration/metadata update, and `active_branch_turns` updates.
2. **`frontend/src/hooks/useAppAuthAndBootstrap.ts:326`**
   - Replace the stale closure in `bootstrapSession = useCallback(..., [])` with a latest-callback ref (`runBootstrapRef.current = async () => { ... }`; `bootstrapSession = useCallback(() => runBootstrapRef.current(), [])`) so `bootstrapSession` retains permanently stable identity (preventing startup infinite loops from `loadCampaignBundle` depending on `worlds`/`characters` while `loadWorkspaceData` sets them) and manual retries always execute the freshest closure.
3. **`frontend/src/components/providers/ProvidersContext.tsx:254`**
   - Hold `{ refresh, probeAll }` in a latest-callback ref invoked from `useEffect(..., [])` so unmount `AbortController` cleanup and `React.StrictMode` dev double-mount remounting cleanly re-run `refresh()` -> `probeAll()` without `eslint-disable` (explicitly do **not** add a `hasBootstrappedRef` one-shot guard that would break `StrictMode` remounts).
4. **`frontend/src/components/chat/hooks/useComposerSlashAndMentions.ts:182`**
   - Derive a primitive `firstEnabledSlashIndex = useMemo(() => (slashAutocomplete?.items?.length ? findFirstEnabledIndex(slashAutocomplete.items) : 0), [slashAutocomplete])` and pass complete dependencies (`[slashPickerOpen, firstEnabledSlashIndex, slashPickerStage, slashAutocomplete?.query, slashAvailabilityContext]`) so cursor movement without enabled-item changes does not re-run the selection reset.
5. **`frontend/src/components/chat/hooks/useChatStageEffects.ts:319`**
   - Mirror the latest `bundle.active_branch_turns` and `bundle.chapters` in a ref read inside the `scrollTargetTurn` effect and declare complete dependencies so unrelated bundle updates never re-trigger scrolling or turn highlighting.
6. **`frontend/src/components/chat/hooks/useChatStageEffects.ts:347`**
   - Mirror `resetMagicWand` in a latest-callback ref, track the `(bundle.campaign.id, lastBranchTurn?.id)` transition cleanly, and declare all referenced setters/refs in deps.
7. **`frontend/src/components/providers/wizard/useModelConfigWizard.ts:326`**
   - Include complete dependencies (`matchingExistingLocal` and `useCallback`/ref-backed `handleRecheckExistingLocal`) in the local auto-probe `useEffect`, relying on `autoProbedKeysRef` deduplication (`local:${id}:${version}`) to probe at most once per version.
8. **`frontend/src/components/providers/wizard/useModelConfigWizard.ts:342`**
   - Apply the same pattern for `matchingExistingCloud` and `handleRecheckExistingCloud`.
9. **`frontend/src/components/world/codexCharacter/CampaignCharacterInventoryTab.tsx:94`**
   - Track `lastAppliedInitialIdRef`, explicitly clearing `lastAppliedInitialIdRef.current = null` whenever `!initialExpandedItemId` (so `"id-1" -> null -> "id-1"` re-opens cleanly), memoize `populateItemEditor` (with `[worldArtifactNodes]` or extract pure `buildItemEditDraft`), include `[initialExpandedItemId, allItems, populateItemEditor]` in deps, keep `CampaignCharacterInventoryTab.tsx <= 813` LOC, and add Node-safe Vitest tests for the pure selection/draft helper.

### C. Clean Sweep & CI Integration
- Fix all remaining genuine correctness lint violations across `frontend/src` until `npm --prefix frontend run lint` exits `0` with `0` errors and `0` warnings.
- Wire `npm --prefix frontend run lint` into `.github/workflows/ci.yml` (`Frontend Build & Tests` job, prepended to line 58).
- Update `AGENTS.md` required frontend verification checks to include `npm --prefix frontend run lint`.
- Record planned `../cybercantina-wiki/Developer-Guide-and-Roadmap.md` documentation update in `PLAN.md` for merge time.

### D. Explicit Out of Scope
- Prettier or formatting/stylistic ESLint rules.
- Burning down `@typescript-eslint/no-explicit-any` (`127` occurrences across `41` files).
- Type-aware ESLint (`recommendedTypeChecked` / `strictTypeChecked`).
- React 19 Compiler lint rules (`react-hooks/refs`, `react-hooks/set-state-in-effect`, `react-hooks/immutability`, etc.).
- Backend `pyright` or expanded `ruff` rules (Phase 2C, Issue `#18`).
