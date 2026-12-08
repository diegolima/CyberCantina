---
feature: audit-phase2d-non-campaign-router-errors
target_version: 0.104.0
epic: engineering-hardening-and-guardrails
github_issue: 19
document_type: frd
status: completed
last_updated: 2026-12-09
---

# Feature Requirements Document (FRD)
## Phase 2D: Non-Campaign Router Error Hygiene Sweep (`F3` Part 2)

**Status:** Completed (`0.104.0`)  
**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#19](https://github.com/diegolima/CyberCantina/issues/19)

---

## 1. Problem Statement

While Phase 2B (`#17`) introduces `backend/app/errors.py` (`AppDomainError`) and eliminates raw exception leakage across `backend/app/routers/campaign_routes/`, **`111` raw exception exposure sites** (`detail=str(exc)`, `detail=f"...{exc}"`, and nested `UrlBlockedError` `str(exc)` dict/field payloads) still remain across **`11` non-campaign router files (`100` sites)** and **`backend/app/dependencies.py` (`11` sites)**:

| File | Exposure Sites | Highlights |
|---|---:|---|
| `app/routers/worlds.py` | `28` | `26` `KeyError`/`ValueError` `detail=str(exc)` + `2` raw `except Exception -> 502` sites (`107`, `124`) |
| `app/routers/characters.py` | `25` | `23` `KeyError`/`ValueError`/`PathTraversalError` `detail=str(exc)` + `2` raw `except Exception -> 502` sites (`189`, `233`) |
| `app/routers/auth.py` | `11` | `KeyError` (`404`) and `ValueError` (`400`) |
| `app/routers/prompts.py` | `11` | `KeyError` (`404`), `ValueError` (`400`), `PermissionError` (`403`) |
| `app/routers/themes.py` | `7` | `ValueError` (`400`) and `PermissionError -> 400` (`141`, `164`, `256`, `278`) |
| `app/routers/providers.py` | `7` | `ProviderNameConflictError` (`409`), `ValueError` (`422`), and `UrlBlockedError` `str(exc)` (`129`, `139`, `510`) |
| `app/routers/media.py` | `3` | `PathTraversalError` (`403`) and `ValueError` (`400`) at lines `58`, `67`, `69` |
| `app/routers/personas.py` | `3` | `KeyError` (`404`) and `ValueError` (`400`) |
| `app/routers/settings.py` | `2` | `UrlBlockedError` (`422`, line `108`) and `ProviderUnavailableError` (`409`, line `118`); note line `265` formats curated `{exc.code}` |
| `app/routers/admin_housekeeping.py` | `2` | `JobNotFoundError` (`404`) and `JobAlreadyRunningError` (`409`) |
| `app/routers/admin_messages.py` | `1` | `ValueError` (`400`, line `105`) |
| `app/dependencies.py` | `11` | `PathTraversalError` (`403`) & `ValueError` (`400`) across `5` `safe_resolve_*_media_path` / `safe_resolve_asset_path` helpers (`528–615`, `10` sites) plus `render_webp_bytes` (`753`, `1` site) |

*(Note: `enrich.py`, `import_export.py`, `local_relay.py`, `mechanics.py`, and `notes.py` already have `0` HTTP `detail=str(exc)` exposures.)*

---

## 2. Prerequisite Dependency & Inherited Epic Contracts

- **Prerequisite Dependency:** Phase 2D depends on **Phase 2B (`#17`)** landing on `main` (`backend/app/errors.py` and `@app_instance.exception_handler(AppDomainError)` in `backend/app/main.py`). Implementation in `.worktrees/audit-phase2d-non-campaign-router-errors` must rebase onto `main` after Phase 2B merges before editing production code.
- **Inherited Epic Contracts** (from [engineering-hardening-and-guardrails.md](../../epics/engineering-hardening-and-guardrails.md)):
  - **Curated Domain Error Exposure (`AppDomainError`):** Zero raw `str(exc)` in HTTP/SSE responses (`py/stack-trace-exposure`). Domain exceptions carry explicit `status_code` and curated `public_detail`; unexpected exceptions return generic curated messages while logging sanitized diagnostics server-side via `sanitize_log_value`.
  - **Code-Budget Clean-Caps Contract:** Stay within CI budgets (`characters.py <= 936` LOC, `characters.py::wizard_import_sillytavern_card <= 153` LOC, `dependencies.py <= 858` LOC, all other routers `<= 800` LOC, functions `<= 150` LOC) and run `scripts/check_code_budgets.py --check-clean-caps` (only running `--ratchet` if a grandfathered entry drops within global caps).
  - **Architecture Layer Compliance (`tach check`):** Keep `app.security` strictly dependency-free (`depends_on = []`).

