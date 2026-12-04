---
feature: modals-codex-and-stylesheets-decomposition
epic: codebase-modularization-and-budgets
github_issue: 12
target_version: 0.81.0
document_type: review
status: completed
last_updated: 2026-12-04
---

# Pre-Implementation Review — Complex Modals, Codex & Large Stylesheets Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#12](https://github.com/diegolima/CyberCantina/issues/12)

---

## Traps, Edge Cases & Planned Mitigations

### 1. `dependency-cruiser` Rules (`no-hooks-to-components`, `no-utils-local-upward`, `no-circular`) & Type Deduplication (`appShell.ts`)
- **Trap:** `frontend/.dependency-cruiser.cjs` forbids `src/hooks/` from importing `src/components/` (`no-hooks-to-components`), forbids `src/utils/` from importing `src/components/` or `src/api/` (`no-utils-local-upward`), and treats runtime cycles between components/helpers as errors (`no-circular`, excluding `dependencyTypesNot: ["type-only"]`). Putting modal state hooks in `src/hooks/` or helpers in `src/utils/`, or using runtime `import { ActiveAgentModalTarget }` instead of `import type { ... }`, will fail `npm --prefix frontend run arch:check`. Additionally, `frontend/src/types/appShell.ts` already defines `WorldTab` and `CodexFocusRequest`; duplicating those unions locally risks type drift.
- **Mitigation:**
  - Place every modal hook and helper inside its component domain folder (`src/components/newCampaign/`, `src/components/world/codex/`, `src/components/world/inspector/`, `src/components/story/branchGraph/`, `src/components/providers/wizard/`, `src/components/party/`, `src/components/inspector/agentChanges/`).
  - Re-export `CodexFocusRequest` (`WorldCodexTab.tsx`) and `WorldTab` (`WorldInspectorModal.tsx`) from `../../types/appShell`, and use strictly bottom-up imports (`helpers/actions` -> `hooks` -> `leaf subcomponents` -> `shell`), using `import type` for shared TypeScript interfaces/type aliases (`ActiveAgentModalTarget`, `CodexFocusRequest`, `WorldTab`, `CampaignWizardStep`, `BranchGraphCanvasProps`).
  - Run `npm --prefix frontend run arch:check` at the end of every stage (Stages 1–9).

### 2. Over-800 LOC Hook & Section Split Traps Inside Large Modals
- **Trap:** Both UI sections AND hook/logic sections in the 7 monoliths exceed `800 LOC` if extracted into single files:
  - `WorldCodexTab.tsx` logic before JSX (`L1–1037` + `render*` helpers `L1038–1602`) puts `L1–1037` alone at `1,037 LOC`, exceeding `800 LOC` for a single `useWorldCodexState.ts`.
  - `WorldInspectorModal.tsx` logic before JSX (`L1–952`) is `952 LOC` (`handleSave` alone is `255 LOC`), exceeding `800 LOC` for a single `useWorldInspectorState.ts`.
  - `ModelConfigWizardModal.tsx` logic before JSX (`L1–1541`) has `L84–433` + `L1033–1541` (`859 LOC`) outside connection tests, exceeding `800 LOC` for a two-way split.
  - `NewCampaignModal.tsx` Step 3 (`L1258–2068`) is `~810 LOC` on its own.
  - `BranchGraphCanvas.tsx` SVG stage (`L762–1675`) is `~913 LOC`, with turned/episode nodes (`L1006–1675`) alone at `~670 LOC`.
  - `AgentChangesModal.tsx` Character Agent view (`L742–1502`) is `~760 LOC`, cleanly separable at `L1184` into top affect/stance/objective cards (`L742–1183`) and relationship/inventory/memory/arbitration cards (`L1184–1502`).
- **Mitigation:**
  - Split `WorldCodexTab` logic into `useWorldCodexData.ts` (derived memos) + `useWorldCodexState.ts` (state/effects/handlers).
  - Split `WorldInspectorModal` logic into `worldInspectorActions.ts` (save/reimagine/export/media helpers) + `useWorldInspectorState.ts` (drafts/validation/handlers).
  - Split `ModelConfigWizardModal` logic into `wizardConnectionActions.ts` + `wizardApplyActions.ts` + `useModelConfigWizard.ts`.
  - Split `NewCampaignModal` Step 3 into `NewCampaignPartiesStep.tsx` (Sections A & C + party list) and `NewCampaignNpcPartyBuilder.tsx` (Section B party & routine builder).
  - Split `BranchGraphCanvas` SVG rendering into `BranchGraphSvgStage.tsx` (`L762–1005`) and `BranchGraphTurnNodes.tsx` (`L1006–1675`, optionally extracting `BranchGraphEpisodeNodes.tsx` if approaching `650–800 LOC`).
  - Split `AgentChangesModal` Character view at `L1184` into `CharacterChangesModalView.tsx` (`L742–1183`) and `CharacterInventoryAndMemoryCards.tsx` (`L1184–1502`).
  - Enforce `scripts/check_code_budgets.py --check` at every stage.

