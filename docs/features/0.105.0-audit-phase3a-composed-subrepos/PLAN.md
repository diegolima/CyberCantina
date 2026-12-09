---
feature: audit-phase3a-composed-subrepos
target_version: 0.105.0
epic: engineering-hardening-and-guardrails
github_issue: 20
document_type: plan
status: completed
last_updated: 2026-12-09
---

# Implementation Plan
## Phase 3A: `CantinaRepository` Composed Domain Sub-Repositories (`F5`)

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#20](https://github.com/diegolima/CyberCantina/issues/20)

---

## Stage 0: Worktree & Feature Package Gate
- [x] Create isolated worktree `.worktrees/audit-phase3a-composed-subrepos` (`feat/audit-phase3a-composed-subrepos`).
- [x] Author `FRD.md`, `REVIEW.md`, `PLAN.md`, and `ARCHITECTURE.md`.
- [x] **STOP:** Obtain explicit user approval before modifying production code.

---

## Stage 1: Shared `ConnectionManager` & `ProviderStore` / `RepositoryBase` Wiring
- [x] Create `backend/app/db/connection.py` (stdlib-only imports) implementing `ConnectionManager`:
  - Signature: `ConnectionManager(db_path: str, media_dir: str | None = None, *, connect_fn: Callable[[], sqlite3.Connection] | None = None)` with `self.media_dir = media_dir or str(Path(db_path).resolve().parent / "data" / "media")` so standalone callers (`ProviderStore(db_path)`) omit `media_dir` cleanly.
  - Implements `open_raw_connection()`, `connect()`, `@contextmanager def connection()`, `@contextmanager def transaction(*, immediate: bool = False)` (rolling back iff `conn.in_transaction` on `BaseException`, closing in `finally`), and `vacuum_and_checkpoint_wal() -> tuple[int, int]`.
- [x] Update `RepositoryBase` (`backend/app/db/repos/base.py`):
  - Add helper `_open_connection_via_facade(self) -> sqlite3.Connection` calling `self._connect()` so monkeypatches on `repo._connect` or `CantinaRepository._connect` stay live (Trap 1).
  - Construct `self.db = ConnectionManager(db_path=self.db_path, media_dir=self.media_dir, connect_fn=self._open_connection_via_facade)` in `__init__`.
  - Delegate `RepositoryBase._connect()` -> `self.db.open_raw_connection()` and `RepositoryBase.vacuum_and_checkpoint_wal()` -> `self.db.vacuum_and_checkpoint_wal()`.
  - Update `RepositoryBase.providers` property to return `ProviderStore(self.db_path, db=self.db)`.
- [x] Update `ProviderStore` (`backend/app/db/provider_store.py`):
  - Add optional keyword-only `db: ConnectionManager | None = None` to `__init__` (`self.db = db if db is not None else ConnectionManager(db_path=db_path)`), preserving standalone `ProviderStore(db_path)` calls and `ProviderStore` class monkeypatches (Trap 6).
  - Delegate `ProviderStore._connect()` -> `self.db.connect()`.

---

## Stage 2: Migrate Wave 1 Leaf Sub-Repositories (`6` Pure-`db` Domains)
Migrate zero-collaborator domains into `backend/app/db/subrepos/` using `self.db.connection()` / `self.db.transaction()` and typed `sqlite3.Row` helpers:
- [x] `backend/app/db/subrepos/chloromancer.py` -> `ChloromancerRepo` (`2` public methods).
- [x] `backend/app/db/subrepos/system_prompts.py` -> `SystemPromptsRepo` (`6` public methods).
- [x] `backend/app/db/subrepos/user_model_settings.py` -> `UserModelSettingsRepo` (`3` public methods). *(Keep `AuthUsersMixin` inheriting `UserModelSettingsMixin` until Stage 3 swaps `CantinaRepository` onto `ComposedRepoFacade` atomically.)*
- [x] `backend/app/db/subrepos/notes.py` -> `NotesRepo` (`5` public methods + `_row_to_user_note`).
- [x] `backend/app/db/subrepos/admin_messages.py` -> `AdminMessagesRepo` (`9` public methods).
- [x] `backend/app/db/subrepos/gm_chat.py` -> `GmChatRepo` (`9` public methods).

---

