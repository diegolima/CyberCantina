---
feature: prompt-cache-claude
target_version: 0.70.0
document_type: review
status: completed
last_updated: 2026-12-02
---

# Pre-Implementation Review — Claude Prompt Caching & Structured Output Resilience

**Worktree:** `.worktrees/prompt-cache-claude` (`feat/prompt-cache-claude`)  

---

## Traps, Edge Cases & Planned Mitigations

### 1. Ephemeral Zone 4 Tail & Empty Content Blocks (`assembler.py` + `phase4_prose.py`)
- **Trap A (Zero-Hit Automatic Caching):** `assemble_four_zone_messages` appends `zone4_msg` (`messages[-1]`) containing ephemeral RAG recall, CARE mood cues, time/location snapshots, and the current user prompt. On the next turn, that entire Zone 4 wrapper disappears and only `(filtered_user_msg, prose_text)` enters Zone 3. Placing a top-level `cache_control` or tagging `messages[-1]` yields ~0% cache read hits and pays a 1.25×/2.0× write surcharge every turn.
- **Trap B (Empty Text Blocks):** Anthropic rejects `cache_control` on empty strings (`"text": ""`) with HTTP 400 (`cache_control cannot be set on empty text blocks`). Edge cases such as an empty `zone3` entry or empty `system` string must never receive `cache_control`.
- **Trap C (Caller Mutation & Signature Churn):** `assemble_four_zone_messages` returns `list[dict[str, str]]` across dozens of existing tests and `turn_streaming.py`. Mutating `content` into `list[dict]` inside `assemble_four_zone_messages` would break `estimate_messages_tokens`, telemetry message estimation, Ollama fallback, and existing unit tests.
- **Mitigation:**
  - Keep `assemble_four_zone_messages` returning `list[dict[str, str]]` unchanged.
  - Add pure helper `compute_four_zone_cache_breakpoints(messages)` in `backend/app/engine/llm_client.py` (keeping `app.engine.phase4_prose` -> `app.engine.context` decoupled in `backend/tach.toml`) that computes the stable indices (`0` for Zone 1, `1` if `messages[1]["role"] == "system"` for Zone 2, and `len(messages) - 2` if it is a Zone 3 `user`/`assistant` turn before `zone4_msg`).
  - Pass `cache_breakpoints` through `phase4_prose.py` → `llm_client.stream_chat(..., cache_breakpoints=...)` → `adapter.build_chat_payload` (and `local_relay_hub.stream` → `remoteProviderDriver.ts`), cloning message dicts only when injecting `cache_control` and skipping any message whose string content is empty/whitespace.

### 2. Multi-Factor HTTP 400 Retry Loop Interactions (`openai_compat.py`, `llm_client.py`, `remoteProviderDriver.ts`)
- **Trap A (Retry Starvation in `stream_chat`):** `llm_client.stream_chat` (`backend/app/engine/llm_client.py:1769`) runs `for attempt in range(4):` shared across `stream_options` removal, `next_bad_request_payload` (`reasoning` → `exclude: True` → drop), and `resolve_model_fallback`. Notice `bad_request_attempt` is a counter starting at `0`, and `OpenRouterProvider` (`_ReasoningObjectOpenAICompatProvider.next_bad_request_payload`) only checks `if "reasoning" not in payload or "reasoning" not in error_text_lower: return None`.
- **Trap B (Compound 400 Errors & Non-Sequential Attempt Numbers):** On a custom `openai_compat` gateway (e.g., an older vLLM/LiteLLM proxy), a request might simultaneously include `reasoning` (if subclassed), `cache_control` array blocks, or `response_format: {"type": "json_object"}`. If `next_bad_request_payload` only checks `attempt == 0` / `attempt == 1` by absolute index, stripping `stream_options` or `response_format` first could skip `cache_control` unwrapping, or stripping `cache_control` might leave `content: [{"type": "text", "text": "..."}]` instead of restoring plain string `content`.
- **Trap C (Browser Driver Parity):** `ReasoningObjectOpenAiAdapter.retryBadRequest` in `frontend/src/local/remoteProviderDriver.ts:404-421` only handles `reasoning`, and `OpenAiCompatAdapter.retryBadRequest` (`line 372`) is a no-op! If a browser-stored `openai_compat` or `openrouter` provider gets a 400 on `response_format` or `cache_control`, it fails immediately without retrying.
- **Mitigation:**
  - Implement deterministic state-based stripping in `OpenAICompatProvider.next_bad_request_payload` (checked in priority order, regardless of `attempt` counter):
    1. If `response_format` is in payload and error text mentions `"response_format"` or `"json_object"` or `"json_schema"`, strip `response_format` and retry.
    2. If any message in `payload["messages"]` contains `cache_control` content blocks and error text mentions `"cache_control"`, `"ttl"`, `"ephemeral"`, or `"content"` type/array mismatch (or as fallback when `cache_control` is present and no other hook matched), unwrap `[{"type": "text", "text": s, ...}]` back into plain string `s` and retry.
    3. Subclass `_ReasoningObjectOpenAICompatProvider` keeps its `reasoning: {"effort": "none"}` → `{"exclude": True}` → pop `reasoning` state machine (keyed on current `payload["reasoning"]` state rather than brittle `attempt == 0/1`), calling `super().next_bad_request_payload(...)` first or alongside so `cache_control` and `response_format` retries also work on OpenRouter.
  - Mirror the exact same base-class `retryBadRequest` logic in `frontend/src/local/remoteProviderDriver.ts` (`OpenAiCompatAdapter` + `ReasoningObjectOpenAiAdapter`) and allow `stream_chat` in `llm_client.py` enough loop iterations (e.g., `range(5)`) so `stream_options` + `cache_control` + fallback never starve.

