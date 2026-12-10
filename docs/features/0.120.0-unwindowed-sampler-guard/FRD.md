---
feature: unwindowed-sampler-guard
target_version: 0.120.0
document_type: frd
status: completed
last_updated: 2026-12-10
---

# Feature Requirements Document (FRD)
## Unwindowed Sampler Guard for Cloud Gateways & Long-Form Chapter Generation

**Status:** Completed (`0.120.0`)  
**Scope:**
- **Backend:**
  - `backend/app/providers/samplers.py` *(shared constants + window-aware `resolve_wire_samplers` & post-fallback guard helper)*
  - `backend/app/providers/openai_compat.py` *(Tier-1 `repeat_last_n` cascade in `next_bad_request_payload`)*
  - `backend/app/providers/capability_cache.py` *(long-form Tier-1 post-apply guard without cache over-stripping)*
  - `backend/app/providers/local_relay.py` *(forward optional `long_form` & `sampler_preset` hints)*
  - `backend/app/engine/llm/telemetry_and_cache.py` *(pass `max_tokens` & `long_form` to `resolve_wire_samplers`, `apply_openai_capability_cache`, `record_openai_capability_downgrade`, and `next_openai_bad_request_payload`)*
  - `backend/app/engine/llm/transport_openai.py` *(forward `max_tokens` / `long_form` through payload builder, capability cache, `_handle_openai_stream_error_status`, and 400/422 retries)*
  - `backend/app/engine/llm/transport_relay.py` *(forward `max_tokens`, `long_form`, and `sampler_preset` to canonical `resolve_wire_samplers` and relay options)*
  - `backend/app/engine/llm_client.py` *(optional `long_form: bool = False` on `complete_text` & `stream_chat`)*
  - `backend/app/engine/chapter_novelizer.py` *(pass `long_form=True` in `_build_chapter_stream_kwargs` when supported by `client.stream_chat`)*
  - `backend/app/reference/game_mechanics_catalog.json` *(regenerated via `npm --prefix frontend run mechanics:export`)*
- **Frontend:**
  - `frontend/src/local/types.ts` *(optional `long_form?: boolean` and `sampler_preset?: SamplerPresetId | null` on `RelayLlmOptions`)*
  - `frontend/src/local/samplerFilter.ts` *(import `UNWINDOWED_LONG_FORM_MAX_TOKENS`, unwindowed preset/long-form + `supportedParameters` filtering in `filterOpenAiSamplers` & `filterWebGpuSamplers`, and Tier-1 cascade in `stripNextSamplerTier`)*
  - `frontend/src/local/remoteCapabilityCache.ts` *(long-form Tier-1 post-apply cascade in `applyToPayload` / `applyCachedRemoteCapabilities` and non-inflating Tier-2/3 diff exclusion in `recordDowngrade` / `recordRemoteCapabilityDowngrade`)*
  - `frontend/src/local/remoteProviderDriver.ts` *(pass `max_tokens`, `long_form`, `sampler_preset`, and `supported_parameters` through sampler filter, capability cache, and `ReasoningObjectOpenAiAdapter.nextBadRequestPayload` / retry loop)*
  - `frontend/src/local/webgpuDriver.ts` *(pass `max_tokens`, `long_form`, and `sampler_preset` to `filterWebGpuSamplers`)*
  - `frontend/src/utils/samplerPresets.ts` *(single frontend source of `UNWINDOWED_LONG_FORM_MAX_TOKENS` & `getUnwindowedBypassedSamplers`)*
  - `frontend/src/components/models/ProseSamplerControl.tsx` *(accept `maxTokens` & `roleHint`, render non-conflicting inline notice & pass `bypassedReason` to sliders)*
  - `frontend/src/components/models/NullableSamplerSlider.tsx` *(add `bypassedReason?: string | null` pill while keeping `Custom` sliders editable/clearable)*
  - `frontend/src/styles/09d-prose-samplers.css` *(style `.prose-sampler-bypassed-pill`)*
  - `frontend/src/components/models/ModelDeck.tsx`, `frontend/src/components/auth/RoutingRuleEditorModal.tsx`, `frontend/src/components/auth/ChapterModelOverrideControl.tsx` *(pass `maxTokens` and `roleHint` to `ProseSamplerControl`)*
  - `frontend/src/components/world/mechanics/mechanicsCatalog.ts` *(sync `directing-prose-samplers` with window-aware guard & `UNWINDOWED_LONG_FORM_MAX_TOKENS`)*

