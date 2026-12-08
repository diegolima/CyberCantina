---
feature: audit-phase2b-campaign-route-guardrails
target_version: 0.102.0
epic: engineering-hardening-and-guardrails
github_issue: 17
document_type: review
status: completed
last_updated: 2026-12-09
---

# Engineering & Adversarial Review Notes
## Phase 2B: Campaign Route Guardrails & `AppDomainError` (`F3` Part 1)

- **Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)
- **GitHub Issue:** [#17](https://github.com/diegolima/CyberCantina/issues/17)

---

## Key Risks & Mitigations

1. **`KeyError.__str__` Quoting Footgun on `DomainNotFoundError(AppDomainError, KeyError)`:**
   - *Risk:* Python's `KeyError.__str__` returns `repr(args[0])`, wrapping messages in extra single quotes (`"'Campaign not found.'"`), which corrupts string formatting if `__str__` is not overridden.
   - *Mitigation:* Override `__str__` on `DomainNotFoundError` to return `self.public_detail` directly and verify it via unit tests in `test_campaign_route_guardrails.py`.

2. **Existing Suite Error-Detail & Status Code Contracts (`400` / `403` / `404` / `409` / `422` / `503`):**
   - *Risk:* Blindly replacing every `detail=str(exc)` catch with generic `400` messages breaks existing tests that assert exact status codes or curated substrings:
     - `backend/app/db/repos/turns/props_and_hydration.py:454–457` (`test_turn_bookmarks.py`): expects `"Turn #0"` and `"Map-move"` from `update_turn_bookmark`.
     - `spatial_routes.py:510–524` (`test_parties.py`): `override_campaign_party_location` maps `ValueError` to **`422`** (not `400`!), expecting `"Campaign, party, or target location not found."` (`404`), `"Hidden locations require GM Mode."` (`403`), and `"Invalid NPC party location override request."` (`422`).
     - `crud_and_state.py:360–390` (`add_campaign_character`): maps non-specific `ValueError` to **`422`** and `ForbiddenMovementPlanError` to context-specific `403`, distinct from `create_campaign`'s `403` (`"Starting routine stops are restricted to character starting locations."`).
     - `crud_and_state.py:418–422`: `LeafCharacterRemovalForbiddenError` maps to **`409 Conflict`** (`"Only characters added on the active leaf turn can be removed."`).
     - `persona_routes.py` (`test_persona_campaign_inventory.py`), `save_world_routes.py` (`test_save_world_from_campaign_edge_cases.py`), `crud_and_state.py:1024–1028` (`test_security_audit_access_control.py` `"not a participant"`), and `turn_streaming.py` (`test_security_alerts_regression.py` `503`).
   - *Mitigation:* Reparent typed repo exceptions onto matching `Domain*Error`s (`LeafCharacterRemovalForbiddenError(DomainConflictError)` -> `409`; `ForbiddenMovementPlanError(DomainForbiddenError)` with safe default while preserving route-specific `403` overrides), promote `props_and_hydration.py:454–457` to `DomainBadRequestError`, parameterize `campaign_error_boundary(..., value_error_status=400)` for `422` routes, and preserve every verified curated string.

3. **Facade & Monkeypatch Seam Regressions + Stale Post-Lock Snapshot Risk:**
   - *Risk:* Existing tests monkeypatch `app.routers.campaigns.get_repo` and `app.routers.campaigns.campaign_turn_gate` (or import `campaign_turn_gate` from `schemas_and_gate.py`). Additionally, yielding a pre-lock `CampaignRecord` from `owned_campaign_turn_lock` while a concurrent turn advances `active_leaf_turn_id` or deletes the campaign violates Epic Invariant #2.
   - *Mitigation:* Resolve both `get_repo` and `campaign_turn_gate` dynamically via `_resolve_facade_attr` inside `guards.py` (including a lightweight `campaign_turn_lock(campaign_id)` helper for `chapter_routes.py` / `turn_streaming.py`), re-export all guard helpers from `campaign_routes/__init__.py` and `campaigns.py` (avoiding circular imports in `schemas_and_gate.py`), and have `owned_campaign_turn_lock` re-resolve `repo` and re-read `fresh_campaign = repo.get_campaign(campaign_id, owner_id=owner_id)` **inside** `async with lock:` before yielding `(repo, fresh_campaign)`.

4. **Hidden Pre-Lock Hole in `turn_streaming.py` & `turn_exec/phase5_dispatch.py`:**
   - *Risk:* `turn_streaming.py::stream_campaign_turn:164` swallows pre-stream `KeyError` (`except KeyError: pass`) and still invokes `_execute_turn_stream_events()`, allocating `campaign_turn_gate._locks[campaign_id]` for unowned/nonexistent campaigns; `submit_campaign_turn_sync` does the same; `turn_exec/phase5_dispatch.py:394` acquires `campaign_turn_gate.lock_for(campaign_id)` directly before checking `repo.get_campaign`.
   - *Mitigation:* Run `arequire_owned_campaign` before `_execute_turn_stream_events` in `submit_campaign_turn_sync`, yield the curated SSE error frame directly in `stream_campaign_turn` when `get_campaign` misses (without calling `_execute_turn_stream_events`), use `campaign_turn_lock(campaign_id)` in `_execute_turn_stream_events`, and migrate `execute_retry_turn_phase5` to `owned_campaign_turn_lock`.

5. **Zero-Headroom Code-Budget Baselines on Campaign Routers:**
   - *Risk:* Several campaign routers sit at **0 lines of headroom** in `scripts/code_budget_baseline.json`:
     - `crud_and_state.py`: `1,233 / 1,233` LOC (`create_campaign` `224 / 224`, `suggest_campaign_movement_plan` `171 / 171`).
     - `gm_routes.py`: `777 / 800` LOC (`stream_campaign_gm_chat` `304 / 304`, `_sse_generator` `276 / 276`).
     - `chapter_routes.py`: `719 / 800` LOC (`stream_campaign_chapter_generation` `299 / 299`, `event_stream` `245 / 245`).
     Adding even `+1` local `gate = ...` line in `stream_campaign_chapter_generation` (`10` lock acquisitions!) breaks `--check-clean-caps`. Also avoid converting the `11` sync `def` routes in `spatial_routes.py` to `async def` without `to_thread` (blocking SQLite on the event loop).
   - *Mitigation:* Put all shared guard/error-mapping helpers in `guards.py`, swap `chapter_routes.py`'s `10` lock acquisitions in-place to `async with campaign_turn_lock(campaign_id):` (`0` net LOC growth), keep `spatial_routes.py`'s existing sync/async signatures on the `15` non-party routes, and run `scripts/check_code_budgets.py --check-clean-caps` after migrating each router.

6. **Direct Route Function Calls in Tests Bypassing FastAPI's Exception Handler:**
   - *Risk:* Tests calling route functions directly (e.g. `test_world_starting_message.py` calling `create_campaign`) do not traverse `@app.exception_handler(AppDomainError)`.
   - *Mitigation:* Keep happy-path direct calls unchanged, ensure direct-call tests expecting `HTTPException` are respected, and exercise `@app.exception_handler(AppDomainError)` end-to-end through `TestClient(app)`.

7. **`tach.toml` Layer Boundaries & Architecture Doc Drift:**
   - *Risk:* Importing `app.errors` from `app.db`, `app.routers`, and `app.main` or adding `guards.py` without updating `backend/tach.toml` and `docs/architecture/` will fail CI checks.
   - *Mitigation:* Register `app.errors` in `backend/tach.toml` (`depends_on = []`) and add it to `app.db`, `app.routers`, and `app.main`, verify `tach check`, and regenerate `docs/architecture/`.
