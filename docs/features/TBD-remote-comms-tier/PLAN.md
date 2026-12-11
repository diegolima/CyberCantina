---
feature: remote-comms-tier
target_version: TBD
document_type: plan
status: in_progress
last_updated: 2026-12-11
---

# Implementation Plan — First-Class Remote Comms (`remote_comms` Tier)

**Worktree:** `.worktrees/remote-comms-tier` · **Branch:** `feat/remote-comms-tier`
**Specs:** [FRD.md](./FRD.md) · [REVIEW.md](./REVIEW.md)

---

## Phase 0 — Zero-Headroom Extractions (No Behavior Change, Keep Grandfathered Budgets `<= 0` Net LOC)
Every grandfathered file and function below sits at **0 net LOC headroom** in `scripts/code_budget_baseline.json`. Extract cohesive helpers *first* so Phases A–F keep every grandfathered file and function `<=` its baseline cap:
- [x] `backend/app/db/repos/campaigns.py` (`1021/1021`; `create_campaign` `392/392`): extract `build_initial_campaign_world_settings(rules, narrative_voice)` helper to a non-grandfathered repo helper module (`db/repos/campaign_defaults.py` or `base.py`) so `create_campaign` shrinks by `>= 10` LOC before adding `remote_comms_*` copying.
- [x] `backend/app/engine/context/assembler.py` (`884/884`; `resolve_phase2_turn_context` `257/257`, `assemble_four_zone_messages` `462/462`) & `zone4_ephemeral.py` (`896/896`; `build_zone4_ephemeral_tail_frame` `685/685`) & `lore_scope.py` (`833/833`): extract prompt-formatting helpers / Zone 3 turn-entry assembly into `engine/context/prompt_blocks.py` and extract `elevate_compacted_episode_turns` (`zone2_episodic.py` `169/169`) inner turn-scoring helper so all grandfathered functions gain `>= 15` LOC headroom.
- [x] `backend/app/engine/cognition/runner.py` (`1154/1154`; `run_character_cognition_agent` `602/602`, `run_phase3_multi_cognition` `406/406`): extract Zone 4 prompt section builders into `engine/cognition/prompt_sections.py` so both functions shrink by `>= 25` LOC.
- [x] `backend/app/engine/char_agent/agent.py` (`842/842`; `run_character_post_turn_agent` `260/260`): extract prompt-rendering helper into `engine/char_agent/prompt_helpers.py` so `agent.py` and `run_character_post_turn_agent` shrink by `>= 15` LOC.
- [x] `backend/app/engine/phase4_prose.py` (`build_offline_simulated_prose` `301/301`): extract solo/narrator offline branches into `_build_offline_narrator_prose` / `_build_offline_solo_prose` so `build_offline_simulated_prose` shrinks by `>= 30` LOC.
- [x] `frontend/src/hooks/useCampaignTurnActions.ts` (`1046/1046`): extract SSE `phase3_*` / `phase5_*` progress reducers into `frontend/src/utils/turnStreamProgress.ts` so `useCampaignTurnActions.ts` shrinks by `>= 20` LOC.
- [x] **Phase 0 Gate:** Run `backend/.venv/bin/python scripts/check_code_budgets.py --check`, `backend/.venv/bin/pytest backend/tests`, and `npm --prefix frontend test` to confirm zero behavior change and regained headroom.

## Phase A — Schemas, World/Campaign Settings & Mention Gating
- [x] `backend/app/schemas/world/entities.py` (`WorldGlobalRules`) & `backend/app/schemas/turn/pre_turn.py` (`CampaignWorldSettings`): add `remote_comms_enabled: bool = True` and `remote_comms_medium: str = ""` (whitespace-trimmed, `max_length=60`). Mirror in `frontend/src/types/world.ts` and `frontend/src/types/turn.ts`.
- [x] Propagate `remote_comms_enabled` and `remote_comms_medium` through:
  - `backend/app/db/repos/campaigns.py` (`create_campaign` copying defaults from `WorldGlobalRules`, `<= 0` net LOC)
  - `backend/app/routers/campaign_routes/schemas_and_gate.py` & `prose_diagnostics_routes.py` (`CampaignSettingsUpdateRequest` + PATCH persistence)
  - `backend/app/schemas/world/validation_and_unsupported.py` & `backend/app/engine/workspace_gm/world_proposals.py`
