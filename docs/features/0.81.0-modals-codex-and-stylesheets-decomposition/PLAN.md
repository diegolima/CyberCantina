---
feature: modals-codex-and-stylesheets-decomposition
epic: codebase-modularization-and-budgets
github_issue: 12
target_version: 0.81.0
document_type: plan
status: completed
last_updated: 2026-12-04
---

# Implementation Plan — Complex Modals, Codex & Large Stylesheets Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#12](https://github.com/diegolima/CyberCantina/issues/12)

## Stage 0: Feature Package Gate
- [x] Create isolated worktree `.worktrees/modals-codex-and-stylesheets-decomposition` (`feat/modals-codex-and-stylesheets-decomposition`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Obtain explicit user approval before editing production code

## Stage 1: Decompose `AgentChangesModal.tsx` (`1,502 LOC`) -> `frontend/src/components/inspector/agentChanges/` + Shell (`<= 180 LOC`)
- [x] Create focused view modules under `frontend/src/components/inspector/agentChanges/` (every file `<= 800 LOC`, targeting `<= 650 LOC`, using `import type` for `ActiveAgentModalTarget`):
  1. `agentChangesShared.tsx`: `renderPhysicalTransitionContent` and shared delta badge/label helpers
  2. `ClerkChangesModalView.tsx`: World/Clerk mutation modal view
  3. `CharacterInventoryAndMemoryCards.tsx` (~319 LOC; `L1184–1502`): Relationship stance & CARE relational events, 4-bucket inventory transitions, spatial movement, extracted/compacted memories, and arbitration rulings
  4. `CharacterChangesModalView.tsx` (~442 LOC; `L742–1183`): Character Agent modal view (header, status banner, CARE affect, physical stance, arc objective transitions, immediate want + `CharacterInventoryAndMemoryCards`)
- [x] Reduce `frontend/src/components/inspector/AgentChangesModal.tsx` to `<= 180 LOC` routing `"clerk"` vs `"character"` targets and re-exporting `AgentChangesModal`, `ActiveAgentModalTarget`, and `AgentChangesModalProps`
- [x] Verify Stage 1:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run build`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `npm --prefix frontend test -- src/components/__tests__/offscreenMovementUi.test.tsx src/components/__tests__/narrativeRoutinesUi.test.tsx src/components/__tests__/runtimeSpatialImprovisation.test.tsx src/components/__tests__/arcObjectivesUi.test.tsx src/components/__tests__/physicalStance.test.tsx`

## Stage 2: Decompose `PartyManagementModal.tsx` (`1,638 LOC`) -> Sibling Modules in `frontend/src/components/party/` + Shell (`<= 350 LOC`)
- [x] Create sibling hook + section components in `frontend/src/components/party/` (without modifying grandfathered `MovementPlanEditor.tsx`; every new/modified file `<= 800 LOC`):
  1. `usePartyManagementState.ts`: State, `renderPlanSummary`, `handleSuggestBuilderPlan`, `handleRelocateChar`, `handleDisbandNpcGroup`, `handleCreateNpcGroupSubmit`
  2. `PlayerPartySection.tsx`: Section 1 (Player's Party)
  3. `NpcPartiesSection.tsx`: Section 2 (NPC-Only Parties + create-group builder + `MovementPlanEditor` integration)
  4. `SoloCharactersSection.tsx`: Section 3 (Collapsible Solo Character Quick Relocate)
- [x] Reduce `frontend/src/components/party/PartyManagementModal.tsx` to `<= 350 LOC` preserving `PartyManagementModal` and `PartyManagementModalProps`
- [x] Verify Stage 2:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run build`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `npm --prefix frontend test -- src/components/__tests__/partyUi.test.tsx src/components/__tests__/offscreenMovementUi.test.tsx src/components/__tests__/narrativeRoutinesUi.test.tsx src/components/__tests__/clockRoutinesUi.test.tsx src/components/__tests__/codexGameMechanics.test.tsx`

## Stage 3: Decompose `ModelConfigWizardModal.tsx` (`1,957 LOC`) -> Sibling Modules in `frontend/src/components/providers/wizard/` + Shell (`<= 480 LOC`)
- [x] Create sibling action/hook modules in `frontend/src/components/providers/wizard/` (without modifying grandfathered `WizardConnectStep.tsx`; every new/modified file `<= 800 LOC`):
  1. `wizardConnectionActions.ts` (~580 LOC): Provider connection verification, discovery, model initialization, and model-list refresh actions (`recheckExistingLocal`, `recheckExistingCloud`, `testLocalConnection`, `testCloudConnection`, `recheckLocalModels`, `initializeModelsForSelection`)
  2. `wizardApplyActions.ts` (~340 LOC): Provider persistence & review-summary helpers (`ensurePersistedProvider`, `applyWizardConfiguration`, `preloadWebGpuModel`, and pure DOM-free `computeWizardReviewSummary`)
  3. `useModelConfigWizard.ts` (~520 LOC): Domain hook managing step state, hosting/daemon/placement/Ollama/assistant selections, `canAdvanceCurrentStep`, `handleNext`, `handleBack`, and thin dispatch wrappers to `wizardConnectionActions.ts` and `wizardApplyActions.ts`
- [x] Reduce `frontend/src/components/providers/wizard/ModelConfigWizardModal.tsx` to `<= 480 LOC` preserving `ModelConfigWizardModal`, `ModelConfigWizardModalProps`, and all card-deck/extension-tray CSS class hooks
- [x] Verify Stage 3:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run build`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `npm --prefix frontend test -- src/components/__tests__/modelConfigWizard.test.tsx src/components/__tests__/webgpuCapabilityUi.test.tsx src/components/__tests__/adminProvidersModelsUx.test.tsx`

## Stage 4: Decompose `BranchGraphCanvas.tsx` (`1,987 LOC`) -> `frontend/src/components/story/branchGraph/` + Shell (`<= 350 LOC`)
- [x] Create helpers, viewport hook, and SVG/overlay components under `frontend/src/components/story/branchGraph/` (without modifying grandfathered `branchGraphLayout.ts`; every new/modified file `<= 800 LOC`):
  1. `branchGraphTextHelpers.ts`: Pure DOM-free `clampLines`, `truncateInline`, `formatEpisodeRange`
  2. `useBranchGraphViewport.ts`: Pan/zoom transform state, fit/center, episode toggles, wheel/pointer handlers, switch/branch-from actions
  3. `BranchGraphSvgStage.tsx` (~300 LOC; `L762–1005`): Pan/zoom `<svg>`, `<defs>`, expanded episode group frames & collapse pills, edges, viewport `<g>`
  4. `BranchGraphTurnNodes.tsx` (~670 LOC; `L1006–1675`; split further into `BranchGraphEpisodeNodes.tsx` + `BranchGraphTurnNodes.tsx` if needed for `< 650 LOC`): Collapsed episode summary cards + alternate-summary switcher + expand pill, and turn node cards with bookmark indicators & swipe pills
  5. `BranchGraphOverlays.tsx`: Screen-space header/pan-zoom toolbar and screen-space HTML Node Detail & Action Bar rendered strictly outside `<svg>` (never inside `<foreignObject>`)
- [x] Reduce `frontend/src/components/story/BranchGraphCanvas.tsx` to `<= 350 LOC` preserving `BranchGraphCanvas` and `BranchGraphCanvasProps`
- [x] Verify Stage 4:
  - Confirm `BranchGraphOverlays` renders screen-space HTML overlays strictly outside `<svg>`
  - `npm --prefix frontend run arch:check && npm --prefix frontend run build`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `npm --prefix frontend test -- src/components/__tests__/branchGraphAndStory.test.tsx src/components/__tests__/turnBookmarks.test.tsx src/components/__tests__/campaignChapters.test.tsx`

## Stage 5: Decompose `WorldCodexTab.tsx` (`2,419 LOC`) -> `frontend/src/components/world/codex/` + Shell (`<= 350 LOC`)
- [x] Create bounded data/state hooks and pane components under `frontend/src/components/world/codex/` (without modifying grandfathered `CodexCharacterDetail.tsx` or `codexHelpers.ts`; importing `CodexFocusRequest` via `import type` from `../../../types/appShell`; every new/modified file `<= 800 LOC`):
  1. `useWorldCodexData.ts` (~380 LOC): Derived memos (`hubSectionData`, `globalSearchHits`, `globalMechanicsHits`, `editableLoreItems`, `locationTree`, `effectiveExpandedContainerIds`, `visibleLocationFlat`, `majorCharacterItems`, `mechanicsTree`, `effectiveExpandedMechanicsSubcats`, `visibleMechanicsFlat`, `visibleRowKeys`, `invalidCountsBySection`, `resolvedCharacterNameMap`, `activeMechanicsArticle`)
  2. `useWorldCodexState.ts` (~420 LOC): Section/search/tree/mechanics-return state, keyboard navigation, lore CRUD/jump actions
  3. `CodexHubView.tsx`: Global Quick Search bar, 3×2 `.codex-hub-grid`, and full-width Game Mechanics shelf strictly below the hub grid
  4. `CodexMasterPane.tsx`: Left nav pills + `.codex-pill-divider` + Game Mechanics pill, scoped filter, Locations/Mechanics trees, Global Search results with `Game Mechanics (N)` divider strictly below in-world results, and mobile topics sheet
  5. `CodexDetailPane.tsx`: Right detail pane dispatching `CodexLoreEditor`, `CodexLocationDetail`, `CodexCharacterDetail`, and `MechanicsArticleView` while preserving `TagChipsInput` usage
- [x] Reduce `frontend/src/components/world/WorldCodexTab.tsx` to `<= 350 LOC` re-exporting `export type { CodexFocusRequest } from "../../types/appShell"` alongside `WorldCodexTab`
- [x] Verify Stage 5:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run build`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `npm --prefix frontend test -- src/components/__tests__/worldCodex.test.tsx src/components/__tests__/codexGameMechanics.test.tsx src/components/__tests__/mobileCampaignUx.test.tsx src/components/__tests__/startingLocationsAndPartiesUi.test.tsx src/components/__tests__/relationalBondTracker.test.tsx`

## Stage 6: Decompose `WorldInspectorModal.tsx` (`2,219 LOC`) -> `frontend/src/components/world/inspector/` + Shell (`<= 450 LOC`)
- [x] Create action helpers, hook, and tab/sub-modal components under `frontend/src/components/world/inspector/` (importing `WorldTab` via `import type` from `../../../types/appShell`; every new/modified file `<= 800 LOC`):
  1. `worldInspectorActions.ts` (~350 LOC): Extracted `executeWorldSave`, `executeWorldReimagine`, `executeWorldExport`, `reconcileWorldMediaMutation`
  2. `useWorldInspectorState.ts` (~520 LOC): Draft/dirty state, validation memos, `syncStateFromSavedWorld`, internal `handleOpenInternalMechanicsHelp` (updating internal tab + `← Return to ...` without remounting `WorldInspectorModal`), unsupported-field staging/migration, and thin action wrappers delegating to `worldInspectorActions.ts`
  3. `WorldInspectorBaseAndMapTabs.tsx`: Base tab (with `TagChipsInput`) and Map tab wrapper (`SpatialTopologyView` + AI Re-imagine button), preserving `display: flex/none` mount state
  4. `WorldInspectorSettingsTab.tsx`: World Settings tab (GM Mode + `MechanicsHelpButton`, global rules, narrative defaults, unsupported tab integration)
  5. `WorldInspectorSubModals.tsx`: Export World (`.zcc`) options modal and Re-imagine Spatial Map modal
- [x] Reduce `frontend/src/components/world/WorldInspectorModal.tsx` to `<= 450 LOC` re-exporting `export type { WorldTab } from "../../types/appShell"` alongside `WorldInspectorModal`
- [x] Verify Stage 6:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run build`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `npm --prefix frontend test -- src/components/__tests__/worldCodex.test.tsx src/components/__tests__/worldMedia.test.tsx src/components/__tests__/tabbedSheetModals.test.tsx src/components/__tests__/unsupportedFieldsTabs.test.tsx src/components/__tests__/campaignLoreGmAndMajorEvents.test.tsx src/components/__tests__/firstVisitDescriptions.test.tsx src/components/__tests__/seedAssetUpdates.test.tsx src/components/__tests__/trackedLocationProps.test.tsx src/components/__tests__/uxAndWandPolish.test.tsx`

## Stage 7: Decompose `NewCampaignModal.tsx` (`2,543 LOC`) -> `frontend/src/components/newCampaign/` + Shell (`<= 400 LOC`)
- [x] Create pure initializers, wizard hook, and step subcomponents under `frontend/src/components/newCampaign/` (reusing existing `../newCampaignHelpers.ts` without duplication; every new/modified file `<= 800 LOC`):
  1. `newCampaignInitializers.ts` (~110 LOC): Pure DOM-free initializers (`clampRoutineSpeed`, `getRandomPrefix`, `resolveInitialWorldId`, `resolveInitialPersonaId`, `resolveInitialCharacterIds`, `resolveDefaultNarrativeVoice`) + `CampaignWizardStep`
  2. `useNewCampaignState.ts`: Steps 1–4 wizard state and handlers consuming `../newCampaignHelpers` (`handleWorldChange`, `handleToggleChar`, `handleSaveNpcParty`, `handleRemoveNpcParty`, `handleSubmit`)
  3. `NewCampaignSetupSteps.tsx`: Steps 1 and 2 presentation
  4. `NewCampaignPartiesStep.tsx`: Step 3 wrapper (Section A Your Party, saved Section B party list, Section C Solo Characters)
  5. `NewCampaignNpcPartyBuilder.tsx`: Step 3 Section B NPC Party & routine builder (split to keep both Step 3 files comfortably `< 800 LOC`)
  6. `NewCampaignReviewStep.tsx`: Step 4 Focus & Preview presentation
- [x] Reduce `frontend/src/components/NewCampaignModal.tsx` to `<= 400 LOC` re-exporting `NewCampaignModal`, `CampaignWizardStep`, `NewCampaignModalProps`, `resolveInitialWorldId`, `resolveInitialPersonaId`, `resolveInitialCharacterIds`, and `resolveDefaultNarrativeVoice`
- [x] Verify Stage 7:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run build`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `npm --prefix frontend test -- src/components/__tests__/newCampaignModal.test.tsx src/components/__tests__/uxResiliencePolish.test.tsx src/components/__tests__/personaParity.test.tsx src/components/__tests__/characterWorldFilteringUi.test.tsx src/components/__tests__/narrativeRoutinesUi.test.tsx src/components/__tests__/clockRoutinesUi.test.tsx`

## Stage 8: Split 9 Oversized CSS Partials (`> 1,200 LOC`) into 21 Ordered Partials (`<= 1,200 LOC`)
- [x] Split all 9 oversized CSS files in `frontend/src/styles/` strictly at verified top-level (`depth = 0`) section boundaries (each replacement partial `<= 1,200 LOC`):
  - `04-chat-and-turns.css` (split at `L904`, `L1818`) -> `04a-chat-stage-and-arrival.css`, `04b-choices-cognition-and-dice.css`, `04c-whispers-telemetry-and-routing.css`
  - `05-composer-and-slash.css` (split at `L1072`, `L1967`) -> `05a-composer-mentions-and-slash.css`, `05b-gm-talk-drawer.css`, `05c-gm-proposals-and-routing.css`
  - `06-inspector-and-lore.css` (split at `L874`) -> `06a-inspector-panel-and-lore.css`, `06b-map-links-stance-and-schedule.css`
  - `07-modals-and-forms.css` (split at `L623`) -> `07a-modals-forms-and-auth.css`, `07b-guards-seed-and-add-character.css`
  - `09-providers-and-models.css` (split at `L1085`, `L1528`) -> `09a-providers-and-model-deck.css`, `09b-situational-routing.css`, `09c-model-config-wizard.css`
  - `11-prompts-and-admin.css` (split at `L566`) -> `11a-prompt-presets.css`, `11b-admin-messages.css`
  - `12-world-codex.css` (split at `L749`) -> `12a-world-codex-browser.css`, `12b-codex-character-and-mechanics.css`
  - `13-parties-and-map-search.css` (split at `L978`) -> `13a-parties-and-map-controls.css`, `13b-spatial-consistency-and-routines.css`
  - `14-story-and-bookmarks.css` (split at `L902`) -> `14a-branch-graph-and-bookmarks.css`, `14b-campaign-chapters.css`
- [x] Atomically `git rm` all 9 legacy `.css` files and update `frontend/src/styles.css` in exact sequential cascade order keeping `15-responsive.css` strictly last
- [x] Verify Stage 8:
  - `npm --prefix frontend run css:audit` (confirm `rules=2620`, `!important=0`, `0` orphan classes, `0` undefined `@keyframes`/vars) and `npm --prefix frontend run build`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`

## Stage 9: Decomposition Tests, Baseline Ratchet, Architecture Docs & Full Verification
- [x] Add `frontend/src/components/__tests__/modalsCodexAndStylesDecomposition.test.tsx`:
  - Assert public export parity across all 7 decomposed modal shells
  - Test extracted pure helpers (`newCampaignInitializers`, `branchGraphTextHelpers`, `computeWizardReviewSummary`) in Node-only Vitest
  - Run `ReactDOMServer.renderToStaticMarkup` smoke tests on decomposed modal views & Codex Mechanics isolation (`.codex-hub-grid`, `.codex-pill-divider`, `BranchGraphOverlays` HTML overlay outside `<svg>`)
  - Parse `frontend/src/styles.css` manifest to assert all 21 split partials exist, none of the 9 old filenames are imported, every `.css` partial is `<= 1,200 LOC`, and `15-responsive.css` is last
- [x] Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify all **16** targets (7 `.tsx` + 9 `.css`) are removed from `scripts/code_budget_baseline.json` (`65 -> 49` files)
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run full verification suite inside `.worktrees/modals-codex-and-stylesheets-decomposition`:
  - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `cd backend && .venv/bin/ruff check app tests ../scripts && .venv/bin/tach check && .venv/bin/pytest tests -q`

## Planned Wiki Updates (`../cybercantina-wiki`)
- **None required:** Pure internal frontend modal/stylesheet modularization with zero user-facing UI, command, mechanic, or workflow changes.
