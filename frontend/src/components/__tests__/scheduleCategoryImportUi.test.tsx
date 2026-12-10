import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  SECRET_ROUTINE_LOCATION_SENTINEL,
  USER_PARTY_MEMBER_ID,
  type AppointmentEntry,
  type CampaignStateBundle,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type LocationEdge,
  type LocationNode,
  type MovementPlan,
  type PartyRecord,
  type ScheduleCopySource,
  type TurnNodeRecord,
  type WorldRecord,
} from "../../types";
import { MAX_APPOINTMENTS_PER_UNIT } from "../../utils/appointmentHelpers";
import {
  buildCampaignScheduleCopySources,
  buildStep3ScheduleCopySources,
  copyAppointmentsFromSource,
  copyRouteFromSource,
  copyRoutineFromSource,
  getEligibleAppointmentSources,
  getEligibleRouteSources,
  getEligibleRoutineSources,
} from "../../utils/scheduleImportHelpers";
import { AddCampaignCharacterModal } from "../inspector/AddCampaignCharacterModal";
import { NewCampaignNpcPartyBuilder } from "../newCampaign/NewCampaignNpcPartyBuilder";
import { NewCampaignPartiesStep } from "../newCampaign/NewCampaignPartiesStep";
import { ScheduleEditor } from "../party/ScheduleEditor";
import { ScheduleImportPopover } from "../party/ScheduleImportPopover";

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
  is_visited: true,
};

