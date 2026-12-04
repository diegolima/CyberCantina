---
feature: frontend-app-shell-and-chat-decomposition
epic: codebase-modularization-and-budgets
github_issue: 7
target_version: 0.76.0
document_type: frd
status: completed
last_updated: 2026-12-04
---

# Feature Requirements Document (FRD)
## Frontend App Shell & Chat Stage Decomposition

**Status:** Completed (`v0.76.0`)  
**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#7](https://github.com/diegolima/CyberCantina/issues/7)  
**Depends On:** Feature #1 ([`0.74.0-code-budgets-and-sqlite-migrations`](../0.74.0-code-budgets-and-sqlite-migrations/FRD.md))

---

## 1. Problem Statement

Four core frontend UI files are currently oversized god-components tracked as legacy exceptions in `scripts/code_budget_baseline.json`:

1. **`frontend/src/App.tsx` (`1,861 LOC`, 40 commits in recent history):**
   - `AppShell` concentrates **64 `useState`**, **11 `useCallback`**, **7 `useMemo`**, and **4 `useEffect`** hooks across authentication/setup bootstrapping, workspace catalog & notes CRUD, WebGPU model switching, Seed Asset Update modal state, URL/navigation synchronization, and all lifted campaign modals (`WorldInspectorModal`, `StoryModal`, `PartyManagementModal`, `AddCampaignCharacterModal`, `ExportCampaignModal`, `ChapterCreateModal`, `AppModals`).
2. **`frontend/src/components/ChatStage.tsx` (`2,700 LOC`, 28 commits):**
   - Concentrates **37 `useState`**, **16 `useEffect`**, **27 `useMemo`**, and **12 `useRef`** hooks spanning slash-command & `@mention` parsing, Director Guided Choices state, edit-draft stashing/restoration, situational routing overrides, turn submission/retry/swipe/branch actions, scroll/jump-to-latest tracking, arrival expansion state, and modal/drawer orchestration.
3. **`frontend/src/components/chat/ChatComposer.tsx` (`1,686 LOC`):**
   - Combines the unified input surface (slash pill, mention chips, `@narrator` guidance pill, mention/slash/GM mention popovers), all top trays/drawers (edit banner, duration picker, custom directive drawer, Director choices wrapper, `/help` reference tray, sticky route banner), and a 639-LOC footer bar covering GM Talk, Narrator popover, Search button, Quick Exits popover, Choices button, Routing override/mode selector, Dice toggle, and Send/Stop/Cancel actions.
4. **`frontend/src/components/chat/TurnCard.tsx` (`1,615 LOC`):**
   - Mixes retry-with-route menu, staged choices badge strip, Phase 1 pre-turn & RAG badges, Phase 3 `<cognition>` drawer, emotion portrait & prose body, arrival cards, and turn footer (clock, post-turn delta, Phase 4 agent pills, swipe switcher, edit/delete/bookmark/chapter actions).

Every edit requires multi-chunk reads and risks subtle prop-drilling regressions, modal remount bugs, or stale-closure glitches.

---

## 2. Goals & Non-Goals

### Goals
1. **Decompose `TurnCard.tsx` into `frontend/src/components/chat/turnCard/`** (`<= 550 LOC` root file, every module `<= 800 LOC`).
2. **Decompose `ChatComposer.tsx` into `frontend/src/components/chat/composer/`** (`<= 550 LOC` root file, every module `<= 800 LOC`).
3. **Decompose `ChatStage.tsx` into `frontend/src/components/chat/hooks/` + `frontend/src/components/chat/stage/`** (`<= 700 LOC` root file, every module `<= 800 LOC`).
4. **Decompose `App.tsx` via `frontend/src/types/appShell.ts`, `frontend/src/utils/appShellHelpers.ts`, `frontend/src/hooks/`, and `frontend/src/components/CampaignModalsHost.tsx`** (`<= 650 LOC` root `App.tsx`, every module `<= 800 LOC`).
5. **Zero Baseline Footprint:** Eliminate `App.tsx`, `ChatStage.tsx`, `ChatComposer.tsx`, and `TurnCard.tsx` from `scripts/code_budget_baseline.json` via `scripts/check_code_budgets.py --ratchet` while keeping `--strict-ratchet`, `arch:check`, `css:audit`, `mechanics:check`, `tsc && vite build`, `vitest`, and `generate_arch_docs.py --check` completely green.

