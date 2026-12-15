---
feature: fast-track-exits
target_version: TBD
document_type: plan
status: draft
last_updated: 2026-12-15
---

# Implementation Plan — Fast-Track Movement via Connected Exits

**Feature Spec:** [FRD.md](./FRD.md) | **Architectural Review:** [REVIEW.md](./REVIEW.md)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/fast-track-exits` (`feat/fast-track-exits`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Schemas, Sentinel Constants, `.zcc` Remapping & DB Hydration Parity
*(Keep zero-headroom files within baseline caps; zero SQLite schema migrations; backend `ruff` / `pyright` / `tach check` remain green at end of stage.)*

- [x] **Turn Schemas (`backend/app/schemas/turn/post_turn_deltas.py`, `records_and_requests.py`, `__init__.py`):**
  - Add `FastTravelSummary` model (`from_location_id`, `from_location_name`, `to_location_id`, `to_location_name`, `edge_id`, `direction_label`, `compass_direction`, `elapsed_minutes`, `prev_world_timestamp`, `new_world_timestamp`, `access_status`, `via_item_name`, `companion_ids`, `companion_names`, `missed_appointment_notes`) and `fast_travel: FastTravelSummary | None = None` on `PostTurnStateDelta`.
  - Add `fast_travel_edge_id: str | None = Field(default=None, max_length=128)` to `TurnSubmitRequest`.
  - Export shared sentinel constants `SYNTHETIC_WAYPOINT_ACTORS = frozenset({"__arrival__", "__fast_travel__"})` and `NON_CHARACTER_ACTORS = frozenset({"__narrator__", "__solo__", "__arrival__", "__fast_travel__"})` from `app.schemas.turn`.
- [x] **Atomic Turn Persistence & `.zcc` Post-Turn Remapping:**
  - Add `save_fast_travel_turn(...)` in `backend/app/db/repos/turns/save_turn.py` (using a single `BEGIN IMMEDIATE` transaction to write `turn_nodes`, `world_state_snapshots`, `persona_turn_states` with reset `physical_stance`/`physical_context` and preserved items/`player_bypass_blocked_links`, `character_states`, `campaigns.active_leaf_turn_id`, and `AppointmentHistoryMixin.upsert_appointment_history_rows_conn`).
  - Update `_remap_post_turn_json` (`backend/app/services/zcc/campaign_remap_turns.py`) to remap `post_turn["fast_travel"]` (`from_location_id`, `to_location_id`, `edge_id`, `companion_ids`).
  - Update `_filter_turns_secret_movement_state` (`backend/app/db/repos/turns/bundles.py`) to sanitize/preserve spoiler-safe `post_turn.fast_travel` state in Player Mode.
- [x] **Backend DB & Engine Sentinel Parity:**
  - Replace inline `"__arrival__"` / `("__narrator__", "__arrival__", "__solo__")` checks with `SYNTHETIC_WAYPOINT_ACTORS` / `NON_CHARACTER_ACTORS` across:
    - `backend/app/db/repos/turns/props_and_hydration.py` (all 3 SQL `CASE WHEN` joins at lines 282/369/426, `update_turn_bookmark` at line 469 rejecting `SYNTHETIC_WAYPOINT_ACTORS`, and `_parse_turn_cognitions_json` at line 534).
    - `backend/app/db/repos/turns/slim_bundle.py` (SQL `CASE WHEN` at line 88 and `get_campaign_character_bond_history` at line 730), `slim_projections.py` (`_extract_speaker_display` at line 88), `save_turn.py` (`eff_cognitions` at line 347), `subtree_delete.py` (`_is_bookmark_eligible_row` at line 45).
    - `backend/app/db/repos/campaigns.py` (`compute_continuous_stay_start` at line 79), `backend/app/db/repos/campaign_lore_items/items.py` (line 386), `backend/app/db/turn_verbatim.py` (lines 222, 244, 280, 402, 421, 474).
    - `backend/app/engine/bundled_activation.py` (`_SENTINEL_ACTORS`), `affective/models.py` (line 183), `model_router.py` (line 161), `chapter_routing.py` (line 288), `char_agent/matching.py` (line 107).
    - `backend/app/engine/clerk/{context,stage0_dispatch,stage3_inventory_parties,stage4_movement_gossip,episodic}.py`.
    - `backend/app/services/prose_diagnostics_core.py` (lines 151, 165, 198), `backend/app/routers/campaign_routes/{crud_and_state,turn_exec/phase5_dispatch}.py` (including `phase5_dispatch.py:335`).

---

## Stage 2: Pure Appointment Outcomes & Fast-Travel Engine
*(Register new modules in `backend/tach.toml` before Stage 3 imports them; every new file `<= 450` LOC and every Python function `<= 150` LOC.)*

- [x] **Shared Pure Appointment-Outcome Helper (`backend/app/engine/appointment_outcome_effects.py` + `backend/tach.toml`):**
  - Register `app.engine.appointment_outcome_effects` in `backend/tach.toml` (`depends_on = ["app.engine.affective_engine", "app.engine.movement", "app.schemas"]`) and add it to `app.engine.clerk`'s `depends_on`.
  - Extract pure `compute_appointment_outcome_effects(...)` (building `appointment_history` row dicts, no-show `MemoryShard` additions, CARE `apply_gottman_relational_event` shifts, and spoiler-safe player-relevant `missed_appointment_notes` masked with `non_secret_reachable_ids`) and wire `backend/app/engine/clerk/appointment_outcomes.py` to delegate to it.
- [x] **Pure Fast-Travel Engine (`backend/app/engine/fast_travel.py` + `backend/tach.toml`):**
  - Register `app.engine.fast_travel` in `backend/tach.toml` (`depends_on = ["app.engine.affective_engine", "app.engine.appointment_outcome_effects", "app.engine.bundled_activation", "app.engine.movement", "app.engine.parties", "app.engine.spatial_access", "app.engine.world_clock", "app.schemas"]`).
  - Implement `is_fast_travel_request_eligible(...)`: validates standard mode, no whispers/choices/party_action/search/forced-dice/guidance/override.
  - Implement `resolve_fast_travel_edge_and_access(...)`: finds directed edge from `active_location.id`, enforces `not edge.is_secret or is_edge_revealed(...)` (even under `unlock_lore=True`), verifies `edge.to_location_id in visited_location_ids`, evaluates `resolve_actor_edge_access(...)` with player + co-located party access, and rejects unblocked hazard edges (`not edge.is_blocked and bool(edge.obstacles)`).
  - Implement `check_origin_clear_for_fast_travel(...)`: identifies co-located `USER_PARTY_MEMBER_ID` companions, checks no stationary non-player NPC parties at `active_location.id`, checks no ongoing appointments (`status in ("ongoing", "ongoing_partial")`) involving co-located units/player at `active_location.id`, and verifies zero awake non-party NPCs at `active_location.id` via `evaluate_bundled_character_activations(..., parent_turn=parent_turn)` + `is_bundled_character_promoted(...)`.
  - Implement `simulate_fast_travel_turn(...)` purely on in-memory copies:
    - Computes `elapsed_minutes = derive_travel_minutes(edge.distance_meters, edge.speed_modifier)` (`>= 1` min) and `new_timestamp = advance_world_timestamp(prev_timestamp, elapsed_minutes)`.
    - Relocates player-party `PartyRecord.location_id` + companions (`current_location_id`, `resolve_post_turn_physical_state(..., location_changed=True)`, CARE projection to `new_campaign_elapsed`) and computes updated `PersonaTurnStateSnapshot` stance reset (`resolve_post_turn_physical_state`).
    - Runs `advance_all_offscreen_movements_with_appointments(...)`, `finalize_requested_appointment_ends(...)`, and `compute_appointment_outcome_effects(...)` in memory.
    - Checks post-tick occupancy at `dest_id`: if any non-player NPC party is stationary at `dest_id`, any `arrived_at_player_location` event landed at `dest_id`, or any non-party character at `dest_id` is awake via `evaluate_bundled_character_activations(..., parent_turn=None)` / `is_bundled_character_promoted(...)`, returns `FastTravelAttemptResult(eligible=False, fallback_reason=...)`.
    - Otherwise returns `FastTravelSimulationPlan` (updated `WorldStateSnapshot` preserving `met_character_ids`, `CharacterStateSnapshot`s, `PersonaTurnStateSnapshot`, `appointment_history_rows`, per-character memory shard additions, and `FastTravelSummary`).

---

## Stage 3: Turn Execution Pipeline & Zone 2/3/4 Context Integration
*(Keep `assembler.py <= 834`, `zone4_ephemeral.py <= 800`, `build_zone4_ephemeral_tail_frame <= 532`, `context_setup.py <= 800`.)*

- [x] **Fast-Track Turn Executor (`backend/app/routers/campaign_routes/turn_exec/fast_travel_exec.py` + `tach.toml`):**
  - Add `app.engine.fast_travel` to `app.routers.depends_on` in `backend/tach.toml`.
  - Implement `try_execute_fast_travel_stage(ctx)`:
    - Evaluates `simulate_fast_travel_turn` against `ctx`.
    - On `eligible=False`, returns immediately without yielding or mutating `ctx` so `_execute_turn_stream_events_unlocked` falls seamlessly into `run_phase1_and_discovery` on the same SSE stream.
    - On `eligible=True`, calls `repo.save_fast_travel_turn(...)`, persists any missed-appointment memory shards via `await repo.aupdate_campaign_character_memories(...)`, builds `CampaignTurnDelta` (`get_campaign_turn_delta` + `attach_delta_prose_variety_summary` + `project_turn_delta_for_slim`), sets `ctx.fast_travel_completed = True`, and yields `turn_saved` + `phase5_complete`.
- [x] **Pipeline Wiring (`turn_streaming.py` & `types.py`):**
  - Add `fast_travel_completed: bool = False` on `TurnExecutionContext` and run `try_execute_fast_travel_stage` right after `prepare_turn_context` inside `_execute_turn_stream_events_unlocked` (short-circuiting Phases 1–5 when `ctx.fast_travel_completed` is `True`).
- [x] **Zone 2 / Zone 3 / Zone 4 Continuity (`context/assembler.py`, `zone2_episodic.py`, `zone4_ephemeral.py`, `context_setup.py`):**
  - Add `append_recent_fast_travel_cue(base_cue, branch_turns=branch_turns)` in `backend/app/engine/context/zone4_ephemeral.py` (keeping `zone4_ephemeral.py <= 800` and leaving `build_zone4_ephemeral_tail_frame <= 532` untouched!) and invoke it right after `append_pending_join_arrival_cues(...)` in BOTH `context_setup.py:294` and `assembler.py:_safe_recent_arrivals_cue` (replacing lines without exceeding `assembler.py` 834 LOC) so `<recent_transit>` reaches both Phase 3 Cognition and Phase 4 Prose.
  - Exclude `SYNTHETIC_WAYPOINT_ACTORS` from Zone 3 verbatim turns (`assembler.py:495`), Zone 2 episodic witness/turn lists (`zone2_episodic.py:567`), and Zone 4 `resolve_character_previous_state` unwind (`zone4_ephemeral.py:156,159`).

---

## Stage 4: Frontend State, Exits Toggle & Coalesced Chat Banner
*(Keep `ChatStage.tsx <= 800`, `useCampaignTurnActions.ts <= 826`, `branchGraphLayout.ts <= 1302`, CSS partials `<= 900`.)*

- [x] **Types, Payload & Flicker-Free SSE State (`frontend/src/types/turn.ts`, `frontend/src/utils/turnSubmitPayload.ts`, `frontend/src/hooks/useCampaignTurnActions.ts`):**
  - Add `FastTravelSummary` interface, `fast_travel?: FastTravelSummary | null` on `PostTurnStateDelta`, `fastTravelEdgeId?: string | null` on `CampaignTurnSendOptions`, `fast_travel_edge_id?: string | null` on `TurnSubmitOptions`, and `isFastTravelPending?: boolean` on `LiveStreamState`.
  - Update `buildTurnSubmitPayload` in `turnSubmitPayload.ts` to forward `fast_travel_edge_id`, and extract `buildInitialLiveStreamState(...)` into `turnSubmitPayload.ts` (shrinking `useCampaignTurnActions.ts` below `826` LOC) setting `isFastTravelPending: Boolean(opts.fastTravelEdgeId)`.
- [x] **Pure Helpers (`frontend/src/utils/fastTravelHelpers.ts`):**
  - `isSyntheticWaypointTurn(turn)` (`__arrival__` or `__fast_travel__`), `isFastTravelTurn(turn)`, and `resolveWaypointNodeDescription(turn, locationName)`.
  - `loadFastMoveExitsPreference()` / `saveFastMoveExitsPreference()` (`localStorage` key `"cybercantina.fastMoveExits"`, default `true`).
  - `isExitFastTravelCueEligible(...)`: evaluates Fast Move toggle, no client bypass, origin room clear (no awake non-party NPCs/parties, no ongoing player-involving appointment), `destination.is_visited !== false`, `resolveActorEdgeAccess().traversable === true`, and no unblocked physical hazards (`!(!nb.is_blocked && nb.obstacles.length > 0)`). **Never** inspects destination occupancy.
  - `groupTurnsWithFastTravelRuns(turns)` coalescing consecutive `__fast_travel__` turns within a feed segment, plus `FastMoveComposerProps` type (`{ enabled: boolean; onToggle: () => void; eligibleEdgeIds: ReadonlySet<string> }`).
- [x] **Composer & Submission (`useTurnSubmission.ts`, `ComposerFooterControls.tsx`, `ChatComposer.tsx`, `ChatStage.tsx`):**
  - Pass `bundle` (or `fastMoveBundleContext`) into `useTurnSubmission` to compute `fastMove` (`FastMoveComposerProps`) and return it on a single `fastMove` prop (passed through `ChatStage.tsx` → `ChatComposer.tsx` → `ComposerFooterControls.tsx`, keeping `ChatStage.tsx <= 800`).
  - Update `handleQuickExit(nb)` (`useTurnSubmission.ts`) to send `fastTravelEdgeId: nb.edge_id` when Fast Move is ON and no client bypass is active (`cleanEffectiveRawInput.trim().length > 0 || Boolean(effectiveProseGuidance) || diceMode === "forced" || totalStagedOptionsCount > 0 || decomposedInput.whispers.length > 0 || activeSlash !== null`).
  - Render the persisted **Fast Move** toggle in the `Exits` popover header (`ComposerFooterControls.tsx`) and subtle Fast Move cue badge on `eligibleEdgeIds` rows.
- [x] **Coalesced Chat Banner & Waypoint Parity (`FastTravelBannerCard.tsx`, `ChatTurnFeed.tsx`, `TurnCard.tsx`, `branchGraphLayout.ts`, `BranchGraphOverlays.tsx`, `storyBookmarks.ts`, `ChapterCreateModal.tsx`, `turnDelta.ts`, `midCampaignCharacter.ts`, `relationalHistory.ts`):**
  - Render `FastTravelBannerCard` in `ChatTurnFeed.tsx` for single and coalesced consecutive `__fast_travel__` turns (`Moved: Lobby → Hallway → Library · 6 min · 14:11`), preserving `renderLoadEarlierBar()` before the first unchaptered item, auto-expanding with `data-turn-id` anchors when `highlightedTurnId` matches any hop in the group, showing compact pills (access used, companions moved, missed-appointment notes), and enabling Undo (`Delete`) on the trailing hop when `isLastTurn && hasDeleteLastHandler && !hasDescendants && !isChapterBoundaryLocked`.
  - Suppress rendering `LiveStreamingTurnCard` in `ChatTurnFeed.tsx` while `liveStream.isFastTravelPending && !liveStream.routingDecision && !liveStream.preTurn && !liveStream.proseText`.
  - Handle `isFastTravelTurn(turn)` in `TurnCard.tsx` (delegating to `FastTravelBannerCard`) and update `branchGraphLayout.ts` (`<= 1,302` LOC), `BranchGraphOverlays.tsx:415`, `storyBookmarks.ts`, `ChapterCreateModal.tsx`, `turnDelta.ts`, `midCampaignCharacter.ts`, and `relationalHistory.ts`.
- [x] **Styles (`04e-arrival-and-pass-time.css`, `05a-composer-and-wand.css`):**
  - Add `.fast-travel-banner*` and `.exits-fast-move-*` styles in `@layer features` using semantic tokens from `00-tokens.css` (zero `!important`, `<= 900` LOC per file).

---

## Stage 5: Documentation, Automated Tests & Full Verification

- [x] **In-App Codex (`frontend/src/components/world/mechanics/mechanicsCatalog.ts`):**
  - Document **Fast Move via Connected Exits** (toggle, spoiler-safe cues, automatic narration fallback on encounters/obstacles/drafts, clock & off-screen parity, coalesced banners) under `Parties, Map & Travel`.
- [ ] **Planned `../cybercantina-wiki` Updates (deferred until merge time per parallel worktree protocol):**
  - `Playing-Directing-and-Mechanics.md`: Document Fast Move in the composer `Exits` section (toggle behavior, automatic fallback when encountering NPCs or hazards, clock/off-screen continuity, Undo).
  - `Live-Inspector-Map-and-Timeline.md`: Note `__fast_travel__` coalesced banners in chat and waypoint absorption in the Branch Graph & Bookmarks.
  - `First-Campaign-and-Interface-Tour.md`: Mention Fast Move toggle in the `Exits` popover tour.
- [x] **Backend Tests (`backend/tests/test_fast_track_exits.py`):**
  - Eligible open visited empty exit → 0 LLM calls, finalized `__fast_travel__` node saved (`telemetry=None`, non-null `post_turn`), `derive_travel_minutes` min 1m + clock advance, CARE decay, player + companion posture reset, `scene_flags = [f"At {dest.name}"]`, `met_character_ids` unchanged.
  - Player party co-traveling companions relocate & decay CARE; `accessible_item` / `accessible_clearance` / `branch_unlocked` / `accessible_escort` fast-track cleanly; unblocked edge with `obstacles` falls back to normal turn.
  - Unvisited destination, unrevealed secret exit (even in GM Mode), blocked exit without access, origin awake non-party NPC/party, origin ongoing appointment, forced dice, whispers, choices, prose guidance all fall back seamlessly into Phase 1–5 on the same SSE stream (and sync `/turns`).
  - TOCTOU arrival test: empty destination at click time becomes occupied by an off-screen NPC arriving during `elapsed_minutes` → aborts fast-track cleanly with zero partial writes and runs normal narrated turn.
  - Dormant `world_bundled` local (with library companion present) does not block fast-track; sticky/promoted local blocks fast-track.
  - Missed-appointment outcomes during fast-track persist `appointment_history` rows, vector-indexed memories (`aupdate_campaign_character_memories`), CARE shifts, and spoiler-safe `missed_appointment_notes` (secret venue masked as `"a private venue"` in Player Mode).
  - Zone 4 `<recent_transit>` reaches both Phase 3 Cognition and Phase 4 Prose for trailing `__fast_travel__` runs and excludes hops from Zone 3 / Zone 2 / bookmarks; `.zcc` campaign export/import remaps `post_turn.fast_travel` IDs; Undo (`delete_campaign_last_turn`) cleanly reverts fast-track turn.
- [x] **Frontend Tests (`frontend/src/components/__tests__/fastTrackExits.test.tsx`):**
  - `Exits` header Fast Move toggle rendering, persistence helpers, and spoiler-safety invariant (cue reflects visited/access/origin only, never destination occupancy).
  - Client bypass rules (draft text, guidance, forced dice, choices, whispers, active slash clear `fastTravelEdgeId`).
  - Consecutive `__fast_travel__` coalescing, expand toggle, `highlightedTurnId` auto-expand, `Load Earlier` anchor placement, chapter-boundary Undo lock, context pills, standalone `TurnCard` delegation, `BranchGraphOverlays` label, and `branchGraphLayout` / `storyBookmarks` / `relationalHistory` waypoint absorption.
- [x] **Run Full Verification Suite (inside `.worktrees/fast-track-exits/`):**
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
