---
feature: save-world-from-campaign
target_version: 0.90.0
document_type: review
status: completed
last_updated: 2026-12-07
---

# Pre-Implementation Architectural Review
## Save World to Library from a Running Campaign

---

## Traps, Edge Cases & Planned Mitigations

### 1. `update_world` Silently Drops Branch-Created Locations & Edges (`created_at_turn_id != None`)
- **Trap:** In `backend/app/db/repos/worlds/update.py` (`L56-59`), `WorldsUpdateMixin.update_world` explicitly filters:
  - `base_locations = [loc for loc in payload.locations if not loc.created_at_turn_id]`
  - `base_edges = [edge for edge in payload.edges if not edge.created_at_turn_id]`
  Similarly, `WorldsUpdateMixin.aupdate_world` (`L157`) skips precomputing embeddings for locations with `created_at_turn_id`. Passing hydrated campaign locations/edges directly into `WorldUpdatePayload` would silently discard every Clerk-improvised or user-created mid-campaign location and passage.
- **Mitigation:** The campaign-world materializer (`backend/app/db/repos/worlds/save_from_campaign.py`) must explicitly normalize every surviving container, location, edge, and lore node to base-world provenance (`created_at_turn_id=None`, `superseded_at_turn_id=None`, `campaign_id=None`, `origin_lore_id=None`, `is_major_event=False`) **before** constructing `WorldUpdatePayload` or persisting a `save_as` world.

### 2. Circular Import (`_resolve_unique_copy_name`) & Accidental Character Stealing on `save_as`
- **Trap A (Circular Import):** `_resolve_unique_copy_name` lives in `backend/app/db/seed_updates.py`, which imports `CantinaRepository` from `app.db.repository` at module level. Importing `seed_updates` from `backend/app/db/repos/worlds/save_from_campaign.py` causes a circular `ImportError`.
- **Trap B (Character Repointing):** `WorldsUpdateGraphMixin._replace_world_edges_and_repoint_chars_conn` (`update_graph.py:338-347`) unconditionally repoints `characters.world_id` and `vector_entries` (`character_shard`) whenever `reuse_ids=False`. Reusing it on the `save_as` path would silently steal all library characters from the source world!
- **Mitigation:**
  - Implement a self-contained `_resolve_unique_world_copy_name(conn, owner_id, base_name)` directly in `save_from_campaign.py` (no import from `seed_updates.py`).
  - **Never** call `_replace_world_edges_and_repoint_chars_conn` on the `save_as` path. Use dedicated `save_from_campaign.py` helpers (`_insert_saved_world_edges_conn`, `_insert_saved_world_lore_and_props_conn`) that insert fresh rows scoped to `target_world_id` without touching `characters` or `character_shard` vectors.
  - Add a dedicated backend regression test verifying that source-world library characters remain linked to `source_world_id` after `save_as`.

### 3. Prop Deduplication, `claimed_prop_ids` Conflation & Campaign-Scoped `location_props`
- **Trap:** In `backend/app/db/repos/campaign_lore_items/props.py` (`L66-146`), GM prop edits and additions on a campaign branch are stored in `world_state_snapshots.spawned_props_json` with `auto_spawned=False` (using the same `prop.id` when overriding a base prop), while **both** character prop pickups and GM prop deletions are recorded in `claimed_prop_ids_json`. Additionally, `/search` critical successes append temporary situational items to `spawned_props_json` with `auto_spawned=True`, and `loc.props` hydrated via `get_world(..., campaign_id=...)` already includes `campaign_id IS NULL OR campaign_id = campaign.id` rows (`_resolve_location_props_map`).
- **Mitigation:** Materialize each location's props deterministically:
  1. Index `leaf_turn.world_snapshot.spawned_props` for `sp.location_id == loc.id` where `not sp.auto_spawned`, keyed by `sp.id`.
  2. Iterate hydrated `loc.props` (`campaign_id IS NULL OR campaign_id = campaign.id`): if `p.id` appears in the GM `spawned_props` map, emit the GM-edited version and pop it from the map (preventing duplicate props); otherwise emit `p` **even if `p.id` is in `claimed_prop_ids`** so picked-up items are restored for fresh campaigns.
  3. Append remaining unpopped `auto_spawned=False` `spawned_props` (GM-added props).
  4. Drop all `auto_spawned=True` props.
  5. Remap `prop.lore_id` to the newly assigned artifact `lore_id` (and strip `"artifact"` from `prop.flags` if that artifact lore entry was tombstoned or removed).

