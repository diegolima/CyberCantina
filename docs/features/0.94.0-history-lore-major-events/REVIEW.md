---
feature: history-lore-major-events
target_version: 0.94.0
document_type: review
status: completed
last_updated: 2026-12-07
---

# Pre-Implementation Architectural Review
## Link Major Events to History Lore, Temporal Cutoff & Codex Navigation

---

## Traps, Edge Cases & Planned Mitigations

### 1. SQLite `ALTER TABLE ADD COLUMN` vs. Cross-Column Table CHECK Constraints
- **Trap:** SQLite `ALTER TABLE lore_nodes ADD COLUMN ...` cannot append table-level cross-column CHECK constraints (such as `category = 'history' OR ...`) without a full table rebuild under `PRAGMA foreign_keys = OFF`, which would cause DDL divergence between fresh `schema.sql` databases and upgraded databases running `m0003`.
- **Mitigation:**
  - Keep the SQLite schema change strictly a single-column constraint: `event_timestamp TEXT NULL CHECK(event_timestamp IS NULL OR length(trim(event_timestamp)) <= 64)` in both `backend/app/db/schema.sql` and `m0003_lore_event_timestamp.py` (plus `legacy_lore.py`).
  - Enforce cross-column invariants (`category != 'history' => event_timestamp = None, is_major_event = False` and `container_id is not None => is_major_event = False`) across Pydantic `@model_validator`s (`LoreNode`, `WorldLoreNodeDraft`, `LocationLoreNodeDraft`, `GmWorldLoreDraftLLMOutput`), repository write helpers, and frontend state handlers.
  - Run one-time cleanup `UPDATE`s inside `m0003` to clear stale `event_timestamp` / `is_major_event` on any pre-existing non-`history` or container rows.

### 2. Silent Data Loss in World Editor Diffs, `update_world`, `save_from_campaign`, and GM Codex Upserts
- **Trap:** Auditing every `lore_nodes` write path reveals multiple places that currently omit `is_major_event` or perform full-list rewrites that would silently drop `event_timestamp` and `is_major_event`:
  1. `backend/app/db/repos/worlds/read.py:32` (`_canonical_lore_tuples`) compares only `(id, title, category, content, entity_tags)` — editing only `event_timestamp` or `is_major_event` in World Editor causes `_world_payload_differs` to return `False` and skip saving!
  2. `backend/app/db/repos/worlds/update_graph.py` (all 3 `INSERT INTO lore_nodes` statements at lines 381, 502, 578) omits `is_major_event` (and `event_timestamp`) — which also breaks `Save World -> Update Existing World` mode since it delegates to `update_world`.
  3. `backend/app/db/repos/worlds/save_from_campaign.py` (3 `INSERT INTO lore_nodes` statements at lines 260, 342, 399) omits `is_major_event` and `event_timestamp`.
  4. `backend/app/db/repos/campaign_lore_items/lore_entries.py:63-96` (`aupsert_campaign_world_lore_entry`) rebuilds the entire `world_lore_nodes` draft list and calls `_aupdate_campaign_scoped_lore`; if sibling `existing` rows or the target `draft` omit `event_timestamp` / `is_major_event`, saving one GM Talk Codex entry wipes those fields off every other Major Event in the campaign!
  5. `backend/app/services/zcc/ingest_worlds.py` (3 `INSERT INTO lore_nodes` statements at lines 199, 314, 369) currently omits `is_major_event` completely.
  6. `frontend/src/components/world/inspector/worldInspectorActions.ts:385-393,491-529` strips `LoreNode` down to `{ id, title, content, category, entity_tags }` when building `flushedCampaignLore` and `flushedWorldLore`.
- **Mitigation:** Wire `event_timestamp` and `is_major_event` explicitly into every single write, diff, serialization, and frontend flush site listed above (covered item-by-item in `PLAN.md` Stages 1–4), and add regression tests for saving `event_timestamp` / `is_major_event`-only edits in World Editor, GM Mode, Save World (`save_as` + `update_existing`), GM Talk Codex upsert, and `.zcc` import/export.

