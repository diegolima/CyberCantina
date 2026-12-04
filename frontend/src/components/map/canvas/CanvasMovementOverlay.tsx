import type React from "react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  LocationEdge,
  PartyRecord,
} from "../../../types";
import { buildUnitMovementOverlays } from "../../../utils/movementHelpers";
import type { ProjectedDepthTopology } from "../topologyProjection";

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
}) => (
  <>
              {/* GM-Mode-Only Off-Screen Movement Route Overlays & Mid-Edge Transit Pins */}
              {mode === "campaign" &&
                unlockLore &&
                (parties.length > 0 || Object.keys(characterStates).length > 0) && (() => {
                  const overlays = buildUnitMovementOverlays(
                    parties,
                    characterStates,
                    characterRecords,
                    workingEdges
                  );
                  if (overlays.length === 0) return null;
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
                  const pinCountsByBucket = new Map<string, number>();
                  const pinIndicesByUnit = new Map<string, { idx: number; total: number }>();
                  for (const ov of overlays) {
                    if (!ov.inTransitEdge) continue;
                    const key = `${ov.inTransitEdge.fromId}->${ov.inTransitEdge.toId}`;
                    pinCountsByBucket.set(key, (pinCountsByBucket.get(key) ?? 0) + 1);
                  }
                  const seenInBucket = new Map<string, number>();
                  for (const ov of overlays) {
                    if (!ov.inTransitEdge) continue;
                    const key = `${ov.inTransitEdge.fromId}->${ov.inTransitEdge.toId}`;
                    const idx = seenInBucket.get(key) ?? 0;
                    seenInBucket.set(key, idx + 1);
                    pinIndicesByUnit.set(
                      `${ov.unitKind}-${ov.unitId}`,
                      { idx, total: pinCountsByBucket.get(key) ?? 1 }
                    );
                  }
                  return (
                    <g data-layer="gm-movement-overlays" style={{ pointerEvents: "none" }}>
                      {overlays.map((ov) => (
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
                            const p1 = resolveOverlayPt(ov.inTransitEdge.fromId);
                            const p2 = resolveOverlayPt(ov.inTransitEdge.toId);
                            if (
                              !p1 ||
                              !p2 ||
                              !Number.isFinite(p1.x) ||
                              !Number.isFinite(p1.y) ||
                              !Number.isFinite(p2.x) ||
                              !Number.isFinite(p2.y)
                            ) {
                              return null;
                            }
                            const r = Number.isFinite(ov.inTransitEdge.ratio)
                              ? Math.max(0, Math.min(1, ov.inTransitEdge.ratio))
                              : 0.5;
                            const basePx = p1.x + (p2.x - p1.x) * r;
                            const basePy = p1.y + (p2.y - p1.y) * r;
                            const dx = p2.x - p1.x;
                            const dy = p2.y - p1.y;
                            const len = Math.hypot(dx, dy);
                            const stack = pinIndicesByUnit.get(`${ov.unitKind}-${ov.unitId}`);
                            const offsetRank = stack ? stack.idx - (stack.total - 1) / 2 : 0;
                            const nx = len > 1e-3 ? -dy / len : 0;
                            const ny = len > 1e-3 ? dx / len : 1;
                            const px = basePx + nx * offsetRank * 18;
                            const py = basePy + ny * offsetRank * 18;
                            const pinColor = ov.unitKind === "party" ? "#22d3ee" : "#f59e0b";
                            return (
                              <g className="map-transit-pin" data-transit-unit={ov.unitId}>
                                <circle
                                  cx={px}
                                  cy={py}
                                  r={7.5}
                                  fill="#0b0e14"
                                  stroke={pinColor}
                                  strokeWidth={2}
                                />
                                <text
                                  x={px}
                                  y={py - 11}
                                  textAnchor="middle"
                                  fontSize={9.5}
                                  fontWeight={600}
                                  fill={pinColor}
                                >
                                  {ov.unitLabel}
                                </text>
                              </g>
                            );
                          })()}
                        </g>
                      ))}
                    </g>
                  );
                })()}
  </>
);
