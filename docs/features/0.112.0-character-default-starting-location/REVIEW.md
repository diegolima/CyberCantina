---
feature: character-default-starting-location
target_version: 0.112.0
document_type: review
status: completed
last_updated: 2026-12-10
---

# Pre-Implementation Review — Default Starting Location for Characters

**Status:** Completed (`0.112.0`)  
**Builds On:**
- [FRD.md](./FRD.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. In-Place World Updates Would Silently Wipe a `ON DELETE SET NULL` Foreign Key
- **Trap:** In `backend/app/db/repos/worlds/update.py:64-93`, `update_world` orchestrates `_prepare_world_update_target_conn` -> `_replace_world_containers_and_locations_conn` -> `_replace_world_edges_and_repoint_chars_conn`. When `reuse_ids == True` (no active campaigns reference the world), `_prepare_world_update_target_conn` (`backend/app/db/repos/worlds/update_graph.py:97`) executes:
  ```sql
  DELETE FROM location_nodes WHERE world_id = ? AND created_at_turn_id IS NULL
  ```
  **before** `_replace_world_containers_and_locations_conn` re-inserts the updated locations. Because SQLite runs with `PRAGMA foreign_keys = ON`, defining `default_starting_location_id TEXT NULL REFERENCES location_nodes(id) ON DELETE SET NULL` on `characters` will cause SQLite to **immediately set `characters.default_starting_location_id = NULL` for every linked character on every world edit**—even if the user only edited the world name or lore! Additionally, `update_seeded_world_for_user` (`backend/app/db/seed_updates.py:607`) runs the exact same `DELETE FROM location_nodes` in `mode == "replace"` with `active_campaigns == 0`.
- **Mitigation:**
  - In `backend/app/db/repos/worlds/update_graph.py`, snapshot `SELECT id, default_starting_location_id FROM characters WHERE world_id = ? AND pending_deletion = 0 AND default_starting_location_id IS NOT NULL` **before** line 95 (`DELETE FROM location_edges` / `DELETE FROM location_nodes`), and reconcile inside `_replace_world_edges_and_repoint_chars_conn` for **both** `reuse_ids=True` and `reuse_ids=False`: map each snapshotted `default_starting_location_id` via `loc_id_map`, verify the mapped location is a base `is_character_starting_location = 1 AND is_starting_location = 0` row on `target_world_id`, and otherwise clear it to `NULL`.
  - Note on `convert_location_to_container` (`backend/app/db/repos/world_locations.py:183-247`): it wraps a Level 0 location inside a new Level 1 container while keeping that location node as the container's Level 0 entry/exit portal (preserving `is_character_starting_location`) and delegates to `update_world`—so `default_starting_location_id` is **preserved/remapped** onto that portal room rather than cleared.
  - In `backend/app/db/seed_updates.py` (`update_seeded_world_for_user`): select `default_starting_location_id` on `linked_chars` and snapshot `old_loc_name_by_id` before line 607 (`DELETE FROM location_nodes`). Because `_populate_green_lie_world_rows` mints fresh location IDs with no old-to-new `id_remap`, remap `default_starting_location_id` **by normalized location name** in `_remap_characters_for_updated_world` against valid `is_character_starting_location` rooms in `target_world_id` (mirroring artifact `lore_id` remapping by title). For `mode == "copy_and_update"` with `active_campaigns > 0`, capture `copy_id_remap = _clone_world_snapshot_for_copy(...)` and remap `custom_or_edited_chars` via `copy_id_remap`.

### 2. Zero-Headroom & Tight CI Code-Size Budgets (`scripts/code_budget_baseline.json`)
- **Trap:** Several core files and functions in this feature's path sit at or very near CI ceilings enforced by `scripts/check_code_budgets.py --check`:
  - `backend/app/db/repos/character_versions.py`: **1173 / 1173 LOC** (**0 lines** of file headroom), `update_character`: **494 / 494 LOC** (**0 lines** of method headroom), `restore_character_version`: **256 / 256 LOC** (**0 lines** of method headroom).
  - `backend/app/db/repos/characters.py::CharactersMixin.create_character_from_draft`: **187 / 187 LOC** (**0 lines** of method headroom).
  - `backend/app/routers/characters.py`: **912 / 913 LOC** (**1 line** of file headroom).
  - `frontend/src/components/WizardModals.tsx`: **833 / 833 LOC** (**0 lines** of file headroom).
  - `frontend/src/components/newCampaign/NewCampaignPartiesStep.tsx`: **793 / 800 LOC** (**7 lines** of headroom).
  - `frontend/src/components/character/CharacterInspectorModal.tsx`: **1033 / 1047 LOC** (**14 lines** of headroom).
  - `frontend/src/components/SpatialTopologyView.tsx`: **774 / 800 LOC** (**26 lines** of headroom) and `frontend/src/components/AppModals.tsx`: **769 / 800 LOC** (**31 lines** of headroom).
  - `frontend/src/components/newCampaign/useNewCampaignState.ts`: **736 / 800 LOC** (64 lines), `frontend/src/components/map/drawer/LocationInspectorForm.tsx`: **730 / 800 LOC** (70 lines), `frontend/src/components/inspector/AddCampaignCharacterModal.tsx`: **721 / 800 LOC** (79 lines).
- **Mitigation:**
  - Place new DB validation, sanitization, and world-remap helpers in `backend/app/db/repos/base.py` (currently `654 LOC`, 146 lines below 800) or a focused helper module (e.g. `backend/app/db/repos/character_starting_locations.py`). Keep `character_versions.py` strictly `<= 1173` LOC, `update_character` `<= 494` LOC, `restore_character_version` `<= 256` LOC, and `create_character_from_draft` `<= 187` LOC by delegating validation and snapshot dict assembly to helpers.
  - Rely on `http_error_boundary` (`backend/app/routers/error_boundary.py:60-64`), which already maps `ValueError` -> `400 DomainBadRequestError`, so `backend/app/routers/characters.py` needs **0 LOC growth** (rely on `acreate_character_from_draft` / `aupdate_character` validation; only clear `default_starting_location_id` if an `importedWorldDraft` flow requires it).
  - Keep `WizardModals.tsx` strictly `<= 833` LOC by extracting any draft/world sync helper logic or keeping inline edits strictly net-zero LOC.
  - Extract the Step 3 solo character row UI out of `NewCampaignPartiesStep.tsx` into a dedicated `frontend/src/components/newCampaign/NewCampaignSoloRow.tsx`, dropping `NewCampaignPartiesStep.tsx` comfortably below `700 LOC`.
  - Compute `defaultStartingCharsByLocationId` via a pure helper in `frontend/src/utils/characterWorldFilter.ts` so `AppModals.tsx` adds only 1–2 lines, and keep `SpatialTopologyView.tsx` threading minimal (`<= 800 LOC`).
  - Keep changes to `CharacterInspectorModal.tsx` compact (trimming equivalent blank/redundant lines if needed) and verify `backend/.venv/bin/python scripts/check_code_budgets.py --check` immediately after edits.

### 3. Hidden CoW / Payload Construction Call Sites (`_ensure_writable_character_id` & `apply_character_proposal`)
- **Trap:** Two internal call sites manually construct `CharacterUpdatePayload` (or the dict passed to `CharacterUpdatePayload.model_validate`) field-by-field from `orig` rather than via `orig.model_dump()`:
  - `backend/app/db/repos/characters.py:518-555` (`_ensure_writable_character_id`, invoked when uploading portraits/gallery media onto campaign-used characters).
  - `backend/app/engine/workspace_gm/character_proposals.py:412-443` (`apply_character_proposal`).
  If `"default_starting_location_id"` is omitted in either place, it won't be in `payload.model_fields_set` (or will default to `None` when `orig.world_id` is passed cleanly if handled via `model_fields_set`, or could silently wipe `orig.default_starting_location_id` if `data` omits it).
- **Mitigation:**
  - Explicitly pass `default_starting_location_id=orig.default_starting_location_id` in `characters.py:_ensure_writable_character_id` AND `"default_starting_location_id": orig.default_starting_location_id` in `character_proposals.py:apply_character_proposal` `data`.
  - Add targeted regression tests verifying that a media-upload CoW fork (`_ensure_writable_character_id`) and an unrelated Workspace GM character proposal preserve `default_starting_location_id`.

### 4. `CharacterUpdatePayload` Clearing Semantics (`world_id` & `default_starting_location_id`)
- **Trap:** In `backend/app/db/repos/character_versions.py:329`, `update_character` currently computes:
  ```python
  target_world_id = payload.world_id if payload.world_id is not None else orig.world_id
  ```
  Notice that if a caller sends `{"world_id": null}` (switching a character back to *Standalone* via API or Inspector), `payload.world_id` is `None`, so `character_versions.py:329` currently **preserves `orig.world_id`** instead of clearing it! Similarly, if `"default_starting_location_id"` is explicitly passed as `None` (or `""`) in `payload`, a naive `payload.default_starting_location_id or orig.default_starting_location_id` fallback would fail to clear it.
- **Mitigation:**
  - Use `payload.model_fields_set` cleanly:
    - `target_world_id = payload.world_id if "world_id" in payload.model_fields_set else orig.world_id` (note: check existing callers/tests—`CharacterInspectorModal.tsx:445` always sends `world_id: worldId || null`, and `character_proposals.py:413` always passes `"world_id": orig.world_id`; verify all backend tests calling `update_character` with omitted `world_id` keep `orig.world_id` because `"world_id"` is not in `model_fields_set`!).
    - `raw_default_loc = payload.default_starting_location_id if "default_starting_location_id" in payload.model_fields_set else orig.default_starting_location_id`.
    - Normalize empty strings to `None`. If `target_world_id != orig.world_id`, automatically clear `raw_default_loc` to `None` unless the caller explicitly supplied a valid `default_starting_location_id` for the *new* `target_world_id` in the same update payload.
    - Validate `target_default_loc_id` via `_validate_world_character_starting_location_id(conn, target_world_id, raw_default_loc)` and include `target_default_loc_id != orig.default_starting_location_id` in `char_changed` so `seed_modified` updates accurately.

### 5. `WizardModals.tsx` `worldId` vs `draft.world_id` Synchronization & Read-Only History Fallback
- **Trap:** In `frontend/src/components/WizardModals.tsx:231,262,540-546`, `World` selection lives in `WizardModals`'s separate `worldId` state (`useState`) rather than on `CharacterWizardDraft` (because `CharacterWizardDraft` previously didn't carry `world_id` in TypeScript—even though `CharacterBaseTab` accepts `data: CharacterBaseData` with `world_id?: string | null`). Passing `data={draft}` to `<CharacterBaseTab>` in `WizardModals.tsx:541` currently renders `"Standalone"` in the review step even when `worldId` was chosen on Step 1! Furthermore, when committing a SillyTavern import with `importedWorldDraft` (`WizardModals.tsx:248-258`), the world is newly created on commit so any stale `default_starting_location_id` must not carry over. Separately, when `CharacterBaseTab` renders with `readOnly={true}` (e.g., viewing historical `character_versions` snapshots), a deleted/old `default_starting_location_id` would look blank or display a raw ID without an explicit fallback label.
- **Mitigation:**
  - In `WizardModals.tsx`, pass `data={{ ...draft, world_id: worldId || null }}` into `<CharacterBaseTab>` and handle `upd.world_id !== undefined` in `onChange` by updating `setWorldId(upd.world_id ?? "")` and clearing `default_starting_location_id: null`. Also reset `default_starting_location_id: null` if `importedWorldDraft` is set, on SillyTavern `importedWorldDraft` commit, or if `worldId` changes on Step 1 before committing.
  - In `CharacterBaseTab.tsx` when `readOnly={true}`: if `data.default_starting_location_id` is set and missing from the linked world's `is_character_starting_location` rooms, display `"Previous / removed location"`.
  - Ensure `backend/app/routers/characters.py` (`wizard_commit_character`) passes `draft.default_starting_location_id` through to `acreate_character_from_draft`, validating it against `world_id` cleanly via `http_error_boundary` (`ValueError` -> `400`).

