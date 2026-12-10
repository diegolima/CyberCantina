---
feature: prose-variety-craft-and-polish
target_version: 0.116.0
document_type: frd
status: completed
last_updated: 2026-12-10
---

# Feature Requirements Document (FRD)
## Prose Variety Craft, Capability-Aware Steering & Tracking Polish

**Status:** Completed (`0.116.0`)  
**Scope (Zero DB / API Schema Changes):**
- **Backend:**
  - `backend/app/engine/affective/lexical.py`
  - `backend/app/prompts/defaults.py`
  - `backend/app/services/prose_diagnostics_impact.py`
  - `backend/app/reference/game_mechanics_catalog.json` (regenerated via `npm --prefix frontend run mechanics:export`)
- **Frontend:**
  - `frontend/src/utils/proseGuidance.ts`
  - `frontend/src/components/chat/chatHelpers.tsx`
  - `frontend/src/components/chat/proseDiagnosticsHelpers.ts`
  - `frontend/src/components/chat/ContextHealthZoneBar.tsx`
  - `frontend/src/components/chat/ContextHealthModal.tsx`
  - `frontend/src/components/chat/ContextHealthProseTab.tsx`
  - `frontend/src/components/chat/proseDiagnostics/{ProseGuidanceImpactPanel,ProseAutoModeBar}.tsx`
  - `frontend/src/components/chat/composer/{composerHelpers.ts,ComposerDrawers.tsx}`
  - `frontend/src/components/chat/ProseGuidanceDrawer.tsx`
  - `frontend/src/components/chat/hooks/{useProseGuidanceState,useTurnEditAndActions}.ts`
  - `frontend/src/components/ChatStage.tsx`
  - `frontend/src/components/AppAuthenticatedWorkspace.tsx`
  - `frontend/src/components/world/mechanics/mechanicsCatalog.ts`
  - `frontend/src/styles/04d-prose-diagnostics.css`

---

## 1. Problem Statement

CyberCantina's anti-slop stack (`0.98.0` Actor Samplers, `0.99.0` Prose Variety Diagnostics, `0.114.0` Prose Guidance Drawer, and `0.115.0` Prose Variety Auto Mode & Impact Tracking) closes the diagnostics-to-steering loop without extra LLM calls or KV-cache churn. However, an end-to-end audit (`v0.115.0` / `da79e51`) identified five high-ROI, zero-schema gaps that reduce real-world effectiveness out of the box and on frontier cloud models:

1. **`W1` — Self-Priming Clichés in Zone 1 & Affective Lexical Strings:** `backend/app/engine/affective/lexical.py` injects static somatic clichés (`"jaw clenched, voice tight"`, `"steady gaze"`, `"eyes darting"`, `"shoulders tense"`, `"cadence, hands, and gaze"`, plus `"measured"`, `"deliberate"`, `"unreadable"` across `describe_pad_disposition`, `describe_outward_demeanor`, and `_describe_composure_directive`) into Zone 4 co-present `[Demeanor: ...]`, Phase 3 `PriorCognitionCue`, and `<internal_affective_state>`, while `backend/app/prompts/defaults.py` seeds `"clenched fists, darting eyes"`, `"Steady breath... deliberate silence... ragged breathing, voice breaks"` in Zone 1 Actor/Storyteller prompts. Those exact tokens collide with `jaw_tension`, `gaze_eyes`, and `breath_exhale` in `prose_diagnostics_lexicon.py`, creating a self-priming tug-of-war against `<prose_guidance>`.
2. **`W2` — Missing Turn-1 Positive Prose-Craft Guidance:** Zone 1 Actor and Storyteller prompts (`DEFAULT_ACTOR_ZONE1_SYSTEM`, `DEFAULT_ACTOR_STORYTELLER_ZONE1`, `NOVELISTIC_ACTOR_ZONE1`, `NOVELISTIC_ACTOR_STORYTELLER_ZONE1`) lack prose-variety, cadence, and closing-shape guidance, leaving Turns 1–5 (and all Auto-OFF turns) unsteered until repetition accumulates in the 12-turn Zone 3 verbatim window.
3. **`W4` — Cloud Sampler Dead-End CTA & Low Auto Mode Discoverability:** `ProseGuidanceImpactPanel.tsx` unconditionally displays `"Try Actor Samplers (DRY/XTC)"` on `low_effect` rows—even when the active Actor model (e.g., Claude on OpenRouter) strips DRY, XTC, and repetition penalties down to zero active anti-repetition parameters. Meanwhile, Auto Mode remains discoverable mainly inside Context Health even when prose variety degrades to `elevated`.
4. **`W8` — `Edit Last Turn` Attribution Loss & Child-Leaf Auto Hint Leakage:** `useTurnEditAndActions.ts` hydrates `hydrateProseGuidance(savedGuidance)` from plain text lines, stripping `diagnosticHintId`, `category`, `targetTerm`, and `label` from manually staged diagnostic hints on resend. Simultaneously, `useProseVarietyAutoState.ts` keeps feeding leaf-derived `active_auto_hints` into `combineProseGuidanceEntries` while `editingTurn !== null`, leaking child-turn Auto state onto its sibling replacement.
5. **`W9` — Resolved Patterns Vanish from Branch Trend Sparkline & Window Mismatch:** `build_turn_trend_and_impacts` in `prose_diagnostics_impact.py` builds `patterns` exclusively from *currently active* findings, so once guidance resolves a pattern its historical hit bars disappear from `ProseTrendSparkline` instead of showing the downward improvement curve. Additionally, `ProseAutoModeBar` does not clarify when the modal window (`10` or `35` turns) differs from Auto Mode's trailing `20`-turn evaluation window.

