---
feature: model-config-wizard
target_version: 0.65.0
document_type: frd
status: completed
last_updated: 2026-12-01
---

# Feature Requirements Document — Guided Model Configuration Wizard ("Help me choose")

## 1. Overview & Motivation

Even after the `0.62.0` / `0.63.0` Admin & Profile UX polish, setting up CyberCantina requires newcomers to cross two separate tabs (**Providers** → **Models**) and understand internal terminology (`Browser Relay`, `OpenAI-Compatible`, `Primary` vs. `Auxiliary`, `Clerk Mirrors Actor`, `Sequential` vs. `Parallel`, `shader-f16`). Non-power users frequently stall before their first turn or misconfigure single-GPU / hybrid setups (e.g., splitting local Ollama models without understanding VRAM reloads, or leaving Docker `localhost` URLs broken).

This feature introduces an outcome-driven, multi-step **Guided Model Setup Wizard** (`"Help me choose"`) that walks both **administrators** and **Bring-Your-Own-Provider (BYOP) users** from plain-English hosting choices through live connection verification, curated role-matched model selection, and sensible turn/memory tuning in a single flow.

### Explicit Non-Goals
- **Not replacing power-user editors:** `ProviderEditor`, `ModelDeck`, `ModelRoutingPanel`, and `ProfileBehaviorCards` remain the full-control configuration surfaces.
- **No backend schema or database migrations:** All provider CRUD, draft probing, and settings updates use existing endpoints (`/api/providers*`, `/api/settings`, `/api/profile/models`).
- **No non-Ollama OpenAI-compatible Browser Relay in this increment:** Only `browser_ollama` supports client-side Browser Relay today. The wizard uses a capability-flagged preset table (`supportsBrowserRelay`) so future OpenAI-compatible browser relay support plugs in cleanly, while clearly explaining the current Ollama-only limit.
- **No forced post-setup popup:** `InitialSetupScreen` completes normally without interrupting users with an unsolicited modal.

---

## 2. Scopes & Entry Points

### 2.1 Shared Scope-Aware Modal (`ModelConfigWizardModal`)
A single shared wizard modal supports both:
- **System / Admin (`scope: "system"`):** Manages shared system providers and writes global `AppSettings` (`actor_profile`, `clerk_profile`, `clerk_mirrors_actor`, `agent_dispatch_mode`, optional memory/output budgets, and optional `model_routing.enabled` pause).
- **Personal / Profile BYOP (`scope: "user"`, multi-user mode when `allow_user_providers === true`):** Manages personal providers and writes personal `UserModelSettingsPayload` via `PUT /api/profile/models`. Automatically respects:
  - Backend SSRF policy (`allow_private = false` for `scope === "user"` — disallows private/loopback server URLs except client-side `browser_ollama`).
  - `provider_credential_store` policy (`server_only`, `prefer_server`, `prefer_browser`, `browser_only`).
  - Never modifies admin-global `agent_dispatch_mode`.
- **Single-User Local Mode (`singleUserMode === true`):** Consistent with `0.63.0` consolidation, Profile hides Providers/Models, so solo users launch the wizard from **Admin Settings** (or the `HomeScreen` onboarding banner, which routes admins to Admin → Providers).

### 2.2 Entry Points
1. **Providers Header (`ProvidersManager`):**
   - Render an assistive `"Help me choose"` button (`Sparkles` icon, `--accent-violet` / `--accent-amber` per semantic accent rules; never `--accent-rose`) alongside `+ Add provider` in:
     - Admin **System providers** header (`variant === "admin"`).
     - Profile **Your personal providers** header (`variant === "profile" && allowUserProviders`).
2. **Zero-Provider Empty States:**
   - `ProvidersManager` empty state (both Admin and Profile BYOP) includes a `"Help me choose"` CTA button.
   - `AdminModelsTab` zero-provider notice (`providerStore.providers.length === 0 && !providerStore.loading`) offers `"Help me choose"` alongside `"Open Providers"`.
   - `ProfilePreferencesTab` (`Models` sub-tab when `allow_user_providers === true` and `providerStore.providers.length === 0`) offers a `"Help me choose"` CTA.
