---
feature: audit-scaling-sse
target_version: 0.57.4
document_type: plan
status: completed
last_updated: 2026-11-29
---

# Implementation Plan — Batch 4 (`CC-20`)

## Step 1: Worktree & Feature Package
- [x] Create isolated worktree `.worktrees/audit-scaling-sse` on branch `fix/audit-scaling-sse`
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md` under `docs/features/TBD-audit-scaling-sse/`

## Step 2: `CC-20a` — `65,536` OpenAI-Compat Safety Ceiling
- [x] Add `DEFAULT_OPENAI_COMPAT_SAFETY_CEILING = 65_536` in `backend/app/engine/context/lore_scope.py` (re-exported cleanly) and return `(65_536, reserved_out)` for unprobed OpenAI-compat models instead of `(None, 0)`
- [x] Update the 4 existing ceiling tests (`test_openai_compat_provider.py`, `test_nanogpt_provider.py`, `test_verbatim_turn_recall_and_ceilings.py`, `test_engine_and_branches.py`)

## Step 3: `CC-20b` — `idx_vector_entries_campaign_source` Index & Migration
- [x] Add `idx_vector_entries_campaign_source ON vector_entries(campaign_id, source_type)` in `backend/app/db/schema.sql` and `backend/app/db/repos/schema_init.py`

## Step 4: `CC-20c` & `CC-20d` — Slim `CampaignTurnDelta` & Single `phase5_complete` SSE
- [x] Add `CampaignTurnDelta` in `backend/app/schemas/turn.py` and `get_campaign_turn_delta` in `backend/app/db/repos/turns.py` sharing common state assembly with `get_campaign_state_bundle`
- [x] Remove duplicate `phase4_*` / `phase4_complete` emissions in `backend/app/routers/campaign_routes/turn_streaming.py`, emit `{"turn": ..., "state_delta": ...}` on `phase5_complete`, keep sync `/turns` returning full `CampaignStateBundle`, and update `backend/tests/test_narrator_meta_actor.py`
- [x] Add `CampaignTurnDelta` & `Phase5CompletePayload` in `frontend/src/types/turn.ts`, implement pure `applyPhase5TurnDelta` in `frontend/src/utils/turnDelta.ts`, stop double-firing in `frontend/src/api/stream.ts`, and migrate `frontend/src/hooks/useCampaignTurnActions.ts` to `onPhase5*` + incremental patching

## Step 5: Tests, Architecture Docs & Full Verification
- [x] Add backend regression tests in `backend/tests/test_audit_batch4_scaling_sse.py` and frontend unit tests in `frontend/src/utils/__tests__/turnDelta.test.ts`
- [x] Regenerate & verify architecture docs (`scripts/generate_arch_docs.py` & `--check`)
- [x] Run full backend (`ruff`, `tach`, `pytest`) and frontend (`arch:check`, `css:audit`, `mechanics:check`, `build`, `test`) verification suites

## Planned Sibling Wiki Updates (Apply at Merge Time)
- Update `../cybercantina-wiki/Architecture-Context-Memory-and-State.md` (document the `65,536` token safety ceiling on unprobed OpenAI-compatible endpoints and `idx_vector_entries_campaign_source` index).
- Update `../cybercantina-wiki/Architecture-Turn-Pipeline.md` (document single `phase5_complete` emission carrying slim `CampaignTurnDelta` `state_delta` instead of duplicate full `CampaignStateBundle` payloads).
