---
feature: persona-campaign-inventory
target_version: 0.95.0
document_type: frd
status: completed
last_updated: 2026-12-08
---

# Feature Requirements Document (FRD)
## Campaign Player Persona Inventory Management, Item Lore & Secrecy

**Status:** Completed (`v0.95.0`)

---

## 1. Problem Statement & Motivation

CyberCantina already persists per-turn, branch-scoped player persona equipment and inventory in SQLite (`persona_turn_states.equipped_json` and `inventory_json`), initializes it from the persona snapshot on campaign creation, propagates it across turns and `.zcc` campaign imports/exports, and appends room props claimed via `/search` or GM transfer. However, the player-facing UI and engine integration have significant gaps:

1. **Read-Only UI & Naming Drift:** In the Codex Persona dossier (`CodexCharacterDetail.tsx`), the inventory tab is still labeled **`Gear`** (while Characters use **`Inventory`**) and is strictly read-only. Players cannot equip a prop they just picked up, unequip a garment, add improvised items, delete items, or annotate item notes/lore during a campaign.
2. **No Profile vs. Live Separation on Personas:** Characters clearly separate static **`Profile`** subtabs from branch-mutable **`Live`** subtabs. Personas render all subtabs in one flat row, giving no visual cue that campaign edits affect only the live campaign branch rather than the Persona Library template.
3. **Persona Secrecy Semantics (`is_secret` & `trigger_keywords`):** `PersonaItemInstance` carries `is_secret` and `trigger_keywords`, which control whether the Narrator and NPCs perceive an item before it is revealed (`zone4_ephemeral.py`, `zone1_static.py`, `disclosures_and_dice.py`). Without explicit secrecy visibility/controls and clear Equip/Unequip behavior, equipping a carried (`is_secret=True`) item leaves it silently invisible to the Narrator and NPCs.
4. **Missing Engine Parity for Item Lore & Flags:**
   - `PersonaItemInstance` lacks `lore_id`, so persona items cannot link to World Codex `artifact` entries (and claiming/transferring an artifact `LocationProp` via `props.py` or Phase 5 Clerk silently drops its `lore_id`).
   - `resolve_triggered_item_lore` (`lore_scope.py`) only injects item mini-lore `note`s and linked World Artifact lore for NPCs (`present_characters`), not for the player persona—and Zone 4 Narrator/Solo prompts (`zone4_ephemeral.py`) only list equipped item names without `note`s or artifact lore.
   - `verify_prose_gossip_exchanges` (`gossip.py`) reads trigger keywords from the frozen `persona_snapshot` instead of `current_player_state`, so secret items added or edited mid-campaign never spread via NPC gossip.
   - `post_clerk.py` overwrites `persona_turn_states` with `ON CONFLICT DO UPDATE` instead of performing an authoritative live-merge with claimed player props, risking wiping concurrent edits or resurrecting manually deleted items on `/retry-phase5`.

---

## 2. Goals & Non-Goals

### Goals
- **G1 — Naming & Live Tab Structure:** Rename the Persona Codex subtab **`Gear`** → **`Inventory`**. In campaign mode, split Persona tabs into **`Profile`** (`Bio`, `Appearance`, `Lore & Secrets`, `Media`) and **`Live`** (`Inventory`), matching Characters, with a subtle `"Applies next turn · branch state only"` cue inside the Inventory panel. Keep the Persona `Inventory` view read-only outside campaign mode.
- **G2 — Player-Editable Campaign Persona Inventory (No GM Mode Required):** Allow the owning player in campaign mode to Add (to `Carried` or `Equipped`), Equip, Unequip, Edit (`name`, `note`, `flags`, `lore_id`, `is_secret`, `trigger_keywords`), and Delete items on the active leaf turn's `persona_turn_states` without requiring GM Mode (matching NPC Inventory and Player Physical State).
- **G3 — Explicit Secrecy & Equip/Unequip Behavior:**
  - Adding an item to **`Equipped`** defaults to `is_secret = False` (`Public`). Adding an item to **`Carried`** defaults to `is_secret = True` (`Secret`, with default trigger keyword `[clean_name.lower()]` if none provided).
  - Clicking **Equip** automatically flips `is_secret = False` (`Public`); clicking **Unequip** automatically flips `is_secret = True` (`Secret`).
  - Users can still manually toggle `Public` / `Secret` and edit `trigger_keywords` (`TagChipsInput`) in the expanded item editor (for cases like a concealed holster under a coat or a publicly carried satchel).
