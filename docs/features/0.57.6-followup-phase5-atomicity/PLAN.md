---
feature: followup-phase5-atomicity
target_version: 0.57.6
document_type: plan
status: completed
last_updated: 2026-11-29
---

# Implementation Plan — Follow-Up Batch B (`CC-F4a`–`CC-F4e`)

## Step 1: Worktree & Feature Package
- [x] Create isolated worktree `.worktrees/followup-phase5-atomicity` on branch `fix/followup-phase5-atomicity`
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md` under `docs/features/TBD-followup-phase5-atomicity/`

## Step 2: `CC-F4a` — Post-Gottman Gradual Consolidation Gate & `"you"` Alias
- [x] Add `"you"` to `_build_target_aliases("user", ...)` and gate 10% gradual consolidation on post-Gottman `warmth`/`trust` deltas in `backend/app/engine/affective/post_turn.py`
- [x] Update offline fallback restitution note in `backend/app/engine/char_agent/agent.py` so deterministic heuristic restitution matches `_SEVERE_RECONCILIATION_NOTE_RE` regardless of d20 roll luck

## Step 3: `CC-F4b` — `.zcc` Export `emotional_weight` Preservation
- [x] Export `"emotional_weight"` in `export_campaigns` (`backend/app/services/zcc_campaign_io.py`)

## Step 4: `CC-F4c` — `phase5_pending` Guards (`409`), Telemetry Merge & Reload UI Banner
- [x] Add `TurnTelemetryCollector.merge_retry_into` in `backend/app/engine/telemetry.py`
- [x] Enforce `409` pending-parent guard (`_assert_parent_turn_finalized`) in `stream_campaign_turn` & `_execute_turn_stream_events_unlocked`, enforce leaf-only `409` check and `merge_retry_into` in `retry_turn_phase5` (`backend/app/routers/campaign_routes/turn_streaming.py`)
- [x] Add `resolveEffectiveTurnError` in `frontend/src/components/chat/chatHelpers.tsx` and wire non-dismissible persisted Retry State Sync banner in `frontend/src/components/ChatStage.tsx`

## Step 5: `CC-F4d` & `CC-F4e` — Fallback Social Polarity & Gossip Hygiene
- [x] Add `_infer_fallback_check_role` and preserve `spec.check_role` in `resolve_character_dice_checks` (`backend/app/engine/phase1_pre.py`)
- [x] Tighten `_AGE_PREFIX_WORDS` + add `_NON_AGE_UNIT_FOLLOW_RE`, filter transitive speech-tag recipients & explicit non-NPC speaker tags, and drop unattributed Narrator wildcard fallback (`backend/app/engine/clerk/gossip.py`)

## Step 6: Tests, Architecture Docs & Full Verification
- [x] Add backend regression tests (`backend/tests/test_followup_batchB_atomicity_gossip.py`) and frontend unit tests (`frontend/src/components/chat/__tests__/phase5PendingBanner.test.tsx`)
- [x] Regenerate & verify architecture docs (`scripts/generate_arch_docs.py` & `--check`)
- [x] Run full backend (`ruff`, `tach`, `pytest`) and frontend (`arch:check`, `css:audit`, `mechanics:check`, `build`, `test`) verification suites

## Planned Sibling Wiki Updates (Apply at Merge Time)
- Update `../cybercantina-wiki/Architecture-CARE-Affective-Engine.md` (note post-Gottman gradual consolidation gating and `"you"` user alias).
- Update `../cybercantina-wiki/Importing-and-Exporting.md` (note `.zcc` campaign exports preserve `vector_entries.emotional_weight` across round-trips).
- Update `../cybercantina-wiki/Architecture-Turn-Pipeline.md` and `../cybercantina-wiki/Playing-Directing-and-Mechanics.md` (document `phase5_pending` `409` advance/fork & active-leaf retry guards, preserved Phase 1–4 telemetry on retry, persisted reload Retry State Sync banner, fallback social check `contested_reaction` polarity, and tightened gossip attribution / numeric age rules).
