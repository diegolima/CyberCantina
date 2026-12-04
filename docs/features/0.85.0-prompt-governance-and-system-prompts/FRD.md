---
feature: prompt-governance-and-system-prompts
target_version: 0.85.0
document_type: frd
status: completed
last_updated: 2026-12-04
---

# Feature Requirements Document — Prompt Governance & Admin Advanced System Prompts

## 1. Overview & Motivation

CyberCantina currently stores all 24 registered prompt templates in a single flat `PROMPTS_METADATA` / `FACTORY_DEFAULT_PROMPTS` pool exposed through `prompt_presets`:

1. **Silent UI Drift & Missing Prompts:** Prompt role categories (`storytelling`, `cognition`, `auxiliary`, `wizard`) live exclusively in frontend `promptRoleDefinitions.ts`, not in backend `PROMPTS_METADATA`. Six registered prompts (`chapter_novelizer_system`, `chapter_metadata_system`, `routing_classifier_system`, `wizard_character_pass1_system`, `wizard_character_pass2_system`, `wizard_character_pass3_system`) are absent from `promptRoleDefinitions.ts` and silently invisible in the UI. Meanwhile, four coherent engine prompts (`clerk_memory_compaction_system`, `prop_spawn_system`, `movement_plan_suggest_system`, `routine_extractor_system`) remain hardcoded in Python.
2. **Unprotected Simulation Contracts:** In multi-user deployments, regular users can freely edit state-mutating Clerk/arbitration/routing prompts (`clerk_pre_turn_system`, `clerk_post_turn_system`, `clerk_improvise_location_system`, `character_post_turn_system`, `clerk_arbitration_system`, `routing_classifier_system`, `gm_codex_draft`, `chapter_metadata_system`) inside their personal presets—easily corrupting JSON contracts, CARE affect transitions, inventory ownership, improvised location schemas, or model routing. Even in single-user self-hosted installs, exposing schema-coupled system prompts right next to prose prompts invites accidental edits.
3. **Full-Snapshot Preset Drift:** `prompt_presets.prompts_json` currently writes `{**FACTORY_DEFAULT_PROMPTS, **(prompts or {})}` on creation, freezing every untouched prompt at the CyberCantina version when the preset was created. Additionally, `reset_prompt_preset()` currently lacks a built-in protection guard (`is_builtin`).
4. **3-Pass Character Wizard Wiring Gap:** `wizard_draft_character` (`backend/app/routers/characters.py`) does not pass `wizard_character_pass1_system` / `pass2` / `pass3` overrides into `generate_character_draft()`, while passing monolithic `wizard_character_system` unconditionally would shadow the 3-pass pipeline into legacy single-pass fallback.

This feature establishes a clean two-tier governance model:
- **Tier 1 — Prompts & Presets (User/Campaign-Scoped):** Creative, storytelling, cognition, and wizard templates stored as sparse overrides in `prompt_presets`, governed by 3 per-category non-admin edit policy toggles in `AppSettings`.
- **Tier 2 — Admin Advanced System Prompts (Server-Global, Admin-Only):** Schema-coupled simulation, routing, compaction, spatial-routine, and legacy-fallback prompts stored as sparse server-global overrides in `system_prompt_overrides`, read-only by default behind an ephemeral **Unlock Editing** confirmation gate.

### Hard Scope & Explicit Non-Goals
- **Out of scope (deferred to a future feature):** `.zcc` export/import of `prompt_presets`; admin-shared server presets (`scope="server"`); read-only System Prompt visibility for non-admin users.
- **Kept in code (not UI-editable):**
  - 6-pass micro-extractors in `backend/app/wizards/character_extractor.py`
  - Dynamic multi-branch Magic Wand enrichment prompts in `backend/app/routers/enrich.py`
  - JSON-repair / tool-synthesis protocol shims (`backend/app/engine/llm/errors_and_tools.py`, `backend/app/engine/gm_tools/loop.py`)
  - Zone 1 solo-mode addendum and Zone 4 dynamic runtime director blocks (`backend/app/engine/context/`)

---

## 2. Prompt Placement Rubric (Governance Parameters)

