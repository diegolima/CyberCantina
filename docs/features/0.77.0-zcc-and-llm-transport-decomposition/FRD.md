---
feature: zcc-and-llm-transport-decomposition
epic: codebase-modularization-and-budgets
github_issue: 8
target_version: 0.77.0
document_type: frd
status: completed
last_updated: 2026-12-04
---

# Feature Requirements Document (FRD)
## ZCC Import/Export & LLM Transport Decomposition

**Status:** Completed (`0.77.0`)  
**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#8](https://github.com/diegolima/CyberCantina/issues/8)  
**Depends On:** Feature #1 ([`0.74.0-code-budgets-and-sqlite-migrations`](../0.74.0-code-budgets-and-sqlite-migrations/FRD.md))

---

## 1. Problem Statement

Three high-churn backend monoliths remain tracked in `scripts/code_budget_baseline.json` at both file and function ceilings:

1. **`backend/app/engine/llm_client.py` (`2,029 LOC`; 41 `app` dependents, 51 `tests` files, 120+ direct `monkeypatch`/patch hooks):**
   - Concentrates three oversized `LLMClient` methods exceeding the `150 LOC` Python function budget (`LLMClient.complete_text` [`332 LOC`], `LLMClient.complete_with_tools` [`283 LOC`], `LLMClient.stream_chat` [`438 LOC`]) alongside provider URL helpers, JSON schema/extraction utilities, Ollama discovery/auto-config, 4-zone prompt-cache breakpoint & telemetry computation, and transport branches (`browser_ollama`/`webgpu` relay, native Ollama `/api/chat`, and OpenAI-compatible `/chat/completions`).
2. **`backend/app/services/zcc_campaign_io.py` (`2,225 LOC`; 8 `tests` files):**
   - Concentrates two oversized functions (`extract_campaign_export_bundle` [`454 LOC`] and `ingest_campaigns_atomic` [`963 LOC`]) mixing active-timeline/turn-tree topological sorting, 22 JSON ID-remapping helpers, campaign bundle extraction, and 12-table atomic SQLite campaign ingestion with fingerprint-based vector embedding reuse.
3. **`backend/app/services/import_export_service.py` (`3,275 LOC`; 9 `tests` files):**
   - Concentrates four oversized functions (`build_zcc_export_to_file` [`227 LOC`], `_inspect_zcc_archive` [`393 LOC`], `commit_staged_import` [`1,502 LOC`], and `commit_staged_import.<locals>._ingest_themes_locked` [`207 LOC`]) mixing ZIP bomb guards, staging TTL/quota tracking, SillyTavern card checks, portrait/gallery/video staging, entity/theme serialization, archive inspection/unlocking, and multi-entity/theme ingestion.

Every change in these modules forces multi-chunk reads and risks breaking shared `llm_client` monkeypatches, ZIP security limits, or atomic SQLite/media invariants.

---

## 2. Goals & Non-Goals

### Goals
1. **Decompose `backend/app/engine/llm_client.py` (`2,029` -> `<= 250 LOC` facade)** into cohesive modules under `backend/app/engine/llm/` (`<= 800 LOC` per file, `<= 150 LOC` per Python function/method).
2. **Decompose `backend/app/services/zcc_campaign_io.py` (`2,225` -> `<= 120 LOC` facade)** into `backend/app/services/zcc/{campaign_remap_core,campaign_remap_turns,campaign_export,campaign_ingest_structure,campaign_ingest_state}.py` (`<= 800 LOC` per file, `<= 150 LOC` per function).
3. **Decompose `backend/app/services/import_export_service.py` (`3,275` -> `<= 200 LOC` facade)** into `backend/app/services/zcc/{staging,media_and_serialization,exporter,inspector,ingest_media_prep,ingest_worlds,ingest_personas_characters,ingest_themes,importer}.py` (`<= 800 LOC` per file, `<= 150 LOC` per function, extracting nested `_ingest_themes_locked` to top-level helpers).
4. **Zero Baseline Footprint:** Remove all 3 files and all 9 functions from `scripts/code_budget_baseline.json` via `scripts/check_code_budgets.py --ratchet` while preserving every existing import and test monkeypatch seam.

