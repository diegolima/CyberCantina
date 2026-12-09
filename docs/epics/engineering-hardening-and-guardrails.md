---
epic: engineering-hardening-and-guardrails
status: completed
last_updated: 2026-12-09
github_project: https://github.com/users/diegolima/projects/2
github_milestone: https://github.com/diegolima/CyberCantina/milestone/4
---

# Epic: Engineering Hardening & Guardrails

Living architectural north-star, cross-feature invariants, and multi-phase execution roadmap addressing the findings of the `v0.96.0` engineering audit across static analysis, route security guardrails, code-budget hygiene, latent bug triage, and post-1.0 structural scalability.

---

## 1. Vision & Non-Goals

### Vision
Harden CyberCantina's codebase and CI pipelines ahead of `v1.0` without disrupting feature delivery or test seams:
1. **Clean-Cap Budgets & Immediate Bug Triage (Phase 1):** Clear stale code-budget baseline entries, enforce `--check-clean-caps` in CI, decompress modules crowding hard line caps, fix the 8 verified latent defects (`F8 #1–#8`), and fix `world-sheet-map-return` Escape-vs-Back consistency (`F6`).
2. **Static Analysis & Route Guardrails (Phase 2):** Add correctness-only frontend ESLint (`react-hooks`), centralize campaign route ownership/locking and `AppDomainError` hygiene, introduce staged `pyright` + expanded `ruff`, and burn down remaining `detail=str(exc)` across non-campaign routers to zero.
3. **Structural Scalability (Phase 3):** Incrementally compose `CantinaRepository`'s 38-mixin MRO into domain sub-repositories around a shared `ConnectionManager`, unify `WorldInspectorModal` dirty/save tracking with a Codex item-switch guard, and apply atomic CSS `@layer` ordering with `<900` LOC partials.

### Explicit Non-Goals
- **No CSS Modules (`.module.css`):** Keep CyberCantina's single global-partial CSS paradigm (`frontend/src/styles.css` + `frontend/scripts/audit-css.mjs`), avoiding tooling fragmentation and missed `var(--*)`/`@keyframes` checks.
- **No Prettier / formatting churn in ESLint:** Phase 2A ESLint is strictly correctness-focused (`react-hooks` + high-signal TypeScript bugs); do not introduce formatting-only rules that churn 159k+ TS/TSX LOC.
- **No `--strict-ratchet` CI failure on 1-line drops:** CI uses `--check-clean-caps` (failing only on deleted or now-under-cap baseline entries) so parallel feature worktrees do not suffer constant `code_budget_baseline.json` merge conflicts. Reserve `--strict-ratchet` for dedicated refactoring PRs.
- **No big-bang repository or state rewrite breaking test seams:** All `CantinaRepository` and router decompositions preserve existing facade attributes (`_resolve_facade_attr`, `app.routers.campaigns.*`, `app.db.repository.*`) so all `monkeypatch` suites continue passing incrementally.

---

## 2. Shared Architectural Invariants & Contracts

Every child feature under this epic must preserve these contracts:

1. **Facade & Monkeypatch Seam Integrity:**
   - Campaign route dependencies (`require_owned_campaign`, `owned_campaign_turn_lock`) and extracted sub-repositories **must** resolve monkeypatchable callables/gates (`get_repo`, `campaign_turn_gate`, `embed_text`, `_connect`) via `_resolve_facade_attr` / facade `sys.modules` lookups rather than stale direct bindings.
2. **Campaign Lock Ordering & Transactional Leaf Re-Read:**
   - Every campaign mutation route must verify campaign ownership **before** allocating or acquiring `campaign_turn_gate.lock_for(campaign_id)` (preventing non-owner lock-table allocation and timing oracles).
   - Multi-step SQLite mutations must re-read `active_leaf_turn_id` inside `BEGIN IMMEDIATE` rather than trusting a pre-transaction snapshot.
3. **Curated Domain Error Exposure (`AppDomainError`):**
   - HTTP/SSE error responses must never return raw `str(exc)` (`py/stack-trace-exposure`). Domain exceptions carry explicit `status_code` and curated `public_detail` strings; unexpected exceptions return generic curated messages while logging sanitized diagnostics server-side.
4. **Code-Budget Clean-Caps Contract:**
   - CI runs `scripts/check_code_budgets.py --check-clean-caps` (`<= 800 LOC` `.py`/`.ts`/`.tsx`, `<= 150 LOC` Python function, `<= 1,200 LOC` CSS partial). Any baseline entry that is deleted or drops within global caps must be removed from `scripts/code_budget_baseline.json` in the same PR.
