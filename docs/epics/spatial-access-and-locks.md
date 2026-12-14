---
epic: spatial-access-and-locks
status: completed
last_updated: 2026-12-14
github_project: https://github.com/users/diegolima/projects/2
github_milestone: https://github.com/diegolima/CyberCantina/milestone/6
---

# Epic: Spatial Access, Directional Locks & Branch-Safe Permissions

Living architectural north-star, cross-feature invariants, settled decision log, and implementation roadmap for directional edge locks, branch-scoped unlock/relock state, item-backed key/pass access, standing actor clearance, narrative-first turn integration, and full Campaign Map / GM Mode / GM Talk / `.zcc` parity.

---

## 1. Vision & Non-Goals

### Vision
Eliminate static `is_blocked` lock traps—empirically observed in *Journey through St. Jude’s College* (`camp_f77d73f8ff`, Turns 5→6), where Jake used `Keys to Staff Apartment 01` to enter via a bidirectionally blocked door and was immediately trapped inside on Turn 6 because Zone 4 continued injecting `[obstacles: Locked Door; BLOCKED]` on the reverse edge—by introducing a cohesive, edge-scoped, branch-safe hybrid spatial access architecture:
- **Directional locks (`is_blocked` per directed edge):** Distinguish outside-only residential/private locks from sealed both-ways chambers directly on directed `location_edges` and in the Link Inspector.
- **Branch-scoped world lock state (`world_state_snapshots`):** Support unlocking and re-locking edges on an active timeline branch (e.g., propping a door open, unbolting a gate, cutting a fence, or locking up behind you) without mutating base world topology or leaking across branches.
- **Item-backed keys/passes (`unlocks_links`) & standing clearance (`bypass_blocked_links`):** Treat key ownership as live access (so transferring, dropping, or losing a key automatically moves/revokes access) while supporting standing non-item clearance (codes, master permissions, roster access) and keeping one-time crossings (escorted entry, stealth, lockpicking) non-persistent.
- **Unified traversability & narrative-first enforcement:** Share one pure effective-access resolver across Phase 1 pre-turn dice/intent, Zone 4 narrator exits, Phase 5 Clerk any-turn state tracking (with lazy runtime binding for unbound legacy keys), off-screen NPC Dijkstra routing, Campaign Map visuals, GM Mode editors, GM Talk tools, and `.zcc` / Save-World workflows.

### Explicit Non-Goals
- **No blanket "entering a blocked location grants permanent permission" heuristic:** Auto-granting access on room entry conflates escorted visits, stealth/lockpicking, traps/imprisonment, key-based access, and multi-entrance rooms, and corrupts NPC off-screen pathfinding.
- **No hard Phase 5 Clerk movement veto on `BLOCKED` edges:** Keep turn resolution narrative-first so unbound legacy keys and co-present NPCs letting the player through remain playable without artificial engine rejections.
- **No AI World/Character Wizard auto-generation of item-to-edge bindings:** Wizard prompt/schema generation of `unlocks_links` is out of scope for this epic.
- **No lock-durability or key-crafting minigame mechanics:** Obstacles remain governed by narrative prose, d20 mechanics checks, and boolean lock/access state.

---

## 2. Shared Architectural Invariants & Contracts

Every child feature under this epic must preserve these cross-feature contracts:

1. **Edge-Scoped & Directional Primitive (Never Location-Scoped):**
   - Blocking and access always target directed edges (`location_edges.is_blocked` per directed row; `MovementLinkOverride(from_location_id, to_location_id, bidirectional)`), never `LocationNode`s, so multi-entrance rooms and adjacent barriers remain independently governed.
   - Link Inspector exposes 4 directional states over the existing `location_edges.is_blocked` schema (`Open`, `Blocked Both Ways`, `Blocked A→B Only`, `Blocked B→A Only`), preserving 100% backward compatibility with existing worlds.

2. **Branch-Scoped World Lock Overrides (`world_state_snapshots`):**
   - Store per-branch lock/unlock overrides in `world_state_snapshots.edge_block_overrides_json` (mapping directed edge ID or canonical directed endpoint key to `bool` blocked state, mirroring `revealed_edge_ids_json`).
   - Supports both unlocking (`False`) and re-locking (`True`) on a branch without mutating base `location_edges.is_blocked` across sibling branches; rewinding or checking out branches restores exact historical lock state.

3. **Item-Backed Access (`unlocks_links`) & Ownership Lifecycle:**
   - Add optional `unlocks_links: list[MovementLinkOverride]` (default `[]`) to `ItemInstance` (`backend/app/schemas/character/items_and_markup.py`), `PersonaItemInstance` (`backend/app/schemas/persona.py`), and `LocationProp` (`backend/app/schemas/world/entities.py`), mirroring the world-scoping lifecycle of `lore_id`.
   - Because items live on per-turn snapshots (`persona_turn_states`, `character_states`, `world_state_snapshots.spawned_props`), **ownership equals access**: handing a key to an NPC or dropping it as a location prop automatically transfers/revokes access, and branch rewind restores prior bindings cleanly.
   - **Dual Binding Path:** Support both explicit authored bindings (World Props, world-linked Character items, Campaign Persona items) and **lazy Clerk runtime binding** on first confirmed use of an unbound key-like item—so existing worlds (such as *St. Jude’s College*) work immediately without manual migration or Turn-1 speculative guesses.
   - Mirror `lore_id` hygiene across world switches (prune stale link references when a character changes worlds), `.zcc` bundles/campaigns (remap location IDs on import; strip world-scoped `unlocks_links` on standalone character export), and **Save World from Campaign** (preserve authored/bound item links; keep branch unlocks runtime-only by default with an optional preview toggle to bake current branch lock states into base edges).

