---
feature: audit-phase3c-css-layers-and-splits
target_version: 0.107.0
epic: engineering-hardening-and-guardrails
github_issue: 22
document_type: review
status: completed
last_updated: 2026-12-09
---

# Pre-Implementation Engineering Review
## Phase 3C: CSS Cascade Layers & Oversized Partial Splits (`F7`)

---

## Traps, Edge Cases & Planned Mitigations

### Trap 1: Unlayered CSS Silently Outranks Every `@layer` Block
- **Risk:** In CSS Cascade Level 5, any unlayered stylesheet rule or unlayered `@import` takes precedence over *all* declared `@layer` rules regardless of specificity or source order. An unlayered partial `@import` or stray `<style>` tag would invert the cascade.
- **Codebase Reality:** Only `frontend/src/styles.css` and `frontend/src/styles/*.css` exist under `frontend/src/`, and `frontend/index.html` contains no `<style>` tags.
- **Mitigation:** `frontend/src/styles.css` contains only `@layer tokens, base, primitives, features, responsive;` followed by `layer(...)` `@import`s. `frontend/scripts/audit-css.mjs` explicitly fails if any `@import` lacks a valid `layer(...)` or if any top-level style rules appear directly inside `styles.css`. Verified in Stage 2 and Stage 4 tests.

### Trap 2: `base` -> `features` Specificity Inversion on `.btn:hover:not(:disabled)`
- **Risk:** Placing `01-base-and-shell.css` in `@layer base` lowers its priority below `@layer features`. PostCSS cross-layer specificity scanning across all `32` partials found `7` `base` vs `features` pairs where `01-base-and-shell.css:148` (`.btn:hover:not(:disabled)`, specificity `0,3,0`) previously overrode feature button classes (`0,2,0`).
- **Codebase Reality:** `5` of the `7` button classes (`.btn.composer-cancel-btn`, `.btn.composer-stop-btn`, `.btn.gm-clear-btn`, `.btn.gm-send-btn`, `.btn.gm-stop-btn`) already define explicit `:hover:not(:disabled)` rules. Only `.btn.gm-try-at-btn` (`05b:259`) and `.btn.gm-clear-btn--confirm` (`05b:195`) relied on base `.btn:hover:not(:disabled)`.
- **Mitigation:** Add explicit `:hover:not(:disabled)` rules to `.btn.gm-try-at-btn` and `.btn.gm-clear-btn--confirm` in `05b-gm-talk-drawer.css` (and verify the remaining `5` hover states remain intact).

### Trap 3: `05b-gm-talk-drawer.css` (895 LOC) Crossing 900 LOC When Adding Hover Rules
- **Risk:** Adding the `2` hover rules (+~10 LOC) to `05b-gm-talk-drawer.css` (`895` LOC) would push it over the tightened `900` LOC cap.
- **Mitigation:** Move the self-contained `.gm-mention-popover*` section (`lines 753–895`, `~143` LOC) out of `05b-gm-talk-drawer.css` into `05c-gm-proposals-and-routing.css` (`408 -> ~551` LOC), reducing `05b` to `~762` LOC cleanly below `900`.

### Trap 4: `features` -> `responsive` Specificity Shifts (`15-responsive.css`)
- **Risk:** Placing `15a`/`15b` in `@layer responsive` raises them above `@layer features` and `@layer primitives` regardless of selector specificity.
- **Codebase Reality:** PostCSS analysis of all `33` `primitives`/`features` vs `responsive` pairs confirmed every match is an intended mobile/responsive override (including `16px` iOS anti-zoom on `.ui-search-bar-input` / `.field-input` / `.form-input` / `.field-select` / `.tag-chips-inline-input` / `.gm-codex-proposal-field` / `.add-char-field`, compact `.user-bubble` / `.user-prompt-row` width, `.composer-cancel-btn`, `.map-picker-modal`, `.appointment-date-input`/`.appointment-time-input`, and `.modal-body` padding). All `16` domain-local `@media` queries in `04c`, `07a`, `09a`, `09c`, `10`, `11a`, `12a`, and `14a` stay inside `@layer features`, while `15a`/`15b` stay at `@layer responsive`.
- **Mitigation:** Preserve all existing `@media` breakpoints intact inside their respective layers; import `15a` then `15b` strictly at the end in `@layer responsive`.

