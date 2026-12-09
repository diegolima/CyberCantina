---
feature: audit-phase3c-css-layers-and-splits
target_version: 0.107.0
epic: engineering-hardening-and-guardrails
github_issue: 22
document_type: plan
status: completed
last_updated: 2026-12-09
---

# Implementation Plan
## Phase 3C: CSS Cascade Layers & Oversized Partial Splits (`F7`)

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#22](https://github.com/diegolima/CyberCantina/issues/22)

---

## Stage 0: Worktree & Feature Package Gate
- [x] Create isolated worktree `.worktrees/audit-phase3c-css-layers-and-splits` (`feat/audit-phase3c-css-layers-and-splits`).
- [x] Author `FRD.md`, `REVIEW.md`, `PLAN.md`, and `ARCHITECTURE.md`.
- [x] **STOP:** Obtain explicit user approval before modifying production code.

---

## Stage 1: Split Oversized CSS Partials (`<= 900` LOC) & Write Atomic `@layer` Manifest
Split the `13` partials over `900` LOC, decompress `05b-gm-talk-drawer.css`, and rewrite `frontend/src/styles.css` atomically inside `.worktrees/audit-phase3c-css-layers-and-splits/frontend/src/` (keeping every intermediate state valid without broken `@import` paths):
- [x] Split `04a-chat-stage-and-arrival.css` (`lines 1–591` / `592–end`) -> `04a-chat-stage-and-turns.css` + `04e-arrival-and-pass-time.css` (delete old `04a-chat-stage-and-arrival.css`).
- [x] Split `04b-choices-cognition-and-dice.css` (`lines 1–531` / `532–end`) -> keep `04b-choices-cognition-and-dice.css` + extract `04f-agent-pills-and-telemetry.css`.
- [x] Split `04c-whispers-telemetry-and-routing.css` (`lines 1–747` / `748–end`) -> `04c-whispers-and-context-health.css` + `04g-turn-routing-popover.css` (delete old `04c-whispers-telemetry-and-routing.css`).
- [x] Split `05a-composer-mentions-and-slash.css` (`lines 1–454` / `455–end`) -> `05a-composer-and-wand.css` + `05d-mentions-and-slash.css` (delete old `05a-composer-mentions-and-slash.css`).
- [x] Move `.gm-mention-popover*` (`lines 753–895`) from `05b-gm-talk-drawer.css` into `05c-gm-proposals-and-routing.css`, and add explicit `:hover:not(:disabled)` rules to `.btn.gm-try-at-btn` and `.btn.gm-clear-btn--confirm` in `05b-gm-talk-drawer.css` (Traps 2 & 3).
- [x] Split `07b-guards-seed-and-add-character.css` (`lines 1–661` / `662–end`) -> keep `07b-guards-seed-and-add-character.css` + extract `07c-save-world-from-campaign.css`.
- [x] Split `09a-providers-and-model-deck.css` (`lines 1–458` / `459–end`) -> `09a-providers-deck.css` + `09e-model-deck-and-pickers.css` (delete old `09a-providers-and-model-deck.css`).
- [x] Split `09c-model-config-wizard.css` (`lines 1–535` / `536–end`) -> keep `09c-model-config-wizard.css` + extract `09f-model-wizard-reuse-and-pull.css`.
- [x] Split `11a-prompt-presets.css` (`lines 1–625` / `626–end`) -> keep `11a-prompt-presets.css` + extract `11c-admin-comms-banner.css`.
- [x] Split `13a-parties-and-map-controls.css` (`lines 1–549` / `550–end`) -> `13a-parties-and-map-search.css` + `13e-map-canvas-controls.css` (delete old `13a-parties-and-map-controls.css`).
- [x] Split `13b-spatial-consistency-and-routines.css` (`lines 1–410` / `411–end`) -> `13b-spatial-consistency.css` + `13f-clock-routines.css` (delete old `13b-spatial-consistency-and-routines.css`).
- [x] Split `14a-branch-graph-and-bookmarks.css` (`lines 1–439` / `440–end`) -> `14a-story-and-branch-graph.css` + `14c-bookmarks-and-major-events.css` (delete old `14a-branch-graph-and-bookmarks.css`).
- [x] Split `14b-campaign-chapters.css` (`lines 1–389` / `390–end`) -> keep `14b-campaign-chapters.css` + extract `14d-chapter-markdown-and-editor.css`.
- [x] Split `15-responsive.css` (`lines 1–546` / `547–end`) -> `15a-responsive-shell-and-mobile.css` + `15b-responsive-phone-and-a11y.css` (delete old `15-responsive.css`).
- [x] Rewrite `frontend/src/styles.css` starting with `@layer tokens, base, primitives, features, responsive;` and importing all `45` partials in exact monotonic order (`00-tokens.css` `layer(tokens)`, `01-base-and-shell.css` `layer(base)`, `02-primitives.css` `layer(primitives)`, `03-sidebar.css` through `14d-chapter-markdown-and-editor.css` `layer(features)`, `15a-responsive-shell-and-mobile.css` and `15b-responsive-phone-and-a11y.css` `layer(responsive)` — Traps 1, 4, 5).

