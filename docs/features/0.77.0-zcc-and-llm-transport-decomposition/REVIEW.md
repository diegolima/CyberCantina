---
feature: zcc-and-llm-transport-decomposition
epic: codebase-modularization-and-budgets
github_issue: 8
target_version: 0.77.0
document_type: review
status: completed
last_updated: 2026-12-04
---

# Pre-Implementation Review — ZCC Import/Export & LLM Transport Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#8](https://github.com/diegolima/CyberCantina/issues/8)

---

## Traps, Edge Cases & Planned Mitigations

### 1. `llm_client` Singleton & Module-Level Monkeypatch Seams (51 Test Files / 120+ Patches)
- **Trap:** 41 application modules import `llm_client` / `LLMClient`, and 51 test files monkeypatch both instance methods/attributes on the `llm_client` singleton (`llm_client.complete_text`, `complete_structured`, `complete_with_tools`, `stream_chat`, `get_http_client`, `_client`) AND module-level globals/functions on `app.engine.llm_client` (`build_call_target`, `get_openai_compat_provider`, `is_openai_compat_provider`, `local_relay_hub.complete`). Specifically, `query_ollama_status` calls `llm_client.get_http_client(timeout=5.0)` directly, `test_providers_and_byop.py:618` sets `llm_client._client` directly, and `test_aihorde_provider.py`, `test_gm_tools.py`, and `test_security_alerts_regression.py` patch `build_call_target`, `get_openai_compat_provider`, and `is_openai_compat_provider` on `app.engine.llm_client`. Direct `from app.engine.llm.discovery_and_target import build_call_target` imports inside `transport_*` would silently bypass those monkeypatches!
- **Mitigation:**
  - Create `backend/app/engine/llm/facade_lookup.py` exposing `HttpClientProvider(Protocol)` and `resolve_llm_facade_attr(name, default)` checking `sys.modules.get("app.engine.llm_client")` at call time.
  - Keep `build_call_target`, `get_openai_compat_provider`, `is_openai_compat_provider`, `local_relay_hub`, `settings`, `persist_settings`, `probe_service`, `openrouter_catalog_service`, and `llm_client` bound on `app.engine.llm_client`, and resolve them dynamically through `resolve_llm_facade_attr` inside `transport_relay.py`, `transport_ollama.py`, `transport_openai.py`, `telemetry_and_cache.py`, and `discovery_and_target.py` (including `query_ollama_status` resolving `llm_client`).
  - Keep `LLMClient` class and `llm_client = LLMClient()` instantiated in `llm_client.py`, passing `self` (`HttpClientProvider`) into the transport helper functions so `self.get_http_client()` and `self._client` honor test patches with zero circular imports.

### 2. `import_export_service` Dynamic Limit Constants & Shared Staging Registry
- **Trap:** `backend/tests/test_rate_limiting_and_hardening.py` directly monkeypatches `import_export_service.MAX_CARD_IMPORT_BYTES` (line 238) and `import_export_service.MAX_STAGED_IMPORTS_GLOBAL` (line 277), and `conftest.py` calls `clear_staged_imports()`. Binding integer limit constants by value inside `zcc/staging.py` or `zcc/inspector.py` breaks rate-limit and hardening tests, while importing `staging.py` from `import_export_service.py` creates an initialization cycle if `staging.py` eagerly imports `import_export_service`.
- **Mitigation:**
  - Define `_staged_imports` and `_staged_imports_lock` inside `backend/app/services/zcc/staging.py` and re-export them on `app.services.import_export_service` (one-way static import: `import_export_service` -> `zcc.staging`).
  - Keep all numeric staging limit constants (`MAX_TOTAL_UNCOMPRESSED_BYTES`, `MAX_ZIP_ENTRIES`, `STAGED_IMPORT_TTL_SECONDS`, `MAX_CARD_IMPORT_BYTES`, `DEFAULT_MAX_IMPORT_UPLOAD_MB`, `MAX_STAGED_IMPORTS_PER_USER`, `MAX_STAGED_IMPORTS_GLOBAL`, `MAX_STAGED_DISK_BYTES_GLOBAL`, `MAX_STAGED_RAM_BYTES_GLOBAL`) defined on `app.services.import_export_service` and resolve them dynamically at call time via `resolve_import_export_limit(name, default)` checking `sys.modules.get("app.services.import_export_service")` inside `staging.py` and `inspector.py`.

