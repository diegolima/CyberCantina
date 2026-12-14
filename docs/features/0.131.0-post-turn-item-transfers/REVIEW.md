---
feature: post-turn-item-transfers
target_version: 0.131.0
document_type: review
status: completed
last_updated: 2026-12-14
---

# Pre-Implementation Architectural Review
## Post-Turn Item Transfers, Handouts & Room Drops

---

## Traps, Edge Cases & Planned Mitigations

### 1. `SpawnedLocationProp` ID Collision with `claimed_prop_ids` & `auto_spawned` Materialization Trap
- **Trap:**
  1. `resolve_effective_location_props` (`backend/app/db/repos/turns/props_and_hydration.py:120`) skips any `SpawnedLocationProp` whose `id` is already listed in `world_snapshot.claimed_prop_ids`. If a player or NPC previously picked up a room prop (`prop_abc123`), its `id` stays in `claimed_prop_ids` forever on that branch. Re-dropping that item using `item.id` (`prop_abc123`) as the `SpawnedLocationProp.id` would cause it to disappear immediately!
  2. `save_from_campaign_materialize.py:97` filters out `auto_spawned=True` props when materializing a campaign back to a world template.
  3. Using random `uuid4()` IDs for dropped props would duplicate the prop in `spawned_props` on `/retry-phase5`.
- **Mitigation:**
  - Generate a deterministic, collision-free prop ID in `item_transfers.py`:
    `f"prop_{hashlib.sha1(f'{turn_id}:{item.id}'.encode()).hexdigest()[:10]}"` (guaranteed distinct from `item.id` and prior `claimed_prop_ids`, and 100% idempotent on `/retry-phase5`).
  - Always construct dropped props with `is_hidden=False, auto_spawned=False`.
  - When updating `ctx.updated_world_snapshot.spawned_props`, deduplicate/upsert by `prop.id` (matching `_merge_spawned_props` in `props_and_hydration.py:147`).

### 2. Stage Ordering: `resolved_end_locs`, Solo Turns (`scene_characters == []`), Arbitration & No-Persona Unlocks
- **Trap:**
  1. `ctx.resolved_end_locs` (per-NPC end locations after `follow_player`, `move_to_neighbor`, and party reconciliation) is not computed until **Stage 3** (`stage3_inventory_parties.py`). Materializing `"location"` drops in Stage 2 would use stale starting locations.
  2. On **Solo turns** (`is_solo_turn=True`, `is_narrator_turn=False`, `scene_characters=[]`), Stage 4A's `for ch in ctx.scene_characters:` loop runs zero iterations. If `"location"` drop materialization lived inside that loop, `player → location` drops on Solo turns would silently never spawn props.
  3. `stage4_movement_gossip.py:628` gates `apply_turn_persona_state_and_gossip` under `if ctx.persona_snapshot is not None:`. On no-persona campaigns, `persona_turn_states` still exists and whisper-only `NPC → player` handouts can still occur, so putting the donor unlock inside that `if` would skip it.
  4. Same-turn `claimed_props` are picked up from the room directly to their recipient (`claimed_props.holder_id`) in Stage 2; `item_transfers` must validate strictly against pre-turn held inventories.
  5. Dormant bundled NPCs (`ctx.dormant_bundled_character_ids`) are included in `ctx.scene_characters` for spatial presence but fast-pathed without running agents; exposing them as valid transfer donors/recipients would leak transfers onto inactive cast members.