---

## 2. Goals & Non-Goals

### Goals
1. **Eliminate Self-Priming Clichés (`W1`):**
   - Replace prescribed cliché body-part props in `describe_pad_disposition`, `describe_outward_demeanor`, and `_describe_composure_directive` (`backend/app/engine/affective/lexical.py`) with observable behavioral/social states that have zero collisions with `prose_diagnostics_lexicon.VARIANT_INDEX` (and avoid `"measured"`, `"deliberate"`, `"unreadable"`).
   - Soften somatic cliché examples in `backend/app/prompts/defaults.py` (`DEFAULT_ACTOR_ZONE1_SYSTEM`, `_STORYTELLER_CORE_DIRECTIVES`, and `NOVELISTIC_ACTOR_ZONE1`), directing models to draw outward tells freshly from the character's habits and surroundings.
2. **Add Concise Turn-1 Positive Prose Craft (`W2`):**
   - Add a 3-bullet, strictly positive `=== PROSE CRAFT & VARIETY ===` block (~55–65 cached Zone 1 tokens) to `DEFAULT_ACTOR_ZONE1_SYSTEM`, `_STORYTELLER_CORE_DIRECTIVES` (covering both `DEFAULT_ACTOR_STORYTELLER_ZONE1` and `NOVELISTIC_ACTOR_STORYTELLER_ZONE1`), and `NOVELISTIC_ACTOR_ZONE1`, with zero negative cliché examples.
   - Explicitly exclude `FAST_CONCISE_ACTOR_ZONE1` and `FAST_CONCISE_ACTOR_STORYTELLER_ZONE1` to keep 8B latency/token budgets lean.
3. **Capability-Aware Impact Panel & Elevated 1-Click Auto Opt-In (`W4`, keeping Auto Default OFF):**
   - Keep `prose_auto_guidance_enabled = False` by default (explicit opt-in; never silently mutates Zone 4 prompts on new campaigns).
   - Make `ProseGuidanceImpactPanel` capability-aware via `getSamplerCapabilities` and a pure `resolveActorSamplerCta` helper so providers without DRY/XTC or repetition penalties never show `"Try Actor Samplers (DRY/XTC)"`, offering actionable alternatives (`"Enable Auto Mode"`, `"Try Strict Auto Mode"`, or a muted guidance/temperature note + `"Model Settings"`) instead.
   - Surface a 1-click **`Enable Auto Mode`** callout banner inside `ContextHealthProseTab` whenever `!effectiveAutoEnabled && diagnostics.overall_status === "elevated"` (keeping `ChatStageHeader` clean).
