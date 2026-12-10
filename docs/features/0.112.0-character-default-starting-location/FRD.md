---
feature: character-default-starting-location
target_version: 0.112.0
document_type: frd
status: completed
last_updated: 2026-12-10
---

# Feature Requirements Document (FRD)
## Default Starting Location for World-Linked Characters

**Status:** Completed (`0.112.0`)

---

## 1. Executive Summary & Problem Statement

### 1.1 Problem Statement
Characters in CyberCantina can be associated with a **Home World** (`characters.world_id`), and worlds can designate secondary rooms as **Character Starting Locations** (`location_nodes.is_character_starting_location`). However, characters currently have no attribute specifying *which* location in their linked world they natively start in.

As a result:
- Every time a player starts a new campaign in Step 3 (`NewCampaignPartiesStep.tsx`), all solo characters default to the **Player Starting Location** (`is_starting_location`), forcing the player to manually relocate recurring NPCs to their canonical haunts or workstations on every campaign launch.
- World-character pairings lack an authorable "home room" anchor in the Character Inspector, Character Wizard, Workspace Neuromancer GM, and World Map Editor.

### 1.2 Proposed Solution
Introduce an optional, nullable `default_starting_location_id` attribute on characters linked to a world, surfaced cleanly during New Campaign setup and character/world authoring—with **zero Zone 1 KV-cache overhead** (pure catalog/setup metadata, never injected into per-turn system prompts):

1. **World-Anchored Character Attribute:** Characters with a `world_id` may set `default_starting_location_id` to any base location flagged `is_character_starting_location = true` in that world (`null` means *"Follow Player Starting Location (default)"*).
2. **New Campaign Step 3 Pre-Fill & Override UX:** When starting a campaign, solo characters linked to the selected world automatically pre-select their valid `default_starting_location_id` on Step 3 with a subtle `Default` indicator, while allowing manual overrides (including moving them back to the Player Starting Location) and clean reversion when leaving a party.
3. **Cross-Entity Integrity & Portability:** World edits (in-place and Copy-on-Write forks), container conversions, showcase seed updates, character `world_id` changes, version restores, and `.zcc` import/export safely remap, validate, strip, or clear `default_starting_location_id`.

---

## 2. Data Model & Validation Semantics

### 2.1 Persistence & Schema Contracts
- **SQLite (`backend/app/db/schema.sql` & `m0005_character_default_starting_location.py`):**
  - Add `default_starting_location_id TEXT NULL REFERENCES location_nodes(id) ON DELETE SET NULL` to `characters`.
- **Pydantic Schemas (`backend/app/schemas/character/records.py`, `__init__.py`):**
  - Add `default_starting_location_id: str | None = None` to `_CharacterFieldsBase` (inherited by `CharacterWizardDraft`, `CharacterRecord`, and `CharacterUpdatePayload`).
  - Add `"default_starting_location_id"` to `CANONICAL_CHARACTER_RECORD_KEYS` so it is never copied into `unsupported_fields_json`.
  - Include `default_starting_location_id` in `character_versions.data_json` snapshots when creating, updating, or seeding characters.
- **TypeScript Types (`frontend/src/types/character.ts`):**
  - Add `default_starting_location_id?: string | null;` to `CharacterWizardDraft` and `CharacterRecord`.

### 2.2 Validation Rules (`null` vs Explicit Room)
- **`None` (`null`):** Means **"Follow Player Starting Location (default)"**. Valid for both standalone (`world_id = null`) and world-linked characters.
- **Non-null `default_starting_location_id`:**
  1. Requires `world_id` to be non-null (standalone characters cannot set a default starting location; raises `400`/`422` via `DomainBadRequestError` / `HTTPException`).
  2. Must reference a **base** location (`created_at_turn_id IS NULL AND superseded_at_turn_id IS NULL`) belonging to `world_id`.
  3. Must have `is_character_starting_location = 1` and `is_starting_location = 0` (the Player Starting Location cannot be explicitly pinned; use `null` instead).
