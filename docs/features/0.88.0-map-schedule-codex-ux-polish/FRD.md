---
feature: map-schedule-codex-ux-polish
target_version: 0.88.0
document_type: frd
status: completed
last_updated: 2026-12-05
---

# Feature Requirements Document (FRD)
## Map, Schedule, Codex & Party Location UX Polish

**Status:** Completed (`0.88.0`)

---

## 1. Problem Statement

Seven interrelated UX and visual defects affect campaign map editing, off-screen routine/route authoring, Codex navigation, Character Dossier headers, and manual character/party relocation:

1. **Silent discard on backdrop click / close during campaign map & schedule editing:**
   - In `WorldInspectorModal` (`mode === "campaign"`), `WorldInspectorMapTab` passes `onChangeGraph={undefined}` so `SpatialTopologyView` tracks edits in private `internalDirty` state without bubbling dirtiness up to `WorldInspectorModal.effectiveIsDirty`. Clicking the backdrop, header `X`, `Escape`, or Browser Back silently discards unsaved map edits.
   - In `LiveInspector`'s full-screen map modal, the backdrop (`onClick={closeFullMap}`), `useOverlayBackHandler` (no `isDirty`/`guard`), missing `useModalDialog` `Escape`/focus handling, and `?` help handoff (`closeFullMap()`) bypass dirty confirmation altogether, while `useTopologyPreviewsAndPersistence.ts` falls back to a native `window.confirm` on the toolbar close button.
   - `CampaignCharacterScheduleTab` tracks `hasUnsavedChanges` locally without propagating it to `WorldInspectorModal.effectiveIsDirty`, and returns `null` when `!isActive`, losing unsaved schedule edits on subtab switches and bypassing `NavigationGuardModal` on modal close.
2. **Unstyled `MapLocationPickerModal` and missing button primitives:**
   - `MapLocationPickerModal.tsx` mounts with nonexistent `className="modal-card map-picker-modal"` (instead of `.modal-panel`), an undefined `icon-btn-sm` close button, and footer buttons using `btn-secondary btn-sm` / `btn-primary btn-sm` without base `.btn`. Neither `.btn-primary`, `.btn-secondary`, `.btn-sm`, `.btn-xs`, nor `.icon-btn-sm` is defined in `frontend/src/styles/`, leaving ~60 components partially unstyled and the location picker visually broken.
   - `.map-picker-canvas-wrap` hardcodes `#0b0e14`, and `MapLocationPickerModal` renders inline without `createPortal(..., document.body)`, without `useModalDialog`, and at `useOverlayBackHandler` `priority: 0` instead of portaling above parent modals.
3. **Unstyled Routine/Schedule tab & mismatched field heights:**
   - `.routine-days-select` (`13b-spatial-consistency-and-routines.css`) omits a `padding` override and inherits `.field-select`'s `8px 11px` padding, towering above adjacent `4px`-padded time, location, and activity inputs.
   - Routine rows use `flex-wrap` with no column alignment, inline ad-hoc button paddings, unstyled `icon-btn-sm` / `btn-primary` / `btn-secondary` / `btn-sm` controls in `RouteStopsTable.tsx` and `ScheduleEditor.tsx`, and surface tokens inconsistent with `.codex-section-card`.
   - `CampaignCharacterScheduleTab.tsx` (`"Discard & Open"`) mixes `btn-primary` + `btn-danger-subtle`, which would collide if `.btn-primary` provides a cyan fill.
4. **Navigating Back from Map (after Codex jump) closes the entire modal:**
   - Clicking a `CharacterLocationPill` (`onFocusCharacterOnMap`), Schedule `Current Location` pill, or `CodexLocationDetail` "Open on Map" button (`onOpenOnMap`) switches `WorldInspectorModal`'s `activeTab` to `"map"` without pushing an overlay return step or recording a return target, so Browser Back dismisses the entire `campaign-world-sheet` overlay.
