---
feature: modern-web-hygiene-and-a11y
target_version: 0.128.0
document_type: plan
status: completed
last_updated: 2026-12-14
---

# Implementation Plan — Modern Web Hygiene, Accessibility & CSS/Rendering Modernization (Batch 1 + Batch 2)

**Worktree:** `.worktrees/modern-web-hygiene-and-a11y` · **Branch:** `feat/modern-web-hygiene-and-a11y`  
**Specs:** [FRD.md](./FRD.md) · [REVIEW.md](./REVIEW.md)

---

## Phase 0 — Browser Support Policy, Shared Helpers & Budget Prep
- [x] **Browser Support Policy (`frontend/AGENTS.md`):**
  - Add a **Browser Support Policy** section: target **Baseline Widely Available** by default; allow **Baseline Newly Available** features only as zero-dependency progressive enhancement or behind lightweight runtime/`@supports` feature detection with no external polyfills.
- [x] **Shared Frontend Helpers (`frontend/src/utils/keyboard.ts`, `frontend/src/utils/documentTitle.ts`):**
  - Implement `isImeComposing(event: KeyboardComposingLikeEvent): boolean` checking `Boolean(event.isComposing || event.nativeEvent?.isComposing || event.keyCode === 229 || event.nativeEvent?.keyCode === 229)` (Trap 2).
  - Implement `formatDocumentTitle({ authChecking, serverUnreachable, setupRequired, hasUser, campaignTitle }): string` returning concise, view-specific titles (`CyberCantina`, `Setup — CyberCantina`, `Sign In — CyberCantina`, `Home — CyberCantina`, `<Campaign> — CyberCantina`).
- [x] **Budget Headroom Check (Trap 1):**
  - Audit planned line deltas for all 13 zero-headroom grandfathered files (`ProfileAccountTab.tsx` 1350/1350, `NotesDrawer.tsx` 952/952, `MapLinkInspectorSection.tsx` 1205/1205, `ExportBundleModal.tsx` 1150/1150, `ProfileAppearanceTab.tsx` 1038/1038, `PersonaEditorModal.tsx` 1426/1426, `remoteProviderDriver.ts` 1431/1431, `topologyProjection.ts` 1762/1762, `codexHelpers.ts` 857/857, `movementHelpers.ts` 1027/1027, `HomeScreen.tsx` 943/943, `WizardModals.tsx` 828/828, `CodexCharacterDetail.tsx` 1063/1063) and 2 near-800-LOC files (`ChatStage.tsx` 795/800, `AddCampaignCharacterModal.tsx` 795/800). Extract small helpers first if any edit would add net lines.
- [x] **Phase 0 Gate:** `backend/.venv/bin/python scripts/check_code_budgets.py --check`, `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`, `npm --prefix frontend run arch:check`.

## Phase A — Batch 1A: IME-Safe `Enter` & Credential Autofill
- [x] **Core Chat, GM Talk & Composer Enter Handlers (4 modules + `TagChipsInput`):**
  - Update `shouldEnterSubmitComposer` in `frontend/src/components/chat/chatHelpers.tsx:181` to return `false` when `isImeComposing(e)` is true (preserving compatibility with existing plain mock objects in `mobileCampaignUx.test.tsx`).
  - Guard all `Enter` branches in `frontend/src/components/chat/composer/ComposerInputArea.tsx` (slash picker, inline narrator extraction, GM mode, main send), `frontend/src/components/chat/composer/PassTimeDrawer.tsx:110`, and `frontend/src/components/workspaceGm/WorkspaceGmDrawer.tsx:242,265` with `isImeComposing(e)`.
  - Unify `frontend/src/components/TagChipsInput.tsx:85` to use `isImeComposing(e)`.
