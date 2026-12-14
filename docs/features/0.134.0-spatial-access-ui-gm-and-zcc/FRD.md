---
feature: spatial-access-ui-gm-and-zcc
epic: spatial-access-and-locks
github_issue: 28
target_version: 0.134.0
document_type: frd
status: completed
last_updated: 2026-12-14
---

# Feature Requirements Document (FRD)
## Spatial Access & Locks #2: Authoring UI, Map Visuals, GM Mode/GM Talk Controls, `.zcc` & Save-World

**Status:** Draft (Increment #2 of [Epic: Spatial Access & Locks](../../epics/spatial-access-and-locks.md), tracked by [#28](https://github.com/diegolima/CyberCantina/issues/28))

**Depends On:** [Increment #1 (`0.133.0-spatial-access-core`)](../0.133.0-spatial-access-core/FRD.md)

---

## 1. Problem Statement & Scope

Increment #1 (`0.133.0-spatial-access-core`, `#27`) delivered directional `is_blocked` on directed edges and the Link Inspector, SQLite persistence (`location_props.unlocks_links_json`, `world_state_snapshots.edge_block_overrides_json`, `persona_turn_states.player_bypass_blocked_links_json`), the pure backend `spatial_access.py` resolver, unified off-screen Dijkstra routing, and Phase 1 / Zone 4 / Phase 5 Clerk turn mutations (lazy key binding, branch unlocks/relocks, and standing clearances).

However, players and world authors still cannot see or edit `unlocks_links`, runtime branch locks, or player standing clearances directly in the UI, through Neuromancer GM Talk, across `.zcc` exports/imports, or when saving an evolved campaign back into the World Library.

### In-Scope (Increment #2 — `#28`)
1. **Item-to-Edge Link Picker UI & World-Scoping Hygiene** (`unlocks_links` authoring across World Props, world-linked Character Inventory, Campaign Character Inventory, and Campaign Persona Inventory, plus world-switch/graph-edit/CoW remapping).
2. **Frontend Unified Effective-Access Resolver + Campaign Map & Link Inspector Visual Cues** (`Blocked` / `Accessible` / `Branch-Unlocked` canvas cues, tooltips, Link Inspector access status, and route-preview parity).
3. **GM Mode Branch Lock/Unlock Controls & Player/NPC Standing Clearance Editors**.
4. **GM Talk Schema-Validated Lock/Access Tools & Confirmation Cards** (`get_spatial_access` and `propose_spatial_access_change`).
5. **`.zcc` Export/Import ID Remapping & Save World from Campaign Preview/Bake Toggle**.
6. **In-App `mechanicsCatalog.ts` & Planned `../cybercantina-wiki` Documentation Sync**.

### Explicit Non-Goals (Inherited from Epic)
- **No AI World/Character Wizard auto-generation of `unlocks_links`:** Wizard schema/prompt generation remains out of scope.
- **No lock-durability or key-crafting mechanics:** Obstacles remain governed by narrative prose, d20 mechanics checks, and boolean lock/access state.
- **No hard Phase 5 Clerk movement veto on `BLOCKED` edges:** Turn resolution remains narrative-first.

---

## 2. Settled Cross-Feature Contracts Inherited from Epic

1. Every spatial access primitive remains **edge-scoped and directional** (`directed_edge_key(from_location_id, to_location_id)` and `MovementLinkOverride(from_location_id, to_location_id, bidirectional)`), never location-scoped.
2. Item-to-edge access follows **ownership equals access** (`unlocks_links`), mirroring the world-scoping lifecycle of `lore_id`.
3. Effective access follows a single priority order matching `backend/app/engine/spatial_access.py`:
   `branch_unlocked` → `open` → `accessible_item` → `accessible_clearance` → `accessible_escort` (active co-located player-party companion only; never arbitrary bystanders) → `blocked`.
4. Undiscovered secret edges (`is_secret=True` and not revealed on the active branch) remain strictly masked in Player Mode (`!unlock_lore`) across every picker, tooltip, preview, panel, and GM Talk proposal.

---

## 3. Detailed Functional & Technical Requirements

### 3.1 Item-to-Edge Link Picker UI & World-Scoping Hygiene
- **Shared Component (`frontend/src/components/ItemUnlockLinksPicker.tsx`):**
  - Co-located at `frontend/src/components/` alongside `TagChipsInput.tsx` so `map/`, `character/`, and `world/codexCharacter/` import it without cross-feature dependency violations.
  - Displays bound passages as removable directional pills (`From → To` when `bidirectional: false`, `From ↔ To` when `bidirectional: true`) with an inline direction toggle (`↔` / `→`).
  - Edge selector prioritizes blocked edges (`is_blocked` or branch-relocked) first, with a toggle to browse all visible world edges so authors can also bind keys ahead of locking an edge or for one-way doors.
  - **Spoiler Filter:** In Campaign Player Mode (`!unlockLore`), strictly excludes undiscovered `is_secret` edges and edges connected to unreachable secret locations.
- **4 Authoring Surfaces:**
  1. **World Props (`frontend/src/components/map/MapPropsSection.tsx`):** Integrate `ItemUnlockLinksPicker` into both base prop editing (World Editor / GM Mode) and Campaign GM Mode prop add/edit forms (`update_campaign_location_props` already persists `unlocks_links`). Extract small helper/subcomponents if needed so `MapPropsSection.tsx` stays within its baseline (`<= 987` LOC).
  2. **World-Linked Character Inventory (`frontend/src/components/character/CharacterInventoryTab.tsx`, `CharacterInspectorModal.tsx`, `characterInspectorHelpers.ts`):**
     - Pass `selectedWorld={selectedWorldObj}` into `CharacterInventoryTab` and show `ItemUnlockLinksPicker` on equipped/inventory items only when the character has a bound `world_id` and available world edges (matching the `lore_id` gating pattern).
     - **World-Switch Pruning:** When changing or clearing `world_id` on the frontend (`characterInspectorHelpers.ts`) AND on the backend (`backend/app/db/repos/characters.py` `create_character`, `backend/app/db/repos/base.py` extracted item sanitization helper invoked by `backend/app/db/repos/character_versions.py`), prune stale `unlocks_links` whose `(from_location_id, to_location_id)` pair does not exist as a valid base edge in `target_world_id` (or clear `[]` when `world_id is None`).
  3. **Campaign Character Inventory (`frontend/src/components/world/codexCharacter/CampaignCharacterInventoryTab.tsx`, `frontend/src/types/character.ts`, `backend/app/routers/campaign_routes/schemas_and_gate.py`, `backend/app/db/repos/campaign_lore_items/items.py`):**
     - Add `unlocks_links?: MovementLinkOverride[]` to `ItemEquipActionPayload` (`frontend/src/types/character.ts`) and `unlocks_links: list[MovementLinkOverride] | None = None` to `ItemEquipToggleRequest` and `toggle_campaign_item_equip` (`crud_and_state.py` → `items.py:290`) using `UNSET` sentinel semantics (matching `lore_id`) so existing callers omitting `unlocks_links` leave item links untouched.
     - Validate all submitted endpoints against active branch locations (`valid_turn_ids`) via shared `validate_campaign_spatial_link_overrides_conn`; when `!unlock_lore`, reject links referencing undiscovered `is_secret` edges (`403` / `PermissionError`).
     - Update `_backfill_parent_item_metadata_conn` (`items.py:235`) to backfill blank `unlocks_links` onto the immediate parent turn just like `note`/`flags`/`lore_id`.
     - Display compact `Unlocks` badges on item cards and `ItemUnlockLinksPicker` in edit/add state (keeping `CampaignCharacterInventoryTab.tsx <= 810` LOC).
  4. **Campaign Persona Inventory (`frontend/src/components/world/codexCharacter/CampaignPersonaInventoryTab.tsx`, `PersonaInventoryItemCard.tsx`, `frontend/src/types/persona.ts`, `schemas_and_gate.py`, `backend/app/db/repos/campaign_lore_items/persona_items.py`):**
     - Add `unlocks_links?: MovementLinkOverride[]` to `PersonaItemActionPayload` (`frontend/src/types/persona.ts`) and `unlocks_links: list[MovementLinkOverride] | None = None` to `PersonaItemActionRequest` and `mutate_campaign_persona_item` (`UNSET` sentinel semantics, supporting both `persona_id != None` and `persona_id is None` campaigns cleanly).
     - Validate endpoints via `validate_campaign_spatial_link_overrides_conn` against active branch locations and reject undiscovered `is_secret` edges when `!unlock_lore`; preserve `unlocks_links` in parent backfill and mirror-back helpers.
     - Render `Unlocks` pills (`PersonaInventoryItemCard.tsx`) and `ItemUnlockLinksPicker` in item edit mode.
- **World Graph Edit & CoW Cast Remapping:**
  - Extend `_remap_character_items_for_world_update` (`backend/app/db/repos/base.py:204`, with optional `loc_id_map` & `valid_edge_pairs`), `backend/app/db/repos/worlds/update.py:118` + `update_graph.py:501`, and `backend/app/db/repos/worlds/cast_lifecycle.py` (`_clone_single_bundled_member_conn`) so in-place world edits, CoW forks, and bundled-cast clones remap `unlocks_links` endpoints via `loc_id_map` and prune entries whose remapped endpoint pair is no longer in `valid_edge_pairs` (in `_clone_single_bundled_member_conn:202`, run remapping whenever `remap_artifacts or loc_id_map or valid_edge_pairs` while only rewriting `lore_id` when `remap_artifacts` is `True`, and pass the parsed remapped `equipped` / `inventory` lists into `cloned_draft` and `_build_character_version_snapshot` at line 257).

### 3.2 Frontend Unified Resolver + Campaign Map & Link Inspector Visual Cues
- **Pure Resolver (`frontend/src/utils/spatialAccessHelpers.ts`):**
  - Mirror `backend/app/engine/spatial_access.py`:
    - `directedEdgeKey(fromId, toId) -> "${fromId}->${toId}"`
    - `resolveEffectiveEdgeBlocked(edge, edgeBlockOverrides) -> boolean`
    - `collectItemUnlockOverrides(items) -> MovementLinkOverride[]`
    - `resolveActorEdgeAccess(...) -> EdgeAccessResolution` returning `status: "open" | "branch_unlocked" | "accessible_item" | "accessible_clearance" | "accessible_escort" | "blocked"`, `effectiveBlocked`, `traversable`, `viaItemName`, `escortName`, `grantSource`.
    - `resolveEdgePairAccessSummary(...)` summarizing primary + reciprocal directions for Campaign Map edge badges and tooltips.
  - Escort access in `LiveInspector.tsx` / `SpatialTopologyView.tsx` must inspect **only** active co-located **player-party companions** (`USER_PARTY_MEMBER_ID` party), never non-party co-present bystanders.
- **Campaign Map Visual Cues (`frontend/src/components/map/canvas/canvasTypes.ts`, `CanvasEdgesLayer.tsx`, `SpatialTopologyView.tsx`, `LiveInspector.tsx`, `WorldInspectorBaseAndMapTabs.tsx`):**
  - Add a grouped `spatialAccessContext?: CampaignSpatialAccessContext | null` prop on `SpatialTopologyViewProps` and `SpatialTopologyCanvasProps` (`SpatialTopologyView.tsx` stays `<= 800` LOC), wired into **both** Campaign Map mount points (`LiveInspector.tsx:647` and `WorldInspectorBaseAndMapTabs.tsx:344`) and down through `TopologyDetailsRegion` → `MapDetailsDrawer` → `LocationInspectorFooterSections` → `MapPropsSection` (plus `MapLinkInspectorSection`).
  - In `mode === "editor"`, edges continue rendering base `is_blocked` locks (`#fb7185` dashed + `Lock`).
  - In `mode === "campaign"`, `buildRenderedEdgeModels` resolves effective pair access and renders distinct visual states without mutating base cues:
    - **Effectively Blocked (no player access):** Rose dashed stroke (`#fb7185`) + `Lock` badge + tooltip (`Blocked`, `Blocked A→B`, `Blocked B→A`, or `Locked on this branch`).
    - **Accessible via Key / Clearance / Escort (effective blocked on at least one direction, but player can pass):** Amber cue (`#f59e0b`) + `KeyRound` badge + tooltip (`Accessible via <item>`, `Accessible (Standing Clearance)`, or `Accessible (Party Escort · <name>)`). When partially directional (e.g., open one way and key-accessible the other, or blocked one way without access and accessible the other), reflect accurately in the status cue list.
    - **Branch-Unlocked (base `is_blocked=true` overridden `false` on this branch):** Emerald cue (`#10b981`) + `LockOpen` badge + tooltip (`Unlocked on this branch`).
    - **Undiscovered `is_secret` edges:** Stay masked (`is_secret && !isRevealed`) when `!unlockLore`; never reveal item/branch lock cues through hidden secret edges.
- **Frontend Pathfinding Preview Parity (`frontend/src/utils/spatialAccessHelpers.ts`, `CanvasPickerPreviewLayer.tsx`, `MapLocationPickerModal.tsx`, `RoutineStopsEditor.tsx`, `ScheduleEditor.tsx`):**
  - Implement pure boundary projection helpers (`applyEdgeBlockOverrides`, `resolveUnitTraversableEdges`) inside `frontend/src/utils/spatialAccessHelpers.ts` (keeping zero-headroom `frontend/src/utils/movementHelpers.ts` untouched at `<= 1027` LOC) and project effective edges at caller boundaries (`CanvasPickerPreviewLayer.tsx`, `MapLocationPickerModal.tsx`, `RoutineStopsEditor.tsx`, `ScheduleEditor.tsx`) so path previews for NPC units and parties honor branch unlocks/relocks and held `unlocks_links` items identically to backend Dijkstra routing.

### 3.3 GM Mode Branch Lock/Unlock & Standing Clearance Editors
- **Backend Repository (`backend/app/db/repos/campaign_spatial/access_overrides.py`, composed into `CampaignMapOpsMixin` in `campaign_spatial/__init__.py`):**
  - Extract shared `validate_campaign_spatial_link_overrides_conn` to validate active-branch endpoints (`valid_turn_ids`) and enforce `!unlock_lore` secret-edge guards uniformly across item mutations, player access updates, and GM Talk proposals.
  - `set_campaign_edge_block_override(campaign_id, edge_id, *, primary_override: bool | None, reciprocal_override: bool | None = None, apply_both: bool = False, owner_id: str | None = None) -> CampaignStateBundle`:
    - Enforces `self._require_gm_lore_unlocked(campaign)`.
    - Loads active leaf branch world (`edge` + reciprocal if present); writes (`True`/`False`) or deletes (`None` = reset to base) canonical `directed_edge_key(e.from_location_id, e.to_location_id)` entries in `world_state_snapshots.edge_block_overrides_json` at `leaf_turn_id`.
    - When `primary_override` equals the base edge's `is_blocked`, prunes redundant override keys cleanly (or normalizes explicitly when `None` resets to base). Never mutates base `location_edges.is_blocked`.
  - `update_campaign_player_bypass_links(campaign_id, bypass_blocked_links: list[MovementLinkOverride], *, owner_id: str | None = None) -> CampaignStateBundle`:
    - Enforces `self._require_gm_lore_unlocked(campaign)`.
    - Validates all `(from_location_id, to_location_id)` endpoints via `validate_campaign_spatial_link_overrides_conn` (`valid_turn_ids`), deduplicates (`max_length=64`), and persists `persona_turn_states.player_bypass_blocked_links_json` at `leaf_turn_id` — working identically for campaigns with `persona_id != None` AND `persona_id is None` (preserving existing `equipped_json`, `inventory_json`, `physical_stance`, `physical_context`).
- **Backend HTTP Routes (`backend/app/routers/campaign_routes/spatial_routes.py`, `schemas_and_gate.py`, re-exported via `campaign_routes/__init__.py` & `routers/campaigns.py`):**
  - `POST /api/campaigns/{campaign_id}/edges/{edge_id}/branch-lock` (`CampaignEdgeBranchLockRequest`: `primary_override: bool | None = None`, `reciprocal_override: bool | None = None`, `apply_both: bool = False`) → `CampaignStateBundle`.
  - `PUT /api/campaigns/{campaign_id}/player-access` (`CampaignPlayerAccessUpdateRequest`: `player_bypass_blocked_links: list[MovementLinkOverride]`) → `CampaignStateBundle`.
  - Both wrapped in `owned_campaign_turn_lock` + `campaign_error_boundary` (`403` when `!unlock_lore`, `422`/`400` on invalid endpoints, `404` on missing campaign/edge).
- **Frontend API, Hook & Controls:**
  - Add `updateCampaignEdgeBranchLock`, `updateCampaignPlayerAccess`, and extend `toggleItemEquip` / `mutatePersonaItem` in `frontend/src/api/campaigns.ts` to accept `unlocks_links`.
  - Place `handleUpdateEdgeBranchLock` and `handleUpdatePlayerAccess` in a dedicated `frontend/src/hooks/useSpatialAccessActions.ts` hook (keeping `useCampaignTurnActions.ts` within its `826` LOC baseline) wired into `LiveInspector.tsx`, `WorldInspectorModal.tsx` (`WorldInspectorBaseAndMapTabs.tsx`), `CodexCharacterDetail` (via extended `CodexCharacterScheduleContext`, avoiding prop bloat on `CodexCharacterDetail.tsx`), and `PartyManagementModal.tsx`.
  - Extract `frontend/src/components/map/BranchAccessControl.tsx` rendered inside `MapLinkInspectorSection.tsx` (keeping `MapLinkInspectorSection.tsx <= 1195` LOC):
    - In `mode === "campaign"`, displays current resolved player access pill + per-direction breakdown (`From → To`, `To → From`), clearly distinguishing **Base Lock** (`location_edges.is_blocked`) vs. **Branch Override** (`edge_block_overrides`).
    - Under GM Mode (`unlockLore === true`), provides per-direction and paired actions: `Unlock on Branch`, `Lock on Branch`, and `Reset to Base`.
  - Create `frontend/src/components/PlayerAccessOverridesPanel.tsx` and mount in **both** `CampaignPersonaInventoryTab.tsx` (when `persona != null`) and `PlayerPartySection.tsx` in `PartyManagementModal.tsx` (which renders on **every** campaign, ensuring GM Mode editing works when `persona_id is None`):
    - Shows active `player_bypass_blocked_links` as readable passage badges (strictly spoiler-filtered in Player Mode for undiscovered secret edges).
    - Under GM Mode, allows adding, toggling bidirectional (`↔`/`→`), and removing standing clearances via `PUT /api/campaigns/{id}/player-access`.
  - Enhance `frontend/src/components/party/TravelSettingsPanel.tsx`:
    - Pass `edgeBlockOverrides` and held `unlocks_links` items from unit schedules (`ScheduleEditor.tsx` / `CharacterDefaultRoutineSection.tsx` / `NpcPartiesSection.tsx`): include branch-relocked edges alongside `edge.is_blocked` edges in `Bypass Blocked Passages`, and render a read-only `Key/Pass Access` pill list for `unlocks_links` items carried by unit members.

### 3.4 GM Talk Lock/Access Tools & Confirmation Cards
- **Database Migration (`backend/app/db/migrations/versions/m0012_gm_spatial_access_proposals.py`) + `schema.sql` + `legacy_columns.py`:**
  - Add `gm_chat_messages.spatial_access_proposals_json TEXT NOT NULL DEFAULT '[]'` (mirroring `m0009_gm_chapter_proposals.py`).
- **Schemas (`backend/app/schemas/gm_spatial_access.py`, re-exported in `backend/app/schemas/gm.py`):**
  - `GmSpatialAccessChangeKind = Literal["world_unblocked", "world_relocked", "world_lock_reset", "actor_access_granted", "actor_access_revoked", "bind_item_key", "unbind_item_key"]`
  - `GmSpatialAccessChangeItem`: `id`, `kind`, `from_location_id`, `to_location_id`, `from_location_name`, `to_location_name`, `bidirectional: bool = True`, `actor_id: str | None = None`, `actor_name: str | None = None`, `item_id: str | None = None`, `item_name: str | None = None`, `include: bool = True`.
  - `GmSpatialAccessProposalDraft`: `summary: str`, `rationale: str = ""`, `changes: list[GmSpatialAccessChangeItem]`, `source_turns: list[int] = []`.
  - `GmSpatialAccessProposal`: `id`, `status: GmCodexProposalStatus`, `draft: GmSpatialAccessProposalDraft`, `masked_secret: bool = False`.
  - Confirm/Cancel DTOs: `GmSpatialAccessProposalConfirmRequest`, `GmSpatialAccessProposalConfirmResponse`.
  - Add `spatial_access_proposals: list[GmSpatialAccessProposal] = Field(default_factory=list)` to `GmChatMessage` (`gm.py`).
- **GM Tools (`backend/app/engine/gm_tools/spatial_access_tools.py`, wired in `definitions.py`, `loop.py`, `__init__.py`):**
  - `get_spatial_access(location_query: str = "", actor_query: str = "")`: Read-only tool returning permitted edges with base `is_blocked`, active `edge_block_overrides`, resolved access for the player and matching NPCs, actor `bypass_blocked_links`, and carried `unlocks_links` items (undiscovered `is_secret` edges hidden when `!vis.unlock_lore`).
  - `propose_spatial_access_change(summary, rationale, changes, source_turns?)`: Validates endpoints against active branch locations, rejects undiscovered `is_secret` edges when `!vis.unlock_lore`, validates `actor_id` (`"player"` or visible campaign participant when `!vis.unlock_lore`), validates `item_id` exists in that actor's current `equipped + inventory` for `bind_item_key`/`unbind_item_key`, and emits a pending `GmSpatialAccessProposal` confirmation card (never mutating state automatically).
  - Update `GM_TOOLS_SYSTEM_ADDENDUM`, `_build_synthesis_messages`, and `describe_gm_tool_status` (`definitions.py`, `loop.py`).
- **Persistence, Masking & Confirmation Routes (`backend/app/db/subrepos/gm_chat.py`, `facade.py`, `gm_routes.py`, `gm_spatial_access_routes.py`):**
  - Update `gm_chat.py` (`_row_to_gm_message`, `list_gm_messages_for_branch`, `get_gm_message`, `append_gm_message_pair`, and spatial-access proposal lookup/status helpers for `spatial_access_proposals_json`) and expose them on `SubrepoFacadeMixin` (`backend/app/db/subrepos/facade.py`) so `CantinaRepository` exposes them cleanly.
  - Add masking helper (`mask_gm_spatial_access_proposals_for_player`, re-exported via `gm_tools/__init__.py`) applied on `GET /api/campaigns/{campaign_id}/gm/messages` history load (`gm_routes.py`), SSE emission (`spatial_access_proposal`), and confirmation responses whenever `!unlock_lore`, masking changes touching undiscovered `is_secret` edges/unreachable secret locations and setting `masked_secret = True`.
  - `POST /api/campaigns/{campaign_id}/gm/spatial-access-proposals/{proposal_id}/confirm`:
    - Under `owned_campaign_turn_lock`: requires `bundle.campaign.world_settings.unlock_lore` (returns `403` in Player Mode so players cannot mutate lock/clearance state via confirmation shortcuts), rejects proposals containing masked secret changes (`403`), checks proposal is `"pending"` on the active branch (`404`/`409`), permits editing **only** per-change `include` and `bidirectional` flags on `req.draft` (returning `422` if `kind`, `from_location_id`, `to_location_id`, `actor_id`, or `item_id` is tampered with, matching `gm_proposal_routes.py:114`), validates every included change against active leaf state before committing so multi-change confirmations apply **atomically**, persists changes onto `leaf_turn_id` (`edge_block_overrides`, `player_bypass_blocked_links`, NPC `movement_plan.bypass_blocked_links`, or player/NPC item `unlocks_links`), marks proposal `"confirmed"`, and returns `{ bundle: project_campaign_response_for_slim(updated_bundle), proposal }`.
  - `PATCH /api/campaigns/{campaign_id}/gm/spatial-access-proposals/{proposal_id}`: cancels pending proposal (`"cancelled"`).
- **Frontend (`frontend/src/types/gm.ts`, `api/gm.ts`, `hooks/useGmSpatialAccessProposals.ts`, `hooks/gmTalkTypes.ts`, `hooks/useGmTalk.ts`, `components/chat/GmSpatialAccessProposalCard.tsx`, `GmProposalResolvedDetails.tsx`, `GmTalkDrawer.tsx`):**
  - Stream `spatial_access_proposal` SSE events into message `spatial_access_proposals` inside `useGmTalk.ts` (keep `useGmTalk.ts <= 932` LOC).
  - Render `GmSpatialAccessProposalCard` in `GmTalkDrawer.tsx` (keep `<= 800` LOC) with per-change checkboxes (`include`), `↔`/`→` bidirectional toggle, masked-secret or GM-Mode-required notice when `!unlockLore`, `Confirm & Apply` / `Cancel`, and `GmProposalResolvedDetails` rendering once resolved.

### 3.5 `.zcc` Export/Import ID Remapping & Save World from Campaign Preview/Bake Toggle
- **`.zcc` Export & Import (`backend/app/services/zcc/`):**
  - `campaign_remap_core.py`:
    - Add `_remap_link_overrides_list(raw_links, id_remap)` and `_remap_link_overrides_json(raw_json, id_remap)` (remapping `from_location_id` & `to_location_id`, pruning any entry whose endpoints do not resolve in `id_remap`, deduping).
    - Add `_remap_edge_block_overrides_json(raw_json, id_remap)` (parsing `"from->to"` keys via `parse_directed_edge_key`, remapping both endpoints through `id_remap`, pruning any key whose endpoint is missing from `id_remap`, serializing with `directed_edge_key`).
    - Update `_remap_items_json` to remap `unlocks_links` alongside `lore_id`.
  - `exporter.py`: when `char.world_id not in exported_world_ids` (standalone character export), strip `it["unlocks_links"] = []` on both `equipped` and `inventory` items (matching `lore_id = None` and `default_routine = None`).
  - `ingest_worlds.py`: remap `prop.get("unlocks_links")` against `id_remap` (pruning unmapped links) and include `unlocks_links_json` in `INSERT INTO location_props`.
  - `ingest_personas_characters.py`: update `_remap_imported_character_items(raw_items, id_remap, has_target_world=...)` to remap `unlocks_links` when `new_world_id` is present and clear `unlocks_links = []` when `new_world_id is None`.
  - `campaign_export.py`: include `spatial_access_proposals_json` in `gm_chat_messages` export `SELECT`.
  - `campaign_ingest_structure.py`: remap and write `unlocks_links_json` when inserting campaign `location_props`.
  - `campaign_ingest_state.py`:
    - Remap `sp_copy["unlocks_links"]` on `spawned_props`.
    - Include `edge_block_overrides_json` (via `_remap_edge_block_overrides_json`) in `INSERT INTO world_state_snapshots`.
    - Include `player_bypass_blocked_links_json` (via `_remap_link_overrides_json`) in `INSERT INTO persona_turn_states`.
    - Include `spatial_access_proposals_json` (via `_remap_gm_spatial_access_proposals_json`) in `INSERT INTO gm_chat_messages`.
  - `campaign_remap_turns.py`:
    - In `_remap_post_turn_json`, remap `from_location_id`, `to_location_id`, `actor_id` (preserving `"player"`), and `item_id` (if mapped or unchanged item ID) inside `spatial_access_changes`.
    - Add `_remap_gm_spatial_access_proposals_json` remapping `changes[*].{from_location_id, to_location_id, actor_id}` (keeping `"player"`).
  - `backend/app/db/seed.py`: remap and persist `unlocks_links_json` when inserting showcase `location_props`.
- **Save World from Campaign Preview/Bake Toggle (`backend/app/schemas/world/save_from_campaign.py`, `backend/app/db/repos/worlds/save_from_campaign*.py`, `frontend/src/components/SaveWorldFromCampaignModal.tsx`, `saveWorldFromCampaignHelpers.ts`):**
  - Extend `CampaignSaveWorldPreviewResponse` with:
    - `branch_lock_override_count: int = 0`
    - `branch_lock_changes: list[CampaignSaveWorldBranchLockChange] = Field(default_factory=list)` (`edge_id`, `from_location_id`, `to_location_id`, `from_name`, `to_name`, `direction_label`, `base_is_blocked`, `effective_is_blocked`).
  - Extend `CampaignSaveWorldRequest` with `bake_branch_lock_overrides: bool = False` (strict default `False`: branch unlocks/relocks stay runtime-only unless opted in).
  - In `save_from_campaign_preview.py`: compute `branch_lock_changes` where `effective_is_blocked != base_is_blocked`; in Player Mode (`!unlock_lore`), include only overrides for edges visible on the player-projected graph (`is_edge_revealed` + reachable endpoints) so undiscovered secret edges never leak.
  - In `save_from_campaign_materialize.py` & `save_from_campaign.py`:
    - Include normalized `unlocks_links` in `compute_base_world_delta`'s `base_props_map` comparison (`props_added_or_edited`) so prop key-link edits appear accurately in Save World preview deltas.
    - When `bake_branch_lock_overrides=True`, bake active `edge_block_overrides` onto materialized `LocationEdge.is_blocked` across both `save_as` and `update_existing` (when `!unlock_lore`, restrict baking to visible non-secret / revealed edges so hidden secret locks cannot be silently altered without GM Mode).
    - Bound `unlocks_links` on world props, claimed-restored/GM-spawned props, and `world_bundled` cast items continue to be preserved & remapped across both Save As and CoW Update Existing.
  - In `SaveWorldFromCampaignModal.tsx` / `saveWorldFromCampaignHelpers.ts` (and `07c-save-world-from-campaign.css`): add the opt-in checkbox `"Bake current branch door locks/unlocks into saved world edges"` (default unchecked) under Sequel World Options, showing a compact preview list of affected directed edges when `branch_lock_override_count > 0`.

### 3.6 In-App `mechanicsCatalog.ts` & Planned `../cybercantina-wiki` Documentation Sync
- Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts`:
  - `spatial-links-travel`: document directional base locks (`Open`, `Blocked Both Ways`, `Blocked A→B`, `Blocked B→A`), branch unlocks/relocks, key/pass items (`unlocks_links`), standing clearances (`bypass_blocked_links`), party escort vs. non-party bystander guard, and Campaign Map color/icon cues (`Blocked`, `Accessible`, `Branch-Unlocked`).
  - `gm-neuromancer`: document `get_spatial_access` and `propose_spatial_access_change` tools & confirmation cards (plus GM Mode requirement to apply changes).
  - `gm-overrides-locks`: document GM Mode Branch Lock/Reset controls on the Link Inspector, Player Standing Clearance editor, item `unlocks_links` authoring surfaces, and Save World lock-baking toggle.
- Regenerate mechanics snapshot (`npm --prefix frontend run mechanics:export`) and verify `npm --prefix frontend run mechanics:check`.
- Plan corresponding user-facing updates for `../cybercantina-wiki` in `PLAN.md` (to be applied and committed at merge time).

---

## 4. Acceptance Criteria

1. **Item `unlocks_links` Authoring & Lifecycle:** Authors and GMs can bind/unbind/flip directional `unlocks_links` on World Props, world-linked Character items, Campaign Character items, and Campaign Persona items (including `persona_id is None` campaigns); switching or clearing `world_id` prunes invalid links, world graph edits / CoW bundled cast clones remap links accurately (`character_versions` v1 snapshots match), and Player Mode (`!unlock_lore`) rejects/filters undiscovered `is_secret` edges.
2. **Map & Link Inspector Visuals + Route Preview Parity:** Campaign Map distinctly renders `Blocked` (rose lock), `Accessible` (amber key with exact grant tooltip), and `Branch-Unlocked` (emerald unlocked lock) cues; non-party bystanders never trigger `Accessible (Escort)`; undiscovered `is_secret` edges stay hidden in `!unlock_lore`; frontend path previews honor `edge_block_overrides` and unit held `unlocks_links`.
3. **GM Mode Branch Locks & Player Standing Access:** Link Inspector Branch Access controls allow GM Mode toggling/resetting per-direction `edge_block_overrides` without mutating base edges across branches (`403` when `!unlock_lore`); `PlayerAccessOverridesPanel` edits `player_bypass_blocked_links` across both `CampaignPersonaInventoryTab` and `PlayerPartySection` (`403` when `!unlock_lore`, works when `persona_id is None`); `TravelSettingsPanel` includes branch-relocked edges and shows unit key items.
4. **GM Talk Spatial Access Tools & Proposals:** Neuromancer can call `get_spatial_access` and `propose_spatial_access_change`; proposals stream over SSE, persist in `gm_chat_messages.spatial_access_proposals_json`, mask secret edges when `!unlock_lore`, enforce GM Mode on confirm (`403` otherwise), apply multi-change drafts atomically, and support cancel + swipe/branch filtering.
5. **`.zcc` & Save World Parity:** Standalone character `.zcc` export/import strips `unlocks_links`; world/bundled-char/campaign `.zcc` export/import remaps `unlocks_links`, `edge_block_overrides_json`, `player_bypass_blocked_links_json`, `spawned_props`, `post_turn_deltas.spatial_access_changes`, and `spatial_access_proposals_json` via `id_remap` (pruning unmapped keys); `Save World from Campaign` keeps branch locks runtime-only when `bake_branch_lock_overrides=False` and bakes visible overrides accurately when `True`.
6. **Docs, Budgets & CI Green:** `mechanicsCatalog.ts` synced (`mechanics:check`), planned wiki pages listed in `PLAN.md`, all LOC/CSS/arch budgets respected, and full backend + frontend + budget + arch-doc checks pass.
