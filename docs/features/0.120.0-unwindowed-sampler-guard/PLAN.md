---
feature: unwindowed-sampler-guard
target_version: 0.120.0
document_type: plan
status: completed
last_updated: 2026-12-10
---

# Implementation Plan
## Unwindowed Sampler Guard (`0.120.0`)

---

## Phase 1 — Backend Leaf Guard, Provider Adapters & Capability Cache
- [x] Update `backend/app/providers/samplers.py` (keep zero `app.*` imports):
  - [x] Export `UNWINDOWED_LONG_FORM_MAX_TOKENS = 1024` and `UNWINDOWED_UNSAFE_PENALTY_KEYS = frozenset({"frequency_penalty", "repeat_penalty", "repetition_penalty"})`.
  - [x] Add `is_long_form_sampler_call(max_tokens: int | None = None, long_form: bool = False) -> bool`.
  - [x] Add `is_windowed_sampler_provider(provider_type: str, target_format: SamplerWireFormat, supported_parameters: Sequence[str] | None = None) -> bool` returning True iff `target_format == "ollama"` OR (`target_format == "canonical"` and `provider_type in ("ollama", "browser_ollama")`) OR (`provider_type in ("openai_compat", "aihorde", "ollama", "browser_ollama")` with `target_format != "canonical"` / OpenAI-compat and (`supported_parameters` empty or `"repeat_last_n"` in `supported_parameters`)).
  - [x] Extend `resolve_wire_samplers(...)` with optional `max_tokens: int | None = None` and `long_form: bool = False`:
    - [x] On unwindowed providers (`openrouter`, `nanogpt`, `webgpu`, or `openai_compat`/`aihorde` when `supported_parameters` omits `repeat_last_n`), strip `UNWINDOWED_UNSAFE_PENALTY_KEYS` for named presets (`balanced`, `anti_cliche`, `grounded`) at all `max_tokens`, and for `custom` whenever `is_long_form_sampler_call(...)` is True.
    - [x] On non-native-Ollama `"openai"` / `"canonical"` calls (i.e., excluding `target_format == "ollama"` and excluding `browser_ollama` on `"canonical"`) where `is_long_form_sampler_call(...)` is True and `"repeat_last_n"` is absent from the post-gated wire dict (e.g., `custom` `frequency_penalty`-only config), also strip `UNWINDOWED_UNSAFE_PENALTY_KEYS`.
  - [x] Add `strip_unwindowed_penalties_from_payload(payload: dict[str, Any], *, max_tokens: int | None = None, long_form: bool = False) -> dict[str, Any]` for post-Tier-1 fallback and capability-cache application.
- [x] Update `backend/app/providers/openai_compat.py`:
  - [x] Accept optional `long_form: bool = False` in `OpenAICompatProvider.next_bad_request_payload` and forward it through `_ReasoningObjectOpenAICompatProvider.next_bad_request_payload` `super()` call.
  - [x] When Tier 1 removes `repeat_last_n` on a long-form call (`is_long_form_sampler_call(max_tokens=payload.get("max_tokens"), long_form=long_form)`), also strip `frequency_penalty` and `repetition_penalty` from the retry payload.
- [x] Update `backend/app/providers/capability_cache.py`:
  - [x] Accept optional `long_form: bool = False` in `TransportCapabilityCache.apply_to_payload(...)`.
  - [x] After applying `hint.stripped_sampler_tiers`, if `is_long_form_sampler_call(max_tokens=out.get("max_tokens"), long_form=long_form)` and `"repeat_last_n"` is absent from `out`, strip `frequency_penalty` and `repetition_penalty` while leaving `min_p`, `top_p`, `top_k`, and `presence_penalty` untouched.
  - [x] Accept optional `long_form: bool = False` in `TransportCapabilityCache.record_downgrade(...)` and compute `cascade_dropped_unwindowed = is_long_form_sampler_call(max_tokens=initial_payload.get("max_tokens"), long_form=long_form) and ("repeat_last_n" in initial_payload and "repeat_last_n" not in final_payload)`. When scanning `SAMPLER_FALLBACK_TIERS`, exclude `UNWINDOWED_UNSAFE_PENALTY_KEYS` from Tier 2 (`idx == 1`) and Tier 3 (`idx == 2`) diff checks whenever `cascade_dropped_unwindowed` is True so Tier-1 cascade never inflates `stripped_sampler_tiers`.