- [x] **25 Verified/Guarded Modal, Search, Combobox & Inline-Edit `Enter` Sites:**
  - Guard with `isImeComposing(e)` (line-neutral in `NotesDrawer.tsx`, `MapLinkInspectorSection.tsx`, `ExportBundleModal.tsx`):
    - Text/search/inline-edit (`legacy-scan` 15): `ComposerDrawers.tsx:159`, `DirectorChoicesDrawer.tsx:296`, `ProseGuidanceDrawer.tsx:260`, `TurnBookmarkNoteRow.tsx:212`, `StandaloneContainerCreateModal.tsx:234`, `MapLinkInspectorSection.tsx:890,1024,1045`, `MapLocationPickerModal.tsx:349,405`, `NotesDrawer.tsx:912`, `ClickToEditField.tsx:109`, `PhysicalStateControl.tsx:207,343`, `WorldMediaTab.tsx:480`.
    - Numeric text inputs (`legacy-scan` 5): `ProfileBehaviorCards.tsx:626`, `MapLinkInspectorSection.tsx:797`, `IntegerField.tsx:93`, `NumericSliderField.tsx:141`, `AppointmentsSection.tsx:536`.
    - Additional text/search/combobox sites (5): `ExportBundleModal.tsx:510`, `MapLinkInspectorSection.tsx:578`, `TopologyHeaderToolbar.tsx:199`, `CanvasHtmlOverlays.tsx:192`, `ModelPicker.tsx:216`.
  - Keep non-text widget handlers (`CodexMasterPane.tsx` row activation, `useWorkspaceGmDrawerResize.ts:156` resize handle) untouched per rubric.
- [x] **Credential Autofill (`frontend/src/components/auth/ProfileAccountTab.tsx:939-950`):**
  - Add `id="passkey-current-password"`, matching `<label htmlFor="passkey-current-password">`, and `autoComplete="current-password"` on `currentPasswordForPasskey` (keeping `ProfileAccountTab.tsx <= 1350` LOC).
  - Leave `AdminUsersTab.tsx:524` untouched (admin user-creation CRUD form).
- [x] **Phase A Gate:** `npm --prefix frontend run lint`, clean-room `tsc`, `check_code_budgets.py --check`.

## Phase B — Batch 1B: `structuredClone()`, `ES2023` / `.toSorted()` & `AbortSignal.timeout()`
- [x] **Plain-DTO `structuredClone()` & Lazy `useState` (7 sites):**
  - Replace `JSON.parse(JSON.stringify(...))` with `structuredClone(...)` in `ProfileAppearanceTab.tsx:122`, `useTurnEditAndActions.ts:117,151`, and `PersonaEditorModal.tsx:87,103,108,111`.
  - Wrap the 4 `PersonaEditorModal.tsx` `useState(...)` initializers in lazy callbacks `() => ...` (keeping `<= 1426` LOC).
- [x] **Upgrade `tsconfig.json` to `ES2023` & Convert `.toSorted()` (25 sites):**
  - Update `frontend/tsconfig.json` `"target": "ES2023"` and `"lib": ["ES2023", "DOM", "DOM.Iterable"]`.
  - Replace all 25 verified `[...arr].sort(...)` / `.slice().sort(...)` calls with `.toSorted(...)` (keeping 0-headroom files `topologyProjection.ts`, `codexHelpers.ts`, `movementHelpers.ts` line-neutral/net-negative): `contextHealthHelpers.ts`, `canvasTypes.ts`, `basisAndReconciler.ts` (2), `diagnosticsAndGeometry.ts`, `EmptyCanvasCreateModal.tsx`, `mapAutoLayout.ts`, `topologyProjection.ts`, `modelPickerLogic.ts`, `wizardPresets.ts`, `codexHelpers.ts` (6), `webgpuCapabilities.ts`, `appointmentHelpers.ts`, `appShellHelpers.ts`, `movementHelpers.ts`, `navigationHistory.ts`, `noteSearch.ts`, `partyCommand.ts` (2), and `scheduleHelpers.ts`.
