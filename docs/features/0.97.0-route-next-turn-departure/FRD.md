---
feature: route-next-turn-departure
target_version: 0.97.0
document_type: frd
status: completed
last_updated: 2026-12-08
---

# Feature Requirements Document (FRD)
## Opt-In Next-Turn Route Departure (`depart_next_turn`)

**Status:** Completed (`0.97.0`)  
**Builds On:** [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md) (`v0.64.0`–`v0.68.0`), [Off-Screen Schedule Refinement](../0.86.0-offscreen-schedule-refinement/FRD.md) (`v0.86.0`), & [Character Schedule Insight](../0.93.0-character-schedule-insight/FRD.md) (`v0.93.0`)

---

## 1. Problem Statement

Today, Mode 1 Routes (`route_stops`) assigned to co-located (on-scene) solo NPCs or NPC parties remain indefinitely in `status = "paused_on_scene"`:
- `build_movement_plan` (`backend/app/engine/movement/plan_builder.py:262`) initializes any co-located unit's Route with `status = "paused_on_scene"`.
- `stage3_inventory_parties.py:161-173` and `advance_movement_plan` (`backend/app/engine/movement/advancement.py:630-641`) skip units co-located at `start_player_location_id` during Phase 5 off-screen ticks.
- Unlike Mode 2 Routines and Appointments, `is_unit_eligible_for_excused_departure` (`backend/app/engine/parties/lifecycle.py:115`) explicitly disables `travel_intent = "excuse_self"` whenever `plan.route_stops` is non-empty, and passive `<schedule_awareness>` (`backend/app/engine/parties/schedule_insight.py:486-489`) instructs characters not to leave the scene.
- In addition, when the player leaves the room (`new_player_location_id != start_player_location_id`), `advance_all_offscreen_movements` (`backend/app/engine/movement/orchestration.py:248-262, 352-366`) only unpauses Mode 2 `paused_on_scene` plans—introducing an extra 1-turn delay before Mode 1 Routes resume.

Simply forcing every newly assigned Route to move deterministically on the next turn would cause prose–state desynchronization, travel-time teleportation, broken Turn 0 campaign setup, broken Stop-0 `linger_minutes > 0` stops, and hijacked scenes when the player/GM only intended to stage a future Route. Instead, users and Neuromancer need an **explicit, one-shot opt-in `depart_next_turn` directive** synchronized across Phase 3 Cognition, Phase 4 Prose (including Narrator turns), and Phase 5 physical movement, paired with fixing the Mode 1 player-exit 1-turn lag.

---

## 2. Goals & Non-Goals

### Goals
1. **Explicit Opt-In One-Shot Flag (`depart_next_turn`):** Add `depart_next_turn: bool = False` on `MovementPlan`. Keep `paused_on_scene` as the default whenever `depart_next_turn` is unchecked/omitted so Turn 0 setup, Stop-0 linger, and advance planning stay intact.
2. **Strict Eligibility:** Allow `depart_next_turn = True` only when the unit is **on-scene** (`current_location_id == player_location_id`), **not paused in a party** (`paused_in_player_party` / `paused_in_npc_party`), has non-empty `route_stops`, is **not** dwelling/lingering at Stop 0 in the current room (`dwell_remaining_minutes <= 1e-9`), and has an unblocked passable next destination (`status == "paused_on_scene"`, `len(waypoints) >= 2`).
3. **Real Travel-Time Edge Stepping:** Execute armed departures in Phase 5 via `max(float(turn_elapsed_minutes or 0.0), MIN_EFFECTIVE_LEG_MINUTES)` (`0.01m`), entering `in_transit = True` on edges longer than the turn (removing the unit from subsequent scenes without teleporting across long edges), or completing legs when `turn_elapsed >= leg_duration`.
4. **Full Narrative Synchronization:** Synchronize armed departures across Phase 3 Cognition (`<route_departure_directive>`), Phase 4 Prose (`<route_departure>`), and Narrator turns (`is_narrator_turn = True`), with strict secret-destination redaction (`non_secret_reachable_location_ids`).
5. **Safety Guards & Automatic Disarming:** Enforce full turn guards (`restrained` / `incapacitated` stance, `/party invite`, `/choice`, `blocked`, `paused_in_*_party`). Whenever suppressed on Turn N, clear/disarm `depart_next_turn = False` so the unit never unexpectedly walks out turns later.
6. **NPC-Party Cohesion & Partial-Suppression Splitting:** When an NPC party has `depart_next_turn = True`, the whole party departs together by default (no autonomous follower `stay_behind` opt-out). Any hard-suppressed follower splits off and stays behind cleanly; if the party leader is suppressed, suppress and disarm the entire party.
7. **Player-Exit Alignment:** When the player leaves the room (`new_player_location_id != start_player_location_id`):
   - Unpause unarmed Mode 1 `paused_on_scene` Routes on that same turn (matching Mode 2 routines in `orchestration.py:248-262, 352-366`).
   - For armed Routes, execute the departure step immediately if the unit stayed behind, or disarm `depart_next_turn = False` if the unit followed/escorted the player.
