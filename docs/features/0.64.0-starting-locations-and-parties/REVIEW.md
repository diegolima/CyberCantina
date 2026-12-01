---
feature: starting-locations-and-parties
epic: offscreen-movement-and-routines
github_issue: 1
target_version: 0.64.0
document_type: review
status: completed
last_updated: 2026-12-01
---

# Pre-Implementation Review — Starting Locations & Campaign Parties (`0.64.0`)

## Architectural Traps & Mitigations

1. **Turn 0 `active_location_id` vs. `root_char_state.current_location_id` Coupling (CRITICAL):**
   - **Trap:** `backend/app/db/repos/campaigns.py` (`primary_loc_id = loc_map.get(character.id, start_loc.id)`) currently moves the *player's* Turn 0 `active_location_id` to `character.id`'s override location, while `root_char_state` at L280 uses that same `primary_loc_id`. Meanwhile `crud_and_state.py` snaps `start_in_party_character_ids` to `loc_map.get(primary_char_id, start_loc.id)`. Decoupling `primary_loc_id` into `player_loc_id = start_loc.id` without separately resolving `root_char_state.current_location_id` would accidentally pin `character.id` to `start_loc.id` even when assigned to a Character Starting Location!
   - **Mitigation:** Maintain two distinct variables in `campaigns.py` (`create_campaign`): `player_loc_id = start_loc.id` (used strictly for `WorldStateSnapshot.active_location_id`, player party `location_id`, `start_in_party_character_ids` snapping, and `build_first_visit_arrival_bundle`) and `primary_char_loc_id = loc_map.get(character.id, start_loc.id)` (used for `root_char_state.current_location_id`).

2. **Turn 0 `visited_location_ids`, `root_cognitions`, `speaker_order`, and `active_speaker_id` Leakage (CRITICAL):**
   - **Trap:** `campaigns.py` (L242–L244) passes `[loc_map.get(ec.id, start_loc.id) for ec in extra_characters]` as `extra_visited_location_ids`, marking off-screen rooms as visited on Turn 0. Lines 318–326 unconditionally build `root_cognition` for `character.id` even when off-screen. Lines 340–342 unconditionally prepend `character.id` to `speaker_list`, and L356 falls back `active_speaker_id` to `character.id` when `speaker_list` is empty.
   - **Mitigation:** Omit off-screen character spawns from `extra_visited_location_ids` on Turn 0. Build `root_cognitions` strictly for characters whose starting location equals `player_loc_id` (setting `root_cognition = CognitionBlock(skipped=True)` when `character.id` starts off-screen). Build `speaker_list` strictly from characters co-located at `player_loc_id`, and set `PreTurnAnalysis.active_speaker_id` (`str | None`) to `speaker_list[0] if speaker_list else None` when `effective_actor_id == "__narrator__"`.

3. **`campaigns.character_id` `NOT NULL` Constraint When Zero Characters Start With Player:**
   - **Trap:** `campaigns.character_id` is `TEXT NOT NULL REFERENCES characters(id)` in `schema.sql`. If all selected characters start at off-screen Character Starting Locations, `req.character_id` cannot be `None`.
   - **Mitigation:** Always keep `campaigns.character_id` populated with a valid selected participant character ID (`focus_character_id` when co-located, else `all_char_ids[0]`) for DB integrity while setting Turn 0 `actor_id = "__narrator__"` and `start_focus = "world"`. Verify subsequent Turn 1 solo execution works cleanly when `active_location_id` has zero characters.

4. **SQLite Row Hydrator, Real Schema Symbols, `seed_modified`, and Mid-Campaign Immutability:**
   - **Trap:** Omitting `backend/app/db/repos/campaign_spatial.py:_row_to_location` (L1567–L1588) causes `is_character_starting_location` to silently deserialize as `False` everywhere even when persisted as `1`. Missing `CANONICAL_LOCATION_KEYS` in `backend/app/schemas/world.py` causes `.zcc` world imports to misclassify the flag into `unsupported_fields`. Missing `bool(loc.is_character_starting_location)` in `worlds.py:_loc_tuples` (L113–L144) fails to set `seed_modified = 1` when editing `The Green Lie`. Leaving mid-campaign map edit rules unspecified in `campaign_map_update.py` risks unintended live mutations or save errors. (Note also: `world_locations.py` L483/579/697 are `INSERT`s for improvised runtime rooms that default to `0`, not `SELECT`s.)
   - **Mitigation:** Wire `is_character_starting_location` through `WizardLocationNodeLLMOutput` (`to_location_draft()`), `LocationNodeDraft` / `LocationNodeCommitDraft`, `LocationNode`, `CANONICAL_LOCATION_KEYS` in `schemas/world.py`; `campaign_spatial.py` (`_row_to_location` and `metadata_override_json` L1410–L1416); `worlds.py` (`create_world`, `update_world`, `_loc_tuples`); `world_wizard.py` (`_normalize_topology` + `_fallback_world_expansion`); `useTopologyMutations.ts` / `worldDraftMappers.ts`; and `campaign_map_update.py` (reject designating/changing `is_character_starting_location` mid-campaign like `is_starting_location`, while preserving base values).

