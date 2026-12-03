---
feature: mid-campaign-add-character
target_version: 0.73.0
document_type: frd
status: completed
last_updated: 2026-12-03
---

# Feature Requirements Document (FRD)
## Mid-Campaign Character Addition

**Status:** Under Review (`TBD`)  
**Scope:** Backend (`schemas/character.py`, `db/schema.sql`, `db/repos/`, `db/vector_store.py`, `engine/context/`, `engine/cognition/`, `engine/clerk/`, `routers/campaign_routes/`, `services/zcc_campaign_io.py`) & Frontend (`types/`, `api/campaigns.ts`, `utils/`, `components/party/MovementPlanEditor.tsx`, `components/inspector/`, `components/world/`, `App.tsx`, `styles/`)

---

## 1. Problem Statement

CyberCantina already allows multi-character casts at campaign creation (`NewCampaignModal.tsx`) and contains an internal backend stub `POST /api/campaigns/{campaign_id}/characters` (`add_character_to_campaign` in `backend/app/db/repos/campaigns.py`), yet players and GMs have no UI or complete workflow to introduce pre-existing characters once a campaign is underway.

Exposing the existing stub as-is would also create severe narrative, epistemic, and branch-integrity defects:
1. **Branch Checkout Teleportation:** `campaign_characters` is campaign-global whereas `character_states` is per-turn. `turn_streaming.py` (`_execute_turn_stream_events_unlocked` and `retry_turn_phase5`), `turns.py` (`_build_active_branch_state_fields`), `campaign_spatial.py` overrides, and frontend `buildCampaignCharacterEntries` read `campaign.participant_character_ids` or fall back to `parent_turn.character_state`, which teleports or leaks characters added on future/sibling branches onto turns where they never joined.
2. **Epistemic Memory Leaks:** Even when a newly added character lacks prior `character_states` rows, `vector_store.py`'s `shared_scene_items` shares `episodic_chunk` and `turn_verbatim` entries witnessed by *any* co-present character into Phase 3 Cognition and Zone 4 recall, Zone 2 renders all branch `episodic_chunks` unconditionally, Storyteller Zone 3 pools all co-present characters' turns, and Phase 5 compaction (`compute_episodic_chunk_witnesses`) evaluates raw presence without join cutoffs.
3. **Missing Placement, Mind-State & Route Controls:** The existing endpoint accepts only `(character_id, location_id)` without world-membership checks, Player-Mode spoiler guards, `arc_objective` / `active_want` / `active_plan` overrides, off-screen `MovementPlan` assignment, same-room entry mode (`"arrived"` vs. `"present_for_stay"`), duplicate-add protection, concurrency locking, or same-turn undo removal.

---

## 2. Goals & Non-Goals

### Goals
1. **Mid-Campaign Addition UI (`LiveInspector` + `WorldCodexTab`):** Allow users to add any eligible pre-existing character (not archived/`pending_deletion` and not already active on the current branch) during an active campaign via a dedicated `AddCampaignCharacterModal`.
2. **Spoiler-Safe Location & Route Scoping:** Support adding characters in both **Player Mode** (`unlock_lore == false`) and **GM Mode** (`unlock_lore == true`). Restrict placement locations and off-screen movement destinations to `non_secret_reachable_location_ids` in Player Mode, and unlock all world locations + secret links in GM Mode.
3. **Configurable Initial State & Off-Screen Route:** Require Character + Location upfront; pre-fill `arc_objective` (`summary` + `deadline_cue`), `active_want`, and `active_plan` from `character.baseline_psyche` inside a collapsible **"Customize Initial State & Route"** section; and embed `MovementPlanEditor` (gated behind an opt-in **"Assign off-screen movement plan"** toggle, including Clerk "Suggest Route") when placed in an off-screen location.
4. **Explicit Same-Room Entry Choice & Arrival Cue:** When placed in the player's current room (`active_location_id`), default to **"Just arrived (no prior turn context)"** with an arrival cue injected into the next turn (zero extra LLM call), while offering an explicit opt-in **"Already present in this scene"** mode granting read-time witness access to the player's current continuous stay in that room without mutating historical turns.
5. **Full Engine Epistemic Hardening:** Guarantee that newcomers do not inherit other characters' witnessed episodes/turns in Phase 3 Cognition/RAG, Zone 2 `STORY SO FAR`, Phase 5 episodic compaction, or mixed-room Phase 4 prose.
6. **Undo Safety & Branch-Scoped Roster Integrity:** Fix the branch-checkout teleportation bug across backend and frontend, support sibling-branch joins cleanly, lock mutations via `campaign_turn_gate`, and allow removing a character who was just added on the current leaf turn before any new turn advances (including clean reconciliation of any leaf-turn parties or memories).

