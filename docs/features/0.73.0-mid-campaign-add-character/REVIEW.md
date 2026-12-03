---
feature: mid-campaign-add-character
target_version: 0.73.0
document_type: review
status: completed
last_updated: 2026-12-03
---

# Pre-Implementation Architectural Review
## Mid-Campaign Character Addition

This document catalogs codebase traps, subtle interactions, and boundary invariants verified in the current repository before implementation (including findings from pre-implementation adversarial audit).

---

### Trap 1: Same-Turn Witness Leak on `joined_at_turn_id`
- **Where:** `backend/app/db/repos/campaigns.py` (`add_character_to_campaign`, L579-L605) & `backend/app/engine/context/lore_scope.py` (`was_character_present_on_turn`, L292-L309).
- **Issue:** Adding a character mid-campaign writes their initial `CharacterStateSnapshot` onto `leaf_turn.id`. Without join-aware checks, `was_character_present_on_turn(leaf_turn, new_char_id)` inspects `leaf_turn.character_states[new_char_id].current_location_id == active_location_id` and returns `True`! That leaks `leaf_turn`'s dialogue/prose into Zone 3 working memory and `turn_verbatim` RAG even when the user chose `"arrived"` (zero prior context).
- **Mitigation:** Introduce `did_character_witness_turn(turn, character_id, join_meta)` and `did_character_witness_chunk(chunk, character_id, branch_turns, join_meta)` in `lore_scope.py`, re-exported via `engine/context/__init__.py` and `engine/phase2_context.py`. When `join_meta.entry_mode == "arrived"`, return `False` for every turn with `turn.depth_index <= join_meta.joined_at_depth`. Keep `was_character_present_on_turn` intact for physical presence on a turn and route all epistemic filtering through join-aware witness predicates.

### Trap 2: Branch Checkout / Rewind Teleportation Across Backend & Frontend
- **Where:**
  - `backend/app/routers/campaign_routes/turn_streaming.py`: `_execute_turn_stream_events_unlocked` (L240-L253, L350-L356) AND `retry_turn_phase5` (L1860-L1931)
  - `backend/app/db/repos/turns.py`: `_build_active_branch_state_fields` (L1627-L1644)
  - `backend/app/db/repos/campaign_spatial.py`: `override_character_location` (L454-L465, L547), `override_character_physical_state` (L597), `override_character_objective` (L642)
  - `frontend/src/components/world/codexHelpers.ts`: `buildCampaignCharacterEntries` (L941-L947)
- **Issue:**
  1. `turn_streaming.py` loads `participants` from `campaign.participant_character_ids` (campaign-global `campaign_characters`), then filters `present_characters` via `parent_turn.character_states.get(c.id, parent_turn.character_state)`. Checking out Turn 5 after adding Character B on Turn 10 causes `.get(...)` to fall back to the primary character's location—teleporting B into Turn 5! `retry_turn_phase5` similarly loads from `campaign.participant_character_ids`.
  2. `_build_active_branch_state_fields` unions `campaign.participant_character_ids` into `char_ids`, leaking off-branch characters into `bundle.character_records`.
  3. `campaign_spatial.py` override methods validate against `campaign.participant_character_ids`, allowing `override_character_location` to silently run a 0-row `UPDATE` and return HTTP 200 on an off-branch character.
  4. `buildCampaignCharacterEntries` iterates `bundle.campaign.participant_character_ids` instead of `bundle.character_states`.
- **Mitigation:** Treat `turn.character_states` (on `parent_turn` / `saved_turn` / `leaf_turn`) as the single authoritative branch roster across `turn_streaming.py`, `turns.py`, `campaign_spatial.py`, and `codexHelpers.ts` (falling back to `campaign.character_id` only if `character_states` is empty).

