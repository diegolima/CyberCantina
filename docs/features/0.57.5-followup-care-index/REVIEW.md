---
feature: followup-care-index
target_version: 0.57.5
document_type: review
status: completed
last_updated: 2026-11-29
---

# Architecture & Risk Review — Follow-Up Batch A (`CC-F1`, `CC-F2`, `CC-F3` Part 1)

## 1. Risk Assessment & Edge Cases

### `CC-F1` Monotonicity & Archetype Ordering
- **Previous Defect:** `_gottman_influence` multiplied `u` by `clamp(1.0 - theta_pos, 0.25, 0.70)` whenever `u <= theta_pos`. With `theta_pos = 0.45` (`paranoiac`) and `mild_pos` (`u = 0.35`), `1.0 - 0.45 = 0.55` produced `0.154` influence compared to `0.0675` for `balanced` (`theta_pos = 0.20`), and dropped sharply above `0.45`. Furthermore, multiplying `eff_u_w = u_w * 0.45` prior to `_gottman_influence` pushed `proud_rival` below `theta_pos`, distorting sub-threshold vs above-threshold scaling.
- **Resolution:** Upper-envelope `max(s_pos * (u - theta_pos) if u > theta_pos else 0.0, s_pos * GOTTMAN_STRANGER_THAW_SLOPE_FRAC * u)` (`GOTTMAN_STRANGER_THAW_SLOPE_FRAC = 0.14`) guarantees:
  1. $I(0) = 0$ and continuous at $u = \theta_{\text{pos}}$ (no sawtooth drop).
  2. Monotonically non-decreasing $I(u_2) \ge I(u_1)$ for all $0 \le u_1 \le u_2 \le 1$.
  3. At `u = 0.35` (`mild_pos`): `paranoiac` yields `+0.0052` warmth / `+0.0056` trust vs `balanced` `+0.0135`.
  4. Applying `0.45 *` post-influence (`inf_w *= 0.45`) ensures `proud_rival` consistently resists warmth before `respect >= 0.10` regardless of whether `u_w` clears `theta_pos`.

### `CC-F2` Eliminating Circular & Permissive Reconciliation Corroboration
- **Pipeline Ordering Subtlety:** Previously `resolve_post_turn_care_state` computed `turn_bonding_corroborated` from raw uncorroborated `delta.relational_events` and mutated `active_worldview` *before* running `_corroborate_relational_event_severity`. Worse, `_corroborate_relational_event_severity` trusted generic `bonding` memories, LLM `obligation_shift="strong_pos"`, any `Clean Success` regardless of `check_role`, and broad substrings (`"return"`, `"save "`, `"life"`, etc.).
- **Mitigation:**
  - Computing `tau_obs` / `alpha_surp` and running relational normalization + `_corroborate_relational_event_severity` before Layer 1 worldview evaluation ensures `turn_bonding_corroborated` reflects *corroborated* relational shifts.
  - Because `build_stranger_edge` only depends on `active_worldview` when `tid` has no prior edge (in which case a stranger has `grievance == 0` and `trust >= -0.10` under typical worldviews, or even if negative worldview makes initial trust `<= -0.20`), we pass `base_state.relations.get(tid) or build_stranger_edge(tid, base_state.active_worldview)` to `_corroborate_relational_event_severity` using the turn-start edge, and still construct stranger initial edge values for final storage using `new_worldview` for non-present prior keys if needed—or keep initial stranger trust/warmth anchored consistently without circularity. Specifically: using `base_state.relations.get(tid)` (or `build_stranger_edge(tid, base_state.active_worldview)`) during corroboration preserves exact prior edge state before Layer 1 shift.
  - Target-scoping `"vow"` memories in `_corroborate_relational_event_severity` prevents a `"vow"` directed at NPC B (or unscoped `"I vow to survive"`) from forgiving NPC A's grievance.
  - `check_role == "contested_reaction"` rejection prevents an NPC succeeding a defensive perception/resisting check against the player from counting as the player earning forgiveness.

### `CC-F3` Part 1 Index Performance & Safety
- Adding `idx_vector_entries_source_char ON vector_entries(source_type, character_id)` complements `idx_vector_entries_campaign_source` cleanly for SQLite `MULTI-INDEX OR` query plans without modifying any application query logic.
- Both `schema.sql` (fresh DB) and `schema_init.py` (existing DB migration) must stay synchronized.

## 2. Verification Strategy
- Pure math sweep across $u \in [0, 1]$ (`0.01` increments) verifying monotonicity and ordering across all 6 archetypes.
- Targeted unit tests proving circular `"Polite apology"` / permissive substrings / unscoped vows / `contested_reaction` rolls cannot bypass reconciliation corroboration or trigger uncorroborated worldview shifts.
- SQLite `EXPLAIN QUERY PLAN` check on both freshly initialized and pre-existing migrated databases confirming `MULTI-INDEX OR` with zero `SCAN vector_entries`.
- Full backend (`ruff`, `tach`, `pytest`), architecture docs (`generate_arch_docs.py --check`), and frontend (`arch:check`, `css:audit`, `mechanics:check`, `build`, `test`) verification.
