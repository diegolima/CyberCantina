---
feature: repo-mixins-and-schemas-packaging
epic: codebase-modularization-and-budgets
github_issue: 11
target_version: 0.80.0
document_type: review
status: completed
last_updated: 2026-12-04
---

# Pre-Implementation Review — Repository Mixins & Pydantic Schema Packaging

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#11](https://github.com/diegolima/CyberCantina/issues/11)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Pydantic v2 `from __future__ import annotations` Forward-Reference Resolution
- **Trap:** Every schema module uses `from __future__ import annotations`, turning field annotations and return types into deferred strings evaluated by Pydantic at class creation time:
  - In `world.py`, `LocationNodeDraft` (`entities`-dependent field `props: list[LocationProp]`) and `LocationNode` both reference `LocationProp`; `WorldWizardCommitPayload` calls `validate_container_hierarchy_integrity`, whose type annotations reference `LocationContainerDraft` and `LocationNodeCommitDraft`; and `resolve_revealed_edge_pairs` references `"LocationEdge"`.
  - In `character.py`, `CharacterWizardLLMOutput.to_draft()` returns `CharacterWizardDraft`.
  Splitting classes into submodules in the wrong dependency order causes `PydanticUndefinedAnnotation` errors during `model_validate()` / `model_json_schema()` or mutual import cycles (`drafts <-> validation`).
- **Mitigation:**
  - Use strictly bottom-up acyclic module ordering inside each schema subpackage:
    - `schemas/character/`: `items_and_markup` -> `records` -> `wizard` & `runtime`.
    - `schemas/world/`: `edges_and_directions` (`LocationEdge` guarded under `TYPE_CHECKING` for `resolve_revealed_edge_pairs`) -> `entities` -> `drafts` -> `validation_and_unsupported` -> `records`.
    - `schemas/turn/`: `pre_turn` -> `post_turn_world` -> `post_turn_deltas` -> `progress_and_episodes` -> `records_and_requests`.
  - Verify full schema instantiation, `model_json_schema()`, `to_draft()`, and `WorldWizardCommitPayload` validation in `test_repo_mixins_and_schemas_decomposition.py`.

### 2. Transitive Foreign Schema Re-Exports in `app.schemas.turn` & Facade Sizing
- **Trap:** AST scan of the repository shows that 4 symbols imported by callers from `app.schemas.turn` are not defined in `turn.py`, but transitively re-exported via top-level imports in `turn.py`: `CanonicalOutcomeTier` (e.g., `backend/app/schemas/mechanics.py` imports `CanonicalOutcomeTier` directly from `app.schemas.turn` at module import time — omitting it causes an immediate crash), `CharacterStateSnapshot` (from `app.schemas.character`), `RelationalEventSpec` (from `app.schemas.affective`), and `TurnTelemetry` (from `app.schemas.telemetry`). Additionally, `ruff` flags unused imports (`F401`) unless listed in `__all__`; listing 62 (`character/`), 99 (`world/`), and 71 (`turn/`) symbols vertically across imports + `__all__` exceeds `120–140 LOC` (`~154`, `~228`, and `~164 LOC` respectively).
- **Mitigation:**
  - Explicitly import and include `CanonicalOutcomeTier`, `CharacterStateSnapshot`, `RelationalEventSpec`, and `TurnTelemetry` in `backend/app/schemas/turn/__init__.py` (and `__all__`).
  - Set realistic `__init__.py` facade caps (`<= 180` for `character/`, `<= 260` for `world/`, `<= 200` for `turn/`) and assert identity of all defined + 4 transitive exports plus `import app.schemas.mechanics` in `test_repo_mixins_and_schemas_decomposition.py`.

