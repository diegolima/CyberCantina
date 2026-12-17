import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  GmMovementProposal,
  LocationContainer,
  LocationEdge,
  LocationNode,
  MovementPlan,
  PartyRecord,
} from "../../types";
import {
  computeRouteLegEstimate,
  countRoutineDayFilterMatches,
  customPresetSeedDaysForFilter,
  defaultDaysForRoutineFilter,
  detectRoutineDaysPreset,
  findHiddenRoutineOverlapIndices,
  findRoutineScheduleOverlaps,
  formatLingerMinutes,
  formatRoutineCompactDayBadge,
  formatRoutineDaysLabel,
  getPassagePairSelectionState,
  getRouteStopsFromPlan,
  groupPassageOverridePairs,
  matchesRoutineDayFilter,
  normalizeRoutineDays,
  parseLingerInput,
  togglePassageDirectionOverride,
  togglePassagePairOverride,
} from "../../utils/scheduleHelpers";
import { GmMovementProposalCard } from "../chat/GmMovementProposalCard";
import { MapLocationPickerModal } from "../map/MapLocationPickerModal";
import { CanvasPickerPreviewLayer } from "../map/canvas/CanvasPickerPreviewLayer";
import { projectTopologyForDepth } from "../map/topologyProjection";
import { MovementPlanEditor } from "../party/MovementPlanEditor";
import { PartyManagementModal } from "../party/PartyManagementModal";
import { PartyPlanSummary } from "../party/PartyPlanSummary";
import { RouteStopsTable } from "../party/RouteStopsTable";
import { RoutineStopsEditor } from "../party/RoutineStopsEditor";
import { ScheduleEditor } from "../party/ScheduleEditor";
import { ScheduleRoutineSection } from "../party/ScheduleRoutineSection";
import { SoloCharactersSection } from "../party/SoloCharactersSection";
import { TravelSettingsPanel } from "../party/TravelSettingsPanel";
import { CodexCharacterDetail } from "../world/CodexCharacterDetail";
import {
  CampaignCharacterScheduleTab,
  type CodexCharacterScheduleContext,
} from "../world/codexCharacter/CampaignCharacterScheduleTab";

const CONT_DISTRICT: LocationContainer = {
  id: "cont_district",
  world_id: "w1",
  name: "Upper Ward",
  description: "Guarded district.",
  parent_container_id: null,
  depth: 1,
  environmental_tags: [],
};

const CONT_SECRET: LocationContainer = {
  id: "cont_secret",
  world_id: "w1",
  name: "Hidden Catacombs",
  description: "Locked away.",
  parent_container_id: null,
  depth: 1,
  environmental_tags: [],
};

const HUB: LocationNode = {
  id: "loc_hub",
  world_id: "w1",
  name: "Central Hub",
  summary: "Plaza",
  description: "Plaza",
  environmental_tags: [],
  is_starting_location: true,
  is_visited: true,
  ui_x: 100,
  ui_y: 100,
};

const DOCK: LocationNode = {
  id: "loc_dock",
  world_id: "w1",
  name: "Skyline Dock",
  summary: "Dock",
  description: "Dock",
  environmental_tags: [],
  is_starting_location: false,
  container_id: CONT_DISTRICT.id,
  is_visited: false,
  ui_x: 320,
  ui_y: 100,
};

const VAULT: LocationNode = {
  id: "loc_vault",
  world_id: "w1",
  name: "Secret Vault",
  summary: "Hidden vault",
  description: "Vault",
  environmental_tags: [],
  is_starting_location: false,
  container_id: CONT_SECRET.id,
  is_visited: false,
  ui_x: 540,
  ui_y: 100,
};

const EDGES: LocationEdge[] = [
  {
    id: "e_hub_dock",
    world_id: "w1",
    from_location_id: HUB.id,
    to_location_id: DOCK.id,
    direction_label: "East",
    compass_direction: "E",
    distance_meters: 700,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  },
  {
    id: "e_dock_vault",
    world_id: "w1",
    from_location_id: DOCK.id,
    to_location_id: VAULT.id,
    direction_label: "Down",
    compass_direction: "S",
    distance_meters: 350,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: true,
  },
];

const VEX: CharacterRecord = {
  id: "char_vex",
  version: 1,
  world_id: "w1",
  name: "Vex",
  tagline: "Courier",
  core_persona: "Reliable runner.",
  communication_style: ["Crisp"],
  quirks_flaws: [],
  moral_code: [],
  distinctive_features: [],
  character_bio: "Seasoned sky-dock runner.",
  initial_message: "",
  baseline_psyche: {
    mood_label: "Calm",
    valence: 0.2,
    arousal: 0.3,
    core_drive: "Deliver",
    core_fear: "Delays",
    default_want: "Move",
    default_plan: "Travel",
  },
  equipped: [],
  inventory: [],
  portraits: {},
  gallery: [],
  voice_anchors: [],
  memory_shards: [],
  tags: [],
  creator: "test",
  creator_notes: "",
  created_at: "2026-01-01T00:00:00Z",
};

