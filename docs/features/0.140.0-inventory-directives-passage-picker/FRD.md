---
feature: inventory-directives-passage-picker
target_version: 0.140.0
document_type: frd
status: completed
last_updated: 2026-12-17
---

# Feature Requirements Document (FRD)
## Inventory UX: `+Bind` Styling, Passage Map Picker & Item Directives

**Status:** Completed (`0.140.0`)
**Branch:** `feat/inventory-directives-passage-picker`
**Scope:**
- **Backend:** `backend/app/schemas/{character/items_and_markup,persona,world/entities,turn/pre_turn}.py`, `backend/app/db/schema.sql`, `backend/app/db/migrations/{legacy_columns,versions/m0019_item_directives}.py`, `backend/app/db/{seed,repos/base}.py`, `backend/app/db/repos/{campaign_map_update,worlds/*,turns/*,campaign_lore_items/*}.py`, `backend/app/services/zcc/{ingest_worlds,campaign_ingest_structure}.py`, `backend/app/routers/campaign_routes/{schemas_and_gate,crud_and_state,persona_routes,turn_exec/phase1_to_3}.py`, `backend/app/engine/{prop_spawn,phase2_context,clerk/item_transfers,clerk/spatial_access_mutations,cognition/*,context/*,workspace_gm/character_proposal_collections}.py`
- **Frontend:** `frontend/src/types/{character,persona,world}.ts`, `frontend/src/components/{ItemUnlockLinksPicker,PlayerAccessOverridesPanel,CampaignModalsHost,SpatialTopologyView,character/CharacterInventoryTab,character/characterInspectorHelpers}.tsx` (`.ts`), `frontend/src/components/map/{BranchAccessControl,MapPropsSection,MapPropEditorCard,MapPropCampaignForm,MapDetailsDrawer,MapPassagePickerModal,passagePickerHelpers,view/TopologyDetailsRegion,drawer/LocationInspectorFooterSections}.*`, `frontend/src/components/party/{PartyManagementModal,PlayerPartySection}.tsx`, `frontend/src/components/world/{CodexCharacterDetail,codexCharacter/*,mechanics/mechanicsCatalog}.*`, `frontend/src/components/persona/personaEditorHelpers.ts`, `frontend/src/styles/{06b-map-links-stance-and-schedule,07a-modals-forms-and-auth,13e-map-canvas-controls}.css`

---

## 1. Problem Statement

Three related UX and authoring gaps affect inventory items, location props, and passage key bindings across CyberCantina:

1. **Broken `+ Bind` (and sibling `BranchAccessControl`) button styling:**
   `ItemUnlockLinksPicker.tsx` renders its `+ Bind` button with `className="ui-btn ui-btn-ghost ui-btn-compact item-unlock-links-add-btn"`. None of `.ui-btn`, `.ui-btn-ghost`, or `.ui-btn-compact` are defined in `frontend/src/styles/`, and `.item-unlock-links-add-btn` only sets `flex-shrink: 0`. As a result, `+ Bind` falls back to an unstyled browser-native `<button>`. The same undefined `ui-btn*` classes also break `Unlock` / `Lock` / `Reset` buttons in `BranchAccessControl.tsx`.
2. **Flat `<select>` scaling pain for passage bindings (`unlocks_links`):**
   Binding keys/passes to passages in multi-container worlds currently requires scanning a flat, ungrouped `<select>` in `ItemUnlockLinksPicker.tsx`. A naive "Location Picker" (picking a room like `MapLocationPickerModal`) does not match the data model because `unlocks_links` binds **edges (passages)** rather than single rooms—one room frequently has multiple exits, and cross-container edges pass through container boundaries. Authors need both container-grouped inline options and a dedicated multi-select **Passage Map Picker** modal.
3. **No structured NPC behavioral instructions on items (`Directives`):**
   Authors want items to carry handling rules for NPCs (e.g., *"Refuse to sell or surrender this heirloom"* or *"Act nervously whenever someone asks about the seal"*). Appending these rules to `item.note` (Mini-Lore) would break in the current pipeline because `item.note` is only injected on turn-signal name matches (`_item_matches_turn_signal`), gets suppressed after recent discussion (`is_lore_substantively_in_working_window`), competes in `recalled_items` budget eviction, and leaks into player-item fact blocks (`Known Player Facts & Secrets`). Furthermore, hiding Directives only when held by the player would still leak GM spoilers when inspecting NPCs in Player Mode.

