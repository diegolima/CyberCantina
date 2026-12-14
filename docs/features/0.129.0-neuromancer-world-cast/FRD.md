---
feature: neuromancer-world-cast
target_version: 0.129.0
document_type: frd
status: completed
last_updated: 2026-12-14
---

# Feature Requirements Document (FRD)
## Neuromancer Access to World-Bundled Characters (`world_bundled`)

**Status:** Completed (`0.129.0`)  
**Worktree:** `.worktrees/neuromancer-world-cast` (`feat/neuromancer-world-cast`)  
**Scope:**
- **Backend:** `backend/app/schemas/workspace_gm.py`, `backend/app/engine/workspace_gm/{character_lookup,mentions,context_builder,tool_schemas,tools,proposals_common,asset_proposals,character_proposals}.py`, `backend/app/routers/workspace_gm.py`, `backend/app/engine/gm_talk/{filtering_and_visibility,mentions,serialization,context_builder}.py`, `backend/app/engine/gm_tools/{world_and_turns,movement_queries,movement_proposals}.py`, `backend/app/routers/campaign_routes/gm_proposal_routes.py`, `backend/app/reference/game_mechanics_catalog.json`
- **Frontend:** `frontend/src/types/workspaceGm.ts`, `frontend/src/api/workspaceGm.ts`, `frontend/src/utils/{workspaceGmHelpers,workspaceGmProposalHelpers}.ts`, `frontend/src/hooks/{useModalDialog,useWorkspaceModalSync,useWorkspaceGm}.ts`, `frontend/src/components/workspaceGm/{WorkspaceGmMentionPopover,WorkspaceGmProposalCard,WorkspaceGmDrawer}.tsx`, `frontend/src/components/world/{WorldCastTab,WorldCastQuickEditor,WorldInspectorModal}.tsx`, `frontend/src/components/world/inspector/{useWorldInspectorState,worldInspectorActions}.ts`, `frontend/src/components/character/CharacterInspectorModal.tsx`, `frontend/src/components/{AppAuthenticatedWorkspace,AppModals}.tsx`, `frontend/src/components/world/mechanics/mechanicsCatalog.ts`, `frontend/src/styles/05e-workspace-gm-drawer.css`

---

## 1. Problem Statement & Architectural Boundary

World-bundled secondary characters (`character_scope = "world_bundled"`) live inside their parent World (`World Sheet -> Cast`) rather than the top-level Characters library. Currently, **Workspace Neuromancer** queries `repo.list_characters(owner_id=user.id)` (which defaults to `character_scope = "library"`), leaving bundled locals invisible to out-of-campaign inspection, `@mentions`, and `propose_asset_changes`, while `WorldCastTab`'s Full Sheet (`CharacterInspectorModal`) and `WorldCastQuickEditor` lack Neuromancer triggers and modal sync. Meanwhile, inside active campaigns, **Campaign GM Talk** exposes all enrolled `world_bundled` characters in `bundle.character_records` even when **GM Mode (`unlock_lore`) is OFF**, leaking un-met off-site locals that the Codex and composer `@` mentions already hide.

This feature resolves both halves along CyberCantina's established **Two-Neuromancer Boundary**:
1. **Workspace Neuromancer (outside campaigns):** Full read & edit-proposal parity for **existing** `world_bundled` characters (strictly edit-only; creation remains in Quick Add / Character Wizard).
2. **Campaign GM Talk (inside campaigns):** No mid-campaign character-sheet definition editing (preserving Copy-on-Write snapshot immutability). Instead, brings Campaign GM Talk into spoiler-correct parity with the Codex and composer `@` mentions for `world_bundled` characters—gating un-met off-site locals behind GM Mode (`unlock_lore = True`) while keeping present, met, and promoted locals accessible in Spoiler-Safe Mode.

---

## 2. Functional Requirements

