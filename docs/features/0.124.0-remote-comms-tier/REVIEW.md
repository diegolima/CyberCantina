---
feature: remote-comms-tier
target_version: 0.124.0
document_type: review
status: completed
last_updated: 2026-12-11
---

# Pre-Implementation Architectural Review
## First-Class Remote Comms (`remote_comms` Tier)

**Companion Docs:** [FRD.md](./FRD.md) · [PLAN.md](./PLAN.md)

---

## Settled Decisions (from `/grill-me` Design Interview, 2026-12-11)

| # | Decision | Settled Outcome |
|---|---|---|
| D1 | **Modeling & World Gating** | Dedicated `remote_comms` tier (never fake physical presence), enabled by default (`remote_comms_enabled: bool = True`) with an optional setting flavor label (`remote_comms_medium: str = ""`) configurable per world and per campaign. |
| D2 | **Mixed-Turn Epistemic Isolation** | Remote targets see *only* their own `@Name:` line (never `public_text` or room bystanders). Local bystanders in the room hear the player's quoted `"speech"` from `@Remote:` lines (one side of a call), never unquoted cues or remote NPC thoughts. |
| D3 | **Phase 4 Prose Presentation** | Keep local voice/mode intact (`is_solo=True` in empty rooms; `first_person` in focus-character rooms) and inject a Zone 4 `<remote_comms_participants>` block so Phase 4 renders replies strictly through the comms channel—zero physical presence, zero cross-room visual description, zero Zone 1 cache break. |
| D4 | **Phase 5 Scope** | Run full LLM `character_agent` under `channel="remote_comms"`: update CARE (`remote_comm`), `MemoryShard`s, `want`/`plan`/`arc_objective`, user `relationship_notes`, `remote_comms_recap`, and appointment extraction (`auto_extract_appointments`). Hard-lock inventory, physical stance, immediate `location_transition`, persona secret disclosures, and peer witness coupling/gossip. |
| D5 | **Cross-Turn Memory** | Persist `remote_comms_character_ids` and `remote_comms_recaps` on turns: solo/remote-only turns show `@Name:` + `raw_prose`; mixed-room turns show `@Name:` + the 1–2 sentence Phase 5 `remote_comms_recap` (never leaking co-present room prose). |
| D6 | **Eligibility, Cap & Disabled State** | Reachable even while `in_transit` (grounded as `"En route from <Origin> to <Destination>"`); cap at `3` remote targets per turn (overflow ignored with a notice); when `remote_comms_enabled=False`, hide off-site targets in the `@` picker and treat manual `@Remote:` lines as plain public text. |
| D7 | **Mechanics, `/choice` & UI** | Allow verbal/social d20 checks (`Persuasion`, `Deception`, `Intimidation`) on remote targets; keep `/choice` strictly local-only; display distinct `Remote` badges on Phase 3 cognition & Phase 5 activity cards without adding remote targets to the room's present roster. |

---

## Architectural Traps, Edge Cases & Planned Mitigations

### Trap 1 — Zero-Headroom Code-Size Budgets (`scripts/code_budget_baseline.json`) & `tach.toml`
- **Trap:** Nearly every touched file and function sits at **0 net LOC headroom** in `scripts/code_budget_baseline.json`:
  - **Grandfathered files (0 headroom):** `db/repos/campaigns.py` (**1021/1021**), `db/vector_store.py` (**1177/1177**), `engine/char_agent/agent.py` (**842/842**), `engine/cognition/runner.py` (**1154/1154**), `engine/context/assembler.py` (**884/884**), `engine/context/lore_scope.py` (**833/833**), `engine/context/zone4_ephemeral.py` (**896/896**), `frontend/src/hooks/useCampaignTurnActions.ts` (**1046/1046**).
  - **Grandfathered Python functions (0 headroom):** `campaigns.py::create_campaign` (**392/392**), `assembler.py::resolve_phase2_turn_context` (**257/257**), `assembler.py::assemble_four_zone_messages` (**462/462**), `zone4_ephemeral.py::build_zone4_ephemeral_tail_frame` (**685/685**), `cognition/runner.py::run_character_cognition_agent` (**602/602**), `cognition/runner.py::run_phase3_multi_cognition` (**406/406**), `char_agent/agent.py::run_character_post_turn_agent` (**260/260**), `phase4_prose.py::build_offline_simulated_prose` (**301/301**), `zone2_episodic.py::elevate_compacted_episode_turns` (**169/169**).
  - **Near 800-LOC non-grandfathered files:** `turn_exec/context_setup.py` (**752**), `turn_exec/phase1_to_3.py` (**719**), `composer/ComposerInputArea.tsx` (**754**), `clerk/stage0_dispatch.py` (**650**), `clerk/stage4_movement_gossip.py` (**647**).
