---
feature: model-routing
target_version: 0.59.0
document_type: review
status: completed
last_updated: 2026-11-30
---

# Pre-Implementation Architectural Review — Situational Model Routing

## Architectural Traps & Mitigations

### 1. Clerk Phase 3 & Phase 5 Refusal / Campaign Lock Trap
- **Trap:** Swapping only the Phase 4 Actor (`eff_actor`) leaves Phase 3 (`run_phase3_multi_cognition`) and Phase 5 (`run_phase5_post_turn_clerk`) running on the Primary Clerk (`eff_clerk`). If `clerk_mirrors_actor` is enabled or the Primary Clerk uses a strict cloud provider, Phase 3 can inject sanitized/preachy `<cognition>` into the secondary Actor, or Phase 5 can refuse/fail while digesting the secondary Actor's prose—leaving `telemetry.phase5_pending = True`, which causes `_assert_parent_turn_finalized` (`turn_streaming.py`) to block the campaign with `409 Conflict`.
- **Mitigation:**
  - Support per-rule `scope: "actor_only" | "actor_and_clerk"` with an optional `clerk_profile` (mirroring the routed Actor with Clerk sampling defaults if `None`).
  - Surface a clear UI tip in `RoutingRuleEditorModal` / `ModelRoutingPanel` when `clerk_mirrors_actor` is enabled and a rule uses `actor_only`.
  - Update `retry_turn_phase5` (`backend/app/routers/campaign_routes/turn_streaming.py`) to inspect `target_turn.routing` and resolve `target_turn.routing.rule_id` against current `eff.model_routing` when `clerk_swapped` was `True`; if the rule was edited, disabled, or deleted since the turn ran, log a sanitized warning and fall back cleanly to `eff.clerk`.

### 2. Zone 3 Verbatim Carryover & Local Ollama VRAM Thrashing
- **Trap:** CyberCantina keeps up to `working_memory_turns` (default `12`) verbatim in Zone 3. Snapping back to the Primary model immediately after one sensitive turn feeds the routed turn's prose straight back into the Primary model on the very next turn, triggering follow-up refusals. Furthermore, flipping models every turn on single-GPU local Ollama setups causes multi-second weight reload stalls and invalidates cloud prompt-prefix caches.
- **Mitigation:**
  - Pass a compact excerpt of the last 2–3 turns alongside the current message (`recent_turns_excerpt` + `scene_flags`) to the classifier so ongoing scene context informs classification.
  - Default `cooldown_turns = 2` on routed rules, stored on each `turn_node` (`routing_json`) and cleared immediately on location change, higher-priority match, or manual **Return to Primary**.
  - Inject any rule-specific `prompt_addendum` strictly into **Zone 4** (`zone4_ephemeral.py`)—never into Zone 1—so the Primary model's static Zone 1 KV-cache prefix stays untouched across non-routed turns.

### 3. Phase 2 Context Ceiling & Budget Mismatch
- **Trap:** `resolve_actor_context_ceiling()` and `assemble_four_zone_messages()` (`turn_streaming.py` / `phase2_context.py`) run **before** Phase 4 using `eff_actor`. If routing were evaluated right before Phase 4 (or if reactive hard-block fallback switched to a model with a smaller `context_size`), Zone 2/3/4 prompts could overflow the secondary model's context window.
- **Mitigation:**
  - Resolve proactive routing **before Phase 2** so `resolve_actor_context_ceiling(routed_actor, provider_store=...)` and `resolve_effective_recall_prose_budget()` compute exact budgets for the routed model.
  - On reactive hard-block fallback before prose streams, re-check the fallback model's `resolve_actor_context_ceiling()` and re-run `assemble_four_zone_messages()` if the fallback ceiling is tighter than the initial model's ceiling.

### 4. Constrained Local LLM JSON Schema & Phase 1 Token Bloat (Pydantic v2)
- **Trap:** `PreTurnLLMOutput` is sent to local 8B–12B models via `complete_structured`. Pydantic v2 omits fields with default values from JSON Schema `required` lists unless explicitly specified; conversely, mutating `PreTurnLLMOutput` directly to add `routing_scores` forces every non-routing user to pay extra schema/prompt tokens and hurts small-model JSON reliability.
- **Mitigation:**
  - Leave base `PreTurnLLMOutput` completely unchanged for non-routed turns. Define a dedicated subclass `PreTurnWithRoutingLLMOutput(PreTurnLLMOutput)` (adding `routing_scores` to its properties and `required` list) passed to `complete_structured` **only** when `model_routing.enabled` is `True` and LLM-scored rules exist without a dedicated `classifier_profile`.
  - Pass explicit `recent_turns_excerpt: str = ""` and `scene_flags: Sequence[str] = ()` to `run_phase1_pre_analysis` (`phase1_pre.py`), and bound `MAX_ROUTING_RULES = 16` and `condition` length (`<= 600` chars).
  - On standalone `RoutingClassificationLLMOutput` and `RuleClassificationScore`, enforce explicit `required` lists in `ConfigDict(json_schema_extra=...)`.

