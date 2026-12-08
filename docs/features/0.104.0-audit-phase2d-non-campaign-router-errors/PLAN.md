---
feature: audit-phase2d-non-campaign-router-errors
target_version: 0.104.0
epic: engineering-hardening-and-guardrails
github_issue: 19
document_type: plan
status: completed
last_updated: 2026-12-09
---

# Implementation Plan
## Phase 2D: Non-Campaign Router Error Hygiene Sweep (`F3` Part 2)

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#19](https://github.com/diegolima/CyberCantina/issues/19)

---

## Stage 0: Feature Package Lifecycle & Prerequisite Gate
- [x] Create isolated worktree `.worktrees/audit-phase2d-non-campaign-router-errors` (`feat/audit-phase2d-non-campaign-router-errors`)
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code
- [x] **Prerequisite:** Ensure Phase 2B (`#17`, introducing `backend/app/errors.py` and `@app_instance.exception_handler(AppDomainError)`) has merged to `main`, and rebase this worktree onto `main` before starting Stage 1.

---

## Stage 1: Shared Error Boundary, Domain Exception Reparenting & `dependencies.py`
- [x] Create `backend/app/routers/error_boundary.py` providing `@contextmanager def http_error_boundary(*, not_found_detail=..., bad_request_detail=..., forbidden_detail=..., conflict_detail=None, override_forbidden_detail=None, value_error_status=400, permission_error_status=403)` (preserving `HTTPException` and `AppDomainError`, mapping raw `KeyError`/`PermissionError`/`ValueError` with sanitized `internal_detail=str(exc)`).
- [x] Reparent domain exceptions while preserving legacy MRO and attributes:
  - `backend/app/db/provider_store.py`: `ProviderNotFoundError(DomainNotFoundError)` (`404`), `ProviderNameConflictError(DomainConflictError)` (`409`).
  - `backend/app/housekeeping/scheduler.py`: `JobNotFoundError(DomainNotFoundError)` (`404`), `JobAlreadyRunningError(DomainConflictError, RuntimeError)` (`409`); add `"app.errors"` to `app.housekeeping` `depends_on` in `backend/tach.toml`.
  - `backend/app/db/repos/auth_users.py`: promote validation/conflict checks (`94`, `230`, `257`, `261` including `"other users exist"`) to `DomainBadRequestError` so `auth.py` preserves tested error messages.
  - `backend/app/wizards/sillytavern_parser.py` (if promoted to `DomainBadRequestError`): add `"app.errors"` to `app.wizards` `depends_on` in `backend/tach.toml`.
- [x] Update `UrlBlockedError` (`backend/app/security/url_policy.py`) to expose a curated `.user_message` attribute without importing `app.errors` (`app.security` stays `depends_on = []`).
- [x] Replace all `11` raw exception sites in `backend/app/dependencies.py` (`10` sites in `528–615` via shared `_resolve_media_path_or_http` raising curated `"Access denied: invalid media path."` / `"Invalid media path parameters."`, plus line `753` `render_webp_bytes` raising `"Invalid image format."`) while logging sanitized diagnostics server-side, keeping `app/dependencies.py` free of `app.routers.error_boundary` / `app.errors` imports (`<= 858` LOC cap; run `--ratchet` if dependencies drops `<= 800` LOC).

---

## Stage 2: Migrate Smaller Non-Campaign Routers (`47` sites across `9` files)
Before wrapping each router in `http_error_boundary`, audit the repo/service functions it invokes and promote intentional user-facing messages expected by tests/UI to `DomainBadRequestError`/`DomainConflictError`/`DomainForbiddenError`:
- [x] `backend/app/routers/admin_housekeeping.py` (`2` sites: lines `62`, `64` — `JobNotFoundError`/`JobAlreadyRunningError` handled directly by `AppDomainError` handler).
- [x] `backend/app/routers/admin_messages.py` (`1` site: line `105`).
- [x] `backend/app/routers/media.py` (`3` sites: lines `58`, `67`, `69` — curated static `400`/`403` details + sanitized logs).
- [x] `backend/app/routers/personas.py` (`3` sites: lines `108`, `113`, `140`).
- [x] `backend/app/routers/settings.py` (`2` sites: line `108` `UrlBlockedError` via curated `.user_message`, line `118` `ProviderUnavailableError` via curated `exc.code` map).
- [x] `backend/app/routers/providers.py` (`7` sites: lines `129`, `139`, `230`, `232`, `350`, `358`, `510` — including `UrlBlockedError` `exc.user_message`).
- [x] `backend/app/routers/themes.py` (`7` sites: lines `89`, `119`, `141`, `145`, `164`, `256`, `278` — keep `PermissionError` in `app/db/repos/themes.py` and pass `permission_error_status=400, forbidden_detail="Built-in themes cannot be modified or deleted."` to preserve `test_themes.py:56-64`).
- [x] `backend/app/routers/prompts.py` (`11` sites: lines `247`, `279`, `281`, `283`, `302`, `304`, `320`, `322`, `324`, `353`, `381`).
- [x] `backend/app/routers/auth.py` (`11` sites: lines `143`, `235`, `354`, `399`, `513`, `675`, `692`, `694`, `712`, `714`, `739`, relying on promoted `auth_users.py` domain errors for `"other users exist"` and username/password policy errors).

