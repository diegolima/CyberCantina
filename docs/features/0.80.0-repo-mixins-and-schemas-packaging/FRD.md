---
feature: repo-mixins-and-schemas-packaging
epic: codebase-modularization-and-budgets
github_issue: 11
target_version: 0.80.0
document_type: frd
status: completed
last_updated: 2026-12-04
---

# Feature Requirements Document (FRD)
## Repository Mixins & Pydantic Schema Packaging

**Status:** Completed (`v0.80.0`)  
**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#11](https://github.com/diegolima/CyberCantina/issues/11)  
**Depends On:** Feature #1 ([`0.74.0-code-budgets-and-sqlite-migrations`](../0.74.0-code-budgets-and-sqlite-migrations/FRD.md))

---

## 1. Problem Statement

Seven core persistence and contract modules across `backend/app/db/repos/` and `backend/app/schemas/` exceed both the `<= 800 LOC` file budget and/or the `<= 150 LOC` Python function budget (`14,344` combined LOC, **16** oversized Python functions tracked in `scripts/code_budget_baseline.json`):

1. **`backend/app/db/repos/worlds.py` (`2,482 LOC`; 3 functions > 150 LOC):**
   - Combines world diffing & read hydration (`get_world` [`184 LOC`], `list_worlds`, lore/prop resolvers), full world creation (`create_world_from_draft` [`375 LOC`], `acreate_world_from_draft`), Copy-on-Write / in-place world updating (`update_world` [`693 LOC`], `aupdate_world`), pending-deletion lifecycle (`mark_world_pending_deletion`, `prune_pending_deletion_worlds`), and world media management (`add_world_media`, `delete_world_media`, usage/impact summaries).
2. **`backend/app/db/repos/turns.py` (`2,374 LOC`; 5 functions > 150 LOC):**
   - Combines location-prop resolution (`resolve_effective_location_props`), turn row hydration (`_row_to_turn_node` [`209 LOC`], `get_turn_node`, `get_branch_turn_chain`), monolithic turn persistence (`save_turn_node` [`423 LOC`], `update_turn_post_clerk` [`309 LOC`]), episodic chunk vectors & branch rollback (`asave_episodic_chunk`, `delete_last_turn` [`194 LOC`], `restore_turn_canonical_states`), and active-branch state bundle assembly/secret masking (`_build_active_branch_state_fields` [`184 LOC`], `get_campaign_state_bundle`, `get_campaign_turn_delta`).
3. **`backend/app/db/repos/campaign_spatial.py` (`2,201 LOC`; 5 functions > 150 LOC):**
   - Mixes location/character overrides (`override_campaign_location` [`240 LOC`], `override_character_location` [`189 LOC`], physical state/objective overrides), party & movement-plan ops (`create_npc_party` [`160 LOC`], `update_party_movement_plan`, `disband_party`), edge CRUD (`connect_campaign_locations` [`157 LOC`], `update_campaign_edge` [`179 LOC`], reveal/distance/remove), and spatial row hydration + clerk mutations (`_apply_campaign_spatial_overrides`, `apply_clerk_location_mutation`), while inheriting `(CampaignMapUpdateMixin, CampaignLoreItemsMixin)`.
4. **`backend/app/db/repos/campaign_lore_items.py` (`1,881 LOC`; 3 functions > 150 LOC):**
   - Combines character/persona inventory equip toggling (`toggle_campaign_item_equip` [`366 LOC`]), campaign-scoped lore updates (`_update_campaign_scoped_lore` [`269 LOC`], `_aupdate_campaign_scoped_lore`), major-event & individual lore upserts (`aupdate_campaign_major_event` [`207 LOC`], `delete_campaign_major_event`, `aupsert_campaign_world_lore_entry`), and location-prop diffing/transfers (`update_campaign_location_props`, `toggle_campaign_prop_reveal`, `transfer_campaign_prop`).
5. **`backend/app/schemas/character.py` (`1,663 LOC`; 62 top-level definitions):**
   - Combines item normalization & `ItemInstance`, character markup sanitization & mood presets, wizard pass/LLM output DTOs, canonical unsupported-field handling, `_CharacterFieldsBase` / `CharacterRecord` / `CharacterUpdatePayload`, and runtime `CognitionBlock` / `CharacterStateSnapshot`.