4. **Standing Actor Clearance (`bypass_blocked_links`) vs. One-Time Crossings:**
   - Mirror NPC `MovementPlan.bypass_blocked_links` for the player (`player_bypass_blocked_links: list[MovementLinkOverride]` on `persona_turn_states`).
   - Distinguish personal key/clearance use from leaving a barrier open: using a key to enter/exit a private door uses/binds item-backed access while keeping the edge locked to outsiders, unless prose explicitly states leaving it unlocked, propping it open, or clearing/destroying the barrier (`world_unblocked`).
   - **One-time crossings** (escorted/invited in, sneaking, climbing a fence, picking a lock without leaving it open) never persist as standing clearance or branch-wide unlocks.

5. **Single Pure Effective-Access Resolver (Unified Traversability):**
   - Centralize traversability evaluation in one pure backend helper (and mirrored frontend helper) for any actor (player or NPC). A directed edge is traversable if it is not effectively blocked under branch overrides, OR if:
     - **(a)** the edge is branch-unblocked via `edge_block_overrides`,
     - **(b)** the actor holds an item (equipped or carried) whose `unlocks_links` matches the edge,
     - **(c)** the actor holds a standing `bypass_blocked_links` override matching the edge, or
     - **(d)** a co-traveling party member or escort grants one-time crossing on that turn.
   - Off-screen NPC Dijkstra routing (`backend/app/engine/movement/routing.py`) automatically honors **(a)**, **(b)**, and **(c)** alongside existing `MovementPlan.bypass_blocked_links`.

6. **Narrative-First Prompt Projection & Phase 1 Mechanics Integration:**
   - Render explicit access tags in Zone 4 exits (`backend/app/engine/context/prompt_blocks.py`), Phase 1 pre-turn neighbor summaries (`backend/app/engine/phase1_pre/analysis.py`), and Phase 5 Clerk neighbors (`backend/app/engine/clerk/stage0_dispatch.py`): `UNLOCKED` (branch-unblocked), `ACCESSIBLE (via <item>)`, `ACCESSIBLE (clearance)`, or `BLOCKED (obstacles: ...)`.
   - Accessible or unlocked exits never trigger spurious obstacle d20 rolls in Phase 1; `BLOCKED` exits inform Phase 1 so forcing/picking/climbing triggers d20 under `auto` dice while still allowing the narrator to honor unbound keys or an NPC escort without any hard Clerk movement veto.
   - Include concise narrator guidance explaining `BLOCKED` semantics so narrators never trap actors who hold keys or are escorted through.

7. **Any-Turn Phase 5 Clerk Access & Lock Evaluation:**
   - Phase 5 Clerk evaluates `world_unblocked`, `world_relocked`, `actor_access_granted`, `actor_access_revoked`, and lazy unbound-key item bindings on **any turn** (including non-crossing turns such as learning a keypad PIN, having clearance revoked, or unbolting a gate before stepping through), while keeping `one_time_bypass` strictly non-persistent.

8. **Spoiler Safety, Campaign Map UX & GM Control Parity:**
   - Undiscovered secret edges (`is_secret=True` and not in `revealed_edge_ids`) stay strictly masked in Player Mode (`unlock_lore = False`) across item link pickers, access tooltips, GM Talk proposals, and Campaign Map badges.
   - Campaign Map & Link Inspector render distinct visual states (`Blocked` lock badge, `Accessible` key/clearance cue with tooltip, `Branch-Unlocked` open-lock cue); GM Mode toggles branch lock/unlock state and edits player/NPC standing overrides; GM Talk exposes schema-validated lock/access tools and confirmation cards.

---

## 3. Settled Decision Log

