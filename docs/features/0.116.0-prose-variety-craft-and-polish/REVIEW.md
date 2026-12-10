---
feature: prose-variety-craft-and-polish
target_version: 0.116.0
document_type: review
status: completed
last_updated: 2026-12-10
---

# Pre-Implementation Architectural Review
## Prose Variety Craft, Capability-Aware Steering & Tracking Polish

**Status:** Completed (`0.116.0`)  
**Related Specs:** [FRD.md](FRD.md), [PLAN.md](PLAN.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. `ProvidersProvider` Context Scope Trap & `providersApi` Shapes (`W4`)
- **Trap:** `ProvidersProvider` (`frontend/src/components/providers/ProvidersContext.tsx`) is mounted only inside `ProfileModal`, `AdminModal`, and unit test wrappers—it is **not** mounted above `AppAuthenticatedWorkspace` or `ChatStage`. Calling `useProviders()` inside `ContextHealthProseTab.tsx` or `ProseGuidanceImpactPanel.tsx` would throw `"useProviders must be used inside <ProvidersProvider>."` at runtime whenever a user opens Context Health → Prose Variety. Additionally, `frontend/src/api/providers.ts` exports `providersApi.listProviders` (not `api.listProviders`), `LLMProvider` uses `type` (not `provider_type`), and neither `LLMProvider` nor `ModelProfile` stores `protocol` (which exists only on live `ProviderProbeResponse`).
- **Mitigation:**
  - Never call `useProviders()` inside `ContextHealthProseTab` or its children.
  - Resolve the active Actor `(providerId, providerType, model)` from `telemetry?.phases?.phase4_prose?.calls?.[0]` (which reflects per-campaign Model Routing overrides) falling back to `proseVarietyAuto?.actorProfile`, and lazily call `providersApi.listProviders(controller.signal).catch(() => [])` (imported from `../../api/providers`) inside a cancelled-guarded `useEffect` in `ContextHealthProseTab.tsx` **only** when `actorSamplerContext === undefined && initialDiagnostics === undefined && (actorProviderId || actorModel)`—preventing unmocked network requests in SSR/test renders.
  - Match the provider by `id` (falling back to unique `type === providerType` match when `provider_id` is absent) and call `resolveModelSupportedParameters(provider, undefined, model)` (verified compliant with `frontend/.dependency-cruiser.cjs`, since `modelPickerLogic.ts` imports only `../../types`). Pass `protocol: actorSamplerContext?.protocol ?? null` into `getSamplerCapabilities`.
  - Accept an optional `actorSamplerContext` override inside `ProseVarietyAutoModalConfig` (and directly on `ContextHealthProseTabProps` / `ProseGuidanceImpactPanelProps`) so Node-only SSR Vitest tests run deterministically without network calls.

### 2. Preserving `getSamplerCapabilities` Contract & Unprobed Claude Fallback (`W4`)
- **Trap:**
  - `frontend/src/components/models/__tests__/proseSamplers.test.tsx:237-246` explicitly asserts that `getSamplerCapabilities({ providerType: "openrouter", model: "anthropic/claude-3.7-sonnet" })` (without `supportedParameters`) flags only `["top_p", "repeat_last_n"]` as unsupported (leaving `frequency_penalty`, `presence_penalty`, `min_p`, `top_k`, `repeat_penalty` in `supported`). Mutating `getSamplerCapabilities` to hard-strip Claude penalties would break that test and diverge from `ProseSamplerControl` behavior.
  - Conversely, `OpenRouterProvider.persist_probed_models = False` (`backend/app/routers/providers.py:83-86`), and generic `openai_compat` gateways serving Claude may omit `supported_parameters`. Before OpenRouter's live catalog is cached or when `supported_parameters` is absent, `getSamplerCapabilities` still reports penalty keys in `supported`, which would mislead Claude users with `"Tune Actor Samplers"`.
- **Mitigation:**
  - Leave `getSamplerCapabilities` (`frontend/src/utils/samplerPresets.ts`) completely untouched.
  - Implement `resolveActorSamplerCta` in `frontend/src/components/chat/proseDiagnosticsHelpers.ts` as a pure layer on top of `getSamplerCapabilities`, fed by live `supportedParameters` from `providersApi.listProviders()` -> `resolveModelSupportedParameters`.
  - Inside `resolveActorSamplerCta`, when `caps.claudeTopPBlocked && !(actorContext.supportedParameters && actorContext.supportedParameters.length > 0)`, treat anti-repetition sampler support as absent (`hasDryXtc = false`, `hasPenalties = false`) so both probed (`supported_parameters` excluding penalties) and unprobed (`supported_parameters` omitted/`null`) Claude models fall through to `"Enable Auto Mode"` / `"Try Strict Auto Mode"` / muted temperature/prompt note.

### 3. Tight CI Code-Size Budgets (`scripts/check_code_budgets.py`)
- **Trap:** Key touched files have narrow headroom against CI caps (`<= 800` LOC `.ts`/`.tsx`, `<= 900` LOC `.css`, and baseline overrides in `scripts/code_budget_baseline.json`):
  - `frontend/src/components/chat/ContextHealthModal.tsx`: **`968 / 1,003` LOC (35 LOC headroom)**
  - `frontend/src/components/ChatStage.tsx`: **`768 / 800` LOC (32 LOC headroom)**
  - `frontend/src/styles/04d-prose-diagnostics.css`: **`835 / 900` LOC (65 LOC headroom)**
  - `backend/app/prompts/defaults.py`: `962` LOC (catalog-exempt in `scripts/code_budget_baseline.json`)
  - `backend/app/engine/affective/lexical.py`: `630 / 800` LOC
  - `backend/app/services/prose_diagnostics_impact.py`: `345 / 800` LOC
  - `frontend/src/components/chat/ContextHealthProseTab.tsx`: `628 / 800` LOC
- **Mitigation:**
  - Pass `telemetry={telemetry}` (1 line) to `ContextHealthProseTab` inside `ContextHealthModal.tsx` (`<= 3` net LOC) and carry `actorProfile` inside the existing `ProseVarietyAutoModalConfig` object (`ContextHealthZoneBar.tsx`).
  - Keep `ChatStage.tsx` edits to `<= 8` LOC (`editingTurn ? [] : proseVarietyAuto.autoEntries`, passing `actorProfile` into `proseVarietyAuto`, and `autoModePausedForEdit`).
  - Keep new rules in `frontend/src/styles/04d-prose-diagnostics.css` concise (`<= 35` LOC total) using existing `--accent-amber` / `--accent-violet` / `--text-muted` tokens and zero `!important`.

### 4. Affective & Prompt Test Compatibility (`W1`, `W2`)
- **Trap:** Existing tests assert exact demeanor strings or prompt structures, and `describe_pad_disposition` (`lexical.py:149, 154`) also injects `"Measured and self-possessed"` / `"keeping a careful, measured distance."` directly into `<internal_affective_state>` (`lexical.py:579`):
  - `backend/tests/test_affective_engine_math.py:403-418` asserts `"outwardly controlled" in masked.lower()` (from `lexical.py:265`) and `"visibly rattled" in cracked.lower()` (from `lexical.py:274`).
  - `backend/tests/test_affective_context_and_cognition.py:399` sets `"outward_demeanor": "Visibly shaken—breathing shallow, eyes darting with unmasked strain"` as a raw fixture value.
  - `backend/tests/test_dual_narrative_voice.py:51-52`, `backend/tests/test_prompts_and_presets.py:283-298`, and `backend/tests/test_audit_batch2_care_cognition.py:454-458` assert section headers and object-interaction anchors on `defaults.py`.
- **Mitigation:**
  - Update `describe_pad_disposition` (`L149`, `L154`) alongside `describe_outward_demeanor` and `_describe_composure_directive` in `lexical.py` while keeping `L265` (`"outwardly controlled"`) and the `"Visibly rattled"` prefix at `L274` intact.
  - Run `pytest tests/test_affective*.py tests/test_prompt*.py tests/test_dual_narrative_voice.py tests/test_audit_batch2_care_cognition.py tests/test_prose_*.py` immediately after editing `lexical.py` and `defaults.py`.
  - Define `_PROSE_CRAFT_VARIETY_BLOCK` once in `defaults.py` and interpolate it into `DEFAULT_ACTOR_ZONE1_SYSTEM`, `_STORYTELLER_CORE_DIRECTIVES`, and `NOVELISTIC_ACTOR_ZONE1` so there is zero duplicated prose-craft text and `FAST_CONCISE_*` stays untouched.
  - Verify `describe_pad_disposition`, `describe_outward_demeanor`, and `_describe_composure_directive` across a dense `(valence, arousal, dominance, composure)` sweep against both `prose_diagnostics_lexicon.VARIANT_INDEX` and forbidden tokens (`"jaw clenched"`, `"steady gaze"`, `"eyes darting"`, `"shoulders tense"`, `"measured"`, `"deliberate"`, `"unreadable"`).

### 5. Resolved Pattern Sparkline Status Isolation (`W9`)
- **Trap:** In `build_turn_trend_and_impacts` (`backend/app/services/prose_diagnostics_impact.py`), `patterns` is currently reused for three distinct purposes:
  1. `_build_turn_trend(..., patterns=patterns)` (per-turn `hit_count` bars),
  2. `_collect_impact_metadata(..., patterns=patterns)` (inferring category/term for cooldown/snoozed items), and
  3. `finding_ids = {hid for _, hid, _ in patterns}` (determining whether an impact card's status is `"active"` vs `"resolved"`).
  If resolved historical `applied_prose_hints` were appended directly to `patterns`, `finding_ids` would include them and every resolved impact card would wrongly flip back to `status = "active"`. Furthermore, if a `category == "diversity"` hint entered `trend_patterns`, `count_pattern_hits_in_sentences` would silently add `0` (or worse, miscount if ever changed).
- **Mitigation:**
  - Keep `patterns` and `finding_ids` strictly scoped to currently detected findings (`mannerisms`, `phrases`, `openers`).
  - Construct a separate `trend_patterns = list(patterns)` deduplicated by `hint_id`, appending only historical `applied_prose_hints` where `h.category in ("mannerism", "phrase", "opener")` (skipping `"diversity"`), resolving `(cat, term)` via `h.target_term` or `_infer_category_and_term(h.hint_id, {})`.
  - Pass `patterns=trend_patterns` **only** to `_build_turn_trend(...)`.

### 6. `Edit Last Turn` Attribution, 200-Char Truncation, Clear-All & Cancel Round-Trip (`W8`)
- **Trap:**
  - A saved turn might contain both `source === "auto"` hints (which `stripAutoGuidanceLinesForEdit` strips) and `source === "manual"` diagnostic hints (which remain in `savedGuidance`), plus free-form `@narrator:` lines or even two identical lines.
  - `extractAppliedProseHintsForSend` (`frontend/src/utils/proseGuidance.ts:326`) truncates persisted `hint_text` to `200` characters (`max_length=200`), whereas `prose_guidance` lines can exceed `200` characters (e.g., an edited diagnostic hint). Exact full-string comparison alone would miss those lines on `Edit Last Turn`.
  - Hydrating `Edit Last Turn` or clicking `Clear All` while editing must not trigger `onSnoozeAutoHints` against the active leaf's Auto hints or wipe `stashedDraftRef` when the user cancels edit.
- **Mitigation:**
  - `proseGuidanceEntriesFromSavedTurn` consumes each matched `applied_prose_hints` record (`source !== "auto"`) at most once: matching each retained manual line first by exact `normalizeNarratorHintText(line).toLowerCase()` and falling back to `normalizeNarratorHintText(line.slice(0, 200)).toLowerCase()`, restoring `diagnosticHintId`, `category`, `targetTerm`, and `label`, while leaving unmatched free-form lines unattributed (`source: "manual"`).
  - Suspending Auto entries in `ChatStage.tsx` via `autoEntries: editingTurn ? [] : proseVarietyAuto.autoEntries` is purely derived in render state: it triggers **zero** snooze mutations, guarantees `Clear All` during edit sees `visibleAutoEntriesRef.current === []` (clearing only the edited turn's manual rows without snoozing the active leaf's Auto hints), keeps `stashedDraftRef` intact, and immediately restores live Auto hints when `editingTurn` clears on cancel or submit.
  - Thread `autoModePausedForEdit?: boolean` cleanly through `UseProseGuidanceStateParams` -> `ChatComposerProseGuidanceProps` (`composerHelpers.ts`) -> `ComposerDrawers.tsx` -> `ProseGuidanceDrawer.tsx`, keeping `useProseGuidanceState.ts` invariants compatible with `frontend/src/components/chat/__tests__/proseGuidanceDrawer.test.tsx` (`setActiveTray((prev) => (prev === "prose_guidance" ? "none" : prev))` and `onClearAll: clearAllByUser`).

### 7. Node-Only Vitest & Clean-Room `tsc` Compliance
- **Trap:** Frontend tests run under Node without `jsdom` or `@types/node`. Any static `node:*` import or unguarded browser DOM access breaks Vitest or clean-room `tsc --typeRoots ./node_modules/@types --noEmit`.
- **Mitigation:**
  - Keep `resolveActorSamplerCta` and `proseGuidanceEntriesFromSavedTurn` pure TypeScript helpers, and test updated `ProseGuidanceImpactPanel`, `ProseAutoModeBar`, `ContextHealthProseTab`, and `ProseGuidanceDrawer` via `ReactDOMServer.renderToStaticMarkup`.
  - Run `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)` alongside `npm --prefix frontend test` and `npm --prefix frontend run arch:check`.

### 8. Auto Mode 20-Turn Window Pinning Semantics (`W9`)
- **Trap:** In `ContextHealthProseTab.tsx:149-157`, when `proseVarietyAuto` is provided, `activeAutoIdSet` (`Auto-active` badges and `N/3 active`) is pinned to `proseVarietyAuto.activeAutoHintIds` (derived from `bundle.prose_variety_summary`, which always evaluates the trailing `20` turns), whereas `analyze_campaign_prose(window=W)` slices `turns` to `W` (`10`, `20`, or `35`) for the modal's inspection findings and sparkline. Users switching to `Last 10` or `Last 35` can mistake this for a stale UI bug if unexplained.
- **Mitigation:**
  - Pass `selectedWindow={windowSize}` to `ProseAutoModeBar` and render the exact explanatory note `"Auto Mode stages hints from the trailing 20 turns"` whenever `autoModeEnabled && selectedWindow !== undefined && selectedWindow !== 20`.