- **Mitigation:**
  - Execute **Phase 0 (Headroom Extractions — zero behavior change)** before Phase A to carve cohesive helpers out of those grandfathered files/functions so **all** grandfathered files and functions remain strictly **`<=` baseline LOC (0 net LOC growth)**.
  - Place all substantial remote-comms logic inside dedicated new modules within existing subpackages (requiring no new `tach.toml` entries; verify with `tach check`):
    - `backend/app/engine/context/remote_comms.py`
    - `backend/app/engine/cognition/remote_comms.py`
    - `backend/app/engine/char_agent/remote_comms.py`
    - `backend/app/engine/clerk/remote_comms.py`
    - `frontend/src/utils/remoteComms.ts` / `frontend/src/components/chat/turnCard/RemoteCommsBadges.tsx`
  - Keep `vector_store.py` at **0 net LOC growth** (see Trap 4).
  - Run `backend/.venv/bin/python scripts/check_code_budgets.py --check` after Phase 0 and every subsequent phase.

### Trap 2 — Solo-Room UI Suppression (`TurnCognitionDrawer.tsx` & `LiveStreamingTurnCard.tsx`)
- **Trap:** Both [`LiveStreamingTurnCard.tsx:250`](../../../frontend/src/components/chat/LiveStreamingTurnCard.tsx#L250) (`if (isSoloStream) return null;`) and [`TurnCognitionDrawer.tsx:43`](../../../frontend/src/components/chat/turnCard/TurnCognitionDrawer.tsx#L43) (`if (turn.depth_index === 0 || isSoloTurn) return null;`) short-circuit completely on solo-room turns. Even if the backend streams Phase 3 `remote_comms` cognitions and saves `turn.cognitions`, the UI would hide the cognition drawer in empty rooms. Also `selectedCharId` defaults to `character.id`, which is `"__solo__"` or an absent character not in `turn.cognitions`.
- **Mitigation:** Gate solo suppression on *absence of evaluated cognitions* (`phase3Progress.orderedCharacterIds.length === 0` live; `Object.keys(turn.cognitions || {}).length === 0` committed), select `charIds[0]` when `character.id` is not in `charIds`, and keep `isSoloTurn` true for the stage header ("Alone in &lt;Location&gt;") and solo prose card styling.

### Trap 3 — Mixed-Room `raw_prose` Epistemic Leakage (`zone2_episodic.py`, `turn_verbatim.py`, `assembler.py`)
- **Trap:** On a mixed-room turn (player in a room with Viktor calling remote Yulia), `raw_prose` contains both Viktor's room actions and Yulia's comms reply:
  1. `extract_turn_id_from_vector_entry_id` (`turn_verbatim.py:207-221`) only handles `turn_priv_` and `turn_`; `turn_remote_{tid}::{cid}` would falsely match `turn_` and return `"remote_{tid}::{cid}"`, breaking working-window exclusion, deduplication, and elevation.
  2. `collect_missing_turn_verbatim_rows` (`turn_verbatim.py:224-337`) only selects `t.pre_turn_json` (not `t.post_turn_json`) and does not pass `remote_comms_character_ids`/`remote_comms_recaps` to `build_turn_verbatim_index_specs`, dropping `turn_remote_` rows during re-indexing or `.zcc` import.
  3. `elevate_compacted_episode_turns` (`zone2_episodic.py:662-710`) calls `filter_user_message_for_character` (which retains `public_text`) and reads `matched_turn.raw_prose` directly—leaking mixed-room prose when elevating a `turn_remote_` hit.
  4. In Storyteller multi-character `assembler.py:514-598`, if Yulia (remote-only witness of mixed Turn 10) later shares a room with Marcus, `any(did_character_witness_turn(...))` pulls Turn 10 into `working_window` and renders `turn.raw_prose` + `filter_user_message_for_character(..., zone_pov_char.id)`.
- **Mitigation:**
  - Create one shared anti-leak formatter (`format_turn_exchange_for_character` in `context/remote_comms.py`) used by **all three** callers: Zone 3 `assembler.py`, `build_cognition_recent_turns_tail`, and `elevate_compacted_episode_turns`:
    - For a physically present witness (or solo/remote-only turn): normal whisper-filtered rendering.
    - For a remote-only witness on a mixed-room turn (or a Storyteller `working_window` turn where **zero** active cast members were physically present): emit `@Name:` line(s) + `[Remote Comms Recap] <recap>` (falling back to `cognitions[cid].plan`), never `public_text` and never `raw_prose`.
  - In `turn_verbatim.py`: emit `turn_remote_{turn_id}::{cid}` (`character_id=cid`) for mixed-room remote targets alongside shared `turn_{turn_id}`; fix `extract_turn_id_from_vector_entry_id` to parse `turn_remote_`; select `t.post_turn_json` in `collect_missing_turn_verbatim_rows` and pass remote metadata to `build_turn_verbatim_index_specs`.
  - In `assembler.py`: keep `character_witnessed_turn_ids[cid]` scoped strictly to physical presence so shared `turn_{turn_id}` rows never match remote-only witnesses (while `turn_remote_` rows match directly via `row_cid == cid` in `vector_store.py:1165`).

### Trap 4 — `vector_store.search_memories_for_characters` Single-Query Architecture
- **Trap:** `vector_store.py:918-1177` (`search_memories_for_characters`) accepts only **one** shared `queries` + `mentioned_entities` list and unions `witnessed_by_char.values()` into `all_present_turn_ids` (`L1099-L1101`). Passing remote characters into `search_memories_for_characters` would run local room queries for remote targets and pollute `shared_scene_items` with remote history.
- **Mitigation:** Leave `search_memories_for_characters` strictly for local `present_characters` (**0 net LOC in `vector_store.py`**). Run an isolated `repo.vector_store.search_memories(...)` call per `remote_comms` character inside `engine/context/remote_comms.py`, passing queries and `mentioned_entities` derived strictly from that character's own `rw.raw_lines`, `exclude_location_id=rem_actual_loc_id`, `character_present_turn_ids=rem_physical_witnessed_turn_ids`, and `exclude_turn_ids=rem_wm_excluded_turn_ids`.

### Trap 5 — Phase 1 Solo-Room Blackout & Social-Only Check Filtering
- **Trap:** `phase1_pre/analysis.py` sets `analysis.character_checks = []` in `_normalize_phase1_speakers` (`L247-251`) and `analysis.character_rolls = {}` in `_resolve_phase1_dice_and_choices` (`L359-380`) when `is_solo=True`, while `_build_phase1_hints_and_user_prompt` (`L122-132`) tells the LLM `"set character_checks=[]"`, and `resolve_character_dice_checks` (`disclosures_and_dice.py:453-548`) loops only over `present_characters`.
- **Mitigation:** Update `_build_phase1_hints_and_user_prompt` to include a `Remote Comms Targets (Off-site — verbal/social checks ONLY)` section; retain remote checks in `_normalize_phase1_speakers` even on `is_solo=True` after filtering out non-verbal/physical skills via a deterministic social-skill allowlist; and resolve remote checks in `resolve_character_dice_checks` (via an explicit `remote_characters` keyword param) in both solo and occupied branches without touching `active_speaker_id`, `speaker_order`, or forced-roll speaker fallback.

### Trap 6 — Phase 5 Solo-Room Blackout, Wrong Roster Event & Missing State Hydration
- **Trap:** Several Phase 5 sites implicitly assume `ctx.scene_characters` is the entire character universe:
  - `stage0_dispatch.py:320` gates character roster entries on `if not ctx.is_narrator_turn and not ctx.is_solo_turn:` (the roster is emitted as `Phase4ProgressEvent(event="phase4_start", ...)`, *not* `phase5_roster` in `phase5_dispatch.py`).
  - `stage0_dispatch.py:366-375` hydrates `prev_states_by_char`, `raw_shards_by_char`, and `active_shards_by_char` only for `ctx.scene_characters`.
  - `stage5_memories_events_indexing.py:116-186` collects `new_memories`, runs `apply_extracted_character_memories(..., present_characters=ctx.scene_characters, ...)`, and runs shard compaction only for `ctx.scene_characters`.
  - `stage5_memories_events_indexing.py:499` writes `PostTurnStateDelta.character_names = {ch.id: ch.name for ch in ctx.scene_characters}`, omitting remote character names after page reload.
- **Mitigation:** Wire `ctx.remote_comms_characters` across all four Stage 0 / Stage 4A / Stage 5 sites (preserving each remote character's pre-turn `current_location_id`, never `ctx.active_location.id`, and running `resolve_post_turn_arc_objective` + memory extraction/compaction + `character_names` + `remote_comms_recaps` for remote targets).

### Trap 7 — Solo-Room Provisional Save When Calling `primary_character`
- **Trap:** When the player is alone in Room B (`is_solo=True` → `is_sentinel_scene=True` in `phase4_stream.py:328`) and calls `primary_character` (sitting in Room A), `_build_primary_participant_snapshots` (`L158-239`) skips provisional cognition preview because `is_sentinel_scene` is `True`, whereas calling any non-primary remote character applies provisional cognition in `_build_extra_participant_snapshots` (`L122-138`).
- **Mitigation:** In `_build_primary_participant_snapshots`, apply provisional cognition preview whenever `(not is_sentinel_scene or (ctx.is_solo and ctx.character.id in ctx.established_cognitions)) and not final_cognition.skipped`, while keeping `current_location_id = ctx.primary_true_loc_id`, `actor_id = "__solo__"`, and `is_solo=True`.

### Trap 8 — Pydantic v2 `require_schema_properties` on `CharacterAgentDelta`
- **Trap:** `CharacterAgentDelta` uses `require_schema_properties(exclude=("valence_delta", "arousal_delta"))`. Adding `remote_comms_recap: str | None = None` without excluding it would force every local 12B character agent call to populate `remote_comms_recap`. Conversely, passing the local schema to remote `character_agent` encourages local models to invent `items_obtained` or `location_transition="follow_player"` over radio.
- **Mitigation:** Exclude `"remote_comms_recap"` from `CharacterAgentDelta`'s default `require_schema_properties`; add `build_remote_character_agent_json_schema()` in `post_turn_deltas.py` (requiring `remote_comms_recap` and omitting `items_*`, `location_transition`, `target_location_id`, `physical_stance`, `physical_context`, `persona_secrets_disclosed_to`, and legacy float deltas); and deterministically enforce all hard-locked fields inside `engine/char_agent/remote_comms.py`.

### Trap 9 — `in_transit` Grounding & Appointment Extraction Interaction (`appointment_extractor/__init__.py`)
- **Trap:** The actual extractor lives at `backend/app/engine/appointment_extractor/__init__.py` (`extract_and_apply_dialogue_appointments`), and both `_extract_auto_appointments_from_dialogue` (`stage4_movement_gossip.py:372`) and `extract_and_apply_dialogue_appointments` (`L455`) short-circuit when `not co_present_characters and not co_present_npc_parties`—which skips all solo-room remote comms turns! Moreover, putting remote callers into `co_present_characters` would falsely treat them as physically co-located for `has_co_present_ongoing`, `end_only`, and auto-mirroring onto local bystanders.
- **Mitigation:** Add an explicit `remote_comms_characters: Sequence[CharacterRecord] = ()` parameter to `extract_and_apply_dialogue_appointments`, gate the empty-cast early return on `not co_present_characters and not co_present_npc_parties and not (not end_only and remote_comms_characters)`, render remote targets in a `[Remote Comms — Off-site]` prompt block, keep `has_co_present_ongoing`/`end_only` scoped to physical co-presence, and never auto-mirror remote-created appointments to uninvolved local bystanders. Note: `stage4_movement_gossip.py:566` runs off-screen movement before `_extract_auto_appointments_from_dialogue` (`L591`), which avoids same-turn travel races while letting remote targets travel starting on the next turn.

### Trap 10 — Local Bystanders Overhearing Quoted `@Remote:` Speech (`FR-3` Gap)
- **Trap:** `decompose_user_message` strips `@Remote:` lines out of `public_text`. Consequently, neither `cognition/runner.py:523-542` nor `filter_user_message_for_character` (`mentions.py:337-359`) currently surfaces quoted `"speech"` from `@Remote:` lines to co-present local bystanders, violating FR-3.
- **Mitigation:** Add `format_overheard_remote_speech(decomp)` in `engine/mentions.py` to inject quoted speech (never `sensory_parts`) from `remote_whispers` into local co-present characters' Phase 3 cognition input, and retain quoted remote speech (`[Player on comms]: "..."`, stripping `sensory_parts`) in `filter_user_message_for_character` for physically present witnesses.

### Trap 11 — Zone 1 KV-Cache Thrashing & `first_person` POV Safety
- **Trap:** Putting remote characters into `present_characters` or `build_zone1_static_system_prompt(..., co_present_characters=...)` breaks Zone 1–3 prefix caching and risks flipping `primary_is_present` or `actor_id` in `first_person` mode.
- **Mitigation:** Keep `present_characters`, `actor_id`, `effective_narrative_voice`, and `build_zone1_*` 100% driven by physical presence. All remote comms context (`<remote_comms_participants>`) lives exclusively in Zone 4 (`zone4_ephemeral.py` -> `context/remote_comms.py`).

### Trap 12 — `remote_comms_enabled=False`, Persistent UI Badges & `isNoop` Reload Drift
- **Trap:**
  - `useComposerSlashAndMentions.ts:304` calls `decomposeClientUserMessage` in `frontend/src/utils/mentions.ts`. If `remote_comms_enabled` is false, off-site characters must be hidden in the `@` picker and `decomposeClientUserMessage(..., { allowRemote: false })` must not classify manual `@Offsite:` lines as `remote` whispers.
  - On reload (after SSE progress maps are cleared), `computeAgentPillSpecs` (`turnCardHelpers.ts:72-156`) has only `turn.post_turn` and `turn.pre_turn`. Without checking `turn.pre_turn?.remote_comms_character_ids`, `Remote` badges on Phase 5 pills would vanish after refresh, and valid remote CARE/recap updates with `valence_delta === 0` / empty `updated_want` would falsely render `agent-pill--noop`.
- **Mitigation:** Thread `remoteCommsEnabled` into `useComposerSlashAndMentions`, `ComposerInputArea`, and `decomposeClientUserMessage`; derive `isRemote` in `computeAgentPillSpecs` from `progressItem?.channel === "remote_comms" || turn.pre_turn?.remote_comms_character_ids?.includes(agentKey)` and count `remote_comms_recap` / `affect_tone` / `objective_action !== "keep"` toward `mutations`; and surface `remote_comms_recap` inside `AgentChangesModal.tsx`.

### Trap 13 — Prompt Governance (`test_prompt_governance.py`), `.zcc` Remapping & Facade Seams
- **Trap:** Adding new prompt keys to `backend/app/prompts/defaults.py` breaks exact prompt-count assertions in `backend/tests/test_prompt_governance.py`. Additionally, `.zcc` import remaps `character_id` keys across `pre_turn_json` and `post_turn_json`, and existing tests monkeypatch facade modules (`phase2_context.py`, `phase3_cognition.py`, `phase5_clerk.py`, `character_agent.py`, `routers/campaigns.py`).
- **Mitigation:** Add **zero** new keys to `prompts/defaults.py` (reuse `character_cognition_system` and `character_post_turn_system` with remote-scoped user-prompt framing); update `backend/app/services/zcc/campaign_remap_turns.py` to remap `pre_turn.remote_comms_character_ids` and `post_turn.remote_comms_recaps` keys; preserve all facade re-exports and sentinel/resolver hooks; and run `npx tsc --typeRoots ./node_modules/@types --noEmit` for clean-room TypeScript safety.

---

## Post-Implementation Adversarial Audit (v0.124.0)

A six-way parallel audit (mentions/Phase 1/schemas, Phase 2, Phases 3–4, Phase 5/memory, frontend, tests) plus manual verification confirmed and fixed the following before merge. Each fix is pinned by tests in `backend/tests/test_remote_comms_audit_regressions.py`, strengthened `test_remote_comms_pipeline.py` / `test_remote_comms_memory_and_zcc.py`, and `frontend/src/components/__tests__/remoteCommsUi.test.tsx` (all verified to fail against the pre-fix code).

| Defect | Fix |
|---|---|
| Solo room + remote social roll dropped the player's own `__solo__` roll from every `character_rolls → resolved_roll` consumer (Zone 4 mechanics, discovery gating, UI); remote rolls could become `resolved_roll` (Phase 1 fallback and schema validator on reload) and drive room secret/prop/edge discovery or crit prop spawn | `PreTurnAnalysis.room_mechanics_rolls()`; remote ids excluded from `resolved_roll` selection; Zone 4 + turn-card roll lists append the solo roll on remote turns |
| Solo turn with ≥2 remote targets leaked one call's prose to the other target (Zone 3, cognition tail, elevation, `turn_verbatim`) | "Other remote targets on the turn" now classifies as mixed (recap-only) everywhere |
| Remote Phase 5 LLM prompt received full room prose on mixed turns (persisted into memories) and any shared `character_id=None` roll | Room prose withheld on mixed turns; own roll only; shard list capped like the local agent |
| 3-target cap bypassed in Phase 5 by the legacy heuristic fallback | Fallback runs only for legacy turns without persisted remote data |
| FR-3 overheard `[Player on comms]` speech never reached bystander history / local Phase 5; remote-target fallbacks could return room `public_text` | `filter_user_message_for_character` derives the present set from `remote_character_ids`; callers wired; remote fallbacks pass an empty present set |
| `turn_verbatim` treated solo remote turns as mixed (reply text lost) and omitted the shared row on mixed all-remote turns; backfill ignored the `{"cognitions": …}` wrapper | Physical-actor / multi-target classification; `turn_priv_…::cid` rows for solo; shared overheard row; wrapper unwrapped |
| `persona_secrets_disclosed_to` not reset; unsanitized log values; `remote_comms_medium` injected unescaped into an XML attribute; `is_verbal_social_skill("Social", "…unlock…")` rejected; Zone 3 first-person fallback / missing `[Narrator]` label; offline solo prose dropped replies in some branches | Targeted fixes in `char_agent/remote_comms.py`, `cognition/remote_comms.py`, both medium validators, `disclosures_and_dice.py`, `prompt_blocks.py`, `phase4_prose.py` |
| Chat bubble ignored `remote_comms_enabled` (bogus "Comms" card / dropped line when disabled); remote Phase 5 pills could show no-op for tone/objective-only updates | `renderUserMessageBubble(..., { allowRemote })`; remote-channel pill counting |

Not changed: remote cognition prompt assembly has no outer try/except (no concrete trigger found), and the disabled-setting history re-decomposition of off-site `@` lines is identical to pre-feature behavior.