- **Mitigation (Exact Stage Order):**
  1. **Stage 0 (`stage0_dispatch.py`):** Exclude `ctx.dormant_bundled_character_ids` from `build_transferable_items_prompt_block`. Emit `"player"` items on Solo turns too (skip only on `ctx.is_narrator_turn` or `[Describe]`). Skip synthetic `__arrival__` rows when building `<previous_turn_context>`.
  2. **Stage 2 (`stage2_clock_reveals_props.py`):** Right after `_reconcile_claimed_props`, call `reconcile_validated_item_transfers(ctx)` (from `clerk/item_transfers.py`), skipping on `ctx.is_narrator_turn` or `ctx.is_static_describe`:
     - Validates `ctx.world_delta.item_transfers` against live pre-turn non-permanent inventories of `"player"` and active (non-dormant) `ctx.scene_characters`.
     - Strips matched item names/IDs from parallel `ctx.char_deltas` (`items_removed`, `items_obtained`, `items_equipped`) so Stage 3 sees zero false conflicts.
     - Populates `validated_item_transfers`, `transferred_out_ids_by_holder`, `transferred_in_items_by_holder`, and pending `"location"` drop specs on `ClerkTurnContext` (deferring `SpawnedLocationProp` location resolution to Stage 4A).
  3. **Stage 3 (`stage3_inventory_parties.py`):** Runs `enforce_permanent_item_locks` + `detect_inventory_disputes` + party/spatial location resolution (`ctx.resolved_end_locs`, `ctx.new_location_id`) on the already-cleaned `char_deltas`.
  4. **Stage 4A (`stage4_characters.py`):**
     - When `not ctx.is_narrator_turn`:
       - Inside `for ch in ctx.scene_characters:`: apply `char_deltas` (`items_consumed` removed cleanly without entering `donor_pool`), apply Clerk `transferred_out_ids_by_holder[ch.id]` removals (from `equipped` or `inventory`) and `transferred_in_items_by_holder[ch.id]` additions (to carried `inventory`), and append `claimed_props_by_holder[ch.id]`.
       - **Outside** the `scene_characters` loop (so Solo turns execute it too!): materialize BOTH pending `"location"` drops (`to_holder_id == "location"`, resolving `ctx.new_location_id` for `"player"` and `ctx.resolved_end_locs.get(donor_id, ctx.active_location.id)` for NPCs) AND remaining unclaimed NPC `donor_pool` items (from `items_removed`, excluding `items_consumed` and Clerk-transferred items) as visible `SpawnedLocationProp`s (`is_hidden=False`, `auto_spawned=False`), merging into `ctx.updated_world_snapshot.spawned_props` and setting `ResolvedItemTransfer.to_holder_name` / `spawned_prop_id` and `ctx.dropped_item_props`.
  5. **Stage 4B (`stage4_movement_gossip.py`):** Outside `if ctx.persona_snapshot is not None:`, for whisper-only `NPC → player` transfers (`is_secret=True`), grant `unlocked_persona_keys` + `PersonaKnowledgeProvenance` (`learned_from="player"`, `display_label=f"Item: {item.name}"[:200]`) to the donor NPC on `ctx.updated_states_by_char`.
  6. **Stage 5 (`stage5_memories_events_indexing.py`):** Apply `transferred_out_ids_by_holder["player"]` and `transferred_in_items_by_holder["player"]` + `claimed_player_items` onto `ctx.current_player_state`, write `item_transfers` + `dropped_item_props` into `PostTurnStateDelta`, include `items_consumed` in `inventory_removed`, and pass `added_player_items` + `removed_player_item_ids` to `update_turn_post_clerk`.

### 3. `items_consumed` Cross-Module Propagation & Facade Signature Preservation
- **Trap:** Adding `items_consumed` to `CharacterAgentDelta` affects multiple existing modules beyond `inventory.py`:
  1. `build_remote_character_agent_json_schema()` (`post_turn_deltas.py:552`, tested by `test_remote_comms_pipeline.py`) excludes inventory fields via `_REMOTE_AGENT_EXCLUDED_FIELDS`; forgetting `"items_consumed"` there leaks it into remote-comms schemas. Likewise `char_agent/remote_comms.py:213` and `clerk/remote_comms.py:185,248` zero out inventory fields on remote deltas.
  2. `enforce_permanent_item_locks` (`inventory.py:47`) and `detect_inventory_disputes` (`inventory.py:438`) inspect `items_removed`. Permanent items must also be protected from `items_consumed`, whereas `items_consumed` must **not** enter `donor_pool` (`collect_relinquished_item_instances`) or `detect_inventory_disputes`'s `rem_queries` (a consumed item is destroyed, not relinquished for another NPC to pick up).
  3. Offline Character Agent heuristics live in `backend/app/engine/char_agent/agent.py` (NOT `clerk/heuristics.py`), and `_extract_scoped_heuristic_inventory` is re-exported on `backend/app/engine/character_agent.py:76` and `backend/app/engine/char_agent/__init__.py:43` as a 4-tuple. Changing its return arity would break facade/test callers.
  4. `stage5_memories_events_indexing.py:507` populates `PostTurnStateDelta.inventory_removed` from `speaker_delta.items_removed`; omitting `speaker_delta.items_consumed` would hide consumed items from turn telemetry.
