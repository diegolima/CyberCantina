---
feature: save-world-from-campaign
target_version: 0.90.0
document_type: frd
status: completed
last_updated: 2026-12-07
---

# Feature Requirements Document (FRD)
## Save World to Library from a Running Campaign

**Status:** Completed (`v0.90.0`)

---

## 1. Problem Statement & Motivation

During an active CyberCantina campaign, the world evolves organically on the campaign branch:
- The Phase 5 Clerk improvises new locations and containers (`created_at_turn_id`).
- Players or GMs create linked locations, edit passages/distances/blockages, regroup containers, and adjust layout coordinates (`campaign_spatial_overrides`).
- The Codex gains campaign-scoped `lore_nodes`, location/container lore overrides (`campaign_location_lore_overrides`, `campaign_container_lore_overrides`), and lore tombstones (`campaign_lore_tombstones`).
- GMs add or modify portable `location_props` in `world_state_snapshots.spawned_props`.

Today, all of that world-building is trapped inside the running campaign's branch state (`campaigns.world_id` + turn-anchored overlays). Players cannot snapshot the evolved map, lore, and props back into their World Library to start fresh campaigns with new characters, parties, or timelines without manually recreating every room, edge, and Codex entry.

---

## 2. Goals & Non-Goals

### Goals
1. Allow players to save the **effective world state** (spatial topology, world/location/container lore, and authored/GM props) of a running campaign's **active branch** (`campaign.active_leaf_turn_id`) into their **World Library**.
2. Default safely to **Save As New World** (creating a clean user-owned world), while offering an optional **Update Existing World** mode when the source world is a live, non-seeded, user-owned library world.
3. Preserve authored secrets (`is_secret` edges, `category = 'secret'` lore, `is_hidden` props) while **resetting discovery / fog-of-war** so future campaigns start unexplored, and keep the pre-save modal **spoiler-safe** when GM Mode (`unlock_lore`) is off.
4. Provide opt-in **"Sequel World"** controls (default **OFF**) to optionally bake surviving World Major Events into world history and/or advance `global_rules.starting_timestamp` to the campaign's current clock.
5. Keep the player inside the running campaign after saving, offering quick post-save actions to stay, jump into the World Editor, or launch a new campaign on the saved world.

### Non-Goals
- **Direct `.zcc` file export from this modal:** Users can export the newly saved world as `.zcc` from the Home World Library if desired.
- **Explicit `world_versions` table / version-restore UI:** Out of scope for this increment; **Update Existing World** reuses CyberCantina's existing Copy-on-Write (`update_world`) lifecycle.
- **Carrying over campaign history or cast:** Turn nodes, timelines/branches, chapters, episodic chunks, GM Talk messages, character rosters, character states/inventories/memories, NPC/player parties, and discovery/fog-of-war state are explicitly excluded.
- **Carrying over campaign behavior overrides:** Per-campaign `campaigns.world_settings_json` overrides and GM Mode (`unlock_lore`) never overwrite `WorldGlobalRules` defaults on the saved world.

---

## 3. Target Modes & Versioning Rules

### 3.1 Save As New World (`mode = "save_as"`, Default)
- Always available regardless of source world provenance.
- Creates a brand-new user-owned world row (`owner_id = current_user.id`, `pending_deletion = 0`) with:
  - `seed_key = NULL`, `seed_version = NULL`, `seed_modified = 0`, `dismissed_seed_version = NULL` (even when the campaign started from a built-in/seeded world such as *The Green Lie*).
  - `unsupported_fields_json` copied from the source world (sanitized via `sanitize_world_unsupported_fields(..., strict=True)`).
  - Editable world name pre-filled via `<Base World Name> (Campaign Copy)` with automatic uniqueness suffixing (`(Campaign Copy 2)`, etc. among `pending_deletion = 0` worlds owned by the user via a self-contained helper in `save_from_campaign.py`). If the user clears/submits a duplicate or edits the name, the submitted non-empty trimmed name (max 160 chars) is persisted.