### Non-Goals
- Changing any visual appearance, layout, CSS classes, responsive breakpoints, API payloads, Playwright E2E selectors, or runtime behavior.
- Editing or refactoring grandfathered oversized modal/hook files (`frontend/src/hooks/useCampaignTurnActions.ts` [`1,076 LOC`], `frontend/src/hooks/useGmTalk.ts` [`994 LOC`], `frontend/src/components/chat/ContextHealthModal.tsx` [`1,049 LOC`], `frontend/src/components/story/StoryChaptersTab.tsx` [`993 LOC`], `frontend/src/components/world/WorldCodexTab.tsx` [`2,419 LOC`], `frontend/src/components/world/WorldInspectorModal.tsx` [`2,219 LOC`]) or any CSS partial (covered by separate increments). Note: because those 4 modal files remain in `code_budget_baseline.json`, **do not modify them** even for type re-exports.
- Introducing a JS DOM testing runtime (`jsdom` or `@testing-library/react`); keep CyberCantina's Node-only Vitest setup (`ReactDOMServer.renderToStaticMarkup` + pure `.ts` helper unit tests).

---

## 3. Functional Requirements

### FR-1: Pillar 1 — `TurnCard.tsx` Decomposition (`components/chat/turnCard/`)
Every file `<= 800 LOC`:
- `frontend/src/components/chat/turnCard/turnCardHelpers.ts`: Pure formatting and state derivation helpers (speaker labels, cognition/memory counts, post-turn badges, portrait/arrival view models, retry rule filtering) directly testable under Node Vitest.
- `frontend/src/components/chat/turnCard/TurnRetryWithRouteMenu.tsx`: Route override retry dropdown (`TurnRetryWithRouteMenu`) extracted from `TurnCard.tsx`.
- `frontend/src/components/chat/turnCard/TurnPreTurnBadges.tsx`: Staged Director Choices badge strip + Phase 1 auxiliary pre-turn & RAG badge strip.
- `frontend/src/components/chat/turnCard/TurnCognitionDrawer.tsx`: Phase 3 multi-step `<cognition>` collapsible drawer and memory recall inspection controls.
- `frontend/src/components/chat/turnCard/TurnFooterBar.tsx`: Turn footer (in-game clock, post-turn delta summary, Phase 4 Clerk & Character agent mutation pills, `TurnSwipeSwitcher`, edit/regenerate/delete-last/branch/bookmark/close-chapter actions, and bookmark note row).
- `frontend/src/components/chat/TurnCard.tsx` (`<= 550 LOC`): Slim coordinator component keeping exact public exports (`TurnCard`, `TurnCardProps`), exact root DOM/class structure, and delegating subregions to `turnCard/*`.

### FR-2: Pillar 2 — `ChatComposer.tsx` Decomposition (`components/chat/composer/`)
Every file `<= 800 LOC` (targeting `<= 550 LOC` per subcomponent):
- `frontend/src/components/chat/composer/composerHelpers.ts`: Pure helpers (textarea placeholder resolution, button disabled/tooltip states, duration preset descriptors, active mode status labels, coarse-pointer/device helpers).
- `frontend/src/components/chat/composer/ComposerDrawers.tsx`: Top trays & drawers above the composer card (Active Edit Mode banner, Quick Duration Picker bar, Custom Director Directive drawer, `DirectorChoicesDrawer` mount, `SlashHelpTray` mount, Active Sticky Route banner).
- `frontend/src/components/chat/composer/ComposerInputArea.tsx`: Unified composer card (`composerBarRef`, `textareaRef`, slash pill bar, mention chips, `@narrator` guidance pill, inline slash/choice/party warnings, `SlashCommandPicker`, mention autocomplete popover, `GmMentionPopover`).
- `frontend/src/components/chat/composer/ComposerFooterControls.tsx`: Left-cluster composer footer controls (GM Talk toggle, Narrator dropdown trigger & popover [`narratorBtnRef`], dedicated Room Search button, Quick Exits dropdown trigger & popover [`exitsBtnRef`], Director Choices button).
- `frontend/src/components/chat/composer/ComposerRoutingAndSubmitControls.tsx`: Right-cluster composer footer controls (Model Routing mode/override selector popover, Dice mode toggle & manual roll input, Cancel Edit / Stop / Finalizing / Send buttons).
- `frontend/src/components/chat/ChatComposer.tsx` (`<= 550 LOC`): Slim coordinator keeping exact public exports (`ChatComposer`, `ChatComposerProps`, `ChatComposerGmProps`) and forwarding all props/refs identically.