8. **UI & GM Talk Parity:** Expose `"Depart next turn"` in `ScheduleEditor` (Party Modal + Character Inspector Schedule tab; hidden in `NewCampaignModal` `draftMode`) and GM Talk `propose_movement_plan` / `GmMovementProposalCard` (Neuromancer can pre-check it when asked to send an on-scene unit off; editable before confirmation), available in both Player Mode and GM Mode.
9. **Observability:** Show a `"Departing next turn"` badge in `ScheduleStatusStrip` / status summaries while armed, and emit a distinct `MovementEvent(kind="route_departure")` surfaced as a `TurnCard` departure pill and in the Clerk Changes modal (`"<Unit> departed toward <Location>"`, redacted to `"<Unit> departed."` in Player Mode when heading into an unrevealed secret hop).

### Non-Goals
- Automatically forcing departure without opt-in whenever a Route is assigned or updated.
- Unlocking autonomous Phase 3 `travel_intent = "excuse_self"` for Mode 1 Routes.
- Skipping Stop-0 `linger_minutes > 0` at the current room or teleporting across multi-minute edges in a 0m/short turn.
- Exposing `depart_next_turn` in `NewCampaignModal` (`draftMode`) or Turn 0 creation specs.

---

## 3. Functional Requirements

### FR-1: Schemas, Normalization & Persistence Invariants
- **Backend Schemas (`backend/app/schemas/party.py`, `backend/app/schemas/gm.py`, `backend/app/routers/campaign_routes/schemas_and_gate.py`):**
  - Add `"route_departure"` to `MovementEventKind` (`party.py`).
  - Add `depart_next_turn: bool = False` to `MovementPlan` (`party.py`), `MovementPlanUpdateRequest` (`depart_next_turn: bool | None = None` in `schemas_and_gate.py` and `to_repo_kwargs()`), and `GmMovementPlanProposalDraft` (`gm.py`).
  - In `MovementPlan._normalize_targets_and_state` (`party.py`), unconditionally coerce `self.depart_next_turn = False` whenever `not self.route_stops`, `self.in_transit`, `self.status != "paused_on_scene"`, or `self.dwell_remaining_minutes > 1e-9`.
  - In `pause_plan_in_party` (`party.py`), always clear `"depart_next_turn": False`.
  - In `GmMovementPlanProposalDraft.normalized_for_confirmation` (`gm.py`): clear `"depart_next_turn": False` on `"clear"` / `"clear_route"` or when `route_stops` is empty; forward `"depart_next_turn": False if clear_route_flag else (norm.depart_next_turn if norm.route_stops else None)` in `repo_kwargs` (clearing on `clear_route`, preserving existing on `clear_routine`/`clear_appointments` unless `set`).
