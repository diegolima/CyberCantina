---
feature: admin-ux-single-user-polish
target_version: 0.63.0
document_type: review
status: completed
last_updated: 2026-12-01
---

# Pre-Implementation Architectural Review — Admin UX Follow-Up & Single-User Mode Consolidation

## Architectural Traps & Mitigations

### 1. Tuple Unpacking Breakage in `get_effective_user_model_settings()`
- **Trap:** `backend/app/dependencies.py:452` defines `get_effective_user_model_settings()` returning a 5-tuple `(eff.actor, eff.clerk, eff.working_memory_turns, eff.delegate_cognition_to_clerk, eff.max_scene_flags)`. Multiple routers and tests unpack all 5 elements (`turn_streaming.py`, `enrich.py`, `crud_and_state.py`, `test_auth_and_tenancy.py`, `test_character_agents_and_arbitration.py`, plus `test_interactive_map_editor.py` mocking its return value!). Changing it to a 4-tuple without updating every single call site and mock causes runtime `ValueError` / test failures.
- **Mitigation:**
  - Grep all references to `get_effective_user_model_settings` across `backend/app/` and `backend/tests/` (including `monkeypatch` / `patch` targets like `test_interactive_map_editor.py:639`), update every 5-tuple unpack and test assertion (`len(...) == 4`), and verify with `pytest`.

### 2. Legacy `cantina_settings.json` & Existing SQLite Schema Compatibility
- **Trap:** Existing installations already have `"delegate_cognition_to_clerk": false` persisted in `cantina_settings.json` and a `delegate_cognition_to_clerk` column in `user_model_settings`.
- **Mitigation:**
  - Confirmed `AppSettings` (`backend/app/config.py:331`) uses Pydantic's default `extra="ignore"` so unknown keys in `cantina_settings.json` are silently ignored on load and omitted on next save.
  - Removing `delegate_cognition_to_clerk` from `schema.sql`, `schema_init.py`, and explicit column lists in `auth_users.py` (`SELECT` / `INSERT ... ON CONFLICT`) leaves existing SQLite tables 100% compatible with zero `ALTER TABLE DROP COLUMN` errors on older SQLite versions.

### 3. Single-User Startup Promotion: Preserving Provider IDs & Protecting Browser Keys
- **Trap:**
  - If startup promotion creates *new* system provider rows with new IDs and deletes old personal rows, any `actor_profile.provider_id`, `clerk_profile.provider_id`, or `model_routing` rule pointing at the old personal `id` breaks (and could fail `resolve_effective_models`).
  - Conversely, promoting a `credential_storage == "browser"` personal provider to `scope == "system"` would break it for server-side execution because its secret lives only in `localStorage` under the browser vault (`getProviderCredential`), never in `providers.secret_enc`.
  - Furthermore, promoting personal `actor_profile`/`clerk_profile` blindly when it references a non-promoted browser-only provider or a deleted provider would corrupt system defaults.
- **Mitigation:**
  - Promote server-stored personal providers (`scope == "user"` and `credential_storage != "browser"`) **in-place** via SQLite `UPDATE` keeping the exact `id`, setting `scope = 'system'`, `owner_id = NULL`, `network_restricted = 0`, and resolving any system name collision via `unique_default_name(record.name, scope='system', owner_id=None)`.
  - Leave `credential_storage == "browser"` providers untouched (`scope = 'user'`).
  - Only promote `user_model_settings.actor_profile` / `clerk_profile` / `model_routing` into `AppSettings` when their referenced `provider_id` resolves to a usable system provider (including newly promoted ones); still clear the personal override columns (`actor_profile`, `clerk_profile`, `clerk_mirrors_actor`, `model_routing`) on `user_model_settings` so Admin Settings becomes the single source of truth cleanly without orphaned shadowing.
  - Keep startup promotion **idempotent** and gated strictly behind `repo.is_single_user_passwordless_mode()`.

