---
feature: spatial-access-core
epic: spatial-access-and-locks
github_issue: 27
target_version: 0.133.0
document_type: plan
status: completed
last_updated: 2026-12-14
---

# Implementation Plan — Spatial Access & Locks #1: Core

**Epic:** [Epic: Spatial Access & Locks](../../epics/spatial-access-and-locks.md) | **Issue:** [#27](https://github.com/diegolima/CyberCantina/issues/27)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/spatial-access-core` (`feat/spatial-access-core`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Leaf Schemas, SQLite Migration & Complete Repository Hydration
*(Keep all `.py` files `<= 800 LOC`, every function `<= 150 LOC`, `orchestration.py <= 800 LOC`, `MapLinkInspectorSection.tsx <= 1205 LOC`.)*

- [x] Create leaf module `backend/app/schemas/spatial_links.py` containing `MovementLinkOverride`, `directed_edge_key`, `parse_directed_edge_key`, and `_dedupe_schema_link_overrides`; re-export `MovementLinkOverride` from `backend/app/schemas/party.py`.
- [x] Update item, prop, and snapshot schemas:
  - Add `unlocks_links: list[MovementLinkOverride]` (default `[]`, `max_length=32`) to `ItemInstance` (`backend/app/schemas/character/items_and_markup.py`), `PersonaItemInstance` (`backend/app/schemas/persona.py`), and `LocationProp` (`backend/app/schemas/world/entities.py`, inherited by `SpawnedLocationProp` in `backend/app/schemas/turn/pre_turn.py`).
  - Add `player_bypass_blocked_links: list[MovementLinkOverride]` (default `[]`, `max_length=64`) to `PersonaTurnStateSnapshot` (`backend/app/schemas/persona.py`).
  - Add `edge_block_overrides: dict[str, bool]` (default `{}`) to `WorldStateSnapshot` (`backend/app/schemas/turn/pre_turn.py`).
- [x] Create `backend/app/db/migrations/versions/m0011_spatial_access_core.py` (auto-discovered by `discover_migrations()` in `registry.py`) and update `backend/app/db/schema.sql`:
  - `location_props.unlocks_links_json TEXT NOT NULL DEFAULT '[]'`
  - `world_state_snapshots.edge_block_overrides_json TEXT NOT NULL DEFAULT '{}'`
  - `persona_turn_states.player_bypass_blocked_links_json TEXT NOT NULL DEFAULT '[]'`
- [x] Wire `location_props.unlocks_links_json` across `backend/app/db/repos/worlds/{read,create,update_graph,save_from_campaign}.py`, `backend/app/db/repos/campaign_map_update.py`, and `backend/app/db/repos/campaign_lore_items/props.py` (including `transfer_campaign_prop` propagating `unlocks_links` into recipient `PersonaItemInstance` / `ItemInstance`).
- [x] Wire `edge_block_overrides_json` across **all** snapshot read/write/init sites:
  - `backend/app/db/repos/turns/save_turn.py` (inherit from `parent_ws` when empty and write in `INSERT`)
  - `backend/app/db/repos/turns/post_clerk.py` (`_merge_and_update_post_clerk_world_snapshot_conn` writes `edge_block_overrides_json` **authoritatively**, never unioning with `existing_ws`)
  - `backend/app/db/repos/turns/props_and_hydration.py` (all 3 `SELECT` queries at lines 248, 333, 390 + `_row_to_world_snapshot`)
  - `backend/app/db/repos/turns/slim_bundle.py` (hydrate `edge_block_overrides_json`)
  - `backend/app/routers/campaign_routes/turn_exec/phase4_stream.py` (`initial_world_snapshot` carries forward parent `edge_block_overrides`)
  - `backend/app/engine/clerk/stage2_clock_reveals_props.py` (seed `edge_block_overrides` from `prior_branch_turns[-1]` for `/retry-phase5` idempotency)
  - `backend/app/db/repos/campaign_spatial/overrides.py` (`override_campaign_location` preserves `edge_block_overrides`)
- [x] Wire `player_bypass_blocked_links_json` across **all 5** `persona_turn_states` sites (supporting both `persona_id != None` and `persona_id is None`):
  - `backend/app/db/repos/turns/save_turn.py:207-234` (`_persist_turn_persona_and_character_states_conn` carries forward `player_bypass_blocked_links_json` from `parent_pts`)
  - `backend/app/db/repos/turns/post_clerk.py:245-264` (`_upsert_post_clerk_persona_and_characters_conn` writes `player_bypass_blocked_links_json` authoritatively)
  - `backend/app/db/repos/personas.py:777-860` (`get_campaign_persona_turn_state` & `save_campaign_persona_turn_state`)
  - `backend/app/db/repos/campaign_lore_items/persona_items.py:641-705` (`mutate_campaign_persona_item` preserves existing `player_bypass_blocked_links_json`)
  - `backend/app/db/repos/campaign_lore_items/props.py:317-351` (`transfer_campaign_prop` preserves existing `player_bypass_blocked_links_json`)
- [x] Preserve/merge `unlocks_links` across:
  - `backend/app/engine/clerk/item_transfers.py` (transfers & room drops) and `stage5_memories_events_indexing.py` (`player_claimed_props` → `PersonaItemInstance`)
  - Both branches of `_merge_live_clerk_persona_items` (`backend/app/db/repos/turns/post_clerk.py:147`) and `_merge_live_clerk_state_items` (`backend/app/db/repos/base.py:226`) so Clerk-bound `unlocks_links` are never discarded by live-row overlays.
- [x] Mirror new snapshot/item fields in TypeScript types (`frontend/src/types/{turn,persona,character,world}.ts`) with optional defaults.

---

## Stage 2: Directional `is_blocked` (Backend + Link Inspector)
- [x] Add `reciprocal_is_blocked: bool | None = None` to `CampaignEdgeDistanceUpdateRequest` (`backend/app/routers/campaign_routes/schemas_and_gate.py`), pass it in `spatial_routes.py`, and support independent primary vs. reciprocal updates in `CampaignEdgesMixin.update_campaign_edge` / `_apply_edge_updates_conn` (`backend/app/db/repos/campaign_spatial/edges.py`) plus World Editor graph updates (`backend/app/db/repos/worlds/update_graph.py`) and verify per-edge preservation in `campaign_map_update.py`.
- [x] Update `frontend/src/api/campaigns.ts` and `frontend/src/components/map/mutations/edgeSnapshotOps.ts` (`WorldEdgePairPatch` + `applyEdgePairPatchToSnapshot`) to support `reciprocal_is_blocked?: boolean`.
- [x] Extract `frontend/src/components/map/DirectionalBlockControl.tsx` (`Open`, `Blocked Both Ways`, `Blocked A→B Only`, `Blocked B→A Only`) and integrate into `MapLinkInspectorSection.tsx` (reducing `MapLinkInspectorSection.tsx` below `1202` LOC while keeping `MapContextMenu.tsx` symmetric toggle intact).

---

## Stage 3: Unified Effective-Access Resolver & Boundary Routing Projection
- [x] Create `backend/app/engine/spatial_access.py` containing:
  - `resolve_effective_edge_blocked`
  - `collect_item_unlock_overrides`
  - `resolve_actor_edge_access` (`open` | `branch_unlocked` | `accessible_item` | `accessible_clearance` | `accessible_escort` | `blocked`)
  - `apply_edge_block_overrides` and `resolve_unit_traversable_edges` (pure boundary projection helpers returning shallowly updated edge lists reflecting `edge_block_overrides` + active unit members' held `unlocks_links`)
  - `format_exit_access_tag`
- [x] Register `app.engine.spatial_access` in `backend/tach.toml` (`depends_on = ["app.schemas"]`) and wire allowed dependents (`app.engine.movement`, `app.engine.parties`, `app.engine.context`, `app.engine.phase1_pre`, `app.engine.clerk`, `app.db`).
- [x] Apply `apply_edge_block_overrides` / `resolve_unit_traversable_edges` at movement boundaries (`backend/app/engine/movement/orchestration.py` staying `<= 800` LOC, `clerk/stage3_inventory_parties.py`, `clerk/stage4_movement_gossip.py`, `campaign_spatial/parties_and_plans.py`), keeping leaf routing/routine/appointment functions clean and signature-compatible.

---

## Stage 4: Phase 1, Zone 4 & Phase 5 Clerk Integration
- [x] **Zone 4 (`backend/app/engine/context/{prompt_blocks,zone4_ephemeral,assembler}.py`):**
  - Pass active `edge_block_overrides`, player `equipped + inventory`, `player_bypass_blocked_links`, and co-located **active player-party companion** access (never non-party bystanders) into `format_zone4_exits_and_rng`.
  - Render `UNLOCKED`, `ACCESSIBLE (via <item>)`, `ACCESSIBLE (clearance)`, `ACCESSIBLE (escort)`, or `BLOCKED` and append the 1-line `BLOCKED` narrator semantics note when any exit is `BLOCKED`.
- [x] **Phase 1 Pre-Turn (`backend/app/engine/phase1_pre/{analysis,heuristics}.py` + callers):**
  - Include resolved access tags in `neighbor_desc` and prompt instructions so accessible/unlocked exits never trigger spurious obstacle rolls while forcing/picking/climbing a `BLOCKED` exit triggers a d20 check under `auto` dice mode.
- [x] **Phase 5 Clerk Schemas, Prompt, Stage Ordering & Mutations:**
  - Add `SpatialAccessMutationSpec` (`require_schema_properties()`) and `spatial_access_mutations` to `WorldPostTurnDelta` (`backend/app/schemas/turn/post_turn_world.py`), plus `ResolvedSpatialAccessMutation` / `spatial_access_changes` to `PostTurnStateDelta` (`backend/app/schemas/turn/post_turn_deltas.py`).
  - Update `backend/app/engine/clerk/stage0_dispatch.py` to render resolved exit access tags and a bounded `Spatial Access Candidates` block (spoiler-filtered for undiscovered `is_secret` edges) + post-transfer/held tracked `item_id`s.
  - Update `DEFAULT_POST_TURN_CLERK_SYSTEM` (`backend/app/prompts/defaults.py`) with rules & negative examples (`bind_item_key` vs. `world_unblocked` vs. `world_relocked` vs. `actor_access_granted`/`revoked` vs. `[]` for one-time escorts/stealth/lockpicking).
  - Extract/run player post-turn inventory & prop-claim settlement (with `claimed_prop.unlocks_links`) before `apply_spatial_access_mutations(ctx)` so **both** NPC `ctx.updated_states_by_char` (Stage 4A) and `ctx.current_player_state` are settled before `apply_spatial_access_mutations(ctx)` runs, and invoke `apply_spatial_access_mutations(ctx)` **immediately before Stage 4B (`advance_movements_routines_and_gossip`)** in `backend/app/engine/clerk/pipeline.py`.

---

## Stage 5: Tests (Backend & Frontend)
- [x] Backend unit & integration tests (`backend/tests/test_spatial_access_core.py`):
  - **St. Jude’s College Turn 5→6 regression:** Unbound key binds via `bind_item_key`, `_merge_live_clerk_persona_items` preserves `unlocks_links` (both branches + `_merge_live_clerk_state_items`), door stays locked to outsiders, Turn 6 Zone 4 renders `ACCESSIBLE (via Silver Archive Key)`, and dropping the key reverts exit to `BLOCKED`.
  - Directional `is_blocked` API (`Open`, `Blocked Both Ways`, `A→B Only`, `B→A Only`), backward-compatible `is_blocked`-only patch, and `PUT /api/campaigns/{id}/map` per-edge preservation.
  - Branch `world_unblocked` / `world_relocked` persistence across CoW edge edits, `slim_bundle.py`, `save_turn.py`, `phase4_stream.py`, branch rewind, and `/retry-phase5`.
  - Ownership & `persona_turn_states` lifecycle: `location_props.unlocks_links_json` round-trip, claiming bound key as `SpawnedLocationProp`, `transfer_campaign_prop`, `mutate_campaign_persona_item`, and `save_campaign_persona_turn_state` preserving `player_bypass_blocked_links_json` (including Solo `persona_id is None` campaigns).
  - Escort & bystander guard: active player-party companion grants `ACCESSIBLE (escort)` while non-party bystander does not.
  - Standing clearance grant/revoke on non-crossing turns + spoiler safety (`is_secret` edges never exposed or mutated when `unlock_lore = False`).
  - Off-screen NPC Dijkstra routing honors `edge_block_overrides` and held item `unlocks_links`.
  - Phase 1 neighbor formatting (`ACCESSIBLE` vs. `BLOCKED`).
- [x] Frontend tests (`frontend/src/components/map/__tests__/directionalBlockControl.test.tsx`):
  - `DirectionalBlockControl` renders all 4 states cleanly in bidirectional mode and 2 options in one-way mode, and `applyEdgePairPatchToEdges` applies independent `is_blocked` / `reciprocal_is_blocked` patches.

---

## Stage 6: Verification Gate & Planned Wiki Notes
- [x] Backend checks:
  `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check && .venv/bin/pytest tests`
- [x] Frontend checks:
  `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] Code budgets & architecture docs:
  `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] **Planned `../cybercantina-wiki` updates (applied at merge time):**
  - Updated `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md` and `../cybercantina-wiki/Authoring-Worlds-Characters-and-Personas.md` to document the 4 directional lock options (`Open`, `Blocked Both Ways`, `Blocked A→B Only`, `Blocked B→A Only`) and bundle pills (`Blocked A→B`, `Blocked B→A`, `Blocked`); full access/key/GM mechanics guide updates ship with Increment #2 (`#28`).
