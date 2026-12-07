---
feature: non-party-escort-movement-reconciliation
target_version: 0.89.0
document_type: plan
status: completed
last_updated: 2026-12-07
---

# Implementation Plan — Non-Party Escort & Leading NPC Movement Reconciliation

## Phased Implementation Checklist

### Phase 1 — Schemas & Location Name ID-Suffix Sanitization
- [x] Update `backend/app/schemas/turn/post_turn_world.py`:
  - [x] Add `accompanying_character_ids: list[str] = Field(default_factory=list, ...)` on `WorldPostTurnDelta`, positioned **after `target_location_id` / `improvised_link` and before `notable_event_summary`** (strictly internal to `WorldPostTurnDelta`—do **not** add to `PostTurnStateDelta` or `frontend/src/types/`; automatically included in `build_primary_world_clerk_json_schema()`'s `required` list).
  - [x] Add `@field_validator("accompanying_character_ids", mode="before")` coercing `None` → `[]`, splitting comma-separated strings, stripping/dropping blank/`"none"`/`"null"`/`"n/a"` tokens, and deduplicating while preserving order.
  - [x] Add ReDoS-safe `strip_leaked_location_id_suffix(name: str) -> str` stripping trailing `(id='...')` / `(id="...")` / `(id=...)` / `[id=...]` tokens while preserving legitimate parentheticals such as `(Room 14C)`.
  - [x] Wire `strip_leaked_location_id_suffix` into `@field_validator("entered_location_name", mode="before")` on `WorldPostTurnDelta` **before** `[:160]` truncation (returning `None` if empty after stripping) and into `@field_validator("name", mode="before")` on `ImprovisedLocationSpec` (falling back to `"Uncharted Annex"` if empty after stripping).
- [x] Update `backend/app/schemas/turn/post_turn_deltas.py`:
  - [x] Update `CharacterAgentDelta.location_transition` field description to explicitly include leading, guiding, or escorting the player in `'follow_player'`.
  - [x] Extend `CharacterAgentDelta._coerce_location_transition` to map `"lead"`, `"guide"`, `"escort"`, and `"together"` variants to `"follow_player"`.
- [x] Update `backend/app/schemas/character/runtime.py`:
  - [x] Extend `CognitionBlock._coerce_travel_intent` to map `"follow"`, `"lead"`, `"guide"`, `"escort"`, `"accompany"`, and `"together"` variants to `"follow_player"` (still constrained downstream by `travel_intent_enum` in `cognition/runner.py`).

### Phase 2 — Shared Parties Helpers & Phase 3 Cognition Alignment
- [x] Update `backend/app/engine/parties/lifecycle.py` and `backend/app/engine/parties/__init__.py`:
  - [x] Add ReDoS-safe `is_character_mentioned_word_bounded(character_name: str, text: str) -> bool` (word-bounded `\b...\b` for all full names + `\b...\b` for first tokens `>= 3` chars, preventing 1–2 char name substring false positives) and `is_character_escorting_in_text(character_name: str, user_message: str, raw_prose: str) -> bool`, re-exporting both from `app.engine.parties` (`tach.toml`-clean across `cognition`, `char_agent`, and `clerk`).
  - [x] Move `_apply_phase5_party_action` (~65 LOC) from `reconciliation.py` into `lifecycle.py` (imported back into `reconciliation.py`) so `reconciliation.py` stays comfortably under the 800-LOC cap.
- [x] Update `backend/app/engine/parties/cognition_prompts.py`:
  - [x] Update `_render_cognition_travel_guidance` for solo non-party NPCs, NPC-party leaders, and NPC-party followers so `travel_intent='follow_player'` explicitly includes **leading, guiding, escorting, or moving together** with the player into `dest_hint`, while `'default'` means staying put in the current room.
- [x] Update `backend/app/engine/choices.py`:
  - [x] Update `_append_party_cognition_schema_fields` when `"follow_player"` is present in `travel_intent_enum` with clear `'follow_player'` (move with / lead / guide / escort player) vs `'default'` guidance.
- [x] Update `backend/app/engine/cognition/heuristics.py`:
  - [x] Extend `_compute_heuristic_travel_intent` (using `is_character_mentioned_word_bounded`) to detect player-following-NPC / NPC-leading cues (`"follow <name>"`, `"lead the way"`, `"show me to"`, `"take me to"`, `"guide me"`) when the character is mentioned or addressed/whispered.

### Phase 3 — Phase 5 World Clerk, Character Agent, Spatial Improviser & Reconciliation
- [x] Update `backend/app/prompts/defaults.py`:
  - [x] Update `DEFAULT_CLERK_POST_TURN_SYSTEM` to document `accompanying_character_ids` (exact co-present NPC IDs from `Present Characters/Persona` who moved with, led, guided, or escorted the player when `transition_type != 'stay'`; `[]` otherwise; never `"user"`), preserving `"WorldPostTurnDelta"`.
  - [x] Clarify `DEFAULT_CHARACTER_POST_TURN_SYSTEM` (`location_transition='follow_player'` covers moving with, leading, guiding, or escorting the player in the Narrative Prose; `'stay_here'` applies to bystanders or characters remaining behind), preserving `"CharacterAgentDelta"`.
  - [x] Clarify `DEFAULT_CLERK_IMPROVISE_LOCATION_SYSTEM` so `name` omits any `(id='...')` suffix.
- [x] Update `backend/app/engine/clerk/spatial_improviser.py`:
  - [x] In `build_fallback_improvised_location`, call `strip_leaked_location_id_suffix(raw_name)` before interpolating `name` into `summary`, `description`, and `entry_direction_label`.
- [x] Update `backend/app/engine/clerk/stage0_dispatch.py` and `backend/app/engine/clerk/heuristics.py`:
  - [x] In `_build_world_clerk_prompts` (`stage0_dispatch.py`), render co-present NPCs in `Present Characters/Persona` with stable IDs (`f"{c.name} (id='{c.id}')"`).
  - [x] In `heuristic_world_post_turn_delta` (`clerk/heuristics.py`), populate `accompanying_character_ids` via `is_character_escorting_in_text` when `transition_type != "stay"` and `present_characters` are supplied.
- [x] Update `backend/app/engine/char_agent/agent.py` (keeping strictly at or below `code_budget_baseline.json` ratchets: `847` file LOC, `369` `heuristic_character_agent_delta`, `263` `run_character_post_turn_agent`):
  - [x] Mark `- Travel Intent:` (also shown if `travel_intent == "follow_player"` on `stay` turns) and `- Player Spatial Intent:` as non-binding pre-prose hints overridden by Narrative Prose.
  - [x] Update `heuristic_character_agent_delta` to include `"connect_existing"` alongside `"move_known"`/`"explore_new"`, and emit `location_transition="follow_player"` for non-party NPCs when `is_character_escorting_in_text` matches (even if `pre_turn.spatial_intent == "stay"` and `move_to_neighbor` did not match).
- [x] Update `backend/app/engine/clerk/stage3_inventory_parties.py`:
  - [x] Normalize raw `ctx.world_delta.accompanying_character_ids` against `ctx.scene_characters` (exact `id` first, then case-insensitive full name, then unambiguous first-name match skipping duplicate first names across co-present NPCs, ignoring `"user"`/`"player"` and non-present IDs) into `world_accompanying_char_ids`.
  - [x] Compute `prose_engaged_char_ids` for non-fast-pathed `ctx.scene_characters` who are `actor_id`, locally whispered in `ctx.decomposed_msg`, or matched by `is_character_mentioned_word_bounded(c.name, combined_turn_text)`.
  - [x] Pass `world_accompanying_char_ids` and `prose_engaged_char_ids` into `resolve_phase5_spatial_and_parties`.
- [x] Update `backend/app/engine/parties/reconciliation.py` (staying strictly `<= 800` LOC after extracting `_apply_phase5_party_action` to `lifecycle.py`):
  - [x] Add optional `world_accompanying_char_ids: set[str] | None = None` and `prose_engaged_char_ids: set[str] | None = None` parameters to `resolve_phase5_spatial_and_parties` and `_Phase5ResolutionState`.
  - [x] Add `_should_prose_follow_player(state, cid)` enforcing `state.player_moved`, `(cid in state.world_accompanying_char_ids or c_trans == "follow_player")`, `intent != "stay_behind"`, `_effective_stance not in ("restrained", "incapacitated")`, and `state.prose_engaged_char_ids is None or cid in state.prose_engaged_char_ids`.
  - [x] Use `_should_prose_follow_player` on standard turns for solo non-party NPCs, NPC-party leaders (bringing co-located non-`stay_behind`, non-`in_transit`, non-`restrained`/`incapacitated` followers), and NPC-party followers (splitting cleanly), preserving player-party behavior.
  - [x] Update `_resolve_narrator_phase5` (accepting `prior_char_movement_plans` and `prior_parties`): when `state.player_moved` and `state.world_accompanying_char_ids` is non-empty, move engaged non-in-transit non-restrained NPC-party leaders (bringing eligible followers), solo NPCs, and individual NPC-party followers to `new_player_location_id` (recording in `state.followed_player_ids`), replace the `split_transfers`-only loop with `_reroute_phase5_movement_plans(...)` so moved non-party NPCs' routines re-anchor cleanly (`paused_on_scene`), and return `_finalize_phase5_event_delta(...)` when non-party escorts moved or party state mutated (preserving `None` when no escorts moved and no party mutated).

### Phase 4 — In-App Codex Game Mechanics Sync
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts`:
  - [x] Refine the `parties-co-location` `effectOnPlay` entry to note that passive non-party bystanders stay behind while non-party NPCs who actively lead, guide, or accompany the player move together with them.

### Phase 5 — Automated Tests & Verification
- [x] Add `backend/tests/test_non_party_escort_movement.py` covering:
  1. **Turn 52 Worst-Case Reproduction (World Clerk `accompanying_character_ids` Alone + `improvise_new` + Mode 2 Routine)**: Non-party solo NPC leading the player into a freshly improvised room where Phase 3 emitted `travel_intent="default"` AND Character Agent emitted `location_transition="stay_here"` (granular boundary disagreement), while World Clerk emitted `accompanying_character_ids=[zoe.id]`: moves Zoe to the improvised `new_player_location_id`, records `followed_player_ids=[zoe.id]` (empty `stayed_behind_ids`), persists `c_delta.location_transition="follow_player"`, and re-anchors her Mode 2 routine cleanly with `status="paused_on_scene"` along the new edge (not `"blocked"`).
  2. **Character Agent `location_transition="follow_player"` Alone**: When World Clerk omits `accompanying_character_ids=[]` yet Character Agent emits `follow_player` for an engaged guide, Phase 5 still moves the guide cleanly (including `heuristic_character_agent_delta` on `"connect_existing"` and `"stay"` turns).
  3. **Name-to-ID Normalization & Ambiguous First-Name Guard on `accompanying_character_ids`**: Entries like `"Zoe Ashworth"`, `"Zoe"`, comma-strings, `"user"`, or off-site NPC IDs normalize cleanly; when two co-present NPCs share a first name (`"Zoe Ashworth"` and `"Zoe Reed"`), ambiguous `"Zoe"` does not match either while full name or exact `id` resolves unambiguously.
  4. **Bystander Anti-Trailing Guardrail & Short-Name Word-Boundary Check**: Co-present unmentioned bystanders (including a 2-character name like `"Li"` when prose contains `"listening"`) remain at `start_location_id` even if BOTH World Clerk `accompanying_character_ids` and Character Agent `location_transition="follow_player"` erroneously include them, while an engaged escort in the same room moves.
  5. **Suppression Rules (`stay_behind`, `restrained`, `incapacitated`)**: Neither World Clerk `accompanying_character_ids` nor Character Agent `location_transition="follow_player"` ever overrides Phase 3 `travel_intent="stay_behind"` or restrained/incapacitated stances.
  6. **`pre_turn.spatial_intent == "stay"` Recovery**: When Phase 1 predicts `"stay"` (omitting `travel_intent` from Phase 3) yet Phase 4 prose + World Clerk move to a new room with an engaged escort signaled by World Clerk or Character Agent, Phase 5 moves the escort cleanly.
  7. **NPC-Party Leader & Follower Prose Recovery**: Engaged NPC-party leader signaled by World Clerk or Character Agent moves with non-`stay_behind` / non-restrained followers; an engaged NPC-party follower signaled individually splits off to join the player while the rest of the NPC party remains at `start_location_id`.
  8. **Narrator Turn (`is_narrator_turn=True`) Escort Support, Routine Rerouting & Parity**: Narrator turn with `accompanying_character_ids=[zoe.id]` moves Zoe alongside any player-party members, reroutes Zoe's Mode 2 routine to `paused_on_scene` at `new_player_location_id`, emits `followed_player_ids`, and leaves unmentioned non-party NPCs behind (and respects restrained follower veto in NPC parties); Narrator turn with `accompanying_character_ids=[]` preserves player-party-only behavior (`PartyEventDelta is None`).
  9. **Phase 3 Framing & Heuristics**: `resolve_character_travel_intent_enum`, `_render_cognition_travel_guidance`, `build_undirected_cognition_schema`, `_coerce_travel_intent`, `_coerce_location_transition`, and `_compute_heuristic_travel_intent` cover leading/guiding/escorting phrasing cleanly.
  10. **Location Name ID-Suffix Sanitization & Schema `required` Check**: `strip_leaked_location_id_suffix` strips `(id='loc_4178d3f21e')`, `(id="loc_123")`, and `[id=loc_123]`, strips suffixes *before* `[:160]` truncation on >160-char names, handles ID-only inputs (`None` on `entered_location_name`, `"Uncharted Annex"` on `ImprovisedLocationSpec` and `build_fallback_improvised_location`), preserves `"Student Council Office (Room 14C)"`, and `build_primary_world_clerk_json_schema()` includes `accompanying_character_ids` in `required`.
- [x] Check if `docs/architecture/` needs regeneration (run `--check` to verify).

---

## Planned Wiki Updates (Deferred to Merge Time in `../cybercantina-wiki`)

Per repository worktree protocol, do **not** edit `../cybercantina-wiki` inside the feature branch. Apply and commit these updates when merging to `main`:

1. **`Playing-Directing-and-Mechanics.md`**:
   - Clarify in the Parties & Traveling section that while passive non-party bystanders stay behind in their room, non-party NPCs who actively lead, guide, or walk alongside you in the scene (including on `/narrate` turns) travel with you without requiring formal `/party` membership.
2. **`Architecture-Turn-Pipeline.md`**:
   - Update Phase 3 (`travel_intent` leading/escorting framing) and Phase 5 (`WorldPostTurnDelta.accompanying_character_ids` + `CharacterAgentDelta.location_transition` union in `resolve_phase5_spatial_and_parties` with `prose_engaged_char_ids` anti-trailing guardrails, Narrator escort support, and `(id='...')` improvised location name sanitization).

---

## Verification Matrix

Run inside `.worktrees/non-party-escort-movement-reconciliation/` before handoff:
- [x] `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
- [x] `backend/.venv/bin/pytest backend/tests`
- [x] `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
- [x] `npm --prefix frontend run mechanics:check`
- [x] `npm --prefix frontend run arch:check`
- [x] `npm --prefix frontend run css:audit`
- [x] `npm --prefix frontend run build`
- [x] `npm --prefix frontend test`
- [x] `backend/.venv/bin/python scripts/check_code_budgets.py --check`
- [x] `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
