---
feature: threshold-interactions
target_version: 0.137.0
document_type: review
status: completed
last_updated: 2026-12-15
---

# Pre-Implementation Architectural Review
## Bidirectional Threshold Interactions

---

## Traps, Edge Cases & Planned Mitigations

### 1. Code-Size Budget Hotspots (`<= 800` File LOC, `<= 150` Function LOC, Ratcheted Files)
- **Trap:** Several primary touchpoints sit right at the CI 800-LOC file cap or on `scripts/code_budget_baseline.json` ratchets:
  - `backend/app/engine/phase1_pre/analysis.py` (`799` LOC — only 1 line of headroom)
  - `backend/app/engine/movement/appointments.py` (`795` LOC)
  - `backend/app/engine/clerk/stage0_dispatch.py` (`792` LOC)
  - `backend/app/engine/context/zone4_ephemeral.py` (`789` LOC; `build_zone4_ephemeral_tail_frame` is ratcheted at `532` LOC)
  - `backend/app/engine/movement/advancement.py` (`780` LOC) and `plan_builder.py` (`780` LOC)
  - `backend/app/engine/context/prompt_blocks.py` (`779` LOC)
  - `backend/app/engine/clerk/spatial_access_mutations.py` (`755` LOC)
  - `backend/app/engine/cognition/runner.py` (ratcheted at `1043` LOC; `run_phase3_multi_cognition` at `339`)
  - `backend/app/engine/context/assembler.py` (`827` LOC, baseline `834`)
  - `frontend/src/utils/slashCommands.ts` (`786` LOC)
  - `frontend/src/utils/movementHelpers.ts` (ratcheted at `1027` LOC)
  - `frontend/src/components/inspector/InspectorLocationCard.tsx` (ratcheted at `849` LOC)
- **Mitigation:**
  - Isolate new domain logic into dedicated subpackage modules (`movement/threshold.py`, `phase1_pre/threshold.py`, `context/threshold.py`, `cognition/threshold.py`, `clerk/threshold.py`, and focused frontend helpers like `slashCommandsKnock.ts` / `InspectorThresholdActions.tsx`) so existing hotspot files receive only thin delegation hooks (or shrink by extracting helper blocks where needed).
  - Keep every new Python function `<= 150` LOC and verify with `backend/.venv/bin/python scripts/check_code_budgets.py --check`.

### 2. Strict Role & Channel Literals + Chat UI Rendering (`progress_and_episodes.py`, `LiveStreamingTurnCard.tsx`, `TurnCard.tsx`)
- **Trap:** `backend/app/schemas/turn/progress_and_episodes.py` restricts `CharacterSpotlightRole = Literal["primary_speaker", "co_present", "remote_comms"]` (line 16) and `Phase5RosterEntry.channel` / `Phase5ProgressEvent.channel` to `Literal["local", "remote_comms"]` (lines 64, 89). Emitting `role="threshold"` or `channel="threshold"` without updating these schemas raises Pydantic `ValidationError` mid-stream. On the frontend, `LiveStreamingTurnCard.tsx` only badges `remote_comms`, and `TurnCard.tsx:210-214` sets `bubbleMentionOptions.allowRemote` from `remote_comms_character_ids` or `remote_comms_enabled`, dropping `@Character` bubble formatting on threshold turns when `remote_comms_enabled === false`.
- **Mitigation:**
  - Add `"threshold"` to `CharacterSpotlightRole`, `Phase5RosterEntry.channel`, and `Phase5ProgressEvent.channel`, and mirror in `frontend/src/types/turn.ts`.
  - Update `LiveStreamingTurnCard.tsx` to render a distinct `Threshold` badge/label alongside `remote_comms`, and update `TurnCard.tsx` (`bubbleMentionOptions.allowRemote`) to include `(turn.pre_turn?.threshold_target_character_ids?.length ?? 0) > 0`.

