---
feature: ui-themes
target_version: 0.60.0
document_type: plan
status: completed
last_updated: 2026-11-30
---

# Implementation Plan — Customizable UI Themes

## Step 1: Worktree & Feature Package
- [x] Create isolated worktree `.worktrees/ui-themes` on branch `feat/ui-themes`
- [x] Author `FRD.md` (`docs/features/TBD-ui-themes/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-ui-themes/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-ui-themes/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Backend Leaf Schemas, Built-In Presets, SQLite Migrations & User Hydration
- [x] Create leaf schema module `backend/app/schemas/theme.py` (zero upward imports per `backend/tach.toml`):
  - Enums & constants (`ThemeFontPreset`, `ThemeRadiusPreset`, `ThemeHeroIcon`, `ThemeBackgroundSlot`, `ThemeSurfaceGradient`, `MAX_CUSTOM_THEMES_PER_USER`, `BUILTIN_THEME_IDS`, `DEFAULT_THEME_ID`)
  - Strict Pydantic models (`ThemeColors`, `ThemeBackgroundSlotConfig`, `ThemeBackgrounds`, `ThemeAtmosphere`, `ThemeLabels`, `ThemeConfig`, `ThemeRecord`, `ThemeLibraryResponse`, `ThemeCreateRequest`, `ThemeUpdateRequest`, `ThemeDuplicateRequest`, `ThemeActivateRequest`) with `#RRGGBB` regex validation and deterministic label sanitization
  - Built-in preset definitions (`BUILTIN_THEMES` for `builtin_scifi`, `builtin_fantasy`, `builtin_anime`) and `get_builtin_theme()` lookup helper
- [x] Extend existing leaf schemas:
  - `backend/app/schemas/auth.py`: add `active_theme_id: str = "builtin_scifi"` to `UserProfile`
  - `backend/app/schemas/import_export.py`:
    - Add `"theme"` to `ImportEntityConflict.category` (`Literal["character", "world", "persona", "theme"]`)
    - Add `themes_count: int = 0` to `ZccManifestContents`
    - Add `theme_ids: list[str]` + `include_theme_media: bool = True` to `ExportBundleRequest`, and add `ExportThemeOptions`
    - Add `ImportThemeSummary` + `themes: list[ImportThemeSummary]` to `ImportInspectResponse`
    - Add `activate_theme_id: str | None = None` to `ImportCommitRequest` (reusing existing `conflict_strategies` + `default_conflict_strategy`)
    - Add `imported_themes: list[str] = Field(default_factory=list)` and `activated_theme_id: str | None = None` to `ImportCommitResponse` (reusing existing `warnings: list[str]`)
- [x] Update SQLite schema, migrations & user hydration atomically:
  - `backend/app/db/schema.sql` & `backend/app/db/repos/schema_init.py`:
    - Add `active_theme_id TEXT NOT NULL DEFAULT 'builtin_scifi'` to `users` (with idempotent `ALTER TABLE` migration)
    - Add `user_themes` table and `idx_user_themes_owner`
    - Extend `media_assets` `CHECK` constraints to include `'theme'` (`entity_scope`) and `'theme_bg'` (`role`) via FK-safe rebuild (`conn.commit()` immediately before `PRAGMA foreign_keys = OFF;`, `DROP TABLE media_assets` **before** `ALTER TABLE media_assets_new RENAME TO media_assets`, recreate `idx_media_assets_owner` and `idx_media_assets_parent_image`, commit, `PRAGMA foreign_keys = ON`, assert `PRAGMA foreign_key_check` empty)
  - `backend/app/db/repos/auth_users.py`: hydrate `active_theme_id` (`row["active_theme_id"] if "active_theme_id" in row.keys() else "builtin_scifi"`) in `get_user_by_id` (and ensure user `SELECT` queries include `active_theme_id`)

## Step 3: Repository Layer, Media Refcounting, Admin Purge & Account Reset
- [x] Create `backend/app/db/repos/themes.py` (`ThemesMixin`), export it in `backend/app/db/repos/__init__.py`, and compose it into `backend/app/db/repository.py`:
  - `list_user_themes(user_id)`, `get_user_theme(user_id, theme_id)`, `get_active_theme_id(user_id)`, `set_active_theme_id(user_id, theme_id)`
  - `count_theme_asset_references(owner_id, asset_id)` as the single source of truth for refcount-gated `replaced_bytes` and asset cleanup
  - `create_user_theme` (validating/stripping any `image_asset_id` not owned by caller with `entity_scope == 'theme'`), `duplicate_theme`, `update_user_theme` (preserving server-owned per-slot `image_asset_id`s from DB), `delete_user_theme`
  - `set_theme_background_asset` / `clear_theme_background_asset` cleaning up unreferenced `media_assets` rows and disk `.webp` files via `safe_resolve_asset_path(..., media_dir=self.media_dir)`
- [x] Update `backend/app/db/repos/media_assets.py`:
  - Handle `entity_scope == "theme"` in `user_can_access_asset` (`owner_id == user_id` only)
  - Update `execute_admin_media_purge` to null purged `image_asset_id`s inside `user_themes.config_json` when `purge_images=True`
- [x] Update `backend/app/db/repos/auth_users.py`:
  - Update `reset_user_data` to delete user `user_themes` rows, reset `users.active_theme_id = 'builtin_scifi'`, and unlink private `theme_bg` media files (`delete_user` already delegates to `reset_user_data` — no duplicate cleanup needed)

## Step 4: Theme API Router & Background Upload Pipeline
- [x] Create `backend/app/routers/themes.py` and register it in `backend/app/main.py` (verify `tach check` passes under the existing package-level `app.routers` entry in `backend/tach.toml`; do not add a per-router `app.routers.themes` rule):
  - `GET /api/themes`, `PUT /api/themes/active`
  - `POST /api/themes` (persists immediately), `POST /api/themes/{theme_id}/duplicate` (persists immediately), `PUT /api/themes/{theme_id}` (preserves server-owned per-slot `image_asset_id`s), `DELETE /api/themes/{theme_id}`
  - `POST /api/themes/{theme_id}/backgrounds/{slot}` (immediate media action): enforce `enforce_upload_policy(user, "image")`, `read_upload_bytes_bounded(..., 20MB)`, `render_webp_bytes(..., square_crop=False, max_size=2560)`; hold `get_user_media_lock(current_user.id)` across quota calculation (refcount-gated `replaced_bytes` only when refcount `== 1`), WebP write, and DB persistence, with `try/except: target_path.unlink(missing_ok=True); raise` cleanup on DB error, plus cleanup of unreferenced prior asset
  - `DELETE /api/themes/{theme_id}/backgrounds/{slot}` (immediate media action): clear slot image and reclaim quota when unreferenced
  - Sanitize all dynamic log fields via `sanitize_log_value`

## Step 5: `.zcc` Theme Export & Import Service Integration
- [x] Update `backend/app/routers/import_export.py` and `backend/app/services/import_export_service.py`:
  - Add `GET` & `POST /api/export/theme/{theme_id}` and update `export_bundle` empty-selection guard to include `and not req.theme_ids`
  - Serialize themes in root `themes.json` (JSON array matching `characters.json`, `worlds.json`, `personas.json`, `campaigns.json`) + `media/themes/<asset_id>.webp`; update `import_export_service.py` archive presence guard and `_count_zcc_media`
  - Update `inspect_import` to parse `themes.json`, validate strictly with `ThemeConfig`, summarize swatches/media size, match conflicts strictly against `user_themes` (never `BUILTIN_THEMES`) using `ImportEntityConflict(category="theme", ...)`, and flag `will_strip_images_reason` (`"uploads_disabled"` or `"quota_exceeded"`)
  - Update `commit_staged_import`:
    - Validate non-theme `total_media_bytes` first (`413` on overflow), then budget theme WebP bytes against remaining headroom (`quota_bytes - used_bytes - non_theme_media_bytes`); if `!settings.allow_image_uploads` (non-admin) or remaining headroom is insufficient, drop theme images (`image_asset_id = None`), preserve `fallback_color`, commit cleanly without raising `413`, and append a non-fatal warning to `warnings`
    - Support `conflict_strategies` (`copy`/`overwrite`/`skip`), refcount-cleaning outgoing `image_asset_id`s and preserving `users.active_theme_id` on `"overwrite"`, WebP re-encoding + `safe_resolve_asset_path(..., media_dir=repo.media_dir)` writes, and opt-in `activate_theme_id` (`activated_theme_id` in response)

## Step 6: Frontend Types, `ThemeContext`, CSS Tokenization & Pane Backdrops
- [x] Create leaf types in `frontend/src/types/theme.ts` (re-export via `frontend/src/types/index.ts`) and update `frontend/src/types/auth.ts` (`active_theme_id`) and `frontend/src/types/importExport.ts` (`"theme"` on `ImportEntityConflict.category`, `themes`, `imported_themes`, `activated_theme_id`)
- [x] Create `frontend/src/api/themes.ts` (`/api/themes*` and `/api/export/theme/*`), `frontend/src/utils/themeRuntime.ts` (CSS var derivation aliasing both `--accent-primary*`/`--amber-*` and `--accent-secondary*`/`--cyan-*`, `<meta name="theme-color">` sync, `localStorage` cache), and `frontend/src/utils/themeContrast.ts` (WCAG contrast math)
- [x] Create `frontend/src/providers/ThemeContext.tsx` (importing only `api`, `types`, `utils` per `frontend/.dependency-cruiser.cjs`)
- [x] Update `frontend/src/utils/profilePreferences.ts` (`"appearance"` in `ProfileTopTab` / `ProfileInitialTab`), `frontend/src/components/AppModals.tsx` (import `ProfileInitialTab`, pass `appSettings` to `ProfileModal`, invalidate/refetch `ThemeContext` on `onAccountReset`, lift/wire non-stacking `ImportPreviewModal` handoff), and `AdminServerConfigTab.tsx` (clear theme cache + refetch `ThemeContext` after Admin Media Purge)
- [x] CSS tokenization & backdrop layer pass (`frontend/src/styles/`, keeping Step 6 `css:audit`-clean by deferring Appearance Studio classes to Step 7):
  - Declare all new runtime tokens (`--accent-primary*`, `--accent-secondary*`, `--accent-error*`, `--font-display`, `--font-body`, `--card-surface-opacity`, `--theme-*`) and dedicated fixed semantic warning tokens (`--status-warning`, `--status-warning-bg`, `--status-warning-border`, `--status-warning-fg`) in `00-tokens.css`
  - Migrate warning alerts/badges and `08-notes.css` warm-amber borders to `--status-warning*`
  - Migrate hardcoded structural colors across `01-base-and-shell.css`, `04-chat-and-turns.css`, `05-composer-and-slash.css`, `06-inspector-and-lore.css`, `10-home.css`, `13-parties-and-map-search.css`, `14-story-and-bookmarks.css`
  - Restructure `.sidebar` and `.inspector` into non-scrolling flex shells (`overflow: hidden; position: relative;` on desktop, preserving `position: fixed; top: 0; bottom: 0; height: 100dvh;` on `--overlay` in `15-responsive.css`) with clipped backdrop layer (`transform: scale(1.06)` when `blur_px > 0`, `onError` fallback to `fallback_color`, hidden image on `.sidebar--rail`) + inner scroll wrapper (`flex: 1; min-height: 0; overflow-y: auto; position: relative; z-index: 1;`), and add clipped backdrop layers on `.home-screen` and `.chat-stage`
- [x] Wire `App.tsx` (`ThemeProvider` + bootstrap/logout cache clear), `HomeScreen.tsx` (dynamic hero title, subtitle, and 10-icon Lucide selector + backdrop), `ChatStage.tsx`, `AppSidebar.tsx`, and `LiveInspector.tsx`

## Step 7: Profile Appearance Studio, Studio CSS, Schematic Preview & `.zcc` UI
- [x] Update `frontend/src/components/auth/ProfileModal.tsx` (accept `appSettings`, add unlocked `Appearance` top-level tab `Account | Appearance | Preferences`)
- [x] Build `frontend/src/components/auth/ThemeSchematicPreview.tsx`:
  - `Home` and `Campaign` schematic tabs with clickable surface/border/accent/label/background-slot hotspots synced to the editor controls
- [x] Build `frontend/src/components/auth/ProfileAppearanceTab.tsx`:
  - Built-in + saved theme shelf (`Apply`, `Duplicate & Customize`, `Export .zcc`, `Delete`, `+ New Theme`, `Import .zcc` with non-stacking handoff via `AppModals.tsx`)
  - Interactive schematic preview + accessible section controls: curated dark swatches + native color picker + explicit WCAG AA contrast warning badges (`< 4.5:1` surface vs. text, `< 3.0:1` accent vs. surface); 4 background image slots clearly labeled as immediate media actions (upload/clear syncing only that slot into draft, admin-disabled tooltip, quota hint, dim/blur/fallback sliders); Card Opacity, Typography, Corner Radius, Home Hero Title/Subtitle/Icon
  - Explicit `Save` / `Save & Apply` / `Discard` + opt-in `Live Preview` toggle (reverts cleanly on Discard or modal close)
- [x] Add Appearance Studio & Schematic Preview CSS rules in `frontend/src/styles/11-prompts-and-admin.css` alongside the components (keeping `15-responsive.css` last, zero `!important`, `css:audit` passing)
- [x] Update `HomeScreen.tsx` (pass `themes` to `ExportBundleModal`), `frontend/src/utils/importExportLogic.ts` (`computeSuggestedBundleName` for theme-only & mixed bundles), `frontend/src/components/ExportBundleModal.tsx` (optional themes section + `include_theme_media` toggle), and `frontend/src/components/ImportPreviewModal.tsx` (theme swatch preview, fallback warnings when images are stripped, conflict selector, opt-in `Activate imported theme` toggle, `ThemeContext` refresh on import)

## Step 8: Tests, Architecture Docs & Full Verification
- [x] Backend tests (`backend/tests/test_themes.py` and extensions to `test_import_export.py` / `test_media_governance.py`):
  - Built-in preset immutability, theme CRUD, `MAX_CUSTOM_THEMES_PER_USER`, `PUT` preserving server-owned `image_asset_id`s, and `POST` rejecting/stripping cross-tenant or non-`theme` `image_asset_id`s
  - Background WebP upload/resize/replace/delete, `allow_image_uploads=False` (`403`), quota enforcement, shared refcount on duplicate (`replaced_bytes` only when refcount `== 1`), and unlinking `.webp` file on DB failure (zero orphan leak)
  - Admin Media Purge clearing `user_themes` image refs; Account Reset & `delete_user` cleaning `user_themes` + `theme_bg` disk files; Chloromancer `_sweep_orphan_media_dirs` preserving active `theme_bg` files in `assets/images/`
  - Pre-migration SQLite `media_assets` `CHECK` rebuild test preserving linked world/location FKs
  - `.zcc` standalone & theme-only `POST /api/export/bundle` (`200`); inspect/commit valid, conflict strategies (`overwrite` cleaning unreferenced outgoing media, preserving `active_theme_id`, never targeting `BUILTIN_THEMES`), upload-disabled fallback, mixed-bundle quota fallback (World fits quota + Theme exceeds headroom -> World commits with media, Theme commits with `fallback_color` + warning, no `413`), and malicious CSS/hex/path rejection
- [x] Frontend Vitest (`frontend/src/utils/__tests__/themeRuntime.test.ts`, `frontend/src/components/__tests__/appearanceStudio.test.tsx`, plus extensions to `responsiveCampaignPanels.test.tsx` & `importExport` tests):
  - CSS var derivation (`--amber-*`/`--cyan-*` aliasing + `--status-warning*` preservation), `<meta name="theme-color">` sync, WCAG contrast calculation (`< 4.5:1` & `< 3.0:1`)
  - `ProfileModal` unlocked `Appearance` tab when `preferencesLocked=true` + admin-disabled upload tooltip when `allow_image_uploads=false`
  - `ProfileAppearanceTab`, `ThemeSchematicPreview`, `HomeScreen` dynamic labels/icon, `ImportPreviewModal` theme preview, `ExportBundleModal` theme selection + `computeSuggestedBundleName`, and `responsiveCampaignPanels.test.tsx` ensuring `.sidebar`/`.inspector` inner scroll wrappers preserve `--rail`, `--overlay`, and `--hidden` via `ReactDOMServer.renderToStaticMarkup`
- [x] Run required checks inside `.worktrees/ui-themes`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Step 9: Planned Sibling Wiki Updates (`../cybercantina-wiki`, applied at merge time)
- [x] `First-Campaign-and-Interface-Tour.md`: document the 3 built-in themes (*CyberCantina Sci-Fi*, *Candlelit Grimoire Fantasy*, *Sakura Twilight Anime*), the `Profile -> Appearance` studio, interactive schematic preview, 4 background image slots (fallback color, dim overlay, blur), card opacity/typography/radius presets, and customizable Home hero title/subtitle/icon.
- [x] `Importing-and-Exporting.md`: document exporting standalone theme `.zcc` files, bundling themes in `ExportBundleModal`, importing themes with conflict resolution and opt-in activation, and automatic fallback to solid colors when image uploads are disabled or user quota is exceeded.
- [x] `Authentication-Multi-User-and-Security.md`: clarify that theme background images count toward `user_media_quota_mb`, respect `allow_image_uploads`, are purged cleanly (reverting to fallback colors) by Admin Media Purge, and are cleared by Account Reset; note that `Appearance` remains unlocked even when `allow_user_model_overrides` is disabled.
- [x] Review `Home.md` and `_Sidebar.md` to ensure guide links reflect the updated interface/import docs cleanly.
