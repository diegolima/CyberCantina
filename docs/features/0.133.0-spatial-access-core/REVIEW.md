---
feature: spatial-access-core
epic: spatial-access-and-locks
github_issue: 27
target_version: 0.133.0
document_type: review
status: completed
last_updated: 2026-12-14
---

# Pre-Implementation Architectural Review
## Spatial Access & Locks #1: Core

**Epic:** [Epic: Spatial Access & Locks](../../epics/spatial-access-and-locks.md) | **Issue:** [#27](https://github.com/diegolima/CyberCantina/issues/27)

---

## Traps, Edge Cases & Planned Mitigations

### 1. `tach.toml` & Leaf Schema Layering Cycle Trap
- **Trap:** `MovementLinkOverride` currently lives in `backend/app/schemas/party.py` (which imports `app.schemas.appointments`). Having `ItemInstance` (`schemas/character/items_and_markup.py`), `PersonaItemInstance` (`schemas/persona.py`), and `LocationProp` (`schemas/world/entities.py`) import `schemas/party.py` creates cross-domain schema coupling, and `backend/tach.toml` strictly scopes `app.engine.movement` to `["app.engine.world_clock", "app.schemas"]`.
- **Mitigation:**
  - Extract `MovementLinkOverride`, `directed_edge_key`, `parse_directed_edge_key`, and `_dedupe_schema_link_overrides` into a leaf module `backend/app/schemas/spatial_links.py` with zero sibling schema imports, and re-export `MovementLinkOverride` from `app.schemas.party` for full backward compatibility.
  - Register `app.engine.spatial_access` in `backend/tach.toml` (`depends_on = ["app.schemas"]`) and add `"app.engine.spatial_access"` to `depends_on` for `app.engine.movement`, `app.engine.parties`, `app.engine.context`, `app.engine.phase1_pre`, `app.engine.clerk`, and `app.db`.

### 2. CoW `edge_id` Supersession vs. `edge_block_overrides` Keying Trap
- **Trap:** In `backend/app/db/repos/campaign_spatial/edges.py` (`_apply_edge_updates_conn`), editing a campaign edge whose `created_at_turn_id != leaf_turn_id` supersedes the old row and inserts a brand-new `edge_<hex>` ID. If `world_state_snapshots.edge_block_overrides` were keyed by `edge_id`, any subsequent CoW edge edit would silently orphan the branch's unlock/relock state.
- **Mitigation:**
  - Key `WorldStateSnapshot.edge_block_overrides` by canonical directed location-pair string `directed_edge_key(from_location_id, to_location_id)` (`f"{from_id}->{to_id}"`), matching `MovementLinkOverride`.

### 3. Phase 5 Clerk Stage-Ordering Dead End (NPCs in Stage 4A, Player Custody in Stage 5)
- **Trap:**
  - `ctx.updated_states_by_char` (post-transfer NPC `equipped` and `inventory` + resolved end locations) is constructed in **Stage 4A** (`stage4_characters.py`), whereas player transfers and `claimed_props` pickups currently settle inside `_update_player_post_turn_state` in **Stage 5** (`stage5_memories_events_indexing.py:271`), **after** Stage 4B (`stage4_movement_gossip.py`) off-screen movement has already run.
  - Running `apply_spatial_access_mutations(ctx)` between Stage 3 and Stage 4A would see neither `ctx.updated_states_by_char` nor settled player items, while running it in Stage 5 would leave Stage 4B off-screen NPCs blind to same-turn branch unlocks or received keys.
- **Mitigation:**
  - Extract/run player post-turn physical/inventory/prop-claim settlement (including propagating `claimed_prop.unlocks_links`!) into a Stage 4A.5 helper invoked **after Stage 4A (`reconcile_character_states_with_care`)** and **before** `apply_spatial_access_mutations(ctx)`, caching `(resolved_player_stance, resolved_player_context, added_player_items, removed_player_item_ids)` on `ctx` for Stage 5 DB commit.
  - Run `apply_spatial_access_mutations(ctx)` immediately after Stage 4A + player custody settlement and **before Stage 4B (`advance_movements_routines_and_gossip`)**.

### 4. Live-Merge & `/retry-phase5` Overwrite Traps (`post_clerk.py` & `base.py`)
- **Trap:**
  1. `_merge_live_clerk_persona_items` (`backend/app/db/repos/turns/post_clerk.py:147`) has two branches: when `claimed_player_items is not None or removed_player_item_ids is not None`, it copies `live_equipped`/`live_inventory` directly (discarding Clerk mutations on already-held items!); in the `_overlay` branch, it copies `note`, `flags`, `lore_id`, `is_secret`, `trigger_keywords` from `live` onto `clerk` items (discarding `unlocks_links` if not merged!). `_merge_live_clerk_state_items` (`backend/app/db/repos/base.py:226`) similarly overwrites `clerk` metadata from `live`.
  2. `_merge_and_update_post_clerk_world_snapshot_conn` (`post_clerk.py:47`) unions `revealed_*` and `claimed_*` columns with `existing_ws`; doing the same dict-merge on `edge_block_overrides_json` would prevent `/retry-phase5` from ever reverting a prior attempt's unlock or relock!
- **Mitigation:**
  - In **both** branches of `_merge_live_clerk_persona_items` and in `_merge_live_clerk_state_items`, merge `unlocks_links` as the deduplicated union of `live.unlocks_links` and `clerk.unlocks_links` (matching by `id` or `normalize_item_key(name)`).
  - Write `edge_block_overrides_json` and `player_bypass_blocked_links_json` **authoritatively** from `updated_world_snapshot.edge_block_overrides` and `updated_persona_turn_state.player_bypass_blocked_links` (never unioning with `existing_ws`), seeded strictly from `prior_branch_turns[-1]` in `stage2_clock_reveals_props.py` so `/retry-phase5` is 100% idempotent.

### 5. `location_props` & 5 `persona_turn_states` Upsert Sites Wiping New Columns
- **Trap:**
  1. `LocationProp` persists in `location_props` SQLite rows across `worlds/{read,create,update_graph,save_from_campaign}.py`, `campaign_map_update.py`, and `campaign_lore_items/props.py` (`transfer_campaign_prop`); without `location_props.unlocks_links_json`, prop bindings vanish on save/reload/claim.
  2. `persona_turn_states` is read/written in **5** separate places (`save_turn.py:207-234` turn carry-forward, `post_clerk.py:245-264`, `personas.py:777-860`, `campaign_lore_items/persona_items.py:641-705`, and `campaign_lore_items/props.py:317-351`). Missing `player_bypass_blocked_links_json` in `save_turn.py` drops clearance on the very next turn, and `INSERT ... ON CONFLICT DO UPDATE` in `persona_items.py` / `props.py` / `personas.py` can fail to carry it forward on row creation.
  3. `WorldStateSnapshot` is constructed/hydrated in `save_turn.py:87-179`, `props_and_hydration.py` (3 `SELECT` queries at lines 248, 333, 390 + line 565), `slim_bundle.py:58`, `phase4_stream.py:284`, `stage2_clock_reveals_props.py:296`, and `campaign_spatial/overrides.py:125`.
- **Mitigation:**
  - Add `location_props.unlocks_links_json`, `world_state_snapshots.edge_block_overrides_json`, and `persona_turn_states.player_bypass_blocked_links_json` in `m0011_spatial_access_core.py` + `schema.sql`, and update every single read/write site listed above (including `persona_id is None` campaigns).

### 6. Escort Bystander Leak Trap
- **Trap:** Checking "any co-present NPC in the room" for `accessible_escort` in Zone 4 or Phase 1 would mark `Dean's Office` as `ACCESSIBLE (escort)` for Jake simply because Dean Veronika is standing in `The Great Hall`.
- **Mitigation:**
  - Restrict `accessible_escort` strictly to **co-located active player-party companions** (`USER_PARTY_MEMBER_ID` party in `world_snapshot.parties`), never arbitrary co-present bystanders.

### 7. Code-Size Budget Trap (`MapLinkInspectorSection.tsx`, `orchestration.py`, `prompt_blocks.py`, `zone4_ephemeral.py`)
- **Trap:** `scripts/code_budget_baseline.json` caps `MapLinkInspectorSection.tsx` at `1205` LOC (currently `1202`, only 3 lines of headroom) and `orchestration.py` at `800` LOC (currently `790`, only 10 lines of headroom); `prompt_blocks.py` (`748`) and `zone4_ephemeral.py` (`751`) also sit near the 800-LOC cap.
- **Mitigation:**
  - Extract `frontend/src/components/map/DirectionalBlockControl.tsx` so `MapLinkInspectorSection.tsx` shrinks below `1202` LOC.
  - Project branch lock overrides and per-unit `unlocks_links` onto shallow `LocationEdge` copies at movement orchestration boundaries (`apply_edge_block_overrides` / `resolve_unit_traversable_edges` in `spatial_access.py`) instead of adding parameter plumbing across `routing.py`, `advancement.py`, `routine_advancement.py`, `routines.py`, `plan_builder.py`, `appointment_*`, and `orchestration.py` (`orchestration.py` stays well under `800` LOC).
  - Keep resolver and Clerk mutation code in dedicated modules (`spatial_access.py`, `clerk/spatial_access_mutations.py`).

### 8. Pydantic v2 Local LLM JSON Grammar, Over-Triggering & Spoiler Boundary
- **Trap:** Default-valued Pydantic fields drop from JSON Schema `required` lists; small Clerk models could emit spurious grants on escorted/stealth turns or target unrevealed `is_secret` edges.
- **Mitigation:**
  - Decorate `SpatialAccessMutationSpec` with `ConfigDict(json_schema_extra=require_schema_properties())` and list `spatial_access_mutations` in `WorldPostTurnDelta` required properties.
  - Filter `Spatial Access Candidates` in `stage0_dispatch.py` by revealed-edge visibility (`is_edge_revealed` / `gm_unlocked`), reject mutations on unrevealed secret edges in `spatial_access_mutations.py`, validate `item_id` against post-transfer held inventory, default `bind_item_key` `bidirectional=True`, and provide explicit negative examples (`one_time_bypass` = `[]`) in `DEFAULT_POST_TURN_CLERK_SYSTEM`.

### 9. Directional Lock Backward Compatibility & `PUT /map` Preservation
- **Trap:** Existing tests/callers pass `{ is_blocked }` without `reciprocal_is_blocked`, and `PUT /api/campaigns/{id}/map` (`campaign_map_update.py`) syncs bulk map edits.
- **Mitigation:**
  - `reciprocal_is_blocked: bool | None = None` updates both edges symmetrically when `None`, and independently when explicit; verify `campaign_map_update.py` preserves per-edge `is_blocked` cleanly.