Every current and future LLM system prompt in CyberCantina is classified using four repeatable parameters:

| Parameter | Tier 1: Prompts & Presets | Tier 2: Admin Advanced System Prompts | Tier 3: Keep in Code |
| :--- | :--- | :--- | :--- |
| **1. Campaign / Style Variability** | Plausibly varies by campaign, genre, tone, or player preference | Universal engine behavior; should remain consistent across campaigns | Internal transport or repair flow |
| **2. Contract Coupling** | Primarily voice, prose style, pacing, or creative framing | Tightly coupled to Pydantic JSON schemas or DB state mutations | Coupled to branching Python control flow |
| **3. Failure Blast Radius** | Bad edit degrades prose quality or a single offline wizard draft | Bad edit corrupts campaign state (CARE, inventory, routing, memory, map) | Breaks wire protocol or schema recovery |
| **4. Template Shape** | Self-contained prompt with documented `{variables}` | Self-contained prompt with documented `{variables}` | Dynamically concatenated or heavily branched in Python |

---

## 3. Authoritative Backend Prompt Taxonomy

`PromptMetadata` (`backend/app/schemas/prompt.py`) becomes the single source of truth for prompt scope, category, and documentation, adding:
- `scope: Literal["preset", "system"]`
- `category: str`:
  - For `scope == "preset"`: `"storytelling" | "cognition" | "wizard"`
  - For `scope == "system"`: `"simulation" | "spatial_and_memory" | "fallback"` (for clean grouping inside Admin → System Prompts)

### Tier 1 — Prompts & Presets (`scope = "preset"`, 15 prompts)

| Category | Prompt Key | Status | Notes |
| :--- | :--- | :--- | :--- |
| `storytelling` (8) | `actor_zone1_system` | Existing | 1st/3rd-person single-character Actor Zone 1 prefix (`<cognition>` required tag) |
| `storytelling` | `actor_zone1_storyteller_system` | Existing | 3rd-person ensemble Storyteller Zone 1 prefix |
| `storytelling` | `narrator_zone1_system` | Existing | Neutral Narrator Meta-Actor Zone 1 prefix |
| `storytelling` | `gm_talk_system` | Existing | Neuromancer OOC GM Talk assistant |
| `storytelling` | `chapter_novelizer_system` | **Newly surfaced in UI** | Already in `PROMPTS_METADATA`; missing from frontend deck |
| `storytelling` | `clerk_episodic_summary_system` | Existing | Pure prose Zone 2 summarizer (customized by `builtin-novelistic`) |
| `storytelling` | `clerk_turn_bookmark_summary_system` | Existing | Pure prose 1-sentence turn bookmark summarizer |
| `storytelling` | `clerk_world_start_placement_system` | Existing | Pure prose campaign opening character staging |
| `cognition` (1) | `character_cognition_system` | Existing | Phase 3 private 4-step NPC interiority (`recall`, `feeling`, `want`, `plan`) |
| `wizard` (6) | `wizard_world_system` | Existing | World creation wizard (`{location_count}`) |
| `wizard` | `wizard_character_pass1_system` | **Newly surfaced in UI + wired** | 3-pass character wizard Pass 1 (Identity & Anatomy) |
| `wizard` | `wizard_character_pass2_system` | **Newly surfaced in UI + wired** | 3-pass character wizard Pass 2 (Psychology & Voice) |
| `wizard` | `wizard_character_pass3_system` | **Newly surfaced in UI + wired** | 3-pass character wizard Pass 3 (Turn 0 Scene & Greeting) |
| `wizard` | `wizard_map_reimagine_system` | Existing | Spatial topology re-imagining wizard |
| `wizard` | `wizard_character_sillytavern_system` | Existing | SillyTavern card ingestion distiller |

### Tier 2 — Admin Advanced System Prompts (`scope = "system"`, 13 prompts)

