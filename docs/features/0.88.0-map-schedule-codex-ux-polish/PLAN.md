---
feature: map-schedule-codex-ux-polish
target_version: 0.88.0
document_type: plan
status: completed
last_updated: 2026-12-05
---

# Implementation Plan — Map, Schedule, Codex & Party Location UX Polish

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/map-schedule-codex-ux-polish` (`feat/map-schedule-codex-ux-polish`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before editing production code

---

## Stage 1: Backend NPC Party Location Override & Frontend API Client (#7)
*(All budget-constrained files stay under CI ceilings: `crud_and_state.py` untouched at `1,228 / 1,252 LOC`; `spatial_routes.py` `471 → ~505 / 800 LOC`; `overrides.py` `673 → ~765 / 800 LOC`; `useCampaignTurnActions.ts` refactored via `runCampaignAction` helper to stay `<= 1,076 LOC`.)*
- [x] Extend `backend/app/routers/campaign_routes/schemas_and_gate.py`:
  - Add `PartyLocationOverrideRequest(location_id: str)`
- [x] Extend `backend/app/db/repos/campaign_spatial/overrides.py`:
  - Add `CantinaRepository.override_party_location(campaign_id, party_id, location_id, *, owner_id=None) -> CampaignStateBundle` (`<= 95 LOC`):
    - Validate campaign, active leaf turn, party existence (`KeyError` if absent), non-Player-Party (`USER_PARTY_MEMBER_ID` in `member_ids` → `ValueError`), and target location belonging to `campaign.world_id` (`ValueError`)
    - Enforce Player-Mode reachability (`not unlock_lore` + target not in `self._resolve_player_reachable_ids(...)` → raise `ForbiddenMovementPlanError`)
    - Return current `get_campaign_state_bundle` as a clean no-op if `party.location_id == target_loc.id`
    - Otherwise atomically update `party.location_id` and every member's `character_states.current_location_id` on the leaf turn, reset moved members' `physical_stance` / `physical_context` via `resolve_post_turn_physical_state(..., location_changed=True, time_elapsed_minutes=0)` and clear `join_meta.arrival_cue_pending` when moving away from `join_location_id`, re-anchor `party.movement_plan` via `reroute_movement_plan_after_relocation(..., player_location_id=active_location_id)` (clearing `in_transit`, pausing on scene if relocated to `active_location_id`), and preserve all members' solo plans in `"paused_in_npc_party"`
- [x] Expose `POST /api/campaigns/{campaign_id}/parties/{party_id}/location-override` (`override_campaign_party_location`) in `backend/app/routers/campaign_routes/spatial_routes.py` (mapping `KeyError` → `404`, `ForbiddenMovementPlanError` → `403`, `ValueError` → `422` with static detail messages, never `str(exc)`), and re-export `PartyLocationOverrideRequest` + `override_campaign_party_location` in `backend/app/routers/campaign_routes/__init__.py` and `backend/app/routers/campaigns.py`
- [x] Add `api.overridePartyLocation(campaignId, partyId, locationId)` in `frontend/src/api/campaigns.ts`
- [x] Refactor repeated `try/catch/setStreamError` wrappers in `frontend/src/hooks/useCampaignTurnActions.ts` into a shared `runCampaignAction` helper and add `handleOverridePartyLocation(partyId, locationId)` (keeping file `<= 1,076 LOC`)
- [x] Add backend unit/API tests in `backend/tests/test_parties.py` covering NPC party relocation, plan re-anchoring, paused personal schedule preservation, physical stance/join_meta reset, same-room no-op, Player-Mode secret rejection (`403`), missing party (`404`), and Player-Party rejection (`422`)
- [x] Verify Stage 1: `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check` and `.venv/bin/pytest tests/test_parties.py`

---

## Stage 2: Global Button Primitives, `MapLocationPickerModal` & Routine/Schedule Styling (#2, #3)
- [x] Define global button primitives in `frontend/src/styles/01-base-and-shell.css`:
  - `.btn-primary` (cyan accent matching `.btn-cyan`), `.btn-secondary`, `.btn-sm`, `.btn-xs`, and `.icon-btn-sm`
- [x] Split `.map-picker-*` rules out of `13b-spatial-consistency-and-routines.css` into `frontend/src/styles/13c-map-location-picker.css` (registered after `13b` and before `14a` / `15-responsive.css` in `frontend/src/styles.css`, and added to `expectedOrder` in `modalsCodexAndStylesDecomposition.test.tsx`) so every CSS partial remains comfortably below `1,200 LOC`
- [x] Update `frontend/src/components/map/MapLocationPickerModal.tsx` & `13c-map-location-picker.css`:
  - Portal modal to `document.body` (when `typeof document !== "undefined"`)
  - Replace `modal-card` with `modal-panel`, add `ref={pickerDialogRef}` + `tabIndex={-1}`, and wire `useModalDialog({ isOpen, onClose: requestClose, dialogRef: pickerDialogRef })`
  - Add `.btn` alongside `.btn-primary`/`.btn-secondary`/`.btn-sm` on footer buttons, set `useOverlayBackHandler` `priority: 20`, replace hardcoded `#0b0e14` with `var(--bg-deep)`, and set `.map-picker-backdrop { z-index: calc(var(--z-modal) + 200); }` (`1200`)
  - Add optional `confirmLabel?: string`, `warningBanner?: React.ReactNode`, and `disallowOriginConfirmation?: boolean`
  - Enforce `canConfirmSingle(locId)` across **all 4 confirm paths** (footer Confirm button, global `Enter` keydown, search input `Enter`, and canvas double-click) and display `"Already here — select another location"` when the origin room is highlighted under `disallowOriginConfirmation`