## Phase 2 — Backend LLM Transports & Chapter Call Sites
- [x] Update `backend/app/engine/llm/telemetry_and_cache.py`:
  - [x] Extend `attach_openai_samplers_kwarg` to accept `max_tokens: int | None = None` and `long_form: bool = False` and forward them to `resolve_wire_samplers(...)`.
  - [x] Extend `apply_openai_capability_cache` to accept and forward `long_form: bool = False` into `transport_capability_cache.apply_to_payload(...)`.
  - [x] Extend `record_openai_capability_downgrade` to accept and forward `long_form: bool = False` into `transport_capability_cache.record_downgrade(...)`.
  - [x] Extend `next_openai_bad_request_payload` to accept `long_form: bool = False` and forward it via `inspect.signature(adapter.next_bad_request_payload)` check alongside `is_suppress_mode`.
- [x] Update `backend/app/engine/llm/transport_openai.py`:
  - [x] Add `long_form: bool = False` to `complete_text_openai`, `stream_chat_openai`, `_build_openai_text_payload`, `_build_openai_stream_payload`, and `_handle_openai_stream_error_status`.
  - [x] Forward `max_tokens` (`active_profile.max_tokens` for streaming) and `long_form` to `attach_openai_samplers_kwarg`, `apply_openai_capability_cache`, `record_openai_capability_downgrade`, and `next_openai_bad_request_payload` (both in `complete_text_openai` and `_handle_openai_stream_error_status`).
- [x] Update `backend/app/engine/llm/transport_relay.py` and `backend/app/providers/local_relay.py`:
  - [x] Add `long_form: bool = False` to `complete_text_relay` and `stream_chat_relay`, passing `max_tokens` and `long_form` to `resolve_wire_samplers(..., target_format="canonical")`.
  - [x] Forward `long_form` (when True) and `sampler_preset` (when `active_profile.samplers` is non-null, passing `active_profile.samplers.preset`) into `LocalRelayHub.complete` / `LocalRelayHub.stream` (`backend/app/providers/local_relay.py`) and onto `RelayLlmOptions` (`options_payload`).
- [x] Update `backend/app/engine/llm_client.py`:
  - [x] Add optional `long_form: bool = False` to `LLMClient.complete_text` and `LLMClient.stream_chat`, forwarding to relay and OpenAI transports.
- [x] Update `backend/app/engine/chapter_novelizer.py`:
  - [x] Update `_build_chapter_stream_kwargs` to inspect `client.stream_chat` signature and pass `long_form=True` alongside `apply_samplers=True` when accepted.

## Phase 3 — Frontend Browser-Relay & Capability-Cache Parity
- [x] Update `frontend/src/local/types.ts`:
  - [x] Add optional `long_form?: boolean` and `sampler_preset?: SamplerPresetId | null` to `RelayLlmOptions` (using type-only import from `../types`).
- [x] Update `frontend/src/utils/samplerPresets.ts` (single frontend source for `UNWINDOWED_LONG_FORM_MAX_TOKENS = 1024`) and `frontend/src/local/samplerFilter.ts`:
  - [x] Import `UNWINDOWED_LONG_FORM_MAX_TOKENS` from `../utils/samplerPresets` into `frontend/src/local/samplerFilter.ts`.
  - [x] Update `filterOpenAiSamplers(raw, driver, model, opts?)` and `filterWebGpuSamplers(raw, opts?)` to accept optional `opts?: { maxTokens?: number | null; longForm?: boolean; supportedParameters?: readonly string[] | null; samplerPreset?: SamplerPresetId | null }`:
    - [x] In `filterOpenAiSamplers`, when `supportedParameters` is non-empty, intersect keys against `supportedParameters` (handling `repeat_penalty` / `repetition_penalty` alias) and re-run dependent-parameter gating (`dry_*`, `xtc_*`, `repeat_last_n`) before evaluating unwindowed `repeat_last_n` presence.
    - [x] Strip unwindowed `frequency_penalty` and `repetition_penalty` whenever `samplerPreset` is a named preset (`"balanced" | "anti_cliche" | "grounded"`) on an unwindowed driver/model, OR whenever `isLongForm` (`Boolean(longForm) || (maxTokens != null && maxTokens > UNWINDOWED_LONG_FORM_MAX_TOKENS)`) and `"repeat_last_n"` is absent from the resolved wire dict; preserve short-turn `custom` or omitted-`samplerPreset` raw behavior when `<= 1024` and `!longForm`.
  - [x] Update `stripNextSamplerTier(activePayload, opts?: { maxTokens?: number | null; longForm?: boolean })` (or add `stripUnwindowedPenaltiesFromPayload`) so stripping Tier 1 (`repeat_last_n`) on long-form calls also drops `frequency_penalty` and `repetition_penalty`.