### 6. Step 3 `charLocationMap` Sparse Override vs Default Semantics
- **Trap:** Today, `NewCampaignPartiesStep.tsx:590-595` deletes `charLocationMap[ch.id]` whenever the user selects `startLocId`. If defaults are applied lazily whenever `charLocationMap[ch.id]` is absent, manually moving a character *back* to `startLocId` (Player Starting Location) would delete their key and cause them to immediately snap back to `default_starting_location_id`!
- **Mitigation:**
  - Define an explicit pure resolver in `newCampaignHelpers.ts`:
    - `resolveCharacterDefaultLocationId(char, selectedWorld, charStartingLocs)`: returns `char.default_starting_location_id` if `selectedWorld && char.world_id === selectedWorld.id && charStartingLocs.some((l) => l.id === char.default_starting_location_id)`, else `""`.
    - `charLocationMap` stores **explicit manual overrides** only (meaning `charLocationMap[cid]` can legitimately equal `startLocId` if the character has a non-empty default!).
    - On `<select>` `onChange`: if `nextLid === characterDefaultLocId` (or `!characterDefaultLocId && nextLid === startLocId`), `delete copy[ch.id]` (restoring the `Default` state); otherwise set `copy[ch.id] = nextLid`.
  - When a character is checked into **Your Party** or added to an **NPC Party**, delete `charLocationMap[cid]`; when they later leave that party, `charLocationMap[cid]` is absent, so `resolveCharacterEffectiveLocations` automatically reverts them to `characterDefaultLocId || startLocId`.
  - Update `resolveCharacterEffectiveLocations` and `reconcileStateOnWorldChange` in `newCampaignHelpers.ts` (and `buildCreateCampaignPayload` in `newCampaignInitializers.ts`) to accept `selectedCharacters` / `selectedWorld` so Step 3, Step 4 (`coLocatedCharacters`), and the submitted `character_locations` payload always agree.