- [x] **`AbortSignal.timeout()` & Timeout Classification (`frontend/src/local/remoteProviderDriver.ts`):**
  - Update `classifyFetchError(err, rootUrl, externalSignalAborted?)` (`remoteProviderDriver.ts:869-875`) within existing `ProbeErrorCode` (`frontend/src/types/providers.ts:119-135`, Trap 3):
    - `name === "TimeoutError"` (or `!externalSignalAborted && name === "AbortError"` under legacy fallback) -> `{ code: "timeout", message: ... }`.
    - `externalSignalAborted && name === "AbortError"` -> `{ code: "unknown", message: "Probe cancelled." }`.
  - Replace manual `AbortController + setTimeout` at `remoteProviderDriver.ts:916-921,1024` with `AbortSignal.timeout(5000)` + `AbortSignal.any(...)` (retaining graceful fallback when unavailable; keeping `<= 1431` LOC).
- [x] **Phase B Gate:** `npm --prefix frontend run lint`, clean-room `tsc`, `npm --prefix frontend run typecheck:e2e`, `npm --prefix frontend test`, `check_code_budgets.py --check`.

## Phase C — Batch 2A: CSS Modernization (Scrollbars, Focus/Forced Colors, `dvh`, `@container`, Typography)
> **Atomicity Rule (Trap 8):** Keep `.skip-link` and `.turn-card--cv-auto` CSS in **Phase D** alongside their TSX usage so Phase C's `css:audit` gate passes with zero orphan classes.
- [x] **Register Canonical Media Queries (`frontend/scripts/audit-css.mjs:439-445`):**
  - Add `"(prefers-contrast: more)"` and `"(forced-colors: active)"` to `CANONICAL_MEDIA` so `css:audit` and `modalsCodexAndStylesDecomposition.test.tsx` remain warning-free.
- [x] **Standard Scrollbars & Contrast (`00-tokens.css`, `01-base-and-shell.css`):**
  - Add `--scrollbar-thumb` (`>= 3:1` against `--bg-deep` / `--bg-panel`, e.g., `rgba(148, 163, 184, 0.52)`) and `--scrollbar-track: transparent` in `00-tokens.css`, plus `@media (prefers-contrast: more)` override (`--scrollbar-thumb: #f1f5f9; --scrollbar-track: #0b0e14;`).
  - In `01-base-and-shell.css`, apply `scrollbar-width: thin; scrollbar-color: var(--scrollbar-thumb) var(--scrollbar-track);` as the base rule on `*`, and wrap `*::-webkit-scrollbar*` in `@supports not (scrollbar-color: auto)` with `scrollbar-width: auto;` reset inside that block (Trap 7). Ensure zero transitions on `scrollbar-color`.
- [x] **Focus Indicators & `@media (forced-colors: active)` (`14` partials with `outline: none` + `15b-responsive-phone-and-a11y.css`):**
  - Audit all 23 `outline: none` rules (`02-primitives.css`, `05a`, `05d`, `05e`, `06a`, `07a`, `08`, `09a`, `09e`, `12a`, `13c`, `13e`, `14c`, `14d`): ensure every interactive element exposes a clear `:focus-visible` indicator (`>= 3:1` contrast) and add `@media (forced-colors: active)` `outline: 2px solid Highlight` / `CanvasText` fallbacks in `15b-responsive-phone-and-a11y.css` (keeping near-900-LOC partials `06a`, `04d`, `05d`, `12b` strictly `<= 900` LOC).
- [x] **Dynamic Viewport Height Pairing (20 standalone `vh` rules across 12 partials):**
  - Pair existing `vh` height/max-height values with `dvh` or `var(--app-viewport-height, 100dvh)` across `04c`, `07a`, `07b`, `07c`, `08`, `09c`, `12a`, `13a`, `13b`, `13c`, `14a`, `14b`.