6. **`backend/app/schemas/world.py` (`2,002 LOC`; 99 top-level definitions):**
   - Combines edge distance/speed/compass normalizers & travel formatters, lore category/tag normalizers, `GhostCoord` & world entity models (`LocationContainer`, `LocationProp`, `LocationNode`, `LocationEdge`), wizard draft schemas, container/reachability/unsupported-field validators, and world/campaign update payloads.
7. **`backend/app/schemas/turn.py` (`1,741 LOC`; 67 top-level definitions + 4 transitive re-exports):**
   - Combines whispers, dice/choice specs & `PreTurnAnalysis`, post-turn improvised location/link/major-event deltas, `CharacterAgentDelta` / arbitration / `PostTurnStateDelta`, Phase 3/4/5 progress & episodic chunk records, and `TurnNodeRecord` / `CampaignStateBundle` / `TurnSubmitRequest`.

---

## 2. Goals & Non-Goals

### Goals
1. **Decompose `backend/app/db/repos/worlds.py` into `backend/app/db/repos/worlds/`** (`__init__.py <= 60 LOC`, every module `<= 800 LOC`, every Python function `<= 150 LOC`).
2. **Decompose `backend/app/db/repos/turns.py` into `backend/app/db/repos/turns/`** (`__init__.py <= 60 LOC`, every module `<= 800 LOC`, every Python function `<= 150 LOC`).
3. **Decompose `backend/app/db/repos/campaign_spatial.py` into `backend/app/db/repos/campaign_spatial/`** (`__init__.py <= 60 LOC`, every module `<= 800 LOC`, every Python function `<= 150 LOC`).
4. **Decompose `backend/app/db/repos/campaign_lore_items.py` into `backend/app/db/repos/campaign_lore_items/`** (`__init__.py <= 50 LOC`, every module `<= 800 LOC`, every Python function `<= 150 LOC`).
5. **Compose focused single-domain mixins cleanly in `CantinaRepository`** (`backend/app/db/repository.py <= 150 LOC`) and export all focused + composite mixins (including `CampaignMapUpdateMixin`) in `backend/app/db/repos/__init__.py` (`<= 110 LOC`).
6. **Convert `backend/app/schemas/{character.py,world.py,turn.py}` into strictly acyclic leaf subpackages** (`schemas/character/`, `schemas/world/`, `schemas/turn/`) with thin re-exporting `__init__.py` facades (`<= 180 LOC`, `<= 260 LOC`, and `<= 200 LOC` respectively to accommodate `ruff F401` + vertical `__all__`) and every file `<= 800 LOC`.
7. **Baseline Removal, Verification & Architecture Sync:** Remove all **7** file entries and **16** Python function entries from `scripts/code_budget_baseline.json` via `--ratchet`, add decomposition parity & `monkeypatch` tests in `backend/tests/test_repo_mixins_and_schemas_decomposition.py`, regenerate `docs/architecture/`, and pass all backend and frontend checks.

### Non-Goals
- Changing any SQLite SQL logic, CoW versioning semantics, transaction boundaries, media path validation, Pydantic model fields/validators/JSON schemas, or REST/SSE contracts.
- Rewriting caller imports across routers, engine modules, services, wizards, or existing tests.
- Modifying unrelated grandfathered files (`backend/app/db/repos/campaign_map_update.py`, `auth_users.py`, `campaigns.py`, `character_versions.py`, `media_assets.py`, `personas.py`, `world_locations.py`, `vector_store.py`, or frontend files) or loosening `backend/tach.toml`.
- Editing `docs/epics/codebase-modularization-and-budgets.md` inside the feature branch before merge time, or editing `../cybercantina-wiki` (pure internal backend refactoring).

---

## 3. Functional Requirements

