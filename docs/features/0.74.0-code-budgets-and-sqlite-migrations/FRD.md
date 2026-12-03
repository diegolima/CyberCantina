---
feature: code-budgets-and-sqlite-migrations
epic: codebase-modularization-and-budgets
github_issue: 5
target_version: 0.74.0
document_type: frd
status: completed
last_updated: 2026-12-03
---

# Feature Requirements Document (FRD)
## Code-Size Budget Ratchet & SQLite Migration Registry

**Status:** Completed (`0.74.0`)  
**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#5](https://github.com/diegolima/CyberCantina/issues/5)  
**Depends On:** None (Increment #1 of Epic)

---

## 1. Problem Statement

Across CyberCantina, file-level and function-level sprawl has become the primary driver of cross-branch merge conflicts, agent context bloat, and hidden regression risk—even where package boundaries are already enforced by `tach` and `dependency-cruiser`:

1. **No automated size ceiling or regrowth guard:** Today, the production codebase contains:
   - **35** non-exempt production `.py` files > `800 LOC`
   - **89** production `.py` functions/methods > `150 LOC` (peaking at `2,242 LOC` in a single function)
   - **49** non-exempt production `.ts`/`.tsx` files > `800 LOC` (peaking at `3,562 LOC`)
   - **9** production CSS partials > `1,200 LOC` (peaking at `2,712 LOC`)
   Without a CI ratchet, every new feature tends to append logic into existing large files rather than extracting clean modules, causing legacy files to regrow over time.
2. **Monolithic inline SQLite migrations (`schema_init.py`):** `backend/app/db/repos/schema_init.py` (`2,201 LOC`, `1,341-LOC init_db`, **30 commits** in the last 150 commits) is the #1 backend merge-conflict hotspot. Every new table, column, or index appends another ad-hoc `PRAGMA table_info(...)` / `ALTER TABLE` block into one `1,341-LOC` method alongside legacy table rebuilds and row backfills.

---

## 2. Goals & Non-Goals

### Goals
1. **Ratcheted CI Code-Size Budget Gate (`scripts/check_code_budgets.py` + `scripts/code_budget_baseline.json`):** Enforce `<= 800 LOC` per production `.py`/`.ts`/`.tsx` file, `<= 150 LOC` per production Python function/method, and `<= 1,200 LOC` per production CSS partial—exempting tests and static/declarative data catalogs—while grandfathering existing legacy violations at their current ceiling so nothing can regrow.
2. **Append-Only Numbered SQLite Migration Registry & `schema_init.py` Decomposition (`backend/app/db/migrations/`):** Replace the `2,201-LOC` `schema_init.py` monolith with a clean 3-phase `SchemaInitMixin.init_db()` orchestrator (`<= 120 LOC`), declarative legacy column/index reconciliation, modular legacy rebuild helpers, and an append-only `backend/app/db/migrations/versions/` registry tracked in `schema_migrations`.

### Non-Goals
- Refactoring other oversized files or functions (deferred to Epic Increments #2–#8).
- Replacing stdlib `sqlite3` / raw SQL with an ORM or Alembic.
- Changing any user-facing runtime behavior, UI layout, or HTTP/SSE wire contracts.
- Enforcing strict LOC caps on test suites (`backend/tests`, `__tests__`, `*.test.*`, `e2e`) or static/declarative data catalogs, or imposing a per-function LOC cap on `.tsx` files.

---

## 3. Functional Requirements

### FR-1: Pillar 1 — Ratcheted Code-Size Budget Gate

#### FR-1.1 Caps & Measurement
Implement `scripts/check_code_budgets.py` (pure Python 3 stdlib: `argparse`, `ast`, `json`, `pathlib`, `sys`) measuring:
- **Production `.py` (`backend/app/**/*.py`), `.ts`, and `.tsx` (`frontend/src/**/*.{ts,tsx}`):** `<= 800 LOC` (`len(text.splitlines())`).
- **Production Python functions & methods (`ast.FunctionDef` / `ast.AsyncFunctionDef` inside `backend/app/**/*.py`):** `<= 150 LOC`, measured from `node.decorator_list[0].lineno` (when decorated) or `node.lineno` through `node.end_lineno`.
  - Qualified key format: `<rel_path>::<ClassName>.<method>` or `<rel_path>::<func>` (using `<locals>` for nested functions, taking the maximum span when a qualified name appears multiple times such as `@overload` variants—never embedding volatile line numbers in keys).
  - No strict function-LOC cap on `.tsx` files.
- **Production CSS files (`frontend/src/**/*.css`):** `<= 1,200 LOC` (`len(text.splitlines())`), covering both `frontend/src/styles.css` and `frontend/src/styles/*.css`.

#### FR-1.2 Scope & Exemptions
- **Auto-excluded test paths:** `backend/tests/**`, `frontend/src/**/__tests__/**`, `frontend/src/test/**`, `frontend/src/**/*.test.{ts,tsx}`, `frontend/e2e/**`.
- **Explicit declarative/static data catalog exemptions** stored in `scripts/code_budget_baseline.json` under `"exempt_files"` (mapping relative repo path -> short justification):
  - `backend/app/prompts/defaults.py`
  - `backend/app/db/seed.py`
  - `backend/app/db/seed_updates.py`
  - `frontend/src/components/world/mechanics/mechanicsCatalog.ts`
  - `frontend/src/components/map/mapIcons.ts`
  - `frontend/src/components/providers/wizard/wizardPresets.ts`
- Files listed in `"exempt_files"` are exempted from **both** file-LOC and Python function-LOC checks.
- `--check` MUST fail if any path listed in `"exempt_files"` no longer exists on disk (preventing stale exemption drift).

#### FR-1.3 Baseline & CLI Modes
`scripts/code_budget_baseline.json` uses deterministic, sorted JSON (no timestamps) with keys:
- `caps`: `{ "file_loc": 800, "python_function_loc": 150, "css_file_loc": 1200 }`
- `exempt_files`: `{ "<rel_path>": "<reason>" }`
- `files`: `{ "<rel_path>": <max_loc> }`
- `python_functions`: `{ "<rel_path>::<qualname>": <max_loc> }`

CLI flags:
- `--check` (default, used in CI):
  - Exits non-zero if any non-exempt, non-baselined file or Python function exceeds its cap.
  - Exits non-zero if any baselined file or Python function exceeds its recorded ceiling (regrowth).
  - Exits non-zero if any path in `exempt_files` is missing on disk.
  - Emits a non-fatal informational notice (exit `0`) when baselined entries have shrunk below their ceiling or become compliant (`--ratchet` hint), so unrelated feature PRs touching a legacy file do not incur forced baseline churn or merge conflicts.
- `--strict-ratchet`: runs `--check` and additionally exits non-zero if `code_budget_baseline.json` contains any stale/loose entries (used when verifying modularization PRs).
- `--ratchet`: first runs violation checks; if any new violation or regrowth above baseline (or missing exempt file) exists, exits non-zero and refuses to rewrite `scripts/code_budget_baseline.json`. Otherwise updates `scripts/code_budget_baseline.json` strictly downward (tightening lowered ceilings and deleting entries now `<= cap` or deleted from disk).
- `--write-baseline`: generates/refreshes `scripts/code_budget_baseline.json` from the current repository state (used for Increment #1 bootstrap).

#### FR-1.4 CI & Architecture Docs Integration
- Add `../scripts/check_code_budgets.py` to the `ruff check` command in `.github/workflows/ci.yml`.
- Add `python ../scripts/check_code_budgets.py --check` to the `backend` job in `.github/workflows/ci.yml`.
- Update `scripts/generate_arch_docs.py` (`_bucket_backend_path` and `_render_readme`) so `app.db.migrations` is bucketed cleanly in `CROSS_LAYER_MAP.md` and `docs/architecture/README.md` documents `backend/app/db/migrations/` and `backend/.venv/bin/python scripts/check_code_budgets.py --check`.

---

### FR-2: Pillar 2 — Append-Only SQLite Migration Registry & `schema_init.py` Decomposition

#### FR-2.1 `schema_migrations` Table & Registry (`backend/app/db/migrations/`)
- Add `schema_migrations` DDL to `backend/app/db/schema.sql`:
  ```sql
  CREATE TABLE IF NOT EXISTS schema_migrations (
      version TEXT PRIMARY KEY,
      name TEXT NOT NULL,
      applied_at TEXT NOT NULL
  );
  ```
- Create `backend/app/db/migrations/registry.py` defining:
  - `MigrationContext(conn: sqlite3.Connection, media_dir: Path)`
  - `MigrationSpec(version: str, name: str, up: Callable[[MigrationContext], None], transactional: bool = True)`
  - `discover_migrations()` scanning `backend/app/db/migrations/versions/` (`mNNNN_<slug>.py` modules exporting `MIGRATION: MigrationSpec`), sorted lexicographically by `version`, and raising `ValueError` on duplicate version IDs.
  - `ensure_schema_migrations_table(conn)` and `stamp_baseline_if_missing(conn, version="0000_legacy_baseline")`.
  - `apply_pending_migrations(ctx: MigrationContext, migrations: Sequence[MigrationSpec] | None = None) -> list[str]`: skips already-applied versions (`SELECT version FROM schema_migrations`) and runs each pending `0001+` migration in version order:
    - When `migration.transactional` is `True`: flushes pending implicit state (`conn.commit()`), opens `BEGIN IMMEDIATE`, runs `migration.up(ctx)`, inserts `(version, name, utc_now_iso())` into `schema_migrations`, and calls `conn.commit()`. On any exception, calls `conn.rollback()` and re-raises without recording `schema_migrations`.
    - When `migration.transactional` is `False` (for table-rebuild migrations toggling `PRAGMA foreign_keys = OFF`): flushes (`conn.commit()`), invokes `migration.up(ctx)` (which manages its own FK toggle, `BEGIN IMMEDIATE`, `PRAGMA foreign_key_check`, and `commit`/`rollback`), then inserts the `schema_migrations` row and commits.
- Create `backend/app/db/migrations/versions/__init__.py` with a concise contributor guide/template explaining how future schema changes add `m0001_<slug>.py` + update `schema.sql` rather than editing `schema_init.py`.

#### FR-2.2 Three-Phase `SchemaInitMixin.init_db()` Pipeline
Slim `backend/app/db/repos/schema_init.py` (`<= 120 LOC`) into a thin mixin keeping `init_db(self) -> None` (verified zero external callers of `_migrate_*`) orchestrating three deterministic phases:

- **Phase A — Pre-DDL Legacy Upgrades (`backend/app/db/migrations/legacy_pre_ddl.py`):**
  - Run upgrades that MUST precede `conn.executescript(schema.sql)` on pre-existing databases so index creation in `schema.sql` never fails:
    - Ensure `location_containers` table exists when `worlds` already exists.
    - Add `location_nodes.container_id` and `location_nodes.is_entry_exit` if missing.
    - Run `legacy_lore.migrate_lore_schema_and_legacy_rows(conn)`.
    - Ensure `vector_entries` pre-index columns (`location_id`, `container_id`, `embedding_fingerprint`, `emotional_weight`) and indexes (`idx_vector_entries_campaign_source`, `idx_vector_entries_source_char`).
    - Ensure `campaigns.persona_id` / `persona_snapshot_json` and `users.last_login_at` / `last_active_at` / `active_theme_id` (with session activity backfills).

- **Phase B — `conn.executescript(schema.sql)` + Ordered Idempotent Legacy Reconciliation:**
  Execute in strict dependency order on every `init_db()` call (so existing legacy-downgrade-and-reinit tests remain green):
  1. `conn.executescript(schema.sql)` (already creates all 11 post-DDL tables: `character_versions`, `personas`, `persona_turn_states`, `prompt_presets`, `user_model_settings`, `campaign_chapters`, `gm_chat_messages`, `location_props`, `staged_character_ownership`, `webauthn_challenges`, `location_containers`).
  2. `added_columns = legacy_columns.reconcile_baseline_columns_and_indexes(conn)`:
     - Declaratively reconciles `LEGACY_COLUMN_PATCHES` (`PRAGMA table_info` + `ALTER TABLE ADD COLUMN`) across all pre-existing tables (`worlds`, `world_media_links`, `characters`, `campaigns`, `personas`, `user_model_settings`, `turn_nodes`, `world_state_snapshots`, `location_containers`, `character_states`, `persona_turn_states`, `location_nodes`, `location_edges`, `vector_entries`, `episodic_chunks`, `providers`, `gm_chat_messages`) and returns `added_columns: dict[str, set[str]]`.
     - Ensures `LEGACY_INDEX_SQL` for the 6 indexes present in `schema_init.py` but absent from `schema.sql` (`idx_worlds_owner`, `idx_worlds_owner_seed`, `idx_characters_owner`, `idx_characters_owner_seed`, `idx_campaigns_owner`, `idx_campaigns_persona`).
     - Notice `reconcile_baseline_columns_and_indexes` ensures `location_edges.compass_direction`/`superseded_at_turn_id` and `location_nodes`/`location_containers` columns *before* Step 3 (`legacy_edges`) and Step 6 (`legacy_media`).
  3. `legacy_edges.migrate_and_backfill_edges(conn)`:
     - Runs `migrate_location_edges_to_distance_meters(conn)` -> `migrate_location_edges_to_first_class_links(conn)` -> ensures post-rebuild `distance_mode` and `is_vertical` columns if absent -> runs `backfill_edge_compass_directions(conn)`.
  4. `legacy_backfills.run_legacy_row_backfills(conn, added_columns=added_columns, ensure_default_persona=self._ensure_default_persona_for_user_conn)`:
     - Runs `visited_location_ids_json` backfill strictly when `"visited_location_ids_json" in added_columns.get("world_state_snapshots", ())` and `visited_container_ids_json` backfill strictly when `"visited_container_ids_json" in added_columns.get("world_state_snapshots", ())` (never overwriting Turn 0 unvisited-room snapshots on repeat `init_db()` calls).
     - Copies `characters.character_bio = physical_appearance` where `character_bio = '' AND physical_appearance != ''` **before** blank-character synthesis.
     - Backfills `character_versions` v1 snapshots for unversioned characters.
     - Purges ownerless legacy personas (`DELETE FROM personas WHERE owner_id IS NULL`) and ensures each user has a default persona + backfills owner campaigns via the injected `ensure_default_persona(conn, user_id)` callback (avoiding circular imports from `migrations` back into `repos/personas.py`).
     - Runs deduplicated `_split_worn_items` helper across both `characters` and `character_states`.
     - Backfills Kira Vance defaults, remaining blank character bio/initial_message, and `campaign_characters`.
     - Runs always-sync `sync_builtin_prompt_presets(conn)` (`BUILTIN_PRESETS`).
  5. `conn.commit()`
  6. `legacy_media.migrate_to_unified_media_assets(MigrationContext(conn, Path(self.media_dir)))` (decomposed into world-media table migration, post-rebuild `is_character_starting_location` check, and character/persona URL migration helpers, all `<= 150 LOC`, routing all media paths through `app.security.media_path` — `safe_resolve_world_media_file_path`, `safe_resolve_asset_file_path`, `safe_resolve_media_file_path`, `safe_resolve_persona_media_file_path` — and unlinking `sources_to_unlink` strictly **after** `conn.commit()`), followed by `legacy_media.migrate_media_assets_theme_scope(conn)`.

- **Phase C — Numbered Migrations (`backend/app/db/migrations/registry.py`):**
  - Ensure `schema_migrations`, stamp `"0000_legacy_baseline"` if not already recorded, and invoke `apply_pending_migrations(MigrationContext(conn, Path(self.media_dir)))` for any `0001+` migrations under `backend/app/db/migrations/versions/`.

#### FR-2.3 Budget Self-Compliance, `tach.toml` & Architecture Docs
- Every file in `backend/app/db/repos/schema_init.py`, `backend/app/db/migrations/**/*.py`, and `scripts/check_code_budgets.py` MUST satisfy `<= 800 LOC` per file and `<= 150 LOC` per Python function.
- `backend/app/db/repos/schema_init.py` MUST NOT appear anywhere in `scripts/code_budget_baseline.json`.
- Update `scripts/generate_arch_docs.py` (`_bucket_backend_path` and `_render_readme`) and regenerate `docs/architecture/`.

---

## 4. Verification & Acceptance Criteria

1. **New Test Suites:**
   - `backend/tests/test_code_budgets.py`:
     - Verifies file caps (`.py`/`.ts`/`.tsx` `800`), Python function caps (`150` including decorator lines and nested functions), CSS caps (`1,200` across `frontend/src/**/*.css`), test-path exclusions, catalog exemptions (skipping both file & function checks) and missing-exempt detection, regrowth failure, `--ratchet` downward tightening + refusal to rewrite on violations, and `--strict-ratchet`.
     - Verifies `scripts/check_code_budgets.py` itself passes `<= 800 LOC` / `<= 150 LOC` per function.
   - `backend/tests/test_sqlite_migrations.py`:
     - Verifies fresh DB creation & `"0000_legacy_baseline"` stamping in `schema_migrations`, idempotent repeated `init_db()`, ordered execution of `0001+` migrations, exactly-once execution, duplicate-version rejection, rollback-on-failure leaving `schema_migrations` unstamped, and `transactional=False` migration execution.
     - Verifies legacy pre-DDL + downgrade-and-reinit parity, all 6 owner/seed/persona indexes exist on fresh & migrated DBs, Turn 0 unvisited-room `visited_location_ids_json` snapshots are NOT overwritten on repeat `init_db()`, and `sources_to_unlink` files are preserved if DB commit fails during media migration.
2. **Full Repo Verification Suite:**
   - `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py`
   - `cd backend && .venv/bin/tach check`
   - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
   - `backend/.venv/bin/python scripts/check_code_budgets.py --check` (and `--strict-ratchet`, confirming zero `schema_init` entries in `scripts/code_budget_baseline.json`)
   - `backend/.venv/bin/pytest backend/tests`
   - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
