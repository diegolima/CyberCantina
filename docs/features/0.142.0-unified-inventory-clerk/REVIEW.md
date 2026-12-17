---
feature: unified-inventory-clerk
target_version: 0.142.0
document_type: review
status: completed
last_updated: 2026-12-17
---

# Pre-Implementation Architectural Review
## Unified Step-2 Inventory Clerk & Item Persistence Hardening

---

## Traps, Edge Cases & Planned Mitigations

### 1. Code-Size Budgets & Mandatory Module Extraction (Verified LOC Baselines)
- **Trap:** Several files touched by this feature are already at or within single-digit lines of CI's `800 LOC` file limit (`scripts/check_code_budgets.py`):
  - `backend/app/engine/clerk/spatial_access_mutations.py`: **`799 / 800` LOC** (1 LOC headroom).
  - `backend/app/engine/clerk/stage0_dispatch.py`: **`795 / 800` LOC** (5 LOC headroom).
  - `backend/app/engine/clerk/item_transfers.py`: **`702 / 800` LOC** (98 LOC headroom).
  - `frontend/src/types/turn.ts`: **`800 / 800` LOC** (0 LOC headroom).
  - `frontend/src/components/inspector/agentChanges/ClerkChangesModalView.tsx`: **`717 / 800` LOC** (83 LOC headroom).
- **Mitigation:**
  - Extract `_hydrate_pov_player_state` and `settle_player_post_turn_state` out of `spatial_access_mutations.py` into `backend/app/engine/clerk/player_inventory.py` (`<= 300 LOC`), re-exporting `settle_player_post_turn_state` in `spatial_access_mutations.py` (and `stage5_memories_events_indexing.py`) for compatibility.
  - Keep `item_transfers.py` intact for legacy/test compatibility, and place all new Step-2 logic in two clean modules:
    - `backend/app/engine/clerk/inventory_clerk.py` (`<= 450 LOC`, functions `<= 120 LOC`): dual-gate trigger, prompt assembly, dynamic enum schema builder, LLM call + 1-shot validation retry, offline heuristic op fallback.
    - `backend/app/engine/clerk/inventory_reconcile.py` (`<= 450 LOC`, functions `<= 120 LOC`): sequential custody table, holder/item normalization, fuzzy duplicate detection, permanent/roll vetoes, NPC snapshot op application, `char_deltas` backfill, and CARE `seized_from_me_by` extraction.
  - Remove `visible_props_block`, `transferable_items_block`, and `prev_turn_block` from `stage0_dispatch.py`, shrinking it below `750 LOC` while calling `resolve_inventory_clerk_step2(ctx)` inside `_compute_world_delta`.
  - Define `PlayerInventoryDeltaFields` (and move `WorldPostTurnDelta` if needed) in `frontend/src/types/turnInventory.ts` (`<= 140 LOC`) and use `extends PlayerInventoryDeltaFields` on `PostTurnStateDelta` in `frontend/src/types/turn.ts` so `turn.ts` stays well below `800 LOC`.
  - Extract `frontend/src/components/inspector/agentChanges/ClerkInventoryChangesSection.tsx` so `ClerkChangesModalView.tsx` shrinks below `650 LOC`.

### 2. `tach` Layer Boundaries (`PlayerInventoryDelta` Schema Placement)
- **Trap:** `backend/app/db/repos/turns/post_clerk.py` (`app.db`) must accept `player_inventory_delta`, yet `backend/tach.toml` forbids `app.db` from importing `app.engine.clerk`. Defining `PlayerInventoryDelta` inside `clerk/player_inventory.py` would fail `tach check`.
- **Mitigation:** Define `PlayerInventoryDelta(BaseModel)` in `backend/app/schemas/turn/post_turn_world.py` and re-export it from `backend/app/schemas/turn/__init__.py` (Stage 1). Both `app.db` and `app.engine.clerk` already depend on `app.schemas`. Likewise, placing `inventory_clerk.py`, `inventory_reconcile.py`, and `player_inventory.py` under `app.engine.clerk` introduces zero new `tach.toml` dependencies.

### 3. Dynamic JSON Schema `enum`s, Nullable Unions & Provider Reality
- **Trap:**
  1. Emitting `"enum": []` (e.g. `prop_id` when `visible_room_props` is empty) or `"type": "string"` with `"enum": [..., null]` is invalid JSON Schema and breaks Ollama/llama.cpp GBNF compilation.
  2. Object-level `oneOf` discriminated unions frequently fail on 12B–32B local models; meanwhile Pydantic v2 fields with defaults are omitted from `required` unless `require_schema_properties()` is used.
  3. `backend/app/providers/openai_compat.py:331-332` sends `response_format: {"type": "json_object"}` (not strict `json_schema`), meaning cloud OpenAI-compat models do not enforce JSON Schema `enum` constraints grammatically on the first call.
