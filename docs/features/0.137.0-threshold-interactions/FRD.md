---
feature: threshold-interactions
target_version: 0.137.0
document_type: frd
status: completed
last_updated: 2026-12-15
---

# Feature Requirements Document (FRD)
## Bidirectional Threshold Interactions (Approach-to-Threshold, `/wait` Clamping, `threshold` Cognition & `/knock`)

**Status:** Completed (`0.137.0`)

---

## 1. Problem Statement & Vision

CyberCantina currently models only **co-located** characters (sharing `active_location_id`) and **off-site** characters (`remote_comms` over telecom when `remote_comms_enabled=True`). Even after directional locks, branch-scoped unlock/relock state, and item-backed keys (`0.133.0` / `0.134.0`), two symmetric gaps remain across any locked edge:

1. **Direction A (NPC → Locked Player Room):**
   - Off-screen Dijkstra (`backend/app/engine/movement/routing.py`) removes every directed edge the unit cannot traverse. When an NPC or NPC party has a scheduled appointment, manual route, or daily routine targeting the player's locked room, `compute_shortest_path` returns `None` immediately—marking the unit `blocked` at its starting room instead of walking to the hallway/staging room outside.
   - `<recent_arrivals>` (`backend/app/engine/movement/masking.py`) only triggers on `arrived_at_player_location` (`to_location_id == active_location_id`), so there is no threshold arrival/knock cue and nothing interrupts deterministic `/wait` (`advance`) turns—causing a player waiting inside a locked room to sleep/wait right past a visitor's appointment linger window.
2. **Direction B (Player → Locked NPC Room):**
   - Knocking, buzzing, or calling through a locked door triggers no Phase 3 cognition for NPCs inside the adjacent room.
   - Using `@Character` routes through `remote_comms` (`backend/app/engine/cognition/remote_comms.py`), which requires `remote_comms_enabled = True`, frames the NPC as off-site on a call ("cannot physically interact"), excludes non-co-located NPCs from `spatial_access_mutations.py`, and forces the player to already know who is behind the door.

**Vision:** Introduce a unified, bidirectional **Threshold Interaction** system built directly atop existing directional `location_edges` and `spatial_access.py`, requiring **zero new edge schema flags** and **zero SQLite schema migrations**.

---

## 2. Scope & Delivery Structure

- **Single Feature Package (`TBD-threshold-interactions`):** Ships both the backend engine (Direction A + Direction B) and the frontend `/knock` command, blocked-exit Knock quick-action, `waiting_at_threshold` UI, and `mechanicsCatalog.ts` updates in one worktree/PR.
- **Explicit Non-Goals:**
  - No new per-edge boolean flags (e.g., no `is_soundproof` or `blocks_threshold_contact` column/field); edge `obstacles` text governs acoustic/physical permeability naturally in Phase 3 and Phase 4.
  - No SQLite schema migration; `MovementPlan` (`movement_plan_json`), `PreTurnAnalysis` (`pre_turn_json`), `CognitionBlock` (`cognition_json`), `MovementEvent` (`party_event_delta_json`), and `campaign_appointment_history.outcome_subtype` (unconstrained `TEXT` in `schema.sql`) require zero DDL changes.
  - No automatic activation of *distant* multi-hop rooms; threshold interaction strictly operates across an **immediately adjacent, visible, non-secret edge** (or a unit `waiting_at_threshold` at an adjacent staging room).
  - No masking/hiding of visible occupant SSE progress in Player Mode beyond the existing `0.82.0-offscreen-character-visibility` spoiler boundary; `ignore_silent` suppresses public prose disclosure while preserving Inspector/GM cognition cards as usual.

---

## 3. Detailed Functional & Technical Requirements

### 3.1 Direction A — Off-Screen Approach-to-Threshold, Knock Signals & `/wait` Clamping

