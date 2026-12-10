---
feature: character-default-routines
target_version: 0.113.0
document_type: frd
status: completed
last_updated: 2026-12-10
---

# Feature Requirements Document (FRD)
## Pre-Populated Character Default Daily Routines

**Status:** Completed (`v0.113.0`)

---

## 1. Problem Statement

Characters linked to a world can already store a `default_starting_location_id` (`m0005`), which automatically pre-fills their starting room in New Campaign Step 3 and in `AddCampaignCharacterModal`. However, authors and players still cannot attach a recurring daily/weekly movement routine (`default_routine`) to a character template outside of a campaign.

Today, this causes three points of friction:
1. **Repeated manual setup:** Replaying a world or reusing a cast across campaigns forces players to re-author every character's daily routine from scratch in New Campaign Step 3.
2. **Step 3 location pool mismatch:** Step 3 routines currently restrict destinations and AI `Suggest` to `spawn_pool_ids` (`is_starting_location` + `is_character_starting_location`), even though players can see every non-secret-reachable location on the map from Turn 0 (`compute_non_secret_reachable_location_ids`).
3. **Secret-room routines cannot be pre-authored spoiler-safely:** An authored cast member who slips into a secret backroom cannot carry a pre-populated schedule unless Step 3 redacts secret-only stops (`"????"`) without breaking visible edits or leaking `known_secret_links`.

---

## 2. Goals & Non-Goals

### Goals
1. **World-Linked Character Default Routine (`default_routine`):** Allow authoring a pre-populated daily/weekly clock routine (`routine_entries` with `days_of_week`, `unit_speed_modifier`, `known_secret_links`, and `bypass_blocked_links`) on any character linked to a world during Creation or Edit (outside campaigns).
2. **Unified Turn-0 Visibility Pool in Step 3 & AI Suggest:** Align New Campaign Step 3 routine stop selection and `POST /api/worlds/{world_id}/movement-plan/suggest` to `non_secret_reachable_location_ids` (matching Turn-0 Player Mode visibility), while keeping starting-location dropdowns strictly on `spawn_pool_ids`.
3. **Spoiler-Safe Step 3 Prefill, Editing & Cross-World Clearing:**
   - Automatically prefill a solo character's template routine in Step 3 when `char.world_id === selectedWorld.id` and the world supports routines.
   - Ignore/clear template routines when a character is used in a different world (`char.world_id !== selectedWorld.id`), while allowing users to manually assign a new routine for that campaign.
   - Distinguish **inherited**, **customized**, and **explicitly cleared** states cleanly, with a `Default` pill and one-click `Restore default` affordance.
   - Mask stops outside `non_secret_reachable_location_ids` as `"????"` (hiding both location name and `label`, and keeping `known_secret_links` hidden in Step 3), while preserving untouched masked stops and hidden overrides when editing visible stops.
   - Fix all existing Step 3 `days_of_week` / `spawnSet` gaps (`sanitizeDraftRoutine`, `reconcileStateOnWorldChange`, `hasInvalidDraftRoutines`, and `runRoutineSuggest`).
4. **Mid-Campaign Character Addition (`AddCampaignCharacterModal`):** Pre-check an **"Apply character's default daily routine"** toggle when adding a linked character to a matching world with a canonical clock (both off-screen and same-room joins), resolving secret stops and link overrides server-side without leaking spoilers in Player Mode.
5. **Full Referential Integrity Across Lifecycle Paths:** Remap, prune, and validate `default_routine` across World CoW & in-place edits, Character CoW versions/restores, media-edit CoW forks, `.zcc` export/import, seed upgrades, and Workspace GM snapshot hashing/proposal application, plus add read-only `default_routine` awareness in Workspace GM context.

### Non-Goals
- Authoring or shipping pre-populated default routines on built-in seeded showcase characters in this feature.
- Auto-generating routines inside the AI Character Creation Wizard (`char_gen` stays identity-focused; authors click the on-demand `Suggest` wand).
- Workspace GM proposing `default_routine` edits (read-only context awareness only; proposals deferred).
- Initializing paused personal routines (`paused_in_player_party` / `paused_in_npc_party`) when a character is placed into Your Party or a Starting NPC Party in Step 3 (assigning to a party drops their solo routine for that campaign, matching current Step 3 rules).

---

## 3. Functional Requirements

