---
feature: reasoning-effort-controls
target_version: 0.119.0
document_type: frd
status: completed
last_updated: 2026-12-10
---

# Feature Requirements Document (FRD)
## Per-Role Reasoning Effort Controls, Smart-Fast Auto & Thinking Telemetry

**Status:** Completed (`0.119.0`)  
**Scope:**
- **Backend:**
  - `backend/app/providers/reasoning.py` *(new zero-upward-import leaf module)*
  - `backend/app/config.py`, `backend/app/dependencies.py`, `backend/app/providers/settings_service.py`
  - `backend/app/db/schema.sql`, `backend/app/db/migrations/legacy_columns.py`, `backend/app/db/subrepos/user_model_settings.py`
  - `backend/app/schemas/{auth,telemetry}.py`, `backend/app/routers/settings.py`
  - `backend/app/providers/{openai_compat,capability_cache,local_relay}.py`
  - `backend/app/engine/model_router.py`, `backend/app/engine/llm_client.py`, `backend/app/engine/telemetry.py`
  - `backend/app/engine/llm/{transport_openai,transport_ollama,transport_relay,telemetry_and_cache}.py`
  - `backend/app/engine/phase1_pre/analysis.py`, `backend/app/engine/cognition/runner.py`
  - `backend/app/engine/workspace_gm/{config_registry,config_proposal_common,config_proposal_user,config_proposal_admin}.py`
- **Frontend:**
  - `frontend/src/types/{providers,auth,telemetry}.ts`
  - `frontend/src/utils/{reasoningEffort,profilePreferences}.ts`
  - `frontend/src/local/{types,reasoningFallback,remoteCapabilityCache,remoteProviderDriver,ollamaDriver}.ts`
  - `frontend/src/providers/LocalRelayContext.tsx`
  - `frontend/src/components/models/{ReasoningEffortControl,ModelDeck,modelPickerLogic}.tsx` *(plus `.ts` for `modelPickerLogic.ts`)*
  - `frontend/src/components/auth/{AdminModelsTab,ProfilePreferencesTab,ProfileBehaviorCards,ChapterModelOverrideControl,RoutingRuleEditorModal}.tsx`
  - `frontend/src/components/chat/{ContextHealthModal,proseTelemetryHelpers}.tsx` *(plus `.ts` for `proseTelemetryHelpers.ts`)*
  - `frontend/src/components/world/mechanics/mechanicsCatalog.ts`
  - `frontend/src/styles/` *(matching domain stylesheet partial)*

---

## 1. Problem Statement

Today, CyberCantina has **no user-facing reasoning toggles or effort controls**. Reasoning suppression is a hardcoded internal boolean (`disable_reasoning: bool`) scattered across call sites:
- `disable_reasoning=True` on Phase 4 Prose, Chapter Novelization, GM Talk, Workspace Neuromancer, and `complete_with_tools()`.
- `disable_reasoning=False` on `complete_structured()` (Phase 1 Pre-Turn, Phase 3 Cognition, Phase 5 World Clerk / Character Agents / Episodic Compaction, Spatial Improviser, Wizards).
- `transport_ollama.py` hardcodes `"think": False` on all non-tool completions and streaming calls, giving users no way to enable thinking on local reasoning models (e.g., Qwen3, DeepSeek-R1, GPT-OSS).

This causes two concrete problems observed in live campaigns (e.g., *"Secrets of St. Jude's Academy"*, Turn 24):
1. **Unexpected Token Exhaustion & Phase 1 Truncation:** When the Clerk mirrors a reasoning-capable model (`moonshotai/kimi-k3` via OpenRouter with `clerk_mirrors_actor: true`), Phase 1 Pre-Turn Analysis runs `complete_structured()` with `disable_reasoning=False` and a `2048` `max_tokens` floor. The model spends ~1,800–2,048 tokens on hidden reasoning before writing a ~200-token JSON object, hitting `finish_reason="length"` (`critical` Context Health status).
2. **No Per-Role Effort Tuning or Thinking Cost Visibility:** Users cannot choose `"off"` vs. `"minimal" | "low" | "medium" | "high"` per role (Actor, Clerk, Chapter, Routing Rules, GM Talk), cannot enable thinking on Ollama models, and cannot see `reasoning_tokens` in Context Health even when providers report them.

---

## 2. Goals & Non-Goals

