---
feature: save-world-from-campaign
target_version: 0.90.0
document_type: plan
status: completed
last_updated: 2026-12-07
---

# Implementation Plan — Save World to Library from a Running Campaign

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/save-world-from-campaign` (`feat/save-world-from-campaign`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Schemas & Campaign-to-World Materializer
*(Keep all new/edited `.py` files `<= 800 LOC` and every function `<= 150 LOC`, compliant with `backend/tach.toml`.)*

- [x] Add Pydantic request/response schemas in `backend/app/schemas/world/save_from_campaign.py` (re-exported via `backend/app/schemas/world/__init__.py`):
  - `CampaignSaveWorldMode = Literal["save_as", "update_existing"]`
  - `CampaignSaveWorldDisabledReason = Literal["seeded_world", "frozen_cow", "not_owner"]`
  - `CampaignSaveWorldCounts` (`locations`, `containers`, `edges`, `lore_nodes`, `props`, `major_events`)
  - `CampaignSaveWorldDelta` (`locations_added`, `locations_removed`, `containers_added`, `edges_added`, `edges_removed`, `lore_added`, `lore_removed`, `props_added_or_edited`)
  - `CampaignSaveWorldLinkedCharSummary` (`id`, `name`)
  - `CampaignSaveWorldBrokenArtifactLink` (`character_id`, `character_name`, `item_name`, `artifact_title`)
  - `CampaignSaveWorldUpdateImpact` (`linked_characters`, `other_campaigns_count`, `broken_artifact_links`)
  - `CampaignSaveWorldPreviewResponse` (includes `validation_errors: list[str]`)
  - `CampaignSaveWorldRequest` (`mode: CampaignSaveWorldMode = "save_as"`, `name: str` trimmed/non-empty `<= 160` chars, `include_major_events: bool = False`, `use_current_clock: bool = False`)
  - `CampaignSaveWorldResponse` (`world: WorldRecord`, `mode: CampaignSaveWorldMode`, `major_events_included: int`)
- [x] Create `backend/app/db/repos/worlds/save_from_campaign.py` (`WorldsSaveFromCampaignMixin`, composed into `WorldsMixin` in `backend/app/db/repos/worlds/__init__.py`), keeping all helpers modular (`<= 150 LOC` each):
  - Define `class SaveWorldValidationError(ValueError)` carrying a curated `user_message: str` so routes never leak raw exception text.
  - Implement self-contained `_resolve_unique_world_copy_name(conn, owner_id, base_name)` directly inside `save_from_campaign.py` (**do not** import from `app.db.seed_updates`, avoiding circular imports).
  - `_resolve_campaign_branch_context(campaign_id, *, owner_id)`: validate campaign ownership & `active_leaf_turn_id`, load `branch_turns`, `valid_turn_ids`, `leaf_turn`, base `WorldRecord(base_only=True)`, raw `worlds` metadata row (`owner_id`, `pending_deletion`, `seed_key`), and full unmasked effective branch `WorldRecord` (`get_world(..., valid_turn_ids=valid_turn_ids, campaign_id=campaign_id)`).
  - `_check_update_existing_eligibility(world_row, owner_id) -> tuple[bool, CampaignSaveWorldDisabledReason | None]`: require `owner_id == current_user.id`, `pending_deletion == 0`, `seed_key IS NULL`.
  - `_materialize_campaign_props_for_location(loc, leaf_snap) -> list[LocationProp]`: start from hydrated `loc.props` (which already includes `campaign_id IS NULL OR campaign_id = campaign.id` rows from `_resolve_location_props_map`), overlay GM `leaf_snap.spawned_props` (`auto_spawned == False`) keyed by `prop.id` (no duplicates), append new GM props, **ignore `claimed_prop_ids`** (restoring picked-up base props), **drop** `auto_spawned == True` props, and preserve `is_hidden`.
  - `_build_materialized_world_data(..., include_major_events, use_current_clock)`:
    - Strip turn/campaign provenance (`created_at_turn_id=None`, `superseded_at_turn_id=None`, `campaign_id=None`, `origin_lore_id=None`, `is_major_event=False`) from every container, location, edge, and lore node so `update_world` never drops branch-created nodes (`WorldsUpdateMixin` filters `not created_at_turn_id`).
    - Exclude World Major Events (`is_major_event == True`) by default; when `include_major_events=True`, include them with `category="history"` and `is_major_event=False`.
    - Preserve base `WorldGlobalRules` (`genre`, `tone`, `setting_overview`, `tech_or_magic_rules`, `describe_on_first_visit`, `auto_spawn_props_on_search_crit`, `auto_extract_party_routines`) and sanitized `orig.unsupported_fields` (`strict=True`). Never copy `unlock_lore` or `campaigns.world_settings_json` overrides. Advance `starting_timestamp` only when `use_current_clock=True` and `leaf_snap.world_timestamp.strip()` is non-empty.
    - Validate `validate_container_hierarchy_integrity` and `validate_world_reachability` on the full materialized graph; when `not unlock_lore`, wrap failures in `SaveWorldValidationError` with a curated non-spoiler message so unrevealed secret room names never leak.
  - `_compute_save_world_preview_metrics(...)`:
    - When `not unlock_lore`, project player-visible graph using `_resolve_revealed_edge_state` + `compute_non_secret_reachable_location_ids` (`app.engine.movement`), `visited_location_ids`, `visited_container_ids`, `revealed_lore_ids`, and `revealed_prop_ids` so `counts` and `delta` never leak unrevealed secret edges, secret lore, or hidden props.
    - When `can_update_existing`, query `characters WHERE world_id = ? AND pending_deletion = 0` and `campaigns WHERE world_id = ? AND id != ?` to populate `update_impact` (`linked_characters`, `other_campaigns_count`, `broken_artifact_links`).
  - `_load_cached_campaign_world_lore_blobs_conn(conn, world_id, campaign_id)` + async embedding precomputation:
    - Query `vector_entries` for `world_id = ?`, `source_type IN ('lore', 'location_lore', 'container_lore')`, `(campaign_id IS NULL OR campaign_id = '' OR campaign_id = ?)`, AND `(embedding_fingerprint IS NULL OR embedding_fingerprint = current_embedding_fingerprint())`.
    - Precompute missing non-secret lore embeddings asynchronously via `_compute_missing_embeddings` before opening the SQLite write transaction.
  - `get_campaign_save_world_preview(campaign_id, *, owner_id=None) -> CampaignSaveWorldPreviewResponse`.
  - `asave_world_from_campaign(campaign_id, req, *, owner_id=None) -> CampaignSaveWorldResponse`:
    - `mode == "save_as"`: use dedicated write helpers (`_insert_saved_world_containers_and_locations_conn`, `_insert_saved_world_edges_conn`, `_insert_saved_world_lore_and_props_conn`) that **never** call `_replace_world_edges_and_repoint_chars_conn` (source library characters stay untouched), insert `worlds` row (`seed_key=None`, `seed_version=None`, `seed_modified=0`, `dismissed_seed_version=None`, `pending_deletion=0`, sanitized `unsupported_fields_json`), clone `world_media_links` (`valid_image_media_ids` preserved on containers/locations, zero disk file copy), remap `ghost_coords` & `anchor_location_id` + `sanitize_location_anchors`, build `artifact_id_map` (mapping both `lore.id` and `lore.origin_lore_id` -> `new_lore_id`) to remap `location_props.lore_id` (stripping `"artifact"` if unmapped), write `container_lore` only for `depth == 1`, and stamp `embedding_fingerprint = current_embedding_fingerprint()` on reused `vector_entries` rows.
    - `mode == "update_existing"`: enforce `can_update_existing`, build `WorldUpdatePayload`, and delegate to `self.update_world(...)` with `precomputed_embeddings` so existing CoW snapshot freezing and linked character artifact remapping run cleanly.

---

## Stage 2: Backend API Endpoints & Concurrency Gate
- [x] Create `backend/app/routers/campaign_routes/save_world_routes.py` (registered in `backend/app/routers/campaign_routes/__init__.py` and re-exported in `backend/app/routers/campaigns.py`):
  - `GET /api/campaigns/{campaign_id}/save-world-preview` -> `CampaignSaveWorldPreviewResponse` (`404` on missing campaign/world, `400` on missing active leaf turn with static detail).
  - `POST /api/campaigns/{campaign_id}/save-world` -> `CampaignSaveWorldResponse`:
    - Obtain `lock = _resolve_facade_attr("campaign_turn_gate", campaign_turn_gate).lock_for(campaign_id)`.
    - If `lock.locked()`: immediately raise `HTTPException(status_code=409, detail="A turn or state update is currently in progress for this campaign.")`.
    - Inside `async with lock:`: verify `leaf_turn.telemetry.phase5_pending` is false (raising `HTTPException(status_code=409, detail=...)` if pending), then execute `asave_world_from_campaign`.
    - Map `KeyError` -> `404` (static detail), `SaveWorldValidationError` -> `400` (`exc.user_message`), `ValueError` -> `400` (static detail; never raw `str(exc)`).
- [x] **Stage 2 Incremental Verification:** `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`

---

## Stage 3: Frontend Types, API Client & Modal State Wiring
- [x] Add TypeScript interfaces in `frontend/src/types/world.ts` (re-exported via `frontend/src/types/index.ts`):
  - `CampaignSaveWorldMode`, `CampaignSaveWorldDisabledReason`, `CampaignSaveWorldCounts`, `CampaignSaveWorldDelta`, `CampaignSaveWorldLinkedCharSummary`, `CampaignSaveWorldBrokenArtifactLink`, `CampaignSaveWorldUpdateImpact`, `CampaignSaveWorldPreviewResponse`, `CampaignSaveWorldRequest`, `CampaignSaveWorldResponse`.
- [x] Add `getCampaignSaveWorldPreview(campaignId)` and `saveWorldFromCampaign(campaignId, payload)` in `frontend/src/api/campaigns.ts` (automatically spread onto `api` in `frontend/src/api/index.ts`).
- [x] Extend `frontend/src/hooks/useCampaignShellModals.ts` and `frontend/src/hooks/useWorkspaceCatalogAndNotes.ts`:
  - Add `isSaveWorldModalOpen` state + `dismissFullMapNonce` state in `useCampaignShellModals.ts`, reset `isSaveWorldModalOpen = false` inside `resetCampaignUiState`.
  - Add `newCampaignInitialWorldId: string | null` state in `useWorkspaceCatalogAndNotes.ts` (cleared inside `AppModals.tsx` when `NewCampaignModal` closes or creates a campaign) so **"Start New Campaign"** never mutates `activeWorld` on cancel.

---

## Stage 4: Frontend Modal, Z-Index Layering & Entry Points
*(Keep `SpatialTopologyView.tsx` `<= 800 LOC` [`768` current -> `<= 10 LOC` pure prop forwarding], `LiveInspector.tsx` `<= 800 LOC` [`722` current], `WorldInspectorModal.tsx` `<= 450 LOC` [`367` current], and `07b-guards-seed-and-add-character.css` `<= 1,200 LOC` [`660` current].)*

- [x] Create `frontend/src/components/world/saveWorldFromCampaignHelpers.ts` (pure formatting/state helpers) and `frontend/src/components/SaveWorldFromCampaignModal.tsx`:
  - Export pure presentational view `SaveWorldFromCampaignModalContent` (and optional `initialPreview` / `initialSavedResult` props) so Node-only Vitest (`renderToStaticMarkup`) can render every state deterministically.
  - Portal modal to `document.body` (when `typeof document !== "undefined"`) with `.save-world-modal-backdrop { z-index: calc(var(--z-modal, 1000) + 150); }`, `useOverlayBackHandler({ id: "save-world-modal", isOpen, priority: 20, onClose })`, and `useModalDialog({ isOpen, onClose, disableEscape: saving, dialogRef })`.
  - Render loading/error states, active-branch summary (`counts` + `delta`), `validation_errors` banner (disabling submit), target mode selector (`save_as` default vs `update_existing` with `update_disabled_reason` + `update_impact` inline warning), editable World Name (pre-filled per mode), two opt-in Sequel World checkboxes (default `false`), spoiler notice when `!unlock_lore`, and exclusion reminder.
  - Transition on success to compact post-save view with **Done**, **Edit in World Editor**, and **Start New Campaign**.
- [x] Add styles cleanly in `frontend/src/styles/07b-guards-seed-and-add-character.css` (below `1,200 LOC`, no `!important`, preserving `frontend/src/styles.css` partial list).
- [x] Wire entry points & post-save callbacks:
  - `frontend/src/components/AppSidebar.tsx`: add `onSaveWorldToLibrary?: () => void` + `isSaveWorldDisabled?: boolean` under expanded `Campaign Tools` right beside `Export Campaign`.
  - `frontend/src/components/map/TopologyHeaderToolbar.tsx`, `frontend/src/components/SpatialTopologyView.tsx`, `frontend/src/components/world/inspector/worldInspectorActions.ts`, `frontend/src/components/world/WorldInspectorModal.tsx`, `frontend/src/components/world/inspector/WorldInspectorBaseAndMapTabs.tsx`, `frontend/src/components/LiveInspector.tsx`:
    - Thread `onSaveWorldToLibrary?: () => void` and render toolbar trigger in `TopologyHeaderToolbar.tsx` when `mode === "campaign"` and `onSaveWorldToLibrary` is provided, disabled with tooltip when `effectiveDirty` or `isMutatingLocked`.
    - Wire `dismissFullMapNonce?: number` in `LiveInspector.tsx` (`useEffect` calling `forceCloseFullMap()` when incremented).
  - `frontend/src/components/CampaignModalsHost.tsx`, `frontend/src/components/AppModals.tsx`, and `frontend/src/App.tsx`:
    - Host `<SaveWorldFromCampaignModal />`, refresh `catalog.worlds` (and `catalog.characters` on `update_existing`) via `onWorldSaved`.
    - **Edit in World Editor**: close modal + close map overlays (`campaignWorldSheetTab = null`, increment `dismissFullMapNonce`), call `auth.handleCloseCampaign()`, and call `catalog.setInspectingWorld(savedWorld)`.
    - **Start New Campaign**: close modal + close map overlays (`campaignWorldSheetTab = null`, increment `dismissFullMapNonce` so `.map-fullscreen-modal-backdrop` never obscures `NewCampaignModal`), set `catalog.setNewCampaignInitialWorldId(savedWorld.id)`, and open `catalog.setShowNewCampaignModal(true)`.
- [x] **Stage 4 Incremental Verification:** `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run css:audit && npm --prefix frontend run arch:check`

---

## Stage 5: Tests, Full Verification Matrix & Documentation
- [x] Backend tests (`backend/tests/test_save_world_from_campaign.py`):
  - `save_as` from custom world and from built-in seeded world (`seed_key` cleared, `owner_id` set, unique copy name generated, `unsupported_fields` preserved, source world & source world's linked library characters untouched).
  - Active-branch scoping (includes branch-created locations/containers/edges/lore, applies `campaign_spatial_overrides` including Location Major Event edits, applies location/container lore overrides, respects `campaign_lore_tombstones`, excludes off-branch turns).
  - World Major Events (`is_major_event=True`) excluded by default and converted to `history` (`is_major_event=False`) when `include_major_events=True`.
  - `starting_timestamp` preserved by default and updated to `world_timestamp` when `use_current_clock=True` (with empty-timestamp fallback).
  - Props materialization: restores claimed base props, applies GM-edited/added `spawned_props` (`auto_spawned=False`) without duplicates, retains campaign-scoped `location_props`, drops `/search` `auto_spawned=True` props, remaps `prop.lore_id` (including `origin_lore_id` cases) to new artifact IDs, strips `"artifact"` when artifact lore tombstoned.
  - Global rules & settings isolation: base `WorldGlobalRules` preserved, `unlock_lore` & campaign `world_settings_json` overrides ignored.
  - Media links cloned (`world_media_links` refcounted, `image_media_id` preserved, zero file loss on source world prune) and vector embeddings reused only when `embedding_fingerprint` matches (forcing fresh embed on mismatch, indexing non-secret lore only).
  - `update_existing` CoW path: allowed on live non-seeded user world, freezes old snapshot for campaigns, repoints linked library characters, rejects `seeded_world` / `frozen_cow` (`pending_deletion=1`) / non-owner with `400`, reports accurate `update_impact` (`linked_characters`, `other_campaigns_count`, `broken_artifact_links`) in preview.
  - Spoiler hygiene: preview masks unrevealed secret edges/lore/hidden props & unreachable secret rooms when `unlock_lore=False`, while `POST` preserves unrevealed secrets intact and scrubs unrevealed room names from `SaveWorldValidationError` / `validation_errors`.
  - Concurrency & validation: `409` when `campaign_turn_gate` lock is held or `phase5_pending=True`; `400` on disconnected locations / invalid container hierarchy.
- [x] Frontend Vitest tests (`frontend/src/components/__tests__/saveWorldFromCampaign.test.tsx`):
  - Pure helpers + `ReactDOMServer.renderToStaticMarkup` assertions covering sidebar & map toolbar triggers (including dirty-map disabled state & locked state), modal states (`SaveWorldFromCampaignModalContent` loading, Save As default, `seeded_world` & `frozen_cow` disabled reasons, `update_existing` impact warning, `!unlock_lore` spoiler notice, `validation_errors` banner, Sequel World checkboxes, post-save **Done** / **Edit in World Editor** / **Start New Campaign**).
- [x] Run full verification suite inside `.worktrees/save-world-from-campaign/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  *(Note: `mechanicsCatalog.ts` does not require changes since no core turn/map/CARE mechanic changes, verified via `mechanics:check`.)*

---

## Planned User-Facing Wiki Updates (`../cybercantina-wiki`, Deferred Until Merge)
- `Live-Inspector-Map-and-Timeline.md`: Document **"Save World to Library"** button in the Campaign Sidebar & Campaign Map toolbar, dirty-map prerequisite, spoiler-safe preservation of unrevealed secrets, and post-save quick actions.
- `Authoring-Worlds-Characters-and-Personas.md`: Document creating/updating library worlds from running campaigns (`Save As New World` vs `Update Existing World` CoW rules, built-in seeded copy behavior, and Sequel World options for Major Events & Clock).
- `First-Campaign-and-Interface-Tour.md`: Add **"Save World"** entry to the Campaign Sidebar *Campaign Tools* tour alongside *Export Campaign*.