- **G4 — Full Item Lore & Flags Parity:**
  - Extend `PersonaItemInstance` (Python & TypeScript) with `lore_id: str | None = None` and the `"artifact"` flag invariant (`lore_id` ↔ `"artifact"`).
  - Support mini-lore `note` (max 300 chars), **`Permanent`** flag (delete confirmation prompt in UI + future-proof lock semantics, with persona-accurate tooltip copy), and **`Artifact`** flag linked to a World Codex `artifact` `LoreNode` (with clickable jump-to-lore badge in Codex).
  - Preserve `lore_id` when a player claims or is transferred a `LocationProp`.
- **G5 — Full Engine & Persistence Wiring:**
  - Inject triggered player persona item `note`s and linked World Artifact `lore_id`s into `recalled_items` for Zone 4 (`item_lore.py` invoked from `assembler.py`, rendered by existing `zone4_ephemeral.py:275-278`), strictly epistemically filtered per NPC (`not item.is_secret` or `item.id in unlocked_or_same_turn_revealed_keys`, honoring whisper-only audience restriction) and full for Narrator and Solo scenes (`is_omniscient_player_scene = is_narrator or len(present_characters) == 0`).
  - Update `verify_prose_gossip_exchanges` (`gossip.py`) to read live `current_player_state` items (falling back to `persona_snapshot`).
  - Protect manual edits against Phase 5 post-clerk overwrites (`post_clerk.py` authoritative live-merge with `claimed_player_items`), upsert missing `persona_turn_states` rows from `persona_snapshot`, preserve `item.id` across renames and bucket moves so NPC epistemic memory remains intact, and backfill blank metadata onto the immediate parent turn for Swipe / Delete-Last-Turn.

### Non-Goals
- **NG1:** Do **not** modify `PersonaEditorModal.tsx` (the library persona editor) in this increment; library personas remain world-agnostic.
- **NG2:** Do **not** add "Drop to room" (`LocationProp` spawn) or "Give to NPC" transfer actions from the Persona Inventory tab in this increment.
- **NG3:** Do **not** add GM Talk mutation tools for Persona inventory.
- **NG4:** Do **not** add a SQLite schema migration; `persona_turn_states.equipped_json` and `inventory_json` are JSON text columns whose existing rows deserialize cleanly with `lore_id = None`.

---

## 3. Settled Design Decisions

1. **Visibility & Equip/Unequip Rule:** Both `Public`/`Secret` (`is_secret`) and `trigger_keywords` are editable on campaign persona items. Adding to `Equipped` defaults to `Public` (`is_secret=False`); adding to `Carried` defaults to `Secret` (`is_secret=True`). **Equip** auto-flips `is_secret=False`; **Unequip** auto-flips `is_secret=True`. Users can override `is_secret` manually afterward via the expanded item editor.
2. **Lore & Flags Scope:** Full parity with Characters (`note`, `permanent` flag, and `artifact` flag linked to World Artifact `lore_id`).
3. **Library Editor Boundary:** Strictly campaign-scoped (`PersonaEditorModal.tsx` untouched).
4. **Engine Integration Scope:** Full wiring (Zone 4 `recalled_items` player item `note` & artifact `lore_id` injection with epistemic isolation + Solo-scene support + whisper audience isolation, `gossip.py` live-item read, `LocationProp` `lore_id` preservation on player claim/transfer, `post_clerk.py` authoritative live-merge, and immediate-parent metadata backfill).
5. **Codex Tab Hierarchy:** Rename `"Gear"` → `"Inventory"` and group Persona tabs into **`Profile`** (`Bio`, `Appearance`, `Lore & Secrets`, `Media`) and **`Live`** (`Inventory`) in campaign mode, with `"Applies next turn · branch state only"`.
6. **Permission Gate:** Always editable by the owning player in campaign mode (no GM Mode required).
7. **Transfer Scope:** Self-contained Persona inventory CRUD only (no room-drop or NPC-give actions).
8. **Dedicated API Endpoint:** Use `POST /api/campaigns/{campaign_id}/persona-items` (`PersonaItemActionRequest`) rather than overloading `POST /api/campaigns/{campaign_id}/item-equip`, keeping Character-only and Persona-only fields cleanly separated.

