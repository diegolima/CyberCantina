---
feature: remote-comms-tier
target_version: TBD
document_type: frd
status: in_progress
last_updated: 2026-12-11
---

# Feature Requirements Document (FRD)
## First-Class Remote Comms (`remote_comms` Tier)

**Status:** Draft (pending user approval before production implementation)
**Companion Docs:** [REVIEW.md](./REVIEW.md) · [PLAN.md](./PLAN.md)

---

## 1. Problem Statement

Today, targeting an off-site character with `@Character Name:` in CyberCantina feels largely cosmetic:

1. **No Phase 2 Recall or Grounding:** [mentions.py](../../../backend/app/engine/mentions.py) tags off-site mentions as `MentionTargetScope.REMOTE` and populates `remote_whispers`, while Phase 1 only appends a one-line subtext note. Phase 2 ([assembler.py](../../../backend/app/engine/context/assembler.py)) runs zero memory/shard recall and zero CARE state projection for remote targets.
2. **No Phase 3 Cognition:** [cognition/runner.py](../../../backend/app/engine/cognition/runner.py) dispatches only `present_characters`. Remote characters produce no `<cognition>` (`<feeling>`, `<want>`, `<plan>`), and in empty/solo rooms Phase 3 immediately returns `{}`.
3. **Blind Phase 4 Prose:** Phase 4 receives only a bare line in `<directed_character_cues>` ([zone4_ephemeral.py](../../../backend/app/engine/context/zone4_ephemeral.py)) without the remote character's voice anchors, tagline, affective state, location, or tactical plan. In solo rooms, `<solo_scene_directive>` even warns against mentioning absent characters.
4. **Prose-Blind Phase 5 Heuristic:** [`_apply_remote_whisper_care_updates`](../../../backend/app/engine/clerk/stage4_characters.py) strips `raw_prose` to `""`, runs keyword heuristics on the player's whisper line alone, and skips `MemoryShard` extraction, `active_want`/`active_plan`/`arc_objective`, `relationship_notes`, and appointment/movement updates.
5. **Cross-Turn Amnesia (Contradicting Mechanics Docs):** [`was_character_present_on_turn`](../../../backend/app/engine/context/lore_scope.py) checks only physical co-location (`current_location_id == active_location_id`) or `actor_id`. On later turns, `did_character_witness_turn` returns `False` for remote targets, so they immediately forget prior comms exchanges in both Zone 3 working memory and `turn_verbatim` recall—contradicting the promise in `mechanicsCatalog.ts`.

Adding remote targets directly to `present_characters` would break epistemic isolation across rooms, risk accidental teleportation/inventory transfer, thrash the Zone 1 KV cache, and corrupt solo/`first_person` POV semantics. Instead, remote `@Character:` targets require a dedicated **`remote_comms` participant tier**.

---

## 2. Goals & Non-Goals

