---
feature: prompt-cache-claude
target_version: 0.70.0
document_type: plan
status: completed
last_updated: 2026-12-02
---

# Implementation Plan — Claude Prompt Caching & Structured Output Resilience

**Worktree:** `.worktrees/prompt-cache-claude` (`feat/prompt-cache-claude`)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/prompt-cache-claude` (`feat/prompt-cache-claude`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Obtain explicit user approval before editing production code

---

## Stage 1: Backend Leaf Schemas, Provider Store & Endpoint Resolution
- [x] Extend `backend/app/schemas/provider.py`:
  - Add `PromptCacheTtl = Literal["off", "5m", "1h"]` and `PROMPT_CACHE_SUPPORTED_TYPES = frozenset({"openrouter", "openai_compat"})`.
  - Add pure helper `resolve_prompt_cache_ttl(provider_type: str, raw_value: object = None) -> PromptCacheTtl` (defaults to `"off"` across all types; `"openrouter"` and `"openai_compat"` accept opt-in `"off" | "5m" | "1h"`, while all others force `"off"`).
  - Add `prompt_cache_ttl: PromptCacheTtl | None = None` on `OllamaProviderSettings` and `ProviderUpdatePayload`, `prompt_cache_ttl: PromptCacheTtl = "off"` on `ProviderResponse` and `ProviderRecord`.
- [x] Extend `backend/app/schemas/telemetry.py`:
  - Add `cache_read_tokens: int | None = Field(default=None, ge=0)` and `cache_creation_tokens: int | None = Field(default=None, ge=0)` to `LlmCallTelemetry`.
- [x] Extend `backend/app/providers/endpoint.py`:
  - Add `prompt_cache_ttl: str = "off"` to `ResolvedEndpoint` (keep leaf module with zero app imports).
- [x] Update `backend/app/db/provider_store.py`:
  - Resolve `prompt_cache_ttl` from `settings_json` via `resolve_prompt_cache_ttl` in `_row_to_record`.
  - Accept optional `prompt_cache_ttl: str | None = None` in `create` and `update`, persisting it in `settings_json` alongside `base_url` and preserving existing value on partial `update` when `None`.
- [x] Update `backend/app/providers/resolver.py` and `backend/app/routers/providers.py`:
  - Thread `prompt_cache_ttl` into `ResolvedEndpoint`, `_to_response`, `create_provider`, and `update_provider` (normalizing via `resolve_prompt_cache_ttl` so unsupported provider types cannot persist non-`"off"` values).

---

## Stage 2: 4-Zone Breakpoints, `OpenAICompatProvider` Payload/Retry & `LLMClient` Telemetry
- [x] Add `compute_four_zone_cache_breakpoints(messages: Sequence[dict[str, Any]]) -> tuple[int, ...]` in `backend/app/engine/llm_client.py` (canonical home keeping `app.engine.phase4_prose` -> `app.engine.context` decoupled per `backend/tach.toml`; derives up to 3 breakpoints: `0` Zone 1, `1` Zone 2 when `system`, and `len(messages) - 2` end of Zone 3 right before ephemeral Zone 4; never tagging `messages[-1]`).
- [x] Update `backend/app/engine/phase4_prose.py`:
  - Compute `cache_breakpoints = compute_four_zone_cache_breakpoints(messages)` inside `_token_generator` and pass `cache_breakpoints=cache_breakpoints` into `effective_client.stream_chat(...)` (signature-checked for monkeypatch stub compatibility).
- [x] Update `backend/app/providers/openai_compat.py`:
  - Add `is_claude_model_id(model: str) -> bool` (`"claude"` in `(model or "").lower()`).
  - Add `supports_explicit_prompt_cache: bool = True` (`False` on `NanoGPTProvider` and `AIHordeProvider` subclasses) plus helpers `apply_prompt_cache_control`, `has_prompt_cache_control`, and `strip_prompt_cache_control` (cloning only modified messages, skipping empty/whitespace blocks, and restoring plain string content on fallback).
  - Update `OpenAICompatProvider.build_chat_payload` with optional `prompt_cache_ttl: str = "off"` and `cache_breakpoints: Sequence[int] | None = None`:
    - Omit `response_format: {"type": "json_object"}` when `is_claude_model_id(model)` is `True`.
    - Inject block-level `cache_control` only when `supports_explicit_prompt_cache` and `prompt_cache_ttl in ("5m", "1h")` and `is_claude_model_id(model)` and `cache_breakpoints` is non-empty.
  - Update `OpenAICompatProvider.next_bad_request_payload` and `_ReasoningObjectOpenAICompatProvider.next_bad_request_payload`:
    - State-based stripping of `response_format` when rejected on HTTP 400.
    - State-based unwrapping of `cache_control` blocks back to plain strings when rejected on HTTP 400.
    - Preserve existing `reasoning` fallback (`{"effort": "none"}` → `{"exclude": True}` → removed) keyed on payload state so multi-factor 400s never starve.
- [x] Update `backend/app/providers/local_relay.py`:
  - Add optional `prompt_cache_ttl: str = "off"` and `cache_breakpoints: Sequence[int] | None = None` to `LocalRelayHub.stream(...)` options payload (`prompt_cache_ttl`, `cache_breakpoints`).
  - Add `cache_read_tokens: int | None = None` and `cache_creation_tokens: int | None = None` to `RelayCompletionResult`, `RelayStreamUsage`, and `handle_message` (`llm.done` for stream and complete).
- [x] Update `backend/app/engine/llm_client.py`:
  - Add `prompt_cache_ttl: str = "off"` to `CallTarget` and populate it in `build_call_target`.
  - Add `extract_cache_token_usage(usage: Any) -> tuple[int | None, int | None]` using `_coerce_nonneg_int` across `prompt_tokens_details.cached_tokens`, `cache_read_input_tokens`, `cached_tokens`, `cache_creation_input_tokens`, `cache_write_tokens`, and `prompt_tokens_details.cache_write_tokens`.
  - Thread `cache_read_tokens` and `cache_creation_tokens` through `_record_llm_telemetry` across `complete_text`, `complete_with_tools`, and `stream_chat` (both direct HTTP and `local_relay_hub`).
  - Accept optional `cache_breakpoints: Sequence[int] | None = None` on `stream_chat`, pass `prompt_cache_ttl` + `cache_breakpoints` to `adapter.build_chat_payload` (signature-checked for custom stubs) / `local_relay_hub.stream`, and bump `stream_chat` retry loop bound (`range(5)`) so `stream_options` + `cache_control` + fallback never starve.

---

## Stage 3: Frontend Types, Browser Relay Driver, ProviderEditor & Guided Model Setup Wizard
- [x] Update `frontend/src/types/providers.ts`:
  - Add `PromptCacheTtl = "off" | "5m" | "1h"`.
  - Add `prompt_cache_ttl?: PromptCacheTtl` on `LLMProvider`, `ProviderCreatePayload.settings`, and `ProviderUpdatePayload`.
- [x] Update `frontend/src/types/telemetry.ts`:
  - Add `cache_read_tokens?: number | null` and `cache_creation_tokens?: number | null` to `LlmCallTelemetry`.
- [x] Update `frontend/src/local/types.ts` & `frontend/src/providers/LocalRelayContext.tsx`:
  - Add `prompt_cache_ttl?: PromptCacheTtl` and `cache_breakpoints?: number[]` to `RelayLlmOptions`.
  - Add `cache_read_tokens?: number | null` and `cache_creation_tokens?: number | null` to `RelayDriverResult` and forward via `LocalRelayContext.tsx` `llm.done`.
- [x] Update `frontend/src/local/remoteProviderDriver.ts`:
  - Mirror `isClaudeModelId`, `applyPromptCacheControl`, `stripPromptCacheControl`, `hasPromptCacheControl`, and `extractCacheUsage` (OpenRouter/OpenAI/Anthropic fields).
  - Omit `response_format: { type: "json_object" }` on Claude models in `buildChatPayload`; inject explicit block-level `cache_control` for `openrouter` / `openai_compat` when `prompt_cache_ttl` is `"5m"` or `"1h"`, `isClaudeModelId(req.model)`, and `cache_breakpoints` is non-empty.
  - Upgrade `OpenAiCompatAdapter.nextBadRequestPayload` and `ReasoningObjectOpenAiAdapter.nextBadRequestPayload` (looped in `runRemoteProviderChat`) to strip `response_format` and unwrap `cache_control` blocks on HTTP 400 (plus state-based `reasoning` fallback).
  - Populate `cache_read_tokens` and `cache_creation_tokens` in both `readSseStream` and non-streaming `runRemoteProviderChat` completion return.
- [x] Update `frontend/src/components/providers/ProviderEditor.tsx`:
  - Add `Prompt Cache (Claude)` selector (`Off`, `5m TTL`, `1h TTL`) shown only for `openrouter` and `openai_compat`, defaulting to `"off"` in create mode and preserving `existing.prompt_cache_ttl ?? "off"` in edit mode.
  - Include `InfoTooltip` explaining `Off` (no write surcharges), `5m` (1.25× write / 0.1× read), `1h` (2.0× write / 0.1× read for >5m pauses), and the `"claude"` model-ID substring requirement for custom gateway aliases.
- [x] Update Guided Model Setup Wizard (`frontend/src/components/providers/wizard/ModelConfigWizardModal.tsx`, `WizardModelsStep.tsx`, `WizardReviewStep.tsx`):
  - Manage `promptCacheTtl` state in `ModelConfigWizardModal.tsx`: initialize from `existing.prompt_cache_ttl ?? "off"` when reusing an existing `openrouter` / `openai_compat` provider, and default to `"off"` for new providers.
  - Render inline `Prompt Cache (Claude)` selector (`Off` / `5m` / `1h`) in `WizardModelsStep.tsx` directly beneath the Storyteller (Actor) model picker when `(actorProviderType === "openrouter" || actorProviderType === "openai_compat") && isClaudeModelId(actorModel)`.
  - Persist `prompt_cache_ttl` via `store.create` (`settings.prompt_cache_ttl`) and detect `promptCacheTtlChanged` in **both** `useBrowserVault` and server-stored `store.update` branches inside `ensurePersistedProvider`.
  - Display active `promptCacheTtl` (`5m` / `1h`) in `WizardReviewStep.tsx` when enabled.

---

## Stage 4: Cache Telemetry UI & In-App Codex Sync
- [x] Update `frontend/src/components/chat/proseTelemetryHelpers.ts`:
  - Add `computeCacheHitPct(promptTokens, cacheReadTokens)` (clamped `[0, 100]` using `Math.max(promptTokens, cacheReadTokens)`).
  - Add `formatPromptCacheSummary(call)` (e.g., `"82% hit · 7.4k read"` or `"8.1k written"` or `"82% hit · 7.4k read · 1.2k written"`), returning `null` when both read and write are absent/zero.
  - Add `computeTurnCacheTotals(telemetry)`, `computePhaseCacheTotals(calls)`, and `formatCacheTotalsPair` for phase/turn diagnostics.
- [x] Update `frontend/src/components/chat/TurnProseModelPill.tsx`:
  - Display a compact `"Prompt cache"` row in the model popover whenever `formatPromptCacheSummary(call)` is non-null.
- [x] Update `frontend/src/components/chat/ContextHealthModal.tsx` and matching styles (`frontend/src/styles/09-providers-and-models.css`):
  - Add turn-level `Prompt Cache` summary stat, phase header `cache: ...` pill, and per-call `Cache` column in the diagnostics table.
- [x] Sync `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and export `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.

---

## Stage 5: Tests & Required Verification Suite
- [x] Backend unit tests (`backend/tests/test_prompt_cache_claude.py`):
  - `resolve_prompt_cache_ttl`, `ProviderStore` + `/api/providers` CRUD (default `"off"` on `openrouter` and `openai_compat`, forced `"off"` on others, legacy `settings_json` without key resolving to `"off"`, partial `PUT` preservation).
  - `compute_four_zone_cache_breakpoints` layout cases (Zone 1+4, Zone 1+2+4, Zone 1+2+3+4, never tags `messages[-1]`, skips empty text blocks).
  - `OpenRouterProvider` & `OpenAICompatProvider` payload & retry tests (`"5m"`, `"1h"`, `"off"`, Claude vs non-Claude, `response_format` omission & 400 retry, `cache_control` unwrap & multi-factor `reasoning` fallback).
  - `extract_cache_token_usage`, `stream_phase4_prose` breakpoints & telemetry recording, and `LocalRelayHub` options + `llm.done` cache usage forwarding.
- [x] Frontend unit & SSR tests (`frontend/src/**/__tests__/`):
  - `browserCredentialVaultAndDriver.test.ts`: `cache_control` injection, Claude `response_format` omission, 400 retry stripping, and SSE/JSON `extractCacheUsage`.
  - `turnProseModelPill.test.tsx` & `contextHealth.test.tsx`: `computeCacheHitPct` clamping, `"Prompt cache"` popover row, and `ContextHealthModal` summary stat, phase badge, and `Cache` column.
  - `browserCredentialStoreUi.test.tsx` & `modelConfigWizard.test.tsx`: `ProviderEditor` TTL selector visibility/defaults, `WizardModelsStep` inline Claude cache selector visibility/default, and `WizardReviewStep` active TTL display.
- [x] Run full verification suite inside `.worktrees/prompt-cache-claude`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests` (764 passed)
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run mechanics:check && npm --prefix frontend run build && npm --prefix frontend test` (86 files, 572 passed)
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

  - *Conscious update note:* During Stage 5/6 (`v0.70.0`), backend `pytest tests` expanded to 765 passed and frontend Vitest expanded to 86 files, 573 passed.

---

## Stage 6: Adversarial Audit Fixes
- [x] `ProviderEditor.tsx`: stopped `handleTest` from resetting `promptCacheTtl` back to `"off"` during draft connection probes.
- [x] `remoteProviderDriver.ts`: added `stream_options: { include_usage: true }` on non-AI Horde streaming requests + HTTP 400 strip fallback so browser-stored OpenRouter/OpenAI-compat keys capture cache telemetry.
- [x] `ModelConfigWizardModal.tsx`: scoped `promptCacheTtl` writes strictly via explicit `applyActorPromptCache`, supported reused local `openai_compat` gateways, fixed cached retry updates, and prevented non-Claude model switches or separate Clerk creates from saving stale TTLs.
- [x] `openai_compat.py`: added `super().next_bad_request_payload(...)` delegation in `AIHordeProvider` and tightened `RESPONSE_FORMAT_ERR_MARKERS` / `CACHE_CONTROL_ERR_MARKERS` across backend + browser driver so unrelated 400s (`invalid_request_error`, context overflow) never trigger false retries.
- [x] `llm_client.py` & `local_relay.py` & `remoteProviderDriver.ts`: bounded non-streaming 400 retry loops (`attempt < 4`), prevented `cached_tokens == 0` zero-masking, walked backward over empty trailing Zone 3 turns in `compute_four_zone_cache_breakpoints`, and guarded Python `bool` breakpoint indices.

---

## Planned Wiki Updates (Deferred Until Merge Time)
Record only here during worktree implementation; apply and commit to `../cybercantina-wiki` (`master`) at merge time:
1. **`Connecting-Cloud-Models-via-OpenRouter.md`**: Document opt-in Claude prompt caching (`Off` by default; enabling `5m` or `1h` in the Guided Model Setup Wizard or Provider Editor), the RP pacing & cost trade-off (`5m` 1.25× write vs `1h` 2.0× write vs `0.1×` read), and verifying cache hits in the turn pill / Context Health modal.
2. **`Providers-Models-and-Embeddings.md`**: Document the `Prompt Cache (Claude)` setting on OpenRouter and opt-in generic OpenAI-Compatible gateways (e.g., LiteLLM), including the `"claude"` model-name substring requirement for custom gateway aliases.
3. **`Context-Sizing-and-Performance.md`**: Document how Phase 4 aligns explicit cloud breakpoints with Zone 1, Zone 2, and Zone 3 (leaving ephemeral Zone 4 uncached) and how to interpret cache read/write metrics in Context Health and Turn Model Popover.
4. **`Architecture-Context-Memory-and-State.md`**: Add a short architectural note documenting the 3 explicit KV breakpoints (`Zone 1`, `Zone 2`, `Zone 3` tail) vs ephemeral `Zone 4`.