### Trap 5: Intra-Group Order on `.turn-model-popover-footer` & Renamed Splits
- **Risk:** Splitting `04b` (`04b:802` defines `.turn-model-popover-footer` padding/border) and `04c` (`04c:989` defines `.turn-model-popover-footer` flex layout) into `04f` and `04g` could alter cascade order if imported out of sequence. PostCSS scans also checked all `14` split boundaries (each verified parseable head & tail via PostCSS), verified zero duplicate `@keyframes` and zero cross-layer custom-property overrides across all `32` partials, verified `05b[753..895]` vs `05c` has zero class overlaps, and logged peer contextual selectors (`form-label` across `09a`/`09b`/`09d`, `.active` across `04a`/`04c`/`14a`/`14b`, `.is-active` across `13b`/`13c`).
- **Mitigation:** Preserve exact document order in `styles.css`: `04a` -> `04e` -> `04b` -> `04f` -> `04c` -> `04g` -> `04d`, `05a` -> `05d` -> `05b` -> `05c`, `07a` -> `07b` -> `07c`, `09a` -> `09e` -> `09b` -> `09c` -> `09f` -> `09d`, `11a` -> `11c` -> `11b`, `13a` -> `13e` -> `13b` -> `13f` -> `13c` -> `13d`, `14a` -> `14c` -> `14b` -> `14d`. Because intra-layer order stays identical, cascade evaluation inside `@layer features` is unchanged.

### Trap 6: Vite 6 + esbuild CSS `@layer` Bundling & Clean-Checkout Vitest Isolation
- **Risk:** Bundlers can strip or reorder `@layer` statements or fail on `@import "./..." layer(...)`. Conversely, asserting against `frontend/dist/assets/index-*.css` inside Vitest would fail on any clean checkout where `vitest run` runs before `vite build`.
- **Codebase Reality:** Verified in this repo's `node_modules`: Vite 6 (`dep-DCuWsmoA.js`) natively rewrites `@import ... layer(...)` into `@layer <name> { ... }`, and `esbuild 0.25.12` minifier preserves `@layer tokens,base,primitives,features,responsive;`.
- **Mitigation:** Keep Vitest completely independent of `dist/` artifacts (testing `styles.css` + `audit-css.mjs` directly), and verify compiled `frontend/dist/assets/index-*.css` contains `@layer tokens,base,primitives,features,responsive;` and all `5` `@layer` blocks in Stage 5 immediately after `npm --prefix frontend run build`.

### Trap 7: Legacy Hardcoded Partial Names & Trailing-Newline Count Drift in Vitest & Budget Tests
- **Risk:** Four existing test/config files reference old filenames, unlayered `@import` regexes, trailing-newline line splitting, or the `1200` CSS LOC cap:
  - `frontend/src/components/__tests__/modalsCodexAndStylesDecomposition.test.tsx` (`lines 435–505`: asserts old `32`-file array, unlayered `@import` regex, `.split("\n").length` off-by-one vs Python `splitlines()`, and `<= 1200`)
  - `frontend/src/components/__tests__/mobileCampaignUx.test.tsx` (`lines 957–965`: reads `05a-composer-mentions-and-slash.css` and `15-responsive.css`)
  - `frontend/src/components/__tests__/mapScheduleCodexUxPolish.test.tsx` (`line 228`: reads `13b-spatial-consistency-and-routines.css`)
  - `backend/tests/test_code_budgets.py` (`lines 47, 81, 85`: tests `1200` CSS cap)
- **Mitigation:** Update all `4` files in Stages 3–4: match `@import "..." layer(...);`, assert the exact `45`-partial sequence, add the `8` removed filenames (`04a-chat-stage-and-arrival.css`, `04c-whispers-telemetry-and-routing.css`, `05a-composer-mentions-and-slash.css`, `09a-providers-and-model-deck.css`, `13a-parties-and-map-controls.css`, `13b-spatial-consistency-and-routines.css`, `14a-branch-graph-and-bookmarks.css`, `15-responsive.css`) to `removedLegacy`, and use `.replace(/\r?\n$/, "").split(/\r?\n/).length` matching `check_code_budgets.py:82`.

### Trap 8: `audit-css.mjs` Regex, `@layer` Parsing & Pure Unit Testability
- **Risk:** `frontend/scripts/audit-css.mjs:79-89` extracts `@import` paths without checking `@layer` ordering or unimported disk files, and executes `main()` unconditionally at module import time (`process.exit(1)` on errors).
- **Mitigation:** Keep `atRule.params.match(/^(?:url\(\s*)?["']([^"']+)["'](?:\s*\))?/)` working before `layer(...)`, export `validateStylesheetManifest(manifestCss, styleFilesOnDisk)` to validate (1) initial `@layer tokens, base, primitives, features, responsive;` before `@import`s, (2) valid `layer(...)` on every `@import`, (3) monotonic layer order + zero top-level rules in `styles.css`, and (4) zero orphan `.css` files under `src/styles/`, and guard `main()` behind `if (process.argv[1] && path.resolve(process.argv[1]) === __filename)` so Vitest can test negative cases directly.
