---
feature: starting-locations-and-parties
epic: offscreen-movement-and-routines
github_issue: 1
target_version: 0.64.0
document_type: plan
status: completed
last_updated: 2026-12-01
---

# Implementation Plan — Starting Locations & Campaign Parties (`0.64.0`)

**Epic:** [Off-Screen Movement & Routines](../../epics/offscreen-movement-and-routines.md)  
**GitHub Issue:** [#1](https://github.com/diegolima/CyberCantina/issues/1)

## Stage 0: Feature Package Lifecycle
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Obtain explicit user approval before editing production code

## Stage 1: Backend Schema, Persistence & `.zcc` Serialization
*(Complete Stage 1 and verify `pytest` passes before Stage 2 bumps `SHOWCASE_WORLD_SEED_VERSION`.)*
- [x] Add `is_character_starting_location INTEGER NOT NULL DEFAULT 0` to `location_nodes` in `backend/app/db/schema.sql`, and add it to **both** the legacy `location_nodes_migrated` rebuild DDL + `copy_cols` (~L1904–L1928) **and** an idempotent `ALTER TABLE location_nodes ADD COLUMN` check after L1945 in `backend/app/db/repos/schema_init.py`
- [x] Add `is_character_starting_location: bool = False` (mutually exclusive with `is_starting_location`) to `WizardLocationNodeLLMOutput` (including `to_location_draft()`), `LocationNodeDraft` (inherited by `LocationNodeCommitDraft`), `LocationNode`, and `CANONICAL_LOCATION_KEYS` in `backend/app/schemas/world.py`
- [x] Add `StartingNpcPartySpec` leaf model to `backend/app/schemas/party.py`
- [x] Wire `is_character_starting_location` across:
  - `backend/app/db/repos/campaign_spatial.py` (`_row_to_location` ~L1567–L1588 and `metadata_override_json` handling ~L1410–L1416)
  - `backend/app/db/repos/worlds.py` (`create_world`, `update_world`, and `_loc_tuples` ~L113–L144 for `seed_modified` detection)
  - `backend/app/db/repos/campaign_map_update.py` (reject designating `is_character_starting_location` on new mid-campaign rooms or toggling it on existing rooms mid-campaign, while preserving base values on save)
  - *(Verify `backend/app/db/repos/world_locations.py` improvised inserts continue defaulting `is_character_starting_location = 0`)*
- [x] Round-trip `is_character_starting_location` in `backend/app/services/import_export_service.py` and `backend/app/services/zcc_campaign_io.py` (with safe `False` fallback for older `.zcc` archives)

## Stage 2: World Wizard & `The Green Lie` Seed v4
- [x] Update `backend/app/prompts/defaults.py` and `backend/app/wizards/world_wizard.py` (`_normalize_topology` deterministic mutual-exclusivity normalization + `_fallback_world_expansion` flagging a secondary room such as `outer_courtyard`) so generated world drafts flag 1–3 secondary non-secret rooms as `is_character_starting_location`
- [x] Atomically update `The Green Lie` seed v4:
  - Flag sensible non-secret public locations in `backend/app/db/showcase_data/the_green_lie/world.json` as `"is_character_starting_location": true`
  - Bump `SHOWCASE_WORLD_SEED_VERSION` `3 -> 4` in `backend/app/db/seed_catalog.py`
  - Propagate `is_character_starting_location` in `backend/app/db/seed.py` (`_populate_green_lie_world_rows`) and `backend/app/db/seed_updates.py` (`_clone_world_row` ~L318–L344)
  - Update version assertions in `backend/tests/test_seed_asset_updates.py`, `backend/tests/test_showcase_seeding_and_public_media.py`, and `backend/tests/test_spatial_edges.py`

## Stage 3: Backend Campaign Creation, Turn 0 Hygiene & Clerk Staging
- [x] Add `starting_npc_parties: list[StartingNpcPartySpec]` to `CampaignCreateRequest` (`backend/app/routers/campaign_routes/schemas_and_gate.py`) and preserve facade re-exports on `backend/app/routers/campaigns.py` (including `StartingNpcPartySpec` if needed)
- [x] Update `create_campaign` in `backend/app/routers/campaign_routes/crud_and_state.py` to validate upfront (raising `HTTPException(status_code=422)` **before** Clerk staging or `repo.create_campaign`):
  - All `character_locations` values reference valid `location_id`s in `world.locations`
  - All `starting_npc_parties` have `>= 2` unique participant members, no overlap with `start_in_party_character_ids` or other NPC parties, valid `leader_id`, and valid `location_id`
  - `start_focus == "character"` targets a character starting at `start_loc.id`
  - Snap `start_in_party_character_ids` strictly to `start_loc.id`, sync `starting_npc_parties` member locations, and pass co-located starting NPC parties to Clerk staging
- [x] Update `create_campaign` in `backend/app/db/repos/campaigns.py` to:
  - Anchor `player_loc_id = start_loc.id` for `active_location_id`, player party `location_id`, `start_in_party_character_ids` snapping, and Turn 0 `build_first_visit_arrival_bundle`
  - Keep `root_char_state.current_location_id = loc_map.get(character.id, start_loc.id)` independent from `player_loc_id`
  - Exclude off-screen character spawns from Turn 0 `visited_location_ids` and `root_cognitions` (using `CognitionBlock(skipped=True)` when `character.id` starts off-screen)
  - Build `speaker_list` strictly from characters at `player_loc_id` and set `PreTurnAnalysis.active_speaker_id` to `speaker_list[0] if speaker_list else None` when `effective_actor_id == "__narrator__"`
  - Materialize `root_parties` for both the player party and `starting_npc_parties`
- [x] Extend `generate_clerk_starting_placement` and `build_fallback_placement_prose` in `backend/app/engine/clerk_placement.py` to accept `starting_npc_parties: Sequence[StartingNpcPartySpec | PartyRecord] | None = None` and introduce co-located starting NPC parties naturally (name, leader, `shared_goal`)

## Stage 4: Frontend World/Map Editor & Codex Support
- [x] Add `is_character_starting_location` to `frontend/src/types/world.ts` and `StartingNpcPartySpec` / `CreateCampaignPayload.starting_npc_parties` to `frontend/src/types/{party,turn}.ts`
- [x] In `frontend/src/components/map/MapDetailsDrawer.tsx`: render the mutually exclusive **"Character Starting Location"** toggle **only** when `mode === "editor"`; implement `computeSecretOnlyCharacterStartIds(locations, edges)` (BFS over `!e.is_secret` edges) in `frontend/src/components/map/mapValidation.ts` and display a non-blocking warning banner in `MapDetailsDrawer`
- [x] Propagate `is_character_starting_location` through `useTopologyMutations.ts`, `topologyProjection.ts`, `mapSearch.ts`, `worldDraftMappers.ts`, and `WorldInspectorModal.tsx`
- [x] Render subtle Character Spawn badges in `SpatialTopologyCanvas.tsx` (gated by `mode === "editor" || unlockLore`), `WorldCodexTab.tsx`, `CodexLocationDetail.tsx` (`!isCampaignMode || unlockLore`), and `WorldInspectorModal.tsx` (never in live campaign Player Mode)

## Stage 5: Frontend 4-Step `NewCampaignModal` Wizard
- [x] Extract pure state/validation helpers for Step 3 placements, NPC party builder, world/character reset hygiene, and Step 4 Greeting eligibility + `focusCharId` re-anchoring
- [x] Refactor `frontend/src/components/NewCampaignModal.tsx` into 4 steps: (1) World & Persona, (2) Select Characters, (3) Starting Locations & Parties (`Your Party`, `NPC Parties`, `Solo Characters`), (4) Opening Scene & Voice (`World Atmosphere` always enabled with description fallback; `Character Greeting` gated to co-located characters); wire `character_locations` and `starting_npc_parties` into `handleSubmit`
- [x] Add clean CSS styles in the matching `frontend/src/styles/` domain file (aligned with `00-tokens.css` and `02-primitives.css`, zero `!important`)
- [x] Immediately update `frontend/src/components/__tests__/newCampaignModal.test.tsx` and `frontend/e2e/01-auth-and-home-catalog.spec.ts` (L110–L123) for the 4-step wizard inside Stage 5

## Stage 6: Verification Matrix & Documentation Sync
- [x] Backend concrete test gates:
  - Legacy `schema_init` rebuild test (`world_media` FK trigger preserves `location_nodes.is_character_starting_location`)
  - `.zcc` world export/import round-trip asserting `world.unsupported_fields == {}` (verifies `CANONICAL_LOCATION_KEYS`)
  - `worlds.py` `seed_modified == 1` detection on toggling `is_character_starting_location` + `mode="copy_and_update"` preservation test
  - `POST /api/campaigns` `422` boundary tests (unknown `character_locations` ID -> `422` not `500`, overlapping `start_in_party_character_ids`/`starting_npc_parties`, `< 2` members, invalid `leader_id`, and `start_focus="character"` targeting an off-screen character)
  - Zero-co-located Turn 0 → Turn 1 solo integration test (`active_location_id == start_loc.id`, `visited_location_ids == [start_loc.id]`, `root_cognitions == {}`, `speaker_order == []`, `active_speaker_id is None`, clean Turn 1 solo turn)
  - Mid-campaign `PUT /api/campaigns/{id}/map` immutability test + Clerk Turn 0 group staging test + `The Green Lie` v4 seed tests
- [x] Frontend concrete test gates:
  - `SpatialTopologyCanvas`, `WorldCodexTab`, and `CodexLocationDetail` Character Spawn badge tests (`mode === "editor"` / `unlockLore === true` visible vs. `mode === "campaign"` & `unlockLore === false` hidden) + `MapDetailsDrawer` secret-only warning & `mode === "editor"` toggle visibility tests
  - `NewCampaignModal` 4-step helper & render tests (`focusCharId` re-anchoring when focused character moves off-screen while another stays co-located, world-switch & character-deselection draft party resets, `character_locations` + `starting_npc_parties` submission payload)
  - Updated `frontend/e2e/01-auth-and-home-catalog.spec.ts` passing in Playwright E2E
- [x] Full checks inside `.worktrees/starting-locations-and-parties/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check && .venv/bin/pytest tests`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run mechanics:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test && npm --prefix frontend run typecheck:e2e && npm --prefix frontend run test:e2e`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] Check `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`parties` topic) and run `npm --prefix frontend run mechanics:export` if updated

### Planned `../cybercantina-wiki` Updates *(Deferred Until Merge)*
- `Authoring-Characters-Worlds-and-Personas.md`: Document marking **Character Starting Locations** in the Map Editor and World Wizard (distinct from the player's starting hub, and secret-reachability warning).
- `Playing-Directing-and-Mechanics.md`: Document the 4-step **New Campaign** wizard (placing characters at Character Starting Locations, forming starting NPC parties with leader & shared goal, and co-location rules for Character Greeting openings).
- `Importing-and-Exporting.md`: Note `.zcc` world/campaign preservation of `is_character_starting_location` and starting NPC parties.
- Verify `Home.md` and `_Sidebar.md` links (no new page needed).
