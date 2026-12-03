---
feature: code-budgets-and-sqlite-migrations
epic: codebase-modularization-and-budgets
github_issue: 5
target_version: 0.74.0
document_type: plan
status: completed
last_updated: 2026-12-03
---

# Implementation Plan — Code-Size Budget Ratchet & SQLite Migration Registry

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#5](https://github.com/diegolima/CyberCantina/issues/5)

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/code-budgets-and-sqlite-migrations` (`feat/code-budgets-and-sqlite-migrations`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

## Stage 1: SQLite Migration Registry & `schema_init.py` Decomposition
- [x] Update `backend/app/db/schema.sql`:
  - Add `CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL);`
- [x] Create `backend/app/db/migrations/` package (all files `<= 800 LOC`, all Python functions `<= 150 LOC`, zero upward imports into `app.db.repos.personas`):
  - `backend/app/db/migrations/__init__.py`
  - `backend/app/db/migrations/registry.py`: `MigrationContext(conn, media_dir)`, `MigrationSpec(version, name, up, transactional=True)`, `discover_migrations()`, `ensure_schema_migrations_table`, `stamp_baseline_if_missing`, and `apply_pending_migrations` (`BEGIN IMMEDIATE` + rollback-on-error for `transactional=True`; self-managed FK-toggle commit before stamp for `transactional=False`)
  - `backend/app/db/migrations/versions/__init__.py`: numbered migration guide & template (`m0001_<slug>.py`)
  - `backend/app/db/migrations/legacy_pre_ddl.py`: pre-`schema.sql` table/column/index upgrades (`location_containers`, `location_nodes.container_id`/`is_entry_exit`, `legacy_lore`, `vector_entries`, `campaigns.persona_*`, `users.last_*`/`active_theme_id`)
  - `backend/app/db/migrations/legacy_lore.py`: extracted `_migrate_lore_schema_and_legacy_rows` split into `<= 150 LOC` helpers with `PRAGMA foreign_keys = OFF/ON` guard
  - `backend/app/db/migrations/legacy_columns.py`: declarative `LEGACY_COLUMN_PATCHES` + 6 `LEGACY_INDEX_SQL` (`idx_worlds_owner`, `idx_worlds_owner_seed`, `idx_characters_owner`, `idx_characters_owner_seed`, `idx_campaigns_owner`, `idx_campaigns_persona`; omitting redundant `CREATE TABLE IF NOT EXISTS` duplicates already in `schema.sql`), returning `added_columns: dict[str, set[str]]` from `reconcile_baseline_columns_and_indexes(conn)`
  - `backend/app/db/migrations/legacy_edges.py`: explicit ordering (`migrate_location_edges_to_distance_meters` -> `migrate_location_edges_to_first_class_links` -> ensure post-rebuild `distance_mode` & `is_vertical` columns -> `backfill_edge_compass_directions`)
  - `backend/app/db/migrations/legacy_media.py`: unified `media_assets` & theme-scope migrations split into `<= 150 LOC` helpers, passing `ctx.media_dir` explicitly to `safe_resolve_world_media_file_path`, `safe_resolve_asset_file_path`, `safe_resolve_media_file_path`, and `safe_resolve_persona_media_file_path`, preserving post-rebuild `is_character_starting_location` check, and unlinking `sources_to_unlink` strictly **after** `conn.commit()`
  - `backend/app/db/migrations/legacy_backfills.py`: `added_columns`-gated `visited_location_ids_json` / `visited_container_ids_json` backfills, `character_bio = physical_appearance` copy before blank-character synthesis, `character_versions` v1 backfill, orphan persona purge & `ensure_default_persona(conn, uid)` callback injection, deduplicated `_split_worn_items` helper across `characters` & `character_states`, Kira Vance & blank character backfills, `campaign_characters` backfill, and always-sync `sync_builtin_prompt_presets`
- [x] Slim `backend/app/db/repos/schema_init.py` (`<= 120 LOC`) to `SchemaInitMixin.init_db(self) -> None` executing the exact 3-phase sequence: Phase A (`legacy_pre_ddl`) -> Phase B (`schema.sql` -> `legacy_columns` -> `legacy_edges` -> `legacy_backfills` -> `conn.commit()` -> `legacy_media`) -> Phase C (`stamp_baseline_if_missing` + `apply_pending_migrations`)
- [x] Add `backend/tests/test_sqlite_migrations.py` covering `schema_migrations` stamping, idempotent repeated `init_db()`, ordered `0001+` execution, `transactional=False` execution, duplicate-version rejection, rollback-on-failure, legacy downgrade-and-reinit parity, all 6 owner/seed/persona indexes, Turn 0 `visited_location_ids_json` preservation on repeat `init_db()`, and `sources_to_unlink` preservation if commit fails
- [x] Verify Stage 1:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`

## Stage 2: Ratcheted Code-Size Budget Gate & CI Integration
- [x] Create `scripts/check_code_budgets.py` (pure Python 3 stdlib, `<= 800 LOC` file, `<= 150 LOC` per function):
  - Enforce `800 LOC` per production `.py`/`.ts`/`.tsx` file, `150 LOC` per production Python function/method (decorator-aware AST spans, line-number-free `rel_path::qualname` keys), and `1,200 LOC` per production CSS file (`frontend/src/**/*.css`)
  - Auto-exclude test suites (`backend/tests/**`, `frontend/src/**/__tests__/**`, `frontend/src/test/**`, `frontend/src/**/*.test.{ts,tsx}`, `frontend/e2e/**`)
  - Enforce `"exempt_files"` existence & catalog exemptions (`defaults.py`, `seed.py`, `seed_updates.py`, `mechanicsCatalog.ts`, `mapIcons.ts`, `wizardPresets.ts`), skipping both file and Python function checks for exempt paths
  - Implement `--check`, `--strict-ratchet`, `--ratchet` (exiting non-zero and refusing to write if any violation/regrowth exists), and `--write-baseline` modes
- [x] Bootstrap `scripts/code_budget_baseline.json` via `--write-baseline` *after* Stage 1 lands (confirming zero `schema_init.py` or `migrations/` entries appear in the baseline)
- [x] Wire `../scripts/check_code_budgets.py` into `ruff check` and `python ../scripts/check_code_budgets.py --check` into `.github/workflows/ci.yml` (`backend` job)
- [x] Add `backend/tests/test_code_budgets.py` covering all budget rules, exemptions (both file & function), regrowth failures, `--ratchet` violation refusal & tightening, `--strict-ratchet`, and self-checking `scripts/check_code_budgets.py`
- [x] Verify Stage 2:
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
  - `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py`
  - `backend/.venv/bin/pytest backend/tests/test_code_budgets.py backend/tests/test_sqlite_migrations.py`

## Stage 3: Architecture Docs & Full Verification Gate
- [x] Update `scripts/generate_arch_docs.py` (`_bucket_backend_path` for `app.db.migrations` and `_render_readme` documenting `backend/app/db/migrations/` and `scripts/check_code_budgets.py --check`) and regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run full verification suite inside `.worktrees/code-budgets-and-sqlite-migrations`:
  - `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py`
  - `cd backend && .venv/bin/tach check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`

## Planned Wiki Updates (`../cybercantina-wiki`)
- **None required:** This increment introduces internal CI code-size guardrails and SQLite migration modularization with zero user-facing UI, API, gameplay, or deployment configuration changes.