### Goals
1. **Per-Role `reasoning_effort` Controls (`auto | off | minimal | low | medium | high`):** Add `reasoning_effort` to `ModelProfile` (Actor, Clerk, Chapter Actor, and Model Routing rules) and `gm_reasoning_effort` to GM Talk / Workspace Neuromancer settings, defaulting to `"auto"`.
2. **Independent Clerk Effort Under `clerk_mirrors_actor`:** When `clerk_mirrors_actor` is enabled (or when routing rules derive Clerk from Actor), Clerk preserves its own `reasoning_effort` rather than inheriting Actor's setting.
3. **Smart-Fast `auto` Default & Explicit Override Semantics:**
   - On cloud / OpenAI-compatible providers under `"auto"`, suppress reasoning (`"off"`) on latency-sensitive / structured extraction calls that don't benefit from deep thinking (**Phase 1 Pre-Turn Analysis**, **Phase 4 Prose**, **Chapter Novelizer**, **GM Talk**, **Workspace Neuromancer**, and tool calls), while leaving provider default untouched on **Phase 3 Cognition**, **Phase 5 Clerk / Agents / Compaction / Spatial Improviser**, and **Wizards**.
   - On Ollama under `"auto"`, stay fast (`"think": False`, preserving current behavior).
   - When a user selects an explicit value (`"off" | "minimal" | "low" | "medium" | "high"`), apply it uniformly to every call executed by that role.
4. **Adaptive Structured `max_tokens` Headroom:** Keep the `2048` floor in `complete_structured()` when reasoning is suppressed (`"off"`), and raise it to `4096` (retry floor `6144`) whenever reasoning is active or left at provider default (`None` / `"minimal"` / `"low"` / `"medium"` / `"high"`).
5. **Full 7-Provider Wire Parity & Capability-Safe Caching:** Wire backend and browser-local transports (`openrouter`, `nanogpt`, `openai_compat`, `aihorde`, `ollama`, `browser_ollama`, and `local_relay`), clamp explicit efforts to `reasoning_supported_efforts` when reported, and prevent cross-effort poisoning in `TransportCapabilityCache` / `remoteCapabilityCache.ts`.
6. **Hidden CoT + `reasoning_tokens` Telemetry in Context Health:** Keep internal chain-of-thought hidden from prose/chat (`exclude: true` + existing tag stripping, never leaking into tool outputs or streaming deltas), extract/estimate `reasoning_tokens`, and display thinking token counts in Context Health.
7. **Workspace Neuromancer & Documentation Parity:** Expose the new settings in Workspace Neuromancer config inspection/proposals, update `mechanicsCatalog.ts`, and document planned `../cybercantina-wiki` updates.

### Non-Goals
- Rendering raw model `<think>` / `reasoning_content` transcripts in chat cards or the Turn Inspector.
- Per-turn or per-campaign reasoning effort overrides.
- Exposing an `xhigh` UI tier (kept out of the 6-value enum; `reasoning_supported_efforts` still accepts it during clamping).
- Modifying Prose Sampler presets (`Default` / `Balanced` / `Anti-Cliché` / `Grounded`).

---

## 3. Canonical Data Model & Persistence

### 3.1 Leaf Contract (`backend/app/providers/reasoning.py`)
Placed in a zero-upward-import leaf module alongside `backend/app/providers/samplers.py` to satisfy `backend/tach.toml`:
```python
ReasoningEffort = Literal["auto", "off", "minimal", "low", "medium", "high"]
ExplicitReasoningEffort = Literal["off", "minimal", "low", "medium", "high"]
```
Helpers exported by `reasoning.py`:
- `REASONING_EFFORT_VALUES: tuple[ReasoningEffort, ...] = ("auto", "off", "minimal", "low", "medium", "high")`
- `normalize_reasoning_effort(raw: Any) -> ReasoningEffort` *(falls back to `"auto"` on unknown/legacy strings)*
- `resolve_effective_reasoning_effort(profile_effort: ReasoningEffort, *, default_suppress: bool, is_ollama: bool) -> ExplicitReasoningEffort | None`
- `clamp_effort_to_supported(effort: Literal["minimal", "low", "medium", "high"], supported_efforts: Sequence[str] | None) -> str`
- `map_ollama_think_value(effective_effort: ExplicitReasoningEffort | None) -> bool | str | None`

