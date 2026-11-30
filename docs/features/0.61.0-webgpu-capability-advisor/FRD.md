---
feature: webgpu-capability-advisor
target_version: 0.61.0
document_type: frd
status: completed
last_updated: 2026-11-30
---

# Feature Requirements Document — WebGPU Capability Advisor, Runtime Telemetry & OOM Recovery

## 1. Overview & Motivation

CyberCantina currently treats WebGPU as a binary boolean (`supported` vs. `unsupported` via bare `navigator.gpu.requestAdapter()`) and pins every user to `DEFAULT_WEBGPU_MODEL = "Qwen2.5-3B-Instruct-q4f16_1-MLC"` with `DEFAULT_WEBGPU_CONTEXT_SIZE = 4096`. Meanwhile, the curated catalog already includes `1.7B` (`SmolLM2-1.7B-Instruct-q4f16_1-MLC`), `2B` (`gemma-2-2b-it-q4f16_1-MLC`), `4B` (`Qwen3-4B-q4f16_1-MLC`), and `7B/8B` (`Qwen2.5-7B-Instruct-q4f16_1-MLC`, `Llama-3.1-8B-Instruct-q4f16_1-MLC`, `Hermes-3-Llama-3.1-8B-q4f16_1-MLC`, `Qwen3-8B-q4f16_1-MLC`) options.

Blindly using browser capability hints to auto-select a 7B/8B model on capable desktops is unsafe because WebGPU intentionally withholds total and available VRAM:
- `adapter.limits.maxBufferSize` and `maxStorageBufferBindingSize` describe single-buffer limits, not aggregate free VRAM.
- `adapter.features.has("shader-f16")` indicates FP16 WGSL support, not GPU memory tier.
- `adapter.info` frequently omits device/model strings for privacy and maps architectures across huge VRAM spans (e.g., 8 GB vs. 128 GB Apple Silicon; 6 GB vs. 24 GB Nvidia Ada).
- `navigator.deviceMemory` is Chromium-only and capped at `8` GB per the W3C specification.
- OOM failures on WebGPU often trigger `GPUDevice.lost` or crash the GPU process/tab rather than failing cleanly, while 7B/8B models double cold-start downloads (~5.1–5.7 GB vs. ~2.5 GB).

Rather than risky auto-upgrading, this feature introduces a **safe capability advisor, guarded low-tier down-tiering, runtime throughput telemetry, and OOM recovery**.

### Scope & v1 Boundaries
- **Included (v1):**
  - High-performance adapter request (`powerPreference: "high-performance"`) and hard unsupported gates for software fallback adapters (`isFallbackAdapter`) and missing `shader-f16` (guiding users to Local Ollama or OpenRouter).
  - Pure capability probe & tier classification (`unsupported`, `low`, `standard`, `mid_4b_candidate`, `high_candidate`) plus per-model fit & lazy cache assessment.
  - Conservative desktop default (`Qwen2.5-3B-Instruct-q4f16_1-MLC`, 4096 ctx) paired with a guarded one-time auto-down-tier to `SmolLM2-1.7B-Instruct-q4f16_1-MLC` on `low`-tier devices when the 3B default is untouched and uncached.
  - Capability-aware one-click upgrade CTAs (`Qwen2.5-7B-Instruct-q4f16_1-MLC` at 8192 ctx for `high_candidate`, or `Qwen3-4B-q4f16_1-MLC` at 8192 ctx for `mid_4b_candidate`) and one-click downgrade CTAs, persisting directly to the server `ModelProfile`.
  - Decode-accurate `prompt_tokens`, `completion_tokens`, and `eval_duration_ms` reporting from `webGpuDriver.ts`, powering backend turn telemetry and dismissible throughput nudges.
  - WebGPU OOM / `GPUDevice.lost` / storage quota error classification, worker teardown/reset (in both `ensureEngine()` and `execute()`), accurate relay error mapping, and one-click fallback recovery toast.
  - Full UI surface integration: `HomeScreen.tsx`, `ModelPicker.tsx`, `ProviderEditor.tsx`, and `LocalRelayContext.tsx` toasts.
