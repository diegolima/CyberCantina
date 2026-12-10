---
feature: character-default-routines
target_version: 0.113.0
document_type: plan
status: completed
last_updated: 2026-12-10
---

# Implementation Plan — Pre-Populated Character Default Daily Routines

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/character-default-routines` (`feat/character-default-routines`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

---

## Stage 1: Backend Schemas, SQLite Migration & Character Routine Helpers
- [x] Extend `backend/app/schemas/party.py`:
  - Add `CharacterDefaultRoutineSpec` (`routine_entries`, `unit_speed_modifier`, `known_secret_links`, `bypass_blocked_links`) sharing `_sort_and_validate_routine_entries` and deduplicating link overrides cleanly
  - Add `inherit_default_link_overrides: bool = False` on `StartingRoutineSpec`
  - Extend `MovementPlanSuggestRequest` with optional `character_summary: str | None = Field(default=None, max_length=600)`, `known_secret_links: list[MovementLinkOverride] = Field(default_factory=list)`, and `bypass_blocked_links: list[MovementLinkOverride] = Field(default_factory=list)`
- [x] Extend `backend/app/schemas/character/records.py`:
  - Add `default_routine` to `CANONICAL_CHARACTER_RECORD_KEYS`, `CharacterDraft`, `CharacterRecord`, and `CharacterUpdatePayload`
  - Enforce clearing `default_routine = None` when `world_id` is `None` (matching `default_starting_location_id` normalization)
- [x] Update `backend/app/db/schema.sql` & add `backend/app/db/migrations/versions/m0006_character_default_routine.py`:
  - Add `default_routine_json TEXT NULL` column to `characters`
- [x] Create `backend/app/db/repos/character_routine_helpers.py` (`<= 300 LOC`):
  - Implement `validate_and_normalize_character_default_routine(conn, world_id, raw_routine)` checking base location IDs and link-override endpoints against active base `location_nodes` for `world_id`
  - Implement `resolve_character_update_world_and_routine(conn, orig, payload)` mirroring `_resolve_character_update_world_and_default_loc` (`base.py:249-273`) with `model_fields_set` preservation on same-world partial updates and automatic clear/sanitize on world change
  - Implement `remap_and_prune_character_default_routine(raw_json, *, valid_loc_ids, valid_edge_pairs=None, loc_id_map=None)` returning normalized JSON (or `None` if 0 stops remain)
  - Implement JSON parse/serialize helpers with defensive handling of legacy/malformed payloads
- [x] Wire `default_routine` / `default_routine_json` through `backend/app/db/repos/base.py`, `backend/app/db/repos/characters.py`, and `backend/app/db/repos/character_versions.py`:
  - Include `default_routine` in `_build_character_version_snapshot` (`base.py:275`, hydrated via `CharacterRecord.model_validate` in `character_versions.py`)
  - Persist/read `default_routine_json` on create, read, CoW fork/in-place update, dirty-fork equality checks, and `restore_character_version` (re-validating stops/overrides against the linked world on restore)
  - Forward `default_routine=orig.default_routine` in `characters.py:505-540` (media-edit CoW character fork)
- [x] Verify Stage 1: `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check` and `.venv/bin/pytest tests/test_characters.py tests/test_migrations.py`

---

## Stage 2: World Remapping, Campaign Creation/Add, AI Suggest, `.zcc`, Seed Updates & Workspace GM
- [x] Update `backend/app/db/repos/worlds/update.py` & `backend/app/db/repos/worlds/update_graph.py`:
  - Load active linked characters' `default_routine_json` before replacing locations/edges; remap and prune stops + link overrides through `loc_id_map` and valid edge pairs for both `reuse_ids=False` (CoW fork) and `reuse_ids=True` (in-place edit)
- [x] Create `backend/app/db/repos/campaign_routine_helpers.py` (`<= 250 LOC`) & wire into `backend/app/db/repos/campaigns.py` (`<= 1080 LOC` total; `create_campaign <= 453 LOC`; `add_character_to_campaign <= 179 LOC`):
  - Replace `spawn_pool_ids`-only routine validation with `non_secret_reachable_ids` (using `compute_non_secret_reachable_location_ids` from `start_loc.id`)
  - Reject NPC party starting routines with stops outside `non_secret_reachable_ids` (`ForbiddenMovementPlanError` / `403`)
  - Validate solo `character_routines[cid]` stops against `non_secret_reachable_ids | authored_default_stop_ids(char, world_id)`; attach stored `known_secret_links` only when `r_spec.inherit_default_link_overrides` is `True` AND at least one stop is outside `non_secret_reachable_ids`, and attach stored `bypass_blocked_links` when `r_spec.inherit_default_link_overrides` is `True`
  - Pass `known_secret_links` and `bypass_blocked_links` into `build_movement_plan`
  - Support `apply_default_routine: bool = False` in `add_character_to_campaign` (bypassing the explicit `movement_plan_spec` same-room `ValueError` at `campaigns.py:648` so both same-room `paused_on_scene` and off-screen joins work cleanly, resolving and pruning `char.default_routine` server-side against the branch's materialized world/edges)
- [x] Update `backend/app/routers/campaign_routes/schemas_and_gate.py` & `backend/app/routers/campaign_routes/crud_and_state.py` (`<= 1233 LOC`; `create_campaign <= 224 LOC`):
  - Align `create_campaign` pre-LLM routine validation to `non_secret_reachable_ids` + character stored default stops
  - Add `apply_default_routine: bool = False` to `CampaignAddCharacterRequest` (`schemas_and_gate.py:76`) and forward in `add_campaign_character`
- [x] Update `backend/app/engine/routine_extractor.py` & `backend/app/routers/worlds.py` (`suggest_world_movement_plan`):
  - Thread optional `known_secret_links` and `bypass_blocked_links` into `suggest_unit_movement_plan` and `_format_locations_and_edges_context` (`routine_extractor.py:442-458`) using `is_edge_traversable` instead of hard-filtering `not edge.is_secret and not edge.is_blocked`
  - Expand `suggest_world_movement_plan` eligible location pool from `spawn_pool_ids` to `non_secret_reachable_location_ids` (plus any locations reachable via request `known_secret_links` / `bypass_blocked_links`)
  - Support unsaved draft character details (`character_summary` / `unit_name`) when `unit_id` is omitted (Creation Wizard flow)
- [x] Update `backend/app/services/zcc/exporter.py`, `backend/app/services/zcc/ingest_personas_characters.py`, and `backend/app/db/seed_updates.py`:
  - Strip `default_routine = None` on `.zcc` export when `char.world_id not in exported_world_ids`
  - Remap `default_routine` stop IDs & link-override endpoints via `id_remap` on `.zcc` import
  - In `seed_updates.py:156-210, 623`, select `default_routine_json` and handle both `loc_id_remap` and name-based `old_loc_name_by_id` → `new_loc_id_by_name` (all base locations) + edge-pair pruning
- [x] Update `backend/app/engine/workspace_gm/proposals_common.py`, `character_proposals.py`, and `context_builder.py`:
  - Include `default_routine` in `compute_character_snapshot_hash` (`proposals_common.py:162`) and preserve `orig.default_routine` in `apply_character_proposal` (`character_proposals.py:493-525`)
  - Add read-only `default_routine` summary into `context_builder.py`
- [x] Update existing backend tests affected by expanding Step 3 / world suggest from `spawn_pool_ids` to `non_secret_reachable_location_ids` (`backend/tests/test_clock_routines.py:318`, `backend/tests/test_narrative_routines.py:1188-1278`)
- [x] Verify Stage 2: `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check` and `.venv/bin/pytest tests/test_clock_routines.py tests/test_narrative_routines.py tests/test_parties.py tests/test_zcc_import_export.py`

---

## Stage 3: Frontend Types, Shared Helpers & Character Authoring UI
- [x] Update `frontend/src/types/party.ts` & `frontend/src/types/character.ts`:
  - Add `CharacterDefaultRoutineSpec`, add `inherit_default_link_overrides?: boolean` on `StartingRoutineSpec`, and add `default_routine?: CharacterDefaultRoutineSpec | null` on `CharacterRecord`, `CharacterDraft`, and `CharacterUpdatePayload`
  - Extend `MovementPlanSuggestPayload` with optional `character_summary`, `known_secret_links`, and `bypass_blocked_links`
  - Add `apply_default_routine?: boolean` on `AddCampaignCharacterPayload`
- [x] Update `frontend/src/utils/scheduleHelpers.ts`:
  - Add `computeNonSecretReachableLocationIds(locations, edges, startLocationId, { knownSecretLinks?, bypassBlockedLinks? })`
- [x] Update `frontend/src/components/party/RoutineStopsEditor.tsx`:
  - Add optional Step-3-only props (`secretLocationDisplay?: string`, `secretRedactedNotice?: string`, `lockSecretRowTiming?: boolean`) so Step 3 renders `"????"` with hidden labels and locked timing while preserving in-campaign Player Mode behavior unchanged
- [x] Create `frontend/src/components/character/characterInspectorHelpers.ts` (`<= 150 LOC`) & `frontend/src/components/character/CharacterDefaultRoutineSection.tsx` (`<= 350 LOC`):
  - Extract inspector state/save/snapshot helpers from `CharacterInspectorModal.tsx` so `CharacterInspectorModal.tsx` stays well under `1047` LOC when wiring `default_routine`
  - Collapsible header showing status summary (`"Not configured"` or `"N stops · X× speed"` + override pill)
  - Reuse `RoutineStopsEditor` (`hideSpeedControl={true}`, `locations={linkedWorld.locations}`, `edges={linkedWorld.edges}`, `startLocationId`, `knownSecretLinks`, `bypassBlockedLinks`), collapsible `TravelSettingsPanel` (`unlockLore={true}`), amber AI `Suggest` wand calling `api.suggestWorldMovementPlan` (passing `character_summary` when unsaved + active link overrides), and `Clear` button
  - Show inline disabled hints when unlinked, missing canonical `YYYY-MM-DD HH:MM` clock, or `< 2` locations, plus amber stale-location warning if any saved stop ID is missing
- [x] Integrate into `frontend/src/components/character/CharacterBaseTab.tsx`, `CharacterInspectorModal.tsx` (`<= 1047 LOC`), and `WizardModals.tsx` (`<= 833 LOC`):
  - Thread `default_routine` in `CharacterBaseData`; warn/confirm before clearing `default_routine` when changing or clearing *Home World Association* while populated
  - Clear `default_routine: null` alongside `default_starting_location_id: null` in `WizardModals.tsx:250` (co-creation) and `WizardModals.tsx:531` (world change)
- [x] Update CSS in `frontend/src/styles/06b-map-links-stance-and-schedule.css` and `frontend/src/styles/13f-clock-routines.css` (zero `!important`, `<= 900 LOC` per partial)
- [x] Verify Stage 3: `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run arch:check && backend/.venv/bin/python scripts/check_code_budgets.py --check`

---

## Stage 4: New Campaign Step 3 & Mid-Campaign Add Integration
- [x] Fix Step 3 `days_of_week` & `spawnSet` bugs across `frontend/src/components/newCampaignHelpers.ts`, `frontend/src/utils/scheduleImportHelpers.ts`, and `frontend/src/components/newCampaign/useNewCampaignState.ts`:
  - In `sanitizeDraftRoutine` (`newCampaignHelpers.ts:31-66`), preserve `days_of_week` (`normalizeRoutineDays`) and reject/deduplicate only `(target_time, days_of_week)` intersections
  - In `reconcileStateOnWorldChange` (`newCampaignHelpers.ts:132-193`), validate drafted routines against `nonSecretReachableIds` instead of `spawn_pool_ids`
  - In `hasInvalidDraftRoutines` (`useNewCampaignState.ts:226`), replace `hasDuplicateRoutineTimes` with `findRoutineScheduleOverlaps`
  - In `runRoutineSuggest` (`useNewCampaignState.ts:424-437`), filter against `nonSecretReachableIds`, preserve `days_of_week`, and sort via `sortRoutineEntriesWithDays`
  - In `scheduleImportHelpers.ts`, strip stops outside `nonSecretReachableIds` (omitting sources with 0 visible stops)
- [x] Create `frontend/src/components/newCampaign/step3RoutineHelpers.ts` (`<= 350 LOC`):
  - Inherit `char.default_routine` when `char.world_id === selectedWorld.id` and `canConfigureStartingRoutines` is true; ignore otherwise
  - Resolve `charRoutineOverrides` (`undefined` = inherit, `DraftStartingRoutine` = custom/active, `null` = explicitly cleared)
  - Preserve untouched secret stops (`location_id` outside `nonSecretReachableIds`) when visible stops are edited; allow deleting individual `"????"` rows or clearing the whole routine; compute per-character allowed sets and `inherit_default_link_overrides` in `toCharacterRoutinesPayload`
- [x] Update `frontend/src/components/newCampaign/useNewCampaignState.ts` (`<= 800 LOC`), `newCampaignInitializers.ts`, `NewCampaignPartiesStep.tsx`, `NewCampaignSoloRow.tsx`, and `NewCampaignNpcPartyBuilder.tsx`:
  - Align `canConfigureStartingRoutines` and Step 3 `RoutineStopsEditor` / `Suggest` location pools to `nonSecretReachableLocations` (keeping spawn location selectors on `availableSpawnLocations`)
  - Surface `Default` pill, `Restore default` button when customized/cleared, and `"????"` masked display (`secretLocationDisplay="????"`, `lockSecretRowTiming={true}`) on secret rows in Step 3
  - Keep party assignment exclusion strictly at display/payload time so unassigning a character from a party restores their inherited/customized solo routine
- [x] Update `frontend/src/components/inspector/AddCampaignCharacterModal.tsx` (`<= 800 LOC`):
  - Render pre-checked **"Apply character's default daily routine (N stops)"** checkbox regardless of `isSameRoom` when `selectedCharacter.world_id === bundle.campaign.world_id`, `default_routine` exists, and world clock is canonical (without leaking secret names/labels)
  - Enforce mutual exclusivity between `applyDefaultRoutine` and `assignMovementPlan` when `!isSameRoom`; forward `apply_default_routine` in `addCampaignCharacter` payload
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-parties`) and run `npm --prefix frontend run mechanics:export`
- [x] Update `frontend/src/components/__tests__/clockRoutinesUi.test.tsx:485-510` if affected by expanding Step 3 routine pool to `nonSecretReachableIds` (existing tests remained green without modification; `characterDefaultStartingLocation.test.tsx` updated for `nonSecretReachableIds`)
- [x] Verify Stage 4: `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run css:audit && npm --prefix frontend test`

