---
feature: prompt-governance-and-system-prompts
target_version: 0.85.0
document_type: plan
status: completed
last_updated: 2026-12-04
---

# Implementation Plan — Prompt Governance & Admin Advanced System Prompts

## Step 1: Worktree & Feature Package Gate
- [x] Create isolated worktree `.worktrees/prompt-governance-and-system-prompts` on branch `feat/prompt-governance-and-system-prompts`
- [x] Author & audit-harden `FRD.md` (`docs/features/TBD-prompt-governance-and-system-prompts/FRD.md`)
- [x] Author & audit-harden `REVIEW.md` (`docs/features/TBD-prompt-governance-and-system-prompts/REVIEW.md`)
- [x] Author & audit-harden `PLAN.md` (`docs/features/TBD-prompt-governance-and-system-prompts/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Backend Prompt Schemas, Registry & Metadata Modularization
- [x] Extend `backend/app/schemas/prompt.py` (leaf DTOs only, preserving `tach check`):
  - `PromptScope = Literal["preset", "system"]`
  - `PromptPresetCategory = Literal["storytelling", "cognition", "wizard"]`
  - `SystemPromptCategory = Literal["simulation", "spatial_and_memory", "fallback"]`
  - Add `scope` and `category` fields to `PromptMetadata`
  - Add `overridden_keys: list[str]` and `inactive_keys: list[str]` to `PromptPresetRecord`
  - Add `PromptEditPermissions` (`storytelling`, `cognition`, `wizard`, `can_manage_custom_presets`) and `edit_permissions` on `PromptDefaultsResponse`
  - Add `SystemPromptOverrideRecord`, `SystemPromptsAdminResponse`, and `SystemPromptUpdatePayload`
- [x] Create `backend/app/prompts/system_defaults.py` (non-exempt; keep `<= 800 LOC` file / `<= 150 LOC` functions) for newly surfaced engine defaults:
  - `PROMPT_KEY_CLERK_MEMORY_COMPACTION` (`clerk_memory_compaction_system`)
  - `PROMPT_KEY_PROP_SPAWN` (`prop_spawn_system`) + `DEFAULT_PROP_SPAWN_SYSTEM`
  - `PROMPT_KEY_MOVEMENT_PLAN_SUGGEST` (`movement_plan_suggest_system`) + `DEFAULT_MOVEMENT_PLAN_SUGGEST_SYSTEM` (with `{mode_instruction}`)
  - `PROMPT_KEY_ROUTINE_EXTRACTOR` (`routine_extractor_system`) + `DEFAULT_ROUTINE_EXTRACTOR_SYSTEM` (with `{mode_instruction}`)
- [x] Create `backend/app/prompts/metadata.py` (non-exempt; keep `<= 800 LOC` / `<= 150 LOC` functions) as authoritative registry for:
  - `PRESET_PROMPT_KEYS` (15 keys) and `SYSTEM_PROMPT_KEYS` (13 keys, including `clerk_improvise_location_system`)
  - `PRESET_PROMPTS_METADATA` (`scope="preset"`, categories `storytelling` / `cognition` / `wizard`)
  - `SYSTEM_PROMPTS_METADATA` (`scope="system"`, categories `simulation` / `spatial_and_memory` / `fallback`)
  - `PROMPTS_METADATA` (combined 28 entries) and helpers (`get_prompt_scope`, `get_prompt_category`, `is_preset_prompt_key`, `is_system_prompt_key`)
- [x] Update `backend/app/prompts/defaults.py` and `backend/app/prompts/__init__.py` to register all 28 keys in `FACTORY_DEFAULT_PROMPTS` / `ALL_PROMPT_KEYS`, scope `BUILTIN_PRESETS` to `PRESET_PROMPT_KEYS` only, and continue exporting `FACTORY_DEFAULT_PROMPTS` + `PROMPTS_METADATA` from `defaults.py` (required by `backend/app/prompts/renderer.py`).

## Step 3: SQLite Schema, Migration `m0001`, `AppSettings` & `apply_settings()`
- [x] Update `backend/app/db/schema.sql` to add `system_prompt_overrides (prompt_key TEXT PRIMARY KEY, template TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT NULL REFERENCES users(id) ON DELETE SET NULL)`.
- [x] Create `backend/app/db/migrations/versions/m0001_prompt_governance_and_system_prompts.py` (`MigrationSpec`, `transactional=True`, using `ctx.conn.execute(...)` only — never `executescript()`):
  - Create `system_prompt_overrides` table if missing.
  - Compact all existing `prompt_presets WHERE is_builtin = 0` rows into sparse JSON containing only keys in `PRESET_PROMPT_KEYS` whose values differ from `FACTORY_DEFAULT_PROMPTS[key]`.
- [x] Update `sync_builtin_prompt_presets` in `backend/app/db/migrations/legacy_backfills.py` so built-in presets store `PRESET_PROMPT_KEYS` only.
- [x] Add `allow_user_prompt_storytelling: bool = True`, `allow_user_prompt_cognition: bool = False`, and `allow_user_prompt_wizards: bool = False` to `AppSettings` (`backend/app/config.py`) AND explicitly copy all 3 fields inside `apply_settings()` (`backend/app/providers/settings_service.py`) so `PUT /api/settings` persists them atomically.

## Step 4: Repository Sparse Presets, System Prompt CRUD & Policy-Aware Resolution
- [x] Create `backend/app/db/repos/system_prompts.py` (`SystemPromptsMixin`), export it in `backend/app/db/repos/__init__.py`, and compose it into `CantinaRepository` (`backend/app/db/repository.py`):
  - `list_system_prompt_overrides() -> dict[str, SystemPromptOverrideRecord]`
  - `get_system_prompt_override(prompt_key: str) -> SystemPromptOverrideRecord | None`
  - `has_system_prompt_override(prompt_key: str) -> bool`
  - `upsert_system_prompt_override(prompt_key: str, template: str, updated_by: str | None) -> SystemPromptOverrideRecord | None` (deletes row if `template == FACTORY_DEFAULT_PROMPTS[prompt_key]`)
  - `delete_system_prompt_override(prompt_key: str) -> bool`
  - `reset_all_system_prompt_overrides() -> int`
- [x] Update `backend/app/db/repos/prompt_presets.py`:
  - Compact preset dicts to sparse overrides (`PRESET_PROMPT_KEYS` only, pruning values equal to `FACTORY_DEFAULT_PROMPTS[key]`).
  - `list_prompt_presets` & `get_prompt_preset` merge `{**PRESET_FACTORY_DEFAULT_PROMPTS, **sparse_overrides}` into `prompts` and populate `overridden_keys` (and `inactive_keys` when caller-disallowed categories are supplied).
  - `create_prompt_preset` & `update_prompt_preset` store sparse `prompts_json` only and reject `SYSTEM_PROMPT_KEYS` / unknown keys.
  - `reset_prompt_preset`: add missing `if existing.is_builtin: raise ValueError("Built-in presets cannot be reset.")` guard, and reset custom preset `prompts_json` to `"{}"` (all preset factory defaults).
  - Update `resolve_effective_prompts(user_id=None, campaign_id=None, *, is_admin: bool | None = None)`:
    - Apply active preset overrides for `PRESET_PROMPT_KEYS`, filtering custom (`is_builtin == False`) overrides by allowed categories for non-admins (`role == "user"`). Built-in presets always apply all preset keys.
    - Overlay `system_prompt_overrides` onto `SYSTEM_PROMPT_KEYS` for all users.

## Step 5: Wire Newly Surfaced Engine Prompts, `tach.toml` & 3-Pass Character Wizard
- [x] Update `backend/tach.toml` to add `"app.prompts"` under `app.engine.prop_spawn` `depends_on`.
- [x] `backend/app/engine/clerk/memories.py` (`compact_character_memories`) + `backend/app/engine/clerk/stage5_memories_events_indexing.py` + `backend/app/engine/clerk/context.py` + `backend/app/engine/clerk/pipeline.py` + `backend/app/engine/clerk/stage0_dispatch.py`:
  - Add optional `memory_compaction_prompt_template: str | None = None` and `routine_extractor_prompt_template: str | None = None` on `ClerkTurnContext` and `run_phase5_post_turn_clerk` (with `prepare_clerk_context` resolving from `ctx.repo.get_system_prompt_override(...)` if `None`).
  - Wire `memory_compaction_prompt_template` into `compact_character_memories`.
- [x] `backend/app/engine/prop_spawn.py` (`generate_crit_auto_spawn_prop`) + `backend/app/routers/campaign_routes/turn_exec/phase1_to_3.py`: accept and pass `prompt_template=ctx.effective_prompts.get("prop_spawn_system")`.
- [x] `backend/app/engine/routine_extractor.py`:
  - `suggest_unit_movement_plan`: accept `prompt_template: str | None = None` and render `{mode_instruction}`. Wire from `backend/app/routers/worlds.py` (`suggest_world_movement_plan`) and `backend/app/routers/campaign_routes/crud_and_state.py` (`suggest_campaign_movement_plan`) via `resolve_effective_prompts`.
  - `extract_party_routine_from_turn`: accept `prompt_template: str | None = None` and render `{mode_instruction}`. Wire from `backend/app/engine/clerk/stage4_movement_gossip.py` using an `inspect.signature` guard before passing `prompt_template` to `extract_fn(...)` so narrow monkeypatched test doubles never break.
- [x] `backend/app/routers/campaign_routes/turn_exec/phase5_dispatch.py`:
  - Keep `_attach_improvise_prompt_kwarg` intact and add/use `_attach_optional_prompt_kwargs` (`inspect.signature` guard) for `improvise_location_prompt_template`, `memory_compaction_prompt_template`, and `routine_extractor_prompt_template` on both `run_phase5_and_shield_worker` and `retry_turn_phase5`.
- [x] `backend/app/wizards/char_gen/draft_pipeline.py` & `backend/app/routers/characters.py`:
  - Add `pass1_prompt_template`, `pass2_prompt_template`, `pass3_prompt_template` kwargs to `generate_character_draft()`.
  - In `wizard_draft_character`, resolve `effective_prompts = repo.resolve_effective_prompts(user_id=current_user.id)`, pass `pass1/2/3` templates, and pass legacy monolithic `prompt_template=effective_prompts["wizard_character_system"]` **only** when `repo.has_system_prompt_override("wizard_character_system")` is `True`.

## Step 6: Backend API Routers & Write-Time Governance (`backend/app/routers/prompts.py`)
- [x] Update preset routes in `backend/app/routers/prompts.py`:
  - `GET /api/prompts/defaults`, `GET /api/prompts/presets`, `GET /api/prompts/presets/{preset_id}`: return preset-only `defaults`/`metadata`, `edit_permissions`, and populate `overridden_keys` + caller `inactive_keys`.
  - `POST /api/prompts/presets`: reject unknown or `SYSTEM_PROMPT_KEYS` with HTTP `400`; for non-admins, reject if `not can_manage_custom_presets` or if `payload.prompts` contains disallowed categories (`403`), and drop disallowed inherited keys when cloning a custom preset.
  - `PUT /api/prompts/presets/{preset_id}`: reject unknown/`SYSTEM_PROMPT_KEYS` or built-in preset (`400`); for non-admins, reject edits to disallowed categories (or any `prompts` payload when `can_manage_custom_presets` is `False`) with HTTP `403`.
  - `POST /api/prompts/presets/{preset_id}/reset`: map `ValueError -> HTTP 400` (built-ins protected) while allowing owners to reset custom presets to sparse `{}` (clearing inactive overrides).
- [x] Add admin-only system prompt routes (`Depends(require_admin)`) directly in `backend/app/routers/prompts.py`:
  - `GET /api/admin/system-prompts` -> `SystemPromptsAdminResponse`
  - `PUT /api/admin/system-prompts/{prompt_key}` -> rejects blank `template` (`400`) or unknown key (`404`), upserts/prunes sparse override, returns `SystemPromptsAdminResponse`
  - `DELETE /api/admin/system-prompts/{prompt_key}` -> deletes override (or 404 on unknown key), returns `SystemPromptsAdminResponse`
  - `POST /api/admin/system-prompts/reset-all` -> deletes all overrides, returns `SystemPromptsAdminResponse`

## Step 7: Frontend Types, API Client & Pure Helpers
- [x] Update `frontend/src/types/prompts.ts` (`PromptScope`, `PromptPresetCategory`, `SystemPromptCategory`, `PromptMetadata` scope/category, `PromptPresetRecord` `overridden_keys`/`inactive_keys`, `PromptEditPermissions`, `SystemPromptOverrideRecord`, `SystemPromptsAdminResponse`) and `frontend/src/types/providers.ts` (`AppSettings` `allow_user_prompt_storytelling`, `allow_user_prompt_cognition`, `allow_user_prompt_wizards`).
- [x] Update `frontend/src/api/prompts.ts` with `getAdminSystemPrompts`, `updateAdminSystemPrompt`, `resetAdminSystemPrompt`, `resetAllAdminSystemPrompts`.
- [x] Create `frontend/src/utils/promptGovernance.ts` (Node-testable pure helpers, zero UI/API imports):
  - Category permission checks & inactive-override detection
  - Structural validation checking `required_tags` and **expected placeholders** (only `available_variables` present in `defaults[key]` via `{var}` / `{{ var }}`, preventing false positives on optional unused variables)
  - Modified-state / diff detection (`isPromptModified`)

## Step 8: Frontend UI Components & Styles
- [x] Update `frontend/src/components/prompts/promptRoleDefinitions.ts` to define the 3 preset roles (`storytelling`, `cognition`, `wizard`) and derive prompts dynamically from backend `PromptMetadata[]` (`meta.category === role.id`).
- [x] Create `frontend/src/components/prompts/PromptTemplateCard.tsx` (shared card supporting read-only locks, `Inactive by server policy (using Default at runtime)` badge + Active-Default vs. Stored-Inactive toggle, `Modified` badge, `View Default` toggle, structural warnings, Save/Discard/Reset actions).
- [x] Update `frontend/src/components/prompts/PromptRoleDeck.tsx` and `frontend/src/components/PromptPresetsManager.tsx`:
  - Render the 3-card deck (`Storytelling`, `Cognition`, `Wizards`), surface policy lock states, handle `can_manage_custom_presets === false` cleanly (allow built-in preset activation, disable custom Create/Clone/Save), preserve `"Built-in presets are read-only templates."` InfoTooltip text, and stay well under `800 LOC`.
- [x] Create `frontend/src/components/prompts/AdminPromptPolicyBar.tsx`, `frontend/src/components/prompts/AdminSystemPromptsPanel.tsx`, and `frontend/src/components/prompts/AdminPromptsTab.tsx`:
  - `Presets & Permissions` sub-tab (3-toggle policy bar hidden when `singleUserMode === true` + `<PromptPresetsManager />`).
  - `System Prompts (Advanced)` sub-tab (read-only by default; ephemeral **Unlock Editing** modal that re-locks on sub-tab switch or modal close; `Modified` count + per-card badge; **View Default**; per-prompt **Reset to Default**; top-level **Reset All to Defaults**; **Save With Structural Warnings?** confirmation modal — all confirmation modals registered with `useOverlayBackHandler` at priority 15).
- [x] Wire `<AdminPromptsTab />` into `frontend/src/components/auth/AdminModal.tsx` and include `"prompts"` in `loadSettings()` `useEffect`.
- [x] Add modular styles in `frontend/src/styles/11a-prompt-presets.css` (and responsive adjustments in `15-responsive.css` as needed — no `15-responsive.css` changes needed since 3-col -> 2-col -> 1-col already uses `820px`/`620px`).

## Step 9: Tests (`pytest` & `vitest`) & Coupled Existing Test Updates
- [x] Update coupled existing tests:
  - `backend/tests/test_prompts_and_presets.py` (adapt preset assertions for 15 preset + 13 system split, sparse defaults, and built-in reset `400` protection)
  - `backend/tests/test_two_step_clerk_improvisation.py` (test `clerk_improvise_location_system` under `SYSTEM_PROMPT_KEYS` / `system_prompt_overrides` and use a preset key for custom preset fallback test)
  - `backend/tests/test_sqlite_migrations.py` (make baseline/count checks dynamic against `discover_migrations()` now that `m0001` exists)
  - `frontend/src/components/__tests__/serverConfigAndAuth.test.tsx` (populate new `PromptDefaultsResponse` fields on the mock payload)
  - `frontend/src/components/prompts/__tests__/promptRoleDefinitions.test.ts` (assert 3 preset roles and dynamic metadata grouping)
- [x] Add new backend & frontend tests covering:
  - Backend metadata partition (`15` preset + `13` system = `28`, zero missing keys, unique keys, zero false-positive structural warnings on factory defaults)
  - Migration `m0001` compaction (drops all 13 system keys and identical defaults; preserves custom preset overrides; idempotent)
  - `PUT /api/settings` round-trip persistence for all 3 `allow_user_prompt_*` toggles (`apply_settings`)
  - Sparse preset create/update/reset, built-in reset rejection (`400`), cloning `builtin-novelistic`, cloning custom preset with disabled categories
  - Non-admin write-time `403` and runtime filtering in `resolve_effective_prompts` across all 3 toggles, built-in preset immunity, and `inactive_keys` reporting
  - Admin System Prompts CRUD (`GET`, `PUT` sparse upsert/prune + blank `400`, `DELETE`, `reset-all`, non-admin `403`)
  - Engine wiring for `clerk_memory_compaction_system`, `prop_spawn_system`, `movement_plan_suggest_system`, `routine_extractor_system` (including narrow monkeypatched `extract_fn` / `phase5_runner`), and 3-pass vs legacy `wizard_character_system` override gating
  - Frontend `promptGovernance.test.ts` and SSR render checks for `AdminSystemPromptsPanel` / `AdminPromptPolicyBar` / inactive-policy `PromptPresetsManager`

## Step 10: Verification Suite & Architecture Docs
- [x] Backend: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `backend/.venv/bin/pytest backend/tests`
- [x] Frontend: `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] Budgets & Docs: `backend/.venv/bin/python scripts/check_code_budgets.py --check` and `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Step 11: Planned Wiki Updates (Deferred Until Merge Time)
- [x] Update `../cybercantina-wiki/Prompt-Customization-and-Presets.md`:
  - Document the 3 Prompt & Preset categories (`Storytelling`, `Cognition`, `Wizards`), newly surfaced `chapter_novelizer_system` and 3-pass character wizard prompts, server policy lock/inactive badges, and the new Admin → Prompts → **System Prompts (Advanced)** section (read-only lock, ephemeral Unlock warning, `Modified` badges, View Default, Reset to Default / Reset All).
- [x] Update `../cybercantina-wiki/Authentication-Multi-User-and-Security.md`:
  - Document the 3 Admin Prompt Editing Policy toggles (`allow_user_prompt_storytelling`, `allow_user_prompt_cognition`, `allow_user_prompt_wizards`) in the multi-user governance section.