- **Mitigation:**
  - Add `"items_consumed"` to `_REMOTE_AGENT_EXCLUDED_FIELDS` and clear `"items_consumed": []` in `char_agent/remote_comms.py` and `clerk/remote_comms.py`.
  - Protect `"permanent"` items in `enforce_permanent_item_locks` against `items_consumed`; merge `delta.items_consumed` into `remove_queries` inside `apply_character_inventory_delta`; keep `collect_relinquished_item_instances` and `detect_inventory_disputes` scoped strictly to `items_removed`.
  - Preserve `_extract_scoped_heuristic_inventory`'s 4-tuple return signature in `char_agent/agent.py` and add a separate `_extract_scoped_heuristic_consumed_items(...)` helper invoked in `heuristic_character_agent_delta` (splitting consumed items out of `inv_rem` into `items_consumed`).
  - Include `speaker_delta.items_consumed` alongside `speaker_delta.items_removed` in `PostTurnStateDelta.inventory_removed`.

### 4. `persona_turn_states` Live-Merge & `/retry-phase5` Idempotency (`post_clerk.py`)
- **Trap:** `_merge_live_clerk_persona_items` (`backend/app/db/repos/turns/post_clerk.py:147-168`) currently only handles `claimed_player_items` additions. If a transfer removes an item from `"player"` (`player → NPC` or `player → location`), a live `persona_turn_states` row on `turn_id` would retain the removed item. If filtering runs *after* appending `added_player_items` or if duplicate keys are computed before removal, edge cases break.
- **Mitigation:**
  - Extend `_merge_live_clerk_persona_items` and `update_turn_post_clerk` with `removed_player_item_ids: set[str] | None = None` alongside `claimed_player_items` (acting as `added_player_items`).
  - When a live `persona_turn_states` row exists on `turn_id` and `claimed_player_items is not None` (or `removed_player_item_ids is not None`):
    1. **First** filter out items from `live_equipped` and `live_inventory` whose `id in removed_player_item_ids` (provided `"permanent"` is not in `it.flags`).
    2. **Then** compute `present_ids` / `present_keys` and append `added_player_items` not already present.
  - On `/retry-phase5`, filtering an already-removed ID is a no-op and deduplicating `added_player_items` prevents duplicates. Keep `removed_player_item_ids: set[str] | None = None` optional for backward compatibility with direct repo callers.

### 5. Two-Turn Disambiguation, `__arrival__` Turns & Prompt / Schema Discipline
- **Trap:**
  1. `prior_branch_turns[-1]` may be a synthetic `__arrival__` turn (`actor_id == "__arrival__"`) with empty `user_message`, hiding the real prior exchange.
  2. Injecting `<previous_turn_context>` without strict length caps and framing could cause a 12B local model to re-emit the previous turn's spatial move, scene flags, or item transfer.
  3. Pydantic v2 fields with defaults are omitted from JSON Schema `required` lists (`ItemTransferSpec`, `CharacterAgentDelta.items_consumed`, `WorldPostTurnDelta.item_transfers`).
- **Mitigation:**
  - In `build_previous_turn_disambiguation_block`, skip synthetic `t.actor_id == "__arrival__"` turns (matching `stage0_dispatch.py:436`) and pick the latest real prior turn with content. Truncate strictly (`user_message[:350]`, `raw_prose[:550]`) and label it read-only for pronoun/item disambiguation only.
  - Use `model_config = ConfigDict(json_schema_extra=require_schema_properties())` on `ItemTransferSpec` and verify `build_primary_world_clerk_json_schema()` and `CharacterAgentDelta.model_json_schema()` include `item_transfers` and `items_consumed` in `required`.
  - Keep the Transferable Held Items block compact (`id` + `name` only, non-permanent only, omitted when empty).

