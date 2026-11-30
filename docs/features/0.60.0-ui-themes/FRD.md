---
feature: ui-themes
target_version: 0.60.0
document_type: frd
status: completed
last_updated: 2026-11-30
---

# Feature Requirements Document — Customizable UI Themes

## 1. Overview & Motivation

CyberCantina's default interface is hard-wired to a single dark sci-fi palette (`frontend/src/styles/00-tokens.css` — deep navy-slate `#0b0e14` / `#111621` / `#171e2c`, electric cyan `#06b6d4`, amber `#f59e0b`) and sci-fi copy (`"Control Deck"` + `<Computer />` in `HomeScreen.tsx`). There is currently no user-level UI customization.

While hard sci-fi/cyberpunk is a core identity for CyberCantina, it is a relatively niche sub-genre in AI roleplay. A large share of AI roleplay players gravitate toward **fantasy/tabletop** or **anime/visual-novel** aesthetics and expect atmospheric familiarity (warm obsidian/gold/serif vs. twilight indigo/sakura/soft-card styling, plus optional custom background images) without compromising CyberCantina's spatial organization, legibility, or UX ergonomics.

### Scope & v1 Boundaries
- **Included (v1):**
  - **Per-User Theme Library:** 3 immutable built-in presets (*CyberCantina Sci-Fi*, *Candlelit Grimoire Fantasy*, *Sakura Twilight Anime*) + up to `MAX_CUSTOM_THEMES_PER_USER` (`25`) saved custom themes per user, with 1 globally active theme (`users.active_theme_id`).
  - **Dark-Calibrated Themes with Contrast Guardrails:** Curated dark-surface swatches + arbitrary hex picker with live WCAG contrast warnings when surface/text or accent contrast drops below readable thresholds.
  - **Semantic Colors & Atmosphere Presets:** 6 semantic color roles (Main Canvas, Side Panels/Nav, Cards/Turn Bubbles, Borders, Primary Accent, Secondary Accent), Card Surface Opacity, offline-safe Typography preset (`tech_sans` / `fantasy_serif` / `soft_sans`), and Corner Radius preset (`sharp` / `balanced` / `soft`).
  - **4 Background Image Slots:** Home canvas (`.home-screen`), Campaign main chat stage (`.chat-stage`), Campaign left pane (`.sidebar`), and Campaign right pane (`.inspector`), each with an optional uploaded WebP image (server-resized max 2560px), mandatory fallback color, **dim/tint scrim opacity slider**, and **blur slider**.
  - **Allowlisted Non-Critical Labels & Hero Icon:** Home Hero Title (`"Control Deck"`), Home Hero Subtitle, and Home Hero Icon (curated 10-icon Lucide allowlist).
  - **Profile Appearance Studio:** Dedicated unlocked top-level `Appearance` tab in `ProfileModal` featuring a theme shelf, interactive schematic preview (`Home` & `Campaign` views) with clickable hotspots synced to controls, explicit `Save` / `Save & Apply` / `Discard`, and optional `Live Preview`.
  - **`.zcc` Export & Import:** Standalone theme `.zcc` export/import plus optional theme inclusion in `ExportBundleModal` / `ImportPreviewModal`, with automatic graceful fallback to solid colors when `allow_image_uploads` is disabled or user quota would be exceeded.
  - **Governance & CSS Tokenization:** Full migration of hardcoded structural colors in `frontend/src/styles/` to CSS tokens, dynamic `<meta name="theme-color">` sync, and integration with `allow_image_uploads`, `user_media_quota_mb`, Admin `Purge Non-Built-In Media`, and `Reset Account Data`.
- **Explicitly Out of Scope (v1):**
  - **True Light Mode polarity inversion** (deferred to a separate future effort requiring full shadow/glass/SVG-map light-mode auditing).
  - **Per-campaign theme overrides** (schema is decoupled via `ThemeDefinition` / `user_themes` IDs so campaign-level pinning can be added cleanly later without data migration).
  - **Arbitrary user CSS or external font URL injection** (strictly disallowed for security and layout stability).
  - **Renaming core navigation or mechanics terminology** (`CYBERCANTINA` product brand, `Codex`, `Campaigns`, `Characters`, `Worlds`, `Personas`, `Inspector`, `GM Mode`) so in-app Game Mechanics help and Wiki docs remain consistent.
  - **In-App Game Mechanics Codex (`mechanicsCatalog.ts`):** Excluded because UI theming is workspace visual styling rather than an in-world gameplay mechanic.