- **Plan Construction, Merging & Relocation (`plan_builder.py`, `parties_and_plans.py`, `plan_merge.py`, `overrides.py`):**
  - In `build_movement_plan` (`plan_builder.py`), accept `depart_next_turn: bool = False` and set `depart_next_turn = True` **only** on the single active `paused_on_scene` return point in `_build_routed_plan_fields` / `_make_static_routed_plan` (`len(waypoints) >= 2 and waypoints[0] == current_location_id and dwell_remaining_minutes <= 1e-9`), coercing cleanly to `False` on all other branches (off-screen, lingering, blocked, arrived) so saves never raise `422`.
  - In `reroute_movement_plan_after_relocation` (`plan_builder.py`) and `_sync_relocated_non_transit_plan` (`overrides.py`), ensure `depart_next_turn` is always `False` on relocated/resumed plans so stale departure flags never survive manual relocation.
  - Extract pure plan-merge & appointment-secret helpers (`_merge_movement_plan_inputs`, `_validate_appointments_and_preserve_secrets`) into `backend/app/db/repos/campaign_spatial/plan_merge.py` so `parties_and_plans.py` stays well under the `800 LOC` ceiling.
  - In `CampaignSpatialMixin` (`backend/app/db/repos/campaign_spatial/parties_and_plans.py`), thread `depart_next_turn: bool | None = None` through `_merge_movement_plan_inputs`, `_validate_and_build_movement_plan`, `_validate_and_build_movement_plan_from_spec`, `_resolve_npc_party_creation_plan` (supporting `PartyCreateRequest.movement_plan`, while `inherit_leader_movement_plan=True` continues to clear `depart_next_turn = False` via `reroute_movement_plan_after_relocation`), `update_party_movement_plan`, and `update_character_movement_plan`:
    - When `clear_route=True`: force `eff_depart_next_turn = False`.
    - When `depart_next_turn is not None`: use `bool(depart_next_turn)`.
    - When `depart_next_turn is None`: preserve `bool(existing_plan.depart_next_turn)` if `existing_plan` is present and neither `route_stops` nor `target_location_ids` is being replaced; otherwise default `False` when replacing stops without specifying `depart_next_turn`.
- **Frontend Types (`frontend/src/types/party.ts`, `frontend/src/types/gm.ts`):**
  - Add `"route_departure"` to `MovementEventKind`.
  - Add `depart_next_turn?: boolean` to `MovementPlan`, `MovementPlanUpdatePayload`, and `GmMovementPlanProposalDraft`.

### FR-2: Movement Engine Execution Step, Mode 1 Unpause Fix & Masking
- **Route Departure Step (`backend/app/engine/movement/orchestration.py`):**
  - Add `execute_route_departure_step(...) -> tuple[str, MovementPlan | None, list[MovementEvent]]`:
    - Guards: require `plan.route_stops`, `plan.depart_next_turn`, `not is_plan_paused_in_party(plan)`, `not plan.in_transit`, `plan.dwell_remaining_minutes <= 1e-9`, and `plan.status not in ("arrived", "blocked")`.
    - Resolve `goal = targets[target_index]` (clamped) and `initial_first_hop` via `compute_shortest_path(...)` (using `known_secret_links`, `bypass_blocked_links`, `unit_speed_modifier`). If no passable path exists, return disarmed blocked state (`depart_next_turn=False`).
    - Compute `eff_elapsed = max(float(turn_elapsed_minutes or 0.0), MIN_EFFECTIVE_LEG_MINUTES)` (`0.01m`).
    - Copy plan with `status="moving"`, `depart_next_turn=False`, `status_reason=None`, and call `advance_movement_plan(..., elapsed_minutes=eff_elapsed, start_player_location_id=None, new_player_location_id=player_location_id, prev_world_timestamp=prev_world_timestamp, new_world_timestamp=new_world_timestamp)`.
    - Note that `execute_route_departure_step` returns `tuple[str, MovementPlan | None, list[MovementEvent]]` (for example when a completed Route hands off to Appointments and clears the plan to `None`); all callers MUST guard `stepped_plan is not None and stepped_plan.in_transit`.
    - If neither `stepped_loc != current_location_id` nor `(stepped_plan is not None and stepped_plan.in_transit)`, return `(stepped_loc, stepped_plan, sub_events)`.
    - Otherwise emit `MovementEvent(..., kind="route_departure", from_location_id=current_location_id, to_location_id=first_hop or stepped_loc, next_waypoint_id=next_wp, progress_ratio=ratio, note=f"{unit_name} departed toward {hop_label}.")` followed by filtered `sub_events` (excluding redundant `"in_transit"` and `"moved"` sub-events while preserving `"arrived_destination"`, `"blocked"`, `"appointment_*"`, etc.).
