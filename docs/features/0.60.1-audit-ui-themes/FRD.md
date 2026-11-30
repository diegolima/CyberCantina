---
feature: audit-ui-themes
target_version: 0.60.1
document_type: frd
status: completed
last_updated: 2026-11-30
---

# Feature Requirements Document — UI Themes Adversarial Audit Remediation (`v0.60.1`)

## 1. Purpose

Following deployment of `v0.60.0` (`0.60.0-ui-themes`), an adversarial code, security, concurrency, and CSS stacking audit identified five concrete defects across CSS layout containment, backend input hardening, concurrent media governance, `.zcc` theme import/export edge cases, and Appearance Studio state handling. This package fixes every identified issue strictly within existing scope, with zero feature expansion.

## 2. Audit Findings & Requirements

### Finding 1 — Fixed Modals & Full-Screen Overlays Trap/Demotion in CSS Stacking Rules
- **Defect:** `10-home.css` introduced `.home-screen > :not(.theme-pane-backdrop) { position: relative; z-index: 1; }` and `04-chat-and-turns.css` introduced `.chat-stage > :not(.theme-pane-backdrop) { position: relative; z-index: 1; }`. Direct child modals rendered inside `HomeScreen` (`ExportBundleModal`, `ImportPreviewModal`, `HomeEntityPickerModal`) and `ChatStage` (`AgentChangesModal`, `ContextHealthModal`) carry `.modal-backdrop { position: fixed; z-index: 50; }`, and `HomeScreen`'s drag-drop overlay carries `position: fixed; z-index: 9999`. The broad `:not(.theme-pane-backdrop)` rule matches those overlays too: `position: relative` overrides `position: fixed` (breaking fullscreen overlay centering and turning them into in-flow boxes clipped by `.home-screen { overflow: hidden }` / `.chat-stage { overflow: hidden }`), and `z-index: 1` overrides `.composer-bar { z-index: 25 }` on `ChatStage`.
- **Requirement:** Remove both `:not(.theme-pane-backdrop)` wildcard child rules and explicitly scope `position: relative; z-index` strictly to layout wrappers (`.home-navbar` `position: relative; z-index: 10`, `.home-body` `position: relative; z-index: 1`, `.stage-header` `position: relative; z-index: 2`, `.chat-stage-feed-region` `position: relative; z-index: 1`), preserving `position: fixed; z-index: 50` on `.modal-backdrop` and `z-index: 25` on `.composer-bar`.

### Finding 2 — Error Accent Protection & Label Sanitization Gaps
- **Defect:**
  1. `ThemeColors` allows any `#RRGGBB` value for `accent_error` via API `POST`/`PUT /api/themes` or `.zcc` import, letting crafted payloads camouflage `--accent-rose` / `--accent-error` (used for destructive buttons and error banners) as background hexes or green. `themeRuntime.ts` also applies `colors.accent_error` verbatim from API responses or `localStorage`.
  2. `ThemesMixin` (`create_user_theme`, `duplicate_theme`, `update_user_theme`) and `_inspect_zcc_archive` accept raw `name` and `description` strings without passing them through `_sanitize_plain_label`, so direct repository callers (including `.zcc` import) can store raw `<script>`/HTML tags or control characters.
  3. `_serialize_theme_for_zcc` checks `asset.get("entity_scope") == "theme"` without verifying `asset.get("owner_id") == owner_id`.
- **Requirement:** Clamp `accent_error` on both backend (`ThemeColors`) and frontend (`themeRuntime.ts`) to the three dark-calibrated built-in error reds (`#f43f5e`, `#e11d48`, `#ef4444`), defaulting any other value to `#f43f5e`; sanitize `name` and `description` via `sanitize_plain_label` at the repository boundary and `_inspect_zcc_archive` (rejecting empty sanitized names); and enforce `asset.get("owner_id") == owner_id` in `_serialize_theme_for_zcc`.

### Finding 3 — Media Lock Races & Quota Double-Counting During Theme Operations / `.zcc` Import
- **Defect:**
  1. `POST /api/themes/{id}/duplicate`, `DELETE /api/themes/{id}`, and `DELETE /api/themes/{id}/backgrounds/{slot}` mutate `user_themes` and `media_assets` refcounts without acquiring `get_user_media_lock(current_user.id)`, racing concurrent uploads on the same user.
  2. In `commit_staged_import`: (a) blocking `render_webp_bytes` runs directly on the FastAPI event loop instead of `asyncio.to_thread` and without an image member size cap (`20 MB`), and any corrupt image file aborts the entire `.zcc` bundle instead of degrading to `fallback_color`; (b) identical `bundled_image` ZIP members referenced by multiple slots in a theme are re-encoded and registered as separate `media_assets` rows (double-charging quota); (c) overwriting a conflicting theme does not credit unreferenced (`refcount == 1`) outgoing assets toward remaining quota headroom; and (d) the quota check lock exits before theme files/rows are written and DB-committed.
- **Requirement:** Serialize `duplicate_theme`, `delete_theme`, and `clear_theme_background` under `get_user_media_lock(current_user.id)`; deduplicate `zip_member` rendering via `asyncio.to_thread` with a `20 MB` cap and per-member graceful fallback to `fallback_color` + warning; hold `get_user_media_lock(actor_user.id)` across the theme headroom check (crediting refcount-1 outgoing assets on `overwrite`) and disk/DB commit; and reuse a single `media_assets` row per deduplicated `zip_member` within a theme.

### Finding 4 — `.zcc` Theme Conflict Matching & `skip` Semantics Bugs
- **Defect:**
  1. In `commit_staged_import`, `if strategy == "skip": continue` runs *before* checking whether the incoming theme actually conflicts with an existing user theme (`existing_match`). When `default_conflict_strategy == "skip"`, every non-conflicting incoming theme is silently skipped!
  2. `_inspect_zcc_archive` produces `incoming_id=t_id` (which is `""` for themes without an ID, causing empty conflict strategy keys in `ImportPreviewModal`) while `theme_conflict_map` uses `t_id or t_name`.
  3. `_inspect_zcc_archive` and `commit_staged_import` use subtly different list ordering / matching helpers rather than a shared ID-first, case-insensitive-name fallback helper.
- **Requirement:** Match conflicts using one shared helper (`id` first, case-insensitive `name` second); emit `incoming_id=t_id or t_name` in `_inspect_zcc_archive`; and only skip an incoming theme in `commit_staged_import` when `existing_match is not None and strategy == "skip"`.

### Finding 5 — Appearance Studio Schematic `<img>` Consistency, Empty Label Validation, Quota Refresh & Dirty Close Guard
- **Defect:**
  1. `ThemeSchematicPreview.tsx` renders slot backgrounds with inline CSS `backgroundImage: \`url(${...})\`` instead of `<img>` elements with `onError` fallback and `blur` overscan scaling, diverging from `ThemePaneBackdrop`.
  2. `ProfileAppearanceTab.handleSave` does not pre-validate empty whitespace `draft.name`, `home_title`, or `home_subtitle` before hitting the API, does not refresh displayed `user.media_bytes_used` immediately after background upload/clear/delete, and leaves `dirty` unguarded if the user closes `ProfileModal`.
- **Requirement:** Switch `ThemeSchematicPreview.tsx` to `<img>` backdrop elements with per-slot error fallback and blur scaling; validate non-empty trimmed name/hero labels client-side before saving; refresh user profile quota stats after immediate media mutations or theme deletion; reset `livePreview` when switching theme cards; and wire `appearanceDirty` to `AppModals`' existing `profile-modal` `useOverlayBackHandler` guard.