### 3. Vector Blob-Cache Key Consistency & Prompt Formatting (`zone4_ephemeral.py`)
- **Trap:** Precomputed embedding caches (`existing_blobs` / `precomputed_embeddings` in `worlds/update.py`, `worlds/update_graph.py`, `worlds/save_from_campaign.py`, and `campaign_lore_items/lore.py`) key blobs by `(vec_title, content, keywords_json)`. If `vector_store.upsert_entry` formats `[event_timestamp]` differently from precomputation or `m0003`, every `history` entry misses the blob cache and triggers redundant/broken embedding calls; additionally, Zone 4 injects local/container lore directly in `backend/app/engine/context/zone4_ephemeral.py:617-621,648-652` (there is no `format_location_lore_for_prompt` helper).
- **Mitigation:**
  - Define one canonical pair of helpers in `backend/app/db/repos/base.py`: `format_lore_display_title(title, category, event_timestamp)` and `format_lore_vector_fields(scope_kind, scope_name, title, category, event_timestamp, entity_tags)`.
  - Use those helpers identically across every vector precompute, blob-cache lookup, and upsert site (`worlds/create.py`, `worlds/update.py`, `worlds/update_graph.py`, `worlds/save_from_campaign.py`, `campaign_lore_items/lore.py`, `campaign_lore_items/lore_entries.py`, `seed.py`, `seed_updates.py`, `zcc/ingest_worlds.py`, `zcc/campaign_ingest_state.py`, `zcc/campaign_remap_core.py`, `m0003_lore_event_timestamp.py`) and in `zone4_ephemeral.py`.

### 4. Boundary Condition (`<=` vs. `<`) & Date-Only vs. `HH:MM` Comparisons
- **Trap:** When saving a sequel world with `Advance starting clock` enabled, `target_starting_timestamp` equals `leaf_turn.world_snapshot.world_timestamp`—which is the exact timestamp of a finale-turn Major Event. A strict `<` comparison would silently drop the climactic event. Similarly, if a user sets `event_timestamp = "2094-11-14"` (date-only) while `target_starting_timestamp = "2094-11-14 08:00"`, parsing date-only naively or comparing strings fails edge cases.
- **Mitigation:**
  - Create pure module `backend/app/db/repos/worlds/history_clock_filter.py` with `is_history_lore_within_starting_clock(...)`.
  - Use **`<=`** (at or before) for all comparisons.
  - Parse `YYYY-MM-DD HH:MM` via `parse_world_timestamp`; when `event_timestamp` is strictly date-only (`YYYY-MM-DD`), compare `event_date <= target_dt.date()`.

### 5. Undated `history` Lore, Custom/Fantasy Calendars & Base-World Major Event Preservation
- **Trap:** Existing base-world `history` entries have `event_timestamp = None`, worlds with custom/fantasy clocks (`"3rd of Frostfall, Year 412"`) cannot be parsed chronologically, and Campaign 2 (inheriting `is_major_event = True` entries from Campaign 1) would lose Campaign 1's milestones if `include_major_events = False` filtered all `is_major_event` rows.
- **Mitigation:**
  - **Undated (`event_timestamp is None`):** Always retained regardless of `allow_future_history`.
  - **Unparseable custom/fantasy calendars:** Exact string equality (`event_ts == target_ts`) passes; otherwise use **provenance fallback** (keep base-world `created_at_turn_id is None and campaign_id is None`; exclude campaign-created when `use_current_clock = False` unless `allow_future_history = True`).
  - **Base-world Major Event preservation:** Gate `include_major_events` strictly on **campaign-created** Major Events (`ln.is_major_event and (ln.campaign_id is not None or ln.created_at_turn_id is not None)`) across both World and Location scopes; count both in `counts.major_events`.

### 6. Spoiler-Masking Gap in `SaveWorldFromCampaignPreviewResponse` (`unlock_lore = False`)
- **Trap:** `save_from_campaign_preview.py:_compute_save_world_preview_metrics` uses `_project_player_visible_preview` to hide unvisited locations/containers and unrevealed secrets when GM Mode (`unlock_lore`) is off. If `counts.major_events` or `future_history_excluded_counts` counts raw `branch_world` nodes across unvisited locations, it leaks spoiler counts to players.
- **Mitigation:** Compute both `counts.major_events` and the 4-state `future_history_excluded_counts` matrix over the **player-visible projection** (`vis_world_lore`, `vis_locs`, `vis_conts`) when `unlock_lore = False`, and over the full materialized graph when `unlock_lore = True`.

### 7. Location Major Event `LoreNode` CoW, Tombstones & `campaign_location_lore_overrides`
- **Trap:** `_resolve_scoped_lore_map` (`worlds/read.py:309-314`) and `_is_scoped_lore_row_eligible` (`vector_store.py:438-440`) filter out `campaign_id IS NULL` rows whenever `campaign_location_lore_overrides` contains `(campaign_id, location_id)`, and `_reconcile_scoped_lore_rows_conn` (`lore.py:214-310`) previously hardcoded `is_major_event = 0` on inserts and ignored `event_timestamp`.
- **Mitigation:**
  - Clerk-inserted Location Major Events set `campaign_id = ctx.campaign_id`, `created_at_turn_id = ctx.completed_turn.id`, `is_major_event = 1`, `event_timestamp = ctx.new_timestamp`, passing both resolvers regardless of legacy override rows.
  - Update `_reconcile_scoped_lore_rows_conn` (`lore.py`) to compare and persist `event_timestamp` and `is_major_event` (forcing `is_major_event = 0` on `container` scope and clearing both when `category != "history"`).
  - Update `aupdate_campaign_major_event` and `delete_campaign_major_event` (`lore_entries.py`) to resolve, CoW-fork, and tombstone/delete across **both** `_resolve_world_lore_list` and `_resolve_location_lore_map`.

