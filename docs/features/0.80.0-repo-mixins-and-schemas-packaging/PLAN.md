---
feature: repo-mixins-and-schemas-packaging
epic: codebase-modularization-and-budgets
github_issue: 11
target_version: 0.80.0
document_type: plan
status: completed
last_updated: 2026-12-04
---

# Implementation Plan — Repository Mixins & Pydantic Schema Packaging

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#11](https://github.com/diegolima/CyberCantina/issues/11)

## Stage 0: Feature Package Gate
- [x] Create isolated worktree `.worktrees/repo-mixins-and-schemas-packaging` (`feat/repo-mixins-and-schemas-packaging`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Obtain explicit user approval before editing production code

## Stage 1: Decompose `backend/app/schemas/character.py` (`1,663 LOC`) -> `backend/app/schemas/character/`
- [x] Create strictly acyclic 4-module bottom-up DAG + `__init__.py` under `backend/app/schemas/character/` (every `.py` file `<= 800 LOC`, `__init__.py <= 180 LOC`):
  1. `items_and_markup.py` (~450 LOC; leaf): Item constants/normalizers/`ItemInstance`/`coerce_item_list`/`format_item_names`/`dump_items_json`, `VALID_EMOTIONS`, `BASELINE_MOOD_PRESETS`, `normalize_starting_mood`, plan/markup regex constants & `sanitize_character_markup`
  2. `records.py` (~560 LOC; imports `items_and_markup`): `VoiceAnchor`, `CharacterObjective`, `CharacterObjectiveOverrideRequest`, `BaselinePsyche`, `MemoryShard`, `merge_superseded_turn_ids`, `GalleryImage`, unsupported-field helpers, `_CharacterFieldsBase`, `CharacterWizardDraft`, `CharacterRecord`, `CharacterSeedUpdateResponse`, `CharacterVersionSummary`, `CharacterUpdatePayload`
  3. `wizard.py` (~350 LOC; imports `items_and_markup`, `records`): `CharacterWizardSeed`, `CharacterWizardPass1LLMOutput`, `CharacterWizardPass2LLMOutput`, `CharacterWizardPass3LLMOutput`, `CharacterWizardLLMOutput`, and 6 extraction request/response models
  4. `runtime.py` (~340 LOC; imports `items_and_markup`, `records`): `CognitionBlock`, `CharacterJoinEntryMode`, `CharacterJoinMetadata`, `CharacterStateSnapshot`
  5. `__init__.py` (`<= 180 LOC`): Thin re-export facade preserving all 62 defined symbols; atomically `git rm` `backend/app/schemas/character.py`
- [x] Verify Stage 1:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_character_wizard_pipeline.py tests/test_character_media.py tests/test_item_inventory_system.py tests/test_character_agents_and_arbitration.py tests/test_affective_engine_math.py tests/test_affective_context_and_cognition.py tests/test_character_attributes_and_versions.py -q`

## Stage 2: Decompose `backend/app/schemas/world.py` (`2,002 LOC`) -> `backend/app/schemas/world/`
- [x] Create strictly acyclic 5-module bottom-up DAG + `__init__.py` under `backend/app/schemas/world/` (every `.py` file `<= 800 LOC`, `__init__.py <= 260 LOC`):
  1. `edges_and_directions.py` (~630 LOC; leaf): Edge distance/speed/obstacle constants & normalizers (`LocationEdge` under `TYPE_CHECKING` for `resolve_revealed_edge_pairs`), travel duration formatters, lore category/tag normalizers, compass constants & helpers
  2. `entities.py` (~520 LOC; imports `edges_and_directions`): `WorldGlobalRules`, `GhostCoord` + ghost-coord helpers, `LoreNode`, `WorldMediaItem`, `LocationContainer`, `LocationProp`, `LocationNode`, `LocationEdge`, `NeighborLocationView`
  3. `drafts.py` (~420 LOC; imports `edges_and_directions`, `entities`): `BaseLoreNodeInput`, `WorldLoreNodeDraft`, `LoreNodeDraft`, `LocationLoreNodeDraft`, `WizardLoreNodeLLMOutput`, `WizardLocationNodeLLMOutput`, `LocationNodeDraft`, `LocationEdgeDraft`, `WorldWizardSeed`, `WorldWizardDraft`, `LocationContainerDraft`, `LocationNodeCommitDraft`, `WorldMapReimagineRequest`, `WorldMapDraft`
  4. `validation_and_unsupported.py` (~435 LOC; imports `entities`, `drafts`): `_enforce_world_level_lore_nodes`, `validate_container_hierarchy_integrity`, `sanitize_location_anchors`, `validate_world_reachability`, canonical key sets & unsupported-field extraction helpers
  5. `records.py` (~140 LOC; imports `entities`, `drafts`, `validation_and_unsupported`): `WorldWizardCommitPayload`, `WorldRecord`, `WorldSeedUpdateResponse`, `WorldUpdatePayload`, `CampaignLocationLoreUpdatePayload`, `CampaignContainerLoreUpdatePayload`, `CampaignLocationPropsUpdatePayload`
  6. `__init__.py` (`<= 260 LOC`): Thin re-export facade preserving all 99 defined symbols; atomically `git rm` `backend/app/schemas/world.py`
- [x] Verify Stage 2:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_location_containers.py tests/test_first_class_map_links.py tests/test_spatial_consistency_persistence.py tests/test_layered_lore.py tests/test_world_media.py -q`

## Stage 3: Decompose `backend/app/schemas/turn.py` (`1,741 LOC`) -> `backend/app/schemas/turn/`
- [x] Create strictly acyclic 5-module bottom-up DAG + `__init__.py` under `backend/app/schemas/turn/` (every `.py` file `<= 800 LOC`, `__init__.py <= 200 LOC`):
  1. `pre_turn.py` (~500 LOC; leaf): Whisper/dice/choice/prop/check/PreTurn models, `RecallSourceType`, `RecalledMemoryItem`, `WorldStateSnapshot`, `NarrativeVoice`, `CampaignWorldSettings`, `FirstVisitDescriptionCard`, `FirstVisitMediaItem`
  2. `post_turn_world.py` (~425 LOC; imports `pre_turn`): `ImprovisedLocationSpec`, `ImprovisedLinkSpec`, `ExtractedCharacterMemory`, `MajorEventSpec`, `MajorEventRecord`, `WorldPostTurnDelta`
  3. `post_turn_deltas.py` (~480 LOC; imports `pre_turn`, `post_turn_world`): `CharacterLocationTransition`, `ObjectiveAction`, `ObjectiveTransitionRecord`, `CharacterAgentDelta`, `PersonaGossipEvent`, `DisputedItemDecision`, `ArbitrationRulingRecord`, `InventoryArbitrationResult`, `PostTurnStateDelta`
  4. `progress_and_episodes.py` (~165 LOC; imports `pre_turn`, `post_turn_world`, `post_turn_deltas`): Phase 3/4/5 spotlight, roster, progress events & callbacks, `EpisodicChunkLLMOutput`, `EpisodicChunkRecord`
  5. `records_and_requests.py` (~290 LOC; imports `pre_turn`, `post_turn_deltas`, `progress_and_episodes`): `TurnNodeRecord`, `CampaignRecord`, `CampaignStateBundle`, `CampaignTurnDelta`, `CampaignMapUpdatePayload`, `CampaignCharacterMemoriesUpdateRequest`, `TurnSubmitRequest`
  6. `__init__.py` (`<= 200 LOC`): Thin re-export facade preserving all 67 defined symbols PLUS the 4 transitive foreign re-exports (`CanonicalOutcomeTier`, `CharacterStateSnapshot`, `RelationalEventSpec`, `TurnTelemetry`); atomically `git rm` `backend/app/schemas/turn.py`
- [x] Verify Stage 3:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_engine_and_branches.py tests/test_character_choices.py tests/test_dice_rolls_and_reactions.py tests/test_parties.py tests/test_turn_pipeline_decomposition.py tests/test_gm_mechanics.py -q`

## Stage 4: Decompose `backend/app/db/repos/worlds.py` (`2,482 LOC`, 3 fns > 150 LOC) -> `backend/app/db/repos/worlds/`
- [x] Create 5 single-domain mixins + `__init__.py` under `backend/app/db/repos/worlds/` (every `.py` file `<= 800 LOC`, every function `<= 150 LOC`, `__init__.py <= 60 LOC`, keeping all SQL writes `conn`-scoped inside the outer transaction):
  1. `read.py` (~580 LOC): `_canonical_lore_tuples`, `_world_payload_differs`, `WorldsReadMixin` (decomposing `get_world` to `<= 110 LOC`)
  2. `create.py` (~475 LOC): `WorldsCreateMixin` (decomposing `create_world_from_draft` into connection-scoped container/location/edge/lore helpers, orchestrator `<= 110 LOC`; `acreate_world_from_draft`)
  3. `update_graph.py` (~450 LOC): `WorldsUpdateGraphMixin` holding the 6 bounded `conn`-scoped helpers (each `<= 120 LOC`) extracted from `update_world`: `_prepare_world_update_target_conn`, `_replace_world_containers_and_locations_conn`, `_replace_world_edges_and_repoint_chars_conn`, `_replace_world_level_lore_and_remap_items_conn`, `_replace_location_lore_conn`, `_replace_container_lore_conn`
  4. `update.py` (~460 LOC): `WorldsUpdateMixin` (`_load_existing_world_lore_blobs` helper, `update_world` `<= 120 LOC`, `aupdate_world`, `mark_world_pending_deletion`, `prune_pending_deletion_worlds`)
  5. `media.py` (~605 LOC): `WorldsMediaMixin` (media hydration, ownership/access, CRUD, reorder, usage & delete impact), preserving `self._asset_file_exists` and post-commit `self._unlink_asset_file` cleanup after `_ensure_writable_world_id`
  6. `__init__.py` (`<= 60 LOC`): Re-exports all 5 mixins, `_canonical_lore_tuples`, `_world_payload_differs`, and thin compatibility composite `WorldsMixin`; atomically `git rm` `backend/app/db/repos/worlds.py`
- [x] Verify Stage 4:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_world_media.py tests/test_location_containers.py tests/test_import_export.py tests/test_campaign_import_export.py tests/test_seed_asset_updates.py tests/test_showcase_seeding_and_public_media.py -q`

## Stage 5: Decompose `backend/app/db/repos/turns.py` (`2,374 LOC`, 5 fns > 150 LOC) -> `backend/app/db/repos/turns/`
- [x] Create 5 single-domain mixins + `__init__.py` under `backend/app/db/repos/turns/` (every `.py` file `<= 800 LOC`, every function `<= 150 LOC`, `__init__.py <= 60 LOC`):
  1. `props_and_hydration.py` (~645 LOC): `resolve_effective_location_props`, `_redact_unrevealed_props_from_location`, `_merge_spawned_props`, `TurnsHydrationMixin` (decomposing `_row_to_turn_node` to `<= 100 LOC`)
  2. `save_turn.py` (~480 LOC): `TurnsSaveMixin` (decomposing `save_turn_node` into connection-scoped helpers, orchestrator `<= 120 LOC`)
  3. `post_clerk.py` (~370 LOC): `TurnsPostClerkMixin` (decomposing `update_turn_post_clerk` into connection-scoped helpers, orchestrator `<= 120 LOC`)
  4. `episodes_and_rollback.py` (~520 LOC): `TurnsEpisodesRollbackMixin` (`_DEFAULT_EMBED_TEXT` identity sentinel resolution in priority order `app.db.repos.turns.embed_text` -> `app.db.repository.embed_text` -> `app.db.vector_store.embed_text` in `asave_episodic_chunk`, modular `delete_last_turn` `<= 100 LOC`, branch checkout & canonical state restore)
  5. `bundles.py` (~515 LOC): `TurnsBundlesMixin` (modular `_build_active_branch_state_fields` `<= 100 LOC`, secret prop/movement masking, `get_campaign_state_bundle`, `get_campaign_turn_delta`, deleted media filter)
  6. `__init__.py` (`<= 60 LOC`): Re-exports all 5 mixins, `resolve_effective_location_props`, `_redact_unrevealed_props_from_location`, `_merge_spawned_props`, `embed_text`, and thin compatibility composite `TurnsBranchesMixin`; atomically `git rm` `backend/app/db/repos/turns.py`
- [x] Verify Stage 5:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_engine_and_branches.py tests/test_semantic_retrieval_core.py tests/test_tracked_location_props.py tests/test_offscreen_movement_engine.py tests/test_narrative_routines.py -q`

## Stage 6: Decompose `backend/app/db/repos/campaign_spatial.py` (`2,201 LOC`, 5 fns > 150 LOC) -> `backend/app/db/repos/campaign_spatial/`
- [x] Create 4 single-domain mixins + `__init__.py` under `backend/app/db/repos/campaign_spatial/` (every `.py` file `<= 800 LOC`, every function `<= 150 LOC`, `__init__.py <= 60 LOC`):
  1. `overrides.py` (~630 LOC): `CampaignOverridesMixin` (decomposing `override_campaign_location` `<= 120 LOC` and `override_character_location` `<= 110 LOC`, plus physical/objective overrides)
  2. `parties_and_plans.py` (~530 LOC): `CampaignPartiesMixin` (decomposing `create_npc_party` `<= 105 LOC`, movement plan validation/updates, `disband_party`)
  3. `edges.py` (~625 LOC): `CampaignEdgesMixin` (`create_linked_location`, decomposing `connect_campaign_locations` `<= 105 LOC` and `update_campaign_edge` `<= 105 LOC`, distance/reveal/remove)
  4. `hydration.py` (~475 LOC): `CampaignSpatialHydrationMixin` (revealed-edge state & remapping, `_apply_campaign_spatial_overrides`, `apply_clerk_location_mutation`, `_row_to_{lore_node,container,location,edge}`)
  5. `__init__.py` (`<= 60 LOC`): Re-exports all 4 mixins + `CampaignMapUpdateMixin` + `CampaignLoreItemsMixin`, and thin compatibility composite `CampaignMapOpsMixin`; atomically `git rm` `backend/app/db/repos/campaign_spatial.py`
- [x] Verify Stage 6:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_parties.py tests/test_first_class_map_links.py tests/test_spatial_consistency_persistence.py tests/test_runtime_spatial_improvisation.py tests/test_physical_stance.py -q`

## Stage 7: Decompose `backend/app/db/repos/campaign_lore_items.py` (`1,881 LOC`, 3 fns > 150 LOC) -> `backend/app/db/repos/campaign_lore_items/` & Wire `CantinaRepository`
- [x] Create 4 single-domain mixins + `__init__.py` under `backend/app/db/repos/campaign_lore_items/` (every `.py` file `<= 800 LOC`, every function `<= 150 LOC`, `__init__.py <= 50 LOC`):
  1. `items.py` (~420 LOC): `CampaignItemsMixin` (decomposing `toggle_campaign_item_equip` `<= 110 LOC` while preserving immediate-parent blank-metadata backfill)
  2. `lore.py` (~570 LOC): `CampaignLoreMixin` (decomposing `_update_campaign_scoped_lore` `<= 115 LOC` + world/location/container sync/async helpers)
  3. `lore_entries.py` (~580 LOC): `CampaignLoreEntriesMixin` (`get_base_world_lore_ids`, `aupsert_campaign_world_lore_entry`, `toggle_campaign_lore_reveal`, `aadd_clerk_world_major_event_lore`, modular `aupdate_campaign_major_event` `<= 105 LOC`, `delete_campaign_major_event`)
  4. `props.py` (~410 LOC): `CampaignPropsMixin` (`_apply_location_props_diff_to_snapshot_conn`, `update_campaign_location_props`, `toggle_campaign_prop_reveal`, `transfer_campaign_prop`)
  5. `__init__.py` (`<= 50 LOC`): Re-exports all 4 mixins and thin compatibility composite `CampaignLoreItemsMixin`; atomically `git rm` `backend/app/db/repos/campaign_lore_items.py`
- [x] Update `backend/app/db/repos/__init__.py` (`<= 110 LOC`) and `backend/app/db/repository.py` (`<= 150 LOC`) to explicitly export `CampaignMapUpdateMixin` + all 18 focused mixins + 4 legacy composites in `repos/__init__.py`, and replace `WorldsMixin`, `TurnsBranchesMixin`, and `CampaignMapOpsMixin` in `CantinaRepository` with the 18 focused single-domain mixins + `CampaignMapUpdateMixin` (once, zero duplicate MRO bases).
- [x] Verify Stage 7:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `cd backend && .venv/bin/pytest tests/test_layered_lore.py tests/test_item_inventory_system.py tests/test_tracked_location_props.py tests/test_campaign_lore_gm_and_major_events.py tests/test_turn_bookmarks.py tests/test_semantic_retrieval_core.py -q`

## Stage 8: Decomposition Tests, Baseline Ratchet, Architecture Docs & Full Verification
- [x] Add `backend/tests/test_repo_mixins_and_schemas_decomposition.py`:
  - Assert facade re-export parity across all 7 subpackages (including the 4 transitive re-exports on `app.schemas.turn` plus importing `app.schemas.mechanics`, `resolve_effective_location_props` + `embed_text` on `app.db.repos.turns`, and `CampaignMapUpdateMixin` + all 4 legacy composite mixins on `app.db.repos`)
  - Verify `CantinaRepository` MRO uniqueness, zero duplicate method names across `app/db/repos/`, and independent `embed_text` monkeypatch seams on `app.db.repository.embed_text`, `app.db.vector_store.embed_text`, and `app.db.repos.turns.embed_text` during `asave_episodic_chunk` and async world/lore upserts
  - Verify Pydantic v2 validation / JSON schema generation / `to_draft()` / `WorldWizardCommitPayload` / `TurnSubmitRequest` parity with zero unresolved forward references
  - Verify strict acyclic intra-package import graphs for all 7 new subpackages
- [x] Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify all **7** files and **16** Python functions are completely removed from `scripts/code_budget_baseline.json`
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run full verification suite inside `.worktrees/repo-mixins-and-schemas-packaging`:
  - `cd backend && .venv/bin/ruff check app tests ../scripts && .venv/bin/tach check && .venv/bin/pytest tests -q`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`

## Planned Wiki Updates (`../cybercantina-wiki`)
- **None required:** Pure internal backend modularization with zero user-facing UI, command, mechanic, or workflow changes.
