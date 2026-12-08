---
feature: audit-phase2c-backend-typing-and-ruff
target_version: 0.103.0
epic: engineering-hardening-and-guardrails
github_issue: 18
document_type: frd
status: completed
last_updated: 2026-12-09
---

# Feature Requirements Document (FRD)
## Phase 2C: Backend Static Typing (`pyright`) & Expanded `ruff` (`F1`)

**Status:** Completed (`0.103.0`)  
**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#18](https://github.com/diegolima/CyberCantina/issues/18)

---

## 1. Problem Statement

The backend currently runs `ruff check` with only `["E4", "E7", "E9", "F", "B023", "B904", "B905"]` and `tach check`, with **no static type checker** (`pyright`) and minimal bugbear, upgrade, simplify, async, or security lint coverage. As a result:

1. **82 unguarded type errors** already exist across the four non-mixin leaf packages (`app/schemas`, `app/providers`, `app/engine/movement`, `app/security`), including genuine defects and latent runtime hazards:
   - Return-type mismatches in `app/engine/movement/advancement.py:531,563` (`MovementPlan | None` returned where `MovementPlan` is declared).
   - Empty `tuple[()]` defaults passed to `list[RoutineEntry]` / `list[AppointmentEntry]` parameters and unnarrowed `object` datetime comparisons in `app/engine/movement/plan_builder.py` (`7` errors).
   - Unguarded `None` values passed to `float()` (`app/schemas/world/entities.py:132-133`), plus `4` repeated-`.get("flags")` narrowing failures where `isinstance(data.get("flags"), list)` calls `.get()` twice without binding the narrowed value (`entities.py:367-369`, `app/schemas/character/items_and_markup.py:115-117,170-173`, `app/schemas/persona.py:90-92`).
   - Unguarded `info[4][0].split("%")[0]` on socket `getaddrinfo()` tuples (`int | str`) in `app/security/url_policy.py:128`.
   - `ProviderUnavailableError.code` (`UnavailableCode`, which includes `"not_visible"`) passed to `EffectiveWarning.code` (which intentionally excludes `"not_visible"`, matching `resolver.py:80` anti-enumeration collapse and `frontend/src/types/providers.ts:239`) in `app/providers/effective_routing.py:42,133,153`; mismatched preset `int | float` unpacks in `app/providers/samplers.py:179`; existing `_inflight: asyncio.Task[list[ProviderModelInfo]] | None` mismatching `_background_revalidate(...) -> None` in `app/providers/openrouter_catalog.py:90,177`; and unnarrowed `.mode` access on `EmbeddingProfile` vs `ModelProfile` in `app/providers/seeder.py:214`.
   - `56` `JsonValue` narrowing errors in Pydantic v2 `ConfigDict(json_schema_extra=lambda schema: ...)` definitions across `app/schemas/turn/{post_turn_world,post_turn_deltas,pre_turn}.py` and `app/schemas/world/drafts.py`.
2. **121 dead-code, async, upgrade, and security lint findings** across `backend/app`, `backend/tests`, and `scripts/{generate_arch_docs,check_code_budgets}.py` (`0` in `scripts/`) go undetected under the minimal `ruff` ruleset, including duplicate `except ValueError` (`B025`), useless conditional branches (`RUF034`), duplicate `if`/`elif` branches (`SIM114`), unused unpacked variables (`RUF059`), dangling `asyncio.create_task` (`RUF006`), unflagged non-cryptographic `hashlib.sha1` (`S324`), mutable test class defaults (`RUF012`), unescaped regex in `pytest.raises(match=...)` (`RUF043`), and outdated `typing`/`str, Enum` patterns (`UP017`, `UP035`, `UP037`, `UP041`, `UP042`).

---

## 2. Inherited Epic Contracts

From [engineering-hardening-and-guardrails.md](../../epics/engineering-hardening-and-guardrails.md):
- **Staged `pyright` Scope (`F1`):** Enforce `pyright` in `standard` mode on leaf and non-mixin packages (`app/schemas`, `app/providers`, `app/engine/movement`, `app/security`) — explicitly excluding the 38-mixin `CantinaRepository` (`app/db`) until Phase 3A (`#20`) decomposes it.
- **Correctness-Focused `ruff` Expansion:** Expand `ruff` to `B`, `UP`, `SIM`, `ASYNC`, `RUF`, and selective `S` rules without line-length (`E501`) or formatting churn.
- **Facade & Monkeypatch Seam Integrity:** Preserve all `app.db.repository.*`, `app.routers.campaigns.*`, and `_resolve_facade_attr` re-exports and lookup seams untouched.
- **Code-Budget Clean-Caps Contract:** Keep every file within CI budgets (`<= 800` `.py` LOC, `<= 150` Python function LOC, `<= 0` net growth on grandfathered entries in `scripts/code_budget_baseline.json`) and verify with `scripts/check_code_budgets.py --check-clean-caps` (only running `--ratchet` if a grandfathered entry drops within global caps).
- **Parallel Independence:** Phase 2C depends only on Phase 1 (`#15`), remaining independent of in-flight Phase 2B (`#17`).