### 5. ReDoS, Log Injection & Error Exposure Security Hygiene
- **Trap:** Letting users enter arbitrary regexes in fast-trigger rules exposes `py/polynomial-redos` on long inputs; logging raw rule names, model names, or provider IDs risks `py/log-injection`; returning raw `str(exc)` from `/api/routing/test`, `submit_campaign_turn_sync`, or SSE errors triggers `py/stack-trace-exposure`.
- **Mitigation:**
  - Restrict `fast_trigger_keywords` to literal phrases matched via `re.escape` with word boundaries (`\b...\b`) and bounded length (`<= 64` chars, `<= 20` keywords per rule) — zero user-supplied regex syntax.
  - Route all dynamic rule/provider/turn log arguments through `sanitize_log_value` (`backend/app/security/log_sanitize.py`).
  - Map `StrictRoutingUnavailableError` and provider/routing failures in `_sse_generator()`, `submit_campaign_turn_sync`, `TurnRoutingDecision.warning`, and `/api/routing/test` responses to sanitized, bounded user-facing messages (never raw `str(exc)` or tracebacks).

### 6. Multi-Tenant Provider Visibility, SSRF, Redaction & Admin Save Traps
- **Trap:** Nested `ModelProfile` objects inside `ModelRoutingConfig` (`classifier_profile`, `rules[*].actor_profile`, `rules[*].clerk_profile`) introduce four concrete security/persistence failure modes:
  1. `update_profile_models` (`settings.py`) only checks `allow_user_model_overrides` when `actor_profile` or `clerk_profile` is set—leaving `payload.model_routing` unguarded (`403` bypass).
  2. Non-admin callers could omit `provider_id` and inject raw `base_url` values in `update_profile_models` or `/api/routing/test` (`draft_config`), opening direct-URL SSRF via the legacy connection path.
  3. `apply_settings()` (`settings_service.py`) copies `AppSettings` attributes explicitly—omitting `settings.model_routing = updated.model_routing` would silently discard admin saves; omitting `user_override.model_routing is not None` from `has_override` or `_public_profile` redaction in `get_profile_models()` would break UI state or leak `base_url`.
  4. Browser-backed providers (`browser_ollama`, `webgpu`, `credential_storage == "browser"`) fail with `RelayUnavailableError` unless `relay_user_context` and `relay_tab_context` are bound in `POST /api/routing/test` and inside `chapter_routes.py`'s `event_stream()`.
- **Mitigation:**
  - Validate every nested profile in `apply_settings()` (`settings_service.py`) via `_require_system_provider` and explicitly assign `settings.model_routing = updated.model_routing`.
  - Enforce the `403` `allow_user_model_overrides` / `allow_user_providers` guard on `payload.model_routing is not None` in `update_profile_models`.
  - Add `_sanitize_user_routing_config()` applying `_sanitize_user_profile` (clearing legacy `base_url`/`api_key` and enforcing `resolve_endpoint`) to every nested profile in both `update_profile_models` and `POST /api/routing/test`.
  - Update `_redacted_for_user()`, `get_profile_models()` (`has_override` + `_public_routing_config()`), and `EffectiveWarning.role` (`frontend/src/types/auth.ts` + `ProfilePreferencesTab.tsx`).
  - Make `POST /api/routing/test` `async def` binding `relay_user_context` / `relay_tab_context` (with `frontend/src/api/client.ts` sending `X-Cantina-Tab-Id` automatically).