- **Mode 1 Player-Exit Unpause Fix (`backend/app/engine/movement/orchestration.py`):**
  - In `_advance_party_units` (`skip_now` branch, lines ~248-262) and `_advance_solo_units` (`skip_now` branch, lines ~352-366): when `eff_plan.status == "paused_on_scene"` and `new_player_location_id is not None` and `unit_location_id != new_player_location_id`:
    - If `eff_plan.mode == "routine"` (no `route_stops`), keep existing `reroute_movement_plan_after_relocation(...)` behavior.
    - If `eff_plan.route_stops` (Mode 1 Route): unpause immediately on that turn so there is no 1-turn lag after the player exits! Preserve `dwell_remaining_minutes` if `eff_plan.dwell_remaining_minutes > 1e-9` (`status="dwelling"`, `depart_next_turn=False`), otherwise unpause to `status="moving"` with `depart_next_turn=False` (rerouting cleanly via `reroute_movement_plan_after_relocation` if `len(waypoints) < 2` or `unit_location_id == cur_goal`).
- **Player-Mode Event Masking (`backend/app/engine/movement/masking.py`):**
  - When masking `ev.kind == "route_departure"` for unrevealed endpoints or `next_waypoint_id`, redact `to_location_id` / `next_waypoint_id` identically to `excused_departure` and set `note = f"{ev.unit_name} departed."`.

### FR-3: Dedicated Party Route-Departure Module
Create **`backend/app/engine/parties/route_departure.py`** (`<= 800 LOC`, every function `<= 150 LOC`, importing strictly from `app.engine.movement` and `app.schemas` plus `app.engine.parties.lifecycle` per `tach.toml`):
- `is_unit_eligible_for_armed_route_departure(plan, *, current_location_id, world_edges=(), valid_location_ids=None, non_secret_reachable_location_ids=None) -> tuple[bool, str | None, str | None, bool]`:
  - Returns `(eligible, target_location_id, stop_label, is_secret_target)`.
  - Eligible iff `plan is not None`, `bool(plan.route_stops)`, `bool(plan.depart_next_turn)`, `not plan.in_transit`, `not is_plan_paused_in_party(plan)`, `plan.status == "paused_on_scene"`, `plan.dwell_remaining_minutes <= 1e-9`, `targets[target_index]` is valid, `targets[target_index] != current_location_id`, and `compute_shortest_path(...)` finds a path with `len >= 2`.
  - Determines `is_secret_target` when `target_location_id == SECRET_ROUTINE_LOCATION_SENTINEL` or (`non_secret_reachable_location_ids is not None` and either `target_location_id` or the next hop `path[1]` is outside `non_secret_reachable_location_ids`).
- `disarm_route_departure(plan: MovementPlan | None) -> MovementPlan | None`: returns `plan.model_copy(update={"depart_next_turn": False})` when `plan is not None and plan.depart_next_turn` else `plan`.
- `is_route_departure_suppressed(...)`: checks `physical_stance in ("restrained", "incapacitated")`, `choice_resolution is not None` (`cid in choice_targets`), and `/party invite` targeting the character (`not pa.target_character_ids or cid in pa.target_character_ids`); on Narrator turns (`is_narrator=True`), checks `physical_stance in ("restrained", "incapacitated")`.
- Phase 5 execution helpers for co-located NPC parties (supporting partial-suppression member splits and leader suppression disarming) and solo NPCs.

### FR-4: Phase 3 Cognition & Phase 4 Zone 4 Synchronization
- **Phase 3 Cognition (`backend/app/engine/parties/cognition_prompts.py`, `backend/app/engine/cognition/runner.py`):**
  - Add optional `all_character_states: Mapping[str, CharacterStateSnapshot] | None = None` to `render_cognition_party_context(...)` and pass `all_character_states=all_character_states` from `run_character_cognition_agent` (`cognition/runner.py`, keeping net `<= 0` LOC delta in `runner.py`).
  - Inside `render_cognition_party_context(...)`: when `pre_turn.spatial_intent == "stay"`:
    - Check whether the character's co-located NPC party (if in one) or solo `character_state` (if solo) has an eligible armed route departure and is **not** suppressed—verifying both this character's suppression AND, for NPC-party followers, their leader's `physical_stance` (`restrained`/`incapacitated`), `choice_resolution`, and `/party invite` targeting.
    - When eligible and unsuppressed, append `<route_departure_directive>`:
      - States clearly that the character (or their group `'...'`) is scheduled to set out along their active Route toward `<destination>` (or `"an undisclosed destination"` when `is_secret_target`) at the end of this turn.
      - Instructs them to align `<plan>` with wrapping up the scene and physically departing now (and notes for NPC-party members that the group is departing together).
    - Do **not** unlock `travel_intent = "stay_behind"` or `"excuse_self"` for armed route departures (`resolve_character_travel_intent_enum` stays unchanged).
