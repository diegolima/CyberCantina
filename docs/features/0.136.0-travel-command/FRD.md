---
feature: travel-command
target_version: 0.136.0
document_type: frd
status: completed
last_updated: 2026-12-15
---

# Feature Requirements Document (FRD)
## Multi-Hop `/travel` Command & `Travel to…` Map Picker

**Status:** Completed (`0.136.0`)  
**Builds on:** [0.135.0 Fast-Track Movement via Connected Exits](../0.135.0-fast-track-exits/FRD.md)

---

## 1. Problem Statement & Scope

`0.135.0` added zero-LLM fast-track movement for single connected exits via the `Exits` flyout. Traversing multiple rooms across previously visited, clear territory still requires clicking one doorway at a time and waiting for each hop to finish before picking the next exit.

This feature adds multi-hop fast-track travel through both:
1. A **`/travel`** slash command in the chat composer with an inline `composer-slash-pill` chip and live-filtered reachable destination popover, and
2. A **`Travel to…`** entry in the `Exits` menu that opens `MapLocationPickerModal` with static fast-travel availability, greyed-out unavailable destinations, route preview + ETA/hops, and upcoming appointment warnings.

### In-Scope
1. **Static Fast-Travel Subgraph & Shortest-Path Routing (Backend + Frontend Parity):** Directed Dijkstra optimizing **fastest travel time**, tie-broken by **fewer hops**, then deterministic ID, capped at **32 hops** (`MAX_FAST_TRAVEL_HOPS = 32`), restricted strictly to static fast-travel-eligible edges and visited rooms.
2. **Origin-Occupied Guard (Upfront UI + Server):** Disable `/travel` in the slash picker and `Travel to…` in the `Exits` menu with a clear reason when the origin room already blocks fast-travel (awake non-party NPC, stationary NPC party, or ongoing appointment); enforce the same guard on the server.
3. **`Fast Move` Toggle Independence & Modifier Preservation:** Keep `/travel` and `Travel to…` enabled even when the single-exit `Fast Move` toggle is OFF, and ignore while preserving untouched any staged `@narrator` prose guidance, `Forced` dice mode/override, or `/choice` options.
4. **Single-Request Multi-Hop SSE Execution, Persistence & Seamless Fall-Through:** Orchestrate all planned hops in one SSE/sync request inside `CampaignTurnGate`, persisting 1 `__fast_travel__` turn node per clean hop; if an encounter/arrival/appointment or access block occurs on hop `k`, keep hops `0..k-1` committed and stream a narrated Phase 1–5 turn stepping into hop `k`'s destination on the same SSE stream, halting the remaining trek there.
5. **`/travel` Inline Pill & Live-Filtered Destination Picker:** Convert `/travel` into a slash chip, show only statically reachable destinations (with container breadcrumb + ETA/hops), bind selection to exact `location_id` (supporting duplicate room names), and execute on Enter or Send.
6. **`Travel to…` Menu Button & `MapLocationPickerModal` Fast-Travel Mode:** Show reachable destinations normally, grey out unconfirmable rooms with static reason tooltips (zero NPC leaks), keep containers normal & drillable with >= 1 valid descendant (greyed out when 0), preview the fast-travel-only path, and warn softly on upcoming appointment conflicts.
7. **In-App Codex & Wiki Sync:** Update `mechanicsCatalog.ts` using live `getSlashCommandSpec("travel")` and record planned `../cybercantina-wiki` updates for merge time.

### Explicit Non-Goals
- **No pathfinding through unvisited rooms:** Only visited locations (`visited_location_ids`) can act as intermediates or destinations.
- **No secret door auto-bypass:** Unrevealed secret edges stay non-traversable for `/travel` and `Travel to…` even in GM Mode (`unlock_lore == True`).
- **No skipping physical hazards:** Unblocked edges with non-empty `obstacles` are never traversed by `/travel` or `Travel to…`.
- **No replacement for GM Map Override:** `override_campaign_location` remains separate for zero-clock GM relocation.
- **No lazy legacy key binding:** Same spatial access rules as `0.135.0` (`resolve_actor_edge_access`).

