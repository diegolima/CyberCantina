---
feature: inspector-telemetry-ux-polish
target_version: 0.122.0
document_type: review
status: completed
last_updated: 2026-12-11
---

# Pre-Implementation Architectural Review
## Inspector, Context Health & Agent Changes UX Polish

**Status:** Completed (`0.122.0`)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Code-Budget Ceiling Traps (`scripts/code_budget_baseline.json`)
- **Trap:** Three files in this change sit at or near their CI baseline caps in `scripts/code_budget_baseline.json`:
  - `frontend/src/components/world/codexCharacter/CampaignCharacterStateTab.tsx`: **1037 / 1037 LOC** (0 lines headroom).
  - `frontend/src/components/world/CodexCharacterDetail.tsx`: **1071 / 1071 LOC** (0 lines headroom).
  - `frontend/src/components/chat/ContextHealthModal.tsx`: **952 / 969 LOC** (17 lines headroom).
- **Mitigation:**
  - Extract the multi-tier knowledge label resolver into `frontend/src/components/world/codexCharacter/personaKnowledgeHelpers.ts` so `CampaignCharacterStateTab.tsx` actually *shrinks* below its baseline.
  - In `CodexCharacterDetail.tsx`, forward `personaTurnState={personaTurnState}` into `<CampaignCharacterStateTab />` on the same line as `personaSnapshot={persona}` (or compact a single prop line) so total LOC stays `<= 1071`.
  - Keep `formatContextDroppedSummary` in `frontend/src/components/chat/contextHealthHelpers.ts`, keeping `ContextHealthModal.tsx` diff to a 1-line replacement.

### 2. Dual Render Sites in `CodexDetailPane.tsx`
- **Trap:** `CodexDetailPane.tsx` renders `<CodexCharacterDetail kind="character" />` in **two** independent branches:
  1. Global search hit branch (~line 361), which previously omitted `personaTurnState`.
  2. `major_characters` section branch (~line 544), which already passed `personaTurnState={effectivePersonaTurnState}` (though `CodexCharacterDetail` dropped it when forwarding to `CampaignCharacterStateTab`).
- **Mitigation:** Wire `personaTurnState={effectivePersonaTurnState}` on **both** `<CodexCharacterDetail>` invocations in `CodexDetailPane.tsx`, and test both paths in `worldCodex.test.tsx`.