### FR-3: Pillar 3 — `ChatStage.tsx` Decomposition (`components/chat/hooks/` & `components/chat/stage/`)
Every file `<= 800 LOC`, and compliant with `dependency-cruiser` (`no-hooks-to-components`, `no-circular`):
- `frontend/src/components/chat/stage/chatStageHelpers.ts`: Pure helpers (active leaf / branch turn resolution, closed chapter & lock-boundary grouping, edit-draft stash serialize/restore helpers, jump-to-latest threshold helper, swipe sibling map builders).
- **Chat-scoped React hooks (`frontend/src/components/chat/hooks/`):**
  - Placing chat UI hooks under `src/components/chat/hooks/` satisfies `no-hooks-to-components` (which forbids `src/hooks/*` from importing `src/components/*`).
  - Hooks MUST initialize in strict acyclic order inside `ChatStage.tsx`:
    1. `useDirectorChoicesState.ts`: Director Guided Choices state (`stagedChoices`, `stagedChoicesRef`, `activeChoiceCharId`, option CRUD, DC changes, choice preview fetching, slash choice parsing).
    2. `useComposerSlashAndMentions.ts`: Slash command (`/`), `@character`, `@narrator:` prose guidance input/cursor handlers, pill backspace/clear, mention/slash picker state.
    3. `useTurnEditAndActions.ts`: Turn editing (`handleStartEdit`, `handleCancelEdit`, `stashedDraftRef`, `inputTextRef`, `activeSlashRef`, `handleCancelEditRef`), `handleDeleteLast`, `handleBranchFromTurn`, arrival expansion state, and cognition/memory toggle maps.
    4. `useTurnSubmission.ts`: Narrator actions (`describe`/`advance`/`complication`/`custom`), `/search` invocation, quick exits, custom directive submit, primary `handleSend`, routing override propagation (`sendTurnWithRouting`), and swipe/retry-with-route triggers.
    5. `useChatStageEffects.ts`: Side-effect isolation covering `useOverlayBackHandler` mounts (GM Talk drawer, `AgentChangesModal`, `ContextHealthModal`), GM Talk outside-click/Escape listener, World Clock advance flash (`clockAdvanceFlash` + `prevClockRef`), arrival/chapter reset effects, scroll-to-turn highlight (`scrollTargetTurn`), and focus-composer (`focusComposerNonce`).
  - `ChatStage.tsx` retains `useMagicWand` wiring (reading `inputTextRef`) and the unified composer Escape/outside-click `useEffect` (`composerBarRef`, `narratorBtnRef`, `exitsBtnRef`, `mentionPickerOpen`, `slashPickerOpen`, `activePopover`, `activeTray`, `handleCancelEditRef`) so hooks remain cleanly decoupled.
- **Stage UI subcomponents (`frontend/src/components/chat/stage/`):**
  - `ChatStageHeader.tsx`: Top campaign header bar (sidebar toggle, room/clock/mode context, `ContextHealthPill`, inspect/party/timelines/mechanics/inspector controls).
  - `ChatTurnFeed.tsx`: Scrollable turn feed (`turnFeedRef`), chapter cards & collapsed groups, rewind continuity banner, `TurnCard` list rendering, `LiveStreamingTurnCard`, stream error banner, and Jump-to-Latest pill.
- `frontend/src/components/ChatStage.tsx` (`<= 700 LOC`): Slim orchestrator keeping `ChatStage` export (`ChatStageProps` continues to live in `frontend/src/components/chat/chatHelpers.tsx`), wiring `useGmTalk`, the 5 ordered `chat/hooks/*` hooks, `useMagicWand`, `ChatStageHeader`, `ChatTurnFeed`, `ChatComposer`, `AgentChangesModal`, `ContextHealthModal`, and `GmTalkDrawer`.

