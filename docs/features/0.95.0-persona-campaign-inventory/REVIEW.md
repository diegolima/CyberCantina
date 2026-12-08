---
feature: persona-campaign-inventory
target_version: 0.95.0
document_type: review
status: completed
last_updated: 2026-12-08
---

# Pre-Implementation Architectural Review
## Campaign Player Persona Inventory Management, Item Lore & Secrecy

---

## Traps, Edge Cases & Planned Mitigations

### 1. Epistemic Leak, Solo-Scene Recall & Keyword Triggering in Zone 4 (`item_lore.py`, `assembler.py`)
- **Trap:**
  1. `resolve_triggered_item_lore` currently handles only NPCs (`present_characters`) and places NPC-held `artifact` lore directly into `updated_shared`. Copying that pattern for secret player items (`is_secret=True`) on NPC turns would leak concealed item notes/artifacts to every NPC in the room.
  2. Solo turns run with `is_narrator=False` and `present_characters=[]` (`context_setup.py:440`), so gating omniscient player-item recall on `if is_narrator:` would silently skip Solo scenes.
  3. On whisper-only turns (`not decomposed_message.public_text.strip() and decomposed_message.whispers_by_character_id`), `pre_turn.revealed_persona_keys` only means the whispered target(s) learned the secret—leaking same-turn reveals to unaddressed bystanders would violate whisper isolation.
  4. `_item_matches_turn_signal` checks item names and linked `artifact_lore`, not `PersonaItemInstance.trigger_keywords`, so mentioning a secret item solely by trigger keyword would unlock it in Phase 1 (`disclosures_and_dice.py`) while failing to trigger its `note`/Artifact lore in Phase 2.
- **Mitigation:**
  - Extract `resolve_triggered_item_lore`, `_item_matches_turn_signal`, and player persona item-lore injection into a dedicated module `backend/app/engine/context/item_lore.py` (re-exporting `resolve_triggered_item_lore` from `lore_scope.py`, `context/__init__.py`, and `phase2_context.py`).
  - Match player items when `_item_matches_turn_signal(...)` succeeds, **or** any `item.trigger_keywords` matches `signal_lower`, **or** `item.id in (pre_turn.revealed_persona_keys or [])`.
  - Define `is_omniscient_player_scene = is_narrator or len(present_characters) == 0`: inject triggered player item `note`s and linked World Artifact lore into `updated_shared` (deduplicated against `shared_window`).
  - On non-omniscient NPC turns (`not is_omniscient_player_scene`):
    - Public items (`not item.is_secret`): linked artifact lore may go into `updated_shared` and `note` into `updated_per_char[cid]` for present NPCs.
    - Secret items (`item.is_secret`): inject **both** `note` and linked artifact lore **strictly** into `updated_per_char[cid]` for present NPCs where `item.id in (c_state.unlocked_persona_keys | same_turn_keys_for_char)`, never into `updated_shared`.
  - Compute `same_turn_reveal_audience_ids`: `set(decomposed_message.whispers_by_character_id.keys())` when whisper-only, else `{c.id for c in present_characters}` (and share this audience filter with `build_all_character_known_personas` via a helper in `item_lore.py` called by `assembler.py`).

### 2. Phase 5 Post-Clerk Overwrite & `/retry-phase5` Deletion Resurrection (`post_clerk.py:193-213`)
- **Trap:** `phase5_dispatch.py:312` loads `current_player_state` from `parent_turn.id`, while `TurnsPostClerkMixin._upsert_post_clerk_persona_and_characters_conn` runs a blind `INSERT INTO persona_turn_states ... ON CONFLICT(turn_id) DO UPDATE`. Simply mirroring `_merge_live_clerk_state_items` (which only overlays metadata and preserves permanent items) would **resurrect non-permanent items deleted manually** on `turn_id` before `/retry-phase5` or during Phase 5 execution, and would clobber manual equip/unequip bucket moves.
- **Mitigation:**
  - Pass `claimed_player_items: list[PersonaItemInstance] | None = None` from `stage5_memories_events_indexing.py` into `update_turn_post_clerk(...)`.
  - Inside `_upsert_post_clerk_persona_and_characters_conn`:
    - When a live `persona_turn_states` row already exists on `turn_id` and `claimed_player_items is not None`: treat the DB row's `(live_eq, live_inv)` as **authoritative** (since Phase 5 Clerk never removes, equips, or unequips player items—it only appends claimed props), and append **only** `claimed_player_items` not already present in `live_eq + live_inv` (by `id` or `normalize_item_key(name)`), while still updating `physical_stance` and `physical_context` from `updated_persona_turn_state`.
    - When no live row exists on `turn_id`: insert `updated_persona_turn_state` directly.
    - When `claimed_player_items is None` (direct repo callers): overlay live metadata (`note`, `flags`, `lore_id`, `is_secret`, `trigger_keywords`) onto `updated_persona_turn_state` if a live row exists.

