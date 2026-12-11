import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import {
  SECRET_ROUTINE_LOCATION_SENTINEL,
  type AppointmentEntry,
  type CampaignWorldSettings,
  type GmMovementProposal,
  type LocationEdge,
  type LocationNode,
  type MovementPlan,
  type WorldGlobalRules,
} from "../../types";
import {
  addDaysToWorldDate,
  applyAppointmentRowPatch,
  clampAppointmentGraceMinutes,
  computeAppointmentEndTime,
  computeLingerFromTimeRange,
  evaluateAppointmentDisplay,
  evaluateClockPlanDisplay,
  findDuplicateAppointmentIndexes,
  findPastAppointmentIndexes,
  getAppointmentValidationError,
  joinAppointmentTimestamp,
  resolveGraceDraftChange,
  resolveGraceDraftCommit,
  sortAppointments,
  splitAppointmentTimestamp,
} from "../../utils/appointmentHelpers";
import { AppointmentsSection } from "../party/AppointmentsSection";
import { PartyPlanSummary } from "../party/PartyPlanSummary";
import { RouteStopsTable } from "../party/RouteStopsTable";
import { RoutineStopsEditor } from "../party/RoutineStopsEditor";
import { ScheduleEditor } from "../party/ScheduleEditor";
import { ScheduleStatusStrip } from "../party/ScheduleStatusStrip";
import { GmMovementProposalCard } from "../chat/GmMovementProposalCard";
import { WorldInspectorSettingsTab } from "../world/inspector/WorldInspectorSettingsTab";
import { MECHANICS_ARTICLES } from "../world/mechanics/mechanicsCatalog";
import mapLocationPickerSource from "../map/MapLocationPickerModal.tsx?raw";

const HUB: LocationNode = {
  id: "loc_hub",
  world_id: "w1",
  name: "Station Hub",
  summary: "Main plaza",
  description: "Busy hub.",
  environmental_tags: [],
  is_starting_location: true,
  is_visited: true,
};

const PLAZA: LocationNode = {
  id: "loc_plaza",
  world_id: "w1",
  name: "East Plaza",
  summary: "Market",
  description: "Crowded market.",
  environmental_tags: [],
  is_starting_location: false,
  is_character_starting_location: true,
  is_visited: true,
};

const EDGES: LocationEdge[] = [
  {
    id: "e_hub_plaza",
    world_id: "w1",
    from_location_id: HUB.id,
    to_location_id: PLAZA.id,
    direction_label: "East",
    compass_direction: "E",
    distance_meters: 700,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  },
];

const LOC_NAMES = {
  [HUB.id]: HUB.name,
  [PLAZA.id]: PLAZA.name,
};

