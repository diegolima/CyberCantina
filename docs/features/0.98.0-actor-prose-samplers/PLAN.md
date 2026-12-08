---
feature: actor-prose-samplers
target_version: 0.98.0
epic: prose-anti-slop-and-samplers
github_issue: 13
document_type: plan
status: completed
last_updated: 2026-12-08
---

# Implementation Plan
## Actor Prose Samplers & Anti-Repetition Presets

**Epic:** [prose-anti-slop-and-samplers](../../epics/prose-anti-slop-and-samplers.md)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/actor-prose-samplers` (`feat/actor-prose-samplers`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Sampler Schema, Presets, Capability Filtering & Clerk Isolation
*(Keep `backend/app/dependencies.py <= 904 LOC`, respect `backend/tach.toml` — `app.config` -> `app.providers`, `app.engine.llm` never imports `app.db`, leaf `samplers.py` has zero `app.*` imports.)*

- [x] Create `backend/app/providers/samplers.py` (leaf module with zero `app.*` imports):
  - Define `SamplerPresetId`, `ProseSamplerConfig` (`allow_inf_nan=False` on float fields, strict bounds), canonical `SAMPLER_PRESETS` (`default`, `balanced`, `anti_cliche`, `grounded`), and `normalize_prose_samplers(...)` (canonicalizing `"default"` and empty `"custom"` to `None`, overwriting stale numeric fields when `preset` is a named preset).
  - Implement `resolve_sampler_values(config)` with dependent-parameter gating (`dry_base`/`dry_allowed_length` require `dry_multiplier > 0`; `xtc_threshold` requires `xtc_probability > 0`; `repeat_last_n` requires `repeat_penalty` present and `!= 1.0`).
  - Define provider capability ceilings (`OLLAMA_SAMPLER_KEYS`, `WEBGPU_SAMPLER_KEYS`, `OPENROUTER_SAMPLER_CEILING`, `AIHORDE_SAMPLER_KEYS`, `NANOGPT_SAMPLER_KEYS`, `OPENAI_COMPAT_SAMPLER_KEYS`) and `resolve_wire_samplers(samplers, *, target_format, provider_type, model, supported_parameters=None)` supporting `"ollama"` (`repeat_penalty`), `"openai"` (`repetition_penalty`), and `"canonical"` (`repeat_penalty`) plus the Claude `top_p` exclusion guard.
- [x] Create `backend/app/schemas/samplers.py` re-exporting `SamplerPresetId`, `ProseSamplerConfig`, `SAMPLER_PRESETS`, `normalize_prose_samplers` for schema/router consumers.
- [x] Update `backend/app/config.py`:
  - Add `samplers: ProseSamplerConfig | None = None` to `ModelProfile` with a `@field_validator` running `normalize_prose_samplers`.
- [x] Update `backend/app/providers/openrouter_catalog.py`:
  - Parse `supported_parameters` in `parse_openrouter_models_payload` onto `ProviderModelInfo.supported_parameters`.
- [x] Update `backend/app/providers/endpoint.py` and `backend/app/providers/resolver.py`:
  - Add `supported_parameters: tuple[str, ...] | None = None` to `ResolvedEndpoint`.
  - Populate `supported_parameters` inside `resolve_endpoint` from `record.cached_models` or `openrouter_catalog_service.get_cached_models_sync()` for `profile.model` (respecting `tach.toml` since `app.providers` already owns `ProviderStore` access).
- [x] Update `backend/app/dependencies.py` and `backend/app/engine/model_router.py`:
  - Strip `samplers=None` in `_resolve_effective_clerk_profile` (`dependencies.py`) whenever Clerk mirrors Actor or is not a separate model.
  - Explicitly set `"samplers": None` in `_derive_clerk_from_actor` (`model_router.py`) so `actor_and_clerk` routing rules never leak Actor samplers onto Clerk.
  - Verify `resolve_chapter_profile` preserves `base.samplers` cleanly when inheriting Primary or using `chapter_actor_profile`.

---

## Stage 2: Backend LLM Transports & Browser Relay Protocol
*(Preserve all existing monkeypatch seams on `llm_client.py` and `openai_compat.py`; keep Clerk, Classifier, structured JSON, and tool calls 100% untouched.)*

- [x] Update `backend/app/providers/openai_compat.py`:
  - Extend `OpenAICompatProvider.build_chat_payload` with optional `samplers: dict[str, int | float] | None = None` (injecting validated wire keys; omitting `top_p` for Claude models).
  - Extend `OpenAICompatProvider.next_bad_request_payload` (inherited by subclasses) with 3-tier deterministic sampler stripping (Tier 1: `dry_*`, `xtc_*`, `repeat_last_n`; Tier 2: `min_p`, `top_k`, `repetition_penalty`; Tier 3: `frequency_penalty`, `presence_penalty`, `top_p`) for HTTP 400/422 errors after `response_format` / `cache_control` / `reasoning` checks, handling opaque error bodies without ever stripping `temperature` or `max_tokens`.
- [x] Update `backend/app/engine/llm/discovery_and_target.py`:
  - Add `supported_parameters: tuple[str, ...] | None = None` to `CallTarget`, copying `endpoint.supported_parameters` (no `app.db` import).
  - Update `_build_ollama_options` to accept optional `samplers: dict[str, int | float] | None = None` and merge allowed Ollama keys (`top_p`, `min_p`, `top_k`, `frequency_penalty`, `presence_penalty`, `repeat_penalty`, `repeat_last_n`).
- [x] Update `backend/app/engine/llm/transport_ollama.py`, `transport_openai.py`, `transport_relay.py`, and `backend/app/engine/llm_client.py`:
  - Add `apply_samplers: bool = False` to `LLMClient.stream_chat` and `LLMClient.complete_text` (never passed by `complete_structured` or `complete_with_tools`).
  - Resolve transport-specific wire samplers (`target_format="ollama"` in `transport_ollama.py`, `target_format="openai"` in `transport_openai.py`, `target_format="canonical"` in `transport_relay.py`) only when `apply_samplers=True`.
  - Support **both HTTP 400 and HTTP 422** for payload fallback retries in `complete_text_openai` and `_handle_openai_stream_error_status` (strictly after safety-error checks), and raise retry ceilings (`attempt < 7` in `complete_text_openai`; `for attempt in range(8):` / `if attempt == 7:` in `stream_chat_openai`).
- [x] Update `backend/app/providers/local_relay.py`:
  - Accept optional `samplers: dict[str, int | float] | None = None` in `LocalRelayHub.complete` / `stream` and forward in `options["samplers"]` only when non-empty.
- [x] Update `backend/app/engine/phase4_prose.py` and `backend/app/engine/chapter_novelizer.py`:
  - Pass `apply_samplers=True` into `stream_chat` calls (using `inspect.signature` guards in **both** `phase4_prose.py` and `chapter_novelizer.py`).

---

## Stage 3: Frontend Types, Shared Preset Helpers, Browser Relay Drivers & Autosave
*(Respect `.dependency-cruiser.cjs` — place shared pure logic in `src/utils/` or `src/local/`, keep `src/types/` leaf-only, `remoteProviderDriver.ts <= 1,549 LOC`, and `ProfilePreferencesTab.tsx <= 992 LOC`.)*

- [x] Update `frontend/src/types/providers.ts`:
  - Add `SamplerPresetId`, `ProseSamplerConfig`, and `samplers?: ProseSamplerConfig | null` on `ModelProfile`.
- [x] Create `frontend/src/utils/samplerPresets.ts` (pure TS shared by `utils/`, `local/`, and `components/`):
  - Mirror Python's canonical preset table (`default`, `balanced`, `anti_cliche`, `grounded`, `custom`), field specs/bounds/descriptions, `canonicalizeSamplers(...)`, `resolveSamplerValues(...)`, `formatSamplersSummary(...)`, and provider capability matrix (`getSamplerCapabilities(...)`, `getUnsupportedActiveSamplers(...)`, Claude guard).
- [x] Update `frontend/src/utils/profilePreferences.ts`:
  - Deep-clone `samplers` inside `cloneModelRouting` and `extractDraftFromProfileSettings` (`actorSamplers`, `chapterActorProfile`).
  - Include `samplers: draft.actorSamplers` in `buildUserModelSettingsPayload`.
  - Canonicalize `samplers` via `canonicalizeSamplers` in `serializeProfileModelPayload` for `actor_profile`, `chapter_actor_profile`, and `model_routing.rules[*].actor_profile`.
  - Export `isActorProfileOverridden(...)` comparing canonicalized `samplers` alongside provider/model/temp/tokens/context so `ProfilePreferencesTab.tsx` stays `<= 992 LOC`.
- [x] Create `frontend/src/local/samplerFilter.ts` and update `frontend/src/local/{types,ollamaDriver,remoteProviderDriver,webgpuDriver}.ts`:
  - Add `samplers?: Record<string, number>` to `RelayLlmOptions` (`types.ts`).
  - In `samplerFilter.ts`: implement browser `supported_parameters` extraction for OpenRouter/AI Horde, Ollama/WebGPU/OpenAI-compat wire filtering (`repeat_penalty` -> `repetition_penalty` + Claude `top_p` guard + dependent-parameter gating), and 3-tier `stripNextSamplerTier` for `nextBadRequestPayload`.
  - Update `ollamaDriver.ts` (merge Ollama keys into `options`), `webgpuDriver.ts` (merge WebLLM keys into `chat.completions.create`), and `remoteProviderDriver.ts` (parse `supported_parameters` in `parseOpenRouterModels`/`parseAiHordeModels`, merge Ollama keys on `driver === "ollama"` native branch, merge OpenAI-compat keys on `buildChatPayload`, strip tiers on `400 || 422` with `retryAttempt < 7`).

---

## Stage 4: Progressive-Disclosure Sampler UI
*(Keep all `.tsx` files `<= 800 LOC`, `ProfilePreferencesTab.tsx <= 992 LOC`, all flyout controls non-portaled, and new CSS in `09d-prose-samplers.css`.)*

- [x] Create `frontend/src/styles/09d-prose-samplers.css` and import it in `frontend/src/styles.css` right after `09c-model-config-wizard.css` (keeping `15-responsive.css` last).
- [x] Create `frontend/src/components/models/NullableSamplerSlider.tsx`:
  - Slider + numeric input supporting `null` (`"Auto"`) state, clear-to-Auto button, disabled/muted `"Unsupported"` pill with reason tooltip when unsupported by current provider/model, and `onValidityChange` callback.
- [x] Create `frontend/src/components/models/ProseSamplerControl.tsx`:
  - Upfront 5-option segmented **Anti-Repetition Preset** bar (`Default` | `Balanced` | `Anti-Cliché` | `Grounded` | `Custom`) + 1-line preset description + inline `<InfoTooltip />` (non-portaled inside `flyoutRef`).
  - Conditional concise capability notice when the active preset uses parameters unsupported by the selected provider/model (including Claude `top_p` notice).
  - Collapsed-by-default `DisclosureSection` (`Advanced Samplers`) showing live summary when closed, two sub-groups when open (`Core Sampling & Repetition` and `Extended Anti-Slop: DRY & XTC`), auto-promotion to `"custom"` on slider change, `Reset to Default` action, and aggregated `onValidityChange`.
- [x] Wire `ProseSamplerControl` into Actor configuration surfaces (never Clerk/Classifier):
  - `frontend/src/components/models/ModelDeck.tsx` (Primary Actor card flyout, `actorSamplersValid` -> `actorInvalid`, append non-default preset label to `actorSummary`).
  - `frontend/src/components/auth/AdminModelsTab.tsx` (pass `actorSamplers` / `onActorSamplers`, pass live `actor_profile` to `ChapterModelOverrideControl`, track `chapterSamplersValid` in Save button disabled state).
  - `frontend/src/components/auth/ProfilePreferencesTab.tsx` (pass `actorSamplers` / `onActorSamplers`, update `handleResetActor` to reset `actorSamplers`, delegate `isActorOverridden` to `isActorProfileOverridden` in `profilePreferences.ts`, pass live `actorSamplers` on `defaultActorProfile` to `ProfileBehaviorCards`).
  - `frontend/src/components/auth/RoutingRuleEditorModal.tsx` (inside Target Actor box for `draft.actor_profile`, include `samplersValid` in `formInvalid`).
  - `frontend/src/components/auth/ChapterModelOverrideControl.tsx` & `ProfileChapterBehaviorCard.tsx` (copy `fallbackProfile.samplers` on toggle, render `ProseSamplerControl` when dedicated Chapter model is enabled or `"Prose samplers inherit Primary Actor preset (<Label>)."` hint when unchecked, update `chapterModelChanged` to compare canonicalized `samplers`, and propagate validity via `setFieldValidity("chapterSamplers", ...)`).

---

## Stage 5: In-App Codex Mechanics, Tests & Full Verification
- [x] Update `frontend/src/types/mechanics.ts` (`"directing-prose-samplers"`) and `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`subcategoryId: "directing"`), regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`, and update `frontend/src/components/__tests__/codexGameMechanics.test.tsx` (`toHaveLength(25)` -> `26`).
- [x] Add backend unit & integration tests (`backend/tests/test_prose_samplers.py`):
  - Preset canonicalization, bounds & `allow_inf_nan=False` validation, backward-compatible `ModelProfile` deserialization, dependent-parameter gating.
  - OpenRouter `supported_parameters` parsing + `resolve_endpoint` propagation + per-provider capability filtering + Claude `top_p` guard.
  - Multi-tier HTTP 400 and HTTP 422 fallback stripping in `openai_compat.py` / `transport_openai.py` (including combined `response_format` + `reasoning` + 3 sampler tiers and opaque error bodies).
  - Strict Actor-only gate: `stream_phase4_prose` / `stream_chapter_novelization` send samplers; `complete_structured`, `complete_with_tools`, `clerk_mirrors_actor=True`, `_derive_clerk_from_actor`, and Phase 1/3/5 send zero sampler fields.
  - Relay canonical `samplers` forwarding in `transport_relay.py`.
- [x] Add frontend unit & SSR tests (`frontend/src/components/models/__tests__/proseSamplers.test.tsx` and `frontend/src/local/__tests__/samplerFilter.test.ts`):
  - Preset switching, auto-promotion to `custom`, `canonicalizeSamplers` equivalence in `serializeProfileModelPayload`, `isActorProfileOverridden`, and `cloneModelRouting` isolation.
  - `ProseSamplerControl` SSR assertions (5 presets upfront, collapsed `Advanced Samplers`, provider capability notice, unsupported field muting, validity propagation).
  - Browser drivers (`ollamaDriver`, `remoteProviderDriver` both native Ollama + OpenAI-compat + `400`/`422` tier stripping + browser `supported_parameters` parsing, `webgpuDriver`).
- [x] Run full verification suite inside `.worktrees/actor-prose-samplers`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
  - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Stage 6: Sibling Wiki Updates (Applied at Merge Time)
*(Per `AGENTS.md`, apply and verify in `../cybercantina-wiki` on `master` when merging `feat/actor-prose-samplers` to `main`.)*
- [x] `../cybercantina-wiki/Providers-Models-and-Embeddings.md`: Document the **Anti-Repetition Preset** selector (`Default`, `Balanced`, `Anti-Cliché`, `Grounded`, `Custom`), the collapsed **Advanced Samplers** drawer (Core vs. DRY/XTC), provider support differences (Ollama, WebGPU, OpenRouter, AI Horde, llama.cpp/vLLM, Claude `top_p` rule), and automatic HTTP 400/422 fallback.
- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: Add a short cross-reference note linking repetitive prose mitigation to Actor Sampler Presets (alongside `@narrator:` prose guidance).
- [x] Verify `../cybercantina-wiki/_Sidebar.md` and `Home.md` remain accurate.