- [x] `backend/app/schemas/turn/pre_turn.py` (`PreTurnAnalysis`) & `frontend/src/types/mechanics.ts`: add `remote_comms_character_ids: list[str] = Field(default_factory=list)` and `remote_comms_overflow_names: list[str] = Field(default_factory=list)`.
- [x] `backend/app/schemas/turn/post_turn_deltas.py` & `frontend/src/types/turn.ts`:
  - Exclude `"remote_comms_recap"` from `CharacterAgentDelta`'s default `require_schema_properties`; add `remote_comms_recap: str | None = None` and `build_remote_character_agent_json_schema()`.
  - Add `remote_comms_recaps: dict[str, str] = Field(default_factory=dict)` to `PostTurnStateDelta`.
- [x] `backend/app/schemas/turn/progress_and_episodes.py` & `frontend/src/types/turn.ts`:
  - Extend `CharacterSpotlightRole = Literal["primary_speaker", "co_present", "remote_comms"]`.
  - Add `channel: Literal["local", "remote_comms"] = "local"` to `Phase5RosterEntry` and `Phase5ProgressEvent` (mirrored on frontend `Phase5RosterEntry`, `Phase5ProgressEventPayload`, and `Phase4AgentProgressItem`).
- [x] `backend/app/engine/mentions.py` & `frontend/src/utils/mentions.ts`:
  - Add `MAX_REMOTE_COMMS_TARGETS_PER_TURN = 3` and `allow_remote_mentions: bool = True` on `decompose_user_message` (and `allowRemote` option on `decomposeClientUserMessage`): when disabled, route off-site `@Name:` lines to `public_text` instead of `remote_whispers`.
  - Add `format_overheard_remote_speech(decomp)` and update `filter_user_message_for_character` so local physically present bystanders retain quoted `"speech"` from `remote_whispers` (`[Player on comms]: "..."`) while stripping unquoted `sensory_parts` (FR-3, Trap 10).
- [x] `backend/app/services/zcc/campaign_remap_turns.py`: remap `pre_turn.remote_comms_character_ids` and `post_turn.remote_comms_recaps` keys on `.zcc` import (Trap 13).
- [x] **Phase A Gate:** Run `ruff`, `pyright`, `tach`, `tsc`, and targeted schema/mentions/zcc unit tests.

## Phase B — Phase 1 Verbal/Social Checks, Phase 2 Scoped Recall & Zone 4 Remote Cards
- [x] `backend/app/engine/context/remote_comms.py` (new module):
  - `resolve_remote_comms_targets(decomp, participants, present_ids, max_targets=3)` returning capped `(remote_chars, overflow_names)`.
  - `format_remote_location_label(char_state, active_parties, world)` returning `"En route from <Origin> to <Destination>"` when `in_transit`, else `LocationNode.name`.
  - `recall_memories_for_remote_targets(...)`: runs isolated per-target `repo.vector_store.search_memories(...)` (keeping `vector_store.py` at **0 net LOC**, Trap 4) using queries and `mentioned_entities` extracted strictly from each character's `rw.raw_lines`, `exclude_location_id=rem_actual_loc_id`, and physical-only `character_present_turn_ids`.
  - `build_zone4_remote_comms_block(...)`: renders Zone 4 `<remote_comms_participants>` (medium, location/transit, tagline, style + up to 2 voice anchors, projected CARE summary, and Phase 3 cognition) without touching Zone 1 (Trap 11).
