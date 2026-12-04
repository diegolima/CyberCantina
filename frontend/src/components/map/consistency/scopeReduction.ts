import type {
  CompassDirection,
  EdgeDistanceMode,
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import {
  OPPOSITE_COMPASS,
  canonicalEdgePairKey,
  isEdgeRevealed,
  resolveRevealedEdgePairs,
} from "../topologyProjection";
import {
  COMPASS_UNIT_VECTORS,
  TIKHONOV_EPS,
  getEffectiveCompass,
  normalizeEdgeDistanceMode,
  normalizeEdgeIsVertical,
  type AnchorResolution,
  type ConsistencyAnalysisOptions,
  type EdgeConsistencyDiagnostic,
} from "./typesAndAnchors";

export interface ReducedPair {
  pairKey: string;
  u: string; // canonical mapped node ID (location ID or "cont:<id>")
  v: string;
  rawU: string; // original location ID for u-side
  rawV: string;
  primaryEdge: LocationEdge;
  reciprocalEdge: LocationEdge | null;
  distanceMeters: number;
  distanceMode: EdgeDistanceMode;
  isVertical: boolean;
  dirUV: CompassDirection;
  unitVectorUV: { x: number; y: number };
  minEdgeIndex: number;
  asymmetricReason: string | null;
}


/**
 * Solve symmetric positive definite linear system `A x = b` via dense Cholesky.
 * Mutates nothing; adds small Tikhonov diagonal epsilon for numerical safety.
 */
export function solveSpdCholesky(n: number, A: Float64Array, b: Float64Array): Float64Array | null {
  if (n === 0) return new Float64Array(0);
  const L = new Float64Array(n * n);
  for (let i = 0; i < n; i++) {
    for (let j = 0; j <= i; j++) {
      let sum = A[i * n + j];
      for (let k = 0; k < j; k++) {
        sum -= L[i * n + k] * L[j * n + k];
      }
      if (i === j) {
        const diag = sum + TIKHONOV_EPS;
        if (!(diag > 0) || !Number.isFinite(diag)) {
          return null;
        }
        L[i * n + j] = Math.sqrt(diag);
      } else {
        const denom = L[j * n + j];
        if (!(denom > 1e-12)) return null;
        L[i * n + j] = sum / denom;
      }
    }
  }
  const y = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    let sum = b[i];
    for (let k = 0; k < i; k++) {
      sum -= L[i * n + k] * y[k];
    }
    y[i] = sum / L[i * n + i];
  }
  const x = new Float64Array(n);
  for (let i = n - 1; i >= 0; i--) {
    let sum = y[i];
    for (let k = i + 1; k < n; k++) {
      sum -= L[k * n + i] * x[k];
    }
    x[i] = sum / L[i * n + i];
  }
  return x;
}

export class UnionFind {
  private parent = new Map<string, string>();
  find(id: string): string {
    if (!this.parent.has(id)) {
      this.parent.set(id, id);
      return id;
    }
    let curr = id;
    while (this.parent.get(curr) !== curr) {
      curr = this.parent.get(curr)!;
    }
    let step = id;
    while (step !== curr) {
      const nxt = this.parent.get(step)!;
      this.parent.set(step, curr);
      step = nxt;
    }
    return curr;
  }
  union(a: string, b: string): void {
    const ra = this.find(a);
    const rb = this.find(b);
    if (ra !== rb) {
      if (ra < rb) this.parent.set(rb, ra);
      else this.parent.set(ra, rb);
    }
  }
}

export function getVisibleEdges(
  edges: readonly LocationEdge[],
  options?: ConsistencyAnalysisOptions
): LocationEdge[] {
  if (options?.mode === "campaign" && !options?.unlockLore) {
    const revealedIds = new Set((options.revealedEdgeIds ?? []).filter(Boolean));
    const revealedPairs = resolveRevealedEdgePairs(edges, options.revealedEdgeIds ?? []);
    return edges.filter(
      (e) =>
        !e.is_secret ||
        isEdgeRevealed(e, revealedIds, revealedPairs)
    );
  }
  return [...edges];
}

/**
 * Identify anchored locations whose anchor link is currently hidden (an unrevealed secret edge
 * with no visible connecting edge). Those anchors must not be treated as 0m reference-only pins.
 */