5. **Legacy `schema_init.py` Table-Rebuild Column Drop (CRITICAL):**
   - **Trap:** `backend/app/db/repos/schema_init.py` has both inline `ALTER TABLE location_nodes` checks (~L1379–L1381) and a legacy `location_nodes_migrated` table-rebuild block (~L1904–L1942 for `world_media` FK removal). Adding `ALTER TABLE` before L1904 without updating `location_nodes_migrated` DDL and `copy_cols` (L1906–L1928) causes legacy DBs to drop `is_character_starting_location` on startup.
   - **Mitigation:** Add `is_character_starting_location INTEGER NOT NULL DEFAULT 0` to `location_nodes_migrated` DDL + `copy_cols` **and** place the idempotent `ALTER TABLE location_nodes ADD COLUMN ...` check after L1945, verified with a legacy-FK-rebuild migration test.

6. **Seed Version Bump & Existing User Updates (`The Green Lie` v4):**
   - **Trap:** Bumping `SHOWCASE_WORLD_SEED_VERSION` from `3` to `4` before Stage 1 hydration is complete breaks existing seed tests (`backend/tests/test_seed_asset_updates.py`, `backend/tests/test_showcase_seeding_and_public_media.py`, `backend/tests/test_spatial_edges.py`). Additionally, in `seed_updates.py`, `mode="replace"` delegates to `seed.py:_populate_green_lie_world_rows`, whereas `mode="copy_and_update"` clones the user's existing world via `_clone_world_row` (L318–L344)—which must carry `loc.is_character_starting_location` so user-customized spawns aren't lost.
   - **Mitigation:** Complete and verify Stage 1 first; then atomically update `the_green_lie/world.json`, `seed_catalog.py`, `seed.py:_populate_green_lie_world_rows`, `seed_updates.py:_clone_world_row`, and the affected seed tests.

7. **`crud_and_state.py` Validation Ordering & `clerk_placement.py` Pre-Persistence Input Type (CRITICAL):**
   - **Trap:** `crud_and_state.py` calls `generate_clerk_starting_placement` (L135) *before* `repo.create_campaign` (L151) mints `root_turn_id` and `PartyRecord`s, never validates `req.character_locations` against `world.locations` (causing SQLite FK `500`), and catches `ValueError` from `repo.create_campaign` as HTTP `400` (L169–L170) instead of `422`.
   - **Mitigation:** Validate `req.character_locations`, `starting_npc_parties`, and `start_focus == "character"` co-location upfront in `crud_and_state.py` with explicit `HTTPException(status_code=422, ...)` *before* Clerk dispatch or `repo.create_campaign`; type `clerk_placement.py` to accept `Sequence[StartingNpcPartySpec | PartyRecord] | None = None`.

8. **4-Step `NewCampaignModal` Breaking Existing Unit & Playwright E2E Tests (CRITICAL):**
   - **Trap:** Refactoring `NewCampaignModal` from 3 steps to 4 steps shifts `"Launch Campaign"` from Step 3 to Step 4 and removes `Start in Party` from Step 2. `frontend/e2e/01-auth-and-home-catalog.spec.ts` (L110–L123) and `frontend/src/components/__tests__/newCampaignModal.test.tsx` currently assume 3 steps, and `handleSubmit` (L248–L260) never passes `character_locations`.
   - **Mitigation:** Wire `character_locations` and `starting_npc_parties` into `handleSubmit`, update `newCampaignModal.test.tsx` and `frontend/e2e/01-auth-and-home-catalog.spec.ts` directly inside Stage 5 (never deferred), and run `npm --prefix frontend run test:e2e`.

9. **Draft State Reset & `focusCharId` Re-Anchoring in `NewCampaignModal`:**
   - **Trap:** Going Back from Step 3/4 to change World (Step 1), deselect Characters (Step 2), or move the currently focused character off-screen while another remains at `start_loc` can leave stale location IDs, `< 2`-member NPC parties, or an off-screen `focusCharId`.
   - **Mitigation:** On world change, reset invalid `charLocationMap` and `draftNpcParties`; on character deselection, prune from `startInPartyIds`, `charLocationMap`, and `draftNpcParties` (auto-dissolving `< 2`-member parties and reassigning `leader_id`); on placement change, recompute `coLocatedCharacters`, switch `startFocus` to `"world"` if empty, or re-anchor `focusCharId` to the first remaining co-located character when the current `focusCharId` moves off-screen.

10. **Spoiler Masking Across Map & Codex Surfaces:**
    - **Trap:** Omitting `CodexLocationDetail.tsx` (L110–L120) or rendering `"Character Spawn"` badges in live campaign Player Mode leaks meta spawn info on unexplored/secret rooms.
    - **Mitigation:** Gate badges strictly with `mode === "editor" || unlockLore` on `SpatialTopologyCanvas` / `MapDetailsDrawer`, and `!isCampaignMode || unlockLore` on `WorldCodexTab` / `CodexLocationDetail`. Hide the `"Character Starting Location"` toggle in `MapDetailsDrawer` whenever `mode !== "editor"`.

11. **Layering & Facade Seams (`tach.toml` & `.dependency-cruiser.cjs`):**
    - **Trap:** Importing router types into `backend/app/schemas/` or `db/repos/` violates `tach.toml`, and omitting re-exports on `backend/app/routers/campaigns.py` breaks test monkeypatch seams.
    - **Mitigation:** Place `StartingNpcPartySpec` in leaf `backend/app/schemas/party.py`, re-export it cleanly on `routers/campaign_routes/schemas_and_gate.py` / `routers/campaigns.py`, and keep `NewCampaignModal` pure helper logic testable in Node-only Vitest.
