---
feature: threshold-interactions
target_version: 0.137.0
document_type: plan
status: completed
last_updated: 2026-12-15
---

# Implementation Plan — Bidirectional Threshold Interactions

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/threshold-interactions` (`feat/threshold-interactions`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Shared Schemas, `tach.toml` & Movement Threshold Core
*(Keep all `.py` files `<= 800 LOC`, every Python function `<= 150 LOC`, and new logic isolated in `backend/app/engine/movement/threshold.py`.)*

- [x] **Leaf, Runtime & Progress Schemas:**
  - `backend/app/schemas/spatial_links.py`: add `DoorDecision = Literal["admit_once", "unlock_door", "step_out", "talk_through_door", "ignore_silent"]` (zero sibling schema imports).
  - `backend/app/schemas/party.py`: add `"waiting_at_threshold"` to `MovementPlanStatus`, `"knocked_at_threshold"` to `MovementEventKind`, and `blocked_target_location_id: str | None = None` to `MovementPlan`; clear `blocked_target_location_id` in `MovementPlan._normalize_targets_and_state` (whenever `status != "waiting_at_threshold"` or targets are empty) and in `pause_plan_in_party`.
  - `backend/app/schemas/character/runtime.py`: add `door_decision: DoorDecision | None = None` to `CognitionBlock` with fuzzy before-validator coercion.
  - `backend/app/schemas/turn/progress_and_episodes.py`: add `"threshold"` to `CharacterSpotlightRole` (`Literal["primary_speaker", "co_present", "remote_comms", "threshold"]`), `Phase5RosterEntry.channel`, and `Phase5ProgressEvent.channel` (`Literal["local", "remote_comms", "threshold"]`).
  - `backend/app/schemas/turn/pre_turn.py`: add `threshold_target_location_id: str | None = None` (listed in `_PRE_TURN_LLM_REQUIRED_KEYS`) plus `threshold_contact_mode: Literal["none", "knock", "mention", "waiting_visitor_reply"] = "none"` and `threshold_target_character_ids: list[str] = Field(default_factory=list)` on `PreTurnAnalysis`.
  - `backend/app/schemas/turn/records_and_requests.py`: add optional `threshold_target_location_id: str | None = None` on `TurnSubmitRequest` for exact UI/swipe disambiguation.
  - `backend/app/schemas/turn/post_turn_world.py`: add `admit_waiting_character_ids: list[str] = Field(default_factory=list)` on `WorldPostTurnDelta` (included in `require_schema_properties()`).
- [x] **Dependency Boundaries (`backend/tach.toml`):**
  - Add `"app.engine.spatial_access"` to `app.engine.cognition`'s `depends_on` list; verify `.venv/bin/tach check`.
- [x] **Movement Threshold Core (`backend/app/engine/movement/threshold.py` + thin hooks):**
  - Implement final-edge-only approach-to-threshold pathfinding (`find_threshold_approach_path`) across visible non-secret edges when `compute_shortest_path(start, goal)` returns `None`.
  - Hook into `plan_builder.py`, `advancement.py`, `routine_advancement.py`, `appointments.py`, and `orchestration.py`:
    - Route to staging node `u` (`blocked_target_location_id = goal`), transition to `status = "waiting_at_threshold"` upon arrival at `u`, and emit `knocked_at_threshold` when `goal == active_location_id` (and on appointment-window start while waiting).
    - Enforce routine next-window handoff and manual-route dwell expiry; resume/complete entry on the next tick when `u -> goal` becomes traversable.
  - Update `appointment_trace.py` (`normalize_plan_after_archive` handling `status == "waiting_at_threshold"` cleanly alongside `"blocked"`), `appointment_lifecycle.py` (add `"missed_locked_out"` to `OutcomeSubtype`; hold pending appointments whose owner is `waiting_at_threshold` outside `appt.location_id` through `appointment_end_dt` instead of expiring at `grace_minutes`; resolve past `end_dt` as `"missed_locked_out"` with `present_owner_char_ids = owner_char_ids`), and `appointment_outcome_effects.py` (add `"missed_locked_out"` to `_NO_SHOW_CONSEQUENCE_SUBTYPES` with unanswered-door memory & CARE impact).
  - Update `backend/app/engine/movement/masking.py` (`mask_movement_plan_for_player` & `mask_movement_events_for_player`) to strip/mask `blocked_target_location_id`, `waiting_at_threshold` reasons, and `knocked_at_threshold` endpoints across unrevealed `is_secret` edges.

---

## Stage 2: `/wait` `O(log N)` Binary-Search Clamping & Zone 4 `<threshold_visitors>` Awareness
- [x] **Zone 4 & Context Helpers (`backend/app/engine/context/threshold.py`, `assembler.py`, `zone4_ephemeral.py`):**
  - Build persistent `<threshold_visitors>` Zone 4 block listing all units currently `waiting_at_threshold` with `blocked_target_location_id == active_location.id` (who is outside, which exit/room they are at, and appointment/reason) on every turn—including `is_solo == True` turns—plus empty-room/silence cues when triggered.
  - Keep `zone4_ephemeral.py` (`<= 800` LOC) and `assembler.py` (`<= 834` LOC) within budgets by placing formatting in `context/threshold.py`.
- [x] **Deterministic `/wait` Clamping (`backend/app/engine/movement/threshold.py`, `turn_exec/context_setup.py`, `context_helpers.py`, `phase4_stream.py`):**
  - Implement `preview_wait_interruption` in `movement/threshold.py` over deep-copied `world_snapshot`, `parties`, and `character_states`: run 1 full-span dry run (`elapsed = locked_wait_minutes`), exit in `O(1)` if no *new* `arrived_at_player_location` or `knocked_at_threshold` targeting `active_location_id` fires, otherwise binary-search `lo = 1..hi` (`<= 16` iterations max) for the earliest integer minute `t >= 1` (ignoring pre-existing `t=0` waiting units unless a new arrival or appointment re-knock fires).
  - Call `preview_wait_interruption` in `context_setup.py` after `_load_branch_participants_and_location` + `_resolve_deterministic_wait`, clamp `ctx.locked_wait_minutes` (`>= 1`) and `ctx.locked_wait_target_timestamp`, inject the previewed knock/arrival cue into `effective_narrator_directive` and Zone 4 context, and guard any new `assemble_four_zone_messages` kwargs in `phase4_stream.py:_assemble_p4_messages` via `inspect.signature`.

---

## Stage 3: Pre-Phase-1 Proximity `@character`, Phase 1 Detection & `/knock` Backend Command
- [x] **Backend `/knock` Parsing (`backend/app/routers/campaign_routes/turn_exec/types.py`, `context_setup.py`, `phase1_to_3.py`):**
  - Parse `/knock [location] [message]` (mirroring `_SEARCH_SLASH_COMMANDS`) and honor `TurnSubmitRequest.threshold_target_location_id` when supplied, resolving against visible adjacent blocked exits (excluding undiscovered `is_secret` edges) and setting deterministic threshold overrides on `PreTurnAnalysis`.
- [x] **Pre-Phase-1 Proximity `@character` Promotion (`backend/app/routers/campaign_routes/turn_exec/context_setup.py`, `phase1_pre/threshold.py`, `mentions.py`, `bundled_activation.py`):**
  - Compute visible adjacent character IDs (stationary occupants across visible non-secret edges + `waiting_at_threshold` visitors targeting `active_location.id`) inside `context_setup.py` **before** `filter_eligible_mention_characters` and `decompose_user_message`.
  - Allow those adjacent character IDs through mention eligibility and `@Character:` parsing regardless of `world_settings.remote_comms_enabled` (and even when unmet under `!unlock_lore`), partitioning off-room `@mentioned` targets into `ctx.threshold_characters` vs `ctx.remote_comms_characters`.
- [x] **Phase 1 Threshold Detection (`backend/app/engine/phase1_pre/threshold.py`, `analysis.py`, `heuristics.py`):**
  - Keep `analysis.py` `<= 800` LOC by delegating candidate formatting, prose/heuristic resolution, and `threshold_target_character_ids` resolution (up to `MAX_THRESHOLD_TARGETS_PER_TURN = 3`, prioritizing `@mentioned` targets) to `phase1_pre/threshold.py`.

---

## Stage 4: Phase 3 `threshold` Cognition (`<door_decision>`) & Phase 4 Narration (Incl. `is_solo`)
- [x] **Prompt Templates & XML Parsing (`backend/app/prompts/defaults.py`, `backend/app/engine/cognition/xml_parser.py`):**
  - Parse and strip `<door_decision>` in `xml_parser.py` alongside `<travel_intent>` and `<party_invite_decision>`.
  - Add concise threshold cognition & Phase 4 narrator instructions in `defaults.py` (including `ignore_silent` non-leakage rules and empty locked room handling).
- [x] **Dedicated `threshold` Cognition (`backend/app/engine/cognition/threshold.py`, `context/threshold.py`, `cognition/runner.py`, `cognition/remote_comms.py`):**
  - Update `run_phase3_multi_cognition` (`cognition/runner.py:673`) to run when `present_characters`, `remote_comms_characters`, OR `threshold_characters` is non-empty (enabling empty-hallway `is_solo == True` knocking).
  - Assemble epistemically isolated prompt context per threshold NPC (`role="threshold"`), evaluating `resolve_actor_edge_access` on the reverse edge `(npc_loc -> active_loc)`: advertise all 5 `<door_decision>` choices when traversable, or inform the NPC they are locked in and clamp `<door_decision>` to `talk_through_door | ignore_silent` when `blocked`.
  - Provide deterministic heuristic/offline fallback in `cognition/threshold.py`.
- [x] **Phase 4 Narration (`backend/app/engine/phase4_prose.py`, `context/zone4_ephemeral.py`):**
  - Project resolved `<door_decision>` outcomes (including multi-occupant coordination, `ignore_silent` non-leakage, and empty-room silence) into both standard prose and `_build_offline_solo_prose` (`phase4_prose.py`) + `build_zone4_ephemeral_tail_frame`.

---

## Stage 5: Phase 5 Two-Hook Clerk Enforcement, Threshold Character Agents & `lore_scope.py` Witnessing
- [x] **Two-Hook Threshold Clerk Pipeline (`backend/app/engine/clerk/threshold.py`, `pipeline.py`, `stage0_dispatch.py`, `stage1_spatial.py`, `stage4_characters.py`, `spatial_access_mutations.py`, `stage4_movement_gossip.py`):**
  - Keep `stage0_dispatch.py` `<= 800` LOC by isolating helpers in `clerk/threshold.py`.
  - **Hook A (`apply_threshold_spatial_override_before_stage1`, before `resolve_spatial_transition` in `pipeline.py`):** When Phase 3 `<door_decision>` resolved to `admit_once` (or `unlock_door` with entry intent), set `world_delta.transition_type = "move_existing"` and `target_location_id = threshold_target_location_id` so Stages 1–4A execute natively with the true room.
  - **Hook B (`reconcile_threshold_post_turn`, after `apply_spatial_access_mutations` and before Stage 4B in `pipeline.py`):**
    - Apply `unlock_door` (`edge_block_overrides[dir_key] = False`), `step_out` (move deciding NPC to `ctx.new_location_id`), and `admit_waiting_npc` (`world_delta.admit_waiting_character_ids`, moving waiting visitor/party into `ctx.new_location_id` while keeping edge locked).
    - Clear `waiting_at_threshold` / `blocked_target_location_id`, set pending appointment `arrived_at`, and pass admitted/stepped-out unit IDs to Stage 4B skip sets so Stage 4B never double-moves or double-emits `arrived_at_player_location`.
- [x] **Threshold Character Agents, Indexing & `lore_scope.py` Witnessing (`clerk/threshold.py`, `stage0_dispatch.py`, `stage5_memories_events_indexing.py`, `context/lore_scope.py`):**
  - Dispatch Phase 5 character agents (`channel="threshold"`) for `ctx.threshold_characters` (suppressing `location_transition` overrides so Clerk agents never undo `<door_decision>`), reconcile CARE/mood/want/plan/memory shards/recaps, and include `ctx.threshold_characters` in `stage5_memories_events_indexing.py` `target_chars`.
  - Update `backend/app/engine/context/lore_scope.py` so turns with `character_id in pre_turn.threshold_target_character_ids` count as witnessed in future working memory & RAG recall (non-physical when separated by the door, physical when `admit_once` / `step_out` moved them into the active scene).

---

## Stage 6: Frontend `/knock`, Effective-Access Knock Quick-Action, Chat Badges & Mechanics Codex
- [x] **Types, Payloads & Chat Rendering (`frontend/src/types/{party,turn,character}.ts`, `turnSubmitPayload.ts`, `LiveStreamingTurnCard.tsx`, `TurnCard.tsx`):**
  - Mirror `"waiting_at_threshold"`, `blocked_target_location_id`, `"knocked_at_threshold"`, `door_decision`, and `"threshold"` role/channel in TypeScript types; forward optional `threshold_target_location_id` in `turnSubmitPayload.ts`.
  - Render `"Threshold"` badge/header in `LiveStreamingTurnCard.tsx`, and update `TurnCard.tsx` (`bubbleMentionOptions.allowRemote`) to include `(turn.pre_turn?.threshold_target_character_ids?.length ?? 0) > 0`.
- [x] **`/knock` Command & Composer Autocomplete (`slashCommands.ts`, `ChatComposer.tsx`, `movementHelpers.ts`):**
  - Register `"knock"` alphabetically between `"help"` and `"look"` in `SLASH_COMMANDS` with `hasBlockedAdjacentExit` availability context (keep `slashCommands.ts <= 800 LOC`).
  - Mirror `/travel`'s Stage-2 autocomplete pattern in `ChatComposer.tsx` over adjacent effectively blocked exits computed via `resolveActorEdgeAccess` (`frontend/src/utils/spatialAccessHelpers.ts`).
  - Update `movementHelpers.ts`, `RouteStopsTable.tsx`, and `ClerkChangesModalView.tsx` for `"waiting_at_threshold"` and `"knocked_at_threshold"`.
- [x] **Blocked-Exit Quick Action (`App.tsx`, `LiveInspector.tsx`, `InspectorLocationCard.tsx`):**
  - Wire optional `onKnockExit?: (locationName: string, locationId: string) => void` through `LiveInspector.tsx` into `InspectorLocationCard.tsx` (respecting `849` LOC ratchet), gating the **Knock** button strictly on `resolveActorEdgeAccess` reporting `"blocked"`.
- [x] **In-App Game Mechanics Codex (`frontend/src/components/world/mechanics/mechanicsCatalog.ts`):**
  - Import `getSlashCommandSpec("knock")` and document `/knock`, threshold knocking/answering, proximity-aware `@character`, `/wait` visitor interruption, and one-time admission vs. unlocking.

---

## Stage 7: Automated Tests & Full Verification Gate
- [x] **Backend Tests (`backend/tests/test_threshold_interactions.py`):**
  - Direction A: approach-to-threshold across appointments, routines, and manual routes; `knocked_at_threshold` emission & `<threshold_visitors>` persistence across turns (incl. `is_solo`); appointment hold through `linger_minutes` & `missed_locked_out` memory/CARE consequence; `O(log N)` binary-search `/wait` clamping (30-day span + `t=0` pre-existing visitor non-loop guard + `/retry-phase5` idempotency); `admit_waiting_npc` one-time admission vs `world_unblocked` without Stage 4B double-move.
  - Direction B: Phase 1 natural-prose detection; proximity-aware `@character` with `remote_comms_enabled=False` and unmet `!unlock_lore`; `/knock` command + `TurnSubmitRequest.threshold_target_location_id`; empty-hallway `is_solo` knocking + `phase4_stream.py` `inspect.signature` monkeypatch check; all 5 `<door_decision>` outcomes (`admit_once` native Stages 1–4A move, `unlock_door`, `step_out`, `talk_through_door`, `ignore_silent`); reverse-edge lock clamping on `Blocked Both Ways`; multi-occupant resolution; empty locked room handling; Phase 5 threshold character CARE/indexing and `lore_scope.py` witnessing.
  - Spoiler safety: undiscovered `is_secret=True` edges excluded from approach routing, `masking.py`, `/knock`, and `@character`; `MovementPlan._normalize_targets_and_state`, `pause_plan_in_party`, and `normalize_plan_after_archive` cleanup.
- [x] **Frontend Tests (`frontend/src/utils/__tests__/slashCommands.test.ts` + threshold UI test):**
  - `/knock` command registration, alphabetical ordering, `hasBlockedAdjacentExit`, and `ChatComposer` blocked-exit autocomplete; `waiting_at_threshold` & `knocked_at_threshold` rendering; `InspectorLocationCard` `onKnockExit` gated by `resolveActorEdgeAccess`; `LiveStreamingTurnCard` / `TurnCard` threshold badges.
- [x] **Full CI Verification Gate (inside `.worktrees/threshold-interactions`):**
  - Backend: `cd .worktrees/threshold-interactions/backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check && .venv/bin/pytest tests`
  - Frontend: `npm --prefix .worktrees/threshold-interactions/frontend run lint && (cd .worktrees/threshold-interactions/frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix .worktrees/threshold-interactions/frontend run mechanics:check && npm --prefix .worktrees/threshold-interactions/frontend run arch:check && npm --prefix .worktrees/threshold-interactions/frontend run css:audit && npm --prefix .worktrees/threshold-interactions/frontend run build && npm --prefix .worktrees/threshold-interactions/frontend test`
  - Code budgets & architecture docs:
    `.worktrees/threshold-interactions/backend/.venv/bin/python .worktrees/threshold-interactions/scripts/check_code_budgets.py --check`
    `.worktrees/threshold-interactions/backend/.venv/bin/python .worktrees/threshold-interactions/scripts/generate_arch_docs.py --check` (or regenerate + verify if module graph edges change in `tach.toml`).
- [x] **Planned `../cybercantina-wiki` Updates (applied at merge time, never on in-flight worktree):**
  - `Playing-Directing-and-Mechanics.md`: document `/knock`, knocking/answering locked doors, proximity-aware `@character`, `/wait` visitor interruption, and one-time threshold admission vs. unlocking.
  - `Live-Inspector-Map-and-Timeline.md`: document `Waiting at threshold` status cue, blocked-exit Knock quick-action, and `knocked_at_threshold` event notes.
  - `Architecture-Turn-Pipeline.md`: document the `threshold` cognition role and `<door_decision>` outcomes.
