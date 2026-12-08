---
feature: audit-phase2b-campaign-route-guardrails
target_version: 0.102.0
epic: engineering-hardening-and-guardrails
github_issue: 17
document_type: plan
status: completed
last_updated: 2026-12-09
---

# Implementation Plan
## Phase 2B: Campaign Route Guardrails & `AppDomainError` (`F3` Part 1)

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#17](https://github.com/diegolima/CyberCantina/issues/17)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/audit-phase2b-campaign-route-guardrails` (`feat/audit-phase2b-campaign-route-guardrails`)
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md` (updated after adversarial pre-implementation audit)
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: `AppDomainError` Hierarchy, Domain Exception Reparenting & FastAPI Handler
- [x] Create leaf module `backend/app/errors.py` defining `AppDomainError`, `DomainBadRequestError(AppDomainError, ValueError)`, `DomainForbiddenError(AppDomainError, PermissionError)`, `DomainNotFoundError(AppDomainError, KeyError)` (with unquoted `__str__` returning `self.public_detail`), `DomainConflictError(AppDomainError, ValueError)`, and `DomainUnprocessableError(AppDomainError, ValueError)`.
- [x] Update `backend/tach.toml` (`[[modules]] path = "app.errors" depends_on = []` and add `"app.errors"` to `app.db`, `app.routers`, and `app.main`).
- [x] Reparent existing campaign domain exceptions to inherit from matching `Domain*Error`s while preserving attributes and re-exports:
  - `ForbiddenMovementPlanError(DomainForbiddenError)` (`403`)
  - `CharacterAlreadyInBranchError(DomainConflictError)` (`409`)
  - `LeafCharacterRemovalForbiddenError(DomainConflictError)` (`409`, default detail `"Only characters added on the active leaf turn can be removed."`)
  - `DuplicatePersonaItemError(DomainConflictError)` (`409`)
  - `ChapterBoundaryConflictError(DomainConflictError)` (`409`)
  - `SaveWorldValidationError(DomainBadRequestError)` (`400`, preserving `.user_message` as `public_detail`)
- [x] Promote `update_turn_bookmark` validation errors in `backend/app/db/repos/turns/props_and_hydration.py:454–457` (`"Turn #0 cannot be bookmarked."`, `"Map-move turns cannot be bookmarked."`) to raise `DomainBadRequestError`.
- [x] Register `@app_instance.exception_handler(AppDomainError)` in `backend/app/main.py::create_app()` returning `JSONResponse(status_code=exc.status_code, content={"detail": exc.public_detail})` and logging sanitized `exc.internal_detail` server-side only when present.

---

## Stage 2: Facade-Safe Guardrail Helpers (`guards.py`)
- [x] Create `backend/app/routers/campaign_routes/guards.py` providing:
  - `require_owned_campaign(...)` and `arequire_owned_campaign(...)` (resolving `get_repo` via `_resolve_facade_attr`, raising `DomainNotFoundError` on `KeyError`)
  - `campaign_turn_lock(campaign_id)` returning `_resolve_facade_attr("campaign_turn_gate", campaign_turn_gate).lock_for(campaign_id)` (enabling 1-line swaps in zero-headroom streaming functions)
  - `@asynccontextmanager owned_campaign_turn_lock(...)`: validates ownership strictly **before** calling `campaign_turn_lock(campaign_id)`, enforces optional `fail_if_locked=True` `409`, then inside `async with lock:` re-resolves `get_repo` via `_resolve_facade_attr` and re-reads `fresh_campaign = await asyncio.to_thread(repo.get_campaign, campaign_id, owner_id=owner_id)` before yielding `(repo, fresh_campaign)`
  - `raise_curated_campaign_error(...)` / `campaign_error_boundary(..., value_error_status: int = 400)` mapping legacy raw `KeyError`/`PermissionError`/`ValueError` to curated static `AppDomainError`s (preserving `AppDomainError` and `HTTPException`, never emitting `str(exc)`).
- [x] Re-export guard helpers in `campaign_routes/__init__.py` and `app/routers/campaigns.py` (avoiding circular imports in `schemas_and_gate.py`).

---

## Stage 3: Migrate Campaign Routers & Streaming Dispatchers
- [x] Migrate `turn_delete_routes.py`, `persona_routes.py`, and `save_world_routes.py` onto `guards.py` (removing `turn_delete_routes.py:86` `detail=str(exc)` and manual pre-lock boilerplate).
- [x] Migrate `spatial_routes.py`: migrate `override_campaign_party_location` onto `owned_campaign_turn_lock` + curated `422/403/404` mapping (`value_error_status=422`, exact `test_parties.py` strings); keep the other `15` spatial routes on their existing sync/async execution model while wrapping repo calls in `campaign_error_boundary` (`0` `detail=str(exc)`).
- [x] Migrate `crud_and_state.py`: migrate all pre-lock endpoints onto `owned_campaign_turn_lock`, keep `create_campaign` context-specific `403` and `add_campaign_character` `422/403` contracts intact, remove dead duplicate `except ValueError` (lines `1081–1084`), replace all `17` `detail=str(exc)` / `str(exc)` sites, and verify `crud_and_state.py <= 1233` LOC (`create_campaign <= 224`, `suggest_campaign_movement_plan <= 171`).
- [x] Migrate `chapter_routes.py`: migrate all 6 non-streaming lock-acquiring endpoints onto `owned_campaign_turn_lock`, swap the `10` lock sites inside `stream_campaign_chapter_generation` / `event_stream` in-place to `async with campaign_turn_lock(campaign_id):` (`0` net LOC growth, keeping `299`/`245` caps), and replace all `22` `detail=str(exc)` sites.
- [x] Migrate `gm_routes.py`: migrate lock-acquiring endpoints (lines `630`, `735`) onto `owned_campaign_turn_lock`, replace line `575` `detail=str(exc)` and sanitize `update_campaign_gm_proposal`, verifying `gm_routes.py <= 800` LOC (`stream_campaign_gm_chat <= 304`, `_sse_generator <= 276`).
- [x] Migrate `turn_streaming.py` & `turn_exec/phase5_dispatch.py`:
  - `submit_campaign_turn_sync`: run `resolve_turn_attr`-based pre-lock ownership validation (`repo.get_campaign(...)`) before calling `_execute_turn_stream_events`.
  - `stream_campaign_turn`: on pre-stream `KeyError` from `get_campaign`, emit curated SSE error frame directly without calling `_execute_turn_stream_events` or allocating `campaign_turn_gate._locks`.
  - `_execute_turn_stream_events`: resolve gate dynamically via `resolve_turn_attr("campaign_turn_gate", _DEFAULT_CAMPAIGN_TURN_GATE)` with pre-lock ownership validation and post-lock fresh re-read.
  - `turn_exec/phase5_dispatch.py::execute_retry_turn_phase5`: add `resolve_turn_attr`-based pre-lock ownership check before acquiring `campaign_turn_gate.lock_for(campaign_id)` (line `394`) and re-read fresh campaign inside the lock.
- [x] Verify `rg -n "detail=str\(" backend/app/routers/campaign_routes/` returns `0` matches and run `backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps`.

---

## Stage 4: Regression Tests & Full Verification
- [x] Add `backend/tests/test_campaign_route_guardrails.py` covering:
  - `AppDomainError` subclasses + `DomainNotFoundError.__str__` unquoted output + `@app.exception_handler(AppDomainError)` `internal_detail` isolation.
  - Pre-lock ownership rejection & zero `campaign_turn_gate._locks` allocation on unowned/missing `campaign_id` across migrated endpoints (including `turn_streaming.py` and `retry-phase5`).
  - Fresh post-lock `CampaignRecord` re-read inside `owned_campaign_turn_lock` when state changes or campaign is deleted behind an active lock.
  - Facade monkeypatch seams (`app.routers.campaigns.campaign_turn_gate` & `get_repo`).
  - Negative tests confirming raw internal `ValueError` / `KeyError` / `PermissionError` strings never leak in HTTP responses.
- [x] Run backend verification:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest -n auto backend/tests`
- [x] Run budget & architecture checks (updating baseline with `--ratchet` only if any grandfathered file shrank `<= 800` / function `<= 150` LOC):
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps`

---

## Stage 5: Planned Wiki Updates (apply at merge time)
- [x] Note `backend/app/errors.py` (`AppDomainError`) and `campaign_routes/guards.py` deferred to consolidated Phase 2B–2D wiki update in Phase 2D merge.