---

## 2. Core Data Model & Leaf Schemas (`backend/app/schemas/theme.py`)

Per `backend/tach.toml`, `app.schemas` depends only on `app.config` and has zero upward imports from `app.db`, `app.routers`, or `app.services`. All theme contracts live in the leaf schema module `backend/app/schemas/theme.py` (mirrored on the frontend in leaf `frontend/src/types/theme.ts`).

### 2.1 Enums & Constants
- `ThemeFontPreset = Literal["tech_sans", "fantasy_serif", "soft_sans"]`
- `ThemeRadiusPreset = Literal["sharp", "balanced", "soft"]`
- `ThemeHeroIcon = Literal["computer", "book_open", "flame", "sparkles", "compass", "moon", "crown", "castle", "wand", "globe"]`
- `ThemeBackgroundSlot = Literal["home_bg", "campaign_chat_bg", "campaign_left_pane_bg", "campaign_right_pane_bg"]`
- `ThemeSurfaceGradient = Literal["none", "scifi_grid", "fantasy_hearth", "anime_twilight"]`
- `MAX_CUSTOM_THEMES_PER_USER: Final[int] = 25`
- `BUILTIN_THEME_IDS: Final[tuple[str, ...]] = ("builtin_scifi", "builtin_fantasy", "builtin_anime")`
- `DEFAULT_THEME_ID: Final[str] = "builtin_scifi"`

### 2.2 Schema Models (Strict Validation — No Raw CSS)
- **`ThemeColors`**:
  - `bg_deep: str` (`#RRGGBB` strict hex regex `^#[0-9a-fA-F]{6}$`, normalized lowercase) — Main canvas & body (`--bg-deep`)
  - `bg_panel: str` (`#RRGGBB`) — Navbar, left sidebar, right inspector (`--bg-panel`)
  - `bg_card: str` (`#RRGGBB`) — Cards, modals, turn bubbles (`--bg-card`)
  - `border_subtle: str` (`#RRGGBB`) — Structural hairlines & card borders (`--border-subtle`)
  - `accent_primary: str` (`#RRGGBB`) — Primary CTAs, active indicators, focus rings (`--accent-primary`, driving `--border-accent` and `--accent-amber` alias where thematic)
  - `accent_secondary: str` (`#RRGGBB`) — Secondary highlights, hover outlines, telemetry/info accents (`--accent-secondary`)
  - `accent_error: str = "#f43f5e"` (`#RRGGBB`) — Protected semantic error/destructive color (preset-tuned to `#ef4444` on Anime and `#e11d48` on Fantasy; excluded from arbitrary user edits in the UI to preserve error/success legibility).
- **`ThemeBackgroundSlotConfig`**:
  - `fallback_color: str` (`#RRGGBB`, required) — Instant first-paint color, dim/tint scrim color, and upload-disabled/purged fallback.
  - `image_asset_id: str | None = None` — Server-owned reference to `media_assets.id` (`entity_scope='theme'`, `role='theme_bg'`). On `PUT /api/themes/{theme_id}`, client-supplied `image_asset_id` changes are ignored and the DB's existing per-slot `image_asset_id` is preserved (media mutations happen exclusively via `POST`/`DELETE /api/themes/{theme_id}/backgrounds/{slot}`); on `POST /api/themes`, `image_asset_id` is forced to `None` unless referencing an existing `entity_scope == 'theme'` asset owned by the caller.
  - `image_url: str | None = None` — Hydrated read-only `/api/media/assets/{asset_id}` URL returned by API responses (never trusted as arbitrary external URL on write).
  - `dim_opacity: float = Field(default=0.70, ge=0.0, le=0.95)` — Opacity of the fallback-tinted scrim layered over the image.
  - `blur_px: int = Field(default=0, ge=0, le=16)` — Gaussian blur radius applied strictly to the isolated backdrop image layer.
