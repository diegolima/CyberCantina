---
epic: viewpoint-switching
status: completed
last_updated: 2026-12-16
github_project: https://github.com/users/diegolima/projects/2
github_milestone: https://github.com/diegolima/CyberCantina/milestone/7
---

# Epic: Campaign Viewpoint Switching (Multi-POV Ensemble Play)

Living architectural north-star, cross-feature invariants, settled decision log, and implementation roadmap for multi-POV viewpoint switching in campaigns—spanning unified runtime actors, strict per-character Fog-of-War, generalized pairwise secret disclosure, Persona autonomous profiles with CARE handover synthesis, and lazy prefix-invariant POV turn projections.

---

## 1. Vision & Non-Goals

### Vision
Turn CyberCantina's single-protagonist campaign loop into true ensemble multi-POV roleplay where players can start with a Persona or directly as a cast Character, switch viewpoints to any active campaign cast member at any turn (even across the world before paths cross), hand their former POV character over to CARE-driven AI control with emotional and narrative continuity, experience strict per-character Fog-of-War and generalized pairwise secret disclosure, and optionally replay witnessed turns from the new character's perspective via a lazy, prefix-invariant POV projection layer:
- **One canonical story tree across all POVs:** All turns, branches, world snapshots, clocks, spatial overrides, appointments, and memories share one canonical `turn_nodes` DAG stamped with `pov_actor_id`, so checking out or branching from any historical turn remains structurally consistent across every character without cloning timelines.
- **Runtime actor parity:** Treat the campaign's Persona as a real campaign-scoped actor (`character_scope = 'campaign_persona'`) alongside cast Characters, retiring special-case `"player"` sentinels and `persona_turn_states` split-state plumbing.
- **Strict per-character epistemic & spatial boundaries:** Isolate Map exploration, revealed edges/props/lore, met cast, and secret disclosures per character (with deterministic baseline seeding for NPCs), while GM Mode unlocks the omniscient view.
- **Seamless AI handover & voice continuity:** Keep CARE inactive while user-controlled (zero per-turn overhead), require a minimal Autonomous Profile (`baseline_psyche`, `core_persona`, `communication_style`) to switch away from a Persona (draftable inline with a 1-click AI wand), and bridge emotional/goal state on handover via a one-shot editable synthesis pass.
- **Lazy, non-canonical POV replay:** Rewrite only witnessed turns on the active branch within the recent working window upfront (with lazy backfill), collapse contiguous unwitnessed spans into deterministic non-spoiler offscreen digest cards, and offer a clean **POV Cut** mode when Replay Turns is disabled.

### Explicit Non-Goals
- **No independent cloned per-character turn trees:** Duplicating `turn_nodes` per character creates world-state split-brain, branch-merge paradoxes, and cross-tree synchronization failures.
- **No eager rewriting of dormant/inactive branches on POV switch:** Only un-cached witnessed turns on the currently active branch are projected; dormant branches incur zero LLM cost unless checked out later.
- **No feeding LLM-rewritten `turn_pov_views` prose back into simulation state:** Phase 2 context assembly, Phase 3 cognition, Phase 5 Clerk extraction, `episodic_chunks`, and `vector_entries` always derive from canonical `turn_nodes` + witness filtering so rewrite drift or omissions can never corrupt simulation truth.
- **No cloning raw unfiltered canonical turns as owned by the new POV when Replay Turns is disabled:** Disable-replay uses **POV Cut** plus a collapsible read-only archive clearly badged with the original POV, preventing pronoun/identity collapse.
- **No per-turn shadow CARE tracking for the user-controlled character:** CARE remains inactive while user-controlled; bond and goal continuity is synthesized in a single handover pass when switching away.
- **No hosting POV switching inside `GmTalkDrawer` or polluting `gm_chat_messages`:** Viewpoint switching uses a dedicated Neuromancer-styled `ViewpointSwitchDrawer` rather than coupling into `GmTalkDrawer`, avoiding active GM session/proposal collisions, `gm_tools_enabled` requirements, drawer height/LOC bloat, and orphaned `gm_chat_messages` rows from routine switches or cancelled draft refinements.

---

## 2. Shared Architectural Invariants & Contracts

Every child feature under this epic must preserve these cross-feature contracts:

