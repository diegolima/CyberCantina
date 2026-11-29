---
feature: audit-epistemic-atomicity
target_version: 0.57.1
document_type: frd
status: completed
last_updated: 2026-11-29
---

# Feature Requirements Document — Batch 1: Critical Correctness, Atomicity & Epistemic Privacy (`CC-01`–`CC-05`, `CC-11`)

## 1. Overview & Scope

This package resolves the Batch 1 (`P0` + `CC-11`) audit findings targeting state atomicity on Phase 5 failure and cross-character epistemic isolation across vector recall, episodic compression, working memory, first-person POV recall, and prose gossip verification:

1. **`CC-01` — Phase 4 → Phase 5 Atomicity, `arc_objective` Preservation, & Retryable State Sync:**
   - Preserve `arc_objective=base_primary_state.arc_objective` on `initial_char_state` prior to `repo.save_turn_node`.
   - On any non-cancellation Phase 5 Clerk error (`allow_offline_fallback=False`), retain the saved turn node (so streamed prose already shown to the user is never discarded), revert provisional `care_state` / mood / active want / plan back to canonical non-provisional pre-Phase-5 state via `repo.restore_turn_canonical_states(...)`, and persist `telemetry.phase5_pending=True`.
   - Expose `POST /api/campaigns/{campaign_id}/turns/{turn_id}/retry-phase5` (returning `CampaignStateBundle`, idempotent when already finalized) and wire a **"Retry State Sync"** recovery button on `turn_post_save` error banners in `ChatStage.tsx`.

2. **`CC-02` — Witness-Filtered `episodic_chunk` Vector Recall:**
   - Filter `episodic_chunk` hits in `VectorStore.search_memories_for_characters` against `episodic_chunks.witness_character_ids_json` (passed via `episodic_chunk_witnesses` from `resolve_phase2_turn_context` or loaded from `episodic_chunks` when omitted), rather than using compaction-turn `anchor_turn_id` (`leaf_turn_id`) for witness checks.
   - Apply witness filtering to **both** `shared_scene_items` (requiring at least one present character in chunk witnesses) and `by_character[cid]` (requiring `cid` in chunk witnesses), while preserving `anchor_turn_id in valid_turns` strictly for branch-ancestry validity.

3. **`CC-03` — Full-Roster Whisper Sanitization in Zone 2 Episodic Summaries:**
   - Share `build_full_whisper_roster` in `backend/app/engine/mentions.py` and pass the full campaign participant roster (`[character]` merged with `character_name_map`) to `sanitize_history_for_episodic_summary` in `summarize_turn_chunk`, `summarize_turn_chunk_structured`, and its deterministic fallback branch in `backend/app/engine/clerk/episodic.py`.

4. **`CC-04` — Full-Roster Whisper Filtering in Zone 3 Working Memory:**
   - Pass `build_full_whisper_roster(present_characters or [zone_pov_char], name_lookup)` to `filter_user_message_for_character` in `assemble_four_zone_messages` (`backend/app/engine/context/assembler.py`) so whispers targeting NPCs who left the room remain stripped from co-present characters' Zone 3 history.

5. **`CC-05` — First-Person Multi-Character POV Private Recall Isolation:**
   - Anchor Zone 4 `recalled_items` selection in `turn_streaming.py` to `recall_owner_id = primary_character.id if (effective_narrative_voice == "first_person" and primary_is_present) else character.id` so `first_person` mode never injects a co-present speaker's private `character_shard`s or private whispers into the primary POV character's prompt.

6. **`CC-11` — Quoted-Speech, Speaker-Attributed & Age-Contextual Gossip Verification:**
   - Restrict `verify_prose_gossip_exchanges` (`backend/app/engine/clerk/gossip.py`) to quoted dialogue spans (`"..."` / `“...”`), attribute each quote to its explicit local speaker (or `speaker_id` passed from `pipeline.py` when unattributed), and require age-contextual phrasing for numeric `age` secrets so bare numbers (e.g. `"34 credits"`) or silent bystanders never trigger false-positive secret unlocks.

---

## 2. Out of Scope / Deferred

- Batch 2 (`CC-06`, `CC-07`, `CC-08`, `CC-10`, `CC-19`), Batch 3 (`CC-09`, `CC-12`–`CC-18`), and Batch 4 (`CC-20`) are tracked in subsequent worktrees.
- Sibling `../cybercantina-wiki` edits are deferred to merge time per `AGENTS.md`.
