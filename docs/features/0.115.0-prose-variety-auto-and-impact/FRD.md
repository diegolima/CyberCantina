---
feature: prose-variety-auto-and-impact
target_version: 0.115.0
document_type: frd
status: completed
last_updated: 2026-12-10
---

# Feature Requirements Document (FRD)
## Prose Variety Indicator, Automatic Mode & Guidance Effectiveness

**Status:** Completed (`0.115.0`)  
**Scope:**
- **Backend:**
  - `backend/app/schemas/prose_diagnostics.py`
  - `backend/app/schemas/turn/{pre_turn,records_and_requests,__init__}.py`
  - `backend/app/services/{prose_diagnostics,prose_auto_guidance,prose_diagnostics_impact}.py`
  - `backend/app/routers/campaign_routes/{prose_diagnostics_routes,schemas_and_gate,crud_and_state,turn_delete_routes,turn_streaming}.py`
  - `backend/app/routers/campaign_routes/turn_exec/{context_setup,phase1_to_3,phase4_stream,phase5_dispatch,types}.py`
  - `backend/app/reference/game_mechanics_catalog.json` (regenerated via `npm --prefix frontend run mechanics:export`)
- **Frontend:**
  - `frontend/src/types/{proseDiagnostics,turn,index}.ts`
  - `frontend/src/api/campaigns.ts`
  - `frontend/src/utils/{proseGuidance,turnDelta,turnSubmitPayload}.ts`
  - `frontend/src/components/AppAuthenticatedWorkspace.tsx`
  - `frontend/src/components/chat/{chatHelpers,proseDiagnosticsHelpers}.ts`
  - `frontend/src/components/chat/composer/composerHelpers.ts`
  - `frontend/src/components/chat/{ProseVarietyPill,ContextHealthProseTab,ContextHealthModal,ContextHealthZoneBar,ProseGuidanceDrawer,ProseGuidancePill,TurnCard,LiveStreamingTurnCard}.tsx`
  - `frontend/src/components/chat/proseDiagnostics/{ProseAutoModeBar,ProseTrendSparkline,ProseGuidanceImpactPanel,ProseTurnPresenceStrip}.tsx`
  - `frontend/src/components/chat/stage/ChatStageHeader.tsx`
  - `frontend/src/components/chat/hooks/{useProseGuidanceState,useProseVarietyAutoState,useTurnSubmission,useTurnEditAndActions}.ts`
  - `frontend/src/components/ChatStage.tsx`
  - `frontend/src/hooks/useCampaignTurnActions.ts`
  - `frontend/src/components/world/mechanics/mechanicsCatalog.ts`
  - `frontend/src/styles/04d-prose-diagnostics.css` (and responsive rules in `15a-responsive-shell-and-mobile.css` / `15b-responsive-phone-and-a11y.css` as needed)

---

## 1. Problem Statement

CyberCantina already provides a clean-room prose repetition analyzer (`0.99.0`, **Context Health → Prose Variety**) and an ephemeral staged guidance drawer (`0.114.0`, **Prose Guidance**), yet three usability gaps limit day-to-day adoption:
1. **Low Discoverability:** Prose Variety lives on the 5th tab inside `ContextHealthModal` and is fetched only after opening that tab. Players rarely notice rising mannerism tics, repeated n-grams, or formulaic sentence openers until repetition has already degraded several turns.
2. **Manual Repetition-Management Friction:** Spotting a recurring tic requires manually opening Context Health, adding `@narrator:` hints, and repeating that cycle whenever the model drifts back into a pattern—especially on closed cloud APIs (Claude, GPT, Gemini) or constrained runtimes that lack `DRY`/`XTC` decode samplers.
3. **No Effectiveness Feedback Loop:** After inserting `@narrator:` prose guidance, players have no visual signal showing whether repetition actually dropped on subsequent turns, whether a pattern ignored the hint (or suffered a "Pink Elephant" rebound), or how overall branch variety is trending over time.

---

## 2. Goals & Non-Goals