---

## 2. Goals & Non-Goals

### Goals
1. **Fix `+ Bind` & `BranchAccessControl` Button Styling:** Replace nonexistent `ui-btn*` classes with CyberCantina's `.btn` design-system primitives and proper height/accent alignment across all `ItemUnlockLinksPicker` and `BranchAccessControl` surfaces.
2. **Dual Inline + Visual Passage Binding UX (`ItemUnlockLinksPicker` + `MapPassagePickerModal`):**
   - Keep the inline `<select>` + `+ Bind` row for fast one-off bindings, upgraded with container-grouped `<optgroup>` buckets.
   - Add a **"Pick on Map"** button beside the inline row opening a multi-select **`MapPassagePickerModal`** built on `SpatialTopologyCanvas`, supporting direct edge clicks, room/bundle inspection, search, direction toggles (`↔` / `→`), Fog-of-War parity, and one-shot **"Apply Bindings"**.
   - Wire `containers` into all 6 `ItemUnlockLinksPicker` surfaces.
3. **First-Class `directives` Field for Holder-Only NPC Item Handling:**
   - Persist `directives: str` (`max_length=300`) across `ItemInstance`, `PersonaItemInstance`, `LocationProp`, and `SpawnedLocationProp` so directives survive all transfers, drops, pickups, CoW forks, world saves, and `.zcc` import/export.
   - Inject non-empty `directives` **always** while held/worn by a present, co-present, remote-comms, or threshold NPC directly into **Phase 3 Cognition** and **Zone 4 Ephemeral** under a dedicated `<item_directives>` / `Item Handling Directives:` block—bypassing mention-matching, working-window dedup, and `recalled_items` eviction, and remaining completely outside Zone 1 static context.
   - Enforce clean spoiler-safe UI visibility and preservation: hidden everywhere in campaign Player Mode (`!unlockLore`); editable on NPCs and Props in GM Mode (`unlockLore`), Library Character Editor, and World Map Props; shown on Player/Persona/possessed-POV items in GM Mode **only** if already non-empty (labeled dormant while player-held); omitted from Library Persona Editor; never wiped when hidden fields are omitted from edits.

### Non-Goals
- Observer-reactive directives when an item is held by the player or lying unclaimed as a room prop (v1 is strictly **holder-only for NPCs**).
- Injecting item directives on Narrator turns or solo player turns, or when the player is possessing an NPC (`activePovActorId` / `primary_target_id` matches the NPC).
- Teaching AI Character or World creation wizards (`backend/app/wizards/`) to auto-generate `directives` (manual + Character Workspace GM Talk editable only).
- Adding prop editing to World Workspace GM Talk (`world_proposals.py` keeps `props` read-only).
- Adding `unlocks_links` editing to Character Workspace GM Talk (`character_proposal_collections.py`).
- Binding inventory items to standalone locations without edges.

---

## 3. Data Model & API Contracts

### 3.1 Backend Leaf Schemas (`directives: str = ""`, `max_length=300`)
Add `directives: str = Field(default="", max_length=300, description="...")` to:
1. `ItemInstance` (`backend/app/schemas/character/items_and_markup.py`)
2. `PersonaItemInstance` (`backend/app/schemas/persona.py`)
3. `LocationProp` (`backend/app/schemas/world/entities.py`) and inherited `SpawnedLocationProp` (`backend/app/schemas/turn/pre_turn.py`)

Sanitization & coercion in each `@model_validator(mode="before")`:
- Apply `sanitize_character_markup(..., single_line=True)` and whitespace normalization matching `note`, truncated to `300` chars.
- Legacy string coercion and missing JSON keys default cleanly to `""`.
- `LocationProp.to_item_instance(...)` must forward `directives=self.directives`.

