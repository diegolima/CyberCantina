---
feature: neuromancer-world-cast
target_version: 0.129.0
document_type: review
status: completed
last_updated: 2026-12-14
---

# Pre-Implementation Review: Traps, Risks & Mitigations
## Neuromancer Access to World-Bundled Characters (`world_bundled`)

**Worktree:** `.worktrees/neuromancer-world-cast` (`feat/neuromancer-world-cast`)

---

### Trap 1: Silent `address_aliases` Data Loss in `apply_character_proposal`
- **Reality in codebase:** `backend/app/engine/workspace_gm/character_proposals.py` constructs `data` and validates `CharacterUpdatePayload` without an `"address_aliases"` key, while `backend/app/db/repos/character_versions.py:423-424` writes `payload.address_aliases` unconditionally (not gated on `"address_aliases" in payload.model_fields_set`). Any Workspace Neuromancer edit on a `world_bundled` character would silently wipe `address_aliases` to `[]`.
- **Mitigation:** Add `address_aliases` to `serialize_character_detail`, `compute_character_snapshot_hash` (`proposals_common.py`), `_LIST_FIELDS` (`character_proposals.py`), and `apply_character_proposal` (pre-populating `list(orig.address_aliases)` and normalizing via `normalize_address_aliases`).
- **Verification:** Tests edit non-alias fields on a bundled character with existing aliases and assert aliases survive intact, plus explicit `address_aliases` patch & inline-edit tests.

### Trap 2: Library-Only `default_starting_location_id` Validation & Serialization Mismatch
- **Reality in codebase:** `_resolve_character_default_starting_location` (`character_proposals.py:298-305`) and `serialize_character_detail` (`context_builder.py:207-215`) enforce the `library` character rule (`is_character_starting_location = True` and `not is_starting_location`), whereas `_validate_world_character_starting_location_id` (`character_clone_helpers.py:77-82`) allows `world_bundled` characters to start at **any** active base location in `world_id`.
- **Mitigation:** Branch on `char.character_scope == "world_bundled"` in both `serialize_character_detail` and `_resolve_character_default_starting_location` so any active base location in `char.world_id` is listed and accepted for bundled characters while preserving strict character-starting-room checks for `library` characters.
- **Verification:** Tests assert `world_bundled` characters accept `is_starting_location=True` and ordinary base rooms via `propose_asset_changes`, while `library` characters still reject them.

### Trap 3: Ambiguous Name Collisions & Archived-World Orphan Bundled Rows
- **Reality in codebase:** `_find_by_id_or_name` (`tools.py`) and `_find_character_owned` (`character_proposals.py`) pick the first matching character by name. Because bundled locals commonly share generic names across worlds (e.g., `"Bartender"`, `"Guard"`), querying by name when expanding scope to `character_scope=None` risks inspecting or proposing edits to the wrong world's NPC. Additionally, `repo.list_characters(owner_id=user.id, character_scope=None)` returns `world_bundled` rows whose parent world was marked `pending_deletion=1` or archived if pruning hasn't finished yet.
- **Mitigation:** Centralize lookup in `backend/app/engine/workspace_gm/character_lookup.py` (`list_accessible_characters`, `resolve_owned_character`, `resolve_world_filter`): intersect `world_bundled` rows against active owned worlds (`repo.list_worlds(owner_id=user.id)`), always resolve exact `id` immediately, and detect multiple name matches (unless narrowed by `world_id`) to raise/return a curated disambiguation error listing candidate `{id, name, scope, world_name}` entries. Keep `_build_catalog_summary`'s top-level `Characters` line `library`-only to prevent crowding.
- **Verification:** Tests with duplicate names across two worlds (and library + world), `world_id` filtering (by ID and world name), and soft-deleted parent worlds verify exact `id` succeeds, ambiguous names return disambiguation metadata, and archived-world orphans are excluded.

### Trap 4: Parent-World CoW Fork Invalidating Bundled Cast IDs
- **Reality in codebase:** When a World referenced by an active campaign CoW-forks (`update_world` / `aupdate_world`), `cast_lifecycle.py` clones bundled cast members onto brand-new character IDs and marks the pre-fork bundled rows `pending_deletion = 1`. Any pending Workspace Neuromancer proposal targeting the pre-fork bundled character ID (or an open pinned `activeContext`) becomes stale.
- **Mitigation:** Keep `pending_deletion` + `base_snapshot_hash` optimistic concurrency checks in `/apply` returning `HTTP 409 Conflict` with a curated message, and ensure `useWorkspaceModalSync` refreshes open `WorldCastTab` cast lists (via `worldCast` sync revision) after both bundled-character and parent-World applies.
- **Verification:** Test simulating a parent World CoW fork between bundled-character proposal creation and `/apply` asserts `HTTP 409` and zero unintended writes.