### 4. Spoiler Leaks in Preview Diffs & Validation Errors (`unlock_lore = false`)
- **Trap:** When GM Mode is off (`unlock_lore = false`), `GET /api/campaigns/{campaign_id}/save-world-preview` inspects the full unmasked world to compute `can_update_existing`, `validation_errors`, and materialization diffs. Returning raw counts (`edges_added`, `lore_added`, `props_added_or_edited`, or total `lore_nodes` / `edges`) directly from the unmasked world would reveal the existence or count of unrevealed `is_secret` edges, `category = 'secret'` lore, or `is_hidden` props. Likewise, `validate_world_reachability` names unreachable rooms in its exception message, which could leak an unrevealed secret room's name.
- **Mitigation:**
  - When `not campaign.world_settings.unlock_lore`, compute preview `counts` and `delta` from the **player-visible projection**:
    - Resolve revealed edge IDs/pairs via `self._resolve_revealed_edge_state(world_id, leaf_snap.revealed_edge_ids)` and player-reachable location IDs via `compute_non_secret_reachable_location_ids` (`app.engine.movement`).
    - Exclude locations outside player-reachable + `visited_location_ids`, exclude containers without player-visible/visited descendants, exclude unrevealed `is_secret` edges, exclude unrevealed `category = 'secret'` lore, and exclude unrevealed `is_hidden` props.
  - Run `validate_container_hierarchy_integrity` and `validate_world_reachability` on the **full unmasked** materialized world in both `preview` (`validation_errors`) and `POST /save-world`; if `not unlock_lore` and validation fails, replace any exception text with a curated non-spoiler message via `SaveWorldValidationError` (*"Cannot save world: one or more locations are disconnected from the starting location or have an invalid container hierarchy. Enable GM Mode or inspect passages on the map to repair them."*).

### 5. `campaign_turn_gate` Semantics, Concurrent Streaming & Error Exposure (`py/stack-trace-exposure`)
- **Trap A (`campaign_turn_gate` is an `asyncio.Lock`):** `backend/app/routers/campaign_routes/schemas_and_gate.py:323-337` exposes `CampaignTurnGate.lock_for(campaign_id) -> asyncio.Lock`. Simply using `async with lock:` waits/queues behind an active streaming turn rather than returning `409 Conflict`. Also, Phase 5 post-turn state finalization uses `leaf_turn.telemetry.phase5_pending` (`assert_parent_turn_finalized` in `turn_exec/types.py:103-112`).
- **Trap B (`str(exc)` leakage):** Returning raw `str(exc)` in HTTP error payloads triggers CodeQL `py/stack-trace-exposure`.
- **Mitigation:**
  - In `POST /api/campaigns/{campaign_id}/save-world`: obtain `lock = _resolve_facade_attr("campaign_turn_gate", campaign_turn_gate).lock_for(campaign_id)`. If `lock.locked()`, immediately raise `HTTPException(status_code=409, detail="A turn or state update is currently in progress for this campaign.")`. Inside `async with lock:`, check `leaf_turn.telemetry.phase5_pending` and raise `409` if true before saving.
  - Raise `SaveWorldValidationError(user_message)` for domain validation failures and map `SaveWorldValidationError` / `ValueError` -> `400` using curated static or `SaveWorldValidationError.user_message` strings (never raw `str(exc)` on unexpected exceptions).
  - Disable both frontend entry points (`AppSidebar.tsx`, `TopologyHeaderToolbar.tsx`) when `isCampaignMutatingLocked` is true (`isStreaming || isPhase4Running || isLeafPhase5Pending`), and disable the Campaign Map toolbar trigger when `effectiveDirty` is true.