---

## 3. Requirements & Acceptance Criteria

### A. Shared Non-Campaign Router Error Boundary (`backend/app/routers/error_boundary.py`)
- Create `backend/app/routers/error_boundary.py` exporting `http_error_boundary`:
  - `@contextmanager def http_error_boundary(*, not_found_detail: str = "Resource not found.", bad_request_detail: str = "Invalid request.", forbidden_detail: str = "Forbidden.", conflict_detail: str | None = None, override_forbidden_detail: str | None = None, value_error_status: int = 400, permission_error_status: int = 403) -> Iterator[None]`
  - Lets `HTTPException` pass through unchanged.
  - Preserves `AppDomainError` subclasses (`DomainBadRequestError`, `DomainForbiddenError`, `DomainNotFoundError`, `DomainConflictError`, `DomainUnprocessableError`) unchanged, except when `override_forbidden_detail` or `conflict_detail` is explicitly provided for context-specific override wording.
  - Translates raw `KeyError` -> `DomainNotFoundError(not_found_detail, internal_detail=str(exc))`.
  - Translates raw `PermissionError` -> `DomainForbiddenError(...)` when `permission_error_status == 403`, or `AppDomainError(..., status_code=permission_error_status, internal_detail=str(exc))` (e.g., preserving legacy `400` in `themes.py` if confirmed).
  - Translates raw `ValueError` -> `DomainBadRequestError` (`400`), `DomainUnprocessableError` (`422`), or `AppDomainError(..., status_code=value_error_status, internal_detail=str(exc))`.
  - Never includes `str(exc)` in any client-facing `public_detail`.

### B. Domain Exception Reparenting & Curated `user_message` Contracts
- **Dual-inherited domain errors & `tach.toml` boundaries:**
  - `app/db/provider_store.py`: `ProviderNotFoundError(DomainNotFoundError)` (`404`, unquoted `KeyError` `__str__`) and `ProviderNameConflictError(DomainConflictError)` (`409`, `ValueError` MRO).
  - `app/housekeeping/scheduler.py`: `JobNotFoundError(DomainNotFoundError)` (`404`) and `JobAlreadyRunningError(DomainConflictError, RuntimeError)` (`409`, preserving `RuntimeError` MRO); add `"app.errors"` to `app.housekeeping` `depends_on` in `backend/tach.toml`.
  - `app/wizards/` (if promoting `sillytavern_parser.py` errors to `DomainBadRequestError`): add `"app.errors"` to `app.wizards` `depends_on` in `backend/tach.toml`. Keep `app/dependencies.py` free of `app.routers.error_boundary` / `app.errors` imports (`app.dependencies` is imported by routers; importing `error_boundary` would create a cycle) by raising curated `HTTPException` directly in `app/dependencies.py`.
- **`app.security` remains dependency-free (`depends_on = []`):**
  - Add `.user_message` on `UrlBlockedError` (`app/security/url_policy.py`) carrying the curated user-facing policy message (`settings.py:108`), without importing `app.errors` in `app/security`.
  - Map `PathTraversalError` / `ValueError` in `app/dependencies.py` (`528–615`), `app/routers/media.py` (`58, 67, 69`), and `app/routers/characters.py` (`503, 505`), plus `render_webp_bytes` (`app/dependencies.py:753`), via static curated messages (`"Access denied: invalid media path."` / `"Invalid media path parameters."` / `"Invalid image format."`), logging `sanitize_log_value(str(exc))` server-side only.