### FR-1: Schema & Persistence
- **Backend Schemas (`backend/app/schemas/party.py`, `backend/app/schemas/character/records.py`):**
  - Add `CharacterDefaultRoutineSpec` (`routine_entries: list[RoutineEntry]` with `min_length=1, max_length=48` validated & sorted via `_sort_and_validate_routine_entries` preserving `days_of_week`; `unit_speed_modifier: float = Field(default=1.0, ge=0.25, le=10.0)`; `known_secret_links: list[MovementLinkOverride] = Field(default_factory=list)`; `bypass_blocked_links: list[MovementLinkOverride] = Field(default_factory=list)`).
  - Extend `StartingRoutineSpec` (`backend/app/schemas/party.py`) with `inherit_default_link_overrides: bool = False`.
  - Add `default_routine: CharacterDefaultRoutineSpec | None = None` to `CANONICAL_CHARACTER_RECORD_KEYS`, `CharacterDraft`, `CharacterRecord`, and `CharacterUpdatePayload` (version snapshots are built via `_build_character_version_snapshot` in `backend/app/db/repos/base.py:275` and hydrated with `CharacterRecord.model_validate` in `character_versions.py`).
- **Database DDL & Migration (`backend/app/db/schema.sql`, `m0006_character_default_routine.py`):**
  - Add `default_routine_json TEXT NULL` column on `characters`.
  - Add append-only migration `m0006_character_default_routine.py` adding `default_routine_json` if absent.
- **Validation & `fields_set` Update Semantics (`backend/app/db/repos/character_routine_helpers.py`, `base.py`, `characters.py`, `character_versions.py`):**
  - Mirror `_resolve_character_update_world_and_default_loc` (`base.py:249-273`):
    - If `target_world_id` is `None`, `default_routine` resolves to `None`.
    - When `"default_routine"` is omitted from `payload.model_fields_set` and `target_world_id == orig.world_id`, preserve `orig.default_routine`.
    - When `target_world_id != orig.world_id` and `"default_routine"` is omitted (or equals `orig.default_routine` verbatim), clear/sanitize against `target_world_id` (`None` unless valid on `target_world_id`).
    - When explicitly supplied on a linked world, validate strictly against `target_world_id`'s active base `location_nodes` (`created_at_turn_id IS NULL AND superseded_at_turn_id IS NULL`), and deduplicate `known_secret_links` / `bypass_blocked_links` deterministically (rejecting cross-world or unknown IDs with `ValueError` → HTTP `422`/`400`).
  - Media-edit CoW character fork (`characters.py:505-540`) must forward `default_routine=orig.default_routine`.
- **Frontend Types (`frontend/src/types/party.ts`, `frontend/src/types/character.ts`):**
  - Add `CharacterDefaultRoutineSpec`, add `inherit_default_link_overrides?: boolean` on `StartingRoutineSpec`, and add `default_routine?: CharacterDefaultRoutineSpec | null` on `CharacterRecord`, `CharacterDraft`, and `CharacterUpdatePayload`.

### FR-2: Character Authoring UI (Creation Wizard & Character Inspector)
- **Collapsible `CharacterDefaultRoutineSection` inside `CharacterBaseTab.tsx`:**
  - Place a compact, collapsible **Default Daily Routine** section immediately below *Default Starting Location* in `CharacterBaseTab.tsx`, shared across both the Character Creation Wizard (`WizardModals.tsx`) and `CharacterInspectorModal.tsx`.
  - Collapsed header shows a concise status summary (`"Not configured"` or `"N stops · X× speed"`, plus optional override badge when link overrides are configured) and an Expand/Collapse toggle.
  - Expanded body renders:
    - `RoutineStopsEditor` with `hideSpeedControl={true}` (so `TravelSettingsPanel` serves as the single speed/pace control without duplicate speed inputs), receiving `locations={linkedWorld.locations}` (all linked-world base locations, including secret and blocked rooms), `edges={linkedWorld.edges}`, `startLocationId={defaultStartingLocationId || playerStartLocId}`, `knownSecretLinks`, and `bypassBlockedLinks` so overlap and reachability warnings surface immediately during authoring.
    - Collapsible `TravelSettingsPanel` (`unlockLore={true}`) allowing the author to adjust `unit_speed_modifier` (`0.25–10.0`), `known_secret_links`, and `bypass_blocked_links`.
    - An on-demand amber AI **`Suggest`** wand (`Sparkles`) calling `POST /api/worlds/{world_id}/movement-plan/suggest` and a **`Clear`** action.
