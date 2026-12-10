---
feature: prose-variety-auto-and-impact
target_version: 0.115.0
document_type: review
status: completed
last_updated: 2026-12-10
---

# Pre-Implementation Architectural Review
## Prose Variety Indicator, Automatic Mode & Guidance Effectiveness

**Status:** Completed (`0.115.0`)  
**Related Specs:** [FRD.md](FRD.md), [PLAN.md](PLAN.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. `tach.toml` Layer Boundary (`app.db` vs. `app.services`)
- **Trap:** `CampaignStateBundle` and `CampaignTurnDelta` are constructed inside `backend/app/db/repos/turns/bundles.py`, yet `backend/tach.toml` strictly forbids `app.db` from importing `app.services` or `app.routers`. Importing `analyze_campaign_prose` inside `bundles.py` would fail `tach check` in CI.
- **Mitigation:**
  - Keep `prose_variety_summary: ProseVarietySummary | None = None` as a leaf schema field on `CampaignStateBundle` and `CampaignTurnDelta` (`backend/app/schemas/turn/records_and_requests.py`).
  - Compute and attach `prose_variety_summary` strictly at the **router layer** (`app.routers.campaign_routes` -> `app.services.prose_diagnostics`) via a lightweight helper in `prose_diagnostics_routes.py` on initial campaign loads, checkouts/branch deletes, world-settings patches, turn POST/retry responses, and `phase5_complete` (`phase5_dispatch.py`).

### 2. Tight CI Code-Size Budgets (`scripts/check_code_budgets.py`)
- **Trap:** Several files along this path sit at **zero or near-zero headroom** in `scripts/code_budget_baseline.json`:
  - `frontend/src/components/chat/ContextHealthModal.tsx`: **`1,003 / 1,003` LOC (0 LOC headroom)**
  - `frontend/src/hooks/useCampaignTurnActions.ts`: **`1,050 / 1,052` LOC (2 LOC headroom)**
  - `backend/app/routers/campaign_routes/crud_and_state.py`: `1,198 / 1,233` LOC
  - `frontend/src/components/ChatStage.tsx`: `728 / 800` LOC
  - `frontend/src/styles/05d-mentions-and-slash.css`: `863 / 900` LOC
  - `backend/app/services/prose_diagnostics.py`: `555 / 800` LOC
  Adding even 5 lines directly to `ContextHealthModal.tsx` or `useCampaignTurnActions.ts` will fail `scripts/check_code_budgets.py --check`.
- **Mitigation:**
  - **Extract before adding:**
    - Extract `ZoneBreakdownBar` (~47 LOC) from `ContextHealthModal.tsx` into `frontend/src/components/chat/ContextHealthZoneBar.tsx` **before** adding a single grouped optional `proseVarietyAuto` prop to `ContextHealthModalProps`.
    - Extract `TurnSubmitOptions` payload assembly in `handleSendTurn` from `useCampaignTurnActions.ts` into `frontend/src/utils/turnSubmitPayload.ts` (~25 LOC freed) and widen `handleUpdateCampaignWorldSettings` to accept `Partial<CampaignWorldSettings>` (`0` net LOC).
  - **Backend services:** Split new domain logic into dedicated modules: `backend/app/services/prose_auto_guidance.py` and `backend/app/services/prose_diagnostics_impact.py` (each `<= 500` LOC, every function `<= 150` LOC). Keep `crud_and_state.py` edits tiny (`<= 20` LOC) by delegating world-settings snooze merging and summary attachment to helper functions in `prose_diagnostics_routes.py`.
  - **Frontend hooks & subcomponents:** Extract Auto Mode / snooze / summary reconciliation into `frontend/src/components/chat/hooks/useProseVarietyAutoState.ts` (`ChatStage.tsx` edits `<= 25` LOC). Extract `ProseAutoModeBar.tsx`, `ProseTrendSparkline.tsx`, `ProseGuidanceImpactPanel.tsx`, and `ProseTurnPresenceStrip.tsx` under `frontend/src/components/chat/proseDiagnostics/` (`ContextHealthProseTab.tsx` stays well under `800` LOC).
  - **Stylesheets:** Place all new CSS (`.prose-variety-pill`, `.prose-guidance-auto-badge`, trend SVG, impact ledger, turn presence strips, Auto Mode toolbar) in `frontend/src/styles/04d-prose-diagnostics.css` (currently `295 / 900` LOC), leaving `05d-mentions-and-slash.css` and `styles.css` import order untouched.

### 3. Volatile `(Nx)` Counts Breaking Deduplication, Snoozing & Impact Attribution
- **Trap:** `RepeatedPhraseItem.hint_text` in `backend/app/services/prose_diagnostics.py:273` currently interpolates `({total}x)` directly into the prompt string (`"...reusing 'jaw tightened' (4x)..."`). When the count increases from `4x` to `5x` on the next turn, string-based duplicate checks, snoozes, and impact tracking fail to match the same underlying pattern, and the prompt text itself churns every turn.
- **Mitigation:**
  - Remove `({total}x)` from `RepeatedPhraseItem.hint_text` (keep `(4x)` exclusively on UI `CorrectiveHintItem.label`).
  - Key all Auto Mode triggers, hysteresis, snoozes, cooldowns, and effectiveness tracking on canonical `hint_id` (`mannerism:<family_id>`, `phrase:<slug>`, `opener:<slug>`), while keeping `normalizeNarratorHintText` deduplication as a fallback for manual text lines.

### 4. "Pink Elephant" Loops & Manual Composer Budget Starvation
- **Trap:** Small or stubborn models can ignore negative phrasing—or even repeat a quoted term *more* frequently when warned about it. Simultaneously, Auto Mode filling all `1,000` chars of `PROSE_GUIDANCE_MAX_CHARS` would block players from typing their own `@narrator:` notes, and silent background prompt injection would surprise players.
- **Mitigation:**
  - **Hard cap:** Auto Mode selects at most **3** hints capped at **`400`** combined characters (`<= 40%` of the `1,000`-char budget), guaranteeing `>= 600` chars for manual guidance.
  - **Circuit breaker:** If an `Auto` hint fails to reduce hits across **4 consecutive guided turns** (`>= 3` hits during those 4 guided turns or hit rate not reduced), Auto Mode puts it on a **5-turn deterministic cooldown** and surfaces it in the Impact Ledger as `Low Effect` with a direct **`Actor Samplers`** button (`DRY`/`XTC`).
  - **Full transparency:** Auto-staged hints appear visibly in the Composer's collapsed bar and expanded drawer with `Auto` pills, per-item snooze (`×`), edit-to-promote-manual, and `TurnCard` pill attribution (`Auto prose guidance` / `@narrator + Auto`).

### 5. Branch Switching, Timeline Rewinds, Swipes & `Edit Last Turn`
- **Trap:**
  - If snoozes or cooldowns are stored as opaque turn-agnostic flags, rewinding to an earlier turn or switching to an alternate branch inherits cooldowns/snoozes from turns that never happened on the active branch.
  - During `Edit Last Turn`, hydrating `turn.pre_turn.prose_guidance` directly into manual rows while Auto Mode also re-hydrates `active_auto_hints` would duplicate Auto hints as manual entries.
- **Mitigation:**
  - Derive Auto Mode activation, hysteresis, and 5-turn circuit-breaker cooldowns **purely from `active_branch_turns`** leading up to `active_leaf_turn_id`.
  - Anchor `ProseAutoSnoozeRecord` with `snoozed_at_depth` (`snoozed_at_depth <= active_depth < snoozed_at_depth + snooze_turns`) so rewinding before `snoozed_at_depth` automatically renders future-branch snoozes inactive without mutating history.
  - During `Edit Last Turn`, inspect `turn.pre_turn.applied_prose_hints` (and strip lines belonging to `source === "auto"`) so only user-authored manual rows hydrate as manual entries, while `auto` rows stay governed by the parent branch's Auto Mode evaluation.

### 6. `ProseGuidanceDrawer` Text Matching vs. Free-Form `@narrator:` Coexistence
- **Trap:** Players can mix structured diagnostic hints (clicked from Prose Variety or auto-staged) with arbitrary free-form `@narrator:` lines typed in the composer (`"Keep pacing brisk and atmospheric"`), or edit an Auto row's text mid-turn.
- **Mitigation:**
  - Track structured metadata (`diagnosticHintId`, `category`, `targetTerm`, `label`, `source`) on `ProseGuidanceEntry` in frontend state and forward matching `applied_prose_hints` alongside `prose_guidance` in `TurnSubmitRequest`.
  - Editing an `Auto` row's text promotes its `source` to `"manual"` (retaining `diagnosticHintId` if still targeting the same pattern or keeping free-form attribution).
  - Free-form manual lines without a `diagnosticHintId` still mark `has_manual_guidance = true` on `ProseTurnTrendPoint` and render cleanly in `ProseGuidancePill` alongside structured `applied_prose_hints` outcomes (`✓ avoided` / `↻ still appeared`).

### 7. Backward Compatibility, Clean-Room `tsc` & Node-Only Vitest SSR
- **Trap:**
  - Existing campaigns, saved turns, and `.zcc` bundles lack `prose_auto_*` settings, `applied_prose_hints`, and `prose_variety_summary`.
  - Existing tests assert exact `RepeatedPhraseItem.hint_text` strings (`test_prose_diagnostics.py`, `proseDiagnostics.test.tsx`), `ContextHealthModal` props, and `ProseGuidanceDrawer` source/SSR behavior.
  - Vitest runs in a Node-only environment (no `jsdom`), and `tsconfig.json` includes `src/**/*.test.ts(x)`.
- **Mitigation:**
  - Give every new backend field safe defaults (`False`, `"balanced"`, `[]`, `None`).
  - Implement `ProseTrendSparkline` as pure stateless SVG JSX (no canvas/DOM measurement APIs) and preserve `initialDiagnostics` / `initialDiagnosticsError` props on `ContextHealthProseTab` / `ContextHealthModal` so every state renders deterministically under `ReactDOMServer.renderToStaticMarkup`.
  - Verify TypeScript with `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)` and run the full `pytest` + `vitest` + `tach check` + `arch:check` + `css:audit` + `mechanics:check` + `check_code_budgets.py --check` suite.

### 8. Input Validation, Outcome Spoofing, ReDoS & Error Hygiene
- **Trap:** `TurnSubmitRequest.applied_prose_hints` and `CampaignWorldSettingsPatchRequest.prose_auto_snoozes` accept client JSON. Clients could submit pre-set `avoided_on_turn` booleans to spoof effectiveness metrics, unbounded lists, or trigger regex backtracking.
- **Mitigation:**
  - Enforce explicit `max_length` bounds on all new Pydantic list/string fields (`applied_prose_hints` `max_length=12`, `prose_auto_snoozes` `max_length=30`, `hint_id` `max_length=128`, `hint_text` `max_length=200`, `snooze_turns` `ge=1, le=50`).
  - Force `avoided_on_turn = None` on `TurnSubmitRequest` ingress in `context_setup.py` so outcomes are exclusively computed server-side in `phase4_stream.py` against `final_prose`.
  - Use strictly linear token-slice matching (`_WORD_TOKEN_RE` + exact tuple comparison, zero dynamic regex compilation from `target_term`) in `evaluate_applied_hints_against_prose`.
  - Keep existing HTTP error boundaries intact (no raw `str(exc)` leakage).

### 9. Slim `CampaignTurnDelta` & Frontend `applyPhase5TurnDelta` Drift
- **Trap:** `phase5_dispatch.py` emits a slim `CampaignTurnDelta` that intentionally omits `active_branch_turns` and `all_turn_nodes`, so `analyze_campaign_prose(state_delta)` cannot run directly on the delta object. Meanwhile, `delete_campaign_turn_subtree` lives in `turn_delete_routes.py` (separate from `crud_and_state.py`), and `frontend/src/utils/turnDelta.ts` (`applyPhase5TurnDelta`) explicitly copies whitelisted fields from `delta` onto the client bundle—omitting a field there silently drops live `phase5_complete` updates.
- **Mitigation:**
  - Provide `build_prose_variety_summary_from_turns(campaign, branch_turns, character_records, visible_locations)` in `prose_auto_guidance.py` so `phase5_dispatch.py` builds `state_delta.prose_variety_summary` from in-memory `[*ctx.branch_turns, state_delta.turn]` with zero extra DB queries.
  - Attach `prose_variety_summary` on **all** bundle/delta exit points, explicitly including `turn_delete_routes.py` (`delete_campaign_turn_subtree`) and `turn_streaming.py` (`post_turn`, `retry_turn_phase5`).
  - Update `applyPhase5TurnDelta` (`frontend/src/utils/turnDelta.ts`) to copy `prose_variety_summary: delta.prose_variety_summary ?? prev.prose_variety_summary`.

### 10. Accidental Snooze on Turn Send / Branch Reset & `useChatStageEffects` Race
- **Trap:** `useChatStageEffects.ts` calls `clearProseGuidanceRef.current()` whenever the user switches campaigns or branches, and `useTurnSubmission.ts` clears staged guidance after a turn succeeds. If `clearAll` is shared with `clearProseGuidance`, every turn Send or branch switch would accidentally fire `PATCH /world-settings` to snooze active Auto hints! Additionally, `proseGuidanceDrawer.test.tsx:392-400` statically asserts `setActiveTray((prev) => (prev === "prose_guidance" ? "none" : prev))` in `useProseGuidanceState.ts` and `clearProseGuidanceRef.current()` in `useChatStageEffects.ts`.
- **Mitigation:**
  - Separate `manualEntries` from `autoEntries` (plus per-turn `promotedAutoIds`) inside `useProseGuidanceState` / `useProseVarietyAutoState`:
    - `clearAll` / `clearManualEntries` (referenced by `useChatStageEffects` and `useTurnSubmission` post-send) clears **only** `manualEntries` + `promotedAutoIds`, preserves the exact `setActiveTray((prev) => (prev === "prose_guidance" ? "none" : prev))` pattern, and **never** calls snooze PATCHes.
    - `clearAllByUser` (wired to Drawer `Clear All` and Collapsed Bar `×`) clears `manualEntries` AND snoozes active `autoEntries` for 10 turns.

### 11. `WorldInspectorModal` Settings Clobbering, Streaming Pill Flash & Test Compatibility
- **Trap:**
  - `WorldInspectorModal` (`useWorldInspectorState.ts`, `worldInspectorActions.ts`) constructs full `CampaignWorldSettings` objects without `prose_auto_*` fields and passes them to `onSaveCampaignWorldSettings`. Making the new TS fields required would fail `tsc`, and overwriting omitted fields on the backend would erase Auto Mode settings.
  - Existing tests call `<ChatComposer>`, `<ContextHealthModal>`, and `onInsertNarratorHint(hintText)` without new props/params.
  - `LiveStreamingTurnCard.tsx` renders `ProseGuidancePill` before `turn_saved`, and `buildReplayOptions` in `useTurnEditAndActions.ts` replays `prose_guidance` on Swipes without `applied_prose_hints`.
- **Mitigation:**
  - Declare new `CampaignWorldSettings`, `ChatStageProps`, and `ChatComposerProseGuidanceProps` fields as optional (`?:`) in TypeScript, and preserve omitted `prose_auto_*` fields on backend `PATCH /world-settings`.
  - Keep `onInsertNarratorHint(hintText, meta?)` and `onApplyTopNarratorHints(hints, metas?)` backward-compatible via optional metadata arguments.
  - Carry `appliedProseHints` on `LiveStreamState` (`chatHelpers.tsx`), render `appliedHints` in `LiveStreamingTurnCard.tsx`, and forward `appliedProseHints` (with `avoided_on_turn: null`) in `buildReplayOptions` (`useTurnEditAndActions.ts`).
