import { describe, expect, it } from "vitest";
import {
  USER_PARTY_MEMBER_ID,
  type AppointmentEntry,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type LocationEdge,
  type LocationNode,
  type MovementPlan,
  type PartyRecord,
} from "../../types";
import {
  isBundledCharacter,
  isBundledCharacterEligibleForRemoteMention,
  isBundledCharacterPromoted,
  isBundledCharacterVisibleInCodex,
  isBundledCharacterVisibleOnMapOrElsewhere,
} from "../bundledCastVisibility";
import { computeVisibleMapPresence } from "../mapPresence";

function makeChar(
  id: string,
  name: string,
  character_scope: "library" | "world_bundled" = "library"
): CharacterRecord {
  return {
    id,
    name,
    tagline: "",
    core_persona: "",
    character_scope,
    address_aliases: character_scope === "world_bundled" ? ["bartender"] : [],
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Neutral",
      valence: 0,
      arousal: 0,
      core_drive: "",
      core_fear: "",
      default_want: "",
      default_plan: "",
    },
    initial_message: "",
    tags: [],
    creator: "",
    creator_notes: "",
    portraits: {},
    gallery: [],
    memory_shards: [],
    version: 1,
    created_at: "2025-01-01T00:00:00Z",
  };
}

function makeLoc(
  id: string,
  name: string,
  is_starting_location = false
): LocationNode {
  return {
    id,
    world_id: "world_1",
    name,
    summary: "",
    description: "",
    environmental_tags: [],
    is_starting_location,
    is_visited: true,
    lore_nodes: [],
  };
}

function makeEdge(
  id: string,
  from_location_id: string,
  to_location_id: string
): LocationEdge {
  return {
    id,
    world_id: "world_1",
    from_location_id,
    to_location_id,
    direction_label: "north",
    distance_meters: 20,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  };
}

function makePlan(appointments: AppointmentEntry[]): MovementPlan {
  return {
    mode: "routine",
    target_location_ids: ["loc_hub"],
    loop: false,
    dwell_minutes: 0,
    unit_speed_modifier: 1,
    known_secret_links: [],
    bypass_blocked_links: [],
    status: "dwelling",
    target_index: 0,
    waypoints: ["loc_hub"],
    leg_elapsed_minutes: 0,
    dwell_remaining_minutes: 0,
    in_transit: false,
    appointments,
  };
}

function makeState(
  character_id: string,
  current_location_id: string,
  movement_plan: CharacterStateSnapshot["movement_plan"] = null
): CharacterStateSnapshot {
  return {
    turn_id: "turn_0",
    character_id,
    current_location_id,
    mood_label: "Neutral",
    valence: 0,
    arousal: 0.2,
    active_want: "",
    active_plan: "",
    relationship_notes: {},
    inventory: [],
    equipped: [],
    physical_stance: "unspecified",
    movement_plan,
  };
}