### Non-Goals
- Creating brand-new characters inline inside the campaign modal (users select pre-existing characters from their library).
- Automatic retroactive context without user opt-in when placed in the current room.
- Backfilling or mutating `character_states` on historical `turn_nodes` (all continuous-stay witnessing is read-time only).
- Removing characters mid-campaign after turns have been played with them (removal is strictly scoped to undoing an add on the current leaf turn).

---

## 3. Core Invariants

1. **Historical Immutability:** Adding a character mid-campaign only writes/modifies state on the current `leaf_turn` (`character_states` + `campaign_characters`). Earlier `turn_nodes`, `character_states`, and `episodic_chunks` are never mutated.
2. **Branch-Scoped Roster Authority:** A character's membership and presence on any branch/turn is determined strictly by `turn.character_states` on that branch's `parent_turn`/`leaf_turn` (never by unconditional fallback to `campaign_characters` or `parent_turn.character_state`). `campaign_characters` remains the campaign-wide reference ledger for character deletion/CoW protection.
3. **Player-Mode Zero-Spoiler Guarantee:** When `campaign.world_settings.unlock_lore == false`, neither the placement location list, movement destination list, nor Clerk route suggestions may expose unrevealed secret rooms or secret links (`403` on server rejection).
4. **Epistemic Cutoff Enforcement:**
   - Under `entry_mode == "arrived"`, the newcomer's witness cutoff excludes `turn.depth_index <= join_meta.joined_at_depth` (including `joined_at_turn_id` itself!) and all prior `episodic_chunks` / `turn_verbatim` entries.
   - Under `entry_mode == "present_for_stay"`, the newcomer's read-time witness floor is `join_meta.witness_from_depth` (the earliest turn of the player's unbroken stay in `active_location_id` leading up to `joined_at_turn_id`). Sealed `episodic_chunks` are witnessed only if the entire chunk falls inside `[witness_from_depth, joined_at_depth]` (no straddling chunks from prior rooms).
5. **No Cross-Character RAG Contamination in Cognition:** Phase 3 Cognition never receives `episodic_chunk` or `turn_verbatim` rows from `shared_scene_items` that were only witnessed by other co-present characters.
6. **Concurrency & Finalization Safety:** `POST /api/campaigns/{campaign_id}/characters` and `DELETE /api/campaigns/{campaign_id}/characters/{character_id}` acquire `campaign_turn_gate.lock_for(campaign_id)` and reject mutations if `leaf_turn.telemetry.phase5_pending` is `True` (`409`).

---

## 4. Data Model & Persistence

### 4.1 `CharacterJoinMetadata` (`backend/app/schemas/character.py`)
Add `CharacterJoinMetadata(BaseModel)` and attach `join_meta: CharacterJoinMetadata | None = None` to `CharacterStateSnapshot`:

| Field | Type | Default | Semantics |
| :--- | :--- | :--- | :--- |
| `joined_at_turn_id` | `str` | required | Turn ID on which the character joined this branch (`root_turn_id` or mid-campaign `leaf_turn.id`). |
| `joined_at_depth` | `int` | required | `depth_index` of `joined_at_turn_id`. |
| `join_location_id` | `str` | required | Location ID where the character entered. |
| `entry_mode` | `Literal["arrived", "present_for_stay"]` | `"arrived"` | Whether the character just entered (`"arrived"`) or was already present during the current continuous room stay (`"present_for_stay"`). |
| `witness_from_turn_id` | `str \| None` | `None` | Earliest turn ID of the continuous stay when `entry_mode == "present_for_stay"`. |
| `witness_from_depth` | `int \| None` | `None` | `depth_index` of `witness_from_turn_id` when `entry_mode == "present_for_stay"`. |
| `arrival_cue_pending` | `bool` | `False` | `True` when added to `active_location_id` with `entry_mode == "arrived"`; consumed on the next committed child turn. |

