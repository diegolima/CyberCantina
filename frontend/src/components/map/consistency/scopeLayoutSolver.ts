import type {
  CompassDirection,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import { getDescendantContainerIds } from "../mapValidation";
import { OPPOSITE_COMPASS } from "../topologyProjection";
import {
  COMPASS_UNIT_VECTORS,
  MAX_RECURSIVE_DEPTH,
  MIN_COMPASS_COS,
  findLowestCommonContainer,
  getEffectiveCompass,
  isValidSpatialAnchor,
  longitudinalTolerance,
  normalizeEdgeDistanceMode,
  normalizeEdgeIsVertical,
  type AnchorResolution,
  type EdgeConsistencyDiagnostic,
} from "./typesAndAnchors";
import {
  UnionFind,
  buildReducedPairsForScope,
  resolveChildContainerMap,
  type ScopedSolverContext,
  type VirtualPortalOffset,
} from "./scopeReduction";
import { solvePriorityBasisPositions } from "./basisAndReconciler";

export function computeChildPortalOffsets(params: {
  expandedChildContainerIds: Set<string>;
  portalsByChildContainer: Map<string, string[]>;
  containers: readonly LocationContainer[];
  locations: readonly LocationNode[];
  visibleEdges: readonly LocationEdge[];
  depth: number;
}): VirtualPortalOffset[] {
  const {
    expandedChildContainerIds,
    portalsByChildContainer,
    containers,
    locations,
    visibleEdges,
    depth,
  } = params;
  if (expandedChildContainerIds.size === 0 || depth >= MAX_RECURSIVE_DEPTH) {
    return [];
  }
  const offsets: VirtualPortalOffset[] = [];
  for (const childCid of Array.from(expandedChildContainerIds).sort((a, b) =>
    a.localeCompare(b)
  )) {
    const portalLocIds = portalsByChildContainer.get(childCid) ?? [];
    if (portalLocIds.length < 2) continue;
    const internalCtx = solveScopeLayoutInternal({
      scopeContainerId: childCid,
      containers,
      locations,
      visibleEdges,
      excludedSubtreeContainerIds: new Set<string>(),
      depth: depth + 1,
      skipAnchors: true,
      focusLocationIds: new Set(portalLocIds),
    });

    const byComp = new Map<string, Array<{ locId: string; x: number; y: number }>>();
    for (const locId of portalLocIds) {
      const mapped = internalCtx.mappedIdByLocationId.get(locId);
      const dof = mapped ? internalCtx.dofByNode.get(mapped) : undefined;
      const pt = dof ? internalCtx.dofPositions.get(dof) : undefined;
      const comp = dof ? internalCtx.componentByDof.get(dof) : undefined;
      if (!dof || !pt || !comp) continue;
      const arr = byComp.get(comp) ?? [];
      arr.push({ locId, x: pt.x, y: pt.y });
      byComp.set(comp, arr);
    }

    for (const group of byComp.values()) {
      if (group.length < 2) continue;
      const root = group[0];
      for (let i = 1; i < group.length; i++) {
        const other = group[i];
        offsets.push({
          u: root.locId,
          v: other.locId,
          dx: other.x - root.x,
          dy: other.y - root.y,
        });
      }
    }
  }
  return offsets;
}

export function countChildBoundaryIssues(
  ctx: ScopedSolverContext,
  childContainerId: string
): { errors: number; warnings: number } {
  let errors = 0;
  let warnings = 0;
  for (const p of ctx.pairs) {
    if (p.distanceMode === "non_euclidean" || p.isVertical) continue;
    const cFrom = ctx.ownerChildByLocId.get(p.rawU);
    const cTo = ctx.ownerChildByLocId.get(p.rawV);
    if (cFrom !== childContainerId && cTo !== childContainerId) continue;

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

    if (!compassValid) {
      errors += 1;
    } else if (eDist > distTol) {
      if (p.distanceMode === "locked") {
        errors += 1;
      } else {
        warnings += 1;
      }
    }
  }
  return { errors, warnings };
}

export function solveSingleScopePass(params: {
  scopeContainerId: string | null;
  containers: readonly LocationContainer[];
  locations: readonly LocationNode[];
  visibleEdges: readonly LocationEdge[];
  excludedSubtreeContainerIds: Set<string>;
  depth: number;
  changedEdgeIds?: Set<string>;
  expandedChildContainerIds: Set<string>;
  focusLocationIds?: Set<string>;
  skipAnchors?: boolean;
  skippedAnchorLocationIds?: Set<string>;
}): ScopedSolverContext {
  const {
    scopeContainerId,
    containers,
    locations,
    visibleEdges,
    excludedSubtreeContainerIds,
    depth,
    changedEdgeIds,
    expandedChildContainerIds,
    focusLocationIds,
    skipAnchors = false,
    skippedAnchorLocationIds,
  } = params;

  const contById = new Map(containers.map((c) => [c.id, c]));
  const locById = new Map(locations.map((l) => [l.id, l]));

  const {
    mappedIdByLocationId,
    ownerChildByLocId,
    portalsByChildContainer,
    directLocationIds,
    nodeIds,
    pairs,
  } = buildReducedPairsForScope({
    scopeContainerId,
    locations,
    containers,
    visibleEdges,
    excludedSubtreeContainerIds,
    expandedChildContainerIds,
    focusLocationIds,
  });

  const virtualOffsets = computeChildPortalOffsets({
    expandedChildContainerIds,
    portalsByChildContainer,
    containers,
    locations,
    visibleEdges,
    depth,
  });

  const uf = new UnionFind();
  for (const id of nodeIds) uf.find(id);
  for (const p of pairs) {
    if (p.distanceMode !== "non_euclidean" && p.isVertical) {
      uf.union(p.u, p.v);
    }
  }
  for (const vo of virtualOffsets) {
    if (Math.hypot(vo.dx, vo.dy) < 1e-6 && uf.find(vo.u) !== uf.find(vo.v)) {
      // Vertically coincident portals share a horizontal point
      uf.union(vo.u, vo.v);
    }
  }

  const dofByNode = new Map<string, string>();
  const nodeIdsByDof = new Map<string, string[]>();
  for (const id of nodeIds) {
    const dof = uf.find(id);
    dofByNode.set(id, dof);
    const list = nodeIdsByDof.get(dof) ?? [];
    list.push(id);
    nodeIdsByDof.set(dof, list);
  }

  const anchorResolutions: Record<string, AnchorResolution> = {};
  const anchorDiagnostics: EdgeConsistencyDiagnostic[] = [];
  const rawAnchorPins = new Map<string, { res: AnchorResolution; outerCompKey: string }>();

  // Resolve anchors for locations residing inside this scope (or inside collapsed children if at root/outer)
  const scopeSubtree = scopeContainerId
    ? getDescendantContainerIds(scopeContainerId, containers as LocationContainer[])
    : null;

  if (!skipAnchors && depth < MAX_RECURSIVE_DEPTH) {
    for (const loc of locations) {
      const mappedNodeId = mappedIdByLocationId.get(loc.id);
      if (!mappedNodeId) continue;
      if (!loc.anchor_location_id) continue;
      if (skippedAnchorLocationIds?.has(loc.id)) continue;

      const check = isValidSpatialAnchor(loc, loc.anchor_location_id, containers, locations);
      const target = locById.get(loc.anchor_location_id);
      if (!check.valid || !target) {
        anchorResolutions[loc.id] = {
          locationId: loc.id,
          anchorLocationId: loc.anchor_location_id,
          anchorLocationName: target?.name ?? loc.anchor_location_id,
          resolvedX: 0,
          resolvedY: 0,
          offsetMetersX: 0,
          offsetMetersY: 0,
          viaEdgeId: null,
          viaDirection: null,
          viaDistanceMeters: null,
          viaVertical: false,
          viaNonEuclidean: false,
          outerComponentId: null,
          valid: false,
          reason: check.reason || "Invalid spatial anchor.",
        };
        if (directLocationIds.has(loc.id)) {
          anchorDiagnostics.push({
            pairKey: `anchor:${loc.id}`,
            primaryEdgeId: `anchor:${loc.id}`,
            reciprocalEdgeId: null,
            fromLocationId: loc.id,
            toLocationId: loc.anchor_location_id,
            fromName: loc.name,
            toName: target?.name ?? loc.anchor_location_id,
            kind: "anchor_invalid",
            severity: "warning",
            currentMeters: 0,
            suggestedMeters: null,
            longitudinalErrorMeters: 0,
            lateralErrorMeters: 0,
            message: `${loc.name}: ${check.reason || "Invalid spatial anchor."}`,
            scopeContainerId,
          });
        }
        continue;
      }

      // If target is already inside this scope's subtree, it's internal to this scope (not an external anchor here)
      if (scopeSubtree && target.container_id && scopeSubtree.has(target.container_id)) {
        continue;
      }
      if (!scopeSubtree && loc.container_id == null) {
        continue;
      }
      // Only resolve anchors whose target lies outside scopeContainerId
      if (
        (target.container_id ?? null) === scopeContainerId &&
        mappedIdByLocationId.has(target.id)
      ) {
        continue;
      }

      const lcaId = findLowestCommonContainer(
        scopeContainerId ?? loc.container_id,
        target.container_id,
        contById
      );
      const nextExcluded = new Set(excludedSubtreeContainerIds);
      if (scopeContainerId) {
        for (const sid of getDescendantContainerIds(
          scopeContainerId,
          containers as LocationContainer[]
        )) {
          nextExcluded.add(sid);
        }
      } else if (loc.container_id) {
        for (const sid of getDescendantContainerIds(
          loc.container_id,
          containers as LocationContainer[]
        )) {
          nextExcluded.add(sid);
        }
      }

      const outerCtx = solveScopeLayoutInternal({
        scopeContainerId: lcaId,
        containers,
        locations,
        visibleEdges,
        excludedSubtreeContainerIds: nextExcluded,
        depth: depth + 1,
        skippedAnchorLocationIds,
      });

      const outerMappedTarget = outerCtx.mappedIdByLocationId.get(target.id);
      const outerTargetDof = outerMappedTarget
        ? outerCtx.dofByNode.get(outerMappedTarget)
        : undefined;
      const outerPt = outerTargetDof
        ? outerCtx.dofPositions.get(outerTargetDof)
        : undefined;
      const outerComp = outerTargetDof
        ? outerCtx.componentByDof.get(outerTargetDof) ?? null
        : null;

      if (!outerPt) {
        continue;
      }

      // Find direct edge(s) connecting target <-> loc
      const connecting = visibleEdges.filter(
        (e) =>
          (e.from_location_id === target.id && e.to_location_id === loc.id) ||
          (e.from_location_id === loc.id && e.to_location_id === target.id)
      );
      const nonPortalConnecting = connecting.filter(
        (e) => normalizeEdgeDistanceMode(e.distance_mode) !== "non_euclidean"
      );
      const hasOnlyPortal = connecting.length > 0 && nonPortalConnecting.length === 0;
      const chosenEdge =
        nonPortalConnecting.find((e) => e.from_location_id === target.id) ??
        nonPortalConnecting[0] ??
        connecting[0] ??
        null;

      let offsetX = 0;
      let offsetY = 0;
      let viaDir: CompassDirection | null = null;
      let viaDist: number | null = null;
      let viaVert = false;

      if (chosenEdge && !hasOnlyPortal) {
        viaDist = Math.max(1, Math.round(chosenEdge.distance_meters));
        viaVert = normalizeEdgeIsVertical(chosenEdge.is_vertical);
        if (!viaVert) {
          if (chosenEdge.from_location_id === target.id) {
            viaDir = getEffectiveCompass(chosenEdge);
          } else {
            viaDir = OPPOSITE_COMPASS[getEffectiveCompass(chosenEdge)];
          }
          const u = COMPASS_UNIT_VECTORS[viaDir];
          offsetX = viaDist * u.x;
          offsetY = viaDist * u.y;
        }
      }

      const resolvedX = outerPt.x + offsetX;
      const resolvedY = outerPt.y + offsetY;
      const res: AnchorResolution = {
        locationId: loc.id,
        anchorLocationId: target.id,
        anchorLocationName: target.name,
        resolvedX,
        resolvedY,
        offsetMetersX: Math.round(offsetX * 10) / 10,
        offsetMetersY: Math.round(offsetY * 10) / 10,
        viaEdgeId: chosenEdge?.id ?? null,
        viaDirection: viaDir,
        viaDistanceMeters: viaDist,
        viaVertical: viaVert,
        viaNonEuclidean: hasOnlyPortal,
        outerComponentId: outerComp,
        valid: true,
      };
      anchorResolutions[loc.id] = res;
      rawAnchorPins.set(loc.id, {
        res,
        outerCompKey: `${lcaId ?? "__root__"}:${outerComp ?? target.id}`,
      });
    }
  }

  // Pin anchors belonging to the dominant outer connected component
  const pinnedDofCoords = new Map<string, { x: number; y: number }>();
  const compCounts = new Map<string, number>();
  for (const item of rawAnchorPins.values()) {
    compCounts.set(item.outerCompKey, (compCounts.get(item.outerCompKey) ?? 0) + 1);
  }
  let primaryOuterCompKey: string | null = null;
  let bestCount = -1;
  for (const [k, cnt] of Array.from(compCounts.entries()).sort((a, b) =>
    a[0].localeCompare(b[0])
  )) {
    if (cnt > bestCount) {
      bestCount = cnt;
      primaryOuterCompKey = k;
    }
  }

  for (const [locId, item] of rawAnchorPins.entries()) {
    const mappedNodeId = mappedIdByLocationId.get(locId)!;
    const dof = dofByNode.get(mappedNodeId)!;
    if (primaryOuterCompKey && item.outerCompKey !== primaryOuterCompKey) {
      if (directLocationIds.has(locId)) {
        anchorDiagnostics.push({
          pairKey: `anchor_disc:${locId}`,
          primaryEdgeId: `anchor_disc:${locId}`,
          reciprocalEdgeId: null,
          fromLocationId: locId,
          toLocationId: item.res.anchorLocationId,
          fromName: locById.get(locId)?.name ?? locId,
          toName: item.res.anchorLocationName,
          kind: "anchor_disconnected",
          severity: "info",
          currentMeters: 0,
          suggestedMeters: null,
          longitudinalErrorMeters: 0,
          lateralErrorMeters: 0,
          message: `Anchor "${item.res.anchorLocationName}" is in a disconnected outer component from another anchor in this view; relative scale cannot be constrained between them.`,
          scopeContainerId,
        });
      }
      continue;
    }
    if (!pinnedDofCoords.has(dof)) {
      pinnedDofCoords.set(dof, {
        x: item.res.resolvedX,
        y: item.res.resolvedY,
      });
    }
  }

  const startLoc = locations.find((l) => l.is_starting_location);
  const startMapped = startLoc ? mappedIdByLocationId.get(startLoc.id) : undefined;
  const preferredOriginDof = startMapped ? dofByNode.get(startMapped) ?? null : null;

  const { dofPositions, componentByDof } = solvePriorityBasisPositions({
    nodeIds,
    pairs,
    virtualOffsets,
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
  });

  return {
    scopeContainerId,
    mappedIdByLocationId,
    ownerChildByLocId,
    portalsByChildContainer,
    expandedChildContainerIds,
    directLocationIds,
    nodeIds,
    pairs,
    virtualOffsets,
    uf,
    dofByNode,
    nodeIdsByDof,
    componentByDof,
    pinnedDofCoords,
    anchorResolutions,
    anchorDiagnostics,
    dofPositions,
  };
}

export function solveScopeLayoutInternal(params: {
  scopeContainerId: string | null;
  containers: readonly LocationContainer[];
  locations: readonly LocationNode[];
  visibleEdges: readonly LocationEdge[];
  excludedSubtreeContainerIds: Set<string>;
  depth: number;
  changedEdgeIds?: Set<string>;
  skipAnchors?: boolean;
  focusLocationIds?: Set<string>;
  explicitExpandedChildIds?: Set<string>;
  skippedAnchorLocationIds?: Set<string>;
}): ScopedSolverContext {
  const {
    scopeContainerId,
    containers,
    locations,
    visibleEdges,
    excludedSubtreeContainerIds,
    depth,
    changedEdgeIds,
    skipAnchors = false,
    focusLocationIds,
    explicitExpandedChildIds,
    skippedAnchorLocationIds,
  } = params;

  if (explicitExpandedChildIds !== undefined || depth >= MAX_RECURSIVE_DEPTH) {
    return solveSingleScopePass({
      scopeContainerId,
      containers,
      locations,
      visibleEdges,
      excludedSubtreeContainerIds,
      depth,
      changedEdgeIds,
      expandedChildContainerIds: explicitExpandedChildIds ?? new Set<string>(),
      focusLocationIds,
      skipAnchors,
      skippedAnchorLocationIds,
    });
  }

  const {
    childContainers,
    ownerChildByLocId,
    portalsByChildContainer,
  } = resolveChildContainerMap({
    scopeContainerId,
    locations,
    containers,
    visibleEdges,
    excludedSubtreeContainerIds,
    focusLocationIds,
  });

  const anchoredChildren = new Set<string>();
  for (const loc of locations) {
    if (!loc.anchor_location_id) continue;
    if (skippedAnchorLocationIds?.has(loc.id)) continue;
    const ownerChild = ownerChildByLocId.get(loc.id);
    if (!ownerChild) continue;
    if (isValidSpatialAnchor(loc, loc.anchor_location_id, containers, locations).valid) {
      anchoredChildren.add(ownerChild);
    }
  }

  const baseExpanded = new Set<string>();
  const ambiguousL1: string[] = [];

  for (const child of childContainers) {
    const portalCount = portalsByChildContainer.get(child.id)?.length ?? 0;
    if (portalCount < 2) continue;
    if (child.depth >= 2 || anchoredChildren.has(child.id)) {
      baseExpanded.add(child.id);
    } else {
      ambiguousL1.push(child.id);
    }
  }

  let effectiveExpanded = new Set(baseExpanded);
  let bestCtx = solveSingleScopePass({
    scopeContainerId,
    containers,
    locations,
    visibleEdges,
    excludedSubtreeContainerIds,
    depth,
    changedEdgeIds,
    expandedChildContainerIds: effectiveExpanded,
    focusLocationIds,
    skipAnchors,
    skippedAnchorLocationIds,
  });

  for (const childId of ambiguousL1) {
    const currentIssues = countChildBoundaryIssues(bestCtx, childId);
    if (currentIssues.errors === 0 && currentIssues.warnings === 0) {
      continue;
    }
    const trialExpanded = new Set(effectiveExpanded);
    trialExpanded.add(childId);
    const trialCtx = solveSingleScopePass({
      scopeContainerId,
      containers,
      locations,
      visibleEdges,
      excludedSubtreeContainerIds,
      depth,
      changedEdgeIds,
      expandedChildContainerIds: trialExpanded,
      focusLocationIds,
      skipAnchors,
      skippedAnchorLocationIds,
    });
    const nextIssues = countChildBoundaryIssues(trialCtx, childId);
    if (
      nextIssues.errors < currentIssues.errors ||
      (nextIssues.errors === currentIssues.errors &&
        nextIssues.warnings < currentIssues.warnings)
    ) {
      effectiveExpanded = trialExpanded;
      bestCtx = trialCtx;
    }
  }

  return bestCtx;
}
