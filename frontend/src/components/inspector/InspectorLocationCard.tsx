import React, { useId, useRef, useState } from "react";
import {
  CheckCircle2, ChevronDown, ChevronRight, Compass, DoorClosed, DoorOpen,
  Globe, Lock, Maximize2, PanelRightClose, X,
} from "lucide-react";
import type { RightPanelMode } from "../../utils/campaignLayout";
import type {
  CampaignStateBundle,
  CompassDirection,
  LocationContainer,
  LocationNode,
  LocationOverrideOptions,
  NeighborLocationView,
} from "../../types";
import { LocationOverrideButton } from "./LocationOverrideButton";
import { MiniMapClusterPreview } from "./MiniMapClusterPreview";
import { MiniMapPresenceLayer } from "./MiniMapPresenceLayer";
import { MiniMapSelectedOccupants } from "./MiniMapSelectedOccupants";
import {
  buildMiniMapSlotGroups,
  formatSlotDistanceSummary,
  type MiniMapSlotGroup,
} from "./miniMapClusters";
import { COMPASS_ANGLES } from "../map/topologyProjection";
import type {
  MinimapHoverHighlight,
  VisibleMapPresenceModel,
} from "../../utils/mapPresence";
import { resolveMapIconComponent } from "../map/mapIcons";
import {
  formatDistanceCompact,
  formatExitTravelPhrase,
} from "../../utils/spatialDistance";
import { isNeighborVisibleAndBlocked } from "../../utils/knockSlashHelpers";
import {
  beginMiniMapTouchTap,
  cancelMiniMapTouchTap,
  completeMiniMapTouchTap,
  computeBoundaryMarkerTicks,
  createMiniMapTouchGestureState,
  ENVELOPE_ARM_RADIUS,
  ENVELOPE_BORDER_WIDTH,
  ENVELOPE_HUB_RADIUS,
  ENVELOPE_TIP_RADIUS,
  MINI_MAP_HEIGHT,
  MINI_MAP_RX,
  MINI_MAP_RY,
  MINI_MAP_WIDTH,
  type MiniMapOpenIntent,
  type MiniMapTouchGestureState,
  moveMiniMapTouchTap,
  resolveExternalContainerLabel,
  shouldSuppressSyntheticDblClick,
} from "./miniMapGeometry";

const HALO_TEXT_STYLE: React.CSSProperties = {
  paintOrder: "stroke",
  stroke: "#0b0e14",
  strokeWidth: 3,
  strokeLinejoin: "round",
};

export interface InspectorLocationCardProps {
  bundle: CampaignStateBundle;
  activeLoc: LocationNode;
  pendingLocationOverrideId?: string | null;
  selectedLocId: string;
  setSelectedLocId: React.Dispatch<React.SetStateAction<string>>;
  selectedLocation: LocationNode;
  selectedNeighbor:
    | (NeighborLocationView & { slot: CompassDirection })
    | undefined;
  immediateNeighbors: Array<NeighborLocationView & { slot: CompassDirection }>;
  miniMapSlots?: MiniMapSlotGroup[];
  selectedClusterSlot?: CompassDirection | null;
  onSelectClusterSlot?: (slot: CompassDirection | null) => void;
  miniMapCenter: { x: number; y: number };
  miniMapCoords: Record<
    string,
    { x: number; y: number; slot?: CompassDirection }
  >;
  miniDynamicPortalIds: Set<string>;
  containerMap: Map<string, LocationContainer>;
  activeBreadcrumbChain: LocationContainer[];
  showExits: boolean;
  setShowExits: React.Dispatch<React.SetStateAction<boolean>>;
  isOverriding: boolean;
  coLocatedPartyNpcs?: Array<{ id: string; name: string }>;
  onOverrideLocation?: (
    locationId: string,
    options?: LocationOverrideOptions
  ) => Promise<void> | void;
  handleOverrideClick: (
    targetLocId: string,
    options?: LocationOverrideOptions
  ) => Promise<void>;
  handleOpenFullMap: (intent?: MiniMapOpenIntent) => void;
  onOpenWorldSheet?: () => void;
  panelId?: string;
  mode?: RightPanelMode;
  onClose?: () => void;
  mapPresence?: VisibleMapPresenceModel;
  hoverHighlight?: MinimapHoverHighlight | null;
  onKnockExit?: (locationName: string, locationId: string) => void;
}

