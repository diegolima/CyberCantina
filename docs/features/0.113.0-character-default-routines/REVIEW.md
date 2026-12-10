---
feature: character-default-routines
target_version: 0.113.0
document_type: review
status: completed
last_updated: 2026-12-10
---

# Pre-Implementation Review — Pre-Populated Character Default Daily Routines

---

## Traps, Edge Cases & Planned Mitigations

### 1. Grandfathered Code-Budget Ceilings (`scripts/code_budget_baseline.json`)
- **Trap:** Several core files touched by this feature are at or near their grandfathered ceilings in `scripts/code_budget_baseline.json` (and CI enforces `<= 800` LOC per new `.py`/`.ts`/`.tsx` file, `<= 150` LOC per Python function, and `<= 900` LOC per CSS partial):
  - `backend/app/db/repos/campaigns.py`: **1080 / 1080 LOC** (`0` LOC headroom); `CampaignsMixin.create_campaign` is **453 / 453 LOC**; `CampaignsMixin.add_character_to_campaign` is **179 / 179 LOC**.
  - `frontend/src/components/character/CharacterInspectorModal.tsx`: **1046 / 1047 LOC** (`1` LOC headroom — impossible to add `default_routine` state, save, and restore wiring inline without breaching).
  - `frontend/src/components/WizardModals.tsx`: **822 / 833 LOC** (`11` LOC headroom).
  - `frontend/src/components/newCampaign/useNewCampaignState.ts`: **780 / 800 LOC** (`20` LOC headroom).
  - `backend/app/routers/campaign_routes/crud_and_state.py`: **1213 / 1233 LOC** (`20` LOC headroom); `create_campaign` is **224 / 224 LOC**.
  - `frontend/src/components/inspector/AddCampaignCharacterModal.tsx`: **728 / 800 LOC** (`72` LOC headroom).
- **Mitigation:**
  - Extract backend character routine validation/`fields_set`/remapping/pruning into **`backend/app/db/repos/character_routine_helpers.py`** (`<= 300` LOC) and campaign routine resolution/validation into **`backend/app/db/repos/campaign_routine_helpers.py`** (`<= 250` LOC), keeping `campaigns.py` (`<= 1080` LOC), `create_campaign` (`<= 453` LOC), `add_character_to_campaign` (`<= 179` LOC), and `crud_and_state.py` (`<= 1233` LOC) safely within budget.
  - Extract pure character inspector state/save/snapshot helpers into **`frontend/src/components/character/characterInspectorHelpers.ts`** (`<= 150` LOC) out of `CharacterInspectorModal.tsx` so adding `default_routine` state/save/version-restore brings `CharacterInspectorModal.tsx` well below `1000` LOC (instead of hitting `1047`), and extract the UI section into **`frontend/src/components/character/CharacterDefaultRoutineSection.tsx`** (`<= 350` LOC).
  - Extract Step 3 routine prefill, masking, merge-on-edit, and payload helpers into **`frontend/src/components/newCampaign/step3RoutineHelpers.ts`** (`<= 350` LOC) so `useNewCampaignState.ts` stays well under `800` LOC.

