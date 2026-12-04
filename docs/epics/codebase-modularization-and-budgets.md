---
epic: codebase-modularization-and-budgets
status: completed
last_updated: 2026-12-04
github_project: https://github.com/users/diegolima/projects/2
github_milestone: https://github.com/diegolima/CyberCantina/milestone/2
---

# Epic: Codebase Modularization & File-Size Budgets

Living architectural north-star, shared invariants, and incremental refactoring roadmap for decomposing oversized backend and frontend monoliths, preventing regrowth via ratcheted CI budgets, and improving agent readability and regression safety.

---

## 1. Vision & Non-Goals

### Vision
Keep every subsystem of CyberCantina small enough for a human reviewer or coding agent to read, reason about, and modify safely within a single focused pass:
- Decompose 1,500–3,500+ LOC files and 900–2,200+ LOC functions into cohesive, single-responsibility modules targeting `<= 800 LOC` per production `.py`/`.ts`/`.tsx` file (fitting a single agent `read_file` chunk), `<= 150 LOC` per production Python function/method, and `<= 1,200 LOC` per production CSS partial.
- Replace the monolithic inline migration method in `backend/app/db/repos/schema_init.py` with append-only, numbered SQLite migrations so schema changes stop colliding across feature branches.
- Extract pure logic (state reducers, snapshot transforms, spatial math, and validation) out of React `.tsx` god-shells so it is directly unit-testable in CyberCantina's Node-only Vitest environment.
- Lock in the gains with a ratcheted CI code-size budget check (`scripts/check_code_budgets.py` + `scripts/code_budget_baseline.json`) across production code and production CSS (exempting tests and static/declarative data catalogs) so legacy files cannot silently regrow and newly refactored modules stay bounded.

### Explicit Non-Goals
- **Zero intentional behavior or API changes:** No user-facing feature changes, UI redesigns, or wire-API contract changes unless explicitly required to fix an uncovered bug (and even then, isolated and documented).
- **No ORM / Alembic rewrite:** Keep stdlib `sqlite3` and raw SQL; introduce only a lightweight, zero-dependency SQLite migration registry.
- **No Vitest DOM migration:** Keep CyberCantina's fast Node-only Vitest runner (no `jsdom` or `@testing-library/react` introduction).
- **No `.tsx` function-LOC rule:** Keep `.tsx` files bounded at `<= 800 LOC` without imposing a strict per-function LOC cap on React render functions/components.
- **No big-bang cross-subsystem rewrites:** Every increment ships independently behind verified boundaries without stalling feature delivery.
- **No broken compatibility facades or test `monkeypatch` seams:** Preserve all existing facade entrypoints and `monkeypatch` targets across `backend/tests` and `frontend/src`.

---

## 2. Shared Architectural Invariants & Contracts

Every child feature under this epic must honor these contracts so earlier increments preserve clean seams and never block parallel work:

1. **Ratcheted CI File, Function & CSS Budgets:**
   - Default caps for all new or refactored production files:
     - `<= 800 LOC` per production `.py`, `.ts`, or `.tsx` file.
     - `<= 150 LOC` per production Python function or method (no strict function-LOC rule on `.tsx`).
     - `<= 1,200 LOC` per production CSS partial (`frontend/src/styles/*.css`).
   - **Scope & exemptions:** Enforced on production code (`backend/app`, `frontend/src`) and production CSS (`frontend/src/styles/*.css`). Test suites (`backend/tests/**`, `frontend/src/**/__tests__/**`, `*.test.{ts,tsx}`, `frontend/e2e/**`) and declarative/static data catalogs (`backend/app/prompts/defaults.py`, `backend/app/db/seed.py`, `backend/app/db/seed_updates.py`, `backend/app/reference/*.json`, `frontend/src/components/world/mechanics/mechanicsCatalog.ts`, `frontend/src/components/map/mapIcons.ts`, `frontend/src/components/providers/wizard/wizardPresets.ts`, tracked via an explicit exemption list in `scripts/check_code_budgets.py`) are explicitly exempted.
   - A checked-in `scripts/code_budget_baseline.json` grandfathers existing non-exempt oversized files and Python functions at their current line counts (ratchet-only: legacy entries may shrink or drop out of the baseline as increments ship, never grow past their recorded ceiling).