- **Mitigation:**
  - Use a **single flat `InventoryOperationSpec` object** inside `InventoryClerkDelta` (no object-level `oneOf` unions), with `require_schema_properties()` and `$defs` inlined via `prepare_structured_json_schema`.
  - Compute dynamic constraints from live turn state:
    - `allowed_ops`: always includes `"acquire_new"`; add `"claim_prop"` iff `prop_ids` is non-empty; add `"transfer"`, `"drop"`, `"consume"` iff `non_perm_item_ids` is non-empty; add `"equip"`, `"unequip"` iff `all_held_item_ids` is non-empty.
    - Constrain `op` to `{"type": "string", "enum": allowed_ops}`.
    - Constrain `holder_id`, `from_holder_id`, `to_holder_id` to `{"anyOf": [{"type": "string", "enum": allowed_holders}, {"type": "null"}]}` (where `allowed_holders` always includes at least `["player"]`).
    - Constrain `item_id` to `{"anyOf": [{"type": "string", "enum": all_held_item_ids}, {"type": "null"}]}` when non-empty, or `{"type": "null"}` when empty.
    - Constrain `prop_id` to `{"anyOf": [{"type": "string", "enum": prop_ids}, {"type": "null"}]}` when non-empty, or `{"type": "null"}` when empty.
  - Because OpenAI-compat endpoints use `json_object`, rely on explicit roster IDs in the prompt, deterministic normalization + unique per-donor name fallback, and the 1-shot corrective retry for full cloud-provider parity.

### 4. Player / POV Hydration & Live-Merge Overwrite Bugs (`context_helpers.py`, `post_clerk.py`, `fog_of_war_updates.py`)
- **Trap:**
  1. `build_player_state_fallback` (`context_helpers.py:515-531`) and `_hydrate_pov_player_state` (`player_inventory.py`) check `use_pov_char = (persona_snapshot is None or is_non_persona_pov) ...`. On persona-POV campaigns lacking a `persona_turn_states` row on `parent_turn`, `use_pov_char` becomes `False` and resets inventory back to Turn 0 `persona_snapshot` instead of reading `parent_turn.character_states[eff_pov]`.
  2. `stage5_memories_events_indexing.py:524-526` passes `updated_persona_turn_state`, `claimed_player_items`, and `removed_player_item_ids` as `None` whenever `is_persona_pov` is `False`, rendering cast-POV live-merge dead code in `post_clerk.py:429-456`.
  3. On persona POV, `_ensure_pov_snapshot_in_updated` (`fog_of_war_updates.py:134-157`) places `persona_character_id` into `ctx.updated_states_by_char[pov_id]` (`extra_character_states`), causing `post_clerk.py:493` to skip `_sync_post_clerk_pov_location_and_persona_conn` mirroring and overwrite `character_states` via `_merge_live_clerk_state_items` (`base.py:362`), which drops any non-permanent live item added manually via UI.
  4. `_merge_live_clerk_persona_items` (`post_clerk.py:179-186`) runs `_with_clerk_links` to preserve `bind_item_key` `unlocks_links` mutations applied in Stage 4A.5 (`spatial_access_mutations.py`) onto already-held player items; replacing it naively with a raw delta merge would drop newly bound `unlocks_links`.
- **Mitigation:**
  - Fix both `build_player_state_fallback` and `_hydrate_pov_player_state` to check `parent_turn.character_states.get(eff_pov)` before falling back to Turn 0 `persona_snapshot`.
  - Pass `player_inventory_delta=ctx.player_inventory_delta` into `update_turn_post_clerk(...)` **unconditionally** (for both `is_persona_pov=True` and `is_persona_pov=False`).
  - Implement `_apply_live_player_item_delta(...)` in `post_clerk.py`: overlays `unlocks_links` from `ctx.current_player_state` (`_with_clerk_links` semantics) onto live items, filters `removed_item_ids` (preserving `"permanent"`), toggles `equipped_item_ids` / `unequipped_item_ids` between buckets, appends deduplicated `added_items` / `acquired_equipped_items`, and writes the merged result to **both** `persona_turn_states` (on persona POV) AND the active POV row in `character_states` (`turn_pov_id` on cast POV, or mirrored `persona_character_id` on persona POV), bypassing `_merge_live_clerk_state_items` for `turn_pov_id` while leaving all non-inventory columns (`discovered_state`, `physical_stance`, `bypass_blocked_links`, `care_state`) intact.