### FR-1: Pillar 1 — `backend/app/db/repos/worlds.py` -> `backend/app/db/repos/worlds/`
Every `.py` file `<= 800 LOC` (targeting `<= 650 LOC`) and every function/method `<= 150 LOC`:
1. `backend/app/db/repos/worlds/read.py` (~580 LOC): `_canonical_lore_tuples`, `_world_payload_differs`, and `WorldsReadMixin` (`_load_tombstoned_lore_ids`, `_resolve_world_lore_list`, `_resolve_scoped_lore_map`, `_resolve_location_lore_map`, `_resolve_container_lore_map`, `_row_to_location_prop`, `_resolve_location_props_map`, `list_worlds`, and modular `get_world` `<= 110 LOC`).
2. `backend/app/db/repos/worlds/create.py` (~475 LOC): `WorldsCreateMixin` with connection-scoped helpers (containers, locations + props, edges, world/location/container lore & vector upserts) composing `create_world_from_draft` (`<= 110 LOC`) and `acreate_world_from_draft`.
3. `backend/app/db/repos/worlds/update_graph.py` (~450 LOC): `WorldsUpdateGraphMixin` holding the 6 bounded `conn`-scoped helpers extracted from `update_world` (each `<= 120 LOC`): `_prepare_world_update_target_conn` (in-place vs silent CoW fork + `pending_deletion` freeze), `_replace_world_containers_and_locations_conn` (containers, locations, props), `_replace_world_edges_and_repoint_chars_conn` (edges + active template character repointing), `_replace_world_level_lore_and_remap_items_conn` (world lore + `ItemInstance.lore_id` remapping), `_replace_location_lore_conn` (location lore + non-secret `location_lore` vectors), and `_replace_container_lore_conn` (L1 container lore + non-secret `container_lore` vectors).
4. `backend/app/db/repos/worlds/update.py` (~460 LOC): `WorldsUpdateMixin` (`_load_existing_world_lore_blobs` helper, `update_world` `<= 120 LOC`, `aupdate_world`, `mark_world_pending_deletion`, `prune_pending_deletion_worlds`).
5. `backend/app/db/repos/worlds/media.py` (~605 LOC): `WorldsMediaMixin` (`_resolve_world_media_items`, `_hydrate_entities_media`, `_ensure_writable_world_id`, `list_user_world_media_files`, `list_active_world_media_filenames`, `user_can_access_world_media`, `add_world_media`, `link_existing_world_media_asset`, `update_world_media_label`, `reorder_world_media`, `get_world_media_usage_summary`, `get_world_delete_impact`, `delete_world_media`), preserving `self._asset_file_exists` / `self._unlink_asset_file` post-commit cleanup.
6. `backend/app/db/repos/worlds/__init__.py` (`<= 60 LOC`): Re-exports all 5 focused mixins (`WorldsReadMixin`, `WorldsCreateMixin`, `WorldsUpdateGraphMixin`, `WorldsUpdateMixin`, `WorldsMediaMixin`), `_canonical_lore_tuples`, `_world_payload_differs`, and thin compatibility composite `WorldsMixin(WorldsMediaMixin, WorldsUpdateMixin, WorldsUpdateGraphMixin, WorldsCreateMixin, WorldsReadMixin)`.

### FR-2: Pillar 2 — `backend/app/db/repos/turns.py` -> `backend/app/db/repos/turns/`
Every `.py` file `<= 800 LOC` (targeting `<= 650 LOC`) and every function/method `<= 150 LOC`:
1. `backend/app/db/repos/turns/props_and_hydration.py` (~645 LOC): `resolve_effective_location_props`, `_redact_unrevealed_props_from_location`, `_merge_spawned_props`, `TurnsHydrationMixin` (`_populate_turn_character_states`, modular `_row_to_turn_node` `<= 100 LOC` with focused JSON field parsers, `get_turn_node`, `get_branch_turn_chain`, `list_campaign_turn_nodes`, `update_turn_telemetry`, `update_turn_bookmark`).
2. `backend/app/db/repos/turns/save_turn.py` (~480 LOC): `TurnsSaveMixin` with connection-scoped helpers (turn + snapshot persistence, character-state insertion, post-clerk campaign-character/location updates) composing `save_turn_node` (`<= 120 LOC`).
3. `backend/app/db/repos/turns/post_clerk.py` (~370 LOC): `TurnsPostClerkMixin` with connection-scoped helpers (validation/load, snapshot + character-state updates, lore/memory persistence) composing `update_turn_post_clerk` (`<= 120 LOC`).
4. `backend/app/db/repos/turns/episodes_and_rollback.py` (~520 LOC): `TurnsEpisodesRollbackMixin` (`save_episodic_chunk`, `asave_episodic_chunk` resolving `embed_text` via a module-level `_DEFAULT_EMBED_TEXT` identity sentinel in priority order `app.db.repos.turns.embed_text` -> `app.db.repository.embed_text` -> `app.db.vector_store.embed_text` so patching any facade works independently, `_hydrate_episodic_chunk_row`, `list_campaign_episodic_chunks`, `get_branch_episodic_chunks`, modular `delete_last_turn` `<= 100 LOC` with vector/lore and spatial/character cleanup helpers, `checkout_turn_branch`, `restore_turn_canonical_states`).
5. `backend/app/db/repos/turns/bundles.py` (~515 LOC): `TurnsBundlesMixin` (modular `_build_active_branch_state_fields` `<= 100 LOC`, `_filter_turns_hidden_spawned_props`, `_filter_turns_secret_movement_state`, `_mask_secret_movement_for_branch`, `mask_turn_node_for_player`, `get_campaign_state_bundle`, `get_campaign_turn_delta`, `_filter_deleted_turn_media`).
6. `backend/app/db/repos/turns/__init__.py` (`<= 60 LOC`): Re-exports all 5 focused mixins, `resolve_effective_location_props` (imported by 6 external modules), `_redact_unrevealed_props_from_location`, `_merge_spawned_props`, `embed_text`, and thin compatibility composite `TurnsBranchesMixin`.