export const InspectorLocationCard: React.FC<InspectorLocationCardProps> = ({
  bundle, activeLoc, pendingLocationOverrideId, selectedLocId, setSelectedLocId,
  selectedLocation, selectedNeighbor, immediateNeighbors, miniMapSlots,
  selectedClusterSlot, onSelectClusterSlot, miniMapCenter, miniMapCoords,
  miniDynamicPortalIds, containerMap, activeBreadcrumbChain, showExits, setShowExits,
  isOverriding, coLocatedPartyNpcs = [], onOverrideLocation, handleOverrideClick,
  handleOpenFullMap, onOpenWorldSheet, panelId, mode = "expanded", onClose,
  mapPresence, hoverHighlight = null, onKnockExit,
}) => {
  const [internalClusterSlot, setInternalClusterSlot] = useState<CompassDirection | null>(null);
  const activeClusterSlot =
    selectedClusterSlot !== undefined ? selectedClusterSlot : internalClusterSlot;
  const selectClusterSlot = (slot: CompassDirection | null) => {
    if (onSelectClusterSlot) onSelectClusterSlot(slot);
    else setInternalClusterSlot(slot);
  };
  const selectLocationId: React.Dispatch<React.SetStateAction<string>> = (action) => {
    if (onSelectClusterSlot) onSelectClusterSlot(null);
    else setInternalClusterSlot(null);
    setSelectedLocId(action);
  };
  const resolvedSlotGroups =
    miniMapSlots ?? buildMiniMapSlotGroups({ activeLoc, neighbors: immediateNeighbors, containerMap });
  const selectedClusterGroup = activeClusterSlot
    ? resolvedSlotGroups.find((g) => g.kind === "cluster" && g.slot === activeClusterSlot) ?? null
    : null;
  const getSlotCoord = (group: MiniMapSlotGroup) => {
    for (const nb of group.neighbors) {
      const pt = miniMapCoords[nb.destination.id];
      if (pt) return pt;
    }
    const angle = COMPASS_ANGLES[group.slot];
    return {
      x: Math.round(miniMapCenter.x + Math.cos(angle) * MINI_MAP_RX),
      y: Math.round(miniMapCenter.y + Math.sin(angle) * MINI_MAP_RY),
      slot: group.slot,
    };
  };
  const maskUid = useId().replace(/:/g, "");
  const fillMaskId = `minimap-env-fill-${maskUid}`;
  const borderMaskId = `minimap-env-border-${maskUid}`;
  const touchGestureRef = useRef<MiniMapTouchGestureState>(
    createMiniMapTouchGestureState()
  );

  const handleElementDoubleClick = (
    e: React.MouseEvent,
    intent: MiniMapOpenIntent
  ) => {
    e.stopPropagation();
    if (shouldSuppressSyntheticDblClick(touchGestureRef.current, Date.now())) {
      return;
    }
    handleOpenFullMap(intent);
  };

  const makeTouchHandlers = (
    targetKey: string,
    intent: MiniMapOpenIntent,
    stopPropagation: boolean
  ) => ({
    onPointerDown: (e: React.PointerEvent) => {
      if (e.pointerType !== "touch") return;
      if (stopPropagation) e.stopPropagation();
      touchGestureRef.current = beginMiniMapTouchTap(touchGestureRef.current, {
        pointerId: e.pointerId,
        targetKey,
        clientX: e.clientX,
        clientY: e.clientY,
      });
    },
    onPointerMove: (e: React.PointerEvent) => {
      if (e.pointerType !== "touch") return;
      if (stopPropagation) e.stopPropagation();
      touchGestureRef.current = moveMiniMapTouchTap(touchGestureRef.current, {
        pointerId: e.pointerId,
        clientX: e.clientX,
        clientY: e.clientY,
      });
    },
    onPointerUp: (e: React.PointerEvent) => {
      if (e.pointerType !== "touch") return;
      if (stopPropagation) e.stopPropagation();
      const result = completeMiniMapTouchTap(touchGestureRef.current, {
        pointerId: e.pointerId,
        targetKey,
        clientX: e.clientX,
        clientY: e.clientY,
        now: Date.now(),
      });
      touchGestureRef.current = result.state;
      if (result.triggered) {
        handleOpenFullMap(intent);
      }
    },
    onPointerCancel: (e: React.PointerEvent) => {
      if (e.pointerType !== "touch") return;
      if (stopPropagation) e.stopPropagation();
      touchGestureRef.current = cancelMiniMapTouchTap(
        touchGestureRef.current,
        e.pointerId
      );
    },
  });

  const activeCont = activeLoc.container_id
    ? containerMap.get(activeLoc.container_id) ?? null
    : null;
  const activeContIcon = activeCont
    ? resolveMapIconComponent(activeCont.icon, "container", activeCont.depth)
    : null;

  const sameContainerPts = activeCont
    ? resolvedSlotGroups.flatMap((group) => {
        if (!group.allSameContainer) return [];
        const pt = getSlotCoord(group);
        return [{ id: `${group.slot}:${group.neighbors[0]?.destination.id ?? ""}`, ...pt }];
      })
    : [];

  const renderUnionShapes = (fillColor: string, pad = 0) => (
    <>
      <circle
        cx={miniMapCenter.x}
        cy={miniMapCenter.y}
        r={ENVELOPE_HUB_RADIUS + pad}
        fill={fillColor}
      />
      {sameContainerPts.map((pt) => (
        <React.Fragment key={pt.id}>
          <line
            x1={miniMapCenter.x}
            y1={miniMapCenter.y}
            x2={pt.x}
            y2={pt.y}
            stroke={fillColor}
            strokeWidth={(ENVELOPE_ARM_RADIUS + pad) * 2}
            strokeLinecap="round"
          />
          <circle
            cx={pt.x}
            cy={pt.y}
            r={ENVELOPE_TIP_RADIUS + pad}
            fill={fillColor}
          />
        </React.Fragment>
      ))}
    </>
  );

  return (
      <div className="inspector-card">
        <div className="sidebar-label inspector-map-header">
          <span
            className="inspector-map-title"
            title={`Adjacent Map (${immediateNeighbors.length} ${immediateNeighbors.length === 1 ? "exit" : "exits"})`}
          >
            <Compass size={13} color="var(--accent-cyan)" />
            <span>Map</span>
          </span>
          <div className="inspector-map-actions">
            {onOpenWorldSheet && (
              <button
                type="button"
                className="btn inspector-map-action-btn"
                onClick={onOpenWorldSheet}
                title="Open World Sheet & campaign World Settings"
                aria-label="Open World Sheet & campaign World Settings"
              >
                <Globe size={11} />
                <span>World</span>
              </button>
            )}
            <button
              type="button"
              className="btn inspector-map-action-btn"
              onClick={() => handleOpenFullMap({ kind: "active" })}
              title={`Expand full zoomable world map (${bundle.visible_locations.length} locations)`}
              aria-label={`Expand Map (${bundle.visible_locations.length})`}
            >
              <Maximize2 size={11} />
              <span>{bundle.visible_locations.length}</span>
            </button>
            {onClose && (
              <button
                type="button"
                className="btn btn-ghost inspector-collapse-btn"
                onClick={onClose}
                title={mode === "overlay" ? "Close inspector" : "Collapse inspector"}
                aria-label={mode === "overlay" ? "Close inspector" : "Collapse inspector"}
                aria-expanded={mode !== "hidden"}
                aria-controls={panelId}
              >
                {mode === "overlay" ? <X size={15} /> : <PanelRightClose size={15} />}
              </button>
            )}
          </div>
        </div>

        <svg
          width="100%"
          height={MINI_MAP_HEIGHT}
          viewBox={`0 0 ${MINI_MAP_WIDTH} ${MINI_MAP_HEIGHT}`}
          className="inspector-minimap-svg"
          onDoubleClick={(e) => handleElementDoubleClick(e, { kind: "empty" })}
          {...makeTouchHandlers("empty", { kind: "empty" }, false)}
          style={{
            display: "block",
            width: "100%",
            height: "auto",
            maxHeight: MINI_MAP_HEIGHT,
            background: "var(--bg-deep)",
            borderRadius: 8,
            border: "1px solid var(--border-subtle)",
            marginBottom: 10,
          }}
        >
          <title>Double-click to expand full map</title>
          {activeCont && (
            <defs>
              <mask
                id={fillMaskId}
                maskUnits="userSpaceOnUse"
                x={0}
                y={0}
                width={MINI_MAP_WIDTH}
                height={MINI_MAP_HEIGHT}
              >
                <rect x={0} y={0} width={MINI_MAP_WIDTH} height={MINI_MAP_HEIGHT} fill="black" />
                {renderUnionShapes("white", 0)}
              </mask>
              <mask
                id={borderMaskId}
                maskUnits="userSpaceOnUse"
                x={0}
                y={0}
                width={MINI_MAP_WIDTH}
                height={MINI_MAP_HEIGHT}
              >
                <rect x={0} y={0} width={MINI_MAP_WIDTH} height={MINI_MAP_HEIGHT} fill="black" />
                {renderUnionShapes("white", ENVELOPE_BORDER_WIDTH)}
                {renderUnionShapes("black", 0)}
              </mask>
            </defs>
          )}

          {/* Hub-and-Spoke Active Container Envelope */}
          {activeCont && (
            <g pointerEvents="none">
              <rect
                x={0}
                y={0}
                width={MINI_MAP_WIDTH}
                height={MINI_MAP_HEIGHT}
                fill="rgba(245, 158, 11, 0.06)"
                mask={`url(#${fillMaskId})`}
              />
              <rect
                x={0}
                y={0}
                width={MINI_MAP_WIDTH}
                height={MINI_MAP_HEIGHT}
                fill="rgba(245, 158, 11, 0.42)"
                mask={`url(#${borderMaskId})`}
              />
            </g>
          )}

          {/* Subtle Compass Rose Guide Ring */}
          <g pointerEvents="none">
            <ellipse
              cx={miniMapCenter.x}
              cy={miniMapCenter.y}
              rx={MINI_MAP_RX}
              ry={MINI_MAP_RY}
              fill="none"
              stroke="rgba(148, 163, 184, 0.12)"
              strokeDasharray="3 4"
            />
            <text x={miniMapCenter.x} y={13} textAnchor="middle" fill="#475569" fontSize="8" fontWeight="700">
              N
            </text>
            <text x={MINI_MAP_WIDTH - 10} y={miniMapCenter.y + 3} textAnchor="end" fill="#475569" fontSize="8" fontWeight="700">
              E
            </text>
            <text x={miniMapCenter.x} y={MINI_MAP_HEIGHT - 5} textAnchor="middle" fill="#475569" fontSize="8" fontWeight="700">
              S
            </text>
            <text x={10} y={miniMapCenter.y + 3} textAnchor="start" fill="#475569" fontSize="8" fontWeight="700">
              W
            </text>
          </g>

          {/* 1-Hop Rays (Grouped by Compass Slot) */}
          {resolvedSlotGroups.map((group) => {
            const p2 = getSlotCoord(group);
            const midX = (miniMapCenter.x + p2.x) / 2;
            const midY = (miniMapCenter.y + p2.y) / 2;
            const ticks = group.anyCrossesContainer
              ? computeBoundaryMarkerTicks(miniMapCenter, p2, group.slot)
              : null;
            const isVerticalSlot = group.slot === "N" || group.slot === "S";
            const labelX = isVerticalSlot ? midX + 8 : midX;
            const labelY =
              group.slot === "N" ? midY + 7 : group.slot === "S" ? midY - 6 : midY - 4;
            const markerColor = activeCont ? "#fbbf24" : "#22d3ee";
            return (
              <g key={`ray-${group.slot}`} pointerEvents="none">
                <line
                  x1={miniMapCenter.x}
                  y1={miniMapCenter.y}
                  x2={p2.x}
                  y2={p2.y}
                  stroke={group.allBlocked ? "#fb7185" : group.anyCrossesContainer ? "#22d3ee" : "#06b6d4"}
                  strokeWidth={group.kind === "cluster" ? 2.4 : 2}
                  strokeDasharray={group.allBlocked ? "4 3" : group.someBlocked ? "4 2" : undefined}
                />
                {ticks && (
                  <g>
                    <line x1={ticks.gap.x1} y1={ticks.gap.y1} x2={ticks.gap.x2} y2={ticks.gap.y2} stroke="#0b0e14" strokeWidth={4} />
                    <line x1={ticks.bar1.x1} y1={ticks.bar1.y1} x2={ticks.bar1.x2} y2={ticks.bar1.y2} stroke={markerColor} strokeWidth={1.75} strokeLinecap="round" />
                    <line x1={ticks.bar2.x1} y1={ticks.bar2.y1} x2={ticks.bar2.x2} y2={ticks.bar2.y2} stroke={markerColor} strokeWidth={1.75} strokeLinecap="round" />
                  </g>
                )}
                <text
                  x={labelX}
                  y={labelY}
                  textAnchor={isVerticalSlot ? "start" : "middle"}
                  fill="#67e8f9"
                  fontSize="7.5"
                  fontWeight="700"
                  style={HALO_TEXT_STYLE}
                >
                  {formatSlotDistanceSummary(group)}
                </text>
              </g>
            );
          })}

          {/* Fixed Top-Left Active Container Pill */}
          {activeCont && activeContIcon && (() => {
            const ContIcon = activeContIcon;
            const shortContName =
              activeCont.name.length > 12
                ? `${activeCont.name.slice(0, 11)}…`
                : activeCont.name;
            const pillText = `L${activeCont.depth} · ${shortContName}`;
            const pillWidth = Math.min(130, Math.max(58, Math.round(22 + pillText.length * 4.3)));
            return (
              <g
                pointerEvents="auto"
                className="minimap-container-pill"
                onClick={(e) => e.stopPropagation()}
                onDoubleClick={(e) =>
                  handleElementDoubleClick(e, {
                    kind: "container",
                    id: activeCont.id,
                  })
                }
                {...makeTouchHandlers(
                  "container",
                  { kind: "container", id: activeCont.id },
                  true
                )}
              >
                <title>{`L${activeCont.depth} · ${activeCont.name} — Double-click to inspect container on full map`}</title>
                <rect
                  x={6}
                  y={6}
                  width={pillWidth}
                  height={17}
                  rx={5}
                  fill="rgba(15, 23, 42, 0.88)"
                  stroke="rgba(245, 158, 11, 0.35)"
                  strokeWidth={1}
                />
                <ContIcon x={11} y={10} width={9} height={9} stroke="#fbbf24" />
                <text
                  x={23}
                  y={17}
                  fill="#fbbf24"
                  fontSize="7"
                  fontWeight="700"
                >
                  {pillText}
                </text>
              </g>
            );
          })()}

          {/* Centered Active Node */}
          {(() => {
            const pt = miniMapCoords[activeLoc.id] ?? miniMapCenter;
            const isSelected = !selectedClusterGroup && activeLoc.id === selectedLocId;
            const IconComp = resolveMapIconComponent(activeLoc.icon, "location");
            const shortName =
              activeLoc.name.length > 16 ? `${activeLoc.name.slice(0, 15)}…` : activeLoc.name;
            return (
              <g
                key={activeLoc.id}
                style={{ cursor: "pointer" }}
                onClick={() => selectLocationId(activeLoc.id)}
                onDoubleClick={(e) => handleElementDoubleClick(e, { kind: "location", id: activeLoc.id })}
                {...makeTouchHandlers(`location:${activeLoc.id}`, { kind: "location", id: activeLoc.id }, true)}
              >
                <title>{`${activeLoc.name} — Click to preview, double-click to inspect on full map`}</title>
                <circle cx={pt.x} cy={pt.y} r={22} fill="transparent" className="minimap-node-hit-target" />
                {isSelected && (
                  <circle cx={pt.x} cy={pt.y} r={16} fill="none" stroke="#fbbf24" strokeWidth={1.6} strokeDasharray="2 2" />
                )}
                <rect x={pt.x - 12} y={pt.y - 12} width={24} height={24} rx={6} fill="rgba(245, 158, 11, 0.25)" stroke="#f59e0b" strokeWidth={1.7} />
                <IconComp x={pt.x - 6} y={pt.y - 6} width={12} height={12} stroke="#fbbf24" />
                <text x={pt.x} y={pt.y + 21} textAnchor="middle" fill="#fbbf24" fontSize="8.8" fontWeight="700" style={HALO_TEXT_STYLE}>
                  {shortName}
                </text>
              </g>
            );
          })()}

          {/* Immediate 1-Hop Slot Nodes & "N locations" Clusters */}
          {resolvedSlotGroups.map((group) => {
            const pt = getSlotCoord(group);
            if (group.kind === "cluster") {
              const isSelected = activeClusterSlot === group.slot;
              const strokeCol = isSelected ? "#22d3ee" : group.allSameContainer ? "#d97706" : "#0891b2";
              const fillCol = group.allSameContainer ? "rgba(245, 158, 11, 0.14)" : "rgba(15, 23, 42, 0.72)";
              const count = group.neighbors.length;
              return (
                <g
                  key={`slot-${group.slot}`}
                  data-minimap-cluster={group.slot}
                  data-cluster-count={count}
                  style={{ cursor: "pointer", opacity: group.allUnvisited && !isSelected ? 0.8 : 1 }}
                  onClick={() => selectClusterSlot(group.slot)}
                  onDoubleClick={(e) => handleElementDoubleClick(e, { kind: "location", id: activeLoc.id })}
                  {...makeTouchHandlers(`cluster:${group.slot}`, { kind: "location", id: activeLoc.id }, true)}
                >
                  <title>{`${group.slot}: ${count} locations — Click to list destinations`}</title>
                  <circle cx={pt.x} cy={pt.y} r={22} fill="transparent" className="minimap-node-hit-target" />
                  {isSelected && (
                    <circle cx={pt.x} cy={pt.y} r={15} fill="none" stroke="#38bdf8" strokeWidth={1.6} strokeDasharray="2 2" />
                  )}
                  <rect x={pt.x - 7} y={pt.y - 13} width={20} height={20} rx={6} fill="rgba(15, 23, 42, 0.55)" stroke={strokeCol} strokeWidth={1.1} strokeDasharray="2.5 2" />
                  <rect x={pt.x - 10} y={pt.y - 10} width={20} height={20} rx={6} fill={fillCol} stroke={strokeCol} strokeWidth={1.5} strokeDasharray="3 2" />
                  <text x={pt.x} y={pt.y + 3.5} textAnchor="middle" fill="#a5f3fc" fontSize="9.5" fontWeight="700">
                    {count}
                  </text>
                  <text x={pt.x} y={pt.y + 18} textAnchor="middle" fill="#cbd5e1" fontSize="8.5" fontWeight={isSelected ? "700" : "500"} style={HALO_TEXT_STYLE}>
                    {count} locations
                  </text>
                </g>
              );
            }

            const loc = group.neighbors[0].destination;
            const isSelected = !selectedClusterGroup && loc.id === selectedLocId;
            const isPortal = miniDynamicPortalIds.has(loc.id);
            const isUnvisited = loc.is_visited === false;
            const isSameCont = group.allSameContainer;
            const externalLabel = resolveExternalContainerLabel(loc, activeLoc.container_id, containerMap);
            const IconComp = resolveMapIconComponent(loc.icon, "location");
            const strokeCol = isSameCont ? (isSelected ? "#fbbf24" : "#d97706") : isSelected ? "#22d3ee" : "#0891b2";
            const fillCol = isSameCont ? "rgba(245, 158, 11, 0.11)" : "#0f172a";
            const iconCol = isSameCont ? "#fbbf24" : "#67e8f9";
            const labelCol = isSameCont ? (isSelected ? "#fbbf24" : "#fde68a") : "#cbd5e1";
            const shortName = loc.name.length > 16 ? `${loc.name.slice(0, 15)}…` : loc.name;
            return (
              <g
                key={loc.id}
                style={{ cursor: "pointer", opacity: isUnvisited && !isSelected ? 0.78 : 1 }}
                onClick={() => selectLocationId(loc.id)}
                onDoubleClick={(e) => handleElementDoubleClick(e, { kind: "location", id: loc.id })}
                {...makeTouchHandlers(`location:${loc.id}`, { kind: "location", id: loc.id }, true)}
              >
                <title>{`${loc.name} — Click to preview, double-click to inspect on full map`}</title>
                <circle cx={pt.x} cy={pt.y} r={22} fill="transparent" className="minimap-node-hit-target" />
                {isSelected && (
                  <circle cx={pt.x} cy={pt.y} r={14} fill="none" stroke={isSameCont ? "#fbbf24" : "#38bdf8"} strokeWidth={1.6} strokeDasharray="2 2" />
                )}
                <rect x={pt.x - 10} y={pt.y - 10} width={20} height={20} rx={6} fill={fillCol} stroke={strokeCol} strokeWidth={1.7} strokeDasharray={isUnvisited ? "2 2" : undefined} />
                <IconComp x={pt.x - 5} y={pt.y - 5} width={10} height={10} stroke={iconCol} />
                {isPortal && (
                  <polygon points={`${pt.x + 11},${pt.y - 14} ${pt.x + 15},${pt.y - 10} ${pt.x + 11},${pt.y - 6} ${pt.x + 7},${pt.y - 10}`} fill="#083344" stroke="#22d3ee" strokeWidth={1} />
                )}
                <text x={pt.x} y={pt.y + 18} textAnchor="middle" fill={labelCol} fontSize="8.8" fontWeight={isSelected ? "700" : "500"} style={HALO_TEXT_STYLE}>
                  {shortName}
                </text>
                {externalLabel && (
                  <text x={pt.x} y={pt.y + 27} textAnchor="middle" fill={isSameCont ? "#fde68a" : "#67e8f9"} fontSize="7" style={HALO_TEXT_STYLE}>
                    {externalLabel}
                  </text>
                )}
              </g>
            );
          })}

          <MiniMapPresenceLayer
            activeLoc={activeLoc}
            immediateNeighbors={immediateNeighbors}
            miniMapSlots={resolvedSlotGroups}
            miniMapCenter={miniMapCenter}
            miniMapCoords={miniMapCoords}
            mapPresence={mapPresence}
            hoverHighlight={hoverHighlight}
            onSelectLoc={selectLocationId}
            onSelectClusterSlot={selectClusterSlot}
          />
        </svg>

        {pendingLocationOverrideId === activeLoc.id && (
          <div style={{ fontSize: "0.72rem", color: "#6ee7b7", background: "rgba(16, 185, 129, 0.12)", border: "1px solid rgba(16, 185, 129, 0.35)", borderRadius: 6, padding: "5px 9px", marginBottom: 8, display: "flex", alignItems: "center", gap: 6 }}>
            <CheckCircle2 size={12} />
            Location overridden to <strong>{activeLoc.name}</strong> for next turn / swipe.
          </div>
        )}

        {activeBreadcrumbChain.length > 0 && (
          <div
            style={{
              fontSize: "0.69rem",
              color: "var(--accent-cyan)",
              background: "rgba(6, 182, 212, 0.08)",
              border: "1px solid rgba(6, 182, 212, 0.25)",
              borderRadius: 5,
              padding: "3px 8px",
              marginBottom: 8,
              display: "flex",
              alignItems: "center",
              gap: 4,
              flexWrap: "wrap",
            }}
            title="Spatial hierarchy breadcrumbs for active scene"
          >
            {activeBreadcrumbChain.map((c) => c.name).join(" > ")}
          </div>
        )}

        {/* Selected Node Details & Override Current Location Action */}
        <div
          style={{
            background: "var(--bg-card)",
            padding: "9px 11px",
            borderRadius: 6,
            border:
              !selectedClusterGroup && selectedLocation.id === activeLoc.id
                ? "1px solid rgba(245, 158, 11, 0.35)"
                : "1px solid rgba(6, 182, 212, 0.45)",
            marginBottom: 10,
          }}
        >
          {selectedClusterGroup ? (
            <MiniMapClusterPreview
              group={selectedClusterGroup}
              activeLoc={activeLoc}
              miniDynamicPortalIds={miniDynamicPortalIds}
              coLocatedPartyNpcs={coLocatedPartyNpcs}
              isOverriding={isOverriding}
              onOverrideLocation={onOverrideLocation}
              handleOverrideClick={handleOverrideClick}
              onSelectLocation={(id) => selectLocationId(id)}
              handleOpenFullMap={handleOpenFullMap}
              mapPresence={mapPresence}
            />
          ) : (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                <div
                  style={{
                    fontSize: "0.82rem",
                    fontWeight: 700,
                    color:
                      selectedLocation.id === activeLoc.id
                        ? "var(--accent-amber)"
                        : "var(--accent-cyan)",
                    display: "flex",
                    alignItems: "center",
                    gap: 5,
                    flexWrap: "wrap",
                  }}
                >
                  {(() => {
                    const SelectedIcon = resolveMapIconComponent(selectedLocation.icon, "location");
                    return <SelectedIcon size={13} />;
                  })()}
                  <span>{selectedLocation.name}</span>
                  {miniDynamicPortalIds.has(selectedLocation.id) && (
                    <span className="badge" style={{ fontSize: "0.6rem", padding: "1px 5px", color: "#22d3ee", borderColor: "rgba(6, 182, 212, 0.4)" }}>
                      <DoorOpen size={9} style={{ marginRight: 2 }} /> Portal
                    </span>
                  )}
                  {selectedLocation.is_visited === false && (
                    <span className="badge" style={{ fontSize: "0.6rem", padding: "1px 5px", color: "#94a3b8" }}>
                      Unvisited
                    </span>
                  )}
                </div>
                <div className="inspector-preview-actions">
                  {selectedNeighbor && onKnockExit && !isOverriding && isNeighborVisibleAndBlocked(selectedNeighbor, bundle) && (
                    <button type="button" className="btn btn-ghost inspector-preview-knock-btn" onClick={() => onKnockExit(selectedNeighbor.destination.name, selectedNeighbor.destination.id)} title={`Knock on ${selectedNeighbor.destination.name}`} aria-label={`Knock on ${selectedNeighbor.destination.name}`} style={{ fontSize: "0.66rem", padding: "2px 6px", color: "var(--accent-amber)", display: "inline-flex", alignItems: "center", gap: 3 }}>
                      <DoorClosed size={11} /> Knock
                    </button>
                  )}
                  {selectedLocation.id === activeLoc.id ? (
                    <span className="badge" style={{ fontSize: "0.64rem", padding: "1px 6px", borderColor: "rgba(245, 158, 11, 0.4)", color: "var(--accent-amber)" }}>
                      Current
                    </span>
                  ) : (
                    onOverrideLocation && (
                      <LocationOverrideButton
                        targetLocationId={selectedLocation.id}
                        targetLocationName={selectedLocation.name}
                        coLocatedPartyNpcs={coLocatedPartyNpcs}
                        disabled={isOverriding}
                        isPending={isOverriding}
                        compact
                        onOverride={handleOverrideClick}
                      />
                    )
                  )}
                  <button
                    type="button"
                    className="btn btn-ghost inspector-preview-focus-btn"
                    onClick={() => handleOpenFullMap({ kind: "location", id: selectedLocation.id })}
                    title={`Inspect ${selectedLocation.name} on full map`}
                    aria-label={`Inspect ${selectedLocation.name} on full map`}
                  >
                    <Maximize2 size={11} />
                  </button>
                </div>
              </div>
              <div style={{ fontSize: "0.75rem", color: "var(--text-secondary)", marginTop: 4, lineHeight: 1.45 }}>
                {selectedLocation.description}
              </div>
              <MiniMapSelectedOccupants occupants={mapPresence?.stationaryByLocationId[selectedLocation.id] ?? []} />
              {selectedNeighbor && (
                <div className="selected-exit-meta">
                  <span>[{selectedNeighbor.slot}]</span>
                  <span>
                    {formatDistanceCompact(selectedNeighbor.distance_meters)} ({formatExitTravelPhrase(selectedNeighbor.distance_meters, selectedNeighbor.speed_modifier, selectedNeighbor.travel_mode)})
                  </span>
                  <span>via {selectedNeighbor.direction_label}</span>
                  {selectedNeighbor.is_blocked && (
                    <span style={{ color: "var(--accent-rose)" }}>
                      <Lock size={10} style={{ display: "inline" }} /> Blocked
                    </span>
                  )}
                  {(selectedNeighbor.obstacles?.length ?? 0) > 0 && (
                    <span style={{ color: "var(--accent-amber)" }}>
                      · Obstacles: {selectedNeighbor.obstacles.join(", ")}
                    </span>
                  )}
                </div>
              )}
            </>
          )}
        </div>

        <button
          type="button"
          className="exits-toggle"
          aria-expanded={showExits}
          onClick={() => setShowExits((v) => !v)}
        >
          {showExits ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          Exits ({immediateNeighbors.length})
        </button>
        {showExits && (
          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 6 }}>
            {immediateNeighbors.map((nb) => (
              <div
                key={nb.edge_id}
                className="exit-pill"
                style={{
                  cursor: "pointer",
                  borderColor:
                    !selectedClusterGroup && selectedLocId === nb.destination.id
                      ? "var(--accent-cyan)"
                      : undefined,
                }}
                onClick={() => selectLocationId(nb.destination.id)}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    fontSize: "0.78rem",
                    fontWeight: 600,
                    color: "#22d3ee",
                  }}
                >
                  <span>
                    [{nb.slot}] → {nb.destination.name}
                  </span>
                  <span style={{ color: "var(--text-muted)", fontSize: "0.72rem" }}>
                    {formatDistanceCompact(nb.distance_meters)} (
                    {formatExitTravelPhrase(
                      nb.distance_meters,
                      nb.speed_modifier,
                      nb.travel_mode
                    )}
                    )
                  </span>
                </div>
                <div style={{ fontSize: "0.72rem", color: "var(--text-secondary)" }}>
                  Via: {nb.direction_label}{" "}
                  {nb.is_blocked && (
                    <span style={{ color: "var(--accent-rose)" }}>
                      <Lock size={10} style={{ display: "inline" }} /> Blocked
                    </span>
                  )}
                  {(nb.obstacles?.length ?? 0) > 0 && (
                    <span style={{ color: "var(--accent-amber)", marginLeft: 4 }}>
                      · {nb.obstacles.join(", ")}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
  );
};
