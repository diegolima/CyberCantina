---
feature: followup-care-index
target_version: 0.57.5
document_type: frd
status: completed
last_updated: 2026-11-29
---

# Feature Requirements Document — Follow-Up Batch A: CARE Stranger Thaw, Reconciliation Corroboration & Vector Index (`CC-F1`, `CC-F2`, `CC-F3` Part 1)

## 1. Overview & Scope

This package resolves the first batch of follow-up defects discovered against `v0.57.4` (`8ca6a59`):

1. **`CC-F1` — Monotonic Gottman Stranger Thaw & Post-Influence Proud Rival Warmth Resistance (`backend/app/engine/affective/dynamics.py`):**
   - Replace the inverted stranger-thaw factor `u * clamp(1.0 - theta_pos, 0.25, 0.70)` inside `_gottman_influence` (which caused high-threshold `paranoiac` strangers to thaw *faster* than `balanced` strangers on mild positive turns and dropped discontinuously at `u = theta_pos`) with a continuous, strictly monotonically non-decreasing upper-envelope curve controlled by `GOTTMAN_STRANGER_THAW_SLOPE_FRAC = 0.14`:
     `I(u) = max(s_pos * (u - theta_pos) if u > theta_pos else 0.0, s_pos * GOTTMAN_STRANGER_THAW_SLOPE_FRAC * u)` when `allow_stranger_thaw` is `True`.
   - Preserve the existing above-threshold curve `s_pos * (u - theta_pos)` cleanly (so balanced `mild_pos` turns remain unchanged at `+0.0135` warmth / trust).
   - Move `proud_rival` warmth resistance (`0.45 *`) from pre-threshold `eff_u_w` multiplication to post-influence (`inf_w *= 0.45`) in `apply_gottman_relational_event` so `proud_rival` resistance scales sub-threshold stranger thaw uniformly without distorting the threshold crossing.

2. **`CC-F2` — Non-Circular Reconciliation Corroboration & Post-Corroboration Worldview Gating (`backend/app/engine/affective/{models,post_turn}.py`, `backend/app/engine/clerk/pipeline.py`):**
   - Add `roll_check_role: CheckRole | None = None` to `MechanicalTurnSignals` (`backend/app/engine/affective/models.py`) and pass `char_roll.check_role if char_roll else None` from `backend/app/engine/clerk/pipeline.py`.
   - Replace permissive `_SEVERE_RECONCILIATION_NOTE_KEYWORDS` substrings (`"return"`, `"save "`, `"took a "`, `"proved"`, `"forgave"`, `"life"`) with a strict word-bounded `_SEVERE_RECONCILIATION_NOTE_RE` covering explicit restitution, compensated settlement, medical aid, shielding/rescuing the character, or sworn oath/sacrifice.
   - Update `_corroborate_relational_event_severity` so unearned `reconciled` or aggrieved/distrusted `strong_pos` shifts cannot self-corroborate via:
     - generic `"bonding"` memories (only target-scoped `"vow"` memories whose title + content match `_SEVERE_RECONCILIATION_NOTE_RE` qualify),
     - LLM self-asserted `out.obligation_shift == "strong_pos"` (only objective `bool(delta.items_obtained)` qualifies for restitution transfer), or
     - opponent-initiated `roll_check_role == "contested_reaction"` rolls (`_has_player_favorable_roll_success` requires `roll_outcome in ("Clean Success", "Critical Success")` and `roll_check_role != "contested_reaction"`).
   - Reorder `resolve_post_turn_care_state` so Layer 4 relational normalization + `_corroborate_relational_event_severity` executes **before** computing `turn_bonding_corroborated` and Layer 1 `_apply_worldview_memory_shifts` (passing provisional stranger edge lookup from `base_state.relations` / `build_stranger_edge(tid, base_state.active_worldview)` for prior edge state, then recomputing `resting_tilde` after Layer 1 worldview update). `turn_bonding_corroborated` is then derived strictly from **post-corroboration** relational events plus objective mechanical signals (`_has_player_favorable_roll_success(signals)` or `bool(delta.items_obtained)`).
   - Sync `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`care-dyadic-bonds`) and export `backend/app/reference/game_mechanics_catalog.json`.

3. **`CC-F3` Part 1 — Per-Character Vector Lookup Index (`backend/app/db/schema.sql`, `backend/app/db/repos/schema_init.py`):**
   - Add `CREATE INDEX IF NOT EXISTS idx_vector_entries_source_char ON vector_entries(source_type, character_id);` to `schema.sql` and `schema_init.py` so multi-branch `search_memories_for_characters` queries use `MULTI-INDEX OR` rather than `SCAN vector_entries` across both fresh and migrated databases.
   - Note: `CC-F3` Part 2 (`resolve_actor_context_ceiling` / `context_size`) is intentionally excluded from this batch because `config.py` / `dependencies.py` unconditionally backfill `12288` on OpenAI-compatible profiles.

4. **Out of Scope (Deferred to Follow-Up Batch B):**
   - `CC-F4a`–`CC-F4e` (parent `phase5_pending` turn fork/submit `409` guard, `retry-phase5` leaf check + telemetry merge + persisted UI error banner, checkpoint/rollback/branch safety, and SSE reconnect abort handling).
