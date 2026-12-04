import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { LocationContainer, LocationEdge, LocationNode } from "../../types";
import { computeSecretOnlyCharacterStartIds } from "../map/mapValidation";
import { MapDetailsDrawer } from "../map/MapDetailsDrawer";
import { SpatialTopologyCanvas } from "../map/SpatialTopologyCanvas";
import { projectTopologyForDepth } from "../map/topologyProjection";
import { computeFullMapCoords } from "../SpatialTopologyView";
import { CodexLocationDetail } from "../world/CodexLocationDetail";
import { WorldCodexTab } from "../world/WorldCodexTab";
import { createDraftNpcPartyId } from "../newCampaignHelpers";

function makeSpawnWorldFixture() {
  const containers: LocationContainer[] = [];
  const locations: LocationNode[] = [
    {
      id: "loc_hub",
      world_id: "w_spawn",
      name: "Atrium Hub",
      summary: "Main player arrival hall.",
      description: "Warm light spills across tiled stone.",
      environmental_tags: ["atrium"],
      is_starting_location: true,
      is_character_starting_location: false,
      is_hub: true,
      ui_x: 0,
      ui_y: 0,
    },
    {
      id: "loc_public_spawn",
      world_id: "w_spawn",
      name: "Freight Dock",
      summary: "Public character starting point.",
      description: "Mag-lifts hum along the bay.",
      environmental_tags: ["dock"],
      is_starting_location: false,
      is_character_starting_location: true,
      ui_x: 200,
      ui_y: 0,
    },
    {
      id: "loc_secret_spawn",
      world_id: "w_spawn",
      name: "Smuggler Alcove",
      summary: "Secret-only spawn.",
      description: "Tucked behind a false bulkhead.",
      environmental_tags: ["alcove"],
      is_starting_location: false,
      is_character_starting_location: true,
      ui_x: 0,
      ui_y: 200,
    },
    {
      id: "loc_isolated_spawn",
      world_id: "w_spawn",
      name: "Stranded Bunker",
      summary: "Disconnected bunker.",
      description: "Sealed hatches all around.",
      environmental_tags: ["bunker"],
      is_starting_location: false,
      is_character_starting_location: true,
      ui_x: -200,
      ui_y: 0,
    },
  ];
  const edges: LocationEdge[] = [
    {
      id: "e_hub_dock",
      world_id: "w_spawn",
      from_location_id: "loc_hub",
      to_location_id: "loc_public_spawn",
      direction_label: "East to Freight Dock",
      compass_direction: "E",
      distance_meters: 80,
      speed_modifier: 1,
      obstacles: [],
      is_blocked: false,
      is_secret: false,
    },
    {
      id: "e_dock_hub",
      world_id: "w_spawn",
      from_location_id: "loc_public_spawn",
      to_location_id: "loc_hub",
      direction_label: "West to Atrium Hub",
      compass_direction: "W",
      distance_meters: 80,
      speed_modifier: 1,
      obstacles: [],
      is_blocked: false,
      is_secret: false,
    },
    {
      id: "e_hub_secret",
      world_id: "w_spawn",
      from_location_id: "loc_hub",
      to_location_id: "loc_secret_spawn",
      direction_label: "Concealed Hatch to Alcove",
      compass_direction: "S",
      distance_meters: 30,
      speed_modifier: 1,
      obstacles: [],
      is_blocked: false,
      is_secret: true,
    },
    {
      id: "e_secret_hub",
      world_id: "w_spawn",
      from_location_id: "loc_secret_spawn",
      to_location_id: "loc_hub",
      direction_label: "Back to Atrium Hub",
      compass_direction: "N",
      distance_meters: 30,
      speed_modifier: 1,
      obstacles: [],
      is_blocked: false,
      is_secret: true,
    },
  ];
  return { containers, locations, edges };
}