- [x] Restyle `RoutineStopsEditor.tsx`, `RouteStopsTable.tsx`, `ScheduleEditor.tsx`, `ScheduleStatusStrip.tsx`, `CampaignCharacterScheduleTab.tsx`, and `13b-spatial-consistency-and-routines.css` (+ mobile rules in `15-responsive.css`):
  - Fix `.routine-days-select` padding (`padding: 4px 8px`) and standardize all Routine & Route inline controls to uniform `30px` height (`padding: 4px 8px`, `font-size: 0.74rem`, `line-height: 1.25`)
  - Align `.routine-stop-row` / `.routine-add-stop-row` via CSS Grid (collapsing cleanly at `@media (max-width: 620px)`), make `.schedule-dest-btn` full-cell width, and visually separate `.routine-add-block`
  - Add `.btn` base classes to `RouteStopsTable` / `ScheduleEditor` action buttons, add `background: var(--rose-bg-subtle);` + hover state to `.btn-danger-subtle`, fix `"Discard & Open"` in `CampaignCharacterScheduleTab.tsx:122` to `btn btn-danger btn-sm`, match `.schedule-editor` / `.schedule-section` surfaces to `.codex-section-card`, and polish `.btn-ai-assist` + `.schedule-loc-pill--interactive`
- [x] Verify Stage 2: `npm --prefix frontend run css:audit`

---

## Stage 3: Unified Dirty-Close Guards & Codex → Map Return Navigation (#1, #4)
- [x] Update `frontend/src/components/SpatialTopologyView.tsx` & `frontend/src/components/map/view/useTopologyPreviewsAndPersistence.ts`:
  - Add `onDirtyChange?: (dirty: boolean) => void` emitted from `effectiveDirty`
  - Update `handleCloseClick` to delegate to `(onRequestClose ?? onClose)?.()` without `window.confirm` whenever `onRequestClose` is provided
- [x] Update `frontend/src/components/LiveInspector.tsx`:
  - Track `fullMapDirty` from `SpatialTopologyView.onDirtyChange` (reset to `false` on close)
  - Add `fullMapDialogRef` + `useModalDialog({ isOpen: showFullMap, onClose: requestFullMapClose, dialogRef: fullMapDialogRef })`
  - Wire `useOverlayBackHandler` (`id: "fullscreen-map-modal"`, `priority: 5`, `isDirty: fullMapDirty`, `guard`, `onClose: forceCloseFullMap`), pass **both** `onClose={requestFullMapClose}` and `onRequestClose={requestFullMapClose}` to `SpatialTopologyView` (preserving toolbar `X`), wire backdrop `onClick={requestFullMapClose}`, and defer `onOpenMechanicsHelp(topicId)` via `pendingFullMapAfterCloseRef` executed inside `forceCloseFullMap` (cleared on cancel)