Helper method on `CharacterJoinMetadata`:
- `without_pending_arrival_cue() -> CharacterJoinMetadata`: returns `self` if `not self.arrival_cue_pending`, else `self.model_copy(update={"arrival_cue_pending": False})`.

### 4.2 SQLite Schema & Snapshot Propagation
- Add `join_meta_json TEXT NULL` to `character_states` in `backend/app/db/schema.sql`.
- Add idempotent `ALTER TABLE character_states ADD COLUMN join_meta_json TEXT NULL` migration in `SchemaInitMixin` (`backend/app/db/repos/schema_init.py`).
- Propagate `join_meta_json` across **every** read, write, clone, and restore boundary:
  - `turns.py`: `_populate_turn_character_states`, `_row_to_turn_node`, `get_turn_node`, `get_branch_turn_chain`, `list_campaign_turn_nodes`, `save_turn_node` (both explicit states and cloned `parent_cs_rows`, clearing `arrival_cue_pending = False` when `parent_turn_id is not None`), `update_turn_post_clerk` (selecting `join_meta_json` in `live_row`, preserving it on upsert), and `restore_turn_canonical_states`.
  - `turn_streaming.py`: `initial_char_state`, `canonical_primary_state`, `extra_character_states`, `canonical_extra_states` preserve `join_meta.without_pending_arrival_cue()`.
  - `clerk/pipeline.py`: narrator/solo `base_snap`, standard `base_snaps_by_char[ch.id]`, and off-screen `rebuilt` preserve `join_meta.without_pending_arrival_cue()`.
  - `campaign_spatial.py`: `override_character_location` clears `arrival_cue_pending = False` if relocating a character away from `join_meta.join_location_id` on `leaf_turn`.
  - `zcc_campaign_io.py`: export and import `join_meta_json` on `character_states` (remapping `joined_at_turn_id`, `witness_from_turn_id`, and `join_location_id` on import; defaulting gracefully to `None` for legacy `.zcc` archives).

---

## 5. Functional Requirements

### FR-1: Continuous-Stay Calculation
Given `branch_turns` ordered root-to-leaf and `active_location_id = leaf_turn.world_snapshot.active_location_id`:
- Walk backward from `leaf_turn` (`index = len(branch_turns) - 1` down to `0`) while `turn.world_snapshot.active_location_id == active_location_id`.
- The earliest matching turn in that unbroken suffix defines `witness_from_turn_id = turn.id` and `witness_from_depth = turn.depth_index`.
- Exposed cleanly in both backend (`compute_continuous_stay_start` helper) and frontend (`computeContinuousStayInfo` pure helper) so the modal displays exact turn depth and witnessed turn count before submission.

### FR-2: Epistemic Witness Resolution & Context Hardening
1. **Read-time Witness Predicate (`did_character_witness_turn` in `engine/context/lore_scope.py`):**
   - Resolve `join_meta` from the character's latest active-branch `CharacterStateSnapshot`.
   - If `join_meta is None`: preserve existing `was_character_present_on_turn(turn, character_id)` behavior (campaign starters and legacy saves).
   - If `join_meta.entry_mode == "arrived"`: return `False` for any `turn.depth_index <= join_meta.joined_at_depth`; otherwise use `was_character_present_on_turn(turn, character_id)`.
   - If `join_meta.entry_mode == "present_for_stay"`:
     - If `turn.depth_index > join_meta.joined_at_depth`: use `was_character_present_on_turn(turn, character_id)`.
     - If `join_meta.witness_from_depth is not None and join_meta.witness_from_depth <= turn.depth_index <= join_meta.joined_at_depth`: return `True` if `turn.actor_id != "__arrival__"` and `turn.world_snapshot.active_location_id == join_meta.join_location_id`.
     - Otherwise return `False`.
