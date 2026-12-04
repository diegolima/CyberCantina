---
feature: prompt-governance-and-system-prompts
target_version: 0.85.0
document_type: review
status: completed
last_updated: 2026-12-04
---

# Pre-Implementation Architectural Review — Prompt Governance & Admin Advanced System Prompts

## Architectural Traps & Mitigations

### 1. Code-Size Budgets (`<= 800 LOC`) & Avoiding Facade Bloat
- **Trap:** `backend/app/prompts/defaults.py` is already **1,242 LOC** (exempt in `scripts/check_code_budgets.py` via `DEFAULT_EXEMPT_FILES`), `frontend/src/components/PromptPresetsManager.tsx` is **735 LOC**, and `frontend/src/components/auth/AdminModal.tsx` is **572 LOC**. Adding 4 new system prompt defaults, metadata fields, the policy toggle bar, and the System Prompts panel directly to non-exempt files would breach CI `<= 800 LOC` limits (`scripts/check_code_budgets.py`), while new modules (`system_defaults.py`, `metadata.py`) are **not** exempt and must stay `<= 800 LOC` file / `<= 150 LOC` function. Also, `backend/app/prompts/renderer.py` imports `FACTORY_DEFAULT_PROMPTS, PROMPTS_METADATA` directly from `app.prompts.defaults`, so removing those exports from `defaults.py` would break rendering.
- **Mitigation:**
  - Create modular backend prompt files under `backend/app/prompts/` (each well under 800 LOC / 150 LOC per function):
    - `system_defaults.py` for newly surfaced system prompt defaults (`DEFAULT_PROP_SPAWN_SYSTEM`, `DEFAULT_MOVEMENT_PLAN_SUGGEST_SYSTEM`, `DEFAULT_ROUTINE_EXTRACTOR_SYSTEM`).
    - `metadata.py` for `PRESET_PROMPTS_METADATA`, `SYSTEM_PROMPTS_METADATA`, `PROMPTS_METADATA`, `PRESET_PROMPT_KEYS`, `SYSTEM_PROMPT_KEYS`, and category lookup helpers (`get_prompt_scope`, `get_prompt_category`).
    - Keep `backend/app/prompts/defaults.py` (and `backend/app/prompts/__init__.py`) exporting the combined 28-key `FACTORY_DEFAULT_PROMPTS`, `ALL_PROMPT_KEYS`, `PROMPTS_METADATA`, and all existing constants so `renderer.py` and existing imports continue working seamlessly.
  - Extract frontend components under `frontend/src/components/prompts/`:
    - `PromptTemplateCard.tsx` (shared template editor/viewer card used by both `PromptPresetsManager` and `AdminSystemPromptsPanel`)
    - `AdminPromptsTab.tsx` (sub-tab switcher inside `AdminModal.tsx`)
    - `AdminPromptPolicyBar.tsx` (3-toggle non-admin policy bar, hidden in `singleUserMode`)
    - `AdminSystemPromptsPanel.tsx` (Admin System Prompts viewer, ephemeral unlock modal, diff/default view, structural warning save modal, reset all)
  - Extract pure policy/diff/structural-validation logic into `frontend/src/utils/promptGovernance.ts` so `PromptPresetsManager.tsx` stays well under 800 LOC and `AdminModal.tsx` takes only a minimal swap from `<PromptPresetsManager />` to `<AdminPromptsTab />` plus extending its settings load trigger.

### 2. Silent Data Loss in `apply_settings()` (`settings_service.py`)
- **Trap:** `backend/app/providers/settings_service.py` (lines 97–118) copies `AppSettings` fields manually one by one instead of iterating over `model_fields`. Adding `allow_user_prompt_storytelling`, `allow_user_prompt_cognition`, and `allow_user_prompt_wizards` only to `AppSettings` (`backend/app/config.py`) would cause `PUT /api/settings` to return `200 OK` while silently discarding all 3 toggles!
- **Mitigation:**
  - Explicitly copy `allow_user_prompt_storytelling`, `allow_user_prompt_cognition`, and `allow_user_prompt_wizards` inside `apply_settings()` (`backend/app/providers/settings_service.py`), and add a dedicated `pytest` round-trip test calling `PUT /api/settings` and verifying persistence on `settings` and `GET /api/settings`.

### 3. `backend/tach.toml` Dependency Rule for `app.engine.prop_spawn`
- **Trap:** `backend/tach.toml` lines 359–365 restrict `app.engine.prop_spawn` to `["app.config", "app.engine.llm_client", "app.engine.telemetry", "app.schemas"]` — omitting `"app.prompts"`. Importing `DEFAULT_PROP_SPAWN_SYSTEM` or `render_template` inside `prop_spawn.py` will fail `.venv/bin/tach check`.
- **Mitigation:**
  - Add `"app.prompts"` to `[[modules]] path = "app.engine.prop_spawn"` in `backend/tach.toml` alongside wiring `prop_spawn.py`, and keep `backend/app/schemas/prompt.py` free of upward imports (`app.schemas` depends only on `app.config`).

