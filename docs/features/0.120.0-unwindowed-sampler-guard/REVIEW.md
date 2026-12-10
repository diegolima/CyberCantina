---
feature: unwindowed-sampler-guard
target_version: 0.120.0
document_type: review
status: completed
last_updated: 2026-12-10
---

# Architectural & Engineering Review
## Unwindowed Sampler Guard (`0.120.0`)

This review documents the structural traps, capability-cache interactions, relay parity seams, existing test expectations, and code-size budget limits identified prior to implementation.

---

## 1. Capability Cache Over-Stripping Trap (`capability_cache.py` & `remoteCapabilityCache.ts`)
- **Trap:** Both `TransportCapabilityCache.record_downgrade` (`backend/app/providers/capability_cache.py:172-240`) and `remoteCapabilityCache.recordDowngrade` (`frontend/src/local/remoteCapabilityCache.ts:207-287`) compute `stripped_sampler_tiers` by scanning `SAMPLER_FALLBACK_TIERS` in order:
  - Tier 1 (`idx=0`): `dry_multiplier`, `dry_base`, `dry_allowed_length`, `xtc_probability`, `xtc_threshold`, **`repeat_last_n`**
  - Tier 2 (`idx=1`): `min_p`, `top_k`, **`repetition_penalty`**
  - Tier 3 (`idx=2`): **`frequency_penalty`**, `presence_penalty`, `top_p`
  If a Tier-1 HTTP 400 fallback strips `repeat_last_n` on a long-form call (`max_tokens > 1024` or `long_form=True`) and cascades to also drop `frequency_penalty` (Tier 3) and `repetition_penalty` (Tier 2), `record_downgrade` / `recordDowngrade` would see keys missing from Tier 3 (`frequency_penalty`) and falsely record `stripped_sampler_tiers = 3`. Every subsequent turn—even short turns or turns relying on `min_p`, `top_p`, and `presence_penalty`—would then have **all** Tier 1–3 samplers wiped out (`min_p`, `top_p`, `top_k`, `presence_penalty` included).
- **Mitigation:**
  - Do **not** infer tier stripping from naive diffing over `UNWINDOWED_UNSAFE_PENALTY_KEYS` during a long-form Tier-1 cascade. Instead, pass `long_form: bool = False` (`longForm?: boolean`) into `record_downgrade`, `record_openai_capability_downgrade`, `recordDowngrade`, and `recordRemoteCapabilityDowngrade` (because `chapter_max_tokens` can be configured down to `512` in `AdminModelsTab.tsx:612` while `long_form=True` still triggers the cascade).
  - Compute `cascade_dropped_unwindowed = is_long_form_sampler_call(max_tokens=initial_payload.get("max_tokens"), long_form=long_form) and ("repeat_last_n" in initial_payload and "repeat_last_n" not in final_payload)`.
  - When scanning `SAMPLER_FALLBACK_TIERS`, for Tier 2 (`idx == 1`) and Tier 3 (`idx == 2`), exclude `UNWINDOWED_UNSAFE_PENALTY_KEYS` (`repetition_penalty`, `frequency_penalty`) from the diff check whenever `cascade_dropped_unwindowed` is True—only count non-cascade rejections (`min_p`/`top_k` for Tier 2, `presence_penalty`/`top_p` for Tier 3).
  - Apply the unwindowed long-form cascade (`strip_unwindowed_penalties_from_payload` / `stripUnwindowedPenaltiesFromPayload`) deterministically in two places:
    1. Inside `OpenAICompatProvider.next_bad_request_payload` / `stripNextSamplerTier` when Tier 1 removes `repeat_last_n` on a long-form request (`is_long_form=True`).
    2. Inside `TransportCapabilityCache.apply_to_payload` / `remoteCapabilityCache.applyToPayload` (and `applyCachedRemoteCapabilities`) after applying `hint.stripped_sampler_tiers` when `is_long_form=True` and `repeat_last_n` is no longer present.
  - Because `apply_to_payload` runs on every call, subsequent long-form calls on a Tier-1-downgraded endpoint still have `frequency_penalty` and `repetition_penalty` stripped automatically while `min_p`, `top_p`, `top_k`, and `presence_penalty` remain intact (`stripped_sampler_tiers == 1`).

---

