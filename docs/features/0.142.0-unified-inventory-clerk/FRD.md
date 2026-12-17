---
feature: unified-inventory-clerk
target_version: 0.142.0
document_type: frd
status: completed
last_updated: 2026-12-17
---

# Feature Requirements Document (FRD)
## Unified Step-2 Inventory Clerk & Item Persistence Hardening

**Status:** Completed (`target_version: 0.142.0`)

---

## 1. Problem Statement & Root Causes

Despite `v0.131.0` (`post-turn-item-transfers`), item state tracking across Phase 5 still suffers from four recurring user-visible bugs caused by split-brain ownership, context gaps, silent drops, and asymmetric persistence merges:

1. **Missed Transfers When Prose & Cognition Show Intent:**
   - The Global World Clerk (`WorldPostTurnDelta` in `backend/app/schemas/turn/post_turn_world.py`) must resolve 18+ world fields in one pass and **never sees NPC `<cognition>`** (only Character State Agents receive `char_cog` via `backend/app/engine/char_agent/prompt_helpers.py`).
   - In the same `world_user_prompt` (`backend/app/engine/clerk/stage0_dispatch.py`), `Visible Portable Props` lists the player using `eff_pov` character ID while `Transferable Held Items` (`backend/app/engine/clerk/item_transfers.py`) requires `'player'`. `reconcile_validated_item_transfers` performs **no** `'user'` / `eff_pov` / character-name normalization and **no** unique per-donor item-name fallback, silently `continue`-ing and dropping valid transfers without logging.
   - If the NPC's Character Agent removes the item while the World Clerk misses the transfer, `materialize_location_drops_and_unclaimed_props` spawns the item onto the floor as a room prop instead of delivering it to the recipient.
2. **Near-Duplicate Item Creation & Split-Brain Parallel Writers:**
   - The World Clerk (`item_transfers` + `claimed_props`) and parallel Character State Agents (`items_equipped`, `items_unequipped`, `items_obtained`, `items_removed`, `items_consumed` as free-text strings with **no `item_id`s**) run concurrently in Stage 0 (`stage0_dispatch.py`).
   - If a Character Agent paraphrases `"Ornate Silver Locket"` as `"Tarnished Silver Locket"`, `item_names_match_word_bounded` (`backend/app/engine/char_agent/matching.py`) requires a strict token subset, returning `False`. This defeats `_strip_transfer_from_char_deltas`, `_consume_donated_instance`, and `detect_inventory_disputes`, minting a duplicate `ItemInstance` alongside the original.
3. **Player Inventory Overwrites & Lost Edits:**
   - `build_player_state_fallback` (`backend/app/routers/campaign_routes/turn_exec/context_helpers.py`) and `_hydrate_pov_player_state` (`backend/app/engine/clerk/spatial_access_mutations.py`) check `use_pov_char = (persona_snapshot is None or is_non_persona_pov) ...`, causing persona-POV campaigns without a `persona_turn_states` row on `parent_turn` to reset back to Turn 0 `persona_snapshot` instead of reading `parent_turn.character_states[persona_character_id]`.
   - In `stage5_memories_events_indexing.py`, `update_turn_post_clerk` receives `updated_persona_turn_state`, `claimed_player_items`, and `removed_player_item_ids` only when `is_persona_pov` is `True` (making cast-POV live-merge dead code in `post_clerk.py`). Meanwhile, `_ensure_pov_snapshot_in_updated` (`backend/app/engine/clerk/fog_of_war_updates.py`) copies `current_player_state` onto `ctx.updated_states_by_char[pov_id]`, so `_upsert_single_post_clerk_character_state_conn` (`backend/app/db/repos/turns/post_clerk.py`) merges it via `_merge_live_clerk_state_items` (`backend/app/db/repos/base.py`), which **drops any non-permanent live item** not in the Clerk's snapshot—wiping concurrent manual UI edits on both non-persona POV and mirrored `character_states` rows.