### 2. Referential Integrity, `fields_set` Partial Updates & Preservation Across All Character Mutation Paths
- **Trap:** Unlike `default_starting_location_id` (a nullable FK column with `ON DELETE SET NULL`), `default_routine_json` stores multiple `location_id`s inside JSON (`routine_entries[*].location_id`, `known_secret_links[*].{from,to}_location_id`, `bypass_blocked_links[*].{from,to}_location_id`). SQLite foreign keys will **not** cascade-clear or remap JSON references, and three non-obvious character rewrite paths (`characters.py:505-540`, `character_proposals.py:493-525`, and `seed_updates.py:156-210`) construct full character payloads manually and would silently wipe `default_routine` if missed.
- **Mitigation:** Route all lifecycle paths through shared pure helpers in `character_routine_helpers.py`:
  1. **`fields_set` Partial Update Semantics (`base.py:249-273` parity):** In `resolve_character_update_world_and_routine` (`character_routine_helpers.py`), preserve `orig.default_routine` when `"default_routine"` is omitted from `payload.model_fields_set` on the same `world_id`; clear/sanitize when `target_world_id != orig.world_id`; validate strictly against `target_world_id` base locations when explicitly supplied.
  2. **Media-Edit CoW Character Fork (`backend/app/db/repos/characters.py:505-540`):** Forward `default_routine=orig.default_routine` inside the `CharacterUpdatePayload(...)` fork constructor so portrait/gallery edits on an in-campaign character never drop `default_routine`.
  3. **Workspace GM Snapshot Hash & Proposal Apply (`proposals_common.py:162`, `character_proposals.py:493-525`):** Include `default_routine` in `compute_character_snapshot_hash` and preserve `"default_routine": orig.default_routine` inside `apply_character_proposal`'s `data` dict.
  4. **World CoW Fork & In-Place Update (`worlds/update.py`, `worlds/update_graph.py`):** Snapshot active linked characters' `default_routine_json` alongside `default_starting_location_id` before replacing locations/edges; remap every stop and override endpoint via `loc_id_map`; prune stops whose location was deleted and link overrides whose endpoints or matching world edge no longer exist; set `default_routine_json = NULL` if 0 stops remain.
  5. **Character CoW Version Snapshots & Restore (`base.py:275`, `character_versions.py`):** Include `default_routine` in `_build_character_version_snapshot` and dirty-fork equality checks; on `restore_character_version`, re-validate and prune stops/overrides against the current base world graph.
  6. **`.zcc` Export & Import (`zcc/exporter.py`, `zcc/ingest_personas_characters.py`):** Strip `default_routine = None` when `char.world_id not in exported_world_ids`; on import, remap stop `location_id`s and override endpoints through `id_remap` and prune any invalid entries.
  7. **Seed Updates (`db/seed_updates.py:156-210, 623`):** Select `default_routine_json` in `linked_chars` (`L623`) and support BOTH `loc_id_remap` AND name-based `old_loc_name_by_id` → `new_loc_id_by_name` (all base locations, not only `new_char_start_by_name`) + `valid_edge_pairs` pruning while preserving user-modified characters.
  8. **Defensive UI/Read Handling:** If any stale location ID slips into a character routine, `CharacterDefaultRoutineSection` shows an inline amber warning (matching `default_starting_location_id`) and prunes deleted stops on save.

### 3. Spoiler Safety & Masked `"????"` Wire Contract in Step 3
- **Trap A (Label & Link-Override Leaks):** Hiding only `location_id` as `"????"` while still displaying `entry.label` or exposing `known_secret_links` in Step 3 would leak hidden world lore before Turn 0.
- **Trap B (Accidental Data Loss vs. Arbitrary ID Probing & In-Campaign Copy Leakage):** In-campaign `RoutineStopsEditor` warns that saving drops redacted stops; in Step 3 we want visible-stop edits to preserve masked stops, while deleting one secret row (when 2+ exist) drops only that row, and backend `create_campaign` must reject arbitrary client-probed non-reachable IDs.
- **Mitigation (Concrete Wire Contract):**
  - Compute `nonSecretReachableIds` on the frontend (mirroring backend `compute_non_secret_reachable_location_ids` from `startingLoc` over non-secret edges).
  - Step 3 holds each stop's real `location_id` & `label` in internal draft state while passing `secretLocationDisplay="????"`, `lockSecretRowTiming={true}`, and a Step-3-accurate `secretRedactedNotice` to `RoutineStopsEditor` (leaving in-campaign Player Mode behavior untouched). Any stop outside `nonSecretReachableIds` renders as `"????"` with `label` hidden and `time` / `days_of_week` / `location` / `label` locked, while Delete-row and Clear-routine remain enabled.
  - Add `inherit_default_link_overrides: bool = False` on `StartingRoutineSpec` (`schemas/party.py` and `frontend/src/types/party.ts`). `toCharacterRoutinesPayload` validates each solo character `cid` against `nonSecretReachableIds ∪ inheritedSecretStopIds(cid)` (NPC parties validate strictly against `nonSecretReachableIds`) and sets `inherit_default_link_overrides: true` when the draft originated from `char.default_routine` on the matching world (remaining `false` if cleared/replaced from scratch or copied via `ScheduleImportPopover`).
  - On backend `create_campaign`, validate each solo stop against `non_secret_reachable_ids | authored_default_stop_ids(char, world_id)` (rejecting unauthorized non-reachable IDs with `403`). Attach stored `known_secret_links` ONLY when `inherit_default_link_overrides=True` AND at least one submitted stop is outside `non_secret_reachable_ids`; attach stored `bypass_blocked_links` when `inherit_default_link_overrides=True`.
  - In `scheduleImportHelpers.ts`, strip stops outside `nonSecretReachableIds` before populating `ScheduleImportPopover` targets (and omit sources with 0 visible stops).

