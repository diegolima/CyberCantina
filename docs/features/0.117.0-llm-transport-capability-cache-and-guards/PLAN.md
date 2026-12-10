---
feature: llm-transport-capability-cache-and-guards
target_version: 0.117.0
document_type: plan
status: completed
last_updated: 2026-12-10
---

# Implementation Plan
## LLM Transport Capability Cache, Fail-Fast Non-Sampler 400s & Ollama Truncation Guard (`W7`)

**Related Specs:** [FRD.md](FRD.md), [REVIEW.md](REVIEW.md)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/llm-transport-capability-cache-and-guards` (`feat/llm-transport-capability-cache-and-guards`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Complete pre-implementation adversarial audit and update `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Capability Cache, Invalidation & Fail-Fast Non-Sampler 400s
*(Respect `backend/tach.toml` (`app.providers` leaf module); keep `openai_compat.py` and `transport_openai.py <= 800` LOC; clear global cache in `conftest.py`.)*

- [x] Create `backend/app/providers/capability_cache.py`:
  - Implement `is_non_sampler_bad_request_error(error_text_lower: str) -> bool` checking fatal context-limit (`"context_length_exceeded"`, `"context length exceeded"`, `"maximum context length"`, `"context window"`, `"too many tokens"`, `"token limit"`), quota/billing, invalid API key, and safe missing-model markers (`"model_not_found"`, `"model not found"`, `"no such model"`, or `("model" in err and "does not exist" in err)` — **never** bare `"does not exist"`).
  - Implement `ModelCapabilityHint`, `TransportCapabilityCache` (bounded `OrderedDict` LRU `max_entries=256`, `ttl_seconds=1800.0`, injectable `clock`), `highest_stripped_tier_idx + 1` sampler calculation (handles sparse custom presets skipping Tier 0), cross-call monotonic merging (`apply_to_payload` / `record_downgrade` preserving independent sampler vs. reasoning dimensions), `invalidate_provider`, `clear`, and module singleton `transport_capability_cache`.
- [x] Update `backend/app/providers/openai_compat.py`:
  - Guard the unconditional `for tier_keys in SAMPLER_FALLBACK_TIERS:` loop in `OpenAICompatProvider.next_bad_request_payload` (`L374-380`) with `if is_non_sampler_bad_request_error(error_text_lower): return None` (after explicit `response_format`, `cache_control`, and `_ReasoningObjectOpenAICompatProvider` `reasoning` handlers).
- [x] Update `backend/app/engine/llm/transport_openai.py`:
  - Apply `transport_capability_cache.apply_to_payload(...)` before the first request in `complete_text_openai`, `complete_with_tools_openai`, and `_build_openai_stream_payload` / `stream_chat_openai`, and snapshot `pre_retry_payload = dict(active_payload)` before retries.
  - Call `transport_capability_cache.record_downgrade(..., initial_payload=pre_retry_payload, final_payload=active_payload, ...)` **only** when HTTP `200` succeeds (`stream_ok = True` before consuming SSE in `stream_chat_openai`), retries > 0 (`attempt > 0` / `bad_request_attempt > 0`), **and** `current_model == active_profile.model` (skip when `resolve_model_fallback` substituted another model).
  - In `stream_chat_openai`'s `for attempt in range(10):` loop, add `except httpx.HTTPStatusError as exc:` before `except Exception:` to immediately re-raise non-429 4xx errors (`400 <= exc.response.status_code < 500 and exc.response.status_code != 429`) so fail-fast 400s terminate after 1 request.
- [x] Update `backend/app/providers/probe.py` & `backend/app/routers/providers.py`:
  - Call `transport_capability_cache.invalidate_provider(provider_id)` in `ProbeService.invalidate`, inside **`ProbeService._run(...)`** (only on live probe execution — **not** cached hits returned by `ProbeService.probe(..., force=False)`), in the `local_relay_hub.probe` branch in `backend/app/routers/providers.py:425-440`, and in `report_client_probe` (`L446`).
- [x] Update `backend/tests/conftest.py` (`isolate_provider_state`):
  - Clear `transport_capability_cache.clear()` in both setup and `finally` teardown.

---

## Stage 2: Backend Native Ollama Streaming Empty-Truncation Guard
- [x] Update `backend/app/engine/llm/transport_ollama.py`:
  - Import `EmptyTruncatedOutputError` from `app.engine.llm.errors_and_tools`.
  - In `_consume_ollama_ndjson_stream` (immediately after the `_is_safety_finish_reason(done_reason)` guard at `L407-412`), raise `EmptyTruncatedOutputError(provider_type=target.provider_type, model=active_profile.model, max_tokens=active_profile.max_tokens)` when `str(done_reason or "").strip().lower() == "length" and not "".join(parts).strip()`, while returning normally for non-empty truncated prose.

---

## Stage 3: Frontend Browser Driver Capability Cache & Fail-Fast Non-Sampler 400s
*(CRITICAL: Extract `promptCacheControl.ts` FIRST so `frontend/src/local/remoteProviderDriver.ts` stays strictly `<= 1,508` LOC (`currently 1,506 / 1,508`); comply with `frontend/.dependency-cruiser.cjs`.)*

- [x] Extract `applyPromptCacheControl`, `hasPromptCacheControl`, and `stripPromptCacheControl` (`L56-134`) from `frontend/src/local/remoteProviderDriver.ts` into `frontend/src/local/promptCacheControl.ts`, and re-export them from `remoteProviderDriver.ts`.
- [x] Update `frontend/src/local/samplerFilter.ts`:
  - Export `SAMPLER_FALLBACK_TIERS` so `remoteCapabilityCache.ts` imports it without duplication.
