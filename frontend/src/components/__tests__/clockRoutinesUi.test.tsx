import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  LocationEdge,
  LocationNode,
  MovementPlan,
  PartyRecord,
  WorldRecord,
} from "../../types";

const TEST_DEPTH_LABELS: Record<1 | 2 | 3 | 4, string> = {
  1: "Region",
  2: "Area",
  3: "Structure",
  4: "Floor",
};
import {
  buildUnitMovementOverlays,
  detectRoutineOverlapWarnings,
  evaluateRoutinePlanDisplay,
  formatTransitStatusLabel,
  hasDuplicateRoutineTimes,
  hasInvalidRoutineTimes,
  isWorldClockParseable,
  normalizeRoutineHhmm,
  sortRoutineEntries,
} from "../../utils/movementHelpers";
import {
  getCharacterStartingLocations,
  reconcileStateOnWorldChange,
  toCharacterRoutinesPayload,
  toStartingNpcPartyPayload,
} from "../newCampaignHelpers";
import { NewCampaignModal } from "../NewCampaignModal";
import { MovementPlanEditor } from "../party/MovementPlanEditor";
import { RoutineStopsEditor } from "../party/RoutineStopsEditor";
import { PartyManagementModal } from "../party/PartyManagementModal";
import { CharacterRow } from "../inspector/CharacterRow";
import { CampaignCharacterStateTab } from "../world/codexCharacter/CampaignCharacterStateTab";
import { MapDetailsDrawer } from "../map/MapDetailsDrawer";

const HUB: LocationNode = {
  id: "loc_hub",
  world_id: "w1",
  name: "Station Hub",
  summary: "Main plaza",
  description: "Busy station.",
  environmental_tags: [],
  is_starting_location: true,
  ui_x: 120,
  ui_y: 120,
  is_visited: true,
};

const ALLEY: LocationNode = {
  id: "loc_alley",
  world_id: "w1",
  name: "East Alley",
  summary: "Dim passage",
  description: "Steamy vents.",
  environmental_tags: [],
  is_starting_location: false,
  is_character_starting_location: true,
  ui_x: 340,
  ui_y: 120,
  is_visited: false,
};

const VAULT: LocationNode = {
  id: "loc_vault",
  world_id: "w1",
  name: "Secret Vault",
  summary: "Hidden vault",
  description: "Classified.",
  environmental_tags: [],
  is_starting_location: false,
  is_character_starting_location: false,
  ui_x: 560,
  ui_y: 120,
  is_visited: false,
};

const EDGES: LocationEdge[] = [
  {
    id: "e_hub_alley",
    world_id: "w1",
    from_location_id: HUB.id,
    to_location_id: ALLEY.id,
    direction_label: "East",
    compass_direction: "E",
    distance_meters: 700,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  },
  {
    id: "e_alley_hub",
    world_id: "w1",
    from_location_id: ALLEY.id,
    to_location_id: HUB.id,
    direction_label: "West",
    compass_direction: "W",
    distance_meters: 700,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  },
  {
    id: "e_alley_vault",
    world_id: "w1",
    from_location_id: ALLEY.id,
    to_location_id: VAULT.id,
    direction_label: "Hidden Door",
    compass_direction: "E",
    distance_meters: 700,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: true,
  },
];

function makeChar(id: string, name: string): CharacterRecord {
  return {
    id,
    version: 1,
    world_id: "w1",
    name,
    tagline: "Courier",
    physical_appearance: "Jacket",
    core_persona: "Punctual.",
    communication_style: ["Direct"],
    quirks_flaws: [],
    moral_code: ["Duty"],
    baseline_psyche: {
      mood_label: "Steady",
      valence: 0,
      arousal: 0.3,
      core_drive: "Timing",
      core_fear: "Delays",
      default_want: "Keep schedule.",
      default_plan: "Patrol.",
    },
    voice_anchors: [],
    equipped: [],
    inventory: [],
    memory_shards: [],
    initial_message: "",
    tags: [],
    creator: "test",
    creator_notes: "",
    portraits: {},
    gallery: [],
    created_at: "2026-01-01T00:00:00Z",
  };
}

