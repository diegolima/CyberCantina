import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationEdge,
  LocationNode,
  MovementPlan,
  PartyRecord,
  TurnNodeRecord,
  WorldRecord,
  WorldStateSnapshot,
} from "../../types";
import { LiveInspector } from "../LiveInspector";
import { AgentChangesModal } from "../inspector/AgentChangesModal";
import { MovementPlanEditor } from "../party/MovementPlanEditor";
import { PartyManagementModal } from "../party/PartyManagementModal";
import { TurnCard } from "../chat/TurnCard";
import { SpatialTopologyCanvas } from "../map/SpatialTopologyCanvas";
import { projectTopologyForDepth } from "../map/topologyProjection";
import {
  buildUnitMovementOverlays,
  computeNonSecretReachableLocationIds,
  formatTransitStatusLabel,
  getPlayerArrivalEventsFromTurn,
  isCharacterInTransit,
} from "../../utils/movementHelpers";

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
  ui_x: 340,
  ui_y: 120,
  is_visited: false,
};

const VAULT: LocationNode = {
  id: "loc_vault",
  world_id: "w1",
  name: "Secret Vault",
  summary: "Hidden room",
  description: "Classified.",
  environmental_tags: [],
  is_starting_location: false,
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
    id: "e_alley_vault",
    world_id: "w1",
    from_location_id: ALLEY.id,
    to_location_id: VAULT.id,
    direction_label: "Hidden Door",
    compass_direction: "E",
    distance_meters: 350,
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
    tagline: "Scout",
    physical_appearance: "Cloak",
    core_persona: "Alert",
    communication_style: ["Terse"],
    quirks_flaws: [],
    moral_code: ["Neutral"],
    baseline_psyche: {
      mood_label: "Alert",
      valence: 0,
      arousal: 0.4,
      core_drive: "Observe",
      core_fear: "Ambush",
      default_want: "Patrol",
      default_plan: "Move",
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

const PLAN_IN_TRANSIT: MovementPlan = {
  mode: "manual",
  target_location_ids: [ALLEY.id, HUB.id],
  loop: true,
  dwell_minutes: 5,
  unit_speed_modifier: 1.0,
  known_secret_links: [],
  bypass_blocked_links: [],
  status: "moving",
  status_reason: null,
  target_index: 1,
  waypoints: [HUB.id, ALLEY.id],
  leg_elapsed_minutes: 5.0,
  dwell_remaining_minutes: 0,
  in_transit: true,
};

function makeSnap(cid: string, locId: string, plan?: MovementPlan | null): CharacterStateSnapshot {
  return {
    turn_id: "t1",
    character_id: cid,
    current_location_id: locId,
    mood_label: "Steady",
    valence: 0.1,
    arousal: 0.3,
    active_want: "Patrol",
    active_plan: "Walk",
    relationship_notes: {},
    inventory: [],
    movement_plan: plan ?? null,
  };
}

describe("Off-Screen Movement Engine UI & Helpers", () => {
  it("computes non-secret reachability, transit detection, masked labels, and GM overlays", () => {
    const rUnrevealed = computeNonSecretReachableLocationIds([HUB, ALLEY, VAULT], EDGES, {
      startLocationId: HUB.id,
      revealedEdgeIds: [],
      visitedLocationIds: [],
      currentLocationId: HUB.id,
    });
    expect(rUnrevealed.has(HUB.id)).toBe(true);
    expect(rUnrevealed.has(ALLEY.id)).toBe(true);
    expect(rUnrevealed.has(VAULT.id)).toBe(false);

    const rRevealed = computeNonSecretReachableLocationIds([HUB, ALLEY, VAULT], EDGES, {
      startLocationId: HUB.id,
      revealedEdgeIds: ["e_alley_vault"],
      visitedLocationIds: [],
      currentLocationId: HUB.id,
    });
    expect(rRevealed.has(VAULT.id)).toBe(true);

    const states = {
      [KIRA.id]: makeSnap(KIRA.id, HUB.id),
      [SOLIS.id]: makeSnap(SOLIS.id, HUB.id, PLAN_IN_TRANSIT),
    };
    expect(isCharacterInTransit(SOLIS.id, [], states)).toBe(true);
    expect(isCharacterInTransit(KIRA.id, [], states)).toBe(false);

    expect(formatTransitStatusLabel(PLAN_IN_TRANSIT, { [ALLEY.id]: ALLEY.name })).toBe(
      "In transit → East Alley"
    );
    const maskedTransitPlan: MovementPlan = { ...PLAN_IN_TRANSIT, waypoints: [HUB.id] };
    expect(formatTransitStatusLabel(maskedTransitPlan, { [ALLEY.id]: ALLEY.name })).toBe(
      "In transit"
    );

    const overlays = buildUnitMovementOverlays([], states, { [SOLIS.id]: SOLIS }, EDGES);
    expect(overlays.length).toBe(1);
    expect(overlays[0].unitKind).toBe("solo");
    expect(overlays[0].inTransitEdge?.fromId).toBe(HUB.id);
    expect(overlays[0].inTransitEdge?.toId).toBe(ALLEY.id);
    expect(overlays[0].inTransitEdge?.ratio).toBeCloseTo(0.5, 2);
  });

  it("gates secret routes/links behind GM Mode and keeps solo UI free of 'party' copy", () => {
    const playerHtml = renderToStaticMarkup(
      <MovementPlanEditor
        unitKind="solo"
        unitId={SOLIS.id}
        unitLabel="Solis"
        currentLocationId={HUB.id}
        locations={[HUB, ALLEY, VAULT]}
        edges={EDGES}
        revealedEdgeIds={[]}
        visitedLocationIds={[]}
        unlockLore={false}
        onSave={() => {}}
      />
    );
    expect(playerHtml).toContain("schedule-editor");
    expect(playerHtml).toContain("Route");
    expect(playerHtml).not.toContain("Secret Vault");
    expect(playerHtml).not.toContain("Known secret links");
    expect(playerHtml.toLowerCase()).not.toContain("party");

    const secretExistingPlan: MovementPlan = {
      ...PLAN_IN_TRANSIT,
      target_location_ids: [VAULT.id],
      route_stops: [{ location_id: VAULT.id, label: "Vault Run", linger_minutes: 0 }],
    };
    const gmHtml = renderToStaticMarkup(
      <MovementPlanEditor
        unitKind="solo"
        unitId={SOLIS.id}
        unitLabel="Solis"
        currentLocationId={HUB.id}
        existingPlan={secretExistingPlan}
        locations={[HUB, ALLEY, VAULT]}
        edges={EDGES}
        revealedEdgeIds={[]}
        visitedLocationIds={[]}
        unlockLore
        onSave={() => {}}
      />
    );
    expect(gmHtml).toContain("Secret Vault");
    expect(gmHtml).toContain("Travel &amp; Passage Settings");

    const modalHtml = renderToStaticMarkup(
      <PartyManagementModal
        isOpen
        onClose={() => {}}
        parties={[]}
        activeLocationId={HUB.id}
        locations={[HUB, ALLEY]}
        edges={EDGES}
        characterRecords={{ [KIRA.id]: KIRA, [SOLIS.id]: SOLIS }}
        characterStates={{
          [KIRA.id]: makeSnap(KIRA.id, HUB.id),
          [SOLIS.id]: makeSnap(SOLIS.id, HUB.id, PLAN_IN_TRANSIT),
        }}
        presentCharacterIds={[KIRA.id]}
        onSubmitPartyTurn={() => {}}
        onOverrideCharacterLocation={() => {}}
        onCreateNpcParty={() => {}}
        onDisbandNpcParty={() => {}}
        onPatchCharacterMovementPlan={() => {}}
      />
    );
    expect(modalHtml).toContain("Solo Characters (2)");
  });

  it("renders TurnCard arrival pill, LiveInspector Elsewhere transit label, and GM-only Map overlays", () => {
    const snap: WorldStateSnapshot = {
      turn_id: "t1",
      world_timestamp: "Day 1, 12:15",
      active_location_id: HUB.id,
      scene_flags: [],
      campaign_elapsed_minutes: 15,
      visited_location_ids: [HUB.id],
      parties: [],
    };
    const turn: TurnNodeRecord = {
      id: "t1",
      campaign_id: "c1",
      parent_turn_id: "t0",
      depth_index: 1,
      user_message: "Wait here.",
      actor_id: KIRA.id,
      raw_prose: "Footsteps approach.",
      cognition: { feeling: "Alert", valence: 0, arousal: 0.4, want: "Watch", plan: "Wait", recall: "" },
      pre_turn: {
        user_sentiment: "neutral",
        subtext_interpretation: "",
        mentioned_entities: [],
        memory_search_queries: [],
        spatial_intent: "stay",
        active_speaker_id: KIRA.id,
        speaker_order: [KIRA.id],
        mechanics_check: {
          requires_roll: false,
          action_description: "",
          skill_or_approach: "",
          difficulty_class: 10,
          relevant_modifier: 0,
        },
      },
      world_snapshot: snap,
      character_state: makeSnap(KIRA.id, HUB.id),
      character_states: {
        [KIRA.id]: makeSnap(KIRA.id, HUB.id),
        [SOLIS.id]: makeSnap(SOLIS.id, HUB.id, PLAN_IN_TRANSIT),
      },
      post_turn: {
        elapsed_minutes: 10,
        transition_type: "stay",
        scene_flags_updated: [],
        scene_flags_removed: [],
        character_deltas: {},
        arbitration_notes: [],
        party_event_delta: {
          invite_outcomes: [],
          formed_party_ids: [],
          updated_party_ids: [],
          disbanded_party_ids: [],
          departed_member_ids: [],
          stayed_behind_ids: [],
          followed_player_ids: [],
          notes: ["Solis arrived at Station Hub."],
          movement_events: [
            {
              unit_kind: "solo",
              unit_id: SOLIS.id,
              unit_name: "Solis",
              character_id: SOLIS.id,
              kind: "arrived_at_player_location",
              from_location_id: ALLEY.id,
              to_location_id: HUB.id,
              note: "Solis arrived at Station Hub.",
            },
          ],
        },
      },
      recalled_items: [],
      created_at: "2026-01-01T00:01:00Z",
    };

    const world: WorldRecord = {
      id: "w1",
      name: "Test World",
      global_rules: {
        genre: "Sci-Fi",
        tone: "Noir",
        setting_overview: "Station",
        tech_or_magic_rules: "Cyberware",
        starting_timestamp: "2026-01-01 08:00",
      },
      locations: [HUB, ALLEY],
      edges: EDGES,
      containers: [],
      lore_nodes: [],
      created_at: "2026-01-01T00:00:00Z",
    };

    const bundle: CampaignStateBundle = {
      campaign: {
        id: "c1",
        name: "Camp",
        world_id: "w1",
        character_id: KIRA.id,
        participant_character_ids: [KIRA.id, SOLIS.id],
        world_settings: { describe_on_first_visit: false, unlock_lore: false },
        created_at: "2026-01-01T00:00:00Z",
      },
      active_branch_turns: [turn],
      all_turn_nodes: [turn],
      current_world_snapshot: snap,
      current_character_state: makeSnap(KIRA.id, HUB.id),
      character_states: {
        [KIRA.id]: makeSnap(KIRA.id, HUB.id),
        [SOLIS.id]: makeSnap(SOLIS.id, HUB.id, PLAN_IN_TRANSIT),
      },
      character_records: { [KIRA.id]: KIRA, [SOLIS.id]: SOLIS },
      present_character_ids: [KIRA.id],
      active_location: HUB,
      neighbor_locations: [],
      visible_locations: [HUB, ALLEY],
      visible_edges: EDGES,
      episodic_chunks: [],
    };

    expect(getPlayerArrivalEventsFromTurn(turn.post_turn).length).toBe(1);
    const turnHtml = renderToStaticMarkup(
      <TurnCard
        turn={turn}
        turnIdx={1}
        bundle={bundle}
        character={KIRA}
        allCampaignCharacters={[KIRA, SOLIS]}
        lastTurnId={turn.id}
        presentCharacterIds={[KIRA.id]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={false}
        cogOpen={false}
        memOpen={false}
        siblings={[turn]}
        childCountByTurnId={{}}
        phase4ProgressByTurn={{}}
        onOpenAgentModal={() => {}}
        onToggleCognition={() => {}}
        onToggleMemories={() => {}}
        onDeleteLast={() => {}}
        onStartEdit={() => {}}
        onCancelEdit={() => {}}
        onCheckoutTurn={async () => {}}
        onSwipeRegenerate={() => {}}
      />
    );
    expect(turnHtml).toContain("turn-arrival-pill");
    expect(turnHtml).toContain("Solis arrived at Station Hub.");
    // Verify movement_events marks the Clerk pill as having mutations even if elapsed_minutes == 0
    const zeroElapsedTurn: TurnNodeRecord = {
      ...turn,
      post_turn: { ...turn.post_turn!, elapsed_minutes: 0 },
    };
    const zeroElapsedHtml = renderToStaticMarkup(
      <TurnCard
        turn={zeroElapsedTurn}
        turnIdx={1}
        bundle={bundle}
        character={KIRA}
        allCampaignCharacters={[KIRA, SOLIS]}
        lastTurnId={zeroElapsedTurn.id}
        presentCharacterIds={[KIRA.id]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={false}
        cogOpen={false}
        memOpen={false}
        siblings={[zeroElapsedTurn]}
        childCountByTurnId={{}}
        phase4ProgressByTurn={{}}
        onOpenAgentModal={() => {}}
        onToggleCognition={() => {}}
        onToggleMemories={() => {}}
        onDeleteLast={() => {}}
        onStartEdit={() => {}}
        onCancelEdit={() => {}}
        onCheckoutTurn={async () => {}}
        onSwipeRegenerate={() => {}}
      />
    );
    expect(zeroElapsedHtml).not.toContain("agent-pill--noop");

    const inspectorHtml = renderToStaticMarkup(
      <LiveInspector
        bundle={bundle}
        world={world}
        character={KIRA}
        participants={[KIRA, SOLIS]}
        defaultElsewhereOpen
      />
    );
    expect(inspectorHtml).toContain("In transit → East Alley");

    const projected = projectTopologyForDepth(null, [], [HUB, ALLEY], EDGES, HUB.id, { [KIRA.id]: HUB.id });
    const commonCanvasProps = {
      svgRef: { current: null } as unknown as React.RefObject<SVGSVGElement>,
      canvasWrapRef: { current: null } as unknown as React.RefObject<HTMLDivElement>,
      viewportGroupRef: { current: null } as unknown as React.RefObject<SVGGElement>,
      panDragRef: {
        current: {
          active: false,
          moved: false,
          button: 0,
          startClientX: 0,
          startClientY: 0,
          origPanX: 0,
          origPanY: 0,
        },
      },
      mode: "campaign" as const,
      zoom: 1,
      setZoom: () => {},
      pan: { x: 0, y: 0 },
      setPan: () => {},
      nodeDrag: null,
      setNodeDrag: () => {},
      linkDrag: null,
      setLinkDrag: () => {},
      hoveredNodeKey: null,
      setHoveredNodeKey: () => {},
      projectedTopology: projected,
      workingEdges: EDGES,
      locationMap: new Map([[HUB.id, HUB], [ALLEY.id, ALLEY]]),
      fullMapCoords: { [HUB.id]: { x: 120, y: 120 }, [ALLEY.id]: { x: 340, y: 120 } },
      selectedContainer: null,
      selectedLocation: HUB,
      activeLoc: HUB,
      activeNeighborIds: new Set([ALLEY.id]),
      unreachableSet: new Set<string>(),
      occupiedSlotsByLocId: new Map(),
      isMutatingLocked: false,
      inlineEdgeEdit: null,
      setInlineEdgeEdit: () => {},
      statusNotice: null,
      setStatusNotice: () => {},
      setSelectedLocId: () => {},
      setSelectedContainerId: () => {},
      setContextMenu: () => {},
      openContextMenuAt: () => {},
      handleUpdateEdgeDistance: () => {},
      handleDeleteEdge: () => {},
      handleDeleteEdgeGroup: () => {},
      drillIntoContainer: () => {},
      parties: [] as PartyRecord[],
      characterStates: bundle.character_states!,
      characterRecords: bundle.character_records!,
    };

    const playerCanvasHtml = renderToStaticMarkup(
      <SpatialTopologyCanvas {...commonCanvasProps} unlockLore={false} />
    );
    expect(playerCanvasHtml).not.toContain('data-layer="gm-movement-overlays"');
    expect(playerCanvasHtml).not.toContain("map-movement-route-line");
    expect(playerCanvasHtml).toContain('data-layer="map-transit-badges"');
    expect(playerCanvasHtml).toContain("map-transit-pin");

    const gmCanvasHtml = renderToStaticMarkup(
      <SpatialTopologyCanvas {...commonCanvasProps} unlockLore />
    );
    expect(gmCanvasHtml).toContain('data-layer="gm-movement-overlays"');
    expect(gmCanvasHtml).toContain("map-movement-route-line");
    expect(gmCanvasHtml).toContain('data-layer="map-transit-badges"');
    expect(gmCanvasHtml).toContain("map-transit-pin");
  });

  it("enforces Player-Mode secret redaction in formatTransitStatusLabel, MovementPlanEditor blocked links, and AgentChangesModal", () => {
    const locNames = { [HUB.id]: HUB.name, [ALLEY.id]: ALLEY.name, [VAULT.id]: VAULT.name };
    const secretMovePlan: MovementPlan = {
      mode: "manual",
      target_location_ids: [VAULT.id],
      loop: false,
      dwell_minutes: 0,
      unit_speed_modifier: 1,
      known_secret_links: [],
      bypass_blocked_links: [],
      status: "moving",
      status_reason: null,
      target_index: 0,
      waypoints: [HUB.id, VAULT.id],
      leg_elapsed_minutes: 0,
      dwell_remaining_minutes: 0,
      in_transit: false,
    };
    const allowedPlayerLocs = new Set([HUB.id, ALLEY.id]);
    expect(formatTransitStatusLabel(secretMovePlan, locNames, allowedPlayerLocs)).toBe("Moving");
    expect(formatTransitStatusLabel(secretMovePlan, locNames)).toBe("Heading to Secret Vault");

    // Unrevealed is_secret && is_blocked edge between Hub <-> Alley must stay hidden in Player Mode
    const secretBlockedEdges: LocationEdge[] = [
      ...EDGES,
      {
        id: "edge_secret_blocked",
        world_id: "w1",
        from_location_id: HUB.id,
        to_location_id: ALLEY.id,
        direction_label: "Collapsed Hatch",
        compass_direction: "S",
        distance_meters: 100,
        speed_modifier: 1,
        obstacles: [],
        is_blocked: true,
        is_secret: true,
      },
    ];
    const editorPlayerHtml = renderToStaticMarkup(
      <MovementPlanEditor
        unitKind="solo"
        unitId={SOLIS.id}
        unitLabel="Solis"
        currentLocationId={HUB.id}
        locations={[HUB, ALLEY, VAULT]}
        edges={secretBlockedEdges}
        revealedEdgeIds={[]}
        unlockLore={false}
        onSave={() => {}}
      />
    );
    expect(editorPlayerHtml).not.toContain("Bypass blocked passages");

    // AgentChangesModal deduplicates arrival note from partyDelta.notes and masks secret moved notes in Player Mode
    const snap: WorldStateSnapshot = {
      turn_id: "t_adv",
      world_timestamp: "2026-01-01 08:10",
      active_location_id: HUB.id,
      scene_flags: [],
      revealed_lore_ids: [],
      revealed_edge_ids: [],
      visited_location_ids: [HUB.id],
      campaign_elapsed_minutes: 10,
      parties: [],
    };
    const advTurn: TurnNodeRecord = {
      id: "t_adv",
      campaign_id: "c1",
      parent_turn_id: "t0",
      depth_index: 1,
      user_message: "Wait.",
      actor_id: KIRA.id,
      raw_prose: "Footsteps.",
      cognition: { feeling: "Calm", valence: 0, arousal: 0, want: "Watch", plan: "Wait", recall: "" },
      pre_turn: {
        user_sentiment: "neutral",
        subtext_interpretation: "",
        mentioned_entities: [],
        memory_search_queries: [],
        spatial_intent: "stay",
        active_speaker_id: KIRA.id,
        speaker_order: [KIRA.id],
        mechanics_check: {
          requires_roll: false,
          action_description: "",
          skill_or_approach: "",
          difficulty_class: 10,
          relevant_modifier: 0,
        },
      },
      world_snapshot: snap,
      character_state: makeSnap(KIRA.id, HUB.id),
      character_states: { [KIRA.id]: makeSnap(KIRA.id, HUB.id) },
      post_turn: {
        elapsed_minutes: 10,
        transition_type: "stay",
        scene_flags_updated: [],
        scene_flags_removed: [],
        character_deltas: {},
        arbitration_notes: [],
        party_event_delta: {
          invite_outcomes: [],
          formed_party_ids: [],
          updated_party_ids: [],
          disbanded_party_ids: [],
          departed_member_ids: [],
          stayed_behind_ids: [],
          followed_player_ids: [],
          notes: ["Solis arrived at Station Hub."],
          movement_events: [
            {
              unit_kind: "solo",
              unit_id: SOLIS.id,
              unit_name: "Solis",
              character_id: SOLIS.id,
              kind: "arrived_at_player_location",
              from_location_id: ALLEY.id,
              to_location_id: HUB.id,
              note: "Solis arrived at Station Hub.",
            },
            {
              unit_kind: "solo",
              unit_id: "char_hidden",
              unit_name: "Vega",
              character_id: "char_hidden",
              kind: "moved",
              from_location_id: ALLEY.id,
              to_location_id: VAULT.id,
              note: "Vega moved to Secret Vault.",
            },
          ],
        },
      },
      recalled_items: [],
      created_at: "2026-01-01T00:01:00Z",
    };
    const advBundle: CampaignStateBundle = {
      campaign: {
        id: "c1",
        name: "Camp",
        world_id: "w1",
        character_id: KIRA.id,
        participant_character_ids: [KIRA.id, SOLIS.id],
        world_settings: { describe_on_first_visit: false, unlock_lore: false },
        created_at: "2026-01-01T00:00:00Z",
      },
      active_branch_turns: [advTurn],
      all_turn_nodes: [advTurn],
      current_world_snapshot: snap,
      current_character_state: makeSnap(KIRA.id, HUB.id),
      character_states: { [KIRA.id]: makeSnap(KIRA.id, HUB.id) },
      character_records: { [KIRA.id]: KIRA, [SOLIS.id]: SOLIS },
      present_character_ids: [KIRA.id],
      active_location: HUB,
      neighbor_locations: [],
      visible_locations: [HUB, ALLEY, VAULT],
      visible_edges: EDGES,
      episodic_chunks: [],
    };
    const modalHtml = renderToStaticMarkup(
      <AgentChangesModal
        target={{ turnId: advTurn.id, agentKey: "clerk" }}
        bundle={advBundle}
        onClose={() => {}}
      />
    );
    expect(modalHtml.match(/Solis arrived at Station Hub\./g)?.length ?? 0).toBe(1);
    expect(modalHtml).not.toContain("Secret Vault");
    expect(modalHtml).toContain("Vega is moving off-screen.");
  });
});