### FR-3: Pillar 3 — `backend/app/db/repos/campaign_spatial.py` -> `backend/app/db/repos/campaign_spatial/`
Every `.py` file `<= 800 LOC` (targeting `<= 650 LOC`) and every function/method `<= 150 LOC`:
1. `backend/app/db/repos/campaign_spatial/overrides.py` (~630 LOC): `CampaignOverridesMixin` (`_load_character_names`, modular `override_campaign_location` `<= 120 LOC`, modular `override_character_location` `<= 110 LOC`, `override_character_physical_state`, `override_character_objective`, `override_player_physical_state`).
2. `backend/app/db/repos/campaign_spatial/parties_and_plans.py` (~530 LOC): `CampaignPartiesMixin` (`_resolve_player_reachable_ids`, `_validate_and_build_movement_plan`, modular `create_npc_party` `<= 105 LOC`, `update_party_movement_plan`, `update_character_movement_plan`, `disband_party`).
3. `backend/app/db/repos/campaign_spatial/edges.py` (~625 LOC): `CampaignEdgesMixin` (`create_linked_location`, modular `connect_campaign_locations` `<= 105 LOC`, modular `update_campaign_edge` `<= 105 LOC`, `update_campaign_edge_distance`, `toggle_campaign_edge_reveal`, `remove_campaign_edge`).
4. `backend/app/db/repos/campaign_spatial/hydration.py` (~475 LOC): `CampaignSpatialHydrationMixin` (`_resolve_revealed_edge_state`, `_remap_revealed_edge_ids_in_snapshot`, `_apply_campaign_spatial_overrides`, `apply_clerk_location_mutation`, `_row_to_lore_node`, `_row_to_container`, `_row_to_location`, `_row_to_edge`).
5. `backend/app/db/repos/campaign_spatial/__init__.py` (`<= 60 LOC`): Re-exports all 4 focused mixins + `CampaignMapUpdateMixin` + `CampaignLoreItemsMixin`, and thin compatibility composite `CampaignMapOpsMixin`.

### FR-4: Pillar 4 — `backend/app/db/repos/campaign_lore_items.py` -> `backend/app/db/repos/campaign_lore_items/`
Every `.py` file `<= 800 LOC` (targeting `<= 650 LOC`) and every function/method `<= 150 LOC`:
1. `backend/app/db/repos/campaign_lore_items/items.py` (~420 LOC): `CampaignItemsMixin` with focused helpers (item index lookup, metadata resolution, persona/character equip update, immediate-parent blank-metadata backfill) composing `toggle_campaign_item_equip` (`<= 110 LOC`).
2. `backend/app/db/repos/campaign_lore_items/lore.py` (~570 LOC): `CampaignLoreMixin` (`_require_gm_lore_unlocked`, `_resolve_campaign_lore_target`, `_lore_vector_fields_for_scope`, modular `_update_campaign_scoped_lore` `<= 115 LOC` with vector-upsert & row-reconciliation helpers, `_aupdate_campaign_scoped_lore`, `update_campaign_world_lore`, `aupdate_campaign_world_lore`, `update_campaign_location_lore`, `aupdate_campaign_location_lore`, `update_campaign_container_lore`, `aupdate_campaign_container_lore`).
3. `backend/app/db/repos/campaign_lore_items/lore_entries.py` (~580 LOC): `CampaignLoreEntriesMixin` (`get_base_world_lore_ids`, `aupsert_campaign_world_lore_entry`, `toggle_campaign_lore_reveal`, `aadd_clerk_world_major_event_lore`, modular `aupdate_campaign_major_event` `<= 105 LOC`, `delete_campaign_major_event`).
4. `backend/app/db/repos/campaign_lore_items/props.py` (~410 LOC): `CampaignPropsMixin` (`_apply_location_props_diff_to_snapshot_conn`, `update_campaign_location_props`, `toggle_campaign_prop_reveal`, `transfer_campaign_prop`).
5. `backend/app/db/repos/campaign_lore_items/__init__.py` (`<= 50 LOC`): Re-exports all 4 focused mixins and thin compatibility composite `CampaignLoreItemsMixin`.