- [x] Update `frontend/src/local/remoteCapabilityCache.ts`:
  - [x] Add `longForm?: boolean` to `applyToPayload`, `applyCachedRemoteCapabilities`, `recordDowngrade`, and `recordRemoteCapabilityDowngrade`.
  - [x] In `applyToPayload`, after applying `hint.strippedSamplerTiers`, drop `frequency_penalty` and `repetition_penalty` when long-form (`longForm` or `out.max_tokens > UNWINDOWED_LONG_FORM_MAX_TOKENS`) and `"repeat_last_n"` is absent.
  - [x] In `recordDowngrade`, compute `cascadeDroppedUnwindowed` (`isLongForm` and `repeat_last_n` dropped between `initialPayload` and `finalPayload`) and exclude `UNWINDOWED_UNSAFE_PENALTY_KEYS` from Tier-2/3 diff checks so Tier-1 cascade keeps `strippedSamplerTiers == 1`.
- [x] Update `frontend/src/local/remoteProviderDriver.ts` (keep `<= 1463` LOC) and `frontend/src/local/webgpuDriver.ts`:
  - [x] Forward `maxTokens: req.options.max_tokens`, `longForm: req.options.long_form`, `supportedParameters: req.options.supported_parameters`, and `samplerPreset: req.options.sampler_preset` into `filterOpenAiSamplers` / `filterWebGpuSamplers`, `applyCachedRemoteCapabilities`, `recordRemoteCapabilityDowngrade`, and `OpenAiCompatAdapter.nextBadRequestPayload` / `ReasoningObjectOpenAiAdapter.nextBadRequestPayload` (and line 1300 call site).

## Phase 4 — Frontend UI Transparency & In-App Codex
- [x] Update `frontend/src/utils/samplerPresets.ts`:
  - [x] Export `UNWINDOWED_LONG_FORM_MAX_TOKENS = 1024` and `getUnwindowedBypassedSamplers(cfg, { providerType, protocol, supportedParameters, maxTokens, roleHint })` returning `{ specs: SamplerFieldSpec[]; reason: "unwindowed_preset" | "unwindowed_long_form" | null; providerLabel: string }`, leaving `getSamplerCapabilities()` unchanged so `ProseDiagnostics` CTA logic stays intact.
- [x] Update `frontend/src/components/models/NullableSamplerSlider.tsx` and `frontend/src/styles/09d-prose-samplers.css`:
  - [x] Add optional `bypassedReason?: string | null` prop to `NullableSamplerSliderProps`.
  - [x] Render a `.prose-sampler-bypassed-pill` (`"Bypassed"` with `title={bypassedReason}`) when `bypassedReason` is set (and `!unsupportedReason`), while keeping `effectiveDisabled = disabled || Boolean(unsupportedReason)` so `Custom` sliders remain editable and clearable (`X` button preserved).
- [x] Update `frontend/src/components/models/ProseSamplerControl.tsx`:
  - [x] Add optional `maxTokens?: number | null` and `roleHint?: "actor" | "chapter"` props.
  - [x] Compute `bypassed` via `getUnwindowedBypassedSamplers(...)`, pass `bypassedReason` to matching sliders, preserve `"Skipped on <Provider>:"` and `"Claude omits Top-P when Temperature is set"` substrings, omit redundant `"(supported penalties still apply)"` suffix on the unsupported banner when `bypassed.specs.length > 0`, and render the inline `"Auto-bypassed ..."` notice stating `Min-P`, `Top-P`, and `Presence Pen` still apply.