1. **Approach-to-Threshold Routing (All Plan Types, Final-Edge-Only):**
   - Applies uniformly to **appointments, manual routes, and daily routines**.
   - Add `"waiting_at_threshold"` to `MovementPlanStatus` (`backend/app/schemas/party.py` & `frontend/src/types/party.ts`) and `blocked_target_location_id: str | None = None` to `MovementPlan`.
   - Normalize `blocked_target_location_id` cleanly in `MovementPlan._normalize_targets_and_state` (clearing to `None` when `status != "waiting_at_threshold"` or targets are empty), clear it in `pause_plan_in_party`, and handle `"waiting_at_threshold"` alongside `"blocked"` in `normalize_plan_after_archive` (`appointment_trace.py`).
   - When normal Dijkstra (`compute_shortest_path`) from `start_location_id` to `goal_location_id` fails (`None`):
     - Inspect incoming edges `(u -> goal_location_id)` that are visible/non-secret to the unit (`not edge.is_secret` or matched in unit `known_secret_links`) and currently blocked to the unit (`edge.is_blocked` under branch overrides and unit keys/clearances).
     - Exclude any undiscovered `is_secret=True` edges so secret doors never leak.
     - Find the shortest passable path from `start_location_id` to any such adjacent staging node `u` (including `start_location_id == u` when already outside the door).
     - If found, route the unit to `u` with `blocked_target_location_id = goal_location_id`. Upon reaching `u` (and finding `u -> goal` still blocked to the unit), transition `plan.status = "waiting_at_threshold"` (rather than aborting as `"blocked"` at origin) with a clear `status_reason` (e.g., `"Waiting outside <Goal Name> (door locked)."`).
     - Note: Multi-layer blocked paths where an intermediate leg before the final edge is blocked remain `"blocked"` (final-edge-only approach).

2. **Knock Signaling (`knocked_at_threshold`) & Persistent Zone 4 `<threshold_visitors>`:**
   - Add `"knocked_at_threshold"` to `MovementEventKind` (`backend/app/schemas/party.py` & `frontend/src/types/party.ts`).
   - Emit `knocked_at_threshold` (`from_location_id = u`, `to_location_id = goal`, descriptive `note` surfaced in `party_event_delta.notes`) when:
     - A unit arrives at staging node `u` with `blocked_target_location_id == active_location_id` (player is inside the locked target room), **or**
     - A unit already `waiting_at_threshold` outside `active_location_id` reaches an appointment's scheduled arrival window (re-knocking at appointment time).
   - Inject a persistent `<threshold_visitors>` block into Zone 4 (`backend/app/engine/context/zone4_ephemeral.py` via `context/threshold.py`) on **every turn** while any NPC or NPC party has `status == "waiting_at_threshold"` with `blocked_target_location_id == active_location_id`—even on solo player turns (`is_solo == True`)—stating who is outside, which room/exit they are at, and any active appointment/purpose.

3. **Patience & Lifecycle Rules While `waiting_at_threshold`:**
   - **Appointments (`appointment_lifecycle.py` & `appointment_outcome_effects.py`):**
     - Add `"missed_locked_out"` to `OutcomeSubtype` (`appointment_lifecycle.py`) and to `_NO_SHOW_CONSEQUENCE_SUBTYPES` (`appointment_outcome_effects.py`).
     - When a pending appointment unit is `waiting_at_threshold` with `blocked_target_location_id == appt.location_id` (having reached the staging node `u` before `appointment_miss_dt` / `grace_minutes`), hold the pending appointment through `appointment_end_dt` (`scheduled_arrival_at + linger_minutes`) instead of expiring at `grace_minutes`.
     - If the door is unlocked (`world_unblocked`) or the visitor is admitted (`admit_waiting_npc`) before `end_dt`, they enter `goal` and start/join the appointment cleanly.
     - If still locked out past `end_dt`, resolve as `appointment_missed` with `subtype = "missed_locked_out"`, include `owner_char_ids` in `present_owner_char_ids`, and emit an explicit unanswered-door memory shard and CARE consequence event.
   - **Daily Routines:** Hold `waiting_at_threshold` until the next routine checkpoint window triggers a new destination, or until the door opens.
   - **Manual Routes:** Hold `waiting_at_threshold` until unlocked/admitted or the stop's `dwell_minutes` expires (advancing to next stop/completion on expiry, or holding indefinitely if `dwell_minutes == 0` unless superseded).