### Trap 5: Nested Modal Sync, Dirty-Guard Blindness, `onSaved` Clobbering & World-Remount Data Loss
- **Reality in codebase:**
  1. `WorldCastTab.tsx` mounts `<CharacterInspectorModal key={fullSheetChar.id}>` without `onDirtyChange`, `workspaceGmTrigger`, or a `syncRevision` key, and its `onSaved` callback unconditionally closes Full Sheet (`setFullSheetChar(null)`) even when `CharacterInspectorModal` invokes `onSaved(updatedChar, false)` for an in-place Save.
  2. `WorldCastQuickEditor.tsx` currently has zero dirty-state tracking or `onDirtyChange` callback.
  3. `useWorkspaceModalSync` only tracks top-level `inspectingCharacter` in `AppModals.tsx` and only calls library-only `api.listCharacters()`.
  4. Applying a **World** proposal while `WorldInspectorModal` is clean (`worldDirty = false`) but a nested Full Sheet or Quick Edit is dirty would bump `syncRevisions.world`, remount `WorldInspectorModal`, and silently wipe unsaved cast edits!
- **Mitigation:**
  - Add dirty-state tracking + `onDirtyChange` + `workspaceGmTrigger` (only when `editingChar !== null`) to `WorldCastQuickEditor.tsx`.
  - Lift/register `openModals.bundledCharacter` (`{ isOpen, entityId, worldId, isDirty }`) and `syncRevisions.bundledCharacter` / `syncRevisions.worldCast` / `lastBundledCharacterSync` into `useWorkspaceModalSync`.
  - In `checkOpenModalDirtyConflict`, block **both** matching `target_kind === "character"` proposals AND `target_kind === "world"` proposals matching `openModals.bundledCharacter.worldId` whenever the nested bundled editor is dirty (or `viewingHistory`).
  - Handle `target_scope === "world_bundled"` (or `updated_asset.character_scope === "world_bundled"`) in `handleProposalApplied` by updating `lastBundledCharacterSync` and bumping `bundledCharacter` / `worldCast` revisions; key `CharacterInspectorModal` and `WorldCastQuickEditor` with `bundledCastSyncRevision` so clean in-place edits re-hydrate too.
  - Honor `onSaved(updatedChar, closeModal = true)` in `WorldCastTab.tsx` (keeping Full Sheet open when `closeModal === false` and remapping `activeContext`), and restore parent World `activeContext` when Full Sheet or Quick Edit closes.
- **Verification:** Vitest unit tests in `workspaceGmProposalHelpers.test.ts` (dirty Full Sheet, `viewingHistory`, dirty Quick Edit, and World-proposal blocking while nested cast editor is dirty) plus `worldCastNeuromancerUi.test.tsx`.

### Trap 6a: Nested `.modal-backdrop` Double Right-Padding (`backdrop-filter` Containing Block)
- **Reality in codebase:** `07a-modals-forms-and-auth.css:8` sets `backdrop-filter: blur(4px)` on `.modal-backdrop`, which creates a new `position: fixed` containing block in browsers. Consequently, `.app-shell--workspace-gm-open .modal-backdrop` (`05e-workspace-gm-drawer.css:386-389`) applies `padding-right: calc(var(--workspace-gm-width, 420px) + 12px)` **twice** when `CharacterInspectorModal`'s `.modal-backdrop` is mounted inside `WorldInspectorModal`'s `.modal-backdrop`—squishing the nested Full Sheet modal by `~864px` on desktop (`>= 1100px`).
- **Mitigation:** Add `.app-shell--workspace-gm-open .modal-backdrop .modal-backdrop { padding-right: 0; }` inside `@media (min-width: 1101px)` in `frontend/src/styles/05e-workspace-gm-drawer.css`.
- **Verification:** CSS audit (`npm --prefix frontend run css:audit`) and CSS/UI regression assertion in `worldCastNeuromancerUi.test.tsx`.

### Trap 6b: `shouldAllowCompanionTabPassthrough` Breaks Keyboard `Tab` in Docked Drawer Over Nested Modals
- **Reality in codebase:** `frontend/src/utils/workspaceGmHelpers.ts:320-333` only permits `WorkspaceGmDrawer` companion Tab passthrough when `nonCompanionCount <= 1`. When `WorldInspectorModal` + nested `CharacterInspectorModal` + `WorkspaceGmDrawer` are all open, `nonCompanionCount === 2`, causing `useModalDialog.ts:140-143` to yank `Tab` focus out of `WorkspaceGmDrawer` back into `CharacterInspectorModal`.
- **Mitigation:** Add `allowCompanion?: boolean` to `DialogStackEntry` (`workspaceGmHelpers.ts`) and `UseModalDialogOptions` (`useModalDialog.ts`), set `allowCompanion: true` on `WorldInspectorModal` (`useWorldInspectorState.ts`) and `CharacterInspectorModal.tsx` (leaving confirmation/alert dialogs `false`), and update `shouldAllowCompanionTabPassthrough` to allow passthrough when all open non-companion entries have `allowCompanion === true`.
- **Verification:** Unit tests in `workspaceGmHelpers.test.ts` covering stacked `[world_modal(allowCompanion), workspace_gm(companion), full_sheet(allowCompanion)]` (passes through) vs. `[..., confirm_dialog(allowCompanion=false)]` (still traps Tab).