describe("bundledCastVisibility & mapPresence gating", () => {
  it("distinguishes library vs world_bundled characters and checks promotion", () => {
    const lead = makeChar("lead_1", "Kira", "library");
    const local = makeChar("local_1", "Old Jin", "world_bundled");

    expect(isBundledCharacter(lead)).toBe(false);
    expect(isBundledCharacter(local)).toBe(true);
    expect(isBundledCharacterPromoted({ characterId: "local_1" })).toBe(false);

    const playerParty: PartyRecord = {
      id: "party_player",
      name: "Vanguard",
      member_ids: [USER_PARTY_MEMBER_ID, "local_1"],
      leader_id: USER_PARTY_MEMBER_ID,
      location_id: "loc_hub",
    };
    expect(
      isBundledCharacterPromoted({
        characterId: "local_1",
        activeParties: [playerParty],
      })
    ).toBe(true);

    expect(
      isBundledCharacterPromoted({
        characterId: "local_1",
        movementPlan: makePlan([
          {
            id: "appt_npc_only",
            scheduled_arrival_at: "2025-01-01 18:00",
            location_id: "loc_hub",
            meeting_with: [{ kind: "character", id: "lead_1" }],
            status: "pending",
          },
        ]),
      })
    ).toBe(false);

    expect(
      isBundledCharacterPromoted({
        characterId: "local_1",
        movementPlan: makePlan([
          {
            id: "appt_player",
            scheduled_arrival_at: "2025-01-01 18:00",
            location_id: "loc_hub",
            meeting_with: [{ kind: "player", id: USER_PARTY_MEMBER_ID }],
            status: "ongoing_partial",
          },
        ]),
      })
    ).toBe(true);
  });

  it("gates map/Elsewhere visibility, Codex discovery, and remote @mentions uniformly", () => {
    const local = makeChar("local_1", "Old Jin", "world_bundled");
    const met = new Set<string>(["local_1"]);

    expect(
      isBundledCharacterVisibleOnMapOrElsewhere({
        char: local,
        unlockLore: false,
      })
    ).toBe(false);
    expect(
      isBundledCharacterVisibleOnMapOrElsewhere({
        char: local,
        unlockLore: true,
      })
    ).toBe(true);

    expect(
      isBundledCharacterVisibleInCodex({
        char: local,
        unlockLore: false,
        metCharacterIds: [],
      })
    ).toBe(false);
    expect(
      isBundledCharacterVisibleInCodex({
        char: local,
        unlockLore: false,
        metCharacterIds: met,
      })
    ).toBe(true);

    expect(
      isBundledCharacterEligibleForRemoteMention({
        char: local,
        isColocated: false,
        unlockLore: false,
        metCharacterIds: [],
      })
    ).toBe(false);
    expect(
      isBundledCharacterEligibleForRemoteMention({
        char: local,
        isColocated: true,
        unlockLore: false,
        metCharacterIds: [],
      })
    ).toBe(true);
    expect(
      isBundledCharacterEligibleForRemoteMention({
        char: local,
        isColocated: false,
        unlockLore: false,
        metCharacterIds: met,
      })
    ).toBe(true);
  });

  it("omits non-promoted world_bundled characters from computeVisibleMapPresence in Player Mode and reveals them on GM/promotion", () => {
    const hub = makeLoc("loc_hub", "Plaza", true);
    const bar = makeLoc("loc_bar", "Noodle Stall");
    const edge = makeEdge("edge_1", hub.id, bar.id);
    const lead = makeChar("lead_1", "Kira", "library");
    const local = makeChar("local_1", "Old Jin", "world_bundled");

    const states = {
      lead_1: makeState("lead_1", bar.id),
      local_1: makeState("local_1", bar.id),
    };
    const records = { lead_1: lead, local_1: local };

    const playerPresence = computeVisibleMapPresence({
      locations: [hub, bar],
      edges: [edge],
      parties: [],
      characterStates: states,
      characterRecords: records,
      activeLocationId: hub.id,
      unlockLore: false,
      visitedLocationIds: [hub.id, bar.id],
    });
    expect(playerPresence.stationaryByLocationId[bar.id]?.map((o) => o.id)).toEqual([
      "lead_1",
    ]);
    expect(playerPresence.hiddenCharacterIds.has("local_1")).toBe(true);

    const gmPresence = computeVisibleMapPresence({
      locations: [hub, bar],
      edges: [edge],
      parties: [],
      characterStates: states,
      characterRecords: records,
      activeLocationId: hub.id,
      unlockLore: true,
      visitedLocationIds: [hub.id, bar.id],
    });
    expect(gmPresence.stationaryByLocationId[bar.id]?.map((o) => o.id)).toEqual([
      "lead_1",
      "local_1",
    ]);

    const promotedStates = {
      ...states,
      local_1: makeState(
        "local_1",
        bar.id,
        makePlan([
          {
            id: "appt_1",
            scheduled_arrival_at: "2025-01-01 20:00",
            location_id: bar.id,
            status: "pending",
          },
        ])
      ),
    };
    const promotedPresence = computeVisibleMapPresence({
      locations: [hub, bar],
      edges: [edge],
      parties: [],
      characterStates: promotedStates,
      characterRecords: records,
      activeLocationId: hub.id,
      unlockLore: false,
      visitedLocationIds: [hub.id, bar.id],
    });
    expect(
      promotedPresence.stationaryByLocationId[bar.id]?.map((o) => o.id)
    ).toEqual(["lead_1", "local_1"]);
  });
});
