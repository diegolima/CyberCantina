---
feature: offscreen-movement-engine
epic: offscreen-movement-and-routines
github_issue: 2
target_version: 0.66.0
document_type: frd
status: completed
last_updated: 2026-12-01
---

# Feature Requirements Document (FRD)
## Deterministic Off-Screen Movement Engine

**Status:** Completed (`v0.66.0`)  
**Epic:** [Off-Screen Movement & Routines](../../epics/offscreen-movement-and-routines.md)  
**GitHub Issue:** [#2](https://github.com/diegolima/CyberCantina/issues/2)  
**Supersedes:** [`TBD-npp-offscreen-movement`](../TBD-npp-offscreen-movement/FRD.md)  
**Depends On:**
- [v0.64.0 Starting Locations & Campaign Parties](../0.64.0-starting-locations-and-parties/FRD.md)
- [v0.37.0 First-Class Map Links](../0.37.0-first-class-map-links/FRD.md)
- [v0.36.0 Metric Spatial Edge Distances](../0.36.0-metric-spatial-distances/FRD.md)
- [v0.21.0 Traveling Parties](../0.21.0-parties/FRD.md)
- [v0.31.0 Campaign Lore, GM Mode & Major Events](../0.31.0-campaign-lore-gm-mode-and-major-events/FRD.md)

**Out of Scope (Deferred to Later Epic Features):**
- Clock-scheduled daily routines (`target_time → target_location`), travel-time departure calculation, delay-on-interaction lateness cues, smart catch-up, and `NewCampaignModal` Step 3 route/routine setup (**Feature #3** — [#3](https://github.com/diegolima/CyberCantina/issues/3)).
- Autonomous LLM routine extraction on party formation, autonomous on-screen excused departures when overdue, and GM Talk routine mutation tools (**Feature #4** — [#4](https://github.com/diegolima/CyberCantina/issues/4)).
- Off-screen NPC-vs-NPC encounters, off-screen combat, or off-screen dialogue simulation.

---

## 1. Executive Summary & Problem Statement

### 1.1 Problem Statement
While CyberCantina (`v0.64.0`) allows characters and pre-formed NPC parties to begin campaigns in distinct locations—and already tracks physical metric distances (`distance_meters`), speed modifiers (`speed_modifier`), hazards (`obstacles`), blocked/secret passages (`is_blocked`, `is_secret`), and Clerk elapsed turn minutes (`turn_elapsed`)—all off-screen characters and NPC parties currently remain frozen wherever they were last left unless manually relocated out-of-character.

### 1.2 Proposed Solution
Build a **zero-LLM, deterministic Off-Screen Movement Engine** (`backend/app/engine/movement.py`) that ticks both **NPC parties** (`PartyRecord`) and **solo off-screen NPCs** (`CharacterStateSnapshot`) uniformly during Phase 5 Clerk using `turn_elapsed` minutes:
- **Unified Schema & Engine Adapter:** Attach an extensible Mode 1 `MovementPlan` schema (forward-compatible with Feature #3 Mode 2 `routine` plans) to **both** `PartyRecord` (`min_length=2` preserved) and solo `CharacterStateSnapshot` (`character_states.movement_plan_json`). Inside `movement.py`, a transient internal `MovementUnit` adapter ticks both uniformly while never exposing `"party"` wording or UI pills for solo NPCs (using neutral field name `unit_speed_modifier` on `MovementPlan`, superseding `party_speed_modifier` from the epic doc—synced to the epic at merge time).
- **Directed Shortest-Time Dijkstra & Hard/Soft Edge Rules:** Routes along active branch `LocationEdge`s using physical travel time $\frac{\text{distance\_meters}}{70.0 \times \text{speed\_modifier} \times \text{unit\_speed\_modifier}}$, biased away from hazards (`+15%` per obstacle up to 6), excluding `is_blocked` and `is_secret` links unless explicitly authorized via CoW-resilient endpoint-pair overrides (`bypass_blocked_links`, and GM-only `known_secret_links` isolated from player discovery state `revealed_edge_ids` / `revealed_edge_pairs`).
- **Node-Anchored `in_transit` & Universal Presence Exclusion:** Accumulates fractional `leg_elapsed_minutes` along edges while keeping `PartyRecord.location_id` and `CharacterStateSnapshot.current_location_id` anchored to the departure node (`location_nodes` FK-safe). Any unit with `in_transit == True` (`leg_elapsed_minutes > 0`) is excluded from active room presence across backend context/presence/party-resolution checks and frontend room rosters until arriving at the next node.
- **On-Scene Supremacy & Player Interception:** Skips units already on-screen at `start_location_id` (`not in_transit`). Any off-screen unit whose path enters `new_location_id` halts immediately at `new_location_id` (`status = "paused_on_scene"`), emits an arrival event surfaced as a concise arrival pill on Turn N and an arrival cue in both Turn N+1 Phase 3 Character Cognition and Zone 4, and resumes automatically on a later turn once the player leaves.
- **Lifecycle, Branch Reproducibility & Spoiler Boundary:** Handles OOC manual character relocation and player OOC teleport auto-rerouting/resuming, player-party pause/resume for solo NPCs, split-vs-disband `movement_plan` transfers, `.zcc` campaign ID remapping, Player Mode non-secret target restrictions (`403 Forbidden`), full server-side masking across current state, historical turns, and SSE `get_campaign_turn_delta` payloads (`unlock_lore = False`), and GM-Mode-only map overlays + mid-edge transit pins (`unlock_lore = True`).

---

## 2. Core Invariants

1. **Zero-LLM Deterministic Navigation (Hard):**
   - Route planning, Dijkstra cost calculation, waypoint stepping, dwell countdowns, dynamic rerouting, and loop modulo fast-forwarding execute deterministically in pure Python (`backend/app/engine/movement.py`) with zero LLM calls.

2. **Unified Party + Solo Representation Without "Party" Leakage (Hard):**
   - `PartyRecord` remains strictly `min_length=2` (`backend/app/schemas/party.py`). Solo NPCs are **never** wrapped in persisted 1-character `PartyRecord` rows.
   - `MovementPlan` lives cleanly on **both** `PartyRecord.movement_plan` (optional) and `CharacterStateSnapshot.movement_plan` (optional), ticked together through a transient engine-internal `MovementUnit` dataclass adapter.
   - Because `MovementPlan` is shared with solo characters, it uses `unit_speed_modifier` (superseding the epic doc's earlier `party_speed_modifier` name; synced to the epic log at merge time).
   - Events, Zone 4 / Phase 3 arrival cues, turn footers, Live Inspector statuses, and Party Modal sections must never label a solo NPC as a party or party member.

3. **Node-Anchored `in_transit` & Universal Room-Presence Exclusion (Hard):**
   - `PartyRecord.location_id` and `CharacterStateSnapshot.current_location_id` always reference a valid persisted `location_nodes.id` (the departure / last reached node).
   - Whenever `movement_plan.in_transit == True` (`leg_elapsed_minutes > 0` on `waypoints[0] -> waypoints[1]`), that unit's members are **not** considered present in the departure room: exclude them in `turns.py` (`_build_active_branch_state_fields` `present_ids`), `turn_streaming.py` (`present_char_ids`), `enrich.py`, `lore_scope.py`, `assembler.py`, `zone4_ephemeral.py`, `parties.py` (`resolve_phase5_spatial_and_parties` invite/co-location/movement filtering), and frontend room presence lists.
   - Whenever off-screen advancement updates a unit's location or `movement_plan`, Phase 5 Clerk projects CARE state to `new_campaign_elapsed` and persists/merges updated `CharacterStateSnapshot` rows for every moved/updated member so `reconcile_parties_strict_colocation` never splits or reverts the party and remote `@Character:` whispers never overwrite off-screen movement.

4. **Directed Dijkstra, Overrides, Loop Bounds & Mid-Transit Resilience (Hard):**
   - **Eligibility:** Directed edge `e: u -> v` is traversable iff `(not e.is_blocked or matches(u, v, bypass_blocked_links))` and `(not e.is_secret or matches(u, v, known_secret_links))`. Player `revealed_edge_ids` / `revealed_edge_pairs` are **never** inherited into NPC `known_secret_links`.
   - **Physical Leg Duration (minutes):**
     $$\text{duration}(e) = \max\!\left(0.01,\; \frac{e.\text{distance\_meters}}{70.0 \times e.\text{speed\_modifier} \times \text{unit\_speed\_modifier}}\right)$$
   - **Dijkstra Routing Weight:**
     $$\text{weight}(e) = \text{duration}(e) \times \bigl(1.0 + 0.15 \times \min(\text{len}(e.\text{obstacles}), 6)\bigr)$$
   - **Loop Stop Requirement & Start-at-Stop-0 Semantics:**
     - Cyclic looping (`loop=True`) requires `>= 2` unique `target_location_ids` (API returns `422 Unprocessable Entity` otherwise; `build_movement_plan` defensively normalizes `< 2` unique stops to `loop=False`).
     - Calling `build_movement_plan` when already at `target_location_ids[0]`: for single-stop (`not loop`), marks `status="arrived"`, `waypoints=[current_location_id]`; for multi-stop `[A, B, ...]` (`A == current_location_id`), advances `target_index` immediately to the first stop `!= current_location_id` (index `1`, `B`) and computes waypoints there.
   - **Anti-Spin Bounds:** Cyclic loops (`loop == True` and `len(target_location_ids) >= 2`) whose full cycle does not touch `player_location_id` fast-forward `remaining_minutes %= total_cycle_minutes` before stepping; all stepping enforces `MIN_EFFECTIVE_LEG_MINUTES = 0.01` and `MAX_TICK_STEPS = 512`.
   - **CoW, Deleted-Target & Invalidation Resilience:** `waypoints` store `location_id`s and overrides store `(from_location_id, to_location_id, bidirectional)` pairs—never raw `edge_id`s—so CoW link edits never break routes. If `target_location_ids[target_index]` was deleted mid-campaign (`not in valid_location_ids`), immediately mark `status="blocked"`, `in_transit=False`, `leg_elapsed_minutes=0.0` with a clear `status_reason` (never `KeyError`). If `(waypoints[0], waypoints[1])` is deleted or becomes ineligible while `in_transit`, roll back `in_transit = False` / `leg_elapsed_minutes = 0.0` at `waypoints[0]` and deterministically reroute to `target_location_ids[target_index]`.

5. **On-Scene Supremacy, Interception & Arrival Cues (Hard):**
   - Units already co-located at `start_location_id` (`not in_transit`) are **never** ticked by off-screen movement. Turns with `turn_elapsed <= 0` are strict no-ops.
   - If an off-screen unit steps onto `new_location_id` (the player's post-turn location)—either mid-route or as a target stop—ticking halts immediately at `new_location_id` (`in_transit = False`, `leg_elapsed_minutes = 0.0`, `status = "paused_on_scene"`), emitting `MovementEvent(kind="arrived_at_player_location")`.
   - Turn N renders a concise subtle arrival pill in Turn N's footer (`"<Party Name> arrived at <Room>"` for NPC parties; `"<Character Name> arrived at <Room>"` for solo NPCs) and ensures arrival-only turns count as non-noop mutations. Turn N+1 injects a concise one-turn `<recent_arrivals>` arrival cue into **both** Phase 3 Character Cognition and Zone 4 (`<Party> just arrived from <Origin>` vs. `<Character> just arrived from <Origin>`) so both Characters and Narrator react naturally.
   - Once the player moves away from `new_location_id` on a subsequent turn (`start_location_id != unit_location_id`), `"paused_on_scene"` resumes automatically (`"moving"`).

6. **Membership, OOC Character Relocation & Player OOC Teleport Lifecycle (Hard):**
   - **Solo → Joins Player Party:** Preserve `CharacterStateSnapshot.movement_plan` with `status = "paused_in_player_party"`, `in_transit = False`, `leg_elapsed_minutes = 0.0` (never ticked while in Your Party). When leaving or being kicked from Your Party (in-turn `/party` or OOC player teleport) while still solo afterward, auto-resume and reroute from their current location (`paused_on_scene` if still co-located with player, `moving` / `blocked` if left behind).
   - **Forming an NPC Party (`create_npc_party`):** Accepts optional `movement_plan` OR `inherit_leader_movement_plan: bool = False` (or starts clean); clears solo `movement_plan` on all joined members so the party owns the plan cleanly.
   - **NPC Party Leader Departure (`>= 2` stay together):** Newly elected leader's party retains `PartyRecord.movement_plan`.
   - **Partial Split (`2 → 1` remaining solo member via `invite` / `leave` / `kick` / `location-override` / `override_campaign_location` / room split):** Transfers `PartyRecord.movement_plan` onto that 1 remaining solo character's `CharacterStateSnapshot.movement_plan` (re-anchoring cleanly).
   - **Explicit OOC Disband (`disband_party` / `/party disband`):** Dissolves the NPC party and clears its `movement_plan`.
   - **OOC Character Relocation (`override_character_location`):** Any active `movement_plan` affected resets `in_transit = False` / `leg_elapsed_minutes = 0.0` and auto-reroutes from the new location (`paused_on_scene` if placed in `active_location_id`, `arrived` if dropped onto a non-loop final target, or `blocked` if unreachable).
   - **Player OOC Teleport (`override_campaign_location` via `POST /api/campaigns/{id}/location-override`):** Left-behind solo companions with `status="paused_in_player_party"` resume (`moving` / reroute from their room via `resolve_location_override_movement`); `2 → 1` splits transfer party plans; stationary (`not in_transit`) off-screen units already at `target_loc_id` with `status in ("moving", "dwelling")` transition immediately to `status="paused_on_scene"`.

7. **Branch & `.zcc` Reproducibility (Hard):**
   - Both `WorldStateSnapshot.parties` (`parties_json`) and `CharacterStateSnapshot.movement_plan` (`character_states.movement_plan_json`) live in turn snapshots. Rewinding, deleting, retrying Phase 5 (`restore_turn_canonical_states`), or checking out branches preserves and restores exact movement plans and transit progress.
   - `.zcc` campaign export/import (`zcc_campaign_io.py`) preserves and remaps all location/character/party IDs across `parties_json`, `character_states.movement_plan_json`, and `post_turn_delta.party_event_delta.movement_events` (`MovementEvent.unit_id` remapped only when `unit_kind == "solo"`), defaulting `movement_plan = None` safely for legacy archives.

8. **Spoiler Gating, CoW Revealed Edges & HTTP Error Contract (Hard):**
   - **Target Stop Boundary & CoW Reveal Continuity:** In Player Mode (`not unlock_lore`), both UI target pickers and `PATCH .../movement-plan` / `POST .../parties` restrict selectable `target_location_ids` to **non-secret-gated locations**: rooms reachable from the world's `is_starting_location` along edges where `(not e.is_secret) or is_edge_revealed(e.id, u, v, revealed_edge_ids, revealed_edge_pairs)`, unioned with `visited_location_ids` and the unit's current `location_id` (matching `_resolve_revealed_edge_state` so CoW-edited revealed edges stay accessible). GM Mode (`unlock_lore = True`) allows all world locations.
   - **Pinned HTTP Status Codes:**
     - **`403 Forbidden`:** Player Mode (`not unlock_lore`) attempts to supply non-empty `known_secret_links` OR targets a secret-gated `location_id` outside the non-secret reachable allowlist.
     - **`422 Unprocessable Entity`:** Structural or state validation errors—unknown/non-world `location_id`, `loop=True` with `< 2` unique `target_location_ids`, targeting the player's party, assigning a solo plan to a character currently in a party, or invalid `dwell_minutes` / `unit_speed_modifier` bounds.
   - **Complete Server-Side Masking (`turns.py`, `gm_talk.py`, `gm_tools.py`):** Whenever `not unlock_lore`:
     - Mask current `parties` and `character_states` in `_build_active_branch_state_fields`.
     - Run `_filter_turns_secret_movement_state(...)` (mirroring `_filter_turns_hidden_spawned_props`) across **`[*branch_turns, *all_turns]` in `get_campaign_state_bundle`** AND **`[leaf_turn]` in `get_campaign_turn_delta` (live SSE `phase5_complete`)**, masking historical `world_snapshot.parties`, `character_state` / `character_states` `movement_plan`, and `post_turn.party_event_delta.movement_events` using both `revealed_edge_ids` and `revealed_edge_pairs`.
     - Strip `known_secret_links`, truncate `waypoints` prior to any undiscovered secret leg (`e.is_secret and not is_edge_revealed(...)`), and mask `next_waypoint_id` / `to_location_id` if currently `in_transit` along an undiscovered secret leg.
   - **Frontend Player vs. GM Rendering:** Player Mode displays transit status text only inside `PartyManagementModal` and Live Inspector `Elsewhere (N)` (`"In transit → <Next Stop>"` on non-secret/revealed legs, or `"In transit"` on secret legs), with **zero** Map route overlays or mid-edge transit pins. GM Mode renders dashed route overlays, mid-edge transit markers at `progress_ratio`, and route details in `MapDetailsDrawer`.

9. **Mode 2 Forward Compatibility:**
   - Include `mode: Literal["manual", "routine"] = "manual"` on `MovementPlan` (default `"manual"`) so Feature #3 can add `"routine"` and clock schedule fields cleanly without breaking existing records.

---

## 3. Functional Requirements

### FR-1: Leaf Schemas & SQLite Persistence
1. **Leaf Models (`backend/app/schemas/party.py`):**
   - `MovementLinkOverride`: `from_location_id: str`, `to_location_id: str`, `bidirectional: bool = True`.
   - `MovementPlanMode = Literal["manual", "routine"]` *(Feature #2 uses `"manual"` only).*
   - `MovementPlanStatus = Literal["moving", "dwelling", "arrived", "paused_on_scene", "paused_in_player_party", "blocked"]`.
   - `MovementPlan`:
     - Configuration: `mode: MovementPlanMode = "manual"`, `target_location_ids: list[str]`, `loop: bool = False`, `dwell_minutes: int = Field(default=0, ge=0, le=10080)`, `unit_speed_modifier: float = Field(default=1.0, ge=0.25, le=10.0)`, `known_secret_links: list[MovementLinkOverride] = Field(default_factory=list)`, `bypass_blocked_links: list[MovementLinkOverride] = Field(default_factory=list)`. *(Collapse consecutive duplicate `target_location_ids` cleanly in `@model_validator`.)*
     - Runtime Progress: `status: MovementPlanStatus = "moving"`, `status_reason: str | None = None`, `target_index: int = Field(default=0, ge=0)`, `waypoints: list[str] = Field(default_factory=list)`, `leg_elapsed_minutes: float = Field(default=0.0, ge=0.0)`, `dwell_remaining_minutes: float = Field(default=0.0, ge=0.0)`, `in_transit: bool = False`.
   - Attach `movement_plan: MovementPlan | None = None` to `PartyRecord`.
   - Add `MovementEvent(BaseModel)` (`unit_kind: Literal["party", "solo"]`, `unit_id: str`, `unit_name: str`, `party_id: str | None = None`, `character_id: str | None = None`, `kind: Literal["moved", "in_transit", "arrived_destination", "arrived_at_player_location", "rerouted", "blocked"]`, `from_location_id: str`, `to_location_id: str`, `next_waypoint_id: str | None = None`, `progress_ratio: float | None = None`, `note: str = ""`) and `movement_events: list[MovementEvent] = Field(default_factory=list)` to `PartyEventDelta`.
2. **Solo Character Plan Persistence (`backend/app/schemas/character.py`, SQLite, & Repos):**
   - Attach `movement_plan: MovementPlan | None = None` to `CharacterStateSnapshot` (kept cycle-free by importing `MovementPlan` from leaf `app.schemas.party`).
   - Add `movement_plan_json TEXT NULL` to `character_states` in `backend/app/db/schema.sql`, idempotent `ALTER TABLE` in `backend/app/db/repos/schema_init.py`, `_parse_movement_plan_json` / `_dump_movement_plan_json` in `backend/app/db/repos/base.py`, and read/write parity across all `character_states` queries—including `save_turn_node` (explicit insert + parent-clone `SELECT`/`INSERT`), `update_turn_post_clerk` (`ON CONFLICT DO UPDATE`), `restore_turn_canonical_states`, `turns.py` hydration, `campaigns.py`, `campaign_spatial.py`, and `zcc_campaign_io.py`.

### FR-2: Pure Deterministic Navigation & Tick Engine (`backend/app/engine/movement.py`)
Register `app.engine.movement` (`depends_on = ["app.schemas"]`) in `backend/tach.toml`, add `"app.engine.movement"` to `depends_on` for all consumer modules (`app.db`, `app.engine.parties`, `app.engine.clerk`, `app.engine.context`, `app.engine.gm_talk`, `app.engine.gm_tools`, `app.routers.campaign_routes`, `app.routers.enrich`) with strictly one-way dependencies (`app.engine.parties -> app.engine.movement`), and implement:
1. `compute_non_secret_reachable_location_ids(locations, edges, *, start_location_id, revealed_edge_ids, revealed_edge_pairs=(), visited_location_ids, current_location_id) -> set[str]`: BFS over active branch `(not e.is_secret) or is_edge_revealed(e.id, u, v, revealed_edge_ids, revealed_edge_pairs)` edges from `start_location_id`, unioned with `visited_location_ids` and `current_location_id`.
2. `compute_shortest_path(start_location_id, goal_location_id, edges, *, known_secret_links=(), bypass_blocked_links=(), unit_speed_modifier=1.0) -> tuple[list[str], float] | None`: directed Dijkstra using physical duration + obstacle routing weight.
3. `build_movement_plan(...) -> MovementPlan`: normalizes `loop=False` if `< 2` unique targets, handles start-at-`target_location_ids[0]` (`arrived` for single stop `[A]`, or advancing `target_index` to first stop `!= current_location_id` for multi-stop `[A, B, ...]`), marks `"paused_on_scene"` if co-located with `player_location_id`, `"moving"` if path found, or `"blocked"` if unreachable.
4. `reroute_movement_plan_after_relocation(plan, new_location_id, edges, *, valid_location_ids, player_location_id=None) -> MovementPlan`: resets `in_transit` / `leg_elapsed_minutes` / `dwell_remaining_minutes` and rebuilds waypoints from `new_location_id`.
5. `advance_movement_plan(...) -> tuple[str, MovementPlan, list[MovementEvent]]`: handles skip guards, resume after player departs (`paused_on_scene -> moving`), deleted `target_location_ids[target_index]` (`status="blocked"`), mid-transit edge invalidation rollback + reroute, dwell consumption, loop modulo fast-forward, `MIN_EFFECTIVE_LEG_MINUTES = 0.01`, `MAX_TICK_STEPS = 512`, and player interception (`paused_on_scene`).
6. `advance_all_offscreen_movements(...)`: uses transient internal `MovementUnit` records to tick **both** eligible NPC parties and eligible solo characters (excluding anyone in the player party or inside any NPC party), returning updated parties, updated solo plans, per-character moved locations (`dict[str, str]`), and unified `list[MovementEvent]`.
7. `mask_movement_plan_for_player(plan, *, edges, revealed_edge_ids, revealed_edge_pairs=())` and `mask_movement_events_for_player(...)`: strips `known_secret_links`, truncates `waypoints` prior to any undiscovered secret edge, and masks undiscovered next-waypoint identity if currently `in_transit` along an undiscovered secret leg.

### FR-3: Phase 5 Clerk, Presence Filtering & Phase 3 / Zone 4 Arrival Cues
1. **Phase 5 Clerk Integration (`backend/app/engine/clerk/pipeline.py`):**
   - Preserve `movement_plan` on both `CharacterStateSnapshot(...)` constructors (`is_narrator_turn` and normal turn paths).
   - Reliably load active branch `world_rec` (matching `turns.py` CoW lookup) before advancing off-screen movement.
   - After `resolve_phase5_spatial_and_parties` and `turn_elapsed` are finalized, call `advance_all_offscreen_movements(...)` with `start_location_id=active_location.id`, `player_location_id=new_location_id`, `elapsed_minutes=turn_elapsed`, and active branch `world_rec.edges` + `world_rec.locations`.
   - Materialize `CharacterStateSnapshot` rows (projecting CARE state via `project_care_to_minute` to `new_campaign_elapsed`) for every moved/updated off-screen character—**merging** `current_location_id` and `movement_plan` into existing `updated_states_by_char[cid]` entries via `model_copy(update=...)` when a remote `@Character:` whisper already updated that character so neither overwrites the other (and clearing solo `movement_plan` for members belonging to NPC parties).
   - Store emitted `MovementEvent`s in `party_event_delta.movement_events` and append concise player-location arrival notes (`"<Party Name> arrived at <Room>."` for parties; `"<Character Name> arrived at <Room>."` for solo NPCs—zero `"party"` phrasing for solo).
2. **Universal `in_transit` Presence Exclusion:**
   - Exclude `get_in_transit_character_ids(parties, character_states)` everywhere room presence is resolved: `turns.py` (`present_ids`), `turn_streaming.py` (`present_char_ids`), `enrich.py`, `lore_scope.py`, `assembler.py`, `zone4_ephemeral.py`, and `parties.py` (`resolve_phase5_spatial_and_parties` invite/co-location/movement filtering).
   - Preserve `PartyRecord.movement_plan` across `reconcile_parties_strict_colocation`, `apply_party_leave`, `apply_party_kick`, and `resolve_character_location_override`.
   - Pass `prior_char_movement_plans` into `resolve_phase5_spatial_and_parties` and return `updated_char_movement_plans` for player-party pause/resume and `2 → 1` split plan transfers.
3. **Turn N+1 Arrival Cues (`cognition/runner.py`, `turn_streaming.py`, `assembler.py`, `zone4_ephemeral.py`):**
   - Plumb `recent_movement_events` (sourced from `leaf_turn.post_turn.party_event_delta.movement_events`, filtered to `kind == "arrived_at_player_location"` and `to_location_id == active_location.id`) into **both** Phase 3 Character Cognition (`runner.py`) and Zone 4 (`build_zone4_ephemeral_tail_frame` via `assembler.py`), rendering a concise 1-line `<recent_arrivals>` cue framing solo arrivals individually (`<Name> just arrived from <Origin>`) and NPC party arrivals cleanly as a group.

### FR-4: Campaign API, Spoiler Projection, `.zcc` & GM Talk/Tools
1. **Endpoints (`schemas_and_gate.py`, `crud_and_state.py`, `campaign_spatial.py`):**
   - `PATCH /api/campaigns/{campaign_id}/parties/{party_id}/movement-plan` (`MovementPlanUpdateRequest`): supports `clear: bool = False` or `target_location_ids`, `loop`, `dwell_minutes`, `unit_speed_modifier`, `bypass_blocked_links`, `known_secret_links`. Enforces `403 Forbidden` (Player Mode `known_secret_links` or secret-gated targets) and `422 Unprocessable Entity` (player party, unknown `location_id`, `loop=True` with `< 2` unique targets, invalid numeric bounds).
   - `PATCH /api/campaigns/{campaign_id}/characters/{character_id}/movement-plan`: sets/updates/clears solo `CharacterStateSnapshot.movement_plan` (`403` for secret links/targets in Player Mode; `422` if character is in Your Party or an NPC party, unknown `location_id`, or `loop=True` with `< 2` unique targets).
   - `POST /api/campaigns/{campaign_id}/parties`: extend `PartyCreateRequest` with optional `movement_plan: MovementPlanUpdateRequest | None = None` and `inherit_leader_movement_plan: bool = False` (same `403`/`422` checks).
   - `POST /api/campaigns/{campaign_id}/characters/{character_id}/location-override`: auto-reroutes affected solo/shrinking-party plans from the new location (and transfers `2 → 1` party plan onto remaining solo NPC).
   - `POST /api/campaigns/{campaign_id}/location-override`: updates `override_campaign_location` / `resolve_location_override_movement` to resume left-behind `paused_in_player_party` solo NPCs (and transfer `2 → 1` party plans) while pausing stationary moving/dwelling units already at `target_loc_id` (`paused_on_scene`).
   - `DELETE /api/campaigns/{campaign_id}/parties/{party_id}`: dissolves the NPC party cleanly (clearing its `movement_plan`).
2. **Server-Side Spoiler Projection (`turns.py`, `gm_talk.py`, `gm_tools.py`):**
   - Mask current `parties` & `character_states` inside `_build_active_branch_state_fields`, and apply `_filter_turns_secret_movement_state(...)` across `[*branch_turns, *all_turns]` in `get_campaign_state_bundle` AND `[leaf_turn]` in `get_campaign_turn_delta` (SSE `phase5_complete`) whenever `not unlock_lore`.
   - Add a spoiler-gated off-screen movement summary block in `gm_talk.py` and surface masked `movement_plan` details in `gm_tools.py` (`_format_character_detail` / `get_campaign_entity`).
3. **`.zcc` Import/Export (`zcc_campaign_io.py`):**
   - Export/import and remap IDs across `parties_json` (`_remap_parties_json`), `character_states.movement_plan_json` (`INSERT INTO character_states`), and `post_turn_delta.party_event_delta.movement_events` (`unit_id` remapped only when `unit_kind == "solo"`).

### FR-5: Frontend UI & Mechanics Documentation
1. **Types, Pure Helpers & API (`frontend/src/types/{party,character,turn,index}.ts`, `frontend/src/utils/movementHelpers.ts`, `frontend/src/api/campaigns.ts`):**
   - Mirror all movement types and add `patchPartyMovementPlan` / `patchCharacterMovementPlan`.
   - Place `computeNonSecretReachableLocationIds` and transit label formatters strictly in `frontend/src/utils/movementHelpers.ts` (complying with `no-utils-local-upward` in `.dependency-cruiser.cjs`).
2. **`App.tsx` + `PartyManagementModal.tsx` (Unified Route Editor):**
   - Wire optional props from `App.tsx` (`edges`, `revealedEdgeIds`, `visitedLocationIds`, `unlockLore`, `onPatchPartyMovementPlan`, `onPatchCharacterMovementPlan`) with safe defaults so existing Vitest tests remain compatible.
   - Add collapsible **Route / Movement** editor inside both **NPC Parties** and **Solo Characters** (`target_location_ids` builder scoped by `computeNonSecretReachableLocationIds` when `!unlockLore` vs. all rooms when `unlockLore`, `Loop patrol`, `Dwell (min)`, `Speed`, `bypass_blocked_links`, GM-only `known_secret_links`, live status badge, optional "Inherit leader's route" on NPC party creation, and `Save Route` / `Clear Route`).
3. **Live Inspector, Turn Cards & Map UI:**
   - `LiveInspector.tsx` / `CharacterRow.tsx` (plus Codex state views): exclude `in_transit` members from `Here`; show `"In transit → <Next Stop>"` (or `"In transit"` when masked) in `Elsewhere (N)`.
   - `TurnCard.tsx` & `AgentChangesModal.tsx`: count `(ped.movement_events?.length ?? 0) > 0` in `mutations` (preventing false `isNoop`), render a concise subtle arrival pill in Turn N's footer (`"<Party> arrived at <Room>"` / `"<Char> arrived at <Room>"`), and display movement events in Agent Changes.
   - `App.tsx` → `SpatialTopologyView.tsx` (optional `parties`, `characterStates`, `characterRecords` props) → `SpatialTopologyCanvas.tsx` & `MapDetailsDrawer.tsx`: render dashed route overlays and mid-edge transit pins (`progress_ratio`) + route drawer details **strictly** in GM Mode (`unlockLore === true`).
   - Update `spatial-parties` in `mechanicsCatalog.ts` and regenerate `game_mechanics_catalog.json` (`NewCampaignModal.tsx` stays untouched).

---

## 4. Acceptance Criteria
1. **Pathfinding:** Given directed `distance_meters`, `speed_modifier`, `obstacles`, `is_blocked`, and `is_secret` edges, `compute_shortest_path` selects lowest weighted time, ignores blocked/secret edges by default, and honors overrides without inheriting `revealed_edge_ids`.
2. **Multi-Turn & Solo Unification:** Both an NPC party and a solo NPC with `MovementPlan` step edge-by-edge across turns (even while simultaneously receiving a remote whisper), stay excluded from departure-room presence/invites while `in_transit=True`, materialize synchronized `CharacterStateSnapshot` + CARE rows upon node arrival, and never leak `"party"` wording for solo NPCs.
3. **Interception & Turn N+1 Cognition / Zone 4:** Moving an off-screen unit onto `new_location_id` halts at `paused_on_scene`, renders Turn N's arrival pill, injects Turn N+1 arrival cues into Phase 3 Cognition & Zone 4, and resumes automatically after the player leaves.
4. **Loop Fast-Forward & Rerouting:** Cyclic patrol loops survive 24h+ (`1440 min`) skips (`<= 512` steps); deleted/blocked mid-transit edges roll back to `waypoints[0]` and reroute (or mark `blocked`); deleted `target_location_id`s mark `blocked` cleanly without `KeyError`.
5. **Lifecycle Rules:** Both OOC character `location-override` and player OOC teleport (`override_campaign_location`) update/resume/pause affected plans cleanly; solo join pauses in player party & resumes on leave; `2 → 1` split transfers party plan to remaining solo character; OOC Disband clears party plan.
6. **Spoiler Gating, CoW Reveal & Branch / `.zcc` Parity:** Player Mode returns `403` on `known_secret_links` and secret-gated targets, keeps CoW-edited revealed edges accessible via `revealed_edge_pairs`, masks secret waypoints/events across current state, historical turns (`get_campaign_state_bundle`), live SSE (`get_campaign_turn_delta`), and GM Talk/Tools, omits Map overlays/pins in Player Mode, and restores exact transit/plans across Phase 5 retries, branch checkouts, and `.zcc` round-trips.
