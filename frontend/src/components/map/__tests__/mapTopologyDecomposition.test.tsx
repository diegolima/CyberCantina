import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import mapIconBrowserSource from "../dialogs/MapIconBrowserModal.tsx?raw";
import groupIntoContainerSource from "../dialogs/GroupIntoContainerModal.tsx?raw";
import emptyCanvasCreateSource from "../dialogs/EmptyCanvasCreateModal.tsx?raw";
import mapLinkInspectorSource from "../MapLinkInspectorSection.tsx?raw";
import topologyProjectionsSource from "../view/useTopologyViewProjections.ts?raw";
import type { LocationContainer, LocationEdge, LocationNode } from "../../../types";
import {
  SpatialTopologyView,
  COMPASS_ANGLES,
  COMPASS_ORDER,
  CONTAINER_DEPTH_LABELS,
  OPPOSITE_COMPASS,
  buildContainerBreadcrumbChain,
  computeDynamicPortalIds,
  computeFullMapCoords,
  computeGhostNodeCoords,
  computePromotionCandidates,
  computeScopedAutoLayout,
  computeViewportFitForCoords,
  inferCompassDirection,
  pickCompassSlot,
  projectTopologyForDepth,
  resolveInitialMapFocus,
} from "../../SpatialTopologyView";
import {
  MAP_CONFIRM_NOTICE_AUTO_DISMISS_MS,
  applyStatusNoticeAction,
  classifyMapStatusNotice,
  resolveNoticeOnDirtyTransition,
} from "../view";
import { MapDetailsDrawer } from "../MapDetailsDrawer";
import {
  EmptyCanvasCreateModal,
  GroupIntoContainerModal,
  MapContextMenu,
  MapIconBrowserModal,
  StandaloneContainerCreateModal,
} from "../MapDialogs";
import { SpatialTopologyCanvas } from "../SpatialTopologyCanvas";
import { CanvasEdgeQuickDeleteLayer } from "../canvas/CanvasEdgesLayer";
import { buildRenderedEdgeModels } from "../canvas/canvasTypes";
import {
  COMPASS_UNIT_VECTORS,
  isValidSpatialAnchor as isValidAnchorFromTypes,
  vectorToCompass as vectorToCompassFromTypes,
} from "../consistency/typesAndAnchors";
import {
  analyzeSpatialConsistency as analyzeFromDiagnostics,
  analyzeWorldConsistencySummary as analyzeWorldFromDiagnostics,
  suggestExistingLinkGeometry as suggestFromDiagnostics,
} from "../consistency/diagnosticsAndGeometry";
import {
  applyAdjustmentsToEdges,
  applyEdgePairPatchToEdges,
  buildBidirectionalEdgePair,
  canDeleteEdgePure,
  reassignEdgeCompassSlot,
  resolveNodeConnectionEndpoint,
} from "../mutations/edgeSnapshotOps";
import {
  analyzeSpatialConsistency,
  analyzeWorldConsistencySummary,
  COMPASS_UNIT_VECTORS as FACADE_COMPASS_VECTORS,
  isValidSpatialAnchor,
  suggestExistingLinkGeometry,
  vectorToCompass,
} from "../spatialConsistency";
import {
  canConvertLocationPure,
  canDeleteContainerPure,
  canDeleteLocationPure,
  canMoveOutToParentPure,
  computeGroupIntoContainerSnapshot,
  computeLocationToContainerSnapshot,
  computeMoveOutSnapshot,
  sanitizeSnapshotAnchors,
} from "../topologySnapshotOps";

const mkCont = (
  id: string,
  name: string,
  depth: 1 | 2 | 3 | 4 = 1,
  parent_container_id: string | null = null,
  extra: Partial<LocationContainer> = {}
): LocationContainer => ({
  id,
  world_id: "w1",
  parent_container_id,
  depth,
  name,
  description: `${name} description`,
  environmental_tags: [],
  ...extra,
});

