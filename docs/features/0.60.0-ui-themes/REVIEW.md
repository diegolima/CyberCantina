---
feature: ui-themes
target_version: 0.60.0
document_type: review
status: completed
last_updated: 2026-11-30
---

# Pre-Implementation Architectural Review — Customizable UI Themes

## Architectural Traps & Mitigations

### 1. SQLite `media_assets` `CHECK` Constraint Rebuild with Active Foreign Keys
- **Trap:** Existing databases enforce `CHECK (entity_scope IN ('character', 'persona', 'world'))` and `CHECK (role IN ('portrait', 'album', 'world_scene', 'linked_video'))` on `media_assets` (`backend/app/db/schema.sql`). Multiple tables (`location_nodes`, `location_containers`, `world_media_links`, and self-referential `media_assets.parent_image_id`) reference `media_assets(id)`. Running a naive `DROP TABLE media_assets` while `PRAGMA foreign_keys = ON` either fails with `FOREIGN KEY constraint failed` or triggers cascading deletes on world/location rows. Furthermore, SQLite silently ignores `PRAGMA foreign_keys = OFF` inside an active transaction, and SQLite 3.26+ rewrites referencing FK DDL in child tables if `media_assets` is renamed to `media_assets_old`.
- **Mitigation:**
  - Implement an idempotent table-rebuild migration in `backend/app/db/repos/schema_init.py` triggered only when `SELECT sql FROM sqlite_master WHERE type='table' AND name='media_assets'` lacks `'theme'` or `'theme_bg'`.
  - Follow the exact SQLite mechanics from `schema_init.py`: execute `conn.commit()` immediately before `PRAGMA foreign_keys = OFF;`, create `media_assets_new` with the updated `CHECK` constraints, copy all existing rows verbatim, execute `DROP TABLE media_assets` **before** `ALTER TABLE media_assets_new RENAME TO media_assets` (never rename `media_assets` to `media_assets_old`), recreate `idx_media_assets_owner` and `idx_media_assets_parent_image`, commit, re-enable `PRAGMA foreign_keys = ON`, and assert `PRAGMA foreign_key_check` returns zero rows.
  - Cover the migration explicitly in `backend/tests` using a pre-migration SQLite database fixture containing linked world/location/character media rows.

### 2. Backdrop Blur, Scrollable `.sidebar`/`.inspector` Panes & Mobile `--overlay` Drawers
- **Trap:** Applying `filter: blur(...)` or `backdrop-filter` directly on `.home-screen`, `.chat-stage`, `.sidebar`, or `.inspector` either blurs foreground text/turn cards or establishes a new CSS containing block that traps `position: fixed` popovers/modals. In addition, unlike `.home-screen` and `.chat-stage` (`overflow: hidden`), `.sidebar` (`03-sidebar.css`) and `.inspector` (`06-inspector-and-lore.css`) are currently `overflow-y: auto` scroll containers without `position: relative` on desktop: a `position: absolute; inset: 0` backdrop inside an `overflow-y: auto` element scrolls away with content and stops at `100vh`. Adding `position: relative` naively also risks clashing with `.sidebar--overlay`/`.inspector--overlay` in `15-responsive.css`, which must stay `position: fixed; top: 0; bottom: 0; height: 100dvh;`. Finally, collapsed rail mode (`.sidebar--rail` in `AppSidebar.tsx`) is too narrow for scenic wallpapers, and edge-aligned blurred images leak transparent/pale halos.
- **Mitigation:**
  - Convert `.sidebar` and `.inspector` into non-scrolling flex shells (`overflow: hidden; position: relative;` on desktop, overridden cleanly by `position: fixed` in `15-responsive.css` for `--overlay`), containing:
    1. a clipped backdrop layer (`position: absolute; inset: 0; overflow: hidden; pointer-events: none; z-index: 0`) where blurred images use `transform: scale(1.06)` when `blur_px > 0` to eliminate edge bleed and image `onError` gracefully falls back to `fallback_color`; and
    2. an inner scroll wrapper (`flex: 1; min-height: 0; overflow-y: auto; position: relative; z-index: 1;`) holding pane content.
  - Keep `.home-screen` and `.chat-stage` wrapped with the same clipped backdrop + `position: relative; z-index: 1` content separation, preserving all `--z-drawer`, `--z-popover`, and `--z-modal` stacking invariants.
  - On `.sidebar--rail` (`AppSidebar.tsx`), hide the left-pane background image cleanly so the collapsed icon rail stays crisp on `--bg-panel`.