### 3. `settings_json` Legacy Compatibility, Defaults & Update Preservation (`provider_store.py`)
- **Trap A (Existing Rows Missing Key):** Existing rows in `providers` only have `{"base_url": "..."}` in `settings_json`. Defaulting missing keys cleanly to `"off"` on both `openrouter` and `openai_compat` ensures existing installations see zero unexpected cache-write surcharges upon upgrade.
- **Trap B (Silent Overwrite on Unrelated Edits):** `ProviderStore.update` (`backend/app/db/provider_store.py:274`) currently rewrites `settings_json` from scratch as `json.dumps({"base_url": ...})`. Any edit to provider name, color, or `is_enabled` that omits `prompt_cache_ttl` would silently wipe an explicitly configured `"5m"` or `"1h"` setting back to `"off"` unless preserved!
- **Trap C (`ProviderUpdatePayload` Semantics):** Sending `prompt_cache_ttl=None` (omitted) in a partial `PUT /api/providers/{id}` must mean "keep existing value", never "reset to default".
- **Mitigation:**
  - Add pure helper `resolve_prompt_cache_ttl(provider_type: str, raw: Any) -> PromptCacheTtl` in `backend/app/schemas/provider.py` (defaulting to `"off"` for all types when missing/invalid, and clamping non-supported types to `"off"`).
  - In `ProviderStore._row_to_record`, resolve `prompt_cache_ttl = resolve_prompt_cache_ttl(row["type"], settings.get("prompt_cache_ttl"))`.
  - In `ProviderStore.create`, write `"prompt_cache_ttl": resolve_prompt_cache_ttl(type, prompt_cache_ttl)` into `settings_json` (default `"off"`).
  - In `ProviderStore.update`, read `current.prompt_cache_ttl` when `prompt_cache_ttl is None`, and persist both `base_url` and `prompt_cache_ttl` inside `settings_json`.
  - Propagate `prompt_cache_ttl` onto `ResolvedEndpoint` (`endpoint.py` — leaf module, zero app imports) → `resolver.py` → `CallTarget` (`llm_client.py`), and pass it into `local_relay_hub.stream` / `RelayLlmOptions` for browser-vault parity.

### 4. Cache Telemetry Inclusion Variance & Sanitization (`llm_client.py`, `telemetry.py`, `proseTelemetryHelpers.ts`)
- **Trap A (`prompt_tokens` Inclusion Differences):** OpenRouter, OpenAI, and Gemini report `prompt_tokens` *inclusive* of `prompt_tokens_details.cached_tokens`. Native/proxied Anthropic payloads sometimes report `input_tokens` *excluding* `cache_read_input_tokens` and `cache_creation_input_tokens`. If UI blindly divides `cache_read_tokens / prompt_tokens`, hit rate could exceed 100%.
- **Trap B (Bool/Negative Leakage in Usage Dicts):** Python's `isinstance(True, int)` is `True`; upstream providers occasionally return `null`, floats, or unexpected types in `usage`.
- **Trap C (Retry Double-Counting vs Final Call Display):** Phase 4 normally records 1 call, or 2 if a ContentFilter fallback route ran. Turn totals should sum across calls, while `TurnProseModelPill` displays the final successful Phase 4 call (`calls[-1]`).
- **Mitigation:**
  - Reuse `_coerce_nonneg_int` in `llm_client.py` (which explicitly rejects `bool` and negatives) when parsing `cache_read_tokens` and `cache_creation_tokens` from both `usage.prompt_tokens_details` and top-level `usage`.
  - Mirror identical safe integer parsing in `remoteProviderDriver.ts` (`extractCacheUsage`) and `local_relay.py` (`_coerce_opt_int`).
  - Keep `cache_read_tokens` and `cache_creation_tokens` optional (`int | None = None`) on `LlmCallTelemetry` so historical persisted turns deserialize cleanly with zero migration.
  - In frontend `computeCacheHitPct(promptTokens, cacheReadTokens)`, divide `cacheReadTokens / Math.max(promptTokens, cacheReadTokens)` and clamp to `[0, 100]`.