### 7. Step 3 NPC Party Builder Manual-Override Guard & `NewCampaignModal.tsx` Wiring
- **Trap:** Auto-selecting a shared default location when the user picks 2+ members in `NewCampaignNpcPartyBuilder` could overwrite a location the user already explicitly selected in the builder dropdown if they later toggle a 3rd member who happens to share a different or matching default. Additionally, `NewCampaignModal.tsx:209-219` currently defines `onOpenNpcBuilder` inline and passes `onChangeBuilderLocationId={s.setNpcBuilderLocationId}` directly instead of wrapping them in `useNewCampaignState`.
- **Mitigation:**
  - Track `hasManualNpcBuilderLocation` (boolean state in `useNewCampaignState.ts`, reset to `false` on `openNpcBuilder`, `resetNpcBuilder`, and `handleWorldChange`; set to `true` in `handleChangeBuilderLocationId`).
  - Update `NewCampaignModal.tsx:209-219` to wire `onOpenNpcBuilder={s.openNpcBuilder}` and `onChangeBuilderLocationId={s.handleChangeBuilderLocationId}` so the manual-override flag is actually set and reset.
  - Whenever `npcBuilderMemberIds` changes while `showNpcBuilder && !hasManualNpcBuilderLocation`, compute `sharedDefault = resolveSharedDefaultLocationId(memberChars, selectedWorld, charStartingLocs)` (non-empty only when `>= 2` members all have the exact same valid non-empty default in `selectedWorld`) and update `npcBuilderLocationId` to `sharedDefault || startLocId`.

