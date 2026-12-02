---
feature: webgpu-onboarding-streamline
target_version: 0.71.0
document_type: frd
status: completed
last_updated: 2026-12-02
---

# Feature Requirements Document (FRD)
## Streamlined Home Deck WebGPU Onboarding Banner & Guided Setup Split Button

**Status:** Completed (`0.71.0`)  
**Scope:** Frontend (`HomeScreen`, reusable `SplitActionButton`, `ModelConfigWizardModal` Step 1 escape hatch, modular styles & Vitest tests)  

---

## 1. Problem Statement

When a user logs in with a globally preconfigured (or default) `webgpu` Actor provider, the Home Deck onboarding notice (`home-webgpu-notice` in `frontend/src/components/HomeScreen.tsx`) currently presents up to **four** competing action buttons across multiple visual accents and conflicting intents:

1. **Dual-accent tug-of-war:** `Guided Setup` (`btn-purple`) sits immediately beside `Add Optimal Provider` / `Configure Providers (Admin)` (`btn-amber`). Both buttons route to the exact same Providers tab (`App.tsx` `onOpenGuidedSetup` vs. `onOpenProviders`, differing only by `initialOpenWizard: true | false`).
2. **Vague jargon:** `"Add Optimal Provider"` does not communicate to a new user what makes a provider "optimal" or how it relates to `"Guided Setup"`.
3. **Conflicting WebGPU micro-actions:** When WebGPU is supported, two additional buttons can appear:
   - `Try <Upgrade Model> (~X.X GB, 8k ctx)` (with the same `<Sparkles />` icon as `Guided Setup`) contradicts the banner body's recommendation to add Local Ollama or OpenRouter, and arrives prematurely before the user has even played Turn 1 (upgrading WebGPU models is already offered inside `WizardModelsStep.tsx` and via post-turn `webgpuSpeedNudge` toasts in `LocalRelayContext.tsx`).
   - `Preload Browser Model` omits which model it downloads, risks bandwidth/quota waste if clicked alongside `Try <Upgrade Model>`, and duplicates the better-timed `"Optional: Pre-download browser model now"` card in `WizardReviewStep.tsx` (while Turn 1 already auto-downloads with a live progress toast).
4. **Misleading non-BYOP visibility:** Regular users when `allow_user_providers` is disabled (`!canConfigureProviders`) still see the supported WebGPU banner recommending that they add a Local Ollama or OpenRouter provider—even though provider configuration controls are hidden from them.

---

## 2. Settled Requirements & UX Contract

### 2.1 Split Action Button (`Guided Setup ▾`)
Replace the separate `Guided Setup` and `Add Optimal Provider` / `Configure Providers (Admin)` buttons on `HomeScreen.tsx` with a single violet split button (`variantClass="btn-purple"`, `buttonClassName="btn-sm"` built on existing `.ui-split-btn*` primitives in `frontend/src/styles/02-primitives.css`, with `menuAlign="left"` and `menuDirection="down"`):
- **Primary segment:** `<Sparkles size={13} /> Guided Setup` → invokes `onOpenGuidedSetup`.
- **Dropdown toggle (`▾`) & menu item:** Unified label **`Manual Setup`** for both regular BYOP users and admins → invokes `onOpenProviders` (opening Admin → Providers for admins, or Profile → Preferences → Providers for BYOP users).
- **Prop-presence fallbacks (when `canConfigureProviders` is `true`):**
  - `onOpenGuidedSetup && onOpenProviders`: render `<SplitActionButton>` (`Guided Setup` primary + `Manual Setup` dropdown item).
  - `onOpenGuidedSetup && !onOpenProviders`: render `<SplitActionButton>` with `menuItems={[]}` (degrades gracefully to a single `Guided Setup` button without the dropdown chevron).
  - `!onOpenGuidedSetup && onOpenProviders`: render a single `<button type="button" className="btn btn-purple btn-sm">` labeled `Manual Setup` invoking `onOpenProviders`.
  - Neither handler present (or `!canConfigureProviders`): omit setup buttons.

### 2.2 Removal of `Preload Browser Model` & `Try <Upgrade Model>` from Home Banner
- **Remove `"Preload Browser Model"`** (`preloadingWebGpu`, preload button, and preload action handler) from `HomeScreen.tsx`. Pre-downloading remains available inside Guided Setup (`WizardReviewStep.tsx` `"Optional: Pre-download browser model now"`), and Turn 1 automatically downloads and caches the active model with the `LocalRelayContext` progress toast.
- **Remove `"Try <Upgrade Model>"`** (`canOfferUpgrade`, `upgradeSpec`, and upgrade action button) from `HomeScreen.tsx`. Selecting larger WebGPU models remains available in `WizardModelsStep.tsx` and via the post-turn `webgpuSpeedNudge` toast.
- **Retain `"Switch to SmolLM2 1.7B (~1.8 GB)"`** (`canOfferLowDowngrade`) strictly as an OOM safety fallback on low-tier devices that were not already auto-downgraded, alongside the passive `"Automatically switched from ..."` subnote whenever `relay?.webgpuAutoDowngradedFrom` is set.