### 3. Hardcoded CSS Colors, 975 Amber/Cyan References & `css:audit` Step Ordering
- **Trap:** `frontend/src/styles/` outside `00-tokens.css` currently contains **53 hardcoded hex literals and 179 `rgba()` literals** (concentrated in `04-chat-and-turns.css`, `05-composer-and-slash.css`, `06-inspector-and-lore.css`, `10-home.css`, `13-parties-and-map-search.css`, `14-story-and-bookmarks.css`, plus `#151c2c` on `.chat-stage`). On top of that, there are **638 CSS occurrences** and **337 TSX inline occurrences** (975 total) of `--accent-amber`/`--amber-*` and `--accent-cyan`/`--cyan-*`. If `--amber-*`/`--cyan-*` are not aliased, 975 UI accents remain stuck in sci-fi orange/cyan; if they are blindly overridden, semantic amber warnings (`AlertTriangle`, route/warning pills) and warm-amber scratchpad borders (`08-notes.css`) turn periwinkle-indigo under Anime. Meanwhile, `frontend/scripts/audit-css.mjs` exits `1` if CSS classes are added before their TSX components exist, and `!important` is forbidden.
- **Mitigation:**
  - Declare all new runtime tokens (`--accent-primary*`, `--accent-secondary*`, `--accent-error*`, `--font-display`, `--font-body`, `--card-surface-opacity`, `--theme-*-bg-image`, `--theme-*-fallback`, `--theme-*-dim`, `--theme-*-blur`) **and** dedicated fixed semantic warning tokens (`--status-warning`, `--status-warning-bg`, `--status-warning-border`, `--status-warning-fg`) in `frontend/src/styles/00-tokens.css`.
  - Migrate semantic warning alerts/badges and `08-notes.css` to `--status-warning*` (`--provider-cyan-*` already uses raw `rgba(6, 182, 212, ...)` in `00-tokens.css` and needs no change), and have `applyThemeToDocument` alias both `--accent-primary*`/`--amber-*`/`--border-accent` and `--accent-secondary*`/`--cyan-*` from the theme's primary/secondary accents.
  - Tokenize hardcoded structural colors across `01..15` (supporting `color-mix(in srgb, var(--bg-card) calc(var(--card-surface-opacity) * 100%), transparent)`), keep `15-responsive.css` imported last, use zero `!important`, and add Appearance Studio CSS classes in Step 7 alongside `ProfileAppearanceTab.tsx` / `ThemeSchematicPreview.tsx` so `npm --prefix frontend run css:audit` passes at every step.

### 4. WCAG Contrast Collapse & Semantic Error/Success Color Collision
- **Trap:** Letting users pick arbitrary hex colors on a dark-text-less theme allows bright pastel card/canvas colors that make light text (`--text-primary: #f1f5f9`) unreadable. Letting users set `--accent-primary` to red/pink without separating error semantics makes validation errors (`--accent-rose`) indistinguishable from primary buttons and active tabs (especially in Anime *Sakura Twilight*).
- **Mitigation:**
  - Keep v1 themes **dark-calibrated**, providing curated dark surface swatches alongside the native color picker and computing real-time WCAG relative-luminance contrast (`frontend/src/utils/themeContrast.ts`) with clear inline warnings whenever `bg_deep`/`bg_panel`/`bg_card` vs. `--text-primary` drops below `4.5:1` or accents vs. `bg_card` drop below `3.0:1`.
  - Protect semantic error (`--accent-error` / `--rose-*`), success (`--accent-emerald`), `--status-warning*`, and provider badge colors from arbitrary user edits, and tune `builtin_anime`'s `--accent-error` to `#ef4444` so Sakura Pink (`#f472b6`) highlights never look like errors.