export function getSecretHiddenAnchorLocationIds(
  locations: readonly LocationNode[],
  allEdges: readonly LocationEdge[],
  visibleEdges: readonly LocationEdge[],
  options?: ConsistencyAnalysisOptions
): Set<string> {
  const skipped = new Set<string>();
  if (options?.mode !== "campaign" || options?.unlockLore) {
    return skipped;
  }
  const visibleEdgeIds = new Set(visibleEdges.map((e) => e.id));
  for (const loc of locations) {
    const anchorId = loc.anchor_location_id;
    if (!anchorId) continue;
    let hasVisibleConnecting = false;
    let hasHiddenSecretConnecting = false;
    for (const e of allEdges) {
      const connects =
        (e.from_location_id === loc.id && e.to_location_id === anchorId) ||
        (e.from_location_id === anchorId && e.to_location_id === loc.id);
      if (!connects) continue;
      if (visibleEdgeIds.has(e.id)) {
        hasVisibleConnecting = true;
        break;
      }
      if (e.is_secret) {
        hasHiddenSecretConnecting = true;
      }
    }
    if (hasHiddenSecretConnecting && !hasVisibleConnecting) {
      skipped.add(loc.id);
    }
  }
  return skipped;
}

export interface VirtualPortalOffset {
  u: string;
  v: string;
  dx: number;
  dy: number;
}

export interface ScopedSolverContext {
  scopeContainerId: string | null;
  mappedIdByLocationId: Map<string, string>;
  ownerChildByLocId: Map<string, string | null>;
  portalsByChildContainer: Map<string, string[]>;
  expandedChildContainerIds: Set<string>;
  directLocationIds: Set<string>;
  nodeIds: string[];
  pairs: ReducedPair[];
  virtualOffsets: VirtualPortalOffset[];
  uf: UnionFind;
  dofByNode: Map<string, string>;
  nodeIdsByDof: Map<string, string[]>;
  componentByDof: Map<string, string>;
  pinnedDofCoords: Map<string, { x: number; y: number }>;
  anchorResolutions: Record<string, AnchorResolution>;
  anchorDiagnostics: EdgeConsistencyDiagnostic[];
  dofPositions: Map<string, { x: number; y: number }>;
}

export function resolveChildContainerMap(params: {
  scopeContainerId: string | null;
  locations: readonly LocationNode[];
  containers: readonly LocationContainer[];
  visibleEdges: readonly LocationEdge[];
  excludedSubtreeContainerIds: Set<string>;
  focusLocationIds?: Set<string>;
}): {
  contById: Map<string, LocationContainer>;
  childContainers: LocationContainer[];
  ownerChildByLocId: Map<string, string | null>;
  portalsByChildContainer: Map<string, string[]>;
} {
  const {
    scopeContainerId,
    locations,
    containers,
    visibleEdges,
    excludedSubtreeContainerIds,
    focusLocationIds,
  } = params;
  const contById = new Map(containers.map((c) => [c.id, c]));
  const childContainers = containers.filter(
    (c) =>
      (c.parent_container_id ?? null) === scopeContainerId &&
      !excludedSubtreeContainerIds.has(c.id)
  );
  const childIds = new Set(childContainers.map((c) => c.id));

  const resolveChildUnderScope = (contId: string | null | undefined): string | null => {
    let curr = contId ?? null;
    const seen = new Set<string>();
    while (curr && contById.has(curr) && !seen.has(curr)) {
      seen.add(curr);
      if (curr === scopeContainerId) return null;
      if (childIds.has(curr)) return curr;
      curr = contById.get(curr)!.parent_container_id ?? null;
    }
    return null;
  };

  const ownerChildByLocId = new Map<string, string | null>();
  for (const loc of locations) {
    const locCont =
      loc.container_id && contById.has(loc.container_id) ? loc.container_id : null;
    if (locCont && excludedSubtreeContainerIds.has(locCont)) {
      continue;
    }
    if (locCont === scopeContainerId) {
      ownerChildByLocId.set(loc.id, null);
    } else {
      const childCid = resolveChildUnderScope(locCont);
      if (childCid) {
        ownerChildByLocId.set(loc.id, childCid);
      }
    }
  }

  const portalSetsByChild = new Map<string, Set<string>>();
  for (const c of childContainers) {
    portalSetsByChild.set(c.id, new Set<string>());
  }

  for (const edge of visibleEdges) {
    if (normalizeEdgeDistanceMode(edge.distance_mode) === "non_euclidean") {
      continue;
    }
    const cFrom = ownerChildByLocId.get(edge.from_location_id);
    const cTo = ownerChildByLocId.get(edge.to_location_id);
    if (cFrom === undefined || cTo === undefined || cFrom === cTo) continue;
    if (cFrom !== null) portalSetsByChild.get(cFrom)?.add(edge.from_location_id);
    if (cTo !== null) portalSetsByChild.get(cTo)?.add(edge.to_location_id);
  }

  if (focusLocationIds) {
    for (const locId of focusLocationIds) {
      const ownerChild = ownerChildByLocId.get(locId);
      if (ownerChild) {
        portalSetsByChild.get(ownerChild)?.add(locId);
      }
    }
  }

  const portalsByChildContainer = new Map<string, string[]>();
  for (const [cid, set] of portalSetsByChild.entries()) {
    portalsByChildContainer.set(
      cid,
      Array.from(set).sort((a, b) => a.localeCompare(b))
    );
  }

  return {
    contById,
    childContainers,
    ownerChildByLocId,
    portalsByChildContainer,
  };
}

