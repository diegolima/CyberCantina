---
feature: modern-web-hygiene-and-a11y
target_version: TBD
document_type: review
status: in_progress
last_updated: 2026-12-14
---

# Pre-Implementation Architectural Review
## Modern Web Hygiene, Accessibility & CSS/Rendering Modernization (Batch 1 + Batch 2)

**Status:** Draft (Pending Approval)  
**Companion Docs:** [FRD.md](./FRD.md) · [PLAN.md](./PLAN.md)

---

## 1. Settled Design Decisions

| # | Decision | Rationale & Reference |
|---|---|---|
| D1 | **Bundle Batch 1 + Batch 2** | Groups zero-risk JS/IME/autofill/ES2023 hygiene (Batch 1) with CSS/a11y/rendering quick wins (Batch 2) into a single frontend-only package, while isolating high-risk header/CSP/WebAuthn changes (Batch 3) and `<dialog>`/`popover` primitives (Priority 2) into dedicated packages. |
| D2 | **Explicit Browser Support Policy** | Target **Baseline Widely Available** as default; permit **Baseline Newly Available** features only when they act as zero-dependency progressive enhancement or use lightweight runtime/`@supports` fallbacks (no external polyfills added here). |
| D3 | **Shared `isImeComposing` Helper** | Centralize `isComposing \|\| keyCode === 229` in `frontend/src/utils/keyboard.ts` instead of duplicating checks across 29+ components and hooks. |
| D4 | **No `new-password` on Admin User CRUD** | Keep `AdminUsersTab.tsx:524` free of `autoComplete="new-password"` per `autofill-sign-up-form` rubric so admins creating another user's initial password do not overwrite their own saved credentials. |
| D5 | **Keep Native `<img>` Lazy Hints Scoped** | Apply `loading="lazy" decoding="async"` strictly to below-the-fold/secondary images (28 files/sites total including 2 already lazy), keep active hero/lightbox/streaming images eager (3 sites), and never pair `fetchPriority="high"` with `loading="lazy"`. |

---

## 2. Architectural Traps, Edge Cases & Planned Mitigations

### Trap 1 — Zero-Headroom Grandfathered Files (`scripts/code_budget_baseline.json`) & 900-LOC CSS Caps
- **Trap:** Thirteen TS/TSX files in the Batch 1 + Batch 2 edit set sit at **0 net LOC headroom** (and two sit 5 LOC below 800), plus four CSS partials sit near the 900-LOC partial limit:
  - **Zero-headroom grandfathered TS/TSX files (13):**
    - `frontend/src/components/auth/ProfileAccountTab.tsx` (**1350 / 1350** — Phase A)
    - `frontend/src/components/NotesDrawer.tsx` (**952 / 952** — Phase A)
    - `frontend/src/components/map/MapLinkInspectorSection.tsx` (**1205 / 1205** — Phase A)
    - `frontend/src/components/ExportBundleModal.tsx` (**1150 / 1150** — Phase A)
    - `frontend/src/components/auth/ProfileAppearanceTab.tsx` (**1038 / 1038** — Phase B)
    - `frontend/src/components/PersonaEditorModal.tsx` (**1426 / 1426** — Phase B)
    - `frontend/src/local/remoteProviderDriver.ts` (**1431 / 1431** — Phase B)
    - `frontend/src/components/map/topologyProjection.ts` (**1762 / 1762** — Phase B)
    - `frontend/src/components/world/codexHelpers.ts` (**857 / 857** — Phase B)
    - `frontend/src/utils/movementHelpers.ts` (**1027 / 1027** — Phase B)
    - `frontend/src/components/HomeScreen.tsx` (**943 / 943** — Phase D)
    - `frontend/src/components/WizardModals.tsx` (**828 / 828** — Phase D)
    - `frontend/src/components/world/CodexCharacterDetail.tsx` (**1063 / 1063** — Phase D)
  - **Near-800-LOC files (2):**
    - `frontend/src/components/ChatStage.tsx` (**795 / 800** — 5 LOC headroom, Phase D)
    - `frontend/src/components/inspector/AddCampaignCharacterModal.tsx` (**795 / 800** — 5 LOC headroom, Phase D)
  - **Exempt from cap:** `frontend/src/components/providers/wizard/wizardPresets.ts` (**912 LOC**, listed in `exempt_files`).
  - **Near-cap CSS partials (`<= 900` LOC):** `06a-inspector-panel-and-lore.css` (**884/900**), `04d-prose-diagnostics.css` (**864/900**), `05d-mentions-and-slash.css` (**863/900**), `12b-codex-character-and-mechanics.css` (**862/900**).
