---
feature: llm-transport-capability-cache-and-guards
target_version: 0.117.0
document_type: frd
status: completed
last_updated: 2026-12-10
---

# Feature Requirements Document (FRD)
## LLM Transport Capability Cache, Fail-Fast Non-Sampler 400s & Ollama Truncation Guard (`W7`)

**Status:** Completed (`0.117.0`)  
**Scope (Zero DB / API Schema Changes):**
- **Backend:**
  - `backend/app/providers/capability_cache.py` *(new leaf module)*
  - `backend/app/providers/openai_compat.py`
  - `backend/app/providers/probe.py`
  - `backend/app/routers/providers.py`
  - `backend/app/engine/llm/transport_openai.py`
  - `backend/app/engine/llm/transport_ollama.py`
  - `backend/tests/conftest.py`
- **Frontend:**
  - `frontend/src/local/promptCacheControl.ts` *(extracted leaf helper to preserve `remoteProviderDriver.ts <= 1,508` LOC budget)*
  - `frontend/src/local/samplerFilter.ts` *(export `SAMPLER_FALLBACK_TIERS`)*
  - `frontend/src/local/remoteCapabilityCache.ts` *(new leaf module)*
  - `frontend/src/local/remoteProviderDriver.ts`

---

## 1. Problem Statement

Audit item `W7` (`v0.115.0` / `da79e51`) identified three runtime reliability and latency gaps in CyberCantina's server-side and browser-side LLM transports:

1. **Uncached HTTP 400/422 Sampler-Tier & Reasoning Step-Down Retries:** `backend/app/engine/llm/transport_openai.py` (`complete_text_openai`, `complete_with_tools_openai`, `stream_chat_openai`), `backend/app/providers/openai_compat.py`, and `frontend/src/local/remoteProviderDriver.ts` (`runRemoteProviderChat`) execute up to 9 compound HTTP 400/422 retries (stripping `SAMPLER_FALLBACK_TIERS` and stepping down `reasoning` effort) **on every single call**, without remembering rejected sampler tiers or stepped-down reasoning shapes per `(provider_id, root_url, model)`. On strict OpenAI/Gemini `openai_compat` endpoints using `Balanced` or `Anti-Cliché`, or mandatory-reasoning models without catalog `supported_efforts`, every Phase 4 turn pays 1–4 wasted HTTP 400 round-trips.
2. **Wasted Sampler Stripping on Fatal Non-Sampler HTTP 400/422 Errors:** `OpenAICompatProvider.next_bad_request_payload` (`openai_compat.py:374-380`) and `OpenAiCompatAdapter.nextBadRequestPayload` (`remoteProviderDriver.ts:521`) strip `SAMPLER_FALLBACK_TIERS` unconditionally on *any* HTTP 400/422, burning up to 3 extra retries on clear non-sampler failures (`context_length_exceeded`, `maximum context length`, `insufficient_quota`, `billing`, `invalid_api_key`, `model_not_found`) before surfacing the error.
3. **Missing Empty-Truncation Guard on Native Server-Side Ollama Streaming:** `_consume_ollama_ndjson_stream` in `backend/app/engine/llm/transport_ollama.py:407-412` checks `_is_safety_finish_reason(done_reason)`, but does not raise `EmptyTruncatedOutputError` when `done_reason == "length"` with empty output—unlike `transport_openai.py:560-565` and `transport_relay.py:306-315`.

---

## 2. Goals & Non-Goals

### Goals
1. **Process-Local TTL/LRU Capability Cache (Backend & Browser Driver):**
   - Remember stripped `SAMPLER_FALLBACK_TIERS` counts and stepped-down `reasoning` modes per `(provider_scope, normalized_root_url, model_lower)` for up to 30 minutes (`256`-entry LRU) so Turn 2+ skips known-rejected parameters on the first attempt with zero repeat HTTP 400s.
   - Update cache entries **only after HTTP 200 success** following a downgrade retry, never stepping reasoning backwards past stronger catalog-selected defaults, and invalidate automatically on provider edits, deletes, or live/client probes.
2. **Fail-Fast on Clear Non-Sampler HTTP 400/422 Errors:**
   - Short-circuit `SAMPLER_FALLBACK_TIERS` / `stripNextSamplerTier` retries immediately when error text clearly indicates context overflow, quota/billing exhaustion, invalid API keys, or missing models—while preserving explicit `response_format`, `cache_control`, and `reasoning` step-downs and existing safety/tools checks.