### 3.2 `ModelProfile` & Clerk Mirroring (`backend/app/config.py`, `dependencies.py`, `model_router.py`)
- Add to `ModelProfile`:
  ```python
  reasoning_effort: ReasoningEffort = Field(
      default="auto",
      description="Reasoning/thinking effort policy ('auto', 'off', 'minimal', 'low', 'medium', 'high').",
  )
  ```
- `_resolve_effective_clerk_profile` (`backend/app/dependencies.py`): when `mirror=True`, keep `clerk_src.reasoning_effort` (do **not** overwrite it with `actor.reasoning_effort`).
- `_derive_clerk_from_actor` (`backend/app/engine/model_router.py`): explicitly pass `"reasoning_effort": default_clerk.reasoning_effort` in `actor_profile.model_copy(update={...})` so routing rules that derive Clerk from Actor never leak Actor's `reasoning_effort` onto Clerk.
- `resolve_chapter_profile` (`backend/app/dependencies.py`): inherits `chapter_actor_profile.reasoning_effort` (or `eff.actor.reasoning_effort` when no dedicated chapter profile is set).

### 3.3 GM Talk & Workspace Neuromancer (`gm_reasoning_effort`)
- `AppSettings` (`backend/app/config.py`): `gm_reasoning_effort: ReasoningEffort = Field(default="auto", ...)`.
- SQLite `user_model_settings`:
  - `backend/app/db/schema.sql`: add `gm_reasoning_effort TEXT NULL`.
  - `backend/app/db/migrations/legacy_columns.py`: add `("gm_reasoning_effort", "TEXT NULL")` to idempotent column migrations.
  - `backend/app/db/subrepos/user_model_settings.py`: read/write `gm_reasoning_effort` with validation/normalization to `ReasoningEffort | None`.
- `EffectiveModels` (`backend/app/dependencies.py`): add `gm_reasoning_effort: ReasoningEffort = "auto"` (with default `"auto"` so direct test constructors keep working).
- `resolve_gm_profile(eff: EffectiveModels)` (`backend/app/dependencies.py`): single choke point for Campaign GM Talk and Workspace Neuromancer — include `"reasoning_effort": eff.gm_reasoning_effort` in `base.model_copy(update={...})`.
- `UserModelSettingsUpdate` & `ModelSettingsResponse` (`backend/app/schemas/auth.py`), `backend/app/routers/settings.py`, and `backend/app/providers/settings_service.py`: expose `gm_reasoning_effort` (update), plus the 3-field response contract matching `gm_temperature` / `gm_max_tokens`:
  - `default_gm_reasoning_effort: ReasoningEffort = "auto"`
  - `user_gm_reasoning_effort: ReasoningEffort | None = None`
  - `effective_gm_reasoning_effort: ReasoningEffort = "auto"`

---

## 4. Resolution & Pipeline Matrix

### 4.1 Resolution Algorithm (`resolve_effective_reasoning_effort`)
```python
def resolve_effective_reasoning_effort(
    profile_effort: ReasoningEffort,
    *,
    default_suppress: bool,
    is_ollama: bool,
) -> ExplicitReasoningEffort | None:
    if profile_effort != "auto":
        return profile_effort
    if is_ollama:
        return "off"
    return "off" if default_suppress else None
```
- When `profile_effort != "auto"`, the explicit effort applies to **all** calls made with that `ModelProfile` (e.g., an explicit effort on Actor applies to both Phase 3 Cognition when not delegated to Clerk and Phase 4 Prose; `"auto"` uses the Smart-fast split).

### 4.2 Call-Site `default_suppress` (`disable_reasoning`) Matrix
| Call Site | Role Profile Used | `default_suppress` | Effective under `"auto"` (Cloud) | Effective under `"auto"` (Ollama) |
|---|---|---|---|---|
| **Phase 1 Pre-Turn Analysis** (`phase1_pre/analysis.py`) | Clerk | `True` *(changed from `False`)* | `"off"` | `"off"` |
| **Phase 3 Cognition** (`engine/cognition/runner.py`) | Actor (or Clerk if delegated) | `False` | `None` (provider default) | `"off"` |
| **Phase 4 Prose** (`phase4_prose.py`) | Actor | `True` | `"off"` | `"off"` |
| **Phase 5 World Clerk / Agents / Compaction / Spatial Improviser / Memories** | Clerk | `False` | `None` (provider default) | `"off"` |
| **Chapter Novelizer** (`chapter_novelizer.py`) | Chapter Actor (or Actor) | `True` | `"off"` | `"off"` |
| **Campaign GM Talk / Workspace Neuromancer / Tool Loops** | GM (`resolve_gm_profile`) | `True` | `"off"` | `"off"` |
| **Character / World Wizards** | Clerk | `False` | `None` (provider default) | `"off"` |