### Trap 3: Raw `CharacterStateSnapshot(...)` Constructors Silently Wiping `join_meta` on Turn +1
- **Where:**
  - `backend/app/routers/campaign_routes/turn_streaming.py` L1451 (`initial_char_state`), L1439 (`canonical_primary_state`), L1488 (`canonical_extra_states`)
  - `backend/app/engine/clerk/pipeline.py` L1678 (`base_snap` narrator/solo path), L1816 (`base_snaps_by_char[ch.id]` standard Phase 5 path), L2160 (`rebuilt` off-screen path)
- **Issue:** Unlike `model_copy`, raw `CharacterStateSnapshot(...)` constructor calls construct a fresh instance and omit any newly added field unless explicitly passed—silently resetting `join_meta = None` after Turn +1 and erasing the character's epistemic cutoff!
- **Mitigation:** Add `CharacterJoinMetadata.without_pending_arrival_cue()` on the schema (`backend/app/schemas/character.py`) and pass `join_meta=(prev.join_meta.without_pending_arrival_cue() if prev.join_meta else None)` in all three raw constructors and `model_copy` updates.

### Trap 4: `update_turn_post_clerk` and Explicit-Column Turn SQL Queries Omitting `join_meta_json`
- **Where:** `backend/app/db/repos/turns.py`:
  - `update_turn_post_clerk` (L773-L839)
  - `get_turn_node` (L1140-L1166)
  - `get_branch_turn_chain` (L1223-L1249)
  - `list_campaign_turn_nodes` (L1278-L1305)
  - `_row_to_turn_node` (L2132) and `_populate_turn_character_states` (L1050-L1117)
  - `save_turn_node` (L428-L518) and `restore_turn_canonical_states` (L2020-L2075)
- **Issue:** All three turn-fetch queries select explicit `cs.*` columns rather than `cs.*` wildcard, and `update_turn_post_clerk` overwrites `character_states` rows with explicit column lists (`L775`, `L792-L839`). Missing `join_meta_json` in any of these drops `join_meta` on Phase 5 completion or reload.
- **Mitigation:** Add `join_meta_json` to every `SELECT`, `INSERT`, `ON CONFLICT DO UPDATE`, and hydrator in `turns.py`, plus `save_turn_node` (clearing `arrival_cue_pending=False` on new child turns) and `zcc_campaign_io.py` (L1893-L1934).

### Trap 5: Phase 5 Compaction Baking `"arrived"` Newcomers into Pre-Arrival Chunks + Straddling Chunks
- **Where:** `backend/app/engine/clerk/episodic.py` (`compute_episodic_chunk_witnesses`, L40-L64), `backend/app/engine/clerk/pipeline.py` (L2600), and `backend/app/engine/context/zone2_episodic.py`.
- **Issue:**
  1. `compute_episodic_chunk_witnesses(chunk_slice)` calls `was_character_present_on_turn(t, cid)` without `join_meta`. Compacting Turns 1–10 right after adding an `"arrived"` character on Turn 10 bakes them into `episodic_chunks.witness_character_ids` for Turns 1–10!
  2. For `"present_for_stay"`, an `episodic_chunk` spanning Turns 1–8 where the player entered the current room on Turn 5 (`witness_from_depth = 5`) would leak Turns 1–4 if included as a chunk.
- **Mitigation:** Update `compute_episodic_chunk_witnesses(turns, join_metas=...)` (called from `pipeline.py` L2600 with `join_metas` resolved from `updated_states_by_char` / `chunk_slice[-1].character_states`) to use `did_character_witness_turn` and exclude `"present_for_stay"` characters when `chunk_slice[0].depth_index < join_meta.witness_from_depth`. Apply the identical straddling check in `did_character_witness_chunk`.