### Goals
1. **At-a-Glance Discoverable Indicator (`ProseVarietyPill`):**
   - Place a conditional pill directly beside `ContextHealthPill` in `ChatStageHeader` that stays hidden when prose is `clean` (or `< 3` generated turns) and Auto Mode is Off, surfaces when `overall_status` is `mild` or `elevated` (or when Auto Mode is On), and opens `ContextHealthModal` directly on the `prose_variety` tab in one click.
   - Add a reciprocal **Prose Variety** shortcut button and **Auto Mode** quick-toggle inside `ProseGuidanceDrawer` so users editing guidance manually can jump straight to diagnostics.
   - Keep the indicator and Auto Mode synchronized automatically after every campaign load, branch checkout/rewind, world-settings update, and turn completion (`phase5_complete`) via a lightweight `prose_variety_summary` payload—zero polling and zero extra LLM calls.
2. **Transparent, Bounded Automatic Mode (Auto-Guidance):**
   - Add a per-campaign Auto Mode switch in `CampaignWorldSettings` (defaulting to **Off**), toggleable in **Prose Variety** (with `Gentle` / `Balanced` [default] / `Strict` sensitivity presets) and via the compact quick-toggle in `ProseGuidanceDrawer`.
   - Use **recency-gated activation + hysteresis release** so short dialogue/look beats don't mask ongoing tics and hints don't flicker on/off every turn.
   - Cap auto-injected guidance strictly at **top 3 offenders** and **`<= 400` characters** across `mannerism`, `phrase`, and `opener` categories (leaving `>= 600` characters of `PROSE_GUIDANCE_MAX_CHARS = 1000` reserved for manual user notes).
   - Protect against stubborn models / Pink-Elephant loops with a deterministic **4-turn circuit breaker + 5-turn cooldown** derived from branch turn history.
   - Surface Auto-staged hints transparently inside the Composer's collapsed bar and expanded drawer with an **`Auto`** badge, 10-turn per-pattern **Snooze (`×`)**, edit-to-promote-manual semantics, and `TurnCard` pill attribution.
3. **Deterministic Effectiveness Attribution & Visualization:**
   - Persist lightweight `applied_prose_hints` metadata on `PreTurnAnalysis` (`hint_id`, `category`, `target_term`, `label`, `source`, and deterministic `avoided_on_turn` evaluated against `final_prose` on save).
   - Distinguish `Auto prose guidance`, `@narrator guidance`, and `@narrator + Auto` pills on `TurnCard` with expandable per-hint `✓ avoided` / `↻ still appeared` status.
   - Render three complementary visualizations in **Context Health → Prose Variety**:
     1. **Branch Trend SVG Strip** (per-turn repetition hits + rolling MATTR + manual/auto guidance markers across the window),
     2. **Per-Finding Turn Presence Strip** (mini dot strip per card showing `hit`, `hit while guided`, `clean while guided`, `clean`), and
     3. **Guidance Impact Ledger** (active, resolved, cooled-down, and snoozed interventions with Before → After hit rates, verdict badges, and `Actor Samplers` nudge on `Low Effect`).

### Non-Goals
- Database schema migrations or new SQLite tables (all settings live in `CampaignWorldSettings` JSON; all per-turn attribution lives in `PreTurnAnalysis` JSON).
- Extra LLM calls, external NLP/ML libraries, or Zone 1–3 system prompt mutations (4-zone KV-cache prefixes remain 100% unchanged; all guidance travels strictly via Zone 4 `<prose_guidance>`).
- Cross-branch aggregation across pruned or inactive timeline branches.
- Including `diversity:low_mattr` in Automatic Mode (lexical diversity remains available for manual one-click insertion only).

---

## 3. Data Model & Backend Contracts

### 3.1 Leaf Schemas (`backend/app/schemas/prose_diagnostics.py`)
All new schemas stay leaf-scoped (stdlib + Pydantic only):
```python
ProseAutoSensitivity = Literal["gentle", "balanced", "strict"]
ProseHintSource = Literal["manual", "auto"]
ProseImpactVerdict = Literal["effective", "improving", "low_effect", "evaluating"]
```