### 3. `backend/tach.toml` Strict Acyclic Boundary for `app.engine.llm`
- **Trap:** In `backend/tach.toml`, `app.engine` has `depends_on = []` and `app.engine.llm_client` has explicit dependencies (`app.config`, `app.engine.telemetry`, `app.providers`, `app.schemas`, `app.security`). Creating `backend/app/engine/llm/` without registering `[[modules]] path = "app.engine.llm"` will fail `tach check`, and importing `app.engine.llm_client` statically inside `app.engine.llm` introduces an unnecessary facade cycle.
- **Mitigation:**
  - Register `[[modules]] path = "app.engine.llm"` in `backend/tach.toml` with `depends_on = ["app.config", "app.engine.telemetry", "app.providers", "app.schemas", "app.security"]` (**no** `"app.engine.llm_client"`), using `sys.modules` runtime lookup in `facade_lookup.py` plus `HttpClientProvider(Protocol)`.
  - Add `"app.engine.llm"` to `app.engine.llm_client.depends_on`, and verify with `.venv/bin/tach check` immediately after Stage 1.

### 4. Security, Path Confinement & CodeQL ReDoS Invariants
- **Trap:** ZCC import/export and LLM transport handle untrusted ZIP uploads, staging paths, media files, dynamic remote URLs, and regexes over untrusted LLM strings:
  - Moving `extract_json_object` from `llm_client.py` into a newly created `errors_and_tools.py` exposes existing unclosed/fenced `.*?` patterns (`_THINK_BLOCK_RE`, dead `_UNCLOSED_THINK_RE`, `_JSON_BLOCK_RE` at `llm_client.py:58-60`) to CodeQL `py/polynomial-redos` alerts on the new file.
  - `safe_resolve_media_path(..., media_dir=repo.media_dir)` must be preserved in all entity/theme media helpers (never defaulting to global `settings.media_dir` when a `CantinaRepository` instance is provided).
  - `safe_resolve_staging_file_path` (CodeQL-safe lexical + symlink confinement) and `sanitize_log_value` on untrusted filenames/entity names/URLs must not be dropped during extraction.
  - `_open_safe_zip` bomb protection (`MAX_TOTAL_UNCOMPRESSED_BYTES`, `MAX_ZIP_ENTRIES`, entry validation) and `assert_url_allowed` (SSRF check) must remain intact.
- **Mitigation:** Replace `_THINK_BLOCK_RE` / `_JSON_BLOCK_RE` with linear non-backtracking `.find()` scans and delete unused `_UNCLOSED_THINK_RE` inside `errors_and_tools.py::extract_json_object` in Stage 1; move existing confinement/sanitization/URL/ZIP guard calls verbatim into their target helper modules, thread `repo.media_dir` explicitly into `ingest_media_prep.py`, `ingest_worlds.py`, `ingest_personas_characters.py`, and `ingest_themes.py`, and verify `test_security_alerts_regression.py`, `test_rate_limiting_and_hardening.py`, and `test_showcase_seeding_and_public_media.py`.

### 5. Raw SQLite Connection Atomicity & Dual Per-User Media Lock Ordering
- **Trap:** `CantinaRepository` does NOT expose a `repo.transaction()` context manager. `zcc_campaign_io.ingest_campaigns_atomic` opens `conn = repo._connect()`, inserts all 12 campaign tables in FK order plus atomic `UPDATE worlds/characters SET pending_deletion = 1` before `conn.commit()`, on exception runs `conn.rollback()` followed by `repo.mark_character_pending_deletion` / `repo.mark_world_pending_deletion` + `repo.prune_pending_deletion_*`, and closes in `finally: conn.close()`. Meanwhile, `commit_staged_import` holds `get_user_media_lock(actor_user.id)` at **two** distinct phases: (1) entity media quota preflight inside media preparation, and (2) `ingest_themes_locked` inside `await asyncio.to_thread(...)`, and cleans up `temp_staging_files` + closes `zf` in `finally:`.
- **Mitigation:**
  - Preserve the exact `conn = repo._connect()` / `conn.commit()` / `except: conn.rollback()` + `mark_*_pending_deletion` + `prune_pending_deletion_*` / `finally: conn.close()` contract across `campaign_ingest_structure.py` and `campaign_ingest_state.py` (and `conn = repo._connect()` / `finally: conn.close()` in `campaign_export.py`).
  - Keep both `get_user_media_lock` sections intact in `ingest_media_prep.py` (entity quota preflight) and top-level `ingest_themes.py::ingest_themes_locked`, called from `importer.py` inside a `try/finally` that cleans up `temp_staging_files` and closes `zf`.
  - Keep `exporter.py` and `importer.py` invoking campaign helpers through `app.services.zcc_campaign_io` so facade monkeypatches work consistently.