5. **Single-Paradigm CSS & `css:audit` Contract:**
   - All styles stay in ordered partials imported by `frontend/src/styles.css` using tokens from `00-tokens.css` so `npm --prefix frontend run css:audit` validates 100% of selectors, variables, and keyframes. When `@layer` is adopted in Phase 3C, it must be applied atomically across all `@import`s.
6. **Appointment & Inventory Semantics:**
   - Same-bucket persona inventory duplicate `add` raises `DuplicatePersonaItemError` (`409 Conflict`); cross-bucket (`equipped` vs `inventory`) identical names remain permitted.
   - Appointment `arrived_at` timestamps are preserved on `label` and `grace_minutes` edits and cleared only on schedule/location/linger mutations.
   - Routine multi-day fast-forward respects `days_of_week` 7-day cadence and stops before any pending appointment's worst-case travel window.

---

## 3. Settled Decision Log

| Topic | Decision | Rationale |
|---|---|---|
| **Budget CI Gate (`F4`)** | Add **`--check-clean-caps`** in CI (fail on deleted or now-within-cap baseline entries; allow minor shrinkage without failing) | Catches stale/graduated baseline entries without causing `code_budget_baseline.json` merge conflicts across parallel feature worktrees; `--strict-ratchet` remains available for refactoring PRs. |
| **Persona Duplicate Add (`F8 #8`)** | **409 Conflict** on same-bucket duplicate add; keep cross-bucket duplicates allowed | Surfaces clear user feedback in `CampaignPersonaInventoryTab` while preserving existing spare-item cross-bucket contract (`test_persona_campaign_inventory.py`). |
| **Appointments UI (`F8 #7`)** | Preserve `arrived_at` on label/grace edits; add collapsible per-row advanced toggle for **`grace_minutes` + `24h linger`** (keeping `0m` when `start == end` by default) | Keeps appointment rows compact while exposing `grace_minutes` and valid `1440m` max linger without breaking explicit `0m` ("arrive & leave immediately") schedules. |
| **Legacy Major Event Vectors (`F8 #6a`)** | **Async idempotent startup backfill** alongside `backfill_missing_turn_verbatim` (separate meta key `location_major_event_vector_backfill_v1`) | Indexes pre-`0.94.0` location major events on already-migrated databases cleanly with real embeddings without bloating `vector_store.py` or re-writing synchronous `m0003`. |
| **Appointment Extractor Pre-Filter (`F8 #5`)** | Keep clocks/offsets/weekdays unconditional; move bare atmospheric words (`dawn`, `dusk`, `midnight`, `noon`, `tonight`, `tomorrow`, etc.) back under **`_COMMIT_HINTS`** | Eliminates frequent extra Clerk calls during atmospheric RP prose while retaining high recall for explicit scheduling cues. |
| **Frontend ESLint (`F2`)** | **Correctness-only ESLint v9** (`rules-of-hooks: error`, `exhaustive-deps: error` after auditing all 9 disables, high-signal TS bugs; **no Prettier**) | Eliminates stale hook closures (such as `StoryChaptersTab.tsx:199`) without formatting churn across 159k LOC. |
| **Route Guardrails Pacing (`F3`)** | Phased: **Campaign routers first** (Phase 2B with `AppDomainError` + shared lock deps), then **non-campaign routers** sweep to `0 detail=str(exc)` (Phase 2D) | Secures high-risk concurrent campaign endpoints immediately while keeping PR diffs reviewable. |
| **CSS Architecture (`F7`)** | **Reject CSS Modules**; split `<900` LOC partials + atomic **`@layer`** ordering in `styles.css` (Phase 3C) | Preserves full `audit-css.mjs` coverage and single styling model across the app. |

---

## 4. Feature Roadmap & Status

