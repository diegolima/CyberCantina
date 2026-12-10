import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CampaignStateBundle,
  CompassDirection,
  LocationContainer,
  LocationNode,
  NeighborLocationView,
} from "../../../types";
import { computeMinimapHoverHighlight, type VisibleMapPresenceModel } from "../../../utils/mapPresence";
import { COMPASS_ANGLES } from "../../SpatialTopologyView";
import { InspectorLocationCard } from "../InspectorLocationCard";
import {
  buildAllImmediateNeighbors,
  buildMiniMapSlotGroups,
  formatSlotDistanceSummary,
} from "../miniMapClusters";
import { MINI_MAP_CENTER, MINI_MAP_RX, MINI_MAP_RY } from "../miniMapGeometry";

function makeLoc(id: string, name: string, container_id: string | null = null): LocationNode {
  return {
    id,
    world_id: "w1",
    container_id,
    name,
    summary: name,
    description: `${name} description`,
    environmental_tags: [],
    is_starting_location: id === "hub",
  };
}

function makeNeighbor(
  edge_id: string,
  destination: LocationNode,
  compass_direction: CompassDirection,
  distance_meters: number,
  extra: Partial<NeighborLocationView> = {}
): NeighborLocationView {
  return {
    edge_id,
    direction_label: `Via ${destination.name}`,
    compass_direction,
    distance_meters,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
    destination,
    ...extra,
  };
}

function makeBundle(active: LocationNode, neighbors: NeighborLocationView[]): CampaignStateBundle {
  const allLocs = [active, ...neighbors.map((n) => n.destination)];
  return {
    campaign: {
      id: "camp_1",
      world_id: "w1",
      character_id: "c1",
      name: "Cluster Test",
      current_branch_id: "main",
      world_settings: { describe_on_first_visit: false },
      created_at: "2026-01-01T00:00:00Z",
    } as unknown as CampaignStateBundle["campaign"],
    active_location: active,
    visible_locations: allLocs,
    neighbor_locations: neighbors,
    visible_edges: [],
    current_world_snapshot: {
      visited_location_ids: allLocs.map((l) => l.id),
      revealed_edge_ids: [],
    } as unknown as CampaignStateBundle["current_world_snapshot"],
  } as unknown as CampaignStateBundle;
}

