import type {
  CompassDirection,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import {
  OPPOSITE_COMPASS,
  pickCompassSlot,
  resolveAutoTargetSlot,
} from "../topologyProjection";
import {
  COMPASS_UNIT_VECTORS,
  MIN_COMPASS_COS,
  findLowestCommonContainer,
  longitudinalTolerance,
  vectorToCompass,
  type ConsistencyAnalysisOptions,
  type ConsistencyReport,
  type EdgeConsistencyDiagnostic,
  type ExistingLinkSuggestion,
  type ImpliedEdgeGeometry,
  type ReconciliationAdjustment,
  type WorldConsistencySummary,
} from "./typesAndAnchors";
import {
  getSecretHiddenAnchorLocationIds,
  getVisibleEdges,
  type ScopedSolverContext,
} from "./scopeReduction";
import { solveScopeLayoutInternal } from "./scopeLayoutSolver";

/**
 * Estimate implied Euclidean distance and 8-way compass direction between two locations
 * when they already share a 2D connected component or independent anchored coordinates.
 * Returns `null` when connecting an unlinked node or across disconnected components.
 */
export function estimateImpliedEdgeDistance(params: {
  fromLocationId: string;
  toLocationId: string;
  scopeContainerId: string | null;
  containers: readonly LocationContainer[];
  locations: readonly LocationNode[];
  edges: readonly LocationEdge[];
  sourceCompass?: CompassDirection;
  options?: ConsistencyAnalysisOptions;
}): ImpliedEdgeGeometry | null {
  const {
    fromLocationId,
    toLocationId,
    scopeContainerId,
    containers,
    locations,
    edges,
    sourceCompass,
    options,
  } = params;
  if (!fromLocationId || !toLocationId || fromLocationId === toLocationId) {
    return null;
  }
  const contById = new Map(containers.map((c) => [c.id, c]));
  const locById = new Map(locations.map((l) => [l.id, l]));
  const fromLoc = locById.get(fromLocationId);
  const toLoc = locById.get(toLocationId);
  if (!fromLoc || !toLoc) return null;

  const visibleEdges = getVisibleEdges(edges, options);
  const skippedAnchorLocationIds = getSecretHiddenAnchorLocationIds(
    locations,
    edges,
    visibleEdges,
    options
  );
  const focusIds = new Set([fromLocationId, toLocationId]);

  const evaluateCtx = (ctx: ScopedSolverContext): ImpliedEdgeGeometry | null => {
    const mFrom = ctx.mappedIdByLocationId.get(fromLocationId);
    const mTo = ctx.mappedIdByLocationId.get(toLocationId);
    if (!mFrom || !mTo || mFrom === mTo) return null;
    const du = ctx.dofByNode.get(mFrom);
    const dv = ctx.dofByNode.get(mTo);
    if (!du || !dv || du === dv) return null;

    const compU = ctx.componentByDof.get(du);
    const compV = ctx.componentByDof.get(dv);
    const pinnedComps = new Set<string>();
    for (const pinnedDof of ctx.pinnedDofCoords.keys()) {
      const c = ctx.componentByDof.get(pinnedDof);
      if (c) pinnedComps.add(c);
    }
    const sameComp = Boolean(compU && compU === compV);
    const bothAnchored = Boolean(
      compU && compV && pinnedComps.has(compU) && pinnedComps.has(compV)
    );
    if (!sameComp && !bothAnchored) return null;

    const pu = ctx.dofPositions.get(du);
    const pv = ctx.dofPositions.get(dv);
    if (!pu || !pv) return null;
    const dx = pv.x - pu.x;
    const dy = pv.y - pu.y;
    const euclid = Math.hypot(dx, dy);
    if (!Number.isFinite(euclid) || euclid < 1) return null;
    return {
      distanceMeters: Math.max(1, Math.round(euclid)),
      compassDirection: vectorToCompass(dx, dy),
      dx,
      dy,
    };
  };

  const matchesSourceCompass = (geom: ImpliedEdgeGeometry): boolean => {
    if (!sourceCompass) return true;
    const euclid = Math.hypot(geom.dx, geom.dy);
    if (euclid <= 5) return true;
    const u = COMPASS_UNIT_VECTORS[sourceCompass];
    return (geom.dx * u.x + geom.dy * u.y) / euclid >= MIN_COMPASS_COS;
  };

  const tryScope = (targetScopeId: string | null): ImpliedEdgeGeometry | null => {
    const ctx = solveScopeLayoutInternal({
      scopeContainerId: targetScopeId,
      containers,
      locations,
      visibleEdges,
      excludedSubtreeContainerIds: new Set<string>(),
      depth: 0,
      focusLocationIds: focusIds,
      skippedAnchorLocationIds,
    });
    const directGeom = evaluateCtx(ctx);
    if (directGeom && sourceCompass && matchesSourceCompass(directGeom)) {
      return directGeom;
    }

    const unexpandedCandidates = [
      ctx.ownerChildByLocId.get(fromLocationId) ?? null,
      ctx.ownerChildByLocId.get(toLocationId) ?? null,
    ]
      .filter((cid): cid is string => typeof cid === "string" && cid.length > 0)
      .filter(
        (cid, idx, arr) =>
          arr.indexOf(cid) === idx &&
          !ctx.expandedChildContainerIds.has(cid) &&
          (ctx.portalsByChildContainer.get(cid)?.length ?? 0) >= 2
      );

    if (sourceCompass) {
      for (const candCid of unexpandedCandidates) {
        const trialExpanded = new Set(ctx.expandedChildContainerIds);
        trialExpanded.add(candCid);
        const trialCtx = solveScopeLayoutInternal({
          scopeContainerId: targetScopeId,
          containers,
          locations,
          visibleEdges,
          excludedSubtreeContainerIds: new Set<string>(),
          depth: 0,
          focusLocationIds: focusIds,
          explicitExpandedChildIds: trialExpanded,
          skippedAnchorLocationIds,
        });
        const trialGeom = evaluateCtx(trialCtx);
        if (trialGeom && matchesSourceCompass(trialGeom)) {
          return trialGeom;
        }
      }
    } else if (directGeom) {
      // When suggesting both distance & compass freely (no constrained sourceCompass),
      // expand sprawling multi-portal child containers whose internal portal separation >= 400m.
      for (const candCid of unexpandedCandidates) {
        const trialExpanded = new Set(ctx.expandedChildContainerIds);
        trialExpanded.add(candCid);
        const trialCtx = solveScopeLayoutInternal({
          scopeContainerId: targetScopeId,
          containers,
          locations,
          visibleEdges,
          excludedSubtreeContainerIds: new Set<string>(),
          depth: 0,
          focusLocationIds: focusIds,
          explicitExpandedChildIds: trialExpanded,
        });
        const trialGeom = evaluateCtx(trialCtx);
        if (
          trialGeom &&
          Math.hypot(trialGeom.dx - directGeom.dx, trialGeom.dy - directGeom.dy) >= 400
        ) {
          return trialGeom;
        }
      }
    }

    return directGeom;
  };

  const directRes = tryScope(scopeContainerId);
  if (directRes) return directRes;

  const lcaScope = findLowestCommonContainer(
    fromLoc.container_id,
    toLoc.container_id,
    contById
  );
  if (lcaScope !== scopeContainerId) {
    return tryScope(lcaScope);
  }
  return null;
}


/**
 * Compute implied metric distance and conflict-free attachment ports when linking two existing locations.
 * Returns `null` when the two endpoints do not yet share a 2D coordinate frame or anchor scope.
 */
export function suggestExistingLinkGeometry(params: {
  fromLocationId: string;
  toLocationId: string;
  draggedSourceSlot: CompassDirection;
  sourceOccupiedPorts: ReadonlySet<CompassDirection>;
  targetOccupiedPorts: ReadonlySet<CompassDirection>;
  scopeContainerId: string | null;
  containers: readonly LocationContainer[];
  locations: readonly LocationNode[];
  edges: readonly LocationEdge[];
  options?: ConsistencyAnalysisOptions;
}): ExistingLinkSuggestion | null {
  const {
    fromLocationId,
    toLocationId,
    draggedSourceSlot,
    sourceOccupiedPorts,
    targetOccupiedPorts,
    scopeContainerId,
    containers,
    locations,
    edges,
    options,
  } = params;

  const implied = estimateImpliedEdgeDistance({
    fromLocationId,
    toLocationId,
    scopeContainerId,
    containers,
    locations,
    edges,
    options,
  });
  if (!implied) return null;

  const srcOcc = new Set(sourceOccupiedPorts);
  const tgtOcc = new Set(targetOccupiedPorts);
  const sourceCompass = implied.compassDirection;
  const targetCompass = OPPOSITE_COMPASS[sourceCompass];
  const sourceWasOccupied = srcOcc.has(sourceCompass);
  const resolvedSourceSlot = !sourceWasOccupied
    ? sourceCompass
    : !srcOcc.has(draggedSourceSlot)
    ? draggedSourceSlot
    : pickCompassSlot(sourceCompass, srcOcc);
  const targetRes = resolveAutoTargetSlot(resolvedSourceSlot, tgtOcc);

  return {
    distanceMeters: implied.distanceMeters,
    sourceCompass,
    targetCompass,
    resolvedSourceSlot,
    sourceWasOccupied,
    sourceChangedFromDragged: resolvedSourceSlot !== draggedSourceSlot,
    resolvedTargetSlot: targetRes.slot,
    targetWasOccupied: targetRes.isFallback || targetRes.collides,
    fromGeometry: true,
  };
}

/**
 * Analyze 2D compass-vector & metric consistency for a given container scope
 * (or World Root when `scopeContainerId === null`), including outer-scope anchors,
 * 25° 8-way compass sector validation, triangle-inequality shortcuts, and priority basis reconciliation.
 */
export function analyzeSpatialConsistency(params: {
  scopeContainerId: string | null;
  containers: readonly LocationContainer[];
  locations: readonly LocationNode[];
  edges: readonly LocationEdge[];
  options?: ConsistencyAnalysisOptions;
}): ConsistencyReport {
  const { scopeContainerId, containers, locations, edges, options } = params;
  const locById = new Map(locations.map((l) => [l.id, l]));
  const visibleEdges = getVisibleEdges(edges, options);
  const skippedAnchorLocationIds = getSecretHiddenAnchorLocationIds(
    locations,
    edges,
    visibleEdges,
    options
  );
  const changedSet = new Set(options?.changedEdgeIds ?? []);

  const ctx = solveScopeLayoutInternal({
    scopeContainerId,
    containers,
    locations,
    visibleEdges,
    excludedSubtreeContainerIds: new Set<string>(),
    depth: 0,
    changedEdgeIds: changedSet,
    skippedAnchorLocationIds,
  });

  const diagnostics: EdgeConsistencyDiagnostic[] = [...ctx.anchorDiagnostics];
  const diagnosticsByEdgeId: Record<string, EdgeConsistencyDiagnostic> = {};
  const proposedAdjustments: ReconciliationAdjustment[] = [];
  const proposedByEdgeId: Record<string, ReconciliationAdjustment> = {};

  // Pre-pass: record Euclidean implied distances for flexible mismatching links so alternate-path
  // triangle checks don't treat an erroneous 20m chord as a bogus short alternate path
  const suggestedByDistanceMismatchPair = new Map<string, number>();
  for (const p of ctx.pairs) {
    if (p.distanceMode === "non_euclidean" || p.isVertical) continue;
    const du = ctx.dofByNode.get(p.u)!;
    const dv = ctx.dofByNode.get(p.v)!;
    const pu = ctx.dofPositions.get(du) ?? { x: 0, y: 0 };
    const pv = ctx.dofPositions.get(dv) ?? { x: 0, y: 0 };
    const dx = pv.x - pu.x;
    const dy = pv.y - pu.y;
    const euclid = Math.hypot(dx, dy);
    const proj = dx * p.unitVectorUV.x + dy * p.unitVectorUV.y;
    const eDist = Math.round(Math.abs(euclid - p.distanceMeters));
    const distTol = longitudinalTolerance(euclid);
    const cosTheta = euclid > 1e-6 ? proj / euclid : 1;
    const compassValid = euclid <= 5 || cosTheta >= MIN_COMPASS_COS;
    if (compassValid && eDist > distTol && p.distanceMode === "flexible") {
      suggestedByDistanceMismatchPair.set(
        p.pairKey,
        Math.max(1, Math.round(euclid))
      );
    }
  }

  // Build alternate-path graph for triangle-inequality checks over non-non_euclidean pairs
  const physicalPairs = ctx.pairs.filter((p) => p.distanceMode !== "non_euclidean");
  const shortestAltDistance = (excludePairKey: string, start: string, goal: string): number => {
    const dist = new Map<string, number>([[start, 0]]);
    const visited = new Set<string>();
    const adj = new Map<string, Array<{ to: string; w: number }>>();
    for (const p of physicalPairs) {
      if (p.pairKey === excludePairKey) continue;
      if (!adj.has(p.u)) adj.set(p.u, []);
      if (!adj.has(p.v)) adj.set(p.v, []);
      const weight = suggestedByDistanceMismatchPair.get(p.pairKey) ?? p.distanceMeters;
      adj.get(p.u)!.push({ to: p.v, w: weight });
      adj.get(p.v)!.push({ to: p.u, w: weight });
    }

    while (true) {
      let bestNode: string | null = null;
      let bestDist = Infinity;
      for (const [node, d] of dist.entries()) {
        if (!visited.has(node) && d < bestDist) {
          bestDist = d;
          bestNode = node;
        }
      }
      if (!bestNode || bestNode === goal) return bestDist;
      visited.add(bestNode);
      for (const nxt of adj.get(bestNode) ?? []) {
        const nd = bestDist + nxt.w;
        if (nd < (dist.get(nxt.to) ?? Infinity)) {
          dist.set(nxt.to, nd);
        }
      }
    }
  };

  for (const p of ctx.pairs) {
    const fromName = locById.get(p.primaryEdge.from_location_id)?.name ?? p.u;
    const toName = locById.get(p.primaryEdge.to_location_id)?.name ?? p.v;

    if (p.asymmetricReason && p.distanceMode !== "non_euclidean") {
      const asymDiag: EdgeConsistencyDiagnostic = {
        pairKey: p.pairKey,
        primaryEdgeId: p.primaryEdge.id,
        reciprocalEdgeId: p.reciprocalEdge?.id ?? null,
        fromLocationId: p.primaryEdge.from_location_id,
        toLocationId: p.primaryEdge.to_location_id,
        fromName,
        toName,
        kind: "asymmetric_pair",
        severity: "info",
        currentMeters: p.distanceMeters,
        suggestedMeters: null,
        longitudinalErrorMeters: 0,
        lateralErrorMeters: 0,
        message: `${fromName} ↔ ${toName}: ${p.asymmetricReason}`,
        scopeContainerId,
      };
      diagnostics.push(asymDiag);
      diagnosticsByEdgeId[p.primaryEdge.id] = asymDiag;
      if (p.reciprocalEdge) {
        diagnosticsByEdgeId[p.reciprocalEdge.id] = asymDiag;
      }
    }

    if (p.distanceMode === "non_euclidean" || p.isVertical) {
      continue;
    }

    const du = ctx.dofByNode.get(p.u)!;
    const dv = ctx.dofByNode.get(p.v)!;
    const pu = ctx.dofPositions.get(du) ?? { x: 0, y: 0 };
    const pv = ctx.dofPositions.get(dv) ?? { x: 0, y: 0 };
    const dx = pv.x - pu.x;
    const dy = pv.y - pu.y;
    const euclid = Math.hypot(dx, dy);
    const suggestedEuclid = Math.max(1, Math.round(euclid));
    const proj = dx * p.unitVectorUV.x + dy * p.unitVectorUV.y;
    const eLat = Math.round(Math.abs(-dx * p.unitVectorUV.y + dy * p.unitVectorUV.x));
    const eDist = Math.round(Math.abs(euclid - p.distanceMeters));
    const distTol = longitudinalTolerance(euclid);
    const cosTheta = euclid > 1e-6 ? proj / euclid : 1;
    const compassValid = euclid <= 5 || cosTheta >= MIN_COMPASS_COS;
    const impliedCompass = euclid > 1e-6 ? vectorToCompass(dx, dy) : null;

    let diag: EdgeConsistencyDiagnostic | null = null;
    if (!compassValid) {
      diag = {
        pairKey: p.pairKey,
        primaryEdgeId: p.primaryEdge.id,
        reciprocalEdgeId: p.reciprocalEdge?.id ?? null,
        fromLocationId: p.primaryEdge.from_location_id,
        toLocationId: p.primaryEdge.to_location_id,
        fromName,
        toName,
        kind: "compass_conflict",
        severity: "error",
        currentMeters: p.distanceMeters,
        suggestedMeters: null,
        longitudinalErrorMeters: eDist,
        lateralErrorMeters: eLat,
        message: `${fromName} ↔ ${toName}: Compass direction (${p.dirUV}) conflicts with surrounding geometry (implies ~${suggestedEuclid}m${
          impliedCompass ? ` ${impliedCompass}` : ""
        }). Adjust compass bearing or mark Non-Euclidean.`,
        scopeContainerId,
      };
    } else if (eDist > distTol) {
      if (p.distanceMode === "locked") {
        diag = {
          pairKey: p.pairKey,
          primaryEdgeId: p.primaryEdge.id,
          reciprocalEdgeId: p.reciprocalEdge?.id ?? null,
          fromLocationId: p.primaryEdge.from_location_id,
          toLocationId: p.primaryEdge.to_location_id,
          fromName,
          toName,
          kind: "overconstrained_locked",
          severity: "error",
          currentMeters: p.distanceMeters,
          suggestedMeters: null,
          longitudinalErrorMeters: eDist,
          lateralErrorMeters: eLat,
          message: `${fromName} ↔ ${toName}: Locked distance (${p.distanceMeters}m) conflicts with anchors or other locked links (geometry implies ~${suggestedEuclid}m).`,
          scopeContainerId,
        };
      } else {
        diag = {
          pairKey: p.pairKey,
          primaryEdgeId: p.primaryEdge.id,
          reciprocalEdgeId: p.reciprocalEdge?.id ?? null,
          fromLocationId: p.primaryEdge.from_location_id,
          toLocationId: p.primaryEdge.to_location_id,
          fromName,
          toName,
          kind: "distance_mismatch",
          severity: "warning",
          currentMeters: p.distanceMeters,
          suggestedMeters: suggestedEuclid,
          longitudinalErrorMeters: eDist,
          lateralErrorMeters: eLat,
          message: `${fromName} ↔ ${toName} is ${p.distanceMeters}m, but anchors/loop geometry imply ~${suggestedEuclid}m.`,
          scopeContainerId,
        };

        if (Math.abs(suggestedEuclid - p.distanceMeters) >= 1) {
          const adj: ReconciliationAdjustment = {
            edgeId: p.primaryEdge.id,
            reciprocalEdgeId: p.reciprocalEdge?.id ?? null,
            fromLocationId: p.primaryEdge.from_location_id,
            toLocationId: p.primaryEdge.to_location_id,
            fromName,
            toName,
            currentMeters: p.distanceMeters,
            proposedMeters: suggestedEuclid,
            deltaMeters: suggestedEuclid - p.distanceMeters,
            scopeContainerId,
          };
          proposedAdjustments.push(adj);
          proposedByEdgeId[p.primaryEdge.id] = adj;
          if (p.reciprocalEdge) {
            proposedByEdgeId[p.reciprocalEdge.id] = adj;
          }
        }
      }
    } else {
      const altDist = shortestAltDistance(p.pairKey, p.u, p.v);
      const violatesTriangle =
        Number.isFinite(altDist) && altDist + distTol < p.distanceMeters;
      if (violatesTriangle) {
        diag = {
          pairKey: p.pairKey,
          primaryEdgeId: p.primaryEdge.id,
          reciprocalEdgeId: p.reciprocalEdge?.id ?? null,
          fromLocationId: p.primaryEdge.from_location_id,
          toLocationId: p.primaryEdge.to_location_id,
          fromName,
          toName,
          kind: "triangle_inequality",
          severity: "warning",
          currentMeters: p.distanceMeters,
          suggestedMeters: Math.max(1, Math.round(altDist)),
          longitudinalErrorMeters: Math.round(p.distanceMeters - altDist),
          lateralErrorMeters: 0,
          shortcutMeters: Math.round(altDist),
          message: `${fromName} ↔ ${toName} (${p.distanceMeters}m) is longer than an alternate path (${Math.round(altDist)}m). Reconcile or mark Non-Euclidean.`,
          scopeContainerId,
        };
      }
    }

    if (diag) {
      diagnostics.push(diag);
      diagnosticsByEdgeId[p.primaryEdge.id] = diag;
      if (p.reciprocalEdge) {
        diagnosticsByEdgeId[p.reciprocalEdge.id] = diag;
      }
    }
  }

  let errorCount = 0;
  let warningCount = 0;
  let infoCount = 0;
  for (const d of diagnostics) {
    if (d.severity === "error") errorCount += 1;
    else if (d.severity === "warning") warningCount += 1;
    else infoCount += 1;
  }

  return {
    scopeContainerId,
    diagnostics,
    diagnosticsByEdgeId,
    anchorResolutions: ctx.anchorResolutions,
    proposedAdjustments,
    proposedByEdgeId,
    errorCount,
    warningCount,
    infoCount,
  };
}

/** Convenience helper returning proposed flexible distance adjustments for a view. */
export function computeReconciliationPlan(params: {
  scopeContainerId: string | null;
  containers: readonly LocationContainer[];
  locations: readonly LocationNode[];
  edges: readonly LocationEdge[];
  options?: ConsistencyAnalysisOptions;
}): ReconciliationAdjustment[] {
  return analyzeSpatialConsistency(params).proposedAdjustments;
}

/** Analyze World Root and every container scope for the global Consistency panel. */
export function analyzeWorldConsistencySummary(params: {
  containers: readonly LocationContainer[];
  locations: readonly LocationNode[];
  edges: readonly LocationEdge[];
  options?: ConsistencyAnalysisOptions;
}): WorldConsistencySummary {
  const { containers, locations, edges, options } = params;
  const scopeIds: Array<{ id: string | null; label: string }> = [
    { id: null, label: "World Root" },
    ...containers
      .slice()
      .sort((a, b) => b.depth - a.depth || a.name.localeCompare(b.name))
      .map((c) => ({ id: c.id, label: `${c.name} (L${c.depth})` })),
  ];

  const byScope: WorldConsistencySummary["byScope"] = [];
  const allDiagnostics: EdgeConsistencyDiagnostic[] = [];
  const allProposedAdjustments: ReconciliationAdjustment[] = [];
  let totalErrors = 0;
  let totalWarnings = 0;
  let totalInfos = 0;

  for (const sc of scopeIds) {
    const report = analyzeSpatialConsistency({
      scopeContainerId: sc.id,
      containers,
      locations,
      edges,
      options,
    });
    byScope.push({ containerId: sc.id, label: sc.label, report });
    totalErrors += report.errorCount;
    totalWarnings += report.warningCount;
    totalInfos += report.infoCount;
    allDiagnostics.push(...report.diagnostics);
    allProposedAdjustments.push(...report.proposedAdjustments);
  }

  return {
    totalErrors,
    totalWarnings,
    totalInfos,
    byScope,
    allDiagnostics,
    allProposedAdjustments,
  };
}
