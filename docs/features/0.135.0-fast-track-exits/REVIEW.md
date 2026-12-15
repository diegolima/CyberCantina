---
feature: fast-track-exits
target_version: 0.135.0
document_type: review
status: completed
last_updated: 2026-12-15
---

# Pre-Implementation Architectural Review
## Fast-Track Movement via Connected Exits

**Feature Spec:** [FRD.md](./FRD.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Code-Size Budget Ceilings Across Target Files (`scripts/check_code_budgets.py`)
Several target modules sit directly at or near their ratcheted CI limits in `scripts/code_budget_baseline.json`:
- `backend/app/engine/context/assembler.py`: **834 LOC** (baseline cap `834`, **0 headroom**); `assemble_four_zone_messages` (**425/425**) & `resolve_phase2_turn_context` (**244/244**).
- `backend/app/engine/context/zone4_ephemeral.py`: **788 LOC** (cap `800`, 12 LOC headroom); `build_zone4_ephemeral_tail_frame` (**532/532**, **0 headroom**).
- `backend/app/routers/campaign_routes/turn_exec/context_setup.py`: **730 LOC** (cap `800`).
- `frontend/src/components/ChatStage.tsx`: **795 LOC** (cap `800`, 5 LOC headroom).
- `frontend/src/hooks/useCampaignTurnActions.ts`: **826 LOC** (baseline cap `826`, **0 headroom**).
- `frontend/src/components/story/branchGraphLayout.ts`: **1,302 LOC** (baseline cap `1,302`, **0 headroom**).
- `frontend/src/styles/04e-arrival-and-pass-time.css` (**481/900**) & `05a-composer-and-wand.css` (**453/900**).

**Mitigation:**
- Extract fast-track logic into dedicated, small modules (`<= 450` LOC each; every Python function `<= 150` LOC):
  - `backend/app/engine/appointment_outcome_effects.py` (shared pure appointment-outcome calculation decoupled from `ClerkTurnContext`)
  - `backend/app/engine/fast_travel.py` (eligibility, simulation, and `<recent_transit>` cue builder)
  - `backend/app/routers/campaign_routes/turn_exec/fast_travel_exec.py` (pipeline gate + atomic persistence + SSE emission)
  - `frontend/src/utils/fastTravelHelpers.ts` (preferences, spoiler-safe cue gate, coalescing, waypoint predicate/labels)
  - `frontend/src/components/chat/FastTravelBannerCard.tsx` (single & coalesced fast-travel banner UI)
- **Zero-headroom preservation mechanics:**
  - **Zone 4 & Phase 3 `<recent_transit>`:** Inject `<recent_transit>` via `append_recent_fast_travel_cue(base_cue, branch_turns=branch_turns)` inside `context_setup.py` (730/800) right after `append_pending_join_arrival_cues`, and in `assembler.py`'s `_safe_recent_arrivals_cue` (replacing the 6-line `return append_pending_join_arrival_cues(...)` tail with a 1-call helper in `zone4_ephemeral.py` or `fast_travel.py`, keeping `assembler.py <= 834` and leaving `assemble_four_zone_messages`, `resolve_phase2_turn_context`, and `build_zone4_ephemeral_tail_frame` completely untouched!). Both Phase 3 Cognition and Phase 4 Prose already consume `recent_arrivals_cue`.
  - **`useCampaignTurnActions.ts` (826/826):** Move `buildTurnSubmitPayload` updates into `frontend/src/utils/turnSubmitPayload.ts` (46 LOC) and extract the initial `LiveStreamState` builder (`buildInitialLiveStreamState`) out of `useCampaignTurnActions.ts` into `turnSubmitPayload.ts`, freeing >20 LOC of headroom inside `useCampaignTurnActions.ts`.
  - **`ChatStage.tsx` (795/800):** Bundle fast-move state returned by `useTurnSubmission` into a single `fastMove` prop object (`FastMoveComposerProps`), mirroring `proseGuidance={proseGuidanceState.composerProseGuidanceProps}`, and pass `bundle` to `useTurnSubmission` so `ChatStage.tsx` adds at most 1–2 lines (staying `<= 800`).
  - **`branchGraphLayout.ts` (1,302/1,302):** Replace inline `turn.actor_id === "__arrival__"` checks with `isSyntheticWaypointTurn(turn)` imported from `fastTravelHelpers.ts` and move `resolveWaypointDescription` to `fastTravelHelpers.ts` so `branchGraphLayout.ts` shrinks below `1,302` LOC.

---

### 2. Turn Finalization & Decoupling Appointment Outcomes from `ClerkTurnContext`
- **Trap:** `TurnNodeRecord` has no `phase5_status` column; `assert_parent_turn_finalized` (`turn_exec/types.py:107`) treats a turn as finalized when `not (parent_turn.telemetry and parent_turn.telemetry.phase5_pending)` (with `post_turn` persisted non-null). Meanwhile, `clerk/appointment_outcomes.py:process_appointment_outcomes(ctx, ...)` is tightly coupled to `ClerkTurnContext` and lives in `app.engine.clerk`, which `app.engine.fast_travel` cannot import under `tach.toml`. Also, `CantinaRepository` has no `save_campaign_character_memories` method—the real method is `aupdate_campaign_character_memories` (`character_versions.py:270`)—and `appointment_history` rows are normally written inside `post_clerk.py` via `AppointmentHistoryMixin.upsert_appointment_history_rows_conn`.
- **Mitigation:**
  - Persist `__fast_travel__` turns with `telemetry=None` and non-null `PostTurnStateDelta(fast_travel=...)` so `assert_parent_turn_finalized` passes immediately.
  - Extract pure appointment-outcome calculation (`compute_appointment_outcome_effects(...)` returning history row dicts, per-character `MemoryShard` additions, and CARE-updated `CharacterStateSnapshot`s) into `backend/app/engine/appointment_outcome_effects.py` (registered in `tach.toml` with `depends_on = ["app.engine.affective_engine", "app.engine.movement", "app.schemas"]`). Have **both** `clerk/appointment_outcomes.py` and `fast_travel.py` call it so no-show memories, CARE shifts, and `appointment_history` rows never drift.
  - Add a dedicated single-transaction `save_fast_travel_turn(...)` method in `backend/app/db/repos/turns/save_turn.py` (`BEGIN IMMEDIATE` writing `turn_nodes`, `world_state_snapshots`, `persona_turn_states` with posture reset, `character_states`, `campaigns.active_leaf_turn_id`, and `appointment_history` rows atomically).
  - Persist any missed-appointment `MemoryShard` additions afterward via `await repo.aupdate_campaign_character_memories(campaign_id, cid, updated_shards)` so vector embeddings stay indexed.

---

### 3. Dormant Bundled Character Predicate & `met_character_ids` Hygiene
- **Trap:** `bundled_activation.py` partitions co-present characters into `awake_characters` and `dormant_bundled_characters`. `evaluate_bundled_character_activations` has `no_library_safety_net` (line 304): when a room has zero `library` characters present, `world_bundled` locals in that room wake up automatically on a normal turn so the scene isn't empty; conversely, when traveling with a `library` companion into a room holding unaddressed `world_bundled` locals, `library_present_count >= 1` keeps those locals dormant. Additionally, fast-tracking through a room with dormant locals must not mark them as met in `met_character_ids`.
- **Mitigation:** Call `evaluate_bundled_character_activations` + `is_bundled_character_promoted` inside `fast_travel.py` for both origin and post-tick destination checks (with `DecomposedUserMessage(raw_text="", public_text="")`). At origin, pass `parent_turn` so sticky `world_bundled` speakers block fast-track; at destination, pass `parent_turn=None` and treat any `arrived_at_player_location` or promoted character as awake. Preserve `parent_turn.world_snapshot.met_character_ids` unchanged on `__fast_travel__` turns.

---

### 4. TOCTOU Race & Clean Rollback on Post-Tick Fallback
- **Trap:** Mutating `TurnExecutionContext` fields or writing to SQLite *before* knowing whether an off-screen NPC/party arrives at `dest_id` during `elapsed_minutes` would leave corrupted state if fast-track falls back into Phase 1–5.
- **Mitigation:** `simulate_fast_travel_turn(...)` operates strictly on cloned Pydantic models (`model_copy`) and local dicts. `fast_travel_exec.py` only writes to SQLite (`save_fast_travel_turn` + `aupdate_campaign_character_memories`) *after* post-tick occupancy passes. On fallback, the simulation result is discarded and `_execute_turn_stream_events_unlocked` enters `run_phase1_and_discovery` with an untouched `ctx`.

---

### 5. Slim Bundle, Lazy Window, `.zcc` Remapping & Rewind Hydration
- **Trap:** If `fast_travel` metadata were omitted from `PostTurnStateDelta` or lost on `.zcc` import/slim reload, coalesced banners would render broken labels after reload or import.
- **Mitigation:**
  - Store `FastTravelSummary` inside `PostTurnStateDelta.fast_travel` (`turn_nodes.post_turn_json`). Verified `_TURN_HYDRATE_SELECT` (`slim_bundle.py`) and `_row_to_turn_node` (`props_and_hydration.py`) always parse `post_turn_json`, and `slim_turn_node` (`slim_projections.py`) preserves `post_turn` untouched.
  - Extend `_remap_post_turn_json` (`backend/app/services/zcc/campaign_remap_turns.py`) to remap `fast_travel` (`from_location_id`, `to_location_id`, `edge_id`, `companion_ids`) on `.zcc` campaign import.

---

### 6. Player-Mode Spoiler Safety (`Exits` Cues & `missed_appointment_notes`)
- **Trap:** Two distinct leak vectors exist: (1) frontend `nb.is_blocked` reflects base state rather than `resolveActorEdgeAccess()`, while inspecting destination characters would leak hidden NPC occupancy; (2) `FastTravelSummary.missed_appointment_notes` could expose secret venue names or off-screen NPC-only appointments in Player Mode.
- **Mitigation:**
  - Frontend `isExitFastTravelCueEligible()` in `fastTravelHelpers.ts` reuses `resolveActorEdgeAccess()` (`spatialAccessHelpers.ts`), checks `destination.is_visited !== false` and origin room occupancy/ongoing appointments only, and **never** inspects destination occupancy.
  - Backend `fast_travel.py` enforces `is_edge_revealed` even when `unlock_lore == True`, restricts `missed_appointment_notes` to player-relevant appointments, masks unreachable secret venue names as `"a private venue"` via `non_secret_reachable_ids` when `not unlock_lore`, and updates `_filter_turns_secret_movement_state` (`bundles.py`) for Player Mode masking on hydration.

---

### 7. SSE Lifecycle & Flicker-Free Fallback in `useCampaignTurnActions.ts`
- **Trap:** Setting `liveStream` optimistically on submit could briefly flash an empty `LiveStreamingTurnCard` before `turn_saved` clears it on fast-track, whereas omitting `liveStream` altogether would leave `onPhase1Complete` / `onProseDelta` updates (`prev ? { ...prev, ... } : null`) as no-ops when fast-track falls back to Phase 1–5.
- **Mitigation:** Add `isFastTravelPending?: boolean` to `LiveStreamState` (set via `buildInitialLiveStreamState` when `opts.fastTravelEdgeId` is present). In `ChatTurnFeed.tsx`, suppress rendering `LiveStreamingTurnCard` while `liveStream.isFastTravelPending && !liveStream.routingDecision && !liveStream.preTurn && !liveStream.proseText` — zero flash on fast-track completion, and instant card reveal as soon as fallback emits `routing_decision` or `phase1_complete`. Emit the standard `turn_saved` + `phase5_complete` (`state_delta` via `project_turn_delta_for_slim`) payloads so both SSE and sync `/turns` behave identically.

---

### 8. Feed Coalescing Edge Cases (`Load Earlier`, `highlightedTurnId`, Undo, Standalone `TurnCard`)
- **Trap:** Grouping consecutive `__fast_travel__` turns in `ChatTurnFeed.tsx` can break `Load Earlier` anchor placement, jump-to-turn scroll (`highlightedTurnId` inside a collapsed group), chapter boundary Undo locks, or unit tests rendering `TurnCard` directly.
- **Mitigation:**
  - Emit `renderLoadEarlierBar()` before the first unchaptered feed item whether it is a `TurnCard` or a `FastTravelBannerCard` group.
  - Auto-expand `FastTravelBannerCard` when `highlightedTurnId` matches any hop in the group, emitting `data-turn-id={hop.id}` per hop.
  - Gate Undo (`Delete`) on the trailing hop with `isLastTurn && hasDeleteLastHandler && !hasDescendants && !isChapterBoundaryLocked`.
  - Handle `isFastTravelTurn(turn)` directly inside `TurnCard.tsx` (delegating to `FastTravelBannerCard`) for standalone callers/tests.

---

### 9. Layering (`tach.toml` / `.dependency-cruiser.cjs`), CSS `@layer` & Full Sentinel Audit
- **Backend `tach.toml`:** Register `app.engine.appointment_outcome_effects` (`depends_on = ["app.engine.affective_engine", "app.engine.movement", "app.schemas"]`) and `app.engine.fast_travel` (`depends_on = ["app.engine.affective_engine", "app.engine.appointment_outcome_effects", "app.engine.bundled_activation", "app.engine.movement", "app.engine.parties", "app.engine.spatial_access", "app.engine.world_clock", "app.schemas"]`), plus add `app.engine.appointment_outcome_effects` to `app.engine.clerk` and `app.engine.fast_travel` to `app.routers` (keeping `app.engine.context` free of `fast_travel` imports if `<recent_transit>` formatting lives in `zone4_ephemeral.py` or `app.schemas.turn`).
- **CSS `@layer`:** Place `.fast-travel-*` in `04e-arrival-and-pass-time.css` (`481/900`) and `.exits-fast-move-*` in `05a-composer-and-wand.css` (`453/900`), zero `!important`, verified by `css:audit`.
- **Complete Sentinel Audit:** Audit every `"__arrival__"` and `("__narrator__", "__arrival__", "__solo__")` occurrence across backend (`props_and_hydration.py` lines 282, 369, 426, 469, 534; `slim_bundle.py` lines 88, 730; `phase5_dispatch.py` line 335; `save_turn.py`; `subtree_delete.py`; etc.) and frontend (`BranchGraphOverlays.tsx:415`, `TurnCard.tsx`, `branchGraphLayout.ts`, `storyBookmarks.ts`, `ChapterCreateModal.tsx`, `turnDelta.ts`, `midCampaignCharacter.ts`, `relationalHistory.ts`).