- [x] Create `frontend/src/local/remoteCapabilityCache.ts`:
  - Import `SAMPLER_FALLBACK_TIERS` from `./samplerFilter`, helpers from `./reasoningFallback`, and types from `./types`.
  - Implement `isNonSamplerBadRequestError(errTextLower)` matching backend markers (including `"context length exceeded"` and compound `errTextLower.includes("model") && errTextLower.includes("does not exist")`, never bare `"does not exist"`).
  - Implement bounded LRU (`MAX_ENTRIES = 256`, `TTL_MS = 1_800_000`, injectable `now`), `highest_stripped_tier_idx + 1` tier calculation, cross-call monotonic `applyCachedRemoteCapabilities` / `recordRemoteCapabilityDowngrade`, `getCachedRemoteCapabilities`, `invalidateRemoteCapabilityCache({ providerScope, rootUrl })`, and `clearRemoteCapabilityCache`.
- [x] Update `frontend/src/local/remoteProviderDriver.ts`:
  - Guard `OpenAiCompatAdapter.nextBadRequestPayload` immediately before `stripNextSamplerTier(activePayload)` with `if (isNonSamplerBadRequestError(errTextLower)) return null;`.
  - In `runRemoteProviderChat`: apply `applyCachedRemoteCapabilities` to `activePayload` before the first `postOai(activePayload)` and snapshot `preRetryPayload = { ...activePayload }`. Track outer-loop `let badRequestRetries = 0` and `let usedFallbackModel = false` (since `retryAttempt` is block-scoped inside `for`). Right after `if (!resp.ok)` passes (before `readSseStream` / `resp.json()`), call `recordRemoteCapabilityDowngrade` only when `badRequestRetries > 0 && !usedFallbackModel`.
  - In `probeRemoteProvider`: call `invalidateRemoteCapabilityCache({ providerScope: opts.providerId, rootUrl: root })` **only after** `normalizeRemoteBaseUrl` succeeds.

---

## Stage 4: Backend & Frontend Tests + Full Verification Suite
- [x] Extend `backend/tests/test_prose_samplers.py`:
  - Verify Turn 2 skips `SAMPLER_FALLBACK_TIERS` retries with 0 repeat 400s (sync, tools, and streaming), handles sparse custom Tier-1-only sampler presets (`min_p` only without Tier 0 keys), and merges monotonically across Clerk (`apply_samplers=False`) + Actor (`disable_reasoning=False`) calls sharing one model.
  - Verify `resolve_model_fallback` model substitution, `stream_options`/`response_format`/`cache_control`-only retries, and all-failed HTTP 400s do not poison the cache.
  - Verify fail-fast (1 HTTP attempt) on `context_length_exceeded` / `context length exceeded` / `insufficient_quota` / `invalid_api_key` / `model_not_found` / `"model ... does not exist"` across **both** sync and streaming (`stream_chat_openai`), plus negative tests verifying `"Parameter 'dry_multiplier' does not exist"` and explicit `response_format` errors still retry sampler/format fallback.
  - Verify LRU eviction past `256` entries, 30-minute TTL expiry, invalidation on `ProbeService.invalidate` / `ProbeService._run` / `local_relay_hub.probe` / `report_client_probe`, and non-invalidation on cached `ProbeService.probe(force=False)` reads.
- [x] Extend `backend/tests/test_openrouter_reasoning_and_sse.py`:
  - Verify Turn 2 skips OpenRouter reasoning step-down 400s without stepping backwards past `reasoning_supported_efforts`, and verify native Ollama streaming raises `EmptyTruncatedOutputError` when `done_reason == "length"` with empty/whitespace output (propagating cleanly without `/v1` fallback) while non-empty length truncation succeeds normally.
- [x] Extend `frontend/src/local/__tests__/samplerFilter.test.ts` and `frontend/src/local/__tests__/browserCredentialVaultAndDriver.test.ts`:
  - Call `clearRemoteCapabilityCache()` in `beforeEach`.
  - Verify Turn 2 skips sampler & reasoning 400 retries (including sparse Tier-1-only presets, monotonic cross-call merge, and monotonic non-regression against `reasoning_supported_efforts`).
  - Verify `resolveModelFallback` model substitution, `stream_options`/`response_format`/`cache_control`-only retries, and all-failed 400s never poison the cache; verify LRU eviction (`256`) and 30-minute TTL expiry.
  - Verify fail-fast (1 HTTP request) on fatal non-sampler markers, negative tests that `"Parameter 'dry_multiplier' does not exist"` and explicit `response_format`/`reasoning` 400s still retry, and `probeRemoteProvider` invalidation for both saved `providerId` and draft `rootUrl` (after valid URL normalization).
- [x] Run full verification suite inside `.worktrees/llm-transport-capability-cache-and-guards`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check && .venv/bin/pytest tests -n auto`
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py` (since new modules `capability_cache.py`, `remoteCapabilityCache.ts`, `promptCacheControl.ts` are added) followed by `backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Stage 5: Sibling Wiki Assessment (N/A)
- Internal transport capability caching, non-sampler HTTP 400 fast-fail, and native Ollama empty-truncation parity introduce zero new user-facing controls, settings, or documented workflows; no `../cybercantina-wiki` edits are required.
