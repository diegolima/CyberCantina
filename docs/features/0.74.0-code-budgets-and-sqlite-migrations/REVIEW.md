---
feature: code-budgets-and-sqlite-migrations
epic: codebase-modularization-and-budgets
github_issue: 5
target_version: 0.74.0
document_type: review
status: completed
last_updated: 2026-12-03
---

# Pre-Implementation Review — Code-Size Budget Ratchet & SQLite Migration Registry

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#5](https://github.com/diegolima/CyberCantina/issues/5)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Legacy Downgrade-and-Reinit Tests Break If Phase B Only Runs Once
- **Trap:** Existing tests (`backend/tests/test_parties.py:303-333`, `backend/tests/test_followup_batchA_care_index.py:459-470`, `test_location_containers.py`) intentionally run `repo.init_db()`, manually drop an index or rebuild a table without a newer column (`parties_json`, `idx_vector_entries_source_char`), and call `repo.init_db()` a second time expecting the column/index to be repaired. If Phase B's column/index reconciler were gated behind `"0000_legacy_baseline" not in schema_migrations`, those tests would fail on the second `init_db()` call!
- **Mitigation:** Keep Phase A (`legacy_pre_ddl.py`) and Phase B (`legacy_columns.py`, `legacy_lore.py`, `legacy_edges.py`, `legacy_media.py`, `legacy_backfills.py`) idempotent on every `init_db()` call, while stamping `"0000_legacy_baseline"` and executing `0001+` versioned migrations once in Phase C (`registry.py`).

### 2. Column-Addition-Gated Backfills & `character_bio` Ordering
- **Trap A (`visited_location_ids_json` / `visited_container_ids_json`):** In `schema_init.py:1145-1233`, the backfills that mark all branch locations/containers as visited are gated strictly on `"visited_location_ids_json" not in ws_cols` and `"visited_container_ids_json" not in ws_cols`. Running them unconditionally on every `init_db()` would silently mark off-screen Turn 0 locations as visited!
- **Trap B (`character_bio` vs. blank-character synthesis):** `schema_init.py:1104-1106` copies `physical_appearance -> character_bio` *before* `schema_init.py:1672-1687` synthesizes placeholder bios for characters missing both. Reversing that order would overwrite real `physical_appearance` text with generic boilerplate!
- **Mitigation:** Have `legacy_columns.reconcile_baseline_columns_and_indexes(conn)` return `added_columns: dict[str, set[str]]` and pass it into `legacy_backfills.run_legacy_row_backfills(...)` so `visited_*` backfills run ONLY when newly added, and execute `character_bio = physical_appearance` before blank-character synthesis.

### 3. Pre-DDL vs. Post-DDL Ordering & Phase B Internal Dependencies
- **Trap A (Pre-DDL):** `schema.sql` contains `CREATE INDEX IF NOT EXISTS` statements referencing columns (`location_nodes.container_id`, `vector_entries.source_type/character_id`, `campaigns.persona_id`, `lore_nodes` columns) that may be absent in older production DBs. Running `conn.executescript(schema.sql)` first raises `sqlite3.OperationalError: no such column`.
- **Trap B (Phase B Edge & Media Sequence):** `location_edges` needs `compass_direction` and `superseded_at_turn_id` added *before* `migrate_location_edges_to_distance_meters` / `migrate_location_edges_to_first_class_links` copy those columns, while `distance_mode` and `is_vertical` must be ensured *after* those rebuilds (`schema_init.py:1443-1454`), followed by `backfill_edge_compass_directions`. Meanwhile, 6 indexes (`idx_worlds_owner`, `idx_worlds_owner_seed`, `idx_characters_owner`, `idx_characters_owner_seed`, `idx_campaigns_owner`, `idx_campaigns_persona`) exist in `schema_init.py` and NOT in `schema.sql`. Conversely, 11 `CREATE TABLE IF NOT EXISTS` statements in `schema_init.py` are redundant duplicates of `schema.sql`.
- **Mitigation:** Run `legacy_pre_ddl.py` strictly before `schema.sql`; in Phase B run `schema.sql` → `legacy_columns` (column patches + the 6 owner/seed/persona `LEGACY_INDEX_SQL`, dropping redundant `CREATE TABLE IF NOT EXISTS` duplicates) → `legacy_edges` (distance meters → first-class links → post-rebuild `distance_mode`/`is_vertical` check → compass backfill) → `legacy_backfills` → `conn.commit()` → `legacy_media` (including post-rebuild `is_character_starting_location` check) → Phase C.

