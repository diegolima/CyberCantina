---
feature: audit-epistemic-atomicity
target_version: 0.57.1
document_type: review
status: completed
last_updated: 2026-11-29
---

# Pre-Implementation Architectural Review — Batch 1 (`CC-01`–`CC-05`, `CC-11`)

## Architectural Traps & Mitigations

### 1. Preserving SSE `turn_saved` Contract & `arc_objective` on Phase 5 Failure (`CC-01`)
- **Trap:** Both the frontend (`useCampaignTurnActions.ts`) and existing streaming tests expect `turn_saved` before Phase 5 begins. Deferring `repo.save_turn_node` until after Phase 5 would break streaming progress indicators and lose user-visible prose on transient Clerk failures. Conversely, leaving `provisional_primary_care` (`is_provisional=True`) or `arc_objective=None` in SQLite corrupts subsequent turns.
- **Mitigation:**
  - Preserve `arc_objective=base_primary_state.arc_objective` on `initial_char_state`.
  - Keep `turn_saved` emission before Phase 5, and on any non-cancellation error inside `_run_phase5_worker`, invoke `repo.restore_turn_canonical_states(...)` to restore canonical non-provisional `care_state` (`is_provisional=False`), `mood_label`, `valence`, `arousal`, `active_want`, `active_plan`, `arc_objective`, and `telemetry.phase5_pending=True`.
  - Provide an idempotent `POST /api/campaigns/{campaign_id}/turns/{turn_id}/retry-phase5` endpoint (gated by `campaign_turn_gate` and `get_current_user` ownership check, never leaking `str(exc)` in HTTP errors) and a **"Retry State Sync"** action on `turn_post_save` error banners when `retryable && failedTurnId` are set (preserving existing `retryable: false` behavior tested in `uxResiliencePolish.test.tsx`).

### 2. Branch Ancestry vs. Chunk Witness Isolation (`CC-02`)
- **Trap:** `episodic_chunks` store `leaf_turn_id` (the compaction trigger turn) as `anchor_turn_id` in `vector_entries`. Using `anchor_turn_id` for both branch ancestry and witness checks leaks chunks to latecomers while blocking original witnesses who left before compaction.
- **Mitigation:** Keep `anchor_turn_id in valid_turns` strictly for branch ancestry, and gate both `shared_scene_items` and `by_character[cid]` `episodic_chunk` eligibility on `episodic_chunks.witness_character_ids_json` (falling back to `anchor_turn_id` only if a legacy chunk row has no witness record).

### 3. Whisper Sanitization Consistency Across Zone 2, Zone 3, and Fallbacks (`CC-03`, `CC-04`)
- **Trap:** `zone2_episodic.py` already had `_build_full_whisper_roster`, whereas `assembler.py` (Zone 3) passed `present_characters` and `episodic.py` (Zone 2 summarizer + deterministic fallback) passed `[character]`.
- **Mitigation:** Promote `build_full_whisper_roster` into `app.engine.mentions` (keeping `_build_full_whisper_roster` alias in `zone2_episodic.py` for compatibility) and use it in `assembler.py`, `episodic.py` LLM paths, and `episodic.py`'s deterministic fallback.

### 4. First-Person POV Recall Ownership (`CC-05`)
- **Trap:** When `primary_character` (Alice) is present and `effective_narrative_voice == "first_person"`, Phase 1 may select a co-present NPC (Bob) as `active_speaker_id`, causing `turn_streaming.py` to pull Bob's `per_character_recalled_items` into Zone 4 for Alice's 1st-person prompt.
- **Mitigation:** Resolve `recall_owner_id = primary_character.id if (effective_narrative_voice == "first_person" and primary_is_present) else character.id` before assembling `recalled_items`.

### 5. Quoted-Speech Gossip Attribution Without Regressing Existing Tests or ReDoS (`CC-11`)
- **Trap:** Multi-sentence narration with unquoted keywords or numeric quantities (`"34 credits"`) currently unlocks secrets for all co-present NPCs. At the same time, existing tests (`test_user_personas.py`) call `verify_prose_gossip_exchanges` without `speaker_id`, using natural multi-sentence dialogue (`Soren leaned across the scarred table toward Nyx. "Keep your voice down," he warned. "I saw what Deckard is carrying. It's a black-market Militech deck..."`).
- **Mitigation:** Use linear non-overlapping quote extraction (`r'"([^"\n]+)"|\u201c([^\u201d\n]+)\u201d'`), check local pre/post quote attribution (preferring explicit speaker matches like `Nyx muttered` / `Soren ... "..."`, then `speaker_id` if provided, then paragraph context), and require explicit age-context phrasing for purely numeric `age` secrets.
- **Layering & Security:** Keep `sanitize_log_value` on logged IDs, avoid raw `str(exc)` in HTTP responses, verify `tach check` and `arch:check`, and regenerate `docs/architecture/` for the new `retry-phase5` route.
