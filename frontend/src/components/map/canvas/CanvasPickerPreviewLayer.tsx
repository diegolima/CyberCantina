import React, { useCallback, useMemo } from "react";
import type {
  FastTravelRouteSummary,
  LocationEdge,
  MovementLinkOverride,
} from "../../../types";
import { computeRouteLegEstimate } from "../../../utils/scheduleHelpers";
import {
  resolveUnitTraversableEdges,
  type AccessCapableItem,
} from "../../../utils/spatialAccessHelpers";
import type { ProjectedDepthTopology } from "../topologyProjection";

export interface CanvasPickerPreviewLayerProps {
  originLocationId?: string | null;
  pickedLocationIds: readonly string[];
  edges: LocationEdge[];
  unlockLore: boolean;
  revealedEdgeIds?: string[];
  knownSecretLinks?: MovementLinkOverride[];
  bypassBlockedLinks?: MovementLinkOverride[];
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  unitKeyItems?: readonly AccessCapableItem[];
  unitSpeedModifier?: number;
  fastTravelRoutesByLocationId?: ReadonlyMap<string, FastTravelRouteSummary>;
  projectedTopology: ProjectedDepthTopology;
  fullMapCoords: Record<string, { x: number; y: number }>;
  ghostCoords: Record<string, { x: number; y: number }>;
}

export const CanvasPickerPreviewLayer: React.FC<CanvasPickerPreviewLayerProps> = ({
  originLocationId,
  pickedLocationIds,
  edges,
  unlockLore,
  revealedEdgeIds,
  knownSecretLinks,
  bypassBlockedLinks,
  edgeBlockOverrides,
  unitKeyItems,
  unitSpeedModifier = 1.0,
  fastTravelRoutesByLocationId,
  projectedTopology,
  fullMapCoords,
  ghostCoords,
}) => {
  const resolvePoint = useCallback(
    (locId: string): { x: number; y: number } | null => {
      const visId = projectedTopology.locationVisibleNodeId?.[locId] ?? locId;
      return fullMapCoords[visId] ?? ghostCoords[visId] ?? ghostCoords[locId] ?? null;
    },
    [projectedTopology, fullMapCoords, ghostCoords]
  );

  const segments = useMemo(() => {
    const traversableEdges = resolveUnitTraversableEdges({
      edges,
      edgeBlockOverrides,
      unitItems: unitKeyItems,
      unitBypassLinks: bypassBlockedLinks,
    });
    const chain = [
      ...(originLocationId ? [originLocationId] : []),
      ...pickedLocationIds,
    ];
    const lines: Array<{
      key: string;
      x1: number;
      y1: number;
      x2: number;
      y2: number;
      reachable: boolean;
    }> = [];
    for (let i = 0; i < chain.length - 1; i++) {
      const fromId = chain[i];
      const toId = chain[i + 1];
      if (!fromId || !toId || fromId === toId) continue;
      let stepSeq: string[];
      let reachable: boolean;
      if (fastTravelRoutesByLocationId && i === 0 && fromId === originLocationId) {
        const ftRoute = fastTravelRoutesByLocationId.get(toId);
        if (!ftRoute || ftRoute.pathLocationIds.length < 2) continue;
        stepSeq = ftRoute.pathLocationIds;
        reachable = true;
      } else {
        const estimate = computeRouteLegEstimate({
          fromId,
          toId,
          edges: traversableEdges,
          unlockLore,
          revealedEdgeIds,
          knownSecretLinks,
          bypassBlockedLinks,
          unitSpeedModifier,
        });
        stepSeq =
          estimate.reachable && estimate.pathLocationIds.length >= 2
            ? estimate.pathLocationIds
            : [fromId, toId];
        reachable = estimate.reachable;
      }
      for (let j = 0; j < stepSeq.length - 1; j++) {
        const p1 = resolvePoint(stepSeq[j]);
        const p2 = resolvePoint(stepSeq[j + 1]);
        if (!p1 || !p2) continue;
        if (Math.hypot(p2.x - p1.x, p2.y - p1.y) < 1) continue;
        lines.push({
          key: `${i}:${j}:${stepSeq[j]}->${stepSeq[j + 1]}`,
          x1: p1.x,
          y1: p1.y,
          x2: p2.x,
          y2: p2.y,
          reachable,
        });
      }
    }
    return lines;
  }, [
    originLocationId,
    pickedLocationIds,
    edges,
    unlockLore,
    revealedEdgeIds,
    knownSecretLinks,
    bypassBlockedLinks,
    unitSpeedModifier,
    edgeBlockOverrides,
    unitKeyItems,
    fastTravelRoutesByLocationId,
    resolvePoint,
  ]);

  const badges = useMemo(() => {
    const countPerVis = new Map<string, number>();
    return pickedLocationIds
      .map((locId, idx) => {
        const visId = projectedTopology.locationVisibleNodeId?.[locId] ?? locId;
        const pt = fullMapCoords[visId] ?? ghostCoords[visId] ?? ghostCoords[locId] ?? null;
        if (!pt) return null;
        const slot = countPerVis.get(visId) ?? 0;
        countPerVis.set(visId, slot + 1);
        return {
          key: `${idx}:${locId}`,
          num: idx + 1,
          x: pt.x + 18 + (slot % 3) * 14,
          y: pt.y - 18 - Math.floor(slot / 3) * 14,
        };
      })
      .filter((item): item is { key: string; num: number; x: number; y: number } => item !== null);
  }, [pickedLocationIds, projectedTopology, fullMapCoords, ghostCoords]);

  const originPt = originLocationId ? resolvePoint(originLocationId) : null;

  return (
    <g className="map-picker-preview-layer" pointerEvents="none">
      {originPt && (
        <circle
          cx={originPt.x}
          cy={originPt.y}
          r={29}
          fill="none"
          stroke="var(--accent-emerald)"
          strokeWidth={2.2}
          strokeDasharray="4 3"
        />
      )}
      {segments.map((seg) => (
        <line
          key={seg.key}
          x1={seg.x1}
          y1={seg.y1}
          x2={seg.x2}
          y2={seg.y2}
          stroke={seg.reachable ? "var(--accent-emerald)" : "var(--accent-amber)"}
          strokeWidth={2.6}
          strokeDasharray={seg.reachable ? "6 4" : "3 4"}
          strokeLinecap="round"
          opacity={0.9}
        />
      ))}
      {badges.map((b) => (
        <g key={b.key} transform={`translate(${b.x}, ${b.y})`}>
          <circle r={9.5} fill="#0f172a" stroke="var(--accent-emerald)" strokeWidth={1.8} />
          <text
            textAnchor="middle"
            dominantBaseline="central"
            fontSize="10"
            fontWeight="700"
            fill="#ecfdf5"
          >
            {b.num}
          </text>
        </g>
      ))}
    </g>
  );
};
