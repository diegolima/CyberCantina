---
feature: inventory-directives-passage-picker
target_version: 0.140.0
document_type: review
status: completed
last_updated: 2026-12-17
---

# Pre-Implementation Architectural Review
## Inventory UX: `+Bind` Styling, Passage Map Picker & Item Directives

**Reviewer:** Staff Engineer Adversarial Audit
**Branch:** `feat/inventory-directives-passage-picker`

---

## 1. CSS Cascade, `@layer` Rules & Sibling Styling Trap

- **Finding:** `ItemUnlockLinksPicker.tsx` (`+ Bind`) and `BranchAccessControl.tsx` (`Unlock`, `Lock`, `Reset`) both use nonexistent classes `ui-btn ui-btn-ghost ui-btn-compact`.
- **Verified CSS Partials & Headroom (`<= 900` LOC budget):**
  - `frontend/src/styles/07a-modals-forms-and-auth.css`: **788 / 900 LOC** — room for small `+ Bind` / `"Pick on Map"` row styles under `.item-unlock-links-*`.
  - `frontend/src/styles/06b-map-links-stance-and-schedule.css`: contains `.branch-access-actions` (line 834) for `BranchAccessControl`.
  - `frontend/src/styles/13e-map-canvas-controls.css`: **473 / 900 LOC** — plenty of headroom for all `MapPassagePickerModal` modal/tray/inspector styles.
- **Mitigation:**
  - Replace `ui-btn*` with `.btn .btn-sm` (`ItemUnlockLinksPicker`) and `.btn .btn-xs` (`BranchAccessControl`), put modal styles in `13e-map-canvas-controls.css`, avoid `!important`, and run `npm --prefix frontend run css:audit` + `check_code_budgets.py --check`.

---

## 2. Ratcheted Code-Size Ceilings & `tach.toml` Module Boundaries

- **Verified Hard Ratchet Ceilings (`scripts/code_budget_baseline.json`):**
  Several files in scope are already at or just below their ratcheted ceiling (`800` LOC default or baseline cap, `150` LOC Python function or baseline cap). Adding net lines without pre-extraction will **fail CI** (`check_code_budgets.py --check`):
  - `backend/app/engine/cognition/runner.py`: **1012 / 1012 LOC** (`run_character_cognition_agent` is **523 / 523 LOC**)
  - `backend/app/engine/context/zone4_ephemeral.py`: **792 / 800 LOC** (`build_zone4_ephemeral_tail_frame` is **519 / 519 LOC**)
  - `backend/app/engine/context/prompt_blocks.py`: **797 / 800 LOC** (only 3 lines of headroom!)
  - `backend/app/db/repos/campaign_lore_items/persona_items.py`: **796 / 800 LOC** (only 4 lines of headroom!)
  - `backend/app/routers/campaign_routes/crud_and_state.py`: **1060 / 1060 LOC** (0 lines of headroom)
  - `frontend/src/components/map/MapPropsSection.tsx`: **935 / 935 LOC** (0 lines of headroom)
  - `frontend/src/components/world/CodexCharacterDetail.tsx`: **1060 / 1060 LOC** (0 lines of headroom)
- **Concrete Budget Mitigations (wired into `PLAN.md`):**
  1. **`MapPropsSection.tsx`:** Extract `frontend/src/components/map/MapPropEditorCard.tsx` before adding `containers` and `directives`, dropping `MapPropsSection.tsx` well below 800 LOC.
  2. **`persona_items.py`:** Extract a small helper (e.g. `_build_updated_persona_item` or item metadata diff helper) to a sibling helper or compact existing code so `persona_items.py` stays `<= 800` LOC.
  3. **`runner.py`, `zone4_ephemeral.py`, `prompt_blocks.py`:** Put shared item-directive formatting in `backend/app/engine/context/item_directives.py`, keep `runner.py` / `zone4_ephemeral.py` / `prompt_blocks.py` changes to 1-line helper calls (extracting a small cohesive helper out of `run_character_cognition_agent` and `build_zone4_ephemeral_tail_frame` / `prompt_blocks.py` first so net LOC stays `<=` baseline).
  4. **`crud_and_state.py` & `CodexCharacterDetail.tsx`:** Keep 0 net LOC delta (modify existing inline tuples/prop lists on single lines).
  5. **`MapPassagePickerModal.tsx`:** Extract pure filtering, container grouping, room/bundle edge lookup, and override-toggle logic into `frontend/src/components/map/passagePickerHelpers.ts` so `MapPassagePickerModal.tsx` stays well under ~500 LOC.