### Non-Goals
- Altering `.zcc` archive formats (v1/v2 or `.zcc.enc`), API schemas, HTTP status codes, SSE payloads, provider selection logic, or token telemetry calculation.
- Rewriting or removing existing monkeypatch patterns across the 51+ test files.
- Editing grandfathered files outside the three targets (`worlds.py`, `turn_streaming` callers, `routers/`, etc.).

---

## 3. Functional Requirements

### FR-1: Pillar 1 — `backend/app/engine/llm/` Package Behind `llm_client.py` Facade
- Every file under `backend/app/engine/llm/` MUST be `<= 800 LOC` and every function/method `<= 150 LOC`:
  - `facade_lookup.py`: Shared dynamic facade resolution helper resolving attributes from `sys.modules.get("app.engine.llm_client")` so monkeypatches on `llm_client` module attributes (`llm_client`, `build_call_target`, `get_openai_compat_provider`, `is_openai_compat_provider`, `local_relay_hub`, `settings`, `persist_settings`, `probe_service`, `openrouter_catalog_service`) apply inside submodules without stale `from ... import` bindings. Also defines a lightweight `HttpClientProvider(Protocol)` so `app.engine.llm` has **zero static imports** of `app.engine.llm_client` (strictly acyclic dependency graph).
  - `errors_and_tools.py`: `ToolsUnsupportedError`, `ContentFilterBlockedError`, safety finish-reason/HTTP/relay error predicates, tool-unsupported markers, `_coerce_tool_arguments`, `_parse_tool_calls`, `_format_messages_for_ollama_tools`, `_format_messages_for_openai_tools`, `_inline_json_schema_defs`, `extract_json_object`, and local token estimation helpers. Replace `_THINK_BLOCK_RE` / `_JSON_BLOCK_RE` with linear non-backtracking `.find()` scans (and drop unused `_UNCLOSED_THINK_RE`) in `extract_json_object` so CodeQL does not emit new `py/polynomial-redos` alerts.
  - `telemetry_and_cache.py`: `extract_cache_token_usage`, `compute_four_zone_cache_breakpoints`, `_coerce_nonneg_int`, `_pick_cache_token_count`, `_coerce_provider_color`, `_ns_to_ms`, `_coerce_opt_cost_usd`, `_normalize_finish_reason`, `_resolve_telemetry_context_ceiling` (resolving `probe_service`/`openrouter_catalog_service` via `facade_lookup`), `_record_llm_telemetry`.
  - `discovery_and_target.py`: `OllamaModelInfo`, `OllamaStatusResponse`, `CallTarget`, `_CLOUD_OPENAI_PROVIDER_TYPES`, `_EMBED_MODEL_KEYWORDS`, `_get_aihorde_fallback_model`, `get_ollama_root_url`, `get_openai_v1_url`, `format_ollama_keep_alive`, `_build_ollama_options`, `get_chat_completions_url`, `_public_referer_url`, `build_call_target`, `query_ollama_status` (calling `get_http_client()` via the dynamic `llm_client` facade lookup), `_status_for_profile`, `auto_configure_ollama_models`.
  - `transport_relay.py`: Browser Ollama / WebGPU local relay paths for `complete_text`, `complete_with_tools`, and `stream_chat` (preserving `RelayRemoteError`, `RelayUnavailableError`, `RelayStreamUsage`, and `relay_user_context`).
  - `transport_ollama.py`: Native Ollama `/api/chat` transport helpers (`<= 150 LOC` each) preserving the explicit **Ollama -> OpenAI-compatible fallthrough contract**:
    - `try_complete_text_ollama(...) -> str | None` and `try_complete_with_tools_ollama(...) -> LlmToolCompletionResult | None` return `None` when native Ollama falls through (non-200/non-model-404 status, empty non-JSON response, or `httpx.HTTPError`), while re-raising `ContentFilterBlockedError`, `ToolsUnsupportedError`, and `RuntimeError` (404 model not found).
    - `try_stream_chat_ollama(...)` accepts a mutable state flag (e.g., `stream_state`) recording whether HTTP 200 streaming began so `LLMClient.stream_chat` only falls through to OpenAI-compatible SSE streaming when Ollama never entered HTTP 200 streaming.
  - `transport_openai.py`: OpenAI-compatible (`/chat/completions`) transport helpers (`<= 150 LOC` each) delegating through `get_openai_compat_provider` / `DEFAULT_OPENAI_COMPAT_PROVIDER` (`build_chat_payload`, `request_semaphore`, `next_bad_request_payload`, `resolve_model_fallback`) while preserving the `provider_type != "aihorde"` `stream_options` guard, retry loop, fallback handling, and streaming SSE telemetry.