- **Mitigation:**
  - Place new shared helpers in dedicated utility modules (`frontend/src/utils/keyboard.ts`, `frontend/src/utils/documentTitle.ts`).
  - Keep edits in all 13 grandfathered files line-neutral or net-negative (`.toSorted()`, `structuredClone`, inline `if (isImeComposing(e)) return;`, single-line attribute additions on `<img>`/`<input>`/`<main>`, replacing 6-line `AbortController + setTimeout` with `AbortSignal.timeout(5000)`).
  - Mount the Skip link once in `AppAuthenticatedWorkspace.tsx` (`637 / 800` LOC) so `HomeScreen.tsx` (`943/943`) and `ChatStage.tsx` (`795/800`) only add `id="main-content" tabIndex={-1}` inline at 0 net LOC.
  - Gate every phase with `backend/.venv/bin/python scripts/check_code_budgets.py --check`.

### Trap 2 — WebKit/Safari IME Event-Ordering Bug (`keyCode === 229`) & Mocked Events in Unit Tests
- **Trap:** In WebKit/Safari (bug 165004), `compositionend` can fire before the confirming `Enter` `keydown`, leaving `e.isComposing === false` when the `keydown` handler runs. Meanwhile, React's `SyntheticEvent` exposes `e.nativeEvent.isComposing`, whereas native DOM `KeyboardEvent` listeners (such as `MapLocationPickerModal.tsx:349`) expose `e.isComposing`, and existing Vitest tests (e.g., `mobileCampaignUx.test.tsx:686-694`) pass minimal mock objects `{ key: "Enter", shiftKey: false }` with no `nativeEvent` or `keyCode`. Also, single-file static scans missed 5 additional text/search/combobox `Enter` handlers (`ExportBundleModal.tsx:510`, `MapLinkInspectorSection.tsx:578`, `TopologyHeaderToolbar.tsx:199`, `CanvasHtmlOverlays.tsx:192`, `ModelPicker.tsx:216`).
- **Mitigation:**
  - Define `KeyboardComposingLikeEvent` in `frontend/src/utils/keyboard.ts` with optional `isComposing?: boolean`, `nativeEvent?: { isComposing?: boolean; keyCode?: number }`, and `keyCode?: number`:
    ```ts
    export function isImeComposing(e: KeyboardComposingLikeEvent): boolean {
      return Boolean(
        e.isComposing ||
          e.nativeEvent?.isComposing ||
          e.keyCode === 229 ||
          e.nativeEvent?.keyCode === 229
      );
    }
    ```
  - Apply `isImeComposing(e)` across all 29 text/search/combobox/numeric `Enter` sites (+ `TagChipsInput.tsx`), while leaving non-text widget hotkeys (`CodexMasterPane.tsx`, `useWorkspaceGmDrawerResize.ts`) excluded per rubric.

### Trap 3 — `AbortSignal.timeout()` Rejects with `TimeoutError` & `ProbeErrorCode` Contract
- **Trap:** `classifyFetchError` in `frontend/src/local/remoteProviderDriver.ts:869-875` currently checks only `(err as { name?: string }).name === "AbortError"` to return `{ code: "timeout", ... }`. Switching to `AbortSignal.timeout(5000)` changes the rejection name to `DOMException(..., "TimeoutError")`, which would fall through to `code: "unknown"` unless `classifyFetchError` is updated. Conversely, `ProbeErrorCode` (`frontend/src/types/providers.ts:119-135`, mirrored with backend) does **not** include `"aborted"` — inventing `code: "aborted"` would fail `tsc` and violate the backend-frontend error enum contract.
- **Mitigation:**
  - Update `classifyFetchError(err, rootUrl, externalSignalAborted?)`:
    - `name === "TimeoutError"` (or `!externalSignalAborted && name === "AbortError"` under legacy timer fallback) -> `{ code: "timeout", message: ... }`.
    - `externalSignalAborted && name === "AbortError"` -> `{ code: "unknown", message: "Probe cancelled." }`.
  - Keep a safe fallback when `typeof AbortSignal.timeout !== "function"` or `typeof (AbortSignal as any).any !== "function"` in older environments / Vitest mocks.