4. **Operation Asymmetry Between Player and NPCs:**
   - `WorldPostTurnDelta` can transfer existing tracked items or claim room props for `"player"`, but has no mechanism to `equip`, `unequip`, `consume`, or `acquire_new` improvised items for the player during turns.

---

## 2. Goals & Non-Goals

### Goals
- **G1 — Single-Owner Step-2 Structured Inventory Clerk (`clerk/inventory_clerk.py`):**
  - Consolidate **all** scene item mutations for `"player"` and active (non-dormant) co-present NPCs into a single conditional Step-2 `complete_structured` pass (modeled on `spatial_improviser.py` Step 2) that runs identically across all providers (Ollama, llama.cpp, OpenRouter/OpenAI, WebGPU, AI Horde) without native tool-calling loops or dual fallback architectures.
  - Remove inventory instructions and inventory fields from live Character State Agent prompts (`DEFAULT_CHARACTER_POST_TURN_SYSTEM`) and JSON schemas (`build_local_character_agent_json_schema()`), keeping the 5 fields on `CharacterAgentDelta` defaulted to `[]` for historical turns and UI backfill.
  - Retire live Tier-2 inventory dispute arbitration (`arbitrate_inventory_disputes_detailed` / `clerk_arbitration_system`) when Inventory Clerk owns the turn while preserving CARE's `seized_from_me_by` mechanical signal via `unwilling: bool` on `transfer` operations plus contested-roll checks.
- **G2 — Dual-Gated Trigger & Legacy/Offline Guards:**
  - Remove `Transferable Held Items`, `Visible Portable Props`, `item_transfers`, and `claimed_props` from the primary World Clerk prompt and `build_primary_world_clerk_json_schema()`, replacing them with a single boolean `items_changed: bool` field.
  - Keep `Spatial Access Candidates` (`Trackable Key/Pass Item IDs`) in Step 1 strictly when adjacent blocked/overridden links exist so `bind_item_key` continues resolving against settled Stage 4A inventories.
  - Trigger Step 2 on non-narrator, non-`[Describe]` turns (including Solo turns) whenever Step 1 used a live LLM (`used_live_llm == True`), no legacy `world_delta.item_transfers`/`claimed_props` were injected by legacy mocks, AND **either**:
    1. World Clerk emits `items_changed == True`, **OR**
    2. A conservative deterministic safety-net detector matches strong item-action cues in user message, prose, or `<cognition>` **conjunctively** with a tracked item/prop name (non-adjective token) or a grab/theft mechanics roll in `pre_turn.room_mechanics_rolls()` (avoiding false triggers on idioms like `"take a breath"` or `"give a smile"`).
  - When Step 1 itself fell back to offline heuristics (`used_live_llm == False`), skip the live Step-2 LLM call and populate operations deterministically via `heuristic_inventory_ops(ctx)` (zero extra LLM timeouts). When Step 1 succeeded (`used_live_llm == True`) and Step 2's LLM call errors, raise if `not settings.allow_offline_fallback` (propagating to `phase4_agent_error`), else fall back to `heuristic_inventory_ops(ctx)`.