1. **`ProseAutoSnoozeRecord`:**
   - `hint_id: str = Field(..., min_length=1, max_length=128)`
   - `label: str = Field(default="", max_length=160)`
   - `snoozed_at_depth: int = Field(..., ge=0)`
   - `snooze_turns: int = Field(default=10, ge=1, le=50)`
   - Active on a branch when `snoozed_at_depth <= active_depth < snoozed_at_depth + snooze_turns` (rewinding below `snoozed_at_depth` automatically ignores future-branch snoozes).
2. **`AppliedProseHintRecord`:**
   - `hint_id: str = Field(..., min_length=1, max_length=128)`
   - `category: DiagnosticCategory`
   - `target_term: str = Field(default="", max_length=160)`
   - `label: str = Field(default="", max_length=160)`
   - `hint_text: str = Field(default="", max_length=200)` (normalized prompt line used by `ProseGuidancePill` to separate Auto vs. Manual entries and by `Edit Last Turn` to exclude Auto-staged lines deterministically)
   - `source: ProseHintSource = "manual"`
   - `avoided_on_turn: bool | None = None` (`True` if 0 matches in that turn's `raw_prose`, `False` if matched, `None` for non-binary categories like `diversity` or legacy/freeform notes; `context_setup.py` forces `avoided_on_turn = None` on ingress so clients cannot spoof turn outcomes before authoritative evaluation in `phase4_stream.py`).
3. **`AutoStagedProseHint`:**
   - `hint_id: str`
   - `category: Literal["mannerism", "phrase", "opener"]`
   - `label: str`
   - `target_term: str`
   - `hint_text: str` (deterministic constructive instruction without volatile `(Nx)` count suffixes)
   - `severity: ProseDiagnosticSeverity`
   - `trigger_reason: str` (e.g., `"3 of last 5 turns"`, `"3 turns in a row"`)
   - `guided_streak: int = 0`
4. **`ProseTurnTrendPoint`:**
   - `turn_id: str`
   - `depth_index: int`
   - `hit_count: int = Field(..., ge=0)`
   - `rolling_mattr: float = Field(..., ge=0.0, le=1.0)` (3-turn rolling window MATTR ending at this turn)
   - `has_manual_guidance: bool = False`
   - `has_auto_guidance: bool = False`
   - `applied_hint_ids: list[str] = Field(default_factory=list)`
   - `avoided_hint_ids: list[str] = Field(default_factory=list)`
5. **`ProseFindingImpactItem`:**
   - `hint_id: str`
   - `category: DiagnosticCategory`
   - `label: str`
   - `target_term: str`
   - `source: ProseHintSource`
   - `status: Literal["active", "resolved", "cooldown", "snoozed"]`
   - `verdict: ProseImpactVerdict`
   - `before_hits: int = Field(..., ge=0)`
   - `before_turns: int = Field(..., ge=0)`
   - `after_hits: int = Field(..., ge=0)`
   - `after_turns: int = Field(..., ge=0)`
   - `guided_turn_depths: list[int] = Field(default_factory=list)`
   - `hit_while_guided_depths: list[int] = Field(default_factory=list)`
   - `cooldown_remaining_turns: int = Field(default=0, ge=0)`
6. **`ProseVarietySummary`:**
   - `overall_status: ProseDiagnosticsStatus`
   - `finding_count: int = Field(default=0, ge=0)`
   - `analyzed_turn_count: int = Field(default=0, ge=0)`
   - `lexical_diversity_mattr: float = Field(default=0.0, ge=0.0, le=1.0)`
   - `auto_mode_enabled: bool = False`
   - `auto_sensitivity: ProseAutoSensitivity = "balanced"`
   - `active_auto_hints: list[AutoStagedProseHint] = Field(default_factory=list)`
   - `cooldown_hint_ids: list[str] = Field(default_factory=list)`
   - `snoozed_hint_ids: list[str] = Field(default_factory=list)`
7. **`ProseDiagnosticsResponse` Extensions (backward-compatible defaults):**
   - `window_turn_depths: list[int] = Field(default_factory=list)`
   - `auto_mode_enabled: bool = False`
   - `auto_sensitivity: ProseAutoSensitivity = "balanced"`
   - `active_auto_hints: list[AutoStagedProseHint] = Field(default_factory=list)`
   - `snoozed_hints: list[ProseAutoSnoozeRecord] = Field(default_factory=list)`
   - `cooldown_hint_ids: list[str] = Field(default_factory=list)`
   - `turn_trend: list[ProseTurnTrendPoint] = Field(default_factory=list)`
   - `guidance_impacts: list[ProseFindingImpactItem] = Field(default_factory=list)`

### 3.2 Campaign Settings, Turn Payloads & Layering
- **`CampaignWorldSettings` (`backend/app/schemas/turn/pre_turn.py`):**
  - `prose_auto_guidance_enabled: bool = False`
  - `prose_auto_sensitivity: ProseAutoSensitivity = "balanced"`
  - `prose_auto_snoozes: list[ProseAutoSnoozeRecord] = Field(default_factory=list, max_length=30)`
  - In TypeScript (`frontend/src/types/turn.ts`), these three fields are optional (`?:`) so existing `WorldInspectorModal` saves (`useWorldInspectorState.ts` / `worldInspectorActions.ts`) omit them cleanly without type errors, and `update_campaign_world_settings` preserves existing backend values whenever omitted from `PATCH`.
- **`CampaignWorldSettingsPatchRequest` (`backend/app/routers/campaign_routes/schemas_and_gate.py`):**
  - `prose_auto_guidance_enabled: bool | None = None`
  - `prose_auto_sensitivity: ProseAutoSensitivity | None = None`
  - `prose_auto_snoozes: list[ProseAutoSnoozeRecord] | None = Field(default=None, max_length=30)`
  - `add_prose_auto_snooze: ProseAutoSnoozeRecord | None = None` (upserts by `hint_id` and prunes expired/oldest beyond 30)
  - `remove_prose_auto_snooze_hint_id: str | None = Field(default=None, max_length=128)` (one-click **Unmute**)
- **`PreTurnAnalysis` (`backend/app/schemas/turn/pre_turn.py`) & `TurnSubmitRequest` (`backend/app/schemas/turn/records_and_requests.py`):**
  - `applied_prose_hints: list[AppliedProseHintRecord] = Field(default_factory=list)` (`max_length=12` on `TurnSubmitRequest`).
  - **No-Silent-Injection Contract:** The backend surfaces `active_auto_hints` in `prose_variety_summary` for transparent Composer staging and **never** silently mutates `TurnSubmitRequest.prose_guidance` behind the client's back.
- **`CampaignStateBundle` & `CampaignTurnDelta` (`backend/app/schemas/turn/records_and_requests.py`):**
  - `prose_variety_summary: ProseVarietySummary | None = None`
  - **Strict `tach.toml` Compliance & Slim Delta Support:** `app.db` never imports `app.services`. `prose_variety_summary` is computed and attached at the router layer (`app.routers.campaign_routes` -> `prose_diagnostics_routes.py`):
    - For full `CampaignStateBundle` responses (`crud_and_state.py`: `get_campaign_state`, `checkout_campaign_branch`, `delete_campaign_last_turn`, `delete_campaign_turn`, `update_campaign_world_settings`; `turn_delete_routes.py`: `delete_campaign_turn_subtree`; `turn_streaming.py`: `post_turn`, `retry_turn_phase5`; `phase5_dispatch.py`: `execute_retry_turn_phase5`), attach from `bundle`.
    - For slim `CampaignTurnDelta` payloads (`phase5_dispatch.py`: `phase5_complete`, which omits `active_branch_turns`), compute via `build_prose_variety_summary_from_turns(campaign, branch_turns=[*ctx.branch_turns, state_delta.turn], character_records=..., visible_locations=...)` using in-memory `ctx` data with zero extra DB queries.

### 3.3 Stable Hint IDs & Prompt Text Hygiene
- In `backend/app/services/prose_diagnostics.py`, remove volatile `({total}x)` from `RepeatedPhraseItem.hint_text` (keep counts on `CorrectiveHintItem.label` only).
- Canonical `hint_id` keys:
  - Mannerisms: `mannerism:<family_id>`
  - Repeated phrases: `phrase:<phrase.replace(' ', '_')>`
  - Sentence openers: `opener:<opener.replace(' ', '_')>`
  - Lexical diversity: `diversity:low_mattr`

---

## 4. Automatic Mode & Effectiveness Algorithms

### 4.1 Recency-Gated Activation & Hysteresis (`backend/app/services/prose_auto_guidance.py`)
Only `mannerism`, `phrase`, and `opener` findings surfaced by `analyze_campaign_prose(..., window=20)` (plus hysteresis carry-over candidates from `parent_turn.pre_turn.applied_prose_hints`) on the active branch (`depth_index > 0`, `actor_id != "__arrival__"`, non-empty `raw_prose`) are eligible for Auto Mode. Each candidate is matched per turn using canonical `family_id` (extracted from `hint_id` for `mannerism`) or `target_term` (for `phrase`/`opener`). Let `turn_hits` be the ordered list of booleans (whether pattern matched on each generated turn up to the active leaf).

| Sensitivity | Activation Threshold (must also hit in ≥1 of last 2 turns) | Hysteresis Release Condition |
|---|---|---|
| `gentle` | `>= 4` hits in last `6` turns **OR** `>= 4` consecutive trailing hits | `0` hits in last `2` consecutive turns **AND** `<= 1` hit in last `6` turns |
| `balanced` *(default)* | `>= 3` hits in last `5` turns **OR** `>= 3` consecutive trailing hits | `0` hits in last `2` consecutive turns **AND** `<= 1` hit in last `5` turns |
| `strict` | `>= 2` hits in last `4` turns **OR** `>= 2` consecutive trailing hits | `0` hits in last `3` consecutive turns **AND** `<= 1` hit in last `4` turns |

- **Hysteresis persistence:** If a `hint_id` was active on the immediate parent turn (`source == "auto"` in `parent_turn.pre_turn.applied_prose_hints`) and has **not** met the release condition yet, it stays active even if it dipped slightly below the activation threshold.
- **Cap & Budget Reservation:** Sort active candidates by `(severity_rank, -recency_score, -recent_hits, hint_id)`, take up to **3** entries whose joined `\n`-separated text fits within **`400`** characters (leaving `>= 600` chars of `PROSE_GUIDANCE_MAX_CHARS = 1000` for user manual guidance).
- **Pink-Elephant Circuit Breaker (5-Turn Deterministic Cooldown):**
  - Walk generated turns on the active branch in chronological order (`0 .. active_gen_idx`). Identify any contiguous 4-turn block where `hint_id` had `source == "auto"` in `pre_turn.applied_prose_hints`.
  - If `>= 3` of those 4 guided turns recorded a hit (`avoided_on_turn is False`, or deterministic prose fallback match if `None`), the breaker trips at the 4th guided turn's generated-turn index `trip_idx`.
  - While `0 <= (active_gen_idx - trip_idx) < 5`, `hint_id` is in deterministic cooldown with `cooldown_remaining_turns = 5 - (active_gen_idx - trip_idx)` (evaluated across any non-restarted streak after previous cooldowns).
  - Because cooldown is derived purely from branch turn history, rewinding or switching branches automatically clears future-branch cooldowns.
- **Snooze Check:** Any `hint_id` with an active `ProseAutoSnoozeRecord` (`snoozed_at_depth <= active_depth < snoozed_at_depth + snooze_turns`) is excluded from `active_auto_hints`.

### 4.2 Turn-Level & Branch-Level Effectiveness (`backend/app/services/prose_diagnostics_impact.py`)
1. **Per-Turn Attribution (`evaluate_applied_hints_against_prose`):**
   - Called in `backend/app/routers/campaign_routes/turn_exec/phase4_stream.py` immediately after `final_prose` is finalized and before `ctx.repo.save_turn_node(...)`.
   - `context_setup.py` sanitizes incoming `TurnSubmitRequest.applied_prose_hints` (max 12, **forcing `avoided_on_turn = None` on ingress** so clients cannot spoof outcomes) and preserves structured attribution onto `ctx.pre_turn.applied_prose_hints` in `phase1_to_3.py`.
   - Reuses linear token/sentence matching from `prose_diagnostics.py` (proper-noun & markdown/quote normalization consistent with analyzer):
     - `mannerism:<family_id>` → `True` iff 0 variant matches in `final_prose`.
     - `phrase:<slug>` → `True` iff 0 n-gram matches in `final_prose` (using `target_term` tokens, falling back to `hint_id` suffix).
     - `opener:<slug>` → `True` iff 0 non-dialogue sentences open with that 2-word opener in `final_prose` (using `target_term` tokens, falling back to `hint_id` suffix).
     - `diversity:low_mattr` → `None`.
2. **Branch Trend (`turn_trend`):**
   - Computed over the requested analysis window (`10` / `20` / `35` turns) for `ProseDiagnosticsResponse`.
   - `hit_count` counts total occurrences on that turn across detected mannerisms, repeated phrases, and sentence openers; `rolling_mattr` computes 3-turn rolling MATTR ending at each turn; flags `has_manual_guidance` / `has_auto_guidance` inspect `turn.pre_turn.prose_guidance` + `turn.pre_turn.applied_prose_hints`.
3. **Guidance Impact Ledger (`guidance_impacts`):**
   - Summarizes every `hint_id` with `applied_prose_hints` in the window (plus active/cooldown/snoozed items):
     - **Status precedence:** `snoozed` > `cooldown` > `active` > `resolved`.
     - **Before window:** up to 5 available generated turns immediately preceding the first guided turn for `hint_id` (`before_turns` may be `0..5`).
     - **After window:** from the first guided turn forward up to the end of the analysis window (or next 5 turns).
     - **Verdict thresholds (`before_rate = before_hits / before_turns`, `after_rate = after_hits / after_turns`):**
       - If `status == "cooldown"` → `low_effect`.
       - Else if `after_turns < 2` (and not already 2 clean guided turns) → `evaluating`.
       - Else if `before_turns == 0` or `before_hits == 0` (zero-baseline): `effective` when `after_hits == 0`, `low_effect` when `after_hits >= 2`, otherwise `evaluating`.
       - Else (`before_rate > 0`): `reduction = (before_rate - after_rate) / before_rate`; `effective` if `after_hits == 0` or `reduction >= 0.50`, `improving` if `0.15 <= reduction < 0.50`, else `low_effect`.

---

## 5. Frontend UX & Interaction Flows

### 5.1 Header Indicator (`ProseVarietyPill.tsx` + `ChatStageHeader.tsx`)
- Rendered directly beside `ContextHealthPill` inside `.stage-title-row`:
  - **Hidden** when `!summary.auto_mode_enabled` and (`summary.overall_status === "clean"` or `"insufficient_data"` or `!summary`).
  - **Active Alert (`!auto_mode_enabled` + `mild`/`elevated`):** amber pill showing `Sparkles` + `<N> tics` (or `Variety` on compact viewports), tooltip summarizing status + MATTR + top finding count.
  - **Auto Mode On + Active Auto Hints (`active_auto_hints.length > 0`):** amber/violet pill showing `Sparkles` + `Auto · <N>`.
  - **Auto Mode On + Clean (`active_auto_hints.length === 0`):** subtle muted/violet-tinted `Auto` pill so the user always sees Auto Mode is watching.
- Clicking `ProseVarietyPill` opens `ContextHealthModal` directly to `initialTab="prose_variety"`.

### 5.2 Composer Coexistence (`ProseGuidanceDrawer.tsx`, `useProseGuidanceState.ts`, `useProseVarietyAutoState.ts`)
- **Entry Shape (`ProseGuidanceEntry`):**
  - `id: string`, `text: string`, optional `source?: "manual" | "auto"`, `diagnosticHintId?: string`, `category?: DiagnosticCategory`, `targetTerm?: string`, `label?: string`.
- **Syncing Auto-Hints with Staged Manual Rows (`manualEntries` vs. `autoEntries`):**
  - Keep `manualEntries` cleanly separated from `autoEntries` (with per-turn `promotedAutoIds` and optimistic snoozes) inside `useProseGuidanceState` / `useProseVarietyAutoState`, combining them into `entries` for display and send:
    - Whenever `bundle.prose_variety_summary` updates (initial load, `phase5_complete`, branch switch, world-settings patch), `autoEntries` reconciles to `summary.active_auto_hints` (excluding `promotedAutoIds` and optimistic snoozes) without disturbing `manualEntries`.
    - `applyPhase5TurnDelta` (`frontend/src/utils/turnDelta.ts`) copies `prose_variety_summary: delta.prose_variety_summary ?? prev.prose_variety_summary` so `phase5_complete` updates reach `ChatStage` immediately.
    - **`clearProseGuidance()`** (used by `useChatStageEffects` on campaign/branch change and by `useTurnSubmission` after turn Send) clears **only** `manualEntries` (`+ promotedAutoIds`) and **never** triggers snooze PATCH requests.
    - **`clearAllByUser()`** (Drawer `Clear All` and Collapsed Bar `×`) clears `manualEntries` **and** snoozes all currently active Auto rows for 10 turns via `onPatchCampaignWorldSettings`.
  - Total character budget (`1,000` chars) covers combined manual + auto rows; because auto-hints are capped at `<= 400` chars server-side, manual authoring room is guaranteed.
- **Collapsed Bar & Expanded Drawer UX:**
  - `ProseGuidanceCollapsedBar` renders whenever `nonEmptyCount > 0`, showing count (`3 · 2 Auto` or `Auto · 2` when all rows are auto), single-entry preview when `1`, combined `X / 1000` budget pill, and `×` clear/snooze button.
  - `ProseGuidanceDrawer` header adds:
    - Compact **`Auto`** toggle switch (calls `onToggleAutoMode`),
    - **`Prose Variety`** button (opens `ContextHealthModal` on `prose_variety` tab).
  - Each `Auto` row renders an **`Auto`** badge and trigger tooltip (`e.g., "3 of last 5 turns"`):
    - **Editing an `Auto` row's text** immediately promotes that row to `source: "manual"` for the current turn (recording its `diagnosticHintId` in `promotedAutoIds` so incoming auto sync doesn't duplicate it).
    - **Clicking Trash (`×`) on an `Auto` row** removes it immediately and calls `PATCH /api/campaigns/{id}/world-settings` (`add_prose_auto_snooze`, 10 turns at current leaf depth) via `AppAuthenticatedWorkspace.tsx` -> `ChatStageProps.onPatchCampaignWorldSettings` -> `turnActions.handleUpdateCampaignWorldSettings`.
    - **Clicking `Clear All`** calls `clearAllByUser()`, clearing all manual rows and snoozing all currently active Auto rows for 10 turns.
  - New fields on `ChatComposerProseGuidanceProps` (`autoModeEnabled?`, `onToggleAutoMode?`, `onOpenProseVariety?`) remain optional so existing test call sites compile unchanged.
