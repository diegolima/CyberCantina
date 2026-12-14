---
feature: modern-web-hygiene-and-a11y
target_version: TBD
document_type: frd
status: in_progress
last_updated: 2026-12-14
---

# Feature Requirements Document (FRD)
## Modern Web Hygiene, Accessibility & CSS/Rendering Modernization (Batch 1 + Batch 2)

**Status:** Draft (Pending Approval)  
**Companion Docs:** [REVIEW.md](./REVIEW.md) · [PLAN.md](./PLAN.md)

---

## 1. Problem Statement

A project-wide **Modern Web Guidance** audit (`npx -y modern-web-guidance@latest legacy-scan frontend/src --json`, covering 38 guides / 52 deterministic rules across 558 files, plus `frontend/index.html` and a manual review against the remaining ~80% of the guidance catalog) surfaced actionable gaps in browser input ergonomics, JavaScript platform APIs, CSS architecture, accessibility, and off-screen rendering performance:

1. **Automated `legacy-scan` Findings (55 raw hits across `frontend/src`; 0 in `frontend/index.html`) + Manual Codebase Scan:**
   - **27 verified `legacy-scan` findings to address directly** + **1 guarded modal hotkey (`MapLocationPickerModal.tsx:349`)** + **4 cross-file composer modules (`chatHelpers.tsx`, `ComposerInputArea.tsx`, `PassTimeDrawer.tsx`, `WorkspaceGmDrawer.tsx`)** + **5 additional text/search/inline-edit `Enter` handlers found in full-repo scan (`ExportBundleModal.tsx:510`, `MapLinkInspectorSection.tsx:578`, `TopologyHeaderToolbar.tsx:199`, `CanvasHtmlOverlays.tsx:192`, `ModelPicker.tsx:216`)**:
     - **IME-unsafe `Enter` handlers (29 sites total + `TagChipsInput.tsx` unification):** Custom `onKeyDown` handlers intercept `Enter` without checking `isComposing` or WebKit/Safari's `keyCode === 229`, causing premature submission/commit while users confirm CJK/IME candidates. Only `TagChipsInput.tsx` currently checks `isComposing`.
     - **Missing password manager autofill metadata (1 verified):** `ProfileAccountTab.tsx:939-950` renders a current-password re-authentication input for passkey registration without `autoComplete="current-password"` or an associated `<label htmlFor>`.
     - **`JSON.parse(JSON.stringify(...))` deep clones (7 verified):** Plain DTO deep copies in `ProfileAppearanceTab.tsx`, `useTurnEditAndActions.ts`, and `PersonaEditorModal.tsx` (which also re-runs 4 deep clones eagerly on every re-render instead of using lazy `useState` initializers).
   - **28 dropped or conditionally deferred `legacy-scan` findings:**
     - **25 `[...arr].sort()` -> `.toSorted()` sites:** Deferred under the rubric only because `frontend/tsconfig.json` still targets `ES2022`. Upgrading `tsconfig.json` (`target`/`lib`) to `ES2023` (Baseline Widely Available since July 2023) unlocks all 25 sites cleanly.
     - **`remoteProviderDriver.ts:916` (`AbortSignal.timeout`):** Dropped as a drop-in because `classifyFetchError` only checks `err.name === "AbortError"` whereas `AbortSignal.timeout()` rejects with `"TimeoutError"`. Updating `classifyFetchError` to handle `"TimeoutError"` makes `AbortSignal.timeout(5000)` safe and fixes user-abort vs. timeout attribution within the existing `ProbeErrorCode` union.
     - **`MapLocationPickerModal.tsx:349`:** Document-level modal `keydown` listener; still reachable when focus is in the search input with 0 results, so guarding `isComposing || keyCode === 229` prevents accidental confirmation during IME input.
     - **`AdminUsersTab.tsx:524` (`autofill-sign-up-form`):** Dropped intentionally per rubric — admin user-management CRUD creating another user's initial password must not trigger the admin's own password-manager save/autofill.

