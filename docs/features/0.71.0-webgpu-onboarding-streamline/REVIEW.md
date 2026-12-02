---
feature: webgpu-onboarding-streamline
target_version: 0.71.0
document_type: review
status: completed
last_updated: 2026-12-02
---

# Pre-Implementation Review
## Streamlined Home Deck WebGPU Onboarding Banner & Guided Setup Split Button

---

## Traps, Edge Cases & Planned Mitigations

### 1. Reusing `.ui-split-btn*` Primitives Without Breaking `SplitSaveButton` or Inventing Global `.btn-sm` CSS
- **Context:** `frontend/src/components/shared/SplitSaveButton.tsx` uses `.ui-split-btn`, `.ui-split-btn__main`, `.ui-split-btn__toggle`, `.ui-split-btn__menu`, and `.ui-split-btn__item` (`frontend/src/styles/02-primitives.css:521-596`, plus mobile touch sizing in `15-responsive.css:407-410`), and is directly asserted in `frontend/src/components/__tests__/uxAndWandPolish.test.tsx`.
- **Trap A (Save-Specific Coupling):** Repurposing `SplitSaveButton.tsx` with save-specific props (`onSave`, `onSaveAndClose`, `saveAndCloseLabel`, `Check` icon) risks breaking existing save callers/tests or forcing awkward prop names at non-save call sites.
- **Trap B (Non-existent `.btn-sm` CSS Rule):** Searching `frontend/src/styles/` shows zero `.btn-sm` CSS definitions (`btn-sm` is an unused legacy class token across TSX files). Defining a new global `.btn-sm` CSS rule would unexpectedly resize buttons across the entire app, while adding an invented `sizeClass` prop diverges from `SplitSaveButton`'s `variantClass` + `buttonClassName` contract.
- **Mitigation:**
  - Keep `SplitSaveButton.tsx` untouched and do **not** add any global `.btn-sm` CSS rule.
  - Introduce `frontend/src/components/shared/SplitActionButton.tsx` built directly on `.ui-split-btn*` CSS classes, matching `SplitSaveButton`'s `variantClass` (default `"btn-purple"`) and `buttonClassName` (passed `"btn-sm"` on `HomeScreen`), plus `primaryLabel`, `primaryIcon?`, `onPrimaryClick`, `menuItems: SplitActionMenuItem[]`, `toggleAriaLabel?` (default `"More options"`), `menuAlign`, `menuDirection`, `disabled?`, `testId?`, and `defaultOpen?` (optional, for Node SSR testing of menu markup).
  - `.ui-split-btn { display: inline-flex; align-items: stretch; }` in `02-primitives.css` already stretches `.ui-split-btn__main` and `.ui-split-btn__toggle` to identical heights.

### 2. Popover Alignment, Clipping & Mobile Touch Ergonomics
- **Trap A (Left-Edge Overflow):** `SplitSaveButton` defaults to `menuAlign="right"` (ideal for right-aligned modal footers). On `.home-webgpu-notice-actions` (`HomeScreen.tsx`), the split button is the **leftmost** control inside `.home-webgpu-notice-body`. Using `menuAlign="right"` on a ~140px-wide button would push a `min-width: 152px` menu past the button's left edge on narrow mobile screens.
- **Trap B (Container Clipping):** Verified `frontend/src/styles/09-providers-and-models.css:234-283` — `.home-webgpu-notice` and `.home-webgpu-notice-body` do **not** set `overflow: hidden`, so `.ui-split-btn__menu` (`position: absolute; z-index: 80;`) will not clip.
- **Mitigation:**
  - Pass `menuAlign="left"` and `menuDirection="down"` on `HomeScreen`'s `SplitActionButton`, with `toggleAriaLabel="More setup options"`.
  - Keep `15-responsive.css:407-410` (`min-width: 34px; min-height: 34px` on `.ui-split-btn__toggle` under `@media (max-width: 620px)`), and wire `mousedown` outside-click dismissal, `Escape` key closing, `aria-haspopup="menu"`, `aria-expanded`, `aria-controls`, `role="menu"`, and `role="menuitem"`.