3. **`HomeScreen` WebGPU Onboarding Banner (`HomeScreen.tsx`):**
   - When `showWebGpuNotice` is displayed (default seeded WebGPU or unsupported WebGPU) and `canConfigureProviders` is true, provide a `"Guided Setup"` CTA button that opens `AdminModal` (for admins) or `ProfileModal` (for BYOP users) directly onto the Providers view with `initialOpenWizard: true`.

---

## 3. Multi-Step Workflow Specification

### Step 1 — Starting Point ("How do you want to run AI?")
Present three plain-English outcome cards. **"I don't have anything set up"** is mutually exclusive with the other two cards; **"I have a local AI server"** and **"I want to use a cloud AI service"** may be selected **individually or simultaneously** (with clear multi-select checkmark affordances and a 1-line hint: *"You can select both Local and Cloud to pair them—for example, cloud storytelling with a free local assistant"*).

When both Local and Cloud are selected, the wizard runs a clean linear stepper:
`Hosting` → `Connect Local` → `Connect Cloud` → `Choose Models` → `Review` → `Done`.

#### Option A: "I don't have anything set up"
*(Subtitle: "Run directly in your browser if supported, or start with a free community/cloud option")*
1. Selecting this option clears any Local/Cloud selection; immediately invoke `probeWebGpuCapabilities()` (showing live hardware check status).
2. **If WebGPU is supported (`capabilities.supported === true`):**
   - Display a concise plain-English hardware readiness summary (adapter hint if present, tier label, ~1.8–2.5 GB first-load browser cache download caveat, 4k–8k context cap).
   - Pre-select the advisor's tier-appropriate default (`LOW_TIER_WEBGPU_MODEL` `SmolLM2-1.7B-Instruct-q4f16_1-MLC` on `low`, `DEFAULT_WEBGPU_MODEL` `Qwen2.5-3B-Instruct-q4f16_1-MLC` on `standard` / `mid_4b_candidate` / `high_candidate`, noting opt-in 4B/7B upgrade availability on capable tiers).
   - Enforce `clerk_mirrors_actor: true` (never recommend splitting WebGPU into separate models).
   - Allow advancing straight to Step 4 (Review) or adjusting the WebGPU model in Step 3.
3. **If WebGPU is unsupported (`capabilities.supported === false`):**
   - Never dead-end. Explain the browser/GPU reason concisely and present three actionable fallback cards:
     1. **Try free community servers (AI Horde):** Zero account, zero install, slower queued turns (`aihorde`).
     2. **Use a Cloud AI service:** Jumps directly to Option C (Cloud), highlighting free-tier models (e.g., OpenRouter `:free`).
     3. **Install Ollama on your computer:** Concise link (`https://ollama.com`) and note to return and select *"I have a local AI server"* once installed.

#### Option B: "I have a local AI server"
Driven by a centralized `LOCAL_DAEMON_PRESETS` registry containing `id`, `label`, `providerType`, `defaultPort`, `defaultPath`, `supportsBrowserRelay`, and `notes`:
- **Ollama** (`ollama` / `browser_ollama`, default `http://localhost:11434`, `supportsBrowserRelay: true`) — preserves native `num_ctx`, `keep_alive`, and `run_on_cpu`.
- **LM Studio** (`openai_compat`, default `http://localhost:1234/v1`, `supportsBrowserRelay: false`)
- **KoboldCpp** (`openai_compat`, default `http://localhost:5001/v1`, `supportsBrowserRelay: false`)
- **llama.cpp server** (`openai_compat`, default `http://localhost:8080/v1`, `supportsBrowserRelay: false`)
- **vLLM / TabbyAPI / Custom** (`openai_compat`, default `http://localhost:8000/v1`, `supportsBrowserRelay: false`)

