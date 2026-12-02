---
epic: offscreen-movement-and-routines
status: completed
last_updated: 2026-12-02
github_project: https://github.com/users/diegolima/projects/2
github_milestone: https://github.com/diegolima/CyberCantina/milestone/1
---

# Epic: Off-Screen Movement & Routines

Living architectural north-star, cross-feature contracts, and implementation tracker for character starting locations, campaign-start party grouping, deterministic off-screen navigation, and clock-driven character/party routines.

---

## 1. Vision & Non-Goals

### Vision
Make the world feel alive outside the player's immediate field of view:
- Characters can begin campaigns in distinct **Character Starting Locations** across the world—either solo or grouped into pre-formed **NPC parties** with a designated leader and shared objective—while reserving the "Character Greeting" opening scene strictly for characters co-located with the player.
- Both multi-character NPC parties and solo off-screen characters navigate the world graph deterministically using physical metric distances and edge rules, passing through intermediate nodes and potentially intercepting the player en route.
- On worlds with parseable clocks, parties and solo characters can follow daily cyclic **clock-driven routines** (`target_time → target_location`), departing ahead of time based on calculated travel duration, delaying gracefully if the player is interacting with them, and surfacing deterministic schedule-pressure cues when running late.

### Explicit Non-Goals (Out of Scope for Features #1–#3)
- Off-screen NPC-vs-NPC encounters, off-screen combat, or off-screen dialogue simulation.
- Autonomous LLM goal re-planning during unrelated off-screen turns.
- Autonomous narrative LLM routine extraction on party formation, autonomous on-screen excused departures when overdue, and GM Talk routine tools (deferred to **Feature #4 — Backlog**).

---

## 2. Shared Architectural Invariants & Contracts

Every child feature under this epic must honor these contracts so earlier increments never paint later ones into a corner:

1. **Solo NPC Unification (Zero "Party" Leakage):**
   - Keep `PartyRecord` strictly `>= 2` members (`min_length=2` in `backend/app/schemas/party.py`).
   - Attach the shared `MovementPlan` / routine schema to **both** `PartyRecord` (for 2+ NPC parties) and solo `CharacterStateSnapshot` (for solo NPCs), and tick both uniformly inside `backend/app/engine/movement.py` via a transient internal `MovementUnit` adapter.
   - Solo characters are displayed in UI under **Solo Characters** (never as 1-character parties), and LLM prompts, cognition heuristics, and Zone 4 blocks must **never** refer to solo characters as being in a party.

2. **Character Starting Locations (Spoiler-Safe):**
   - Add `is_character_starting_location: bool` to `LocationNode` (SQLite `location_nodes`, schemas, Map/World editor, `.zcc` import/export, World Wizard drafts, and sensible spots in built-in seed worlds), kept distinct from `is_starting_location` (player spawn) and `is_hub`.
   - In `NewCampaignModal`, the character placement picker strictly lists only the player's starting location plus locations explicitly flagged `is_character_starting_location = True` (hiding/disabling the picker when none are flagged so unvisited world topology is never leaked).

3. **Turn 0 Spawn, Visited-Room & Greeting Hygiene:**
   - Keep Turn 0 `active_location_id` anchored to the world's `is_starting_location` (decoupled from `character_locations` overrides).
   - Exclude off-screen character starting locations from Turn 0 `visited_location_ids`.
   - Gate the **"Character Greeting"** opening focus strictly to characters starting in the player's starting location (`active_location_id`). Provide a deterministic Narrator fallback opening prose (derived from `starting_location.description`) when zero characters start with the player and `starting_message` is blank.

4. **Additive Two-Mode `MovementPlan` Schema:**
   - **Mode 1 (Feature #2):** Manual destination & dwell-based patrol loops (`one-shot` or `dwell_minutes` loops). Calendar-agnostic—works on every world including custom calendars.
   - **Mode 2 (Feature #3):** Clock-scheduled routines (`list[RoutineEntry(target_time="HH:MM", location_id, label?)]`) on the exact same `MovementPlan` schema for parseable `YYYY-MM-DD HH:MM` world clocks (falling back/keeping Mode 1 available on custom-calendar worlds).

5. **Edge-by-Edge Dijkstra Transit, Node-Anchored `in_transit` & CoW Safety:**
   - **FK-safe `in_transit`:** `PartyRecord.location_id` and `CharacterStateSnapshot.current_location_id` always reference a valid `location_nodes.id` (the departure / last reached node). When `in_transit == True` (`leg_elapsed_minutes > 0`), exclude those members from active room presence everywhere (`scene_characters`, `turns.py`, `assembler.py`, Zone 4, and UI room lists).
   - **Directed Dijkstra:** Physical duration `distance_meters / (70.0 * speed_modifier * unit_speed_modifier)`; soft routing weight applies `+15%` per obstacle (`min(len(obstacles), 6)`). Exclude `is_blocked` and `is_secret` edges by default; honor explicit CoW-resilient endpoint-pair overrides (`known_secret_links`, `bypass_blocked_links`) isolated from `revealed_edge_ids`.
   - **Mid-transit invalidation & safety bounds:** Enforce `MIN_EFFECTIVE_LEG_MINUTES = 0.01`, loop modulo fast-forwarding on long time skips (when player is not on the loop), and `MAX_TICK_STEPS = 512`. If an in-transit edge is deleted or newly blocked, reset to `waypoints[0]` and reroute deterministically (marking `status = "blocked"` if unreachable).
   - **Off-screen state materialization:** Whenever off-screen members advance to a new node in Phase 5 Clerk, project their CARE state and write updated `CharacterStateSnapshot` rows (`current_location_id = new_location_id`) so `reconcile_parties_strict_colocation` never desyncs.
   - **On-scene supremacy & interception:** Never tick units already co-located with the player (`start_location_id`, `not in_transit`). Check interception against the player's post-turn `new_location_id`, halting immediately at `new_location_id` (`status = "paused_on_scene"`) and emitting an arrival notice for Zone 4.

6. **Branch & `.zcc` Reproducibility:**
   - All movement plans, routine entries, and runtime transit/delay progress live inside per-turn snapshots (`WorldStateSnapshot.parties` and `CharacterStateSnapshot`). Checking out branches, deleting/rewinding turns, and exporting/importing `.zcc` archives restore exact movement state cleanly.

7. **Goal Preservation:**
   - Never clobber an authored or narrative `shared_goal` with transit text. Keep `shared_goal` intact as the overarching objective and surface a separate derived active transit/routine objective (e.g., `"Go to Docks — due by 18:00"`) when approaching departure or traveling.

8. **Delay-on-Interaction, Schedule Pressure & Smart Catch-Up:**
   - While co-located in the player's `active_location_id` (`not in_transit`), hold departure even past `departure_time` (`target_time - travel_minutes`).
   - Phase 5 Clerk marks co-located overdue units as delayed (`intended_departure_time`, `target_location_id`, `late_by_minutes`); Phase 3 Cognition and Zone 4 deterministically inject concise schedule-pressure cues (framed as a personal schedule for solo NPCs, never mentioning "party").
   - Once the player leaves an overdue unit behind, apply **smart catch-up**: depart immediately for the missed stop if still inside its slot before the next stop's departure time; if the next stop's departure time is already due, skip the stale stop and head straight to the current active stop.

9. **Membership Lifecycle & Spoiler Boundary:**
   - **Membership transitions:** Pause a solo NPC's routine while they are in the player's party (resuming automatically if they leave). When forming an NPC party, optionally inherit the leader's routine (or start clean). If an NPC party leader leaves or is kicked, the newly elected leader inherits the party's routine.
   - **Player Mode vs. GM Mode:** Operational movement/routine editing works in both modes (restricted to discovered/non-secret locations in Player Mode). `known_secret_links`, full map route overlays, and route segments touching undiscovered secret links (`is_secret=True` and not in `revealed_edge_ids`) are strictly GM-Mode-only and stripped/masked server-side whenever `unlock_lore = False`.

---

## 3. Settled Decision Log

| Topic | Decision | Rationale |
|---|---|---|
| **Epic & GitHub tracking** | `docs/epics/` in Git + 1 reusable `CyberCantina` GitHub Project (`Epic` field) + 1 Repo Milestone + 1 Issue per child feature | Keeps agent-authoritative specs in Git without Project/Milestone sprawl; issues close automatically via `Closes #N` on merge. |
| **Solo NPC representation** | Keep `PartyRecord` `>= 2` and share `MovementPlan` with solo `CharacterStateSnapshot` via engine adapter | Prevents "party" leakage into LLM prompts, Phase 3 heuristics, or UI badges while keeping one unified tick engine. |
| **Character Starting Location picker** | Strict: show only player's starting location + explicitly flagged `is_character_starting_location` nodes | Preserves world/map spoiler safety on existing worlds; avoids exposing unvisited rooms during campaign setup. |
| **Feature #2 vs. #3 split** | #2 ships Mode 1 (one-shot & `dwell_minutes` patrol loops); #3 adds Mode 2 (`target_time → location` routines) on `MovementPlan` | Zero throwaway UI; Mode 1 remains useful forever for non-clocked travel and custom-calendar worlds. |
| **Transit simulation** | Edge-by-edge Dijkstra stepping across intermediate nodes | Enables mid-route player interception in intermediate rooms and accurate GM map transit indicators. |
| **Routine goal vs. `shared_goal`** | Preserve `shared_goal`; inject separate derived active transit/routine directive | Avoids erasing user-authored or story-formed party objectives during routine transit. |
| **Overdue behavior** | Hold co-located units & inject deterministic schedule-pressure cues (autonomous on-screen departures deferred to #4) | Keeps Feature #3 deterministic and predictable while giving actors immediate awareness of lateness. |
| **Catch-up after player leaves** | Smart catch-up: visit missed stop if still in slot; skip stale stops if next departure is due | Avoids nonsensical back-and-forth rubber-banding after long scenes with the player. |
| **Routine membership lifecycle** | Pause solo routine in player party; optional leader inheritance on NPC party formation; leader-transfer inheritance | Preserves solo schedules across temporary player recruitment and keeps NPC patrols intact across roster shifts. |
| **Spoiler gating** | Operational editing in both modes (non-secret/discovered); secret overrides & full route overlays GM-Mode-only | Matches existing map/lore spoiler contract (`unlock_lore`) cleanly. |
| **Shared speed field (`v0.66.0`)** | Name the per-unit movement speed field `unit_speed_modifier` across `MovementPlan` (party + solo) instead of `party_speed_modifier` | Avoids leaking "party" terminology onto autonomous solo NPC routes in APIs, schemas, and prompts. |
| **Mode 2 clock gating, `"__secret__"` masking & reachability anchor (`v0.67.0`)** | Gate Mode 2 (`mode == "routine"`) behind `is_world_clock_parseable`, mask unvisited secret stops in Player Mode with `"__secret__"` + `label: null` (preserving `target_index`), and anchor Player-Mode reachable graph queries at `leaf_turn.world_snapshot.active_location_id` rather than target coordinates | Keeps custom-calendar worlds cleanly on Mode 1, prevents Player-Mode location/label leaks or silent `target_index` corruption, and closes presence-oracle probing into unvisited secret branches. |
| **Excused departures, GM proposal masking & opt-in Clerk routines (`v0.68.0`)** | Unlock `travel_intent='excuse_self'` on non-narrator stay turns strictly for `late_by_minutes >= 15` non-player-party leaders/solos (sorting overdue leaders ahead of followers for explicit Phase 5 `in_transit` splits), mask persisted GM movement proposals across `GET`/`confirm`/`PATCH` (`clear`/`manual`/`routine`), and keep Clerk routine extraction opt-in (`auto_extract_party_routines: false`) post-movement on newly formed/converted NPC parties | Prevents uninvited walk-outs or Phase 5 double-ticks, protects secret destinations/rationales across GM Mode toggles, and adds zero extra LLM latency to normal turns. |

---

## 4. Feature Roadmap & Status

| # | Feature | Depends On | Status | GitHub Issue | Feature Package | Summary |
|---|---|---|---|---|---|---|
| 1 | Starting Locations & Campaign Parties | — | `completed` | [#1](https://github.com/diegolima/CyberCantina/issues/1) | [0.64.0-starting-locations-and-parties](../features/0.64.0-starting-locations-and-parties/FRD.md) | `is_character_starting_location` (schema, editor, `.zcc`, World Wizard, seed worlds), Turn 0 spawn/visited decoupling, starting NPC party grouping, co-located Greeting gate |
| 2 | Deterministic Off-Screen Movement Engine | #1 | `completed` | [#2](https://github.com/diegolima/CyberCantina/issues/2) | [0.66.0-offscreen-movement-engine](../features/0.66.0-offscreen-movement-engine/FRD.md) | Unified party + solo Mode 1 `MovementPlan` (`unit_speed_modifier`, one-shot & dwell loops), Dijkstra edge stepping, node-anchored `in_transit`, interception, Clerk snapshots, complete Player-Mode masking, GM map overlays & `.zcc` |
| 3 | Clock-Driven Routines & Schedule Pressure | #2 | `completed` | [#3](https://github.com/diegolima/CyberCantina/issues/3) | [0.67.0-clock-routines](../features/0.67.0-clock-routines/FRD.md) | Mode 2 `target_time → location` routines, travel-time departure calc, `NewCampaignModal` & Party Modal setup, delay-on-interaction, smart catch-up, Cognition/Zone 4 lateness cues |
| 4 | Narrative Routine Intent & Excused Departures | #3 | `completed` | [#4](https://github.com/diegolima/CyberCantina/issues/4) | [0.68.0-narrative-routines](../features/0.68.0-narrative-routines/FRD.md) | Optional Clerk routine extraction (Magic Wand + opt-in party formation), autonomous `>= 15m` overdue excused departures, GM Talk movement tools & confirmation cards |

---

## 5. Worktree & Merge Hygiene

- Every child feature links back via `epic: offscreen-movement-and-routines` in the YAML frontmatter of its `FRD.md`, `REVIEW.md`, `PLAN.md`, and optional `ARCHITECTURE.md`.
- Each child feature runs in its own isolated worktree (`scripts/worktree.sh create <slug>`) with its own approval gate and verification pass.
- **Merge-time updates only:** To prevent merge conflicts across parallel worktrees, do **not** edit `docs/epics/offscreen-movement-and-routines.md` inside in-flight feature branches. Update the Feature Roadmap table (`status`, `Feature Package` link) and any newly settled decisions at merge time, and include `Closes #<N>` in the merge commit message to close the linked GitHub issue.
