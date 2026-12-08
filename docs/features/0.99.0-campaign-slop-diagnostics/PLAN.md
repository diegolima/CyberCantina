---
feature: campaign-slop-diagnostics
target_version: 0.99.0
epic: prose-anti-slop-and-samplers
github_issue: 14
document_type: plan
status: completed
last_updated: 2026-12-08
---

# Implementation Plan
## Campaign Slop & Repetition Diagnostics

**Epic:** [prose-anti-slop-and-samplers](../../epics/prose-anti-slop-and-samplers.md)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/campaign-slop-diagnostics` (`feat/campaign-slop-diagnostics`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Leaf Schemas & Clean-Room Statistical Analyzer
*(Respect `backend/tach.toml`: `app.schemas.prose_diagnostics` is a leaf Pydantic module; `app.services.prose_diagnostics` depends only on `app.schemas`, zero `app.routers` / `app.engine` imports, zero ML dependencies, ReDoS-safe linear tokenization.)*

- [x] Create `backend/app/schemas/prose_diagnostics.py`:
  - Define `ProseDiagnosticSeverity`, `ProseDiagnosticsStatus`, `DiagnosticCategory`, `RepeatedPhraseItem` (including `hint_text`), `MannerismHitItem` (including `hint_text`), `SentenceOpenerItem` (including `hint_text`), `CorrectiveHintItem`, and `ProseDiagnosticsResponse`.
- [x] Create `backend/app/services/prose_diagnostics_lexicon.py` and `backend/app/services/prose_diagnostics.py`:
  - Implement branch-safe turn selection (`resolve_branch_prose_turns(bundle, *, window, leaf_turn_id)` with visited-set ancestor walk, strict `depth_index > 0 and raw_prose.strip()` filter excluding Turn `#0` author seed prose and `user_message`, and `20_000`-char per-turn safety bound).
  - Implement linear preprocessing (quote/markdown normalization, abbreviation-safe sentence splitter, alphanumeric/apostrophe tokenizer) and campaign proper-noun stopset extraction (`character_records`, `turn.cognition_character_names`, `visible_locations`, `campaign.persona_snapshot`).
  - Implement Signal 1 (`repeated_phrases` 2/3/4-grams + `>= 80%` subsumption deduplication + bounded `sample_snippet` + `hint_text`), Signal 2 (`mannerism_hits` via exact normalized word-token sequence scans + speaker attribution + `hint_text`), Signal 3 (`sentence_openers` skipping quoted dialogue + `hint_text`), Signal 4 (`lexical_diversity_mattr` 50-word MATTR + `overall_status`), and deterministic constructive `corrective_hints`.
  - Return `insufficient_data` cleanly when `< 3` eligible generated prose turns exist on the branch.

---

## Stage 2: Campaign Sub-Router & Facade Re-Exports
*(Keep `crud_and_state.py <= 1,252 LOC` untouched by adding a dedicated sub-router.)*

- [x] Create `backend/app/routers/campaign_routes/prose_diagnostics_routes.py`:
  - Expose `GET /api/campaigns/{campaign_id}/prose-diagnostics` (`window: int = Query(default=20, ge=5, le=50)`, `leaf_turn_id: str | None = Query(default=None)`).
  - Enforce `get_current_user` + `repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)` (`404` on `KeyError` or unknown `leaf_turn_id`; clean `insufficient_data` response if `RuntimeError` indicates no root turn yet), preserve `_resolve_facade_attr("get_repo", get_repo)`, and call `analyze_campaign_prose(bundle, window=window, leaf_turn_id=leaf_turn_id)`.
- [x] Register & re-export `get_campaign_prose_diagnostics` in `backend/app/routers/campaign_routes/__init__.py` and `backend/app/routers/campaigns.py`.

---

## Stage 3: Frontend Types, API Client & Composer `@narrator:` Helpers
- [x] Create `frontend/src/types/proseDiagnostics.ts` and export from `frontend/src/types/index.ts`.
- [x] Update `frontend/src/api/campaigns.ts`:
  - Add `getProseDiagnostics(campaignId: string, opts?: { window?: number; leafTurnId?: string | null }): Promise<ProseDiagnosticsResponse>`.
- [x] Update `frontend/src/utils/mentions.ts`:
  - Export `hasNarratorGuidanceHint(rawText, hintText)` and `appendNarratorGuidanceHint(rawText, hintText)` enforcing idempotency, line preservation alongside existing commands/`@whispers`, and `PROSE_GUIDANCE_MAX_CHARS = 1000`.

---

## Stage 4: `Prose Variety` Inspector Tab & Composer Wiring
*(Keep `ContextHealthModal.tsx <= 1,049 LOC`, `ChatStage.tsx <= 800 LOC`, and dedicated styles in `04d-prose-diagnostics.css`.)*

- [x] Create `frontend/src/styles/04d-prose-diagnostics.css` and import it in `frontend/src/styles.css` immediately after `04c-whispers-telemetry-and-routing.css` (keeping `15-responsive.css` last).
- [x] Create `frontend/src/components/chat/proseDiagnosticsHelpers.ts`:
  - Pure display helpers (status badge metadata, severity label/class helpers, hint aggregation helpers).
