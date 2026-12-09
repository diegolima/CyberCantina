---
epic: workspace-neuromancer
status: completed
last_updated: 2026-12-09
github_project: https://github.com/users/diegolima/projects/2
github_milestone: https://github.com/diegolima/CyberCantina/milestone/5
---

# Epic: Global Workspace Neuromancer

Living architectural north-star, shared invariants, and phased roadmap for bringing **Neuromancer** outside active campaigns as a global, context-aware workspace companion across Home and modals—supporting role-scoped configuration explanations/tuning, asset inspection & authoring proposals, and CyberCantina mechanics Q&A.

---

## 1. Vision & Non-Goals

### Vision
Extend Neuromancer beyond campaign-scoped GM Talk (`ChatStage`) into a global workspace companion accessible from the Home screen and top-level modals:
- **Always-available workspace companion (when a GM provider is healthy):** Docked right-side companion drawer at `AppShell` level (beside open modals on desktop `>= 1100px`, full-height slide-over on narrow viewports `< 1100px`), launched from the Home screen top bar, inline modal header buttons (World, Character, Persona, Notes, Profile, Admin), and a keyboard shortcut.
- **Grounded asset authoring:** Read, audit, summarize, and propose targeted multi-field refinements for saved **Characters**, **Worlds** (prose, metadata, `lore_nodes`, location/container descriptions & lore), **Personas**, and **Notes**, rendered as a **Batched Checklist Proposal Card** with Before/After diffs, per-change checkboxes, and inline text editing.
- **Role-scoped configuration assistance:** Explain CyberCantina mechanics (`lookup_game_rules`) and inspect/propose user or admin configuration changes strictly within the caller's permission boundary—hiding admin-only settings (such as Chloromancer schedules) from standard users on both reads and writes.
- **Safe, accurate execution:** Edits happen exclusively through schema-validated proposal tools (never direct DB writes or free-form prose guessing) and commit atomically only upon explicit user approval, honoring open modal dirty state and Copy-on-Write (CoW) library fork semantics.

### Explicit Non-Goals
- **No Prompt Presets or UI Themes editing:** Authoring/editing Prompt Presets, Admin System Prompts, or UI Themes stays out of scope for this epic.
- **No World map topology mutations:** Adding, deleting, or rewiring `locations`, `containers`, `edges`, or spatial coordinates via Neuromancer tools is excluded (map topology remains read-only so Neuromancer can still inspect and explain maps).
- **No media or destructive entity actions:** Portrait/gallery/world media uploads, swaps, or deletions, and deleting Characters, Worlds, Personas, Campaigns, or Notes are out of scope.
- **No `allow_offline_fallback` heuristic replies:** Workspace Neuromancer requires a configured, healthy GM model provider and never falls back to canned heuristic replies.
- **No secret, endpoint-URL, account, or destructive-admin tools:** API keys/credentials, provider base URLs (SSRF surface), user accounts/passwords/passkeys, `browser_only` credential purges, manual Chloromancer runs, account/media purges, and embedding reindexing are strictly explain-only—never readable as secrets or executable via tools, even for admins.

---

## 2. Shared Architectural Invariants & Contracts

Every child feature under this epic must honor these contracts so earlier increments preserve clean seams for later ones:

1. **`AppShell` Right-Side Companion Drawer & Responsive Layout:**
   - Workspace Neuromancer mounts once at `AppShell` level as a right-side docked companion drawer.
   - On desktop (`>= 1100px`), the drawer sits cleanly alongside open modals (adjusting layout width/positioning rather than obscuring modal inputs or Save/Cancel footers); on narrow viewports (`< 1100px`), it renders as a full-height slide-over sheet.
   - Entry triggers live in the Home screen top bar, inline header icon buttons inside supported modals (**World Sheet**, **Character Sheet**, **Persona Sheet**, **Notes**, **User Profile**, **Admin Panel** — never a floating bottom-right FAB), plus a keyboard shortcut. Launching from a modal automatically pins that modal's active entity or settings section as context.