## Stage 3: Migrate Collaborator-Injected Sub-Repos, Typed Facade & Retire Wave 1 Mixins
- [x] Create `backend/app/db/subrepos/themes.py` -> `ThemesRepo` (`11` public methods):
  - Accepts `db: ConnectionManager` + `unlink_asset_file: Callable[[sqlite3.Row | dict[str, Any]], None]`.
  - Preserves optional-`conn` and `*_conn` (`_cleanup_unreferenced_theme_assets_conn(conn, owner_id, asset_ids)`) borrow semantics without closing caller connections (Trap 8), and runs all `self._unlink_asset_file(...)` loops strictly *after* exiting `with self.db.transaction() as conn:` (Trap 5).
- [x] Create `backend/app/db/subrepos/prompt_presets.py` -> `PromptPresetsRepo` (`8` public methods + `_resolve_is_admin`):
  - Accepts `db: ConnectionManager` + `typing.Protocol` / typed dynamic callbacks (`get_campaign`, `get_user_model_settings`, `list_system_prompt_overrides`) (Trap 1).
  - Fix `_row_to_preset_record(row: sqlite3.Row, ...)` typing (`prompt_presets.py:51`, Trap 7).
- [x] Create `backend/app/db/subrepos/chapters.py` -> `ChaptersRepo` (`10` public methods + `ChapterBoundaryConflictError`):
  - Accepts `db: ConnectionManager` + `typing.Protocol` dynamic callbacks supporting keyword arguments (`get_campaign`, `get_branch_turn_chain`, `get_campaign_state_bundle`) (Traps 1 & 7).
  - Fix `_row_to_chapter_base` / `_project_chapters_for_branch` (`CampaignChapterRecord` direct typed construction eliminating the `16` `reportArgumentType` errors) and type `_active_branch_turns_locked(...) -> tuple[CampaignRecord, list[TurnNodeRecord]]` (`chapters.py:25-106`, Trap 7).
  - Exposes `list_campaign_chapters_for_branch_conn(conn, campaign_id, branch_turns)` cleanly without closing caller `conn` (Trap 8).
  - Uses `with self.db.transaction(immediate=True):` across `create_campaign_chapter`, `update_campaign_chapter_boundary`, `split_campaign_chapter`, and `merge_campaign_chapters`, keeping post-mutation `get_campaign_state_bundle(...)` calls strictly *outside* the transaction context (Trap 5).
- [x] Create `backend/app/db/subrepos/__init__.py` exporting `ComposedRepoFacade` and all `9` sub-repo classes + `ChapterBoundaryConflictError`.
- [x] Create `backend/app/db/subrepos/facade.py` (`<= 650` LOC target, `< 800` LOC hard cap; split into domain forwarder helper modules if signatures exceed ~`650` LOC):
  - `ComposedRepoFacade` declares typed attributes for all `9` sub-repos and explicit typed forwarding `def` methods for all `63` public methods + `_resolve_is_admin` (`64` total; NO `__getattr__`, Traps 2 & 3).
- [x] Update `backend/app/db/repository.py` (`<= 220` LOC):
  - `CantinaRepository` inherits `(ComposedRepoFacade, <28 remaining direct domain mixins>, SchemaInitMixin, RepositoryBase)` (`31` direct bases total).
  - `CantinaRepository.__init__` calls `super().__init__(db_path, media_dir=media_dir)` and initializes the `9` sub-repo attributes with dynamic lambda collaborators referencing `self`.
  - Preserve all `__all__` exports identically.
- [x] Retire Wave 1 mixins atomically with `CantinaRepository` facade wiring:
  - Update `backend/app/db/repos/auth_users.py`: remove `from app.db.repos.user_model_settings import UserModelSettingsMixin` (`-1` LOC), drop `(UserModelSettingsMixin)` inheritance on `AuthUsersMixin`, and convert `delete_session` / `delete_all_user_sessions` (`auth_users.py:783-802`) to `with self.db.transaction() as conn:` (`-6` LOC -> `795` LOC `<= 800`, Trap 7).
  - Delete the `8` retired files from `backend/app/db/repos/` (`chloromancer.py`, `system_prompts.py`, `user_model_settings.py`, `notes.py`, `admin_messages.py`, `gm_chat.py`, `themes.py`, `prompt_presets.py`).
  - Replace `backend/app/db/repos/chapters.py` with a minimal class-free compatibility shim defining `__all__ = ["ChapterBoundaryConflictError"]` and re-exporting `ChapterBoundaryConflictError` from `app.db.subrepos.chapters` (`ruff` `F401`-clean, Traps 3 & 4).
  - Update `backend/app/db/repos/__init__.py` to drop the `8` retired top-level mixin exports (`AdminMessagesMixin`, `ChaptersMixin`, `ChloromancerMixin`, `GmChatMixin`, `NotesMixin`, `PromptPresetsMixin`, `SystemPromptsMixin`, `ThemesMixin`) while continuing to re-export `ChapterBoundaryConflictError`.
