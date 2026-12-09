---
feature: audit-phase3a-composed-subrepos
target_version: 0.105.0
epic: engineering-hardening-and-guardrails
github_issue: 20
document_type: architecture
status: completed
last_updated: 2026-12-09
---

# Architecture Reference
## Phase 3A: Composed Domain Sub-Repositories & `ConnectionManager`

---

## 1. Component Topology

```mermaid
flowchart TD
    Repo["CantinaRepository"] --> Facade["ComposedRepoFacade (typed forwarders)"]
    Repo --> Mixins["Remaining 29 Mixins + RepositoryBase (28 Domain + SchemaInit)"]
    Repo --> CM["ConnectionManager (app/db/connection.py)"]
    Mixins --> CM

    Facade --> CM
    Repo --> Providers["ProviderStore (repo.providers)"]
    Providers --> CM

    subgraph SubRepos["app/db/subrepos/ (Wave 1)"]
        Leaf["6 Leaf Sub-Repos (Chloromancer, SystemPrompts, UserModelSettings, Notes, AdminMessages, GmChat)"]
        Collab["3 Collaborator Sub-Repos (Themes, PromptPresets, Chapters)"]
    end

    Facade --> Leaf
    Facade --> Collab
    Leaf --> CM
    Collab --> CM
    Collab -. "dynamic self.<method> lambdas" .-> Repo
```

---

## 2. Core Contracts

### `ConnectionManager` Unit-of-Work
- Owns `db_path`, `media_dir`, and optional dynamic `connect_fn`.
- Normal reads/writes open a single connection via `with self.db.connection() as conn:`.
- Multi-statement atomic mutations use `with self.db.transaction(immediate=True) as conn:`, executing `BEGIN IMMEDIATE`, committing on exit, and rolling back (`if conn.in_transaction`) on any `BaseException`.
- Post-commit read hydration (`ChaptersRepo` -> `get_campaign_state_bundle`) always executes **after** exiting the `with self.db.transaction(...)` block so SQLite write locks are released cleanly first.

### Dynamic Collaborator Binding (Monkeypatch Seam Contract)
- Sub-repositories never capture bound methods from `CantinaRepository` (`self.get_campaign` freezes `monkeypatch.setattr(repo, "get_campaign", ...)`).
- Instead, `RepositoryBase` binds `connect_fn=self._open_connection_via_facade` (delegating to `self._connect()`) and `CantinaRepository.__init__` passes thin lambda delegates (`lambda cid, owner_id=None: self.get_campaign(cid, owner_id=owner_id)`), keeping both instance-level and class-level `monkeypatch` patches active across composition boundaries.

### `*_conn` Transaction Borrow Invariant
- Methods accepting an explicit `conn: sqlite3.Connection` (e.g., `ChaptersRepo.list_campaign_chapters_for_branch_conn`, `ThemesRepo.count_theme_asset_references(..., conn=conn)`, `ThemesRepo._cleanup_unreferenced_theme_assets_conn`) **borrow** the caller's connection and never commit or close it.
- Multi-subrepo atomic operations can compose `*_conn` calls inside a single `with db.transaction(immediate=True) as conn:` scope.

---

## 3. Wave 2+ Incremental Migration Playbook

Future increments decomposing the remaining `28` MRO mixins should preserve this exact pattern:
1. **Extract zero-external-dep `*_conn` helpers** first where atomic cross-domain transactions span multiple tables (e.g., `MediaAssetsRepo`, `AuthUsersRepo` decoupling `personas` callbacks, `CampaignLoreRepo`, `TurnsRepo`).
2. **Place each extracted class under `backend/app/db/subrepos/`**, wire explicit typed forwarding methods on `ComposedRepoFacade` (or domain-grouped facade mixins once `facade.py` exceeds ~`650` LOC), and remove the retired mixin class from `CantinaRepository`'s MRO.
3. **Add each migrated file/package directly to `[tool.pyright] include`** in `backend/pyproject.toml` until `app/db` reaches 100% `standard`-mode static type coverage (remaining `31` direct bases = `ComposedRepoFacade` + `28` domain mixins + `SchemaInitMixin` + `RepositoryBase`, plus `2` indirect nested bases -> `33` non-self/non-`object` MRO classes).