- **G3 — Symmetric Atomic Operation Schema (`InventoryOperationSpec`) & Dynamic JSON Schema `enum`s:**
  - Define a flat `InventoryOperationSpec` object (no object-level `oneOf` discriminated unions) inside `InventoryClerkDelta(operations: list[InventoryOperationSpec])` so every local GBNF/Ollama/llama.cpp and cloud structured decoder works reliably:
    - `transfer`: `item_id`, `from_holder_id`, `to_holder_id`, `unwilling: bool = False` (`"player"` ↔ active co-present NPC, or NPC ↔ NPC; lands in recipient's `inventory`; removes from whichever donor bucket held it).
    - `claim_prop`: `prop_id`, `holder_id`, `bucket: Literal["inventory", "equipped"] = "inventory"` (claims visible unclaimed room prop).
    - `drop`: `item_id`, `holder_id` (removes non-permanent item from `equipped`/`inventory` and spawns a visible `SpawnedLocationProp` at resolved end location using deterministic `prop_<sha256(turn_id:item_id)[:10]>`, emitting both `ResolvedItemTransfer(..., to_holder_id="location", spawned_prop_id=...)` and `DroppedItemPropRecord`).
    - `equip`: `item_id`, `holder_id` (moves held item from `inventory` → `equipped`, preserving `id`, `note`, `flags`, `lore_id`, `unlocks_links`).
    - `unequip`: `item_id`, `holder_id` (moves held item from `equipped` → `inventory`).
    - `consume`: `item_id`, `holder_id` (destroys/expends non-permanent item from `equipped`/`inventory`; never spawns a room prop).
    - `acquire_new`: `holder_id`, `name`, `bucket: Literal["inventory", "equipped"] = "inventory"`, `note: str = ""`, `distinct: bool = False` — supported symmetrically for **both** `"player"` and active co-present NPCs when prose introduces a genuinely new physical object not already tracked in any actor's inventory or room props, assigned deterministic ID `item_<sha256(turn_id:holder_id:normalize_item_key(name))[:10]>` for `/retry-phase5` idempotency.
  - Dynamically constrain `op`, `holder_id`, `from_holder_id`, `to_holder_id`, `item_id`, and `prop_id` in the per-turn JSON Schema using valid Pydantic-compatible nullable `anyOf` enums (`{"anyOf": [{"type": "string", "enum": [...]}, {"type": "null"}]}` when non-empty; `{"type": "null"}` when empty—never emitting `"enum": []` or mixing `null` into `"type": "string"`). Note that OpenAI-compat endpoints use `response_format: {"type": "json_object"}` rather than strict schema enforcement, so prompt clarity + normalization + 1-shot retry ensure parity across cloud models.
- **G4 — Rich Focused Context, Compound Sequencing & Cognition-vs-Prose Authority:**
  - Step 2 receives: complete non-dormant item rosters (`id`, `name`, `[equipped|inventory]`, `[permanent]` tag) for `"player"` and active `scene_characters`, visible unclaimed `LocationProp`s, truncated read-only `<previous_turn_context>` (skipping `__arrival__` and `__fast_travel__`), **NPC `<cognition>` (`want` and `plan`)**, `pre_turn.room_mechanics_rolls()`, `User Message`, and `raw_prose`.
  - **Prose Authority Rule:** Use `<cognition>` strictly to disambiguate *which* item or recipient was meant; Narrative Prose governs whether custody changed. Emit transfers on enacted physical handoffs and uncontested voluntary offers in prose—never on unacted private intent, conditional future promises, same-turn explicit refusals, brief show-and-pocket inspections, or failed grab/theft d20 rolls.
  - **Sequential Multi-Op Custody Tracking:** Validate and apply `operations` in list order against an in-memory virtual custody map so valid compound sequences in one turn (e.g., `transfer(item_1, npc -> player)` followed by `equip(item_1, player)`) succeed, while conflicting custody-ending ops (`drop` + `consume`, or double `transfer`) on the same `item_id` are rejected cleanly.
- **G5 — Safe Normalization, Near-Duplicate Guard & 1-Shot Validation Retry:**
  - Normalize `'user'`, `eff_pov`, persona name → `'player'`, and NPC names/aliases → `char.id`; fall back to unique per-donor item-name lookup when an item name appears in `item_id` (logging rejected ops explicitly instead of silent drops).
  - `"permanent"` items cannot leave or be destroyed via `transfer`, `drop`, or `consume` (vetoed with an audit note), while same-holder `equip`/`unequip` remains allowed.
  - Failed grab/theft d20 roll guard blocks unwilling `NPC → player` transfers and logs an audit note.
  - Upgrade fuzzy item matching beyond strict token subsets (`items_near_duplicate`: head-noun + non-adjective token overlap) to detect near-duplicates against co-present actors and room props.
  - **At most 1 conditional validation retry:** If any emitted op fails validation (unknown/mismatched holder or item ID, permanent veto) OR an `acquire_new` (`distinct=False`) closely matches an existing non-permanent scene item or room prop, run **one** corrective `complete_structured` call quoting the exact rejection reasons / matched candidates so the model can convert it to `transfer`/`claim_prop`, fix IDs, or confirm `distinct=True`. Never loop more than once.
- **G6 — Unified Delta-Based Player & POV Persistence (Fixes Overwrites):**
  - Fix `build_player_state_fallback` (`context_helpers.py`) and `_hydrate_pov_player_state` (`player_inventory.py`) so persona POV checks `parent_turn.character_states[eff_pov]` before falling back to Turn 0 `persona_snapshot`.
  - Define `PlayerInventoryDelta` in `backend/app/schemas/turn/post_turn_world.py` (cleanly imported by both `app.db` and `app.engine.clerk` per `tach.toml`), pass `player_inventory_delta=ctx.player_inventory_delta` into `update_turn_post_clerk(...)` **unconditionally** (for both persona POV and cast-character POV), and apply `_apply_live_player_item_delta(...)` (preserving `_with_clerk_links` `bind_item_key` overlays) identically to **both** `persona_turn_states` (on persona POV) AND the active POV row in `character_states` (bypassing `_merge_live_clerk_state_items` for `turn_pov_id` while preserving non-inventory columns).
  - Preserve whisper-only `NPC → player` secrecy (`is_secret=True`, donor `unlocked_persona_keys` + `PersonaKnowledgeProvenance` even on no-persona campaigns, bystander isolation), including whisper-only `acquire_new` items when whispered to a single NPC.
- **G7 — UI Visibility, Telemetry, Prompt Registry & Offline Fallback:**
  - Execute Step 2 inside `_compute_world_delta` under the existing World Clerk progress chip (before `phase4_agent_complete` for `"clerk"`), emitting `telemetry_phase_scope("phase5_clerk", "Inventory Clerk")`.
  - Register `PROMPT_KEY_CLERK_INVENTORY = "clerk_inventory_system"` (`scope="system"`, `category="simulation"`) across `prompts/metadata.py`, `prompts/defaults.py`, `prompts/__init__.py`, `clerk/pipeline.py`, `stage0_dispatch.py::prepare_clerk_context`, and `phase5_dispatch.py::_attach_optional_prompt_kwargs` (covering both normal Phase 5 and `/retry-phase5`), and mark `clerk_arbitration_system` as legacy/historical.
  - Run `reconcile_inventory_clerk_into_context(ctx)` in Stage 2 (after all Stage 0 Character Agents and Major Event wakeups finish), setting `ctx.inventory_clerk_ran = True` and backfilling `ctx.char_deltas[cid]` inventory lists for UI/telemetry while Stage 3/4A bypass legacy `char_deltas` item processing when `ctx.inventory_clerk_ran` is `True`.
  - Add `player_items_equipped`, `player_items_unequipped`, `player_items_obtained`, `player_items_removed`, and `player_items_consumed` onto `PostTurnStateDelta` and render all reconciled world/player item mutations cleanly in `ClerkChangesModalView.tsx` (via extracted `ClerkInventoryChangesSection.tsx`).

### Non-Goals
- **NG1:** No native LLM tool-calling loops (`complete_with_tools`) in Phase 5.
- **NG2:** No SQLite schema migrations (`post_turn_json`, `persona_turn_states`, `character_states`, and `spawned_props_json` already hold all required state).
- **NG3:** No changes to GM Talk (`Neuromancer`) tools or manual Codex Inventory CRUD buttons.
- **NG4:** Remote-comms and threshold characters remain excluded from physical scene inventory operations.

---

## 3. Functional Requirements

### FR-1: Schemas & Prompts (`post_turn_world.py`, `post_turn_deltas.py`, `defaults.py`, `metadata.py`, `prompts/__init__.py`)
- **`backend/app/schemas/turn/post_turn_world.py`:**
  - Add `InventoryOpKind = Literal["transfer", "claim_prop", "drop", "equip", "unequip", "consume", "acquire_new"]`.
  - Add `InventoryOperationSpec(BaseModel)` with `ConfigDict(json_schema_extra=require_schema_properties())`:
    - `op: InventoryOpKind`
    - `holder_id: str | None = None`
    - `from_holder_id: str | None = None`
    - `to_holder_id: str | None = None`
    - `item_id: str | None = None`
    - `prop_id: str | None = None`
    - `name: str | None = None`
    - `bucket: Literal["inventory", "equipped"] = "inventory"`
    - `note: str = ""`
    - `unwilling: bool = False`
    - `distinct: bool = False`
  - Add `InventoryClerkDelta(BaseModel)` (`ConfigDict(json_schema_extra=require_schema_properties())`) with `operations: list[InventoryOperationSpec] = Field(default_factory=list)`.
  - Add `PlayerInventoryDelta(BaseModel)` (`added_items: list[PersonaItemInstance]`, `removed_item_ids: set[str]`, `equipped_item_ids: set[str]`, `unequipped_item_ids: set[str]`, `acquired_equipped_items: list[PersonaItemInstance]`) so `app.db` and `app.engine.clerk` share one typed contract with zero `tach` violations.
  - Add `items_changed: bool = Field(default=False, ...)` to `WorldPostTurnDelta`.
  - Update `build_primary_world_clerk_json_schema()` to exclude `improvised_location`, `item_transfers`, and `claimed_props` from the live Step-1 World Clerk schema while keeping `items_changed` required (retaining `item_transfers` and `claimed_props` on `WorldPostTurnDelta` for legacy/offline compatibility).
- **`backend/app/schemas/turn/post_turn_deltas.py`:**
  - Keep `items_equipped`, `items_unequipped`, `items_obtained`, `items_removed`, `items_consumed` on `CharacterAgentDelta` (`default_factory=list`).
  - Add `build_local_character_agent_json_schema() -> dict[str, Any]` omitting those 5 inventory fields.
  - Add `player_items_equipped`, `player_items_unequipped`, `player_items_obtained`, `player_items_removed`, `player_items_consumed` (`list[str]`, `default_factory=list`) on `PostTurnStateDelta`.
- **`backend/app/prompts/`:**
  - Add `DEFAULT_CLERK_INVENTORY_SYSTEM`, register `PROMPT_KEY_CLERK_INVENTORY = "clerk_inventory_system"` in `metadata.py`, `defaults.py` (`FACTORY_DEFAULT_PROMPTS`), and `prompts/__init__.py`.
  - Update `DEFAULT_CLERK_POST_TURN_SYSTEM` (`items_changed` gating) and `DEFAULT_CHARACTER_POST_TURN_SYSTEM` (remove inventory fields while keeping read-only `Equipped / Worn` and `Carried Inventory` lines in `char_agent/prompt_helpers.py` for affect/want grounding).
  - Mark `PROMPT_KEY_CLERK_ARBITRATION` metadata description as legacy/historical.

### FR-2: Dual-Gated Step-2 Trigger & Dynamic Enum Schema (`clerk/inventory_clerk.py`)
- Omit `build_transferable_items_prompt_block`, `visible_props_block`, and `build_previous_turn_disambiguation_block` from Step-1 `world_user_prompt`.
- Pass `build_local_character_agent_json_schema()` from `char_agent/agent.py::run_character_post_turn_agent` with an `inspect.signature(llm_client.complete_structured)` `json_schema` guard.
- Run `resolve_inventory_clerk_step2(ctx)` inside `_compute_world_delta`:
  - Skip if `ctx.is_narrator_turn`, `is_describe_turn`, or legacy `ctx.world_delta.item_transfers`/`claimed_props` are already populated.
  - If Step 1 used offline heuristics (`used_live_llm == False`), populate `ctx.inventory_clerk_ops` via `heuristic_inventory_ops(ctx)` (zero extra LLM calls) and set `ctx.inventory_clerk_ran = True` when non-empty (or let legacy fallback handle it consistently).
  - If Step 1 succeeded (`used_live_llm == True`), trigger Step 2 iff `ctx.world_delta.items_changed` OR the conservative safety-net conjunction fires (strong item-action cue + tracked item/prop token or grab/theft roll).
- Build dynamic per-turn `build_inventory_clerk_json_schema(...)` with valid non-empty `anyOf` nullable enums (never `"enum": []`).
- Run `complete_structured` + validation + at most 1 corrective retry on invalid op or near-duplicate `acquire_new` (`distinct=False`).

### FR-3: Stage Ordering, Sequential Custody Reconciliation & Backfill
- **Stage 0:** Step 2 populates `ctx.inventory_clerk_ops` inside `_compute_world_delta` (no `char_deltas` dependency, safe in both parallel and sequential dispatch).
- **Stage 2 (`stage2_clock_reveals_props.py`):** When `ctx.inventory_clerk_ran` is `True`, call `reconcile_inventory_clerk_into_context(ctx)` to populate `validated_claimed_props`, `validated_item_transfers`, `pending_location_drops`, `whisper_secret_player_unlocks`, `seized_from_me_by_holder`, per-holder equip/unequip/consume/acquire plans, and backfill `ctx.char_deltas[cid]` (including fast-pathed passive bystanders). When `ctx.inventory_clerk_ran` is `False`, preserve legacy `_reconcile_claimed_props` and `reconcile_validated_item_transfers`.
- **Stage 3 (`stage3_inventory_parties.py`):** Skip `detect_inventory_disputes` and `arbitrate_inventory_disputes_detailed` when `ctx.inventory_clerk_ran` is `True`.
- **Stage 4A (`stage4_characters.py`):** When `ctx.inventory_clerk_ran` is `True`, bypass `collect_relinquished_item_instances`, `apply_character_inventory_delta`, and `apply_npc_validated_transfers`; call `apply_npc_inventory_clerk_ops(ctx, ch.id, prev_st.equipped, prev_st.inventory)` (ID-exact, preserving `id`/`note`/`flags`/`lore_id`/`unlocks_links`), feed `seized_from_me_by_holder` into `MechanicalTurnSignals` for CARE, and call `materialize_location_drops_and_unclaimed_props(ctx, [])` outside the `scene_characters` loop.
- **Stage 4A.5 (`player_inventory.py::settle_player_post_turn_state`):** Apply player ops onto `ctx.current_player_state` and compute `ctx.player_inventory_delta` before `apply_spatial_access_mutations` (`bind_item_key`).
- **Stage 4B (`stage4_movement_gossip.py`):** Run whisper-only `is_secret=True` + donor `unlocked_persona_keys` unlock for both `NPC → player` transfers and whisper-only `player` `acquire_new` (outside `if ctx.persona_snapshot is not None:`).

### FR-4: Hydration & Unconditional Delta-Based Live-Merge Persistence
- Fix `build_player_state_fallback` (`context_helpers.py`) and `_hydrate_pov_player_state` (`player_inventory.py`) to check `parent_turn.character_states[eff_pov]` before Turn 0 `persona_snapshot`.
- Pass `player_inventory_delta=ctx.player_inventory_delta` into `update_turn_post_clerk(...)` unconditionally (both `is_persona_pov=True` and `is_persona_pov=False`), applying `_apply_live_player_item_delta(...)` (with `_with_clerk_links` `bind_item_key` preservation) to both `persona_turn_states` and the active POV's `character_states` row (`turn_pov_id` or mirrored `persona_character_id`).

### FR-5: Frontend Types, Clerk UI & Mechanics Sync
- Extend `frontend/src/types/turnInventory.ts` (`PlayerInventoryDeltaFields`) and `frontend/src/types/turn.ts` (staying `<= 800 LOC`).
- Extract `ClerkInventoryChangesSection.tsx` and update `ClerkChangesModalView.tsx` to render `item_transfers`, `extraDroppedProps`, `claimed_props` (resolved via `active_location.props` + `spawned_props`), and `player_items_*` (avoiding duplicate transfer/claim display).
- Sync `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`npm --prefix frontend run mechanics:check`).