- **Facade Contract (`backend/app/engine/llm_client.py`, `<= 250 LOC`):**
  - Keeps `class LLMClient` (`__init__`, `get_http_client`, `close`, `complete_text`, `complete_structured`, `complete_with_tools`, `stream_chat` — each `<= 150 LOC`, preserving `target.provider_type in ("webgpu", "aihorde")` `ToolsUnsupportedError` check and `complete_structured` retry loop) and `llm_client = LLMClient()`.
  - Re-exports all 17 imported symbols (`CallTarget`, `ContentFilterBlockedError`, `LLMClient`, `LlmToolCall`, `OllamaStatusResponse`, `ProviderUnavailableError`, `ToolsUnsupportedError`, `_inline_json_schema_defs`, `_public_referer_url`, `auto_configure_ollama_models`, `build_call_target`, `compute_four_zone_cache_breakpoints`, `extract_cache_token_usage`, `format_ollama_keep_alive`, `get_chat_completions_url`, `llm_client`, `query_ollama_status`) plus all module-level globals/helpers patched by tests (`local_relay_hub`, `get_openai_compat_provider`, `is_openai_compat_provider`, `settings`, `persist_settings`, `probe_service`, `openrouter_catalog_service`).
- **Tach Registration (`backend/tach.toml`):**
  - Register `[[modules]] path = "app.engine.llm"` with `depends_on = ["app.config", "app.engine.telemetry", "app.providers", "app.schemas", "app.security"]` (**no** `"app.engine.llm_client"` cycle), and add `"app.engine.llm"` to `app.engine.llm_client.depends_on`.

### FR-2: Pillar 2 — Campaign I/O in `backend/app/services/zcc/` Behind `zcc_campaign_io.py` Facade
- Every file `<= 800 LOC`, every function `<= 150 LOC`:
  - `backend/app/services/zcc/campaign_remap_core.py` (`~390 LOC`): `SPECIAL_ACTOR_IDS`, `ExtractedCampaignBundle`, `_compute_active_turn_chain`, `_topological_sort_turns`, `_remap_id`, `_remap_movement_plan_dict`, `_remap_movement_plan_json`, `_remap_join_meta_json`, `_remap_party_dict`, `_remap_memory_shards_json`, `_remap_list_items_field`, `_remap_keyed_dict_and_field`, `_remap_id_list_json`, `_remap_parties_json`, `_remap_items_json`, `_remap_dict_keys_json`, `_resolve_embedding_blob`.
  - `backend/app/services/zcc/campaign_remap_turns.py` (`~390 LOC`): `_remap_pre_turn_json`, `_remap_character_delta_dict`, `_remap_party_event_delta_dict`, `_remap_post_turn_json`, `_remap_gm_refs_json`, `_remap_gm_proposals_json`, `_remap_gm_movement_proposals_json`, `_remap_affective_state_json`, `_remap_recalled_items_json`, `_remap_cognitions_json`.
  - `backend/app/services/zcc/campaign_export.py` (`~500 LOC`): Decomposes `extract_campaign_export_bundle` (`454 LOC`) into cohesive `<= 150 LOC` helpers covering active-chain/turn pruning, improvised spatial/container extraction, lore/tombstone serialization, state snapshot serialization, and optional episodic/vector/GM Talk bundle extraction, explicitly preserving `conn = repo._connect()` / `finally: conn.close()`.
  - `backend/app/services/zcc/campaign_ingest_structure.py` (`~550 LOC`): Cohesive `<= 120 LOC` helpers for per-campaign ID pre-allocation, `campaigns` row + persona snapshot sync, `campaign_characters`, `campaign_character_memories`, `turn_nodes`, **three separate `<= 110 LOC` improvised spatial helpers** (containers, locations & props, edges & supersedures), and campaign lore/tombstones/legacy overrides.
  - `backend/app/services/zcc/campaign_ingest_state.py` (`~540 LOC`): Cohesive `<= 120 LOC` helpers for `world_state_snapshots`, `character_states`, `persona_turn_states`, `episodic_chunks`, `vector_entries` (fingerprint reuse or re-embedding), `gm_chat_messages`, failure pending-deletion cleanup, and the `<= 110 LOC` `ingest_campaigns_atomic` orchestrator preserving the exact `conn = repo._connect()` -> atomic `UPDATE worlds/characters SET pending_deletion = 1` -> `conn.commit()` -> `except: conn.rollback()` + `repo.mark_*_pending_deletion` + `repo.prune_pending_deletion_*` -> `finally: conn.close()` transaction contract.
