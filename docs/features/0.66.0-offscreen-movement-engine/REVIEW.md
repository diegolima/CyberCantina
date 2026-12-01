---
feature: offscreen-movement-engine
epic: offscreen-movement-and-routines
github_issue: 2
target_version: 0.66.0
document_type: review
status: completed
last_updated: 2026-12-01
---

# Pre-Implementation Review — Deterministic Off-Screen Movement Engine (`v0.66.0`)

**Epic:** [Off-Screen Movement & Routines](../../epics/offscreen-movement-and-routines.md)  
**GitHub Issue:** [#2](https://github.com/diegolima/CyberCantina/issues/2)

## Key Architectural Traps & Mitigations

1. **Unmasked Historical Turns & SSE `get_campaign_turn_delta` (`phase5_complete`) Spoiler Leakage (CRITICAL):**
   - **Trap:** Filtering only current `parties` / `character_states` in `get_campaign_state_bundle` leaves unmasked `movement_plan`s and secret `MovementEvent`s inside `active_branch_turns` and `all_turn_nodes` (`turns.py:1733–1736`), and live SSE `phase5_complete` (`turn_streaming.py:1527–1532`) calls `repo.get_campaign_turn_delta(campaign.id)` (`turns.py:1739–1761`) instead of `get_campaign_state_bundle`.
   - **Mitigation:** Implement `_filter_turns_secret_movement_state(turns, ...)` (mirroring `_filter_turns_hidden_spawned_props` at `turns.py:1727, 1752`), call it in **both** `get_campaign_state_bundle` (`[*branch_turns, *all_turns]`) and `get_campaign_turn_delta` (`[leaf_turn]`), and mask `parties` / `character_states` inside `_build_active_branch_state_fields` whenever `not campaign.world_settings.unlock_lore`.

2. **CoW-Edited Secret Edges Breaking Raw `edge.id in revealed_edge_ids` (CRITICAL):**
   - **Trap:** Live campaign edits (`PATCH /edges/{id}`, `PUT /map`) mint new `edge_id`s on Copy-on-Write edges. Checking only `edge.id in revealed_edge_ids` treats already-discovered CoW-edited secret edges as undiscovered, causing false `403`s in Player Mode and false masking.
   - **Mitigation:** Always resolve `(revealed_ids, revealed_pairs) = repo._resolve_revealed_edge_state(...)` and pass both into `compute_non_secret_reachable_location_ids`, `mask_movement_plan_for_player`, and `mask_movement_events_for_player` using `is_edge_revealed(edge.id, u, v, revealed_ids, revealed_pairs)`.

3. **Phase 5 Clerk Silent `movement_plan` Erasure, Remote Whisper Race & Conditional `world_rec` (CRITICAL):**
   - **Trap:**
     1. Both `CharacterStateSnapshot(...)` constructors in `pipeline.py:1612–1635` and `1746–1763` omit `movement_plan`, wiping `paused_on_scene` / `paused_in_player_party` solo plans on the next turn.
     2. Remote `@Character:` whispers (`pipeline.py:1837–1893`) pre-populate `updated_states_by_char[cid]` at the character's old room; skipping `cid in updated_states_by_char` drops that character's off-screen movement.
     3. `pipeline.py:1334` loads `world_rec` inside a `try/except`; assuming `world_rec.edges` is always bound risks `UnboundLocalError`/`AttributeError`.
   - **Mitigation:** Pass `movement_plan` through both `CharacterStateSnapshot(...)` constructors cleanly (starting in Stage 1 so intermediate commits never erase plans!), load active branch `world_rec` reliably before ticking, and merge off-screen location / `movement_plan` updates into existing `updated_states_by_char[cid]` entries via `model_copy(update=...)` rather than skipping already-present keys.

4. **Off-Screen `CharacterStateSnapshot` Desync & `resolve_phase5_spatial_and_parties` `in_transit` / Plan Plumbing Gaps (CRITICAL):**
   - **Trap:** `parties.py:520–524, 592, 617` treats departure-room `in_transit` characters as present for empty-target `/party` invites and spatial co-location; `reconcile_parties_strict_colocation`, `apply_party_leave`, `apply_party_kick`, and `resolve_character_location_override` reconstruct `PartyRecord` without `movement_plan`; and `resolve_phase5_spatial_and_parties` lacks a channel for per-character solo `movement_plan` pause/resume and `2 → 1` transfer.
   - **Mitigation:** Pass `prior_char_movement_plans: Mapping[str, MovementPlan | None] | None = None` into `resolve_phase5_spatial_and_parties` (excluding `in_transit` units from on-scene room logic and preserving `PartyRecord.movement_plan`), return `updated_char_movement_plans`, and materialize CARE-projected `CharacterStateSnapshot` rows in Clerk for all moved off-screen members.

5. **Universal `in_transit` Presence & Complete `character_states` SQL Parity (8 Sites):**
   - **Trap:** Omitting `in_transit` filtering in `turns.py:1597`, `turn_streaming.py`, `enrich.py`, `lore_scope.py`, `assembler.py`, or `zone4_ephemeral.py` exposes mid-edge travelers in their departure room. Omitting `movement_plan_json` from `restore_turn_canonical_states` (`turns.py:1825–1871`), `save_turn_node` parent-clone (`turns.py:445–507`), or `update_turn_post_clerk` `ON CONFLICT DO UPDATE` (`turns.py:758–823`) silently loses solo plans across retries or untouched turns.
   - **Mitigation:** Centralize `get_in_transit_character_ids(parties, character_states)` and audit every `character_states` SQL statement (`schema.sql`, `schema_init.py`, `base.py`, `turns.py`, `campaigns.py`, `campaign_spatial.py`, `zcc_campaign_io.py`) alongside `arc_objective_json`.

6. **Player OOC Teleport (`override_campaign_location`) & Relocation Edge Cases:**
   - **Trap:** Leaving behind solo companions via `POST /api/campaigns/{id}/location-override` (`move_mode="alone"` or `"subset"`) leaves them stuck in `paused_in_player_party`, while teleporting onto a moving/dwelling unit's room fails to pause them (`paused_on_scene`).
   - **Mitigation:** Update `override_campaign_location` + `resolve_location_override_movement` to resume left-behind `paused_in_player_party` solo NPCs, transfer `2 → 1` party plans, and pause stationary (`not in_transit`) units at `target_loc_id` (`paused_on_scene`).

7. **Short-Link Loop Iteration Explosion & Deleted Target `location_id`:**
   - **Trap:** `distance_meters=1, speed_modifier=100, unit_speed_modifier=10` produces ~`0.0000143` min legs (10M+ iterations on a 24h skip); deleting an unvisited `target_location_id` mid-campaign via `PUT /map` can raise `KeyError` during reroute.
   - **Mitigation:** Clamp `MIN_EFFECTIVE_LEG_MINUTES = 0.01`, fast-forward `remaining %= total_cycle_minutes` when `player_location_id` is not on the loop cycle, enforce `MAX_TICK_STEPS = 512`, and return `status="blocked"` whenever `target_id not in valid_location_ids`.

8. **Solo vs. Party Arrival Cues & `unit_speed_modifier` Naming Alignment:**
   - **Trap:** Formatting solo arrivals through party templates or injecting `<recent_arrivals>` only into Zone 4 leaves Phase 3 Character Cognition unaware on Turn N+1 or leaks `"party"`. Using `unit_speed_modifier` diverges from the epic's earlier `party_speed_modifier` name unless synced.
   - **Mitigation:** Tag events with explicit `unit_kind: Literal["party", "solo"]`, pass `recent_movement_events` into both Phase 3 Cognition (`runner.py`) and Zone 4 (`zone4_ephemeral.py`), keep solo wording strictly individual, and update `docs/epics/offscreen-movement-and-routines.md` at merge time to settle `unit_speed_modifier`.

9. **`.zcc` Multi-Surface ID Remapping & `MovementEvent.unit_id` Condition:**
   - **Trap:** `_remap_party_event_delta_dict` does not remap `party_*` IDs (since parties don't have global ID tables), whereas `MovementEvent.unit_id` holds `char_*` when `unit_kind == "solo"`.
   - **Mitigation:** Remap `target_location_ids`, `waypoints`, `known_secret_links`, and `bypass_blocked_links` in both `_remap_parties_json` and `character_states.movement_plan_json`, and remap `MovementEvent.unit_id` conditionally only when `unit_kind == "solo"` (alongside `character_id`, `from_location_id`, `to_location_id`, `next_waypoint_id`).

10. **Layering Boundaries (`tach.toml`, `dependency-cruiser`, Optional Parent Props & Playwright Isolation):**
    - **Trap:** Importing `app.engine.movement` from `app.engine.parties`, `gm_talk`, `gm_tools`, `context`, `routers`, or `enrich` without registering all 8 consumer `depends_on` entries fails `tach check` (and any reverse import creates a cycle). Placing graph helpers in `components/` imported by `utils/` violates `no-utils-local-upward` in `frontend/.dependency-cruiser.cjs`. Adding required props to `PartyManagementModal` / `SpatialTopologyView` breaks existing Vitest specs, and local Vite on port `5173` hijacks worktree E2E runs.
    - **Mitigation:** Register `app.engine.movement` and all 8 consumer `depends_on` entries cleanly in `backend/tach.toml` in Stage 1 (strictly one-way `parties -> movement`), place shared pure TS movement helpers in `frontend/src/utils/movementHelpers.ts`, make all new props on `PartyManagementModal` / `SpatialTopologyView` optional with safe defaults (wired in `App.tsx`), keep route projection pure for Node-only Vitest, and run worktree Playwright E2E against a dedicated port (`5179`) when `5173` is occupied.
