import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import {
  SECRET_ROUTINE_LOCATION_SENTINEL,
  USER_PARTY_MEMBER_ID,
  type AppointmentEntry,
  type CharacterRecord,
  type GmMovementProposal,
  type LocationEdge,
  type LocationNode,
  type MovementPlan,
  type PartyRecord,
} from "../../types";
import {
  buildAttendeeOptions,
  findOverlappingAppointmentIndexes,
  formatAppointmentAttendeeLabel,
  formatAppointmentAttendeesSummary,
  hasAnyNpcOrPartyAttendee,
  hasLiveOngoingAppointment,
  isAppointmentOngoing,
  sanitizeImportedAppointment,
} from "../../utils/appointmentAttendeeHelpers";
import {
  APPOINTMENT_LINGER_PRESETS,
  applyAppointmentRowPatch,
  evaluateAppointmentDisplay,
  evaluateClockPlanDisplay,
  formatAppointmentStatusLabel,
  getAppointmentValidationError,
} from "../../utils/appointmentHelpers";
import { AppointmentAttendeesPicker } from "../party/AppointmentAttendeesPicker";
import { AppointmentsSection } from "../party/AppointmentsSection";
import { PartyPlanSummary } from "../party/PartyPlanSummary";
import { ScheduleStatusStrip } from "../party/ScheduleStatusStrip";
import { GmMovementProposalCard } from "../chat/GmMovementProposalCard";
import { GmTalkDrawer } from "../chat/GmTalkDrawer";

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

const CHAR_MIRA = makeChar("char_mira", "Mira");
const CHAR_SOLIS = makeChar("char_solis", "Solis");
const CHAR_KAEL = makeChar("char_kael", "Kael");

const PARTY_SYNDICATE: PartyRecord = {
  id: "party_syn",
  name: "Syndicate Trio",
  member_ids: [CHAR_SOLIS.id, CHAR_KAEL.id],
  leader_id: CHAR_SOLIS.id,
  location_id: PLAZA.id,
};

const PARTY_PLAYER: PartyRecord = {
  id: "party_player",
  name: "Your Party",
  member_ids: [USER_PARTY_MEMBER_ID, CHAR_MIRA.id],
  leader_id: USER_PARTY_MEMBER_ID,
  location_id: HUB.id,
};

