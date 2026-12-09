---
feature: workspace-neuromancer-config
target_version: 0.110.0
epic: workspace-neuromancer
github_issue: 25
document_type: review
status: completed
last_updated: 2026-12-09
---

# Pre-Implementation Review & Traps
## Configuration Change Proposals: User & Admin Settings (Phase 3)

**Epic:** [Global Workspace Neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#25](https://github.com/diegolima/CyberCantina/issues/25)

---

### Trap 1: `apply_settings` Silently Drops `gm_*` Fields
- **Codebase Reality:** `backend/app/providers/settings_service.py::apply_settings` (lines 108–136) copies `actor_profile`, `clerk_profile`, `memory_config`, `chloromancer_interval_minutes`, etc. onto global `settings`, **but omits `gm_model_role`, `gm_temperature`, `gm_max_tokens`, and `gm_tools_enabled`**. Any admin proposal saving `gm_settings` would silently lose changes unless fixed!
- **Planned Mitigation:** Stage 1 updates `settings_service.py::apply_settings` (and its rollback restore fields automatically via `AppSettings.model_fields`) to copy all four `gm_*` attributes and adds a unit test asserting `gm_*` changes persist into both runtime `settings` and `persist_settings`.

### Trap 2: `settings_revision == 0` Wildcard Bypass in `apply_settings`
- **Codebase Reality:** `settings_service.py:59` checks `if updated.settings_revision not in (0, settings.settings_revision)`. On a fresh server (`settings_revision == 0`), if an admin stages a proposal with `base_version = 0` and someone saves Settings (`settings_revision` becomes `1`), passing `updated.settings_revision = 0` to `apply_settings` would **bypass** stale detection!
- **Planned Mitigation:** Enforce `if proposal.base_version is None or int(settings.settings_revision) != int(proposal.base_version): raise ProposalConflictError(...)` inside `config_proposal_admin.py` **before** calling `apply_settings`, plus verify canonical SHA-256 section snapshot hash equality, and test `0 -> 1 -> 409 Conflict` explicitly.

### Trap 3: Single-User Passwordless Mode Authority on `user_model_settings`
- **Codebase Reality:** `backend/app/routers/settings.py:530-536` zeroes out `actor_profile`, `clerk_profile`, `chapter_actor_profile`, `clerk_mirrors_actor`, and `model_routing` on `PUT /api/profile/models` when `repo.is_single_user_passwordless_mode()` is `True`, because global `AppSettings` is the single authority for model roles/routing.
- **Planned Mitigation:** In `config_proposal_user.py`, reject patches targeting model profiles, `clerk_mirrors_actor`, or `model_routing` on `user_model_settings` when `repo.is_single_user_passwordless_mode()` is `True`, returning a curated validation message pointing to `global_models` / `model_routing`.

### Trap 4: Standard-User Privilege Escalation, Secret Leakage & `ProviderStore` Path Mismatch
- **Codebase Reality:** A standard user could try calling `propose_config_changes` on admin sections (`global_models`, `chloromancer_settings`, etc.), or an admin could be demoted to `"user"` (or `allow_user_model_overrides` disabled) between staging a proposal and clicking `/apply`. Additionally, calling `resolve_endpoint(...)` without `store=repo.providers` falls back to `ProviderStore(settings.db_path)`, causing isolated temp-DB tests and non-default `db_path` runs to miss registered providers, while config proposals need to validate provider IDs/models without exposing secret `api_key`/`base_url` fields.
- **Planned Mitigation:**
  1. Build the `propose_config_changes` `"section"` enum dynamically from `list_writable_config_sections(is_admin=is_admin)` and enforce `spec.min_role == "admin"` and `allow_user_model_overrides` / `allow_user_providers` checks at **both** proposal-build time (`build_config_proposal`) and apply time (`apply_config_proposal`), raising `ProposalForbiddenError` (`status_code=403`) or curated `ProposalValidationError` (`status_code=400`) without inspecting or echoing admin values.
  2. Pass `store=repo.providers` explicitly to every `resolve_endpoint(...)` call and expose secret-free `available_providers` (`{id, name, type, scope, is_enabled, models[:20]}`) on `global_models`, `model_routing`, and `user_model_settings` snapshots.

### Trap 5: Hard Blocklist Against SSRF, Credential Purges, Themes & Prompts
- **Codebase Reality:** Allowing direct edits to `base_url`, `api_key`, `provider_credential_store`, `embedding_profile`, `active_theme_id`, or `active_prompt_preset_id` opens SSRF vectors, triggers `browser_only` stored-credential wipes, or breaks vector retrieval spaces.
- **Planned Mitigation:** Maintain an explicit `_CONFIG_BLOCKLIST_FIELDS` set validated against every patch field AND stripped inside `merge_config_inline_edited_value`; keep `confirm_credential_purge=False` on `apply_settings`; never accept raw endpoint URLs or credentials.

### Trap 6: Coupled Partial-Apply Invariants, Shared Rule Validation & `user_model_settings` Preservation
- **Codebase Reality:** Batched checklist items let the user uncheck individual items before clicking **Apply Selected**. Unchecking `model` while keeping `provider_id` leaves an invalid pair; unchecking `allow_user_model_overrides` while enabling `allow_user_providers` violates BYOP coupling; lowering `working_memory_turns` below `min_working_memory_turns` breaks memory tiers; `save_user_model_settings` overwrites the whole JSON/SQL row if `active_prompt_preset_id` or `updated_at` isn't preserved; and `user_override` slots with `None` fields (`actor_profile`, `gm_profile`, `memory_profile`) would revert to bare `ModelProfile` defaults (`"llama3.1:8b"`) if not base-cloned from effective inherited settings.
- **Planned Mitigation:**
  1. Group `{provider_id, model}` changes as a single atomic `object` change item (`editable_inline=False`) and lock `boolean` changes to `editable_inline=False` so checkbox toggles and partial rule selections stay unambiguous.
  2. Validate post-merge BYOP coupling (`allow_user_providers` -> `allow_user_model_overrides`), `min_working_memory_turns <= working_memory_turns`, and shared `validate_routing_rule_patch` invariants across selected changes, returning curated `400` on invalid partial combinations.
  3. Hydrate `config_proposal_user.py`'s base payload from existing `repo.get_user_model_settings(user.id)` (including `updated_at` for CAS) and base-clone missing `user_override` fields from effective `eff.*` (stripping resolved `base_url`/`api_key`/`resolved`), keeping `active_prompt_preset_id` and unselected columns untouched.

### Trap 7: Self-Modification Feedback Loop (Disabling Tools or Changing GM Role)
- **Codebase Reality:** A user or admin can propose disabling `gm_tools_enabled` or switching `gm_model_role` (`primary` ↔ `clerk`). Without refreshing frontend `workspaceGm.status`, the drawer header pill and tool capabilities become stale.
- **Planned Mitigation:** `useWorkspaceModalSync.ts` always triggers `refreshAppSettings()`, `refreshProfileModels()`, and `workspaceGm.refreshStatus(true)` after any `target_kind === "settings_section"` apply succeeds.

### Trap 8: `ProfilePreferencesTab.tsx` (`956/961` LOC Ceiling) & Debounced Auto-Save Race
- **Codebase Reality:** `ProfilePreferencesTab.tsx` currently sits at `956` LOC against a grandfathered cap of `961` LOC in `scripts/code_budget_baseline.json` (only **5 lines** of headroom!). Furthermore, it uses a `400ms` debounced auto-save loop (`saveTimerRef`, `pendingPayloadRef`, `saveState`: `"idle" | "saving" | "saved" | "paused" | "error"`). Simply checking `saveState` misses the 400ms window before `setSaveState("saving")` fires, and remounting the entire `ProfileModal` via React `key` would lose the user's open subtab (`models` vs `routing`).
- **Planned Mitigation:**
  1. Extract `FALLBACK_BEHAVIOR_DEFAULTS` and `getBehaviorDefaultsFromSettings` into `frontend/src/utils/profilePreferences.ts` to reclaim ~50 LOC of headroom below `961` LOC, and keep `ProfilePreferencesTab.tsx <= 961` LOC (verify immediately with `check_code_budgets.py --check`).
  2. Track an explicit `hasPendingDraft` React state (set `true` on enqueue, cleared on flush/clear) and report `preferencesDirty` whenever `hasPendingDraft || (saveState !== "idle" && saveState !== "saved") || modelsDeckInvalid > 0 || behaviorInvalid > 0`, while keeping `ProfileAppearanceTab` dirtiness (`appearanceDirty`) isolated so theme drafts don't block model config proposals.
  3. Trigger in-place reload inside `ProfilePreferencesTab` via a `syncRevision?: number` prop (`useEffect` calling `loadProfileModels()` without unmounting or losing `activePrefTab`).

### Trap 9: `AdminModal.tsx` Unsaved State, Lazy Tabs & `global_models` Context Pinning
- **Codebase Reality:** `AdminModal.tsx` holds `appSettingsForm` state across tabs (`users`, `providers`, `models`, `server`), with no existing `isDirty` boolean. Also, the Models/Server tabs are lazy-loaded (`appSettingsForm` stays `null` until entering `models`, `providers`, `prompts`, or `server`), and `AppModals.tsx` currently pins `gm_settings` when opening `models`/`providers`.
- **Planned Mitigation:** Track `baselineSettingsJsonRef` inside `AdminModal.tsx` (set on `loadSettings` and on `submitSettingsUpdate` success), report `adminDirty = Boolean(pendingPurgeConfirm) || (appSettingsForm !== null && JSON.stringify(appSettingsForm) !== baselineSettingsJsonRef.current)` via ref-backed `onAdminDirtyChange`, skip `loadSettings()` on `syncRevision` when `appSettingsForm === null`, update `AppModals.tsx` to pin `global_models` on Admin `models`/`providers` tabs, and sync AuthContext (`refreshAppSettings`, `refreshProfileModels`, `refreshAuthStatus`) + `workspaceGm.refreshStatus(true)` after config applies.

### Trap 10: Raw Exception Leakage (`py/stack-trace-exposure`), Inline Numeric Validation, Existing Tool Tests & Clean-Room TypeScript
- **Codebase Reality:** Pydantic `ValidationError` or unexpected `HTTPException`s could echo internal field names/traces if serialized via `str(exc)`. Extending `proposals_common.py` with `"number"`/`nullable`/`allowed_values` and `tools.py` with a 7th tool affects `buildEditedValuesPayload` (`NaN` / `null` handling) and existing tests (`test_workspace_gm_proposals_router.py` `assert len(tools) == 6`). Mutating the global `settings` singleton in admin config tests could pollute later test cases, and frontend TypeScript checks run without `@types/node`.
- **Planned Mitigation:**
  1. Catch Pydantic/ValueError inside `config_proposal_*` and raise curated `ProposalValidationError` / `ProposalConflictError` / `ProposalForbiddenError` (`status_code=400`/`409`/`403`) with `.user_message`, keep `/apply` catch-all `500` static, and verify via negative leak assertions in `test_workspace_gm_config_router.py`.
  2. Extend `merge_inline_edited_value` in `proposals_common.py` for `"number"` (finite bounds/type checks), `nullable`, and `allowed_values`, reject `NaN` while allowing `null` when `nullable: true` in `workspaceGmProposalHelpers.ts`, and lock `boolean` items to `editable_inline=False`.
  3. Unify `_PROPOSAL_TOOL_NAMES` in `tools.py`, update `test_workspace_gm_proposals_router.py`'s tool-count expectation (`6 -> 7`), restore mutated global `settings` fields in Stage 2 tests, and verify frontend compilation with `npx tsc --typeRoots ./node_modules/@types --noEmit`.
