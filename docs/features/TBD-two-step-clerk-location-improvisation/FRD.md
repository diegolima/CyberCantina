---
feature: two-step-clerk-location-improvisation
target_version: TBD
document_type: frd
status: under_review
last_updated: 2026-12-04
---

# Feature Requirements Document — Two-Step Clerk Spatial Improvisation

## 1. Problem Statement & Empirical Baseline

During gameplay, CyberCantina's Phase 4 narrative prose frequently describes characters walking into unmapped rooms or spaces. However, the Phase 5 Global Post-Turn World Clerk routinely snaps these transitions onto an existing mapped exit (`transition_type="move_existing"`) instead of creating a new node (`transition_type="improvise_new"`).

### Empirical Trace (*Adventures in VN Sceneary*, `camp_993bd082f6`, `depth_index=38`)
Observed in `turn_bd0146110f` and regenerated `turn_c95dfc112a` (running `TheDrummer_Rocinante-XL-16B-v1` Q5_K_M on Ollama across all phases):
- **Starting Location**: `The Great Hall` (`loc_e2fcd4f3c4`).
- **Adjacent Exits**: Includes `Headmistress’s Office` (`loc_a382a0aee7`) via passage label `to the administration wing` (`NW`, `30m`). There is no `Student Council Office` node on the map.
- **User Message**: Asked Zoe Ashworth to show Jake the *student's council office*.
- **Phase 4 Prose**: Properly navigated to and unlocked **`STUDENT COUNCIL OFFICE — MEMBERS ONLY`** / **`Room 14C — Student Council Office`** in the Administrative Wing.
- **Phase 1 (`PreTurnAnalysis`)**: Classified both attempts as `spatial_intent: "move_known"` (`target_location_hint` referencing `"Student Council Office"` / `"administration wing"`).
- **Phase 5 World Clerk (`WorldPostTurnDelta`, `turn_c95dfc112a`)**: Emitted `transition_type: "move_existing"`, `target_location_id: "loc_a382a0aee7"` (`Headmistress’s Office`), `improvised_location: null`, **while simultaneously writing in `notable_event_summary`**: *"Zoe Ashworth led Jake to the Student Council Office in the Administrative Wing, unlocking Room 14C and inviting him inside."*

### Three Root Causes
1. **Corridor-Label Proxy Trap (Phase 1 & Phase 5 Prompts)**: Because the exit to `Headmistress’s Office` carries the corridor label `via to the administration wing`, both Phase 1 and Phase 5 treated `Headmistress’s Office` as a catch-all bucket for any room located in the administration wing. Meanwhile, `DEFAULT_CLERK_POST_TURN_SYSTEM` warns against using `improvise_new` for listed locations without a symmetric warning against force-fitting distinct unlisted rooms onto existing exits.
2. **Dropped Phase 1 → Phase 5 Spatial Cue**: `prepare_clerk_context` / `_build_world_clerk_prompts` (`backend/app/engine/clerk/stage0_dispatch.py`) never surfaces `pre_turn.spatial_intent` or `pre_turn.target_location_hint` to the LLM World Clerk (even though Phase 4 and offline heuristics already receive them).
3. **Autoregressive Field-Order Lock-In & 11-Field Schema Cliff**:
   - In `WorldPostTurnDelta` (`backend/app/schemas/turn/post_turn_world.py`), `transition_type` and `target_location_id` precede `notable_event_summary`. The model locks onto `move_existing` → `loc_a382a0aee7` before articulating *"Student Council Office (Room 14C)"*.
   - Choosing `move_existing` requires 1 short scalar (`target_location_id`), whereas choosing `improvise_new` forces the Clerk (inside a single call already handling clock math, flags, secrets, props, major events, and stance) to synthesize an **11-field required nested `ImprovisedLocationSpec`**. Local and fast Clerk models strongly bias toward the lower-effort branch.

---

## 2. Goals & Non-Goals