### 3. Proximity `@character` Promotion Timing (`context_setup.py:715-738`, `mentions.py`, `bundled_activation.py:364`)
- **Trap:** `prepare_turn_context` (`context_setup.py:715-738`) executes `filter_eligible_mention_characters` and `decompose_user_message(..., allow_remote_mentions=remote_enabled)` **before Phase 1 runs**. When `remote_comms_enabled = False` (or when `!unlock_lore` excludes an unmet character from `eligible_mention_chars`), `@Elena: "Open up"` is discarded into plain `public_lines` before Phase 1 or Phase 3 ever sees `remote_whispers`.
- **Mitigation:**
  - Compute visible adjacent character IDs (stationary occupants across visible non-secret edges from `active_location` + `waiting_at_threshold` visitors targeting `active_location.id`) inside `context_setup.py` via a helper in `phase1_pre/threshold.py` (or `bundled_activation.py` / `mentions.py`).
  - Include these adjacent character IDs in mention eligibility and pass `allow_remote_mentions=remote_enabled or bool(adjacent_char_ids)` (or scoped adjacent allow-list) to `decompose_user_message`, then partition off-room `@mentioned` targets immediately into `ctx.threshold_characters` vs `ctx.remote_comms_characters` (gating only `remote_comms_characters` on `remote_enabled`).

### 4. Phase 5 Threshold Character Agents, CARE, Vector Indexing & `lore_scope.py` Witnessing
- **Trap:** If `threshold` characters only run Phase 3 cognition and skip Phase 5 character agents / indexing / witnessing:
  1. Their CARE state, `mood_label`, `active_want`, `active_plan`, and memory shards never update after a threshold conversation.
  2. `stage5_memories_events_indexing.py` only indexes `ctx.scene_characters + ctx.remote_comms_characters`, missing `threshold` participants.
  3. `lore_scope.py` (`did_character_witness_turn_physically` / `was_character_present_on_turn`) only checks `character_states`, `remote_comms_character_ids`, and `active_location_id`, so future turns drop the threshold conversation from that character's working memory and RAG recall.
- **Mitigation:**
  - Persist `threshold_target_character_ids` on `PreTurnAnalysis` (`TurnNodeRecord.pre_turn`).
  - Dispatch Phase 5 character agents (`channel="threshold"`) in `clerk/threshold.py` + `stage0_dispatch.py` (mirroring `clerk/remote_comms.py`, suppressing `location_transition` overrides so Clerk character agents never revert `<door_decision>`), reconcile CARE/shards/recaps, and include `ctx.threshold_characters` in `stage5_memories_events_indexing.py` `target_chars`.
  - Update `backend/app/engine/context/lore_scope.py` so turns carrying `character_id in pre_turn.threshold_target_character_ids` count as witnessed (non-physical when separated by the door; physical when `admit_once` / `step_out` moved them into the active scene).

### 5. Appointment Pass 2 `miss_dt` (`grace_minutes`) vs `linger_minutes` & `OutcomeSubtype` (`appointment_lifecycle.py`, `appointment_outcome_effects.py`)
- **Trap:** `appointment_lifecycle.py:445-470` fails pending appointments past `appointment_miss_dt` (`grace_minutes`) with `subtype="missed_no_arrival"`. Because `_build_outcome` (`line 123`) sets `present_owner_char_ids = ()` for `"missed_no_arrival"` and `_NO_SHOW_CONSEQUENCE_SUBTYPES` (`appointment_outcome_effects.py:23-32`) omits it, an NPC waiting right outside a locked door would expire prematurely at `grace_minutes` with zero memory shards and zero CARE impact.
- **Mitigation:**
  - Add `"missed_locked_out"` to `OutcomeSubtype` (`appointment_lifecycle.py`) and `_NO_SHOW_CONSEQUENCE_SUBTYPES` (`appointment_outcome_effects.py`) — verified zero SQLite migration needed (`campaign_appointment_history.outcome_subtype` in `schema.sql:725` is unconstrained `TEXT`).
  - When a pending appointment unit is `waiting_at_threshold` with `blocked_target_location_id == appt.location_id` (having reached staging node `u` before `miss_dt`), hold it pending through `appointment_end_dt` (`scheduled_arrival_at + linger_minutes`).
  - If still locked out past `end_dt`, emit `appointment_missed` with `subtype="missed_locked_out"`, populate `present_owner_char_ids = owner_char_ids`, and emit an explicit unanswered-door memory shard and CARE consequence event in `appointment_outcome_effects.py`.

### 6. `O(log N)` Binary-Search `/wait` Clamping Purity & `/retry-phase5` Idempotency
- **Trap:**
  1. Minute-by-minute stepping across up to `MAX_TURN_ELAPSED_MINUTES_SANITY` (`43,200` minutes = 30 days) in `context_setup.py` would hang requests for seconds/minutes.
  2. Running `advance_all_offscreen_movements_with_appointments` directly on live `ctx` state inside `context_setup.py` would mutate `parties` and `character_states` in place before Phase 4/5 runs.
  3. If an NPC is *already* `waiting_at_threshold` at `t=0` when `/wait` begins, naively clamping on waiting status would produce a `0m` loop.