---

## 2. Static Subgraph, Shortest-Path Metric & Anti-Radar Contract

### 2.1 Directed Subgraph Rules (Strict Client <-> Server Parity)
Given origin `active_location.id`, `world.locations`, `world.edges`, `world_snapshot` (`visited_location_ids`, `revealed_edge_ids`, `edge_block_overrides`, `parties`), `player_state` (`equipped`, `inventory`, `player_bypass_blocked_links`), and `char_states`:
A directed edge `e: u -> v` is eligible in the static fast-travel subgraph iff **all** of the following hold:
1. **Visited Endpoints:** Both `u` and `v` are in `visited_location_ids`.
2. **Secret Reveal Guard (Including GM Mode):** `not e.is_secret` or `is_edge_revealed(e.id, e.from_location_id, e.to_location_id, revealed_ids, revealed_pairs)` — enforced **even when `unlock_lore == True`**.
3. **No Unblocked Physical Hazards:** `not (not e.is_blocked and len(e.obstacles) > 0)`.
4. **Spatial Access Satisfied:** `resolve_actor_edge_access(...)` returns `traversable == True` (`"open"`, `"branch_unlocked"`, `"accessible_item"`, `"accessible_clearance"`, or `"accessible_escort"`) using the player's equipped/inventory items, `player_bypass_blocked_links`, `edge_block_overrides`, and co-located player-party companions' items/clearances at turn start.

### 2.2 Shortest-Path Objective & Hop Cap
- Directed Dijkstra starts at `active_location.id` across eligible static fast-travel edges.
- Edge weight uses exact existing travel-time routing weight (`compute_edge_routing_weight`: `distance_meters / (WALKING_METERS_PER_MINUTE * speed_modifier)`), plus integer elapsed minutes (`derive_travel_minutes`).
- Lexicographic path cost tuple: `(total_routing_weight_minutes, hop_count, tuple_of_edge_ids)`.
  - Ties in travel time prefer **fewer hops**, then deterministic `edge.id` ordering.
- Maximum route depth: **`MAX_FAST_TRAVEL_HOPS = 32`**. Destinations requiring `> 32` hops are excluded as unreachable (`"Exceeds 32-hop fast travel limit"`).

### 2.3 Strict Anti-Radar Invariant
Static reachability and UI unavailability reasons (`disabledReasonByLocationId`) must **never** read intermediate or destination NPC/party occupancy (`character_states` or off-screen `parties`). Whether a destination holds an awake NPC or arriving party is discovered only when arriving during execution.

---

## 3. Origin-Occupied Guard, `Fast Move` Toggle & Modifier Preservation

1. **Origin-Occupied, Edit & Map-Load Guards (Upfront UI + Server):**
   - If the player's current location already has an awake non-party NPC, stationary non-player NPC party, or an ongoing appointment involving the player or co-located units:
     - `/travel` is marked unavailable in the slash command picker (`getCommandAvailability`) with a clear reason (`"Cannot fast travel while characters are active here or an appointment is ongoing"`).
     - `Travel to…` in the `Exits` flyout is disabled with the same tooltip reason.
     - Server-side `TurnSubmitRequest` submission rejects with a curated `FastTravelValidationError` (422 on `/turns`, SSE `error` event on `/turns/stream`) rather than silently falling back or narrating an empty move.
   - `/travel` and `Travel to…` are also disabled when editing a turn (`isEditingTurn === true`: `"Unavailable while editing"`) or before world map topology finishes loading (`world === null`: `"Map data loading"`).
2. **Independence from Single-Exit `Fast Move` Toggle:**
   - `/travel` and `Travel to…` remain available and execute fast-track hops even when `cybercantina.fastMoveExits` (`Fast Move` toggle) is OFF.
