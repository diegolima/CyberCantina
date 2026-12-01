---
feature: model-config-wizard
target_version: 0.65.0
document_type: review
status: completed
last_updated: 2026-12-01
---

# Pre-Implementation Architectural Review — Guided Model Configuration Wizard

## Architectural Traps & Mitigations

### 1. Admin (`system`) vs. Profile BYOP (`user`) SSRF & Credential Storage Matrix
- **Trap:** Backend `normalize_base_url` (`backend/app/security/url_policy.py`) and provider routes (`backend/app/routers/providers.py`) enforce `allow_private = (scope == "system")`:
  - Personal BYOP (`scope === "user"`) rejects loopback and private LAN addresses (`localhost`, `127.0.0.1`, `host.docker.internal`, RFC1918) for `ollama` and `openai_compat` with `422 blocked_by_policy`.
  - `browser_ollama` requires loopback (`localhost`, `127.0.0.1`, `[::1]`) and runs purely via browser relay (`probeBrowserOllama`).
  - `provider_credential_store` (`server_only`, `prefer_server`, `prefer_browser`, `browser_only`) constrains whether personal BYOP providers may store keys in `credentialVault.ts` (`credential_storage: "browser"`) vs. server DB.
  - When `credential_storage === "browser"`, AI Horde requires a real API key (`requireToken: true`), whereas server-stored AI Horde supports the anonymous `0000000000` fallback. Furthermore, HTTPS pages block `http://` non-loopback `openai_compat` requests in browser-only storage mode (mixed content).
  - Under `singleUserMode === true`, `0.63.0` hides personal Providers/Models from Profile and makes Admin `AppSettings` the sole source of truth.
- **Mitigation:**
  - Parameterize the wizard explicitly by `scope: "system" | "user"` and `credentialStoreMode: ProviderCredentialStoreMode`.
  - In `scope === "user"`, never offer server-side `localhost` / `host.docker.internal` probes; route local Ollama strictly to `browser_ollama`, and mark non-Ollama local daemons (`supportsBrowserRelay: false`) as unsupported for Browser Relay unless the user provides a public `https://` endpoint.
  - Enforce the same credential storage lock/checkbox semantics, mixed-content warning, and AI Horde browser-key validation as `ProviderEditor.tsx`, saving browser-stored keys via `setProviderCredential(relay?.currentUserId, created.id, token)` and calling `relay?.refreshProviders()`.

### 2. Simultaneous Local + Cloud Stepper, Healthy Ollama Auto-Discovery & Hybrid Dispatch
- **Trap:** Allowing users to select both **Local** and **Cloud** upfront (or pairing Cloud with a pre-existing healthy Ollama provider automatically) introduces four subtle edge cases:
  1. **Sequential vs. Parallel Dispatch:** Phase 3 character cognition and Phase 5 post-turn per-character agents always execute on the *Clerk* model. Setting `agent_dispatch_mode: "parallel"` just because the Storyteller is Cloud causes concurrent requests to queue-timeout on a single local GPU (whether Ollama, LM Studio, KoboldCpp, llama.cpp, or vLLM).
  2. **Stale or Unhealthy Pre-Existing Ollama:** On the Cloud-only branch, auto-including a pre-existing Ollama provider that is disabled, unreachable, or has `0` chat models would present a broken Clerk option with no models. Conversely, making the user click an extra button when a healthy Ollama is *already* connected creates unnecessary friction.
  3. **Local Setup Failure Dead-End in Dual Mode:** If a user checks both Local + Cloud in Step 1 and hits a firewall/CORS blocker on `Connect Local`, forcing them back to Step 1 risks wiping their Cloud choice or trapping them.
  4. **Partial Failure & Multi-User Warning:** Creating two new providers in one pass can fail on the second provider or settings save, leaving duplicates on retry; and selecting `browser_ollama` as a shared system Clerk in multi-user Admin mode breaks players without local Ollama.
