---
feature: inventory-directives-passage-picker
target_version: TBD
document_type: plan
status: in_progress
last_updated: 2026-12-17
---

# Implementation Plan
## Inventory UX: `+Bind` Styling, Passage Map Picker & Item Directives

**Status:** Implemented & Verified — Pending Merge (`TBD`)
**Branch:** `feat/inventory-directives-passage-picker`

---

## Phase 1: Backend Schema, Migration & Persistence Layer
- [x] Add `directives: str` (`default=""`, `max_length=300`, sanitized via `sanitize_character_markup(..., single_line=True)`) to:
  - `backend/app/schemas/character/items_and_markup.py` (`ItemInstance`)
  - `backend/app/schemas/persona.py` (`PersonaItemInstance`)
  - `backend/app/schemas/world/entities.py` (`LocationProp` + `LocationProp.to_item_instance`)
  - `backend/app/schemas/turn/pre_turn.py` (`SpawnedLocationProp` inherits from `LocationProp`)
- [x] Add `directives TEXT NOT NULL DEFAULT ''` to `location_props` in `backend/app/db/schema.sql`, register `("directives", "TEXT NOT NULL DEFAULT ''")` in `backend/app/db/migrations/legacy_columns.py`, and create `backend/app/db/migrations/versions/m0019_item_directives.py`.
- [x] Update campaign API request schemas and route forwarders:
  - `backend/app/routers/campaign_routes/schemas_and_gate.py` (`ItemEquipToggleRequest`, `PersonaItemActionRequest`)
  - `backend/app/routers/campaign_routes/crud_and_state.py` (`toggle_campaign_item_equip`: add `"directives"` inline to tuple on line 830—**0 net LOC delta** for 1060/1060 ratchet)
  - `backend/app/routers/campaign_routes/persona_routes.py` (`mutate_campaign_persona_item`)