- **Eligibility & Guardrails:**
  - Disable routine authoring with a clear inline helper message when:
    1. No Home World is linked (`!linkedWorld`),
    2. The linked world lacks a canonical `YYYY-MM-DD HH:MM` `starting_timestamp`, or
    3. The linked world has fewer than 2 locations.
  - In Creation Wizard co-creation (`WizardModals.tsx:250`) and world switching (`WizardModals.tsx:531`), clear `default_routine: null` alongside `default_starting_location_id: null` when creating a new world simultaneously or switching worlds.
  - **World-Change Protection:** If `default_routine` is populated and the user changes or clears *Home World Association* in `CharacterBaseTab`, prompt/confirm before clearing `default_routine` (and `default_starting_location_id`) so multi-stop schedules are not silently lost on an accidental dropdown click.
- **AI `Suggest` for Unsaved Drafts & Authoring Overrides (`backend/app/routers/worlds.py`, `backend/app/schemas/party.py`, `backend/app/engine/routine_extractor.py`):**
  - Extend `MovementPlanSuggestRequest` with optional `character_summary: str | None = Field(default=None, max_length=600)` (for unsaved Creation Wizard drafts when `unit_id` is omitted) and optional `known_secret_links: list[MovementLinkOverride]` / `bypass_blocked_links: list[MovementLinkOverride]`.
  - Thread `known_secret_links` and `bypass_blocked_links` into `suggest_unit_movement_plan` and `_format_locations_and_edges_context` (`routine_extractor.py:442-458`) using `is_edge_traversable(...)` (replacing the hard `not edge.is_secret and not edge.is_blocked` filter so enabled override passages appear in the LLM topology context).
  - In `suggest_world_movement_plan`, default the eligible location pool to `non_secret_reachable_location_ids` from the world's starting location, expanded with any destinations reachable via the request's `known_secret_links` / `bypass_blocked_links` overrides.

### FR-3: New Campaign Step 3 — Location Pool, Prefill, `"????"` Masking & Validation
- **Align Step 3 Routine Pool to `nonSecretReachableLocations`:**
  - Compute `nonSecretReachableIds` and `nonSecretReachableLocations` in `useNewCampaignState.ts` (mirroring backend `compute_non_secret_reachable_location_ids` from `startingLoc`).
  - Gate `canConfigureStartingRoutines` on `isWorldClockParseable(starting_timestamp) && nonSecretReachableLocations.length >= 2`.
  - Pass `nonSecretReachableLocations` to solo and NPC-party `RoutineStopsEditor` instances, update `reconcileStateOnWorldChange` (`newCampaignHelpers.ts`) and `runRoutineSuggest` (`useNewCampaignState.ts:424-437`) to filter against `nonSecretReachableIds` (preserving `days_of_week` and sorting with `sortRoutineEntriesWithDays`), and update `hasInvalidDraftRoutines` (`useNewCampaignState.ts:226`) to use `findRoutineScheduleOverlaps` instead of `hasDuplicateRoutineTimes`.
  - Keep starting-location selectors (`charLocationMap`, NPC party spawn location) strictly restricted to `availableSpawnLocations` (`spawn_pool_ids`).
- **Fix `sanitizeDraftRoutine` (`frontend/src/components/newCampaignHelpers.ts`):**
  - Preserve `days_of_week` (via `normalizeRoutineDays`) and reject/deduplicate only `(target_time, days_of_week)` intersections rather than stripping `days_of_week` and deduplicating by `target_time` alone.
- **Step 3 Prefill, Override State & Cross-World Behavior (`step3RoutineHelpers.ts`, `useNewCampaignState.ts`, `NewCampaignSoloRow.tsx`):**
  - Track Step 3 solo routine overrides explicitly as `charRoutineOverrides: Record<string, DraftStartingRoutine | null>` (cleared when `selectedWorldId` changes):
    - `undefined` (key absent): inherit `char.default_routine` if `char.world_id === selectedWorld.id` and `canConfigureStartingRoutines` is true; otherwise no routine.
    - `DraftStartingRoutine`: customized/active routine for this campaign.
    - `null`: user explicitly cleared the character's default routine for this campaign.
  - If `char.world_id !== selectedWorld.id`, ignore `char.default_routine` completely (starts empty; user may manually configure a new routine for `selectedWorld`).
  - Display a subtle **`Default`** badge when the active solo routine matches the inherited template; provide a **`Restore default`** action when the user has customized or explicitly cleared an eligible character's default routine.
  - Assigning a character to **Your Party** or a **Starting NPC Party** drops their solo routine from `CreateCampaignPayload`; unassigning them back to solo in Step 3 restores their inherited (or customized) solo routine cleanly.