### 3. External Direct Imports from `app.db.repos.turns` & `_DEFAULT_EMBED_TEXT` Dual-Facade Sentinel
- **Trap:** Six external modules (`campaign_lore_items`, `clerk/stage0_dispatch.py`, `gm_talk/serialization.py`, `gm_tools/world_and_turns.py`, `turn_exec/context_setup.py`, `turn_exec/phase1_to_3.py`) import `resolve_effective_location_props` directly from `app.db.repos.turns`. Meanwhile, `turns.py::asave_episodic_chunk` currently binds `from app.db.vector_store import combine_entry_text, embed_text`, whereas `_compute_missing_embeddings` in `repos/base.py` resolves `repo_mod.embed_text` dynamically via `app.db.repository`, and test suites (`test_engine_and_branches.py:935-936`, `test_semantic_retrieval_core.py:338-339`, `test_location_containers.py:1368`) monkeypatch `vs_module.embed_text` and/or `"app.db.repository.embed_text"`. Because `app.db.repository` binds `embed_text` from `vector_store` at import time, checking `repo_mod.embed_text` without an unpatched identity sentinel silently bypasses tests that patch ONLY `app.db.vector_store.embed_text`.
- **Mitigation:**
  - Re-export `resolve_effective_location_props`, `_redact_unrevealed_props_from_location`, `_merge_spawned_props`, and `embed_text` in `backend/app/db/repos/turns/__init__.py`.
  - Bind `_DEFAULT_EMBED_TEXT = embed_text` at import time in `turns/episodes_and_rollback.py`, and inside `asave_episodic_chunk` resolve `embed_text` in priority order via identity comparison: if `turns_mod.embed_text is not _DEFAULT_EMBED_TEXT` use `turns_mod.embed_text`; elif `repo_mod.embed_text is not _DEFAULT_EMBED_TEXT` use `repo_mod.embed_text`; else `vs_mod.embed_text`.
  - Add independent monkeypatch tests for `app.db.repository.embed_text`, `app.db.vector_store.embed_text`, and `app.db.repos.turns.embed_text` on `asave_episodic_chunk` in `test_repo_mixins_and_schemas_decomposition.py`.

### 4. `CantinaRepository` MRO & Missing `CampaignMapUpdateMixin` Export
- **Trap:** `CampaignMapOpsMixin` previously inherited `(CampaignMapUpdateMixin, CampaignLoreItemsMixin)`, and `CampaignMapUpdateMixin` is not currently exported in `backend/app/db/repos/__init__.py`. Listing both `CampaignMapOpsMixin` alongside the split `campaign_spatial/` and `campaign_lore_items/` mixins in `CantinaRepository` causes Python `TypeError: Cannot create a consistent method resolution order (MRO)` or duplicate bases, while omitting `CampaignMapUpdateMixin` drops `update_campaign_map`.
- **Mitigation:**
  - Export `CampaignMapUpdateMixin` alongside all **18** focused single-domain mixins and the **4** legacy composite mixins in `backend/app/db/repos/__init__.py` (`<= 110 LOC`).
  - Compose the **18** focused single-domain leaf mixins + `CampaignMapUpdateMixin` (once) directly in `CantinaRepository` (`backend/app/db/repository.py <= 150 LOC`) with zero composite mixins in the base list.
  - Verify `len(CantinaRepository.__mro__) == len(set(CantinaRepository.__mro__))` and zero duplicate method names across `backend/app/db/repos/` in `test_repo_mixins_and_schemas_decomposition.py`.