- [x] Update `frontend/src/components/world/codexCharacter/CampaignCharacterScheduleTab.tsx`:
  - Bubble `onDirtyChange` up to `WorldInspectorModal`, add unmount cleanup `useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])`, reset `confirmLeaveForParty` on `character.id` change, and keep `ScheduleEditor` mounted via CSS `display: none` when `!isActive` instead of returning `null`
- [x] Update `frontend/src/components/world/inspector/useWorldInspectorState.ts`, `WorldInspectorBaseAndMapTabs.tsx`, `WorldInspectorModal.tsx`, `WorldCodexTab.tsx`, `CodexDetailPane.tsx`, and `CodexCharacterDetail.tsx`:
  - Track `campaignMapDirty` & `codexScheduleDirty` in `effectiveIsDirty`
  - Pass `{ ...mapFocusTarget, highlightCharacterId: record.id }` from `CampaignCharacterScheduleTab.onClickCurrentLocation` (`CodexCharacterDetail.tsx`)
  - Resolve `mapReturnContext: { fromTab: "codex"; label: string } | null` centrally in `useWorldInspectorState` for all Codex → Map jumps (`onFocusCharacterOnMap` via `characterNameMap`, `onOpenOnMap` via `effectiveLocations`/`effectiveContainers`)
  - Register `useOverlayBackHandler({ id: "world-sheet-map-return", isOpen: activeTab === "map" && Boolean(mapReturnContext), priority: 10, onClose: handleReturnToCodex })`
  - Render `.world-map-return-bar` (`← Return to <label>`) inside `WorldInspectorMapTab` right above `<SpatialTopologyView>` when `mapReturnContext` is active; clear `mapReturnContext` on return, manual `onSelectTab`, `handleOpenInternalMechanicsHelp`, and modal close

---

## Stage 4: Character & Persona Dossier Pill Sizing & 3-Line Ordering (#5, #6)
- [x] Fix `frontend/src/styles/12b-codex-character-and-mechanics.css` & `12a-world-codex-browser.css`:
  - Change `.codex-location-pill-btn { font: inherit; }` to `font-family: inherit`
  - Enforce uniform pill sizing (`font-size: 0.7rem; font-weight: 600; line-height: 1.25; padding: 3px 8px; min-height: 22px`) across `.codex-char-header` (`.badge`, `.party-pill`, `.codex-tag-chip`) and normalize `CampaignCharacterStateTab`'s status strip pills
  - Differentiate Lines 1–3 by tone (Line 1 semantic accents, Line 2 neutral muted, Line 3 softer `.codex-tag-chip`)
- [x] Extract **`frontend/src/components/world/codexCharacter/CodexDossierHeader.tsx`** (`<= 140 LOC`) and wire into `CodexCharacterDetail.tsx` (`1,197 → ~1,100 / 1,203 LOC`):
  - Reorder Character header into 3 collapsible rows:
    - Line 1: Role, `CharacterLocationPill`, optional Party pill, Temperament
    - Line 2: Demographics (`species`, `sex`, `pronouns`, `Age: ...`)
    - Line 3: Descriptive tags (`record.tags`, keeping `.codex-char-header-tags`)
  - Reorder Player Persona header to match (Line 1: `Player Persona`; Line 2: Demographics; Line 3: `persona.tags`, keeping `.codex-char-header-tags`)

---

## Stage 5: Full-Parity Map Picker Relocation in Party Management & Codex Current (#7)
- [x] Update `frontend/src/components/CampaignModalsHost.tsx`:
  - Pass `onOverrideLocation={turnActions.handleOverrideLocation}` and `onOverridePartyLocation={turnActions.handleOverridePartyLocation}` into `PartyManagementModal`
