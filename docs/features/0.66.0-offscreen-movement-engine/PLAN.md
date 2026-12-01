---
feature: offscreen-movement-engine
epic: offscreen-movement-and-routines
github_issue: 2
target_version: 0.66.0
document_type: plan
status: completed
last_updated: 2026-12-01
---

# Implementation Plan — Deterministic Off-Screen Movement Engine (`v0.66.0`)

**Epic:** [Off-Screen Movement & Routines](../../epics/offscreen-movement-and-routines.md)  
**GitHub Issue:** [#2](https://github.com/diegolima/CyberCantina/issues/2)

## Stage 0: Feature Package Lifecycle
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Obtain explicit user approval before editing production code

## Stage 1: Schemas, DB Persistence, Passthrough & Pure Engine (`backend`)
*(Keeps intermediate state safe by including `movement_plan` passthrough in Clerk/parties and registering `tach.toml` dependencies upfront.)*
- [x] Add `MovementLinkOverride`, `MovementPlanMode`, `MovementPlanStatus`, `MovementPlan`, `MovementEvent`, `PartyRecord.movement_plan`, and `PartyEventDelta.movement_events` in `backend/app/schemas/party.py`
- [x] Add `movement_plan: MovementPlan | None = None` to `CharacterStateSnapshot` in `backend/app/schemas/character.py`
- [x] Add `movement_plan_json TEXT NULL` to `character_states` across all 8 persistence sites:
  - `backend/app/db/schema.sql` and idempotent `ALTER TABLE` in `backend/app/db/repos/schema_init.py`
  - `_parse_movement_plan_json` / `_dump_movement_plan_json` in `backend/app/db/repos/base.py`
  - `backend/app/db/repos/turns.py`: load/hydrate queries, `save_turn_node` (explicit insert + parent-clone `SELECT`/`INSERT`), `update_turn_post_clerk` (`ON CONFLICT DO UPDATE`), and `restore_turn_canonical_states`
  - `backend/app/db/repos/campaigns.py` (`create_campaign`, `add_character_to_campaign`) & `backend/app/db/repos/campaign_spatial.py`
- [x] Wire `movement_plan` passthrough immediately on existing constructors so nothing is wiped mid-implementation: both `CharacterStateSnapshot(...)` constructors in `backend/app/engine/clerk/pipeline.py` (~L1612 and L1746) and `PartyRecord(...)` constructors in `backend/app/engine/parties.py` (`reconcile_parties_strict_colocation`, `apply_party_leave`, `apply_party_kick`, `resolve_character_location_override`)
- [x] Register `app.engine.movement` (`depends_on = ["app.schemas"]`) in `backend/tach.toml` and add `"app.engine.movement"` to `depends_on` for all 8 consumers (`app.db`, `app.engine.parties`, `app.engine.clerk`, `app.engine.context`, `app.engine.gm_talk`, `app.engine.gm_tools`, `app.routers.campaign_routes`, `app.routers.enrich`) with strictly one-way `parties -> movement`
- [x] Implement pure navigation & ticking engine in `backend/app/engine/movement.py`:
  - `compute_non_secret_reachable_location_ids(...)` (accepting both `revealed_edge_ids` and `revealed_edge_pairs` via `is_edge_revealed`)
  - `compute_shortest_path(...)` (directed Dijkstra: physical duration using `unit_speed_modifier` + `+15%` obstacle bias, override matching, CoW-safe endpoint pairs)
  - `build_movement_plan(...)` (`loop=False` normalization if `< 2` unique stops; start-at-`target_location_ids[0]` handling; `"paused_on_scene"` if co-located) & `reroute_movement_plan_after_relocation(...)`
  - `advance_movement_plan(...)` (`MIN_EFFECTIVE_LEG_MINUTES = 0.01`, loop modulo fast-forward excluding cycles touching `player_location_id`, `MAX_TICK_STEPS = 512`, deleted-target `blocked` guard, mid-transit edge invalidation rollback/reroute, `paused_on_scene` interception/resume)
  - `advance_all_offscreen_movements(...)` (transient `MovementUnit` adapter ticking both NPC parties and solo NPCs without `"party"` leakage)
  - `mask_movement_plan_for_player(...)` & `mask_movement_events_for_player(...)` (using both `revealed_edge_ids` and `revealed_edge_pairs`)
- [x] Verify end of Stage 1: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` + pure engine unit tests pass

## Stage 2: Lifecycle Integration, Phase 5 Clerk, Presence & Turn N+1 Cues (`backend`)
- [x] Extend `backend/app/engine/parties.py` (`resolve_phase5_spatial_and_parties`, `resolve_location_override_movement`, `create_npc_only_party`, `get_in_transit_character_ids`):
  - Exclude `in_transit` characters and parties from `start_location_id` invite/co-location/movement checks (~L520–524, L592, L617)
  - Accept `prior_char_movement_plans` and return `updated_char_movement_plans` for solo join→`paused_in_player_party`→leave resume, `2 → 1` partial split transfer onto remaining solo NPC, and `inherit_leader_movement_plan` on NPC party formation (clearing member solo plans)
- [x] Integrate off-screen movement into `backend/app/engine/clerk/pipeline.py`:
  - Load active branch `world_rec` reliably before advancing off-screen movement (never relying on conditional `world_rec` in `try/except`)
  - Call `advance_all_offscreen_movements(...)` after spatial/party resolution, materialize/merge off-screen `CharacterStateSnapshot` + `project_care_to_minute` updates (using `model_copy(update=...)` on existing `updated_states_by_char[cid]` entries so remote `@Character:` whispers never race), clear member solo plans when moving via NPC party, and record `MovementEvent`s + arrival notes (`"<Party> arrived at <Room>."` vs. `"<Char> arrived at <Room>."`)
- [x] Filter `get_in_transit_character_ids` out of active-room presence everywhere: `turns.py` (`_build_active_branch_state_fields` `present_ids`), `turn_streaming.py` (`present_char_ids`), `enrich.py`, `lore_scope.py`, `assembler.py`, and `zone4_ephemeral.py`
- [x] Plumb `recent_movement_events` (from `leaf_turn.post_turn.party_event_delta.movement_events`, `kind == "arrived_at_player_location"` and `to_location_id == active_location.id`) into **both** Phase 3 Character Cognition (`runner.py` via `turn_streaming.py`) and Zone 4 (`build_zone4_ephemeral_tail_frame` via `assembler.py`)
- [x] Update `override_character_location`, `override_campaign_location`, and `disband_party` in `backend/app/db/repos/campaign_spatial.py` for OOC relocation auto-reroute, player OOC teleport resume/pause, `2 → 1` split transfer, and explicit disband clearing
- [x] Verify end of Stage 2: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` + Stage 2 lifecycle/Clerk/presence tests pass

## Stage 3: Campaign API, Complete Spoiler Masking, `.zcc` & GM Talk/Tools (`backend`)
- [x] Add `MovementPlanUpdateRequest` (`max_length` bounds cleanly validated) and extend `PartyCreateRequest` (`movement_plan`, `inherit_leader_movement_plan`) in `backend/app/routers/campaign_routes/schemas_and_gate.py` & `backend/app/routers/campaigns.py`
- [x] Add `PATCH /api/campaigns/{campaign_id}/parties/{party_id}/movement-plan` and `PATCH /api/campaigns/{campaign_id}/characters/{character_id}/movement-plan` in `crud_and_state.py` + persistence helpers in `campaign_spatial.py` (`403` on Player-Mode `known_secret_links` or secret-gated targets checked against `revealed_edge_ids` + `revealed_edge_pairs`; `422` on unknown locations, `loop=True` with `< 2` unique targets, player party, or party-bound solo char)
- [x] Implement complete server-side masking whenever `not unlock_lore`:
  - Add `_filter_turns_secret_movement_state(turns, ...)` in `backend/app/db/repos/turns.py` and invoke it in **both** `get_campaign_state_bundle` (`[*branch_turns, *all_turns]`) and `get_campaign_turn_delta` (`[leaf_turn]` for live SSE `phase5_complete`), plus masking `parties` & `character_states` inside `_build_active_branch_state_fields` (using `revealed_edge_ids` + `revealed_edge_pairs`)
  - Add spoiler-gated off-screen movement summary block in `backend/app/engine/gm_talk.py` and masked `movement_plan` display in `backend/app/engine/gm_tools.py` (`_format_character_detail` / `get_campaign_entity`)
- [x] Export/import and remap IDs in `backend/app/services/zcc_campaign_io.py` across `_remap_parties_json`, `character_states.movement_plan_json`, and `_remap_post_turn_json` (`_remap_movement_plan_dict` + `_remap_movement_event_dict` remapping `unit_id` only when `unit_kind == "solo"`)
- [x] Verify end of Stage 3: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` + full API/masking/`.zcc` tests pass

## Stage 4: Frontend Types, Helpers, API & `PartyManagementModal` Route Editor
- [x] Add TypeScript types in `frontend/src/types/{party,character,turn,index}.ts` and API clients (`patchPartyMovementPlan`, `patchCharacterMovementPlan`) in `frontend/src/api/campaigns.ts`
- [x] Create pure downward-only `frontend/src/utils/movementHelpers.ts` (containing `computeNonSecretReachableLocationIds` with CoW edge-pair support, transit status formatting, and solo/party helper functions; zero `src/components/` imports)
- [x] Wire optional props from `App.tsx` to `PartyManagementModal` (`edges`, `revealedEdgeIds`, `visitedLocationIds`, `unlockLore`, `onPatchPartyMovementPlan`, `onPatchCharacterMovementPlan`) and `SpatialTopologyView` (`parties`, `characterStates`, `characterRecords`) with safe defaults so all existing tests stay compatible
- [x] Extend `PartyManagementModal.tsx` with collapsible **Route / Movement** controls on both **NPC Parties** and **Solo Characters** (`target_location_ids` builder scoped in Player Mode via `movementHelpers.ts`, `Loop patrol` enabled for `>= 2` stops, `Dwell (min)`, `Speed`, `bypass_blocked_links`, GM-only `known_secret_links`, live status badge, optional "Inherit leader's route" on NPC party creation, and `Save Route` / `Clear Route`)
- [x] Verify end of Stage 4: `npm --prefix frontend run arch:check && npm --prefix frontend run build && npm --prefix frontend test`

## Stage 5: Live Inspector, Turn Card Arrivals, Map GM Overlays & Mechanics Docs (`frontend`)
- [x] `LiveInspector.tsx` & `CharacterRow.tsx` (plus Codex state views): exclude `in_transit` members from `Here`; display `"In transit → <Next Stop>"` (or `"In transit"` when masked) in `Elsewhere (N)`
- [x] `TurnCard.tsx` & `AgentChangesModal.tsx`: update `TurnCard.tsx:386–398` `mutations` to count `(ped.movement_events?.length ?? 0) > 0`, render a subtle inline arrival pill in Turn N's footer (`"<Party> arrived at <Room>"` / `"<Char> arrived at <Room>"`), and show movement events cleanly in `AgentChangesModal`
- [x] `SpatialTopologyCanvas.tsx`, `topologyProjection.ts`, & `MapDetailsDrawer.tsx`: render GM-Mode-only (`unlockLore === true`) dashed route overlays and mid-edge transit pins (`progress_ratio`) plus off-screen route details in `MapDetailsDrawer` (strictly omitted on Map in Player Mode)
- [x] Modular CSS additions in `frontend/src/styles/06-inspector-and-lore.css` / `13-parties-and-map-search.css` (`css:audit` clean, zero `!important`)
- [x] Update `spatial-parties` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and run `npm --prefix frontend run mechanics:export` (`NewCampaignModal.tsx` untouched)

## Stage 6: Verification Matrix & Documentation Sync
- [x] Backend regression suite (`backend/tests/test_offscreen_movement_engine.py`):
  - Directed Dijkstra pathing, obstacle weighting, `unit_speed_modifier`, overrides isolated from `revealed_edge_ids`
  - Simultaneous remote `@Character:` whisper + off-screen solo movement merged cleanly in `updated_states_by_char` without losing either
  - `in_transit` traveler excluded from `turns.py`, `turn_streaming.py`, `enrich.py`, empty-target `/party` invites, and `resolve_phase5_spatial_and_parties`
  - Multi-turn `in_transit` + off-screen `CharacterStateSnapshot` + CARE materialization + `reconcile_parties_strict_colocation`
  - Player interception halting at `new_location_id`, Turn N+1 Phase 3 Cognition & Zone 4 arrival cues (solo without `"party"` leakage vs. party), auto-resume when player leaves
  - 24h loop modulo fast-forward (`<= 512` steps), mid-transit edge block/delete reroute, mid-campaign deleted `target_location_id` -> `blocked`, and CoW link supersession (`revealed_edge_pairs`)
  - Phase 5 failure + `restore_turn_canonical_states` + retry preserves `movement_plan`
  - Lifecycle: solo player-party pause/resume, `2 → 1` split transfer vs. OOC disband clear, OOC `location-override` auto-reroute, and player OOC teleport (`override_campaign_location`) resume & pause
  - Complete spoiler gating: `403` on Player Mode `known_secret_links` & secret-gated targets, `422` on invalid targets/loops, server-side masking across `get_campaign_state_bundle` (`active_branch_turns`, `all_turn_nodes`), SSE `get_campaign_turn_delta`, and `gm_talk`/`gm_tools`
  - Branch checkout rewind & `.zcc` campaign round-trip (`MovementEvent.unit_id` remap when `unit_kind == "solo"` + `MovementPlan` remapping in both `parties` and `character_states`)
- [x] Frontend Vitest suite (`frontend/src/components/__tests__/offscreenMovementUi.test.tsx`): pure helper & reachability tests, `PartyManagementModal` solo + NPC party route UI, `LiveInspector` `Elsewhere` transit badge, `TurnCard` arrival pill & non-noop mutation check, and GM-only vs. Player-Mode Map overlays/pins
- [x] Full checks inside `.worktrees/offscreen-movement-engine/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check && .venv/bin/pytest tests`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run mechanics:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test && npm --prefix frontend run typecheck:e2e`
  - Playwright E2E against the worktree Vite server (using an isolated port if `127.0.0.1:5173` is already bound by another checkout)
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

### Planned Merge-Time Syncs *(Deferred Until Merge)*
- Update `docs/epics/offscreen-movement-and-routines.md`: mark Feature #2 `completed`, link shipped `<semver>-offscreen-movement-engine`, and update Invariant #4 / schema wording to `unit_speed_modifier`.
- Update `../cybercantina-wiki`:
  - `Playing-Directing-and-Mechanics.md`: Document configuring Mode 1 **Routes / Movement Plans** for NPC parties and solo characters in **Party Management**, strict non-secret destination scope in Player Mode, player interception, Turn N/N+1 cues, and OOC relocation / party split behavior.
  - `Live-Inspector-Map-and-Timeline.md`: Document `In transit` status in **Elsewhere (N)** and GM-Mode dashed route overlays & mid-edge transit pins on the Map canvas.
  - `Importing-and-Exporting.md`: Note `.zcc` v2 campaign preservation and ID remapping of NPC party and solo `movement_plan` state.
  - Verify `Home.md` and `_Sidebar.md` links cleanly.
