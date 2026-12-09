---
feature: workspace-neuromancer-config
target_version: 0.110.0
epic: workspace-neuromancer
github_issue: 25
document_type: plan
status: completed
last_updated: 2026-12-09
---

# Implementation Plan
## Configuration Change Proposals: User & Admin Settings (Phase 3)

**Epic:** [Global Workspace Neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#25](https://github.com/diegolima/CyberCantina/issues/25)  
**Depends On:** Phase 1 ([#23](https://github.com/diegolima/CyberCantina/issues/23)), Phase 2 ([#24](https://github.com/diegolima/CyberCantina/issues/24))

---

## Stage 0: Feature Package & Branch Prerequisite Gate
- [x] Create isolated worktree `.worktrees/workspace-neuromancer-config` (`feat/workspace-neuromancer-config`)
- [x] Author `FRD.md`
- [x] Author `ARCHITECTURE.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Obtain explicit user approval before writing production code
- [x] Prerequisite before editing code: rebase `feat/workspace-neuromancer-config` onto latest `main` once Phase 1 (`#23`) & Phase 2 (`#24`) merge (or stack onto `feat/workspace-neuromancer-assets` during review) so Phases 1–2 modules are present on the base branch

---

## Stage 1: Settings Service Fix, Repo Meta, Schemas, Common Helpers & Field Registry
- [x] Fix `backend/app/providers/settings_service.py::apply_settings` to copy `gm_model_role`, `gm_temperature`, `gm_max_tokens`, and `gm_tools_enabled` onto `settings` before bumping `settings_revision` & persisting
- [x] Add `get_user_model_settings_with_meta(user_id)` on `backend/app/db/subrepos/user_model_settings.py` & `facade.py` returning `(UserModelSettingsPayload | None, updated_at: str | None)`
- [x] Extend `backend/app/schemas/workspace_gm.py` with `"number"` in `WorkspaceGmChangeValueKind` plus optional UI metadata on `WorkspaceGmChangeItem` (`allowed_values`, `min_value`, `max_value`, `nullable`)
- [x] Update `backend/app/engine/workspace_gm/proposals_common.py` to add `ProposalForbiddenError(status_code=403)` and extend `merge_inline_edited_value` for `value_kind == "number"` (finite numeric bounds + `nullable` clear to `None`) and `allowed_values` enums (keeping `boolean` non-editable inline)
- [x] Extend `backend/app/engine/workspace_gm/config_registry.py` with admin-only `global_models` section, `list_writable_config_sections`, shared declarative read/write allowlist metadata (`_CONFIG_BLOCKLIST_FIELDS`), and secret-free `available_providers` discovery (`[{id, name, type, scope, is_enabled, models[:20]}]` with zero `base_url`/`bearer_token`) on `global_models`, `model_routing`, and `user_model_settings` (`visibility_problem`)
- [x] Add unit tests in `backend/tests/test_workspace_gm_config_registry.py` verifying `apply_settings` `gm_*` persistence, `get_user_model_settings_with_meta`, `ProposalForbiddenError` / `merge_inline_edited_value` numeric/nullable/enum checks, secret-free `available_providers`, and role-scoped section/field filtering

---

## Stage 2: Config Proposal Builders, Validators & Atomic Appliers
- [x] Create `backend/app/engine/workspace_gm/config_proposal_common.py` (section-scoped SHA-256 snapshot hashers, hard blocklist rejection, atomic `{provider_id, model}` validator, shared `validate_routing_rule_patch`, and profile-sampling validators)
- [x] Create `backend/app/engine/workspace_gm/config_proposal_user.py` (`profile_preferences` & `user_model_settings` with `single_user_mode`, `allow_user_model_overrides` / `allow_user_providers`, `resolve_endpoint(..., store=repo.providers)`, base-cloning inherited `eff.*` profiles/routing when `user_override` fields are `None`, `updated_at` concurrency guard, and `active_prompt_preset_id` preservation)
- [x] Create `backend/app/engine/workspace_gm/config_proposal_admin.py` (`global_models`, `gm_settings`, `memory_config`, `model_routing`, `server_policies`, `chloromancer_settings` with `_require_system_provider`, BYOP coupling, `min_working_memory_turns <= working_memory_turns`, exact `settings_revision == base_version` check catching `0 -> 1` stale conflicts, and `apply_settings(..., persist=persist_fn, confirm_credential_purge=False)`)
- [x] Create `backend/app/engine/workspace_gm/config_proposals.py` facade dispatching `build_config_proposal` & `apply_config_proposal`
- [x] Add unit tests in `backend/tests/test_workspace_gm_config_proposals.py` covering RBAC enforcement, hard blocklist (`base_url`, `api_key`, `provider_credential_store`, `embedding_profile`, `db_path`, `active_theme_id`, `active_prompt_preset_id`), coupled pairs, partial-apply errors, single-user guard, editing a sub-field (`actor_profile.temperature`) when `user_override` is `None` preserves inherited `provider_id`/`model`, `settings_revision` `0 -> 1` `409` conflict, `user_model_settings` `updated_at` `409` conflict, and restoring global `settings` snapshot cleanly after tests

---

## Stage 3: Tool Registration, Context Hints & `/apply` Dispatch
- [x] Register 7th tool `propose_config_changes` in `backend/app/engine/workspace_gm/tools.py` with dynamic role-scoped `"section": {"enum": writable_sections}` from `list_writable_config_sections(is_admin=is_admin)` and explicit JSON Schema `required` lists, unify `_PROPOSAL_TOOL_NAMES`, catch `ProposalForbiddenError`, and update `WORKSPACE_GM_TOOLS_ADDENDUM` + `_describe_tool_status`
- [x] Update `backend/app/engine/workspace_gm/context_builder.py` (`_WORKSPACE_GM_SYSTEM_PROMPT` & active-context config reading so admins can inspect `global_models` and Neuromancer knows user/admin proposal limits)
- [x] Export `build_config_proposal`, `apply_config_proposal`, and `ProposalForbiddenError` in `backend/app/engine/workspace_gm/__init__.py`
- [x] Wire `proposal.domain == "config"` into `POST /api/workspace/gm/proposals/{message_id}/{proposal_id}/apply` in `backend/app/routers/workspace_gm.py` (mapping `ProposalForbiddenError` -> `403`, plus `400` / `404` / `409` / `500` curated errors cleanly with zero raw `str(exc)` leakage and `sanitize_log_value`)
- [x] Update the `assert len(tools) == 6` assertion in `backend/tests/test_workspace_gm_proposals_router.py` to `7` (including `propose_config_changes`), and add SSE & REST tests in `backend/tests/test_workspace_gm_config_router.py` (7 tools + standard-user enum omission, SSE `event: proposal`, admin & standard-user `/apply`, mid-flight role demotion `403` check, `409` stale `settings_revision`, and negative raw-exception leak tests)

---

## Stage 4: Frontend Types, Helpers & Numeric/Enum/Nullable Inline Editors
- [x] Update `frontend/src/types/workspaceGm.ts` (`"number"` value kind + `allowed_values`, `min_value`, `max_value`, `nullable` on `WorkspaceGmChangeItem`)
- [x] Update `frontend/src/utils/workspaceGmProposalHelpers.ts` (number/enum/nullable inline edit validation rejecting `NaN` and permitting `null` for `nullable: true`, human-readable numeric/null formatting, and `"profile"` / `"admin"` branches inside `checkOpenModalDirtyConflict`)
- [x] Update `frontend/src/components/workspaceGm/WorkspaceGmChangeRow.tsx` to render `<input type="number">` (+ nullable Clear toggle for `nullable: true`), `<select>` for `allowed_values`, keep `boolean` non-editable inline, and use `TagChipsInput` for string lists (never comma-joined `<input>`)
- [x] Extend Vitest suites (`workspaceGmProposalHelpers.test.ts` + `workspaceGmConfigProposalsUi.test.tsx`) covering `"number"`, `<select>`, nullable Clear controls, coupled `{provider_id, model}` read-only diffs, and Profile/Admin dirty conflicts

---

## Stage 5: Profile & Admin Modal Dirty-Guard, In-Place Refresh & Live Status Sync
- [x] Extract `FALLBACK_BEHAVIOR_DEFAULTS` & `getBehaviorDefaultsFromSettings` from `frontend/src/components/auth/ProfilePreferencesTab.tsx` into `frontend/src/utils/profilePreferences.ts` (freeing ~50 LOC under the `961`-LOC cap), then add `hasPendingDraft` state + `syncRevision` + `onPreferencesDirtyChange` to `ProfileModal.tsx` & `ProfilePreferencesTab.tsx` (eliminating the 400ms debounce race while keeping `appearanceDirty` separate and preserving open `activeTab`/`activePrefTab`)
- [x] Wire `baselineSettingsJsonRef`, `onDirtyChange`, and in-place `syncRevision` reload into `frontend/src/components/auth/AdminModal.tsx` (skipping `loadSettings()` when `appSettingsForm === null` on lazy-loaded non-settings tabs, and preserving active tab)
- [x] Update `AppModals.tsx` (`AdminModal` `models`/`providers` active context -> `global_models`), and extend `frontend/src/hooks/useWorkspaceModalSync.ts`, `AppAuthenticatedWorkspace.tsx`, `CampaignModalsHost.tsx`, and `AppModals.tsx` so `target_kind === "settings_section"` applies refresh `appSettings`, `profileModels`, `refreshAuthStatus()`, bump `syncRevisions.profile` / `syncRevisions.admin`, and call `workspaceGm.refreshStatus(true)` immediately
- [x] Run `backend/.venv/bin/python scripts/check_code_budgets.py --check` to confirm `ProfilePreferencesTab.tsx` and all other grandfathered & new files remain under caps

---

## Stage 6: Mechanics Catalog, Architecture Docs & Full Verification Suite
- [x] Update `gm-neuromancer` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` to document role-scoped configuration proposals (`propose_config_changes`), coupled checks, and explain-only blocklist, then run `npm --prefix frontend run mechanics:export`
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run full backend verification: `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check && .venv/bin/pytest tests`
- [x] Run full frontend verification: `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] Run repo gates: `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned Sibling Wiki Updates (Deferred Until Merge Time)
To avoid cross-worktree collisions in `../cybercantina-wiki`, apply and commit on `master` when Phase 3 merges (alongside marking `docs/epics/workspace-neuromancer.md` complete & closing Milestone `#5`):
- **`Providers-and-Models.md`:** Document asking Workspace Neuromancer (`propose_config_changes`) to adjust Actor/Clerk/Chapter/GM/Memory/Routing settings, `{provider_id, model}` atomic pairing, and single-user vs multi-user override authority.
- **`Accounts-Security-and-Admin.md`:** Document role-scoped admin policies (`server_policies`, `chloromancer_settings`), the hard security blocklist (API keys, endpoint URLs, `browser_only` credential wipe, user accounts, destructive purges), and `settings_revision` conflict protection.
- **`Playing-Directing-and-Mechanics.md` & `First-Campaign-and-Interface-Tour.md`:** Update Workspace Neuromancer overview to reflect full Phase 3 capabilities across Profile Preferences and Admin Panel modals.