### FR-1: World-Anchored Discovery & Compact 7-Tool Surface (Workspace Neuromancer)
- Keep the existing **7-tool** Workspace Neuromancer surface (`list_workspace_assets`, `get_asset`, `get_config_section`, `lookup_game_rules`, `propose_asset_changes`, `propose_note_change`, `propose_config_changes`) intact.
- **Catalog index (`_build_catalog_summary` in `context_builder.py`):**
  - Keep the top-level `Characters` line strictly `library`-only so bundled locals do not crowd out the 20-item catalog budget.
  - Append active bundled cast counts to Worlds (e.g. `World Name [world_id] (6 cast)` when `bundled_cast_count > 0`).
- **World cast inspection (`get_asset(kind="world", ...)` & world context serialization):**
  - `WorldRecord` only stores `bundled_cast_count` (not the cast records themselves). Update `serialize_world_overview(..., bundled_cast: Sequence[CharacterRecord] | None = None)` and pass `repo.list_world_cast(world.id, owner_id=user.id)` at **both** call sites (`_exec_get_asset(kind="world")` in `tools.py` and `_resolve_reference_block("world", ...)` in `context_builder.py`).
  - Include `bundled_cast_count` and bounded `sample_cast` entries in `section="overview"`.
  - Support `section="cast"` on `get_asset(kind="world", ...)` returning bounded summaries of that world's non-deleted `world_bundled` cast (`id`, `name`, `tagline`, `address_aliases`, `default_starting_location_id`, `default_starting_location_name`, `routine_stop_count`).
- **Character listing (`list_workspace_assets(kind="character", ...)`):**
  - Support optional `world_id` (accepting an active owned world ID **or** exact/partial owned world name) and `include_bundled` parameters on `list_workspace_assets`.
  - Default behavior without filters continues listing `library` characters cleanly; when `world_id` is supplied, list that world's non-deleted `world_bundled` cast (plus `library` characters linked to that world, clearly tagged); when `include_bundled=true`, include both scopes with `scope` (`"library" | "world_bundled"`), `world_id`, and `world_name` metadata.
  - Exclude any orphaned `world_bundled` rows whose parent world is missing or `pending_deletion` by intersecting against active owned worlds (`repo.list_worlds(owner_id=user.id)`).

### FR-2: World-Badged `@characters` Mentions & Disambiguated Lookup (Workspace Neuromancer)
- Extend `GET /api/workspace/gm/mentions` (`routers/workspace_gm.py`, `engine/workspace_gm/mentions.py`, `frontend/src/api/workspaceGm.ts`) to accept an optional `active_world_id` query parameter.
- Extend `WorkspaceGmActiveContext` (`backend/app/schemas/workspace_gm.py` & `frontend/src/types/workspaceGm.ts`) with optional backwards-compatible `world_id: str | None = None` and `world_name: str | None = None` fields (defaulting to `None` so existing `active_context_json` rows deserialize cleanly). `useWorkspaceGm.ts` derives `active_world_id` from `activeContext` whether a World or a bundled character is pinned, and `WorkspaceGmDrawer.tsx` displays `World Cast · <world_name>` in the pinned context pill when `world_name` is present.
- Include non-deleted `world_bundled` characters belonging to active owned worlds under the `characters` mention category (`kind="character"`), setting `badge="World Cast · <World Name>"` on `WorkspaceGmMentionCandidate` and matching search queries against `address_aliases` as well as `name`, `tagline`, and `species`.
- Update `WorkspaceGmMentionPopover.tsx` to render `item.badge ?? item.kind` (instead of hardcoded `{item.kind}`) so the `World Cast · <World Name>` badge is visible in autocomplete.
- Rank `library` characters ahead of `world_bundled` characters by default, or boost bundled cast belonging to `active_world_id` when a World Sheet (or bundled cast editor inside a World) is open/pinned.
- Upgrade character lookup via a shared helper (`backend/app/engine/workspace_gm/character_lookup.py`) used by `_exec_get_asset(kind="character")` (`tools.py`), `build_asset_proposal` (`asset_proposals.py`), and `_find_character_owned` (`character_proposals.py`), accepting optional `world_id` (ID or world name) on `get_asset` and `propose_asset_changes`:
  - Search across both `library` and `world_bundled` non-deleted owned characters (`character_scope=None`, intersected with active owned worlds for bundled cast).
  - An exact `id` match always resolves immediately.
  - If a name query matches multiple characters across library/worlds (e.g., two `"Bartender"` NPCs in different worlds), return a curated disambiguation error listing candidate `{id, name, scope, world_name}` entries so Neuromancer retries using the exact character `id`.