- **Facade Contract (`backend/app/services/zcc_campaign_io.py`, `<= 120 LOC`):**
  - Re-exports `SPECIAL_ACTOR_IDS`, `ExtractedCampaignBundle`, `extract_campaign_export_bundle`, `ingest_campaigns_atomic`, and all `_remap_*` / `_resolve_embedding_blob` symbols cleanly.

### FR-3: Pillar 3 — ZCC Service in `backend/app/services/zcc/` Behind `import_export_service.py` Facade
- Every file `<= 800 LOC`, every function `<= 150 LOC`:
  - `backend/app/services/zcc/__init__.py`: Subpackage exports/helpers (created in Stage 2 so `app.services.zcc` is a valid package before Stage 2 checks).
  - `backend/app/services/zcc/staging.py`: `StagedImport` dataclass, `_staged_imports`, `_staged_imports_lock`, dynamic limit resolution (`resolve_import_export_limit` reading `MAX_TOTAL_UNCOMPRESSED_BYTES`, `MAX_ZIP_ENTRIES`, `STAGED_IMPORT_TTL_SECONDS`, `MAX_CARD_IMPORT_BYTES`, `DEFAULT_MAX_IMPORT_UPLOAD_MB`, `MAX_STAGED_IMPORTS_PER_USER`, `MAX_STAGED_IMPORTS_GLOBAL`, `MAX_STAGED_DISK_BYTES_GLOBAL`, `MAX_STAGED_RAM_BYTES_GLOBAL` from `sys.modules.get("app.services.import_export_service")`), `get_max_import_upload_bytes`, expired/quota staging management, `clear_staged_imports`, `_open_safe_zip`, `_safe_zip_read`, `_resolve_zip_member`, `_extract_zip_video_to_staging`.
  - `backend/app/services/zcc/media_and_serialization.py`: `_extract_character_unsupported_fields`, `_extract_persona_unsupported_fields`, `_resolve_local_media_disk_path` (threading `repo.media_dir`), `_stage_entity_image_and_optional_video`, `_serialize_persona_for_zcc`, `_serialize_world_for_zcc`, `_format_unsupported_fields_warning`, `_find_matching_user_theme`, `_serialize_theme_for_zcc`, `_count_zcc_media`.
  - `backend/app/services/zcc/exporter.py`: Decomposes `build_zcc_export_to_file` (`227 LOC`) into `<= 150 LOC` helpers alongside `build_campaign_zcc_export_to_file` and `build_zcc_export` (invoking campaign export via `app.services.zcc_campaign_io` facade).
  - `backend/app/services/zcc/inspector.py`: Decomposes `_inspect_zcc_archive` (`393 LOC`) into `<= 150 LOC` helpers plus `inspect_uploaded_path`, `unlock_staged_import`, and `inspect_uploaded_file` (reading `MAX_CARD_IMPORT_BYTES` dynamically via `staging.resolve_import_export_limit`).
  - `backend/app/services/zcc/ingest_media_prep.py` (`~240 LOC`): Extracts the `181 LOC` pre-render and media quota preflight phase from `commit_staged_import` into `PreparedImportMedia` plus `<= 120 LOC` helpers for persona/world/character image & video pre-rendering, entity media quota preflight under `get_user_media_lock`, and async `asyncio.to_thread` theme background WebP pre-rendering.
  - `backend/app/services/zcc/ingest_worlds.py` (`~590 LOC`): Decomposes the `539 LOC` `# 1. Ingest Worlds` block into `<= 120 LOC` helpers for world conflict resolution, world media commits (`repo.media_dir`), locations/edges/containers/props, and lore nodes.
  - `backend/app/services/zcc/ingest_personas_characters.py` (`~460 LOC`): Decomposes `# 2. Ingest Personas` (`180 LOC`) and `# 3. Ingest Characters` (`229 LOC`) into `<= 120 LOC` helpers (CoW/conflict handling and quota-checked media writes with `repo.media_dir`).
  - `backend/app/services/zcc/ingest_themes.py` (`~250 LOC`): Extracts top-level `ingest_themes_locked` (`207 LOC` -> `<= 110 LOC` helpers) for UI theme conflict resolution, quota headroom budgeting (counting unshared assets freed by overwrites), background slot asset dedup/refcounting, and fallback safety inside `get_user_media_lock`.
  - `backend/app/services/zcc/importer.py` (`~180 LOC`): Orchestrates `commit_staged_import` (`<= 110 LOC`) coordinating session validation, `prepare_import_media`, `ingest_worlds`, `ingest_personas`, `ingest_characters`, `zcc_campaign_io.ingest_campaigns_atomic`, `await asyncio.to_thread(ingest_themes_locked, ...)`, staged session removal, and `finally:` cleanup of `temp_staging_files` and `zf.close()`.
