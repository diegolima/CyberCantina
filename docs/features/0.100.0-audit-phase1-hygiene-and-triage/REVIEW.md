---
feature: audit-phase1-hygiene-and-triage
target_version: 0.100.0
epic: engineering-hardening-and-guardrails
github_issue: 15
document_type: review
status: completed
last_updated: 2026-12-08
---

# Engineering & Adversarial Review Notes
## Phase 1: Hygiene, Clean-Cap Budgets, Ceiling Splits & Audit Bug Triage

- **Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)
- **GitHub Issue:** [#15](https://github.com/diegolima/CyberCantina/issues/15)

---

## Key Risks & Mitigations

1. **Facade & Monkeypatch Seam Regressions:**
   - *Risk:* Changing `turn_delete_routes.py`, `persona_routes.py`, `save_from_campaign_preview.py`, or `parties/lifecycle.py` breaks existing `monkeypatch` targets in tests (`app.routers.campaigns.*`, `app.db.repository.*`, `app.engine.parties.*`).
   - *Mitigation:* Always resolve `get_repo` and `campaign_turn_gate` through `_resolve_facade_attr`; re-export every extracted symbol from its original module (`save_from_campaign_preview.py`, `lifecycle.py`, `mapPresence.ts`).

2. **`vector_store.py` Code-Budget Baseline (`1,209` LOC):**
   - *Risk:* Adding backfill code directly into `vector_store.py` fails `check_code_budgets.py` because `vector_store.py` is grandfathered at `1,209` LOC.
   - *Mitigation:* Implement all collection, formatting, and batch embedding logic in a new module `backend/app/db/vector_backfill.py` and keep `vector_store.py`'s wiring diff `<= 0` net LOC.

3. **Weekly Routine & Multi-Day Travel Overshoot (`F8 #3`):**
   - *Risk:* Naively fast-forwarding `min(eff_end_dt, first_appt_dt - 1 day)` shifts weekday parity on `days_of_week` routines or skips past the departure deadline when travel to the appointment takes > 24 hours.
   - *Mitigation:* Compute `max_travel_minutes` across all routine stops + `state.loc` to the appointment venue, subtract `max_travel_minutes + 1440` from `scheduled_arrival_at`, and strictly advance in `7`-day multiples whenever any routine entry specifies `days_of_week`.

4. **Persona Inventory Existing Contract (`F8 #2`, `#8`):**
   - *Risk:* Breaking the intentional cross-bucket duplicate test (`equipped` + `inventory` holding `"Iron Key"`) or altering error assertions in `test_persona_campaign_inventory.py`.
   - *Mitigation:* Raise `DuplicatePersonaItemError` (`409`) only on same-bucket duplicates; audit all existing assertions in `test_persona_campaign_inventory.py` before tightening `persona_routes.py` error strings.

5. **Appointment `0m` vs `1440m` Linger Ambiguity (`F8 #7`):**
   - *Risk:* Treating `start == end` unconditionally as `1440m` breaks valid `0m` ("arrive and leave immediately") appointments.
   - *Mitigation:* Keep `computeLingerFromTimeRange` returning `0` by default and expose a dedicated `24h linger` toggle inside the collapsible per-row advanced section.

---

## Pre-Merge Adversarial Audit Fixes

1. **Grace-Input Mid-Typing Snap (`F8 #7`):** Replaced immediate `onChange` clamping on the `Grace (min)` number input with draft state (`graceDrafts` + `resolveGraceDraftChange` / `resolveGraceDraftCommit`) so intermediate keystrokes (e.g. typing `"4"` on the way to `"45"`, or clearing the box) are preserved until blur/Enter, while valid in-range values (`15–180`) still commit live. Cleaned up draft/expansion state on row deletion.
2. **Branch-Tombstoned Legacy Major Event Vectors (`F8 #6a`):** Updated `collect_missing_location_major_event_lore_rows` and `backfill_missing_location_major_event_vectors` to query `campaign_lore_tombstones` and populate `superseded_at_turn_ids_json`, preventing tombstoned branch events from leaking across branches after backfill; added negative-case test coverage for `category='secret'` exclusion and tombstone preservation.
3. **Multi-Appointment Fast-Forward Reset (`F8 #3`):** Reset `state.did_multiday_fast_forward = False` when an appointment completes/pops in `routine_advancement.py` so multiple widely separated appointments during a 30-day `/wait` on high-frequency (`12-stop/day`) routines do not exhaust `MAX_TICK_STEPS = 512`.
4. **Negative-Case & Secondary Branch Coverage:** Added explicit tests for `DuplicatePersonaItemError` direct repo raise, curated `400`/`404` static messages on `persona_routes`, and the second `paused_on_scene` early-return path in `advancement.py`.
