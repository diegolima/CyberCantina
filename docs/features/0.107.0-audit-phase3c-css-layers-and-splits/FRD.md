---
feature: audit-phase3c-css-layers-and-splits
target_version: 0.107.0
epic: engineering-hardening-and-guardrails
github_issue: 22
document_type: frd
status: completed
last_updated: 2026-12-09
---

# Feature Requirements Document (FRD)
## Phase 3C: CSS Cascade Layers & Oversized Partial Splits (`F7`)

**Status:** Completed (`0.107.0`)  
**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#22](https://github.com/diegolima/CyberCantina/issues/22)

---

## 1. Problem Statement

CyberCantina's stylesheet manifest (`frontend/src/styles.css`) currently imports `32` partials under `frontend/src/styles/` without explicit `@layer` boundaries, and `13` of those partials exceed `900` LOC (up to `1,128` LOC), crowding the `1,200` LOC ceiling:

1. **Fragile Unlayered Cascade Ordering:** Cascade precedence currently depends implicitly on selector specificity plus `@import` sequence rather than explicit `@layer` boundaries, making cross-domain overrides (e.g., `base`/`primitives` vs feature rules vs `15-responsive.css`) brittle.
2. **Oversized CSS Partials (`> 900` LOC):** `13` partials exceed `900` LOC (`15-responsive.css` `1,128`, `09a` `1,084`, `14a` `1,082`, `05a` `1,076`, `04a` `1,073`, `13b` `1,002`, `04c` `998`, `09c` `988`, `11a` `981`, `13a` `977`, `07b` `956`, `14b` `926`, `04b` `914`), and `05b-gm-talk-drawer.css` sits at `895` LOC right below `900`.

---

## 2. Inherited Epic Contracts