### 5. SQLite Transaction Atomicity, Hidden `update_world` Sub-Blocks & Media Security Boundaries
- **Trap:** Decomposing 16 large transactional repository methods (`update_world` [693 LOC], `save_turn_node` [423 LOC], `create_world_from_draft` [375 LOC], `toggle_campaign_item_equip` [366 LOC], `update_turn_post_clerk` [309 LOC], `_update_campaign_scoped_lore` [269 LOC], `override_campaign_location` [240 LOC], `aupdate_campaign_major_event` [207 LOC], `_row_to_turn_node` [209 LOC], `delete_last_turn` [194 LOC], `override_character_location` [189 LOC], `get_world` [184 LOC], `_build_active_branch_state_fields` [184 LOC], `update_campaign_edge` [179 LOC], `create_npc_party` [160 LOC], `connect_campaign_locations` [157 LOC]) risks splitting one `conn = self._connect()` transaction into multiple commits, breaking `try/finally: conn.close()`, altering CoW `pending_deletion` or `ItemInstance.lore_id` remapping order, breaking `toggle_campaign_item_equip`'s immediate-parent blank-metadata backfill, or bypassing `app.security.media_path` / `sanitize_log_value` guards. Inside `update_world`, the spatial fork block (`L1178–1443`, `265 LOC`) and the lore+vector rewrite block (`L1457–1749`, `292 LOC`) both exceed `150 LOC` if extracted as single helpers.
- **Mitigation:**
  - Keep `conn = self._connect(); try: ... conn.commit() finally: conn.close()` exclusively in the public mixin method; make every extracted helper strictly `conn`-scoped (`*_conn`) performing zero independent commits or closes.
  - Split `update_world` into 6 bounded `conn`-scoped helpers (`<= 120 LOC` each) in `worlds/update_graph.py`: `_prepare_world_update_target_conn`, `_replace_world_containers_and_locations_conn`, `_replace_world_edges_and_repoint_chars_conn`, `_replace_world_level_lore_and_remap_items_conn`, `_replace_location_lore_conn`, and `_replace_container_lore_conn`.
  - Keep all `media_dir` filesystem operations routed through `RepositoryBase` security helpers (`self._asset_file_exists`, `self._unlink_asset_file`, backed by `app.security.media_path`), preserve `delete_world_media`'s post-commit `_unlink_asset_file` order after `_ensure_writable_world_id`, and preserve `sanitize_log_value` around dynamic logs.

### 6. Over-800 LOC Submodule Trap & Atomic `.py` -> Package Replacement
- **Trap:** Naive grouping produces files exceeding `800 LOC`: putting `create_world_from_draft` + `update_world` together exceeds `1,000 LOC`, putting `update_world` + CoW spatial/lore rewrite + `pending_deletion` in one file reaches `~890 LOC`, putting `save_turn_node` + `update_turn_post_clerk` in one `turns/write.py` reaches `~812 LOC` after docstrings/imports, and putting all post-turn schemas in one `schemas/turn/post_turn.py` reaches `~850 LOC`. Leaving an old `.py` file next to a new package directory also shadows `__init__.py`.
- **Mitigation:**
  - Use the pre-sized splits in FR-1..FR-8 (`update_graph.py` + `update.py`, `save_turn.py` + `post_clerk.py`, `post_turn_world.py` + `post_turn_deltas.py`) targeting `<= 650 LOC` per module (`props_and_hydration.py` ~645 LOC max).
  - Run `git rm` atomically for each `.py` monolith in the same stage as creating its package directory, and run `scripts/check_code_budgets.py --check` at the end of every stage (Stages 1–8).

### 7. Strict Leaf Layering (`app.schemas`) & `tach` / `generate_arch_docs.py` Compatibility
- **Trap:** Introducing any upward import (`app.db`, `app.engine`, `app.routers`, `app.services`, `app.wizards`, or `app.config` when not needed) into `backend/app/schemas/` violates `backend/tach.toml`, and forgetting `generate_arch_docs.py` leaves stale module inventories (`CROSS_LAYER_MAP.md`).
- **Mitigation:**
  - Keep `backend/app/schemas/{character,world,turn}/` strictly importing stdlib, `pydantic`, and lower-layer `app.schemas` modules (none of `character.py`, `world.py`, or `turn.py` import `app.config` or upward packages).
  - Run `tach check` at every stage and regenerate `docs/architecture/` (`generate_arch_docs.py` + `--check`) in Stage 8 (`generate_arch_docs.py` buckets `app/db/repos/*` into `app.db.repos` and `app/schemas/*` into `app.schemas` automatically).