### 3. Missing `persona_turn_states` Row on Legacy or No-Persona Campaigns
- **Trap:** Campaigns created before `persona_turn_states` backfills or created without a persona (`campaigns.py:563-568`) may have no `persona_turn_states` row for `active_leaf_turn_id`. Failing with 400/404 like `toggle_campaign_item_equip` does on missing `character_states` would break inventory editing on those campaigns.
- **Mitigation:**
  - In `CampaignPersonaItemsMixin.mutate_campaign_persona_item`, if `persona_turn_states` has no row for `leaf_turn_id`, seed `(equipped, inventory)` from `campaign.persona_snapshot` (or empty lists) and `(physical_stance, physical_context)` as `("unspecified", "")`, then upsert with `INSERT INTO persona_turn_states ... ON CONFLICT(turn_id) DO UPDATE SET equipped_json = excluded.equipped_json, inventory_json = excluded.inventory_json`.

### 4. Preserving `item.id` & Default `trigger_keywords` Across Renames & Moves
- **Trap:** NPC knowledge (`character_states.unlocked_persona_keys` and `persona_knowledge_provenance`) keys unlocked player items by `item.id`. Regenerating `id` on rename or equip/unequip would erase NPC knowledge. Conversely, renaming `"Rusty Key"` → `"Master Keycard"` while keeping the stale auto-default `trigger_keywords: ["rusty key"]` would break keyword disclosure matching.
- **Mitigation:**
  - Preserve `base_item.id` during `update`, `equip`, and `unequip`.
  - When `equip` auto-flips `is_secret=False` and `unequip` auto-flips `is_secret=True`, keep `item.id` intact: NPCs who previously unlocked the item retain their memory of it, while newly met NPCs do not automatically know about a re-concealed (`is_secret=True`) item.
  - On `update`, when `new_name` changes the item name and `trigger_keywords is UNSET`, if existing `trigger_keywords` only equal the previous auto-default (`[old_name.lower()]` or `[normalize_persona_item_key(old_name)]`), update them to `[new_name.lower()]`; otherwise preserve user-customized keywords.
  - When `add` creates a new item whose deterministic hash `id` collides with an existing item in `equipped` or `inventory`, suffix the new `id` with `_{uuid.uuid4().hex[:6]}` (matching `CampaignItemsMixin`).

### 5. Immediate-Parent Metadata Backfill for Swipe / Delete-Last-Turn
- **Trap:** If a player edits a persona item's `note`, `flags`, `lore_id`, `is_secret`, or `trigger_keywords` on the active leaf turn and then Swipes or Deletes the last turn, metadata edits on an item that already existed on the parent turn would vanish unless backfilled.
- **Mitigation:**
  - Mirror `CampaignItemsMixin._backfill_parent_item_metadata_conn` for `persona_turn_states`: on `"update"`, if `parent_turn_id` has a `persona_turn_states` row with a matching item whose `note`, `flags`, and `lore_id` are blank/default, backfill `note`, `flags`, `lore_id`, and blank/auto-default `trigger_keywords` on `parent_turn_id`.

### 6. Latent `LocationProp` Artifact `lore_id` Drop (`props.py` & `stage5_memories_events_indexing.py`)
- **Trap:** Both `CampaignPropsMixin.transfer_campaign_prop` (`props.py:339-346`) and `_update_player_post_turn_state` (`stage5_memories_events_indexing.py:324-331`) construct `PersonaItemInstance` from claimed `LocationProp`s with `flags=list(prop.flags)` but omit `lore_id`—creating an invalid `"artifact"` flag with no `lore_id` whenever an artifact prop is picked up by the player.
- **Mitigation:**
  - Add `lore_id: str | None = None` to `PersonaItemInstance` and pass `lore_id=target_prop.lore_id` / `lore_id=claimed_prop.lore_id` at both call sites.