### 3. CSS Cascade Order, `@media` / `@keyframes` Boundaries & `css:audit`
- **Trap:** `frontend/src/styles.css` defines strict cascade order across partials, while `frontend/scripts/audit-css.mjs` fails on broken `@import` paths, `!important`, undefined `@keyframes`, unguarded undefined `var(--*)`, or orphan CSS classes. Splitting `05-composer-and-slash.css` inside `.gm-source-chip--interactive` (`L1678`) or inside any `@media (...) { ... }` block causes PostCSS parse errors or unintended cascade shifts, and leaving old `.css` files in `styles/` triggers `check_code_budgets.py` failures.
- **Mitigation:**
  - Split every one of the 9 oversized `.css` files strictly at verified top-level (`depth = 0`) section boundaries (`04`: `L904`, `L1818`; `05`: `L1072`, `L1967`; `06`: `L874`; `07`: `L623`; `09`: `L1085`, `L1528`; `11`: `L566`; `12`: `L749`; `13`: `L978`; `14`: `L902`).
  - Update `frontend/src/styles.css` in sequential order (`04a` -> `04b` -> `04c`, ..., keeping `15-responsive.css` strictly LAST) and atomically `git rm` all 9 legacy monolithic `.css` files in Stage 8.
  - Check via `npm --prefix frontend run css:audit` and verify rule/class counts (`rules=2620`, `!important=0`, `0` orphan classes, `0` undefined `@keyframes`/vars).

### 4. World Codex Canon-vs-Reference Isolation & Modal Stacking Invariants (`frontend/AGENTS.md` §6)
- **Trap:** Splitting `WorldCodexTab` and `WorldInspectorModal` risks breaking structural DOM/layout contracts tested in `worldCodex.test.tsx` and `codexGameMechanics.test.tsx`:
  - `Game Mechanics` shelf must render below the 3×2 `.codex-hub-grid`, with `.codex-pill-divider` separating world categories from `Game Mechanics` in the left rail, and `Game Mechanics (N)` partitioned below in-world results in Global Search (`mechanicsHelpers.ts`).
  - `WorldInspectorModal` is keyed in `App.tsx` by `${campaign.id}:${campaignWorldSheetTab}`; internal help navigation MUST go through `handleOpenInternalMechanicsHelp` (updating internal `activeTab` + `codexFocusRequest` + `← Return to ...`) without changing `campaignWorldSheetTab` (which would remount the modal and discard unsaved drafts).
  - `WorldInspectorModal` keeps Base/Map/Settings panels mounted (`display: flex/none`) to preserve unsaved form/canvas state across tab switches.
- **Mitigation:**
  - Preserve `display: activeTab === ... ? "flex" : "none"` semantics and internal `handleOpenInternalMechanicsHelp` callback flow inside `useWorldInspectorState.ts`.
  - Preserve `.codex-hub-grid`, `.codex-pill-divider`, `Game Mechanics (N)` partitioning, and `TagChipsInput` usage verbatim across `CodexHubView.tsx`, `CodexMasterPane.tsx`, and `CodexDetailPane.tsx`.

### 5. SVG Overlays, Controlled Tag Inputs & Model Card Extension Trays
- **Trap:** `BranchGraphCanvas` renders its HTML Node Detail & Action Bar outside `<svg>` (never inside SVG `<foreignObject>` under pan/zoom `<g transform>`), `ModelConfigWizardModal` relies on exact CSS class hooks in `09-providers-and-models.css` -> `09c-model-config-wizard.css`, and world/codex forms rely on `TagChipsInput`. Moving markup across extracted subcomponents could accidentally relocate screen-space overlays inside `<svg>` or break class names.
- **Mitigation:**
  - Keep `BranchGraphOverlays.tsx` mounted as a sibling of `<svg>` inside `.branch-graph-canvas-wrap` and assert it in SSR/unit checks.
  - Keep all existing CSS class names verbatim across all 7 component decompositions.

### 6. Node-Only Vitest Environment Compatibility & Existing `newCampaignHelpers.ts` Reuse
- **Trap:** Vitest runs in Node without `jsdom` or `@testing-library/react`. Importing `window`/`document` at module evaluation time in newly extracted pure helpers (`newCampaignInitializers.ts`, `branchGraphTextHelpers.ts`, `wizardApplyActions.ts`) throws `ReferenceError` during tests. Separately, `frontend/src/components/newCampaignHelpers.ts` (`355 LOC`) already holds campaign draft/party reconciliation helpers (`sanitizeDraftRoutine`, `reconcileStateOnWorldChange`, etc.); recreating them in a second helper file duplicates domain logic.
- **Mitigation:**
  - Keep `newCampaignHelpers.ts` untouched as the single source of truth for draft/party reconciliation and extract only `NewCampaignModal`-owned initializers/prefix helpers into `newCampaign/newCampaignInitializers.ts`.
  - Keep pure helper modules strictly DOM-free; guard any unavoidable DOM API calls inside event callbacks / `useEffect` inside `use*.ts` hooks.
  - Verify extracted helpers directly with Node unit assertions (`newCampaignInitializers`, `branchGraphTextHelpers`, `computeWizardReviewSummary`) plus `ReactDOMServer.renderToStaticMarkup` renders in existing suites and `modalsCodexAndStylesDecomposition.test.tsx`.

### 7. Backward-Compatible Shell Paths & Public Exports
- **Trap:** Over 45 component and test files import directly from the 7 original `.tsx` paths (`NewCampaignModal`, `WorldCodexTab`, `WorldInspectorModal`, `BranchGraphCanvas`, `ModelConfigWizardModal`, `PartyManagementModal`, `AgentChangesModal`), including helper functions (`resolveInitialWorldId`, `resolveInitialPersonaId`, `resolveInitialCharacterIds`, `resolveDefaultNarrativeVoice`) and exported types (`CampaignWizardStep`, `NewCampaignModalProps`, `CodexFocusRequest`, `WorldTab`, `BranchGraphCanvasProps`, `ModelConfigWizardModalProps`, `PartyManagementModalProps`, `ActiveAgentModalTarget`, `AgentChangesModalProps`).
- **Mitigation:**
  - Keep all 7 original `.tsx` files in place as thin shell components and re-export every public symbol and type identically from each original path.
  - Assert every expected export in `modalsCodexAndStylesDecomposition.test.tsx`.
