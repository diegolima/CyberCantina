---
feature: unified-inventory-clerk
target_version: 0.142.0
document_type: plan
status: completed
last_updated: 2026-12-17
---

# Implementation Plan — Unified Step-2 Inventory Clerk & Item Persistence Hardening

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/unified-inventory-clerk` (`feat/unified-inventory-clerk`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: `PlayerInventoryDelta` Contract & Player / POV Overwrite Bugfixes
*(Fix existing inventory overwrite and stale-snapshot hydration bugs first while keeping `tach check` clean.)*

- [x] Add `PlayerInventoryDelta` (`BaseModel`) to `backend/app/schemas/turn/post_turn_world.py` and re-export from `backend/app/schemas/turn/__init__.py` (`added_items`, `removed_item_ids`, `equipped_item_ids`, `unequipped_item_ids`, `acquired_equipped_items`), so both `app.db` and `app.engine.clerk` share the type with zero `tach.toml` violations.
- [x] Extract `backend/app/engine/clerk/player_inventory.py` (`<= 300 LOC`) from `backend/app/engine/clerk/spatial_access_mutations.py` (`799 / 800` LOC):
  - Move `_hydrate_pov_player_state` and `settle_player_post_turn_state` into `player_inventory.py`, re-exporting `settle_player_post_turn_state` on `spatial_access_mutations.py` for backward compatibility.
- [x] Fix persona-POV fallback hydration in `backend/app/routers/campaign_routes/turn_exec/context_helpers.py::build_player_state_fallback` and `player_inventory.py::_hydrate_pov_player_state`:
  - When `persona_turn_states` has no row for `turn_id`, check `parent_turn.character_states.get(eff_pov)` (even when `eff_pov == persona_character_id`) before falling back to Turn 0 `persona_snapshot`.
- [x] Unify delta-based live-merge persistence across `backend/app/db/repos/turns/post_clerk.py`, `backend/app/engine/clerk/stage5_memories_events_indexing.py`, and `backend/app/engine/clerk/fog_of_war_updates.py`:
  - Pass `player_inventory_delta=ctx.player_inventory_delta` into `update_turn_post_clerk(...)` **unconditionally** (for both `is_persona_pov == True` and `is_persona_pov == False`).
  - Implement `_apply_live_player_item_delta(...)` in `post_clerk.py`: overlay `unlocks_links` from `ctx.current_player_state` (`_with_clerk_links` / `bind_item_key` preservation) onto live items, filter `removed_item_ids` (protecting `"permanent"`), move `equipped_item_ids` / `unequipped_item_ids`, and append deduplicated `added_items` / `acquired_equipped_items`.
  - Apply `_apply_live_player_item_delta(...)` to **both** `persona_turn_states` (on persona POV) AND the active POV row in `character_states` (`turn_pov_id` on cast POV, or mirrored `persona_character_id` on persona POV), bypassing `_merge_live_clerk_state_items` for `turn_pov_id` while preserving all non-inventory columns (`discovered_state`, `physical_stance`, `bypass_blocked_links`, `care_state`) and keeping `/retry-phase5` idempotent.

---

## Stage 2: Backend Schemas & Complete Prompt Registry Wiring
*(Keep all `.py` files `<= 800 LOC`, functions `<= 150 LOC`, and verify JSON Schema `required` lists.)*

- [x] Update `backend/app/schemas/turn/post_turn_world.py`:
  - Add `InventoryOpKind`, `InventoryOperationSpec`, and `InventoryClerkDelta` (each with `ConfigDict(json_schema_extra=require_schema_properties())`).
  - Add `items_changed: bool = Field(default=False, ...)` to `WorldPostTurnDelta`.
  - Update `build_primary_world_clerk_json_schema()` to exclude `improvised_location`, `item_transfers`, and `claimed_props` from Step-1 World Clerk structured calls while keeping `items_changed` required.
- [x] Update `backend/app/schemas/turn/post_turn_deltas.py`:
  - Keep `items_equipped`, `items_unequipped`, `items_obtained`, `items_removed`, `items_consumed` on `CharacterAgentDelta` (`default_factory=list`) for backward compatibility and UI backfill.
  - Add `build_local_character_agent_json_schema()` omitting those 5 inventory fields for live Character State Agent LLM calls.
  - Add `player_items_equipped`, `player_items_unequipped`, `player_items_obtained`, `player_items_removed`, and `player_items_consumed` (`list[str]`, `default_factory=list`) onto `PostTurnStateDelta`.
- [x] Re-export `InventoryOpKind`, `InventoryOperationSpec`, `InventoryClerkDelta`, `PlayerInventoryDelta`, and `build_local_character_agent_json_schema` from `backend/app/schemas/turn/__init__.py`.
- [x] Update `backend/app/prompts/metadata.py`, `backend/app/prompts/defaults.py`, and `backend/app/prompts/__init__.py`:
  - Add `DEFAULT_CLERK_INVENTORY_SYSTEM`, register `PROMPT_KEY_CLERK_INVENTORY = "clerk_inventory_system"` (`scope="system"`, `category="simulation"`) in `SYSTEM_PROMPT_KEYS` / `SYSTEM_PROMPTS_METADATA` / `FACTORY_DEFAULT_PROMPTS`, and export from `app/prompts/__init__.py`.
  - Update `DEFAULT_CLERK_POST_TURN_SYSTEM` to replace `claimed_props` / `item_transfers` instructions with `items_changed` gating rules.
  - Update `DEFAULT_CHARACTER_POST_TURN_SYSTEM` to remove inventory output instructions (keeping read-only `Equipped / Worn` and `Carried Inventory` context lines in `char_agent/prompt_helpers.py` untouched for affect/want grounding).
  - Annotate `PROMPT_KEY_CLERK_ARBITRATION` metadata description as legacy/historical.

---

## Stage 3: Step-2 Inventory Clerk, Sequential Custody Reconciliation & Pipeline Wiring
*(Preserve `phase5_clerk.py`, `character_agent.py`, and `item_transfers.py` compatibility exports; keep `tach check` clean.)*

- [x] Upgrade `backend/app/engine/char_agent/matching.py`:
  - Add `items_near_duplicate(a, b)` using non-adjective head-noun + token-overlap matching (linear patterns only, ReDoS-safe) to catch paraphrased items like `"Ornate Silver Locket"` vs `"Tarnished Silver Locket"`.
- [x] Create `backend/app/engine/clerk/inventory_clerk.py` (`<= 450 LOC`, functions `<= 120 LOC`):
  - `should_run_inventory_clerk(ctx) -> bool`: skip on `ctx.is_narrator_turn`, `[Describe...]`, or when legacy `ctx.world_delta.item_transfers` / `ctx.world_delta.claimed_props` are already populated; otherwise run iff `ctx.world_delta.items_changed` OR conjunctive deterministic safety net fires (strong item-action verb + tracked item/prop non-adjective token in message/prose/cognition OR grab/theft mechanics roll).
  - `build_inventory_clerk_json_schema(...) -> dict[str, Any]`: inlined flat-object schema with dynamic non-empty `anyOf` nullable enums for `holder_id`, `from_holder_id`, `to_holder_id`, `item_id`, `prop_id`, and `op` (omitting impossible ops/empty enums; `{"type": "null"}` when item/prop lists are empty).
  - `build_inventory_clerk_prompt(ctx) -> str`: full non-dormant actor rosters (`id`, `name`, `[equipped|inventory]`, `[permanent]`), visible unclaimed room props, `<previous_turn_context>`, NPC `<cognition>` (`want` & `plan`), `room_mechanics_rolls()`, `User Message`, and `raw_prose`.
  - `heuristic_inventory_ops(ctx) -> InventoryClerkDelta`: consolidated offline/LLM-error fallback ops (invoked when Step 1 fell back to heuristics `used_live_llm == False` with no legacy transfers, OR when Step 2's LLM errors and `settings.allow_offline_fallback=True`).
  - `resolve_inventory_clerk_step2(ctx, *, used_live_llm: bool) -> None`: runs under `telemetry_phase_scope("phase5_clerk", "Inventory Clerk")` inside `_compute_world_delta`, performs validation/near-dup check, executes **at most 1** corrective `complete_structured` retry on invalid op or near-duplicate `acquire_new` (`distinct=False`), and propagates errors when `not settings.allow_offline_fallback`.
- [x] Create `backend/app/engine/clerk/inventory_reconcile.py` (`<= 450 LOC`, functions `<= 120 LOC`):
  - `reconcile_inventory_clerk_into_context(ctx) -> None`: validates `ctx.inventory_clerk_ops` sequentially against a virtual custody table (supporting compound same-turn ops like `transfer -> equip` and `claim_prop(bucket="equipped")` while rejecting conflicting custody-ending ops on the same `item_id`); normalizes `'user'`/`eff_pov`/persona name → `'player'` and NPC names/aliases → `char.id` with unique per-donor name fallback; enforces `"permanent"` custody locks (vetoing `transfer`/`drop`/`consume`, allowing same-holder `equip`/`unequip`); enforces failed grab/theft roll guards; assigns deterministic IDs `item_<sha256(turn_id:holder_id:normalize_item_key(name))[:10]>` for `acquire_new`; routes `op="drop"` to `PendingLocationDrop` (emitting both `ResolvedItemTransfer(..., to_holder_id="location")` and `DroppedItemPropRecord`); populates `seized_from_me_by_holder` (from `unwilling=True` and contested-roll grabs); tracks whisper-only secrecy unlocks (`NPC -> player` transfers + single-NPC whisper `acquire_new`); and backfills `ctx.char_deltas[cid]` inventory lists (including fast-pathed bystanders).
  - `apply_npc_inventory_clerk_ops(ctx, char_id, prev_equipped, prev_inventory)`: applies validated ops ID-exactly to NPC `ItemInstance` lists while preserving `id`/`note`/`flags`/`lore_id`/`unlocks_links`.
- [x] Wire prompt loading, Stage 0–5 orchestration, and `/retry-phase5` across:
  - `backend/app/engine/clerk/context.py`: add `inventory_prompt_template`, `inventory_clerk_ran`, `inventory_clerk_ops`, `seized_from_me_by_holder`, `player_inventory_delta`, per-holder equip/unequip/consume/acquire plans, and `player_items_*` telemetry lists.
  - `backend/app/engine/clerk/pipeline.py`: add optional `inventory_prompt_template: str | None = None` to `run_phase5_post_turn_clerk`.
  - `backend/app/routers/campaign_routes/turn_exec/phase5_dispatch.py`: add `("inventory_prompt_template", "clerk_inventory_system")` to `_attach_optional_prompt_kwargs` (wires both normal Phase 5 and `/retry-phase5`).
  - `backend/app/engine/clerk/stage0_dispatch.py`: load `clerk_inventory_system` override in `prepare_clerk_context`; remove prop/transfer/previous-turn prompt blocks from Step-1 `_build_world_clerk_prompts`; invoke `await resolve_inventory_clerk_step2(ctx, used_live_llm=used_live_llm)` inside `_compute_world_delta` before emitting `phase4_agent_complete`.
  - `backend/app/engine/char_agent/agent.py`: inspect `inspect.signature(llm_client.complete_structured)` in `run_character_post_turn_agent` and pass `json_schema=build_local_character_agent_json_schema()` when accepted.
  - `backend/app/engine/clerk/stage2_clock_reveals_props.py`: if `ctx.inventory_clerk_ran`, run `reconcile_inventory_clerk_into_context(ctx)` and derive `claimed_prop_ids` from `ctx.validated_claimed_props`; else run legacy `_reconcile_claimed_props` + `reconcile_validated_item_transfers`.
  - `backend/app/engine/clerk/stage3_inventory_parties.py`: skip `detect_inventory_disputes` / `arbitrate_inventory_disputes_detailed` when `ctx.inventory_clerk_ran` is `True`.
  - `backend/app/engine/clerk/stage4_characters.py`: when `ctx.inventory_clerk_ran` is `True`, bypass `collect_relinquished_item_instances`, `apply_character_inventory_delta`, and `apply_npc_validated_transfers`, call `apply_npc_inventory_clerk_ops(...)`, pass `ctx.seized_from_me_by_holder.get(ch.id, ())` into `MechanicalTurnSignals`, and call `materialize_location_drops_and_unclaimed_props(ctx, [])` outside the `scene_characters` loop.
  - `backend/app/engine/clerk/player_inventory.py`: apply all `"player"` ops (`transfer`, `claim_prop`, `drop`, `equip`, `unequip`, `consume`, `acquire_new`) and populate `ctx.player_inventory_delta` + `ctx.player_items_*` before `apply_spatial_access_mutations` (`bind_item_key`).
  - `backend/app/engine/clerk/stage4_movement_gossip.py`: preserve whisper-only `is_secret=True` + donor `unlocked_persona_keys` unlock for both `NPC → player` transfers and whisper-only `player` `acquire_new`.
  - `backend/app/engine/clerk/stage5_memories_events_indexing.py`: populate `PostTurnStateDelta.player_items_*`, `claimed_props`, `item_transfers`, `dropped_item_props`, and pass `player_inventory_delta=ctx.player_inventory_delta` unconditionally to `update_turn_post_clerk(...)`.

---

## Stage 4: Frontend Types, Clerk Inspector Modal & Mechanics Sync
*(Keep `frontend/src/types/turn.ts <= 800 LOC`, clean-room `tsc` passing, and `mechanics:check` passing.)*

- [x] Update `frontend/src/types/turnInventory.ts` and `frontend/src/types/turn.ts`:
  - Add `PlayerInventoryDeltaFields` (`player_items_equipped?`, `player_items_unequipped?`, `player_items_obtained?`, `player_items_removed?`, `player_items_consumed?`) in `turnInventory.ts` and `extends PlayerInventoryDeltaFields` on `PostTurnStateDelta` (moving `WorldPostTurnDelta` or `ArbitrationRulingRecord` cleanly if needed to keep `turn.ts <= 800 LOC`); add `items_changed?: boolean` onto `WorldPostTurnDelta`.
- [x] Extract `frontend/src/components/inspector/agentChanges/ClerkInventoryChangesSection.tsx` and update `ClerkChangesModalView.tsx`:
  - Render `item_transfers`, `extraDroppedProps`, `claimed_props` (resolving prop names via `bundle.active_location.props` + `turn.world_snapshot.spawned_props`, falling back to `prop_id`), and symmetric player self-changes (`Equipped`, `Unequipped`, `Obtained`, `Removed`, `Consumed`, avoiding duplicate rows for items already shown as transfers/claims) from reconciled `postTurn`, and include them in `hasAnyChanges`.
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` to document unified player & NPC inventory automation (`npm --prefix frontend run mechanics:check`).