- **World Switch / Clear on Character Update:**
  - When updating a character (`PUT /api/characters/{character_id}`) and changing or clearing `world_id` (`"world_id" in payload.model_fields_set`), any `default_starting_location_id` that does not belong to the new `world_id` is cleared to `None` (mirroring foreign artifact `lore_id` stripping).
  - Clearing `default_starting_location_id` (`""` → `None` or explicit `None` in `"default_starting_location_id" in payload.model_fields_set`) persists `NULL` even when `world_id` is unchanged.
- **Showcase Data (`backend/app/db/showcase_data/the_green_lie/character.json` & `seed.py`):**
  - Built-in showcase character *Yulia Halim* remains `default_starting_location_id = None`, because her opening scene (`initial_message`) takes place at *The Green Lie*'s Player Starting Location (`Main Floor`).

---

## 3. New Campaign Setup UX & Backend Contract

### 3.1 Step 2 (`NewCampaignSetupSteps.tsx`)
- Unchanged. Default starting locations surface on **Step 3** only; Step 2 character cards keep their existing layout and world badges.

### 3.2 Step 3 — Solo Characters (`NewCampaignPartiesStep.tsx`, `useNewCampaignState.ts`, `newCampaignHelpers.ts`)
- **Initial Resolution:** A solo character uses `character.default_starting_location_id` if and only if:
  1. `character.world_id === selectedWorld.id`, AND
  2. `character.default_starting_location_id` matches a location in `charStartingLocs` (i.e., `is_character_starting_location === true && !is_starting_location` in `selectedWorld`).
  - Otherwise (no default, standalone, or linked to a different world), the character defaults to `startLocId` (the Player Starting Location).
- **`Default` Visual Indicator:** When a solo character is currently placed at their valid `default_starting_location_id` (not overridden), display a subtle `Default` pill/badge next to their location selector so the player immediately sees why they are starting outside the player's hub (and why Step 4 Character Greeting may be disabled if nobody is co-located with the player).
- **Manual Overrides:**
  - Players can freely pick any location in `availableSpawnLocations` (`[startingLoc, ...charStartingLocs]`) for any solo character—including explicitly moving a character with a default back to `startLocId` (Player Starting Location).
  - Moving a character back to `startLocId` must stick (must not snap back to their default). Selecting their `default_starting_location_id` again restores the `Default` state.
- **Party Toggles & Deletions:**
  - Checking **"Your Party"** moves the character into the player's party at `startLocId`. Unchecking them returns them to their `default_starting_location_id` (if valid in `selectedWorld`) or `startLocId`.
  - Adding a character to a draft **NPC Party** places them at the party's location; deleting that NPC party or removing the member returns them to their `default_starting_location_id` (if valid in `selectedWorld`) or `startLocId`.
