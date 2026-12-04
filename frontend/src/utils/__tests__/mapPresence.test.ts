import { describe, expect, it } from "vitest";
import {
  USER_PARTY_MEMBER_ID,
  type CampaignStateBundle,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type LocationContainer,
  type LocationEdge,
  type LocationNode,
  type MapExternalFocusRequest,
  type MovementPlan,
  type PartyRecord,
} from "../../types";
import {
  canonicalLocationPairKey,
  computeFullMapTransitBadgePoint,
  computeMinimapHoverHighlight,
  computeMinimapTransitBadgePoint,
  computeVisibleMapPresence,
  projectFullMapPresence,
  resolveActiveCampaignCharacterStates,
  resolveCharacterMapVisibility,
} from "../mapPresence";
import { resolveExternalFocusAction } from "../../components/map/view/useTopologyViewportAndFocus";

function makeLoc(
  id: string,
  name: string,
  opts: Partial<LocationNode> = {}
): LocationNode {
  return {
    id,
    world_id: "w1",
    container_id: null,
    name,
    summary: name,
    description: name,
    environmental_tags: [],
    is_starting_location: false,
    is_visited: false,
    lore_nodes: [],
    ui_x: 0,
    ui_y: 0,
    ...opts,
  };
}

function makeEdge(
  id: string,
  fromId: string,
  toId: string,
  opts: Partial<LocationEdge> = {}
): LocationEdge {
  return {
    id,
    world_id: "w1",
    from_location_id: fromId,
    to_location_id: toId,
    direction_label: "forward",
    distance_meters: 100,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
    ...opts,
  };
}

function makeCharRecord(id: string, name: string): CharacterRecord {
  return {
    id,
    name,
    archetype: "Scout",
    role: "npc",
    world_id: "w1",
    core_persona: "",
    moral_code: "",
    quirks_flaws: "",
    appearance_summary: "",
    voice_speech_style: "",
    goals_motivations: "",
    baseline_mood: "neutral",
    care_temperament: "balanced",
    knowledge_scope: "",
    secret_agenda: "",
    creator_notes: "",
    portraits: [],
    gallery: [],
    is_builtin: false,
  } as unknown as CharacterRecord;
}

function makeCharState(
  charId: string,
  locId: string,
  opts: Partial<CharacterStateSnapshot> = {}
): CharacterStateSnapshot {
  return {
    turn_id: "t1",
    character_id: charId,
    current_location_id: locId,
    mood_label: "Calm",
    valence: 0,
    arousal: 0.2,
    active_want: "",
    active_plan: "",
    relationship_notes: {},
    inventory: [],
    ...opts,
  };
}

function makeTransitPlan(waypoints: string[]): MovementPlan {
  return {
    mode: "manual",
    target_location_ids: waypoints,
    loop: false,
    dwell_minutes: 0,
    unit_speed_modifier: 1,
    known_secret_links: [],
    bypass_blocked_links: [],
    status: "moving",
    target_index: 1,
    waypoints,
    leg_elapsed_minutes: 0,
    dwell_remaining_minutes: 0,
    in_transit: true,
  };
}