---

## 1. Problem Statement

Actor prose sampler presets (`0.98.0`) were designed primarily around local Llama/Ollama decoding where `repeat_last_n` (`64`–`256` tokens) bounds repetition penalties to a recent sliding window:
- `balanced`: `min_p: 0.05`, `frequency_penalty: 0.10`, `presence_penalty: 0.10`, `repeat_penalty: 1.03`, `repeat_last_n: 128`, `dry_multiplier: 0.5`
- `anti_cliche`: `min_p: 0.06`, `frequency_penalty: 0.20`, `presence_penalty: 0.25`, `repeat_penalty: 1.06`, `repeat_last_n: 256`, `dry_multiplier: 0.8`, `xtc_probability: 0.10`
- `grounded`: `top_p: 0.85`, `min_p: 0.08`, `frequency_penalty: 0.08`, `presence_penalty: 0.05`, `repeat_penalty: 1.03`, `repeat_last_n: 64`

On OpenRouter, NanoGPT, WebGPU, and generic OpenAI-compatible gateways that lack `repeat_last_n`:
1. `OPENROUTER_SAMPLER_CEILING` / `NANOGPT_SAMPLER_KEYS` / `WEBGPU_SAMPLER_KEYS` strip `repeat_last_n` and `dry_*`, leaving **unwindowed** `frequency_penalty` and `repetition_penalty` active.
2. OpenAI-spec `frequency_penalty` subtracts `penalty * total_count` cumulatively across the **entire completion** with zero windowing, while unwindowed `repetition_penalty` penalizes every token across both the prompt and completion (actively harmful for Chapter Novelization where the 12k-token transcript contains the character names and story beats to adapt).
3. On long-form completions (`max_tokens = 4096` in Chapter Novelization, or elevated Actor `max_tokens > 1024`), cumulative penalties starve normal punctuation and English function words.

### Empirical Incident (*"Secrets of St. Jude’s Academy"*, `chap_f65bd1d5dc1a`)
- The 27-turn source transcript (`depth 0..26`, ~12,149 estimated tokens) was verified clean and ran single-pass within `moonshotai/kimi-k3`'s 1,048,576-token OpenRouter context window.
- `chapter_novelizer.py` passed `apply_samplers=True` with `balanced` preset and `max_tokens = 4096`, sending `min_p: 0.05`, `frequency_penalty: 0.10`, `presence_penalty: 0.10`, and `repetition_penalty: 1.03` with no `repeat_last_n`.
- By word ~1,100, cumulative penalties reached **`-9.2` logits on `"."`**, **`-7.7` on `"the"`**, **`-6.1` on `","`**, and **`-4.4` on `"a"`**. Combined with `min_p: 0.05`:
  - Function-word density collapsed from `27.1%` (words 0–400) → `11.4%` (words 1200–1600) → `2.5%` (words 1600–2000) → `0.0%` (words 2400–3396).
  - `"."` was replaced by spaced `" ."` BPE tokens until `" ."` was penalized out too.
  - Unique-word ratio climbed to `98.5%` (unpunctuated thesaurus word salad), exhausting `max_tokens = 4096` at Turn #16 and losing Turns #17–26 entirely.

---

## 2. Goals & Non-Goals

### Goals
1. **Prevent Length-Induced Coherence Collapse Everywhere:** Eliminate unwindowed `frequency_penalty`, `repeat_penalty`, and `repetition_penalty` whenever output can exceed short RP turn lengths (`long_form=True` or `max_tokens > 1024`) and no `repeat_last_n` window is present on the wire.
2. **Cloud-Safe Named Presets:** Stop sending unwindowed `frequency_penalty` and `repeat_penalty`/`repetition_penalty` from named presets (`balanced`, `anti_cliche`, `grounded`) on unwindowed providers—even on short RP turns—relying instead on length-invariant `min_p`, `top_p`, `top_k`, and bounded `presence_penalty`.
3. **Preserve Local Windowed Presets & Short-Turn Custom Overrides:**
   - Keep full windowed presets (`repeat_last_n`, `repeat_penalty`, `frequency_penalty`, `DRY`, `XTC`) intact on native Ollama (`ollama`, `browser_ollama`) and on `openai_compat` / `aihorde` backends that actively support `repeat_last_n`.
   - Respect explicit `custom` `frequency_penalty` / `repeat_penalty` values on short turns (`max_tokens <= 1024` and `not long_form`) on unwindowed providers.
