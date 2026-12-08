---
feature: route-next-turn-departure
target_version: 0.97.0
document_type: review
status: completed
last_updated: 2026-12-08
---

# Pre-Implementation Review — Opt-In Next-Turn Route Departure

**Status:** Completed (`0.97.0`)  
**Builds On:** [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md) & [Character Schedule Insight](../0.93.0-character-schedule-insight/FRD.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Tight Code-Size Budgets (`scripts/code_budget_baseline.json` & `800 LOC` Cap)
- **Trap:** Several files along the movement/UI pipeline sit near or at their strict CI LOC ceilings:
  - `backend/app/engine/cognition/runner.py`: **1157 / 1157 LOC** and `run_character_cognition_agent`: **605 / 605 LOC** (0 lines of headroom).
  - `backend/app/engine/context/zone4_ephemeral.py`: **908 / 908 LOC** (0 lines of headroom).
  - `backend/app/db/repos/campaign_spatial/parties_and_plans.py`: **791 / 800 LOC** (9 lines of headroom).
  - `backend/app/engine/parties/lifecycle.py`: **787 / 800 LOC** (13 lines of headroom).
  - `backend/app/engine/parties/reconciliation.py`: **759 / 800 LOC** (41 lines of headroom).
  - `frontend/src/utils/movementHelpers.ts`: **1027 / 1030 LOC** (3 lines of headroom).
  - `frontend/src/components/party/ScheduleEditor.tsx`: **739 / 800 LOC** (61 lines of headroom).
  - `frontend/src/components/chat/GmMovementProposalCard.tsx`: **746 / 800 LOC** (54 lines of headroom).
- **Mitigation:**
  - Make **zero edits** to `backend/app/engine/context/zone4_ephemeral.py` — `render_zone4_party_and_movement_blocks(...)` already receives `active_parties`, `active_location_id`, `character_states`, `world_edges`, `location_names`, `non_secret_reachable_location_ids`, `is_narrator`, `pre_turn`, and `cogs`.
  - In `backend/app/engine/cognition/runner.py`, compact 1–2 existing multiline expressions inside `run_character_cognition_agent` when passing `all_character_states=all_character_states` into `render_cognition_party_context(...)` so both the file (`<= 1157`) and function (`<= 605`) stay at **net `<= 0` LOC delta**.
  - Isolate all new party route-departure eligibility, suppression, and Phase 5 split/execution helpers in a dedicated module **`backend/app/engine/parties/route_departure.py`** (`<= 450 LOC`, every function `<= 150 LOC`), keeping `lifecycle.py` untouched (`787 LOC`) and keeping `reconciliation.py` well under `800 LOC`.
  - Extract `_merge_movement_plan_inputs` and `_validate_appointments_and_preserve_secrets` from `parties_and_plans.py` into **`backend/app/db/repos/campaign_spatial/plan_merge.py`** so `parties_and_plans.py` drops comfortably below `700 LOC`.
  - Use a **0-LOC in-place ternary** at `frontend/src/utils/movementHelpers.ts:826` (`formatTransitStatusLabel`), and place new helpers `isRouteDepartureEligible` and `getRouteDepartureEventsFromTurn` in **`frontend/src/utils/scheduleHelpers.ts`**.
  - Keep the `"Depart next turn"` checkbox UI concise (or extract a tiny shared `DepartNextTurnCheckbox` component) so `ScheduleEditor.tsx` and `GmMovementProposalCard.tsx` both remain comfortably below `800 LOC`.

---

### 2. Narrator Turn Stage 4B Double-Ticking & Missing `_out` Population
- **Trap:** In `backend/app/engine/parties/reconciliation.py:692-699`, `_resolve_narrator_phase5` returns early **before** lines 744–749 copy `state.excused_departed_party_ids`, `state.excused_departed_char_ids`, and `state.excused_in_transit_char_ids` into `excused_departed_party_ids_out`, `excused_departed_char_ids_out`, and `excused_in_transit_char_ids_out`. When Narrator turns execute armed route departures in Stage 3, Stage 4B `advance_movements_routines_and_gossip` (`stage4_movement_gossip.py:455-456`) would tick the same departed unit a second time unless those `_out` sets are populated!
- **Mitigation:** Copy `state.excused_departed_party_ids`, `state.excused_departed_char_ids`, and `state.excused_in_transit_char_ids` into the `_out` sets inside `_resolve_narrator_phase5` (or via a shared helper called on both return paths) so Stage 4B always skips units already stepped by Stage 3.

---

### 3. Narrator Turn Prose, Off-Screen `[character]` Fallback & Leader Stance Suppression
- **Trap:**
  - In `backend/app/engine/parties/zone4_prompts.py`, `_collect_zone4_excused_departures` is strictly for Mode 2 character turns (`travel_intent == "excuse_self"`), whereas armed route departures must ALSO fire on `is_narrator=True` turns.
  - On Narrator turns with zero characters in the room, `zone4_ephemeral.py:753` falls back to `present_characters=[character]` (passing an **off-screen** primary character!). Checking only `present_characters` without verifying `st.current_location_id == active_location_id` would inject `<route_departure>` for an off-screen character if they ever had `paused_on_scene` or mismatched state.
  - In Phase 3 (`cognition_prompts.py`), an NPC-party follower does not currently receive `all_character_states`, so it cannot verify whether its party leader is `restrained`/`incapacitated` before rendering `<route_departure_directive>`.
- **Mitigation:**
  - Always invoke `_collect_zone4_route_departures(...)` in `render_zone4_party_and_movement_blocks` whenever `pre_turn.spatial_intent == "stay"` (including `is_narrator=True`), while keeping `_collect_zone4_excused_departures` gated to character turns (`cogs` with `excuse_self`).
  - Explicitly check `st is not None and st.current_location_id == active_location_id and not (st.movement_plan and st.movement_plan.in_transit)` for every solo candidate in `_collect_zone4_route_departures` (and `character_states[cid].physical_stance in ("restrained", "incapacitated")` consistently in both Zone 4 and `_resolve_narrator_phase5`).
  - Pass `all_character_states=all_character_states` into `render_cognition_party_context(...)` from `run_character_cognition_agent` (`cognition/runner.py`, net `<= 0` LOC) so Phase 3 checks leader `physical_stance` suppression as well.

---

### 4. Stale `depart_next_turn` Flag Leakage ("Zombie Departures")
- **Trap:** If `depart_next_turn=True` survives into `arrived`, `blocked`, `in_transit`, `dwelling`, `paused_in_player_party`, `paused_in_npc_party`, manual relocation, player-follow, or a suppressed turn (`restrained`, `/party invite`, `/choice`), an NPC could unexpectedly walk out turns later once the block clears.
- **Mitigation:**
  - Enforce one-shot normalization in `MovementPlan._normalize_targets_and_state` (coerce `depart_next_turn = False` whenever `not route_stops`, `in_transit`, `status != "paused_on_scene"`, or `dwell_remaining_minutes > 1e-9`).
  - Force `depart_next_turn = False` in `pause_plan_in_party`, `reroute_movement_plan_after_relocation`, `_sync_relocated_non_transit_plan`, and `execute_route_departure_step`.
  - In Phase 5 (`reconciliation.py`), explicitly disarm `depart_next_turn = False` whenever an armed unit is suppressed on Turn N or follows/escorts the player out of the room.

---

### 5. Mode 1 Unpause on Player Exit Must Preserve `dwell_remaining_minutes`
- **Trap:** In `backend/app/engine/movement/orchestration.py:248-262, 352-366`, Mode 2 plans unpause via `reroute_movement_plan_after_relocation`, which intentionally resets `dwell_remaining_minutes = 0.0`. For a Mode 1 Route that was paused mid-dwell (`dwell_remaining_minutes > 1e-9`) when the player entered the room, calling `reroute_movement_plan_after_relocation` on player exit would wipe out the remaining linger time at that stop.
- **Mitigation:** When unpausing a Mode 1 `paused_on_scene` Route in `_advance_party_units` / `_advance_solo_units` after player exit:
  - If `eff_plan.dwell_remaining_minutes > 1e-9`, transition to `status="dwelling"` (clearing `depart_next_turn=False`) while preserving `dwell_remaining_minutes`.
  - Otherwise transition to `status="moving"` with `depart_next_turn=False` (calling `reroute_movement_plan_after_relocation` only if `len(waypoints) < 2` or `unit_location_id == cur_goal`).

---

### 6. NPC-Party Partial Suppression & 2-Member Split Handling
- **Trap:** When an NPC party has `depart_next_turn=True`:
  - If the **leader** is suppressed (`restrained`/`incapacitated`, `/party invite`, `/choice`), letting followers depart without the leader breaks party leadership semantics.
  - If a 2-member NPC party has 1 suppressed follower, the leader departs **solo** (below `PartyRecord` `min_length=2`), so leaving `stepped_plan` on a disbanded party would drop the route entirely.
- **Mitigation:**
  - If the NPC-party **leader** is suppressed, suppress and disarm `depart_next_turn=False` for the entire party.
  - If only non-leader followers are suppressed, split into `departing_members` and `staying_members`:
    - If `len(departing_members) >= 2`, keep the departing `PartyRecord` with `stepped_plan`; if `len(staying_members) >= 2`, spawn a new `PartyRecord(movement_plan=None)` at `start_location_id`.
    - If `len(departing_members) == 1` (leader alone), transfer `stepped_plan` via `state.excused_solo_updates[lid] = stepped_plan` and preserve any `2+` `staying_members` on `npc_party.id` with `movement_plan=None` (matching `_try_excused_npc_party_departure`).

---

### 7. Player-Mode Secret Redaction Across All 4 Surfaces
- **Trap:** A Route constructed in GM Mode (or touching an unrevealed secret link/destination) could leak the destination room name or label when toggled back to Player Mode via Phase 3 `<route_departure_directive>`, Phase 4 `<route_departure>`, `masking.py` (`MovementEvent`), `TurnCard` departure pills (`turnCardHelpers.ts`), or pending GM proposal cards (`gm_routes.py`).
- **Mitigation:**
  - Check both the target stop and the immediate next hop `path[1]` against `non_secret_reachable_location_ids` and `SECRET_ROUTINE_LOCATION_SENTINEL`.
  - Redact hidden destinations to `"an undisclosed destination"` in Phase 3 & Phase 4 XML directives, `"<Unit> departed."` in `masking.py` and `turnCardHelpers.ts`, and `"__secret__"` masking in GM proposal routes when `unlock_lore = False`.

---

### 8. `tach.toml`, Facade Re-Exports & Frontend Clean-Room `tsc` (`AGENTS.md`)
- **Trap:** Importing `app.engine.world_clock`, `app.engine.mentions`, or `app.engine.phase1_pre` inside `app.engine.parties` fails `tach check`. Static `node:*` imports in frontend tests or unverified ancestor `@types/node` pass locally and fail CI.
- **Mitigation:**
  - Keep `backend/app/engine/parties/route_departure.py` strictly importing from `app.engine.movement`, `app.schemas`, and `app.engine.parties.lifecycle` (preserving acyclic intra-package order: `lifecycle.py` ← `route_departure.py` ← `cognition_prompts.py` / `zone4_prompts.py` / `reconciliation.py`).
  - Re-export new public functions in `backend/app/engine/movement/__init__.py` and `backend/app/engine/parties/__init__.py`.
  - Verify frontend with `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)` and Node-only Vitest tests.

---

### 9. Player-Moved `follow_player` Precedence & Route → Appointment `None` Handoff
- **Trap:**
  - On a `state.player_moved == True` turn (normal or Narrator), running armed route departures before checking `follow_player` / `_should_prose_follow_player` would pull an escorting NPC/leader onto their Route instead of following the player—or drag a `follow_player` NPC-party follower along with a departing leader.
  - Because `execute_route_departure_step` calls `advance_movement_plan`, a single-leg completed Route with underlying Appointments/Routines can return `stepped_plan = None` (`handoff_completed_route_to_clock_plan`). Unguarded `.in_transit` attribute access or non-nullable `excused_solo_updates: dict[str, MovementPlan]` typing would crash or mis-typecheck.
- **Mitigation:**
  - Check `follow_player` and `_should_prose_follow_player` **before** armed route departure for leaders, followers, solo NPCs, and `_resolve_narrator_phase5` (disarming `depart_next_turn = False` for units that follow the player, and letting `follow_player` followers accompany the player while the remaining party departs).
  - Return `tuple[str, MovementPlan | None, list[MovementEvent]]` from `execute_route_departure_step`, guard `stepped_plan is not None and stepped_plan.in_transit`, and type `excused_solo_updates: dict[str, MovementPlan | None]` in `_Phase5ResolutionState`.

---

### 10. Missing Party-Membership/Graph Checks in UI Eligibility + `create_npc_party` & GM Tool Signatures
- **Trap:**
  - In `CampaignCharacterScheduleTab.tsx`, an in-party character with `existingPlan == null` has no `status` string on the plan yet, so checking only `existingPlan?.status?.startsWith("paused_in_")` would expose `"Depart next turn"` for an in-party character while editing a brand-new schedule. Similarly, omitting `computeShortestPathForPlan(...) !== null` from `isRouteDepartureEligible` would allow checking `"Depart next turn"` on a graph-unreachable stop.
  - On the backend, `_resolve_npc_party_creation_plan` (`parties_and_plans.py`), `_resolve_movement_unit` / `_build_validated_set_draft` (`gm_tools/movement_proposals.py`), `mask_gm_movement_proposals_for_player` (`gm_tools/movement_queries.py`), and `ClerkChangesModalView.tsx:612-620` (`destHidden` branch) all have explicit signatures/fallbacks that would miss `depart_next_turn` or mis-redact `"route_departure"` if overlooked.
- **Mitigation:**
  - Add `isPausedInParty?: boolean` to `ScheduleEditorProps`, pass `isPausedInParty={Boolean(party)}` from `CampaignCharacterScheduleTab.tsx`, check `parties.some((p) => p.member_ids.includes(unit_id))` in `GmMovementProposalCard.tsx`, and require `computeShortestPathForPlan(...) !== null` inside `isRouteDepartureEligible`.
  - Thread `depart_next_turn` through `_resolve_npc_party_creation_plan`, return `unit_location_id` & `is_in_party` from `_resolve_movement_unit`, un-underscore `edges` & `active_loc_id` in `_tool_propose_movement_plan`, clear `depart_next_turn=False` on clear actions in `mask_gm_movement_proposals_for_player`, and add `ev.kind === "route_departure"` to `ClerkChangesModalView.tsx:612-620`.