### 6. Failed d20 Grab / Unwilling Snatch Guard (`CanonicalOutcomeTier` & `room_mechanics_rolls`)
- **Trap:** `DiceRollResult` (`backend/app/schemas/turn/pre_turn.py:219`) uses `CanonicalOutcomeTier` (`"Critical Failure"`, `"Failure with Consequences"`, `"Simple Failure"`, `"Clean Success"`, `"Critical Success"`), `action_description`, and `skill_or_approach`—and campaign rolls live across `pre_turn.room_mechanics_rolls()` (not just a single field or `"failure"` string).
- **Mitigation:**
  - Prompt `DEFAULT_CLERK_POST_TURN_SYSTEM` explicitly warns against transferring items when a grab/theft check failed.
  - Deterministic validator in `item_transfers.py`: iterate `completed_turn.pre_turn.room_mechanics_rolls()`; if any roll has `outcome_tier in ("Critical Failure", "Failure with Consequences", "Simple Failure")` and either (`roll.character_id is None` / player roll with grab/steal/snatch/pickpocket/disarm keywords in `roll.action_description` or `roll.skill_or_approach`) or (`roll.character_id == donor_id` and `roll.check_role == "contested_reaction"`), while the donor NPC's parallel delta did **not** voluntarily remove the item (`items_removed`), reject the transfer into `"player"` and append an audit note to `ctx.arbitration_notes`.

### 7. Equipped-Item Transfers, Offline Heuristic Compatibility & Permanent Locks
- **Trap:**
  1. Stripping a transferred equipped item from `char_deltas.items_removed` without explicitly removing `transferred_out_ids_by_holder` from `equipped` would leave the item cloned on the donor.
  2. Existing tests (`test_tracked_location_props.py`, `test_two_step_clerk_improvisation.py`, `test_non_party_escort_movement.py`, `test_deterministic_wait.py`, `test_runtime_spatial_improvisation.py`) call `heuristic_world_post_turn_delta(...)` directly with the existing keyword signature.
  3. Running prose-regex transfer heuristics when the Clerk LLM returns `[]` causes false positives on multi-key inventories and offers.
- **Mitigation:**
  - Apply `transferred_out_ids_by_holder` removals across **both** `equipped` and `inventory` for NPCs (`_prepare_single_char_snapshot`) and `"player"` (`_update_player_post_turn_state` + `post_clerk.py`), placing received items in `inventory` and rejecting `"permanent"` items with an audit note.
  - Add new inputs (`current_player_state`, `persona_snapshot`, `prev_states_by_char`, `dormant_bundled_character_ids`) to `heuristic_world_post_turn_delta` strictly as optional keyword-only parameters defaulting to `None`, and keep deterministic transfer heuristics strictly in the LLM-error / offline fallback path.

### 8. Code-Size Budgets, Frontend Type Layering & Provisional Streaming Safety
- **Baseline Check:**
  - `backend/app/engine/clerk/stage0_dispatch.py`: `713 / 800` LOC (87 LOC headroom).
  - `backend/app/engine/char_agent/inventory.py`: `747 / 800` LOC (53 LOC headroom; `apply_character_inventory_delta` is ratcheted at `190` LOC).
  - `frontend/src/types/turn.ts`: `767 / 800` LOC (33 LOC headroom).
  - `backend/tach.toml`: `app.engine.clerk` already depends on `app.config`, `app.db`, `app.engine.character_agent`, `app.prompts`, `app.schemas`, `app.security`.
- **Mitigation:**
  - Isolate transfer roster formatting, `<previous_turn_context>` formatting, deterministic validation, `char_deltas` stripping, NPC transfer application, and orphan prop construction in `backend/app/engine/clerk/item_transfers.py` (`<= 400 LOC`, every function `<= 100 LOC`).
  - Keep `inventory.py::apply_character_inventory_delta` within its `190` LOC budget (merge `delta.items_consumed` via a small loop/helper).
  - Place `ItemTransferSpec`, `ItemTransferRecord`, and `DroppedItemPropRecord` in a new leaf module `frontend/src/types/turnInventory.ts` re-exported from `frontend/src/types/turn.ts` (keeping `turn.ts < 785 LOC`).
  - In `ClerkChangesModalView.tsx`, read `itemTransfers` and `droppedItemProps` strictly from reconciled `postTurn` (matching `arbitrationRulings` and `partyDelta`), never rendering unresolved raw `ItemTransferSpec` IDs from `provisional`.