- **`ThemeBackgrounds`**:
  - `home_bg: ThemeBackgroundSlotConfig`
  - `campaign_chat_bg: ThemeBackgroundSlotConfig`
  - `campaign_left_pane_bg: ThemeBackgroundSlotConfig`
  - `campaign_right_pane_bg: ThemeBackgroundSlotConfig`
- **`ThemeAtmosphere`**:
  - `card_opacity: float = Field(default=0.94, ge=0.55, le=1.0)` — Translucent card/turn surface alpha over background images (`--card-surface-opacity`).
  - `font_preset: ThemeFontPreset = "tech_sans"`
  - `radius_preset: ThemeRadiusPreset = "balanced"`
  - `surface_gradient: ThemeSurfaceGradient = "none"` — Preset-only subtle radial/atmospheric CSS backdrop pattern.
- **`ThemeLabels`**:
  - `home_title: str = Field(default="Control Deck", min_length=1, max_length=32)`
  - `home_subtitle: str = Field(default="Welcome to your central control deck. Explore worlds, manage characters, configure personas, or dive straight into active campaigns.", min_length=1, max_length=160)`
  - `home_icon: ThemeHeroIcon = "computer"`
  - `@model_validator` deterministically strips control characters, CR/LF newlines, and strict HTML tag patterns (`</?[a-zA-Z]...`) without corrupting plain punctuation.
- **`ThemeConfig`**:
  - `colors: ThemeColors`
  - `backgrounds: ThemeBackgrounds`
  - `atmosphere: ThemeAtmosphere`
  - `labels: ThemeLabels`
- **`ThemeRecord`**:
  - `id: str` (`builtin_*` or `thm_<hex10>`)
  - `name: str` (`min_length=1, max_length=60`)
  - `description: str = Field(default="", max_length=200)`
  - `is_builtin: bool = False`
  - `config: ThemeConfig`
  - `created_at: str`
  - `updated_at: str`
- **API DTOs:**
  - `ThemeLibraryResponse`: `active_theme_id: str`, `themes: list[ThemeRecord]`
  - `ThemeCreateRequest`: `name`, `description = ""`, `config: ThemeConfig`, `activate: bool = False`
  - `ThemeUpdateRequest`: `name: str | None = None`, `description: str | None = None`, `config: ThemeConfig | None = None`
  - `ThemeDuplicateRequest`: `name: str | None = None`, `activate: bool = False`
  - `ThemeActivateRequest`: `theme_id: str`
- **User Profile Extension (`backend/app/schemas/auth.py` & `frontend/src/types/auth.ts`):**
  - Add `active_theme_id: str = "builtin_scifi"` to `UserProfile` (populated from `users.active_theme_id` in `auth_users.py:get_user_by_id`, resetting cleanly on account reset).

---

## 3. Built-In Default Themes (Pure CSS + Subtle Gradients)

Built-in presets are read-only, require zero bundled binary image assets, and render identically regardless of `allow_image_uploads`. Users can apply any preset in one click or click **Duplicate & Customize** to create an editable custom copy.

| Preset ID | Display Name | Palette (`bg_deep` / `bg_panel` / `bg_card` / `border_subtle`) | Accents (`primary` / `secondary` / `error`) | Atmosphere (`font` / `radius` / `card_opacity` / `gradient`) | Home Labels & Icon |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `builtin_scifi` | **CyberCantina (Sci-Fi)** | `#0b0e14` / `#111621` / `#171e2c` / `#252f42` | `#f59e0b` / `#06b6d4` / `#f43f5e` | `tech_sans` / `balanced` / `1.0` / `none` | `"Control Deck"`, existing subtitle, `computer` |
| `builtin_fantasy` | **Candlelit Grimoire (Fantasy)** | `#120f0d` / `#1b1613` / `#241e19` / `#3d3126` | `#d4a04a` / `#5fa88e` / `#e11d48` | `fantasy_serif` / `balanced` / `0.95` / `fantasy_hearth` | `"Chronicle Hall"`, `"Gather your worlds, characters, and personas, or step back into an active chronicle."`, `book_open` |
| `builtin_anime` | **Sakura Twilight (Anime)** | `#10101e` / `#18172b` / `#22203a` / `#393560` | `#818cf8` / `#f472b6` / `#ef4444` | `soft_sans` / `soft` / `0.90` / `anime_twilight` | `"Story Studio"`, `"Explore your worlds, craft characters and personas, or jump straight into your next scene."`, `sparkles` |

