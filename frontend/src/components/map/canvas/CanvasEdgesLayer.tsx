import type React from "react";
import { AlertTriangle, ArrowUpDown, EyeOff, KeyRound, Lock, LockOpen, Sparkles } from "lucide-react";
import type { MapContextMenuState } from "../MapDialogs";
import { LOCATION_PORT_RADIUS } from "../mapGeometry";
import {
  COMPASS_ANGLES,
  type LinkDragState,
  type PortConnectionPreview,
  type PortReassignDragState,
} from "../topologyProjection";
import type {
  CanvasPendingTapTarget,
  RenderedEdgeModel,
} from "./canvasTypes";

export interface CanvasEdgesLayerProps {
  renderedEdges: RenderedEdgeModel[];
  activePortPreview: PortConnectionPreview | null;
  isEditorQuickDeleteEnabled: boolean;
  isMobileViewport: boolean;
  isPanning: boolean;
  inlineEdgeEdit: { edgeId: string; midX: number; midY: number; value: string } | null;
  activeInlineEdge: {
    edgeId: string;
    midX: number;
    midY: number;
    value: string;
    fallbackMeters: number;
    speedModifier: number;
    pairKey: string | null;
  } | null;
  linkDrag: LinkDragState | null;
  portReassignDrag: PortReassignDragState | null;
  fullMapCoords: Record<string, { x: number; y: number }>;
  lastTouchEdgePreviewAtRef: React.MutableRefObject<number>;
  pendingTapTargetRef: React.MutableRefObject<CanvasPendingTapTarget>;
  enterEdgeHover: (pairKey: string) => void;
  leaveEdgeHover: (pairKey: string) => void;
  selectRenderedEdge: (
    edge: RenderedEdgeModel["edge"],
    passagePairCount: number
  ) => void;
  openEdgeEditor: (
    ev: React.MouseEvent,
    edge: RenderedEdgeModel["edge"],
    clipped: RenderedEdgeModel["clipped"],
    passagePairCount: number,
    pairKey?: string
  ) => void;
  toggleBadgeTimePreview: (pairKey: string) => void;
  handleSvgContextMenu: (
    e: React.MouseEvent,
    target?: MapContextMenuState["target"]
  ) => void;
}