const KIRA = makeChar("char_kira", "Kira");
const SOLIS = makeChar("char_solis", "Solis");

function makeSnap(cid: string, locId: string, plan?: MovementPlan | null): CharacterStateSnapshot {
  return {
    turn_id: "t1",
    character_id: cid,
    current_location_id: locId,
    mood_label: "focused",
    valence: 0.1,
    arousal: 0.3,
    active_want: "Keep schedule.",
    active_plan: "Patrol.",
    relationship_notes: {},
    inventory: [],
    movement_plan: plan ?? null,
  };
}

describe("Clock-Driven Routines Frontend Helpers & UI", () => {
  it("parses canonical clocks, sorts/validates routine entries, and computes overlap warnings & overlays", () => {
    expect(isWorldClockParseable("2084-06-15 08:30")).toBe(true);
    expect(isWorldClockParseable("Era of Frost, Dawn")).toBe(false);
    expect(normalizeRoutineHhmm("8:05")).toBe("08:05");
    expect(normalizeRoutineHhmm("25:00")).toBeNull();

    const unsorted = [
      { target_time: "18:00", location_id: HUB.id, label: "Evening return" },
      { target_time: "08:00", location_id: ALLEY.id, label: "Morning sweep" },
    ];
    expect(sortRoutineEntries(unsorted).map((e) => e.target_time)).toEqual(["08:00", "18:00"]);
    expect(hasDuplicateRoutineTimes(unsorted)).toBe(false);
    expect(
      hasDuplicateRoutineTimes([
        { target_time: "09:00", location_id: HUB.id },
        { target_time: "9:00", location_id: ALLEY.id },
      ])
    ).toBe(true);

    // 700m = 10m walk, but stops are only 5m apart -> tight-overlap warning
    const warnings = detectRoutineOverlapWarnings({
      entries: [
        { target_time: "10:00", location_id: ALLEY.id },
        { target_time: "10:05", location_id: HUB.id },
      ],
      startLocationId: HUB.id,
      edges: EDGES,
      locNameById: { [HUB.id]: HUB.name, [ALLEY.id]: ALLEY.name },
    });
    expect(warnings.length).toBeGreaterThan(0);
    expect(warnings[0]).toContain("exceeding the 5m gap");

    // evaluateRoutinePlanDisplay: upcoming <= 30m vs already-at-target silence vs overdue vs __secret__
    const basePlan: MovementPlan = {
      mode: "routine",
      target_location_ids: [],
      loop: true,
      dwell_minutes: 0,
      unit_speed_modifier: 1,
      known_secret_links: [],
      bypass_blocked_links: [],
      routine_entries: [{ target_time: "09:00", location_id: ALLEY.id, label: "Check vents" }],
      status: "dwelling",
      status_reason: null,
      target_index: 0,
      waypoints: [HUB.id, ALLEY.id],
      leg_elapsed_minutes: 0,
      dwell_remaining_minutes: 0,
      in_transit: false,
      scheduled_departure_at: "2084-06-15 08:50",
      scheduled_arrival_at: "2084-06-15 09:00",
    };
    const locNames = { [HUB.id]: HUB.name, [ALLEY.id]: ALLEY.name, [VAULT.id]: VAULT.name };

    const upcoming = evaluateRoutinePlanDisplay({
      plan: basePlan,
      currentLocationId: HUB.id,
      worldTimestamp: "2084-06-15 08:35",
      edges: EDGES,
      locNameById: locNames,
    });
    expect(upcoming.cueKind).toBe("upcoming");
    expect(upcoming.approachingMinutes).toBe(15);
    expect(upcoming.herePill?.tone).toBe("upcoming");

    const atTarget = evaluateRoutinePlanDisplay({
      plan: basePlan,
      currentLocationId: ALLEY.id,
      worldTimestamp: "2084-06-15 08:35",
      edges: EDGES,
      locNameById: locNames,
    });
    expect(atTarget.isAtTargetRoom).toBe(true);
    expect(atTarget.cueKind).toBe("none");
    expect(atTarget.herePill).toBeNull();

    const overduePlan: MovementPlan = {
      ...basePlan,
      delayed_target_location_id: ALLEY.id,
      delayed_target_time: "09:00",
      delayed_label: "Check vents",
      late_by_minutes: 14,
    };
    const overdue = evaluateRoutinePlanDisplay({
      plan: overduePlan,
      currentLocationId: HUB.id,
      worldTimestamp: "2084-06-15 09:04",
      edges: EDGES,
      locNameById: locNames,
    });
    expect(overdue.cueKind).toBe("overdue");
    expect(overdue.herePill?.tone).toBe("overdue");
    expect(overdue.herePill?.label).toContain("14m");

    const secretPlan: MovementPlan = {
      ...basePlan,
      routine_entries: [{ target_time: "22:00", location_id: "__secret__", label: null }],
    };
    const secretDisp = evaluateRoutinePlanDisplay({
      plan: secretPlan,
      currentLocationId: HUB.id,
      worldTimestamp: "2084-06-15 21:00",
      edges: EDGES,
      locNameById: locNames,
    });
    expect(secretDisp.isSecretTarget).toBe(true);
    expect(secretDisp.elsewhereLabel).toContain("22:00");
    expect(secretDisp.elsewhereLabel).not.toContain("Secret Vault");

    // Mode 2 formatTransitStatusLabel & dashed overlay projection
    const statusStr = formatTransitStatusLabel(basePlan, locNames, undefined, "2084-06-15 08:35");
    expect(statusStr).toContain("East Alley");
    expect(statusStr.toLowerCase()).not.toContain("party");

    const overlays = buildUnitMovementOverlays(
      [],
      { [SOLIS.id]: makeSnap(SOLIS.id, HUB.id, basePlan) },
      { [SOLIS.id]: SOLIS },
      EDGES
    );
    expect(overlays).toHaveLength(1);
    expect(overlays[0].waypointPairs).toEqual([{ fromId: HUB.id, toId: ALLEY.id }]);
  });

  it("renders MovementPlanEditor Mode 1/2 switcher, custom-calendar lock, and __secret__ notice", () => {
    const routinePlan: MovementPlan = {
      mode: "routine",
      target_location_ids: [],
      loop: true,
      dwell_minutes: 0,
      unit_speed_modifier: 1,
      known_secret_links: [],
      bypass_blocked_links: [],
      routine_entries: [
        { target_time: "09:00", location_id: ALLEY.id, label: "Market" },
        { target_time: "22:00", location_id: "__secret__", label: null },
      ],
      status: "dwelling",
      status_reason: null,
      target_index: 0,
      waypoints: [HUB.id, ALLEY.id],
      leg_elapsed_minutes: 0,
      dwell_remaining_minutes: 0,
      in_transit: false,
    };

    // Custom calendar locks Mode 2 and explains why
    const lockedHtml = renderToStaticMarkup(
      <MovementPlanEditor
        unitKind="solo"
        unitId={SOLIS.id}
        unitLabel="Solis"
        currentLocationId={HUB.id}
        locations={[HUB, ALLEY]}
        edges={EDGES}
        revealedEdgeIds={[]}
        unlockLore={false}
        worldTimestamp="Era of Frost, High Sun"
        onSave={() => {}}
      />
    );
    expect(lockedHtml).toContain("schedule-editor");
    expect(lockedHtml).toContain("Requires a YYYY-MM-DD HH:MM world clock");
    expect(lockedHtml).toContain("Daily clock routines are disabled on custom non-timestamp calendars");

    // Player Mode editing Mode 2 routine with a redacted __secret__ stop surfaces notice cleanly
    const secretEditHtml = renderToStaticMarkup(
      <MovementPlanEditor
        unitKind="solo"
        unitId={SOLIS.id}
        unitLabel="Solis"
        currentLocationId={HUB.id}
        existingPlan={routinePlan}
        locations={[HUB, ALLEY]}
        edges={EDGES}
        revealedEdgeIds={[]}
        unlockLore={false}
        worldTimestamp="2084-06-15 08:30"
        onSave={() => {}}
      />
    );
    expect(secretEditHtml).toContain("routine-notice-info");
    expect(secretEditHtml).toContain("secret");
    expect(secretEditHtml).not.toContain("Secret Vault");

    // Overlap warning renders for tight consecutive stops
    const overlapPlan: MovementPlan = {
      ...routinePlan,
      routine_entries: [
        { target_time: "10:00", location_id: ALLEY.id },
        { target_time: "10:05", location_id: HUB.id },
      ],
    };
    const overlapHtml = renderToStaticMarkup(
      <MovementPlanEditor
        unitKind="solo"
        unitId={SOLIS.id}
        unitLabel="Solis"
        currentLocationId={HUB.id}
        existingPlan={overlapPlan}
        locations={[HUB, ALLEY]}
        edges={EDGES}
        revealedEdgeIds={[]}
        unlockLore={false}
        worldTimestamp="2084-06-15 08:30"
        onSave={() => {}}
      />
    );
    expect(overlapHtml).toContain("routine-overlap-warning");
    expect(overlapHtml).toContain("exceeding the 5m gap");
  });

  it("gates Step 3 routines cleanly and serializes solo & NPC party routine payloads", () => {
    const allowedLocIds = new Set([HUB.id, ALLEY.id]);

    // Helper serialization omits empty routines / unsupported clocks and preserves valid stops when enabled
    expect(
      toCharacterRoutinesPayload({
        charRoutines: {
          [KIRA.id]: { routine_entries: [], unit_speed_modifier: 1 },
          [SOLIS.id]: {
            routine_entries: [{ target_time: "14:00", location_id: HUB.id, label: "Ops" }],
            unit_speed_modifier: 1,
          },
        },
        soloCharIds: new Set([KIRA.id, SOLIS.id]),
        allowedLocIds,
        routinesSupported: false,
      })
    ).toBeUndefined();

    expect(
      toCharacterRoutinesPayload({
        charRoutines: {
          [KIRA.id]: { routine_entries: [], unit_speed_modifier: 1 },
          [SOLIS.id]: {
            routine_entries: [{ target_time: "14:00", location_id: HUB.id, label: "Ops" }],
            unit_speed_modifier: 1,
          },
        },
        soloCharIds: new Set([KIRA.id, SOLIS.id]),
        allowedLocIds,
        routinesSupported: true,
      })
    ).toEqual({
      [SOLIS.id]: {
        routine_entries: [{ target_time: "14:00", location_id: HUB.id, label: "Ops" }],
        unit_speed_modifier: 1,
      },
    });

    expect(
      toStartingNpcPartyPayload(
        [
          {
            id: "p1",
            member_ids: [KIRA.id, SOLIS.id],
            location_id: ALLEY.id,
            leader_id: KIRA.id,
            name: "Duo",
            shared_goal: "",
            routine: {
              routine_entries: [{ target_time: "09:30", location_id: HUB.id, label: "Report" }],
              unit_speed_modifier: 1,
            },
          },
        ],
        allowedLocIds,
        true
      )
    ).toEqual([
      {
        member_ids: [KIRA.id, SOLIS.id],
        location_id: ALLEY.id,
        leader_id: KIRA.id,
        name: "Duo",
        shared_goal: null,
        routine: {
          routine_entries: [{ target_time: "09:30", location_id: HUB.id, label: "Report" }],
          unit_speed_modifier: 1,
        },
      },
    ]);

    const makeWorld = (startingTs: string, locs: LocationNode[]): WorldRecord => ({
      id: "w1",
      name: "Clock World",
      global_rules: {
        genre: "Cyberpunk Noir",
        tone: "Grounded",
        setting_overview: "Test orbital sector.",
        tech_or_magic_rules: "Standard",
        describe_on_first_visit: true,
        auto_spawn_props_on_search_crit: false,
        starting_timestamp: startingTs,
      },
      locations: locs,
      edges: EDGES,
      containers: [],
      lore_nodes: [],
      created_at: "2026-01-01T00:00:00Z",
    });

    // World switch to custom clock clears drafted routines; valid 2+ spawn clock preserves valid stops
    const clearedCustom = reconcileStateOnWorldChange({
      world: makeWorld("12th of Frostfall", [HUB, ALLEY]),
      charLocationMap: { [SOLIS.id]: ALLEY.id },
      draftNpcParties: [],
      charRoutines: {
        [SOLIS.id]: {
          routine_entries: [{ target_time: "09:00", location_id: ALLEY.id }],
          unit_speed_modifier: 1,
        },
      },
    });
    expect(clearedCustom.charRoutines).toEqual({});

    const keptValid = reconcileStateOnWorldChange({
      world: makeWorld("2084-06-15 08:00", [HUB, ALLEY, VAULT]),
      charLocationMap: { [SOLIS.id]: ALLEY.id },
      draftNpcParties: [],
      charRoutines: {
        [SOLIS.id]: {
          routine_entries: [
            { target_time: "09:00", location_id: ALLEY.id },
            { target_time: "12:00", location_id: VAULT.id }, // stripped because VAULT is not a spawn loc!
          ],
          unit_speed_modifier: 1,
        },
      },
    });
    expect(keptValid.charRoutines[SOLIS.id]?.routine_entries).toEqual([
      { target_time: "09:00", location_id: ALLEY.id, label: null },
    ]);

    // Step 3 RoutineStopsEditor & NewCampaignModal mount cleanly
    const stopsHtml = renderToStaticMarkup(
      <RoutineStopsEditor
        unitLabel="Solis"
        startLocationId={HUB.id}
        entries={[{ target_time: "09:00", location_id: ALLEY.id, label: "Sweep" }]}
        speedInput="1"
        onChangeEntries={() => {}}
        onChangeSpeed={() => {}}
        locations={[HUB, ALLEY]}
        edges={EDGES}
      />
    );
    expect(stopsHtml).toContain("routine-stops-editor");

    const modalHtml = renderToStaticMarkup(
      <NewCampaignModal
        worlds={[makeWorld("2084-06-15 08:00", [HUB, ALLEY, VAULT])]}
        characters={[KIRA, SOLIS]}
        personas={[]}
        initialWorldId="w1"
        onClose={() => {}}
        onCreate={async () => {}}
      />
    );
    expect(modalHtml).toContain("Clock World");
  });

  it("renders PartyManagementModal Mode 2 chips, CharacterRow Here/Elsewhere pills, Codex banner, and GM-only MapDetailsDrawer routes", () => {
    const routinePlan: MovementPlan = {
      mode: "routine",
      target_location_ids: [],
      loop: true,
      dwell_minutes: 0,
      unit_speed_modifier: 1,
      known_secret_links: [],
      bypass_blocked_links: [],
      routine_entries: [
        { target_time: "09:00", location_id: ALLEY.id, label: "Sweep" },
        { target_time: "22:00", location_id: "__secret__", label: null },
      ],
      status: "dwelling",
      status_reason: null,
      target_index: 0,
      waypoints: [HUB.id, ALLEY.id],
      leg_elapsed_minutes: 0,
      dwell_remaining_minutes: 0,
      in_transit: false,
      scheduled_departure_at: "2084-06-15 08:50",
      scheduled_arrival_at: "2084-06-15 09:00",
    };

    const gmPlan: MovementPlan = {
      ...routinePlan,
      routine_entries: [
        { target_time: "09:00", location_id: ALLEY.id, label: "Sweep" },
        { target_time: "22:00", location_id: VAULT.id, label: "Secret drop" },
      ],
    };

    const npcParty: PartyRecord = {
      id: "party_1",
      name: "Night Watch",
      leader_id: SOLIS.id,
      member_ids: [SOLIS.id, KIRA.id],
      location_id: HUB.id,
      movement_plan: routinePlan,
    };

    // PartyManagementModal in Player Mode (only visible non-secret locations in bundle) masks __secret__ without leaking Secret Vault
    const partyModalHtml = renderToStaticMarkup(
      <PartyManagementModal
        isOpen
        onClose={() => {}}
        parties={[npcParty]}
        activeLocationId={HUB.id}
        locations={[HUB, ALLEY]}
        edges={EDGES}
        revealedEdgeIds={[]}
        visitedLocationIds={[HUB.id]}
        unlockLore={false}
        presentCharacterIds={[SOLIS.id, KIRA.id]}
        characterRecords={{ [SOLIS.id]: SOLIS, [KIRA.id]: KIRA }}
        characterStates={{
          [SOLIS.id]: makeSnap(SOLIS.id, HUB.id),
          [KIRA.id]: makeSnap(KIRA.id, HUB.id),
        }}
        worldTimestamp="2084-06-15 08:35"
        onSubmitPartyTurn={() => {}}
        onOverrideCharacterLocation={() => {}}
        onCreateNpcParty={() => {}}
        onDisbandNpcParty={() => {}}
      />
    );
    expect(partyModalHtml).toContain("routine-stop-chips");
    expect(partyModalHtml).toContain("09:00 East Alley");
    expect(partyModalHtml).toContain("22:00 Secret");
    expect(partyModalHtml).not.toContain("Secret Vault");

    // Solo characters collapsible toggle renders cleanly with count
    const soloPartyModalHtml = renderToStaticMarkup(
      <PartyManagementModal
        isOpen
        onClose={() => {}}
        parties={[]}
        activeLocationId={HUB.id}
        locations={[HUB, ALLEY]}
        edges={EDGES}
        revealedEdgeIds={[]}
        visitedLocationIds={[HUB.id]}
        unlockLore={false}
        presentCharacterIds={[]}
        characterRecords={{ [SOLIS.id]: SOLIS }}
        characterStates={{
          [SOLIS.id]: makeSnap(SOLIS.id, ALLEY.id, routinePlan),
        }}
        worldTimestamp="2084-06-15 08:35"
        onSubmitPartyTurn={() => {}}
        onOverrideCharacterLocation={() => {}}
        onCreateNpcParty={() => {}}
        onDisbandNpcParty={() => {}}
      />
    );
    expect(soloPartyModalHtml).toContain("Solo Characters (1)");

    // CharacterRow: Here shows schedulePill; Elsewhere omits schedulePill
    const rowHereHtml = renderToStaticMarkup(
      <CharacterRow
        character={SOLIS}
        state={makeSnap(SOLIS.id, HUB.id, routinePlan)}
        isPresent
        schedulePill={{ label: "15m", tone: "upcoming", title: "Departs soon" }}
      />
    );
    expect(rowHereHtml).toContain("schedule-pill--upcoming");
    expect(rowHereHtml).toContain("15m");

    const rowElsewhereHtml = renderToStaticMarkup(
      <CharacterRow
        character={SOLIS}
        state={makeSnap(SOLIS.id, ALLEY.id, routinePlan)}
        isPresent={false}
        elsewhereLocationName="East Alley"
        transitStatusLabel="Due East Alley · 09:00"
        schedulePill={{ label: "15m", tone: "upcoming" }}
      />
    );
    expect(rowElsewhereHtml).not.toContain("schedule-pill--upcoming");
    expect(rowElsewhereHtml).toContain("Due East Alley · 09:00");

    // CampaignCharacterStateTab renders schedule pill + codex-routine-summary-banner
    const codexTabHtml = renderToStaticMarkup(
      <CampaignCharacterStateTab
        character={SOLIS}
        state={makeSnap(SOLIS.id, HUB.id, routinePlan)}
        isPresent
        schedulePill={{ label: "14m late", tone: "overdue", title: "Delayed" }}
        routineScheduleSummary="Sweep at East Alley — due by 09:00 (running 14m late)"
        characterNameMap={{ [SOLIS.id]: "Solis" }}
        isActive
      />
    );
    expect(codexTabHtml).toContain("schedule-pill--overdue");
    expect(codexTabHtml).toContain("codex-routine-summary-banner");
    expect(codexTabHtml).toContain("Sweep at East Alley");

    // MapDetailsDrawer hides GM Active Off-Screen Routes in Player Mode, shows Mode 2 stop chips in GM Mode
    const drawerPlayerHtml = renderToStaticMarkup(
      <MapDetailsDrawer
        mode="campaign"
        selectedLocation={HUB}
        selectedContainer={null}
        containers={[]}
        allLocations={[HUB, ALLEY, VAULT]}
        allEdges={EDGES}
        dynamicPortalIds={new Set()}
        externalPortals={[]}
        containerStats={null}
        activeLocId={HUB.id}
        unlockLore={false}
        parties={[]}
        characterStates={{ [SOLIS.id]: makeSnap(SOLIS.id, HUB.id, gmPlan) }}
        characterRecords={{ [SOLIS.id]: SOLIS }}
        worldTimestamp="2084-06-15 08:35"
        depthLabels={TEST_DEPTH_LABELS}
        onClose={() => {}}
        onPatchLocation={() => {}}
        onPatchContainer={() => {}}
        onResetCoordinates={() => {}}
        onDrillIntoContainer={() => {}}
      />
    );
    expect(drawerPlayerHtml).not.toContain("Active Off-Screen Routes Here");

    const drawerGmHtml = renderToStaticMarkup(
      <MapDetailsDrawer
        mode="campaign"
        selectedLocation={VAULT}
        selectedContainer={null}
        containers={[]}
        allLocations={[HUB, ALLEY, VAULT]}
        allEdges={EDGES}
        dynamicPortalIds={new Set()}
        externalPortals={[]}
        containerStats={null}
        activeLocId={HUB.id}
        unlockLore
        parties={[]}
        characterStates={{ [SOLIS.id]: makeSnap(SOLIS.id, HUB.id, gmPlan) }}
        characterRecords={{ [SOLIS.id]: SOLIS }}
        worldTimestamp="2084-06-15 08:35"
        depthLabels={TEST_DEPTH_LABELS}
        onClose={() => {}}
        onPatchLocation={() => {}}
        onPatchContainer={() => {}}
        onResetCoordinates={() => {}}
        onDrillIntoContainer={() => {}}
      />
    );
    expect(drawerGmHtml).toContain("[GM] Active Off-Screen Routes Here");
    expect(drawerGmHtml).toContain("22:00 Secret Vault");
  });

  it("enforces frontend audit fixes: invalid times, rollover parity, lookahead, GM notice guard & fallback spawn dedup", () => {
    const locNames = { [HUB.id]: HUB.name, [ALLEY.id]: ALLEY.name, [VAULT.id]: VAULT.name };

    // 1. hasInvalidRoutineTimes + MovementPlanEditor disables Save Route when a time is cleared
    expect(hasInvalidRoutineTimes([{ target_time: "", location_id: HUB.id }])).toBe(true);
    expect(hasInvalidRoutineTimes([{ target_time: "09:00", location_id: HUB.id }])).toBe(false);

    const brokenTimePlan: MovementPlan = {
      mode: "routine",
      target_location_ids: [],
      loop: true,
      dwell_minutes: 0,
      unit_speed_modifier: 1,
      known_secret_links: [],
      bypass_blocked_links: [],
      routine_entries: [{ target_time: "", location_id: ALLEY.id }],
      status: "dwelling",
      status_reason: null,
      target_index: 0,
      waypoints: [HUB.id, ALLEY.id],
      leg_elapsed_minutes: 0,
      dwell_remaining_minutes: 0,
      in_transit: false,
    };
    const invalidSaveHtml = renderToStaticMarkup(
      <MovementPlanEditor
        unitKind="solo"
        unitId={SOLIS.id}
        unitLabel="Solis"
        currentLocationId={HUB.id}
        existingPlan={brokenTimePlan}
        locations={[HUB, ALLEY]}
        edges={EDGES}
        worldTimestamp="2084-06-15 08:30"
        onSave={() => {}}
      />
    );
    expect(invalidSaveHtml).toMatch(/disabled=""[^>]*>(?:<svg[^>]*>.*?<\/svg>)?<span>Save Schedule<\/span>/);

    // 2. GM Mode editing a deleted destination does NOT render Player-Mode secret redaction notice
    const deletedStopPlan: MovementPlan = {
      ...brokenTimePlan,
      routine_entries: [{ target_time: "09:00", location_id: "loc_deleted" }],
    };
    const gmDeletedHtml = renderToStaticMarkup(
      <MovementPlanEditor
        unitKind="solo"
        unitId={SOLIS.id}
        unitLabel="Solis"
        currentLocationId={HUB.id}
        existingPlan={deletedStopPlan}
        locations={[HUB, ALLEY, VAULT]}
        edges={EDGES}
        unlockLore
        worldTimestamp="2084-06-15 08:30"
        onSave={() => {}}
      />
    );
    expect(gmDeletedHtml).not.toContain("routine-notice-info");

    // 3. Rollover onto __secret__ clears stale depDt (no false 12.5h overdue), and lookahead <= 30m works
    const rollSecretPlan: MovementPlan = {
      ...brokenTimePlan,
      routine_entries: [
        { target_time: "09:00", location_id: HUB.id, label: "Hub" },
        { target_time: "22:00", location_id: "__secret__", label: null },
      ],
      target_index: 0,
      scheduled_arrival_at: "2084-06-15 09:00",
      scheduled_departure_at: "2084-06-15 09:00",
    };
    const rolledSecret = evaluateRoutinePlanDisplay({
      plan: rollSecretPlan,
      currentLocationId: HUB.id,
      worldTimestamp: "2084-06-15 09:30",
      edges: EDGES,
      locNameById: locNames,
    });
    expect(rolledSecret.targetTime).toBe("22:00");
    expect(rolledSecret.cueKind).toBe("none");

    // Standing at HUB at 09:50 before 10:00 HUB stop, next stop 10:25 ALLEY (dep 10:15, 25m away <= 30m)
    const lookaheadPlan: MovementPlan = {
      ...brokenTimePlan,
      routine_entries: [
        { target_time: "10:00", location_id: HUB.id, label: "Coffee" },
        { target_time: "10:25", location_id: ALLEY.id, label: "Sweep" },
      ],
      target_index: 0,
      scheduled_arrival_at: "2084-06-15 10:00",
    };
    const lookahead = evaluateRoutinePlanDisplay({
      plan: lookaheadPlan,
      currentLocationId: HUB.id,
      worldTimestamp: "2084-06-15 09:50",
      edges: EDGES,
      locNameById: locNames,
    });
    expect(lookahead.cueKind).toBe("upcoming");
    expect(lookahead.targetTime).toBe("10:25");

    // formatTransitStatusLabel matches evaluateRoutinePlanDisplay when currentLocationId + edges are passed
    expect(
      formatTransitStatusLabel(lookaheadPlan, locNames, undefined, "2084-06-15 09:50", HUB.id, EDGES)
    ).toBe(lookahead.elsewhereLabel);

    // 4. Fallback 1-room world without is_starting_location does NOT duplicate hub in getCharacterStartingLocations
    const singleFallbackWorld: WorldRecord = {
      id: "w_fallback",
      name: "One Room",
      global_rules: {
        genre: "Noir",
        tone: "Dark",
        setting_overview: "Single room.",
        tech_or_magic_rules: "None",
        describe_on_first_visit: true,
        auto_spawn_props_on_search_crit: false,
        starting_timestamp: "2084-06-15 08:00",
      },
      locations: [{ ...ALLEY, is_starting_location: false, is_character_starting_location: true }],
      edges: [],
      containers: [],
      lore_nodes: [],
      created_at: "2026-01-01T00:00:00Z",
    };
    expect(getCharacterStartingLocations(singleFallbackWorld)).toEqual([]);

    const filteredInCampaignAndOutHtml = renderToStaticMarkup(
      <RoutineStopsEditor
        unitKey="solis-1"
        unitLabel="Solis"
        entries={[
          { target_time: "09:00", location_id: HUB.id, label: "Weekday Lab", days_of_week: [0, 1, 2, 3, 4] },
          { target_time: "11:00", location_id: ALLEY.id, label: "Weekend Walk", days_of_week: [5, 6] },
        ]}
        speedInput="1"
        onChangeEntries={() => {}}
        onChangeSpeed={() => {}}
        locations={[HUB, ALLEY]}
        initialDayFilter="weekdays"
      />
    );
    expect(filteredInCampaignAndOutHtml).toContain("Weekday Lab");
    expect(filteredInCampaignAndOutHtml).not.toContain("Weekend Walk");
    expect(filteredInCampaignAndOutHtml).toContain("Weekdays (1)");
    expect(filteredInCampaignAndOutHtml).toContain("Weekends (1)");
  });
});
