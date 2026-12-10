import React from "react";
import { Navigation, User, Users } from "lucide-react";
import type {
  CompassDirection,
  LocationContainer,
  LocationNode,
  NeighborLocationView,
} from "../../types";
import {
  canonicalLocationPairKey,
  computeMinimapTransitBadgePoint,
  formatOccupantsSummaryText,
  type MinimapHoverHighlight,
  type VisibleMapPresenceModel,
} from "../../utils/mapPresence";
import { MINI_MAP_HEIGHT, MINI_MAP_WIDTH } from "./miniMapGeometry";
import {
  buildMiniMapSlotGroups,
  collectSlotStationaryOccupants,
  collectSlotTransitBucket,
  resolveHighlightedSlotGroup,
  type MiniMapSlotGroup,
} from "./miniMapClusters";

const EMPTY_CONTAINER_MAP = new Map<string, LocationContainer>();

export interface MiniMapPresenceLayerProps {
  activeLoc: LocationNode;
  immediateNeighbors: Array<NeighborLocationView & { slot: CompassDirection }>;
  miniMapSlots?: MiniMapSlotGroup[];
  miniMapCenter: { x: number; y: number };
  miniMapCoords: Record<
    string,
    { x: number; y: number; slot?: CompassDirection }
  >;
  mapPresence?: VisibleMapPresenceModel;
  hoverHighlight?: MinimapHoverHighlight | null;
  onSelectLoc?: (locId: string) => void;
  onSelectClusterSlot?: (slot: CompassDirection) => void;
}

