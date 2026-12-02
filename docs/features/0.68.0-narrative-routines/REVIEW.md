---
feature: narrative-routines
epic: offscreen-movement-and-routines
github_issue: 4
target_version: 0.68.0
document_type: review
status: completed
last_updated: 2026-12-02
---

# Pre-Implementation Review — Narrative Routine Intent & Excused Departures

**Epic:** [Off-Screen Movement & Routines](../../epics/offscreen-movement-and-routines.md)  
**GitHub Issue:** [#4](https://github.com/diegolima/CyberCantina/issues/4)  

---

## Traps, Edge Cases & Planned Mitigations

### 1. `spatial_intent == "stay"` Gating, Schema Bloat & 3-Arg Backwards Compatibility
- **Trap:** `cognition/runner.py:546-552`, `cognition/heuristics.py:330`, and `parties.py:1843` currently suppress `travel_intent` whenever `pre_turn.spatial_intent == "stay"`, while `choices.py:243` hardcodes *"when player movement occurs this turn"* and existing tests (`tests/test_parties.py:400`) invoke `resolve_character_travel_intent_enum(char_id, parties, loc_id)` with 3 positional args.
- **Mitigation:**
  - Keep `resolve_character_travel_intent_enum`'s 3 positional arguments untouched and add keyword-only options (`player_moving=True`, etc.).
  - Remove the `spatial_intent != "stay"` gate around `resolve_character_travel_intent_enum` and `render_cognition_party_context` so `stay` turns return `["default", "excuse_self"]` for eligible overdue solo/NPC-leaders, `["default", "stay_behind"]` ONLY for co-present followers when `leader_excusing_self or leader_excuse_eligible`, and `None` otherwise (zero schema bloat on normal turns).
  - Adapt the `travel_intent` field description in `choices.py` dynamically when `player_moving=False` or `"excuse_self"` is present, and re-verify eligibility deterministically in Phase 5.

### 2. Turn-Start Anchor, `0m` Short-Turn Desync, Double-Advance & `in_transit` Side Effects
- **Trap A (Timestamp Drift):** Phase 3 checks overdue eligibility at `current_timestamp`, whereas Phase 5 runs after advancing to `new_timestamp` (`resolve_phase5_spatial_and_parties` currently doesn't even receive `prev_world_timestamp` or `turn_elapsed_minutes`). Advancing past a subsequent stop that matches `start_location_id` could silently cancel a narrated departure!
- **Trap B (`0m` Desync & Double Advance):** A `0m` exchange would leave the unit in `Here` unless stepped by `MIN_EFFECTIVE_LEG_MINUTES`, while calling `reroute_movement_plan_after_relocation` (`parties.py:802, 866`) or `advance_all_offscreen_movements` (`pipeline.py:1959`) afterward would clobber/double-step the unit.
- **Trap C (`in_transit` Presence Side Effects):** An excused character entering `in_transit = True` keeps `resolved_end_locs[cid] == active_location.id`, which falsely marks `location_changed = False` at `pipeline.py:1758` (skipping motion stance reset) and puts them into `co_present_throughout_ids` at `pipeline.py:1862`.
- **Mitigation:**
  - Thread `prev_world_timestamp`, `turn_elapsed_minutes`, and `prev_physical_stances` into `resolve_phase5_spatial_and_parties`. Anchor `"excuse_self"` re-check & smart catch-up on `prev_world_timestamp` and step by `max(float(turn_elapsed_minutes), MIN_EFFECTIVE_LEG_MINUTES)`.
  - Return `excused_departed_party_ids`, `excused_departed_char_ids`, and `excused_in_transit_char_ids`; skip departed units in both `parties.py` reroute loops AND `advance_all_offscreen_movements` (`skip_*`); treat `excused_in_transit_char_ids` as `location_changed=True` in `resolve_post_turn_physical_state` and exclude them from `co_present_throughout_ids`.

### 3. Node-Anchored `in_transit` Follower Split, Multi-Cognition Ordering & Zone 4 Conflict
- **Trap A (`reconcile_parties_strict_colocation` Re-Merges Split Units):** Under node-anchored `in_transit`, a departing leader stays at `location_id = start_location_id` while `turn_elapsed < leg_duration`—the **exact same `location_id`** as a staying/restrained follower! Because `reconcile_parties_strict_colocation` clusters strictly by `member_locations`, it would never split them!
- **Trap B (Order, `PriorCognitionCue` & Stance Timing):** Followers running before their leader in `runner.py` (or without `PriorCognitionCue.travel_intent`) lack the leader's departure signal, and `resolve_post_turn_physical_state` runs at `pipeline.py:1753` *after* `parties.py`. Meanwhile, `<schedule_pressure>` in `parties.py:1969` actively fights departure unless suppressed, and `zone4_ephemeral.py:762` misses single-char `established_cognition` normalization.
- **Mitigation:**
  - Partition `departing_members` vs `staying_members` explicitly inside `resolve_phase5_spatial_and_parties` (checking pre/post effective physical stance and follower `stay_behind`, while ignoring follower `stay_behind` if leader didn't actually choose `excuse_self`) rather than delegating `in_transit` splits solely to `reconcile_parties_strict_colocation`.
  - Add `travel_intent` onto `PriorCognitionCue`, sort eligible overdue NPC-party leaders before their followers in `runner.py:721`, suppress conflicting `<schedule_pressure>` room-hold instructions and emit `<excused_departure>` inside `render_zone4_party_and_movement_blocks` (+ `phase4_prose.py` fallback + `zone4_ephemeral.py` single-char normalization).

### 4. End-to-End Player-Mode Spoiler Redaction (Live, Masked `bundle`, Reload & UI)
- **Trap A (Masked `bundle` False Negative):** In `gm_tools.py`, `bundle` is ALREADY masked when `unlock_lore == False` — Mode 1 secret stops are stripped, Mode 2 secret stops are `"__secret__"` (bypassing Dijkstra lead-time calculation), and improvised campaign edges are omitted unless `repo.get_world(..., valid_turn_ids=..., campaign_id=...)` is called.
- **Trap B (`MovementEvent.note` & `AgentChangesModal` / `TurnCard` Leaks):**
  - If `"excused_departure"` `note` embeds a final secret stop name beyond a public first hop, `mask_movement_events_for_player` misses it.
  - Conversely, `AgentChangesModal.tsx:698-702` overwrites `ev.note` with `"<Unit> is moving off-screen."` whenever `destHidden` is true—erasing `"excused themselves and left."` and `"adopted a scheduled routine."`!
  - `TurnCard.tsx:1368` renders `ev.note` verbatim if saved while GM Mode was ON and later viewed in Player Mode.
- **Trap C (Proposal Reload / Confirm Exploits):** Toggling GM Mode OFF after receiving a proposal leaves unmasked stops/rationale in SQLite or `GmMovementProposalCard` local state; double-confirming, confirming off-branch proposals, passing `"__secret__"` sentinel, injecting link overrides, or racing an in-flight turn can corrupt state.
- **Mitigation:**
  - Load unmasked leaf turn + active-branch world (`valid_turn_ids=vis.valid_turn_ids, campaign_id=...`) inside `get_movement_plans` & `propose_movement_plan` before masking output.
  - Keep `"excused_departure"` notes free of final stop names (`mask_movement_events_for_player` masks to `"<Unit> excused themselves and left."`) and `"auto_extracted_routine"` strictly count-based (`"<Unit> adopted a N-stop daily routine."`), update `AgentChangesModal.tsx:698-702`'s `destHidden` mapping, and add `!unlockLore` defensive masking in `TurnCard.tsx`.
  - Mask persisted `GmMovementProposal` stops + `draft.rationale` on `GET /gm/messages` when `unlock_lore == False`, reset `GmMovementProposalCard` local state via `useEffect(..., [proposal.id, proposal.draft])`, and harden `confirm` with `campaign_turn_gate`, active-branch + `status == "pending"` (`409`), sentinel `403` guard, no override fields on `GmMovementProposalConfirmRequest`, and mutate-before-confirm.

### 5. `.zcc` v2 Remapping (`party_id` Preservation & Legacy Compatibility)
- **Trap:** `_remap_party_dict` (`zcc_campaign_io.py:659-671`) preserves `party.id` verbatim (`party_id`s are NOT in `id_remap`). Remapping `proposal["unit_id"]` unconditionally via `id_remap` would drop every party proposal on `.zcc` import! Also `gm_chat.py:297` (`list_all_gm_messages`) enumerates explicit columns.
- **Mitigation:**
  - Remap `unit_id` ONLY when `unit_kind == "character"`, preserve `unit_id` verbatim for `"party"`, regenerate `proposal["id"]`, remap `routine_entries[*].location_id` & `target_location_ids` safely, default missing `movement_proposals_json` to `"[]"`, and update `list_all_gm_messages` + `zcc_campaign_io` SELECT/INSERT columns together.

### 6. `newly_npc_party_ids` Detection, Post-Movement Timing & `WorldInspectorModal` Sync
- **Trap A (`formed_party_ids` Misses Split/Leave Conversions):** `/party leave` and `stay_behind` splits keep `[Alice, Bob]` under their existing `party.id`, recording `pid` in `updated_party_ids` rather than `formed_party_ids` (`parties.py:196-218, 292-311`).
- **Trap B (Execution Order & Settings Desync):** Running extraction before `advance_all_offscreen_movements` causes a Turn N double-tick (`pid` not in `pre_on_scene_party_ids`); `WorldGlobalRules` needs `auto_extract_party_routines` in `CANONICAL_WORLD_GLOBAL_RULE_KEYS`; and omitting `auto_extract_party_routines` from `WorldInspectorModal.tsx:1635`'s immediate `unlock_lore` save handler silently resets it!
- **Mitigation:**
  - Compute `newly_npc_party_ids` from BOTH `formed_party_ids` and former-player `updated_party_ids` conversions; run Clerk extraction **AFTER** `advance_all_offscreen_movements` inside `telemetry_phase_scope`, keeping it strictly `False` by default with non-fatal error handling.
  - Wire `auto_extract_party_routines` into `CANONICAL_WORLD_GLOBAL_RULE_KEYS`, `schema.sql:324`, `CampaignWorldSettingsPatchRequest`, and all 6 `WorldInspectorModal.tsx` touchpoints (including line `1635`).

### 7. API/UI Compatibility & Step 3 Spawn/Clock Parity
- **Trap:** Breaking `execute_gm_tool`'s 3-tuple return fails 23 existing tests; missing `not movement_proposals` in `gm_routes.py:314` errors on text-less proposal turns; required `GmTalkDrawerProps` or `MovementPlanEditorProps` or `NewCampaignModalProps` break existing Vitest renders; returning Mode 1 from `/api/worlds/{id}/movement-plan/suggest` produces a draft Step 3 (`canConfigureStartingRoutines`) cannot store or submit; and `+ Create NPC Party` lacks `movement_plan` draft state or conflicts with `npcBuilderInheritRoute`.
- **Mitigation:**
  - Keep `execute_gm_tool` 3-tuple widened to `GmCodexProposal | GmMovementProposal | None`; update `gm_routes.py:314` guard; keep all new `GmTalkDrawerProps`, `MovementPlanEditorProps`, `PartyManagementModalProps`, and `NewCampaignModalProps` optional.
  - Reject unparseable clocks (`422`) on `/api/worlds/{id}/movement-plan/suggest`, enforce `owner_id=current_user.id` on world + all `member_ids` character lookups, wire Magic Wand into all 3 Step 3 surfaces (`canConfigureStartingRoutines`), add `npcBuilderMovementPlan` + Clear Draft + `npcBuilderInheritRoute` reconciliation in `PartyManagementModal`, and guard async `onSuggest` with request tokens + `disabledAll` + `nextAddStopId` updates in `MovementPlanEditor`.

### 8. Layering, CSS Files, Mechanics Catalog & Arch Docs
- **Mitigation:**
  - Keep `app.engine.routine_extractor` acyclic (`tach.toml` incl. `"app.providers"` & `"app.security"`, plus `"app.engine.parties"` on `app.engine.gm_tools`).
  - Place GM movement card CSS in `05-composer-and-slash.css` (+ `15-responsive.css`), turn badges & Magic Wand CSS in `13-parties-and-map-search.css`, update **both** `spatial-parties` and `gm-neuromancer` in `mechanicsCatalog.ts`, run `mechanics:export`, and run `scripts/generate_arch_docs.py --check`.