Placement handling (avoiding `"Browser Relay"` jargon upfront):
- **Admin (`scope === "system"`):** Ask *"Where is this server running?"*:
  - **Same machine or local network as CyberCantina:** Server-side connection (`ollama` or `openai_compat`). Step 2 auto-probes `http://localhost:<port><path>` and—if that is refused/unreachable and the user hasn't customized a non-localhost host—automatically retries `http://host.docker.internal:<port><path>` via `api.probeProviderDraft`, adopting whichever succeeds so Docker installs work effortlessly.
  - **On the computer I'm browsing from (remote CyberCantina server):**
    - For **Ollama** (`supportsBrowserRelay === true`): selects `browser_ollama` (`http://localhost:11434`).
    - For **non-Ollama daemons** (`supportsBrowserRelay === false`): displays a clear, non-blocking explanation: *"Browser Relay currently supports Ollama only. Support for LM Studio, KoboldCpp, and other OpenAI-compatible local servers is planned for a future update. If this machine is on the same network as CyberCantina, choose 'Same machine or local network' instead."*
- **Profile BYOP (`scope === "user"`):**
  - For **Ollama**: routes directly to `browser_ollama` (`http://localhost:11434`), explaining in plain English that requests run directly from the user's browser while the tab is open.
  - For **non-Ollama daemons**: explains the Ollama-only Browser Relay restriction for local loopback/LAN servers, while allowing the user to enter a publicly reachable `https://` OpenAI-compatible URL if they host one remotely.

#### Option C: "I want to use a cloud AI service"
Present two clear visual tiers in `CLOUD_PROVIDER_PRESETS`:
1. **Native CyberCantina Cloud Providers (Recommended):**
   - **OpenRouter** (`openrouter`, `https://openrouter.ai/api/v1`) — unified wallet across Claude, GPT, Gemini, DeepSeek, Llama; automatic prompt caching; `:free` models available.
   - **NanoGPT** (`nanogpt`, `https://nano-gpt.com/api/v1`) — pay-per-prompt / subscription access to top prose & reasoning models.
   - **AI Horde** (`aihorde`, `https://oai.stablehorde.net/v1`) — free community-hosted GPUs (anonymous key supported on server storage; API key required when stored in browser).
2. **Direct Cloud API Presets (`openai_compat`):**
   - **OpenAI** (`https://api.openai.com/v1`)
   - **DeepSeek** (`https://api.deepseek.com/v1`)
   - **Groq** (`https://api.groq.com/openai/v1`)
   - **Google Gemini (OpenAI API)** (`https://generativelanguage.googleapis.com/v1beta/openai`)
   - **Custom OpenAI-Compatible** (`""`)

Include a direct API key acquisition hint/link per preset and, for `scope === "user"`, plain-English credential storage controls enforcing `credentialStoreMode` (`server_only`, `prefer_server`, `prefer_browser`, `browser_only`), plus HTTPS mixed-content warnings for remote `http://` URLs.

---

### Step 2 — Connect, Existing Provider Reuse & Live Verification
When both Local and Cloud were selected in Step 1, Step 2 splits cleanly into sequential sub-steps: **2a. Connect Local Server** followed by **2b. Connect Cloud Service**.

1. **Existing Provider Detection:**
   - Inspect `store.providers` in the active `scope` for an enabled (or matching) provider matching `(type, normalizedBaseUrl)` or singleton cloud/browser type (`webgpu`, `openrouter`, `nanogpt`, `aihorde`).
   - When found, default to **"Reuse existing `<Provider Name>`"** (retaining existing saved tokens unless the user explicitly enters a replacement key) and offer an explicit **"Create a new provider instead"** toggle.
   - **Invariant:** Never delete, overwrite unrelated providers, or disable existing providers (e.g., seeded WebGPU stays available in the provider list).
