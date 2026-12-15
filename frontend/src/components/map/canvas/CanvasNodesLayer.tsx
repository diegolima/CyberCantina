import type React from "react";
import type {
  CompassDirection,
  ExternalMapFocusHighlight,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import {
  formatOccupantsSummaryText,
  type ProjectedMapPresenceModel,
} from "../../../utils/mapPresence";
import { CanvasPresenceBadge } from "./CanvasPresenceBadge";
import type { MapContextMenuState } from "../MapDialogs";
import { resolveMapIconComponent } from "../mapIcons";
import {
  CONTAINER_CARD_H,
  CONTAINER_CARD_RX,
  CONTAINER_CARD_W,
  CONTAINER_HOVER_PAD,
  GHOST_CARD_H,
  GHOST_CARD_RX,
  GHOST_CARD_W,
  getContainerPortPoint,
  shouldDeferNodeDragToTapFirst,
  type MapViewBox,
} from "../mapGeometry";
import {
  clientToWorldPoint,
  COMPASS_ANGLES,
  COMPASS_ORDER,
  type LinkDragState,
  type NodeDragState,
  type PortConnectionPreview,
  type PortReassignDragState,
  type ProjectedDepthTopology,
} from "../topologyProjection";
import type {
  ArmedTouchPortState,
  CanvasPendingTapTarget,
  HoveredPortState,
} from "./canvasTypes";
import { CanvasLocationNodes } from "./CanvasLocationNodes";

export interface CanvasNodesLayerProps {
  projectedTopology: ProjectedDepthTopology;
  fullMapCoords: Record<string, { x: number; y: number }>;
  ghostCoords: Record<string, { x: number; y: number }>;
  effectiveLocationMap: Map<string, LocationNode>;
  activeLoc: LocationNode | undefined;
  activeNeighborIds: Set<string>;
  selectedContainer: LocationContainer | null;
  selectedLocation: LocationNode | null;
  selectedGhostLocId: string | null;
  nodeDrag: NodeDragState | null;
  linkDrag: LinkDragState | null;
  portReassignDrag: PortReassignDragState | null;
  hoveredNodeKey: string | null;
  setHoveredNodeKey: React.Dispatch<React.SetStateAction<string | null>>;
  activePortPreview: PortConnectionPreview | null;
  unreachableSet: Set<string>;
  mode: "campaign" | "editor";
  unlockLore: boolean;
  isPanning: boolean;
  isMutatingLocked: boolean;
  occupiedSlotsByLocId: Map<string, Set<CompassDirection>>;
  outgoingEdgeByLocSlot: Map<string, LocationEdge[]>;
  armedTouchPort: ArmedTouchPortState | null;
  setArmedTouchPort: React.Dispatch<React.SetStateAction<ArmedTouchPortState | null>>;
  hoveredPort: HoveredPortState | null;
  setHoveredPort: React.Dispatch<React.SetStateAction<HoveredPortState | null>>;
  isMobileViewport: boolean;
  portHitCircleRadius: number;
  pendingTapTargetRef: React.MutableRefObject<CanvasPendingTapTarget>;
  setNodeDrag: React.Dispatch<React.SetStateAction<NodeDragState | null>>;
  setLinkDrag: React.Dispatch<React.SetStateAction<LinkDragState | null>>;
  setPortReassignDrag?: React.Dispatch<React.SetStateAction<PortReassignDragState | null>>;
  svgRef: React.RefObject<SVGSVGElement>;
  viewportGroupRef: React.RefObject<SVGGElement>;
  pan: { x: number; y: number };
  zoom: number;
  viewBox: MapViewBox;
  handleSvgContextMenu: (
    e: React.MouseEvent,
    target?: MapContextMenuState["target"]
  ) => void;
  setStatusNotice: React.Dispatch<React.SetStateAction<string | null>>;
  drillIntoContainer: (contId: string | null) => void;
  onJumpToContainer?: (containerId: string | null, focusLocId?: string) => void;
  onSelectEdgePair?: (edgeId: string) => void;
  selectedEdgeId?: string | null;
  onReassignEdgeSlot?: (edgeId: string, nextSlot: CompassDirection) => boolean | void;
  projectedPresence?: ProjectedMapPresenceModel;
  externalFocusHighlight?: ExternalMapFocusHighlight | null;
  pickerMode?: boolean;
  onPickerLocationDoubleClick?: (locationId: string) => void;
  pickerDisabledLocationIds?: ReadonlySet<string>;
  pickerDisabledReasonByLocationId?: ReadonlyMap<string, string>;
  pickerDimmedContainerIds?: ReadonlySet<string>;
}

export const CanvasNodesLayer: React.FC<CanvasNodesLayerProps> = (props) => {
  const {
    projectedTopology,
    fullMapCoords,
    ghostCoords,
    effectiveLocationMap,
    selectedContainer,
    selectedGhostLocId,
    nodeDrag,
    linkDrag,
    hoveredNodeKey,
    setHoveredNodeKey,
    activePortPreview,
    isPanning,
    isMutatingLocked,
    isMobileViewport,
    portHitCircleRadius,
    pendingTapTargetRef,
    setNodeDrag,
    setLinkDrag,
    svgRef,
    viewportGroupRef,
    pan,
    zoom,
    viewBox,
    handleSvgContextMenu,
    drillIntoContainer,
    onJumpToContainer,
    onSelectEdgePair,
    projectedPresence,
    externalFocusHighlight,
  } = props;

  return (
    <g data-layer="nodes">
              {projectedTopology.visibleSupernodes.map((sn) => {
                const pt = fullMapCoords[sn.container.id];
                if (!pt) return null;
                const isSelected = selectedContainer?.id === sn.container.id;
                const isDropHover =
                  nodeDrag?.hoverTarget?.kind === "container" &&
                  nodeDrag.hoverTarget.id === sn.container.id;
                const isPortPreviewTarget = Boolean(
                  activePortPreview &&
                    (activePortPreview.targetNodeIds?.includes(sn.container.id) ||
                      (activePortPreview.targetKind === "container" &&
                        activePortPreview.targetNodeId === sn.container.id))
                );
                const dropStroke = isDropHover
                  ? nodeDrag!.hoverTarget!.valid
                    ? "#10b981"
                    : "#f43f5e"
                  : isPortPreviewTarget
                  ? "#fbbf24"
                  : sn.hasActivePlayer
                  ? "#f59e0b"
                  : isSelected
                  ? "#22d3ee"
                  : "#475569";

                const cardW = CONTAINER_CARD_W;
                const cardH = CONTAINER_CARD_H;
                const ContIcon = resolveMapIconComponent(
                  sn.container.icon,
                  "container",
                  sn.container.depth
                );
                const showPorts =
                  hoveredNodeKey === `cont:${sn.container.id}` ||
                  isSelected ||
                  Boolean(linkDrag);
                const snOccupants =
                  projectedPresence?.supernodeOccupantsById[sn.container.id] ?? [];
                const isSnFocusHighlighted =
                  externalFocusHighlight?.kind === "location" &&
                  projectedTopology.locationVisibleNodeId?.[externalFocusHighlight.id] ===
                    sn.container.id;
                const isContainerDimmed = Boolean(
                  props.pickerMode &&
                    props.pickerDimmedContainerIds?.has(sn.container.id)
                );

                return (
                  <g
                    key={sn.container.id}
                    data-node-kind="container"
                    data-node-id={sn.container.id}
                    data-picker-dimmed={isContainerDimmed ? "true" : undefined}
                    data-port-preview-target={isPortPreviewTarget ? "container" : undefined}
                    style={{ opacity: isContainerDimmed ? 0.42 : 1 }}
                    onMouseEnter={() => setHoveredNodeKey(`cont:${sn.container.id}`)}
                    onMouseLeave={() =>
                      setHoveredNodeKey((curr) =>
                        curr === `cont:${sn.container.id}` ? null : curr
                      )
                    }
                  >
                    {/* Transparent hover buffer covering card + port ring without triggering node drag */}
                    <rect
                      x={pt.x - cardW / 2 - CONTAINER_HOVER_PAD}
                      y={pt.y - cardH / 2 - CONTAINER_HOVER_PAD}
                      width={cardW + CONTAINER_HOVER_PAD * 2}
                      height={cardH + CONTAINER_HOVER_PAD * 2}
                      rx={CONTAINER_CARD_RX + 4}
                      fill="transparent"
                    />

                    {/* Interactive container card body */}
                    <g
                      style={{ cursor: isPanning ? "grabbing" : "pointer" }}
                      onPointerDown={(e) => {
                        if (e.button !== 0) return;
                        if (
                          shouldDeferNodeDragToTapFirst({
                            pointerType: e.pointerType,
                            isSelected,
                            isMutatingLocked,
                          })
                        ) {
                          pendingTapTargetRef.current = {
                            kind: "container",
                            id: sn.container.id,
                          };
                          return;
                        }
                        e.stopPropagation();
                        const wpt = clientToWorldPoint(
                          e.clientX,
                          e.clientY,
                          svgRef.current,
                          viewportGroupRef.current,
                          pan,
                          zoom,
                          viewBox
                        );
                        setNodeDrag({
                          kind: "container",
                          id: sn.container.id,
                          pointerId: e.pointerId,
                          pointerType: e.pointerType,
                          startClientX: e.clientX,
                          startClientY: e.clientY,
                          pointerOffsetX: wpt.x - pt.x,
                          pointerOffsetY: wpt.y - pt.y,
                          origX: pt.x,
                          origY: pt.y,
                          currX: pt.x,
                          currY: pt.y,
                          hasMoved: false,
                          hoverTarget: null,
                        });
                      }}
                      onDoubleClick={(e) => {
                        e.stopPropagation();
                        drillIntoContainer(sn.container.id);
                      }}
                      onContextMenu={(e) =>
                        handleSvgContextMenu(e, {
                          kind: "container",
                          id: sn.container.id,
                        })
                      }
                    >
                      {/* Layered stacked card back-border */}
                      {isContainerDimmed && (
                        <title>No reachable fast-travel destinations inside (click to inspect)</title>
                      )}
                      <rect
                        x={pt.x - cardW / 2 + 4}
                        y={pt.y - cardH / 2 - 4}
                        width={cardW}
                        height={cardH}
                        rx={CONTAINER_CARD_RX}
                        fill="#0f172a"
                        stroke={dropStroke}
                        strokeOpacity={0.55}
                        strokeWidth={1.2}
                      />
                      <rect
                        x={pt.x - cardW / 2}
                        y={pt.y - cardH / 2}
                        width={cardW}
                        height={cardH}
                        rx={CONTAINER_CARD_RX}
                        fill="#0b0e14"
                      />
                      <rect
                        x={pt.x - cardW / 2}
                        y={pt.y - cardH / 2}
                        width={cardW}
                        height={cardH}
                        rx={CONTAINER_CARD_RX}
                        fill={
                          isDropHover
                            ? nodeDrag!.hoverTarget!.valid
                              ? "rgba(16, 185, 129, 0.18)"
                              : "rgba(244, 63, 94, 0.2)"
                            : "#162033"
                        }
                        stroke={dropStroke}
                        strokeWidth={isDropHover || isSelected ? 2.2 : 1.5}
                      />
                      <ContIcon
                        x={pt.x - cardW / 2 + 9}
                        y={pt.y - cardH / 2 + 8}
                        width={15}
                        height={15}
                        stroke={sn.hasActivePlayer ? "#fbbf24" : "#38bdf8"}
                      />
                      <rect
                        x={pt.x + cardW / 2 - 26}
                        y={pt.y - cardH / 2 + 6}
                        width={20}
                        height={13}
                        rx={3}
                        fill="rgba(245, 158, 11, 0.16)"
                        stroke="rgba(245, 158, 11, 0.4)"
                        strokeWidth={0.8}
                      />
                      <text
                        x={pt.x + cardW / 2 - 16}
                        y={pt.y - cardH / 2 + 15}
                        textAnchor="middle"
                        fill="#fbbf24"
                        fontSize="7.8"
                        fontWeight="700"
                      >
                        L{sn.container.depth}
                      </text>
                      <text
                        x={pt.x + 2}
                        y={pt.y - 4}
                        textAnchor="middle"
                        fill={sn.hasActivePlayer ? "#fbbf24" : "#f1f5f9"}
                        fontSize="10"
                        fontWeight="700"
                      >
                        {sn.container.name.length > 15
                          ? `${sn.container.name.slice(0, 14)}…`
                          : sn.container.name}
                      </text>
                      <text
                        x={pt.x}
                        y={pt.y + 13}
                        textAnchor="middle"
                        fill="#94a3b8"
                        fontSize="8"
                      >
                        {sn.descendantLocationCount} locations ·{" "}
                        {sn.externalPortalsCount} portals
                      </text>
                      {isSnFocusHighlighted && (
                        <rect
                          x={pt.x - cardW / 2 - 4}
                          y={pt.y - cardH / 2 - 4}
                          width={cardW + 8}
                          height={cardH + 8}
                          rx={CONTAINER_CARD_RX + 2}
                          fill="none"
                          stroke="var(--accent-emerald)"
                          strokeWidth={2}
                          className="map-focus-highlight-ring"
                          pointerEvents="none"
                        />
                      )}
                      {props.mode === "campaign" && snOccupants.length > 0 && (
                        <CanvasPresenceBadge
                          x={pt.x + cardW / 2 - 16}
                          y={pt.y + cardH / 2}
                          count={snOccupants.length}
                          variant="pill"
                          tooltip={`Occupants (${snOccupants.length}): ${formatOccupantsSummaryText(snOccupants)}`}
                          isHighlighted={isSnFocusHighlighted}
                          dataTestAttr={{ "data-supernode-occupants": sn.container.id }}
                        />
                      )}
                    </g>

                    {/* Compass link ports on container perimeter */}
                    {showPorts &&
                      !isMutatingLocked &&
                      COMPASS_ORDER.map((slot) => {
                        const { x: px, y: py } = getContainerPortPoint(
                          pt,
                          COMPASS_ANGLES[slot]
                        );
                        const isTargetHovered =
                          linkDrag?.hoverTarget?.kind === "container" &&
                          linkDrag.hoverTarget.id === sn.container.id &&
                          linkDrag.hoverTarget.slot === slot;
                        return (
                          <g
                            key={slot}
                            data-link-port={`${sn.container.id}:${slot}`}
                            style={{ cursor: "crosshair" }}
                            onPointerDown={(ev) => {
                              ev.stopPropagation();
                              setLinkDrag({
                                sourceKind: "container",
                                sourceId: sn.container.id,
                                sourceSlot: slot,
                                pointerId: ev.pointerId,
                                pointerType: ev.pointerType,
                                startX: px,
                                startY: py,
                                currX: px,
                                currY: py,
                                hoverTarget: null,
                              });
                            }}
                          >
                            <circle cx={px} cy={py} r={portHitCircleRadius} fill="transparent" />
                            <circle
                              cx={px}
                              cy={py}
                              r={isTargetHovered ? 5.2 : 3.8}
                              fill={isTargetHovered ? "#22d3ee" : "#0f172a"}
                              stroke={isTargetHovered ? "#a5f3fc" : "#22d3ee"}
                              strokeWidth={1.3}
                              pointerEvents="none"
                            />
                          </g>
                        );
                      })}
                  </g>
                );
              })}

      <CanvasLocationNodes
        projectedTopology={projectedTopology}
        fullMapCoords={fullMapCoords}
        effectiveLocationMap={effectiveLocationMap}
        activeLoc={props.activeLoc}
        activeNeighborIds={props.activeNeighborIds}
        selectedLocation={props.selectedLocation}
        selectedContainer={selectedContainer}
        nodeDrag={nodeDrag}
        linkDrag={linkDrag}
        portReassignDrag={props.portReassignDrag}
        hoveredNodeKey={hoveredNodeKey}
        setHoveredNodeKey={setHoveredNodeKey}
        activePortPreview={activePortPreview}
        unreachableSet={props.unreachableSet}
        mode={props.mode}
        unlockLore={props.unlockLore}
        isPanning={isPanning}
        isMutatingLocked={isMutatingLocked}
        occupiedSlotsByLocId={props.occupiedSlotsByLocId}
        outgoingEdgeByLocSlot={props.outgoingEdgeByLocSlot}
        armedTouchPort={props.armedTouchPort}
        setArmedTouchPort={props.setArmedTouchPort}
        hoveredPort={props.hoveredPort}
        setHoveredPort={props.setHoveredPort}
        isMobileViewport={isMobileViewport}
        portHitCircleRadius={portHitCircleRadius}
        pendingTapTargetRef={pendingTapTargetRef}
        setNodeDrag={setNodeDrag}
        setLinkDrag={setLinkDrag}
        setPortReassignDrag={props.setPortReassignDrag}
        svgRef={svgRef}
        viewportGroupRef={viewportGroupRef}
        pan={pan}
        zoom={zoom}
        viewBox={viewBox}
        handleSvgContextMenu={handleSvgContextMenu}
        onReassignEdgeSlot={props.onReassignEdgeSlot}
        onSelectEdgePair={onSelectEdgePair}
        selectedEdgeId={props.selectedEdgeId}
        setStatusNotice={props.setStatusNotice}
        locationOccupantsById={projectedPresence?.locationOccupantsById}
        externalFocusHighlight={externalFocusHighlight}
        pickerMode={props.pickerMode}
        onPickerLocationDoubleClick={props.onPickerLocationDoubleClick}
        pickerDisabledLocationIds={props.pickerDisabledLocationIds}
        pickerDisabledReasonByLocationId={props.pickerDisabledReasonByLocationId}
      />

              {/* Shared External Ghost Nodes (Cross-Boundary Portal Destinations) */}
              {projectedTopology.ghostExternalNodes.map((ghost) => {
                const pt = ghostCoords[ghost.destination.id];
                if (!pt) return null;
                const isSelected = props.pickerMode
                  ? props.selectedLocation?.id === ghost.destination.id
                  : selectedGhostLocId === ghost.destination.id;
                const isPortPreviewTarget = Boolean(
                  activePortPreview &&
                    (activePortPreview.targetNodeIds?.includes(ghost.destination.id) ||
                      (activePortPreview.targetKind === "ghost" &&
                        activePortPreview.targetNodeId === ghost.destination.id))
                );
                const GhostIcon = resolveMapIconComponent(
                  ghost.destination.icon,
                  "location"
                );
                const truncatedName =
                  ghost.destination.name.length > 16
                    ? `${ghost.destination.name.slice(0, 15)}…`
                    : ghost.destination.name;
                const truncatedCont =
                  ghost.destinationContainerName.length > 18
                    ? `${ghost.destinationContainerName.slice(0, 17)}…`
                    : ghost.destinationContainerName;
                const ghostOccupants =
                  projectedPresence?.ghostOccupantsById[ghost.destination.id] ?? [];
                const isGhostFocusHighlighted =
                  externalFocusHighlight?.kind === "location" &&
                  externalFocusHighlight.id === ghost.destination.id;
                const isGhostDisabled = Boolean(
                  props.pickerMode &&
                    props.pickerDisabledLocationIds?.has(ghost.destination.id)
                );
                const ghostDisabledTooltip = isGhostDisabled
                  ? props.pickerDisabledReasonByLocationId?.get(
                      ghost.destination.id
                    ) ?? "Unavailable"
                  : undefined;

                return (
                  <g
                    key={`ghost-node-${ghost.destination.id}`}
                    data-node-kind="ghost"
                    data-node-id={ghost.destination.id}
                    data-picker-disabled={isGhostDisabled ? "true" : undefined}
                    aria-disabled={isGhostDisabled || undefined}
                    data-port-preview-target={isPortPreviewTarget ? "ghost" : undefined}
                    style={{
                      opacity: isGhostDisabled
                        ? isSelected
                          ? 0.58
                          : 0.36
                        : isPortPreviewTarget
                          ? 1
                          : isSelected
                            ? 0.94
                            : 0.72,
                      cursor: isPanning ? "grabbing" : "pointer",
                    }}
                    onPointerDown={(e) => {
                      if (e.button !== 0) return;
                      if (
                        shouldDeferNodeDragToTapFirst({
                          pointerType: e.pointerType,
                          isSelected,
                          isMutatingLocked,
                        })
                      ) {
                        pendingTapTargetRef.current = {
                          kind: "ghost",
                          id: ghost.destination.id,
                        };
                        return;
                      }
                      e.stopPropagation();
                      const wpt = clientToWorldPoint(
                        e.clientX,
                        e.clientY,
                        svgRef.current,
                        viewportGroupRef.current,
                        pan,
                        zoom,
                        viewBox
                      );
                      setNodeDrag({
                        kind: "ghost",
                        id: ghost.destination.id,
                        pointerId: e.pointerId,
                        pointerType: e.pointerType,
                        startClientX: e.clientX,
                        startClientY: e.clientY,
                        pointerOffsetX: wpt.x - pt.x,
                        pointerOffsetY: wpt.y - pt.y,
                        origX: pt.x,
                        origY: pt.y,
                        currX: pt.x,
                        currY: pt.y,
                        hasMoved: false,
                        hoverTarget: null,
                      });
                    }}
                    onDoubleClick={(e) => {
                      e.stopPropagation();
                      if (props.pickerMode) {
                        if (!isGhostDisabled) {
                          props.onPickerLocationDoubleClick?.(ghost.destination.id);
                        }
                        return;
                      }
                      onJumpToContainer?.(
                        ghost.destination.container_id ?? null,
                        ghost.destination.id
                      );
                    }}
                    onContextMenu={(e) => {
                      handleSvgContextMenu(e, {
                        kind: "ghost",
                        externalLocationId: ghost.destination.id,
                        connectedPortalIds: ghost.connectedPortalIds,
                      });
                    }}
                  >
                    {ghostDisabledTooltip && <title>{ghostDisabledTooltip}</title>}
                    <rect
                      x={pt.x - GHOST_CARD_W / 2}
                      y={pt.y - GHOST_CARD_H / 2}
                      width={GHOST_CARD_W}
                      height={GHOST_CARD_H}
                      rx={GHOST_CARD_RX}
                      fill="#0b0e14"
                      fillOpacity={0.82}
                      stroke={
                        isPortPreviewTarget
                          ? "#fbbf24"
                          : isSelected
                          ? "#22d3ee"
                          : "#475569"
                      }
                      strokeWidth={isPortPreviewTarget ? 2.2 : isSelected ? 1.8 : 1.2}
                      strokeDasharray={isPortPreviewTarget ? undefined : "4 3"}
                    />
                    <GhostIcon
                      size={13}
                      x={pt.x - GHOST_CARD_W / 2 + 9}
                      y={pt.y - 7}
                      color={isSelected ? "#67e8f9" : "#94a3b8"}
                    />
                    <text
                      x={pt.x - GHOST_CARD_W / 2 + 27}
                      y={pt.y - 3}
                      fill={isSelected ? "#e2e8f0" : "#cbd5e1"}
                      fontSize="9.5"
                      fontWeight="600"
                    >
                      {truncatedName}
                    </text>
                    <text
                      x={pt.x - GHOST_CARD_W / 2 + 27}
                      y={pt.y + 10}
                      fill="#67e8f9"
                      fillOpacity={0.85}
                      fontSize="7.6"
                    >
                      ↗ {truncatedCont}
                    </text>
                    {isGhostFocusHighlighted && (
                      <rect
                        x={pt.x - GHOST_CARD_W / 2 - 4}
                        y={pt.y - GHOST_CARD_H / 2 - 4}
                        width={GHOST_CARD_W + 8}
                        height={GHOST_CARD_H + 8}
                        rx={GHOST_CARD_RX + 2}
                        fill="none"
                        stroke="var(--accent-emerald)"
                        strokeWidth={2}
                        className="map-focus-highlight-ring"
                        pointerEvents="none"
                      />
                    )}
                    {props.mode === "campaign" && ghostOccupants.length > 0 && (
                      <CanvasPresenceBadge
                        x={pt.x + GHOST_CARD_W / 2 - 4}
                        y={pt.y - GHOST_CARD_H / 2 + 4}
                        count={ghostOccupants.length}
                        tooltip={`${ghostOccupants.length === 1 ? "Present" : `Occupants (${ghostOccupants.length})`}: ${formatOccupantsSummaryText(ghostOccupants)}`}
                        isHighlighted={isGhostFocusHighlighted}
                        dataTestAttr={{ "data-ghost-occupants": ghost.destination.id }}
                      />
                    )}
                  </g>
                );
              })}
              </g>
  );
};
