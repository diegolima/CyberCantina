---
feature: reasoning-effort-controls
target_version: 0.119.0
document_type: review
status: completed
last_updated: 2026-12-10
---

# Architectural & Engineering Review
## Per-Role Reasoning Effort Controls (`0.119.0`)

This document captures the structural traps, code-size budget limits, edge cases, and verification guardrails identified during codebase inspection prior to implementing `reasoning-effort-controls`.

---

## 1. Routing Rule Clerk Derivation Leakage (`model_router.py:_derive_clerk_from_actor`)
- **Trap:** In `backend/app/engine/model_router.py`, `_derive_clerk_from_actor(actor_profile, default_clerk)` uses `actor_profile.model_copy(update={...})`. Without explicitly setting `"reasoning_effort": default_clerk.reasoning_effort` inside `update`, a routing rule with `scope="actor_and_clerk"` and `clerk_profile=None` would inherit Actor's `reasoning_effort` onto Phase 1/3/5 Clerk calls—reproducing the exact same leakage pattern seen with `samplers` in `0.98.0`.
- **Mitigation:** Explicitly include `"reasoning_effort": default_clerk.reasoning_effort` in `_derive_clerk_from_actor` and verify with a dedicated unit test in `tests/test_model_routing.py`.

## 2. Capability Cache Cross-Effort Poisoning (`capability_cache.py` & `remoteCapabilityCache.ts`)
- **Trap:** `TransportCapabilityCache` (`backend/app/providers/capability_cache.py`) and `remoteCapabilityCache.ts` key entries by `(provider_scope, root_url, model)`—shared across Clerk and Actor calls on the same model. If Clerk requests `"off"` (`{"effort": "none"}`) and steps down on HTTP 400 to `"low"` (`{"effort": "low", "exclude": True}`), caching that as a universal reasoning override would silently downgrade an explicit Actor `"high"` request to `"low"`.
- **Mitigation:**
  - Apply cached `reasoning_mode` step-downs **only** when the outgoing request's effective reasoning effort is `"off"`.
  - Track `reasoning_param_unsupported: bool = False` separately for endpoints that reject `"reasoning"` / `"reasoning_effort"` entirely and only succeed after omitting it.
  - Only record `reasoning_mode` upgrades when `effective_effort == "off"`; an explicit-effort retry stripping `"exclude"` (`{"effort": tier, "exclude": True}` → `{"effort": tier}`) must not record a `"low"`/`"exclude"` suppression floor.

## 3. OpenRouter / NanoGPT 400 Step-Down Distinction (`openai_compat.py` & `reasoningFallback.ts`)
- **Trap:** `_ReasoningObjectOpenAICompatProvider.next_bad_request_payload` (`backend/app/providers/openai_compat.py:434-461`) and `nextReasoningFallbackPayload` (`frontend/src/local/reasoningFallback.ts:22-51`) currently check `("reasoning", "effort", "thinking")` (missing `"exclude"`) and unconditionally step `"minimal"` → `"low"` → `{"exclude": True}` → omit. If a user explicitly requests `"minimal"` or `"medium"` and the upstream rejects `"exclude": True`, running the `"off"` suppression ladder would downgrade `"minimal"` into `{"effort": "low", "exclude": True}` or `{"exclude": True}` (re-enabling default thinking!).
- **Mitigation:**
  - Include `"exclude"` in the reasoning error markers (`("reasoning", "effort", "thinking", "exclude")`).
  - Pass `is_suppress_mode: bool = True` (default `True` so existing unit tests stay untouched):
    - When `is_suppress_mode=True` (`"off"`): run the existing suppression ladder (`none` → `minimal`+`exclude` → `low`+`exclude` → `exclude` → omit).
    - When `is_suppress_mode=False` (explicit `"minimal"|"low"|"medium"|"high"`): if `"exclude"` is present in `payload["reasoning"]`, first retry with `"exclude"` removed (`{"effort": tier}`); on a subsequent reasoning 400, omit `"reasoning"` altogether.

## 4. Ollama `message.thinking`, Tool-Call CoT Isolation & Dual `"think"` Wire Shapes
- **Trap:** Ollama `/api/chat` emits reasoning text in `message.thinking`, and OpenAI-compat providers can return `reasoning_content` / `reasoning`.
  1. `complete_with_tools_openai` (`transport_openai.py:432-436`) currently falls back to `choice_msg.get("reasoning_content") or choice_msg.get("reasoning")` as `content`, whereas `transport_ollama.py:337-338` keeps `thinking` separate.
  2. Non-streaming `try_complete_text_ollama` (`transport_ollama.py:134-156`) and `complete_text_relay` (`transport_relay.py:104-105`) intentionally salvage JSON (`"{" in thinking_text`) when `content` is empty on structured JSON calls (`json_schema` / `json_mode`). Breaking that salvage would regress structured extraction on quirky local models, while letting plain prose/tool calls fall back to `thinking` would leak CoT.
  3. Ollama models disagree on `"think"` values: GPT-OSS accepts `"low" | "medium" | "high"`, whereas Qwen3 / DeepSeek-R1 expect boolean `true | false`, and older non-thinking models return HTTP 400 if `"think"` is present.