- [x] `backend/app/engine/phase1_pre/{analysis,heuristics,disclosures_and_dice}.py`:
  - Update `_build_phase1_hints_and_user_prompt` with a `Remote Comms Targets (Off-site — verbal/social checks ONLY)` block and relax the solo `"set character_checks=[]"` prompt when remote targets exist (Trap 5).
  - Update `_normalize_phase1_speakers` to retain remote `character_checks` even when `is_solo=True`, deterministically filtering out non-verbal/physical skills on remote targets via a social-skill allowlist while keeping `active_speaker_id`, `speaker_order`, and `/choice` strictly local.
  - Update `resolve_character_dice_checks` & `_resolve_phase1_dice_and_choices` to resolve verbal/social remote checks into `analysis.character_rolls` in both solo and occupied branches without affecting forced-roll speaker fallback.
  - Populate `pre_turn.remote_comms_character_ids` and `pre_turn.remote_comms_overflow_names`.
- [x] `backend/app/routers/campaign_routes/turn_exec/{context_setup,phase1_to_3}.py`:
  - Pass `allow_remote_mentions=ctx.campaign.world_settings.remote_comms_enabled` into `decompose_user_message`.
  - Wire `remote_comms_characters` and `remote_comms_medium` into Phase 1 and Phase 2 (`TurnContextBundle`).
- [x] Wire thin delegation hooks in `backend/app/engine/context/{assembler,zone4_ephemeral}.py` (`<= 0` net LOC vs. baseline).
- [x] **Phase B Gate:** Verify Phase 1 social checks (solo & occupied) + Phase 2 isolated recall + Zone 1 byte-identical KV prefix + `check_code_budgets.py --check`.

## Phase C — Phase 3 Remote Cognition & Phase 4 Prose Channel Framing
- [x] `backend/app/engine/cognition/remote_comms.py` (new module):
  - Build `role="remote_comms"` cognition prompt (reusing `character_cognition_system`, Trap 13) grounded in the character's own actual location or `"En route from <Origin> to <Destination>"`, `co_present_characters=[]`, `prior_cues=None`, `public_message=""` (omitting `Shared Scene Action`, active room props/exits/local lore, and `recent_arrivals_cue`), `char_whisper=rw`, social `char_roll`, and comms channel framing.
  - Provide `heuristic_remote_cognition` offline fallback.
- [x] `backend/app/engine/cognition/runner.py`:
  - Dispatch `run_phase3_multi_cognition` whenever `not context.is_narrator and (context.present_characters or context.remote_comms_characters)` (fixing solo-room Phase 3 execution).
  - Include `remote_comms` entries in `Phase3RosterEntry`, emit `phase3_agent_start` / `phase3_agent_complete` (`role="remote_comms"`), inject `format_overheard_remote_speech(decomp)` for local co-present characters (Trap 10), and delegate remote targets to `cognition/remote_comms.py`.
- [x] `backend/app/engine/context/zone4_ephemeral.py` & `backend/app/engine/phase4_prose.py`:
  - Inject `<remote_comms_participants>` into Zone 4; relax `<solo_scene_directive>` strictly for listed remote comms participants while preserving `is_solo=True` and local `first_person`/`storyteller` voice.
  - Instruct `<actor_directive>` to depict remote replies strictly over the comms channel (zero physical presence, zero cross-room visual description).
  - Update `build_offline_simulated_prose` for solo and occupied turns with remote comms targets.
- [x] `backend/app/routers/campaign_routes/turn_exec/phase4_stream.py`:
  - Update `_build_primary_participant_snapshots` so calling `primary_character` remotely from a solo room applies provisional cognition preview while preserving `current_location_id = ctx.primary_true_loc_id` and `actor_id = "__solo__"` (Trap 7); verify `_build_extra_participant_snapshots` preserves off-site `current_location_id`.
- [x] **Phase C Gate:** Verify solo & occupied remote Phase 3/4 streaming + provisional snapshot locations + `check_code_budgets.py --check`.

