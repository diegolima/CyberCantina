---
feature: map-schedule-codex-ux-polish
target_version: 0.88.0
document_type: review
status: completed
last_updated: 2026-12-05
---

# Pre-Implementation Architectural Review
## Map, Schedule, Codex & Party Location UX Polish

---

## Traps, Edge Cases & Planned Mitigations

### 1. Zero-Headroom CI Code-Size Budgets & Decomposed Shell Caps
- **Trap:** `scripts/check_code_budgets.py` and `frontend/src/components/__tests__/modalsCodexAndStylesDecomposition.test.tsx` (`L435-527`) enforce strict LOC caps with near-zero headroom on several files this feature touches:
  - `frontend/src/hooks/useCampaignTurnActions.ts`: `1,076 / 1,076 LOC` (0 headroom)
  - `frontend/src/components/world/CodexCharacterDetail.tsx`: `1,197 / 1,203 LOC` (6 LOC headroom)
  - `frontend/src/components/world/codexCharacter/CampaignCharacterStateTab.tsx`: `1,076 / 1,091 LOC` (15 LOC headroom)
  - `backend/app/routers/campaign_routes/crud_and_state.py`: `1,228 / 1,252 LOC` (24 LOC headroom)
  - `frontend/src/styles/13b-spatial-consistency-and-routines.css`: `1,133 / 1,200 LOC` (67 LOC headroom)
  - `modalsCodexAndStylesDecomposition.test.tsx` (`L445-475`) asserts an exact `expectedOrder` array for `styles.css` partials plus shell caps (`PartyManagementModal <= 350`, `WorldCodexTab <= 350`, `WorldInspectorModal <= 450`).
- **Mitigation:**
  - Consolidate repeated `try/catch/setStreamError` blocks in `useCampaignTurnActions.ts` into a shared `runCampaignAction` helper so adding `handleOverridePartyLocation` reduces net LOC (`<= 1,076`).
  - Place `override_campaign_party_location` (`POST /api/campaigns/{campaign_id}/parties/{party_id}/location-override`) in `backend/app/routers/campaign_routes/spatial_routes.py` (`471 / 800 LOC`) rather than `crud_and_state.py`, and re-export on `campaign_routes/__init__.py` and `routers/campaigns.py`.
  - Extract `CodexDossierHeader.tsx` from `CodexCharacterDetail.tsx` and `CampaignCharacterRelocateRow.tsx` from `CampaignCharacterStateTab.tsx`, shrinking both grandfathered files while keeping all new components `<= 200 LOC`.
  - Keep `override_party_location` in `backend/app/db/repos/campaign_spatial/overrides.py` (`673 / 800 LOC`) `<= 95 LOC` by reusing `self._resolve_player_reachable_ids(...)` (from `CampaignPartiesMixin`) and `ForbiddenMovementPlanError`.
  - Split `.map-picker-*` rules out of `13b` into `frontend/src/styles/13c-map-location-picker.css` (imported right after `13b` and before `14a`/`15-responsive.css` in `styles.css`) and update `expectedOrder` in `modalsCodexAndStylesDecomposition.test.tsx`.

### 2. Global Button Primitives & Destructive Color Collision
- **Trap A (Blast Radius):** ~60 existing components already emit `btn-primary`, `btn-secondary`, `btn-sm`, `btn-xs`, or `icon-btn-sm`. Adding unlayered or high-specificity rules could clobber `.btn-amber`, `.btn-danger`, `.btn-purple`, or `.btn-danger-subtle`.
- **Trap B (`CampaignCharacterScheduleTab.tsx:122` Collision):** The `"Discard & Open"` button currently uses `className="btn btn-primary btn-sm btn-danger-subtle"`. Because `.btn-danger-subtle` only sets `color` and `border-color` (no `background`), pairing it with cyan `.btn-primary` would give a destructive button a cyan background!
- **Mitigation:**
  - Define `.btn-primary` (cyan accent matching `.btn-cyan`), `.btn-secondary`, `.btn-sm`, `.btn-xs`, and `.icon-btn-sm` cleanly in `01-base-and-shell.css` without `!important`.
  - Add `background: var(--rose-bg-subtle);` + hover state to `.btn-danger-subtle` in `13b`, and change `CampaignCharacterScheduleTab.tsx:122` to `className="btn btn-danger btn-sm"`.
  - Verify `npm --prefix frontend run css:audit` reports 0 orphan classes and 0 unguarded variables.

