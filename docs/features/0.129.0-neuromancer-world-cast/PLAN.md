---
feature: neuromancer-world-cast
target_version: 0.129.0
document_type: plan
status: completed
last_updated: 2026-12-14
---

# Implementation Plan
## Neuromancer Access to World-Bundled Characters (`world_bundled`)

**Worktree:** `.worktrees/neuromancer-world-cast` (`feat/neuromancer-world-cast`)

---

## Stage 0: Feature Package & Approval Gate
- [x] Create isolated worktree `.worktrees/neuromancer-world-cast` (`feat/neuromancer-world-cast`)
- [x] Author & audit `FRD.md`
- [x] Author & audit `REVIEW.md`
- [x] Author & audit `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Workspace Neuromancer Shared Lookup, Discovery & Mentions
- [x] Extend `backend/app/schemas/workspace_gm.py` with optional backwards-compatible fields (all defaulting to `None`):
  - `WorkspaceGmActiveContext`: `world_id: str | None = None`, `world_name: str | None = None`
  - `WorkspaceGmMentionCandidate`: `badge: str | None = None`
  - `WorkspaceGmProposal`: `target_scope: Literal["library", "world_bundled"] | None = None`, `target_world_id: str | None = None`, `target_world_name: str | None = None`
- [x] Create `backend/app/engine/workspace_gm/character_lookup.py` as the single source of truth for Workspace Neuromancer character access (keeping `tools.py`, `mentions.py`, and `character_proposals.py` under `<= 800` LOC):
  - `list_owned_active_worlds_map(repo, user_id)` returning active owned `{world.id: world}`
  - `resolve_world_filter(worlds_by_id, world_query)` matching world ID or exact/partial world name
  - `list_accessible_characters(repo, user_id, *, include_bundled=True, world_id=None)` fetching `character_scope=None` and intersecting `world_bundled` rows with active owned worlds (excluding archived-world orphans)
  - `resolve_owned_character(repo, user_id, id_or_name, *, world_id=None)` where exact `id` always wins, and ambiguous name matches raise a structured `AmbiguousCharacterLookupError` listing candidate `{id, name, scope, world_id, world_name}`
- [x] Update `backend/app/engine/workspace_gm/mentions.py` and `backend/app/routers/workspace_gm.py` (`GET /api/workspace/gm/mentions` accepting optional `active_world_id`) to include active-world `world_bundled` characters badged `World Cast · <World Name>`, match `address_aliases`, and rank `library` first (or boost `active_world_id` bundled cast)
- [x] Update `backend/app/engine/workspace_gm/context_builder.py`:
  - Keep `_build_catalog_summary` top-level `Characters` line `library`-only while appending active bundled cast counts on Worlds (`(N cast)` when `bundled_cast_count > 0`)
  - Update `serialize_world_overview(..., bundled_cast: Sequence[CharacterRecord] | None = None)` with `bundled_cast_count` + `sample_cast` in `overview` and new `section="cast"`, and pass `repo.list_world_cast(world.id, owner_id=user.id)` in `_resolve_reference_block("world", ...)`
  - Enrich `serialize_character_detail` with `character_scope`, `world_name`, `address_aliases`, and scope-aware `available_character_starting_locations` / `default_starting_location_name` (all active base rooms when `character_scope == "world_bundled"`)
- [x] Update `backend/app/engine/workspace_gm/tool_schemas.py` and `tools.py`:
  - Add optional `world_id` and `include_bundled` to `list_workspace_assets`
  - Add `section="cast"` and optional `world_id` to `get_asset`
  - Add optional `world_id` to `propose_asset_changes` and forward it in `_exec_proposal_tool`
  - Pass `bundled_cast` in `_exec_get_asset(kind="world")` and delegate `_exec_get_asset(kind="character")` to `character_lookup.py` (returning curated disambiguation guidance on `AmbiguousCharacterLookupError`)
- [x] Add Stage 1 unit & router tests (`backend/tests/test_workspace_gm_world_cast.py`) and run `ruff check`, `pyright`, and targeted `pytest`

---

## Stage 2: Backend Workspace Neuromancer Bundled Character Proposals & Applier
- [x] Update `backend/app/engine/workspace_gm/proposals_common.py` (`compute_character_snapshot_hash` including `address_aliases`)
- [x] Update `backend/app/engine/workspace_gm/asset_proposals.py` (`build_asset_proposal` accepting & forwarding optional `world_id: str | None = None` for `kind="character"`)
- [x] Update `backend/app/engine/workspace_gm/character_proposals.py`:
  - Delegate `_find_character_owned` to `character_lookup.resolve_owned_character(..., world_id=world_id)`, translating `AmbiguousCharacterLookupError` to a curated `ProposalValidationError`
  - Add `address_aliases` to `_LIST_FIELDS` and `apply_character_proposal` (pre-populated from `orig.address_aliases` and normalized via `normalize_address_aliases`) so aliases are editable and never wiped on save
  - Branch `_resolve_character_default_starting_location` on `char.character_scope == "world_bundled"` to allow any active base location in `char.world_id` (while preserving strict `is_character_starting_location && !is_starting_location` checks for `library` characters)
  - Populate `target_scope`, `target_world_id`, and `target_world_name` on emitted `WorkspaceGmProposal`s while keeping `world_id`, `character_scope`, and `default_routine` preserved/immutable
- [x] Extend `backend/tests/test_workspace_gm_world_cast.py` and `test_workspace_gm_router.py` covering `address_aliases` preservation & edits, bundled vs. library starting-location rules, ambiguous-name disambiguation, archived-world orphan exclusion, CoW fork + media reconciliation, parent-World CoW fork `409 Conflict`, legacy `proposals_json` / `active_context_json` backwards compatibility, and zero raw `str(exc)` leakage

---

## Stage 3: Backend Campaign GM Talk Spoiler-Correct Visibility Gating (All 7 Sites)
- [x] Update `backend/app/engine/gm_talk/filtering_and_visibility.py`:
  - Compute `visible_character_ids: set[str]` in `_compute_branch_visibility` via `filter_eligible_mention_characters` (`app.engine.bundled_activation`)
  - Add shared helper for filtering NPC parties & party member lists when `unlock_lore = False` (hide parties whose members are all hidden un-met locals; mask hidden members on mixed parties)
- [x] Enforce `vis.visible_character_ids` across all 7 Campaign GM Talk surfaces:
  1. `backend/app/engine/gm_talk/mentions.py` (`World Cast` badge + `address_aliases` in `extra_search`)
  2. `backend/app/engine/gm_talk/serialization.py` (`_serialize_pinned_mention` gating + `character_scope` & `address_aliases` in `_format_character_detail`)
  3. `backend/app/engine/gm_talk/context_builder.py` (off-screen NPC parties & solo `character_states` filtering)
  4. `backend/app/engine/gm_tools/world_and_turns.py` (`_lookup_entity_character` gating + `character_scope` & `address_aliases`)
  5. `backend/app/engine/gm_tools/movement_queries.py` (`_tool_get_movement_plans` solo characters & NPC parties / mixed-party member filtering)
  6. `backend/app/engine/gm_tools/movement_proposals.py` (`_tool_propose_movement_plan` passing filtered `visible_char_records` and visible `parties` into `_resolve_movement_unit` and `_build_validated_set_draft` so `meeting_with` attendees are gated too)
  7. `backend/app/routers/campaign_routes/gm_proposal_routes.py` (`confirm_campaign_gm_movement_proposal` rejecting confirmation with curated `HTTP 403` / `HTTP 409` when `not unlock_lore` and the proposal target character is not in `vis.visible_character_ids`)
- [x] Add backend tests (`backend/tests/test_gm_talk_world_cast_visibility.py`) covering all 7 sites (plus mixed NPC parties and confirm rejection after GM Mode toggle OFF) under `unlock_lore=False` and `unlock_lore=True`

---

## Stage 4: Frontend Types, API, Companion Dialog Stack, Modal Sync & Drawer/Popover/Card UI
- [x] Update `frontend/src/types/workspaceGm.ts` (`WorkspaceGmActiveContext.world_id`/`world_name`, `WorkspaceGmMentionCandidate.badge`, `WorkspaceGmProposal.target_scope`/`target_world_id`/`target_world_name`) and `frontend/src/api/workspaceGm.ts` (optional `active_world_id` on `searchWorkspaceGmMentions`)
- [x] Fix nested-modal drawer interoperability:
  - Update `frontend/src/utils/workspaceGmHelpers.ts` (`DialogStackEntry.allowCompanion?: boolean`, `shouldAllowCompanionTabPassthrough` allowing Tab passthrough across stacked `allowCompanion` sheet modals while still trapping confirmation dialogs) and `frontend/src/hooks/useModalDialog.ts` (`allowCompanion?: boolean`)
  - Update `frontend/src/styles/05e-workspace-gm-drawer.css` to add `.app-shell--workspace-gm-open .modal-backdrop .modal-backdrop { padding-right: 0; }` inside `@media (min-width: 1101px)` (preventing double right-padding caused by `backdrop-filter: blur(4px)` creating a fixed containing block)
- [x] Update `frontend/src/utils/workspaceGmProposalHelpers.ts` (`OpenModalDirtyState.bundledCharacter?: { isOpen: boolean; entityId: string | null; worldId: string | null; isDirty: boolean }`; `checkOpenModalDirtyConflict` blocking **both** matching `character` proposals and matching parent `world` proposals when `bundledCharacter.isDirty` is true) and `frontend/src/hooks/useWorkspaceModalSync.ts` (bundled-character open/dirty registration, `bundledCharacter` & `worldCast` sync revisions + `lastBundledCharacterSync` payload, handling `world_bundled` applies cleanly) + wire into `frontend/src/components/AppAuthenticatedWorkspace.tsx`
- [x] Update `frontend/src/hooks/useWorkspaceGm.ts` (derive `active_world_id` from `activeContext` in mention search, staying strictly `<= 800` LOC — extract helper if needed), `WorkspaceGmMentionPopover.tsx` (render `item.badge ?? item.kind`), `WorkspaceGmDrawer.tsx` (render `World Cast · <world_name>` in pinned context pill), and `WorkspaceGmProposalCard.tsx` (render `World Cast · <target_world_name>` badge)
- [x] Add/update Vitest unit tests (`workspaceGmHelpers.test.ts`, `workspaceGmProposalHelpers.test.ts`, `workspaceGmProposalsUi.test.tsx`) and verify `tsc` / `vitest` / `css:audit` pass at Stage 4 boundary

---

## Stage 5: Frontend `WorldCastTab`, `WorldCastQuickEditor` & `WorldInspectorModal` Triggers, Dirty Tracking & Context Restoration
- [x] Pass `allowCompanion: true` to `useModalDialog` in `frontend/src/components/world/inspector/useWorldInspectorState.ts` and `frontend/src/components/character/CharacterInspectorModal.tsx`
- [x] Update `frontend/src/components/world/inspector/worldInspectorActions.ts`, `WorldInspectorModal.tsx`, and `AppModals.tsx` (keeping all files `<= 800` LOC) to pass `renderBundledCharWorkspaceGmTrigger`, `onRestoreWorldWorkspaceGmContext`, `onBundledCharModalStateChange`, `bundledCastSyncRevision`, and `lastBundledCharacterSync` into `WorldCastTab`
- [x] Update `frontend/src/components/world/WorldCastQuickEditor.tsx`:
  - Add dirty-state tracking (`isDirty` comparing current form values + `pendingPortraitBlob` against initial `editingChar`) and `onDirtyChange` callback
  - Add optional `workspaceGmTrigger?: React.ReactNode` prop rendered in the header strictly when `editingChar !== null`
- [x] Update `frontend/src/components/world/WorldCastTab.tsx`:
  - Mount `WorkspaceGmTriggerButton` in nested `CharacterInspectorModal` header and `WorldCastQuickEditor` header (for existing `editingChar`), pinning `{ kind: "character", id, label, world_id: world.id, world_name: world.name }`
  - Key nested `CharacterInspectorModal` by `${fullSheetChar.id}:${bundledCastSyncRevision}` and `WorldCastQuickEditor` by `${editingChar?.id ?? "new-cast"}:${bundledCastSyncRevision}` so clean in-place and CoW-forked applies re-hydrate immediately
  - Honor `CharacterInspectorModal`'s `onSaved(updatedChar, closeModal = true)` (`closeModal === false` updates `fullSheetChar` and remaps `activeContext` while staying open; `closeModal === true` closes and restores parent World `activeContext`)
  - Restore parent World `activeContext` when Quick Edit closes or cancels
  - Report open/dirty bundled-character state (`fullSheetChar` including `viewingHistory`, or `editingChar` in Quick Edit) to `useWorkspaceModalSync` (clearing on close/unmount), and sync `castList`, `fullSheetChar`/`editingChar`, and `bundled_cast_count` (via `onWorldMutated`) when `lastBundledCharacterSync` or `worldCast` revision increments without clobbering unsaved World Sheet edits
- [x] Add Vitest UI & CSS regression tests in `frontend/src/components/__tests__/worldCastNeuromancerUi.test.tsx`

---

## Stage 6: Mechanics Catalog, Architecture Docs & Full Verification Suite
- [x] Update `gm-neuromancer` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and run `npm --prefix frontend run mechanics:export` (`backend/app/reference/game_mechanics_catalog.json`)
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run backend verification: `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check && .venv/bin/pytest tests`
- [x] Run frontend verification: `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] Run code-size budget & architecture freshness checks: `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned Sibling Wiki Updates (Deferred Until Merge Time)
To avoid cross-worktree collisions in `../cybercantina-wiki`, apply and commit these updates on `master` at merge time:
- **`Authoring-Worlds-Characters-and-Personas.md`:** Document inspecting and proposing edits to existing World-Bundled Cast via Workspace Neuromancer (from `World Sheet -> Cast -> Full Sheet` or `Quick Edit`, `@characters` world-badged mentions, `address_aliases`, and parent-World context restoration; noting creation stays in Quick Add / Character Wizard).
- **`Playing-Directing-and-Mechanics.md`:** Document Workspace Neuromancer's world-cast editing parity and Campaign GM Talk's GM Mode visibility rules for un-met vs. met/present/promoted world-bundled locals.
- **`First-Campaign-and-Interface-Tour.md`:** Mention the Neuromancer button inside World Cast's Full Sheet and Quick Edit headers alongside the docked Workspace Neuromancer drawer.