### FR-3: Full Editable Field Parity, `address_aliases` & Relaxed Starting Locations (Workspace Neuromancer)
- Reuse `propose_asset_changes(kind="character", ...)` and the shared Batched Checklist Proposal Card (`WorkspaceGmProposalCard`).
- Extend `WorkspaceGmProposal` (`backend/app/schemas/workspace_gm.py` & `frontend/src/types/workspaceGm.ts`) with optional backwards-compatible metadata fields (`target_scope: Literal["library", "world_bundled"] | None = None`, `target_world_id: str | None = None`, `target_world_name: str | None = None`, all defaulting to `None` for existing persisted `proposals_json` rows) so `WorkspaceGmProposalCard` displays a `World Cast · <World Name>` badge.
- **`address_aliases` support & preservation:**
  - Include `character_scope`, `world_name`, and `address_aliases` in `serialize_character_detail` (`context_builder.py`).
  - Include `address_aliases` in `compute_character_snapshot_hash` (`proposals_common.py`), `_LIST_FIELDS` (`character_proposals.py`), and `apply_character_proposal` (`character_proposals.py`, pre-populated from `orig.address_aliases` and normalized via `normalize_address_aliases` before validating `CharacterUpdatePayload`) so aliases can be inspected/edited and are never silently wiped to `[]` on save.
- **Relaxed `default_starting_location_id` for `world_bundled`:**
  - Update `_resolve_character_default_starting_location` (`character_proposals.py`) and `serialize_character_detail` (`context_builder.py`) so when `char.character_scope == "world_bundled"`, any active base location in `char.world_id` (including `is_starting_location = True` and ordinary unflagged rooms) is valid, selectable, and serialized in `available_character_starting_locations` / `default_starting_location_name`—matching `_validate_world_character_starting_location_id` (`character_clone_helpers.py`). Keep the strict `is_character_starting_location && !is_starting_location` rule for `library` characters.
- **Immutability & CoW safety:**
  - Keep `default_routine` read-only and preserved verbatim across proposals/applies.
  - Keep `world_id` and `character_scope` immutable (`_FORBIDDEN_FIELDS`).
  - Preserve CoW fork semantics (`await repo.aupdate_character(...)`, `_reconcile_character_media_for_id`, `count_campaigns_using_character`, stale-snapshot `HTTP 409 Conflict` including when a parent World CoW-forks and marks pre-fork bundled cast rows `pending_deletion = 1`).

### FR-4: Frontend UI Triggers, Context Stack, Nested Layering & Modal Sync (`WorldCastTab`)
- Wire `WorkspaceGmTriggerButton` into both:
  1. The bundled character's **Full Sheet modal** (`CharacterInspectorModal` header mounted by `WorldCastTab.tsx`), and
  2. **`WorldCastQuickEditor`** header when editing an existing saved cast member (`editingChar !== null`; omitted when creating a brand-new unsaved draft).
- **Pinning & context restoration:**
  - Clicking either trigger pins `{ kind: "character", id, label, world_id: world.id, world_name: world.name }` as `activeContext`.
  - Closing the nested Full Sheet or Quick Edit restores `activeContext` back to the parent **World** (`{ kind: "world", id: world.id, label: world.name }`) when `WorldInspectorModal` remains open, rather than clearing `activeContext` to `null`.
  - Honor `CharacterInspectorModal`'s `onSaved(updatedChar, closeModal = true)` contract in `WorldCastTab.tsx`: when `closeModal === false` (in-place "Save" without closing), keep Full Sheet open, update `fullSheetChar` to `updatedChar`, and remap `activeContext` if CoW-forked; when `closeModal === true`, close Full Sheet and restore parent World `activeContext`.