| Category | Prompt Key | Status | Source / Caller |
| :--- | :--- | :--- | :--- |
| `simulation` (6) | `clerk_pre_turn_system` | Moved from Presets | Phase 1 Pre-Turn Clerk (`PreTurnAnalysis`) |
| `simulation` | `clerk_post_turn_system` | Moved from Presets | Phase 5 Global World Clerk (`WorldPostTurnDelta`) |
| `simulation` | `character_post_turn_system` | Moved from Presets | Phase 5 Character State Agent (`CharacterAgentDelta`) |
| `simulation` | `clerk_arbitration_system` | Moved from Presets | Phase 5 Inventory Dispute Arbitrator (`InventoryArbitrationResult`) |
| `simulation` | `routing_classifier_system` | Moved + **Newly surfaced in UI** | Situational Model Routing standalone classifier |
| `simulation` | `gm_codex_draft` | Moved from Presets | GM Talk World Codex entry extraction (`GmWorldLoreDraftLLMOutput`) |
| `spatial_and_memory` (5) | `clerk_improvise_location_system` | Moved from Presets | Phase 5 two-step location improviser & disambiguator (`ImprovisedLocationSpec`) |
| `spatial_and_memory` | `clerk_memory_compaction_system` | **Newly surfaced + wired** | `DEFAULT_CLERK_MEMORY_COMPACTION_SYSTEM` (`app/engine/clerk/memories.py` `compact_character_memories`, called from `stage5_memories_events_indexing.py`; variable `{character_name}`) |
| `spatial_and_memory` | `prop_spawn_system` | **Newly surfaced + wired** | `app/engine/prop_spawn.py` `generate_crit_auto_spawn_prop`, called from `turn_exec/phase1_to_3.py` |
| `spatial_and_memory` | `movement_plan_suggest_system` | **Newly surfaced + wired** | `app/engine/routine_extractor.py` `suggest_unit_movement_plan`, called from `routers/worlds.py` & `routers/campaign_routes/crud_and_state.py` (variable `{mode_instruction}`) |
| `spatial_and_memory` | `routine_extractor_system` | **Newly surfaced + wired** | `app/engine/routine_extractor.py` `extract_party_routine_from_turn`, called from `engine/clerk/stage4_movement_gossip.py` (variable `{mode_instruction}`) |
| `fallback` (2) | `chapter_metadata_system` | Moved + **Newly surfaced in UI** | Chapter title & summary Clerk (`ChapterMetadataLLMOutput`) |
| `fallback` | `wizard_character_system` | Moved from Presets | Legacy monolithic single-pass character wizard fallback — **only triggers legacy single-pass mode in `generate_character_draft()` when explicitly overridden in `system_prompt_overrides`** |

**Total registered prompts:** `15` (`scope="preset"`) + `13` (`scope="system"`) = **`28` prompts**.

---

## 4. Storage, Sparse Overrides & SQLite Migration

### 4.1 `system_prompt_overrides` Table
Add to `backend/app/db/schema.sql` and append-only migration `backend/app/db/migrations/versions/m0001_prompt_governance_and_system_prompts.py`:

```sql
CREATE TABLE IF NOT EXISTS system_prompt_overrides (
    prompt_key TEXT PRIMARY KEY,
    template TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NULL REFERENCES users(id) ON DELETE SET NULL
);
```

- Stored **sparsely**: only explicitly modified system prompts exist as rows.
- Resetting a prompt (or saving text identical to `FACTORY_DEFAULT_PROMPTS[prompt_key]`) **deletes** its row so unmodified prompts automatically receive future CyberCantina defaults.

### 4.2 Sparse `prompt_presets.prompts_json`
- Custom `prompt_presets` store **only preset-scoped keys (`PRESET_PROMPT_KEYS`) whose template differs from `FACTORY_DEFAULT_PROMPTS[key]`**.
- Writing a value identical to `FACTORY_DEFAULT_PROMPTS[key]` prunes that key from `prompts_json`.
- `BUILTIN_PRESETS` (`builtin-default`, `builtin-novelistic`, `builtin-fast-concise`) store only `PRESET_PROMPT_KEYS` via `sync_builtin_prompt_presets` (`legacy_backfills.py`), while `resolve_effective_prompts` and `get_prompt_preset` merge overrides over `PRESET_FACTORY_DEFAULT_PROMPTS`. Note: `builtin-novelistic` customizes `actor_zone1_system`, `actor_zone1_storyteller_system`, and `clerk_episodic_summary_system`, all of which belong to `storytelling`.
- `PromptPresetRecord.prompts` returned by API/repository merges `{**PRESET_FACTORY_DEFAULT_PROMPTS, **sparse_overrides}` so read consumers always see complete preset templates for the 15 preset-scoped keys, while `PromptPresetRecord` also exposes `overridden_keys: list[str]` (sparse keys actually stored in `prompts_json`) and `inactive_keys: list[str]` (stored keys currently blocked by server policy for the requesting user).

