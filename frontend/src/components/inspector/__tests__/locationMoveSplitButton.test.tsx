import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  LocationNode,
  NeighborLocationView,
  WorldRecord,
} from "../../../types";
import type { MapMoveController, ResolvedMapMoveAction } from "../../../utils/mapMovementResolver";
import {
  computePortalPosition,
  LocationOverrideButton,
} from "../LocationOverrideButton";
import { InspectorLocationCard } from "../InspectorLocationCard";
import { MiniMapClusterPreview } from "../MiniMapClusterPreview";
import type { MiniMapSlotGroup } from "../miniMapClusters";
import { LocationInspectorForm } from "../../map/drawer/LocationInspectorForm";
import { TopologyDetailsRegion } from "../../map/view/TopologyDetailsRegion";
import { projectTopologyForDepth } from "../../map/topologyProjection";

const LOC_HUB: LocationNode = {
  id: "loc_hub",
  world_id: "w1",
  name: "Hub Plaza",
  summary: "Central square",
  description: "Open square",
  environmental_tags: [],
  is_starting_location: true,
  is_visited: true,
};

const LOC_NORTH: LocationNode = {
  id: "loc_north",
  world_id: "w1",
  name: "North Gate",
  summary: "Gate",
  description: "Iron gate",
  environmental_tags: [],
  is_starting_location: false,
  is_visited: true,
};

const LOC_NEW: LocationNode = {
  id: "new_draft_loc",
  world_id: "w1",
  name: "Draft Room",
  summary: "",
  description: "",
  environmental_tags: [],
  is_starting_location: false,
  is_visited: false,
};

const WORLD: WorldRecord = {
  id: "w1",
  name: "Test World",
  global_rules: {
    genre: "Sci-Fi",
    tone: "Grounded",
    setting_overview: "",
    tech_or_magic_rules: "",
    starting_timestamp: "2026-06-15 10:00",
  },
  locations: [LOC_HUB, LOC_NORTH],
  containers: [],
  edges: [],
  lore_nodes: [],
  media: [],
  created_at: "2026-06-15T10:00:00Z",
};

const NB_BLOCKED: NeighborLocationView & { slot: "N" } = {
  edge_id: "e_hub_north",
  direction_label: "north gate",
  compass_direction: "N",
  distance_meters: 70,
  speed_modifier: 1,
  travel_mode: null,
  is_blocked: true,
  is_secret: false,
  obstacles: [],
  destination: LOC_NORTH,
  slot: "N",
};

