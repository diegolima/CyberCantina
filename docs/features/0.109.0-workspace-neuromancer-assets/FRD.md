---
feature: workspace-neuromancer-assets
target_version: 0.109.0
epic: workspace-neuromancer
github_issue: 24
document_type: frd
status: completed
last_updated: 2026-12-09
---

# Feature Requirements Document (FRD)
## Asset Authoring Change Proposals: Worlds, Characters, Personas & Notes (Phase 2)

**Status:** Draft (`TBD`)  
**Epic:** [workspace-neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#24](https://github.com/diegolima/CyberCantina/issues/24)  
**Depends On:** Phase 1 ([#23](https://github.com/diegolima/CyberCantina/issues/23) — currently committed on `feat/workspace-neuromancer-core`; rebase onto `main` after `#23` merges before implementation begins)  
**Scope:**
- **Backend:** `backend/app/schemas/workspace_gm.py`, `backend/app/db/repos/{characters,worlds/read}.py`, `backend/app/db/subrepos/{workspace_gm,facade}.py`, `backend/app/engine/workspace_gm/{__init__,proposals_common,asset_proposals,note_proposals,context_builder,tools}.py`, `backend/app/routers/workspace_gm.py`, `backend/app/reference/game_mechanics_catalog.json`
- **Frontend:** `frontend/src/types/workspaceGm.ts`, `frontend/src/api/workspaceGm.ts`, `frontend/src/utils/workspaceGmProposalHelpers.ts`, `frontend/src/hooks/{useWorkspaceGm,useWorkspaceGmProposals,useWorkspaceModalSync}.ts`, `frontend/src/components/workspaceGm/{WorkspaceGmProposalCard,WorkspaceGmChangeRow,WorkspaceGmDrawer,index}.tsx`, `frontend/src/components/{AppAuthenticatedWorkspace,AppModals,NotesDrawer,PersonaEditorModal}.tsx`, `frontend/src/components/character/CharacterInspectorModal.tsx`, `frontend/src/components/world/WorldInspectorModal.tsx`, `frontend/src/components/world/mechanics/mechanicsCatalog.ts`, `frontend/src/App.tsx`, `frontend/src/styles.css`, `frontend/src/styles/05f-workspace-gm-proposals.css`

---

## 1. Problem Statement & Epic Context

Phase 1 ([#23](https://github.com/diegolima/CyberCantina/issues/23)) delivered the docked `WorkspaceGmDrawer`, effective GM model health gating, per-user `workspace_gm_messages` persistence (with the `proposals_json` column already provisioned), role-scoped read/explain tools, `@mention` grounding, and Read-Only Advisory fallback. However, Workspace Neuromancer in Phase 1 cannot propose structured edits: users who ask Neuromancer to refine a character's demeanor, rewrite a world's setting overview, adjust an item or lore entry, or organize a scratchpad note must manually copy and paste prose out of chat into each sheet.

Phase 2 ([#24](https://github.com/diegolima/CyberCantina/issues/24)) adds **proposal-only asset authoring** for saved **Worlds**, **Characters**, **Personas**, and **Notes**, anchored on three epic guarantees:
1. **Sparse-patch proposal tools only:** Neuromancer emits schema-validated change proposals (`propose_asset_changes`, `propose_note_change`) and never writes to SQLite directly.
2. **Batched Checklist Proposal Card (reusable in Phase 3):** Multi-field changes render with authoritative **Before → After** diffs, individual selection checkboxes, inline text/chip editing prior to apply, explicit Copy-on-Write (CoW) fork warnings when active campaigns reference the asset, and atomic **Apply Selected** execution.
3. **Dirty-modal guard & clean-modal auto-sync:** Applying changes checks whether the target modal is open with unsaved edits (blocking apply with an explicit save/discard notice) or clean (auto-refreshing open modal state in place, following any CoW fork ID update).

---

## 2. Functional Requirements

### FR-1: Sparse-Patch Proposal Tool Catalog (6-Tool Budget)
- Extend the Workspace Neuromancer toolset from 4 read-only tools to **6 cohesive tools** (staying within the Epic's 6–8 tool target for reliable 8B–12B routing):
  1. `list_workspace_assets` *(Phase 1)*
  2. `get_asset` *(Phase 1, enriched with editable entry IDs)*
  3. `get_config_section` *(Phase 1)*
  4. `lookup_game_rules` *(Phase 1)*
  5. `propose_asset_changes` *(New — Worlds, Characters, Personas)*
  6. `propose_note_change` *(New — `user_notes` create/update)*
- `complete_with_tools` calls continue using Phase 1's bounded tool-round output floor `min(max(gm_max_tokens, 2048), 4096)` (clamped to remaining `context_size` headroom), while prose synthesis and Read-Only fallback retain `gm_max_tokens`.
- When `gm_tools_enabled` is `False` or the model raises `ToolsUnsupportedError`, Workspace Neuromancer remains in **Read-Only Advisory Mode** and does not generate executable edit cards.
- Staging a proposal returns an explicit tool acknowledgement (`status: "proposal_staged"`, `proposal_id`, `changes_count`, `will_fork_cow`, instruction not to re-call for the same target or claim saved), caps total proposals per turn at `3`, and prevents duplicate proposals for the same `(target_kind, target_id)` in a single turn.

### FR-2: Strict Editable Asset Allowlists
Only explicitly allowlisted, schema-validated fields may be patched:

- **Worlds (`WorldRecord`, owner-scoped):**
  - `name`
  - `global_rules`: `genre`, `tone`, `setting_overview`, `tech_or_magic_rules`, `starting_timestamp`, `describe_on_first_visit`, `auto_spawn_props_on_search_crit`, `auto_extract_party_routines`, `auto_extract_appointments`
  - `lore_nodes`: add, update (by `id`), or remove world-level `LoreNode` entries (`title`, `category` strictly in `history|culture|faction|rumor|figure|threat|artifact`, non-empty `entity_tags` (`1..20`), `content`, optional `event_timestamp` for `history`; `LoreNode` has no `is_secret` boolean field and forbids `category: "secret"` at world scope)
  - Existing `locations[location_id]`: prose/metadata (`name`, `summary`, `description`, `environmental_tags`, `starting_message`) and existing location `lore_nodes` (add/update/remove, `category` in `history|culture|faction|rumor|secret`, non-empty `entity_tags`)
  - Existing Level-1 (`depth === 1`) `containers[container_id]`: prose/metadata (`name`, `description`, `environmental_tags`) and Level-1 container `lore_nodes` (add/update/remove, `category` in `history|culture|faction|rumor|secret`, matching UI `depth === 1` lore gating)
  - **Strictly excluded / read-only:** adding, deleting, or reparenting `locations` or `containers`; editing/adding/deleting `edges`, `ui_x`, `ui_y`, `ghost_coords`, `props`, `media`, `unsupported_fields`, `seed_update`, or container lore at `depth > 1`.

- **Characters (`CharacterRecord`, owner-scoped, excluding `pending_deletion = 1`):**
  - Core & Identity: `name`, `tagline`, `character_bio`, `species`, `sex`, `pronouns`, `age`, `tags`, `creator`, `creator_notes`
  - Physical & Demeanor: `build_and_height` (metric height only, e.g. `"182 cm"`), `distinctive_features`, `posture`, `mannerisms`, `visual_aesthetic`
  - Personality & Voice: `personality_traits`, `core_persona` (concise demeanor, non-redundant with traits/quirks/voice), `moral_code`, `quirks_flaws`, `communication_style`, `initial_message`, `voice_anchors` (`VoiceAnchor` add/update/remove addressed deterministically via `va_<idx>` since `VoiceAnchor` has no `id` field)
  - Gear & Minds: `equipped` (`ItemInstance` add/update/remove by `id`), `inventory` (`ItemInstance` add/update/remove by `id`), `baseline_psyche` (exact `BaselinePsyche` schema fields, with coupled subfields grouped as atomic items: mood block `{mood_label, valence, arousal}`, `temperament` `{archetype}` in `balanced|stoic|volatile|confidant|paranoiac|proud_rival`, `initial_worldview` `{benevolence, belonging, agency}`, `core_drive`, `core_fear`, `default_want`, `default_plan`, `default_objective` `{summary, deadline_cue}`), `memory_shards` (`MemoryShard` add/update/remove addressed via `shard.id or f"shard_idx_{idx}"`)
  - **Strictly excluded / read-only:** `portraits`, `gallery`, `world_id`, `physical_appearance` (legacy), `modifications` (legacy), `unsupported_fields`, `version`, `pending_deletion`.

- **Personas (`PersonaRecord`, owner-scoped):**
  - Identity & Bio: `name`, `tagline`, `species`, `age`, `age_is_secret`, `sex`, `pronouns`, `persona_bio`, `tags`
  - Physical: `build_and_height`, `distinctive_features`
  - Gear & Secret Lore: `equipped` (`PersonaItemInstance` add/update/remove), `inventory` (`PersonaItemInstance` add/update/remove), `lore_entries` (`PersonaLoreEntry` add/update/remove)
  - **Strictly excluded / read-only:** the hard-coded default `'User'` persona (`is_default_persona_id(persona_id)` — rejected with curated error directing the user to clone/create a custom persona), `portrait_url`, `gallery`, `physical_appearance` (legacy), `unsupported_fields`.

- **Notes (`UserNoteRecord`, owner-scoped):**
  - Modes: `create` (`title`, `content`, `tags`, `is_starred`) or `update` (patch any subset of `title`, `content`, `tags`, `is_starred` on an existing `user_notes` row).
  - **Hard boundary on virtual character notes (`char_note_*`):** `propose_note_change` and `/apply` MUST reject `char_note_*` IDs with curated guidance directing the user/assistant to `propose_asset_changes(kind="character")` editing `creator_notes` so Character CoW/versioning is never bypassed.

### FR-3: Authoritative Backend Diff Construction & Sanitization
- When `propose_asset_changes` or `propose_note_change` runs, the backend loads the authoritative record from SQLite (`owner_id == current_user.id`), merges each requested sparse patch onto a candidate copy, runs full Pydantic validation and deterministic sanitization (`sanitize_character_markup`, `WorldLoreNodeDraft`, `PersonaUpdatePayload` validators, metric/lore normalizers), and drops true no-ops (`before == after`).
- Every resulting `WorkspaceGmChangeItem` carries server-computed `before` and validated `after` values.
- Prompts, tool outputs, and card rendering remain protected against indirect prompt injection via `<untrusted_asset_data>` fencing and structured JSON diffs rendered strictly from validated `WorkspaceGmChangeItem` records (never raw unvalidated HTML or Markdown execution).

### FR-4: Batched Checklist Proposal Card UX & Inline Editing
- Each generated proposal renders inside the assistant message card in `WorkspaceGmDrawer` as a **Batched Checklist Proposal Card** (`WorkspaceGmProposalCard`):
  - Displays target kind badge, target label, summary, CoW fork badge/notice when `will_fork_cow === true` (`campaigns_using` active campaigns), **Select all / Clear selection** toggle, individual approval checkboxes per `WorkspaceGmChangeItem`, and explicit **Before → After** comparison.
  - Supports **inline editing** prior to apply for scalar text (`string`, `multiline`), tag/chip lists (`string_list` via `TagChipsInput`), and allowlisted editable text/chip subfields of `object` changes (`title`, `content`, `entity_tags`, `name`, `note`, `keywords`, `context`, `snippet`, `summary`, `deadline_cue`). Server-side `/apply` merges inline overrides ONLY onto allowlisted subfields of the validated `after` object and re-runs full Pydantic validation/sanitization (stripping/rejecting any tampered structural keys such as `id`, `location_id`, `container_id`, `lore_id`, `depth`, or HTML injection).
  - Supports **Apply Selected** (commits only checked changes, forwarding any inline edits) and **Dismiss** (marks the proposal dismissed with zero asset mutation).
- Designed as a domain-agnostic checklist component (`domain: "asset" | "note" | "config"`) so Phase 3 (`#25`) renders configuration proposals through the exact same UI card.

### FR-5: Atomic Commit & Copy-on-Write (CoW) Library Safety
- Clicking **Apply Selected** performs **one atomic write** for all checked items in the proposal:
  - **Worlds:** Delegates to `repo.aupdate_world(...)` (recomputing only uncached lore embeddings). If `campaigns_using > 0`, SQLite freezes the old world (`pending_deletion = 1`) and forks a new World ID atomically while preserving existing locations, containers, edges, media, and props untouched.
  - **Characters:** Delegates to `repo.aupdate_character(...)` (incrementing `version`, creating one `character_versions` snapshot, preserving portraits/gallery, and invoking `_reconcile_character_media_for_id` cleanly if `campaigns_using > 0` triggers a CoW fork).
  - **Personas:** Delegates to `repo.update_persona(...)`.
  - **Notes:** Delegates to `repo.create_user_note(...)` or `repo.update_user_note(...)`.
- Proposals transition atomically in `workspace_gm_messages.proposals_json` to `applied` (all items selected) or `partially_applied` (subset selected, unselected items marked `skipped`). A finalized (`applied` / `partially_applied` / `dismissed`) proposal cannot be re-applied cleanly to avoid double-forking a stale pre-fork ID.

### FR-6: Optimistic Concurrency & Stale Snapshot Rejection
- Each proposal records a canonical SHA-256 `base_snapshot_hash` of the editable record state at generation time (plus `base_version` for Characters and `base_updated_at` for Personas/Notes; `note_create` has `target_id = None`).
- `/apply` recomputes the current record's `base_snapshot_hash` (and checks ownership + `pending_deletion == False`). If the target record was deleted, forked, or modified externally since the proposal was created, `/apply` returns `HTTP 409 Conflict` with a curated conflict message telling the user to ask Neuromancer for a fresh proposal against the latest version.

### FR-7: Dirty-Modal Guard & Clean-Modal Auto-Sync
- When the user clicks **Apply Selected**, the frontend checks whether the target entity/note modal is currently open in workspace mode:
  - **Dirty open modal** (`inspectingWorld` in `WorldInspectorModal` `mode === "inspector"`, `inspectingCharacter` in `CharacterInspectorModal` including `viewingHistory`, `editingPersona` in `PersonaEditorModal`, or `NotesModal` whenever `isOpen && isDirty` for **any** `note` `create` or `update` proposal because `NotesModal`'s `[selectedNoteId, isCreatingNew, notes]` effect resets form state whenever `notes` updates): **Pause and block apply** on the client with an inline amber notice prompting the user to save or discard their unsaved local edits before applying Neuromancer's proposal.
  - **Clean open modal:** Commit `/apply`, refresh workspace catalog lists (`worlds`, `characters`, `personas`, `notes` — and always refresh **both** `worlds` and `characters` after any World apply because World CoW forks repoint characters' `world_id` and artifact `lore_id`s), update `inspectingWorld` / `inspectingCharacter` / `editingPersona` (preserving open state across CoW ID changes), bump the modal's sync revision key so clean form fields re-hydrate in place, and update `workspaceGm.activeContext` to the new `applied_target_id` / updated label if forked or renamed.
- Clean background catalog refresh runs even when the target modal is closed so Home screen cards reflect edits immediately.

### FR-8: Persistent Proposal State Across Reloads
- `workspace_gm_messages.proposals_json` persists structured `WorkspaceGmProposal` objects alongside the assistant message at SSE completion, and `/apply` or `/dismiss` updates the persisted JSON row so reloading the browser shows accurate `pending`, `applied`, `partially_applied`, or `dismissed` state.

### FR-9: Read-Only Fallback & Phase 3 Boundary
- Tool-disabled or `ToolsUnsupportedError` conversations never emit proposals and show Phase 1's advisory banner.
- Configuration settings remain read/explain-only in Phase 2 (`propose_config_changes` belongs strictly to Phase 3 `#25`).

### FR-10: Verification & Documentation Synchronization
- Update `gm-neuromancer` in [mechanicsCatalog.ts](file:///home/diegolima/Git/cybercantina/frontend/src/components/world/mechanics/mechanicsCatalog.ts) + `game_mechanics_catalog.json` to document Phase 2 asset authoring proposals and CoW/dirty-modal safeguards, regenerate `docs/architecture/*.md`, plan sibling wiki updates for merge time, and pass all repo quality/security/budget gates.

---

## 3. Acceptance Criteria

1. Asking Workspace Neuromancer (with `gm_tools_enabled = true` on a tool-capable model) to revise a saved Character's bio, traits, and inventory emits a `WorkspaceGmProposal` SSE event and renders a single **Batched Checklist Proposal Card** with **Before → After** diffs per field, **without mutating SQLite** until **Apply Selected** is clicked.
2. Unchecking 1 of 3 proposed changes and editing the text of another inline commits only the 2 checked changes (with the edited text) in one atomic write; unchecked changes remain unmodified in the DB and show as skipped on the finalized card.
3. Applying a proposal against a Character or World referenced by an active campaign surfaces a visible CoW fork notice on the card, forks cleanly once, reconciles Character portraits/gallery URLs via `_reconcile_character_media_for_id`, and (when clean-open in the inspector) refreshes the modal onto the forked entity ID.
4. Attempting **Apply Selected** while the target World, Character, Persona, or Notes modal holds unsaved local edits (or `viewingHistory` in `CharacterInspectorModal`) blocks the request with a clear inline prompt to save or discard first. Applying a World proposal cleanly refreshes both `worlds` and `characters` (preserving repointed character/artifact links across World CoW forks).
5. Modifying a Character, World, Persona, or Note manually in another tab/modal after a proposal was generated and then clicking **Apply Selected** returns `HTTP 409 Conflict` without overwriting external edits.
6. Attempting to propose or apply edits to World map topology (`edges`, adding/deleting locations/containers), media URLs, default `'User'` persona, or virtual `char_note_*` character notes is rejected cleanly with curated guidance; no raw `str(exc)` leaks in any HTTP/SSE error payload.
7. Reloading the page preserves pending/applied/dismissed proposal states from `workspace_gm_messages.proposals_json`.
8. All backend (`ruff`, `pyright`, `tach`, `pytest`), frontend (`eslint`, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`), `check_code_budgets.py --check`, and `generate_arch_docs.py --check` checks pass.
