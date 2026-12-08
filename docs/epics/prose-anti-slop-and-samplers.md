---
epic: prose-anti-slop-and-samplers
status: completed
last_updated: 2026-12-08
github_project: https://github.com/users/diegolima/projects/2
github_milestone: https://github.com/diegolima/CyberCantina/milestone/3
---

# Epic: Prose Anti-Slop, Sampler Presets & Repetition Diagnostics

Living architectural north-star, cross-feature contracts, and implementation tracker for reducing repetitive AI prose ("slop", recurring body-language tics, formulaic sentence openers) in CyberCantina's Phase 4 storytelling and Chapter Novelization across all supported providers without sacrificing SSE streaming, 4-zone KV-cache efficiency, or lightweight CPU-only deployment.

---

## 1. Vision & Non-Goals

### Vision
Improve narrative prose variety and reduce cliché phrasing in CyberCantina through two complementary, cleanly decoupled capabilities:
1. **Actor Prose Samplers & Anti-Repetition Presets (`actor-prose-samplers`):** Expose server/engine-native decoding and anti-repetition controls (`top_p`, `min_p`, `top_k`, `frequency_penalty`, `presence_penalty`, `repeat_penalty`, `repeat_last_n`, plus extended `DRY` and `XTC` where supported) strictly on Actor prose profiles (`actor_profile`, Routing Rule `actor_profile`, and `chapter_actor_profile`). Present users with an approachable 5-option **Preset** selector (`Default`, `Balanced`, `Anti-Cliché`, `Grounded`, `Custom`) upfront and tuck fine-grained controls inside a collapsed **Advanced Samplers** drawer, automatically capability-filtered per provider with multi-tier HTTP 400 fallback.
2. **Campaign Slop & Repetition Diagnostics (`campaign-slop-diagnostics`):** Provide a clean-room, zero-ML-dependency pure-Python analyzer over a campaign's recent Phase 4 prose turns that surfaces over-represented n-grams, recurring character mannerisms/tics, and repetitive sentence openers across *any* provider (including closed cloud APIs that do not expose DRY/XTC samplers), with one-click actions to insert targeted, single-turn corrective hints into CyberCantina's existing ephemeral `@narrator:` prose guidance (`v0.72.0`).

### Explicit Non-Goals
- **No embedded GPU training or fine-tuning pipelines:** Tools like `auto-antislop` (PyTorch, CUDA, Unsloth, TRL, `flash-attn`, vLLM) remain strictly offline/external workflows whose output weights can simply be served through Ollama, llama.cpp, or vLLM as standard providers.
- **No inference-time `/v1/completions` backtracking proxies (`antislop-vllm`):** Backtracking proxies require `/v1/completions` + `top_logprobs` + local Hugging Face tokenizers (`AutoTokenizer(..., trust_remote_code=True)`), break live SSE token streaming, bypass Anthropic/OpenRouter prompt-cache control blocks, and fail on Claude, WebGPU, Browser Ollama, and AI Horde.
- **No creative/anti-repetition samplers on Clerk or Classifier calls:** Phase 1 intent/mechanics classification, Phase 3 structured cognition, Phase 5 memory clerks/CARE extraction, Chapter metadata synthesis, and native tool calls must remain strictly deterministic/schema-safe.
- **No raw `logit_bias` token-ID editors:** Token IDs differ across tokenizers and are unsuitable for multi-provider roleplay UX.
- **No static negative-prompt ban lists stuffed into Zone 1:** Large static "never say X" system lists waste KV-cache tokens on every turn and trigger "Pink Elephant" violations in smaller local models.

---

## 2. Shared Architectural Invariants & Contracts

Every child feature under this epic must honor these contracts:

1. **Zero-Overhead Default (`preset: "default"`):**
   - `ModelProfile.samplers` defaults to `None`.
   - Both `samplers = None` and `ProseSamplerConfig(preset="default")` emit **zero** additional decode fields onto Ollama, OpenAI-compatible, or Browser Relay wire payloads and preserve 100% backward compatibility with existing `cantina_settings.json`, SQLite `user_model_settings`, and `.zcc` / preset expectations.