### Trap 6: `shared_scene_items` RAG Leak into Phase 3 Cognition & Mixed-Room Phase 4 Recall
- **Where:** `backend/app/db/vector_store.py` (L1126-L1164), `backend/app/engine/cognition/heuristics.py` (`select_cognition_recalled_items`, L380-L449), `backend/app/routers/campaign_routes/turn_streaming.py` (L1169-L1172), and `backend/app/engine/context/assembler.py`.
- **Issue:** `shared_scene_items` includes `episodic_chunk` and `turn_verbatim` entries witnessed by *any* present character, and `select_cognition_recalled_items` merges `shared_scene_items` into every present character's Phase 3 Cognition.
- **Mitigation:**
  1. In `select_cognition_recalled_items`, only admit `lore`, `location_lore`, and `container_lore` from `shared_scene_items`; personal/episodic/verbatim memories come strictly from `character_recalled_items`.
  2. In `assembler.py`, compute `character_witnessed_turn_ids` and `episodic_chunk_witnesses` using `did_character_witness_turn` / `did_character_witness_chunk` so solo-newcomer rooms receive zero prior `episodic_chunk`/`turn_verbatim` items in `shared_scene_items`, and mixed rooms inject Zone 4 `<epistemic_boundaries>` covering both prior history and `<recalled_memories_and_lore>`.

### Trap 7: Zone 2 KV-Cache Trade-Off & Narrator / Solo Exemption
- **Where:** `backend/app/engine/context/assembler.py` (L639-L645).
- **Issue:** Filtering Zone 2 `episodic_chunks` to chunks witnessed by at least one present character must NOT strip Zone 2 for `is_narrator` or `eff_is_solo` turns.
- **Mitigation:** Gate Zone 2 chunk witness filtering strictly on `not is_narrator and not eff_is_solo`.

### Trap 8: Sibling-Branch Joins, Leaf-Turn Undo Cleanup & Relocation Clearing Arrival Cue
- **Where:** `backend/app/db/repos/turns.py` (`delete_last_turn`, L1485-L1498), `backend/app/db/repos/campaigns.py`, and `backend/app/db/repos/campaign_spatial.py` (`override_character_location`).
- **Issue:**
  1. `campaign_characters` has `PRIMARY KEY (campaign_id, character_id)` with a single `joined_at_turn_id`, so sibling-branch joins cannot rely on `joined_at_turn_id` for cleanup.
  2. Between adding a character on `leaf_turn` and clicking `"Remove (added this turn)"`, the user may have placed them into a party (`parties_json`), edited their `campaign_character_memories` / `character_shard` vectors, or relocated them via `override_character_location` (which would leave `arrival_cue_pending=True` on the wrong room).
- **Mitigation:**
  - Store authoritative branch-scoped join provenance in `character_states.join_meta_json`.
  - In `delete_last_turn` and `remove_leaf_added_character`, prune `campaign_characters` whenever `character_id != campaign.character_id` and zero `character_states` rows remain across all campaign turns.
  - In `remove_leaf_added_character`, also remove `character_id` from `leaf_turn.world_snapshot.parties` (dissolving under-minimum parties cleanly and persisting `parties_json`), and prune `campaign_character_memories` + campaign `character_shard` `vector_entries` if zero `character_states` remain.
  - In `override_character_location`, clear `arrival_cue_pending = False` when relocating a character away from `join_meta.join_location_id`.

### Trap 9: `MovementPlanEditor` Silent Default-Destination Trap & Unjoined Clerk `suggest`
- **Where:** `frontend/src/components/party/MovementPlanEditor.tsx` (L127-L137) & `backend/app/routers/campaign_routes/crud_and_state.py` (L836-L853).
- **Issue:**
  1. `MovementPlanEditor` auto-populates `initialTargets` with a fallback destination on mount; mounting it unconditionally in draft mode would silently attach an unintended off-screen route to every off-screen character!
  2. `POST /api/campaigns/{campaign_id}/movement-plan/suggest` returns `404` if `unit_id` is not yet in `bundle.character_records`.