- [x] Update `frontend/src/components/party/usePartyManagementState.ts`, `PartyManagementModal.tsx`, `PlayerPartySection.tsx`, `NpcPartiesSection.tsx`, and `SoloCharactersSection.tsx`:
  - Remove obsolete `moveTargets`, `setMoveTargets`, `getMoveTarget`, and 1-arg `handleRelocateChar` state/props
  - Replace all character relocation `<select>` + `Move` controls with a 1-step `"Move…"` trigger opening a shared `MapLocationPickerModal` (`confirmLabel="Move Here"`, `disallowOriginConfirmation`, party-leave `warningBanner` when relocating an individual party member)
  - Add 1-step `"Move Party"` map-picker buttons on the Player Party card (strictly when `playerParty !== null`, calling `onOverrideLocation(locId, { move_mode: "party" })`) and on every NPC Party card (calling `onOverridePartyLocation(party.id, locId)`)
  - Wire `onPickLocation` into `NpcPartiesSection`'s "Create NPC Party" `RoutineStopsEditor`
  - Register `useOverlayBackHandler({ id: "party-management-modal", isOpen, priority: 0, onClose })`, route backdrop `onClick`, header `X`, and `useModalDialog.onClose` through `requestClose`, and set `disableEscape: busyAction || pickerOpen` on `PartyManagementModal`'s `useModalDialog` (`PartyManagementModal.tsx <= 350 LOC`)
- [x] Extract **`frontend/src/components/world/codexCharacter/CampaignCharacterRelocateRow.tsx`** (`<= 100 LOC`), wire into `CampaignCharacterStateTab.tsx` (`1,076 → ~1,030 / 1,091 LOC`), and ensure `CodexDetailPane.tsx` passes `scheduleContext` + `onScheduleDirtyChange` + map-picker topology props (`containers`, `edges`, `revealedEdgeIds`, `visitedLocationIds`, `activeLocationId`) in **both** `isGlobalSearchMode` (`L329-363`) and `activeSection === "major_characters"` (`L487-525`):
  - Replace the `"Relocate Character (Override)"` `<select>` + `Move` row in `CampaignCharacterStateTab` with the same 1-step `"Move…"` `MapLocationPickerModal` workflow (showing party-leave warning when `partyRole` is active)

---

## Stage 6: Tests, Verification Matrix, Architecture Docs & Wiki Plan
- [x] Add/update frontend Vitest specs in `frontend/src/components/__tests__/`:
  - Update `partyUi.test.tsx` (replace old `.party-relocate-select` assertion with 1-step `"Move…"` map-picker triggers + `"Move Party"` controls)
  - Update `modalsCodexAndStylesDecomposition.test.tsx` (`expectedOrder` including `13c-map-location-picker.css` + shell caps verification)
  - Add `mapScheduleCodexUxPolish.test.tsx` & update `scheduleRefinementUi.test.tsx` covering:
    - Character & Persona 3-line pill ordering & uniform CSS pill sizing contract
    - `MapLocationPickerModal` `.modal-panel` + `.btn` classes, `confirmLabel`, `warningBanner`, and `disallowOriginConfirmation` enforcement
    - Codex → Map return context & `.world-map-return-bar` (`← Return to ...`)
    - `CampaignCharacterScheduleTab` mounted subtab & `CampaignCharacterRelocateRow` 1-step map picker relocation
- [x] Run full verification suite inside `.worktrees/map-schedule-codex-ux-polish/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] Check `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`spatial-parties`, `inspector-world-codex`) and update relocation wording + `npm --prefix frontend run mechanics:export` + `mechanics:check`

---

## Planned `../cybercantina-wiki` Updates (Apply at Merge Time)
- [x] **`Live-Inspector-Map-and-Timeline.md`**: Update manual character/party relocation documentation (1-step Map Location Picker for solo characters, Player Party, and NPC Parties; Codex → Map `← Return to ...` / Browser Back navigation; Character Dossier 3-line header badges; unsaved-changes guard on campaign map & schedule edits).
- [x] **`Playing-Directing-and-Mechanics.md`**: Update party & NPC relocation instructions to reflect `"Move Party"` and 1-step `"Move…"` map-picker relocation (including Player-Mode reachability filtering and automatic party removal when moving a single member).
- [x] **`First-Campaign-and-Interface-Tour.md`**: Update Character Dossier & Party Management UI descriptions for the 3-line badge layout, Schedule tab layout, and map-picker relocation buttons.