2. **Strict Actor-Only Scope:**
   - Prose samplers apply **only** to Phase 4 narrative prose streaming (`stream_phase4_prose`) and Chapter Novelization prose streaming (`stream_chapter_novelization`) via explicit `apply_samplers=True` on `LLMClient.stream_chat`.
   - `complete_structured`, `complete_with_tools`, and non-prose `complete_text` calls **never** forward prose samplers, even if called with an Actor profile.
   - When `clerk_mirrors_actor = True`, `_resolve_effective_clerk_profile` strips `samplers` (`samplers=None`) from the mirrored Clerk profile so Clerk phases remain untouched.
   - When Chapter Novelization inherits Primary (`chapter_actor_profile is None` and no routing rule overrides it), it inherits the Primary Actor's `samplers` alongside `provider_id`/`model` (while keeping `chapter_temperature` and `chapter_max_tokens` authoritative for chapter length/heat).

3. **KV-Cache & SSE Streaming Preservation:**
   - Increment 1 alters decode sampling parameters only—zero prompt prefix bytes change, preserving 4-zone KV-cache hit rates and live token-by-token SSE streaming.
   - Increment 2 reads persisted turn prose out-of-band and injects user-accepted corrections **only** via the existing ephemeral Zone 4 `@narrator:` prose guidance channel (`PreTurnAnalysis.prose_guidance`), never mutating Zone 1–3 prefixes or turn memory.

4. **Provider-Capability Filtering & Safe HTTP 400 Fallback:**
   - Each provider adapter exposes an explicit capability matrix (`supported_samplers`), intersected with per-model `supported_parameters` when advertised (OpenRouter `/api/v1/models` and AI Horde `/v1/models`).
   - **Claude mutual-exclusion guard:** For Claude model IDs (`is_claude_model_id`), omit `top_p` whenever `temperature` is sent so Anthropic/OpenRouter endpoints do not reject requests with HTTP 400.
   - **Multi-tier HTTP 400 stripping:** Both backend (`openai_compat.py` + `transport_openai.py`) and browser-local (`remoteProviderDriver.ts`) OpenAI-compatible transports strip rejected sampler groups deterministically in tiers (Tier 1: extended `dry_*`, `xtc_*`, `repeat_last_n`; Tier 2: `min_p`, `top_k`, `repetition_penalty`; Tier 3: `frequency_penalty`, `presence_penalty`, `top_p`) without dropping valid `response_format`, `cache_control`, or `reasoning` fallbacks.