- **`ProviderUnavailableError` (`settings.py:118`):** Map `exc.code` via curated status/message lookup (never exposing `exc.detail` / raw provider exception strings).
- **Preserve tested HTTP contracts & promote actionable repo/service validation errors:**
  - Preserve `themes.py`'s legacy `PermissionError -> 400` contract (`tests/test_themes.py:56-64` asserts `400` on built-in theme `PUT`/`DELETE`) by passing `permission_error_status=400, forbidden_detail="Built-in themes cannot be modified or deleted."` to `http_error_boundary` while keeping `PermissionError` in `app/db/repos/themes.py`.
  - Preserve tested `"Invalid emotion"` (`test_character_media.py:121`), `"access denied"` (`test_security_audit_access_control.py:309,333`), `"cannot be modified"` / `"cannot be deleted"` (`test_user_personas.py:825,830`), and `"other users exist"` + username/password policy errors (`app/db/repos/auth_users.py:94, 230, 257, 261`, asserted in `test_auth_and_tenancy.py:144`).
  - Audit remaining repo/service `ValueError` / `PermissionError` callers across `auth.py`, `prompts.py`, `themes.py`, `personas.py`, `providers.py`, `admin_messages.py`, `worlds.py`, and `characters.py`, promoting intentional user-facing domain messages (e.g., duplicate username / password policy, read-only built-in theme/prompt guards, SillyTavern parsing errors, non-empty container/location constraints) to `DomainBadRequestError` / `DomainConflictError` / `DomainForbiddenError` while blocking arbitrary raw `ValueError`/`KeyError` leakage through `http_error_boundary`.

### C. Zero Raw Exception Leakage Across Non-Campaign Routers & `dependencies.py`
- Migrate all `100` sites across `worlds.py` (`28`), `characters.py` (`25`), `auth.py` (`11`), `prompts.py` (`11`), `themes.py` (`7`), `providers.py` (`7`), `media.py` (`3`), `personas.py` (`3`), `settings.py` (`2`), `admin_housekeeping.py` (`2`), `admin_messages.py` (`1`) AND all `11` sites in `app/dependencies.py` (`528–615` + `753`).
- Replace the `4` `except Exception -> 502` sites (`worlds.py:107, 124`, `characters.py:189, 233`) with sanitized server-side logging + curated `502` `detail` strings (`HTTPException` and `AppDomainError` explicitly re-raised before `except Exception`).
- **Acceptance:** `rg -Pn "(?<![A-Za-z0-9_])detail\s*=\s*(str\(|f[\"'][^\"']*\{(exc|e)\})" backend/app/routers/ backend/app/dependencies.py` returns **`0` matches** (once Phase 2B is merged; word-boundary avoids false-positives on `internal_detail=str(exc)` and `settings.py:265` `{exc.code}`).

### D. Regression Tests & Full Verification
- Add `backend/tests/test_non_campaign_router_error_hygiene.py` covering:
  - `http_error_boundary` status mapping and `internal_detail` server-side log isolation.
  - Reparented exception MRO & HTTP status/detail (`ProviderNotFoundError`, `ProviderNameConflictError`, `JobNotFoundError`, `JobAlreadyRunningError`).
  - Negative leak tests across all `11` non-campaign router modules (including `worlds`/`characters` `502` wizard/distillation handlers and `dependencies.py` media path / image-format resolvers) confirming injected `"INTERNAL_SECRET_TRACE"` never reaches HTTP response bodies.
  - AST-based guardrail check verifying zero `HTTPException(..., detail=...)` or error helper calls where `detail` is `str(exc)` or an f-string interpolating raw `exc`/`e` across `backend/app/routers/` and `backend/app/dependencies.py` (ignoring `internal_detail=str(exc)` and curated `{exc.code}`).

### E. Explicit Out of Scope
- Campaign router modules (`backend/app/routers/campaign_routes/` — Phase 2B `#17`).
- `CantinaRepository` mixin composition (Phase 3A `#20`).
- Changing HTTP status codes or error semantics of existing documented endpoints unless eliminating a raw exception leak.