2. **Broader Catalog Opportunities (Batch 2 — CSS, Accessibility & Rendering/Image Performance):**
   - **No documented browser support policy** in `frontend/AGENTS.md` to govern Baseline Widely Available vs. Newly Available features and fallbacks.
   - **Scrollbar cascade & WCAG 1.4.11 contrast (`01-base-and-shell.css`):** Global `*::-webkit-scrollbar` is primary while standard `scrollbar-width`/`scrollbar-color` sit inverted inside `@supports not selector(::-webkit-scrollbar)`. Thumb contrast (`rgba(148, 163, 184, 0.25)` on `#0b0e14`, ~1.5:1) is below WCAG 1.4.11's 3:1 non-text contrast threshold, with no `@media (prefers-contrast: more)` override.
   - **Focus indicators & Forced Colors (`23` `outline: none` rules across `14` CSS partials):** Several inputs/controls suppress `outline` in favor of `box-shadow` or `border-color` alone, which disappears in Windows High Contrast (`forced-colors: active`), and 0 `@media (forced-colors: active)` rules exist.
   - **Standalone `vh` height caps (`20` rules across `12` CSS partials):** Modals and drawers still use raw `vh` without pairing `dvh` / `--app-viewport-height`, risking clipping beneath mobile browser toolbars.
   - **Zero `@container` queries and zero `text-wrap: balance`/`pretty`:** Narrow modular containers (`.provider-card` / `.disclosure-body`, `.model-card-flyout-body`, `.inspector-card`, `.codex-hub-card` / `.codex-section-card`) rely on viewport breakpoints instead of container width, and headings/prose lack balanced/orphan-free wrapping.
   - **Landmarks, Skip Link, Primary `<h1>` & Dynamic `document.title`:** Only `ServerUnreachableScreen.tsx` renders an `<h1>`; there is no skip-to-main-content link; `document.title` never updates between Auth, Setup, Home, and active campaigns (WCAG 2.4.2).
   - **Off-screen rendering & image loading hints:** Zero `content-visibility: auto` usage on long historical turn feeds; 29/34 `<img>` elements omit `loading="lazy"`, 31/34 omit `decoding="async"`, and none use `fetchPriority` or dimension/aspect-ratio hints.

---

## 2. Goals & Non-Goals

### Goals