- **Dirty tracking & modal sync (`useWorkspaceModalSync` + `checkOpenModalDirtyConflict`):**
  - Add dirty-state computation (`isDirty` comparing live inputs + `pendingPortraitBlob` against initial `editingChar`) and `onDirtyChange` reporting to `WorldCastQuickEditor` for existing `editingChar`.
  - Register open/dirty bundled-character state (`fullSheetChar` including `viewingHistory`, or saved `editingChar` in Quick Edit) inside `OpenModalDirtyState.bundledCharacter` (including `worldId`).
  - `checkOpenModalDirtyConflict` must block:
    1. `target_kind === "character"` proposals matching the open dirty bundled character (`isDirty`), **and**
    2. `target_kind === "world"` proposals matching `openModals.bundledCharacter.worldId` while a nested bundled character editor is open & dirty (preventing `WorldInspectorModal` remount from destroying unsaved cast edits).
  - When clean, **Apply Selected** on a `world_bundled` character proposal (or parent World proposal) auto-refreshes `WorldCastTab`'s `castList`, updates open `fullSheetChar` / `editingChar` in place, bumps `bundledCastSyncRevision` on their `key` props so form fields re-hydrate cleanly (even on in-place edits where `id` does not change), remaps `activeContext`, and updates parent World `bundled_cast_count` without clobbering unsaved World Sheet edits.
- **Nested-modal drawer interoperability:**
  - Prevent double `padding-right` on nested `.modal-backdrop .modal-backdrop` (`05e-workspace-gm-drawer.css`) when `WorkspaceGmDrawer` is open on desktop (`>= 1100px`) and `WorldInspectorModal` + nested `CharacterInspectorModal` are stacked.
  - Extend `DialogStackEntry` / `UseModalDialogOptions` (`workspaceGmHelpers.ts` + `useModalDialog.ts`) with `allowCompanion?: boolean` (enabled on `WorldInspectorModal` and `CharacterInspectorModal`, omitted/false on confirmation dialogs) so keyboard `Tab` flows smoothly inside `WorkspaceGmDrawer` even when two base `allowCompanion` sheet modals are open.

