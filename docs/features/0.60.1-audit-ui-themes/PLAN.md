---
feature: audit-ui-themes
target_version: 0.60.1
document_type: plan
status: completed
last_updated: 2026-11-30
---

# Implementation Plan — UI Themes Adversarial Audit Remediation (`v0.60.1`)

## Step 1: Worktree & Feature Package
- [x] Create isolated worktree `.worktrees/audit-ui-themes` on branch `fix/audit-ui-themes`
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md` under `docs/features/0.60.1-audit-ui-themes/`

## Step 2: Backend Security, Sanitization & Concurrency Fixes
- [x] `backend/app/schemas/theme.py`:
  - Export `sanitize_plain_label`, `PROTECTED_ERROR_HEXES`, and `DEFAULT_ERROR_HEX`
  - Clamp `ThemeColors.accent_error` to `PROTECTED_ERROR_HEXES` (defaulting other hexes to `#f43f5e`)
- [x] `backend/app/db/repos/themes.py`:
  - Sanitize `name` and `description` via `sanitize_plain_label` in `create_user_theme`, `duplicate_theme`, and `update_user_theme`
- [x] `backend/app/routers/themes.py`:
  - Acquire `get_user_media_lock(current_user.id)` in `duplicate_theme`, `delete_theme`, and `clear_theme_background` (keep locks non-nested)
- [x] `backend/app/services/import_export_service.py`:
  - Enforce `asset.get("owner_id") == owner_id` in `_serialize_theme_for_zcc`
  - Sanitize `t_name` / `t_desc` and set `incoming_id=t_id or t_name` in `_inspect_zcc_archive`
  - Fix `strategy == "skip"` to skip only when `existing_match is not None` using a shared ID-first matching helper
  - Deduplicate `zip_member` rendering via `asyncio.to_thread` (`<= 20 MB`), degrade corrupt/oversized theme images gracefully to `fallback_color` + warning, credit unshared `overwrite` outgoing bytes under `get_user_media_lock`, and write/register each unique `zip_member` once per theme

## Step 3: Frontend CSS Stacking Fix & Appearance Studio Hardening
- [x] `frontend/src/styles/10-home.css` & `frontend/src/styles/04-chat-and-turns.css`:
  - Remove `:not(.theme-pane-backdrop)` wildcard child rules and assign explicit `position: relative; z-index` to `.home-navbar`, `.home-body`, `.stage-header`, and `.chat-stage-feed-region`
- [x] `frontend/src/utils/themeRuntime.ts`:
  - Clamp `accent_error` to `PROTECTED_ERROR_HEXES` (default `#f43f5e`)
- [x] `frontend/src/components/auth/ThemeSchematicPreview.tsx` & `frontend/src/styles/11-prompts-and-admin.css`:
  - Replace inline `backgroundImage: url(...)` with `<img>` backdrop layers (`.theme-schematic-bg-img`), per-slot `onError` fallback, and scaled blur
- [x] `frontend/src/components/auth/ProfileAppearanceTab.tsx`, `ProfileModal.tsx`, and `AppModals.tsx`:
  - Validate non-empty trimmed `name`, `home_title`, and `home_subtitle` before saving
  - Refresh user quota stats via `api.authStatus()` after background upload/clear and theme deletion
  - Reset `livePreview` on theme card switch and wire `onDirtyChange` into `AppModals`' existing `profile-modal` `useOverlayBackHandler`

## Step 4: Regression & E2E Tests
- [x] `backend/tests/test_themes.py`:
  - `accent_error` spoofing clamp test
  - `.zcc` `default_conflict_strategy="skip"` non-conflicting import + conflicting skip test
  - `.zcc` ID-first `overwrite` precedence, sanitized `name`/`description`, non-empty id-less `incoming_id`, deduplicated multi-slot image quota accounting, corrupt image graceful fallback, and cross-tenant export guard
- [x] Frontend Vitest & Playwright E2E:
  - `themeRuntime.test.ts`: `accent_error` clamping check
  - `appearanceStudio.test.tsx`: `ThemeSchematicPreview` `<img>` rendering check
  - Playwright E2E (`frontend/e2e/01-auth-and-home-catalog.spec.ts` / `06-responsive-campaign-layout.spec.ts`): verify computed `position === "fixed"` and `zIndex === "50"` on `.modal-backdrop` and `zIndex === "25"` on `.composer-bar`

## Step 5: Full Verification Suite (Inside `.worktrees/audit-ui-themes`)
- [x] `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
- [x] `backend/.venv/bin/pytest backend/tests`
- [x] `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test && npm --prefix frontend run typecheck:e2e && npm --prefix frontend run test:e2e`

## Step 6: Commit, Merge, Push & Alpha Deploy
- [x] Mark `PLAN.md` checkboxes `[x]` and `status: completed`
- [x] Commit on `fix/audit-ui-themes`, merge `--ff-only` into `main`, remove `.worktrees/audit-ui-themes`
- [x] Push `origin main` and `github main`, verify `CI & Docker` + `CodeQL` succeed, restart `cybercantina-alpha`, confirm `(healthy)`, and prune dangling Docker images
