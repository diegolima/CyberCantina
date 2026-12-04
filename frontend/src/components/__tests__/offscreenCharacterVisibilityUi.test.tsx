import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationContainer,
  LocationEdge,
  LocationNode,
  MovementPlan,
  NeighborLocationView,
  PartyRecord,
} from "../../types";
import {
  canonicalLocationPairKey,
  computeVisibleMapPresence,
  projectFullMapPresence,
} from "../../utils/mapPresence";
import { InspectorLocationCard } from "../inspector/InspectorLocationCard";
import { MapDetailsDrawer } from "../map/MapDetailsDrawer";
import { CanvasMovementOverlay } from "../map/canvas/CanvasMovementOverlay";
import type { RenderedEdgeModel } from "../map/canvas/canvasTypes";
import { SpatialTopologyView } from "../SpatialTopologyView";
import {
  CONTAINER_DEPTH_LABELS,
  projectTopologyForDepth,
  resolveLinkPairForInspector,
} from "../map/topologyProjection";
import { buildCampaignCharacterEntries } from "../world/codexHelpers";
import { CharacterLocationPill } from "../world/codexCharacter/CharacterLocationPill";
import { CodexDetailPane } from "../world/codex/CodexDetailPane";
import { CodexMasterPane } from "../world/codex/CodexMasterPane";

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
    direction_label: "north",
    compass_direction: "N",
    distance_meters: 80,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
    ...opts,
  };
}

function makeChar(id: string, name: string): CharacterRecord {
  return {
    id,
    version: 1,
    world_id: "w1",
    name,
    tagline: `${name} tagline`,
    physical_appearance: "Cloak",
    core_persona: "Calm",
    communication_style: ["Direct"],
    quirks_flaws: ["Alert"],
    moral_code: ["Honor"],
    baseline_psyche: {
      mood_label: "Calm",
      valence: 0,
      arousal: 0.2,
      core_drive: "Duty",
      core_fear: "Loss",
      default_want: "Patrol",
      default_plan: "Watch",
    },
    voice_anchors: [],
    equipped: [],
    inventory: [],
    memory_shards: [],
    initial_message: "Hello.",
    tags: [],
    creator: "test",
    creator_notes: "",
    portraits: {},
    gallery: [],
    created_at: "2026-01-01T00:00:00Z",
  };
}

function makeCharState(
  characterId: string,
  locationId: string,
  opts: Partial<CharacterStateSnapshot> = {}
): CharacterStateSnapshot {
  return {
    turn_id: "t1",
    character_id: characterId,
    current_location_id: locationId,
    mood_label: "Calm",
    valence: 0,
    arousal: 0.2,
    active_want: "Watch",
    active_plan: "Wait",
    relationship_notes: {},
    inventory: [],
    ...opts,
  };
}

