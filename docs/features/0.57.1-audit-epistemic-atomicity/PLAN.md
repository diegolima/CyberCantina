---
feature: audit-epistemic-atomicity
target_version: 0.57.1
document_type: plan
status: completed
last_updated: 2026-11-29
---

# Implementation Plan — Batch 1 (`CC-01`–`CC-05`, `CC-11`)

## Step 1: Worktree & Feature Package
- [x] Create isolated worktree `.worktrees/audit-epistemic-atomicity` on branch `fix/audit-epistemic-atomicity`
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md` under `docs/features/TBD-audit-epistemic-atomicity/`

## Step 2: `CC-01` — `arc_objective` Preservation, Canonical Error Recovery & Retry State Sync
- [x] Add `restore_turn_canonical_states` in `backend/app/db/repos/turns.py`
- [x] Preserve `arc_objective=base_primary_state.arc_objective` on `initial_char_state` in `backend/app/routers/campaign_routes/turn_streaming.py`
- [x] Restore canonical non-provisional states + `telemetry.phase5_pending=True` on Phase 5 worker failure
- [x] Add idempotent `POST /api/campaigns/{campaign_id}/turns/{turn_id}/retry-phase5` endpoint in `turn_streaming.py`
- [x] Add `retryTurnPhase5` API method, `failedTurnId` tracking in `useCampaignTurnActions.ts`, and `"Retry State Sync"` button in `ChatStage.tsx`

## Step 3: `CC-02` — Witness-Based `episodic_chunk` Recall Filtering
- [x] Filter `episodic_chunk` in both `shared_scene_items` and `by_character[cid]` using `episodic_chunks.witness_character_ids_json` in `backend/app/db/vector_store.py`
- [x] Pass `episodic_chunk_witnesses` from `backend/app/engine/context/assembler.py`

## Step 4: `CC-03` & `CC-04` — Full-Roster Whisper Isolation in Zone 2 & Zone 3
- [x] Move `build_full_whisper_roster` to `backend/app/engine/mentions.py` (keep `_build_full_whisper_roster` alias in `zone2_episodic.py`)
- [x] Use full participant roster in `backend/app/engine/clerk/episodic.py` (`summarize_turn_chunk`, `summarize_turn_chunk_structured`, and deterministic fallback)
- [x] Use full participant roster in `backend/app/engine/context/assembler.py` (Zone 3 working memory)

## Step 5: `CC-05` — First-Person Multi-Character POV Private Recall Isolation
- [x] Anchor Zone 4 `recalled_items` selection to `pov_character` (`primary_character.id`) in `first_person` mode in `backend/app/routers/campaign_routes/turn_streaming.py`

## Step 6: `CC-11` — Quoted-Speech, Speaker-Attributed & Age-Contextual Gossip Verification
- [x] Restrict `verify_prose_gossip_exchanges` (`backend/app/engine/clerk/gossip.py`) to attributed quoted dialogue and contextual numeric ages
- [x] Pass `speaker_id` from `backend/app/engine/clerk/pipeline.py`

## Step 7: Tests, Architecture Docs & Full Verification
- [x] Add backend tests for `CC-01`, `CC-02`, `CC-03`, `CC-04`, `CC-05`, `CC-11` and frontend Vitest for `turn_post_save` `"Retry State Sync"`
- [x] Regenerate and verify architecture docs (`scripts/generate_arch_docs.py` & `--check`)
- [x] Run backend (`ruff`, `tach`, `pytest`) and frontend (`arch:check`, `css:audit`, `build`, `test`) verification suites

## Planned Sibling Wiki Updates (Apply at Merge Time)
- Inspect `../cybercantina-wiki` (`Home.md`, `_Sidebar.md`, and turn-execution / troubleshooting docs) at merge time and document the **"Retry State Sync"** recovery flow on `Turn Finalization Error` banners.