- **Mitigation:**
  - Compute recommended `agent_dispatch_mode` in a pure helper (`computeRecommendedSettings`): return `"parallel"` **only** when both Actor and Clerk resolve to non-AI-Horde cloud endpoints (`openrouter`, `nanogpt`, `openai_compat` cloud); return `"sequential"` whenever either role uses `ollama`, `browser_ollama`, `webgpu`, `aihorde`, or local `openai_compat`.
  - Extract a pure `findHealthyOllamaProviders(providers, status, scope)` helper that only surfaces an existing `ollama` / `browser_ollama` provider when `p.is_enabled`, accessible in `scope` (`scope === "system"` or `scope === "user"` / usable system provider), and `status[p.id]?.result?.reachable === true` with `chat_models.length > 0` (triggering a background probe or showing cached models seamlessly).
  - Add a *"Skip local and continue with Cloud only"* action on `Connect Local` when both Local and Cloud are selected so users can cleanly drop the local leg without losing state.
  - Display an explicit multi-user warning in Admin when `!singleUserMode` and the chosen Clerk uses `browser_ollama`.
  - During Apply, track created/reused provider IDs in step order so if a second provider or settings save fails, retry reuses the already-created provider ID instead of creating duplicates.

### 3. OS-Tabbed `<OllamaEnvGuide>`, CORS Disambiguation & Secure Context Check
- **Trap:**
  - `ProviderEditor.tsx` currently stacks macOS, Linux, and Windows `OLLAMA_ORIGINS` commands simultaneously, and two fail in common installs (Windows `$env:` collides with tray app; Linux `ollama serve` collides with `ollama.service`; macOS `launchctl setenv` needs menu-bar restart).
  - Fetch `mode: "cors"` throws an opaque `TypeError` for both CORS blocks and stopped daemons; showing raw CORS setup when Ollama isn't even running confuses users, while failing to offer it if privacy shields block `no-cors` hides the fix.
  - Browser Relay (`browser_ollama`) requires `window.isSecureContext` (`https://` or `localhost`/`127.0.0.1` for the CyberCantina page itself); serving CyberCantina on plain `http://192.168.x.x` blocks loopback `fetch` calls via Private Network Access policy.
  - Splitting an Ollama provider across two distinct local models requires `OLLAMA_MAX_LOADED_MODELS=2` (even when Clerk has `run_on_cpu`, Ollama still counts two loaded slots).
  - Node-only Vitest renders components without `window`/`navigator` globals.
- **Mitigation:**
  - Add a 1.5 s best-effort `fetch(..., { mode: "no-cors" })` check in `probeBrowserOllama` when `mode: "cors"` throws `TypeError`, setting `corsConfirmed: true` if `no-cors` resolves and `false` otherwise. Auto-expand `<OllamaEnvGuide>` when `corsConfirmed === true`, and keep it behind a collapsible *"Already running? Show CORS setup"* toggle when `false`.
  - Export `isSecureContextForRelay()` from `ollamaDriver.ts` and surface an upfront inline warning before testing when `!isSecureContextForRelay()`.
  - Extract pure SSR-safe `detectClientOs(nav?)` (defaulting to `"windows"` when undetermined) and generalize `<OllamaEnvGuide envVars={...} />` with 3 tabs (**Windows**, **macOS**, **Linux**) used for `OLLAMA_ORIGINS` in `WizardConnectStep.tsx` / `ProviderEditor.tsx` and for `OLLAMA_MAX_LOADED_MODELS=2` (preserving `OLLAMA_ORIGINS` in manual CLI if Browser Relay) in `WizardModelsStep.tsx`.

### 4. `HomeScreen` Launch Path & `ProvidersProvider` Ownership
- **Trap:** `HomeScreen.tsx` renders outside `ProvidersProvider`. Mounting a separate `ProvidersProvider` inside `HomeScreen` for the `"Guided Setup"` banner button would split store caches from `AdminModal` / `ProfileModal` and prevent `"Fine-tune in Models"` from jumping directly into the Models tab.
- **Mitigation:**
  - Keep `ProvidersProvider` owned by `AdminModal` and `ProfileModal` (`ProvidersProvider probeSystem={false}` in Profile).
  - Thread `initialOpenWizard?: boolean` through `App.tsx` → `AppModals.tsx` → `AdminModal.tsx` / `ProfileModal.tsx` → `ProvidersManager.tsx` (consumed once via a `useEffect` / ref guard so switching tabs later does not re-open the wizard).
  - For `HomeScreen` `"Guided Setup"`, admins open `AdminModal` (`initialTab="providers"`, `initialOpenWizard=true`) and non-admin BYOP users open `ProfileModal` (`initialTab="preferences"`, `initialSubTab="providers"`, `initialOpenWizard=true`), preserving existing `0.63.0` single-user routing to Admin.