- **Secret-Only Stop Masking (`"????"`) & Wire Contract (`RoutineStopsEditor.tsx`, `step3RoutineHelpers.ts`, `crud_and_state.py`, `campaigns.py`):**
  - **Internal State vs. Display Masking:** Step 3 keeps each inherited stop's real `location_id` and `label` in internal draft state while rendering any stop outside `nonSecretReachableIds` in `RoutineStopsEditor` (via Step-3-only props `secretLocationDisplay="????"`, `lockSecretRowTiming={true}`, and a Step-3-accurate `secretRedactedNotice`) with destination `"????"`, `label` hidden, and `time` / `days_of_week` / `location` / `label` disabled; the Delete-row button and Clear-routine button remain enabled. (In-campaign Player Mode `RoutineStopsEditor` behavior remains unchanged.)
  - **Preserving Masked Stops Across Visible Edits:** Editing, adding, or deleting visible stops or changing `unit_speed_modifier` preserves untouched secret stops in the draft; deleting an individual `"????"` row removes only that row; clearing the routine sets the override to `null` (which drops all secret stops and sets `inherit_default_link_overrides = false`).
  - **Copy/Import Stripping:** Step 3 routine copy/import (`ScheduleImportPopover` via `scheduleImportHelpers.ts`) strips any stop outside `nonSecretReachableIds` (omitting sources with 0 visible stops) and never sets `inherit_default_link_overrides`.
  - **Concrete Wire Contract:**
    - `toCharacterRoutinesPayload` validates each solo character `cid`'s draft against `nonSecretReachableIds ∪ inheritedSecretStopIds(cid)` (whereas NPC parties validate strictly against `nonSecretReachableIds`), and sets `inherit_default_link_overrides: true` when the character's draft originated from `char.default_routine` on the matching world (remaining `false` when cleared/replaced from scratch or imported).
    - Backend `create_campaign` (`crud_and_state.py` & `campaigns.py`) replaces `spawn_pool_ids` with `non_secret_reachable_ids` (starting from `start_loc.id` across non-secret edges):
      - Rejects NPC party starting routines containing any stop outside `non_secret_reachable_ids` with `403`.
      - For solo `character_routines[cid]`, accepts each stop if `entry.location_id in non_secret_reachable_ids` **OR** `entry.location_id` is an authored stop in that character's persisted `default_routine` for `world.id` (rejecting unauthorized non-reachable IDs with `403`).
      - Attaches stored `known_secret_links` only when `r_spec.inherit_default_link_overrides` is `True` AND at least one submitted stop is outside `non_secret_reachable_ids`; attaches stored `bypass_blocked_links` when `r_spec.inherit_default_link_overrides` is `True`. Passes both into `build_movement_plan`.

### FR-4: Mid-Campaign Character Addition (`AddCampaignCharacterModal.tsx`, `schemas_and_gate.py`, `crud_and_state.py`, `campaigns.py`)
- Add `apply_default_routine: bool = False` on `CampaignAddCharacterRequest` (`backend/app/routers/campaign_routes/schemas_and_gate.py:76`).
- In `AddCampaignCharacterModal.tsx`, whenever `selectedCharacter.world_id === bundle.campaign.world_id`, `selectedCharacter.default_routine` is non-empty, and the campaign world clock is canonical (`YYYY-MM-DD HH:MM`), render a pre-checked **"Apply character's default daily routine (N stops)"** checkbox **regardless of `isSameRoom`** (for both same-room and off-screen joins), without exposing secret location names or hidden labels in Player Mode.
- When `!isSameRoom` (off-screen join), keep `applyDefaultRoutine` and `assignMovementPlan` ("Assign off-screen movement plan" custom `ScheduleEditor`) mutually exclusive: enabling `assignMovementPlan` unchecks `applyDefaultRoutine`; re-enabling `applyDefaultRoutine` unchecks `assignMovementPlan` and clears `draftMovementPlan`.
- In `campaigns.py:647-659` (`add_character_to_campaign`):
  - Keep the existing `target_loc_id == active_loc_id` error strictly on explicit `movement_plan_spec`.
  - When `apply_default_routine=True` and no explicit `movement_plan_spec` is provided (and `char.world_id == campaign.world_id` and `char.default_routine` exists on a canonical clock), resolve and prune `char.default_routine` server-side against the campaign branch's materialized locations/edges and initialize the character's `MovementPlan` via `build_movement_plan(..., player_location_id=active_loc_id)` (so same-room joins initialize cleanly in `status = "paused_on_scene"` and off-screen joins start active; skip plan creation cleanly if 0 valid stops remain).