describe("Character Appointments Helpers & UI", () => {
  it("parses, formats, sorts, and validates appointment timestamps", () => {
    expect(addDaysToWorldDate("2084-06-15 09:00", 1)).toBe("2084-06-16");
    expect(splitAppointmentTimestamp("2084-06-15 14:30")).toEqual({
      date: "2084-06-15",
      time: "14:30",
    });
    expect(joinAppointmentTimestamp("2084-06-15", "9:05")).toBe("2084-06-15 09:05");
    expect(computeAppointmentEndTime("14:00", 30)).toEqual({
      endTime: "14:30",
      crossesMidnight: false,
    });
    expect(computeAppointmentEndTime("15:15", 30)).toEqual({
      endTime: "15:45",
      crossesMidnight: false,
    });
    expect(computeAppointmentEndTime("14:00", 0)).toEqual({
      endTime: "14:00",
      crossesMidnight: false,
    });
    expect(computeAppointmentEndTime("23:00", 120)).toEqual({
      endTime: "01:00",
      crossesMidnight: true,
    });
    expect(computeAppointmentEndTime("14:00", 1440)).toEqual({
      endTime: "14:00",
      crossesMidnight: true,
    });
    expect(computeLingerFromTimeRange("14:00", "14:30")).toBe(30);
    expect(computeLingerFromTimeRange("14:00", "14:00")).toBe(0);
    expect(computeLingerFromTimeRange("23:00", "01:00")).toBe(120);
    expect(computeLingerFromTimeRange("bad", "14:00")).toBeNull();

    const later: AppointmentEntry = {
      id: "b",
      scheduled_arrival_at: "2084-06-16 10:00",
      location_id: PLAZA.id,
      linger_minutes: 60,
      grace_minutes: 30,
    };
    const earlier: AppointmentEntry = {
      id: "a",
      scheduled_arrival_at: "2084-06-15 11:00",
      location_id: PLAZA.id,
      label: "Client Meet",
      linger_minutes: 60,
      grace_minutes: 30,
    };
    expect(sortAppointments([later, earlier]).map((x) => x.id)).toEqual(["a", "b"]);
    expect(findDuplicateAppointmentIndexes([earlier, { ...later, scheduled_arrival_at: earlier.scheduled_arrival_at }]).size).toBe(2);
    expect(findPastAppointmentIndexes([earlier], "2084-06-15 12:00").size).toBe(1);
    expect(getAppointmentValidationError([earlier], "2084-06-15 12:00", false)).toContain("strictly after");

    const plan: MovementPlan = {
      mode: "routine",
      target_location_ids: [],
      loop: false,
      dwell_minutes: 0,
      unit_speed_modifier: 1,
      known_secret_links: [],
      bypass_blocked_links: [],
      appointments: [earlier],
      active_appointment_id: "a",
      in_transit: true,
      waypoints: [HUB.id, PLAZA.id],
      status: "moving",
      target_index: 0,
      leg_elapsed_minutes: 2,
      dwell_remaining_minutes: 0,
    };
    const disp = evaluateAppointmentDisplay({
      plan,
      currentLocationId: HUB.id,
      worldTimestamp: "2084-06-15 10:55",
      edges: EDGES,
      locNameById: LOC_NAMES,
    });
    expect(disp?.statusLabel).toContain("En route -> East Plaza");
    expect(evaluateClockPlanDisplay({
      plan,
      currentLocationId: HUB.id,
      worldTimestamp: "2084-06-15 10:55",
      edges: EDGES,
      locNameById: LOC_NAMES,
    }).codexSummary).toContain("East Plaza");
  });

  it("renders AppointmentsSection above Routine in ScheduleEditor with masking and custom-clock fallback", () => {
    const html = renderToStaticMarkup(
      <ScheduleEditor
        unitKind="solo"
        unitId="c1"
        unitLabel="Mira"
        currentLocationId={HUB.id}
        locations={[HUB, PLAZA]}
        edges={EDGES}
        worldTimestamp="2084-06-15 09:00"
        existingPlan={{
          mode: "routine",
          target_location_ids: [],
          loop: false,
          dwell_minutes: 0,
          unit_speed_modifier: 1,
          known_secret_links: [],
          bypass_blocked_links: [],
          appointments: [
            {
              id: "a_pub",
              scheduled_arrival_at: "2084-06-15 12:00",
              location_id: PLAZA.id,
              label: "Market Drop",
              linger_minutes: 30,
              grace_minutes: 60,
            },
            {
              id: "a_sec",
              scheduled_arrival_at: "2084-06-15 16:00",
              location_id: SECRET_ROUTINE_LOCATION_SENTINEL,
              linger_minutes: 30,
              grace_minutes: 60,
            },
          ],
          status: "dwelling",
          target_index: 0,
          waypoints: [],
          leg_elapsed_minutes: 0,
          dwell_remaining_minutes: 0,
          in_transit: false,
        }}
        onSave={vi.fn()}
      />
    );
    expect(html.indexOf("Appointments")).toBeLessThan(html.indexOf("Routine"));
    expect(html).toContain("Today");
    expect(html).toContain("Tomorrow");
    expect(html).toContain("Appointment 1 start time");
    expect(html).toContain("Appointment 1 end time");
    expect(html).toContain('value="12:30"');
    expect(html).toContain("schedule-dest-btn appointment-location-btn");
    expect(html).toContain("schedule-row-delete-btn appointment-delete-btn");
    expect(html).toContain("lucide-trash-2");
    expect(html).not.toContain("+ New");
    expect(html).not.toContain("Miss after");
    expect(html).toContain("Hidden in Player Mode");
    expect(html).toContain("Hidden secret appointments exist in Player Mode");

    const midnightAndFallbackHtml = renderToStaticMarkup(
      <AppointmentsSection
        unitLabel="Mira"
        appointments={[
          {
            id: "a_night",
            scheduled_arrival_at: "2084-06-15 23:00",
            location_id: PLAZA.id,
            linger_minutes: 120,
            grace_minutes: 60,
          },
        ]}
        clockParseable={true}
        locations={[HUB, PLAZA]}
        onChangeAppointments={vi.fn()}
      />
    );
    expect(midnightAndFallbackHtml).toContain('value="01:00"');
    expect(midnightAndFallbackHtml).toContain("appointment-next-day-badge");
    expect(midnightAndFallbackHtml).toContain("+1d");
    expect(midnightAndFallbackHtml).toContain("appointment-location-select");

    const routineHtml = renderToStaticMarkup(
      <RoutineStopsEditor
        unitLabel="Mira"
        entries={[
          { target_time: "08:00", location_id: HUB.id, label: "Morning", days_of_week: null },
          { target_time: "18:00", location_id: PLAZA.id, label: "Evening", days_of_week: null },
        ]}
        speedInput="1"
        onChangeEntries={vi.fn()}
        onChangeSpeed={vi.fn()}
        locations={[HUB, PLAZA]}
        onPickLocation={vi.fn()}
      />
    );
    expect(routineHtml).toContain("routine-row-remove-btn schedule-row-delete-btn");
    expect(routineHtml).toContain("lucide-trash-2");

    const routeHtml = renderToStaticMarkup(
      <RouteStopsTable
        unitLabel="Mira"
        stops={[{ location_id: PLAZA.id, label: "Patrol", linger_minutes: 15 }]}
        currentLocationId={HUB.id}
        locations={[HUB, PLAZA]}
        edges={EDGES}
        unlockLore={true}
        knownSecretLinks={[]}
        bypassBlockedLinks={[]}
        unitSpeedModifier={1}
        loop={false}
        isLocked={false}
        hasRoutineFallback={false}
        onChangeStops={vi.fn()}
        onToggleLoop={vi.fn()}
        onClearRoute={vi.fn()}
        onPickMultiStops={vi.fn()}
        onPickSingleStop={vi.fn()}
      />
    );
    expect(routeHtml).toContain("schedule-row-delete-btn");
    expect(routeHtml).toContain("lucide-trash-2");

    expect(mapLocationPickerSource).toContain("searchInputRef");
    expect(mapLocationPickerSource).toContain("searchInputRef.current?.focus");

    const customClockHtml = renderToStaticMarkup(
      <AppointmentsSection
        unitLabel="Mira"
        appointments={[]}
        clockParseable={false}
        locations={[HUB]}
        onChangeAppointments={vi.fn()}
      />
    );
    expect(customClockHtml).toContain("Dated appointments are disabled on custom non-timestamp calendars");
  });

  it("renders PartyPlanSummary, ScheduleStatusStrip, GmMovementProposalCard, WorldInspectorSettingsTab, and mechanicsCatalog", () => {
    const planWithRouteAndAppt: MovementPlan = {
      mode: "manual",
      target_location_ids: [PLAZA.id],
      route_stops: [{ location_id: PLAZA.id, linger_minutes: 10 }],
      loop: false,
      dwell_minutes: 10,
      unit_speed_modifier: 1,
      known_secret_links: [],
      bypass_blocked_links: [],
      appointments: [
        {
          id: "a1",
          scheduled_arrival_at: "2084-06-15 15:00",
          location_id: SECRET_ROUTINE_LOCATION_SENTINEL,
        },
      ],
      status: "moving",
      target_index: 0,
      waypoints: [HUB.id, PLAZA.id],
      leg_elapsed_minutes: 0,
      dwell_remaining_minutes: 0,
      in_transit: true,
    };
    const summaryHtml = renderToStaticMarkup(
      <PartyPlanSummary
        plan={planWithRouteAndAppt}
        currentLocationId={HUB.id}
        worldTimestamp="2084-06-15 10:00"
        edges={EDGES}
        locNameById={LOC_NAMES}
        playerReachableIds={new Set([HUB.id, PLAZA.id])}
      />
    );
    expect(summaryHtml).toContain("then Appts (1)");

    const stripHtml = renderToStaticMarkup(
      <ScheduleStatusStrip
        currentLocationId={HUB.id}
        worldTimestamp="2084-06-15 10:00"
        existingPlan={{ ...planWithRouteAndAppt, mode: "routine", route_stops: [], target_location_ids: [], in_transit: false }}
        edges={EDGES}
        locNameById={LOC_NAMES}
        allowedLocationIds={new Set([HUB.id, PLAZA.id])}
      />
    );
    expect(stripHtml).toContain("2084-06-15 15:00");

    const proposal: GmMovementProposal = {
      id: "mprop_1",
      status: "pending",
      created_at: "2026-01-01",
      draft: {
        unit_kind: "character",
        unit_id: "c1",
        unit_name: "Mira",
        action: "set",
        mode: "routine",
        target_location_ids: [],
        routine_entries: [],
        appointments: [
          {
            id: "a_gm",
            scheduled_arrival_at: "2084-06-15 18:00",
            location_id: PLAZA.id,
            label: "Briefing",
            linger_minutes: 30,
            grace_minutes: 60,
          },
        ],
        loop: false,
        dwell_minutes: 0,
        unit_speed_modifier: 1,
        rationale: "Schedule a briefing at East Plaza.",
      },
    };
    const gmCardHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={proposal}
        unlockLore={false}
        visibleLocations={[HUB, PLAZA]}
        visibleEdges={EDGES}
        worldTimestamp="2084-06-15 10:00"
      />
    );
    expect(gmCardHtml).toContain("Proposed Appointments");
    expect(gmCardHtml).toContain("Briefing");

    const gmClearApptHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={{ ...proposal, draft: { ...proposal.draft, action: "clear_appointments" } }}
        unlockLore={false}
        visibleLocations={[HUB, PLAZA]}
        visibleEdges={EDGES}
      />
    );
    expect(gmClearApptHtml).toContain("Proposed Appointments Removal");

    const gmSecretApptHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={{
          ...proposal,
          draft: {
            ...proposal.draft,
            appointments: [
              {
                id: "a_sec_gm",
                scheduled_arrival_at: "2084-06-15 18:00",
                location_id: SECRET_ROUTINE_LOCATION_SENTINEL,
              },
            ],
          },
        }}
        unlockLore={false}
        visibleLocations={[HUB, PLAZA]}
        visibleEdges={EDGES}
        worldTimestamp="2084-06-15 10:00"
      />
    );
    expect(gmSecretApptHtml).toContain("Hidden in Player Mode");
    expect(gmSecretApptHtml).toMatch(/disabled[^>]*>.*?Confirm &amp; Apply/);

    const worldEditorSettingsHtml = renderToStaticMarkup(
      <WorldInspectorSettingsTab
        activeTab="settings"
        isCampaignMode={false}
        isMutatingLocked={false}
        savingGmToggle={false}
        globalRules={{
          genre: "Cyberpunk",
          tone: "Noir",
          setting_overview: "Rain",
          tech_or_magic_rules: "Tech",
          starting_timestamp: "2084-06-15 09:00",
          auto_extract_appointments: false,
        } as WorldGlobalRules}
        campaignWorldSettings={{ describe_on_first_visit: true } as CampaignWorldSettings}
        campaignDescribeFirstVisit={true}
        campaignAutoSpawnOnSearchCrit={false}
        campaignAutoExtractPartyRoutines={false}
        campaignAutoExtractAppointments={false}
        campaignUnlockLore={false}
        onChangeCampaignDescribeFirstVisit={vi.fn()}
        onChangeCampaignAutoSpawnOnSearchCrit={vi.fn()}
        onChangeCampaignAutoExtractPartyRoutines={vi.fn()}
        onChangeCampaignAutoExtractAppointments={vi.fn()}
        onChangeGlobalRules={vi.fn()}
        onToggleUnlockLore={vi.fn(async () => {})}
        onMarkDirty={vi.fn()}
        onOpenInternalMechanicsHelp={vi.fn()}
      />
    );
    expect(worldEditorSettingsHtml).toContain("Auto-extract appointments from dialogue");

    const settingsHtml = renderToStaticMarkup(
      <WorldInspectorSettingsTab
        activeTab="settings"
        isCampaignMode={true}
        isMutatingLocked={false}
        savingGmToggle={false}
        globalRules={{
          genre: "Cyberpunk",
          tone: "Noir",
          setting_overview: "Rain",
          tech_or_magic_rules: "Tech",
          starting_timestamp: "2084-06-15 09:00",
          auto_extract_appointments: false,
        } as WorldGlobalRules}
        campaignWorldSettings={{ describe_on_first_visit: true } as CampaignWorldSettings}
        campaignDescribeFirstVisit={true}
        campaignAutoSpawnOnSearchCrit={false}
        campaignAutoExtractPartyRoutines={false}
        campaignAutoExtractAppointments={true}
        campaignUnlockLore={false}
        onChangeCampaignDescribeFirstVisit={vi.fn()}
        onChangeCampaignAutoSpawnOnSearchCrit={vi.fn()}
        onChangeCampaignAutoExtractPartyRoutines={vi.fn()}
        onChangeCampaignAutoExtractAppointments={vi.fn()}
        onChangeGlobalRules={vi.fn()}
        onToggleUnlockLore={vi.fn(async () => {})}
        onMarkDirty={vi.fn()}
        onOpenInternalMechanicsHelp={vi.fn()}
      />
    );
    expect(settingsHtml).toContain("Auto-extract appointments from dialogue");

    const spatial = MECHANICS_ARTICLES.find((a) => a.id === "spatial-parties");
    const gm = MECHANICS_ARTICLES.find((a) => a.id === "gm-neuromancer");
    expect(JSON.stringify(spatial)).toContain("Route > Appointment > Routine");
    expect(JSON.stringify(gm)).toContain("clear_appointments");
  });

  it("preserves arrived_at on label/grace edits and renders advanced options toggle while keeping 0m time range", () => {
    const baseRow: AppointmentEntry = {
      id: "appt_arr",
      scheduled_arrival_at: "2084-06-15 12:00",
      location_id: HUB.id,
      label: "Lunch",
      linger_minutes: 30,
      grace_minutes: 60,
      arrived_at: "2084-06-15 12:00",
    };
    const labelEdited = applyAppointmentRowPatch(baseRow, { label: "Briefing" });
    expect(labelEdited.arrived_at).toBe("2084-06-15 12:00");
    const graceEdited = applyAppointmentRowPatch(baseRow, { grace_minutes: 90 });
    expect(graceEdited.arrived_at).toBe("2084-06-15 12:00");
    const timeEdited = applyAppointmentRowPatch(baseRow, { scheduled_arrival_at: "2084-06-15 13:00" });
    expect(timeEdited.arrived_at).toBeNull();
    const locEdited = applyAppointmentRowPatch(baseRow, { location_id: PLAZA.id });
    expect(locEdited.arrived_at).toBeNull();
    const lingerEdited = applyAppointmentRowPatch(baseRow, { linger_minutes: 1440 });
    expect(lingerEdited.arrived_at).toBeNull();

    expect(clampAppointmentGraceMinutes(5)).toBe(15);
    expect(clampAppointmentGraceMinutes(999)).toBe(180);
    expect(clampAppointmentGraceMinutes(45)).toBe(45);
    // Mid-typing grace drafts must not snap "4" or "" to 15 before blur
    expect(resolveGraceDraftChange("")).toEqual({ draft: "", committedMinutes: null });
    expect(resolveGraceDraftChange("4")).toEqual({ draft: "4", committedMinutes: null });
    expect(resolveGraceDraftChange("45")).toEqual({ draft: "45", committedMinutes: 45 });
    expect(resolveGraceDraftCommit("", 60)).toBe(60);
    expect(resolveGraceDraftCommit("4", 60)).toBe(15);
    expect(resolveGraceDraftCommit("999", 60)).toBe(180);
    // Explicit 0m end-time remains 0m when start === end
    expect(computeLingerFromTimeRange("12:00", "12:00")).toBe(0);

    const apptHtml = renderToStaticMarkup(
      <AppointmentsSection
        unitLabel="Mira"
        appointments={[baseRow]}
        worldTimestamp="2084-06-15 12:10"
        clockParseable={true}
        locations={[HUB, PLAZA]}
        onChangeAppointments={vi.fn()}
      />
    );
    expect(apptHtml).toContain("appointment-advanced-toggle-btn");
    expect(apptHtml).toContain("Grace period &amp; 24h linger options");

    const appt24hHtml = renderToStaticMarkup(
      <AppointmentsSection
        unitLabel="Mira"
        appointments={[{ ...baseRow, linger_minutes: 1440 }]}
        worldTimestamp="2084-06-15 12:10"
        clockParseable={true}
        locations={[HUB, PLAZA]}
        onChangeAppointments={vi.fn()}
      />
    );
    expect(appt24hHtml).toContain("+1d");
    expect(appt24hHtml).toContain('aria-label="Appointment 1 end time"');
    expect(appt24hHtml).toContain("disabled");
  });
});
