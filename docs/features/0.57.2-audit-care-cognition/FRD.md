---
feature: audit-care-cognition
target_version: 0.57.2
document_type: frd
status: completed
last_updated: 2026-11-29
---

# Feature Requirements Document — Batch 2: CARE Anti-Sycophancy, Schema Hygiene & Cognition Wiring (`CC-06`, `CC-07`, `CC-08`, `CC-10`, `CC-19`)

## 1. Overview & Scope

This package resolves Batch 2 (`P1` / `P2`) audit findings targeting CARE relational anti-sycophancy, personality/boundary visibility across Phase 3 & Phase 5 agents, constrained JSON schema `required` coverage, and Phase 1 CARE-aware social DC calibration:

1. **`CC-06` — Bounded Sub-Threshold Gottman Stranger Thaw:**
   - Eliminate the `max(u - theta_pos, u * (1 - theta_pos))` 3.4× over-boost in `_gottman_influence` (`backend/app/engine/affective/dynamics.py`) so above-threshold positive stimuli (`u > theta_pos`) strictly use `s_pos * (u - theta_pos)`.
   - Restrict `allow_stranger_thaw` strictly to sub-threshold stimuli (`0 < u <= theta_pos`) on un-aggrieved stranger/neutral edges (`edge.grievance < 0.15 and -0.35 < rapport < 0.15`), preventing positive friendships from triggering stranger thaw while preserving gradual thaw for un-aggrieved guarded strangers (`paranoiac`) and strict Negative Sentiment Override locks once `grievance >= 0.15`.

2. **`CC-07` — Symmetric Positive Corroboration Gate:**
   - Extend `_corroborate_relational_event_severity` (`backend/app/engine/affective/post_turn.py`) so uncorroborated `grievance_shift="reconciled"` downgrades to `"eased"`, and uncorroborated `strong_pos` shifts when `prior_edge.grievance >= 0.25 or prior_edge.trust < 0.0` downgrade to `"mild_pos"`, unless corroborated by a `bonding`/`vow` memory, item restitution (`items_obtained` / `obligation_shift == "strong_pos"`), `Clean Success`/`Critical Success` roll, or explicit restitution/sacrifice keywords in `spec.note`.

3. **`CC-08` — Personality, Moral Boundaries & Temperament Wiring in Phase 3 & Phase 5:**
   - Inject `temperament.archetype`, `personality_traits`, `moral_code`, `quirks_flaws`, and extended `core_persona` (`[:600]` in Phase 3, `[:400]` in Phase 5) into `run_character_cognition_agent` (`backend/app/engine/cognition/runner.py`) and `run_character_post_turn_agent` (`backend/app/engine/char_agent/agent.py`) with zero raw floats.

4. **`CC-10` — Explicit JSON Schema `required` Lists on `PreTurnLLMOutput` & `InventoryArbitrationResult`:**
   - Add `ConfigDict(json_schema_extra=...)` `required` lists on `PreTurnLLMOutput` and `InventoryArbitrationResult` (`backend/app/schemas/turn.py`), and pass `required_properties` at `complete_structured` call sites in `phase1_pre.py` and `char_agent/inventory.py` so grammar-constrained local decoders cannot emit `{}`.

5. **`CC-19` — `composure_resilience` Preview, Everyday Anti-Sycophancy Prompts & Phase 1 CARE Tags:**
   - Pass each character's `temperament.composure_resilience` into `compute_provisional_cognition_preview` across all callers (`turn_streaming.py`, `zone4_ephemeral.py`, `cognition/runner.py`).
   - Add concise everyday boundary/anti-sycophancy directives to Default, Storyteller, Novelistic, and `FAST_CONCISE` Actor prompts plus social DC guidance in `DEFAULT_CLERK_PRE_TURN_SYSTEM` (`backend/app/prompts/defaults.py`).
   - Inject zero-float CARE disposition tags (`Disposition toward player: Trust=..., Grievance=...`) per present NPC into Phase 1 `present_desc` (`backend/app/engine/phase1_pre.py` + `backend/tach.toml`).

6. **In-App Codex Mechanics Sync:**
   - Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and `backend/app/reference/game_mechanics_catalog.json` (`npm --prefix frontend run mechanics:export`) to reflect symmetric positive corroboration and bounded stranger thaw.

---

## 2. Out of Scope / Deferred

- Batch 3 (`CC-09`, `CC-12`–`CC-18`) and Batch 4 (`CC-20`) are handled in subsequent worktrees.
- Sibling `../cybercantina-wiki` edits are deferred to merge time per `AGENTS.md`.