4. **Preserve `Edit Last Turn` Attribution & Isolate Leaf Auto Hints (`W8`):**
   - Restore `diagnosticHintId`, `category`, `targetTerm`, and `label` on manual diagnostic hints when hydrating `Edit Last Turn`.
   - Suspend leaf-derived `autoEntries` while `editingTurn !== null` and restore them cleanly upon edit cancel or submission.
5. **Preserve Resolved Patterns in Sparkline & Clarify 20-Turn Auto Window (`W9`):**
   - Include distinct tracked `applied_prose_hints` (`mannerism`, `phrase`, `opener`) from turns in the window when building `_build_turn_trend`, without altering `status == "resolved"` classification.
   - Show a subtle `"Auto Mode stages hints from the trailing 20 turns"` note inside `ProseAutoModeBar` when `autoModeEnabled && selectedWindow !== undefined && selectedWindow !== 20`.

### Non-Goals
- **No DB migrations or REST/SSE schema changes:** All existing Pydantic/TypeScript schemas remain unchanged.
- **No Auto Mode default flip:** `CampaignWorldSettings.prose_auto_guidance_enabled` stays `False` by default.
- **Deferred Audit Waves:** Structural/cadence diagnostics & single-word slop (`W3`), stem/window mannerism matching (`W5`), non-quoting opener/escalation hints (`W6`), Unicode tokenizer (`W10`), and HTTP 400 retry caching / Ollama truncation guard (`W7`) are out of scope for this feature package.
- **No changes to `getSamplerCapabilities`:** Existing provider/model capability detection in `frontend/src/utils/samplerPresets.ts` retains its exact contract.

---

## 3. Detailed Requirements

### 3.1 `W1` — De-Cliché `affective/lexical.py` & Soften Zone 1 Somatic Examples
1. **`backend/app/engine/affective/lexical.py`:**
   - Note exact injection points: `describe_outward_demeanor` feeds Zone 4 co-present cast `[Demeanor: ...]` (`zone4_ephemeral.py:356`) and Phase 3 `PriorCognitionCue.feeling_summary` (`cognition/runner.py:1075`), while `describe_pad_disposition` and `_describe_composure_directive` feed `<internal_affective_state>` (`lexical.py:567-581`).
   - Rewrite lines `149`, `154` in `describe_pad_disposition`, lines `258`, `268`, `274`, `275`, `277` in `describe_outward_demeanor`, and lines `287`, `292`, `296` in `_describe_composure_directive` to describe behavioral, conversational, and pacing states rather than prescribed body-part tics (eliminating `"jaw clenched, voice tight"`, `"steady gaze"`, `"eyes darting"`, `"shoulders tense"`, `"tension leaks into cadence, hands, and gaze"`, as well as `"measured"`, `"deliberate"`, `"unreadable"`, while preserving `"outwardly controlled"` at `L265` and `"Visibly rattled"` prefix at `L274` required by existing math tests):
     - `L149`: `"Steady and self-possessed"`
     - `L154`: `"Subdued, observant, and keeping a careful, guarded distance."`
     - `L258`: `"Outwardly calm, attentive, and unhurried"`
     - `L268`: `"Outwardly cool, poised, and hard to read"`
     - `L274`: `"Visibly rattled—openly sharp, clipped, and struggling to keep anger out of speech and action"`
     - `L275`: `"Visibly shaken—unsteady, rushed, and unable to hide mounting strain"`
     - `L277`: `"Visibly worn down—subdued, heavy-spirited, and struggling to hide quiet distress"`
     - `L287`: `"Ironclad self-control—keeping outward voice and bearing even despite high internal tension."`
     - `L292`: `"Guarded self-control—maintaining an even front, though sharp micro-reactions may slip under pressure."`
     - `L296`: `"Composure cracking—struggling to mask raw emotion; strain leaks into timing, posture, and speech."`
   - Guarantee that across the full `(valence, arousal, dominance, composure)` grid, zero tokens emitted by `describe_pad_disposition`, `describe_outward_demeanor`, or `_describe_composure_directive` match any entry in `prose_diagnostics_lexicon.VARIANT_INDEX`.