## Phase D — Phase 5 Remote Character Agent, CARE, Memories & Appointments
- [x] `backend/app/engine/char_agent/remote_comms.py` (new module):
  - `run_remote_character_post_turn_agent` reusing `character_post_turn_system` (Trap 13) and `build_remote_character_agent_json_schema()`, passing only that character's `@Name:` whisper + prose (explicitly instructing it to ignore physical actions in the player's room and extract a 1–2 sentence `remote_comms_recap`), plus deterministic offline heuristic fallback.
  - Hard-lock `items_* = []`, `location_transition = "stay_here"`, `target_location_id = None`, `persona_secrets_disclosed_to = {}`, and preserve `physical_stance` / `physical_context` from `prev_state`.
- [x] `backend/app/engine/clerk/remote_comms.py` (new module) & `backend/app/engine/clerk/{context,stage0_dispatch,stage4_characters,stage5_memories_events_indexing}.py`:
  - `stage0_dispatch.py`: populate `ctx.remote_comms_characters` (when `not ctx.is_narrator_turn`), append `Phase4RosterEntry(..., channel="remote_comms")` to `phase4_start` even when `ctx.is_solo_turn=True`, hydrate `ctx.prev_states_by_char` using each remote character's true pre-turn `current_location_id` (not `ctx.active_location.id`), hydrate `raw_shards_by_char`/`active_shards_by_char`, and include remote targets in `dispatch_clerk_and_character_agents` (Trap 6).
  - `stage4_characters.py` & `clerk/remote_comms.py`: replace prose-blind `_apply_remote_whisper_care_updates` with full CARE reconciliation (`cognition_impulse`, social `char_roll`, `allowed_target_ids={"user"}`, `visibility_ceiling_by_target={"user": "remote_comm"}`), `resolve_post_turn_arc_objective` (recording `ctx.objective_transitions`), `active_want`/`active_plan`, user `relationship_notes` (preserving existing non-user notes), and hard-locked physical/inventory/coupling isolation.
  - `stage5_memories_events_indexing.py`: run `_process_character_memories_and_compaction` over `[*ctx.scene_characters, *ctx.remote_comms_characters]`, include remote characters in `PostTurnStateDelta.character_names`, and persist `PostTurnStateDelta.remote_comms_recaps` (Trap 6).
- [x] `backend/app/engine/clerk/stage4_movement_gossip.py` & `backend/app/engine/appointment_extractor/__init__.py`:
  - Add `remote_comms_characters: Sequence[CharacterRecord] = ()` to `extract_and_apply_dialogue_appointments`; allow extraction on solo-room remote comms turns when `auto_extract_appointments_enabled=True` (`not end_only and remote_comms_characters`), tag remote targets `[Remote Comms — Off-site]` in the extractor prompt, keep `has_co_present_ongoing`/`end_only` scoped to physical co-presence, and prevent auto-mirroring remote-created appointments onto uninvolved local bystanders (Trap 9).
- [x] **Phase D Gate:** Verify remote Phase 5 CARE, `MemoryShard`, `arc_objective`, `remote_comms_recaps`, and appointment extraction in both solo and mixed rooms.

## Phase E — Anti-Leak Cross-Turn Memory (`lore_scope.py`, `zone2_episodic.py`, `turn_verbatim.py`, `assembler.py`)
- [x] `backend/app/engine/context/lore_scope.py`: update `did_character_witness_turn` to include `character_id in (turn.pre_turn.remote_comms_character_ids or ())` (honoring `join_meta` cutoffs). Keep `compute_episodic_chunk_witnesses` strictly physical.
- [x] `backend/app/engine/context/remote_comms.py` + `zone2_episodic.py` + `assembler.py`:
  - Implement shared `format_turn_exchange_for_character(...)` classifying solo/remote-only vs. mixed-room turns and routing Zone 3 `assembler.py` (including Storyteller turns where zero cast members were physically present, Trap 3), `build_cognition_recent_turns_tail`, and `elevate_compacted_episode_turns` through it:
    - Solo/remote-only turn: `@Name:` + `raw_prose`.
    - Mixed-room turn: `@Name:` + `[Remote Comms Recap] <recap>` (fallback `cognitions[cid].plan`), never `public_text` or `raw_prose`.
