import type React from "react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  ExternalMapFocusHighlight,
  LocationEdge,
  PartyRecord,
} from "../../../types";
import {
  canonicalLocationPairKey,
  computeFullMapTransitBadgePoint,
  type ProjectedMapPresenceModel,
} from "../../../utils/mapPresence";
import { buildUnitMovementOverlays } from "../../../utils/movementHelpers";
import type { ProjectedDepthTopology } from "../topologyProjection";
import type { RenderedEdgeModel } from "./canvasTypes";
import { CanvasPresenceBadge } from "./CanvasPresenceBadge";

export interface CanvasMovementOverlayProps {
  mode: "campaign" | "editor";
  unlockLore: boolean;
  parties: PartyRecord[];
  characterStates: Record<string, CharacterStateSnapshot>;
  characterRecords: Record<string, CharacterRecord>;
  workingEdges: LocationEdge[];
  projectedTopology: ProjectedDepthTopology;
  fullMapCoords: Record<string, { x: number; y: number }>;
  ghostCoords: Record<string, { x: number; y: number }>;
  projectedPresence?: ProjectedMapPresenceModel;
  renderedEdges?: RenderedEdgeModel[];
  externalFocusHighlight?: ExternalMapFocusHighlight | null;
}

export const CanvasMovementOverlay: React.FC<CanvasMovementOverlayProps> = ({
  mode,
  unlockLore,
  parties,
  characterStates,
  characterRecords,
  workingEdges,
  projectedTopology,
  fullMapCoords,
  ghostCoords,
  projectedPresence,
  renderedEdges = [],
  externalFocusHighlight = null,
}) => {
  if (mode !== "campaign") return null;

  const resolveOverlayPt = (locId: string) => {
    if (fullMapCoords[locId]) return fullMapCoords[locId];
    if (ghostCoords[locId]) return ghostCoords[locId];
    const mappedVisId = projectedTopology.locationVisibleNodeId?.[locId];
    if (mappedVisId && fullMapCoords[mappedVisId]) {
      return fullMapCoords[mappedVisId];
    }
    for (const pe of projectedTopology.projectedEdges) {
      if (
        pe.rawEdge.from_location_id === locId ||
        pe.groupedEdges?.some((ge) => ge.from_location_id === locId)
      ) {
        if (fullMapCoords[pe.sourceNodeId]) return fullMapCoords[pe.sourceNodeId];
      }
      if (
        pe.rawEdge.to_location_id === locId ||
        pe.groupedEdges?.some((ge) => ge.to_location_id === locId)
      ) {
        if (fullMapCoords[pe.targetNodeId]) return fullMapCoords[pe.targetNodeId];
      }
    }
    return undefined;
  };

  const resolveProjectedNodeId = (locId: string): string | undefined => {
    if (fullMapCoords[locId]) return locId;
    if (ghostCoords[locId]) return locId;
    const mapped = projectedTopology.locationVisibleNodeId?.[locId];
    if (mapped && fullMapCoords[mapped]) return mapped;
    return undefined;
  };

  const renderedEdgeByPairKey = new Map<string, RenderedEdgeModel>();
  for (const re of renderedEdges) {
    const key = canonicalLocationPairKey(re.edge.sourceNodeId, re.edge.targetNodeId);
    const existing = renderedEdgeByPairKey.get(key);
    if (!existing || (!existing.showLabel && re.showLabel)) {
      renderedEdgeByPairKey.set(key, re);
    }
  }

  const resolveTransitBadgePosition = (nodeAId: string, nodeBId: string) => {
    const pairKey = canonicalLocationPairKey(nodeAId, nodeBId);
    const re = renderedEdgeByPairKey.get(pairKey);
    if (re) {
      return computeFullMapTransitBadgePoint(
        re.clipped.x1,
        re.clipped.y1,
        re.clipped.x2,
        re.clipped.y2,
        re.clipped.midX,
        re.clipped.midY,
        re.showLabel
      );
    }
    const p1 = resolveOverlayPt(nodeAId);
    const p2 = resolveOverlayPt(nodeBId);
    if (
      !p1 ||
      !p2 ||
      !Number.isFinite(p1.x) ||
      !Number.isFinite(p1.y) ||
      !Number.isFinite(p2.x) ||
      !Number.isFinite(p2.y) ||
      Math.hypot(p2.x - p1.x, p2.y - p1.y) < 1e-3
    ) {
      return null;
    }
    return computeFullMapTransitBadgePoint(
      p1.x,
      p1.y,
      p2.x,
      p2.y,
      (p1.x + p2.x) / 2,
      (p1.y + p2.y) / 2,
      false
    );
  };

  const transitBuckets = Object.values(
    projectedPresence?.projectedTransitBucketsByPairKey ?? {}
  );

  const gmOverlays =
    unlockLore &&
    (parties.length > 0 || Object.keys(characterStates).length > 0)
      ? buildUnitMovementOverlays(
          parties,
          characterStates,
          characterRecords,
          workingEdges
        )
      : [];

  const gmLabelStackCounts = new Map<string, number>();
  const gmLabelStackIndices = new Map<string, number>();
  for (const ov of gmOverlays) {
    if (!ov.inTransitEdge) continue;
    const visA = resolveProjectedNodeId(ov.inTransitEdge.fromId) ?? ov.inTransitEdge.fromId;
    const visB = resolveProjectedNodeId(ov.inTransitEdge.toId) ?? ov.inTransitEdge.toId;
    if (visA === visB) continue;
    const key = canonicalLocationPairKey(visA, visB);
    const idx = gmLabelStackCounts.get(key) ?? 0;
    gmLabelStackCounts.set(key, idx + 1);
    gmLabelStackIndices.set(`${ov.unitKind}-${ov.unitId}`, idx);
  }

  return (
    <>
      {/* Unified Player & GM Mid-Link In-Transit Badges */}
      {transitBuckets.length > 0 && (
        <g data-layer="map-transit-badges">
          {transitBuckets.map((bucket) => {
            const bp = resolveTransitBadgePosition(bucket.nodeAId, bucket.nodeBId);
            if (!bp) return null;
            const isHighlighted =
              externalFocusHighlight?.kind === "transit" &&
              externalFocusHighlight.pairKey === bucket.pairKey;
            return (
              <g
                key={bucket.pairKey}
                className="map-transit-pin"
                data-transit-pair={bucket.pairKey}
              >
                <CanvasPresenceBadge
                  x={bp.x}
                  y={bp.y}
                  count={bucket.occupantCount}
                  isGroup={bucket.isGroup}
                  tooltip={bucket.tooltip}
                  isHighlighted={isHighlighted}
                />
              </g>
            );
          })}
        </g>
      )}

      {/* GM-Mode-Only Planned Route Overlays & Unit Name Labels */}
      {gmOverlays.length > 0 && (
        <g data-layer="gm-movement-overlays" style={{ pointerEvents: "none" }}>
          {gmOverlays.map((ov) => (
            <g key={`${ov.unitKind}-${ov.unitId}`}>
              {ov.waypointPairs.map(({ fromId, toId }, idx) => {
                const p1 = resolveOverlayPt(fromId);
                const p2 = resolveOverlayPt(toId);
                if (
                  !p1 ||
                  !p2 ||
                  !Number.isFinite(p1.x) ||
                  !Number.isFinite(p1.y) ||
                  !Number.isFinite(p2.x) ||
                  !Number.isFinite(p2.y) ||
                  Math.hypot(p2.x - p1.x, p2.y - p1.y) < 1e-3
                ) {
                  return null;
                }
                return (
                  <line
                    key={`${ov.unitId}-seg-${idx}`}
                    x1={p1.x}
                    y1={p1.y}
                    x2={p2.x}
                    y2={p2.y}
                    className="map-movement-route-line"
                    stroke={ov.unitKind === "party" ? "#22d3ee" : "#f59e0b"}
                    strokeWidth={2.2}
                    strokeDasharray="5 4"
                    opacity={0.78}
                  />
                );
              })}
              {ov.inTransitEdge && (() => {
                const visA =
                  resolveProjectedNodeId(ov.inTransitEdge.fromId) ??
                  ov.inTransitEdge.fromId;
                const visB =
                  resolveProjectedNodeId(ov.inTransitEdge.toId) ??
                  ov.inTransitEdge.toId;
                if (visA === visB) return null;
                const bp = resolveTransitBadgePosition(visA, visB);
                if (!bp) return null;
                const stackIdx =
                  gmLabelStackIndices.get(`${ov.unitKind}-${ov.unitId}`) ?? 0;
                const pinColor = ov.unitKind === "party" ? "#22d3ee" : "#f59e0b";
                return (
                  <text
                    x={bp.x}
                    y={bp.y - 11 - stackIdx * 11}
                    textAnchor="middle"
                    fontSize={9.5}
                    fontWeight={600}
                    fill={pinColor}
                    stroke="#0b0e14"
                    strokeWidth={3}
                    strokeLinejoin="round"
                    paintOrder="stroke"
                  >
                    {ov.unitLabel}
                  </text>
                );
              })()}
            </g>
          ))}
        </g>
      )}
    </>
  );
};