### 5. Profile Auto-Save Race Prevention & Admin Optimistic Concurrency
- **Trap:** `ProfilePreferencesTab.tsx` runs a debounced auto-save `useEffect` gated by `lastPersistedSigRef` and `pendingPayloadRef`. If `ModelConfigWizardModal` calls `api.updateProfileModels(...)` directly without updating `ProfilePreferencesTab`'s `draft`, `modelSettings`, and `lastPersistedSigRef`, the debounced effect in `ProfilePreferencesTab` will either overwrite the wizard's saved models with the old `draft` or keep stale UI state. On the Admin side, `AdminModal.tsx` sends `settings_revision` for optimistic concurrency and updates `App.tsx` via `onSettingsUpdated`.
- **Mitigation:**
  - Pass an `onWizardApplied` callback from `AdminModelsTab` / `AdminModal` and `ProfilePreferencesTab`:
    - In **Admin**: update `appSettings` via `api.updateSettings(nextSettings)`, then update `AdminModal`'s `appSettingsForm` state and invoke `onSettingsUpdated(updated)` so `App.tsx` (including `effectiveActorModel` and `profileModels`) refreshes immediately.
    - In **Profile BYOP**: pass the saved `ProfileModelSettingsResponse` from `api.updateProfileModels(...)` back into `ProfilePreferencesTab`, where a dedicated `applyExternalProfileSettings(updated)` handler clears any pending debounce timer, updates `lastPersistedSigRef.current` to the newly saved signature, and updates `modelSettings` + `draft` atomically.
  - Also sync `providerStore.refresh()` / newly created providers and `api.reportClientProbe` for browser-local providers so `ModelDeck` and `ModelPicker` see probed models immediately on `"Fine-tune in Models"`.

### 6. Build-Time Web Research & Live Catalog Matching Against Model Drift
- **Trap:** Relying on stale internal model memory produces wrong or discontinued slugs, while hardcoding unverified IDs in the UI causes 404s when a provider uses different naming or an Ollama user hasn't pulled a model yet.
- **Mitigation:**
  - Conduct fresh web searches at the start of Phase 1 before authoring `curatedModelSuggestions.ts`, checking **both** public benchmarks/community RP consensus (EQ-Bench Creative Writing v3, EQ-Bench 3, OpenRouter RP charts, local RP forums) **and** official provider model catalogs/docs (OpenRouter, NanoGPT, OpenAI, DeepSeek, Groq, Google Gemini, Ollama library) to verify exact model slugs/prefixes. Document the search date and sources in `curatedModelSuggestions.ts`.
  - Evaluate curated candidate matchers strictly against the provider's **live probed `chat_models`** array—never display a clickable model absent from `chat_models`.
  - For **Local Ollama**, when `chat_models.length === 0` (or inside an expandable *"Want recommendations to pull?"* drawer), render copyable `ollama pull <tag>` commands grouped by VRAM tier (`8 GB`, `12–16 GB`, `24 GB+`) paired with an in-step **"Re-check models"** button.

### 7. Customized Memory Budget Detection, Routing Safety, Modal Nesting & Vitest
- **Trap:** Unconditionally writing preset memory budgets could wipe deliberate user tuning; applying models while `model_routing.enabled === true` hides changes; and opening `ModelConfigWizardModal` over `AdminModal` / `ProfileModal` risks closing the parent modal on Escape/Back. Meanwhile, `css:audit` rejects `!important` and unused classes, and Vitest runs in Node without `jsdom`.
- **Mitigation:**
  - Implement pure `areMemoryBudgetsCustomized(values)` comparing `working_memory_turns` (`12`), `episodic_chunk_size` (`6`), `recall_budget_prose_tokens` (`450`), and `actor_profile.max_tokens` (`1024`) against stock defaults; default the Review opt-in toggle to `!areMemoryBudgetsCustomized(...)`.
  - Surface an unchecked-by-default pause toggle whenever `model_routing?.enabled === true`.
  - Register `useOverlayBackHandler({ id: "model-config-wizard", isOpen: true, priority: 20, onClose })` inside `ModelConfigWizardModal` and coordinate `disableEscape` on `AdminModal` / `ProfileModal`.
  - Keep pure logic in TypeScript helpers under `frontend/src/components/providers/wizard/` + `frontend/src/components/providers/OllamaEnvGuide.tsx` (`detectClientOs`) so Vitest tests cover every branch alongside `ReactDOMServer.renderToStaticMarkup`, and place all CSS cleanly in `frontend/src/styles/09-providers-and-models.css`.