### 3.2 SQLite Schema & Migration
- `backend/app/db/schema.sql`: Add `directives TEXT NOT NULL DEFAULT ''` to `location_props`.
- `backend/app/db/migrations/versions/m0019_item_directives.py`: Transactional migration (`version="0019_item_directives"`, `name="item_directives"`) adding `directives TEXT NOT NULL DEFAULT ''` to `location_props` if missing.
- `backend/app/db/migrations/legacy_columns.py`: Register `("directives", "TEXT NOT NULL DEFAULT ''")` for `location_props` fallback parity.
- JSON-backed columns (`characters.{equipped_json,inventory_json}`, `personas.{equipped_json,inventory_json}`, `character_states.{equipped_json,inventory_json}`, `persona_turn_states.{equipped_json,inventory_json}`, `world_state_snapshots.spawned_props_json`) store Pydantic models via JSON and inherit `directives` without extra columns.

### 3.3 Request Schemas, Repos, Lifecycle Mappers & Workspace GM Talk
- `ItemEquipToggleRequest` & `PersonaItemActionRequest` (`backend/app/routers/campaign_routes/schemas_and_gate.py`):
  - Add `directives: str | None = Field(default=None, max_length=300)`.
- Route forwarders:
  - `crud_and_state.py` (`toggle_campaign_item_equip`) forwards `"directives"` when in `req.model_fields_set`.
  - `persona_routes.py` (`mutate_campaign_persona_item`) forwards `directives=req.directives if "directives" in fields_set else UNSET`.
- Repository & prop diff-detection preservation:
  - `db/repos/campaign_lore_items/{items,persona_items,props}.py`: accept `directives: str | None | Any = UNSET`, persist on `add` / `update`, include `directives` in parent-backfill & empty-metadata checks, include `clean_prop.directives != base_match.directives` in `props.py`'s `changed` check against `base_match`, and preserve `directives` when claiming a `LocationProp`/`SpawnedLocationProp` to NPC or Persona inventory.
  - `db/repos/worlds/save_from_campaign_materialize.py`: include `p.directives` in the prop diff fingerprint tuple so directives-only prop edits count as modified on world save.
  - `db/repos/worlds/{create,read,update_graph,save_from_campaign}.py`, `db/repos/campaign_map_update.py`, `db/seed.py`, `services/zcc/{ingest_worlds,campaign_ingest_structure}.py`: include `directives` in all SQL `SELECT` / `INSERT` statements on `location_props` and `LocationProp` constructors.
  - `engine/clerk/{item_transfers,spatial_access_mutations,fog_of_war_updates}.py`, `engine/prop_spawn.py`, `routers/campaign_routes/turn_exec/phase1_to_3.py`, `db/repos/turns/{props_and_hydration,post_clerk}.py`, `db/repos/base.py`: preserve `directives` across transfers, room drops, prop claims, CoW forks (`post_clerk._overlay` and `base._overlay`), and turn hydration.
- Workspace GM Talk (`backend/app/engine/workspace_gm/`):
  - `character_proposal_collections.py` (`_validate_item`): add `"directives"` (strictly `directives`, not `unlocks_links`) to the explicit allowed-key tuple `("name", "note", "flags", "lore_id", "directives")` and sanitize `directives` via `sanitize_character_markup(..., single_line=True)`.
  - `persona_proposals.py` (`_validate_persona_item`): already preserves existing `directives` via `existing.model_dump()` when editing other keys; `world_proposals.py` keeps `props` read-only.

### 3.4 Frontend Leaf Types, API Payloads & Preservation Mappers
- `frontend/src/types/character.ts`: Add `directives?: string;` to `ItemInstance` and `directives?: string | null;` to `ItemEquipActionPayload`. Forward `directives` in `coerceItemList` (`...(typeof raw.directives === "string" ? { directives: raw.directives } : {})`).
- `frontend/src/types/persona.ts`: Add `directives?: string;` to `PersonaItemInstance` and `directives?: string | null;` to `PersonaItemActionPayload`.
- `frontend/src/types/world.ts`: Add `directives?: string;` to `LocationProp`.
- `frontend/src/components/CampaignModalsHost.tsx`: Forward `directives: it.directives ?? ""` inside `modalPersonaTurnState` (lines 126–145) when mapping possessed-POV persona snapshots.
- `frontend/src/components/character/characterInspectorHelpers.ts`: Trim & slice `directives` to 300 chars in `sanitizeInspectorItemsForSave`.
- `frontend/src/components/persona/personaEditorHelpers.ts`: Preserve `directives` in `cleanPersonaItemsForSave` (via `...it` spread, trimmed/sliced to 300 chars).