---

## 4. Functional Requirements

### FR-1: Schema & `.zcc` / Prop Continuity
- **`PersonaItemInstance` (`backend/app/schemas/persona.py` & `frontend/src/types/persona.ts`):**
  - Add `lore_id: str | None = Field(default=None, description="Linked World LoreNode ID if flagged as a world artifact.")`.
  - Normalize `flags` via `VALID_ITEM_FLAGS` (`"permanent"`, `"artifact"`), sanitize `note` (whitespace-collapsed, max 300 chars) and `name` (max 160 chars), and enforce the `"artifact"` ↔ `lore_id` invariant (`lore_id` set ⇒ `"artifact"` in `flags`; `"artifact"` without `lore_id` stripped).
  - Ensure `PersonaItemInstance.model_validator` preserves `is_secret` and `trigger_keywords` cleanly alongside `lore_id` and `flags`.
- **Prop Claim & Transfer (`backend/app/db/repos/campaign_lore_items/props.py` & `backend/app/engine/clerk/stage5_memories_events_indexing.py`):**
  - When a player claims a prop in Phase 5 or receives a prop via GM transfer (`holder_id == "player"`), copy `lore_id=prop.lore_id` onto the created `PersonaItemInstance`.
- **`.zcc` Export/Import:**
  - Verify `campaign_ingest_state.py`'s `_remap_items_json` on `persona_turn_states` retains `is_secret`, `trigger_keywords`, `flags`, `note`, `id`, `name` and remaps `lore_id` cleanly.

### FR-2: Repository Mutation, Live-Merge & API Endpoint
- **Repository Mixin (`backend/app/db/repos/campaign_lore_items/persona_items.py`):**
  - Method `mutate_campaign_persona_item(campaign_id, *, item="", item_id=None, action, target=None, new_name=UNSET, note=UNSET, flags=UNSET, lore_id=UNSET, is_secret=UNSET, trigger_keywords=UNSET, owner_id=None) -> CampaignStateBundle`.
  - Executes atomically under `BEGIN IMMEDIATE`:
    - Verifies campaign ownership and active `active_leaf_turn_id`.
    - Reads `persona_turn_states` for `leaf_turn_id`; if missing, seeds from `campaign.persona_snapshot` (with `physical_stance="unspecified"`, `physical_context=""`).
    - Validates `lore_id` against the active branch's resolved non-tombstoned world-level `"artifact"` `LoreNode`s (`world_id = campaign.world_id`, `location_id IS NULL`, `container_id IS NULL`, `category == 'artifact'`, `campaign_id IS NULL OR campaign_id = campaign.id`, `created_at_turn_id IS NULL OR created_at_turn_id IN valid_turn_ids`, and not in `campaign_lore_tombstones` for `(campaign.id, valid_turn_ids)`).
    - **`add`:** Creates `PersonaItemInstance` (preserving unique `id` if duplicate name/hash exists in `equipped` or `inventory`). Defaults `is_secret = (target != "equipped")` when `is_secret is UNSET`, and defaults `trigger_keywords = [clean_name.lower()]` when `trigger_keywords is UNSET` or empty.
    - **`equip`:** Moves item from `inventory` → `equipped`, preserving `id`, `note`, `flags`, `lore_id`, `trigger_keywords`, and sets `is_secret = False`.
    - **`unequip`:** Moves item from `equipped` → `inventory`, preserving `id`, `note`, `flags`, `lore_id`, `trigger_keywords`, and sets `is_secret = True`.
    - **`update`:** Locates item by `item_id` (or normalized name), updates `name` (preserving existing `id`), `note`, `flags`, `lore_id` (validated against active-branch non-tombstoned world artifacts), `is_secret`, and `trigger_keywords` using `UNSET` semantics. When `new_name` changes the item name and `trigger_keywords is UNSET`, if the existing `trigger_keywords` equal the previous auto-default (`[old_name.lower()]` or `[normalize_persona_item_key(old_name)]`), update them to `[new_name.lower()]`, leaving custom trigger keywords untouched. Performs immediate-parent blank-metadata backfill on `persona_turn_states` for `parent_turn_id` so Swipe / Delete-Last-Turn retains newly attached metadata.
    - **`remove`:** Removes matching item from `equipped` and/or `inventory`.
    - Upserts `persona_turn_states` (`ON CONFLICT(turn_id) DO UPDATE SET equipped_json = excluded.equipped_json, inventory_json = excluded.inventory_json`), preserving `physical_stance` and `physical_context`.