### Goals
- **Toolless & Model-Agnostic**: Fix spatial improvisation reliability across **all** models (local 12B–16B RP GGUFs, Ollama, OpenAI-compatible, WebGPU/Relay, and frontier cloud models) without requiring native tool calling.
- **Zero Extra Cost on ~95% of Turns**: Non-improvising, non-mismatching turns execute the exact same single Phase 5 World Clerk LLM call as today.
- **Single-Authority Phase 5 Mutation**: Preserve `stage1_spatial.resolve_spatial_transition(ctx)` as the sole spatial resolution/commit authority (duplicate-name guard, hidden-secret-edge guard, travel-cue calibration, branch-safe `created_at_turn_id`, and clock calculation).
- **Prompt Preset Visibility & Graceful Resilience**: Expose the secondary micro-call prompt in Prompt Presets and guarantee Phase 5 never crashes due to secondary micro-call errors/timeouts.

### Non-Goals
- **No Phase 4 Prose Tool Calling**: Do not attach `create_location` tools during Phase 4 streaming (preserves streaming TTFT, 4-zone KV-cache economy, RP prose voice, and non-tool model parity).
- **No Phase 4 Prompt Changes**: Leave `DEFAULT_ACTOR_ZONE1_SYSTEM`, `DEFAULT_NARRATOR_ZONE1_SYSTEM`, and Phase 4 streaming unchanged.
- **No Topology Placement Redesign**: Keep `add_improvised_location`'s existing container inheritance (inherit `active_location.container_id`, or climb 1 container level when `is_exterior=True` from a portal) and direct bidirectional edge to `active_location`.
- **No New Chat, Map, or Campaign-Setting UI Controls**: Beyond exposing the new prompt key in Prompt Presets and recording Phase 5 telemetry, add no new UI toggles or notices.
- **No `PostTurnStateDelta` or Frontend Turn-Schema Changes**: `entered_location_name` is an internal Phase 5 classification field on `WorldPostTurnDelta` only; do not add it to `PostTurnStateDelta` or `frontend/src/types/`.

---

## 3. Core Architecture — Two-Step Phase 5 World Clerk

### 3.1 Step 1: Lightweight Primary Classification (`WorldPostTurnDelta`)
- Add `entered_location_name: str | None = Field(default=None, ...)` to `WorldPostTurnDelta` (`backend/app/schemas/turn/post_turn_world.py`) positioned **immediately before** `transition_type`:
  - Represents the exact named room or bounded space the active scene moved into or arrived at the threshold of by the end of the turn (e.g., `"Student Council Office (Room 14C)"` or `"The Great Hall"`), or `null` when remaining in place (`stay`) or merely talking about a place.
  - Positioning this field before `transition_type` forces autoregressive models to name the actual destination in prose terms before committing to `stay` / `move_existing` / `connect_existing` / `improvise_new`.
- Keep `improvised_location: ImprovisedLocationSpec | None = None` on `WorldPostTurnDelta` for full backwards compatibility with persisted turns, unit tests, monkeypatched `complete_structured` stubs, and offline heuristics.
- Add `build_primary_world_clerk_json_schema() -> dict[str, Any]` so the primary `_compute_world_delta` `complete_structured` call passes a JSON schema that **omits `improvised_location`** from `properties` and `required` (and prunes orphaned `$defs` entries such as `ImprovisedLocationSpec`), eliminating the 11-field schema-effort cliff during Step 1.

