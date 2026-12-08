---
feature: audit-phase2c-backend-typing-and-ruff
target_version: 0.103.0
epic: engineering-hardening-and-guardrails
github_issue: 18
document_type: plan
status: completed
last_updated: 2026-12-09
---

# Implementation Plan
## Phase 2C: Backend Static Typing (`pyright`) & Expanded `ruff` (`F1`)

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#18](https://github.com/diegolima/CyberCantina/issues/18)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/audit-phase2c-backend-typing-and-ruff` (`feat/audit-phase2c-backend-typing-and-ruff`)
- [x] Author `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Add `pyright[nodejs]` & `[tool.pyright]` Config + Lockfile Sync
- [x] Add `"pyright[nodejs]>=1.1.400"` to `[project.optional-dependencies].dev` in `backend/pyproject.toml`.
- [x] Add `[tool.pyright]` in `backend/pyproject.toml`:
  - `pythonVersion = "3.14"`
  - `typeCheckingMode = "standard"`
  - `include = ["app/schemas", "app/providers", "app/engine/movement", "app/security"]`
  - `exclude = ["**/__pycache__"]`
  - Omit `venvPath`/`venv` so local `.venv` and CI system Python both resolve cleanly.
- [x] Regenerate `backend/uv.lock` (`cd backend && env -u VIRTUAL_ENV uv lock && env -u VIRTUAL_ENV uv sync --all-extras --frozen`) and verify `cd backend && .venv/bin/pyright --pythonpath .venv/bin/python` runs offline and reproduces the expected 82 baseline diagnostics.

---

## Stage 2: Resolve All 82 `pyright` Diagnostics in Leaf Packages
- [x] **2.1 Shared `json_schema_extra` Helper (`56` errors):**
  - Add leaf helper module `backend/app/schemas/json_schema.py` (`from pydantic.config import JsonDict`, zero upward imports so `app.schemas` in `tach.toml` passes unchanged) providing `require_schema_properties(*, exclude: tuple[str, ...] = ())` and `require_schema_keys(keys: Sequence[str])`.
  - Migrate all `11` models (`PropClaim`, `PreTurnLLMOutput`, `PreTurnWithRoutingLLMOutput`, `CharacterAgentDelta` excluding `("valence_delta", "arousal_delta")`, `DisputedItemsResolution`, `ImprovisedLocationDraft`, `SpatialExitPlan` excluding `("clamped_from_meters",)`, `MajorEventExtraction`, `WorldClockDelta`, `LocationMatchDecision`, `DraftLocationEdge`) across:
    - `app/schemas/turn/post_turn_world.py`
    - `app/schemas/turn/post_turn_deltas.py`
    - `app/schemas/turn/pre_turn.py` (also narrow `schema.get("properties")` at lines `274` & `325`)
    - `app/schemas/world/drafts.py`
- [x] **2.2 Remaining `app/schemas/` Narrowing (`8` errors):**
  - `app/schemas/world/entities.py`: narrow `rx`/`ry` with `isinstance(rx, (int, float, str)) and isinstance(ry, (int, float, str))` after the `bool` check (`131–133`), and bind `raw_flags_val = data.get("flags")` once before `isinstance(raw_flags_val, list)` (`367`).
  - `app/schemas/character/items_and_markup.py` (`115, 170`) & `app/schemas/persona.py` (`90`): bind `raw_flags_val = data.get("flags")` (or `raw.get("flags")`) once before `isinstance(raw_flags_val, list)` so iterating narrows cleanly.
- [x] **2.3 `app/engine/movement/` Annotations & Defaults (`9` errors):**
  - `app/engine/movement/plan_builder.py`: use `Sequence[RoutineEntry]` / `Sequence[AppointmentEntry]` for default-`()` parameters (`43, 44, 107, 146, 147, 332`), type `_resolve_clock_plan_departure` (`285–292`) with `datetime | None` / `datetime` instead of `object` (narrowing `428` and removing the stale `# type: ignore` comments at `308, 318`).
  - `app/engine/movement/advancement.py`: update `_finalize_direct_plan` (`486`, sole caller `720` already returns `MovementPlan | None`) to return `tuple[str, MovementPlan | None, list[MovementEvent]]` (`531, 563`).
- [x] **2.4 `app/providers/` & `app/security/` (`9` errors):**
  - `app/providers/effective_routing.py`: add `_warning_code_from_unavailable(code: UnavailableCode)` collapsing `"not_visible"` -> `"not_found"` (`42, 133, 153`) while keeping `EffectiveWarning.code` and frontend anti-enumeration unchanged.
  - `app/providers/samplers.py`: type `SAMPLER_PRESETS` (or validate via `ProseSamplerConfig.model_validate`) cleanly at line `179`.
  - `app/providers/openrouter_catalog.py`: fix `self._inflight` type annotation at line `90` from `asyncio.Task[list[ProviderModelInfo]] | None` to `asyncio.Task[None] | None` (`177`).
  - `app/providers/seeder.py`: narrow `EmbeddingProfile` (`app/config.py:106`) cleanly via `isinstance(profile, EmbeddingProfile)` (`214`).
  - `app/security/url_policy.py`: narrow `raw_addr = info[4][0]; if not isinstance(raw_addr, str): continue` before `.split("%")[0]` (`128`).