### 4.3 Migration `m0001_prompt_governance_and_system_prompts`
1. Create `system_prompt_overrides` table if missing.
2. Compact every existing non-builtin row (`is_builtin = 0`) in `prompt_presets`:
   - Parse `prompts_json`.
   - Drop any key not in `PRESET_PROMPT_KEYS` (removes the 9 moved system-prompt keys).
   - Drop any key whose string value equals `FACTORY_DEFAULT_PROMPTS[key]`.
   - Persist the compacted sparse JSON back to `prompt_presets`.
3. Built-in presets (`is_builtin = 1`) continue to be synchronized on boot by `sync_builtin_prompt_presets` with `PRESET_PROMPT_KEYS` only.

---

## 5. Policy Configuration, Enforcement & Runtime Resolution

### 5.1 `AppSettings` Policy Toggles (`backend/app/config.py` + `settings_service.py`)
Add three global settings fields (persisted in `cantina_settings.json`, copied explicitly inside `apply_settings()` in `backend/app/providers/settings_service.py`, returned by `GET /api/settings`, editable via `PUT /api/settings` by admins):
- `allow_user_prompt_storytelling: bool = True`
- `allow_user_prompt_cognition: bool = False`
- `allow_user_prompt_wizards: bool = False`

### 5.2 Runtime Resolution (`CantinaRepository.resolve_effective_prompts`)
Signature remains backward-compatible (`user_id: str | None = None`, `campaign_id: str | None = None`, plus optional `is_admin: bool | None = None`):
1. **Preset Keys (`PRESET_PROMPT_KEYS`):**
   - Start from `{k: FACTORY_DEFAULT_PROMPTS[k] for k in PRESET_PROMPT_KEYS}`.
   - Resolve active preset (`campaign.prompt_preset_id` → `user_model_settings.active_prompt_preset_id` → `"builtin-default"`).
   - Determine caller privilege: admins (and `user_id is None` internal calls without an explicit user) apply all preset categories; regular users (`role == "user"`) apply overrides from a **custom (`is_builtin == False`)** preset **only** for categories enabled in `settings` (`allow_user_prompt_storytelling`, `allow_user_prompt_cognition`, `allow_user_prompt_wizards`). **Built-in presets (`is_builtin == True`) always apply all of their preset-scoped templates** regardless of user edit toggles.
2. **System Keys (`SYSTEM_PROMPT_KEYS`):**
   - Start from `{k: FACTORY_DEFAULT_PROMPTS[k] for k in SYSTEM_PROMPT_KEYS}`.
   - Overlay rows from `system_prompt_overrides` (applies server-wide for all users; never read from `prompt_presets`).
3. **3-Pass vs. Legacy Character Wizard Gate:**
   - Expose `has_system_prompt_override("wizard_character_system") -> bool` on `CantinaRepository`.
   - `wizard_draft_character` (`routers/characters.py`) passes `pass1_prompt_template`, `pass2_prompt_template`, `pass3_prompt_template` from `effective_prompts`, and passes `prompt_template=effective_prompts["wizard_character_system"]` **only** when `wizard_character_system` is explicitly overridden in `system_prompt_overrides`.

### 5.3 API Endpoints & Write-Time Enforcement

#### Preset Endpoints (`backend/app/routers/prompts.py`)
- `GET /api/prompts/defaults`:
  - `defaults`: `PRESET_PROMPT_KEYS` only.
  - `metadata`: `PRESET_PROMPTS_METADATA` only (`scope == "preset"`).
  - `presets`: user's visible presets; for each custom preset, populates `overridden_keys` and `inactive_keys` (keys in `overridden_keys` whose category is currently disallowed for `current_user`; always `[]` for built-in presets and admins).
  - `edit_permissions`: `{ storytelling: bool, cognition: bool, wizard: bool, can_manage_custom_presets: bool }` (`true` for all fields when `current_user.role == "admin"`, otherwise driven by `AppSettings`; `can_manage_custom_presets = storytelling || cognition || wizard`).
