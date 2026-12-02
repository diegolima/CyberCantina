---
feature: prompt-cache-claude
target_version: 0.70.0
document_type: frd
status: completed
last_updated: 2026-12-02
---

# Feature Requirements Document (FRD)
## Claude Prompt Caching & Structured Output Resilience (OpenRouter & OpenAI-Compatible)

**Status:** Completed (`0.70.0`)  
**Worktree:** `.worktrees/prompt-cache-claude` (`feat/prompt-cache-claude`)  

---

## 1. Problem Statement

Prose-focused cloud users running Anthropic Claude models via OpenRouter or OpenAI-compatible gateways (e.g., LiteLLM, custom proxies) hit four concrete friction points today:

1. **No Anthropic `cache_control` breakpoints emitted:** Anthropic models do not perform automatic prefix caching without explicit `cache_control` markers on OpenRouter / OpenAI-compatible gateways. Every Phase 4 narrative turn re-bills full uncached input token rates for Zone 1 (static world/cast/protagonist), Zone 2 (sealed episodic history), and Zone 3 (verbatim recent turns).
2. **Naive root-level caching fails on CyberCantina's 4-Zone layout:** In `assemble_four_zone_messages` (`backend/app/engine/context/assembler.py`), `messages[-1]` is `zone4_msg`—an ephemeral wrapper carrying per-turn RAG recall, CARE state, arrivals, and the latest user message. On Turn *T+1*, that ephemeral wrapper is discarded and replaced in Zone 3 with plain `(filtered_user_msg, prose_text)`. Placing a single automatic breakpoint at the end of `messages` misses on every turn and incurs Anthropic's 1.25× (5m) or 2.0× (1h) cache-write surcharge with ~0% read hits.
3. **Zero prompt-cache telemetry:** `LlmCallTelemetry` (`backend/app/schemas/telemetry.py`) does not capture `cache_read_tokens` or `cache_creation_tokens`, hiding both explicit Claude cache performance and automatic server-side cache hits already occurring on OpenAI, DeepSeek, and Gemini.
4. **Structured output `response_format` 400 errors on Claude:** `OpenAICompatProvider.build_chat_payload` (`backend/app/providers/openai_compat.py`) and `OpenAiCompatAdapter.buildChatPayload` (`frontend/src/local/remoteProviderDriver.ts`) unconditionally send `response_format: {"type": "json_object"}` whenever `json_mode` or `json_schema` is set. Strict Claude routes on OpenRouter and Anthropic's OpenAI-compat endpoint reject `json_object` with HTTP 400.

---

## 2. Goals & Non-Goals

### Goals
1. **Provider-Level Prompt Cache TTL (`prompt_cache_ttl`):**
   - Store `prompt_cache_ttl: "off" | "5m" | "1h"` on the `Provider` record inside `providers.settings_json` (no SQLite DDL migration required), editable by the provider owner/admin who pays the API bill:
     - **`openrouter` & `openai_compat`:** Default to **`"off"`** (including existing persisted rows where the key is absent) so slow-paced RP players never hit unexpected 1.25×/2.0× cache-write surcharges by default. Configurable to `"off"`, `"5m"`, or `"1h"`.
     - **All other provider types** (`ollama`, `browser_ollama`, `webgpu`, `aihorde`, `nanogpt`): Always resolved as `"off"` and hidden from UI controls.
   - Surface the `Prompt Cache (Claude)` selector (`Off` / `5m` / `1h`, default `Off` on new providers) prominently in **both**:
     1. **`ProviderEditor`**, whenever `providerType` is `"openrouter"` or `"openai_compat"`.
     2. **Guided Model Setup Wizard (`WizardModelsStep`):** Inline directly beneath the Storyteller (Actor) model picker whenever the selected Actor source is `"openrouter"` or `"openai_compat"` AND the chosen Actor model matches `is_claude_model_id(actorModel)` (initialized to `"off"` for new providers, or `existing.prompt_cache_ttl` when reusing an existing provider so re-running the wizard never clobbers an existing setting), and summarize any active (`"5m"` / `"1h"`) TTL in `WizardReviewStep`.