From [engineering-hardening-and-guardrails.md](../../epics/engineering-hardening-and-guardrails.md):
- **Single-Paradigm CSS (Reject CSS Modules):** Keep all styles in ordered global partials imported by `frontend/src/styles.css`, preserving 100% `audit-css.mjs` coverage over variables, keyframes, and orphan classes.
- **Atomic `@layer` Application:** Apply `@layer` atomically across all `@import` statements in `frontend/src/styles.css` with zero unlayered stylesheets or unlayered top-level rules.
- **Verification Gates:** Zero ESLint warnings, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`, `check_code_budgets.py --check-clean-caps`, and `generate_arch_docs.py --check`.

---

## 3. Requirements & Acceptance Criteria

### A. Atomic CSS `@layer` Architecture (`frontend/src/styles.css`)
- Declare the explicit 5-layer cascade order at the top of `frontend/src/styles.css` before any `@import`:
  ```css
  @layer tokens, base, primitives, features, responsive;
  ```
- Assign every `@import` statement in `frontend/src/styles.css` to its layer (`@import "./styles/<partial>.css" layer(<name>);`):
  - `tokens` (`1`): `00-tokens.css`
  - `base` (`1`): `01-base-and-shell.css`
  - `primitives` (`1`): `02-primitives.css`
  - `features` (`40`): `03-sidebar.css`, `04a-chat-stage-and-turns.css`, `04e-arrival-and-pass-time.css`, `04b-choices-cognition-and-dice.css`, `04f-agent-pills-and-telemetry.css`, `04c-whispers-and-context-health.css`, `04g-turn-routing-popover.css`, `04d-prose-diagnostics.css`, `05a-composer-and-wand.css`, `05d-mentions-and-slash.css`, `05b-gm-talk-drawer.css`, `05c-gm-proposals-and-routing.css`, `06a-inspector-panel-and-lore.css`, `06b-map-links-stance-and-schedule.css`, `07a-modals-forms-and-auth.css`, `07b-guards-seed-and-add-character.css`, `07c-save-world-from-campaign.css`, `08-notes.css`, `09a-providers-deck.css`, `09e-model-deck-and-pickers.css`, `09b-situational-routing.css`, `09c-model-config-wizard.css`, `09f-model-wizard-reuse-and-pull.css`, `09d-prose-samplers.css`, `10-home.css`, `11a-prompt-presets.css`, `11c-admin-comms-banner.css`, `11b-admin-messages.css`, `12a-world-codex-browser.css`, `12b-codex-character-and-mechanics.css`, `13a-parties-and-map-search.css`, `13e-map-canvas-controls.css`, `13b-spatial-consistency.css`, `13f-clock-routines.css`, `13c-map-location-picker.css`, `13d-appointments.css`, `14a-story-and-branch-graph.css`, `14c-bookmarks-and-major-events.css`, `14b-campaign-chapters.css`, `14d-chapter-markdown-and-editor.css`
  - `responsive` (`2`): `15a-responsive-shell-and-mobile.css`, `15b-responsive-phone-and-a11y.css` (imported strictly last)
  - Total: `45` partials (`1 + 1 + 1 + 40 + 2`).
- Permit zero unlayered `@import` statements and zero unlayered top-level rules inside `frontend/src/styles.css` (and verify zero other `.css` files exist in `frontend/src/` and `frontend/index.html` contains no `<style>` blocks).
- Preserve exact hover behavior where `base` rules previously outranked `features` rules by specificity: add explicit `:hover:not(:disabled)` rules for `.btn.gm-try-at-btn` and `.btn.gm-clear-btn--confirm` in `05b-gm-talk-drawer.css` so moving `base` into `layer(base)` beneath `layer(features)` causes zero visual regressions.

### B. Oversized Partial Splits (`<= 900` LOC Cap, Split Targets `<= 800` LOC)
Split all `13` partials currently `> 900` LOC and decompress `05b-gm-talk-drawer.css` (`895` LOC) along clean domain boundaries using the `<NN><letter>-<domain>.css` naming convention:

| Original Partial | Current LOC | Split Plan (Target Partial Names & Approx LOC) |
|---|---:|---|
| `04a-chat-stage-and-arrival.css` | 1,073 | `04a-chat-stage-and-turns.css` (~591) + `04e-arrival-and-pass-time.css` (~482, split at line `592`) |
| `04b-choices-cognition-and-dice.css` | 914 | `04b-choices-cognition-and-dice.css` (~531) + `04f-agent-pills-and-telemetry.css` (~383, split at line `532`) |
| `04c-whispers-telemetry-and-routing.css` | 998 | `04c-whispers-and-context-health.css` (~747) + `04g-turn-routing-popover.css` (~251, split at line `748`) |
| `05a-composer-mentions-and-slash.css` | 1,076 | `05a-composer-and-wand.css` (~454) + `05d-mentions-and-slash.css` (~622, split at line `455`) |
| `05b-gm-talk-drawer.css` + `05c-gm-proposals-and-routing.css` | 895 + 408 | Move `.gm-mention-popover*` (`lines 753–895`, ~143 LOC) from `05b` into `05c` (~551 LOC); add 2 missing `:hover:not(:disabled)` rules to `05b` (~762 LOC) |
| `07b-guards-seed-and-add-character.css` | 956 | `07b-guards-seed-and-add-character.css` (~661) + `07c-save-world-from-campaign.css` (~295, split at line `662`) |
| `09a-providers-and-model-deck.css` | 1,084 | `09a-providers-deck.css` (~458) + `09e-model-deck-and-pickers.css` (~626, split at line `459`) |
| `09c-model-config-wizard.css` | 988 | `09c-model-config-wizard.css` (~535) + `09f-model-wizard-reuse-and-pull.css` (~453, split at line `536`) |
| `11a-prompt-presets.css` | 981 | `11a-prompt-presets.css` (~625) + `11c-admin-comms-banner.css` (~356, split at line `626`) |
| `13a-parties-and-map-controls.css` | 977 | `13a-parties-and-map-search.css` (~549) + `13e-map-canvas-controls.css` (~428, split at line `550`) |
| `13b-spatial-consistency-and-routines.css` | 1,002 | `13b-spatial-consistency.css` (~410) + `13f-clock-routines.css` (~592, split at line `411`) |
| `14a-branch-graph-and-bookmarks.css` | 1,082 | `14a-story-and-branch-graph.css` (~439) + `14c-bookmarks-and-major-events.css` (~643, split at line `440`) |
| `14b-campaign-chapters.css` | 926 | `14b-campaign-chapters.css` (~389) + `14d-chapter-markdown-and-editor.css` (~537, split at line `390`) |
| `15-responsive.css` | 1,128 | `15a-responsive-shell-and-mobile.css` (~546) + `15b-responsive-phone-and-a11y.css` (~582, split at line `547`) |

- Every partial under `frontend/src/styles/` must sit strictly `<= 900` LOC (and every newly split file `<= 800` LOC).

### C. Machine-Enforced Guardrails, Budget Cap & Documentation
- **`frontend/scripts/audit-css.mjs`:**
  1. Verify `@layer tokens, base, primitives, features, responsive;` is declared before any `@import` in `frontend/src/styles.css`.
  2. Verify every `@import` in `styles.css` includes `layer(<name>)` with a declared layer name and zero top-level unlayered style rules exist in `styles.css`.
  3. Verify layer assignments in `styles.css` are monotonically non-decreasing (`tokens` -> `base` -> `primitives` -> `features` -> `responsive`), with `responsive` partials imported strictly last.
  4. Verify every `.css` file under `frontend/src/styles/` is imported by `styles.css` (zero orphan partial files on disk).
  5. Export a pure `validateStylesheetManifest(manifestCss, styleFilesOnDisk)` helper (returning `{ errors, imports, layers }`) and guard `main()` behind `if (process.argv[1] && path.resolve(process.argv[1]) === __filename)` so unit tests can invoke validation directly without CLI side effects.
- **Tightened Code Budget Cap:**
  - Lower `css_file_loc` from `1200` to `900` in `scripts/check_code_budgets.py` (`DEFAULT_CAPS`), `scripts/code_budget_baseline.json` (`caps`), and `backend/tests/test_code_budgets.py`.
- **Tests & Agent Guide Updates:**
  - Update CSS-reading assertions in `modalsCodexAndStylesDecomposition.test.tsx` (matching `@import "..." layer(...);`, exact `45`-partial list, `8` newly removed legacy names, `.replace(/\r?\n$/, "").split(/\r?\n/).length` matching Python `splitlines()`, and `<= 900` LOC cap), `mobileCampaignUx.test.tsx`, and `mapScheduleCodexUxPolish.test.tsx`.
  - Add unit tests in `modalsCodexAndStylesDecomposition.test.tsx` exercising `validateStylesheetManifest` via variable-specifier dynamic import (clean-room `tsc` safe, zero `dist/` dependency) to confirm unlayered `@import`s, missing `@layer` header, out-of-order layers, top-level unlayered rules, and orphan disk partials are rejected.
  - Verify production bundle `frontend/dist/assets/index-*.css` retains `@layer tokens,base,primitives,features,responsive;` and all `5` layer blocks right after `npm --prefix frontend run build` in CI/release checks (keeping Vitest independent of prior `build` artifacts).
  - Update `frontend/AGENTS.md` Section 5 and `AGENTS.md` to document `@layer`, `<= 900` LOC partial cap, and `15a`/`15b` responsive partials.

---

## 4. Non-Goals

- Do not adopt CSS Modules (`.module.css`) or inline CSS-in-JS.
- Do not redesign visuals or rewrite selectors beyond the 2 missing `:hover:not(:disabled)` rules needed for `@layer` hover parity.
- Do not modify `../cybercantina-wiki` or `mechanicsCatalog.ts` (purely internal stylesheet architecture).
- Do not edit `docs/epics/engineering-hardening-and-guardrails.md` inside this feature branch (defer to merge time).
