---
feature: webgpu-capability-advisor
target_version: 0.61.0
document_type: review
status: completed
last_updated: 2026-11-30
---

# Pre-Implementation Architectural Review — WebGPU Capability Advisor, Runtime Telemetry & OOM Recovery

## Architectural Traps & Mitigations

### 1. Permission Gate & Two-Branch Profile Mutation (`dependencies.py` vs. `singleUserMode`)
- **Trap:** In `backend/app/dependencies.py:295`, `resolve_effective_models()` loads `user_model_settings` **only** when `(settings.allow_user_model_overrides or settings.allow_user_providers) and user_id` — it does **not** check `current_user.role == "admin"`. Conversely, `backend/app/routers/settings.py:457` allows admins to call `PUT /api/profile/models` even when both flags are `false`, returning HTTP 200 while `resolve_effective_models()` silently ignores the saved user override. Furthermore, gating only on `allow_user_model_overrides` would wrongly lock out BYOP users auto-provisioned with personal WebGPU (`backend/app/providers/seeder.py:233`) when `allow_user_providers` is `true`. Finally, `singleUserMode` admins editing global defaults must update `appSettings` rather than creating a shadowed `user_actor_profile`, while `PUT /api/profile/models` callers must preserve `clerk_profile`, `clerk_mirrors_actor`, `model_routing`, and memory settings.
- **Mitigation:**
  - Use the exact backend-aligned permission gate:
    - `canEditUserProfile = Boolean(profileModels?.allow_user_model_overrides || profileModels?.allow_user_providers)`
    - `canEditSystemSettings = currentUser?.role === "admin" && Boolean(appSettings)`
    - `canEditWebGpuModel = canEditUserProfile || canEditSystemSettings`
  - Implement a two-branch persistence router in `App.tsx`:
    - **Branch A (`canEditUserProfile && (!singleUserMode || Boolean(profileModels?.user_actor_profile))`):** Build `UserModelSettingsPayload` exclusively via `extractDraftFromProfileSettings(profileModels)` + `buildUserModelSettingsPayload(nextDraft, profileModels)` so `clerk_profile` (when not mirrored), `clerk_mirrors_actor`, `model_routing`, and recall settings stay intact, call `api.updateProfileModels(payload)`, and update `setProfileModels(res)`.
    - **Branch B (`canEditSystemSettings` when `!canEditUserProfile || (singleUserMode && !profileModels?.user_actor_profile)`):** Call `api.updateSettings({ ...appSettings, actor_profile: { ...appSettings.actor_profile, model: nextModel, context_size: nextCtx } })`, update `setAppSettings(res.settings)`, and refresh `setProfileModels(await api.getProfileModels())`.
  - Test the pure profile-switch routing helper across all permission and `singleUserMode` combinations.

### 2. React Context Hierarchy Inversion Between `App.tsx` and `LocalRelayProvider`
- **Trap:** `App.tsx` renders `<LocalRelayProvider currentUser={currentUser}>` (`App.tsx:1070`), making `App.tsx` the **parent** of `LocalRelayProvider`. `App.tsx` therefore cannot call `useLocalRelay()` or `useOptionalLocalRelay()` to read `webgpuCapabilities`, `cachedWebGpuModels`, or `allProviders`, and `LocalRelayContext.tsx` cannot import `App.tsx` or `components/` (`no-providers-to-ui` / `no-imports-from-app-or-main` in `frontend/.dependency-cruiser.cjs`).
- **Mitigation:**
  - Pass `effectiveActorModel`, `canEditWebGpuModel`, and `onSwitchWebGpuModel` as optional props from `App.tsx` down into `<LocalRelayProvider>`.
  - Host the guarded one-time Low-tier auto-down-tier `useEffect` inside `LocalRelayProvider` (using those props + internal `webgpuCapabilities`, `cachedWebGpuModels`, and `allProviders`) and expose `webgpuAutoDowngradedFrom` + `dismissAutoDowngradeNotice` in `LocalRelayContextValue` for `HomeScreen`.
  - Keep `LocalRelayProvider`'s recovery and speed-nudge toast buttons wired through the `onSwitchWebGpuModel` prop (plus unloading stale VRAM via `unloadWebGpu()` when `activeJobs === 0`).

