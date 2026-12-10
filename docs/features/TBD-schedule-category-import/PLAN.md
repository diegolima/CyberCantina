---
feature: schedule-category-import
target_version: TBD
document_type: plan
status: draft
last_updated: 2026-12-10
---

# Implementation Plan — Per-Category Schedule Import

**Status:** Draft (`TBD`)

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/schedule-category-import` (`feat/schedule-category-import`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Update `FRD.md`, `REVIEW.md`, and `PLAN.md` after pre-implementation adversarial audit
- [x] Obtain explicit user approval before editing production code

---

## Stage 1: Types & Pure Import Helpers (`<= 350 LOC`)
- [x] Update `frontend/src/types/party.ts`:
  - Add `ScheduleImportCategory = "appointments" | "routine" | "route"`
  - Add `ScheduleCopySource` (`unitKind: "solo" | "party"`, `unitId: string`, `unitName: string`, `isPausedInParty?: boolean`, `plan: Partial<Pick<MovementPlan, "appointments" | "routine_entries" | "route_stops" | "target_location_ids" | "loop">> | null`)
- [x] Create `frontend/src/utils/scheduleImportHelpers.ts` (importing strictly from `../types` and sibling `./*Helpers` per `frontend/.dependency-cruiser.cjs`):
  - `buildCampaignScheduleCopySources(...)`: collects character states (`characterRecords` / `characterStates`, flagging `isPlanPausedInParty`) and **NPC** `parties` (explicitly excluding the Player Party containing `USER_PARTY_MEMBER_ID`) into `ScheduleCopySource[]`, sorted deterministically.
  - `buildStep3ScheduleCopySources(...)`: collects `soloCharacters` entries from `charRoutines` (ignoring stale entries for characters moved into parties) and saved `draftNpcParties` in New Campaign Step 3.
  - `getEligibleRoutineSources(...)`: excludes self (`source.unitKind === unitKind && source.unitId === unitId`) and sources with `0` visible routine entries (`!isSecretRoutineLocationId` & inside `allowedLocationIds`), computes compact summary (`N stops · HH:MM–HH:MM` or `1 stop · HH:MM`).
  - `copyRoutineFromSource(...)`: clones & sorts visible `routine_entries` via `sortRoutineEntriesWithDays`, returning `{ entries, skippedReasons }`.
  - `getEligibleRouteSources(...)`: excludes self and sources with `0` visible route stops (falling back to `target_location_ids` via `getRouteStopsFromPlan` if needed), computes compact summary (`N stops · Loop · Loc A → Loc B…`).
  - `copyRouteFromSource(...)`: clones visible `route_stops`, recomputes valid `loop` (`distinctLocations >= 2`), always forces `departNextTurn = false`, returning `{ stops, loop, skippedReasons }`.
  - `getEligibleAppointmentSources(...)`: excludes self, `"__secret__"`, unreachable, `arrived_at`, and past/overdue (`scheduled_arrival_at <= worldTimestamp` whenever `parseWorldTimestamp(worldTimestamp)` is non-null, regardless of `draftMode`) appointments; canonicalizes timestamps via `formatUtcTimestamp(parseWorldTimestamp(ts))` to mark entries matching existing target timestamps as `alreadyScheduled: true`; computes `totalImportableCount` across all sources and per-source `importableCount` for **`All (N)`** (`>= 2`).
  - `copyAppointmentsFromSource(...)`: supports single-appointment or `All` import, mints fresh IDs (`appt_imp_<base36>_<idx>_<seq>`), clears `arrived_at: null`, skips duplicate canonical timestamps (including duplicates inside the same `All` batch), enforces `MAX_APPOINTMENTS_PER_UNIT` (`24`), sorts via `sortAppointments`, and returns `{ appointments, skippedReasons }`.

---

## Stage 2: Shared `ScheduleImportPopover` Component & Styles
- [x] Create `frontend/src/components/party/ScheduleImportPopover.tsx` (`<= 350 LOC`):
  - Reusable anchored popover supporting `"routine"`, `"route"`, and grouped `"appointments"` (with individual rows, `"Already scheduled"` disabled state, and `"All (N)"` source header action when `>= 2` non-conflicting upcoming entries exist).
  - Trigger button: `<Copy size={12} /> <span>Import</span>` (`btn btn-secondary btn-sm`, disabled when `disabled` / `isLocked`).
  - Support optional `defaultOpen?: boolean` prop for deterministic Node-only Vitest SSR assertions.
  - Popover header (`Copy appointments from…`, `Copy routine from…`, `Copy route from…`), `Party` and `Paused` `.ui-pill` badges, primitive-dep `useEffect` (destructuring `isOpen` and `useCallback`-stabilized `closePopover`) for `Escape` + outside-click dismissal, and `onOpenChange` callback so parent containers toggle `.has-active-popover`.
- [x] Update `frontend/src/styles/13f-clock-routines.css` (and `15b-responsive-phone-and-a11y.css` if narrow-viewport rules belong there):
  - Add `.has-active-popover` (`position: relative; z-index: 100;`), `.schedule-import-anchor`, `.schedule-import-popover` (extending `.ui-popover` with `overflow: hidden` outer container, `right: 0; left: auto;`, pinned `.schedule-import-header`, and scrollable `.schedule-import-list` with `max-height: 260px; overflow-y: auto;`), `.schedule-import-row`, `.schedule-import-appt-group`, `.schedule-import-appt-item`, and `.schedule-import-notice` using `00-tokens.css` variables.

---

## Stage 3: `ScheduleRoutineSection`, `ScheduleEditor`, `AppointmentsSection`, `RouteStopsTable` & Label Alignment
- [x] Extract `frontend/src/components/party/ScheduleRoutineSection.tsx` (`<= 140 LOC`) from `ScheduleEditor.tsx`:
  - Renders the Routine `<section className={...}>` (including `has-active-popover` toggling), renames `"AI Suggest"` → `"Suggest"` (retaining `Sparkles`, `.btn-ai-assist`, and `title="Suggest daily routine with AI"`), renders `[Import]` (`ScheduleImportPopover`) next to `[✨ Suggest]` when `clockParseable && entries.length === 0 && routineSources.length > 0`, and wraps `RoutineStopsEditor` / custom-clock fallback.
- [x] Update `frontend/src/components/party/AppointmentsSection.tsx`:
  - Accept pre-resolved `importSources?: EligibleAppointmentSource[]`, `totalImportableCount?: number`, and `onImportAppointments?: (sourceId: string, appointmentId?: string) => void`.
  - Render `[Import]` next to `[+ New]` when `clockParseable && appointments.length < MAX_APPOINTMENTS_PER_UNIT && totalImportableCount > 0`; toggle `.has-active-popover` on `<section className="schedule-section ...">`.
- [x] Update `frontend/src/components/party/RouteStopsTable.tsx`:
  - Accept pre-resolved `importSources?: EligibleRouteSource[]` and `onImportRoute?: (sourceId: string) => void`.
  - Rename `"AI Suggest"` → `"Suggest"` (preserve `Sparkles` + `.btn-ai-assist` + `title="Draft an ordered Route with AI"`).
  - Move `"+ New Route on Map"` out of `.schedule-empty-route` into `.schedule-section-actions` as `"+ New"` when `stops.length === 0` (`btn btn-secondary btn-sm` + `Plus`, `title="Pick route stops on the map"`), keeping concise helper copy in `.schedule-empty-route` and keeping `"Edit / Pick Stops on Map"` in `.route-table-footer`.
  - Render `[Import]` next to `Suggest` when `stops.length === 0 && importSources.length > 0`; toggle `.has-active-popover` on `<section>`.
- [x] Update `frontend/src/components/party/ScheduleEditor.tsx` (dropping well below `760 LOC`, strictly `<= 800 LOC`; extracted `useScheduleImport.ts` and moved `toggleMovementLinkOverride` to `scheduleHelpers.ts`):
  - Accept optional `copySources?: ScheduleCopySource[]`.
  - Compute `appointmentImportPlan`, `routineImportSources`, and `routeImportSources` via `useMemo` using `unitKind`, `unitId`, `playerReachableIds`, `locNameById`, `worldTimestamp`, and `appointments`.
  - Render `<ScheduleRoutineSection ... />` and pass pre-resolved sources + import callbacks to `AppointmentsSection`, `ScheduleRoutineSection`, and `RouteStopsTable`.
  - Surface dismissible `importNotice` banner when an import skips hidden/past/duplicate/capped entries; clear `importNotice` on `currentIdentity` change, `handleDiscard`, `handleSave`, `handleSuggestLayer`, subsequent import, or clicking its dismiss (`×`) button.

---

## Stage 4: Thread `copySources` Across All 4 Surfaces
- [x] **Codex Character Schedule:**
  - Extend `CodexCharacterScheduleContext` in `frontend/src/components/world/codexCharacter/CampaignCharacterScheduleTab.tsx` with `copySources?: ScheduleCopySource[]` and pass `copySources` into `<ScheduleEditor />`.
  - Compute `copySources` via `useMemo` in `frontend/src/components/world/WorldInspectorModal.tsx` from `characterRecords`, `characterStates`, `campaignCharacters` (fallback), and `parties`, and pass it inside `scheduleContext`.
- [x] **Party Management:**
  - Update `frontend/src/components/party/PartyManagementModal.tsx` to build `copySources` via `useMemo` from `characterRecords`, `characterStates`, and `parties`, and pass `copySources` to `<NpcPartiesSection />` and `<SoloCharactersSection />`.
  - Thread `copySources` into existing NPC party `<ScheduleEditor>` rows in `NpcPartiesSection.tsx` (leaving the Create-NPC-Party inline builder untouched) and `<MovementPlanEditor>` in `SoloCharactersSection.tsx` (`MovementPlanEditor` inherits `copySources` automatically via `Omit<ScheduleEditorProps, "onSuggest">`).
- [x] **Add Campaign Character (`draftMode`):**
  - Update `frontend/src/components/inspector/AddCampaignCharacterModal.tsx` to build `copySources` via `useMemo` from `allCharacters`, `bundle.character_records`, `bundle.character_states`, `bundle.current_character_state`, and `bundle.current_world_snapshot?.parties` and pass to `<ScheduleEditor draftMode ... />`.
- [x] **New Campaign Step 3:**
  - Update `frontend/src/components/newCampaign/NewCampaignPartiesStep.tsx` and `frontend/src/components/newCampaign/NewCampaignNpcPartyBuilder.tsx` to compute Step 3 routine `copySources` via `buildStep3ScheduleCopySources(soloCharacters, charRoutines, draftNpcParties)` filtered to `availableSpawnLocations`, render `<ScheduleImportPopover category="routine" ... />` next to `Suggest` / `Suggest Routine` when the unit/draft party (`unitKind="party" unitId="__npc_builder__"` in builder) has `0` stops and eligible sources exist, toggle `.has-active-popover` on the active row/card wrapper, clear stale suggest UI via `onClearSuggestUiKey`, and expand the target's `RoutineStopsEditor` via `onSetOpenRoutineKey`.

---

## Stage 5: Tests, In-App Mechanics Check & Verification Suite
- [x] Update exact existing label references found in the codebase:
  - `frontend/src/components/__tests__/narrativeRoutinesUi.test.tsx` (lines 639, 654: `"AI Suggest"` → `"Suggest"`).
  - `frontend/src/components/__tests__/midCampaignAddCharacterUi.test.tsx` (line 333: `"New Route on Map"` → `"+ New"` / `"New"` in header).
  - `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (line 1306: `('AI Suggest')` → `('Suggest')`, plus brief mention of per-category `Import`).
- [x] Create `frontend/src/components/__tests__/scheduleCategoryImportUi.test.tsx` (Node-only Vitest + `ReactDOMServer.renderToStaticMarkup`, zero `node:*` imports) testing:
  - Eligibility, self-exclusion (`unitKind: "solo" | "party"`), Player Party (`USER_PARTY_MEMBER_ID`) exclusion, paused-in-party characters (`Paused` badge), and NPC parties (`Party` badge).
  - Appointments: individual import, `All (N)` batch import, canonical `"Already scheduled"` duplicate detection, past/arrived/`__secret__` exclusion (including `draftMode: true` when `worldTimestamp` is parseable), fresh ID generation, 24-cap enforcement, non-empty target visibility, and hiding `Import` when `totalImportableCount === 0`.
  - Routine: empty-only gating (including `"__secret__"` non-empty guard), `!clockParseable` hiding, `__secret__` stripping, `unit_speed_modifier` preservation.
  - Route: empty-only gating, `loop` copy + `< 2` distinct locations coercion, `depart_next_turn: false` reset, header `"+ New"` + `"Suggest"` labels.
  - `ScheduleImportPopover` (`defaultOpen`) SSR rendering + `ScheduleEditor` skipped-item notice + New Campaign Step 3 routine import helpers/UI.
- [x] Run full verification suite inside `.worktrees/schedule-category-import`:
  - `npm --prefix frontend run lint`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)`
  - `npm --prefix frontend run mechanics:check`
  - `npm --prefix frontend run arch:check`
  - `npm --prefix frontend run css:audit`
  - `npm --prefix frontend run build`
  - `npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py` (since `scheduleImportHelpers.ts`, `ScheduleImportPopover.tsx`, and `ScheduleRoutineSection.tsx` are new modules) & `--check`

---

## Stage 6: Planned Wiki Updates (Applied at Merge Time)
Defer edits to `../cybercantina-wiki` (`master`) until merge time so parallel worktrees never collide:
- [ ] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: Document per-category **Import** (`Appointments`, `Routine`, `Route`) in Codex Character Schedule & Party Management, plus updated compact header buttons (`+ New`, `Suggest`).
- [ ] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: Document copying appointments, routines, and routes between characters and NPC parties (draft-only behavior, `Paused`/`Party` badges, Player-Mode secret-stop filtering, and upcoming-only appointment imports).
- [ ] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: Note starting-routine **Import** alongside **Suggest** in New Campaign Step 3.