- [x] **Container Queries (`@container`) & Balanced/Pretty Typography:**
  - Add `container-type: inline-size` + `@container` layout rules strictly on popover-free containers (Trap 6): `.provider-card` / `.disclosure-body` (`09a`), `.model-card-flyout-body` / `.model-card-flyout-stack` (`09e`), `.inspector-card` (`06a`), and `.codex-hub-card` / `.codex-section-card` (`12a`) — never on `.model-deck-card` or `.model-card-body`.
  - Add `text-wrap: balance` on headings (`h1`–`h4`, `.modal-header`, `.inspector-section-title`, `.home-title`, `.stage-campaign-title`) and `text-wrap: pretty` on narrative prose blocks (`.prose-body`, `.codex-prose-text`).
- [x] **Phase C Gate:** `npm --prefix frontend run css:audit`, `check_code_budgets.py --check`, `npm --prefix frontend run build`.

## Phase D — Batch 2B: Accessibility Landmarks/Titles & Off-Screen Rendering/Image Hygiene
- [x] **Skip Link, Semantic `<h1>` & Dynamic `document.title` (Trap 10):**
  - Add `<a href="#main-content" className="skip-link">Skip to main content</a>` once in `frontend/src/components/AppAuthenticatedWorkspace.tsx` (`637/800` LOC), add `id="main-content" tabIndex={-1}` onto `<main>` in `HomeScreen.tsx` and `ChatStage.tsx` (0 net LOC), and add `.skip-link` styles in `01-base-and-shell.css` (`visually-hidden` until `:focus-visible`).
  - Convert top-level headings to semantic `<h1>` with explicit `font-size`, `font-weight`, and `margin: 0`:
    - `HomeScreen.tsx:561` (`<h1 className="home-title">`)
    - `ChatStageHeader.tsx:81` (`<h1 className="stage-campaign-title">`)
    - `AuthScreen.tsx:152` & `InitialSetupScreen.tsx:97` (keep `<div className="modal-header">` flex wrapper and convert inner title text/span to `<h1 className="modal-header-title">` with `font-size: inherit; font-weight: inherit; margin: 0;`).
  - Wire `formatDocumentTitle` in `App.tsx` via `useEffect` so `document.title` reflects Auth, Setup, Home, and active Campaign names.
- [x] **Off-Screen `content-visibility: auto` on `TurnCard` (Trap 5):**
  - Add pure helper `shouldDeferTurnCardRendering({ isInsideChapter, turnIndex, segmentLength, isEditing, isHighlighted, hasOpenPopover })`:
    - Always `false` when `isEditing || isHighlighted || hasOpenPopover`.
    - When `isInsideChapter === true`: `turnIndex >= 3` (keeps top 3 turns of an expanded chapter eager).
    - When `isInsideChapter === false`: `segmentLength - turnIndex > 3` (keeps latest 3 active unchaptered turns eager).
  - Add `.turn-card--cv-auto` (`content-visibility: auto; contain-intrinsic-size: auto none auto 220px;`) in `04a-chat-stage-and-turns.css` and wire via `ChatTurnFeed.tsx` / `TurnCard.tsx`.
- [x] **Image Loading & Priority Hygiene (All 34 `<img>` elements):**
  - Already complete (3): `TurnCard.tsx:308,445`, `ArrivalDescriptionCards.tsx:140` — leave as-is.
  - Already `loading="lazy"` (2): add `decoding="async"` to `HomeScreen.tsx:163` and `WorldMediaTab.tsx:396` (0 net LOC in `HomeScreen.tsx`).
  - Keep **eager** (3, NEVER `loading="lazy"`): add `decoding="async"` to `ThemePaneBackdrop.tsx:30`, `ImageLightboxModal.tsx:230` (consider `fetchPriority="high"` if LCP-relevant), and `LiveStreamingTurnCard.tsx:83`.
  - Off-screen/secondary/modal/thumbnail images (26): add `loading="lazy" decoding="async"` (plus explicit `width`/`height` or CSS `aspect-ratio` where fixed; keep 0-headroom `WizardModals.tsx` and `CodexCharacterDetail.tsx` line-neutral) across: `HomeEntityPickerModal.tsx` (4), `PersonaMediaTab.tsx` (2), `WizardModals.tsx` (1), `ThemeSchematicPreview.tsx` (1), `CharacterMediaTab.tsx` (2), `AddCampaignCharacterModal.tsx` (1), `CharacterRow.tsx` (1), `MapEntityImageSection.tsx` (3), `NewCampaignSetupSteps.tsx` (1), `PhysicalStateControl.tsx` (1), `CodexCharacterDetail.tsx` (1), `CodexLocationDetail.tsx` (2), `WorldCastQuickEditor.tsx` (1), `WorldCastTab.tsx` (1), `CampaignCharacterMediaTab.tsx` (2), `CodexDossierHeader.tsx` (2).