### 4. `PersonasMixin._ensure_default_persona_for_user_conn` Cross-Mixin Coupling
- **Trap:** `schema_init.py:810` calls `self._ensure_default_persona_for_user_conn(conn, uid)` (defined on `PersonasMixin` in `backend/app/db/repos/personas.py:172`). Importing `PersonasMixin` inside `backend/app/db/migrations/` would create a circular import (`repos -> migrations -> repos.personas`).
- **Mitigation:** Pass `ensure_default_persona=self._ensure_default_persona_for_user_conn` as a callback into `legacy_backfills.run_legacy_row_backfills(...)` from `SchemaInitMixin.init_db()`, keeping `backend/app/db/migrations/` decoupled from `repos/personas.py`.

### 5. `PRAGMA foreign_keys = OFF/ON`, `BEGIN IMMEDIATE`, `isolation_level=""` & Rollback Atomicity
- **Trap:** In Python's `sqlite3` (default `isolation_level=""`), `PRAGMA foreign_keys = OFF` is silently ignored inside an active transaction unless `conn.commit()` runs first, whereas DDL inside a `BEGIN IMMEDIATE` block can auto-commit depending on driver/pragma transitions. Conversely, normal `0001+` migrations want atomic rollback so a failing migration never leaves a partial change or stamps `schema_migrations`.
- **Mitigation:**
  - Preserve `conn.commit()` → `PRAGMA foreign_keys = OFF;` → `BEGIN IMMEDIATE;` → `try ... except: rollback; raise` → `finally: PRAGMA foreign_keys = ON;` + `PRAGMA foreign_key_check` in `legacy_lore.py`, `legacy_edges.py`, and `legacy_media.py`.
  - Add `transactional: bool = True` to `MigrationSpec`: `registry.py` wraps `transactional=True` migrations in `conn.commit()` → `BEGIN IMMEDIATE` → `up(ctx)` + `INSERT INTO schema_migrations` → `conn.commit()` (rolling back on error), while letting `transactional=False` table-rebuild migrations manage their own FK toggle and commit before stamping `schema_migrations`.

### 6. `self.media_dir`, `app.security.media_path` & Post-Commit `sources_to_unlink`
- **Trap:** `legacy_media.py` uses `self.media_dir` (`Path`) with `app.security.media_path` helpers (`safe_resolve_world_media_file_path`, `safe_resolve_asset_file_path`, `safe_resolve_media_file_path`, `safe_resolve_persona_media_file_path`). Falling back to global `settings.media_dir` breaks `tmp_path`-isolated tests, and unlinking legacy files before `conn.commit()` causes irreversible asset loss if SQLite fails to commit.
- **Mitigation:** Pass `MigrationContext(conn=conn, media_dir=Path(self.media_dir))` explicitly into `legacy_media.migrate_to_unified_media_assets(ctx)`, route all path lookups through those 4 `media_path` functions, and unlink `sources_to_unlink` strictly *after* `conn.commit()` succeeds.

### 7. `BUILTIN_PRESETS` Always-Sync Semantics
- **Trap:** `schema_init.py:1003-1023` updates built-in `prompt_presets` (`WHERE id = ? AND is_builtin = 1`) on every boot whenever built-in prompt templates change in `app/prompts/defaults.py`. Treating it as a one-shot migration would freeze built-in presets at first boot.
- **Mitigation:** Keep `sync_builtin_prompt_presets(conn)` in `legacy_backfills.py` called during Phase B on every `init_db()`.

### 8. Budget Gate Precision: Parallel Churn, Key Stability, `--ratchet` Guard & Arch Docs
- **Trap A (Parallel baseline churn):** Failing `--check` whenever a legacy file shrinks causes merge conflicts on `scripts/code_budget_baseline.json` across unrelated PRs. Conversely, letting `--ratchet` rewrite the baseline while violations exist would accidentally normalize regressions.
- **Trap B (Line-number keys & exemption consistency):** Keying Python functions by line number breaks on unrelated edits; leaving `exempt_files` subject to function-LOC checks would fail `defaults.py`/`seed.py`; scanning only `styles/**/*.css` misses `frontend/src/styles.css`.
- **Trap C (Arch docs & self-compliance):** `scripts/generate_arch_docs.py` buckets `app.db.repos` explicitly and renders `docs/architecture/README.md`, while `scripts/check_code_budgets.py` is added to `ruff check` in CI.
- **Mitigation:**
  - `--check` fails only on regrowth, new non-exempt violations, or missing `exempt_files` paths (emitting a non-fatal notice on shrunk entries); `--strict-ratchet` fails on loose baseline entries; `--ratchet` refuses to write (exit non-zero) if any violation/regrowth exists.
  - Scan `frontend/src/**/*.css` for CSS (`1,200`), skip both file and function checks for `exempt_files`, key functions by `rel_path::qualname` using `decorator_list[0].lineno..end_lineno`, update `_bucket_backend_path` and `_render_readme` in `scripts/generate_arch_docs.py`, and generate `code_budget_baseline.json` *after* `schema_init.py` is decomposed so `schema_init.py` and `migrations/` have zero baseline entries.