### 3. Dead State & Misnamed Error State Cleanup in `HomeScreen.tsx`
- **Trap:** `HomeScreen.tsx:292-294` declares `preloadingWebGpu`, `switchingWebGpu`, and `preloadError`, and `preloadError` is also set by `canOfferLowDowngrade` (`L729`), while `canOfferLowDowngrade` (`L720`) reads `disabled={switchingWebGpu || preloadingWebGpu || !!relay?.webgpuProgress}`. Removing `preloadingWebGpu` without updating `L720` will fail `vite build` / TypeScript, and leaving `preloadError` unrenamed is misleading. Meanwhile, `Download` from `lucide-react` is still used at `HomeScreen.tsx:479` (Install PWA) and `HomeScreen.tsx:864` (Export Bundle), so it must **not** be removed.
- **Mitigation:**
  - Remove `preloadingWebGpu`, `upgradeSpec`, `canOfferUpgrade`, and the preload/upgrade buttons from `HomeScreen.tsx`.
  - Update the `Switch to SmolLM2 1.7B` button's `disabled` prop (`L720`) to `switchingWebGpu || !!relay?.webgpuProgress`.
  - Rename `preloadError` → `switchWebGpuError` / `setSwitchWebGpuError` for the retained `canOfferLowDowngrade` error path.
  - Keep the `Download` import (used at `L479` & `L864`) and import `SlidersHorizontal` from `lucide-react` for the `Manual Setup` menu item icon.

### 4. Non-BYOP Visibility, Action-Bar Spacing, Prop Fallbacks & Unsupported Copy
- **Trap A (Unreachable Non-BYOP Low-Tier Fallback):** In `frontend/src/utils/webgpuProfileSwitch.ts:26-31`, `canEditWebGpuModel` is `true` when `allow_user_model_overrides` is enabled even if `allow_user_providers` (`canConfigureProviders`) is `false`. If a low-tier device already cached 3B so auto-downgrade skipped, `canOfferLowDowngrade` is `true` while `webgpuAutoDowngradedFrom` is `null`. Gating `showWebGpuNotice` without `canOfferLowDowngrade` would hide the OOM fallback from that user.
- **Trap B (Empty `.home-webgpu-notice-actions` Margin):** `.home-webgpu-notice-actions` (`09-providers-and-models.css:278-283`) adds `margin-top: 10px`. Rendering an empty wrapper when `!canConfigureProviders && !canOfferLowDowngrade` leaves dead whitespace.
- **Trap C (Partial Prop Fallback):** Both `onOpenGuidedSetup` and `onOpenProviders` are optional on `HomeScreenProps`. If `!onOpenGuidedSetup && onOpenProviders`, omitting a standalone `Manual Setup` fallback would hide provider access.
- **Trap D (`"OpenRouter"` Non-Duplication):** Verified `frontend/src/local/webgpuCapabilities.ts:99-160` — none of the four unsupported `reason` strings contain `"OpenRouter"`, so `webgpuCapabilityUi.test.tsx:337` (`unsupportedHtml.match(/OpenRouter/g)?.length === 1`) relies on the fallback sentence when `canConfigureProviders` is `true`. When `!canConfigureProviders`, replacing that sentence with `"Ask your server administrator to configure a provider, or switch to a WebGPU-capable browser to start generating turns."` ensures non-BYOP users are never told to add providers they cannot configure.
- **Mitigation:**
  - Include `canOfferLowDowngrade` in `showWebGpuNotice`.
  - Compute `hasSetupAction` (`Boolean(canConfigureProviders && (onOpenGuidedSetup || onOpenProviders))`) and `hasLowDowngradeAction` (`Boolean(canOfferLowDowngrade && lowSpec)`), and only render `<div className="home-webgpu-notice-actions">` when `hasSetupAction || hasLowDowngradeAction`.
  - Handle all three `canConfigureProviders` prop combinations (`onOpenGuidedSetup && onOpenProviders` → split button; `onOpenGuidedSetup && !onOpenProviders` → single `Guided Setup` via `menuItems={[]}`; `!onOpenGuidedSetup && onOpenProviders` → single `Manual Setup` button).

