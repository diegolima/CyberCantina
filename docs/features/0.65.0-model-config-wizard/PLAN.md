---
feature: model-config-wizard
target_version: 0.65.0
document_type: plan
status: completed
last_updated: 2026-12-01
---

# Implementation Plan — Guided Model Configuration Wizard

## Phase 0: Worktree & Feature Package (Approved)
- [x] Create isolated worktree `.worktrees/model-config-wizard` on branch `feat/model-config-wizard`
- [x] Author `FRD.md` (`docs/features/TBD-model-config-wizard/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-model-config-wizard/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-model-config-wizard/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

---

## Phase 1: Web Research, Pure Wizard Data, Presets & Curated Matchers
- [x] **Conduct live web research before authoring `curatedModelSuggestions.ts`** (never rely on static internal knowledge):
  - Search public creative writing, roleplay, and structured-JSON benchmarks & community consensus (EQ-Bench Creative Writing v3, EQ-Bench 3, OpenRouter RP charts, local RP community VRAM-tier feedback).
  - Search official provider catalogs/documentation (OpenRouter, NanoGPT, OpenAI, DeepSeek, Groq, Google Gemini, Ollama library) to verify exact model slugs/prefixes and Ollama pull tags.
- [x] Create `frontend/src/components/providers/wizard/wizardTypes.ts`:
  - Define dynamic step sequence (`"hosting" | "connect_local" | "connect_cloud" | "models" | "review" | "done"`), hosting selections (mutually exclusive `"zero_install"` vs. multi-selectable `localSelected` + `cloudSelected`), local placement (`"server" | "browser"`), assistant strategy (`"mirror" | "same_provider" | "hybrid_local"`), budget preset profiles (`"cloud" | "local" | "webgpu"`), and unified wizard state types.
- [x] Create `frontend/src/components/providers/wizard/wizardPresets.ts`:
  - `LOCAL_DAEMON_PRESETS` (`ollama`, `lmstudio`, `koboldcpp`, `llamacpp`, `vllm_custom`) with `supportsBrowserRelay` capability flag, default URLs/ports, and plain-English descriptions.
  - `CLOUD_PROVIDER_PRESETS` split into native tier (`openrouter`, `nanogpt`, `aihorde`) and direct OpenAI-compatible tier (`openai`, `deepseek`, `groq`, `gemini`, `custom`) with default URLs, key-page hints/URLs, and anonymous-key support flags.
  - `OLLAMA_PULL_RECOMMENDATIONS` grouped by hardware tier (`8 GB VRAM`, `12–16 GB VRAM`, `24 GB+ VRAM`) informed by Phase 1 research.
  - Pure helpers:
    - `buildDockerProbeCandidates(rawUrl)`: returns `[localhostUrl, hostDockerInternalUrl]` when `rawUrl` targets loopback in Admin `scope === "system"`, avoiding duplicate probes for custom LAN hosts.
    - `detectMatchingExistingProvider(providers, scope, targetType, normalizedBaseUrl)`: finds an existing reusable provider in scope without touching unrelated providers.
    - `findHealthyOllamaProviders(providers, status, scope)`: discovers enabled, reachable `ollama` / `browser_ollama` providers with `chat_models.length > 0` accessible in `scope` so Cloud-only runs surface them automatically in Step 3.
    - `areMemoryBudgetsCustomized(values)`: compares `working_memory_turns`, `episodic_chunk_size`, `recall_budget_prose_tokens`, and `actor_profile.max_tokens` against stock defaults (`12`, `6`, `450`, `1024`).
    - `computeRecommendedSettings(...)`: builds updated `AppSettings` or `UserModelSettingsPayload` (selecting `"parallel"` only when both Actor and Clerk are non-AI-Horde cloud endpoints, enforcing `"sequential"` for local/WebGPU/AI Horde/Hybrid Cloud+Local, preserving `clerk_mirrors_actor: true` for WebGPU, applying optional budget presets, and pausing `model_routing.enabled` only if explicitly checked).
- [x] Create `frontend/src/components/providers/wizard/curatedModelSuggestions.ts`:
  - Populate ordered candidate matchers (`CuratedModelSlot`) from Phase 1 web research (documenting search date and sources in a header comment) for Storyteller (`actor`) and Assistant (`clerk`) across `openrouter`, `nanogpt`, `openai_compat` presets (`openai`, `deepseek`, `groq`, `gemini`), `ollama` / `browser_ollama`, `aihorde`, and `webgpu`.
  - Pure resolver `resolveCuratedSuggestions({ providerType, presetId, chatModels, modelsInfo, role })` matching strictly against live probed `chat_models` (plus sorting AI Horde models by active `workers`), never surfacing absent/dead model IDs.

---

## Phase 2: Shared `<OllamaEnvGuide>`, Probe Disambiguation, Wizard UI & Styling
- [x] Update `frontend/src/local/types.ts` (`corsConfirmed?: boolean`) and `frontend/src/local/ollamaDriver.ts` (`isSecureContextForRelay()` + 1.5 s `no-cors` disambiguation inside `probeBrowserOllama`).
- [x] Create `frontend/src/components/providers/OllamaEnvGuide.tsx` (and refactor `ProviderEditor.tsx` to use it):
  - Pure helper `detectClientOs()` checking `navigator.userAgentData?.platform` → `navigator.platform` / `navigator.userAgent` → `"windows"` fallback (SSR-safe).
  - Parameterized by `envVars: ReadonlyArray<{ name: string; value: string }>` so the same 3-tab UI (**Windows**, **macOS**, **Linux**) serves both `OLLAMA_ORIGINS` (CORS) and `OLLAMA_MAX_LOADED_MODELS=2` (separate local Ollama models).
  - Copyable, accurate instructions per OS: Windows `setx` + tray restart (with secondary manual PowerShell note), macOS `launchctl setenv` + menu-bar restart, and Linux systemd override (`systemctl edit ollama.service` + restart) alongside manual `ollama serve`.
- [x] Create step components under `frontend/src/components/providers/wizard/`:
  - `WizardHostingStep.tsx`: Step 1 cards (`"I don't have anything set up"` mutually exclusive; `"I have a local AI server"` + `"I want to use a cloud AI service"` multi-selectable with checkmark state and pairing hint), live `probeWebGpuCapabilities()` check, unsupported-WebGPU 3-way fallback menu (AI Horde / Cloud / Ollama install), `LOCAL_DAEMON_PRESETS` + placement selector (Admin Docker/Browser Relay distinction and Profile BYOP SSRF/Ollama-only Browser Relay notice), and two-tier `CLOUD_PROVIDER_PRESETS` selector.
  - `WizardConnectStep.tsx`: Reusable connection step for `connect_local` and `connect_cloud` (running Local first then Cloud when both are selected, with *"Skip local and continue with Cloud only"* escape link on `connect_local`): existing-provider reuse selector (*Reuse existing* vs *Create new*), URL/API key inputs, Profile BYOP `credentialStoreMode`-governed storage checkbox + HTTPS mixed-content / AI Horde warnings, upfront `!isSecureContextForRelay()` warning for `browser_ollama`, single **"Test Connection"** button (including `localhost` → `host.docker.internal` fallback for Admin server-local daemons and `corsConfirmed`-aware `<OllamaEnvGuide>`).
  - `WizardModelsStep.tsx`: Step 3 Storyteller (`Primary`) + Assistant (`Auxiliary`) pickers, live-filtered curated quick-pick cards with explicit disclaimer + full searchable model picker, Ollama VRAM-tiered `ollama pull` drawer + `"Re-check models"` button, single-GPU VRAM-thrash warning + `run_on_cpu` toggle + `<OllamaEnvGuide>` (`OLLAMA_MAX_LOADED_MODELS=2`) when splitting local Ollama models, automatic inclusion of pre-existing healthy Ollama providers on Cloud-only runs as `Local Ollama (save costs)` (plus lightweight *"Want to add a local Ollama assistant?"* link to insert `connect_local` when none exists), and Hybrid defaults labeled `Local <Daemon> (save costs)` when both Local + Cloud are verified (with multi-user `browser_ollama` warning for Admins).
  - `WizardReviewStep.tsx`: Step 4 plain-English review summary, opt-in *"Apply recommended memory & output budgets"* toggle, active Situational Model Routing warning + unchecked-by-default pause toggle, and `"You're all set!"` post-Apply completion view (**Done**, **Fine-tune in Models**, and optional **Pre-download model now** for WebGPU via `relay.preloadWebGpu`).
  - `ModelConfigWizardModal.tsx`: modal shell with dynamic step progress header (`Hosting` → `[Connect Local]` → `[Connect Cloud]` → `Models` → `Review` → `Done`), `useModalDialog`, `useOverlayBackHandler` (priority `20`), resilient sequential provider creation + settings persistence, and `onWizardApplied` state synchronization.
- [x] Add wizard and `<OllamaEnvGuide>` tab styles to `frontend/src/styles/09-providers-and-models.css` using tokens from `00-tokens.css` (aligned to `620px`/`820px`/`1100px`, zero `!important`, zero unused classes).

---

## Phase 3: Entry Points & Parent State Synchronization
- [x] Update `frontend/src/components/providers/ProvidersManager.tsx`:
  - Add assistive `"Help me choose"` (`Sparkles`) button in editable section headers (`System providers` in Admin; `Your personal providers` in Profile when `canAddPersonal` is true) and inside zero-provider empty states.
  - Accept optional `initialOpenWizard?: boolean`, `onWizardOpenChange?: (open: boolean) => void`, `onOpenModelsTab?: () => void`, and wizard settings props/callbacks (`appSettingsForm` / `profileSettings` + `onWizardApplied`).
- [x] Update `frontend/src/components/auth/AdminModal.tsx` and `frontend/src/components/auth/AdminModelsTab.tsx`:
  - Thread `initialOpenWizard`, `appSettingsForm`, `setAppSettingsForm`, `onSettingsUpdated`, and `disableEscape` coordination while the wizard modal is open.
  - Add `"Help me choose"` CTA alongside `"Open Providers"` in `AdminModelsTab`'s zero-provider empty state.
- [x] Update `frontend/src/components/auth/ProfileModal.tsx` and `frontend/src/components/auth/ProfilePreferencesTab.tsx`:
  - Thread `initialOpenWizard` and `disableEscape` coordination when `!singleUserMode && allowUserProviders`.
  - Add `"Help me choose"` CTA in `ProfilePreferencesTab` when BYOP is enabled and `providerStore.providers.length === 0`.
  - Implement `applyExternalProfileSettings(updated)` in `ProfilePreferencesTab` to update `modelSettings`, `draft`, and `lastPersistedSigRef` atomically so debounced auto-save never overwrites wizard changes.
- [x] Update `frontend/src/components/HomeScreen.tsx`, `frontend/src/components/AppModals.tsx`, and `frontend/src/App.tsx`:
  - Wire a `"Guided Setup"` CTA in `HomeScreen` when `showWebGpuNotice && canConfigureProviders` that opens `AdminModal` (admins) or `ProfileModal` (BYOP users) with `initialOpenWizard: true`.

---

## Phase 4: Tests, Architecture Docs & Full Verification
- [x] Create `frontend/src/components/__tests__/modelConfigWizard.test.tsx`:
  - Unit tests for pure helpers: `LOCAL_DAEMON_PRESETS` (`supportsBrowserRelay` flags), `detectClientOs` (Windows/macOS/Linux detection + Windows fallback), `buildDockerProbeCandidates`, `detectMatchingExistingProvider`, `findHealthyOllamaProviders` (scope + reachability + non-empty chat models), `resolveCuratedSuggestions` (live filtering, AI Horde worker sorting, never emitting missing IDs), `areMemoryBudgetsCustomized`, `computeRecommendedSettings` (WebGPU forced mirror, Hybrid Local+Cloud `"sequential"` dispatch invariant, pure Cloud `"parallel"` dispatch, Profile BYOP omitting admin-only dispatch mode, routing pause opt-in).
  - SSR (`ReactDOMServer.renderToStaticMarkup`) assertions for `<OllamaEnvGuide>` (tabs + Windows default + `OLLAMA_ORIGINS` & `OLLAMA_MAX_LOADED_MODELS`), `ProvidersManager` (`"Help me choose"` button in Admin & Profile BYOP, hidden when BYOP disabled), `AdminModelsTab` zero-provider wizard CTA, `HomeScreen` banner CTA, and each wizard step/completion screen (including dual Local+Cloud stepper, `"I don't have anything set up"` wording, and `"save costs"` copy).
- [x] Run full verification suite inside `.worktrees/model-config-wizard/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned `../cybercantina-wiki` Updates (Deferred Until Merge)
Record only during worktree implementation; apply and commit in `../cybercantina-wiki` (`master`) at merge time:
1. `Providers-Models-and-Embeddings.md`:
   - Document the `"Help me choose"` Guided Setup Wizard across both **Admin Settings → Providers** and **Profile → Preferences → Providers** (BYOP), including `"I don't have anything set up"` (WebGPU + fallbacks), simultaneous Local + Cloud selection, local daemon presets (Docker auto-detection & OS-tabbed Ollama Browser Relay guide + Ollama-only relay note), cloud presets, curated suggestions, automatic healthy-Ollama pairing, and opt-in budget presets.
2. `First-Campaign-and-Interface-Tour.md`:
   - Document launching the Guided Setup Wizard from the Home onboarding banner on fresh installs.
3. `Connecting-Cloud-Models-via-OpenRouter.md`:
   - Update **Tier 4: The Hybrid Cloud/Local Setup** to recommend **Local Ollama** (removing WebGPU from the Cloud Clerk recommendation) and link the Guided Setup Wizard for Hybrid configuration.