Backward compatibility:
- `LLMClient.complete_text`, `complete_with_tools`, and `stream_chat` retain their `disable_reasoning: bool` parameter names.
- `LLMClient.complete_structured` adds `disable_reasoning: bool = False`, and `phase1_pre/analysis.py` checks `inspect.signature(active_llm.complete_structured)` before passing `disable_reasoning=True` so narrow test fakes remain compatible.

### 4.3 Adaptive Structured `max_tokens` Floor (`LLMClient.complete_structured`)
- Compute a zero-I/O Ollama profile hint `_is_ollama_profile_hint(active_profile)` (returns `True` if `resolved.provider_type in ("ollama", "browser_ollama")`, `False` if `resolved` is any OpenAI-compat/cloud type; when `resolved is None`, returns `False` if `provider_id` is non-empty or `base_url` is non-loopback-default `localhost:11434`, else `True`).
- Resolve `effective_effort = resolve_effective_reasoning_effort(getattr(active_profile, "reasoning_effort", "auto"), default_suppress=disable_reasoning, is_ollama=_is_ollama_profile_hint(active_profile))`.
- Initial floor:
  - If `effective_effort == "off"`: `effective_max_tokens = max(max_tokens or active_profile.max_tokens, 2048)`.
  - Otherwise (`None` or `"minimal" | "low" | "medium" | "high"`): `effective_max_tokens = max(max_tokens or active_profile.max_tokens, 4096)`.
- Retry floor (on JSON parse / schema validation failure):
  - `retry_floor = 4096 if effective_effort == "off" else 6144`
  - `retry_max_tokens = max(effective_max_tokens, retry_floor)`
- Pass `disable_reasoning=disable_reasoning` through `complete_structured()` to both initial and retry `self.complete_text(...)` calls.

---

## 5. Provider Wire Mapping & Resilience

### 5.1 OpenRouter & NanoGPT (`openai_compat.py` + `reasoningFallback.ts` + `remoteProviderDriver.ts`)
- `effective_effort is None`: omit `"reasoning"` key.
- `effective_effort == "off"`: preserve existing `select_initial_disable_reasoning_payload(supported_efforts)` ladder (`{"effort": "none"}` → `{"effort": "minimal", "exclude": True}` → `{"effort": "low", "exclude": True}` → `{"exclude": True}` → omit).
- `effective_effort in ("minimal", "low", "medium", "high")`:
  - If `supported_efforts` is non-empty, clamp to nearest supported tier via `clamp_effort_to_supported(effective_effort, supported_efforts)` (deterministic nearest match in canonical order `["minimal", "low", "medium", "high", "xhigh"]`; on tie, prefer the lower tier).
  - Send `"reasoning": {"effort": target_effort, "exclude": True}`.
- HTTP 400/422 step-down (`next_bad_request_payload` / `nextReasoningFallbackPayload`), matching error markers `("reasoning", "effort", "thinking", "exclude")`:
  - Pass `is_suppress_mode: bool = True` (default `True` for backward-compatible unit tests):
  - When `is_suppress_mode=True` (`"off"`): keep existing suppression ladder (`none` → `minimal`+`exclude` → `low`+`exclude` → `exclude` → omit).
  - When `is_suppress_mode=False` (explicit `"minimal" | "low" | "medium" | "high"`): if `"exclude"` is present with `"effort"` on `payload["reasoning"]`, retry dropping `"exclude"` (`{"effort": tier}`); on subsequent reasoning 400, omit `"reasoning"` (never silently downgrade `"minimal"` → `"low"` → `{"exclude": True}`).

