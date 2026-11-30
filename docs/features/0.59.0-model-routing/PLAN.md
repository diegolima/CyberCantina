---
feature: model-routing
target_version: 0.59.0
document_type: plan
status: completed
last_updated: 2026-11-30
---

# Implementation Plan — Situational Model Routing

## Step 1: Worktree & Feature Package
- [x] Create isolated worktree `.worktrees/model-routing` on branch `feat/model-routing`
- [x] Author `FRD.md` (`docs/features/TBD-model-routing/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-model-routing/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-model-routing/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Config, Leaf Schemas, DB Migrations & Provider Validation
- [x] **Order-critical first:** Add pure routing config models (`RoutingScope`, `NarrativeModeTrigger`, `MAX_ROUTING_RULES`, `ModelRoutingRule`, `ModelRoutingConfig`, `AppSettings.model_routing`) directly in `backend/app/config.py` so `app.config` never imports `app.schemas` (`tach check` compliant)
- [x] Create leaf schema module `backend/app/schemas/routing.py` (re-exporting config models from `app.config` and defining DTOs without upward imports):
  - `RoutingMatchSource`, `CampaignRoutingMode`
  - `RuleClassificationScore`, `RoutingClassificationLLMOutput` (explicit `required` lists for constrained local decoders)
  - `TurnRoutingDecision`, `RoutingTestRequest`, `RoutingTestResponse`, `STARTER_ROUTING_TEMPLATES` (4 curated opt-in templates)
- [x] Extend existing leaf/config & route schemas:
  - `backend/app/schemas/auth.py`: add `model_routing: ModelRoutingConfig | None` to `UserModelSettingsPayload`, `effective_model_routing` / `user_model_routing` / `default_model_routing` to `ProfileModelSettingsResponse`, and extend `EffectiveWarning.role` (`"actor" | "clerk" | "routing_classifier" | "routing_actor" | "routing_clerk"`)
  - `backend/app/schemas/turn.py`: leave base `PreTurnLLMOutput` unchanged; add subclass `PreTurnWithRoutingLLMOutput(PreTurnLLMOutput)` (adding required `routing_scores`), add `routing: TurnRoutingDecision | None` to `TurnNodeRecord`, `routing_mode` + `pinned_routing_rule_id` to `CampaignWorldSettings`, and `route_override_rule_id` + `release_sticky_route` to `TurnSubmitRequest`
  - `backend/app/routers/campaign_routes/schemas_and_gate.py`: add `routing_mode: CampaignRoutingMode | None = None` and `pinned_routing_rule_id: str | None = None` to `CampaignWorldSettingsPatchRequest`
- [x] Update SQLite schema & repositories:
  - `backend/app/db/schema.sql` & `backend/app/db/repos/schema_init.py`: add `model_routing_json TEXT NULL` to `user_model_settings` and `routing_json TEXT NULL` to `turn_nodes` (with idempotent `ALTER TABLE` migrations)
  - `backend/app/db/repos/auth_users.py`: persist and hydrate `model_routing` on user model settings
  - `backend/app/db/repos/turns.py`: persist and hydrate `routing_json` on `save_turn_node` and turn queries
- [x] Update settings validation, resolution, redaction & authz guards:
  - `backend/app/providers/settings_service.py`: validate `classifier_profile` and all rule `actor_profile` / `clerk_profile` entries via `_require_system_provider`, and explicitly assign `settings.model_routing = updated.model_routing` in `apply_settings()`
  - `backend/app/dependencies.py`: resolve `EffectiveModels.model_routing` nested endpoints via `resolve_endpoint` honoring `allow_user_model_overrides` / `allow_user_providers` and emitting `EffectiveWarning`s
  - `backend/app/routers/settings.py`:
    - Strip `base_url` on all nested routing profiles in `_redacted_for_user`
    - Enforce the `403` `allow_user_model_overrides` / `allow_user_providers` guard when `payload.model_routing is not None` in `update_profile_models`
    - Add `_sanitize_user_routing_config()` calling `_sanitize_user_profile` on `classifier_profile` and every rule's `actor_profile` / `clerk_profile` in `update_profile_models` (closing direct-URL SSRF)
    - Update `get_profile_models` to include `or user_override.model_routing is not None` in `has_override` and redact nested profiles via `_public_routing_config()`

## Step 3: `LLMClient` Safety Detection, Routing Engine & Phase 1 Piggyback
- [x] **Step 3a (`backend/app/engine/llm_client.py`):**
  - Define typed `ContentFilterBlockedError(RuntimeError)`
  - Update `stream_chat` and `complete_structured` (across OpenAI-compat, native Ollama, and browser relay drivers) to read response bodies and break immediately out of the 4-attempt retry loop with `ContentFilterBlockedError` on explicit provider safety HTTP blocks (`400`/`403` moderation/policy rejections) or zero-token `finish_reason == "content_filter"` completions
- [x] **Step 3b (`backend/app/prompts/defaults.py`, `backend/app/engine/model_router.py`, `backend/tach.toml`):**
  - Add `PROMPT_KEY_ROUTING_CLASSIFIER` (`routing_classifier_system`) to `backend/app/prompts/defaults.py` (`ALL_PROMPT_KEYS`, `FACTORY_DEFAULT_PROMPTS`, `PROMPTS_METADATA`)
  - Create `backend/app/engine/model_router.py` and register in `backend/tach.toml`:
    - Typed `StrictRoutingUnavailableError(RuntimeError)`
    - ReDoS-safe deterministic fast-trigger evaluator (`fast_trigger_narrative_modes` + word-boundary `re.escape` literal keyword matching)
    - Compact recent-turn digest builder (last 2–3 turns)
    - Standalone pre-Phase-1 / Narrator / dry-run classifier (`classify_routing_standalone`) using `RoutingClassificationLLMOutput` and telemetry `phase="phase1_pre"`, `label="Routing Classifier"`
    - Priority tie-breaker (`confidence >= rule.confidence_threshold`), sticky cooldown state machine (location-change reset, release reset, higher-priority preemption), and strictness/fail-open resolver (`actor_profile` AND `clerk_profile` under `actor_and_clerk`)
- [x] **Step 3c (`backend/app/engine/phase1_pre.py`):**
  - Add `recent_turns_excerpt: str = ""` and `scene_flags: Sequence[str] = ()` parameters to `run_phase1_pre_analysis`
  - Conditionally pass `PreTurnWithRoutingLLMOutput` and routing rule instructions to `complete_structured` **only** when LLM-scored routing rules are active and no dedicated `classifier_profile` is set (zero overhead when inactive)
  - Explicitly re-raise `ContentFilterBlockedError` before `if settings.allow_offline_fallback:`

## Step 4: Turn Pipeline Integration, Campaign World Settings, Reactive Fallback & `.zcc` Portability
- [x] Update `backend/app/routers/campaign_routes/crud_and_state.py`: merge `routing_mode` and `pinned_routing_rule_id` in `update_campaign_world_settings`, explicitly clearing `pinned_routing_rule_id = None` whenever `routing_mode` transitions to `"auto"` or `"off"`
- [x] Update `backend/app/engine/context/zone4_ephemeral.py` (and `backend/app/engine/phase2_context.py`) to inject active rule `prompt_addendum` cleanly into Zone 4 ephemeral context without mutating Zone 1
- [x] Update `backend/app/engine/phase4_prose.py` to explicitly re-raise `ContentFilterBlockedError` before `if settings.allow_offline_fallback:` and support pre-stream safety-block interception before emitting `prose_delta`
- [x] Update `backend/app/routers/campaign_routes/turn_streaming.py`:
  - Preserve existing `_resolve_facade_attr` / `get_effective_user_model_settings` / `resolve_effective_models` test monkeypatch seams
  - Pass `recent_turns_excerpt` and `scene_flags` into `run_phase1_pre_analysis`
  - Resolve overrides, campaign mode (`auto` / `off` / `pinned`), fast-triggers, standalone classifier (when `classifier_profile` is set or in Narrator mode), or Phase 1 piggyback scores **before Phase 2**
  - Apply routed `actor` (and `clerk` when `scope == "actor_and_clerk"`) before `resolve_actor_context_ceiling()` and `resolve_phase2_turn_context()`
  - Emit `routing_decision` SSE event and persist `TurnRoutingDecision` on `save_turn_node`
  - Implement bounded (max 1) reactive hard-block fallback on classifier or pre-stream Phase 4 `ContentFilterBlockedError` using `fallback_rule_id` (re-computing Phase 2 messages if context ceiling shrank, without re-running Phase 3, and swapping Phase 5 Clerk if the fallback rule uses `actor_and_clerk`)
  - Catch `StrictRoutingUnavailableError` explicitly in `_sse_generator()` (emitting sanitized `event: error`) and `submit_campaign_turn_sync` (`HTTPException(status_code=503, detail=...)`)
  - Update `retry_turn_phase5` to honor `target_turn.routing` Clerk swaps when `clerk_swapped` is `True`, falling back to `eff.clerk` with a sanitized warning if the rule was deleted or disabled
- [x] Update `backend/app/services/zcc_campaign_io.py`:
  - Add `routing_json` to the explicit `INSERT INTO turn_nodes (...)` column list
  - Strip private `provider_id` references in exported turn `routing` metadata while preserving safe display metadata, and reset `sticky_cooldown_remaining = 0` on import

## Step 5: Chapter Generation Integration
- [x] Update `backend/app/schemas/chapter.py`: add `routing_mode`, `routing_rule_id` to `ChapterEstimateRequest` / `ChapterGenerateRequest` and `routing_decision` + `classification_deferred: bool = False` to `ChapterEstimateResponse`
- [x] Update `backend/app/engine/chapter_novelizer.py` and `backend/app/routers/campaign_routes/chapter_routes.py`:
  - Keep `estimate_campaign_chapter` synchronous and **zero-LLM-call** (turn-history inheritance + fast-triggers only; set `classification_deferred = True` for unrouted spans when LLM routing rules exist)
  - In `stream_campaign_chapter_generation`: resolve routing (including single-pass unrouted-span LLM classifier) **inside `event_stream()`** *after* binding `relay_user_context` / `relay_tab_context`
  - Layer `resolve_chapter_profile` onto the routed Actor profile, swap `clerk_profile` for `ChapterMetadataLLMOutput` when `scope == "actor_and_clerk"`, re-raise `ContentFilterBlockedError` / `StrictRoutingUnavailableError` before `if settings.allow_offline_fallback:`, support pre-stream reactive fallback (max 1 retry), and persist the effective post-fallback `prose_model_name` on completion

## Step 6: Dry-Run Calibration Endpoint
- [x] Add `async def` `POST /api/routing/test` in `backend/app/routers/settings.py`:
  - Enforce `allow_user_model_overrides` / `allow_user_providers` and run `_sanitize_user_routing_config` + `resolve_endpoint` visibility checks on `draft_config` profiles (no SSRF or cross-tenant leaks)
  - Bind `relay_user_context` / `relay_tab_context` and handle `RelayUnavailableError` / `RelayRemoteError` cleanly for browser-backed rules/classifiers
  - Execute fast-triggers + standalone classifier (or Phase 1 Clerk) against sample message + excerpt
  - Return per-rule `RuleClassificationScore`s, winning rule, match source, latency_ms, and sanitized warnings

## Step 7: Frontend Types, API, Profile State & Pure Helpers
- [x] Create `frontend/src/types/routing.ts` (strict leaf layer) and wire into `frontend/src/types/auth.ts` (including extended `EffectiveWarning.role`), `frontend/src/types/turn.ts`, `frontend/src/types/chapter.ts`, and `frontend/src/types/index.ts`
- [x] Update `frontend/src/api/settings.ts` (`testModelRouting` — leveraging `client.ts` `X-Cantina-Tab-Id` automatically), `frontend/src/api/campaigns.ts` (`updateCampaignWorldSettings` PATCH payload types), `frontend/src/api/stream.ts` (`routing_decision` SSE event + `route_override_rule_id` / `release_sticky_route`), and `frontend/src/api/chapters.ts` (`routing_mode` / `routing_rule_id`)
- [x] Update `frontend/src/utils/profilePreferences.ts` (`ProfileModelDraft`, `buildUserModelSettingsPayload`, dirty-check signature) so routing changes persist and auto-save dirty-checking stays accurate
- [x] Create pure helper module `frontend/src/components/chat/routingHelpers.ts` (sticky status formatting, starter template instantiation, priority reordering, strictness/mirroring hints)

## Step 8: Settings UI & Calibration Sandbox
- [x] Create `frontend/src/components/auth/ModelRoutingPanel.tsx` and `frontend/src/components/auth/RoutingRuleEditorModal.tsx`:
  - Master enable toggle, optional Dedicated Classifier profile picker, Reactive Hard-Block Fallback rule selector
  - Ordered rule cards with Move Up / Move Down, enable toggle, Add Starter Template (4 presets), and + Custom Rule
  - Rule editor using `TagChipsInput` (`frontend/src/components/TagChipsInput.tsx`) for fast-trigger keywords, narrative mode checkboxes, confidence slider, scope (`actor_only` / `actor_and_clerk`) with `clerk_mirrors_actor` warning tip, cooldown input, Zone 4 prompt addendum, and `strict_no_primary_fallback` toggle
  - Live **"Test Rules"** dry-run panel displaying per-rule confidence bars, winner, match source, and latency
- [x] Wire `ModelRoutingPanel` and extended `EffectiveWarning.role` labels into `frontend/src/components/auth/AdminModelsTab.tsx` and `frontend/src/components/auth/ProfilePreferencesTab.tsx`
- [x] Add styles in `frontend/src/styles/09-providers-and-models.css` and `frontend/src/styles/15-responsive.css` (using `00-tokens.css` variables; no `!important`)

## Step 9: In-Chat & Chapter UI Controls
- [x] Update `frontend/src/App.tsx`, `frontend/src/hooks/useCampaignTurnActions.ts` (`LiveStreamState`, `routing_decision` SSE handler, override/release submission), and `frontend/src/components/ChatStage.tsx` to supply `effectiveModelRouting` from loaded profile model settings to chat and chapter modals
- [x] Update `frontend/src/components/chat/TurnProseModelPill.tsx`: show subtle routed badge when `turn.routing` is non-primary and render a Routing details block inside the popover
- [x] Update `frontend/src/components/chat/LiveStreamingTurnCard.tsx` and `frontend/src/components/chat/ContextHealthModal.tsx`: reflect live `routing_decision` SSE updates and display routing + `"Routing Classifier"` telemetry under Phase 1
- [x] Update `frontend/src/components/chat/ChatComposer.tsx`:
  - Dismissible sticky route pill above composer (`Routed: <Rule> · N turns left · [Return to Primary]`)
  - Compact **Route** selector (`Auto` / `Off` / `Pin: <Rule>` + one-shot next-turn override)
- [x] Update `frontend/src/components/chat/TurnCard.tsx`: preserve `onSwipeRegenerate: (turn: TurnNodeRecord) => void` unchanged and add optional `onRetryWithRoute?: (turn: TurnNodeRecord, ruleId: string) => void` powering a **Retry with…** submenu (Primary or any enabled routing rule)
- [x] Update `frontend/src/components/story/ChapterCreateModal.tsx` and `frontend/src/components/story/StoryChaptersTab.tsx`: show inherited/detected route badge (or deferred auto-detection note) and manual route selector
- [x] Add chat/composer routing styles in `frontend/src/styles/04-chat-and-turns.css`, `05-composer-and-slash.css`, `14-story-and-bookmarks.css`, and `15-responsive.css`

## Step 10: Tests & Full Verification Gate
- [x] Add backend unit & integration tests (`backend/tests/test_model_routing.py`):
  - **Core Routing:** Fast-triggers (keywords + narrative modes), ReDoS-safe literal matching, priority tie-breaking, Phase 1 piggyback (`PreTurnWithRoutingLLMOutput` vs unchanged `PreTurnLLMOutput`), standalone classifier pre-Phase-1 and Narrator routing
  - **Stickiness & Scope:** Cooldown carryover, location-change reset, manual release, higher-priority preemption, branch/swipe restoration, `actor_and_clerk` Phase 3/5/`retry_turn_phase5` swapping (including deleted-rule fallback), Zone 4 `prompt_addendum` isolation, Phase 2 context ceiling resizing, `PATCH /world-settings` `routing_mode` & `pinned_routing_rule_id`
  - **Reactive Fallback & Offline-Fallback Gate:** `ContentFilterBlockedError` (1-retry cap, classifier block, pre-stream Phase 4 block without Phase 3 replay), `StrictRoutingUnavailableError` (including `clerk_profile` under `actor_and_clerk`, SSE `error`, sync `503`), and verification that `ContentFilterBlockedError` / `StrictRoutingUnavailableError` are **not** swallowed when `allow_offline_fallback = True` in Phase 1, Phase 4, and Chapters
  - **Security & Authz Gate:** `PUT /api/profile/models` `403` on `model_routing` when overrides disabled, legacy `base_url` SSRF stripping on both profile save and `POST /api/routing/test`, cross-tenant `provider_id` returning `not_found`, `/api/settings` & `/api/profile/models` redaction, admin `apply_settings` persistence, and browser relay context in `/api/routing/test`
  - **Zero-LLM Chapter Estimate & Chapter Stream Gate:** `POST /api/campaigns/{id}/chapters/estimate` invokes 0 LLM calls and sets `classification_deferred` cleanly; chapter generation inherits turn history, detects unrouted spans inside `event_stream()`, swaps Clerk when `actor_and_clerk`, and persists post-fallback `prose_model_name`
  - **`.zcc` Round-Trip Gate:** Export/import test verifying `routing_json` strips private `provider_id`s, resets `sticky_cooldown_remaining = 0`, and preserves safe display metadata
- [x] Add frontend Vitest tests (`frontend/src/components/__tests__/modelRouting.test.tsx` + `profilePreferences.test.ts` updates):
  - Pure `routingHelpers.ts` tests, `profilePreferences.ts` dirty-signature stability with `model_routing`, `ReactDOMServer.renderToStaticMarkup` checks for `ModelRoutingPanel`, `TurnProseModelPill` (routed state), and `ChatComposer` sticky pill, and zero regressions across existing `TurnCard` (`onSwipeRegenerate`) Vitest suites
- [x] Run required checks inside `.worktrees/model-routing`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Step 11: Planned `../cybercantina-wiki` Updates (Applied at Merge Time)
*(Note: In-app `frontend/src/components/world/mechanics/mechanicsCatalog.ts` is intentionally excluded—situational model routing is provider/model infrastructure rather than an in-world gameplay mechanic.)*
- [x] `../cybercantina-wiki/Providers-Models-and-Embeddings.md`: document Situational Model Routing setup, starter templates, Phase 1 Clerk piggyback vs. dedicated Classifier profile, `actor_only` vs. `actor_and_clerk` scope, `strict_no_primary_fallback`, and the "Test Rules" calibration sandbox.
- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: document automatic routing, sticky cooldowns, **Return to Primary**, the composer route selector (`Auto` / `Off` / `Pin`), **Retry with…**, and reactive hard-block fallback.
- [x] `../cybercantina-wiki/Context-Sizing-and-Performance.md`: document Phase 2 context ceiling adaptation for routed models, Zone 3 carryover & cooldown tuning, and Ollama VRAM considerations when switching models.
- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: document Turn Prose Model pill routing details, Context Health routing telemetry, and Chapter generation route inheritance & override.
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: note the composer route indicator and routed turn pill in the interface tour.