- [x] Update the 3 `ProseSamplerControl` mount sites to pass `maxTokens` and `roleHint`:
  - [x] `frontend/src/components/models/ModelDeck.tsx` (`maxTokens={actorTokens}`, `roleHint="actor"`)
  - [x] `frontend/src/components/auth/RoutingRuleEditorModal.tsx` (`maxTokens={draft.actor_profile.max_tokens}`, `roleHint="actor"`)
  - [x] `frontend/src/components/auth/ChapterModelOverrideControl.tsx` (`maxTokens={maxTokens}`, `roleHint="chapter"`, preserving existing inherit hint)
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and regenerate `backend/app/reference/game_mechanics_catalog.json`:
  - [x] Update `directing-prose-samplers` topic (importing `UNWINDOWED_LONG_FORM_MAX_TOKENS`) to document why unwindowed cumulative penalties (`frequency_penalty`, `repeat_penalty`) are automatically bypassed on cloud gateways for presets and for `> 1024`-token / chapter outputs while `min_p`, `top_p`, and `presence_penalty` remain active.
  - [x] Immediately run `npm --prefix frontend run mechanics:export` to regenerate `backend/app/reference/game_mechanics_catalog.json` so `mechanics:check` stays green.

## Phase 5 — Automated Tests
- [x] Update and expand `backend/tests/test_prose_samplers.py`:
  - [x] Update existing OpenRouter named-preset assertions (lines 138–157) to verify cloud-safe presets (`min_p`, `presence_penalty`, `top_p` without `frequency_penalty`/`repetition_penalty`), and verify short-turn `custom` pass-through on OpenRouter.
  - [x] Add full decision-matrix tests covering: OpenRouter/NanoGPT/WebGPU presets (short & long-form), `custom` short (`<= 1024`) vs `custom` long (`> 1024`, `long_form=True`, and `chapter_max_tokens=512` with `long_form=True`), native Ollama and `browser_ollama` canonical relay long-form chapters (full windowed preset + custom preserved), generic `openai_compat` with/without `repeat_last_n` (including `custom` `frequency_penalty`-only long-form stripping), Tier-1 400 cascade in both sync & stream error handlers + `TransportCapabilityCache` non-inflation (`stripped_sampler_tiers == 1` while `min_p`/`presence_penalty` remain active), and `stream_chapter_novelization` forwarding `long_form=True` on OpenRouter vs Ollama.
- [x] Update and expand `frontend/src/local/__tests__/samplerFilter.test.ts` and `frontend/src/components/models/__tests__/proseSamplers.test.tsx`:
  - [x] Test `filterOpenAiSamplers`, `filterWebGpuSamplers`, `stripNextSamplerTier`, `remoteCapabilityCache`, and `remoteProviderDriver` / `webgpuDriver` integration across preset/custom/short/long-form/`supportedParameters` intersection/Tier-1 cascade (`longForm: true` with `max_tokens: 512`) cases.
  - [x] Test `getUnwindowedBypassedSamplers` and `ProseSamplerControl` SSR notices across `ModelDeck` (`actor` short vs `> 1024`), `ChapterModelOverrideControl` (`chapter`), `"Bypassed"` pill rendering without disabling `Custom` inputs/clear button, and preservation of existing `"Skipped on Ollama:"`, `"Claude omits Top-P when Temperature is set"`, and `"inherit your Primary Actor preset (Anti-Cliché)"` assertions.

## Phase 6 — Verification Matrix & Planned Wiki Updates
- [x] Backend verification (inside `.worktrees/unwindowed-sampler-guard`):
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
- [x] Frontend verification (inside `.worktrees/unwindowed-sampler-guard`):
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] Budgets & architecture docs (inside `.worktrees/unwindowed-sampler-guard`):
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] **Planned `../cybercantina-wiki` updates (defer edits until merge step):**
  - `../cybercantina-wiki/Providers-Models-and-Embeddings.md`: document window-aware Anti-Repetition Preset behavior on OpenRouter / NanoGPT / WebGPU / unwindowed OpenAI-compat gateways (`Min-P` + `Presence Penalty` active; unwindowed `Frequency Penalty` & `Repeat Penalty` bypassed on named presets and on `> 1024`-token / Chapter outputs) vs. full windowed presets on local Ollama / `repeat_last_n`-capable backends.
  - `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: update the Prose Samplers / Chapter Novelization guidance to explain the unwindowed long-form penalty guard and `Custom` short-turn vs. long-form behavior.