- [x] `backend/app/db/turn_verbatim.py` & `backend/app/engine/context/assembler.py`:
  - Emit per-recipient `turn_remote_{turn_id}::{cid}` (`character_id=cid`) rows for mixed-room remote comms turns alongside shared `turn_{turn_id}` (`character_id=None`).
  - Update `extract_turn_id_from_vector_entry_id` to parse `turn_remote_{turn_id}::{cid}` cleanly (Trap 3).
  - Update `collect_missing_turn_verbatim_rows` to select `t.post_turn_json` and pass `remote_comms_character_ids` / `remote_comms_recaps` to `build_turn_verbatim_index_specs`.
  - Keep `character_witnessed_turn_ids[cid]` in `assembler.py` scoped to physical presence (`was_character_present_on_turn`) so shared `turn_{turn_id}` rows never leak mixed-room prose to remote-only witnesses, while `turn_remote_` rows match directly via `row_cid == cid`.
- [x] **Phase E Gate:** Verify cross-turn Zone 3 & `turn_verbatim` recall isolation for solo vs. mixed turns, Storyteller multi-char rooms, and `collect_missing_turn_verbatim_rows` rebuilds.

## Phase F — Frontend UI, Settings, Composer Picker, Badges & Mechanics Catalog
- [x] World & Campaign Settings (`WorldInspectorModal.tsx`, `WorldInspectorSettingsTab.tsx`, `useWorldInspectorState.ts`, `worldInspectorActions.ts`): wire `remote_comms_enabled` toggle and optional `remote_comms_medium` input across both base world editing and campaign settings.
- [x] Composer `@` Picker (`useComposerSlashAndMentions.ts`, `ComposerInputArea.tsx`, `frontend/src/utils/mentions.ts`): pass `remoteCommsEnabled` to hide off-site characters when disabled and configure `decomposeClientUserMessage(..., { allowRemote: remoteCommsEnabled })`.
- [x] Live & Committed Cognition / Phase 5 UI (`useCampaignTurnActions.ts`, `LiveStreamingTurnCard.tsx`, `TurnCognitionDrawer.tsx`, `turnCardHelpers.ts`, `TurnFooterBar.tsx`, `TurnPreTurnBadges.tsx`, `AgentChangesModal.tsx`, `RemoteCommsBadges.tsx`, `frontend/src/styles/04f-agent-pills-and-telemetry.css`):
  - Allow solo-room turns to render Phase 3 cognition tabs/drawer when `orderedCharacterIds.length > 0` / `Object.keys(turn.cognitions).length > 0` (Trap 2).
  - Render distinct `Remote` badge on Phase 3 cognition tabs/headers, Phase 5 character pills (persisting across reload via `turn.pre_turn?.remote_comms_character_ids` and fixing `isNoop` mutation counting, Trap 12), pre-turn remote social roll badges + `remote_comms_overflow_names` notice (`TurnPreTurnBadges.tsx`), and `remote_comms_recap` inside `AgentChangesModal.tsx`, while keeping the room header's "Present in Room" roster strictly physical.
- [x] `frontend/src/components/world/mechanics/mechanicsCatalog.ts` + `npm --prefix frontend run mechanics:export`: update `directing-whispers-privacy`, `memory-3-tier`, and `spatial-parties` to match the shipped behavior.
- [x] **Phase F Gate:** Run `lint`, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, and `vitest`.

