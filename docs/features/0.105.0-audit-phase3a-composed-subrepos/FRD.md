---
feature: audit-phase3a-composed-subrepos
target_version: 0.105.0
epic: engineering-hardening-and-guardrails
github_issue: 20
document_type: frd
status: completed
last_updated: 2026-12-09
---

# Feature Requirements Document (FRD)
## Phase 3A: `CantinaRepository` Composed Domain Sub-Repositories (`F5`)

**Status:** Completed (`0.105.0`)  
**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#20](https://github.com/diegolima/CyberCantina/issues/20)

---

## 1. Problem Statement

`CantinaRepository` (`backend/app/db/repository.py`) currently composes data access via `38` direct inheritance bases (`36` domain mixins + `SchemaInitMixin` + `RepositoryBase`) plus `3` indirect nested bases (`CharacterVersionsMixin`, `WorldsSaveFromCampaignPreviewMixin`, `UserModelSettingsMixin` inherited by `AuthUsersMixin`) — `41` non-self, non-`object` classes in `__mro__` (`len(__mro__) == 43`):

1. **Unchecked Implicit MRO Coupling:** Every mixin issues implicit `self._connect()`, `self.media_dir`, or cross-mixin `self.<method>()` calls against `object` rather than explicit constructor dependencies. Running `pyright` in `standard` mode across the Wave 1 domain files (`provider_store.py` + `9` candidate mixins) currently reports **`106` type errors** (`Cannot access attribute "_connect"`, unknown cross-mixin attributes, and unannotated `row: object` row mappers). That MRO structure forced `app/db` to remain excluded from `[tool.pyright]` in Phase 2C (`0.103.0`).
2. **Duplicated Connection & Transaction Boilerplate:** Each mixin opens and closes SQLite connections inline (`conn = self._connect(); try: ... finally: conn.close()`), and atomic mutations repeat ad-hoc `BEGIN IMMEDIATE` + `commit()`/`rollback()` blocks.
3. **Duplicated Connection Setup in `ProviderStore`:** `ProviderStore` (`backend/app/db/provider_store.py`) already uses clean composition (`RepositoryBase.providers`), but defines its own `_connect()` without `WAL` / `synchronous=NORMAL` pragmas instead of sharing a single connection manager.
4. **Code-Budget Pressure:** `backend/app/db/repos/auth_users.py` currently sits at `802` LOC while inheriting `UserModelSettingsMixin` and repeating `conn = self._connect(); ... conn.close()` boilerplate in `delete_session` / `delete_all_user_sessions`.

---

## 2. Inherited Epic Contracts

From [engineering-hardening-and-guardrails.md](../../epics/engineering-hardening-and-guardrails.md):
- **Incremental Composition (No Big-Bang Rewrite):** Extract domain sub-repositories incrementally alongside `CantinaRepository` rather than rewriting all `38` mixins in one PR.
- **Facade & Monkeypatch Seam Integrity:** Preserve every `CantinaRepository.<method>`, `repo.<method>`, `repo._connect`, `CantinaRepository._connect`, `app.db.repository.embed_text`, `ProviderStore.<method>`, and exported constant/exception (`ChapterBoundaryConflictError`, `UNSET`, `utc_now_iso`, etc.) so all existing router, engine, and test `monkeypatch` suites pass without edits.
- **Code-Budget Clean-Caps Contract:** Keep every `.py` file `<= 800` LOC and every Python function `<= 150` LOC (or within baseline), remove any graduated baseline entry in the same PR (`scripts/check_code_budgets.py --check-clean-caps`), and run `generate_arch_docs.py --check`, `tach check`, `ruff check`, and `pyright`.

---

## 3. Requirements & Acceptance Criteria

### A. Shared `ConnectionManager` (`backend/app/db/connection.py`)
Create leaf module `backend/app/db/connection.py` (stdlib-only imports; zero `app.*` imports):
- Encapsulate `db_path: str`, optional `media_dir: str | None = None` (defaulting to `str(Path(db_path).resolve().parent / "data" / "media")`, constructor `ConnectionManager(db_path: str, media_dir: str | None = None, *, connect_fn: Callable[[], sqlite3.Connection] | None = None)`), and optional `connect_fn`.
- `open_raw_connection() -> sqlite3.Connection`: single source of truth configuring `sqlite3.connect(self.db_path, timeout=10.0)`, `sqlite3.Row`, `PRAGMA foreign_keys = ON;`, `PRAGMA journal_mode = WAL;`, `PRAGMA synchronous = NORMAL;`, and `PRAGMA busy_timeout = 5000;`.
- `connect() -> sqlite3.Connection`: invokes `self._connect_fn()` when supplied, otherwise `self.open_raw_connection()`.
- `@contextmanager def connection() -> Iterator[sqlite3.Connection]`: opens via `self.connect()` and guarantees `conn.close()` in `finally`.
- `@contextmanager def transaction(*, immediate: bool = False) -> Iterator[sqlite3.Connection]`: opens via `self.connect()`, executes `conn.execute("BEGIN IMMEDIATE")` when `immediate=True`, yields `conn`, commits on normal exit (`conn.commit()`), rolls back on any `BaseException` if `conn.in_transaction`, and closes in `finally`.
- `vacuum_and_checkpoint_wal() -> tuple[int, int]`: consolidates WAL checkpoint/VACUUM logic from `RepositoryBase` (`RepositoryBase.vacuum_and_checkpoint_wal()` delegates to `self.db.vacuum_and_checkpoint_wal()`).
- Wire `RepositoryBase.__init__` (`backend/app/db/repos/base.py`) to initialize `self.db = ConnectionManager(db_path=self.db_path, media_dir=self.media_dir, connect_fn=self._open_connection_via_facade)` where `_open_connection_via_facade()` calls `self._connect()`, and `RepositoryBase._connect()` delegates to `self.db.open_raw_connection()`.
- Unify `ProviderStore` (`backend/app/db/provider_store.py`) to accept optional keyword-only `db: ConnectionManager | None = None` (defaulting to `ConnectionManager(db_path=db_path)` for standalone callers) and delegate `_connect()` to `self.db.connect()`, with `RepositoryBase.providers` passing `db=self.db`.

