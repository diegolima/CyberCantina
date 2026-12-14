import type { LocationContainer, LocationNode } from "../types";

export interface LocationOptionGroup {
  containerId: string;
  label: string;
  locations: LocationNode[];
}

export interface LocationSelectGroups {
  hasContainers: boolean;
  groups: LocationOptionGroup[];
  topLevelLocations: LocationNode[];
}

/** Resolve root-to-leaf breadcrumb label for a container with cycle protection. */
export function formatContainerBreadcrumbLabel(
  containerId: string,
  containerById: ReadonlyMap<string, LocationContainer>
): string {
  const parts: string[] = [];
  const visited = new Set<string>();
  let currId: string | null | undefined = containerId;
  while (currId && !visited.has(currId)) {
    visited.add(currId);
    const cont = containerById.get(currId);
    if (!cont) break;
    parts.unshift(cont.name);
    currId = cont.parent_container_id;
  }
  return parts.join(" › ");
}

/** Group locations by their immediate container (with ancestor breadcrumbs) plus uncontained top-level locations. */
export function buildGroupedLocationOptions(
  locations: readonly LocationNode[],
  containers?: readonly LocationContainer[]
): LocationSelectGroups {
  if (!containers || containers.length === 0 || locations.length === 0) {
    return {
      hasContainers: false,
      groups: [],
      topLevelLocations: [...locations],
    };
  }

  const containerById = new Map<string, LocationContainer>();
  for (const cont of containers) {
    containerById.set(cont.id, cont);
  }

  const byContainerId = new Map<string, LocationNode[]>();
  const topLevelLocations: LocationNode[] = [];

  for (const loc of locations) {
    const cid = loc.container_id ?? null;
    if (cid && containerById.has(cid)) {
      const bucket = byContainerId.get(cid);
      if (bucket) bucket.push(loc);
      else byContainerId.set(cid, [loc]);
    } else {
      topLevelLocations.push(loc);
    }
  }

  if (byContainerId.size === 0) {
    return {
      hasContainers: false,
      groups: [],
      topLevelLocations: [...locations],
    };
  }

  const groups: LocationOptionGroup[] = [];
  for (const cont of containers) {
    const contLocs = byContainerId.get(cont.id);
    if (!contLocs || contLocs.length === 0) continue;
    groups.push({
      containerId: cont.id,
      label: formatContainerBreadcrumbLabel(cont.id, containerById) || cont.name,
      locations: contLocs,
    });
  }

  return {
    hasContainers: groups.length > 0,
    groups,
    topLevelLocations,
  };
}
