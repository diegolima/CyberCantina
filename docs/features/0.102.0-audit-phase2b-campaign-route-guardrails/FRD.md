---
feature: audit-phase2b-campaign-route-guardrails
target_version: 0.102.0
epic: engineering-hardening-and-guardrails
github_issue: 17
document_type: frd
status: completed
last_updated: 2026-12-09
---

# Feature Requirements Document (FRD)
## Phase 2B: Campaign Route Guardrails & `AppDomainError` (`F3` Part 1)

**Status:** Completed (`0.102.0`)  
**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#17](https://github.com/diegolima/CyberCantina/issues/17)

---

## 1. Problem Statement

Across `backend/app/routers/campaign_routes/` (including `turn_exec/`), two systemic security and reliability gaps remain outside Phase 1's fixes on `turn_delete_routes.py` and `persona_routes.py`:
1. **Raw Exception Exposure (`detail=str(exc)` / `msg = str(exc)`):** There are `75` remaining `str(exc)` sites across campaign routers (`crud_and_state.py`: `17`, `spatial_routes.py`: `34`, `chapter_routes.py`: `22`, `turn_delete_routes.py`: `1`, `gm_routes.py`: `1`), plus a dead duplicate `except ValueError` block at `crud_and_state.py:1081–1084`. Returning raw `str(exc)` leaks internal Python/SQL details (`py/stack-trace-exposure`).
2. **Pre-Ownership Lock Allocation & Direct Gate Imports:** Across `crud_and_state.py`, `chapter_routes.py`, `gm_routes.py`, `spatial_routes.py`, `turn_streaming.py`, and `turn_exec/phase5_dispatch.py`, `25+` mutation/streaming paths acquire `campaign_turn_gate.lock_for(campaign_id)` **before** verifying campaign ownership (`owner_id`) and/or bypass facade attribute resolution, allowing unauthenticated/non-owner requests with arbitrary `campaign_id` values to allocate lock-table entries and serialize against or probe real campaigns.

---

## 2. Inherited Epic Contracts

From [engineering-hardening-and-guardrails.md](../../epics/engineering-hardening-and-guardrails.md):
- **Facade & Monkeypatch Seam Integrity:** Guard helpers (`require_owned_campaign`, `arequire_owned_campaign`, `campaign_turn_lock`, `owned_campaign_turn_lock`) must resolve `get_repo` and `campaign_turn_gate` through `_resolve_facade_attr` (`app.routers.campaigns`), never stale direct bindings.
- **Campaign Lock Ordering & Fresh Re-Read:** Every campaign mutation/streaming endpoint must verify campaign ownership **before** allocating or acquiring `campaign_turn_gate.lock_for(campaign_id)`. Once a lock is acquired, the campaign record must be freshly re-read **inside** the lock before mutating state so concurrent turns/deletes cannot leave callers with a stale `active_leaf_turn_id`.
- **Curated Domain Error Exposure (`AppDomainError`):** HTTP responses must never return raw `str(exc)`. Domain errors carry explicit `status_code` and curated `public_detail` strings while optional `internal_detail` stays server-side (logged via `sanitize_log_value`).
- **Modular Boundaries & Code Budgets:** Comply with `backend/tach.toml` (`tach check`), `ruff check`, `generate_arch_docs.py --check`, and `scripts/check_code_budgets.py --check-clean-caps` (zero net growth on grandfathered files and functions).

---

## 3. Requirements & Acceptance Criteria

### A. Leaf `AppDomainError` Hierarchy (`backend/app/errors.py`) & Global Handler (`backend/app/main.py`)
- Create zero-dependency leaf module `backend/app/errors.py` and register it in `backend/tach.toml` (`depends_on = []`), adding `"app.errors"` to `depends_on` of `app.db`, `app.routers`, and `app.main`.
- Define base exception `AppDomainError(Exception)` carrying:
  - `status_code: int`
  - `public_detail: str`
  - `code: str | None = None`
  - `internal_detail: str | None = None` (never serialized into HTTP responses)