2. **Live Verification Gate & Local Escape Hatch:**
   - Users must pass a live connection test via a single **"Test Connection"** button before advancing (except WebGPU unsupported pivots, which jump directly to the chosen fallback path).
   - **Secure Context Guard (Browser Relay):** Whenever Browser Relay (`browser_ollama`) is selected, check `isSecureContextForRelay()` (`window.isSecureContext`, i.e., `https://` or loopback `localhost`/`127.0.0.1`). If `false` (plain `http://` from a remote/LAN host), show an upfront inline warning before testing explaining that modern browsers block local loopback access from insecure origins.
   - **Automatic CORS Disambiguation:** When `probeBrowserOllama` hits a `TypeError` on `mode: "cors"`, fire a short secondary `fetch(..., { mode: "no-cors" })` probe to distinguish a running Ollama server blocking CORS (`corsConfirmed: true`) from an unreachable/stopped server (`corsConfirmed: false`).
     - If `corsConfirmed === true`: automatically expand `<OllamaEnvGuide>` for `OLLAMA_ORIGINS` with *"Ollama is running, but blocked browser access (CORS)."*
     - If `corsConfirmed === false`: show *"Could not reach Ollama at `<url>`. Make sure Ollama is running and Local Network Access is allowed"*, with a collapsible *"Already running? Show CORS setup"* expander containing `<OllamaEnvGuide>`.
   - On **Connect Local** when both Local and Cloud are selected, provide a *"Skip local and continue with Cloud only"* escape link so a user blocked by local firewall/daemon issues can proceed with Cloud without backtracking and losing state.
   - Surface targeted troubleshooting messages for common errors (`unauthorized`, `connect_refused`, `cors_or_network_error`, `tls_error`, `blocked_by_policy`).
3. **OS-Tabbed Ollama Environment Guide (`<OllamaEnvGuide>`):**
   - Extract a reusable `<OllamaEnvGuide>` component shared by the Wizard (`WizardConnectStep.tsx`, `WizardModelsStep.tsx`) and `ProviderEditor.tsx` (replacing the current stacked 3-row CORS block), parameterized by `envVars: ReadonlyArray<{ name: string; value: string }>`.
   - Render **3 OS tabs**: **Windows**, **macOS**, and **Linux**.
   - Auto-detect the browser's OS (`detectClientOs()` checking `navigator.userAgentData?.platform` → `navigator.platform` / `navigator.userAgent` → defaulting to `"windows"` if undetermined or under SSR) and open that tab by default while letting the user freely click between all 3 tabs.
   - Provide accurate, tray/daemon-aware instructions per OS with copy buttons:
     - **Windows:** Step 1 `setx <VAR> "<value>"` (persistent user environment variable) → Step 2 **Quit & reopen Ollama from the system tray** (plus secondary note for manual PowerShell `$env:<VAR>="..."; ollama serve` when running Ollama manually without the tray app).
     - **macOS:** Step 1 `launchctl setenv <VAR> "<value>"` in Terminal → Step 2 **Quit & reopen Ollama from the menu bar**.
     - **Linux:** Separate **systemd** instructions (`sudo systemctl edit ollama.service` adding `Environment="<VAR>=<value>"` + `sudo systemctl restart ollama`) from the **manual CLI** command (`<VAR>="<value>" ... ollama serve`).

---

### Step 3 — Choose Models (Storyteller & Behind-the-Scenes Assistant)

#### 3.1 Plain-English Role Framing & Research-Backed Curated Suggestions
- Present two clear sections:
  1. **Storyteller (Prose & Dialogue)** — maps to `actor_profile` (`Primary`).
  2. **Behind-the-Scenes Assistant (Character Thoughts, Memory & Rules)** — maps to `clerk_profile` (`Auxiliary`) / `clerk_mirrors_actor`.
- **Curated Suggestions (`curatedModelSuggestions.ts`):**
  - **Build-time web research requirement:** When authoring `curatedModelSuggestions.ts` in Phase 1, perform fresh web searches instead of relying on internal knowledge—checking **both**:
    1. Public creative writing, roleplay, and structured-JSON benchmarks/community consensus (EQ-Bench Creative Writing v3, EQ-Bench 3, OpenRouter RP charts, local RP community consensus across VRAM tiers).
    2. Official provider model catalogs/docs (OpenRouter, NanoGPT, OpenAI, DeepSeek, Groq, Google Gemini, Ollama library) to verify exact API slugs/prefixes.
  - Record the research date and sources in a header comment inside `curatedModelSuggestions.ts`. Runtime matching remains 100% local/offline against the provider's live probed `chat_models` (zero unexpected runtime web calls).
  - Implemented as an ordered matcher registry evaluated strictly against the provider's **live probed `chat_models`**—suggestions never display unverified/missing model IDs as clickable picks.
  - Display an explicit note above suggestion chips: *"Curated suggestions based on public creative writing benchmarks and community feedback—you can pick any model below or change this anytime in Models."*
  - Always pair suggestion chips with the full searchable/filterable model selector from the live probe.
