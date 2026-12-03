---
feature: mid-campaign-add-character
target_version: 0.73.0
document_type: plan
status: completed
last_updated: 2026-12-03
---

# Implementation Plan — Mid-Campaign Character Addition

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/mid-campaign-add-character` (`feat/mid-campaign-add-character`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

## Stage 1: Schema, Persistence & Branch-Scoped Roster Bugfixes
*(Execute in order so custom errors and schema fields exist before engine/router stages import them.)*
- [x] Extend `backend/app/schemas/character.py`:
  - Add `CharacterJoinMetadata` (`joined_at_turn_id`, `joined_at_depth`, `join_location_id`, `entry_mode`, `witness_from_turn_id`, `witness_from_depth`, `arrival_cue_pending`) with pure `without_pending_arrival_cue()` helper
  - Add `join_meta: CharacterJoinMetadata | None = None` to `CharacterStateSnapshot`
- [x] Update `backend/app/db/schema.sql` & `backend/app/db/repos/schema_init.py`:
  - Add nullable `join_meta_json TEXT NULL` column to `character_states`
  - Add idempotent `ALTER TABLE character_states ADD COLUMN join_meta_json TEXT NULL` migration
- [x] Update `backend/app/db/repos/base.py` & re-export on `backend/app/db/repository.py`:
  - Add `CharacterAlreadyInBranchError(ValueError)` and `LeafCharacterRemovalForbiddenError(ValueError)` (or explicit domain error classes) and re-export on `backend/app/db/repository.py`
  - Add `_parse_join_meta_json` / `_dump_join_meta_json` helpers
- [x] Update `backend/app/db/repos/turns.py`:
  - Add `join_meta_json` to `_populate_turn_character_states`, `_row_to_turn_node`, `get_turn_node`, `get_branch_turn_chain`, and `list_campaign_turn_nodes`
  - Carry `join_meta_json` forward in `save_turn_node` (both explicit states and cloned `parent_cs_rows`, clearing `arrival_cue_pending=False` on child turns when `parent_turn_id is not None`)
  - Update `update_turn_post_clerk` (select `join_meta_json` in `live_row`, preserve on upsert) and `restore_turn_canonical_states`
  - Fix `_build_active_branch_state_fields` so `char_ids` derives from `leaf_turn.character_states` (falling back to `campaign.character_id` only if empty) rather than leaking sibling-branch `campaign_characters`
  - Update `delete_last_turn` `campaign_characters` cleanup to prune whenever `character_id != campaign.character_id` and zero `character_states` rows remain across the campaign
- [x] Update `backend/app/db/repos/campaign_spatial.py`:
  - Validate `override_character_location`, `override_character_physical_state`, and `override_character_objective` strictly against `leaf_turn.character_states` (never off-branch `campaign_characters`)
  - Clear `arrival_cue_pending = False` in `override_character_location` when relocating a character away from `join_meta.join_location_id`
- [x] Update `backend/app/db/repos/campaigns.py`:
  - Add `compute_continuous_stay_start(branch_turns, active_location_id)` helper
  - Upgrade `add_character_to_campaign` with `entry_mode`, `arc_objective_summary`, `arc_objective_deadline`, `arc_objective_set`, `active_want`, `active_plan`, and `movement_plan` spec
  - Validate `location.world_id == campaign.world_id` (`ValueError` -> `422`), reject already-present active-branch character (`CharacterAlreadyInBranchError` -> `409`), enforce Player-Mode `non_secret_reachable_location_ids` (`ForbiddenMovementPlanError` -> `403`), enforce `entry_mode == "present_for_stay"` only when `location_id == active_location_id` (`422`), reject off-screen `movement_plan` when `location_id == active_location_id` (`422`), validate `movement_plan` via `_validate_and_build_movement_plan`, build `CharacterJoinMetadata`, and store `join_meta_json` + `movement_plan_json` on `leaf_turn`
  - Implement `remove_leaf_added_character(campaign_id, character_id, owner_id=...)`: verify `character_id in leaf_turn.character_states` (`KeyError` -> `404`), verify `character_id != campaign.character_id`, `leaf_turn.actor_id != character_id`, and `join_meta.joined_at_turn_id == leaf_turn.id` (`LeafCharacterRemovalForbiddenError` -> `409`); delete `(leaf_turn.id, character_id)` from `character_states`; reconcile `leaf_turn.world_snapshot.parties` and persist `parties_json`; and if zero `character_states` remain across the campaign, prune `campaign_characters`, `campaign_character_memories`, and campaign-scoped `character_shard` `vector_entries`
- [x] Update `backend/app/services/zcc_campaign_io.py`:
  - Export and import `join_meta_json` on `character_states` (remapping `joined_at_turn_id`, `witness_from_turn_id`, and `join_location_id`; defaulting to `None` on legacy archives)

## Stage 2: Epistemic Witness Resolution & Context Hardening
*(Implement and re-export witness helpers before updating downstream consumers.)*
- [x] Update `backend/app/engine/context/lore_scope.py`, `backend/app/engine/context/__init__.py`, and `backend/app/engine/phase2_context.py`:
  - Add and re-export `did_character_witness_turn(turn, character_id, join_meta)` and `did_character_witness_chunk(chunk, character_id, branch_turns, join_meta)` (enforcing `"arrived"` cutoff `depth > joined_at_depth` and `"present_for_stay"` non-straddling `[witness_from_depth, joined_at_depth]` bounds)
  - Update `get_character_working_window` to accept optional `join_meta` / `join_metas` and filter via `did_character_witness_turn`
- [x] Update `backend/app/engine/context/zone2_episodic.py`:
  - Update `build_cognition_witnessed_synopsis_strip`, `build_cognition_recent_turns_tail`, and `elevate_compacted_episode_turns` to accept and honor `join_meta` via `did_character_witness_turn` and `did_character_witness_chunk`
- [x] Update `backend/app/engine/clerk/episodic.py` & `backend/app/engine/clerk/pipeline.py`:
  - Update `compute_episodic_chunk_witnesses(turns, join_metas=...)` to use `did_character_witness_turn` and reject straddling `"present_for_stay"` chunks (`chunk_start_depth < join_meta.witness_from_depth`)
  - Pass resolved `join_metas` into `compute_episodic_chunk_witnesses` at compaction (`pipeline.py` L2600)
  - Preserve `join_meta.without_pending_arrival_cue()` across `pipeline.py` raw constructors (`L1678`, `L1816`) and off-screen `rebuilt` (`L2160`)
- [x] Update `backend/app/engine/cognition/heuristics.py` & `backend/app/engine/cognition/runner.py`:
  - In `select_cognition_recalled_items`, only admit `lore`, `location_lore`, and `container_lore` from `shared_scene_items` (never another character's `episodic_chunk` or `turn_verbatim`)
  - Thread each character's `join_meta` into `build_cognition_witnessed_synopsis_strip` and `build_cognition_recent_turns_tail`
- [x] Update `backend/app/engine/context/assembler.py` & `backend/app/engine/context/zone4_ephemeral.py`:
  - Extract `join_metas` from `leaf_turn.character_states` for `present_characters`
  - Pass join-aware `character_witnessed_turn_ids`, `exclude_turn_ids_by_char`, and `episodic_chunk_witnesses` into `vector_store.search_memories_for_characters`
  - Filter Zone 2 `episodic_chunks` (when `not is_narrator and not eff_is_solo`) to chunks witnessed by at least one present character via `did_character_witness_chunk`
  - Filter Zone 3 `working_window` via `did_character_witness_turn`
  - Centralize `arrival_cue_pending` rendering inside `_safe_recent_arrivals_cue` (`c.id in present_ids and st.current_location_id == st.join_meta.join_location_id and st.join_meta.arrival_cue_pending`)
  - Inject concise `<epistemic_boundaries>` block in Zone 4 (`zone4_ephemeral.py`) for mixed-cutoff rooms covering both prior story and `<recalled_memories_and_lore>`
- [x] Update `backend/app/routers/campaign_routes/turn_streaming.py`:
  - Fix branch-checkout teleportation bug in `_execute_turn_stream_events_unlocked` (`L240-L356`) AND `retry_turn_phase5` (`L1860-L1931`) by scoping `participants` and `present_characters` strictly to `parent_turn.character_states` / `saved_turn.character_states` (no fallback to `parent_turn.character_state`)
  - Reuse `_safe_recent_arrivals_cue` (or equivalent helper) so `recent_arrivals_cue` includes pending mid-campaign arrival cues cleanly
  - Preserve `join_meta.without_pending_arrival_cue()` in `initial_char_state` (`L1451`), `canonical_primary_state` (`L1439`), `extra_character_states`, and `canonical_extra_states` (`L1488`)

## Stage 3: Campaign Router Endpoints & Movement Suggestion Support
- [x] Update `backend/app/routers/campaign_routes/schemas_and_gate.py`:
  - Expand `CampaignAddCharacterRequest` keeping `location_id: str | None = None` optional at the API boundary (preserving `test_engine_and_branches.py` L833-L836) and adding `entry_mode`, `arc_objective_summary`, `arc_objective_deadline`, `active_want`, `active_plan`, and `movement_plan`
- [x] Update `backend/app/routers/campaign_routes/crud_and_state.py` (and `backend/app/routers/campaigns.py` exports if needed):
  - Make `POST /api/campaigns/{campaign_id}/characters` async, guarded by `campaign_turn_gate.lock_for(campaign_id)` and `_assert_parent_turn_finalized`, resolving `get_repo` via `_resolve_facade_attr` and mapping errors to exact HTTP codes (`404`, `400`, `409`, `403`, `422`)
  - Add `DELETE /api/campaigns/{campaign_id}/characters/{character_id}` guarded by `campaign_turn_gate.lock_for(campaign_id)` and `_assert_parent_turn_finalized` (`404`, `409`)
  - Extend `POST /api/campaigns/{campaign_id}/movement-plan/suggest` to fall back to `repo.get_character(cid, owner_id=current_user.id)` (rejecting `pending_deletion` with `400`) when `unit_kind == "solo"` and `cid` is not yet in `bundle.character_records`

## Stage 4: Frontend Types, API Client & Shared Helpers
- [x] Update `frontend/src/types/character.ts` & `frontend/src/types/turn.ts`:
  - Add `CharacterJoinEntryMode`, `CharacterJoinMetadata`, and `join_meta?: CharacterJoinMetadata | null` on `CharacterStateSnapshot`
  - Add `AddCampaignCharacterPayload`
- [x] Update `frontend/src/api/campaigns.ts`:
  - Add `addCampaignCharacter(campaignId, payload)` and `removeLeafAddedCharacter(campaignId, characterId)`
- [x] Create pure helper `frontend/src/utils/midCampaignCharacter.ts` (leaf `../types` imports only):
  - `computeContinuousStayInfo(branchTurns, activeLocationId)` returning `{ startTurnId, startDepth, turnCount }`
  - `getEligibleAddCharacters(allCharacters, activeCharacterStates)`
  - `canUndoLeafAddedCharacter(characterId, state, campaign, leafTurn)`

## Stage 5: Frontend UI & Modular CSS
*(Update in compile-dependency order.)*
- [x] Update `frontend/src/components/world/codexHelpers.ts`:
  - Update `buildCampaignCharacterEntries` to derive participant IDs from `effectiveStates` (`bundle.character_states`) rather than campaign-global `participant_character_ids`
- [x] Extend `frontend/src/components/party/MovementPlanEditor.tsx`:
  - Add optional `draftMode?: boolean` and `onDraftChange?: (plan: MovementPlanUpdatePayload | null) => void` (hiding standalone `Save Route` in `draftMode` and emitting validated draft updates without auto-committing)
- [x] Create `frontend/src/components/inspector/AddCampaignCharacterModal.tsx`:
  - Single-character picker using `characterWorldFilter.ts`, `CharacterWorldBadge.tsx`, and `WorldFilterSelect.tsx` defaulting to `campaign.world_id`
  - Mandatory spoiler-safe Location `<select>` (Player Mode reachable non-secret vs. GM Mode all locations)
  - Conditional `"Just arrived"` (default) vs. `"Already present in this scene"` radio when `locationId === activeLocation.id`
  - Inline 1st-person narrative voice note when `narrative_voice === "first_person"`
  - Collapsible `"Customize Initial State & Route"` pre-filled from `baseline_psyche` (singular Arc Objective + Objective Deadline, Scene Want, Action Plan, and explicit `"Assign off-screen movement plan"` checkbox gating embedded `MovementPlanEditor` only when `locationId !== activeLocation.id`)
- [x] Update `frontend/src/components/inspector/CharacterRow.tsx` & `frontend/src/components/LiveInspector.tsx`:
  - Add `+ Add Character` button in `LiveInspector` `Here` header (disabled when `isMutatingLocked`)
  - Add `"Remove (added this turn)"` undo action in `CharacterRow` gated by `canUndoLeafAddedCharacter`
- [x] Update `frontend/src/components/world/CodexCharacterDetail.tsx`, `WorldCodexTab.tsx`, and `WorldInspectorModal.tsx`:
  - Add `+ Add Character` trigger in `WorldCodexTab` when `activeSection === "major_characters"`
  - Add `"Remove (added this turn)"` undo action in `CodexCharacterDetail`
  - Thread props cleanly through `WorldInspectorModal.tsx`
- [x] Update `frontend/src/App.tsx`:
  - Wire `AddCampaignCharacterModal`, `addCampaignCharacter`, `removeLeafAddedCharacter`, and sync both `activeCampaignBundle` and `campaigns` list state on add/remove
- [x] Add modular styles in `frontend/src/styles/` (`06-inspector-and-lore.css`, `07-modals-and-forms.css`, `12-world-codex.css`, `15-responsive.css`) with zero `!important` and zero unused selectors

## Stage 6: Verification Matrix & Architecture Docs
- [x] Backend unit & integration tests (`backend/tests/test_mid_campaign_add_character.py`):
  - `POST /api/campaigns/{id}/characters`: world check (`422`), Player Mode secret location/route (`403`), GM Mode secret location (`200`), duplicate active-branch add (`409`), archived character (`400`, including omitted `location_id`), `phase5_pending` (`409`), `present_for_stay` off-screen (`422`), current-room `movement_plan` (`422`), `model_fields_set` objective clearing/override
  - `DELETE /api/campaigns/{id}/characters/{cid}`: succeeds on leaf turn, cleans up leaf parties & orphan memories/vectors, returns `409` after advancing a turn or on primary/actor character, returns `404` when absent
  - `POST /api/campaigns/{id}/movement-plan/suggest` for unjoined character
  - Branch checkout & `retry_turn_phase5` & `campaign_spatial.py` overrides: no teleportation onto earlier branches; sibling-branch independent adds
  - Persistence across Turn +1: `turn_streaming.py` (`initial_char_state`), `clerk/pipeline.py` (narrator/solo `base_snap` and standard `base_snaps_by_char`), `update_turn_post_clerk`, `get_turn_node` / `get_branch_turn_chain`, and `.zcc` export/import round-trip preserve `join_meta` (and clear `arrival_cue_pending`)
  - Epistemic isolation: `"arrived"` has zero prior turns in Zone 2, Zone 3, Phase 3 Cognition (even with co-present veteran), and RAG; `"present_for_stay"` sees continuous stay turns only and blocks straddling chunks; `compute_episodic_chunk_witnesses` excludes `"arrived"` and straddling chunks; `override_character_location` clears `arrival_cue_pending`; mixed-room Zone 4 emits `<epistemic_boundaries>`
- [x] Frontend tests (Node Vitest + `ReactDOMServer.renderToStaticMarkup` in `midCampaignCharacter.test.ts` & `midCampaignAddCharacterUi.test.tsx`):
  - Pure helper tests (`computeContinuousStayInfo`, `getEligibleAddCharacters`, `canUndoLeafAddedCharacter`)
  - `buildCampaignCharacterEntries` branch-roster scoping test
  - UI SSR tests for `AddCampaignCharacterModal` (world default filter, Player-Mode location filtering, conditional same-room entry radio, 1st-person note, off-screen `MovementPlanEditor` opt-in toggle defaulting to `null`, collapsible state fields) and undo-remove visibility on `CharacterRow` / `CodexCharacterDetail`
- [x] Run full verification suite inside worktree:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

## Stage 7: Planned User-Facing Docs (Deferred to Merge Time)
- [x] Check if `frontend/src/components/world/mechanics/mechanicsCatalog.ts` needs a short note on mid-campaign character arrivals & epistemic isolation (`Game Mechanics` codex) *(Reviewed: existing Knowledge/Privacy and Off-Screen Movement mechanics cover the shared engine rules; no new codex topic needed.)*
- [x] Plan updates to `../cybercantina-wiki/` (applied and verified with `git -C ../cybercantina-wiki diff` at merge time):
  - `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: Document `+ Add Character` from the Live Inspector and World Codex (`Major Characters`), location/Player-Mode vs. GM-Mode rules, initial state & off-screen route customization, and leaf-turn `"Remove (added this turn)"` undo.
  - `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: Document `"Just arrived"` vs. `"Already present in this scene"` continuous-stay context rules and 1st-person POV behavior when meeting newly added characters.
  - `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: Briefly mention adding pre-existing characters mid-campaign from the Inspector or Codex.
  - `../cybercantina-wiki/Architecture-Context-Memory-and-State.md`: Document `CharacterJoinMetadata` (`join_meta_json`), read-time continuous-stay witness scoping, Zone 2 cast filtering, and mixed-room `<epistemic_boundaries>`.