2. **Thin Compatibility Facades & Monkeypatch Seam Preservation:**
   - High-monkeypatch entrypoints (`backend/app/engine/llm_client.py` [116 test hits], `backend/app/routers/campaign_routes/turn_streaming.py` [17 hits], `backend/app/engine/phase5_clerk.py` / `clerk/pipeline.py`, `backend/app/services/import_export_service.py`, `backend/app/db/repository.py`) remain thin (`< 200 LOC`) re-export facades.
   - Submodules must resolve monkeypatchable callables and module constants dynamically via `sys.modules` / `_resolve_facade_attr` rather than stale direct `from ... import` bindings, preserving all existing test seams.

3. **Strict Layering & Architecture Doc Freshness:**
   - Every increment must keep `backend/.venv/bin/tach check`, `npm --prefix frontend run arch:check`, `npm --prefix frontend run css:audit`, and `backend/.venv/bin/python scripts/generate_arch_docs.py --check` green.
   - `backend/app/schemas/` and `frontend/src/types/` remain strict leaf layers free of upward runtime imports (`dependency-cruiser` `no-circular` scoped with `dependencyTypesNot: ["type-only"]`).

4. **Append-Only Numbered SQLite Migrations:**
   - Move `schema_init.py`'s inline `ALTER TABLE` / `PRAGMA table_info` blocks and specialized table rebuilds into `backend/app/db/migrations/` tracked via `schema_migrations(version TEXT PRIMARY KEY, applied_at TEXT)`.
   - Preserve idempotent legacy upgrade paths for pre-versioned production databases (`migrations/baseline_legacy.py` / `legacy_*.py`) so existing `cybercantina.db` instances upgrade seamlessly without data loss.

5. **Pure-Helper Extraction for Frontend Testability:**
   - Pull state reducers, snapshot transforms, and spatial/consistency geometry out of `.tsx` components into pure `.ts` modules so Node-only Vitest unit tests can cover business logic directly alongside `ReactDOMServer.renderToStaticMarkup` checks.

6. **Ordered CSS Manifest Hygiene:**
   - Split all production CSS partials exceeding the `1,200 LOC` cap (`04-chat-and-turns.css`, `09-providers-and-models.css`, `05-composer-and-slash.css`, `13-parties-and-map-search.css`, `06-inspector-and-lore.css`, `12-world-codex.css`, `14-story-and-bookmarks.css`, `07-modals-and-forms.css`, `11-prompts-and-admin.css`) into numbered partials `<= 1,200 LOC` imported in strict cascade order inside `frontend/src/styles.css`, keeping `15-responsive.css` last, honoring `00-tokens.css` / `02-primitives.css`, and introducing zero `!important` regressions.

7. **Behavior Parity & Verification Gate:**
   - Every increment must pass the full backend (`ruff`, `tach`, `pytest`) and frontend (`arch:check`, `css:audit`, `build`, `test`) verification suite with zero behavior regressions.
   - Because this epic performs structural modularization without altering user-facing features, sibling wiki updates (`../cybercantina-wiki`) are skipped unless an increment changes documented developer/setup workflows (explicitly recorded in each child `PLAN.md`).

---

## 3. Settled Decision Log

