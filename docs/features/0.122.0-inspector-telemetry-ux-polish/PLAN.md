---
feature: inspector-telemetry-ux-polish
target_version: 0.122.0
document_type: plan
status: completed
last_updated: 2026-12-11
---

# Implementation Plan
## Inspector, Context Health & Agent Changes UX Polish

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/inspector-telemetry-ux-polish` (`feat/inspector-telemetry-ux-polish`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Knowledge of You — Provenance Snapshot & Live Item Name Resolution
- [x] `backend/app/schemas/persona.py` & `frontend/src/types/persona.ts`:
  - Add optional `display_label: str | None = Field(default=None, max_length=200)` / `display_label?: string | null` on `PersonaKnowledgeProvenance`.
- [x] `backend/app/engine/clerk/gossip.py` & `backend/app/engine/clerk/stage4_movement_gossip.py`:
  - Add optional `persona_snapshot: PersonaRecord | None = None` to `apply_turn_persona_state_and_gossip` (passed from `stage4_movement_gossip.py`).
  - Add `_extract_provenance_display_label(entry: Any) -> str | None` in `gossip.py` to safely read `display_label` from both SQLite-hydrated plain `dict` provenance entries and `PersonaKnowledgeProvenance` objects.
  - Resolve and persist `display_label` (`Age: ...`, `Item: ...`, `Lore: ...`) on direct reveals and gossip transfers (inheriting source provenance `display_label` via `_extract_provenance_display_label` if the item left live/snapshot inventory).
- [x] `frontend/src/components/world/codexCharacter/personaKnowledgeHelpers.ts` (new):
  - Implement `resolvePersonaKnowledgeLabel` with priority: `age` -> live `personaTurnState` items -> `personaSnapshot` items -> `personaSnapshot.lore_entries` -> `provenance?.display_label` -> raw `key`.
- [x] `frontend/src/components/world/codex/CodexDetailPane.tsx`, `frontend/src/components/world/CodexCharacterDetail.tsx`, `frontend/src/components/world/codexCharacter/CampaignCharacterStateTab.tsx`:
  - Pass `personaTurnState={effectivePersonaTurnState}` in both `CodexDetailPane.tsx` character render sites (global search + `major_characters`).
  - Forward `personaTurnState` through `CodexCharacterDetail.tsx` to `CampaignCharacterStateTab.tsx` (respecting `1071` / `1037` LOC baselines).
  - Replace inline label lookup in `CampaignCharacterStateTab.tsx` with `resolvePersonaKnowledgeLabel`.

---

## Stage 2: Context Health — Kept Working Turns, Episodic Chunks & Zone Breakdown Counts
- [x] `backend/app/engine/telemetry.py`:
  - Update `_format_dropped_summary` to append `({kept} kept)` for `dropped_zone3_turns` and `dropped_zone2_chunks` whenever `total_available > 0 and total_available >= dropped`.
- [x] `frontend/src/components/chat/contextHealthHelpers.ts`:
  - Add `formatContextDroppedSummary(summary)` deriving the trimmed string from `summary.budget_report` when present and yielding at least one drop/downgrade segment (guarding `(X kept)` with `total_available > 0 && total_available >= dropped` for retroactive historical turn support), falling back to `summary.dropped_summary ?? null` otherwise.
  - Use `formatContextDroppedSummary` inside `buildContextHealthTooltip`.
- [x] `frontend/src/components/chat/ContextHealthModal.tsx`:
  - Render `formatContextDroppedSummary(summary)` in the `Context Trimmed:` callout.
- [x] `frontend/src/components/chat/ContextHealthZoneBar.tsx`:
  - Show `(X turns)` / `(X/Y turns)` for Zone 3 and `(X chunks)` / `(X/Y chunks)` for Zone 2 in enriched `seg.label` (updating both legend items and segment `title` tooltips, even when `zone3_tokens === 0`) whenever `total_available > 0 && total_available >= dropped`.

---

## Stage 3: Clerk & Character State Changes Modals — Flexbox Scroll Fix & Collapsible Category Cards
- [x] `frontend/src/styles/04f-agent-pills-and-telemetry.css` & `frontend/src/styles/15a-responsive-shell-and-mobile.css`:
  - Add `.agent-changes-modal-panel` (`width: min(720px, 94vw);`, inheriting `.modal-panel`'s `88vh`/`100dvh` & flex layout), `.agent-changes-modal-panel > .modal-header { flex-shrink: 0; }`, and `.agent-changes-modal-body` (`flex: 1 1 auto; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 14px;`).
  - Add `.modal-panel.agent-changes-modal-panel` to the mobile full-screen modal rule in `15a-responsive-shell-and-mobile.css`.
  - Add `flex-shrink: 0` on `.agent-modal-card`, `min-width: 0; overflow-wrap: anywhere; word-break: break-word;` on `.agent-modal-card-body`, and `.agent-modal-card-toggle` button resets (`width: 100%; border: 0; border-bottom: 1px solid var(--border-subtle); font-family: inherit; text-align: left; cursor: pointer; justify-content: space-between;`, `&[aria-expanded="false"] { border-bottom-color: transparent; }`, inset `outline: 2px solid var(--accent-cyan); outline-offset: -2px;`).
- [x] `frontend/src/components/inspector/agentChanges/agentChangesShared.tsx`:
  - Add collapsible `AgentModalCard` component (`{ icon, title, headerMeta?: React.ReactNode, defaultOpen = true, bodyStyle?, children }`, expanded by default, `<button type="button" className="agent-modal-card-header agent-modal-card-toggle" aria-expanded={isOpen}>` header with `headerMeta` + `ChevronDown`/`ChevronRight` `aria-hidden="true"`).
- [x] `frontend/src/components/inspector/AgentChangesModal.tsx`, `ClerkChangesModalView.tsx`, `CharacterChangesModalView.tsx`, `CharacterInventoryAndMemoryCards.tsx`:
  - Key the active view in `AgentChangesModal.tsx` by `${target.turnId}:${target.agentKey}` so collapsed state resets across turns/agents (staying well within the `180` LOC cap).
  - Replace inline `maxHeight: "90vh"` / `overflowY` overrides with `.agent-changes-modal-panel` and `.agent-changes-modal-body`.
  - Migrate static `.agent-modal-card` blocks in all three view components to `<AgentModalCard>` (passing `Arc Objective` action + disruption badges via `headerMeta`).

---

## Stage 4: Verification Matrix & Tests
- [x] **Targeted unit/component tests:**
  - Backend `pytest`:
    - `test_user_personas.py`: test `PersonaKnowledgeProvenance.display_label` persistence (`_dump_provenance_json`), direct reveal label capture, and gossip inheritance from both `PersonaKnowledgeProvenance` objects and SQLite-hydrated plain-`dict` source provenance entries.
    - `test_turn_telemetry.py`: test `_format_dropped_summary` kept-count formatting (Zone 3, Zone 2, `0 kept` when `total == dropped`, and omitting `(0 kept)` when `total == 0`).
  - Frontend `vitest`:
    - `worldCodex.test.tsx` / `personaCampaignInventory.test.tsx`: test `resolvePersonaKnowledgeLabel` and Codex rendering for live mid-campaign items, renamed items, dropped items with `display_label`, `personaSnapshot === null`, and global-search `CodexDetailPane` wiring.
    - `contextHealth.test.tsx`: test `formatContextDroppedSummary` (live + retroactive historical `budget_report` + zero-total guard), `buildContextHealthTooltip`, and `ZoneBreakdownBar` turn/chunk legend counts (healthy, trimmed, and `0/8` with `zone3_tokens === 0`).
    - Agent-changes modal tests (including existing `arcObjectivesUi.test.tsx` and `modalsCodexAndStylesDecomposition.test.tsx`): verify `<AgentModalCard>` `aria-expanded` collapsible headers and `Arc Objective` `headerMeta` badges across `ClerkChangesModalView` & `CharacterChangesModalView`, `.agent-changes-modal-panel`/`.agent-changes-modal-body` classes, and `.agent-modal-card { flex-shrink: 0 }` / `.agent-modal-card-toggle` in `04f-agent-pills-and-telemetry.css` (using dynamic `node:fs` read pattern).
- [x] **Full Backend Checks:**
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
- [x] **Full Frontend Checks:**
  - *(If `mechanicsCatalog.ts` is modified, run `npm --prefix frontend run mechanics:export` first to regenerate `backend/app/reference/game_mechanics_catalog.json`.)*
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] **Budgets & Architecture Docs:**
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check` *(updates `docs/architecture/FRONTEND_GRAPH.md` and `docs/architecture/CROSS_LAYER_MAP.md` for `personaKnowledgeHelpers.ts`)*

---

## Stage 5: Planned Wiki & In-App Mechanics Updates
*(Defer `../cybercantina-wiki` edits until merge time so parallel worktrees do not collide on `master`; update `mechanicsCatalog.ts` + regenerate `game_mechanics_catalog.json` via `mechanics:export` inside the worktree if needed.)*
- [x] Check `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`memory-context-health` and `directing-knowledge-gossip`) for any concise reference updates needed inside the worktree (verified existing reference text already covers Knowledge of You provenance and Context Health trimming accurately; no `mechanics:export` regeneration needed).
- [x] At merge time, update `../cybercantina-wiki/Context-Sizing-and-Performance.md` (document kept working-memory turn / episodic chunk counts in Context Trimmed callouts and Zone Breakdown legend).
- [x] At merge time, update `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md` (document Knowledge of You live/dropped item name display and collapsible, scrollable Clerk/Character state-change inspection cards).