- **Phase 4 Prose (`backend/app/engine/parties/zone4_prompts.py`):**
  - Inside `render_zone4_party_and_movement_blocks(...)`: when `pre_turn.spatial_intent == "stay"` (for **both** character turns AND `is_narrator=True` turns!):
    - Collect eligible, unsuppressed armed route departures across co-located NPC parties (listing departing members and any suppressed `Remaining behind` members) and co-located solo NPCs (checking `character_states[cid].physical_stance` on Narrator turns too).
    - For solo NPCs, explicitly guard `st is not None and st.current_location_id == active_location_id and not (st.movement_plan and st.movement_plan.in_transit)` on `present_characters`, protecting against `zone4_ephemeral.py:753`'s `[character]` off-screen fallback when zero characters are present on a Narrator turn.
    - Render `<route_departure>` listing each departing character/group toward `<destination>` (redacted to `"an undisclosed destination"` when `is_secret_target`), with:
      `CRITICAL: Depict each departing character/group wrapping up and physically exiting <room> toward <destination> by the end of the turn.`
    - Exclude departing party/solo IDs from `<character_schedule_context>` when `not pre_turn.touches_schedule` (matching `departing_party_ids` / `departing_solo_ids` exclusion for `<excused_departure>`).
    - Keep `backend/app/engine/context/zone4_ephemeral.py` at **zero net LOC delta** (all required inputs are already passed into `render_zone4_party_and_movement_blocks`).

### FR-5: Phase 5 Spatial & Movement Reconciliation
Update `backend/app/engine/parties/reconciliation.py`:
- **Normal Stay Turns (`not is_narrator_turn and not state.player_moved`):**
  - In `_resolve_npc_parties_at_start`: if an NPC party does not run `_try_excused_npc_party_departure`, check armed route departure via `route_departure.py`.
    - If the leader is suppressed (or ineligible), disarm `depart_next_turn = False` on the party plan.
    - Otherwise, split out any suppressed followers (`restrained`/`incapacitated`, `choice_targets`, or `/party invite` targets) to stay behind at `start_location_id` (forming a `2+` staying NPC party or solo `end_locs` as appropriate), execute `execute_route_departure_step` for the departing leader/group, record departed IDs in `state.excused_departed_party_ids` / `state.excused_departed_char_ids` / `state.excused_in_transit_char_ids`, and append `step_events` to `state.excused_departure_events`.
  - In `_resolve_co_located_character_destinations`: for solo NPCs at `start_location_id` with `prior_c_plan.depart_next_turn`:
    - If suppressed, disarm `depart_next_turn = False` in `state.excused_solo_updates[cid]`.
    - Otherwise execute `execute_route_departure_step`, record `state.end_locs[cid] = stepped_loc`, `state.excused_departed_char_ids.add(cid)`, `state.excused_solo_updates[cid] = stepped_plan` (typed as `dict[str, MovementPlan | None]` so Route → Appointment `None` handoffs propagate cleanly), `excused_in_transit_char_ids` when `stepped_plan is not None and stepped_plan.in_transit`, and `state.excused_departure_events.extend(step_events)`.
- **Player-Moved Turns (`state.player_moved`):**
  - Check `follow_player` / `_should_prose_follow_player` **before** armed route departure for leaders, followers, and solo NPCs:
    - When a unit at `start_location_id` with `depart_next_turn=True` followed/escorted the player (`end_loc == new_player_location_id`), move them to `new_player_location_id` and disarm `depart_next_turn = False` during `_reroute_phase5_movement_plans`.
    - When an NPC-party leader stays behind and executes armed route departure on a `player_moved` turn, any follower with `intent == "follow_player"` or `_should_prose_follow_player(state, mid)` routes to `new_player_location_id` (and appends to `state.followed_player_ids`) rather than being pulled onto the party's departing Route.
    - When an armed unit stays behind at `start_location_id` and is unsuppressed, execute `execute_route_departure_step` immediately (marking departed IDs so Stage 4B does not double-tick); if suppressed, disarm `depart_next_turn = False`.