const MIRA: CharacterRecord = { ...VEX, id: "char_mira", name: "Mira" };
const SOLO: CharacterRecord = { ...VEX, id: "char_solo", name: "Soren" };

const LAYERED_PLAN: MovementPlan = {
  mode: "manual",
  target_location_ids: [DOCK.id],
  route_stops: [{ location_id: DOCK.id, label: "Drop Crate", linger_minutes: 90 }],
  routine_entries: [
    { target_time: "07:00", location_id: HUB.id, label: "Coffee", days_of_week: null },
    { target_time: "10:00", location_id: DOCK.id, label: "Market Run", days_of_week: [6] },
  ],
  loop: false,
  dwell_minutes: 90,
  unit_speed_modifier: 1,
  known_secret_links: [],
  bypass_blocked_links: [],
  status: "moving",
  target_index: 0,
  waypoints: [HUB.id, DOCK.id],
  leg_elapsed_minutes: 2,
  dwell_remaining_minutes: 0,
  in_transit: true,
};

describe("Off-Screen Schedule Refinement Frontend Helpers & UI", () => {
  it("normalizes weekdays, detects presets & overlaps, formats/parses linger, and computes Dijkstra ETA", () => {
    expect(normalizeRoutineDays([0, 1, 2, 3, 4, 5, 6])).toBeNull();
    expect(normalizeRoutineDays([])).toBeNull();
    expect(detectRoutineDaysPreset([0, 1, 2, 3, 4])).toBe("weekdays");
    expect(formatRoutineDaysLabel([5, 6])).toBe("Weekends");
    expect(formatRoutineDaysLabel([6])).toBe("Sundays");

    const nonOverlap = findRoutineScheduleOverlaps([
      { target_time: "10:00", location_id: HUB.id, days_of_week: [0, 1, 2, 3, 4] },
      { target_time: "10:00", location_id: DOCK.id, days_of_week: [6] },
    ]);
    expect(nonOverlap.size).toBe(0);

    const overlap = findRoutineScheduleOverlaps([
      { target_time: "10:00", location_id: HUB.id, days_of_week: null },
      { target_time: "10:00", location_id: DOCK.id, days_of_week: [6] },
    ]);
    expect(overlap.size).toBe(2);

    expect(formatLingerMinutes(0)).toBe("Pass through");
    expect(formatLingerMinutes(90)).toBe("1h 30m");
    expect(formatLingerMinutes(1440)).toBe("24h");
    expect(parseLingerInput("1h 30m")).toBe(90);
    expect(parseLingerInput("02:15")).toBe(135);

    const est = computeRouteLegEstimate({
      fromId: HUB.id,
      toId: DOCK.id,
      edges: EDGES,
      unlockLore: false,
    });
    expect(est.reachable).toBe(true);
    expect(est.hops).toBe(1);
    expect(Math.round(est.travelMinutes)).toBe(10);

    const legacyHydrated = getRouteStopsFromPlan({
      ...LAYERED_PLAN,
      route_stops: undefined,
      target_location_ids: [DOCK.id],
      dwell_minutes: 45,
    });
    expect(legacyHydrated).toEqual([{ location_id: DOCK.id, label: null, linger_minutes: 45 }]);
  });

  it("renders RoutineStopsEditor weekday presets, custom chips, ScheduleEditor, RouteStopsTable, and PartyPlanSummary", () => {
    const routineHtml = renderToStaticMarkup(
      <RoutineStopsEditor
        unitLabel="Vex"
        entries={[
          { target_time: "10:00", location_id: HUB.id, days_of_week: [0, 2] },
          { target_time: "10:00", location_id: DOCK.id, days_of_week: [2] },
        ]}
        speedInput="1"
        onChangeEntries={() => {}}
        onChangeSpeed={() => {}}
        locations={[HUB, DOCK]}
        onPickLocation={() => {}}
      />
    );
    expect(routineHtml).toContain("routine-weekday-chips");
    expect(routineHtml).toContain("schedule-dest-btn");
    expect(routineHtml).toContain("cannot overlap on the same HH:MM time and day");

    const editorHtml = renderToStaticMarkup(
      <ScheduleEditor
        unitKind="solo"
        unitId={VEX.id}
        unitLabel="Vex"
        currentLocationId={HUB.id}
        existingPlan={LAYERED_PLAN}
        locations={[HUB, DOCK]}
        containers={[CONT_DISTRICT]}
        edges={EDGES}
        worldTimestamp="2026-12-07 08:30"
        onSave={() => {}}
      />
    );
    expect(editorHtml).toContain("Drop Crate");
    expect(editorHtml).toContain("10m · 1h");
    expect(editorHtml).toContain("1h 30m");
    expect(editorHtml).toContain("Save Schedule");

    const draftWrapperHtml = renderToStaticMarkup(
      <MovementPlanEditor
        draftMode
        unitKind="solo"
        unitId={VEX.id}
        unitLabel="Vex"
        currentLocationId={HUB.id}
        locations={[HUB, DOCK]}
        edges={EDGES}
        onDraftChange={() => {}}
      />
    );
    expect(draftWrapperHtml).toContain("schedule-editor");
    expect(draftWrapperHtml).not.toContain("Save Schedule");

    const tableHtml = renderToStaticMarkup(
      <RouteStopsTable
        unitLabel="Vex"
        stops={LAYERED_PLAN.route_stops!}
        existingPlan={LAYERED_PLAN}
        currentLocationId={HUB.id}
        locations={[HUB, DOCK]}
        edges={EDGES}
        unlockLore={false}
        knownSecretLinks={[]}
        bypassBlockedLinks={[]}
        unitSpeedModifier={1}
        loop={false}
        isLocked={false}
        hasRoutineFallback={true}
        onChangeStops={() => {}}
        onToggleLoop={() => {}}
        onClearRoute={() => {}}
        onPickMultiStops={() => {}}
        onPickSingleStop={() => {}}
      />
    );
    expect(tableHtml).toContain("then resumes Routine");

    const summaryHtml = renderToStaticMarkup(
      <PartyPlanSummary
        plan={{ ...LAYERED_PLAN, status: "paused_in_npc_party" }}
        currentLocationId={HUB.id}
        worldTimestamp="2026-12-07 08:30"
        edges={EDGES}
        locNameById={{ [HUB.id]: HUB.name, [DOCK.id]: DOCK.name }}
        playerReachableIds={new Set([HUB.id, DOCK.id])}
      />
    );
    expect(summaryHtml).toContain("then Routine (2)");
  });

  it("renders MapLocationPickerModal (Player-Mode secret filtering) and CanvasPickerPreviewLayer", () => {
    const pickerHtml = renderToStaticMarkup(
      <MapLocationPickerModal
        isOpen={true}
        pickerMode="multi"
        title="Pick Stops for Vex"
        originLocationId={HUB.id}
        initialSelectedLocationIds={[DOCK.id]}
        locations={[HUB, DOCK, VAULT]}
        containers={[CONT_DISTRICT, CONT_SECRET]}
        edges={EDGES}
        unlockLore={false}
        revealedEdgeIds={[]}
        visitedLocationIds={[HUB.id]}
        onConfirmMulti={() => {}}
        onCancel={() => {}}
      />
    );
    expect(pickerHtml).toContain("Pick Stops for Vex");
    expect(pickerHtml).toContain("Confirm 1 Stop");
    expect(pickerHtml).not.toContain("Secret Vault");
    expect(pickerHtml).not.toContain("Hidden Catacombs");

    const topology = projectTopologyForDepth(
      null,
      [CONT_DISTRICT],
      [HUB, DOCK],
      EDGES,
      HUB.id,
      undefined,
      { mode: "campaign", unlockLore: false, revealedEdgeIds: [] }
    );
    const svgOverlay = renderToStaticMarkup(
      <svg>
        <CanvasPickerPreviewLayer
          originLocationId={HUB.id}
          pickedLocationIds={[DOCK.id]}
          edges={EDGES}
          unlockLore={false}
          projectedTopology={topology}
          fullMapCoords={{ [HUB.id]: { x: 100, y: 100 }, [CONT_DISTRICT.id]: { x: 300, y: 100 } }}
          ghostCoords={{}}
        />
      </svg>
    );
    expect(svgOverlay).toContain("map-picker-preview-layer");
    expect(svgOverlay).toContain(">1<");
  });

  it("renders Character Dossier Schedule tab, in-party warning banners, PartyManagementModal jump, and GM Proposal Card actions", () => {
    const npcParty: PartyRecord = {
      id: "party_npc",
      name: "Night Runners",
      member_ids: [VEX.id, MIRA.id],
      leader_id: VEX.id,
      location_id: HUB.id,
      movement_plan: LAYERED_PLAN,
    };
    const playerParty: PartyRecord = {
      id: "party_player",
      name: "Player Group",
      member_ids: ["user", MIRA.id],
      leader_id: "user",
      location_id: HUB.id,
    };
    const vexState: CharacterStateSnapshot = {
      turn_id: "t1",
      character_id: VEX.id,
      current_location_id: HUB.id,
      mood_label: "Steady",
      valence: 0,
      arousal: 0.2,
      active_want: "Deliver crate",
      active_plan: "Travel",
      movement_plan: { ...LAYERED_PLAN, status: "paused_in_npc_party" },
      relationship_notes: {},
      inventory: [],
      care_state: null,
      physical_stance: "unspecified",
      physical_context: "",
    };
    const scheduleContext: CodexCharacterScheduleContext = {
      containers: [CONT_DISTRICT],
      edges: EDGES,
      revealedEdgeIds: [],
      visitedLocationIds: [HUB.id],
      parties: [npcParty, playerParty],
      worldTimestamp: "2026-12-07 08:30",
      activeLocationId: HUB.id,
      onPatchCharacterMovementPlan: async () => {},
      onOpenPartyModal: () => {},
    };

    const dossierHtml = renderToStaticMarkup(
      <CodexCharacterDetail
        kind="character"
        characterEntry={{
          record: VEX,
          state: vexState,
          isPresent: true,
          isInTransit: false,
          partyRole: "npc_leader",
          partyName: npcParty.name,
        }}
        loreNodes={[]}
        onJumpToLore={() => {}}
        initialSubtab="schedule"
        locations={[HUB, DOCK]}
        scheduleContext={scheduleContext}
      />
    );
    expect(dossierHtml).toContain("Schedule");
    expect(dossierHtml).toContain("In NPC Party (Night Runners)");
    expect(dossierHtml).toContain("Manage Party Schedule");

    const partyModalHtml = renderToStaticMarkup(
      <PartyManagementModal
        isOpen={true}
        onClose={() => {}}
        parties={[npcParty, playerParty]}
        activeLocationId={HUB.id}
        containers={[CONT_DISTRICT]}
        locations={[HUB, DOCK]}
        edges={EDGES}
        presentCharacterIds={[VEX.id, MIRA.id, SOLO.id]}
        characterRecords={{ [VEX.id]: VEX, [MIRA.id]: MIRA, [SOLO.id]: SOLO }}
        characterStates={{
          [VEX.id]: vexState,
          [MIRA.id]: { ...vexState, character_id: MIRA.id, movement_plan: null },
          [SOLO.id]: { ...vexState, character_id: SOLO.id, movement_plan: null },
        }}
        worldTimestamp="2026-12-07 08:30"
        initialFocusPartyId={npcParty.id}
        focusNonce={1}
        onSubmitPartyTurn={() => {}}
        onOverrideCharacterLocation={() => {}}
        onCreateNpcParty={() => {}}
        onDisbandNpcParty={() => {}}
        onPatchPartyMovementPlan={() => {}}
        onOpenCharacterSchedule={() => {}}
      />
    );
    expect(partyModalHtml).toContain("Night Runners");
    expect(partyModalHtml).toContain("schedule-editor");

    const propClearRoute: GmMovementProposal = {
      id: "mprop_1",
      status: "pending",
      draft: {
        unit_kind: "character",
        unit_id: VEX.id,
        unit_name: "Vex",
        action: "clear_route",
        mode: "routine",
        target_location_ids: [],
        route_stops: [],
        routine_entries: [],
        loop: false,
        dwell_minutes: 0,
        unit_speed_modifier: 1,
        rationale: "Return to normal schedule.",
      },
      created_at: "2026-12-07T08:00:00Z",
    };
    const gmCardHtml = renderToStaticMarkup(
      <GmMovementProposalCard proposal={propClearRoute} unlockLore={true} visibleLocations={[HUB, DOCK]} />
    );
    expect(gmCardHtml).toContain("Proposed Route Removal");
    expect(gmCardHtml).toContain("returns Vex to their underlying Routine");

    // Player-Mode secret-origin isolation, multi-stop remove chip + cumulative ETA, Route status pills,
    // TravelSettingsPanel blocked-secret gating, Player Party banner, SoloCharactersSection Manage Schedule, and custom linger option
    const secretOriginPickerHtml = renderToStaticMarkup(
      <MapLocationPickerModal
        isOpen={true}
        pickerMode="multi"
        title="Secret Origin Test"
        originLocationId={VAULT.id}
        playerLocationId={HUB.id}
        initialSelectedLocationIds={[DOCK.id]}
        locations={[HUB, DOCK, VAULT]}
        containers={[CONT_DISTRICT, CONT_SECRET]}
        edges={EDGES}
        unlockLore={false}
        revealedEdgeIds={[]}
        visitedLocationIds={[HUB.id]}
        onConfirmMulti={() => {}}
        onCancel={() => {}}
      />
    );
    expect(secretOriginPickerHtml).not.toContain("Secret Vault");
    expect(secretOriginPickerHtml).not.toContain("Hidden Catacombs");
    expect(secretOriginPickerHtml).toContain("Remove stop 1");
    expect(secretOriginPickerHtml).toContain("map-picker-multi-eta");

    const blockedEdgesForPanel: LocationEdge[] = [
      ...EDGES,
      { ...EDGES[0], id: "e_pub_blocked", is_blocked: true, is_secret: false },
      { ...EDGES[1], id: "e_sec_blocked", is_blocked: true, is_secret: true },
    ];
    const playerSettingsHtml = renderToStaticMarkup(
      <TravelSettingsPanel
        speedInput="1"
        onChangeSpeed={() => {}}
        onBlurSpeed={() => {}}
        edges={blockedEdgesForPanel}
        locations={[HUB, DOCK, VAULT]}
        allowedLocationIds={new Set([HUB.id, DOCK.id])}
        revealedEdgeIds={[]}
        unlockLore={false}
        knownSecretLinks={[]}
        bypassBlockedLinks={[]}
        onChangeKnownSecretLinks={() => {}}
        onChangeBypassBlockedLinks={() => {}}
        isLocked={false}
        defaultExpanded={true}
      />
    );
    expect(playerSettingsHtml).toContain("Bypass Blocked Passages");
    expect(playerSettingsHtml).toContain("Central Hub → Skyline Dock");
    expect(playerSettingsHtml).not.toContain("Secret Vault");
    expect(playerSettingsHtml).not.toContain("Known Secret Passages");

    const gmSettingsHtml = renderToStaticMarkup(
      <TravelSettingsPanel
        speedInput="1"
        onChangeSpeed={() => {}}
        onBlurSpeed={() => {}}
        edges={blockedEdgesForPanel}
        locations={[HUB, DOCK, VAULT]}
        unlockLore={true}
        knownSecretLinks={[]}
        bypassBlockedLinks={[]}
        onChangeKnownSecretLinks={() => {}}
        onChangeBypassBlockedLinks={() => {}}
        isLocked={false}
        defaultExpanded={true}
      />
    );
    expect(gmSettingsHtml).toContain("Known Secret Passages (GM Override)");
    expect(gmSettingsHtml).toContain("Skyline Dock → Secret Vault");

    const pausedTableHtml = renderToStaticMarkup(
      <RouteStopsTable
        unitLabel="Vex"
        stops={LAYERED_PLAN.route_stops!}
        existingPlan={{ ...LAYERED_PLAN, status: "paused_in_npc_party", in_transit: false }}
        currentLocationId={HUB.id}
        locations={[HUB, DOCK]}
        edges={EDGES}
        unlockLore={false}
        knownSecretLinks={[]}
        bypassBlockedLinks={[]}
        unitSpeedModifier={1}
        loop={false}
        isLocked={false}
        hasRoutineFallback={true}
        onChangeStops={() => {}}
        onToggleLoop={() => {}}
        onClearRoute={() => {}}
        onPickMultiStops={() => {}}
        onPickSingleStop={() => {}}
      />
    );
    expect(pausedTableHtml).toContain(">Paused<");

    const playerPartyBannerHtml = renderToStaticMarkup(
      <CampaignCharacterScheduleTab
        character={MIRA}
        state={{
          ...vexState,
          character_id: MIRA.id,
          movement_plan: { ...LAYERED_PLAN, status: "paused_in_player_party" },
        }}
        locations={[HUB, DOCK]}
        unlockLore={false}
        isMutatingLocked={false}
        isActive={true}
        scheduleContext={{ ...scheduleContext, parties: [playerParty] }}
      />
    );
    expect(playerPartyBannerHtml).toContain("In Player Party — Personal Schedule Paused");
    expect(playerPartyBannerHtml).toContain("Open Player Party");

    const soloSectionHtml = renderToStaticMarkup(
      <SoloCharactersSection
        soloCharacters={[SOLO]}
        showSoloSection={true}
        setShowSoloSection={() => {}}
        characterStates={{ [SOLO.id]: { ...vexState, character_id: SOLO.id, movement_plan: null } }}
        expandedRouteKey={null}
        setExpandedRouteKey={() => {}}
        setBusyAction={() => {}}
        setLocalError={() => {}}
        activeLocationId={HUB.id}
        locations={[HUB, DOCK]}
        edges={EDGES}
        revealedEdgeIds={[]}
        visitedLocationIds={[HUB.id]}
        unlockLore={false}
        worldTimestamp="2026-12-07 08:30"
        locNameById={{ [HUB.id]: HUB.name, [DOCK.id]: DOCK.name }}
        playerReachableIds={new Set([HUB.id, DOCK.id])}
        isLocked={false}
        getCharCurrentLoc={() => HUB.id}
        onOpenRelocateCharacter={() => {}}
        onOpenCharacterSchedule={() => {}}
      />
    );
    expect(soloSectionHtml).toContain("Manage Schedule");

    const propCustomLinger: GmMovementProposal = {
      id: "mprop_custom_linger",
      status: "pending",
      draft: {
        unit_kind: "character",
        unit_id: VEX.id,
        unit_name: "Vex",
        action: "set",
        mode: "manual",
        target_location_ids: [DOCK.id],
        route_stops: [{ location_id: DOCK.id, label: "Scout", linger_minutes: 15 }],
        routine_entries: [],
        loop: false,
        dwell_minutes: 15,
        unit_speed_modifier: 1,
        rationale: "Short stop.",
      },
      created_at: "2026-12-07T08:00:00Z",
    };
    const customLingerCardHtml = renderToStaticMarkup(
      <GmMovementProposalCard proposal={propCustomLinger} unlockLore={true} visibleLocations={[HUB, DOCK]} />
    );
    expect(customLingerCardHtml).toContain('value="15" selected="">15m</option>');
  });

  it("filters RoutineStopsEditor by weekdays/weekends with Every Day inclusion, hidden-overlap notice, and PartyPlanSummary day tags", () => {
    // Custom events spanning Saturday/Sunday appear in Weekends; Mon-Fri appear in Weekdays; Every Day appears in both
    expect(matchesRoutineDayFilter(null, "all")).toBe(true);
    expect(matchesRoutineDayFilter(null, "weekdays")).toBe(true);
    expect(matchesRoutineDayFilter(null, "weekends")).toBe(true);
    expect(matchesRoutineDayFilter([4, 5], "weekdays")).toBe(true);
    expect(matchesRoutineDayFilter([4, 5], "weekends")).toBe(true);
    expect(matchesRoutineDayFilter([0, 2], "weekends")).toBe(false);
    expect(matchesRoutineDayFilter([5, 6], "weekdays")).toBe(false);

    expect(defaultDaysForRoutineFilter("all")).toBeNull();
    expect(defaultDaysForRoutineFilter("weekdays")).toEqual([0, 1, 2, 3, 4]);
    expect(defaultDaysForRoutineFilter("weekends")).toEqual([5, 6]);
    expect(customPresetSeedDaysForFilter("weekends", "weekdays")).toEqual([5]);
    expect(customPresetSeedDaysForFilter("all", "weekends")).toEqual([5]);
    expect(customPresetSeedDaysForFilter("weekdays", "every_day")).toEqual([0]);

    const mixedEntries = [
      { target_time: "07:00", location_id: HUB.id, label: "Wake", days_of_week: null },
      { target_time: "09:00", location_id: DOCK.id, label: "Weekday Shift", days_of_week: [0, 1, 2, 3, 4] },
      { target_time: "09:00", location_id: HUB.id, label: "Fri/Sat Overlap", days_of_week: [4, 5] },
      { target_time: "18:00", location_id: DOCK.id, label: "Sunday Market", days_of_week: [6] },
    ];
    expect(countRoutineDayFilterMatches(mixedEntries)).toEqual({
      all: 4,
      weekdays: 3, // Wake + Weekday Shift + Fri/Sat
      weekends: 3, // Wake + Fri/Sat + Sunday Market
      hasDayRestrictedStops: true,
    });
    expect(
      countRoutineDayFilterMatches([
        { target_time: "07:00", location_id: HUB.id, days_of_week: null },
      ]).hasDayRestrictedStops
    ).toBe(false);

    const overlaps = findRoutineScheduleOverlaps(mixedEntries);
    expect(findHiddenRoutineOverlapIndices(mixedEntries, overlaps, "weekends")).toEqual([1]);

    // Filter bar hidden when all stops are Every Day
    const everyDayHtml = renderToStaticMarkup(
      <RoutineStopsEditor
        unitLabel="Vex"
        entries={[{ target_time: "08:00", location_id: HUB.id, days_of_week: null }]}
        speedInput="1"
        onChangeEntries={() => {}}
        onChangeSpeed={() => {}}
        locations={[HUB, DOCK]}
      />
    );
    expect(everyDayHtml).not.toContain("routine-day-filter-bar");

    // Weekends view shows Every Day + Fri/Sat + Sun, hides Weekday Shift, preserves original indices, and warns on hidden overlap
    const weekendsHtml = renderToStaticMarkup(
      <RoutineStopsEditor
        unitKey="vex-1"
        unitLabel="Vex"
        entries={mixedEntries}
        speedInput="1"
        onChangeEntries={() => {}}
        onChangeSpeed={() => {}}
        locations={[HUB, DOCK]}
        initialDayFilter="weekends"
      />
    );
    expect(weekendsHtml).toContain("All (4)");
    expect(weekendsHtml).toContain("Weekdays (3)");
    expect(weekendsHtml).toContain("Weekends (3)");
    expect(weekendsHtml).toContain("Wake");
    expect(weekendsHtml).toContain("Fri/Sat Overlap");
    expect(weekendsHtml).toContain("Sunday Market");
    expect(weekendsHtml).not.toContain("Weekday Shift");
    expect(weekendsHtml).toContain("Some overlapping stops are hidden by the current filter.");
    expect(weekendsHtml).toContain("Show All");
    expect(weekendsHtml).toContain('aria-label="Stop 4 time for Vex"');

    // Empty filtered view renders fallback with Show All
    const emptyWeekendsHtml = renderToStaticMarkup(
      <RoutineStopsEditor
        unitLabel="Vex"
        entries={[
          { target_time: "09:00", location_id: DOCK.id, label: "Office", days_of_week: [0, 1, 2, 3, 4] },
        ]}
        speedInput="1"
        onChangeEntries={() => {}}
        onChangeSpeed={() => {}}
        locations={[HUB, DOCK]}
        initialDayFilter="weekends"
      />
    );
    expect(emptyWeekendsHtml).toContain("No stops match Weekends.");
    expect(emptyWeekendsHtml).toContain("Show All");

    // PartyPlanSummary renders compact day badges only for non-secret day-restricted stops
    expect(formatRoutineCompactDayBadge(null)).toBeNull();
    expect(formatRoutineCompactDayBadge([0, 1, 2, 3, 4])).toBe("Wkdy");
    expect(formatRoutineCompactDayBadge([5, 6])).toBe("Wknd");
    expect(formatRoutineCompactDayBadge([0, 2])).toBe("Mon/Wed");
    expect(formatRoutineCompactDayBadge([6])).toBe("Sun");
    expect(formatRoutineCompactDayBadge([0, 0, 99])).toBe("Mon");
    expect(formatRoutineCompactDayBadge([0, 1, 2, 3, 4, 5, 6])).toBeNull();

    const routineSectionHtml = renderToStaticMarkup(
      <ScheduleRoutineSection
        unitKey="vex-1"
        unitLabel="Vex"
        entries={mixedEntries}
        speedInput="1"
        clockParseable={true}
        locations={[HUB, DOCK]}
        edges={EDGES}
        currentLocationId={HUB.id}
        bypassBlockedLinks={[]}
        knownSecretLinks={[]}
        isLocked={false}
        suggesting={false}
        hasSecretRedactedStops={false}
        onChangeEntries={() => {}}
        onChangeSpeed={() => {}}
        onBlurSpeed={() => {}}
        onPickLocation={() => {}}
      />
    );
    expect(routineSectionHtml).toContain('title="Clear all routine stops"');

    const partySummaryHtml = renderToStaticMarkup(
      <PartyPlanSummary
        plan={{
          mode: "routine",
          target_location_ids: [],
          loop: false,
          dwell_minutes: 0,
          unit_speed_modifier: 1,
          known_secret_links: [],
          bypass_blocked_links: [],
          routine_entries: [
            { target_time: "08:00", location_id: HUB.id, label: "Daily", days_of_week: null },
            { target_time: "10:00", location_id: DOCK.id, label: "Dock Shift", days_of_week: [0, 1, 2, 3, 4] },
            { target_time: "22:00", location_id: "__secret__", label: "Secret", days_of_week: [5, 6] },
          ],
          status: "moving",
          target_index: 0,
          waypoints: [],
          leg_elapsed_minutes: 0,
          dwell_remaining_minutes: 0,
          in_transit: false,
        }}
        currentLocationId={HUB.id}
        worldTimestamp="2026-12-07 08:30"
        edges={EDGES}
        locNameById={{ [HUB.id]: HUB.name, [DOCK.id]: DOCK.name }}
        playerReachableIds={new Set([HUB.id, DOCK.id])}
      />
    );
    expect(partySummaryHtml).toContain('<span class="routine-chip-day-tag">Wkdy</span>');
    expect(partySummaryHtml).not.toContain("Wknd");
  });

  it("groups reciprocal passage overrides, supports unidirectional splitting/normalization, and renders split/one-way chips", () => {
    const reciprocalEdges: LocationEdge[] = [
      { ...EDGES[0], id: "e_ab", from_location_id: HUB.id, to_location_id: DOCK.id, is_blocked: true },
      { ...EDGES[0], id: "e_ab_dup", from_location_id: HUB.id, to_location_id: DOCK.id, is_blocked: true },
      { ...EDGES[0], id: "e_ba", from_location_id: DOCK.id, to_location_id: HUB.id, is_blocked: true },
      { ...EDGES[1], id: "e_dv", from_location_id: DOCK.id, to_location_id: VAULT.id, is_secret: true },
    ];

    const groups = groupPassageOverridePairs(reciprocalEdges);
    expect(groups).toHaveLength(2);
    expect(groups[0].forward.id).toBe("e_ab");
    expect(groups[0].reverse?.id).toBe("e_ba");
    expect(groups[1].forward.id).toBe("e_dv");
    expect(groups[1].reverse).toBeNull();

    // Unchecked -> pair toggle writes a single bidirectional: true entry
    const bothOn = togglePassagePairOverride([], groups[0].forward, groups[0].reverse);
    expect(bothOn).toEqual([
      { from_location_id: HUB.id, to_location_id: DOCK.id, bidirectional: true },
    ]);
    expect(getPassagePairSelectionState(bothOn, groups[0].forward, groups[0].reverse)).toBe("both");

    // Unchecking reverse splits bidirectional into forward-only (bidirectional: false)
    const forwardOnly = togglePassageDirectionOverride(bothOn, DOCK.id, HUB.id, true);
    expect(forwardOnly).toEqual([
      { from_location_id: HUB.id, to_location_id: DOCK.id, bidirectional: false },
    ]);
    expect(getPassagePairSelectionState(forwardOnly, groups[0].forward, groups[0].reverse)).toBe(
      "forward_only"
    );

    // Re-checking reverse merges back into one normalized bidirectional: true entry
    const reMerged = togglePassageDirectionOverride(forwardOnly, DOCK.id, HUB.id, true);
    expect(reMerged).toEqual([
      { from_location_id: HUB.id, to_location_id: DOCK.id, bidirectional: true },
    ]);

    // Legacy omitted bidirectional defaults to true (ov.bidirectional !== false)
    const legacyOmitted = [
      { from_location_id: HUB.id, to_location_id: DOCK.id } as unknown as MovementPlan["known_secret_links"][number],
    ];
    expect(getPassagePairSelectionState(legacyOmitted, groups[0].forward, groups[0].reverse)).toBe(
      "both"
    );

    // Partial -> main pair toggle promotes to both; both -> clears
    const promoted = togglePassagePairOverride(forwardOnly, groups[0].forward, groups[0].reverse);
    expect(promoted).toEqual([
      { from_location_id: HUB.id, to_location_id: DOCK.id, bidirectional: true },
    ]);
    expect(togglePassagePairOverride(promoted, groups[0].forward, groups[0].reverse)).toEqual([]);

    // SSR: paired split chip has expand chevron + bidirectional label; partial shows -> and aria-checked="mixed"; one-way omits chevron
    const pairedHtml = renderToStaticMarkup(
      <TravelSettingsPanel
        speedInput="1"
        onChangeSpeed={() => {}}
        onBlurSpeed={() => {}}
        edges={reciprocalEdges}
        locations={[HUB, DOCK, VAULT]}
        unlockLore={true}
        knownSecretLinks={[]}
        bypassBlockedLinks={bothOn}
        onChangeKnownSecretLinks={() => {}}
        onChangeBypassBlockedLinks={() => {}}
        isLocked={false}
        defaultExpanded={true}
      />
    );
    expect(pairedHtml).toContain("schedule-override-split-chip");
    expect(pairedHtml).toContain("schedule-override-split-expand");
    expect(pairedHtml).toContain("Central Hub ↔ Skyline Dock");
    expect(pairedHtml).toContain("Skyline Dock → Secret Vault");

    const partialHtml = renderToStaticMarkup(
      <TravelSettingsPanel
        speedInput="1"
        onChangeSpeed={() => {}}
        onBlurSpeed={() => {}}
        edges={reciprocalEdges}
        locations={[HUB, DOCK, VAULT]}
        unlockLore={true}
        knownSecretLinks={[]}
        bypassBlockedLinks={forwardOnly}
        onChangeKnownSecretLinks={() => {}}
        onChangeBypassBlockedLinks={() => {}}
        isLocked={false}
        defaultExpanded={true}
      />
    );
    expect(partialHtml).toContain("is-partial");
    expect(partialHtml).toContain('aria-checked="mixed"');
    expect(partialHtml).toContain("Central Hub → Skyline Dock");

    // Reverse-only splitting & SSR state
    const reverseOnly = togglePassageDirectionOverride(bothOn, HUB.id, DOCK.id, true);
    expect(reverseOnly).toEqual([
      { from_location_id: DOCK.id, to_location_id: HUB.id, bidirectional: false },
    ]);
    expect(getPassagePairSelectionState(reverseOnly, groups[0].forward, groups[0].reverse)).toBe(
      "reverse_only"
    );
    const reversePartialHtml = renderToStaticMarkup(
      <TravelSettingsPanel
        speedInput="1"
        onChangeSpeed={() => {}}
        onBlurSpeed={() => {}}
        edges={reciprocalEdges}
        locations={[HUB, DOCK, VAULT]}
        unlockLore={true}
        knownSecretLinks={[]}
        bypassBlockedLinks={reverseOnly}
        onChangeKnownSecretLinks={() => {}}
        onChangeBypassBlockedLinks={() => {}}
        isLocked={false}
        defaultExpanded={true}
      />
    );
    expect(reversePartialHtml).toContain("is-partial");
    expect(reversePartialHtml).toContain('aria-checked="mixed"');
    expect(reversePartialHtml).toContain("Skyline Dock → Central Hub");

    // One-way-only passage omits split chip & expand chevron, and toggles bidirectional: false
    const oneWayOnlyEdges: LocationEdge[] = [
      { ...EDGES[0], id: "e_oneway_blocked", from_location_id: HUB.id, to_location_id: DOCK.id, is_blocked: true },
    ];
    const oneWayToggled = togglePassagePairOverride([], oneWayOnlyEdges[0], null);
    expect(oneWayToggled).toEqual([
      { from_location_id: HUB.id, to_location_id: DOCK.id, bidirectional: false },
    ]);
    expect(togglePassagePairOverride(oneWayToggled, oneWayOnlyEdges[0], null)).toEqual([]);

    const oneWayHtml = renderToStaticMarkup(
      <TravelSettingsPanel
        speedInput="1"
        onChangeSpeed={() => {}}
        onBlurSpeed={() => {}}
        edges={oneWayOnlyEdges}
        locations={[HUB, DOCK, VAULT]}
        unlockLore={false}
        knownSecretLinks={[]}
        bypassBlockedLinks={oneWayToggled}
        onChangeKnownSecretLinks={() => {}}
        onChangeBypassBlockedLinks={() => {}}
        isLocked={false}
        defaultExpanded={true}
      />
    );
    expect(oneWayHtml).not.toContain("schedule-override-split-chip");
    expect(oneWayHtml).not.toContain("schedule-override-split-expand");
    expect(oneWayHtml).toContain("Central Hub → Skyline Dock");

    // Locked panel disables inputs and expand controls
    const lockedHtml = renderToStaticMarkup(
      <TravelSettingsPanel
        speedInput="1"
        onChangeSpeed={() => {}}
        onBlurSpeed={() => {}}
        edges={reciprocalEdges}
        locations={[HUB, DOCK, VAULT]}
        unlockLore={true}
        knownSecretLinks={[]}
        bypassBlockedLinks={bothOn}
        onChangeKnownSecretLinks={() => {}}
        onChangeBypassBlockedLinks={() => {}}
        isLocked={true}
        defaultExpanded={true}
      />
    );
    expect(lockedHtml).toContain("is-disabled");
    expect(lockedHtml).toContain('disabled=""');
  });
});