### 4. Phase 5 Monkeypatch Signature Guards (`phase5_dispatch.py`, `stage4_movement_gossip.py`)
- **Trap:** Existing tests (`backend/tests/test_two_step_clerk_improvisation.py:962-978`) monkeypatch `run_phase5_post_turn_clerk` with narrow kwargs and test `_attach_improvise_prompt_kwarg` explicitly; similarly, tests may monkeypatch `extract_party_routine_from_turn` via `resolve_routine_extractor_fn()` without a `prompt_template` parameter. Passing `memory_compaction_prompt_template` or `routine_extractor_prompt_template` unconditionally into `phase5_runner(**p5_kwargs)` or `extract_fn(...)` will raise `TypeError` in monkeypatched tests.
- **Mitigation:**
  - In `backend/app/routers/campaign_routes/turn_exec/phase5_dispatch.py`, keep `_attach_improvise_prompt_kwarg` intact and generalize `_attach_optional_prompt_kwargs(phase5_runner, kwargs, effective_prompts)` using `inspect.signature` for `improvise_location_prompt_template`, `memory_compaction_prompt_template`, and `routine_extractor_prompt_template` on **both** `run_phase5_and_shield_worker` and `retry_turn_phase5`.
  - In `ClerkTurnContext` (`backend/app/engine/clerk/context.py`) and `run_phase5_post_turn_clerk` (`backend/app/engine/clerk/pipeline.py`), add optional `memory_compaction_prompt_template: str | None = None` and `routine_extractor_prompt_template: str | None = None`. If omitted (direct engine calls without router kwargs), `prepare_clerk_context` can resolve from `ctx.repo.get_system_prompt_override(...)` safely.
  - In `backend/app/engine/clerk/stage4_movement_gossip.py`, inspect `extract_fn` via `inspect.signature` (matching `_attach_improvise_prompt_kwarg`) before passing `prompt_template=ctx.routine_extractor_prompt_template`.

### 5. Never Shadow the 3-Pass Character Wizard Pipeline
- **Trap:** In `backend/app/wizards/char_gen/draft_pipeline.py` (`generate_character_draft`, line 87), `if prompt_template:` routes immediately into the legacy single-pass monolithic fallback (`CharacterWizardLLMOutput`), bypassing the 3-pass pipeline (`Pass 1 -> Pass 2 -> Pass 3`)! Passing `effective_prompts.get("wizard_character_system")` unconditionally from `wizard_draft_character` would silently downgrade every character creation to the legacy single-pass fallback (`AGENTS.md` *"Never Shadow Multi-Pass Pipelines"*).
- **Mitigation:**
  - Wire `pass1_prompt_template`, `pass2_prompt_template`, and `pass3_prompt_template` parameters into `generate_character_draft()` (`draft_pipeline.py`) and pass them from `effective_prompts` in `backend/app/routers/characters.py` (`wizard_draft_character`).
  - Pass `prompt_template=effective_prompts["wizard_character_system"]` **only** when `repo.has_system_prompt_override("wizard_character_system")` is `True`. Under default configuration (no admin override for `wizard_character_system`), `prompt_template` remains `None` and the 3-pass pipeline executes normally using any active `wizard` preset overrides for passes 1–3.

### 6. First Append-Only Numbered SQLite Migration (`m0001`) & Built-In Reset Guard
- **Trap:**
  - `backend/app/db/migrations/versions/` currently contains only `__init__.py`; this feature introduces the very first `m0001_prompt_governance_and_system_prompts.py` migration. Using `conn.executescript()` inside a `transactional=True` `MigrationSpec` auto-commits and breaks transaction tracking, and failing to update `backend/app/db/schema.sql` in sync leaves fresh DBs without `system_prompt_overrides` before `apply_pending_migrations` runs.
  - `reset_prompt_preset()` (`backend/app/db/repos/prompt_presets.py:217-249`) currently lacks `if existing.is_builtin: raise ValueError(...)`, allowing any user to reset a built-in preset row in SQLite because `owner_id` is `NULL`.
- **Mitigation:**
  - Add `CREATE TABLE IF NOT EXISTS system_prompt_overrides (...)` to `backend/app/db/schema.sql`.
  - Implement `m0001_prompt_governance_and_system_prompts.py` with `transactional=True`, using only `ctx.conn.execute(...)` statements (never `executescript()`): create `system_prompt_overrides` if not exists, iterate over `prompt_presets WHERE is_builtin = 0`, parse `prompts_json` safely, strip any keys not in `PRESET_PROMPT_KEYS` (all 13 system keys) and any key whose value equals `FACTORY_DEFAULT_PROMPTS[key]`, and update the row only if changed.
  - Ensure `sync_builtin_prompt_presets` (`backend/app/db/migrations/legacy_backfills.py`) uses `PRESET_PROMPT_KEYS` only for `BUILTIN_PRESETS`.
  - Add `if existing.is_builtin: raise ValueError("Built-in presets cannot be reset.")` in `reset_prompt_preset` and map `ValueError -> HTTP 400` in `routers/prompts.py`.