### Typography & Radius Token Mapping (Offline-Safe)
- **`tech_sans`:** `--font-display` & `--font-body`: `"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`
- **`fantasy_serif`:** `--font-display`: `Georgia, "Palatino Linotype", "Book Antiqua", serif`; `--font-body`: `"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (ensures crisp turn/inspector body readability while giving headings, titles, and brand banners a grimoire silhouette)
- **`soft_sans`:** `--font-display` & `--font-body`: `"Quicksand", "Nunito", "Inter", "Segoe UI", system-ui, sans-serif` with softer heading tracking
- **`sharp`:** `--radius-sm: 2px`, `--radius-md: 3px`, `--radius-lg: 4px`, `--radius-xl: 6px`
- **`balanced`:** `--radius-sm: 4px`, `--radius-md: 6px`, `--radius-lg: 8px`, `--radius-xl: 12px`
- **`soft`:** `--radius-sm: 6px`, `--radius-md: 9px`, `--radius-lg: 12px`, `--radius-xl: 16px`

---

## 4. Database Schema, Asset Refcounting & Lifecycle Governance

### 4.1 SQLite Schema (`backend/app/db/schema.sql` & `schema_init.py`)
1. **`users` table:** Add `active_theme_id TEXT NOT NULL DEFAULT 'builtin_scifi'` (idempotent `ALTER TABLE` migration on startup).
2. **`user_themes` table:**
   ```sql
   CREATE TABLE IF NOT EXISTS user_themes (
       id TEXT PRIMARY KEY,
       owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
       name TEXT NOT NULL,
       description TEXT NOT NULL DEFAULT '',
       config_json TEXT NOT NULL,
       created_at TEXT NOT NULL,
       updated_at TEXT NOT NULL
   );
   CREATE INDEX IF NOT EXISTS idx_user_themes_owner ON user_themes(owner_id);
   ```
3. **`media_assets` table:** Extend `CHECK` constraints to:
   - `entity_scope IN ('character', 'persona', 'world', 'theme')`
   - `role IN ('portrait', 'album', 'world_scene', 'linked_video', 'theme_bg')`
   - Recreate `media_assets` via safe idempotent table rebuild in `schema_init.py` when an existing DB lacks `'theme'` / `'theme_bg'`.

### 4.2 Asset Ownership, Refcounting & Cleanup
- **Upload processing:** Uploaded theme background images route through `enforce_upload_policy(user, "image")`, `read_upload_bytes_bounded(file, 20 * 1024 * 1024)`, `render_webp_bytes(raw_bytes, square_crop=False, max_size=2560)`, and `enforce_quota_and_write_webp(repo, user, webp_bytes, target_path, replaced_bytes=...)`. `POST /api/themes/{theme_id}/backgrounds/{slot}` holds `get_user_media_lock(current_user.id)` across quota validation, WebP write, and DB persistence, with `try/except: target_path.unlink(missing_ok=True); raise` cleanup on DB failure so no orphan `.webp` files or concurrent quota races occur.
- **Path confinement:** All disk writes/reads use `safe_resolve_asset_path("images", f"{asset_id}.webp", media_dir=repo.media_dir)` (`backend/app/dependencies.py` / `backend/app/security/media_path.py`) and unified serving `/api/media/assets/{asset_id}`.
- **Shared-reference safety on duplicate:** Duplicating a custom theme shares existing `image_asset_id` pointers for the same `owner_id` (zero extra quota consumed). Expose `count_theme_asset_references(owner_id, asset_id)` in `ThemesMixin` (`backend/app/db/repos/themes.py`) as the single source of truth: when a slot image is cleared/replaced or a custom theme is deleted, the underlying `media_assets` row + disk `.webp` file are deleted **only if** zero remaining `user_themes` rows for that `owner_id` still reference that `asset_id`. Likewise, `replaced_bytes` is credited during replacement upload only when the outgoing asset has refcount `== 1`.
- **Admin Media Purge:** `preview_admin_media_purge` and `execute_admin_media_purge` (`backend/app/db/repos/media_assets.py`) automatically include `entity_scope = 'theme'` non-public images; `execute_admin_media_purge` additionally scans `user_themes.config_json` and sets purged `image_asset_id` fields to `None` so affected users revert cleanly to each slot's `fallback_color`. After Admin Media Purge (and Account Reset), the frontend clears `localStorage["cybercantina.active_theme.<userId>"]` and refetches `/api/themes`, and backdrop layers also handle image `onError` by falling back to `fallback_color`.
- **Account Reset & User Deletion:** `reset_user_data` (`backend/app/db/repos/auth_users.py`) deletes all `user_themes` for `user_id`, resets `users.active_theme_id = 'builtin_scifi'`, and unlinks all private `media_assets` files (including `theme_bg`). `delete_user` in `auth_users.py` already delegates to `self.reset_user_data(user_id)` (handling disk cleanup without duplicate logic) and `ON DELETE CASCADE` removes residual DB rows.

---

## 5. Backend API Endpoints (`backend/app/routers/themes.py`)

- `GET /api/themes` -> `ThemeLibraryResponse` (3 built-in + user's custom themes, hydrated `image_url`s, and `active_theme_id`).
- `POST /api/themes` -> `ThemeRecord` (create persisted custom theme immediately so every editable theme has a real `theme_id`; forces `image_asset_id` to `None` unless referencing a caller-owned `entity_scope == 'theme'` asset; enforces `MAX_CUSTOM_THEMES_PER_USER`).
- `POST /api/themes/{theme_id}/duplicate` -> `ThemeRecord` (clones built-in or user-owned custom theme into a persisted custom theme in the user's library; optionally activates it).
- `PUT /api/themes/{theme_id}` -> `ThemeRecord` (updates user-owned custom theme `name`, `description`, `colors`, `dim_opacity`/`blur_px`/`fallback_color`, `atmosphere`, and `labels` while preserving server-owned per-slot `image_asset_id`s from the DB; rejects built-in IDs with `400`/`403`).
- `DELETE /api/themes/{theme_id}` -> `dict` (deletes user-owned custom theme; resets `active_theme_id = 'builtin_scifi'` if deleted theme was active; cleans up unreferenced `theme_bg` assets).
- `PUT /api/themes/active` -> `ThemeLibraryResponse` (validates built-in ID or user-owned `theme_id` and persists `users.active_theme_id`).
- `POST /api/themes/{theme_id}/backgrounds/{slot}` -> `ThemeRecord` (immediate media mutation for a custom theme's slot; enforces `allow_image_uploads` + quota under `get_user_media_lock`; WebP max 2560px; cleans up replaced unreferenced asset and returns updated `ThemeRecord` so the UI syncs only that slot's `image_asset_id`/`image_url` into the active draft).
- `DELETE /api/themes/{theme_id}/backgrounds/{slot}` -> `ThemeRecord` (immediate media mutation clearing slot image to `None`, reclaiming unreferenced asset quota, and returning updated `ThemeRecord`).

---

## 6. `.zcc` Export, Import & Graceful Image Fallback

### 6.1 Export (`backend/app/routers/import_export.py` & `backend/app/services/import_export_service.py`)
- Add `GET /api/export/theme/{theme_id}` and `POST /api/export/theme/{theme_id}` (`ExportThemeOptions`: `include_media: bool = True`, `password: str | None = None`) to export any built-in or user-owned theme as a standalone `.zcc` archive.
- Extend `ExportBundleRequest` with `theme_ids: list[str] = Field(default_factory=list)` and `include_theme_media: bool = True`, and update `export_bundle` (`backend/app/routers/import_export.py`) empty-selection guard to allow theme-only bundles (`and not req.theme_ids`).
- Extend `ZccManifestContents` with `themes_count: int = 0`.
- Archive layout (consistent with root-level `characters.json`, `worlds.json`, `personas.json`, `campaigns.json`):
  - `themes.json` (root-level JSON array of theme export payloads, stripping `owner_id` and private URLs; referencing bundled images by relative `media/themes/<asset_id>.webp` manifest key).
  - `media/themes/<asset_id>.webp` (only when `include_theme_media=True` and slot has an asset).
  - Update `import_export_service.py`'s archive presence guard and `_count_zcc_media` to recognize `themes.json` and bundled theme WebP files.

### 6.2 Inspect & Commit (`POST /api/import/inspect`, `POST /api/import/commit`)
- Extend `ImportEntityConflict.category` (`backend/app/schemas/import_export.py` and `frontend/src/types/importExport.ts`) to include `"theme"`. Match incoming theme names/IDs strictly against `user_themes` (never `BUILTIN_THEMES`) so `"overwrite"` can never target a read-only built-in preset.
- Extend `ImportInspectResponse` with `themes: list[ImportThemeSummary]` (id, name, description, color swatches preview, `images_count`, `images_bytes`, `will_strip_images_reason: Literal["uploads_disabled", "quota_exceeded"] | None`, conflict status against `user_themes`).
- Extend `ImportCommitRequest` with:
  - `activate_theme_id: str | None = None` (opt-in; never auto-activated unless caller passes it)
  - Reuse existing `conflict_strategies: dict[str, ImportConflictStrategy]` and `default_conflict_strategy` for theme conflict resolution (`"copy"` / `"overwrite"` / `"skip"`).
- Extend `ImportCommitResponse` with `imported_themes: list[str] = Field(default_factory=list)` (entity IDs matching sibling `imported_*` fields) and `activated_theme_id: str | None = None`, reusing existing `warnings: list[str]`.
- **Security & Graceful Fallback Rules:**
  - Validate every imported theme JSON strictly through `ThemeConfig` Pydantic models (rejecting invalid hexes, out-of-range sliders, unknown enums). Re-encode every imported theme image through `render_webp_bytes(..., square_crop=False, max_size=2560)` and write via `safe_resolve_asset_path(..., media_dir=repo.media_dir)` — never trusting raw archive paths or raw unvalidated image bytes.
  - On `"overwrite"` conflict for an existing custom theme, refcount-clean outgoing `image_asset_id`s and preserve `users.active_theme_id` if the overwritten theme was active.
  - **Two-stage quota budgeting in `commit_staged_import`:** Validate non-theme `total_media_bytes` (characters/worlds/personas) first with existing `413` enforcement; then budget theme WebP bytes separately against remaining headroom (`quota_bytes - used_bytes - non_theme_media_bytes`). If the importing user is non-admin and `!settings.allow_image_uploads`, **OR** if theme images exceed remaining headroom, drop theme images (`image_asset_id = None`), preserve every slot's `fallback_color`, commit the theme cleanly without raising `413`, and append a non-fatal warning to `warnings`.

---

## 7. Frontend Architecture, CSS Tokenization & Appearance Studio

### 7.1 Theme Runtime, `ThemeContext` & Zero-Flash Hydration
- `frontend/src/types/theme.ts`: Leaf TypeScript contracts mirroring `backend/app/schemas/theme.py`.
- `frontend/src/api/themes.ts`: Typed API client for `/api/themes*` and `/api/export/theme/*`.
- `frontend/src/providers/ThemeContext.tsx`: Theme provider/context (importing only `api`, `types`, and `utils` per `frontend/.dependency-cruiser.cjs`) managing theme library state, active theme application, and cache invalidation/refresh after Account Reset, Admin Media Purge, or `.zcc` import.
- `frontend/src/utils/themeRuntime.ts`:
  - `applyThemeToDocument(theme: ThemeRecord)`: sets CSS variables on `document.documentElement.style` (`--bg-deep`, `--bg-panel`, `--bg-card`, `--bg-card-hover` derived deterministically, `--border-subtle`, `--border-accent`, both `--accent-primary*` and `--accent-amber`/`--amber-*` from `colors.accent_primary`, both `--accent-secondary*` and `--accent-cyan`/`--cyan-*` from `colors.accent_secondary`, `--accent-error` + derived `--rose-*` triplet, `--font-display`, `--font-body`, `--radius-sm..xl`, `--card-surface-opacity`, `--theme-<slot>-bg-image`, `--theme-<slot>-fallback`, `--theme-<slot>-dim`, `--theme-<slot>-blur`, `data-theme-gradient`). Aliasing `--amber-*` and `--cyan-*` ensures all ~975 existing CSS and TSX chrome references re-theme cohesively without leaving sci-fi orange/cyan islands.
  - Syncs `<meta name="theme-color">` content to `theme.config.colors.bg_deep`.
  - `localStorage` cache (`cybercantina.active_theme.<userId>`) applied immediately on auth restore and cleared on logout, account reset, or Admin Media Purge so users never see a Sci-Fi flash on reload or stale 404 image URLs after purge.
- `frontend/src/utils/themeContrast.ts`: Pure WCAG relative-luminance & contrast-ratio calculator used both in tests and in the Appearance Studio to display contrast badges/warnings (`< 4.5:1` surface vs. text, `< 3.0:1` accent vs. surface).

### 7.2 CSS Tokenization, Warning Separation & Backdrop Isolation
- Declare all theme runtime tokens, defaults, and dedicated fixed semantic warning tokens (`--status-warning`, `--status-warning-bg`, `--status-warning-border`, `--status-warning-fg`) in `frontend/src/styles/00-tokens.css` so `npm --prefix frontend run css:audit` validates every `var(--*)` reference cleanly.
- Migrate warning alerts/badges (`AlertTriangle`, warning pills) and warm-amber scratchpad borders (`08-notes.css`) to `--status-warning*` so warning states never shift to periwinkle/pink under Anime or custom themes (`--provider-cyan-*` already uses raw `rgba(6, 182, 212, ...)` and stays untouched).
- Tokenize remaining hardcoded structural colors across `frontend/src/styles/` (particularly `04-chat-and-turns.css`, `05-composer-and-slash.css`, `06-inspector-and-lore.css`, `10-home.css`, `13-parties-and-map-search.css`, `14-story-and-bookmarks.css`), replacing fixed `#151c2c` / `#0f172a` / hardcoded navy-slate `rgba()` backgrounds with theme-aware CSS tokens (`color-mix(in srgb, var(--bg-card) calc(var(--card-surface-opacity) * 100%), transparent)` or surface tokens).
- Render background images using dedicated clipped backdrop layers (`position: absolute; inset: 0; overflow: hidden; pointer-events: none; z-index: 0`) with `transform: scale(1.06)` when `blur_px > 0`, fallback-tinted dim scrim, and image `onError` fallback to `fallback_color`:
  - `.home-screen` and `.chat-stage` are already `overflow: hidden` non-scrolling shells.
  - `.sidebar` and `.inspector` are restructured into non-scrolling flex shells (`overflow: hidden; position: relative;` on desktop, overridden by `position: fixed; top: 0; bottom: 0; height: 100dvh;` in `15-responsive.css` for `.sidebar--overlay` / `.inspector--overlay`) containing the clipped backdrop layer and an inner scroll wrapper (`flex: 1; min-height: 0; overflow-y: auto; position: relative; z-index: 1;`) so background images remain viewport-anchored during scrolling.
  - `.sidebar--rail` (collapsed icon rail mode in `AppSidebar.tsx`) hides the left-pane background image and renders clean `--bg-panel` / fallback tone.

### 7.3 Profile Appearance Studio (`ProfileAppearanceTab.tsx` & `ThemeSchematicPreview.tsx`)
- Add `"appearance"` as a top-level tab in `ProfileModal.tsx` (`Account | Appearance | Preferences`), always unlocked even when `allow_user_model_overrides` is `false`. Update `AppModals.tsx` to import `ProfileInitialTab` and pass `appSettings` into `ProfileModal`.
- **Theme Library Shelf:** Displays the 3 built-in presets + user's saved custom themes (`active` badge, 4-dot palette chip, `Apply`, `Duplicate & Customize`, `Export .zcc`, `Delete`), plus `+ New Theme` and `Import .zcc` buttons. Both `+ New Theme` and `Duplicate & Customize` persist the new custom theme immediately so it always has a valid `theme_id` for media uploads.
- **Interactive Schematic Preview (`ThemeSchematicPreview.tsx`):**
  - Switchable between **Home** and **Campaign** schematic views (lightweight miniature UI mockups driven by draft theme variables — never `transform: scale()` on live app screens).
  - Clickable regions on the schematic (`Main Canvas`, `Navbar / Panes`, `Cards / Turn Bubbles`, `Borders`, `Primary Accent`, `Secondary Accent`, `Hero Title & Icon`, and the 4 `Background Image` slots) highlight and focus the corresponding control group in the inspector panel alongside an accessible flat section list for mobile/keyboard users.
- **Controls Inspector:**
  - **Colors:** Curated dark swatches + native `<input type="color">` + hex input + live WCAG AA contrast warning badge (`< 4.5:1` surface vs. text, `< 3.0:1` accent vs. surface).
  - **Background Images (4 slots):** Marked explicitly in UI as **immediate media actions** (matching Character/World/Persona media tabs): current thumbnail/fallback preview, `Upload Image` (disabled with clear admin-policy tooltip when `!appSettings.allow_image_uploads`), `Clear Image`, quota usage hint, **Dim Overlay** slider (`0%–95%`), **Blur** slider (`0px–16px`), and **Fallback Color** picker. Uploading or clearing an image syncs only that slot's `image_asset_id`/`image_url` into the active draft without clobbering unsaved color/label edits.
  - **Atmosphere & Labels:** **Card Surface Opacity** slider (`55%–100%`), **Typography** segmented control (`Tech Sans`, `Fantasy Serif`, `Soft Sans`), **Corner Radius** (`Sharp`, `Balanced`, `Soft`), **Home Hero Title** (`<= 32` chars), **Home Hero Subtitle** (`<= 160` chars), and **Home Hero Icon** 10-icon picker grid.
- **Edit Lifecycle:** Explicit `Save`, `Save & Apply`, and `Discard` actions govern colors, dim/blur/fallback, atmosphere, and labels with dirty-state protection and an opt-in `Live Preview` toggle (temporarily previews unsaved edits on the live workspace and reverts cleanly on Discard or modal close).
- **Non-Stacking `.zcc` Modal Handoff & Bundle Wiring:** Clicking `Import .zcc` in `ProfileAppearanceTab` hands off cleanly via `AppModals.tsx` (closing `ProfileModal` before opening `ImportPreviewModal`, or lifting `ImportPreviewModal` to `AppModals.tsx` so two `useModalDialog` Escape handlers never stack), and `onImportSuccess` refreshes `ThemeContext` and applies `activated_theme_id` if returned. `HomeScreen.tsx` passes `themes` to `ExportBundleModal` and `frontend/src/utils/importExportLogic.ts` (`computeSuggestedBundleName`) handles theme-only and mixed bundles.
- **Home Hero Wiring (`HomeScreen.tsx`):** Render `activeTheme.config.labels.home_title`, `home_subtitle`, and `home_icon` instead of hardcoded `"Control Deck"` / `<Computer />`.

---

## 8. Acceptance Criteria

1. New users default to `builtin_scifi` with zero visual regression from current CyberCantina styling.
2. Any user (even when `allow_user_model_overrides = false`) can switch between Sci-Fi, Fantasy (*Candlelit Grimoire*), and Anime (*Sakura Twilight*) in 1 click from `Profile -> Appearance`, updating colors, typography, radii, `<meta name="theme-color">`, and Home hero copy/icon immediately and across page reloads.
3. Users can duplicate/create custom themes, click schematic regions (Home & Campaign) to customize the 6 semantic colors, card opacity, typography, radius, Home labels, and 4 background images (with dim/blur/fallback controls), preview live, and save/discard cleanly.
4. Uploaded background images are converted to WebP (`<= 2560px`), confined via `media_path.py`, counted against `user_media_quota_mb`, blocked with `403` when `allow_image_uploads = false` (non-admin), refcounted across duplicated themes, cleared cleanly by Admin Media Purge, and deleted on Account Reset.
5. Exporting/importing themes via standalone or bundled `.zcc` files preserves colors, atmosphere, labels, and images; importing onto an upload-disabled or quota-constrained account succeeds cleanly using each slot's `fallback_color` and surfaces a clear warning.
6. All backend (`ruff`, `tach`, `pytest`), frontend (`arch:check`, `css:audit`, `build`, `test`), and architecture doc (`generate_arch_docs.py --check`) checks pass.