- **Local Ollama Pull Guidance:**
  - Match curated picks against already-installed Ollama models first.
  - When **0 chat models** are installed on Ollama—or inside a collapsible **"Want recommendations to pull?"** section—display VRAM-tiered copyable `ollama pull <tag>` commands (`8 GB VRAM`, `12–16 GB VRAM`, `24 GB+ VRAM`) grounded in the Phase 1 web research, plus an in-step **"Re-check models"** button so users can pull in a terminal and refresh without losing wizard progress.
- **AI Horde Smart Default:** Auto-sort/highlight live models with the highest active `workers` count so beginners avoid dead queues.

#### 3.2 Assistant (`Clerk`) Strategy & Automatic Healthy-Ollama Inclusion
- **WebGPU:** Locked to **"Same as Storyteller"** (`clerk_mirrors_actor: true`). **Never** recommend WebGPU as a Clerk for a Cloud Storyteller.
- **Local Server Only (`ollama`, `browser_ollama`, `openai_compat`):**
  - Default to **"Same as Storyteller"** (`clerk_mirrors_actor: true`).
  - Option to pick a separate local model, accompanied by a concise 1-sentence single-GPU warning (*"On a single GPU, using two different local models causes weights to swap in and out of VRAM each turn unless the Assistant runs on CPU"*), plus an optional `run_on_cpu` toggle when `clerkProvider` is Ollama.
  - Whenever two distinct models are chosen on an Ollama provider, show `<OllamaEnvGuide>` configured for `OLLAMA_MAX_LOADED_MODELS=2` (noting that even with **Run on CPU** enabled, Ollama counts the Assistant as a second loaded slot; if using `browser_ollama`, include `OLLAMA_ORIGINS` alongside `OLLAMA_MAX_LOADED_MODELS=2` in manual CLI examples).
- **Both Local + Cloud Selected (Hybrid Pair):**
  - Both verified providers are immediately available in Step 3.
  - Default Storyteller to the **Cloud** provider and Assistant (`Clerk`) to the **Local** provider (Ollama, LM Studio, KoboldCpp, llama.cpp, or vLLM) labeled **`Local <Daemon> (save costs)`** (*"Runs character thoughts, memory, and rules locally so cloud usage only pays for story prose"*)—while still allowing the user to use Cloud for both or Local for both if they prefer.
- **Cloud Only Selected (Automatic Healthy-Ollama Discovery):**
  - **Pre-existing healthy Ollama:** Before rendering Step 3, inspect `store.providers` (matching enabled `ollama` / `browser_ollama` providers accessible in the active scope whose live/cached status is `reachable: true` with `chat_models.length > 0`). If one exists, **automatically include it directly in Step 3 alongside the Cloud provider**—exposing **`Local Ollama (save costs)`** (*"Runs character thoughts, memory, and rules locally so cloud usage only pays for story prose"*) directly as an immediate Assistant option with its live model picker ready, with **no extra click or separate setup step required**.
  - **No healthy Ollama yet:** Offer two main Assistant choices—(1) **Faster, cheaper model on `<Cloud Provider>`** *(Recommended default for pure cloud)* and (2) **Same model as Storyteller** (`clerk_mirrors_actor: true`)—plus a lightweight *"Want to add a local Ollama assistant?"* link that inserts the standard `Connect Local` step cleanly rather than duplicating a separate bespoke inline form inside Step 3.
- **Guards whenever a Local Provider is used as Assistant alongside a Cloud Storyteller:**
  - Force recommended `agent_dispatch_mode` to `"sequential"` in Admin so per-character Phase 5 agents do not overwhelm a single local GPU.
  - If an Admin in multi-user mode (`!singleUserMode`) selects `browser_ollama` as a shared system Clerk, display an explicit warning that every player will need local Ollama running on their own device.

---

### Step 4 — Review, Apply & Completion

