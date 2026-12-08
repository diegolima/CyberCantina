---
feature: audit-phase2a-frontend-eslint
target_version: 0.101.0
epic: engineering-hardening-and-guardrails
github_issue: 16
document_type: plan
status: completed
last_updated: 2026-12-08
---

# Implementation Plan
## Phase 2A: Frontend ESLint & React Hooks Safety (`F2`)

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#16](https://github.com/diegolima/CyberCantina/issues/16)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/audit-phase2a-frontend-eslint` (`feat/audit-phase2a-frontend-eslint`)
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md` (updated after adversarial pre-implementation audit)
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: ESLint v9 Flat Config & Diagnostic Inventory
- [x] Install devDependencies in `frontend/` (`eslint@^9.39.5`, `@eslint/js@^9.39.5`, `typescript-eslint@^8.75.0`, `eslint-plugin-react-hooks@^7.1.1`, `globals@^17.15.0`) updating `package.json` and `package-lock.json`; verify `frontend/node_modules/@types` did **not** gain `@types/node`.
- [x] Create `frontend/eslint.config.mjs`:
  - `ignores: ["dist/**", "node_modules/**", "playwright-report/**", "test-results/**", "public/**", "e2e/**"]`
  - `linterOptions: { reportUnusedDisableDirectives: "error" }`
  - `js.configs.recommended`, `...tseslint.configs.recommended`, then **afterward** a scoped `files: ["src/**/*.{ts,tsx}"]` override block configuring `languageOptions: { ecmaVersion: 2022, globals: globals.browser }`, explicit `plugins: { "react-hooks": reactHooks }`, `"react-hooks/rules-of-hooks": "error"`, `"react-hooks/exhaustive-deps": "error"`, `"@typescript-eslint/no-explicit-any": "off"`, `"@typescript-eslint/no-unused-vars": "off"`, `"@typescript-eslint/ban-ts-comment": "error"`, and `"no-empty": ["error", { "allowEmptyCatch": true }]`.
- [x] Add `"lint": "eslint --max-warnings=0 src"` to `frontend/package.json`.
- [x] **Diagnostic Inventory (expected non-zero exit):** Run `npm --prefix frontend run lint` across `frontend/src` to record all pre-existing errors/warnings before fixing.

---

## Stage 2: Resolve All 9 `exhaustive-deps` Suppressions & Fix `StoryChaptersTab.tsx:199`
- [x] `frontend/src/components/story/StoryChaptersTab.tsx:199` *(zero-headroom: keep `<= 918` LOC)*:
  - Preserve `prevChapterIdRef` mount guard (`initialIsEditing` / `initialShowUnsavedBanner`).
  - Extract pure state-transition helpers into `frontend/src/components/story/chapterHelpers.ts` (including `resolveNextSplitAfterTurnId`) and extract `useStoryChapterSync.ts` splitting effects into: (1) chapter-switch UI reset (`selectedChapter?.id`), (2) primitive regen-metadata sync (`id`, `pov_mode`, `length_preset`, `steering_note`), and (3) boundary/split sync (`id`, `start_turn_id`, `end_turn_id`, `bundle.active_branch_turns`).
  - Add direct unit tests for the extracted pure helpers in `frontend/src/components/__tests__/campaignChapters.test.tsx`.
- [x] `frontend/src/hooks/useAppAuthAndBootstrap.ts:326`: Refactor `bootstrapSession` with a latest-callback ref (`runBootstrapRef`) so `bootstrapSession` has permanently stable `[]` identity (no memoization chain on `worlds`/`characters`), preserving one-shot mount execution and fresh manual retries.
- [x] `frontend/src/components/providers/ProvidersContext.tsx:254`: Store `{ refresh, probeAll }` in a latest-callback ref called from `useEffect(..., [])` with unmount `AbortController` cleanup and **no** `hasBootstrappedRef` guard so `React.StrictMode` remounts cleanly.
- [x] `frontend/src/components/chat/hooks/useComposerSlashAndMentions.ts:182`: Derive primitive `firstEnabledSlashIndex` via `useMemo` and depend on `[slashPickerStage, slashPickerQuery, slashPickerOpen, slashAvailabilityContext, firstEnabledSlashIndex, setSlashSelectedIndex]` so cursor moves do not re-trigger resets.
- [x] `frontend/src/components/chat/hooks/useChatStageEffects.ts:319`: Store latest `bundle.active_branch_turns` / `bundle.chapters` in a ref read inside `scrollTargetTurn` effect and declare complete setter/ref deps.
- [x] `frontend/src/components/chat/hooks/useChatStageEffects.ts:347`: Mirror `resetMagicWand` in a latest-callback ref, track campaign/branch transition cleanly, and declare all setters/refs in deps.
- [x] `frontend/src/components/providers/wizard/useModelConfigWizard.ts:326` & `342`: Memoize local/cloud recheck handlers and include full deps alongside `autoProbedKeysRef` deduplication.
- [x] `frontend/src/components/world/codexCharacter/CampaignCharacterInventoryTab.tsx:94` *(zero-headroom: keep `<= 813` LOC)*: Extract pure helpers into `inventoryHelpers.ts`, memoize `populateItemEditor` with `[worldArtifactNodes]`, clear `lastAppliedInitialIdRef.current = null` when `!initialExpandedItemId`, declare `[initialExpandedItemId, allItems, populateItemEditor]`, and add Vitest unit assertions in `campaignInventoryHelpers.test.ts`.
- [x] Run `backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps` after Stage 2 edits.

---

## Stage 3: Triage & Fix Remaining `frontend/src` Lint Violations
- [x] Fix all remaining correctness violations reported by `npm --prefix frontend run lint` across `frontend/src` while respecting zero-headroom budgets on all `30` grandfathered frontend files (no new `react-hooks/exhaustive-deps` disables; no stylistic churn).
- [x] Verify `rg "eslint-disable" frontend/src` returns `0` matches and `npm --prefix frontend run lint` exits `0` with `0` errors / `0` warnings.
- [x] Run `backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps`.

---

## Stage 4: CI Integration, Full Verification & Planned Wiki Updates
- [x] Prepend `npm --prefix frontend run lint &&` to the check command on line 58 of `.github/workflows/ci.yml` (`Frontend Build & Tests` job, updating its step name) and add `npm --prefix frontend run lint` to the required frontend checks in `AGENTS.md`.
- [x] Verify `frontend/node_modules/@types` contains no `@types/node` package and run all frontend checks:
  - `npm --prefix frontend run lint`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
  - `npm --prefix frontend run typecheck:e2e`
  - `npm --prefix frontend run mechanics:check`
  - `npm --prefix frontend run arch:check`
  - `npm --prefix frontend run css:audit`
  - `npm --prefix frontend run build`
  - `npm --prefix frontend test`
- [x] Regenerate and verify architecture docs + code budgets:
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps`
- [x] **Planned `../cybercantina-wiki` update (apply at merge time):**
  - `Developer-Guide-and-Roadmap.md`: Document `npm --prefix frontend run lint` (correctness-only ESLint v9 flat config + React Hooks rules) in the frontend CI & verification checklist.
