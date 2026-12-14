---
feature: post-turn-item-transfers
target_version: 0.131.0
document_type: frd
status: completed
last_updated: 2026-12-14
---

# Feature Requirements Document (FRD)
## Post-Turn Item Transfers, Handouts & Room Drops

**Status:** Completed (`v0.131.0`)

---

## 1. Problem Statement & Motivation

CyberCantina currently tracks three partial item flows in Phase 5, leaving a major continuity gap for everyday roleplay handouts and drops:

1. **No Phase 5 NPC ↔ Player or Holder → Room Transfers:**
   - The Global World Clerk (`WorldPostTurnDelta`) tracks `claimed_props` (room `LocationProp` → `"player"` or co-present NPC), `player_physical_stance`, and `player_physical_context`, but has **no** inventory transfer field and sees **no** held inventories.
   - `donor_pool` in `stage4_characters.py` / `char_agent/inventory.py` only bridges `items_removed` → `items_obtained`/`items_equipped` between co-present **NPCs**, never to or from `"player"`.
   - Consequently, when an NPC explicitly hands a tracked item to the player (e.g., Dean Veronika holding out `Keys to Staff Apartment 01` in *Chronicles of St. Jude's College*), or when the player hands an item to an NPC or drops an item in a room, `persona_turn_states` does not update automatically.
2. **Name-Ambiguous Parallel Deltas:**
   - Character State Agents output plain string names (`items_obtained`, `items_removed`). When an NPC holds multiple similar items (e.g., four distinct key sets), string matching alone cannot reliably disambiguate which exact `item_id` was handed over—nor does the World Clerk see the previous turn's prose to resolve `"the key"` or `"I push it back"` across turns.
3. **Vanishing Dropped NPC Items:**
   - When an NPC removes a non-permanent item (`items_removed`) and no other character claims it, the item currently vanishes instead of remaining in the location as a claimable `LocationProp`, while `items_removed` also conflates dropped/left-behind objects with consumed/destroyed ones (food, potions, burned notes).

---

## 2. Goals & Non-Goals

### Goals
- **G1 — Unified Tracked Item Transfers (`WorldPostTurnDelta.item_transfers`):**
  - Add `ItemTransferSpec` (`item_id`, `from_holder_id`, `to_holder_id`) to `WorldPostTurnDelta`.
  - Support unified transfer directions among active co-present scene actors and the active room:
    - `from_holder_id`: `"player"` or any active (non-dormant) co-present NPC `character_id`.
    - `to_holder_id`: `"player"`, any active (non-dormant) co-present NPC `character_id`, or `"location"` (dropping/setting down into the active location as a visible `SpawnedLocationProp`).
  - Persist enriched `ResolvedItemTransfer` and `DroppedItemPropRecord` telemetry on `PostTurnStateDelta` for the Turn Inspector / Clerk UI.
- **G2 — Tracked Items Only (Carried & Equipped, Non-Permanent):**
  - Inject a compact roster of non-permanent tracked items (`id` + `name`, drawn from both `equipped` and `inventory`) for `"player"` and active (non-dormant) co-present NPCs into the Global World Clerk prompt on non-narrator, non-`[Describe]` turns (including Solo turns so `player → location` drops work, omitted when empty).
  - Strictly validate proposed transfers by `item_id` against the donor's live pre-turn non-permanent items—never auto-creating improvised prose objects—and preserve full `ItemInstance` / `PersonaItemInstance` metadata (`id`, `name`, `note`, `flags`, `lore_id`).
  - Transferred items always land in the recipient's carried `inventory` (never auto-equipped), and are removed from whichever donor bucket (`equipped` or `inventory`) held them.
- **G3 — Uncontested-Offer Semantics & Cross-Turn Disambiguation:**
  - Instruct the Global World Clerk to emit an `item_transfer` immediately on an **uncontested voluntary offer or handoff** (e.g., *"she holds the key out toward you"*), relying on a reverse transfer on the subsequent turn if the player explicitly declines/pushes it back.
  - Do **not** transfer on same-turn explicit refusals, conditional future promises (*"bring me X and I'll give you Y"*), look-and-pocket inspections, or failed grab/theft d20 rolls.
  - Inject a compact read-only `<previous_turn_context>` snippet (latest real prior turn's user message + truncated prose, skipping synthetic `__arrival__` rows) into `world_user_prompt` strictly for cross-turn pronoun/item disambiguation.
- **G4 — Deterministic Validation, Clerk Authority & Error-Only Fallback:**
  - Deterministically validate every LLM-proposed transfer: donor owns `item_id` in pre-turn inventory/equipped, item lacks `"permanent"`, `from_holder_id != to_holder_id`, both holders are active co-present actors (or `to_holder_id == "location"`), each `item_id` transfers at most once per turn, and failed d20 grab/steal rolls (`pre_turn.room_mechanics_rolls()` with `outcome_tier in ("Critical Failure", "Failure with Consequences", "Simple Failure")`) block unwilling transfers.
  - Validated Clerk transfers are **authoritative** over parallel Character Agent deltas: strip transferred items from `char_deltas` (`items_removed`, `items_obtained`, `items_equipped`) prior to Stage 3 dispute detection so no double-apply or false arbitration occurs.
  - Keep deterministic transfer heuristics in `clerk/heuristics.py` strictly as an **LLM-error / offline fallback**—never running prose-regex transfer matching when the World Clerk LLM succeeded and returned `[]`.
- **G5 — Consumed vs. Dropped NPC Items (`items_consumed` + Orphan Room-Prop Spawning):**
  - Add `items_consumed: list[str]` to `CharacterAgentDelta` (and update `DEFAULT_CHARACTER_POST_TURN_SYSTEM`) for items eaten, drunk, burned, expended, or destroyed; keep `items_removed` for items dropped, discarded, left behind, or handed over.
  - After Stage 4A consumes `donor_pool`, any non-permanent tracked item removed via `items_removed` (and NOT in `items_consumed`, NOT already transferred via `item_transfers`, NOT claimed by another NPC via `donor_pool`) automatically spawns as a visible `SpawnedLocationProp` (`is_hidden=False`, `auto_spawned=False`) at the donor's resolved end location, preserving `name`, `note`, `flags`, and `lore_id`.
- **G6 — Player Persistence (`persona_turn_states`) & Whisper Secrecy:**
  - Extend `post_clerk.py` (`_merge_live_clerk_persona_items` & `update_turn_post_clerk`) to apply both `added_player_items` (claimed props + transferred-in items) and `removed_player_item_ids` (items transferred out of `"player"` to an NPC or `"location"`), remaining idempotent on `/retry-phase5` while preserving concurrent manual edits.
  - Items received by `"player"` default to `is_secret=False` (`Public`) on normal turns, and `is_secret=True` (`Secret`, `trigger_keywords=[item.name.lower()]`) on whisper-only turns—automatically unlocking `item.id` on the donor NPC (`unlocked_persona_keys` + `persona_knowledge_provenance` with `learned_from="player"`, even on no-persona campaigns) while keeping unaddressed bystanders isolated.
- **G7 — Frontend Clerk UI Visibility:**
  - Add TypeScript types in `frontend/src/types/turnInventory.ts` (re-exported via `frontend/src/types/turn.ts`) and render reconciled item transfers and dropped-to-room props in `frontend/src/components/inspector/agentChanges/ClerkChangesModalView.tsx`.

### Non-Goals
- **NG1:** Do **not** auto-create untracked/improvised items invented purely in prose.
- **NG2:** Do **not** add manual "Give to NPC" or "Drop to room" action buttons in the Codex Inventory tabs (manual CRUD remains unchanged).
- **NG3:** Do **not** add SQLite schema migrations (`post_turn_json`, `spawned_props_json`, and `persona_turn_states` JSON columns already persist all required data).
- **NG4:** Do **not** modify GM Talk (`Neuromancer`) mutation tools.

---

## 3. Functional Requirements

### FR-1: Schemas & Prompt Templates
- **`backend/app/schemas/turn/post_turn_world.py` (`WorldPostTurnDelta`):**
  - Add `ItemTransferSpec(BaseModel)` with `ConfigDict(json_schema_extra=require_schema_properties())`:
    - `item_id: str` (`min_length=1`)
    - `from_holder_id: str` (`min_length=1`, `"player"` or active co-present `character_id`)
    - `to_holder_id: str` (`min_length=1`, `"player"`, active co-present `character_id`, or `"location"`)
  - Add `item_transfers: list[ItemTransferSpec] = Field(default_factory=list, ...)` to `WorldPostTurnDelta`.
  - Add `ResolvedItemTransfer(BaseModel)` (with `item_id`, `item_name`, `from_holder_id`, `from_holder_name`, `to_holder_id`, `to_holder_name`, `spawned_prop_id: str | None = None`) and `DroppedItemPropRecord(BaseModel)` (with `prop_id`, `item_id`, `item_name`, `from_character_id`, `from_character_name`, `location_id`, `location_name`).
- **`backend/app/schemas/turn/post_turn_deltas.py`:**
  - Add `items_consumed: list[str] = Field(default_factory=list, ...)` to `CharacterAgentDelta` (included in JSON Schema `required` via `require_schema_properties`, and added to `_REMOTE_AGENT_EXCLUDED_FIELDS` so remote-comms schemas omit it).
  - Add `item_transfers: list[ResolvedItemTransfer] = Field(default_factory=list)` and `dropped_item_props: list[DroppedItemPropRecord] = Field(default_factory=list)` to `PostTurnStateDelta`.
- **Re-exports:** Re-export `ItemTransferSpec`, `ResolvedItemTransfer`, and `DroppedItemPropRecord` from `backend/app/schemas/turn/__init__.py`.
- **`backend/app/prompts/defaults.py`:**
  - Update `DEFAULT_CLERK_POST_TURN_SYSTEM` to document `item_transfers` (rules for uncontested offers/handoffs vs. refusals/promises/inspections/failed grabs, `to_holder_id="location"` drops, exact `item_id` matching from Transferable Held Items, and read-only `<previous_turn_context>` disambiguation).
  - Update `DEFAULT_CHARACTER_POST_TURN_SYSTEM` to distinguish `items_consumed` (destroyed/eaten/drunk/burned) from `items_removed` (dropped/handed over/left behind).

### FR-2: Stage 0 Clerk Prompt Context (`stage0_dispatch.py` & `item_transfers.py`)
- Build `Transferable Held Items` block in `world_user_prompt` when non-narrator, non-`[Describe]` turns (`not ctx.is_narrator_turn and not is_describe_turn`) have at least one non-permanent item on `"player"` or active (non-dormant) co-present `scene_characters`:
  - List `"player"` (`<persona_name>` or `"Player"`) and each active co-present NPC (`<name> (id='<cid>')`, excluding `ctx.dormant_bundled_character_ids`) with compact `- id='<item.id>': <item.name>` lines from both `equipped` and `inventory` (excluding items with `"permanent"` in `flags`).
  - Include valid holder IDs (`'player'`, active present `character_id`s, and `'location'` as destination).
- Build a truncated read-only `<previous_turn_context>` block from the latest real non-`__arrival__` prior turn in `ctx.prior_branch_turns` strictly for cross-turn pronoun/item resolution (never re-applying prior-turn spatial moves, flags, or transfers).

### FR-3: Stage 2 Validation & Stage 3 Reconciliation (`item_transfers.py`, `stage2_clock_reveals_props.py`, `stage3_inventory_parties.py`)
- Deterministically validate `ctx.world_delta.item_transfers` (skipped on `ctx.is_narrator_turn` or `ctx.is_static_describe`):
  - Validate strictly against pre-turn held inventories (same-turn `claimed_props` are already routed to their recipient via `claimed_props.holder_id`).
  - Reject self-transfers (`from_holder_id == to_holder_id`), unknown or dormant holders, `"location"` as `from_holder_id`, unknown `item_id`, `"permanent"` items (recording an audit note), or duplicate `item_id` transfers within the same turn.
  - Guard against failed grab/theft rolls: inspect `completed_turn.pre_turn.room_mechanics_rolls()`; if a roll has `outcome_tier in ("Critical Failure", "Failure with Consequences", "Simple Failure")` whose `action_description` / `skill_or_approach` indicates an attempted grab, pickpocket, theft, disarm, or snag (or whose `check_role == "contested_reaction"` for the donor) while the donor NPC's parallel delta did **not** voluntarily remove the item, reject the transfer into `"player"` and record an audit note.
- Normalize validated holder-to-holder transfers onto `ClerkTurnContext` and record validated `"location"` drops as pending drop specs (materialized in Stage 4A once `ctx.resolved_end_locs` and `ctx.new_location_id` are final).
- Strip transferred item names/IDs from parallel `ctx.char_deltas` (`items_removed`, `items_obtained`, `items_equipped`) before Stage 3 dispute detection.

### FR-4: Stage 4A Character Snapshot, Location Drops & Orphan Room-Prop Spawning (`stage4_characters.py`, `char_agent/inventory.py`)
- In `char_agent/inventory.py`:
  - `enforce_permanent_item_locks` vetoes `"permanent"` items in `items_consumed` alongside `items_removed`.
  - `apply_character_inventory_delta` merges `delta.items_consumed` into `remove_queries` so consumed non-permanent items are removed from `equipped`/`inventory`.
  - `collect_relinquished_item_instances` and `detect_inventory_disputes` ignore `items_consumed` (consumed items never enter `donor_pool`, never spawn room props, and cannot be silently claimed by another NPC without arbitration).
- Outside the `for ch in ctx.scene_characters:` loop (so Solo turns with `scene_characters == []` still execute drops cleanly):
  - Materialize pending `"location"` drops (`to_holder_id == "location"`): spawn visible `SpawnedLocationProp`s (`prop_<sha1(turn_id:item.id)[:10]>`, `is_hidden=False`, `auto_spawned=False`) at `ctx.new_location_id` (for `"player"`) or `ctx.resolved_end_locs.get(donor_id, ctx.active_location.id)` (for NPCs).
  - After all `scene_characters` consume `donor_pool`, materialize remaining unclaimed NPC `items_removed` (excluding `items_consumed` and Clerk-transferred items) as visible `SpawnedLocationProp`s at each donor's `ctx.resolved_end_locs.get(donor_id, ctx.active_location.id)`.
  - Merge all newly spawned props into `ctx.updated_world_snapshot.spawned_props` and record `ctx.dropped_item_props` + finalized `ResolvedItemTransfer` fields (`to_holder_name`, `spawned_prop_id`).

### FR-5: Stage 4B Whisper Secrecy Unlock (`stage4_movement_gossip.py`)
- When a validated transfer gives an item to `"player"` during a whisper-only turn (`not ctx.decomposed_msg.public_text.strip() and ctx.decomposed_msg.whispers_by_character_id`), create the `PersonaItemInstance` with `is_secret=True` and `trigger_keywords=[item.name.lower()]` (else `is_secret=False`).
- For whisper-only `NPC → player` transfers, unconditionally (even when `ctx.persona_snapshot is None`) unlock that `item.id` in the donor NPC's `unlocked_persona_keys` and `persona_knowledge_provenance` (`learned_from="player"`, `display_label=f"Item: {item.name}"[:200]`) while keeping unaddressed bystanders epistemically isolated.

### FR-6: Stage 5 Telemetry & `post_clerk.py` Authoritative Live-Merge
- In `stage5_memories_events_indexing.py`:
  - Remove `transferred_out_ids_by_holder["player"]` from `ctx.current_player_state` (`equipped` + `inventory`, respecting `"permanent"` locks) and append `transferred_in_items_by_holder["player"]` + `claimed_player_items` to `inventory` (deduplicated by `id` / `normalize_item_key`).
  - Include `speaker_delta.items_consumed` alongside `speaker_delta.items_removed` in `PostTurnStateDelta.inventory_removed`, and populate `PostTurnStateDelta.item_transfers` and `PostTurnStateDelta.dropped_item_props`.
  - Pass `claimed_player_items` (covering all `added_player_items`) and `removed_player_item_ids` to `ctx.repo.update_turn_post_clerk(...)`.
- In `post_clerk.py` (`_merge_live_clerk_persona_items`):
  - Remove any non-permanent item in `removed_player_item_ids` from the live DB `(live_equipped, live_inventory)` **before** computing duplicate keys and appending `added_player_items`, keeping `/retry-phase5` idempotent and preserving concurrent manual edits.

### FR-7: Frontend Types, Clerk Changes Modal & In-App Mechanics Sync
- Create `frontend/src/types/turnInventory.ts` with `ItemTransferSpec`, `ItemTransferRecord`, and `DroppedItemPropRecord`, re-export from `frontend/src/types/turn.ts`, add `items_consumed?: string[]` to `CharacterAgentDelta`, `item_transfers?: ItemTransferSpec[]` to `WorldPostTurnDelta`, and `item_transfers?: ItemTransferRecord[]` + `dropped_item_props?: DroppedItemPropRecord[]` to `PostTurnStateDelta`.
- Render **Item Transfers** (`from_holder_name → to_holder_name: item_name`) and **Dropped to Room** (`item_name` → `location_name` from `from_character_name`) cards strictly from reconciled `postTurn` in `ClerkChangesModalView.tsx`, and include them in `hasAnyChanges`.
- Sync `frontend/src/components/world/mechanics/mechanicsCatalog.ts` if prop/inventory transfer behavior is described there (`npm --prefix frontend run mechanics:check`).
