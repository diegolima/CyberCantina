import { describe, expect, it } from "vitest";
import type {
  CampaignStateBundle,
  LocationContainer,
  LocationEdge,
  LocationNode,
  WorldRecord,
} from "../../types";
import { USER_PARTY_MEMBER_ID } from "../../types";
import {
  computeFastTravelReachabilityMap,
  filterTravelDestinations,
  findUpcomingAppointmentConflict,
  MAX_FAST_TRAVEL_HOPS,
  resolveCampaignFastTravelTopology,
  resolveOriginFastTravelBlockReason,
  resolveTravelTargetFromQuery,
} from "../fastTravelRouting";
import {
  applyFastTravelHop,
} from "../turnDelta";
import {
  buildInitialLiveStreamState,
  buildTurnSubmitPayload,
} from "../turnSubmitPayload";

function makeLoc(
  id: string,
  name: string,
  container_id: string | null = null
): LocationNode {
  return {
    id,
    world_id: "w1",
    name,
    summary: name,
    description: name,
    environmental_tags: [],
    is_starting_location: id === "loc_0",
    container_id,
    is_visited: true,
  };
}

function makeEdge(
  id: string,
  from_location_id: string,
  to_location_id: string,
  overrides: Partial<LocationEdge> = {}
): LocationEdge {
  return {
    id,
    world_id: "w1",
    from_location_id,
    to_location_id,
    direction_label: `${from_location_id}->${to_location_id}`,
    distance_meters: 140,
    speed_modifier: 1,
    is_blocked: false,
    is_secret: false,
    obstacles: [],
    ...overrides,
  };
}

function makeBundleAndWorld(opts: {
  locations: LocationNode[];
  edges: LocationEdge[];
  containers?: LocationContainer[];
  visitedIds?: string[];
  revealedEdgeIds?: string[];
  unlockLore?: boolean;
  presentIds?: string[];
  characterStates?: CampaignStateBundle["character_states"];
  parties?: CampaignStateBundle["current_world_snapshot"]["parties"];
  playerItems?: { id: string; name: string; unlocks_links?: LocationEdge[] }[];
}) {
  const visitedIds = opts.visitedIds ?? opts.locations.map((l) => l.id);
  const visitedSet = new Set(visitedIds);
  const locsWithVisited = opts.locations.map((l) => ({
    ...l,
    is_visited: visitedSet.has(l.id),
  }));
  const world: WorldRecord = {
    id: "w1",
    name: "Test World",
    global_rules: {
      genre: "Sci-Fi",
      tone: "Grounded",
      setting_overview: "",
      tech_or_magic_rules: "",
      starting_timestamp: "2026-06-15 10:00",
    },
    locations: locsWithVisited,
    containers: opts.containers ?? [],
    edges: opts.edges,
    lore_nodes: [],
    media: [],
    created_at: "2026-06-15T10:00:00Z",
  };

  const bundle = {
    campaign: {
      id: "camp_1",
      name: "Campaign",
      world_id: "w1",
      character_id: "char_comp",
      active_leaf_turn_id: "turn_0",
      world_settings: {
        unlock_lore: Boolean(opts.unlockLore),
      },
      persona_snapshot: {
        id: "pers_1",
        name: "Player",
        equipped: [],
        inventory: [],
        created_at: "2026-06-15T10:00:00Z",
      },
    },
    active_branch_turns: [
      {
        id: "turn_0",
        campaign_id: "camp_1",
        parent_turn_id: null,
        depth_index: 0,
        actor_id: "__narrator__",
        user_message: "Start",
        raw_prose: "Start",
        cognition: { feeling: "Calm", want: "", plan: "" },
        pre_turn: {
          user_sentiment: "neutral",
          subtext_interpretation: "",
          mentioned_entities: [],
          spatial_intent: "none",
          active_speaker_id: "__narrator__",
          speaker_order: [],
          dice_mode: "disabled",
        },
        post_turn: {},
        recalled_items: [],
        world_snapshot: {
          turn_id: "turn_0",
          world_timestamp: "2026-06-15 10:00",
          active_location_id: locsWithVisited[0].id,
          scene_flags: [],
          visited_location_ids: visitedIds,
          revealed_edge_ids: opts.revealedEdgeIds ?? [],
          edge_block_overrides: {},
          parties: opts.parties ?? [],
        },
        character_states: opts.characterStates ?? {},
        created_at: "2026-06-15T10:00:00Z",
      },
    ],
    all_turn_nodes: [],
    character_states: opts.characterStates ?? {},
    character_records: {
      char_npc: {
        id: "char_npc",
        name: "Julian",
        character_scope: "library",
      },
      char_comp: {
        id: "char_comp",
        name: "Iris",
        character_scope: "library",
      },
    },
    present_character_ids: opts.presentIds ?? [],
    active_location: locsWithVisited[0],
    neighbor_locations: [],
    visible_locations: locsWithVisited,
    visible_edges: opts.edges,
    containers: opts.containers ?? [],
    current_world_snapshot: {
      turn_id: "turn_0",
      world_timestamp: "2026-06-15 10:00",
      active_location_id: locsWithVisited[0].id,
      scene_flags: [],
      visited_location_ids: visitedIds,
      revealed_edge_ids: opts.revealedEdgeIds ?? [],
      edge_block_overrides: {},
      parties: opts.parties ?? [],
    },
    current_persona_turn_state: {
      turn_id: "turn_0",
      equipped: [],
      inventory: [],
      physical_stance: "standing",
      physical_context: "",
      player_bypass_blocked_links: [],
    },
  } as unknown as CampaignStateBundle;

  return { bundle, world };
}