1. **Single Canonical Turn Tree & POV Ownership (`turn_nodes`):**
   - Keep a single shared branching `turn_nodes` DAG for each campaign.
   - Add `turn_nodes.pov_actor_id TEXT NULL REFERENCES characters(id) ON DELETE RESTRICT`, distinct from `turn_nodes.actor_id` (which records the responding AI character or synthetic waypoint such as `__narrator__` / `__solo__`). Legacy `NULL` rows resolve transparently to the campaign's original Persona actor.
   - Add `campaigns.active_pov_actor_id TEXT NULL REFERENCES characters(id)` to track the currently selected POV before the next turn is submitted, enabling UI inspection and POV projection preview without writing dummy turns.
   - **Checkout / Undo / Subtree-Delete Invariant:** Checking out any turn `T`, undoing the last turn (`DELETE /turns/last`), or deleting a subtree restores `campaigns.active_pov_actor_id` to the resulting target turn's `pov_actor_id` by default.

2. **Unified Runtime Actor Identity (`campaign_persona`):**
   - Extend `characters.character_scope` in `backend/app/db/schema.sql` to permit `'campaign_persona'` (updating the `CHECK` constraints so `'campaign_persona'` requires `origin_campaign_id IS NOT NULL` and `world_id IS NULL`). Campaign-persona rows are excluded from Library and World Cast listings and cascade-delete with the campaign.
   - Add `campaigns.persona_character_id TEXT NULL REFERENCES characters(id) ON DELETE SET NULL` pointing to the campaign's materialized `'campaign_persona'` row.
   - Allow starting a new campaign either with a Persona or directly as a cast Character (`persona_id = NULL`, `persona_character_id = NULL`).
   - Block removing the currently active POV actor or `persona_character_id` from a campaign; if a historical POV author is removed from the active cast, soft-retire them from active participation rather than hard-deleting their `characters` row so `turn_nodes.pov_actor_id` and `turn_pov_views` remain intact.

3. **Unified Per-Turn State & Sentinel Retirement (`character_states`):**
   - Every campaign participant—including the active POV actor—must have a `character_states(turn_id, character_id)` row on every turn.
   - Generalize `persona_turn_states.player_bypass_blocked_links_json` into `character_states.bypass_blocked_links_json` (retaining `persona_turn_states` purely as a read-compatibility fallback for unmigrated legacy turns).
   - Keep `world_state_snapshots.active_location_id` synchronized as a derived pointer to the active POV actor's `current_location_id` for that turn.
   - Retire `"player"` / `USER_PARTY_MEMBER_ID` sentinels in `world_state_snapshots.parties_json`, `appointments`, `campaign_appointment_history`, `character_states.relationship_notes_json`, `affective_state_json` bond targets, and disclosure provenance in favor of real `character_id` values (with a deterministic read-fallback mapping legacy `"player"` to `campaign.persona_character_id`).
   - Generalize party pause states (`paused_in_player_party` / `paused_in_npc_party`) so the "active controlled party" is dynamically whichever party contains `active_pov_actor_id`.
   - Always include `turn.pov_actor_id` in `episodic_chunks.witness_character_ids_json` and witness checks (`backend/app/engine/context/lore_scope.py`) so switching away and back preserves exact episodic boundaries.

4. **Strict Per-Character Fog-of-War & Deterministic Baseline Seeding:**
   - Move `visited_location_ids`, `visited_container_ids`, `revealed_edge_ids`, `revealed_prop_ids`, `revealed_lore_ids`, and `met_character_ids` onto per-character state (`discovered_state_json` on `character_states`, keeping legacy `world_state_snapshots` columns as read fallback for unmigrated campaigns).
   - **Deterministic Baseline Seeding:** Seed every NPC's initial discovery set deterministically from their starting location, immediate non-secret neighbors (or same Level-1 container), routine/movement-plan stops, co-located/party/appointment characters, and secret links unlocked by their held items (`unlocks_links`) or `bypass_blocked_links`.
   - Update every actor's discovery set live as they travel, witness reveals, or receive gossip.
   - Normal gameplay renders Chat, Campaign Map, and World Codex strictly scoped to `active_pov_actor_id`; enabling GM Mode unlocks the omniscient Map, Codex, and canonical turn inspection.

