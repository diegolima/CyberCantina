---
feature: audit-phase3a-composed-subrepos
target_version: 0.105.0
epic: engineering-hardening-and-guardrails
github_issue: 20
document_type: review
status: completed
last_updated: 2026-12-09
---

# Pre-Implementation Adversarial Review
## Phase 3A: `CantinaRepository` Composed Domain Sub-Repositories (`F5`)

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#20](https://github.com/diegolima/CyberCantina/issues/20)

---

## 1. Traps, Edge Cases & Planned Mitigations

### Trap 1: Bound Collaborator Freezing Breaks Instance/Class Monkeypatches
- **Problem:** Passing bound methods (`connect_fn=self._connect`, `get_campaign=self.get_campaign`, `unlink_asset_file=self._unlink_asset_file`) directly into sub-repository `__init__` freezes the method binding at construction time. Subsequent `monkeypatch.setattr(repo, "_connect", ...)` or `monkeypatch.setattr(CantinaRepository, "get_campaign", ...)` (used in `tests/test_branch_graph_subtree_delete.py:755` and numerous `_connect` tests) would silently bypass the monkeypatch.
- **Mitigation:** Bind collaborator arguments dynamically in `RepositoryBase` / `CantinaRepository.__init__` via closures calling `self.<method>(...)` (`def _open_connection_via_facade(self) -> sqlite3.Connection: return self._connect()`, `get_campaign=lambda cid, owner_id=None: self.get_campaign(cid, owner_id=owner_id)`, `get_user_model_settings=lambda uid: self.get_user_model_settings(uid)`, `list_system_prompt_overrides=lambda: self.list_system_prompt_overrides()`, etc.) so runtime attribute lookup always traverses `self` and `CantinaRepository` MRO (wired into Stages 1, 3, and 5).

### Trap 2: `__getattr__` Breaks Class-Level `monkeypatch` and `pyright` Checking
- **Problem:** Delegating unknown attributes on `CantinaRepository` via `__getattr__` breaks `monkeypatch.setattr(CantinaRepository, "reorder_admin_messages", ...)` / `update_user_theme` / `update_prompt_preset` (explicitly tested in `tests/test_non_campaign_router_error_hygiene.py:302,312,432`), defeats IDE autocomplete, and blinds `pyright`.
- **Mitigation:** Implement explicit typed forwarding `def` methods for all `63` public methods plus `_resolve_is_admin` (`64` total) on `ComposedRepoFacade` (`backend/app/db/subrepos/facade.py`) — zero `__getattr__` magic anywhere in `app/db/` (wired into Stages 3 and 5).

### Trap 3: `repository.py` 800-LOC Cap & AST Method-Collision Scanner
- **Problem:** Measuring the `64` explicit typed forwarding signatures shows ~`485` signature lines (and ~`716` formatted LOC with vertical wrapping, already close to the `800`-LOC cap); putting them directly in `backend/app/db/repository.py` plus its imports/class header/remaining `30` direct bases would total ~`800+` LOC immediately. Separately, `tests/test_repo_mixins_and_schemas_decomposition.py:224-235` scans `backend/app/db/repos/**/*.py` via AST for top-level `ClassDef`s and fails if any non-`__init__` file shadows a method name.
- **Mitigation:** Place composed sub-repositories and `ComposedRepoFacade` in sibling package `backend/app/db/subrepos/`, format `facade.py` cleanly at `<= 650` LOC using 120-char single-line or compact signatures (splitting into domain-grouped forwarder bases if it ever approaches `700` LOC) while keeping `repository.py` ~`130–180` LOC; keep `backend/app/db/repos/chapters.py` as a class-free shim defining `__all__ = ["ChapterBoundaryConflictError"]` (preventing `ruff` `F401`); and verify non-collision across both `app/db/repos/` and `ComposedRepoFacade` in `tests/test_repository_composition.py` (wired into Stages 3 and 5).

### Trap 4: Hidden External Callers of `_resolve_is_admin` & `ChapterBoundaryConflictError`
- **Problem:** Naive "forward only non-underscore methods" filtering misses two existing repository contracts:
  1. `tests/test_prompt_governance.py:700-701` directly invokes `repo._resolve_is_admin("nonexistent_user_id", None)` and `repo._resolve_is_admin(None, None)`.
  2. `app/db/repos/turns/episodes_and_rollback.py:22`, `app/db/repos/turns/subtree_delete.py:11`, and `tests/test_branch_graph_subtree_delete.py:9` import `ChapterBoundaryConflictError` directly from `app.db.repos.chapters`.
- **Mitigation:** Include `PromptPresetsRepo._resolve_is_admin` explicitly in `ComposedRepoFacade` (or keep it forwarded under `PromptPresetsRepo._resolve_is_admin` -> `resolve_is_admin`), keep `backend/app/db/repos/chapters.py` exporting `ChapterBoundaryConflictError` (re-exported also via `app/db/subrepos/chapters.py`, `app/db/repos/__init__.py`, and `app/db/repository.py`), and verify `test_prompt_governance.py` and `test_branch_graph_subtree_delete.py` pass unchanged (wired into Stages 3 and 6).