2. **Strict Separation from Campaign GM Talk:**
   - Workspace Neuromancer maintains its own distinct header badge/identity, dedicated API routes (`/api/workspace/gm/...`), and dedicated SQLite persistence (`workspace_gm_messages`, user-scoped) completely separate from campaign-branch-scoped `gm_chat_messages`.
   - When a user is inside an active campaign and opens a global modal (**User Profile**, **Admin Panel**, or **Notes**), that modal's Neuromancer button opens **Workspace Neuromancer** while `ChatStage` keeps Campaign GM Talk untouched. Campaign-mode `WorldInspectorModal` stays tied to Campaign GM Talk.

3. **Dirty-Modal Guard & Clean-Modal Auto-Sync:**
   - Proposal confirmation checks whether the target entity or settings modal is currently open and whether it holds unsaved local form edits.
   - **Clean open modal:** Committing approved changes writes atomically to SQLite and auto-refreshes the open modal's displayed data in place.
   - **Dirty open modal:** Apply pauses with an explicit inline notice asking the user to save or discard their unsaved local edits first, preventing silent data loss or overwrite races.

4. **Effective GM Model Health Gating & Visible-Disabled UX:**
   - Availability gates on the **effective GM model** (`resolve_gm_profile(eff)`, honoring `gm_model_role`: `primary` or `clerk`), **not** unconditionally on `actor_profile`.
   - Health evaluation must cover both server-side providers (`ProbeService`) and client-relayed/browser-local WebGPU providers (`LocalRelayContext`).
   - When the effective GM model is unconfigured or its provider is unhealthy, entry buttons remain **visible but disabled** with an actionable tooltip/link to **Providers** or **Guided Setup** rather than silently disappearing.

5. **Model Settings Parity, Tool-Round Output Floor & Read-Only Fallback:**
   - Workspace Neuromancer reuses the user's/system's existing GM settings (`gm_model_role`, `gm_temperature`, `gm_max_tokens`, `gm_tools_enabled`).
   - Conversational replies, `stream_chat` synthesis, and Read-Only fallback continue to use `gm_profile.max_tokens` (`gm_max_tokens`). Tool-calling rounds (`complete_with_tools`) apply a bounded output floor of `min(max(gm_profile.max_tokens, 2048), 4096)` (clamped to remaining `context_size` headroom) paired with **sparse patch schemas** (accepting only changed fields, never full entity round-trips) so multi-field edit JSON does not truncate under low `gm_max_tokens` defaults.
   - When `gm_tools_enabled` is `False` or the model raises `ToolsUnsupportedError`, Workspace Neuromancer degrades cleanly to **Read-Only Advisory Mode** using bounded context (compact workspace catalog index + active-modal context pill + `@mentions` + `lookup_game_rules`) with an inline notice explaining that field editing requires enabling **GM Agentic Tools** on a tool-capable model.
   - Keep the total Workspace Neuromancer tool surface compact (6–8 cohesive tools) so 8B–12B local models route reliably.

6. **Proposal-Only Writes & Batched Checklist Approval Contract:**
   - Editing tools (`propose_asset_changes`, `propose_note_change`, `propose_config_changes`) **never mutate SQLite directly**. They emit schema-validated change proposals rendered as a **Batched Checklist Proposal Card** per target (entity or settings group).
   - Each proposed change item displays a **Before → After** diff, an individual approval checkbox, and **inline editing** for proposed text values; coupled fields are grouped as atomic selectable items and validated server-side for the checked subset.
   - Clicking **Apply Selected** commits all checked changes for that target in **one atomic write**: a single Copy-on-Write fork/version bump (with `_reconcile_character_media_for_id` when Characters fork) for assets, or a single `settings_revision` bump for `AppSettings`. Proposals carry optimistic concurrency guards (`updated_at` / `settings_revision` + expected `before` values) and surface a clear notice whenever saving a Character or World will fork a library copy used by existing campaigns.