5. **Generalized Pairwise Secret Disclosure:**
   - Extend `ItemInstance` (`backend/app/schemas/character/items_and_markup.py`) with `is_secret` and `trigger_keywords` matching Persona defaults (`equipped`: `is_secret = False`; `inventory`: `is_secret = True`), plus opt-in `age_is_secret` (default `False` for existing Characters) and opt-in disclosable secret backstory/lore entries on `characters` (existing `memory_shards` remain private internal memories).
   - Generalize `character_states.unlocked_persona_keys_json` and `persona_knowledge_provenance_json` into pairwise `actor_disclosures_json` (`dict[subject_actor_id, list[str]]`) and `actor_disclosure_provenance_json` on each observer's `character_states` (with legacy read-fallback).
   - Run disclosure detection for all active-scene speakers—both the user-controlled `user_message` and speaking NPCs in the room—and propagate unlocked disclosures through existing gossip rules.

6. **Persona Autonomous Profile, `ViewpointSwitchDrawer`, CARE Handover & Autonomy Stance:**
   - Add optional `autonomous_profile_json` to `personas` (and `campaigns.persona_snapshot_json`). Minimum required fields to switch *away* from a Persona: CARE `baseline_psyche`, `core_persona` (Core Demeanor), and `communication_style` (plus optional `personality_traits`, `moral_code`, `quirks_flaws`).
   - **Dedicated `ViewpointSwitchDrawer` Workflow Surface:** Triggering a POV switch opens a dedicated, Neuromancer-styled slide-up `ViewpointSwitchDrawer` (following the `DirectorChoicesDrawer` / `ProseGuidanceDrawer` pattern, never coupled to `GmTalkDrawer` or `gm_chat_messages`). It presents a **single consolidated handover card** containing the editable synthesized handover preview (CARE mood, bonds, `active_want`/`active_plan`), `Hold Position / Cautious` toggle, `Replay Turns` vs. `POV Cut` toggle, `Skip / Keep Baseline`, and `Confirm Switch`—preceded inline by the Autonomous Profile quick-setup card (with 1-click AI draft from `persona_bio` + recent witnessed turns and an opt-in checkbox to update the master Persona template) only when the Persona is missing its minimum profile.
   - **Deterministic Happy Path & Target-Independent Caching:** Confirming a switch (with `Skip / Keep Baseline` or after synthesis) is deterministic/non-LLM and works regardless of `gm_tools_enabled` or model tool capability. Cache outgoing handover synthesis per `(active_leaf_turn_id, outgoing_actor_id)` since it is target-independent—changing the target cast selector never re-triggers synthesis.
   - **Stateless Director-Note Refinement:** Include an optional compact `"Refine with a director note…"` input directly on the handover and Autonomous Profile cards, backed by dedicated constrained-JSON endpoints (`complete_structured`) that mutate the active draft fields deterministically in place. This works on small local models even when `gm_tools_enabled` is off, writes zero `gm_chat_messages`, and stays naturally spoiler-safe in Player Mode (scoped strictly to witnessed history and outgoing actor state).
   - **CARE Handover Continuity & Stance:** Keep CARE inactive while an actor is user-controlled (zero per-turn CARE cost). On handover to AI control, run the one-shot structured synthesis over witnessed turns since takeover to seed/update current CARE mood, relationship bonds, and `active_want`/`active_plan`. Handed-over actors default to Full NPC parity, paired with the optional `"Hold Position / Cautious"` toggle so players can protect their main persona from drastic unilateral choices.

7. **Cast Eligibility, In-Transit & Party Handover:**
   - Any active `campaign_characters` member is eligible for viewpoint switching regardless of whether the original Persona has met them yet; dormant/unactivated world-bundled NPCs remain excluded until they join the campaign.
   - Switching is allowed at any turn: pause the newly controlled character's autonomous `MovementPlan` while user-controlled (if mid-leg in transit, anchor them at `current_location_id` with a paused-journey cue); if they belong to an NPC party, adopt that party as the active controlled party and pause its autonomous route while user-controlled.