2. **`backend/app/prompts/defaults.py`:**
   - Soften somatic cliché examples in:
     - `DEFAULT_ACTOR_ZONE1_SYSTEM` (`L70`, `L91–92`)
     - `_STORYTELLER_CORE_DIRECTIVES` (`L663`, `L684–685`)
     - `NOVELISTIC_ACTOR_ZONE1` (`L801`, `L822–823`)
   - Keep composure mechanics intact while describing physical leakage abstractly (e.g., involuntary micro-reactions, disrupted cadence, abrupt stillness, or restless movement) and explicitly instructing that outward tells be freshly drawn from the character's habits and surroundings rather than recycled verbatim from prompt examples.

### 3.2 `W2` — Positive `=== PROSE CRAFT & VARIETY ===` Block in Zone 1
1. Add a shared 3-bullet positive block (`_PROSE_CRAFT_VARIETY_BLOCK`, ~55–65 tokens) into:
   - `DEFAULT_ACTOR_ZONE1_SYSTEM`
   - `_STORYTELLER_CORE_DIRECTIVES` (shared by `DEFAULT_ACTOR_STORYTELLER_ZONE1` and `NOVELISTIC_ACTOR_STORYTELLER_ZONE1`)
   - `NOVELISTIC_ACTOR_ZONE1`
2. Exact behavioral rules (strictly positive; zero negative cliché lists):
   - **Vary rhythm and openings:** Vary sentence length, paragraph openings, and beat structure across turns—mix dialogue leads, concrete physical action, and fresh environmental details.
   - **Show through behavior:** Convey emotion through specific observable choices, character habits, and subtext rather than naming feelings or narrating their significance.
   - **Open-ended turn endings:** End turns on live speech, concrete action, or a tangible detail that invites a response rather than a summary or moralizing closer.
3. Do **not** add this block to `FAST_CONCISE_ACTOR_ZONE1` or `FAST_CONCISE_ACTOR_STORYTELLER_ZONE1` (8B speed presets) or to Clerk/Wizard prompts.
4. Preserve static per-campaign Zone 1 prefix caching (`test_prompt_cache_claude.py`, `test_prompt_governance.py`).

### 3.3 `W4` — Capability-Aware Impact Panel CTA & Elevated 1-Click Auto Opt-In
1. **Pure Capability CTA Resolver (`frontend/src/components/chat/proseDiagnosticsHelpers.ts`):**
   - Export `ActorSamplerContext` (`{ providerType?: ProviderType | null; model?: string; protocol?: "ollama_native" | "openai_compat" | null; supportedParameters?: readonly string[] | null }`) and `resolveActorSamplerCta(opts: { actorContext?: ActorSamplerContext | null; autoModeEnabled: boolean; autoSensitivity: ProseAutoSensitivity; hasOnOpenSettings: boolean; hasOnEnableAutoMode: boolean; hasOnUpgradeSensitivity: boolean })`.
   - Resolution rules using `getSamplerCapabilities(actorContext)`:
     - When `!actorContext || (!actorContext.providerType && !actorContext.model)`: return `{ kind: "open_settings", label: "Actor Samplers" }` if `hasOnOpenSettings`, else `null` (neutral fallback before telemetry/providers load—never falsely promises DRY/XTC).
     - Check whether `caps.claudeTopPBlocked && !(actorContext.supportedParameters && actorContext.supportedParameters.length > 0)`: OpenRouter (`persist_probed_models = False`) or generic `openai_compat` gateways serving Claude may omit `supported_parameters` before live catalog fetch; treat unprobed Claude models as supporting zero anti-repetition parameters (`hasDryXtc = false`, `hasPenalties = false`) without modifying `getSamplerCapabilities`.
     - When `!isUnprobedClaude && (caps.supported.has("dry_multiplier") || caps.supported.has("xtc_probability"))`: return `{ kind: "open_settings", label: "Try Actor Samplers (DRY/XTC)" }`.
     - Else when `!isUnprobedClaude && (caps.supported.has("frequency_penalty") || caps.supported.has("presence_penalty") || caps.supported.has("repeat_penalty"))`: return `{ kind: "open_settings", label: "Tune Actor Samplers" }`.
     - Else (0 supported anti-repetition parameters, e.g., Claude on OpenRouter with advertised `supported_parameters` excluding penalties, or unprobed Claude):
       - If `!autoModeEnabled && hasOnEnableAutoMode`: return `{ kind: "enable_auto", label: "Enable Auto Mode" }`.
       - Else if `autoModeEnabled && autoSensitivity !== "strict" && hasOnUpgradeSensitivity`: return `{ kind: "upgrade_sensitivity", label: "Try Strict Auto Mode" }`.
       - Else: return `{ kind: "unsupported_note", label: "Active model ignores repetition samplers — adjust temperature or prompt", settingsActionLabel: hasOnOpenSettings ? "Model Settings" : undefined }`.