5. **Progressive-Disclosure UX Contract:**
   - Upfront UI exposes only a clean 5-option **Preset** selector (`Default`, `Balanced`, `Anti-Cliché`, `Grounded`, `Custom`) + a 1-line preset summary and concise capability notice if the active provider skips specific parameters (e.g., DRY/XTC on Ollama).
   - Fine-grained numeric sliders live inside a collapsed-by-default `DisclosureSection` (`Advanced Samplers`), grouped into **Core Sampling & Repetition** (`top_p`, `min_p`, `top_k`, `frequency_penalty`, `presence_penalty`, `repeat_penalty`, `repeat_last_n`) and **Extended Anti-Slop (DRY & XTC)** (`dry_multiplier`, `dry_base`, `dry_allowed_length`, `xtc_probability`, `xtc_threshold`).
   - Editing any advanced slider automatically switches `preset` to `"custom"` (seeded from the previously active preset's canonical values); selecting a named preset resets fields to that preset's canonical definition.

6. **Single-Source Typed Contracts & CI Budgets:**
   - Preset values and capability matrices must stay synchronized across Python (`backend/app/providers/samplers.py` / `schemas/samplers.py`) and TypeScript (`frontend/src/components/models/samplerPresets.ts` / `samplerCapabilities.ts`).
   - All new and modified modules must respect `tach check`, `dependency-cruiser` (`arch:check`), `mechanics:check`, and `scripts/check_code_budgets.py --check` (`<= 800 LOC` `.py`/`.ts`/`.tsx`, `<= 150 LOC` Python function, `<= 1200 LOC` CSS partial).

7. **Licensing & Clean-Room Hygiene:**
   - CyberCantina is licensed under **AGPL-3.0-or-later**. Zero code may be copied or vendored from `sam-paech/auto-antislop` or `sam-paech/antislop-vllm` (which carry no OSI license on GitHub). Increment 2's statistical n-gram/opener diagnostics are implemented clean-room in Python, informed conceptually by MIT-licensed `slop-forensics` ideas without external ML/NLTK dependencies.

---

## 3. Settled Decision Log

| Topic | Decision | Rationale |
|---|---|---|
| **External `auto-antislop` embedding** | **Rejected** (offline external training only) | Requires CUDA/PyTorch/Unsloth/vLLM, breaks SSE & KV-cache, lacks OSI license (`null`), and is orthogonal to runtime inference. |
| **Role scope (Increment 1)** | **Actor profiles only** (Primary Actor, Routing Rule `actor_profile`, Chapter Actor); keep Clerk & Classifier untouched | Preserves JSON Schema reliability and deterministic Phase 1/3/5 extraction while targeting prose quality directly. |
| **UX layout (Increment 1)** | **Upfront 5-preset picker** (`Default` / `Balanced` / `Anti-Cliché` / `Grounded` / `Custom`) + **collapsed `Advanced Samplers` drawer** | Avoids overwhelming casual users with 12 sliders while giving power users full manual tuning. |
| **Parameter scope & provider handling** | **Core + Extended (`DRY` / `XTC`)** with per-provider capability filtering + multi-tier HTTP 400 fallback | Delivers state-of-the-art anti-slop sampling on llama.cpp/vLLM/AI Horde backends while remaining resilient on Ollama, OpenRouter, WebGPU, and cloud APIs. |
| **`logit_bias` editor** | **Deferred / Out of scope** | Raw token IDs are model- and tokenizer-specific and fragile across CyberCantina's 7 provider types. |
| **Diagnostics channel (Increment 2)** | **Clean-room Python diagnostics -> ephemeral `@narrator:` chips** (no Zone 1 static ban lists) | Works on every provider (including Claude/OpenRouter) without KV-cache bloat or Pink Elephant prompt regressions. |

---

## 4. Feature Roadmap & Status

| # | Feature | Depends On | Status | GitHub Issue | Feature Package | Summary |
|---|---|---|---|---|---|---|
| 1 | Actor Prose Samplers & Anti-Repetition Presets | — | `completed` | [#13](https://github.com/diegolima/CyberCantina/issues/13) | [0.98.0-actor-prose-samplers](../features/0.98.0-actor-prose-samplers/) | `ProseSamplerConfig` on `ModelProfile`, 5 canonical presets, OpenRouter/AI Horde `supported_parameters` parsing, provider capability filtering, HTTP 400/422 fallback, Browser Relay parity, progressive-disclosure `ProseSamplerControl`, and Codex `Mechanics` docs. |
| 2 | Campaign Slop & Repetition Diagnostics | #1 (UX synergy; architecturally independent) | `completed` | [#14](https://github.com/diegolima/CyberCantina/issues/14) | [0.99.0-campaign-slop-diagnostics](../features/0.99.0-campaign-slop-diagnostics/) | Clean-room Python n-gram, body-tic, and sentence-opener repetition analyzer over recent Phase 4 turns with one-click `@narrator:` corrective guidance chips. |

---

## 5. Worktree & Merge Hygiene

- Every child feature links back via `epic: prose-anti-slop-and-samplers` in the YAML frontmatter of its `FRD.md`, `REVIEW.md`, and `PLAN.md`.
- Each child feature runs in its own isolated worktree (`scripts/worktree.sh create <slug>`) with its own approval gate and full verification pass.
- **Merge-time updates only:** Do **not** edit `docs/epics/prose-anti-slop-and-samplers.md` inside in-flight feature branches. Update the Feature Roadmap table (`status`, `Feature Package` link) and any newly settled decisions at merge time, and include `Closes #<N>` in the merge commit message when a linked GitHub issue exists.