### 5. Stage Ordering, Parallel Dispatch, Stage 4A Double-Apply & CARE Coupling
- **Trap:**
  1. In parallel mode (`stage0_dispatch.py:737-778`), `_compute_world_delta` runs concurrently with Character Agents, and Major Event wakeups overwrite `ctx.char_deltas[cid]` afterward. Mutating `ctx.char_deltas` inside Stage 0 would race or be overwritten.
  2. `stage4_characters.py:190-208,363-367` runs `collect_relinquished_item_instances`, `apply_character_inventory_delta`, `apply_npc_validated_transfers`, and `materialize_location_drops_and_unclaimed_props(ctx, donor_pool)` from `ctx.char_deltas`. Backfilling `ctx.char_deltas` before Stage 4A without bypassing the legacy Stage 4A item path would double-apply items, re-mint `ItemInstance`s by name, and spawn duplicate room props.
  3. Solo turns (`scene_characters == []`) skip Stage 4A's `for ch in ctx.scene_characters:` loop; `resolved_end_locs` isn't ready until Stage 3; `bind_item_key` needs settled inventories in Stage 4A.5; `stage4_movement_gossip.py` must unlock whisper secrets even when `persona_snapshot is None`.
- **Mitigation (Exact Pipeline Order):**
  1. **Stage 0 (`stage0_dispatch.py`):** Run `await resolve_inventory_clerk_step2(ctx)` **inside `_compute_world_delta`** right after `resolve_spatial_improvisation_step2(ctx, w_delta)` and **before** `phase4_agent_complete` (zero dependency on `ctx.char_deltas`; keeps Clerk pill `"running"`; strictly 1 in-flight LLM call in sequential mode). Character Agents run `run_character_post_turn_agent` (`char_agent/agent.py`) passing `json_schema=build_local_character_agent_json_schema()` behind an `inspect.signature` guard.
  2. **Stage 2 (`stage2_clock_reveals_props.py`):** After Stage 0 completes all Character Agents and Major Event wakeups:
     - If `ctx.inventory_clerk_ran` is `True`, call `reconcile_inventory_clerk_into_context(ctx)` to validate operations sequentially against virtual custody, populate `validated_claimed_props`, `validated_item_transfers`, `pending_location_drops`, `whisper_secret_player_unlocks`, `seized_from_me_by_holder`, per-holder plans, and backfill `ctx.char_deltas` (including fast-pathed passive bystanders).
     - Else, preserve the legacy `_reconcile_claimed_props` + `reconcile_validated_item_transfers` path.
  3. **Stage 3 (`stage3_inventory_parties.py`):** Skip `detect_inventory_disputes` and `arbitrate_inventory_disputes_detailed` when `ctx.inventory_clerk_ran` is `True` (preserving `enforce_permanent_item_locks` and party/spatial resolution).
  4. **Stage 4A (`stage4_characters.py`):** When `ctx.inventory_clerk_ran` is `True`:
     - Bypass `collect_relinquished_item_instances`, `apply_character_inventory_delta`, and `apply_npc_validated_transfers`; call `apply_npc_inventory_clerk_ops(ctx, ch.id, prev_st.equipped, prev_st.inventory)` (ID-exact, preserving metadata).
     - Populate CARE's `seized_from_me_by` from `ctx.seized_from_me_by_holder.get(ch.id, ())` (`unwilling=True` transfers and contested-roll grabs).
     - Outside `for ch in ctx.scene_characters:`, call `materialize_location_drops_and_unclaimed_props(ctx, [])` so Solo turns materialize drops at `ctx.new_location_id` and NPC drops materialize at `ctx.resolved_end_locs`.
  5. **Stage 4A.5 (`player_inventory.py::settle_player_post_turn_state` → `spatial_access_mutations.py`):** Settle `"player"` ops (`transfer`, `claim_prop`, `drop`, `equip`, `unequip`, `consume`, `acquire_new`) and compute `ctx.player_inventory_delta` before `bind_item_key`.
  6. **Stage 4B (`stage4_movement_gossip.py`):** Apply whisper-only `is_secret=True` + donor `unlocked_persona_keys` unlock for both `NPC → player` transfers and whisper-only `player` `acquire_new` (outside `if ctx.persona_snapshot is not None:`).

### 6. Multi-Op Sequencing, Deterministic `acquire_new` IDs & `drop` Telemetry Parity
- **Trap:**
  - Same-turn compound ops (`transfer(item_1, npc -> player)` followed by `equip(item_1, player)`) fail if ops validate only against static pre-turn buckets; conflicting ops (`drop` + `consume` on the same `item_id`) must be blocked.
  - `acquire_new` with random UUIDs breaks `/retry-phase5` idempotency.
  - `op="drop"` that only populates `DroppedItemPropRecord` without `ResolvedItemTransfer(..., to_holder_id="location", spawned_prop_id=...)` breaks `ClerkChangesModalView`'s deduplication (`transferredPropIds`).
