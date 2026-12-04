---
feature: modals-codex-and-stylesheets-decomposition
epic: codebase-modularization-and-budgets
github_issue: 12
target_version: 0.81.0
document_type: frd
status: completed
last_updated: 2026-12-04
---

# Feature Requirements Document (FRD)
## Complex Modals, Codex & Large Stylesheets Decomposition

**Status:** Completed (`v0.81.0`)  
**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#12](https://github.com/diegolima/CyberCantina/issues/12)  
**Depends On:** Feature #1 ([`0.74.0-code-budgets-and-sqlite-migrations`](../0.74.0-code-budgets-and-sqlite-migrations/FRD.md))

---

## 1. Problem Statement

Sixteen frontend UI and stylesheet modules tracked in `scripts/code_budget_baseline.json` exceed the `<= 800 LOC` `.ts`/`.tsx` file budget or `<= 1,200 LOC` `.css` partial budget (`14,265` combined TSX LOC + `15,160` combined CSS LOC = `29,425` LOC):

### Target `.tsx` Files (`> 800 LOC`, 7 files)
1. **`frontend/src/components/NewCampaignModal.tsx` (`2,543 LOC`):** Combines 4-step wizard state, world/persona/character resolution helpers, campaign launch validation, Steps 1–2 forms, Step 3 party/NPC/solo assignment & routine builder, Step 4 preview, and modal footer chrome.
2. **`frontend/src/components/world/WorldCodexTab.tsx` (`2,419 LOC`):** Combines master-detail navigation state, keyboard handlers, Hub View + 3×2 grid + Game Mechanics shelf, left nav pills + scoped filter + Locations/Mechanics tree renderers + Global Search results, mobile topics sheet, and right detail pane dispatch.
3. **`frontend/src/components/world/WorldInspectorModal.tsx` (`2,219 LOC`):** Combines base/map/codex/settings/unsupported draft state, internal mechanics help navigation (`handleOpenInternalMechanicsHelp`), media/reimagine/export handlers, Base + Map tabs, Settings + Rules tab, Export World modal, and Re-imagine Map modal.
4. **`frontend/src/components/story/BranchGraphCanvas.tsx` (`1,987 LOC`):** Combines canvas text wrapping/truncation helpers, wheel/pointer pan/zoom state, episode collapse toggles, SVG viewport/hulls/edges, SVG turn nodes + bookmark indicators, screen-space pan/zoom toolbar, and screen-space HTML node detail/action bar.
5. **`frontend/src/components/providers/wizard/ModelConfigWizardModal.tsx` (`1,957 LOC`):** Combines local/cloud connection verification & model probing logic, multi-step wizard state/navigation, preset application, WebGPU preload, and 5-step modal frame rendering alongside existing `Wizard{Hosting,Connect,Models,Review}Step.tsx`.
6. **`frontend/src/components/party/PartyManagementModal.tsx` (`1,638 LOC`):** Combines party/relocation/plan state and handlers with Section 1 (Player's Party), Section 2 (NPC-Only Parties + create-group builder), and Section 3 (Collapsible Solo Character Quick Relocate).
7. **`frontend/src/components/inspector/AgentChangesModal.tsx` (`1,502 LOC`):** Combines shared physical transition formatters, the complete World/Clerk mutation modal view, and the complete Character Agent delta modal view (affective CARE deltas, physical stance, arc objectives, relational stance/events, 4-bucket inventory transitions, spatial movement, extracted/compacted memories, and arbitration rulings).

### Target `.css` Partials (`> 1,200 LOC`, 9 files)
1. `frontend/src/styles/04-chat-and-turns.css` (`2,712 LOC`)
2. `frontend/src/styles/09-providers-and-models.css` (`2,515 LOC`)
3. `frontend/src/styles/05-composer-and-slash.css` (`2,374 LOC`)
4. `frontend/src/styles/13-parties-and-map-search.css` (`1,614 LOC`)
5. `frontend/src/styles/06-inspector-and-lore.css` (`1,538 LOC`)
6. `frontend/src/styles/12-world-codex.css` (`1,448 LOC`)
7. `frontend/src/styles/14-story-and-bookmarks.css` (`1,412 LOC`)
8. `frontend/src/styles/07-modals-and-forms.css` (`1,282 LOC`)
9. `frontend/src/styles/11-prompts-and-admin.css` (`1,265 LOC`)

---

## 2. Goals & Non-Goals

### Goals
1. **Decompose all 7 oversized `.tsx` components** into domain hooks, pure helpers, and focused subcomponents (`<= 800 LOC` per file, targeting `<= 650 LOC`) behind thin shell components that preserve every existing file path and public export (`NewCampaignModal.tsx`, `WorldCodexTab.tsx`, `WorldInspectorModal.tsx`, `BranchGraphCanvas.tsx`, `ModelConfigWizardModal.tsx`, `PartyManagementModal.tsx`, `AgentChangesModal.tsx`).
2. **Split all 9 oversized `.css` partials** into **21** ordered numbered domain partials (`<= 1,200 LOC` per file, targeting `<= 1,000 LOC`) imported in exact sequential cascade order inside `frontend/src/styles.css` with `15-responsive.css` remaining strictly last.
3. **Preserve strict module boundaries** under `frontend/.dependency-cruiser.cjs` (`arch:check`), CSS integrity under `frontend/scripts/audit-css.mjs` (`css:audit`), and Node-only Vitest testability.
4. **Baseline Removal, Tests & Architecture Sync:** Add decomposition unit/SSR/manifest tests in `frontend/src/components/__tests__/modalsCodexAndStylesDecomposition.test.tsx`, run `scripts/check_code_budgets.py --ratchet` to drop all **16** targets from `scripts/code_budget_baseline.json` (`65` -> `49` files), regenerate `docs/architecture/`, and pass all frontend + backend verification gates.

### Non-Goals
- Changing any UX behavior, visual styling, CSS specificity/cascade order, REST/SSE APIs, or component prop contracts.
- Rewriting caller imports across `AppModals.tsx`, `CampaignModalsHost.tsx`, `StoryModal.tsx`, `ProvidersManager.tsx`, `TurnCard.tsx`, `TurnFooterBar.tsx`, `ChatTurnFeed.tsx`, `useChatStageEffects.ts`, or existing test suites.
- Modifying unrelated grandfathered files (`WizardConnectStep.tsx`, `CodexCharacterDetail.tsx`, `codexHelpers.ts`, `branchGraphLayout.ts`, `MovementPlanEditor.tsx`, `StoryChaptersTab.tsx`, `NewCampaignModal`'s existing `newCampaignHelpers.ts`, etc.) unless required to keep new splits under `800 LOC` without duplicating code, or loosening `frontend/.dependency-cruiser.cjs` / `frontend/scripts/audit-css.mjs`.
- Editing `docs/epics/codebase-modularization-and-budgets.md` before merge time or editing `../cybercantina-wiki` (pure internal frontend modularization).

---

## 3. Functional Requirements

### FR-1: `NewCampaignModal.tsx` (`2,543 LOC`) -> `frontend/src/components/newCampaign/` + Shell (`<= 400 LOC`)
Every new/modified `.ts`/`.tsx` file `<= 800 LOC`:
1. `frontend/src/components/newCampaign/newCampaignInitializers.ts` (~110 LOC): Pure DOM-free `NewCampaignModal` initializer/prefix helpers (`clampRoutineSpeed`, `getRandomPrefix`, `resolveInitialWorldId`, `resolveInitialPersonaId`, `resolveInitialCharacterIds`, `resolveDefaultNarrativeVoice`) + `CampaignWizardStep` type (while reusing existing `DraftStartingRoutine`, `DraftStartingNpcParty`, `sanitizeDraftRoutine`, `reconcileStateOnWorldChange`, `reconcileStateOnCharDeselect`, `sanitizeDraftNpcParties`, `toStartingNpcPartyPayload`, `toCharacterRoutinesPayload`, and `createDraftNpcPartyId` from untouched `frontend/src/components/newCampaignHelpers.ts`).
2. `frontend/src/components/newCampaign/useNewCampaignState.ts`: Domain hook managing Steps 1–4 wizard state, world/character/party/routine selection state (consuming `../newCampaignHelpers`), `handleWorldChange`, `handleToggleChar`, `handleSaveNpcParty`, `handleRemoveNpcParty`, and `handleSubmit`.
3. `frontend/src/components/newCampaign/NewCampaignSetupSteps.tsx`: Steps 1 (World, Persona, Campaign Name) and 2 (Character Selection) presentation components.
4. `frontend/src/components/newCampaign/NewCampaignPartiesStep.tsx`: Step 3 wrapper rendering Section A (Your Party), Section C (Solo Characters), and saved Section B party summary cards.
5. `frontend/src/components/newCampaign/NewCampaignNpcPartyBuilder.tsx`: Step 3 Section B NPC Party & routine builder subcomponent (split out from Step 3 so Step 3's ~810 LOC cannot exceed `800 LOC`).
6. `frontend/src/components/newCampaign/NewCampaignReviewStep.tsx`: Step 4 Focus & Preview component.
7. `frontend/src/components/NewCampaignModal.tsx` (`<= 400 LOC`): Thin shell wiring `useNewCampaignState` to modal chrome, preparing overlay, step pills, active step view, and footer navigation, while re-exporting all 7 existing public exports (`NewCampaignModal`, `CampaignWizardStep`, `NewCampaignModalProps`, `resolveInitialWorldId`, `resolveInitialPersonaId`, `resolveInitialCharacterIds`, `resolveDefaultNarrativeVoice`).

### FR-2: `WorldCodexTab.tsx` (`2,419 LOC`) -> `frontend/src/components/world/codex/` + Shell (`<= 350 LOC`)
Every new/modified `.ts`/`.tsx` file `<= 800 LOC`:
1. `frontend/src/components/world/codex/useWorldCodexData.ts` (~380 LOC): Derived memos & projections (`invalidCountsBySection`, `effectivePersonaTurnState`, `hubSectionData`, `globalSearchHits`, `globalMechanicsHits`, `editableLoreItems`, `locationTree`, `effectiveExpandedContainerIds`, `visibleLocationFlat`, `majorCharacterItems`, `mechanicsTree`, `effectiveExpandedMechanicsSubcats`, `visibleMechanicsFlat`, `visibleRowKeys`, `resolvedCharacterNameMap`, `activeMechanicsArticle`).
2. `frontend/src/components/world/codex/useWorldCodexState.ts` (~420 LOC): Domain hook managing section selection, search query, expanded trees, mechanics return target (`handleOpenMechanicsTopic`, `handleReturnFromMechanics`), keyboard navigation (`handleSearchInputKeyDown`, `handleListKeyDown`), and lore CRUD/jump actions (split from `useWorldCodexData.ts` so `L1–1037` [`1,037 LOC`] never exceeds `800 LOC`).
3. `frontend/src/components/world/codex/CodexHubView.tsx`: Hub view rendering the Global Quick Search input, the 3×2 `.codex-hub-grid`, and the full-width `Game Mechanics` shelf strictly below the hub grid.
4. `frontend/src/components/world/codex/CodexMasterPane.tsx`: Left navigation pane + `.codex-pill-divider` before the `Game Mechanics` pill, scoped filter input, `renderLocationTreeNode`, `renderMechanicsTreeContent`, Global Search result list with `Game Mechanics (N)` divider strictly below in-world results, and mobile topics bottom sheet.
5. `frontend/src/components/world/codex/CodexDetailPane.tsx`: Right pane dispatcher rendering `CodexLoreEditor`, `CodexLocationDetail`, `CodexCharacterDetail`, or `MechanicsArticleView` while preserving lore edit/delete/duplicate affordances.
6. `frontend/src/components/world/WorldCodexTab.tsx` (`<= 350 LOC`): Thin shell composing `useWorldCodexState`, `CodexHubView`, `CodexMasterPane`, and `CodexDetailPane`, re-exporting `export type { CodexFocusRequest } from "../../types/appShell"` alongside `WorldCodexTab` (subcomponents import `CodexFocusRequest` via `import type` from `../../../types/appShell`).

### FR-3: `WorldInspectorModal.tsx` (`2,219 LOC`) -> `frontend/src/components/world/inspector/` + Shell (`<= 450 LOC`)
Every new/modified `.ts`/`.tsx` file `<= 800 LOC`:
1. `frontend/src/components/world/inspector/worldInspectorActions.ts` (~350 LOC): Extracted save/reimagine/export/media-mutation action helpers (`executeWorldSave`, `executeWorldReimagine`, `executeWorldExport`, `reconcileWorldMediaMutation`).
2. `frontend/src/components/world/inspector/useWorldInspectorState.ts` (~520 LOC): Domain hook managing base/settings/unsupported drafts, dirty tracking, validation memos (`reachabilityReport`, `containerValidationErrors`), `syncStateFromSavedWorld`, internal `handleOpenInternalMechanicsHelp` (switching tabs internally with `← Return to ...` without remounting `WorldInspectorModal`), unsupported-field staging/migration, and thin action handlers delegating to `worldInspectorActions.ts` (split so `L1–952` [`952 LOC`] stays well below `800 LOC`).
3. `frontend/src/components/world/inspector/WorldInspectorBaseAndMapTabs.tsx`: Base tab form (`display: flex/none`) and Map tab wrapper (`SpatialTopologyView` + `MagicWandButton`/Re-imagine CTA).
4. `frontend/src/components/world/inspector/WorldInspectorSettingsTab.tsx`: World Settings tab (GM Mode toggle + `MechanicsHelpButton`, global rules, narrative defaults, unsupported tab integration).
5. `frontend/src/components/world/inspector/WorldInspectorSubModals.tsx`: Export World (`.zcc`) options modal and Re-imagine Spatial Map with AI modal.
6. `frontend/src/components/world/WorldInspectorModal.tsx` (`<= 450 LOC`): Thin modal shell rendering tab strip (`base`, `media`, `map`, `codex`, `settings`, `unsupported`), active tab views (`WorldMediaTab`, `WorldCodexTab`, extracted tab components), save/footer chrome, and `WorldInspectorSubModals`, re-exporting `export type { WorldTab } from "../../types/appShell"` alongside `WorldInspectorModal` (subcomponents import `WorldTab` via `import type` from `../../../types/appShell`).

### FR-4: `BranchGraphCanvas.tsx` (`1,987 LOC`) -> `frontend/src/components/story/branchGraph/` + Shell (`<= 350 LOC`)
Every new/modified `.ts`/`.tsx` file `<= 800 LOC`:
1. `frontend/src/components/story/branchGraph/branchGraphTextHelpers.ts`: Pure helpers `clampLines`, `truncateInline`, `formatEpisodeRange` (zero DOM dependencies).
2. `frontend/src/components/story/branchGraph/useBranchGraphViewport.ts`: Domain hook managing viewport transform, `handleFitGraph`, `handleCenterOnActive`, `handleToggleAllEpisodes`, wheel/pointer pan-zoom handlers, and switch/branch-from triggers.
3. `frontend/src/components/story/branchGraph/BranchGraphSvgStage.tsx` (~300 LOC; `L762–1005`): Pan/zoom `<svg>` container, SVG `<defs>`, expanded episode group frames & collapse pills, directed edges, and viewport `<g>`.
4. `frontend/src/components/story/branchGraph/BranchGraphTurnNodes.tsx` (~670 LOC; `L1006–1675`, or further split into `BranchGraphEpisodeNodes.tsx` + `BranchGraphTurnNodes.tsx` if needed to target `<= 650 LOC`): Collapsed summarized episode pseudo-nodes + inline summary switcher + expand pill, and single turn node cards with bookmark indicators & swipe pills.
5. `frontend/src/components/story/branchGraph/BranchGraphOverlays.tsx`: Screen-space header & pan/zoom toolbar and screen-space HTML Node Detail & Action Bar rendered strictly outside `<svg>`.
6. `frontend/src/components/story/BranchGraphCanvas.tsx` (`<= 350 LOC`): Thin canvas shell composing `useBranchGraphViewport`, `BranchGraphOverlays`, `BranchGraphSvgStage`, and `BranchGraphTurnNodes`, preserving `BranchGraphCanvas` and `BranchGraphCanvasProps`.

### FR-5: `ModelConfigWizardModal.tsx` (`1,957 LOC`) -> Sibling Modules in `frontend/src/components/providers/wizard/` + Shell (`<= 480 LOC`)
Every new/modified `.ts`/`.tsx` file `<= 800 LOC` (without modifying grandfathered `WizardConnectStep.tsx`):
1. `frontend/src/components/providers/wizard/wizardConnectionActions.ts` (~580 LOC): Extracted async connection verification, provider recheck, local/cloud discovery, model initialization, and model-list refresh actions (`recheckExistingLocal`, `recheckExistingCloud`, `testLocalConnection`, `testCloudConnection`, `recheckLocalModels`, `initializeModelsForSelection`).
2. `frontend/src/components/providers/wizard/wizardApplyActions.ts` (~340 LOC): Extracted provider persistence & summary helpers (`ensurePersistedProvider`, `applyWizardConfiguration`, `preloadWebGpuModel`, and pure DOM-free `computeWizardReviewSummary` computing actor/clerk sources, `recommendedDispatch`, `budgetProfile`, `routingEnabled`, and `actorContextCapLabel`).
3. `frontend/src/components/providers/wizard/useModelConfigWizard.ts` (~520 LOC): Domain hook managing step state (`hosting` / `connect_local` / `connect_cloud` / `models` / `review` / `done`), daemon/placement/Ollama/assistant mode selection, `canAdvanceCurrentStep`, `handleNext`, `handleBack`, and thin dispatch wrappers to `wizardConnectionActions.ts` and `wizardApplyActions.ts` (keeping `L84–433` + `L1033–1541` [`859 LOC`] split below `800 LOC`).
4. `frontend/src/components/providers/wizard/ModelConfigWizardModal.tsx` (`<= 480 LOC`): Thin wizard shell wiring `useModelConfigWizard` with `WizardHostingStep`, `WizardConnectStep`, `WizardModelsStep`, `WizardReviewStep`, stepper chrome, and footer navigation, preserving `ModelConfigWizardModal` and `ModelConfigWizardModalProps`.

### FR-6: `PartyManagementModal.tsx` (`1,638 LOC`) -> Sibling Modules in `frontend/src/components/party/` + Shell (`<= 350 LOC`)
Every new/modified `.ts`/`.tsx` file `<= 800 LOC` (without modifying grandfathered `MovementPlanEditor.tsx`):
1. `frontend/src/components/party/usePartyManagementState.ts`: Domain hook & `renderPlanSummary` helper managing builder state, `handleSuggestBuilderPlan`, `handleRelocateChar`, `handleDisbandNpcGroup`, and `handleCreateNpcGroupSubmit`.
2. `frontend/src/components/party/PlayerPartySection.tsx`: Section 1 (Player's Party card, follow/sync controls, active/paused route state).
3. `frontend/src/components/party/NpcPartiesSection.tsx`: Section 2 (NPC-Only Parties list, disband, movement plan editing via `MovementPlanEditor`, and New NPC Party builder).
4. `frontend/src/components/party/SoloCharactersSection.tsx`: Section 3 (Collapsible Solo Character Quick Relocate section).
5. `frontend/src/components/party/PartyManagementModal.tsx` (`<= 350 LOC`): Thin modal shell composing `usePartyManagementState` and the three sections, preserving `PartyManagementModal` and `PartyManagementModalProps`.

### FR-7: `AgentChangesModal.tsx` (`1,502 LOC`) -> `frontend/src/components/inspector/agentChanges/` + Shell (`<= 180 LOC`)
Every new/modified `.ts`/`.tsx` file `<= 800 LOC`:
1. `frontend/src/components/inspector/agentChanges/agentChangesShared.tsx`: `renderPhysicalTransitionContent` and shared formatting helpers.
2. `frontend/src/components/inspector/agentChanges/ClerkChangesModalView.tsx`: World/Clerk mutation modal view (header, location transitions, spatial graph mutations, revealed lore/edges/props, world clock & scene flags).
3. `frontend/src/components/inspector/agentChanges/CharacterChangesModalView.tsx` (~442 LOC; `L742–1183`): Character Agent modal view (header, status banner, CARE affect & emotion, physical stance & context, multi-scene arc objective transitions, immediate want/goal, composing `CharacterInventoryAndMemoryCards`).
4. `frontend/src/components/inspector/agentChanges/CharacterInventoryAndMemoryCards.tsx` (~319 LOC; `L1184–1502`): Relationship stance & CARE relational events, 4-bucket inventory transitions, spatial movement, extracted/compacted memories, and arbitration rulings.
5. `frontend/src/components/inspector/AgentChangesModal.tsx` (`<= 180 LOC`): Thin dispatcher shell routing `"clerk"` vs `"character"` targets to `ClerkChangesModalView` / `CharacterChangesModalView` and re-exporting `AgentChangesModal`, `ActiveAgentModalTarget`, and `AgentChangesModalProps`.

### FR-8: Split 9 Oversized CSS Partials (`> 1,200 LOC`) -> 21 Ordered Partials (`<= 1,200 LOC`)
Split every oversized CSS partial cleanly at verified top-level (`depth = 0`, outside comments) section boundaries (never bisecting a `@media` block or rule), remove the 9 original files via `git rm`, and update `frontend/src/styles.css` in exact sequential cascade order keeping `15-responsive.css` strictly last:

| Legacy Partial (`git rm`) | Verified Split Lines | Replacement Partials (in exact `@import` order, each `<= 1,200 LOC`) |
|---|---|---|
| `04-chat-and-turns.css` (`2,712 LOC`) | `L904`, `L1818` | `04a-chat-stage-and-arrival.css` (`903`), `04b-choices-cognition-and-dice.css` (`914`), `04c-whispers-telemetry-and-routing.css` (`895`) |
| `05-composer-and-slash.css` (`2,374 LOC`) | `L1072`, `L1967` | `05a-composer-mentions-and-slash.css` (`1,071`), `05b-gm-talk-drawer.css` (`895`), `05c-gm-proposals-and-routing.css` (`408`) |
| `06-inspector-and-lore.css` (`1,538 LOC`) | `L874` | `06a-inspector-panel-and-lore.css` (`873`), `06b-map-links-stance-and-schedule.css` (`665`) |
| `07-modals-and-forms.css` (`1,282 LOC`) | `L623` | `07a-modals-forms-and-auth.css` (`622`), `07b-guards-seed-and-add-character.css` (`660`) |
| `09-providers-and-models.css` (`2,515 LOC`) | `L1085`, `L1528` | `09a-providers-and-model-deck.css` (`1,084`), `09b-situational-routing.css` (`443`), `09c-model-config-wizard.css` (`988`) |
| `11-prompts-and-admin.css` (`1,265 LOC`) | `L566` | `11a-prompt-presets.css` (`565`), `11b-admin-messages.css` (`700`) |
| `12-world-codex.css` (`1,448 LOC`) | `L749` | `12a-world-codex-browser.css` (`748`), `12b-codex-character-and-mechanics.css` (`700`) |
| `13-parties-and-map-search.css` (`1,614 LOC`) | `L978` | `13a-parties-and-map-controls.css` (`977`), `13b-spatial-consistency-and-routines.css` (`637`) |
| `14-story-and-bookmarks.css` (`1,412 LOC`) | `L902` | `14a-branch-graph-and-bookmarks.css` (`901`), `14b-campaign-chapters.css` (`511`) |

Every rule, selector, custom property, `@keyframes`, and `@media` query must remain cascade-equivalent (`rules=2620`, `!important=0`, `0` undefined `@keyframes`, `0` unguarded undefined vars, `0` orphan classes under `npm --prefix frontend run css:audit`).

### FR-9: Decomposition Tests, Baseline Ratchet & Architecture Docs
1. Add `frontend/src/components/__tests__/modalsCodexAndStylesDecomposition.test.tsx` (Node-only Vitest) verifying:
   - Export parity & runtime availability across all 7 decomposed modal modules (`NewCampaignModal` initializers/types/component, `WorldCodexTab`, `WorldInspectorModal`, `BranchGraphCanvas`, `ModelConfigWizardModal`, `PartyManagementModal`, `AgentChangesModal` & `ActiveAgentModalTarget`).
   - Pure helper unit coverage for `newCampaignInitializers`, `branchGraphTextHelpers`, and `computeWizardReviewSummary` in `wizardApplyActions` (e.g., `resolveInitialWorldId`, `resolveDefaultNarrativeVoice`, `clampLines`, `truncateInline`, `formatEpisodeRange`, `computeWizardReviewSummary`).
   - `ReactDOMServer.renderToStaticMarkup` smoke renders for decomposed components (including `AgentChangesModal`, `BranchGraphCanvas` confirming HTML node detail/action bar overlay sits outside `<svg>`, `PartyManagementModal`, `WorldCodexTab` Hub/Mechanics isolation, and `NewCampaignModal`).
   - Stylesheet manifest (`frontend/src/styles.css`) invariant test verifying all **21** split `@import` partials exist on disk, none of the **9** removed monolith filenames remain imported, every `.css` partial is `<= 1,200 LOC`, and `15-responsive.css` is strictly the final `@import`.
2. Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify all **7** `.tsx` files and **9** `.css` partials drop out of `scripts/code_budget_baseline.json` (`65` -> `49` files).
3. Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`) and verify all frontend and backend gates.

---

## 4. Acceptance Criteria

1. All 7 decomposed `.tsx` component families (`NewCampaignModal`, `WorldCodexTab`, `WorldInspectorModal`, `BranchGraphCanvas`, `ModelConfigWizardModal`, `PartyManagementModal`, `AgentChangesModal`) satisfy: every non-exempt `.ts`/`.tsx` file `<= 800 LOC` (targeting `<= 650 LOC` for new/refactored modules) and every existing public export resolves identically with zero external caller edits.
2. All **21** replacement `.css` partials and remaining partials in `frontend/src/styles/` satisfy `<= 1,200 LOC`, `frontend/src/styles.css` loads all partials in exact cascade order with `15-responsive.css` strictly last, and all 9 legacy oversized `.css` files are removed from git.
3. `scripts/code_budget_baseline.json` contains zero entries for any of the **16** targets (`49` files remaining, all unrelated grandfathered items), and `backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet` exits `0`.
4. Full verification passes in `.worktrees/modals-codex-and-stylesheets-decomposition`:
   - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
   - `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
   - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
   - `cd backend && .venv/bin/ruff check app tests ../scripts && .venv/bin/tach check && .venv/bin/pytest tests -q`