### 7. Reactive Hard-Block Fallback, `LLMClient` Loop & `allow_offline_fallback` Traps
- **Trap:**
  - `LLMClient.stream_chat` currently yields chunks without raising when `finish_reason == "content_filter"` produces zero tokens (persisting `raw_prose == ""`), and the `for attempt in range(4)` OpenAI-compat loop retries identical HTTP `400`/`403` safety blocks 4 times (and non-400/403/404 paths don't `await resp.aread()` before raising).
  - `phase1_pre.py`, `phase4_prose.py`, and `chapter_routes.py` catch broad `Exception` when `settings.allow_offline_fallback = True`, silently replacing safety blocks or strict routing aborts with simulated offline prose.
  - Once `prose_delta` starts streaming, retrying corrupts the UI bubble; furthermore, `phase4_prose.py` emits `cognition_complete` before opening `stream_chat`.
- **Mitigation:**
  - Introduce typed `ContentFilterBlockedError` (`llm_client.py`) and `StrictRoutingUnavailableError` (`model_router.py`). Have `stream_chat` and `complete_structured` (across OpenAI-compat, native Ollama, and browser relay drivers) read error bodies and break immediately out of retry loops with `ContentFilterBlockedError` on explicit safety HTTP blocks or zero-token `content_filter` completions.
  - Explicitly re-raise `ContentFilterBlockedError` and `StrictRoutingUnavailableError` **before** `if settings.allow_offline_fallback:` in `phase1_pre.py`, `phase4_prose.py`, and `chapter_routes.py`.
  - Apply `strict_no_primary_fallback` identically to both `actor_profile` and (under `actor_and_clerk`) `clerk_profile`.
  - Cap reactive fallback at **1 retry** strictly before any non-empty prose chunk is emitted to SSE. Document explicitly that Phase 4 reactive fallback does **not** re-run Phase 3 (it re-assembles Phase 2 messages if context ceiling shrank, retries Phase 4 once, and swaps Phase 5 Clerk if the fallback rule uses `actor_and_clerk`).
  - Rely on explicit **Retry with…** (`TurnCard` optional `onRetryWithRoute` prop, preserving `onSwipeRegenerate` unchanged) for soft in-text refusals rather than fragile phrase regexes.

### 8. Sync Chapter Estimate, `.zcc` Portability, Facade Seams & Layering (`tach.toml` / `dependency-cruiser`)
- **Trap:**
  - Placing `ModelRoutingConfig` in `app.schemas.routing` and importing it into `app.config` creates an immediate startup circular `ImportError` and fails `tach check` (`app.config` only depends on `app.providers`, while `app.schemas` depends on `app.config`).
  - `POST /api/campaigns/{id}/chapters/estimate` is synchronous and called frequently while editing modal options; calling an async LLM classifier there breaks sync execution, lacks relay context, and stalls UI edits. Running `stream_campaign_chapter_generation`'s classifier before `event_stream()` also misses `relay_user_context` / `relay_tab_context`, and line 202/238 would fail to swap Clerk or record post-fallback `prose_model_name`.
  - `zcc_campaign_io.py` uses an explicit `INSERT INTO turn_nodes (...)` column list; imported turns carrying another user's `sticky_cooldown_remaining > 0` could trigger unexpected routing or strict errors.
  - `turn_streaming.py` wraps resolution with `_resolve_facade_attr` monkeypatch seams; `TelemetryPhaseKey` / `ALL_TELEMETRY_PHASES` is a closed 4-phase union; `CampaignWorldSettingsPatchRequest` strips undeclared fields.
- **Mitigation:**
  - Define `ModelRoutingRule` / `ModelRoutingConfig` in `backend/app/config.py` and re-export from `backend/app/schemas/routing.py`; register `app.engine.model_router` in `backend/tach.toml`; regenerate `docs/architecture/` via `scripts/generate_arch_docs.py`.
  - Keep `/chapters/estimate` strictly zero-LLM-call (turn-history inheritance + fast-triggers + `classification_deferred` flag); run any unrouted-span chapter classifier inside `event_stream()` after binding relay context, swap `clerk_profile` when `scope == "actor_and_clerk"`, and persist post-fallback `prose_model_name`.
  - Pin standalone classifier telemetry to `phase="phase1_pre"` with label `"Routing Classifier"` (preserving the 4-phase schema).
  - Add `routing_mode` / `pinned_routing_rule_id` to `CampaignWorldSettingsPatchRequest` (`schemas_and_gate.py`) and `update_campaign_world_settings` (`crud_and_state.py`), clearing `pinned_routing_rule_id` when switching to `"auto"` or `"off"`.
  - Update `zcc_campaign_io.py`'s explicit `INSERT` for `routing_json`, strip private `provider_id`s on export, and reset `sticky_cooldown_remaining = 0` on import.
  - Preserve `_resolve_facade_attr` / `get_effective_user_model_settings` / `resolve_effective_models` monkeypatch seams in `turn_streaming.py`.
  - Keep `frontend/src/types/routing.ts` leaf-layered, wire `profilePreferences.ts` + `useCampaignTurnActions.ts` + `ChatStage.tsx` + `App.tsx`, reuse `TagChipsInput.tsx`, avoid `!important` in CSS, and test pure helpers + `ReactDOMServer.renderToStaticMarkup` in Node-only Vitest.