### 5.2 Generic OpenAI-Compat & AI Horde (`openai_compat.py` + `reasoningFallback.ts` + `remoteProviderDriver.ts`)
- `effective_effort is None`: omit `"reasoning_effort"`.
- `effective_effort == "off"`:
  - AI Horde: send `"reasoning_effort": "none"` (strip on 400).
  - Generic `openai_compat`: send `"reasoning_effort": "none"` **only** when `"reasoning_effort"` is present in `supported_parameters` (so llama.cpp / vLLM / LM Studio endpoints that do not advertise it suffer zero wasted 400 round-trips); otherwise omit.
- `effective_effort in ("minimal", "low", "medium", "high")`: send `"reasoning_effort": effective_effort` (strip on HTTP 400/422 in base `OpenAICompatProvider.next_bad_request_payload` / `OpenAiCompatAdapter.nextBadRequestPayload`).

### 5.3 Ollama (`transport_ollama.py` + `ollamaDriver.ts`)
- `effective_effort == "off"`: send `"think": False`; on HTTP 400 strip `"think"`.
- `effective_effort in ("minimal", "low", "medium", "high")`:
  - Map `"minimal"` → `"low"`, `"low"` → `"low"`, `"medium"` → `"medium"`, `"high"` → `"high"` via `map_ollama_think_value`.
  - Send `"think": mapped_effort`.
  - On HTTP 400 (boolean-only thinking models such as Qwen3 / DeepSeek-R1): retry once with `"think": True`.
  - On second HTTP 400 (non-thinking model): retry omitting `"think"`.
- `effective_effort is None`: omit `"think"`.
- **CoT Isolation Rules (Consistent Across Transports):**
  - Streaming (`stream_chat_ollama`, `stream_chat_openai`, `stream_chat_relay`, `ollamaDriver.ts`, `remoteProviderDriver.ts`) NEVER emits `message.thinking`, `reasoning_content`, or `reasoning` as streamed deltas.
  - Tool calls (`complete_with_tools_openai`, `complete_with_tools_relay`, `try_complete_with_tools_ollama`) NEVER promote `reasoning_content` / `reasoning` / `message.thinking` into `LlmToolCompletionResult.content` (keep strictly in `.thinking`).
  - Non-streaming completions preserve existing empty-content JSON salvage (`if (json_mode or json_schema) and not content and "{" in thinking_text`) solely for structured JSON extraction; plain non-JSON completions never fall back to raw thinking text.

### 5.4 Browser-Local Relay (`local_relay.py` + `transport_relay.py` + `LocalRelayContext.tsx` + `frontend/src/local/types.ts`)
- Add optional `reasoning_effort?: ExplicitReasoningEffort | null` and `supported_parameters?: string[]` to `RelayLlmRequest.options` alongside existing `disable_reasoning?: boolean`.
- `remoteProviderDriver.ts` and `ollamaDriver.ts` resolve effective reasoning from `"reasoning_effort" in req.options ? req.options.reasoning_effort ?? null : (req.options.disable_reasoning ? "off" : null)` so legacy callers and tests using `disable_reasoning` continue working unchanged.

### 5.5 Capability Cache Isolation (`capability_cache.py` + `remoteCapabilityCache.ts`)
- Keep `reasoning_mode` (the `"off"` step-down ladder) isolated strictly to calls where `effective_effort == "off"`.
- Add `reasoning_param_unsupported: bool = False` (set when a provider rejects `"reasoning"` / `"reasoning_effort"` entirely and only succeeds after omitting it) so an `"off"` step-down to `"low"` never caps or corrupts an explicit `"high"` request on the same `(provider_scope, root_url, model)` cache key.

---

## 6. Telemetry & Context Health

### 6.1 Backend Schema & Extraction (`schemas/telemetry.py`, `telemetry_and_cache.py`, `telemetry.py`, `local_relay.py`)
- Add `reasoning_tokens: int | None = Field(default=None, ge=0)` to `LlmCallTelemetry`.
- Add `total_reasoning_tokens: int = Field(default=0, ge=0)` to `PhaseTelemetrySummary` and `TurnTelemetry` (defaulting to `0` so historical persisted snapshots deserialize cleanly).
- `extract_reasoning_token_usage(usage)` in `telemetry_and_cache.py`: extract from `usage.completion_tokens_details.reasoning_tokens`, `usage.output_tokens_details.reasoning_tokens`, or `usage.reasoning_tokens`.
- For Ollama (`/api/chat` in `transport_ollama.py` and `ollamaDriver.ts`): accumulate `message.thinking` character count across response/stream chunks and record estimated `reasoning_tokens` (`max(1, len(thinking_text) // 4)` when non-empty) without emitting the thinking text.
- Forward `reasoning_tokens` through `extractOpenAiUsage` / `extractOllamaUsage` -> `LocalRelayContext.tsx` (`llm.done` / `llm.stream.done` frames) -> `local_relay.py` (`RelayCompletionResult` / `RelayStreamUsage`) -> `transport_relay.py` -> `_record_llm_telemetry`.