### 3. Guaranteed `no-circular` Cycle & WebLLM 1 GiB Storage Buffer Fallback
- **Trap (Circular Import):** Placing `checkWebGpuAdapter()` in `webgpuCatalog.ts` delegating to `webgpuCapabilities.ts` while `webgpuCapabilities.ts` imports catalog constants/helpers from `webgpuCatalog.ts` creates a runtime cycle (`webgpuCatalog <-> webgpuCapabilities`) that fails `npm --prefix frontend run arch:check` (`no-circular`).
- **Trap (WebLLM Binary Fallback):** In `@mlc-ai/web-llm`'s `detectGPUDevice()`, WebLLM requests `maxStorageBufferBindingSize = 1 GiB` (`1 << 30`) and falls back directly to `128 MiB` (`1 << 27`) if `adapter.limits.maxStorageBufferBindingSize < 1 GiB` (including `512 MiB`!), warning that `< 1 GiB` only supports low-resource models (`Qwen2.5-7B-Instruct-q4f16_1-MLC` has `low_resource_required: false`).
- **Mitigation:**
  - Enforce a strict one-way DAG: keep `frontend/src/local/webgpuCatalog.ts` as a pure data/clamping leaf with zero imports from `webgpuCapabilities.ts`; move `checkWebGpuAdapter()` into `frontend/src/local/webgpuCapabilities.ts` (`webgpuCapabilities.ts -> webgpuCatalog.ts`) and migrate all 4 callers (`webgpuDriver.ts`, `LocalRelayContext.tsx`, `ProviderEditor.tsx`, `ProvidersContext.tsx`) atomically in Step 2.
  - Require `maxStorageBufferBindingSize >= 1024 ** 3` (1 GiB) for both `high_candidate` and `mid_4b_candidate` in `classifyWebGpuCapabilities()`.

### 4. `@mlc-ai/web-llm` Bundle Isolation, `ModelNotFoundError` & Cached Quota False Positives
- **Trap:**
  - Importing `hasModelInCache` statically at top-level in `webgpuCatalog.ts`, `LocalRelayContext.tsx`, or `ModelPicker.tsx` pulls `@mlc-ai/web-llm` into the main Vite bundle.
  - `webllm.hasModelInCache(modelId)` throws `ModelNotFoundError` if `modelId` is missing from `prebuiltAppConfig`, so a bare `Promise.all(modelNames.map(hasModelInCache))` fails the whole batch on one unknown ID.
  - Checking free storage quota against a model that is *already* cached triggers false `"Tight storage"` warnings because the cached weights themselves consume ~5.1 GB of quota.
- **Mitigation:**
  - Lazy-import `@mlc-ai/web-llm` inside `getCachedWebGpuModels()` **only** when a `webgpu` provider is present/selected, and wrap each per-model `hasModelInCache(id)` call with `.catch(() => false)`.
  - Refresh `cachedWebGpuModels` both when a WebGPU provider becomes present/selected and immediately whenever `onLoadedModelChange` transitions to a non-null model.
  - In `assessWebGpuModelFit(spec, capabilities, isCached)`, bypass storage-quota risk checks whenever `isCached === true`.

### 5. Wedged Worker in `ensureEngine()` & `execute()`, `DeviceLostError` Misclassification & Stale VRAM
- **Trap:**
  - `webGpuDriver.ts` currently has no `catch` block inside `execute()` (`try { ... } finally { ... }`) and never calls `this.worker.terminate()`. A mid-generation `DeviceLostError` / OOM leaves `this.worker` wedged and `this.engine`/`this.loadedModel` stale, never firing `onFailureRecovery`.
  - `@mlc-ai/web-llm`'s `DeviceLostError` message reads `"The WebGPU device was lost while loading the model. This issue often occurs due to running out of memory (OOM)..."`. `LocalRelayContext.tsx:352` currently matches `lower.includes("webgpu")`, misclassifying every WebGPU OOM crash as `code: "webgpu_unsupported"` so the backend displays `"WebGPU is not supported or enabled in this browser"` instead of an inference/OOM failure.
  - `HomeScreen.tsx:602` hides `"Preload Browser Model"` whenever `Boolean(relay?.webgpuLoadedModel)` is true—even after switching to a different model—and switching models does not unload the previous model from VRAM.
