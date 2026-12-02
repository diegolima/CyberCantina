---
feature: clock-routines
epic: offscreen-movement-and-routines
github_issue: 3
target_version: 0.67.0
document_type: review
status: completed
last_updated: 2026-12-02
---

# Pre-Implementation Review — Clock-Driven Routines & Schedule Pressure

**Epic:** [Off-Screen Movement & Routines](../../epics/offscreen-movement-and-routines.md)  
**GitHub Issue:** [#3](https://github.com/diegolima/CyberCantina/issues/3)

## Key Architectural Traps & Mitigations

1. **Co-Located Mode 2 Delay Updates Skipped by `skip_party_ids` / `skip_character_ids` (CRITICAL):**
   - **Trap:** In `backend/app/engine/clerk/pipeline.py` (`L1580–1592`, `1967–1968`), all `pre_on_scene_party_ids` and `pre_on_scene_char_ids` are passed to `skip_party_ids` / `skip_character_ids`, and `advance_all_offscreen_movements` (`movement.py:983, 1036`) unconditionally `continue`s for skipped IDs. For Mode 2, a co-located unit staying with the player would never mark `delayed_*` or increment `late_by_minutes` or roll past superseded stops! Meanwhile, units that left on-scene via `move_to_neighbor` / `follow_player` already had their state handled in `resolve_phase5_spatial_and_parties`.
   - **Mitigation:** Separate two concerns inside `advance_all_offscreen_movements`: skipped units (`in skip_party_ids` / `skip_character_ids`) must never move spatially, **but** if `plan.mode == "routine"` and the unit remained co-located at `new_player_location_id` (not moved out by `move_to_neighbor` / `follow_player`, and not joined `paused_in_player_party`), evaluate Mode 2 schedule/delay state (`status = "paused_on_scene"`, `delayed_*`, `late_by_minutes`, multi-stop rollover) against `new_world_timestamp` and persist changes via `model_copy(update=...)`. Thread `new_world_timestamp` into `resolve_phase5_spatial_and_parties` so on-scene departures/splits re-anchor Mode 2 cleanly.

2. **`create_campaign` Dual Validation, Exception Class (`ForbiddenMovementPlanError`), Pre-LLM Gate & Status Codes (CRITICAL):**
   - **Trap:**
     1. `backend/app/db/repos/campaigns.py:create_campaign` runs *after* `crud_and_state.py:208` calls `generate_clerk_starting_placement(...)` (an LLM call), and `crud_and_state.py:237–238` maps `ValueError` to `400` and does not catch `ForbiddenMovementPlanError` (`403`).
     2. Referencing non-existent exception types or returning `400` instead of `403`/`422` breaks the HTTP contract and wastes an LLM call on invalid input.
   - **Mitigation:** Use the existing `ForbiddenMovementPlanError` from `app.db.repos.base` (`ValueError` subclass). Perform spawn-pool (`403` on out-of-pool stops) and structural/clock/party exclusivity validation (`422`) **inline in `crud_and_state.py:create_campaign` BEFORE `L178` (`generate_clerk_starting_placement`)** AND defensively inside `repo.create_campaign` (raising `ForbiddenMovementPlanError` / `ValueError`), plus catch `ForbiddenMovementPlanError` → `403` before `ValueError` in `crud_and_state.py`.

3. **Secret `RoutineEntry.label` Leakage, `target_index` Clobbering in `mask_movement_plan_for_player` & `"__secret__"` Sentinel UI Handling (CRITICAL):**
   - **Trap:**
     1. Existing `mask_movement_plan_for_player` (`movement.py:1140–1142`) computes `target_index = min(plan.target_index, len(filtered_targets) - 1) if filtered_targets else 0`. Because Mode 2 plans have `target_location_ids == []`, that line silently resets `target_index = 0` on **every** Player-Mode payload! And `status_reason` redaction (`L1135`) only inspects `target_location_ids`, leaking secret target IDs referenced in `routine_entries`.
     2. Leaving `RoutineEntry.label` or `delayed_label` unredacted leaks secret location details (`"Smuggler Drop at Vault"`).
     3. Rendering raw `"__secret__"` in `LiveInspector` / `MovementPlanEditor` or submitting `"__secret__"` back to `PATCH .../movement-plan` causes broken UI labels or spurious `422` errors.
   - **Mitigation:** Extend `mask_movement_plan_for_player` explicitly for `plan.mode == "routine"`: redact secret entries (`location_id = "__secret__"`, `label = None`), keep `target_index` clamped to `len(masked_entries) - 1`, mask `delayed_target_location_id = None` / `delayed_label = None` if secret, and redact `status_reason` if any `routine_entries[*].location_id` is secret. On the frontend, `movementHelpers.ts` checks `isSecretRoutineLocationId(id)` to show neutral `"Due HH:MM"` / `"Running late"` text, and `MovementPlanEditor.tsx` filters `"__secret__"` entries from editable rows with a notice that saving replaces the route with visible stops only.

4. **`create_npc_party` & `inherit_leader_movement_plan` Mode 2 Spoiler Bypass (CRITICAL):**
   - **Trap:** `backend/app/db/repos/campaign_spatial.py:890–938` unpacks `movement_plan_spec` without `mode` or `routine_entries`, checks only `raw_leader_plan.target_location_ids` against `reachable` when `inherit_leader_movement_plan=True` (allowing Player-Mode inheritance of secret Mode 2 destinations!), and omits `world_timestamp` when re-anchoring.
   - **Mitigation:** Pass `mode`, `routine_entries` (`RoutineEntry.model_validate`), and `world_timestamp = leaf_turn.world_snapshot.world_timestamp` through `_validate_and_build_movement_plan` and `create_npc_party`, and validate every `raw_leader_plan.routine_entries[*].location_id` (and `delayed_target_location_id`) against `reachable` when inheriting in Player Mode (`ForbiddenMovementPlanError` → `403`).

5. **Missing Prompt Context Arguments in Zone 4 & Phase 3 Cognition + GM Talk / GM Tools Blind Spots (CRITICAL):**
   - **Trap:**
     1. `render_zone4_party_and_movement_blocks` (`parties.py:1653`) does not receive `character_states`, `world_timestamp`, `world_edges`, `location_names`, or `non_secret_reachable_location_ids`, making solo NPC cues and live schedule evaluation impossible without updating its call sites (`zone4_ephemeral.py:731`, `assembler.py`, `turn_streaming.py`).
     2. `render_cognition_party_context` (`parties.py:1497`, called at `runner.py:472`) lacks `world_timestamp`, `world_edges`, `location_names`, and `non_secret_reachable_location_ids`.
     3. `gm_talk.py:746–767, 1321–1368` formats `mp.target_location_ids` directly (printing `()` on Mode 2) and `gm_tools.py:517–528` builds a custom dict ignoring `mask_movement_plan_for_player` Mode 2 fields.
   - **Mitigation:** Add backward-compatible optional kwargs (`character_states=None`, `world_timestamp=None`, `world_edges=()`, `location_names=None`, `non_secret_reachable_location_ids=None`) to both renderers, plumb them from `turn_streaming.py` & `assembler.py` (`assemble_turn_context` + `assemble_narrator_context`), update `gm_talk.py` for Mode 2 stops/delays (GM vs Player), and delegate Player-Mode `gm_tools.py` output to `mask_movement_plan_for_player(...).model_dump()`.

6. **Turn-0 Retroactive Lateness & Unparseable Clock Handling (HIGH):**
   - **Trap:** Anchoring `08:00` to `now_dt.date()` when `now_dt` is `10:00` creates false Turn-0 lateness; custom calendars crash naive `datetime` math; `17:50` with `20m` walk toward `18:00` needs consistent behavior between `build_movement_plan` and `evaluate_routine_schedule_state`.
   - **Mitigation:** Anchor `scheduled_arrival_at` strictly `> now_dt` (tomorrow if all stop times `<= now_dt.time()`), evaluate tight upcoming stops consistently between creation and runtime, validate parseable clocks (`422`) on save/create, and pause gracefully (`status = "blocked"`) if a live clock ever becomes unparseable.

7. **Midnight Wraparound, Multi-Day Fast-Forward (`>= 1440m`), Tight Overlaps & Deleted Targets (HIGH):**
   - **Trap:** Naive `HH:MM` modulo arithmetic breaks midnight; skipping `1440m` blindly misses player interception on loop legs; tight overlaps stall instead of chaining departure; deleting a stop mid-campaign leaves stale `delayed_*` telemetry or `KeyError`s.
   - **Mitigation:** Thread `prev_world_timestamp` / `new_world_timestamp` into `advance_all_offscreen_movements`; only skip whole `24h` chunks when `player_location_id` lies outside all cycle legs/stops; immediately chain next departure when `scheduled_departure_at <= arrival_clock` under `MIN_EFFECTIVE_LEG_MINUTES = 0.01` and `MAX_TICK_STEPS = 512`; clear `delayed_*` and transition cleanly to `status = "blocked"` if `goal not in valid_location_ids`.

8. **Already-at-Target Silence, Multi-Stop Rollover & OOC / Map-Move Re-Evaluation (HIGH):**
   - **Trap:** Being physically inside `entry.location_id` could emit bogus `"Go to Docks"` reminders; holding across 2+ stops quotes stale superseded stops; `resolve_location_override_movement` (`turn_streaming.py:278` map-move & `campaign_spatial.py` OOC teleport) and the 11 `reroute_movement_plan_after_relocation` call sites (`movement.py:508` Mode 1 `arrived and not loop` early return!) would ignore Mode 2 re-anchoring.
   - **Mitigation:** Stay silent when already in `active_entry.location_id` until the next occurrence approaches; advance `target_index` / `scheduled_arrival_at` forward whenever `now_dt >= next_occurrence.departure_dt`; bypass `status == "arrived" and not plan.loop` when `plan.mode == "routine"`; thread `world_timestamp` into all 11 `reroute_movement_plan_after_relocation` sites and `resolve_location_override_movement` (and re-evaluate delayed state on landing in a room).

9. **`.zcc` v2 Empty-After-Remap Guard & Legacy Hydration (MEDIUM):**
   - **Trap:** Remapping `routine_entries[*].location_id` during `.zcc` import could drop all entries if source IDs are absent from `id_remap`, causing `MovementPlan.model_validate` to reject a Mode 2 plan with `routine_entries == []`.
   - **Mitigation:** In `_remap_movement_plan_dict` (`backend/app/services/zcc_campaign_io.py`), remap `routine_entries[*].location_id` and `delayed_target_location_id` (clearing `delayed_*` if unmapped); if `mode == "routine"` ends up with zero valid entries after remap, return `None` cleanly instead of corrupting import.

10. **Strict `tach.toml`, Exact Frontend Component Wiring & Vitest Isolation (MEDIUM):**
    - **Trap:** Importing `app.engine.world_clock` directly from `app.db`, `app.engine.parties`, or `app.routers.campaign_routes` breaks `tach check` (`tach.toml` only allows `app.schemas` -> `app.engine.world_clock`, whereas they all depend on `app.engine.movement`). On the frontend, `types/turn.ts` holds `CampaignCreateRequest` (not `types/campaign.ts`), Codex state flows through `codexHelpers.ts -> CodexCharacterDetail.tsx -> CampaignCharacterStateTab.tsx`, `MapDetailsDrawer.tsx:2727` filters overlays strictly on `target_location_ids`, `formatTransitStatusLabel` assumes `"dwelling"` has `dwell_remaining_minutes > 0`, and `CharacterRow.tsx:127` hides `transitStatusLabel` when `isPresent`.
    - **Mitigation:** Add `"app.engine.world_clock"` *only* to `app.engine.movement` in `backend/tach.toml` and expose `is_world_clock_parseable` from `movement.py`; place all pure TS clock/Dijkstra/pill helpers in `frontend/src/utils/movementHelpers.ts`; add optional `schedulePill` on `CharacterRow.tsx` (fed via `codexHelpers.ts` -> `LiveInspector.tsx` & `CampaignCharacterStateTab.tsx`); fix `MapDetailsDrawer.tsx:2727` to check both `target_location_ids` and `routine_entries`; reconcile `NewCampaignModal.tsx` Step 3 drafts on world/character/party/spawn edits; and keep all new props optional for Node-only Vitest.