### FR-5: Repository Composition (`backend/app/db/repos/__init__.py` & `backend/app/db/repository.py`)
1. Export `CampaignMapUpdateMixin` (not previously exported in `repos/__init__.py`) alongside all **18** focused single-domain mixins created in FR-1..FR-4 PLUS preserve the **4** legacy composite mixins (`WorldsMixin`, `TurnsBranchesMixin`, `CampaignMapOpsMixin`, `CampaignLoreItemsMixin`) in `backend/app/db/repos/__init__.py` (`<= 110 LOC`).
2. Replace `WorldsMixin`, `TurnsBranchesMixin`, and `CampaignMapOpsMixin` in `CantinaRepository` (`backend/app/db/repository.py <= 150 LOC`) directly with the **18** focused single-domain mixins + `CampaignMapUpdateMixin` (included once, keeping zero duplicate bases in `CantinaRepository.__mro__`) and preserve all existing `__all__` exports (`embed_text`, `embed_texts`, exceptions, constants, and helper functions).

### FR-6: Pillar 5 — `backend/app/schemas/character.py` -> `backend/app/schemas/character/`
Strict acyclic 4-module bottom-up DAG + thin `__init__.py` (`<= 180 LOC`, every `.py` file `<= 800 LOC`):
1. `items_and_markup.py` (~450 LOC; leaf within `character/`): `MemoryOrigin`, `MemorySignificance`, `ItemFlag`, `VALID_ITEM_FLAGS`, `CanonicalOutcomeTier`, `_ITEM_PREFIX_RE`, `_ITEM_SUFFIX_RE`, `strip_item_location_affixes`, `normalize_item_key`, `deterministic_item_id`, `ItemInstance`, `coerce_item_list`, `format_item_names`, `dump_items_json`, `VALID_EMOTIONS`, `BASELINE_MOOD_PRESETS`, `normalize_starting_mood`, `_split_plan_steps`, `normalize_bullet_plan`, `_strip_html_comments`, markup regex constants, `_italic_match_to_markdown`, `sanitize_character_markup`.
2. `records.py` (~560 LOC; imports `items_and_markup`): `VoiceAnchor`, `CharacterObjective`, `CharacterObjectiveOverrideRequest`, `BaselinePsyche`, `MemoryShard`, `merge_superseded_turn_ids`, `GalleryImage`, `LEGACY_DEPRECATED_CHARACTER_KEYS`, `CANONICAL_CHARACTER_RECORD_KEYS`, `sanitize_unsupported_fields`, `canonicalize_legacy_fields_into_unsupported`, `_CharacterFieldsBase`, `CharacterWizardDraft`, `CharacterRecord`, `CharacterSeedUpdateResponse`, `CharacterVersionSummary`, `CharacterUpdatePayload`.
3. `wizard.py` (~350 LOC; imports `items_and_markup`, `records`): `CharacterWizardSeed`, `CharacterWizardPass1LLMOutput`, `CharacterWizardPass2LLMOutput`, `CharacterWizardPass3LLMOutput`, `CharacterWizardLLMOutput`, and the 6 character extraction request/response models (`CharacterFeatureExtraction*`, `CharacterPersonaExtraction*`, `CharacterQuirksExtraction*`).
4. `runtime.py` (~340 LOC; imports `items_and_markup`, `records`): `CognitionBlock`, `CharacterJoinEntryMode`, `CharacterJoinMetadata`, `CharacterStateSnapshot`.
5. `__init__.py` (`<= 180 LOC`): Re-exports all 62 defined symbols from `character.py` identically.