### Trap 4 — `tsconfig.json` `ES2023` Upgrade & Non-Array / Sparse Checks for `.toSorted()`
- **Trap:** Upgrading `frontend/tsconfig.json` `target` and `lib` from `ES2022` to `ES2023` also affects `frontend/tsconfig.e2e.json` (which extends `./tsconfig.json`). Calling `.toSorted()` on a non-Array iterable (`Set`, `NodeList`, `Map.values()`) throws `TypeError`, and calling it on a `TypedArray` sorts numerically and returns a `TypedArray`.
- **Mitigation:**
  - All 25 `[...arr].sort(...)` targets were audited and verified to be plain `Array`s (`readonly` arrays, `map.get(k) ?? []`, `.filter(...)` arrays); convert directly to `.toSorted(...)`.
  - Run `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`, `npm --prefix frontend run typecheck:e2e`, `npm --prefix frontend run build`, and `npm --prefix frontend test` to confirm zero type regressions across app and Playwright E2E suites.

### Trap 5 — `content-visibility: auto` Above-the-Fold, Expanded Chapters, Popover Clipping & Scroll Anchoring
- **Trap:** Applying `content-visibility: auto` to initially visible turns hurts LCP/initial paint, and applying it to a turn with an open popover (`.turn-card--popover-open`), active editor (`.turn-card--editing`), or deep-link highlight (`.turn-card--highlighted`) can break overlay visibility (`contain: paint` when skipped) or scroll-into-view timing. Furthermore, expanded `ChapterCard` segments render **top-down** (user clicks to expand and reads from `turnIndex === 0`), whereas the unchaptered feed is **bottom-anchored** (newest turns at `segmentLength - 1`). A naive `totalTurns - index > 3` rule would defer the *top* turns of a newly expanded chapter!
- **Mitigation:**
  - Introduce a pure, chapter-aware helper `shouldDeferTurnCardRendering({ isInsideChapter, turnIndex, segmentLength, isEditing, isHighlighted, hasOpenPopover })`:
    - Always return `false` if `isEditing || isHighlighted || hasOpenPopover`.
    - If `isInsideChapter` is `true`: return `turnIndex >= 3` (keeps the top 3 chapter turns eager on expand; defers deeper turns).
    - If `isInsideChapter` is `false`: return `segmentLength - turnIndex > 3` (keeps the latest 3 active unchaptered turns eager; defers older historical turns).
  - Pair `.turn-card--cv-auto` with `contain-intrinsic-size: auto none auto 220px;` and verify `ChatTurnFeed`'s `useLayoutEffect` scroll anchoring (`scrollTop += nextScrollHeight - prevScrollHeight`) and deep-link `scrollTargetTurn` behavior remain intact.

### Trap 6 — `@container` Containment vs. `.model-card-body` & `.model-card-flyout` Stacking (`frontend/AGENTS.md` §1–§2)
- **Trap:** `container-type: inline-size` establishes layout containment and a stacking context. In `09e-model-deck-and-pickers.css:212`, `.model-card-body` is explicitly elevated when a dropdown opens (`.model-deck-card.has-active-popover .model-card-body { z-index: 20; }`) and hosts dropdown popovers that can extend beyond the card body. Putting `container-type: inline-size` on `.model-deck-card` OR `.model-card-body` risks trapping or clipping open pickers!
- **Mitigation:**
  - Never put `container-type: inline-size` on `.model-deck-card` or `.model-card-body`.
  - Scope container queries strictly to popover-free containers: `.provider-card` / `.disclosure-body`, `.model-card-flyout-body` / `.model-card-flyout-stack`, `.inspector-card`, and `.codex-hub-card` / `.codex-section-card`.
  - Verify Provider Deck and Model Deck popovers + extension trays remain unclipped and properly layered.

### Trap 7 — `scrollbar-width: thin` Suppresses `::-webkit-scrollbar` in Partial-Support Browsers
- **Trap:** Per Modern Web Guidance `customize-scrollbar-color-and-thickness`, setting `scrollbar-width: thin` or `scrollbar-color` disables `::-webkit-scrollbar` pseudo-elements in Blink/WebKit. In browsers that support `scrollbar-width` without `scrollbar-color`, putting `scrollbar-width: thin` at top level without resetting it inside `@supports not (scrollbar-color: auto)` suppresses custom WebKit scrollbars. Animating/transitioning `scrollbar-color` also causes WebKit flicker.
- **Mitigation:**
  - Declare `--scrollbar-thumb` (`>= 3:1` contrast against `--bg-deep` / `--bg-panel`) and `--scrollbar-track` in `00-tokens.css`, plus `@media (prefers-contrast: more)` overrides.
  - In `01-base-and-shell.css`, set `scrollbar-width: thin; scrollbar-color: var(--scrollbar-thumb) var(--scrollbar-track);` on `*`, and inside `@supports not (scrollbar-color: auto)` explicitly reset `scrollbar-width: auto;` before `*::-webkit-scrollbar*`. Never transition `scrollbar-color`.