### 6. Cross-Transport Ollama -> OpenAI Fallthrough & Streaming Lifecycle (`stream_chat`)
- **Trap:** In `LLMClient.complete_text`, `complete_with_tools`, and `stream_chat`, non-OpenAI-compat providers try native Ollama `/api/chat` **first**, and if native Ollama returns a non-200 (other than `"model ... not found"` 404), an empty non-JSON payload, or raises `httpx.HTTPError`, execution **falls through** to OpenAI-compatible `/chat/completions` (`# 2.`). Conversely, `ContentFilterBlockedError`, `ToolsUnsupportedError`, 404 model-not-found `RuntimeError`, and (in `stream_chat`) any error after HTTP 200 streaming starts MUST NOT fall through. Additionally, `stream_chat` splitting (`438 LOC`) risks dropping `try/finally` telemetry finalization across relay, Ollama, and OpenAI transports.
- **Mitigation:**
  - Use explicit fallthrough contracts in `transport_ollama.py`: `try_complete_text_ollama(...) -> str | None` and `try_complete_with_tools_ollama(...) -> LlmToolCompletionResult | None` return `None` only on fallthrough and re-raise blocking/404 errors; `try_stream_chat_ollama(...)` records on a mutable state flag (`entered_http_200`) whether streaming started so `LLMClient.stream_chat` only falls through to `transport_openai` when `not entered_http_200`.
  - Wrap streaming loops with `try/finally` telemetry finalization identical to current `stream_chat`, and run `test_turn_telemetry.py`, `test_prompt_cache_claude.py`, `test_openai_compat_provider.py`, `test_aihorde_provider.py`, and `test_providers_and_byop.py` immediately after Stage 1.

### 7. Strict `<= 800 LOC` File Cap & `<= 150 LOC` Python Function Cap
- **Trap:** `scripts/check_code_budgets.py` enforces `<= 800 LOC` per `.py` file and `<= 150 LOC` on every `def`/`async def` including decorators and nested `<locals>` functions. Measured AST spans reveal three guaranteed file-cap blowouts and hidden function-cap traps in a naive split:
  - Worlds (`539 LOC`) + Personas (`180 LOC`) + Characters (`229 LOC`) = `948` raw LOC (~`1,050` with headers) -> would blow `<= 800 LOC` as a single `ingest_entities.py`.
  - `ingest_campaigns_atomic` (`963` raw LOC, containing a `246 LOC` `# 5. Insert improvised spatial` block) -> would blow `<= 800 LOC` as a single `campaign_ingest.py` and `> 150 LOC` unless spatial is split.
  - All `_remap_*` + graph helpers in `zcc_campaign_io.py` = `761` raw LOC (~`801` LOC with module imports/header) -> zero headroom under `800 LOC` as a single `campaign_remap.py`.
  - `commit_staged_import` pre-render & media quota preflight (`L1862-2042`) = `181` raw LOC -> would exceed `150 LOC` if kept inline inside `importer.py`.
- **Mitigation:**
  - Split into `campaign_remap_core.py` (~`390 LOC`), `campaign_remap_turns.py` (~`390 LOC`), `campaign_ingest_structure.py` (~`550 LOC`, splitting improvised spatial into 3 `<= 110 LOC` helpers: containers, locations/props, edges/supersedures), `campaign_ingest_state.py` (~`540 LOC`), `ingest_media_prep.py` (~`240 LOC`), `ingest_worlds.py` (~`590 LOC`), and `ingest_personas_characters.py` (~`460 LOC`).
  - Target `<= 120 LOC` per function/method, avoid large nested `<locals>` functions, and verify with `check_code_budgets.py --check` after every stage and `--strict-ratchet` at completion.