### FR-5: Lifecycle, CoW Remapping, `.zcc`, Seed Upgrades & Workspace GM
- **World CoW & In-Place Edits (`worlds/update.py`, `worlds/update_graph.py`):**
  - Snapshot active linked characters' `default_routine_json` alongside `default_starting_location_id` before replacing containers/locations/edges.
  - Remap every `routine_entries[*].location_id` and `known_secret_links`/`bypass_blocked_links` endpoint via `loc_id_map` (works for both `reuse_ids=False` CoW forks and `reuse_ids=True` in-place edits).
  - Prune any routine stop whose location was deleted and any link override whose endpoint location or matching world edge no longer exists; if 0 stops remain, set `default_routine_json = NULL`.
- **Character CoW Versions & Restore (`base.py`, `character_versions.py`):**
  - Include `default_routine` in `_build_character_version_snapshot` (`base.py:275`) and dirty-fork equality checks (`character_versions.py`).
  - On `restore_character_version`, re-validate and prune stop IDs and link overrides against the linked world's current base locations/edges (setting `default_routine = None` if empty or unlinked).
- **`.zcc` Export & Import (`zcc/exporter.py`, `zcc/ingest_personas_characters.py`):**
  - On export: strip `default_routine = None` when `char.world_id not in exported_world_ids` (matching `default_starting_location_id`).
  - On import: remap all `routine_entries[*].location_id` and `known_secret_links`/`bypass_blocked_links` endpoints via `id_remap`, validate against the imported world's locations/edges, and clear to `None` if empty or unlinked.
- **Seed Updates (`db/seed_updates.py`):**
  - Select `default_routine_json` in `linked_chars` (`L623`) and support BOTH `loc_id_remap` (ID-based remapping) and name-based remapping (`old_loc_name_by_id` → `new_loc_id_by_name` across all base locations, not only `new_char_start_by_name`) plus edge-pair pruning when upgrading seeded worlds while preserving user-modified characters.
- **Workspace GM (`engine/workspace_gm/proposals_common.py`, `character_proposals.py`, `context_builder.py`):**
  - Include `default_routine` in `compute_character_snapshot_hash` (`proposals_common.py:162`) and preserve `orig.default_routine` inside `apply_character_proposal` (`character_proposals.py:493-525`) so unrelated character proposals do not wipe `default_routine`.
  - Include a concise read-only `default_routine` summary (stop count, entries with location names/days, speed, link overrides) in `context_builder.py`; do not expose `default_routine` mutation proposal tools in this feature.
- **In-App Codex (`mechanicsCatalog.ts`):**
  - Update the `spatial-parties` mechanics article (and regenerate `game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`) to document pre-populated character default routines and Step 3 `"????"` secret-stop masking.

---

## 4. Acceptance Criteria
1. Authors can add, edit, reorder, AI-suggest (for both saved and unsaved Creation Wizard characters, including override-unlocked passages), and clear a `default_routine` (including `days_of_week`, speed, `known_secret_links`, and `bypass_blocked_links`) on any world-linked character in both Creation and Edit, and cannot do so on standalone or non-clocked worlds.
2. Changing or clearing *Home World Association* while a routine is configured prompts before clearing `default_routine`; omitted `default_routine` on same-world partial updates preserves the existing routine.
3. In New Campaign Step 3, matching-world solo characters auto-populate their `default_routine` with a `Default` pill, allow editing visible stops, allow clearing/restoring default, drop their solo routine when assigned to a party (and restore when unassigned), and clear/ignore `default_routine` when launched in a different world.
4. Secret-only stops (outside `non_secret_reachable_location_ids`) render as `"????"` with labels, timing, and `known_secret_links` hidden/locked in Step 3, survive edits to visible stops intact, can be deleted individually or via Clear, are stripped on routine copy/import, and attach stored link overrides on campaign start only when `inherit_default_link_overrides=True`.
5. Weekly `days_of_week` entries survive `sanitizeDraftRoutine`, `reconcileStateOnWorldChange`, `hasInvalidDraftRoutines`, `runRoutineSuggest`, and Step 3 campaign creation intact.
6. Mid-campaign `AddCampaignCharacterModal` honors the pre-checked default-routine toggle on matching clocked worlds for both same-room (`paused_on_scene`) and off-screen joins without leaking secret destinations, and stays mutually exclusive with custom off-screen schedules.
7. Editing a world (both in-place and CoW fork), media-edit CoW character forks, restoring a character version, applying unrelated Workspace GM character proposals, upgrading seeds (ID- and name-based), and `.zcc` export/import preserve valid remapped routines and prune deleted locations cleanly.
8. All backend checks (`ruff`, `pyright`, `tach`, `pytest`), frontend checks (`lint`, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`), `check_code_budgets.py --check`, and `generate_arch_docs.py --check` pass.