describe("off-screen character visibility UI & Codex focus (v0.41)", () => {
  const contCitadel: LocationContainer = {
    id: "cont_citadel",
    world_id: "w1",
    parent_container_id: null,
    depth: 1,
    name: "Iron Citadel",
    description: "Fortified keep",
    environmental_tags: [],
    ui_x: 260,
    ui_y: 0,
  };

  const locHub = makeLoc("loc_hub", "Gate Plaza", {
    is_starting_location: true,
    is_visited: true,
    ui_x: 0,
    ui_y: 0,
  });
  const locMarket = makeLoc("loc_market", "Night Market", {
    is_visited: false,
    ui_x: 0,
    ui_y: -120,
  });
  const locKeep = makeLoc("loc_keep", "Inner Keep", {
    container_id: contCitadel.id,
    is_visited: true,
    ui_x: 0,
    ui_y: 0,
  });
  const locFar = makeLoc("loc_far", "Signal Tower", {
    is_visited: false,
    ui_x: 0,
    ui_y: -240,
  });
  const locSecret = makeLoc("loc_secret", "Hidden Cellar", {
    is_visited: false,
    ui_x: -140,
    ui_y: 0,
  });

  const eHubMarket = makeEdge("e_hm", locHub.id, locMarket.id, { compass_direction: "N" });
  const eMarketHub = makeEdge("e_mh", locMarket.id, locHub.id, {
    compass_direction: "S",
    direction_label: "south",
  });
  const eHubKeep = makeEdge("e_hk", locHub.id, locKeep.id, {
    compass_direction: "E",
    direction_label: "east",
  });
  const eMarketFar = makeEdge("e_mf", locMarket.id, locFar.id, { compass_direction: "N" });
  const eHubSecret = makeEdge("e_hs", locHub.id, locSecret.id, {
    compass_direction: "W",
    direction_label: "west",
    is_secret: true,
  });

  const allLocations = [locHub, locMarket, locKeep, locFar, locSecret];
  const allEdges = [eHubMarket, eMarketHub, eHubKeep, eMarketFar, eHubSecret];

  const lyra = makeChar("char_lyra", "Lyra");
  const orin = makeChar("char_orin", "Orin");
  const soren = makeChar("char_soren", "Soren");
  const tessa = makeChar("char_tessa", "Tessa");
  const ghostNpc = makeChar("char_ghost", "Nyx");
  const runner = makeChar("char_runner", "Runner");
  const warden = makeChar("char_warden", "Warden");

  const charRecords: Record<string, CharacterRecord> = {
    [lyra.id]: lyra,
    [orin.id]: orin,
    [soren.id]: soren,
    [tessa.id]: tessa,
    [ghostNpc.id]: ghostNpc,
    [runner.id]: runner,
    [warden.id]: warden,
  };

  const parties: PartyRecord[] = [];
  const characterStates: Record<string, CharacterStateSnapshot> = {
    [lyra.id]: makeCharState(lyra.id, locHub.id),
    [orin.id]: makeCharState(orin.id, locMarket.id),
    [soren.id]: makeCharState(soren.id, locMarket.id),
    [tessa.id]: makeCharState(tessa.id, locFar.id),
    [ghostNpc.id]: makeCharState(ghostNpc.id, locSecret.id),
    [warden.id]: makeCharState(warden.id, locKeep.id),
    [runner.id]: makeCharState(runner.id, locHub.id, {
      movement_plan: {
        mode: "manual",
        target_location_ids: [locHub.id, locMarket.id],
        loop: false,
        dwell_minutes: 0,
        unit_speed_modifier: 1,
        known_secret_links: [],
        bypass_blocked_links: [],
        status: "moving",
        target_index: 1,
        waypoints: [locHub.id, locMarket.id],
        leg_elapsed_minutes: 0,
        dwell_remaining_minutes: 0,
        in_transit: true,
      } satisfies MovementPlan,
    }),
  };

  const bundle: CampaignStateBundle = {
    campaign: {
      id: "camp_vis",
      name: "Watch",
      world_id: "w1",
      character_id: lyra.id,
      participant_character_ids: Object.keys(charRecords),
      active_leaf_turn_id: "t1",
      created_at: "2026-01-01T00:00:00Z",
    },
    active_branch_turns: [],
    all_turn_nodes: [],
    current_world_snapshot: {
      turn_id: "t1",
      world_timestamp: "Day 1 12:00",
      campaign_elapsed_minutes: 0,
      active_location_id: locHub.id,
      scene_flags: [],
      visited_location_ids: [locHub.id, locKeep.id],
      visited_container_ids: [contCitadel.id],
      parties,
    },
    current_character_state: characterStates[lyra.id],
    character_states: characterStates,
    present_character_ids: [lyra.id],
    active_location: locHub,
    neighbor_locations: [
      {
        edge_id: eHubMarket.id,
        direction_label: "north",
        compass_direction: "N",
        distance_meters: 80,
        speed_modifier: 1,
        obstacles: [],
        is_blocked: false,
        is_secret: false,
        destination: locMarket,
      },
    ],
    containers: [contCitadel],
    visible_locations: [locHub, locMarket, locKeep, locFar],
    visible_edges: [eHubMarket, eMarketHub, eHubKeep, eMarketFar],
    episodic_chunks: [],
  };

  it("renders minimap occupant/transit badges, hover rings/route-to cues, and activeLoc selected occupants", () => {
    const presence = computeVisibleMapPresence({
      locations: allLocations,
      edges: allEdges,
      parties,
      characterStates,
      characterRecords: charRecords,
      activeLocationId: locHub.id,
      unlockLore: false,
    });

    const neighborMarket: NeighborLocationView & { slot: "N" } = {
      edge_id: eHubMarket.id,
      direction_label: "north",
      compass_direction: "N",
      distance_meters: 80,
      speed_modifier: 1,
      obstacles: [],
      is_blocked: false,
      is_secret: false,
      destination: locMarket,
      slot: "N",
    };

    const htmlWithRouteHover = renderToStaticMarkup(
      <InspectorLocationCard
        bundle={bundle}
        activeLoc={locHub}
        selectedLocId={locHub.id}
        setSelectedLocId={vi.fn()}
        selectedLocation={locHub}
        selectedNeighbor={undefined}
        immediateNeighbors={[neighborMarket]}
        miniMapCenter={{ x: 165, y: 118 }}
        miniMapCoords={{
          [locHub.id]: { x: 165, y: 118 },
          [locMarket.id]: { x: 165, y: 46, slot: "N" },
        }}
        miniDynamicPortalIds={new Set()}
        containerMap={new Map([[contCitadel.id, contCitadel]])}
        activeBreadcrumbChain={[]}
        showExits={false}
        setShowExits={vi.fn()}
        isOverriding={false}
        handleOverrideClick={vi.fn()}
        handleOpenFullMap={vi.fn()}
        mapPresence={presence}
        hoverHighlight={{
          kind: "route-to",
          firstHopNeighborId: locMarket.id,
          hopCount: 2,
        }}
      />
    );

    expect(htmlWithRouteHover).toContain(`data-minimap-occupants="${locHub.id}"`);
    expect(htmlWithRouteHover).toContain(`data-minimap-occupants="${locMarket.id}"`);
    expect(htmlWithRouteHover).toContain(
      `data-minimap-transit="${canonicalLocationPairKey(locHub.id, locMarket.id)}"`
    );
    expect(htmlWithRouteHover).toContain(`data-minimap-route-to="${locMarket.id}"`);
    // Regression check: route-to ray endpoints are trimmed inward away from tile centers (165, 118) -> (165, 46)
    expect(htmlWithRouteHover).not.toContain(
      'x1="165" y1="118" x2="165" y2="46" class="minimap-hover-route-ray"'
    );
    expect(htmlWithRouteHover).toContain('x1="165" y1="105" x2="165" y2="57" class="minimap-hover-route-ray"');
    expect(htmlWithRouteHover).toContain("minimap-selected-occupants");
    expect(htmlWithRouteHover).toContain("Lyra");

    const htmlWithRayHover = renderToStaticMarkup(
      <InspectorLocationCard
        bundle={bundle}
        activeLoc={locHub}
        selectedLocId={locMarket.id}
        setSelectedLocId={vi.fn()}
        selectedLocation={locMarket}
        selectedNeighbor={neighborMarket}
        immediateNeighbors={[neighborMarket]}
        miniMapCenter={{ x: 165, y: 118 }}
        miniMapCoords={{
          [locHub.id]: { x: 165, y: 118 },
          [locMarket.id]: { x: 165, y: 46, slot: "N" },
        }}
        miniDynamicPortalIds={new Set()}
        containerMap={new Map([[contCitadel.id, contCitadel]])}
        activeBreadcrumbChain={[]}
        showExits={false}
        setShowExits={vi.fn()}
        isOverriding={false}
        handleOverrideClick={vi.fn()}
        handleOpenFullMap={vi.fn()}
        mapPresence={presence}
        hoverHighlight={{ kind: "transit-ray", neighborId: locMarket.id }}
      />
    );
    expect(htmlWithRayHover).toContain("minimap-hover-highlight-ray");
    expect(htmlWithRayHover).not.toContain(
      'x1="165" y1="118" x2="165" y2="46" class="minimap-hover-highlight-ray"'
    );
    expect(htmlWithRayHover).toContain(
      'x1="165" y1="105" x2="165" y2="57" class="minimap-hover-highlight-ray"'
    );
    expect(htmlWithRayHover).toContain("Orin, Soren");
  });

  it("prefers showLabel=true rendered edge when positioning bidirectional mid-link transit badges", () => {
    const presence = computeVisibleMapPresence({
      locations: [locHub, locMarket],
      edges: [eHubMarket, eMarketHub],
      parties: [],
      characterStates: {
        [runner.id]: characterStates[runner.id],
      },
      characterRecords: charRecords,
      activeLocationId: locHub.id,
      unlockLore: false,
    });
    const projected = projectTopologyForDepth(null, [], [locHub, locMarket], [eHubMarket, eMarketHub], locHub.id, {});
    const projectedPresence = projectFullMapPresence(presence, {
      visibleLocationIds: new Set([locHub.id, locMarket.id]),
      ghostLocationIds: new Set(),
      supernodes: [],
      locationVisibleNodeId: { [locHub.id]: locHub.id, [locMarket.id]: locMarket.id },
    });

    const commonEdgeFields: Omit<RenderedEdgeModel, "edge" | "showLabel"> = {
      clipped: { x1: 0, y1: 0, x2: 200, y2: 0, midX: 100, midY: 0, collapsed: false },
      isDirect: true,
      isSelected: false,
      blockedCue: false,
      secretCue: false,
      hasLockedCue: false,
      hasNonEuclideanCue: false,
      hasVerticalCue: false,
      edgeDiag: null,
      reconcileAdj: null,
      extraIconW: 0,
      labelText: "80m",
      isTimePreview: false,
      hoverTitle: "80m",
      passagePairCount: 1,
      badgeWidth: 40,
      pairKey: canonicalLocationPairKey(locHub.id, locMarket.id),
      isGhost: false,
      hitWidth: 16,
    };

    const falseFirstEdges: RenderedEdgeModel[] = [
      {
        ...commonEdgeFields,
        showLabel: false,
        edge: {
          id: eMarketHub.id,
          sourceNodeId: locMarket.id,
          targetNodeId: locHub.id,
          direction_label: "south",
          distance_meters: 80,
          speed_modifier: 1,
          obstacles: [],
          is_blocked: false,
          is_secret: false,
          isAggregated: false,
          isUndiscoveredSecret: false,
          containsBlockedEdge: false,
          containsUndiscoveredSecretEdge: false,
          containsObstacles: false,
          rawEdge: eMarketHub,
        },
      },
      {
        ...commonEdgeFields,
        showLabel: true,
        edge: {
          id: eHubMarket.id,
          sourceNodeId: locHub.id,
          targetNodeId: locMarket.id,
          direction_label: "north",
          distance_meters: 80,
          speed_modifier: 1,
          obstacles: [],
          is_blocked: false,
          is_secret: false,
          isAggregated: false,
          isUndiscoveredSecret: false,
          containsBlockedEdge: false,
          containsUndiscoveredSecretEdge: false,
          containsObstacles: false,
          rawEdge: eHubMarket,
        },
      },
    ];

    const overlayHtml = renderToStaticMarkup(
      <svg>
        <CanvasMovementOverlay
          mode="campaign"
          unlockLore={false}
          parties={[]}
          characterStates={{ [runner.id]: characterStates[runner.id] }}
          characterRecords={charRecords}
          workingEdges={[eHubMarket, eMarketHub]}
          projectedTopology={projected}
          fullMapCoords={{ [locHub.id]: { x: 0, y: 0 }, [locMarket.id]: { x: 200, y: 0 } }}
          ghostCoords={{}}
          projectedPresence={projectedPresence}
          renderedEdges={falseFirstEdges}
        />
      </svg>
    );
    // Offset for showLabel=true is 17 (cy="-17"), rather than 11
    expect(overlayHtml).toContain('cx="100" cy="-17"');
    expect(overlayHtml).not.toContain('cx="100" cy="-11"');
  });

  it("renders full-map badges, supernode/ghost occupants, external focus rings, and drawer occupants", () => {
    const viewHtml = renderToStaticMarkup(
      <SpatialTopologyView
        mode="campaign"
        containers={[contCitadel]}
        locations={allLocations}
        edges={allEdges}
        activeLocationId={locHub.id}
        initialContainerFocus="root"
        unlockLore={false}
        parties={parties}
        characterStates={characterStates}
        characterRecords={charRecords}
        externalFocusRequest={{
          kind: "location",
          id: locMarket.id,
          highlightCharacterId: orin.id,
          nonce: 1,
        }}
      />
    );

    expect(viewHtml).toContain(`data-map-occupants="${locHub.id}"`);
    expect(viewHtml).toContain(`data-map-occupants="${locMarket.id}"`);
    expect(viewHtml).toContain(`data-supernode-occupants="${contCitadel.id}"`);
    expect(viewHtml).toContain("map-focus-highlight-ring");
    expect(viewHtml).toContain('data-layer="map-transit-badges"');
    expect(viewHtml).not.toContain(`data-map-occupants="${locSecret.id}"`);
    expect(viewHtml).not.toContain('data-badge="character-spawn"');

    const transitFocusHtml = renderToStaticMarkup(
      <SpatialTopologyView
        mode="campaign"
        containers={[contCitadel]}
        locations={allLocations}
        edges={allEdges}
        activeLocationId={locHub.id}
        initialContainerFocus="root"
        unlockLore={false}
        parties={parties}
        characterStates={characterStates}
        characterRecords={charRecords}
        externalFocusRequest={{
          kind: "transit",
          fromLocationId: locHub.id,
          toLocationId: locMarket.id,
          edgeId: eHubMarket.id,
          highlightCharacterId: runner.id,
          nonce: 2,
        }}
      />
    );
    expect(transitFocusHtml).toContain("map-focus-highlight-ring");

    // Inside Iron Citadel container -> Gate Plaza becomes a Ghost node
    const insideContainerHtml = renderToStaticMarkup(
      <SpatialTopologyView
        mode="campaign"
        containers={[contCitadel]}
        locations={allLocations}
        edges={allEdges}
        activeLocationId={locKeep.id}
        initialContainerFocus="active"
        unlockLore={false}
        parties={parties}
        characterStates={characterStates}
        characterRecords={charRecords}
      />
    );
    expect(insideContainerHtml).toContain(`data-ghost-occupants="${locHub.id}"`);

    // MapDetailsDrawer across location, container, ghost, and link pair
    const presence = computeVisibleMapPresence({
      locations: allLocations,
      edges: allEdges,
      parties,
      characterStates,
      characterRecords: charRecords,
      activeLocationId: locHub.id,
      unlockLore: false,
    });
    const projected = projectTopologyForDepth(
      null,
      [contCitadel],
      allLocations,
      allEdges,
      locHub.id,
      {}
    );
    const projectedInside = projectTopologyForDepth(
      contCitadel.id,
      [contCitadel],
      allLocations,
      allEdges,
      locKeep.id,
      {}
    );
    const projectedPresence = projectFullMapPresence(presence, {
      visibleLocationIds: new Set(projected.visibleLocations.map((l) => l.id)),
      ghostLocationIds: new Set(
        projectedInside.ghostExternalNodes.map((g) => g.destination.id)
      ),
      supernodes: projected.visibleSupernodes.map((s) => ({
        containerId: s.container.id,
        descendantLocationIds: Object.entries(projected.locationVisibleNodeId ?? {})
          .filter(([, visId]) => visId === s.container.id)
          .map(([locId]) => locId),
      })),
      locationVisibleNodeId: projected.locationVisibleNodeId ?? {},
    });

    const baseDrawerProps = {
      mode: "campaign" as const,
      containers: [contCitadel],
      allLocations,
      dynamicPortalIds: new Set<string>(),
      externalPortals: [],
      containerStats: null,
      depthLabels: CONTAINER_DEPTH_LABELS,
      onClose: vi.fn(),
      onPatchLocation: vi.fn(),
      onPatchContainer: vi.fn(),
      onResetCoordinates: vi.fn(),
      onDrillIntoContainer: vi.fn(),
      parties,
      characterStates,
      characterRecords: charRecords,
      mapPresence: presence,
      projectedPresence,
    };

    const locDrawerHtml = renderToStaticMarkup(
      <MapDetailsDrawer
        {...baseDrawerProps}
        selectedLocation={locMarket}
        selectedContainer={null}
      />
    );
    expect(locDrawerHtml).toContain('data-testid="map-drawer-occupants"');
    expect(locDrawerHtml).toContain("Orin");

    const contDrawerHtml = renderToStaticMarkup(
      <MapDetailsDrawer
        {...baseDrawerProps}
        selectedLocation={null}
        selectedContainer={contCitadel}
        containerStats={{
          descendantLocationCount: 1,
          externalPortalsCount: 1,
          hasActivePlayer: false,
        }}
      />
    );
    expect(contDrawerHtml).toContain('data-testid="map-drawer-occupants"');

    const ghostDrawerHtml = renderToStaticMarkup(
      <MapDetailsDrawer
        {...baseDrawerProps}
        selectedLocation={null}
        selectedContainer={null}
        selectedGhost={projectedInside.ghostExternalNodes[0]}
        selectedGhostEdges={[]}
      />
    );
    expect(ghostDrawerHtml).toContain('data-testid="map-drawer-occupants"');
    expect(ghostDrawerHtml).toContain("Lyra");

    const linkDrawerHtml = renderToStaticMarkup(
      <MapDetailsDrawer
        {...baseDrawerProps}
        selectedLocation={null}
        selectedContainer={null}
        selectedEdgePair={resolveLinkPairForInspector(eHubMarket.id, allEdges)}
      />
    );
    expect(linkDrawerHtml).toContain('data-testid="map-drawer-occupants"');
    expect(linkDrawerHtml).toContain("Runner");
  });

  it("renders clickable Codex pills in campaign mode, keeps hidden/non-campaign/MasterPane static, and masks secret locations", () => {
    const clickableHeaderHtml = renderToStaticMarkup(
      <CharacterLocationPill
        characterId={orin.id}
        characterName={orin.name}
        isPresent={false}
        elsewhereLocationName={locMarket.name}
        mapFocusTarget={{ kind: "location", id: locMarket.id }}
        variant="header"
        isCampaignMode
        onOpenOnMap={vi.fn()}
      />
    );
    expect(clickableHeaderHtml).toContain("codex-location-pill-btn");
    expect(clickableHeaderHtml).toContain("<button");
    expect(clickableHeaderHtml).toContain('aria-label="Show Orin on Map"');

    const transitStateHtml = renderToStaticMarkup(
      <CharacterLocationPill
        characterId={runner.id}
        characterName={runner.name}
        isPresent={false}
        isInTransit
        mapFocusTarget={{
          kind: "transit",
          fromLocationId: locHub.id,
          toLocationId: locMarket.id,
          edgeId: eHubMarket.id,
        }}
        variant="state"
        isCampaignMode
        onOpenOnMap={vi.fn()}
      />
    );
    expect(transitStateHtml).toContain("codex-location-pill-btn");
    expect(transitStateHtml).toContain("In Transit");

    const staticHiddenHtml = renderToStaticMarkup(
      <CharacterLocationPill
        characterId={ghostNpc.id}
        characterName={ghostNpc.name}
        isPresent={false}
        mapFocusTarget={null}
        variant="header"
        isCampaignMode
        onOpenOnMap={vi.fn()}
      />
    );
    expect(staticHiddenHtml).toContain("codex-location-pill-static");
    expect(staticHiddenHtml).not.toContain("<button");

    const staticNonCampaignHtml = renderToStaticMarkup(
      <CharacterLocationPill
        characterId={orin.id}
        characterName={orin.name}
        isPresent={false}
        elsewhereLocationName={locMarket.name}
        mapFocusTarget={{ kind: "location", id: locMarket.id }}
        variant="header"
        isCampaignMode={false}
        onOpenOnMap={vi.fn()}
      />
    );
    expect(staticNonCampaignHtml).toContain("codex-location-pill-static");
    expect(staticNonCampaignHtml).not.toContain("<button");

    // Player Mode masks secret room location name & focus target; GM Mode exposes both
    const playerEntries = buildCampaignCharacterEntries(
      {
        ...bundle,
        visible_locations: allLocations,
        visible_edges: allEdges,
      },
      lyra,
      [lyra, orin, ghostNpc, runner]
    );
    const playerGhostEntry = playerEntries.find((e) => e.record.id === ghostNpc.id)!;
    expect(playerGhostEntry.elsewhereLocationName).toBeUndefined();
    expect(playerGhostEntry.mapFocusTarget).toBeNull();

    const gmEntries = buildCampaignCharacterEntries(
      {
        ...bundle,
        campaign: {
          ...bundle.campaign,
          world_settings: { describe_on_first_visit: true, unlock_lore: true },
        },
        visible_locations: allLocations,
        visible_edges: allEdges,
      },
      lyra,
      [lyra, orin, ghostNpc, runner]
    );
    const gmGhostEntry = gmEntries.find((e) => e.record.id === ghostNpc.id)!;
    expect(gmGhostEntry.elsewhereLocationName).toBe(locSecret.name);
    expect(gmGhostEntry.mapFocusTarget).toEqual({ kind: "location", id: locSecret.id });

    // Both CodexDetailPane render sites (major_characters + global search) render clickable pill; CodexMasterPane stays static
    const orinEntry = playerEntries.find((e) => e.record.id === orin.id)!;
    const majorItems = [
      {
        key: `char:${orin.id}`,
        kind: "character" as const,
        id: orin.id,
        title: orin.name,
        matchTier: 0 as const,
        characterEntry: orinEntry,
      },
    ];
    const searchHits = [
      {
        key: `char:${orin.id}`,
        id: orin.id,
        kind: "character" as const,
        sectionId: "major_characters" as const,
        title: orin.name,
        badgeLabel: "Character",
        badgeClass: "codex-badge--violet",
        matchTier: 1 as const,
        characterEntry: orinEntry,
      },
    ];

    const sharedPaneProps = {
      worldId: "w1",
      loreNodes: [],
      isCampaignMode: true,
      canEditWorldLore: false,
      unlockLore: false,
      revealedLoreIds: [],
      isMutatingLocked: true,
      activeSectionMeta: null,
      globalQuery: "",
      categoryQuery: "",
      selectedEntryKey: `char:${orin.id}`,
      globalMechanicsHits: [],
      editableLoreItems: [],
      visibleLocationFlat: [],
      majorCharacterItems: majorItems,
      pendingWorldLoreTagDrafts: {},
      containers: [contCitadel],
      locations: allLocations,
      visitedContainerIds: [contCitadel.id],
      activeLocationId: locHub.id,
      effectivePersonaTurnState: null,
      resolvedCharacterNameMap: { [orin.id]: orin.name },
      activeBranchTurns: [],
      resolvedPrimaryCharId: lyra.id,
      effectiveLeafTurn: null,
      charFocusTarget: null,
      reclassifiedNotice: null,
      artifactUnlinkNotice: null,
      mobileTopicsSheetOpen: false,
      titleInputRef: { current: null } as unknown as React.RefObject<HTMLInputElement>,
      onMobileBackToList: vi.fn(),
      onOpenMobileTopicsSheet: vi.fn(),
      onOpenMechanicsTopic: vi.fn(),
      onAddLoreEntry: vi.fn(),
      onDismissMoveNotice: vi.fn(),
      onCategoryChange: vi.fn(),
      onFreezeOrder: vi.fn(),
      onClearFreezeOrder: vi.fn(),
      onUpdateLore: vi.fn(),
      onDraftTagsChange: vi.fn(),
      onDuplicateLore: vi.fn(),
      onDeleteLore: vi.fn(),
      onJumpToLoreId: vi.fn(),
      onOpenOnMap: vi.fn(),
      onFocusCharacterOnMap: vi.fn(),
      onEnlargeImage: vi.fn(),
    };

    const detailMajorHtml = renderToStaticMarkup(
      <CodexDetailPane
        {...sharedPaneProps}
        activeSection="major_characters"
        isGlobalSearchMode={false}
        globalSearchHits={[]}
      />
    );
    expect(detailMajorHtml).toContain("codex-location-pill-btn");

    const detailSearchHtml = renderToStaticMarkup(
      <CodexDetailPane
        {...sharedPaneProps}
        activeSection="major_characters"
        isGlobalSearchMode
        globalQuery="Orin"
        globalSearchHits={searchHits}
      />
    );
    expect(detailSearchHtml).toContain("codex-location-pill-btn");

    const masterHtml = renderToStaticMarkup(
      <CodexMasterPane
        activeSection="major_characters"
        activeSectionMeta={null}
        isCampaignMode
        canEditWorldLore={false}
        unlockLore={false}
        activeLocationId={locHub.id}
        isGlobalSearchMode={false}
        globalQuery=""
        categoryQuery=""
        selectedEntryKey={`char:${orin.id}`}
        invalidCountsBySection={{
          history_culture: 0,
          factions_figures: 0,
          items_artifacts: 0,
          rumors_threats: 0,
        }}
        globalSearchHits={[]}
        globalMechanicsHits={[]}
        totalGlobalSearchCount={0}
        editableLoreItems={[]}
        locationRoots={[]}
        effectiveExpandedContainerIds={new Set()}
        allLocationContainerIds={[]}
        majorCharacterItems={majorItems}
        mechanicsRoots={[]}
        effectiveExpandedMechanicsSubcats={new Set()}
        allMechanicsSubcategoryIds={[]}
        artifactUnlinkNotice={null}
        onOpenSection={vi.fn()}
        onChangeCategoryQuery={vi.fn()}
        onClearGlobalSearch={vi.fn()}
        onSearchAllFromCategory={vi.fn()}
        onSetExpandedContainerIds={vi.fn()}
        onSetExpandedMechanicsSubcats={vi.fn()}
        onSelectEntry={vi.fn()}
        onSearchInputKeyDown={vi.fn()}
        onListKeyDown={vi.fn()}
      />
    );
    expect(masterHtml).toContain("Elsewhere");
    expect(masterHtml).not.toContain("codex-location-pill-btn");
  });
});