| Topic | Decision | Rationale |
|---|---|---|
| **Budget thresholds** | `<= 800 LOC` per `.py`/`.ts`/`.tsx` file, `<= 150 LOC` per Python function/method (no strict function-LOC rule on `.tsx`), `<= 1,200 LOC` per CSS partial | Aligns `.py`/`.ts`/`.tsx` files with a single agent `read_file` chunk and tightens Python functions while staying pragmatic for React JSX components and CSS domain partials. |
| **Budget scope & exemptions** | Enforce on production code + production CSS; exempt test suites and declarative/static data catalogs (`defaults.py`, `seed.py`, `seed_updates.py`, `reference/*.json`, `mechanicsCatalog.ts`, `mapIcons.ts`, `wizardPresets.ts`) | Protects runtime maintainability without punishing comprehensive test suites or static lookup tables/catalogs. |
| **Ratcheted baseline** | Grandfather existing non-exempt oversized files/functions in `scripts/code_budget_baseline.json` (ratchet-only) | Blocks immediate regrowth across active feature work without stalling unrelated PRs until all 8 increments ship. |
| **SQLite migration mechanism** | Lightweight zero-dependency migration registry in `backend/app/db/migrations/` backed by `schema_migrations` | Preserves raw `sqlite3` simplicity and idempotent legacy DB upgrades without adding Alembic/SQLAlchemy weight. |
| **Facade-first decomposition** | Keep high-monkeypatch entrypoints (`llm_client.py`, `turn_streaming.py`, `import_export_service.py`, `phase5_clerk.py`) as `< 200 LOC` facades | Lets internals be cleanly split into subpackages without rewriting 150+ existing test `monkeypatch` hooks. |
| **Frontend state & logic testing** | Extract pure `.ts` reducers and domain helpers before splitting JSX subcomponents | Eliminates `useState` sprawl and makes complex UI logic unit-testable in CyberCantina's Node-only Vitest setup. |
| **Stylesheet splitting** | Break `> 1,200 LOC` domain CSS files into numbered partials in `styles.css` with `15-responsive.css` last | Aligns with `v0.29.1` CSS architecture; `scripts/audit-css.mjs` already resolves `@import` graphs automatically. |
| **GitHub mirroring** | Mirror on `diegolima/CyberCantina` via Milestone `#2`, Project `#2` `Epic` option, and 8 child issues (`#5`–`#12`) | Matches `docs/epics/README.md` tracking discipline with automatic `Closes #N` closure on merge. |
| **8 incremental packages** | Ship as 8 scoped increments prioritized by churn × size rather than one big-bang refactor | Minimizes merge-conflict exposure and isolates regression testing per subsystem. |
| **Ratchet modes & migration transactions (`v0.74.0`)** | `--check` acts as a strict ceiling check (non-fatal notice when legacy files shrink) while `--strict-ratchet`/`--ratchet` enforce tight baselines; `MigrationSpec.transactional` defaults to `True` (`BEGIN IMMEDIATE` + rollback) with `False` reserved for FK-toggling table rebuilds | Prevents baseline merge conflicts on unrelated feature PRs while giving refactoring PRs strict tightening, and guarantees atomic rollback for standard migrations without breaking `PRAGMA foreign_keys = OFF` rebuilds. |
| **Dual-facade monkeypatch lookup & `aclosing` sub-generators (`v0.75.0`)** | `turn_streaming.py` binds unpatched originals (`_DEFAULT_GET_REPO`, `_DEFAULT_EXECUTE_TURN_STREAM_EVENTS`) and wraps every delegated async sub-generator in `contextlib.aclosing(...)`; `clerk/context.py` resolves `run_character_post_turn_agent`, `extract_party_routine_from_turn`, `summarize_turn_chunk_structured`, and `llm_client` across `clerk.pipeline` / `phase5_clerk` / `phase4_clerk` | Prevents patched attributes from comparing equal to themselves during dual-facade fallback lookup, ensures client SSE disconnects propagate `GeneratorExit` to cancel Phase 3 synchronously while preserving `asyncio.shield` in Phase 5, and keeps 80+ existing test `monkeypatch` hooks working without edits. |
| **Leaf shell DTOs & sibling chat hooks (`v0.76.0`)** | Extract shell modal/tab union contracts (`WorldTab`, `CodexFocusRequest`, `StoryModalTab`, `ContextHealthTab`, `DeleteTarget`, `SeedUpdateTarget`, `PendingChapterStreamRequest`) into leaf `src/types/appShell.ts`, pure shell helpers (`buildWorldInspectorModalKey`, `buildMechanicsGuideFocusRequest`, `computeCampaignActiveCharacterIds`) into `src/utils/appShellHelpers.ts`, and chat-scoped hooks into `src/components/chat/hooks/` | Satisfies `dependency-cruiser` (`no-hooks-to-components` and `no-types-outgoing`) without editing grandfathered oversized modal files (`WorldInspectorModal`, `WorldCodexTab`, `ContextHealthModal`, `StoryChaptersTab`) and keeps top-level `src/hooks/*` strictly component-free. |
| **Acyclic `app.engine.llm`, Ollama fallthrough & `zcc/` dynamic limits (`v0.77.0`)** | Resolve monkeypatchable `llm_client` globals/singleton via `sys.modules` + `HttpClientProvider(Protocol)`, wrap delegated SSE/NDJSON async generators in `contextlib.aclosing`, return explicit fallthrough signals (`None` / `entered_http_200` flag) for native Ollama -> OpenAI-compat fallback, resolve `import_export_service` constants dynamically in `zcc/staging.py`, and split campaign ingestion over `repo._connect()` into structure/state modules | Keeps `app.engine.llm` strictly acyclic under `tach check`, preserves all 120+ `llm_client` and ZCC test monkeypatch seams, eliminates ReDoS/log-injection/error-exposure regressions, and keeps every `llm/` and `zcc/` file `<= 800 LOC` and function `<= 150 LOC`. |
| **Engine package DAGs, dynamic seams & lazy `choices` imports (`v0.79.0`)** | Decompose `movement` into a 7-module bottom-up DAG (`routing` leaf -> `routines` -> `plan_builder`/`routine_advancement` -> `advancement` -> `orchestration`, plus `masking` leaf), separate `parties` reconciliation/overrides from `cognition_prompts`/`zone4_prompts`, split `gm_talk`/`gm_tools` behind facades exporting cross-module `_` helpers + `logger` + dynamic `llm_client`/`execute_gm_tool`/limit resolution, and keep `app.engine.choices` imports function-local in `phase1_pre` with dynamic `random`/`llm_client` lookup | Eliminates all 5 oversized engine files and 15 functions from `code_budget_baseline.json` with zero import cycles, bit-identical relocation clearing semantics (`(matched, plan)` sentinel), and full `monkeypatch` compatibility. |
| **Repository mixin subpackages, acyclic schema DAGs & identity sentinels (`v0.80.0`)** | Split `app/schemas/{character,world,turn}.py` into bottom-up acyclic subpackages (`LocationEdge` under `TYPE_CHECKING`, 4 transitive `schemas.turn` re-exports preserved), decompose `app/db/repos/{worlds,turns,campaign_spatial,campaign_lore_items}.py` into 18 single-domain leaf mixins with `conn`-scoped helpers composed linearly in `CantinaRepository` alongside `CampaignMapUpdateMixin`, and resolve monkeypatched `utc_now_iso` / `embed_text` via module-level `_DEFAULT_*` identity sentinels | Eliminates all 7 backend data/contract files and 16 oversized repository methods from `code_budget_baseline.json` with zero MRO duplicates or method shadowing, intact transaction atomicity, and bit-identical Pydantic v2 schemas. |
| **Domain modal/codex subpackages & sequential stylesheet partials (`v0.81.0`)** | Extract 7 oversized modal/codex/canvas shells behind compatibility re-exports with local domain hooks/helpers (`agentChanges/`, `party/`, `providers/wizard/`, `story/branchGraph/`, `world/codex/`, `world/inspector/`, `newCampaign/`), standardize plain `{ message }` error extraction via `extractErrorMessage`, and split all 9 `> 1,200 LOC` CSS partials byte-for-byte into ordered numbered partials in `frontend/src/styles.css` with `15-responsive.css` strictly last | Eliminates the final 16 oversized frontend files (7 TSX + 9 CSS) from `code_budget_baseline.json`, preserves full browser & SSR cascade parity, and completes all 8 epic increments with zero remaining grandfathered files. |

