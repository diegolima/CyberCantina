---
feature: audit-phase2d-non-campaign-router-errors
target_version: TBD
epic: engineering-hardening-and-guardrails
github_issue: 19
document_type: review
status: draft
last_updated: 2026-12-08
---

# Pre-Implementation Adversarial Review
## Phase 2D: Non-Campaign Router Error Hygiene Sweep (`F3` Part 2)

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#19](https://github.com/diegolima/CyberCantina/issues/19)

---

## 1. Traps, Edge Cases & Planned Mitigations

### Trap 1: Hard Prerequisite on Phase 2B (`#17`)
- **Problem:** `backend/app/errors.py` (`AppDomainError` hierarchy) and `@app_instance.exception_handler(AppDomainError)` in `backend/app/main.py` live on branch `feat/audit-phase2b-campaign-route-guardrails` (`#17`), which is not yet merged to `main`. Implementing Stage 1+ before Phase 2B lands would cause merge conflicts or missing module imports.
- **Mitigation:** Gate Stage 1 explicitly on Phase 2B merging to `main`, then rebase `.worktrees/audit-phase2d-non-campaign-router-errors` onto `main` before editing production code (wired into Stage 0).

### Trap 2: `themes.py` Legacy `PermissionError -> 400` Status Contract
- **Problem:** `themes.py` lines `141`, `164`, `256`, `278` catch `PermissionError` from `app/db/repos/themes.py` (`310, 392, 440, 496`) and raise `HTTPException(status_code=400, ...)`. `tests/test_themes.py:56-64` explicitly asserts `status_code == 400` on `PUT` and `DELETE /api/themes/builtin_fantasy`.
- **Mitigation:** Keep `PermissionError` in `app/db/repos/themes.py` and pass `permission_error_status=400, forbidden_detail="Built-in themes cannot be modified or deleted."` to `http_error_boundary` in `themes.py` (wired into Stages 1 & 2).

### Trap 3: Preserving Actionable User-Facing Validation Without Leaking Internal Errors
- **Problem:** Existing UI flows and tests assert specific error strings from repo/service helpers: `test_auth_and_tenancy.py:144` (`"other users exist"` from `app/db/repos/auth_users.py:261`, plus username/password policy errors at `94, 230, 257`), `test_character_media.py:121` (`"Invalid emotion"`), `test_security_audit_access_control.py:309,333` (`"access denied"`), `test_user_personas.py:825,830` (`"cannot be modified"` / `"cannot be deleted"`), plus `test_location_containers.py`, `test_sillytavern*.py`, `test_prompts*.py`, and `test_providers_and_byop.py`. Blanket replacement with `"Invalid request."` would break UX and these assertions.
- **Mitigation:** Before wrapping each router in `http_error_boundary`, audit the underlying repo/service helpers it calls (including `auth_users.py:94, 230, 257, 261`) and promote intentional user-facing domain errors to `DomainBadRequestError` / `DomainConflictError` / `DomainForbiddenError` with curated `public_detail`, preserve `"Invalid emotion"` / `"access denied"` in explicit route/dependency messages, and add `"app.errors"` to `app.wizards` in `backend/tach.toml` if `sillytavern_parser.py` is promoted (wired into Stages 1–3).

### Trap 4: `except Exception` Masking `HTTPException` / `AppDomainError` (`worlds.py:107,124`, `characters.py:189,233`)
- **Problem:** Wizard and SillyTavern distillation endpoints currently catch broad `Exception` and raise `HTTPException(status_code=502, detail=str(exc))` / `f"Card distillation failed: {exc}"`. Simply changing the message without re-raising `(HTTPException, AppDomainError)` first risks masking `400`/`403`/`404` domain/auth errors as `502` or leaking provider tracebacks/URLs.
- **Mitigation:** Explicitly re-raise `(HTTPException, AppDomainError)` before `except Exception` at all `4` sites, log sanitized diagnostics via `sanitize_log_value(type(exc).__name__)` / `logger.exception`, and return static curated `502` messages (wired into Stage 3).

### Trap 5: `tach.toml` Module Boundaries (`app.security`, `app.dependencies`, `app.wizards`, `app.housekeeping`)
- **Problem:** `app.security` has `depends_on = []`, `app.dependencies` is imported by routers (importing `app.routers.error_boundary` would create a cycle), and `app.wizards` (`backend/tach.toml:457-465`) does not yet list `"app.errors"`.
- **Mitigation:** Keep `PathTraversalError` and `UrlBlockedError` in `app.security` free of `app.errors` imports (expose `.user_message: str` on `UrlBlockedError`); keep `app/dependencies.py` raising curated `HTTPException` directly without importing `app.routers.error_boundary` or `app.errors`; add `"app.errors"` to `app.housekeeping` and (if `sillytavern_parser.py` is promoted) `app.wizards` in `backend/tach.toml` (wired into Stages 1–3).