### 3. `z-index` Stacking Inversion & Nested `Escape` / Focus Trapping for `MapLocationPickerModal`
- **Trap A (`z-index` Inversion):** `00-tokens.css` defines `--z-modal: 1000`, whereas `.add-char-modal-backdrop` (`07b:274`) uses `calc(var(--z-modal, 1000) + 10)` (`1010`), `.seed-update-modal-backdrop` uses `1250`, and `.nav-guard-backdrop` uses `1300`. Setting `.map-picker-backdrop` to `var(--z-modal)` (`1000`) would trap the map picker *behind* `AddCampaignCharacterModal` when picking routine stops inside `ScheduleEditor`!
- **Trap B (Missing `useModalDialog` Focus Trap & Nested `Escape`):** `MapLocationPickerModal` currently renders inline without `createPortal`, without `useModalDialog` (`openDialogStack` + `Tab` focus trap), and at `useOverlayBackHandler` `priority: 0`, while `PartyManagementModal` (`usePartyManagementState.ts`) lacks `useOverlayBackHandler` and routes `Escape` directly to `onClose`.
- **Trap C (4-Path `disallowOriginConfirmation` Bypass):** Disabling only the footer Confirm `<button>` when `selectedSingleLoc.id === safeOriginLocationId` would still let the user relocate to the same room via global `Enter` (`L304-313`), search input `Enter` (`L352-358`), or canvas double-click (`L457-463`).
- **Mitigation:**
  - Set `.map-picker-backdrop { z-index: calc(var(--z-modal) + 200); }` (`1200`), keeping it above `AddCampaignCharacterModal` (`1010`) and `.modal-backdrop` (`50`) while below `NavigationGuardModal` (`1300`).
  - Portal `MapLocationPickerModal` to `document.body`, register `useOverlayBackHandler` at `priority: 20`, and wire `useModalDialog({ isOpen, onClose: requestClose, dialogRef: pickerDialogRef })` (keeping `Enter`-only handling in the picker's keydown listener).
  - Register `useOverlayBackHandler({ id: "party-management-modal", isOpen, priority: 0, onClose })` in `usePartyManagementState.ts`, route `PartyManagementModal`'s backdrop `onClick`, header `X`, and `useModalDialog.onClose` through `requestClose`, and pass `disableEscape: busyAction || pickerOpen` to `useModalDialog`.
  - Enforce `canConfirmSingle(locId)` (`Boolean(locId) && (!disallowOriginConfirmation || locId !== safeOriginLocationId)`) across **all 4 single-mode confirm paths** (Confirm button, global `Enter`, search `Enter`, canvas double-click) and display `"Already here — select another location"` when the origin room is highlighted under `disallowOriginConfirmation`.

### 4. `CodexDetailPane` Global Search Parity & `CampaignCharacterScheduleTab` Unmount Cleanup
- **Trap A (`isGlobalSearchMode` Missing Context):** `CodexDetailPane.tsx` renders `<CodexCharacterDetail>` in two branches (`isGlobalSearchMode` at `L329-363` and `activeSection === "major_characters"` at `L487-525`). Currently `isGlobalSearchMode` omits `scheduleContext`, so characters opened via Global Codex Search would lack `ScheduleEditor` context and `Current` tab map-picker context.
- **Trap B (Stuck-Dirty on Unmount):** Keeping `ScheduleEditor` mounted via `display: none` preserves edits across `Bio`/`Current`/`Schedule` subtabs, and switching to another character re-hydrates `ScheduleEditor` (`onDirtyChange(false)`). However, switching from a dirty Character Schedule to a Player Persona, Location, or Lore entry **unmounts** `CampaignCharacterScheduleTab` without `ScheduleEditor` emitting `onDirtyChange(false)`, leaving `WorldInspectorModal.codexScheduleDirty` stuck `true`.
- **Mitigation:**
  - Pass `scheduleContext` and `onScheduleDirtyChange` to `<CodexCharacterDetail>` in **both** `CodexDetailPane.tsx` branches (`L329-363` and `L487-525`).
  - Add `useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])` in `CampaignCharacterScheduleTab` (and reset `confirmLeaveForParty` on `character.id` change) so unmounting always clears `codexScheduleDirty`.

### 5. `LiveInspector` & `WorldInspectorModal` Dirty Guards and `SpatialTopologyView` Toolbar `X`
- **Trap A (Duplicate vs. Missing Toolbar `X`):** `TopologyHeaderToolbar.tsx` renders its close `X` button strictly when `onClose` is defined (`WorldInspectorMapTab` intentionally omits `onClose` so the World Sheet doesn't render two `X` buttons; `LiveInspector` passes `onClose={closeFullMap}` so the fullscreen modal *does* render `X`). Replacing `onClose` with `onRequestClose` in `LiveInspector` would accidentally hide the fullscreen map's `X` button!
- **Trap B (Mechanics `?` Handoff While Dirty):** In `LiveInspector`, clicking a `?` help button inside the fullscreen map currently calls `closeFullMap()` unconditionally and opens Codex immediately — which would either discard unsaved edits or mount Codex behind `NavigationGuardModal` (and open Codex even if the user clicks "Stay").
- **Mitigation:**
  - Emit `onDirtyChange?.(effectiveDirty)` from `SpatialTopologyView`, reset `campaignMapDirty` / `fullMapDirty` on close, and pass **both** `onClose={requestFullMapClose}` and `onRequestClose={requestFullMapClose}` in `LiveInspector` while `WorldInspectorMapTab` keeps `onClose={undefined}` and `onRequestClose={s.requestClose}`.
  - Update `useTopologyPreviewsAndPersistence.ts:handleCloseClick` to delegate directly to `(onRequestClose ?? onClose)?.()` without `window.confirm` whenever `onRequestClose` is provided.
  - Add `fullMapDialogRef` + `useModalDialog({ isOpen: showFullMap, onClose: requestFullMapClose, dialogRef: fullMapDialogRef })` in `LiveInspector`, and store `pendingFullMapAfterCloseRef` so `onOpenMechanicsHelp(topicId)` runs inside `forceCloseFullMap` only after any dirty guard confirms (and clears if cancelled).

### 6. Codex → Map Return Label, Schedule Location Highlight & Mechanics Handoff
- **Trap:** `CampaignCharacterScheduleTab` currently calls `onOpenOnMap(mapFocusTarget)` without `highlightCharacterId` (`CodexCharacterDetail.tsx:1179`), and `WorldInspectorModal` (`L247-261`) switches `activeTab` to `"map"` without recording a return label or Back-stack entry. Also, jumping from Map → Codex Mechanics while `mapReturnContext` is set would leave a stale `mapReturnContext` active if not cleared.
- **Mitigation:**
  - Pass `{ ...mapFocusTarget, highlightCharacterId: record.id }` from `CampaignCharacterScheduleTab`'s `onClickCurrentLocation`.
  - Resolve `mapReturnContext: { fromTab: "codex"; label: string } | null` centrally in `useWorldInspectorState` via `characterNameMap`, `effectiveLocations`, and `effectiveContainers`, and register `useOverlayBackHandler({ id: "world-sheet-map-return", isOpen: activeTab === "map" && Boolean(mapReturnContext), priority: 10, onClose: handleReturnToCodex })`.
  - Render `.world-map-return-bar` (`← Return to <label>`) inside `WorldInspectorMapTab` right above `<SpatialTopologyView>`, and clear `mapReturnContext` on return, manual `onSelectTab`, `handleOpenInternalMechanicsHelp`, and modal close.

### 7. `override_party_location` Atomic Reconciliation, Stance Reset & Security Hygiene
- **Trap:** Simply updating `party.location_id` and `character_states.current_location_id` would miss: (a) Player-Party rejection (`USER_PARTY_MEMBER_ID` in `member_ids`), (b) Player-Mode secret-location gating (`not unlock_lore`), (c) no-op handling when `party.location_id == target_loc.id`, (d) resetting moved members' `physical_stance` / `physical_context` and clearing `join_meta.arrival_cue_pending` (mirroring `_apply_character_relocation_conn`), (e) preserving members' solo plans in `"paused_in_npc_party"`, and (f) never exposing `str(exc)` in HTTP errors.
- **Mitigation:**
  - In `CantinaRepository.override_party_location`: verify party exists (`KeyError` → `404`), reject Player Party (`ValueError` → `422`), check `self._resolve_player_reachable_ids` when `not unlock_lore` (`ForbiddenMovementPlanError` → `403`), return current bundle immediately when `party.location_id == target_loc.id`, and otherwise atomically update `world_state_snapshots.parties_json` (re-anchoring `party.movement_plan` via `reroute_movement_plan_after_relocation(..., player_location_id=active_location_id)` and clearing `in_transit`) and every member's `current_location_id`, `physical_stance`, `physical_context`, and `join_meta_json` while leaving solo `movement_plan_json` untouched in `"paused_in_npc_party"`.

### 8. Dead Code Cleanup & Test Suite Alignment
- **Trap:** Leaving unused `moveTargets` / `setMoveTargets` / `getMoveTarget` / 1-arg `handleRelocateChar` in `usePartyManagementState.ts` or missing updates to `partyUi.test.tsx:254` (`.party-relocate-select`), `modalsCodexAndStylesDecomposition.test.tsx` (`expectedOrder`), and `docs/architecture/` would break CI checks.
- **Mitigation:** Remove obsolete `moveTargets` state/props cleanly when wiring 1-step relocation handlers, update `partyUi.test.tsx` and `modalsCodexAndStylesDecomposition.test.tsx`, regenerate `docs/architecture/`, and run the full backend, frontend, budget, and architecture verification suite inside `.worktrees/map-schedule-codex-ux-polish/`.
