---
feature: workspace-neuromancer-config
target_version: 0.110.0
epic: workspace-neuromancer
github_issue: 25
document_type: frd
status: completed
last_updated: 2026-12-09
---

# Functional Requirements Document (FRD)
## Configuration Change Proposals: User & Admin Settings (Phase 3)

**Epic:** [Global Workspace Neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#25](https://github.com/diegolima/CyberCantina/issues/25)  
**Depends On:** Phase 1 ([#23](https://github.com/diegolima/CyberCantina/issues/23)), Phase 2 ([#24](https://github.com/diegolima/CyberCantina/issues/24))

---

## 1. Purpose & Scope

Enable **Workspace Neuromancer** to propose structured, schema-validated configuration edits for **User Profile / Model Preferences** (`profile_preferences`, `user_model_settings`) and **Admin Global Settings** (`global_models`, `gm_settings`, `memory_config`, `model_routing`, `server_policies`, `chloromancer_settings`) using a single sparse-patch proposal tool (`propose_config_changes`, bringing the total Workspace Neuromancer toolset to **7 tools**—inside the 6–8 compact tool budget).

Proposals reuse the Phase 2 **Batched Checklist Proposal Card** (`WorkspaceGmProposalCard`), showing **Before → After** diffs, individual item checkboxes, inline editing for safe scalars/lists/numbers/enums, optimistic concurrency guards (`settings_revision` / `user_model_settings.updated_at`), and dirty-modal / clean-modal sync for **User Profile** and **Admin Panel**.

### Explicit Non-Goals
- No editing of secrets/API keys, provider `base_url` endpoints, `db_path`/`media_dir`, `provider_credential_store` (`browser_only` credential wipe policy), `embedding_profile`, `active_theme_id`, `active_prompt_preset_id`, Prompt Presets, System Prompts, UI Themes, user accounts/usernames/roles/passwords/passkeys, or destructive maintenance operations (manual Chloromancer run, account/media purges, embedding reindex).
- No direct writes from LLM tool calls—`propose_config_changes` strictly stages proposals for explicit user approval.

---

## 2. Functional Requirements

### FR-1: Role-Scoped Section & Field Registry (Single Source of Truth)
Extend `backend/app/engine/workspace_gm/config_registry.py` so one declarative section & field registry governs **both reads and proposal writes**, plus add an admin-only `global_models` section:

1. **Standard User (`role == "user"`) Writable Scope:**
   - **`profile_preferences`:** `agent_dispatch_mode` (`"sequential" | "parallel"`), `persona_disclosure_mode` (`"llm_intent" | "token_matching" | "hybrid"`), `gm_model_role` (`"primary" | "clerk"`), `gm_temperature` (`0.0..2.0`), `gm_max_tokens` (`128..4096`), `gm_tools_enabled` (`bool`).
     - Strictly excludes `username`, `display_name`, `role`, `active_theme_id`, `single_user_mode`, `password`, and `passkeys`.
   - **`user_model_settings`:**
     - **Always user-editable behavior & budget fields** (stored on caller's `user_model_settings` row): `working_memory_turns` (`4..64`), `min_working_memory_turns` (`1..32`), `lod_summary_chunks` (`1..32`), `lod_importance_bonus` (`0..10`), `zone2_budget_share_pct` (`10..80`), `recall_budget_prose_tokens` (`100..2000`), `recall_budget_cognition_tokens` (`60..1000`), `max_scene_flags` (`1..50`), `chapter_max_tokens` (`512..16384`), `chapter_context_size` (`4096..131072` or `null`), `chapter_temperature` (`0.0..2.0`). Nullable fields allow clearing back to `null` ("inherit system default").
     - **Override-gated model/routing fields** (permitted only when `(settings.allow_user_model_overrides or settings.allow_user_providers) and not repo.is_single_user_passwordless_mode()`; admin callers targeting `user_model_settings` follow single-user mode authority rules too):
       - `clerk_mirrors_actor` (`bool`)
       - `actor_profile.*` / `clerk_profile.*` / `chapter_actor_profile.*` (or clear `chapter_actor_profile` / override to `null`): paired `provider_model` (`{provider_id, model}` validated against enabled providers visible to caller via `resolve_endpoint(..., store=repo.providers)`, never accepting `base_url`/`api_key`/`resolved`), `temperature`, `max_tokens`, `context_size`, `run_on_cpu`, `keep_alive_minutes`. When `user_override` has `None` for a profile/field, sub-field patches clone the user's effective baseline (`eff.actor`, `eff.clerk`, `eff.chapter_actor_profile`, `eff.model_routing` stripped of `base_url`/`api_key`/`resolved`) rather than instantiating default `ModelProfile()`, and `before` displays the current effective value (`(inherited)` when inheriting).
       - `model_routing`: `enabled`, `fallback_rule_id`, `classifier_profile.*`, and bounded `rules` (`add_item`, `update_item`, `remove_item`, up to `MAX_ROUTING_RULES`; enabled providers visible to caller via `resolve_endpoint(..., store=repo.providers)`).
     - `user_model_settings` read payload also includes a secret-free `available_providers` list (`[{id, name, type, scope, is_enabled, models[:20]}]`, omitting `base_url` and `bearer_token`) filtered to enabled providers visible to the caller via `visibility_problem`.
     - In `single_user_mode`, model-profile/routing patches targeting `user_model_settings` are rejected with a curated message directing the user/admin to `global_models` or `model_routing`.
   - **`user_capabilities` (`writable=False`):** Read/explain only.
   - Standard users attempting to read or propose edits to admin sections (`global_models`, `gm_settings`, `memory_config`, `model_routing`, `server_policies`, `chloromancer_settings`, `embeddings_summary`) receive a curated permission error (`403` / tool error) without leaking any current admin setting values.

2. **Admin (`role == "admin"`) Additional Writable Scope (`AppSettings`):**
   - **`global_models` (`min_role="admin"`, new section):** `clerk_mirrors_actor`, `actor_profile.*`, `clerk_profile.*`, `chapter_actor_profile.*` (or clear to `null`), `chapter_max_tokens`, `chapter_context_size`, `chapter_temperature`, plus secret-free `available_providers` (`scope == "system"` enabled providers only). All `provider_id` selections must resolve to an existing `scope == "system"` provider (`_require_system_provider`).
   - **`gm_settings`:** `gm_model_role`, `gm_temperature`, `gm_max_tokens`, `gm_tools_enabled`.
   - **`memory_config`:** `working_memory_turns`, `episodic_chunk_size` (`2..32`), `rag_top_k` (`1..15`), `ephemeral_memory_lifespan_turns` (`4..200`), `max_scene_flags`, `min_working_memory_turns`, `lod_summary_chunks`, `lod_importance_bonus`, `zone2_budget_share_pct`, `recall_budget_prose_tokens`, `recall_budget_cognition_tokens`.
   - **`model_routing`:** `enabled`, `fallback_rule_id`, `classifier_profile.*` (or clear to `null`), and `rules` (`add_item`, `update_item`, `remove_item`, capped at `MAX_ROUTING_RULES`; system providers only), plus secret-free system `available_providers`.
   - **`server_policies`:** `allow_self_registration`, `allow_user_model_overrides`, `allow_user_providers`, `agent_dispatch_mode`, `allow_offline_fallback`, `allow_image_uploads`, `allow_video_uploads`, `max_video_upload_mb` (`1.0..500.0`), `user_media_quota_mb` (`0.5..10240.0` or `null`), `allow_user_prompt_storytelling`, `allow_user_prompt_cognition`, `allow_user_prompt_wizards`.
   - **`chloromancer_settings`:** `chloromancer_interval_minutes` (`5..10080`), `inactive_user_purge_days` (`1..3650` or `null`).
   - **`embeddings_summary` (`writable=False`):** Explain-only (changing `embedding_profile` invalidates stored vector embeddings).

### FR-2: Hard Security Blocklist (Everyone, Including Admins)
Never readable or writable via config proposals (and stripped/rejected even inside tampered `edited_values`):
- `db_path`, `media_dir`
- `base_url`, `api_key`, `resolved` on any `ModelProfile` or `EmbeddingProfile`
- `provider_credential_store` (cannot trigger `browser_only` credential purges)
- `embedding_profile`
- `active_theme_id`, `active_prompt_preset_id`
- Any user-account mutations (username, display name, role, password, passkeys) or destructive operations (purge execution, Chloromancer manual tick, embedding reindex).

### FR-3: Coupled-Field Grouping & Validation
1. **`provider_model` Atomic Pair:** Changing a profile's `provider_id` and `model` must arrive as a single coupled `provider_model` (`{"provider_id": ..., "model": ...}`) object patch (`editable_inline=False`) so a user cannot partially check a new `provider_id` with a stale incompatible `model`.
2. **BYOP Coupling (`server_policies`):** Setting `allow_user_providers=True` enforces `allow_user_model_overrides=True` (either automatically paired or rejected if partial selection leaves `allow_user_providers=True` with `allow_user_model_overrides=False`).
3. **Memory Window Invariant:** After merging selected changes onto base `memory_config` or `user_model_settings`, enforce `effective_min_working_memory_turns <= effective_working_memory_turns` (reject invalid partial selection with a curated `400` error).
4. **Numeric, Nullable & Enum Validation:** All numbers, nullable numbers (`chapter_context_size`, `user_media_quota_mb`, `inactive_user_purge_days`, etc.), and enum literals validate strictly against Pydantic schema bounds on both proposal build and `/apply` merge.

### FR-4: `propose_config_changes` Tool & Batched Checklist UI
1. Register `propose_config_changes(section, summary, patches)` in `tools.py` (7 tools total) with explicit JSON Schema `required` lists (`["section", "summary", "patches"]` and patch `["field", "op", "rationale"]`) and a dynamically role-scoped `"section": {"enum": writable_sections}` populated from `list_writable_config_sections(is_admin=is_admin)` so standard users never see admin section IDs in the tool schema.
2. Emit `WorkspaceGmProposal(domain="config", target_kind="settings_section", target_id=section, ...)` over SSE `event: proposal` and persist in `proposals_json`, respecting `MAX_PROPOSALS_PER_TURN = 3`, `MAX_CHANGES_PER_PROPOSAL = 15`, and `(target_kind, target_id)` per-turn deduplication.
3. Extend `WorkspaceGmChangeValueKind` with `"number"` plus optional UI metadata on `WorkspaceGmChangeItem` (`allowed_values?: string[]`, `min_value?: number | null`, `max_value?: number | null`, `nullable?: boolean`) so `WorkspaceGmChangeRow`:
   - Renders a bounded `<input type="number">` (plus a "Clear / Inherit" toggle when `nullable: true`) for `"number"` items (`NaN` rejected on client & server).
   - Renders a `<select>` dropdown for `"string"` items with `allowed_values`.
   - Sets `editable_inline = false` on `"boolean"` items (the checklist checkbox itself approves or skips toggling the boolean).
   - Renders `TagChipsInput` for `string_list` / routing rule `fast_trigger_keywords` arrays (never comma-joined `<input>`).

### FR-5: Atomic Apply, Optimistic Concurrency & Role Re-Verification
1. Extend `POST /api/workspace/gm/proposals/{message_id}/{proposal_id}/apply` to handle `proposal.domain == "config"` and keep one-shot `pending` finalization + curated errors (`400`/`403`/`404`/`409`/`500`, zero raw `str(exc)` leakage).
2. **RBAC Re-Check at Apply Time:** Re-verify `spec.min_role` and override permissions against `current_user.role` during `/apply` (protects against role demotion or admin revocation of `allow_user_model_overrides` between staging and clicking Apply).
3. **Exact Optimistic Concurrency Guards:**
   - **Admin sections (`AppSettings`):** Verify `int(settings.settings_revision) == int(proposal.base_version)` strictly **before** calling `apply_settings(...)` (explicitly handling `base_version == 0` rather than relying on `apply_settings`'s `0` wildcard!) and verify canonical `compute_config_snapshot_hash(...)`. Commit atomically via `apply_settings(..., confirm_credential_purge=False)`.
   - **User sections (`user_model_settings`):** Verify existing row `updated_at == proposal.base_updated_at` (or still absent when `base_updated_at is None`) and canonical snapshot hash match; preserve untouched columns (`active_prompt_preset_id`, existing profiles) and persist atomically via `repo.save_user_model_settings(...)`.
4. **`apply_settings` `gm_*` Bug Fix:** Ensure `app/providers/settings_service.py::apply_settings` copies `gm_model_role`, `gm_temperature`, `gm_max_tokens`, and `gm_tools_enabled` into `settings` before bumping `settings_revision` and calling `persist(settings)`.
5. **Self-Modification Safety:** After applying any `domain == "config"` proposal on the frontend, refresh `auth.appSettings` / `auth.profileModels` **and** call `workspaceGm.refreshStatus(true)` so disabling `gm_tools_enabled` or switching `gm_model_role` updates the Workspace drawer header/banner and tool status immediately.

### FR-6: Profile & Admin Modal Dirty-Guard & Clean-Modal Auto-Sync
1. **Dirty-Modal Guard:**
   - User config proposals (`profile_preferences`, `user_model_settings`) block Apply with an inline alert if `ProfileModal` is open and `ProfilePreferencesTab` has an active pending debounce (`hasPendingDraft`), in-flight/paused/error auto-save (`saveState !== "idle" && saveState !== "saved"`), or validation errors (`modelsDeckInvalid > 0 || behaviorInvalid > 0`). Appearance-tab theme edits in `ProfileAppearanceTab` (`appearanceDirty`) do **not** block user model/preference proposals.
   - Admin config proposals (`global_models`, `gm_settings`, `memory_config`, `model_routing`, `server_policies`, `chloromancer_settings`) block Apply with an inline alert if `AdminModal` is open with unsaved edits in `appSettingsForm` (`adminDirty === true` or `pendingPurgeConfirm !== null`).
2. **Clean-Modal Auto-Sync (Tab-Preserving & Context-Aware):**
   - When clean and open, applying a user config proposal bumps `syncRevisions.profile` and causes `ProfilePreferencesTab` to re-run `loadProfileModels()` in place (keeping `activeTab` and `activePrefTab` intact).
   - When clean and open, applying an admin config proposal bumps `syncRevisions.admin` and causes `AdminModal` to re-run `loadSettings()` in place only when `appSettingsForm !== null` (preserving active tab and updating `baselineSettingsRef`).
   - Opening Workspace Neuromancer from `AdminModal`'s `models` / `providers` tab pins `global_models` (`gm_settings` remains accessible via `@settings:`).

---

## 3. Acceptance Criteria

1. **Standard-User Isolation:** A standard user receives permission errors when reading or proposing changes to any admin section (even via forged `edited_values` or crafted tool args), and no admin setting values or existence details leak.
2. **Admin Blocklist & SSRF:** Even an admin cannot propose or smuggle changes to `base_url`, `api_key`, `provider_credential_store`, `embedding_profile`, `db_path`, `media_dir`, or user accounts.
3. **Coupled & Stale Guards:** Changing `{provider_id, model}` applies atomically; `base_version == 0` admin proposals fail with `HTTP 409` if `settings_revision` increments to `1`; `user_model_settings` fails with `HTTP 409` if edited externally; invalid `min_working_memory_turns > working_memory_turns` fails cleanly with `400`.
4. **Live Persistence (`gm_*` Fix):** Proposing & applying `gm_model_role="clerk"`, `gm_tools_enabled=True`, or `chloromancer_interval_minutes=30` persists across `AppSettings` and `persist_settings`, bumps `settings_revision`, and refreshes `workspaceGm.status`.
5. **Dirty/Clean Modal UX:** Open dirty `ProfilePreferencesTab` / `AdminModal` blocks config apply with an inline error alert; clean open modals reload in-place via `syncRevision` without losing active tab focus.
6. **Negative Error Leak Check & Budgets:** Unexpected internal exceptions return curated `HTTP 500` details (zero raw `str(exc)`), and all repo checks (including `ProfilePreferencesTab.tsx <= 961` LOC) pass cleanly.
