---
feature: audit-ui-themes
target_version: 0.60.1
document_type: review
status: completed
last_updated: 2026-11-30
---

# Architectural Review — UI Themes Adversarial Audit Remediation (`v0.60.1`)

## Traps & Mitigations

### 1. Fixed Modal Containing Blocks vs. Child Layering Selectors
- **Trap:** Both `HomeScreen.tsx` and `ChatStage.tsx` render `<div className="modal-backdrop">` dialogs directly inside `.home-screen` and `.chat-stage`. Using `.container > :not(.theme-pane-backdrop) { position: relative; z-index: 1; }` gives every direct child `position: relative` and `z-index: 1`, which overrides `.modal-backdrop`'s stylesheet `position: fixed; z-index: 50;` (equal specificity `(0,2,0)` or higher beats `(0,1,0)`, placing modals below `.home-navbar` or trapping them in flex layout) and demotes `.composer-bar` from `z-index: 25` to `z-index: 1`.
- **Mitigation:** Remove the `:not(.theme-pane-backdrop)` wildcard child rules completely. Set `position: relative` on explicit content containers only (`.home-navbar` `z-index: 10`, `.home-body` `z-index: 1`, `.stage-header` `z-index: 2`, `.chat-stage-feed-region` `z-index: 1`), leaving `.composer-bar`, `.modal-backdrop`, and fixed overlays completely untouched. Verify via Playwright computed-style assertions (`position === "fixed"`, `zIndex === "50"` on `.modal-backdrop`, `zIndex === "25"` on `.composer-bar`).

### 2. Non-Reentrant `get_user_media_lock` & Event-Loop Offloading
- **Trap:** `get_user_media_lock(user_id)` returns a non-reentrant `threading.Lock()`. Holding it around slow CPU work (`render_webp_bytes`) blocks concurrent requests for that user, and calling a helper inside `router` or `import_export_service` that also acquires the lock deadlocks.
- **Mitigation:**
  - Keep `render_webp_bytes` outside `get_user_media_lock` via `await asyncio.to_thread(...)`.
  - Wrap `duplicate_theme`, `delete_theme`, and `clear_theme_background` router endpoints inside `with get_user_media_lock(current_user.id):`; keep repository methods in `ThemesMixin` lock-free so callers compose locks cleanly at the router/service boundary without re-entry risk.
  - Note: FastAPI `def` (sync) handlers run in AnyIO's threadpool automatically (`with get_user_media_lock` is safe); `async def` handlers (`upload_theme_background`, `commit_staged_import`) acquire `get_user_media_lock` only inside `asyncio.to_thread(...)` synchronous worker blocks.

### 3. `.zcc` Theme Media Deduplication & Outgoing Overwrite Credits
- **Trap:** When a `.zcc` theme reuses the same `media/themes/<id>.webp` file across multiple slots (e.g., created via theme duplication), pre-rendering per `(t_idx, slot)` creates redundant WebP blobs and registers duplicate `media_assets` rows, double-charging quota. Meanwhile, overwriting an existing theme with an unshared (`refcount == 1`) slot image should credit those replaced bytes toward headroom—except `refcount == 1` only applies when no other custom theme (and no other kept slot outside the overwritten theme) references that asset!
- **Mitigation:**
  - Pre-render unique `zip_member` strings once (`pre_rendered_by_member: dict[str, bytes]`), capping raw ZIP entry `file_size <= 20 * 1024 * 1024`, catching decode errors gracefully per member so corrupt images downgrade cleanly to `fallback_color` with a warning.
  - Inside `get_user_media_lock`: compute unshared bytes freed by `overwrite` targets (checking total references across all existing themes minus references inside the overwritten theme itself — i.e., if an outgoing asset is referenced solely by the theme being overwritten, its disk size is freed on commit), check `theme_media_bytes > remaining_headroom + overwrite_freed_bytes`, write each unique `zip_member` once per theme, register 1 `media_assets` row (`tbg_*`), and map all slots referencing that member to the single `asset_id`.

### 4. Profile Modal Dirty Guard Wiring Without Double-Registration
- **Trap:** Calling `useOverlayBackHandler({ id: "profile-modal", ... })` inside `ProfileModal.tsx` when `AppModals.tsx` already registers `"profile-modal"` would push duplicate overlay entries onto `NavigationHistoryContext`.
- **Mitigation:** Propagate `onAppearanceDirtyChange` from `ProfileAppearanceTab` -> `ProfileModal` -> `AppModals`, pass `isDirty: appearanceDirty` to the existing `"profile-modal"` `useOverlayBackHandler` in `AppModals.tsx`, and pass `requestProfileClose` as `ProfileModal.onClose`. Also render `<ImportPreviewModal>`'s `"theme-import-modal"` back-handler cleanly in `AppModals.tsx`.