| # | Feature | Depends On | Status | GitHub Issue | Feature Package | Summary |
|---|---|---|---|---|---|---|
| 1 | Phase 1: Hygiene, Clean-Cap Budgets, Ceiling Splits & Audit Bug Triage | — | `completed` | [#15](https://github.com/diegolima/CyberCantina/issues/15) | [0.100.0-audit-phase1-hygiene-and-triage](../features/0.100.0-audit-phase1-hygiene-and-triage/) | Ratchet baseline + add `--check-clean-caps` CI gate; split `13b` CSS (`13d-appointments.css`), `ingest_worlds.py`, `save_from_campaign_preview.py`, `parties/lifecycle.py`, `mapPresence.ts`; fix `F8 #1–#8` and `world-sheet-map-return` Escape handling. |
| 2 | Phase 2A: Frontend ESLint & React Hooks Safety (`F2`) | #1 | `completed` | [#16](https://github.com/diegolima/CyberCantina/issues/16) | [0.101.0-audit-phase2a-frontend-eslint](../features/0.101.0-audit-phase2a-frontend-eslint/) | Correctness-only ESLint v9 flat config (`rules-of-hooks: error`, `exhaustive-deps: error`), audit/fix all 9 `exhaustive-deps` disables (including `StoryChaptersTab.tsx:199`), wire into CI. |
| 3 | Phase 2B: Campaign Route Guardrails & `AppDomainError` (`F3` Part 1) | #1 | `completed` | [#17](https://github.com/diegolima/CyberCantina/issues/17) | [0.102.0-audit-phase2b-campaign-route-guardrails](../features/0.102.0-audit-phase2b-campaign-route-guardrails/) | Typed `AppDomainError` + global FastAPI handler + facade-safe `require_owned_campaign` / `owned_campaign_turn_lock` helpers across campaign routers. |
| 4 | Phase 2C: Backend Static Typing (`pyright`) & Expanded `ruff` (`F1`) | #1 | `completed` | [#18](https://github.com/diegolima/CyberCantina/issues/18) | [0.103.0-audit-phase2c-backend-typing-and-ruff](../features/0.103.0-audit-phase2c-backend-typing-and-ruff/) | Staged `pyright` on leaf/non-mixin packages (`app/schemas`, `app/providers`, `app/engine/movement`, `app/security`) and incremental `ruff` (`B`, `UP`, `SIM`, `ASYNC`, `RUF`, selective `S`). |
| 5 | Phase 2D: Non-Campaign Router Error Hygiene Sweep (`F3` Part 2) | #3 | `completed` | [#19](https://github.com/diegolima/CyberCantina/issues/19) | [0.104.0-audit-phase2d-non-campaign-router-errors](../features/0.104.0-audit-phase2d-non-campaign-router-errors/) | Burn down remaining `detail=str(exc)` across `worlds.py`, `characters.py`, `auth.py`, `prompts.py`, `providers.py`, `themes.py`, `media.py`, `personas.py`, `admin_housekeeping.py`, `admin_messages.py`, `settings.py`, and `dependencies.py` to `0`. |
| 6 | Phase 3A: `CantinaRepository` Composed Domain Sub-Repositories (`F5`) | #4 | `completed` | [#20](https://github.com/diegolima/CyberCantina/issues/20) | [0.105.0-audit-phase3a-composed-subrepos](../features/0.105.0-audit-phase3a-composed-subrepos/) | Incremental composition of domain sub-repositories sharing a `ConnectionManager` / `*_conn` transaction helper behind `CantinaRepository` forwarding facades. |
| 7 | Phase 3B: World Sheet Dirty-State & Save Registry (`F6`) | #2 | `completed` | [#21](https://github.com/diegolima/CyberCantina/issues/21) | [0.106.0-audit-phase3b-world-sheet-dirty-registry](../features/0.106.0-audit-phase3b-world-sheet-dirty-registry/) | Replace scattered `saveHandleRef` chains in `WorldInspectorModal` with a modal-scoped dirty/save registry + Codex item-switch leave guard. |
| 8 | Phase 3C: CSS Cascade Layers & Oversized Partial Splits (`F7`) | #1 | `completed` | [#22](https://github.com/diegolima/CyberCantina/issues/22) | [0.107.0-audit-phase3c-css-layers-and-splits](../features/0.107.0-audit-phase3c-css-layers-and-splits/) | Split remaining `>900` LOC CSS partials (`15-responsive.css`, etc.) and adopt atomic `@layer` ordering across `styles.css`. |

---

## 5. Worktree & Merge Hygiene

- Every child feature links back via `epic: engineering-hardening-and-guardrails` and `github_issue: <N>` in the YAML frontmatter of its `FRD.md`, `REVIEW.md`, and `PLAN.md`.
- Each child feature executes inside its own isolated worktree (`scripts/worktree.sh create <slug>`) with full verification before merge.
- **Merge-time updates only:** Do **not** edit `docs/epics/engineering-hardening-and-guardrails.md` inside in-flight feature branches. Update the Feature Roadmap table (`status`, `Feature Package` link) and any newly settled cross-feature decisions on the rebased branch right before `git merge --ff-only`, and include `Closes #<N>` in the commit/merge message. Once all non-backlog features ship, set `status: completed` and close GitHub Milestone `#4`.