4. **Tier-1 Fallback & Capability-Cache Cascade Safety:** On generic `openai_compat` servers without pre-advertised `supported_parameters`, if `repeat_last_n` (Tier 1) is stripped by HTTP 400/422 retry or `TransportCapabilityCache` / `remoteCapabilityCache` on a long-form call, also drop `frequency_penalty` and `repetition_penalty` without inflating cached `stripped_sampler_tiers`.
5. **UI & Codex Transparency:** Surface clear inline capability notices and per-slider status in `ProseSamplerControl` whenever `Freq Pen` / `Repeat Pen` are auto-bypassed, and keep `mechanicsCatalog.ts` and wiki documentation synchronized.

### Non-Goals
- Changing `SAMPLER_PRESETS` numeric definitions for native Ollama or `repeat_last_n`-capable local engines.
- Disabling `apply_samplers=True` on Chapter Novelization (safe samplers like `min_p`, `top_p`, `top_k`, `presence_penalty`, and windowed local presets must continue to apply).
- Removing `frequency_penalty` or `repeat_penalty` from `SamplerCapabilities.supported` for OpenRouter/NanoGPT/WebGPU (short-turn `custom` overrides and `ProseDiagnostics` CTA recommendations remain active).

---

## 3. Functional Requirements & Invariants

### 3.1 Constants & Penalty Set
- `UNWINDOWED_LONG_FORM_MAX_TOKENS = 1024`:
  - Backend single source of truth: `backend/app/providers/samplers.py`.
  - Frontend single source of truth: `frontend/src/utils/samplerPresets.ts` (imported by `frontend/src/local/samplerFilter.ts` and `frontend/src/components/world/mechanics/mechanicsCatalog.ts`; never duplicated).
- Unwindowed unsafe penalty keys:
  - Canonical / Ollama: `frequency_penalty`, `repeat_penalty`
  - OpenAI wire: `frequency_penalty`, `repetition_penalty`
- Length-invariant samplers **never** stripped by this guard: `min_p`, `top_p`, `top_k`, `presence_penalty`, plus gated `dry_*` / `xtc_*` when supported.

### 3.2 Windowed vs. Unwindowed Provider Classification
A call has a **guaranteed or candidate sliding window** (`repeat_last_n`) iff:
1. `target_format == "ollama"` **or** (`target_format == "canonical"` and `provider_type in ("ollama", "browser_ollama")`) — native Ollama `/api/chat` supports `repeat_last_n`, either explicit or engine default, OR
2. `provider_type in ("openai_compat", "aihorde")` (or `"ollama"` / `"browser_ollama"` falling through to `target_format == "openai"` `/v1`) **and**:
   - `supported_parameters` is absent/empty (server may accept `repeat_last_n`), **or** `"repeat_last_n"` is in `supported_parameters`, **and**
   - `repeat_last_n` is actually present on the final wire payload (post-gating and post-capability-cache/retry).

Providers `openrouter`, `nanogpt`, and `webgpu` are **always unwindowed** because their ceilings omit `repeat_last_n`.

### 3.3 Decision Matrix (`resolve_wire_samplers`, `filterOpenAiSamplers`, `filterWebGpuSamplers`)

Let `is_long_form = bool(long_form) or (max_tokens is not None and max_tokens > 1024)`.  
Let `is_named_preset = cfg.preset in ("balanced", "anti_cliche", "grounded")`.