2. **Actor Metadata Resolution (`AppAuthenticatedWorkspace.tsx`, `chatHelpers.tsx`, `ChatStage.tsx`, `ContextHealthZoneBar.tsx`, `ContextHealthModal.tsx`, `ContextHealthProseTab.tsx`):**
   - Extend `ChatStageProps` (`chatHelpers.tsx`) with `actorProfile?: ModelProfile | null`, and extend `ProseVarietyAutoModalConfig` (`ContextHealthZoneBar.tsx`) with optional `actorProfile?: ModelProfile | null` and optional `actorSamplerContext?: ActorSamplerContext | null` (test override) so `ContextHealthModal.tsx` requires minimal LOC additions.
   - `AppAuthenticatedWorkspace.tsx` passes `actorProfile={auth.profileModels?.effective_actor_profile ?? auth.appSettings?.actor_profile ?? null}` to `ChatStage`, which forwards it inside `proseVarietyAuto`.
   - Inside `ContextHealthProseTab.tsx`, derive the active Actor's `(providerId, providerType, model)` from `telemetry?.phases?.phase4_prose?.calls?.[0]` first (respecting per-campaign Model Routing overrides), falling back to `proseVarietyAuto?.actorProfile`.
   - Lazily fetch `providersApi.listProviders(controller.signal).catch(() => [])` (from `../../api/providers`) inside a cancelled-guarded `useEffect` in `ContextHealthProseTab.tsx` **only** when `actorSamplerContext === undefined && initialDiagnostics === undefined && (actorProviderId || actorModel)` (skipping network calls when SSR test props or explicit overrides are supplied), matching the provider by `id` (or unique `type === providerType`) and resolving `supportedParameters` via `resolveModelSupportedParameters(provider, undefined, model)`. Pass `protocol: actorSamplerContext?.protocol ?? null` (since `LLMProvider` does not store `protocol`), never calling `useProviders()` (which is not mounted above `ChatStage`).
3. **Impact Panel Rendering (`ProseGuidanceImpactPanel.tsx`):**
   - Accept optional `actorSamplerContext`, `autoModeEnabled`, `autoSensitivity`, `isUpdatingAutoSettings`, `onEnableAutoMode`, `onUpgradeAutoSensitivity` alongside `onOpenSettings`.
   - On `item.verdict === "low_effect"`, render the CTA/note returned by `resolveActorSamplerCta(...)`.
4. **1-Click `Enable Auto Mode` Banner on `elevated` Status (`ContextHealthProseTab.tsx`):**
   - When `!effectiveAutoEnabled && diagnostics.overall_status === "elevated" && proseVarietyAuto?.onToggleAutoMode`, display a compact inline callout banner above the findings/sparkline with a 1-click **`Enable Auto Mode`** button (`isUpdatingSettings`-guarded), keeping `ChatStageHeader.tsx` unchanged.