const mkLoc = (
  id: string,
  name: string,
  container_id: string | null = null,
  extra: Partial<LocationNode> = {}
): LocationNode => ({
  id,
  world_id: "w1",
  container_id,
  name,
  summary: `${name} summary`,
  description: `${name} body`,
  environmental_tags: [],
  is_starting_location: false,
  ...extra,
});

const mkEdge = (
  id: string,
  from_location_id: string,
  to_location_id: string,
  compass_direction: "N" | "S" | "E" | "W" = "E",
  distance_meters = 80,
  extra: Partial<LocationEdge> = {}
): LocationEdge => ({
  id,
  world_id: "w1",
  from_location_id,
  to_location_id,
  direction_label: `To ${to_location_id}`,
  compass_direction,
  distance_meters,
  speed_modifier: 1,
  travel_mode: null,
  obstacles: [],
  is_blocked: false,
  is_secret: false,
  distance_mode: "flexible",
  is_vertical: false,
  ...extra,
});

describe("Map Topology Editor decomposition parity & invariants", () => {
  it("preserves all SpatialTopologyView re-exports from topologyProjection and mapAutoLayout", () => {
    const exported = [
      COMPASS_ANGLES,
      COMPASS_ORDER,
      CONTAINER_DEPTH_LABELS,
      OPPOSITE_COMPASS,
      buildContainerBreadcrumbChain,
      computeDynamicPortalIds,
      computeFullMapCoords,
      computeGhostNodeCoords,
      computePromotionCandidates,
      computeScopedAutoLayout,
      computeViewportFitForCoords,
      inferCompassDirection,
      pickCompassSlot,
      projectTopologyForDepth,
      resolveInitialMapFocus,
    ];
    for (const entry of exported) {
      expect(entry).toBeDefined();
    }
  });

  it("maintains spatialConsistency facade identity with consistency submodules", () => {
    expect(analyzeSpatialConsistency).toBe(analyzeFromDiagnostics);
    expect(analyzeWorldConsistencySummary).toBe(analyzeWorldFromDiagnostics);
    expect(suggestExistingLinkGeometry).toBe(suggestFromDiagnostics);
    expect(FACADE_COMPASS_VECTORS).toBe(COMPASS_UNIT_VECTORS);
    expect(isValidSpatialAnchor).toBe(isValidAnchorFromTypes);
    expect(vectorToCompass).toBe(vectorToCompassFromTypes);

    const l1 = mkLoc("l1", "Plaza", null, { is_starting_location: true, ui_x: 0, ui_y: 0 });
    const l2 = mkLoc("l2", "Alley", null, { ui_x: 160, ui_y: 0 });
    const e1 = mkEdge("e1", "l1", "l2", "E", 80);
    const report = analyzeSpatialConsistency({
      scopeContainerId: null,
      containers: [],
      locations: [l1, l2],
      edges: [e1],
      options: { mode: "editor", unlockLore: true, revealedEdgeIds: [] },
    });
    expect(report.scopeContainerId).toBeNull();
    const summary = analyzeWorldConsistencySummary({
      containers: [],
      locations: [l1, l2],
      edges: [e1],
      options: { mode: "editor", unlockLore: true, revealedEdgeIds: [] },
    });
    expect(summary.totalErrors).toBe(0);
  });

  it("runs pure topologySnapshotOps helpers accurately", () => {
    const c1 = mkCont("c1", "District", 1);
    const l1 = mkLoc("l1", "Plaza", null, { is_starting_location: true, ui_x: 0, ui_y: 0 });
    const l2 = mkLoc("l2", "Vault", "c1", { ui_x: 100, ui_y: 0 });
    const locMap = new Map([l1, l2].map((l) => [l.id, l]));

    expect(
      canDeleteLocationPure({
        locId: "l1",
        mode: "editor",
        workingLocations: [l1, l2],
        locationMap: locMap,
      }).allowed
    ).toBe(false);
    expect(
      canDeleteContainerPure({
        contId: "c1",
        mode: "campaign",
        baselineContainerIds: new Set(["c1"]),
        workingContainers: [c1],
        workingLocations: [l1, l2],
      }).allowed
    ).toBe(false);
    expect(
      canConvertLocationPure({
        locId: "l1",
        locationMap: locMap,
        containerMap: new Map([[c1.id, c1]]),
      }).allowed
    ).toBe(true);
    expect(
      canConvertLocationPure({
        locId: "l2",
        locationMap: locMap,
        containerMap: new Map([[c1.id, c1]]),
      }).allowed
    ).toBe(false);
    expect(
      canMoveOutToParentPure({
        kind: "location",
        id: "l2",
        mode: "editor",
        workingContainers: [c1],
        workingLocations: [l1, l2],
        propContainers: [c1],
        propLocations: [l1, l2],
        locationMap: locMap,
        containerMap: new Map([[c1.id, c1]]),
      }).allowed
    ).toBe(true);

    const moved = computeMoveOutSnapshot({
      draggedKind: "location",
      draggedId: "l2",
      targetContainerId: null,
      workingContainers: [c1],
      workingLocations: [l1, l2],
      workingEdges: [],
    });
    expect(moved.locations.find((l) => l.id === "l2")?.container_id).toBeNull();

    const l2Root = { ...l2, container_id: null };
    const grouped = computeGroupIntoContainerSnapshot({
      worldId: "w1",
      containerName: "Cluster",
      draggedLoc: l2Root,
      targetLoc: l1,
      parentContainerId: null,
      targetPt: { x: 0, y: 0 },
      workingContainers: [c1],
      workingLocations: [l1, l2Root],
      workingEdges: [],
    });
    expect(grouped.snapshot.containers.find((c) => c.id === grouped.contId)?.name).toBe("Cluster");
    expect(
      grouped.snapshot.locations.filter((l) => l.container_id === grouped.contId)
    ).toHaveLength(2);

    const converted = computeLocationToContainerSnapshot({
      loc: l2Root,
      worldId: "w1",
      mode: "editor",
      workingContainers: [c1],
      workingLocations: [l1, l2Root],
      workingEdges: [],
      propContainers: [c1],
      propLocations: [l1, l2Root],
    });
    expect(converted.allowed).toBe(true);
    if (converted.allowed) {
      expect(
        converted.snapshot.containers.find((c) => c.id === converted.contId)?.name
      ).toBe("Vault");
    }

    const sanitized = sanitizeSnapshotAnchors([c1], [{ ...l2, anchor_location_id: "missing_loc" }]);
    expect(sanitized[0].anchor_location_id).toBeNull();
  });

  it("runs pure edgeSnapshotOps helpers accurately", () => {
    const l1 = mkLoc("l1", "Plaza", null, { is_starting_location: true, ui_x: 0, ui_y: 0 });
    const l2 = mkLoc("l2", "Alley", null, { ui_x: 160, ui_y: 0 });
    const e1 = mkEdge("e1", "l1", "l2", "E", 80);
    const e2 = mkEdge("e2", "l2", "l1", "W", 80);

    const endpoint = resolveNodeConnectionEndpoint({
      kind: "location",
      id: "l1",
      locationMap: new Map([[l1.id, l1], [l2.id, l2]]),
      containerMap: new Map(),
      workingContainers: [],
      workingLocations: [l1, l2],
      dynamicPortalIds: new Set(),
    });
    expect(endpoint.loc?.id).toBe("l1");

    const reassigned = reassignEdgeCompassSlot([e1, e2], "e1", "NE");
    expect(reassigned.changed).toBe(true);
    expect(reassigned.edges.find((e) => e.id === "e1")?.compass_direction).toBe("NE");

    const shared = reassignEdgeCompassSlot(
      [e1, { ...e2, id: "e3", from_location_id: "l1", compass_direction: "NE" }],
      "e1",
      "NE"
    );
    expect(shared.changed).toBe(true);
    expect(shared.edges.find((e) => e.id === "e1")?.compass_direction).toBe("NE");

    const patched = applyEdgePairPatchToEdges([e1, e2], "e1", {
      distance_meters: 120,
      is_blocked: true,
    });
    expect(patched.changed).toBe(true);
    expect(patched.nextEdges.every((e) => e.distance_meters === 120 && e.is_blocked)).toBe(true);

    const built = buildBidirectionalEdgePair({
      worldId: "w1",
      fromLoc: l1,
      toLoc: l2,
      direction: "N",
      targetDirection: "S",
      distanceMeters: 65,
      bidirectional: true,
    });
    expect(built).toHaveLength(2);

    const adjusted = applyAdjustmentsToEdges([e1, e2], [
      {
        edgeId: "e1",
        reciprocalEdgeId: "e2",
        fromLocationId: "l1",
        toLocationId: "l2",
        fromName: "Plaza",
        toName: "Alley",
        currentMeters: 80,
        proposedMeters: 150,
        deltaMeters: 70,
        scopeContainerId: null,
      },
    ]);
    expect(adjusted.adjustedPairs).toBe(1);
    expect(adjusted.edges[0].distance_meters).toBe(150);

    expect(canDeleteEdgePure("campaign", [e1], "e1").allowed).toBe(false);
    expect(canDeleteEdgePure("editor", [e1], "e1").allowed).toBe(true);
  });

  it("suppresses · N bundle suffix when groupedCount <= 1 in buildRenderedEdgeModels", () => {
    const l1 = mkLoc("l1", "Plaza", null, { is_starting_location: true, ui_x: 0, ui_y: 0 });
    const l2 = mkLoc("l2", "Alley", "c1", { ui_x: 0, ui_y: 0 });
    const l3 = mkLoc("l3", "Cellar", "c1", { ui_x: 80, ui_y: 0 });
    const c1 = mkCont("c1", "Block", 1, null, { ui_x: 200, ui_y: 0 });
    const singleEdge = mkEdge("e_single", "l1", "l2", "E", 90);
    const topologySingle = projectTopologyForDepth(null, [c1], [l1, l2, l3], [singleEdge], "l1");
    const coords = { l1: { x: 0, y: 0 }, c1: { x: 200, y: 0 } };
    const shapeByNodeId = new Map<string, { kind: "location" | "container" }>([
      ["l1", { kind: "location" }],
      ["c1", { kind: "container" }],
    ]);

    const modelsSingle = buildRenderedEdgeModels({
      projectedTopology: topologySingle,
      fullMapCoords: coords,
      ghostCoords: {},
      shapeByNodeId,
      selectedEdgeState: null,
      selectedBundleEdgeIds: null,
      selectedPairEndpointKey: null,
      previewTimePairKeys: new Set(),
      consistencyReport: null,
      reconcilePreview: null,
    });
    expect(modelsSingle.length).toBeGreaterThan(0);
    expect(modelsSingle[0].labelText).not.toContain("· 1");

    const parallelEdge = mkEdge("e_second", "l1", "l3", "N", 110);
    const topologyMulti = projectTopologyForDepth(
      null,
      [c1],
      [l1, l2, l3],
      [singleEdge, parallelEdge],
      "l1"
    );
    const modelsMulti = buildRenderedEdgeModels({
      projectedTopology: topologyMulti,
      fullMapCoords: coords,
      ghostCoords: {},
      shapeByNodeId,
      selectedEdgeState: null,
      selectedBundleEdgeIds: null,
      selectedPairEndpointKey: null,
      previewTimePairKeys: new Set(),
      consistencyReport: null,
      reconcilePreview: null,
    });
    expect(modelsMulti[0].labelText).toContain("· 2");
  });

  it("preserves SpatialTopologyCanvas DOM layer ordering and editor-only quick-delete", () => {
    const l1 = mkLoc("l1", "Plaza", null, { is_starting_location: true, ui_x: 0, ui_y: 0 });
    const l2 = mkLoc("l2", "Market", null, { ui_x: 180, ui_y: 0 });
    const edge = mkEdge("e1", "l1", "l2", "E", 75);
    const topology = projectTopologyForDepth(null, [], [l1, l2], [edge], "l1");
    const baseProps = {
      svgRef: { current: null },
      canvasWrapRef: { current: null },
      viewportGroupRef: { current: null },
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
      zoom: 1,
      setZoom: vi.fn(),
      pan: { x: 0, y: 0 },
      setPan: vi.fn(),
      nodeDrag: null,
      setNodeDrag: vi.fn(),
      linkDrag: null,
      setLinkDrag: vi.fn(),
      setPortReassignDrag: vi.fn(),
      hoveredNodeKey: null,
      setHoveredNodeKey: vi.fn(),
      projectedTopology: topology,
      workingEdges: [edge],
      locationMap: new Map([[l1.id, l1], [l2.id, l2]]),
      fullMapCoords: { l1: { x: 0, y: 0 }, l2: { x: 180, y: 0 } },
      selectedContainer: null,
      selectedLocation: l1,
      activeLoc: l1,
      activeNeighborIds: new Set(["l2"]),
      unreachableSet: new Set<string>(),
      occupiedSlotsByLocId: new Map(),
      inlineEdgeEdit: { edgeId: "e1", midX: 90, midY: 0, value: "75" },
      setInlineEdgeEdit: vi.fn(),
      statusNotice: null,
      setStatusNotice: vi.fn(),
      setSelectedLocId: vi.fn(),
      setSelectedContainerId: vi.fn(),
      setSelectedGhostLocId: vi.fn(),
      onSelectEdgePair: vi.fn(),
      onSelectEdgeBundle: vi.fn(),
      onClearEdgeSelection: vi.fn(),
      setContextMenu: vi.fn(),
      openContextMenuAt: vi.fn(),
      handleUpdateEdgeDistance: vi.fn(),
      handleDeleteEdge: vi.fn(),
      handleDeleteEdgeGroup: vi.fn(),
      onReassignEdgeSlot: vi.fn(),
      drillIntoContainer: vi.fn(),
      onJumpToContainer: vi.fn(),
      handleCenter: vi.fn(),
    };

    const editorQuickHtml = renderToStaticMarkup(
      <SpatialTopologyCanvas
        {...baseProps}
        mode="editor"
        isMutatingLocked={false}
        inlineEdgeEdit={null}
      />
    );
    const iLines = editorQuickHtml.indexOf('data-layer="edge-lines"');
    const iBadges = editorQuickHtml.indexOf('data-layer="edge-badges"');
    const iNodes = editorQuickHtml.indexOf('data-layer="nodes"');
    const iQuick = editorQuickHtml.indexOf('data-layer="edge-quick-delete"');
    const iSvgClose = editorQuickHtml.indexOf("</g></svg>", iNodes);

    expect(iLines).toBeGreaterThan(-1);
    expect(iLines).toBeLessThan(iBadges);
    expect(iBadges).toBeLessThan(iNodes);
    expect(iNodes).toBeLessThan(iQuick);
    expect(iQuick).toBeLessThan(iSvgClose);

    const editorInlineHtml = renderToStaticMarkup(
      <SpatialTopologyCanvas {...baseProps} mode="editor" isMutatingLocked={false} />
    );
    const iInlineNodes = editorInlineHtml.indexOf('data-layer="nodes"');
    const iInlineSvgClose = editorInlineHtml.indexOf("</g></svg>", iInlineNodes);
    const iInline = editorInlineHtml.indexOf('data-layer="inline-edge-editor"');
    expect(iInlineNodes).toBeGreaterThan(-1);
    expect(iInlineNodes).toBeLessThan(iInlineSvgClose);
    expect(iInlineSvgClose).toBeLessThan(iInline);
    expect(editorInlineHtml.indexOf('data-layer="edge-quick-delete"')).toBe(-1);

    const campaignHtml = renderToStaticMarkup(
      <SpatialTopologyCanvas
        {...baseProps}
        mode="campaign"
        isMutatingLocked={false}
        inlineEdgeEdit={null}
      />
    );
    expect(campaignHtml.indexOf('data-layer="edge-quick-delete"')).toBe(-1);

    const lockedHtml = renderToStaticMarkup(
      <SpatialTopologyCanvas
        {...baseProps}
        mode="editor"
        isMutatingLocked={true}
        inlineEdgeEdit={null}
      />
    );
    expect(lockedHtml.indexOf('data-layer="edge-quick-delete"')).toBe(-1);

    const rendered = buildRenderedEdgeModels({
      projectedTopology: topology,
      fullMapCoords: { l1: { x: 0, y: 0 }, l2: { x: 180, y: 0 } },
      ghostCoords: {},
      shapeByNodeId: new Map([
        ["l1", { kind: "location" }],
        ["l2", { kind: "location" }],
      ]),
      selectedEdgeState: null,
      selectedBundleEdgeIds: null,
      selectedPairEndpointKey: null,
      previewTimePairKeys: new Set(),
      consistencyReport: null,
      reconcilePreview: null,
    });
    const hoveredQuickHtml = renderToStaticMarkup(
      <svg>
        <CanvasEdgeQuickDeleteLayer
          isEditorQuickDeleteEnabled={true}
          hoveredEdgePairKey={rendered[0].pairKey}
          renderedEdges={rendered}
          enterEdgeHover={vi.fn()}
          leaveEdgeHover={vi.fn()}
          cancelEdgeHoverClear={vi.fn()}
          setHoveredEdgePairKey={vi.fn()}
          handleDeleteEdgeGroup={vi.fn()}
          handleDeleteEdge={vi.fn()}
        />
      </svg>
    );
    expect(hoveredQuickHtml).toContain("data-edge-quick-delete");
  });

  it("enforces Level 0 Location / Level 1 Container MagicWandButton scoping in MapDetailsDrawer", () => {
    const l0 = mkLoc("l0", "Plaza", null, { is_starting_location: true });
    const c1 = mkCont("c1", "Citadel", 1, null);
    const c2 = mkCont("c2", "Keep", 2, "c1");
    const commonDrawer = {
      mode: "editor" as const,
      selectedGhost: null,
      selectedGhostEdges: [],
      selectedEdgePair: null,
      selectedEdgeBundle: null,
      containers: [c1, c2],
      allLocations: [l0],
      allEdges: [],
      dynamicPortalIds: new Set<string>(),
      externalPortals: [],
      containerStats: null,
      activeLocId: l0.id,
      depthLabels: CONTAINER_DEPTH_LABELS,
      onClose: vi.fn(),
      onPatchLocation: vi.fn(),
      onPatchContainer: vi.fn(),
      onPatchEdgePair: vi.fn(),
      onResetCoordinates: vi.fn(),
      onDeleteEdge: vi.fn(),
      canDeleteEdge: () => ({ allowed: true }),
      onInspectEdgePair: vi.fn(),
      onJumpToContainer: vi.fn(),
      onDrillIntoContainer: vi.fn(),
      onDeleteLocation: vi.fn(),
      canDeleteLocation: () => ({ allowed: true }),
      onSetStartingLocation: vi.fn(),
      onConvertToContainer: vi.fn(),
      canConvertLocation: () => ({ allowed: true }),
      onMoveOutToParent: vi.fn(),
      canMoveOutToParent: () => ({ allowed: false, parentLabel: "World Root" }),
    };

    const l0Html = renderToStaticMarkup(
      <MapDetailsDrawer {...commonDrawer} selectedLocation={l0} selectedContainer={null} />
    );
    expect(l0Html).toContain("magic-wand-icon-btn");

    const c1Html = renderToStaticMarkup(
      <MapDetailsDrawer {...commonDrawer} selectedLocation={null} selectedContainer={c1} />
    );
    expect(c1Html).toContain("magic-wand-icon-btn");

    const c2Html = renderToStaticMarkup(
      <MapDetailsDrawer {...commonDrawer} selectedLocation={null} selectedContainer={c2} />
    );
    expect(c2Html).not.toContain("magic-wand-icon-btn");
  });

  it("renders MapDialogs barrel exports and SpatialTopologyView cleanly via SSR", () => {
    const l1 = mkLoc("l1", "Plaza", null, { is_starting_location: true, ui_x: 0, ui_y: 0 });
    const l2 = mkLoc("l2", "Alley", null, { ui_x: 160, ui_y: 0 });
    const edge = mkEdge("e1", "l1", "l2", "E", 80);

    const dialogHtml = renderToStaticMarkup(
      <>
        <EmptyCanvasCreateModal
          state={{
            sourceKind: "location",
            sourceId: "l1",
            sourceName: "Plaza",
            sourceSlot: "N",
            dropX: 0,
            dropY: -120,
            canCreateContainer: true,
            availableDepths: [1],
          }}
          sourceContainerId={null}
          sourceOccupiedPorts={new Map()}
          existingTargets={[]}
          onCancel={vi.fn()}
          onCreate={vi.fn()}
          onLinkExisting={vi.fn()}
        />
        <GroupIntoContainerModal state={null} onCancel={vi.fn()} onConfirm={vi.fn()} />
        <StandaloneContainerCreateModal
          state={{
            x: 0,
            y: 0,
            parentContainerId: null,
            availableDepths: [1],
          }}
          onCancel={vi.fn()}
          onCreate={vi.fn()}
        />
        <MapContextMenu
          menu={{ x: 20, y: 20, target: { kind: "location", id: "l1" } }}
          locations={[l1, l2]}
          containers={[]}
          edges={[edge]}
          mode="editor"
          canDeleteContainer={() => ({ allowed: true })}
          canDeleteLocation={() => ({ allowed: false, reason: "Starter" })}
          canConvertLocation={() => ({ allowed: true })}
          canMoveOutToParent={() => ({ allowed: false, parentLabel: "World Root" })}
          onClose={vi.fn()}
          onInspect={vi.fn()}
          onEnterContainer={vi.fn()}
          onSetStartingLocation={vi.fn()}
          onConvertToContainer={vi.fn()}
          onMoveOutToParent={vi.fn()}
          onDeleteLocation={vi.fn()}
          onDeleteContainer={vi.fn()}
          onEditEdgeDistance={vi.fn()}
          onInspectEdge={vi.fn()}
          onToggleEdgeBlocked={vi.fn()}
          onToggleEdgeSecret={vi.fn()}
          onDeleteEdge={vi.fn()}
          onDeleteEdgeGroup={vi.fn()}
        />
        <MapIconBrowserModal
          isOpen={true}
          title="Plaza"
          currentIconKey="compass"
          kind="location"
          usedIconKeys={["compass"]}
          onSelect={vi.fn()}
          onClose={vi.fn()}
        />
      </>
    );
    expect(dialogHtml).toContain("Create or Link Connected Element");
    expect(dialogHtml).toContain("Edit Details &amp; Icon");

    const viewHtml = renderToStaticMarkup(
      <SpatialTopologyView
        mode="editor"
        locations={[l1, l2]}
        edges={[edge]}
        activeLocationId="l1"
        onSaveMap={vi.fn()}
      />
    );
    expect(viewHtml).toContain("Plaza");
    expect(viewHtml).toContain("map-topology-split");
  });

  it("classifies map status notices and clears pre-save reminders on dirty-to-clean transitions", () => {
    expect(MAP_CONFIRM_NOTICE_AUTO_DISMISS_MS).toBe(3500);

    // Confirmations & ephemeral selections auto-dismiss and survive dirty->clean save ticks
    expect(classifyMapStatusNotice("Map saved.")).toBe("confirm");
    expect(classifyMapStatusNotice("Reverted last map action.")).toBe("confirm");
    expect(
      classifyMapStatusNotice("Selected link 1/2 on E (Alley).")
    ).toBe("confirm");

    // Pre-save reminders clear automatically when dirty transitions true -> false
    const reminderMessages = [
      "Applied auto-layout to current view. Save Map to persist.",
      'Moved into "Lower Ward" (click Undo to revert).',
      "Auto-synced 2 unlocked links — Undo to revert.",
      "Reconciled 1 link distance — Undo to revert.",
      'Added unlinked L1 container "Inn" — connect a passage to save.',
      'Added unlinked "Alley" — drag a link port to connect it before saving.',
      'Grouped "Lobby" & "Bar" inside "Inn".',
      "Linked Lobby ↔ Bar (12m).",
    ];
    for (const msg of reminderMessages) {
      expect(classifyMapStatusNotice(msg)).toBe("reminder");
      expect(resolveNoticeOnDirtyTransition(msg, true, false)).toBeNull();
      expect(resolveNoticeOnDirtyTransition(msg, false, true)).toBe(msg);
      expect(resolveNoticeOnDirtyTransition(msg, true, true)).toBe(msg);
      expect(resolveNoticeOnDirtyTransition(msg, false, false)).toBe(msg);
    }

    // Confirmations and sticky blocked/error notices survive dirty -> clean transitions
    expect(resolveNoticeOnDirtyTransition("Map saved.", true, false)).toBe(
      "Map saved."
    );
    const errorMessages = [
      "Cannot delete this location.",
      "Cannot connect to an empty container — add a location or sub-container inside it first.",
      "Those locations are already linked.",
      "Level 1 containers cannot hold nested containers.",
      "External ghost nodes are read-only here — delete the dashed boundary link line instead, or jump to its home container.",
      "Slot conflict on North.",
    ];
    for (const errMsg of errorMessages) {
      expect(classifyMapStatusNotice(errMsg)).toBe("error");
      expect(resolveNoticeOnDirtyTransition(errMsg, true, false)).toBe(errMsg);
    }
    expect(resolveNoticeOnDirtyTransition(null, true, false)).toBeNull();

    // Repeated identical confirm notices get distinct sequence ids so auto-dismiss timers reset
    const firstSave = applyStatusNoticeAction(null, "Map saved.", 1);
    expect(firstSave).toEqual({ text: "Map saved.", seq: 1 });
    const secondSave = applyStatusNoticeAction(firstSave, "Map saved.", 2);
    expect(secondSave).toEqual({ text: "Map saved.", seq: 2 });
    expect(secondSave?.seq).not.toBe(firstSave?.seq);
    expect(
      applyStatusNoticeAction(secondSave, (curr) => (curr === "Map saved." ? null : curr), 3)
    ).toBeNull();
    expect(applyStatusNoticeAction(secondSave, null, 4)).toBeNull();
  });

  it("wires dialog Escape isolation, capture-phase popover Escape, and settled ghost memoization", () => {
    expect(mapIconBrowserSource).toContain("useModalDialog(");
    expect(groupIntoContainerSource).toContain("useModalDialog(");
    expect(emptyCanvasCreateSource).toContain("useModalDialog(");

    expect(mapLinkInspectorSource).toContain('document.addEventListener("keydown", handleKey, true)');
    expect(mapLinkInspectorSource).toContain("e.preventDefault();");
    expect(mapLinkInspectorSource).toContain("e.stopPropagation();");

    expect(topologyProjectionsSource).toContain("const settledGhostCoords = useMemo(");
    expect(topologyProjectionsSource).toMatch(
      /const ghostCoords = useMemo\(\(\) => \{\s*if \(nodeDrag && nodeDrag\.hasMoved && nodeDrag\.kind === "ghost"\)/
    );
  });
});
