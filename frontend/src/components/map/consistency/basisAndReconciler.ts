import {
  LAMBDA_GEO,
  LAMBDA_LOCK,
  MAX_ACTIVE_SET_ITERS,
  lateralTolerance,
  longitudinalTolerance,
  type AnchorResolution,
  type EdgeConsistencyDiagnostic,
} from "./typesAndAnchors";
import {
  UnionFind,
  solveSpdCholesky,
  type ReducedPair,
  type ScopedSolverContext,
  type VirtualPortalOffset,
} from "./scopeReduction";

export function solveReconciliationInternal(
  ctx: ScopedSolverContext,
  changedEdgeIds: Set<string>
): {
  finalPos: Map<string, { x: number; y: number }>;
  proposedMetersByPairKey: Map<string, number>;
  conflictKindsByPairKey: Map<string, "compass_conflict" | "overconstrained_locked">;
} {
  const horizPairs = ctx.pairs.filter(
    (p) => p.distanceMode !== "non_euclidean" && !p.isVertical
  );
  const dofs = Array.from(ctx.nodeIdsByDof.keys()).sort((a, b) => a.localeCompare(b));
  const freeDofs = dofs.filter((d) => !ctx.pinnedDofCoords.has(d));
  const freeIdx = new Map(freeDofs.map((d, idx) => [d, idx]));

  const nonZeroMeters = horizPairs.map((p) => p.distanceMeters).sort((a, b) => a - b);
  const medianM =
    nonZeroMeters.length > 0
      ? nonZeroMeters[Math.floor(nonZeroMeters.length / 2)]
      : 100;

  const clampedMinimumPairs = new Set<string>();
  let finalPos = new Map(ctx.dofPositions);
  const proposedMetersByPairKey = new Map<string, number>();

  for (let pass = 0; pass < MAX_ACTIVE_SET_ITERS; pass++) {
    const nFree = freeDofs.length;
    const dim = 2 * nFree;
    const H = new Float64Array(dim * dim);
    const b = new Float64Array(dim);

    const addPairToSystem = (
      du: string,
      dv: string,
      ux: number,
      uy: number,
      nx: number,
      ny: number,
      kPara: number,
      kPerp: number,
      d0: number
    ) => {
      // K = kPara * (u u^T) + kPerp * (n n^T)
      const kxx = kPara * ux * ux + kPerp * nx * nx;
      const kxy = kPara * ux * uy + kPerp * nx * ny;
      const kyy = kPara * uy * uy + kPerp * ny * ny;
      // f = kPara * d0 * u
      const fx = kPara * d0 * ux;
      const fy = kPara * d0 * uy;

      const iu = freeIdx.get(du);
      const iv = freeIdx.get(dv);
      const pu = ctx.pinnedDofCoords.get(du);
      const pv = ctx.pinnedDofCoords.get(dv);

      const addBlock = (rowIdx: number, colIdx: number, sign: number) => {
        const r = 2 * rowIdx;
        const c = 2 * colIdx;
        H[r * dim + c] += sign * kxx;
        H[r * dim + (c + 1)] += sign * kxy;
        H[(r + 1) * dim + c] += sign * kxy;
        H[(r + 1) * dim + (c + 1)] += sign * kyy;
      };

      if (iu !== undefined && iv !== undefined) {
        addBlock(iu, iu, 1);
        addBlock(iv, iv, 1);
        addBlock(iu, iv, -1);
        addBlock(iv, iu, -1);
        b[2 * iu] -= fx;
        b[2 * iu + 1] -= fy;
        b[2 * iv] += fx;
        b[2 * iv + 1] += fy;
      } else if (iu !== undefined && pv) {
        addBlock(iu, iu, 1);
        b[2 * iu] += kxx * pv.x + kxy * pv.y - fx;
        b[2 * iu + 1] += kxy * pv.x + kyy * pv.y - fy;
      } else if (iv !== undefined && pu) {
        addBlock(iv, iv, 1);
        b[2 * iv] += kxx * pu.x + kxy * pu.y + fx;
        b[2 * iv + 1] += kxy * pu.x + kyy * pu.y + fy;
      }
    };

    for (const p of horizPairs) {
      const du = ctx.dofByNode.get(p.u)!;
      const dv = ctx.dofByNode.get(p.v)!;
      if (du === dv) continue;

      const ux = p.unitVectorUV.x;
      const uy = p.unitVectorUV.y;
      const nx = -uy;
      const ny = ux;

      const isLocked =
        p.distanceMode === "locked" || clampedMinimumPairs.has(p.pairKey);
      const d0 = clampedMinimumPairs.has(p.pairKey) ? 1 : p.distanceMeters;

      if (isLocked) {
        addPairToSystem(du, dv, ux, uy, nx, ny, LAMBDA_LOCK, LAMBDA_LOCK, d0);
      } else {
        const isEdited =
          changedEdgeIds.has(p.primaryEdge.id) ||
          (p.reciprocalEdge ? changedEdgeIds.has(p.reciprocalEdge.id) : false);
        const ratio = medianM / Math.max(p.distanceMeters, 10);
        const alphaBase = Math.min(16, Math.max(0.0625, ratio * ratio));
        const alpha = isEdited ? alphaBase * 25 : alphaBase;
        const kappa = (LAMBDA_GEO * alpha) / (LAMBDA_GEO + alpha);
        addPairToSystem(du, dv, ux, uy, nx, ny, kappa, LAMBDA_GEO, d0);
      }
    }

    const sol = dim > 0 ? solveSpdCholesky(dim, H, b) : new Float64Array(0);
    const nextPos = new Map<string, { x: number; y: number }>();
    for (const [d, pt] of ctx.pinnedDofCoords.entries()) {
      nextPos.set(d, { ...pt });
    }
    for (let i = 0; i < nFree; i++) {
      nextPos.set(freeDofs[i], {
        x: sol ? sol[2 * i] : ctx.dofPositions.get(freeDofs[i])?.x ?? 0,
        y: sol ? sol[2 * i + 1] : ctx.dofPositions.get(freeDofs[i])?.y ?? 0,
      });
    }
    finalPos = nextPos;

    let newlyClamped = false;
    proposedMetersByPairKey.clear();
    for (const p of horizPairs) {
      const du = ctx.dofByNode.get(p.u)!;
      const dv = ctx.dofByNode.get(p.v)!;
      const pu = finalPos.get(du) ?? { x: 0, y: 0 };
      const pv = finalPos.get(dv) ?? { x: 0, y: 0 };
      const proj = (pv.x - pu.x) * p.unitVectorUV.x + (pv.y - pu.y) * p.unitVectorUV.y;

      if (p.distanceMode === "locked") {
        proposedMetersByPairKey.set(p.pairKey, p.distanceMeters);
        continue;
      }

      if (clampedMinimumPairs.has(p.pairKey)) {
        proposedMetersByPairKey.set(p.pairKey, 1);
        continue;
      }

      const isEdited =
        changedEdgeIds.has(p.primaryEdge.id) ||
        (p.reciprocalEdge ? changedEdgeIds.has(p.reciprocalEdge.id) : false);
      const ratio = medianM / Math.max(p.distanceMeters, 10);
      const alphaBase = Math.min(16, Math.max(0.0625, ratio * ratio));
      const alpha = isEdited ? alphaBase * 25 : alphaBase;
      const dStar = (LAMBDA_GEO * proj + alpha * p.distanceMeters) / (LAMBDA_GEO + alpha);

      if (dStar < 1) {
        clampedMinimumPairs.add(p.pairKey);
        newlyClamped = true;
      } else {
        proposedMetersByPairKey.set(p.pairKey, Math.max(1, Math.round(dStar)));
      }
    }

    if (!newlyClamped) break;
  }

  const conflictKindsByPairKey = new Map<
    string,
    "compass_conflict" | "overconstrained_locked"
  >();
  for (const p of horizPairs) {
    const du = ctx.dofByNode.get(p.u)!;
    const dv = ctx.dofByNode.get(p.v)!;
    const pu = finalPos.get(du) ?? { x: 0, y: 0 };
    const pv = finalPos.get(dv) ?? { x: 0, y: 0 };
    const dStar = proposedMetersByPairKey.get(p.pairKey) ?? p.distanceMeters;
    const rx = pv.x - pu.x - dStar * p.unitVectorUV.x;
    const ry = pv.y - pu.y - dStar * p.unitVectorUV.y;
    const eLong = Math.abs(rx * p.unitVectorUV.x + ry * p.unitVectorUV.y);
    const eLat = Math.abs(-rx * p.unitVectorUV.y + ry * p.unitVectorUV.x);
    if (
      eLong > longitudinalTolerance(dStar) ||
      eLat > lateralTolerance(dStar)
    ) {
      if (p.distanceMode === "locked") {
        conflictKindsByPairKey.set(p.pairKey, "overconstrained_locked");
      } else if (clampedMinimumPairs.has(p.pairKey) || eLat > lateralTolerance(dStar)) {
        conflictKindsByPairKey.set(p.pairKey, "compass_conflict");
      } else {
        conflictKindsByPairKey.set(p.pairKey, "overconstrained_locked");
      }
    }
  }

  return { finalPos, proposedMetersByPairKey, conflictKindsByPairKey };
}