---

## Stage 5: Comprehensive Tests, Verification & Architecture Docs
- [x] Add backend test suite `backend/tests/test_character_default_routines.py`:
  - Character create/update/get validation (`fields_set` same-world preservation, world-linked vs. standalone clearing, cross-world location rejection, `days_of_week` + link overrides round-trip)
  - Media-edit CoW character fork (`characters.py:505-540`) preserving `default_routine`
  - Workspace GM snapshot hash & unrelated proposal application preserving `default_routine`
  - World CoW fork (`reuse_ids=False`) & in-place edit (`reuse_ids=True`) location remapping, deleted-stop pruning, and empty-routine cleanup
  - Character CoW version snapshot/restore re-validation
  - Name-based and ID-based seed upgrade remapping (`seed_updates.py`)
  - `.zcc` export stripping (without world) and import remapping (with world)
  - `create_campaign` validation: matching-world prefill + secret stop + `inherit_default_link_overrides` secret/blocked attachment, rejecting unauthorized non-reachable probe IDs (`403`), cross-world clearing, and NPC party non-secret-reachable pool check
  - `add_campaign_character` with `apply_default_routine=True` (off-screen active vs. same-room `paused_on_scene`, branch location pruning, Player-Mode spoiler safety)
  - `suggest_world_movement_plan` with `non_secret_reachable_location_ids`, draft `character_summary`, and `known_secret_links` / `bypass_blocked_links` edge traversal