- **Explicitly Out of Scope (v1):**
  - Adding `q4f32_1` models to `WEBGPU_CURATED_CATALOG` (catalog remains `q4f16_1`-only).
  - Per-device `"auto"` WebGPU model resolution over `relay.hello` (server `ModelProfile` remains the single source of truth).
  - Curated GPU model-name regex tables on `adapter.info.device`/`description`.
  - In-app `mechanicsCatalog.ts` updates (this is hardware/provider tooling, not an in-world gameplay mechanic).

---

## 2. Browser Capability Probe & Tier Classification (`frontend/src/local/webgpuCapabilities.ts`)

### 2.1 One-Way Module DAG & Collected Signals (`WebGpuCapabilities`)
To prevent circular runtime imports (`no-circular` in `frontend/.dependency-cruiser.cjs`), `frontend/src/local/webgpuCatalog.ts` MUST remain a pure data and context-clamping leaf with **zero** imports from `webgpuCapabilities.ts`. `checkWebGpuAdapter()` moves from `webgpuCatalog.ts` into `frontend/src/local/webgpuCapabilities.ts` (one-way `webgpuCapabilities.ts -> webgpuCatalog.ts`), and all 4 callers (`webgpuDriver.ts`, `LocalRelayContext.tsx`, `ProviderEditor.tsx`, `ProvidersContext.tsx`) are updated atomically to import `checkWebGpuAdapter` / `probeWebGpuCapabilities` from `webgpuCapabilities.ts`.

`probeWebGpuCapabilities()` requests `navigator.gpu.requestAdapter({ powerPreference: "high-performance" })` and gathers:
- `supported: boolean` and `reason?: string`
- `hasShaderF16: boolean` (`adapter.features.has("shader-f16")`)
- `isFallbackAdapter: boolean` (`Boolean(adapter.info?.isFallbackAdapter ?? adapter.isFallbackAdapter)`)
- `maxBufferSize: number | null` (`adapter.limits.maxBufferSize`)
- `maxStorageBufferBindingSize: number | null` (`adapter.limits.maxStorageBufferBindingSize`)
- `adapterInfo`: `{ vendor: string; architecture: string; device: string; description: string }` (preferring synchronous `adapter.info`, falling back gracefully to `adapter.requestAdapterInfo?.()` if present, never throwing)
- `deviceMemoryGb: number | null` (`navigator.deviceMemory` when finite > 0)
- `isMobile: boolean` (`navigator.userAgentData?.mobile` or mobile UA + coarse pointer check)
- `storageQuotaBytes: number | null`, `storageUsageBytes: number | null`, `storageAvailableBytes: number | null` (from `navigator.storage?.estimate?.()`, normalized to `null` if unavailable or rejected)
- `tier: WebGpuTier` (`"unsupported" | "low" | "standard" | "mid_4b_candidate" | "high_candidate"`)
- `recommendedDefaultModel: string | null`
- `recommendedUpgradeModel: string | null`
- `recommendedUpgradeContext: number | null`
- `tierReason: string`

A pure, side-effect-free classifier `classifyWebGpuCapabilities(signals)` MUST be exported so Node-only Vitest tests can cover all decision branches without browser globals. `checkWebGpuAdapter()` delegates directly to `probeWebGpuCapabilities()`, returning `{ supported, reason, capabilities }` (preserving backwards-compatible `{ supported, reason }` fields).

### 2.2 Hard Unsupported Gates (`tier = "unsupported"`)
1. WebGPU API missing (`!("gpu" in navigator)`) or `requestAdapter({ powerPreference: "high-performance" })` returns `null`.
2. Software fallback adapter (`isFallbackAdapter === true`) -> mark `supported: false` with a clear message instructing the user to switch to **Local Ollama** or **OpenRouter**.
3. Missing FP16 shader support (`!hasShaderF16`) -> mark `supported: false` explaining that all curated WebGPU models require `shader-f16` and guiding the user to **Local Ollama** or **OpenRouter**.