- [x] **Phase D Gate:** `npm --prefix frontend run lint`, clean-room `tsc`, `npm --prefix frontend run css:audit`, `check_code_budgets.py --check`, `npm --prefix frontend run build`.

## Phase E — Tests, `legacy-scan` Re-Check, Arch Docs & Full CI Verification Matrix
- [x] **Unit Tests (Node-Only Vitest, Trap 9):**
  - Test `isImeComposing` (both `isComposing` and Safari `keyCode === 229` on React-like and native-like events) and `shouldEnterSubmitComposer` in `mobileCampaignUx.test.tsx` / dedicated `keyboard.test.ts`.
  - Test `formatDocumentTitle` across all shell states.
  - Test `shouldDeferTurnCardRendering` (unchaptered vs. expanded chapter, editing, highlighted, open popover).
  - Test `remoteProviderDriver.ts` `TimeoutError` (`"timeout"`) vs. external `AbortError` (`"unknown"` / `"Probe cancelled."`) handling.
  - Add CSS contract tests (using dynamic `node:fs` + `new URL(..., import.meta.url)`) verifying standard `scrollbar-color` precedes `@supports not (scrollbar-color: auto)`, `scrollbar-width: auto` reset is present, `prefers-contrast: more` and `forced-colors: active` blocks exist, `@container` does not target `.model-deck-card`/`.model-card-body`, and `.turn-card--cv-auto` pairs `content-visibility: auto` with `contain-intrinsic-size`.
- [x] **Re-Run `legacy-scan`:**
  ```bash
  npx -y modern-web-guidance@latest legacy-scan frontend/src --json
  ```
  Confirm all verified Batch 1 findings are resolved (only the intentionally dropped `AdminUsersTab.tsx:524` admin CRUD finding should remain).
- [x] **Regenerate Architecture Docs & Run Full Verification Matrix:**
  (Adding `keyboard.ts` and `documentTitle.ts` updates `FRONTEND_GRAPH.md` and `CROSS_LAYER_MAP.md`, so run `generate_arch_docs.py` **before** `--check`.)
  ```bash
  backend/.venv/bin/python scripts/generate_arch_docs.py
  backend/.venv/bin/python scripts/generate_arch_docs.py --check
  backend/.venv/bin/python scripts/check_code_budgets.py --check
  npm --prefix frontend run lint
  (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)
  npm --prefix frontend run typecheck:e2e
  npm --prefix frontend run mechanics:check
  npm --prefix frontend run arch:check
  npm --prefix frontend run css:audit
  npm --prefix frontend run build
  npm --prefix frontend test
  ```

---

## Wiki & In-App Codex Mechanics Plan
- **Wiki (`../cybercantina-wiki`):** **No updates required** — Batch 1 + Batch 2 contain internal web-standards hygiene, IME composition safety, accessibility, CSS modernization, and rendering/image optimizations without adding or changing any user-facing workflows, commands, or settings.
- **In-App Codex (`mechanicsCatalog.ts`):** **No updates required** — no game mechanics are altered.