3. **Native Server-Side Ollama Streaming Empty-Truncation Parity:**
   - Raise `EmptyTruncatedOutputError` in `backend/app/engine/llm/transport_ollama.py` when `_consume_ollama_ndjson_stream` finishes with `done_reason == "length"` and empty/whitespace-only prose, matching `transport_openai.py` and `transport_relay.py`.

### Non-Goals
- **No DB migrations, REST/SSE schema changes, or UI changes.**
- **No changes to `SAMPLER_PRESETS` or `SAMPLER_FALLBACK_TIERS` definitions.**
- **No sibling `../cybercantina-wiki` updates:** Purely internal transport/runtime optimization and error-handling parity with no user-facing setting or workflow changes.

---

## 3. Detailed Requirements

### 3.1 Pillar 1 — Process-Local TTL/LRU Capability Cache

#### A. Backend (`backend/app/providers/capability_cache.py` + `transport_openai.py` + `probe.py` + `routers/providers.py`)
1. **Leaf Cache Module (`backend/app/providers/capability_cache.py`):**
   - Dependencies: Python stdlib + `SAMPLER_FALLBACK_TIERS` from `app.providers.samplers` only (zero upward imports).
   - Data model:
     - `ReasoningDowngradeMode = Literal["minimal", "low", "exclude", "omit"]`
     - `ModelCapabilityHint(stripped_sampler_tiers: int = 0, reasoning_mode: ReasoningDowngradeMode | None = None, expires_at: float)`
   - Class `TransportCapabilityCache`:
     - Bounded LRU (`OrderedDict`) with `max_entries: int = 256`, `ttl_seconds: float = 1800.0` (30 minutes), and injectable `clock: Callable[[], float] = time.monotonic` for deterministic TTL tests.
     - Key builder `make_key(provider_scope: str, root_url: str, model: str) -> tuple[str, str, str]`:
       - `provider_scope = provider_scope.strip().lower()` (callers pass `target.provider_id or target.provider_type`)
       - `normalized_root_url = root_url.strip().rstrip("/").lower()`
       - `model_lower = model.strip().lower()`
     - Methods:
       - `get(provider_scope, root_url, model) -> ModelCapabilityHint | None`: evicts expired entries on read, moves hit to MRU end.
       - `apply_to_payload(payload, *, provider_scope, root_url, model, disable_reasoning) -> dict[str, Any]`:
         - If `entry.stripped_sampler_tiers > 0`, strips all keys in `SAMPLER_FALLBACK_TIERS[:entry.stripped_sampler_tiers]`.
         - If `disable_reasoning` and `"reasoning" in payload` and `entry.reasoning_mode` is strictly deeper on the ladder (`{"none": 0, "minimal": 1, "low": 2, "exclude": 3, "omit": 4}`) than the payload's initial reasoning mode, applies the cached step-down (`{"effort": "minimal", "exclude": True}`, `{"effort": "low", "exclude": True}`, `{"exclude": True}`, or `payload.pop("reasoning", None)` for `"omit"`). Never steps backwards if catalog `supported_efforts` already chose a deeper mode.
       - `record_downgrade(*, provider_scope, root_url, model, initial_payload, final_payload, disable_reasoning) -> None`:
         - Computes `stripped_sampler_tiers` as `highest_stripped_tier_idx + 1`: iterates `for idx, tier in enumerate(SAMPLER_FALLBACK_TIERS)` and sets `stripped_sampler_tiers = idx + 1` whenever `any(k in initial_payload and k not in final_payload for k in tier)` (ensuring sparse custom sampler presets that omit Tier 0, such as Tier-1-only `min_p`, still cache properly).
         - Computes whether `"reasoning"` stepped down from `initial_payload` to `final_payload` (`reasoning_mode` when `disable_reasoning` is True).
         - If `stripped_sampler_tiers == 0 and reasoning_mode is None`, does not create an empty entry.
         - Otherwise stores or merges monotonically with any existing non-expired entry: preserves/upgrades `stripped_sampler_tiers = max(existing.stripped_sampler_tiers, stripped_sampler_tiers)` and preserves/upgrades `reasoning_mode` to the strictly deeper rank between `existing.reasoning_mode` and `reasoning_mode` (so Clerk calls with `apply_samplers=False, disable_reasoning=True` and Actor calls with `apply_samplers=True, disable_reasoning=False` sharing the same `(provider_scope, root_url, model)` key never overwrite each other's cached field), refreshes `expires_at = now + ttl_seconds`, and evicts the LRU entry if `len > max_entries`.
       - `invalidate_provider(provider_id_or_scope: str) -> None`: removes all keys whose `provider_scope == provider_id_or_scope.strip().lower()`.
       - `clear() -> None`: clears all cached entries.
   - Module singleton: `transport_capability_cache = TransportCapabilityCache()`.
2. **OpenAI-Compat Transport Wiring (`backend/app/engine/llm/transport_openai.py`):**
   - Across `complete_text_openai`, `complete_with_tools_openai`, and `stream_chat_openai`:
     - Apply `transport_capability_cache.apply_to_payload(...)` before the first HTTP request to build `active_payload`, and snapshot `pre_retry_payload = dict(active_payload)` before entering the retry loop.
     - Call `transport_capability_cache.record_downgrade(..., initial_payload=pre_retry_payload, final_payload=active_payload, disable_reasoning=disable_reasoning)` **only** when HTTP `200` succeeded, at least one bad-request retry occurred (`attempt > 0` / `bad_request_attempt > 0`), **and** `resolve_model_fallback` did **not** substitute the model (`str(active_payload.get("model") or active_profile.model) == active_profile.model` / `current_model == active_profile.model`) so Model A's 400 downgrades never poison Model B's cache entry.
     - Never record on non-200 failure or when `retries == 0` (`attempt == 0` / `bad_request_attempt == 0`) for sampler/reasoning downgrades.
     - In `stream_chat_openai`, call `record_downgrade` immediately upon HTTP `200` confirmation (`stream_ok = True`, before consuming the SSE body) so client-cancelled streams still cache accepted downgrades.
     - **Streaming Fail-Fast Fix:** In `stream_chat_openai`'s `for attempt in range(10):` loop, catch `httpx.HTTPStatusError as exc` explicitly before `except Exception:` and re-raise non-429 4xx errors (`400 <= exc.response.status_code < 500 and exc.response.status_code != 429`) immediately so terminal HTTP 400/401/403/404/422 responses (including Pillar 2 fail-fast non-sampler 400s) terminate after **1** HTTP attempt instead of being caught and retried 10 times by `except Exception:`. Preserve existing transient retries for `429`, `5xx`, and network errors.
3. **Cache Invalidation Wiring:**
   - Call `transport_capability_cache.invalidate_provider(provider_id)` inside `ProbeService.invalidate(provider_id)` (`backend/app/providers/probe.py`, which is already invoked on provider edit/delete in `backend/app/routers/providers.py:363, 386` and `backend/app/routers/settings.py:174`).
   - Call `transport_capability_cache.invalidate_provider(record.id)` inside **`ProbeService._run(...)`** (`backend/app/providers/probe.py`, **not** cached hits returned by `ProbeService.probe(..., force=False)`), and inside **both** the browser-relayed probe branch (`local_relay_hub.probe(...)` in `backend/app/routers/providers.py:425-440`) and `report_client_probe(...)` (`backend/app/routers/providers.py:446`).
4. **Test Isolation (`backend/tests/conftest.py`):**
   - Clear `transport_capability_cache.clear()` in `isolate_provider_state` setup and `finally` teardown so tests never leak cached downgrades across cases.

#### B. Frontend Browser Driver (`frontend/src/local/samplerFilter.ts` + `promptCacheControl.ts` + `remoteCapabilityCache.ts` + `remoteProviderDriver.ts`)
1. **Shared Sampler Export (`frontend/src/local/samplerFilter.ts`) & Prompt Cache Helper (`frontend/src/local/promptCacheControl.ts`):**
   - Export `SAMPLER_FALLBACK_TIERS` from `frontend/src/local/samplerFilter.ts` so `remoteCapabilityCache.ts` imports it without duplicating tier lists.
   - Move `applyPromptCacheControl`, `hasPromptCacheControl`, and `stripPromptCacheControl` from `frontend/src/local/remoteProviderDriver.ts` into `frontend/src/local/promptCacheControl.ts`, and re-export them from `remoteProviderDriver.ts` to preserve public module exports while keeping `remoteProviderDriver.ts <= 1,508` LOC.
2. **Leaf Cache Module (`frontend/src/local/remoteCapabilityCache.ts`):**
   - Dependencies: `./samplerFilter`, `./reasoningFallback`, `./types` only (compliant with `no-utils-local-upward` in `.dependency-cruiser.cjs`).
   - Bounded LRU (`Map` delete+reinsert) with `MAX_ENTRIES = 256`, `TTL_MS = 30 * 60 * 1000`, injectable `now` function for unit tests.
   - Keyed by `${(providerScope).trim().toLowerCase()}|${root.trim().replace(/\/+$/, "").toLowerCase()}|${model.trim().toLowerCase()}` where `providerScope = req.provider_id || req.driver`.
   - Uses the identical `highest_stripped_tier_idx + 1` sampler calculation and cross-call monotonic merging contract as the backend cache.
   - Exports:
     - `getCachedRemoteCapabilities(opts)`
     - `applyCachedRemoteCapabilities(payload, opts)` (strips cached sampler tiers from `SAMPLER_FALLBACK_TIERS` and steps down `payload.reasoning` monotonically when `disableReasoning` is true)
     - `recordRemoteCapabilityDowngrade(opts)` (merges newly stripped sampler tiers / deeper reasoning mode after `resp.ok && badRequestRetries > 0 && !usedFallbackModel`)
     - `invalidateRemoteCapabilityCache({ providerScope, rootUrl })`: if `providerScope` is non-empty, deletes all entries matching that `providerScope`; otherwise if `rootUrl` is non-empty (draft probes), deletes all entries matching that normalized `rootUrl`
     - `clearRemoteCapabilityCache()`
     - `isNonSamplerBadRequestError(errTextLower)`
3. **Driver Wiring (`frontend/src/local/remoteProviderDriver.ts`):**
   - In `runRemoteProviderChat`: apply `applyCachedRemoteCapabilities` to `activePayload` before the first `postOai(activePayload)` and snapshot `preRetryPayload = { ...activePayload }`. Track outer-loop `let badRequestRetries = 0` and `let usedFallbackModel = false` (since `retryAttempt` is block-scoped inside `for`). Right after `if (!resp.ok)` passes (before `readSseStream` / `resp.json()`), call `recordRemoteCapabilityDowngrade` **only** when `badRequestRetries > 0 && !usedFallbackModel`.
   - In `probeRemoteProvider`: call `invalidateRemoteCapabilityCache({ providerScope: opts.providerId, rootUrl: root })` **only after** `normalizeRemoteBaseUrl` succeeds.
   - Stay strictly within `frontend/src/local/remoteProviderDriver.ts`'s `1,508` LOC CI budget (`<= 1,506` LOC after extracting `promptCacheControl.ts`).

### 3.2 Pillar 2 — Fail-Fast on Clear Non-Sampler HTTP 400/422 Errors
1. **Canonical Non-Sampler Error Detector:**
   - Implement `is_non_sampler_bad_request_error(error_text_lower: str) -> bool` in `backend/app/providers/capability_cache.py` and `isNonSamplerBadRequestError(errTextLower: string): boolean` in `frontend/src/local/remoteCapabilityCache.ts` with matching checks:
     - Context / token limits: `"context_length_exceeded"`, `"context length exceeded"`, `"maximum context length"`, `"context window"`, `"too many tokens"`, `"token limit"`
     - Quota / billing: `"insufficient_quota"`, `"exceeded your current quota"`, `"billing"`, `"credit balance"`, `"payment required"`
     - Auth / key: `"invalid_api_key"`, `"invalid api key"`, `"incorrect api key"`
     - Missing model: `"model_not_found"`, `"model not found"`, `"no such model"`, OR explicit compound match `("model" in error_text_lower and "does not exist" in error_text_lower)` (JS: `errTextLower.includes("model") && errTextLower.includes("does not exist")`). Never match bare `"does not exist"` alone so proxy errors like `"Parameter 'dry_multiplier' does not exist"` still allow sampler fallback.
2. **Placement & Streaming Propagation:**
   - In `OpenAICompatProvider.next_bad_request_payload` (`backend/app/providers/openai_compat.py`), place `if is_non_sampler_bad_request_error(error_text_lower): return None` **after** the explicit `response_format` and `cache_control` checks (and in `_ReasoningObjectOpenAICompatProvider`, after the explicit `reasoning` check via `super().next_bad_request_payload`), **immediately before** the unconditional `for tier_keys in SAMPLER_FALLBACK_TIERS:` loop.
   - In `OpenAiCompatAdapter.nextBadRequestPayload` (`frontend/src/local/remoteProviderDriver.ts`), place `if (isNonSamplerBadRequestError(errTextLower)) return null;` **after** `response_format` and `cache_control` checks (and after `nextReasoningFallbackPayload` in `ReasoningObjectOpenAiAdapter`), **immediately before** `return stripNextSamplerTier(activePayload);`.
   - In `stream_chat_openai` (`backend/app/engine/llm/transport_openai.py`), pair this with the `except httpx.HTTPStatusError` non-429 4xx re-raise before `except Exception:` so fail-fast errors actually abort after 1 request instead of retrying in the outer streaming loop.

### 3.3 Pillar 3 — Native Server-Side Ollama Streaming Empty-Truncation Guard
1. In `backend/app/engine/llm/transport_ollama.py`:
   - Import `EmptyTruncatedOutputError` from `app.engine.llm.errors_and_tools`.
   - At the end of `_consume_ollama_ndjson_stream` (immediately after the `_is_safety_finish_reason(done_reason)` guard at lines 407–412), add:
     ```python
     if str(done_reason or "").strip().lower() == "length" and not "".join(parts).strip():
         raise EmptyTruncatedOutputError(
             provider_type=target.provider_type,
             model=active_profile.model,
             max_tokens=active_profile.max_tokens,
         )
     ```
   - Preserve normal return when `parts` contains non-whitespace prose even if `done_reason == "length"`.

---

## 4. Acceptance Criteria

1. **Zero Repeat 400 Retries on Turn 2+ (Backend & Browser):**
   - When Turn 1 hits HTTP 400/422 due to unsupported `SAMPLER_FALLBACK_TIERS` (including sparse custom presets that omit Tier 0 and start at Tier 1 `min_p`) across sync, tool-calling, SSE streaming, or `runRemoteProviderChat` and succeeds after stripping, Turn 2 sends the pre-stripped payload on attempt 1 with **0** HTTP 400 retries.
   - When Turn 1 hits HTTP 400/422 on OpenRouter/NanoGPT `reasoning` and succeeds after stepping down (`minimal` / `low` / `exclude` / `omit`), Turn 2 starts directly at the cached reasoning shape with **0** HTTP 400 retries, and never steps backwards if `reasoning_supported_efforts` already picks a deeper mode.
   - Cross-call monotonic preservation: a Clerk reasoning downgrade (`apply_samplers=False, disable_reasoning=True`) and an Actor sampler downgrade (`apply_samplers=True, disable_reasoning=False`) sharing the same `(provider_scope, root_url, model)` cache key preserve both fields without overwriting each other.
2. **Cache Safety, TTL, LRU & Invalidation:**
   - All-failed HTTP 400/422 calls, `resolve_model_fallback` / `resolveModelFallback` model substitutions, `stream_options`/`response_format`/`cache_control`-only retries, and transient errors never poison or cross-contaminate capability cache entries.
   - Entries expire cleanly after TTL (30 min), evict LRU past `256` entries, clear immediately when `ProbeService.invalidate(provider_id)` / `ProbeService._run(...)` / browser-relayed `local_relay_hub.probe` / `report_client_probe` / `probeRemoteProvider` runs, and are **not** cleared by cached `ProbeService.probe(..., force=False)` reads.
3. **Fail-Fast Non-Sampler 400s (Backend & Browser):**
   - HTTP 400 responses containing `context_length_exceeded`, `context length exceeded`, `maximum context length`, `insufficient_quota`, `billing`, `invalid_api_key`, `model_not_found`, or `"model" ... "does not exist"` terminate after **1** HTTP request (across sync, tool-calling, backend SSE `stream_chat_openai`, and browser `runRemoteProviderChat`) without burning `SAMPLER_FALLBACK_TIERS` retries or outer streaming retries, while explicit `response_format` / `cache_control` / `reasoning` errors and `"Parameter 'dry_multiplier' does not exist"` still retry as before.
4. **Native Ollama Streaming Empty-Truncation Parity:**
   - `_consume_ollama_ndjson_stream` / `try_stream_chat_ollama` raises `EmptyTruncatedOutputError` when `done_reason == "length"` and output is empty/whitespace-only, propagates out of `llm_client` without falling back to OpenAI `/v1`, and yields normally when non-empty prose was streamed before `done_reason == "length"`.
5. **All CI Checks Green:**
   - Backend (`ruff`, `pyright`, `tach check`, `pytest`), Frontend (`eslint`, clean-room `tsc`, `arch:check`, `build`, `vitest`), `check_code_budgets.py --check` (`remoteProviderDriver.ts <= 1,508` LOC), and `generate_arch_docs.py --check` all pass inside the isolated worktree.