export function solvePriorityBasisPositions(params: {
  nodeIds: string[];
  pairs: ReducedPair[];
  virtualOffsets?: VirtualPortalOffset[];
  uf: UnionFind;
  dofByNode: Map<string, string>;
  pinnedDofCoords: Map<string, { x: number; y: number }>;
  preferredOriginDof?: string | null;
  changedEdgeIds?: Set<string>;
  scopeContainerId: string | null;
  mappedIdByLocationId: Map<string, string>;
  directLocationIds: Set<string>;
  nodeIdsByDof: Map<string, string[]>;
  anchorResolutions: Record<string, AnchorResolution>;
  anchorDiagnostics: EdgeConsistencyDiagnostic[];
}): {
  dofPositions: Map<string, { x: number; y: number }>;
  componentByDof: Map<string, string>;
} {
  const {
    nodeIds,
    pairs,
    virtualOffsets = [],
    uf,
    dofByNode,
    pinnedDofCoords,
    preferredOriginDof,
    changedEdgeIds,
    scopeContainerId,
    mappedIdByLocationId,
    directLocationIds,
    nodeIdsByDof,
    anchorResolutions,
    anchorDiagnostics,
  } = params;
  const changedSet = changedEdgeIds ?? new Set<string>();
  const dofSet = new Set<string>();
  for (const id of nodeIds) dofSet.add(uf.find(id));
  const dofs = Array.from(dofSet).sort((a, b) => a.localeCompare(b));

  const horizPairs = pairs.filter(
    (p) => p.distanceMode !== "non_euclidean" && !p.isVertical
  );
  const adj = new Map<string, string[]>();
  for (const d of dofs) adj.set(d, []);
  for (const p of horizPairs) {
    const du = dofByNode.get(p.u)!;
    const dv = dofByNode.get(p.v)!;
    if (du === dv) continue;
    adj.get(du)?.push(dv);
    adj.get(dv)?.push(du);
  }
  for (const vo of virtualOffsets) {
    const du = dofByNode.get(vo.u);
    const dv = dofByNode.get(vo.v);
    if (!du || !dv || du === dv) continue;
    adj.get(du)?.push(dv);
    adj.get(dv)?.push(du);
  }

  // Priority order: locked first -> changed/edited -> established oldest -> newest last
  const getTier = (p: ReducedPair): number => {
    if (p.distanceMode === "locked") return 0;
    const isChanged =
      changedSet.has(p.primaryEdge.id) ||
      (p.reciprocalEdge ? changedSet.has(p.reciprocalEdge.id) : false);
    if (isChanged) return 1;
    return 2;
  };
  const orderedPairs = [...horizPairs].sort((a, b) => {
    const ta = getTier(a);
    const tb = getTier(b);
    if (ta !== tb) return ta - tb;
    if (a.minEdgeIndex !== b.minEdgeIndex) return a.minEdgeIndex - b.minEdgeIndex;
    return a.pairKey.localeCompare(b.pairKey);
  });

  // Connected components of DOFs
  const componentByDof = new Map<string, string>();
  const placed = new Map<string, { x: number; y: number }>();
  const clusterUf = new UnionFind();
  for (const [d, pt] of pinnedDofCoords.entries()) {
    placed.set(d, { ...pt });
    clusterUf.find(d);
  }

  for (const start of dofs) {
    if (componentByDof.has(start)) continue;
    const comp: string[] = [];
    const queue = [start];
    componentByDof.set(start, start);
    for (let i = 0; i < queue.length; i++) {
      const curr = queue[i];
      comp.push(curr);
      for (const nb of adj.get(curr) ?? []) {
        if (!componentByDof.has(nb)) {
          componentByDof.set(nb, start);
          queue.push(nb);
        }
      }
    }
    const hasPin = comp.some((d) => placed.has(d));
    if (!hasPin && comp.length > 0) {
      const compSet = new Set(comp);
      let originDof: string | null = null;
      if (preferredOriginDof && compSet.has(preferredOriginDof)) {
        originDof = preferredOriginDof;
      } else {
        const firstPair = orderedPairs.find(
          (p) =>
            compSet.has(dofByNode.get(p.u)!) && compSet.has(dofByNode.get(p.v)!)
        );
        if (firstPair) {
          originDof = dofByNode.get(firstPair.u)!;
        } else {
          originDof = [...comp].sort((a, b) => a.localeCompare(b))[0];
        }
      }
      placed.set(originDof, { x: 0, y: 0 });
      clusterUf.find(originDof);
    }
  }

  for (const d of dofs) {
    if (!placed.has(d)) {
      clusterUf.find(d);
    }
  }

  // Grow Prim-style priority spanning forest (anchors & oldest established links take precedence)
  // Propagate internal portal-to-portal offsets across expanded child containers immediately whenever one portal is placed
  const propagateVirtualOffsets = (): boolean => {
    if (virtualOffsets.length === 0) return false;
    let placedAny = false;
    let loopMoved = true;
    while (loopMoved) {
      loopMoved = false;
      for (const vo of virtualOffsets) {
        const du = dofByNode.get(vo.u);
        const dv = dofByNode.get(vo.v);
        if (!du || !dv || du === dv) continue;
        const pu = placed.get(du);
        const pv = placed.get(dv);
        if (pu && !pv) {
          placed.set(dv, { x: pu.x + vo.dx, y: pu.y + vo.dy });
          clusterUf.union(du, dv);
          placedAny = true;
          loopMoved = true;
        } else if (!pu && pv) {
          placed.set(du, { x: pv.x - vo.dx, y: pv.y - vo.dy });
          clusterUf.union(du, dv);
          placedAny = true;
          loopMoved = true;
        }
      }
    }
    return placedAny;
  };

  propagateVirtualOffsets();

  const basisPairKeys = new Set<string>();
  const basisPairs: ReducedPair[] = [];
  let progressed = true;
  while (progressed) {
    progressed = propagateVirtualOffsets();
    for (const p of orderedPairs) {
      if (basisPairKeys.has(p.pairKey)) continue;
      const du = dofByNode.get(p.u)!;
      const dv = dofByNode.get(p.v)!;
      if (du === dv) continue;
      const pu = placed.get(du);
      const pv = placed.get(dv);
      if (pu && !pv) {
        placed.set(dv, {
          x: pu.x + p.distanceMeters * p.unitVectorUV.x,
          y: pu.y + p.distanceMeters * p.unitVectorUV.y,
        });
        clusterUf.union(du, dv);
        basisPairKeys.add(p.pairKey);
        basisPairs.push(p);
        propagateVirtualOffsets();
        progressed = true;
        break;
      }
      if (!pu && pv) {
        placed.set(du, {
          x: pv.x - p.distanceMeters * p.unitVectorUV.x,
          y: pv.y - p.distanceMeters * p.unitVectorUV.y,
        });
        clusterUf.union(du, dv);
        basisPairKeys.add(p.pairKey);
        basisPairs.push(p);
        propagateVirtualOffsets();
        progressed = true;
        break;
      }
    }
  }

  // Targeted multi-anchor bridge reconciliation only when free L-bends span distinct anchor pins
  const lateralCrossPinBridges = orderedPairs.filter((p) => {
    if (basisPairKeys.has(p.pairKey)) return false;
    const du = dofByNode.get(p.u)!;
    const dv = dofByNode.get(p.v)!;
    if (du === dv) return false;
    if (clusterUf.find(du) === clusterUf.find(dv)) return false;
    if (pinnedDofCoords.has(du) && pinnedDofCoords.has(dv)) return false;
    const pu = placed.get(du);
    const pv = placed.get(dv);
    if (!pu || !pv) return false;
    const dx = pv.x - pu.x;
    const dy = pv.y - pu.y;
    const euclid = Math.hypot(dx, dy);
    const eLat = Math.abs(-dx * p.unitVectorUV.y + dy * p.unitVectorUV.x);
    return eLat > lateralTolerance(Math.max(1, euclid));
  });

  if (lateralCrossPinBridges.length > 0) {
    const bridgeCtx: ScopedSolverContext = {
      scopeContainerId,
      mappedIdByLocationId,
      ownerChildByLocId: new Map<string, string | null>(),
      portalsByChildContainer: new Map<string, string[]>(),
      expandedChildContainerIds: new Set<string>(),
      directLocationIds,
      nodeIds,
      pairs: [...basisPairs, ...lateralCrossPinBridges],
      virtualOffsets,
      uf,
      dofByNode,
      nodeIdsByDof,
      componentByDof,
      pinnedDofCoords,
      anchorResolutions,
      anchorDiagnostics,
      dofPositions: placed,
    };
    const { finalPos, conflictKindsByPairKey } = solveReconciliationInternal(
      bridgeCtx,
      changedSet
    );
    if (conflictKindsByPairKey.size === 0) {
      return { dofPositions: finalPos, componentByDof };
    }
  }

  return { dofPositions: placed, componentByDof };
}