export const MiniMapPresenceLayer: React.FC<MiniMapPresenceLayerProps> = ({
  activeLoc,
  immediateNeighbors,
  miniMapSlots,
  miniMapCenter,
  miniMapCoords,
  mapPresence,
  hoverHighlight = null,
  onSelectLoc,
  onSelectClusterSlot,
}) => {
  if (!mapPresence && !hoverHighlight) return null;

  const slots =
    miniMapSlots ??
    buildMiniMapSlotGroups({
      activeLoc,
      neighbors: immediateNeighbors,
      containerMap: EMPTY_CONTAINER_MAP,
    });

  const getSlotPoint = (group: MiniMapSlotGroup) => {
    for (const nb of group.neighbors) {
      const pt = miniMapCoords[nb.destination.id];
      if (pt) return pt;
    }
    return undefined;
  };

  const highlightedGroup = resolveHighlightedSlotGroup(hoverHighlight, slots);
  const routeToNeighbor =
    hoverHighlight?.kind === "route-to"
      ? immediateNeighbors.find(
          (nb) => nb.destination.id === hoverHighlight.firstHopNeighborId
        ) ?? highlightedGroup?.neighbors[0]
      : undefined;
  const routeToPt =
    hoverHighlight?.kind === "route-to" && highlightedGroup
      ? getSlotPoint(highlightedGroup)
      : undefined;

  const transitRayPt =
    hoverHighlight?.kind === "transit-ray" && highlightedGroup
      ? getSlotPoint(highlightedGroup)
      : undefined;

  const trimRaySegment = (
    p1: { x: number; y: number },
    p2: { x: number; y: number }
  ) => {
    const dx = p2.x - p1.x;
    const dy = p2.y - p1.y;
    const dist = Math.hypot(dx, dy);
    if (dist <= 26) {
      return { x1: p1.x, y1: p1.y, x2: p2.x, y2: p2.y, dx, dy, dist };
    }
    const ux = dx / dist;
    const uy = dy / dist;
    return {
      x1: +(p1.x + ux * 13).toFixed(2),
      y1: +(p1.y + uy * 13).toFixed(2),
      x2: +(p2.x - ux * 11).toFixed(2),
      y2: +(p2.y - uy * 11).toFixed(2),
      dx,
      dy,
      dist,
    };
  };

  return (
    <g data-layer="minimap-presence">
      {/* Hover Highlight: 1-hop Transit Ray */}
      {transitRayPt && (() => {
        const seg = trimRaySegment(miniMapCenter, transitRayPt);
        return (
          <line
            x1={seg.x1}
            y1={seg.y1}
            x2={seg.x2}
            y2={seg.y2}
            className="minimap-hover-highlight-ray"
            stroke="var(--accent-emerald)"
            strokeWidth={4}
            strokeOpacity={0.6}
            strokeLinecap="round"
            pointerEvents="none"
          />
        );
      })()}

      {/* Hover Highlight: 2+ Hop Route-To First Exit */}
      {routeToNeighbor && routeToPt && hoverHighlight?.kind === "route-to" && (() => {
        const seg = trimRaySegment(miniMapCenter, routeToPt);
        const { dx, dy, dist } = seg;
        const beaconDist = dist > 26 ? dist - 18 : dist * 0.7;
        const bx = dist > 1e-3 ? miniMapCenter.x + (dx / dist) * beaconDist : routeToPt.x;
        const by = dist > 1e-3 ? miniMapCenter.y + (dy / dist) * beaconDist : routeToPt.y;
        const hopLabel = `${hoverHighlight.hopCount} ${
          hoverHighlight.hopCount === 1 ? "hop" : "hops"
        }`;
        return (
          <g
            data-minimap-route-to={routeToNeighbor.destination.id}
            data-route-hops={hoverHighlight.hopCount}
            pointerEvents="none"
          >
            <line
              x1={seg.x1}
              y1={seg.y1}
              x2={seg.x2}
              y2={seg.y2}
              className="minimap-hover-route-ray"
              stroke="var(--accent-emerald)"
              strokeWidth={3.2}
              strokeDasharray="5 3"
              strokeOpacity={0.85}
            />
            <circle
              cx={bx}
              cy={by}
              r={6.5}
              fill="var(--bg-deep)"
              stroke="var(--accent-emerald)"
              strokeWidth={1.4}
            />
            <Navigation
              x={bx - 3.75}
              y={by - 3.75}
              width={7.5}
              height={7.5}
              stroke="var(--emerald-fg)"
            />
            <title>{`Shortest visible route toward character (${hopLabel} via ${routeToNeighbor.destination.name})`}</title>
          </g>
        );
      })()}

      {/* Hover Highlight: Direct Visible Node or Slot Cluster */}
      {hoverHighlight?.kind === "node" && (() => {
        const isCurrent = hoverHighlight.locationId === activeLoc.id;
        const pt = isCurrent
          ? miniMapCoords[activeLoc.id]
          : highlightedGroup
          ? getSlotPoint(highlightedGroup)
          : miniMapCoords[hoverHighlight.locationId];
        if (!pt) return null;
        return (
          <circle
            cx={pt.x}
            cy={pt.y}
            r={isCurrent ? 18 : highlightedGroup?.kind === "cluster" ? 17 : 16}
            fill="none"
            stroke="var(--accent-emerald)"
            strokeWidth={2}
            className="minimap-hover-highlight-ring"
            pointerEvents="none"
          />
        );
      })()}

      {/* Mid-Ray In-Transit Badges */}
      {mapPresence &&
        slots.map((group) => {
          const p2 = getSlotPoint(group);
          if (!p2) return null;
          const bucket = collectSlotTransitBucket(group, activeLoc.id, mapPresence);
          if (!bucket) return null;
          const transitKey =
            group.kind === "single"
              ? canonicalLocationPairKey(activeLoc.id, group.neighbors[0].destination.id)
              : `cluster:${group.slot}`;
          const bp = computeMinimapTransitBadgePoint(miniMapCenter, p2, group.slot, {
            minX: 10,
            maxX: MINI_MAP_WIDTH - 10,
            minY: 10,
            maxY: MINI_MAP_HEIGHT - 10,
          });
          const isHighlighted =
            hoverHighlight?.kind === "transit-ray" &&
            highlightedGroup?.slot === group.slot;
          const IconComp = bucket.isGroup ? Users : User;
          return (
            <g
              key={`transit-${transitKey}`}
              data-minimap-transit={transitKey}
              data-occupant-kind={bucket.isGroup ? "group" : "single"}
            >
              <title>{bucket.tooltip}</title>
              {isHighlighted && (
                <circle
                  cx={bp.x}
                  cy={bp.y}
                  r={9.5}
                  fill="none"
                  stroke="var(--accent-emerald)"
                  strokeWidth={1.6}
                  className="minimap-hover-highlight-ring"
                  pointerEvents="none"
                />
              )}
              <circle
                cx={bp.x}
                cy={bp.y}
                r={6.5}
                fill="var(--bg-deep)"
                stroke="var(--accent-emerald)"
                strokeWidth={1.4}
              />
              <IconComp
                x={bp.x - 4.25}
                y={bp.y - 4.25}
                width={8.5}
                height={8.5}
                stroke="var(--emerald-fg)"
              />
            </g>
          );
        })}

      {/* Node Stationary Occupant Badges (Active Room + Per-Slot Groups) */}
      {mapPresence && (() => {
        const activeOccupants = mapPresence.stationaryByLocationId[activeLoc.id];
        const activePt = miniMapCoords[activeLoc.id];
        const renderBadge = (
          key: string,
          dataAttr: string,
          pt: { x: number; y: number },
          occupants: ReturnType<typeof collectSlotStationaryOccupants>,
          onClickBadge?: () => void,
          tooltipOverride?: string
        ) => {
          if (occupants.length === 0) return null;
          const isGroup = occupants.length >= 2;
          const IconComp = isGroup ? Users : User;
          const bx = pt.x - 11;
          const by = pt.y - 10;
          const tooltip =
            tooltipOverride ??
            `${
              isGroup ? `Occupants (${occupants.length})` : "Present"
            }: ${formatOccupantsSummaryText(occupants)}`;
          return (
            <g
              key={key}
              data-minimap-occupants={dataAttr}
              data-occupant-kind={isGroup ? "group" : "single"}
              style={{ cursor: onClickBadge ? "pointer" : undefined }}
              onClick={(e) => {
                if (!onClickBadge) return;
                e.stopPropagation();
                onClickBadge();
              }}
            >
              <title>{tooltip}</title>
              <circle
                cx={bx}
                cy={by}
                r={6}
                fill="var(--bg-deep)"
                stroke="var(--accent-emerald)"
                strokeWidth={1.3}
              />
              <IconComp
                x={bx - 4}
                y={by - 4}
                width={8}
                height={8}
                stroke="var(--emerald-fg)"
              />
            </g>
          );
        };
        return (
          <>
            {activeOccupants &&
              activePt &&
              renderBadge(
                `occ-${activeLoc.id}`,
                activeLoc.id,
                activePt,
                activeOccupants,
                onSelectLoc ? () => onSelectLoc(activeLoc.id) : undefined
              )}
            {slots.map((group) => {
              const pt = getSlotPoint(group);
              if (!pt) return null;
              const occupants = collectSlotStationaryOccupants(group, mapPresence);
              const attr =
                group.kind === "single"
                  ? group.neighbors[0].destination.id
                  : `cluster:${group.slot}`;
              const handler =
                group.kind === "cluster" && onSelectClusterSlot
                  ? () => onSelectClusterSlot(group.slot)
                  : onSelectLoc && group.neighbors[0]
                  ? () => onSelectLoc(group.neighbors[0].destination.id)
                  : undefined;
              const perRoomTooltip =
                group.kind === "cluster" && occupants.length > 0
                  ? (() => {
                      const roomById = new Map(
                        group.neighbors.map((n) => [
                          n.destination.id,
                          n.destination.name,
                        ])
                      );
                      const labeled = occupants.map((o) =>
                        roomById.has(o.locationId)
                          ? `${o.name} (${roomById.get(o.locationId)})`
                          : o.name
                      );
                      return `${
                        occupants.length >= 2
                          ? `Occupants (${occupants.length})`
                          : "Present"
                      }: ${labeled.join("; ")}`;
                    })()
                  : undefined;
              return renderBadge(
                `occ-${attr}`,
                attr,
                pt,
                occupants,
                handler,
                perRoomTooltip
              );
            })}
          </>
        );
      })()}
    </g>
  );
};