---

## 4. Passage Binding UX & `+Bind` Styling Contracts

### 4.1 `+Bind` & `BranchAccessControl` Styling
- `ItemUnlockLinksPicker.tsx`: Replace `ui-btn ui-btn-ghost ui-btn-compact item-unlock-links-add-btn` with `.btn .btn-sm` (paired with `.item-unlock-links-add-btn` / amber hover styling in `frontend/src/styles/07a-modals-forms-and-auth.css`, matching the height of `.item-unlock-links-select`).
- `BranchAccessControl.tsx`: Replace all `ui-btn ui-btn-ghost ui-btn-compact` occurrences on `Unlock` / `Lock` / `Reset` buttons with `.btn .btn-xs` (and any compact padding/alignment rules in `frontend/src/styles/06b-map-links-stance-and-schedule.css` under `.branch-access-actions`).
- Place new `MapPassagePickerModal` layout styles in `frontend/src/styles/13e-map-canvas-controls.css` to keep `07a-modals-forms-and-auth.css` (788/900 LOC) safely under the 900-LOC CSS partial ceiling.

### 4.2 `ItemUnlockLinksPicker` Inline Grouping & Modal Trigger
- Add optional props to `ItemUnlockLinksPickerProps`:
  - `containers?: readonly LocationContainer[]` (used for `<optgroup>` grouping in the inline `<select>` and passed to `MapPassagePickerModal`)
  - `visitedLocationIds?: readonly string[]` / `playerLocationId?: string | null` (optional Fog-of-War context for `MapPassagePickerModal`)
- Group candidate passage options in `<select>` by origin container (`LocationContainer` full path / name, with uncontained rooms grouped under `"World / Uncontained"` when containers exist; flat list when `containers` is empty). Keep blocked passages prioritized before open passages (`+ N open` toggle / `onlyBlockedOptions` behavior preserved).
- Render a **"Pick on Map"** button (`btn btn-sm`, `MapPin` icon) beside `+ Bind` (or in the picker header/action row) whenever `!disabled && visibleEdgeSet.length > 0`—**outside** the `candidateEdges.length > 0` guard—so users can always open the map picker to review or unbind passages even when every eligible edge is already bound.

### 4.3 Multi-Select `MapPassagePickerModal` & Container Prop Chains
- Component: `frontend/src/components/map/MapPassagePickerModal.tsx` with pure helper module `frontend/src/components/map/passagePickerHelpers.ts`.
- **Initialization & Staging:**
  - Opens with a draft copy of visible `MovementLinkOverride[]` (`visibleValue`) and keeps `hiddenSecretOverrides` untouched in memory.
  - Supports `unlockLore`, `revealedEdgeIds`, `visitedLocationIds`, `allowedLocationIds`, `edgeBlockOverrides`, `onlyBlockedOptions`, and an in-modal **"Show open passages"** toggle matching `ItemUnlockLinksPicker`.
- **Map Interaction via `SpatialTopologyCanvas` (no modifications required to `SpatialTopologyCanvas.tsx` or `CanvasEdgesLayer.tsx`):**
  - Pass `isMutatingLocked={true}` so double-clicking an edge never opens the inline distance editor (`openEdgeEditor`).
  - Highlight staged passages by passing `selectedEdgeState={{ kind: "bundle", edgeIds: stagedMatchedEdgeIds }}` and `spatialAccessContext` with `playerItems: [{ name: "Selected Key", unlocks_links: stagedVisible }]` so bound edges highlight in cyan and unlocked blocked passages show amber `KeyRound` cues.
  - **Direct Edge Click (`onSelectEdgePair`):** Clicking a single-edge pair between two visible locations toggles that passage directly in the staged selection (unless blocked-only filtering excludes open edges, in which case a status hint explains why).
  - **Bundle / Room Inspection (`onSelectEdgeBundle`, `pickerMode={true}` + `onPickerLocationClick`, search result click):** Clicking a room node, cross-container edge bundle, or search match opens an in-modal **Passage Inspector** panel listing all eligible `LocationEdge`s attached to that room or crossing that bundle so the user can toggle any passage cleanly. Container drill-down remains available for navigating inside containers.