2. **4-Zone-Aligned Explicit `cache_control` Breakpoints (Phase 4 Actor Prose Only):**
   - Emit explicit block-level `cache_control` breakpoints **only** on Phase 4 Actor Prose (`stream_chat` via `stream_phase4_prose`), leaving one-shot Clerk, Wizard, Routine Extraction, Chapter, and GM Talk calls untagged so they never incur wasted cache-write surcharges.
   - Align up to 3 explicit breakpoints to CyberCantina's stable KV boundaries (never tagging ephemeral `zone4_msg`):
     1. **Zone 1** (`messages[0]`, `system`): Static world rules, character sheets, and protagonist identity.
     2. **Zone 2** (`messages[1]`, `system`, when present): Sealed episodic summaries.
     3. **End of Zone 3** (`messages[-2]`, right before `zone4_msg`, when Zone 3 has at least one turn message): Append-only verbatim working-memory history.
   - Match Claude models by case-insensitive `"claude"` substring in the model ID (covering `anthropic/claude-*`, `claude-*`, `bedrock/anthropic.claude-*`, `vertex_ai/claude-*`) on both `openrouter` and opted-in `openai_compat`, with a tooltip note in `ProviderEditor` advising that custom proxy aliases should include `"claude"`.
   - Wire encoding: `"5m"` → `{"type": "ephemeral"}`; `"1h"` → `{"type": "ephemeral", "ttl": "1h"}`.
   - HTTP 400 retry safety net: if an upstream gateway rejects `cache_control` / `ttl` / content-block arrays with HTTP 400, unwrap `cache_control` blocks back to plain string `content` and retry.