---

## Stage 2: Upgrade `audit-css.mjs` With Pure Manifest & Layer Enforcement
- [x] Update `frontend/scripts/audit-css.mjs` (Trap 8) to export `validateStylesheetManifest(manifestCss, styleFilesOnDisk)` (returning `{ errors, imports, layers }`), guard CLI `main()` behind `if (process.argv[1] && path.resolve(process.argv[1]) === __filename)`, and enforce:
  1. Initial `@layer tokens, base, primitives, features, responsive;` statement precedes `@import`s in `styles.css`.
  2. Zero top-level style rules directly in `styles.css`.
  3. Every `@import` declares a valid `layer(...)` in non-decreasing layer order, with `responsive` strictly last.
  4. Zero orphan `.css` partial files exist under `frontend/src/styles/` unimported by `styles.css`.

---

## Stage 3: Tighten Budget Cap (`900` LOC) & Update Agent Docs
- [x] Update `css_file_loc` from `1200` to `900` in `scripts/check_code_budgets.py`, `scripts/code_budget_baseline.json`, and `backend/tests/test_code_budgets.py` (Trap 7).
- [x] Update `frontend/AGENTS.md` (Section 5) and `AGENTS.md` to reference `@layer` manifest ordering, `<= 900` LOC CSS partial cap, and `15a`/`15b` responsive partials.

---

## Stage 4: Update & Expand CSS Contract Tests
- [x] Update `frontend/src/components/__tests__/modalsCodexAndStylesDecomposition.test.tsx`:
  - Match `@import "./styles/([^"]+)"\s+layer\(([^)]+)\);` and assert the exact `45`-partial list and layer sequence (`tokens`, `base`, `primitives`, `features`, `responsive`), with `responsive` (`15a`, `15b`) strictly last.
  - Assert both the legacy `9` monoliths and the `8` renamed pre-split partials (`04a-chat-stage-and-arrival.css`, `04c-whispers-telemetry-and-routing.css`, `05a-composer-mentions-and-slash.css`, `09a-providers-and-model-deck.css`, `13a-parties-and-map-controls.css`, `13b-spatial-consistency-and-routines.css`, `14a-branch-graph-and-bookmarks.css`, `15-responsive.css`) are absent from `styles/`.
  - Assert every partial is `<= 900` LOC using `.replace(/\r?\n$/, "").split(/\r?\n/).length` (Trap 7).
  - Test `validateStylesheetManifest` via variable-specifier dynamic import (`const auditSpec = "../../../scripts/audit-css.mjs"; await import(/* @vite-ignore */ auditSpec)`) with minimal structural types (clean-room `tsc` safe, zero `dist/` dependency — Traps 6 & 8) to confirm rejection of missing `@layer` header, unlayered `@import`, out-of-order layers, top-level unlayered rules, and orphan disk partials.
- [x] Update `frontend/src/components/__tests__/mobileCampaignUx.test.tsx` (`05a-composer-and-wand.css`, `15b-responsive-phone-and-a11y.css`) and `frontend/src/components/__tests__/mapScheduleCodexUxPolish.test.tsx` (`13f-clock-routines.css`, Trap 7).

---

## Stage 5: Architecture Docs & Full Verification
Run inside `.worktrees/audit-phase3c-css-layers-and-splits`:
- [x] `npm --prefix frontend run css:audit`
- [x] `npm --prefix frontend run lint`
- [x] `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
- [x] `npm --prefix frontend run mechanics:check`
- [x] `npm --prefix frontend run arch:check`
- [x] `npm --prefix frontend run build` and verify compiled `frontend/dist/assets/index-*.css` retains `@layer tokens,base,primitives,features,responsive;` and `@layer tokens|base|primitives|features|responsive` blocks (Trap 6)
- [x] `npm --prefix frontend test`
- [x] `cd backend && .venv/bin/pytest tests/test_code_budgets.py && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py`
- [x] `backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps`
- [x] `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned Merge-Time Wiki & Epic Updates
*(Defer until merge per CyberCantina worktree hygiene.)*
- No `../cybercantina-wiki` or `mechanicsCatalog.ts` updates required (purely internal CSS layering & partial decomposition).
- `docs/epics/engineering-hardening-and-guardrails.md`: mark `#8` (`Phase 3C`) `completed` and link the assigned `<semver>-audit-phase3c-css-layers-and-splits` directory. If all Phase 3A/3B/3C items are merged, mark the Epic `completed` and close GitHub Milestone `#4`.
