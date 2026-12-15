---
feature: fast-track-exits
target_version: TBD
document_type: frd
status: draft
last_updated: 2026-12-15
---

# Feature Requirements Document (FRD)
## Fast-Track Movement via Connected Exits

**Status:** Draft (Pending Feature Package Approval)

---

## 1. Problem Statement & Scope

Moving a solo player—or a player traveling with their party—back and forth across previously visited, empty connected rooms using the composer `Exits` flyout currently triggers a full 5-phase LLM turn (`routing` → `Phase 1` → `Phase 2` → `Phase 3/4` → `Phase 5 Clerk`) for every single doorway. That incurs multi-second LLM latency, consumes token budget, and fills the chat transcript and KV-cached history with repetitive walking narration.

At the same time, simply teleporting the player via GM Map Override (`override_campaign_location`) would freeze the world clock, skip off-screen NPC/party movement and scheduled appointments, skip CARE affective decay, ignore spatial locks/obstacles, and bypass Undo-safe turn history.

### In-Scope
1. **Composer `Exits` Fast Move Control & Spoiler-Safe Cues:** A persisted **Fast Move** toggle in the `Exits` flyout header (default ON) plus spoiler-safe per-exit indicators computed strictly from player-known facts (never leaking hidden destination occupancy).
2. **Server-Authoritative Fast-Track Gate & Single-Request Fallback:** Optional `fast_travel_edge_id` on `TurnSubmitRequest` evaluated inside `CampaignTurnGate` before any LLM call; executes deterministically with zero LLM calls when eligible, or falls straight into the normal Phase 1–5 SSE pipeline on the same HTTP request when any guard fails (including mid-travel NPC arrivals).
3. **Full Deterministic World Simulation & Atomic Persistence:** Advances world clock (`derive_travel_minutes`, minimum 1 minute, no hard upper cap), CARE affective decay, physical stance/context reset, player-party companion relocation, off-screen NPC/party movement + scheduled appointments, appointment outcomes/history rows, and missed-appointment memories.
4. **Lightweight Synthetic Turn Node (`__fast_travel__`), `.zcc` Remapping & Consecutive Hop Coalescing:** Persists one lossless finalized turn node per hop (zero SQLite schema migrations via `PostTurnStateDelta.fast_travel`) for Undo/branching, remaps IDs cleanly on `.zcc` import, visually coalesces consecutive fast-track hops into a single expandable breadcrumb banner in chat, and absorbs `__fast_travel__` nodes in the Branch Graph, Bookmarks, Chapters, and Prose Diagnostics identically to `__arrival__`.
5. **KV-Cache-Safe LLM Continuity (`<recent_transit>`):** Excludes `__fast_travel__` turns from Zone 3 verbatim history and episodic summaries while injecting a compact one-line Zone 4 `<recent_transit>` summary into both Phase 3 Cognition and Phase 4 Prose on the next narrated turn.
6. **In-App Codex & Wiki Sync:** Updates `mechanicsCatalog.ts` and plans `../cybercantina-wiki` documentation updates for merge time.

### Explicit Non-Goals
- **No multi-hop auto-pathing in V1:** Each click traverses 1 connected edge; multi-room treks naturally coalesce visually in chat.
- **No replacement for GM Map Override:** `override_campaign_location` stays unchanged for zero-clock GM relocation.
- **No lazy binding of unbound legacy keys during fast-track:** Only edges already traversable via `resolve_actor_edge_access()` fast-track; unbound keys remain handled by Phase 5 Clerk on normal turns.
- **No skipping unblocked physical hazards:** Edges with `base_is_blocked == False` and non-empty `obstacles` always fall back to normal turns so d20 hazard checks still run.

---

## 2. User Control & Trigger Contract

1. **Header Toggle (`ComposerFooterControls.tsx`):**
   - The `Exits` popover header (`Connected Paths (Click to Travel)`) displays a compact **Fast Move** toggle switch (**default ON**), persisted in `localStorage` (`cybercantina.fastMoveExits`, defaulting to `"true"`).
   - Turning **Fast Move OFF** guarantees every exit click runs a normal narrated turn (`fast_travel_edge_id: null`).
2. **Automatic Client Bypass to Normal Narrated Turn:**
   - Even when Fast Move is ON, `handleQuickExit(nb)` sends `fast_travel_edge_id: null` (normal narrated turn) whenever the player has:
     - Non-empty draft text in the composer (`cleanEffectiveRawInput.trim().length > 0`),
     - Staged inline or drawer prose guidance (`effectiveProseGuidance`),
     - Explicit `diceMode === "forced"`,
     - Any staged Director `/choice` selections (`totalStagedOptionsCount > 0`),
     - Any active `/whisper` target (`decomposedInput.whispers.length > 0`), or
     - An active slash command (`activeSlash !== null`).
