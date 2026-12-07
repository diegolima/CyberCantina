---
feature: non-party-escort-movement-reconciliation
target_version: 0.89.0
document_type: review
status: completed
last_updated: 2026-12-07
---

# Architectural Review — Non-Party Escort & Leading NPC Movement Reconciliation

## 1. Edge Cases, Traps & Mitigations

### Trap 1: Parallel World Clerk vs. Character Agent Spatial Boundary Disagreement
- **Risk**: In `parallel` Phase 5 dispatch (`stage0_dispatch.py`), `_compute_world_delta` (World Clerk) and `_run_single_char_agent` (Character State Agent) execute concurrently. When characters walk into a freshly improvised sub-area of a larger place (e.g., walking from `The Rose Garden` into `"Rose Garden — Northern Hedge Corridor"` on Turn 52), the World Clerk may decide a new `LocationNode` boundary was crossed (`improvise_new`), while the Character Agent assumes both characters are still inside `The Rose Garden` and emits `location_transition="stay_here"`. Relying solely on `CharacterAgentDelta` would still strand the guide whenever the two parallel agents disagree on room granularity.
- **Mitigation**:
  - Add `accompanying_character_ids` directly onto `WorldPostTurnDelta` (ordered after `target_location_id` / `improvised_link` and before `notable_event_summary` so autoregressive generation commits the destination first while preserving `entered_location_name < transition_type`) so the **same** LLM call that decides a spatial boundary was crossed also names which co-present NPC(s) crossed that boundary with the player.
  - Render co-present NPCs with their stable IDs (`Name (id='char_...')`) in `world_user_prompt` (`Present Characters/Persona`) and take the **union** of World Clerk `world_accompanying_char_ids` and Character Agent `location_transition == "follow_player"` in `reconciliation.py`.

### Trap 2: Local LLM Emitting Names, Ambiguous First Names, Comma Strings, or `"user"` in `accompanying_character_ids`
- **Risk**: Small local GGUF models (12B–16B) occasionally emit display names (e.g., `"Zoe Ashworth"` or `"Zoe"`), comma-delimited strings, `"player"` / `"user"`, or unknown/off-site IDs inside `accompanying_character_ids`. Furthermore, if two co-present characters share a first name (e.g., `"Zoe Ashworth"` and `"Zoe Reed"`), naive first-name matching would resolve `"Zoe"` to the wrong character or both.
- **Mitigation**:
  - Add a `@field_validator("accompanying_character_ids", mode="before")` on `WorldPostTurnDelta` coercing `None` → `[]`, splitting comma-separated strings, and dropping blank/`"none"`/`"null"`/`"n/a"` entries with order-preserving deduplication.
  - In `stage3_inventory_parties.py`, deterministically normalize each entry against `ctx.scene_characters`: exact `c.id` match first, then case-insensitive full name, then unambiguous first name (skipping first-name fallback whenever `>= 2` co-present `scene_characters` share that lowercase first name), discarding `"user"` / `"player"` and any ID not in `ctx.scene_characters`.

### Trap 3: Bystander Trailing Regression & Short-Name Substring False Positives
- **Risk**:
  1. In `v0.21.0` (`docs/features/0.21.0-parties/FRD.md`), strict Phase 3 gating was introduced because local 12B–16B Character State Agents previously defaulted to `follow_player` on stationary bystanders (bartenders, shopkeepers) when the player walked out of a room. Because `should_fast_path_passive_bystander` (`backend/app/engine/clerk/context.py:117`) returns `False` when `player_moved_location` is `True`, silent bystanders still run `run_character_post_turn_agent`, and either the World Clerk or Character Agent could hallucinate an unmentioned bystander into `accompanying_character_ids` or `follow_player`.
  2. Naive `char_name.lower() in text.lower()` substring matching in `prose_engaged_char_ids` would falsely match 1–2 character names like `"Li"` inside `"listening"` or `"V"` inside `"move"`.
- **Mitigation**:
  1. Stage 3 computes `prose_engaged_char_ids` using `is_character_mentioned_word_bounded(c.name, combined_turn_text)` (`\b...\b` for ALL full names regardless of length, plus `\b...\b` for first tokens of length `>= 3`), alongside `actor_id` and local whispers in `ctx.decomposed_msg`, excluding any `ctx.fast_pathed_char_ids`. Unmentioned bystanders are rejected from **both** `world_accompanying_char_ids` and `CharacterAgentDelta` recovery in `reconciliation.py`.
  2. `DEFAULT_CLERK_POST_TURN_SYSTEM` and `DEFAULT_CHARACTER_POST_TURN_SYSTEM` explicitly instruct omitting bystanders when the player departs alone or only with specific guides.
  3. Phase 3 `<movement_resolution>` continues listing non-following bystanders under `Staying Behind in <Origin>`.