- `GET /api/prompts/presets` and `GET /api/prompts/presets/{preset_id}`:
  - Also populate `overridden_keys` and caller-scoped `inactive_keys`.
- `POST /api/prompts/presets`:
  - Any `prompts` key in `SYSTEM_PROMPT_KEYS` or unknown key → HTTP `400`.
  - If `current_user.role != "admin"`:
    - If `not can_manage_custom_presets` (all 3 toggles `OFF`) → HTTP `403`.
    - If `payload.prompts` contains any key in a disabled category → HTTP `403`.
    - When cloning `base_preset_id` (custom preset), silently drop any inherited override keys belonging to currently disabled categories so cloning remains clean.
  - Persist sparse overrides only (pruning keys equal to `FACTORY_DEFAULT_PROMPTS`).
- `PUT /api/prompts/presets/{preset_id}`:
  - Unknown or `SYSTEM_PROMPT_KEYS` in `payload.prompts` → HTTP `400`.
  - Built-in preset → HTTP `400`.
  - Non-admin attempting to edit any key in a disabled category (or submitting any `payload.prompts` when `can_manage_custom_presets === false`) → HTTP `403`.
  - Setting a key back to `FACTORY_DEFAULT_PROMPTS[key]` prunes it from `prompts_json`.
- `POST /api/prompts/presets/{preset_id}/reset`:
  - Built-in preset → HTTP `400` (`Built-in presets cannot be reset.`).
  - Custom preset → resets `prompts_json` to `{}` (all factory defaults). Allowed for the preset owner even if categories were later restricted, so users can clear inactive overrides back to defaults; `DELETE /api/prompts/presets/{preset_id}` likewise remains permitted for owners.

#### Admin System Prompt Endpoints (`Depends(require_admin)`, in `backend/app/routers/prompts.py`)
- `GET /api/admin/system-prompts` -> `SystemPromptsAdminResponse`:
  - Returns `{ metadata, defaults, overrides, effective }`:
    - `metadata`: `SYSTEM_PROMPTS_METADATA` (`scope == "system"`).
    - `defaults`: `{k: FACTORY_DEFAULT_PROMPTS[k] for k in SYSTEM_PROMPT_KEYS}`.
    - `overrides`: `dict[str, SystemPromptOverrideRecord]` (`prompt_key`, `template`, `updated_at`, `updated_by`).
    - `effective`: merged `{**defaults, **{k: v.template}}`.
- `PUT /api/admin/system-prompts/{prompt_key}` -> `SystemPromptsAdminResponse`:
  - Validates `prompt_key in SYSTEM_PROMPT_KEYS` (HTTP `404` otherwise).
  - Body: `SystemPromptUpdatePayload { template: str }`. Rejects blank template (`not template.strip()`) with HTTP `400`.
  - If `template == FACTORY_DEFAULT_PROMPTS[prompt_key]`, deletes any existing override row; otherwise upserts sparse override with `updated_by = current_admin.id`.
  - Returns updated `SystemPromptsAdminResponse`.
- `DELETE /api/admin/system-prompts/{prompt_key}` -> `SystemPromptsAdminResponse`:
  - Validates `prompt_key in SYSTEM_PROMPT_KEYS` (HTTP `404` otherwise).
  - Deletes override row for `prompt_key` (no-op if not overridden), restoring Factory Default, and returns updated `SystemPromptsAdminResponse`.
- `POST /api/admin/system-prompts/reset-all` -> `SystemPromptsAdminResponse`:
  - Deletes all rows in `system_prompt_overrides` and returns updated `SystemPromptsAdminResponse`.

---

## 6. Frontend UX & Guardrails