### B. Wave 1 Composed Domain Sub-Repositories (`backend/app/db/subrepos/`)
Migrate `9` cohesive leaf and low-coupling domains out of `CantinaRepository.__mro__` into explicit constructor-injected sub-repositories under `backend/app/db/subrepos/` (eliminating `9` retired domain mixin classes from MRO — `8` direct bases on `CantinaRepository` plus nested `UserModelSettingsMixin` on `AuthUsersMixin` — changing direct bases `38 -> 31` including `ComposedRepoFacade` and non-self/non-`object` MRO classes `41 -> 33`, `len(__mro__): 43 -> 35`, covering `63` public methods + `_resolve_is_admin`):

1. `ChloromancerRepo` (`backend/app/db/subrepos/chloromancer.py`, `2` public methods) — `db: ConnectionManager` only.
2. `SystemPromptsRepo` (`backend/app/db/subrepos/system_prompts.py`, `6` public methods) — `db: ConnectionManager` only.
3. `UserModelSettingsRepo` (`backend/app/db/subrepos/user_model_settings.py`, `3` public methods) — `db: ConnectionManager` only. Decouple `AuthUsersMixin` (`backend/app/db/repos/auth_users.py:31`) from inheriting `UserModelSettingsMixin` (`-1` LOC) and convert `delete_session` / `delete_all_user_sessions` (`auth_users.py:783-802`) to `with self.db.transaction() as conn:` (`-6` LOC), dropping `auth_users.py` from `802` LOC to `795` LOC (`<= 800`) so it graduates cleanly off `scripts/code_budget_baseline.json`.
4. `NotesRepo` (`backend/app/db/subrepos/notes.py`, `5` public methods + `_row_to_user_note`) — `db: ConnectionManager` only.
5. `AdminMessagesRepo` (`backend/app/db/subrepos/admin_messages.py`, `9` public methods) — `db: ConnectionManager` only.
6. `GmChatRepo` (`backend/app/db/subrepos/gm_chat.py`, `9` public methods) — `db: ConnectionManager` only.
7. `ThemesRepo` (`backend/app/db/subrepos/themes.py`, `11` public methods) — receives `db: ConnectionManager` + `unlink_asset_file: Callable[[sqlite3.Row | dict[str, Any]], None]`; preserves `_cleanup_unreferenced_theme_assets_conn(conn, owner_id, asset_ids)` and `count_theme_asset_references(owner_id, asset_id, conn=...)` so caller-owned `conn` is never committed/closed inside `*_conn` helpers, and keeps `_unlink_asset_file(...)` execution strictly post-commit outside `with self.db.transaction() as conn:`.
8. `PromptPresetsRepo` (`backend/app/db/subrepos/prompt_presets.py`, `8` public methods + `_resolve_is_admin`) — receives `db: ConnectionManager` + `typing.Protocol`/typed dynamic collaborator callbacks (`get_campaign`, `get_user_model_settings`, `list_system_prompt_overrides`) plus typed row helper parameter (`sqlite3.Row`) for `pyright` cleanliness.
9. `ChaptersRepo` (`backend/app/db/subrepos/chapters.py`, `10` public methods + `ChapterBoundaryConflictError`) — receives `db: ConnectionManager` + `typing.Protocol` dynamic collaborator callbacks supporting keyword arguments (`get_campaign`, `get_branch_turn_chain`, `get_campaign_state_bundle`), fixes `_row_to_chapter_base` / `_project_chapters_for_branch` (`CampaignChapterRecord` direct typed construction) and `_active_branch_turns_locked(...) -> tuple[CampaignRecord, list[TurnNodeRecord]]`, uses `with self.db.transaction(immediate=True):` across all `4` atomic chapter mutations (`create`, `update_boundary`, `split`, `merge`) while returning `get_campaign_state_bundle(...)` *after* the transaction block commits, and exposes `list_campaign_chapters_for_branch_conn(conn, campaign_id, branch_turns)` for shared `*_conn` transactions.