### 3.2 Step 2A: Conditional Hydration Micro-Call (`transition_type == "improvise_new"`)
- Evaluates whenever Step 1 returns `transition_type == "improvise_new"` and `world_delta.improvised_location is None`:
  1. **Exact-Match Coercion Before Hydration** (critical because `stage1_spatial._apply_duplicate_name_guard` returns early when `improvised_location is None`): If `entered_location_name` is non-empty and `normalize_location_name_key(entered_location_name)` matches:
     - `ctx.active_location.name` → coerce `transition_type = "stay"`, `target_location_id = None`, `improvised_location = None` (skip Mode A LLM call);
     - a neighbor in `ctx.neighbors` → coerce `transition_type = "move_existing"`, `target_location_id = matched_nb.destination.id`, `improvised_location = None` (skip Mode A LLM call);
     - a candidate in `ctx.candidate_known_locations` → apply the same retrace vs. shortcut rule as `stage1_spatial._apply_duplicate_name_guard` (`move_existing` when retrace phrasing matches and `cand.shortest_path is not None`, otherwise `connect_existing` with `target_location_id = cand.location.id` and `improvised_link = None` so `stage1_spatial.py` calibrates the link and enforces `has_hidden_secret_direct_edge`) and skip Mode A LLM call.
  2. **Hydration Micro-Call**: Otherwise, fire a focused Clerk-profile structured completion returning `ImprovisedLocationSpec` (all 11 fields explicitly `required` in JSON Schema) using the `clerk_improvise_location_system` prompt and turn context (`active_location`, `entered_location_name`, `pre_turn` spatial hint, extracted travel cues, user message, and Phase 4 prose).
  3. Store the resulting `ImprovisedLocationSpec` on `world_delta.improvised_location` before `stage1_spatial.resolve_spatial_transition(ctx)` runs.

### 3.3 Step 2B: Mismatch-Triggered Disambiguation Micro-Call
- Evaluates whenever Step 1 returns `transition_type in ("move_existing", "connect_existing")` with a non-empty `entered_location_name`:
  1. **Resolution & Exact-Match Fast Paths (0 extra LLM calls)**:
     - Resolve `target_loc` from `ctx.neighbors` or `ctx.candidate_known_locations` via `world_delta.target_location_id` (or `world_delta.improvised_link.to_location_id` for `connect_existing`).
     - Normalize `norm_entered = normalize_location_name_key(entered_location_name)`.
     - If `target_loc` exists and `norm_entered == normalize_location_name_key(target_loc.name)` → exact match, no-op.
     - Else if `norm_entered` exact-matches a *different* neighbor in `ctx.neighbors` → snap `transition_type = "move_existing"`, `target_location_id = nb.destination.id`, `improvised_link = None`.
     - Else if `norm_entered` exact-matches a *different* candidate in `ctx.candidate_known_locations` → snap to `cand.location.id` (`move_existing` if retrace + `cand.shortest_path is not None`, else `connect_existing`) and clear `improvised_link = None` so `stage1_spatial.py` calibrates and enforces hidden-secret-edge checks.
     - Else if `norm_entered == normalize_location_name_key(ctx.active_location.name)` → no-op (do not improvise a duplicate of the current room).
     - Else if `target_loc is None` (missing or invalid `target_location_id` paired with an unmapped `entered_location_name`) → route directly to **Mode A hydration** (producing `transition_type = "improvise_new"`, `target_location_id = None`, `improvised_link = None`, and hydrated `improvised_location`).
  2. **Distinctive-Token & Room-Code Mismatch Predicate** (when `target_loc` exists and did not exact-match):
     - Normalize punctuation (convert curly apostrophes `\u2019` → `'`, strip possessive `'s`, split on whitespace/punctuation/dashes/parens into lowercase tokens).
     - Extract normalized alphanumeric room/unit codes (e.g., `14c`, `e4` from `E-4`/`E4`, `202`).
     - Compute `all_tokens` (minus stopwords) and `distinctive_tokens` (minus stopwords and generic architectural/place-type nouns such as `office`, `room`, `hall`, `wing`, `dorm`, `dormitory`, `corridor`, `hallway`, `passage`, `building`, `chamber`, `suite`, `tower`, `garden`, `alley`, `street`, `shop`, `store`, `house`, `floor`, `section`, `area`, `center`, `centre`, `entrance`, `lobby`, `quarters`, `sanctuary`, `study`, `studio`, `lab`, `laboratory`, `vault`, `cellar`, `basement`, `attic`, `annex`, `courtyard`, `square`, `plaza`, `market`, `bar`, `tavern`, `inn`, `cafe`, `station`, `bay`, `deck`, `cabin`, `gate`, `door`, `threshold`, `plaque`, `unit`).
     - Trigger Mode B if and only if **any** of these mismatch cases holds:
       - **Case 1 (Unit-code conflict)**: `entered_codes` is non-empty and (`target_codes` is empty or `entered_codes != target_codes`).
       - **Case 2 (One-sided generic shorthand — NO TRIGGER)**: `entered_distinctive` is empty AND `entered_all` is a non-empty subset of `target_all` (e.g., `"The Garden"` → `"The Rose Garden"`, `"The Hall"` → `"The Great Hall"`, `"The Office"` → `"Headmistress's Office"`) → **skip Mode B**.
       - **Case 3 (Unrelated generic noun)**: `entered_distinctive` is empty AND `entered_all` is NOT a subset of `target_all` (e.g., `"The Cellar"` → `"The Bar"`).
       - **Case 4 (Distinctive modifier mismatch)**: `entered_distinctive` is non-empty AND `(entered_distinctive & target_distinctive)` is empty (e.g., `"Student Council Office"` vs `"Headmistress’s Office"`, `"Mrs. Hargrove's Study"` vs `"Headmistress’s Office"`).
  3. **Disambiguation Micro-Call**:
     - Fires a single Clerk-profile structured call returning `LocationDisambiguationResult`:
       - `decision: Literal["confirm_existing", "improvise_new"]`
       - `reason: str`
       - `improvised_location: ImprovisedLocationSpec | None = None`
     - Resolution:
       - If `decision == "confirm_existing"`: preserve Step 1's `move_existing` / `connect_existing` and `target_location_id` (protecting legitimate nicknames/aliases such as *"Mrs. Hargrove's study"* → `Headmistress’s Office`).
       - If `decision == "improvise_new"`: promote `world_delta.transition_type = "improvise_new"`, clear `world_delta.target_location_id = None` and `world_delta.improvised_link = None`, and set `world_delta.improvised_location` to the returned spec—or, if the LLM returned `improvised_location=None`, synthesize the deterministic fallback `ImprovisedLocationSpec` from `entered_location_name` + travel cues (without firing a 3rd LLM call).