### 7. Dynamic `{mode_instruction}` Template Variable in `routine_extractor.py`
- **Trap:** Both `suggest_unit_movement_plan` and `extract_party_routine_from_turn` in `backend/app/engine/routine_extractor.py` dynamically compute `mode_instruction` based on whether the world clock is parseable (`routine` HH:MM schedule vs. `manual` waypoint loop). Hardcoding either branch into a static default string would break custom-calendar worlds or Mode 2 routines when an admin views or edits the prompt.
- **Mitigation:**
  - Define `DEFAULT_MOVEMENT_PLAN_SUGGEST_SYSTEM` and `DEFAULT_ROUTINE_EXTRACTOR_SYSTEM` with `{mode_instruction}` placeholder and document `mode_instruction` in `SYSTEM_PROMPTS_METADATA` (`available_variables`), rendering via `render_template(prompt_template or default, mode_instruction=mode_instruction)`.

### 8. False-Positive Structural Variable Warnings on Factory Defaults
- **Trap:** Two existing factory defaults list an optional variable in `available_variables` that does not appear in the default template text (`actor_zone1_system` lists `physical_appearance` while using `{appearance_section}`; `clerk_post_turn_system` lists `character_name` without referencing it in the default). Blindly warning on every `available_variables` entry missing from the textarea would fire false-positive warnings on untouched factory defaults!
- **Mitigation:**
  - In `frontend/src/utils/promptGovernance.ts`, validate **expected variables** = `meta.available_variables.filter(v => templateHasVariable(defaultTemplate, v.name))` using `{var}` / `{{ var }}` syntax matching `renderer.py`'s `_PLACEHOLDER_RE`. Factory defaults will always have zero structural warnings, while accidental removal of actually used placeholders (such as `{mode_instruction}` or `{character_name}` in `clerk_memory_compaction_system`) triggers loud warnings and the save confirmation modal.

### 9. Existing Test Suite Couplings & Frontend Type Locations
- **Trap:**
  - `AppSettings` is defined in `frontend/src/types/providers.ts` (not `auth.ts`), and repository mixins must be exported from `backend/app/db/repos/__init__.py` as well as composed into `CantinaRepository` (`backend/app/db/repository.py`).
  - Existing tests contain hardcoded assumptions about the old 18/24 flat preset pool:
    1. `backend/tests/test_two_step_clerk_improvisation.py:937-955` asserts `PROMPT_KEY_CLERK_IMPROVISE_LOCATION in preset["prompts"]` for `BUILTIN_PRESETS` and creates a custom preset with `PROMPT_KEY_CLERK_POST_TURN`.
    2. `backend/tests/test_prompts_and_presets.py:58-63, 107` validates every `PROMPTS_METADATA` entry against `BUILTIN_PRESETS` and asserts `created.prompts[PROMPT_KEY_CLERK_POST_TURN]`.
    3. `frontend/src/components/__tests__/serverConfigAndAuth.test.tsx:266-309` passes a mock `PromptDefaultsResponse` without new required fields (`scope`, `category`, `edit_permissions`, `overridden_keys`, `inactive_keys`) and asserts `"Built-in presets are read-only templates."` in the InfoTooltip.
- **Mitigation:**
  - Update the 3 coupled test files cleanly in Step 9 (preserving the exact InfoTooltip wording in `PromptPresetsManager.tsx` and migrating `test_two_step_clerk_improvisation.py` / `test_prompts_and_presets.py` to test `clerk_improvise_location_system` via `SYSTEM_PROMPT_KEYS` / `system_prompt_overrides` and preset tests via preset-scoped keys like `PROMPT_KEY_CLERK_SUMMARY`).

### 10. Sparse Storage, Cloning, `AdminModal` Loading & Overlay Back-Stack
- **Trap:**
  - Cloning `builtin-novelistic` (`storytelling`-only overrides) or cloning a custom preset with inactive overrides in disabled categories must not fail with 403 or copy dormant disallowed overrides.
  - `AdminModal.tsx` (line 112) only calls `loadSettings()` for `"models" | "providers" | "server"`; opening directly on `initialTab="prompts"` would leave `appSettingsForm === null`.
  - Unregistered confirmation modals inside `AdminSystemPromptsPanel` would bypass Android/browser Back-button overlay handling (`useOverlayBackHandler`).
- **Mitigation:**
  - Compact incoming/cloned dicts to non-default `PRESET_PROMPT_KEYS` first, and strip disabled-category keys when a non-admin clones a custom preset.
  - Extend `AdminModal.tsx` `loadSettings()` `useEffect` to include `activeTab === "prompts"`.
  - Register Unlock Editing, Reset All, and Save With Structural Warnings modals in `AdminSystemPromptsPanel` with `useOverlayBackHandler` (priority 15).
  - Keep `frontend/src/utils/promptGovernance.ts` Node-testable (`arch:check` + clean-room `tsc --typeRoots ./node_modules/@types --noEmit`) and place all new CSS in `frontend/src/styles/11a-prompt-presets.css` / `15-responsive.css`.
  - Defer all `../cybercantina-wiki` edits until merge time, recording planned updates in `PLAN.md`.
