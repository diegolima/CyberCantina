---
feature: workspace-neuromancer-core
target_version: 0.108.0
epic: workspace-neuromancer
github_issue: 23
document_type: architecture
status: completed
last_updated: 2026-12-09
---

# Architecture Specification
## Global Companion Drawer, Health Gating & Role-Scoped Read/Explain (Phase 1)

**Status:** Draft (`TBD`)  
**Epic:** [workspace-neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#23](https://github.com/diegolima/CyberCantina/issues/23)

---

## 1. System Overview & Module Boundaries

Phase 1 introduces a parallel, workspace-scoped Neuromancer pipeline without touching Campaign GM Talk (`app.engine.gm_talk`, `app.engine.gm_tools`, `app.routers.campaign_routes.gm_routes`, `gm_chat_messages`, or `GmTalkDrawer.tsx`), except for reusing pure leaf markdown/filter/mechanics primitives (`ReasoningTagStreamFilter`, `strip_reasoning_blocks`, `app.engine.game_mechanics`, `GmMarkdown`, `MechanicsHelpButton`).

```
Frontend (AppShell)                               Backend (FastAPI)
───────────────────                               ─────────────────
HomeScreen / 6 Modals                             POST /api/workspace/gm/chat (SSE)
  │ (WorkspaceGmTriggerButton + Alt+Shift+N)      GET  /api/workspace/gm/status
  ▼                                               GET/DELETE /api/workspace/gm/messages
useWorkspaceGm.ts ──► api/workspaceGm.ts ────────►GET  /api/workspace/gm/mentions
  │ (combines backend status + LocalRelayContext)        │
  ▼                                                      ▼
WorkspaceGmDrawer.tsx (data-workspace-gm-drawer)  app.engine.workspace_gm
  │ (side-by-side >1100px; slide-over <=1100px)   ├── availability.py (ProbeService + local_relay_hub)
  └── useModalDialog.ts focus/Escape interop       ├── config_registry.py (strict RBAC allowlist)
                                                   ├── mentions.py
                                                   ├── context_builder.py
                                                   └── tools.py (4 read-only tools + token floor)
                                                         │
                                                         ▼
                                                  WorkspaceGmRepo (workspace_gm_messages)
```

---

## 2. Database Layer

### 2.1 Canonical Schema & Migration
1. **`backend/app/db/schema.sql`**: Add table and index:
   ```sql
   CREATE TABLE IF NOT EXISTS workspace_gm_messages (
       id TEXT PRIMARY KEY,
       user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
       role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
       content TEXT NOT NULL,
       active_context_json TEXT NULL,
       mentions_json TEXT NOT NULL DEFAULT '[]',
       sources_json TEXT NOT NULL DEFAULT '[]',
       proposals_json TEXT NOT NULL DEFAULT '[]',
       created_at TEXT NOT NULL
   );

   CREATE INDEX IF NOT EXISTS idx_workspace_gm_messages_user_created
       ON workspace_gm_messages(user_id, created_at ASC);
   ```
   - `proposals_json` is persisted as `'[]'` in Phase 1 so Phases 2–3 can attach batched checklist proposals directly to assistant messages without a schema rebuild.
2. **Append-only migration `backend/app/db/migrations/versions/m0004_workspace_gm_messages.py`**:
   - `MIGRATION = MigrationSpec(version="0004_workspace_gm_messages", name="create workspace_gm_messages table", up=_up, transactional=True)`
   - `_up(ctx)` executes `CREATE TABLE IF NOT EXISTS workspace_gm_messages ...` and `CREATE INDEX IF NOT EXISTS idx_workspace_gm_messages_user_created ...`.

### 2.2 Composed Sub-Repository
- **New file:** `backend/app/db/subrepos/workspace_gm.py` (`WorkspaceGmRepo`):
  - `list_workspace_gm_messages(user_id: str, *, limit: int = 100) -> list[WorkspaceGmMessage]` (returns chronological order).
  - `append_workspace_gm_message_pair(user_id, user_content, active_context, user_mentions, assistant_content, sources) -> tuple[WorkspaceGmMessage, WorkspaceGmMessage]` (atomic transaction, monotonic `created_at` guard matching `GmChatRepo`).
  - `clear_workspace_gm_messages(user_id: str) -> int` (returns deleted row count).
- **Wiring:**
  - Export `WorkspaceGmRepo` in `backend/app/db/subrepos/__init__.py`.
  - Forward methods on `ComposedRepoFacade` (`backend/app/db/subrepos/facade.py`).
  - Instantiate `self.workspace_gm = WorkspaceGmRepo(self.db)` in `CantinaRepository.__init__` (`backend/app/db/repository.py`).
  - In `reset_user_data` (`backend/app/db/repos/auth_users.py`), add `conn.execute("DELETE FROM workspace_gm_messages WHERE user_id = ?", (user_id,))` alongside `user_notes` cleanup (since `reset_user_data` keeps the `users` row and does not trigger `ON DELETE CASCADE`).

---

## 3. Backend Schemas, Engine & Router

### 3.1 Leaf Schemas (`backend/app/schemas/workspace_gm.py`)
Must remain a strict leaf module (`depends_on = ["app.config"]` via `app.schemas` in `tach.toml`):
- `WorkspaceGmActiveContextKind = Literal["world", "character", "persona", "note", "settings_section"]`
- `WorkspaceGmActiveContext(kind, id, label)`
- `WorkspaceGmMentionCategory = Literal["worlds", "characters", "personas", "notes", "settings", "mechanics"]`
- `WorkspaceGmMentionKind = Literal["world", "character", "persona", "note", "settings_section", "mechanic"]`
- `WorkspaceGmMentionRef(kind, id, label)`
- `WorkspaceGmMentionCandidate(kind, id, label, subtitle="")`
- `WorkspaceGmSourceRef(kind: WorkspaceGmMentionKind, id: str, label: str)`
- `WorkspaceGmMessage(id, user_id, role, content, active_context, mentions, sources, proposals=[], created_at)`
- `WorkspaceGmStatusResponse`:
  - `available: bool` (server-side availability; browser-relayed providers additionally return `provider_transport` and `relay_connected` so frontend combines with `LocalRelayContext` WebGPU/credential state)
  - `reason_code: Literal["ok", "no_model", "no_provider", "provider_disabled", "provider_unusable", "provider_unreachable", "provider_auth_error", "relay_disconnected", "unknown"]`
  - `detail: str` (curated user-facing message)
  - `gm_model_role: Literal["primary", "clerk"]`
  - `gm_model_name: str`
  - `gm_temperature: float`
  - `gm_max_tokens: int`
  - `gm_tools_enabled: bool`
  - `provider_id: str | None = None`
  - `provider_type: str | None = None`
  - `provider_transport: Literal["server", "browser_relay", "legacy"] = "server"`
  - `relay_connected: bool = False`
- `WorkspaceGmMessagesResponse(messages, status)`
- `WorkspaceGmChatRequest(message: str [1..4000], active_context: WorkspaceGmActiveContext | None = None, mentions: list[WorkspaceGmMentionRef] = [])`

### 3.2 Engine Package (`backend/app/engine/workspace_gm/`)
Register `app.engine.workspace_gm` in `backend/tach.toml` with explicit acyclic dependencies (`depends_on = ["app.config", "app.db", "app.engine.game_mechanics", "app.engine.gm_talk", "app.engine.llm_client", "app.providers", "app.schemas", "app.security"]` — strictly **no** `app.dependencies` or `app.routers`), and add `"app.engine.workspace_gm"` to `app.routers`'s `depends_on`. The router calls `resolve_effective_models` and passes `eff` / `gm_profile` into `availability.py` and `context_builder.py` so layering stays strictly bottom-up.

1. **`config_registry.py` (Single Source of Truth for Config RBAC & Redaction):**
   - Defines `ConfigSectionSpec(id, label, min_role: Literal["user", "admin"], summary, fields)`.
   - **User-accessible sections (`min_role="user"`):**
     - `profile_preferences`: `username`, `display_name`, `role`, `single_user_mode`, `effective_agent_dispatch_mode`, `effective_persona_disclosure_mode`, `effective_gm_model_role`, `effective_gm_temperature`, `effective_gm_max_tokens`, `effective_gm_tools_enabled`.
     - `user_model_settings`: Effective Actor/Clerk/Chapter model names, provider names/types (never `base_url` or secrets), `context_size`, `temperature`, `max_tokens`, `clerk_mirrors_actor`, `working_memory_turns`, `min_working_memory_turns`, `lod_summary_chunks`, `lod_importance_bonus`, `zone2_budget_share_pct`, `recall_budget_prose_tokens`, `recall_budget_cognition_tokens`, `max_scene_flags`, plus override permission status (`allow_user_model_overrides`, `allow_user_providers`, `has_override`).
     - `user_capabilities`: `allow_user_model_overrides`, `allow_user_providers`, `provider_credential_store`, `allow_image_uploads`, `allow_video_uploads`, `max_video_upload_mb`, `user_media_quota_mb`, `prompt_edit_permissions` (`storytelling`, `cognition`, `wizard`), `allow_offline_fallback` (explicitly noting Workspace Neuromancer requires a live provider).
   - **Admin-only sections (`min_role="admin"`):**
     - `gm_settings`: Global defaults for `gm_model_role`, `gm_temperature`, `gm_max_tokens`, `gm_tools_enabled`.
     - `memory_config`: Global `MemoryTierConfig` defaults.
     - `model_routing`: `enabled`, `fallback_rule_id`, `classifier_profile` (model + provider name only, no `base_url`), and per-rule summary (`id`, `name`, `enabled`, `condition`, `confidence_threshold`, `fast_trigger_keywords`, `fast_trigger_narrative_modes`, `scope`, `cooldown_turns`, `strict_no_primary_fallback`, `actor_profile.model`).
     - `server_policies`: `allow_self_registration`, `allow_user_model_overrides`, `allow_user_providers`, `provider_credential_store`, `agent_dispatch_mode`, `allow_offline_fallback`, `allow_image_uploads`, `allow_video_uploads`, `max_video_upload_mb`, `user_media_quota_mb`, `allow_user_prompt_storytelling`, `allow_user_prompt_cognition`, `allow_user_prompt_wizards`, `settings_revision`.
     - `chloromancer_settings`: `chloromancer_interval_minutes`, `inactive_user_purge_days`, plus recent `list_chloromancer_runs(limit=5)` read-only summary (status/timestamps/counts only, no trigger ability).
     - `embeddings_summary`: `mode`, `model`, `dimensions`, `provider_id` (no `base_url`), `stale_entries` count.
   - **Hard Blocklist:** Never reads or serializes `api_key`, `bearer_token`, `secret_enc`, `base_url`, `db_path`, `media_dir`, user lists, password hashes, or passkey credentials. Never reads `_redacted_for_user(settings)`.
   - Exposes `list_visible_config_sections(is_admin: bool)` and `read_config_section(section_id, *, user, eff, settings, repo)`.

2. **`availability.py`:**
   - `async def evaluate_workspace_gm_availability(*, repo, user, eff, gm_profile, gm_role, probe_if_needed: bool = False) -> WorkspaceGmStatusResponse`
   - Checks in order:
     1. Empty `gm_profile.model.strip()` -> `available=False, reason_code="no_model"`.
     2. `gm_profile.provider_id`:
        - If `None`: legacy fallback only if `gm_profile.base_url` is set; otherwise `no_provider`.
        - Fetch `record = repo.providers.get(gm_profile.provider_id)`. If missing -> `no_provider`.
        - Reuse `visibility_problem(record, user.id)` from `app.providers.resolver` (mapping `"not_visible"` -> `no_provider` so tenant existence is never leaked, `"disabled"` -> `provider_disabled`, `"byop_disabled"` / `"browser_storage_disabled"` -> `provider_unusable`, and also honoring already-resolved `gm_profile.resolved` / `eff.warnings` where appropriate).
        - **Browser-relayed providers** (`record.type in ("webgpu", "browser_ollama")` or `record.credential_storage == "browser"`): call `local_relay_hub.get_status(user.id)` (checking `relay_tab_context.get()` first if present in `tabs`, else any connected tab, matching `_pick_session`). If not connected -> `available=False, reason_code="relay_disconnected"`; for `webgpu`, inspect tab `webgpu_supported` / `webgpu_error` -> `provider_unusable` when `False`. Return `provider_transport="browser_relay"`, `relay_connected=...`.
        - **Server providers**: check `record.last_error_code` and `record.last_probed_at`. If `probe_if_needed` is True (e.g., `GET /status?probe=true` or pre-flight on `POST /chat` when `last_probed_at is None`), invoke `probe_service.probe(record, repo.providers, force=False)` (10s TTL cache, bounded 3s timeout), catching `ProbeRateLimited` cleanly and falling back to stored probe status / `provider_unreachable` with a curated message (never HTTP 500). Map `unauthorized`/`forbidden` -> `provider_auth_error`, unreachable -> `provider_unreachable`, reachable -> `available=True`.

3. **`mentions.py`:**
   - `search_workspace_gm_mentions(repo, *, user, eff, settings, category, q, limit)` returning `list[WorkspaceGmMentionCandidate]` across:
     - `worlds`: `repo.list_worlds(owner_id=user.id)`
     - `characters`: `repo.list_characters(owner_id=user.id)`
     - `personas`: `repo.list_personas(owner_id=user.id)`
     - `notes`: `repo.list_user_notes(user.id)`
     - `settings`: `list_visible_config_sections(is_admin=(user.role == "admin"))`
     - `mechanics`: `list_mechanics_articles()` / `search_mechanics_articles(q, limit=limit)` from `app.engine.game_mechanics`

4. **`context_builder.py`:**
   - Builds bounded `WorkspaceGmPreparedContext`:
     - System prompt defining Workspace Neuromancer's role (authoring assistant, settings advisor, mechanics expert), strict RBAC rules, read-only Phase 1 behavior (never claim to have saved edits), and untrusted-asset fencing instructions.
     - Compact workspace catalog summary (capped at e.g. 20 items per kind, names/IDs/short tags only, `<= 1800` chars).
     - Active modal context serialization (`active_context`) wrapped in `<untrusted_asset_data>` when it is an asset/note, or role-filtered JSON when it is a `settings_section`.
     - Pinned `@mentions` serialization (deduplicated against `active_context`, capped at `MAX_WORKSPACE_GM_PINNED_MENTIONS = 10`, truncated safely per item).
     - Bounded recent history (`workspace_gm_messages`, newest turns fitting within `history_budget_tokens` up to `MAX_WORKSPACE_HISTORY_MESSAGES = 12`).
     - Non-tool fallback block when `not gm_tools_enabled` (or when falling back on `ToolsUnsupportedError`): uses `has_inline_mechanics_trigger` / `search_mechanics_articles` + `format_mechanics_article_prompt_block` + `wrap_game_mechanics_section` from `app.engine.game_mechanics`, and appends active role-relevant config summary if the query touches settings/config.

5. **`tools.py`:**
   - `MAX_WORKSPACE_GM_TOOL_ROUNDS = 4`, `MAX_WORKSPACE_GM_TOOL_CALLS_PER_TURN = 6`.
   - 4 Phase 1 `LlmToolDefinition`s:
     - `list_workspace_assets(kind?, query?, limit?)`
     - `get_asset(kind, id_or_name, section?)` (`kind in ("world", "character", "persona", "note")`; for `world`, `section` can be `"overview" | "rules" | "lore" | "map"` so large worlds stay concise).
     - `get_config_section(section)` (enum constrained dynamically to `list_visible_config_sections(is_admin)` AND re-verified in the executor!).
     - `lookup_game_rules(query, limit?)` (delegates to `search_mechanics_articles` + `format_mechanics_tool_result` from `app.engine.game_mechanics`)
   - `_compute_tool_round_max_tokens(gm_profile: ModelProfile, estimated_prompt_tokens: int) -> int`:
     - Target floor: `min(max(int(gm_profile.max_tokens), 2048), 4096)`.
     - Clamp to `max(256, ctx_limit - estimated_prompt_tokens - 128)` when `gm_profile.context_size` is set, ensuring tight 4096-token contexts never fail with `prompt + max_tokens > context_size`.
   - Tool execution wraps untrusted asset fields in `<untrusted_asset_data>` markers and emits `WorkspaceGmSourceRef` chips for every consulted asset/section/mechanic.
   - Tool loop yields `("tool_status", ...)`, `("extra_sources", ...)`, `("final_text", ...)`, or `("fallback_stream", synthesis_messages)` (streaming synthesis with `gm_profile.max_tokens`, passing through `ReasoningTagStreamFilter`).

### 3.3 Router (`backend/app/routers/workspace_gm.py`)
- Mounted in `backend/app/main.py` (`app.include_router(workspace_gm_router)`).
- Endpoints:
  - `GET /api/workspace/gm/status` (`probe: bool = Query(default=False)`)
  - `GET /api/workspace/gm/messages`
  - `DELETE /api/workspace/gm/messages`
  - `GET /api/workspace/gm/mentions`
  - `POST /api/workspace/gm/chat` (`StreamingResponse`, `media_type="text/event-stream"`)
- Pre-flight in `POST /api/workspace/gm/chat`:
  - Resolves `eff = resolve_effective_models(current_user.id)` and `gm_profile, gm_role = resolve_gm_profile(eff)`.
  - Calls `evaluate_workspace_gm_availability(..., probe_if_needed=True)`. If `not status.available`, raises `HTTPException(status_code=409, detail=status.detail)` **before** starting the stream.
  - Inside `_sse_generator()`: sets `relay_user_context` + `relay_tab_context` in `try/finally`, wraps delegated async generators in `contextlib.aclosing(...)`, handles `ToolsUnsupportedError` cleanly with a `"notice"` SSE event + Read-Only fallback stream, and persists the `(user, assistant)` pair via `repo.append_workspace_gm_message_pair(...)`.
  - Never returns raw `str(exc)` in HTTP/SSE error payloads; sanitizes all dynamic log values with `sanitize_log_value`.

---

## 4. Frontend Layer

### 4.1 Leaf Types, API Client & Pure Helpers
1. **`frontend/src/types/workspaceGm.ts`** (re-exported via `frontend/src/types/index.ts`):
   - Mirrors backend DTOs (`WorkspaceGmActiveContext`, `WorkspaceGmMentionCategory`, `WorkspaceGmMentionRef`, `WorkspaceGmMentionCandidate`, `WorkspaceGmSourceRef`, `WorkspaceGmMessage`, `WorkspaceGmStatusResponse`, `WorkspaceGmMessagesResponse`, `WorkspaceGmAvailability`).
2. **`frontend/src/api/workspaceGm.ts`** (re-exported via `frontend/src/api/index.ts`):
   - `getWorkspaceGmStatus(probe?: boolean)`
   - `getWorkspaceGmMessages()`
   - `clearWorkspaceGmMessages()`
   - `searchWorkspaceGmMentions(params)`
   - `streamWorkspaceGmChat(body, handlers, signal?)` (reusing SSE line/event parsing conventions from `frontend/src/api/gm.ts`).
3. **`frontend/src/utils/workspaceGmHelpers.ts`** (pure, unit-testable in Node-only Vitest):
   - `computeWorkspaceGmAvailability(backendStatus, relayState)`: merges backend status with `LocalRelayContext` (`wsState`, `allProviders`, `webgpuSupported`, `webgpuError`) and `hasBrowserCredential` (`Boolean(getProviderCredential(userId, providerId))` for `credential_storage === "browser"`) plus `canConfigureProviders` (`currentUser.role === "admin" || allowUserProviders`) into `{ available, label, reasonDetail, actionKind: "providers" | "guided_setup" | null }`.
   - `shouldToggleWorkspaceGmShortcut(event)`: returns `true` for `Alt+Shift+N` (case-insensitive `event.key === "n" || event.key === "N"`, `event.altKey && event.shiftKey && !event.ctrlKey && !event.metaKey`), ignoring editable elements (`INPUT`, `TEXTAREA`, `SELECT`, `isContentEditable`) and blocking modal markers (`[data-workspace-gm-shortcut-blocked="true"]` on Auth/DeleteConfirmation).
   - `detectWorkspaceGmMentionTrigger(...)` & `WORKSPACE_GM_MENTION_CATEGORIES` (supporting `worlds`, `characters`, `personas`, `notes`, `settings`, `mechanics`).
   - `buildModalActiveContext(...)` helpers for each of the 6 supported modals.
4. **`frontend/src/utils/campaignLayout.ts`**: Update `getShellClassNames(...)` (or add optional `workspaceGmOpen?: boolean`) so `.app-shell--workspace-gm-open` is applied cleanly on both Home and Campaign views.

### 4.2 `useWorkspaceGm` Hook & `useModalDialog` Interop
- **`frontend/src/hooks/useWorkspaceGm.ts`** (imports only `api`, `types`, `utils`, `local/credentialVault`, `providers` — zero `components` imports per `no-hooks-to-components`):
  - State: `isOpen`, `isExpanded`, `activeContext`, `messages`, `status`, `isLoading`, `isStreaming`, `streamingText`, `streamingSources`, `toolStatus`, `toolNotice`, `error`, `clearConfirm`, `isClearing`.
  - Methods: `openDrawer(context?)`, `closeDrawer()`, `toggleDrawer(context?)`, `setActiveContext`, `clearActiveContext()`, `clearActiveContextIfMatch(kind, id?)`, `sendMessage(text, mentions)`, `stopStreaming()`, `clearChat()`, `refreshStatus(probe?)`.
  - Reads `hasBrowserCredential` via `getProviderCredential(currentUser.id, status.provider_id)` from `frontend/src/local/credentialVault.ts` (permitted by `.dependency-cruiser.cjs`) and passes it to `computeWorkspaceGmAvailability`.
  - Registers `useOverlayBackHandler({ id: "workspace-gm-drawer", isOpen, onClose: closeDrawer, priority: 10 })` so browser/PWA Back closes the drawer before underlying base modals.
  - Refreshes status automatically when `currentUser`, `profileModels`, `appSettings`, `ProfileModal`/`AdminModal` close, or `LocalRelayContext` `wsState` / `allProviders` / `webgpuSupported` changes (using granular destructured dependencies + latest-value refs).
  - Global `Alt+Shift+N` `keydown` listener when `currentUser` is authenticated.
- **`frontend/src/hooks/useModalDialog.ts`:**
  - Add optional `companion?: boolean` (`default: false`) to `UseModalDialogOptions`; store `{ id: string; companion: boolean }` entries in `openDialogStack`.
  - `WorkspaceGmDrawer` passes `companion: true` so `openDialogStack` governs `Escape` precedence uniformly across base modals, the companion drawer, AND higher-priority blocking modals (`DeleteConfirmationModal`, `NavigationGuardModal`, `AdminModal` purge confirm) opened *after* the drawer.
  - In `handleKeyDown` `Tab` handling: if `document.activeElement` is inside `[data-workspace-gm-drawer="true"]` and the topmost `openDialogStack` entry is either the companion drawer or below it (i.e., no higher-priority blocking modal opened above the drawer), allow free `Tab` inside the drawer without yanking focus back to the underlying modal.

### 4.3 Components & Modal Integration
- **`frontend/src/components/workspaceGm/`:**
  - `WorkspaceGmTriggerButton.tsx`: Compact violet-accented Compass/Sparkles trigger button supporting `variant="home" | "modal-header"` + disabled tooltip/actionable popover linking to Providers / Guided Setup (gated on `canConfigureProviders`).
  - `WorkspaceGmMentionPopover.tsx`: Reusable category/candidate popover for `@worlds:`, `@characters:`, `@personas:`, `@notes:`, `@settings:`, `@mechanics:`.
  - `WorkspaceGmDrawer.tsx`: Docked companion drawer (`data-workspace-gm-drawer="true"`, `role="complementary"`, `aria-label="Neuromancer — Workspace"`), calling `useModalDialog({ isOpen, onClose, dialogRef, companion: true })` and rendering:
    - Header: `"Neuromancer · Workspace"` badge, dismissible `activeContext` pill, GM model/tools pill, `MechanicsHelpButton` (`topicId="gm-neuromancer"`, gated by `onOpenMechanicsHelp={bundle ? shellModals.handleOpenMechanicsGuide : undefined}`), Clear Chat (2-step), Expand/Collapse, Close (`Escape`).
    - Inline Read-Only Advisory notice when `!toolsEnabled` or fallback notice fires.
    - Message feed reusing `<GmMarkdown />`, clickable `mechanic` source chips when `onOpenMechanicsHelp` is present (non-interactive badges when on Home), and strict Phase 1 read/explain behavior (no edit buttons).
    - Composer with `@` button, `WorkspaceGmMentionPopover`, pinned mention chips, Send/Stop.
- **Trigger wiring across Home + 6 Modals (watching `code_budget_baseline.json` caps!):**
  - `HomeScreen.tsx` (baseline `946 LOC`), `NotesDrawer.tsx` (`974 LOC`), `PersonaEditorModal.tsx` (`1426 LOC`), `CharacterInspectorModal.tsx` (`1047 LOC`) are **grandfathered** in `scripts/code_budget_baseline.json`. Pass a single `workspaceGmTrigger?: React.ReactNode` prop slot into those components (rendered in the top bar / `.modal-header`) and trim equivalent minor redundant whitespace/lines if needed so `scripts/check_code_budgets.py --check` stays strictly at or below each file's baseline LOC.
  - `WorldInspectorModal` (`WorldInspectorChrome.tsx`): render the trigger **only** when `mode === "inspector"` (omit on `"campaign"` and `"wizard"`).
  - `ProfileModal.tsx` and `AdminModal.tsx`: render the trigger in `.modal-header` right beside the Close button, passing active tab/section as context (`profile_preferences` / `user_model_settings` for Profile; `server_policies` / `gm_settings` / `chloromancer_settings` etc. for Admin). Clear matching `activeContext` when the pinned modal closes.

### 4.4 Styles (`@layer` Cascade)
- Add `--workspace-gm-width: 420px;` to `frontend/src/styles/00-tokens.css`.
- Create `frontend/src/styles/05e-workspace-gm-drawer.css` (`<= 900 LOC`) imported in `frontend/src/styles.css` inside `@layer features` right after `05c-gm-proposals-and-routing.css`. Include **only** CSS classes actively referenced by Phase 1 TSX (no speculative Phase 2/3 proposal classes that would trip `frontend/scripts/audit-css.mjs`).
  - Desktop (`@media (min-width: 1101px)` matching `TABLET_MAX_WIDTH = 1100`): `.workspace-gm-drawer` is `position: fixed; top: 0; right: 0; bottom: 0; width: var(--workspace-gm-width, 420px); z-index: 60;` and `.app-shell--workspace-gm-open .modal-backdrop { padding-right: calc(var(--workspace-gm-width, 420px) + 12px); }` plus `.app-shell--workspace-gm-open .home-screen { padding-right: var(--workspace-gm-width, 420px); }` so Home and open modals remain completely unobstructed.
- Update `frontend/src/styles/15a-responsive-shell-and-mobile.css` (`@media (max-width: 1100px)`): full-height slide-over (`width: min(100vw, 440px); z-index: 160;`) and restore full-width `.modal-backdrop` / `.home-screen` padding.
