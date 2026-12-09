---
feature: workspace-neuromancer-core
target_version: 0.108.0
epic: workspace-neuromancer
github_issue: 23
document_type: review
status: completed
last_updated: 2026-12-09
---

# Pre-Implementation Architectural Review
## Global Companion Drawer, Health Gating & Role-Scoped Read/Explain (Phase 1)

**Status:** Draft (`TBD`)  
**Epic:** [workspace-neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#23](https://github.com/diegolima/CyberCantina/issues/23)

---

## Traps, Edge Cases & Planned Mitigations

### 1. `useModalDialog` Focus-Trap, Back Stack & Nested Blocking Modal Escape (Critical UX Trap)
- **Trap:** All 6 target modals (`WorldInspectorModal`, `CharacterInspectorModal`, `PersonaEditorModal`, `NotesModal`, `ProfileModal`, `AdminModal`) use `useModalDialog` (`frontend/src/hooks/useModalDialog.ts:45-134`), which attaches a document-level `keydown` listener that:
  - Intercepts `Tab` when `document.activeElement` is outside the topmost modal panel and forces focus back to the modal's first/last focusable element (`lines 103-107`), trapping users out of typing or tabbing inside the side-by-side `WorkspaceGmDrawer`.
  - Intercepts `Escape` and closes the topmost modal (`lines 80-86`) instead of closing the open Workspace Neuromancer drawer first—while a naive DOM-presence check (`if ([data-workspace-gm-drawer]) skip Escape`) would break `Escape` for higher-priority blocking modals (`DeleteConfirmationModal`, `NavigationGuardModal`, `AdminModal` purge confirm at `z-index: 1200`) opened *above* the drawer.
  - Additionally, browser/PWA Back navigation uses `useOverlayBackHandler` (`frontend/src/hooks/useOverlayBackHandler.ts`), which would close the underlying modal before the drawer unless the drawer registers on the back stack.
- **Mitigation:**
  - Extend `UseModalDialogOptions` with `companion?: boolean` (`default: false`) and store `{ id, companion }` in `openDialogStack`.
  - Mark `WorkspaceGmDrawer` with `data-workspace-gm-drawer="true"`, call `useModalDialog({ isOpen, onClose, dialogRef, companion: true })`, and register `useOverlayBackHandler({ id: "workspace-gm-drawer", isOpen, onClose: closeDrawer, priority: 10 })`.
  - `openDialogStack` then naturally gives `Escape` precedence to whichever surface opened last (Workspace Neuromancer over a base modal, OR a higher-priority confirmation dialog over the drawer).
  - In `Tab` trapping, skip yanking focus whenever `document.activeElement` is inside `[data-workspace-gm-drawer="true"]` and the topmost stack entry is not a non-companion modal opened above the drawer.
  - Test Tab passthrough, base-modal Escape precedence, and nested blocking-modal Escape precedence explicitly.

### 2. `_redacted_for_user` Admin-Field Leakage
- **Trap:** `backend/app/routers/settings.py:70-85` (`_redacted_for_user(settings)`) only blanks `db_path`, `media_dir`, and `base_url`. It leaves `chloromancer_interval_minutes`, `inactive_user_purge_days`, `allow_self_registration`, `provider_credential_store`, and other admin-only fields populated. Passing `_redacted_for_user(settings)` into Neuromancer would let standard users read Chloromancer and server-admin settings.
- **Mitigation:**
  - Build `backend/app/engine/workspace_gm/config_registry.py` as an explicit **role-scoped allowlist** reading `UserProfile`, `EffectiveModels`, and `AppSettings` selectively per section.
  - Standard users can only access `profile_preferences`, `user_model_settings`, and `user_capabilities`; admin-only sections (`gm_settings`, `memory_config`, `model_routing`, `server_policies`, `chloromancer_settings`, `embeddings_summary`) are omitted from `@settings:` mentions, excluded from context injection, and rejected with a static permission error in `get_config_section`.
  - Secrets (`api_key`, `bearer_token`, `secret_enc`), provider `base_url`s, and server paths (`db_path`, `media_dir`) are blocked for **all** roles including admins.

### 3. Browser-Relayed, Browser-Credential & WebGPU Provider Health Split-Brain
- **Trap:** `ProbeService` (`backend/app/providers/probe.py`) only probes server-reachable HTTP endpoints and caches results for `10s` (`USER_PROBES_PER_MINUTE = 30`). Browser-relayed providers (`webgpu`, `browser_ollama`, or `credential_storage == "browser"`) depend on `LocalRelayContext` (`frontend/src/providers/LocalRelayContext.tsx`) and `getProviderCredential` in `frontend/src/local/credentialVault.ts` (which `LocalRelayContext` does not expose on its value). Also, `webgpu` and `aihorde` raise `ToolsUnsupportedError` in `llm_client.complete_with_tools`, and `probe_service.probe()` can raise `ProbeRateLimited`.
- **Mitigation:**
  - Backend `availability.py` reuses `visibility_problem(record, user.id)` (`app/providers/resolver.py`), checks `local_relay_hub.get_status(user.id)` (preferring `relay_tab_context.get()` and falling back to any connected tab), handles `ProbeRateLimited` gracefully without HTTP 500, and returns `provider_transport: "server" | "browser_relay" | "legacy"` + `provider_type`.
  - Frontend `useWorkspaceGm.ts` checks `Boolean(getProviderCredential(currentUser.id, providerId))` from `credentialVault.ts` for `credential_storage === "browser"` providers and merges it with backend status + `LocalRelayContext` (`wsState`, `webgpuSupported`, `webgpuError`) in `computeWorkspaceGmAvailability()`.
  - Non-admin users without `allowUserProviders` see a static administrator hint instead of a dead Providers button.
  - Pre-flight check on `POST /api/workspace/gm/chat` re-validates availability before opening the SSE stream (`HTTP 409 Conflict` with curated static detail if unavailable), and `webgpu`/`aihorde` automatically fall back to Read-Only Advisory Mode on `ToolsUnsupportedError`.

### 4. Effective GM Model vs. Primary Model Mismatch (`gm_model_role == "clerk"`)
- **Trap:** Gating unconditionally on `eff.actor` would lock out users whose `gm_model_role` is `"clerk"` (when `!eff.clerk_mirrors_actor`) or let users open Neuromancer when their selected Clerk model is actually offline.
- **Mitigation:** Always resolve the GM profile via `resolve_gm_profile(eff)` (`backend/app/dependencies.py:363-379`), matching Campaign GM Talk identically.

### 5. Context Overflow & Tool-Round `max_tokens` Clamping
- **Trap:**
  - `gm_max_tokens` defaults to `1024` and can be set as low as `128`, which risks truncating tool-call JSON payloads; conversely, naively forcing `max_tokens=2048` on a 4096-token WebGPU/local model whose prompt is 2800 tokens can trigger an HTTP 400 `prompt + max_tokens > context_size` error.
  - Injecting an unbounded workspace catalog on non-tool Read-Only fallback can exceed 8k–12k context windows.
- **Mitigation:**
  - `_compute_tool_round_max_tokens` computes `min(max(gm_profile.max_tokens, 2048), 4096)` and clamps it against `max(256, context_size - estimated_prompt_tokens - 128)` when `context_size` is known. Conversational `stream_chat` synthesis and Read-Only fallback continue using `gm_profile.max_tokens`.
  - Cap workspace catalog summary (top 20 per kind, concise labels/IDs only) and cap conversation history (`<= 12` turns within token budget).

### 6. Grandfathered File-Size Budgets (`scripts/code_budget_baseline.json`)
- **Trap:** `HomeScreen.tsx` (`946` LOC), `NotesDrawer.tsx` (`974` LOC), `PersonaEditorModal.tsx` (`1426` LOC), and `CharacterInspectorModal.tsx` (`1047` LOC) are grandfathered in `scripts/code_budget_baseline.json`. Even a +5 line net increase in any of those files will fail `scripts/check_code_budgets.py --check` in CI!
- **Mitigation:**
  - Keep modal header wiring minimal: accept a single optional `workspaceGmTrigger?: React.ReactNode` prop (or a 1-line `<WorkspaceGmTriggerButton ... />` call) and, where adding props/JSX to grandfathered files, trim equivalent minor redundant whitespace/inline helper lines or extract a small subcomponent so **every grandfathered file stays `<=` its baseline LOC** (verified directly via `check_code_budgets.py --check`).
  - Keep all new `.py`/`.ts`/`.tsx` files `<= 800 LOC`, new Python functions `<= 150 LOC`, and `05e-workspace-gm-drawer.css` `<= 900 LOC`.

### 7. Campaign vs. Workspace Separation & Indirect Prompt Injection
- **Trap:**
  - Showing the Workspace trigger on `WorldInspectorModal` when `mode === "campaign"` would confuse users between Campaign GM Talk (branch-scoped, spoiler-gated) and Workspace Neuromancer (base-library, out-of-campaign).
  - Reading imported `.zcc` / SillyTavern character cards or worlds could inject adversarial instructions into Neuromancer's context.
- **Mitigation:**
  - Render the trigger in `WorldInspectorChrome.tsx` **only** when `mode === "inspector"`.
  - Fence all asset/note content inside `<untrusted_asset_data>` delimiters in both `context_builder.py` and `tools.py`, instruct the model to treat asset fields strictly as data, and keep all Phase 1 tools strictly read-only.

### 8. CodeQL, Layering & CI Guardrails
- **Security hygiene:**
  - Wrap all dynamic log values (`user_id`, `provider_id`, `section`, `query`) with `sanitize_log_value` (`py/log-injection`).
  - Never expose `str(exc)` or `repr(exc)` in HTTP/SSE payloads (`py/stack-trace-exposure`); use curated static messages only.
  - Wrap delegated async generators in `contextlib.aclosing(...)` so client disconnects propagate `GeneratorExit` cleanly.
  - Avoid overlapping regex quantifiers (`py/polynomial-redos`); reuse linear `strip_reasoning_blocks`.
- **Layering & Typechecks:**
  - `backend/app/engine/workspace_gm/` must NOT import `app.dependencies` or `app.routers` (`backend/tach.toml`); the router resolves `eff` and passes it in.
  - `frontend/src/hooks/useWorkspaceGm.ts` must NOT import `src/components/**` (`frontend/.dependency-cruiser.cjs` `no-hooks-to-components`).
  - Run clean-room `npx tsc --typeRoots ./node_modules/@types --noEmit` and avoid static `node:*` imports in `src/**` tests.
  - Follow React `exhaustive-deps` ref/granular-destructuring rules in `useWorkspaceGm.ts`.

### 9. `reset_user_data` Leaving Orphaned `workspace_gm_messages`
- **Trap:** `POST /api/profile/reset-data` calls `reset_user_data` in `backend/app/db/repos/auth_users.py:382`, which explicitly deletes per-user rows (`user_notes`, `campaigns`, `worlds`, `characters`, `personas`, etc.) while keeping the `users` row intact—meaning `ON DELETE CASCADE` on `workspace_gm_messages(user_id)` never fires during a data reset.
- **Mitigation:** Add `conn.execute("DELETE FROM workspace_gm_messages WHERE user_id = ?", (user_id,))` inside `reset_user_data` in Stage 1 and test it directly.

### 10. Home-Screen `MechanicsHelpButton` Silent No-Op & `1100px` Breakpoint Parity
- **Trap:** `shellModals.handleOpenMechanicsGuide` (`frontend/src/hooks/useCampaignShellModals.ts:134`) only opens the Codex modal when an active campaign `bundle` exists. Passing it unconditionally to `WorkspaceGmDrawer` on Home would render clickable `mechanic` chips and `?` buttons that silently do nothing. Also, `frontend/src/utils/campaignLayout.ts:8` defines `TABLET_MAX_WIDTH = 1100` (desktop is `> 1100px`, tablet/mobile is `<= 1100px`), and `.home-screen` needs right-padding shift alongside `.modal-backdrop` so the drawer never covers Home top-bar controls.
- **Mitigation:** Pass `onOpenMechanicsHelp={bundle ? shellModals.handleOpenMechanicsGuide : undefined}` so `MechanicsHelpButton` hides and `mechanic` chips render as non-interactive badges on Home; align media queries strictly to `min-width: 1101px` / `max-width: 1100px` and shift both `.modal-backdrop` and `.home-screen` when `.app-shell--workspace-gm-open` is active.

### 11. `css:audit` Orphan Class Failure & `tach.toml` Stage Ordering
- **Trap:** `frontend/scripts/audit-css.mjs` fails the build if any CSS class in `05e-workspace-gm-drawer.css` is unreferenced by production TSX (e.g., speculative Phase 2/3 proposal card selectors), and `tach check` fails if `app.engine.workspace_gm` is created in Stage 2 before `backend/tach.toml` is updated.
- **Mitigation:** Register `app.engine.workspace_gm` in `backend/tach.toml` during Stage 2, and keep `05e-workspace-gm-drawer.css` strictly scoped to Phase 1 TSX classes verified by `npm --prefix frontend run css:audit`.
