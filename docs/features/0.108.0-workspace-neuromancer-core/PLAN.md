---
feature: workspace-neuromancer-core
target_version: 0.108.0
epic: workspace-neuromancer
github_issue: 23
document_type: plan
status: completed
last_updated: 2026-12-09
---

# Implementation Plan
## Global Companion Drawer, Health Gating & Role-Scoped Read/Explain (Phase 1)

**Epic:** [workspace-neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#23](https://github.com/diegolima/CyberCantina/issues/23)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/workspace-neuromancer-core` (`feat/workspace-neuromancer-core`)
- [x] Author `FRD.md`
- [x] Author `ARCHITECTURE.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `ARCHITECTURE.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Database Schema, Migration & Sub-Repository
- [x] Add `workspace_gm_messages` table + `idx_workspace_gm_messages_user_created` index to `backend/app/db/schema.sql`
- [x] Add `backend/app/db/migrations/versions/m0004_workspace_gm_messages.py` (`MigrationSpec` `0004_workspace_gm_messages`, `transactional=True`)
- [x] Implement `backend/app/db/subrepos/workspace_gm.py` (`WorkspaceGmRepo`: `list_workspace_gm_messages`, `append_workspace_gm_message_pair`, `clear_workspace_gm_messages`)
- [x] Wire `WorkspaceGmRepo` into `backend/app/db/subrepos/__init__.py`, `facade.py`, and `repository.py` (`self.workspace_gm = WorkspaceGmRepo(self.db)`)
- [x] Update `reset_user_data` in `backend/app/db/repos/auth_users.py` to delete `workspace_gm_messages` rows for `user_id`
- [x] Add backend unit tests covering migration application on legacy DBs (`pytest tests/test_sqlite_migrations.py`), message ordering, user isolation, clear count, and `reset_user_data` cleanup

---

## Stage 2: Backend Schemas, Config Allowlist & Availability Evaluator
- [x] Create `backend/app/schemas/workspace_gm.py` (status, mention, active-context, message, and chat request DTOs)
- [x] Register `app.engine.workspace_gm` (and `app.routers` dependency) in `backend/tach.toml` before running `tach check`
- [x] Implement `backend/app/engine/workspace_gm/config_registry.py` with strict role-scoped allowlists (`user` vs `admin`) and hard secret/URL/path blocklist
- [x] Implement `backend/app/engine/workspace_gm/availability.py` evaluating `resolve_gm_profile(eff)` via `visibility_problem`, `ProbeService` (handling `ProbeRateLimited`), and `local_relay_hub.get_status(user.id)`
- [x] Implement `backend/app/engine/workspace_gm/mentions.py` for role-scoped `@mention` search across `worlds`, `characters`, `personas`, `notes`, `settings`, and `mechanics` (using `app.engine.game_mechanics` `list_mechanics_articles` / `search_mechanics_articles`)
- [x] Add tests verifying non-admin isolation (cannot list/read `chloromancer_settings`, `server_policies`, or secrets) and availability states (unprobed vs already-probed server providers, `ProbeRateLimited`, `primary` vs `clerk` role selection, disabled, unreachable, relay disconnected, WebGPU unsupported)

---

## Stage 3: Backend Context Builder, Read Tools, Tool-Round Floor & SSE Router
- [x] Implement `backend/app/engine/workspace_gm/context_builder.py` (bounded catalog summary, `<untrusted_asset_data>` fencing, active-modal context, `@mentions` capped at 10, bounded history window capped at 12, and Read-Only fallback via `app.engine.game_mechanics`)
- [x] Implement `backend/app/engine/workspace_gm/tools.py` (`list_workspace_assets`, `get_asset`, `get_config_section`, `lookup_game_rules`, `_compute_tool_round_max_tokens` floor clamped to context headroom, bounded tool loop)
- [x] Add `backend/app/engine/workspace_gm/__init__.py` facade exports
- [x] Implement `backend/app/routers/workspace_gm.py` (`/status`, `/messages`, `/mentions`, `/chat` SSE with pre-flight `HTTP 409` gate, `aclosing(...)`, `ToolsUnsupportedError` fallback, `sanitize_log_value`, curated errors) and mount in `backend/app/main.py`
- [x] Add backend router & tool tests (tool execution, RBAC enforcement, `<untrusted_asset_data>` fencing, `MAX_WORKSPACE_GM_PINNED_MENTIONS`/`MAX_WORKSPACE_HISTORY_MESSAGES` bounds, tool-round floor + tight `4096` context clamping, `webgpu`/`aihorde` `ToolsUnsupportedError` fallback, `HTTP 409` unavailable rejection, `aclosing` disconnect safety, `sanitize_log_value`, and negative leak assertions verifying zero raw `str(exc)` leakage)

---

## Stage 4: Frontend Leaf Types, API Client, Pure Helpers & `useWorkspaceGm` Hook
- [x] Create `frontend/src/types/workspaceGm.ts` and re-export from `frontend/src/types/index.ts`
- [x] Create `frontend/src/api/workspaceGm.ts` (including SSE parser) and re-export from `frontend/src/api/index.ts`
- [x] Create `frontend/src/utils/workspaceGmHelpers.ts` (`computeWorkspaceGmAvailability`, `shouldToggleWorkspaceGmShortcut`, `detectWorkspaceGmMentionTrigger`, `buildModalActiveContext`) and update `frontend/src/utils/campaignLayout.ts` (`getShellClassNames`)
- [x] Update `frontend/src/hooks/useModalDialog.ts` with `companion?: boolean` stack semantics and `[data-workspace-gm-drawer="true"]` Tab passthrough / Escape precedence
- [x] Create `frontend/src/hooks/useWorkspaceGm.ts` (component-free hook integrating `getProviderCredential` from `credentialVault.ts`, `useOverlayBackHandler` at priority `10`, drawer state, status refresh, messages, SSE streaming, clear confirm, and `Alt+Shift+N` shortcut)
- [x] Add pure Vitest tests for availability merging (including missing browser credential & non-admin `allowUserProviders=false`), shortcut guards, `@mention` trigger detection, and `useModalDialog` companion Tab passthrough + nested blocking-modal Escape precedence

---

## Stage 5: Frontend Companion Drawer, Modal Triggers, Styles & `AppShell` Integration
- [x] Create `frontend/src/components/workspaceGm/{WorkspaceGmTriggerButton,WorkspaceGmMentionPopover,WorkspaceGmDrawer,index}.tsx` (gating provider setup jump on `canConfigureProviders`, `MechanicsHelpButton` & clickable `mechanic` chips on `onOpenMechanicsHelp`)
- [x] Add `--workspace-gm-width` to `00-tokens.css`, create `frontend/src/styles/05e-workspace-gm-drawer.css` (Phase-1-only classes, desktop `min-width: 1101px` shift on `.modal-backdrop` + `.home-screen`), register in `frontend/src/styles.css`, and add `max-width: 1100px` slide-over rules in `15a-responsive-shell-and-mobile.css`
- [x] Integrate `<WorkspaceGmDrawer />` (`onOpenMechanicsHelp={bundle ? shellModals.handleOpenMechanicsGuide : undefined}`), `useWorkspaceGm`, status refresh on Profile/Admin modal close, and auto-clearing `activeContext` on pinned modal close into `frontend/src/App.tsx` and `frontend/src/components/AppModals.tsx`
- [x] Wire single `workspaceGmTrigger?: React.ReactNode` / compact trigger into `HomeScreen.tsx` top bar and the 6 supported modals (`WorldInspectorChrome.tsx` `mode === "inspector"` only, `CharacterInspectorModal.tsx`, `PersonaEditorModal.tsx`, `NotesDrawer.tsx` `NotesModal`, `ProfileModal.tsx`, `AdminModal.tsx`), verifying `scripts/check_code_budgets.py --check` keeps all grandfathered files `<=` baseline LOC
- [x] Add Vitest SSR/render tests covering `WorkspaceGmDrawer`, non-admin vs admin disabled-state provider action, campaign vs Home `mechanic` chip interactivity, `WorldInspectorModal` `mode === "inspector"` vs `"campaign"` vs `"wizard"`, and modal trigger rendering

---

## Stage 6: Mechanics Catalog, Architecture Docs & Full Verification Suite
- [x] Update `gm-neuromancer` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and `backend/app/reference/game_mechanics_catalog.json`
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run backend verification: `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check && .venv/bin/pytest tests`
- [x] Run frontend verification: `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] Run code-size budget gate: `backend/.venv/bin/python scripts/check_code_budgets.py --check`
- [x] Verify architecture docs freshness: `backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned Sibling Wiki Updates (Deferred Until Merge Time)
To avoid cross-worktree collisions in `../cybercantina-wiki`, apply and commit these documentation updates on `master` at merge time:
- **`First-Campaign-and-Interface-Tour.md`:** Document the Home screen top-bar Neuromancer button, modal header trigger buttons across World/Character/Persona/Notes/Profile/Admin sheets, `Alt+Shift+N` shortcut, and right-side docked drawer behavior (`>= 1100px` side-by-side vs `< 1100px` slide-over).
- **`Authoring-Worlds-Characters-and-Personas.md`:** Document using Workspace Neuromancer from the World/Character/Persona sheets and Notes modal to inspect, summarize, and brainstorm asset refinements (noting Phase 1 read/explain scope).
- **`Playing-Directing-and-Mechanics.md`:** Clarify the separation between Campaign GM Talk (branch-scoped, spoiler-gated) and Workspace Neuromancer (library & settings assistant), plus Read-Only Advisory fallback vs GM Agentic Tools.
- **`Providers-Models-and-Embeddings.md`:** Document effective GM model health gating (`gm_model_role`: `primary` vs `clerk`, server probes vs browser-relayed/WebGPU health) and actionable disabled-state links to Providers / Guided Setup.