### Goals
1. **Dedicated `remote_comms` participant tier** across Phases 1–5 without altering `present_characters`, `scene_characters`, `current_location_id`, or room rosters.
2. **Per-world & per-campaign comms gating** (`remote_comms_enabled: bool = True`, optional `remote_comms_medium: str = ""` such as `"Commlink"`, `"Radio"`, or `"Sending Stone"`).
3. **Strict mixed-turn epistemic isolation:** Remote targets see *only* their own `@Name:` line (never `public_text`, active room props/exits, local bystanders, or other remote targets' lines); local bystanders hear the player's quoted `"speech"` from `@Remote:` lines (one side of a call), never unquoted cues or remote NPC thoughts.
4. **Zone 1 KV-cache preservation:** Keep Zone 1 untouched; inject compact `<remote_comms_participants>` cards in Zone 4 only.
5. **Remote Phase 3 cognition (`role="remote_comms"`):** Ground remote targets in their actual location (including `"En route from <Origin> to <Destination>"` when `in_transit`), dispatch even in solo/empty rooms, and frame `<plan>` around a comms response.
6. **Channel-scoped Phase 4 prose:** Preserve `is_solo` and `first_person` / `storyteller` local voice; render remote replies strictly via the comms channel with zero physical presence or cross-room visual description.
7. **Full Phase 5 remote character agent (`channel="remote_comms"`):** Update CARE (`visibility_ceiling="remote_comm"`), `MemoryShard`s, `active_want`/`active_plan`/`arc_objective`, user `relationship_notes`, a 1–2 sentence `remote_comms_recap` for mixed turns, and dialogue appointment extraction (`auto_extract_appointments`)—while hard-locking inventory, physical stance, immediate `location_transition`, persona secret disclosures, and co-present witness coupling/gossip.
8. **Verbal/social d20 checks** (`Persuasion`, `Deception`, `Intimidation`, `Negotiation`) against remote targets; keep `/choice` local-only.
9. **Anti-leak cross-turn memory:** Persist remote witnessing metadata (`remote_comms_character_ids` + `remote_comms_recaps`), restore Zone 3 working memory and `turn_verbatim` recall without leaking mixed-room prose, and exclude remote-only targets from shared `EpisodicChunkRecord.witness_character_ids`.
10. **UI & Docs parity:** `Remote` badges on Phase 3/5 cards and pre-turn social rolls (including solo rooms with remote comms), overflow notice (> 3 targets), World/Campaign Settings controls, `@` picker gating, `mechanicsCatalog.ts` sync, and planned wiki updates.

### Non-Goals
- Never add remote targets to `present_characters`, `scene_characters`, or the room header's "Present in Room" roster.
- No physical inventory/prop pickup, equipment changes, physical stance mutations, or immediate `location_transition` over remote comms.
- No Director `/choice` targeting for remote characters.
- No cross-room visual "split-screen" narration in Phase 4.
- No conference-call cross-visibility between multiple remote targets mentioned on the same turn.
- No peer witness coupling (`apply_co_present_witness_coupling`) or NPC-to-NPC room gossip propagation for remote targets.
- No verbal persona secret key disclosure over remote comms in this iteration.
- No SQLite `ALTER TABLE` schema migration; new turn fields live inside existing `pre_turn_json` and `post_turn_json` columns with safe defaults.
- No new system prompt keys in `backend/app/prompts/defaults.py` (preserve `test_prompt_governance.py` prompt counts; reuse `character_cognition_system` and `character_post_turn_system` with remote-scoped user-prompt framing).

---

## 3. Functional Requirements

### FR-1: World & Campaign Comms Settings (`remote_comms_enabled`, `remote_comms_medium`)
- **Schemas (`WorldGlobalRules` & `CampaignWorldSettings`, mirrored in `frontend/src/types/world.ts` & `frontend/src/types/turn.ts`):**
  - `remote_comms_enabled: bool = True`
  - `remote_comms_medium: str = ""` (max length `60`, whitespace-normalized/stripped; optional flavor label such as `"Commlink"`, `"Shortwave Radio"`, `"Sending Stone"`).
- **Propagation:**
  - Copied from `WorldGlobalRules` → `CampaignWorldSettings` on campaign creation (`db/repos/campaigns.py`).
  - Editable via campaign settings PATCH (`routers/campaign_routes/schemas_and_gate.py`, `prose_diagnostics_routes.py`), world validation (`validation_and_unsupported.py`), Workspace GM world proposals allowlist (`workspace_gm/world_proposals.py`), and World/Campaign Settings UI (`WorldInspectorModal.tsx`, `WorldInspectorSettingsTab.tsx`, `useWorldInspectorState.ts`, `worldInspectorActions.ts`).
- **Disabled Behavior (`remote_comms_enabled=False`):**
  - Frontend `@` composer picker (`useComposerSlashAndMentions.ts` / `ComposerInputArea.tsx`) hides off-site characters (retaining `@narrator` and locally present characters), and `decomposeClientUserMessage` (`frontend/src/utils/mentions.ts`) accepts `allowRemote` so manually typed `@Offsite:` lines are not flagged as `remote` whispers.
  - Backend message decomposition (`decompose_user_message(..., allow_remote_mentions=False)`) routes off-site `@Name:` lines into `public_text` instead of `remote_whispers`, ensuring zero remote pipeline execution.

### FR-2: Eligibility, Fan-Out Cap & Narrator Exclusion
- **Eligibility:** Any off-site campaign participant (`c.id not in present_char_ids` and `not c.id.startswith("__")`) addressed via `@Character Name:` in a non-narrator turn, **including characters currently `in_transit`**.
  - For an `in_transit` character, resolve a grounded location summary from their active `MovementPlan` (or their party's `MovementPlan` leg: `"En route from <Origin> to <Destination>"`), falling back to their last known location name if leg metadata is unavailable.
- **Fan-Out Cap:** `MAX_REMOTE_COMMS_TARGETS_PER_TURN = 3`.
  - Only the first `3` unique remote whisper recipients (preserving mention order) enter the `remote_comms` tier for that turn.
  - Any excess remote targets are skipped for Phases 1–5 and recorded by display name in `PreTurnAnalysis.remote_comms_overflow_names`.
  - When overflow occurs, `phase1_complete` carries `pre_turn.remote_comms_overflow_names`, surfaced via a non-blocking badge/notice in the turn UI (`TurnPreTurnBadges.tsx` / `LiveStreamingTurnCard.tsx`).
- **Narrator Turns (`is_narrator=True`):** Pure Narrator commands (`/look`, `/wait`, `/event`, `/narrate`) do not trigger remote comms cognition or post-turn agents.

### FR-3: Epistemic Isolation Rules (Mixed Turns)
- **What each remote target sees (Phases 2, 3, 5, and future Zone 3):**
  - Strictly **their own** `@Name:` whisper (`speech_parts` + `sensory_parts`).
  - **Never** `public_text`, **never** the player's `active_location` description/props/exits/local lore, **never** local bystanders or their `prior_cues`, **never** local mechanics rolls, and **never** other remote targets' `@OtherRemote:` lines.
- **What local bystanders in the room see (Phase 3 & future Zone 3):**
  - `public_text` plus any quoted `"speech"` inside `@Remote:` lines (representing the player speaking aloud into a comms device), explicitly appended via a helper (`format_overheard_remote_speech`) in local Phase 3 prompts and retained (`[Player on comms]: "..."`) in `filter_user_message_for_character` for physically present witnesses—never leaking unquoted `sensory_parts` from `@Remote:` lines and never leaking remote NPC thoughts.

### FR-4: Phase 1 Verbal/Social d20 Checks & `PreTurnAnalysis`
- Record resolved capped IDs and overflow names on `PreTurnAnalysis`:
  - `remote_comms_character_ids: list[str] = Field(default_factory=list)`
  - `remote_comms_overflow_names: list[str] = Field(default_factory=list)`
- Pass `remote_comms_characters` separately into Phase 1 analysis (`phase1_pre/analysis.py`, `heuristics.py`, `disclosures_and_dice.py`):
  - Update `_build_phase1_hints_and_user_prompt` to describe `Remote Comms Targets (Off-site — verbal/social checks ONLY)` and relax the solo-room `"set character_checks=[]"` instruction when remote targets exist.
  - **Allowed:** Verbal/social `CharacterCheckSpec` rolls (`Persuasion`, `Deception`, `Intimidation`, `Negotiation`, `Social`, `Bluff`, `Insight`) against a remote target resolved into `pre_turn.character_rolls[char_id]` using that remote character's `CharacterRecord` / state—**even when `is_solo=True`**.
  - **Forbidden:** Physical/proximity checks (`Stealth`, `Sleight of Hand`, `Athletics`, `Perception` of room props/exits) against remote targets (deterministically stripped/rejected in `_normalize_phase1_speakers`); adding remote IDs to `active_speaker_id` or `speaker_order`; letting remote targets hijack forced-roll speaker fallback on solo/occupied turns; or allowing `/choice` to target remote characters (`filter_choices_to_present` remains strictly local).

### FR-5: Phase 2 Scoped Recall & Zone 4 Remote Cards (KV-Cache Preservation)
- **Per-Target Scoped Vector & Shard Recall:** Because `vector_store.search_memories_for_characters` uses a single shared query list and unions witnessed turns into `shared_scene_items`, Phase 2 runs an isolated `repo.vector_store.search_memories(...)` call per `remote_comms` character (inside `engine/context/remote_comms.py`):
  - `queries` derived strictly from that character's own `rw.raw_lines` (never `public_text` or active room entities/lore).
  - `mentioned_entities` filtered strictly to entities appearing in that character's `rw.raw_lines`.
  - `exclude_location_id` set to the remote character's own `current_location_id` (not the player's `active_location.id`).
  - `character_present_turn_ids` restricted to turns where the remote character was *physically* present (`was_character_present_on_turn`), while `turn_priv_` and `turn_remote_` rows match directly via `row_cid == character_id`.
  - Never inject active room props, container lore, or room `shared_scene_items` into a remote target's cognition.
- **State Projection:** Project each `remote_comms` character's `CharacterStateSnapshot` to `target_elapsed` into `context_bundle.all_character_states` (keeping `current_location_id` untouched).
- **Zone 1 Unchanged:** Never modify `build_zone1_static_system_prompt`, `build_zone1_solo_system_prompt`, or `build_zone1_narrator_system_prompt` for remote targets, preserving 100% Zone 1–3 KV-cache reuse for the local room.
- **Zone 4 `<remote_comms_participants>` Block:** Render a compact Zone 4 section containing, per remote participant:
  - Name, ID, channel medium (`remote_comms_medium` or `"remote comms"`), and actual location / transit status (`"En route from X to Y"` or `LocationName`).
  - Concise tagline, communication style + up to 2 voice anchors, projected CARE summary (`mood_label`, trust/warmth stance toward player), and their established Phase 3 `<cognition>` (`<feeling>`, `<want>`, `<plan>`).

### FR-6: Phase 3 Remote Cognition (`role="remote_comms"`)
- Extend `CharacterSpotlightRole = Literal["primary_speaker", "co_present", "remote_comms"]` (`backend/app/schemas/turn/progress_and_episodes.py`, `frontend/src/types/turn.ts`).
- Dispatch `run_phase3_multi_cognition` whenever `not context.is_narrator and (context.present_characters or context.remote_comms_characters)`—so **empty/solo rooms with remote `@Character:` mentions execute Phase 3 cognition**.
- Include `remote_comms` entries in `Phase3RosterEntry` (ordered after local speakers) and emit standard `phase3_agent_start` / `phase3_agent_complete` events with `role="remote_comms"`.
- For `role="remote_comms"`, build the cognition prompt (reusing `character_cognition_system`) grounded in:
  - Their **own** location (or `"En route from <Origin> to <Destination>"`), without `active_location` props, exits, local lore, or `recent_arrivals_cue`.
  - `co_present_characters=[]`, `prior_cues=None`, `public_message=""` (omit `Shared Scene Action` completely), `char_whisper=rw`, and any social `char_roll` targeting them.
  - Explicit framing that this is a **remote comms exchange** (`remote_comms_medium` if set): frame `<plan>` around how they react over the channel (answer, probe, deflect, hang up, or commit to meet later) without teleporting into the player's room.
- Update `heuristic_character_cognition` fallback to support `role="remote_comms"` cleanly.
- In `phase4_stream.py` (`_build_primary_participant_snapshots` and `_build_extra_participant_snapshots`), preserve remote targets' true pre-turn `current_location_id` and apply provisional CARE cognition preview even when `ctx.is_solo` is `True` and `ctx.character.id in ctx.established_cognitions`.

### FR-7: Phase 4 Channel-Scoped Prose
- Keep `is_solo` driven strictly by `len(present_characters) == 0`, and keep `effective_narrative_voice` (`first_person` vs. `storyteller`) anchored to the physical room (`primary_is_present`).
- When `remote_comms_characters` is non-empty:
  - On solo turns, relax `<solo_scene_directive>` *only* to allow depicting comms replies from the named `<remote_comms_participants>` over the channel.
  - On all turns, instruct `<actor_directive>` (and `<remote_comms_participants>`) to depict remote characters **strictly through the comms channel** (voice on radio/earpiece, text message, sending spell, etc.)—never moving them into the room and never cross-cutting to visually narrate their off-site surroundings (and in `first_person` mode, never reading their thoughts telepathically).
- Update `build_offline_simulated_prose` so offline/test runs produce coherent remote comms responses in both solo and occupied rooms.

### FR-8: Phase 5 Remote Character Agent, CARE, Memories & Appointments
- Extend `Phase5RosterEntry` and `Phase5ProgressEvent` with `channel: Literal["local", "remote_comms"] = "local"` (mirrored on frontend `Phase5RosterEntry`, `Phase5ProgressEventPayload`, and `Phase4AgentProgressItem`).
- In `stage0_dispatch.py`:
  - Populate `ctx.remote_comms_characters` (excluding `is_narrator_turn`).
  - Include `ctx.remote_comms_characters` (`channel="remote_comms"`) in the `phase4_start` roster whenever `not ctx.is_narrator_turn` (including when `ctx.is_solo_turn=True`).
  - Hydrate `ctx.prev_states_by_char` (using each remote character's own pre-turn `current_location_id`, never `ctx.active_location.id`), `ctx.raw_shards_by_char`, and `ctx.active_shards_by_char` for `ctx.remote_comms_characters`.
- Dispatch the real LLM `character_agent` (via `_run_single_char_agent` / `run_character_post_turn_agent` with `channel="remote_comms"`) for every remote comms character, replacing the prose-blind heuristic in `_apply_remote_whisper_care_updates` (retaining heuristic fallback only when LLM fails and `allow_offline_fallback=True`):
  - **Prompt & Schema:** Reuse `character_post_turn_system` with remote-scoped user framing and pass `build_remote_character_agent_json_schema()` excluding local-only fields (`items_*`, `location_transition`, `target_location_id`, `physical_stance`, `physical_context`, `persona_secrets_disclosed_to`) and requiring `remote_comms_recap` (1–2 sentence summary of *only* what this character heard and replied over comms, ignoring any local room action).
  - **Unlocked Mutations (`stage4_characters.py`, `stage5_memories_events_indexing.py`):**
    - Full CARE state integration (`resolve_post_turn_care_state` with `cognition_impulse` from Phase 3, `char_roll` if any, `allowed_target_ids={"user"}`, `visibility_ceiling_by_target={"user": "remote_comm"}`).
    - `active_want`, `active_plan`, `arc_objective` transitions (`resolve_post_turn_arc_objective` recorded in `ctx.objective_transitions`), and user `relationship_notes` (preserving existing non-user notes).
    - `MemoryShard` extraction and compaction (`_process_character_memories_and_compaction` over `[*ctx.scene_characters, *ctx.remote_comms_characters]`).
    - `PostTurnStateDelta.character_names` includes remote characters, and `PostTurnStateDelta.remote_comms_recaps[char_id]` persists non-empty `remote_comms_recap` strings.
    - **Appointment extraction (`stage4_movement_gossip.py` & `appointment_extractor/__init__.py`):** Pass `remote_comms_characters` separately into `extract_and_apply_dialogue_appointments` when `auto_extract_appointments_enabled=True` (allowing extraction even on solo-room turns where `co_present_characters == []`), tagging remote targets `[Remote Comms — Off-site]` in the extractor prompt so agreements like `"Meet me at the Docks at 21:00"` create/reschedule/cancel appointments on that remote character's `MovementPlan`—while keeping `has_co_present_ongoing` / `end_only` / auto-mirroring strictly scoped to physically co-present units.
  - **Hard-Locked Invariants:**
    - `items_equipped = []`, `items_unequipped = []`, `items_obtained = []`, `items_removed = []`.
    - `location_transition = "stay_here"`, `target_location_id = None`.
    - `physical_stance` and `physical_context` preserved verbatim from `rem_prev`.
    - `persona_secrets_disclosed_to = {}`.
    - Excluded from `collect_relinquished_item_instances`, `apply_co_present_witness_coupling`, and room gossip propagation.

### FR-9: Cross-Turn Memory, Witnessing & UI Surface
- **Turn Witnessing (`lore_scope.py`):**
  - Update `did_character_witness_turn(turn, character_id, join_meta)` so that—after `join_meta` cutoff checks—a character witnesses turns where `was_character_present_on_turn(turn, character_id)` **or** `character_id in (turn.pre_turn.remote_comms_character_ids or ())`.
  - Keep `compute_episodic_chunk_witnesses` (`clerk/episodic.py`) strictly physical (`was_character_present_on_turn`) so remote-only targets never inherit shared episodic chunk summaries of rooms they never visited.
- **Anti-Leak Zone 3, Compaction Elevation & `turn_verbatim` Rendering:**
  - Classify a remote-witnessed turn as **solo/remote-only** vs. **mixed-room** (`is_mixed_room_turn`: any physically present NPC in `turn.character_states` at `active_location_id` or `turn.actor_id` is a physical NPC, or non-empty `public_text` alongside co-present witnesses):
    - **Solo / remote-only turn:** Future Zone 3 for that character includes their `@Name:` line(s) + `raw_prose`. `turn_verbatim` emits per-recipient `turn_priv_{turn_id}::{cid}` rows.
    - **Mixed-room turn:** Future Zone 3, `build_cognition_recent_turns_tail`, and `elevate_compacted_episode_turns` (`zone2_episodic.py`) include **only** that character's `@Name:` line(s) + `[Remote Comms Recap] <recap>` (from `turn.post_turn.remote_comms_recaps[cid]`, falling back to `turn.cognitions[cid].plan`), **never** `public_text` and **never** `raw_prose`. (Storyteller multi-character `working_window` in `assembler.py` applies the same anti-leak format whenever zero cast members were physically present on that turn.)
    - `turn_verbatim.py`: Emit per-recipient `turn_remote_{turn_id}::{cid}` rows (`character_id=cid`) for mixed-room remote comms turns alongside the shared `turn_{turn_id}` row (`character_id=None`, scrubbed of remote sensory cues); update `extract_turn_id_from_vector_entry_id` to parse `turn_remote_{tid}::{cid}` cleanly, and update `collect_missing_turn_verbatim_rows` to load `t.post_turn_json` so rebuilds and `.zcc` imports recreate `turn_remote_` rows.
    - `assembler.py`: Keep `character_witnessed_turn_ids[cid]` restricted to *physically present* turns so shared `turn_{turn_id}` rows never match remote-only witnesses, while `turn_remote_{turn_id}::{cid}` rows match directly via `row_cid == cid`.
- **Frontend UI Surface:**
  - **Solo-room cognition visibility:** Allow `LiveStreamingTurnCard.tsx` and `TurnCognitionDrawer.tsx` to render Phase 3 cognition tabs/drawers on solo-room turns whenever `phase3Progress.orderedCharacterIds.length > 0` (live) or `Object.keys(turn.cognitions || {}).length > 0` (committed), defaulting `selectedCharId` cleanly when `character.id` is absent/`"__solo__"`.
  - **`Remote` Badges & Persistent Reload State:** Render a distinct `Remote` badge (cyan/emerald semantic styling in `04f-agent-pills-and-telemetry.css`, never `--accent-rose`) on Phase 3 cognition tabs/headers (`role === "remote_comms"` or `cid in turn.pre_turn?.remote_comms_character_ids`), Phase 5 agent pills (`TurnFooterBar.tsx` + `turnCardHelpers.ts`, deriving `isRemote` from `progressItem.channel === "remote_comms"` OR `turn.pre_turn?.remote_comms_character_ids`, and counting `remote_comms_recap`/CARE changes so remote updates aren't marked `agent-pill--noop`), `AgentChangesModal.tsx` (showing `remote_comms_recap`), and `TurnPreTurnBadges.tsx` (remote social roll badge + `remote_comms_overflow_names` notice), while keeping the stage header's "Present in Room" roster strictly physical.
  - **World/Campaign Settings:** Add `Remote Comms` enabled toggle + optional `Comms Medium` text input across `WorldInspectorModal.tsx`, `WorldInspectorSettingsTab.tsx`, `useWorldInspectorState.ts`, and `worldInspectorActions.ts`.
  - **In-App & Wiki Docs:** Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`directing-whispers-privacy`, `memory-3-tier`, `spatial-parties`) and record planned `../cybercantina-wiki` updates in `PLAN.md`.
