import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  LocationEdge,
  LocationNode,
  NeighborLocationView,
  WorldRecord,
} from "../../types";
import {
  buildQuickExitTurnPayload,
  buildTravelToTurnPayload,
  saveFastMoveExitsPreference,
  subscribeFastMoveExitsPreference,
} from "../fastTravelHelpers";
import {
  computeFastTravelReachabilityMap,
  resolveOriginFastTravelBlockReason,
} from "../fastTravelRouting";
import {
  computeRelaxedRouteFirstHop,
  resolveMapMoveAction,
} from "../mapMovementResolver";
import { dispatchResolvedMapMove } from "../../components/inspector/useInspectorMapMovement";
import { formatQuickExitMessage } from "../partyHelpers";

function makeLoc(id: string, name: string, is_visited = true): LocationNode {
  return {
    id,
    world_id: "w1",
    name,
    summary: name,
    description: name,
    environmental_tags: [],
    is_starting_location: id === "loc_0",
    container_id: null,
    is_visited,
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

function makeNeighbor(
  edge: LocationEdge,
  dest: LocationNode,
  compass_direction: NeighborLocationView["compass_direction"] = "E"
): NeighborLocationView {
  return {
    edge_id: edge.id,
    direction_label: edge.direction_label,
    compass_direction,
    distance_meters: edge.distance_meters ?? 140,
    speed_modifier: edge.speed_modifier ?? 1,
    travel_mode: edge.travel_mode ?? null,
    is_blocked: Boolean(edge.is_blocked),
    is_secret: Boolean(edge.is_secret),
    obstacles: edge.obstacles ?? [],
    destination: dest,
  };
}

function makeFixture(opts: {
  locations: LocationNode[];
  edges: LocationEdge[];
  neighbors: NeighborLocationView[];
  visitedIds?: string[];
  revealedEdgeIds?: string[];
  edgeBlockOverrides?: Record<string, boolean>;
  unlockLore?: boolean;
  presentIds?: string[];
  playerItems?: { id: string; name: string; unlocks_links?: { from_location_id: string; to_location_id: string; bidirectional?: boolean }[] }[];
}) {
  const visitedIds = opts.visitedIds ?? opts.locations.filter((l) => l.is_visited !== false).map((l) => l.id);
  const visitedSet = new Set(visitedIds);
  const locs = opts.locations.map((l) => ({ ...l, is_visited: visitedSet.has(l.id) }));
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
    locations: locs,
    containers: [],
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
      world_settings: { unlock_lore: Boolean(opts.unlockLore) },
      persona_snapshot: {
        id: "pers_1",
        name: "Player",
        equipped: opts.playerItems ?? [],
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
          active_location_id: locs[0].id,
          scene_flags: [],
          visited_location_ids: visitedIds,
          revealed_edge_ids: opts.revealedEdgeIds ?? [],
          edge_block_overrides: opts.edgeBlockOverrides ?? {},
          parties: [],
        },
        character_states: {},
        created_at: "2026-06-15T10:00:00Z",
      },
    ],
    all_turn_nodes: [],
    character_states: {},
    character_records: {
      char_npc: { id: "char_npc", name: "Julian", character_scope: "library" },
    },
    present_character_ids: opts.presentIds ?? [],
    active_location: locs[0],
    neighbor_locations: opts.neighbors,
    visible_locations: locs,
    visible_edges: opts.edges,
    containers: [],
    current_world_snapshot: {
      turn_id: "turn_0",
      world_timestamp: "2026-06-15 10:00",
      active_location_id: locs[0].id,
      scene_flags: [],
      visited_location_ids: visitedIds,
      revealed_edge_ids: opts.revealedEdgeIds ?? [],
      edge_block_overrides: opts.edgeBlockOverrides ?? {},
      parties: [],
    },
    current_persona_turn_state: {
      turn_id: "turn_0",
      equipped: opts.playerItems ?? [],
      inventory: [],
      physical_stance: "standing",
      physical_context: "",
      player_bypass_blocked_links: [],
    },
  } as unknown as CampaignStateBundle;

  return { bundle, world };
}