7. **Dedicated Role-Scoped Config Allowlist & Hard Security Blocklist:**
   - **Never** pass `GET /api/settings`'s `_redacted_for_user(settings)` directly to Neuromancer (it still exposes admin-only fields such as `chloromancer_interval_minutes`, `inactive_user_purge_days`, and `allow_self_registration`).
   - Enforce a single dedicated role-scoped field registry governing both **reads** and **proposal writes**:
     - **Standard users:** Own Profile preferences, own `UserModelSettings` (gated by `allow_user_model_overrides`, `allow_user_providers`, and `single_user_mode`), and user-applicable capability flags—strictly excluding Chloromancer and all admin-only settings.
     - **Admins:** Full read and proposal-edit access across `AppSettings` (models, memory, routing, quotas, uploads, prompt policies, Chloromancer schedule).
   - **Hard blocklist (everyone, including admins):** Secrets/API keys, provider URLs (SSRF), user accounts/passwords/passkeys, and destructive actions (account/media purges, `browser_only` credential wipes, manual Chloromancer runs, embedding reindexing) are **explain-only**. Approval cards render strictly from backend-validated structured diffs—never unvalidated LLM prose—to mitigate indirect prompt injection from imported `.zcc` or SillyTavern cards.

8. **Conversation Lifecycle & Bounded Context:**
   - Persist a single user-scoped conversation thread in `workspace_gm_messages` with a **Clear Chat** control and a bounded recent-turn window sent to the LLM.
   - Ground context via the active-modal context pill, `@mentions` (Worlds, Characters, Personas, Notes), and a compact workspace catalog index so large libraries never overflow 8k–12k context windows.