### 5. `ModelConfigWizardModal` Step 1 Escape Hatch & Node-Only Vitest Coverage
- **Trap A (Untestable Step 2 Negative Check & Required Context):** `ModelConfigWizardModal.tsx:125` hardcodes `useState<WizardStepId>("hosting")` with no `initialStep` prop, and calls `useProviders()` (`L103`), which throws unless wrapped in `<ProvidersContext.Provider>`. Note also that the footer `"Configure manually"` link belongs in `ModelConfigWizardModal.tsx` (not `WizardHostingStep.tsx`).
- **Trap B (`HomeScreen` tests missing handler props & closed initial menu state):** `frontend/src/components/__tests__/webgpuCapabilityUi.test.tsx:251-278` constructs `baseHomeProps` without `onOpenGuidedSetup` or `onOpenProviders`, and `ReactDOMServer.renderToStaticMarkup` only captures initial render state (`menuOpen === false`).
- **Mitigation:**
  - Add optional `initialStep?: WizardStepId` (default `"hosting"`) to `ModelConfigWizardModalProps` so tests can verify both `initialStep="hosting"` (renders `"Configure manually"`) and `initialStep="connect_local"` (omits `"Configure manually"`), wrapped in `<ProvidersContext.Provider>` + `<LocalRelayContext.Provider>`.
  - Update `webgpuCapabilityUi.test.tsx` to pass `onOpenGuidedSetup` and `onOpenProviders` on `baseHomeProps`, assert `"Ready to play in your browser (WebGPU)"`, `"Guided Setup"`, `ui-split-btn__toggle`, absence of `"Try Qwen 2.5 7B Instruct"` and `"Preload Browser Model"`, retention of `"Switch to SmolLM2 1.7B Instruct"`, non-BYOP visibility/copy rules (including omitted `.home-webgpu-notice-actions`), and `!onOpenGuidedSetup && onOpenProviders` fallback.
  - Create `frontend/src/components/__tests__/splitActionButton.test.tsx` testing single-button fallback (`menuItems={[]}`), split toggle + ARIA attributes, open menu (`defaultOpen={true}`) rendering `role="menu"` / `"Manual Setup"` `role="menuitem"`, disabled items, and direct `onClick` handler invocation.

### 6. Architecture Docs & CI Gates
- **Requirement:** Adding `frontend/src/components/shared/SplitActionButton.tsx` adds a new module tracked by `scripts/generate_arch_docs.py`.
- **Mitigation:** Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py` + `--check`) and run `arch:check`, `css:audit`, `build`, and `test` (plus backend `ruff`, `tach`, `pytest` before final handoff).

---

## Pre-Implementation Adversarial Audit Fixes (Resolved Before Coding)
- Added `canOfferLowDowngrade` to `showWebGpuNotice` in `FRD.md` / `PLAN.md` so non-BYOP users with `allow_user_model_overrides` on low-tier GPUs can still reach the OOM safety fallback.
- Gated `.home-webgpu-notice-actions` on `hasSetupAction || hasLowDowngradeAction` to prevent dead vertical spacing when no actions apply.
- Specified explicit `!onOpenGuidedSetup && onOpenProviders` standalone `Manual Setup` fallback.
- Removed the invented `sizeClass` prop and false `.btn-sm` CSS alignment assumption; aligned `SplitActionButton` with `SplitSaveButton`'s `variantClass` + `buttonClassName` props and confirmed zero global `.btn-sm` CSS changes.
- Added `initialStep?: WizardStepId` to `ModelConfigWizardModalProps` and explicit `<ProvidersContext.Provider>` wrapping so Step 1 positive and Step 2 negative `"Configure manually"` tests are runnable in Node SSR Vitest.
- Verified `Download` icon retention in `HomeScreen.tsx`, explicit removal of `preloadingWebGpu` from `canOfferLowDowngrade` `disabled`, and `webgpuCapabilities.ts` `"OpenRouter"` non-duplication.
- Named the new unit test file `frontend/src/components/__tests__/splitActionButton.test.tsx` and included the full `AGENTS.md` check suite in `PLAN.md`.

## Post-Implementation Adversarial Audit Fixes (Resolved Before Merge)
- **SplitActionButton Escape Focus & Disabled ARIA Consistency:** Attached `toggleRef` to `.ui-split-btn__toggle` to restore focus on `Escape` dismissal, and unified menu visibility via `isMenuVisible = menuOpen && !disabled` so a disabled split button never emits `aria-expanded="true"` or a dangling `aria-controls`.
- **Stale `webgpuAutoDowngradedFrom` Ghost Banner Guard:** Derived `showAutoDowngradeSubnote` in `HomeScreen.tsx` and used it consistently in both `showWebGpuNotice` and the subnote render so switching away from `LOW_TIER_WEBGPU_MODEL` never leaves an un-dismissible ghost banner for non-BYOP users.
- **Scoped `switchWebGpuError` Visibility:** Gated `switchWebGpuError` rendering on `canOfferLowDowngrade && switchWebGpuError` so stale errors cannot persist after switching away from low-tier fallback eligibility.
- **Stronger SSR Test Assertions:** Asserted `aria-expanded="false"`, omitted `aria-controls`/`role="menu"` when disabled, `menuDirection="up"` + `menuAlign="right"` classes, `data-testid` propagation in `splitActionButton.test.tsx`, and added a stale-`webgpuAutoDowngradedFrom` regression check in `webgpuCapabilityUi.test.tsx`.
