---
feature: reasoning-effort-controls
target_version: 0.119.0
document_type: plan
status: completed
last_updated: 2026-12-10
---

# Implementation Plan
## Per-Role Reasoning Effort Controls (`0.119.0`)

---

## Phase 1 — Leaf Reasoning Contract, Config, DB Migration & Settings API
- [x] Create zero-upward-import leaf module `backend/app/providers/reasoning.py` exporting `ReasoningEffort`, `ExplicitReasoningEffort`, `REASONING_EFFORT_VALUES`, `normalize_reasoning_effort`, `resolve_effective_reasoning_effort`, `clamp_effort_to_supported`, and `map_ollama_think_value`.
- [x] Add `reasoning_effort: ReasoningEffort = "auto"` to `ModelProfile` and `gm_reasoning_effort: ReasoningEffort = "auto"` to `AppSettings` in `backend/app/config.py`.
- [x] Add `gm_reasoning_effort TEXT NULL` to `backend/app/db/schema.sql`, `backend/app/db/migrations/legacy_columns.py`, and `backend/app/db/subrepos/user_model_settings.py` (normalizing legacy/unknown values to `"auto"` on read).
- [x] Update `backend/app/dependencies.py` (keeping `<= 848` LOC by extracting any needed helper to `backend/app/providers/settings_service.py`):
  - [x] Add `gm_reasoning_effort: ReasoningEffort = "auto"` (with default `"auto"`) to `EffectiveModels` so direct test constructors keep passing.
  - [x] Preserve `clerk_src.reasoning_effort` inside `_resolve_effective_clerk_profile` when `mirror=True`.
  - [x] Update `resolve_gm_profile(eff)` to inject `"reasoning_effort": eff.gm_reasoning_effort` (single choke point for Campaign GM Talk and Workspace Neuromancer).
- [x] Update `backend/app/engine/model_router.py:_derive_clerk_from_actor` to pass `"reasoning_effort": default_clerk.reasoning_effort` so routing rules deriving Clerk from Actor never leak Actor's `reasoning_effort`.
- [x] Expose `gm_reasoning_effort` in `backend/app/schemas/auth.py` (`UserModelSettingsPayload.gm_reasoning_effort`, plus `default_gm_reasoning_effort`, `user_gm_reasoning_effort`, `effective_gm_reasoning_effort` on `ProfileModelSettingsResponse`), `backend/app/routers/settings.py`, and `backend/app/providers/settings_service.py`.

## Phase 2 — LLM Client, Adaptive Structured Floor, Provider Adapters & Capability Cache
- [x] Update `backend/app/engine/phase1_pre/analysis.py:_invoke_phase1_llm_or_heuristic` to inspect `inspect.signature(active_llm.complete_structured)` before passing `disable_reasoning=True` (activating Smart-fast Auto suppression on Phase 1 while preserving narrow test fake compatibility).
- [x] Update `backend/app/engine/llm_client.py`:
  - [x] Add `disable_reasoning: bool = False` to `complete_structured()` and forward it to both initial and retry `complete_text()` calls.
  - [x] Add zero-I/O `_is_ollama_profile_hint(active_profile)` and compute adaptive `complete_structured()` `max_tokens` floors (`2048` / retry `4096` when effective effort is `"off"`, `4096` / retry `6144` when `None` or `"minimal"|"low"|"medium"|"high"`).
  - [x] Resolve `effective_effort` via `resolve_effective_reasoning_effort(...)` inside `complete_text`, `complete_with_tools`, and `stream_chat` while preserving `disable_reasoning: bool` public signatures.
- [x] Update `backend/app/providers/openai_compat.py` and `backend/app/engine/llm/transport_openai.py` (keeping `transport_openai.py <= 800` LOC):
  - [x] Extend `OpenAICompatProvider.build_chat_payload` with optional `reasoning_effort: ExplicitReasoningEffort | None = None` and `supported_parameters: Sequence[str] | None = None` (preserving `disable_reasoning: bool = False`).
  - [x] OpenRouter / NanoGPT (`_ReasoningObjectOpenAICompatProvider`): support `"off"` suppression ladder (`select_initial_disable_reasoning_payload`), explicit-effort nearest-tier clamping (`clamp_effort_to_supported`) with `{"effort": tier, "exclude": True}`, and `is_suppress_mode: bool = True` in `next_bad_request_payload` matching `("reasoning", "effort", "thinking", "exclude")` (suppress ladder vs. strip `"exclude"` -> omit for explicit efforts).
  - [x] Generic `OpenAICompatProvider` & `AIHordeProvider`: send `"reasoning_effort": "none"` on `"off"` only when `"reasoning_effort"` is in `supported_parameters` (or on AI Horde); send `"reasoning_effort": effective_effort` for explicit efforts; strip `"reasoning_effort"` on 400/422 in base `OpenAICompatProvider.next_bad_request_payload` (after fail-fast guards).
  - [x] Update `complete_with_tools_openai` so `reasoning_content` / `reasoning` stays in `LlmToolCompletionResult.thinking` and never leaks into `content`.