- Define stdlib-compatible subclasses preserving existing `except ValueError / KeyError / PermissionError` catches:
  - `DomainBadRequestError(AppDomainError, ValueError)` (`400`)
  - `DomainForbiddenError(AppDomainError, PermissionError)` (`403`)
  - `DomainNotFoundError(AppDomainError, KeyError)` (`404`, overriding `__str__` to return `self.public_detail` without `KeyError`'s extra single quotes)
  - `DomainConflictError(AppDomainError, ValueError)` (`409`)
  - `DomainUnprocessableError(AppDomainError, ValueError)` (`422`)
- Reparent existing campaign-domain exceptions to inherit from the matching `Domain*Error` while preserving existing class attributes, constructor signatures, re-exports, and `isinstance` checks:
  - `ForbiddenMovementPlanError(DomainForbiddenError)` (`403`, safe default `public_detail`, while routes with bespoke `403` contracts keep their exact curated strings)
  - `CharacterAlreadyInBranchError(DomainConflictError)` (`409`)
  - `LeafCharacterRemovalForbiddenError(DomainConflictError)` (`409`, default `public_detail`: `"Only characters added on the active leaf turn can be removed."`)
  - `DuplicatePersonaItemError(DomainConflictError)` (`409`)
  - `ChapterBoundaryConflictError(DomainConflictError)` (`409`)
  - `SaveWorldValidationError(DomainBadRequestError)` (`400`, preserving `.user_message` as `public_detail`)
- Register `@app_instance.exception_handler(AppDomainError)` inside `backend/app/main.py::create_app()` returning `JSONResponse(status_code=exc.status_code, content={"detail": exc.public_detail})` (preserving the string `detail` contract expected by `frontend/src/api/core.ts`), and logging sanitized `exc.internal_detail` server-side only when set.

### B. Facade-Safe Ownership & Lock Guardrails (`backend/app/routers/campaign_routes/guards.py`)
Create `backend/app/routers/campaign_routes/guards.py` and re-export its public helpers from `campaign_routes/__init__.py` and `app/routers/campaigns.py` (keeping `schemas_and_gate.py` free of circular imports back to `guards.py`):
- `require_owned_campaign(campaign_id, owner_id, *, not_found_detail="Campaign not found.")`:
  - Resolves `get_repo` via `_resolve_facade_attr`, validates ownership via `repo.get_campaign(campaign_id, owner_id=owner_id)`, and raises `DomainNotFoundError(not_found_detail)` on `KeyError`.
- `arequire_owned_campaign(...)`: async `asyncio.to_thread` wrapper for async endpoints.
- `campaign_turn_lock(campaign_id)`: returns `_resolve_facade_attr("campaign_turn_gate", campaign_turn_gate).lock_for(campaign_id)` so multi-lock streaming paths (such as `chapter_routes.py::stream_campaign_chapter_generation` and `turn_streaming.py::_execute_turn_stream_events`) resolve the facade gate in 1 expression with `0` extra LOC.
- `@asynccontextmanager async def owned_campaign_turn_lock(campaign_id, owner_id, *, not_found_detail="Campaign not found.", fail_if_locked=False, locked_detail="A turn or state update is currently in progress for this campaign.")`:
  - Runs `await arequire_owned_campaign(...)` **before** calling `campaign_turn_lock(campaign_id)` (zero `_locks` allocation on unowned or missing campaigns).
  - Raises `DomainConflictError(locked_detail)` if `fail_if_locked and lock.locked()`.
  - Inside `async with lock:`, re-resolves `fresh_repo = _resolve_facade_attr("get_repo", get_repo)()` **and** re-reads `fresh_campaign = await asyncio.to_thread(fresh_repo.get_campaign, campaign_id, owner_id=owner_id)` (raising `DomainNotFoundError(not_found_detail)` if deleted while waiting) before yielding `(fresh_repo, fresh_campaign)`.
- `raise_curated_campaign_error(...)` / `campaign_error_boundary(...)` helper mapping legacy raw `KeyError`/`PermissionError`/`ValueError` raised by repo methods into curated static `AppDomainError`s (re-raising `AppDomainError` and `HTTPException` untouched, supporting configurable `value_error_status: int = 400` so `422` routes like `override_campaign_party_location` and `add_campaign_character` pass `value_error_status=422`, and never emitting `str(exc)`).

### C. Campaign Router Migration (`backend/app/routers/campaign_routes/`)
- Migrate all target routers and streaming/execution dispatchers:
  - `turn_delete_routes.py`, `persona_routes.py`, `save_world_routes.py` onto `guards.py`.
  - `spatial_routes.py`: migrate `override_campaign_party_location` onto `owned_campaign_turn_lock` + curated `422/403/404` mapping; keep the other `15` spatial routes (`11` sync `def` + `4` async embedding `aupdate_*` routes) on their existing sync/async execution model while wrapping repo calls in `campaign_error_boundary` (`0` `detail=str(exc)`).
  - `crud_and_state.py`: migrate all pre-lock endpoints onto `owned_campaign_turn_lock`, replace all `17` `str(exc)` sites with curated error handling, remove dead duplicate `except ValueError` (lines `1081–1084`), keep `create_campaign` context-specific `403` detail intact, and stay `<= 1233` LOC (`create_campaign <= 224`, `suggest_campaign_movement_plan <= 171`).
  - `chapter_routes.py`: migrate lock-acquiring endpoints onto `owned_campaign_turn_lock`, use `campaign_turn_lock(campaign_id)` in `stream_campaign_chapter_generation` / `event_stream` (keeping `299` / `245` LOC caps), and eliminate all `22` `detail=str(exc)` sites.
  - `gm_routes.py`: migrate lock-acquiring endpoints (lines `630`, `735`) onto `owned_campaign_turn_lock`, remove line `575` `detail=str(exc)`, sanitize `update_campaign_gm_proposal`, and stay `<= 800` LOC (`stream_campaign_gm_chat <= 304`, `_sse_generator <= 276`).
  - `turn_streaming.py` & `turn_exec/phase5_dispatch.py`:
    - `submit_campaign_turn_sync`: run `resolve_turn_attr`-based pre-lock ownership validation (`await asyncio.to_thread(repo.get_campaign, campaign_id, owner_id=current_user.id)`) raising curated `HTTPException(404)` before invoking `_execute_turn_stream_events`.
    - `stream_campaign_turn`: when pre-stream `repo.get_campaign(...)` raises `KeyError`, yield the curated SSE error frame immediately without calling `_execute_turn_stream_events` or allocating `campaign_turn_gate._locks[campaign_id]`.
    - `_execute_turn_stream_events`: resolve gate dynamically via `resolve_turn_attr("campaign_turn_gate", _DEFAULT_CAMPAIGN_TURN_GATE)` + pre-lock ownership check + post-lock fresh re-read.
    - `turn_exec/phase5_dispatch.py::execute_retry_turn_phase5`: run pre-lock `resolve_turn_attr` ownership check (`repo.get_campaign(...)`) before acquiring `resolve_turn_attr("campaign_turn_gate", ...).lock_for(campaign_id)` (line `394`), followed by fresh post-lock re-read.
- Eliminate **100%** of `detail=str(exc)` / raw `str(exc)` HTTP error leaks across `backend/app/routers/campaign_routes/` (`rg -n "detail=str\(" backend/app/routers/campaign_routes/` returns `0` matches).
- Preserve all verified user-facing error contracts tested in `backend/tests/`:
  - `backend/app/db/repos/turns/props_and_hydration.py:454–457` (`update_turn_bookmark`): raise `DomainBadRequestError` for `"Turn #0 cannot be bookmarked."` and `"Map-move turns cannot be bookmarked."` (`test_turn_bookmarks.py`).
  - `test_save_world_from_campaign_edge_cases.py`: preserve spoiler-safe GM vs. player `SaveWorldValidationError` messages.
  - `test_parties.py`: preserve exact **`422/403/404`** status codes and strings on `override_campaign_party_location` (`spatial_routes.py:510–524`).
  - `test_persona_campaign_inventory.py`: preserve exact `400/404/409` strings on `mutate_campaign_persona_item`.
  - `test_security_audit_access_control.py`: preserve `"not a participant"` check on character memories endpoint.
  - `test_security_alerts_regression.py`: preserve strict routing `503` curated messages.

### D. Regression Test Suite (`backend/tests/test_campaign_route_guardrails.py`)
Add targeted tests verifying:
- `AppDomainError` subclasses (`isinstance(..., ValueError/KeyError/PermissionError)`), `DomainNotFoundError.__str__` unquoted output, and `@app.exception_handler(AppDomainError)` hiding `internal_detail`.
- Pre-lock ownership enforcement and **zero `campaign_turn_gate._locks` allocation** when non-owners or nonexistent `campaign_id`s invoke migrated campaign mutation/streaming endpoints (including `turn_streaming.py` and `retry-phase5` in `turn_exec/phase5_dispatch.py`).
- Fresh post-lock `CampaignRecord` re-read inside `owned_campaign_turn_lock` (e.g., if `active_leaf_turn_id` advances or campaign is deleted while queued behind an active lock).
- Facade monkeypatch seams (`app.routers.campaigns.campaign_turn_gate` & `get_repo`) honoured across `owned_campaign_turn_lock`, `require_owned_campaign`, and `campaign_turn_lock`.
- Negative tests confirming raw internal `ValueError` / `KeyError` / `PermissionError` strings raised inside repos never leak in HTTP responses across migrated routers.

### E. Explicit Out of Scope
- Non-campaign routers (`worlds.py`, `characters.py`, `auth.py`, `prompts.py`, `providers.py`, `themes.py`, `media.py`, `personas.py`, `admin_housekeeping.py`, `settings.py`, `enrich.py`) — covered in Phase 2D (Issue `#19`).
- `CantinaRepository` mixin composition — covered in Phase 3A (Issue `#20`).
- Backend `pyright` / expanded `ruff` rules — covered in Phase 2C (Issue `#18`).