8. **Lazy Prefix-Invariant POV Projection (`turn_pov_views`) & Replay Modes:**
   - Add `turn_pov_views` (`turn_id`, `viewer_actor_id`, `witness_mode`, `pov_prose`, `pov_action_summary`, `source_hash`, `prompt_version`, `model_name`, `created_at`) with `PRIMARY KEY (turn_id, viewer_actor_id)` and `ON DELETE CASCADE` on both `turn_id` and `viewer_actor_id`.
   - **Prefix-Invariance:** Each row depends strictly on `turn_id` and its ancestor prefix (never sibling or descendant turns), making cached rows permanently reusable across all branches.
   - `witness_mode IN ('native', 'witnessed', 'unwitnessed')`:
     - `native` (`turn.pov_actor_id == viewer_actor_id`): renders canonical turn prose directly.
     - `unwitnessed` (`not did_character_witness_turn(turn, viewer_actor_id)`): stores `pov_prose = NULL` (zero LLM cost); the UI collapses contiguous `unwitnessed` spans into a single deterministic non-spoiler offscreen digest card (elapsed time, routine/movement legs completed, appointments resolved).
     - `witnessed`: strips unreceived `whispers_json`, other characters' `cognitions_json`, secret rolls, and undisclosed secrets *before* sending inputs to the POV Rewriter LLM.
   - **Replay Modes & Mirrored Progress Banner:**
     - **Replay Turns ON (default):** Stream-rewrite only un-cached witnessed turns within the recent working window (~15–20 witnessed turns) on the active branch upfront, committing each turn independently for partial-failure resumability, and expose a lazy `"Rewrite earlier turns"` backfill control when scrolling further back. Display live SSE rewrite progress inside `ViewpointSwitchDrawer` **and** mirror a lightweight inline status banner in the Chat Feed (`Rewriting witnessed turns X/Y… [Switch to POV Cut] [Pause] [Resume]`) so progress and controls stay accessible if the drawer is closed or on narrow/mobile viewports; pausing or switching to POV Cut preserves the committed POV switch and any already-committed `turn_pov_views` rows.
     - **Replay Turns OFF (POV Cut):** Insert a prominent POV Switch divider starting the new character's feed cleanly, collapse prior witnessed turns into an expandable read-only drawer badged `[Viewed as <Original POV>]` with a pronoun-consistency warning and a `"Rewrite POV now"` action, while still collapsing unwitnessed spans into offscreen digest cards.
   - **Simulation Truth Isolation:** Simulation phases (Phase 2 context, Phase 3 cognition, Phase 5 Clerk, episodic summarization, vector indexing) never read `turn_pov_views`.

9. **Cross-Subsystem Parity & Zero-Downtime Migration:**
   - Keep the **Branch Graph** as one unified story tree with every node badged/colored by its `pov_actor_id`.
   - Pass `active_pov_actor_id` to **GM Talk** so Neuromancer knows who the user currently controls; pass per-turn `pov_actor_id` into **`chapter_novelizer`** so multi-POV chapters handle viewpoint shifts cleanly.
   - Update `.zcc` campaign export/import to round-trip `autonomous_profile_json`, `persona_character_id` / `'campaign_persona'`, `turn_nodes.pov_actor_id`, `campaigns.active_pov_actor_id`, per-character discovery/disclosures, and optional `turn_pov_views` (tolerating absence on import).
   - Ship all schema changes as append-only numbered migrations under `backend/app/db/migrations/versions/` with full backward-compatible read fallbacks for existing campaigns.

---

## 3. Settled Decision Log

