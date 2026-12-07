---
feature: non-party-escort-movement-reconciliation
target_version: 0.89.0
document_type: frd
status: completed
last_updated: 2026-12-07
---

# Feature Requirements Document — Non-Party Escort & Leading NPC Movement Reconciliation

## 1. Problem Statement & Empirical Baseline

When the player moves into a new or existing location while guided, escorted, or accompanied by a non-party NPC (i.e., an NPC not formally in `"user"`'s party), CyberCantina moves the player's active scene to the destination while leaving the guiding NPC stranded behind in the origin location—even when both the narrative prose and the NPC's own post-turn Character State Agent recognize the shared movement.

### Empirical Trace (*Adventures in VN Sceneary*, `camp_993bd082f6`, `depth_index=52`)
Observed on `turn_7aa38511db` (preceded by `turn_4fd0815dd1` at `depth_index=51`), running `TheDrummer_Rocinante-XL-16B-v1` Q5_K_M on Ollama across all phases, starting in `The Rose Garden` (`loc_0683edff7a`) with `parties: []` and `Zoe Ashworth` (`char_4cd2296aea`) on an active Mode 2 daily routine:
- **Turn 51 (`turn_4fd0815dd1`)**: Player asked Zoe to lead the way; Zoe explicitly offered and stepped up to guide Jake through the northern hedge gap toward the chapel (`"it's probably better if I lead. I have a map of this place in my head, and you don't."`).
- **Turn 52 User Message**: `"I follow Zoe towards the chapel, listening to get with interest"`
- **Phase 1 (`pre_turn_json`)**: Correctly emitted `spatial_intent: "move_known"`, `target_location_hint: "The Chapel (via the Rose Garden's northern hedge path)"`.
- **Phase 3 (`cognition_json`)**: Emitted `travel_intent: "default"` for Zoe.
- **Phase 4 (`raw_prose`)**: Ignored `<movement_resolution>`'s `Staying Behind` directive and narrated Zoe physically leading Jake through the Rose Garden's northern hedge corridor to a fork near the chapel.
- **Phase 5 World Clerk (`post_turn_json`)**: Correctly improvised `loc_4b1b0bb5de` (`"Rose Garden — Northern Hedge Corridor (id='loc_4178d3f21e')"`) with `transition_type: "improvise_new"`, `notable_event_summary: "Zoe Ashworth led Jake through the Rose Garden's northern hedge corridor toward the chapel..."`, and moved Jake's `active_location_id` to `loc_4b1b0bb5de`.
- **Phase 5 Character Agent (`character_states`)**: Zoe's `physical_context` was updated to `"standing at the Rose Garden fork, facing Jake, clutch bag at her side, one hand gesturing toward the right path, fog"`, yet her `current_location_id` remained `loc_0683edff7a` (`The Rose Garden`), and `party_event_delta.stayed_behind_ids` recorded `["char_4cd2296aea"]`.

### Three Compounding Root Causes
1. **Phase 3 `"follow_player"` Framing Bias (`cognition_prompts.py`, `choices.py`, `cognition/heuristics.py`)**:
   - `_render_cognition_travel_guidance` ([`cognition_prompts.py`](file:///home/diegolima/Git/cybercantina/backend/app/engine/parties/cognition_prompts.py#L406-L415)) tells non-party NPCs and NPC-party leaders: *"You remain here in this room (`travel_intent='default'`) unless your own goals compel you to follow them (`travel_intent='follow_player'`)"*, while `_append_party_cognition_schema_fields` ([`choices.py`](file:///home/diegolima/Git/cybercantina/backend/app/engine/choices.py#L245-L246)) provides only `"Explicit travel choice when player movement occurs this turn."`
   - When an NPC is **leading, guiding, or escorting** the player—rather than trailing behind them—12B–16B models interpret `'follow_player'` literally as *"be a follower"* and select `'default'`. Across all 52 turns in `camp_993bd082f6`, `travel_intent` was `'default'` 100% of the time; Zoe only moved on Turns 36–39 because she was temporarily inside `"user"`'s party.
   - This false `'default'` causes Zone 4 `<movement_resolution>` ([`zone4_prompts.py`](file:///home/diegolima/Git/cybercantina/backend/app/engine/parties/zone4_prompts.py#L271-L285)) to instruct Phase 4 that the guide is `Staying Behind`, creating a direct contradiction with the established dialogue.
2. **Phase 5 Split Authority & Hard Override (`reconciliation.py`, `stage0_dispatch.py`, `stage4_characters.py`)**:
   - In parallel Phase 5 dispatch, **only** the Global World Clerk (`WorldPostTurnDelta`) decides whether a scene crossed a spatial boundary (including improvising a brand-new corridor/area like `"Rose Garden — Northern Hedge Corridor"`), yet `WorldPostTurnDelta` has no field to report which co-present NPC(s) crossed that boundary alongside the player—and on `/narrate` turns (`is_narrator_turn=True`), Character State Agents do not run at all.
   - Meanwhile, the Character State Agent runs in parallel without seeing the World Clerk's `transition_type` decision (so on an improvised corridor inside a garden, it may reasonably assume the scene remained in `The Rose Garden` and emit `stay_here`).
   - Worse, in `resolve_phase5_spatial_and_parties` ([`reconciliation.py`](file:///home/diegolima/Git/cybercantina/backend/app/engine/parties/reconciliation.py#L401-L436) and [L631](file:///home/diegolima/Git/cybercantina/backend/app/engine/parties/reconciliation.py#L631)), whenever `state.player_moved` is `True`, non-party NPCs (and NPC-party leaders/followers) check **only** Phase 3's pre-prose `intent == "follow_player"` and completely discard `char_deltas[cid].location_transition == "follow_player"`. Downstream, [`stage4_characters.py`](file:///home/diegolima/Git/cybercantina/backend/app/engine/clerk/stage4_characters.py#L114-L127) overwrites `c_delta.location_transition` back to `"stay_here"` from `resolved_end_locs`.
   - Whenever Phase 1 misclassifies a movement turn as `spatial_intent == "stay"`, Phase 3 omits `travel_intent` from its schema completely (`travel_intent_enum = None`), guaranteeing that any non-party NPC is stranded even if both Phase 4 prose and the World Clerk move the scene.
3. **Secondary Defect Observed on the Same Turn — Leaked `(id='...')` in Improvised Location Names (`post_turn_world.py`, `spatial_improviser.py`, `defaults.py`)**:
   - The World Clerk echoed the `(id='loc_...')` annotation pattern from `Known Exits` into `entered_location_name` / `ImprovisedLocationSpec.name` (`"Rose Garden — Northern Hedge Corridor (id='loc_4178d3f21e')"`), and no deterministic sanitizer strips trailing `(id='...')` annotations from improvised location names.

---

## 2. Settled Design Decisions, Goals & Non-Goals

### Settled Design Decisions
1. **Phase 5 Co-Movement Authority (World Clerk + Character Agent Union)**:
   - Add `accompanying_character_ids: list[str] = Field(default_factory=list, ...)` on `WorldPostTurnDelta` (strictly internal to Phase 5 World Clerk; not copied onto `PostTurnStateDelta` or exposed in frontend types, because `PostTurnStateDelta.party_event_delta.followed_player_ids` and `character_deltas[cid].location_transition` already persist the final resolved movement outcome) so the same LLM pass that decides a room/area boundary was crossed can directly report which co-present NPC(s) crossed with the player.
   - Honor the **union** of World Clerk `accompanying_character_ids` (normalized against co-present `scene_characters`) and Character Agent `location_transition == "follow_player"`, guarded against unmentioned bystanders and explicit `stay_behind` / `restrained` / `incapacitated` states.
2. **Enum Literals (`"follow_player"`)**:
   - Keep `"follow_player"` unchanged across `TravelIntent`, `CharacterLocationTransition`, turn snapshots, `.zcc` archives, and frontend TypeScript types. Improve Phase 3 prompt/schema wording + synonym coercion and rely on the Phase 5 World Clerk + Character Agent union to catch any remaining Phase 3 misses.
3. **NPC-Only Party & `stay_behind` Rules**:
   - Leader-anchored for NPC-only parties: when prose-grounded recovery moves an NPC-party leader, their co-located non-`stay_behind`, non-`in_transit`, non-`restrained`/`incapacitated` followers travel with them (matching Model 1 party rules); an individual NPC-party follower moves if explicitly signaled (splitting cleanly via `reconcile_parties_strict_colocation`).
   - Phase 3 `travel_intent == "stay_behind"` and `physical_stance in ("restrained", "incapacitated")` ALWAYS veto prose recovery.
4. **Narrator Turns (`is_narrator_turn=True`)**:
   - Honor normalized `world_accompanying_char_ids` inside `_resolve_narrator_phase5` too (guarded by `prose_engaged_char_ids`, non-in-transit, non-`restrained`/`incapacitated` stance, and leader-anchored NPC-party propagation), plus automatic `_reroute_phase5_movement_plans` rerouting for moved non-party NPCs and `_finalize_phase5_event_delta` emission when non-party escorts move or parties split. When `accompanying_character_ids` is empty (default), Narrator behavior remains identical to existing tests (only co-located `"user"` party members move, returning `PartyEventDelta = None` when no party split occurs).
5. **Secondary Scope**:
   - Include deterministic `(id='...')` location name suffix sanitization (`FR-4`) in this feature package, and leave `backend/cybercantina.db` Turn 52 untouched.

### Goals
- **Zero Extra LLM Calls**: Solve Phase 3 bias and Phase 5 split-authority gaps within existing Phase 3 and Phase 5 calls (zero new LLM passes or prompt presets).
- **Preserve v0.21.0 Anti-Trailing Guarantee**: Stationary or unmentioned bystanders (bartenders, shopkeepers, passive onlookers) MUST remain behind in `start_location_id` unless they actively led, escorted, or moved with the player in prose.
- **Unify Leading / Escorting / Accompanying Semantics**: Support non-party solo NPCs, NPC-party leaders, and NPC-party followers who lead, guide, escort, or walk alongside the player into mapped neighbors or freshly improvised locations—including on `pre_turn.spatial_intent == "stay"` turns and `/narrate` turns.
- **Preserve Mode 2 Routine & Route Rerouting**: Relocated non-party NPCs with an active `movement_plan` (such as Zoe's daily schedule) must cleanly re-anchor and pause on scene (`paused_on_scene`) at `new_player_location_id` on both standard and Narrator turns.
- **Clean Improvised Location Names**: Deterministically strip leaked `(id='...')` / `[id=...]` suffixes from `entered_location_name`, `ImprovisedLocationSpec.name`, and `build_fallback_improvised_location`.

### Non-Goals
- **No Change to Player-Party Default-Follow Rules**: Members of `"user"`'s party continue traveling with `"user"` unless `travel_intent == "stay_behind"`.
- **No New `PostTurnStateDelta`, Frontend Turn-Type, or DB Schema Migrations**: `accompanying_character_ids` is strictly an internal Phase 5 `WorldPostTurnDelta` input (since `PostTurnStateDelta.party_event_delta.followed_player_ids` and `character_deltas[cid].location_transition` already persist the resolved outcome), requiring zero changes to `PostTurnStateDelta`, SQLite DDL, `.zcc` format, or `frontend/src/types/`.
- **No New Prompt Keys**: Reuse existing prompts (`clerk_post_turn_system`, `character_post_turn_system`, `clerk_improvise_location_system`).
- **No Retroactive DB Repair in Code**: Do not write one-off campaign data migrations into application code for existing `turn_7aa38511db` in `backend/cybercantina.db`.

---

## 3. Core Architecture & Functional Requirements

### FR-1: Phase 3 Leading/Escorting Framing, Schema Description & Heuristics
1. **Prompt Guidance (`backend/app/engine/parties/cognition_prompts.py`)**:
   - Update `_render_cognition_travel_guidance` for:
     - Solo non-party NPCs: clarify that `'follow_player'` covers **leading, guiding, escorting, or moving together** with `{player_label}` toward `'{dest_hint}'` (not only trailing behind), while `'default'` means remaining behind in this room.
     - NPC-only party leaders: clarify that `'follow_player'` also applies when leading, guiding, or walking together with `{player_label}` into `'{dest_hint}'`, while `'default'` keeps the group here.
     - NPC-only party followers: clarify that `'follow_player'` breaks toward `'{dest_hint}'` (including escorting/guiding `{player_label}` independently of the NPC leader).
2. **Schema Description (`backend/app/engine/choices.py`)**:
   - In `_append_party_cognition_schema_fields`, when `"follow_player"` is in `travel_intent_enum`, describe `travel_intent` explicitly: `'follow_player'` to move together with, lead, guide, or escort the player to the destination; `'default'` to stay in the current room (or stay with your NPC party when a follower; mention `'stay_behind'` if present in the enum).
3. **Synonym Coercion (`backend/app/schemas/character/runtime.py`)**:
   - Extend `CognitionBlock._coerce_travel_intent` so constrained/fallback strings containing `"follow"`, `"lead"`, `"guide"`, `"escort"`, `"accompany"`, or `"together"` coerce cleanly to `"follow_player"` (while `cognition/runner.py:663` continues enforcing `travel_intent_enum` membership so invalid roles like player-party members never accidentally adopt `"follow_player"`).
4. **Heuristic Travel Intent (`backend/app/engine/cognition/heuristics.py`)**:
   - Extend `_compute_heuristic_travel_intent` (reusing shared word-bounded matching `is_character_mentioned_word_bounded`) so when `"follow_player"` is allowed and the character is mentioned or addressed/whispered, phrases expressing the player following or asking the NPC to lead/guide (`"follow <name>"`, `"lead the way"`, `"show me to"`, `"take me to"`, `"guide me"`) resolve to `"follow_player"`.

### FR-2: Phase 5 World Clerk `accompanying_character_ids` & Character State Agent Alignment
1. **Shared Mention & Escort Helpers (`backend/app/engine/parties/lifecycle.py`, re-exported via `app.engine.parties`)**:
   - Add two pure, ReDoS-safe helpers in `lifecycle.py` (which `cognition`, `char_agent`, and `clerk` already depend on in `backend/tach.toml` without adding any new module edges):
     - `is_character_mentioned_word_bounded(character_name: str, text: str) -> bool`: matches whole-word `\b{re.escape(full_name_low)}\b` (avoiding raw substring false positives on 1–2 char names like `"V"` or `"Li"` in `"listening"`) or `\b{re.escape(first_tok)}\b` when `len(first_tok) >= 3`.
     - `is_character_escorting_in_text(character_name: str, user_message: str, raw_prose: str) -> bool`: detects explicit leading/guiding/escorting/walking-together cues associated with `character_name` (e.g., `"<Name> leads/guides/escorts/walks with you"`, `"follow <Name>"`, `"leading the way"` when `is_character_mentioned_word_bounded` holds).
2. **World Clerk Schema & Prompt (`backend/app/schemas/turn/post_turn_world.py`, `backend/app/prompts/defaults.py`, `backend/app/engine/clerk/stage0_dispatch.py`, `backend/app/engine/clerk/heuristics.py`)**:
   - Add `accompanying_character_ids: list[str] = Field(default_factory=list, ...)` on `WorldPostTurnDelta`, positioned **after `target_location_id` / `improvised_link` and before `notable_event_summary`** (preserving `entered_location_name < transition_type` and forcing destination classification before listing co-movers; automatically included in `build_primary_world_clerk_json_schema()`'s `required` list).
   - Add `@field_validator("accompanying_character_ids", mode="before")` on `WorldPostTurnDelta` coercing `None` → `[]`, comma-separated strings → `list[str]`, and stripping/dropping blank/`"none"`/`"null"`/`"n/a"` tokens with order-preserving deduplication.
   - Update `_build_world_clerk_prompts` in `stage0_dispatch.py` so `Present Characters/Persona` renders co-present NPCs with stable IDs alongside their names (e.g., `f"{c.name} (id='{c.id}')"`), matching `Valid Prop Holder IDs`.
   - Update `DEFAULT_CLERK_POST_TURN_SYSTEM` (`backend/app/prompts/defaults.py`) to document `accompanying_character_ids`: list exact IDs from `Present Characters/Persona` for co-present NPCs who explicitly moved together with, led, guided, or escorted the player into the destination when `transition_type != 'stay'`; emit `[]` when staying in place, traveling alone, or leaving bystanders behind (never include `"user"` / player). Preserve `"WorldPostTurnDelta"` required tag.
   - Update `heuristic_world_post_turn_delta` (`backend/app/engine/clerk/heuristics.py`) to populate `accompanying_character_ids` via `is_character_escorting_in_text` when `transition_type != "stay"` and `present_characters` are supplied.
3. **Character Agent Prompt & Schema (`backend/app/prompts/defaults.py`, `backend/app/schemas/turn/post_turn_deltas.py`, `backend/app/engine/char_agent/agent.py`)**:
   - Update `DEFAULT_CHARACTER_POST_TURN_SYSTEM` and `CharacterAgentDelta.location_transition` description so `'follow_player'` explicitly means: `{character_name} explicitly moved together with, led, guided, or escorted the player into the new location in the Narrative Prose` (and `'stay_here'` remains the default for bystanders or anyone shown staying behind). Preserve `"CharacterAgentDelta"` required tag.
   - Extend `CharacterAgentDelta._coerce_location_transition` to coerce `"lead"`, `"guide"`, `"escort"`, and `"together"` variants to `"follow_player"` before falling back to `"stay_here"`.
   - In `run_character_post_turn_agent` (`backend/app/engine/char_agent/agent.py`, preserving `code_budget_baseline.json` ratchets):
     - Label Phase 3's `- Travel Intent:` as `(pre-prose hint; actual Narrative Prose takes precedence)` and also render it when `char_cog.travel_intent == "follow_player"` even if `pre_turn.spatial_intent == "stay"`.
     - Label `- Player Spatial Intent:` as `(pre-turn hint; judge actual movement from Narrative Prose)` so the Character State Agent does not suppress an actual prose departure when Phase 1 predicted `"stay"`.
   - In `heuristic_character_agent_delta` (`agent.py`, staying within ratchets by calling `is_character_escorting_in_text`): include `"connect_existing"` alongside `"move_known"`/`"explore_new"`, and emit `"follow_player"` for non-party NPCs when `is_character_escorting_in_text` matches (even if `pre_turn.spatial_intent == "stay"` and `move_to_neighbor` did not match).

### FR-3: Phase 5 Prose-Grounded Reconciliation, Normalization & Narrator Escort Support
1. **Normalization & Engaged-Character Guardrail (`backend/app/engine/clerk/stage3_inventory_parties.py`)**:
   - Deterministically normalize raw `ctx.world_delta.accompanying_character_ids` against co-present `ctx.scene_characters` into `world_accompanying_char_ids: set[str]`:
     - Match exact `c.id` first, then case-insensitive full name, then unambiguous first name (skipping first-name fallback whenever `>= 2` co-present `scene_characters` share the same lowercase first name), ignoring `"user"`, `"player"`, `"none"`, or off-site/unknown IDs.
   - Compute `prose_engaged_char_ids: set[str]` for co-present `ctx.scene_characters` eligible for prose-grounded movement recovery:
     - Must **not** be in `ctx.fast_pathed_char_ids`, AND
     - Must either be `ctx.completed_turn.actor_id`, have a local whisper entry in `ctx.decomposed_msg.whispers_by_character_id`, or match `is_character_mentioned_word_bounded(c.name, combined_turn_text)` (`user_message` + `raw_prose`)—preventing substring false positives for 1–2 char names.
   - Pass both `world_accompanying_char_ids` and `prose_engaged_char_ids` into `resolve_phase5_spatial_and_parties(...)`.
2. **Phase 5 Spatial & Party Resolver (`backend/app/engine/parties/reconciliation.py`)**:
   - Extract `_apply_phase5_party_action` (~65 LOC) into `backend/app/engine/parties/lifecycle.py` so `reconciliation.py` stays well under the 800-LOC budget cap.
   - Add optional `world_accompanying_char_ids: set[str] | None = None` and `prose_engaged_char_ids: set[str] | None = None` parameters to `resolve_phase5_spatial_and_parties` (default `None` preserves direct unit-test compatibility).
   - Define `_should_prose_follow_player(state, cid) -> bool`: returns `True` iff:
     1. `state.player_moved` is `True`,
     2. `(cid in state.world_accompanying_char_ids or _delta_location_transition(state.char_deltas.get(cid))[0] == "follow_player")`,
     3. `_intent_for(state.cognitions, cid) != "stay_behind"`,
     4. `_effective_stance(state.char_deltas, state.prev_physical_stances, cid) not in ("restrained", "incapacitated")`, and
     5. `state.prose_engaged_char_ids is None or cid in state.prose_engaged_char_ids`.
   - **Standard Turns (`is_narrator_turn=False`) when `state.player_moved` is `True`**:
     - **Solo non-party NPCs**: move to `new_player_location_id` (and append to `followed_player_ids`) if `intent == "follow_player"` **or** `_should_prose_follow_player(state, cid)` is `True`; otherwise remain at `start_location_id` (and append to `stayed_behind_ids`).
     - **NPC-only party leaders**: move to `new_player_location_id` (and append to `followed_player_ids`) if `l_intent == "follow_player"` **or** `_should_prose_follow_player(state, lid)` is `True` (allowing co-located non-`stay_behind`, non-`in_transit`, non-`restrained`/`incapacitated` followers to travel with the leader).
     - **NPC-only party followers**: move to `new_player_location_id` (and append to `followed_player_ids`) if `intent == "follow_player"` **or** `_should_prose_follow_player(state, cid)` is `True` (splitting cleanly from stationary NPC party members via `reconcile_parties_strict_colocation`).
     - **Player-party members**: remain governed strictly by `intent != "stay_behind"`.
   - **Narrator Turns (`is_narrator_turn=True`) inside `_resolve_narrator_phase5`**:
     - Pass `prior_char_movement_plans` and `prior_parties` cleanly into `_resolve_narrator_phase5`.
     - Continue moving all co-located non-in-transit `"user"` party members automatically.
     - In addition, when `state.player_moved` and `state.world_accompanying_char_ids` is non-empty:
       - Resolve co-located non-in-transit NPC-party leaders passing `_should_prose_follow_player` to `new_player_location_id` (appending to `state.followed_player_ids` and moving their co-located non-`in_transit`, non-`restrained`/`incapacitated` followers along, matching Model 1).
       - Resolve co-located non-in-transit solo NPCs and individual NPC-party followers passing `_should_prose_follow_player` to `new_player_location_id` (appending to `state.followed_player_ids`).
     - Run `_reroute_phase5_movement_plans(...)` inside `_resolve_narrator_phase5` (replacing its partial `split_transfers`-only loop) so moved solo NPCs, moved NPC-only parties, and `split_transfers` all re-anchor cleanly (`paused_on_scene` at `new_player_location_id`).
     - Return `_finalize_phase5_event_delta(...)` when non-party escorts moved or party topology/locations changed, while preserving `None` when no escorts moved and no party mutated (100% parity with `test_parties.py:582-631`).
   - **Stage 4A & Stage 4B Synchronization**: `stage4_characters.py` (`_reconcile_narrator_characters` and `_prepare_single_char_snapshot`) preserves `ctx.resolved_end_locs[cid]` and syncs `c_delta.location_transition = "follow_player"`; `stage4_movement_gossip.py` merges `tick_char_plans` and `phase5_char_plans` cleanly.

### FR-4: Deterministic Sanitization of Leaked `(id='...')` Location Name Suffixes
1. **Sanitizer Helper (`backend/app/schemas/turn/post_turn_world.py`)**:
   - Add `strip_leaked_location_id_suffix(name: str) -> str` using bounded, ReDoS-safe pattern stripping to remove trailing `(id='...')`, `(id="...")`, `(id=...)`, or `[id=...]` annotations (e.g., `"Rose Garden — Northern Hedge Corridor (id='loc_4178d3f21e')"` → `"Rose Garden — Northern Hedge Corridor"`) while preserving legitimate parentheticals like `"(Room 14C)"`.
   - In `WorldPostTurnDelta._sanitize_entered_location_name`, strip leaked ID suffixes **before** applying `[:160]` truncation (returning `None` if empty after stripping).
   - In `ImprovisedLocationSpec`'s `@field_validator("name", mode="before")`, strip leaked ID suffixes and fall back to `"Uncharted Annex"` if empty after stripping.
   - In `spatial_improviser.py` (`build_fallback_improvised_location`), apply `strip_leaked_location_id_suffix(raw_name)` before interpolating `name` into `summary`, `description`, and `entry_direction_label`.
2. **Prompt Clarification (`backend/app/prompts/defaults.py`)**:
   - In `DEFAULT_CLERK_IMPROVISE_LOCATION_SYSTEM`, clarify that `name` must be a plain display title without any `(id='...')` suffix.

### FR-5: In-App Codex Game Mechanics Sync
- Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`effectOnPlay` in the `parties-co-location` topic) so the user-facing rule reflects that passive non-party bystanders stay behind while non-party NPCs who actively lead, guide, or accompany the player in the scene move together with them.