- **Layer Boundaries (`tach.toml` & `.dependency-cruiser.cjs`):**
  - Per `backend/tach.toml`, `app.engine.cognition` depends on `app.engine.phase2_context`, **not** directly on `app.engine.context`. Therefore `backend/app/engine/context/item_directives.py` must be re-exported via `app.engine.context.__init__` and `app.engine.phase2_context` so `cognition/*` imports it cleanly via `app.engine.phase2_context`.
  - Keep `directives` purely on leaf `schemas/` and `types/` modules with zero upward imports.

---

## 3. `SpatialTopologyCanvas` Safety, Cross-Container Bundles & Empty-Candidate Edge Case

- **Traps & Mitigations:**
  1. **Double-Click Inline Distance Editor Trap:** In `useCanvasPointerGestures.ts` (`openEdgeEditor`, lines 537–544), double-clicking a non-aggregated edge opens `setInlineEdgeEdit(...)` whenever `!isMutatingLocked`. `MapPassagePickerModal` **must** pass `isMutatingLocked={true}` to `SpatialTopologyCanvas` so double-clicking edges never attempts to mutate edge distances.
  2. **All-Passages-Already-Bound Trap:** If `"Pick on Map"` were rendered inside `candidateEdges.length > 0`, users could not open the map picker when all passages are already bound. Render `"Pick on Map"` whenever `!disabled && visibleEdgeSet.length > 0`.
  3. **Cross-Container Bundles & Multi-Exit Rooms:** `projectTopologyForDepth` collapses cross-container edges into supernode bundles. Wire **three** complementary selection gestures in `MapPassagePickerModal`:
     - `onSelectEdgePair(edgeId)` → toggles single visible edge immediately.
     - `onSelectEdgeBundle(edgeIds)` + `pickerMode={true}` / `onPickerLocationClick(locId)` → populates an in-modal **Passage Inspector** listing all eligible `LocationEdge`s in that bundle or attached to that room.
     - Search (`filterAndRankMapSearchResults`) → focuses room/container and opens its attached passages in the inspector.
  4. **Visual Selection Highlighting:** Pass `selectedEdgeState={{ kind: "bundle", edgeIds: stagedMatchedEdgeIds }}` and `spatialAccessContext` (`playerItems: [{ name: "Selected Key", unlocks_links: stagedVisible }]`) to highlight staged passages with zero changes to `SpatialTopologyCanvas.tsx` or `CanvasEdgesLayer.tsx`.
  5. **Secret / Fog-of-War Preservation:** Filter `locations`, `containers`, and `edges` identically to `MapLocationPickerModal` + `ItemUnlockLinksPicker` when `!unlockLore`, and commit `[...stagedVisible, ...hiddenSecretOverrides]` so Player Mode never deletes unrevealed secret bindings.

---

## 4. Persistence, Diff Detection, Workspace GM & Frontend Mappers

