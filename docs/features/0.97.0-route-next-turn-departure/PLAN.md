---
feature: route-next-turn-departure
target_version: 0.97.0
document_type: plan
status: completed
last_updated: 2026-12-08
---

# Implementation Plan — Opt-In Next-Turn Route Departure

**Status:** Completed (`0.97.0`)

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/route-next-turn-departure` (`feat/route-next-turn-departure`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Update `FRD.md`, `REVIEW.md`, and `PLAN.md` after pre-implementation adversarial audit
- [x] Obtain explicit user approval before editing production code

---

## Stage 1: Schemas, Normalization, Repo Threading & Movement Engine Step
- [x] Update `backend/app/schemas/party.py`:
  - Add `"route_departure"` to `MovementEventKind`
  - Add `depart_next_turn: bool = False` to `MovementPlan`
  - In `MovementPlan._normalize_targets_and_state`, coerce `depart_next_turn = False` whenever `not route_stops`, `in_transit`, `status != "paused_on_scene"`, or `dwell_remaining_minutes > 1e-9`
  - Clear `"depart_next_turn": False` inside `pause_plan_in_party`
- [x] Update `backend/app/schemas/gm.py` & `backend/app/routers/campaign_routes/schemas_and_gate.py`:
  - Add `depart_next_turn: bool = False` to `GmMovementPlanProposalDraft` and wire `"depart_next_turn"` cleanly in `normalized_for_confirmation()`
  - Add `depart_next_turn: bool | None = None` to `MovementPlanUpdateRequest` and `to_repo_kwargs()`
- [x] Update `backend/app/engine/movement/plan_builder.py` & `backend/app/engine/parties/overrides.py`:
  - Accept `depart_next_turn: bool = False` in `build_movement_plan`, setting `True` **only** on the single active `paused_on_scene` return point in `_build_routed_plan_fields` / `_make_static_routed_plan` (`len(waypoints) >= 2 and waypoints[0] == current_location_id and dwell_remaining_minutes <= 1e-9`)
  - Ensure `reroute_movement_plan_after_relocation` and `_sync_relocated_non_transit_plan` always clear `depart_next_turn = False`
- [x] Extract `backend/app/db/repos/campaign_spatial/plan_merge.py` & update `backend/app/db/repos/campaign_spatial/parties_and_plans.py` (keeping `parties_and_plans.py <= 700 LOC`):
  - Extract `_merge_movement_plan_inputs` and `_validate_appointments_and_preserve_secrets` into `plan_merge.py` (preserving exact signatures/behavior)
  - Thread `depart_next_turn: bool | None = None` through `_merge_movement_plan_inputs`, `_validate_and_build_movement_plan`, `_validate_and_build_movement_plan_from_spec`, `_resolve_npc_party_creation_plan` (`PartyCreateRequest.movement_plan`), `update_party_movement_plan`, and `update_character_movement_plan`
- [x] Update `backend/app/engine/movement/orchestration.py`, `backend/app/engine/movement/masking.py`, and `backend/app/engine/movement/__init__.py`:
  - Add `execute_route_departure_step(...) -> tuple[str, MovementPlan | None, list[MovementEvent]]` emitting `MovementEvent(kind="route_departure", ...)` and stepping via `max(turn_elapsed_minutes, MIN_EFFECTIVE_LEG_MINUTES)` (`0.01m`), guarding `stepped_plan is not None`
  - Unpause unarmed Mode 1 `paused_on_scene` Routes on player-exit inside `_advance_party_units` & `_advance_solo_units` (preserving `dwell_remaining_minutes > 1e-9` -> `"dwelling"` and clearing `depart_next_turn = False`)
  - Mask `"route_departure"` events in `masking.py` (`"<Unit> departed."` when endpoints/next_waypoint are hidden)
- [x] Verify Stage 1 (from worktree root): `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check && .venv/bin/pytest tests/test_offscreen_movement.py tests/test_offscreen_schedule_refinement.py && cd .. && backend/.venv/bin/python scripts/check_code_budgets.py --check`

---

## Stage 2: Party Route-Departure Module, Phase 3 Cognition, Phase 4 Zone 4 & Phase 5 Reconciliation
*(Enforce `backend/tach.toml`: `app.engine.parties` imports strictly from `app.engine.movement` and `app.schemas`. Keep `zone4_ephemeral.py` at `<= 908 LOC`, `cognition/runner.py <= 1157 LOC` / `run_character_cognition_agent <= 605 LOC`, `lifecycle.py <= 800 LOC`, `reconciliation.py <= 800 LOC`.)*
- [x] Create `backend/app/engine/parties/route_departure.py` (`<= 450 LOC`, functions `<= 150 LOC`):
  - `is_unit_eligible_for_armed_route_departure(...)` (checks active `route_stops`, `depart_next_turn`, `paused_on_scene`, `dwell_remaining_minutes <= 1e-9`, passable path `len >= 2`, and `non_secret_reachable_location_ids` redaction check)
  - `disarm_route_departure(...)` and `is_route_departure_suppressed(...)` (stance `restrained`/`incapacitated`, `choice_targets`, `/party invite` targets; stance-only on Narrator turns)
  - Co-located NPC-party and solo armed route-departure execution helpers (`None`-safe `stepped_plan` handling for Route → Appointment handoffs, leader suppression disarming, and follower-only suppression splits)
- [x] Update `backend/app/engine/cognition/runner.py` & `backend/app/engine/parties/cognition_prompts.py`:
  - Pass `all_character_states=all_character_states` into `render_cognition_party_context(...)` inside `run_character_cognition_agent` (compacting multiline expressions as needed for net `<= 0` LOC delta in `runner.py`)
  - Add optional `all_character_states: Mapping[str, CharacterStateSnapshot] | None = None` to `render_cognition_party_context` and inject `<route_departure_directive>` on `pre_turn.spatial_intent == "stay"` for eligible, unsuppressed armed solo/NPC-party units (checking NPC-party leader `physical_stance`, `choice_resolution`, and `/party invite` suppression; redacted when secret; without unlocking `stay_behind` or `excuse_self`)
- [x] Update `backend/app/engine/parties/zone4_prompts.py`:
  - Collect eligible, unsuppressed armed route departures on `pre_turn.spatial_intent == "stay"` for **both** character turns and `is_narrator=True` turns, explicitly checking `st is not None and st.current_location_id == active_location_id and not (st.movement_plan and st.movement_plan.in_transit)` on `present_characters` (guarding against `zone4_ephemeral.py:753`'s `[character]` off-screen fallback)
  - Render `<route_departure>` with mandatory exit directive and secret-destination redaction, and exclude departing IDs from `<character_schedule_context>` when `not pre_turn.touches_schedule`
- [x] Update `backend/app/engine/parties/reconciliation.py` and `backend/app/engine/parties/__init__.py`:
  - Type `excused_solo_updates: dict[str, MovementPlan | None]` in `_Phase5ResolutionState` and propagate `None` cleanly in `_reroute_phase5_movement_plans`
  - Enforce `follow_player` / `_should_prose_follow_player` precedence before armed route departure on `state.player_moved == True` (for leaders, NPC-party followers, solos, and Narrator turns), disarming `depart_next_turn = False` for units following the player
  - Execute armed route departures on stay turns, player-moved stay-behind turns, and Narrator turns (`_resolve_narrator_phase5`), disarming suppressed units
  - Populate `excused_departed_party_ids_out`, `excused_departed_char_ids_out`, and `excused_in_transit_char_ids_out` on **both** `_resolve_narrator_phase5` and standard Phase 5 returns so Stage 4B never double-ticks departed units
- [x] Verify Stage 2 (from worktree root): `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check && .venv/bin/pytest tests/test_narrative_routines.py tests/test_character_schedule_insight.py && cd .. && backend/.venv/bin/python scripts/check_code_budgets.py --check`

---

## Stage 3: GM Talk Tool, Proposals & Route Masking
- [x] Update `backend/app/engine/gm_tools/definitions.py`:
  - Add `depart_next_turn: bool` (default `False`) to `propose_movement_plan` schema with concise usage description
- [x] Update `backend/app/engine/gm_tools/movement_proposals.py` & `backend/app/engine/gm_tools/movement_queries.py`:
  - Update `_resolve_movement_unit` to also return `unit_location_id` and `is_in_party`, un-underscore `edges` and `active_loc_id` in `_tool_propose_movement_plan`, validate/coerce `depart_next_turn` (`action == "set"`, eligible on-scene `route_stops`, not paused in party, no Stop-0 linger at current room, passable shortest path via `compute_shortest_path`), and pass `depart_next_turn` into `_build_validated_set_draft`
  - Update `mask_gm_movement_proposals_for_player` (`movement_queries.py`) to clear `"depart_next_turn": False` on `action in ("clear", "clear_route")`
- [x] Inspect/verify `backend/app/routers/campaign_routes/gm_routes.py`:
  - Verify `confirm_campaign_gm_movement_proposal` passes `depart_next_turn` via `**repo_kwargs` and masks secret proposals cleanly when `unlock_lore = False`
- [x] Verify Stage 3 (from worktree root): `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check && .venv/bin/pytest tests/test_narrative_routines.py`

---

## Stage 4: Frontend Types, Helpers, Schedule Editor, Status Strip, GM Card, TurnCard Pills & Clerk Modal
*(Keep `movementHelpers.ts <= 1030 LOC`, `ScheduleEditor.tsx <= 800 LOC`, `GmMovementProposalCard.tsx <= 800 LOC`, and zero static `node:*` imports in `frontend/src/**`.)*
- [x] Update `frontend/src/types/party.ts` & `frontend/src/types/gm.ts`:
  - Add `"route_departure"` to `MovementEventKind` and `depart_next_turn?: boolean` to `MovementPlan`, `MovementPlanUpdatePayload`, `GmMovementPlanProposalDraft`
- [x] Update `frontend/src/utils/scheduleHelpers.ts`:
  - Add pure `isRouteDepartureEligible(...)` (checking `!draftMode`, `!isPausedInParty`, co-location, non-empty `routeStops`, no Stop-0 linger at current room, non-arrived next stop, and passable graph path via `computeShortestPathForPlan(...) !== null`) and `getRouteDepartureEventsFromTurn(...)`
- [x] Update `frontend/src/utils/movementHelpers.ts` (0 net LOC delta at line 826):
  - Update `formatTransitStatusLabel` `case "paused_on_scene"` to `return plan.depart_next_turn ? "Departing next turn" : "Paused (on scene)";` so `ScheduleStatusStrip`, `PartyPlanSummary`, `codexHelpers`, and `LocationInspectorFooterSections` all show `"Departing next turn"` consistently
- [x] Update `frontend/src/components/party/ScheduleEditor.tsx` & `frontend/src/components/world/codexCharacter/CampaignCharacterScheduleTab.tsx`:
  - Add `isPausedInParty?: boolean` to `ScheduleEditorProps`, and pass `isPausedInParty={Boolean(party)}` from `CampaignCharacterScheduleTab.tsx`
  - Hydrate `departNextTurn` in `hydrateState`, `useEffect`, and `handleDiscard` from `existingPlan?.depart_next_turn`, render `"Depart next turn"` toggle in the Route section only when `!draftMode && isEligible` (auto-resetting to `false` if route edits make it ineligible), and include in `isDirty` & `buildValidatedPayload`
- [x] Update `frontend/src/components/chat/GmMovementProposalCard.tsx`:
  - Hydrate `departNextTurn`, check in-party membership via `parties` and graph reachability via `computeShortestPathForPlan`, render editable `"Depart next turn"` checkbox when `action === "set"` and eligible on-scene `route_stops` exist, and include in `onConfirm` draft
- [x] Update `frontend/src/components/chat/turnCard/turnCardHelpers.ts` & `frontend/src/components/inspector/agentChanges/ClerkChangesModalView.tsx`:
  - Include `"route_departure"` in `formatMaskedExcusedDepartures` with Player-Mode secret redaction (`"{ev.unit_name} departed."`)
  - Update `ClerkChangesModalView.tsx:612-620` `destHidden` fallback chain for `ev.kind === "route_departure"` (`"{ev.unit_name} departed."`) and render `"route_departure"` pills cleanly
- [x] Verify Stage 4: `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build`

---

## Stage 5: In-App Codex Sync, Comprehensive Tests & Full Verification
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-parties` topic) to document opt-in `"Depart next turn"` Route departures, safety guards, and Player-Mode redaction, then run `npm --prefix frontend run mechanics:export`
- [x] Add backend unit & integration tests (new `backend/tests/test_route_next_turn_departure.py`):
  - Default `paused_on_scene` preservation when `depart_next_turn=False`
  - Eligibility rejection/coercion (off-screen, Stop-0 linger at current room, blocked/arrived, `paused_in_player_party` / `paused_in_npc_party`, and `create_npc_party` with explicit `depart_next_turn` vs `inherit_leader_movement_plan`)
  - Real travel-time edge stepping (`in_transit=True` on long edges vs multi-leg completion), Route → Appointment completion handoff returning `None`, `MovementEvent(kind="route_departure")`, and one-shot `depart_next_turn=False` clearing
  - Phase 3 `<route_departure_directive>` (including NPC-party leader `restrained` suppressing follower's directive), Phase 4 `<route_departure>` (character & Narrator turns, plus Narrator turn with zero present characters verifying `zone4_ephemeral.py` `[character]` off-screen fallback does NOT emit `<route_departure>`), and Player-Mode secret redaction
  - Full suppression & disarming (`restrained`/`incapacitated`, `/party invite`, `/choice`), NPC-party follower-split vs leader suppression
  - Player-exit turns: Mode 1 unarmed unpause (preserving `dwell_remaining_minutes` vs moving), armed stay-behind vs follow-player disarm, and `player_moved == True` with NPC-party follower choosing `follow_player` while leader departs on Route
  - Narrator turn no double-tick in Stage 4B
  - GM Talk `propose_movement_plan`, `mask_gm_movement_proposals_for_player` clear handling, & confirm roundtrip
- [x] Add frontend Vitest tests (in `frontend/src/components/__tests__/routeNextTurnDepartureUi.test.tsx`):
  - `isRouteDepartureEligible` edge cases (including `false` for blocked/unreachable graph target and `isPausedInParty=true`), `ScheduleEditor` hidden in `draftMode` / auto-reset on Stop-0 linger, and `CampaignCharacterScheduleTab` in-party character with `existingPlan = null` hiding checkbox
  - `formatTransitStatusLabel` & `ScheduleStatusStrip` `"Departing next turn"` badge
  - `GmMovementProposalCard` `"Depart next turn"` checkbox hydration, in-party hiding, & confirm payload
  - `formatMaskedExcusedDepartures` (`TurnCard`) and `ClerkChangesModalView` `destHidden` rendering & secret redaction for `route_departure`
- [x] Run full verification inside `.worktrees/route-next-turn-departure`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest -n auto backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] Planned sibling `../cybercantina-wiki` updates (applied at merge time):
  - `Playing-Directing-and-Mechanics.md` (document `"Depart next turn"` option on Routes, safety guards, and turn departure pills)
  - `Live-Inspector-Map-and-Timeline.md` (document `"Depart next turn"` toggle in Party Modal / Character Schedule tab, `"Departing next turn"` status badge, and GM Talk `propose_movement_plan`)
  - `Architecture-Turn-Pipeline.md` (document `<route_departure_directive>`, `<route_departure>` across character & Narrator turns, `route_departure` Phase 5 step, and Mode 1 player-exit unpause)
  - `Architecture-Context-Memory-and-State.md` (document `MovementPlan.depart_next_turn` one-shot normalization invariants)