### Trap 7: Campaign GM Talk Pre-Existing Spoiler Leak Across 7 Sites & Mixed NPC Parties
- **Reality in codebase:** `bundle.character_records` includes all enrolled `world_bundled` characters regardless of `met_character_ids`, so Campaign GM Talk currently exposes un-met off-site locals even when `unlock_lore = False` across `gm_talk/mentions.py`, `gm_talk/serialization.py`, `gm_talk/context_builder.py`, `gm_tools/world_and_turns.py`, `gm_tools/movement_queries.py`, `gm_tools/movement_proposals.py` (both unit resolution and `meeting_with` attendees), and `routers/campaign_routes/gm_proposal_routes.py` (`confirm_campaign_gm_movement_proposal`, if GM Mode was toggled OFF after staging a proposal).
- **Mitigation:** Compute `vis.visible_character_ids` once inside `_compute_branch_visibility` via `filter_eligible_mention_characters` (`bundled_activation.py`), add a shared party-visibility helper filtering NPC parties whose members are all hidden (and stripping hidden member names/IDs on mixed parties), enforce `vis.visible_character_ids` across all 7 sites, and surface `character_scope`/`address_aliases` for visible locals.
- **Verification:** Backend tests in `test_gm_talk_world_cast_visibility.py` cover all 7 sites (plus mixed NPC parties and `confirm_campaign_gm_movement_proposal` after toggling GM Mode OFF) under both `unlock_lore=False` and `unlock_lore=True`.

### Trap 8: Tight Code-Size Budgets (`<= 800` LOC)
- **Reality in codebase:** `scripts/check_code_budgets.py --check` enforces `<= 800` LOC on non-grandfathered `.py`/`.ts`/`.tsx` files and `<= 150` LOC per Python function. Current baselines are tight: `useWorkspaceGm.ts` (794/800), `AppModals.tsx` (774/800), `WorkspaceGmDrawer.tsx` (740/800), `movement_proposals.py` (725/800), `gm_talk/context_builder.py` (679/800), `workspace_gm/tools.py` (657/800), `character_proposals.py` (630/800).
- **Mitigation:** Extract shared backend lookup logic into `backend/app/engine/workspace_gm/character_lookup.py` (keeping `tools.py`, `mentions.py`, and `character_proposals.py` lean), keep edits in `useWorkspaceGm.ts` (6 lines left!) and `AppModals.tsx` ultra-minimal or extract a small helper hook/module (`worldCastSyncHelpers.ts`) if needed, keep all Python functions `<= 150` LOC, and run `scripts/check_code_budgets.py --check` after backend and frontend stages.
- **Verification:** `backend/.venv/bin/python scripts/check_code_budgets.py --check` passes cleanly.

### Trap 9: Persisted `proposals_json` / `active_context_json` Backwards Compatibility & Error Hygiene
- **Reality in codebase:** Existing SQLite rows in `workspace_gm_messages.proposals_json` and `active_context_json` will not contain any new fields added to `WorkspaceGmProposal` (`target_scope`, `target_world_id`, `target_world_name`) or `WorkspaceGmActiveContext` (`world_id`, `world_name`), and all REST/SSE handlers must obey `py/stack-trace-exposure` and `py/log-injection` rules.
- **Mitigation:** Default all new Pydantic fields (`badge`, `world_id`, `world_name`, `target_scope`, `target_world_id`, `target_world_name`) to `None`, sanitize logged IDs via `sanitize_log_value`, and return only curated error strings.
- **Verification:** Deserialization test with legacy `proposals_json` / `active_context_json` payloads lacking new fields + negative error-leak assertions.

### Trap 10: `WorldRecord` Has No Cast List & `WorkspaceGmMentionPopover` Hardcodes `{item.kind}`
- **Reality in codebase:**
  1. `serialize_world_overview(world, ...)` (`workspace_gm/context_builder.py:111`) accepts only `WorldRecord` (not `repo`), and `WorldRecord` stores only `bundled_cast_count`—not cast members. It is called from both `tools.py:_exec_get_asset` and `context_builder.py:_resolve_reference_block`.
  2. `WorkspaceGmMentionPopover.tsx:153` renders `<span className="gm-mention-kind-badge">{item.kind}</span>`, ignoring any `badge` property on `WorkspaceGmMentionCandidate`.
- **Mitigation:** Add `bundled_cast: Sequence[CharacterRecord] | None = None` to `serialize_world_overview` and pass `repo.list_world_cast(world.id, owner_id=user.id)` at both `_exec_get_asset` and `_resolve_reference_block`; update `WorkspaceGmMentionPopover.tsx:153` to render `item.badge ?? item.kind`.
- **Verification:** Tests verify both `get_asset(kind="world", section="cast")` and pinned-world `_resolve_reference_block` include cast summaries, and Vitest SSR test confirms `WorkspaceGmMentionPopover` renders `World Cast · <World Name>`.
