---
feature: audit-phase2c-backend-typing-and-ruff
target_version: 0.103.0
epic: engineering-hardening-and-guardrails
github_issue: 18
document_type: review
status: completed
last_updated: 2026-12-09
---

# Pre-Implementation Adversarial Review
## Phase 2C: Backend Static Typing (`pyright`) & Expanded `ruff` (`F1`)

**Epic:** [engineering-hardening-and-guardrails](../../epics/engineering-hardening-and-guardrails.md)  
**GitHub Issue:** [#18](https://github.com/diegolima/CyberCantina/issues/18)

---

## 1. Traps, Edge Cases & Planned Mitigations

### Trap 1: `backend/uv.lock` Drift Breaking `scripts/worktree.sh`
- **Problem:** `scripts/worktree.sh:123` bootstraps every new worktree with `uv sync --all-extras --frozen`. Adding `"pyright[nodejs]>=1.1.400"` to `backend/pyproject.toml` without regenerating `backend/uv.lock` will immediately break `scripts/worktree.sh create` for all subsequent features.
- **Mitigation:** Run `uv lock` and verify `uv sync --all-extras --frozen` inside `.worktrees/audit-phase2c-backend-typing-and-ruff/backend/` (wired into Stage 1).

### Trap 2: Runtime `nodeenv` Fetch & CI Virtualenv Mismatch in `pyright`
- **Problem:** Plain `pyright` on PyPI downloads Node at runtime via `nodeenv` on first invocation (slow and fragile behind proxies/offline sandboxes). Conversely, setting `venvPath = "."` and `venv = ".venv"` in `[tool.pyright]` causes CI (`actions/setup-python@v6`, which runs `pip install -e ".[dev]"` into system Python rather than `.venv`) to fail looking for `.venv`.
- **Mitigation:** Use `"pyright[nodejs]>=1.1.400"` (which bundles Node via `nodejs-wheel-binaries`) and omit `venvPath`/`venv` from `[tool.pyright]`, specifying only `pythonVersion = "3.14"`, `typeCheckingMode = "standard"`, `include = [...]`, and `exclude = [...]`. Verify unactivated `.venv` runs with `cd backend && .venv/bin/pyright --pythonpath .venv/bin/python` and CI runs with `pyright --pythonpath "$(which python)"` (wired into Stages 1 & 4).

### Trap 3: Pydantic v2 `json_schema_extra` `JsonValue` Narrowing (`56` of `82` pyright errors) & Architecture Docs Sync
- **Problem:** `56` of the `82` initial `pyright` errors come from inline lambdas across all `11` models using dynamic `json_schema_extra` (`7` require-all models, `2` exclude models — `CharacterAgentDelta` excluding `("valence_delta", "arousal_delta")` and `SpatialExitPlan` excluding `("clamped_from_meters",)` — and `2` allowlist models — `PreTurnLLMOutput` and `PreTurnWithRoutingLLMOutput`), where `schema` is typed `dict[str, JsonValue]`. Refactoring these clumsily could drop `required` keys from local 12B Ollama/llama.cpp JSON schemas (per `AGENTS.md` Constrained JSON Schemas rule), trigger `tach.toml` violations, or cause `generate_arch_docs.py --check` to fail in CI because adding a new module changes `BACKEND_GRAPH.md` / `CROSS_LAYER_MAP.md`.
- **Mitigation:** Add a tiny leaf helper `backend/app/schemas/json_schema.py` importing `from pydantic.config import JsonDict` (automatically covered by `app.schemas` in `tach.toml` whose `depends_on = ["app.config"]`, requiring no `tach.toml` edit) providing `require_schema_properties(*, exclude: tuple[str, ...] = ())` and `require_schema_keys(keys: Sequence[str])`. Regenerate `docs/architecture/` via `generate_arch_docs.py` and assert exact `model_json_schema()["required"]` parity for all three patterns (`CharacterAgentDelta`, `SpatialExitPlan`, `PreTurn*`, and require-all models) in `test_backend_typing_and_lint_regressions.py` (wired into Stages 2.1 & 4).

### Trap 4: Changing `hashlib.sha1` Algorithm Under `S324` Would Corrupt Existing IDs
- **Problem:** `S324` triggers at `4` deterministic ID generation sites (`prop_spawn.py:232`, `items_and_markup.py:68`, `persona.py:34,155`). Switching from `sha1` to `sha256` would silently change generated `item_*` and `lore_*` IDs and orphan references in persisted campaigns/characters.
- **Mitigation:** Keep `hashlib.sha1(..., usedforsecurity=False)` at all `4` sites so the derived hex digests remain byte-for-byte identical, and assert deterministic ID stability in Stage 4 regression tests.

### Trap 5: Provider Modules (`seeder.py`, `samplers.py`, `effective_routing.py`, `openrouter_catalog.py`)
- **Problem:**
  - `seeder.py:214` reads `profile.mode` inside a loop over `(app_settings.actor_profile, app_settings.clerk_profile, app_settings.embedding_profile)`, where `profile` is typed as `ModelProfile` even though `EmbeddingProfile` (`app/config.py:106`) is the distinct class defining `.mode`.
  - `effective_routing.py:42,133,153` passes `ProviderUnavailableError.code` (`UnavailableCode`, which includes `"not_visible"`) directly into `EffectiveWarning.code` (which intentionally excludes `"not_visible"`). Blindly adding `"not_visible"` to `EffectiveWarning.code` would leak private-provider existence to other users (defeating `resolver.py:80` anti-enumeration collapse) and desync `frontend/src/types/providers.ts:239` / `profilePreferences.ts:566`.
  - `openrouter_catalog.py:90,177` already declares `self._inflight: asyncio.Task[list[ProviderModelInfo]] | None = None`, which conflicts with `asyncio.create_task(self._background_revalidate(...))` returning `asyncio.Task[None]`.
  - `samplers.py:179` unpacks `SAMPLER_PRESETS[parsed.preset]` into `ProseSamplerConfig(preset=parsed.preset, **preset_vals)`, triggering `int | float` vs `int | None` mismatches for `top_k`, `repeat_last_n`, and `dry_allowed_length`.
- **Mitigation:** Narrow with `isinstance(profile, EmbeddingProfile)` in `seeder.py:214`; add `_warning_code_from_unavailable(code: UnavailableCode)` collapsing `"not_visible"` -> `"not_found"` in `effective_routing.py` (with unit test coverage); update `_inflight` at `openrouter_catalog.py:90` to `asyncio.Task[None] | None`; and use `ProseSamplerConfig.model_validate({"preset": parsed.preset, **preset_vals})` or typed `TypedDict` in `samplers.py` (wired into Stages 2.4 & 4).

### Trap 6: Repeated `.get("flags")` Narrowing (`items_and_markup.py`, `persona.py`, `entities.py`) & Socket Tuple Guard (`url_policy.py`)
- **Problem:**
  - `items_and_markup.py:115,170`, `persona.py:90`, and `entities.py:367` all assign `raw_flags = data.get("flags") if isinstance(data.get("flags"), list) else []` — calling `.get("flags")` twice prevents `pyright` from narrowing `data.get("flags")` across the ternary.
  - `entities.py:131-133` calls `float(rx)` / `float(ry)` without narrowing `rx`/`ry` after the `bool` check (`float | int | None | Unknown`).
  - `asyncio.get_running_loop().getaddrinfo(...)` returns `sockaddr` typed as `tuple[str, int] | tuple[str, int, int, int] | tuple[int, bytes]`, so `info[4][0].split("%")[0]` fails pyright (`Cannot access attribute "split" for class "int"`).
- **Mitigation:** Bind `raw_flags_val = data.get("flags")` once before `isinstance(raw_flags_val, list)` at all `4` schema sites; narrow `isinstance(rx, (int, float, str)) and isinstance(ry, (int, float, str))` at `entities.py:131-133`; and guard `raw_addr = info[4][0]; if not isinstance(raw_addr, str): continue` in `url_policy.py:128` (wired into Stages 2.2 & 2.4).

### Trap 7: `UP042` `MentionTargetScope` `StrEnum` Serialization Semantics
- **Problem:** Switching `class MentionTargetScope(str, Enum)` -> `class MentionTargetScope(StrEnum)` changes `str(MentionTargetScope.LOCAL)` from `"MentionTargetScope.LOCAL"` to `"local"`.
- **Mitigation:** Audited every reference across `backend/app` and `backend/tests`; all compare enum members (`== MentionTargetScope.LOCAL` / `.REMOTE`) or rely on Pydantic JSON string values. Add an explicit regression assertion in Stage 4 verifying `.value`, `str(...)`, `== "local"`, and Pydantic round-trip.

### Trap 8: Parallel Merge Overlap with In-Flight Phase 2B (`#17`)
- **Problem:** Four `ruff` targets (`crud_and_state.py:266` `RUF059`, `crud_and_state.py:1083` `B025`, `chapter_routes.py:348` `RUF034`, `gm_routes.py:7` `UP035`) live in files modified on `feat/audit-phase2b-campaign-route-guardrails`. Furthermore, `crud_and_state.py` (`1233` cap) and `chapter_routes.py::event_stream` (`245` cap) sit near or at baseline line caps.
- **Mitigation:** Keep edits in those 3 files surgical (`_eff_actor` at `crud_and_state.py:266`, `-2` lines removing duplicate `except ValueError` at `crud_and_state.py:1083-1084`, `final_title = chapter.title.strip()` at `chapter_routes.py:348`, `from collections.abc import AsyncIterator` at `gm_routes.py:7`), strictly shrinking or preserving line counts (`<= 0` net LOC growth) and keeping any rebase trivial.

### Trap 9: Auto-Fix Semantics & `SIM114` -> `RUF021` Chained Rule Interaction
- **Problem:** Running `ruff check --fix --unsafe-fixes` blindly can mutate code semantics (e.g., `UP037` unquoting forward references evaluated at runtime). Additionally, auto-fixing `SIM114` at `sillytavern_parser.py:155`, `stage2_clock_reveals_props.py:207`, and `phase1_to_3.py:457` combines `a and b` with `c and d` into unparenthesized `a and b or c and d`, which immediately triggers `RUF021` (`parenthesize-chained-operators`).
- **Mitigation:** Run `--fix` **without** `--unsafe-fixes` first, inspect every `SIM114` / `UP037` / `UP035` hunk, explicitly parenthesize multi-clause `and`/`or` expressions (`(...) or (...)`), and apply targeted manual fixes for `RUF059`, `S324`, `B007`, `B025`, `RUF034`, `UP042`, `RUF006`, `RUF012`, `RUF043` (wired into Stage 3).

### Trap 10: Baseline Budget Graduation (`--check-clean-caps`)
- **Problem:** Reducing `crud_and_state.py` or `gm_routes.py` or other grandfathered files below `800` LOC (or functions below `150` LOC) would fail `--check-clean-caps` until `scripts/code_budget_baseline.json` is updated with `--ratchet`.
- **Mitigation:** Run `backend/.venv/bin/python scripts/check_code_budgets.py --check-clean-caps` after all Stage 2–4 edits and only run `--ratchet` if `--check-clean-caps` reports graduated entries under global caps.