### Trap 5: `BEGIN IMMEDIATE` Rollback Safety, Post-Commit Bundle Reads (`ChaptersRepo`), & Post-Commit Unlinks (`ThemesRepo`)
- **Problem:** In Python `sqlite3`, calling `conn.rollback()` outside a transaction or raising inside a manual `try`/`finally` without `if conn.in_transaction:` can mask the original exception or leave locks held. Conversely, reading `self.get_campaign_state_bundle(...)` *inside* `with self.db.transaction(immediate=True):` opens a second `self._connect()` connection while the first holds a RESERVED/EXCLUSIVE write lock! Notice in `backend/app/db/repos/chapters.py:303,428,496,568`, `get_campaign_state_bundle` runs *after* `conn.commit()` and `conn.close()` in `finally`. Similarly, `ThemesRepo` (`backend/app/db/repos/themes.py:381-386,421-426,481-486,525-530`) runs `self._unlink_asset_file(asset_row)` strictly *after* DB commit so failed transactions never orphan media files on disk.
- **Mitigation:** In `ConnectionManager.transaction(immediate=False)`, execute `BEGIN IMMEDIATE` when requested, commit on clean exit, rollback on `BaseException` only when `conn.in_transaction`, and close in `finally`; in `ChaptersRepo` (`create_campaign_chapter`, `update_campaign_chapter_boundary`, `split_campaign_chapter`, `merge_campaign_chapters`), execute `return self._get_campaign_state_bundle(...)` **after** the `with self.db.transaction(immediate=True):` block exits; and in `ThemesRepo`, execute all `self._unlink_asset_file(...)` loops **after** exiting `with self.db.transaction() as conn:` (wired into Stages 1, 3, and 5).

### Trap 6: `ProviderStore` Standalone Constructors & `tests/test_non_campaign_router_error_hygiene.py`
- **Problem:** Tests construct `ProviderStore(db_path)` directly (`test_turn_telemetry.py:658`, `test_model_routing.py:1347`, `test_nanogpt_provider.py:211`, `test_verbatim_turn_recall_and_ceilings.py:46`) and patch `ProviderStore` class methods directly (`test_providers_and_byop.py:449`, `test_non_campaign_router_error_hygiene.py:323,403`). Changing `ProviderStore.__init__` positional signature or routing `repo.providers` through a non-`ProviderStore` wrapper would break those callers.
- **Mitigation:** Keep `ProviderStore.__init__(self, db_path: str, secret_box: SecretBox | None = None, *, db: ConnectionManager | None = None)` backward-compatible, preserve `ProviderStore` inheritance-free class identity and all methods directly on `ProviderStore`, and pass `db=self.db` from `RepositoryBase.providers` (wired into Stages 1 and 5).

### Trap 7: Latent `pyright` Errors, `Protocol` Callbacks & `auth_users.py` Clean-Cap Graduation Math
- **Problem:**
  1. Checking the Wave 1 files under `pyright` today shows non-`_connect` typing bugs that will fail once `app/db/subrepos` and `app/db/provider_store.py` enter `[tool.pyright] include`: `prompt_presets.py:51` (`row: object` indexed as `row["prompts_json"]`), `chapters.py:25-75` (`_row_to_chapter_base(row: sqlite3.Row) -> dict[str, object]` unpacked via `CampaignChapterRecord(**base, ...)` producing `16` `reportArgumentType` errors), and `chapters.py:98` (`_active_branch_turns_locked` returning `tuple[object, ...]` instead of `tuple[CampaignRecord, list[TurnNodeRecord]]`). Furthermore, collaborator methods called with keyword arguments (`get_campaign(cid, owner_id=owner_id)`, `get_branch_turn_chain(leaf_id, campaign_id=cid)`, `get_campaign_state_bundle(cid, owner_id=owner_id)`) cannot be typed with `Callable[...]` in `pyright`.
  2. `backend/app/db/repos/auth_users.py` is currently `802` LOC (`code_budget_baseline.json`). Simply removing `from app.db.repos.user_model_settings import UserModelSettingsMixin` (`-1` LOC) and `(UserModelSettingsMixin)` (`0` LOC) leaves `auth_users.py` at **`801` LOC** — still over the `800`-LOC clean cap, so removing its baseline entry alone would fail `scripts/check_code_budgets.py --check-clean-caps`. Conversely, running global `--ratchet` could pull unrelated shrunk entries from other layers.
- **Mitigation:** Fix `row: sqlite3.Row`, build `CampaignChapterRecord` directly with explicit typed values in `chapters.py`, type `_active_branch_turns_locked` with `CampaignRecord`, type keyword-argument collaborator callbacks using `typing.Protocol` interfaces in `PromptPresetsRepo` and `ChaptersRepo`, pass `tach check` cleanly, also convert `delete_session` and `delete_all_user_sessions` (`auth_users.py:783-802`) to `with self.db.transaction() as conn:` (`-6` more LOC -> `795` LOC `<= 800`), and remove *only* `"backend/app/db/repos/auth_users.py"` from `scripts/code_budget_baseline.json` (wired into Stages 3, 4, and 6).

### Trap 8: Caller-Owned Connection Ownership (`*_conn` Helpers)
- **Problem:** Helpers accepting `conn: sqlite3.Connection` (`ThemesRepo.count_theme_asset_references(..., conn=conn)`, `ThemesRepo._cleanup_unreferenced_theme_assets_conn(...)`, `ChaptersRepo.list_campaign_chapters_for_branch_conn(conn, ...)`) must never commit or close a caller-supplied `conn`; otherwise a multi-step atomic transaction either commits prematurely mid-operation or fails with `ProgrammingError: Cannot operate on a closed database`.
- **Mitigation:** Enforce explicit `conn is not None` borrow semantics across every `*_conn` and optional-`conn` method, using `with self.db.connection() as own_conn:` only when `conn is None`, and verify shared-transaction rollback atomicity in `tests/test_repository_composition.py` (wired into Stages 3 and 5).