#### 4.1 Review Card & Smart Defaults
Display a plain-English summary of everything that will be saved:
- **Provider(s):** Reused or newly created provider name(s) + scope.
- **Storyteller (`Primary`):** Selected model & context cap (for Ollama/WebGPU).
- **Assistant (`Auxiliary`):** Mirrors Storyteller, separate cloud model, or hybrid local model.
- **Turn Dispatch Mode (Admin only):**
  - `"parallel"` for pure Cloud setups (`openrouter`, `nanogpt`, `openai_compat` cloud) where both Actor and Clerk are cloud endpoints.
  - `"sequential"` for Local servers, WebGPU, AI Horde, and Hybrid Cloud + Local setups.
- **Memory Search (`Vectors`):** Kept as-is (`fastembed` built-in when active; never silently triggers a costly reindex).

#### 4.2 Opt-In Memory & Output Budget Tuning
- Checkbox: **"Apply recommended memory & output budgets"**
  - **Default checked** when current settings match stock defaults (`working_memory_turns === 12 && episodic_chunk_size === 6 && recall_budget_prose_tokens === 450 && actor_profile.max_tokens === 1024`).
  - **Default unchecked** when any of those values has already been customized, preventing silent overwrite of deliberate user/admin tuning.
- Presets:
  - **Cloud / Frontier:** `working_memory_turns: 24`, `episodic_chunk_size: 10`, `actor_profile.max_tokens: 2048`, `recall_budget_prose_tokens: 800`, `actor_profile.temperature: 0.8`, `clerk_profile.temperature: 0.2`.
  - **Local Server (Ollama / OpenAI-compat) & AI Horde:** `working_memory_turns: 12`, `episodic_chunk_size: 6`, `actor_profile.max_tokens: 1024`, `recall_budget_prose_tokens: 450`, `actor_profile.temperature: 0.75`, `clerk_profile.temperature: 0.2`.
  - **WebGPU:** `working_memory_turns: 8`, `episodic_chunk_size: 6`, `actor_profile.max_tokens: 768`, `recall_budget_prose_tokens: 350`, `actor_profile.temperature: 0.75`, `clerk_profile.temperature: 0.2`.

#### 4.3 Situational Model Routing Guard
- If `model_routing?.enabled === true`:
  - Render an inline amber notice explaining that Situational Model Routing is currently active and specific routing rules may override these default models.
  - Include an **unchecked-by-default** checkbox: *"Pause Situational Model Routing so these models take effect immediately"* (sets `model_routing.enabled = false` only if checked).

#### 4.4 Apply & Post-Apply Completion Screen ("You're all set!")
1. On **Apply Setup**:
   - Create any newly configured provider(s) (storing browser vault credentials via `setProviderCredential` when `credential_storage === "browser"` and syncing client probe cache via `api.reportClientProbe` where appropriate).
   - Persist `AppSettings` (Admin) or `UserModelSettingsPayload` (Profile BYOP) and propagate updates immediately to parent state (`onSettingsUpdated` / `ProfilePreferencesTab` baseline sync).
2. Transition to a crisp **"You're all set!"** completion screen summarizing the saved Storyteller & Assistant setup with actions:
   - **Done** (closes wizard).
   - **Fine-tune in Models** (closes wizard and switches parent modal directly to the **Models** tab/sub-tab).
   - **Pre-download model now** *(shown only when WebGPU was selected and `relay?.webgpuLoadedModel !== selectedWebGpuModel`)*: invokes `relay.preloadWebGpu(...)` and renders live download progress inline.

---

## 4. Core Invariants
1. **Non-destructive:** Never delete or disable existing providers; never silently overwrite customized memory budgets or active Situational Model Routing rules.
2. **Scope & Security Parity:** Enforce `allow_private = false` rules for `scope === "user"`, `provider_credential_store` policies, and `singleUserMode` single-source-of-truth consolidation (`0.63.0`).
3. **Architecture & Styling Compliance:** Respect `frontend/.dependency-cruiser.cjs` (`src/components` layer boundaries), `00-tokens.css` variables, `620px`/`820px`/`1100px` breakpoints, zero `!important`, and `npm --prefix frontend run css:audit` / `arch:check`.