### FR-7: Pillar 6 — `backend/app/schemas/world.py` -> `backend/app/schemas/world/`
Strict acyclic 5-module bottom-up DAG + thin `__init__.py` (`<= 260 LOC`, every `.py` file `<= 800 LOC`):
1. `edges_and_directions.py` (~630 LOC; leaf within `world/`): Distance/speed/obstacle constants & normalizers (`coerce_edge_distance_meters` .. `extract_edge_consistency_fields`), `canonical_edge_pair_key`, `resolve_revealed_edge_pairs` (`LocationEdge` under `TYPE_CHECKING`), `is_edge_revealed`, `derive_travel_minutes` .. `format_exit_travel_phrase`, `CompassDirection`, lore category constants & `normalize_lore_category`/`synthesize_fallback_tags`/`normalize_and_validate_entity_tags`, compass constants & `normalize_compass_direction`/`pick_available_compass_direction`.
2. `entities.py` (~520 LOC; imports `edges_and_directions`): `WorldGlobalRules`, `GhostCoord`, `coerce_ghost_coords_map`, `parse_ghost_coords_json`, `remap_ghost_coords_dict`, `LoreNode`, `WorldMediaItem`, `LocationContainer`, `LocationProp`, `LocationNode`, `LocationEdge`, `NeighborLocationView`.
3. `drafts.py` (~420 LOC; imports `edges_and_directions`, `entities`): `BaseLoreNodeInput`, `WorldLoreNodeDraft`, `LoreNodeDraft`, `LocationLoreNodeDraft`, `WizardLoreNodeLLMOutput`, `WizardLocationNodeLLMOutput`, `LocationNodeDraft`, `LocationEdgeDraft`, `WorldWizardSeed`, `WorldWizardDraft`, `LocationContainerDraft`, `LocationNodeCommitDraft`, `WorldMapReimagineRequest`, `WorldMapDraft`.
4. `validation_and_unsupported.py` (~435 LOC; imports `entities`, `drafts`): `_enforce_world_level_lore_nodes`, `validate_container_hierarchy_integrity`, `sanitize_location_anchors`, `validate_world_reachability`, canonical world/container/location/prop/edge/lore key sets & aliases, `sanitize_world_unsupported_fields`, `extract_world_unsupported_fields`, `find_nested_world_unsupported_keys`.
5. `records.py` (~140 LOC; imports `entities`, `drafts`, `validation_and_unsupported`): `WorldWizardCommitPayload`, `WorldRecord`, `WorldSeedUpdateResponse`, `WorldUpdatePayload`, `CampaignLocationLoreUpdatePayload`, `CampaignContainerLoreUpdatePayload`, `CampaignLocationPropsUpdatePayload`.
6. `__init__.py` (`<= 260 LOC`): Re-exports all 99 defined symbols from `world.py` identically.

### FR-8: Pillar 7 — `backend/app/schemas/turn.py` -> `backend/app/schemas/turn/`
Strict acyclic 5-module bottom-up DAG + thin `__init__.py` (`<= 200 LOC`, every `.py` file `<= 800 LOC`):
1. `pre_turn.py` (~500 LOC; leaf within `turn/`): `MentionTargetScope`, `CharacterWhisper`, `CheckRole`, `DiceMode`, `ChoiceGate`, `ChoiceStatus`, `ChoiceComplianceOutcome`, `DEFAULT_GATE_DC`, `SEARCH_COOLDOWN_TURNS`, `MAX_CHOICE_LABEL_LENGTH`, `PropTier`, `SpawnedLocationProp`, `PropClaim`, `MAX_CHOICE_OPTIONS`, `CharacterChoiceOption`, `CharacterChoiceSet`, `ChoiceResolution`, `MechanicsTrigger`, `CharacterCheckSpec`, `DiceRollResult`, `_PRE_TURN_LLM_REQUIRED_KEYS`, `PreTurnLLMOutput`, `PreTurnWithRoutingLLMOutput`, `PreTurnAnalysis`, `RecallSourceType`, `RecalledMemoryItem`, `WorldStateSnapshot`, `NarrativeVoice`, `CampaignWorldSettings`, `FirstVisitDescriptionCard`, `FirstVisitMediaItem`.
2. `post_turn_world.py` (~425 LOC; imports `pre_turn`): `ImprovisedLocationSpec`, `ImprovisedLinkSpec`, `ExtractedCharacterMemory`, `MajorEventSpec`, `MajorEventRecord`, `WorldPostTurnDelta`.
3. `post_turn_deltas.py` (~480 LOC; imports `pre_turn`, `post_turn_world`): `CharacterLocationTransition`, `ObjectiveAction`, `ObjectiveTransitionRecord`, `CharacterAgentDelta`, `PersonaGossipEvent`, `DisputedItemDecision`, `ArbitrationRulingRecord`, `InventoryArbitrationResult`, `PostTurnStateDelta`.
4. `progress_and_episodes.py` (~165 LOC; imports `pre_turn`, `post_turn_world`, `post_turn_deltas`): `CharacterSpotlightRole`, `Phase3RosterEntry`, `Phase3ProgressEvent`, `Phase3ProgressCallback`, `Phase5AgentKind`, `Phase4AgentKind`, `Phase5RosterEntry`, `Phase4RosterEntry`, `Phase5ProgressEvent`, `Phase4ProgressEvent`, `Phase5ProgressCallback`, `Phase4ProgressCallback`, `EpisodicChunkLLMOutput`, `EpisodicChunkRecord`.
5. `records_and_requests.py` (~290 LOC; imports `pre_turn`, `post_turn_deltas`, `progress_and_episodes`): `TurnNodeRecord`, `CampaignRecord`, `CampaignStateBundle`, `CampaignTurnDelta`, `CampaignMapUpdatePayload`, `CampaignCharacterMemoriesUpdateRequest`, `TurnSubmitRequest`.
6. `__init__.py` (`<= 200 LOC`): Re-exports all 67 defined symbols PLUS the 4 transitive foreign re-exports imported by callers (`CanonicalOutcomeTier`, `CharacterStateSnapshot`, `RelationalEventSpec`, `TurnTelemetry`).