- [x] Verify `cd backend && .venv/bin/pyright --pythonpath .venv/bin/python` exits `0` (`0 errors, 0 warnings`).

---

## Stage 3: Expand `ruff` Rules (`B`, `UP`, `SIM`, `ASYNC`, `RUF`, Selective `S`) & Clean Sweep
- [x] Update `[tool.ruff.lint]` in `backend/pyproject.toml` (`select`, `ignore`, and `"tests/*"` `per-file-ignores`).
- [x] Run safe auto-fixes (`cd backend && .venv/bin/ruff check --fix app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py`) for `UP012`, `UP017`, `UP035`, `UP037`, `UP041`, `SIM117`, `SIM300`, `SIM905`, and review every `SIM114` hunk carefully (explicitly parenthesizing multi-clause `(...) or (...)` at `sillytavern_parser.py:155`, `stage2_clock_reveals_props.py:207`, and `phase1_to_3.py:457` so `RUF021` never triggers, while maintaining `<= 0` net LOC growth on grandfathered files).
- [x] Manually resolve remaining lint findings across `app/`, `tests/`, and `scripts/`:
  - `S324` (`4` sites in `prop_spawn.py:232`, `items_and_markup.py:68`, `persona.py:34,155`): add `usedforsecurity=False`.
  - `UP042`: convert `MentionTargetScope(str, Enum)` -> `StrEnum` in `app/schemas/turn/pre_turn.py`.
  - `B025` (`crud_and_state.py:1083`), `RUF034` (`chapter_routes.py:348`), `B007` (`campaign_map_update.py:288`, `tests/test_audit_batch3_long_horizon.py:307`), `RUF059` (`affective/post_turn.py:878`, `crud_and_state.py:266`), `SIM109`/`SIM110`/`SIM201`/`RUF005`/`RUF015` across `app/` & `tests/`.
  - `RUF006` (`tests/test_browser_providers.py:254`), `RUF012` (`tests/test_affective_context_and_cognition.py:260-261`), `RUF043` (`tests/test_location_containers.py:715`).
- [x] Verify `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py` exits `0` (`0` errors across `app/`, `tests/`, and `scripts/`) and all baseline budgets remain intact (`scripts/check_code_budgets.py --check-clean-caps`).

---

## Stage 4: Regression Tests, CI Wiring & Full Verification
- [x] Add `backend/tests/test_backend_typing_and_lint_regressions.py` covering:
  - `model_json_schema()["required"]` parity for all schemas migrated to `app/schemas/json_schema.py` (`CharacterAgentDelta`, `SpatialExitPlan`, `PreTurnLLMOutput`, `PreTurnWithRoutingLLMOutput`, `post_turn_deltas`, `post_turn_world`, `world/drafts`).
  - Deterministic `hashlib.sha1(..., usedforsecurity=False)` ID stability (`deterministic_item_id` / `deterministic_persona_item_id`).
  - `MentionTargetScope` `StrEnum` string equality and Pydantic round-trip.
  - `_warning_code_from_unavailable("not_visible") == "not_found"` in `app/providers/effective_routing.py`.
  - `pyright`-hardened guards (`url_policy.py` sockaddr filtering, `entities.py` coordinate/flags validation, `samplers.py` preset canonicalization, `advancement.py` optional `MovementPlan` handling).
- [x] Update `.github/workflows/ci.yml` (`Backend Tests (pytest)` job) to run `pyright` right after `ruff check` and `tach check`.
- [x] Update `AGENTS.md` Backend Required Checks to include `.venv/bin/pyright --pythonpath .venv/bin/python`.
- [x] Run complete verification suite inside `.worktrees/audit-phase2c-backend-typing-and-ruff/`:
  - `cd backend && env -u VIRTUAL_ENV uv sync --all-extras --frozen`
  - `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `cd backend && .venv/bin/pytest -n 8 tests`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check` (updating `docs/architecture/` for new `app/schemas/json_schema.py`)
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps` (only run `--ratchet` if `--check-clean-caps` reports graduated baseline entries).

---

## Stage 5: Planned Wiki Updates (apply at merge time)
- [x] Update `../cybercantina-wiki/Developer-Guide-and-Roadmap.md` (Development Workflow / Quality Gates & Verification sections) to document backend `pyright` (`cd backend && .venv/bin/pyright --pythonpath .venv/bin/python`) alongside the expanded `ruff` ruleset (`B`, `UP`, `SIM`, `ASYNC`, `RUF`, selective `S`) — consolidated into Phase 2D merge wiki update.