### 5. CSS Injection, Cross-Scope `image_asset_id` Injection, Path Confinement & Log Injection
- **Trap:** Untrusted theme payloads and `.zcc` imports introduce five concrete security risks:
  1. Injecting `url(https://...)`, `expression(...)`, or HTML markup into theme color/font/label fields.
  2. Cross-tenant or cross-scope `image_asset_id` injection via `POST /api/themes` or `PUT /api/themes/{theme_id}` (binding another user's private asset or a character portrait to a theme and deleting it on theme deletion).
  3. Path traversal in `media/themes/<filename>` archive entries or unsafe `Path(media_dir)` joins (`py/path-injection`).
  4. Malicious non-image payloads (SVG with `<script>`, polyglots) masquerading as background `.webp` files.
  5. Logging unsanitized imported theme names or IDs (`py/log-injection`).
- **Mitigation:**
  - Reject arbitrary CSS entirely: enforce strict `^#[0-9a-fA-F]{6}$` regex (linear, ReDoS-safe) on colors, fixed `Literal` allowlists for `font_preset`, `radius_preset`, `home_icon`, `surface_gradient`, bounded numeric ranges on `dim_opacity`/`blur_px`/`card_opacity`, and deterministic HTML/newline stripping on `ThemeLabels`.
  - Make per-slot `image_asset_id` server-owned on `PUT /api/themes/{theme_id}` (preserve existing DB `image_asset_id`s, ignoring client mutations; all media mutations route through `POST`/`DELETE .../backgrounds/{slot}`), and on `POST /api/themes` force `image_asset_id = None` unless verified to belong to `owner_id == user.id AND entity_scope == 'theme'`.
  - Re-encode every uploaded or `.zcc`-imported theme background image through Pillow (`render_webp_bytes(..., square_crop=False, max_size=2560)`), stripping non-image/SVG/EXIF payloads.
  - Route all disk path construction exclusively through `safe_resolve_asset_path("images", f"{asset_id}.webp", media_dir=repo.media_dir)` (`backend/app/dependencies.py` / `backend/app/security/media_path.py`).
  - Pass all dynamic theme names/IDs/usernames through `sanitize_log_value` (`backend/app/security/log_sanitize.py`), and never return raw `str(exc)` in HTTP error responses (`py/stack-trace-exposure`).

### 6. Shared Asset Refcounting, Concurrent Upload Race, Orphan Disk Files & `.zcc` Overwrite
- **Trap:**
  - Duplicating a custom theme with images shares `image_asset_id`s; without refcounting, deleting a duplicate deletes the original's image, or `replaced_bytes` over-credits quota when refcount `> 1`.
  - Writing a `.webp` file in `enforce_quota_and_write_webp` and releasing `get_user_media_lock` *before* `repo.set_theme_background_asset` commits to SQLite allows concurrent uploads by the same user to race past quota and leaks orphan `.webp` files on DB failure.
  - Overwriting an existing custom theme on `.zcc` import without refcount-cleaning outgoing `image_asset_id`s leaves permanently orphaned `media_assets` rows (Chloromancer's `_sweep_orphan_media_dirs` only removes disk files absent from `media_assets`).
  - `execute_admin_media_purge` deleting `media_assets` rows without scrubbing `user_themes.config_json` leaves dangling 404 `/api/media/assets/...` URLs.
- **Mitigation:**
  - Expose `count_theme_asset_references(owner_id, asset_id)` in `ThemesMixin` (`backend/app/db/repos/themes.py`): credit `replaced_bytes` only when refcount `== 1`, and delete the `media_assets` row + disk `.webp` file only when refcount reaches `0`.
  - In `POST /api/themes/{theme_id}/backgrounds/{slot}`, hold `get_user_media_lock(current_user.id)` across quota calculation, WebP write, and DB persistence, with `try/except: target_path.unlink(missing_ok=True); raise` cleanup on DB error.
  - Update `user_can_access_asset` (`backend/app/db/repos/media_assets.py`) to handle `entity_scope == "theme"` (`owner_id == user_id` only).
  - On `.zcc` `"overwrite"` conflict, refcount-clean outgoing `image_asset_id`s and preserve `users.active_theme_id` if the overwritten theme was active; match conflicts strictly against `user_themes` (never `BUILTIN_THEMES`).
  - Update `execute_admin_media_purge` to null purged `image_asset_id`s inside `user_themes.config_json` in the same transaction; rely on `auth_users.py:delete_user` -> `reset_user_data` delegation (no duplicate disk cleanup) and verify via tests.

### 7. `.zcc` Archive Format, Closed Literals, Two-Stage Quota & Non-Stacking Modal Handoff
- **Trap:**
  - `import_export_service.py` parses root-level arrays (`characters.json`, `worlds.json`, `personas.json`, `campaigns.json`), `ImportEntityConflict.category` is closed to `Literal["character", "world", "persona"]`, `export_bundle` returns `400` if `character_ids`/`world_ids`/`persona_ids` are empty, and `commit_staged_import` raises `HTTPException(413)` if `used_bytes + total_media_bytes > quota_bytes`. Adding theme image bytes into `total_media_bytes` would abort bundled world/character imports with `413` instead of falling back to `fallback_color`.
  - Mounting `ImportPreviewModal` inside `ProfileModal` creates stacked `useModalDialog` Escape-key conflicts.
- **Mitigation:**
  - Standardize `.zcc` theme serialization on root `themes.json` + `media/themes/<asset_id>.webp`, update `import_export_service.py`'s archive presence check and `_count_zcc_media`, add `"theme"` to `ImportEntityConflict.category` (backend & frontend), align `ImportCommitResponse.imported_themes: list[str]` + `activated_theme_id: str | None = None` + existing `warnings: list[str]`, reuse `conflict_strategies`, and update `export_bundle` (`routers/import_export.py`) to accept `req.theme_ids`.
  - Use **two-stage quota budgeting** in `commit_staged_import`: validate non-theme `total_media_bytes` first, then budget theme WebP bytes against remaining headroom (`quota_bytes - used_bytes - non_theme_media_bytes`), dropping theme images to `fallback_color` with a non-fatal warning rather than raising `413` whenever uploads are disabled or headroom is exceeded.
  - Trigger `ImportPreviewModal` from `ProfileAppearanceTab` via non-stacking modal handoff in `AppModals.tsx` (close `ProfileModal` before opening `ImportPreviewModal`, or lift `ImportPreviewModal` to `AppModals.tsx`), refreshing `ThemeContext` on `onImportSuccess`.

### 8. Module Layering (`tach.toml`, `dependency-cruiser`) & Node-Only Vitest Constraints
- **Trap:** Importing DB/router helpers into `app.schemas.theme` violates `backend/tach.toml`; conversely, `backend/tach.toml` models `app.routers` as a single package-level entry (there are no per-router entries like `app.routers.themes`). Missing `ThemesMixin` in `backend/app/db/repos/__init__.py` breaks `repository.py`. On the frontend, placing `ThemeContext` in `src/utils/` or importing components from `src/providers/` violates `frontend/.dependency-cruiser.cjs` (`arch:check`), and DOM-mutating React tests fail Node-only Vitest.
- **Mitigation:**
  - Keep `backend/app/schemas/theme.py` and `frontend/src/types/theme.ts` strict leaf contracts; export `ThemesMixin` in `backend/app/db/repos/__init__.py`; keep `app.routers` package-level in `backend/tach.toml` (verify `tach check` passes) and regenerate `docs/architecture/` via `scripts/generate_arch_docs.py`.
  - Place `ThemeContext` in `frontend/src/providers/ThemeContext.tsx` (importing only `api`, `types`, `utils`); keep `themeRuntime.ts` and `themeContrast.ts` pure for direct Vitest coverage; test UI components (`ProfileAppearanceTab`, `ThemeSchematicPreview`, `HomeScreen`, `ExportBundleModal`, `ImportPreviewModal`, `ProfileModal`) via `ReactDOMServer.renderToStaticMarkup`.

### 9. Profile Lock Decoupling, Immediate Media vs. Save/Discard, and Post-Purge Cache Invalidation
- **Trap:** `ProfileModal.tsx` locks Preferences when `allow_user_model_overrides` is `false`; nesting Appearance inside Preferences blocks cosmetic themes. Meanwhile, mixing a Save/Discard draft workflow for colors/labels with immediate `POST`/`DELETE .../backgrounds/{slot}` media endpoints creates stale-snapshot overwrites on `Save` and unreachable undo on `Discard`. Finally, `onAccountReset` (`AppModals.tsx`) and Admin Media Purge (`AdminServerConfigTab`) currently do not clear `localStorage["cybercantina.active_theme.<userId>"]` or refetch `/api/themes`, leaving purged background URLs cached as 404s.
- **Mitigation:**
  - Mount `Appearance` as an unlocked top-level `ProfileTopTab` (`"account" | "appearance" | "preferences"`), passing `appSettings` via `AppModals.tsx` -> `ProfileModal.tsx`.
  - Persist `+ New Theme` and `Duplicate` immediately so every editable custom theme has a real `theme_id`; label background slot Upload/Clear in UI as immediate media actions (syncing only the updated slot `image_asset_id`/`image_url` into the local draft), while `PUT /api/themes/{theme_id}` preserves server-owned `image_asset_id`s and updates only colors, dim/blur/fallback, atmosphere, and labels.
  - Cache the active `ThemeRecord` in `localStorage` keyed by `userId` for zero-flash hydration on reload, and invalidate/refetch `ThemeContext` on logout, `onAccountReset`, Admin Media Purge, and `.zcc` import.