9. **Codebase Hygiene, Budgets & Documentation Sync:**
   - All increments must pass `ruff check`, `pyright --pythonpath .venv/bin/python`, `tach check`, `pytest`, `eslint`, clean-room `tsc --typeRoots ./node_modules/@types --noEmit`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`, `scripts/check_code_budgets.py --check`, and `scripts/generate_arch_docs.py --check`.
   - Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and plan/apply `../cybercantina-wiki` documentation updates for each user-facing increment at merge time.

---

## 3. Settled Decision Log

| Topic | Decision | Rationale |
|---|---|---|
| **Domain scope** | Saved Characters, Worlds, Personas, Notes, User/Admin Settings, and Game Mechanics (`lookup_game_rules`); exclude Prompt Presets, System Prompts, and UI Themes | Covers all everyday workspace authoring, notes, and configuration tasks while keeping prompt/theme governance boundaries crisp. |
| **Drawer layout & triggers** | `AppShell`-level right-side docked companion drawer (`>= 1100px` side-by-side, `< 1100px` slide-over); Home top bar + modal header icon buttons + keyboard shortcut (no FAB) | Avoids colliding with modal Save/Cancel footers and `ChatStage` bottom drawers while keeping context pinning one click away. |
| **In-campaign coexistence** | Separate identities: Profile/Admin/Notes modals open Workspace Neuromancer even while a campaign is active; `ChatStage` keeps Campaign GM Talk untouched | Prevents mixing branch-scoped campaign spoilers/history with global workspace authoring or admin config. |
| **Open-modal dirty handling** | Auto-sync when clean; block Apply with an inline save/discard prompt when the target modal has unsaved local edits | Eliminates silent overwrite races and lost drafts without forcing complex two-way live-form patching in v1. |
| **Thread persistence** | Single user-scoped SQLite thread (`workspace_gm_messages`) with Clear Chat + bounded recent-turn window | Lightweight, familiar UX without multi-session chrome while keeping cross-restart continuity. |
| **Health gating & disabled UX** | Gate on effective GM model (`resolve_gm_profile(eff)` via `ProbeService` + `LocalRelayContext`); keep triggers visible-but-disabled with link to Providers/Guided Setup | Honors `gm_model_role` (`primary` or `clerk`) and keeps the feature discoverable when providers are offline or unconfigured. |
| **Model settings & fallback** | Reuse `gm_model_role`, `gm_temperature`, `gm_max_tokens`, `gm_tools_enabled`; degrade to Read-Only Advisory Mode when tools are Off or `ToolsUnsupportedError` occurs | Preserves existing user configuration mental model and works cleanly on non-tool local/WebGPU models. |
| **Tool-round `max_tokens` floor** | Keep `gm_max_tokens` for prose replies/Read-Only fallback, but apply `min(max(gm_profile.max_tokens, 2048), 4096)` (clamped to context headroom) for `complete_with_tools` rounds with sparse patch schemas | Prevents multi-field JSON tool-call truncation under low `gm_max_tokens` defaults (as low as 128–1024) without bloating normal replies. |
| **Approval UX** | Batched Checklist Proposal Card per target (Before/After diff, checkboxes, inline text editing, coupled-field grouping, atomic Apply Selected) | Gives granular per-change approval (required for multi-field edits) without confirmation-modal fatigue or partial CoW forks. |
| **Editable asset boundary** | Prose, metadata, traits/items, world `lore_nodes`, location/container descriptions & lore, and Note create/edit; map topology, media, and deletes stay out of mutation scope | Protects map reachability/container invariants and irreversible media/data from accidental LLM edits while keeping maps readable for Q&A. |
| **Permissions & security boundary** | Dedicated role-scoped read/write allowlist (hiding Chloromancer/admin settings from non-admins) + hard blocklist for secrets, provider URLs, user accounts, and destructive purges/runs | Closes the `_redacted_for_user` admin-field leakage gap and defends against indirect prompt injection from imported cards. |
| **3-phase rollout** | Phase 1 Core & Read/Explain -> Phase 2 Asset Authoring Proposals -> Phase 3 Configuration Proposals | Ships immediate value in Phase 1, isolates CoW/modal-sync complexity in Phase 2, and reuses the proven Checklist Card for sensitive settings in Phase 3. |

---

## 4. Feature Roadmap & Status

| # | Feature | Depends On | Status | GitHub Issue | Feature Package | Summary |
|---|---|---|---|---|---|---|
| 1 | Global Companion Drawer, Health Gating & Role-Scoped Read/Explain | — | `completed` | [#23](https://github.com/diegolima/CyberCantina/issues/23) | [0.108.0-workspace-neuromancer-core](../features/0.108.0-workspace-neuromancer-core/FRD.md) | `AppShell` right-side companion drawer, Home + modal header triggers & shortcut, `workspace_gm_messages` persistence, effective GM model health gating (server + LocalRelay), active-modal context pinning + `@mentions`, compact read tools + `lookup_game_rules`, role-scoped config read allowlist, and Read-Only Advisory fallback |
| 2 | Asset Authoring Change Proposals (Characters, Worlds, Personas & Notes) | #1 | `completed` | [#24](https://github.com/diegolima/CyberCantina/issues/24) | [0.109.0-workspace-neuromancer-assets](../features/0.109.0-workspace-neuromancer-assets/FRD.md) | Shared Batched Checklist Proposal Card (Before/After diffs, checkboxes, inline text editing, dirty-modal guard & clean-modal auto-sync), `propose_asset_changes` & `propose_note_change` sparse-patch tools with tool-round `max_tokens` floor, atomic CoW fork/media reconciliation, and stale-snapshot guards |
| 3 | Configuration Change Proposals (User & Admin Settings) | #1, #2 | `completed` | [#25](https://github.com/diegolima/CyberCantina/issues/25) | [0.110.0-workspace-neuromancer-config](../features/0.110.0-workspace-neuromancer-config/FRD.md) | `propose_config_changes` sparse-patch tool over the shared Checklist Card, role-scoped writable allowlist (User Profile/Models vs. Admin `AppSettings`), coupled-field grouping, `settings_revision` optimistic concurrency, hard security blocklist, and Profile/Admin modal dirty-guard & live refresh |

---

## 5. Worktree & Merge Hygiene

- Every child feature links back via `epic: workspace-neuromancer` and `github_issue: <N>` in the YAML frontmatter of its `FRD.md`, `REVIEW.md`, `PLAN.md`, and optional `ARCHITECTURE.md`.
- Each child feature runs in its own isolated worktree (`scripts/worktree.sh create <slug>`) with its own feature-package approval gate (`docs/features/TBD-<slug>/`) and full verification pass.
- **Merge-time updates only:** To prevent merge conflicts across parallel worktrees, do **not** edit `docs/epics/workspace-neuromancer.md` inside in-flight feature branches. Update the Feature Roadmap table (`status`, `Feature Package` link) and any newly settled decisions at merge time on the rebased branch, include `Closes #<N>` in the merge commit message, and close Milestone `#5` (`Epic: Global Workspace Neuromancer`) once Phase 3 ships.