### 2.3 Tier Classification Rules (Supported Adapters)
Note: In `@mlc-ai/web-llm`'s `detectGPUDevice()`, WebLLM requests `maxStorageBufferBindingSize = 1 GiB` (`1 << 30`) and falls back directly to `128 MiB` (`1 << 27`) whenever an adapter reports `< 1 GiB`, warning that `< 1 GiB` is limited to low-resource models (`Qwen2.5-7B-Instruct-q4f16_1-MLC` has `low_resource_required: false`). Therefore, both `high_candidate` and `mid_4b_candidate` require `maxStorageBufferBindingSize >= 1024 ** 3` (1 GiB).

Evaluated in strict priority order:
1. **`low`** (memory- or storage-constrained):
   - Triggers if ANY of:
     - `deviceMemoryGb !== null && deviceMemoryGb <= 4`
     - `isMobile === true`
     - `maxStorageBufferBindingSize !== null && maxStorageBufferBindingSize < 256 * 1024 * 1024` (256 MiB)
     - `maxBufferSize !== null && maxBufferSize < 512 * 1024 * 1024` (512 MiB)
     - `storageAvailableBytes !== null && storageAvailableBytes < 3.5 * 1024 ** 3` (3.5 GiB)
   - `recommendedDefaultModel = "SmolLM2-1.7B-Instruct-q4f16_1-MLC"`, `recommendedUpgradeModel = null`.