### Trap 4: Overriding `stay_behind` / `restrained` / `incapacitated` & Direct-Caller Compatibility
- **Risk**:
  1. Either the World Clerk or a Character State Agent could misread prose and include an NPC-party follower who deliberately chose `travel_intent="stay_behind"`, or an NPC whose physical stance is `"restrained"` or `"incapacitated"`.
  2. Six backend test suites call `resolve_phase5_spatial_and_parties` directly without `world_accompanying_char_ids` or `prose_engaged_char_ids`, and existing `test_physical_stance.py:488-534` Turn 3 has non-party `Kira` return `location_transition="follow_player"` (expecting her `"leaning"` physical stance after moving to `alley_loc`).
- **Mitigation**:
  - `_should_prose_follow_player(state, cid)` explicitly vetoes movement whenever `intent == "stay_behind"` or `_effective_stance(state.char_deltas, state.prev_physical_stances, cid) in ("restrained", "incapacitated")`.
  - Keep `world_accompanying_char_ids: set[str] | None = None` and `prose_engaged_char_ids: set[str] | None = None` optional on `resolve_phase5_spatial_and_parties`. Existing `test_parties.py` calls with default `CharacterAgentDelta()` (`stay_here`) behave identically; `test_physical_stance.py` Turn 3 now genuinely relocates `Kira` to `alley_loc` while preserving her `"leaning"` physical stance assertion.

### Trap 5: Narrator Turns (`is_narrator_turn=True`), Follower Guards, Mode 2 Rerouting & `PartyEventDelta` Parity
- **Risk**:
  1. In current `reconciliation.py:122-161` (`_resolve_narrator_phase5`), `_resolve_narrator_phase5` does **not** accept `prior_char_movement_plans`, only reroutes `split_transfers` (never solo NPCs or NPC-only parties), and unconditionally returns `None` for `PartyEventDelta`.
  2. When moving an NPC-party leader on a Narrator turn via `world_accompanying_char_ids`, followers who are `in_transit` or `restrained`/`incapacitated` must not be dragged along.
  3. Existing `test_phase5_party_enforcement_and_narrator_alignment` (`test_parties.py:582-631`) asserts that a Narrator turn with `WorldPostTurnDelta(transition_type="move_existing", ...)` (default `accompanying_character_ids=[]`) moves ONLY player-party `Kira` and leaves non-party `Nyx` at `loc_a`.
- **Mitigation**:
  - Pass `prior_char_movement_plans` and `prior_parties` into `_resolve_narrator_phase5`.
  - When `state.player_moved` and `state.world_accompanying_char_ids` is non-empty, move engaged non-in-transit non-restrained NPC-party leaders (bringing co-located non-`in_transit`, non-`restrained`/`incapacitated` followers along), engaged solo NPCs, and engaged individual NPC-party followers, appending moved companions to `state.followed_player_ids`.
  - Replace `_resolve_narrator_phase5`'s partial `split_transfers` loop with `_reroute_phase5_movement_plans(...)` so moved solo NPCs, moved NPC-only parties, and `split_transfers` all re-anchor cleanly (`paused_on_scene` at `new_player_location_id`).
  - Return `_finalize_phase5_event_delta(...)` when non-party escorts moved or party membership/locations changed, while preserving `None` when no escorts moved and no party mutated (100% parity with `test_parties.py:582-631`).

### Trap 6: `pre_turn.spatial_intent == "stay"` Unexpected Travel & Offline Heuristic Coverage
- **Risk**:
  1. When Phase 1 misclassifies a movement turn as `spatial_intent == "stay"`, Phase 3 omits `travel_intent` (`travel_intent_enum = None`, forcing `"default"`), `ctx.player_moved_intent` is `False`, and `run_character_post_turn_agent` prints `- Player Spatial Intent: stay`.
  2. Offline `heuristic_character_agent_delta` (`char_agent/agent.py:514`) only checks `pre_turn.spatial_intent in ("move_known", "explore_new")`, missing `"connect_existing"` and missing prose-escort cues on `"stay"` turns.
  3. Existing tests monkeypatching `llm_client.complete_structured` construct `WorldPostTurnDelta(...)` without passing `accompanying_character_ids`.
- **Mitigation**:
  - Keep `accompanying_character_ids: list[str] = Field(default_factory=list)` with a safe default for Python callers while `WorldPostTurnDelta`'s `json_schema_extra` adds it to `required` in `build_primary_world_clerk_json_schema()`.
  - Update `heuristic_character_agent_delta` to handle `"connect_existing"` and delegate escort detection to shared `is_character_escorting_in_text(...)` (including when `pre_turn.spatial_intent == "stay"` and `move_to_neighbor` did not match), and update `heuristic_world_post_turn_delta` to populate `accompanying_character_ids` via the same shared helper.