5. **Uneven pill sizes in Character Dossier headers & Current tab:**
   - `.codex-location-pill-btn` declares `font: inherit` in `12b-codex-character-and-mechanics.css` (after `04b`'s `.badge`), resetting `font-size` to `1rem` and `font-weight` to `400`.
   - `CodexCharacterDetail` and `CampaignCharacterStateTab` mix `.badge` (`0.72rem`), `.codex-tag-chip` (`0.68rem`), `.party-pill` (`0.64rem`), `.movement-status-badge` (`0.68rem`), and `.schedule-pill` (`0.62rem`) on shared rows.
6. **Awkward pill ordering in Character & Persona Dossier headers:**
   - Freeform `tags` appear above mechanical/campaign status badges, and status + temperament + demographics share one wrapping row, stranding `Age: 17` on an orphan line.
7. **Party Management & Codex Current relocation still uses flat `<select>` dropdowns (and leaks secrets / lacks whole-NPC-party move):**
   - `PlayerPartySection`, `NpcPartiesSection`, `SoloCharactersSection`, and `CampaignCharacterStateTab` use flat `<select>` + `Move` buttons iterating over unfiltered `locations` (leaking secret locations in Player Mode).
   - `NpcPartiesSection`'s "Create NPC Party" `RoutineStopsEditor` lacks `onPickLocation`.
   - `CodexDetailPane.tsx` omits `scheduleContext` in its `isGlobalSearchMode` character branch (`L329-363`).
   - There is no whole-party `"Move Party"` map-picker workflow for the Player Party or NPC Parties (and no backend endpoint to relocate an entire NPC party atomically).

---

## 2. Goals & Non-Goals

### Goals
1. **Unified Dirty Guards (`NavigationGuardModal`):** Protect World Sheet Map tab, Live Inspector Full-Screen Map modal (replacing `window.confirm`), and Codex Schedule tab uniformly via `NavigationGuardModal`, while keeping `ScheduleEditor` mounted across character subtab switches and resetting dirty state cleanly on unmount or character switch.
2. **Global Button Primitives & Styled Map Picker:** Define `.btn-primary` (cyan accent matching `.btn-cyan`), `.btn-secondary`, `.btn-sm`, `.btn-xs`, and `.icon-btn-sm` globally in `01-base-and-shell.css`; portal and restyle `MapLocationPickerModal` cleanly with `.modal-panel`, `useModalDialog`, semantic tokens, proper z-index (`calc(var(--z-modal) + 200)`), and relocation-ready props (`confirmLabel`, `warningBanner`, `disallowOriginConfirmation` enforced across all 4 confirm paths).
3. **Aligned, Cohesive Schedule / Routine Tab:** Standardize all Routine and Route inline controls to uniform `30px` height, align Routine rows with CSS Grid, separate the Add Stop row cleanly, and align Schedule cards/buttons with `.codex-section-card` and `.btn-*` primitives.
4. **Symmetric Codex ↔ Map Return Navigation:** Push a `world-sheet-map-return` Back-stack entry and render a `← Return to <label>` bar on all Codex → Map jumps (character pills, Schedule current location, Location/Container Open on Map) so Browser Back and the return button return to Codex while `Escape`/backdrop/`X` close the modal (with dirty guard).
5. **Uniform Dossier Pills & 3-Line Hierarchy:** Normalize pill sizing (`font-size: 0.7rem`, `min-height: 22px`, `padding: 3px 8px`) across Character headers, Player Persona headers, and the `Current` tab status strip, and adopt the 3-line header ordering (Line 1: Status/Location/Party/Temperament; Line 2: Demographics; Line 3: Descriptive Tags).
6. **Full-Parity 1-Step Map Location Picker Relocation:** Replace character relocation dropdowns in `PartyManagementModal` and `CampaignCharacterStateTab` (including Global Search Codex characters) with 1-step `"Move…"` map-picker triggers (`confirmLabel="Move Here"`), add `"Move Party"` map-picker triggers for Player Party (when `playerParty !== null`) and NPC Parties (backed by a new `POST /api/campaigns/{campaign_id}/parties/{party_id}/location-override` endpoint), wire `onPickLocation` into `NpcPartiesSection`'s party builder, and protect nested `Escape`/Back-stack handling on `PartyManagementModal`.

### Non-Goals
- Redesigning `NewCampaignModal` Turn 0 starting-location dropdowns (those stay intentionally restricted to starting locations to prevent world-topology spoilers).
- Adding drag-and-drop map editing inside `MapLocationPickerModal` (it remains a read-only selection surface).
- Changing `Escape` to step back from Map → Codex before closing `WorldInspectorModal` (settled: Browser Back and `← Return to ...` step back to Codex; `Escape`/backdrop/`X` close the modal).

---

## 3. Settled Design Decisions & Functional Requirements

### Requirement 1: Unified Unsaved-Changes Confirmation (#1)
- `SpatialTopologyView` exposes `onDirtyChange?: (dirty: boolean) => void` emitted from `effectiveDirty` whenever dirty state changes (edits, undo back to baseline, or successful save).
- `useWorldInspectorState` tracks `campaignMapDirty` and `codexScheduleDirty` and folds both into `effectiveIsDirty` (`mode === "wizard" ? true : isCampaignMode ? isDirty || campaignWorldLoreDirty || campaignMapDirty || codexScheduleDirty : isDirty`).
- `CampaignCharacterScheduleTab` stays mounted via `style={{ display: isActive ? undefined : "none" }}` when `state` is present so switching between `Bio`, `Current`, and `Schedule` preserves unsaved schedule edits without resetting or losing dirty status. An unmount cleanup effect (`useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])`) guarantees `codexScheduleDirty` clears if the user navigates away from a character dossier entirely (e.g., to Persona, Location, or Lore), and switching to another character resets `isDirty` via `ScheduleEditor`'s `currentIdentity` re-hydration.
- `LiveInspector` tracks `fullMapDirty` via `SpatialTopologyView`'s `onDirtyChange` (reset to `false` on close), adds a `fullMapDialogRef` + `useModalDialog({ isOpen: showFullMap, onClose: requestFullMapClose, dialogRef: fullMapDialogRef })`, keeps passing **both** `onClose={requestFullMapClose}` and `onRequestClose={requestFullMapClose}` to `SpatialTopologyView` (preserving the toolbar `X` button in `LiveInspector` without adding one in `WorldInspectorModal`), wires the backdrop `onClick={requestFullMapClose}`, and defers `onOpenMechanicsHelp(topicId)` via a pending-action ref until `forceCloseFullMap` commits (cleared if the user clicks "Stay" in `NavigationGuardModal`).
- `useTopologyPreviewsAndPersistence.ts:handleCloseClick` invokes `(onRequestClose ?? onClose)?.()` without native `window.confirm` whenever `onRequestClose` is provided.

### Requirement 2: Global Button Primitives & `MapLocationPickerModal` Polish (#2)
- Define in `frontend/src/styles/01-base-and-shell.css`:
  - `.btn-primary`: cyan accent matching `.btn-cyan` (`background: var(--cyan-bg)`, `border-color: var(--cyan-border)`, `color: var(--cyan-fg-bright)`, hover/focus states).
  - `.btn-secondary`: neutral surface matching `.btn` (`background: var(--bg-card)`, `border-color: var(--border-subtle)`, `color: var(--text-primary)`).
  - `.btn-sm`: compact padding (`4px 10px`), `font-size: 0.76rem`, `line-height: 1.25`.
  - `.btn-xs`: extra-compact padding (`2px 7px`), `font-size: 0.7rem`, `line-height: 1.2`.
  - `.icon-btn-sm`: `24px × 24px` centered icon button with subtle hover and `border-radius: var(--radius-sm)`.
- Add `background: var(--rose-bg-subtle);` + hover state to `.btn-danger-subtle` (`13b`), and update `CampaignCharacterScheduleTab.tsx` (`"Discard & Open"`) from `btn btn-primary btn-sm btn-danger-subtle` to `btn btn-danger btn-sm` so destructive confirmation never picks up cyan `.btn-primary`.
- In `MapLocationPickerModal.tsx`:
  - Portal modal to `document.body` (when `typeof document !== "undefined"`).
  - Use `className="modal-panel map-picker-modal"` with `ref={pickerDialogRef}`, `tabIndex={-1}`, and `useModalDialog({ isOpen, onClose: requestClose, dialogRef: pickerDialogRef })` so `Tab` trapping and `openDialogStack` sit cleanly above parent modals.
  - Use `className="btn btn-secondary btn-sm"` / `className="btn btn-primary btn-sm"` on footer actions and `className="icon-btn-sm"` on the close button.
  - Set `useOverlayBackHandler({ isOpen, onClose: onCancel, id: "map-location-picker", priority: 20 })`.
  - Support optional `confirmLabel?: string` (default `"Confirm Destination"`), `warningBanner?: React.ReactNode`, and `disallowOriginConfirmation?: boolean`. When `disallowOriginConfirmation` is `true`, enforce `canConfirmSingle(locId)` (`Boolean(locId) && locId !== safeOriginLocationId`) across **all 4 confirmation paths** (Confirm button `disabled`, global `Enter` keydown, search input `Enter`, and canvas double-click) and display `"Already here — select another location"` when the origin room is highlighted.
  - Use `var(--bg-deep)` for `.map-picker-canvas-wrap` and `z-index: calc(var(--z-modal) + 200)` (`1200`) for `.map-picker-backdrop` so it layers cleanly above `.add-char-modal-backdrop` (`1010`) and `.modal-backdrop` while staying below `.nav-guard-backdrop` (`1300`).

### Requirement 3: Routine / Schedule Tab Styling & Control Sizing (#3)
- Fix `.routine-days-select` padding (`padding: 4px 8px`) and enforce uniform `height: 30px; font-size: 0.74rem; line-height: 1.25; box-sizing: border-box;` across all inline Routine & Route controls (`.routine-time-input`, `.schedule-dest-btn`, `.routine-loc-select`, `.routine-label-input`, `.routine-days-select`, `.route-activity-input`, `.route-linger-select`, and row remove/add buttons).
- Lay out `.routine-stop-row` and `.routine-add-stop-row` with CSS Grid (`112px minmax(135px, 1.15fr) minmax(115px, 1fr) 112px auto`, collapsing cleanly at `@media (max-width: 620px)`), make `.schedule-dest-btn` `width: 100%; max-width: none; justify-content: flex-start;`, and visually separate `.routine-add-block` as an append row.
- Align `.schedule-editor` / `.schedule-section` / `.schedule-status-strip` surfaces with `.codex-section-card` (`var(--bg-panel)` / `var(--bg-card)`), ensure `RouteStopsTable` and `ScheduleEditor` buttons use `.btn`, add hover/disabled rules to `.btn-ai-assist`, and add interactive hover styling to `.schedule-loc-pill--interactive`.

### Requirement 4: Codex → Map Return Navigation (#4)
- In `useWorldInspectorState.ts`, track `mapReturnContext: { fromTab: "codex"; label: string } | null`.
- In `CodexCharacterDetail.tsx`, update `CampaignCharacterScheduleTab.onClickCurrentLocation` to pass `{ ...mapFocusTarget, highlightCharacterId: record.id }` so `WorldInspectorModal` can resolve the character name via `characterNameMap[req.highlightCharacterId]`.
- When `onOpenOnMap` (from `CodexLocationDetail`) or `onFocusCharacterOnMap` (from `CharacterLocationPill` / `CampaignCharacterScheduleTab`) jumps from Codex → Map, resolve `mapReturnContext.label` centrally in `useWorldInspectorState` (using `characterNameMap`, `effectiveLocations`, and `effectiveContainers`) and switch `activeTab` to `"map"`.
- Register `useOverlayBackHandler({ id: "world-sheet-map-return", isOpen: activeTab === "map" && Boolean(mapReturnContext), priority: 10, onClose: handleReturnToCodex })` so Browser Back steps back to Codex (keeping `WorldCodexTab` mounted and preserving character selection/subtab) instead of closing the modal.
- Render a compact `.world-map-return-bar` with a `← Return to <label>` button inside `WorldInspectorMapTab` right above `<SpatialTopologyView>` when `mapReturnContext` is active; clear `mapReturnContext` when returning, when manually switching tabs (`onSelectTab`), when jumping to Codex Mechanics (`handleOpenInternalMechanicsHelp`), or on modal close.
- Keep `Escape`, modal backdrop click, and header `X` routed to `requestClose` (closing the modal with dirty guard if dirty).

### Requirement 5 & 6: Character & Persona Dossier Pill Sizing and 3-Line Ordering (#5, #6)
- Fix `.codex-location-pill-btn { font-family: inherit; }` (removing `font: inherit` shorthand reset).
- Define a shared pill sizing contract for `.codex-char-header .badge`, `.codex-char-header .party-pill`, and `.codex-char-header .codex-tag-chip` (`font-size: 0.7rem; font-weight: 600; line-height: 1.25; padding: 3px 8px; min-height: 22px; box-sizing: border-box;`), and normalize pill sizes in `CampaignCharacterStateTab`'s status strip (`CharacterLocationPill`, `.badge`, `.party-pill`, `.movement-status-badge`, `.schedule-pill`).
- Extract the persistent header into `frontend/src/components/world/codexCharacter/CodexDossierHeader.tsx` (keeping `CodexCharacterDetail.tsx` comfortably under its `1,203 LOC` budget cap) and structure headers into 3 distinct rows (omitting Line 2 or Line 3 when empty):
  - **Character Header:**
    - Line 1 (Campaign/Status): Role badge (`Primary Character` / `Campaign Character`), `CharacterLocationPill`, optional Party pill (`player_party` / `npc_party` / `npc_leader`), Temperament badge (`temperamentMeta.label`).
    - Line 2 (Demographics): `species`, `sex`, `pronouns`, `Age: <age>` (each as `.badge.codex-badge--muted`).
    - Line 3 (Descriptive Tags): `record.tags` (`.badge.codex-tag-chip`, softer surface/border tone; keep `.codex-char-header-tags`).
  - **Player Persona Header:**
    - Line 1: `Player Persona` badge.
    - Line 2 (Demographics): `species`, `sex`, `pronouns`, `Age: <age>` (with secret lock icon when `age_is_secret`).
    - Line 3 (Descriptive Tags): `persona.tags` (`.badge.codex-tag-chip`; keep `.codex-char-header-tags`).

### Requirement 7: Full-Parity Map Location Picker Relocation (#7)
- **Backend NPC Party Move Endpoint:**
  - Add `PartyLocationOverrideRequest(location_id: str)` in `backend/app/routers/campaign_routes/schemas_and_gate.py`.
  - Add `POST /api/campaigns/{campaign_id}/parties/{party_id}/location-override` (`override_campaign_party_location`) in `backend/app/routers/campaign_routes/spatial_routes.py` (keeping `crud_and_state.py` below its `1,252 LOC` budget ceiling), mapping `KeyError` → `404`, `ForbiddenMovementPlanError` → `403`, and `ValueError` → `422` with static detail strings (never `str(exc)`), and re-export on `campaign_routes/__init__.py` and `routers/campaigns.py`.
  - Implement `CantinaRepository.override_party_location(campaign_id, party_id, location_id, *, owner_id=None)` in `backend/app/db/repos/campaign_spatial/overrides.py`:
    - Validate campaign, active leaf turn, party existence (`KeyError` if absent), non-Player-Party (`USER_PARTY_MEMBER_ID` in `member_ids` → `ValueError` / `422`), and target location belonging to `campaign.world_id` (`ValueError`).
    - Enforce Player Mode secret-location gating (`not unlock_lore` + target unreachable via `self._resolve_player_reachable_ids` → `ForbiddenMovementPlanError` / `403`).
    - If `party.location_id == target_loc.id`, return the current `CampaignStateBundle` as a clean no-op without resetting physical stance.
    - Otherwise, atomically update `party.location_id` and every member's `character_states.current_location_id` on the active leaf turn, reset moved members' `physical_stance` / `physical_context` via `resolve_post_turn_physical_state(..., location_changed=True, time_elapsed_minutes=0)` and clear `join_meta.arrival_cue_pending` when moving away from `join_location_id`, re-anchor `party.movement_plan` via `reroute_movement_plan_after_relocation(..., player_location_id=active_location_id)` (clearing `in_transit`, pausing on scene if relocated to `active_location_id`), and preserve every member's solo `movement_plan` as `"paused_in_npc_party"` (never wiping it).
  - Add `api.overridePartyLocation(campaignId, partyId, locationId)` in `frontend/src/api/campaigns.ts` and `handleOverridePartyLocation(partyId, locationId)` in `frontend/src/hooks/useCampaignTurnActions.ts` (refactoring repeated `try/catch/setStreamError` wrappers into a shared `runCampaignAction` helper so `useCampaignTurnActions.ts` stays below its `1,076 LOC` cap), wired through `CampaignModalsHost.tsx` into `PartyManagementModal`.
- **Frontend 1-Step Map Picker Relocation:**
  - Replace `[<select>] [Move]` in `PlayerPartySection`, `NpcPartiesSection`, `SoloCharactersSection`, and `CampaignCharacterStateTab` (extracted into `CampaignCharacterRelocateRow.tsx` so `CampaignCharacterStateTab.tsx` stays below its `1,091 LOC` cap) with a 1-step `"Move…"` button opening `MapLocationPickerModal` (`pickerMode="single"`, `confirmLabel="Move Here"`, `disallowOriginConfirmation={true}`, `unlockLore`, `revealedEdgeIds`, `visitedLocationIds`, `playerLocationId`). Remove obsolete `moveTargets` / `setMoveTargets` / `getMoveTarget` / 1-arg `handleRelocateChar` state and props.
  - Ensure `CodexDetailPane.tsx` passes `scheduleContext` and `onScheduleDirtyChange` in **both** `isGlobalSearchMode` (`L329-363`) and `activeSection === "major_characters"` (`L487-525`), and ensure `CampaignCharacterStateTab` receives `containers`, `edges`, `revealedEdgeIds`, `visitedLocationIds`, and `activeLocationId` cleanly in both paths.
  - When relocating an individual character who belongs to a Player or NPC party, show a `warningBanner` inside `MapLocationPickerModal` noting that moving them away from their party's room removes them from that party automatically.
  - Add `"Move Party"` map-picker buttons on the **Player Party** card (strictly when `playerParty !== null`, calling `onOverrideLocation(locId, { move_mode: "party" })`) and on each **NPC Party** card (calling `onOverridePartyLocation(party.id, locId)`).
  - Wire `onPickLocation` into `NpcPartiesSection`'s "Create NPC Party" `RoutineStopsEditor` using `PartyManagementModal`'s shared `MapLocationPickerModal` instance.
  - Register `useOverlayBackHandler` on `PartyManagementModal` (`id: "party-management-modal"`, `priority: 0`), route backdrop `onClick`, header `X`, and `useModalDialog.onClose` through `requestClose`, and pass `disableEscape: busyAction || pickerOpen` to `PartyManagementModal`'s `useModalDialog` so pressing `Escape` closes only the stacked `MapLocationPickerModal`.
