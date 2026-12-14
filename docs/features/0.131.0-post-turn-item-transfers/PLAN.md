---
feature: post-turn-item-transfers
target_version: 0.131.0
document_type: plan
status: completed
last_updated: 2026-12-14
---

# Implementation Plan — Post-Turn Item Transfers, Handouts & Room Drops

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/post-turn-item-transfers` (`feat/post-turn-item-transfers`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Schemas & Prompt Templates
*(Keep all `.py` files `<= 800 LOC`, every function `<= 150 LOC`, and verify JSON Schema `required` lists include new fields.)*

- [x] Update `backend/app/schemas/turn/post_turn_world.py`:
  - Add `ItemTransferSpec` (`item_id`, `from_holder_id`, `to_holder_id`) with `ConfigDict(json_schema_extra=require_schema_properties())`.
  - Add `ResolvedItemTransfer` (`item_id`, `item_name`, `from_holder_id`, `from_holder_name`, `to_holder_id`, `to_holder_name`, `spawned_prop_id: str | None = None`).
  - Add `DroppedItemPropRecord` (`prop_id`, `item_id`, `item_name`, `from_character_id`, `from_character_name`, `location_id`, `location_name`).
  - Add `item_transfers: list[ItemTransferSpec] = Field(default_factory=list, ...)` to `WorldPostTurnDelta`.
- [x] Update `backend/app/schemas/turn/post_turn_deltas.py`:
  - Add `items_consumed: list[str] = Field(default_factory=list, ...)` to `CharacterAgentDelta` (included in `require_schema_properties`, and added to `_REMOTE_AGENT_EXCLUDED_FIELDS` so `build_remote_character_agent_json_schema()` omits it).
  - Add `item_transfers: list[ResolvedItemTransfer] = Field(default_factory=list)` and `dropped_item_props: list[DroppedItemPropRecord] = Field(default_factory=list)` to `PostTurnStateDelta`.
- [x] Re-export `ItemTransferSpec`, `ResolvedItemTransfer`, and `DroppedItemPropRecord` from `backend/app/schemas/turn/__init__.py`.
- [x] Update `backend/app/prompts/defaults.py`:
  - Update `DEFAULT_CLERK_POST_TURN_SYSTEM`: document `item_transfers` (exact `item_id` from Transferable Held Items, valid holders `'player'` / active co-present `character_id` / `'location'`, immediate transfer on uncontested offers/handoffs, exclusions for refusals/promises/inspections/failed grabs, and read-only `<previous_turn_context>` disambiguation).
  - Update `DEFAULT_CHARACTER_POST_TURN_SYSTEM`: clarify `items_consumed` (eaten, drunk, burned, expended, destroyed) vs. `items_removed` (dropped, set down, discarded, handed over).

---

## Stage 2: Dedicated Transfer Module & Clerk Pipeline Wiring
*(Keep `stage0_dispatch.py <= 800 LOC`, `char_agent/inventory.py <= 800 LOC` and its ratcheted functions within baseline, and `tach check` clean.)*

- [x] Create `backend/app/engine/clerk/item_transfers.py` (`<= 400 LOC`, functions `<= 100 LOC`):
  - `build_transferable_items_prompt_block(...)`: compact non-permanent item roster (`id` + `name` from `equipped` + `inventory`) for `"player"` and active `scene_characters` (excluding `dormant_bundled_character_ids`; omitted on narrator or `[Describe]` turns, and kept enabled on Solo turns for `player → location` drops).
  - `build_previous_turn_disambiguation_block(...)`: truncated read-only `<previous_turn_context>` from the latest real non-`__arrival__` turn in `prior_branch_turns` (omitted on turn 0).
  - `reconcile_validated_item_transfers(ctx)`:
    - Skips when `ctx.is_narrator_turn` or `ctx.is_static_describe`; validates strictly against pre-turn held non-permanent inventories of `"player"` and non-dormant `ctx.scene_characters` (excluding `ctx.dormant_bundled_character_ids`).
    - Rejects self-transfers, unknown/dormant holders, `"location"` as `from_holder_id`, unknown `item_id`, `"permanent"` items (audit note), and duplicate `item_id` transfers in one turn.
    - Guards against failed grab/theft rolls via `completed_turn.pre_turn.room_mechanics_rolls()` (`outcome_tier in ("Critical Failure", "Failure with Consequences", "Simple Failure")` on player grab/steal/pickpocket/disarm `action_description`/`skill_or_approach` or donor `contested_reaction` when donor didn't voluntarily relinquish the item).
    - Strips matched items from parallel `ctx.char_deltas` (`items_removed`, `items_obtained`, `items_equipped`) prior to Stage 3 dispute detection.
    - Populates `ctx.validated_item_transfers`, `ctx.transferred_out_ids_by_holder`, `ctx.transferred_in_items_by_holder`, and `ctx.pending_location_drops` (deferring location resolution until after Stage 3 computes `ctx.resolved_end_locs` and `ctx.new_location_id`).
  - `apply_npc_validated_transfers(...)`: removes `transferred_out_ids` from NPC `equipped`/`inventory` and appends `transferred_in_items` to NPC carried `inventory`.
  - `materialize_location_drops_and_unclaimed_props(ctx, unclaimed_donated)`:
    - Runs outside the `for ch in ctx.scene_characters:` loop so Solo-turn `player → location` drops also execute.
    - Materializes BOTH `ctx.pending_location_drops` (`to_holder_id == "location"`, resolving `ctx.new_location_id` for `"player"` and `ctx.resolved_end_locs.get(donor_id, ctx.active_location.id)` for NPCs) AND unclaimed non-permanent NPC `donor_pool` items (from `items_removed`, excluding `items_consumed` and Clerk-transferred items) into visible `SpawnedLocationProp`s (`prop_<sha1(turn_id:item.id)[:10]>`, `is_hidden=False`, `auto_spawned=False`), preserving `name`, `note`, `flags`, `lore_id`.
    - Deduplicates/merges into `ctx.updated_world_snapshot.spawned_props`, fills `ResolvedItemTransfer.to_holder_name` / `spawned_prop_id`, and populates `ctx.dropped_item_props`.
  - `extract_heuristic_item_transfers(...)`: LLM-error / offline fallback helper (only invoked from `clerk/heuristics.py` when Clerk LLM fails, respecting `dormant_bundled_character_ids` and failed-roll guards).
- [x] Update `backend/app/engine/clerk/context.py`:
  - Add typed fields on `ClerkTurnContext` for `validated_item_transfers`, `transferred_out_ids_by_holder`, `transferred_in_items_by_holder`, `pending_location_drops`, and `dropped_item_props`.
- [x] Update `backend/app/engine/clerk/stage0_dispatch.py`:
  - Append `build_transferable_items_prompt_block` and `build_previous_turn_disambiguation_block` in `_build_world_clerk_prompts`.
  - Pass `current_player_state`, `persona_snapshot`, `prev_states_by_char`, and `dormant_bundled_character_ids` into `heuristic_world_post_turn_delta` in the Clerk LLM-failure fallback path.
- [x] Update `backend/app/engine/clerk/heuristics.py`:
  - Add optional keyword-only args (`current_player_state=None`, `persona_snapshot=None`, `prev_states_by_char=None`, `dormant_bundled_character_ids=None`) to `heuristic_world_post_turn_delta` (preserving full backward compatibility with existing test callers) and populate `item_transfers` via `extract_heuristic_item_transfers`.
- [x] Update `backend/app/engine/char_agent/agent.py`, `backend/app/engine/char_agent/remote_comms.py`, `backend/app/engine/clerk/remote_comms.py`, and `backend/app/engine/char_agent/inventory.py`:
  - In `char_agent/agent.py`: preserve `_extract_scoped_heuristic_inventory`'s 4-tuple return signature (re-exported on `character_agent.py` and `char_agent/__init__.py`); add `_extract_scoped_heuristic_consumed_items(...)` invoked from `heuristic_character_agent_delta` to split consumed items out of `inv_rem` into `items_consumed`.
  - In `char_agent/remote_comms.py` (`_lock_remote_delta`) and `clerk/remote_comms.py` (lines 182 & 245): clear `"items_consumed": []`.
  - In `char_agent/inventory.py`:
    - Update `enforce_permanent_item_locks` to veto/audit `"permanent"` items in `items_consumed` too.
    - Keep `items_consumed` excluded from `collect_relinquished_item_instances` and `detect_inventory_disputes` `rem_queries`.
    - Merge `delta.items_consumed` into `remove_queries` in `apply_character_inventory_delta` without exceeding its `190 LOC` ratchet.
- [x] Update `backend/app/engine/clerk/stage2_clock_reveals_props.py`:
  - Invoke `reconcile_validated_item_transfers(ctx)` after `_reconcile_claimed_props`.
- [x] Update `backend/app/engine/clerk/stage4_characters.py`:
  - Inside `not ctx.is_narrator_turn`: apply `apply_npc_validated_transfers` inside `_prepare_single_char_snapshot`, and call `materialize_location_drops_and_unclaimed_props(ctx, donor_pool)` **outside** the `for ch in ctx.scene_characters:` loop.
- [x] Update `backend/app/engine/clerk/stage4_movement_gossip.py`:
  - **Outside** `if ctx.persona_snapshot is not None:` (so no-persona campaigns work too), on whisper-only `NPC → player` transfers (`is_secret=True`), grant `unlocked_persona_keys` + `PersonaKnowledgeProvenance` (`learned_from="player"`, `display_label=f"Item: {item.name}"[:200]`) to the donor NPC on `ctx.updated_states_by_char`.
- [x] Update `backend/app/engine/clerk/stage5_memories_events_indexing.py`:
  - Update `_update_player_post_turn_state` to remove `transferred_out_ids_by_holder["player"]` (non-permanent) from `equipped` + `inventory`, append `transferred_in_items_by_holder["player"]` + `claimed_player_items` to `inventory`, and return `(added_player_items, removed_player_item_ids)`.
  - Include `speaker_delta.items_consumed` alongside `speaker_delta.items_removed` in `PostTurnStateDelta.inventory_removed`, and populate `item_transfers=ctx.validated_item_transfers` and `dropped_item_props=ctx.dropped_item_props`.
  - Pass `claimed_player_items=added_player_items` and `removed_player_item_ids=removed_player_item_ids` to `ctx.repo.update_turn_post_clerk(...)`.

---

## Stage 3: Repository Live-Merge Persistence
- [x] Update `backend/app/db/repos/turns/post_clerk.py`:
  - Add `removed_player_item_ids: set[str] | None = None` to `_merge_live_clerk_persona_items`, `_upsert_post_clerk_persona_and_characters_conn`, and `update_turn_post_clerk`.
  - When a live `persona_turn_states` row exists and `claimed_player_items is not None` or `removed_player_item_ids is not None`:
    1. **First** filter out non-permanent items whose `id in removed_player_item_ids` from both `live_equipped` and `live_inventory`.
    2. **Then** compute `present_ids` / `present_keys` and append non-duplicate `claimed_player_items`.
    3. Stay strictly idempotent across `/retry-phase5` while preserving concurrent manual edits.

---

## Stage 4: Frontend Types, Clerk Changes Modal & Mechanics Catalog Check
*(Keep `frontend/src/types/turn.ts <= 800 LOC`, clean-room `tsc` passing, and `mechanics:check` passing.)*

- [x] Create leaf module `frontend/src/types/turnInventory.ts` (`ItemTransferSpec`, `ItemTransferRecord`, `DroppedItemPropRecord`) and re-export from `frontend/src/types/turn.ts`:
  - Add `items_consumed?: string[]` to `CharacterAgentDelta`, `item_transfers?: ItemTransferSpec[]` on `WorldPostTurnDelta`, and `item_transfers?: ItemTransferRecord[]`, `dropped_item_props?: DroppedItemPropRecord[]` on `PostTurnStateDelta`.
- [x] Update `frontend/src/components/inspector/agentChanges/ClerkChangesModalView.tsx`:
  - Render **Item Transfers** (`from_holder_name → to_holder_name: item_name`) and **Dropped Room Props** (`item_name` → `location_name` from `from_character_name`) cards strictly from reconciled `postTurn` (never provisional raw IDs).
  - Include `itemTransfers.length > 0 || droppedItemProps.length > 0` in `hasAnyChanges`.
- [x] Inspect `frontend/src/components/world/mechanics/mechanicsCatalog.ts`:
  - Update the Props / Inventory mechanics note if needed to reflect automatic NPC ↔ Player handouts and room drops (`npm --prefix frontend run mechanics:check`).

---

## Stage 5: Verification Suite, Architecture Docs & Planned Wiki Updates
- [x] Add comprehensive backend tests in `backend/tests/test_post_turn_item_transfers.py`:
  - NPC → Player uncontested offer/handoff (including Veronika multi-key disambiguation like St. Jude's Turn 2).
  - Player → NPC handout / return transfer (cross-turn `<previous_turn_context>` disambiguation skipping `__arrival__` turns).
  - NPC → NPC ID-exact transfer via Clerk `item_transfers` (stripping parallel `char_deltas` without false arbitration disputes).
  - Player → `"location"` (including Solo turn with `scene_characters=[]`) and NPC → `"location"` drops spawning visible `SpawnedLocationProp`s at resolved end locations.
  - Unclaimed NPC `items_removed` → room prop spawn vs `items_consumed` → no prop spawn (plus `build_remote_character_agent_json_schema()` excluding `items_consumed` and `enforce_permanent_item_locks` blocking `items_consumed` on permanent items).
  - Re-dropping a previously claimed prop generates a fresh non-colliding `prop_*` ID visible in `resolve_effective_location_props` and idempotent on `/retry-phase5`.
  - `"permanent"` item lock rejection + `CanonicalOutcomeTier` failed d20 grab roll guard (audit notes emitted) + dormant bundled NPC exclusion.
  - Whisper-only `NPC → player` transfer sets `is_secret=True` + unlocks `item.id` on donor NPC only (bystander isolation), verified on both persona-backed and no-persona campaigns.
  - `post_clerk.py` authoritative live-merge with both `added_player_items` and `removed_player_item_ids` + `/retry-phase5` idempotency.
  - Deterministic heuristic fallback triggers ONLY on Clerk LLM error (never overrides a valid `[]` Clerk response).
- [x] Add frontend Vitest assertions in `frontend/src/components/__tests__/` for `ClerkChangesModalView` rendering `item_transfers` and `dropped_item_props`.
- [x] Run full backend & frontend verification suite:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

### Planned `../cybercantina-wiki` Updates (Deferred to Merge Time)
- `Playing-Directing-and-Mechanics.md`: Document automatic NPC ↔ Player handouts (including uncontested offers and next-turn returns), tracked-item-only transfers, whisper secrecy behavior, and dropped items becoming room props.
- `Live-Inspector-Map-and-Timeline.md`: Document the new **Item Transfers** and **Dropped Room Props** entries in the Turn's **Global World Clerk** changes modal.
- `Architecture-Turn-Pipeline.md` & `Architecture-Context-Memory-and-State.md`: Document Phase 5 `WorldPostTurnDelta.item_transfers`, `CharacterAgentDelta.items_consumed`, deterministic validation/Clerk precedence, and unclaimed `items_removed` prop spawning.