4. **Deterministic `/wait` (`advance`) Clamping (`O(log N)` Dry-Run Binary Search):**
   - In `backend/app/routers/campaign_routes/turn_exec/context_setup.py` (after `_load_branch_participants_and_location` and `_resolve_deterministic_wait`, before Phase 4 streams):
     - Run a **pure, deep-copied dry-run simulation** of off-screen movement over the full `[cur_clock, cur_clock + locked_wait_minutes]` span (`advance_all_offscreen_movements_with_appointments` over deep-copied `parties`, `character_states`, and `world_snapshot`).
     - If no *new* `arrived_at_player_location` or `knocked_at_threshold` targeting `active_location_id` occurs, exit in `O(1)` without clamping.
     - Otherwise, binary-search `lo = 1, hi = locked_wait_minutes` (`<= 16` iterations even for a 30-day wait) to locate the earliest integer minute `t >= 1` emitting a new arrival or knock targeting `active_location_id`.
     - Guard against zero-minute loops: units *already* `waiting_at_threshold` at `t=0` do not trigger a `0m` clamp unless a new arrival or appointment-window re-knock fires at `t >= 1`.
     - Clamp `ctx.locked_wait_minutes` (`>= 1`) and `ctx.locked_wait_target_timestamp` to that exact minute, update `effective_narrator_directive` and `pre_turn.locked_elapsed_minutes`, and inject the previewed arrival/knock cue into Zone 4 so the wait turn narrates the interruption immediately and Phase 5 advances the clock deterministically (including under `/retry-phase5`).