### Trap 6: Media Path & Image Format Leakage in `dependencies.py`, `media.py`, and `characters.py`
- **Problem:** `app/dependencies.py:528–615` (`10` sites across `5` `safe_resolve_*` helpers), `app/dependencies.py:762` (`process_uploaded_image` emitting `detail=f"Invalid image format: {exc}"`), `media.py:58,67,69`, and `characters.py:503,505` expose raw exception details (`11` sites in `dependencies.py`, `108` total).
- **Mitigation:** Extract one shared helper `_resolve_media_path_or_http(...)` in `app/dependencies.py` (logging sanitized `str(exc)` server-side and raising `"Access denied: invalid media path."` / `"Invalid media path parameters."`), update `process_uploaded_image` (`762`) to log sanitized `str(exc)` and raise curated `"Invalid image format."`, and apply matching static curated messages in `media.py` and `characters.py` (wired into Stages 1–3).

### Trap 7: Code-Budget Caps (`characters.py`, `dependencies.py`) & Baseline Graduation
- **Problem:** `backend/app/routers/characters.py` (`936` cap; `wizard_import_sillytavern_card` at `153` cap) and `backend/app/dependencies.py` (`858` cap) are grandfathered in `scripts/code_budget_baseline.json`. Consolidating `dependencies.py` or trimming `wizard_import_sillytavern_card` by `>= 3` lines drops them below global caps (`800` file LOC / `150` function LOC), causing `--check-clean-caps` to fail until `scripts/code_budget_baseline.json` is ratcheted.
- **Mitigation:** Keep edits at `<= 0` net LOC growth, run `scripts/check_code_budgets.py --check-clean-caps` after Stages 1 and 3, and run `--ratchet` only if any grandfathered entry graduates below global caps (wired into Stages 1, 3 & 4).

### Trap 8: Dual-Inheritance Compatibility for Provider & Housekeeping Exceptions
- **Problem:** Callers or tests may catch `KeyError` (`ProviderNotFoundError`, `JobNotFoundError`), `ValueError` (`ProviderNameConflictError`), or `RuntimeError` (`JobAlreadyRunningError`), or test `str(exc)`.
- **Mitigation:** Reparent `ProviderNotFoundError(DomainNotFoundError)`, `ProviderNameConflictError(DomainConflictError)`, `JobNotFoundError(DomainNotFoundError)`, and `JobAlreadyRunningError(DomainConflictError, RuntimeError)`, preserving existing attributes, unquoted `__str__`, and dual MRO compatibility verified in Stage 4 tests (wired into Stages 1 & 4).

### Trap 9: Compatibility with Phase 2C (`pyright` + Expanded `ruff`) & Architecture Docs
- **Problem:** Once Phase 2C (`#18`) lands, `app/security/url_policy.py` is checked by `pyright` (`standard` mode) and all routers/dependencies are checked by expanded `ruff` (`B`, `UP`, `SIM`, `ASYNC`, `RUF`, selective `S`); furthermore, creating `backend/app/routers/error_boundary.py` alters `BACKEND_GRAPH.md` and `CROSS_LAYER_MAP.md`.
- **Mitigation:** Annotate `error_boundary.py` and `UrlBlockedError` cleanly for `pyright` and expanded `ruff` (`B904` explicit `from exc`), and regenerate `docs/architecture/` via `scripts/generate_arch_docs.py` in Stage 4.

### Trap 10: False-Positive Grep on `internal_detail=str(exc)` & Curated `{exc.code}`
- **Problem:** Naive `rg -n "detail=str\(|detail=f\"[^\"]*\{exc|..."` matches Phase 2B's intentional `internal_detail=str(exc)` calls (and any future `internal_detail=...` kwargs in `http_error_boundary`), while also risking false positives on curated error-code interpolation (`settings.py:265` `{exc.code}`).
- **Mitigation:** Use word-boundary PCRE2 `rg -Pn "(?<![A-Za-z0-9_])detail\s*=\s*(str\(|f[\"'][^\"']*\{(exc|e)\})"` for quick CLI checks and implement an **AST-based** guardrail in `backend/tests/test_non_campaign_router_error_hygiene.py` inspecting `HTTPException` / error-helper `detail=` keyword arguments (wired into Stages 3 & 4).
