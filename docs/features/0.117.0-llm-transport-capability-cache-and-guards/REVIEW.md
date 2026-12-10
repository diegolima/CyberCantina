---
feature: llm-transport-capability-cache-and-guards
target_version: 0.117.0
document_type: review
status: completed
last_updated: 2026-12-10
---

# Pre-Implementation Architectural Review
## LLM Transport Capability Cache, Fail-Fast Non-Sampler 400s & Ollama Truncation Guard (`W7`)

**Status:** Completed (`0.117.0`)  
**Related Specs:** [FRD.md](FRD.md), [PLAN.md](PLAN.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. `frontend/src/local/remoteProviderDriver.ts` Zero-Headroom Code Budget (`1,506 / 1,508` LOC)
- **Trap:** `scripts/code_budget_baseline.json` caps `frontend/src/local/remoteProviderDriver.ts` at **`1,508` LOC**, and the file currently sits at **`1,506` LOC (2 LOC headroom)**. Adding even a handful of import lines and cache-check/record hooks directly into `remoteProviderDriver.ts` will fail `scripts/check_code_budgets.py --check`.
- **Mitigation:**
  - Place all LRU/TTL cache logic, downgrade detection/application, and `isNonSamplerBadRequestError` in the new leaf module `frontend/src/local/remoteCapabilityCache.ts` (`<= 220` LOC), and export `SAMPLER_FALLBACK_TIERS` from `frontend/src/local/samplerFilter.ts` so `remoteCapabilityCache.ts` reuses the single source of truth without duplicating tier lists.
  - Extract `applyPromptCacheControl`, `hasPromptCacheControl`, and `stripPromptCacheControl` (`remoteProviderDriver.ts:56-134`, ~80 LOC) into `frontend/src/local/promptCacheControl.ts` and re-export them from `remoteProviderDriver.ts` **before** wiring `remoteCapabilityCache.ts` into `runRemoteProviderChat` and `probeRemoteProvider`, leaving `remoteProviderDriver.ts` comfortably below `1,506` LOC while preserving existing module exports.

### 2. Global Cache Leakage Across Existing Pytest & Vitest Suites
- **Trap:** Existing unit tests (`backend/tests/test_prose_samplers.py`, `backend/tests/test_openrouter_reasoning_and_sse.py`, `frontend/src/local/__tests__/samplerFilter.test.ts`, `frontend/src/local/__tests__/browserCredentialVaultAndDriver.test.ts`) invoke multiple retries against the same `(provider_id=None, base_url, model)` tuple across consecutive test functions. If an earlier test triggers a 400 downgrade and leaves it in the module-level cache, subsequent tests asserting initial-attempt payload shapes or 400 retry counts will silently skip attempt 1 and fail.
- **Mitigation:**
  - Call `transport_capability_cache.clear()` in `isolate_provider_state` (`backend/tests/conftest.py`, both setup before `yield` and `finally` cleanup).
  - Call `clearRemoteCapabilityCache()` in `beforeEach` in both `frontend/src/local/__tests__/samplerFilter.test.ts` and `frontend/src/local/__tests__/browserCredentialVaultAndDriver.test.ts`.

### 3. Poisoning or Mis-Attributing Cache Entries (Failed Requests, Fallback Models, Scope, Streaming Cancel)
- **Trap:**
  - If a request fails all retries (e.g., temporary upstream 400/422, rate limit, or server bug), caching stripped samplers or dropped reasoning from the last failed attempt would permanently degrade future requests.
  - Conversely, if a request retried only `stream_options`, `response_format`, or `cache_control` (without stripping any sampler tier or stepping down `reasoning`), creating a cache entry wastes LRU slots or risks misclassifying the diff.
  - AI Horde `resolve_model_fallback` (`transport_openai.py`) / `resolveModelFallback` (`remoteProviderDriver.ts`) can substitute `current_model` from Model A to Model B on 403/404 after prior 400 retries ran against Model A (or mid-loop during streaming); recording those earlier Model A 400 retries under Model B's cache key would mis-attribute capabilities.
  - In `remoteProviderDriver.ts`, `retryAttempt` is block-scoped inside `for (let retryAttempt = 0; ...)`, so referencing `retryAttempt` after the loop fails to compile; in `stream_chat_openai`, recording only after the entire SSE stream yields would miss caching accepted downgrades if the client cancels mid-stream.
- **Mitigation:**
  - Snapshot `pre_retry_payload` (`preRetryPayload`) right before retries and track outer-loop `badRequestRetries` / `usedFallbackModel` (backend: check `attempt > 0` / `bad_request_attempt > 0` and `current_model == active_profile.model`).
  - Only call `record_downgrade` / `recordRemoteCapabilityDowngrade` **after confirming HTTP 200** (`resp.status_code == 200` on sync/tool calls, `stream_ok = True` immediately before consuming SSE in `stream_chat_openai`, and right after `if (!resp.ok)` in `runRemoteProviderChat`) AND `retries > 0` AND `!usedFallbackModel` (`current_model == active_profile.model`).
  - Inside `record_downgrade` / `recordRemoteCapabilityDowngrade`, compare **only** `SAMPLER_FALLBACK_TIERS` keys and `payload["reasoning"]` between initial and final payloads; if neither changed (`stripped_sampler_tiers == 0 and reasoning_mode is None`), return without storing an entry.

### 4. Monotonic Step-Down Ordering, Sparse Samplers & Cross-Call Merging
- **Trap:**
  - Suppose a model initially failed `{"effort": "none"}` and cached `reasoning_mode = "minimal"`, and later a live catalog probe populates `reasoning_supported_efforts = ["low"]` so `select_initial_disable_reasoning_payload` starts directly at `{"effort": "low", "exclude": True}`. A naive cache application that overwrites `"reasoning"` with `"minimal"` would step **backwards** and re-trigger a 400!
  - Sparse custom sampler configs can omit Tier 0 (e.g., setting only Tier 1 `min_p`); counting only "leading" stripped tiers stops at `0` and fails to cache Tier 1.
  - Clerk calls (`apply_samplers=False, disable_reasoning=True`) and Actor Phase 4 calls (`apply_samplers=True, disable_reasoning=False`) share the same `(provider_scope, root_url, model)` key; overwriting an existing entry wholesale when one call only strips samplers or only steps down reasoning would erase the other call's cached downgrade.
- **Mitigation:**
  - Rank reasoning states monotonically: `none (0) < minimal (1) < low (2) < exclude (3) < omit (4)`.
  - Compute `stripped_sampler_tiers` as `highest_stripped_tier_idx + 1` across `enumerate(SAMPLER_FALLBACK_TIERS)` rather than stopping at empty leading tiers.
  - In `apply_to_payload` / `applyCachedRemoteCapabilities`, read the current payload's initial reasoning rank and apply the cached `reasoning_mode` **only if** `rank(cached_mode) > rank(current_mode)`.
  - In `record_downgrade` / `recordRemoteCapabilityDowngrade`, merge monotonically with any non-expired existing entry (`max(existing.stripped_sampler_tiers, new_tiers)` and deeper `reasoning_mode` between existing and new), never overwriting an existing cached dimension with `0` or `None`.

### 5. Non-Sampler 400 Short-Circuit Placement & Bare Marker False Positives
- **Trap:**
  - Placing `is_non_sampler_bad_request_error` *before* explicit error-matched `response_format`, `cache_control`, or `reasoning` handlers could falsely abort a valid retry if an error message happens to mention a marker word alongside a `response_format` or `reasoning` issue. Placing it *after* the `SAMPLER_FALLBACK_TIERS` loop does nothing because `SAMPLER_FALLBACK_TIERS` is unconditional.
  - Matching bare `"does not exist"` causes false positives on OpenAI-compatible gateways/proxies that return messages like `"Parameter 'dry_multiplier' does not exist"`, aborting valid `SAMPLER_FALLBACK_TIERS` retries!
- **Mitigation:**
  - Replace bare `"does not exist"` with model-specific markers (`"model_not_found"`, `"model not found"`, `"no such model"`) plus an explicit compound check (`"model" in err and "does not exist" in err`, JS `err.includes("model") && err.includes("does not exist")`), and add `"context length exceeded"`.
  - Keep explicit error-matched handlers (`response_format`, `cache_control`, `reasoning` in `_ReasoningObjectOpenAICompatProvider` / `ReasoningObjectOpenAiAdapter`) first, and place the `is_non_sampler_bad_request_error` / `isNonSamplerBadRequestError` guard **immediately before** the unconditional `SAMPLER_FALLBACK_TIERS` / `stripNextSamplerTier` loop.
  - Keep existing `ContentFilterBlockedError` and `ToolsUnsupportedError` checks at the top of error handling untouched.

### 6. `tach.toml` & `dependency-cruiser` Layer Compliance
- **Trap:** Putting cache modules in the wrong package could violate `backend/tach.toml` or `frontend/.dependency-cruiser.cjs`.
- **Mitigation:**
  - `backend/app/providers/capability_cache.py` sits inside `app.providers` and imports only Python stdlib + `SAMPLER_FALLBACK_TIERS` from `app.providers.samplers` (`app.engine.llm`, `app.routers`, and `app.providers.probe` already depend on `app.providers`).
  - `frontend/src/local/remoteCapabilityCache.ts` and `frontend/src/local/promptCacheControl.ts` sit inside `src/local/` and import only sibling `./*` modules or `../types` (strictly compliant with `no-utils-local-upward` and `no-circular`).

### 7. Native Ollama Streaming `EmptyTruncatedOutputError` Edge Cases
- **Trap:**
  - Raising `EmptyTruncatedOutputError` when `done_reason == "length"` *and* non-empty prose was already streamed (`parts` non-empty) would destroy a legitimate partial response that simply hit `max_tokens`.
  - Raising inside `try_stream_chat_ollama` must **not** trigger silent fallback to Ollama `/v1/chat/completions` in `llm_client.py` (which would mask the truncation error and duplicate work).
- **Mitigation:**
  - Check `str(done_reason or "").strip().lower() == "length" and not "".join(parts).strip()` (identical to `transport_openai.py:560` and `transport_relay.py:306`), so any streamed non-whitespace prose returns normally.
  - Note `try_stream_chat_ollama` (`transport_ollama.py:516-517`) re-raises `RuntimeError` (which `EmptyTruncatedOutputError` inherits from), and `llm_client.py:238-246` only catches `httpx.HTTPError` or falls through when `entered_http_200` is False—so `EmptyTruncatedOutputError` propagates cleanly straight to the caller/SSE error boundary without hitting `/v1`.

### 8. `stream_chat_openai` Broad `except Exception:` Retrying Terminal 4xx Errors 10 Times
- **Trap:** `stream_chat_openai` (`backend/app/engine/llm/transport_openai.py:637-641`) catches `(ContentFilterBlockedError, EmptyTruncatedOutputError)` to re-raise, then catches **every other `Exception`** (including `httpx.HTTPStatusError` from `resp.raise_for_status()` at `L472`) and retries up to `attempt == 9`. When Pillar 2 short-circuits `next_bad_request_payload` and returns `None` on a fatal non-sampler HTTP 400 (or HTTP 401/403/404), `except Exception:` would silently loop 10 times unless terminal 4xx `HTTPStatusError`s are re-raised!
- **Mitigation:**
  - Add `except httpx.HTTPStatusError as exc:` before `except Exception:` in `stream_chat_openai`: if `400 <= exc.response.status_code < 500 and exc.response.status_code != 429`, re-raise immediately (preserving retries for `429`, `5xx`, and network errors).

### 9. Cached `ProbeService.probe(force=False)` Clearing Transport Cache & Browser-Relayed Probe Gap
- **Trap:**
  - `ProbeService.probe(..., force=False)` (`backend/app/providers/probe.py:187-201`) returns cached probe metadata on UI status polls (`from_cache=True`). Invalidating `transport_capability_cache` unconditionally at the top of `ProbeService.probe` would wipe learned runtime downgrades on every routine Settings modal open or poll.
  - Conversely, browser-managed providers (`_is_browser_provider(record.type) or record.credential_storage == "browser"`) in `backend/app/routers/providers.py:425-440` probe via `local_relay_hub.probe(...)` without entering `ProbeService._run`.
- **Mitigation:**
  - Place `transport_capability_cache.invalidate_provider(record.id)` inside **`ProbeService._run(...)`** (`backend/app/providers/probe.py:203-237`, invoked only on live probes) and `ProbeService.invalidate(provider_id)`.
  - Also call `transport_capability_cache.invalidate_provider(record.id)` in `backend/app/routers/providers.py` right alongside `local_relay_hub.probe(...)` (`L425-440`) and in `report_client_probe(...)` (`L446`), and on the frontend call `invalidateRemoteCapabilityCache` inside `probeRemoteProvider` only **after** `normalizeRemoteBaseUrl` succeeds.
