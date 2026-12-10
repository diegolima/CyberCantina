---
feature: prose-variety-craft-and-polish
target_version: 0.116.0
document_type: plan
status: completed
last_updated: 2026-12-10
---

# Implementation Plan
## Prose Variety Craft, Capability-Aware Steering & Tracking Polish

**Related Specs:** [FRD.md](FRD.md), [REVIEW.md](REVIEW.md)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/prose-variety-craft-and-polish` (`feat/prose-variety-craft-and-polish`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Prompt & Affective De-Cliché + Positive Prose Craft (`W1`, `W2`)
*(Preserve static Zone 1 KV-cache prefix economy and `FAST_CONCISE_*` 8B budgets; verify zero collisions with `prose_diagnostics_lexicon.VARIANT_INDEX`.)*

- [x] Update `backend/app/engine/affective/lexical.py`:
  - Rewrite `describe_pad_disposition` (`L149`, `L154`), `describe_outward_demeanor` (`L258`, `L268`, `L274`, `L275`, `L277`), and `_describe_composure_directive` (`L287`, `L292`, `L296`) to describe behavioral, pacing, and conversational states rather than prescribed somatic clichés (`"jaw clenched"`, `"steady gaze"`, `"eyes darting"`, `"shoulders tense"`, `"measured"`, `"deliberate"`, `"unreadable"`), while keeping `"outwardly controlled"` (`L265`) and the `"Visibly rattled"` prefix (`L274`) intact for existing math tests.
- [x] Update `backend/app/prompts/defaults.py`:
  - Soften somatic cliché examples in `DEFAULT_ACTOR_ZONE1_SYSTEM` (`L70`, `L91–92`), `_STORYTELLER_CORE_DIRECTIVES` (`L663`, `L684–685`), and `NOVELISTIC_ACTOR_ZONE1` (`L801`, `L822–823`), directing models to draw outward tells freshly from character habits and surroundings.
  - Define shared 3-bullet positive `_PROSE_CRAFT_VARIETY_BLOCK` (~55–65 cached tokens, zero negative cliché lists) and insert into `DEFAULT_ACTOR_ZONE1_SYSTEM`, `_STORYTELLER_CORE_DIRECTIVES` (covering `DEFAULT_ACTOR_STORYTELLER_ZONE1` and `NOVELISTIC_ACTOR_STORYTELLER_ZONE1`), and `NOVELISTIC_ACTOR_ZONE1`. Leave `FAST_CONCISE_*` untouched.
- [x] Add/update backend tests:
  - Add a PAD + composure grid collision test in `backend/tests/test_prose_diagnostics.py` verifying zero outputs of `describe_pad_disposition`, `describe_outward_demeanor`, and `_describe_composure_directive` match `VARIANT_INDEX` or forbidden cliché strings.
  - Add Zone 1 positive craft presence/exclusion assertions in `backend/tests/test_prompts_and_presets.py` and verify `backend/tests/test_affective*.py`, `test_prompt_governance.py`, `test_prompt_cache_claude.py`, `test_dual_narrative_voice.py`, and `test_audit_batch2_care_cognition.py`.

---

## Stage 2: Backend Sparkline Resolved-Pattern Retention (`W9`)
*(Keep `finding_ids` strictly scoped to active findings so `status == "resolved"` never flips back to `"active"`.)*

- [x] Update `backend/app/services/prose_diagnostics_impact.py` (`build_turn_trend_and_impacts`):
  - Build `trend_patterns = list(patterns)` + `trend_ids = set(finding_ids)`, then include distinct tracked `applied_prose_hints` (`category in ("mannerism", "phrase", "opener")`) from turns in the window, falling back to `_infer_category_and_term` if `target_term` is empty.
  - Pass `patterns=trend_patterns` to `_build_turn_trend(...)` while keeping `patterns` / `finding_ids` scoped to currently active findings for impact status evaluation.
- [x] Add regression test in `backend/tests/test_prose_auto_guidance.py` verifying `turn_trend` retains pre-resolution hit bars once a tracked pattern becomes `resolved` (and ignores `"diversity"` hints).

---

## Stage 3: Frontend Capability-Aware Impact Panel & Elevated 1-Click Auto Opt-In (`W4`, `W9`)
*(Never call `useProviders()` outside `ProvidersProvider`; keep `ContextHealthModal.tsx <= 1,003`, `ChatStage.tsx <= 800`, and `04d-prose-diagnostics.css <= 900` LOC.)*

- [x] Update `frontend/src/components/chat/proseDiagnosticsHelpers.ts`:
  - Export `ActorSamplerContext` and `resolveActorSamplerCta(...)` layered cleanly on top of `getSamplerCapabilities` (`frontend/src/utils/samplerPresets.ts`) without altering `getSamplerCapabilities`, treating `caps.claudeTopPBlocked && !(actorContext.supportedParameters && actorContext.supportedParameters.length > 0)` as zero anti-repetition sampler support so unprobed Claude models fall through cleanly to Auto Mode / settings guidance.
- [x] Update `frontend/src/components/chat/chatHelpers.tsx` (`ChatStageProps.actorProfile`), `frontend/src/components/chat/ContextHealthZoneBar.tsx` (`ProseVarietyAutoModalConfig`), `frontend/src/components/AppAuthenticatedWorkspace.tsx`, `frontend/src/components/ChatStage.tsx`, and `frontend/src/components/chat/ContextHealthModal.tsx`:
  - Thread `actorProfile` (from `auth.profileModels?.effective_actor_profile ?? auth.appSettings?.actor_profile ?? null`) into `ChatStage` -> `proseVarietyAuto`, and pass `telemetry={telemetry}` into `ContextHealthProseTab` inside `ContextHealthModal.tsx` (`<= 3` net LOC).
- [x] Update `frontend/src/components/chat/proseDiagnostics/ProseGuidanceImpactPanel.tsx`:
  - Render capability-aware CTA / fallback note on `verdict === "low_effect"` via `resolveActorSamplerCta(...)` (`"Try Actor Samplers (DRY/XTC)"`, `"Tune Actor Samplers"`, `"Enable Auto Mode"`, `"Try Strict Auto Mode"`, or muted temperature/prompt note + `"Model Settings"`).
- [x] Update `frontend/src/components/chat/proseDiagnostics/ProseAutoModeBar.tsx`:
  - Accept optional `selectedWindow?: number` and display a subtle muted `"Auto Mode stages hints from the trailing 20 turns"` note whenever `autoModeEnabled && selectedWindow !== undefined && selectedWindow !== 20`.
- [x] Update `frontend/src/components/chat/ContextHealthProseTab.tsx`:
  - Derive active Actor metadata from `telemetry?.phases?.phase4_prose?.calls?.[0]` falling back to `proseVarietyAuto?.actorProfile`, lazily call `providersApi.listProviders(controller.signal).catch(() => [])` (from `../../api/providers`, strictly skipped when `actorSamplerContext !== undefined || initialDiagnostics !== undefined || (!actorProviderId && !actorModel)`) to match by `provider.id` (or unique `provider.type`) and resolve `supportedParameters` via `resolveModelSupportedParameters(provider, undefined, model)` (leaving `protocol: actorSamplerContext?.protocol ?? null`), and pass resolved context + Auto callbacks to `ProseGuidanceImpactPanel`.
  - Pass `selectedWindow={windowSize}` to `ProseAutoModeBar`.
  - Render a compact 1-click **`Enable Auto Mode`** callout banner when `!effectiveAutoEnabled && diagnostics.overall_status === "elevated"` and `proseVarietyAuto?.onToggleAutoMode` is present.
- [x] Add concise styles (`<= 35` LOC, zero `!important`) in `frontend/src/styles/04d-prose-diagnostics.css`.

---

## Stage 4: Frontend `Edit Last Turn` Attribution & Auto-Hint Suspension (`W8`)
*(Preserve `useProseGuidanceState.ts` invariants checked by `proseGuidanceDrawer.test.tsx`; trigger zero snooze calls on edit/cancel.)*

- [x] Update `frontend/src/utils/proseGuidance.ts`:
  - Add `proseGuidanceEntriesFromSavedTurn(guidance, appliedHints)` matching retained non-auto lines against `applied_prose_hints` (`source !== "auto"`) by exact `normalizeNarratorHintText(line).toLowerCase()`, falling back to `normalizeNarratorHintText(line.slice(0, 200)).toLowerCase()` (handling `extractAppliedProseHintsForSend`'s 200-char `hint_text` truncation), consuming each matched record at most once to restore `diagnosticHintId`, `category`, `targetTerm`, and `label`.
- [x] Update `frontend/src/components/chat/hooks/useProseGuidanceState.ts`, `frontend/src/components/chat/hooks/useTurnEditAndActions.ts`, and `frontend/src/components/chat/composer/composerHelpers.ts`:
  - Extend `hydrateFromGuidance(guidance, appliedHints?)` to call `proseGuidanceEntriesFromSavedTurn`, accept optional `autoModePausedForEdit?: boolean` on `UseProseGuidanceStateParams` and `ChatComposerProseGuidanceProps` (`composerHelpers.ts`), and pass `turn.pre_turn?.applied_prose_hints` from `handleStartEdit`.
- [x] Update `frontend/src/components/ChatStage.tsx`, `frontend/src/components/chat/composer/ComposerDrawers.tsx`, and `frontend/src/components/chat/ProseGuidanceDrawer.tsx`:
  - Pass `autoEntries: editingTurn ? [] : proseVarietyAuto.autoEntries` and `autoModePausedForEdit: Boolean(editingTurn && proseVarietyAuto.autoModeEnabled)` into `useProseGuidanceState`, forward `autoModePausedForEdit` through `ComposerDrawers.tsx` to `ProseGuidanceDrawer` (showing a subtle `"Auto paused while editing"` note when active) so sibling edits never inherit child-leaf Auto hints, `Clear All` during edit does not snooze active-leaf Auto hints, and cancelling/submitting restores live Auto entries cleanly.

---

## Stage 5: In-App Mechanics Catalog, Tests & Verification
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`directing-prose-diagnostics`) to document capability-aware Actor Sampler vs. Auto Mode guidance, the elevated-status Auto opt-in callout, and the trailing 20-turn Auto evaluation window; regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.
- [x] Add/extend frontend unit & Node-SSR tests:
  - `frontend/src/components/chat/__tests__/proseDiagnostics.test.tsx`: capability-aware `ProseGuidanceImpactPanel` CTAs (DRY/XTC vs. Ollama penalties vs. probed Claude 0-parameter fallback vs. unprobed Claude fallback), elevated 1-click `Enable Auto Mode` callout in `ContextHealthProseTab`, and `ProseAutoModeBar` 20-turn window note copy.
  - `frontend/src/utils/__tests__/proseGuidance.test.ts` & `frontend/src/components/chat/__tests__/proseGuidanceDrawer.test.tsx`: `proseGuidanceEntriesFromSavedTurn` attribution restoration (including >200-char manual lines matching truncated 200-char `hint_text`, duplicate line handling, and verifying `Clear All` during edit does not snooze active-leaf Auto hints) + `autoModePausedForEdit` drawer state.
- [x] Run full verification suite inside `.worktrees/prose-variety-craft-and-polish`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check` (regenerating if structural metadata changes)

---

## Stage 6: Planned Sibling Wiki Updates (Deferred Until Merge Time)
*(Per `AGENTS.md`, apply and verify in `../cybercantina-wiki` on `master` only when merging `feat/prose-variety-craft-and-polish` to `main`.)*

- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: Document Turn-1 positive prose-craft guidance in default/Storyteller/Novelistic presets, the 1-click **Enable Auto Mode** prompt on elevated repetition, and manual diagnostic hint preservation during **Edit Last Turn** (with Auto hints paused until edit finishes).
- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: Document capability-aware **Impact Ledger** actions (tailored to provider DRY/XTC vs. penalties vs. cloud Auto Mode fallback), retention of resolved patterns in the **Branch Trend** sparkline, and the trailing **20-turn** Auto Mode evaluation note when viewing 10/35-turn windows.
- [x] `../cybercantina-wiki/Prompt-Customization-and-Presets.md`: Note the `=== PROSE CRAFT & VARIETY ===` section in Default, Storyteller, and Novelistic Zone 1 presets (omitted from Fast & Concise for 8B speed) and softened somatic composure guidance.
- [x] Verify `../cybercantina-wiki/_Sidebar.md` and `Home.md` remain accurate.