## 2. Canonical Relay Path Parity (`transport_relay.py` → `samplerFilter.ts` / `webgpuDriver.ts`)
- **Trap:** When a provider is browser-relayed (`credential_storage == "browser"` or `provider_type in ("browser_ollama", "webgpu")`), `backend/app/engine/llm/transport_relay.py` resolves `resolve_wire_samplers(..., target_format="canonical")` **before** sending `samplers` inside `RelayLlmRequest.options` to the frontend (`remoteProviderDriver.ts` / `webgpuDriver.ts`):
  - In `target_format="canonical"`, `repeat_penalty` is not yet renamed to `repetition_penalty`, and `OPENROUTER_SAMPLER_CEILING` / `WEBGPU_SAMPLER_KEYS` are not yet applied unless `resolve_wire_samplers` inspects `provider_type` for unwindowed status.
  - Conversely, `frontend/src/local/samplerFilter.ts` (`filterOpenAiSamplers`, `filterWebGpuSamplers`) can receive raw or canonical sampler dicts directly in unit tests or future relay callers without `max_tokens` / `long_form` / `supported_parameters` unless those parameters are explicitly wired through `remoteProviderDriver.ts` and `webgpuDriver.ts`.
- **Mitigation:**
  - In `is_windowed_sampler_provider` (`backend/app/providers/samplers.py`), explicitly treat `target_format == "ollama"` **or** (`target_format == "canonical"` and `provider_type in ("ollama", "browser_ollama")`) as windowed so `browser_ollama` canonical relay calls preserve full Ollama samplers (including `custom` `frequency_penalty`-only long-form calls).
  - Pass `max_tokens` and `long_form` into `resolve_wire_samplers` in `transport_relay.py` (both `complete_text_relay` using `max_tokens` param and `stream_chat_relay` using `active_profile.max_tokens`), and forward `long_form` (when `True`) plus `sampler_preset` (`active_profile.samplers.preset` when non-null) on `RelayLlmOptions` via `local_relay.py` and `frontend/src/local/types.ts`.
  - Mirror the exact same unwindowed-provider + `isLongForm` + `supportedParameters` intersection + post-filter dependent-parameter gating + `samplerPreset` logic in `filterOpenAiSamplers` and `filterWebGpuSamplers` (`frontend/src/local/samplerFilter.ts`), keeping new option arguments optional (`opts?: { maxTokens?: number | null; longForm?: boolean; supportedParameters?: readonly string[] | null; samplerPreset?: SamplerPresetId | null }`) so existing direct callers remain compatible.
  - Because `sampler_preset` is explicitly forwarded over the relay: named presets (`"balanced" | "anti_cliche" | "grounded"`) strip unwindowed penalties at all `maxTokens`, while `"custom"` or omitted/`undefined` preserves raw short-turn configs (`maxTokens <= 1024` and `!longForm`) and strips on long-form (`longForm === true` or `maxTokens > 1024`).
  - Also ensure `transport_openai.py:_handle_openai_stream_error_status` and `telemetry_and_cache.py:next_openai_bad_request_payload` forward `long_form` into `adapter.next_bad_request_payload` (via `inspect.signature` check just like `is_suppress_mode`).

---

## 3. `LLMClient` Narrow-Signature Test-Fake Compatibility (`chapter_novelizer.py` & `llm_client.py`)
- **Trap:** Both `chapter_novelizer.py:406-413` (`_build_chapter_stream_kwargs`) and `phase4_prose.py:354-358` use `inspect.signature(client.stream_chat)` to avoid breaking test fakes that define narrow signatures (e.g., `async def stream_chat(self, messages, *, profile=None, disable_reasoning=False)`). Passing `long_form=True` unconditionally would trigger `TypeError` in existing chapter tests.
- **Mitigation:**
  - Add `long_form: bool = False` as an optional keyword-only argument on `LLMClient.complete_text` and `LLMClient.stream_chat` (`backend/app/engine/llm_client.py`), and pass it through to `telemetry_and_cache.attach_openai_samplers_kwarg`, `transport_openai`, and `transport_relay`.
  - In `chapter_novelizer.py:_build_chapter_stream_kwargs`, inspect `sig.parameters` for `"long_form"` or `VAR_KEYWORD` before setting `kwargs["long_form"] = True`.
  - Even when a fake omits `long_form`, `chapter_profile.max_tokens` is `4096` (`> UNWINDOWED_LONG_FORM_MAX_TOKENS`), so `max_tokens > 1024` also catches long-form chapter calls automatically.

---