### FR-9: Decomposition Tests, Baseline Ratchet & Architecture Docs
1. Add `backend/tests/test_repo_mixins_and_schemas_decomposition.py` verifying:
   - Export parity across all 7 subpackage `__init__.py` facades (including the 4 transitive foreign re-exports on `app.schemas.turn`, importing `app.schemas.mechanics` to verify transitive `CanonicalOutcomeTier` resolution, `resolve_effective_location_props` + `embed_text` on `app.db.repos.turns`, and `CampaignMapUpdateMixin` + all 4 legacy composite mixins on `app.db.repos`).
   - `CantinaRepository` MRO linearity (no duplicate classes in `__mro__`, zero method shadowing/collisions, every expected repository method bound).
   - Independent `embed_text` monkeypatch seams (`app.db.repository.embed_text`, `app.db.vector_store.embed_text`, and `app.db.repos.turns.embed_text`) during `asave_episodic_chunk`, plus async world/lore embedding operations.
   - Pydantic v2 validation, JSON schema generation, `CharacterWizardLLMOutput.to_draft()`, `WorldWizardCommitPayload` hierarchy checks, and `TurnSubmitRequest` validation with zero unresolved forward references.
   - Strict acyclic intra-package import graph across all 7 subpackages.
2. Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify all **7** files and **16** Python functions drop out of `scripts/code_budget_baseline.json`.
3. Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`) and pass all backend and frontend checks.

---

## 4. Acceptance Criteria

1. All 4 repo subpackages (`worlds/`, `turns/`, `campaign_spatial/`, `campaign_lore_items/`), all 3 schema subpackages (`character/`, `world/`, `turn/`), `backend/app/db/repos/__init__.py` (`<= 110 LOC`), and `backend/app/db/repository.py` (`<= 150 LOC`) satisfy: every `.py` file `<= 800 LOC` (targeting `<= 650 LOC` for split submodules), every `__init__.py` within its tight cap (`<= 60 LOC` for repo subpackages; `<= 180` / `<= 260` / `<= 200 LOC` for schema subpackages), and every Python function/method `<= 150 LOC`.
2. `scripts/code_budget_baseline.json` contains zero entries for any of the 7 modules or 16 legacy functions, and `scripts/check_code_budgets.py --strict-ratchet` exits `0`.
3. Every existing import (`app.db.repository.CantinaRepository`, `app.db.repos.*`, `app.db.repos.turns.resolve_effective_location_props`, `app.schemas.{character,world,turn}.*` including transitive re-exports) and every test `monkeypatch` seam resolves identically without rewriting external callers or loosening `backend/tach.toml`.
4. Full verification passes in `.worktrees/repo-mixins-and-schemas-packaging`:
   - `cd backend && .venv/bin/ruff check app tests ../scripts && .venv/bin/tach check && .venv/bin/pytest tests -q`
   - `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
   - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
   - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
