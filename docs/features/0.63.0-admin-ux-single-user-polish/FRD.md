---
feature: admin-ux-single-user-polish
target_version: 0.63.0
document_type: frd
status: completed
last_updated: 2026-12-01
---

# Feature Requirements Document — Admin UX Follow-Up & Single-User Mode Consolidation

## 1. Overview & Motivation

Following the initial Admin Providers & Models UX polish (`0.62.0`), four remaining sources of confusion and clutter exist in the Admin and Profile settings surfaces:
1. **`delegate_cognition_to_clerk` is dead code:** Phase 3 character cognition always runs on the Clerk model (`backend/app/engine/cognition/runner.py`), yet the unused `Delegate Cognition to Clerk` toggle still appears in **Profile → Preferences → Behavior** and the wiki, misleading users into thinking toggling it switches cognition models.
2. **Stale model role descriptions:** `roleDisplayMeta()` in `frontend/src/components/models/modelFormatting.ts` still labels Primary as `"Phase 3 Prose & Cognition"` and Auxiliary as `"Phase 1 & 4 Pre-turn Clerk"`—reflecting obsolete 4-phase numbering and falsely claiming Primary handles cognition.
3. **Verbose inline policy text in Server Configuration and Prompts & Presets:** `AdminServerConfigTab` and `PromptPresetsManager` still show multi-sentence policy descriptions inline instead of using `InfoTooltip`, whereas the Providers and Models tabs already adopted `InfoTooltip`.
4. **Split-brain provider & model settings in Single-User Local Mode:** On single-user passwordless installs (especially fresh non-Ollama installs where `seeder.py` enables BYOP and overrides by default), users see **both** Admin Settings and **Profile → Preferences → Providers / Models**, plus an active **User policies** card in Admin Settings. Any accidental edit in Profile silently shadows Admin Settings.

---

## 2. Requirements

