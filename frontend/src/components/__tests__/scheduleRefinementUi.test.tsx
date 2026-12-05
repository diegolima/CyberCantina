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
  detectRoutineDaysPreset,
  findRoutineScheduleOverlaps,
  formatLingerMinutes,
  formatRoutineDaysLabel,
  getRouteStopsFromPlan,
  normalizeRoutineDays,
  parseLingerInput,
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
        onToggleSecretLink={() => {}}
        onToggleBlockedLink={() => {}}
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
        onToggleSecretLink={() => {}}
        onToggleBlockedLink={() => {}}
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
        setMoveTargets={() => {}}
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
        getMoveTarget={() => DOCK.id}
        handleRelocateChar={async () => {}}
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
});