## 4. `ProseDiagnostics` CTA, `NullableSamplerSlider` Editability & Notice Composition
- **Trap:**
  1. `frontend/src/components/chat/proseDiagnosticsHelpers.ts:241-250` checks `caps.supported.has("frequency_penalty") || caps.supported.has("presence_penalty") || caps.supported.has("repeat_penalty")` to decide whether to show `"Tune Actor Samplers"`. Removing `frequency_penalty` or `repeat_penalty` from `SamplerCapabilities.supported` in `getSamplerCapabilities()` would break that CTA and disable their sliders even for **short-turn Custom** configurations.
  2. `NullableSamplerSlider.tsx:67, 102, 109-115, 150` disables `<input>` controls, renders `"Unsupported"`, and hides the clear `X` button whenever `unsupportedReason` is truthy. Reusing `unsupportedReason` for auto-bypassed `Freq Pen` / `Repeat Pen` would mislabel them `"Unsupported"` and lock users out of editing or clearing `Custom` values on long-form/chapter profiles.
  3. On OpenRouter with `Balanced` / `Grounded`, `unsupportedActive` already renders `"Skipped on OpenRouter: ... (supported penalties still apply)."`, and `proseSamplers.test.tsx:270, 286, 303` asserts `"Skipped on Ollama:"`, `"Claude omits Top-P when Temperature is set"`, and `"inherit your Primary Actor preset (Anti-Cliché)"`. Adding a second banner naively would produce duplicate/contradictory "(supported penalties still apply)" messaging.
- **Mitigation:**
  - Leave `getSamplerCapabilities()` unchanged so `SamplerCapabilities.supported` continues to reflect raw wire parameter support.
  - Add `getUnwindowedBypassedSamplers(cfg, { providerType, protocol, supportedParameters, maxTokens, roleHint })` in `frontend/src/utils/samplerPresets.ts` returning `{ specs: SamplerFieldSpec[], reason: "unwindowed_preset" | "unwindowed_long_form" | null, providerLabel: string }`.
  - Add a separate `bypassedReason?: string | null` prop on `NullableSamplerSlider` (`NullableSamplerSlider.tsx` + `.prose-sampler-bypassed-pill` in `frontend/src/styles/09d-prose-samplers.css`) showing a `"Bypassed"` pill with `title={bypassedReason}` while keeping `effectiveDisabled = disabled || Boolean(unsupportedReason)` so `Custom` sliders remain editable and clearable.
  - In `ProseSamplerControl.tsx`, preserve `"Skipped on <Provider>:"` and `"Claude omits Top-P when Temperature is set"` strings, omit the redundant `"(supported penalties still apply)"` suffix on the unsupported banner whenever a bypass notice is also shown, and render a clear bypass notice stating that `Min-P`, `Top-P`, and `Presence Pen` still apply. Keep `ChapterModelOverrideControl` inherit hint unchanged.

---

## 5. Generic `openai_compat` Custom-Only `frequency_penalty` Edge Case
- **Trap:** Suppose a user configures `preset: "custom"` with `frequency_penalty: 0.15` and **no** `repeat_penalty` (or `repeat_penalty: 1.0`) on a generic `openai_compat` server whose `supported_parameters` is empty, and runs a 4096-token chapter. Because `repeat_penalty` is unset (`1.0`), `_gate_dependent_wire_keys` strips `repeat_last_n` — meaning the outgoing payload has **no** `repeat_last_n` sliding window!
- **Mitigation:**
  - In `resolve_wire_samplers` (and `filterOpenAiSamplers`), determine whether `repeat_last_n` is actually present in the resolved wire dict **after** gating and `supported_parameters` intersection (for `target_format == "openai"` / `"canonical"` when `provider_type` is not native Ollama).
  - If `is_long_form` is True and `"repeat_last_n" not in wire` (on any non-native-Ollama OpenAI/canonical target), strip `frequency_penalty`, `repeat_penalty`, and `repetition_penalty`. This catches `custom` `frequency_penalty`-only configs cleanly.

---

