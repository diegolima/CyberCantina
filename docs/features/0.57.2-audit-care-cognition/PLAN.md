---
feature: audit-care-cognition
target_version: 0.57.2
document_type: plan
status: completed
last_updated: 2026-11-29
---

# Implementation Plan — Batch 2 (`CC-06`, `CC-07`, `CC-08`, `CC-10`, `CC-19`)

## Step 1: Worktree & Feature Package
- [x] Create isolated worktree `.worktrees/audit-care-cognition` on branch `fix/audit-care-cognition`
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md` under `docs/features/TBD-audit-care-cognition/`

## Step 2: `CC-06` — Fix Gottman `allow_stranger_thaw` Over-Boost
- [x] Update `_gottman_influence` and `apply_gottman_relational_event` in `backend/app/engine/affective/dynamics.py` so `u > theta_pos` uses exact `s_pos * (u - theta_pos)` and stranger thaw applies only to `0 < u <= theta_pos` when `grievance < 0.15 and -0.35 < rapport < 0.15`

## Step 3: `CC-07` — Symmetric Positive Corroboration Gate
- [x] Extend `_corroborate_relational_event_severity` and `resolve_post_turn_care_state` in `backend/app/engine/affective/post_turn.py` to gate uncorroborated `reconciled` -> `eased` and distrusted/aggrieved `strong_pos` -> `mild_pos`

## Step 4: `CC-08` — Personality, Moral Boundaries & Temperament Wiring
- [x] Inject `temperament.archetype`, `personality_traits`, `moral_code`, `quirks_flaws`, and extended `core_persona` into Phase 3 (`backend/app/engine/cognition/runner.py`) and Phase 5 (`backend/app/engine/char_agent/agent.py`) user prompts

## Step 5: `CC-10` — JSON Schema `required` Coverage
- [x] Add explicit `required` schema lists on `PreTurnLLMOutput` and `InventoryArbitrationResult` in `backend/app/schemas/turn.py`
- [x] Pass schema `required` lists cleanly through `model_json_schema()` into `llm_client.complete_structured` without breaking existing test mocks in `phase1_pre.py` and `inventory.py`

## Step 6: `CC-19` — `composure_resilience`, Everyday Anti-Sycophancy & Phase 1 CARE Tags
- [x] Thread `composure_resilience` into `compute_provisional_cognition_preview` (`dynamics.py`) and all 5 production callers (`turn_streaming.py`, `zone4_ephemeral.py`, `cognition/runner.py`)
- [x] Add concise everyday boundary/anti-sycophancy rules to Default, Storyteller, Novelistic, and `FAST_CONCISE` Actor prompts + social DC note in `DEFAULT_CLERK_PRE_TURN_SYSTEM` (`backend/app/prompts/defaults.py`)
- [x] Update `backend/tach.toml` and inject zero-float CARE disposition tags per present NPC into Phase 1 (`backend/app/engine/phase1_pre.py`)

## Step 7: In-App Mechanics Sync, Tests & Full Verification
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and export `backend/app/reference/game_mechanics_catalog.json`
- [x] Add regression tests in `backend/tests/test_audit_batch2_care_cognition.py` covering `CC-06`, `CC-07`, `CC-08`, `CC-10`, `CC-19`
- [x] Regenerate & verify architecture docs (`scripts/generate_arch_docs.py` & `--check`)
- [x] Run backend (`ruff`, `tach`, `pytest`) and frontend (`arch:check`, `css:audit`, `mechanics:check`, `build`, `test`) verification suites

## Planned Sibling Wiki Updates (Apply at Merge Time)
- Update `../cybercantina-wiki/Architecture-CARE-Affective-Engine.md` and `../cybercantina-wiki/Playing-Directing-and-Mechanics.md` at merge time to document symmetric positive corroboration (`reconciled` / `strong_pos`), bounded stranger thaw (`rapport < 0.15`), and Phase 1 CARE-informed social check calibration.