describe("Appointment Lifecycle & Attendees Helpers & UI", () => {
  it("builds attendee options excluding self/owner party members and formats labels & summaries", () => {
    const soloOpts = buildAttendeeOptions({
      unitKind: "solo",
      unitId: CHAR_MIRA.id,
      participants: [CHAR_MIRA, CHAR_SOLIS, CHAR_KAEL],
      parties: [PARTY_PLAYER, PARTY_SYNDICATE],
      personaName: "Vesper",
    });
    expect(soloOpts.map((o) => o.key)).toEqual([
      "player",
      `character:${CHAR_SOLIS.id}`,
      `character:${CHAR_KAEL.id}`,
      `party:${PARTY_SYNDICATE.id}`,
    ]);
    expect(soloOpts[0]?.label).toBe("Vesper");

    const partyOpts = buildAttendeeOptions({
      unitKind: "party",
      unitId: PARTY_SYNDICATE.id,
      participants: [CHAR_MIRA, CHAR_SOLIS, CHAR_KAEL],
      parties: [PARTY_PLAYER, PARTY_SYNDICATE],
      personaName: null,
    });
    expect(partyOpts.map((o) => o.key)).toEqual(["player", `character:${CHAR_MIRA.id}`]);

    expect(
      formatAppointmentAttendeeLabel(
        { kind: "party", id: PARTY_SYNDICATE.id },
        { partyNameById: { [PARTY_SYNDICATE.id]: PARTY_SYNDICATE.name } }
      )
    ).toBe("Syndicate Trio");

    expect(
      formatAppointmentAttendeesSummary(
        {
          meeting_with: [{ kind: "character", id: CHAR_SOLIS.id }],
          meeting_with_hidden: true,
        },
        { charNameById: { [CHAR_SOLIS.id]: "Solis" } }
      )
    ).toBe("Attendees hidden in Player Mode");
  });

  it("sanitizes imported appointments, detects overlaps, removes 0m linger, and enforces grace <= linger", () => {
    expect(APPOINTMENT_LINGER_PRESETS.some((p) => p.minutes === 0)).toBe(false);
    expect(APPOINTMENT_LINGER_PRESETS[0]?.minutes).toBe(15);

    const imported = sanitizeImportedAppointment(
      {
        id: "old_appt",
        scheduled_arrival_at: "2084-06-15 10:00",
        location_id: PLAZA.id,
        label: "  Briefing ",
        linger_minutes: 0,
        grace_minutes: 90,
        status: "ongoing",
        group_id: "grp_1",
        arrived_at: "2084-06-15 10:00",
        started_at: "2084-06-15 10:00",
        attended_ids: [CHAR_SOLIS.id],
        meeting_with: [
          { kind: "character", id: CHAR_MIRA.id },
          { kind: "character", id: CHAR_SOLIS.id },
          { kind: "character", id: CHAR_SOLIS.id },
          { kind: "player", id: USER_PARTY_MEMBER_ID },
        ],
        meeting_with_hidden: true,
      },
      {
        targetUnitKind: "solo",
        targetUnitId: CHAR_MIRA.id,
        freshId: "fresh_1",
        canonicalTimestamp: "2084-06-15 14:00",
      }
    );
    expect(imported.id).toBe("fresh_1");
    expect(imported.scheduled_arrival_at).toBe("2084-06-15 14:00");
    expect(imported.linger_minutes).toBe(15);
    expect(imported.grace_minutes).toBe(15);
    expect(imported.status).toBe("pending");
    expect(imported.group_id).toBeNull();
    expect(imported.arrived_at).toBeNull();
    expect(imported.started_at).toBeNull();
    expect(imported.attended_ids).toEqual([]);
    expect(imported.meeting_with_hidden).toBe(false);
    expect(imported.meeting_with).toEqual([
      { kind: "character", id: CHAR_SOLIS.id },
      { kind: "player", id: USER_PARTY_MEMBER_ID },
    ]);

    const a1: AppointmentEntry = {
      id: "a1",
      scheduled_arrival_at: "2084-06-15 14:00",
      location_id: PLAZA.id,
      linger_minutes: 60,
      grace_minutes: 30,
    };
    const a2: AppointmentEntry = {
      id: "a2",
      scheduled_arrival_at: "2084-06-15 15:00",
      location_id: HUB.id,
      linger_minutes: 30,
      grace_minutes: 30,
    };
    expect(findOverlappingAppointmentIndexes([a1, a2])).toEqual(new Set([0, 1]));
    expect(getAppointmentValidationError([a1, a2], "2084-06-15 10:00", false)).toContain(
      "overlapping windows"
    );

    const badGrace: AppointmentEntry = {
      id: "ag",
      scheduled_arrival_at: "2084-06-15 16:00",
      location_id: PLAZA.id,
      linger_minutes: 30,
      grace_minutes: 60,
    };
    expect(getAppointmentValidationError([badGrace], "2084-06-15 10:00", false)).toContain(
      "Grace period cannot exceed appointment duration"
    );
  });

  it("formats Waiting / Ongoing / Ongoing (partial) / Ending status labels and resets lifecycle state on edit", () => {
    const waitingAppt: AppointmentEntry = {
      id: "aw",
      scheduled_arrival_at: "2084-06-15 12:00",
      location_id: PLAZA.id,
      arrived_at: "2084-06-15 12:00",
      meeting_with: [{ kind: "character", id: CHAR_SOLIS.id }],
      linger_minutes: 60,
      grace_minutes: 30,
      status: "pending",
    };
    expect(formatAppointmentStatusLabel(waitingAppt, "2084-06-15 12:05")).toEqual({
      label: "Waiting",
      tone: "arrived",
    });

    const ongoingAppt: AppointmentEntry = {
      ...waitingAppt,
      id: "ao",
      status: "ongoing",
      started_at: "2084-06-15 12:05",
      attended_ids: [CHAR_SOLIS.id],
    };
    expect(isAppointmentOngoing(ongoingAppt)).toBe(true);
    expect(formatAppointmentStatusLabel(ongoingAppt, "2084-06-15 12:20")).toEqual({
      label: "Ongoing",
      tone: "ongoing",
    });

    const partialAppt: AppointmentEntry = {
      ...ongoingAppt,
      status: "ongoing_partial",
    };
    expect(formatAppointmentStatusLabel(partialAppt, "2084-06-15 12:20")).toEqual({
      label: "Ongoing (partial)",
      tone: "partial",
    });

    const endingAppt: AppointmentEntry = {
      ...ongoingAppt,
      end_requested_at: "2084-06-15 12:21",
      end_request_reason: "manual_end",
    };
    expect(formatAppointmentStatusLabel(endingAppt, "2084-06-15 12:21")).toEqual({
      label: "Ending…",
      tone: "ending",
    });
    expect(hasAnyNpcOrPartyAttendee([waitingAppt])).toBe(true);

    const editedTime = applyAppointmentRowPatch(ongoingAppt, {
      scheduled_arrival_at: "2084-06-15 15:00",
    });
    expect(editedTime.status).toBe("pending");
    expect(editedTime.started_at).toBeNull();
    expect(editedTime.attended_ids).toEqual([]);
  });

  it("suppresses overdue/late badges while ongoing and surfaces Route paused in display helpers & summary strips", () => {
    const ongoingPlan = makePlan({
      mode: "manual",
      route_stops: [{ location_id: HUB.id, label: "Return", linger_minutes: 15 }],
      target_location_ids: [HUB.id],
      route_suspended_by_appointment_id: "ao",
      active_appointment_id: "ao",
      appointments: [
        {
          id: "ao",
          scheduled_arrival_at: "2084-06-15 12:00",
          location_id: PLAZA.id,
          label: "Dock Meet",
          status: "ongoing_partial",
          started_at: "2084-06-15 12:00",
          linger_minutes: 60,
          grace_minutes: 30,
        },
      ],
    });
    expect(hasLiveOngoingAppointment(ongoingPlan)).toBe(true);

    const disp = evaluateAppointmentDisplay({
      plan: ongoingPlan,
      currentLocationId: PLAZA.id,
      worldTimestamp: "2084-06-15 12:45",
      edges: EDGES,
      locNameById: LOC_NAMES,
    });
    expect(disp?.statusLabel).toBe("Ongoing (partial) meeting: East Plaza");
    expect(disp?.herePill).toBeNull();

    const clockDisp = evaluateClockPlanDisplay({
      plan: ongoingPlan,
      currentLocationId: PLAZA.id,
      worldTimestamp: "2084-06-15 12:45",
      edges: EDGES,
      locNameById: LOC_NAMES,
    });
    expect(clockDisp.statusLabel).toBe("Ongoing (partial) meeting: East Plaza (Route paused)");
    expect(clockDisp.herePill).toBeNull();

    const summaryHtml = renderToStaticMarkup(
      <PartyPlanSummary
        plan={ongoingPlan}
        currentLocationId={PLAZA.id}
        worldTimestamp="2084-06-15 12:45"
        edges={EDGES}
        locNameById={LOC_NAMES}
        playerReachableIds={undefined}
      />
    );
    expect(summaryHtml).toContain("Route paused");
    expect(summaryHtml).toContain("Ongoing (partial)");

    const stripHtml = renderToStaticMarkup(
      <ScheduleStatusStrip
        currentLocationId={PLAZA.id}
        currentLocation={PLAZA}
        worldTimestamp="2084-06-15 12:45"
        existingPlan={ongoingPlan}
        edges={EDGES}
        locNameById={LOC_NAMES}
      />
    );
    expect(stripHtml).toContain("Ongoing (partial) meeting: East Plaza");
  });

  it("renders AppointmentAttendeesPicker chips, selector, and Player-Mode hidden badge", () => {
    const pickerHtml = renderToStaticMarkup(
      <AppointmentAttendeesPicker
        attendees={[
          { kind: "player", id: USER_PARTY_MEMBER_ID },
          { kind: "character", id: CHAR_SOLIS.id },
          { kind: "party", id: PARTY_SYNDICATE.id },
        ]}
        unitKind="solo"
        unitId={CHAR_MIRA.id}
        participants={[CHAR_MIRA, CHAR_SOLIS, CHAR_KAEL]}
        parties={[PARTY_SYNDICATE]}
        personaName="Vesper"
        onChange={vi.fn()}
      />
    );
    expect(pickerHtml).toContain("Vesper");
    expect(pickerHtml).toContain("Solis");
    expect(pickerHtml).toContain("Syndicate Trio");
    expect(pickerHtml).toContain("appointment-attendee-select");

    const hiddenHtml = renderToStaticMarkup(
      <AppointmentAttendeesPicker
        attendees={[]}
        hiddenInPlayerMode={true}
        onChange={vi.fn()}
      />
    );
    expect(hiddenHtml).toContain("Attendees hidden in Player Mode");
  });

  it("renders AppointmentsSection D2 locked ongoing controls, amber End now, D3 group hint, mirror toggle, and hidden secret badge", () => {
    const ongoingAppt: AppointmentEntry = {
      id: "ao_ui",
      scheduled_arrival_at: "2084-06-15 14:00",
      location_id: PLAZA.id,
      label: "Archive Handover",
      linger_minutes: 60,
      grace_minutes: 30,
      status: "ongoing",
      group_id: "grp_mirror",
      started_at: "2084-06-15 14:00",
      meeting_with: [{ kind: "character", id: CHAR_SOLIS.id }],
    };
    const secretAppt: AppointmentEntry = {
      id: "sec_ui",
      scheduled_arrival_at: "2084-06-15 18:00",
      location_id: SECRET_ROUTINE_LOCATION_SENTINEL,
      meeting_with_hidden: true,
    };

    const html = renderToStaticMarkup(
      <AppointmentsSection
        unitKind="solo"
        unitId={CHAR_MIRA.id}
        unitLabel="Mira"
        appointments={[ongoingAppt, secretAppt]}
        worldTimestamp="2084-06-15 14:15"
        clockParseable={true}
        locations={[HUB, PLAZA]}
        participants={[CHAR_MIRA, CHAR_SOLIS]}
        parties={[PARTY_SYNDICATE]}
        personaName="Vesper"
        mirrorToAttendees={true}
        onChangeAppointments={vi.fn()}
        onToggleMirrorToAttendees={vi.fn()}
        onEndAppointmentNow={vi.fn()}
        onClearAppointments={vi.fn()}
      />
    );

    expect(html).toContain("appointment-status-pill--ongoing");
    expect(html).toContain("Ongoing");
    expect(html).toContain("btn-amber appointment-end-now-btn");
    expect(html).toContain("End now");
    expect(html).toContain("Ongoing meeting — time, venue, attendees, duration, and grace are locked (label editable).");
    expect(html).toMatch(/aria-label="Appointment 1 location"[^>]*disabled=""/);
    expect(html).toMatch(/aria-label="Appointment 1 date"[^>]*disabled=""/);
    expect(html).toMatch(/aria-label="Appointment 1 start time"[^>]*disabled=""/);
    expect(html).toMatch(/aria-label="Appointment 1 end time"[^>]*disabled=""/);
    // D2 keeps label/activity editable even while ongoing
    expect(html).toContain('aria-label="Appointment 1 activity"');
    expect(html).toContain('value="Archive Handover"');
    expect(html).not.toMatch(/aria-label="Appointment 1 activity"[^>]*disabled=""/);
    // D3 group hint & mirror toggle
    expect(html).toContain("Linked meeting — deleting affects all mirrored schedules.");
    expect(html).toContain("Mirror onto attendees&#x27; schedules");
    // Secret masking badge
    expect(html).toContain("Attendees hidden in Player Mode");
  });

  it("renders attendee names and mirror toggle inside GmMovementProposalCard and GmTalkDrawer", () => {
    const proposal: GmMovementProposal = {
      id: "prop_appt_1",
      status: "pending",
      created_at: "2084-06-15T10:00:00Z",
      draft: {
        action: "set",
        unit_kind: "character",
        unit_id: CHAR_MIRA.id,
        unit_name: "Mira",
        mode: "routine",
        target_location_ids: [],
        routine_entries: [],
        appointments: [
          {
            id: "a_gm_mw",
            scheduled_arrival_at: "2084-06-15 18:00",
            location_id: PLAZA.id,
            label: "Meet Solis",
            linger_minutes: 30,
            grace_minutes: 30,
            meeting_with: [
              { kind: "character", id: CHAR_SOLIS.id },
              { kind: "party", id: PARTY_SYNDICATE.id },
            ],
          },
        ],
        mirror_to_attendees: true,
        loop: false,
        dwell_minutes: 0,
        unit_speed_modifier: 1,
        rationale: "Schedule a briefing with Solis.",
      },
    };

    const cardHtml = renderToStaticMarkup(
      <GmMovementProposalCard
        proposal={proposal}
        unlockLore={false}
        visibleLocations={[HUB, PLAZA]}
        visibleEdges={EDGES}
        worldTimestamp="2084-06-15 10:00"
        parties={[PARTY_SYNDICATE]}
        participants={[CHAR_MIRA, CHAR_SOLIS]}
        personaName="Vesper"
      />
    );
    expect(cardHtml).toContain("Solis");
    expect(cardHtml).toContain("Syndicate Trio");
    expect(cardHtml).toContain("Mirror onto attendees&#x27; schedules");

    const drawerHtml = renderToStaticMarkup(
      <GmTalkDrawer
        campaignTitle="Night Shift"
        worldName="Station"
        unlockLore={false}
        isClosing={false}
        isExpanded={false}
        isCampaignStreaming={false}
        messages={[
          {
            id: "m_gm",
            campaign_id: "camp_1",
            anchor_turn_id: null,
            role: "assistant",
            content: "Scheduled the meeting.",
            mentions: [],
            sources: [],
            created_at: "2084-06-15T10:00:00Z",
            movement_proposals: [proposal],
          },
        ]}
        isLoading={false}
        isStreaming={false}
        streamingText=""
        streamingSources={[]}
        error={null}
        clearConfirm={false}
        isClearing={false}
        copiedId={null}
        expandedSources={{}}
        modelMeta={null}
        visibleLocations={[HUB, PLAZA]}
        visibleEdges={EDGES}
        worldTimestamp="2084-06-15 10:00"
        parties={[PARTY_SYNDICATE]}
        participants={[CHAR_MIRA, CHAR_SOLIS]}
        personaName="Vesper"
        onInsertAtTrigger={vi.fn()}
        onClearChat={vi.fn()}
        onCopyMessage={vi.fn()}
        onToggleSources={vi.fn()}
        onDismissError={vi.fn()}
        onToggleExpanded={vi.fn()}
        onMinimize={vi.fn()}
      />
    );
    expect(drawerHtml).toContain("Meet Solis");
    expect(drawerHtml).toContain("Syndicate Trio");
    expect(drawerHtml).toContain("Solis");
  });
});