#### Batch 1 — JavaScript, IME, Credential Autofill & ES2023 Hygiene
1. **FR-1 — Shared IME-Safe `Enter` Handling:**
   - Introduce a small, zero-dependency helper `isImeComposing(event)` in `frontend/src/utils/keyboard.ts` checking `Boolean(event.isComposing || event.nativeEvent?.isComposing || event.keyCode === 229 || event.nativeEvent?.keyCode === 229)` (the `keyCode === 229` check handles WebKit/Safari's out-of-order `compositionend` bug).
   - Apply `isImeComposing` across all **29** text/search/combobox/numeric `Enter` sites (plus unify `TagChipsInput.tsx`):
     - Core chat, GM Talk & composer modules (4): `shouldEnterSubmitComposer` in `frontend/src/components/chat/chatHelpers.tsx` and the `Enter` handlers in `ComposerInputArea.tsx`, `PassTimeDrawer.tsx:110`, and `WorkspaceGmDrawer.tsx:242,265`.
     - `legacy-scan` verified + guarded sites (20):
       - Text/search/inline-edit (15): `ComposerDrawers.tsx:159`, `DirectorChoicesDrawer.tsx:296`, `ProseGuidanceDrawer.tsx:260`, `TurnBookmarkNoteRow.tsx:212`, `StandaloneContainerCreateModal.tsx:234`, `MapLinkInspectorSection.tsx:890,1024,1045`, `MapLocationPickerModal.tsx:349,405`, `NotesDrawer.tsx:912`, `ClickToEditField.tsx:109`, `PhysicalStateControl.tsx:207,343`, `WorldMediaTab.tsx:480`.
       - Numeric text inputs (5): `ProfileBehaviorCards.tsx:626`, `MapLinkInspectorSection.tsx:797`, `IntegerField.tsx:93`, `NumericSliderField.tsx:141`, `AppointmentsSection.tsx:536`.
     - Additional text/search/combobox `Enter` sites found in full-repo scan (5): `ExportBundleModal.tsx:510`, `MapLinkInspectorSection.tsx:578`, `TopologyHeaderToolbar.tsx:199`, `CanvasHtmlOverlays.tsx:192`, `ModelPicker.tsx:216`.
     - Exclude non-text widgets (`CodexMasterPane.tsx` list-row activation, `useWorkspaceGmDrawerResize.ts:156` resize handle) per the `ime-safe-enter-submit` rubric.
2. **FR-2 — Credential Autofill & Label Association:**
   - Update `currentPasswordForPasskey` in `frontend/src/components/auth/ProfileAccountTab.tsx:939-950` with `autoComplete="current-password"`, a stable `id`, and matching `<label htmlFor>`.
   - Keep `AdminUsersTab.tsx:524` free of `new-password` autofill (admin CRUD form).
3. **FR-3 — `structuredClone()` & Lazy `useState` Initializers:**
   - Replace all 7 `JSON.parse(JSON.stringify(...))` deep clones on plain DTOs with `structuredClone(...)` (`ProfileAppearanceTab.tsx:122`, `useTurnEditAndActions.ts:117,151`, `PersonaEditorModal.tsx:87,103,108,111`).
   - Convert the 4 eager `useState(...)` deep-clone arguments in `PersonaEditorModal.tsx` to lazy initializer functions (`useState(() => ...)`).
4. **FR-4 — `ES2023` Target & `.toSorted()`:**
   - Upgrade `frontend/tsconfig.json` `target` and `lib` from `ES2022` to `ES2023` (keeping `tsconfig.e2e.json` extending cleanly).
   - Replace all 25 verified `[...arr].sort(...)` / `arr.slice().sort(...)` calls with `.toSorted(...)` across: `contextHealthHelpers.ts`, `canvasTypes.ts`, `basisAndReconciler.ts`, `diagnosticsAndGeometry.ts`, `EmptyCanvasCreateModal.tsx`, `mapAutoLayout.ts`, `topologyProjection.ts`, `modelPickerLogic.ts`, `wizardPresets.ts`, `codexHelpers.ts`, `webgpuCapabilities.ts`, `appointmentHelpers.ts`, `appShellHelpers.ts`, `movementHelpers.ts`, `navigationHistory.ts`, `noteSearch.ts`, `partyCommand.ts`, and `scheduleHelpers.ts`.
5. **FR-5 — `AbortSignal.timeout()` & Error Classification:**
   - Update `classifyFetchError(err, rootUrl, externalSignalAborted?)` in `frontend/src/local/remoteProviderDriver.ts:869-875` within the existing `ProbeErrorCode` union (`frontend/src/types/providers.ts:119-135`):
     - Map `DOMException` `name === "TimeoutError"` (or `!externalSignalAborted && name === "AbortError"` when using the legacy timer fallback) to `{ code: "timeout", message: ... }`.
     - Map `externalSignalAborted && name === "AbortError"` to `{ code: "unknown", message: "Probe cancelled." }` so caller cancellations are never misreported as timeouts and `ProbeErrorCode` requires no backend/schema changes.
   - Replace manual `AbortController + setTimeout` at `remoteProviderDriver.ts:916-921,1024` with `AbortSignal.timeout(5000)` + `AbortSignal.any(...)` (retaining graceful fallback if `AbortSignal.timeout`/`AbortSignal.any` is unavailable).

#### Batch 2 — CSS Modernization, Accessibility & Rendering/Image Quick Wins
6. **FR-6 — Document Browser Support Policy (`frontend/AGENTS.md`):**
   - Add an explicit Browser Support Policy section to `frontend/AGENTS.md`: target **Baseline Widely Available** by default; allow **Baseline Newly Available** features when delivered as zero-dependency progressive enhancement or gated via feature detection (`@supports` / runtime capability check) with no external polyfill bloat.
7. **FR-7 — Standard Scrollbars & WCAG 1.4.11 / High-Contrast Compliance:**
   - Define `--scrollbar-thumb` and `--scrollbar-track` custom properties in `frontend/src/styles/00-tokens.css` with default thumb contrast `>= 3:1` against `--bg-deep` / `--bg-panel`, plus a `@media (prefers-contrast: more)` high-contrast override (registering `"(prefers-contrast: more)"` in `CANONICAL_MEDIA` in `frontend/scripts/audit-css.mjs`).
   - Refactor `frontend/src/styles/01-base-and-shell.css` so standard `scrollbar-width: thin` and `scrollbar-color: var(--scrollbar-thumb) var(--scrollbar-track)` apply directly, and move legacy `*::-webkit-scrollbar*` rules into `@supports not (scrollbar-color: auto)` with `scrollbar-width: auto` reset inside that block. Never animate or transition `scrollbar-color`.
8. **FR-8 — Focus Indicators & Forced Colors Accessibility:**
   - Audit all 23 `outline: none` declarations across 14 CSS partials (`02-primitives.css`, `05a`, `05d`, `05e`, `06a`, `07a`, `08`, `09a`, `09e`, `12a`, `13c`, `13e`, `14c`, `14d`).
   - Preserve visible `:focus-visible` indicators (`>= 3:1` contrast) on every interactive control and input—restoring `outline` + `outline-offset` or adding `@media (forced-colors: active)` `outline` fallbacks (`Highlight` / `CanvasText`) wherever `box-shadow` or `border-color` alone replaced `outline` (registering `"(forced-colors: active)"` in `CANONICAL_MEDIA` in `frontend/scripts/audit-css.mjs`).
9. **FR-9 — Dynamic Viewport Heights (`dvh` / `--app-viewport-height`):**
   - Update all 20 standalone `vh` declarations across 12 partials (`04c`, `07a`, `07b`, `07c`, `08`, `09c`, `12a`, `13a`, `13b`, `13c`, `14a`, `14b`) to pair `vh` fallbacks with `dvh` or `var(--app-viewport-height, 100dvh)` so modals/drawers do not clip when mobile dynamic toolbars show/hide.
10. **FR-10 — Container Queries (`@container`) & Modern Typography:**
    - Add `container-type: inline-size` + `@container` responsive rules strictly on popover-free narrow-column containers: `.provider-card` / `.disclosure-body`, `.model-card-flyout-body` / `.model-card-flyout-stack`, `.inspector-card`, and `.codex-hub-card` / `.codex-section-card` (never on `.model-deck-card` or `.model-card-body`, which host elevated popovers per `frontend/AGENTS.md` §2).
    - Add `text-wrap: balance` on modal/card/section headings (`h1`–`h4`, `.modal-header`, `.inspector-section-title`, `.home-title`, `.stage-campaign-title`) and `text-wrap: pretty` on narrative prose blocks (`.prose-body`, `.codex-prose-text`).
11. **FR-11 — Skip Link, Semantic Landmarks, Primary `<h1>` & Dynamic `document.title`:**
    - Mount `<a href="#main-content" className="skip-link">Skip to main content</a>` once in `AppAuthenticatedWorkspace.tsx` (`637/800` LOC) and add `id="main-content" tabIndex={-1}` onto the existing `<main>` elements in `HomeScreen.tsx` and `ChatStage.tsx`.
    - Ensure Auth (`AuthScreen.tsx:152` inside `.modal-header`), Setup (`InitialSetupScreen.tsx:97` inside `.modal-header`), Home (`HomeScreen.tsx:561` `.home-title`), and active Campaign (`ChatStageHeader.tsx:81` `.stage-campaign-title`) each expose one semantic `<h1>` per active view with explicit `font-size`/`font-weight` so UA `h1` styles never alter visual layout.
    - Sync `document.title` dynamically via `frontend/src/utils/documentTitle.ts` and `App.tsx` (e.g., `Setup — CyberCantina`, `Sign In — CyberCantina`, `Home — CyberCantina`, `<Campaign Name> — CyberCantina`).
12. **FR-12 — Off-Screen `TurnCard` Rendering (`content-visibility: auto`) & Image Loading Hygiene:**
    - Add `shouldDeferTurnCardRendering({ isInsideChapter, turnIndex, segmentLength, isEditing, isHighlighted, hasOpenPopover })` and `.turn-card--cv-auto` (`content-visibility: auto; contain-intrinsic-size: auto none auto 220px;`) strictly on quiescent off-screen `TurnCard` items:
      - Always `false` when `isEditing || isHighlighted || hasOpenPopover`.
      - Inside an expanded `ChapterCard` (top-down reading, `isInsideChapter === true`): `turnIndex >= 3` (keeps the top 3 chapter turns eager).
      - In the unchaptered feed (bottom-anchored, `isInsideChapter === false`): `segmentLength - turnIndex > 3` (keeps the latest 3 active turns eager).
    - Classify and update all **34** `<img>` elements:
      - Already `loading="lazy" decoding="async"` (3): `TurnCard.tsx:308,445`, `ArrivalDescriptionCards.tsx:140`.
      - Already `loading="lazy"` — add `decoding="async"` (2): `HomeScreen.tsx:163`, `WorldMediaTab.tsx:396`.
      - Keep **eager** (add `decoding="async"`, never `loading="lazy"`; optional `fetchPriority="high"` only where LCP-relevant) (3): `ThemePaneBackdrop.tsx:30`, `ImageLightboxModal.tsx:230`, `LiveStreamingTurnCard.tsx:83`.
      - Off-screen/secondary/modal/thumbnail images — add `loading="lazy" decoding="async"` (+ explicit `width`/`height` or CSS `aspect-ratio` where fixed) (26): `HomeEntityPickerModal.tsx` (4), `PersonaMediaTab.tsx` (2), `WizardModals.tsx` (1), `ThemeSchematicPreview.tsx` (1), `CharacterMediaTab.tsx` (2), `AddCampaignCharacterModal.tsx` (1), `CharacterRow.tsx` (1), `MapEntityImageSection.tsx` (3), `NewCampaignSetupSteps.tsx` (1), `PhysicalStateControl.tsx` (1), `CodexCharacterDetail.tsx` (1), `CodexLocationDetail.tsx` (2), `WorldCastQuickEditor.tsx` (1), `WorldCastTab.tsx` (1), `CampaignCharacterMediaTab.tsx` (2), `CodexDossierHeader.tsx` (2).

### Non-Goals (Deferred to Batch 3 / Future Packages)
- No Content Security Policy (CSP), COOP, CORP, or `Clear-Site-Data` header changes (Batch 3).
- No Passkey Conditional UI (`autocomplete="webauthn"`, `mediation: "conditional"`, Signal API) or WebAuthn JSON parsing refactor in `frontend/src/api/auth.ts` (Batch 3).
- No migration of the 44 `role="dialog"` modals to native `<dialog>` or dropdowns to Popover + CSS Anchor Positioning (Priority 2 architectural package).
- No `field-sizing: content` textarea migration or `:user-invalid` form validation overhaul.
- No backend API/schema changes and no visual theme redesign.

---

## 3. Acceptance Criteria

1. **IME Safety:** Confirming a Japanese/Chinese/Korean IME candidate with `Enter` (`isComposing: true` or `keyCode === 229`) never triggers premature submit/commit in `ChatComposer`, `GmTalkDrawer`, `WorkspaceGmDrawer`, `PassTimeDrawer`, `TagChipsInput`, or any of the 29 `Enter` sites.
2. **Autofill & JS APIs:** `ProfileAccountTab.tsx` passkey password confirmation carries `autoComplete="current-password"` + `<label htmlFor>`; all 7 plain-DTO clones use `structuredClone`; all 25 verified `.sort()` copies use `.toSorted()` under `ES2023`; `remoteProviderDriver.ts` uses `AbortSignal.timeout(5000)` and classifies `TimeoutError` as `"timeout"` while keeping caller cancellation within `ProbeErrorCode`.
3. **CSS & Accessibility:** Default scrollbars meet `>= 3:1` contrast and respect `prefers-contrast: more`; no focusable control loses its focus ring in standard or `forced-colors: active` mode; all 20 modal/drawer `vh` caps have `dvh` / `--app-viewport-height` pairs; `@container` and `text-wrap: balance`/`pretty` are active without popover regressions; Skip link, semantic `<h1>`, and dynamic `document.title` work across all top-level views.
4. **Performance & Verification:** `content-visibility: auto` is gated strictly on quiescent off-screen `TurnCard`s; all 28 off-screen/lazy `<img>` elements carry `loading="lazy" decoding="async"` while the 3 eager images never use `loading="lazy"`; `legacy-scan` reports zero remaining verified Batch 1 findings; all CyberCantina CI checks (`lint`, clean-room `tsc`, `typecheck:e2e`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`, `check_code_budgets.py --check`, `generate_arch_docs.py --check`) pass.