## Phase G — Comprehensive Tests, Architecture Docs & Full Verification Matrix
- [x] **Backend tests (`backend/tests/`):**
  - `mentions.py`: `allow_remote_mentions=False` routing to `public_text`; 3-target cap & overflow tracking; `format_overheard_remote_speech` & `filter_user_message_for_character` retaining quoted remote speech without sensory leaks.
  - Phase 1: verbal/social d20 checks on remote targets in both **solo** and occupied rooms; physical skill rejection; `/choice`, `active_speaker_id`, `speaker_order`, and forced fallback unchanged.
  - Phase 2: isolated per-target `search_memories` queries from `rw.raw_lines`; Zone 1 prefix byte-for-byte identical with/without remote comms; Zone 4 `<remote_comms_participants>` includes `in_transit` leg & `remote_comms_medium`.
  - Phase 3: solo room with `@Remote:` executes Phase 3 (`role="remote_comms"`); remote prompt omits room `public_text`, props, local bystanders, and other remote whispers; local bystanders receive overheard quoted speech only.
  - Phase 4: `is_solo` & `first_person` preserved; offline prose handles remote comms cleanly; provisional turn save preserves off-site `current_location_id` and previews `primary_character` cognition when called from a solo room.
  - Phase 5: solo & mixed-room remote `character_agent` updates CARE (`remote_comm`), `MemoryShard`s, `want`/`plan`/`arc_objective`, `character_names`, `remote_comms_recaps`, and `MovementPlan` appointments (`auto_extract_appointments=True` in `appointment_extractor/__init__.py`) while hard-locking inventory, stance, `location_transition`, persona secrets, and peer coupling.
  - Cross-turn memory & `.zcc`: solo/remote-only vs. mixed-room Zone 3 & Storyteller anti-leak rendering; `turn_remote_` indexing, `extract_turn_id_from_vector_entry_id`, `collect_missing_turn_verbatim_rows` rebuilds, and `.zcc` export/import round-trip; `test_prompt_governance.py` passing.
- [x] **Frontend tests (`frontend/src/`):**
  - `mentions.ts` (`allowRemote: false`, 3-target cap), `WorldInspectorSettingsTab` / `WorldInspectorModal` (`remote_comms_enabled` & `remote_comms_medium`), `LiveStreamingTurnCard` & `TurnCognitionDrawer` solo-room remote cognition + `Remote` badge rendering, `TurnFooterBar` / `computeAgentPillSpecs` persistent `Remote` badge & non-noop reload + `AgentChangesModal` `remote_comms_recap`, `TurnPreTurnBadges` overflow notice, and `mechanicsCatalog` checks (`renderToStaticMarkup` + clean-room `tsc`).
- [x] **Architecture Docs & Full CI Verification Matrix:**
  ```bash
  backend/.venv/bin/python scripts/generate_arch_docs.py
  backend/.venv/bin/python scripts/generate_arch_docs.py --check
  backend/.venv/bin/python scripts/check_code_budgets.py --check
  cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check
  backend/.venv/bin/pytest backend/tests
  npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) \
    && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check \
    && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test
  ```

---

## Planned Wiki Updates (Deferred Until Merge to `main`)

Per `AGENTS.md`, `../cybercantina-wiki` edits are deferred until merge time to prevent parallel worktree collisions:

1. `../cybercantina-wiki/Playing-Directing-and-Mechanics.md` — Update Section 1 (*Remote Comms (`@Name: ...`)*) to document full Phase 3 cognition, comms-channel Phase 4 replies, verbal/social d20 checks, dialogue appointment scheduling, `in_transit` reachability, 3-target per-turn cap, mixed-turn epistemic privacy & anti-leak memory, and World/Campaign Settings gating (`remote_comms_enabled` / `remote_comms_medium`).
2. `../cybercantina-wiki/Architecture-Turn-Pipeline.md` — Document the dedicated `remote_comms` participant tier across Phases 1–5 (including solo-room Phase 3 cognition, `build_remote_character_agent_json_schema`, and appointment extractor hook).
3. `../cybercantina-wiki/Architecture-Context-Memory-and-State.md` — Document Zone 4 `<remote_comms_participants>` KV-cache isolation, `did_character_witness_turn` remote witnessing, solo vs. mixed-room Zone 3 recap filtering, and `turn_remote_{turn_id}::{cid}` vector indexing.
4. `../cybercantina-wiki/Authoring-Worlds-and-Characters.md` — Document `Remote Comms` toggle and optional `Comms Medium` label in World Global Rules.
5. `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md` — Document the World/Campaign Settings controls and `Remote` badges on Phase 3 cognition, pre-turn rolls, and Phase 5 activity pills.