- **Mitigation:**
  - Streaming (`stream_chat_ollama`, `stream_chat_openai`, `stream_chat_relay`, `ollamaDriver.ts`, `remoteProviderDriver.ts`) NEVER emits `message.thinking` / `reasoning_content` / `reasoning`.
  - Tool calls (`complete_with_tools_openai`) keep `reasoning_content` / `reasoning` strictly in `LlmToolCompletionResult.thinking`, never in `content`.
  - Restrict non-streaming `thinking` JSON salvage strictly to `json_mode or json_schema is not None`; plain completions never fall back to `thinking`.
  - Accumulate `message.thinking` character counts across non-streaming and streaming Ollama calls to estimate `reasoning_tokens` (`max(1, chars // 4)`).
  - Implement 2-stage 400 fallback for string Ollama efforts (`"think": "low"|"medium"|"high"` → `"think": True` → omit `"think"`) in both `transport_ollama.py` and `ollamaDriver.ts`.

## 5. `EffectiveModels` Default-Value & `LLMClient` Narrow-Signature Compatibility
- **Trap:**
  1. At least 12 backend test files instantiate `EffectiveModels(...)` directly without passing new fields; adding a required `gm_reasoning_effort` field without a default would break those tests with `TypeError`.
  2. Multiple tests monkeypatch `llm_client.complete_structured` with narrow signatures like `async def fake_complete_structured(messages, schema_cls, *, profile=None, max_tokens=4096, required_properties=None)`. Passing `disable_reasoning=True` unconditionally from `phase1_pre/analysis.py` would fail with `TypeError`.
  3. Calling async `build_call_target` twice or doing I/O just to compute the adaptive `2048`/`4096` floor inside `complete_structured()` would break mocked `complete_text` unit tests.
- **Mitigation:**
  - Define `gm_reasoning_effort: ReasoningEffort = "auto"` with a default in `EffectiveModels` (`backend/app/dependencies.py`).
  - Route GM Talk & Workspace Neuromancer through the single choke point `resolve_gm_profile(eff)` (`dependencies.py`), adding `"reasoning_effort": eff.gm_reasoning_effort` there.
  - Keep `disable_reasoning: bool` on `LLMClient` public methods; in `phase1_pre/analysis.py:_invoke_phase1_llm_or_heuristic`, check `inspect.signature(active_llm.complete_structured)` before passing `disable_reasoning=True`.
  - Use a zero-I/O `_is_ollama_profile_hint(active_profile)` inside `LLMClient.complete_structured()` to compute the `2048` vs `4096` floor without extra async resolution.

## 6. Layering (`tach.toml`, `dependency-cruiser`) & Zero-Headroom Code-Size Budgets
- **Trap:** `backend/tach.toml` enforces strict acyclic layer dependencies (`app.config` depends on `app.providers`). Moreover, `scripts/code_budget_baseline.json` pins several target files at **zero headroom**:
  - `backend/app/dependencies.py`: **848 / 848 LOC** (0 headroom)
  - `backend/app/engine/llm/transport_openai.py`: **764 / 800 LOC** (36 LOC headroom)
  - `frontend/src/local/remoteProviderDriver.ts`: **1463 / 1463 LOC** (0 headroom)
  - `frontend/src/components/chat/ContextHealthModal.tsx`: **969 / 969 LOC** (0 headroom)
  - `frontend/src/components/auth/ProfilePreferencesTab.tsx`: **953 / 953 LOC** (0 headroom)
- **Mitigation:**
  - Place `ReasoningEffort`, `ExplicitReasoningEffort`, and pure resolution/clamping helpers in a zero-upward-import leaf module `backend/app/providers/reasoning.py` (mirroring `backend/app/providers/samplers.py`).
  - Keep `backend/app/dependencies.py <= 848` LOC (keep edits minimal or move a small profile-resolution helper out to `providers/settings_service.py` if needed).
  - Keep `transport_openai.py <= 800` LOC by putting payload/cache/token logic in `reasoning.py`, `openai_compat.py`, and `telemetry_and_cache.py`.
  - Keep `remoteProviderDriver.ts <= 1463` LOC by putting OpenRouter/NanoGPT explicit-effort payload builder, nearest-effort clamping, generic `reasoning_effort` fallback, and `extractReasoningTokens(usage)` into `frontend/src/local/reasoningFallback.ts` (currently 51 LOC).
  - Keep `ContextHealthModal.tsx <= 969` LOC by putting `formatOutputTokensWithReasoning(...)`, `computePhaseReasoningTotals(...)`, and `computeTurnReasoningTotals(...)` into `frontend/src/components/chat/proseTelemetryHelpers.ts` (283 LOC) and replacing inline token-count expressions in-place.
  - Keep `ProfilePreferencesTab.tsx <= 953` LOC by placing the new GM reasoning control inside `ProfileBehaviorCards.tsx` (712 / 800 LOC) and keeping `ProfilePreferencesTab.tsx` draft wiring net-neutral (using `profilePreferences.ts` helpers).