- **Turn Submission, Streaming Preview, Swipes & `Edit Last Turn`:**
  - `useTurnSubmission` forwards `appliedProseHints` alongside `proseGuidance` on **all** turn-sending paths (standard Send, Narrator popover actions, Search button, and Quick Exits) via `CampaignTurnSendOptions` and `frontend/src/utils/turnSubmitPayload.ts`.
  - `LiveStreamState` (`chatHelpers.tsx`) carries `appliedProseHints`, and `LiveStreamingTurnCard.tsx` passes `appliedHints={liveStream.appliedProseHints}` to `ProseGuidancePill` so the streaming card displays `Auto prose guidance` / `@narrator + Auto` immediately without flashing `@narrator guidance`.
  - `buildReplayOptions` in `useTurnEditAndActions.ts` preserves `appliedProseHints` on Swipe/Regenerate (resetting `avoided_on_turn: null`).
  - `Edit Last Turn` in `useTurnEditAndActions.ts` excludes Auto-staged `hint_text` lines (matched via `turn.pre_turn.applied_prose_hints` where `source === "auto"`) so only user-authored manual rows hydrate as manual entries, while `auto` rows remain governed by the parent branch's Auto Mode evaluation.

### 5.3 TurnCard Attribution (`ProseGuidancePill.tsx` & `TurnCard.tsx`)
- `ProseGuidancePill` accepts `guidance: string` and optional `appliedHints?: AppliedProseHintRecord[]`:
  - Pill label:
    - All `source === "auto"` (and no extra unattributed manual lines) → **`Auto prose guidance`**
    - Mixed `auto` + `manual` (or unattributed text alongside auto hints) → **`@narrator + Auto`**
    - Manual only (or legacy turns without `applied_prose_hints`) → **`@narrator guidance`**
  - Expanded body displays each applied hint with an `Auto` / `Manual` chip and, when `avoided_on_turn !== null`, an outcome pill:
    - `avoided_on_turn === true` → **`✓ avoided`** (emerald)
    - `avoided_on_turn === false` → **`↻ still appeared`** (amber)
  - Any additional free-form manual `@narrator:` lines render cleanly below.