3. **Spoiler-Safe Exits Flyout Indicator:**
   - Exit rows show a subtle **Fast Move** pill/icon when **all player-known criteria** hold:
     - Fast Move toggle is ON and no client bypass (draft/guidance/forced-dice/choices/whisper/slash) is active,
     - Origin room has no awake non-party NPCs/parties and no ongoing player-involving appointment,
     - `nb.destination.is_visited !== false` (destination is visited),
     - Client `resolveActorEdgeAccess()` reports `traversable === true` (using active player items, `player_bypass_blocked_links`, `edge_block_overrides`, and co-located player-party companion access), and
     - Not `(!nb.is_blocked && (nb.obstacles?.length ?? 0) > 0)`.
   - **Strict Anti-Radar Invariant:** The frontend indicator must **never** read destination occupancy (`character_states` or off-screen `parties` at `nb.destination.id`). Discovering someone is waiting in a previously visited room occurs only when arriving on the turn itself.

---

## 3. Server-Authoritative Eligibility & Seamless Fallback

When `TurnSubmitRequest.fast_travel_edge_id` is non-empty on `POST /api/campaigns/{campaign_id}/turns/stream` (or `/turns`), the backend evaluates fast-track eligibility inside `CampaignTurnGate` right after `prepare_turn_context` and **before** any model routing or Phase 1 LLM call:

1. **Request Purity Guard:**
   - `narrative_mode == "standard"`, `not whispers`, `not character_choices`, `party_action is None`, `not search_action`, `dice_mode != "forced"`, `not effective_prose_guidance`, `not narrator_directive`, and `not override_location_id`.
2. **Edge Resolution & Secret Guard:**
   - `fast_travel_edge_id` resolves to an outgoing `LocationEdge` from `ctx.active_location.id` on the active branch (`valid_turn_ids`).
   - `not edge.is_secret or is_edge_revealed(edge.id, edge.from_location_id, edge.to_location_id, revealed_ids, revealed_pairs)` — enforced **even when `unlock_lore == True`** (GM Mode) so unrevealed secret doors never silently fast-track.
3. **Visited Destination Guard:**
   - `edge.to_location_id in set(parent_turn.world_snapshot.visited_location_ids or ())`.
4. **Spatial Access & Non-Lock Obstacle Guard:**
   - Collect co-located Player Party companions (`USER_PARTY_MEMBER_ID` party at `active_location.id`) and call `resolve_actor_edge_access(...)` with:
     - `base_is_blocked=edge.is_blocked`,
     - `edge_block_overrides=parent_turn.world_snapshot.edge_block_overrides`,
     - `actor_items=(current_player_state.equipped + current_player_state.inventory)`,
     - `actor_bypass_links=current_player_state.player_bypass_blocked_links`,
     - `escort_items` & `escort_bypass_links` from co-located player-party companions.
   - Must satisfy `resolution.traversable == True` (`"open"`, `"branch_unlocked"`, `"accessible_item"`, `"accessible_clearance"`, or `"accessible_escort"`).
   - If `edge.is_blocked == False` and `len(edge.obstacles) > 0` (non-lock physical hazard), **ineligible** → fall back to normal turn. (Base-blocked edges whose access is satisfied remain eligible even when `edge.obstacles` holds lock labels like `"Locked Door"`.)
5. **Origin Occupancy & Ongoing Appointment Guard:**
   - Partition characters physically at `active_location.id` (excluding co-located Player Party companions) into awake vs. dormant using `evaluate_bundled_character_activations(..., parent_turn=parent_turn)` + `is_bundled_character_promoted(...)`.
   - Require **zero awake non-party NPCs** at `active_location.id` and **zero non-player NPC parties** stationary (`not in_transit`) at `active_location.id`.
   - Require **zero active ongoing appointments** (`status in ("ongoing", "ongoing_partial")`) involving the player or co-located units at `active_location.id`.
6. **Deterministic Travel Duration & Clock Advance:**
   - `elapsed_minutes = derive_travel_minutes(edge.distance_meters, edge.speed_modifier)` (always `>= 1` minute; no hard upper cap).
   - `new_timestamp = advance_world_timestamp(current_timestamp, elapsed_minutes)` (handles canonical `'YYYY-MM-DD HH:MM'` and custom `(+Nm)` clocks identically to Pass Time).