export function buildReducedPairsForScope(params: {
  scopeContainerId: string | null;
  locations: readonly LocationNode[];
  containers: readonly LocationContainer[];
  visibleEdges: readonly LocationEdge[];
  excludedSubtreeContainerIds: Set<string>;
  expandedChildContainerIds?: Set<string>;
  focusLocationIds?: Set<string>;
}): {
  mappedIdByLocationId: Map<string, string>;
  ownerChildByLocId: Map<string, string | null>;
  portalsByChildContainer: Map<string, string[]>;
  directLocationIds: Set<string>;
  nodeIds: string[];
  pairs: ReducedPair[];
} {
  const {
    scopeContainerId,
    locations,
    containers,
    visibleEdges,
    excludedSubtreeContainerIds,
    expandedChildContainerIds,
    focusLocationIds,
  } = params;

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

  const portalSetByChild = new Map<string, Set<string>>();
  for (const [cid, arr] of portalsByChildContainer.entries()) {
    portalSetByChild.set(cid, new Set(arr));
  }

  const mappedIdByLocationId = new Map<string, string>();
  const directLocationIds = new Set<string>();
  const nodeIdSet = new Set<string>();

  for (const child of childContainers) {
    if (!expandedChildContainerIds?.has(child.id)) {
      nodeIdSet.add(`cont:${child.id}`);
    }
  }

  for (const loc of locations) {
    const ownerChild = ownerChildByLocId.get(loc.id);
    if (ownerChild === undefined) continue;
    if (ownerChild === null) {
      mappedIdByLocationId.set(loc.id, loc.id);
      directLocationIds.add(loc.id);
      nodeIdSet.add(loc.id);
    } else {
      const isExpandedChild = expandedChildContainerIds?.has(ownerChild) ?? false;
      const isPortal = portalSetByChild.get(ownerChild)?.has(loc.id) ?? false;
      if (isExpandedChild && isPortal) {
        mappedIdByLocationId.set(loc.id, loc.id);
        nodeIdSet.add(loc.id);
      } else {
        const mapped = `cont:${ownerChild}`;
        mappedIdByLocationId.set(loc.id, mapped);
        nodeIdSet.add(mapped);
      }
    }
  }

  // Group edges by unordered mapped endpoint pair (never leaking internal same-child edges)
  const edgeIndexById = new Map<string, number>();
  visibleEdges.forEach((e, idx) => edgeIndexById.set(e.id, idx));

  const pairGroups = new Map<string, LocationEdge[]>();
  for (const edge of visibleEdges) {
    const cFrom = ownerChildByLocId.get(edge.from_location_id);
    const cTo = ownerChildByLocId.get(edge.to_location_id);
    if (cFrom === undefined || cTo === undefined) continue;
    if (cFrom !== null && cFrom === cTo) continue;
    const mFrom = mappedIdByLocationId.get(edge.from_location_id);
    const mTo = mappedIdByLocationId.get(edge.to_location_id);
    if (!mFrom || !mTo || mFrom === mTo) continue;
    const pk = canonicalEdgePairKey(mFrom, mTo);
    const list = pairGroups.get(pk) ?? [];
    list.push(edge);
    pairGroups.set(pk, list);
  }

  const pairs: ReducedPair[] = [];
  for (const pk of Array.from(pairGroups.keys()).sort((a, b) => a.localeCompare(b))) {
    const group = pairGroups.get(pk)!;
    // Sub-group by exact raw location pair inside collapsed containers if multiple links bridge two containers
    const rawSubGroups = new Map<string, LocationEdge[]>();
    for (const e of group) {
      const rpk = canonicalEdgePairKey(e.from_location_id, e.to_location_id);
      const list = rawSubGroups.get(rpk) ?? [];
      list.push(e);
      rawSubGroups.set(rpk, list);
    }

    for (const rpk of Array.from(rawSubGroups.keys()).sort((a, b) => a.localeCompare(b))) {
      const rGroup = rawSubGroups.get(rpk)!;
      const mA = mappedIdByLocationId.get(rGroup[0].from_location_id)!;
      const mB = mappedIdByLocationId.get(rGroup[0].to_location_id)!;
      const [u, v] = mA <= mB ? [mA, mB] : [mB, mA];
      const fwd = rGroup.find(
        (e) => mappedIdByLocationId.get(e.from_location_id) === u
      );
      const rev = rGroup.find(
        (e) => mappedIdByLocationId.get(e.from_location_id) === v
      );
      const primary = fwd ?? rev ?? rGroup[0];
      const reciprocal = fwd && rev ? rev : null;

      let asymmetricReason: string | null = null;
      if (fwd && rev) {
        const diffs: string[] = [];
        if (Math.round(fwd.distance_meters) !== Math.round(rev.distance_meters)) {
          diffs.push(
            `distance (${Math.round(fwd.distance_meters)}m vs ${Math.round(rev.distance_meters)}m)`
          );
        }
        const fMode = normalizeEdgeDistanceMode(fwd.distance_mode);
        const rMode = normalizeEdgeDistanceMode(rev.distance_mode);
        if (fMode !== rMode) {
          diffs.push(`distance rule (${fMode} vs ${rMode})`);
        }
        const fVert = normalizeEdgeIsVertical(fwd.is_vertical);
        const rVert = normalizeEdgeIsVertical(rev.is_vertical);
        if (fVert !== rVert) {
          diffs.push("vertical flag");
        }
        const fDir = getEffectiveCompass(fwd);
        const rDir = getEffectiveCompass(rev);
        if (OPPOSITE_COMPASS[fDir] !== rDir) {
          diffs.push(`compass (${fDir} vs ${rDir}, expected ${OPPOSITE_COMPASS[fDir]})`);
        }
        if (diffs.length > 0) {
          asymmetricReason = `Bidirectional pair disagrees on ${diffs.join(", ")}.`;
        }
      }

      const fMode = fwd ? normalizeEdgeDistanceMode(fwd.distance_mode) : "flexible";
      const rMode = rev ? normalizeEdgeDistanceMode(rev.distance_mode) : "flexible";
      const distanceMode: EdgeDistanceMode =
        fMode === "non_euclidean" || rMode === "non_euclidean"
          ? "non_euclidean"
          : fMode === "locked" || rMode === "locked"
          ? "locked"
          : "flexible";
      const isVertical = Boolean(
        (fwd && normalizeEdgeIsVertical(fwd.is_vertical)) ||
          (rev && normalizeEdgeIsVertical(rev.is_vertical))
      );

      let dirUV: CompassDirection;
      if (fwd) {
        dirUV = getEffectiveCompass(fwd);
      } else {
        dirUV = OPPOSITE_COMPASS[getEffectiveCompass(rev!)];
      }

      const distanceMeters = Math.max(
        1,
        Math.round(
          fwd
            ? fwd.distance_meters
            : rev!.distance_meters
        )
      );

      const minEdgeIndex = rGroup.reduce(
        (best, e) => Math.min(best, edgeIndexById.get(e.id) ?? Number.MAX_SAFE_INTEGER),
        Number.MAX_SAFE_INTEGER
      );

      pairs.push({
        pairKey: rpk,
        u,
        v,
        rawU: fwd ? fwd.from_location_id : rev!.to_location_id,
        rawV: fwd ? fwd.to_location_id : rev!.from_location_id,
        primaryEdge: primary,
        reciprocalEdge: reciprocal,
        distanceMeters,
        distanceMode,
        isVertical,
        dirUV,
        unitVectorUV: COMPASS_UNIT_VECTORS[dirUV],
        minEdgeIndex,
        asymmetricReason,
      });
    }
  }

  return {
    mappedIdByLocationId,
    ownerChildByLocId,
    portalsByChildContainer,
    directLocationIds,
    nodeIds: Array.from(nodeIdSet).sort((a, b) => a.localeCompare(b)),
    pairs,
  };
}
