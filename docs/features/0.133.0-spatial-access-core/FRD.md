---
feature: spatial-access-core
epic: spatial-access-and-locks
github_issue: 27
target_version: 0.133.0
document_type: frd
status: completed
last_updated: 2026-12-14
---

# Feature Requirements Document (FRD)
## Spatial Access & Locks #1: Core — Directional Locks, Branch Unlocks, Item Keys & Unified Turn/Routing Resolver

**Status:** Completed (`0.133.0`, Increment #1 of [Epic: Spatial Access & Locks](../../epics/spatial-access-and-locks.md), tracked by [#27](https://github.com/diegolima/CyberCantina/issues/27))

---

## 1. Problem Statement & Empirical Incident

CyberCantina currently stores a single static boolean `is_blocked` on directed `location_edges` rows, with no runtime unlock/relock state, no player access overrides, no item-to-edge access model, and no prompt projection of access state.

### Observed Failure (*Journey through St. Jude’s College*, `camp_f77d73f8ff`, Turns 5→6)
1. In *St. Jude’s College*, both `Western Wing Staff Apartments Entrance -> Staff Apartment 01` and the return edge `Staff Apartment 01 -> Western Wing Staff Apartments Entrance` were authored with `is_blocked = 1` and `obstacles = ["Locked Door"]`.
2. On **Turn 1**, Dean Veronika handed Jake `Keys to Staff Apartment 01`.
3. On **Turn 5**, Jake clicked the entrance exit to `Staff Apartment 01`; the narrator saw the key in his inventory, narrated unlocking the door, and Phase 5 moved him into `Staff Apartment 01`.
4. On **Turn 6**, Jake clicked the return exit to `Western Wing Staff Apartments Entrance`. Because Zone 4 (`format_zone4_exits_and_rng`) still rendered `[obstacles: Locked Door; BLOCKED]` unconditionally from the static `location_edges.is_blocked` flag, the narrator hallucinated that the deadbolt was locked and trapped Jake inside (`transition_type: "stay"`).

### Related Structural Gaps
- **No directional lock controls:** Link Inspector patches `is_blocked` symmetrically across both primary and reciprocal edges, forcing ordinary private/interior doors to appear locked from the inside too.
- **No branch-scoped lock/unlock state:** Physical doors left unlocked, propped open, or broken barriers cannot flip state per timeline branch without mutating base edges across sibling branches.
- **No player access overrides or item-backed keys:** NPC `MovementPlan.bypass_blocked_links` has no player counterpart, and keys/passes cannot bind to edges or dynamically carry access on transfer/drop.
- **Disjoint routing & pre-turn awareness:** Off-screen NPC Dijkstra routing (`routing.py`) ignores branch unlocks and held key items, while Phase 1 pre-turn (`phase1_pre/analysis.py`) omits blocked/accessible metadata from `neighbor_desc`, causing either missed obstacle checks or spurious checks on accessible doors.

---

## 2. Scope

### In-Scope (Increment #1 — `#27`)
1. **Directional `is_blocked` (Backend + Link Inspector)**
2. **Leaf Spatial Link Schema & Item/Prop/Snapshot Storage (SQLite Migration `m0011_spatial_access_core.py`)**
3. **Single Pure Effective-Access Resolver (`backend/app/engine/spatial_access.py`)**
4. **Unified Off-Screen NPC Routing Integration via Boundary Edge Projection**
5. **Phase 1 Pre-Turn, Zone 4 Prompt Blocks & Phase 5 Clerk Context Projection**
6. **Phase 5 Clerk Any-Turn Spatial Access Mutations & Lazy Unbound-Key Binding**

### Explicitly Deferred to Increment #2 (`spatial-access-ui-gm-and-zcc`, `#28`)
- Item-to-edge link picker UI in World Props, world-linked Character Inventory, and Campaign Persona modals.
- Distinct Campaign Map visual cues (key/unlocked icons & tooltips), GM Mode branch lock/override editors, and GM Talk lock/access tools + confirmation cards.
- `.zcc` export/import ID remapping for `unlocks_links` / `edge_block_overrides` / `player_bypass_blocked_links`, Save World from Campaign preview/bake toggle, `mechanicsCatalog.ts` updates, and full `../cybercantina-wiki` gameplay documentation (only directional Link Inspector notes are planned if exposed in Increment #1).

---

## 3. Detailed Functional & Technical Requirements

### 3.1 Directional `is_blocked` (Backend + Link Inspector)
- **Backend Request & Repository:**
  - Add `reciprocal_is_blocked: bool | None = None` to `CampaignEdgeDistanceUpdateRequest` (`backend/app/routers/campaign_routes/schemas_and_gate.py`) and forward it from `update_campaign_edge_distance` (`backend/app/routers/campaign_routes/spatial_routes.py`) into `CampaignEdgesMixin.update_campaign_edge` and `_apply_edge_updates_conn` (`backend/app/db/repos/campaign_spatial/edges.py`).
  - **Backward Compatibility:** When `reciprocal_is_blocked is None`, updating `is_blocked` continues applying `is_blocked` to both primary and reciprocal edges (matching existing callers). When `reciprocal_is_blocked` is explicitly provided, primary receives `is_blocked` and reciprocal receives `reciprocal_is_blocked`.
  - Support independent per-direction `is_blocked` in `PUT /api/campaigns/{id}/map` (`backend/app/db/repos/campaign_map_update.py`), World Editor graph updates (`backend/app/db/repos/worlds/update_graph.py`), and `WorldEdgePairPatch` (`frontend/src/components/map/mutations/edgeSnapshotOps.ts`).
- **Frontend Link Inspector & Context Menu:**
  - Extract a dedicated `DirectionalBlockControl` component (`frontend/src/components/map/DirectionalBlockControl.tsx`) rendered inside `MapLinkInspectorSection.tsx` (reducing `MapLinkInspectorSection.tsx` below its `1205` LOC baseline).
  - Expose 4 mutually exclusive directional states when a reciprocal edge exists (`Open`, `Blocked Both Ways`, `Blocked A→B Only`, `Blocked B→A Only`), and `Open` / `Blocked` for one-way links.
  - Link bundle rows and status pills reflect partial directional locks cleanly (e.g., `Blocked A→B` or `Blocked`), while `MapContextMenu.tsx` ("Mark Blocked" / "Mark Unblocked") continues toggling both directions symmetrically.

### 3.2 Leaf Spatial Link Schema & Item/Prop/Snapshot Persistence
- **Leaf Schema Extraction (`backend/app/schemas/spatial_links.py`):**
  - Extract `MovementLinkOverride` and `_dedupe_schema_link_overrides` (plus `directed_edge_key(from_location_id, to_location_id) -> str` returning `f"{from_location_id}->{to_location_id}"` and `parse_directed_edge_key`) into a leaf schema module `backend/app/schemas/spatial_links.py` with zero sibling schema imports.
  - Re-export `MovementLinkOverride` from `backend/app/schemas/party.py` so existing imports remain unbroken and `schemas/character`, `schemas/persona`, `schemas/world`, and `schemas/party` never introduce circular dependencies.
- **Item & Prop Access Bindings:**
  - Add `unlocks_links: list[MovementLinkOverride] = Field(default_factory=list, max_length=32)` to:
    - `ItemInstance` (`backend/app/schemas/character/items_and_markup.py`)
    - `PersonaItemInstance` (`backend/app/schemas/persona.py`)
    - `LocationProp` (`backend/app/schemas/world/entities.py`, inherited by `SpawnedLocationProp` in `backend/app/schemas/turn/pre_turn.py`)
  - Propagate `unlocks_links` cleanly across:
    - `location_props` SQLite persistence (`unlocks_links_json TEXT NOT NULL DEFAULT '[]'` in `worlds/{read,create,update_graph,save_from_campaign}.py` and `campaign_map_update.py`).
    - `campaign_lore_items/props.py` (campaign prop overrides + `transfer_campaign_prop` propagating `unlocks_links` into recipient `PersonaItemInstance` / `ItemInstance`).
    - `item_transfers.py` (NPC ↔ Player ↔ NPC transfers and `SpawnedLocationProp` room drops) and `stage5_memories_events_indexing.py` (`player_claimed_props` → `PersonaItemInstance` pickups).
- **Branch-Scoped World Lock Overrides:**
  - Add `edge_block_overrides: dict[str, bool] = Field(default_factory=dict)` to `WorldStateSnapshot` (`backend/app/schemas/turn/pre_turn.py`), keyed by `directed_edge_key(from_location_id, to_location_id)` (`"loc_a->loc_b": False` for branch-unlocked, `True` for branch-relocked) so CoW `edge_id` supersession never orphans overrides.
- **Player Standing Access Overrides:**
  - Add `player_bypass_blocked_links: list[MovementLinkOverride] = Field(default_factory=list, max_length=64)` to `PersonaTurnStateSnapshot` (`backend/app/schemas/persona.py`).
  - Hydrate and persist cleanly on campaigns both **with** and **without** an attached `PersonaRecord` (`persona_id is None`), matching `persona_turn_states` inventory semantics (`v0.95.0`), across **all** `persona_turn_states` read/write paths (`save_turn.py`, `post_clerk.py`, `personas.py`, `campaign_lore_items/persona_items.py`, `campaign_lore_items/props.py`).
- **SQLite Migration (`m0011_spatial_access_core.py`) & Schema Sync:**
  - Add `location_props.unlocks_links_json TEXT NOT NULL DEFAULT '[]'`.
  - Add `world_state_snapshots.edge_block_overrides_json TEXT NOT NULL DEFAULT '{}'`.
  - Add `persona_turn_states.player_bypass_blocked_links_json TEXT NOT NULL DEFAULT '[]'`.
  - Update `backend/app/db/schema.sql` (note: `discover_migrations()` in `registry.py` auto-discovers `mNNNN_*.py` files automatically).
  - Write `edge_block_overrides_json` and `player_bypass_blocked_links_json` authoritatively on Phase 5 commits (`post_clerk.py`) rather than set-unioning with stale pre-retry values, and hydrate/inherit cleanly across `save_turn.py`, `props_and_hydration.py` (all 3 `SELECT` queries + `_row_to_world_snapshot`), `slim_bundle.py`, `phase4_stream.py`, `stage2_clock_reveals_props.py`, `campaign_spatial/overrides.py`, and `personas.py`.

### 3.3 Single Pure Effective-Access Resolver (`backend/app/engine/spatial_access.py`)
- Register `app.engine.spatial_access` in `backend/tach.toml` (`depends_on = ["app.schemas"]`) and allow `app.engine.movement`, `app.engine.parties`, `app.engine.context`, `app.engine.phase1_pre`, `app.engine.clerk`, and `app.db` to depend on it.
- Provide pure, deterministic helpers:
  - `resolve_effective_edge_blocked(edge_or_pair, edge_block_overrides) -> bool`: applies `edge_block_overrides` keyed by `directed_edge_key(from_id, to_id)` over `edge.is_blocked`.
  - `collect_item_unlock_overrides(items) -> list[MovementLinkOverride]`: extracts deduplicated `unlocks_links` from any sequence of `ItemInstance` / `PersonaItemInstance`.
  - `resolve_actor_edge_access(edge, *, edge_block_overrides, actor_items, actor_bypass_links, escort_items=(), escort_bypass_links=()) -> EdgeAccessResolution`:
    - Returns `EdgeAccessResolution(status, effective_blocked, traversable, via_item_name, grant_source)` where `status` is `"open" | "branch_unlocked" | "accessible_item" | "accessible_clearance" | "accessible_escort" | "blocked"`.
    - Traversable if `!effective_blocked` (`"open"` or `"branch_unlocked"` when base `edge.is_blocked` was `True` and overridden `False`), OR actor holds an item whose `unlocks_links` matches `(from_location_id, to_location_id)`, OR actor holds a matching `bypass_blocked_links` override, OR an active co-located **player-party companion** (`USER_PARTY_MEMBER_ID` party; never an arbitrary co-present non-party bystander) holds matching item/clearance access.
  - `apply_edge_block_overrides(edges, edge_block_overrides) -> list[LocationEdge]` and `resolve_unit_traversable_edges(edges, *, edge_block_overrides, member_states) -> list[LocationEdge]`: pure boundary projection helpers that return shallowly updated edge copies reflecting branch lock overrides and active unit members' held `unlocks_links` (without mutating `MovementPlan.bypass_blocked_links`).
  - `format_exit_access_tag(resolution, obstacles) -> str`: produces `"UNLOCKED"`, `"ACCESSIBLE (via <item>)"`, `"ACCESSIBLE (clearance)"`, `"ACCESSIBLE (escort)"`, or `"BLOCKED"`.

### 3.4 Unified Off-Screen Routing via Boundary Projection
- Apply `apply_edge_block_overrides` / `resolve_unit_traversable_edges` at the callers of movement planning and ticking (`movement/orchestration.py`, `clerk/stage3_inventory_parties.py`, `clerk/stage4_movement_gossip.py`, `campaign_spatial/parties_and_plans.py`).
- By projecting effective edge `is_blocked` per unit at the orchestration boundary (merging `edge_block_overrides` + active party members' or solo NPC's held `equipped + inventory` `unlocks_links` alongside `plan.bypass_blocked_links`), all leaf movement functions (`routing.py`, `advancement.py`, `routine_advancement.py`, `routines.py`, `plan_builder.py`, `appointment_replay.py`, `appointment_lifecycle.py`, `appointments.py`, `parties/route_departure.py`) honor branch unlocks and item keys automatically without bloating `orchestration.py` past the 800-LOC cap.

### 3.5 Phase 1 Pre-Turn, Zone 4 Prompt Blocks & Phase 5 Clerk Context
- **Zone 4 Exits (`backend/app/engine/context/prompt_blocks.py`, `zone4_ephemeral.py`, `assembler.py`):**
  - `format_zone4_exits_and_rng` resolves player access (plus co-located **active player-party companion** `unlocks_links` / `bypass_blocked_links`, never non-party bystanders) for every visible neighbor edge using `resolve_actor_edge_access`.
  - Replace bare `BLOCKED` with the resolved access tag (`UNLOCKED`, `ACCESSIBLE (via <item>)`, `ACCESSIBLE (clearance)`, `ACCESSIBLE (escort)`, or `BLOCKED`).
  - When any visible exit is `BLOCKED`, append a single concise narrator note:
    `*(Note: BLOCKED exits require a key, clearance, or overcoming the obstacle—do not block an actor who already holds a relevant key or is let through.)*`
- **Phase 1 Pre-Turn (`backend/app/engine/phase1_pre/analysis.py`, `heuristics.py`):**
  - Include resolved access tags (`[BLOCKED: ...]`, `[ACCESSIBLE via ...]`, `[UNLOCKED]`) in `neighbor_desc`.
  - Add concise Phase 1 prompt guidance: accessible/unlocked exits never require an obstacle d20 check; attempting to force, pick, climb, or bypass a `BLOCKED` exit without access triggers a d20 mechanics check under `auto` dice mode (still allowing the narrator to honor unbound legacy keys or an escort without hard engine rejections).
- **Phase 5 Clerk Context (`backend/app/engine/clerk/stage0_dispatch.py`):**
  - Format `_format_clerk_neighbor_line` with resolved access status (`BLOCKED`, `UNLOCKED`, `ACCESSIBLE (via <item>)`, `ACCESSIBLE (clearance)`).
  - Include a compact `Spatial Access Candidates` block listing relevant visible blocked/unblocked adjacent & traversed edge pairs (`from_location_id -> to_location_id`, filtered for undiscovered `is_secret` edges when `not gm_unlocked`) plus held tracked `item_id`s so the Clerk emits exact IDs without hallucinating.

### 3.6 Phase 5 Clerk Any-Turn Spatial Access Mutations & Lazy Unbound-Key Binding
- **Schemas (`backend/app/schemas/turn/post_turn_world.py`, `post_turn_deltas.py`):**
  - Add `SpatialAccessMutationSpec` (`ConfigDict(json_schema_extra=require_schema_properties())`):
    - `kind: Literal["world_unblocked", "world_relocked", "actor_access_granted", "actor_access_revoked", "bind_item_key"]`
    - `from_location_id: str`
    - `to_location_id: str`
    - `bidirectional: bool = True`
    - `actor_id: str | None = None` (`"player"` or co-present `character_id`)
    - `item_id: str | None = None` (required for `"bind_item_key"`)
  - Add `spatial_access_mutations: list[SpatialAccessMutationSpec] = Field(default_factory=list)` to `WorldPostTurnDelta`.
  - Add `ResolvedSpatialAccessMutation` audit record list `spatial_access_changes: list[ResolvedSpatialAccessMutation] = Field(default_factory=list)` to `PostTurnStateDelta`.
- **Stage Ordering & Reconciliation (`backend/app/engine/clerk/spatial_access_mutations.py`):**
  - Settle player post-turn custody (transfers out/in and `claimed_props` including `unlocks_links`) **before** `apply_spatial_access_mutations(ctx)` (and **after** Stage 4A `reconcile_character_states_with_care`), storing settled player custody on `ctx` for Stage 5 commit, and execute `apply_spatial_access_mutations(ctx)` **immediately before Stage 4B (`advance_movements_routines_and_gossip`)**.
  - This guarantees: (1) both post-transfer NPC states (`ctx.updated_states_by_char`) and post-transfer player state (`ctx.current_player_state`) are settled before `bind_item_key` / access mutations run, and (2) Stage 4B off-screen NPC ticks immediately see same-turn branch unlocks and newly bound/transferred keys.
  - **Live-Merge Preservation:** Update both branches of `_merge_live_clerk_persona_items` (`backend/app/db/repos/turns/post_clerk.py`) and `_merge_live_clerk_state_items` (`backend/app/db/repos/base.py`) to preserve/merge `unlocks_links` on already-held items so Clerk-bound keys are never overwritten by stale `live` snapshots during commit.
  - **Strict Validation & Spoiler Safety:**
    - Endpoint locations must exist on the active branch graph; reject mutations targeting undiscovered `is_secret` edges when `not gm_unlocked` (unless revealed on the same turn).
    - `actor_id` must be `"player"` or a campaign participant; `bind_item_key` requires `item_id` to exist in the acting holder's post-transfer `equipped + inventory` (never fabricating items) and defaults `bidirectional=True` when omitted/ambiguous on legacy doors so both directions of the key lock bind cleanly.
  - **Classification Rules (`DEFAULT_POST_TURN_CLERK_SYSTEM` in `backend/app/prompts/defaults.py`):**
    - `bind_item_key`: Actor used an unbound key/badge/pass item to open/enter/exit a blocked door while keeping the door locked to outsiders (default for personal key use—fixes *St. Jude’s College* Turn 5→6).
    - `world_unblocked`: Prose explicitly establishes leaving the door unlocked/propped open, unbolting a gate, or destroying/clearing a barrier (`edge_block_overrides[dir_key] = False`).
    - `world_relocked`: Prose explicitly establishes locking/barring an edge (`edge_block_overrides[dir_key] = True`).
    - `actor_access_granted` / `actor_access_revoked`: Standing non-item clearance granted or revoked (e.g., learned keypad PIN, added/removed from authorized roster) → updates `player_bypass_blocked_links` or NPC `MovementPlan.bypass_blocked_links`.
    - **One-time crossings** (escorted/invited in, stealth, lockpick without leaving open, fence-climbing) emit **no** mutation (`one_time_bypass`).
  - **Idempotency:** Always recomputed deterministically from `prior_branch_turns[-1]` state on `/retry-phase5`, and written authoritatively to `world_state_snapshots.edge_block_overrides_json` and `persona_turn_states.player_bypass_blocked_links_json`.

---

## 4. Acceptance Criteria

1. **St. Jude’s College Regression:** In a reproduction of *Journey through St. Jude’s College* (`camp_f77d73f8ff` Turns 5→6), entering `Staff Apartment 01` with an unbound `Keys to Staff Apartment 01` lazily binds the key on the item instance (`unlocks_links`), preserves the binding across `_merge_live_clerk_persona_items`, keeps the door locked to outsiders, renders `ACCESSIBLE (via Keys to Staff Apartment 01)` in Zone 4 on Turn 6, and exits back cleanly without triggering spurious obstacle rolls or narrator lock-in.
2. **Directional Locks:** Link Inspector toggles `Open`, `Blocked Both Ways`, `Blocked A→B Only`, and `Blocked B→A Only`; backward compatibility holds when `reciprocal_is_blocked` is omitted and `PUT /api/campaigns/{id}/map` preserves directional states.
3. **Branch Isolation & `/retry-phase5`:** `world_unblocked` / `world_relocked` mutations persist authoritatively in `world_state_snapshots.edge_block_overrides`, survive CoW `edge_id` edits, rewind cleanly on branch checkout/delete, and revert cleanly on `/retry-phase5` if a retry omits them.
4. **Ownership Lifecycle:** Dropping or transferring a bound key item transfers/revokes access automatically across `ItemInstance`, `PersonaItemInstance`, `LocationProp`, and `SpawnedLocationProp` (even on Solo turns, `persona_id is None` campaigns, manual `mutate_campaign_persona_item`, and `transfer_campaign_prop`), without wiping `player_bypass_blocked_links`.
5. **Non-Persistence of Escorts & Bystander Guard:** Escorted entry or picking a lock without leaving it open emits no persistent access/unlocks, and co-present non-party bystanders (e.g., Veronika in Great Hall) never trigger `ACCESSIBLE (escort)` for the player.
6. **Unified Off-Screen Routing:** Off-screen NPC Dijkstra routing honors `edge_block_overrides` and held item `unlocks_links` alongside `MovementPlan.bypass_blocked_links`, including same-turn updates inside Stage 4B.
7. **All CI Checks Green:** Backend (`ruff`, `pyright`, `tach check`, `pytest`), Frontend (`lint`, `tsc --typeRoots ./node_modules/@types --noEmit`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `test`), `check_code_budgets.py --check`, and `generate_arch_docs.py --check`.