- [x] Update `backend/app/engine/llm/transport_ollama.py` (completion, tool calls, and streaming):
  - [x] Pass `effective_effort` and wire `map_ollama_think_value(effective_effort)`.
  - [x] Implement 2-stage 400 fallback for string efforts (`"low"|"medium"|"high"` -> `True` -> omit `"think"`).
  - [x] Keep `message.thinking` strictly out of streaming deltas and plain completions (preserving `{"` JSON salvage solely for `json_mode or json_schema is not None`).
- [x] Update `backend/app/providers/capability_cache.py` so `reasoning_mode` step-downs apply and record **only** when `effective_effort == "off"`, and track `reasoning_param_unsupported: bool = False` separately to prevent cross-effort poisoning.
- [x] Update `backend/app/providers/local_relay.py` and `backend/app/engine/llm/transport_relay.py` to forward `reasoning_effort` and `supported_parameters` alongside `disable_reasoning` (restricting `thinking` JSON salvage to `json_mode or json_schema is not None`).

## Phase 3 — Reasoning Token Telemetry & Context Health Extraction
- [x] Add `reasoning_tokens: int | None = Field(default=None, ge=0)` to `LlmCallTelemetry` and `total_reasoning_tokens: int = Field(default=0, ge=0)` to `PhaseTelemetrySummary` and `TurnTelemetry` in `backend/app/schemas/telemetry.py`.
- [x] Add `extract_reasoning_token_usage(usage)` in `backend/app/engine/llm/telemetry_and_cache.py` and pass `reasoning_tokens` into `_record_llm_telemetry` from:
  - [x] `transport_openai.py` (non-streaming and SSE stream `chunk_usage`, including `completion_tokens_details.reasoning_tokens`, `output_tokens_details.reasoning_tokens`, `reasoning_tokens`).
  - [x] `transport_ollama.py` (accumulating `message.thinking` text length across non-streaming and NDJSON stream chunks and estimating `max(1, len // 4)`).
  - [x] `local_relay.py` (`RelayCompletionResult`, `RelayStreamUsage`, `handle_message`) and `transport_relay.py`.
- [x] Aggregate `total_reasoning_tokens` per phase and per turn in `backend/app/engine/telemetry.py`.

## Phase 4 — Workspace Neuromancer Config Registry & Proposals
- [x] Register `actor_profile.reasoning_effort`, `clerk_profile.reasoning_effort`, `chapter_actor_profile.reasoning_effort`, and `gm_reasoning_effort` in `backend/app/engine/workspace_gm/config_registry.py`.
- [x] Add validation and apply support for `reasoning_effort` and `gm_reasoning_effort` in `backend/app/engine/workspace_gm/config_proposal_{common,user,admin}.py`.

## Phase 5 — Frontend Types, Browser-Local Drivers & Capability Cache
- [x] Update `frontend/src/types/{providers,auth,telemetry}.ts` with `ReasoningEffort`, `ExplicitReasoningEffort`, `ModelProfile.reasoning_effort`, 3-field `gm_reasoning_effort` settings (`ProfileModelSettingsResponse` / `UserModelSettingsPayload` / `ProfileModelDraft`), and `reasoning_tokens` / `total_reasoning_tokens`.
- [x] Create `frontend/src/utils/reasoningEffort.ts` (option metadata, `getReasoningTierSupport`, `clampEffortToSupported`, `shouldShowLowMaxTokensReasoningHint`) and update `frontend/src/utils/profilePreferences.ts` for `gm_reasoning_effort`.
- [x] Update `frontend/src/local/types.ts`, `frontend/src/local/reasoningFallback.ts`, `frontend/src/local/remoteCapabilityCache.ts`, `frontend/src/local/remoteProviderDriver.ts` (keeping `remoteProviderDriver.ts <= 1463` LOC by placing helpers in `reasoningFallback.ts`), `frontend/src/local/ollamaDriver.ts`, and `frontend/src/providers/LocalRelayContext.tsx`:
  - [x] Full wire parity (`reasoning_effort` with `disable_reasoning` fallback, OpenRouter/NanoGPT explicit-effort clamping + `isSuppressMode` 400 fallback with `"exclude"` marker, generic `openai_compat` conditional `none` + base `reasoning_effort` 400 stripping, Ollama 2-stage `"think"` fallback).
  - [x] Cross-effort isolation (`reasoningParamUnsupported`) in `remoteCapabilityCache.ts`.
  - [x] `reasoning_tokens` extraction/estimation in `remoteProviderDriver.ts` / `reasoningFallback.ts`, `ollamaDriver.ts`, and `LocalRelayContext.tsx` `llm.done` frames (with zero `message.thinking` leakage).