- **Narrator Turns (`is_narrator_turn=True` in `_resolve_narrator_phase5`):**
  - On `state.player_moved` turns, check `_should_prose_follow_player` first (so units following the player disarm `depart_next_turn = False` instead of stepping onto their Route).
  - On stay turns (`not state.player_moved`) or for armed units staying behind on `state.player_moved` turns: execute armed route departures for co-located NPC parties & solo NPCs (enforcing `restrained`/`incapacitated` stance suppression and partial splits, and disarming suppressed units), and copy `state.excused_departed_party_ids`, `state.excused_departed_char_ids`, and `state.excused_in_transit_char_ids` into the `_out` sets so Stage 4B `advance_all_offscreen_movements` never double-ticks Narrator departures!

### FR-6: GM Talk Tool & Proposal Card
- **`backend/app/engine/gm_tools/definitions.py`:**
  - Add `"depart_next_turn": {"type": "boolean", "default": False, "description": "..."}` to `propose_movement_plan` parameters: instruct Neuromancer to set `true` **only** when the player explicitly asks to send an on-scene character/party off on their Route on the next turn (and `false` otherwise).
- **`backend/app/engine/gm_tools/movement_proposals.py`, `backend/app/engine/gm_tools/movement_queries.py` & `backend/app/routers/campaign_routes/gm_routes.py`:**
  - Update `_resolve_movement_unit` to also return `unit_location_id` and `is_in_party`, un-underscore `edges` and `active_loc_id` in `_tool_propose_movement_plan`, validate/coerce `depart_next_turn` against live turn state (`action == "set"`, non-empty `route_stops`, co-located at `active_loc_id`, not paused in a party, Stop 0 not lingering at `active_loc_id`, passable next hop via `compute_shortest_path`), and forward validated `depart_next_turn` into `_build_validated_set_draft`.
  - Update `mask_gm_movement_proposals_for_player` (`movement_queries.py`) to clear `"depart_next_turn": False` when `d.action in ("clear", "clear_route")` (`get_movement_plans` already serializes `masked_mp.model_dump()`, exposing `depart_next_turn`).
  - Verify `confirm_campaign_gm_movement_proposal` in `gm_routes.py` passes `**repo_kwargs` (including `depart_next_turn`) and masks secret proposals cleanly when `unlock_lore = False`.
- **`frontend/src/components/chat/GmMovementProposalCard.tsx`:**
  - Track `departNextTurn` state hydrated from `proposal.draft.depart_next_turn`.
  - Render `"Depart next turn"` checkbox when `action === "set"` and the target unit is eligible on-scene (checking `parties` membership for character proposals and `computeShortestPathForPlan` reachability; hiding/auto-clearing to `false` when ineligible), and include `depart_next_turn` in `onConfirm` draft payload.

### FR-7: Frontend Schedule Editor, Status Strip, TurnCard Pills & Clerk Modal
- **Pure Helpers (`frontend/src/utils/scheduleHelpers.ts`):**
  - Add `isRouteDepartureEligible(...)` checking: `!draftMode`, `!isPausedInParty`, `routeStops.length > 0`, unit co-located (`currentLocationId === playerLocationId`), not paused in a party (`!existingPlan?.status?.startsWith("paused_in_")`), Stop 0 not lingering at current location (`!(routeStops[0].location_id === currentLocationId && (routeStops[0].linger_minutes ?? 0) > 0)`), an active non-arrived next stop (`routeStops.length >= 2 || routeStops[0].location_id !== currentLocationId`), and a passable graph path to the effective next target stop via `computeShortestPathForPlan(...) !== null` (matching backend `build_movement_plan`).
  - Add `getRouteDepartureEventsFromTurn(postTurn)` (placed in `scheduleHelpers.ts` to keep `movementHelpers.ts` within its `1030 LOC` baseline).