### 6. Frozen `world_id` Lineage & Repeated `Update Existing World` Attempts
- **Trap:** Once `mode="update_existing"` succeeds, `update_world` marks the campaign's `campaign.world_id` as `pending_deletion = 1` (frozen for that campaign) and creates a new live `world_id` in the library. If the user opens the Save World modal again from the same campaign, `campaign.world_id` now points to the `pending_deletion = 1` row. Also, if a user edits a library world in the World Editor while a campaign is running, `campaign.world_id` is already `pending_deletion = 1`.
- **Mitigation:**
  - Check `pending_deletion == 0`, `seed_key IS NULL`, and `owner_id == current_user.id` on `campaign.world_id` in both `GET /save-world-preview` and `POST /save-world`.
  - When `pending_deletion == 1`, return `can_update_existing = False` and `update_disabled_reason = "frozen_cow"`, automatically selecting `save_as` and explaining why in the modal.

### 7. Artifact `lore_id` Remapping & Cross-Table Integrity
- **Trap A (`save_as`):** If `location_props.lore_id` on a newly saved world continues pointing to the source world's `lore_nodes.id`, deleting or editing the source world leaves dangling cross-world artifact references.
- **Trap B (`update_existing`):** When a campaign tombstones a world-level `artifact` lore entry (`campaign_lore_tombstones`), running `update_world` strips `"artifact"` and clears `lore_id` from any linked library character's `equipped`/`inventory` items (`_remap_character_items_for_world_update` in `update_graph.py`).
- **Mitigation:**
  - On `save_as`, generate fresh `lore_id`s for all saved world lore nodes, build `artifact_id_map: dict[str, str]` (mapping both `lore.id` and `lore.origin_lore_id` to the new `lore_id`!), and remap every `prop.lore_id` (stripping `"artifact"` if unmapped).
  - In `GET /save-world-preview`, when `can_update_existing` is true, inspect `characters WHERE world_id = ? AND pending_deletion = 0` and report `broken_artifact_links` for any character item whose `lore_id` is absent from the materialized world's surviving artifacts (matching `_remap_character_items_for_world_update` lookup keys).

### 8. Media Refcounting & Embedding Fingerprint Cache Hygiene
- **Trap A:** `WorldsUpdateMixin._load_existing_world_lore_blobs_conn` (`update.py:27-40`) neither checks `embedding_fingerprint` nor loads `campaign_id = campaign.id` lore vectors, and `update_graph.py:388-398` omits `embedding_fingerprint` on reused blob inserts. Reusing stale blobs after an embedding-model switch corrupts vector search.
- **Trap B:** Duplicating media files on disk breaks `media_assets` refcounting/purge (`gc_unreferenced_world_assets`).
- **Mitigation:**
  - In `save_as`, insert `world_media_links` rows pointing to the same `media_assets.id`s (zero file copy), filtering `location.image_media_id` and `container.image_media_id` to `valid_image_media_ids`.
  - Implement `_load_cached_campaign_world_lore_blobs_conn(conn, world_id, campaign_id)` filtering `(campaign_id IS NULL OR campaign_id = '' OR campaign_id = ?)` AND `(embedding_fingerprint IS NULL OR embedding_fingerprint = current_embedding_fingerprint())`.
  - Compute missing non-secret embeddings asynchronously via `await _compute_missing_embeddings(...)` before opening the write transaction, and stamp `embedding_fingerprint = current_embedding_fingerprint()` on every copied `vector_entries` row in `save_as`.

### 9. Location Anchor Sanitization, Ghost Coords, Clock & Container Lore Depth Guard
- **Trap:** Branch-created or moved locations/containers can carry stale `anchor_location_id` or `ghost_coords` keys pointing at superseded/removed locations, `container` lore attached to `depth != 1` containers, or an empty `world_timestamp` if `use_current_clock = True`. Also, `WorldUpdatePayload` validates `validate_world_reachability` (single `is_starting_location`) and `validate_container_hierarchy_integrity` at construction time.
- **Mitigation:**
  - Remap `ghost_coords` (`remap_ghost_coords_dict`) and `anchor_location_id` against `loc_id_map`, run `sanitize_location_anchors`, persist `container_lore` strictly for `cont.depth == 1`, fall back to `orig.global_rules.starting_timestamp` if `leaf_snap.world_timestamp` is blank, and ensure `validate_container_hierarchy_integrity` + `validate_world_reachability` run explicitly (with spoiler-scrubbed `SaveWorldValidationError` when `not unlock_lore`) before constructing `WorldUpdatePayload`.