### Trap 7: Mode 2 Routine Rerouting After `improvise_new` & Stage 4 Synchronization
- **Risk**: On turns like Turn 52, Zoe holds an active Mode 2 `movement_plan` (`status="dwelling"` at `loc_0683edff7a`) AND `new_player_location_id` (`loc_4b1b0bb5de`) was freshly created in Stage 1 (`stage1_spatial.resolve_spatial_transition`).
- **Verification & Mitigation**:
  - Verified that `ctx.world_rec` is loaded via `ctx.repo.get_world(...)` in `stage2_clock_reveals_props.py:85-88` (`_resolve_first_visits`, with `stage3_inventory_parties.py:72-78` as a fallback) *after* Stage 1 commits `add_improvised_location`, so `valid_location_ids` and `world_rec.edges` already include the newly improvised room and bidirectional return edge.
  - `_reroute_phase5_movement_plans` calls `reroute_movement_plan_after_relocation(..., player_location_id=state.new_player_location_id)`, re-anchoring Zoe's routine cleanly with `status="paused_on_scene"`.
  - `stage4_characters.py:119-122` sees `char_loc_id == ctx.new_location_id` and syncs `c_delta.location_transition = "follow_player"` onto the persisted delta.

### Trap 8: Code-Size Budgets, Ratchets & `tach.toml` Layer Boundaries
- **Risk**:
  1. `scripts/check_code_budgets.py --check` enforces `file_loc <= 800`, `python_function_loc <= 150`, and strict ratchets in `scripts/code_budget_baseline.json`:
     - `backend/app/engine/parties/reconciliation.py` is currently **777 LOC** (only **23 lines** below the 800-LOC cap; adding ~45–55 lines for prose recovery + Narrator rerouting would exceed 800 LOC).
     - `backend/app/engine/char_agent/agent.py` is ratcheted in `scripts/code_budget_baseline.json` at **847 LOC**, with `heuristic_character_agent_delta` ratcheted at **369 LOC** and `run_character_post_turn_agent` ratcheted at **263 LOC**. Expanding `agent.py` or either function by even 1 line will fail `check_code_budgets.py --check`.
  2. `backend/tach.toml` forbids `app.engine.clerk` from importing `app.engine.char_agent` directly (`app.engine.clerk` only depends on `app.engine.character_agent` and `app.engine.parties`).
- **Mitigation**:
  - **Concrete extraction from `reconciliation.py`**: Move `_apply_phase5_party_action` (~65 LOC, lines 164–230, which already depends solely on `lifecycle.py` helpers and plain scalars/collections) from `reconciliation.py` into `backend/app/engine/parties/lifecycle.py` (602 → ~667 LOC, zero new `tach.toml` edges), bringing `reconciliation.py` down to ~712 LOC before adding the new logic so it finishes well below `800` LOC.
  - **Shared helpers in `parties/lifecycle.py`**: Place `is_character_mentioned_word_bounded` and `is_character_escorting_in_text` in `backend/app/engine/parties/lifecycle.py` (re-exported from `app.engine.parties`), which `cognition`, `char_agent`, and `clerk` ALL already depend on in `backend/tach.toml` (zero `tach.toml` changes needed).
  - **Ratchet safety in `char_agent/agent.py`**: Delegate to `is_character_escorting_in_text` from `app.engine.parties` so `agent.py` remains `<= 847` LOC, `heuristic_character_agent_delta <= 369` LOC, and `run_character_post_turn_agent <= 263` LOC.

### Trap 9: ReDoS Safety, Sanitization Truncation Order, Fallback Leakage & `PROMPTS_METADATA`
- **Risk**:
  1. A naive regex to strip `(id='...')` from location names (e.g., `\s*\(id\s*=.*\)`) could trigger CodeQL `py/polynomial-redos` or strip legitimate parentheticals like `"(Room 14C)"`.
  2. In `WorldPostTurnDelta._sanitize_entered_location_name` (`post_turn_world.py:419`), `[:160]` truncation happens at the end—if applied *before* stripping `(id='...')`, or if an ID-only string like `"(id='loc_123')"` strips to `""` without returning `None`/`"Uncharted Annex"`, invalid empty names could leak through.
  3. `spatial_improviser.py:219` (`build_fallback_improvised_location`) interpolates `name` into `summary`, `description`, and `entry_direction_label` *before* constructing `ImprovisedLocationSpec`.
  4. Editing `DEFAULT_CLERK_POST_TURN_SYSTEM` or `DEFAULT_CHARACTER_POST_TURN_SYSTEM` must preserve `PROMPTS_METADATA` `required_tags`.
- **Mitigation**:
  - Implement `strip_leaked_location_id_suffix` with bounded, non-overlapping character classes targeting strictly trailing `id=...` annotations (preserving `(Room 14C)`), invoke it **before** `[:160]` truncation in `WorldPostTurnDelta._sanitize_entered_location_name` (returning `None` if empty), fall back to `"Uncharted Annex"` in `ImprovisedLocationSpec` when empty after stripping, and call `strip_leaked_location_id_suffix` inside `build_fallback_improvised_location` before interpolating `name`.
  - Preserve `WorldPostTurnDelta` in `DEFAULT_CLERK_POST_TURN_SYSTEM` and `CharacterAgentDelta` in `DEFAULT_CHARACTER_POST_TURN_SYSTEM`, and verify with `pytest backend/tests/test_prompts_and_presets.py`.