- [x] Check if `tests/test_repo_mixins_and_schemas_decomposition.py` references any retired mixin names; update only if directly asserted there (grounded check before editing: currently `test_repo_mixins_and_schemas_decomposition.py` checks only the `18` focused mixins from `worlds`/`turns`/`campaign_spatial`/`campaign_lore_items`).

---

## Stage 4: Expand Static Typing (`pyright`), Graduate Budget Entry & Regenerate Arch Docs
- [x] Update `backend/pyproject.toml` `[tool.pyright] include` to add `"app/db/connection.py"`, `"app/db/provider_store.py"`, and `"app/db/subrepos"`.
- [x] Run `.venv/bin/pyright --pythonpath .venv/bin/python` and fix all remaining diagnostics in those files cleanly (`0 errors, 0 warnings, 0 informations`, zero blanket `# type: ignore`).
- [x] Update `scripts/code_budget_baseline.json` to remove graduated `"backend/app/db/repos/auth_users.py"` ONLY (no global `--ratchet`; Trap 7).
- [x] Update `scripts/generate_arch_docs.py:239` canonical subpackage table row to ``| `backend/app/db/subrepos/` & `backend/app/db/repos/` | `backend/app/db/repository.py` |`` and run `backend/.venv/bin/python scripts/generate_arch_docs.py` so `docs/architecture/` reflects `app/db/connection.py` and `app/db/subrepos/*`.

---

## Stage 5: Regression & Contract Tests (`backend/tests/test_repository_composition.py`)
- [x] Add `backend/tests/test_repository_composition.py` testing:
  1. `ConnectionManager` PRAGMAs (`WAL`, `foreign_keys`, `synchronous`), `connection()` close guarantee, `transaction(immediate=True/False)` commit and exception rollback (zero partial rows).
  2. Standalone instantiation and round-trip CRUD on composed sub-repositories without instantiating `CantinaRepository` (covering leaf sub-repos and injected-callback sub-repos).
  3. Multi-operation `*_conn` transaction atomicity (`with db.transaction(immediate=True) as conn:` combining operations and verifying atomic rollback on exception).
  4. `CantinaRepository.__mro__` excludes all `9` retired domain mixin classes (`8` direct + nested `UserModelSettingsMixin`), contains zero duplicate bases, has zero method-name collisions across `app/db/repos/` + `ComposedRepoFacade`, and exposes every public sub-repo method + `_resolve_is_admin`.
  5. Monkeypatch seam integrity: instance & class `_connect` patches propagate through `ConnectionManager` to composed sub-repos AND `repo.providers`; class-level `CantinaRepository` patches (`reorder_admin_messages`, `update_user_theme`, `update_prompt_preset`) and dynamic collaborator patches (`get_campaign`, `get_user_model_settings`) propagate accurately.

---

## Stage 6: Verification
Run full required verification inside `.worktrees/audit-phase3a-composed-subrepos`:
- [x] `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py`
- [x] `cd backend && .venv/bin/pyright --pythonpath .venv/bin/python`
- [x] `cd backend && .venv/bin/tach check`
- [x] `backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps`
- [x] `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] `backend/.venv/bin/pytest backend/tests`

---

## Planned Merge-Time Wiki & Epic Updates
*(Defer until merge per CyberCantina worktree hygiene.)*
- `../cybercantina-wiki/Developer-Guide-and-Roadmap.md`: update `backend/app/db/` line in Section 1 repository tree to mention `connection.py` and `subrepos/` (composed domain sub-repositories).
- `docs/epics/engineering-hardening-and-guardrails.md`: mark `#6` (`Phase 3A`) `completed` and link the assigned `<semver>-audit-phase3a-composed-subrepos` directory.
- No end-user UI/gameplay mechanics changed; no other wiki pages or `mechanicsCatalog.ts` updates required.
