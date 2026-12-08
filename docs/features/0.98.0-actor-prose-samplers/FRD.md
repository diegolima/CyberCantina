---
feature: actor-prose-samplers
target_version: 0.98.0
epic: prose-anti-slop-and-samplers
github_issue: 13
document_type: frd
status: completed
last_updated: 2026-12-08
---

# Feature Requirements Document (FRD)
## Actor Prose Samplers & Anti-Repetition Presets

**Status:** Completed (`0.98.0`)  
**Epic:** [prose-anti-slop-and-samplers](../../epics/prose-anti-slop-and-samplers.md)  
**GitHub Issue:** [#13](https://github.com/diegolima/CyberCantina/issues/13)  
**Scope:**
- **Backend:** `backend/app/providers/{samplers,endpoint,resolver,openrouter_catalog,openai_compat,local_relay}.py`, `backend/app/schemas/{samplers,provider}.py`, `backend/app/config.py`, `backend/app/dependencies.py`, `backend/app/engine/model_router.py`, `backend/app/engine/llm_client.py`, `backend/app/engine/llm/{discovery_and_target,transport_ollama,transport_openai,transport_relay}.py`, `backend/app/engine/{phase4_prose,chapter_novelizer}.py`, `backend/app/reference/game_mechanics_catalog.json`
- **Frontend:** `frontend/src/types/{providers,mechanics}.ts`, `frontend/src/local/{types,samplerFilter,ollamaDriver,remoteProviderDriver,webgpuDriver}.ts`, `frontend/src/utils/{samplerPresets,profilePreferences}.ts`, `frontend/src/components/models/{NullableSamplerSlider,ProseSamplerControl,ModelDeck}.tsx`, `frontend/src/components/auth/{AdminModelsTab,ProfilePreferencesTab,RoutingRuleEditorModal,ChapterModelOverrideControl,ProfileChapterBehaviorCard}.tsx`, `frontend/src/components/world/mechanics/mechanicsCatalog.ts`, `frontend/src/styles.css`, `frontend/src/styles/09d-prose-samplers.css`

---

## 1. Problem Statement

CyberCantina's Phase 4 narrative prose (`stream_phase4_prose`) and Chapter Novelization (`stream_chapter_novelization`) currently expose only `temperature` and `max_tokens` (plus Ollama `context_size` and `keep_alive_minutes`) on `ModelProfile`. Local and cloud roleplay models frequently fall into repetitive "AI slop" patterns—overusing stock metaphors, recycling sentence openers, and echoing recent phrasing—even at tuned temperatures.

Rather than embedding heavy offline fine-tuning stacks (`auto-antislop`) or non-streaming `/v1/completions` backtracking proxies (`antislop-vllm`) that break SSE streaming, prompt caching, and closed APIs, CyberCantina can pass **engine-native decoding and anti-repetition parameters** (`top_p`, `min_p`, `top_k`, `frequency_penalty`, `presence_penalty`, `repeat_penalty`, `repeat_last_n`, plus extended `DRY` and `XTC` samplers) directly to the inference backend.

However, exposing a dozen raw sampling sliders upfront would overwhelm most users, and different backends support different parameter subsets. We need an approachable **Preset-first, Progressive-Disclosure UX** backed by capability filtering and automatic HTTP 400/422 fallback across all 7 CyberCantina provider types.

---

## 2. Goals & Non-Goals

### Goals
1. **Approachable Preset-First UX (`Default` / `Balanced` / `Anti-Cliché` / `Grounded` / `Custom`):** Put a single 5-option segmented Preset selector + 1-line description upfront on Actor model configuration surfaces, while keeping all 12 Core + Extended sampler sliders tucked inside a collapsed-by-default `DisclosureSection` (`Advanced Samplers`).
2. **Strict Actor-Only Scope:** Attach `samplers: ProseSamplerConfig | None = None` to `ModelProfile`, surfacing controls only for **Primary Actor** (Admin Models + User Profile Model Deck), **Routing Rule Target Actor** (`RoutingRuleEditorModal`), and **Chapter Novelization Actor** (`ChapterModelOverrideControl`). Never expose or apply creative/anti-repetition samplers to Clerk, Routing Classifier, structured JSON (`complete_structured`), or tool-calling (`complete_with_tools`) calls.
3. **Full 7-Provider Coverage & Capability Filtering:** Support `ollama`, `browser_ollama`, `webgpu`, `openrouter`, `aihorde`, `nanogpt`, and generic `openai_compat` (e.g., llama.cpp server, vLLM, KoboldCpp, LM Studio, OpenAI). Filter out unsupported parameters per provider/model (including parsing OpenRouter's `supported_parameters` catalog field on both server and browser probes, plus guarding Claude's `temperature` vs. `top_p` rule), while surfacing a concise notice when a preset skips unsupported parameters on the selected backend.
4. **Resilient Multi-Tier HTTP 400/422 Fallback:** Automatically strip rejected sampler groups in deterministic tiers on HTTP 400 or HTTP 422 across both backend (`openai_compat.py` + `transport_openai.py`) and browser-local (`remoteProviderDriver.ts`) OpenAI-compatible transports so no valid turn ever fails because an upstream gateway rejects `dry_*`, `xtc_*`, `min_p`, etc.
5. **Zero-Overhead Backward Compatibility:** When `samplers` is `None` or `preset == "default"`, emit zero extra wire fields; existing `cantina_settings.json`, SQLite `user_model_settings`, and existing tests remain 100% unchanged.

### Non-Goals
- Applying prose samplers to Clerk, Phase 1 classifier, Phase 3 cognition, Phase 5 clerk/CARE, GM Talk, or Chapter metadata extraction.
- Exposing a raw `logit_bias` token-ID editor.
- Modifying Zone 1–3 prompts or adding static negative-prompt ban lists.
- Per-turn or per-campaign sampler overrides (deferred unless future demand justifies it).
- Campaign text repetition/slop diagnostics (covered separately in Epic Increment 2: `campaign-slop-diagnostics`).

---

## 3. Canonical Data Model & Presets

### 3.1 Schema (`backend/app/providers/samplers.py`, re-exported via `backend/app/schemas/samplers.py`)
Placed in a zero-upward-import leaf module `backend/app/providers/samplers.py` (satisfying `tach.toml` where `app.config` depends on `app.providers` and `app.schemas` depends on `app.config`) and re-exported from `backend/app/schemas/samplers.py`:

```python
SamplerPresetId = Literal["default", "balanced", "anti_cliche", "grounded", "custom"]
```

`ProseSamplerConfig(BaseModel)` fields (all numeric fields `None` by default, rejecting non-finite `NaN`/`inf` floats via `allow_inf_nan=False` on float `Field(...)` declarations):

| Group | Field | Type & Bounds | Wire Name (Ollama) | Wire Name (OpenAI-compat / Relay) |
|---|---|---|---|---|
| Preset | `preset` | `SamplerPresetId = "default"` | — | — |
| Core | `top_p` | `float \| None` (`0.05 .. 1.0`) | `top_p` | `top_p` |
| Core | `min_p` | `float \| None` (`0.0 .. 0.5`) | `min_p` | `min_p` |
| Core | `top_k` | `int \| None` (`0 .. 200`) | `top_k` | `top_k` |
| Core | `frequency_penalty` | `float \| None` (`-2.0 .. 2.0`) | `frequency_penalty` | `frequency_penalty` |
| Core | `presence_penalty` | `float \| None` (`-2.0 .. 2.0`) | `presence_penalty` | `presence_penalty` |
| Core | `repeat_penalty` | `float \| None` (`0.8 .. 2.0`) | `repeat_penalty` | `repetition_penalty` (OpenAI-compat/WebGPU) / `repeat_penalty` (canonical relay) |
| Core | `repeat_last_n` | `int \| None` (`0 .. 2048`) | `repeat_last_n` | `repeat_last_n` |
| Extended (DRY) | `dry_multiplier` | `float \| None` (`0.0 .. 5.0`) | *(unsupported)* | `dry_multiplier` |
| Extended (DRY) | `dry_base` | `float \| None` (`1.0 .. 4.0`) | *(unsupported)* | `dry_base` |
| Extended (DRY) | `dry_allowed_length` | `int \| None` (`1 .. 20`) | *(unsupported)* | `dry_allowed_length` |
| Extended (XTC) | `xtc_probability` | `float \| None` (`0.0 .. 1.0`) | *(unsupported)* | `xtc_probability` |
| Extended (XTC) | `xtc_threshold` | `float \| None` (`0.0 .. 0.5`) | *(unsupported)* | `xtc_threshold` |

`ModelProfile` (`backend/app/config.py`) adds:
```python
samplers: ProseSamplerConfig | None = Field(
    default=None,
    description="Optional prose-only decoding & anti-repetition sampler configuration (ignored for Clerk/Classifier).",
)
```

### 3.2 Canonical Preset Table
When `preset != "custom"`, `resolve_sampler_values(config)` resolves directly from this canonical table (staying identical between Python and TypeScript `samplerPresets.ts`):

| Preset ID | Label | Intended Use | Canonical Values |
|---|---|---|---|
| `default` | **Default** | Provider / model defaults (no extra parameters sent) | All `None` |
| `balanced` | **Balanced** | Subtle anti-repetition without flattening character voice (good everyday starting point) | `min_p=0.05`, `frequency_penalty=0.10`, `presence_penalty=0.10`, `repeat_penalty=1.03`, `repeat_last_n=128`, `dry_multiplier=0.5`, `dry_base=1.75`, `dry_allowed_length=2` |
| `anti_cliche` | **Anti-Cliché** | Stronger sequence-repetition breaking (DRY + light XTC + penalties) for trope-heavy models | `min_p=0.06`, `frequency_penalty=0.20`, `presence_penalty=0.25`, `repeat_penalty=1.06`, `repeat_last_n=256`, `dry_multiplier=0.8`, `dry_base=1.75`, `dry_allowed_length=2`, `xtc_probability=0.10`, `xtc_threshold=0.15` |
| `grounded` | **Grounded** | Tighter tail truncation & mild penalties for crisp, focused dialogue/action | `top_p=0.85`, `min_p=0.08`, `frequency_penalty=0.08`, `presence_penalty=0.05`, `repeat_penalty=1.03`, `repeat_last_n=64` |
| `custom` | **Custom** | User-edited values from the Advanced Samplers drawer | Uses explicit non-`None` fields from `ProseSamplerConfig` |

**Normalization & Dependent-Parameter Rules:**
- `normalize_prose_samplers(cfg)`:
  - If `cfg is None`: returns `None`.
  - If `cfg.preset == "default"`: returns `None` (canonicalized so `None` and `{preset: "default"}` compare identically for override detection, autosave signatures, and routing equality).
  - If `cfg.preset` is `"balanced"`, `"anti_cliche"`, or `"grounded"`: discards any stale numeric overrides and sets the canonical preset values (single source of truth).
  - If `cfg.preset == "custom"`: keeps explicit non-`None` validated fields (if all 12 numeric fields are `None`, normalizes to `None`).
- **Dependent-Parameter Gating (`resolve_sampler_values` / `resolve_wire_samplers` / `samplerFilter.ts`):**
  - Omit `dry_base` and `dry_allowed_length` whenever `dry_multiplier` is `None` or `<= 0.0`.
  - Omit `xtc_threshold` whenever `xtc_probability` is `None` or `<= 0.0`.
  - Omit `repeat_last_n` whenever `repeat_penalty` is `None` or `== 1.0`.

---

## 4. Provider Capability Matrix, Wire Mapping & Fallback

### 4.1 Provider Capability Ceiling
| Provider Type | Transport | Supported Wire Keys | Notes |
|---|---|---|---|
| `ollama` / `browser_ollama` (native `/api/chat`) | Ollama `options` | `top_p`, `min_p`, `top_k`, `frequency_penalty`, `presence_penalty`, `repeat_penalty`, `repeat_last_n` | DRY/XTC omitted cleanly; shown as unsupported in UI notice. |
| `webgpu` | WebLLM `chat.completions.create` | `top_p`, `frequency_penalty`, `presence_penalty`, `repetition_penalty` | WebLLM MLC engine subset; `min_p`, `top_k`, `repeat_last_n`, DRY/XTC omitted. |
| `openrouter` | `/chat/completions` | Ceiling: `top_p`, `min_p`, `top_k`, `frequency_penalty`, `presence_penalty`, `repetition_penalty` | Parse `supported_parameters` in `openrouter_catalog.py` AND browser `remoteProviderDriver.ts`; when model advertises `supported_parameters`, intersect against it. |
| `aihorde` | `/chat/completions` | Ceiling: `top_p`, `min_p`, `top_k`, `frequency_penalty`, `presence_penalty`, `repetition_penalty`, `repeat_last_n`, `dry_multiplier`, `dry_base`, `dry_allowed_length`, `xtc_probability`, `xtc_threshold` | Parse `supported_parameters` in both `models.py` and browser `remoteProviderDriver.ts`; intersect when non-empty. |
| `nanogpt` | `/chat/completions` | `top_p`, `min_p`, `top_k`, `frequency_penalty`, `presence_penalty`, `repetition_penalty` | Subject to Claude guard + 400/422 fallback. |
| `openai_compat` (llama.cpp, vLLM, KoboldCpp, OpenAI, custom) | `/chat/completions` | All 12 Core + Extended (`top_p`, `min_p`, `top_k`, `frequency_penalty`, `presence_penalty`, `repetition_penalty`, `repeat_last_n`, `dry_multiplier`, `dry_base`, `dry_allowed_length`, `xtc_probability`, `xtc_threshold`) | Supports local llama.cpp/vLLM/KoboldCpp DRY & XTC out of the box; strict cloud endpoints trigger instant HTTP 400/422 tier stripping on first call. |

**Claude Guard (`is_claude_model_id(model)`):** Whenever `temperature` is present in the request payload (which CyberCantina always sends), omit `top_p` on Claude model IDs across `openai_compat` / `openrouter` / `nanogpt` / browser relay so Anthropic-compatible gateways never reject `temperature` + `top_p` together.

**Per-Transport Fallthrough:** Native Ollama transports (`transport_ollama.py`, `ollamaDriver.ts`, and `remoteProviderDriver.ts`'s `driver === "ollama"` native branch) map to Ollama `options` (`repeat_penalty`). Whenever Ollama falls through to OpenAI-compat (`transport_openai.py` or `remoteProviderDriver.ts`'s `/v1/chat/completions` fallback), resolve OpenAI-compat wire keys (`repetition_penalty`) for that request.

### 4.2 Deterministic Multi-Tier HTTP 400/422 Fallback
When an OpenAI-compatible server returns **HTTP 400 or HTTP 422** (after safety-filter, `tools_unsupported`, `stream_options`, `response_format`, `cache_control`, and `reasoning` checks), `next_bad_request_payload` (in both `backend/app/providers/openai_compat.py` and `frontend/src/local/samplerFilter.ts` called by `remoteProviderDriver.ts`) strips active sampler keys deterministically in 3 ordered tiers before failing—handling both explicit parameter-error bodies and opaque validation messages whenever sampler keys are present:
1. **Tier 1 (Extended / llama.cpp-specific):** `dry_multiplier`, `dry_base`, `dry_allowed_length`, `xtc_probability`, `xtc_threshold`, `repeat_last_n`
2. **Tier 2 (Open-weights OpenAI extensions):** `min_p`, `top_k`, `repetition_penalty`
3. **Tier 3 (Standard OpenAI penalties & top_p):** `frequency_penalty`, `presence_penalty`, `top_p`

Never strip `temperature` or `max_tokens`. Raise retry ceilings so existing payload retries + all 3 sampler tiers never exhaust prematurely:
- `complete_text_openai`: `attempt < 7`
- `stream_chat_openai`: outer `for attempt in range(8):` (re-raising on `attempt == 7`), checking `resp.status_code in (400, 422)` inside `_handle_openai_stream_error_status`
- `remoteProviderDriver.ts`: `retryAttempt < 7 && (resp.status === 400 || resp.status === 422)`

---

## 5. Strict Actor-Only Engine & Relay Wiring

1. **Opt-In `apply_samplers` Flag on `LLMClient`:**
   - `LLMClient.stream_chat(..., apply_samplers: bool = False)` and `LLMClient.complete_text(..., apply_samplers: bool = False)` default to `False`.
   - `complete_structured` and `complete_with_tools` **never** pass `apply_samplers=True`.
   - `stream_phase4_prose` (`backend/app/engine/phase4_prose.py`) and `stream_chapter_novelization` (`backend/app/engine/chapter_novelizer.py`) pass `apply_samplers=True` (both guarded with `inspect.signature` matching `cache_breakpoints`, so monkeypatched fake clients in existing tests keep working).
2. **Clerk Isolation (`dependencies.py` & `model_router.py`):**
   - In `_resolve_effective_clerk_profile` (`backend/app/dependencies.py`), whenever `mirror=True` or `not is_separate_clerk_model`, force `samplers=None` on the returned Clerk profile.
   - In `_derive_clerk_from_actor` (`backend/app/engine/model_router.py`), explicitly set `"samplers": None` in `actor_profile.model_copy(update={...})` so routed `actor_and_clerk` turns with no separate `clerk_profile` never leak Actor samplers onto Clerk.
3. **Chapter Novelization Inheritance (`backend/app/dependencies.py`):**
   - In `resolve_chapter_profile`: when `actor_override` is `None`, `base = eff.actor` already carries Primary Actor's `samplers`; when `chapter_actor_profile` is set, its own `samplers` applies (and `chapter_temperature` / `chapter_max_tokens` / `ctx` still override only temperature, max tokens, and context size).
4. **OpenRouter / AI Horde `supported_parameters` Propagation (`tach.toml`-safe):**
   - `backend/app/providers/endpoint.py`: add `supported_parameters: tuple[str, ...] | None = None` to `ResolvedEndpoint`.
   - `backend/app/providers/resolver.py`: inside `resolve_endpoint` (already in `app.providers` with `ProviderStore` access), populate `supported_parameters` for the selected `profile.model` from `record.cached_models` or `openrouter_catalog_service.get_cached_models_sync()` (falling back to `None` when unknown).
   - `backend/app/engine/llm/discovery_and_target.py`: add `supported_parameters: tuple[str, ...] | None = None` to `CallTarget`, copying `endpoint.supported_parameters`. (`app.engine.llm` never imports `app.db`.)
5. **Browser Relay Protocol (`local_relay.py`, `transport_relay.py`, `frontend/src/local/`):**
   - `transport_relay.py` resolves **canonical internal sampler keys** (via `resolve_canonical_samplers(active_profile)` with dependent-parameter gating, retaining `repeat_penalty`) when `apply_samplers=True`, and forwards them in `RelayLlmOptions.samplers?: Record<string, number>` (omitted when empty).
   - Each browser driver maps canonical keys to its own wire format via `frontend/src/local/samplerFilter.ts`:
     - `ollamaDriver.ts` (and `remoteProviderDriver.ts`'s `driver === "ollama"` native `/api/chat` branch): merge allowed Ollama keys (`top_p`, `min_p`, `top_k`, `frequency_penalty`, `presence_penalty`, `repeat_penalty`, `repeat_last_n`) into `options`.
     - `webgpuDriver.ts`: merge `top_p`, `frequency_penalty`, `presence_penalty`, `repetition_penalty` (from `repeat_penalty`) into `engine.chat.completions.create(...)`.
     - `remoteProviderDriver.ts` (`/chat/completions` branch): filter by provider ceiling + model `supported_parameters` (if available) + Claude guard, map `repeat_penalty` -> `repetition_penalty`, and apply 3-tier HTTP 400/422 stripping in `nextBadRequestPayload`.

---

## 6. Frontend UX Specification (Progressive Disclosure)

### 6.1 `ProseSamplerControl` Component (`frontend/src/components/models/ProseSamplerControl.tsx`)
Mounted strictly on Actor prose surfaces (rendered non-portaled inside containers so `ModelCard`'s outside-click listener never dismisses the flyout while adjusting controls):
1. **Model Deck — Primary Actor Card** (`ModelDeck.tsx`, shared by `AdminModelsTab.tsx` and `ProfilePreferencesTab.tsx`):
   - Upfront **Anti-Repetition Preset** segmented pill bar (`Default` | `Balanced` | `Anti-Cliché` | `Grounded` | `Custom`) positioned cleanly inside the Actor card flyout below Temperature / Max tokens (and Context size / Keep-alive), paired with an `<InfoTooltip />` explaining presets vs. model temperature.
   - 1-line description beneath the preset pills explaining what the active preset does.
   - Concise amber info note *only* when the active preset includes parameters the selected provider/model does not support (e.g., *"DRY & XTC aren't supported on Ollama — frequency/presence/repeat penalties and Min-P still apply."*).
   - Collapsed-by-default `DisclosureSection` titled **`Advanced Samplers`** with a live collapsed summary (e.g. `"Default (Provider)"` or `"Min-P 0.05 · Freq 0.10 · DRY 0.5"`).
   - Expanded drawer renders two clean sub-groups:
     - **Core Sampling & Repetition:** `Top-P`, `Min-P`, `Top-K`, `Frequency Penalty`, `Presence Penalty`, `Repeat Penalty`, `Repeat Last N`.
     - **Extended Anti-Slop (llama.cpp / vLLM / AI Horde):** `DRY Multiplier`, `DRY Base`, `DRY Allowed Length`, `XTC Probability`, `XTC Threshold`.
   - Each control uses `NullableSamplerSlider`: shows `"Auto"` when `null` (omitted from wire payload) with a small clear-to-Auto reset (`×`) when set, and an explicit muted `"Unsupported by provider"` pill + `disabled` state when the selected provider/model ceiling excludes that parameter (preserving saved values if switching back to a capable provider).
   - Adjusting any slider while on a named preset (`Default`/`Balanced`/`Anti-Cliché`/`Grounded`) promotes `preset` to `"custom"` seeded from that preset's canonical values.
   - Clicking **`Reset to Default`** clears all custom overrides back to `Default` (`null`).
   - Primary Actor collapsed `actorSummary` appends `· <PresetLabel>` whenever `preset !== "default"`.
   - Validity state propagates via `onValidityChange` -> `ModelDeck` (`actorInvalid`), `ProfilePreferencesTab` (`modelsDeckInvalid`), and `AdminModelsTab` (Save disabled state).
2. **Routing Rule Editor** (`RoutingRuleEditorModal.tsx`):
   - Renders `ProseSamplerControl` inside the **Target Actor (Prose) Model** box (after Temperature / Max tokens / Context ceiling), propagating validity into `formInvalid`, never inside the Clerk section.
3. **Chapter Novelization** (`ChapterModelOverrideControl.tsx` + `ProfileChapterBehaviorCard.tsx` / `AdminModelsTab.tsx`):
   - When `Use dedicated Chapter Novelization model` is checked (`value != null`), renders `ProseSamplerControl` for `chapter_actor_profile` (propagating validity into `ProfileChapterBehaviorCard` / `AdminModelsTab`).
   - When unchecked (`value == null`), renders a subtle 1-line hint: `"Prose samplers inherit your Primary Actor preset (<Label>)."` (using live Primary `actorSamplers` in `ProfilePreferencesTab` and `AdminModelsTab`).

### 6.2 In-App Game Mechanics Codex Sync
- Add `MechanicsTopicId`: `"directing-prose-samplers"` under the existing `"directing"` subcategory in `frontend/src/types/mechanics.ts` and `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (keeping `MECHANICS_SUBCATEGORIES` at 7), explaining the 4 built-in presets, Core vs. DRY/XTC parameters, and provider differences.
- Regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export` and update `frontend/src/components/__tests__/codexGameMechanics.test.tsx` article count (`25` -> `26`).

---

## 7. Acceptance Criteria

1. Selecting `Balanced`, `Anti-Cliché`, `Grounded`, or `Custom` on Primary Actor, a Routing Rule's Actor, or a dedicated Chapter Actor persists cleanly across page reloads (both Admin System Settings and User Profile Preferences), and Reset / override badges reflect `samplers` changes accurately.
2. Editing any Advanced slider auto-switches the preset to `Custom` without losing sibling values from the prior preset; clicking `Default` emits zero extra fields on wire requests (`samplers: null`).
3. Phase 4 prose streaming (`stream_phase4_prose`) and Chapter Novelization (`stream_chapter_novelization`) send capability-filtered sampler parameters for all 7 provider types, while Phase 1, Phase 3, Phase 5, Clerk (including `clerk_mirrors_actor=True` and routed `_derive_clerk_from_actor`), Classifier, and tool calls send **zero** sampler fields.
4. Claude models never receive both `temperature` and `top_p`; OpenAI-compatible gateways that return HTTP 400 or HTTP 422 on `dry_*`/`xtc_*`/`min_p`/`top_k` transparently retry across tiers and stream without failing the turn.
5. `ProfilePreferencesTab` autosave does not trigger spurious saves when toggling between `null` and `{ preset: "default" }`, and does trigger saves when changing `chapter_actor_profile.samplers` or `model_routing.rules[*].actor_profile.samplers`.
6. All backend checks (`ruff`, `tach check`, `pytest`), frontend checks (clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`), `check_code_budgets.py --check`, and `generate_arch_docs.py --check` pass.
