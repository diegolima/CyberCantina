import React from "react";
import { Navigation, User, Users } from "lucide-react";
import type {
  CompassDirection,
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

export interface MiniMapPresenceLayerProps {
  activeLoc: LocationNode;
  immediateNeighbors: Array<NeighborLocationView & { slot: CompassDirection }>;
  miniMapCenter: { x: number; y: number };
  miniMapCoords: Record<
    string,
    { x: number; y: number; slot?: CompassDirection }
  >;
  mapPresence?: VisibleMapPresenceModel;
  hoverHighlight?: MinimapHoverHighlight | null;
  onSelectLoc?: (locId: string) => void;
}

export const MiniMapPresenceLayer: React.FC<MiniMapPresenceLayerProps> = ({
  activeLoc,
  immediateNeighbors,
  miniMapCenter,
  miniMapCoords,
  mapPresence,
  hoverHighlight = null,
  onSelectLoc,
}) => {
  if (!mapPresence && !hoverHighlight) return null;

  const visibleLocs = [
    activeLoc,
    ...immediateNeighbors.map((nb) => nb.destination),
  ];

  const routeToNeighbor =
    hoverHighlight?.kind === "route-to"
      ? immediateNeighbors.find(
          (nb) => nb.destination.id === hoverHighlight.firstHopNeighborId
        )
      : undefined;
  const routeToPt = routeToNeighbor
    ? miniMapCoords[routeToNeighbor.destination.id]
    : undefined;

  const transitRayNeighbor =
    hoverHighlight?.kind === "transit-ray"
      ? immediateNeighbors.find(
          (nb) => nb.destination.id === hoverHighlight.neighborId
        )
      : undefined;
  const transitRayPt = transitRayNeighbor
    ? miniMapCoords[transitRayNeighbor.destination.id]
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

      {/* Hover Highlight: Direct Visible Node */}
      {hoverHighlight?.kind === "node" && (() => {
        const pt = miniMapCoords[hoverHighlight.locationId];
        if (!pt) return null;
        const isCurrent = hoverHighlight.locationId === activeLoc.id;
        return (
          <circle
            cx={pt.x}
            cy={pt.y}
            r={isCurrent ? 18 : 16}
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
        immediateNeighbors.map((nb) => {
          const p2 = miniMapCoords[nb.destination.id];
          if (!p2) return null;
          const pairKey = canonicalLocationPairKey(activeLoc.id, nb.destination.id);
          const bucket = mapPresence.transitBucketsByPairKey[pairKey];
          if (!bucket) return null;
          const bp = computeMinimapTransitBadgePoint(miniMapCenter, p2, nb.slot, {
            minX: 10,
            maxX: MINI_MAP_WIDTH - 10,
            minY: 10,
            maxY: MINI_MAP_HEIGHT - 10,
          });
          const isHighlighted =
            hoverHighlight?.kind === "transit-ray" &&
            hoverHighlight.neighborId === nb.destination.id;
          const IconComp = bucket.isGroup ? Users : User;
          return (
            <g
              key={`transit-${pairKey}`}
              data-minimap-transit={pairKey}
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

      {/* Node Stationary Occupant Badges (Top-Left Corner) */}
      {mapPresence &&
        visibleLocs.map((loc) => {
          const occupants = mapPresence.stationaryByLocationId[loc.id];
          if (!occupants || occupants.length === 0) return null;
          const pt = miniMapCoords[loc.id];
          if (!pt) return null;
          const isGroup = occupants.length >= 2;
          const IconComp = isGroup ? Users : User;
          const bx = pt.x - 11;
          const by = pt.y - 10;
          const tooltip = `${
            isGroup ? `Occupants (${occupants.length})` : "Present"
          }: ${formatOccupantsSummaryText(occupants)}`;
          return (
            <g
              key={`occ-${loc.id}`}
              data-minimap-occupants={loc.id}
              data-occupant-kind={isGroup ? "group" : "single"}
              style={{ cursor: onSelectLoc ? "pointer" : undefined }}
              onClick={(e) => {
                if (!onSelectLoc) return;
                e.stopPropagation();
                onSelectLoc(loc.id);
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
        })}
    </g>
  );
};
