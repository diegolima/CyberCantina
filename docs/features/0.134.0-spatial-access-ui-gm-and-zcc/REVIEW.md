---
feature: spatial-access-ui-gm-and-zcc
epic: spatial-access-and-locks
github_issue: 28
target_version: 0.134.0
document_type: review
status: completed
last_updated: 2026-12-14
---

# Pre-Implementation Architectural Review
## Spatial Access & Locks #2: Authoring UI, Map Visuals, GM Mode/GM Talk Controls, `.zcc` & Save-World

**Epic:** [Epic: Spatial Access & Locks](../../epics/spatial-access-and-locks.md) | **Issue:** [#28](https://github.com/diegolima/CyberCantina/issues/28)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Code-Size Budget Ceilings Across Target Files
- **Trap:** Several files and functions touched by Increment #2 sit directly at or near the CI budget limits enforced by `scripts/check_code_budgets.py`:
  - `frontend/src/components/map/MapLinkInspectorSection.tsx`: **1,195 LOC** (baseline cap `1,205`)
  - `frontend/src/components/map/MapPropsSection.tsx`: **987 LOC** (cap `987`, **0 headroom**)
  - `frontend/src/components/world/codexCharacter/CampaignCharacterInventoryTab.tsx`: **810 LOC** (cap `810`, **0 headroom**)
  - `frontend/src/components/character/CharacterInspectorModal.tsx`: **969 LOC** (cap `969`, **0 headroom**)
  - `frontend/src/components/world/CodexCharacterDetail.tsx`: **1,063 LOC** (cap `1,063`, **0 headroom**)
  - `frontend/src/hooks/useCampaignTurnActions.ts`: **826 LOC** (cap `826`, **0 headroom**)
  - `frontend/src/utils/movementHelpers.ts`: **1,027 LOC** (cap `1,027`, **0 headroom**)
  - `frontend/src/components/SpatialTopologyView.tsx`: **798 LOC** (only 2 lines below `800`)
  - `frontend/src/components/chat/GmTalkDrawer.tsx`: **790 LOC** (only 10 lines below `800`)
  - `frontend/src/hooks/useGmTalk.ts`: **932 LOC** (cap `932`, **0 headroom**)
  - `backend/app/routers/campaign_routes/crud_and_state.py`: **1,109 LOC** (cap `1,109`, **0 headroom**)
  - `backend/app/db/repos/character_versions.py`: **1,098 LOC** & `update_character`: **468 LOC** (both **0 headroom**)
  - `backend/app/routers/campaign_routes/gm_routes.py`: `stream_campaign_gm_chat` (**259/259** LOC) & `_sse_generator` (**219/219** LOC, **0 headroom**)
- **Mitigation:**
  - Extract new UI controls, resolvers, and action hooks into dedicated modules rather than expanding ratcheted files:
    - `frontend/src/components/ItemUnlockLinksPicker.tsx`
    - `frontend/src/components/map/BranchAccessControl.tsx`
    - `frontend/src/components/PlayerAccessOverridesPanel.tsx`
    - `frontend/src/components/chat/GmSpatialAccessProposalCard.tsx`
    - `frontend/src/hooks/useGmSpatialAccessProposals.ts`
    - `frontend/src/hooks/useSpatialAccessActions.ts` (avoiding `useCampaignTurnActions.ts`)
    - `frontend/src/utils/spatialAccessHelpers.ts` (housing `applyEdgeBlockOverrides` and `resolveUnitTraversableEdges` so zero-headroom `movementHelpers.ts` stays untouched)
  - In `CharacterInspectorModal.tsx`, move `selectedWorldArtifacts`/`Ids`/`TitleMap` derivation into `characterInspectorHelpers.ts` before passing `selectedWorld={selectedWorldObj}` into `CharacterInventoryTab.tsx`.
  - In `CodexCharacterDetail.tsx`, reuse existing `CodexCharacterScheduleContext` for `edgeBlockOverrides` + `onUpdatePlayerAccess` instead of adding new props/handlers directly to `CodexCharacterDetailProps`.
  - Group the Campaign Map resolver inputs into a single `spatialAccessContext` prop on `SpatialTopologyView.tsx` rather than adding 6+ individual props.
  - Extract `_sanitize_world_character_items` into `backend/app/db/repos/base.py` (shrinking `character_versions.py` and `update_character`), simplify `toggle_campaign_item_equip`'s `UNSET` forwarding dict in `crud_and_state.py` (shrinking below `1,109` LOC), consolidate `gm_routes.py`'s proposal state into `_GmTurnProposalBundle` + `.apply_event()` outside `stream_campaign_gm_chat` (shrinking both `259` and `219` functions), and place new backend repos/routes/tools/schemas in `campaign_spatial/access_overrides.py`, `gm_spatial_access_routes.py`, `gm_tools/spatial_access_tools.py`, and `schemas/gm_spatial_access.py`.

### 2. Dependency-Cruiser & `backend/tach.toml` Layer Boundaries
- **Trap:** `frontend/.dependency-cruiser.cjs` forbids runtime cycles (`no-circular`), forbids `src/hooks/` importing `src/components/` (`no-hooks-to-components`), and restricts `src/utils/` to `src/types/` and sibling `src/utils/` (`no-utils-local-upward`). Similarly, `backend/tach.toml` blocks lower layers from importing routers or sibling forbidden packages.
- **Mitigation:**
  - Put `spatialAccessHelpers.ts` in `frontend/src/utils/` (importing only from `src/types/` and `src/utils/`).
  - Put `ItemUnlockLinksPicker.tsx` and `PlayerAccessOverridesPanel.tsx` in `frontend/src/components/` so `map/`, `character/`, `world/codexCharacter/`, and `party/` can share them without introducing feature-to-feature cycles.
  - Keep `useGmSpatialAccessProposals.ts` in `frontend/src/hooks/` importing types strictly from `src/types/gm.ts` and `hooks/gmTalkTypes.ts`.
  - Keep `backend/app/schemas/gm_spatial_access.py` inside `app.schemas`, `access_overrides.py` inside `app.db`, `spatial_access_tools.py` inside `app.engine.gm_tools`, and `gm_spatial_access_routes.py` inside `app.routers` without adding new forbidden upward imports.

### 3. Spoiler Leakage Across 5 Distinct User-Facing Surfaces (`!unlock_lore`)
- **Trap:** Increment #2 introduces multiple read/write surfaces over `location_edges`, `edge_block_overrides`, and `GmSpatialAccessProposal`s. Undiscovered secret edges (`is_secret=True` not in `revealed_edge_ids`) or unreachable secret locations could leak through:
  1. `ItemUnlockLinksPicker` showing hidden secret corridors as selectable key targets,
  2. Campaign Map edge colors/tooltips (`Accessible` / `Branch-Unlocked`) leaking on hidden edges,
  3. `PlayerAccessOverridesPanel` or `TravelSettingsPanel` displaying standing/branch overrides touching hidden secret edges,
  4. `get_spatial_access`, `propose_spatial_access_change`, or previously generated `GmSpatialAccessProposal` history cards when GM Mode is toggled OFF later,
  5. `GET /api/campaigns/{id}/save-world-preview` (`branch_lock_changes`) or `POST /save-world` baking overrides on hidden secret edges while `!unlock_lore`.
- **Mitigation:**
  - Enforce spoiler filtering deterministically on **both** frontend components (using `unlockLore` + `revealedEdgeIds` / `resolveRevealedEdgePairs`) and backend endpoints/tools (`_BranchVisibility`, `is_edge_revealed`, `403` rejection on confirm if `!unlock_lore` or if any proposal item is `masked_secret`, and `mask_gm_spatial_access_proposals_for_player` on history load, SSE stream, and confirm responses).

### 4. `persona_id is None` Campaigns on Player Access & Persona Item Mutations
- **Trap:** Campaigns started without an attached `PersonaRecord` still use `persona_turn_states` keyed by `turn_id` (`v0.95.0`). Calling `update_campaign_player_bypass_links` or `mutate_campaign_persona_item(..., unlocks_links=...)` on a `persona_id is None` campaign could fail if it requires `campaign.persona_id`, or silently wipe `equipped_json` / `inventory_json` / `player_bypass_blocked_links_json` when inserting/updating `persona_turn_states`. Additionally, on the frontend, `CodexCharacterDetail.tsx` only renders `CampaignPersonaInventoryTab` when `persona != null`.
- **Mitigation:**
  - Route both `update_campaign_player_bypass_links` and `mutate_campaign_persona_item` strictly through `campaign.active_leaf_turn_id` -> `persona_turn_states`, preserving every sibling column (`equipped_json`, `inventory_json`, `physical_stance`, `physical_context`, `player_bypass_blocked_links_json`) regardless of whether `campaign.persona_id` is `None`.
  - Mount `PlayerAccessOverridesPanel` inside `PartyManagementModal` → `PlayerPartySection` (which renders on every campaign, including `persona_id is None`) in addition to `CampaignPersonaInventoryTab`.

### 5. CoW Bundled Cast Snapshot Bug (`cast_lifecycle.py:257`) & World-Switch Stale Links
- **Trap:** In `backend/app/db/repos/worlds/cast_lifecycle.py:200-258`, `_clone_single_bundled_member_conn` skips `_remap_character_items_for_world_update` whenever `remap_artifacts` is `False` (even when `loc_id_map`/`valid_edge_pairs` changed on a CoW graph clone), remaps `equipped_json` / `inventory_json` into JSON strings only, **and passes the un-remapped `cloned_draft.equipped` / `cloned_draft.inventory` into `_build_character_version_snapshot` at line 257**! Also, `update.py:118` → `update_graph.py` (`_replace_world_level_lore_and_remap_items_conn`) remaps `lore_id` and `default_routine`, while library characters' `unlocks_links` would become dangling if `loc_id_map` / `valid_edge_pairs` are not passed in, and switching/clearing a character's `world_id` in `characters.py` / `character_versions.py` does not yet prune `unlocks_links`.
- **Mitigation:**
  - Extend `_remap_character_items_for_world_update` (`base.py:204`) with optional `loc_id_map` / `valid_edge_pairs` and pass them from `update.py:118` → `_replace_world_level_lore_and_remap_items_conn` (`update_graph.py:501`) and from `_clone_single_bundled_member_conn` (`cast_lifecycle.py:202`, triggering remapping whenever `remap_artifacts or loc_id_map or valid_edge_pairs` while only rewriting `lore_id` when `remap_artifacts` is `True`). Pass the parsed remapped `equipped` / `inventory` lists into `cloned_draft` and `_build_character_version_snapshot`.
  - Extract a shared `_sanitize_world_character_items` helper in `base.py` (keeping `character_versions.py <= 1,098` LOC) and invoke it in `characters.py` and `character_versions.py` so `unlocks_links` are pruned against `target_world_id` valid edge pairs (`[]` when `world_id is None`), matching frontend `characterInspectorHelpers.ts`.

### 6. Partial State Corruption on Multi-Change GM Spatial Access Confirmations
- **Trap:** A single `GmSpatialAccessProposal` can bundle multiple changes (e.g., `world_unblocked` + `bind_item_key` + `actor_access_granted`). If changes are applied one-by-one in separate DB commits and the 3rd change fails validation (e.g., stale item ID or deleted NPC), the first 2 changes remain committed while the proposal stays `"pending"`.
- **Mitigation:**
  - Inside `POST /api/campaigns/{id}/gm/spatial-access-proposals/{proposal_id}/confirm`, execute **all** included changes inside a single transaction/connection (or validate every included change against the active leaf state up front before writing any DB mutation) so confirmation is all-or-nothing.

### 7. `.zcc` Import Remap Ordering & Unmapped Endpoint Retention
- **Trap:**
  1. `world_state_snapshots.edge_block_overrides_json` uses `"from_loc->to_loc"` string keys, and `ItemInstance.unlocks_links` / `LocationProp.unlocks_links` / `persona_turn_states.player_bypass_blocked_links_json` use `{from_location_id, to_location_id}` objects. If a location fails to import or an older character standalone export retained old world IDs, naive `.get(k, k)` fallback preserves foreign/broken IDs instead of pruning them.
  2. In `campaign_export.py:454`, the `gm_chat_messages` query explicitly enumerates columns — adding `spatial_access_proposals_json` to `gm_chat_messages` requires adding it to that `SELECT`, `campaign_ingest_state.py`, `campaign_remap_turns.py`, `gm_chat.py`, AND `backend/app/db/subrepos/facade.py`!
  3. In `ingest_worlds.py:465`, `campaign_ingest_structure.py:470`, and `seed.py:760`, `INSERT INTO location_props` uses explicit column lists that must include `unlocks_links_json`.
- **Mitigation:**
  - Perform strict remapping (`if src in id_remap and dst in id_remap` — prune otherwise; never fall back to raw foreign IDs) across `exporter.py`, `ingest_worlds.py`, `ingest_personas_characters.py`, `campaign_remap_core.py`, `campaign_ingest_structure.py`, `campaign_ingest_state.py`, `campaign_remap_turns.py`, and `seed.py`, and add round-trip `.zcc` tests asserting both valid remapping and broken-link/standalone-export pruning.

### 8. Frontend/Backend Effective-Access Drift & `travel_mode` / Escort Semantics
- **Trap:** If frontend `spatialAccessHelpers.ts` diverges from `backend/app/engine/spatial_access.py` on priority order, bidirectional matching, or escort rules, Campaign Map could display a door as `Accessible` while Zone 4 / Phase 5 treats it as `Blocked` (or vice versa).
- **Mitigation:**
  - Keep `spatialAccessHelpers.ts` a 1:1 pure port of `backend/app/engine/spatial_access.py` (including directed keys, priority order, and active player-party-only escort filter), and test identical scenarios in `spatialAccessHelpers.test.ts`.

### 9. `mechanicsCatalog.ts` Export Drift & CSS Audit Gates
- **Trap:** Editing `frontend/src/components/world/mechanics/mechanicsCatalog.ts` without running `npm --prefix frontend run mechanics:export` causes CI `mechanics:check` to fail; adding unlayered CSS, exceeding the `900` LOC CSS partial cap (e.g., `12b-codex-character-and-mechanics.css` is already `862/900` LOC), or leaving orphan classes causes `npm --prefix frontend run css:audit` / `check_code_budgets.py --check` to fail.
- **Mitigation:**
  - Place new CSS rules strictly inside existing low-utilization `frontend/src/styles/` partials — `06b-map-links-stance-and-schedule.css` (`736/900`), `13e-map-canvas-controls.css` (`473/900`), `07c-save-world-from-campaign.css` (`296/900`), `05c-gm-proposals-and-routing.css` (`641/900`) or a new `05h-gm-spatial-access-proposals.css` registered under `layer(features)` in `frontend/src/styles.css`, `07a-modals-forms-and-auth.css` (`636/900`), and `13a-parties-and-map-search.css` (`545/900`) — keeping every partial `<= 900` LOC, run `npm --prefix frontend run mechanics:export`, and run `mechanics:check`, `css:audit`, and `check_code_budgets.py --check` locally.

### 10. Save World Default Behavior, Delta Counts & Player-Mode Secret Baking
- **Trap:** Silently baking active branch `edge_block_overrides` into base `location_edges.is_blocked` on Save World violates the epic invariant that branch unlocks remain runtime-only by default. Conversely, if `bake_branch_lock_overrides=True` is sent in Player Mode (`!unlock_lore`), baking hidden secret-edge overrides the user could not preview would mutate hidden topology silently. Additionally, `compute_base_world_delta` (`save_from_campaign_materialize.py:400`) omits `unlocks_links` from its `base_props_map` fingerprint, missing prop key-link edits in preview counts.
- **Mitigation:**
  - Default `CampaignSaveWorldRequest.bake_branch_lock_overrides = False`.
  - Filter `branch_lock_changes` in `save-world-preview` for Player Mode visibility, include normalized `unlocks_links` in `compute_base_world_delta`'s prop comparison, and when `bake_branch_lock_overrides=True` with `!unlock_lore`, apply overrides only on player-visible edges (handling both `False` branch unlocks and `True` branch relocks across both `save_as` and `update_existing`).