describe("fastTravelRouting parity, anti-radar, and conflict checks", () => {
  it("optimizes fastest travel time, enforces visited/secret(even GM)/hazard/lock/32-hop rules, and dims 0-valid containers", () => {
    const containers: LocationContainer[] = [
      { id: "cont_valid", world_id: "w1", name: "Spire", description: "", depth: 1, environmental_tags: [] },
      { id: "cont_empty", world_id: "w1", name: "Sublevel", description: "", depth: 1, environmental_tags: [] },
    ];
    const locations = [
      makeLoc("loc_0", "Lobby"),
      makeLoc("loc_1", "Hallway", "cont_valid"),
      makeLoc("loc_2", "Gallery", "cont_valid"),
      makeLoc("loc_3", "Destination", "cont_valid"),
      makeLoc("loc_rail", "Rail Hub"),
      makeLoc("loc_unvis", "Unvisited Room", "cont_empty"),
      makeLoc("loc_sec", "Secret Room"),
      makeLoc("loc_obs", "Broken Bridge"),
      makeLoc("loc_locked", "Vault"),
    ];
    const edges = [
      makeEdge("e01", "loc_0", "loc_1", { distance_meters: 140 }), // 2m
      makeEdge("e12", "loc_1", "loc_2", { distance_meters: 140 }), // 2m
      makeEdge("e23", "loc_2", "loc_3", { distance_meters: 140 }), // 2m (walk total 6m)
      makeEdge("e0r", "loc_0", "loc_rail", { distance_meters: 700, speed_modifier: 10 }), // 1m
      makeEdge("er3", "loc_rail", "loc_3", { distance_meters: 700, speed_modifier: 10 }), // 1m (rail total 2m)
      makeEdge("e0u", "loc_0", "loc_unvis"),
      makeEdge("e0s", "loc_0", "loc_sec", { is_secret: true }),
      makeEdge("e0o", "loc_0", "loc_obs", { obstacles: ["Rubble"] }),
      makeEdge("e01_obs", "loc_0", "loc_1", { distance_meters: 140, obstacles: ["slippery_stone"] }),
      makeEdge("e0l", "loc_0", "loc_locked", { is_blocked: true, obstacles: ["Keycard"] }),
    ];

    // Even with GM unlock_lore=true AND NPC occupying loc_rail/loc_3, static route obeys revealed secrets & zero anti-radar leak
    const { bundle, world } = makeBundleAndWorld({
      locations,
      edges,
      containers,
      visitedIds: [
        "loc_0",
        "loc_1",
        "loc_2",
        "loc_3",
        "loc_rail",
        "loc_sec",
        "loc_obs",
        "loc_locked",
      ],
      unlockLore: true,
      characterStates: {
        char_npc: {
          turn_id: "turn_0",
          character_id: "char_npc",
          current_location_id: "loc_3",
          emotions: {},
          physical_stance: "standing",
          physical_context: "",
        } as unknown as NonNullable<CampaignStateBundle["character_states"]>[string],
      },
    });

    const map = computeFastTravelReachabilityMap({
      bundle,
      world,
      coLocatedPartyNpcIds: [],
    });

    expect(map.routesByLocationId.get("loc_3")?.pathLocationIds).toEqual([
      "loc_0",
      "loc_rail",
      "loc_3",
    ]);
    expect(map.routesByLocationId.get("loc_3")?.hops).toBe(2);
    expect(map.routesByLocationId.get("loc_3")?.containerBreadcrumb).toBe("Spire");

    expect(map.disabledLocationIds.has("loc_0")).toBe(true);
    expect(map.disabledReasonByLocationId.get("loc_0")).toBe("Current location");
    expect(map.disabledReasonByLocationId.get("loc_unvis")).toBe("Not yet visited");
    expect(map.disabledReasonByLocationId.get("loc_sec")).toBe("No fast-travel route");
    // Open passage with obstacle tags IS fast-travelable, and +15% routing weight prefers clean e01 over e01_obs
    expect(map.routesByLocationId.has("loc_obs")).toBe(true);
    expect(map.routesByLocationId.get("loc_1")?.pathEdgeIds).toEqual(["e01"]);
    expect(map.disabledReasonByLocationId.get("loc_locked")).toBe("Blocked passage");
    expect(map.dimmedContainerIds.has("cont_empty")).toBe(true);
    expect(map.dimmedContainerIds.has("cont_valid")).toBe(false);

    // Branch-relocking an open edge (edge_block_overrides[key] = true) blocks fast travel
    bundle.current_world_snapshot.edge_block_overrides = {
      "loc_0->loc_obs": true,
    };
    const relockedMap = computeFastTravelReachabilityMap({
      bundle,
      world,
      coLocatedPartyNpcIds: [],
    });
    expect(relockedMap.routesByLocationId.has("loc_obs")).toBe(false);
    expect(relockedMap.disabledReasonByLocationId.get("loc_obs")).toBe("Blocked passage");
  });

  it("matches backend tie-breakers, Pareto <=32-hop alternate route, float quantization, and escort/override unlocks", () => {
    // Build:
    // - loc_0 -> loc_f1 (10m) -> loc_float (60m): IEEE-754 sum < 70/70, direct loc_0->loc_float (70m) must win (1 hop)
    // - loc_0 -> loc_tie_b -> loc_tie_end (140+140) vs loc_0 -> loc_tie_a -> loc_tie_end (140+140): smaller edge.id wins
    // - loc_0 -> loc_escort (is_blocked=true, unlocked via escort companion item)
    // - loc_0 -> loc_override (is_blocked=true, unlocked via edge_block_overrides["e_ov": false])
    const compItem = {
      id: "item_key",
      name: "Passkey",
      unlocks_links: [
        {
          from_location_id: "loc_0",
          to_location_id: "loc_escort",
          bidirectional: true,
        },
      ],
    };
    const locations = [
      makeLoc("loc_0", "Origin"),
      makeLoc("loc_f1", "FloatMid"),
      makeLoc("loc_float", "FloatGoal"),
      makeLoc("loc_tie_a", "TieA"),
      makeLoc("loc_tie_b", "TieB"),
      makeLoc("loc_tie_end", "TieEnd"),
      makeLoc("loc_escort", "EscortRoom"),
      makeLoc("loc_override", "OverrideRoom"),
    ];
    const edges = [
      makeEdge("e_f1", "loc_0", "loc_f1", { distance_meters: 10 }),
      makeEdge("e_f2", "loc_f1", "loc_float", { distance_meters: 60 }),
      makeEdge("e_f_direct", "loc_0", "loc_float", { distance_meters: 70 }),
      makeEdge("e_tb1", "loc_0", "loc_tie_b", { distance_meters: 140 }),
      makeEdge("e_tb2", "loc_tie_b", "loc_tie_end", { distance_meters: 140 }),
      makeEdge("e_ta1", "loc_0", "loc_tie_a", { distance_meters: 140 }),
      makeEdge("e_ta2", "loc_tie_a", "loc_tie_end", { distance_meters: 140 }),
      makeEdge("e_esc", "loc_0", "loc_escort", { is_blocked: true }),
      makeEdge("e_ov", "loc_0", "loc_override", { is_blocked: true }),
    ];
    const { bundle, world } = makeBundleAndWorld({
      locations,
      edges,
      characterStates: {
        char_comp: {
          turn_id: "turn_0",
          character_id: "char_comp",
          current_location_id: "loc_0",
          equipped: [compItem],
          inventory: [],
          emotions: {},
          physical_stance: "standing",
          physical_context: "",
        } as unknown as NonNullable<CampaignStateBundle["character_states"]>[string],
      },
    });
    bundle.current_world_snapshot.edge_block_overrides = {
      "loc_0->loc_override": false,
    };

    const map = computeFastTravelReachabilityMap({
      bundle,
      world,
      coLocatedPartyNpcIds: ["char_comp"],
    });
    // Quantized equal-time tie prefers 1 hop + has leading ~ in etaLabel
    expect(map.routesByLocationId.get("loc_float")?.hops).toBe(1);
    expect(map.routesByLocationId.get("loc_float")?.etaLabel).toBe("~1m · 1 hop");
    // Equal time & equal hops chooses smaller edge.id ("e_ta1" < "e_tb1")
    expect(map.routesByLocationId.get("loc_tie_end")?.pathLocationIds).toEqual([
      "loc_0",
      "loc_tie_a",
      "loc_tie_end",
    ]);
    expect(map.routesByLocationId.has("loc_escort")).toBe(true);
    expect(map.routesByLocationId.has("loc_override")).toBe(true);
  });

  it("enforces MAX_FAST_TRAVEL_HOPS = 32 cleanly and preserves Pareto <=32-hop alternate route", () => {
    const locations = Array.from({ length: MAX_FAST_TRAVEL_HOPS + 4 }, (_, i) =>
      makeLoc(`loc_${i}`, `Room ${i}`)
    );
    const edges = [
      ...Array.from({ length: MAX_FAST_TRAVEL_HOPS + 1 }, (_, i) =>
        makeEdge(`e_${i}`, `loc_${i}`, `loc_${i + 1}`, { distance_meters: 70 })
      ),
      // Dead-end 33rd hop from loc_32 -> loc_34 (not connected via loc_33)
      makeEdge(
        "e_deadend_33",
        `loc_${MAX_FAST_TRAVEL_HOPS}`,
        `loc_${MAX_FAST_TRAVEL_HOPS + 2}`,
        { distance_meters: 70 }
      ),
      // Slow 2-hop alternate to loc_33 (MAX+1): loc_0 -> loc_alt (7000m) -> loc_33 (7000m)
      makeEdge("e_alt_1", "loc_0", `loc_${MAX_FAST_TRAVEL_HOPS + 3}`, {
        distance_meters: 7000,
      }),
      makeEdge(
        "e_alt_2",
        `loc_${MAX_FAST_TRAVEL_HOPS + 3}`,
        `loc_${MAX_FAST_TRAVEL_HOPS + 1}`,
        { distance_meters: 7000 }
      ),
    ];
    const { bundle, world } = makeBundleAndWorld({ locations, edges });
    const map = computeFastTravelReachabilityMap({
      bundle,
      world,
      coLocatedPartyNpcIds: [],
    });
    expect(map.routesByLocationId.has(`loc_${MAX_FAST_TRAVEL_HOPS}`)).toBe(true);
    // loc_33 picks Pareto 2-hop alternate despite faster 33-hop path exceeding limit
    expect(
      map.routesByLocationId.get(`loc_${MAX_FAST_TRAVEL_HOPS + 1}`)?.pathLocationIds
    ).toEqual([
      "loc_0",
      `loc_${MAX_FAST_TRAVEL_HOPS + 3}`,
      `loc_${MAX_FAST_TRAVEL_HOPS + 1}`,
    ]);
    // loc_34 has no <=32-hop route at all -> disabled with 32-hop limit reason
    expect(map.routesByLocationId.has(`loc_${MAX_FAST_TRAVEL_HOPS + 2}`)).toBe(false);
    expect(map.disabledReasonByLocationId.get(`loc_${MAX_FAST_TRAVEL_HOPS + 2}`)).toBe(
      `Exceeds ${MAX_FAST_TRAVEL_HOPS}-hop limit`
    );
  });

  it("checks origin block states, world=null, isEditingTurn, duplicate name disambiguation, and pending appointment warnings", () => {
    const locations = [
      makeLoc("loc_0", "Lobby"),
      makeLoc("loc_h1", "Hallway", "c1"),
      makeLoc("loc_h2", "Hallway", "c2"),
    ];
    const containers: LocationContainer[] = [
      { id: "c1", world_id: "w1", name: "Deck 1", description: "", depth: 1, environmental_tags: [] },
      { id: "c2", world_id: "w1", name: "Deck 2", description: "", depth: 1, environmental_tags: [] },
    ];
    const edges = [
      makeEdge("e1", "loc_0", "loc_h1", { distance_meters: 140 }), // 2m
      makeEdge("e2", "loc_0", "loc_h2", { distance_meters: 350 }), // 5m
    ];
    const { bundle, world } = makeBundleAndWorld({
      locations,
      edges,
      containers,
      parties: [
        {
          id: "party_user",
          name: "Player Party",
          leader_id: USER_PARTY_MEMBER_ID,
          member_ids: [USER_PARTY_MEMBER_ID],
          location_id: "loc_0",
          movement_plan: {
            mode: "manual",
            status: "dwelling",
            loop: false,
            dwell_minutes: 0,
            unit_speed_modifier: 1,
            target_location_ids: [],
            waypoints: [],
            target_index: 0,
            leg_elapsed_minutes: 0,
            dwell_remaining_minutes: 0,
            in_transit: false,
            known_secret_links: [],
            bypass_blocked_links: [],
            appointments: [
              {
                id: "appt_pending",
                location_id: "loc_0",
                scheduled_arrival_at: "2026-06-15 10:04",
                status: "pending",
                label: "Briefing",
              },
            ],
          },
        },
      ],
      characterStates: {
        char_npc: {
          turn_id: "turn_0",
          character_id: "char_npc",
          current_location_id: "loc_h2",
          emotions: {},
          physical_stance: "standing",
          physical_context: "",
          movement_plan: {
            mode: "routine",
            status: "dwelling",
            loop: false,
            dwell_minutes: 0,
            unit_speed_modifier: 1,
            target_location_ids: [],
            waypoints: [],
            target_index: 0,
            leg_elapsed_minutes: 0,
            dwell_remaining_minutes: 0,
            in_transit: false,
            known_secret_links: [],
            bypass_blocked_links: [],
            appointments: [
              {
                id: "appt_secret_npc",
                location_id: "loc_h2",
                scheduled_arrival_at: "2026-06-15 10:01",
                status: "pending",
                label: "NPC Private Secret",
              },
            ],
          },
        } as unknown as NonNullable<CampaignStateBundle["character_states"]>[string],
      },
    });

    expect(
      resolveOriginFastTravelBlockReason({
        bundle,
        world: null,
        coLocatedPartyNpcIds: [],
        isEditingTurn: false,
      })
    ).toBe("Map data loading");
    expect(
      resolveOriginFastTravelBlockReason({
        bundle,
        world,
        coLocatedPartyNpcIds: [],
        isEditingTurn: true,
      })
    ).toBe("Unavailable while editing");

    // Origin active NPC / stationary party / ongoing appointment block reasons
    const occBundle = {
      ...bundle,
      present_character_ids: ["char_npc"],
      character_states: {
        ...bundle.character_states,
        char_npc: {
          ...bundle.character_states!.char_npc,
          current_location_id: "loc_0",
        },
      },
    } as unknown as CampaignStateBundle;
    expect(
      resolveOriginFastTravelBlockReason({
        bundle: occBundle,
        world,
        coLocatedPartyNpcIds: [],
        isEditingTurn: false,
      })
    ).toBe("Cannot fast travel while characters are active here");

    const ongoingApptBundle = {
      ...bundle,
      current_world_snapshot: {
        ...bundle.current_world_snapshot,
        parties: [
          {
            ...bundle.current_world_snapshot.parties![0],
            movement_plan: {
              ...bundle.current_world_snapshot.parties![0].movement_plan!,
              appointments: [
                {
                  id: "appt_now",
                  location_id: "loc_0",
                  scheduled_arrival_at: "2026-06-15 10:00",
                  status: "ongoing",
                  label: "Active",
                },
              ],
            },
          },
        ],
      },
    } as unknown as CampaignStateBundle;
    expect(
      resolveOriginFastTravelBlockReason({
        bundle: ongoingApptBundle,
        world,
        coLocatedPartyNpcIds: [],
        isEditingTurn: false,
      })
    ).toBe("Cannot fast travel while an appointment is ongoing");

    // Non-pending appointments are ignored, while player-facing NPC pending appointments trigger warning
    const mixedApptBundle = {
      ...bundle,
      character_states: {
        char_npc: {
          ...bundle.character_states!.char_npc,
          movement_plan: {
            ...bundle.character_states!.char_npc.movement_plan!,
            appointments: [
              {
                id: "appt_done",
                location_id: "loc_h1",
                scheduled_arrival_at: "2026-06-15 10:01",
                status: "completed",
                label: "Already Completed",
                meeting_with: [{ kind: "player", id: "user" }],
              },
              {
                id: "appt_npc_with_player",
                location_id: "loc_h2",
                scheduled_arrival_at: "2026-06-15 10:03",
                status: "pending",
                label: "Dockside Meet",
                meeting_with: [{ kind: "player", id: "user" }],
              },
            ],
          },
        },
      },
    } as unknown as CampaignStateBundle;

    const map = computeFastTravelReachabilityMap({
      bundle,
      world,
      coLocatedPartyNpcIds: [],
    });
    expect(filterTravelDestinations(map.destinations, "deck 2").map((d) => d.locationId)).toEqual([
      "loc_h2",
    ]);
    expect(resolveTravelTargetFromQuery("Hallway", map.destinations).kind).toBe("ambiguous");

    // 2m trip avoids 10:04 pending appointment (and ignores NPC private 10:01 appointment!)
    expect(
      findUpcomingAppointmentConflict({
        bundle,
        route: map.routesByLocationId.get("loc_h1"),
        coLocatedPartyNpcIds: [],
      })
    ).toBeNull();
    // 5m trip triggers Briefing warning
    const warn = findUpcomingAppointmentConflict({
      bundle,
      route: map.routesByLocationId.get("loc_h2"),
      coLocatedPartyNpcIds: [],
    });
    expect(warn).toContain("Briefing");
    expect(warn).not.toContain("NPC Private Secret");

    const npcMeetWarn = findUpcomingAppointmentConflict({
      bundle: mixedApptBundle,
      route: computeFastTravelReachabilityMap({
        bundle,
        world,
        coLocatedPartyNpcIds: [],
      }).routesByLocationId.get("loc_h2"),
      coLocatedPartyNpcIds: [],
    });
    expect(npcMeetWarn).toContain("Dockside Meet");
    expect(npcMeetWarn).not.toContain("Already Completed");

    // Payload omits override_location_id and sets isFastTravelPending on fastTravelTargetLocationId
    const payload = buildTurnSubmitPayload(
      {
        userMessage: "I head toward Hallway.",
        fastTravelTargetLocationId: "loc_h2",
        diceMode: "disabled",
      },
      "turn_0",
      "loc_other_pin",
      null
    );
    expect(payload.fast_travel_target_location_id).toBe("loc_h2");
    expect(payload.override_location_id).toBeNull();

    const live = buildInitialLiveStreamState({
      opts: {
        userMessage: "I head toward Hallway.",
        fastTravelTargetLocationId: "loc_h2",
        diceMode: "disabled",
      },
      bundle,
      cleanUserMessage: "I head toward Hallway.",
      effectiveProseGuidance: null,
    });
    expect(live.isFastTravelPending).toBe(true);

    // applyFastTravelHop advances active_leaf_turn_id and active_location incrementally
    const hopTurn = {
      ...bundle.active_branch_turns[0],
      id: "turn_hop1",
      parent_turn_id: "turn_0",
      depth_index: 1,
      actor_id: "__fast_travel__",
      world_snapshot: {
        ...bundle.current_world_snapshot,
        turn_id: "turn_hop1",
        active_location_id: "loc_h1",
      },
    };
    const nextBundle = applyFastTravelHop(bundle, hopTurn, world);
    expect(nextBundle?.campaign.active_leaf_turn_id).toBe("turn_hop1");
    expect(nextBundle?.active_location.id).toBe("loc_h1");
  });

  it("prefers branch-scoped bundle topology over stale base_only world when branches diverge, and falls back when omitted", () => {
    const baseLocations = [
      makeLoc("loc_0", "Entrance"),
      makeLoc("loc_apt", "Staff Apartment 01"),
      makeLoc("loc_removed", "Old Storage"),
    ];
    const baseEdges = [
      makeEdge("e_base_blocked", "loc_0", "loc_apt", {
        is_blocked: true,
        obstacles: ["Locked Door"],
      }),
      makeEdge("e_base_removed", "loc_0", "loc_removed"),
    ];

    const branchContainers: LocationContainer[] = [
      {
        id: "cont_branch",
        world_id: "w1",
        name: "Secret Annex",
        description: "",
        depth: 1,
        environmental_tags: [],
      },
    ];
    const branchLocations = [
      ...baseLocations,
      makeLoc("loc_improv", "Library Archives", "cont_branch"),
    ];
    const branchEdges = [
      makeEdge("e_branch_unlocked", "loc_0", "loc_apt", {
        is_blocked: false,
        obstacles: [],
      }),
      makeEdge("e_branch_improv", "loc_0", "loc_improv"),
    ];

    const { bundle, world } = makeBundleAndWorld({
      locations: baseLocations,
      edges: baseEdges,
      containers: [],
      visitedIds: ["loc_0", "loc_apt", "loc_removed", "loc_improv"],
    });
    bundle.visible_locations = branchLocations;
    bundle.visible_edges = branchEdges;
    bundle.containers = branchContainers;

    const map = computeFastTravelReachabilityMap({
      bundle,
      world,
      coLocatedPartyNpcIds: [],
    });

    // Branch-unblocked replacement edge makes loc_apt reachable (not base "Blocked passage")
    expect(map.routesByLocationId.has("loc_apt")).toBe(true);
    expect(map.disabledReasonByLocationId.get("loc_apt")).toBeUndefined();

    // Base edge removed/superseded on the branch no longer provides a fast-travel route
    expect(map.routesByLocationId.has("loc_removed")).toBe(false);
    expect(map.disabledReasonByLocationId.get("loc_removed")).toBe("No fast-travel route");

    // Branch-improvised container/location/link is reachable with its container un-dimmed
    expect(map.routesByLocationId.get("loc_improv")?.containerBreadcrumb).toBe("Secret Annex");
    expect(map.dimmedContainerIds.has("cont_branch")).toBe(false);

    // Explicit empty visible_edges on a real branch bundle must NOT fall back to base world.edges
    const emptyEdgesBundle = {
      ...bundle,
      visible_edges: [],
    } as unknown as CampaignStateBundle;
    expect(resolveCampaignFastTravelTopology(emptyEdgesBundle, world).edges).toEqual([]);

    // Partial mock fixtures omitting visible_locations / visible_edges / containers fall back to world.*
    const partialBundle = {
      active_location: baseLocations[0],
    } as unknown as CampaignStateBundle;
    expect(resolveCampaignFastTravelTopology(partialBundle, world)).toEqual({
      locations: world.locations,
      containers: world.containers ?? [],
      edges: world.edges,
    });
  });
});