### 4. `resolve_effective_models()` & `PUT /api/profile/models` Gate in Single-User Mode
- **Trap:** `backend/app/dependencies.py:293-297` currently skips loading `user_model_settings` altogether unless `(settings.allow_user_model_overrides or settings.allow_user_providers)`. Meanwhile, `ProfileBehaviorCards` hosts settings with no Admin UI (**GM Talk**, **Persona Disclosure Strategy**). If an admin in single-user mode disables overrides (or single-user mode treats overrides as disabled), Behavior settings would silently stop applying!
- **Mitigation:**
  - Compute `single_user = get_repo().is_single_user_passwordless_mode()` inside `resolve_effective_models()` and `get_profile_models()`.
  - When `single_user` is true:
    - Load `user_model_settings` for Behavior/Prompt fields regardless of `allow_user_model_overrides` / `allow_user_providers`.
    - Ignore personal `actor_profile`, `clerk_profile`, `clerk_mirrors_actor`, and `model_routing` (global `AppSettings` is the sole authority).
  - In `AdminModelsTab`, disable the **User policies** controls visually/functionally when `singleUserMode` is true without mutating the underlying saved flags in `appSettingsForm`.

### 5. `ProfileModal` Sub-Tab Clamping & Modal Stacking Safety
- **Trap:**
  - `ProfileModal` uses `resolveProfilePrefSubTab()` (`frontend/src/utils/profilePreferences.ts`) which defaults to `"providers"` or `"models"` when `allow_user_providers` / overrides are on. If `providers` and `models` sub-tabs are hidden in `singleUserMode`, `activePrefTab` would point to a hidden tab and render blank content!
  - Opening `AdminModal` from inside `ProfileModal` without closing `ProfileModal` first stacks two `.modal-backdrop` modals.
  - `App.tsx` also has direct entry points (e.g., WebGPU upgrade/model-settings triggers or Home notices) that open `ProfileModal` with `initialTab="models"`.
- **Mitigation:**
  - Add `singleUserMode?: boolean` to `resolveProfilePrefSubTab()`: when true, never return `"providers"` or `"models"`—clamp to `"prompts"` (or `"behavior"` if `initialSubTab === "behavior"` / `initialTab === "behavior"`).
  - Wire `onOpenAdminTab?: (tab: "providers" | "models") => void` from `AppModals.tsx` (closing `ProfileModal` and opening `AdminModal` on the requested tab) through `ProfileModal` -> `ProfilePreferencesTab`.
  - Check `App.tsx` / `HomeScreen.tsx` entry points that open Profile Models so `singleUserMode` routes cleanly to Admin Models instead.

### 6. `<label>` & Accordion Button Isolation for `InfoTooltip`
- **Trap:** In `AdminServerConfigTab.tsx`, checkboxes currently wrap multi-line `<div>` descriptions inside `<label>`. Placing `<InfoTooltip>` (a `<button>`) inside `<label>` causes clicks on `ⓘ` to toggle or focus the checkbox in some browsers. Similarly, in `PromptPresetsManager.tsx`, `PromptRoleCard` is a `<button role="tab">` and cannot contain `<InfoTooltip>`.
- **Mitigation:**
  - In `AdminServerConfigTab.tsx`, separate each checkbox row into a flex wrapper (`<label>` for checkbox + title, sibling `<InfoTooltip align="left" />`).
  - In `PromptPresetsManager.tsx`, keep `<InfoTooltip>` beside `meta.title` inside the non-button `<div onClick={...}>` accordion header (`InfoTooltip` calls `e.stopPropagation()`), and do not add buttons inside `PromptRoleCard.tsx`.

### 7. Test Coverage & `css:audit`
- **Trap:** Removing `delegate_cognition_to_clerk` and changing `roleDisplayMeta` subtitles touches multiple existing frontend & backend test fixtures (`profileModalUi.test.tsx`, `modelFormatting.test.ts`, `appearanceStudio.test.tsx`, `gmTalkUi.test.tsx`, `serverConfigAndAuth.test.tsx`, `webgpuProfileSwitch.test.ts`, `profilePreferences.test.ts`, `test_auth_and_tenancy.py`, `test_character_agents_and_arbitration.py`, `test_interactive_map_editor.py`, etc.).
- **Mitigation:**
  - Update all affected fixtures cleanly and add targeted tests for single-user promotion/isolation, disabled User policies card, hidden Profile Providers/Models sub-tabs with unlocked Behavior/Prompts, new `roleDisplayMeta` subtitles, and new `InfoTooltip` placements.
  - Keep any new CSS classes in `11-prompts-and-admin.css` using tokens from `00-tokens.css` (zero `!important`, verified via `css:audit`).