### 8. Character Version Restore & Deleted / Unflagged Locations
- **Trap:** A character edited in v1 with `default_starting_location_id = "loc_abc"` can later have `"loc_abc"` deleted or unchecked (`is_character_starting_location = false`) in the World Editor, or the world itself CoW-forked with new `loc_*` IDs. Restoring v1 via `restore_character_version` (`character_versions.py:912`) would either hit a `FOREIGN KEY constraint failed` error or persist a non-spawn / wrong-world location ID.
- **Mitigation:**
  - In `restore_character_version`, run a shared sanitizer helper (`_sanitize_world_character_starting_location_id(conn, snap.world_id, snap.default_starting_location_id)`) that returns `snap.default_starting_location_id` only if it still exists as a base `is_character_starting_location = 1 AND is_starting_location = 0` row in `snap.world_id`, and silently falls back to `None` otherwise.

### 9. `.zcc` Standalone Export Leak & Bundle Remap Ordering
- **Trap:** Exporting a single character (`POST /api/export/character/{id}`) without its world strips `world_id = None` (`exporter.py:94-95`); failing to also clear `default_starting_location_id` leaks internal `loc_*` IDs and violates standalone validation on re-import. Conversely, during bundle import (`importer.py` / `ingest_personas_characters.py`), characters must be ingested *after* worlds so `id_remap` already maps `old_loc_id -> new_loc_id`.
- **Mitigation:**
  - Confirmed `importer.py:204-219` ingests worlds before characters (`ingest_worlds.py:634` populates `id_remap[old_loc_id] = new_loc_id`).
  - In `exporter.py:94-101`, set `char_data["default_starting_location_id"] = None` whenever `char.world_id not in exported_world_ids`.
  - In `ingest_personas_characters.py:365-477`, remap `raw_default_loc_id` through `id_remap` when `new_world_id` is present, and validate against `new_world_id`'s base `is_character_starting_location` rooms (falling back to `None` cleanly rather than aborting import if an old `.zcc` archive had a stale ID).