- **World Switching (Step 1):** Switching `selectedWorldId` re-evaluates defaults for the newly selected world cleanly (and switching back to a character's linked world applies their default again unless manually overridden).

### 3.3 Step 3 — NPC Party Builder (`NewCampaignNpcPartyBuilder.tsx`)
- When selecting 2+ members in the **New Starting NPC Party** builder, if **all** currently chosen builder members share the **same** valid `default_starting_location_id` in `selectedWorld` and the user has **not** manually changed the builder's location dropdown since opening/resetting the builder, auto-select that shared location.
- If members have different defaults, none, or the user has manually selected a location in the builder, preserve the user's choice / `startLocId`.

### 3.4 Step 4 & Backend `POST /api/campaigns` Contract
- **Step 4 (`NewCampaignReviewStep.tsx`):** `effectiveLocations` uses each character's resolved starting location (manual override > party location > valid `default_starting_location_id` > `startLocId`). Accordingly, `coLocatedCharacters`, `reconcileOpeningFocus`, and `effectiveNarrativeVoice` automatically stay consistent without special-casing Step 4.
- **Backend `POST /api/campaigns` (`crud_and_state.py`, `campaigns.py`):** Pre-fill stays in the New Campaign UI only. When `character_locations` omits a character in direct API calls (including `WizardModals`'s *"Immediately start a campaign"* shortcut), the backend continues defaulting omitted characters to `start_loc.id` so existing API callers and `start_focus="character"` flows never receive unexpected HTTP 422 rejections.

---

## 4. Authoring, Mid-Campaign & World Editor Surfaces

### 4.1 Character Base Tab (`CharacterBaseTab.tsx`, `CharacterInspectorModal.tsx`, `WizardModals.tsx`)
- Add a **Default Starting Location** `<select>` alongside **Home World Association** on `CharacterBaseTab`:
  - **When `world_id` is empty (Standalone):** Disabled or omitted with clear helper text (*"Link a Home World above to assign a default starting location"*).
  - **When `world_id` is set and the world has >= 1 `is_character_starting_location` room:** Options are `"Player Starting Location (Default)"` (`value=""`) followed by each flagged `is_character_starting_location` room in that world.
  - **When `world_id` is set and the world has 0 `is_character_starting_location` rooms:** Disabled select with `"Player Starting Location (Default)"` and inline guidance (*"No Character Starting Locations flagged on this world yet — mark rooms in the World Map Editor"*).
  - **When `default_starting_location_id` is set on a draft/record whose location is missing from the world's current character-start list:**
  - In editable mode (`readOnly={false}`), show a clear fallback/warning option or normalize cleanly to `""` on world change.
  - In read-only mode (`readOnly={true}`, e.g., viewing historical `character_versions` snapshots), display `"Previous / removed location"` rather than a raw `loc_*` ID or falsely displaying `"Player Starting Location (Default)"`.
- Changing or clearing `world_id` in `CharacterBaseTab` / `CharacterInspectorModal` immediately clears `default_starting_location_id` to `null`.
- Note: `WizardModals` stores `worldId` separately from `draft` before commit, and `CharacterBaseTab` inside `WizardModals` passes `data={draft}` (`draft.world_id` must be synchronized with `WizardModals`'s `worldId` state so editing `world_id` / `default_starting_location_id` in the Wizard review step works identically to the Inspector).

### 4.2 Workspace Neuromancer GM (`character_proposals.py`, `context_builder.py`, `tools.py`, `map_view.py`, `tool_schemas.py`)
- Allow `propose_asset_changes(kind="character", ...)` to edit `field="default_starting_location_id"` (`op="set"`):
  - Accepts `null` or `""` to clear back to Player Starting Location, or a location ID or exact case-insensitive location name belonging to the character's linked `world_id`.
  - Validates both when building the proposal AND when applying via `apply_character_proposal` that the character has a `world_id` and the target location exists in that world's base graph with `is_character_starting_location = true`.
  - Represent `before` / `after` on `WorkspaceGmChangeItem` as `{"id": loc.id, "name": loc.name}` (or `null` when cleared) with `value_kind="object"`, `editable_inline=False`, `nullable=True` so `formatProposalValueSummary` (`workspaceGmProposalHelpers.ts`) renders human-readable room names (and `"— (empty)"`) instead of opaque `loc_*` IDs with zero frontend diff changes.
- Update `serialize_character_detail(char, world=...)` (`context_builder.py`, called from both `context_builder.py` and `tools.py`) to include `default_starting_location_id`, resolved room name, and `available_character_starting_locations: [{"id", "name"}]` from the linked world, and update `map_view.py` to surface `is_character_starting_location` on locations so Neuromancer can discover valid starting rooms.
- Include `default_starting_location_id` in `compute_character_snapshot_hash` (`proposals_common.py`) for optimistic concurrency protection.
- Keep AI Character Wizard (`char_gen`) LLM drafting manual-only in v1.

### 4.3 Mid-Campaign Add Character (`AddCampaignCharacterModal.tsx`)
- Keep pre-selecting the player's current room (`activeLocationId` / `defaultLocationId`) when opening the modal or selecting a character.
- When the selected character has `world_id === bundle.campaign.world_id` and a `default_starting_location_id` matching an entry already present in `selectableLocations` (which enforces Player-Mode reachability when `!unlockLore`), append `" (Character Default)"` to that `<option>` label so users can easily spot and choose it without leaking secret locations. When a campaign runs on an older CoW-forked world (`char.world_id !== bundle.campaign.world_id`), `(Character Default)` is cleanly omitted (no cross-fork false matches).

### 4.4 World Map Editor (`LocationInspectorForm.tsx`, `MapDetailsDrawer.tsx`, `SpatialTopologyView.tsx`, `WorldInspectorModal.tsx`, `AppModals.tsx`)
- In the World Map Editor (`mode === "editor"`), when inspecting a location node, display a subtle inline note if one or more active characters linked to this world (`c.world_id === world.id && !c.pending_deletion`) have `default_starting_location_id === selectedLocation.id` (e.g., *"Default starting location for: Aria Voss, Marcus Hale. Unchecking or deleting this room clears their default on save."*).

---

## 5. Cross-Entity Lifecycle & Portability

1. **World Graph Saves (`backend/app/db/repos/worlds/update.py`, `update_graph.py`, `world_locations.py`):**
   - On both in-place edits (`reuse_ids=True`) and Copy-on-Write forks (`reuse_ids=False`), snapshot active characters' `(id, default_starting_location_id)` **before** deleting `location_nodes` (`DELETE FROM location_nodes ...`), then remap via `loc_id_map` and clear to `NULL` if the room was deleted, promoted to `is_starting_location = true`, or had `is_character_starting_location` unchecked.
   - `convert_location_to_container` wraps a Level 0 location inside a new Level 1 container while keeping that location node as the container's Level 0 entry/exit portal (preserving `is_character_starting_location`) and delegating to `update_world`, so `default_starting_location_id` is **preserved/remapped** onto that portal room rather than cleared.
2. **Seed Updates (`backend/app/db/seed_updates.py`):**
   - In `update_seeded_world_for_user`, for `mode == "replace"` (and unmodified seeded characters in `mode == "copy_and_update"`), `_populate_green_lie_world_rows` mints fresh location IDs with no old-to-new ID map, so `default_starting_location_id` remaps **by normalized location name** against valid `is_character_starting_location` rooms in the updated world (matching artifact `lore_id` remapping by title). For `mode == "copy_and_update"` with `active_campaigns > 0`, custom/edited characters moved to the preserved copy remap via `_clone_world_snapshot_for_copy`'s `id_remap` (clearing any room that is no longer a valid character starting location).
3. **Character Version Restore (`backend/app/db/repos/character_versions.py`):**
   - When restoring a historical snapshot (`restore_character_version`), validate `snap.default_starting_location_id` against `snap.world_id`'s current base `is_character_starting_location` rooms; if stale, deleted, or unflagged, silently clear to `None` before `UPDATE`/`INSERT` so restore never fails a foreign-key constraint or stores a dangling ID.
4. **`.zcc` Export & Import (`backend/app/services/zcc/exporter.py`, `ingest_personas_characters.py`):**
   - **Export:** If `char.world_id not in exported_world_ids` (standalone character export without its linked world), strip `char_data["default_starting_location_id"] = None`. When the linked world *is* included in the `.zcc` bundle, preserve the exported location ID.
   - **Import:** On bundle import, remap `raw_default_loc_id` through `id_remap`; if `new_world_id` is `None` or the remapped location ID does not exist as a valid base `is_character_starting_location` in `new_world_id`, fall back cleanly to `None`.

---

## 6. Explicit Non-Goals
- No AI Character Wizard (`char_gen`) LLM auto-suggestion of `default_starting_location_id` in v1.
- No changes to New Campaign Step 2 character cards.
- No Zone 1 static system prompt injection (pure setup/catalog metadata).
- No server-side fallback in `POST /api/campaigns` when `character_locations` omits characters.
- No live-linked mid-campaign relocation changes (`AddCampaignCharacterModal` still defaults to the player's current room, only labeling the default option when reachable).
