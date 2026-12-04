---
feature: frontend-app-shell-and-chat-decomposition
epic: codebase-modularization-and-budgets
github_issue: 7
target_version: 0.76.0
document_type: plan
status: completed
last_updated: 2026-12-04
---

# Implementation Plan — Frontend App Shell & Chat Stage Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#7](https://github.com/diegolima/CyberCantina/issues/7)

## Stage 0: Feature Package Gate
- [x] Create isolated worktree `.worktrees/frontend-app-shell-and-chat-decomposition` (`feat/frontend-app-shell-and-chat-decomposition`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

## Stage 1: Decompose `frontend/src/components/chat/TurnCard.tsx` (`1,615 LOC` -> `<= 550 LOC`)
- [x] Create `frontend/src/components/chat/turnCard/` (`<= 800 LOC` per file):
  - `turnCardHelpers.ts`: pure formatting & state-derivation helpers (`turnCardHelpers`)
  - `TurnRetryWithRouteMenu.tsx`: retry-with-route popover menu
  - `TurnPreTurnBadges.tsx`: staged choices badge strip & Phase 1 pre-turn/RAG badges
  - `TurnCognitionDrawer.tsx`: Phase 3 multi-step `<cognition>` drawer & memory toggle
  - `TurnFooterBar.tsx`: clock, post-turn delta summary, Phase 4 agent pills, swipe switcher, action controls, and bookmark row
- [x] Slim `frontend/src/components/chat/TurnCard.tsx` (`<= 550 LOC`) keeping `TurnCard` and `TurnCardProps` exports and identical DOM/CSS class structure
- [x] Verify Stage 1:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build`
  - `npx --prefix frontend vitest run src/components/__tests__/turnProseModelPill.test.tsx src/components/__tests__/turnBookmarks.test.tsx src/components/__tests__/campaignChapters.test.tsx src/components/__tests__/firstVisitDescriptions.test.tsx`

## Stage 2: Decompose `frontend/src/components/chat/ChatComposer.tsx` (`1,686 LOC` -> `<= 550 LOC`)
- [x] Create `frontend/src/components/chat/composer/` (`<= 800 LOC` per file, targeting `<= 550 LOC`):
  - `composerHelpers.ts`: pure placeholder, status badge, duration preset, and pointer/disable helpers
  - `ComposerDrawers.tsx`: edit banner, duration picker, custom directive drawer, `DirectorChoicesDrawer` mount, `SlashHelpTray` mount, sticky route banner
  - `ComposerInputArea.tsx`: composer card (`composerBarRef`, `textareaRef`), slash pill, mention/`@narrator` chips, warnings, `SlashCommandPicker`, mention autocomplete popover, `GmMentionPopover`
  - `ComposerFooterControls.tsx`: left-cluster controls — GM Talk toggle, Narrator popover (`narratorBtnRef`), Room Search button, Quick Exits popover (`exitsBtnRef`), Director Choices button
  - `ComposerRoutingAndSubmitControls.tsx`: right-cluster controls — Model Routing mode/override selector popover, Dice mode toggle/input, Cancel Edit / Stop / Finalizing / Send buttons
- [x] Slim `frontend/src/components/chat/ChatComposer.tsx` (`<= 550 LOC`) preserving `ChatComposer`, `ChatComposerProps`, and `ChatComposerGmProps` exports and all cursor/mousedown/DOM invariants
- [x] Verify Stage 2:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build`
  - `npx --prefix frontend vitest run src/components/__tests__/slashCommandUi.test.tsx src/components/__tests__/modelRouting.test.tsx src/components/__tests__/partyUi.test.tsx src/components/__tests__/narratorProseGuidance.test.tsx src/components/__tests__/gmTalkUi.test.tsx`

## Stage 3: Decompose `frontend/src/components/ChatStage.tsx` (`2,700 LOC` -> `<= 700 LOC`)
- [x] Create pure helpers & stage subcomponents in `frontend/src/components/chat/stage/` (`<= 800 LOC` per file):
  - `chatStageHelpers.ts`: branch/chapter grouping, rewind continuity banner checks, swipe sibling mapping, edit-draft stash helpers
  - `ChatStageHeader.tsx`: campaign stage top header bar, `ContextHealthPill`, and action triggers
  - `ChatTurnFeed.tsx`: scrollable turn feed (`turnFeedRef`), chapter/turn rendering, rewind banner, `LiveStreamingTurnCard`, stream error banner, Jump-to-Latest pill
- [x] Create chat-scoped hooks in `frontend/src/components/chat/hooks/` (`<= 800 LOC` per file; sibling layer to comply with `no-hooks-to-components`), wired in exact acyclic initialization order:
  1. `useDirectorChoicesState.ts`
  2. `useComposerSlashAndMentions.ts`
  3. `useTurnEditAndActions.ts` (preserving `stashedDraftRef`, `inputTextRef`, `activeSlashRef`, `handleCancelEditRef` synchronous semantics)
  4. `useTurnSubmission.ts`
  5. `useChatStageEffects.ts` (`useOverlayBackHandler` mounts for GM Talk/AgentChanges/ContextHealth, GM Talk click-outside/Escape, World Clock advance flash, arrival/chapter resets, `scrollTargetTurn`, `focusComposerNonce`)
- [x] Slim `frontend/src/components/ChatStage.tsx` (`<= 700 LOC`) preserving `ChatStage` export (`ChatStageProps` stays in `components/chat/chatHelpers.tsx`), keeping `useMagicWand` + unified composer Escape/outside-click listener in `ChatStage.tsx`, and orchestrating `useGmTalk`, `AgentChangesModal`, `ContextHealthModal`, and `GmTalkDrawer`
- [x] Verify Stage 3:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`

## Stage 4: Decompose `frontend/src/App.tsx` (`1,861 LOC` -> `<= 650 LOC`)
- [x] Extract leaf DTO contracts into `frontend/src/types/appShell.ts` and re-export from `frontend/src/types/index.ts` (zero imports from outside `src/types/`; leave grandfathered `ContextHealthModal.tsx`, `StoryChaptersTab.tsx`, `WorldCodexTab.tsx`, `WorldInspectorModal.tsx` untouched):
  - `CodexCharacterSubtab`, `WorldTab`, `CodexFocusRequest`, `StoryModalTab`, `PendingChapterStreamRequest`, `ContextHealthTab`, `DeleteTarget`, `SeedUpdateTarget`
- [x] Create pure shell helpers in `frontend/src/utils/appShellHelpers.ts` (imports only `../types`):
  - `buildWorldInspectorModalKey`, `buildMechanicsGuideFocusRequest`, `computeCampaignActiveCharacterIds`
- [x] Extract top-level domain hooks in `frontend/src/hooks/` (`<= 800 LOC` per file; strictly ZERO `src/components/` imports) initialized in exact acyclic order:
  1. `useCampaignShellModals.ts`: `bundle`, `campaignWorld`, `campaignCharacter`, `campaignLoadSeqRef`, `codexFocusNonceRef`, `resetCampaignUiState`, modal states, `openCampaignById`, `handleCloseCampaign`, `handleAddCampaignCharacter`
  2. Wire existing `useCampaignTurnActions`, `useResponsiveCampaignLayout`, `useOverlayBackHandler`, and `handleOpenMechanicsGuide` (closing transient overlays first)
  3. `useWorkspaceCatalogAndNotes.ts`: workspace entity catalogs, Notes CRUD, seed update confirmation/dismissal, delete confirmation, WebGPU switch handlers, `loadWorkspaceData`
  4. `useAppAuthAndBootstrap.ts`: auth/setup check, server unreachable retry, login/logout/account-deleted handlers, unauthorized interceptor, theme application
- [x] Extract `frontend/src/components/CampaignModalsHost.tsx` (`<= 800 LOC`) hosting lifted campaign & shell modals (`WorldInspectorModal` keeping `key={buildWorldInspectorModalKey(bundle.campaign.id, campaignWorldSheetTab)}`, `StoryModal`, `ChapterCreateModal`, `ExportCampaignModal`, `AddCampaignCharacterModal`, `PartyManagementModal`, `AppModals`, `NotesFlyout`), keeping `countVisibleTimelines` and `buildCampaignCharacterEntries` inside `src/components/`
- [x] Slim `frontend/src/App.tsx` (`<= 650 LOC`) keeping `AppShell` + `App` exports cleanly wired
- [x] Verify Stage 4:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`

## Stage 5: Regression Tests, Budget Ratchet, Architecture Docs & Full Verification
- [x] Add `frontend/src/components/chat/__tests__/turnPipelineUiDecomposition.test.tsx` testing `turnCardHelpers`, `composerHelpers`, `chatStageHelpers`, and `appShellHelpers` (`buildWorldInspectorModalKey`, `buildMechanicsGuideFocusRequest`, `computeCampaignActiveCharacterIds`), plus `ReactDOMServer.renderToStaticMarkup` parity across `TurnCard`, `ChatComposer`, `ChatStage`, and `CampaignModalsHost`
- [x] Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify `App.tsx`, `ChatStage.tsx`, `ChatComposer.tsx`, and `TurnCard.tsx` are completely removed from `scripts/code_budget_baseline.json` (and grandfathered modal/hook files remain untouched)
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run full verification suite inside `.worktrees/frontend-app-shell-and-chat-decomposition`:
  - `npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check && backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
  - `cd backend && .venv/bin/ruff check app tests ../scripts/generate_arch_docs.py ../scripts/check_code_budgets.py && .venv/bin/tach check && .venv/bin/pytest tests -q`

## Planned Wiki Updates (`../cybercantina-wiki`)
- **None required:** Pure internal frontend structural modularization with zero user-facing UI, command, mechanic, or workflow changes.