- **Mitigation:**
  1. Gate `MovementPlanEditor` behind an explicit **"Assign off-screen movement plan"** checkbox (default `false` -> `movement_plan: null`); when checked, run in `draftMode` with `onDraftChange` (hiding standalone `Save Route`).
  2. Extend `suggest_campaign_movement_plan` to fall back to `repo.get_character(cid, owner_id=current_user.id)` (rejecting `pending_deletion` with `400`) when `unit_kind == "solo"` and `cid` is not yet in `bundle.character_records`.

### Trap 10: Layering (`tach.toml`, `dependency-cruiser`), Facade Seams & Existing Test Compatibility
- **Where:** `backend/tach.toml`, `backend/app/db/repository.py`, `backend/app/routers/campaigns.py`, `frontend/.dependency-cruiser.cjs`, `backend/tests/test_engine_and_branches.py` (L832-L836).
- **Issue:**
  1. New domain exceptions (`CharacterAlreadyInBranchError`) and context helpers (`did_character_witness_turn`, `did_character_witness_chunk`) must be re-exported on facades (`db/repository.py`, `engine/context/__init__.py`, `engine/phase2_context.py`).
  2. `test_engine_and_branches.py` L833 sends `POST /api/campaigns/{camp_id}/characters` with `{"character_id": old_char_id}` (omitting `location_id`) and asserts `status_code == 400`. Making `location_id` non-optional in `CampaignAddCharacterRequest` would break L836 with `422` before reaching the `pending_deletion` check.
- **Mitigation:** Keep `CampaignAddCharacterRequest.location_id: str | None = None` optional at the API schema level (defaulting to `leaf_turn.world_snapshot.active_location_id` when `None`), while requiring explicit selection in `AddCampaignCharacterModal.tsx`. Keep pure frontend helpers in `frontend/src/utils/midCampaignCharacter.ts` importing only leaf `../types`.

### Post-Implementation Adversarial Audit Fixes (0.73.0)
- **Multi-tenant location oracle (`campaigns.py`)**: Replaced un-scoped `get_location` check with an owner-scoped `location_nodes JOIN worlds` check so other users' private locations return `404` rather than leaking existence via `422`.
- **Exception detail sanitization (`crud_and_state.py`)**: Replaced `str(exc)` propagation in `add_campaign_character` / `remove_campaign_character` `HTTPException` responses with fixed user-safe messages (`py/stack-trace-exposure`).
- **Straddling `"arrived"` chunk witnesses (`episodic.py`)**: Excluded `"arrived"` characters whenever `chunk_start_depth <= joined_at_depth` so post-join compaction spanning pre-join turns never bakes pre-arrival memory into `witness_character_ids`.
- **Zone 2 `present_characters=None` guard (`assembler.py`)**: Iterated `cast_for_meta` instead of `present_characters` when filtering `join_meta_json` bounds so fallback calls never bypass epistemic scoping.
- **Synthetic `__arrival__` stay-floor guard (`campaigns.py`, `midCampaignCharacter.ts`)**: Ignored synthetic `__arrival__` turns when computing `continuous_stay_start_turn_id` / continuous-stay bounds so undoable arrival cues never masquerade as continuous scene history.
- **Modal FR-4.2 copy, draft validation & stacking (`AddCampaignCharacterModal.tsx`, `07-modals-and-forms.css`)**: Aligned 1st-person hint to `"scenes meeting this character alone use Storyteller POV"`, blocked invalid off-screen draft plans with `.add-char-route-hint`, and set `.add-char-modal-backdrop` above `--z-modal`.
- **`phase5_pending` lock & undo error feedback (`App.tsx`)**: Included `activeLeafTurn?.telemetry?.phase5_pending` in `isCampaignMutatingLocked` and surfaced `handleRemoveLeafAddedCharacter` failures via `setStreamError`.
- **Branch-scoped `create_npc_party` roster (`campaign_spatial.py`)**: Derived `name_map` solely from `[campaign.character_id, *all_char_locations.keys()]` instead of `campaign.participant_character_ids`.