3. **Preservation of Staged Composer Modifiers & Origin Location Override:**
   - Submitting `/travel` or `Travel to…` always routes from the committed `bundle.active_location.id`, omits `override_location_id` on the wire, and executes with `dice_mode: "disabled"` and **no** `prose_guidance`, `narrator_directive`, `character_choices`, or `whispers`.
   - Any staged `@narrator` prose guidance drawer lines, `Forced` dice mode/override, `/choice` options, or staged `pendingLocationOverrideId` remain **preserved untouched** for the user's next manual narrated turn (including if a mid-route encounter triggers fall-through).

---

## 4. Multi-Hop Server Execution, Fall-Through & Undo Semantics

### 4.1 Wire Contract (`TurnSubmitRequest`)
- Add optional `fast_travel_target_location_id: str | None = Field(default=None, max_length=128)` to `TurnSubmitRequest`.
- Direct API callers may omit or send an empty `user_message` when `fast_travel_target_location_id` is provided; each committed hop synthesizes its own transit `user_message` rather than failing the empty-message HTTP 400 check in `prepare_turn_context`.
- Reject malformed combinations (setting both `fast_travel_edge_id` and `fast_travel_target_location_id`, or setting `fast_travel_target_location_id` with conflicting non-standard turn modifiers like `override_location_id`, `narrative_mode != "standard"`, `whispers`, `character_choices`, `party_action`, `search_action`, `dice_mode == "forced"`, `prose_guidance`, or `narrator_directive`) via curated `FastTravelValidationError`.

### 4.2 Server-Orchestrated Hop Loop & Persistence
Inside `CampaignTurnGate`:
1. Validate origin readiness (`_has_ongoing_appointment_at_location` and `_room_has_awake_non_party_cast` at `active_location.id`) and compute the shortest static route `path = [edge_0, ..., edge_{n-1}]` (`1 <= n <= 32`) via `compute_fast_travel_shortest_path`. Raise curated `FastTravelValidationError` if origin is blocked or target is unreachable.
2. Execute hops `i = 0 .. n-1` sequentially:
   - Re-evaluate `simulate_fast_travel_turn(...)` for `edge_i` against the latest committed parent turn state (`current_parent`, `current_active_loc`, `current_player_state`, updated companion positions, updated `visited_location_ids`, updated `edge_block_overrides`, and post-tick `dest` checks — including **post-tick `_has_ongoing_appointment_at_location` at `dest.id`**).
   - **Clean Hop (`eligible == True`):**
     - Commit 1 finalized `__fast_travel__` turn node atomically via `repo.save_fast_travel_turn(...)` + `aupdate_campaign_character_memories(...)` (preserving `.zcc` remapping, Branch Graph waypoints, `<recent_transit>`, and **Undo latest hop**).
     - If `i < n - 1` (intermediate hop): yield `event: fast_travel_hop` with `{ "turn": masked_saved_turn }` (updating the client bundle `active_leaf_turn_id`, branch turns, tree, window, and world snapshot incrementally so any later failure/retry resumes from the last committed hop) and advance loop state (`parent_turn = saved_turn`, updated `current_player_state`, `active_location = plan.destination`, updated `valid_turn_ids` & `branch_turns`) purely in memory without extra `get_world` queries.
     - If `i == n - 1` (final hop): compute final `CampaignTurnDelta` (`project_turn_delta_for_slim` + `attach_delta_prose_variety_summary`), yield `turn_saved` and `phase5_complete`, and return with zero LLM calls.
   - **Dynamic Block / Encounter on Hop `i` (`eligible == False`):**
     - Clean hops `0 .. i-1` stay committed and reflected in the client bundle. If the fall-through narrated turn errors pre-save, retrying resumes from the latest committed hop rather than re-running earlier hops.
     - Yield `event: fast_travel_fallthrough` with `{ "user_message": fallthrough_msg, "from_location_id": current_loc.id, "to_location_id": next_dest.id, "edge_id": edge_i.id, "completed_hops": i }` (clearing `isFastTravelPending` so the streaming narration card becomes visible immediately).
     - Construct a fresh `TurnSubmitRequest` targeting `parent_turn_id = latest_parent.id`, `user_message = fallthrough_msg`, `fast_travel_target_location_id = None`, `fast_travel_edge_id = None`, `dice_mode = "auto"` if obstacle/blocked else `"disabled"`, reset ephemeral `TurnExecutionContext` fields (`locked_wait_minutes`, `locked_wait_target_timestamp`, `origin_location_id`, `applied_choices`) and re-run `prepare_turn_context(ctx)` forwarding any yielded events so `ctx.parent_turn`, `ctx.branch_turns`, `ctx.active_location`, `ctx.present_characters`, `ctx.world`, and `ctx.recent_arrivals_cue` (containing `<recent_transit>` from committed hops `0..i-1`) are fresh, and return `fast_travel_completed = False` so the **same SSE stream** immediately runs Phases 1–5 stepping into `next_dest` and stops there.
     - Note: Only unexpected dynamic arrival/occupancy/appointment/mid-trek access change triggers fall-through; initial origin occupancy is rejected upfront before emitting any turn.