### FR-4: Pillar 4 — `App.tsx` Decomposition (`types/appShell.ts`, `utils/appShellHelpers.ts`, `hooks/`, `components/CampaignModalsHost.tsx`)
Every file `<= 800 LOC`, respecting `no-types-outgoing`, `no-hooks-to-components`, `no-utils-local-upward`, `no-imports-from-app-or-main`, and `frontend/AGENTS.md` §6:
- **Leaf Shell Contract Types (`frontend/src/types/appShell.ts`):**
  - Define structurally identical leaf DTOs (`CodexCharacterSubtab`, `WorldTab`, `CodexFocusRequest`, `StoryModalTab`, `PendingChapterStreamRequest`, `ContextHealthTab`, `DeleteTarget`, `SeedUpdateTarget`) in `frontend/src/types/appShell.ts` (importing only from `./mechanics`, `./character`, `./persona`, `./world`, `./chapter` — zero outgoing non-`src/types/` imports) and re-export from `frontend/src/types/index.ts`.
  - Keep grandfathered oversized modal files (`ContextHealthModal.tsx`, `StoryChaptersTab.tsx`, `WorldCodexTab.tsx`, `WorldInspectorModal.tsx`) **untouched**; TypeScript structural typing ensures full compatibility across hooks, `CampaignModalsHost.tsx`, and existing modals without touching baseline-tracked files.
- **Pure Shell Helpers (`frontend/src/utils/appShellHelpers.ts`, leaf-safe under `src/utils/`):**
  - `buildWorldInspectorModalKey(campaignId, tab)`: produces `${campaignId}:${tab}` so `WorldInspectorModal` remount key semantics are single-source-of-truth and unit-testable.
  - `buildMechanicsGuideFocusRequest(topicId, nonce)`: produces the `{ kind: "mechanics", topicId, returnTarget: null, nonce }` payload.
  - `computeCampaignActiveCharacterIds(bundle, characters, campaignCharacter)`: pure character-version resolution helper extracted from `App.tsx:1001-1051`.
- **Top-Level Domain Hooks (`frontend/src/hooks/`, importing only `api`, `types`, `providers`, `utils` — ZERO `src/components/` imports):**
  - Hooks MUST initialize in strict acyclic order inside `App.tsx`:
    1. `useCampaignShellModals.ts`: Owns `bundle`, `campaignWorld`, `campaignCharacter`, `campaignLoadSeqRef` stale-load sequence guard, `codexFocusNonceRef`, `resetCampaignUiState`, modal states (`campaignWorldSheetTab`, `codexFocusRequest`, `storyModalTab`, `storyInitialChapterId`, `contextHealthRequest`, `pendingChapterStream`, `chapterCreateTargetTurnId`, `scrollTargetTurn`, `focusComposerNonce`, `isPartyModalOpen`, `isAddCharacterModalOpen`, `exportingCampaign`), `openCampaignById`, `handleCloseCampaign`, `handleAddCampaignCharacter`.
    2. `useCampaignTurnActions` (existing untouched hook receiving `{ bundle, setBundle, setCampaignWorld }`), followed by `useResponsiveCampaignLayout`, `useOverlayBackHandler` registrations, `handleOpenMechanicsGuide`, and `storyBadgeStats` / `liftedCodexCharacters` (`countVisibleTimelines` and `buildCampaignCharacterEntries` remain inside `App.tsx` or `CampaignModalsHost.tsx`, NEVER inside `src/hooks/`).
    3. `useWorkspaceCatalogAndNotes.ts`: Owns `campaigns`, `worlds`, `characters`, `personas`, `activeWorld`, `activeCharacter`, `activePersona`, `inspectingCharacter`, `inspectingWorld`, `profileModels`, `appSettings`, `homeMessages`, `notes`, `seedUpdateTarget`/`seedUpdateBusy`/`seedUpdateError`/`seedUpdateRevision`, delete confirmation state, WebGPU switch handlers, and `loadWorkspaceData` (receiving `isStreaming`, `bundle`, `openCampaignById`, and `onActiveCampaignDeleted` callback).
    4. `useAppAuthAndBootstrap.ts`: Owns `authChecking`, `serverUnreachable`, `retryingConnection`, `workspaceLoaded`, auth/setup/singleUserMode/loginMessages/currentUser state, theme application, `setOnUnauthorizedHandler`, `bootstrapSession`, `handleAuthenticated`, `handleLogout`, `handleAccountDeleted` (receiving `loadWorkspaceData` and `onUnauthorizedReset` via stable refs/callbacks).