### 10. Modal `z-index` Stacking Inversion, Back-Stack Collisions, LOC Budgets & Node-Only Vitest Testability
- **Trap A (`z-index` & Back-Stack Collision):** `LiveInspector.tsx:585` portals `.map-fullscreen-modal-backdrop` (`z-index: 70`, `useOverlayBackHandler` `priority: 5`) to `document.body`, and `WorldInspectorModal` uses `.modal-backdrop` (`z-index: 50`, `world-sheet-map-return` `priority: 10`). Rendering `SaveWorldFromCampaignModal` with plain `.modal-backdrop` (`z-index: 50`, `priority: 0`) traps it **behind** the full-screen map modal, breaks Browser Back ordering, and traps `NewCampaignModal` (`z-index: 50`) behind `.map-fullscreen-modal-backdrop` (`z-index: 70`) when clicking **"Start New Campaign"**.
- **Trap B (`SpatialTopologyView.tsx` Headroom & Missing Intermediate Props):** `SpatialTopologyView.tsx` is at `768 / 800 LOC` (`32 LOC` headroom), and `WorldInspectorModalProps` lives in `frontend/src/components/world/inspector/worldInspectorActions.ts` and threads through `WorldInspectorModal.tsx` (`367 / 450` shell cap) -> `WorldInspectorBaseAndMapTabs.tsx` (`404 / 800`) -> `SpatialTopologyView.tsx` -> `TopologyHeaderToolbar.tsx` (`591 / 800`). Also, `AppSidebar.tsx` intentionally omits `Export Campaign` from collapsed rail mode (`L156-203`).
- **Trap C (`NewCampaignModal` Pre-Selection & Node-Only Vitest):** `AppModals.tsx` derives `NewCampaignModal.initialWorldId` from `activeWorld?.id`; mutating `activeWorld` beforehand leaves stale state if the user cancels. Meanwhile, `vitest` runs in Node without `jsdom`, so `useEffect`-fetched modal states cannot be rendered via `ReactDOMServer.renderToStaticMarkup` unless the view/state is injectable.
- **Mitigation:**
  - Portal `SaveWorldFromCampaignModal` to `document.body` (`typeof document !== "undefined"`), give `.save-world-modal-backdrop` `z-index: calc(var(--z-modal, 1000) + 150)` (`1150`, in `07b-guards-seed-and-add-character.css` — keeping `styles.css` partial list unchanged), and register `useOverlayBackHandler` at `priority: 20`.
  - Add `dismissFullMapNonce?: number` to `LiveInspector` (calling `forceCloseFullMap()` when incremented) and close `campaignWorldSheetTab` when clicking **"Start New Campaign"** or **"Edit in World Editor"** so `NewCampaignModal` (`z-index: 50`) is always unobstructed.
  - Place `Save World` in expanded `AppSidebar.tsx` `Campaign Tools` alongside `Export Campaign` (matching `Export Campaign` parity).
  - Thread `onSaveWorldToLibrary` concisely through `worldInspectorActions.ts`, `WorldInspectorModal.tsx`, `WorldInspectorBaseAndMapTabs.tsx`, `SpatialTopologyView.tsx` (`<= 10 LOC` delta, staying well under `800 LOC`), `LiveInspector.tsx`, and `TopologyHeaderToolbar.tsx`.
  - Add `newCampaignInitialWorldId: string | null` in `useWorkspaceCatalogAndNotes.ts` / `AppModals.tsx` (cleared on close/create).
  - Extract a pure presentational view `SaveWorldFromCampaignModalContent` (or optional `initialPreview`/`initialSavedResult` props) so Node-only Vitest (`renderToStaticMarkup`) deterministically covers all modal states.
  - Keep all new files within CI budgets (`<= 800 LOC` `.py`/`.ts`/`.tsx`, `<= 150 LOC` Python function, `<= 1,200 LOC` CSS partial) and compliant with `backend/tach.toml` and `frontend/.dependency-cruiser.cjs`.