### 4. All Step 3 `days_of_week` & `spawnSet` Bugs Must Be Fixed Together
- **Trap:** Fixing `sanitizeDraftRoutine` (`newCampaignHelpers.ts:31-66`) alone is insufficient because **three other Step 3 functions** also drop `days_of_week` or restrict stops to `spawnSet`:
  1. `reconcileStateOnWorldChange` (`newCampaignHelpers.ts:132-193`) builds `allowedIds` from `spawn_pool_ids` (`[startLocId, ...charStartLocs]`) instead of `nonSecretReachableIds`.
  2. `hasInvalidDraftRoutines` (`useNewCampaignState.ts:226`) calls `hasDuplicateRoutineTimes(r.routine_entries)`, which rejects valid multi-day stops at the same `HH:MM` (e.g., `09:00` Weekdays + `09:00` Weekends).
  3. `runRoutineSuggest` (`useNewCampaignState.ts:424-437`) filters AI-suggested stops against `spawnSet`, drops `days_of_week` on `.map(...)`, and sorts via `sortRoutineEntries` instead of `sortRoutineEntriesWithDays`.
- **Mitigation:** Fix all four sites together (`sanitizeDraftRoutine`, `reconcileStateOnWorldChange`, `hasInvalidDraftRoutines` → `findRoutineScheduleOverlaps`, and `runRoutineSuggest` → `nonSecretReachableIds` + `days_of_week` + `sortRoutineEntriesWithDays`).

### 5. Step 3 Inherit / Override / Clear & Party-Toggle State Traps
- **Trap:** A naive `useEffect` that writes `char.default_routine` into `charRoutines` whenever `selectedCharIds` changes will resurrect a routine after the user explicitly deletes it, or wipe edits when toggling characters in Step 2 or moving a character into/out of a party in Step 3.
- **Mitigation:**
  - Store explicit user overrides in `charRoutineOverrides: Record<string, DraftStartingRoutine | null>` (cleared when `selectedWorldId` changes, or pruned on Step 2 character deselection).
  - Resolve the effective solo routine purely during render/payload-build (`override !== undefined ? override : resolveInheritedCharacterRoutine(...)`), and keep party-membership exclusion strictly at display/payload time (`soloCharacters`) so toggling a character in/out of a party restores their inherited/customized routine immediately.

