---
feature: admin-ux-single-user-polish
target_version: 0.63.0
document_type: plan
status: completed
last_updated: 2026-12-01
---

# Implementation Plan — Admin UX Follow-Up & Single-User Mode Consolidation

## Phase 0: Worktree & Feature Package (Current Gate)
- [x] Create isolated worktree `.worktrees/admin-ux-single-user-polish` on branch `feat/admin-ux-single-user-polish`
- [x] Author `FRD.md` (`docs/features/0.63.0-admin-ux-single-user-polish/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/0.63.0-admin-ux-single-user-polish/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/0.63.0-admin-ux-single-user-polish/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

---

## Phase 1: Full Removal of Dead `delegate_cognition_to_clerk`
- [x] Backend cleanup (keeping legacy `cantina_settings.json` / SQLite columns safely ignored):
  - Remove `delegate_cognition_to_clerk` from `backend/app/config.py` (`AppSettings`), `backend/app/schemas/auth.py` (`UserModelSettingsPayload`, `ProfileModelSettingsResponse`, `UserModelSettingsRecord`), `backend/app/providers/settings_service.py`, and `backend/app/routers/settings.py`.
  - Remove `delegate_cognition_to_clerk` from `backend/app/dependencies.py` (`EffectiveModels`, `resolve_effective_models`, and update `get_effective_user_model_settings` from 5-tuple to 4-tuple `(actor, clerk, wm_turns, max_flags)`).
  - Update all callers and mocks of `get_effective_user_model_settings`: `backend/app/routers/campaign_routes/turn_streaming.py`, `backend/app/routers/enrich.py`, `backend/app/routers/campaign_routes/crud_and_state.py`, `backend/app/routers/characters.py`, `backend/app/routers/worlds.py`, `backend/tests/test_auth_and_tenancy.py`, `backend/tests/test_character_agents_and_arbitration.py`, `backend/tests/test_interactive_map_editor.py` (plus any other hits found by grep).
  - Remove `delegate_cognition_to_clerk` from `backend/app/db/schema.sql`, `backend/app/db/repos/schema_init.py`, and `backend/app/db/repos/auth_users.py`.
- [x] Frontend cleanup:
  - Remove `delegate_cognition_to_clerk` / `delegateCognitionToClerk` fields from `frontend/src/types/providers.ts`, `frontend/src/types/auth.ts`, `frontend/src/utils/profilePreferences.ts`, `frontend/src/components/auth/ProfilePreferencesTab.tsx`, and remove the `Delegate Cognition to Clerk` row from `frontend/src/components/auth/ProfileBehaviorCards.tsx`.
  - Update affected frontend test fixtures (`profileModalUi.test.tsx`, `serverConfigAndAuth.test.tsx`, `gmTalkUi.test.tsx`, `appearanceStudio.test.tsx`, `adminProvidersModelsUx.test.tsx`, `browserCredentialStoreUi.test.tsx`, `videoAndGovernance.test.tsx`, `profilePreferences.test.ts`, `webgpuProfileSwitch.test.ts`).

## Phase 2: Model Subtitles & `InfoTooltip` Polish
- [x] Update `frontend/src/components/models/modelFormatting.ts` (`roleDisplayMeta`):
  - `actor` -> `title: "Primary"`, `subtitle: "Main Prose"`
  - `clerk` -> `title: "Auxiliary"`, `subtitle: "Cognition & Clerk"`
  - Update `frontend/src/components/models/__tests__/modelFormatting.test.ts` (and check `SettingsModal.tsx` if any unused legacy strings reference Phase 3/4).
- [x] Update `frontend/src/components/auth/AdminServerConfigTab.tsx`:
  - Move the 6 conceptual descriptions (`Allow self-registration`, `Enforce per-user media storage limit`, `Allow image uploads`, `Allow video uploads`, `Automatically purge inactive user accounts`, `Purge Non-Built-In Media`) into `<InfoTooltip align="left" />` sibling controls while keeping destructive warnings (`Selecting Images automatically includes Videos...`, `Run Cleanup Now` alert) inline.
- [x] Update `frontend/src/components/PromptPresetsManager.tsx`:
  - Add `<InfoTooltip>` beside `"Prompt Presets Store"`.
  - Move each prompt's `meta.description` from the expanded body into an `<InfoTooltip align="left" />` beside `meta.title` in the accordion header (keeping `currentPreset.description` inline and `PromptRoleCard.tsx` button-free).

## Phase 3: Single-User Local Mode Consolidation
- [x] Backend single-source-of-truth & non-destructive startup promotion:
  - Add `consolidate_single_user_overrides()` in `backend/app/providers/seeder.py` (invoked during `backend/app/main.py` lifespan when `repo.is_single_user_passwordless_mode()` is true):
    - Promote server-stored `scope == "user"` providers (`credential_storage != "browser"`) in-place to `scope = "system"`, `owner_id = None`, `network_restricted = False` (resolving name clashes, preserving `id`).
    - Leave `credential_storage == "browser"` providers untouched.
    - Promote active personal `actor_profile` / `clerk_profile` / `clerk_mirrors_actor` / `model_routing` into global `AppSettings` (when referenced providers are usable/promoted) and clear those 4 personal override columns on `user_model_settings` while preserving Behavior/Prompt settings.
  - Update `resolve_effective_models()` (`backend/app/dependencies.py`) and `GET`/`PUT /api/profile/models` (`backend/app/routers/settings.py`) so in `single_user_mode`:
    - `user_model_settings` Behavior and Prompt Preset fields always apply and remain editable without locking.
    - Global `AppSettings` is the sole source of truth for `actor_profile`, `clerk_profile`, `clerk_mirrors_actor`, and `model_routing`.
  - Update `backend/app/db/provider_store.py` (`ProviderStore.promote_to_system`) for promoting a personal provider in-place while keeping `tach check` boundaries clean.
- [x] Frontend consolidation:
  - Pass `singleUserMode` from `AdminModal.tsx` to `AdminModelsTab.tsx`; disable/grey out the **User policies** card in `singleUserMode` with a clear notice (`"User policies only apply in multi-user mode. Set an admin password in Profile → Account to enable multi-user accounts."`) without mutating saved flags.
  - Update `resolveProfilePrefSubTab()` in `frontend/src/utils/profilePreferences.ts` to accept `singleUserMode?: boolean` and clamp `"providers"` / `"models"` / default to `"prompts"` (or `"behavior"` if explicitly requested).
  - Pass `singleUserMode` and `onOpenAdminTab` from `AppModals.tsx` → `ProfileModal.tsx` → `ProfilePreferencesTab.tsx`:
    - Hide **Providers** and **Models** sub-tabs in `singleUserMode`.
    - Suppress `"Locked"` badges on `Preferences` and `Behavior` in `singleUserMode`.
    - Render a concise `"Providers & models are managed in Admin Settings"` banner/button jumping to Admin Settings (`providers` or `models`) while keeping **Prompts & Presets** and **Behavior** unlocked.
  - Check `App.tsx` model-settings navigation entry points so `singleUserMode` opens Admin Settings → Models cleanly when appropriate.
  - Add/adjust CSS in `frontend/src/styles/11-prompts-and-admin.css` using tokens from `00-tokens.css` (zero `!important`).

## Phase 4: Tests, Architecture Docs & Full Verification
- [x] Add backend tests covering:
  - Single-user startup promotion (promotes server-stored personal provider in-place preserving `id`, promotes active personal model/routing overrides into `AppSettings` and clears personal model-override columns, leaves `credential_storage == "browser"` providers and Behavior settings untouched).
  - Single-user `resolve_effective_models()` using `AppSettings` for Actor/Clerk/Routing while honoring Behavior settings even when `allow_user_model_overrides` is false.
  - Legacy `cantina_settings.json` with `"delegate_cognition_to_clerk": false` loading cleanly.
- [x] Add/update frontend Vitest tests covering:
  - `roleDisplayMeta` subtitles (`"Main Prose"`, `"Cognition & Clerk"`, `"Semantic Memory & Recall"`).
  - `AdminServerConfigTab` and `PromptPresetsManager` `InfoTooltip` triggers (and absence of dead `Delegate Cognition to Clerk` in `ProfileBehaviorCards`).
  - `AdminModelsTab` disabled **User policies** card in `singleUserMode`.
  - `ProfileModal` / `ProfilePreferencesTab` hiding **Providers** & **Models** sub-tabs in `singleUserMode`, suppressing `"Locked"` badges, routing `resolveProfilePrefSubTab` to `"prompts"`, and keeping **Behavior** unlocked.
- [x] Run full verification suite inside `.worktrees/admin-ux-single-user-polish/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned `../cybercantina-wiki` Updates (Deferred Until Merge)
Record only; apply and commit in `../cybercantina-wiki` (`master`) during the merge step:
1. `Authentication-Multi-User-and-Security.md`:
   - Remove `Delegate Cognition to Clerk` from the **Behavior** sub-tab list.
   - Document Single-User Local Mode behavior: **User policies** is disabled in Admin Settings, **Providers** & **Models** are managed solely in Admin Settings (hidden from Profile Preferences, with automatic non-destructive promotion of any server-stored personal providers/overrides on startup), and **Prompts & Presets** + **Behavior** remain unlocked in Profile.
2. `Providers-Models-and-Embeddings.md`:
   - Align role card descriptions (**Primary — Main Prose**, **Auxiliary — Cognition & Clerk**, **Vectors — Semantic Memory & Recall**).
   - Note that in Single-User Local Mode, providers and role assignments live exclusively in **Admin Settings**.
3. `Prompt-Customization-and-Presets.md` (and `Installation-and-Setup.md` / `First-Campaign-and-Interface-Tour.md` if applicable):
   - Note `InfoTooltip` (`ⓘ`) prompt descriptions in accordion headers and Server Configuration policy tooltips.