### 5.4 Context Health → `Prose Variety` Tab (`ContextHealthProseTab.tsx` & `proseDiagnostics/`)
1. **`ProseAutoModeBar.tsx`:**
   - Top control strip with **Auto Mode** switch, **Sensitivity** segmented selector (`Gentle` / `Balanced` / `Strict`) when enabled, active auto-hint count (`N/3 active`), and **Snoozed (M)** expandable chip list with one-click **Unmute** (`remove_prose_auto_snooze_hint_id`).
2. **`ProseTrendSparkline.tsx`:**
   - Pure inline SVG visualization across `turn_trend`:
     - Vertical hit-count bars per turn (colored by status intensity),
     - Smooth rolling MATTR polyline overlay (`0%–100%`),
     - Top/bottom turn markers for **Manual** (emerald/cyan) and **Auto** (violet/amber) guided turns,
     - Accessible `<title>` tooltips and compact legend (`Hits`, `MATTR`, `Auto Guided`, `Manual Guided`).
3. **`ProseGuidanceImpactPanel.tsx`:**
   - Lists `guidance_impacts` cards with `Auto` / `Manual` badge, Before → After hit counts (`4/5 turns → 0/4 turns`), status chip (`Active`, `Resolved`, `Cooldown (5t)`, `Snoozed`), and verdict pill:
     - `Effective` (emerald), `Improving` (cyan), `Low Effect` (amber, with inline **`Actor Samplers`** button to tune `DRY`/`XTC`), `Evaluating…` (muted).
4. **`ProseTurnPresenceStrip.tsx`:**
   - Compact horizontal dot strip on every Mannerism, Repeated Phrase, and Sentence Opener card aligned with `window_turn_depths`:
     - `hit` (unguided hit), `hit_guided` (hit despite guidance — amber ring/star), `clean_guided` (guided turn with 0 hits — emerald diamond/dot), `clean` (neutral faint dot).
   - Paired with accessible `title` tooltip + compact depth range label.
5. **Per-Finding `+ @narrator:` Staging & `Auto-active` State:**
   - `onInsertNarratorHint(hintText, meta?)` and `onApplyTopNarratorHints(hints, metas?)` accept optional structured metadata (`{ hintId, category, targetTerm, label }`) so manually added diagnostic hints carry attribution into `applied_prose_hints` while keeping existing callers/tests backward-compatible.
   - When a finding is already active in `summary.active_auto_hints`, its card button renders an **`Auto-active`** disabled badge instead of `+ @narrator:` so users don't duplicate auto-staged hints manually.
