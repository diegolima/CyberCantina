---
feature: actor-prose-samplers
target_version: 0.98.0
epic: prose-anti-slop-and-samplers
github_issue: 13
document_type: review
status: completed
last_updated: 2026-12-08
---

# Pre-Implementation Architectural Review
## Actor Prose Samplers & Anti-Repetition Presets

**Status:** Completed (`0.98.0`)  
**Epic:** [prose-anti-slop-and-samplers](../../epics/prose-anti-slop-and-samplers.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. `tach.toml` Layer Cycle Between `app.config`, `app.providers`, `app.engine.llm`, and `app.db`
- **Trap:**
  1. `ModelProfile` lives in `backend/app/config.py`. In `backend/tach.toml`, `app.config` depends only on `app.providers`, while `app.schemas` depends on `app.config`. Importing `app.schemas.samplers` from `app.config` would fail `tach check`.
  2. `app.engine.llm` depends only on `app.config`, `app.engine.telemetry`, `app.providers`, `app.schemas`, and `app.security`—it does **not** depend on `app.db`. Importing `ProviderStore` inside `backend/app/engine/llm/discovery_and_target.py` to look up `supported_parameters` would also fail `tach check`.
- **Mitigation:**
  - Define `SamplerPresetId`, `ProseSamplerConfig`, `SAMPLER_PRESETS`, `normalize_prose_samplers`, `resolve_sampler_values`, and `resolve_wire_samplers` inside a zero-`app.*`-import leaf module `backend/app/providers/samplers.py`, import `ProseSamplerConfig` into `backend/app/config.py`, and re-export from `backend/app/schemas/samplers.py`.
  - Add `supported_parameters: tuple[str, ...] | None = None` to `ResolvedEndpoint` (`backend/app/providers/endpoint.py`) and populate it inside `resolve_endpoint` (`backend/app/providers/resolver.py`, which already uses `ProviderStore` and lives in `app.providers`), then copy `endpoint.supported_parameters` onto `CallTarget` in `discovery_and_target.py`.

### 2. Accidental Contamination of Clerk, Routed Clerk, Classifier, Tool Calls, or `complete_structured`
- **Trap:** `LLMClient.complete_text`, `complete_structured`, `complete_with_tools`, and `stream_chat` all accept a `ModelProfile`. In addition to `_resolve_effective_clerk_profile` (`dependencies.py`), `_derive_clerk_from_actor` (`backend/app/engine/model_router.py:251-264`) calls `actor_profile.model_copy(update={...})` without clearing `samplers`—meaning a routing rule with `scope="actor_and_clerk"` and `clerk_profile=None` would leak Actor's `DRY`/`XTC`/penalties onto Phase 1/3/5 Clerk calls. Furthermore, test fakes in both `phase4_prose.py` and `chapter_novelizer.py` may define minimal `stream_chat(messages, profile=..., disable_reasoning=...)` signatures.
- **Mitigation:**
  - Gate sampler injection behind explicit `apply_samplers: bool = False` on `LLMClient.stream_chat` and `LLMClient.complete_text` (never enabled by `complete_structured`, `complete_with_tools`, GM Talk, or Phase 1/3/5).
  - Explicitly set `"samplers": None` in both `_resolve_effective_clerk_profile` (`dependencies.py`) and `_derive_clerk_from_actor` (`model_router.py`).
  - Guard `apply_samplers=True` with `inspect.signature` in **both** `phase4_prose.py` and `chapter_novelizer.py`.

### 3. HTTP 400 **and HTTP 422** Fallback, Loop Cap & Claude `temperature` + `top_p` Guard
- **Trap:**
  1. Anthropic / Claude rejects requests carrying both `temperature` and `top_p` with HTTP 400.
  2. Several OpenAI-compatible servers (vLLM, LiteLLM, TabbyAPI, FastAPI validation proxies) reject unknown parameters like `dry_multiplier` or `min_p` with **HTTP 422** (`Unprocessable Entity`) rather than HTTP 400. Today:
     - `transport_openai.py` (`complete_text_openai` line 82; `_handle_openai_stream_error_status` line 348) only retries `400`, ignoring `422`.
     - `stream_chat_openai` (`transport_openai.py:517,560`) loops `for attempt in range(5):` (which cannot survive `stream_options` + `cache_control` + `reasoning` + 3 sampler tiers).
     - `remoteProviderDriver.ts:1450` checks `retryAttempt < 5 && resp.status === 400` even though line 1441 handles `400 || 422`.
  3. Opaque 400/422 bodies (e.g., `"Invalid request payload"`) may omit the exact rejected field name.
- **Mitigation:**
  - Proactively omit `top_p` whenever `is_claude_model_id(model)` is True (both backend and browser relay).
  - Handle **both HTTP 400 and HTTP 422** in `complete_text_openai`, `_handle_openai_stream_error_status`, and `remoteProviderDriver.ts` (strictly *after* safety-filter and `tools_unsupported` checks).
  - Raise retry ceilings to `attempt < 7` (`complete_text_openai`), `for attempt in range(8):` / `if attempt == 7:` (`stream_chat_openai`), and `retryAttempt < 7` (`remoteProviderDriver.ts`).
  - In `next_bad_request_payload` / `nextBadRequestPayload`, after existing `stream_options` / `response_format` / `cache_control` / `reasoning` checks, unconditionally strip active sampler tiers in order (Tier 1: `dry_*`, `xtc_*`, `repeat_last_n` -> Tier 2: `min_p`, `top_k`, `repetition_penalty` -> Tier 3: `frequency_penalty`, `presence_penalty`, `top_p`), never stripping `temperature` or `max_tokens`.

### 4. Server vs. Browser Relay Parity, Ollama Fallthrough & Browser Probe `supported_parameters`
- **Trap:**
  1. Backend `llm_client.py:230-245` falls through from `try_stream_chat_ollama` to `stream_chat_openai`, and `remoteProviderDriver.ts:1290-1416` has a `driver === "ollama"` native `/api/chat` branch that falls through to `/v1/chat/completions`. Pre-translating `repeat_penalty` -> `repetition_penalty` before dispatch breaks one branch or the other.
  2. Browser-side `parseOpenRouterModels` and `parseAiHordeModels` in `remoteProviderDriver.ts:264-315` do not currently parse `supported_parameters`, unlike backend `openrouter_catalog.py` / `models.py`.
- **Mitigation:**
  - Backend resolves wire samplers **per transport** (`transport_ollama.py` uses Ollama keys; `transport_openai.py` uses OpenAI-compat keys).
  - `transport_relay.py` / `local_relay.py` forwards **canonical internal sampler keys** (retaining `repeat_penalty`, with dependent-parameter gating applied) in `RelayLlmOptions.samplers`, and each browser driver filters/maps for its own endpoint via `frontend/src/local/samplerFilter.ts` (`ollamaDriver.ts` and `remoteProviderDriver.ts`'s native Ollama branch emit `repeat_penalty`; `remoteProviderDriver.ts`'s OpenAI-compat branch and `webgpuDriver.ts` emit `repetition_penalty`).
  - Extract `supported_parameters` in `remoteProviderDriver.ts` (`parseOpenRouterModels`, `parseAiHordeModels`) via a helper in `samplerFilter.ts` so browser-stored providers share exact capability filtering with server providers.

### 5. Dependent Parameters, Over-Stacking & Named-Preset Drift
- **Trap:** Sending `dry_base: 1.75` when `dry_multiplier: 0` or `repeat_last_n: 128` when `repeat_penalty: 1.0` sends meaningless noise parameters; stacking high `frequency_penalty` + `presence_penalty` + `repeat_penalty` + `dry_multiplier` + `xtc_probability` simultaneously can hurt coherence; and keeping stale numeric fields inside `ProseSamplerConfig` when `preset` is `"balanced"`/`"anti_cliche"`/`"grounded"` can cause server/client divergence.
- **Mitigation:**
  - Gate dependent parameters in `resolve_sampler_values` / `resolve_wire_samplers` / `samplerFilter.ts` (`dry_base`/`dry_allowed_length` require `dry_multiplier > 0`; `xtc_threshold` requires `xtc_probability > 0`; `repeat_last_n` requires `repeat_penalty` present and `!= 1.0`).
  - Keep calibrated non-over-stacked canonical presets (`balanced`: `freq 0.10`, `pres 0.10`, `rep 1.03`, `dry 0.5`; `anti_cliche`: `freq 0.20`, `pres 0.25`, `rep 1.06`, `dry 0.8`, `xtc 0.10`).
  - Enforce `allow_inf_nan=False` on float `Field(...)`s and make `normalize_prose_samplers` overwrite/canonicalize fields strictly from `SAMPLER_PRESETS` whenever `preset` is a named preset.

### 6. Autosave Drift, Override Badges, Validity & Chapter Inheritance in Frontend
- **Trap:**
  1. `ProfilePreferencesTab.tsx` uses `serializeProfileModelPayload` (`profilePreferences.ts`) for autosave, `handleResetActor` for Actor reset, and `isActorOverridden` for the override pill. `serializeProfileModelPayload` currently serializes only `provider_id` and `model` for `chapter_actor_profile`, and `cloneModelRouting` shallow-copies `actor_profile` (sharing `samplers` references).
  2. `ProfileChapterBehaviorCard.tsx` computes `chapterModelChanged` by comparing only `provider_id` and `model`, missing `chapterActorProfile.samplers`, and receives `defaultActorProfile` which should reflect live draft `actorSamplers` for the inherit hint.
  3. Invalid numeric input inside Advanced Samplers must block autosave / Admin save / Routing Rule save via validity callbacks.
- **Mitigation:**
  - Canonicalize `samplers` via `canonicalizeSamplers()` inside `serializeProfileModelPayload` (`actor_profile`, `chapter_actor_profile`, `model_routing.rules[*].actor_profile`), deep-clone `samplers` in `cloneModelRouting`, and extract `isActorProfileOverridden` into `profilePreferences.ts` so `ProfilePreferencesTab.tsx` stays within its `992` LOC budget.
  - Update `handleResetActor`, `chapterModelChanged`, and `ChapterModelOverrideControl` toggle initialization (copying `fallbackProfile.samplers` cleanly).
  - Propagate `onValidityChange` from `ProseSamplerControl` -> `ModelDeck` / `RoutingRuleEditorModal` / `ProfileChapterBehaviorCard` / `AdminModelsTab`.

### 7. Contextual Help (`InfoTooltip` vs. `MechanicsHelpButton`) & Codex Article Count
- **Trap:** `MechanicsHelpButton` (`frontend/src/components/shared/MechanicsHelpButton.tsx:21`) renders `null` unless `onOpenHelp` is passed, and neither `ProfileModal` nor `AdminModal` receives `onOpenMechanicsHelp` (they also open on the Home Screen outside a campaign). Additionally, `codexGameMechanics.test.tsx:239` asserts `expect(MECHANICS_ARTICLES).toHaveLength(25)` and `MECHANICS_SUBCATEGORIES` has 7 fixed IDs.
- **Mitigation:**
  - Use `<InfoTooltip />` inside `ProseSamplerControl` (works everywhere, matches `RoutingRuleEditorModal` & `AdminModelsTab`).
  - Register the Codex reference article under existing subcategory `"directing"` (`MechanicsTopicId = "directing-prose-samplers"`), run `npm --prefix frontend run mechanics:export`, and update `codexGameMechanics.test.tsx` (`25` -> `26`).

### 8. Code-Size Budgets, CSS Partial Cap, `ModelCard` Flyout Containment & `dependency-cruiser`
- **Trap:**
  - `remoteProviderDriver.ts` (`1,549 / 1,549` LOC — **0 headroom**), `ProfilePreferencesTab.tsx` (`988 / 992` LOC — **4 LOC headroom**), `dependencies.py` (`854 / 904` LOC), and `09a-providers-and-model-deck.css` (`1,084 / 1,200` LOC — **116 LOC headroom**).
  - `ModelCard.tsx:117-132` closes the flyout on any `mousedown` outside `flyoutRef` and `shelfRef`; portaled tooltips or popovers inside `ProseSamplerControl` would immediately collapse the flyout on click.
  - `frontend/.dependency-cruiser.cjs` forbids `src/utils/` or `src/local/` from importing `src/components/`.
- **Mitigation:**
  - Place pure preset/capability helpers in `frontend/src/utils/samplerPresets.ts` and browser wire/400/probe helpers in `frontend/src/local/samplerFilter.ts` (keeping `remoteProviderDriver.ts <= 1,549` LOC).
  - Put new sampler CSS in a dedicated `frontend/src/styles/09d-prose-samplers.css` imported right after `09c-model-config-wizard.css` in `frontend/src/styles.css` (keeping `15-responsive.css` last).
  - Render all `ProseSamplerControl` elements and `<InfoTooltip />` inline (non-portaled) inside `flyoutRef`.
  - Keep `ProfilePreferencesTab.tsx` edits `<= 4` LOC (net-zero or shrinking via `isActorProfileOverridden` in `profilePreferences.ts`).