| Provider / Format | Config Mode | Short Turn (`max_tokens <= 1024`, `not long_form`) | Long-Form (`long_form=True` or `max_tokens > 1024`) |
| :--- | :--- | :--- | :--- |
| **Native Ollama** (`ollama`, `browser_ollama` native) | Named or Custom | Full Ollama samplers (`repeat_penalty`, `frequency_penalty`, `repeat_last_n`, etc.) | Full Ollama samplers (windowed by `repeat_last_n`) |
| **`openrouter`, `nanogpt`, `webgpu`** (always unwindowed) | **Named Preset** (`balanced`, `anti_cliche`, `grounded`) | Strip `frequency_penalty` & `repeat_penalty`/`repetition_penalty`; keep `min_p`, `top_p`, `top_k`, `presence_penalty` | Strip `frequency_penalty` & `repeat_penalty`/`repetition_penalty`; keep `min_p`, `top_p`, `top_k`, `presence_penalty` |
| **`openrouter`, `nanogpt`, `webgpu`** (always unwindowed) | **Custom** | **Respect** explicit `frequency_penalty` & `repetition_penalty` | **Strip** `frequency_penalty` & `repeat_penalty`/`repetition_penalty`; keep `min_p`, `top_p`, `top_k`, `presence_penalty` |
| **`openai_compat` / `aihorde` WITH `repeat_last_n`** (unstripped, `repeat_penalty != 1.0`) | Named or Custom | Full supported samplers including `repeat_last_n` | Full supported samplers (windowed by `repeat_last_n`) |
| **`openai_compat` / `aihorde` WITHOUT `repeat_last_n`** (omitted in `supported_parameters`, gated off because `repeat_penalty` unset/`1.0`, or stripped in Tier-1 fallback/cache) | Named Preset | Strip `frequency_penalty` & `repetition_penalty` when `supported_parameters` proves `repeat_last_n` unsupported | **Strip** `frequency_penalty` & `repetition_penalty` (both initial resolution and post-Tier-1 fallback/cache) |
| **`openai_compat` / `aihorde` WITHOUT `repeat_last_n`** | **Custom** | **Respect** explicit `frequency_penalty` & `repetition_penalty` | **Strip** `frequency_penalty` & `repetition_penalty` (both initial resolution and post-Tier-1 fallback/cache) |

> **Resulting effective cloud presets** (OpenRouter / NanoGPT / WebGPU / unwindowed gateways):
> - **Balanced:** `min_p: 0.05`, `presence_penalty: 0.10`
> - **Anti-Cliché:** `min_p: 0.06`, `presence_penalty: 0.25`
> - **Grounded:** `top_p: 0.85`, `min_p: 0.08`, `presence_penalty: 0.05`

### 3.4 Tier-1 Fallback & Capability-Cache Cascade Invariant
- When an `openai_compat` / `aihorde` request enters `TransportCapabilityCache.apply_to_payload` (or `remoteCapabilityCache.applyToPayload` / `applyCachedRemoteCapabilities`) or steps down via `OpenAICompatProvider.next_bad_request_payload` (or `stripNextSamplerTier`) and Tier 1 removes `repeat_last_n` on a long-form call (`is_long_form = bool(long_form) or (max_tokens > 1024)`):
  1. Immediately drop `frequency_penalty` and `repetition_penalty` from the resulting payload so the retry/cached request never sends unwindowed cumulative penalties.
  2. **Do not** inflate `stripped_sampler_tiers` in `record_downgrade` / `record_openai_capability_downgrade` / `recordDowngrade` / `recordRemoteCapabilityDowngrade`: pass `long_form` (in addition to reading `initial_payload.get("max_tokens")`) so whenever `is_long_form` is True and `repeat_last_n` was dropped between `initial_payload` and `final_payload`, the Tier-2 (`idx=1`) and Tier-3 (`idx=2`) diff checks ignore `UNWINDOWED_UNSAFE_PENALTY_KEYS` (`repetition_penalty`, `frequency_penalty`) and only count non-cascade rejections (`min_p`/`top_k` or `presence_penalty`/`top_p`).

### 3.5 Canonical Relay Path Parity & `supportedParameters` Filtering
- `transport_relay.py` resolves `resolve_wire_samplers(..., target_format="canonical", max_tokens=..., long_form=...)` and forwards `long_form` (when True) plus `sampler_preset` (from `active_profile.samplers.preset` when non-null) on `RelayLlmOptions` (`local_relay.py` → `frontend/src/local/types.ts`).
- Browser-side `filterOpenAiSamplers` and `filterWebGpuSamplers` (`frontend/src/local/samplerFilter.ts`) accept `{ maxTokens, longForm, supportedParameters, samplerPreset }`:
  - When `supportedParameters` is non-empty, `filterOpenAiSamplers` intersects wire keys against `supportedParameters` (respecting the `repeat_penalty` / `repetition_penalty` alias) and re-runs dependent-parameter gating (`dry_*`, `xtc_*`, `repeat_last_n`)—matching backend `resolve_wire_samplers`—before evaluating unwindowed `repeat_last_n` presence.
  - When `samplerPreset` is a named preset (`"balanced" | "anti_cliche" | "grounded"`), unwindowed `frequency_penalty` and `repetition_penalty` are stripped at all `maxTokens`; when `samplerPreset` is `"custom"` or omitted/`undefined`, raw short-turn configs (`maxTokens <= 1024` and `!longForm`) pass through while long-form configs (`longForm === true` or `maxTokens > 1024`) without `repeat_last_n` strip `frequency_penalty` and `repetition_penalty`.