### 7. NPC Gossip Reading Frozen `persona_snapshot` (`gossip.py` & `stage4_movement_gossip.py`)
- **Trap:** `verify_prose_gossip_exchanges` (`backend/app/engine/clerk/gossip.py:272`, called at `stage4_movement_gossip.py:482`) iterates `persona_snapshot.equipped + persona_snapshot.inventory` instead of `current_player_state`. Secret items added or edited during a campaign (or whose `trigger_keywords` were edited) will never trigger NPC-to-NPC gossip.
- **Mitigation:**
  - Pass `current_player_state` into `verify_prose_gossip_exchanges` from `stage4_movement_gossip.py` and read `current_player_state.equipped + current_player_state.inventory` when `current_player_state is not None`, falling back to `persona_snapshot`.

### 8. Cross-Campaign, Cross-Branch & Tombstoned World Artifact `lore_id` Validation
- **Trap:** `_validate_world_artifact_lore_id` (`backend/app/db/repos/base.py:157`) only checks `lore_nodes` for `world_id`, `location_id IS NULL`, `container_id IS NULL`, and `category == 'artifact'`—it does not check `campaign_id`, `created_at_turn_id IN valid_turn_ids`, or `campaign_lore_tombstones`. A raw API call could link an artifact created in another campaign, another branch, or tombstoned on the active branch. Additionally, if a linked artifact is later tombstoned in GM Mode, `artifactTitleById.get(item.lore_id)` in the UI will be `undefined`.
- **Mitigation:**
  - In `mutate_campaign_persona_item`, validate `lore_id` against the active branch's resolved non-tombstoned world-level `"artifact"` `LoreNode`s (`world_id = campaign.world_id`, `location_id IS NULL`, `container_id IS NULL`, `category == 'artifact'`, `campaign_id IS NULL OR campaign_id = campaign.id`, `created_at_turn_id IS NULL OR created_at_turn_id IN valid_turn_ids`, and not in `campaign_lore_tombstones` for `(campaign.id, valid_turn_ids)`).
  - In `CampaignPersonaInventoryTab.tsx`, gracefully render `"Artifact"` (without a broken jump button) if `linkedTitle` is missing.

### 9. Code-Size Budgets, Zero-Headroom Files & Dual Render Sites
- **Trap:**
  1. `scripts/code_budget_baseline.json` shows **0 LOC headroom** on `backend/app/engine/context/lore_scope.py` (`1029 / 1029` file LOC; `resolve_triggered_item_lore` `159 / 159` function LOC) and `backend/app/engine/context/assembler.py` (`884 / 884` file LOC; `resolve_phase2_turn_context` `258 / 258` function LOC), plus `crud_and_state.py` (`1233 / 1252`), `CodexCharacterDetail.tsx` (`1064 / 1203`), and `useCampaignTurnActions.ts` (`1024 / 1076`). Adding new logic inside `lore_scope.py` or expanding `assembler.py` fails `scripts/check_code_budgets.py`.
  2. `CodexDetailPane.tsx` renders `<CodexCharacterDetail kind="persona">` in **two** places: line 324 (global search hit view, currently missing `isCampaignMode`, `activeWorldName`, and item actions) and line 507 (Characters category view).
  3. `frontend/src/components/__tests__/worldCodex.test.tsx:697` passes `initialPersonaSubtab="gear"`—renaming `CodexPersonaSubtab` without updating that test breaks clean-room `tsc`.
- **Mitigation:**
  - Extract `resolve_triggered_item_lore` + `_item_matches_turn_signal` + player persona item-lore logic into `backend/app/engine/context/item_lore.py` (shrinking `lore_scope.py` by ~180 LOC and keeping `assembler.py` `<= 884` / `<= 258` via a single helper call).
  - Place the repo mixin in `backend/app/db/repos/campaign_lore_items/persona_items.py`, the route in `backend/app/routers/campaign_routes/persona_routes.py`, and the UI component in `frontend/src/components/world/codexCharacter/CampaignPersonaInventoryTab.tsx` (replacing the inline `gear` block in `CodexCharacterDetail.tsx` so it net-shrinks).
  - Note `zone4_ephemeral.py` (`896 / 908`) needs **no edits** because line 275 already renders `recalled_items` and line 675 already renders non-secret equipped items.
  - Wire `onPersonaItemAction`, `isCampaignMode`, and `activeWorldName` to **both** Persona render sites in `CodexDetailPane.tsx`, keep `TagChipsInput` for `trigger_keywords`, and update `worldCodex.test.tsx` cleanly alongside `CodexCharacterDetail.tsx`.