### 6.1 `PromptPresetsManager` & `PromptRoleDeck` (Profile & Admin → Prompts → Presets & Permissions)
- **3-Category Role Deck:** `Storytelling`, `Cognition`, `Wizards` — card lists are populated dynamically from backend `data.metadata` filtered by `meta.category` (no hardcoded frontend `promptKeys` arrays).
- **Role-Based Read-Only & Inactive Policy Badges:**
  - Role cards with `edit_permissions[roleId] === false` show a Lock badge (`Locked by admin`).
  - Individual prompt cards inside a locked category are read-only for non-admins (no textarea editing or Save/Discard).
  - If a non-admin views a custom preset that has a stored override in a now-disabled category (`inactive_keys.includes(key)`):
    - Show an explicit amber/muted badge: **"Inactive by server policy (using Default at runtime)"**.
    - Default the read-only viewer to **Effective (Default)** (`data.defaults[key]`) and provide a toggle pill (`Active at runtime (Default)` / `Stored in preset (Inactive)`) so the UI never misleads the user about what runs during gameplay.
  - When `can_manage_custom_presets === false` (all 3 toggles `OFF` for a non-admin):
    - Users can still browse and set built-in presets (`builtin-default`, `builtin-novelistic`, `builtin-fast-concise`) as active (and delete/clear existing custom presets if any).
    - `+ New / Clone Preset` and custom Save actions are disabled with a clear server-policy notice. Keep existing toolbar controls focused (no extra preset-level Reset toolbar button needed; per-prompt editing/Discard and Admin System Prompts Reset cover the UX).

### 6.2 `AdminModal` → `Prompts` Tab (`AdminPromptsTab.tsx`)
Replace the bare `<PromptPresetsManager />` in `AdminModal.tsx` with `AdminPromptsTab` containing two sub-tabs:
1. **Presets & Permissions** *(default)*:
   - `AdminPromptPolicyBar` *(hidden when `singleUserMode === true`)*: compact 3-toggle card for:
     - Storytelling (`allow_user_prompt_storytelling`, default ON)
     - Cognition (`allow_user_prompt_cognition`, default OFF)
     - Wizards (`allow_user_prompt_wizards`, default OFF)
     Persisted via `PUT /api/settings` using `appSettingsForm` / `handleSaveSettings`.
   - `<PromptPresetsManager />` below the policy bar (admins always have full preset editing permissions across all 3 categories).
2. **System Prompts (Advanced)** *(admin-only)*:
   - **Locked Read-Only by Default:** All 13 System Prompt textareas are `readOnly` on entry, grouped cleanly (`Simulation`, `Spatial & Memory`, `Fallbacks`).
   - **Ephemeral Unlock Gate:** Clicking **Unlock Editing** opens a confirmation warning modal (registered with `useOverlayBackHandler` at priority 15) explaining that System Prompts govern JSON schemas, CARE affect, inventory arbitration, routing, memory compaction, and spatial extraction, and that broken edits can break turn execution. Confirming unlocks editing **only for the current session in that sub-tab**—switching sub-tabs or closing `AdminModal` immediately re-locks it and discards unsaved drafts (with a confirm prompt if unsaved edits exist when switching sub-tabs).
   - **Override Visibility & Reset Controls:**
     - Header displays count of modified prompts (`N Modified`) and **Reset All to Defaults** (with confirmation modal using `useOverlayBackHandler` at priority 15).
     - Each prompt card displays a `Modified` badge when overridden (`key in overrides`), a **View Default** toggle comparing against `defaults[key]`, and when unlocked: **Save** / **Discard** / **Reset to Default** actions.
   - **Loud Non-Blocking Structural Warnings:**
     - Structural token validation checks `meta.required_tags` AND **expected placeholders** (only `meta.available_variables` that actually appear in `defaults[key]`, matched via `{var}` / `{{ var }}`—avoiding false positives on unused optional variables like `character_name` in `clerk_post_turn_system` or `physical_appearance` in `actor_zone1_system`).
     - Missing required tags or expected variables render prominently in amber/rose inside the card.
     - Clicking **Save** when any required tag or expected variable is missing opens a **Save With Structural Warnings?** confirmation modal (`useOverlayBackHandler` priority 15) listing the missing tokens—catching accidental deletions while still allowing intentional admin experiments.