### 10. Mid-Campaign Spoiler Safety & Frozen CoW Forks (`AddCampaignCharacterModal`)
- **Trap:** In `AddCampaignCharacterModal.tsx:146-168`, `selectableLocations` filters out unreachable secret rooms when `!unlockLore`. If we resolved the `(Character Default)` label against `bundle.visible_locations` or blindly pre-selected `default_starting_location_id`, we could leak an unrevealed secret room or fail backend `403` spoiler guards. Additionally, if a campaign runs on an older CoW-forked world, `selectedChar.world_id` may point to the newer world fork (`char.world_id !== bundle.campaign.world_id`).
- **Mitigation:**
  - Keep `locationId` defaulting to `defaultLocationId` (player's current room), and only append `" (Character Default)"` to an option whose `loc.id === selectedChar.default_starting_location_id` **inside `selectableLocations.map(...)`** when `selectedChar.world_id === bundle.campaign.world_id` (cleanly omitting it on mismatched/older CoW forks).

### 11. Workspace Neuromancer GM Context, Diff Rendering & Dual-Time Validation
- **Trap:** Three gaps exist in `backend/app/engine/workspace_gm/`:
  1. `workspace_gm` currently never exposes `is_character_starting_location` anywhere (`context_builder.py` and `map_view.py`), so Neuromancer cannot discover valid character starting location IDs/names when inspecting a Character or World.
  2. `formatProposalValueSummary` (`frontend/src/utils/workspaceGmProposalHelpers.ts:188-220`) formats raw string `before`/`after` values verbatim—passing a raw `loc_*` ID would show opaque IDs in proposal cards instead of room names.
  3. Between `build_character_proposal` and `apply_character_proposal`, the user could edit the linked world and delete or uncheck the proposed starting location, and `compute_character_snapshot_hash` (`proposals_common.py:156-189`) wouldn't cover `default_starting_location_id`.
- **Mitigation:**
  - Update `serialize_character_detail(char, world=...)` in `context_builder.py` (passing the linked `world` from both `context_builder.py:322` and `tools.py:213`) to include `default_starting_location_id`, resolved room name, and `available_character_starting_locations: [{"id", "name"}]`, and surface `is_character_starting_location` in `map_view.py`.
  - Extract a shared validator/resolver in `character_proposals.py` (used by both `_build_character_single_change` and `apply_character_proposal`) that verifies `char.world_id` is set and the location exists as a base `is_character_starting_location = 1 AND is_starting_location = 0` room in `char.world_id`.
  - Store `before`/`after` as `{"id": loc.id, "name": loc.name}` (or `None` when cleared) with `value_kind="object"`, `editable_inline=False`, `nullable=True` so `formatProposalValueSummary` renders human-readable room names (and `"— (empty)"`) with zero frontend changes and prevents arbitrary inline text smuggling.
  - Add `"default_starting_location_id": char.default_starting_location_id` to `compute_character_snapshot_hash` in `proposals_common.py:156-189`.

### 12. World Map Editor Character Threading & Auto-Refresh
- **Trap:** `WorldInspectorModal` is rendered in many test files (`13+` Vitest files) and in `WorldWizardModal`, `AppModals`, and `CampaignModalsHost`. The prop path into `LocationInspectorForm` goes through `AppModals.tsx` -> `WorldInspectorModal.tsx` (`worldInspectorActions.ts` / `WorldInspectorBaseAndMapTabs.tsx`) -> `SpatialTopologyView.tsx` -> **`TopologyDetailsRegion.tsx`** -> `MapDetailsDrawer.tsx` (`drawerTypes.ts`) -> `LocationInspectorForm.tsx`. Making a new required prop on any component along that chain would break existing callers and tests.
- **Mitigation:**
  - Keep `defaultStartingCharsByLocationId?: Record<string, string[]>` strictly **optional** across every layer (`WorldInspectorModalProps`, `SpatialTopologyViewProps`, `TopologyDetailsRegionProps`, `MapDetailsDrawerProps`, `LocationInspectorFormProps`), defaulting to `{}`.
  - Derive `defaultStartingCharsByLocationId` in `AppModals.tsx` via a pure helper `buildDefaultStartingCharsByLocationId(characters, inspectingWorld?.id)` in `frontend/src/utils/characterWorldFilter.ts`. Note that `AppModals.tsx:469-475` already reloads both `worlds` and `characters` on `WorldInspectorModal.onSaved`, so keeping the World Inspector open after Save automatically updates the inline note when a room is unchecked or CoW-forked.
  - Keep `SpatialTopologyView.tsx` (`<= 800`), `AppModals.tsx` (`<= 800`), and `LocationInspectorForm.tsx` (`<= 800`) within CI LOC budgets.

### 13. Clean-Room TypeScript & Architecture Boundary Checks
- **Trap:** `frontend/tsconfig.json` includes `src/**/*.test.ts(x)` and Vitest runs in Node without `@types/node` or `jsdom`. `backend/tach.toml` and `frontend/.dependency-cruiser.cjs` enforce layer import direction.
- **Mitigation:**
  - Put pure New Campaign / World Map helpers in `frontend/src/components/newCampaignHelpers.ts` (or `frontend/src/utils/`) respecting dependency-cruiser rules, test with Node-only Vitest + `ReactDOMServer.renderToStaticMarkup`, and verify with `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)` and `tach check`.