---

## 5. `/travel` Slash Command UX

- Registered alphabetically in `SLASH_COMMANDS` (`id: "travel"`, `name: "travel"`, `aliases: ["goto"]`, `iconKey: "signpost"` matching `Signpost` in `Exits`).
- Typing `/travel` (with or without `/t...` autocomplete selection) promotes `/travel` into an inline `composer-slash-pill` chip and focuses the query input after the chip.
- While `/travel` is active and not origin-blocked:
  - Renders a live-filtered destination picker popover showing **only reachable destinations** matching the typed query against location name or container breadcrumb, ordered by match quality then fastest ETA.
  - Each row displays destination name, container path breadcrumb (e.g., `Spire > Level 4`), and route estimate (`~6m · 2 hops`).
  - Clicking, pressing `Tab`, or pressing `Enter` on a highlighted destination binds the pill to that exact `locationId` (disambiguating duplicate location names across containers) and stages the chosen label; pressing `Enter` again or clicking **Send** submits `/travel` to that exact `locationId`.
  - Editing the text after staging clears the stale bound `locationId` and re-opens live filtering.
  - Submitting free text without selecting a suggestion resolves an unambiguous exact reachable match, or displays a clear inline error (`"No reachable fast-travel destination matches …"` or `"Multiple locations share that name — pick one from the list"`).

---

## 6. `Travel to…` in `Exits` Menu & `MapLocationPickerModal`

- Add a **`Travel to…`** menu item at the top of the `Exits` popover (even though exits stay listed below; disabled with reason tooltip when origin is occupied/appointment-blocked or zero reachable fast-travel destinations exist).
- Clicking **`Travel to…`** closes the `Exits` menu and opens `MapLocationPickerModal` configured in fast-travel single-selection mode:
  - **Visible vs. Hidden:** In Player Mode (`unlockLore=False`), unrevealed secret-only locations remain hidden (existing non-secret reachability rule).
  - **Valid vs. Unavailable Rooms (Regular, Ghost External Nodes & Search Dropdown):**
    - Valid destinations render normally and can be clicked/confirmed.
    - Current location and statically unreachable visible rooms (unvisited room, unrevealed secret-only route, blocked passage without key/clearance/escort, obstacle hazard on route, >32 hops) render **greyed out** and cannot be confirmed, showing a concise **static reason tooltip** (zero NPC occupancy leaks, even in GM Mode).
    - Cross-boundary ghost external nodes inside drilled containers apply the exact same greyed-out styling, static reason tooltips, and non-confirmable guard when unavailable.
    - Search dropdown items for unavailable rooms render visibly dimmed with a concise static reason badge; clicking jumps to their container and shows the static reason in the footer without confirming, and pressing `Enter` when the top search result is disabled does not confirm.
  - **Containers:**
    - Remain normal and drillable if **>= 1 descendant** location is a valid fast-travel destination.
    - Render greyed out when **0 descendants** are valid, while remaining inspectable/drillable so players can see why interior rooms are unavailable.
  - **Route Preview & Upcoming Appointment Warning:**
    - Preview lines (`CanvasPickerPreviewLayer`) and footer ETA/hop readout consume the precomputed `FastTravelRouteSummary` directly (discrete per-hop `deriveTravelMinutes` sum, 32-hop cap, `(weight, hops, edgeId)` tie-break) so preview paths and ETAs match server pathfinding exactly.
    - If estimated arrival (`world_timestamp + route.travelMinutes`) reaches or passes an upcoming player-visible scheduled appointment (`status === "pending"` involving the player or player-party companions whose `scheduled_arrival_at` parses via `parseWorldTimestamp`), displays a **soft non-blocking warning** in the modal footer naming the scheduled event/time without disabling confirmation.
  - Confirming a destination triggers the same `/travel` multi-hop SSE request (leaving staged composer modifiers intact).