### FR-5: Spoiler-Correct In-Campaign Visibility (Campaign GM Talk)
- Compute `visible_character_ids: set[str]` inside `_compute_branch_visibility` (`backend/app/engine/gm_talk/filtering_and_visibility.py`) by delegating to `filter_eligible_mention_characters` (`backend/app/engine/bundled_activation.py`):
  - **GM Mode OFF (`unlock_lore = False`):** Bundled characters are visible only if present at `active_location_id`, already met (`met_character_ids`), or promoted (in player's party or holding an active player appointment); un-met off-site `world_bundled` locals are excluded.
  - **GM Mode ON (`unlock_lore = True`):** All enrolled `world_bundled` characters are visible.
- Enforce `vis.visible_character_ids` consistently across all 7 Campaign GM Talk surfaces:
  1. `@characters` mentions (`backend/app/engine/gm_talk/mentions.py`), badging visible locals as `World Cast` alongside `Present` / `In Party` and indexing `address_aliases` in `extra_search`.
  2. Explicit `@` pin resolution (`backend/app/engine/gm_talk/serialization.py`).
  3. Off-screen travel & routes context block (`backend/app/engine/gm_talk/context_builder.py`), skipping hidden bundled solo characters and NPC-only parties whose members are all hidden when `unlock_lore = False` (and filtering hidden member names from mixed visible NPC parties).
  4. `get_campaign_entity(kind="character")` (`backend/app/engine/gm_tools/world_and_turns.py`).
  5. `get_movement_plans` (`backend/app/engine/gm_tools/movement_queries.py`), filtering hidden solo characters and hidden-only NPC parties (plus hidden members on mixed parties) when `unlock_lore = False`.
  6. `propose_movement_plan` (`backend/app/engine/gm_tools/movement_proposals.py`), filtering both target resolution (`_resolve_movement_unit`) and `meeting_with` attendee validation (`_build_validated_set_draft`) against visible characters/parties.
  7. `confirm_campaign_gm_movement_proposal` (`backend/app/routers/campaign_routes/gm_proposal_routes.py`), rejecting confirmation with `HTTP 403` / `HTTP 409` curated error when `unlock_lore = False` and the proposal targets a character hidden from `vis.visible_character_ids` (e.g., staged while GM Mode was ON and confirmed after toggling GM Mode OFF).
- When Campaign GM Talk inspects a visible `world_bundled` character, surface `character_scope = "world_bundled"` (`World Cast`) metadata and `address_aliases` in serialized character context/tool output (`_format_character_detail` / `_lookup_entity_character`).

### FR-6: Mechanics Catalog, Architecture Docs & Verification Gates
- Update `gm-neuromancer` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and regenerate `backend/app/reference/game_mechanics_catalog.json` (`npm --prefix frontend run mechanics:export`).
- Regenerate `docs/architecture/` (`scripts/generate_arch_docs.py`) and record planned sibling `../cybercantina-wiki` updates in `PLAN.md` for merge time.

---

## 3. Acceptance Criteria

1. Outside campaigns, `list_workspace_assets(kind="character", world_id=...)` / `include_bundled=True`, `get_asset(kind="world", section="cast")`, and `GET /api/workspace/gm/mentions` discover owned `world_bundled` characters (excluding archived-world orphans), keeping top-level `Characters` in the catalog index library-only while showing cast counts on Worlds and rendering `World Cast · <World Name>` badges in `WorkspaceGmMentionPopover` and `WorkspaceGmProposalCard`.
2. Ambiguous name lookups across library/world characters return a structured disambiguation error listing candidate IDs, scopes, and world names, while exact IDs (or `world_id`-scoped queries) resolve cleanly.
3. Proposing and applying edits to a `world_bundled` character via `propose_asset_changes(kind="character", ...)` preserves `character_scope = "world_bundled"`, `world_id`, and `default_routine`, supports reading and editing `address_aliases` (never wiping them), validates `default_starting_location_id` against any active base location in the parent world (while keeping `library` characters strict), reconciles media on CoW forks, and returns `HTTP 409` if the character or parent world changed/forked after proposal creation; legacy `proposals_json` / `active_context_json` rows without new fields load cleanly.
4. `WorldCastTab`'s Full Sheet modal (`CharacterInspectorModal`) and `WorldCastQuickEditor` (for saved `editingChar`) display `WorkspaceGmTriggerButton`, pin that character with parent World context, honor `onSaved(..., closeModal=false)`, restore the parent World active context on close, block `/apply` for both matching bundled-character proposals and parent-World proposals when Full Sheet (`isDirty || viewingHistory`) or Quick Edit is dirty, auto-refresh `castList` / `fullSheetChar` / `editingChar` / `bundled_cast_count` when clean, and keep desktop `padding-right` and companion `Tab` focus working smoothly alongside `WorkspaceGmDrawer`.
5. Inside campaigns with GM Mode OFF (`unlock_lore = False`), un-met off-site `world_bundled` characters do not appear in Campaign GM Talk `@characters` mentions, `@` pin resolutions, off-screen travel context, `get_campaign_entity`, `get_movement_plans`, or `propose_movement_plan` (including `meeting_with` attendees and mixed-party member lists), and `confirm_campaign_gm_movement_proposal` rejects confirming a proposal targeting a now-hidden bundled local; present, met, or promoted locals remain accessible. Enabling GM Mode (`unlock_lore = True`) unlocks all enrolled `world_bundled` locals with `World Cast` metadata and `address_aliases`.
6. All backend (`ruff`, `pyright`, `tach`, `pytest`), frontend (`eslint`, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`), `check_code_budgets.py --check`, and `generate_arch_docs.py --check` checks pass.