3. **Minimal & Safe `response_format` Fix for Claude & OpenAI-Compat:**
   - Omit `response_format: {"type": "json_object"}` when the target model ID matches `"claude"` (relying on prompt schema instructions + `extract_json_object` + `complete_structured`'s schema-hint retry).
   - Add a universal HTTP 400 retry in both backend (`OpenAICompatProvider.next_bad_request_payload`) and browser driver (`remoteProviderDriver.ts`) that strips `response_format` if any OpenAI-compatible gateway rejects it.
4. **Prompt-Cache Telemetry & UI Visibility:**
   - Add `cache_read_tokens: int | None` and `cache_creation_tokens: int | None` to `LlmCallTelemetry` (and relay/frontend telemetry types), plus phase/turn read/write totals or rollups where needed.
   - Parse cache metrics from OpenRouter/OpenAI/DeepSeek/Gemini (`usage.prompt_tokens_details.cached_tokens`, `usage.cache_write_tokens` / `usage.prompt_tokens_details.cache_write_tokens`) and Anthropic-style (`usage.cache_read_input_tokens`, `usage.cache_creation_input_tokens`) across both streaming and non-streaming calls.
   - Surface cache metrics in:
     - **`TurnProseModelPill` popover:** Compact `"Prompt cache"` row shown when `cache_read_tokens > 0` or `cache_creation_tokens > 0` (e.g., `82% hit · 7.4k read` or `8.1k written`).
     - **`ContextHealthModal`:** Per-phase and per-call cache read/write breakdown.
5. **Server + Browser-Vault Parity:**
   - Support identical breakpoint injection, `response_format` handling, 400 retries, and cache telemetry parsing in both server-stored providers (`llm_client.py` / `openai_compat.py`) and browser-stored BYOK providers (`local_relay.py` / `remoteProviderDriver.ts`).

### Non-Goals
- **Native Anthropic provider (`provider_type: "anthropic"` / `/v1/messages`):** Deferred to a follow-up Phase 2 feature package; Phase 1 lays down the shared breakpoint & telemetry contracts Phase 2 will reuse.
- **NanoGPT explicit prompt caching:** Deferred until NanoGPT's OpenAI-compatible caching parameter contract (`prompt_caching` / `:caching`) is verified live.
- **Full `json_schema` `strict: true` schema sanitizer:** Deferred to Phase 2.
- **Explicit caching on GM Talk, Chapter streaming, or Clerk phases:** Explicitly excluded to avoid 1.25×/2.0× write surcharges on single-shot or turn-mutating prompts.

---

## 3. Core Architectural Invariants & Contracts

### 3.1 Provider Setting Contract (`prompt_cache_ttl`)
- `PromptCacheTtl = Literal["off", "5m", "1h"]`.
- Stored inside `providers.settings_json` under key `"prompt_cache_ttl"`.
- Normalization rule (`resolve_prompt_cache_ttl(provider_type, raw_value)`):
  - If `provider_type in ("openrouter", "openai_compat")`: valid opt-in values `"off" | "5m" | "1h"`, defaulting to **`"off"`** when missing/None/invalid.
  - Any other `provider_type`: always `"off"`.
- API visibility: `ProviderResponse.prompt_cache_ttl` is exposed to callers; `OllamaProviderSettings` (inside `ProviderCreatePayload.settings`) and `ProviderUpdatePayload` accept optional `prompt_cache_ttl`.

### 3.2 4-Zone Breakpoint Derivation Contract
- `assemble_four_zone_messages(...)` preserves its existing return type (`list[dict[str, str]]`) so every existing caller and test remains unaffected.
- A pure helper `compute_four_zone_cache_breakpoints(messages)` (`backend/app/engine/llm_client.py`) derives the sorted tuple of stable message indices eligible for `cache_control`:
  - Index `0` (`zone1_msg`) if `len(messages) >= 2` (or `>= 1` with non-empty content; in practice Phase 4 always has Zone 1 + Zone 4).
  - Index `1` if `len(messages) >= 3` and `messages[1]["role"] == "system"` (i.e., `zone2` is present).
  - Index `len(messages) - 2` (last Zone 3 turn message right before `zone4_msg` at `messages[-1]`) if that index is strictly greater than the last system message index and points to a non-empty `user`/`assistant` message.
- Ephemeral `messages[-1]` (`zone4_msg`) is **never** included in `cache_breakpoints`.
- Empty/whitespace-only message contents are skipped when transforming a message string into `[{"type": "text", "text": ..., "cache_control": ...}]` (Anthropic rejects `cache_control` on empty text blocks).
- Caller-owned `messages` lists are never mutated in place.

### 3.3 Model Matching & Wire Injection Contract
- `is_claude_model_id(model_id: str) -> bool`: returns `True` iff `"claude"` appears in `(model_id or "").lower()`.
- Explicit `cache_control` injection triggers if and only if ALL of:
  1. `provider_type in ("openrouter", "openai_compat")`
  2. `prompt_cache_ttl in ("5m", "1h")`
  3. `is_claude_model_id(model)` is `True`
  4. `cache_breakpoints` is non-empty (supplied only by Phase 4 prose streaming).
- Wire block format:
  - `"5m"` → `{"type": "ephemeral"}`
  - `"1h"` → `{"type": "ephemeral", "ttl": "1h"}`
  - Message `content` becomes `[{"type": "text", "text": original_text, "cache_control": cc_obj}]`.

### 3.4 Telemetry Accounting & Clamping Invariants
- `LlmCallTelemetry` gains:
  - `cache_read_tokens: int | None = Field(default=None, ge=0)`
  - `cache_creation_tokens: int | None = Field(default=None, ge=0)`
- Usage extraction handles booleans safely (`isinstance(val, bool)` rejected) and checks:
  - Read tokens: `usage.prompt_tokens_details.cached_tokens` → `usage.cache_read_input_tokens` → `usage.cached_tokens`.
  - Write/creation tokens: `usage.cache_creation_input_tokens` → `usage.cache_write_tokens` → `usage.prompt_tokens_details.cache_write_tokens`.
- Cache hit percentage helper in frontend (`computeCacheHitPct(promptTokens, cacheReadTokens)`):
  - Denominator uses `Math.max(promptTokens, cacheReadTokens)` so hit rate is safely bounded in `[0, 100]` even across providers with differing `prompt_tokens` inclusion conventions, and returns `null` when `cacheReadTokens <= 0` or denominator `<= 0`.
