---
feature: workspace-neuromancer-assets
target_version: 0.109.0
epic: workspace-neuromancer
github_issue: 24
document_type: architecture
status: completed
last_updated: 2026-12-09
---

# Architecture Design
## Asset Authoring Change Proposals: Worlds, Characters, Personas & Notes (Phase 2)

**Epic:** [workspace-neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#24](https://github.com/diegolima/CyberCantina/issues/24)  
**Depends On:** Phase 1 ([#23](https://github.com/diegolima/CyberCantina/issues/23))

---

## 1. End-to-End Architecture Overview

Phase 2 builds directly on Phase 1's `workspace_gm` backend package, `workspace_gm_messages` table (`proposals_json`), `/api/workspace/gm/*` router, `useWorkspaceGm` hook, and `WorkspaceGmDrawer` component — without introducing new SQLite migrations, new top-level packages in `tach.toml`, or separate UI drawers.

```mermaid
sequenceDiagram
    actor User
    participant Modal as Asset Modal (Clean or Dirty)
    participant Drawer as WorkspaceGmDrawer
    participant Hook as useWorkspaceGmProposals
    participant Router as workspace_gm.py (SSE + REST)
    participant Tools as tools.py + asset/note_proposals
    participant Repo as CantinaRepository (SQLite)

    User->>Drawer: "Tighten Mira's core_persona and swap dagger to stun baton"
    Drawer->>Router: POST /api/workspace/gm/chat
    Router->>Tools: run_workspace_gm_tool_loop(tools=[read..., propose_asset_changes, propose_note_change])
    Tools->>Repo: Load authoritative CharacterRecord + campaigns_using
    Tools->>Tools: Merge sparse patches -> Pydantic validate -> build Before/After diff + SHA-256 base_snapshot_hash
    Tools-->>Router: yield ("proposal", WorkspaceGmProposal)
    Router-->>Drawer: SSE event: proposal + persisted proposals_json in event: done
    Drawer->>User: Render Batched Checklist Card (CoW notice, checkboxes, inline editors)
    User->>Drawer: Uncheck/edit items & click Apply Selected
    Drawer->>Hook: checkOpenModalDirtyConflict(proposal, openModalStates)
    alt Target Modal is Open & Dirty
        Hook-->>Drawer: Block apply + show inline save/discard notice
    else Clean or Closed
        Hook->>Router: POST /api/workspace/gm/proposals/{message_id}/{proposal_id}/apply
        Router->>Repo: Verify owner + pending_deletion=0 + base_snapshot_hash (else 409)
        Router->>Repo: Atomic commit via aupdate_world / aupdate_character / update_persona / user_notes
        Router->>Repo: Update proposals_json row (applied / partially_applied)
        Router-->>Hook: WorkspaceGmProposalApplyResponse (forked, target_id, updated_asset)
        Hook->>Modal: Refresh library lists + bump syncRevision / remap CoW ID
    end
```

---

## 2. Shared Data Contracts (`schemas/workspace_gm.py` & `types/workspaceGm.ts`)

No database migration is required because Phase 1 created `workspace_gm_messages.proposals_json TEXT NOT NULL DEFAULT '[]'`. We upgrade `proposals` from placeholder `list[dict[str, Any]]` to strongly typed `WorkspaceGmProposal` models (ignoring legacy invalid entries gracefully on read if any exist):

- **Bounded Limits:**
  - `MAX_PROPOSALS_PER_TURN = 3`
  - `MAX_CHANGES_PER_PROPOSAL = 15`
  - `MAX_INLINE_EDIT_CHARS = 8000`
- **Core Enums & DTOs:**
  - `WorkspaceGmProposalDomain = Literal["asset", "note", "config"]`
  - `WorkspaceGmProposalTargetKind = Literal["world", "character", "persona", "note", "settings_section"]`
  - `WorkspaceGmProposalOperation = Literal["update", "create"]`
  - `WorkspaceGmProposalStatus = Literal["pending", "applied", "partially_applied", "dismissed"]`
  - `WorkspaceGmChangeOp = Literal["set", "add_item", "update_item", "remove_item"]`
  - `WorkspaceGmChangeValueKind = Literal["string", "multiline", "boolean", "string_list", "object"]`
  - `WorkspaceGmChangeItem`:
    - `change_id: str` (unique within proposal, e.g. `"chg_01"`)
    - `field_path: str` (allowlisted field identifier, e.g. `"core_persona"`, `"global_rules.tone"`, `"location.description"`, `"inventory"`, `"lore_nodes"`)
    - `op: WorkspaceGmChangeOp`
    - `label: str` (human-friendly field title for UI)
    - `target_id: str | None = None` (entry/location/container/lore ID when patching collection or sub-location fields)
    - `parent_id: str | None = None` (location or Level-1 container ID when patching location/container lore nodes)
    - `value_kind: WorkspaceGmChangeValueKind`
    - `before: Any` (server-sourced authoritative value, `None` for `add_item` / `note create`)
    - `after: Any` (Pydantic-validated/sanitized proposed value, `None` for `remove_item`)
    - `editable_inline: bool` (True for `string`, `multiline`, `string_list`, and structured entry text subfields; False for deletions or pure toggles if toggle is checkboxed)
    - `rationale: str = ""` (1 short sentence from LLM explaining why)
    - `item_status: Literal["pending", "applied", "skipped"] = "pending"`
  - `WorkspaceGmProposal`:
    - `proposal_id: str`
    - `domain: WorkspaceGmProposalDomain`
    - `target_kind: WorkspaceGmProposalTargetKind`
    - `operation: WorkspaceGmProposalOperation = "update"`
    - `target_id: str | None = None` (`None` only for `note` `create`)
    - `target_label: str`
    - `summary: str`
    - `will_fork_cow: bool = False`
    - `campaigns_using: int = 0`
    - `base_snapshot_hash: str = ""`
    - `base_version: int | None = None` (`CharacterRecord.version`)
    - `base_updated_at: str | None = None` (`PersonaRecord.updated_at` / `UserNoteRecord.updated_at`)
    - `status: WorkspaceGmProposalStatus = "pending"`
    - `changes: list[WorkspaceGmChangeItem]`
    - `applied_at: str | None = None`
    - `applied_target_id: str | None = None`
    - `applied_change_ids: list[str] = Field(default_factory=list)`
  - **Apply / Dismiss REST Contracts:**
    - `POST /api/workspace/gm/proposals/{message_id}/{proposal_id}/apply`
      - Request: `WorkspaceGmProposalApplyRequest(selected_change_ids: list[str], edited_values: dict[str, Any] = {})`
      - Response (`200`): `WorkspaceGmProposalApplyResponse(message_id, proposal, forked, target_kind, target_id, updated_asset)`
      - Errors: `400` (empty selection, non-pending proposal, invalid inline edit), `404` (message/proposal/asset not found or unowned), `409` (stale `base_snapshot_hash` / `base_version` / `base_updated_at` / `pending_deletion`)
    - `POST /api/workspace/gm/proposals/{message_id}/{proposal_id}/dismiss`
      - Response (`200`): `WorkspaceGmProposalActionResponse(message_id, proposal)`

---

## 3. Backend Module Architecture

All new logic stays inside existing Tach-approved packages (`app.engine.workspace_gm`, `app.db.subrepos`, `app.routers`, `app.schemas`) and keeps every `.py` module cleanly below `800 LOC`:

1. **`backend/app/db/repos/{worlds/read.py, characters.py}` & `backend/app/db/subrepos/{workspace_gm.py, facade.py}`:**
   - Add public repository helpers `count_campaigns_using_world(world_id: str) -> int` in `backend/app/db/repos/worlds/read.py` and `count_campaigns_using_character(character_id: str) -> int` in `backend/app/db/repos/characters.py` so `workspace_gm` never touches private `repo._connect()`.
   - Update `WorkspaceGmRepo.append_workspace_gm_message_pair(..., assistant_proposals: list[WorkspaceGmProposal] | None = None)` to persist `proposals_json`.
   - Add `get_workspace_gm_message(user_id: str, message_id: str) -> WorkspaceGmMessage | None` and `update_workspace_gm_message_proposals(user_id: str, message_id: str, proposals: list[WorkspaceGmProposal]) -> WorkspaceGmMessage | None` on `WorkspaceGmRepo`, and expose forwarding methods on `RepositorySubreposMixin` (`backend/app/db/subrepos/facade.py`).

2. **`backend/app/engine/workspace_gm/proposals_common.py`:**
   - Canonical SHA-256 snapshot hashers over the editable subset of `WorldRecord`, `CharacterRecord`, `PersonaRecord`, and `UserNoteRecord` (`json.dumps(..., sort_keys=True, ensure_ascii=False)`).
   - CoW usage resolution delegating to `repo.count_campaigns_using_world` / `repo.count_campaigns_using_character`.
   - Proposal budget enforcement (`MAX_CHANGES_PER_PROPOSAL`, no-op stripping when `before == after`), plus allowlisted `edited_values[change_id]` merge & validation helper for both scalar and `object` change items (stripping any non-allowlisted structural keys and running Pydantic markup sanitization).

3. **`backend/app/engine/workspace_gm/asset_proposals.py`:**
   - **World Patcher:**
     - `propose_asset_changes(kind="world", ...)` builds typed `WorkspaceGmChangeItem` entries for top-level `name`, `global_rules.*`, world `lore_nodes` (`add_item` / `update_item` / `remove_item`, categories `history|culture|faction|rumor|figure|threat|artifact`, non-empty `entity_tags`, no `is_secret` or `category="secret"`), existing `locations[id]` metadata/lore, and existing Level-1 (`depth == 1`) `containers[id]` metadata/lore.
     - Rejects unknown location/container IDs, `depth > 1` container lore edits, and any attempt to add/remove locations/containers or mutate `edges`, `props`, `media`, or coordinates.
     - `apply_world_proposal(...)` verifies `base_snapshot_hash` and `pending_deletion == False`, constructs a complete `WorldUpdatePayload` cloning `orig.containers`, `orig.locations` (preserving coordinates/props/anchors), and `orig.edges` verbatim while applying only selected `WorkspaceGmChangeItem` patches + validated inline overrides, and commits via `await repo.aupdate_world(world_id, payload, owner_id=user.id)`.
   - **Character Patcher:**
     - `propose_asset_changes(kind="character", ...)` supports scalar fields (`name`, `tagline`, `character_bio`, `species`, `sex`, `pronouns`, `age`, `core_persona`, `posture`, `visual_aesthetic`, `initial_message`, `creator`, `creator_notes`), `build_and_height` (metric cm), list chips (`distinctive_features`, `mannerisms`, `personality_traits`, `moral_code`, `quirks_flaws`, `communication_style`, `tags`), structured collections (`equipped`, `inventory` by `id`; `voice_anchors` via deterministic `va_<idx>` + exact `before` match; `memory_shards` via `shard.id or f"shard_idx_{idx}"`), and coupled `baseline_psyche` groups (`mood_block` `{mood_label, valence, arousal}`, `temperament.archetype`, `initial_worldview` `{benevolence, belonging, agency}`, `core_drive`, `core_fear`, `default_want`, `default_plan`, `default_objective` `{summary, deadline_cue}`).
     - `apply_character_proposal(...)` verifies `base_snapshot_hash`, `base_version`, and `pending_deletion == False`, preserves `world_id`, `portraits`, `gallery`, and `unsupported_fields` untouched, builds `CharacterUpdatePayload`, and commits via `await repo.aupdate_character(char_id, payload, owner_id=user.id)` (which handles atomic CoW forking, `character_versions` snapshotting, vector re-indexing, and `_reconcile_character_media_for_id`).
   - **Persona Patcher:**
     - `propose_asset_changes(kind="persona", ...)` enforces `not is_default_persona_id(persona.id)` and validates scalar/list fields (`age_is_secret` included) + `equipped`, `inventory`, and `lore_entries` (`add_item` / `update_item` / `remove_item`).
     - `apply_persona_proposal(...)` verifies `base_snapshot_hash` and `base_updated_at`, preserves `portrait_url`, `gallery`, `unsupported_fields`, builds `PersonaUpdatePayload`, and commits via `repo.update_persona(persona_id, payload, owner_id=user.id)`.

4. **`backend/app/engine/workspace_gm/note_proposals.py`:**
   - Rejects any `char_note_*` ID up front with a clear message instructing Neuromancer/user to edit `creator_notes` via `propose_asset_changes(kind="character")`.
   - Builds `create` or `update` `WorkspaceGmProposal` for `user_notes`.
   - `apply_note_proposal(...)` verifies `base_snapshot_hash` and `base_updated_at` (for `update`) and executes `repo.create_user_note(...)` or `repo.update_user_note(...)`.

5. **`backend/app/engine/workspace_gm/context_builder.py` & `tools.py` & `routers/workspace_gm.py`:**
   - Enrich `serialize_character_detail` (`equipped`/`inventory` with `{id, name, note, flags, lore_id}`, `voice_anchors` with `va_<idx>`, `memory_shards` with `shard.id or f"shard_idx_{idx}"`, plus `creator`), `serialize_persona_detail` (full item metadata + `age_is_secret`), and `serialize_world_overview` (`locations`/`depth == 1` containers summary/description/tags/starting_message/lore IDs) so sparse patch tools have exact target IDs without extra round trips.
   - Update `_WORKSPACE_GM_SYSTEM_PROMPT` and `WORKSPACE_GM_TOOLS_ADDENDUM` to describe `propose_asset_changes` and `propose_note_change` while stating that configuration changes remain explain-only until Phase 3 and writes happen only upon explicit user approval.
   - Stream `event: proposal` packets during `_run_tool_or_fallback`, enforce `MAX_PROPOSALS_PER_TURN = 3` and duplicate `(target_kind, target_id)` guard, return explicit `"proposal_staged"` acknowledgement from tools so 8B–12B models don't loop, persist proposals in `append_workspace_gm_message_pair`, and add `/proposals/{message_id}/{proposal_id}/apply` and `/dismiss` endpoints in `routers/workspace_gm.py`.

---

## 4. Frontend Module Architecture

To keep all files within CI code-size budgets (`<= 800 LOC` for non-grandfathered `.ts`/`.tsx`, `<=` baseline LOC for grandfathered modals, `<= 900 LOC` CSS partials):

- **`frontend/src/types/workspaceGm.ts` & `frontend/src/api/workspaceGm.ts`:**
  - Add matching TypeScript proposal types, `onProposal?: (proposal: WorkspaceGmProposal) => void` in `workspaceGmApi.streamWorkspaceGmChat`, and `applyWorkspaceGmProposal` / `dismissWorkspaceGmProposal` API methods.
- **`frontend/src/utils/workspaceGmProposalHelpers.ts` (Pure, Unit-Tested):**
  - Selection initialization (all pending items checked by default), toggle one / select all, inline override state helpers, human-readable diff preview formatting (`Before → After`), and `checkOpenModalDirtyConflict(proposal, openModals)` returning a clear blocking reason when the target modal is open & dirty (blocking **any** `note` `create`/`update` whenever `NotesModal` is open & `isDirty` because `NotesModal`'s `[selectedNoteId, isCreatingNew, notes]` effect resets drafts on `notes` refresh, and blocking Characters whenever `isDirty || viewingHistory`).
- **`frontend/src/hooks/useWorkspaceGmProposals.ts` & `useWorkspaceModalSync.ts`:**
  - `useWorkspaceGmProposals`: Encapsulates checklist selections, inline edits, apply/dismiss busy/error states, dirty-modal blocking check, and updates persisted `messages` in `useWorkspaceGm` without bloating `useWorkspaceGm.ts` (currently 746/800 LOC).
  - `useWorkspaceModalSync`: Encapsulates `dirtyByModal` (`world`, `character`, `persona`, `note`), `syncRevisionByModal`, `checkOpenModalDirtyConflict`, and `handleProposalApplied` (refreshing both `api.listWorlds()` and `api.listCharacters()` after World applies, preserving open modal state across CoW ID changes, bumping sync revision, and remapping `workspaceGm.activeContext`), keeping `App.tsx` (currently 778/800 LOC) and `AppModals.tsx` (currently 755/800 LOC) well below `800` LOC (extracting `AppAuthenticatedWorkspace` into `frontend/src/components/AppAuthenticatedWorkspace.tsx` if needed).
- **`frontend/src/components/workspaceGm/{WorkspaceGmProposalCard,WorkspaceGmChangeRow}.tsx`:**
  - `WorkspaceGmProposalCard`: Target badge, summary, CoW fork callout banner when `will_fork_cow` is true, item checklist, inline error/conflict banner, **Apply Selected** + **Dismiss** footer.
  - `WorkspaceGmChangeRow`: Renders Before → After diff and inline editors (`<input>` / `<textarea>` for strings/multiline, `TagChipsInput` for `string_list` so delimiter typing is never broken, structured subfield inputs for allowlisted `object` text/chip subfields).
- **`frontend/src/styles/05f-workspace-gm-proposals.css`:**
  - Dedicated `@layer features` stylesheet partial for proposal cards, diff panels (`before`/`after` subtle rose/emerald comparison bands), inline editors, and CoW notices. Registered in `frontend/src/styles.css` before `06a-inspector-panel-and-lore.css`, and added to `modalsCodexAndStylesDecomposition.test.tsx`.
- **Dirty-Modal Guard & Clean-Modal Auto-Sync (`AppModals.tsx` + 4 Asset Modals):**
  - Lift lightweight `onDirtyChange?: (dirty: boolean) => void` from `WorldInspectorModal`, `CharacterInspectorModal` (reporting `isDirty || viewingHistory`), `PersonaEditorModal`, and `NotesModal` into `useWorkspaceModalSync`.
  - Keep grandfathered LOC budgets strictly intact on `CharacterInspectorModal.tsx` (`<= 1047`), `PersonaEditorModal.tsx` (`<= 1426`), and `NotesDrawer.tsx` (`<= 974`, currently 974/974 — trim equal comment/blank lines when adding `onDirtyChange`).

---

## 5. Dependency & Layer Compliance

- **Backend `tach.toml`:** `proposals_common.py`, `asset_proposals.py`, and `note_proposals.py` live inside `app.engine.workspace_gm` and depend only on `app.db.repository`, `app.schemas.*`, `app.engine.*`, and `app.security.log_sanitize` — requiring zero `tach.toml` boundary changes.
- **Frontend `dependency-cruiser`:** Keep leaf types in `types/workspaceGm.ts`, pure logic in `utils/workspaceGmProposalHelpers.ts`, state hooks in `hooks/useWorkspaceGmProposals.ts`, and components in `components/workspaceGm/*` — zero hook-to-component imports and zero circular dependencies.