7. **In-Memory Off-Screen Simulation & Post-Tick Destination Occupancy Guard:**
   - Operate strictly on in-memory copies (zero DB writes or `TurnExecutionContext` mutations before passing all checks):
     - Relocate player and co-located Player Party companions (and their party record `location_id`) to `dest_id`.
     - Project CARE state for moved/updated characters to `prior_elapsed + elapsed_minutes` (`project_care_to_minute` + `materialize_snapshot_with_care`).
     - Update physical state for moved companions via `resolve_post_turn_physical_state(..., location_changed=True, time_elapsed_minutes=elapsed_minutes)` and compute updated player `PersonaTurnStateSnapshot` (`resolve_post_turn_physical_state` on `location_changed=True`, preserving `equipped`, `inventory`, and `player_bypass_blocked_links`).
     - Run `advance_all_offscreen_movements_with_appointments(...)` over `[current_timestamp, new_timestamp]` with `elapsed_minutes` (passing `skip_party_ids={player_party.id}` if present and `skip_character_ids=companion_ids`).
     - Run `finalize_requested_appointment_ends(...)` and pure `compute_appointment_outcome_effects(...)` (shared by both Phase 5 Clerk and fast-track) + missed-appointment memory shard preparation.
   - Check post-tick occupancy at `dest_id`:
     - Any non-player NPC party stationary at `dest_id`, OR
     - Any non-party character at `dest_id` who is awake per `evaluate_bundled_character_activations(..., parent_turn=None)` / `is_bundled_character_promoted(...)` OR who arrived at `dest_id` during the tick (`arrived_at_player_location` event at `dest_id`).
   - If occupied upon arrival (or an arriving NPC meets the player mid-stride at `dest_id`), **discard the in-memory simulation** and fall straight through into normal Phase 1–5 turn execution on the **same SSE stream** (zero client retry, zero partial DB state).
   - Dormant world-bundled locals at `dest_id` do **not** block fast-track (note: when traveling solo without a library companion, `bundled_activation.py`'s `no_library_safety_net` naturally treats sole `world_bundled` locals in a room as awake, matching normal turns).
   - **No Spurious `met_character_ids` Mutation:** Fast-track preserves `parent_turn.world_snapshot.met_character_ids` unchanged (never adding dormant destination locals whom the player did not interact with).
8. **Spoiler-Safe Missed-Appointment Notes:**
   - Populate `FastTravelSummary.missed_appointment_notes` only for player-relevant missed appointments (where `"player"` or a player-party companion is an attendee/owner or co-located) and mask unreachable secret venue names as `"a private venue"` via `non_secret_reachable_ids` when `not unlock_lore`.
9. **Atomic Commit & Zero-LLM SSE Completion:**
   - Persist a single finalized `TurnNodeRecord` atomically in one `BEGIN IMMEDIATE` transaction via `repo.save_fast_travel_turn(...)`:
     - `actor_id = "__fast_travel__"`, `raw_prose = ""`, `cognition = CognitionBlock(skipped=True, ...)`, `pre_turn = PreTurnAnalysis(active_speaker_id="__fast_travel__", speaker_order=[], dice_mode="disabled")`, `post_turn = PostTurnStateDelta(fast_travel=FastTravelSummary(...), party_event_delta=...)`, `telemetry = None` (satisfying `assert_parent_turn_finalized`, which checks `telemetry.phase5_pending` and non-null `post_turn`).
     - Writes `turn_nodes`, `world_state_snapshots` (`scene_flags = [f"At {dest.name}"]`, carried-forward `visited_*`, `revealed_*`, `edge_block_overrides`, `met_character_ids`), updated `persona_turn_states` (posture reset + preserved items/clearances), updated `character_states`, `campaigns.active_leaf_turn_id`, and `appointment_history` rows.
   - Persist any missed-appointment memory shards via `await repo.aupdate_campaign_character_memories(...)` (maintaining vector embeddings cleanly).
   - Emit `turn_saved` and `phase5_complete` (with `CampaignTurnDelta` / `state_delta`, respecting `slim_bundle_request_context`) and return immediately with **zero LLM calls** (also completes cleanly for synchronous `POST /api/campaigns/{campaign_id}/turns`).

---

## 4. Synthetic Turn Schema, `.zcc` Remapping & Cross-Layer Sentinel Contract

### `FastTravelSummary` (`backend/app/schemas/turn/post_turn_deltas.py`)
Added as an optional field `fast_travel: FastTravelSummary | None = None` on `PostTurnStateDelta` (zero SQLite schema migration; automatically preserved across `post_turn_json`, slim bundles, and lazy window loading):
- `from_location_id: str`, `from_location_name: str`
- `to_location_id: str`, `to_location_name: str`
- `edge_id: str`, `direction_label: str`, `compass_direction: str | None = None`
- `elapsed_minutes: int`
- `prev_world_timestamp: str`, `new_world_timestamp: str`
- `access_status: EdgeAccessStatus = "open"`
- `via_item_name: str | None = None`
- `companion_ids: list[str] = Field(default_factory=list)`
- `companion_names: list[str] = Field(default_factory=list)`
- `missed_appointment_notes: list[str] = Field(default_factory=list)`

### `.zcc` Campaign Export/Import ID Remapping
- `_remap_post_turn_json` (`backend/app/services/zcc/campaign_remap_turns.py`) remaps `post_turn["fast_travel"]` IDs (`from_location_id`, `to_location_id`, `edge_id`, `companion_ids`) on `.zcc` campaign import so imported timelines retain valid fast-travel breadcrumbs.

### Shared Sentinel Constants & Cross-Layer Parity
Centralize waypoint/non-character actor sets (`SYNTHETIC_WAYPOINT_ACTORS = frozenset({"__arrival__", "__fast_travel__"})` and `NON_CHARACTER_ACTORS = frozenset({"__narrator__", "__solo__", "__arrival__", "__fast_travel__"})` in `app.schemas.turn`; `isSyntheticWaypointTurn(turn)` and `isFastTravelTurn(turn)` in `frontend/src/utils/fastTravelHelpers.ts`):
- **Excluded / Absorbed Identically to `__arrival__`:**
  - Backend: `props_and_hydration.py` (all 3 `CASE WHEN` joins, `update_turn_bookmark` rejection, and `cognitions_json` fallback check), `slim_bundle.py` (`_TURN_HYDRATE_SELECT` `CASE WHEN` and `get_campaign_character_bond_history`), `slim_projections.py` (`_extract_speaker_display`), `save_turn.py` (`eff_cognitions`), `subtree_delete.py` (`_is_bookmark_eligible_row`), `campaigns.py` (`compute_continuous_stay_start`), `campaign_lore_items/items.py`, `turn_verbatim.py`, `bundled_activation.py`, `affective/models.py`, `model_router.py`, `chapter_routing.py`, `char_agent/matching.py`, `clerk/{context,stage0_dispatch,stage3_inventory_parties,stage4_movement_gossip,episodic}.py`, `context/{assembler,zone2_episodic,zone4_ephemeral}.py`, `services/prose_diagnostics_core.py`, `routers/campaign_routes/{crud_and_state,turn_exec/phase5_dispatch}.py`.
  - Frontend: `TurnCard.tsx` (handles `isFastTravelTurn` directly for single-turn callers/tests), `ChatTurnFeed.tsx`, `branchGraphLayout.ts`, `BranchGraphOverlays.tsx` (`Fast Move to ...` vs `Map Move to ...`), `storyBookmarks.ts`, `ChapterCreateModal.tsx`, `turnDelta.ts` (`extractSpeakerDisplay`), `midCampaignCharacter.ts`, `relationalHistory.ts`.

---

## 5. Chat Coalescing Banner & Zone 4 `<recent_transit>` Bridge

1. **Consecutive Hop Coalescing (`FastTravelBannerCard.tsx` + `ChatTurnFeed.tsx`):**
   - Adjacent `__fast_travel__` turns within the same feed segment (unchaptered list or expanded chapter body) group into one `FastTravelBannerCard`:
     - **Single hop:** `Moved: Lobby → Hallway · 2 min · 14:07`
     - **Multi-hop run:** `Moved: Lobby → Hallway → Courtyard → Library · 6 min · 14:11` (collapsible pill list showing each individual hop with its edge direction, travel time, and timestamp).
   - Compact context pills shown when applicable: access used (`via <item>`, `Clearance`, `Escort`, `Unlocked`), companions moved (`with Elena`), and any `missed_appointment_notes` from transit.
   - **Feed Edge Cases:**
     - `renderLoadEarlierBar()` still renders before the first unchaptered item even when that item is a coalesced `FastTravelBannerCard` group.
     - When `highlightedTurnId` matches any turn inside a coalesced group, `FastTravelBannerCard` auto-expands and emits `data-turn-id` anchors for each hop so jump-to-turn scrolling works cleanly.
     - **Undo (`Delete`):** Shown on the trailing hop when `isLastTurn && hasDeleteLastHandler && !hasDescendants && !isChapterBoundaryLocked`, deleting only that latest hop via `onDeleteLast`.
2. **Zone 4 `<recent_transit>` Continuity (KV-Cache Friendly, Phase 3 + Phase 4):**
   - `__fast_travel__` turns never appear in Zone 3 verbatim history or Zone 2 episodic summaries.
   - `append_recent_fast_travel_cue(base_cue, branch_turns=branch_turns)` inspects the trailing contiguous suffix of `__fast_travel__` turns immediately preceding the current turn (since the last non-waypoint turn) and appends a single compact line to `recent_arrivals_cue` (injected into **both** Phase 3 Cognition and Phase 4 Prose right after `<active_location>`):
     - e.g., `<recent_transit>Player recently fast-traveled: Lobby -> Hallway -> Library (6 min elapsed; accompanied by Elena; used Master Key).</recent_transit>`
   - Once a normal narrated turn occurs after those hops, the trailing run resets so Zone 4 stays clean and non-cumulative.