- **Verified SQL, Diff & Constructor Sites (every one wired in `PLAN.md`):**
  - **Prop diff checks (silent drop trap if missed):**
    - `backend/app/db/repos/campaign_lore_items/props.py` (`changed = ...` comparison vs `base_match` must include `clean_prop.directives != base_match.directives`).
    - `backend/app/db/repos/worlds/save_from_campaign_materialize.py` (prop diff fingerprint tuple must include `p.directives`).
  - **SQL `location_props` reads/writes:**
    - `db/repos/worlds/{create,read,update_graph,save_from_campaign}.py`, `db/repos/campaign_map_update.py`, `db/seed.py`, `services/zcc/{ingest_worlds,campaign_ingest_structure}.py`.
  - **Explicit item/prop constructors & CoW overlays:**
    - `LocationProp.to_item_instance` (`schemas/world/entities.py`), `engine/clerk/{item_transfers,spatial_access_mutations,fog_of_war_updates}.py`, `engine/prop_spawn.py`, `routers/campaign_routes/turn_exec/phase1_to_3.py`, `db/repos/turns/{props_and_hydration,post_clerk}.py` (`post_clerk._overlay`), `db/repos/base.py` (`_overlay`).
  - **Workspace GM Talk (`backend/app/engine/workspace_gm/`):**
    - `character_proposal_collections.py`: `_validate_item` filters keys via an explicit tuple `("name", "note", "flags", "lore_id")`; add `"directives"` and sanitize it.
    - `world_proposals.py`: `props` are explicitly read-only (`world_proposals.py:76,83,484`); do not add prop mutations there.
  - **Frontend mappers (silent strip trap if missed):**
    - `CampaignModalsHost.tsx` (`modalPersonaTurnState`, lines 126–145): explicitly reconstructs `PersonaItemInstance` objects from possessed-POV leaf states—must forward `directives: it.directives ?? ""`.
    - `characterInspectorHelpers.ts` (`sanitizeInspectorItemsForSave`) & `personaEditorHelpers.ts` (`cleanPersonaItemsForSave`): preserve and trim/slice `directives` to 300 chars.

---

## 5. Prompt Injection, Co-Present Zone 4 Parity & Hidden-Directives Preservation

- **Co-Present & Remote/Threshold Zone 4 Gap (fixed):**
  - Injecting directives only into `<character_equipment_and_goals>` in `zone4_ephemeral.py` misses co-present NPCs (Phase 4 prose depicts all present NPCs, and Cognition feeds multiple characters). Zone 4 must render held NPC item directives for:
    1. Active NPC speaker (`zone4_ephemeral.py`)
    2. Co-present NPCs (`prompt_blocks.py::format_zone4_co_present_section`)
    3. Remote-comms NPCs (`context/remote_comms.py::format_zone4_remote_comms_block`)
    4. Threshold NPCs (`context/threshold.py::_format_threshold_participant_entry`)
  - All four + all three Cognition runners (`cognition/{runner,remote_comms,threshold}.py`) skip directives when `character.id == primary_target_id` (possessed POV).
- **Hidden-Directives Preservation Trap (fixed):**
  - If `CampaignCharacterInventoryTab` or `PersonaInventoryItemCard` sent `directives: ""` when the Directives field is hidden (Player Mode, or empty player/POV item in GM Mode), editing an item's name or note would overwrite and destroy the GM's hidden directives!
  - **Fix:** Omit `directives` from update payloads whenever the Directives editor is hidden so the backend leaves `directives=UNSET`; for full-list saves (`MapPropsSection`, `cleanPersonaItemsForSave`, `sanitizeInspectorItemsForSave`), preserve existing `directives` untouched.
- **Prompt Hygiene:**
  - `directives` never enters Zone 1 static context, `item_lore.py`, `is_lore_substantively_in_working_window`, `pack_recalled_items_to_budget`, or `Known Player Facts & Secrets`.

---

## 6. Vitest & Clean-Room TypeScript Constraints

- `frontend/package.json` runs Vitest in a Node-only environment without `jsdom` or `@types/node`.
- All new frontend unit tests must use pure helper assertions and `ReactDOMServer.renderToStaticMarkup` with zero static `node:*` imports.
- Verify TypeScript with `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)` after each frontend phase.
