---
feature: spatial-access-ui-gm-and-zcc
epic: spatial-access-and-locks
github_issue: 28
target_version: 0.134.0
document_type: plan
status: completed
last_updated: 2026-12-14
---

# Implementation Plan — Spatial Access & Locks #2: Authoring UI, Map Visuals, GM Mode/GM Talk Controls, `.zcc` & Save-World

**Epic:** [Epic: Spatial Access & Locks](../../epics/spatial-access-and-locks.md) | **Issue:** [#28](https://github.com/diegolima/CyberCantina/issues/28)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/spatial-access-ui-gm-and-zcc` (`feat/spatial-access-ui-gm-and-zcc`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Item `unlocks_links` Mutations, World/CoW Remapping & GM Access Endpoints
*(Keep zero-headroom targets within baseline caps: `character_versions.py <= 1098` & `update_character <= 468`, `crud_and_state.py <= 1109`; new `.py` files `<= 800` LOC and every function `<= 150` LOC.)*

- [x] **Campaign Item `unlocks_links` Mutations & Secret Guard:**
  - Add `unlocks_links: list[MovementLinkOverride] | None = None` to `ItemEquipToggleRequest` and `PersonaItemActionRequest` (`backend/app/routers/campaign_routes/schemas_and_gate.py`).
  - Pass `unlocks_links` (using `UNSET` sentinel semantics when omitted from `model_fields_set`) from `crud_and_state.py` (`toggle_campaign_item_equip`, collapsing `fields_set` forwarding via a compact dict comprehension over `("new_name", "note", "flags", "lore_id", "unlocks_links")` so `crud_and_state.py` shrinks below `1109` LOC) → `backend/app/db/repos/campaign_lore_items/items.py`, and from `persona_routes.py` → `backend/app/db/repos/campaign_lore_items/persona_items.py`.
  - Extract `validate_campaign_spatial_link_overrides_conn` in `backend/app/db/repos/campaign_spatial/access_overrides.py` and invoke it from `toggle_campaign_item_equip`, `mutate_campaign_persona_item`, and `update_campaign_player_bypass_links` to validate active-branch endpoints (`valid_turn_ids`) and reject undiscovered `is_secret` edges when `!unlock_lore`; preserve `unlocks_links` on `"persona_id is None"` campaigns and update `_backfill_parent_item_metadata_conn` (`items.py` & `persona_items.py`).
- [x] **Character World-Switch Pruning, World Graph Edits & CoW Cast Remapping:**
  - Extract a shared `_sanitize_world_character_items` helper in `backend/app/db/repos/base.py` (shrinking `character_versions.py` below `1098` LOC and `update_character` below `468` LOC) and invoke it in `backend/app/db/repos/characters.py` (`create_character`) and `backend/app/db/repos/character_versions.py` to prune/validate `ItemInstance.unlocks_links` against `target_world_id` base edges (`[]` when `world_id is None`).
  - Extend `_remap_character_items_for_world_update` (`backend/app/db/repos/base.py:204`, with optional `loc_id_map` & `valid_edge_pairs`) and pass `loc_id_map` / `valid_edge_pairs` from `backend/app/db/repos/worlds/update.py:118` → `_replace_world_level_lore_and_remap_items_conn` (`update_graph.py:501`) so world topology updates/CoW forks remap `ItemInstance.unlocks_links` and prune links referencing removed locations/edges.
  - Update `backend/app/db/repos/worlds/cast_lifecycle.py` (`_clone_single_bundled_member_conn:202`) to run `_remap_character_items_for_world_update` whenever `remap_artifacts or loc_id_map or valid_edge_pairs` (only rewriting `lore_id` when `remap_artifacts` is `True`) AND pass the parsed remapped `equipped` / `inventory` objects into `cloned_draft` and `_build_character_version_snapshot` (line 257).
- [x] **GM Mode Branch Lock & Player Access Endpoints (`backend/app/db/repos/campaign_spatial/access_overrides.py`):**
  - Compose `CampaignAccessOverridesMixin` into `CampaignMapOpsMixin` (`backend/app/db/repos/campaign_spatial/__init__.py`):
    - `set_campaign_edge_block_override(campaign_id, edge_id, *, primary_override, reciprocal_override=None, apply_both=False, owner_id=None)` (`_require_gm_lore_unlocked`, updates/clears `directed_edge_key` entries in `world_state_snapshots.edge_block_overrides_json` at `leaf_turn_id`).
    - `update_campaign_player_bypass_links(campaign_id, bypass_blocked_links, *, owner_id=None)` (`_require_gm_lore_unlocked`, validates active-branch endpoints via `validate_campaign_spatial_link_overrides_conn`, writes `persona_turn_states.player_bypass_blocked_links_json` for both `persona_id != None` and `persona_id is None`).
  - Add `CampaignEdgeBranchLockRequest` and `CampaignPlayerAccessUpdateRequest` to `backend/app/routers/campaign_routes/schemas_and_gate.py` (re-exported via `campaign_routes/__init__.py` & `routers/campaigns.py`), and add:
    - `POST /api/campaigns/{campaign_id}/edges/{edge_id}/branch-lock`
    - `PUT /api/campaigns/{campaign_id}/player-access`
    in `backend/app/routers/campaign_routes/spatial_routes.py`.

---

## Stage 2: GM Talk Spatial Access Tools & Confirmation Proposals
- [x] **Migration & Schema Sync:**
  - Create `backend/app/db/migrations/versions/m0012_gm_spatial_access_proposals.py` adding `gm_chat_messages.spatial_access_proposals_json TEXT NOT NULL DEFAULT '[]'`.
  - Update `backend/app/db/schema.sql` (`gm_chat_messages`) and `backend/app/db/migrations/legacy_columns.py`.
- [x] **Schemas (`backend/app/schemas/gm_spatial_access.py`, re-exported in `backend/app/schemas/gm.py`):**
  - Define `GmSpatialAccessChangeKind`, `GmSpatialAccessChangeItem`, `GmSpatialAccessProposalDraft`, `GmSpatialAccessProposal`, `GmSpatialAccessProposalConfirmRequest`, and `GmSpatialAccessProposalConfirmResponse`; add `spatial_access_proposals: list[GmSpatialAccessProposal] = Field(default_factory=list)` to `GmChatMessage`.
- [x] **GM Tools (`backend/app/engine/gm_tools/spatial_access_tools.py`, `definitions.py`, `loop.py`, `__init__.py`):**
  - Implement spoiler-safe `get_spatial_access` and non-mutating `propose_spatial_access_change` (reusing `validate_campaign_spatial_link_overrides_conn` for branch endpoints & `!unlock_lore` secret guards, plus visible actors and post-transfer held `item_id`s).
  - Register tool schemas, prompt addendum (`GM_TOOLS_SYSTEM_ADDENDUM`), fallback synthesis instruction (`_build_synthesis_messages`), and `describe_gm_tool_status`; widen `emitted_proposals` union typing + yield `spatial_access_proposals` event in `loop.py`; add & re-export `mask_gm_spatial_access_proposals_for_player` in `gm_tools/__init__.py`.
- [x] **Persistence, SSE Streaming & Proposal Routes:**
  - Update `backend/app/db/subrepos/gm_chat.py` (`_row_to_gm_message`, `SELECT`s, `append_gm_message_pair`, `get_gm_spatial_access_proposal`, `update_gm_spatial_access_proposal_status` for `spatial_access_proposals_json`) and expose them via `backend/app/db/subrepos/facade.py` (`SubrepoFacadeMixin`).
  - Create `backend/app/routers/campaign_routes/gm_spatial_access_routes.py` (wired in `campaign_routes/__init__.py` & `routers/campaigns.py`) implementing:
    - `POST /api/campaigns/{campaign_id}/gm/spatial-access-proposals/{proposal_id}/confirm` (GM Mode `unlock_lore` required → `403` otherwise, rejects masked secret proposals, rejects changes to `kind`/`from_location_id`/`to_location_id`/`actor_id`/`item_id` with `422` while allowing `include` & `bidirectional` edits, validates & applies all included changes atomically on active `leaf_turn_id`, marks proposal `"confirmed"`, returns slim-projected `{ bundle, proposal }`).
    - `PATCH /api/campaigns/{campaign_id}/gm/spatial-access-proposals/{proposal_id}` (cancels pending proposal).
  - Update `backend/app/routers/campaign_routes/gm_routes.py` (`GET /api/campaigns/{campaign_id}/gm/messages` + `stream_campaign_gm_chat`, introducing a `_GmTurnProposalBundle` dataclass + `.apply_event()` helper outside `stream_campaign_gm_chat` so `stream_campaign_gm_chat` stays `<= 259` LOC and `_sse_generator` stays `<= 219` LOC) to mask `spatial_access_proposals` on load and emit `spatial_access_proposal` SSE events.

---

## Stage 3: `.zcc` Export/Import Remapping, `seed.py` & Save World from Campaign Bake Toggle
- [x] **`.zcc` Remapping & `seed.py`:**
  - Add `_remap_link_overrides_list`, `_remap_link_overrides_json`, and `_remap_edge_block_overrides_json` in `backend/app/services/zcc/campaign_remap_core.py`, and update `_remap_items_json` to remap `unlocks_links` (strictly pruning unmapped locations).
  - Strip `unlocks_links = []` on standalone character export in `backend/app/services/zcc/exporter.py`.
  - Remap & persist `unlocks_links_json` in `backend/app/services/zcc/ingest_worlds.py` and `backend/app/db/seed.py`.
  - Update `_remap_imported_character_items` in `backend/app/services/zcc/ingest_personas_characters.py` (remap when `new_world_id` is set, clear `[]` when `None`).
  - Update `campaign_export.py` (`spatial_access_proposals_json`), `campaign_ingest_structure.py` (`location_props.unlocks_links_json`), `campaign_ingest_state.py` (`spawned_props.unlocks_links`, `world_state_snapshots.edge_block_overrides_json`, `persona_turn_states.player_bypass_blocked_links_json`, `gm_chat_messages.spatial_access_proposals_json`), and `campaign_remap_turns.py` (`spatial_access_changes` + `_remap_gm_spatial_access_proposals_json`).
- [x] **Save World from Campaign Preview & Bake Toggle:**
  - Add `CampaignSaveWorldBranchLockChange`, `branch_lock_override_count`, `branch_lock_changes` to `CampaignSaveWorldPreviewResponse`, and `bake_branch_lock_overrides: bool = False` to `CampaignSaveWorldRequest` (`backend/app/schemas/world/save_from_campaign.py`).
  - Include normalized `unlocks_links` in `compute_base_world_delta`'s `base_props_map` comparison (`save_from_campaign_materialize.py:400`), implement spoiler-filtered `branch_lock_changes` preview (`save_from_campaign_preview.py`), and implement opt-in lock baking (`save_from_campaign_materialize.py`, `save_from_campaign.py`) across both `save_as` and `update_existing` handling both branch unlocks (`False`) and branch relocks (`True`).

---

## Stage 4: Frontend Resolver, Shared Authoring Pickers & Map / Link Inspector Visuals
*(Keep zero-headroom targets within baseline caps: `SpatialTopologyView.tsx <= 798`, `MapLinkInspectorSection.tsx <= 1195`, `MapPropsSection.tsx <= 987`, `CampaignCharacterInventoryTab.tsx <= 810`, `CharacterInspectorModal.tsx <= 969`, `CodexCharacterDetail.tsx <= 1063`, `useCampaignTurnActions.ts <= 826`, `movementHelpers.ts <= 1027` LOC; maintain `.dependency-cruiser.cjs` compliance.)*

- [x] **Frontend Types, API & Action Hook (`frontend/src/types/{character,persona,world}.ts`, `api/campaigns.ts`, `hooks/useSpatialAccessActions.ts`):**
  - Add `unlocks_links?: MovementLinkOverride[]` to `ItemEquipActionPayload` (`types/character.ts`) and `PersonaItemActionPayload` (`types/persona.ts`), and add `CampaignEdgeBranchLockRequest`, `CampaignPlayerAccessUpdateRequest`, and Save-World branch-lock preview/request fields (`CampaignSaveWorldBranchLockChange`, `branch_lock_override_count`, `branch_lock_changes`, `bake_branch_lock_overrides`) to `types/world.ts`.
  - Add `updateCampaignEdgeBranchLock`, `updateCampaignPlayerAccess`, and extend `toggleItemEquip` / `mutatePersonaItem` in `frontend/src/api/campaigns.ts` to accept `unlocks_links`.
  - Create `frontend/src/hooks/useSpatialAccessActions.ts` (`handleUpdateEdgeBranchLock`, `handleUpdatePlayerAccess`) so zero-headroom `useCampaignTurnActions.ts` stays untouched.
- [x] **Pure Frontend Effective-Access Resolver (`frontend/src/utils/spatialAccessHelpers.ts`):**
  - Implement `directedEdgeKey`, `resolveEffectiveEdgeBlocked`, `collectItemUnlockOverrides`, `resolveActorEdgeAccess`, `resolveEdgePairAccessSummary`, `applyEdgeBlockOverrides`, and `resolveUnitTraversableEdges` matching `backend/app/engine/spatial_access.py`.
  - Project effective traversable edges at caller boundaries (`CanvasPickerPreviewLayer.tsx`, `MapLocationPickerModal.tsx`, `RoutineStopsEditor.tsx`, `ScheduleEditor.tsx`) instead of modifying zero-headroom `frontend/src/utils/movementHelpers.ts` (`1027` LOC).
- [x] **Shared Pickers & Panels:**
  - Create `frontend/src/components/ItemUnlockLinksPicker.tsx` (directional `↔`/`→` pills, blocked-first edge picker, `!unlockLore` secret filtering).
  - Create `frontend/src/components/PlayerAccessOverridesPanel.tsx` (active player standing clearances, read-only in Player Mode with secret filtering, editable in GM Mode).
  - Create `frontend/src/components/map/BranchAccessControl.tsx` (Campaign resolved access pill + per-direction base vs. branch lock state + GM Mode `Unlock on Branch` / `Lock on Branch` / `Reset to Base`).
- [x] **Wire 4 Item Authoring Surfaces, Dual Map Mounts, Link Inspector & Party/Travel Panels:**
  - In `CharacterInspectorModal.tsx`, move `selectedWorldArtifacts`/`Ids`/`TitleMap` derivation into `characterInspectorHelpers.ts` (shrinking `CharacterInspectorModal.tsx` below `969` LOC), pass `selectedWorld={selectedWorldObj}` into `CharacterInventoryTab.tsx`, and wire `ItemUnlockLinksPicker` + world-switch pruning (`characterInspectorHelpers.ts`).
  - Extend `CodexCharacterScheduleContext` (`CampaignCharacterScheduleTab.tsx:20`) with optional `edgeBlockOverrides` and `onUpdatePlayerAccess`, threading from `AppAuthenticatedWorkspace.tsx` → `CampaignModalsHost.tsx` → `WorldInspectorModal.tsx` → `WorldCodexTab.tsx` → `CodexDetailPane.tsx` → `CodexCharacterDetail.tsx` → `CampaignCharacterInventoryTab.tsx` and `PersonaInventoryItemCard.tsx` / `CampaignPersonaInventoryTab.tsx` (without expanding `CodexCharacterDetail.tsx`).
  - Wire grouped `spatialAccessContext` + `onUpdateEdgeBranchLock` into **both** Campaign Map mount points (`LiveInspector.tsx:647` and `WorldInspectorBaseAndMapTabs.tsx:344`) → `SpatialTopologyView.tsx` → (`SpatialTopologyCanvas.tsx` → `canvasTypes.ts` → `CanvasEdgesLayer.tsx` for `KeyRound`/`LockOpen`/`Lock` cues + tooltips) AND (`TopologyDetailsRegion.tsx` → `MapDetailsDrawer.tsx` → `LocationInspectorFooterSections.tsx` → `MapPropsSection.tsx` for World Props `ItemUnlockLinksPicker`, plus `MapLinkInspectorSection.tsx` → `BranchAccessControl.tsx`).
  - Integrate `PlayerAccessOverridesPanel` into `CampaignPersonaInventoryTab.tsx` (`persona != null`) and `PlayerPartySection.tsx` (`PartyManagementModal.tsx`, covering `persona_id is None` campaigns as well).
  - Update `TravelSettingsPanel.tsx` (`ScheduleEditor.tsx`, `CharacterDefaultRoutineSection.tsx`, `NpcPartiesSection.tsx`) to include branch-relocked edges and display held `unlocks_links` items cleanly.

---

## Stage 5: Frontend GM Talk Proposal Card, Save World Modal Toggle & CSS
*(Keep `GmTalkDrawer.tsx <= 790`, `useGmTalk.ts <= 932` LOC, and every CSS partial `<= 900` LOC.)*

- [x] **GM Talk Spatial Access Types, API & Hook:**
  - Add `GmSpatialAccessChangeKind`, `GmSpatialAccessChangeItem`, `GmSpatialAccessProposalDraft`, `GmSpatialAccessProposal`, confirm/cancel types, and `ChatMessage.spatial_access_proposals` to `frontend/src/types/gm.ts`.
  - Add `confirmGmSpatialAccessProposal` & `cancelGmSpatialAccessProposal` to `frontend/src/api/gm.ts`.
  - Create `frontend/src/hooks/useGmSpatialAccessProposals.ts` and wire `spatial_access_proposal` SSE handling + confirm/cancel handlers into `frontend/src/hooks/gmTalkTypes.ts` and `frontend/src/hooks/useGmTalk.ts` (keeping `useGmTalk.ts <= 932` LOC).
- [x] **GM Spatial Access Confirmation Card & Resolved Details:**
  - Create `frontend/src/components/chat/GmSpatialAccessProposalCard.tsx` (editable per-change checkboxes, `↔`/`→` toggle, GM Mode gate notice when `!unlockLore`, Confirm & Apply / Cancel actions).
  - Update `frontend/src/components/chat/GmProposalResolvedDetails.tsx` and `GmTalkDrawer.tsx` (keeping `<= 790` LOC) to render pending/resolved spatial access cards.
- [x] **Save World Modal Toggle (`frontend/src/components/SaveWorldFromCampaignModal.tsx`, `saveWorldFromCampaignHelpers.ts`):**
  - Add the opt-in `"Bake current branch door locks/unlocks into saved world edges"` checkbox (default unchecked) and compact changed-link preview list.
- [x] **Modular CSS Updates:**
  - Place styles strictly inside existing low-utilization `layer(features)` partials (`06b-map-links-stance-and-schedule.css`, `13e-map-canvas-controls.css`, `07c-save-world-from-campaign.css`, `05c-gm-proposals-and-routing.css` or new `05h-gm-spatial-access-proposals.css` imported in `frontend/src/styles.css`, `07a-modals-forms-and-auth.css`, and `13a-parties-and-map-search.css`, avoiding `12b-codex-character-and-mechanics.css` `862/900` and keeping every partial `<= 900` LOC) and verify `npm --prefix frontend run css:audit`.

---

## Stage 6: `mechanicsCatalog.ts` Sync, Comprehensive Tests, Verification & Wiki Plan
- [x] **In-App Game Mechanics Sync:**
  - Update `spatial-links-travel`, `gm-neuromancer`, and `gm-overrides-locks` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts`.
  - Run `npm --prefix frontend run mechanics:export` and verify `npm --prefix frontend run mechanics:check`.
- [x] **Backend Tests (`backend/tests/test_spatial_access_ui_gm_zcc.py`):**
  - `toggle_campaign_item_equip` & `mutate_campaign_persona_item` `unlocks_links` persistence, `UNSET` preservation, parent backfill, `persona_id is None` parity, and `!unlock_lore` secret-edge `403` rejection.
  - Character world-switch / cleared `world_id` pruning, `update_world` / `update_world_graph` & `clone_world_bundled_cast_conn` `unlocks_links` remapping + version 1 snapshot parity.
  - `POST /edges/{id}/branch-lock` & `PUT /player-access` (`unlock_lore=True` vs. `403` in Player Mode, invalid endpoint rejection, `persona_id is None` preservation).
  - GM Talk `get_spatial_access` & `propose_spatial_access_change` tool execution, `GET /gm/messages` + SSE + confirm `!unlock_lore` masking, `403` confirm in Player Mode, `422` field-tampering guard, atomic rollback on invalid multi-change confirm, and cancel route.
  - `.zcc` round-trip tests: standalone char export/import strips `unlocks_links`; world/bundled-cast export/import remaps props & char items; full campaign `.zcc` export/import remaps `unlocks_links`, `edge_block_overrides_json`, `player_bypass_blocked_links_json`, `post_turn_deltas.spatial_access_changes`, `gm_chat_messages.spatial_access_proposals_json`, and prunes unmapped endpoints.
  - `Save World from Campaign`: preview counts (`branch_lock_changes` + `props_added_or_edited` for prop `unlocks_links`) + `!unlock_lore` secret filtering; `bake_branch_lock_overrides=False` vs. `True` across **both** `save_as` (with bundled-cast `unlocks_links`) and `update_existing`.
- [x] **Frontend Tests (`frontend/src/components/map/__tests__/spatialAccessUiAndGm.test.tsx`, `frontend/src/utils/__tests__/spatialAccessHelpers.test.ts` — Node-only Vitest + `ReactDOMServer.renderToStaticMarkup`, zero `jsdom` or static `node:*` imports, clean-room `tsc` verified):**
  - `spatialAccessHelpers.ts` parity against all 6 statuses + active player-party escort vs. non-party bystander guard + secret masking.
  - `ItemUnlockLinksPicker`, `BranchAccessControl`, `PlayerAccessOverridesPanel`, `GmSpatialAccessProposalCard`, `SaveWorldFromCampaignModal` bake toggle, `CanvasEdgesLayer` / `buildRenderedEdgeModels` SSR markup (`KeyRound` / `LockOpen` / `Lock` cues + tooltips + hidden secrets).
  - `useGmSpatialAccessProposals` / `GmTalkDrawer` SSR checks.
- [x] **Full Verification Gate:**
  - Backend: `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check && .venv/bin/pytest tests`
  - Frontend: `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - Code budgets & architecture docs: `backend/.venv/bin/python scripts/check_code_budgets.py --check` and `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] **Planned `../cybercantina-wiki` Updates (applied and committed at merge time):**
  - [Authoring-Worlds-Characters-and-Personas.md](file:///home/diegolima/Git/cybercantina-wiki/Authoring-Worlds-Characters-and-Personas.md): document binding passages (`unlocks_links` / `↔` vs. `→`) on World Props and world-linked Character items, and world-switch pruning semantics.
  - [Live-Inspector-Map-and-Timeline.md](file:///home/diegolima/Git/cybercantina-wiki/Live-Inspector-Map-and-Timeline.md): document Campaign Map lock/key/branch-unlocked edge colors & badges, Link Inspector Branch Access controls (under GM Mode), Standing Clearances panel, and `Bake current branch door locks/unlocks` Save World option.
  - [Playing-Directing-and-Mechanics.md](file:///home/diegolima/Git/cybercantina-wiki/Playing-Directing-and-Mechanics.md): document key ownership = access, standing clearances, one-time crossings/escorts, and Neuromancer GM Talk spatial access lookup & proposal confirmation cards.
  - [Importing-and-Exporting.md](file:///home/diegolima/Git/cybercantina-wiki/Importing-and-Exporting.md): document `.zcc` preservation/remapping of item key bindings and branch lock/clearance state across world and campaign bundles vs. stripping world-scoped links on standalone character exports.