- [x] **Budget pre-step for `backend/app/db/repos/campaign_lore_items/persona_items.py` (796/800 LOC):** Extract a small item-update/backfill helper (into a sibling helper or compact shared logic) so `persona_items.py` stays `<= 800` LOC after adding `directives`.
- [x] Update repositories, prop diff checks, SQL `location_props` queries, ZCC ingest, and item lifecycle mappers to read/write/preserve `directives`:
  - `backend/app/db/repos/campaign_lore_items/{items,persona_items,props}.py` (include `clean_prop.directives != base_match.directives` in `props.py`'s `changed` check, plus empty-metadata & backfill checks)
  - `backend/app/db/repos/worlds/save_from_campaign_materialize.py` (include `p.directives` in the prop diff fingerprint tuple)
  - `backend/app/db/repos/worlds/{create,read,update_graph,save_from_campaign}.py`, `backend/app/db/repos/campaign_map_update.py`, `backend/app/db/seed.py`
  - `backend/app/db/repos/base.py` (`_overlay`), `backend/app/db/repos/turns/{props_and_hydration,post_clerk}.py` (`post_clerk._overlay`)
  - `backend/app/services/zcc/{ingest_worlds,campaign_ingest_structure}.py`
  - `backend/app/engine/{prop_spawn,clerk/item_transfers,clerk/spatial_access_mutations,clerk/fog_of_war_updates}.py`, `backend/app/routers/campaign_routes/turn_exec/phase1_to_3.py`
- [x] Update Workspace GM Talk character item validation in `backend/app/engine/workspace_gm/character_proposal_collections.py` (`_validate_item` allowed keys + `directives` sanitization; keep `unlocks_links` out of scope and `world_proposals.py` props read-only).
- [x] Add backend unit tests covering schema coercion/sanitization, migration `m0019`, prop SQL round-trip & diff detection, transfers/drops/claims, CoW forks, `.zcc` import/export, and Workspace GM Talk `directives` edits.
- [x] **Phase 1 Verification Gate:**
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest` on targeted schema, migration, repo, ZCC, and Workspace GM tests
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`

## Phase 2: LLM Prompt Injection (Phase 3 Cognition + Zone 4 Ephemeral)
- [x] Create `backend/app/engine/context/item_directives.py` with pure helpers (`format_npc_item_directives_lines`, `format_npc_item_directives_block`) sanitizing tags via `sanitize_character_markup(..., single_line=True)` and returning empty string/list when no held items have `directives`. Re-export from `backend/app/engine/context/__init__.py` and `backend/app/engine/phase2_context.py` (satisfying `tach.toml`).
- [x] **Budget pre-step for ratcheted engine files:**
  - Extract a small cohesive helper out of `backend/app/engine/cognition/runner.py::run_character_cognition_agent` (523/523 LOC; file 1012/1012 LOC) into `cognition/heuristics.py` or a private helper in a sibling module so `runner.py` stays `<= 1012` LOC and `run_character_cognition_agent` stays `<= 523` LOC.
  - Extract a small helper out of `backend/app/engine/context/zone4_ephemeral.py::build_zone4_ephemeral_tail_frame` (519/519 LOC; file 792/800 LOC) and keep `prompt_blocks.py` (797/800 LOC) `<= 800` LOC (e.g. placing shared co-present formatting helpers in `context/item_directives.py`).
- [x] Wire **Phase 3 Cognition** injection (always active for held NPC items, bypassing mention-matching and working-window dedup; excluded when `character.id == primary_target_id`):
  - `backend/app/engine/cognition/runner.py`
  - `backend/app/engine/cognition/remote_comms.py`
  - `backend/app/engine/cognition/threshold.py`
- [x] Wire **Zone 4 Ephemeral (Phase 4 Prose)** injection across all NPC prompt surfaces (excluded on Narrator/Solo turns and when `character.id == primary_target_id`):
  - `backend/app/engine/context/zone4_ephemeral.py` (active NPC speaker `<item_directives>`)
  - `backend/app/engine/context/prompt_blocks.py::format_zone4_co_present_section` (co-present NPCs in `<other_characters_in_room>`)
  - `backend/app/engine/context/remote_comms.py::format_zone4_remote_comms_block` (off-site `<remote_participant>`)
  - `backend/app/engine/context/threshold.py::_format_threshold_participant_entry` (locked-in `<threshold_participant>`)
- [x] Verify `directives` never enters Zone 1 static blocks, `item_lore.py`, or `Known Player Facts & Secrets`.
- [x] Add backend engine tests for standard/remote/threshold Cognition, Zone 4 active speaker + co-present + remote + threshold NPCs, POV-dormant guard, Narrator/Solo exclusion, and player-held / unclaimed-prop dormancy.
- [x] **Phase 2 Verification Gate:**
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest` on context & cognition tests
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`

## Phase 3: Frontend `+Bind` / `BranchAccessControl` Styling + Passage Map Picker
- [x] Fix broken `ui-btn ui-btn-ghost ui-btn-compact` buttons in:
  - `frontend/src/components/ItemUnlockLinksPicker.tsx` → `.btn .btn-sm` + `.item-unlock-links-add-btn` in `frontend/src/styles/07a-modals-forms-and-auth.css` (788/900 LOC)
  - `frontend/src/components/map/BranchAccessControl.tsx` → `.btn .btn-xs` + `.branch-access-actions` in `frontend/src/styles/06b-map-links-stance-and-schedule.css`
- [x] **Budget pre-step for `MapPropsSection.tsx` (935/935 LOC):** Extract `frontend/src/components/map/MapPropEditorCard.tsx` for the World-Editor prop card markup so `MapPropsSection.tsx` shrinks cleanly below 800 LOC before threading `allContainers` and `directives`.
- [x] Create `frontend/src/components/map/passagePickerHelpers.ts` (container-grouped passage options, Fog-of-War edge/location filtering, edge/bundle/room matching, override toggle & direction helpers).
- [x] Upgrade `frontend/src/components/ItemUnlockLinksPicker.tsx`:
  - Add optional `containers`, `visitedLocationIds`, `playerLocationId` props.
  - Render `<optgroup>` container-grouped candidate options when `containers` is available.
  - Render **"Pick on Map"** button whenever `!disabled && visibleEdgeSet.length > 0` (outside `candidateEdges.length > 0`).
- [x] Create `frontend/src/components/map/MapPassagePickerModal.tsx` (styles in `frontend/src/styles/13e-map-canvas-controls.css`, 473/900 LOC) reusing `SpatialTopologyCanvas`:
  - Pass `isMutatingLocked={true}` (disables double-click inline distance edit), `selectedEdgeState={{ kind: "bundle", edgeIds: stagedMatchedEdgeIds }}`, `spatialAccessContext` for staged key preview, and `pickerMode={true}` + `onPickerLocationClick`.
  - Support direct edge clicks (`onSelectEdgePair`), bundle/room/search passage inspection, selection tray (`↔` / `→` / remove), **"Apply Bindings"**, and hidden secret override preservation.
- [x] Thread `containers` across all 6 `ItemUnlockLinksPicker` call sites:
  - `CharacterInventoryTab.tsx` (`selectedWorld.containers`)
  - `CampaignCharacterItemEditForm.tsx` (via `CampaignCharacterInventoryTab.tsx` ← `CodexCharacterDetail.tsx` using `scheduleContext?.containers`, **0 net LOC delta** on `CodexCharacterDetail.tsx`)
  - `PersonaInventoryItemCard.tsx` (via `CampaignPersonaInventoryTab.tsx` ← `CodexCharacterDetail.tsx` using `scheduleContext?.containers`)
  - `SpatialTopologyView.tsx` → `TopologyDetailsRegion.tsx` → `MapDetailsDrawer.tsx` → `LocationInspectorFooterSections.tsx` → `MapPropsSection.tsx` → `MapPropCampaignForm.tsx` (`allContainers`)
  - `PartyManagementModal.tsx` → `PlayerPartySection.tsx` → `PlayerAccessOverridesPanel.tsx` (`containers`)
- [x] Add frontend Vitest tests for `passagePickerHelpers`, `MapPassagePickerModal`, `ItemUnlockLinksPicker` (grouped options, styled `+ Bind`, `"Pick on Map"` visible when all candidates bound, Player Mode secret masking), and `BranchAccessControl` button classes.
- [x] **Phase 3 Verification Gate:**
  - `npm --prefix frontend test` + `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)` + `npm --prefix frontend run css:audit` + `backend/.venv/bin/python scripts/check_code_budgets.py --check`

## Phase 4: Frontend Item `Directives` UI & GM-Mode Gating
- [x] Update leaf TS types & preservation helpers:
  - `frontend/src/types/{character,persona,world}.ts`
  - `frontend/src/components/CampaignModalsHost.tsx` (`modalPersonaTurnState` lines 126–145: forward `directives: it.directives ?? ""`)
  - `frontend/src/components/character/characterInspectorHelpers.ts` (`sanitizeInspectorItemsForSave`)
  - `frontend/src/components/persona/personaEditorHelpers.ts` (`cleanPersonaItemsForSave` preserves `directives`)
  - `frontend/src/components/world/codexCharacter/inventoryHelpers.ts` (`buildItemEditDraft` / `validateItemUpdateDraft`)
- [x] Add `Directives` UI (collapsed indicator pill + expanded `0/300` textarea) with strict visibility gating & Hidden-Directives Preservation Invariant:
  - `frontend/src/components/character/CharacterInventoryTab.tsx` (always visible & editable)
  - `frontend/src/components/map/{MapPropsSection,MapPropEditorCard,MapPropCampaignForm}.tsx` (always visible in editor; in campaign visible/editable only when `unlockLore` is true; preserve existing `directives` when hidden)
  - `frontend/src/components/world/codexCharacter/{CampaignCharacterInventoryTab,CampaignCharacterItemEditForm}.tsx` (hidden when `!unlockLore`; on active possessed POV actor in GM Mode, hidden when empty and shown as `"NPC Directives (dormant while player-held)"` when non-empty; **omit `directives` from update payload when hidden**)
  - `frontend/src/components/world/codexCharacter/{CampaignPersonaInventoryTab,PersonaInventoryItemCard}.tsx` (hidden when `!unlockLore`; in GM Mode hidden when empty and shown as `"NPC Directives (dormant while player-held)"` when non-empty; **omit `directives` from update payload when hidden**)
  - `frontend/src/components/world/CodexCharacterDetail.tsx` (pass `isPlayerControlledActor` / `activePovActorId` at 0 net LOC delta)
  - Keep omitted from `PersonaEditorModal.tsx` while preserving `directives` via `cleanPersonaItemsForSave`.
- [x] Add frontend Vitest tests verifying Player Mode vs. GM Mode visibility, possessed-POV dormancy display, and regression tests confirming Player-Mode edits to name/note/flags do not wipe hidden `directives`.
- [x] **Phase 4 Verification Gate:**
  - `npm --prefix frontend test` + `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)` + `backend/.venv/bin/python scripts/check_code_budgets.py --check`

## Phase 5: In-App Codex, Architecture Docs & Full Verification
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` to document NPC Item Directives and the Passage Map Picker, and run `node frontend/scripts/export-mechanics-catalog.mjs` to sync `backend/app/reference/game_mechanics_catalog.json`.
- [x] Run full backend checks inside `.worktrees/inventory-directives-passage-picker`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
- [x] Run full frontend checks inside `.worktrees/inventory-directives-passage-picker`:
  - `npm --prefix frontend run lint`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
  - `npm --prefix frontend run mechanics:check`
  - `npm --prefix frontend run arch:check`
  - `npm --prefix frontend run css:audit`
  - `npm --prefix frontend run build && npm --prefix frontend test`
- [x] Run code-size budget & architecture doc checks:
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned `../cybercantina-wiki` Updates (Apply & Commit at Merge Time)
- **`Authoring-Worlds-Characters-and-Personas.md`:** Document container-grouped passage bindings + `"Pick on Map"` (`MapPassagePickerModal`) for item/prop keys, and the new `Directives` field in Library Character and World Prop editors.
- **`Live-Inspector-Map-and-Timeline.md`:** Document `"Pick on Map"` in Campaign Inventory, Campaign Props, and Standing Passage Clearances, plus GM Mode visibility rules for Item Directives (hidden in Player Mode; dormant badge/editor on player-held items when already populated).
- **`Playing-Directing-and-Mechanics.md`:** Explain how holder-only NPC Item Directives steer NPC behavior across turns, remain dormant while held by the player or dropped as room props, and transfer losslessly.