- **`frontend/src/components/party/ScheduleEditor.tsx` & `frontend/src/components/world/codexCharacter/CampaignCharacterScheduleTab.tsx`:**
  - Add `isPausedInParty?: boolean` to `ScheduleEditorProps`, and pass `isPausedInParty={Boolean(party)}` from `CampaignCharacterScheduleTab.tsx` (preventing false eligibility when an in-party character has `existingPlan == null`).
  - Hydrate `departNextTurn` in `hydrateState`, `useEffect`, and `handleDiscard` from `existingPlan?.depart_next_turn`, render the `"Depart next turn"` checkbox inside the Route tab/section only when `!draftMode && routeDepartureEligible`, automatically reset `departNextTurn` to `false` when route edits make it ineligible, and include `depart_next_turn` in `isDirty` and `buildValidatedPayload` (`onSave`).
- **`frontend/src/utils/movementHelpers.ts`, `ScheduleStatusStrip.tsx` & `appointmentHelpers.ts`:**
  - Update `formatTransitStatusLabel` in `frontend/src/utils/movementHelpers.ts:826` (`return plan.depart_next_turn ? "Departing next turn" : "Paused (on scene)";` — **0 net LOC delta**), automatically surfacing `"Departing next turn"` across `ScheduleStatusStrip`, `PartyPlanSummary`, `codexHelpers`, and `LocationInspectorFooterSections`.
- **`frontend/src/components/chat/turnCard/turnCardHelpers.ts` & `frontend/src/components/inspector/agentChanges/ClerkChangesModalView.tsx`:**
  - Extend `formatMaskedExcusedDepartures` in `turnCardHelpers.ts` to include `"route_departure"` events alongside `"excused_departure"` events, redacting unrevealed secret destinations to `"{ev.unit_name} departed."` in Player Mode.
  - Update `ClerkChangesModalView.tsx:612-620` `destHidden` fallback chain so `ev.kind === "route_departure"` renders `"{ev.unit_name} departed."` instead of falling through to `"{ev.unit_name} is moving off-screen."`, and render `"route_departure"` event badges cleanly.

### FR-8: In-App Codex & Sibling Wiki Documentation
- Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-parties` topic) and regenerate `backend/app/reference/game_mechanics_catalog.json` (`npm --prefix frontend run mechanics:export`).
- Plan sibling `../cybercantina-wiki` updates in `PLAN.md` for merge-time application (`Playing-Directing-and-Mechanics.md`, `Live-Inspector-Map-and-Timeline.md`, `Architecture-Turn-Pipeline.md`, `Architecture-Context-Memory-and-State.md`).

---

## 4. Acceptance Criteria
1. Assigning a Mode 1 Route without `"Depart next turn"` preserves `status = "paused_on_scene"` and does not move on-scene units until the player leaves (`NewCampaignModal`, advance planning, and Stop-0 linger remain intact).
2. Assigning an eligible on-scene Route with `depart_next_turn = True` (via Party Modal, Character Schedule tab, or GM Talk `propose_movement_plan`) renders `"Departing next turn"` in `ScheduleStatusStrip`, injects `<route_departure_directive>` into Phase 3 Cognition and `<route_departure>` into Phase 4 Prose (including Narrator turns), executes `execute_route_departure_step` in Phase 5 with `max(turn_elapsed, 0.01m)` travel physics, emits `MovementEvent(kind="route_departure")`, clears `depart_next_turn = False`, and surfaces the departure pill on `TurnCard` and in Clerk Changes.
3. Suppressed units (`restrained`/`incapacitated`, `/party invite`, `/choice`, `blocked`, `paused_in_*_party`) do not depart and have `depart_next_turn` cleared to `False`; NPC parties split off only suppressed followers unless the leader is suppressed (which disarms the entire party).
4. Player-exit turns unpause unarmed Mode 1 `paused_on_scene` Routes on the same turn (no 1-turn lag) and immediately step armed Routes that stayed behind (while disarming armed units that followed the player).
5. All unrevealed secret destinations are redacted across Phase 3 Cognition, Phase 4 Prose, `masking.py`, GM proposal previews, and `TurnCard` pills in Player Mode.
6. All backend & frontend test suites, `ruff`, `tach check`, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `check_code_budgets.py --check`, and `generate_arch_docs.py --check` pass.
