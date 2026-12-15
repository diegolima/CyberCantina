import React, { useMemo } from "react";
import { PORT_HIT_RADIUS, PORT_TOUCH_HIT_RADIUS, clampZoom, resolveCanvasCursor } from "./mapGeometry";
import {
  computeVisibleMapPresence,
  projectFullMapPresence,
} from "../../utils/mapPresence";
import {
  buildRenderedEdgeModels,
  computeInlineEdgeOverlayState,
  deriveCanvasLookupState,
  type SpatialTopologyCanvasProps,
} from "./canvas/canvasTypes";
import {
  CanvasEdgeQuickDeleteLayer,
  CanvasEdgesLayer,
} from "./canvas/CanvasEdgesLayer";
import { CanvasHtmlOverlays } from "./canvas/CanvasHtmlOverlays";
import { CanvasMovementOverlay } from "./canvas/CanvasMovementOverlay";
import { CanvasNodesLayer } from "./canvas/CanvasNodesLayer";
import { useCanvasPointerGestures } from "./canvas/useCanvasPointerGestures";

export type { SpatialTopologyCanvasProps };

export const SpatialTopologyCanvas: React.FC<SpatialTopologyCanvasProps> = ({
  svgRef,
  canvasWrapRef,
  viewportGroupRef,
  panDragRef,
  mode,
  zoom,
  setZoom,
  pan,
  setPan,
  nodeDrag,
  setNodeDrag,
  linkDrag,
  setLinkDrag,
  portReassignDrag = null,
  setPortReassignDrag,
  hoveredNodeKey,
  setHoveredNodeKey,
  projectedTopology,
  workingEdges = [],
  locationMap,
  fullMapCoords,
  ghostCoords = {},
  selectedContainer,
  selectedLocation,
  selectedGhostLocId = null,
  activeLoc,
  activeNeighborIds,
  unreachableSet,
  occupiedSlotsByLocId,
  isMutatingLocked,
  inlineEdgeEdit,
  setInlineEdgeEdit,
  statusNotice,
  setStatusNotice,
  setSelectedLocId,
  setSelectedContainerId,
  setSelectedGhostLocId,
  selectedEdgeState = null,
  onSelectEdgePair,
  onSelectEdgeBundle,
  onClearEdgeSelection,
  setContextMenu,
  openContextMenuAt,
  handleUpdateEdgeDistance,
  handleDeleteEdge,
  handleDeleteEdgeGroup,
  onReassignEdgeSlot,
  onStartTouchPortLink,
  drillIntoContainer,
  onJumpToContainer,
  handleCenter,
  isMobileViewport = false,
  undoCount = 0,
  onUndo,
  validationMessage = null,
  unreachableCount = 0,
  onFocusInvalid,
  canAddContainerHere = true,
  onQuickAdd,
  isAutoLayoutPreviewing = false,
  onApplyAutoLayout,
  onResetAutoLayout,
  consistencyReport = null,
  unlockLore = false,
  parties = [],
  characterStates = {},
  characterRecords = {},
  projectedPresence,
  externalFocusHighlight = null,
  reconcilePreview = null,
  onApplyReconcilePreview,
  onCancelReconcilePreview,
  pickerMode = false,
  onPickerLocationClick,
  onPickerLocationDoubleClick,
  pickerPreviewOverlay,
  pickerDisabledLocationIds,
  pickerDisabledReasonByLocationId,
  pickerDimmedContainerIds,
  spatialAccessContext = null,
}) => {
  const {
    isPanning,
    showMobileLegend,
    setShowMobileLegend,
    showMobileAddMenu,
    setShowMobileAddMenu,
    hoveredEdgePairKey,
    setHoveredEdgePairKey,
    hoveredPort,
    setHoveredPort,
    armedTouchPort,
    setArmedTouchPort,
    previewTimePairKeys,
    lastTouchEdgePreviewAtRef,
    toggleBadgeTimePreview,
    viewBox,
    inlineInputRef,
    pendingTapTargetRef,
    cancelEdgeHoverClear,
    enterEdgeHover,
    leaveEdgeHover,
    selectRenderedEdge,
    openEdgeEditor,
    commitInlineEdgeEdit,
    stepInlineEdgeEdit,
    handleSvgContextMenu,
    handleSvgPointerDown,
  } = useCanvasPointerGestures({
    svgRef,
    canvasWrapRef,
    viewportGroupRef,
    panDragRef,
    zoom,
    setZoom,
    pan,
    setPan,
    nodeDrag,
    setNodeDrag,
    linkDrag,
    setLinkDrag,
    portReassignDrag,
    setPortReassignDrag,
    selectedLocation,
    isMutatingLocked,
    isMobileViewport,
    inlineEdgeEdit,
    setInlineEdgeEdit,
    setSelectedLocId,
    setSelectedContainerId,
    setSelectedGhostLocId,
    onClearEdgeSelection,
    setContextMenu,
    openContextMenuAt,
    onSelectEdgePair,
    onSelectEdgeBundle,
    handleUpdateEdgeDistance,
    pickerMode,
    onPickerLocationClick,
    drillIntoContainer,
  });

  const {
    effectiveLocationMap,
    outgoingEdgeByLocSlot,
    activePortPreview,
    shapeByNodeId,
    selectedBundleEdgeIds,
    selectedPairEndpointKey,
  } = useMemo(
    () =>
      deriveCanvasLookupState({
        projectedTopology,
        workingEdges,
        locationMap,
        selectedEdgeState,
        portReassignDrag,
        armedTouchPort,
        hoveredPort,
      }),
    [
      projectedTopology,
      workingEdges,
      locationMap,
      selectedEdgeState,
      portReassignDrag,
      armedTouchPort,
      hoveredPort,
    ]
  );

  const renderedEdges = useMemo(
    () =>
      buildRenderedEdgeModels({
        projectedTopology,
        fullMapCoords,
        ghostCoords,
        shapeByNodeId,
        activeLocId: activeLoc?.id,
        selectedContainerId: selectedContainer?.id,
        selectedLocationId: selectedLocation?.id,
        selectedGhostLocId,
        selectedEdgeState,
        selectedBundleEdgeIds,
        selectedPairEndpointKey,
        previewTimePairKeys,
        consistencyReport,
        reconcilePreview,
        spatialAccessContext,
      }),
    [
      projectedTopology,
      fullMapCoords,
      ghostCoords,
      shapeByNodeId,
      activeLoc?.id,
      selectedContainer?.id,
      selectedLocation?.id,
      selectedGhostLocId,
      selectedEdgeState,
      selectedBundleEdgeIds,
      selectedPairEndpointKey,
      previewTimePairKeys,
      consistencyReport,
      reconcilePreview,
      spatialAccessContext,
    ]
  );

  const fallbackProjectedPresence = useMemo(() => {
    if (projectedPresence || mode !== "campaign") return projectedPresence;
    if (parties.length === 0 && Object.keys(characterStates).length === 0) {
      return undefined;
    }
    const allLocs = [
      ...projectedTopology.visibleLocations,
      ...projectedTopology.ghostExternalNodes.map((g) => g.destination),
    ];
    const presence = computeVisibleMapPresence({
      locations: allLocs,
      edges: workingEdges,
      parties,
      characterStates,
      characterRecords,
      activeLocationId: activeLoc?.id ?? "",
      unlockLore,
    });
    const visibleLocationIds = new Set(projectedTopology.visibleLocations.map((l) => l.id));
    const ghostLocationIds = new Set(projectedTopology.ghostExternalNodes.map((g) => g.destination.id));
    const locVisibleNodeId = projectedTopology.locationVisibleNodeId ?? {};
    const locIdsByContainer = new Map<string, string[]>();
    for (const [locId, visNodeId] of Object.entries(locVisibleNodeId)) {
      if (visNodeId === locId) continue;
      const list = locIdsByContainer.get(visNodeId);
      if (list) list.push(locId);
      else locIdsByContainer.set(visNodeId, [locId]);
    }
    return projectFullMapPresence(presence, {
      visibleLocationIds,
      ghostLocationIds,
      supernodes: projectedTopology.visibleSupernodes.map((sn) => ({
        containerId: sn.container.id,
        descendantLocationIds: locIdsByContainer.get(sn.container.id) ?? [],
      })),
      locationVisibleNodeId: locVisibleNodeId,
      locationNameById: new Map(allLocs.map((l) => [l.id, l.name])),
    });
  }, [
    projectedPresence,
    mode,
    parties,
    characterStates,
    characterRecords,
    projectedTopology,
    workingEdges,
    activeLoc?.id,
    unlockLore,
  ]);
  const effectiveProjectedPresence = projectedPresence ?? fallbackProjectedPresence;

  const isEditorQuickDeleteEnabled =
    mode === "editor" &&
    !isMutatingLocked &&
    !inlineEdgeEdit &&
    !nodeDrag &&
    !linkDrag &&
    !isPanning;

  const wrapEl = canvasWrapRef?.current ?? svgRef.current?.parentElement ?? null;
  const {
    activeInlineEdge,
    clampedOverlayPos,
    activeInlinePreviewMeters,
    inlineDecStep,
    inlineIncStep,
  } = computeInlineEdgeOverlayState({
    inlineEdgeEdit,
    renderedEdges,
    svgEl: svgRef.current,
    wrapEl,
    viewportEl: viewportGroupRef.current,
    pan,
    zoom,
    viewBox,
  });

  const canvasCursor = resolveCanvasCursor({
    isNodeDragging: Boolean(nodeDrag?.hasMoved || portReassignDrag?.hasMoved),
    isLinking: Boolean(linkDrag),
    isPanning,
  });

  const portHitCircleRadius = isMobileViewport
    ? PORT_TOUCH_HIT_RADIUS
    : PORT_HIT_RADIUS;


  return (
    <>
      <svg
        ref={svgRef}
        width="100%"
        height="100%"
        viewBox={`${viewBox.x} ${viewBox.y} ${viewBox.width} ${viewBox.height}`}
        style={{
          width: "100%",
          height: "100%",
          minHeight: 0,
          cursor: canvasCursor,
          display: "block",
          touchAction: "none",
          userSelect: "none",
          WebkitUserSelect: "none",
          WebkitTouchCallout: "none",
        }}
        onWheel={(e) => {
          e.preventDefault();
          const delta = e.deltaY < 0 ? 0.15 : -0.15;
          setZoom((z) => clampZoom(z + delta));
        }}
        onPointerDown={handleSvgPointerDown}
        onAuxClick={(e) => {
          if (e.button === 1) {
            e.preventDefault();
          }
        }}
        onContextMenu={(e) => handleSvgContextMenu(e)}
      >
        <g
          ref={viewportGroupRef}
          transform={`scale(${zoom}) translate(${pan.x}, ${pan.y})`}
        >
          <CanvasEdgesLayer
            renderedEdges={renderedEdges}
            activePortPreview={activePortPreview}
            isEditorQuickDeleteEnabled={isEditorQuickDeleteEnabled}
            isMobileViewport={isMobileViewport}
            isPanning={isPanning}
            inlineEdgeEdit={inlineEdgeEdit}
            activeInlineEdge={activeInlineEdge}
            linkDrag={linkDrag}
            portReassignDrag={portReassignDrag}
            fullMapCoords={fullMapCoords}
            lastTouchEdgePreviewAtRef={lastTouchEdgePreviewAtRef}
            pendingTapTargetRef={pendingTapTargetRef}
            enterEdgeHover={enterEdgeHover}
            leaveEdgeHover={leaveEdgeHover}
            selectRenderedEdge={selectRenderedEdge}
            openEdgeEditor={openEdgeEditor}
            toggleBadgeTimePreview={toggleBadgeTimePreview}
            handleSvgContextMenu={handleSvgContextMenu}
          />

          <CanvasNodesLayer
            projectedTopology={projectedTopology}
            fullMapCoords={fullMapCoords}
            ghostCoords={ghostCoords}
            effectiveLocationMap={effectiveLocationMap}
            activeLoc={activeLoc}
            activeNeighborIds={activeNeighborIds}
            selectedContainer={selectedContainer}
            selectedLocation={selectedLocation}
            selectedGhostLocId={selectedGhostLocId}
            nodeDrag={nodeDrag}
            linkDrag={linkDrag}
            portReassignDrag={portReassignDrag}
            hoveredNodeKey={hoveredNodeKey}
            setHoveredNodeKey={setHoveredNodeKey}
            activePortPreview={activePortPreview}
            unreachableSet={unreachableSet}
            mode={mode}
            unlockLore={unlockLore}
            isPanning={isPanning}
            isMutatingLocked={isMutatingLocked}
            occupiedSlotsByLocId={occupiedSlotsByLocId}
            outgoingEdgeByLocSlot={outgoingEdgeByLocSlot}
            armedTouchPort={armedTouchPort}
            setArmedTouchPort={setArmedTouchPort}
            hoveredPort={hoveredPort}
            setHoveredPort={setHoveredPort}
            isMobileViewport={isMobileViewport}
            portHitCircleRadius={portHitCircleRadius}
            pendingTapTargetRef={pendingTapTargetRef}
            setNodeDrag={setNodeDrag}
            setLinkDrag={setLinkDrag}
            setPortReassignDrag={setPortReassignDrag}
            svgRef={svgRef}
            viewportGroupRef={viewportGroupRef}
            pan={pan}
            zoom={zoom}
            viewBox={viewBox}
            handleSvgContextMenu={handleSvgContextMenu}
            setStatusNotice={setStatusNotice}
            drillIntoContainer={drillIntoContainer}
            onJumpToContainer={onJumpToContainer}
            onSelectEdgePair={onSelectEdgePair}
            selectedEdgeId={selectedEdgeState?.kind === "pair" ? selectedEdgeState.edgeId : null}
            onReassignEdgeSlot={onReassignEdgeSlot}
            projectedPresence={effectiveProjectedPresence}
            externalFocusHighlight={externalFocusHighlight}
            pickerMode={pickerMode}
            onPickerLocationDoubleClick={onPickerLocationDoubleClick}
            pickerDisabledLocationIds={pickerDisabledLocationIds}
            pickerDisabledReasonByLocationId={pickerDisabledReasonByLocationId}
            pickerDimmedContainerIds={pickerDimmedContainerIds}
          />

          <CanvasEdgeQuickDeleteLayer
            isEditorQuickDeleteEnabled={isEditorQuickDeleteEnabled}
            hoveredEdgePairKey={hoveredEdgePairKey}
            renderedEdges={renderedEdges}
            enterEdgeHover={enterEdgeHover}
            leaveEdgeHover={leaveEdgeHover}
            cancelEdgeHoverClear={cancelEdgeHoverClear}
            setHoveredEdgePairKey={setHoveredEdgePairKey}
            handleDeleteEdgeGroup={handleDeleteEdgeGroup}
            handleDeleteEdge={handleDeleteEdge}
          />

          <CanvasMovementOverlay
            mode={mode}
            unlockLore={unlockLore}
            parties={parties}
            characterStates={characterStates}
            characterRecords={characterRecords}
            workingEdges={workingEdges}
            projectedTopology={projectedTopology}
            fullMapCoords={fullMapCoords}
            ghostCoords={ghostCoords}
            projectedPresence={effectiveProjectedPresence}
            renderedEdges={renderedEdges}
            externalFocusHighlight={externalFocusHighlight}
          />
          {pickerPreviewOverlay}
        </g>
      </svg>

      <CanvasHtmlOverlays
        activeInlineEdge={activeInlineEdge}
        activePortPreview={activePortPreview}
        clampedOverlayPos={clampedOverlayPos}
        inlineInputRef={inlineInputRef}
        setInlineEdgeEdit={setInlineEdgeEdit}
        commitInlineEdgeEdit={() => commitInlineEdgeEdit(activeInlineEdge)}
        stepInlineEdgeEdit={(direction, fine) =>
          stepInlineEdgeEdit(activeInlineEdge, direction, fine)
        }
        inlineDecStep={inlineDecStep}
        inlineIncStep={inlineIncStep}
        activeInlinePreviewMeters={activeInlinePreviewMeters}
        armedTouchPort={armedTouchPort}
        setArmedTouchPort={setArmedTouchPort}
        onStartTouchPortLink={onStartTouchPortLink}
        isMutatingLocked={isMutatingLocked}
        nodeDrag={nodeDrag}
        statusNotice={statusNotice}
        setStatusNotice={setStatusNotice}
        isAutoLayoutPreviewing={isAutoLayoutPreviewing}
        onResetAutoLayout={onResetAutoLayout}
        onApplyAutoLayout={onApplyAutoLayout}
        reconcilePreview={reconcilePreview}
        onCancelReconcilePreview={onCancelReconcilePreview}
        onApplyReconcilePreview={onApplyReconcilePreview}
        undoCount={undoCount}
        onUndo={onUndo}
        validationMessage={validationMessage}
        unreachableCount={unreachableCount}
        onFocusInvalid={onFocusInvalid}
        mode={mode}
        showMobileLegend={showMobileLegend}
        setShowMobileLegend={setShowMobileLegend}
        showMobileAddMenu={showMobileAddMenu}
        setShowMobileAddMenu={setShowMobileAddMenu}
        canAddContainerHere={canAddContainerHere}
        onQuickAdd={onQuickAdd}
        handleCenter={handleCenter}
        zoom={zoom}
        setZoom={setZoom}
      />
    </>
  );
};