### 3.4 `W8` — `Edit Last Turn` Attribution Preservation & Leaf Auto-Hint Suspension
1. **Manual Attribution Restoration (`frontend/src/utils/proseGuidance.ts`):**
   - Add `proseGuidanceEntriesFromSavedTurn(guidance: string | null | undefined, appliedHints?: readonly AppliedProseHintRecord[] | null): ProseGuidanceEntry[]`:
     - Calls `proseGuidanceEntriesFromText(guidance)`.
     - Builds a lookup queue/map from `(appliedHints ?? []).filter((h) => h.source !== "auto" && h.hint_text.trim())` keyed by `normalizeNarratorHintText(h.hint_text).toLowerCase()` (consuming each matched record at most once so duplicate lines don't collide).
     - Because `extractAppliedProseHintsForSend` (`proseGuidance.ts:326`) truncates persisted `hint_text` to `200` characters (`max_length=200`) while `prose_guidance` lines may exceed `200` characters, match each retained manual line first by exact `normalizeNarratorHintText(line).toLowerCase()` and fall back to `normalizeNarratorHintText(line.slice(0, 200)).toLowerCase()`.
     - Re-attaches `diagnosticHintId: rec.hint_id`, `category: rec.category`, `targetTerm: rec.target_term`, and `label: rec.label` onto matching manual entries.
2. **Hook & Edit Flow Wiring (`useProseGuidanceState.ts`, `useTurnEditAndActions.ts`, `ChatStage.tsx`, `composerHelpers.ts`, `ComposerDrawers.tsx`, `ProseGuidanceDrawer.tsx`):**
   - Update `hydrateFromGuidance(guidance, appliedHints?)` in `useProseGuidanceState.ts` to use `proseGuidanceEntriesFromSavedTurn(guidance, appliedHints)`, and accept optional `autoModePausedForEdit?: boolean` on `UseProseGuidanceStateParams` forwarding it into `composerProseGuidanceProps` (`ChatComposerProseGuidanceProps` in `composerHelpers.ts`) and `<ProseGuidanceDrawer>` (`ComposerDrawers.tsx`).
   - Update `handleStartEdit` in `useTurnEditAndActions.ts` to pass `turn.pre_turn?.applied_prose_hints` as the second argument to `hydrateProseGuidance(savedGuidance, turn.pre_turn?.applied_prose_hints)`.
   - In `ChatStage.tsx`, suspend leaf-derived Auto entries while editing: pass `autoEntries: editingTurn ? [] : proseVarietyAuto.autoEntries` and `autoModePausedForEdit: Boolean(editingTurn && proseVarietyAuto.autoModeEnabled)` into `useProseGuidanceState` / `ProseGuidanceDrawer` (rendering a concise muted `"Auto paused while editing"` note inside the drawer header/notice area when active).
   - Cancelling (`handleCancelEdit` restoring `stashedDraftRef`), clearing (`clearAllByUser` while editing, where `visibleAutoEntriesRef.current` is empty so no active-leaf Auto hints are snoozed), or submitting (`clearAll` / clearing `editingTurn`) keeps live Auto hints completely isolated and resumes `proseVarietyAuto.autoEntries` cleanly.

### 3.5 `W9` — Resolved Patterns in Sparkline & Trailing 20-Turn Auto Window Note
1. **Backend Trend Patterns (`backend/app/services/prose_diagnostics_impact.py`):**
   - In `build_turn_trend_and_impacts`, keep `patterns` as the list of currently detected findings (`mannerisms`, `phrases`, `openers`) and keep `finding_ids = {hid for _, hid, _ in patterns}` strictly scoped to active findings so `status == "resolved"` classification is preserved.
   - Build a separate `trend_patterns = list(patterns)` and `trend_ids = set(finding_ids)`, then scan `turns` in order for `h in (turn.pre_turn.applied_prose_hints or [])`:
     - Only include `h.category in ("mannerism", "phrase", "opener")` (never `"diversity"`, which has no per-sentence pattern counter).
     - If `h.hint_id not in trend_ids`, resolve `(cat, term)` using `h.target_term` when non-empty (falling back to `_infer_category_and_term(h.hint_id, {})`), append `(cat, h.hint_id, term)` to `trend_patterns`, and add `h.hint_id` to `trend_ids`.
   - Pass `patterns=trend_patterns` to `_build_turn_trend(...)`, while passing active `patterns` to `_collect_impact_metadata(...)`.
2. **Frontend Auto Window Note (`ProseAutoModeBar.tsx` & `ContextHealthProseTab.tsx`):**
   - Note window semantics: live Composer staging (`bundle.prose_variety_summary`) always evaluates Auto Mode on the trailing `20` turns, and `ContextHealthProseTab.tsx:149-157` pins `activeAutoIdSet` (`Auto-active` badges and `N/3 active`) to that `20`-turn summary when `proseVarietyAuto` is provided, whereas `analyze_campaign_prose(window=W)` slices `turns` to `W` (`10`/`20`/`35`) for the modal's findings and sparkline.
   - Pass `selectedWindow={windowSize}` into `ProseAutoModeBar`.
   - When `autoModeEnabled && selectedWindow !== undefined && selectedWindow !== 20`, display a subtle muted label (`"Auto Mode stages hints from the trailing 20 turns"`) inside `ProseAutoModeBar` so users viewing `Last 10` or `Last 35` understand why `Auto-active` badges reflect the trailing 20-turn window.

### 3.6 In-App Game Mechanics Catalog (`mechanicsCatalog.ts`)
- Update `directing-prose-diagnostics` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` to note capability-aware Impact Panel guidance (provider-aware Actor Samplers vs. Auto Mode/temperature recommendations), the 1-click Auto Mode opt-in callout when repetition is elevated, and that Auto Mode always evaluates the trailing 20 turns regardless of the selected diagnostics window.
- Regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.

---

## 4. Acceptance Criteria

1. **Zero Self-Priming Collisions (`W1`):** A unit test iterating over a comprehensive PAD + composure grid confirms `describe_pad_disposition`, `describe_outward_demeanor`, and `_describe_composure_directive` produce zero matches in `prose_diagnostics_lexicon.VARIANT_INDEX` and contain none of the forbidden cliché tokens (`"jaw clenched"`, `"steady gaze"`, `"eyes darting"`, `"shoulders tense"`, `"measured"`, `"deliberate"`, `"unreadable"`). Zone 1 defaults preserve existing structural governance, KV-cache prefix, and affective math tests (`"outwardly controlled"`, `"Visibly rattled"`).
2. **Turn-1 Positive Prose Craft (`W2`):** `DEFAULT_ACTOR_ZONE1_SYSTEM`, `DEFAULT_ACTOR_STORYTELLER_ZONE1`, `NOVELISTIC_ACTOR_ZONE1`, and `NOVELISTIC_ACTOR_STORYTELLER_ZONE1` contain the 3-bullet `=== PROSE CRAFT & VARIETY ===` block, while `FAST_CONCISE_ACTOR_ZONE1` and `FAST_CONCISE_ACTOR_STORYTELLER_ZONE1` do not.
3. **Capability-Aware Impact CTA & Auto Opt-In (`W4`):**
   - `prose_auto_guidance_enabled` remains `False` by default.
   - `ProseGuidanceImpactPanel` renders `"Try Actor Samplers (DRY/XTC)"` for `openai_compat`/llama.cpp models supporting DRY/XTC, `"Tune Actor Samplers"` for Ollama/penalties-only models, and `"Enable Auto Mode"` / `"Try Strict Auto Mode"` / muted note (never `"Try Actor Samplers (DRY/XTC)"` or `"Tune Actor Samplers"`) for Claude models both when `supported_parameters` advertises zero anti-repetition parameters and when `supported_parameters` is unprobed (`null`).
   - `ContextHealthProseTab` renders the 1-click **`Enable Auto Mode`** banner when `overall_status === "elevated"` and Auto Mode is Off.
4. **Edit Last Turn Attribution & Isolation (`W8`):**
   - Hydrating `Edit Last Turn` with saved `prose_guidance` and `applied_prose_hints` preserves `diagnosticHintId`, `category`, `targetTerm`, and `label` on manual rows (including lines >200 chars whose persisted `hint_text` was truncated to 200 chars) and excludes `source === "auto"` lines.
   - While `editingTurn` is active, leaf-derived Auto hints are suspended (`autoEntries = []`), `Clear All` does not snooze active-leaf Auto hints, and cancelling or finishing the edit restores live Auto entries cleanly.
5. **Sparkline & Window Clarity (`W9`):**
   - When a tracked pattern resolves (`status == "resolved"`), `turn_trend` retains its pre-resolution per-turn `hit_count` bars across the window.
   - `ProseAutoModeBar` displays `"Auto Mode stages hints from the trailing 20 turns"` when `autoModeEnabled` is true and `selectedWindow` is `10` or `35`, and hides it when `selectedWindow === 20`.
6. **All CI Checks Green:** Backend (`ruff`, `pyright`, `tach`, `pytest`), Frontend (`lint`, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`), `check_code_budgets.py --check`, and `generate_arch_docs.py --check` all pass inside the isolated worktree.