---

## 7. Acceptance Criteria

| ID | Criterion | Verification |
|---|---|---|
| **AC-1** | Static fast-travel routing optimizes fastest travel time (`distance / (70 * speed_modifier)`), tie-breaking by fewest hops then `edge.id`, capped at 32 hops, with identical edge filtering on backend and frontend (`visited`, revealed secrets even in GM Mode, `resolve_actor_edge_access`, no unblocked `obstacles`). | Backend & frontend unit parity tests |
| **AC-2** | Static validation never inspects destination or intermediate NPC/party occupancy (zero anti-radar leaks in autocomplete, picker greying, or tooltips). | Backend & frontend anti-radar tests |
| **AC-3** | Origin-occupied / ongoing-appointment states disable `/travel` in the slash picker and `Travel to…` in `Exits` with a clear reason, and return curated `FastTravelValidationError` on the server. | Backend 422/SSE + frontend UI tests |
| **AC-4** | `/travel` and `Travel to…` remain usable when single-exit `Fast Move` is OFF, are disabled when `isEditingTurn` or `world === null`, omit `override_location_id` on the wire, and leave staged `@narrator`, `Forced` dice, `/choice`, and `pendingLocationOverrideId` untouched in composer state. | Frontend submission & guard tests |
| **AC-5** | Clean N-hop `/travel` commits N `__fast_travel__` turn nodes in one SSE/sync request, advances world clock, CARE, posture, companions, off-screen movement & appointments per hop, coalesces in `FastTravelBannerCard`, and Undo reverts the latest hop. | Backend multi-hop SSE + sync tests |
| **AC-6** | Mid-route blocker on hop `k` preserves clean hops `0..k-1`, emits `fast_travel_fallthrough`, injects `<recent_transit>` from committed hops, streams Phase 1–5 narration into `B` on the same SSE stream, and halts there (including post-tick destination appointment starts). | Backend SSE fall-through & frontend stream tests |
| **AC-7** | Typing `/travel` converts into a slash chip, displays live-filtered reachable-only suggestions with container breadcrumb + ETA/hops, binds selection to exact `locationId` (disambiguating duplicate names), and submits cleanly on Enter/Send. | Frontend slash chip & popover tests |
| **AC-8** | `Travel to…` in `Exits` opens `MapLocationPickerModal` with greyed unavailable rooms + static reason tooltips, container dimming only at 0 valid descendants, accurate fast-travel preview + ETA/hops, and soft warning for upcoming player-visible appointments. | Frontend picker & canvas tests |
| **AC-9** | In-app `Game Mechanics` catalog documents `/travel` and `Travel to…` referencing live `getSlashCommandSpec("travel")`, and `mechanics:check` passes. | `npm run mechanics:check` |
| **AC-10** | Curated validation errors never expose raw exception text (`py/stack-trace-exposure`). | Negative API error payload tests |