### 3.4 Execution Placement, Error Isolation & Single-Authority Stage 1 Resolution
- In `_compute_world_delta(ctx)` (`backend/app/engine/clerk/stage0_dispatch.py`):
  - Track `used_live_llm = True` only when Step 1's live `complete_structured` succeeds (never run Step 2 if Step 1 fell back to `heuristic_world_post_turn_delta`).
  - Invoke `w_delta = await resolve_spatial_improvisation_step2(ctx, w_delta)` **outside** Step 1's `except Exception:` block when `used_live_llm` is `True`, **before** emitting `phase4_agent_complete`.
  - Under `parallel` dispatch, Step 2 overlaps in wall-clock time with per-character post-turn agents (`_invoke_char_agent`), adding near-zero net turn latency. Under `sequential` dispatch, Step 2 finishes inside `_compute_world_delta` before character agents start, preserving strictly 1 LLM request in-flight at a time.
- Downstream `stage1_spatial.resolve_spatial_transition(ctx)` remains completely intact and synchronous as the single commit authority, applying `_apply_duplicate_name_guard`, hidden-secret-edge checks, travel-cue distance/vertical/non-euclidean calibration, `repo.add_improvised_location(...)`, and minimum travel time derivation.

---

## 4. Full-Pipeline Prompt & Signal Alignment