## 6. Existing Unit Tests, `mechanics:export` Sync & Code-Size Budgets
- **Existing tests that intentionally assert pre-fix behavior (must be updated alongside new guard tests):**
  - `backend/tests/test_prose_samplers.py`:
    - Lines 138–157: asserts `grounded` on `openrouter` (`claude-3.7-sonnet`) returns `frequency_penalty`, and `anti_cliche` on `openrouter` (`deepseek-chat`) with `supported_parameters=("temperature", "top_p", "frequency_penalty", "repetition_penalty")` returns `{"frequency_penalty", "repetition_penalty"}`. Under the new named-preset unwindowed guard, named presets omit `frequency_penalty` and `repetition_penalty` on OpenRouter; update those assertions (testing `custom` at short turn for OpenRouter pass-through) and add explicit coverage for all matrix cells (including `chapter_max_tokens=512` with `long_form=True` and `browser_ollama` canonical relay).
  - `frontend/src/local/__tests__/samplerFilter.test.ts`:
    - Lines 91–115: asserts `filterOpenAiSamplers` on `openrouter` (`claude-3.7-sonnet`) and `filterWebGpuSamplers` keep `frequency_penalty` and `repetition_penalty` when no `samplerPreset` / `longForm` is passed (preserved for raw/custom short-turn defaults; add explicit tests for `samplerPreset: "grounded"` / `"balanced"`, `maxTokens > 1024`, `longForm: true`, `supportedParameters` intersection, and Tier-1 cascade + `remoteCapabilityCache` non-inflation).
  - `frontend/src/components/models/__tests__/proseSamplers.test.tsx`:
    - Preserve SSR assertions on lines 270, 286, 303 (`"Skipped on Ollama:"`, `"Claude omits Top-P when Temperature is set"`, `"inherit your Primary Actor preset (Anti-Cliché)"`) and add SSR assertions for `"Bypassed"` pill, `"Auto-bypassed"`, and editable/clearable `Custom` sliders on long-form/chapter configs.
- **Generated Artifacts & Layering:**
  - `frontend/package.json` `mechanics:check` runs `node scripts/export-mechanics-catalog.mjs --check`, which fails CI if `backend/app/reference/game_mechanics_catalog.json` is not regenerated via `npm --prefix frontend run mechanics:export` after updating `mechanicsCatalog.ts`.
  - `frontend/.dependency-cruiser.cjs` permits sibling imports between `src/utils/` and `src/local/` (`no-utils-local-upward`). Define `UNWINDOWED_LONG_FORM_MAX_TOKENS = 1024` once in `frontend/src/utils/samplerPresets.ts` and import it in `frontend/src/local/samplerFilter.ts` and `frontend/src/components/world/mechanics/mechanicsCatalog.ts` instead of duplicating literals.
  - `backend/app/providers/samplers.py` is a zero-`app.*`-import leaf module (`backend/tach.toml`); keep all new constants and helpers inside `samplers.py` without adding upward imports.
- **Code-Size Budgets (`scripts/code_budget_baseline.json` & CI `<= 800` LOC / `<= 900` CSS / `<= 150` Python fn):**
  - `frontend/src/local/remoteProviderDriver.ts`: currently **1,414 / 1,463 LOC** (49 LOC headroom). Keep all new sampler filtering & Tier-1 cascade logic inside `frontend/src/local/samplerFilter.ts` (235 LOC) and `frontend/src/local/remoteCapabilityCache.ts` (356 LOC), passing only lightweight arguments in `remoteProviderDriver.ts`.
  - All other target files (`samplers.py` 309 LOC, `openai_compat.py` 708 LOC, `capability_cache.py` 254 LOC, `transport_openai.py` 726 LOC, `transport_relay.py` 349 LOC, `chapter_novelizer.py` 609 LOC, `llm_client.py` 319 LOC, `telemetry_and_cache.py` 395 LOC, `samplerPresets.ts` 478 LOC, `ProseSamplerControl.tsx` 250 LOC, `NullableSamplerSlider.tsx` 174 LOC) are well under their 800 LOC caps. Keep `transport_openai.py` and `openai_compat.py` cleanly below 800 LOC by placing shared payload-stripping helpers in `samplers.py`.

---

## Audit Trail
- **2026-12-10 (Pre-Implementation Adversarial Audit):** Resolved 9 findings across `FRD.md`, `REVIEW.md`, and `PLAN.md`: added `mechanics:export` regeneration (`game_mechanics_catalog.json`), replaced vague snapshot tracking with deterministic Tier-2/3 diff-exclusion + `long_form` forwarding in `record_downgrade` / `recordDowngrade`, classified `browser_ollama` canonical relay as windowed, wired `_handle_openai_stream_error_status` / `next_openai_bad_request_payload` / `applyCachedRemoteCapabilities` / `recordRemoteCapabilityDowngrade` / `ReasoningObjectOpenAiAdapter.nextBadRequestPayload`, added `NullableSamplerSlider` `bypassedReason` + `.prose-sampler-bypassed-pill` so `Custom` sliders stay editable, eliminated notice-banner conflicts, finalized `sampler_preset` relay contract, specified `supportedParameters` intersection in `filterOpenAiSamplers`, and deduplicated `UNWINDOWED_LONG_FORM_MAX_TOKENS` in `samplerPresets.ts`.