const DOCKS: LocationNode = {
  id: "loc_docks",
  world_id: "w1",
  name: "Orbital Docks",
  summary: "Cargo bay",
  description: "Docking ring.",
  environmental_tags: [],
  is_starting_location: false,
  is_character_starting_location: true,
  ui_x: 520,
  ui_y: 120,
  is_visited: true,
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
  ui_x: 700,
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
    id: "e_alley_docks",
    world_id: "w1",
    from_location_id: ALLEY.id,
    to_location_id: DOCKS.id,
    direction_label: "East",
    compass_direction: "E",
    distance_meters: 700,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  },
  {
    id: "e_docks_vault",
    world_id: "w1",
    from_location_id: DOCKS.id,
    to_location_id: VAULT.id,
    direction_label: "South",
    compass_direction: "S",
    distance_meters: 400,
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
    tagline: "Crew",
    physical_appearance: "Jacket.",
    core_persona: "Focused.",
    communication_style: ["Terse"],
    quirks_flaws: [],
    moral_code: ["Neutral"],
    baseline_psyche: {
      mood_label: "Steady",
      valence: 0,
      arousal: 0.2,
      core_drive: "Work",
      core_fear: "Failure",
      default_want: "Hold",
      default_plan: "Wait",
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

function makePlan(partial: Partial<MovementPlan>): MovementPlan {
  return {
    mode: "routine",
    target_location_ids: [],
    loop: false,
    dwell_minutes: 0,
    unit_speed_modifier: 1,
    known_secret_links: [],
    bypass_blocked_links: [],
    status: "paused_on_scene",
    target_index: 0,
    waypoints: [],
    leg_elapsed_minutes: 0,
    dwell_remaining_minutes: 0,
    in_transit: false,
    ...partial,
  };
}

function makeSnap(
  cid: string,
  locId: string,
  plan?: MovementPlan | null
): CharacterStateSnapshot {
  return {
    turn_id: "t1",
    character_id: cid,
    current_location_id: locId,
    mood_label: "Steady",
    valence: 0,
    arousal: 0.2,
    active_want: "Hold",
    active_plan: "Wait",
    relationship_notes: {},
    equipped: [],
    inventory: [],
    unlocked_persona_keys: [],
    persona_knowledge_provenance: {},
    physical_stance: "standing",
    physical_context: "",
    movement_plan: plan ?? null,
  };
}

describe("Per-Category Schedule Import helpers & UI", () => {
  it("collects solo, paused-in-party, and NPC party sources while excluding Player Party and self", () => {
    const kira = makeChar("char_kira", "Kira");
    const solis = makeChar("char_solis", "Solis");
    const vega = makeChar("char_vega", "Vega");

    const playerParty: PartyRecord = {
      id: "party_player",
      name: "Your Party",
      member_ids: [USER_PARTY_MEMBER_ID, vega.id],
      leader_id: USER_PARTY_MEMBER_ID,
      location_id: HUB.id,
      movement_plan: makePlan({
        routine_entries: [{ target_time: "09:00", location_id: ALLEY.id, label: "Player patrol" }],
      }),
    };
    const npcParty: PartyRecord = {
      id: "party_guard",
      name: "Dock Security",
      member_ids: [kira.id, solis.id],
      leader_id: kira.id,
      location_id: ALLEY.id,
      movement_plan: makePlan({
        mode: "manual",
        route_stops: [
          { location_id: ALLEY.id, label: "Gate", linger_minutes: 15 },
          { location_id: DOCKS.id, label: "Pier", linger_minutes: 30 },
        ],
        target_location_ids: [ALLEY.id, DOCKS.id],
        loop: true,
      }),
    };

    const sources = buildCampaignScheduleCopySources({
      characterRecords: {
        [kira.id]: kira,
        [solis.id]: solis,
        [vega.id]: vega,
      },
      characterStates: {
        [kira.id]: makeSnap(
          kira.id,
          HUB.id,
          makePlan({
            routine_entries: [
              { target_time: "08:00", location_id: HUB.id, label: "Shift" },
              { target_time: "18:00", location_id: DOCKS.id, label: "Inspect" },
            ],
          })
        ),
        [vega.id]: makeSnap(
          vega.id,
          HUB.id,
          makePlan({
            status: "paused_in_player_party",
            routine_entries: [{ target_time: "12:00", location_id: ALLEY.id, label: "Lunch" }],
          })
        ),
      },
      parties: [playerParty, npcParty],
    });

    // Player Party excluded; NPC Party included; paused Vega flagged
    expect(sources.map((s) => `${s.unitKind}:${s.unitId}`)).toEqual([
      `solo:${kira.id}`,
      `solo:${vega.id}`,
      `party:${npcParty.id}`,
    ]);
    expect(sources.find((s) => s.unitId === vega.id)?.isPausedInParty).toBe(true);
    expect(sources.find((s) => s.unitId === npcParty.id)?.unitKind).toBe("party");

    // Self-exclusion respects unitKind + unitId
    const routinesForKira = getEligibleRoutineSources({
      sources,
      excludeUnitKind: "solo",
      excludeUnitId: kira.id,
    });
    expect(routinesForKira.map((r) => r.unitId)).toEqual([vega.id]);
    expect(routinesForKira[0].summary).toBe("1 stop · 12:00");
  });

  it("filters past, arrived, and secret appointments, flags duplicates, supports All(N), and caps at 24", () => {
    const now = "2084-06-15 10:00";
    const allowed = new Set([HUB.id, ALLEY.id, DOCKS.id]);
    const locNames = { [HUB.id]: HUB.name, [ALLEY.id]: ALLEY.name, [DOCKS.id]: DOCKS.name };

    const sources: ScheduleCopySource[] = [
      {
        unitKind: "solo",
        unitId: "char_kira",
        unitName: "Kira",
        isPausedInParty: false,
        plan: {
          appointments: [
            // Past -> excluded
            {
              id: "a_past",
              scheduled_arrival_at: "2084-06-15 09:00",
              location_id: ALLEY.id,
              label: "Past",
            },
            // Completed -> excluded
            {
              id: "a_arrived",
              scheduled_arrival_at: "2084-06-15 15:00",
              location_id: ALLEY.id,
              label: "Done",
              arrived_at: "2084-06-15 09:30",
            },
            // Secret -> excluded
            {
              id: "a_secret",
              scheduled_arrival_at: "2084-06-15 16:00",
              location_id: SECRET_ROUTINE_LOCATION_SENTINEL,
              label: null,
            },
            // Duplicate of target's 12:00 -> listed as Already scheduled
            {
              id: "a_dup",
              scheduled_arrival_at: "2084-06-15 12:00",
              location_id: ALLEY.id,
              label: "Noon check",
            },
            // Two valid importable upcoming entries
            {
              id: "a_ok1",
              scheduled_arrival_at: "2084-06-15 14:00",
              location_id: DOCKS.id,
              label: "Dock briefing",
            },
            {
              id: "a_ok2",
              scheduled_arrival_at: "2084-06-15 18:00",
              location_id: HUB.id,
              label: "Evening shift",
            },
          ],
        },
      },
      {
        unitKind: "solo",
        unitId: "char_secret_only",
        unitName: "Phantom",
        plan: {
          appointments: [
            {
              id: "a_hidden",
              scheduled_arrival_at: "2084-06-15 17:00",
              location_id: VAULT.id,
              label: "Vault",
            },
          ],
        },
      },
    ];

    const existing: AppointmentEntry[] = [
      {
        id: "target_1",
        scheduled_arrival_at: "2084-06-15 12:00",
        location_id: HUB.id,
        label: "Existing noon",
      },
    ];

    const res = getEligibleAppointmentSources({
      sources,
      excludeUnitKind: "solo",
      excludeUnitId: "char_target",
      allowedLocationIds: allowed,
      locNameById: locNames,
      worldTimestamp: now,
      existingAppointments: existing,
    });

    expect(res.sources).toHaveLength(1);
    expect(res.sources[0].unitName).toBe("Kira");
    expect(res.sources[0].importableCount).toBe(2);
    expect(res.totalImportableCount).toBe(2);
    expect(res.sources[0].omittedHiddenOrPastCount).toBe(3);
    expect(res.sources[0].options.map((o) => [o.canonicalTimestamp, o.alreadyScheduled])).toEqual([
      ["2084-06-15 12:00", true],
      ["2084-06-15 14:00", false],
      ["2084-06-15 18:00", false],
    ]);

    // Single import generates fresh ID and clears arrived_at
    const single = copyAppointmentsFromSource({
      source: res.sources[0],
      existingAppointments: existing,
      appointmentId: "a_ok1",
      nowMs: 1700000000000,
    });
    expect(single.addedCount).toBe(1);
    expect(single.appointments).toHaveLength(2);
    const addedSingle = single.appointments.find((a) => a.location_id === DOCKS.id)!;
    expect(addedSingle.id).not.toBe("a_ok1");
    expect(addedSingle.id.startsWith("appt_imp_")).toBe(true);
    expect(addedSingle.arrived_at).toBeNull();
    expect(single.notice).toBeNull();

    // All(2) skips already-scheduled 12:00 and imports both 14:00 and 18:00 while reporting excluded hidden/past & conflicts
    const batch = copyAppointmentsFromSource({
      source: res.sources[0],
      existingAppointments: existing,
      nowMs: 1700000000000,
    });
    expect(batch.addedCount).toBe(2);
    expect(batch.appointments).toHaveLength(3);
    expect(batch.notice).toContain("3 hidden/past/completed");
    expect(batch.notice).toContain("1 already-scheduled");

    // Enforces MAX_APPOINTMENTS_PER_UNIT (24)
    const almostFull: AppointmentEntry[] = Array.from(
      { length: MAX_APPOINTMENTS_PER_UNIT - 1 },
      (_, idx) => ({
        id: `t_${idx}`,
        scheduled_arrival_at: `2084-07-${String((idx % 28) + 1).padStart(2, "0")} 09:00`,
        location_id: HUB.id,
      })
    );
    const capped = copyAppointmentsFromSource({
      source: res.sources[0],
      existingAppointments: almostFull,
      nowMs: 1700000000000,
    });
    expect(capped.addedCount).toBe(1);
    expect(capped.appointments).toHaveLength(MAX_APPOINTMENTS_PER_UNIT);
    expect(capped.notice).toContain("24-appointment limit");

    // Hides Import when all upcoming timestamps already exist on target
    const fullyConflicting = getEligibleAppointmentSources({
      sources,
      excludeUnitKind: "solo",
      excludeUnitId: "char_target",
      allowedLocationIds: allowed,
      locNameById: locNames,
      worldTimestamp: now,
      existingAppointments: [
        ...existing,
        { id: "t2", scheduled_arrival_at: "2084-06-15 14:00", location_id: HUB.id },
        { id: "t3", scheduled_arrival_at: "2084-06-15 18:00", location_id: HUB.id },
      ],
    });
    expect(fullyConflicting.totalImportableCount).toBe(0);
  });

  it("strips secret routine/route stops in Player Mode and coerces route loop when < 2 distinct visible locations remain", () => {
    const allowed = new Set([HUB.id, ALLEY.id]);
    const sources: ScheduleCopySource[] = [
      {
        unitKind: "party",
        unitId: "p_patrol",
        unitName: "Night Patrol",
        plan: {
          routine_entries: [
            { target_time: "08:00", location_id: ALLEY.id, label: "Watch" },
            { target_time: "22:00", location_id: SECRET_ROUTINE_LOCATION_SENTINEL, label: null },
          ],
          route_stops: [
            { location_id: ALLEY.id, label: "Start", linger_minutes: 10 },
            { location_id: VAULT.id, label: "Secret", linger_minutes: 20 },
          ],
          loop: true,
        },
      },
    ];

    const routines = getEligibleRoutineSources({
      sources,
      excludeUnitKind: "solo",
      excludeUnitId: "char_solis",
      allowedLocationIds: allowed,
    });
    expect(routines).toHaveLength(1);
    expect(routines[0].omittedCount).toBe(1);
    const copiedRoutine = copyRoutineFromSource(routines[0]);
    expect(copiedRoutine.entries).toEqual([
      { target_time: "08:00", location_id: ALLEY.id, label: "Watch", days_of_week: null },
    ]);
    expect(copiedRoutine.notice).toContain("Omitted 1 hidden");

    const routes = getEligibleRouteSources({
      sources,
      excludeUnitKind: "solo",
      excludeUnitId: "char_solis",
      allowedLocationIds: allowed,
      locNameById: { [ALLEY.id]: ALLEY.name },
    });
    expect(routes).toHaveLength(1);
    expect(routes[0].loop).toBe(false);
    const copiedRoute = copyRouteFromSource(routes[0]);
    expect(copiedRoute.stops).toEqual([
      { location_id: ALLEY.id, label: "Start", linger_minutes: 10 },
    ]);
    expect(copiedRoute.loop).toBe(false);
    expect(copiedRoute.notice).toContain("Omitted 1 hidden");
  });

  it("renders ScheduleEditor header buttons (+ New, Import, Suggest), hides Import on non-empty/secret-only targets, and renders ScheduleImportPopover DOM", () => {
    const sources: ScheduleCopySource[] = [
      {
        unitKind: "solo",
        unitId: "char_kira",
        unitName: "Kira",
        isPausedInParty: true,
        plan: {
          appointments: [
            {
              id: "a1",
              scheduled_arrival_at: "2084-06-15 16:00",
              location_id: ALLEY.id,
              label: "Meetup",
            },
          ],
          routine_entries: [
            { target_time: "09:00", location_id: ALLEY.id, label: "Desk" },
            { target_time: "17:00", location_id: DOCKS.id, label: "Dock" },
          ],
          route_stops: [
            { location_id: HUB.id, label: null, linger_minutes: 10 },
            { location_id: ALLEY.id, label: null, linger_minutes: 20 },
          ],
          loop: true,
        },
      },
      {
        unitKind: "party",
        unitId: "party_guard",
        unitName: "Dock Guard",
        plan: {
          appointments: [
            {
              id: "a2",
              scheduled_arrival_at: "2084-06-15 19:00",
              location_id: DOCKS.id,
              label: "Shift change",
            },
            {
              id: "a3",
              scheduled_arrival_at: "2084-06-15 21:00",
              location_id: HUB.id,
              label: "Debrief",
            },
          ],
          routine_entries: [{ target_time: "10:00", location_id: DOCKS.id, label: "Patrol" }],
        },
      },
    ];

    // Empty ScheduleEditor shows Import across Appointments, Routine, and Route, plus compact New & Suggest
    const emptyHtml = renderToStaticMarkup(
      <ScheduleEditor
        unitKind="solo"
        unitId="char_solis"
        unitLabel="Solis"
        currentLocationId={HUB.id}
        playerLocationId={HUB.id}
        locations={[HUB, ALLEY, DOCKS]}
        edges={EDGES}
        worldTimestamp="2084-06-15 08:00"
        copySources={sources}
        onSave={async () => {}}
        onSuggest={async () => ({
          mode: "routine",
          routine_entries: [],
          target_location_ids: [],
          loop: false,
          dwell_minutes: 0,
          unit_speed_modifier: 1,
          rationale: "",
          clock_parseable: true,
        })}
      />
    );
    expect(emptyHtml).toContain("Copy appointments from…");
    expect(emptyHtml).toContain("Copy routine from…");
    expect(emptyHtml).toContain("Copy route from…");
    expect(emptyHtml).toContain("<span>Suggest</span>");
    expect(emptyHtml).toContain("<span>New</span>");
    expect(emptyHtml).not.toContain("AI Suggest");
    expect(emptyHtml).not.toContain("New Route on Map");

    // Populated Routine (including __secret__ sentinel) & Route suppress Routine/Route Import while Appointments Import stays visible
    const secretTargetHtml = renderToStaticMarkup(
      <ScheduleEditor
        unitKind="solo"
        unitId="char_solis"
        unitLabel="Solis"
        currentLocationId={HUB.id}
        playerLocationId={HUB.id}
        existingPlan={makePlan({
          appointments: [
            {
              id: "t1",
              scheduled_arrival_at: "2084-06-15 19:00",
              location_id: ALLEY.id,
            },
          ],
          routine_entries: [
            { target_time: "08:00", location_id: SECRET_ROUTINE_LOCATION_SENTINEL, label: null },
          ],
          route_stops: [
            { location_id: SECRET_ROUTINE_LOCATION_SENTINEL, label: null, linger_minutes: 10 },
          ],
        })}
        locations={[HUB, ALLEY, DOCKS]}
        edges={EDGES}
        worldTimestamp="2084-06-15 08:00"
        copySources={sources}
        onSave={async () => {}}
      />
    );
    expect(secretTargetHtml).toContain("Copy appointments from…");
    expect(secretTargetHtml).not.toContain("Copy routine from…");
    expect(secretTargetHtml).not.toContain("Copy route from…");

    // Non-timestamp custom calendar hides Appointments & Routine Import but keeps Route Import
    const customCalendarHtml = renderToStaticMarkup(
      <ScheduleEditor
        unitKind="solo"
        unitId="char_solis"
        unitLabel="Solis"
        currentLocationId={HUB.id}
        playerLocationId={HUB.id}
        locations={[HUB, ALLEY, DOCKS]}
        edges={EDGES}
        worldTimestamp="Age of Stars, Day 4"
        copySources={sources}
        onSave={async () => {}}
      />
    );
    expect(customCalendarHtml).not.toContain("Copy appointments from…");
    expect(customCalendarHtml).not.toContain("Copy routine from…");
    expect(customCalendarHtml).toContain("Copy route from…");

    // Open ScheduleImportPopover SSR DOM checks for badges, summaries, All(N), and Already scheduled
    const apptSources = getEligibleAppointmentSources({
      sources,
      excludeUnitKind: "solo",
      excludeUnitId: "char_solis",
      locNameById: { [HUB.id]: HUB.name, [ALLEY.id]: ALLEY.name, [DOCKS.id]: DOCKS.name },
      worldTimestamp: "2084-06-15 08:00",
      existingAppointments: [
        { id: "e1", scheduled_arrival_at: "2084-06-15 16:00", location_id: ALLEY.id },
      ],
    });
    const openApptPopoverHtml = renderToStaticMarkup(
      <ScheduleImportPopover
        category="appointments"
        defaultOpen
        appointmentSources={apptSources.sources}
      />
    );
    expect(openApptPopoverHtml).toContain("Copy appointments from…");
    expect(openApptPopoverHtml).toContain("Paused");
    expect(openApptPopoverHtml).toContain("Party");
    expect(openApptPopoverHtml).toContain("Already scheduled");
    expect(openApptPopoverHtml).toContain("All (2)");

    const routineSources = getEligibleRoutineSources({
      sources,
      excludeUnitKind: "solo",
      excludeUnitId: "char_solis",
    });
    const openRoutinePopoverHtml = renderToStaticMarkup(
      <ScheduleImportPopover
        category="routine"
        defaultOpen
        routineSources={routineSources}
      />
    );
    expect(openRoutinePopoverHtml).toContain("2 stops · 09:00–17:00");
    expect(openRoutinePopoverHtml).toContain("1 stop · 10:00");
  });

  it("collects Step 3 routine sources strictly from soloCharacters and draftNpcParties and renders Import in NewCampaignPartiesStep", () => {
    const kira = makeChar("char_kira", "Kira");
    const solis = makeChar("char_solis", "Solis");
    const vega = makeChar("char_vega", "Vega");

    // Vega moved to a party; stale charRoutines[vega.id] must be ignored
    const step3Sources = buildStep3ScheduleCopySources({
      soloCharacters: [kira, solis],
      charRoutines: {
        [kira.id]: {
          routine_entries: [{ target_time: "08:00", location_id: ALLEY.id, label: "Open" }],
        },
        [vega.id]: {
          routine_entries: [{ target_time: "11:00", location_id: DOCKS.id, label: "Stale" }],
        },
      },
      draftNpcParties: [
        {
          id: "draft_p1",
          name: "Harbor Crew",
          routine: null,
        },
      ],
    });

    expect(step3Sources.map((s) => s.unitId)).toEqual([kira.id, solis.id, "draft_p1"]);
    const eligibleForSolis = getEligibleRoutineSources({
      sources: step3Sources,
      excludeUnitKind: "solo",
      excludeUnitId: solis.id,
      allowedLocationIds: new Set([HUB.id, ALLEY.id, DOCKS.id]),
    });
    expect(eligibleForSolis.map((s) => s.unitId)).toEqual([kira.id]);

    const world: WorldRecord = {
      id: "w1",
      name: "Clock World",
      global_rules: {
        genre: "Sci-Fi",
        setting_overview: "Orbital station.",
        tech_or_magic_rules: "Standard",
        tone: "Grounded",
        starting_timestamp: "2084-06-15 08:00",
        describe_on_first_visit: true,
        auto_spawn_props_on_search_crit: false,
      },
      locations: [HUB, ALLEY, DOCKS],
      edges: EDGES,
      containers: [],
      lore_nodes: [],
      created_at: "2026-01-01T00:00:00Z",
    };

    const step3Html = renderToStaticMarkup(
      <NewCampaignPartiesStep
        selectedWorld={world}
        selectedCharacters={[kira, solis]}
        soloCharacters={[kira, solis]}
        startInPartyIds={[]}
        draftNpcParties={[
          {
            id: "draft_p1",
            member_ids: [vega.id],
            location_id: HUB.id,
            leader_id: vega.id,
            name: "Harbor Crew",
            shared_goal: "",
            routine: null,
          },
        ]}
        charLocationMap={{}}
        charRoutines={{
          [kira.id]: {
            routine_entries: [{ target_time: "08:00", location_id: ALLEY.id, label: "Open" }],
            unit_speed_modifier: 1,
          },
        }}
        routineSpeedDrafts={{}}
        openRoutineKey={null}
        suggestingKey={null}
        suggestErrors={{}}
        suggestRationales={{}}
        showNpcBuilder={false}
        npcBuilderMemberIds={[]}
        npcBuilderLocationId={HUB.id}
        npcBuilderLeaderId=""
        npcBuilderName=""
        npcBuilderGoal=""
        npcBuilderRoutine={null}
        charById={new Map([[kira.id, kira], [solis.id, solis], [vega.id, vega]])}
        locById={new Map([[HUB.id, HUB], [ALLEY.id, ALLEY], [DOCKS.id, DOCKS]])}
        startingLoc={HUB}
        startLocId={HUB.id}
        charStartingLocs={[ALLEY, DOCKS]}
        availableSpawnLocations={[HUB, ALLEY, DOCKS]}
        canConfigureStartingRoutines
        isSubmitting={false}
        onTogglePlayerPartyMember={() => {}}
        onOpenNpcBuilder={() => {}}
        onCancelNpcBuilder={() => {}}
        onToggleBuilderMember={() => {}}
        onChangeBuilderLocationId={() => {}}
        onChangeBuilderLeaderId={() => {}}
        onChangeBuilderName={() => {}}
        onChangeBuilderGoal={() => {}}
        onSetBuilderRoutine={() => {}}
        onSaveNpcParty={() => {}}
        onRemoveNpcParty={() => {}}
        onSetDraftNpcParties={() => {}}
        onSetCharLocationMap={() => {}}
        onSetCharRoutines={() => {}}
        onSetRoutineSpeedDrafts={() => {}}
        onSetOpenRoutineKey={() => {}}
        onClearSuggestUiKey={() => {}}
        onRunRoutineSuggest={() => {}}
      />
    );

    // Solis & Harbor Crew both have 0 stops and should display Import; Kira has 1 stop so her row shows Routine (1) without Import
    expect(step3Html).toContain("Copy routine from…");
    expect(step3Html).toContain("<span>Import</span>");
    expect(step3Html).toContain("Routine (1)");
  });

  it("covers intra-source canonical dedup, legacy Mode 1 route sources, campaignCharacterEntries fallback, AddCampaignCharacterModal draftMode, and NewCampaignNpcPartyBuilder", () => {
    const kira = makeChar("char_kira", "Kira");
    const recruit = makeChar("char_recruit", "Soren");

    // 1. Canonical timestamp dedup within a single source's All(N) batch
    const dupSource: ScheduleCopySource = {
      unitKind: "solo",
      unitId: kira.id,
      unitName: kira.name,
      plan: {
        appointments: [
          { id: "d1", scheduled_arrival_at: "2084-06-15 14:00", location_id: HUB.id, label: "First" },
          { id: "d2", scheduled_arrival_at: "2084-06-15T14:00", location_id: ALLEY.id, label: "Duplicate format" },
          { id: "d3", scheduled_arrival_at: "2084-06-15 16:00", location_id: DOCKS.id, label: "Second" },
        ],
      },
    };
    const dupRes = getEligibleAppointmentSources({
      sources: [dupSource],
      excludeUnitKind: "solo",
      excludeUnitId: recruit.id,
      worldTimestamp: "2084-06-15 08:00",
      existingAppointments: [],
    });
    expect(dupRes.sources[0].importableCount).toBe(2);
    const dupBatch = copyAppointmentsFromSource({
      source: dupRes.sources[0],
      existingAppointments: [],
      nowMs: 1700000000000,
    });
    expect(dupBatch.addedCount).toBe(2);
    expect(dupBatch.appointments.map((a) => a.scheduled_arrival_at)).toEqual([
      "2084-06-15 14:00",
      "2084-06-15 16:00",
    ]);

    // 2. Legacy Mode 1 route source (target_location_ids + dwell_minutes without route_stops)
    const legacyRouteSources = getEligibleRouteSources({
      sources: [
        {
          unitKind: "party",
          unitId: "p_legacy",
          unitName: "Legacy Patrol",
          plan: {
            target_location_ids: [HUB.id, ALLEY.id],
            dwell_minutes: 45,
            loop: true,
          },
        },
      ],
      excludeUnitKind: "solo",
      excludeUnitId: recruit.id,
      locNameById: { [HUB.id]: HUB.name, [ALLEY.id]: ALLEY.name },
    });
    expect(legacyRouteSources).toHaveLength(1);
    expect(legacyRouteSources[0].summary).toBe("2 stops · Loop · Station Hub → East Alley");
    const copiedLegacy = copyRouteFromSource(legacyRouteSources[0]);
    expect(copiedLegacy.stops).toEqual([
      { location_id: HUB.id, label: null, linger_minutes: 45 },
      { location_id: ALLEY.id, label: null, linger_minutes: 45 },
    ]);
    expect(copiedLegacy.loop).toBe(true);

    // 3. buildCampaignScheduleCopySources with campaignCharacterEntries ({ record, state })
    const entrySources = buildCampaignScheduleCopySources({
      campaignCharacterEntries: [
        {
          record: kira,
          state: makeSnap(
            kira.id,
            HUB.id,
            makePlan({
              routine_entries: [{ target_time: "09:00", location_id: ALLEY.id, label: "Patrol" }],
              appointments: [
                { id: "ap_past", scheduled_arrival_at: "2084-06-15 07:00", location_id: ALLEY.id },
                { id: "ap_future", scheduled_arrival_at: "2084-06-15 15:00", location_id: ALLEY.id },
              ],
            })
          ),
        },
      ],
    });
    expect(entrySources).toHaveLength(1);
    expect(entrySources[0].unitName).toBe("Kira");

    // 4. AddCampaignCharacterModal (draftMode=true) surfaces Import for existing schedules while still filtering past appointments
    const draftAppts = getEligibleAppointmentSources({
      sources: entrySources,
      excludeUnitKind: "solo",
      excludeUnitId: recruit.id,
      worldTimestamp: "2084-06-15 08:00",
      existingAppointments: [],
    });
    expect(draftAppts.sources[0].options.map((o) => o.appointment.id)).toEqual(["ap_future"]);

    const turn: TurnNodeRecord = {
      id: "t1",
      campaign_id: "c1",
      parent_turn_id: null,
      depth_index: 1,
      user_message: "Hi",
      actor_id: kira.id,
      raw_prose: "Hello",
      cognition: {
        recall: "",
        feeling: "Alert",
        valence: 0,
        arousal: 0.4,
        want: "Hold",
        plan: "Wait",
      },
      pre_turn: {
        user_sentiment: "neutral",
        subtext_interpretation: "",
        mentioned_entities: [],
        memory_search_queries: [],
        spatial_intent: "stay",
        mechanics_check: {
          requires_roll: false,
          action_description: "",
          skill_or_approach: "",
          difficulty_class: 12,
          relevant_modifier: 0,
        },
      },
      world_snapshot: {
        turn_id: "t1",
        world_timestamp: "2084-06-15 08:00",
        active_location_id: HUB.id,
        scene_flags: [],
        visited_location_ids: [HUB.id, ALLEY.id],
      },
      character_state: makeSnap(kira.id, HUB.id),
      recalled_items: [],
      created_at: "2026-01-01T00:00:00Z",
    };
    const bundle: CampaignStateBundle = {
      campaign: {
        id: "c1",
        name: "Camp",
        world_id: "w1",
        character_id: kira.id,
        world_settings: { describe_on_first_visit: true, unlock_lore: false },
        created_at: "2026-01-01T00:00:00Z",
      },
      active_branch_turns: [turn],
      all_turn_nodes: [turn],
      current_world_snapshot: turn.world_snapshot,
      current_character_state: entrySources[0] ? makeSnap(kira.id, HUB.id, makePlan({
        routine_entries: [{ target_time: "09:00", location_id: ALLEY.id, label: "Patrol" }],
      })) : makeSnap(kira.id, HUB.id),
      character_states: {
        [kira.id]: makeSnap(
          kira.id,
          HUB.id,
          makePlan({
            routine_entries: [{ target_time: "09:00", location_id: ALLEY.id, label: "Patrol" }],
          })
        ),
      },
      character_records: { [kira.id]: kira },
      active_location: HUB,
      neighbor_locations: [],
      visible_locations: [ALLEY],
      visible_edges: EDGES,
      episodic_chunks: [],
    };
    const world: WorldRecord = {
      id: "w1",
      name: "Clock World",
      global_rules: {
        genre: "Sci-Fi",
        setting_overview: "Orbital station.",
        tech_or_magic_rules: "Standard",
        tone: "Grounded",
        starting_timestamp: "2084-06-15 08:00",
        describe_on_first_visit: true,
        auto_spawn_props_on_search_crit: false,
      },
      locations: [HUB, ALLEY],
      edges: EDGES,
      containers: [],
      lore_nodes: [],
      created_at: "2026-01-01T00:00:00Z",
    };

    const addCharHtml = renderToStaticMarkup(
      <AddCampaignCharacterModal
        isOpen
        onClose={() => {}}
        bundle={bundle}
        allCharacters={[kira, recruit]}
        worlds={[world]}
        branchTurns={[turn]}
        initialCharacterId={recruit.id}
        defaultCustomizeOpen
        defaultAssignMovementPlan
        onSubmit={async () => {}}
      />
    );
    expect(addCharHtml).toContain("Copy routine from…");

    // 5. NewCampaignNpcPartyBuilder renders Import when !npcBuilderRoutine and hides it once populated
    const builderEmptyHtml = renderToStaticMarkup(
      <NewCampaignNpcPartyBuilder
        npcPartyCandidateChars={[kira, recruit]}
        npcBuilderMemberIds={[kira.id, recruit.id]}
        npcBuilderLocationId={HUB.id}
        npcBuilderLeaderId={kira.id}
        npcBuilderName="Shift"
        npcBuilderGoal=""
        npcBuilderRoutine={null}
        charById={new Map([[kira.id, kira], [recruit.id, recruit]])}
        startingLoc={HUB}
        startLocId={HUB.id}
        charStartingLocs={[ALLEY]}
        availableSpawnLocations={[HUB, ALLEY]}
        edges={EDGES}
        canConfigureStartingRoutines
        isSubmitting={false}
        suggestingKey={null}
        copySources={entrySources}
        allowedLocationIds={new Set([HUB.id, ALLEY.id])}
        onCancel={() => {}}
        onToggleMember={() => {}}
        onChangeLocationId={() => {}}
        onChangeLeaderId={() => {}}
        onChangeName={() => {}}
        onChangeGoal={() => {}}
        onSetRoutine={() => {}}
        onSetSpeedDraft={() => {}}
        onClearSuggestUi={() => {}}
        onSuggestRoutine={() => {}}
        onSaveParty={() => {}}
      />
    );
    expect(builderEmptyHtml).toContain("Copy routine from…");

    const builderPopulatedHtml = renderToStaticMarkup(
      <NewCampaignNpcPartyBuilder
        npcPartyCandidateChars={[kira, recruit]}
        npcBuilderMemberIds={[kira.id, recruit.id]}
        npcBuilderLocationId={HUB.id}
        npcBuilderLeaderId={kira.id}
        npcBuilderName="Shift"
        npcBuilderGoal=""
        npcBuilderRoutine={{
          routine_entries: [{ target_time: "09:00", location_id: ALLEY.id, label: "Busy" }],
          unit_speed_modifier: 1,
        }}
        charById={new Map([[kira.id, kira], [recruit.id, recruit]])}
        startingLoc={HUB}
        startLocId={HUB.id}
        charStartingLocs={[ALLEY]}
        availableSpawnLocations={[HUB, ALLEY]}
        edges={EDGES}
        canConfigureStartingRoutines
        isSubmitting={false}
        suggestingKey={null}
        copySources={entrySources}
        allowedLocationIds={new Set([HUB.id, ALLEY.id])}
        onCancel={() => {}}
        onToggleMember={() => {}}
        onChangeLocationId={() => {}}
        onChangeLeaderId={() => {}}
        onChangeName={() => {}}
        onChangeGoal={() => {}}
        onSetRoutine={() => {}}
        onSetSpeedDraft={() => {}}
        onClearSuggestUi={() => {}}
        onSuggestRoutine={() => {}}
        onSaveParty={() => {}}
      />
    );
    expect(builderPopulatedHtml).not.toContain("Copy routine from…");
  });
});
