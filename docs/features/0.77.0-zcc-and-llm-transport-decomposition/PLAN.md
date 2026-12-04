---
feature: zcc-and-llm-transport-decomposition
epic: codebase-modularization-and-budgets
github_issue: 8
target_version: 0.77.0
document_type: plan
status: completed
last_updated: 2026-12-04
---

# Implementation Plan — ZCC Import/Export & LLM Transport Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#8](https://github.com/diegolima/CyberCantina/issues/8)

## Stage 0: Feature Package Gate
- [x] Create isolated worktree `.worktrees/zcc-and-llm-transport-decomposition` (`feat/zcc-and-llm-transport-decomposition`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Obtain explicit user approval before editing production code

## Stage 1: Decompose `backend/app/engine/llm_client.py` (`2,029 LOC` -> `<= 250 LOC`)
- [x] Create `backend/app/engine/llm/` package (every file `<= 800 LOC`, every function/method `<= 150 LOC`, zero static imports of `app.engine.llm_client`):
  - `__init__.py`
  - `facade_lookup.py`: `HttpClientProvider(Protocol)` and dynamic `sys.modules.get("app.engine.llm_client")` attribute lookup (`llm_client`, `build_call_target`, `get_openai_compat_provider`, `is_openai_compat_provider`, `local_relay_hub`, `settings`, `persist_settings`, `probe_service`, `openrouter_catalog_service`) so test `monkeypatch` hooks stay active without circular imports
  - `errors_and_tools.py`: `ToolsUnsupportedError`, `ContentFilterBlockedError`, safety predicates, tool-call/message formatters, `_inline_json_schema_defs`, `extract_json_object` (using ReDoS-safe linear `.find()` scans and dropping unused `_UNCLOSED_THINK_RE`), local token estimators
  - `telemetry_and_cache.py`: `extract_cache_token_usage`, `compute_four_zone_cache_breakpoints`, coercion helpers, `_resolve_telemetry_context_ceiling` (via `facade_lookup`), `_record_llm_telemetry`
  - `discovery_and_target.py`: `OllamaModelInfo`, `OllamaStatusResponse`, `CallTarget`, URL/keep-alive/options builders, `build_call_target`, `query_ollama_status` (resolving `llm_client` via `facade_lookup`), `_status_for_profile`, `auto_configure_ollama_models`
  - `transport_relay.py`: browser Ollama / WebGPU local relay handlers (`complete_text`, `complete_with_tools`, `stream_chat`)
  - `transport_ollama.py`: native Ollama `/api/chat` transport handlers split into `<= 120 LOC` request/parse/stream helpers preserving exact fallthrough (`None` return or `entered_http_200` stream flag) vs re-raise (`ContentFilterBlockedError`, `ToolsUnsupportedError`, 404 model-not-found `RuntimeError`)
  - `transport_openai.py`: OpenAI-compatible (`/chat/completions`) transport handlers split into `<= 120 LOC` helpers delegating through `get_openai_compat_provider` / `DEFAULT_OPENAI_COMPAT_PROVIDER` and preserving the `provider_type != "aihorde"` `stream_options` guard, retry loop, fallback handling, and streaming SSE telemetry
- [x] Register `[[modules]] path = "app.engine.llm"` in `backend/tach.toml` with `depends_on = ["app.config", "app.engine.telemetry", "app.providers", "app.schemas", "app.security"]` (**no** `"app.engine.llm_client"`), and add `"app.engine.llm"` to `app.engine.llm_client.depends_on`
- [x] Convert `backend/app/engine/llm_client.py` into a `<= 250 LOC` facade keeping `class LLMClient` (each method `<= 150 LOC`, preserving `("webgpu", "aihorde")` `ToolsUnsupportedError` guard, Ollama -> OpenAI fallthrough dispatch, and `complete_structured` retry), `llm_client = LLMClient()`, and all exported/patched symbols
- [x] Verify Stage 1:
  - `cd backend && .venv/bin/ruff check app/engine/llm app/engine/llm_client.py && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/pytest backend/tests/test_providers_and_byop.py backend/tests/test_openai_compat_provider.py backend/tests/test_aihorde_provider.py backend/tests/test_gm_tools.py backend/tests/test_turn_telemetry.py backend/tests/test_prompt_cache_claude.py backend/tests/test_model_routing.py backend/tests/test_security_alerts_regression.py`

## Stage 2: Decompose `backend/app/services/zcc_campaign_io.py` (`2,225 LOC` -> `<= 120 LOC`)
- [x] Initialize `backend/app/services/zcc/__init__.py` first so `app.services.zcc` is a valid package for Stage 2 checks
- [x] Create campaign I/O submodules in `backend/app/services/zcc/` (every file `<= 800 LOC`, every function `<= 150 LOC`):
  - `campaign_remap_core.py` (~`390 LOC`): `SPECIAL_ACTOR_IDS`, `ExtractedCampaignBundle`, `_compute_active_turn_chain`, `_topological_sort_turns`, `_remap_id`, movement/party/memory/generic list/dict remappers, `_resolve_embedding_blob`
  - `campaign_remap_turns.py` (~`390 LOC`): `_remap_pre_turn_json`, `_remap_character_delta_dict`, `_remap_party_event_delta_dict`, `_remap_post_turn_json`, `_remap_gm_refs_json`, `_remap_gm_proposals_json`, `_remap_gm_movement_proposals_json`, `_remap_affective_state_json`, `_remap_recalled_items_json`, `_remap_cognitions_json`
  - `campaign_export.py` (~`500 LOC`): decompose `extract_campaign_export_bundle` (`454 LOC`) into `<= 120 LOC` extraction helpers preserving `conn = repo._connect()` / `finally: conn.close()`
  - `campaign_ingest_structure.py` (~`550 LOC`): `<= 120 LOC` helpers for per-campaign ID pre-allocation, `campaigns` row + persona snapshot sync, `campaign_characters`, `campaign_character_memories`, `turn_nodes`, **three `<= 110 LOC` spatial helpers** (improvised containers, locations/props, edges & supersedures), and campaign lore/tombstones/legacy overrides
  - `campaign_ingest_state.py` (~`540 LOC`): `<= 120 LOC` helpers for `world_state_snapshots`, `character_states`, `persona_turn_states`, `episodic_chunks`, `vector_entries` (fingerprint reuse/re-embedding), `gm_chat_messages`, rollback pending-deletion cleanup, and the `<= 110 LOC` `ingest_campaigns_atomic` orchestrator preserving `conn = repo._connect()` -> atomic `UPDATE worlds/characters SET pending_deletion = 1` -> `conn.commit()` -> `except: conn.rollback()` + `mark_*_pending_deletion` + `prune_pending_deletion_*` -> `finally: conn.close()`
- [x] Slim `backend/app/services/zcc_campaign_io.py` (`<= 120 LOC`) into a re-export facade preserving every public and `_remap_*` import used across services/tests
- [x] Verify Stage 2:
  - `cd backend && .venv/bin/ruff check app/services/zcc app/services/zcc_campaign_io.py && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/pytest backend/tests/test_campaign_import_export.py backend/tests/test_campaign_chapters.py backend/tests/test_campaign_lore_gm_and_major_events.py backend/tests/test_clock_routines.py backend/tests/test_narrative_routines.py backend/tests/test_mid_campaign_add_character.py backend/tests/test_followup_batchB_atomicity_gossip.py backend/tests/test_semantic_retrieval_core.py backend/tests/test_verbatim_turn_recall_and_ceilings.py backend/tests/test_model_routing.py backend/tests/test_first_class_map_links.py backend/tests/test_location_containers.py backend/tests/test_physical_stance.py backend/tests/test_spatial_consistency_persistence.py backend/tests/test_tracked_location_props.py`

## Stage 3: Decompose `backend/app/services/import_export_service.py` (`3,275 LOC` -> `<= 200 LOC`)
- [x] Complete `backend/app/services/zcc/` service submodules (every file `<= 800 LOC`, every function `<= 150 LOC`):
  - `staging.py`: `StagedImport`, `_staged_imports`, `_staged_imports_lock`, dynamic limit resolver reading `MAX_*` constants from `sys.modules.get("app.services.import_export_service")`, quota/TTL tracking, `clear_staged_imports`, `_open_safe_zip`, `_safe_zip_read`, `_resolve_zip_member`, `_extract_zip_video_to_staging`
  - `media_and_serialization.py`: unsupported-field extractors/warnings, `_resolve_local_media_disk_path` (threading `repo.media_dir`), `_stage_entity_image_and_optional_video`, entity & theme ZCC serializers, `_find_matching_user_theme`, `_count_zcc_media`
  - `exporter.py`: decompose `build_zcc_export_to_file`, `build_campaign_zcc_export_to_file`, and `build_zcc_export` into `<= 120 LOC` helpers calling `extract_campaign_export_bundle` through `app.services.zcc_campaign_io`
  - `inspector.py`: decompose `_inspect_zcc_archive`, `inspect_uploaded_path`, `unlock_staged_import`, and `inspect_uploaded_file` into `<= 120 LOC` helpers reading `MAX_CARD_IMPORT_BYTES` dynamically via `staging.resolve_import_export_limit`
  - `ingest_media_prep.py` (~`240 LOC`): `PreparedImportMedia` dataclass plus `<= 120 LOC` helpers for entity image/video pre-rendering, entity media quota preflight under `get_user_media_lock`, and async `asyncio.to_thread` theme background WebP pre-rendering
  - `ingest_worlds.py` (~`590 LOC`): decompose `# 1. Ingest Worlds` into `<= 120 LOC` helpers for world conflict resolution, world media commits (`repo.media_dir`), locations/edges/containers/props, and lore nodes
  - `ingest_personas_characters.py` (~`460 LOC`): decompose `# 2. Ingest Personas` and `# 3. Ingest Characters` into `<= 120 LOC` helpers (CoW/conflict handling and quota-checked media writes with `repo.media_dir`)
  - `ingest_themes.py` (~`250 LOC`): top-level `ingest_themes_locked` + `<= 110 LOC` helpers for UI theme conflict resolution, quota headroom budgeting (freed overwritten assets), background slot asset dedup/refcounting, and fallback safety inside `get_user_media_lock`
  - `importer.py` (~`180 LOC`): `commit_staged_import` (`<= 110 LOC`) orchestrating validation, `prepare_import_media`, `ingest_worlds`, `ingest_personas`, `ingest_characters`, `zcc_campaign_io.ingest_campaigns_atomic`, `await asyncio.to_thread(ingest_themes_locked, ...)`, staged session removal, and `finally:` cleanup of `temp_staging_files` and `zf.close()`
- [x] Slim `backend/app/services/import_export_service.py` (`<= 200 LOC`) keeping the safety limit constants, re-exporting `_staged_imports`, `_staged_imports_lock`, and all exported/test-imported symbols
- [x] Verify Stage 3:
  - `cd backend && .venv/bin/ruff check app/services/zcc app/services/import_export_service.py && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/pytest backend/tests/test_import_export.py backend/tests/test_sillytavern_import.py backend/tests/test_zcc_crypto.py backend/tests/test_rate_limiting_and_hardening.py backend/tests/test_seed_asset_updates.py backend/tests/test_showcase_e2e.py backend/tests/test_showcase_seeding_and_public_media.py backend/tests/test_starting_locations_and_parties.py backend/tests/test_themes.py backend/tests/test_world_media.py backend/tests/test_interactive_map_editor.py`

## Stage 4: Regression Tests, Budget Ratchet, Architecture Docs & Full Verification
- [x] Add `backend/tests/test_zcc_and_llm_decomposition.py` covering facade re-export parity for all 3 facades, dynamic monkeypatch propagation (`llm_client` methods/globals including `query_ollama_status`, and `import_export_service` constants), Ollama -> OpenAI fallthrough (non-stream & `stream_chat` pre-200 fallthrough vs post-200 no-fallthrough), ReDoS-safe `extract_json_object`, ZCC staging/cleanup bounds, and campaign remap guards
- [x] Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify `llm_client.py`, `zcc_campaign_io.py`, `import_export_service.py`, and all 9 baseline functions are completely removed from `scripts/code_budget_baseline.json`
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run full verification suite inside `.worktrees/zcc-and-llm-transport-decomposition`:
  - `cd backend && .venv/bin/ruff check app tests ../scripts && .venv/bin/tach check && .venv/bin/pytest tests`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`

## Planned Wiki Updates (`../cybercantina-wiki`)
- **None required:** Pure internal backend ZCC service and LLM transport decomposition with zero user-facing API, CLI, UI, or configuration changes.