2. **Sealed Episodic Chunk Witness Check (`did_character_witness_chunk` in `lore_scope.py`):**
   - If `join_meta is None`: preserve existing check (`cid in chunk.witness_character_ids` or fallback to `was_character_present_on_turn` on constituent turns).
   - If `join_meta.entry_mode == "arrived"`: chunk is witnessed only if `chunk.start_turn_depth > join_meta.joined_at_depth` AND (`character_id in chunk.witness_character_ids` or constituent witnessed turns exist).
   - If `join_meta.entry_mode == "present_for_stay"`: chunk is witnessed if `character_id in chunk.witness_character_ids` (for post-join chunks where `chunk.start_turn_depth > join_meta.joined_at_depth`) OR (`witness_from_depth is not None and chunk.start_turn_depth >= witness_from_depth and chunk.end_turn_depth <= joined_at_depth`). Chunks straddling `witness_from_depth` (`start < witness_from_depth <= end`) are **excluded** at chunk level so earlier rooms cannot leak; eligible turns inside `[witness_from_depth, joined_at_depth]` remain recallable via `turn_verbatim` and Zone 3 working memory.
3. **Phase 5 Compaction Witness Integrity (`clerk/episodic.py` & `clerk/pipeline.py`):**
   - `compute_episodic_chunk_witnesses(turns, join_metas=...)` evaluates constituent turns with `did_character_witness_turn` and rejects straddling `"present_for_stay"` chunks (`chunk_start_depth < join_meta.witness_from_depth`) so `"arrived"` or partial-stay newcomers are never baked into sealed `episodic_chunks.witness_character_ids`.