### 8. Legacy Migration `m0003` Safety, ReDoS Hygiene & Pre-`m0003` Location Events
- **Trap:** Legacy Major Events stored `"YYYY-MM-DD - Evocative Title"` across `lore_nodes`, `vector_entries`, and `turn_nodes.post_turn_json`, and pre-`m0003` `scope == "location"` Major Events have `lore_node_id = None`. Regexes with `.*?` risk CodeQL `py/polynomial-redos`.
- **Mitigation:**
  - Use strictly linear `.find(" - ")` splitting (zero regex backtracking) to strip legacy date prefixes from `lore_nodes.title`, `vector_entries.title`, and `post_turn_json.major_event.title`.
  - When `created_at_turn_id` exists, look up `world_state_snapshots.world_timestamp` and prefer the full timestamp when its date matches the stripped date prefix.
  - For non-deleted legacy `scope == "location"` Major Events with `lore_node_id IS NULL` whose `location_id` still exists in `location_nodes`, backfill a branch-safe Location `history` `LoreNode` (`is_major_event = 1`, `created_at_turn_id = turn.id`) and set `major_event.lore_node_id` inside `m0003`.

### 9. Dual Source-of-Truth Drift (`lore_nodes` vs. `turn_nodes.post_turn_json`)
- **Trap:** GM edits or category changes in Codex (`PUT /api/campaigns/{id}/lore` or `.../locations/{loc_id}/lore`) do not touch `turn_nodes.post_turn_json.major_event`.
- **Mitigation:** Treat `lore_nodes` as canonical in `buildStoryMajorEvents` (`storyMajorEvents.ts`): always read `title`, `summary` (`content`), `keywords` (`entity_tags`), and `eventTimestamp` (`event_timestamp`) from the live `LoreNode` when present, and omit the event if the linked `LoreNode` is tombstoned/deleted or reclassified away from `history` (`!ln.is_major_event`).

### 10. Codex Deep-Link Navigation, Collapsed Ancestor Containers & Return Flow
- **Trap:** Focusing a nested Location inside a collapsed container in `WorldCodexTab` leaves it hidden unless its ancestor containers are expanded, and `useWorldCodexState.ts` currently tracks `mechanicsReturnTarget` only for `kind === "mechanics"` (`WorldCodexTab.tsx:77`).
- **Mitigation:**
  - Generalize `mechanicsReturnTarget` -> `codexReturnTarget` across `useWorldCodexState.ts` and `WorldCodexTab.tsx`, rendering **`Return to {codexReturnTarget.label}`** for any section when set.
  - Add `handleOpenStoryMajorEventInCodex` and `handleReturnToStoryMajorEvents` in `useCampaignShellModals.ts`, wired through `CampaignModalsHost.tsx` -> `WorldInspectorModal.tsx` -> `WorldCodexTab.tsx`.
  - When `useWorldCodexState.ts` receives `{ kind: "location", locationId, loreId }`, walk `container_id` -> `parent_container_id` to add all ancestor containers into `expandedContainerIds`, select `loc:<locationId>`, and thread `highlightedLoreId` to `CodexLocationDetail.tsx` -> `MapLoreSection.tsx` to scroll/highlight the matching entry (gracefully opening the Location without requiring `loreId` if `loreId` is omitted/missing).

### 11. Code-Size Budgets (`<= 800 LOC` Files, `<= 150 LOC` Functions) & Accessible Header Markup
- **Trap:** Target files near the 800-LOC CI limit (`StoryModal.tsx` at 789 LOC, `CodexMasterPane.tsx` at 720 LOC, `save_from_campaign_preview.py` at 683 LOC, `SaveWorldFromCampaignModal.tsx` at 609 LOC, `CodexDetailPane.tsx` at 595 LOC, `lore_entries.py` at 594 LOC), plus invalid nested `<button>` if a quick-open icon button is placed inside `.story-major-event-header`.
- **Mitigation:**
  - Extract `frontend/src/components/story/StoryMajorEventsTab.tsx` out of `StoryModal.tsx`.
  - Extract `backend/app/db/repos/worlds/history_clock_filter.py` out of `save_from_campaign_preview.py`.
  - Share `_insert_clerk_major_event_lore_conn` inside `lore_entries.py` (keeping all functions `<= 100 LOC`).
  - Wrap each Major Event header in `<div className="story-major-event-header-row">` with expand/collapse `<button>` and quick-open Codex `<button>` as **siblings**.