- **Mitigation:**
  - Add an explicit `catch (err)` block in `webGpuDriver.execute()` (matching `ensureEngine()`): classify via `classifyWebGpuError(err)`, call `this.worker?.terminate()`, reset `worker`/`engine`/`loadedModel`/`loadedContext` on `oom_or_device_lost` or fatal init failure, emit `onLoadedModelChange(null)` + `onFailureRecovery`, and rethrow.
  - In `LocalRelayContext.tsx:347-358`, classify WebGPU errors with `classifyWebGpuError(err)`: map `"oom_or_device_lost"` and `"storage_quota"` to `"inference_failed"`, reserving `"webgpu_unsupported"` strictly for `"shader_unsupported"` and missing-adapter/unsupported-browser errors.
  - Call `unloadWebGpu()` during a model switch when `activeJobs === 0`, and fix `HomeScreen.tsx:602` to check `relay?.webgpuLoadedModel !== effectiveActorModel.model`.

### 6. Prefill Contamination in `eval_duration_ms` & Throughput Nudges
- **Trap:** Including `ensureEngine()` (cold download/shader compilation) or prompt prefill (5–20+ seconds on CyberCantina's 2.5k–6k-token Zone 1–4 prompts) inside `eval_duration_ms` distorts `tok/s`: a healthy 7B GPU decoding at 18 tok/s over 60 tokens with 12s prefill measures ~3.9 tok/s and falsely triggers a `< 6 tok/s` downgrade nudge, while diverging from Ollama's decode-only `eval_duration`. Meanwhile, `@mlc-ai/web-llm` already exposes `usage.extra.decode_tokens_per_s` when `stream_options: { include_usage: true }` is passed.
- **Mitigation:**
  - Start timers strictly **after** `await this.ensureEngine(...)` resolves.
  - Derive `eval_duration_ms` from `usage.extra.decode_tokens_per_s` first (`Math.round((completion_tokens / decode_tokens_per_s) * 1000)`), falling back to streaming `firstTokenMs -> endMs` decode timing, and using `genStartMs -> endMs` only as a last resort.
  - Record throughput nudge samples only when `completion_tokens >= 30` and `eval_duration_ms >= 200`, require `>= 2` qualifying samples, and persist per-model dismissal in `localStorage` (`cantina_webgpu_speed_nudge_dismissed_v1:<model>`).

### 7. Cross-Browser Quirks, Layering (`arch:check` / `css:audit`), and `renderToStaticMarkup` Testability
- **Trap:**
  - `adapter.info` vs. legacy async `adapter.requestAdapterInfo()`, `adapter.info.isFallbackAdapter` vs. `adapter.isFallbackAdapter`, Chromium-only `navigator.deviceMemory`, and `navigator.storage.estimate()` restrictions in Private/Incognito tabs can vary or throw.
  - `frontend/package.json` runs Vitest without `jsdom`. Currently `LocalRelayContext` is not exported (`LocalRelayContext.tsx:54`), `ModelPicker` / `ProviderEditor` can be rendered in tests without `<LocalRelayProvider>` (e.g., `browserCredentialStoreUi.test.tsx`), and `ProviderEditor` populates `webgpuCheck` only inside `useEffect` (which never runs in `renderToStaticMarkup`).
  - `frontend/scripts/audit-css.mjs` fails on unused CSS classes or `!important`.
- **Mitigation:**
  - Wrap every browser API probe in defensive `try/catch` and treat `null` `deviceMemoryGb` / `storageAvailableBytes` as unknown rather than constrained.
  - Keep pure logic in `frontend/src/local/webgpuCapabilities.ts` (respecting `src/local/` layer rules in `frontend/.dependency-cruiser.cjs`).
  - Export `LocalRelayContext` for test providers, use `useOptionalLocalRelay()` in `ModelPicker.tsx` and `ProviderEditor.tsx` (initializing `ProviderEditor`'s `webgpuCheck` from `relay?.webgpuCapabilities ?? null`), and keep `browserCredentialStoreUi.test.tsx` passing without `<LocalRelayProvider>`.
  - Add CSS classes in `frontend/src/styles/09-providers-and-models.css` alongside their TSX consumers with zero `!important`, reserving `--accent-rose` strictly for OOM/unsupported errors and `--accent-amber`/`--accent-violet` for assistive recommendations.