4. **Phase 3 Cognition & Scoped RAG Isolation (`vector_store.py`, `assembler.py`, `cognition/heuristics.py`, `cognition/runner.py`):**
   - `assembler.py` computes `join_metas` from `leaf_turn.character_states`, builds `character_witnessed_turn_ids`, `exclude_turn_ids_by_char`, and join-scoped `episodic_chunk_witnesses` via `did_character_witness_turn` / `did_character_witness_chunk`, and passes them into `vector_store.search_memories_for_characters`.
   - `select_cognition_recalled_items` (in `cognition/heuristics.py`) only admits `lore`, `location_lore`, and `container_lore` from `shared_scene_items` (never another character's `episodic_chunk` or `turn_verbatim`), while keeping `character_recalled_items` strictly witness-filtered.
   - `build_cognition_witnessed_synopsis_strip` and `build_cognition_recent_turns_tail` receive and honor `join_meta` via `did_character_witness_chunk` and `did_character_witness_turn`.
   - When meeting a newcomer alone (no veteran present in the room), `shared_scene_items` naturally contains zero `episodic_chunk` / `turn_verbatim` entries from prior turns because `character_witnessed_turn_ids` for present characters excludes them.
5. **Zone 2 (`STORY SO FAR`) & Zone 3 Working Memory Filtering (`assembler.py`):**
   - When `not is_narrator and not eff_is_solo`, filter `episodic_chunks` rendered into Zone 2 to chunks witnessed by at least one character in `present_characters` (using `did_character_witness_chunk`).
   - Filter Zone 3 `working_window` turns using `did_character_witness_turn` (and `storyteller` casts check `any(did_character_witness_turn(t, c.id, join_metas.get(c.id)) for c in storyteller_cast)`).
6. **Zone 4 `<epistemic_boundaries>` & Pending Arrival Cue (`assembler.py`, `zone4_ephemeral.py`, `turn_streaming.py`):**
   - **Mixed-Room `<epistemic_boundaries>`:** When co-present characters have differing effective knowledge floors (e.g., veterans with floor `0` alongside a newcomer with floor `> 0`, or two newcomers with different floors), inject `<epistemic_boundaries>` in Zone 4 naming each newcomer's exact cutoff turn/rule so Phase 4 prose honors character knowledge boundaries across Zone 2, Zone 3, and mixed `<recalled_memories_and_lore>`.
   - **Pending Arrival Cue:** Centralize pending-arrival rendering in `_safe_recent_arrivals_cue` (`assembler.py`, reused by `turn_streaming.py`) so any present character on `leaf_turn` with `st.join_meta?.arrival_cue_pending == True` and `st.current_location_id == st.join_meta.join_location_id` emits a concise arrival note (e.g., `"{Name} has just arrived at {Location} and has not witnessed earlier events here."`) without an extra LLM call.

### FR-3: API Contracts (`backend/app/routers/campaign_routes/`)

#### `POST /api/campaigns/{campaign_id}/characters`
- **Request (`CampaignAddCharacterRequest`):**
  - `character_id: str`
  - `location_id: str | None = None` *(optional at API schema level for backward compatibility with existing tests, defaulting to `leaf_turn.world_snapshot.active_location_id` when omitted; UI always supplies `location_id` explicitly)*
  - `entry_mode: Literal["arrived", "present_for_stay"] = "arrived"`
  - `arc_objective_summary: str | None = None`
  - `arc_objective_deadline: str | None = None`
  - `active_want: str | None = None`
  - `active_plan: str | None = None`
  - `movement_plan: MovementPlanUpdateRequest | None = None`
- **`arc_objective` Resolution (`req.model_fields_set`):**
  - `"arc_objective_summary"` **not** in `fields_set` (or `None` when omitted): seed from `character.baseline_psyche.default_objective` with `set_at_turn_depth = leaf_turn.depth_index` (if present).
  - `"arc_objective_summary"` explicitly provided and `.strip() == ""`: clear `arc_objective` to `None` (ignoring `arc_objective_deadline`).
  - `"arc_objective_summary"` non-empty: construct `CharacterObjective(summary=summary.strip(), deadline_cue=(deadline.strip() if deadline and deadline.strip() else None), set_at_turn_depth=leaf_turn.depth_index)`.
  - `active_want` / `active_plan`: use trimmed non-empty value if provided, else fall back to `character.baseline_psyche.default_want` / `default_plan`.
- **Exact Error Status Mapping:**
  - `404 Not Found`: campaign, character, or `location_id` does not exist (or not owned by `current_user`).
  - `400 Bad Request`: `character.pending_deletion` is `True` *(preserves `test_engine_and_branches.py` L836)*.
  - `409 Conflict`: `leaf_turn.telemetry.phase5_pending` is `True`, OR `character_id` is already present in `leaf_turn.character_states`.
  - `403 Forbidden`: `not campaign.world_settings.unlock_lore` AND (`location_id not in non_secret_reachable_location_ids` OR `movement_plan` uses secret locations / secret link overrides / blocked-link bypasses).
  - `422 Unprocessable Entity`: `location.world_id != campaign.world_id`, OR `entry_mode == "present_for_stay"` with `location_id != leaf_turn.world_snapshot.active_location_id`, OR `movement_plan` (`not clear`) with `location_id == leaf_turn.world_snapshot.active_location_id`, OR invalid `movement_plan` payload.

#### `DELETE /api/campaigns/{campaign_id}/characters/{character_id}`
- Acquires `campaign_turn_gate.lock_for(campaign_id)`.
- **Exact Error Status Mapping:**
  - `404 Not Found`: campaign does not exist, OR `character_id` is not in `leaf_turn.character_states`.
  - `409 Conflict`: `leaf_turn.telemetry.phase5_pending` is `True`, OR `character_id == campaign.character_id`, OR `leaf_turn.actor_id == character_id`, OR `join_meta is None` or `join_meta.joined_at_turn_id != leaf_turn.id`.
- **Atomic Cleanup & Party Reconciliation:**
  - Remove `(leaf_turn.id, character_id)` from `character_states`.
  - Reconcile `leaf_turn.world_snapshot.parties`: remove `character_id` from any party on `leaf_turn`. If a player party has only `USER_PARTY_MEMBER_ID` left, dissolve it; if an NPC party drops below 2 members, dissolve it and transfer its `movement_plan` (if any and non-conflicting) or leave the remaining member solo, persisting updated `parties_json` on `world_state_snapshots`.
  - If zero `character_states` rows remain for `(campaign_id, character_id)` across all turns in the campaign, prune `(campaign_id, character_id)` from `campaign_characters`, `campaign_character_memories`, and campaign-scoped `character_shard` rows in `vector_entries`.
  - Return updated `CampaignStateBundle`.

#### `POST /api/campaigns/{campaign_id}/movement-plan/suggest`
- Extend `unit_id` lookup for `unit_kind == "solo"` so if `cid` is not in `bundle.character_records`, it loads the owner-accessible `CharacterRecord` via `repo.get_character(cid, owner_id=current_user.id)` (rejecting `pending_deletion` with `400`, missing with `404`), and uses `req.start_location_id` (validated against `allowed_ids`) so Clerk "Suggest Route" works inside `AddCampaignCharacterModal`.

### FR-4: Frontend UI & UX
1. **Triggers:**
   - `+ Add Character` button in `LiveInspector.tsx` (`Here` header) and `WorldCodexTab.tsx` (`Major Characters` section, `id === "major_characters"`). Disabled when `isMutatingLocked` (streaming or `phase5_pending`).
   - Prop-drilling chain for Codex integration: `App.tsx` -> `WorldInspectorModal.tsx` -> `WorldCodexTab.tsx` -> `CodexCharacterDetail.tsx`.
2. **`AddCampaignCharacterModal.tsx`:**
   - **Character Picker:** Single-select list reusing `characterWorldFilter.ts`, `CharacterWorldBadge.tsx`, and `WorldFilterSelect.tsx`, defaulting world filter to `campaign.world_id` (when ≥1 eligible character belongs to it, otherwise `""`), with search input and "All worlds" access, excluding `pending_deletion` and characters already in `bundle.character_states`.
   - **Mandatory Location Picker:** `<select>` showing `bundle.visible_locations` (in GM Mode, all world locations; in Player Mode, reachable non-secret locations via `computeNonSecretReachableLocationIds`), highlighting the player's current room (`active_location.name (Current location)`).
   - **Conditional Same-Room Entry Selector:** Shown when `locationId === activeLocation.id`:
     - **Just arrived** *(default)* — *"Starts with zero prior turn knowledge; next turn notes their arrival."*
     - **Already present in this scene** — *"Sees turns from your continuous stay in this room since Turn {depth} ({count} turn(s))."*
   - **1st-Person Voice Note:** Inline notice when `campaign.world_settings.narrative_voice === "first_person"` noting that scenes with the primary character remain 1st-person while scenes meeting the newcomer alone use Storyteller POV.
   - **Collapsible "Customize Initial State & Route":**
     - Pre-filled from selected character's `baseline_psyche`:
       - **Arc Objective** (singular `summary`) + **Objective Deadline** (`deadline_cue`, disabled when `summary` is empty)
       - **Scene Want** (`active_want`)
       - **Action Plan** (`active_plan`)
     - **Off-Screen Movement Plan (`MovementPlanEditor`):** Shown only when `locationId !== activeLocation.id` (hidden with a brief note when placed in the player's current room). Gated behind an explicit **"Assign off-screen movement plan"** checkbox (unchecked by default -> `movement_plan: null`); when checked, renders `MovementPlanEditor` in `draftMode` emitting live `MovementPlanUpdatePayload | null` via `onDraftChange` and passing `start_location_id: locationId` + `unit_id: selectedCharacter.id` to `onSuggest`.
3. **Branch-Scoped Roster & Undo Control:**
   - `buildCampaignCharacterEntries` (`codexHelpers.ts`) resolves active character IDs from `bundle.character_states` (keeping `primaryCharacter.id` first) so off-branch characters never appear on earlier checked-out branches.
   - Show `"Remove (added this turn)"` on `CharacterRow.tsx` and `CodexCharacterDetail.tsx` (`Current` tab header) strictly when `canUndoLeafAddedCharacter(...)` is true (`state.join_meta?.joined_at_turn_id === leafTurn.id && character.id !== campaign.character_id && leafTurn.actor_id !== character.id`), disabled when `isMutatingLocked`.
   - `App.tsx` updates `activeCampaignBundle` and syncs `campaigns` list metadata (`participant_character_ids`) after add/remove.