5. **Answering, Talking Through, and Admitting Waiting Visitors:**
   - **Talking through the door:** When `waiting_at_threshold` visitors are outside `active_location_id` and the player responds without opening yet (e.g., *"Who is it?"*, *"Give me a second"*), Phase 1 / Phase 3 activates those waiting visitors with `role="threshold"` so they respond coherently through the door (and decide whether to `step_out`, wait, or leave).
   - **One-time admission (`admit_waiting_npc`):** When the player invites a waiting visitor inside (*"Come in"*, *"I open the door for Elena"*) without leaving the door propped open, `WorldPostTurnDelta.admit_waiting_character_ids` triggers Phase 5 Clerk threshold admission (`clerk/threshold.py`), moving the waiting NPC/party into `active_location_id`, clearing `waiting_at_threshold` / marking appointment `arrived_at`, and keeping the edge locked to outsiders (`spatial-access-and-locks` Invariant #4).
   - **Permanent unlock (`world_unblocked`):** If prose establishes leaving the door unlocked, `world_unblocked` opens the edge and waiting visitors step inside in Stage 4B.

---

### 3.2 Direction B — Player → Locked NPC Room (3-Layer Triggering, `threshold` Cognition & 5-Way `<door_decision>`)

1. **3-Layer Contact Triggering:**
   - **Layer 1 — Natural Prose Detection (Phase 1):** Extend `PreTurnLLMOutput` / `PreTurnAnalysis` (`backend/app/schemas/turn/pre_turn.py`, listed in `_PRE_TURN_LLM_REQUIRED_KEYS`) with `threshold_target_location_id: str | None = None`, plus persisted resolution metadata (`threshold_contact_mode`, `threshold_target_character_ids`) so Phase 1 detects knocking, buzzing, tapping, or calling through an adjacent visible non-secret blocked exit from free-form prose.
   - **Layer 2 — Proximity-Aware `@character` Upgrade (`context_setup.py` Pre-Phase-1 Promotion):**
     - Inside `context_setup.py` *before* `filter_eligible_mention_characters` and `decompose_user_message` run, compute visible adjacent character IDs (stationary occupants across visible non-secret edges + `waiting_at_threshold` visitors targeting `active_location_id`).
     - Allow these adjacent characters through mention eligibility and `@Character:` parsing **regardless of `world_settings.remote_comms_enabled`** (even when `remote_comms_enabled = False`, and even when unmet if `!unlock_lore` would otherwise gate off-site telecom).
     - Partition `@mentioned` off-room characters into `ctx.threshold_characters` (immediately adjacent across visible edges or waiting outside) vs `ctx.remote_comms_characters` (distant off-site, only when `remote_comms_enabled = True`).
   - **Layer 3 — `/knock` Slash Command + Blocked-Exit UI Quick-Action + Explicit Request ID:**
     - Add `/knock [location] [message]` to `frontend/src/utils/slashCommands.ts` and backend `turn_exec` (`types.py` / `context_setup.py`), plus optional `threshold_target_location_id: str | None = None` on `TurnSubmitRequest` (`backend/app/schemas/turn/records_and_requests.py`) and `frontend/src/utils/turnSubmitPayload.ts` for exact exit disambiguation and swipe/regenerate fidelity.
     - Add a lightweight **Knock** quick-action button on effectively blocked adjacent exits (gated via `resolveActorEdgeAccess` in `spatialAccessHelpers.ts`) in `InspectorLocationCard.tsx`.

2. **Dedicated `role="threshold"` Phase 3 Cognition & Role/Channel Schemas:**
   - Add `"threshold"` to `CharacterSpotlightRole` (`Literal["primary_speaker", "co_present", "remote_comms", "threshold"]`) and to `Phase5RosterEntry.channel` / `Phase5ProgressEvent.channel` (`Literal["local", "remote_comms", "threshold"]`) in `backend/app/schemas/turn/progress_and_episodes.py`.
   - **Empty-Hallway (`is_solo == True`) Support:** `run_phase3_multi_cognition` (`cognition/runner.py`) runs whenever `present_characters`, `remote_comms_characters`, OR `threshold_characters` is non-empty, so knocking while alone in a hallway invokes Phase 3 cognition for occupants behind the door.
   - **Epistemic Isolation:** Reuses `remote_comms` epistemic isolation (`backend/app/engine/cognition/threshold.py` + `context/threshold.py`), receiving only the NPC's own room state, witnessed memories, CARE state, the shared edge's `obstacles` text, and the player's knock/speech/cues—never seeing inside the player's room. Works regardless of `remote_comms_enabled`.
   - **Multi-Occupant Cap & Visibility:** Supports up to `MAX_THRESHOLD_TARGETS_PER_TURN = 3` occupants inside the target adjacent location (prioritizing `@mentioned` occupants, then stationary occupants at the target location; excluding `in_transit` NPCs unless `waiting_at_threshold` at `active_location_id`). Keeps SSE progress consistent with `0.82.0-offscreen-character-visibility`.
   - **Directional Reverse-Lock Capability Check:** Evaluate `resolve_actor_edge_access` (`backend/app/engine/spatial_access.py`) on the reverse directed edge `(npc_location_id -> active_location_id)` using the branch's `edge_block_overrides`, the NPC's held `equipped + inventory` items (`unlocks_links`), and `MovementPlan.bypass_blocked_links`.
     - If traversable (e.g., ordinary interior door `Blocked Outside -> Inside Only`, or NPC holds key/clearance), all 5 `<door_decision>` choices are offered.
     - If `blocked` (e.g., `Blocked Both Ways` locked from outside without a key), the Phase 3 prompt explicitly states they cannot unlock or open the door from inside, and the parser/reconciler deterministically clamps `<door_decision>` to `talk_through_door | ignore_silent`.

3. **5-Way `<door_decision>` (`CognitionBlock` & Phase 3 XML):**
   - Add `DoorDecision = Literal["admit_once", "unlock_door", "step_out", "talk_through_door", "ignore_silent"]` (`backend/app/schemas/spatial_links.py`) and `door_decision: DoorDecision | None = None` on `CognitionBlock` (`backend/app/schemas/character/runtime.py`) with fuzzy before-validator coercion.
   - Parse `<door_decision>...</door_decision>` in `backend/app/engine/cognition/xml_parser.py` (stripping it from streamed prose just like `<travel_intent>` / `<party_invite_decision>`):
     - `admit_once`: NPC opens the door and ushers the player (and active co-located player-party companions) inside on the **same turn**; door remains locked to outsiders.
     - `unlock_door`: NPC unlocks/unbolts the door (`world_unblocked` branch override `False` on the blocked edge); moves player inside on the same turn if player was seeking entry, leaving the door unlocked on this branch.
     - `step_out`: NPC steps out through the door into `active_location_id`; door stays locked behind them.
     - `talk_through_door`: NPC replies verbally through the door/intercom without opening or moving.
     - `ignore_silent`: NPC remains silent; Phase 4 receives an explicit directive to portray silence/no answer without leaking the NPC's hidden thoughts in public prose (cognition card remains inspectable in Inspector/GM view).
   - **Multi-Occupant Resolution:** Deterministic priority across up to 3 threshold occupants:
     1. If any capable occupant chooses `unlock_door`, the edge unblocks (`world_unblocked`) and player enters if seeking entry.
     2. Else if any capable occupant chooses `admit_once`, the player (and active party) enters via one-time admission on the same turn while the edge stays locked.
     3. Any occupant choosing `step_out` (and capable of crossing) moves to `active_location_id`.
     4. If nobody opens/steps out and at least one chooses `talk_through_door`, Phase 4 narrates their response while silent occupants stay unheard.
     5. If *all* occupants choose `ignore_silent`, Phase 4 depicts dead silence behind the door.
   - **Empty Locked Room:** When the player knocks on a visible blocked adjacent room containing 0 stationary occupants, no threshold cognition runs and Phase 4 receives a deterministic cue that no one is inside to answer.

4. **Phase 4 Solo/Standard Injection & Phase 5 Threshold Reconciliation:**
   - **Phase 4 (`phase4_prose.py`, `zone4_ephemeral.py`, `phase4_stream.py`):** Project threshold cognitions, resolved `<door_decision>` cues, `<threshold_visitors>`, and empty-room silence into both standard and `_build_offline_solo_prose` paths, guarding any new `assemble_four_zone_messages` kwargs in `phase4_stream.py` via `inspect.signature`.
   - **Phase 5 Two-Hook Clerk Pipeline (`clerk/pipeline.py`, `clerk/threshold.py`):**
     - **Pre-Stage-1 Hook (`apply_threshold_spatial_override_before_stage1`):** Before `resolve_spatial_transition(ctx)`, if Phase 3 resolved `admit_once` (or `unlock_door` with entry intent), deterministically set `world_delta.transition_type = "move_existing"` and `target_location_id = threshold_target_location_id` so Stages 1–4A execute natively with the true destination room.
     - **Stage 4A.5 Hook (`reconcile_threshold_post_turn`):** After `apply_spatial_access_mutations(ctx)` and before Stage 4B, apply `unlock_door` (`edge_block_overrides`), `step_out` (move NPC to `ctx.new_location_id`), `admit_waiting_npc` (`world_delta.admit_waiting_character_ids`), clear `waiting_at_threshold` / mark pending appointment `arrived_at`, and suppress duplicate Stage 4B movement/arrival events via skip sets.
     - **Threshold Character Agents, Memory Indexing & Witnessing (`stage0_dispatch.py`, `stage5_memories_events_indexing.py`, `lore_scope.py`):** Run Phase 5 character agents (`channel="threshold"`) with CARE/memory-shard updates (suppressing `location_transition` overrides so Clerk agents never undo `<door_decision>`), include `threshold_characters` in Stage 5 vector indexing, and update `lore_scope.py` so `threshold_target_character_ids` turns count as witnessed in future working memory & RAG recall (physical when admitted/stepped out, non-physical when separated by the door).

5. **Secret-Edge & Obstacle Hygiene:**
   - Undiscovered `is_secret=True` edges are excluded from Phase 1 threshold candidates, `/knock` autocomplete, proximity-aware `@character` upgrades, and `masking.py` (`mask_movement_plan_for_player`, `mask_movement_events_for_player`).
   - Edge `obstacles` text is surfaced in both Phase 3 `threshold` prompts and Phase 4 prose context so soundproof/impassable barriers play out naturally without rigid flags.

---

### 3.3 Frontend UI, Mechanics Codex & Wiki Sync

- **Strict Types, Streaming & Mention Bubbles (`types/turn.ts`, `LiveStreamingTurnCard.tsx`, `TurnCard.tsx`):**
  - Mirror `"threshold"` role/channel in TypeScript types, render a dedicated threshold badge/label in `LiveStreamingTurnCard.tsx`, and allow `@Character` bubble rendering in `TurnCard.tsx` when `turn.pre_turn?.threshold_target_character_ids?.length > 0` even when `remote_comms_enabled === false`.
- **`/knock` Command & Composer Autocomplete (`slashCommands.ts`, `ChatComposer.tsx`, `turnSubmitPayload.ts`):**
  - Register `/knock` alphabetically between `help` and `look` in `SLASH_COMMANDS`, add `hasBlockedAdjacentExit` availability context, mirror `/travel`'s Stage-2 destination autocomplete in `ChatComposer.tsx` over effectively blocked adjacent exits (`resolveActorEdgeAccess` in `spatialAccessHelpers.ts`), and forward optional `threshold_target_location_id` in `TurnSubmitRequest` / `turnSubmitPayload.ts`.
- **Blocked-Exit Quick Action (`App.tsx`, `LiveInspector.tsx`, `InspectorLocationCard.tsx`):**
  - Wire optional `onKnockExit?: (locationName: string, locationId: string) => void` through `LiveInspector.tsx` into `InspectorLocationCard.tsx` and render a lightweight **Knock** button only when `resolveActorEdgeAccess` reports the exit effectively `"blocked"`.
- **`waiting_at_threshold` & `knocked_at_threshold` UI (`movementHelpers.ts`, `RouteStopsTable.tsx`, `ClerkChangesModalView.tsx`):**
  - Surface `"Waiting at threshold"` / `"Waiting outside <Location>"` badges and render `knocked_at_threshold` telemetry notes cleanly.
- **In-App Game Mechanics Codex (`frontend/src/components/world/mechanics/mechanicsCatalog.ts`):**
  - Import `getSlashCommandSpec("knock")` and document threshold interactions, knocking, `/wait` visitor interruption, and one-time admission vs. unlocking.
- **Sibling Wiki (`../cybercantina-wiki`):** Plan updates in `PLAN.md` (deferred until merge time).

---

## 4. Acceptance Criteria

1. **NPC → Locked Player Room:** An NPC with an appointment, routine, or manual route targeting the player's locked room routes to the adjacent staging room (`waiting_at_threshold`), emits `knocked_at_threshold`, keeps `<threshold_visitors>` visible in Zone 4 across turns (including `is_solo`), and enters via either `admit_waiting_npc` (door stays locked) or `world_unblocked`.
2. **Appointment Patience (`missed_locked_out`) & `/wait` Clamping:** A waiting appointment holds through `linger_minutes` (rather than expiring at `grace_minutes`), resolves past `end_dt` as `missed_locked_out` with an unanswered-door memory + CARE impact, and running `/wait 2h` while an NPC is en route to knock binary-searches and clamps the wait to the exact knock/arrival minute (`>= 1m`).
3. **Player → Locked NPC Room (All 3 Triggers, Solo-Safe):** Natural prose (*"I knock on the office door"*), proximity-aware `@Elena` (even with `remote_comms_enabled=False`), and `/knock` / UI Knock button all trigger `role="threshold"` cognition for visible occupants inside (even when `is_solo == True` in the hallway).
4. **5-Way `<door_decision>`, Reverse-Lock Clamping & Phase 5 Lifecycle:** `admit_once` moves the player inside same-turn (Stages 1–4A native) while keeping the door locked; `unlock_door` sets `edge_block_overrides[key] = False`; `step_out` moves the NPC to the hallway without Stage 4B double-moving; `talk_through_door` replies without moving; `ignore_silent` produces public silence without thought leakage; a `Blocked Both Ways` room without a key clamps `<door_decision>` to `talk_through_door | ignore_silent`; and Phase 5 updates CARE/memories/RAG indexing and `lore_scope.py` witnessing cleanly.
5. **Spoiler Safety & Empty Rooms:** Undiscovered `is_secret=True` edges never leak via approach routing, `masking.py`, `/knock`, or `@character`, and knocking on an empty locked room triggers zero cognition and narrates no answer.
6. **All CI Checks Green:** Backend (`ruff`, `pyright --pythonpath .venv/bin/python`, `tach check`, `pytest`), Frontend (`lint`, `tsc --typeRoots ./node_modules/@types --noEmit`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `test`), `check_code_budgets.py --check`, and `generate_arch_docs.py --check`.