- `remoteProviderDriver.ts` and `webgpuDriver.ts` wire `req.options.max_tokens`, `req.options.long_form`, `req.options.sampler_preset`, and `req.options.supported_parameters` through filtering, capability cache, and 400/422 retries.

### 3.6 UI Transparency & Documentation
- Extend `ProseSamplerControl` props with optional `maxTokens?: number | null` and `roleHint?: "actor" | "chapter"` (wired from `ModelDeck.tsx`, `RoutingRuleEditorModal.tsx`, and `ChapterModelOverrideControl.tsx`, while keeping `ChapterModelOverrideControl`'s existing inherit hint intact).
- Add `getUnwindowedBypassedSamplers(...)` in `frontend/src/utils/samplerPresets.ts` returning bypassed `Freq Pen` / `Repeat Pen` specs + reason (`"unwindowed_preset"` vs `"unwindowed_long_form"`), distinct from `getUnsupportedActiveSamplers` so `SamplerCapabilities.supported` stays intact:
  - Named preset on an unwindowed provider (OpenRouter, NanoGPT, WebGPU, or `supported_parameters` missing `repeat_last_n`): renders a clear inline bypass notice (e.g., `"Auto-bypassed on <Provider> (no sliding window): Freq Pen, Repeat Pen (Min-P, Top-P, and Presence Pen still apply)."`) and consolidates/omits the redundant `"(supported penalties still apply)"` suffix on the unsupported-params banner when both appear together, while preserving `"Skipped on <Provider>:"` and `"Claude omits Top-P when Temperature is set"`.
  - `Custom` preset on an unwindowed provider when `roleHint === "chapter"` or `maxTokens > 1024`: renders a long-form bypass notice (`"Auto-bypassed for long-form output (> 1,024 tokens, no sliding window): Freq Pen, Repeat Pen (Min-P, Top-P, and Presence Pen still apply)."`).
  - `Custom` preset on an unwindowed provider when `maxTokens <= 1024` (`roleHint !== "chapter"`): no bypass notice; `Freq Pen` and `Repeat Pen` remain active for short turns.
- Extend `NullableSamplerSlider` (`frontend/src/components/models/NullableSamplerSlider.tsx` + `frontend/src/styles/09d-prose-samplers.css`) with a separate `bypassedReason?: string | null` prop (rendering a `.prose-sampler-bypassed-pill` `"Bypassed"` badge with `title={bypassedReason}`) while keeping `effectiveDisabled = disabled || Boolean(unsupportedReason)` so `Custom` sliders remain editable and clearable (`X` button preserved) even when auto-bypassed on long-form/chapter profiles.
- Update `directing-prose-samplers` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` importing `UNWINDOWED_LONG_FORM_MAX_TOKENS` directly, and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.

---

## 4. Acceptance Criteria
1. Generating a `4096`-token chapter on OpenRouter (`moonshotai/kimi-k3`) with `balanced` (or `anti_cliche` / `grounded` / `custom`) never sends `frequency_penalty` or `repetition_penalty`, while still sending `min_p`, `top_p`, and `presence_penalty`.
2. Short RP turns (`max_tokens <= 1024`) on OpenRouter with named presets omit `frequency_penalty` and `repetition_penalty`, while short RP turns with `custom` still send explicit `frequency_penalty` / `repetition_penalty`.
3. Native Ollama (`ollama` / `browser_ollama`) continues to receive full windowed presets (`repeat_penalty`, `frequency_penalty`, `repeat_last_n`) for both short RP turns and `4096`-token chapters.
4. Generic `openai_compat` long-form calls that lose `repeat_last_n` via `supported_parameters`, `repeat_penalty=None/1.0`, Tier-1 HTTP 400 fallback, or capability cache immediately drop `frequency_penalty` and `repetition_penalty` without stripping `min_p` or `presence_penalty` on subsequent calls.
5. `ProseSamplerControl` accurately displays bypassed `Freq Pen` / `Repeat Pen` notices in `ModelDeck`, `RoutingRuleEditorModal`, and `ChapterModelOverrideControl` without breaking `ProseDiagnostics` CTA behavior.
6. All backend, frontend, architecture, mechanics, and code-budget checks pass.