- [x] Add frontend Vitest suite `frontend/src/components/__tests__/characterDefaultRoutinesUi.test.tsx`:
  - `CharacterBaseTab` / `CharacterDefaultRoutineSection` rendering (linked clocked world, `hideSpeedControl={true}`, disabled hints, stale-location warning, `RoutineStopsEditor` + `TravelSettingsPanel` + `Suggest` wand)
  - Step 3 prefill for matching world, clearing for different world, `Default` badge, explicit clear + restore default, party assignment dropping & unassignment restoring solo routine
  - `"????"` masking of secret-only stops (location, label, and timing locked), preserving untouched secret stops during visible-stop edits, deleting 1 of 2 secret stops while preserving the remaining secret stop, stripping masked stops in `ScheduleImportPopover`, `days_of_week` preservation in `sanitizeDraftRoutine` / `reconcileStateOnWorldChange` / `hasInvalidDraftRoutines` / `runRoutineSuggest`, and `inherit_default_link_overrides` payload flags
  - `AddCampaignCharacterModal` pre-checked default-routine toggle for both same-room and off-screen joins without secret-stop leaks, plus mutual exclusivity with `assignMovementPlan`
- [x] Run full verification suite inside `.worktrees/character-default-routines/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned `../cybercantina-wiki` Updates (Apply at Merge Time)
- **`Authoring-Worlds-Characters-and-Personas.md`:** Document configuring *Default Daily Routine* & *Travel Settings* on world-linked characters (including AI `Suggest`, link overrides, and Home World change confirmation).
- **`First-Campaign-and-Interface-Tour.md`:** Document Step 3 pre-populated routines (`Default` pill, `Clear` / `Restore`, editing/clearing/restoring, cross-world clearing, expanded non-secret-reachable Step 3 pool, and `"????"` secret-stop masking).
- **`Live-Inspector-Map-and-Timeline.md`:** Document the pre-checked default-routine toggle on mid-campaign **Add Character** joins (same-room paused vs. off-screen active, spoiler-safe masking, and mutual exclusivity with custom off-screen plans).
- **`Playing-Directing-and-Mechanics.md`:** Document mid-campaign `Add Character to Campaign` default-routine toggle and interaction with Clock Routines & Travel Settings.
- **`Importing-and-Exporting.md`:** Document `.zcc` preservation/remapping of character default routines when bundled with their linked world, and automatic stripping when exported standalone.