---

## 3. Requirements & Acceptance Criteria

### A. Staged `pyright` Setup (`backend/pyproject.toml` & `backend/uv.lock`)
- Add `"pyright[nodejs]>=1.1.400"` to `[project.optional-dependencies].dev` in `backend/pyproject.toml` so `nodejs-wheel-binaries` bundles Node without runtime `nodeenv` network downloads in CI or worktrees.
- Regenerate `backend/uv.lock` (`uv lock && uv sync --all-extras --frozen`) so `scripts/worktree.sh create` continues bootstrapping worktrees cleanly.
- Configure `[tool.pyright]` in `backend/pyproject.toml`:
  - `pythonVersion = "3.14"`
  - `typeCheckingMode = "standard"`
  - `include = ["app/schemas", "app/providers", "app/engine/movement", "app/security"]`
  - `exclude = ["**/__pycache__"]`
  - Explicitly omit `venvPath` / `venv` so both local `.venv/bin/pyright` and GitHub Actions global-Python `pyright` resolve the active interpreter without failing across environments.
- Resolve all `82` existing `pyright` diagnostics across all `14` affected files (`app/schemas/turn/{post_turn_world,post_turn_deltas,pre_turn}.py`, `app/schemas/world/{drafts,entities}.py`, `app/schemas/character/items_and_markup.py`, `app/schemas/persona.py`, `app/engine/movement/{plan_builder,advancement}.py`, `app/providers/{effective_routing,samplers,openrouter_catalog,seeder}.py`, `app/security/url_policy.py`) using:
  - Leaf helper module `backend/app/schemas/json_schema.py` (typed with `from pydantic.config import JsonDict`, staying strictly inside `app.schemas`) providing `require_schema_properties(*, exclude: tuple[str, ...] = ())` (covering `7` require-all models plus `CharacterAgentDelta` excluding `("valence_delta", "arousal_delta")` and `SpatialExitPlan` excluding `("clamped_from_meters",)`) and `require_schema_keys(keys: Sequence[str])` (covering `PreTurnLLMOutput` and `PreTurnWithRoutingLLMOutput`).
  - Binding `.get("flags")` once before `isinstance(..., list)`, narrowing `rx`/`ry` in `entities.py`, typing `_resolve_clock_plan_departure` with `datetime` instead of `object` (and removing the stale `# type: ignore` comments at `plan_builder.py:308,318`), updating `advancement.py:486` return annotation to `MovementPlan | None`, adding `_warning_code_from_unavailable(code: UnavailableCode)` in `app/providers/effective_routing.py` mapping `"not_visible"` -> `"not_found"` (keeping `EffectiveWarning.code` and frontend `EffectiveWarning` anti-enumeration unchanged), fixing `EmbeddingProfile` (`app/config.py:106`) narrowing in `seeder.py:214`, typing `_inflight: asyncio.Task[None] | None` in `openrouter_catalog.py:90`, and narrowing `sockaddr[0]` in `url_policy.py:128`.
- Zero blanket `# type: ignore` suppressions; any strictly unavoidable localized `# type: ignore[rule]` or `# pyright: ignore[rule]` must document the specific rule code and rationale.
- **Acceptance:** `uv sync --all-extras --frozen` and `cd backend && .venv/bin/pyright --pythonpath .venv/bin/python` (or bare `pyright` inside an activated virtualenv / system environment) exit `0` with `0 errors, 0 warnings, 0 informations`.

### B. Expanded `ruff` Rule Set & Clean Sweep (`backend/pyproject.toml`)
- Update `[tool.ruff.lint]` in `backend/pyproject.toml`:
  - `select = ["E4", "E7", "E9", "F", "B", "UP", "SIM", "ASYNC", "RUF", "S"]`
  - `ignore = ["E741", "B008", "ASYNC109", "RUF001", "RUF002", "RUF022", "RUF036", "RUF046", "RUF100", "SIM102", "SIM103", "SIM105", "SIM108", "SIM118", "S101", "S104", "S105", "S106", "S110", "S112", "S311", "S603", "S608"]`
    - *Rationale summary:* `B008` (FastAPI `Depends()`), `ASYNC109` (intentional httpx/relay `timeout` kwargs), `RUF001`/`RUF002` (intentional RP Unicode typography), `RUF022`/`RUF036`/`RUF046` (stylistic/churn), `RUF100` (existing multi-linter/`F401` facade suppressions), `SIM102`/`SIM103`/`SIM105`/`SIM108`/`SIM118` (readability/style preference), `S101` (`assert` in tests/invariants), `S104`/`S105`/`S106` (`0.0.0.0` allow-list & non-secret constant names containing `SECRET`/`TOKEN`), `S110`/`S112` (intentional fallback try/except guards), `S311` (seeded tabletop RPG pseudo-random usage), `S603`/`S608` (validated argv subprocess calls & parameterized SQL builder templates).
  - `per-file-ignores`: extend `"tests/*" = ["F841", "B017", "RUF059", "S607"]` while preserving every existing facade re-export rule verbatim.
