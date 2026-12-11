---
feature: inspector-telemetry-ux-polish
target_version: 0.122.0
document_type: frd
status: completed
last_updated: 2026-12-11
---

# Feature Requirements Document (FRD)
## Inspector, Context Health & Agent Changes UX Polish

**Status:** Completed (`0.122.0`)  
**Scope:**
- **Backend:**
  - `backend/app/schemas/persona.py`
  - `backend/app/engine/clerk/gossip.py`
  - `backend/app/engine/clerk/stage4_movement_gossip.py`
  - `backend/app/engine/telemetry.py`
- **Frontend:**
  - `frontend/src/types/persona.ts`
  - `frontend/src/components/world/codex/CodexDetailPane.tsx`
  - `frontend/src/components/world/CodexCharacterDetail.tsx`
  - `frontend/src/components/world/codexCharacter/CampaignCharacterStateTab.tsx`
  - `frontend/src/components/world/codexCharacter/personaKnowledgeHelpers.ts` (new)
  - `frontend/src/components/chat/contextHealthHelpers.ts`
  - `frontend/src/components/chat/ContextHealthModal.tsx`
  - `frontend/src/components/chat/ContextHealthZoneBar.tsx`
  - `frontend/src/components/inspector/AgentChangesModal.tsx`
  - `frontend/src/components/inspector/agentChanges/agentChangesShared.tsx`
  - `frontend/src/components/inspector/agentChanges/ClerkChangesModalView.tsx`
  - `frontend/src/components/inspector/agentChanges/CharacterChangesModalView.tsx`
  - `frontend/src/components/inspector/agentChanges/CharacterInventoryAndMemoryCards.tsx`
  - `frontend/src/styles/04f-agent-pills-and-telemetry.css`
  - `frontend/src/styles/15a-responsive-shell-and-mobile.css`
  - `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (sync reference copy if needed)

---

## 1. Problem Statement

Three related inspection and diagnostic UX issues reduce clarity and readability during live campaigns:

1. **"Knowledge of You" shows raw item IDs instead of item names:**
   - Backend disclosure detection (`phase1_pre/analysis.py`, `phase1_pre/disclosures_and_dice.py`, `clerk/gossip.py`, and `context/zone1_static.py`) checks the player's **live** `current_player_state` (`persona_turn_states` `equipped` + `inventory`), falling back to `persona_snapshot` only when no turn state exists.
   - Frontend rendering in `CampaignCharacterStateTab.tsx` (`Knowledge of You`) only searches the frozen campaign-start `personaSnapshot.equipped` / `personaSnapshot.inventory`. Furthermore, `CodexCharacterDetail.tsx` does not forward `personaTurnState` to `CampaignCharacterStateTab`, and `CodexDetailPane.tsx` omits `personaTurnState` on the global-search `<CodexCharacterDetail kind="character" />` path.
   - As a result, any secret item added mid-campaign (e.g., via `mutate_campaign_persona_item`, where inventory additions default to `is_secret=True`) or claimed from a prop renders its raw ID (`item_...` / `prop_...`), renamed items render stale campaign-start names, and items revealed and later removed/dropped/transferred lose their display name if not present on the baseline snapshot.

2. **Context Health omits kept turn/chunk counts when dropping context:**
   - `Phase4BudgetReport` already captures `total_zone3_turns_available`, `dropped_zone3_turns`, `total_zone2_chunks_available`, and `dropped_zone2_chunks`.
   - However, `_format_dropped_summary` in `backend/app/engine/telemetry.py` only emits `"N working-memory turns dropped"` and `"M episodic chunks dropped"`, giving no indication of how many turns or chunks remained in the prompt (e.g., dropping 2 of 16 turns vs. dropping 2 of 2 turns leaving `0 kept`).
   - Additionally, `ZoneBreakdownBar` (`ContextHealthZoneBar.tsx`) displays token counts only, without surfacing working-memory turn counts or episodic chunk counts when healthy or trimmed.

3. **Clerk & Character State Changes modals clip long category contents instead of scrolling:**
   - `ClerkChangesModalView.tsx` and `CharacterChangesModalView.tsx` render `.agent-modal-card` items inside `.modal-body` (`display: flex; flex-direction: column; overflow-y: auto`).
   - `.agent-modal-card` (`04f-agent-pills-and-telemetry.css`) specifies `overflow: hidden` without `flex-shrink: 0`. Under CSS Flexbox sizing rules, `overflow: hidden` reduces the flex item's automatic minimum height to `0`, causing Flexbox to crush category cards vertically and clip content whenever combined height exceeds the modal viewport (long turns or small screens) instead of scrolling `.modal-body`.
   - Both modals also hardcode inline `maxHeight: "90vh"`, overriding `07a-modals-forms-and-auth.css`'s mobile-safe `calc(var(--app-viewport-height, 100dvh) - 24px)`.
   - On small screens or dense turns with many category cards, users also benefit from collapsible category headers (expanded by default) rather than per-category nested scrollbars or drag-scrolling, which cause scroll trapping and break desktop text selection.

---

## 2. Goals & Non-Goals

### Goals
1. Resolve revealed player items in **Knowledge of You** to their accurate human-readable name (`Item: <Name>`) across live runtime items, renamed items, campaign-start items, and previously dropped mid-campaign items, while preserving existing category prefixes (`Item: `, `Lore: `, `Age: `) and Direct vs. Gossip provenance.
2. Surface `(X kept)` counts for dropped Zone 3 working-memory turns and dropped Zone 2 episodic chunks in Context Health callouts and pill tooltips (retroactively for persisted historical turns as well as newly generated turns), and display Zone 3 turn / Zone 2 chunk counts in `ZoneBreakdownBar`.
3. Fix the Flexbox shrink/clip layout bug in both `ClerkChangesModalView` and `CharacterChangesModalView` so `.modal-body` scrolls cleanly on all screen sizes, add word-wrapping guards against horizontal overflow, adopt mobile-safe viewport height sizing, and make category cards collapsible (expanded by default).

### Non-Goals
- **No SQLite DDL migrations:** All backend additions use existing JSON columns (`persona_knowledge_provenance_json`, `telemetry_json`) with optional backward-compatible fields.
- **No per-category inner scrollbars or JS mouse drag-to-scroll:** Single-sheet modal scrolling + collapsible cards are used instead to prevent nested scroll trapping and preserve text selection.
- **No change to disclosure detection rules or Phase 4 budget trimming logic:** Only display, provenance metadata enrichment, and modal layout are modified.

---

## 3. Functional Requirements

### 3.1 Knowledge of You — Live Item Resolution & Provenance Snapshot

1. **Optional `display_label` on `PersonaKnowledgeProvenance`:**
   - Add `display_label: str | None = Field(default=None, max_length=200)` to `PersonaKnowledgeProvenance` in `backend/app/schemas/persona.py` and `display_label?: string | null` to `PersonaKnowledgeProvenance` in `frontend/src/types/persona.ts`.
   - Existing `_dump_provenance_json` serializes via `model_dump()`, so no repository SQL or migration changes are required; legacy rows without `display_label` deserialize with `None`.
2. **Capture `display_label` at unlock time (`gossip.py` & `stage4_movement_gossip.py`):**
   - Extend `apply_turn_persona_state_and_gossip` in `backend/app/engine/clerk/gossip.py` with an optional keyword parameter `persona_snapshot: PersonaRecord | None = None` (and pass `persona_snapshot=ctx.persona_snapshot` from `stage4_movement_gossip.py`).
   - Build a per-turn label resolver over `current_player_state` (`equipped` + `inventory`, checked first) and `persona_snapshot` (`age`, `equipped` + `inventory`, `lore_entries`):
     - `"age"` -> `f"Age: {persona_snapshot.age}"` (when non-empty)
     - Item `id` -> `f"Item: {item.name}"`
     - Lore `id` -> `f"Lore: {lore.title}"`
   - When unlocking a key directly (`learned_from="player"`), store `display_label` on `PersonaKnowledgeProvenance` (when resolved).
   - When unlocking a key via verified gossip (`learned_from=ev.source_character_id`), resolve `display_label` from the live/snapshot lookup, or inherit the source character's `persona_knowledge_provenance[ev.trait_key]` `display_label` via a type-safe helper `_extract_provenance_display_label(entry: Any) -> str | None` that handles both plain SQLite-hydrated `dict` entries (`entry.get("display_label")`) and `PersonaKnowledgeProvenance` instances (`getattr(entry, "display_label", None)`).
3. **Wire `personaTurnState` through Codex Character Detail:**
   - Pass `personaTurnState={effectivePersonaTurnState}` to `<CodexCharacterDetail kind="character" />` in **both** render sites of `CodexDetailPane.tsx` (global search and `major_characters` section).
   - Forward `personaTurnState` from `CodexCharacterDetail.tsx` into `CampaignCharacterStateTab.tsx`.
4. **Deterministic Resolution Priority (`personaKnowledgeHelpers.ts`):**
   - Extract `resolvePersonaKnowledgeLabel({ key, personaSnapshot, personaTurnState, provenance })` into `frontend/src/components/world/codexCharacter/personaKnowledgeHelpers.ts` (keeping `CampaignCharacterStateTab.tsx` within its code-budget ceiling).
   - Resolution order:
     1. If `key === "age"` and `personaSnapshot?.age` -> `` `Age: ${personaSnapshot.age}` ``
     2. Live `personaTurnState` (`equipped` + `inventory`) item with `id === key` -> `` `Item: ${it.name}` `` (always overrides snapshot/provenance when renamed or added at runtime)
     3. Static `personaSnapshot` (`equipped` + `inventory`) item with `id === key` -> `` `Item: ${it.name}` ``
     4. Static `personaSnapshot.lore_entries` entry with `id === key` -> `` `Lore: ${lore.title}` ``
     5. `provenance?.display_label?.trim()` (if non-empty) -> persisted snapshot label (covers removed/dropped/transferred mid-campaign items)
     6. Fallback -> raw `key`.
   - Must handle `personaSnapshot === null` safely (steps 2, 5, and 6 still work without crashing).

### 3.2 Context Health — Kept Working Turns, Episodic Chunks & Zone Breakdown Counts

1. **Backend `_format_dropped_summary` (`backend/app/engine/telemetry.py`):**
   - For `report.dropped_zone3_turns > 0`:
     - Base segment: `f"{report.dropped_zone3_turns} working-memory {unit} dropped"`.
     - If `report.total_zone3_turns_available > 0 and report.total_zone3_turns_available >= report.dropped_zone3_turns`:
       compute `kept_z3 = report.total_zone3_turns_available - report.dropped_zone3_turns` and append `f" ({kept_z3} kept)"`.
   - For `report.dropped_zone2_chunks > 0`:
     - Base segment: `f"{report.dropped_zone2_chunks} episodic {unit} dropped"`.
     - If `report.total_zone2_chunks_available > 0 and report.total_zone2_chunks_available >= report.dropped_zone2_chunks`:
       compute `kept_z2 = report.total_zone2_chunks_available - report.dropped_zone2_chunks` and append `f" ({kept_z2} kept)"`.
   - `report.downgraded_zone2_chunks > 0` remains `f"{report.downgraded_zone2_chunks} episodic {unit} downgraded"` (downgraded chunks remain kept).
2. **Frontend Retroactive Formatter (`contextHealthHelpers.ts`, `ContextHealthModal.tsx`):**
   - Export `formatContextDroppedSummary(summary: PhaseTelemetrySummary | null | undefined): string | null` in `frontend/src/components/chat/contextHealthHelpers.ts`.
   - When `summary?.budget_report` is present and produces at least one reconstructed drop/downgrade segment (`dropped_zone3_turns > 0`, `dropped_zone2_chunks > 0`, or `downgraded_zone2_chunks > 0`), return the reconstructed string using the exact same rules above (guarding `(X kept)` with `total_available > 0 && total_available >= dropped`) so **historical persisted turns** immediately show `(X kept)` without migration. Otherwise (when `budget_report` is absent or yields zero segments), fall back to `summary?.dropped_summary ?? null`.
   - Use `formatContextDroppedSummary` in both:
     - `ContextHealthModal.tsx` (`Context Trimmed:` callout)
     - `buildContextHealthTooltip` in `contextHealthHelpers.ts`.
3. **Zone Breakdown Legend & Bar Counts (`ContextHealthZoneBar.tsx`):**
   - For `Zone 2 Episodic` when `report.total_zone2_chunks_available > 0 && report.total_zone2_chunks_available >= report.dropped_zone2_chunks`:
     - Compute `keptZ2 = report.total_zone2_chunks_available - report.dropped_zone2_chunks`.
     - If `report.dropped_zone2_chunks > 0`, show count suffix `(${keptZ2}/${report.total_zone2_chunks_available} ${unit})` where `unit` is `"chunk"` if `total_zone2_chunks_available === 1` else `"chunks"`.
     - Otherwise show `(${keptZ2} ${unit})` where `unit` is `"chunk"` if `keptZ2 === 1` else `"chunks"`.
   - For `Zone 3 Working Mem` when `report.total_zone3_turns_available > 0 && report.total_zone3_turns_available >= report.dropped_zone3_turns`:
     - Compute `keptZ3 = report.total_zone3_turns_available - report.dropped_zone3_turns`.
     - If `report.dropped_zone3_turns > 0`, show count suffix `(${keptZ3}/${report.total_zone3_turns_available} ${unit})` where `unit` is `"turn"` if `total_zone3_turns_available === 1` else `"turns"`.
     - Otherwise show `(${keptZ3} ${unit})` where `unit` is `"turn"` if `keptZ3 === 1` else `"turns"`.
   - Enrich `seg.label` with the count suffix so it updates both the segment `title` tooltip (when `tokens > 0`) and `.context-health-zone-item` legend label (even when `zone3_tokens === 0`, e.g., `Zone 3 Working Mem (0/8 turns): 0`).

### 3.3 Clerk & Character State Changes Modals — Flexbox Scroll Fix & Collapsible Cards

1. **Flexbox Scroll & Mobile Viewport Sizing (`04f-agent-pills-and-telemetry.css`, `15a-responsive-shell-and-mobile.css`, `ClerkChangesModalView.tsx`, `CharacterChangesModalView.tsx`):**
   - Add `.agent-changes-modal-panel` (`width: min(720px, 94vw);`, inheriting `.modal-panel`'s `max-height: min(88vh, calc(var(--app-viewport-height, 100dvh) - 24px)); display: flex; flex-direction: column; overflow: hidden;` from `07a-modals-forms-and-auth.css`), `.agent-changes-modal-panel > .modal-header { flex-shrink: 0; }`, and `.agent-changes-modal-body` (`flex: 1 1 auto; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 14px;`) in `frontend/src/styles/04f-agent-pills-and-telemetry.css`.
   - Add `.modal-panel.agent-changes-modal-panel` to the mobile full-screen modal rule in `frontend/src/styles/15a-responsive-shell-and-mobile.css` alongside `.modal-panel.context-health-modal`.
   - Remove inline `style={{ width: "min(720px, 94vw)", maxHeight: "90vh" }}` and inline `overflowY` overrides from both `ClerkChangesModalView.tsx` and `CharacterChangesModalView.tsx`, applying `.agent-changes-modal-panel` and `.agent-changes-modal-body` instead.
   - Update `.agent-modal-card` in `04f-agent-pills-and-telemetry.css` to include `flex-shrink: 0;` so Flexbox never crushes cards to `0px` height before `.modal-body` scrolls.
   - Update `.agent-modal-card-body` to include `min-width: 0; overflow-wrap: anywhere; word-break: break-word;` so long unbroken strings, flags, or notes wrap cleanly rather than clipping horizontally.
2. **Collapsible Category Cards (`AgentModalCard` in `agentChangesShared.tsx`):**
   - Export a shared `AgentModalCard` component in `frontend/src/components/inspector/agentChanges/agentChangesShared.tsx` with props `{ icon, title, headerMeta?: React.ReactNode, defaultOpen = true, bodyStyle?, children }`.
   - Maintain local `isOpen` state initialized to `defaultOpen` (`true` by default).
   - Render `.agent-modal-card-header` as an accessible `<button type="button" className="agent-modal-card-header agent-modal-card-toggle" aria-expanded={isOpen} onClick={...}>` containing a left title group (icon + title `<span>`) and a right-aligned cluster (`headerMeta` when provided + `<ChevronDown size={13} />` / `<ChevronRight size={13} />` indicator with `aria-hidden="true"`).
   - Style `.agent-modal-card-toggle` in `04f-agent-pills-and-telemetry.css` with explicit button resets (`width: 100%; border: 0; border-bottom: 1px solid var(--border-subtle); font-family: inherit; text-align: left; cursor: pointer; justify-content: space-between;`), collapsed border removal (`&[aria-expanded="false"] { border-bottom-color: transparent; }`), and an inset focus-visible ring (`outline: 2px solid var(--accent-cyan); outline-offset: -2px;`) so `.agent-modal-card { overflow: hidden }` never clips the focus outline.
   - Render `.agent-modal-card-body` only when `isOpen` is `true`.
   - Replace static `<div className="agent-modal-card">` blocks across `ClerkChangesModalView.tsx`, `CharacterChangesModalView.tsx` (preserving `Arc Objective` action + disruption badges via `headerMeta`), and `CharacterInventoryAndMemoryCards.tsx` with `<AgentModalCard>`.
   - Key the rendered view in `AgentChangesModal.tsx` by `key={`${target.turnId}:${target.agentKey}`}` so switching turns or agents resets collapsed state back to all-expanded.

---

## 4. Acceptance Criteria

1. Revealing a secret mid-campaign item (`item_...`), claimed prop, starting item, or renamed item shows `Item: <Current Name>` under an NPC's **Knowledge of You** in both Codex view modes (global search and `Major Characters`), and keeps the item's `display_label` if the item is later dropped or removed from inventory.
2. When `dropped_zone3_turns > 0` or `dropped_zone2_chunks > 0` (and `total_*_available >= dropped_*`), Context Health's `Context Trimmed:` banner and top-bar tooltip display `(X kept)` alongside the dropped count—including `0 kept` and historical turns—and `ZoneBreakdownBar` shows turn/chunk counts in its legend and tooltips.
3. Opening Clerk or Character state-change modals with long text or on narrow/short mobile viewports never clips category card contents; `.modal-body` scrolls smoothly from top to bottom, long unbroken tokens wrap, and every category card can be collapsed/expanded via its accessible header button.