- **Facade Contract (`backend/app/services/import_export_service.py`, `<= 200 LOC`):**
  - Owns the staging limit constants (preserving `monkeypatch.setattr(import_export_service, "MAX_CARD_IMPORT_BYTES", ...)` and `"MAX_STAGED_IMPORTS_GLOBAL"`), re-exports `_staged_imports` and `_staged_imports_lock` from `staging.py`, and re-exports all public/test-imported functions (`build_zcc_export_to_file`, `build_campaign_zcc_export_to_file`, `build_zcc_export`, `inspect_uploaded_path`, `unlock_staged_import`, `inspect_uploaded_file`, `commit_staged_import`, `clear_staged_imports`, `get_max_import_upload_bytes`, `_serialize_theme_for_zcc`).

### FR-4: Regression Tests, Baseline Ratchet & Verification
1. Add `backend/tests/test_zcc_and_llm_decomposition.py` verifying facade re-export parity for all 3 facades, dynamic monkeypatch propagation (`llm_client` methods/globals including `query_ollama_status`, and `import_export_service` constants), Ollama -> OpenAI fallthrough (non-stream & `stream_chat` pre-200 vs post-200), ReDoS-safe `extract_json_object`, staging/cleanup bounds, and campaign remap/round-trip edge cases.
2. Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` removing `llm_client.py`, `zcc_campaign_io.py`, `import_export_service.py`, and all 9 baseline functions.
3. Regenerate `docs/architecture/` and pass full backend + frontend + budget + arch verification.

---

## 4. Acceptance Criteria

1. `backend/app/engine/llm_client.py` (`<= 250 LOC`), `backend/app/services/zcc_campaign_io.py` (`<= 120 LOC`), `backend/app/services/import_export_service.py` (`<= 200 LOC`), every module in `backend/app/engine/llm/` and `backend/app/services/zcc/` (`<= 800 LOC`), and every production Python function/method across them (`<= 150 LOC`) satisfy budget checks cleanly.
2. `scripts/code_budget_baseline.json` contains zero entries for `llm_client.py`, `zcc_campaign_io.py`, `import_export_service.py`, or any function/method inside them, and `check_code_budgets.py --strict-ratchet` passes.
3. Full verification passes inside `.worktrees/zcc-and-llm-transport-decomposition`:
   - `cd backend && .venv/bin/ruff check app tests ../scripts && .venv/bin/tach check && .venv/bin/pytest tests`
   - `backend/.venv/bin/python scripts/check_code_budgets.py --check` and `--strict-ratchet`
   - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
   - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