describe("Inspector Minimap Cluster Nodes", () => {
  const contInside: LocationContainer = {
    id: "cont_hall",
    world_id: "w1",
    parent_container_id: null,
    depth: 1,
    name: "Manor Hall",
    description: "Main hall",
    environmental_tags: [],
  };
  const contMap = new Map<string, LocationContainer>([[contInside.id, contInside]]);

  const active = makeLoc("hub", "Central Crossing", "cont_hall");
  // 9 exits total (exceeds 8-slot cap), with 3 exits sharing SW (2 inside cont_hall, 1 outside)
  const rawNeighbors: NeighborLocationView[] = [
    makeNeighbor("e_n", makeLoc("n1", "North Wing", "cont_hall"), "N", 20),
    makeNeighbor("e_ne", makeLoc("ne1", "Sunroom", "cont_hall"), "NE", 15),
    makeNeighbor("e_e", makeLoc("e1", "East Study", "cont_hall"), "E", 12),
    makeNeighbor("e_se", makeLoc("se1", "Courtyard", null), "SE", 30),
    makeNeighbor("e_s", makeLoc("s1", "Cellar Stairs", "cont_hall"), "S", 18),
    makeNeighbor("e_w", makeLoc("w1", "West Gallery", "cont_hall"), "W", 22),
    makeNeighbor("e_sw1", makeLoc("sw1", "Hedge Alley", null), "SW", 45),
    makeNeighbor("e_sw2", makeLoc("sw2", "Side Vestibule", "cont_hall"), "SW", 10),
    makeNeighbor("e_sw3", makeLoc("sw3", "Service Pantry", "cont_hall"), "SW", 25),
  ];

  const immediate = buildAllImmediateNeighbors(rawNeighbors, active.id);
  const slotGroups = buildMiniMapSlotGroups({
    activeLoc: active,
    neighbors: immediate,
    containerMap: contMap,
  });

  const miniMapCoords: Record<string, { x: number; y: number; slot?: CompassDirection }> = {
    [active.id]: { x: MINI_MAP_CENTER.x, y: MINI_MAP_CENTER.y },
  };
  for (const nb of immediate) {
    const a = COMPASS_ANGLES[nb.slot];
    miniMapCoords[nb.destination.id] = {
      x: Math.round(MINI_MAP_CENTER.x + Math.cos(a) * MINI_MAP_RX),
      y: Math.round(MINI_MAP_CENTER.y + Math.sin(a) * MINI_MAP_RY),
      slot: nb.slot,
    };
  }

  it("groups >8 exits onto compass slots without truncation and marks mixed-container clusters accurately", () => {
    expect(immediate).toHaveLength(9);
    expect(slotGroups).toHaveLength(7);

    const swGroup = slotGroups.find((g) => g.slot === "SW");
    expect(swGroup).toBeDefined();
    expect(swGroup?.kind).toBe("cluster");
    expect(swGroup?.neighbors).toHaveLength(3);
    expect(swGroup?.minDistanceMeters).toBe(10);
    expect(swGroup?.maxDistanceMeters).toBe(45);
    expect(formatSlotDistanceSummary(swGroup!)).toBe("SW · 10m–45m");
    // SW mixes cont_hall interior rooms + outside Hedge Alley -> boundary ticks, NOT indoor envelope
    expect(swGroup?.allSameContainer).toBe(false);
    expect(swGroup?.anyCrossesContainer).toBe(true);

    const nGroup = slotGroups.find((g) => g.slot === "N");
    expect(nGroup?.kind).toBe("single");
    expect(nGroup?.allSameContainer).toBe(true);
    expect(nGroup?.anyCrossesContainer).toBe(false);
  });

  it("renders cluster SVG node, merged stationary/transit presence, hover highlight on 9th exit, and preview card even with showExits=false", () => {
    const presence: VisibleMapPresenceModel = {
      playerReachableIds: null,
      visibleEdges: [],
      hiddenCharacterIds: new Set(),
      visibleStationaryLocationByCharId: { npc_sw3: "sw3" },
      stationaryByLocationId: {
        sw3: [
          {
            id: "npc_sw3",
            name: "Lyra",
            locationId: "sw3",
            inTransit: false,
          },
        ],
      },
      visibleTransitUnits: [],
      visibleTransitByCharId: {},
      transitBucketsByPairKey: {
        "hub|sw1": {
          pairKey: "hub|sw1",
          nodeAId: "hub",
          nodeBId: "sw1",
          units: [
            {
              unitKind: "solo",
              unitId: "npc_walk",
              unitLabel: "Garrick",
              memberIds: ["npc_walk"],
              memberNames: ["Garrick"],
              fromId: "hub",
              toId: "sw1",
              pairKey: "hub|sw1",
              summaryLabel: "Garrick",
            },
          ],
          occupantCount: 1,
          isGroup: false,
          tooltip: "In transit: Garrick",
        },
      },
    };

    const hoverHighlight = computeMinimapHoverHighlight({
      hoveredCharacterId: "npc_sw3",
      activeLocationId: active.id,
      neighborIds: immediate.map((n) => n.destination.id),
      presence,
    });
    expect(hoverHighlight).toEqual({ kind: "node", locationId: "sw3" });

    const html = renderToStaticMarkup(
      <InspectorLocationCard
        bundle={makeBundle(active, rawNeighbors)}
        activeLoc={active}
        selectedLocId=""
        setSelectedLocId={() => {}}
        selectedLocation={active}
        selectedNeighbor={undefined}
        immediateNeighbors={immediate}
        miniMapSlots={slotGroups}
        selectedClusterSlot="SW"
        onSelectClusterSlot={() => {}}
        miniMapCenter={MINI_MAP_CENTER}
        miniMapCoords={miniMapCoords}
        miniDynamicPortalIds={new Set()}
        containerMap={contMap}
        activeBreadcrumbChain={[contInside]}
        showExits={false}
        setShowExits={() => {}}
        isOverriding={false}
        onOverrideLocation={async () => {}}
        handleOverrideClick={async () => {}}
        handleOpenFullMap={() => {}}
        mapPresence={presence}
        hoverHighlight={hoverHighlight}
      />
    );

    expect(html).toContain('data-minimap-cluster="SW"');
    expect(html).toContain("3 locations");
    expect(html).toContain("SW · 10m–45m");
    expect(html).toContain("Exits (9)");
    expect(html).toContain('data-minimap-occupants="cluster:SW"');
    expect(html).toContain('data-minimap-transit="cluster:SW"');
    expect(html).toContain("minimap-hover-highlight-ring");
    // Preview card renders all 3 SW destinations even when showExits={false}
    expect(html).toContain('data-minimap-cluster-preview="SW"');
    expect(html).toContain("[SW] · 3 Exits");
    expect(html).toContain("Hedge Alley");
    expect(html).toContain("Side Vestibule");
    expect(html).toContain("Service Pantry");
    expect(html).toContain("Lyra");
  });

  it("merges multi-room cluster stationary/transit badges, resolves route-to 9th+ exits, and distinguishes all-same-container & blocked states", () => {
    const mergedPresence: VisibleMapPresenceModel = {
      playerReachableIds: null,
      visibleEdges: [],
      hiddenCharacterIds: new Set(),
      visibleStationaryLocationByCharId: {
        npc_1: "sw3",
        npc_2: "sw1",
        npc_far: "remote_room",
      },
      stationaryByLocationId: {
        sw3: [{ id: "npc_1", name: "Lyra", locationId: "sw3", inTransit: false }],
        sw1: [{ id: "npc_2", name: "Marcus", locationId: "sw1", inTransit: false }],
      },
      visibleTransitUnits: [],
      visibleTransitByCharId: {},
      transitBucketsByPairKey: {
        "hub|sw1": {
          pairKey: "hub|sw1",
          nodeAId: "hub",
          nodeBId: "sw1",
          units: [
            {
              unitKind: "solo",
              unitId: "npc_t1",
              unitLabel: "Garrick",
              memberIds: ["npc_t1"],
              memberNames: ["Garrick"],
              fromId: "hub",
              toId: "sw1",
              pairKey: "hub|sw1",
              summaryLabel: "Garrick",
            },
          ],
          occupantCount: 1,
          isGroup: false,
          tooltip: "In transit: Garrick",
        },
        "hub|sw2": {
          pairKey: "hub|sw2",
          nodeAId: "hub",
          nodeBId: "sw2",
          units: [
            {
              unitKind: "solo",
              unitId: "npc_t2",
              unitLabel: "Sera",
              memberIds: ["npc_t2"],
              memberNames: ["Sera"],
              fromId: "hub",
              toId: "sw2",
              pairKey: "hub|sw2",
              summaryLabel: "Sera",
            },
          ],
          occupantCount: 1,
          isGroup: false,
          tooltip: "In transit: Sera",
        },
      },
    };

    const swRouteHtml = renderToStaticMarkup(
      <InspectorLocationCard
        bundle={makeBundle(active, rawNeighbors)}
        activeLoc={active}
        selectedLocId=""
        setSelectedLocId={() => {}}
        selectedLocation={active}
        selectedNeighbor={undefined}
        immediateNeighbors={immediate}
        miniMapSlots={slotGroups}
        miniMapCenter={MINI_MAP_CENTER}
        miniMapCoords={miniMapCoords}
        miniDynamicPortalIds={new Set()}
        containerMap={contMap}
        activeBreadcrumbChain={[contInside]}
        showExits={false}
        setShowExits={() => {}}
        isOverriding={false}
        handleOverrideClick={async () => {}}
        handleOpenFullMap={() => {}}
        mapPresence={mergedPresence}
        hoverHighlight={{ kind: "route-to", firstHopNeighborId: "sw3", hopCount: 2 }}
      />
    );
    expect(swRouteHtml).toContain('data-minimap-occupants="cluster:SW"');
    expect(swRouteHtml).toContain('data-occupant-kind="group"');
    expect(swRouteHtml).toContain("Occupants (2): Marcus (Hedge Alley); Lyra (Service Pantry)");
    expect(swRouteHtml).toContain('data-minimap-transit="cluster:SW"');
    expect(swRouteHtml).toContain("In transit (2): Garrick; Sera");
    expect(swRouteHtml).toContain('data-minimap-route-to="sw3"');

    // All-same-container + all-blocked vs partially-blocked cluster rays
    const interiorCluster = [
      makeNeighbor("i1", makeLoc("a1", "Room A", "cont_hall"), "SW", 10, { is_blocked: true }),
      makeNeighbor("i2", makeLoc("a2", "Room B", "cont_hall"), "SW", 20, { is_blocked: false }),
    ];
    const partialGroups = buildMiniMapSlotGroups({
      activeLoc: active,
      neighbors: buildAllImmediateNeighbors(interiorCluster, active.id),
      containerMap: contMap,
    });
    expect(partialGroups[0].allSameContainer).toBe(true);
    expect(partialGroups[0].allBlocked).toBe(false);
    expect(partialGroups[0].someBlocked).toBe(true);

    const partialHtml = renderToStaticMarkup(
      <InspectorLocationCard
        bundle={makeBundle(active, interiorCluster)}
        activeLoc={active}
        selectedLocId={active.id}
        setSelectedLocId={() => {}}
        selectedLocation={active}
        selectedNeighbor={undefined}
        immediateNeighbors={buildAllImmediateNeighbors(interiorCluster, active.id)}
        miniMapSlots={partialGroups}
        miniMapCenter={MINI_MAP_CENTER}
        miniMapCoords={{ hub: MINI_MAP_CENTER, a1: { x: 80, y: 180 }, a2: { x: 80, y: 180 } }}
        miniDynamicPortalIds={new Set()}
        containerMap={contMap}
        activeBreadcrumbChain={[contInside]}
        showExits={false}
        setShowExits={() => {}}
        isOverriding={false}
        handleOverrideClick={async () => {}}
        handleOpenFullMap={() => {}}
      />
    );
    expect(partialHtml).toContain('stroke-dasharray="4 2"');
    expect(partialHtml).toContain('stroke="#06b6d4"');

    const allBlocked = interiorCluster.map((n) => ({ ...n, is_blocked: true }));
    const blockedGroups = buildMiniMapSlotGroups({
      activeLoc: active,
      neighbors: buildAllImmediateNeighbors(allBlocked, active.id),
      containerMap: contMap,
    });
    const blockedHtml = renderToStaticMarkup(
      <InspectorLocationCard
        bundle={makeBundle(active, allBlocked)}
        activeLoc={active}
        selectedLocId={active.id}
        setSelectedLocId={() => {}}
        selectedLocation={active}
        selectedNeighbor={undefined}
        immediateNeighbors={buildAllImmediateNeighbors(allBlocked, active.id)}
        miniMapSlots={blockedGroups}
        miniMapCenter={MINI_MAP_CENTER}
        miniMapCoords={{ hub: MINI_MAP_CENTER, a1: { x: 80, y: 180 }, a2: { x: 80, y: 180 } }}
        miniDynamicPortalIds={new Set()}
        containerMap={contMap}
        activeBreadcrumbChain={[contInside]}
        showExits={false}
        setShowExits={() => {}}
        isOverriding={false}
        handleOverrideClick={async () => {}}
        handleOpenFullMap={() => {}}
      />
    );
    expect(blockedHtml).toContain('stroke="#fb7185"');
    expect(blockedHtml).toContain('stroke-dasharray="4 3"');
  });
});