- **Mitigation:**
  - Deep-copy `world_snapshot`, `parties`, and `character_states` inside `preview_wait_interruption` (`movement/threshold.py`, called after `_load_branch_participants_and_location` in `context_setup.py` where `ctx.world`, `ctx.active_parties`, and `ctx.parent_turn.character_states` are already loaded).
  - Run **one** full-span dry run (`elapsed = locked_wait_minutes`). If no *new* `arrived_at_player_location` or `knocked_at_threshold` targeting `active_location_id` occurs, return `None` in `O(1)`.
  - Otherwise binary-search `lo = 1, hi = locked_wait_minutes` (`<= 16` iterations max) for the smallest integer minute `t >= 1` emitting that new event, ignoring pre-existing `t=0` `waiting_at_threshold` state unless a new arrival or appointment-window re-knock fires at `t >= 1`.
  - Because `context_setup.py` writes the clamped `locked_wait_minutes` into `pre_turn.locked_elapsed_minutes` before Phase 4/5 persists the turn, `/retry-phase5` replays Phase 5 from `prior_branch_turns[-1]` identically.

### 7. Empty-Hallway (`is_solo == True`) Knocking Path & `phase4_stream.py` Monkeypatch Guards
- **Trap:**
  1. `run_phase3_multi_cognition` (`cognition/runner.py:673`) currently early-returns `{}` when `not context.present_characters and not remote_chars`. Knocking on a locked office while alone in a hallway (`is_solo == True`) would skip Phase 3 completely.
  2. `phase4_prose.py:210` (`if is_solo or character is None ...: return _build_offline_solo_prose(...)`) and `zone4_ephemeral.py` solo paths must also surface threshold cognitions, `<door_decision>`, and `<threshold_visitors>`.
  3. Existing unit tests monkeypatch `assemble_four_zone_messages` with fixed signatures; passing new unguarded kwargs from `phase4_stream.py:31-100` (`_assemble_p4_messages`) causes `TypeError`.
- **Mitigation:**
  - Update `cognition/runner.py:673` to `not context.present_characters and not remote_chars and not threshold_chars`.
  - Pass threshold cognitions and resolved `<door_decision>` cues into `_build_offline_solo_prose` (`phase4_prose.py`) and `build_zone4_ephemeral_tail_frame` (`zone4_ephemeral.py`).
  - Guard every new `assemble_four_zone_messages` kwarg (`threshold_characters`, `threshold_visitors_cue`, etc.) in `phase4_stream.py:_assemble_p4_messages` via `inspect.signature`, matching lines 89–99.

### 8. Phase 5 Clerk Two-Hook Stage Ordering & Double-Movement Trap (`clerk/pipeline.py`)
- **Trap:** Running `admit_once` only before Stage 4B leaves Stage 1 (`resolve_spatial_transition`), Stage 2 (`visited_location_ids`), Stage 3 (`parties`), and Stage 4A (`reconcile_character_states_with_care`) operating on the old hallway location, causing player-party companions to stay behind and `active_location_id` to mismatch. Conversely, letting Stage 4B run after `step_out` or `admit_waiting_npc` without clearing `waiting_at_threshold` / marking appointment arrival causes Stage 4B to double-move the NPC or emit duplicate `arrived_at_player_location` events.
- **Mitigation:**
  - Split `clerk/threshold.py` into **two explicit hooks** in `clerk/pipeline.py`:
    1. **Hook A (`apply_threshold_spatial_override_before_stage1`, before `resolve_spatial_transition`):** When Phase 3 `<door_decision>` resolved to `admit_once` (or `unlock_door` with entry intent), deterministically set `world_delta.transition_type = "move_existing"` and `world_delta.target_location_id = threshold_target_location_id` so Stages 1–4A run natively with the destination room.
    2. **Hook B (`reconcile_threshold_post_turn`, right after `apply_spatial_access_mutations` and before Stage 4B):** Apply `unlock_door` (`edge_block_overrides`), `step_out` (move NPC to `ctx.new_location_id`), `admit_waiting_npc` (`world_delta.admit_waiting_character_ids`), clear `waiting_at_threshold` / `blocked_target_location_id`, set pending appointment `arrived_at`, add admitted/stepped-out units to Stage 4B skip sets (`skip_party_ids` / `skip_character_ids`), and reconcile threshold character CARE/memory snapshots.