describe("mapMovementResolver & shared payload helpers", () => {
  it("resolves 1-hop Fast Move vs narrated vs effective-blocked vs key-unlocked exits and preserves raw diceMode", () => {
    const loc0 = makeLoc("loc_0", "Atrium", true);
    const locOpen = makeLoc("loc_1", "Lounge", true);
    const locBlocked = makeLoc("loc_2", "Vault", true);
    const eOpen = makeEdge("e_0_1", "loc_0", "loc_1", { direction_label: "glass arch" });
    const eBlocked = makeEdge("e_0_2", "loc_0", "loc_2", {
      direction_label: "steel bulkhead",
      is_blocked: true,
      obstacles: ["jammed lock"],
    });
    const nbOpen = makeNeighbor(eOpen, locOpen, "E");
    const nbBlocked = makeNeighbor(eBlocked, locBlocked, "N");

    const { bundle, world } = makeFixture({
      locations: [loc0, locOpen, locBlocked],
      edges: [eOpen, eBlocked],
      neighbors: [nbOpen, nbBlocked],
    });
    const reachability = computeFastTravelReachabilityMap({
      bundle,
      world,
      coLocatedPartyNpcIds: [],
    });

    const openFast = resolveMapMoveAction({
      bundle,
      world,
      targetLocationId: "loc_1",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability,
    });
    expect(openFast?.kind).toBe("adjacent");
    expect(openFast?.icon).toBe("zap");
    expect(openFast?.canFastMove).toBe(true);
    expect(openFast?.label).toBe("Go Here");

    const openNarrated = resolveMapMoveAction({
      bundle,
      world,
      targetLocationId: "loc_1",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: false,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability,
    });
    expect(openNarrated?.icon).toBe("move");
    expect(openNarrated?.canFastMove).toBe(false);

    const blockedAction = resolveMapMoveAction({
      bundle,
      world,
      targetLocationId: "loc_2",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability,
    });
    expect(blockedAction?.kind).toBe("adjacent");
    expect(blockedAction?.canExecute).toBe(true);
    expect(blockedAction?.icon).toBe("lock");
    expect(blockedAction?.isBlockedCue).toBe(true);

    // Key item removes Lock UI cue and enables Fast Move, while buildQuickExitTurnPayload keeps raw diceMode="auto"
    const keyed = makeFixture({
      locations: [loc0, locOpen, locBlocked],
      edges: [eOpen, eBlocked],
      neighbors: [nbOpen, nbBlocked],
      playerItems: [
        {
          id: "key_1",
          name: "Vault Keycard",
          unlocks_links: [{ from_location_id: "loc_0", to_location_id: "loc_2", bidirectional: true }],
        },
      ],
    });
    const keyedAction = resolveMapMoveAction({
      bundle: keyed.bundle,
      world: keyed.world,
      targetLocationId: "loc_2",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability: null,
    });
    expect(keyedAction?.isBlockedCue).toBe(false);
    expect(keyedAction?.icon).toBe("zap");
    expect(keyedAction?.canFastMove).toBe(true);

    const payload = buildQuickExitTurnPayload({
      nb: nbBlocked,
      hasCoLocatedParty: false,
      canFastTravel: true,
    });
    expect(payload.diceMode).toBe("auto");
    expect(payload.fastTravelEdgeId).toBe("e_0_2");
  });

  it("enforces GM secret-only disabling, multi-edge revealed precedence, Player anti-radar, and isEditingTurn", () => {
    const loc0 = makeLoc("loc_0", "Hall");
    const locSec = makeLoc("loc_sec", "Hidden Study");
    const locDual = makeLoc("loc_dual", "Cellar");
    const eSec = makeEdge("e_sec", "loc_0", "loc_sec", { is_secret: true, is_blocked: true });
    const eDualSecret = makeEdge("e_dual_sec", "loc_0", "loc_dual", { is_secret: true });
    const eDualOpen = makeEdge("e_dual_open", "loc_0", "loc_dual", {
      is_secret: false,
      direction_label: "stone stairs",
    });

    const gm = makeFixture({
      locations: [loc0, locSec, locDual],
      edges: [eSec, eDualSecret, eDualOpen],
      neighbors: [
        makeNeighbor(eSec, locSec, "N"),
        makeNeighbor(eDualSecret, locDual, "S"),
        makeNeighbor(eDualOpen, locDual, "S"),
      ],
      unlockLore: true,
    });

    const gmSecretOnly = resolveMapMoveAction({
      bundle: gm.bundle,
      world: gm.world,
      targetLocationId: "loc_sec",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability: null,
    });
    expect(gmSecretOnly?.kind).toBe("disabled");
    expect(gmSecretOnly?.canExecute).toBe(false);
    expect(gmSecretOnly?.isUndiscoveredSecret).toBe(true);
    expect(gmSecretOnly?.tooltip).toBe("Undiscovered secret passage");

    // Even when secret edge comes first in neighbor_locations, revealed open edge wins
    const gmDual = resolveMapMoveAction({
      bundle: gm.bundle,
      world: gm.world,
      targetLocationId: "loc_dual",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability: null,
    });
    expect(gmDual?.kind).toBe("adjacent");
    expect(gmDual?.canExecute).toBe(true);
    expect(gmDual?.neighbor?.edge_id).toBe("e_dual_open");

    // Player Mode never leaks "Undiscovered secret passage"
    const player = makeFixture({
      locations: [loc0, locSec],
      edges: [eSec],
      neighbors: [makeNeighbor(eSec, locSec, "N")],
      unlockLore: false,
    });
    const playerDisabled = resolveMapMoveAction({
      bundle: player.bundle,
      world: player.world,
      targetLocationId: "loc_sec",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability: null,
    });
    expect(playerDisabled?.kind).toBe("disabled");
    expect(playerDisabled?.isUndiscoveredSecret).toBeFalsy();
    expect(playerDisabled?.tooltip).toBe("No known route");

    // Editing turn disables primary movement
    const editingBlocked = resolveMapMoveAction({
      bundle: gm.bundle,
      world: gm.world,
      targetLocationId: "loc_dual",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: true,
      travelUnavailableReason: "Unavailable while editing",
      reachability: null,
    });
    expect(editingBlocked?.canExecute).toBe(false);
    expect(editingBlocked?.tooltip).toBe("Unavailable while editing");

    // GM Mode: unrevealed 1-hop secret shortcut A -> B falls through to 2-hop revealed corridor A -> C -> B
    const locA = makeLoc("loc_a", "Hall A", true);
    const locB = makeLoc("loc_b", "Vault B", true);
    const locC = makeLoc("loc_c", "Corridor C", true);
    const eAbSecret = makeEdge("e_ab_sec", "loc_a", "loc_b", { is_secret: true });
    const eAc = makeEdge("e_ac", "loc_a", "loc_c", { direction_label: "east hall" });
    const eCb = makeEdge("e_cb", "loc_c", "loc_b", { direction_label: "vault corridor" });
    const altCorridor = makeFixture({
      locations: [locA, locB, locC],
      edges: [eAbSecret, eAc, eCb],
      neighbors: [
        makeNeighbor(eAbSecret, locB, "N"),
        makeNeighbor(eAc, locC, "E"),
      ],
      visitedIds: ["loc_a", "loc_b", "loc_c"],
      unlockLore: true,
    });
    const altReachability = computeFastTravelReachabilityMap({
      bundle: altCorridor.bundle,
      world: altCorridor.world,
      coLocatedPartyNpcIds: [],
    });
    const altResolved = resolveMapMoveAction({
      bundle: altCorridor.bundle,
      world: altCorridor.world,
      targetLocationId: "loc_b",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability: altReachability,
    });
    expect(altResolved?.kind).toBe("distant_fast_travel");
    expect(altResolved?.canExecute).toBe(true);
    expect(altResolved?.label).toBe("Travel Here");
  });

  it("runs distant Fast Travel even when Fast Move is OFF and falls back to Head Toward (via Next Hop) with relaxed visited pathing", () => {
    const loc0 = makeLoc("loc_0", "Plaza", true);
    const loc1 = makeLoc("loc_1", "Bridge", true);
    const loc2 = makeLoc("loc_2", "Market", true);
    const loc3 = makeLoc("loc_3", "Docks", false); // unvisited distant
    const locBlocked = makeLoc("loc_4", "Bunker", false);
    const locSecret = makeLoc("loc_5", "Sanctum", false);

    const e01 = makeEdge("e01", "loc_0", "loc_1", { direction_label: "north span", distance_meters: 70 });
    const e12 = makeEdge("e12", "loc_1", "loc_2", { direction_label: "market ramp", distance_meters: 70 });
    const e23 = makeEdge("e23", "loc_2", "loc_3", { direction_label: "harbor gate", distance_meters: 70 });
    const e24 = makeEdge("e24", "loc_2", "loc_4", { direction_label: "blast door", is_blocked: true });
    const e25 = makeEdge("e25", "loc_2", "loc_5", { direction_label: "hidden panel", is_secret: true });

    const { bundle, world } = makeFixture({
      locations: [loc0, loc1, loc2, loc3, locBlocked, locSecret],
      edges: [e01, e12, e23, e24, e25],
      neighbors: [makeNeighbor(e01, loc1, "N")],
      visitedIds: ["loc_0", "loc_1", "loc_2"],
      unlockLore: true,
    });
    const reachability = computeFastTravelReachabilityMap({
      bundle,
      world,
      coLocatedPartyNpcIds: [],
    });

    // Distant visited target -> Travel Here even when fastMoveEnabled=false
    const distantTravel = resolveMapMoveAction({
      bundle,
      world,
      targetLocationId: "loc_2",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: false,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability,
    });
    expect(distantTravel?.kind).toBe("distant_fast_travel");
    expect(distantTravel?.canExecute).toBe(true);
    expect(distantTravel?.label).toBe("Travel Here");
    expect(distantTravel?.etaLabel).toContain("2 hops");

    const travelPayload = buildTravelToTurnPayload({
      targetLocationId: "loc_2",
      destinationName: "Market",
      hasCoLocatedParty: true,
    });
    expect(travelPayload).toEqual({
      userMessage: "We head toward Market.",
      fastTravelTargetLocationId: "loc_2",
      diceMode: "disabled",
    });

    // Unvisited distant target -> relaxed Dijkstra picks 1st hop Bridge with Fast Move ON
    const fallbackStep = resolveMapMoveAction({
      bundle,
      world,
      targetLocationId: "loc_3",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability,
    });
    expect(fallbackStep?.kind).toBe("distant_step");
    expect(fallbackStep?.canExecute).toBe(true);
    expect(fallbackStep?.label).toBe("Head Toward (via Bridge)");
    expect(fallbackStep?.neighbor?.edge_id).toBe("e01");
    expect(fallbackStep?.towardDestinationName).toBe("Docks");
    expect(fallbackStep?.canFastMove).toBe(true);

    // Occupied origin blocks multi-hop Fast Travel for visited loc_2 -> falls back to Head Toward (via Bridge)
    const occupied = makeFixture({
      locations: [loc0, loc1, loc2, loc3],
      edges: [e01, e12, e23],
      neighbors: [makeNeighbor(e01, loc1, "N")],
      visitedIds: ["loc_0", "loc_1", "loc_2"],
      presentIds: ["char_npc"],
    });
    const occupiedReason = resolveOriginFastTravelBlockReason({
      bundle: occupied.bundle,
      world: occupied.world,
      coLocatedPartyNpcIds: [],
      isEditingTurn: false,
    });
    expect(occupiedReason).toBeTruthy();
    const occupiedStep = resolveMapMoveAction({
      bundle: occupied.bundle,
      world: occupied.world,
      targetLocationId: "loc_2",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: false,
      travelUnavailableReason: occupiedReason,
      reachability,
    });
    expect(occupiedStep?.kind).toBe("distant_step");
    expect(occupiedStep?.label).toBe("Head Toward (via Bridge)");
    expect(occupiedStep?.canFastMove).toBe(false);

    // Phrasing includes distant destination intent
    expect(formatQuickExitMessage(makeNeighbor(e01, loc1, "N"), false, "Docks")).toBe(
      "I head through the north span into Bridge, making my way toward Docks."
    );
    expect(formatQuickExitMessage(makeNeighbor(e01, loc1, "N"), true, "Docks")).toBe(
      "Let's head through the north span into Bridge, making our way toward Docks."
    );

    // Blocked mid-route & GM secret-only distant targets
    const blockedDistant = resolveMapMoveAction({
      bundle,
      world,
      targetLocationId: "loc_4",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability,
    });
    expect(blockedDistant?.kind).toBe("disabled");
    expect(blockedDistant?.tooltip).toBe("Blocked passage");

    const secretDistant = resolveMapMoveAction({
      bundle,
      world,
      targetLocationId: "loc_5",
      coLocatedPartyNpcIds: [],
      fastMoveEnabled: true,
      isEditingTurn: false,
      travelUnavailableReason: null,
      reachability,
    });
    expect(secretDistant?.kind).toBe("disabled");
    expect(secretDistant?.tooltip).toBe("Undiscovered secret passage");

    // Relaxed pathing honors obstacle weight penalty like fastTravelRouting
    const alt = makeEdge("e01_obs", "loc_0", "loc_1", {
      direction_label: "rubble",
      distance_meters: 70,
      obstacles: ["debris", "wire"],
    });
    const tieFix = makeFixture({
      locations: [loc0, loc1, loc2],
      edges: [alt, e01, e12],
      neighbors: [makeNeighbor(alt, loc1, "E"), makeNeighbor(e01, loc1, "N")],
      visitedIds: ["loc_0"],
    });
    const relaxed = computeRelaxedRouteFirstHop({
      bundle: tieFix.bundle,
      world: tieFix.world,
      targetLocationId: "loc_2",
      coLocatedPartyNpcIds: [],
    });
    expect(relaxed).toMatchObject({ found: true, firstHopEdgeId: "e01" });
  });

  it("notifies subscribeFastMoveExitsPreference listeners when preference changes", () => {
    const spy = vi.fn();
    const unsub = subscribeFastMoveExitsPreference(spy);
    saveFastMoveExitsPreference(false);
    saveFastMoveExitsPreference(true);
    unsub();
    saveFastMoveExitsPreference(false);
    expect(spy).toHaveBeenCalledTimes(2);
    expect(spy).toHaveBeenNthCalledWith(1, false);
    expect(spy).toHaveBeenNthCalledWith(2, true);
    saveFastMoveExitsPreference(true);
  });

  it("handles Full Map dirty-edit guard, clean auto-close, distant_step payload, and isMoveBusy inside dispatchResolvedMapMove", () => {
    const loc1 = makeLoc("loc_1", "Hop 1");
    const e01 = makeEdge("e01", "loc_0", "loc_1", { direction_label: "archway" });
    const nb01 = makeNeighbor(e01, loc1, "E");
    const onSendTurn = vi.fn();
    const forceCloseFullMap = vi.fn();
    const requestFullMapClose = vi.fn();
    const pendingRef: { current: (() => void) | null } = { current: null };

    const distantStepAction = () => ({
      kind: "distant_step" as const,
      canExecute: true,
      label: "Head Toward (via Hop 1)",
      compactLabel: "Via Hop 1",
      icon: "route" as const,
      tooltip: "Step 1",
      neighbor: nb01,
      towardDestinationName: "Distant Vault",
      canFastMove: false,
    });

    // 1) Busy guard does not dispatch or close
    const busyDispatched = dispatchResolvedMapMove({
      targetLocationId: "loc_2",
      coLocatedPartyNpcIds: [],
      isMoveBusy: true,
      onSendTurn,
      resolveAction: distantStepAction,
      fromFullMap: true,
      fullMapDirty: false,
      forceCloseFullMap,
      requestFullMapClose,
      pendingFullMapAfterCloseRef: pendingRef,
    });
    expect(busyDispatched).toBe(false);
    expect(onSendTurn).not.toHaveBeenCalled();
    expect(forceCloseFullMap).not.toHaveBeenCalled();

    // 2) Full Map clean close immediately closes and dispatches distant_step with towardDestinationName
    const cleanDispatched = dispatchResolvedMapMove({
      targetLocationId: "loc_2",
      coLocatedPartyNpcIds: [],
      isMoveBusy: false,
      onSendTurn,
      resolveAction: distantStepAction,
      fromFullMap: true,
      fullMapDirty: false,
      forceCloseFullMap,
      requestFullMapClose,
      pendingFullMapAfterCloseRef: pendingRef,
    });
    expect(cleanDispatched).toBe(true);
    expect(forceCloseFullMap).toHaveBeenCalledTimes(1);
    expect(onSendTurn).toHaveBeenCalledWith({
      userMessage: "I head through the archway into Hop 1, making my way toward Distant Vault.",
      diceMode: "disabled",
      manualDiceOverride: null,
    });

    // 3) Full Map dirty guard defers turn until confirmed via pendingFullMapAfterCloseRef
    onSendTurn.mockClear();
    const dirtyDispatched = dispatchResolvedMapMove({
      targetLocationId: "loc_2",
      coLocatedPartyNpcIds: ["npc_1"],
      isMoveBusy: false,
      onSendTurn,
      resolveAction: distantStepAction,
      fromFullMap: true,
      fullMapDirty: true,
      forceCloseFullMap,
      requestFullMapClose,
      pendingFullMapAfterCloseRef: pendingRef,
    });
    expect(dirtyDispatched).toBe(true);
    expect(requestFullMapClose).toHaveBeenCalledTimes(1);
    expect(onSendTurn).not.toHaveBeenCalled();
    expect(pendingRef.current).toBeTypeOf("function");
    pendingRef.current?.();
    expect(onSendTurn).toHaveBeenCalledWith({
      userMessage: "Let's head through the archway into Hop 1, making our way toward Distant Vault.",
      diceMode: "disabled",
      manualDiceOverride: null,
    });
  });
});