### 3. Resolution Priority Order & Renamed-Then-Removed Lifecycle Boundary
- **Trap:** If `provenance.display_label` or `personaSnapshot` is checked *before* `personaTurnState`, renaming an item in-campaign (`mutate_campaign_persona_item` with `action="update"`, which preserves the item's original `id`) will keep showing the stale unlock-time or campaign-start name. Conversely, if `personaSnapshot` is omitted or checked after `provenance.display_label`, legacy DB rows where a starting item was later unequipped/dropped and lacked `display_label` could regress, or `Lore` / `Age` entries could fall through improperly.
- **Mitigation:** Enforce strict lookup precedence in `resolvePersonaKnowledgeLabel`:
  1. `"age"` + `personaSnapshot?.age` -> `Age: ${personaSnapshot.age}`
  2. Live `personaTurnState` (`equipped` + `inventory`) -> `Item: ${item.name}`
  3. Static `personaSnapshot` (`equipped` + `inventory`) -> `Item: ${item.name}`
  4. Static `personaSnapshot.lore_entries` -> `Lore: ${lore.title}`
  5. `provenance?.display_label?.trim()` (covers dropped/transferred mid-campaign items)
  6. Raw `key` fallback.
  - Additionally, pass `personaTurnState` safely when `personaSnapshot` is `null` so runtime items or provenance labels never require `personaSnapshot !== null` to resolve.
  - **Accepted lifecycle boundary:** If a mid-campaign item is revealed on Turn 1, renamed on Turn 2, and removed on Turn 3, live lookup displays the renamed name while held and falls back to the unlock-time `display_label` once removed (intentional non-goal to avoid cross-table `character_states` rewrites on persona inventory mutations).

### 4. Backward Compatibility & SQLite-Hydrated `dict` Provenance Trap (`gossip.py`)
- **Trap:**
  1. Existing persisted SQLite rows in `character_states.persona_knowledge_provenance_json` only contain `unlocked_at_turn_id` and `learned_from`.
  2. `CharacterStateSnapshot.persona_knowledge_provenance` (`backend/app/schemas/character/runtime.py:314`) is typed `dict[str, Any]` and hydrated via `json.loads(...)` in `backend/app/db/repos/turns/props_and_hydration.py` as plain Python `dict`s, whereas in-memory unlocks create `PersonaKnowledgeProvenance` instances. Accessing `.display_label` directly on a hydrated source entry during gossip inheritance would raise `AttributeError: 'dict' object has no attribute 'display_label'` on Turn N+1.
  3. Existing unit tests (`backend/tests/test_user_personas.py:578`) call `apply_turn_persona_state_and_gossip(...)` without passing `persona_snapshot`.
- **Mitigation:**
  - Make `display_label: str | None = Field(default=None, max_length=200)` optional on `PersonaKnowledgeProvenance` (`backend/app/schemas/persona.py`), automatically serialized by `_dump_provenance_json` (`model_dump()`) and safely defaulting to `None` on legacy rows.
  - Keep `persona_snapshot: PersonaRecord | None = None` as an optional keyword parameter on `apply_turn_persona_state_and_gossip` (`backend/app/engine/clerk/gossip.py`), passing `persona_snapshot=ctx.persona_snapshot` from `stage4_movement_gossip.py`.
  - Read source provenance `display_label` through a type-safe helper `_extract_provenance_display_label(entry: Any) -> str | None` supporting both `dict` (`entry.get("display_label")`) and `PersonaKnowledgeProvenance` (`getattr(entry, "display_label", None)`).

### 5. Historical Turns, Synthetic Fixtures & Zero-Total Guards for Context Health
- **Trap:**
  1. Persisted historical turns store `dropped_summary` as a preformatted string inside `telemetry_json`. Updating only backend `_format_dropped_summary` would leave existing campaigns without kept counts.
  2. Synthetic test fixtures (or legacy partial reports) sometimes construct `Phase4BudgetReport` with `dropped_zone3_turns > 0` and `total_zone3_turns_available: 0`. Naively computing `Math.max(0, total - dropped)` without checking `total >= dropped` and `total > 0` would falsely append `(0 kept)` (or `(0/0 turns)` in `ZoneBreakdownBar`) when the total wasn't recorded.
  3. Existing test `frontend/src/components/__tests__/contextHealth.test.tsx:87-107` uses `SAMPLE_WARNING_TELEMETRY` (`total_zone3_turns_available: 8, dropped_zone3_turns: 2, total_zone2_chunks_available: 3, downgraded_zone2_chunks: 1, dropped_zone2_chunks: 0`) and asserts `"2 working-memory turns dropped"` in both tooltip and modal HTML; `backend/tests/test_turn_telemetry.py:98-111` similarly asserts `"2 working-memory turns dropped"` and `"1 episodic chunk downgraded"`.
- **Mitigation:**
  - Derive the dropped summary in `formatContextDroppedSummary(summary)` from `summary.budget_report` whenever `budget_report` is present and yields at least one reconstructed drop/downgrade segment, falling back to `summary.dropped_summary ?? null` otherwise (protecting lightweight mocks).
  - Guard `(X kept)` in both `_format_dropped_summary` / `formatContextDroppedSummary` and `(X/Y ...)` / `(X ...)` in `ZoneBreakdownBar` with `total_available > 0 && total_available >= dropped` (so `total_available = 2, dropped = 2` legitimately renders `(0 kept)` / `(0/2 turns)`, while `total_available = 0, dropped = 2` omits kept/total counts).
  - Keep the exact prefix `"2 working-memory turns dropped"` followed by `" (6 kept)"` so existing substring assertions in `contextHealth.test.tsx` and `test_turn_telemetry.py` remain green.

### 6. CSS `@layer` Cascade, `css:audit` Orphan Guard, Focus-Ring Clipping & `AgentModalCard` Badges
- **Trap:**
  1. Adding `overflow: hidden` to `.agent-modal-card` without `flex-shrink: 0` causes Flexbox to shrink cards below `min-content` and clip content instead of scrolling `.modal-body`.
  2. Hardcoded inline `maxHeight: "90vh"` on `.modal-panel` bypasses `--app-viewport-height` (`100dvh`) mobile chrome protection and misses `15a-responsive-shell-and-mobile.css` full-screen mobile rules.
  3. `frontend/scripts/audit-css.mjs` fails on orphan CSS classes; replacing `.agent-modal-card-header` with only `.agent-modal-card-toggle` would orphan `.agent-modal-card-header`. Also, `.agent-modal-card { overflow: hidden }` clips positive `outline-offset` focus rings on the toggle button.
  4. `CharacterChangesModalView.tsx:367-414` renders `Arc Objective` action + `Disruption` badges right-aligned inside `.agent-modal-card-header` (asserted in `arcObjectivesUi.test.tsx`), and `modalsCodexAndStylesDecomposition.test.tsx:650` enforces a `<= 180` LOC cap on `AgentChangesModal.tsx`.
  5. `frontend/src/styles.css` uses a strict 5-layer cascade (`@layer tokens, base, primitives, features, responsive`) audited by `npm --prefix frontend run css:audit` (`<= 900` LOC per partial, zero `!important`), and Vitest v4 stubs `.css` and `.css?raw` when `test.css` is disabled.
- **Mitigation:**
  - Put `.agent-changes-modal-panel`, `.agent-changes-modal-panel > .modal-header { flex-shrink: 0; }`, `.agent-changes-modal-body`, `.agent-modal-card { flex-shrink: 0; }`, `.agent-modal-card-toggle` (with native `<button>` resets, `[aria-expanded="false"] { border-bottom-color: transparent; }`, and inset `outline: 2px solid var(--accent-cyan); outline-offset: -2px;`), and `.agent-modal-card-body { min-width: 0; overflow-wrap: anywhere; word-break: break-word; }` inside `frontend/src/styles/04f-agent-pills-and-telemetry.css` (currently 382 LOC, zero `!important`), and add `.modal-panel.agent-changes-modal-panel` to `frontend/src/styles/15a-responsive-shell-and-mobile.css`.
  - Keep **both** `agent-modal-card-header` and `agent-modal-card-toggle` on the toggle `<button>` in `AgentModalCard`, and expose an optional `headerMeta?: React.ReactNode` slot on `AgentModalCard` so `Arc Objective` badges render cleanly to the left of the chevron (`arcObjectivesUi.test.tsx` stays green). Keep `AgentChangesModal.tsx` minimal (`key={`${target.turnId}:${target.agentKey}`}` stays well under 180 LOC).
  - If asserting CSS rules in Vitest, use the variable-specifier dynamic import (`const fsSpec = "node:fs"; await import(/* @vite-ignore */ fsSpec)`) + `new URL(..., import.meta.url)` pattern.

### 7. Layer Boundaries (`tach check`, `arch:check`, Clean-Room `tsc`)
- **Trap:** Importing upward into `schemas/` or adding static `node:*` imports in `frontend/src/**` breaks `tach check`, `arch:check`, or CI `tsc --typeRoots ./node_modules/@types --noEmit`.
- **Mitigation:**
  - `PersonaKnowledgeProvenance` stays in leaf `backend/app/schemas/persona.py`.
  - `personaKnowledgeHelpers.ts` imports only leaf `../../../types`.
  - `AgentModalCard` lives in `agentChangesShared.tsx` (already imported by all three agent-change view files) with zero circular dependencies.