| Topic | Decision | Rationale |
|---|---|---|
| **Timeline architecture** | Single canonical `turn_nodes` DAG + `pov_actor_id` per turn + lazy `(turn_id, viewer_actor_id)` `turn_pov_views` cache | Guarantees automatic structural consistency across branching, checkout, undo, subtree delete, clocks, and spatial overrides without $N$-way tree sync or dormant-branch LLM waste. |
| **Fog-of-War scoping** | Strict per-character Fog-of-War from day one (`visited_locations`, `revealed_edges/props/lore`, `met_character_ids`) | Delivers genuine epistemic immersion when switching to characters in different parts of the world. |
| **NPC baseline discovery** | Deterministic baseline seeding + live tracking on travel, witnessed reveals, and gossip | Gives every cast member sensible starting awareness (home location, immediate non-secret neighbors/L1 container, routine stops, co-located/party/appointment contacts, key-unlocked links) without manual authoring overhead. |
| **Switchable cast eligibility** | Any active `campaign_characters` member (excluding dormant/unactivated world-bundled NPCs until joined), even if unmet by the original Persona | Supports true parallel ensemble play across separate storylines before characters ever meet. |
| **In-transit & party handover** | Allow switching anytime; pause newly controlled character's autonomous plan (anchoring mid-leg transit at `current_location_id` with a paused cue) and adopt any NPC party they belong to as active controlled party | Avoids frustrating switch blocks while preventing background Dijkstra movement from hijacking a user-controlled character or splitting their party. |
| **Minimum Autonomous Profile** | CARE baseline + Core Demeanor (`core_persona`) + `communication_style`; optional on Persona creation, with inline quick-setup card + 1-click AI draft inside `ViewpointSwitchDrawer` on mid-campaign switch (opt-in save to master Persona) | Keeps Persona authoring friction-free while ensuring AI-controlled personas stay in-character with real voice and values. |
| **POV switch surface (`ViewpointSwitchDrawer`)** | Dedicated Neuromancer-styled slide-up drawer (following `DirectorChoicesDrawer` / `ProseGuidanceDrawer`) with a single consolidated handover card, zero `gm_chat_messages` pollution, and target-independent `(active_leaf_turn_id, outgoing_actor_id)` synthesis caching | Avoids `GmTalkDrawer` height/LOC bloat, active GM proposal collisions, and orphaned `gm_chat_messages` while letting users switch candidate targets instantaneously. |
| **Optional director-note refinement** | Stateless `"Refine with a director note…"` input on handover & Autonomous Profile cards backed by dedicated `complete_structured` JSON endpoints | Mutates draft fields deterministically in place even with `gm_tools_enabled` off or small local models, stays Player-Mode spoiler-safe, and leaves zero chat history pollution. |
| **CARE handover continuity** | CARE inactive while user-controlled; one-shot structured LLM synthesis over witnessed turns on handover with editable preview + `Skip / Keep Baseline` | Avoids per-turn CARE cost on player actions while preventing cold-start neutral-bond resets after long play. |
| **Outgoing actor autonomy** | Full NPC parity by default + optional `"Hold Position / Cautious"` toggle in `ViewpointSwitchDrawer` | Lets former POV characters participate naturally in the simulation while giving cautious players a guardrail against unwanted unilateral risks. |
| **Upfront POV replay scope** | Recent working window (~15–20 witnessed turns) on the active branch upfront with per-turn resumable commits + lazy `"Rewrite earlier turns"` backfill | Bounds switch latency and token spend on long campaigns while making deep history available on demand. |
| **Mirrored SSE rewrite progress UX** | Display live SSE progress in `ViewpointSwitchDrawer` and mirror a lightweight inline Chat Feed banner (`[Switch to POV Cut]`, `[Pause]`, `[Resume]`) | Keeps progress and controls accessible when the drawer is closed or on mobile, without an ambiguous `[Cancel]` label that implies undoing the committed POV switch. |
| **Unwitnessed turn display** | Collapsed deterministic non-spoiler offscreen digest card (elapsed time, routine/movement legs, appointments resolved) | Prevents LLM hallucination of offscreen filler while communicating what the active character actually experienced during gaps. |
| **Replay Turns disabled mode** | **POV Cut** divider + collapsible read-only archive badged `[Viewed as <Original POV>]` with consistency warning + `"Rewrite POV now"` action (unwitnessed spans still collapsed) | Eliminates pronoun/identity confusion without forcing an LLM rewrite upfront. |
| **Omniscient vs. POV inspection** | Strict POV by default; GM Mode unlocks omniscient Map, Codex, and canonical unwitnessed turns; Branch Graph always shows full POV-badged tree | Keeps regular play uncluttered and spoiler-safe while giving GMs and branch navigators full visibility. |
| **Branch Graph checkout POV** | Checking out turn `T` restores `T.pov_actor_id` by default (user can switch POV immediately after checkout) | Matches the exact canonical state and protagonist context recorded at `T`. |
| **Campaign start options** | Allow starting a new campaign with a Persona **or** directly as a cast Character (`persona_id = NULL`) | Naturally enabled by runtime actor parity and avoids forcing a throwaway Persona when playing an existing cast member. |
| **Secret disclosure parity** | Generalize secret-gated items/age/backstory to all Characters: Persona defaults on `ItemInstance` (`equipped` public, `inventory` secret), opt-in `age_is_secret` & secret backstory entries, active-scene speaker detection, pairwise `actor_disclosures` map | Brings full epistemic parity across all cast members without breaking existing Character schemas or leaking private `memory_shards`. |
| **Delivery structure** | 4-increment Epic (`unified-actors-and-fog-of-war` → `persona-autonomous-profile-and-character-start` → `live-viewpoint-switching-and-handover` → `pov-turn-replay-rewriter-and-chapters`) | Separates foundational data/sentinel cleanup, Persona/start UX, core live POV switching, and streaming POV turn rewriting into reviewable, independently testable releases. |

---

## 4. Feature Roadmap & Status