describe("mapPresence visibility, projection, hover routing, and focus", () => {
  const hub = makeLoc("loc_hub", "Hub", { is_starting_location: true, is_visited: true });
  const plaza = makeLoc("loc_plaza", "Plaza", { is_visited: false, ui_x: 120, ui_y: 0 });
  const alley = makeLoc("loc_alley", "Alley", { is_visited: false, ui_x: 240, ui_y: 0 });
  const secretRoom = makeLoc("loc_secret", "Secret Sanctum", {
    is_visited: false,
    ui_x: 120,
    ui_y: 120,
  });

  const eHubPlaza = makeEdge("e_hp", hub.id, plaza.id);
  const ePlazaAlley = makeEdge("e_pa", plaza.id, alley.id);
  const eHubSecret = makeEdge("e_hs", hub.id, secretRoom.id, { is_secret: true });
  const ePlazaSecret = makeEdge("e_ps", plaza.id, secretRoom.id, { is_secret: true });

  const charRecords: Record<string, CharacterRecord> = {
    npc_solo: makeCharRecord("npc_solo", "Vex"),
    npc_unvisited: makeCharRecord("npc_unvisited", "Nora"),
    npc_secret: makeCharRecord("npc_secret", "Shade"),
    npc_transit: makeCharRecord("npc_transit", "Courier"),
    npc_secret_transit: makeCharRecord("npc_secret_transit", "Smuggler"),
    npc_party_a: makeCharRecord("npc_party_a", "Kael"),
    npc_party_b: makeCharRecord("npc_party_b", "Mira"),
  };

  it("masks secret rooms & secret transit legs in Player Mode while showing unvisited reachable NPCs and excluding in-transit/player persona", () => {
    const parties: PartyRecord[] = [
      {
        id: "party_player",
        name: "Player Party",
        leader_id: USER_PARTY_MEMBER_ID,
        location_id: hub.id,
        member_ids: [USER_PARTY_MEMBER_ID],
      },
      {
        id: "party_npc",
        name: "Ash Wardens",
        leader_id: "npc_party_a",
        location_id: plaza.id,
        member_ids: ["npc_party_a", "npc_party_b"],
        movement_plan: makeTransitPlan([plaza.id, alley.id]),
      },
    ];

    const characterStates: Record<string, CharacterStateSnapshot> = {
      [USER_PARTY_MEMBER_ID]: makeCharState(USER_PARTY_MEMBER_ID, hub.id),
      npc_solo: makeCharState("npc_solo", hub.id),
      npc_unvisited: makeCharState("npc_unvisited", plaza.id),
      npc_secret: makeCharState("npc_secret", secretRoom.id),
      npc_transit: makeCharState("npc_transit", hub.id, {
        movement_plan: makeTransitPlan([hub.id, plaza.id]),
      }),
      npc_secret_transit: makeCharState("npc_secret_transit", hub.id, {
        movement_plan: makeTransitPlan([hub.id, secretRoom.id]),
      }),
      npc_party_a: makeCharState("npc_party_a", plaza.id),
      npc_party_b: makeCharState("npc_party_b", plaza.id),
    };

    const playerPresence = computeVisibleMapPresence({
      locations: [hub, plaza, alley, secretRoom],
      edges: [eHubPlaza, ePlazaAlley, eHubSecret, ePlazaSecret],
      parties,
      characterStates,
      characterRecords: charRecords,
      activeLocationId: hub.id,
      unlockLore: false,
      revealedEdgeIds: [],
      visitedLocationIds: [hub.id],
    });

    // Player persona and in_transit NPCs excluded from stationary locations; unvisited reachable plaza IS included; secret room masked.
    expect(playerPresence.stationaryByLocationId[hub.id]?.map((i) => i.id)).toEqual(["npc_solo"]);
    expect(playerPresence.stationaryByLocationId[plaza.id]?.map((i) => i.id)).toEqual([
      "npc_unvisited",
    ]);
    expect(playerPresence.stationaryByLocationId[secretRoom.id]).toBeUndefined();
    expect(playerPresence.hiddenCharacterIds.has("npc_secret")).toBe(true);
    expect(playerPresence.hiddenCharacterIds.has("npc_secret_transit")).toBe(true);

    // Visible transit buckets include visible hub<->plaza & plaza<->alley, omit hub<->secret
    expect(
      playerPresence.transitBucketsByPairKey[canonicalLocationPairKey(hub.id, plaza.id)]
        ?.occupantCount
    ).toBe(1);
    expect(
      playerPresence.transitBucketsByPairKey[canonicalLocationPairKey(hub.id, plaza.id)]?.isGroup
    ).toBe(false);
    expect(
      playerPresence.transitBucketsByPairKey[canonicalLocationPairKey(plaza.id, alley.id)]
        ?.occupantCount
    ).toBe(2);
    expect(
      playerPresence.transitBucketsByPairKey[canonicalLocationPairKey(plaza.id, alley.id)]?.isGroup
    ).toBe(true);
    expect(
      playerPresence.transitBucketsByPairKey[canonicalLocationPairKey(hub.id, secretRoom.id)]
    ).toBeUndefined();

    // GM Mode reveals secret room NPC & secret transit leg
    const gmPresence = computeVisibleMapPresence({
      locations: [hub, plaza, alley, secretRoom],
      edges: [eHubPlaza, ePlazaAlley, eHubSecret, ePlazaSecret],
      parties,
      characterStates,
      characterRecords: charRecords,
      activeLocationId: hub.id,
      unlockLore: true,
    });
    expect(gmPresence.stationaryByLocationId[secretRoom.id]?.map((i) => i.id)).toEqual([
      "npc_secret",
    ]);
    expect(
      gmPresence.transitBucketsByPairKey[canonicalLocationPairKey(hub.id, secretRoom.id)]
        ?.occupantCount
    ).toBe(1);
    expect(gmPresence.hiddenCharacterIds.size).toBe(0);
  });

  it("projects supernode rollups (stationary + intra-container transit), ghost portals, and collapsed endpoints", () => {
    const contA: LocationContainer = {
      id: "cont_a",
      world_id: "w1",
      parent_container_id: null,
      depth: 1,
      name: "Citadel",
      description: "",
      environmental_tags: [],
    };
    const room1 = makeLoc("r1", "Gatehouse", { container_id: contA.id, is_starting_location: true, is_visited: true });
    const room2 = makeLoc("r2", "Atrium", { container_id: contA.id, is_visited: true });
    const extRoad = makeLoc("ext_road", "Outer Road", { container_id: null, is_visited: true });

    const edgeIn = makeEdge("e_in", room1.id, room2.id);
    const edgeOut = makeEdge("e_out", room1.id, extRoad.id);

    const presence = computeVisibleMapPresence({
      locations: [room1, room2, extRoad],
      edges: [edgeIn, edgeOut],
      parties: [],
      characterStates: {
        npc_solo: makeCharState("npc_solo", room1.id),
        npc_unvisited: makeCharState("npc_unvisited", extRoad.id),
        npc_transit: makeCharState("npc_transit", room1.id, {
          movement_plan: makeTransitPlan([room1.id, room2.id]),
        }),
        npc_secret: makeCharState("npc_secret", room1.id, {
          movement_plan: makeTransitPlan([room1.id, extRoad.id]),
        }),
      },
      characterRecords: charRecords,
      activeLocationId: extRoad.id,
      unlockLore: false,
    });

    const projected = projectFullMapPresence(presence, {
      visibleLocationIds: new Set([extRoad.id]),
      ghostLocationIds: new Set([room1.id]),
      supernodes: [{ containerId: contA.id, descendantLocationIds: [room1.id, room2.id] }],
      locationVisibleNodeId: {
        [room1.id]: contA.id,
        [room2.id]: contA.id,
        [extRoad.id]: extRoad.id,
      },
      locationNameById: new Map([
        [room1.id, room1.name],
        [room2.id, room2.name],
        [extRoad.id, extRoad.name],
      ]),
    });

    expect(projected.locationOccupantsById[extRoad.id]?.map((i) => i.id)).toEqual([
      "npc_unvisited",
    ]);
    expect(projected.ghostOccupantsById[room1.id]?.map((i) => i.id)).toEqual(["npc_solo"]);
    // Supernode rolls up stationary room1 (npc_solo) AND intra-container transit r1->r2 (npc_transit)
    expect(projected.supernodeOccupantsById[contA.id]?.map((i) => `${i.id}:${i.inTransit}`)).toEqual(
      ["npc_solo:false", "npc_transit:true"]
    );
    // Intra-container leg collapsed to same node (contA|contA) -> not emitted as link bucket
    expect(
      projected.projectedTransitBucketsByPairKey[canonicalLocationPairKey(contA.id, contA.id)]
    ).toBeUndefined();
    // Cross-boundary leg r1->extRoad projected to contA|extRoad
    expect(
      projected.projectedTransitBucketsByPairKey[canonicalLocationPairKey(contA.id, extRoad.id)]
        ?.occupantCount
    ).toBe(1);
  });

  it("computes minimap hover highlights (node, bidirectional 1-hop ray, unblocked vs blocked route-to BFS, hidden=null)", () => {
    const blockedShortcut = makeEdge("e_blk", hub.id, alley.id, { is_blocked: true });
    const farVault = makeLoc("loc_far", "Far Vault", { is_visited: true });
    const edgeFarViaBlocked = makeEdge("e_far_blk", alley.id, farVault.id);
    const edgeHubBranchB = makeEdge("e_hb", hub.id, makeLoc("loc_b", "Gate").id);
    const gate = makeLoc("loc_b", "Gate");
    const edgeGateAlley = makeEdge("e_ga", gate.id, alley.id);

    const ePlazaHub = makeEdge("e_ph", plaza.id, hub.id);

    const presence = computeVisibleMapPresence({
      locations: [hub, plaza, gate, alley, secretRoom, farVault],
      edges: [eHubPlaza, ePlazaHub, ePlazaAlley, blockedShortcut, edgeHubBranchB, edgeGateAlley, edgeFarViaBlocked, eHubSecret],
      parties: [],
      characterStates: {
        npc_solo: makeCharState("npc_solo", plaza.id),
        npc_transit: makeCharState("npc_transit", plaza.id, {
          movement_plan: makeTransitPlan([plaza.id, hub.id]),
        }),
        npc_unvisited: makeCharState("npc_unvisited", alley.id),
        npc_secret: makeCharState("npc_secret", secretRoom.id),
      },
      characterRecords: charRecords,
      activeLocationId: hub.id,
      unlockLore: false,
    });

    // 1-hop neighbor node highlight
    expect(
      computeMinimapHoverHighlight({
        hoveredCharacterId: "npc_solo",
        activeLocationId: hub.id,
        neighborIds: [plaza.id, gate.id, alley.id],
        presence,
      })
    ).toEqual({ kind: "node", locationId: plaza.id });

    // Reverse 1-hop transit ray (plaza -> hub maps to hub<->plaza ray on minimap)
    expect(
      computeMinimapHoverHighlight({
        hoveredCharacterId: "npc_transit",
        activeLocationId: hub.id,
        neighborIds: [plaza.id, gate.id, alley.id],
        presence,
      })
    ).toEqual({ kind: "transit-ray", neighborId: plaza.id });

    // 2+-hop BFS prefers unblocked route through plaza -> alley rather than blocked hub->alley when neighborIds=[plaza]
    expect(
      computeMinimapHoverHighlight({
        hoveredCharacterId: "npc_unvisited",
        activeLocationId: hub.id,
        neighborIds: [plaza.id],
        presence,
      })
    ).toEqual({ kind: "route-to", firstHopNeighborId: plaza.id, hopCount: 2 });

    // Hidden character yields null
    expect(
      computeMinimapHoverHighlight({
        hoveredCharacterId: "npc_secret",
        activeLocationId: hub.id,
        neighborIds: [plaza.id],
        presence,
      })
    ).toBeNull();

    // Blocked fallback when only path traverses a blocked link
    const blockedOnlyPresence = computeVisibleMapPresence({
      locations: [hub, alley, farVault],
      edges: [blockedShortcut, edgeFarViaBlocked],
      parties: [],
      characterStates: {
        npc_unvisited: makeCharState("npc_unvisited", farVault.id),
      },
      characterRecords: charRecords,
      activeLocationId: hub.id,
      unlockLore: false,
    });
    expect(
      computeMinimapHoverHighlight({
        hoveredCharacterId: "npc_unvisited",
        activeLocationId: hub.id,
        neighborIds: [alley.id],
        presence: blockedOnlyPresence,
      })
    ).toEqual({ kind: "route-to", firstHopNeighborId: alley.id, hopCount: 2 });
  });

  it("clamps minimap transit badge coordinates to SVG bounds and offsets full-map transit badges perpendicular to link", () => {
    const edgePt = computeMinimapTransitBadgePoint(
      { x: 165, y: 118 },
      { x: 165, y: -50 },
      "N"
    );
    expect(edgePt.x).toBeGreaterThanOrEqual(10);
    expect(edgePt.x).toBeLessThanOrEqual(320);
    expect(edgePt.y).toBeGreaterThanOrEqual(10);
    expect(edgePt.y).toBeLessThanOrEqual(226);

    const badgeWithoutLabel = computeFullMapTransitBadgePoint(0, 0, 200, 0, 100, 0, false);
    const badgeWithLabel = computeFullMapTransitBadgePoint(0, 0, 200, 0, 100, 0, true);
    expect(badgeWithoutLabel.x).toBe(100);
    expect(Math.abs(badgeWithoutLabel.y)).toBeGreaterThan(0);
    expect(Math.abs(badgeWithLabel.y)).toBeGreaterThan(Math.abs(badgeWithoutLabel.y));
  });

  it("resolves external focus actions for location, container, and all 3 transit projection cases", () => {
    const cont: LocationContainer = {
      id: "cont_citadel",
      world_id: "w1",
      parent_container_id: null,
      depth: 1,
      name: "Citadel",
      description: "",
      environmental_tags: [],
      ui_x: 300,
      ui_y: 120,
    };
    const rootA = makeLoc("root_a", "Gate", { ui_x: 0, ui_y: 0 });
    const rootB = makeLoc("root_b", "Market", { ui_x: 200, ui_y: 0 });
    const childC = makeLoc("child_c", "Inner Keep", {
      container_id: cont.id,
      ui_x: 40,
      ui_y: 60,
    });
    const edgeRoot = makeEdge("e_ab", rootA.id, rootB.id);
    const edgeCross = makeEdge("e_ac", rootA.id, childC.id);

    const locationMap = new Map([
      [rootA.id, rootA],
      [rootB.id, rootB],
      [childC.id, childC],
    ]);
    const containerMap = new Map([[cont.id, cont]]);

    const locAction = resolveExternalFocusAction(
      {
        kind: "location",
        id: childC.id,
        highlightCharacterId: "npc_1",
        nonce: 1,
      },
      {
        locationMap,
        containerMap,
        workingEdges: [edgeRoot, edgeCross],
        currentContainerId: null,
        fullMapCoords: {},
        ghostCoords: {},
      }
    );
    expect(locAction?.targetContainerId).toBe(cont.id);
    expect(locAction?.selectedLocId).toBe(childC.id);
    expect(locAction?.highlight).toEqual({
      kind: "location",
      id: childC.id,
      characterId: "npc_1",
    });

    const contAction = resolveExternalFocusAction(
      { kind: "container", id: cont.id, nonce: 2 },
      {
        locationMap,
        containerMap,
        workingEdges: [edgeRoot, edgeCross],
        currentContainerId: null,
        fullMapCoords: {},
        ghostCoords: {},
      }
    );
    expect(contAction?.selectedContainerId).toBe(cont.id);
    expect(contAction?.immediatePan).toEqual({ x: -300, y: -120 });

    // Case 1: sibling transit at root
    const siblingTransitReq: MapExternalFocusRequest = {
      kind: "transit",
      fromLocationId: rootA.id,
      toLocationId: rootB.id,
      edgeId: edgeRoot.id,
      highlightCharacterId: "npc_t1",
      nonce: 3,
    };
    const siblingAction = resolveExternalFocusAction(siblingTransitReq, {
      locationMap,
      containerMap,
      workingEdges: [edgeRoot, edgeCross],
      currentContainerId: null,
      fullMapCoords: {
        [rootA.id]: { x: 0, y: 0 },
        [rootB.id]: { x: 200, y: 0 },
      },
      ghostCoords: {},
    });
    expect(siblingAction?.selectedLocId).toBeNull();
    expect(siblingAction?.selectedEdgeState).toEqual({ kind: "pair", edgeId: edgeRoot.id });
    expect(siblingAction?.immediatePan).toEqual({ x: -100, y: 0 });
    expect(siblingAction?.highlight).toEqual({
      kind: "transit",
      pairKey: canonicalLocationPairKey(rootA.id, rootB.id),
      characterId: "npc_t1",
    });

    // Case 2: transit from root node into child container supernode
    const toSupernodeAction = resolveExternalFocusAction(
      {
        kind: "transit",
        fromLocationId: rootA.id,
        toLocationId: childC.id,
        edgeId: edgeCross.id,
        highlightCharacterId: "npc_t2",
        nonce: 4,
      },
      {
        locationMap,
        containerMap,
        workingEdges: [edgeRoot, edgeCross],
        currentContainerId: null,
        fullMapCoords: {
          [rootA.id]: { x: 0, y: 0 },
          [cont.id]: { x: 300, y: 120 },
        },
        ghostCoords: {},
      }
    );
    expect(toSupernodeAction?.targetContainerId).toBeNull();
    expect(toSupernodeAction?.highlight).toEqual({
      kind: "transit",
      pairKey: canonicalLocationPairKey(rootA.id, cont.id),
      characterId: "npc_t2",
    });

    // Case 3: transit originating inside container toward exterior ghost node
    const fromInsideAction = resolveExternalFocusAction(
      {
        kind: "transit",
        fromLocationId: childC.id,
        toLocationId: rootA.id,
        edgeId: edgeCross.id,
        highlightCharacterId: "npc_t3",
        nonce: 5,
      },
      {
        locationMap,
        containerMap,
        workingEdges: [edgeRoot, edgeCross],
        currentContainerId: cont.id,
        fullMapCoords: { [childC.id]: { x: 40, y: 60 } },
        ghostCoords: { [rootA.id]: { x: -120, y: 60 } },
      }
    );
    expect(fromInsideAction?.targetContainerId).toBe(cont.id);
    expect(fromInsideAction?.immediatePan).toEqual({ x: 40, y: -60 });
    expect(fromInsideAction?.highlight).toEqual({
      kind: "transit",
      pairKey: canonicalLocationPairKey(childC.id, rootA.id),
      characterId: "npc_t3",
    });
  });

  it("masks secret-shortcut transit between two reachable rooms and keeps stationary-party NPCs consistent", () => {
    const locA = makeLoc("loc_a", "Square", { is_starting_location: true, is_visited: true });
    const locC = makeLoc("loc_c", "Bridge", { is_visited: true });
    const locB = makeLoc("loc_b", "Harbor", { is_visited: true });
    const eAC = makeEdge("e_ac", locA.id, locC.id);
    const eCB = makeEdge("e_cb", locC.id, locB.id);
    const secretShortcutAB = makeEdge("e_ab_secret", locA.id, locB.id, {
      is_secret: true,
    });

    const stationaryParty: PartyRecord = {
      id: "party_stat",
      name: "Harbor Crew",
      leader_id: "npc_solo",
      location_id: locA.id,
      member_ids: ["npc_solo", "npc_party_a"],
      movement_plan: null,
    };

    const secretTransitParty: PartyRecord = {
      id: "party_secret_transit",
      name: "Night Runners",
      leader_id: "npc_party_b",
      location_id: locA.id,
      member_ids: ["npc_party_b"],
      movement_plan: makeTransitPlan([locA.id, locB.id]),
    };

    const states: Record<string, CharacterStateSnapshot> = {
      // Both locA & locB are reachable via locC, yet direct leg [locA, locB] only has an unrevealed secret edge
      npc_transit: makeCharState("npc_transit", locA.id, {
        movement_plan: makeTransitPlan([locA.id, locB.id]),
      }),
      // Stationary NPC party member with stale solo movement_plan obeys party plan (stationary at locA)
      npc_solo: makeCharState("npc_solo", locA.id, {
        movement_plan: makeTransitPlan([locA.id, locB.id]),
      }),
      npc_party_a: makeCharState("npc_party_a", locA.id),
      npc_party_b: makeCharState("npc_party_b", locA.id),
    };

    const partiesList = [stationaryParty, secretTransitParty];
    const presence = computeVisibleMapPresence({
      locations: [locA, locC, locB],
      edges: [eAC, eCB, secretShortcutAB],
      parties: partiesList,
      characterStates: states,
      characterRecords: charRecords,
      activeLocationId: locA.id,
      unlockLore: false,
      revealedEdgeIds: [],
    });

    expect(presence.hiddenCharacterIds.has("npc_transit")).toBe(true);
    expect(presence.hiddenCharacterIds.has("npc_party_b")).toBe(true);
    expect(presence.hiddenCharacterIds.has("npc_solo")).toBe(false);
    expect(presence.visibleStationaryLocationByCharId.npc_solo).toBe(locA.id);
    expect(Object.keys(presence.transitBucketsByPairKey)).toHaveLength(0);

    const locNames = new Map([
      [locA.id, locA.name],
      [locC.id, locC.name],
      [locB.id, locB.name],
    ]);
    for (const cid of ["npc_transit", "npc_party_b"]) {
      const vis = resolveCharacterMapVisibility({
        characterId: cid,
        currentLocationId: locA.id,
        parties: partiesList,
        characterStates: states,
        presence,
        locationNameById: locNames,
      });
      expect(vis).toEqual({
        isVisibleOnMap: false,
        isInTransit: true,
        safeElsewhereLocationName: undefined,
        mapFocusTarget: null,
      });
    }
  });

  it("filters stale non-participant character_states while keeping primary character fallback", () => {
    const bundle = {
      campaign: {
        id: "camp_filter",
        name: "Filter Test",
        world_id: "w1",
        character_id: "npc_primary",
        participant_character_ids: ["npc_primary", "npc_solo"],
        active_leaf_turn_id: "t1",
        created_at: "2026-01-01T00:00:00Z",
      },
      active_branch_turns: [],
      all_turn_nodes: [],
      current_world_snapshot: {
        turn_id: "t1",
        world_timestamp: "Day 1",
        campaign_elapsed_minutes: 0,
        active_location_id: hub.id,
        scene_flags: [],
      },
      current_character_state: makeCharState("npc_primary", hub.id),
      character_states: {
        npc_solo: makeCharState("npc_solo", plaza.id),
        stale_removed: makeCharState("stale_removed", plaza.id),
      },
      active_location: hub,
      neighbor_locations: [],
      visible_locations: [hub, plaza],
      visible_edges: [eHubPlaza],
      episodic_chunks: [],
    } as CampaignStateBundle;

    const filtered = resolveActiveCampaignCharacterStates(bundle, "npc_primary");
    expect(Object.keys(filtered).sort()).toEqual(["npc_primary", "npc_solo"]);
    expect(filtered.stale_removed).toBeUndefined();
  });
});