### Trap 8 — `css:audit` Zero-Orphan Enforcement, `CANONICAL_MEDIA` Allowlist & `var(--*)` Registration
- **Trap:** `frontend/scripts/audit-css.mjs` fails CI on any unused class selector, undefined `@keyframes`, or undefined `var(--*)` without a fallback, and **warns on any `@media` query missing from `CANONICAL_MEDIA`** (`audit-css.mjs:439-445`). In addition, splitting `.skip-link` or `.turn-card--cv-auto` CSS (Phase C) from its TSX usage (Phase D) would break the Phase C `css:audit` gate!
- **Mitigation:**
  - Add `"(prefers-contrast: more)"` and `"(forced-colors: active)"` to `CANONICAL_MEDIA` in `frontend/scripts/audit-css.mjs` during Phase C so `css:audit` and `modalsCodexAndStylesDecomposition.test.tsx` remain warning-free.
  - Declare `--scrollbar-thumb` and `--scrollbar-track` in `00-tokens.css`.
  - Keep `.skip-link` (`01-base-and-shell.css`) and `.turn-card--cv-auto` (`04a-chat-stage-and-turns.css`) CSS in **Phase D** alongside their TSX references so Phase C `css:audit` passes atomically with 0 orphan classes.
  - Place shared `:focus-visible` / `forced-colors` rules in `01-base-and-shell.css` / `02-primitives.css` / `15b-responsive-phone-and-a11y.css` rather than expanding near-900-LOC partials (`06a`, `04d`, `05d`, `12b`).

### Trap 9 — Node-Only Vitest Environment (`no jsdom`, `no @types/node`)
- **Trap:** `frontend/package.json` runs Vitest in Node without `jsdom`, `@testing-library/react`, or `@types/node`. Static `node:*` imports or DOM-assuming tests will break `tsc --typeRoots ./node_modules/@types --noEmit` or Vitest.
- **Mitigation:**
  - Keep new logic in pure helpers (`isImeComposing`, `formatDocumentTitle`, `shouldDeferTurnCardRendering`) testable via direct imports and `ReactDOMServer.renderToStaticMarkup`.
  - For CSS source checks in Vitest, use the repo's established `const fsSpec = "node:fs"; await import(/* @vite-ignore */ fsSpec)` + `new URL(..., import.meta.url)` pattern.

### Trap 10 — Browser UA `h1 { font-size: 2em; }` Regressions & Skip-Link Layout
- **Trap:** Converting `<div className="modal-header">` or `<div className="stage-campaign-title">` directly to `<h1>` inherits browser UA `h1` styles (`font-size: 2em; font-weight: bold; margin: 0.67em 0;`) where CSS only sets layout/color or relies on inherited font size, and changing `.modal-header` into `<h1>` can break flex container semantics (`display: flex; align-items: center; justify-content: space-between;`). Also, adding a skip link separately in `HomeScreen.tsx` (`943/943` LOC) and `ChatStage.tsx` (`795/800` LOC) wastes zero-headroom lines.
- **Mitigation:**
  - Mount `<a href="#main-content" className="skip-link">Skip to main content</a>` **once** in `AppAuthenticatedWorkspace.tsx` (`637/800` LOC), and add `id="main-content" tabIndex={-1}` to `<main>` in `HomeScreen.tsx` and `ChatStage.tsx` at 0 net LOC.
  - In `AuthScreen.tsx:152` and `InitialSetupScreen.tsx:97`, keep `<div className="modal-header">` as the flex wrapper and convert only its inner title text/span to `<h1 className="modal-header-title">` (with explicit `font-size: inherit; font-weight: inherit; margin: 0;`).
  - In `HomeScreen.tsx:561` (`<h1 className="home-title">`) and `ChatStageHeader.tsx:81` (`<h1 className="stage-campaign-title">`), ensure `10-home.css` and `04a-chat-stage-and-turns.css` / `15a-responsive-shell-and-mobile.css` explicitly declare `font-size`, `font-weight`, and `margin: 0` so visual rendering is byte-for-byte identical.