| # | Feature | Depends On | Status | GitHub Issue | Feature Package | Summary |
|---|---|---|---|---|---|---|
| 1 | `unified-actors-and-fog-of-war` | — | `completed` | [#29](https://github.com/diegolima/CyberCantina/issues/29) | `0.139.0` | Schema migration & repositories for `'campaign_persona'` actor row + `campaigns.persona_character_id`, `turn_nodes.pov_actor_id` + `campaigns.active_pov_actor_id`; retire `"player"` sentinels in parties/appointments/bonds/provenance; consolidate `persona_turn_states` bypasses into `character_states`; include `pov_actor_id` in witness tracking; strict per-character Fog-of-War (`discovered_state_json`) with deterministic baseline seeding & live updates; generalized pairwise `actor_disclosures` (`ItemInstance.is_secret`, opt-in secret age/backstory, active-scene speaker detection). Backward-compatible migrations; no POV switch UI yet. |
| 2 | `persona-autonomous-profile-and-character-start` | #1 | `completed` | [#30](https://github.com/diegolima/CyberCantina/issues/30) | `0.140.0` | Optional `autonomous_profile_json` on `personas` (`baseline_psyche`, `core_persona`, `communication_style`, optional traits/moral code/quirks), Persona Wizard & Inspector UI + 1-click AI draft generator, New Campaign modal support for starting directly as a cast Character (`persona_id = NULL`) alongside Persona start, plus `.zcc` & wiki updates. |
| 3 | `live-viewpoint-switching-and-handover` | #1, #2 | `completed` | [#31](https://github.com/diegolima/CyberCantina/issues/31) | `0.141.0` | Dedicated Neuromancer-styled `ViewpointSwitchDrawer` (`active_pov_actor_id` & cast eligibility) with single consolidated handover card, inline Autonomous Profile quick-setup card when missing (with opt-in save back to master Persona), target-independent `(active_leaf_turn_id, outgoing_actor_id)` handover synthesis cache with editable preview + `Skip / Keep Baseline`, stateless constrained-JSON `"Refine with a director note…"` input (zero `gm_chat_messages` pollution, works with `gm_tools_enabled` off), Full Autonomy vs. `Hold Position / Cautious` toggle, in-transit anchoring & NPC party adoption, checkout/undo/subtree-delete POV restoration, **POV Cut** mode (collapsible badged archive + deterministic non-spoiler offscreen digest cards), GM Mode omniscient Map/Codex/unwitnessed unlock, GM Talk `active_pov_actor_id` context, POV-badged Branch Graph, `.zcc` campaign export/import parity, `mechanicsCatalog.ts` & `../cybercantina-wiki` sync. |
| 4 | `pov-turn-replay-rewriter-and-chapters` | #3 | `completed` | [#32](https://github.com/diegolima/CyberCantina/issues/32) | `0.142.0` | `turn_pov_views` prefix-invariant projection cache table, SSE-streaming POV Rewriter pass (recent ~15–20 witnessed turns on active branch upfront with per-turn resumable commits + lazy `"Rewrite earlier turns"` backfill + `"Rewrite POV now"` from POV Cut) with live progress inside `ViewpointSwitchDrawer` mirrored to a lightweight inline Chat Feed status banner (`[Switch to POV Cut]`, `[Pause]`, `[Resume]`), strict pre-rewrite whisper/cognition/secret sanitization, multi-POV `chapter_novelizer` support, `mechanicsCatalog.ts` & `../cybercantina-wiki` sync. |

---

## 5. Worktree & Merge Hygiene

- Every child feature links back via `epic: viewpoint-switching` and `github_issue: <N>` in the YAML frontmatter of its `FRD.md`, `REVIEW.md`, `PLAN.md`, and optional `ARCHITECTURE.md`.
- Each child feature runs in its own isolated worktree (`scripts/worktree.sh create <slug>`) with its own feature-package approval gate and full verification pass.
- **GitHub Mirroring (`diegolima/CyberCantina`):** Track via the single reusable `CyberCantina` Project (`#2`, tagged with the `Epic` single-select field), one Repo Milestone (`Epic: Viewpoint Switching`), and one GitHub Issue per child feature (`#1`–`#4`).
- **Merge-time updates only:** Do **not** edit `docs/epics/viewpoint-switching.md` inside in-flight child feature branches. Update the Feature Roadmap table (`status`, `Feature Package` link), settled decisions, and `status: completed` (plus closing the Repo Milestone once all non-backlog increments ship) only on the rebased branch right before `git merge --ff-only`, including `Closes #<N>` in the merge commit message.