### 5. Tach Layer Boundaries & Facade Seams
- **Constraint Check:**
  - `backend/app/schemas/provider.py` and `backend/app/schemas/telemetry.py` are leaf schema modules; keep all helper functions (`resolve_prompt_cache_ttl`, `PromptCacheTtl`) pure stdlib/Pydantic with no upward imports.
  - `backend/app/providers/endpoint.py` is a leaf value-object module (no app imports); `prompt_cache_ttl: str = "off"` keeps it completely self-contained.
  - `backend/app/providers/openai_compat.py` may import pure helpers from `app.schemas.provider` (it already imports `ProbeErrorCode, ProviderModelInfo` from `app.schemas.provider`).
  - `backend/app/engine/phase4_prose.py` already imports from `app.engine.context`; importing `compute_four_zone_cache_breakpoints` from `app.engine.context.assembler` (or re-exporting via `app.engine.context`) satisfies `tach.toml`.
  - Keep `frontend/.dependency-cruiser.cjs` clean (pure helpers in `proseTelemetryHelpers.ts`, types in `types/providers.ts` & `types/telemetry.ts`).

### 6. UI Clarity, Wizard Reuse Safety & CSS Hygiene
- **ProviderEditor (`ProviderEditor.tsx`):** Show the `Prompt Cache (Claude)` selector (`Off` / `5m` / `1h`, default `Off` on new providers) **only** when `providerType === "openrouter" || providerType === "openai_compat"`. Include an `InfoTooltip` explaining:
  - `Off` (default) avoids cache-write surcharges when you take >5 minutes between RP turns.
  - `5m` charges 1.25× on cache writes, refreshes for free on hits, and cuts repeat reads by ~90% (`0.1×`) for steady turn pacing.
  - `1h` charges 2.0× on cache writes and prevents expiry if you pause >5 minutes between RP turns.
  - Custom OpenAI-compatible proxy model aliases must contain `"claude"` (case-insensitive) to trigger explicit `cache_control` breakpoints.
- **Guided Model Setup Wizard Reuse Safety (`ModelConfigWizardModal.tsx`, `WizardModelsStep.tsx`, `WizardReviewStep.tsx`):**
  - *Trap:* If the wizard hardcodes `promptCacheTtl = "off"` on mount and unconditionally sends `prompt_cache_ttl` on Apply, re-running the wizard while reusing an existing `openrouter` or `openai_compat` provider that already has `"5m"` or `"1h"` configured would silently reset it to `"off"`. Furthermore, `ensureProvider` has *two* update branches (`useBrowserVault` vs server-stored).
  - *Mitigation:*
    - Initialize wizard `promptCacheTtl` from `existing.prompt_cache_ttl ?? "off"` whenever an existing `openrouter`/`openai_compat` provider is reused, and default to `"off"` when creating a new one.
    - Render the inline `Prompt Cache (Claude)` choice (`Off` / `5m` / `1h`) inside `WizardModelsStep` directly under the Storyteller (Actor) picker whenever `(actorSource.providerType === "openrouter" || actorSource.providerType === "openai_compat") && isClaudeModelId(actorModel)`.
    - Persist `prompt_cache_ttl` in `store.create` (`settings.prompt_cache_ttl`) and detect `promptCacheTtlChanged` in **both** `useBrowserVault` and server-stored `store.update` branches inside `ensureProvider`.
    - Display non-`"off"` cache TTL on `WizardReviewStep` so Review accurately previews what Apply saves.
  - *Conscious UX Boundary:* Keep interactive `prompt_cache_ttl` editing in `ProviderEditor` and `WizardModelsStep` only—do not duplicate provider-mutating controls inside `AdminModelsTab` or `ProfilePreferencesTab` (where Role Profiles live), preventing confusion over whether a setting applies per-role vs per-provider.
- **TurnProseModelPill (`TurnProseModelPill.tsx`):** Render the `"Prompt cache"` row inside the popover **only** when `(call.cache_read_tokens ?? 0) > 0 || (call.cache_creation_tokens ?? 0) > 0` so local Ollama/WebGPU/uncached turns remain completely unchanged.
- **ContextHealthModal (`ContextHealthModal.tsx`):** Add a compact `Cache` column in the per-call diagnostics table (showing e.g. `7.4k read · 1.2k write` or `—`) and a turn/phase cache summary badge only when any call reports cache activity, keeping mobile/tablet breakpoints clean without `!important`.