### 9. `tach.toml` Layer Boundaries & `MovementPlan` Lifecycle Hygiene
- **Trap:**
  - `app.engine.cognition` in `backend/tach.toml` omits `app.engine.spatial_access`.
  - Leaving `blocked_target_location_id` populated after a plan pauses in a party (`pause_plan_in_party`), clears targets (`_normalize_targets_and_state`), or archives an appointment (`normalize_plan_after_archive` in `appointment_trace.py:454`) creates zombie `"waiting_at_threshold"` plans.
- **Mitigation:**
  - Add `"app.engine.spatial_access"` to `app.engine.cognition` in `backend/tach.toml` and verify `.venv/bin/tach check`.
  - Normalize/clear `blocked_target_location_id = None` in `MovementPlan._normalize_targets_and_state`, `pause_plan_in_party`, and `normalize_plan_after_archive` (`appointment_trace.py:454`).

### 10. Spoiler Masking Across `is_secret` Edges (`masking.py`, Phase 1 & `/knock`)
- **Trap:** Approach-to-threshold, `/knock` autocomplete, or proximity `@character` promotion could leak secret rooms or NPCs inside undiscovered `is_secret=True` rooms when `!unlock_lore`.
- **Mitigation:**
  - Restrict approach-to-threshold, Phase 1 threshold candidates, `/knock` autocomplete, and proximity `@character` promotion strictly to visible (`not edge.is_secret` or revealed) edges.
  - Update `mask_movement_plan_for_player` and `mask_movement_events_for_player` (`backend/app/engine/movement/masking.py`) to mask `blocked_target_location_id`, `waiting_at_threshold` `status_reason`, and `knocked_at_threshold` endpoints whenever either endpoint is outside `non_secret_reachable_ids` or connected only via an unrevealed `is_secret=True` edge.

### 11. Pydantic v2 Local LLM JSON Grammar & Reverse-Lock Clamping
- **Trap:** Default-valued Pydantic fields drop from JSON Schema `required` lists, and small Phase 3 models inside a `Blocked Both Ways` room (without a key) may still emit `unlock_door` or `admit_once`.
- **Mitigation:**
  - Add `"threshold_target_location_id"` to `_PRE_TURN_LLM_REQUIRED_KEYS` (`pre_turn.py`) and `"admit_waiting_character_ids"` to `WorldPostTurnDelta` (preserving `require_schema_properties()`).
  - Add a fuzzy `@field_validator("door_decision", mode="before")` on `CognitionBlock` (`runtime.py`) and deterministically clamp `admit_once` / `unlock_door` / `step_out` to `talk_through_door` (or `ignore_silent` on refusal) whenever `resolve_actor_edge_access` reports `traversable == False` on the reverse edge `(npc_loc -> active_loc)`.

### 12. Frontend Callback Plumbing, Effective-Access Gating & `/knock` Autocomplete Architecture
- **Trap:**
  1. `InspectorLocationCardProps` currently has no turn-submission callback (`onKnockExit`), and checking raw `nb.is_blocked` would show **Knock** on doors the player already unlocked on this branch or holds the key for.
  2. `slashCommands.ts` Stage-2 autocomplete (`findStage2Items`) is hardcoded to `/party` subcommands, whereas `/travel` resolves dynamic destinations inside `ChatComposer.tsx`.
  3. Submitting `/knock <ambiguous name>` without `threshold_target_location_id` on `TurnSubmitRequest` risks ambiguous matching or swipe drift, and `slashCommands.test.ts` asserts exact alphabetical `SLASH_COMMANDS` ordering.
- **Mitigation:**
  - Wire optional `onKnockExit?: (locationName: string, locationId: string) => void` from `App.tsx` / `useCampaignTurnActions.ts` → `LiveInspector.tsx` → `InspectorLocationCard.tsx`, gating the **Knock** button on effective `"blocked"` status via `resolveActorEdgeAccess` (`frontend/src/utils/spatialAccessHelpers.ts`).
  - Mirror `/travel`'s Stage-2 autocomplete pattern in `ChatComposer.tsx` (using `travelBundle` + `spatialAccessHelpers.ts` for effectively blocked adjacent exits) and add `hasBlockedAdjacentExit` to `SlashCommandAvailabilityContext`.
  - Add optional `threshold_target_location_id?: string | null` to `TurnSubmitRequest` and `frontend/src/utils/turnSubmitPayload.ts`, and insert `"knock"` alphabetically between `"help"` and `"look"` in `SLASH_COMMANDS` (updating `slashCommands.test.ts`).