const BUNDLE = {
  campaign: {
    id: "camp_1",
    name: "Campaign",
    world_id: "w1",
    character_id: "char_1",
    active_leaf_turn_id: "turn_0",
    world_settings: { unlock_lore: false },
    persona_snapshot: {
      id: "pers_1",
      name: "Player",
      equipped: [],
      inventory: [],
      created_at: "2026-06-15T10:00:00Z",
    },
  },
  active_branch_turns: [],
  all_turn_nodes: [],
  character_states: {},
  character_records: {},
  present_character_ids: [],
  active_location: LOC_HUB,
  neighbor_locations: [NB_BLOCKED],
  visible_locations: [LOC_HUB, LOC_NORTH],
  visible_edges: [],
  containers: [],
  current_world_snapshot: {
    turn_id: "turn_0",
    world_timestamp: "2026-06-15 10:00",
    active_location_id: LOC_HUB.id,
    scene_flags: [],
    visited_location_ids: [LOC_HUB.id, LOC_NORTH.id],
    revealed_edge_ids: [],
    edge_block_overrides: {},
    parties: [],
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

describe("LocationOverrideButton split move+override & map surface integration", () => {
  it("renders split states with independent primary vs caret disabled attributes", () => {
    const fastAction: ResolvedMapMoveAction = {
      kind: "adjacent",
      canExecute: true,
      label: "Go Here",
      compactLabel: "Go",
      icon: "zap",
      tooltip: "Fast move to North Gate",
      canFastMove: true,
      neighbor: NB_BLOCKED,
    };
    const fastHtml = renderToStaticMarkup(
      <LocationOverrideButton
        targetLocationId={LOC_NORTH.id}
        targetLocationName={LOC_NORTH.name}
        coLocatedPartyNpcs={[]}
        onOverride={vi.fn()}
        moveAction={fastAction}
        onExecuteMove={vi.fn()}
        inline
      />
    );
    expect(fastHtml).toContain("location-override-split--inline");
    expect(fastHtml).toContain("location-override-primary--fast");
    expect(fastHtml).toContain("Go Here");
    expect(fastHtml).toContain('aria-label="Override (Teleport) options"');
    expect(fastHtml).not.toContain("Move Scene Here (Override)");

    const travelAction: ResolvedMapMoveAction = {
      kind: "distant_fast_travel",
      canExecute: true,
      label: "Travel Here",
      compactLabel: "Travel",
      etaLabel: "~3m · 2 hops",
      icon: "zap",
      tooltip: "Fast travel",
      fastTravelTargetId: LOC_NORTH.id,
      fastTravelDestinationName: LOC_NORTH.name,
    };
    const travelHtml = renderToStaticMarkup(
      <LocationOverrideButton
        targetLocationId={LOC_NORTH.id}
        targetLocationName={LOC_NORTH.name}
        coLocatedPartyNpcs={[{ id: "c1", name: "Kira" }]}
        onOverride={vi.fn()}
        moveAction={travelAction}
        onExecuteMove={vi.fn()}
      />
    );
    expect(travelHtml).toContain("Travel Here");
    expect(travelHtml).toContain("~3m · 2 hops");

    // Disabled primary keeps Override caret enabled
    const disabledAction: ResolvedMapMoveAction = {
      kind: "disabled",
      canExecute: false,
      label: "Secret Passage",
      compactLabel: "Unavailable",
      icon: "secret",
      isUndiscoveredSecret: true,
      tooltip: "Undiscovered secret passage",
    };
    const disabledHtml = renderToStaticMarkup(
      <LocationOverrideButton
        targetLocationId={LOC_NORTH.id}
        targetLocationName={LOC_NORTH.name}
        coLocatedPartyNpcs={[]}
        disabled={false}
        onOverride={vi.fn()}
        moveAction={disabledAction}
        onExecuteMove={vi.fn()}
      />
    );
    expect(disabledHtml).toMatch(/class="btn btn-secondary location-override-primary"[^>]*disabled=""/);
    expect(disabledHtml).not.toMatch(/class="btn btn-secondary location-override-caret"[^>]*disabled=""/);
  });

  it("renders minimap keyboard attributes, removes right-pane Exits, and shows compact cluster Go + Knock", () => {
    const mapMove: MapMoveController = {
      isMoveBusy: false,
      executeMove: vi.fn(),
      resolveAction: () => ({
        kind: "adjacent",
        canExecute: true,
        label: "Go Here",
        compactLabel: "Go",
        icon: "lock",
        isBlockedCue: true,
        tooltip: "Attempt blocked exit",
        neighbor: NB_BLOCKED,
      }),
    };

    const cardHtml = renderToStaticMarkup(
      <InspectorLocationCard
        bundle={BUNDLE}
        activeLoc={LOC_HUB}
        selectedLocId={LOC_NORTH.id}
        setSelectedLocId={vi.fn()}
        selectedLocation={LOC_NORTH}
        selectedNeighbor={NB_BLOCKED}
        immediateNeighbors={[NB_BLOCKED]}
        miniMapCenter={{ x: 165, y: 118 }}
        miniMapCoords={{
          [LOC_HUB.id]: { x: 165, y: 118 },
          [LOC_NORTH.id]: { x: 165, y: 46, slot: "N" },
        }}
        miniDynamicPortalIds={new Set()}
        containerMap={new Map()}
        activeBreadcrumbChain={[]}
        isOverriding={false}
        mapMove={mapMove}
        onOverrideLocation={vi.fn()}
        handleOverrideClick={vi.fn(async () => {})}
        handleOpenFullMap={vi.fn()}
        onKnockExit={vi.fn()}
      />
    );
    expect(cardHtml).toContain('tabindex="0"');
    expect(cardHtml).toContain('role="button"');
    expect(cardHtml).toContain("Go Here");
    expect(cardHtml).toContain("location-override-primary--blocked");
    expect(cardHtml).not.toContain("exits-toggle");
    expect(cardHtml).not.toContain("exit-pill");

    const group: MiniMapSlotGroup = {
      kind: "cluster",
      slot: "N",
      neighbors: [NB_BLOCKED],
      minDistanceMeters: 70,
      maxDistanceMeters: 70,
      allBlocked: true,
      someBlocked: true,
      allUnvisited: false,
      someUnvisited: false,
      allSameContainer: false,
      anyCrossesContainer: false,
    };
    const clusterHtml = renderToStaticMarkup(
      <MiniMapClusterPreview
        group={group}
        activeLoc={LOC_HUB}
        bundle={BUNDLE}
        miniDynamicPortalIds={new Set()}
        coLocatedPartyNpcs={[]}
        isOverriding={false}
        mapMove={mapMove}
        onOverrideLocation={vi.fn()}
        handleOverrideClick={vi.fn(async () => {})}
        onSelectLocation={vi.fn()}
        handleOpenFullMap={vi.fn()}
        onKnockExit={vi.fn()}
      />
    );
    expect(clusterHtml).toContain("inspector-preview-knock-btn");
    expect(clusterHtml).toContain("Knock on North Gate");
    expect(clusterHtml).toContain(">Go<");
    expect(clusterHtml).toContain('aria-label="Override (Teleport) options"');
  });

  it("gates mobile Full Map peek bar on isSelectedLocSavedInDb and renders split button for saved locations", () => {
    const projectedTopology = projectTopologyForDepth(
      null,
      [],
      [LOC_HUB, LOC_NORTH, LOC_NEW],
      [],
      LOC_HUB.id,
      undefined,
      { mode: "campaign", unlockLore: false, revealedEdgeIds: [] }
    );
    const mapMove: MapMoveController = {
      isMoveBusy: false,
      executeMove: vi.fn(),
      resolveAction: () => ({
        kind: "distant_step",
        canExecute: true,
        label: "Head Toward (via Courtyard)",
        compactLabel: "Via Courtyard",
        icon: "route",
        tooltip: "Takes 1st step",
      }),
    };

    const renderPeek = (selectedLocation: LocationNode) =>
      renderToStaticMarkup(
        <TopologyDetailsRegion
          mode="campaign"
          isMobileViewport
          isMobileSheetExpanded={false}
          setIsMobileSheetExpanded={vi.fn()}
          hasDetailsOpen
          selectedLocation={selectedLocation}
          selectedContainer={null}
          selectedGhost={null}
          selectedGhostEdges={[]}
          selectedEdgePair={null}
          selectedEdgeBundle={null}
          selectedEdgeState={null}
          selectedGhostLocId={null}
          projectedTopology={projectedTopology}
          workingContainers={[]}
          workingLocations={[LOC_HUB, LOC_NORTH, LOC_NEW]}
          workingEdges={[]}
          locationMap={new Map([[LOC_HUB.id, LOC_HUB], [LOC_NORTH.id, LOC_NORTH], [LOC_NEW.id, LOC_NEW]])}
          activeLoc={LOC_HUB}
          baselineSecretEdgeIds={new Set()}
          baselineLocationIds={new Set([LOC_HUB.id, LOC_NORTH.id])}
          baselineContainerIds={new Set()}
          revealedEdgeIds={[]}
          revealedLoreIds={[]}
          revealedPropIds={[]}
          worldArtifactLore={[]}
          usedMapIconKeys={[]}
          worldMedia={WORLD.media ?? []}
          visitedContainerIds={[]}
          parties={[]}
          characterStates={{}}
          characterRecords={{}}
          worldTimestamp={null}
          effectiveMutatingLocked={false}
          unlockLore={false}
          coLocatedPartyNpcs={[]}
          isOverriding={false}
          consistencyReport={{ issues: [], status: "ok" } as never}
          clearAllSelection={vi.fn()}
          patchLocation={vi.fn()}
          patchContainer={vi.fn()}
          handlePatchEdgePair={vi.fn()}
          resetCoordinates={vi.fn()}
          handleResetGhostCoords={vi.fn()}
          handleDeleteEdge={vi.fn()}
          canDeleteEdge={() => ({ allowed: true })}
          selectEdgePair={vi.fn()}
          selectEdgeBundle={vi.fn()}
          handleJumpToContainer={vi.fn()}
          drillIntoContainer={vi.fn()}
          onOverrideLocation={vi.fn()}
          setIconBrowserTarget={vi.fn()}
          canDeleteLocation={() => ({ allowed: true })}
          canDeleteContainer={() => ({ allowed: true })}
          canConvertLocation={() => ({ allowed: true })}
          canMoveOutToParent={() => ({ allowed: true })}
          handleDeleteLocation={vi.fn()}
          handleDeleteContainer={vi.fn()}
          handleSetStartingLocation={vi.fn()}
          handleConvertLocationToContainer={vi.fn()}
          handleMoveOutToParent={vi.fn()}
          mapMove={mapMove}
        />
      );

    const savedPeekHtml = renderPeek(LOC_NORTH);
    expect(savedPeekHtml).toContain("map-mobile-peek-override");
    expect(savedPeekHtml).toContain("Head Toward (via Courtyard)");

    const unsavedPeekHtml = renderPeek(LOC_NEW);
    expect(unsavedPeekHtml).not.toContain("map-mobile-peek-override");
  });

  it("computes upward/clamped portal coordinates and renders LocationInspectorForm split button strictly for saved non-anchor campaign locations", () => {
    expect(
      computePortalPosition(
        { top: 700, bottom: 730, right: 380 },
        "up",
        { width: 390, height: 800 }
      )
    ).toEqual({ bottom: 104, right: 10 });

    // Auto-flips upward near bottom of desktop viewport and clamps horizontally
    expect(
      computePortalPosition(
        { top: 690, bottom: 720, right: 120 },
        "down",
        { width: 800, height: 768 }
      )
    ).toEqual({ bottom: 82, right: 564 });

    const noopWand = {
      isBusy: false,
      error: null,
      clearError: () => {},
      trigger: async () => {},
    } as unknown as Parameters<typeof LocationInspectorForm>[0]["summaryWand"];
    const mapMove: MapMoveController = {
      isMoveBusy: false,
      executeMove: vi.fn(),
      resolveAction: () => ({
        kind: "distant_fast_travel",
        canExecute: true,
        label: "Travel Here",
        compactLabel: "Travel",
        etaLabel: "~4m · 2 hops",
        icon: "zap",
        tooltip: "Fast travel",
      }),
    };

    const savedDrawerHtml = renderToStaticMarkup(
      <LocationInspectorForm
        mode="campaign"
        unlockLore={false}
        selectedLocation={LOC_NORTH}
        containers={[]}
        allLocations={[LOC_HUB, LOC_NORTH]}
        allEdges={[]}
        dynamicPortalIds={new Set()}
        activeLocId={LOC_HUB.id}
        consistencyReport={null}
        coLocatedPartyNpcs={[]}
        isMutatingLocked={false}
        isLocStructuralLocked={false}
        isLocNarrativeLocked={false}
        isLocationSavedInDb
        isSecretOnlyCharStart={false}
        usedIconKeys={[]}
        worldMedia={[]}
        isOverriding={false}
        summaryWand={noopWand}
        descriptionWand={noopWand}
        tagsWand={noopWand}
        onClose={vi.fn()}
        onPatchLocation={vi.fn()}
        onResetCoordinates={vi.fn()}
        onOverrideLocation={vi.fn()}
        mapMove={mapMove}
        onOpenLightbox={vi.fn()}
        footer={null}
      />
    );
    expect(savedDrawerHtml).toContain("Travel Here");
    expect(savedDrawerHtml).toContain("~4m · 2 hops");
    expect(savedDrawerHtml).toContain('aria-label="Override (Teleport) options"');

    const unsavedDrawerHtml = renderToStaticMarkup(
      <LocationInspectorForm
        mode="campaign"
        unlockLore={false}
        selectedLocation={LOC_NEW}
        containers={[]}
        allLocations={[LOC_HUB, LOC_NEW]}
        allEdges={[]}
        dynamicPortalIds={new Set()}
        activeLocId={LOC_HUB.id}
        consistencyReport={null}
        coLocatedPartyNpcs={[]}
        isMutatingLocked={false}
        isLocStructuralLocked={false}
        isLocNarrativeLocked={false}
        isLocationSavedInDb={false}
        isSecretOnlyCharStart={false}
        usedIconKeys={[]}
        worldMedia={[]}
        isOverriding={false}
        summaryWand={noopWand}
        descriptionWand={noopWand}
        tagsWand={noopWand}
        onClose={vi.fn()}
        onPatchLocation={vi.fn()}
        onResetCoordinates={vi.fn()}
        onOverrideLocation={vi.fn()}
        mapMove={mapMove}
        onOpenLightbox={vi.fn()}
        footer={null}
      />
    );
    expect(unsavedDrawerHtml).not.toContain("Travel Here");
    expect(unsavedDrawerHtml).not.toContain("Override (Teleport) options");
  });
});