---

## 4. Feature Roadmap & Status

### Baseline Snapshot (2026-12-03)
- **Backend (`backend/app/`):** 182 `.py` files — **28** are `>= 1,000 LOC`, **17** are `>= 1,500 LOC`.
- **Frontend (`frontend/src/`):** 385 files (`.ts`/`.tsx`/`.css`) — **52** are `>= 1,000 LOC`, **28** are `>= 1,500 LOC`.

| # | Feature | Depends On | Status | GitHub Issue | Feature Package | Summary |
|---|---|---|---|---|---|---|
| 1 | Code-Size Budget Ratchet & SQLite Migration Registry | — | `completed` | [#5](https://github.com/diegolima/CyberCantina/issues/5) | [0.74.0-code-budgets-and-sqlite-migrations](../features/0.74.0-code-budgets-and-sqlite-migrations/FRD.md) | Add `scripts/check_code_budgets.py` + `scripts/code_budget_baseline.json` CI gate (`800 LOC` file / `150 LOC` Python fn / `1,200 LOC` CSS, exempting tests & catalogs); decompose `backend/app/db/repos/schema_init.py` (2,201 LOC, 30 commits) into `backend/app/db/migrations/` registry + legacy upgrade modules |
| 2 | Turn Pipeline Core Decomposition | #1 | `completed` | [#6](https://github.com/diegolima/CyberCantina/issues/6) | [0.75.0-turn-pipeline-core-decomposition](../features/0.75.0-turn-pipeline-core-decomposition/FRD.md) | Split `backend/app/routers/campaign_routes/turn_streaming.py` (2,117 -> 250 LOC) into `turn_exec/` behind facade, and `backend/app/engine/clerk/pipeline.py` (2,666 -> 116 LOC) into `ClerkTurnContext` + `clerk/stage0..stage5` |
| 3 | Frontend App Shell & Chat Stage Decomposition | #1 | `completed` | [#7](https://github.com/diegolima/CyberCantina/issues/7) | [0.76.0-frontend-app-shell-and-chat-decomposition](../features/0.76.0-frontend-app-shell-and-chat-decomposition/FRD.md) | Break up `frontend/src/App.tsx` (1,861 -> 611 LOC), `frontend/src/components/ChatStage.tsx` (2,700 -> 686 LOC), `ChatComposer.tsx` (1,686 -> 427 LOC), and `TurnCard.tsx` (1,615 -> 507 LOC) into domain hooks and focused subcomponents |
| 4 | ZCC Import/Export & LLM Transport Decomposition | #1 | `completed` | [#8](https://github.com/diegolima/CyberCantina/issues/8) | [0.77.0-zcc-and-llm-transport-decomposition](../features/0.77.0-zcc-and-llm-transport-decomposition/FRD.md) | Package `backend/app/services/import_export_service.py` (3,275 -> 66 LOC) + `zcc_campaign_io.py` (2,225 -> 37 LOC) into `backend/app/services/zcc/` behind facades; extract `backend/app/engine/llm/` transport adapters (`transport_relay`, `transport_ollama`, `transport_openai`, `telemetry_and_cache`) behind the `llm_client` singleton facade (2,029 -> 248 LOC) |
| 5 | Map Topology Editor Decomposition | #1 | `completed` | [#9](https://github.com/diegolima/CyberCantina/issues/9) | [0.78.0-map-topology-editor-decomposition](../features/0.78.0-map-topology-editor-decomposition/FRD.md) | Decompose `SpatialTopologyCanvas.tsx` (3,562 -> 422 LOC), `MapDetailsDrawer.tsx` (2,879 -> 310 LOC), `SpatialTopologyView.tsx` (2,751 -> 672 LOC), `MapDialogs.tsx` (2,374 -> 36 LOC), `useTopologyMutations.ts` (2,262 -> 244 LOC), and `spatialConsistency.ts` (2,421 -> 28 LOC) into layered canvas components, pure snapshot/consistency modules, and per-entity inspector/dialog files |
| 6 | Movement, Parties & GM Engine Decomposition | #1 | `completed` | [#10](https://github.com/diegolima/CyberCantina/issues/10) | [0.79.0-movement-parties-gm-decomposition](../features/0.79.0-movement-parties-gm-decomposition/FRD.md) | Split `backend/app/engine/movement.py` (2,726 LOC) into `engine/movement/`, `backend/app/engine/parties.py` (2,571 LOC) into `engine/parties/` (separating prompt rendering from state reconciliation), plus `gm_tools.py` (1,676 LOC, 961-LOC dispatcher), `gm_talk.py` (1,500 LOC), and `phase1_pre.py` (1,485 LOC) |
| 7 | Repository Mixins & Pydantic Schema Packaging | #1 | `completed` | [#11](https://github.com/diegolima/CyberCantina/issues/11) | [0.80.0-repo-mixins-and-schemas-packaging](../features/0.80.0-repo-mixins-and-schemas-packaging/FRD.md) | Split `backend/app/db/repos/{worlds.py,turns.py,campaign_spatial.py,campaign_lore_items.py}` into focused mixins composed in `CantinaRepository`, and convert `backend/app/schemas/{world.py,turn.py,character.py}` into re-exporting subpackages |
| 8 | Complex Modals, Codex & Large Stylesheets | #1 | `completed` | [#12](https://github.com/diegolima/CyberCantina/issues/12) | [0.81.0-modals-codex-and-stylesheets-decomposition](../features/0.81.0-modals-codex-and-stylesheets-decomposition/FRD.md) | Split `NewCampaignModal.tsx` (2,543 LOC), `WorldCodexTab.tsx` (2,419 LOC), `WorldInspectorModal.tsx` (2,219 LOC), `ModelConfigWizardModal.tsx` (1,957 LOC), `BranchGraphCanvas.tsx` (1,987 LOC), `AgentChangesModal.tsx` (1,502 LOC), `PartyManagementModal.tsx` (1,638 LOC), and split all CSS partials exceeding `1,200 LOC` (`04-chat-and-turns.css`, `09-providers-and-models.css`, `05-composer-and-slash.css`, `13-parties-and-map-search.css`, `06-inspector-and-lore.css`, `12-world-codex.css`, `14-story-and-bookmarks.css`, `07-modals-and-forms.css`, `11-prompts-and-admin.css`) into ordered partials `<= 1,200 LOC` |

---

## 5. Worktree & Merge Hygiene

- Every child feature links back via `epic: codebase-modularization-and-budgets` in the YAML frontmatter of its `FRD.md`, `REVIEW.md`, `PLAN.md`, and optional `ARCHITECTURE.md`.
- Each child feature runs in its own isolated worktree (`scripts/worktree.sh create <slug>`) with its own feature-package approval gate and full verification pass (`ruff`, `tach`, `pytest`, `arch:check`, `css:audit`, `build`, `test`, `generate_arch_docs.py --check`, and `scripts/check_code_budgets.py` once Increment #1 ships).
- **Merge-time updates only:** To prevent merge conflicts across parallel worktrees, do **not** edit `docs/epics/codebase-modularization-and-budgets.md` inside in-flight feature branches. Update the Feature Roadmap table (`status`, `Feature Package` link) and any newly settled decisions at merge time on the rebased branch, and include `Closes #<N>` in the merge commit message when a GitHub issue is linked.