- **Mitigation:**
  - Validate `InventoryClerkDelta.operations` sequentially against a virtual custody table tracking each item's current holder and bucket (`equipped`/`inventory`), rejecting conflicting custody-ending ops on the same `item_id` while permitting `transfer -> equip` or `claim_prop(bucket="equipped")`.
  - Assign deterministic IDs for `acquire_new`: `f"item_{hashlib.sha256(f'{turn_id}:{holder_id}:{normalize_item_key(name)}'.encode()).hexdigest()[:10]}"`.
  - Route `op="drop"` through `PendingLocationDrop` so Stage 4A emits both `ResolvedItemTransfer(..., to_holder_id="location", spawned_prop_id=prop_id)` and `DroppedItemPropRecord`.

### 7. Safety-Net Precision, Near-Duplicate Matching & Offline Fallback Paths
- **Trap:**
  - Unconstrained action verbs (`"take"`, `"give"`) fire on idioms (`"take a breath"`, `"give a smile"`).
  - Overlapping regex quantifiers risk `py/polynomial-redos`.
  - When Step-1 World Clerk errored and fell back to `heuristic_world_post_turn_delta` (`used_live_llm == False`), invoking Step 2's LLM on a dead/offline provider would double-timeout.
- **Mitigation:**
  - Safety net uses **conjunctive** triggers: strong item-action verb + (tracked item/prop non-adjective token in message/prose/cognition OR grab/theft roll in `pre_turn.room_mechanics_rolls()`), using linear `\b...\b` word-boundary patterns only.
  - `items_near_duplicate(a, b)` strips `_ITEM_ARTICLES` and `_GENERIC_ITEM_ADJECTIVES` and requires exact normalized match or head-noun match + significant-token overlap.
  - When `used_live_llm == False` in `_compute_world_delta`, skip Step 2's LLM call and execute `heuristic_inventory_ops(ctx)` deterministically (or leave legacy fallback when `world_delta.item_transfers`/`claimed_props` is populated). When Step 1 succeeded (`used_live_llm == True`) and Step 2 fails, raise if `not settings.allow_offline_fallback`, else run `heuristic_inventory_ops(ctx)`.

### 8. Existing Test Suite Compatibility & Prompt Registry Completeness
- **Trap:**
  - Existing tests in `test_post_turn_item_transfers.py`, `test_spatial_access_core.py`, and `test_tracked_location_props.py` mock `llm_client.complete_structured` only for `WorldPostTurnDelta` + `CharacterAgentDelta` (raising `AssertionError` on `InventoryClerkDelta`) and pass `WorldPostTurnDelta(item_transfers=[...])` or `claimed_props=[...]`.
  - `test_post_turn_item_transfers.py:270-273,403-404` directly asserts Step-1 `item_transfers` schema/prompt presence, and `test_prompt_governance.py:539-574` tests `_attach_optional_prompt_kwargs`.
  - Prompt overrides require registration in `prompts/metadata.py`, `prompts/defaults.py` (`FACTORY_DEFAULT_PROMPTS`), `prompts/__init__.py`, `clerk/pipeline.py`, `stage0_dispatch.py::prepare_clerk_context`, and `phase5_dispatch.py::_attach_optional_prompt_kwargs` (covering both normal turns and `/retry-phase5`).
- **Mitigation:**
  - Add a **legacy-mock guard** in `should_run_inventory_clerk`: return `False` if `ctx.world_delta.item_transfers` or `ctx.world_delta.claimed_props` is already non-empty, keeping `test_spatial_access_core.py`, `test_tracked_location_props.py`, and `test_character_agents_and_arbitration.py` green without breaking mocked dispatchers.
  - Explicitly update `test_post_turn_item_transfers.py` (schema/prompt assertions + Step-2 `InventoryClerkDelta` assertions where testing live Clerk prompts) and `test_prompt_governance.py` (`_attach_optional_prompt_kwargs`) in Stage 5.
  - Wire `clerk_inventory_system` completely across all 6 prompt/dispatch touchpoints listed above.

### 9. Frontend Zero-Headroom `turn.ts` & `claimed_props` Display
- **Trap:** `frontend/src/types/turn.ts` is `800 / 800` LOC (0 headroom), and `ClerkChangesModalView.tsx` does not display `claimed_props` (`PropClaim` carries `prop_id` and `holder_id`, no `prop_name`).
- **Mitigation:** Place `PlayerInventoryDeltaFields` in `frontend/src/types/turnInventory.ts` (`extends` on `PostTurnStateDelta`), move `WorldPostTurnDelta` or `ArbitrationRulingRecord` cleanly if needed so `turn.ts < 785 LOC`, and resolve `claimed_props` display names in `ClerkInventoryChangesSection.tsx` from `bundle.active_location.props` + `turn.world_snapshot.spawned_props` (falling back to `prop_id`), grouping transfers/drops/claims cleanly alongside player self-actions (`Equipped`/`Unequipped`/`Obtained`/`Removed`/`Consumed`) without double-rendering transferred items.