## Phase 6 — Frontend Settings UI & Context Health UI
- [x] Add `resolveModelReasoningEfforts(provider, live, model)` in `frontend/src/components/models/modelPickerLogic.ts`.
- [x] Create `frontend/src/components/models/ReasoningEffortControl.tsx` (compact segmented `Auto | Off | Min | Low | Med | High` control, capability disabling via `reasoning_supported_efforts`, and low `max_tokens` hint).
- [x] Mount `ReasoningEffortControl`:
  - [x] `ModelDeck.tsx` (Actor and Clerk Advanced Parameters drawers; Clerk remains enabled under `clerkMirrorsActor` and resolves `reasoning_supported_efforts` from `actorSelection`; surface `· Reasoning: <Label>` in `actorSummary` / `clerkSummary` when non-`Auto`).
  - [x] `ChapterModelOverrideControl.tsx` (Chapter Novelization Actor controls, forwarding `maxTokens` from `ProfileChapterBehaviorCard.tsx` and `AdminModelsTab.tsx`).
  - [x] `RoutingRuleEditorModal.tsx` (Actor and optional Clerk advanced drawers).
  - [x] `ProfileBehaviorCards.tsx` (Neuromancer / GM Talk `gmReasoningEffort` control resolving `reasoning_supported_efforts` from effective GM model, wired via `ProfilePreferencesTab.tsx` keeping `ProfilePreferencesTab.tsx <= 953` LOC) and `AdminModelsTab.tsx` (saving `actor_profile` / `clerk_profile` / `chapter_actor_profile` `reasoning_effort`).
- [x] Add `formatOutputTokensWithReasoning`, `computePhaseReasoningTotals`, and `computeTurnReasoningTotals` in `frontend/src/components/chat/proseTelemetryHelpers.ts` and render thinking token counts in `frontend/src/components/chat/ContextHealthModal.tsx` (keeping `ContextHealthModal.tsx <= 969` LOC).
- [x] Add styling in `frontend/src/styles/09d-prose-samplers.css`.

## Phase 7 — In-App Mechanics Codex, Tests & Full Verification Suite
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (Context Health section covering `reasoning_tokens` telemetry and Smart-fast Auto reasoning behavior) and sync `backend/app/reference/game_mechanics_catalog.json`.
- [x] Add/update backend unit & integration tests (`backend/tests/test_reasoning_effort_controls.py` + full suite `1091 passed`).
- [x] Add/update frontend Vitest tests (`reasoningEffort.test.ts`, `browserDrivers.test.ts`, `browserCredentialVaultAndDriver.test.ts` + full suite `128 files / 832 passed`).
- [x] Run full verification suite inside `.worktrees/reasoning-effort-controls` (`ruff`, `pyright`, `tach`, `pytest`, `eslint`, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `vite build`, `vitest`, `check_code_budgets.py`, `generate_arch_docs.py --check`).

---

## Planned Wiki Updates (Applied at Merge Time)
Applied to `../cybercantina-wiki` (`master`):
- [x] `../cybercantina-wiki/Providers-Models-and-Embeddings.md`: Document per-role **Reasoning Effort** controls (`Auto`, `Off`, `Minimal`, `Low`, `Medium`, `High`), **Smart-fast Auto** behavior, independent Clerk effort under `clerk_mirrors_actor`, and Ollama `auto` vs. explicit effort behavior.
- [x] `../cybercantina-wiki/Connecting-Cloud-Models-via-OpenRouter.md`: Document OpenRouter/NanoGPT `reasoning_supported_efforts` capability detection, nearest-tier clamping, and automatic 400 fallback.
- [x] `../cybercantina-wiki/Context-Sizing-and-Performance.md`: Document the adaptive `2048`/`4096` structured output floor when reasoning is active, low `max_tokens` considerations on Prose, and `reasoning_tokens` display in Context Health.
- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: Document GM Talk reasoning effort setting and which turn phases use reasoning under `Auto`.