Cleanup & shims:
- Delete the `8` retired mixin modules from `backend/app/db/repos/` (`chloromancer.py`, `system_prompts.py`, `user_model_settings.py`, `notes.py`, `admin_messages.py`, `gm_chat.py`, `themes.py`, `prompt_presets.py`).
- Replace `backend/app/db/repos/chapters.py` with a minimal class-free compatibility shim defining `__all__ = ["ChapterBoundaryConflictError"]` and re-exporting `ChapterBoundaryConflictError` from `app.db.subrepos.chapters` (preserving imports in `turns/episodes_and_rollback.py`, `turns/subtree_delete.py`, and `tests/test_branch_graph_subtree_delete.py` while satisfying `ruff` `F401`).
- Preserve `app.db.repository.__all__` exports identically.

### C. Typed Forwarding Facade (`backend/app/db/subrepos/facade.py` & `backend/app/db/repository.py`)
- Create `ComposedRepoFacade` in `backend/app/db/subrepos/facade.py` declaring typed attributes for all `9` composed sub-repositories (`chloromancer`, `system_prompts`, `user_model_settings`, `notes`, `admin_messages`, `gm_chat`, `themes`, `prompt_presets`, `chapters`) and explicit typed forwarding `def` methods for all `63` public methods + `_resolve_is_admin` (`64` forwarders total; NO `__getattr__`).
- Keep `backend/app/db/subrepos/facade.py` comfortably under `800` LOC (targeting `<= 650` LOC via concise 120-char signatures, or split into helper forwarder modules if larger) and `backend/app/db/repository.py` `<= 220` LOC.
- `CantinaRepository` inherits `(ComposedRepoFacade, <28 remaining direct domain mixins>, SchemaInitMixin, RepositoryBase)` (`31` direct bases total), calls `super().__init__(db_path, media_dir=media_dir)` (initializing `self.db` on `RepositoryBase`), and wires all `9` sub-repo attributes on `self` using dynamic wrapper/lambda collaborators (`lambda cid, owner_id=None: self.get_campaign(cid, owner_id=owner_id)`, etc.) so runtime or test `monkeypatch` overrides on `CantinaRepository` / `repo` flow through to sub-repositories automatically.

### D. Static Typing (`pyright`) Expansion & Clean-Cap Graduation
- Expand `[tool.pyright] include` in `backend/pyproject.toml` to include `"app/db/connection.py"`, `"app/db/provider_store.py"`, and `"app/db/subrepos"`.
- Resolve all `pyright` diagnostics cleanly with `0 errors, 0 warnings, 0 informations` and zero blanket `# type: ignore`.
- Remove graduated `"backend/app/db/repos/auth_users.py"` from `scripts/code_budget_baseline.json` (scoped change only — do not run global `--ratchet`).
- Update the canonical subpackage table row in `scripts/generate_arch_docs.py` (`backend/app/db/subrepos/` & `backend/app/db/repos/` -> `backend/app/db/repository.py`) and regenerate architecture docs (`scripts/generate_arch_docs.py` + `--check`).

### E. Regression & Contract Verification (`backend/tests/test_repository_composition.py`)
- `ConnectionManager` standalone tests: PRAGMAs (`journal_mode=wal`, `foreign_keys=1`, `synchronous=1`), `connection()` auto-close, `transaction(immediate=True/False)` commit and full rollback on exception, and multi-subrepo shared-`conn` `*_conn` atomicity.
- Standalone instantiation tests (without constructing `CantinaRepository`) for leaf sub-repos and callback-injected sub-repos.
- Structural & MRO tests: `CantinaRepository.__mro__` excludes all `9` retired domain mixin classes (`8` direct + nested `UserModelSettingsMixin`), contains zero duplicate bases, has zero method-name collisions across `app/db/repos/` and `ComposedRepoFacade`, and exposes every public method across all `9` sub-repos with matching callability.
- Monkeypatch seam tests: `monkeypatch.setattr(repo, "_connect", ...)` and `monkeypatch.setattr(CantinaRepository, "_connect", ...)` intercept SQLite connections inside composed sub-repos AND `repo.providers`; class-level `monkeypatch.setattr(CantinaRepository, ...)` works on forwarded methods (`reorder_admin_messages`, `update_user_theme`, `update_prompt_preset`); and `monkeypatch.setattr(repo, "get_campaign", ...)` / `monkeypatch.setattr(repo, "get_user_model_settings", ...)` propagates dynamically to `ChaptersRepo` and `PromptPresetsRepo`.

---

## 4. Non-Goals

- **No Wave 2+ Mixin Migration in Phase 3A:** `campaigns`, `characters`, `character_versions`, `personas`, `media_assets`, `worlds/*`, `turns/*`, `world_locations`, and `campaign_spatial/*` remain mixins in this increment (future increments follow the playbook in `ARCHITECTURE.md`).
- **No Schema or REST API Changes:** Zero SQLite DDL, `.zcc`, SSE, or REST response changes.
- **No Frontend Changes:** Zero changes to `frontend/`.