- [x] Create `frontend/src/components/chat/ContextHealthProseTab.tsx`:
  - Lazy/on-tab fetch via `campaignsApi.getProseDiagnostics` with cancelled/monotonic sequence guard against stale window/turn switches (and optional `initialDiagnostics` / `initialDiagnosticsError` props for SSR testing), lookback window selector (`10` / `20` / `35`), manual Refresh, **`Actor Samplers`** button (`onOpenSettings`), `<MechanicsHelpButton topicId="directing-prose-diagnostics" />`, summary banner, sequential partial-fit **`Add Top Hints to @narrator:`**, per-finding `+ @narrator:` / `✓ Added` buttons bound to each item's `hint_text`, inline `1000`-char limit warning, **`Return to Composer`** button, and clean `insufficient_data` / `clean` empty states.
- [x] Wire `"prose_variety"` tab (gated on `showProseVarietyTab = Boolean(bundle)`, deriving `campaignId` and `leafTurnId` from `bundle` / `inspectedTurn`) into `frontend/src/components/chat/ContextHealthModal.tsx` and pass `composerInputText={inputText}`, `onInsertNarratorHint`, and `onFocusComposer` from `frontend/src/components/ChatStage.tsx`.

---

## Stage 5: In-App Codex Mechanics, Unit/API/SSR Tests & Full Verification
- [x] Update `frontend/src/types/mechanics.ts` (`"directing-prose-diagnostics"`) and `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`subcategoryId: "directing"`), regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`, and update exact count & partial assertions:
  - `frontend/src/components/__tests__/codexGameMechanics.test.tsx` (`26` -> `27`)
  - `backend/tests/test_gm_mechanics.py` (`assert len(catalog.articles) == 26` -> `27`)
  - `frontend/src/components/__tests__/modalsCodexAndStylesDecomposition.test.tsx` (`expectedOrder`: insert `"04d-prose-diagnostics.css"` immediately after `"04c-whispers-telemetry-and-routing.css"`)
- [x] Add backend unit & API integration tests (`backend/tests/test_prose_diagnostics.py`):
  - Insufficient data (`< 3` generated turns, plus verifying `depth_index == 0` opening seed turn and `user_message` are excluded), clean well-varied prose (`status == "clean"`, zero findings).
  - Proper-noun stopset immunity (character/historical cognition/location/persona names ignored), 2/3/4-gram thresholds & `>= 80%` subsumption, mannerism token-sequence matching (zero substring false positives) + speaker attribution, narrative-only sentence openers (quoted dialogue ignored), `> 20_000`-char turn capping, `hint_text` stamped on every finding, and MATTR bounds.
  - Branch & historical `leaf_turn_id` ancestor scoping (alternate-branch clichés ignored; cyclic `parent_turn_id` guard verified).
  - HTTP route ownership (`404` on foreign campaign / bad `leaf_turn_id`, `insufficient_data` on no-root-turn `RuntimeError`), `window` bounds (`422` when `< 5` or `> 50`), zero LLM calls / zero DB writes.
- [x] Add frontend unit & SSR tests (`frontend/src/components/chat/__tests__/proseDiagnostics.test.tsx` and `frontend/src/utils/__tests__/mentions.test.ts`):
  - `hasNarratorGuidanceHint` / `appendNarratorGuidanceHint` idempotency, preservation of `/` commands & `@Character:` whispers, `PROSE_GUIDANCE_MAX_CHARS = 1000` limit enforcement, and sequential bulk partial-fit behavior.
  - `ContextHealthProseTab` & `ContextHealthModal` (`initialTab="prose_variety"`) SSR assertions (`clean`, `elevated`, `insufficient_data`, per-finding `hint_text` / `✓ Added` state, `limit_reached` warning, error state, and `Prose Variety` tab gating on `bundle` present vs `bundle={null}`).
- [x] Update existing `ContextHealthModal` tab test wording/coverage in `frontend/src/components/__tests__/contextHealth.test.tsx` if needed.
- [x] Run full verification suite inside `.worktrees/campaign-slop-diagnostics`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest -n auto backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
  - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Stage 6: Planned Sibling Wiki Updates (Deferred Until Merge Time)
*(Per `AGENTS.md`, apply and verify in `../cybercantina-wiki` on `master` only when merging `feat/campaign-slop-diagnostics` to `main`.)*
- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md` (Section 5: Diagnostics): Document the **Prose Variety** tab inside **Context Health** (lookback window, Repeated Phrases, Mannerisms & Body Tics, Sentence Openers, Lexical Diversity / MATTR, and one-click `+ @narrator:` corrective hints + jump to Actor Samplers).
- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md` (Ephemeral Prose Guidance `@narrator:`): Note the shortcut from **Context Health → Prose Variety** to insert targeted `@narrator:` hints directly into the composer.
- [x] Verify `../cybercantina-wiki/_Sidebar.md` and `Home.md` remain accurate.