- Leaves the campaign's source `world_id`, the original library world, and all existing library characters completely untouched (never repoints library characters).

### 3.2 Update Existing World (`mode = "update_existing"`, Optional Secondary Mode)
- Enabled **only** when the campaign's `campaign.world_id` row satisfies **all** of:
  1. `owner_id == current_user.id`
  2. `pending_deletion == 0` (the world is still live in the user's library, not already CoW-frozen)
  3. `seed_key IS NULL` (not a built-in/seeded showcase world)
- World Name input remains editable in `Update Existing World` mode, pre-filled with `source_world_name`.
- When ineligible, the modal disables `Update Existing World` and shows a clear reason:
  - `seeded_world`: *"Built-in worlds always save as a new user-owned copy so showcase updates stay clean."*
  - `frozen_cow` (`pending_deletion == 1`): *"This campaign is pinned to an older world snapshot (the library world was updated separately or in a previous save). Save as a new copy instead."*
  - `not_owner`: *"You can only update worlds you own; save as a new copy instead."*
- When selected and confirmed:
  - Materializes the flattened `WorldUpdatePayload` and runs `update_world` (`WorldsUpdateMixin`) against `campaign.world_id` with precomputed embeddings.
  - Existing CoW semantics remain intact:
    - Because at least this running campaign references `campaign.world_id`, `update_world` marks the old `world_id` as `pending_deletion = 1` (keeping this campaign and any other running campaigns safely pinned to their original snapshot) and inserts a fresh live `world_id` in the library.
    - Active (`pending_deletion = 0`) library characters linked to the old `world_id` repoint to the new `world_id`, with their `equipped`/`inventory` artifact `lore_id`s remapped (or stripped if that artifact lore entry was deleted/tombstoned).
    - **Note:** Because this campaign's own `campaign.world_id` stays pinned to the frozen snapshot, re-opening Save World in this same campaign afterward will naturally show `Update Existing World` disabled (`frozen_cow`).
  - Before confirming `Update Existing World`, the modal renders an **inline impact warning** showing:
    - Count and names of active library characters linked to this world that will repoint;
    - Count of other running campaigns pinned to the old snapshot;
    - Any tombstoned artifact lore entries that would unlink `artifact` items on specific library characters.

---

## 4. Campaign-State Flattening & Materialization Semantics

All state is resolved from the campaign's **currently checked-out branch** (`campaign.active_leaf_turn_id` and its ancestor `valid_turn_ids`).

| Domain | Materialization Rule |
| :--- | :--- |
| **Timelines & Turns** | Snapshot the active branch only (`valid_turn_ids`). Strip `created_at_turn_id`, `superseded_at_turn_id`, `campaign_id`, and `origin_lore_id` from every persisted entity so surviving rows become clean base-world rows. |
| **Containers (`location_containers`)** | Include all surviving branch containers with `campaign_spatial_overrides` baked in (`parent_container_id`, `ui_x`, `ui_y`, `icon`, `name`, `description`, `environmental_tags`), preserving `depth`, `ghost_coords` (remapped to new location IDs), and `image_media_id`. |
| **Locations (`location_nodes`)** | Include all surviving branch locations (excluding superseded ones) with `campaign_spatial_overrides` baked in (`container_id`, `is_entry_exit`, `ui_x`, `ui_y`, `icon`, `name`, `summary`, `description`, `environmental_tags`), preserving `is_starting_location`, `is_character_starting_location`, `is_hub`, `starting_message`, `anchor_location_id` (remapped/sanitized via `sanitize_location_anchors`), and `image_media_id`. Note: Location-scoped Major Events (`scope = "location"`) are stored as `campaign_spatial_overrides` on location `description`/`environmental_tags`, so they are part of current map state and always preserved. |
| **Passages (`location_edges`)** | Include all surviving branch edges between surviving locations (excluding superseded edges), preserving `direction_label`, `compass_direction`, `distance_meters`, `speed_modifier`, `travel_mode`, `obstacles`, `is_blocked`, `is_secret`, `distance_mode`, `is_vertical`. |
| **World / Location / Level-1 Container Lore (`lore_nodes`)** | Include surviving world-level, location-level, and Level-1 container-level lore on the active branch, respecting `campaign_location_lore_overrides`, `campaign_container_lore_overrides`, and `campaign_lore_tombstones`. Preserve `category = 'secret'` on location/container lore; strip `campaign_id`, `created_at_turn_id`, `origin_lore_id`. |
| **World Major Events (`is_major_event = 1`)** | **Excluded by default.** When opt-in `"Include Major Events as World History"` (`include_major_events = true`) is checked, surviving branch World Major Events (`lore_nodes.is_major_event = 1`) are included with `category = 'history'` and `is_major_event = 0`. |
| **Location Props (`location_props`)** | Start from hydrated branch `loc.props` (base `campaign_id IS NULL` rows + any `campaign_id = campaign.id` rows resolved via `_resolve_location_props_map`), then overlay `leaf_turn.world_snapshot.spawned_props`: (1) keep GM-edited/added props (`auto_spawned == False`), replacing matching base `prop.id`s and appending new ones; (2) **restore claimed base props** (ignore `claimed_prop_ids` so picked-up items remain available in fresh campaigns); (3) **drop** `/search`-crit auto-spawned props (`auto_spawned == True`). Preserve `is_hidden`. Remap `prop.lore_id` to the newly created artifact `lore_id` (and strip `"artifact"` flag if that artifact lore was tombstoned). |
| **WorldGlobalRules & Settings** | Preserve base world `genre`, `tone`, `setting_overview`, `tech_or_magic_rules`, and default behavior toggles (`describe_on_first_visit`, `auto_spawn_props_on_search_crit`, `auto_extract_party_routines`), plus `unsupported_fields`. Never carry over `campaigns.world_settings_json` overrides or `unlock_lore`. |
| **World Clock (`starting_timestamp`)** | Keep base `global_rules.starting_timestamp` by default. When opt-in `"Advance starting clock to current campaign time"` (`use_current_clock = true`) is checked, set `starting_timestamp` to `leaf_turn.world_snapshot.world_timestamp` if non-empty (falling back to base `starting_timestamp` otherwise). |
| **Media (`world_media_links`, `media_assets`)** | Clone `world_media_links` (`sort_order`, `label_override`) onto the target world without duplicating files on disk (refcounted `media_assets`). Preserve `location.image_media_id` and `container.image_media_id` for valid linked image assets. |
| **Embeddings (`vector_entries`)** | Reuse existing cached `embedding_blob`s from the source world and campaign (`campaign_id IS NULL OR campaign_id = '' OR campaign_id = ?`) matching `(title, content, keywords_json)` and compatible `embedding_fingerprint` (`IS NULL OR = current_embedding_fingerprint()`), stamp `embedding_fingerprint = current_embedding_fingerprint()` on copied rows, and asynchronously pre-embed only net-new/edited/stale-fingerprint non-secret lore via `_compute_missing_embeddings`. Never index `category = 'secret'` lore. |
| **Discovery / Fog of War** | Reset completely (`visited_location_ids`, `visited_container_ids`, `revealed_lore_ids`, `revealed_edge_ids`, `revealed_prop_ids` are campaign snapshot fields and are never written to base worlds). |
| **Validation** | Run `validate_container_hierarchy_integrity` and `validate_world_reachability` before committing. Reject invalid/disconnected graphs with `400` and an actionable validation message, and surface pre-flight `validation_errors` in `GET /save-world-preview`. |

---

## 5. Access Control & Spoiler Hygiene

- **Player Access:** Any authenticated owner of the campaign may save the world at any time — **not** gated on GM Mode (`unlock_lore = true`).
- **Server Materialization:** Always materializes the **full unmasked** effective branch world (including unrevealed `is_secret` edges, `category = 'secret'` lore, and `is_hidden` props) so saved worlds are complete and internally consistent.
- **Spoiler-Safe Preview & Notices when `unlock_lore = false`:**
  - The modal shows a clear notice: *"Secrets and hidden passages from this world are preserved in the saved copy. Opening the saved world in the World Editor will reveal them."*
  - The pre-save diff summary returned by `GET /api/campaigns/{campaign_id}/save-world-preview` **must mask unrevealed items** when `unlock_lore = false`:
    - Locations: exclude locations not reachable via non-secret or revealed edges (`_resolve_revealed_edge_state` + `compute_non_secret_reachable_location_ids`).
    - Containers: exclude containers whose entire descendant location set is hidden from player view (unless already in `visited_container_ids`).
    - Edges: exclude unrevealed `is_secret` edges.
    - Lore: exclude unrevealed `category = 'secret'` lore (and lore belonging to hidden locations/containers).
    - Props: exclude unrevealed `is_hidden` props (and props on hidden locations).
  - If `validate_world_reachability` or `validate_container_hierarchy_integrity` fails while `unlock_lore = false`, scrub unrevealed entity names and emit a curated non-spoiler message (*"Cannot save world: one or more locations are disconnected from the starting location or have an invalid container hierarchy. Enable GM Mode or inspect passages on the map to repair them."*).

---

## 6. UI Entry Points, Modal Flow & Post-Save UX

### 6.1 Entry Points
1. **Campaign Sidebar (`AppSidebar.tsx`)**:
   - In expanded mode under `Campaign Tools` (right beside `Export Campaign`, matching `Export Campaign`'s placement), disabled while `isSaveWorldDisabled` / `isCampaignMutatingLocked` is true (active turn stream / Phase 4 / Phase 5 pending).
2. **Campaign Map Modal Toolbar (`TopologyHeaderToolbar.tsx` / `SpatialTopologyView.tsx`)**:
   - Rendered when `mode === "campaign"` and `onSaveWorldToLibrary` is provided.
   - Disabled with an explanatory tooltip if the map editor currently has unsaved local edits (`effectiveDirty`) — instructing the user to save map changes first — or if `isMutatingLocked` is true.

### 6.2 Confirmation Modal (`SaveWorldFromCampaignModal.tsx`)
- Portaled to `document.body` above both `WorldInspectorModal` and `LiveInspector` full-screen map (`.save-world-modal-backdrop { z-index: calc(var(--z-modal, 1000) + 150); }`, `useOverlayBackHandler` `priority: 20`, `useModalDialog` focus trap & `Escape`).
- Fetches `GET /api/campaigns/{campaign_id}/save-world-preview` on open.
- Displays:
  - **Active Branch Summary**: counts of locations, containers, passages, lore entries, props, plus a compact `+N added / ~N modified / N removed` delta pill row relative to the base world (spoiler-safe when `unlock_lore = false`).
  - **Pre-Flight Validation Banner**: if `preview.validation_errors.length > 0`, displays the error(s) inline and disables the submit button.
  - **Target Mode Selector**: radio/cards for `Save as New World` (default) and `Update Existing World` (disabled with `update_disabled_reason` explanation if `can_update_existing === false`).
  - **World Name Input**: editable in both modes (pre-filled with `suggested_copy_name` in `save_as`, or `source_world_name` in `update_existing`).
  - **Inline Impact Warning** (when `Update Existing World` is selected): lists linked library characters, other active campaigns, and any tombstoned artifacts that would unlink character items.
  - **Sequel World Options** (both unchecked by default):
    - `[ ] Include Major Events as World History (N)` (disabled when `counts.major_events === 0`).
    - `[ ] Advance starting clock to current campaign time (<current_world_timestamp>)`.
  - **Spoiler Notice** (when `!unlock_lore`): concise banner noting unrevealed secrets are preserved and visible in the World Editor.
  - **Exclusion Reminder**: one-line note that timelines, characters, memories, parties, and exploration/fog-of-war state are not copied.
- Footer actions: `Cancel` and `Save World` (or `Update World` when `mode === "update_existing"`).

### 6.3 Post-Save Success View
- Keeps the user inside the running campaign and switches the modal body to a compact confirmation state (while refreshing `catalog.worlds`, and `catalog.characters` if `mode === "update_existing"`):
  - Summary banner showing the saved world's name and mode (`Saved "<Name>" to World Library` or `Updated "<Name>" in World Library`).
  - Three quick-action buttons:
    1. **Done** — closes the modal and stays in the running campaign.
    2. **Edit in World Editor** — closes the modal, exits the active campaign cleanly (`handleCloseCampaign`), and opens `WorldInspectorModal` for the saved `WorldRecord`.
    3. **Start New Campaign** — closes the modal (plus dismisses any open campaign map overlays — `campaignWorldSheetTab` and `LiveInspector` full-screen map via `dismissFullMapNonce` — so `NewCampaignModal` is never hidden behind `.map-fullscreen-modal-backdrop`) and opens `NewCampaignModal` pre-selected to `savedWorld.id` via `newCampaignInitialWorldId`.

---

## 7. Backend API Contract

### `GET /api/campaigns/{campaign_id}/save-world-preview`
- **Auth & Ownership:** Requires authenticated user owning `campaign_id` (`404` if not found, `400` if campaign has no `active_leaf_turn_id`).
- **Response (`CampaignSaveWorldPreviewResponse`):**
  - `campaign_id: str`
  - `source_world_id: str`
  - `source_world_name: str`
  - `suggested_copy_name: str`
  - `can_update_existing: bool`
  - `update_disabled_reason: Literal["seeded_world", "frozen_cow", "not_owner"] | None`
  - `current_world_timestamp: str`
  - `base_starting_timestamp: str`
  - `unlock_lore: bool`
  - `counts: CampaignSaveWorldCounts` (`locations`, `containers`, `edges`, `lore_nodes`, `props`, `major_events`) — spoiler-filtered when `unlock_lore = false` (except `major_events` which are world-level events).
  - `delta: CampaignSaveWorldDelta` (`locations_added`, `locations_removed`, `containers_added`, `edges_added`, `edges_removed`, `lore_added`, `lore_removed`, `props_added_or_edited`) — spoiler-filtered when `unlock_lore = false`.
  - `validation_errors: list[str]` (empty when valid; spoiler-scrubbed when `unlock_lore = false`).
  - `update_impact: CampaignSaveWorldUpdateImpact | None` (`linked_characters: list[{id, name}]`, `other_campaigns_count: int`, `broken_artifact_links: list[{character_id, character_name, item_name, artifact_title}]`).

### `POST /api/campaigns/{campaign_id}/save-world`
- **Concurrency:** Obtains `lock = _resolve_facade_attr("campaign_turn_gate", campaign_turn_gate).lock_for(campaign_id)`. If `lock.locked()`, fails fast with `409 Conflict` (`"A turn or state update is currently in progress for this campaign."`). Inside `async with lock:`, verifies `leaf_turn.telemetry.phase5_pending` is false (raising `409 Conflict` if true).
- **Request (`CampaignSaveWorldRequest`):**
  - `mode: Literal["save_as", "update_existing"] = "save_as"`
  - `name: str` (non-empty trimmed, max 160 chars)
  - `include_major_events: bool = False`
  - `use_current_clock: bool = False`
- **Validation & Errors (curated non-stack-trace `detail` strings):**
  - `404` if campaign/world not found or unauthorized.
  - `400` (`SaveWorldValidationError` / `ValueError`) if `mode == "update_existing"` is disallowed (`seeded_world` / `frozen_cow` / `not_owner`), `name` is blank, campaign has no active leaf turn, or materialized world fails `validate_container_hierarchy_integrity` / `validate_world_reachability`.
  - `409` if `campaign_turn_gate` lock is held or `phase5_pending` is true.
- **Response (`CampaignSaveWorldResponse`):**
  - `world: WorldRecord` (the newly created or CoW-updated live library world)
  - `mode: Literal["save_as", "update_existing"]`
  - `major_events_included: int`