- Fix all resulting lint violations across `backend/app`, `backend/tests`, and `scripts/{generate_arch_docs,check_code_budgets}.py`, including:
  - `S324` (`4` deterministic content-hash IDs in `app/engine/prop_spawn.py`, `app/schemas/character/items_and_markup.py`, `app/schemas/persona.py`): pass `usedforsecurity=False` to `hashlib.sha1(...)` so emitted IDs stay byte-for-byte identical.
  - `UP042`: migrate `MentionTargetScope(str, Enum)` -> `StrEnum` in `app/schemas/turn/pre_turn.py`.
  - Dead-code and correctness fixes: `B025` duplicate `except ValueError` (`crud_and_state.py:1083`), `RUF034` useless `if/else` (`chapter_routes.py:348`), `SIM114` duplicate branches (`4` sites), `RUF006` dangling `asyncio.create_task` (`tests/test_browser_providers.py:254`), `RUF012` mutable test class defaults (`tests/test_affective_context_and_cognition.py:260-261`), `RUF043` raw regex pattern (`tests/test_location_containers.py:715`), `B007` (`campaign_map_update.py:288` & `tests/test_audit_batch3_long_horizon.py:307`), `RUF059` (`affective/post_turn.py:878` & `crud_and_state.py:266` — `0` `S607` hits in `app/`), `UP012`/`UP017`/`UP035`/`UP037`/`UP041`, `SIM109`/`SIM110`/`SIM117`/`SIM201`/`SIM300`/`SIM905`, and `RUF005`/`RUF015`/`RUF021`.
- **Acceptance:** `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py` exits `0`.

### C. Regression Coverage, CI Integration & Developer Docs
- Add `backend/tests/test_backend_typing_and_lint_regressions.py` verifying:
  - Pydantic `model_json_schema()["required"]` lists match before/after extracting the shared `json_schema_extra` helpers (specifically `CharacterAgentDelta` excluding `valence_delta`/`arousal_delta`, `SpatialExitPlan` excluding `clamped_from_meters`, allowlist fields on `PreTurnLLMOutput` / `PreTurnWithRoutingLLMOutput`, and require-all models across `pre_turn.py`, `post_turn_deltas.py`, `post_turn_world.py`, and `world/drafts.py`).
  - Deterministic `sha1(..., usedforsecurity=False)` produces unchanged `item_*` / `lore_*` IDs via `deterministic_item_id` (`app/schemas/character/items_and_markup.py`) and `deterministic_persona_item_id` (`app/schemas/persona.py`).
  - `MentionTargetScope` `StrEnum` round-trips identically in Pydantic models and equals `"local"` / `"remote"`.
  - `_warning_code_from_unavailable("not_visible") == "not_found"` in `app/providers/effective_routing.py`.
  - Edge-case guards repaired for `pyright` (`entities.py` `None`/bool ghost coords and `raw_flags=None`, `samplers.py` preset normalization, `url_policy.py` non-string sockaddr guard, and `advancement.py` optional `MovementPlan` returns).
- Wire `pyright` into `.github/workflows/ci.yml` inside the `Backend Tests (pytest)` job right after `ruff check` and `tach check`.
- Update `AGENTS.md` Backend Required Checks to include `.venv/bin/pyright --pythonpath .venv/bin/python`.
- Record planned `../cybercantina-wiki/Developer-Guide-and-Roadmap.md` update in `PLAN.md` for merge time.

### D. Explicit Out of Scope
- Enabling `pyright` on `app/db` (38-mixin `CantinaRepository`), `app/routers`, `app/services`, `app/wizards`, or non-movement `app/engine` modules (deferred to Phase 3A+ `#20`).
- Including `app/errors.py` (in-flight in Phase 2B `#17`; follows cleanly after merge).
- `E501` line-length enforcement, `ruff format` style rewrites, or broad `S608`/`S110`/`S112`/`RUF100` rewrites.
- Non-campaign router `detail=str(exc)` cleanup (Phase 2D `#19`).