### 6.2 Context Health UI (`frontend/src/types/telemetry.ts`, `proseTelemetryHelpers.ts`, `ContextHealthModal.tsx`)
- Add `reasoning_tokens?: number | null` on `LlmCallTelemetry` and `total_reasoning_tokens?: number` on `PhaseTelemetrySummary` and `TurnTelemetry`.
- Add `formatOutputTokensWithReasoning(...)` and `computePhaseReasoningTotals(...)` / `computeTurnReasoningTotals(...)` to `proseTelemetryHelpers.ts` (avoiding LOC growth in `ContextHealthModal.tsx`), displaying `(X thinking)` next to output token counts per call and in phase/turn summaries whenever `reasoning_tokens > 0`.

---

## 7. UI & Workspace Neuromancer

### 7.1 Frontend Helper & Control (`frontend/src/utils/reasoningEffort.ts`, `ReasoningEffortControl.tsx`)
- Pure helper `reasoningEffort.ts`:
  - Option metadata (`auto`, `off`, `minimal`, `low`, `medium`, `high`) with concise labels (`Auto`, `Off`, `Min`, `Low`, `Med`, `High`) and descriptions.
  - Capability helper `getReasoningTierSupport(effort, supportedEfforts)`: marks `auto` and `off` always selectable; when `supportedEfforts` is non-empty, marks unsupported explicit tiers disabled with a caption explaining nearest supported mapping.
  - Helper `shouldShowLowMaxTokensReasoningHint(effort, maxTokens)` returning true when explicit reasoning (`minimal`/`low`/`medium`/`high`) is paired with `maxTokens < 1536`.
- Add `resolveModelReasoningEfforts(provider, live, model)` to `frontend/src/components/models/modelPickerLogic.ts`.
- Component `ReasoningEffortControl.tsx`: compact segmented selector + contextual caption mounted inside:
  - `ModelDeck.tsx` (Actor and Clerk Advanced Parameters drawers; when `clerkMirrorsActor` is checked, Clerk's Reasoning control remains enabled and resolves `reasoning_supported_efforts` from `actorSelection`!).
  - `ChapterModelOverrideControl.tsx` (Chapter Novelization Actor advanced controls).
  - `RoutingRuleEditorModal.tsx` (Actor and optional Clerk advanced drawers).
  - GM Talk / Neuromancer section in `ProfileBehaviorCards.tsx` (wired via `ProfilePreferencesTab.tsx` + `profilePreferences.ts` for `gm_reasoning_effort`, resolving `reasoning_supported_efforts` from the effective GM model: Clerk when `gmModelRole === "clerk" && !clerkMirrorsActor`, else Actor).
- Surface `· Reasoning: <Label>` in the collapsed Advanced Parameters summary (`ModelDeck.tsx` `actorSummary` / `clerkSummary`, and `AdminModelsTab.tsx` / `RoutingRuleEditorModal.tsx` summaries where applicable) whenever `reasoning_effort !== "auto"`.

### 7.2 Workspace Neuromancer (`config_registry.py`, `config_proposal_{common,user,admin}.py`)
- Expose `actor_profile.reasoning_effort`, `clerk_profile.reasoning_effort`, `chapter_actor_profile.reasoning_effort`, and `gm_reasoning_effort` in `config_registry.py` (admin & user config inspection).
- Validate and apply `"auto" | "off" | "minimal" | "low" | "medium" | "high"` updates via `config_proposal_user.py` and `config_proposal_admin.py` (respecting `allow_user_model_overrides` and `CONFIG_BLOCKLIST_FIELDS`).

### 7.3 Documentation
- Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (Context Health section) to explain `reasoning_tokens` telemetry and Smart-fast Auto reasoning behavior.
- Update sibling `../cybercantina-wiki` pages at merge time (tracked in `PLAN.md`).
