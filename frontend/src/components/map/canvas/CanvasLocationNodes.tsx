import type React from "react";
import { Anchor, DoorOpen, UserCheck } from "lucide-react";
import type {
  CompassDirection,
  ExternalMapFocusHighlight,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import {
  formatOccupantsSummaryText,
  type MapOccupantItem,
} from "../../../utils/mapPresence";
import { CanvasPresenceBadge } from "./CanvasPresenceBadge";
import type { MapContextMenuState } from "../MapDialogs";
import { resolveMapIconComponent } from "../mapIcons";
import { advanceCycleSlotEdge } from "../multiEdgeSlots";
import {
  LOCATION_HOVER_RADIUS,
  LOCATION_PORT_RADIUS,
  LOCATION_TILE_HALF,
  LOCATION_TILE_RX,
  LOCATION_TILE_SIZE,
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

export interface CanvasLocationNodesProps {
  projectedTopology: ProjectedDepthTopology;
  fullMapCoords: Record<string, { x: number; y: number }>;
  effectiveLocationMap: Map<string, LocationNode>;
  activeLoc: LocationNode | undefined;
  activeNeighborIds: Set<string>;
  selectedLocation: LocationNode | null;
  selectedContainer: LocationContainer | null;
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
  onReassignEdgeSlot?: (edgeId: string, nextSlot: CompassDirection) => boolean | void;
  onSelectEdgePair?: (edgeId: string) => void;
  selectedEdgeId?: string | null;
  setStatusNotice?: React.Dispatch<React.SetStateAction<string | null>>;
  locationOccupantsById?: Record<string, MapOccupantItem[]>;
  externalFocusHighlight?: ExternalMapFocusHighlight | null;
  pickerMode?: boolean;
  onPickerLocationDoubleClick?: (locationId: string) => void;
  pickerDisabledLocationIds?: ReadonlySet<string>;
  pickerDisabledReasonByLocationId?: ReadonlyMap<string, string>;
}

export const CanvasLocationNodes: React.FC<CanvasLocationNodesProps> = ({
  projectedTopology, fullMapCoords, effectiveLocationMap, activeLoc, activeNeighborIds,
  selectedLocation, selectedContainer, nodeDrag, linkDrag, portReassignDrag,
  hoveredNodeKey, setHoveredNodeKey, activePortPreview, unreachableSet, mode, unlockLore,
  isPanning, isMutatingLocked, occupiedSlotsByLocId, outgoingEdgeByLocSlot,
  armedTouchPort, setArmedTouchPort, hoveredPort, setHoveredPort, isMobileViewport,
  portHitCircleRadius, pendingTapTargetRef, setNodeDrag, setLinkDrag, setPortReassignDrag,
  svgRef, viewportGroupRef, pan, zoom, viewBox, handleSvgContextMenu,
  onReassignEdgeSlot, onSelectEdgePair, selectedEdgeId, setStatusNotice,
  locationOccupantsById, externalFocusHighlight,
  pickerMode = false, onPickerLocationDoubleClick,
  pickerDisabledLocationIds, pickerDisabledReasonByLocationId,
}) => (
  <>
              {/* Visible Level 0 Location & Passage Hub Nodes */}
              {projectedTopology.visibleLocations.map((loc) => {
                const pt = fullMapCoords[loc.id];
                if (!pt) return null;
                const isAnchorOrStart =
                  loc.id === activeLoc?.id || loc.is_starting_location;
                const isNeighbor = activeNeighborIds.has(loc.id);
                const isSelected =
                  !selectedContainer && loc.id === selectedLocation?.id;
                const isPortal = projectedTopology.dynamicPortalIds.has(loc.id);
                const isUnreachable = unreachableSet.has(loc.id);
                const isPickerDisabled = Boolean(
                  pickerMode && pickerDisabledLocationIds?.has(loc.id)
                );
                const pickerTooltip = isPickerDisabled
                  ? pickerDisabledReasonByLocationId?.get(loc.id) ?? "Unavailable"
                  : undefined;
                const isDropHover =
                  nodeDrag?.hoverTarget?.kind === "location" &&
                  nodeDrag.hoverTarget.id === loc.id;
                const isPortPreviewTarget = Boolean(
                  activePortPreview &&
                    (activePortPreview.targetNodeIds?.includes(loc.id) ||
                      (activePortPreview.targetKind === "location" &&
                        activePortPreview.targetNodeId === loc.id))
                );
                const previewTargetSlot =
                  activePortPreview?.targetKind === "location" &&
                  activePortPreview.targetNodeId === loc.id
                    ? activePortPreview.targetSlot
                    : null;

                const IconComp = resolveMapIconComponent(loc.icon, "location");

                const borderColor = isDropHover
                  ? nodeDrag!.hoverTarget!.valid
                    ? "#10b981"
                    : "#f43f5e"
                  : isPortPreviewTarget
                  ? "#fbbf24"
                  : isAnchorOrStart
                  ? "#f59e0b"
                  : isUnreachable
                  ? "#f59e0b"
                  : isSelected
                  ? "#22d3ee"
                  : isNeighbor
                  ? "#0891b2"
                  : "#475569";

                const fillColor = isAnchorOrStart
                  ? "rgba(245, 158, 11, 0.22)"
                  : isNeighbor
                  ? "rgba(6, 182, 212, 0.16)"
                  : "#111827";

                const iconStroke = isAnchorOrStart
                  ? "#fbbf24"
                  : isSelected || isNeighbor
                  ? "#67e8f9"
                  : "#cbd5e1";

                const occupiedSet =
                  occupiedSlotsByLocId.get(loc.id) ?? new Set<CompassDirection>();
                const isReassignSourceHere =
                  (portReassignDrag?.locationId === loc.id &&
                    portReassignDrag.hasMoved) ||
                  (armedTouchPort?.locationId === loc.id &&
                    (armedTouchPort.edgeCount ?? 1) === 1);
                const showPorts =
                  hoveredNodeKey === `loc:${loc.id}` ||
                  isSelected ||
                  Boolean(linkDrag) ||
                  hoveredPort?.locationId === loc.id ||
                  portReassignDrag?.locationId === loc.id ||
                  armedTouchPort?.locationId === loc.id;

                const extExits =
                  projectedTopology.externalPortalsByLocationId[loc.id] ?? [];
                const locOccupants = locationOccupantsById?.[loc.id] ?? [];
                const isFocusHighlighted =
                  externalFocusHighlight?.kind === "location" &&
                  externalFocusHighlight.id === loc.id;

                return (
                  <g
                    key={loc.id}
                    data-node-kind="location"
                    data-node-id={loc.id}
                    data-port-preview-target={isPortPreviewTarget ? "location" : undefined}
                    data-picker-disabled={isPickerDisabled ? "true" : undefined}
                    aria-disabled={isPickerDisabled || undefined}
                    style={{
                      opacity: isPickerDisabled
                        ? isSelected
                          ? 0.58
                          : 0.36
                        : mode === "campaign" && !loc.is_visited && !isSelected
                          ? 0.85
                          : 1,
                    }}
                    onMouseEnter={() => setHoveredNodeKey(`loc:${loc.id}`)}
                    onMouseLeave={() => {
                      setHoveredNodeKey((curr) =>
                        curr === `loc:${loc.id}` ? null : curr
                      );
                      setHoveredPort((curr) =>
                        curr?.locationId === loc.id ? null : curr
                      );
                    }}
                  >
                    {/* Transparent hover buffer bridging gap to compass ports without triggering node drag */}
                    <circle
                      cx={pt.x}
                      cy={pt.y}
                      r={LOCATION_HOVER_RADIUS}
                      fill="transparent"
                    />

                    {/* Interactive location body */}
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
                            kind: "location",
                            id: loc.id,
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
                          kind: "location",
                          id: loc.id,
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
                      onContextMenu={(e) =>
                        handleSvgContextMenu(e, { kind: "location", id: loc.id })
                      }
                      onDoubleClick={(e) => {
                        if (pickerMode && onPickerLocationDoubleClick) {
                          e.stopPropagation();
                          onPickerLocationDoubleClick(loc.id);
                        }
                      }}
                    >
                      {isFocusHighlighted && (
                        <circle
                          cx={pt.x}
                          cy={pt.y}
                          r={27}
                          fill="none"
                          stroke="var(--accent-emerald)"
                          strokeWidth={2.2}
                          className="map-focus-highlight-ring"
                          pointerEvents="none"
                        />
                      )}
                      {/* Selection, Unreachable, or Opposite-Port Preview Ring */}
                      {(isSelected || isUnreachable || isPortPreviewTarget) && (
                        <circle
                          cx={pt.x}
                          cy={pt.y}
                          r={24}
                          fill="none"
                          stroke={
                            isPortPreviewTarget
                              ? "#fbbf24"
                              : isUnreachable
                              ? "#f59e0b"
                              : "#38bdf8"
                          }
                          strokeWidth={isPortPreviewTarget ? 2.4 : 1.8}
                          strokeDasharray={isPortPreviewTarget ? undefined : "3 3"}
                          pointerEvents="none"
                        />
                      )}

                      {/* Node Body: Opaque backing + Rounded Tile Location */}
                      {pickerTooltip && <title>{pickerTooltip}</title>}
                      <rect
                        x={pt.x - LOCATION_TILE_HALF}
                        y={pt.y - LOCATION_TILE_HALF}
                        width={LOCATION_TILE_SIZE}
                        height={LOCATION_TILE_SIZE}
                        rx={LOCATION_TILE_RX}
                        fill="#0b0e14"
                      />
                      <rect
                        x={pt.x - LOCATION_TILE_HALF}
                        y={pt.y - LOCATION_TILE_HALF}
                        width={LOCATION_TILE_SIZE}
                        height={LOCATION_TILE_SIZE}
                        rx={LOCATION_TILE_RX}
                        fill={fillColor}
                        stroke={borderColor}
                        strokeWidth={isAnchorOrStart || isSelected ? 2.2 : 1.7}
                      />

                      <IconComp
                        x={pt.x - 8.5}
                        y={pt.y - 8.5}
                        width={17}
                        height={17}
                        stroke={iconStroke}
                      />

                      {/* Cyan Portal Diamond Badge */}
                      {isPortal && (
                        <g>
                          <polygon
                            points={`${pt.x + 17},${pt.y - 23} ${pt.x + 23},${pt.y - 17} ${pt.x + 17},${pt.y - 11} ${pt.x + 11},${pt.y - 17}`}
                            fill="#083344"
                            stroke="#22d3ee"
                            strokeWidth={1.4}
                          />
                          <DoorOpen
                            x={pt.x + 13.5}
                            y={pt.y - 20.5}
                            width={7}
                            height={7}
                            stroke="#67e8f9"
                          />
                        </g>
                      )}

                      {/* External Spatial Anchor Pin Badge (World Editor & GM Mode only) */}
                      {Boolean(loc.anchor_location_id) &&
                        (mode === "editor" || unlockLore) && (
                        <g>
                          <title>Anchored to external spatial reference</title>
                          <circle
                            cx={pt.x - 17}
                            cy={pt.y + 14}
                            r={6.5}
                            fill="#082f49"
                            stroke="#38bdf8"
                            strokeWidth={1.2}
                          />
                          <Anchor
                            x={pt.x - 20.5}
                            y={pt.y + 10.5}
                            width={7}
                            height={7}
                            stroke="#7dd3fc"
                          />
                        </g>
                      )}

                      {/* Character Starting Location Badge (World Editor only) */}
                      {Boolean(loc.is_character_starting_location) &&
                        !loc.is_starting_location &&
                        mode === "editor" && (
                        <g data-badge="character-spawn">
                          <title>Character Starting Location</title>
                          <circle cx={pt.x + 17} cy={pt.y + 14} r={6.5} fill="#064e3b" stroke="#10b981" strokeWidth={1.2} />
                          <UserCheck x={pt.x + 13.5} y={pt.y + 10.5} width={7} height={7} stroke="#6ee7b7" />
                        </g>
                      )}

                      {/* Live Stationary Occupant Badge (Campaign Mode) */}
                      {mode === "campaign" && locOccupants.length > 0 && (
                        <CanvasPresenceBadge
                          x={pt.x - 17}
                          y={isUnreachable ? pt.y - 3 : pt.y - 17}
                          count={locOccupants.length}
                          tooltip={`${locOccupants.length === 1 ? "Present" : `Occupants (${locOccupants.length})`}: ${formatOccupantsSummaryText(locOccupants)}`}
                          isHighlighted={isFocusHighlighted}
                          dataTestAttr={{ "data-map-occupants": loc.id }}
                        />
                      )}

                      {/* Unlinked / Unreachable warning dot */}
                      {isUnreachable && (
                        <g>
                          <circle
                            cx={pt.x - 17}
                            cy={pt.y - 17}
                            r={6.5}
                            fill="#78350f"
                            stroke="#fbbf24"
                            strokeWidth={1.2}
                          />
                          <text
                            x={pt.x - 17}
                            y={pt.y - 14}
                            textAnchor="middle"
                            fill="#fef3c7"
                            fontSize="8.5"
                            fontWeight="800"
                          >
                            !
                          </text>
                        </g>
                      )}

                      {/* Name Label with opaque stroke halo */}
                      <text
                        x={pt.x}
                        y={pt.y + 30}
                        textAnchor="middle"
                        fill={
                          isAnchorOrStart
                            ? "#fbbf24"
                            : isSelected
                            ? "#f8fafc"
                            : "#cbd5e1"
                        }
                        stroke="#0b0e14"
                        strokeWidth={3}
                        strokeLinejoin="round"
                        paintOrder="stroke"
                        fontSize="10"
                        fontWeight={isAnchorOrStart || isSelected ? "700" : "500"}
                      >
                        {loc.name}
                      </text>

                      {extExits.length > 0 && (
                        <text
                          x={pt.x}
                          y={pt.y + 41}
                          textAnchor="middle"
                          fill="#22d3ee"
                          stroke="#0b0e14"
                          strokeWidth={3}
                          strokeLinejoin="round"
                          paintOrder="stroke"
                          fontSize="8"
                        >
                          ↗ {extExits[0].destination.name}
                          {extExits.length > 1 ? ` +${extExits.length - 1}` : ""}
                        </text>
                      )}
                    </g>

                    {/* Opposite-end reciprocal port highlight when destination node's ports aren't open */}
                    {previewTargetSlot && !showPorts && (() => {
                      const a = COMPASS_ANGLES[previewTargetSlot];
                      const px = pt.x + Math.cos(a) * LOCATION_PORT_RADIUS;
                      const py = pt.y + Math.sin(a) * LOCATION_PORT_RADIUS;
                      return (
                        <g
                          data-port-preview-target-slot={`${loc.id}:${previewTargetSlot}`}
                          pointerEvents="none"
                        >
                          <circle
                            cx={px}
                            cy={py}
                            r={8}
                            fill="rgba(251, 191, 36, 0.28)"
                            stroke="#fbbf24"
                            strokeWidth={1.4}
                          />
                          <circle
                            cx={px}
                            cy={py}
                            r={4.8}
                            fill="#fbbf24"
                            stroke="#fef3c7"
                            strokeWidth={1.4}
                          />
                        </g>
                      );
                    })()}

                    {/* 8 Compass Connection Link Ports */}
                    {showPorts &&
                      !isMutatingLocked &&
                      COMPASS_ORDER.map((slot) => {
                        const a = COMPASS_ANGLES[slot];
                        const px = pt.x + Math.cos(a) * LOCATION_PORT_RADIUS;
                        const py = pt.y + Math.sin(a) * LOCATION_PORT_RADIUS;
                        const outgoingEdges =
                          outgoingEdgeByLocSlot.get(`${loc.id}:${slot}`) ?? [];
                        const outgoingEdge = outgoingEdges[0];
                        const edgeCount = outgoingEdges.length;
                        const isOccupied = occupiedSet.has(slot);
                        const isTargetHovered =
                          linkDrag?.hoverTarget?.kind === "location" &&
                          linkDrag.hoverTarget.id === loc.id &&
                          linkDrag.hoverTarget.slot === slot;
                        const isReassignOrigin =
                          (portReassignDrag?.locationId === loc.id &&
                            portReassignDrag.fromSlot === slot) ||
                          (armedTouchPort?.locationId === loc.id &&
                            armedTouchPort.slot === slot);
                        const isReassignHoverTarget =
                          portReassignDrag?.locationId === loc.id &&
                          portReassignDrag.hasMoved &&
                          portReassignDrag.hoverSlot === slot &&
                          slot !== portReassignDrag.fromSlot;
                        const isReassignCandidate =
                          isReassignSourceHere &&
                          armedTouchPort?.slot !== slot &&
                          portReassignDrag?.fromSlot !== slot;
                        const isOppositePreviewSlot =
                          previewTargetSlot === slot;
                        const isSelfHoveredOccupied =
                          isOccupied &&
                          hoveredPort?.locationId === loc.id &&
                          hoveredPort.slot === slot;

                        const portTooltip = isOccupied && outgoingEdge
                          ? (() => {
                              const destName =
                                effectiveLocationMap.get(outgoingEdge.to_location_id)
                                  ?.name ?? outgoingEdge.to_location_id;
                              const isPreviewMatch =
                                activePortPreview?.fromLocationId === loc.id &&
                                activePortPreview.fromSlot === slot;
                              const summary = isPreviewMatch
                                ? activePortPreview.tooltipText
                                : edgeCount > 1
                                ? `${slot} (${edgeCount}) → ${destName} + ${edgeCount - 1} more`
                                : `${slot} → ${destName}`;
                              return isMobileViewport
                                ? edgeCount > 1
                                  ? `${summary} — tap to cycle or add link`
                                  : `${summary} — tap to move, add link, or inspect`
                                : edgeCount > 1
                                ? `${summary} — drag to add link, click to cycle`
                                : `${summary} — drag around ring to move, drag outward to add link, click to inspect`;
                            })()
                          : isReassignCandidate
                          ? `${slot} — release or tap to move link here`
                          : `${slot} — drag to create a link`;

                        const portCursor =
                          isOccupied
                            ? portReassignDrag?.locationId === loc.id
                              ? "grabbing"
                              : edgeCount > 1
                              ? "crosshair"
                              : "grab"
                            : isReassignCandidate
                            ? "pointer"
                            : "crosshair";

                        const dotRadius =
                          isOppositePreviewSlot || isReassignHoverTarget
                            ? 5.4
                            : isTargetHovered ||
                              isReassignOrigin ||
                              isSelfHoveredOccupied
                            ? 5.0
                            : isReassignCandidate
                            ? 4.2
                            : edgeCount > 1
                            ? 4.6
                            : isOccupied
                            ? 4
                            : 3.4;

                        const dotFill = isReassignHoverTarget
                          ? "#10b981"
                          : isOppositePreviewSlot ||
                            isReassignOrigin ||
                            isSelfHoveredOccupied
                          ? "#fbbf24"
                          : isTargetHovered
                          ? "#22d3ee"
                          : isOccupied
                          ? "#06b6d4"
                          : "#0f172a";

                        const dotStroke = isReassignHoverTarget
                          ? "#a7f3d0"
                          : isOppositePreviewSlot ||
                            isReassignOrigin ||
                            isSelfHoveredOccupied
                          ? "#fef3c7"
                          : isReassignCandidate
                          ? "#22d3ee"
                          : isOccupied
                          ? "#a5f3fc"
                          : "#38bdf8";

                        return (
                          <g
                            key={slot}
                            data-link-port={`${loc.id}:${slot}`}
                            data-port-occupied={isOccupied ? "true" : undefined}
                            data-port-preview-target-slot={
                              isOppositePreviewSlot
                                ? `${loc.id}:${slot}`
                                : undefined
                            }
                            style={{ cursor: portCursor }}
                            onMouseEnter={() => {
                              if (isOccupied) {
                                setHoveredPort({ locationId: loc.id, slot });
                              }
                            }}
                            onMouseLeave={() => {
                              setHoveredPort((curr) =>
                                curr?.locationId === loc.id && curr.slot === slot
                                  ? null
                                  : curr
                              );
                            }}
                            onPointerDown={(ev) => {
                              ev.stopPropagation();
                              const isTouch =
                                ev.pointerType === "touch" || isMobileViewport;

                              const cycleTouchSlot = (currentId: string | null | undefined) => {
                                const next = advanceCycleSlotEdge(outgoingEdges, currentId, effectiveLocationMap);
                                if (!next) return;
                                onSelectEdgePair?.(next.edge.id);
                                setArmedTouchPort({ locationId: loc.id, edgeId: next.edge.id, slot, edgeCount });
                                setStatusNotice?.(`Selected link ${next.index + 1}/${edgeCount} on ${slot} (${next.destName}).`);
                              };

                              // Mobile two-tap: tap another port to move single link, or same port to cycle/inspect
                              if (armedTouchPort && armedTouchPort.locationId === loc.id) {
                                const armedCount = armedTouchPort.edgeCount ?? 1;
                                if (armedTouchPort.slot !== slot) {
                                  if (armedCount === 1) {
                                    onReassignEdgeSlot?.(armedTouchPort.edgeId, slot);
                                    setArmedTouchPort(null);
                                    return;
                                  }
                                  setArmedTouchPort(null);
                                } else {
                                  if (edgeCount >= 2) {
                                    cycleTouchSlot(selectedEdgeId ?? armedTouchPort.edgeId);
                                    return;
                                  }
                                  const edgeIdToInspect = armedTouchPort.edgeId;
                                  setArmedTouchPort(null);
                                  onSelectEdgePair?.(edgeIdToInspect);
                                  return;
                                }
                              }

                              if (isOccupied && outgoingEdge) {
                                if (isTouch) {
                                  if (edgeCount >= 2) {
                                    cycleTouchSlot(selectedEdgeId);
                                  } else {
                                    setArmedTouchPort({ locationId: loc.id, edgeId: outgoingEdge.id, slot, edgeCount: 1 });
                                  }
                                  return;
                                }
                                if (edgeCount === 1 && setPortReassignDrag) {
                                  setPortReassignDrag({
                                    locationId: loc.id, edgeId: outgoingEdge.id, fromSlot: slot,
                                    pointerId: ev.pointerId, pointerType: ev.pointerType,
                                    startClientX: ev.clientX, startClientY: ev.clientY,
                                    startX: px, startY: py, currX: px, currY: py,
                                    hasMoved: false, hoverSlot: slot, hoverSlotBlocked: false,
                                  });
                                  return;
                                }
                              }

                              setArmedTouchPort(null);
                              setLinkDrag({
                                sourceKind: "location",
                                sourceId: loc.id,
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
                            <title>{portTooltip}</title>
                            <circle
                              cx={px}
                              cy={py}
                              r={portHitCircleRadius}
                              fill="transparent"
                            />
                            {(isOppositePreviewSlot || isReassignOrigin) && (
                              <circle
                                cx={px}
                                cy={py}
                                r={8}
                                fill="rgba(251, 191, 36, 0.24)"
                                stroke="#fbbf24"
                                strokeWidth={1.2}
                                pointerEvents="none"
                              />
                            )}
                            {isReassignCandidate && !isReassignHoverTarget && (
                              <circle
                                cx={px}
                                cy={py}
                                r={6.8}
                                fill="rgba(34, 211, 238, 0.14)"
                                stroke="#22d3ee"
                                strokeWidth={1}
                                strokeDasharray="2 2"
                                pointerEvents="none"
                              />
                            )}
                            {edgeCount > 1 && (
                              <circle
                                cx={px}
                                cy={py}
                                r={dotRadius + 2.4}
                                fill="none"
                                stroke="#22d3ee"
                                strokeWidth={1.1}
                                pointerEvents="none"
                              />
                            )}
                            <circle
                              cx={px}
                              cy={py}
                              r={dotRadius}
                              fill={dotFill}
                              stroke={dotStroke}
                              strokeWidth={1.3}
                              pointerEvents="none"
                            />
                            {edgeCount > 1 && (
                              <g pointerEvents="none">
                                <circle
                                  cx={px + 5.8}
                                  cy={py - 5.8}
                                  r={4.8}
                                  fill="#083344"
                                  stroke="#22d3ee"
                                  strokeWidth={0.9}
                                />
                                <text
                                  x={px + 5.8}
                                  y={py - 3.6}
                                  textAnchor="middle"
                                  fontSize={6.5}
                                  fontWeight={700}
                                  fill="#a5f3fc"
                                >
                                  {edgeCount}
                                </text>
                              </g>
                            )}
                          </g>
                        );
                      })}
                  </g>
                );
              })}
  </>
);