export const CanvasEdgesLayer: React.FC<CanvasEdgesLayerProps> = ({
  renderedEdges,
  activePortPreview,
  isEditorQuickDeleteEnabled,
  isMobileViewport,
  isPanning,
  inlineEdgeEdit,
  activeInlineEdge,
  linkDrag,
  portReassignDrag,
  fullMapCoords,
  lastTouchEdgePreviewAtRef,
  pendingTapTargetRef,
  enterEdgeHover,
  leaveEdgeHover,
  selectRenderedEdge,
  openEdgeEditor,
  toggleBadgeTimePreview,
  handleSvgContextMenu,
}) => (
  <>
              {/* Layer 1: Edge Lines & Active Link Rubber-Band */}
              <g data-layer="edge-lines">
                {renderedEdges.map(
                  ({
                    edge,
                    clipped,
                    isDirect,
                    isSelected,
                    blockedCue,
                    accessCueKind = blockedCue ? "blocked" : "none",
                    secretCue,
                    hasNonEuclideanCue,
                    hasVerticalCue,
                    reconcileAdj,
                    hoverTitle,
                    passagePairCount,
                    pairKey,
                    isGhost,
                  }) => {
                  const isPortPreviewed = Boolean(
                    activePortPreview &&
                      (activePortPreview.edgePairKeys?.includes(pairKey) ||
                        activePortPreview.edgePairKey === pairKey)
                  );
                  const lineStroke = isPortPreviewed
                    ? "#fbbf24"
                    : reconcileAdj
                    ? "#fbbf24"
                    : isSelected
                    ? "#22d3ee"
                    : secretCue
                    ? "#a78bfa"
                    : hasNonEuclideanCue
                    ? "#c084fc"
                    : isGhost
                    ? isDirect
                      ? "#22d3ee"
                      : "#64748b"
                    : blockedCue
                    ? "#fb7185"
                    : accessCueKind === "accessible"
                    ? "#f59e0b"
                    : accessCueKind === "branch_unlocked"
                    ? "#10b981"
                    : isDirect
                    ? "#06b6d4"
                    : edge.isAggregated
                    ? "#475569"
                    : "#334155";
                  const lineDash = secretCue
                    ? "6 4"
                    : hasNonEuclideanCue
                    ? "7 3 2 3"
                    : isGhost
                    ? "5 4"
                    : blockedCue || accessCueKind === "accessible"
                    ? "4 3"
                    : hasVerticalCue
                    ? "2 3"
                    : edge.isAggregated
                    ? "2 2"
                    : undefined;
                  const lineOpacity = isPortPreviewed || isSelected
                    ? 1
                    : secretCue
                    ? 0.85
                    : isGhost
                    ? isDirect
                      ? 0.85
                      : 0.6
                    : blockedCue
                    ? 0.9
                    : accessCueKind === "accessible" || accessCueKind === "branch_unlocked"
                    ? 0.95
                    : 1;
                  const lineWidth = isPortPreviewed
                    ? edge.isAggregated
                      ? 3.8
                      : 3.4
                    : isSelected
                    ? edge.isAggregated
                      ? 3.2
                      : 2.8
                    : edge.isAggregated
                    ? isDirect
                      ? 2.8
                      : 2.0
                    : isDirect
                    ? 2.4
                    : 1.5;
                  return (
                    <g
                      key={edge.id}
                      data-edge-selected={isSelected ? "true" : undefined}
                      data-port-preview-edge={isPortPreviewed ? "true" : undefined}
                      onMouseEnter={() => {
                        if (isEditorQuickDeleteEnabled) enterEdgeHover(pairKey);
                      }}
                      onMouseLeave={() => leaveEdgeHover(pairKey)}
                      onPointerDown={(ev) => {
                        if (ev.button !== 0) return;
                        if (ev.pointerType === "touch" || isMobileViewport) {
                          pendingTapTargetRef.current = {
                            kind: "edge-select",
                            select: () =>
                              selectRenderedEdge(edge, passagePairCount),
                          };
                        } else {
                          ev.stopPropagation();
                        }
                      }}
                      onClick={(ev) => {
                        ev.stopPropagation();
                        if (isPanning) return;
                        selectRenderedEdge(edge, passagePairCount);
                      }}
                      onContextMenu={(ev) =>
                        handleSvgContextMenu(ev, {
                          kind: "edge",
                          edgeId: edge.rawEdge.id,
                          ...(edge.isAggregated && edge.groupedEdges?.length
                            ? {
                                groupedEdgeIds: edge.groupedEdges.map((ge) => ge.id),
                                pairCount: passagePairCount,
                              }
                            : {}),
                        })
                      }
                      onDoubleClick={(ev) =>
                        openEdgeEditor(ev, edge, clipped, passagePairCount, pairKey)
                      }
                    >
                      <title>{hoverTitle}</title>
                      {/* Invisible wide hit-target so thin lines hover & click cleanly */}
                      <line
                        x1={clipped.x1}
                        y1={clipped.y1}
                        x2={clipped.x2}
                        y2={clipped.y2}
                        stroke="transparent"
                        strokeWidth={14}
                        style={{ cursor: isPanning ? "grabbing" : "pointer" }}
                      />
                      <line
                        x1={clipped.x1}
                        y1={clipped.y1}
                        x2={clipped.x2}
                        y2={clipped.y2}
                        stroke={lineStroke}
                        strokeOpacity={lineOpacity}
                        strokeWidth={lineWidth}
                        strokeDasharray={lineDash}
                        pointerEvents="none"
                      />
                    </g>
                  );
                })}

                {/* Rubber-band Link Creation Line */}
                {linkDrag && (
                  <line
                    x1={linkDrag.startX}
                    y1={linkDrag.startY}
                    x2={linkDrag.currX}
                    y2={linkDrag.currY}
                    stroke="#22d3ee"
                    strokeWidth={2}
                    strokeDasharray="4 3"
                    pointerEvents="none"
                  />
                )}

                {/* Port Reassignment Guide Line (same-node slot move) */}
                {portReassignDrag?.hasMoved && (() => {
                  const locPt = fullMapCoords[portReassignDrag.locationId];
                  let endX = portReassignDrag.currX;
                  let endY = portReassignDrag.currY;
                  if (locPt && portReassignDrag.hoverSlot && !portReassignDrag.hoverSlotBlocked) {
                    const a = COMPASS_ANGLES[portReassignDrag.hoverSlot];
                    endX = locPt.x + Math.cos(a) * LOCATION_PORT_RADIUS;
                    endY = locPt.y + Math.sin(a) * LOCATION_PORT_RADIUS;
                  }
                  return (
                    <line
                      x1={portReassignDrag.startX}
                      y1={portReassignDrag.startY}
                      x2={endX}
                      y2={endY}
                      stroke={
                        portReassignDrag.hoverSlotBlocked
                          ? "#f43f5e"
                          : portReassignDrag.hoverSlot &&
                            portReassignDrag.hoverSlot !== portReassignDrag.fromSlot
                          ? "#10b981"
                          : "#fbbf24"
                      }
                      strokeWidth={2}
                      strokeDasharray="3 2"
                      pointerEvents="none"
                    />
                  );
                })()}
              </g>

              {/* Layer 2: Opaque Distance Badges (painted above all edge lines) */}
              <g data-layer="edge-badges">
                {renderedEdges.map(
                  ({
                    edge,
                    clipped,
                    isDirect,
                    isSelected,
                    blockedCue,
                    accessCueKind = blockedCue ? "blocked" : "none",
                    secretCue,
                    hasLockedCue,
                    hasNonEuclideanCue,
                    hasVerticalCue,
                    edgeDiag,
                    reconcileAdj,
                    extraIconW,
                    showLabel,
                    labelText,
                    isTimePreview,
                    hoverTitle,
                    passagePairCount,
                    badgeWidth,
                    hitWidth,
                    pairKey,
                  }) => {
                    if (!showLabel) return null;
                    if (
                      activeInlineEdge &&
                      (activeInlineEdge.pairKey === pairKey ||
                        inlineEdgeEdit?.edgeId === edge.rawEdge.id)
                    ) {
                      return null;
                    }
                    const isPortPreviewed = Boolean(
                      activePortPreview &&
                        (activePortPreview.edgePairKeys?.includes(pairKey) ||
                          activePortPreview.edgePairKey === pairKey)
                    );
                    const badgeStroke = isPortPreviewed
                      ? "#fbbf24"
                      : reconcileAdj
                      ? "#fbbf24"
                      : isSelected
                      ? "#22d3ee"
                      : edgeDiag
                      ? edgeDiag.severity === "error"
                        ? "#fb7185"
                        : "#fbbf24"
                      : isTimePreview
                      ? "#f59e0b"
                      : hasNonEuclideanCue
                      ? "#c084fc"
                      : secretCue
                      ? "#a78bfa"
                      : blockedCue
                      ? "#fb7185"
                      : accessCueKind === "accessible"
                      ? "#f59e0b"
                      : accessCueKind === "branch_unlocked"
                      ? "#10b981"
                      : hasLockedCue
                      ? "#38bdf8"
                      : isDirect
                      ? "#0891b2"
                      : "#334155";
                    const iconStartX = clipped.midX - badgeWidth / 2 + 4;
                    let iconCursorX = iconStartX;
                    const badgeIcons: React.ReactNode[] = [];
                    if (secretCue) {
                      badgeIcons.push(
                        <EyeOff
                          key="secret"
                          size={8.5}
                          x={iconCursorX}
                          y={clipped.midY - 5.25}
                          color="#c084fc"
                        />
                      );
                      iconCursorX += 10;
                    }
                    if (blockedCue) {
                      badgeIcons.push(
                        <Lock
                          key="blocked"
                          size={8.5}
                          x={iconCursorX}
                          y={clipped.midY - 5.25}
                          color="#fb7185"
                        />
                      );
                      iconCursorX += 10;
                    } else if (accessCueKind === "accessible") {
                      badgeIcons.push(
                        <KeyRound
                          key="accessible"
                          size={8.5}
                          x={iconCursorX}
                          y={clipped.midY - 5.25}
                          color="#fbbf24"
                        />
                      );
                      iconCursorX += 10;
                    } else if (accessCueKind === "branch_unlocked") {
                      badgeIcons.push(
                        <LockOpen
                          key="branch-unlocked"
                          size={8.5}
                          x={iconCursorX}
                          y={clipped.midY - 5.25}
                          color="#34d399"
                        />
                      );
                      iconCursorX += 10;
                    }
                    if (hasNonEuclideanCue) {
                      badgeIcons.push(
                        <Sparkles
                          key="noneuc"
                          size={8.5}
                          x={iconCursorX}
                          y={clipped.midY - 5.25}
                          color="#c084fc"
                        />
                      );
                      iconCursorX += 10;
                    }
                    if (hasLockedCue) {
                      badgeIcons.push(
                        <Lock
                          key="locked"
                          size={8.5}
                          x={iconCursorX}
                          y={clipped.midY - 5.25}
                          color="#38bdf8"
                        />
                      );
                      iconCursorX += 10;
                    }
                    if (hasVerticalCue) {
                      badgeIcons.push(
                        <ArrowUpDown
                          key="vertical"
                          size={8.5}
                          x={iconCursorX}
                          y={clipped.midY - 5.25}
                          color="#6ee7b7"
                        />
                      );
                      iconCursorX += 10;
                    }
                    if (edgeDiag) {
                      badgeIcons.push(
                        <AlertTriangle
                          key="diag"
                          size={8.5}
                          x={iconCursorX}
                          y={clipped.midY - 5.25}
                          color={
                            edgeDiag.severity === "error" ? "#fb7185" : "#fbbf24"
                          }
                        />
                      );
                      iconCursorX += 10;
                    }
                    return (
                      <g
                        key={`badge-${edge.id}`}
                        data-badge-mode={isTimePreview ? "time" : "distance"}
                        style={{ cursor: isPanning ? "grabbing" : "pointer" }}
                        onPointerDown={(ev) => {
                          if (ev.button !== 0) return;
                          if (ev.pointerType === "touch" || isMobileViewport) {
                            pendingTapTargetRef.current = {
                              kind: "edge-select",
                              select: () =>
                                selectRenderedEdge(edge, passagePairCount),
                            };
                          } else {
                            ev.stopPropagation();
                          }
                        }}
                        onClick={(ev) => {
                          ev.stopPropagation();
                          if (
                            isPanning ||
                            Date.now() - lastTouchEdgePreviewAtRef.current < 400
                          ) {
                            return;
                          }
                          if (ev.shiftKey) {
                            toggleBadgeTimePreview(pairKey);
                          } else {
                            selectRenderedEdge(edge, passagePairCount);
                          }
                        }}
                        onMouseEnter={() => {
                          if (isEditorQuickDeleteEnabled) enterEdgeHover(pairKey);
                        }}
                        onMouseLeave={() => leaveEdgeHover(pairKey)}
                        onContextMenu={(ev) =>
                          handleSvgContextMenu(ev, {
                            kind: "edge",
                            edgeId: edge.rawEdge.id,
                            ...(edge.isAggregated && edge.groupedEdges?.length
                              ? {
                                  groupedEdgeIds: edge.groupedEdges.map((ge) => ge.id),
                                  pairCount: passagePairCount,
                                }
                              : {}),
                          })
                        }
                        onDoubleClick={(ev) =>
                          openEdgeEditor(ev, edge, clipped, passagePairCount, pairKey)
                        }
                      >
                        <title>{hoverTitle}</title>
                        <rect
                          x={clipped.midX - hitWidth / 2}
                          y={clipped.midY - 9}
                          width={hitWidth}
                          height={16}
                          fill="transparent"
                        />
                        <rect
                          x={clipped.midX - badgeWidth / 2}
                          y={clipped.midY - 9}
                          width={badgeWidth}
                          height={16}
                          rx={4}
                          fill="#0b0e14"
                          fillOpacity={1}
                          stroke={badgeStroke}
                          strokeWidth={isSelected ? 1.4 : 1}
                        />
                        {badgeIcons}
                        <text
                          x={clipped.midX + extraIconW / 2}
                          y={clipped.midY + 2}
                          textAnchor="middle"
                          fill={
                            reconcileAdj
                              ? "#fde68a"
                              : isTimePreview
                              ? "#fde68a"
                              : secretCue || hasNonEuclideanCue
                              ? "#ddd6fe"
                              : isSelected || isDirect
                              ? "#67e8f9"
                              : "#94a3b8"
                          }
                          fontSize="8.2"
                          fontWeight="600"
                        >
                          {labelText}
                        </text>
                      </g>
                    );
                  }
                )}
              </g>
  </>
);