---

## Stage 5: Verification Suite, Existing Test Updates, Architecture Docs & Planned Wiki Updates
- [x] Update existing tests affected by the Step-1/Step-2 split and prompt registry:
  - `backend/tests/test_post_turn_item_transfers.py`: update Step-1 schema/prompt assertions (`items_changed` in `build_primary_world_clerk_json_schema()["required"]`, transfer roster moved to Step-2 `InventoryClerkDelta` prompt) and update transfer tests to exercise Step-2 `InventoryClerkDelta` while verifying legacy-mock compatibility on `test_spatial_access_core.py` and `test_tracked_location_props.py`.
  - `backend/tests/test_prompt_governance.py`: include `clerk_inventory_system` / `inventory_prompt_template` in `_attach_optional_prompt_kwargs` and prompt registry assertions.
- [x] Add comprehensive backend tests in `backend/tests/test_unified_inventory_clerk.py`:
  - **Original bug repros:** cognition+prose handoff disambiguation (unacted cognition intent does NOT transfer; acted/offered transfer succeeds); near-duplicate `acquire_new` collision triggers 1-shot retry and converts to `transfer`/`claim_prop` (or confirms `distinct=True`); persona-POV missing `persona_turn_states` fallback reads `character_states[persona_character_id]` instead of resetting to Turn 0 `persona_snapshot`; cast-POV & mirrored `character_states` live-merge preserves concurrent manual UI edits and `bind_item_key` `unlocks_links`.
  - **Dynamic enum schema boundaries:** 0 items + 0 props, items + 0 props, 0 items + props, items + props (never emits `"enum": []` or invalid `null` inside `"type": "string"`; `build_local_character_agent_json_schema()` omits the 5 inventory fields; `run_character_post_turn_agent` safely handles narrow mocked `complete_structured` without `json_schema`).
  - **Dual-gate trigger, compound ops & Solo turns:** Step 2 skipped when `items_changed=False` and no safety-net cues; triggered when safety net fires despite `items_changed=False`; skipped on legacy mocks with pre-populated `item_transfers`/`claimed_props`; compound `transfer -> equip` works while conflicting `drop + consume` rejects; Solo turn `player` `equip`/`unequip`/`consume`/`acquire_new`/`drop` works end-to-end with deterministic IDs.
  - **Guards, prompt routing & CARE coupling:** `'user'`/`eff_pov`/alias normalization, unique per-donor name-to-ID fallback, `"permanent"` custody lock (`transfer`/`drop`/`consume` vetoed, same-holder `equip`/`unequip` allowed), failed grab roll veto, `unwilling=True` setting `seized_from_me_by` for CARE, `bind_item_key` seeing newly transferred/acquired keys, whisper-only secrecy unlock (transfers + `acquire_new`, persona & no-persona), `/retry-phase5` prompt forwarding & idempotency, and offline fallback (`used_live_llm=False` & Step-2 LLM error).
- [x] Add frontend Vitest assertions in `frontend/src/components/__tests__/` for `ClerkChangesModalView` / `ClerkInventoryChangesSection` rendering transfers, drops, resolved `claimed_props`, and player item changes.
- [x] Run full backend & frontend verification suite:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] **Planned `../cybercantina-wiki` Updates (applied & committed at merge time per `AGENTS.md`):**
  - `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: document symmetric player & NPC item automation (`equip`, `unequip`, `consume`, `acquire_new`, `transfer`, `claim_prop`, `drop`), uncontested offer rules, and `"permanent"` custody locks.
  - `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: document the Clerk Changes modal displaying unified item transfers, room drops, prop claims, and player inventory changes.
  - `../cybercantina-wiki/Prompt-Customization-and-Presets.md`: document the new `clerk_inventory_system` Admin System Prompt and note `clerk_arbitration_system` as legacy/historical.
  - `../cybercantina-wiki/Architecture-Turn-Pipeline.md`: document the conditional Step-2 structured Inventory Clerk with dynamic JSON Schema `enum`s and single-owner inventory reconciliation.