1. **Phase 1 (`DEFAULT_CLERK_PRE_TURN_SYSTEM`)**:
   - Clarify `spatial_intent`: an exit's `via ...` passage label describes the corridor or route, **not** a catch-all bucket for distinct named rooms in that wing or district. Use `move_known` only when heading to that exact named destination; heading to a distinct unlisted room (e.g. `Student Council Office` when only `Headmistress's Office` is mapped) must be `explore_new`. Preserve the `PreTurnAnalysis` token/guidance expected by `PROMPTS_METADATA`.
2. **Phase 5 World Clerk (`DEFAULT_CLERK_POST_TURN_SYSTEM`)**:
   - Document `entered_location_name` (placed first before `transition_type`).
   - Remove the 11-field `improvised_location` specification block from `DEFAULT_CLERK_POST_TURN_SYSTEM` (the primary Clerk now only needs `entered_location_name` + `transition_type="improvise_new"`). Preserve the `WorldPostTurnDelta` token required by `PROMPTS_METADATA`.
   - Add an explicit **corridor-label ≠ proxy-room** rule and granularity rule:
     - `move_existing`: ONLY when the active scene entered that exact named exit/location (or an obvious alias for that same room). Never map a distinct named room onto a neighbor merely because they share a wing or corridor label.
     - `improvise_new`: Use when characters enter or arrive at the threshold of a distinct, bounded unmapped room or area not in `Known Exits` or `Other Known Locations`.
     - `stay`: Use when remaining in the current room (even moving between micro-zones like *"corner booth"* or *"behind the bar"*, which belong in `player_physical_context`), passing purely through transit without stopping in a new destination, or merely discussing another place.
3. **Phase 1 → Phase 5 Signal Handoff (`stage0_dispatch.py`)**:
   - Include `Pre-Turn Spatial Intent Hint: {spatial_intent}` (with `target_location_hint` if set) in `world_user_prompt`, explicitly framed as a non-binding cue overridden by what actually happened in the turn prose.

---

## 5. Prompt Preset Surface & Observability

- Register a new editable prompt key **`clerk_improvise_location_system`** (`PROMPT_KEY_CLERK_IMPROVISE_LOCATION`) across:
  - `backend/app/prompts/defaults.py` (`ALL_PROMPT_KEYS`, `DEFAULT_CLERK_IMPROVISE_LOCATION_SYSTEM`, `FACTORY_DEFAULT_PROMPTS`, `BUILTIN_PRESETS` via spread, and `PROMPTS_METADATA` with `available_variables: []` and `required_tags: []` because the prompt serves both Mode A `ImprovisedLocationSpec` hydration and Mode B `LocationDisambiguationResult` disambiguation while `spatial_improviser.py` supplies the mode-specific user task and `complete_structured` enforces the target JSON schema).
  - `backend/app/prompts/__init__.py` exports.
  - `backend/app/routers/campaign_routes/turn_exec/phase5_dispatch.py` (both live stream `_run_phase5_worker` and `execute_retry_turn_phase5`).
  - `backend/app/engine/clerk/context.py`, `backend/app/engine/clerk/pipeline.py`, and `backend/app/engine/phase5_clerk.py` (optional `improvise_location_prompt_template: str | None = None`).
  - `frontend/src/components/prompts/promptRoleDefinitions.ts` under the `"auxiliary"` role (and update `promptRoleDefinitions.test.ts`).
- Wrap Step 2 LLM calls in `telemetry_phase_scope("phase5_clerk", ...)` (`"Location Improviser"` for Mode A, `"Location Disambiguator"` for Mode B) so token counts, latency, and model attribution appear in existing Phase 5 telemetry.

---

## 6. Graceful Deterministic Fallback Policy

- **`ContentFilterBlockedError`**: Always re-raise immediately out of `resolve_spatial_improvisation_step2` and `_compute_world_delta` so Phase 5's existing `resolve_fallback_rule(..., fallback_reason="phase5_content_filter", force_clerk_swap=True)` mechanism functions cleanly.
- **Any Other Step 2 Error / Timeout**:
  - Catch inside `resolve_spatial_improvisation_step2` (never wiping out Step 1's valid `WorldPostTurnDelta`, and never invoking Step 2 when Step 1 already fell back to `heuristic_world_post_turn_delta`).
  - **Mode A (`improvise_new` hydration failure, or Mode B `decision="improvise_new"` with `improvised_location=None`)**: Construct a valid minimal `ImprovisedLocationSpec` deterministically from `entered_location_name` (or `pre_turn.target_location_hint` / fallback label), a concise summary/description derived from the turn context, `extract_travel_cues(...)` (distance, `is_vertical`, `distance_mode`), and heuristic compass direction—ensuring the new location is still created cleanly.
  - **Mode B (mismatch disambiguation call failure)**: Log a sanitized warning via `sanitize_log_value` and preserve Step 1's original `move_existing` / `connect_existing` delta so Phase 5 never fails due to a secondary micro-call error.
