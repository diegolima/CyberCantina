---
feature: narrative-routines
epic: offscreen-movement-and-routines
github_issue: 4
target_version: 0.68.0
document_type: frd
status: completed
last_updated: 2026-12-02
---

# Feature Requirements Document (FRD)
## Narrative Routine Intent & Excused Departures

**Status:** Completed (`0.68.0`)  
**Epic:** [Off-Screen Movement & Routines](../../epics/offscreen-movement-and-routines.md)  
**GitHub Issue:** [#4](https://github.com/diegolima/CyberCantina/issues/4)  
**Depends On:** Feature #3 ([`0.67.0-clock-routines`](../0.67.0-clock-routines/FRD.md))  

---

## 1. Problem Statement

Feature #3 (`v0.67.0`) shipped Mode 2 clock-driven daily routines, Dijkstra lead-time departures, `paused_on_scene` delay holds when the player keeps an NPC in a room, and schedule-pressure cues in Phase 3 Cognition & Zone 4. However:

1. **Overdue NPCs never leave on their own:** No matter how late a co-located solo NPC or NPC-party leader becomes while talking with the player, they remain rooted in the room forever (`paused_on_scene`) unless the player physically walks away first or relocates them out-of-character.
2. **Neuromancer (GM Talk) cannot inspect or propose routines:** While GM Talk can read campaign entities (`get_campaign_entity`) and draft World Codex entries (`propose_world_lore_entry`), players/GMs cannot ask Neuromancer to inspect all active off-screen schedules or propose structured Mode 1 / Mode 2 routine edits inline for one-click confirmation.
3. **Routine authoring is purely manual:** Creating routines during **New Campaign → Step 3**, inside **Party → Movement Plan** / **+ Create NPC Party**, or when NPC parties form/split mid-campaign offers zero constrained Clerk-assisted drafting from narrative intent (`shared_goal`, character personas, or recent turn prose).

---

## 2. Goals & Non-Goals

### Goals
1. **Autonomous On-Screen Excused Departures (`travel_intent = "excuse_self"`):** Allow overdue Mode 2 co-located solo NPCs and NPC-party leaders (`late_by_minutes >= 15`) to authentically choose to excuse themselves inside Phase 3 Cognition, narrate their departure in Phase 4, and immediately begin moving along their Mode 2 route in Phase 5.
2. **GM Talk Agentic Routine Tools (`get_movement_plans` & `propose_movement_plan`):** Let Neuromancer inspect active solo and NPC-party routes and propose Mode 1 (`manual`), Mode 2 (`routine`), or `clear` plan drafts as inline editable confirmation cards (`GmMovementProposalCard`) persisted on GM Talk messages.
3. **Optional Constrained LLM Routine Extraction (`app/engine/routine_extractor.py`):**
   - **On-Demand Magic Wand ("Suggest Route/Routine"):** Clerk-driven constrained generator in **New Campaign → Step 3**, **Party Management → + Create NPC Party**, and **MovementPlanEditor** for both NPC parties and solo characters.
   - **Opt-In Phase 5 Clerk Extraction (`auto_extract_party_routines`):** Campaign World Setting (default `False`) that invokes constrained Clerk extraction *only* when a turn newly forms or converts an NPC-only party without a movement plan (`formed_party_ids` or player-party splits/leaves converting into NPC-only parties), attaching a cyclic routine when turn prose implies one.

### Non-Goals
- Automatic LLM narrative NPC-party formation on unrelated turns or scanning all un-routed characters every turn (extraction stays strictly gated to newly created/converted NPC-only party turns + opt-in toggle, zero extra LLM calls on normal turns).
- Bypassing Model 1 co-location, `"__secret__"` Player-Mode masking, `is_world_clock_parseable` gating, or `shared_goal` preservation contracts from Epic `#1–#3`.
- Direct silent mutation of campaign movement plans during GM Talk turns without user confirmation on an explicit proposal card.

---

## 3. Functional Requirements

### FR-1: Pillar 1 — Autonomous On-Screen Excused Departures

#### FR-1.1 Extended `TravelIntent` & Strict Phase 3 Enum Scoping
- Extend `TravelIntent` (`backend/app/schemas/character.py` and `frontend/src/types/party.ts`) to:
  `Literal["default", "stay_behind", "follow_player", "excuse_self"]`.
- Update `CognitionBlock._coerce_travel_intent` (`backend/app/schemas/character.py`) to accept `"excuse_self"` case-insensitively while preserving `"default"` fallback for invalid values.
- Define `EXCUSED_DEPARTURE_MIN_LATE_MINUTES = 15` (`backend/app/schemas/party.py`).
- Update `resolve_character_travel_intent_enum(character_id, active_parties, active_location_id, *, player_moving=True, is_narrator=False, pre_turn=None, choice_resolution=None, character_state=None, world_timestamp=None, world_edges=(), non_secret_reachable_location_ids=None, leader_excusing_self=False, leader_excuse_eligible=False) -> list[str] | None` (`backend/app/engine/parties.py`), preserving backwards compatibility for all existing 3-argument callers:
  - When `player_moving` is `True`: preserve existing player-travel enums (`["default", "stay_behind"]` / `["default", "stay_behind", "follow_player"]` / `["default", "follow_player"]`).
  - When `player_moving` is `False` (stay turn):
    - Return `["default", "excuse_self"]` ONLY when ALL hold:
      1. Not a Narrator meta-turn (`not is_narrator`).
      2. The character is **not** in the player's party (`USER_PARTY_MEMBER_ID not in party.member_ids`; player-party companions stay `paused_in_player_party` per Epic Invariant #9).
      3. If in an NPC-only party, the character is its `leader_id`.
      4. Effective `MovementPlan` has `mode == "routine"`, `status != "paused_in_player_party"`, `not in_transit`, and valid routine stops on a parseable world clock.
      5. Live `evaluate_routine_schedule_state(...)` evaluates the unit at `active_location_id` (at turn start `current_timestamp`) as `is_overdue == True` with `late_by_minutes >= 15`, AND smart catch-up resolves a distinct reachable next stop (`waypoints` len >= 2 and next stop != `active_location_id`).
      6. Effective physical stance is NOT `"restrained"` or `"incapacitated"`, AND the character is NOT targeted by `/party invite` (`pre_turn.party_action`) or `/choice` (`choice_resolution is None`).
    - For a co-present follower of an NPC-only party on a stay turn: return `["default", "stay_behind"]` ONLY when `leader_excusing_self or leader_excuse_eligible` (and follower is not `/party invite`- or `/choice`-targeted); return `None` otherwise so normal stay turns suffer zero schema bloat.
  - Always call `resolve_character_travel_intent_enum(...)` in `backend/app/engine/cognition/runner.py` (removing the old `if pre_turn.spatial_intent != "stay"` guard), and dynamically update `travel_intent` schema description in `backend/app/engine/choices.py` (`build_cognition_schema`) when `"excuse_self"` or `player_moving=False` applies.

#### FR-1.2 Multi-Character Cognition Ordering, Prior Cues & Live Phase 4 Directives
- Extend `PriorCognitionCue` (`backend/app/engine/cognition/heuristics.py`) with `travel_intent: TravelIntent = "default"`. Populate it in `backend/app/engine/cognition/runner.py` and render `" [Departing: excusing themselves to leave]"` inside `prior_cues_section` when `"excuse_self"`.
- In `backend/app/engine/cognition/runner.py`: when sequential multi-character cognitions run in a room with an eligible overdue NPC-party leader and co-present followers of that same NPC party, sort the overdue leader ahead of those followers (preserving `choice_target_ids` priority) so followers' `prior_cues` and `leader_excusing_self` flag observe the leader's decision.
- In `render_cognition_party_context(...)` (`backend/app/engine/parties.py`): remove the `pre_turn.spatial_intent != "stay"` skip; when `"excuse_self"` is unlocked, render concise guidance explaining the unit is delayed by `late_by_minutes` minutes and can choose `travel_intent='excuse_self'` to depart (strictly personal phrasing for solo NPCs — zero `"party"` wording; redact secret destinations to `"an urgent engagement"` in Player Mode). For co-present NPC followers when `leader_excusing_self or leader_excuse_eligible`, render `travel_intent='default'` (accompany leader) vs `'stay_behind'`.
- In `render_zone4_party_and_movement_blocks(...)` (`backend/app/engine/parties.py`, called by `backend/app/engine/context/zone4_ephemeral.py`) and `backend/app/engine/phase4_prose.py` (offline simulation fallback):
  - Normalize single-char cognitions (`established_cognitions or ({character.id: established_cognition} if established_cognition else None)`) in `zone4_ephemeral.py`.
  - When `pre_turn.spatial_intent == "stay"` and one or more actors have `travel_intent == "excuse_self"` (with non-restrained/non-incapacitated stance): suppress the conflicting *"without overriding current room presence"* clause inside `<schedule_pressure>` for those departing actors, and emit an `<excused_departure>` directive instructing Phase 4 to depict them (and non-staying followers) excusing themselves and exiting the scene (with secret destinations redacted to `"an urgent engagement"` in Player Mode). Update `phase4_prose.build_offline_simulated_prose` identically for offline fallback turns.

#### FR-1.3 Phase 5 Deterministic Execution, Node-Anchored `in_transit` Splits & Event Masking
- Thread `prev_world_timestamp: str | None = None`, `turn_elapsed_minutes: int | float = 0`, and `prev_physical_stances: Mapping[str, str] | None = None` into `resolve_phase5_spatial_and_parties(...)` (`backend/app/engine/parties.py`) from `backend/app/engine/clerk/pipeline.py`.
- Re-verify `"excuse_self"` eligibility in `resolve_phase5_spatial_and_parties` against `not player_moved`, effective final physical stance (`c_delta.physical_stance` if `!= "unspecified"` else `prev_physical_stances.get(cid, "unspecified")`, rejecting `"restrained"`/`"incapacitated"`), and Mode 2 state anchored at `prev_world_timestamp` (matching Phase 3 so `turn_elapsed` cannot retroactively cancel a narrated departure).
- Implement `execute_excused_departure_step(...)` in `backend/app/engine/movement.py`:
  - Applies smart catch-up (`_resolve_mode2_resume_after_delay` / active routine target) anchored at `prev_world_timestamp` (falling back to `world_timestamp`), then advances along the Mode 2 route by `max(float(turn_elapsed_minutes), MIN_EFFECTIVE_LEG_MINUTES)` (`0.01m`).
  - Returns updated `location_id`, `MovementPlan` (`in_transit = True` at `start_location_id` or arrived at `waypoints[1]`), and `MovementEvent(kind="excused_departure", ...)`.
- **Node-Anchored `in_transit` NPC-Party Partitioning & Follower Splits:**
  - Because node-anchored `in_transit` keeps the departing leader's `location_id == start_location_id` while `turn_elapsed < leg_duration` (same `location_id` as any staying follower!), `reconcile_parties_strict_colocation` alone would lump them back into one party. Therefore `resolve_phase5_spatial_and_parties` must partition `departing_members` vs `staying_members` explicitly for any NPC party whose leader excuses themselves:
    - Each follower stays behind if `intent == "stay_behind"` OR effective stance in `("restrained", "incapacitated")`; otherwise departs with leader. (Ignore follower `"stay_behind"` when leader did NOT choose `"excuse_self"` and `not player_moved`.)
    - If `len(departing_members) >= 2`: keep/update the departing party with `location_id = stepped_loc` and `movement_plan = stepped_plan`; if `len(staying_members) >= 2`, split staying members into a new NPC party at `start_location_id` (`movement_plan = None`, elected leader); if `len(staying_members) == 1`, that follower becomes solo (`movement_plan = None`).
    - If `len(departing_members) == 1` (only leader departs): dissolve/shrink the old party cleanly and transfer `stepped_plan` onto `updated_char_plans_out[leader_id]`, preserving staying cluster (`>= 2` party with `movement_plan = None`, or solo).
- **Double-Advance Guard & Physical/CARE Consistency in `clerk/pipeline.py`:**
  - Record `excused_departed_party_ids`, `excused_departed_char_ids`, and `excused_in_transit_char_ids` from `resolve_phase5_spatial_and_parties` (or returned delta metadata):
    - Skip `excused_departed_*` IDs in both post-reconcile reroute loops (`parties.py:802, 866`) so `stepped_plan` is never clobbered.
    - Add `excused_departed_*` IDs to `skip_party_ids` / `skip_character_ids` passed to `advance_all_offscreen_movements(...)` (and omit from `delay_check_*`) so departing units never double-tick on Turn N.
    - In `pipeline.py`: treat `cid in excused_in_transit_char_ids` as `location_changed = True` for `resolve_post_turn_physical_state` (stance reset on walking out) and exclude them from `co_present_throughout_ids` witness coupling.
    - Whenever a departing party or solo finishes a leg on Turn N (`stepped_loc != start_location_id`), project CARE smoothly for all departed members (and sync snapshot `current_location_id = stepped_loc`).
- Extend `MovementEventKind` (`backend/app/schemas/party.py` & `frontend/src/types/party.ts`) with `"excused_departure"` and `"auto_extracted_routine"`.
- **Event Masking & Inline Badges:**
  - Never embed final routine stop names/labels inside `"excused_departure"` `note` (reference only immediate visible `next_waypoint` name, or neutral `"<Unit> excused themselves and left."`). Never embed location names inside `"auto_extracted_routine"` `note` (emit strictly count-based `"<Unit> adopted a N-stop daily routine."`).
  - Update `mask_movement_events_for_player(...)` (`backend/app/engine/movement.py`) for `"excused_departure"` (`note = f"{ev.unit_name} excused themselves and left."`) and `"auto_extracted_routine"` (`note = f"{ev.unit_name} adopted a scheduled routine."`) whenever endpoints/waypoints are secret or unreachable.
  - Render `"excused_departure"` inline on `TurnCard.tsx` (with defensive Player-Mode masking via `!unlockLore`) and fix `AgentChangesModal.tsx` `destHidden` ternary (`"excused_departure"` -> `"excused themselves and left."`, `"auto_extracted_routine"` -> `"adopted a scheduled routine."`).

---

### FR-2: Pillar 2 — GM Talk Agentic Routine Tools

#### FR-2.1 Read Tool: `get_movement_plans`
- Register `get_movement_plans` in `GM_TOOL_DEFINITIONS` (`backend/app/engine/gm_tools.py`): optional parameters `unit_query` (filter by character/party name or ID) and `include_routable_locations: bool = True`.
- **Unmasked Source-of-Truth Loading:** Inside `get_movement_plans` and `propose_movement_plan`, load the active-branch world via `repo.get_world(bundle.campaign.world_id, valid_turn_ids=vis.valid_turn_ids, campaign_id=bundle.campaign.id)` and the unmasked active leaf turn via `repo.get_turn_node(bundle.campaign.active_leaf_turn_id)` (using `active_location_id` as the reachability anchor in Player Mode). Never derive `has_hidden_secret_stops` or Mode 2 Dijkstra schedule evaluation from the already-masked `bundle`.
- Returns active-branch `world_timestamp`, `clock_parseable`, `active_location_id`, `unlock_lore`, `parties` (NPC-only parties with masked location/plan/`routine_state` in Player Mode), `solo_characters` (non-player-party NPCs with masked location/plan/`routine_state`), and `routable_locations` (`non_secret_reachable_ids` when `unlock_lore == False`, all locations when `True`).

#### FR-2.2 Proposal Tool: `propose_movement_plan`, Schema & Persistence
- Extend `backend/app/schemas/gm.py` with `GmMovementPlanAction = Literal["set", "clear"]`, `GmMovementPlanProposalDraft`, `GmMovementProposal`, `GmMovementProposalConfirmRequest` (deliberately omitting link override fields `known_secret_links`/`bypass_blocked_links` so Player-Mode requests can never inject overrides), and `movement_proposals: list[GmMovementProposal] = Field(default_factory=list)` on `GmChatMessage`.
- Keep `execute_gm_tool`'s 3-tuple return signature (`tuple[dict[str, Any], list[GmSourceRef], GmCodexProposal | GmMovementProposal | None]`) to preserve backwards compatibility across existing callers; partition emitted proposals inside `run_gm_tool_loop` into `("proposals", ...)` and `("movement_proposals", ...)`. Share `MAX_GM_PROPOSALS_PER_TURN = 3` across both proposal kinds.
- Register `propose_movement_plan` in `GM_TOOL_DEFINITIONS` and document it in `GM_TOOLS_SYSTEM_ADDENDUM` and `_build_synthesis_messages` (`gm_tools.py`).
- Strict validation inside `execute_gm_tool`:
  - Resolve `unit_kind` (`"party" | "character"`) and `unit_id_or_name` against unmasked leaf turn (reject `'user'`, player-party movements if clarifying error, or unknown units).
  - Resolve/validate all destination `location_id`s strictly against allowed routable locations (`non_secret_reachable_ids` in Player Mode; all active-branch locations in GM Mode), clamp `mode` to `"manual"` if `not clock_parseable`, normalize `HH:MM`, sort/dedup `routine_entries`, clamp `dwell_minutes`/`unit_speed_modifier`, and compute `has_hidden_secret_stops` from unmasked live plan in Player Mode.
- SQLite + `.zcc` Persistence:
  - Add `movement_proposals_json TEXT NOT NULL DEFAULT '[]'` to `gm_chat_messages` (`schema.sql` + idempotent `ALTER TABLE` in `schema_init.py`).
  - Update `gm_chat.py` (`_row_to_gm_message`, `list_gm_messages_for_branch`, `get_gm_message`, `list_all_gm_messages`, `append_gm_message_pair`, plus `update_gm_movement_proposal_status` / active-branch lookup).
  - Implement `_remap_gm_movement_proposals_json(raw_json, id_remap)` in `backend/app/services/zcc_campaign_io.py`: remap `unit_id` ONLY when `unit_kind == "character"` (preserve `"party"` `unit_id` verbatim since party IDs are not in `id_remap`), regenerate `proposal["id"]`, remap `routine_entries[*].location_id` and `target_location_ids` (dropping unmapped stops cleanly), and default missing `movement_proposals_json` in legacy `.zcc` archives to `"[]"`.
- Streaming & Reload Masking (`gm_routes.py`):
  - Update empty-response guard to `if not assistant_text and not proposals and not movement_proposals:` with fallback message when `movement_proposals` is populated.
  - Stream `event: movement_proposal` SSE packets and include `movement_proposals` in `done.assistant_message`.
  - In `GET /api/campaigns/{campaign_id}/gm/messages`, dynamically mask persisted `GmMovementProposal` drafts via `mask_gm_movement_proposals_for_player(...)` whenever `unlock_lore == False` (masking/redacting unreachable stops and clearing `draft.rationale` when hidden rooms are involved so toggling GM Mode OFF never leaves leaked prose).

#### FR-2.3 Confirm/Cancel API & `GmMovementProposalCard.tsx`
- Add routes in `backend/app/routers/campaign_routes/gm_routes.py`:
  - `POST /api/campaigns/{campaign_id}/gm/movement-proposals/{proposal_id}/confirm`:
    - Acquire `campaign_turn_gate.lock_for(campaign_id)`.
    - Verify proposal exists on the **active branch** (`404` otherwise) and `status == "pending"` (`409` if already `"confirmed"` or `"cancelled"`).
    - Re-validate submitted draft against live leaf turn (`unlock_lore`, `non_secret_reachable_ids`, `is_world_clock_parseable`), reject `SECRET_ROUTINE_LOCATION_SENTINEL` (`"__secret__"`) with `403`, apply via `repo.update_party_movement_plan` / `repo.update_character_movement_plan` (`KeyError` -> `404`/`409`, `ValueError` -> `422` without raw `str(exc)`), and **only on success** mark proposal `"confirmed"`, returning `{bundle, proposal}`.
  - `PATCH /api/campaigns/{campaign_id}/gm/movement-proposals/{proposal_id}`: mark `"cancelled"` on active branch.
- Frontend `GmMovementProposalCard.tsx` rendered inside `GmTalkDrawer.tsx` (`gmTalk` hook in `useGmTalk.ts` calling `onCampaignBundleChange?.(res.bundle)` on confirm, wired via `ChatStage.tsx` / `chatHelpers.tsx` / `App.tsx` with all new `GmTalkDrawerProps` optional):
  - Reset local edit state on `useEffect(..., [proposal.id, proposal.draft])` so GM-Mode toggle reload immediately clears stale state.
  - Supports inline editing of **Mode** (`routine` / `manual` / `clear`), **Stops** (`RoutineStopsEditor` for Mode 2; destination picker/list for Mode 1), **Speed**, **Dwell / Loop**, client-side `detectRoutineOverlapWarnings`, Player-Mode warning when `has_hidden_secret_stops`, **Confirm & Apply**, **Cancel**, and **Open Party Modal**.

---

### FR-3: Pillar 3 — Optional Constrained LLM Routine Extraction

#### FR-3.1 Acyclic Extraction Engine (`backend/app/engine/routine_extractor.py`)
- Register `app.engine.routine_extractor` in `backend/tach.toml` with `depends_on = ["app.config", "app.engine.llm_client", "app.engine.movement", "app.engine.telemetry", "app.prompts", "app.providers", "app.security", "app.schemas"]` (grant `app.engine.routine_extractor` to `app.engine.clerk` and `app.routers`).
- Expose `suggest_unit_movement_plan(...)` and `extract_party_routine_from_turn(...)` using Clerk-profile structured completion (`complete_structured(..., required_properties=list(schema_cls.model_fields.keys()))`), constrained allowlist filtering (`location_id` matched strictly against `allowed_location_ids`), `HH:MM` normalization/deduplication/sorting, clamping of speed (`[0.25, 10.0]`) & dwell (`[0, 10080]`), Mode 1 fallback on unparseable clocks, `ToolsUnsupportedError` / relay disconnect propagation for interactive Magic Wand vs non-fatal fallback handling, and deterministic offline fallback.

#### FR-3.2 On-Demand Magic Wand ("Suggest Route/Routine")
- **In-Campaign Endpoint:** `POST /api/campaigns/{campaign_id}/movement-plan/suggest` (`crud_and_state.py` / `schemas_and_gate.py`): supports `"party"` and `"character"` (including unsaved `+ Create NPC Party` `member_ids`), scoped strictly to `non_secret_reachable_ids` anchored at `active_location_id` in Player Mode vs all active-branch locations in GM Mode, returning Mode 2 on parseable clocks or Mode 1 on custom calendars (never mutates DB).
- **Pre-Campaign Endpoint (`NewCampaignModal` Step 3):** `POST /api/worlds/{world_id}/movement-plan/suggest` (`backend/app/routers/worlds.py`):
  - Enforces exact Step 3 spawn-pool contract: `allowed_ids = {starting_loc.id} | {l.id for l in world.locations if l.is_character_starting_location}` (`422` if `len(allowed_ids) < 2`), AND requires `is_world_clock_parseable(world.global_rules.starting_timestamp)` (`422` on custom-calendar worlds because Step 3 & `create_campaign` strictly support Mode 2 `StartingRoutineSpec`).
  - Enforces `owner_id=current_user.id` on `repo.get_world` and every `repo.get_character` lookup (no cross-user IDOR), binds `relay_user_context` / `relay_tab_context`, and maps `RelayUnavailableError` (`503`), `RelayRemoteError` (`502`), `ContentFilterBlockedError` (`422`).
- **Frontend UI (Sparkles Magic Wand with `--accent-amber` / `--accent-violet`, never red):**
  - `MovementPlanEditor.tsx` (optional `onSuggest` prop, `disabledAll` includes `suggesting`, request-token guard against stale async overwrite, updates `nextAddStopId`, clears transient suggest state on `syncSignature` change).
  - `PartyManagementModal.tsx` (`+ Create NPC Party` adds `npcBuilderMovementPlan` draft state + inline inspectable/editable preview/stops + Clear Draft button, auto-unchecks/disables `npcBuilderInheritRoute` when explicit draft is present, passes `movement_plan` to `onCreateNpcParty`, resets cleanly on close/room change; optional `campaignId` / `onSuggestMovementPlan`).
  - `NewCampaignModal.tsx` Step 3 (gated on `canConfigureStartingRoutines`, `preferred_mode: "routine"`, optional `onSuggestMovementPlan` prop across all **3** Step 3 routine surfaces: inline NPC party builder, saved draft NPC party cards, and solo character rows; resets transient suggest state on world/builder changes).

#### FR-3.3 Opt-In Phase 5 Clerk Routine Extraction
- Add `auto_extract_party_routines: bool = False` to `WorldGlobalRules` & `CANONICAL_WORLD_GLOBAL_RULE_KEYS` (`backend/app/schemas/world.py`), `CampaignWorldSettings` (`backend/app/schemas/turn.py`), `CampaignWorldSettingsPatchRequest` (`backend/app/routers/campaign_routes/schemas_and_gate.py`), `schema.sql:324`, `campaigns.py`, `crud_and_state.py`, `frontend/src/types/{world,turn}.ts`, and all 6 touchpoints in `WorldInspectorModal.tsx` (specifically including line `1635` `unlock_lore` save payload!).
- Inside `backend/app/engine/clerk/pipeline.py`:
  - Initialize `auto_extract_enabled` cleanly alongside `gm_unlocked_spatial`.
  - Compute `newly_npc_party_ids = {pid in event_delta.formed_party_ids if pid is non-user party} | {pid in event_delta.updated_party_ids if pid is non-user party and USER_PARTY_MEMBER_ID in prior_by_id[pid].member_ids}` (capturing `/party leave` and `stay_behind` splits that reuse `party.id`).
  - **AFTER** `advance_all_offscreen_movements`, if `auto_extract_enabled` and `newly_npc_party_ids` contains an un-planned NPC party (`movement_plan is None`), invoke `extract_party_routine_from_turn(...)` inside `telemetry_phase_scope("phase5_clerk", ...)` bounded to `non_secret_reachable_ids` (anchored at `new_location_id`) when `not gm_unlocked_spatial` or all locations when `gm_unlocked_spatial`. Swallows non-fatal LLM/relay errors cleanly, attaches valid extracted plan anchored at `party.location_id`, and emits `MovementEvent(kind="auto_extracted_routine", ...)` with count-based spoiler-safe note.

---

## 4. Acceptance Criteria Summary
1. Eligible overdue co-located solo NPCs & NPC-party leaders (`late_by_minutes >= 15`) unlock `"excuse_self"` in Phase 3; normal stay turns have zero `travel_intent` schema bloat; restrained/incapacitated, `/choice`, `/party invite`, player-party, and follower NPCs never unlock `"excuse_self"`.
2. When `"excuse_self"` is chosen, Phase 4 narrates a spoiler-safe departure and Phase 5 immediately vacates the unit from `Here` even on `0m` turns, splits staying/restrained followers cleanly under Model 1 despite node-anchored `in_transit`, prevents Turn N double-advance, and emits masked `"excused_departure"` telemetry across `TurnCard` and `AgentChangesModal`.
3. GM Talk `get_movement_plans` & `propose_movement_plan` enforce unmasked-source evaluation + Player-Mode redaction live, on reload (`GET /gm/messages`), and on confirm (`409` idempotency, lock safety, `403` sentinel block, no link overrides), and round-trip `.zcc` v2 exports/imports (preserving party `unit_id`s).
4. Magic Wand **"Suggest Route/Routine"** (`Clerk`) works across `MovementPlanEditor`, `+ Create NPC Party`, and `NewCampaignModal` Step 3 (`canConfigureStartingRoutines`) without leaking unflagged/secret locations or cross-user characters.
5. `auto_extract_party_routines` defaults to `False`, adds zero LLM calls on turns without newly formed/converted NPC parties, catches both `formed_party_ids` and player-party split conversions, runs after `advance_all_offscreen_movements`, and logs count-based `auto_extracted_routine` events.
6. `mechanicsCatalog.ts` (`spatial-parties` + `gm-neuromancer`), backend (`ruff`, `tach`, `pytest`), frontend (`mechanics:export`, `arch:check`, `css:audit`, `build`, `vitest`), and `scripts/generate_arch_docs.py --check` all pass.