- **Selection Tray & Commit:**
  - Displays all staged bindings as removable chips with one-way (`→`) / bidirectional (`↔`) toggle buttons (matching `.item-unlock-link-chip` semantics).
  - **"Apply Bindings"** commits `[...stagedVisible, ...hiddenSecretOverrides]` via `onConfirm(next)` and closes; **"Cancel"** / `Escape` discards staged edits.
- **All 6 Call Sites Wired (including explicit prop-drilling chains):**
  1. `CharacterInventoryTab.tsx` (`containers={selectedWorld.containers}`)
  2. `CampaignCharacterItemEditForm.tsx` (via `CampaignCharacterInventoryTab` ← `CodexCharacterDetail` using `scheduleContext?.containers`)
  3. `PersonaInventoryItemCard.tsx` (via `CampaignPersonaInventoryTab` ← `CodexCharacterDetail` using `scheduleContext?.containers`)
  4. `MapPropsSection.tsx` (World Editor) & 5. `MapPropCampaignForm.tsx` (Campaign Props): drill `allContainers` through `SpatialTopologyView.tsx` → `TopologyDetailsRegion.tsx` → `MapDetailsDrawer.tsx` → `LocationInspectorFooterSections.tsx` → `MapPropsSection.tsx` → `MapPropCampaignForm.tsx`.
  6. `PlayerAccessOverridesPanel.tsx` (Standing Passage Clearances): drill `containers` through `PartyManagementModal.tsx` → `PlayerPartySection.tsx` → `PlayerAccessOverridesPanel.tsx`.

---

## 5. Item `Directives` LLM Prompt & UI Visibility Contracts

### 5.1 Prompt Injection Semantics (Holder-Only for NPCs)
- **Shared formatter module (`backend/tach.toml` compliant):**
  - Place pure helper `format_npc_item_directives_lines(...)` / `format_npc_item_directives_block(...)` in `backend/app/engine/context/item_directives.py`, re-exported through `backend/app/engine/context/__init__.py` and `backend/app/engine/phase2_context.py` (because `tach.toml` allows `app.engine.cognition` to depend on `app.engine.phase2_context`, not directly on `app.engine.context`).
  - Sanitize each directive via `sanitize_character_markup(..., single_line=True)` when rendering so XML-like delimiters cannot break `<item_directives>` blocks while comparison symbols remain intact.
- **Active condition:** Strictly when an NPC whose ID is **not** the active player-controlled POV actor (`character.id != primary_target_id`) holds/wears an item (`equipped` or `inventory`) with non-empty `directives.strip()`.
- **Dormant condition:** Never injected when held by the player (`PersonaRecord` / `PersonaTurnStateSnapshot`), held by a possessed POV NPC (`character.id == primary_target_id`), or lying unclaimed as a `LocationProp` / `SpawnedLocationProp`.
- **No Zone 1 bloat / zero empty cost:** If an NPC holds no items with `directives`, emit **0 bytes / 0 lines**. Never add `directives` to Zone 1 static character definitions.
- **Separate from `item.note`:**
  - Never append `directives` to `item.note`, never pass it through `resolve_triggered_item_lore` / `item_lore.py`, never subject it to `is_lore_substantively_in_working_window` or `pack_recalled_items_to_budget`, and never include it in `Known Player Facts & Secrets` (`cognition/runner.py`).
- **Injection targets (Cognition + all Zone 4 NPC blocks):**
  - **Phase 3 Cognition:**
    - `backend/app/engine/cognition/runner.py` (standard scene cognition): under `Available Physical Affordances` (own equipped/carried items), render `Item Handling Directives:` bullets for each held item with non-empty `directives`.
    - `backend/app/engine/cognition/remote_comms.py` & `backend/app/engine/cognition/threshold.py`: render the same block under `Own Physical Possessions` when non-empty.
  - **Zone 4 Ephemeral (Phase 4 Prose):**
    - Active NPC speaker: `backend/app/engine/context/zone4_ephemeral.py` inside `<character_equipment_and_goals>` (`<item_directives>` block, guarded against `is_narrator`, `is_solo`, and `character.id == primary_target_id`).
    - Co-present NPCs in room: `backend/app/engine/context/prompt_blocks.py::format_zone4_co_present_section` inside `<other_characters_in_room>` for each co-present NPC (excluding `primary_target_id`) holding items with non-empty `directives`.
    - Off-site remote-comms NPCs: `backend/app/engine/context/remote_comms.py::format_zone4_remote_comms_block` inside `<remote_participant>`.
    - Behind-barrier threshold NPCs: `backend/app/engine/context/threshold.py::_format_threshold_participant_entry` inside `<threshold_participant>`.

