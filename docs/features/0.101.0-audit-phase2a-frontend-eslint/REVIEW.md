---
feature: audit-phase2a-frontend-eslint
target_version: 0.101.0
epic: engineering-hardening-and-guardrails
github_issue: 16
document_type: review
status: completed
last_updated: 2026-12-08
---

# Engineering & Adversarial Review Notes
## Phase 2A: Frontend ESLint & React Hooks Safety (`F2`)

- **Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)
- **GitHub Issue:** [#16](https://github.com/diegolima/CyberCantina/issues/16)

---

## Key Risks & Mitigations

1. **`eslint-plugin-react-hooks` v7 React Compiler Presets & Override Order:**
   - *Risk:* `eslint-plugin-react-hooks` `^7.1.1` bundles React 19 Compiler rules in `recommended` / `recommended-latest` (such as `set-state-in-effect` and `refs`), producing false positives on React 18 ref/effect patterns; additionally, putting override rules *before* `...tseslint.configs.recommended` lets preset defaults re-enable `no-unused-vars` / `no-explicit-any`.
   - *Mitigation:* Register `react-hooks` explicitly in `frontend/eslint.config.mjs` with **only** `"react-hooks/rules-of-hooks": "error"` and `"react-hooks/exhaustive-deps": "error"`, place the overrides object **after** `@eslint/js` and `...tseslint.configs.recommended`, and wire `languageOptions: { ecmaVersion: 2022, globals: globals.browser }`.

2. **Playwright `use()` Fixture Colliding with `react-hooks/rules-of-hooks`:**
   - *Risk:* Playwright fixtures in `frontend/e2e/` pass a `use()` callback into non-component helpers, triggering false-positive `react-hooks/rules-of-hooks` failures if linted with React rules.
   - *Mitigation:* Scope ESLint strictly to `src/**/*.{ts,tsx}` and ignore `e2e/**` (plus `dist/**`, `node_modules/**`, `playwright-report/**`, `test-results/**`, `public/**`), with `"lint": "eslint --max-warnings=0 src"`.

3. **Zero-Headroom Code-Budget Baselines Across All 30 Grandfathered Frontend Files:**
   - *Risk:* Following Phase 1 (`--ratchet`), **all `30` grandfathered frontend files** in `scripts/code_budget_baseline.json` sit at `0` lines of headroom (notably `StoryChaptersTab.tsx` at `918/918` LOC and `CampaignCharacterInventoryTab.tsx` at `813/813` LOC). Even `+1` net line in any grandfathered file breaks `--check-clean-caps`; conversely, shrinking a baseline file to `<= 800` LOC causes `--check-clean-caps` to fail until removed via `--ratchet`.
   - *Mitigation:* Keep modifications in grandfathered files net `<= 0` LOC (extracting pure helpers into sibling modules such as `chapterHelpers.ts` when needed), and run `scripts/check_code_budgets.py --check-clean-caps` after Stages 2, 3, and 4 (running `--ratchet` first if any baseline file drops `<= 800` LOC).

4. **Startup Infinite Loops, `React.StrictMode` Double-Mount & Missing Reset Edge Cases:**
   - *Risk:*
     - Memoizing `loadWorkspaceData` / `bootstrapSession` in `useAppAuthAndBootstrap.ts` would change `bootstrapSession` identity whenever `worlds`/`characters` update, re-triggering the mount `useEffect` in an infinite bootstrap loop.
     - Adding a `hasBootstrappedRef` one-shot guard in `ProvidersContext.tsx` would break `React.StrictMode` dev double-mount (`main.tsx:7` aborts mount 1 cleanly, so mount 2 must still run `refresh()` -> `probeAll()`).
     - Depending on `slashAutocomplete.items` in `useComposerSlashAndMentions.ts` would churn whenever cursor movement recomputes `slashAutocomplete` even if the first enabled item did not change.
     - Omitting `lastAppliedInitialIdRef.current = null` reset when `initialExpandedItemId` clears (`"id-1" -> null -> "id-1"`) in `CampaignCharacterInventoryTab.tsx` would break subsequent deep-link re-opens.
   - *Mitigation:* Use a latest-callback ref (`runBootstrapRef`) for `bootstrapSession` (explicitly no memoization chain on `worlds`/`characters`), use a latest-callback ref (`{ refresh, probeAll }`) without any `hasBootstrappedRef` in `ProvidersContext.tsx`, derive primitive `firstEnabledSlashIndex` via `useMemo` in `useComposerSlashAndMentions.ts`, reset `lastAppliedInitialIdRef` when `!initialExpandedItemId` with memoized `populateItemEditor` (`[worldArtifactNodes]`) in `CampaignCharacterInventoryTab.tsx`, and use `latestRefs` + existing dedup refs (`autoProbedKeysRef`) in `useChatStageEffects.ts` and `useModelConfigWizard.ts`.

5. **`StoryChaptersTab.tsx:199` Over-Resetting `initialIsEditing`, Active Edits, or Open Regen/Boundary Panels:**
   - *Risk:* Naively depending on `[selectedChapter, bundle.active_branch_turns]` in the existing effect would wipe `initialIsEditing` / `initialShowUnsavedBanner` on mount (`prevChapterIdRef` at line `169` specifically guards this), close `showRegenPanel` / `showBoundaryTools` during `handleApplyBoundary` or branch updates, or overwrite user-typed `regenSteering` on unrelated bundle renders.
   - *Mitigation:* Preserve the `prevChapterIdRef` mount guard, isolate chapter-switch UI resets (`selectedChapter?.id` changes / `null`) from primitive regen-metadata sync (`id`, `pov_mode`, `length_preset`, `steering_note`) and boundary/split sync (`id`, `start_turn_id`, `end_turn_id`, `bundle.active_branch_turns`), and extract pure transition helpers to `chapterHelpers.ts`.

6. **Node-Only Vitest Effect Untestability:**
   - *Risk:* `frontend/package.json` intentionally omits `jsdom` and `@testing-library/react`; `ReactDOMServer.renderToStaticMarkup` does not execute `useEffect`, so testing hook state transitions only via `renderToStaticMarkup` cannot verify `StoryChaptersTab` or `CampaignCharacterInventoryTab` synchronization logic.
   - *Mitigation:* Extract pure state-transition helpers (`chapterHelpers.ts` for chapters, pure selection/draft helper for inventory) and assert all edge cases directly in Vitest (`campaignChapters.test.tsx` + inventory helper tests).

7. **Clean-Room `tsc`, `@types/node` Leakage, `typecheck:e2e`, Architecture Docs & Docker `npm ci`:**
   - *Risk:* Installing ESLint/TS devDependencies could introduce `@types/node` into `frontend/node_modules/@types`, breaking clean-room vs. local `tsc` parity, or omit CI checks (`typecheck:e2e`, `generate_arch_docs.py --check` if new files are added).
   - *Mitigation:* Inspect `frontend/node_modules/@types` after `npm install`, run `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)` and `npm --prefix frontend run typecheck:e2e`, and regenerate + `--check` `docs/architecture/` if any new TS/test module is added.

8. **Hidden Violations Surfacing Across 445 TS/TSX Modules:**
   - *Risk:* First-ever `eslint` run across `frontend/src` may surface pre-existing correctness issues (`no-case-declarations`, `no-useless-escape`, `prefer-const`, conditional hook calls, etc.).
   - *Mitigation:* Run Stage 1's initial lint run purely as a diagnostic inventory (expecting non-zero exit), resolve all genuine issues in Stage 3 without adding `react-hooks/exhaustive-deps` disables or stylistic churn, and verify `0` errors / `0` warnings at exit.
