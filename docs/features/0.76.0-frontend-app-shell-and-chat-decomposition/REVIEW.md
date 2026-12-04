---
feature: frontend-app-shell-and-chat-decomposition
epic: codebase-modularization-and-budgets
github_issue: 7
target_version: 0.76.0
document_type: review
status: completed
last_updated: 2026-12-04
---

# Pre-Implementation Review — Frontend App Shell & Chat Stage Decomposition

**Epic:** [Codebase Modularization & File-Size Budgets](../../epics/codebase-modularization-and-budgets.md)  
**GitHub Issue:** [#7](https://github.com/diegolima/CyberCantina/issues/7)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Strict `dependency-cruiser` Rules (`no-hooks-to-components`, `no-types-outgoing`, `no-utils-local-upward`, `no-imports-from-app-or-main`)
- **Trap:** `frontend/.dependency-cruiser.cjs` forbids `^src/hooks/` from importing `^src/components/` **without** a `type-only` exception (`no-hooks-to-components`), forbids `^src/types/` from importing outside `^src/types/` (`no-types-outgoing`), forbids `^src/(utils|local)/` from importing `api`, `components`, `hooks`, or `providers` (`no-utils-local-upward`), and forbids anything other than `src/main.tsx` from importing `App.tsx` (`no-imports-from-app-or-main`). Specifically, `App.tsx` currently imports `countVisibleTimelines` (`components/story/branchGraphLayout`) and `buildCampaignCharacterEntries` (`components/world/codexHelpers`), which would fail `no-hooks-to-components` if moved into `src/hooks/*`. Also, grandfathered oversized modal files (`ContextHealthModal.tsx` `1,049 LOC`, `StoryChaptersTab.tsx` `993 LOC`, `WorldCodexTab.tsx` `2,419 LOC`, `WorldInspectorModal.tsx` `2,219 LOC`) cannot be edited without violating the `<= 800 LOC` cap or churning baseline entries.
- **Mitigation:**
  - Define structurally identical leaf DTO types (`CodexCharacterSubtab`, `WorldTab`, `CodexFocusRequest`, `StoryModalTab`, `PendingChapterStreamRequest`, `ContextHealthTab`, `DeleteTarget`, `SeedUpdateTarget`) in leaf `frontend/src/types/appShell.ts` (importing only from `./mechanics`, `./character`, `./persona`, `./world`, `./chapter`) and leave all 4 grandfathered modal files completely untouched.
  - Place pure shell helpers (`buildWorldInspectorModalKey`, `buildMechanicsGuideFocusRequest`, `computeCampaignActiveCharacterIds`) in `frontend/src/utils/appShellHelpers.ts` importing strictly from `../types`.
  - Keep top-level `src/hooks/useAppAuthAndBootstrap.ts`, `useWorkspaceCatalogAndNotes.ts`, and `useCampaignShellModals.ts` strictly free of `src/components/` imports; keep `countVisibleTimelines` and `buildCampaignCharacterEntries` inside `App.tsx` or `CampaignModalsHost.tsx` (`src/components/`).
  - Place chat-UI-specific hooks (`useComposerSlashAndMentions`, `useDirectorChoicesState`, `useTurnEditAndActions`, `useTurnSubmission`, `useChatStageEffects`) inside `src/components/chat/hooks/`.

### 2. `WorldInspectorModal` Remount Key & Overlay Stacking Invariant (`frontend/AGENTS.md` §6)
- **Trap:** `App.tsx` intentionally mounts `WorldInspectorModal` with `key={`${bundle.campaign.id}:${campaignWorldSheetTab}`}` so switching tabs externally remounts cleanly, while internal mechanics jumps (`handleOpenInternalMechanicsHelp` inside untouched `WorldInspectorModal.tsx:373`) mutate modal-local state without mutating `campaignWorldSheetTab`. Meanwhile, `handleOpenMechanicsGuide` in `App.tsx` must close transient overlays (`layout.closeOverlays()`, `setStoryModalTab(null)`, `setIsPartyModalOpen(false)`) before opening Codex so modals never stack.
- **Mitigation:** Keep `handleOpenMechanicsGuide` overlay-closing behavior exact in `App.tsx`, compute `buildWorldInspectorModalKey(bundle.campaign.id, campaignWorldSheetTab)` in `CampaignModalsHost.tsx`, do not touch `WorldInspectorModal.tsx`, and test `buildWorldInspectorModalKey` + `buildMechanicsGuideFocusRequest` in Stage 5 Vitest unit tests.

### 3. Existing Test Imports, CSS Audit (`0 orphan classes`) & Playwright E2E DOM Selectors
- **Trap:** 20+ existing Vitest suites import `{ ChatStage }` (with `ChatStageProps` exported from `components/chat/chatHelpers.tsx`), `{ ChatComposer, type ChatComposerProps }`, and `{ TurnCard }` directly from their original paths and assert exact SSR markup and CSS class names; `npm run css:audit` walks every non-test file under `src/` and enforces 0 orphan classes; `frontend/e2e/*.spec.ts` asserts DOM structure and text/attributes.
- **Mitigation:** Preserve original file paths and all named exports (`TurnCard`, `TurnCardProps`, `ChatComposer`, `ChatComposerProps`, `ChatComposerGmProps`, `ChatStage`, `App`), preserve all JSX DOM element types/classes/ARIA/data attributes verbatim across extracted subcomponents, and run `css:audit`, `arch:check`, `build`, and `vitest` after every stage.

### 4. Synchronous Ref Mirrors, `ChatStage` Side Effects & Escape/Outside-Click Coordination
- **Trap:** `App.tsx` relies on `campaignLoadSeqRef` to discard stale campaign bundle responses during rapid switches, and `codexFocusNonceRef` to force Codex focus updates. `ChatStage.tsx` relies on synchronous `useRef` mirrors (`stashedDraftRef`, `inputTextRef`, `activeSlashRef`, `handleCancelEditRef`), shared element refs (`composerBarRef`, `narratorBtnRef`, `exitsBtnRef`, `textareaRef`, `turnFeedRef`, `gmDrawerRef`), the `L250-L500` side-effect block (`useOverlayBackHandler` mounts, GM Talk click-outside/Escape, World Clock advance flash, arrival/chapter resets, `scrollTargetTurn`, `focusComposerNonce`), `useMagicWand`, and the unified composer Escape/outside-click listener (`L645-L690`).
- **Mitigation:** Keep `campaignLoadSeqRef` and `codexFocusNonceRef` inside `useCampaignShellModals.ts`; extract the `L250-L500` effects cleanly into `useChatStageEffects.ts` in `src/components/chat/hooks/`; keep `useMagicWand` and the unified composer Escape/outside-click `useEffect` in `ChatStage.tsx`; keep synchronous ref assignments (`inputTextRef.current = inputText`, `activeSlashRef.current = activeSlash`, `handleCancelEditRef.current = ...`) intact; and enforce exact acyclic hook order inside `ChatStage.tsx`.

### 5. Controlled Input, Cursor Position & Popover Dismissal Timing
- **Trap:** `ChatComposer` slash/mention pickers read cursor `selectionStart` inside `onChange` and call `e.preventDefault()` on `onMouseDown` (for picker buttons/popover triggers) so the textarea never blurs before selection completes or toggles re-open on mousedown-vs-click.
- **Mitigation:** Move `ComposerInputArea`, `ComposerFooterControls`, and `ComposerRoutingAndSubmitControls` JSX verbatim without altering event binding types (`onChange`, `onClick`, `onSelect`, `onKeyUp`, `onKeyDown`, `onMouseDown`, refs) or controlled value bindings.

### 6. Footer & File-Size Budget Discipline (`<= 800 LOC`)
- **Trap:** `ChatComposer.tsx`'s footer (`L1047–L1686`) alone is `639 LOC`, and stuffing multiple drawers/hooks into one extracted file risks pushing a new file close to or past `800 LOC`; or editing grandfathered files (`useCampaignTurnActions.ts`, `useGmTalk.ts`, `ContextHealthModal.tsx`, `WorldInspectorModal.tsx`, `WorldCodexTab.tsx`, `StoryChaptersTab.tsx`) violates non-goals and breaks baseline tightening.
- **Mitigation:** Split `ChatComposer.tsx`'s footer cleanly into `ComposerFooterControls.tsx` (left cluster: GM Talk, Narrator, Search, Exits, Choices) and `ComposerRoutingAndSubmitControls.tsx` (right cluster: Routing mode/override, Dice toggle, Cancel/Stop/Send), target `<= 550–650 LOC` per extracted file, leave all grandfathered files untouched, and verify with `check_code_budgets.py --ratchet` and `--strict-ratchet`.

### 7. Acyclic Hook Initialization Order in `App.tsx`
- **Trap:** Naive splitting of `App.tsx` could create mutual circular dependencies between `auth/bootstrap` (`bootstrapSession` calling `loadWorkspaceData` and resetting campaign state on 401), `workspace catalog` (`handleConfirmDelete` resetting active campaign and `loadWorkspaceData` opening initial route campaign), and `campaign shell` (`handleCloseCampaign`, `isStreaming` guards).
- **Mitigation:** Initialize `App.tsx` hooks in strict bottom-up acyclic order:
  1. `useCampaignShellModals` (depends only on `nav`; exposes `bundle`, `campaignWorld`, `campaignCharacter`, `openCampaignById`, `handleCloseCampaign`, `resetCampaignUiState`, modal state/setters).
  2. `useCampaignTurnActions` (existing untouched hook taking `{ bundle, setBundle, setCampaignWorld }`).
  3. `useResponsiveCampaignLayout` + `useOverlayBackHandler` + `handleOpenMechanicsGuide`.
  4. `useWorkspaceCatalogAndNotes` (takes `isStreaming`, `bundle`, `openCampaignById`, `onActiveCampaignDeleted` callback).
  5. `useAppAuthAndBootstrap` (takes `loadWorkspaceData` and `onUnauthorizedReset` via latest-ref callbacks so `setOnUnauthorizedHandler` and `bootstrapSession` never suffer circular hook parameters or stale closures).
