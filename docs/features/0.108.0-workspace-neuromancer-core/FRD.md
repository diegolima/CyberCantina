---
feature: workspace-neuromancer-core
target_version: 0.108.0
epic: workspace-neuromancer
github_issue: 23
document_type: frd
status: completed
last_updated: 2026-12-09
---

# Feature Requirements Document (FRD)
## Global Companion Drawer, Health Gating & Role-Scoped Read/Explain (Phase 1)

**Status:** Draft (`TBD`)  
**Epic:** [workspace-neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#23](https://github.com/diegolima/CyberCantina/issues/23)  
**Scope:**
- **Backend:** `backend/app/db/schema.sql`, `backend/app/db/migrations/versions/m0004_workspace_gm_messages.py`, `backend/app/db/subrepos/{workspace_gm,facade,__init__}.py`, `backend/app/db/repos/auth_users.py`, `backend/app/db/repository.py`, `backend/app/schemas/workspace_gm.py`, `backend/app/engine/workspace_gm/{__init__,availability,config_registry,context_builder,mentions,tools}.py`, `backend/app/routers/workspace_gm.py`, `backend/app/main.py`, `backend/tach.toml`, `backend/app/reference/game_mechanics_catalog.json`
- **Frontend:** `frontend/src/types/{workspaceGm,index}.ts`, `frontend/src/api/{workspaceGm,index}.ts`, `frontend/src/utils/{workspaceGmHelpers,campaignLayout}.ts`, `frontend/src/hooks/{useWorkspaceGm,useModalDialog}.ts`, `frontend/src/components/workspaceGm/{WorkspaceGmDrawer,WorkspaceGmMentionPopover,WorkspaceGmTriggerButton,index}.tsx`, `frontend/src/components/{HomeScreen,AppModals,PersonaEditorModal,NotesDrawer}.tsx`, `frontend/src/components/auth/{ProfileModal,AdminModal}.tsx`, `frontend/src/components/character/CharacterInspectorModal.tsx`, `frontend/src/components/world/inspector/{WorldInspectorChrome,worldInspectorActions}.ts`, `frontend/src/components/world/WorldInspectorModal.tsx`, `frontend/src/components/world/mechanics/mechanicsCatalog.ts`, `frontend/src/App.tsx`, `frontend/src/styles.css`, `frontend/src/styles/{00-tokens,05e-workspace-gm-drawer,15a-responsive-shell-and-mobile}.css`

---

## 1. Problem Statement & Epic Context

Neuromancer (GM Talk) currently exists exclusively inside an active campaign's `ChatStage` (`backend/app/routers/campaign_routes/gm_routes.py`, `frontend/src/components/chat/GmTalkDrawer.tsx`) and is tightly bound to a `campaign_id` and active timeline branch (`gm_chat_messages`). Players and admins outside a campaign have no conversational assistant to:
- Audit, summarize, or brainstorm improvements for saved **Worlds**, **Characters**, **Personas**, and **Notes** in their workspace library,
- Ask CyberCantina simulation or UI configuration questions while browsing the **Home screen**, **User Profile**, or **Admin Settings**, or
- Inspect active configuration values safely within their role permissions.

Phase 1 ([#23](https://github.com/diegolima/CyberCantina/issues/23)) of [Epic: Global Workspace Neuromancer](../../epics/workspace-neuromancer.md) establishes the complete out-of-campaign companion foundation:
1. A persistent, right-side docked **Workspace Neuromancer** companion drawer mounted at `AppShell` level.
2. Entry triggers on `HomeScreen`, inline header buttons inside the 6 supported modals, and a global keyboard shortcut (`Alt+Shift+N`), with automatic active-modal context pinning.
3. Strict separation from Campaign GM Talk (`gm_chat_messages` / `ChatStage`).
4. Health-gated availability driven by the effective GM model (`resolve_gm_profile(eff)`, honoring `gm_model_role`: `primary` or `clerk`) across both server-side probes and browser-relayed WebGPU/local providers.
5. Role-scoped read/explain tools (`list_workspace_assets`, `get_asset`, `get_config_section`, `lookup_game_rules`), `@mentions`, and a bounded Read-Only Advisory fallback when `gm_tools_enabled` is `False` or `ToolsUnsupportedError` occurs.

### Deferred to Later Epic Phases & Explicit Non-Goals
- **Deferred to Phase 2 ([#24](https://github.com/diegolima/CyberCantina/issues/24)):** Asset authoring write proposals (`propose_asset_changes`, `propose_note_change`), the Batched Checklist Proposal Card (diffs, checkboxes, inline text editing), dirty-modal apply guard, clean-modal auto-sync, and atomic CoW-fork commits.
- **Deferred to Phase 3 ([#25](https://github.com/diegolima/CyberCantina/issues/25)):** Configuration change proposals (`propose_config_changes`), coupled-field validation, `settings_revision` concurrency, and Profile/Admin live refresh.
- **Explicit Epic Non-Goals (Never in Scope):** Editing Prompt Presets, System Prompts, or UI Themes; mutating World map topology (`locations`/`containers`/`edges` structure or coordinates — read-only inspection only); media/portrait/video modifications; entity deletion; `allow_offline_fallback` canned replies; exposing or mutating secrets/API keys, provider endpoint URLs, user accounts/passwords/passkeys, or destructive admin operations (purges, `browser_only` credential wipes, manual Chloromancer runs, embedding reindexing).

---

## 2. User Stories & Acceptance Criteria

### US1 — Home Screen Launch & Effective GM Model Availability Gate
- **As a user on the Home screen**, I see a **Neuromancer** button in the `HomeScreen` top navigation bar (alongside Notes / Admin / Profile).
- **Acceptance Criteria:**
  1. Availability gates on the **effective GM model** (`resolve_gm_profile(eff)` — honoring `gm_model_role: "primary" | "clerk"` and `clerk_mirrors_actor`), **not** unconditionally on `actor_profile`.
  2. When the effective GM model has a non-empty model identifier AND its provider is healthy (server provider reachable/usable via `ProbeService` / stored probe status, or browser-relayed `webgpu`/`browser_ollama`/`credential_storage="browser"` provider ready via `LocalRelayContext`), clicking the button opens the Workspace Neuromancer drawer.
  3. When unconfigured or unhealthy (e.g., no model/provider configured, provider disabled, server probe failed, WebGPU unsupported/error, browser relay disconnected, or missing browser credential), the button remains **visible but disabled** (`disabled`), shows a clear tooltip or status popover explaining the exact reason, and—only when `currentUser.role === "admin" || allowUserProviders`—offers an actionable jump to **Providers** or **Guided Setup** (`onOpenProviders` / `onOpenGuidedSetup`); otherwise it shows a static hint (*"Ask your administrator to configure a healthy model provider"*).
  4. `allow_offline_fallback` is **never** used for Workspace Neuromancer; `POST /api/workspace/gm/chat` also enforces availability server-side (returning `HTTP 409 Conflict` with curated static detail if unavailable).
  5. Note: `webgpu` and `aihorde` raise `ToolsUnsupportedError` in `llm_client.complete_with_tools` and therefore operate cleanly in Read-Only Advisory Mode even when `gm_tools_enabled=True`.

### US2 — Global Modal Launch, Context Pinning & Keyboard Shortcut
- **As a user inspecting a World, Character, Persona, Note, Profile, or Admin modal**, I can open Workspace Neuromancer directly from that modal and immediately ask questions about what I am looking at.
- **Acceptance Criteria:**
  1. An inline header icon button (`WorkspaceGmTriggerButton`, matching modal header button styling — never a floating bottom-right FAB) renders in the header of:
     - `WorldInspectorModal` **only when `mode === "inspector"`** (omitted for `mode === "campaign"` and `mode === "wizard"`),
     - `CharacterInspectorModal`,
     - `PersonaEditorModal`,
     - `NotesModal`,
     - `ProfileModal`,
     - `AdminModal`.
  2. Launching Neuromancer from any of these modals opens the drawer and **automatically pins that modal's subject** as `active_context` (e.g., `{ kind: "world", id, label }`, `{ kind: "character", id, label }`, `{ kind: "persona", id, label }`, `{ kind: "note", id, label }`, `{ kind: "settings_section", id: "profile_preferences" | "user_model_settings" | ... , label }`), displayed as a dismissible active-context pill in the drawer header.
  3. Clicking a modal's Neuromancer button sets/updates `active_context`; closing the pinned modal automatically clears that modal's `active_context` so closed or deleted entities never stay falsely pinned. Switching tabs inside Profile/Admin does not unexpectedly overwrite a manually dismissed pin unless the user re-clicks the modal's Neuromancer trigger.
  4. Pressing **`Alt+Shift+N`** toggles the Workspace Neuromancer drawer globally when authenticated (on Home or while a supported modal is open), and is ignored whenever keyboard focus is inside an `<input>`, `<textarea>`, `<select>`, `[contenteditable="true"]`, or an unsupported blocking dialog (e.g., Auth/Setup/DeleteConfirmation).

### US3 — Strict Separation from Campaign GM Talk
- **As a player inside an active campaign**, opening `ProfileModal`, `AdminModal`, or `NotesModal` lets me consult Workspace Neuromancer about settings or notes without polluting my campaign's story or GM Talk branch.
- **Acceptance Criteria:**
  1. Workspace Neuromancer displays a distinct **`Neuromancer · Workspace`** header identity (with a read-only/advisory mode badge when applicable) and persists messages to `workspace_gm_messages` (never `gm_chat_messages`).
  2. Campaign `ChatStage` and `GmTalkDrawer` remain completely untouched; campaign-mode `WorldInspectorModal` (`mode === "campaign"`) does not display the Workspace Neuromancer button.
  3. Opening `ProfileModal`, `AdminModal`, or `NotesModal` while a campaign is active still renders the Workspace Neuromancer header button and opens the `AppShell`-level Workspace Neuromancer drawer cleanly.

### US4 — Docked Companion Drawer Layout, Back Stack & Modal Focus/Escape Interop
- **As a desktop or mobile user**, opening Workspace Neuromancer alongside a modal never blocks modal form fields, Save/Cancel footers, or keyboard navigation.
- **Acceptance Criteria:**
  1. Mounted once at `AppShell` (`frontend/src/App.tsx`).
  2. Breakpoints align strictly with `frontend/src/utils/campaignLayout.ts` (`TABLET_MAX_WIDTH = 1100`): on desktop (`> 1100px` / `min-width: 1101px`), `.app-shell--workspace-gm-open` shifts both `.modal-backdrop` (`padding-right: calc(var(--workspace-gm-width, 420px) + 12px)`) and `.home-screen` (`padding-right: var(--workspace-gm-width, 420px)`) so the docked right-side drawer (`420px` wide) never obscures Home top-bar actions, Home cards, modal inputs, or modal Save/Cancel footers.
  3. On viewports `<= 1100px` (`max-width: 1100px`), the drawer renders as a full-height slide-over sheet (`width: min(100vw, 440px)`).
  4. Registers with `useOverlayBackHandler` (`priority: 10`, higher than base modals) so browser/PWA Back closes Workspace Neuromancer before closing an underlying modal.
  5. `useModalDialog` (`frontend/src/hooks/useModalDialog.ts`) supports stack-aware `companion?: boolean` semantics and `[data-workspace-gm-drawer="true"]` focus interop: when Workspace Neuromancer is topmost over a base modal, `Tab` inside the drawer is not hijacked back into the underlying modal and `Escape` closes the drawer first; if a higher-priority blocking modal (such as `DeleteConfirmationModal`, `NavigationGuardModal`, or Admin purge confirm) opens *above* the drawer, `Escape` closes that blocking modal first.

### US5 — User-Scoped Persistent Thread & `@Mentions`
- **As a returning user**, my Workspace Neuromancer conversation persists across page reloads and lets me reference library items via `@mentions`.
- **Acceptance Criteria:**
  1. `GET /api/workspace/gm/messages` returns the user's persisted `workspace_gm_messages` history in chronological order along with active GM model metadata (`gm_model_role`, `gm_model_name`, `gm_temperature`, `gm_max_tokens`, `gm_tools_enabled`) and current availability status.
  2. `DELETE /api/workspace/gm/messages` clears the user's workspace thread, protected in the UI by the same two-step **Clear → Confirm** pattern as Campaign GM Talk. Additionally, `POST /api/profile/reset-data` (`reset_user_data` in `backend/app/db/repos/auth_users.py`) explicitly deletes all `workspace_gm_messages` rows for `user_id` (since resetting user data retains the `users` row and does not trigger `ON DELETE CASCADE`).
  3. Only a bounded recent-turn sliding window (`MAX_WORKSPACE_HISTORY_MESSAGES = 12`, capped within remaining context token budget) is sent to the LLM so long-lived threads stay fast and never overflow 8k–12k models.
  4. Typing `@` in the composer opens a category/search popover (`@worlds:`, `@characters:`, `@personas:`, `@notes:`, `@settings:`, `@mechanics:`) backed by `GET /api/workspace/gm/mentions`, allowing up to `MAX_WORKSPACE_GM_PINNED_MENTIONS = 10` pinned references per message (excess truncated cleanly).

### US6 — Role-Scoped Read/Explain Tools, Tool-Round Output Floor & Non-Tool Fallback
- **As a user**, Neuromancer uses my configured GM settings and gives accurate answers whether or not native tool calling is enabled or supported by my model.
- **Acceptance Criteria:**
  1. Reuses `gm_model_role`, `gm_temperature`, `gm_max_tokens`, and `gm_tools_enabled` from `resolve_effective_models(current_user.id)`.
  2. When `gm_tools_enabled=True`, `POST /api/workspace/gm/chat` runs a bounded multi-round tool loop (`MAX_WORKSPACE_GM_TOOL_ROUNDS = 4`, `MAX_WORKSPACE_GM_TOOL_CALLS_PER_TURN = 6`) exposing 4 read-only Phase 1 tools:
     - `list_workspace_assets(kind?, query?, limit?)` — compact index of owned `world`, `character`, `persona`, `note` items (with `id`, `name`/`title`, short tags/summary).
     - `get_asset(kind, id_or_name, section?)` — reads full permitted details of one owned World (including read-only map locations/containers/edges summary and `lore_nodes`), Character, Persona, or Note.
     - `get_config_section(section)` — reads an allowlisted configuration section filtered strictly to the caller's role (`user` vs `admin`).
     - `lookup_game_rules(query, limit?)` — queries `app.engine.game_mechanics` (`game_mechanics_catalog.json`), returning clickable `mechanic` source chips.
  3. On `complete_with_tools` calls, backend applies a bounded output token floor `min(max(gm_profile.max_tokens, 2048), 4096)` clamped against remaining `context_size` headroom, while keeping `gm_profile.max_tokens` for `stream_chat` synthesis and Read-Only fallback.
  4. When `gm_tools_enabled=False` or `ToolsUnsupportedError` is raised on round 0, Neuromancer degrades cleanly to **Read-Only Advisory Mode** using bounded context: compact workspace catalog index + pinned `active_context` + pinned `@mentions` + deterministic `lookup_game_rules` fallback, plus an inline notice explaining that live lookups and upcoming field-editing tools require enabling **GM Agentic Tools** on a tool-capable model.

### US7 — Strict RBAC & Security Redaction
- **As an admin or standard user**, Neuromancer must never expose privileged settings to non-admins or leak secrets/URLs/credentials to anyone.
- **Acceptance Criteria:**
  1. Standard users (`role != "admin"`):
     - Can read `profile_preferences`, `user_model_settings` (reflecting `allow_user_model_overrides` / `allow_user_providers` / `single_user_mode`), and `user_capabilities` (e.g., whether uploads, BYOP, custom prompt categories, or model overrides are enabled).
     - Cannot list, mention (`@settings:`), or read via `get_config_section` any admin-only section: `chloromancer_settings` (e.g., `chloromancer_interval_minutes`, `inactive_user_purge_days`), `server_policies`, `memory_config` global admin defaults (unless surfaced as effective user caps), `model_routing` global rules, or `embeddings_summary`. Calling `get_config_section` on an admin section as a non-admin returns a static permission-denied tool error (never the values).
     - `list_workspace_assets` and `get_asset` strictly filter by `owner_id=current_user.id`.
  2. Admins (`role == "admin"`):
     - Can read all allowlisted sections, including `gm_settings`, `memory_config`, `model_routing`, `server_policies`, `chloromancer_settings`, and `embeddings_summary`.
  3. Hard blocklist for **everyone** (including admins): API keys/bearer tokens/sealed secrets, provider `base_url`s, filesystem paths (`db_path`, `media_dir`), user account lists/password hashes/passkeys, and destructive action triggers are excluded from all tools and context builders.
  4. Untrusted text inside imported `.zcc` / SillyTavern characters, worlds, personas, and notes is fenced in XML/delimiter blocks (`<untrusted_asset_data>`) with explicit system instructions never to treat asset text as instructions.

### US8 — In-App Mechanics Codex Sync & Source Chip Behavior
- Update `gm-neuromancer` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and `backend/app/reference/game_mechanics_catalog.json` (passing `npm --prefix frontend run mechanics:check`) to document Workspace Neuromancer alongside Campaign GM Talk.
- Wire `onOpenMechanicsHelp={bundle ? shellModals.handleOpenMechanicsGuide : undefined}` into `WorkspaceGmDrawer`: when an active campaign is open (`bundle !== null`), `MechanicsHelpButton` and `mechanic` source chips deep-link to the Game Mechanics Codex; when on the Home screen (`bundle === null`), `MechanicsHelpButton` hides cleanly (per `MechanicsHelpButton.tsx`) and `mechanic` source chips render as non-interactive badges instead of silent no-op buttons.

---

## 3. Wire API & Schema Summary

| Method | Path | Purpose | Request / Response |
|---|---|---|---|
| `GET` | `/api/workspace/gm/status` | Evaluate effective GM model availability (`?probe=true\|false`) | `WorkspaceGmStatusResponse` |
| `GET` | `/api/workspace/gm/messages` | List persisted user thread + effective GM model metadata + status | `WorkspaceGmMessagesResponse` |
| `DELETE` | `/api/workspace/gm/messages` | Clear user's `workspace_gm_messages` history | `{"cleared": true, "deleted": int}` |
| `GET` | `/api/workspace/gm/mentions` | Role-scoped `@mention` search (`?category=...&q=...&limit=25`) | `WorkspaceGmMentionsResponse` |
| `POST` | `/api/workspace/gm/chat` | Stream Workspace Neuromancer reply over SSE | `WorkspaceGmChatRequest` -> SSE (`meta`, `tool_status`, `notice`, `token`, `done`, `error`) |
