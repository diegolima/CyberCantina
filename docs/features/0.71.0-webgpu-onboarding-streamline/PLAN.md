---
feature: webgpu-onboarding-streamline
target_version: 0.71.0
document_type: plan
status: completed
last_updated: 2026-12-02
---

# Implementation Plan
## Streamlined Home Deck WebGPU Onboarding Banner & Guided Setup Split Button

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/webgpu-onboarding-streamline` (`feat/webgpu-onboarding-streamline`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

## Stage 1: Reusable `SplitActionButton` Primitive
- [x] Create `frontend/src/components/shared/SplitActionButton.tsx` (matching `SplitSaveButton.tsx`'s styling contract and reusing `.ui-split-btn`, `.ui-split-btn__main`, `.ui-split-btn__toggle`, `.ui-split-btn__menu`, and `.ui-split-btn__item` from `frontend/src/styles/02-primitives.css`; leave `SplitSaveButton.tsx` unchanged and do **not** add a global `.btn-sm` CSS rule):
  - Export `SplitActionMenuItem`: `{ id: string; label: React.ReactNode; icon?: React.ReactNode; onClick: () => void; disabled?: boolean; testId?: string }`.
  - Props: `primaryLabel`, `primaryIcon?`, `onPrimaryClick`, `menuItems: SplitActionMenuItem[]`, `variantClass` (default `"btn-purple"`), `buttonClassName` (default `""`), `disabled?`, `title?`, `ariaLabel?`, `toggleAriaLabel` (default `"More options"`), `menuAlign` (`"left" | "right"`, default `"left"`), `menuDirection` (`"down" | "up"`, default `"down"`), `testId?`, `defaultOpen?` (default `false`, for SSR menu assertions).
  - Degrade gracefully to a single `<button>` without toggle chevron when `menuItems.length === 0`.
  - Wire outside-click (`mousedown`), `Escape` key dismissal, `aria-haspopup="menu"`, `aria-expanded`, `aria-controls`, `role="menu"`, and `role="menuitem"`.

## Stage 2: Streamline `HomeScreen.tsx` WebGPU Banner
- [x] Update `frontend/src/components/HomeScreen.tsx`:
  - Keep `Download` icon import (used by PWA install at `L479` and Export Bundle at `L864`) and import `SlidersHorizontal` from `lucide-react` plus `SplitActionButton` from `./shared/SplitActionButton`.
  - Gate `showWebGpuNotice` on:
    `activeActorProvider?.type === "webgpu" && (canConfigureProviders || isWebGpuUnsupported || canOfferLowDowngrade || Boolean(relay?.webgpuAutoDowngradedFrom)) && (!noticeDismissed || Boolean(relay?.webgpuAutoDowngradedFrom))`.
  - Update supported title from `"WebGPU is pre-configured out of the box"` to `"Ready to play in your browser (WebGPU)"`.
  - Gate the `"For optimal speed, larger models, and 12k+ context, we recommend adding a Local Ollama or OpenRouter provider."` sentence inside the supported body on `canConfigureProviders`.
  - Branch unsupported body copy on `canConfigureProviders`: keep `"Add an Ollama (Browser Relay) or OpenRouter provider to start generating turns."` when `true`, and render `"Ask your server administrator to configure a provider, or switch to a WebGPU-capable browser to start generating turns."` when `false`.
  - Remove `"Try <Upgrade Model>"` (`canOfferUpgrade`, `upgradeSpec`) and `"Preload Browser Model"` (`preloadingWebGpu`, preload button).
  - Retain `"Switch to SmolLM2 1.7B Instruct (~1.8 GB)"` (`canOfferLowDowngrade`) as the low-tier OOM safety fallback: update its `disabled` expression to `switchingWebGpu || !!relay?.webgpuProgress` (removing dead `preloadingWebGpu`), and rename `preloadError` / `setPreloadError` to `switchWebGpuError` / `setSwitchWebGpuError`.
  - Compute `hasSetupAction = Boolean(canConfigureProviders && (onOpenGuidedSetup || onOpenProviders))` and `hasLowDowngradeAction = Boolean(canOfferLowDowngrade && lowSpec)`, and only render `<div className="home-webgpu-notice-actions">` when `hasSetupAction || hasLowDowngradeAction`:
    - When `canConfigureProviders && onOpenGuidedSetup`: render `<SplitActionButton>` with `primaryLabel="Guided Setup"`, `primaryIcon={<Sparkles size={13} />}`, `onPrimaryClick={onOpenGuidedSetup}`, `variantClass="btn-purple"`, `buttonClassName="btn-sm"`, `toggleAriaLabel="More setup options"`, `menuAlign="left"`, `menuDirection="down"`, and `menuItems` containing `{ id: "manual-setup", label: "Manual Setup", icon: <SlidersHorizontal size={13} />, onClick: onOpenProviders }` when `onOpenProviders` is defined (or `[]` otherwise).
    - When `canConfigureProviders && !onOpenGuidedSetup && onOpenProviders`: render a standalone `<button type="button" className="btn btn-purple btn-sm" onClick={onOpenProviders}>Manual Setup</button>`.

## Stage 3: Guided Setup Step 1 Escape Hatch
- [x] Update `frontend/src/components/providers/wizard/ModelConfigWizardModal.tsx`:
  - Add optional `initialStep?: WizardStepId` (default `"hosting"`) to `ModelConfigWizardModalProps` and initialize `useState<WizardStepId>(initialStep ?? "hosting")`.
  - In `.wizard-footer-left` when `step === "hosting"`, add `<button type="button" className="wizard-text-link" onClick={onClose} disabled={applying}>Configure manually</button>` next to `"Cancel"`.

## Stage 4: Verification Matrix & Architecture Docs
- [x] Inspect `frontend/src/styles/02-primitives.css`, `09-providers-and-models.css`, and `15-responsive.css` (confirm `.ui-split-btn__menu` renders cleanly over `.home-webgpu-notice` without CSS modifications unless strictly needed; zero `!important`, zero unused classes, no global `.btn-sm` rule).
- [x] Create `frontend/src/components/__tests__/splitActionButton.test.tsx`:
  - Verify single-button fallback when `menuItems` is `[]` (no `ui-split-btn__toggle`).
  - Verify split button renders `ui-split-btn__main`, `ui-split-btn__toggle`, `aria-haspopup="menu"`, and `aria-expanded`.
  - Verify `defaultOpen={true}` renders `role="menu"` and `role="menuitem"` (`Manual Setup`), honors `disabled`, and invokes primary/menu-item `onClick` handlers cleanly.
- [x] Update `frontend/src/components/__tests__/webgpuCapabilityUi.test.tsx`:
  - Supply `onOpenGuidedSetup` and `onOpenProviders` on `baseHomeProps`.
  - Assert `"Ready to play in your browser (WebGPU)"`, `"Guided Setup"`, `ui-split-btn__toggle`, absence of `"Try Qwen 2.5 7B Instruct"` and `"Preload Browser Model"`, retention of `"Switch to SmolLM2 1.7B Instruct"` on low tier, and `!onOpenGuidedSetup && onOpenProviders` single `"Manual Setup"` fallback.
  - Assert non-BYOP (`currentUser` non-admin + `allowUserProviders: false`): hidden when WebGPU is supported with no auto-downgrade and no `canOfferLowDowngrade`; visible when `canOfferLowDowngrade` (with `Switch` button and no setup split button); visible when unsupported or auto-downgraded with `Ask your server administrator`, no `Add an`, no `"we recommend adding"`, and `.home-webgpu-notice-actions` omitted.
- [x] Update `frontend/src/components/__tests__/modelConfigWizard.test.tsx`:
  - Assert `HomeScreen` renders the `Guided Setup` split button (`ui-split-btn__main` and `ui-split-btn__toggle`).
  - Render `ModelConfigWizardModal` wrapped in `<ProvidersContext.Provider>` and `<LocalRelayContext.Provider>` to assert `"Configure manually"` is rendered when `initialStep="hosting"` and omitted when `initialStep="connect_local"`.
- [x] Regenerate architecture docs & run full required verification inside `.worktrees/webgpu-onboarding-streamline`:
  - `npm --prefix frontend run arch:check`
  - `npm --prefix frontend run css:audit`
  - `npm --prefix frontend run build`
  - `npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `(cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check) && backend/.venv/bin/pytest backend/tests` (final pre-handoff sanity check)

## Stage 5: Planned `../cybercantina-wiki` Updates (Deferred to Merge Time)
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`:
  - Update the **WebGPU Onboarding Notice** bullet to reflect `"Ready to play in your browser (WebGPU)"`, the unified **`Guided Setup`** / **`Manual Setup`** split button, removal of Home banner preload and one-click upgrade buttons (noting pre-download lives in Guided Setup's completion step and larger browser models live in Guided Setup & post-turn speed nudges), retention of the low-tier **SmolLM2 1.7B** safety fallback & auto-downgrade note, and hiding the supported notice for non-BYOP users.
- [x] `../cybercantina-wiki/Providers-Models-and-Embeddings.md`:
  - Align the Guided Setup entry-point wording (`Guided Setup` split button → `Manual Setup`) where the Home Deck WebGPU banner is referenced.
- [x] Confirm `frontend/src/components/world/mechanics/mechanicsCatalog.ts` needs no changes (onboarding provider UI is not a game mechanic).
- [x] Verify wiki edits with `git -C ../cybercantina-wiki diff` at merge time.
