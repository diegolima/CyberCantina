---
feature: prose-variety-auto-and-impact
target_version: 0.115.0
document_type: plan
status: completed
last_updated: 2026-12-10
---

# Implementation Plan
## Prose Variety Indicator, Automatic Mode & Guidance Effectiveness

**Related Specs:** [FRD.md](FRD.md), [REVIEW.md](REVIEW.md)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/prose-variety-auto-and-impact` (`feat/prose-variety-auto-and-impact`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Leaf Schemas & Per-Campaign Settings
*(Respect `backend/tach.toml`: keep `app.schemas.prose_diagnostics` strictly leaf-level with stdlib + Pydantic only; zero DB migrations.)*

- [x] Extend `backend/app/schemas/prose_diagnostics.py`:
  - Add `ProseAutoSensitivity`, `ProseHintSource`, `ProseImpactVerdict`, `ProseAutoSnoozeRecord`, `AppliedProseHintRecord` (including `hint_text: str = Field(default="", max_length=200)`), `AutoStagedProseHint`, `ProseTurnTrendPoint`, `ProseFindingImpactItem`, and `ProseVarietySummary`.
  - Extend `ProseDiagnosticsResponse` with backward-compatible fields (`window_turn_depths`, `auto_mode_enabled`, `auto_sensitivity`, `active_auto_hints`, `snoozed_hints`, `cooldown_hint_ids`, `turn_trend`, `guidance_impacts`).
- [x] Extend `backend/app/schemas/turn/pre_turn.py`, `records_and_requests.py`, and `__init__.py`:
  - Add `prose_auto_guidance_enabled: bool = False`, `prose_auto_sensitivity: ProseAutoSensitivity = "balanced"`, and `prose_auto_snoozes: list[ProseAutoSnoozeRecord] = Field(default_factory=list, max_length=30)` to `CampaignWorldSettings`.
  - Add `applied_prose_hints: list[AppliedProseHintRecord] = Field(default_factory=list)` to `PreTurnAnalysis` and `TurnSubmitRequest` (`max_length=12`).
  - Add `prose_variety_summary: ProseVarietySummary | None = None` to `CampaignStateBundle` and `CampaignTurnDelta`.

---

## Stage 2: Clean-Room Auto-Guidance & Effectiveness Services
*(Keep `prose_diagnostics.py <= 800 LOC`, new modules `<= 500 LOC`, every Python function `<= 150 LOC`, ReDoS-free linear scans only.)*

- [x] Update `backend/app/services/prose_diagnostics.py`:
  - Remove volatile `({total}x)` from `RepeatedPhraseItem.hint_text` (keep counts in `CorrectiveHintItem.label` only).
  - Expose deterministic per-turn matching helpers (normalized token/sentence matching for mannerism families, phrase n-grams, and non-dialogue sentence openers) for reuse by Auto Mode and impact attribution (extracted into `prose_diagnostics_core.py`).
- [x] Create `backend/app/services/prose_auto_guidance.py`:
  - Implement recency-gated activation + hysteresis release across `gentle` / `balanced` / `strict` presets over `active_branch_turns` (evaluating findings from `analyze_campaign_prose(..., window=20)` plus hysteresis carry-over from `parent_turn.pre_turn.applied_prose_hints` using canonical `target_term` / `family_id`, eligible categories: `mannerism`, `phrase`, `opener`).
  - Enforce 3-hint / `<= 400`-char combined cap, active `ProseAutoSnoozeRecord` filtering (`snoozed_at_depth <= active_depth < snoozed_at_depth + snooze_turns`), and 4-guided-turn Pink-Elephant circuit breaker (`>= 3` hits in a contiguous 4-turn `source == "auto"` block trips a 5-turn deterministic branch cooldown).
  - Export `build_prose_variety_summary(bundle, *, window=20, leaf_turn_id=None)` and `build_prose_variety_summary_from_turns(campaign, branch_turns, character_records, visible_locations)` (for slim `CampaignTurnDelta` without extra DB queries).
- [x] Create `backend/app/services/prose_diagnostics_impact.py`:
  - Implement `evaluate_applied_hints_against_prose(applied_hints, raw_prose, proper_nouns)` setting `avoided_on_turn` (`True` / `False` / `None`) using canonical `target_term` / `family_id` linear token matching.
  - Implement `build_turn_trend_and_impacts(...)` producing `window_turn_depths`, `turn_trend` (`hit_count`, 3-turn `rolling_mattr`, `has_manual_guidance`, `has_auto_guidance`, `applied_hint_ids`, `avoided_hint_ids`), and `guidance_impacts` (`before_hits`/`before_turns` vs. `after_hits`/`after_turns`, zero-baseline and `< 2` post-turn edge cases, status precedence `snoozed > cooldown > active > resolved`, and `effective` / `improving` / `low_effect` / `evaluating` verdicts).
- [x] Wire trend, impacts, and active auto-mode state into `analyze_campaign_prose` in `backend/app/services/prose_diagnostics.py`.

---

## Stage 3: Campaign Routes & Turn Pipeline Wiring
*(Keep `crud_and_state.py` additions `<= 20` LOC; attach `prose_variety_summary` strictly at the router layer so `app.db` never imports `app.services`.)*

- [x] Update `backend/app/routers/campaign_routes/schemas_and_gate.py`:
  - Add `prose_auto_guidance_enabled`, `prose_auto_sensitivity`, `prose_auto_snoozes`, `add_prose_auto_snooze`, and `remove_prose_auto_snooze_hint_id` to `CampaignWorldSettingsPatchRequest`.
- [x] Update `backend/app/routers/campaign_routes/prose_diagnostics_routes.py`:
  - Add helpers `attach_prose_variety_summary(bundle)` (handles `CampaignStateBundle`), `attach_delta_prose_variety_summary(delta, *, branch_turns)` (handles slim `CampaignTurnDelta` via `build_prose_variety_summary_from_turns`), and snooze-merge helper `merge_prose_auto_snoozes(...)`.
- [x] Update `backend/app/routers/campaign_routes/crud_and_state.py`, `turn_delete_routes.py`, and `turn_streaming.py`:
  - Apply `prose_auto_*` fields in `update_campaign_world_settings` (`PATCH /api/campaigns/{campaign_id}/world-settings`), preserving existing values when omitted.
  - Attach `prose_variety_summary` on `get_campaign_state`, `checkout_campaign_branch`, `delete_campaign_last_turn`, `delete_campaign_turn`, `update_campaign_world_settings` (`crud_and_state.py`), `delete_campaign_turn_subtree` (`turn_delete_routes.py`), and `submit_campaign_turn_sync` (`turn_streaming.py`).
- [x] Update `backend/app/routers/campaign_routes/turn_exec/` (`types.py`, `context_setup.py`, `phase1_to_3.py`, `phase4_stream.py`, `phase5_dispatch.py`):
  - Sanitize incoming `TurnSubmitRequest.applied_prose_hints` in `context_setup.py` (**forcing `avoided_on_turn = None` on ingress** so clients cannot spoof outcomes) and carry onto `ctx.pre_turn.applied_prose_hints` in `phase1_to_3.py`.
  - Evaluate `avoided_on_turn` deterministically against `final_prose` right before `save_turn_node` in `phase4_stream.py`.
  - Attach `prose_variety_summary` onto `CampaignTurnDelta` (`phase5_complete` using in-memory `[*ctx.branch_turns, state_delta.turn]`) and `execute_retry_turn_phase5` bundles in `phase5_dispatch.py`.

---

## Stage 4: Frontend Types, API Client & Pure Helpers
*(Extract `turnSubmitPayload.ts` before modifying `useCampaignTurnActions.ts` (`1,050 / 1,052` LOC) so CI code budgets remain green.)*

- [x] Update `frontend/src/types/proseDiagnostics.ts`, `frontend/src/types/mechanics.ts`, `frontend/src/types/turn.ts`, `frontend/src/types/magicWand.ts`, and `frontend/src/types/index.ts`:
  - Mirror all new backend schemas (`ProseAutoSensitivity`, `ProseHintSource`, `ProseImpactVerdict`, `ProseAutoSnoozeRecord`, `AppliedProseHintRecord` with `hint_text`, `AutoStagedProseHint`, `ProseTurnTrendPoint`, `ProseFindingImpactItem`, `ProseVarietySummary`).
  - Add optional (`?:`) `prose_auto_*` fields on `CampaignWorldSettings`, `appliedProseHints` on `CampaignTurnSendOptions` and `TurnSubmitOptions` (`applied_prose_hints`), `prose_variety_summary` on `CampaignStateBundle` and `CampaignTurnDelta`, and optional `source` / `diagnosticHintId` / `category` / `targetTerm` / `label` / `triggerReason` on `ProseGuidanceEntry`.
- [x] Update `frontend/src/api/campaigns.ts`:
  - Extend `updateWorldSettings` payload typing for `prose_auto_guidance_enabled`, `prose_auto_sensitivity`, `prose_auto_snoozes`, `add_prose_auto_snooze`, `remove_prose_auto_snooze_hint_id`.
- [x] Update `frontend/src/utils/turnDelta.ts` and extract `frontend/src/utils/turnSubmitPayload.ts`:
  - Copy `prose_variety_summary: delta.prose_variety_summary ?? prev.prose_variety_summary` in `applyPhase5TurnDelta`.
  - Extract `TurnSubmitOptions` payload building (`buildTurnSubmitPayload`) from `useCampaignTurnActions.ts` into `frontend/src/utils/turnSubmitPayload.ts`.
- [x] Update `frontend/src/utils/proseGuidance.ts`, `frontend/src/components/chat/proseDiagnosticsHelpers.ts`, and `frontend/src/components/chat/composer/composerHelpers.ts`:
  - Add pure helpers for separating/reconciling `manualEntries` vs. `autoEntries` (`promotedAutoIds`), promoting edited auto rows to manual, extracting `applied_prose_hints` payload for submission, and computing per-finding turn-presence dot states (`hit`, `hit_guided`, `clean_guided`, `clean`) + impact verdict labels.
  - Add optional `autoModeEnabled?`, `onToggleAutoMode?`, `onOpenProseVariety?` fields to `ChatComposerProseGuidanceProps`.

---

## Stage 5: Header Indicator, Auto-Staged Composer & TurnCard Feedback
*(Keep `ChatStage.tsx <= 800 LOC` via a dedicated hook; keep CSS in `04d-prose-diagnostics.css`; preserve `proseGuidanceDrawer.test.tsx` stability invariants.)*

- [x] Create `frontend/src/components/chat/ProseVarietyPill.tsx` and wire into `frontend/src/components/chat/stage/ChatStageHeader.tsx`:
  - Conditional pill next to `ContextHealthPill` (`mild`/`elevated` amber alert, `Auto · N` when auto-hints active, subtle `Auto` badge when Auto Mode On & Clean, hidden otherwise). Clicking opens `ContextHealthModal` on `initialTab="prose_variety"`.
- [x] Create `frontend/src/components/chat/hooks/useProseVarietyAutoState.ts` and update `useProseGuidanceState.ts`, `useTurnSubmission.ts`, `useTurnEditAndActions.ts`, `useCampaignTurnActions.ts`, `chatHelpers.tsx`, `AppAuthenticatedWorkspace.tsx`, and `ChatStage.tsx`:
  - Keep `manualEntries` separate from `autoEntries` (`promotedAutoIds` + optimistic snoozes): `clearAll` (used by `useChatStageEffects` on campaign/branch reset and by `useTurnSubmission` after send) clears **only** manual rows and preserves `setActiveTray((prev) => (prev === "prose_guidance" ? "none" : prev))`; `clearAllByUser` (Drawer `Clear All` and Collapsed Bar `×`) clears manual rows **and** snoozes active Auto rows for 10 turns.
  - Wire optional `onPatchCampaignWorldSettings` on `ChatStageProps` (`chatHelpers.tsx`) from `AppAuthenticatedWorkspace.tsx` (`turnActions.handleUpdateCampaignWorldSettings`).
  - Forward `appliedProseHints` on **all** turn-sending paths in `useTurnSubmission.ts` (standard Send, Narrator popover actions, Search button, Quick Exits) and in `buildReplayOptions` (`useTurnEditAndActions.ts`, resetting `avoided_on_turn: null`).
  - In `Edit Last Turn` (`useTurnEditAndActions.ts`), exclude Auto-staged `hint_text` lines (matched via `applied_prose_hints` where `source === "auto"`) so only user-authored manual rows hydrate.
- [x] Update `frontend/src/components/chat/ProseGuidanceDrawer.tsx` (`ProseGuidanceCollapsedBar` + `ProseGuidanceDrawer`):
  - Show `Auto` badge on collapsed bar and auto rows, edit-to-promote-manual, snooze (`×`), header **Auto** quick-toggle, and **Prose Variety** shortcut button.
- [x] Update `frontend/src/components/chat/ProseGuidancePill.tsx`, `frontend/src/components/chat/TurnCard.tsx`, and `frontend/src/components/chat/LiveStreamingTurnCard.tsx`:
  - Carry `appliedProseHints` on `LiveStreamState` (`chatHelpers.tsx`) and pass `appliedHints` into `ProseGuidancePill` on both `TurnCard` and `LiveStreamingTurnCard`.
  - Render distinct labels (`Auto prose guidance`, `@narrator guidance`, `@narrator + Auto`) and expandable per-hint `✓ avoided` / `↻ still appeared` status alongside any free-form manual lines.

---

## Stage 6: Context Health Prose Variety Visualizations & Styling
*(Extract `ZoneBreakdownBar` from `ContextHealthModal.tsx` (`1,003 / 1,003` LOC) FIRST before adding the grouped optional `proseVarietyAuto` prop.)*

- [x] Extract `ZoneBreakdownBar` from `frontend/src/components/chat/ContextHealthModal.tsx` into `frontend/src/components/chat/ContextHealthZoneBar.tsx` (~45 LOC freed in `ContextHealthModal.tsx`).
- [x] Create subcomponents under `frontend/src/components/chat/proseDiagnostics/`:
  - `ProseAutoModeBar.tsx` (Auto Mode switch, `Gentle` / `Balanced` / `Strict` sensitivity picker, `N/3 active` pill, expandable `Snoozed` list with **Unmute**).
  - `ProseTrendSparkline.tsx` (pure inline SVG branch trend strip: per-turn hits + rolling MATTR polyline + Manual/Auto guidance markers).
  - `ProseGuidanceImpactPanel.tsx` (Before → After impact ledger with `Effective` / `Improving` / `Low Effect` / `Evaluating` badges + `Actor Samplers` CTA on `Low Effect`).
  - `ProseTurnPresenceStrip.tsx` (mini per-finding turn-presence dot strip across `window_turn_depths`).
- [x] Update `frontend/src/components/chat/ContextHealthProseTab.tsx` and `ContextHealthModal.tsx`:
  - Wire new visualizations, Auto Mode controls (via single grouped optional `proseVarietyAuto` prop on `ContextHealthModal`), backward-compatible `onInsertNarratorHint(hintText, meta?)` / `onApplyTopNarratorHints(hints, metas?)`, `Auto-active` disabled badge state for auto-staged findings, and refresh-on-settings-change without breaking `initialDiagnostics` / `initialDiagnosticsError` SSR props.
- [x] Update `frontend/src/styles/04d-prose-diagnostics.css`.

---

## Stage 7: Mechanics Catalog, Tests, Docs & Full Verification
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`directing-prose-diagnostics`) and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.
- [x] Add/update backend tests (`backend/tests/test_prose_auto_guidance.py`):
  - Auto Mode `gentle` / `balanced` / `strict` activation & hysteresis release, 3-hint / 400-char cap, 10-turn branch-scoped snooze + rewind safety, 4-turn circuit breaker + 5-turn cooldown, `evaluate_applied_hints_against_prose` accuracy (`mannerism`, `phrase`, `opener`, `diversity`), `avoided_on_turn` spoof reset on ingress (`context_setup`), `turn_trend`, `guidance_impacts` verdicts, `PATCH /world-settings` snooze/unmute + omitted-field preservation, and `CampaignTurnDelta` / `delete_campaign_turn_subtree` summary attachment.
- [x] Add/update frontend unit & Node-SSR tests (`frontend/src/components/chat/__tests__/proseDiagnostics.test.tsx`, `proseGuidanceDrawer.test.tsx`, `frontend/src/utils/__tests__/proseGuidance.test.ts`, `frontend/src/utils/__tests__/turnDelta.test.ts`):
  - `ProseVarietyPill` visibility/states, `ProseGuidanceDrawer` auto/manual coexistence + snooze, `clearAll` non-snoozing vs `clearAllByUser` snoozing, `ProseGuidancePill` labels & outcomes (including `LiveStreamingTurnCard` SSR), `applyPhase5TurnDelta` `prose_variety_summary` merging, `ProseTrendSparkline`, `ProseGuidanceImpactPanel`, `ProseTurnPresenceStrip`, and `ContextHealthProseTab` SSR states.
- [x] Run full verification suite inside `.worktrees/prose-variety-auto-and-impact`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Stage 8: Planned Sibling Wiki Updates (Deferred Until Merge Time)
*(Per `AGENTS.md`, apply and verify in `../cybercantina-wiki` on `master` only when merging `feat/prose-variety-auto-and-impact` to `main`.)*
- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: Document the header **Prose Variety** indicator pill, **Auto Mode** toggle & `Gentle` / `Balanced` / `Strict` presets, 10-turn pattern snoozing, 4-turn circuit-breaker cooldown, **Branch Trend** chart, **Turn Presence** dots, and **Guidance Impact Ledger**.
- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: Document how `Auto` prose guidance appears in the **Prose Guidance** composer drawer (`×` snooze, edit-to-customize, `Auto` quick-toggle) and on `TurnCard` pills (`✓ avoided` / `↻ still appeared`).
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: Note the conditional **Prose Variety** pill next to **Context Health** in the stage header.
- [x] Verify `../cybercantina-wiki/_Sidebar.md` and `Home.md` remain accurate.
