---
feature: narrative-routines
epic: offscreen-movement-and-routines
github_issue: 4
target_version: TBD
document_type: plan
status: draft
last_updated: 2026-12-02
---

# Implementation Plan — Narrative Routine Intent & Excused Departures

**Epic:** [Off-Screen Movement & Routines](../../epics/offscreen-movement-and-routines.md)  
**GitHub Issue:** [#4](https://github.com/diegolima/CyberCantina/issues/4)

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/narrative-routines` (`feat/narrative-routines`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

## Stage 1: Backend Leaf Schemas, DB Migration, `tach.toml` & Core Excused Departure Engine
- [x] Extend `backend/app/schemas/character.py`:
  - Expand `TravelIntent` to `Literal["default", "stay_behind", "follow_player", "excuse_self"]` and update `CognitionBlock._coerce_travel_intent`
- [x] Extend `backend/app/schemas/party.py`:
  - Expand `MovementEventKind` with `"excused_departure"` and `"auto_extracted_routine"`
  - Add `EXCUSED_DEPARTURE_MIN_LATE_MINUTES = 15`
- [x] Extend `backend/app/schemas/gm.py`:
  - Add `GmMovementPlanAction = Literal["set", "clear"]`, `GmMovementPlanProposalDraft`, `GmMovementProposal`, `GmMovementProposalConfirmRequest` (deliberately omitting link overrides `known_secret_links`/`bypass_blocked_links`), and `movement_proposals: list[GmMovementProposal] = Field(default_factory=list)` on `GmChatMessage`
- [x] Extend `backend/app/schemas/world.py` & `backend/app/schemas/turn.py`:
  - Add `auto_extract_party_routines: bool = False` to `WorldGlobalRules`, `CANONICAL_WORLD_GLOBAL_RULE_KEYS` (`world.py`), and `CampaignWorldSettings` (`turn.py`)
- [x] Add `movement_proposals_json TEXT NOT NULL DEFAULT '[]'` and `auto_extract_party_routines` default inside `world_settings_json` in `backend/app/db/schema.sql`, idempotent column migration in `backend/app/db/repos/schema_init.py`, and `auto_extract_party_routines` carry-over in `backend/app/db/repos/campaigns.py`
- [x] Update `backend/tach.toml`:
  - Register `app.engine.routine_extractor` with `depends_on = ["app.config", "app.engine.llm_client", "app.engine.movement", "app.engine.telemetry", "app.prompts", "app.providers", "app.security", "app.schemas"]`
  - Add `"app.engine.routine_extractor"` to `app.engine.clerk` and `app.routers` (`depends_on`), and add `"app.engine.parties"` to `app.engine.gm_tools`
- [x] Implement core excused-departure helpers in `backend/app/engine/movement.py` and `backend/app/engine/parties.py`:
  - Update `execute_excused_departure_step(...)` in `movement.py`: smart catch-up anchored at `prev_world_timestamp` + step by `max(float(turn_elapsed_minutes), MIN_EFFECTIVE_LEG_MINUTES)` + emit `"excused_departure"` event (never embedding final destination names/labels in `note`)
  - Update `mask_movement_events_for_player(...)` in `movement.py` for `"excused_departure"` (`"<Unit> excused themselves and left."`) and `"auto_extracted_routine"` (`"<Unit> adopted a scheduled routine."`)
  - Update `resolve_character_travel_intent_enum(...)` in `parties.py` keeping 3 positional args backwards-compatible + keyword-only options (returning `["default", "excuse_self"]` for eligible overdue solo/NPC-leader `late_by_minutes >= 15`, `["default", "stay_behind"]` ONLY for co-present followers when `leader_excusing_self or leader_excuse_eligible`, `None` otherwise)
  - Update `render_cognition_party_context(...)` & `render_zone4_party_and_movement_blocks(...)` in `parties.py` (remove `spatial_intent != "stay"` gate; personal solo framing; suppress conflicting `<schedule_pressure>` room hold when departing; emit `<excused_departure>` with secret target redaction)
  - Update `resolve_phase5_spatial_and_parties(...)` in `parties.py`: accept `prev_world_timestamp`, `turn_elapsed_minutes`, and `prev_physical_stances`; resolve effective stance before split; partition departing vs staying NPC-party members explicitly BEFORE/independently of `reconcile_parties_strict_colocation` (supporting node-anchored `in_transit` splits cleanly); ignore follower `"stay_behind"` if leader didn't choose `"excuse_self"` and `not player_moved`; skip `excused_departed_*` IDs in both post-reconcile reroute loops (`L802`, `L866`) and return `excused_departed_party_ids`, `excused_departed_char_ids`, `excused_in_transit_char_ids`
- [x] Verify Stage 1: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and core movement/party tests pass

## Stage 2: Cognition Ordering, Phase 4/Clerk Pipeline, `routine_extractor.py`, GM Chat & `.zcc`
- [x] Implement `backend/app/engine/routine_extractor.py`:
  - Pydantic v2 schema with `required_properties=list(schema_cls.model_fields.keys())`
  - `suggest_unit_movement_plan(...)` and `extract_party_routine_from_turn(...)` using Clerk profile, strict `allowed_location_ids` filtering, `HH:MM` normalization/deduplication/sorting, `ToolsUnsupportedError`/relay propagation or non-fatal fallback handling, and deterministic offline fallback
- [x] Update `backend/app/engine/choices.py`: dynamically adapt `travel_intent` schema description when `player_moving=False` or `"excuse_self"` is present
- [x] Update `backend/app/engine/cognition/heuristics.py` & `backend/app/engine/cognition/runner.py`:
  - Add `travel_intent: TravelIntent = "default"` to `PriorCognitionCue` and render departure status inside `prior_cues_section`
  - Sort eligible overdue NPC-party leaders ahead of followers in sequential multi-char runs (preserving `choice_target_ids` order), call `resolve_character_travel_intent_enum(...)` on stay turns too, and pass `leader_excusing_self` / `leader_excuse_eligible` to followers
- [x] Update `backend/app/engine/context/zone4_ephemeral.py` & `backend/app/engine/phase4_prose.py`:
  - Normalize single-char cognitions (`established_cognitions or ({character.id: established_cognition} if established_cognition else None)`) at `L762`
  - Add offline `"excuse_self"` prose fallback in `phase4_prose.build_offline_simulated_prose`
- [x] Update `backend/app/engine/clerk/pipeline.py` & `backend/app/routers/campaign_routes/turn_streaming.py`:
  - Initialize `auto_extract_enabled` alongside `gm_unlocked_spatial`
  - Pass `prev_world_timestamp`, `turn_elapsed_minutes`, and `prev_physical_stances` to `resolve_phase5_spatial_and_parties(...)`
  - Skip `excused_departed_*` IDs inside `advance_all_offscreen_movements(...)` (omitting from `delay_check_*`); treat `excused_in_transit_char_ids` as `location_changed=True` in `resolve_post_turn_physical_state` and exclude them from `co_present_throughout_ids` witness coupling; project CARE + snapshot locations for departed party members reaching `waypoints[1]`
  - **AFTER** `advance_all_offscreen_movements`, when `auto_extract_enabled` is `True`: collect `newly_npc_party_ids` (`formed_party_ids` non-user + former-player `updated_party_ids` conversions with `movement_plan is None`), invoke `extract_party_routine_from_turn(...)` inside `telemetry_phase_scope("phase5_clerk", ...)` bounded to `non_secret_reachable_ids` (anchored at `new_location_id`) when `not gm_unlocked_spatial` or all rooms when `gm_unlocked_spatial`, swallow non-fatal LLM/relay errors cleanly, attach validated plan, and emit count-based spoiler-safe `MovementEvent(kind="auto_extracted_routine", ...)`
- [x] Update `backend/app/db/repos/gm_chat.py` & `backend/app/services/zcc_campaign_io.py`:
  - Persist/read/update `movement_proposals_json` across `_row_to_gm_message`, `list_gm_messages_for_branch`, `get_gm_message`, `list_all_gm_messages` (`L297`), `append_gm_message_pair`, `attach_gm_movement_proposal`, and active-branch/pending-aware status updater
  - Implement `_remap_gm_movement_proposals_json` (remapping `unit_id` ONLY for `unit_kind == "character"`, preserving `"party"` `unit_id` verbatim, remapping location IDs safely, defaulting legacy `.zcc` `movement_proposals_json` to `"[]"`) and update export SELECT + import INSERT
- [x] Verify Stage 2: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and Phase 3/4/5/Clerk/`.zcc` tests pass

## Stage 3: GM Talk Tools, Confirm/Cancel Routes, World Settings & Magic Wand Suggest API
- [x] Extend `backend/app/engine/gm_tools.py` & `backend/app/engine/gm_talk.py`:
  - Keep `execute_gm_tool`'s 3-tuple return signature (`GmCodexProposal | GmMovementProposal | None`) cleanly sharing `MAX_GM_PROPOSALS_PER_TURN = 3`; partition in `run_gm_tool_loop` into `("proposals", ...)` and `("movement_proposals", ...)`
  - Add `get_movement_plans` & `propose_movement_plan` tools + `GM_TOOLS_SYSTEM_ADDENDUM` + `_build_synthesis_messages` + `describe_gm_tool_status`; load unmasked leaf turn + active-branch world (`repo.get_world(..., valid_turn_ids=..., campaign_id=...)`) before computing `has_hidden_secret_stops`, Mode 2 `evaluate_routine_schedule_state`, and Player-Mode redaction
  - Add `mask_gm_movement_proposals_for_player(...)` (redacting secret stops AND `draft.rationale` when `unlock_lore == False`)
- [x] Extend `backend/app/routers/campaign_routes/gm_routes.py`:
  - Update empty-text guard (`if not assistant_text and not proposals and not movement_proposals:`), emit `movement_proposal` SSE events, pass `assistant_movement_proposals` to `append_gm_message_pair`, and mask persisted proposals on `GET /api/campaigns/{campaign_id}/gm/messages` when `not unlock_lore`
  - Add `POST /api/campaigns/{campaign_id}/gm/movement-proposals/{proposal_id}/confirm` (acquire `campaign_turn_gate.lock_for(campaign_id)`, verify active-branch + `status == "pending"` (`409` otherwise), reject `SECRET_ROUTINE_LOCATION_SENTINEL` (`403`), call `update_party_movement_plan`/`update_character_movement_plan` cleanly BEFORE marking `"confirmed"`, return `{bundle, proposal}` without leaking `str(exc)`) and `PATCH /api/campaigns/{campaign_id}/gm/movement-proposals/{proposal_id}`
- [x] Extend `backend/app/routers/campaign_routes/schemas_and_gate.py`, `crud_and_state.py`, and `backend/app/routers/worlds.py`:
  - Add `auto_extract_party_routines: bool | None = None` to `CampaignWorldSettingsPatchRequest` and wire persistence in `update_campaign_world_settings`
  - Add `POST /api/campaigns/{campaign_id}/movement-plan/suggest` (anchored at active leaf turn's `active_location_id`, `non_secret_reachable_ids` vs all locations, `owner_id` check, Mode 2 or Mode 1 fallback on custom clock, Clerk profile + relay handling)
  - Add `POST /api/worlds/{world_id}/movement-plan/suggest` (enforces `owner_id=current_user.id` on `get_world` and every `member_ids` `get_character`, enforces `len(spawn_pool) >= 2` AND `is_world_clock_parseable` (`422` otherwise) strictly for Mode 2 Step 3, binds relay context & maps `RelayUnavailableError`/`RelayRemoteError`/`ContentFilterBlockedError`)
- [x] Verify Stage 3: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and API/GM-tool/masking/IDOR tests pass

## Stage 4: Frontend Types, API Clients, Turn/Agent Badges, World Settings & `GmMovementProposalCard`
- [x] Update frontend TypeScript contracts & API clients:
  - `frontend/src/types/party.ts`: add `"excuse_self"` to `TravelIntent`, `"excused_departure"` & `"auto_extracted_routine"` to `MovementEventKind`, and suggest types
  - `frontend/src/types/gm.ts`: add `GmMovementPlanProposalDraft`, `GmMovementProposal`, `GmMovementProposalConfirmRequest`, and `movement_proposals?: GmMovementProposal[]` on `GmChatMessage`
  - `frontend/src/types/{turn,world}.ts`: add `auto_extract_party_routines?: boolean` on `CampaignWorldSettings` & `WorldGlobalRules`
  - `frontend/src/api/{gm,campaigns,worlds}.ts`: add `onMovementProposal` SSE callback + `movement_proposal` case, `confirmGmMovementProposal`, `cancelGmMovementProposal`, `suggestCampaignMovementPlan`, `suggestWorldMovementPlan` (all using `encodeURIComponent`)
- [x] Update `frontend/src/utils/movementHelpers.ts` (pure downward-only): add `getExcusedDepartureEventsFromTurn` & `getAutoExtractedRoutineEventsFromTurn`
- [x] Update `frontend/src/components/chat/TurnCard.tsx` and `frontend/src/components/inspector/AgentChangesModal.tsx`:
  - Render inline `"excused_departure"` pill on `TurnCard.tsx` with Player-Mode defensive masking when `!unlockLore`
  - Fix `AgentChangesModal.tsx:689-702` `destHidden` ternary for `"excused_departure"` and `"auto_extracted_routine"` so notes are not overwritten by `"is moving off-screen."`
- [x] Create `frontend/src/components/chat/GmMovementProposalCard.tsx` & wire through `useGmTalk.ts`, `chatHelpers.tsx`, `ChatStage.tsx`, `GmTalkDrawer.tsx`, and `App.tsx`:
  - Add `confirmMovementProposal`, `cancelMovementProposal`, and `updateMovementProposalInMessage` in `useGmTalk.ts` (calling `onCampaignBundleChange?.(res.bundle)`)
  - Pass optional `onOpenPartyModal` (`App.tsx` -> `ChatStageProps` in `chatHelpers.tsx` -> `ChatStage.tsx` calling `gmTalk.minimize()` before opening), plus optional spatial/world props (`visibleLocations`, `visibleEdges`, `revealedEdgeIds`, `visitedLocationIds`, `activeLocationId`, `worldTimestamp`, `parties`, `characterStates`) on `GmTalkDrawerProps`
  - Inside `GmMovementProposalCard.tsx`: reset local edit state via `useEffect(..., [proposal.id, proposal.draft])`, filter destinations with `computeNonSecretReachableLocationIds`, embed `RoutineStopsEditor` (Mode 2) / waypoint editor (Mode 1) / Clear summary, overlap warnings, hidden-stop Player-Mode warning, `Confirm & Apply`, `Cancel`, and `Open Party Modal`
- [x] Update `frontend/src/components/world/WorldInspectorModal.tsx`:
  - Wire `auto_extract_party_routines` across all **6** touchpoints (initial `globalRules`, `campaignAutoExtractPartyRoutines` state, `useEffect` sync, `syncStateFromSavedWorld`, `handleSave`, AND `unlock_lore` toggle at line `1635`)
- [x] Verify Stage 4: `npm --prefix frontend run arch:check && npm --prefix frontend run build`

## Stage 5: Frontend Magic Wand ("Suggest Route/Routine"), CSS & In-App Mechanics Sync
- [x] Update `frontend/src/components/party/MovementPlanEditor.tsx`:
  - Add optional `onSuggest?: (preferredMode: MovementPlanMode) => Promise<MovementPlanSuggestResponse>`, Sparkles Magic Wand button (`--accent-amber`/`--accent-violet`, included in `disabledAll = isLocked || saving || suggesting`), request-token stale-async guard, `nextAddStopId` update on Mode 1 suggest, and clear `suggestRationale`/`suggestError` on `syncSignature` change
- [x] Update `frontend/src/components/party/PartyManagementModal.tsx` & `frontend/src/App.tsx`:
  - Thread optional `campaignId` / `onSuggestMovementPlan` from `App.tsx` to `PartyManagementModal`
  - Wire `onSuggest` on existing NPC-party & solo `MovementPlanEditor` instances
  - Add `npcBuilderMovementPlan`, inline draft preview/editor (`RoutineStopsEditor` for Mode 2 / waypoint summary + Clear Draft for Mode 1), `npcBuilderInheritRoute` auto-uncheck/disable when draft exists, and `movement_plan` submit inside `+ Create NPC Party` (reset cleanly on close/room change)
- [x] Update `frontend/src/components/NewCampaignModal.tsx` (and `AppModals.tsx` if wiring callback):
  - Add Sparkles Magic Wand (`canConfigureStartingRoutines` gated, `preferred_mode: "routine"`, optional `onSuggestMovementPlan` prop) across all **3** Step 3 routine sections: inline NPC party builder, saved `draftNpcParties` cards, and `soloCharacters` rows; clear transient suggest state on `handleWorldChange` and `resetNpcBuilder`
- [x] Add modular CSS in `frontend/src/styles/{05-composer-and-slash,13-parties-and-map-search,15-responsive}.css` (GM movement proposal card styles in `05-composer-and-slash.css` + mobile rules in `15-responsive.css`; `.turn-departure-pill` and Magic Wand suggest controls in `13-parties-and-map-search.css`; zero `!important`)
- [x] Update **both** `spatial-parties` (`L1069-1146`) and `gm-neuromancer` (`L1776-1831`, incl. `relatedTopicIds`) in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and run `npm --prefix frontend run mechanics:export`
- [x] Verify Stage 5: `npm --prefix frontend run css:audit && npm --prefix frontend run arch:check && npm --prefix frontend run build && npm --prefix frontend test`

## Stage 6: Verification Matrix & Planned Merge-Time Docs
- [x] Author comprehensive backend test suite in `backend/tests/test_narrative_routines.py`:
  - `"excuse_self"` Phase 3 enum gating (eligible `>= 15m` solo & NPC leader vs `< 15m`, normal stay-turn `None`, `restrained`/`incapacitated`, `/choice`, `/party invite`, player moving, player-party companion, follower NPC) and dynamic `choices.py` description
  - Multi-character Phase 3 cognition ordering (leader evaluated before follower, `PriorCognitionCue.travel_intent` propagated), live Phase 4 `<excused_departure>` directive + single-char normalization, and Phase 5 execution (`0m` turn vacates room cleanly, `excused_departed_*` skipped in reroute loops & `advance_all_offscreen_movements`, node-anchored `in_transit` split with restrained/`stay_behind` followers, stance reset + witness exclusion on `excused_in_transit_char_ids`, masked `"excused_departure"` telemetry)
  - GM Talk `get_movement_plans` & `propose_movement_plan` (unmasked leaf lookup in Player Mode accurately flagging `has_hidden_secret_stops`, empty-text proposal SSE persistence, reload redaction incl. `rationale` when GM Mode toggles OFF, `confirm` lock/branch/`409`/sentinel `403`/disbanded error guards, `.zcc` v2 remapping preserving `party` `unit_id`s and remapping `character` `unit_id`s)
  - Magic Wand suggest (`/api/campaigns/{id}/movement-plan/suggest` Player Mode vs GM Mode + custom-calendar Mode 1 fallback; `/api/worlds/{id}/movement-plan/suggest` strict spawn-pool boundary, `owner_id` IDOR check on `member_ids`, custom-calendar & `< 2` spawn `422`), strict allowlist filtering hallucinated rooms/bad times
  - `auto_extract_party_routines`: `False` default triggers zero extra Clerk calls; `True` fires ONLY on newly formed/converted NPC parties (`formed_party_ids` AND former-player `updated_party_ids` splits/leaves), runs AFTER `advance_all_offscreen_movements`, respects Player-Mode reachability, emits count-based `auto_extracted_routine` event
- [x] Author comprehensive frontend test suite in `frontend/src/components/__tests__/narrativeRoutinesUi.test.tsx`:
  - `"excuse_self"`, `"excused_departure"` / `"auto_extracted_routine"` badge helpers, `TurnCard` Player-Mode fallback, and `AgentChangesModal` `destHidden` rendering
  - `GmMovementProposalCard` (`pending`, `confirmed`, `cancelled`, `useEffect` reset, hidden-stop warning, `RoutineStopsEditor` integration) inside `GmTalkDrawer`
  - `WorldInspectorModal` `auto_extract_party_routines` toggle + `unlock_lore` immediate save preservation
  - `MovementPlanEditor`, `PartyManagementModal` (`+ Create NPC Party` draft + `npcBuilderInheritRoute`), and `NewCampaignModal` Step 3 Magic Wand across all 3 sections
- [x] Run full verification suite after final edit:
  - Backend: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check && .venv/bin/pytest tests`
  - Frontend: `npm --prefix frontend run mechanics:export && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - Architecture docs: `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [ ] **Planned Merge-Time Documentation Updates** *(deferred until merge to keep parallel worktrees conflict-free)*:
  - `docs/epics/offscreen-movement-and-routines.md`: mark Feature #4 row `completed`, link `docs/features/<semver>-narrative-routines/FRD.md`, record newly settled invariants.
  - `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: document the Step 3 Daily Routine Magic Wand ("Suggest Route/Routine") and World Settings opt-in party routine extraction toggle.
  - `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: document autonomous excused departures (`late_by_minutes >= 15`), companion vs. follower behavior, GM Talk `get_movement_plans` / `propose_movement_plan` cards, Magic Wand drafting, and opt-in `auto_extract_party_routines`.
  - `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: document inline `"excused_departure"` turn badges and `auto_extracted_routine` telemetry inside Agent Changes.