describe("Starting Locations & Spoiler Gating UI contracts", () => {
  it("computeSecretOnlyCharacterStartIds flags secret-only and unreachable spawns and clears when a non-secret path is added", () => {
    const { locations, edges } = makeSpawnWorldFixture();
    const flagged = computeSecretOnlyCharacterStartIds(locations, edges);

    expect(flagged.has("loc_hub")).toBe(false);
    expect(flagged.has("loc_public_spawn")).toBe(false);
    expect(flagged.has("loc_secret_spawn")).toBe(true);
    expect(flagged.has("loc_isolated_spawn")).toBe(true);

    // Adding a bidirectional public path to Smuggler Alcove clears its warning
    const updatedEdges: LocationEdge[] = [
      ...edges,
      {
        id: "e_dock_alcove_open",
        world_id: "w_spawn",
        from_location_id: "loc_public_spawn",
        to_location_id: "loc_secret_spawn",
        direction_label: "Service Door to Alcove",
        compass_direction: "S",
        distance_meters: 45,
        speed_modifier: 1,
        obstacles: [],
        is_blocked: false,
        is_secret: false,
      },
      {
        id: "e_alcove_dock_open",
        world_id: "w_spawn",
        from_location_id: "loc_secret_spawn",
        to_location_id: "loc_public_spawn",
        direction_label: "Service Door to Freight Dock",
        compass_direction: "N",
        distance_meters: 45,
        speed_modifier: 1,
        obstacles: [],
        is_blocked: false,
        is_secret: false,
      },
    ];
    const cleared = computeSecretOnlyCharacterStartIds(locations, updatedEdges);
    expect(cleared.has("loc_secret_spawn")).toBe(false);
    expect(cleared.has("loc_isolated_spawn")).toBe(true);
  });

  it("gates MapDetailsDrawer toggle, warning, and Character Spawn badge across Editor, Campaign Player, and Campaign GM modes", () => {
    const { containers, locations, edges } = makeSpawnWorldFixture();
    const secretSpawn = locations.find((l) => l.id === "loc_secret_spawn")!;
    const playerStart = locations.find((l) => l.id === "loc_hub")!;

    const baseProps = {
      selectedContainer: null,
      containers,
      allLocations: locations,
      allEdges: edges,
      dynamicPortalIds: new Set<string>(),
      externalPortals: [],
      containerStats: null,
      depthLabels: {
        1: "Building / Landmark",
        2: "District / Zone",
        3: "City / Settlement",
        4: "Region / Planet / Realm",
      } as Record<1 | 2 | 3 | 4, string>,
      onClose: () => {},
      onPatchLocation: () => {},
      onPatchContainer: () => {},
      onResetCoordinates: () => {},
      onDrillIntoContainer: () => {},
    };

    // 1. World Editor on secret-only spawn: toggle + secret warning + Character Spawn header badge
    const editorSecretHtml = renderToStaticMarkup(
      <MapDetailsDrawer
        {...baseProps}
        mode="editor"
        selectedLocation={secretSpawn}
      />
    );
    expect(editorSecretHtml).toContain("Character Starting Location");
    expect(editorSecretHtml).toContain("Character Spawn");
    expect(editorSecretHtml).toContain(
      "This Character Starting Location is unreachable or only reachable via secret passages"
    );

    // World Editor on player start: mutual-exclusivity disables Character Starting Location toggle
    const editorHubHtml = renderToStaticMarkup(
      <MapDetailsDrawer
        {...baseProps}
        mode="editor"
        selectedLocation={playerStart}
      />
    );
    expect(editorHubHtml).toContain("Character Starting Location");
    expect(editorHubHtml).toContain("disabled");

    // 2. Campaign Player Mode (unlockLore=false): hides toggle, warning, and Character Spawn badge
    const playerModeHtml = renderToStaticMarkup(
      <MapDetailsDrawer
        {...baseProps}
        mode="campaign"
        unlockLore={false}
        selectedLocation={secretSpawn}
      />
    );
    expect(playerModeHtml).not.toContain("Character Starting Location");
    expect(playerModeHtml).not.toContain("Character Spawn");
    expect(playerModeHtml).not.toContain("only reachable via secret passages");

    // 3. Campaign GM Mode (unlockLore=true): shows Character Spawn header badge, still hides editor-only toggle & authoring warning
    const gmModeHtml = renderToStaticMarkup(
      <MapDetailsDrawer
        {...baseProps}
        mode="campaign"
        unlockLore={true}
        selectedLocation={secretSpawn}
      />
    );
    expect(gmModeHtml).toContain("Character Spawn");
    expect(gmModeHtml).not.toContain("Character Starting Location");
    expect(gmModeHtml).not.toContain("only reachable via secret passages");
  });

  it("gates SpatialTopologyCanvas Character Spawn SVG badge across Editor, Player, and GM modes", () => {
    const { containers, locations, edges } = makeSpawnWorldFixture();
    const coords = computeFullMapCoords(locations, edges, "loc_hub");

    const renderCanvas = (mode: "editor" | "campaign", unlockLore: boolean) => {
      const projectedTopology = projectTopologyForDepth(
        null,
        containers,
        locations,
        edges,
        "loc_hub",
        undefined,
        { mode, unlockLore, revealedEdgeIds: [] }
      );
      return renderToStaticMarkup(
        <SpatialTopologyCanvas
          svgRef={{ current: null }}
          canvasWrapRef={{ current: null }}
          viewportGroupRef={{ current: null }}
          panDragRef={{
            current: {
              active: false,
              moved: false,
              button: 0,
              startClientX: 0,
              startClientY: 0,
              origPanX: 0,
              origPanY: 0,
            },
          }}
          mode={mode}
          unlockLore={unlockLore}
          zoom={1}
          setZoom={() => {}}
          pan={{ x: 0, y: 0 }}
          setPan={() => {}}
          nodeDrag={null}
          setNodeDrag={() => {}}
          linkDrag={null}
          setLinkDrag={() => {}}
          hoveredNodeKey={null}
          setHoveredNodeKey={() => {}}
          projectedTopology={projectedTopology}
          fullMapCoords={coords}
          selectedContainer={null}
          selectedLocation={null}
          activeLoc={locations[0]}
          activeNeighborIds={new Set()}
          unreachableSet={new Set()}
          occupiedSlotsByLocId={new Map()}
          isMutatingLocked={false}
          inlineEdgeEdit={null}
          setInlineEdgeEdit={() => {}}
          statusNotice={null}
          setStatusNotice={() => {}}
          setSelectedLocId={() => {}}
          setSelectedContainerId={() => {}}
          setContextMenu={() => {}}
          openContextMenuAt={() => {}}
          handleUpdateEdgeDistance={() => {}}
          handleDeleteEdge={() => {}}
          handleDeleteEdgeGroup={() => {}}
          drillIntoContainer={() => {}}
        />
      );
    };

    expect(renderCanvas("editor", false)).toContain('data-badge="character-spawn"');
    expect(renderCanvas("campaign", true)).not.toContain('data-badge="character-spawn"');
    expect(renderCanvas("campaign", false)).not.toContain('data-badge="character-spawn"');
  });

  it("gates WorldCodexTab and CodexLocationDetail Character Spawn badges by !isCampaignMode || unlockLore", () => {
    const { containers, locations } = makeSpawnWorldFixture();
    const dockLoc = locations.find((l) => l.id === "loc_public_spawn")!;

    // CodexLocationDetail: World Editor, GM Mode, Player Mode
    const detailEditor = renderToStaticMarkup(
      <CodexLocationDetail
        kind="location"
        location={dockLoc}
        containers={containers}
        locations={locations}
        visitedContainerIds={[]}
        activeLocationId="loc_hub"
        isCampaignMode={false}
        onOpenOnMap={() => {}}
        onEnlargeImage={() => {}}
      />
    );
    const detailGm = renderToStaticMarkup(
      <CodexLocationDetail
        kind="location"
        location={dockLoc}
        containers={containers}
        locations={locations}
        visitedContainerIds={[]}
        activeLocationId="loc_hub"
        isCampaignMode={true}
        unlockLore={true}
        onOpenOnMap={() => {}}
        onEnlargeImage={() => {}}
      />
    );
    const detailPlayer = renderToStaticMarkup(
      <CodexLocationDetail
        kind="location"
        location={dockLoc}
        containers={containers}
        locations={locations}
        visitedContainerIds={[]}
        activeLocationId="loc_hub"
        isCampaignMode={true}
        unlockLore={false}
        onOpenOnMap={() => {}}
        onEnlargeImage={() => {}}
      />
    );

    expect(detailEditor).toContain("Character Spawn");
    expect(detailGm).toContain("Character Spawn");
    expect(detailPlayer).not.toContain("Character Spawn");

    // WorldCodexTab tree: World Editor, GM Mode, Player Mode
    const treeEditor = renderToStaticMarkup(
      <WorldCodexTab
        worldId="w_spawn"
        isActive={true}
        isCampaignMode={false}
        loreNodes={[]}
        pendingWorldLoreTagDrafts={{}}
        containers={containers}
        locations={locations}
        visitedContainerIds={[]}
        activeLocationId="loc_hub"
        initialSection="locations"
        onUpdateLoreNodes={() => {}}
        onUpdatePendingTagDrafts={() => {}}
        onMarkDirty={() => {}}
        onOpenOnMap={() => {}}
      />
    );
    const treeGm = renderToStaticMarkup(
      <WorldCodexTab
        worldId="w_spawn"
        isActive={true}
        isCampaignMode={true}
        unlockLore={true}
        loreNodes={[]}
        pendingWorldLoreTagDrafts={{}}
        containers={containers}
        locations={locations}
        visitedContainerIds={[]}
        activeLocationId="loc_hub"
        initialSection="locations"
        onUpdateLoreNodes={() => {}}
        onUpdatePendingTagDrafts={() => {}}
        onMarkDirty={() => {}}
        onOpenOnMap={() => {}}
      />
    );
    const treePlayer = renderToStaticMarkup(
      <WorldCodexTab
        worldId="w_spawn"
        isActive={true}
        isCampaignMode={true}
        unlockLore={false}
        loreNodes={[]}
        pendingWorldLoreTagDrafts={{}}
        containers={containers}
        locations={locations}
        visitedContainerIds={[]}
        activeLocationId="loc_hub"
        initialSection="locations"
        onUpdateLoreNodes={() => {}}
        onUpdatePendingTagDrafts={() => {}}
        onMarkDirty={() => {}}
        onOpenOnMap={() => {}}
      />
    );

    expect(treeEditor).toContain("Character Spawn");
    expect(treeGm).toContain("Character Spawn");
    expect(treePlayer).not.toContain("Character Spawn");
  });

  it("generates deterministic, distinct draft NPC party IDs across rapid sequential calls", () => {
    const id1 = createDraftNpcPartyId(1, 1700000000000);
    const id2 = createDraftNpcPartyId(2, 1700000000000);
    expect(id1).toBe("draft_npc_1700000000000_1");
    expect(id2).toBe("draft_npc_1700000000000_2");
    expect(id1).not.toBe(id2);

    // Invalid seq or non-finite timestamp fallbacks
    expect(createDraftNpcPartyId(0, 1700000000000)).toBe("draft_npc_1700000000000_1");
    expect(createDraftNpcPartyId(-3, 1700000000000)).toBe("draft_npc_1700000000000_1");
    expect(createDraftNpcPartyId(1.5, 1700000000000)).toBe("draft_npc_1700000000000_1");
    const nanFallback = createDraftNpcPartyId(2, Number.NaN);
    expect(nanFallback).toMatch(/^draft_npc_\d+_2$/);
  });
});