export interface CanvasEdgeQuickDeleteLayerProps {
  isEditorQuickDeleteEnabled: boolean;
  hoveredEdgePairKey: string | null;
  renderedEdges: RenderedEdgeModel[];
  enterEdgeHover: (pairKey: string) => void;
  leaveEdgeHover: (pairKey: string) => void;
  cancelEdgeHoverClear: () => void;
  setHoveredEdgePairKey: React.Dispatch<React.SetStateAction<string | null>>;
  handleDeleteEdgeGroup: (edgeIds: string[]) => void;
  handleDeleteEdge: (edgeId: string) => void;
}

export const CanvasEdgeQuickDeleteLayer: React.FC<CanvasEdgeQuickDeleteLayerProps> = ({
  isEditorQuickDeleteEnabled,
  hoveredEdgePairKey,
  renderedEdges,
  enterEdgeHover,
  leaveEdgeHover,
  cancelEdgeHoverClear,
  setHoveredEdgePairKey,
  handleDeleteEdgeGroup,
  handleDeleteEdge,
}) =>
  isEditorQuickDeleteEnabled ? (
    <g data-layer="edge-quick-delete">
      {hoveredEdgePairKey &&
        renderedEdges.map(({ edge, clipped, showLabel, passagePairCount, badgeWidth, pairKey }) => {
          if (!showLabel || hoveredEdgePairKey !== pairKey) return null;
          // Anchor compact circled X on the top-right corner of the distance badge
          const qx = clipped.midX + badgeWidth / 2 - 1;
          const qy = clipped.midY - 9;
          const deleteTitle =
            edge.isAggregated && passagePairCount > 1
              ? `Delete all ${passagePairCount} linked passages`
              : "Delete link";
          return (
            <g
              key={`quick-del-${pairKey}`}
              data-edge-quick-delete={edge.id}
              style={{ cursor: "pointer" }}
              onMouseEnter={() => enterEdgeHover(pairKey)}
              onMouseLeave={() => leaveEdgeHover(pairKey)}
              onMouseDown={(ev) => {
                ev.preventDefault();
                ev.stopPropagation();
              }}
              onPointerDown={(ev) => {
                ev.preventDefault();
                ev.stopPropagation();
              }}
              onDoubleClick={(ev) => ev.stopPropagation()}
              onClick={(ev) => {
                ev.stopPropagation();
                cancelEdgeHoverClear();
                setHoveredEdgePairKey(null);
                if (edge.isAggregated && edge.groupedEdges?.length) {
                  handleDeleteEdgeGroup(edge.groupedEdges.map((ge) => ge.id));
                } else {
                  handleDeleteEdge(edge.rawEdge.id);
                }
              }}
            >
              <title>{deleteTitle}</title>
              {/* Invisible hover bridge over top-right corner of badge */}
              <rect
                x={clipped.midX + badgeWidth / 2 - 14}
                y={qy - 9}
                width={24}
                height={20}
                fill="transparent"
              />
              <circle cx={qx} cy={qy} r={9} fill="transparent" />
              <circle cx={qx} cy={qy} r={5.5} fill="#0b0e14" stroke="#f43f5e" strokeWidth={1.3} />
              <line
                x1={qx - 2.1}
                y1={qy - 2.1}
                x2={qx + 2.1}
                y2={qy + 2.1}
                stroke="#fb7185"
                strokeWidth={1.4}
                strokeLinecap="round"
              />
              <line
                x1={qx + 2.1}
                y1={qy - 2.1}
                x2={qx - 2.1}
                y2={qy + 2.1}
                stroke="#fb7185"
                strokeWidth={1.4}
                strokeLinecap="round"
              />
            </g>
          );
        })}
    </g>
  ) : null;