### 5.2 UI Visibility, Editing & Hidden-Directives Preservation Matrix

| Surface | Context / Mode | Visibility & Editability |
| :--- | :--- | :--- |
| **Library Character Editor** (`CharacterInventoryTab`) | Out-of-campaign authoring | Always visible & editable (collapsed indicator pill + expanded `Directives` textarea, `0/300`) |
| **World Map Props** (`MapPropsSection` / `MapPropEditorCard`, `mode="editor"`) | Out-of-campaign authoring | Always visible & editable |
| **Library Persona Editor** (`PersonaEditorModal`) | Out-of-campaign authoring | Omitted from UI; `cleanPersonaItemsForSave` preserves any existing `directives` untouched |
| **Campaign — Player Mode (`!unlockLore`)** | NPCs, Props, Persona, Possessed POV | **Hidden everywhere** (no badge, no preview, no field) |
| **Campaign — GM Mode (`unlockLore`) on NPC** | `CampaignCharacterInventoryTab` + `CampaignCharacterItemEditForm` (when `character.id !== activePovActorId`) | Always visible & editable |
| **Campaign — GM Mode (`unlockLore`) on Props** | `MapPropsSection` (`mode="campaign"`) + `MapPropCampaignForm` | Always visible & editable |
| **Campaign — GM Mode (`unlockLore`) on Player / Possessed POV** | `PersonaInventoryItemCard`, and `CampaignCharacterInventoryTab` when `character.id === activePovActorId` | **Hidden when `directives` is empty**; shown as editable **"NPC Directives (dormant while player-held)"** + subtle dormant pill **only when non-empty** |

**Hidden-Directives Preservation Invariant:**
Whenever the `Directives` field is hidden from the UI (e.g., Player Mode on any item, or GM Mode on an empty player/possessed-POV item), saving unrelated edits (`name`, `note`, `flags`, `lore_id`, `unlocks_links`) **MUST omit `directives`** from partial PATCH/POST payloads (`ItemEquipActionPayload`, `PersonaItemActionPayload` → backend `directives=UNSET`) or carry forward existing `item.directives` unchanged on full-list saves (`MapPropsSection` / `cleanPersonaItemsForSave` / `sanitizeInspectorItemsForSave`) so hidden GM directives are never erased.

---

## 6. Acceptance Criteria

1. `+ Bind` in `ItemUnlockLinksPicker` and `Unlock`/`Lock`/`Reset` in `BranchAccessControl` render with `.btn` styling (zero occurrences of `ui-btn` remaining).
2. `ItemUnlockLinksPicker` groups passage candidates by container when `containers` is provided and keeps `"Pick on Map"` accessible whenever `!disabled && visibleEdgeSet.length > 0` across all 6 surfaces.
3. `MapPassagePickerModal` allows toggling edges directly, inspecting a room/bundle/search match's passages, flipping `↔`/`→`, and committing via `"Apply Bindings"` while preserving Fog-of-War secret filtering and hidden secret bindings.
4. `directives` round-trips losslessly across SQLite (`location_props`), `ItemInstance`, `PersonaItemInstance`, `SpawnedLocationProp`, item transfers, room drops, prop claims, CoW forks, world saves, `.zcc` import/export, `CampaignModalsHost` POV mapping, and Character Workspace GM Talk.
5. Non-empty `directives` on NPC-held items appear in Phase 3 Cognition (standard, remote comms, threshold) and Zone 4 Ephemeral (active speaker, co-present room NPCs, remote-comms participants, threshold participants) without mention triggers or working-window suppression, and never appear for player/Persona-held, possessed-POV, Narrator, Solo, or unclaimed Prop items.
6. Campaign UI strictly obeys the Player Mode spoiler gate, the GM Mode dormant-only player-item display rule, and the Hidden-Directives Preservation Invariant (editing an item's name/note/flags in Player Mode never clears hidden `directives`).
7. All backend, frontend, architecture, code-budget, and clean-room `tsc` checks pass.
