---
feature: workspace-neuromancer-config
target_version: 0.110.0
epic: workspace-neuromancer
github_issue: 25
document_type: architecture
status: completed
last_updated: 2026-12-09
---

# Architecture & System Design
## Configuration Change Proposals: User & Admin Settings (Phase 3)

**Epic:** [Global Workspace Neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#25](https://github.com/diegolima/CyberCantina/issues/25)  
**Depends On:** Phase 1 ([#23](https://github.com/diegolima/CyberCantina/issues/23)), Phase 2 ([#24](https://github.com/diegolima/CyberCantina/issues/24))

---

## 1. Module Topology & Dependency Boundaries

All modules comply with `backend/tach.toml` (`routers` -> `engine` + `schemas` + `dependencies` + `providers`, `engine` -> `db` + `schemas` + `providers`) and `frontend/.dependency-cruiser.cjs` (`types` leaf -> `api` / `utils` -> `hooks` -> `components`):

| Layer | Module | Responsibility |
|---|---|---|
| Schema (leaf) | `backend/app/schemas/workspace_gm.py` | Add `"number"` to `WorkspaceGmChangeValueKind`; add optional UI constraint fields on `WorkspaceGmChangeItem` (`allowed_values`, `min_value`, `max_value`, `nullable`). |
| Providers Service | `backend/app/providers/settings_service.py` | Fix `apply_settings` to copy `gm_model_role`, `gm_temperature`, `gm_max_tokens`, and `gm_tools_enabled` before incrementing `settings_revision` & persisting. |
| DB Subrepo | `backend/app/db/subrepos/user_model_settings.py`, `facade.py` | Add `get_user_model_settings_with_meta(user_id)` returning `(UserModelSettingsPayload | None, updated_at: str | None)` for optimistic concurrency without altering existing callers. |
| Engine Common | `backend/app/engine/workspace_gm/proposals_common.py` | Add `ProposalForbiddenError(status_code=403)` (`WorkspaceProposalError` subclass) and extend `merge_inline_edited_value` to handle `value_kind == "number"` (finite float/int bounds, optional `nullable` clear to `None`) and `allowed_values` enum validation. |
| Config Registry | `backend/app/engine/workspace_gm/config_registry.py` | Add `global_models` section (`min_role="admin"`, `writable=True`), `list_writable_config_sections`, role-scoped field allowlist + `_CONFIG_BLOCKLIST_FIELDS`, and secret-free `available_providers` (`{id, name, type, scope, is_enabled, models[:20]}`) on `global_models`, `model_routing`, and `user_model_settings`. |
| Config Proposals | `backend/app/engine/workspace_gm/config_proposal_common.py` | Section-scoped SHA-256 snapshot hashers (`AppSettings` revision + section values; `user_model_settings` `updated_at` + fields), blocklist assertions, `{provider_id, model}` validator, shared `validate_routing_rule_patch`, and profile-sampling validators. |
| Config Proposals | `backend/app/engine/workspace_gm/config_proposal_user.py` | Builder & applier for `profile_preferences` & `user_model_settings` enforcing `single_user_mode`, `allow_user_model_overrides` / `allow_user_providers`, `resolve_endpoint(..., store=repo.providers)`, base-cloning inherited `eff.*` defaults cleanly, and preserving untouched fields (`active_prompt_preset_id`). |
| Config Proposals | `backend/app/engine/workspace_gm/config_proposal_admin.py` | Builder & applier for `global_models`, `gm_settings`, `memory_config`, `model_routing`, `server_policies`, and `chloromancer_settings` enforcing `_require_system_provider`, BYOP coupling, exact `settings_revision == base_version`, and `apply_settings(..., persist=persist_fn, confirm_credential_purge=False)`. Note: `app/housekeeping/scheduler.py` reads `settings.chloromancer_interval_minutes` dynamically per cycle, so schedule changes take effect without restarting the scheduler. |
| Config Facade | `backend/app/engine/workspace_gm/config_proposals.py` | Unified `build_config_proposal` and `apply_config_proposal` dispatchers exported alongside `ProposalForbiddenError` from `engine/workspace_gm/__init__.py`. |
| Tools & Context | `backend/app/engine/workspace_gm/tools.py`, `context_builder.py` | Register 7th tool `propose_config_changes` with dynamically role-scoped `enum` (`list_writable_config_sections`), unify `_PROPOSAL_TOOL_NAMES`, catch `ProposalForbiddenError`, and update prompt & `WORKSPACE_GM_TOOLS_ADDENDUM`. |
| Router | `backend/app/routers/workspace_gm.py` | Extend `/apply` for `proposal.domain == "config"` (mapping `ProposalForbiddenError` -> `403`, `400`, `404`, `409`, `500` + `sanitize_log_value`). |
| Frontend Types | `frontend/src/types/workspaceGm.ts` | Add `"number"` value kind + `allowed_values`, `min_value`, `max_value`, `nullable` on `WorkspaceGmChangeItem`. |
| Frontend Utils | `frontend/src/utils/workspaceGmProposalHelpers.ts`, `frontend/src/utils/profilePreferences.ts` | Number/enum/nullable validation (`null` when `nullable`, finite numbers only, reject `NaN`), `profile`/`admin` dirty conflict checks, plus extracted `FALLBACK_BEHAVIOR_DEFAULTS` & `getBehaviorDefaultsFromSettings` from `ProfilePreferencesTab.tsx`. |
| Frontend UI & Hooks | `WorkspaceGmChangeRow.tsx`, `useWorkspaceModalSync.ts`, `ProfileModal.tsx`, `ProfilePreferencesTab.tsx` (<= 961 LOC), `AdminModal.tsx`, `CampaignModalsHost.tsx`, `AppModals.tsx`, `AppAuthenticatedWorkspace.tsx` | Numeric/enum/nullable inline controls, `hasPendingDraft` + dirty refs, in-place tab-preserving reload on `syncRevision` bump (`global_models` pinned on Admin `models`/`providers` tab), `refreshAppSettings` + `refreshProfileModels` + `refreshAuthStatus` + `workspaceGm.refreshStatus(true)`. |

---

## 2. End-to-End Flow (`propose_config_changes` → Apply → Live Refresh)

```mermaid
sequenceDiagram
    participant User
    participant Drawer as WorkspaceGmDrawer
    participant Modal as ProfileModal / AdminModal
    participant Router as /api/workspace/gm
    participant Engine as config_proposals
    participant Service as settings_service / repo

    User->>Drawer: "Enable GM tools and set temperature to 0.3"
    Drawer->>Router: POST /api/workspace/gm/chat
    Router->>Engine: LLM calls propose_config_changes("gm_settings", patches)
    Engine->>Engine: Check role + allowlist + snapshot hash + settings_revision
    Router-->>Drawer: SSE event: proposal (status="pending", base_version=rev)
    User->>Drawer: Unchecks / edits fields inline -> clicks Apply Selected
    Drawer->>Drawer: checkOpenModalDirtyConflict(proposal, openModalState)
    alt Modal is open with unsaved edits
        Drawer-->>User: Inline error banner ("Save or discard open modal edits first")
    else Clean or closed
        Drawer->>Router: POST /api/workspace/gm/proposals/{msg}/{prop}/apply
        Router->>Engine: apply_config_proposal(re-check role, revision & hash)
        Engine->>Service: apply_settings(confirm_credential_purge=False) / save_user_model_settings
        Service-->>Engine: Updated settings / UserModelSettingsPayload
        Router-->>Drawer: WorkspaceGmProposalApplyResponse
        Drawer->>Modal: Refresh appSettings / profileModels + bump syncRevision
        Drawer->>Drawer: workspaceGm.refreshStatus(true)
    end
```

---

## 3. Inline Editor Dispatch Strategy (`WorkspaceGmChangeRow`)

- `value_kind == "number"` renders a bounded `<input type="number">` (`min={change.min_value}`, `max={change.max_value}`, `step="any"`) plus a "Clear / Inherit" checkbox when `change.nullable === true` (`null` clears optional caps/overrides).
- `value_kind == "string"` with `allowed_values?.length` renders a `<select>` element constrained to those valid options (e.g., `gm_model_role`, `agent_dispatch_mode`, `persona_disclosure_mode`).
- `value_kind == "boolean"` sets `editable_inline = false` (the checklist row checkbox itself controls applying or skipping the boolean toggle).
- `value_kind == "string_list"` (e.g., `fast_trigger_keywords` inside routing rules) continues using `TagChipsInput` exclusively.
- Coupled `{provider_id, model}` items (`editable_inline=False`) render cleanly as read-only structured Before → After diffs without free-text inline overrides.

---

## 4. Security Threat Model Summary

| Threat | Defense |
|---|---|
| Standard user reading or editing admin settings | Single role-scoped `config_registry` enforced on read (`get_config_section`), tool build (`propose_config_changes`), and `/apply` commit. |
| Role demotion / override revocation between propose and apply | `/apply` re-evaluates `current_user.role`, `allow_user_model_overrides`, `allow_user_providers`, and `single_user_mode` live at commit time. |
| SSRF / credential exposure via `base_url` or `api_key` | Fields excluded from read serialization, tool schemas, and `ALLOWLISTED_OBJECT_INLINE_SUBFIELDS`; provider selection restricted to verified `provider_id`s. |
| `browser_only` credential wipe / irreversible data loss | `provider_credential_store` permanently on hard blocklist; `apply_settings(..., confirm_credential_purge=False)` enforced; `inactive_user_purge_days` / policies gated to admins only. |
| Stale `settings_revision == 0` overwrite bypass | Explicit pre-check `int(settings.settings_revision) != int(proposal.base_version)` in `config_proposal_admin.py` before calling `apply_settings`. |
| Indirect prompt injection from untrusted assets triggering sneaky config flips | Config diffs come strictly from deterministic backend serializer + curated schema labels; nothing commits without explicit user **Apply Selected**. |