### 6. Unsaved Drafts, AI Suggest Edge Filtering & Duplicate Speed Controls
- **Trap A (`routine_extractor.py:451-458` hard-filters secret/blocked edges):** Even if `suggest_world_movement_plan` expands `allowed_locations` using request `known_secret_links`/`bypass_blocked_links`, `_format_locations_and_edges_context` currently filters `and not edge.is_secret and not edge.is_blocked`, hiding override-unlocked passages from the LLM prompt.
- **Trap B (Unsaved Creation Wizard drafts):** `suggest_world_movement_plan` currently requires persisted `unit_id`/`member_ids` (`404` for unsaved Creation Wizard drafts).
- **Trap C (Duplicate speed inputs in Character Editor):** `RoutineStopsEditor` renders a speed input unless `hideSpeedControl={true}` is passed, while `TravelSettingsPanel` also renders a speed/pace input.
- **Mitigation:**
  - Extend `MovementPlanSuggestRequest` with optional `character_summary`, `known_secret_links`, and `bypass_blocked_links`; thread those overrides into `suggest_unit_movement_plan` and `_format_locations_and_edges_context` using `is_edge_traversable(...)`.
  - Pass `hideSpeedControl={true}` to `RoutineStopsEditor` inside `CharacterDefaultRoutineSection` so `TravelSettingsPanel` is the single speed/pace control.
  - Disable routine UI with a clear status note when a linked world has a non-parseable `starting_timestamp` or `< 2` locations, and skip pre-populating routines in Step 3 and `AddCampaignCharacterModal` without failing campaign creation.

### 7. Layer Boundaries, Clean-Room `tsc` & Modular CSS Compliance
- **Mitigation:** Keep `app.schemas` leaf-safe (`tach check`); keep CSS inside existing `@layer` partials (`06b-map-links-stance-and-schedule.css`, `13f-clock-routines.css`) with zero `!important`; verify clean-room `tsc --typeRoots ./node_modules/@types --noEmit`, Node-only Vitest, `mechanics:check`, `arch:check`, `css:audit`, `check_code_budgets.py --check`, and `generate_arch_docs.py --check`.

### 8. `AddCampaignCharacterModal` Same-Room Guard & Mutual Exclusivity
- **Trap:** `campaigns.py:648` raises `ValueError("Off-screen movement plans cannot be assigned when placing a character in the current room.")` when `movement_plan_spec` is set alongside `target_loc_id == active_loc_id`, and `AddCampaignCharacterModal.tsx:633` hides schedule controls under `!isSameRoom`. Additionally, off-screen joins can have both `"Assign off-screen movement plan"` (`assignMovementPlan`) and `"Apply character's default daily routine"` (`applyDefaultRoutine`) visible at once.
- **Mitigation:**
  - Render the pre-checked `applyDefaultRoutine` checkbox in `AddCampaignCharacterModal` regardless of `isSameRoom` (for both same-room and off-screen joins), and keep `applyDefaultRoutine` mutually exclusive with `assignMovementPlan` when `!isSameRoom`.
  - In `campaigns.py:647-659`, keep the `target_loc_id == active_loc_id` error strictly on explicit `movement_plan_spec`, and allow `apply_default_routine=True` for both off-screen and same-room joins (passing `player_location_id=active_loc_id` into `build_movement_plan` so same-room joins initialize cleanly as `status="paused_on_scene"`, and pruning any stops absent from the branch's materialized world).

### 9. Existing Tests Asserting Old `spawn_pool_ids`-Only Step 3 Restriction
- **Trap:** Expanding Step 3 routines and `suggest_world_movement_plan` from `spawn_pool_ids` to `non_secret_reachable_location_ids` intentionally invalidates existing negative assertions in:
  - `backend/tests/test_clock_routines.py:318` (expects `403` on non-spawn visible `Ops Office` in Step 3),
  - `backend/tests/test_narrative_routines.py:1188-1278` (asserts `suggest_world_movement_plan` restricts to `spawn_pool_ids`), and
  - `frontend/src/components/__tests__/clockRoutinesUi.test.tsx:485-510` (if `reconcileStateOnWorldChange` test cases rely on spawn-only stripping).
- **Mitigation:** Update those existing assertions inside **Stage 2** (backend) and **Stage 4** (frontend) right alongside the pool expansion so every intermediate stage verification exits green.