- **Phase 5 Post-Clerk Authoritative Live-Merge (`backend/app/db/repos/turns/post_clerk.py` & `stage5_memories_events_indexing.py`):**
  - Pass `claimed_player_items: list[PersonaItemInstance] | None = None` from `stage5_memories_events_indexing.py` into `update_turn_post_clerk(...)`.
  - When a live `persona_turn_states` row already exists on `turn_id` and `claimed_player_items is not None`, treat the DB row's `(equipped, inventory)` as authoritative (preserving manual additions, manual deletions without resurrection on `/retry-phase5`, equip/unequip bucket placement, and metadata/secrecy edits) and append only `claimed_player_items` not already present in `live_equipped + live_inventory` (by `id` or `normalize_item_key(name)`), while updating `physical_stance` and `physical_context` from `updated_persona_turn_state`. When no live row exists, insert `updated_persona_turn_state`. When `claimed_player_items is None` (direct repo callers), overlay live metadata onto `updated_persona_turn_state`.
- **API Route (`backend/app/routers/campaign_routes/persona_routes.py` & `schemas_and_gate.py`):**
  - `POST /api/campaigns/{campaign_id}/persona-items` accepting `PersonaItemActionRequest` (`item`, `item_id`, `action`, `target`, `new_name`, `note`, `flags`, `lore_id`, `is_secret`, `trigger_keywords`) and returning `CampaignStateBundle`.

### FR-3: Turn Engine Wiring (Zone 4 & Gossip)
- **Item Lore & Persona Item Lore Module (`backend/app/engine/context/item_lore.py`, `lore_scope.py`, `assembler.py`):**
  - Extract `resolve_triggered_item_lore` and `_item_matches_turn_signal` from `lore_scope.py` into `backend/app/engine/context/item_lore.py` (re-exporting `resolve_triggered_item_lore` from `lore_scope.py`, `context/__init__.py`, and `phase2_context.py`) and extend it with `persona_snapshot`, `current_player_state`, `decomposed_message`, and `all_character_states`.
  - Match player persona items when `_item_matches_turn_signal` hits OR any `item.trigger_keywords` matches `signal_lower` OR `item.id in (pre_turn.revealed_persona_keys or [])`.
  - Compute `is_omniscient_player_scene = is_narrator or len(present_characters) == 0` (covering both Narrator and Solo turns) and `same_turn_reveal_audience_ids`: if `decomposed_message` is whisper-only (`not decomposed_message.public_text.strip() and decomposed_message.whispers_by_character_id`), restrict same-turn `pre_turn.revealed_persona_keys` visibility strictly to `set(decomposed_message.whispers_by_character_id.keys())`; otherwise apply to all present NPCs.
  - Inject triggered player item `note`s and linked World Artifact `lore_id`s with strict epistemic isolation:
    - If `is_omniscient_player_scene`: inject triggered player item `note` and linked World Artifact lore into `updated_shared` (deduplicated against `shared_window` and existing `updated_shared` entries).
    - If `not is_omniscient_player_scene`:
      - For public items (`not item.is_secret`): inject linked World Artifact lore into `updated_shared` (deduplicated against `shared_window`) and `note` into `updated_per_char[c.id]` for present NPCs (deduplicated against `c_window`).
      - For secret items (`item.is_secret`): inject **both** `note` and linked World Artifact lore **strictly** into `updated_per_char[c.id]` only for present NPCs whose `c_state.unlocked_persona_keys` (or `same_turn_reveal_audience_ids`-scoped `pre_turn.revealed_persona_keys`) contains `item.id`, never into `updated_shared`.
  - Also pass `same_turn_reveal_audience_ids`-scoped `revealed_persona_keys` into `build_all_character_known_personas` (via `item_lore.py` helper called from `assembler.py`) so same-turn unlocked persona items are visible in Phase 3 cognition.