### 2.1 Complete Removal of `delegate_cognition_to_clerk`
1. **Backend cleanup:**
   - Remove `delegate_cognition_to_clerk` from `AppSettings` (`backend/app/config.py`), `UserModelSettingsPayload` / `ProfileModelSettingsResponse` / `UserModelSettingsRecord` (`backend/app/schemas/auth.py`), `EffectiveModels` and `resolve_effective_models` and `get_effective_user_model_settings` (`backend/app/dependencies.py`, changing the helper's return tuple from 5-tuple to 4-tuple `(actor, clerk, wm_turns, max_flags)` and updating all callers), `routers/settings.py`, `providers/settings_service.py`, `routers/campaign_routes/turn_streaming.py`, `db/schema.sql`, `db/repos/schema_init.py`, and `db/repos/auth_users.py`.
   - Backward compatibility: existing `cantina_settings.json` files with `"delegate_cognition_to_clerk"` must continue loading cleanly (`AppSettings` ignores extra keys), and existing SQLite databases retaining the legacy column must continue working without requiring destructive table rebuilds.
2. **Frontend cleanup:**
   - Remove `delegate_cognition_to_clerk` / `delegateCognitionToClerk` from `frontend/src/types/{providers,auth}.ts`, `frontend/src/utils/profilePreferences.ts`, `frontend/src/components/auth/ProfilePreferencesTab.tsx`, and remove the `Delegate Cognition to Clerk` toggle block from `frontend/src/components/auth/ProfileBehaviorCards.tsx`.
3. **Wiki cleanup (at merge):**
   - Clear references to `Delegate Cognition to Clerk` from `../cybercantina-wiki/Authentication-Multi-User-and-Security.md` and check all other wiki pages for stale cognition-delegation claims.

### 2.2 Model Role Card Subtitles (`roleDisplayMeta`)
Update `frontend/src/components/models/modelFormatting.ts`:
- Keep card titles **`Primary`**, **`Auxiliary`**, **`Vectors`**.
- Update subtitles to phase-free, user-friendly labels:
  - `actor` (`Primary`): `"Main Prose"`
  - `clerk` (`Auxiliary`): `"Cognition & Clerk"`
  - `vectors` / `embedding` (`Vectors`): `"Semantic Memory & Recall"` (unchanged)

### 2.3 `InfoTooltip` Coverage in Server Configuration & Prompts & Presets
1. **Server Configuration (`frontend/src/components/auth/AdminServerConfigTab.tsx`):**
   - Move the 6 conceptual policy descriptions into `<InfoTooltip>` icons beside their titles/checkboxes:
     1. `Allow self-registration`
     2. `Enforce per-user media storage limit`
     3. `Allow image uploads for non-admin users`
     4. `Allow video uploads for non-admin users`
     5. `Automatically purge inactive user accounts`
     6. `Purge Non-Built-In Media` base description (beside the section header)
   - Keep dynamic destructive warnings inline (`Selecting Images automatically includes Videos...` cascade warning when `purgeImages` is checked; `Run Cleanup Now` confirmation alert).
2. **Prompts & Presets (`frontend/src/components/PromptPresetsManager.tsx`):**
   - Add an `<InfoTooltip>` beside `"Prompt Presets Store"` explaining built-in read-only presets vs. cloned custom presets.
   - Move each prompt's `meta.description` out of the expanded accordion body into an `<InfoTooltip>` beside `meta.title` in the accordion header so admins can inspect prompt purpose without expanding each item.
   - Keep the selected preset's own summary (`currentPreset.description`) visible inline, and keep `PromptRoleCard.tsx` free of nested `<button>` tags.

### 2.4 Single-User Local Mode Consolidation
1. **Admin Settings → Models (`singleUserMode === true`):**
   - Pass `singleUserMode` from `AdminModal.tsx` to `AdminModelsTab.tsx`.
   - Disable/grey out the **User policies** card (`disabled` inputs/selects + muted visual state) and show a clear notice: *"User policies only apply in multi-user mode. Set an admin password in Profile → Account to enable multi-user accounts."*
   - Preserve the stored multi-user policy flags in `appSettingsForm` so switching to multi-user mode later retains previously configured choices.
2. **Profile → Preferences (`singleUserMode === true`):**
   - Pass `singleUserMode` and `onOpenAdminTab?: (tab: "providers" | "models") => void` from `AppModals.tsx` → `ProfileModal.tsx` → `ProfilePreferencesTab.tsx`.
   - Hide the duplicate **Providers** and **Models** sub-tabs when `singleUserMode` is active; route `resolveProfilePrefSubTab` away from `"providers"` / `"models"` to `"prompts"` (preserving `"behavior"` when explicitly requested).
   - Display a compact, non-intrusive notice/link in `ProfilePreferencesTab` pointing to **Admin Settings** (closing Profile and opening Admin on `"providers"` or `"models"`) so solo admins always know where providers and models live.
   - Keep **Prompts & Presets** and **Behavior** completely unlocked in `singleUserMode` with **zero `"Locked"` badges** (neither on the top `Preferences` tab nor on the `Behavior` sub-tab), preserving access to **GM Talk**, **Persona Disclosure Strategy**, and memory/turn tuning.
   - When `App.tsx` triggers navigation to model settings (e.g., from WebGPU/Home notices) during `singleUserMode`, route to `AdminModal` (`"models"`) rather than `ProfileModal`.
3. **Backend Single-Source-of-Truth & Non-Destructive Startup Promotion:**
   - Add a startup helper (`consolidate_single_user_overrides` in `backend/app/providers/seeder.py`, invoked in `backend/app/main.py` lifespan when `repo.is_single_user_passwordless_mode()` is true):
     - **Promote server-stored personal providers:** Any `scope == "user"` provider owned by the sole passwordless admin with `credential_storage != "browser"` is promoted in-place to `scope = "system"`, `owner_id = None`, `network_restricted = False` (resolving name collisions via `unique_default_name` while preserving provider `id` so existing model/routing references stay valid).
     - **Never delete browser-stored credentials:** Any `credential_storage == "browser"` personal providers remain untouched so local browser vault keys are never silently destroyed.
     - **Promote active personal model/routing overrides:** If the sole admin's `user_model_settings` has non-null `actor_profile`, `clerk_profile`, `clerk_mirrors_actor`, or `model_routing` referencing usable/promoted providers, copy them into global `AppSettings` and persist (`persist_settings`), then clear those 4 model-override columns (`actor_profile = None`, `clerk_profile = None`, `clerk_mirrors_actor = None`, `model_routing = None`) on `user_model_settings`—preserving all Behavior fields (`gm_*`, `persona_disclosure_mode`, memory limits, `active_prompt_preset_id`).
   - In `resolve_effective_models()` (`backend/app/dependencies.py`) whenever `repo.is_single_user_passwordless_mode()` is true:
     - Always load `user_model_settings` for Behavior/Prompt fields even if `allow_user_model_overrides` and `allow_user_providers` are `False`.
     - Treat global `AppSettings` as the **sole source of truth** for `actor_profile`, `clerk_profile`, `clerk_mirrors_actor`, and `model_routing` (ignoring any personal model/routing overrides).
   - In `GET /api/profile/models` and `PUT /api/profile/models` (`backend/app/routers/settings.py`): allow Behavior/Prompt saves cleanly in single-user mode regardless of `allow_user_model_overrides`, and do not surface false `"Locked"` or shadowed model overrides to the single-user admin.