---

## Stage 3: Migrate `worlds.py` (`28` sites) & `characters.py` (`25` sites)
- [x] Audit `worlds` and `characters` repo/wizard helpers (`create_character_from_draft`, `sillytavern_parser`, `world_locations` container/link rules, media staging) and promote intentional user-facing domain validation errors where tests/UX expect actionable text.
- [x] Migrate `backend/app/routers/worlds.py` (`28` sites):
  - Wrap `26` `KeyError`/`ValueError` handlers in `http_error_boundary`.
  - Replace `except Exception -> 502` (`107`, `124`) with explicit `(HTTPException, AppDomainError)` passthrough, sanitized `logger.exception(...)`, and curated `502` detail strings.
- [x] Migrate `backend/app/routers/characters.py` (`25` sites, staying `<= 936` LOC and `wizard_import_sillytavern_card <= 153` LOC):
  - Wrap `23` `KeyError`/`ValueError`/`PathTraversalError` handlers cleanly (`503`, `505` with curated static `403`/`400` messages + sanitized server logs; preserve `"Invalid emotion"` for invalid emotion keys per `test_character_media.py:121`).
  - Replace `except Exception -> 502` (`189`, `233`) with explicit `(HTTPException, AppDomainError)` passthrough, sanitized server logs, and curated `502` detail strings.
- [x] Verify `rg -Pn "(?<![A-Za-z0-9_])detail\s*=\s*(str\(|f[\"'][^\"']*\{(exc|e)\})" backend/app/routers/ backend/app/dependencies.py` returns **`0` matches** (avoiding false-positives on `internal_detail=str(exc)` and `settings.py:265` `{exc.code}`).

---

## Stage 4: Regression Tests & Full Verification
- [x] Add `backend/tests/test_non_campaign_router_error_hygiene.py` covering:
  - `http_error_boundary` translation, `AppDomainError`/`HTTPException` passthrough, and `internal_detail` server-side log isolation.
  - Reparented exception MRO & HTTP handling (`ProviderNotFoundError`, `ProviderNameConflictError`, `JobNotFoundError`, `JobAlreadyRunningError`).
  - Negative leak tests across all `11` non-campaign router modules (`worlds`, `characters`, `auth`, `prompts`, `themes`, `providers`, `media`, `personas`, `settings`, `admin_housekeeping`, `admin_messages`) and `dependencies.py` (including `render_webp_bytes`) asserting injected raw error strings never appear in HTTP responses.
  - AST-based guardrail check verifying zero `HTTPException(..., detail=...)` or error helper calls where `detail` is `str(exc)` or an f-string interpolating raw `exc`/`e` across `backend/app/routers/` and `backend/app/dependencies.py` (ignoring `internal_detail=str(exc)` and curated `{exc.code}`).
- [x] Run complete backend verification inside `.worktrees/audit-phase2d-non-campaign-router-errors`:
  - `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py && .venv/bin/tach check` (plus `.venv/bin/pyright --pythonpath .venv/bin/python`)
  - `cd backend && .venv/bin/pytest -n 8 tests`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps` (run `--ratchet` only if any grandfathered entry graduates below global caps)

---

## Stage 5: Planned Wiki Updates (apply at merge time)
- [x] Updated `../cybercantina-wiki/Developer-Guide-and-Roadmap.md` Repository Layout and Backend Tests & CI Checks for `errors.py`, `campaign_routes/guards.py`, `error_boundary.py`, `pyright --pythonpath .venv/bin/python`, and expanded `ruff`.