| Topic | Decision | Rationale |
|---|---|---|
| **Core access model** | Hybrid: branch-scoped edge unlock/relock state + actor access overrides (`unlocks_links` items & Clerk-classified `bypass_blocked_links`), keeping one-time crossings non-persistent | Handles physical doors/barriers, personal keys/passes, non-item clearance, and temporary escorts/trespass cleanly without conflating them. |
| **Item-to-edge linking** | Dual path: optional explicit `unlocks_links` in editors/exports + lazy Clerk runtime binding on first confirmed use for unbound key-like items | Gives deterministic authoring control while fixing existing worlds like *St. Jude’s College* immediately without manual migration. |
| **Lock directionality** | Support 4 directional states in Link Inspector (`Open`, `Blocked Both Ways`, `Blocked A→B Only`, `Blocked B→A Only`) over directed `location_edges.is_blocked` | Lets ordinary interior doors lock outsiders out while staying open from inside, without breaking bidirectional sealed barriers. |
| **Personal key vs. world unlock** | Using a key uses/binds personal item access (keeping door locked to outsiders) unless prose explicitly leaves it open, props it, or clears the barrier (`world_unblocked`) | Preserves apartment/office privacy when using keys while supporting physically unbolted/broken barriers. |
| **Clerk evaluation timing & binding target** | Evaluate on any turn (not only crossing turns); lazily bind unbound keys onto the item instance itself | Captures non-crossing unlocks/PIN grants immediately; bindings move automatically on item transfer/drop and rewind cleanly on branches. |
| **NPC, party & off-screen routing** | Unified resolver for player + NPCs + off-screen Dijkstra (branch unlocks, held `unlocks_links` items, `bypass_blocked_links`, and escort one-time crossing) | Eliminates drift between player narration, party escorting, and NPC off-screen navigation. |
| **Phase 1 / Zone 4 / Phase 5 enforcement** | Narrative-first with explicit access tags (`UNLOCKED`, `ACCESSIBLE (via ...)`, `ACCESSIBLE (clearance)`, `BLOCKED`) and Phase 1 obstacle roll awareness; no hard Clerk veto | Prevents false obstacle rolls on accessible exits and preserves `auto` d20 checks on blocked ones without breaking unbound keys or NPC escorts. |
| **Map UI, GM Mode & GM Talk** | Distinct Campaign Map / Link Inspector badges & tooltips (`Blocked`, `Accessible`, `Branch-Unlocked`), GM Mode lock/override controls, and GM Talk tools/cards | Gives players clear spatial feedback and gives GMs full runtime inspection and control. |
| **Authoring, `.zcc` & Save World** | Mirror `lore_id` pattern across World Props, world-linked Character items, Campaign Persona items, `.zcc` import remapping (strip on standalone char export), and Save World (keep item links; optional branch-unlock bake toggle) | Reuses established codebase scoping/remapping patterns and avoids orphan world IDs. |
| **Delivery structure** | 2-increment Epic (`spatial-access-core` → `spatial-access-ui-gm-and-zcc`) | Ships the complete runtime fix (including *St. Jude’s College* Turn 5→6) cleanly in Increment 1 before layering full authoring UI, GM Talk, and `.zcc` polish in Increment 2. |

---

## 4. Feature Roadmap & Status

| # | Feature | Depends On | Status | GitHub Issue | Feature Package | Summary |
|---|---|---|---|---|---|---|
| 1 | `spatial-access-core` | — | `completed` | [#27](https://github.com/diegolima/CyberCantina/issues/27) | [`0.133.0-spatial-access-core`](../features/0.133.0-spatial-access-core/FRD.md) | Directional `is_blocked` (backend + Link Inspector), `world_state_snapshots.edge_block_overrides_json`, `unlocks_links` on item schemas & `player_bypass_blocked_links` on `persona_turn_states` (DB migration + hydration), unified effective-access resolver shared by off-screen Dijkstra routing, Phase 1 pre-turn, Zone 4 prompt blocks, and Phase 5 Clerk any-turn lock/unlock/clearance/lazy-key mutations (resolves *St. Jude’s College* Turn 5→6 end-to-end). |
| 2 | [0.134.0-spatial-access-ui-gm-and-zcc](../features/0.134.0-spatial-access-ui-gm-and-zcc/FRD.md) | #1 | `completed` | [#28](https://github.com/diegolima/CyberCantina/issues/28) | `0.134.0` | Item-to-edge link picker UI (World Props, world-linked Characters, Campaign Persona), Campaign Map & Link Inspector visual cues (Blocked / Accessible / Unlocked), GM Mode branch lock/unlock & actor access editors, GM Talk tools & proposal cards, `.zcc` export/import ID remapping, Save World from Campaign preview/bake option, `mechanicsCatalog.ts` & `../cybercantina-wiki` sync. |

---

## 5. Worktree & Merge Hygiene

- Every child feature links back via `epic: spatial-access-and-locks` and `github_issue: <N>` in the YAML frontmatter of its `FRD.md`, `REVIEW.md`, `PLAN.md`, and optional `ARCHITECTURE.md`.
- Each child feature runs in its own isolated worktree (`scripts/worktree.sh create <slug>`) with its own feature-package approval gate and full verification pass.
- **GitHub Mirroring (`diegolima/CyberCantina`):** Track via the single reusable `CyberCantina` Project (`#2`, tagged with the `Epic` single-select field), one Repo Milestone (`Epic: Spatial Access & Locks`), and one GitHub Issue per child feature (`#1` and `#2`).
- **Merge-time updates only:** Do **not** edit `docs/epics/spatial-access-and-locks.md` inside in-flight child feature branches. Update the Feature Roadmap table (`status`, `Feature Package` link), settled decisions, and `status: completed` (plus closing the Repo Milestone once both increments ship) only on the rebased branch right before `git merge --ff-only`, including `Closes #<N>` in the merge commit message.