## 7. Generic `openai_compat` Backward Compatibility
- **Trap:** Generic `openai_compat` backends (llama.cpp `llama-server`, vLLM, LM Studio, KoboldCpp) often reject unknown fields like `"reasoning_effort": "none"` with HTTP 400. Also, `OpenAICompatProvider.next_bad_request_payload` and `OpenAiCompatAdapter.nextBadRequestPayload` currently only strip `"reasoning_effort"` on `AIHordeProvider` / `AiHordeAdapter`, not in the generic base class.
- **Mitigation:**
  - On generic `OpenAICompatProvider` (non-OpenRouter, non-NanoGPT, non-AIHorde), send `"reasoning_effort": "none"` when `effective_effort == "off"` **only** if `"reasoning_effort"` is present in `target.supported_parameters` (forwarded through `local_relay.py` as well); otherwise omit it.
  - When a user explicitly requests `"minimal" | "low" | "medium" | "high"`, send `"reasoning_effort": effective_effort` and strip `"reasoning_effort"` on HTTP 400/422 in base `OpenAICompatProvider.next_bad_request_payload` and base `OpenAiCompatAdapter.nextBadRequestPayload`.

## 8. Browser-Local Relay Wire Compatibility (`local_relay.py` + `LocalRelayContext.tsx` + `types.ts`)
- **Trap:** A cached browser tab or existing test may send `disable_reasoning: true/false` without `reasoning_effort`, while updated callers send `reasoning_effort`. Additionally, `LocalRelayContext.tsx` (`llm.done` / `llm.stream` end frames) and `local_relay.py` (`handle_message`, `RelayCompletionResult`, `RelayStreamUsage`) explicitly whitelist usage keys—omitting `reasoning_tokens` there would silently drop browser-local thinking token counts.
- **Mitigation:**
  - Resolve effective reasoning in `remoteProviderDriver.ts` / `ollamaDriver.ts` via `"reasoning_effort" in req.options ? req.options.reasoning_effort ?? null : (req.options.disable_reasoning ? "off" : null)`.
  - Update `local_relay.py`, `transport_relay.py`, `LocalRelayContext.tsx`, and `frontend/src/local/types.ts` together for both `reasoning_effort` / `supported_parameters` (request options) and `reasoning_tokens` (completion/stream usage).

## 9. Backward-Compatible Telemetry, DB Migration & `seeder.py`
- **Trap:** Persisted `turn_nodes.telemetry_json` rows from older turns lack `reasoning_tokens` / `total_reasoning_tokens`, and existing SQLite databases lack `user_model_settings.gm_reasoning_effort`.
- **Mitigation:**
  - Default `reasoning_tokens: int | None = None` on `LlmCallTelemetry` and `total_reasoning_tokens: int = 0` on `PhaseTelemetrySummary` and `TurnTelemetry`.
  - Add `gm_reasoning_effort TEXT NULL` to both `backend/app/db/schema.sql` and `backend/app/db/migrations/legacy_columns.py`, and coerce unknown/legacy strings via `normalize_reasoning_effort()` on read.

## 10. Mirrored Clerk & GM Capability Lookup UX
- **Trap:** In `ModelDeck.tsx`, when `clerkMirrorsActor` is checked, `clerkSelection` holds the hidden/stale Clerk provider+model while runtime executes on `actorSelection`. Similarly, in `ProfileBehaviorCards.tsx`, GM Talk executes on either Clerk or Actor depending on `gmModelRole` and `clerkMirrorsActor`. Looking up `reasoning_supported_efforts` from `clerkSelection` directly would disable/enable the wrong effort tiers in the UI.
- **Mitigation:**
  - In `ModelDeck.tsx`, resolve `clerkSupportedEfforts` from `clerkMirrorsActor ? actorSelection : clerkSelection`, and keep Clerk's `ReasoningEffortControl` inside the Advanced Parameters drawer (enabled alongside Temperature and Max Tokens even when `clerkMirrorsActor` is true).
  - In `ProfileBehaviorCards.tsx`, resolve `gmSupportedEfforts` from `(gmModelRole === "clerk" && !clerkMirrorsActor) ? clerkSelection : actorSelection`.
