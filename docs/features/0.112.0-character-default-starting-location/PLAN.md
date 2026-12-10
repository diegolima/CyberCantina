---
feature: character-default-starting-location
target_version: 0.112.0
document_type: plan
status: completed
last_updated: 2026-12-10
---

# Implementation Plan — Default Starting Location for Characters

**Status:** Completed (`0.112.0`)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/character-default-starting-location` (`feat/character-default-starting-location`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Update `FRD.md`, `REVIEW.md`, and `PLAN.md` after pre-implementation adversarial audit
- [x] Obtain explicit user approval before editing production code

---

## Stage 1: Database Schema, Migration, Schemas & Character Repository
- [x] Update `backend/app/db/schema.sql`:
  - Add `default_starting_location_id TEXT NULL REFERENCES location_nodes(id) ON DELETE SET NULL` to `characters`.
- [x] Create `backend/app/db/migrations/versions/m0005_character_default_starting_location.py`:
  - Idempotently check `PRAGMA table_info(characters)` and run `ALTER TABLE characters ADD COLUMN default_starting_location_id TEXT NULL REFERENCES location_nodes(id) ON DELETE SET NULL` (`transactional=True`).
- [x] Update `backend/app/schemas/character/records.py` (and exports in `__init__.py` if needed):
  - Add `default_starting_location_id: str | None = None` to `_CharacterFieldsBase` (normalizing blank whitespace strings to `None`).
  - Add `"default_starting_location_id"` to `CANONICAL_CHARACTER_RECORD_KEYS`.
- [x] Add shared validation/sanitization/remapping helpers in `backend/app/db/repos/base.py` (or a small helper module imported by `base.py` / `characters.py` / `character_versions.py` / `worlds/update_graph.py`):
  - `_validate_world_character_starting_location_id(conn, world_id, location_id)`: raises `ValueError` (matching `_validate_world_artifact_lore_id` in `base.py:168-193`, translated to `400` by `http_error_boundary` in `backend/app/routers/error_boundary.py:60-64`) if `location_id` is non-empty when `world_id` is `None`, or if `location_id` is not a base (`created_at_turn_id IS NULL AND superseded_at_turn_id IS NULL`) `location_nodes` row in `world_id` with `is_character_starting_location = 1 AND is_starting_location = 0`.
  - `_sanitize_world_character_starting_location_id(conn, world_id, location_id)`: returns `location_id` if valid per the rule above, else `None` (used on version restore, `.zcc` import, and world updates).
- [x] Update `backend/app/db/repos/characters.py` (keeping `create_character_from_draft <= 187 LOC` by delegating validation and snapshot dict assembly to helpers, and `get_character <= 150 LOC`):
  - Validate `draft.default_starting_location_id` against `world_id` in `create_character_from_draft`, persist it in `INSERT INTO characters`, include it in `version_snapshot` (`character_versions`), and read it in `get_character` / `get_character_version`.
  - Update `_ensure_writable_character_id` (`lines 518-555`, media-upload CoW fork) to pass `default_starting_location_id=orig.default_starting_location_id` into `CharacterUpdatePayload(...)`.
- [x] Update `backend/app/db/repos/character_versions.py` (keeping file `<= 1173 LOC`, `update_character <= 494 LOC`, and `restore_character_version <= 256 LOC` by delegating to helpers in `base.py`):
  - Resolve `target_world_id` using `"world_id" in payload.model_fields_set`.
  - Resolve `default_starting_location_id` using `"default_starting_location_id" in payload.model_fields_set`; auto-clear to `None` when `target_world_id != orig.world_id` unless explicitly supplied for the new world; validate via `_validate_world_character_starting_location_id`.
  - Persist `default_starting_location_id` in both in-place `UPDATE` and CoW `INSERT`, include it in `char_changed` (`seed_modified` check) and `version_snapshot`.
  - Sanitize `snap.default_starting_location_id` via `_sanitize_world_character_starting_location_id` in `restore_character_version` before `UPDATE`/`INSERT`.
- [x] Verify `backend/app/routers/characters.py` (`<= 913 LOC`, 0 LOC growth): rely on `http_error_boundary` (`ValueError` -> `400`) in `wizard_commit_character` and `update_character`; verify existing character tests (`backend/tests/test_character_attributes_and_versions.py`, `backend/tests/test_item_inventory_system.py`) pass immediately after Stage 1.

---

## Stage 2: World Updates, Seed Updates & `.zcc` Portability
- [x] Update `backend/app/db/repos/worlds/update.py` and `backend/app/db/repos/worlds/update_graph.py`:
  - Snapshot `(id, default_starting_location_id)` for active characters (`pending_deletion = 0 AND default_starting_location_id IS NOT NULL`) linked to `world_id` **before** `_prepare_world_update_target_conn` executes `DELETE FROM location_nodes` (`reuse_ids=True` FK protection).
  - Pass the snapshot into `_replace_world_edges_and_repoint_chars_conn`: after `_replace_world_containers_and_locations_conn` inserts the new/reused locations and builds `loc_id_map`, remap each snapshotted character's `default_starting_location_id` via `loc_id_map` and verify it remains a valid base `is_character_starting_location = 1 AND is_starting_location = 0` row on `target_world_id`; otherwise clear it to `NULL` (covers deleted rooms, unchecked flags, promotions to `is_starting_location`, and CoW forks, while **preserving/remapping** portal rooms wrapped by `convert_location_to_container`).
- [x] Update `backend/app/db/seed_updates.py`:
  - In `update_seeded_world_for_user`, select `default_starting_location_id` on `linked_chars` and snapshot `old_loc_name_by_id` before line 607 (`DELETE FROM location_nodes` in `mode == "replace"` with `active_campaigns == 0`).
  - In `_remap_characters_for_updated_world`, remap `default_starting_location_id` by normalized location name against valid base `is_character_starting_location` rooms in `target_world_id` (since `_populate_green_lie_world_rows` mints fresh location IDs with no old-to-new `id_remap`); for `mode == "copy_and_update"` with `active_campaigns > 0`, capture `copy_id_remap = _clone_world_snapshot_for_copy(...)` and remap `custom_or_edited_chars` via `copy_id_remap`.
- [x] Update `backend/app/services/zcc/exporter.py`:
  - In `_serialize_character_for_zcc`, set `char_data["default_starting_location_id"] = None` when `char.world_id not in exported_world_ids` (standalone export without world).
- [x] Update `backend/app/services/zcc/ingest_personas_characters.py` (confirming `importer.py:204-219` runs `ingest_worlds` first so `id_remap[old_loc_id] = new_loc_id` is already populated at `ingest_worlds.py:634`):
  - Remap `c.get("default_starting_location_id")` via `id_remap` when `new_world_id` is present, validate against `new_world_id`'s base `is_character_starting_location` rooms (falling back to `None` cleanly if missing/invalid), and pass to `CharacterWizardDraft`.

---

## Stage 3: Workspace Neuromancer GM Support
- [x] Update `backend/app/engine/workspace_gm/proposals_common.py`:
  - Include `"default_starting_location_id": char.default_starting_location_id` in `compute_character_snapshot_hash`.
- [x] Update `backend/app/engine/workspace_gm/context_builder.py`, `tools.py`, and `map_view.py`:
  - Update `serialize_character_detail(char, world=...)` in `context_builder.py` (and pass the linked `world` from both `context_builder.py:322` and `tools.py:213`) to include `"default_starting_location_id"`, resolved room name, and `"available_character_starting_locations": [{"id": ..., "name": ...}]`.
  - Surface `is_character_starting_location` on locations in `map_view.py` so Neuromancer can discover valid character starting rooms when inspecting a world map.
- [x] Update `backend/app/engine/workspace_gm/character_proposals.py` (and `tool_schemas.py` description if helpful):
  - Preserve `"default_starting_location_id": orig.default_starting_location_id` inside `apply_character_proposal`'s `data` dict so unrelated character edits never clear it.
  - Add `"default_starting_location_id"` support (`op="set"`, value `null`/`""` to clear or location ID/name in `char.world_id`), validating both in `_build_character_single_change` and `apply_character_proposal` that `char.world_id` is set and the resolved room is a base `is_character_starting_location = true` room; represent `before`/`after` as `{"id": loc.id, "name": loc.name}` (or `None` when cleared) with `value_kind="object"`, `editable_inline=False`, `nullable=True` so `formatProposalValueSummary` renders readable room names.

---

## Stage 4: Frontend Types & Character Authoring (`CharacterBaseTab`, `CharacterInspectorModal`, `WizardModals`)
- [x] Update `frontend/src/types/character.ts`:
  - Add `default_starting_location_id?: string | null;` to `CharacterWizardDraft` and `CharacterRecord`.
- [x] Update `frontend/src/components/character/CharacterBaseTab.tsx`:
  - Extend `CharacterBaseData` with `default_starting_location_id?: string | null`.
  - Render a **Default Starting Location** `<select>` paired with **Home World Association**:
    - Disabled/helper when `world_id` is empty.
    - `"Player Starting Location (Default)"` (`""`) + linked world's `is_character_starting_location && !is_starting_location` locations when present.
    - Helpful empty-state hint pointing to the World Map Editor when the linked world has 0 flagged character starting locations.
    - In `readOnly={true}` mode, display `"Previous / removed location"` if `default_starting_location_id` points to a room missing from the linked world's current character starting locations.
  - Clearing/changing `world_id` calls `onChange({ world_id: nextWorldId, default_starting_location_id: null })`.
- [x] Update `frontend/src/components/character/CharacterInspectorModal.tsx` (keeping strictly `<= 1047 LOC`):
  - Track `defaultStartingLocationId` state (initialized, synced on prop/version restore/save, included in `handleSave` payload as `default_starting_location_id: defaultStartingLocationId || null`, and cleared on `world_id` change).
- [x] Update `frontend/src/components/WizardModals.tsx` (keeping strictly `<= 833 LOC` — 0 lines of headroom; extract any helper if needed):
  - Sync `worldId` and `default_starting_location_id` cleanly into `<CharacterBaseTab data={{ ...draft, world_id: worldId || null }} ... />`, clearing `default_starting_location_id` on world change, `importedWorldDraft` transitions, and before committing an `importedWorldDraft` SillyTavern bundle.

---

## Stage 5: New Campaign Step 3 UX (`newCampaignHelpers`, `useNewCampaignState`, `NewCampaignModal`, `NewCampaignPartiesStep`, `NewCampaignNpcPartyBuilder`)
- [x] Update `frontend/src/components/newCampaignHelpers.ts`:
  - Add `resolveCharacterDefaultLocationId(char, selectedWorld, charStartingLocs)` and `resolveSharedDefaultLocationId(memberChars, selectedWorld, charStartingLocs)`.
  - Update `resolveCharacterEffectiveLocations` to resolve: Player Party (`startLocId`) > NPC Party (`party.location_id || startLocId`) > explicit override (`charLocationMap[cid]`) > valid `default_starting_location_id` in `selectedWorld` > `startLocId`.
  - Update `reconcileStateOnWorldChange` so stale overrides are pruned cleanly and new world defaults take effect.
- [x] Update `frontend/src/components/newCampaign/newCampaignInitializers.ts`, `useNewCampaignState.ts`, and `frontend/src/components/NewCampaignModal.tsx`:
  - Pass `selectedCharacters` and `selectedWorld` into `resolveCharacterEffectiveLocations` and `buildCreateCampaignPayload` (so Step 3, Step 4 `coLocatedCharacters`, and `POST /api/campaigns` stay 100% consistent).
  - Keep `charLocationMap` as explicit manual overrides only: selecting a character's resolved default clears their override key; selecting any other room (including `startLocId` when they have a default) stores the explicit override; checking "Your Party" or assigning to an NPC Party clears `charLocationMap[cid]` so unchecking/deleting reverts to their default.
  - Track `hasManualNpcBuilderLocation` in `useNewCampaignState.ts` (`openNpcBuilder`, `handleChangeBuilderLocationId`, `resetNpcBuilder`, `handleWorldChange`) and wire `onOpenNpcBuilder={s.openNpcBuilder}` + `onChangeBuilderLocationId={s.handleChangeBuilderLocationId}` in `NewCampaignModal.tsx` (`lines 209-219`) so toggling 2+ members auto-selects a shared default location unless the user manually picked a builder location.
- [x] Extract `frontend/src/components/newCampaign/NewCampaignSoloRow.tsx` (keeping `NewCampaignPartiesStep.tsx` well under `800 LOC`):
  - Display a subtle **`Default`** indicator next to a solo character's location `<select>` when they have a valid `default_starting_location_id` in `selectedWorld` and are currently positioned on it (`!(ch.id in charLocationMap)`).
  - Ensure `availableSpawnLocations` / dropdown still shows cleanly even when `charStartingLocs.length > 0` and allows choosing `startLocId` (`Player Start`) explicitly.

---

## Stage 6: Mid-Campaign `AddCampaignCharacterModal` & World Map Editor Inline Note
- [x] Update `frontend/src/components/inspector/AddCampaignCharacterModal.tsx`:
  - Keep `locationId` defaulting to `defaultLocationId` (active player room).
  - When `selectedChar` has `world_id === bundle.campaign.world_id` and `default_starting_location_id` matching an option already in `selectableLocations`, append `" (Character Default)"` to that option's label (cleanly omitted on older CoW-forked worlds or unrevealed secret rooms).
- [x] Add `buildDefaultStartingCharsByLocationId(characters, worldId)` in `frontend/src/utils/characterWorldFilter.ts` and thread optional `defaultStartingCharsByLocationId?: Record<string, string[]>` from `AppModals.tsx` (`<= 800 LOC`; auto-refreshes via `api.listCharacters()` in `onSaved`) -> `WorldInspectorModal.tsx` (`worldInspectorActions.ts` / `WorldInspectorBaseAndMapTabs.tsx`) -> `SpatialTopologyView.tsx` (`<= 800 LOC`) -> `TopologyDetailsRegion.tsx` -> `MapDetailsDrawer.tsx` (`drawerTypes.ts`) -> `LocationInspectorForm.tsx`:
  - In `LocationInspectorForm.tsx` (`mode === "editor"`), show a subtle inline note below the Character Starting Location toggle when one or more linked characters (`world_id === world.id`) use the selected room as their `default_starting_location_id`, listing their names and noting that unchecking or deleting the room clears their default on save.

---

## Stage 7: Tests, Architecture Docs, Wiki Planning & Verification
- [x] **Backend tests** (new/updated pytest modules under `backend/tests/`):
  - Migration `m0005` idempotency and `schema.sql` parity.
  - Character create/update/validation: valid `is_character_starting_location`, reject standalone / cross-world / `is_starting_location` / non-spawn room, explicit clearing of `default_starting_location_id` and `world_id` (`model_fields_set`), auto-clear on `world_id` switch, and `_ensure_writable_character_id` (media upload CoW fork) preserving `default_starting_location_id`.
  - World updates: in-place (`reuse_ids=True`) preserves valid `default_starting_location_id` across unrelated edits, clears when unchecked/promoted/deleted, preserves/remaps onto portal room on `convert_location_to_container`, and remaps/clears on CoW fork (`reuse_ids=False`) and `update_seeded_world_for_user` (`replace` name-remapping + `copy_and_update` `copy_id_remap`).
  - Character version restore clears stale/deleted/unflagged `default_starting_location_id` cleanly.
  - `.zcc` standalone character export strips `default_starting_location_id`; bundle export/import remaps via `id_remap` and falls back to `None` if invalid.
  - Workspace Neuromancer GM: `build_character_proposal` + `apply_character_proposal` set/clear validation, stale-world apply rejection, readable `{"id", "name"}` diff values, `available_character_starting_locations` in `serialize_character_detail` / `map_view.py`, non-location edit preserving `default_starting_location_id`, and snapshot hash conflict detection.
  - Campaign creation (`POST /api/campaigns`) still defaults omitted `character_locations` to `start_loc.id`.
- [x] **Frontend tests** (Vitest under `frontend/src/**/__tests__/`):
  - `newCampaignHelpers.test.ts` & `newCampaignModal.test.tsx`: default pre-fill for matching world, fallback to Player Start for standalone/other-world/no-default, `Default` badge presence/absence, explicit override back to `startLocId`, party check/uncheck & NPC party delete reversion, world switch re-evaluation, NPC party builder shared-default auto-select + manual override preservation, Step 4 opening focus sync.
  - `CharacterBaseTab` / `CharacterInspectorModal` / `WizardModals`: location dropdown population, empty-world guidance, read-only historical snapshot `"Previous / removed location"` fallback, auto-clear on `world_id` change.
  - `AddCampaignCharacterModal`: `(Character Default)` label shown only when reachable/in `selectableLocations` and matching `bundle.campaign.world_id`, still defaults to current room.
  - `LocationInspectorForm`: inline note rendered when linked characters reference the room.
- [x] **Architecture Docs:** Regenerate via `backend/.venv/bin/python scripts/generate_arch_docs.py` and verify `--check`.
- [x] **Planned `../cybercantina-wiki` updates (applied at merge time):**
  - `Authoring-Worlds-Characters-and-Personas.md`: document *Default Starting Location* on Characters and how it pairs with World *Character Starting Locations* + World Map Editor reference note.
  - `First-Campaign-and-Interface-Tour.md`: note Step 3 pre-fill, `Default` indicator, manual overrides, and NPC party shared-default behavior.
  - `Live-Inspector-Map-and-Timeline.md`: note `(Character Default)` option label in Mid-Campaign Add Character.
  - `Importing-and-Exporting.md`: note that standalone character `.zcc` exports clear world-specific default starting locations while bundled world+character `.zcc` archives preserve them.
- [x] **Full Verification Suite:**
  - Backend: `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check` and `backend/.venv/bin/pytest backend/tests`
  - Frontend: `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - Budgets & Arch: `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
