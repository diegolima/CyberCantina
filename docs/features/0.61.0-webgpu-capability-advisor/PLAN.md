---
feature: webgpu-capability-advisor
target_version: 0.61.0
document_type: plan
status: completed
last_updated: 2026-11-30
---

# Implementation Plan — WebGPU Capability Advisor, Runtime Telemetry & OOM Recovery

## Step 1: Worktree & Feature Package
- [x] Create isolated worktree `.worktrees/webgpu-capability-advisor` on branch `feat/webgpu-capability-advisor`
- [x] Author `FRD.md` (`docs/features/TBD-webgpu-capability-advisor/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-webgpu-capability-advisor/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-webgpu-capability-advisor/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Capability Probe, Tier Classifier, Model Fit, Cache Helper & Atomic Caller Migration
- [x] Extend `frontend/src/local/types.ts` with WebGPU capability, model fit, runtime metrics, speed nudge, and failure recovery types (`WebGpuTier`, `WebGpuAdapterInfoSnapshot`, `WebGpuCapabilities`, `WebGpuModelFit`, `WebGpuErrorKind`, `WebGpuFailureRecovery`, `WebGpuSpeedNudge`).
- [x] Create `frontend/src/local/webgpuCapabilities.ts` (one-way `webgpuCapabilities.ts -> webgpuCatalog.ts`, zero reverse imports from `webgpuCatalog.ts`):
  - `probeWebGpuCapabilities()` and `checkWebGpuAdapter()` requesting `{ powerPreference: "high-performance" }`, enforcing hard gates (`isFallbackAdapter`, missing `shader-f16`), reading limits, `adapter.info` / `requestAdapterInfo()`, `navigator.deviceMemory`, mobile heuristic, and `navigator.storage.estimate()`.
  - Pure `classifyWebGpuCapabilities(signals)` implementing `unsupported | low | standard | mid_4b_candidate | high_candidate`, requiring `maxStorageBufferBindingSize >= 1024 ** 3` (1 GiB, matching WebLLM's `1 << 30` threshold) for `high_candidate` and `mid_4b_candidate`.
  - Pure `assessWebGpuModelFit(spec, capabilities, isCached)` returning `{ status, reason, isCached }`, suppressing storage-quota `"Tight storage"` / `"risky"` warnings when `isCached === true`.
  - Pure `classifyWebGpuError(err)` returning `"oom_or_device_lost" | "storage_quota" | "shader_unsupported" | "unknown"` and `recommendFallbackModel(failedModel)`.
  - Pure throughput tracker/evaluator (`recordWebGpuSpeedSample`, `evaluateWebGpuSpeedNudge`).
  - Lazy cache status helper `getCachedWebGpuModels(modelNames)` that lazy-imports `hasModelInCache` from `@mlc-ai/web-llm` only when needed and wraps each per-model check in `.catch(() => false)` so `ModelNotFoundError` never aborts the batch.
- [x] Remove `checkWebGpuAdapter` from `frontend/src/local/webgpuCatalog.ts` (keeping `webgpuCatalog.ts` a pure data/clamping leaf) and atomically update all 4 callers (`webgpuDriver.ts`, `LocalRelayContext.tsx`, `ProviderEditor.tsx`, `ProvidersContext.tsx`) to import `checkWebGpuAdapter` / `probeWebGpuCapabilities` from `webgpuCapabilities.ts`.
- [x] Add Vitest unit tests (`frontend/src/local/__tests__/webgpuCapabilities.test.ts`) covering:
  - All tier branches, boundary values, and unsupported gates (`shader-f16`, `isFallbackAdapter`);
  - `maxStorageBufferBindingSize = 512 MiB` NOT promoting to `high_candidate` / `mid_4b_candidate` (requires `1 GiB`);
  - `isCached === true` suppressing storage-quota risk in `assessWebGpuModelFit`;
  - `getCachedWebGpuModels` tolerating `ModelNotFoundError` per model;
  - Error classification and speed-nudge thresholds.
- [x] **Step 2 Verification Gate:** `npm --prefix frontend run arch:check && npm --prefix frontend run build && npm --prefix frontend test`

## Step 3: `webGpuDriver.ts` Decode Telemetry & OOM Worker Recovery
- [x] Update `frontend/src/local/webgpuDriver.ts`:
  - Start generation timing strictly *after* `await this.ensureEngine(...)` completes so cold download/shader compilation never pollutes `eval_duration_ms`.
  - Pass `stream_options: { include_usage: true }` in streaming mode (handling graceful fallback if unsupported) and extract `prompt_tokens`, `completion_tokens`, and `usage.extra?.decode_tokens_per_s` in both streaming and non-streaming modes.
  - Derive decode-only `eval_duration_ms`: prefer `usage.extra.decode_tokens_per_s` (`Math.round((completion_tokens / decode_tokens_per_s) * 1000)`), falling back to streaming `firstTokenMs -> endMs`, and `genStartMs -> endMs` only as a last resort.
  - Add `onFailureRecovery` and `onSpeedMetrics` listener hooks on `WebGpuStateListener`.
  - Wrap **both** `ensureEngine()` **and** `execute()` with error classification via `classifyWebGpuError(err)`; on `oom_or_device_lost` or fatal engine init failure, call `this.worker?.terminate()`, reset `this.worker`/`this.engine`/`this.loadedModel`/`this.loadedContext`, emit `onLoadedModelChange(null)`, emit `onFailureRecovery`, and rethrow.
- [x] Add Vitest unit tests (`frontend/src/local/__tests__/webgpuDriver.test.ts`) covering:
  - Mid-stream `DeviceLostError` inside `execute()` terminating `this.worker`, clearing `loadedModel`, and emitting `onFailureRecovery`;
  - Decode-only `eval_duration_ms` excluding `ensureEngine()` time and preferring `usage.extra.decode_tokens_per_s` over prefill-contaminated wall-clock duration.
- [x] **Step 3 Verification Gate:** `npm --prefix frontend run build && npm --prefix frontend test`

## Step 4: `LocalRelayContext.tsx` & `App.tsx` Two-Branch Profile Switching + Guarded Auto-Down-Tier
- [x] Update `frontend/src/providers/LocalRelayContext.tsx`:
  - Export `LocalRelayContext` (for `renderToStaticMarkup` tests) alongside `useLocalRelay` / `useOptionalLocalRelay`.
  - Accept optional props from `App.tsx`: `effectiveActorModel`, `canEditWebGpuModel`, and `onSwitchWebGpuModel`.
  - Expose `webgpuCapabilities`, `cachedWebGpuModels`, `webgpuFailureRecovery`, `webgpuSpeedNudge`, `webgpuAutoDowngradedFrom`, `dismissAutoDowngradeNotice`, and `refreshWebGpuCacheStatus`.
  - Trigger `refreshWebGpuCacheStatus` when a WebGPU provider is present/selected **and** immediately whenever `onLoadedModelChange` transitions to a non-null model.
  - Host the guarded one-time Low-tier auto-down-tier `useEffect` inside `LocalRelayProvider` (`cantina_webgpu_low_tier_handled_v1:<userId>`), firing only when `tier === "low"`, active Actor provider is `webgpu`, active model is untouched `DEFAULT_WEBGPU_MODEL`, `cachedWebGpuModels` confirms 3B is not cached, and `canEditWebGpuModel === true`.
  - Route `req.driver === "webgpu"` errors in `handleLlmRequest` through `classifyWebGpuError(err)` so `"oom_or_device_lost"` and `"storage_quota"` map to `"inference_failed"` (never `"webgpu_unsupported"`), reserving `"webgpu_unsupported"` strictly for `"shader_unsupported"` / missing-adapter errors.
  - Persist speed-nudge dismissal under `cantina_webgpu_speed_nudge_dismissed_v1:<model>`; hide the recovery fallback switch button when `fallbackModel === null` (already on `1.7B`) or `!canEditWebGpuModel`; call `unloadWebGpu()` during model switch when `activeJobs === 0`.
  - Render recovery toast (`--accent-rose` border) and dismissible speed-nudge toast (`--accent-amber` / `--accent-violet` assistive styling) inside `.local-relay-toast-stack`.
- [x] Update `frontend/src/App.tsx`:
  - Extract pure profile-switch helper and implement `handleSwitchWebGpuModel(nextModel, opts?)` using the backend-aligned two-branch persistence matrix:
    - `canEditUserProfile = Boolean(profileModels?.allow_user_model_overrides || profileModels?.allow_user_providers)`
    - `canEditSystemSettings = currentUser?.role === "admin" && Boolean(appSettings)`
    - **Branch A (`canEditUserProfile && (!singleUserMode || Boolean(profileModels?.user_actor_profile))`):** `extractDraftFromProfileSettings` + `buildUserModelSettingsPayload` -> `api.updateProfileModels` -> `setProfileModels(res)`.
    - **Branch B (`canEditSystemSettings` fallback):** `api.updateSettings` updating `actor_profile` (`model`, `context_size`) -> `setAppSettings` + refresh `api.getProfileModels()`.
  - Pass `effectiveActorModel`, `canEditWebGpuModel`, and `onSwitchWebGpuModel` into `<LocalRelayProvider>`.
- [x] Add Vitest unit tests covering:
  - `LocalRelayContext` WebGPU relay error mapping (`DeviceLostError` -> `"inference_failed"`, `shader-f16`/missing adapter -> `"webgpu_unsupported"`);
  - Pure profile-switch routing helper (`allow_user_providers`-only BYOP users, `singleUserMode`/admin system settings fallback, `clerk_mirrors_actor: true`, preservation of non-mirrored `clerk_profile`).
- [x] **Step 4 Verification Gate:** `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`

## Step 5: UI Surface Integration (`HomeScreen`, `ModelPicker`, `ProviderEditor`) & Styles
- [x] Update `frontend/src/components/HomeScreen.tsx`:
  - Show dynamic model size/context details via `getWebGpuModelSpec(effectiveActorModel?.model)`.
  - Fix Preload visibility condition to `relay?.webgpuLoadedModel !== effectiveActorModel.model` so switching models makes Preload available for the newly selected model.
  - Surface `.home-webgpu-notice` when `activeActorProvider?.type === "webgpu" && (!noticeDismissed || Boolean(relay?.webgpuAutoDowngradedFrom))` (with Dismiss clearing `dismissAutoDowngradeNotice()` as well).
  - Show specific unsupported gate reason (`shader-f16` / software fallback adapter), auto-down-tiered explanation banner, one-click Upgrade CTA (`Try Qwen 2.5 7B (~5.1 GB, 8k ctx)` or `Try Qwen 3 4B (~3.4 GB, 8k ctx)`), and one-click Low-tier Downgrade CTA when `canEditWebGpuModel` is `true`.
- [x] Update `frontend/src/components/models/ModelPicker.tsx`:
  - Read relay state via `useOptionalLocalRelay()` (never `useLocalRelay()`).
  - Annotate WebGPU `<option>` items with fit/cache hints (`· Recommended`, `· Cached`, `· High VRAM risk`, `· Tight storage`, `· Unsupported`) and display a warning banner when a selected model is `risky` or `incompatible`.
- [x] Update `frontend/src/components/providers/ProviderEditor.tsx`:
  - Widen `webgpuCheck` state to `WebGpuCapabilities | null`, initializing from `useOptionalLocalRelay()?.webgpuCapabilities ?? null` (refreshed via `probeWebGpuCapabilities()` in `useEffect`).
  - Render compact WebGPU hardware diagnostics (adapter vendor/arch, `shader-f16`, buffer limits, estimated free storage, and detected tier) inside the WebGPU provider note block.
- [x] Add new CSS classes to `frontend/src/styles/09-providers-and-models.css` (zero `!important`, semantic tokens only).
- [x] Add `ReactDOMServer.renderToStaticMarkup` Vitest tests covering:
  - Recovery toast (both with a fallback model and with `fallbackModel === null` on `1.7B`);
  - Speed-nudge toast;
  - `HomeScreen` notice variants (unsupported, auto-downgraded, upgrade CTA, preload after switch);
  - `ModelPicker` fit annotations/warnings;
  - `ProviderEditor` diagnostics (and verify `browserCredentialStoreUi.test.tsx` still passes without `<LocalRelayProvider>`).
- [x] **Step 5 Verification Gate:** `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`

## Step 6: Full Verification & Unconditional Architecture Docs Regeneration
- [x] Run backend checks inside `.worktrees/webgpu-capability-advisor`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
- [x] Run frontend full suite inside `.worktrees/webgpu-capability-advisor`:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] Unconditionally regenerate and verify architecture docs (creating `webgpuCapabilities.ts` updates `FRONTEND_GRAPH.md` / `CROSS_LAYER_MAP.md`):
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Step 7: Planned Wiki Updates (Deferred Until Merge to `main`)
Per `AGENTS.md`, record planned `../cybercantina-wiki` updates here during implementation and apply/commit them at merge time:
- [x] `../cybercantina-wiki/Providers-Models-and-Embeddings.md`: Document WebGPU hardware/browser requirements (`shader-f16`, non-fallback GPU adapter), capability diagnostics in Provider Editor, Model Picker fit/cached badges, and OOM fallback recovery.
- [x] `../cybercantina-wiki/Context-Sizing-and-Performance.md`: Document WebGPU model tiers (`1.7B` constrained, `3B` default at 4k ctx, `4B`/`7B–8B` upgrades at 8k ctx), browser storage quota margins, and measured decode `tok/s` performance nudges.
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: Document the updated HomeScreen WebGPU notice (automatic low-tier down-tier explanation and one-click upgrade/downgrade buttons).