- **Zone 4 Rendering (`zone4_ephemeral.py`):**
  - Requires **no edits**: `zone4_ephemeral.py:275-278` already renders all `recalled_items` (`item_lore` and `lore`), and lines `669-681` already render non-secret `current_player_state.equipped` names.
- **NPC Gossip Live Items (`backend/app/engine/clerk/gossip.py` & `stage4_movement_gossip.py`):**
  - Update `verify_prose_gossip_exchanges` to read secret item `trigger_keywords` from `current_player_state.equipped + current_player_state.inventory` when available (falling back to `persona_snapshot`), so newly added or edited campaign items can spread via NPC gossip.

### FR-4: Frontend Codex UI & API Client
- **Types & API (`frontend/src/types/persona.ts`, `frontend/src/api/campaigns.ts`):**
  - Add `lore_id?: string | null` to `PersonaItemInstance` and add `PersonaItemActionPayload` + `mutateCampaignPersonaItem(...)`.
- **Action Wiring (`useCampaignTurnActions.ts`, `CampaignModalsHost.tsx`, `WorldInspectorModal.tsx`, `WorldCodexTab.tsx`, `CodexDetailPane.tsx`, `useWorldCodexData.ts`, `worldInspectorActions.ts`):**
  - Add `handleMutatePersonaItem` in `useCampaignTurnActions.ts` and thread `onPersonaItemAction` across all inspector/codex props, including **both** `<CodexCharacterDetail kind="persona">` render sites in `CodexDetailPane.tsx` (search hit view at line 324 and Characters category view at line 507).
- **Persona Tabs & Panel (`CodexCharacterDetail.tsx` & `CampaignPersonaInventoryTab.tsx`):**
  - Rename `"Gear"` → `"Inventory"` in `CodexCharacterDetail.tsx` (`CodexPersonaSubtab` uses `"inventory"`, with safe runtime normalization if `"gear"` is passed, and update `worldCodex.test.tsx` accordingly).
  - In campaign mode (`isCampaignMode === true`), render **`Profile`** (`Bio`, `Appearance`, `Lore & Secrets`, `Media`) and **`Live`** (`Inventory`) tab rows matching the Character dossier.
  - Render `<CampaignPersonaInventoryTab>` in the `Inventory` tab:
    - Shows subtle `"Applies next turn · branch state only"` info note when editable.
    - Quick-Add form (`name` + `Carried (Secret)` / `Equipped (Public)` selector + `Add Item` button).
    - `Equipped Attire & Gear` and `Carried Inventory & Objects` sections with item cards showing badges (`Public` / `Secret`, `Permanent`, `Artifact` jump-to-lore button, `Lore Note`), quick `Equip` / `Unequip` button, and `Delete` button (with confirmation dialog if `Permanent` is flagged).
    - Clicking an item row expands its inline editor: `Name`, `Mini-Lore Note` (max 300 chars), `Visibility` (`Public` / `Secret` toggle), `Reveal Trigger Keywords` (`TagChipsInput`), `Flags` (`Permanent` with persona-accurate tooltip + `Artifact` with World Artifact `LoreNode` selector), `Save` / `Cancel`.
    - Outside campaign mode (`!isCampaignMode` or `!onPersonaItemAction`), render the clean read-only Inventory view.

### FR-5: Documentation & Verification
- Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` if any persona/inventory mechanic descriptions reference `"Gear"` or old read-only persona inventory behavior.
- Regenerate `docs/architecture/` after adding the new route and modules.
- Record planned `../cybercantina-wiki` updates in `PLAN.md` for merge-time application.