### 2.3 Non-BYOP (`!canConfigureProviders`) Visibility, Actions & Copy
- **Hide banner when WebGPU is supported and healthy:** When `!canConfigureProviders` (non-admin user and `allow_user_providers` is false) and WebGPU is supported with neither an auto-downgrade notice nor a low-tier OOM fallback (`!isWebGpuUnsupported && !canOfferLowDowngrade && !relay?.webgpuAutoDowngradedFrom`), **do not render** `home-webgpu-notice`.
- **Visibility expression:**
  ```ts
  const showWebGpuNotice =
    activeActorProvider?.type === "webgpu" &&
    (canConfigureProviders ||
      isWebGpuUnsupported ||
      canOfferLowDowngrade ||
      Boolean(relay?.webgpuAutoDowngradedFrom)) &&
    (!noticeDismissed || Boolean(relay?.webgpuAutoDowngradedFrom));
  ```
- **Conditional action bar:** Render `.home-webgpu-notice-actions` **only** when at least one action control will render (`hasSetupAction || hasLowDowngradeAction`), avoiding empty `margin-top: 10px` spacing when `!canConfigureProviders` and `!canOfferLowDowngrade`.
- **Role-appropriate body copy:**
  - Supported body when `canConfigureProviders` is `true`: keep model/cache/context summary plus `"For optimal speed, larger models, and 12k+ context, we recommend adding a Local Ollama or OpenRouter provider."`
  - Supported body when `canConfigureProviders` is `false` (shown only when `webgpuAutoDowngradedFrom` or `canOfferLowDowngrade` is active): show the model/cache/context summary **without** the `"we recommend adding a Local Ollama or OpenRouter provider"` sentence.
  - Unsupported body when `canConfigureProviders` is `true`: `"<reason> Add an Ollama (Browser Relay) or OpenRouter provider to start generating turns."` (preserving non-duplication of `OpenRouter` when already present in `capabilities.reason`).
  - Unsupported body when `canConfigureProviders` is `false`: `"<reason> Ask your server administrator to configure a provider, or switch to a WebGPU-capable browser to start generating turns."`

### 2.4 Banner Copy Refinement
- **Supported title:** Change `"WebGPU is pre-configured out of the box"` → **`"Ready to play in your browser (WebGPU)"`**.
- **Unsupported title:** Keep **`"WebGPU is unavailable on this browser or GPU"`**.

### 2.5 Guided Setup Step 1 Escape Hatch (`ModelConfigWizardModal.tsx`)
- When `step === "hosting"` (Step 1) in `ModelConfigWizardModal.tsx`, render a subtle **`Configure manually`** text-link button (`className="wizard-text-link"`) beside `"Cancel"` in `.wizard-footer-left` that closes the wizard (`onClose`), landing the user directly on the underlying Admin/Profile Providers tab.

---

## 3. Non-Goals

- No backend or API changes.
- No changes to `WizardReviewStep.tsx` pre-download behavior, `WizardModelsStep.tsx` WebGPU tier options, or `LocalRelayContext.tsx` auto-downgrade / post-turn speed-nudge logic.
- No changes to `ProviderEditor.tsx` WebGPU hardware diagnostics.
- No changes to `SplitSaveButton.tsx` or existing Save & Close split buttons.
- No changes to in-app `mechanicsCatalog.ts` (onboarding provider UX is not a game mechanic).

---

## 4. Acceptance Criteria (State Matrix)

| State | Banner Visible? | Title | Action Controls |
|---|---|---|---|
| **1. BYOP / Admin, WebGPU supported (normal/high GPU)** | Yes (dismissible) | `Ready to play in your browser (WebGPU)` | `[ ✨ Guided Setup \| ▾ ]` (`Manual Setup`) + `×` dismiss. No `Try <Model>`, no `Preload Browser Model`. |
| **2. BYOP / Admin, WebGPU supported, low-tier GPU (`canOfferLowDowngrade`)** | Yes (dismissible) | `Ready to play in your browser (WebGPU)` | `[ ✨ Guided Setup \| ▾ ]` (`Manual Setup`) + `Switch to SmolLM2 1.7B Instruct (~1.8 GB)` + `×` dismiss. |
| **3. BYOP / Admin, WebGPU unsupported** | Yes (dismissible) | `WebGPU is unavailable on this browser or GPU` | `[ ✨ Guided Setup \| ▾ ]` (`Manual Setup`) + `×` dismiss. |
| **4. Non-BYOP user (`!canConfigureProviders`), WebGPU supported (no auto-downgrade, no `canOfferLowDowngrade`)** | **No** | — | — |
| **5. Non-BYOP user, WebGPU unsupported, auto-downgraded, or `canOfferLowDowngrade`** | Yes (dismissible) | Unsupported or `Ready to play in your browser (WebGPU)` | No setup split button; shows low-tier `Switch` when `canOfferLowDowngrade` (requires `allow_user_model_overrides`), otherwise passive info/auto-downgrade subnote with `.home-webgpu-notice-actions` omitted + `×` dismiss. |
| **6. Guided Setup Step 1 (`step === "hosting"`)** | Modal | `Guided Model Setup` | Footer `.wizard-footer-left` includes `Cancel` and `Configure manually` (`wizard-text-link`), closing wizard onto Providers tab (not rendered on Steps 2+). |