- **Lifted Modal Host (`frontend/src/components/CampaignModalsHost.tsx`):**
  - Consolidates all lifted campaign & workspace modals (`StoryModal`, `ChapterCreateModal`, `ExportCampaignModal`, `WorldInspectorModal` preserving `key={buildWorldInspectorModalKey(bundle.campaign.id, campaignWorldSheetTab)}`, `AddCampaignCharacterModal`, `PartyManagementModal`, `AppModals`, `NotesFlyout`) and computes `storyBadgeStats` / `liftedCodexCharacters` if appropriate within `src/components/`.
- **`frontend/src/App.tsx` (`<= 650 LOC`):** Slim `AppShell` + `App` provider wrapper composing the hooks in acyclic order, `AppSidebar`, `HomeScreen` / `ChatStage` / `LiveInspector`, `CampaignModalsHost`, and root status screens (`ServerUnreachableScreen`, `AuthScreen`, `InitialSetupScreen`, `NavigationGuardModal`, `PwaUpdateBanner`).

### FR-5: Unit Tests, Baseline Ratchet & Architecture Docs
1. **New Unit & SSR Tests:**
   - Add `frontend/src/components/chat/__tests__/turnPipelineUiDecomposition.test.tsx` testing `turnCardHelpers`, `composerHelpers`, `chatStageHelpers`, and `appShellHelpers` (`buildWorldInspectorModalKey`, `buildMechanicsGuideFocusRequest`, `computeCampaignActiveCharacterIds`), plus SSR render parity across `TurnCard`, `ChatComposer`, `ChatStage`, and `CampaignModalsHost` (checking exact key/DOM/class preservation).
2. **Baseline Ratchet & Verification Gate:**
   - Run `backend/.venv/bin/python scripts/check_code_budgets.py --ratchet` and verify `App.tsx`, `ChatStage.tsx`, `ChatComposer.tsx`, and `TurnCard.tsx` are completely removed from `scripts/code_budget_baseline.json`, with `check_code_budgets.py --strict-ratchet` passing `0` violations and untouched grandfathered baseline files (`ContextHealthModal.tsx`, `WorldCodexTab.tsx`, etc.) remaining unaltered.
   - Regenerate `docs/architecture/` via `backend/.venv/bin/python scripts/generate_arch_docs.py` and verify `--check`, `npm --prefix frontend run arch:check`, `css:audit`, `mechanics:check`, `build`, `vitest`, and backend `ruff`/`tach`/`pytest`.

---

## 4. Acceptance Criteria

1. `frontend/src/App.tsx` (`<= 650 LOC`), `frontend/src/components/ChatStage.tsx` (`<= 700 LOC`), `frontend/src/components/chat/ChatComposer.tsx` (`<= 550 LOC`), `frontend/src/components/chat/TurnCard.tsx` (`<= 550 LOC`), and every new/modified `.ts`/`.tsx` file are strictly `<= 800 LOC`.
2. `scripts/code_budget_baseline.json` contains zero entries for `App.tsx`, `ChatStage.tsx`, `ChatComposer.tsx`, `TurnCard.tsx`, or any newly created file, and `--strict-ratchet` passes.
3. All existing named exports (`App`, `ChatStage`, `TurnCard`, `TurnCardProps`, `ChatComposer`, `ChatComposerProps`, `ChatComposerGmProps`, plus `ChatStageProps` in `chatHelpers.tsx` and untouched modal types) resolve cleanly with zero breaking imports.
4. Full verification suite passes inside `.worktrees/frontend-app-shell-and-chat-decomposition`:
   - `npm --prefix frontend run mechanics:check`
   - `npm --prefix frontend run arch:check`
   - `npm --prefix frontend run css:audit`
   - `npm --prefix frontend run build`
   - `npm --prefix frontend test`
   - `backend/.venv/bin/python scripts/check_code_budgets.py --check` and `--strict-ratchet`
   - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
   - Backend `ruff`, `tach`, and `pytest` pass with zero regressions.