2. **`high_candidate`** (strong desktop GPU candidate for 7B):
   - Requires ALL of:
     - Not `low`
     - `maxBufferSize !== null && maxBufferSize >= 1024 ** 3` (1 GiB)
     - `maxStorageBufferBindingSize !== null && maxStorageBufferBindingSize >= 1024 ** 3` (1 GiB, matching WebLLM's `1 << 30` threshold)
     - `storageAvailableBytes === null || storageAvailableBytes >= 8.0 * 1024 ** 3` (8.0 GiB — ~1.5x margin over ~5.1 GB download + cache overhead)
     - `deviceMemoryGb === null || deviceMemoryGb >= 8`
     - Soft discrete-vendor / high-buffer signal: `vendor` matches `"nvidia"` or `"amd"` (case-insensitive) OR `maxBufferSize >= 2 * 1024 ** 3` (2 GiB)
   - `recommendedDefaultModel = "Qwen2.5-3B-Instruct-q4f16_1-MLC"` (safe default remains 3B)
   - `recommendedUpgradeModel = "Qwen2.5-7B-Instruct-q4f16_1-MLC"` (`recommendedUpgradeContext = 8192`)
3. **`mid_4b_candidate`** (fits 4B upgrade, e.g. Apple/Intel high-limit desktop or storage in `[5.0 GiB, 8.0 GiB)`):
   - Requires ALL of:
     - Not `low` and not `high_candidate`
     - `maxBufferSize !== null && maxBufferSize >= 1024 ** 3` (1 GiB)
     - `maxStorageBufferBindingSize !== null && maxStorageBufferBindingSize >= 1024 ** 3` (1 GiB)
     - `deviceMemoryGb === null || deviceMemoryGb >= 8`
     - `storageAvailableBytes === null || storageAvailableBytes >= 5.0 * 1024 ** 3` (5.0 GiB)
   - `recommendedDefaultModel = "Qwen2.5-3B-Instruct-q4f16_1-MLC"`
   - `recommendedUpgradeModel = "Qwen3-4B-q4f16_1-MLC"` (`recommendedUpgradeContext = 8192`)
4. **`standard`** (all other supported browsers):
   - `recommendedDefaultModel = "Qwen2.5-3B-Instruct-q4f16_1-MLC"`, `recommendedUpgradeModel = null`.

### 2.4 Per-Model Fit & Lazy Cache Checking
- `assessWebGpuModelFit(spec: WebGpuModelSpec, capabilities: WebGpuCapabilities, isCached: boolean)` returns:
  - `status`: `"recommended" | "compatible" | "risky" | "incompatible"`
  - `reason?: string` (e.g., `"Device is memory-constrained; >3B may crash WebGPU"`, `"Needs ~X GB free browser storage (estimated Y GB available)"`, `"All curated WebGPU models require shader-f16"`)
  - `isCached: boolean`
  - **Cached Quota Bypass:** When `isCached === true`, storage-quota `"Tight storage"` / `"risky"` warnings MUST be suppressed because an already-cached model does not require re-downloading free browser quota (a browser holding a 5.1 GB cached model naturally reports 5.1 GB less free space).
- `getCachedWebGpuModels(modelNames: readonly string[])` lazy-imports `hasModelInCache` from `@mlc-ai/web-llm` **only** when a WebGPU provider is present/selected, and wraps each per-model `hasModelInCache(modelId)` call with `.catch(() => false)` so an unrecognized ID (`ModelNotFoundError`) never aborts the entire lookup.

---

## 3. Server Profile Single Source of Truth, Context Hierarchy & Guarded Low-Tier Down-Tier

- Server-side `ModelProfile` (`actor_profile`, `clerk_profile`, `clerk_mirrors_actor`) remains the single source of truth so backend prompt budgeting (`lore_scope.py`), context clamping (`llm_client.py`), and turn telemetry pills stay synchronized.
- **React Context Hierarchy & Data Flow (`App.tsx` ↔ `LocalRelayProvider`):**
  - `App.tsx` is the **parent** of `<LocalRelayProvider>` (`App.tsx:1070`), so `App.tsx` cannot call `useLocalRelay()`.
  - `App.tsx` passes optional props into `<LocalRelayProvider>`: `effectiveActorModel`, `canEditWebGpuModel`, and `onSwitchWebGpuModel`.
  - The guarded one-time Low-tier auto-down-tier `useEffect` lives inside `LocalRelayProvider` (consuming those props alongside internal `webgpuCapabilities`, `cachedWebGpuModels`, `allProviders`), and `LocalRelayProvider` exposes `webgpuAutoDowngradedFrom` + `dismissAutoDowngradeNotice` (plus `canEditWebGpuModel` / switch callback for recovery and speed-nudge toasts) via `LocalRelayContextValue`.
- **Backend-Aligned Permission Gate & Two-Branch Persistence Matrix (`App.tsx`):**
  - Matches `backend/app/dependencies.py:295` and `backend/app/routers/settings.py:457` (including non-admin BYOP users when `allow_user_providers` is enabled):
    - `canEditUserProfile = Boolean(profileModels?.allow_user_model_overrides || profileModels?.allow_user_providers)`
    - `canEditSystemSettings = currentUser?.role === "admin" && Boolean(appSettings)`
    - `canEditWebGpuModel = canEditUserProfile || canEditSystemSettings`
  - `handleSwitchWebGpuModel(nextModel: string, opts?: { targetContextSize?: number })` computes `nextCtx` (`opts.targetContextSize` if provided, e.g. `8192` on 4B/7B/8B upgrade, otherwise clamped via `clampWebGpuContext`), then persists via:
    - **Branch A (`canEditUserProfile && (!singleUserMode || Boolean(profileModels?.user_actor_profile))`):** Build payload via `extractDraftFromProfileSettings` + `buildUserModelSettingsPayload` (preserving `clerk_profile`, `clerk_mirrors_actor`, `model_routing`, and all memory/recall settings), call `api.updateProfileModels(payload)`, and update `setProfileModels(res)`.
    - **Branch B (`canEditSystemSettings` when `!canEditUserProfile || (singleUserMode && !profileModels?.user_actor_profile)`):** Call `api.updateSettings({ ...appSettings, actor_profile: { ...appSettings.actor_profile, model: nextModel, context_size: nextCtx } })`, update `setAppSettings(res.settings)`, and refresh `setProfileModels(await api.getProfileModels())`.
  - **Unload Stale Model on Switch:** When a WebGPU model switch succeeds and `activeJobs === 0`, `LocalRelayProvider` calls `unloadWebGpu()` (when the currently loaded model differs from `nextModel`) so the old model does not remain stuck in VRAM until the next turn.
- **Guarded One-Time Auto-Down-Tier (`low` tier):**
  - Fires at most once per `(userId, browser)` via `localStorage` flag `cantina_webgpu_low_tier_handled_v1:<userId>`.
  - Triggers **only** when ALL conditions hold:
    1. `webgpuCapabilities.tier === "low"`
    2. Active Actor provider is `type === "webgpu"`
    3. Active Actor model is still the untouched default `DEFAULT_WEBGPU_MODEL` (`"Qwen2.5-3B-Instruct-q4f16_1-MLC"`)
    4. `cachedWebGpuModels` has resolved and `cachedWebGpuModels.has(DEFAULT_WEBGPU_MODEL)` is `false`
    5. `canEditWebGpuModel === true`
  - Calls `onSwitchWebGpuModel("SmolLM2-1.7B-Instruct-q4f16_1-MLC", { targetContextSize: 4096 })`, marks the `localStorage` flag, and sets `webgpuAutoDowngradedFrom = DEFAULT_WEBGPU_MODEL` so `HomeScreen` surfaces an inline explanation even if the user had previously dismissed the generic notice.
  - If any condition is not met (e.g., 3B already cached, overrides disabled, or already handled), the server profile is **never** mutated; instead `HomeScreen` surfaces a warning with a one-click downgrade button when `canEditWebGpuModel` is `true`.

---

## 4. Runtime Telemetry (`tok/s`) & OOM / `GPUDevice.lost` Recovery

### 4.1 Decode-Only Token Counts & Throughput (`webGpuDriver.ts`)
- In `execute()`:
  - Wait for `await this.ensureEngine(...)` **before** starting generation timers (`const genStartMs = performance.now()`) so model download and shader compilation never pollute `eval_duration_ms`.
  - In streaming mode, pass `stream_options: { include_usage: true }` (handling graceful fallback if rejected) and track `firstTokenMs` on the first non-empty delta chunk as well as `usage` on the final usage chunk (`prompt_tokens`, `completion_tokens`, `usage.extra?.decode_tokens_per_s`).
  - In non-streaming mode, read `completion.usage?.prompt_tokens`, `completion.usage?.completion_tokens`, and `completion.usage?.extra?.decode_tokens_per_s`.
  - **Decode-Only `eval_duration_ms` Priority (Ollama Parity):**
    1. If `completion_tokens > 0` and `usage.extra?.decode_tokens_per_s > 0`, compute `eval_duration_ms = Math.max(1, Math.round((completion_tokens / decode_tokens_per_s) * 1000))` (excluding CyberCantina's multi-second 2.5k–6k-token Zone 1–4 prompt prefill, matching Ollama's `eval_duration` semantics).
    2. Else if streaming saw `firstTokenMs !== null` and `endMs > firstTokenMs`, use `Math.max(1, Math.round(endMs - firstTokenMs))`.
    3. Else fall back to `Math.max(1, Math.round(endMs - genStartMs))`.
  - Return `prompt_tokens`, `completion_tokens`, and `eval_duration_ms` on `RelayDriverResult` so `LocalRelayContext.tsx` forwards them verbatim in `llm.done`.
- **Throughput Advisor Nudge (in-memory rolling samples):**
  - Compute `tokensPerSec = completion_tokens / (eval_duration_ms / 1000)` and record `{ tokensPerSec, completionTokens }` in memory per model whenever `completion_tokens >= 30` and `eval_duration_ms > 0` (excluding short Clerk/JSON micro-calls).
  - After `>= 2` qualifying samples for the active model, evaluate median `tok/s`:
    - **Fast 3B Nudge:** If active model is `<= 3B` (`size_mb <= 2600`), capability tier is `mid_4b_candidate` or `high_candidate`, `medianTokPerSec >= 35`, `canEditWebGpuModel === true`, and user has not dismissed the nudge for this model (`cantina_webgpu_speed_nudge_dismissed_v1:<model>`): emit a dismissible upgrade nudge offering `recommendedUpgradeModel`.
    - **Slow Heavy-Model Nudge:** If active model is `>= 4B`, `medianTokPerSec < 6`, `canEditWebGpuModel === true`, and user has not dismissed the nudge for this model (`cantina_webgpu_speed_nudge_dismissed_v1:<model>`): emit a dismissible downgrade nudge offering `Qwen2.5-3B-Instruct-q4f16_1-MLC`.

### 4.2 OOM / `GPUDevice.lost` / Quota Recovery (`webGpuDriver.ts` & `LocalRelayContext.tsx`)
- Classify WebGPU initialization and inference errors into structured recovery reasons via `classifyWebGpuError(err)`:
  - `"oom_or_device_lost"`: matches `DeviceLostError`, WebGPU device lost, out of memory, `createBuffer` / `mapAsync` allocation failures, `VK_ERROR_OUT_OF_DEVICE_MEMORY`, or Dawn/WebGPU abort signals.
  - `"storage_quota"`: matches `QuotaExceededError` or CacheStorage quota errors.
  - `"shader_unsupported"`: matches `shader-f16` / unsupported feature / missing adapter errors.
- Handle fatal errors in **both** `ensureEngine()` **and** an explicit `try { ... } catch (err) { ... } finally { ... }` block inside `webGpuDriver.execute()` (so mid-generation `DeviceLostError` / OOM during KV cache growth is caught just like load-time failures):
  - On `oom_or_device_lost` (or fatal engine init failure), terminate and clear `this.worker` (`this.worker?.terminate(); this.worker = null; this.engine = null; this.loadedModel = null; this.loadedContext = null;`), emit `onLoadedModelChange(null)`, and emit `onFailureRecovery({ model, kind, message, fallbackModel })`.
  - `recommendFallbackModel(failedModel)` returns `"Qwen2.5-3B-Instruct-q4f16_1-MLC"` if `failedModel` was `>= 4B`, `"SmolLM2-1.7B-Instruct-q4f16_1-MLC"` if `failedModel` was `2B`–`3B`, or `null` if already on `1.7B`.
- **Relay Error Code Mapping (`LocalRelayContext.tsx`):**
  - Route `req.driver === "webgpu"` errors in `handleLlmRequest` through `classifyWebGpuError(err)`:
    - `"oom_or_device_lost"` and `"storage_quota"` map to `code: "inference_failed"` (NOT `"webgpu_unsupported"`, even though `DeviceLostError.message` contains the word `"WebGPU"`).
    - `"shader_unsupported"` (and missing-adapter/unsupported-browser errors) map to `code: "webgpu_unsupported"`.
- **Recovery Toast UI:**
  - `LocalRelayContext.tsx` renders a clear recovery toast (`--accent-rose` border). When `fallbackModel !== null` and `canEditWebGpuModel === true`, render a one-click **"Switch to `<Fallback>`"** button alongside **Dismiss**; when `fallbackModel === null` (already on `1.7B`) or `!canEditWebGpuModel`, omit the switch button and show guidance + **Dismiss**.

---

## 5. UI Surface Integration

1. **`HomeScreen.tsx` (`.home-webgpu-notice`):**
   - Replace hardcoded `"~2.5 GB into browser cache, 4k context cap"` copy with live spec values from `getWebGpuModelSpec(effectiveActorModel?.model)`.
   - Show the `"Preload Browser Model"` button whenever `relay?.webgpuSupported !== false && effectiveActorModel?.model && relay?.webgpuLoadedModel !== effectiveActorModel.model` (so switching models makes Preload available for the new model).
   - Surface `.home-webgpu-notice` when `activeActorProvider?.type === "webgpu" && (!noticeDismissed || Boolean(relay?.webgpuAutoDowngradedFrom))`, and have Dismiss clear both the notice key and `relay?.dismissAutoDowngradeNotice()`.
   - When `tier === "unsupported"`, display the specific gate reason (`shader-f16` missing vs. software fallback adapter vs. browser WebGPU disabled) and keep Ollama/OpenRouter guidance prominent.
   - When `webgpuAutoDowngradedFrom` is active, display an explicit banner note explaining the automatic switch to `SmolLM2-1.7B` (~1.8 GB).
   - When `recommendedUpgradeModel` is present (and `canEditWebGpuModel` is `true` and active model is `<= 3B`), show an assistive action (`Try Qwen 2.5 7B (~5.1 GB, 8k ctx)` or `Try Qwen 3 4B (~3.4 GB, 8k ctx)`) styled with `--accent-amber` / `--accent-violet` (never `--accent-rose`).
   - When `tier === "low"` and active model is `>= 3B` (e.g., already cached or non-default), show a warning note + one-click `"Switch to SmolLM2 1.7B"` button when `canEditWebGpuModel` is `true`.
2. **`ModelPicker.tsx`:**
   - Read relay capability/cache state via `useOptionalLocalRelay()` (never `useLocalRelay()`) so tests and standalone renders without `<LocalRelayProvider>` continue passing.
   - When selected provider is `webgpu`, annotate `<option>` labels with fit/cache hints (`· Recommended`, `· Cached`, `· High VRAM risk`, `· Tight storage`, `· Unsupported`).
   - Render a contextual warning banner below the picker when the currently selected WebGPU model is `risky` or `incompatible` on this browser.
3. **`ProviderEditor.tsx`:**
   - Widen `webgpuCheck` state from `{ supported: boolean; reason?: string } | null` to `WebGpuCapabilities | null`, initializing it from `useOptionalLocalRelay()?.webgpuCapabilities ?? null` (refreshed via `probeWebGpuCapabilities()` in `useEffect`) so diagnostics render cleanly under `renderToStaticMarkup` and degrade safely without `<LocalRelayProvider>`.
   - Render compact, scannable hardware diagnostics: adapter vendor/architecture (when exposed), `shader-f16` status, `maxBufferSize` & `maxStorageBufferBindingSize`, estimated available browser storage, and classified tier.
4. **`LocalRelayContext.tsx` Toast Stack:**
   - Export `LocalRelayContext` (for `renderToStaticMarkup` unit tests) alongside `useLocalRelay` / `useOptionalLocalRelay`.
   - Display OOM/quota recovery toast (`--accent-rose` border for actual failure) and dismissible throughput nudge toast (`--accent-amber` / `--accent-violet` assistive styling) inside `.local-relay-toast-stack`.

---

## 6. Backend Compatibility

- `backend/app/providers/webgpu_catalog.py`, `backend/app/engine/llm_client.py`, and `backend/app/engine/context/lore_scope.py` already register `SmolLM2-1.7B-Instruct-q4f16_1-MLC` (4096), `Qwen3-4B-q4f16_1-MLC` (8192), and `Qwen2.5-7B-Instruct-q4f16_1-MLC` (8192) and clamp contexts dynamically by `active_profile.model`.
- `backend/app/routers/campaign_routes/turn_streaming.py` and `LocalRelayContext.tsx` already ingest `prompt_tokens`, `completion_tokens`, and `eval_duration_ms` from `llm.done`.
- No database schema migrations or new backend endpoints are required for v1.
