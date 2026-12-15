import type {
  CampaignStateBundle,
  LocationContainer,
  NeighborLocationView,
} from "../types";
import {
  extractActivePlayerPartyAccessContext,
  resolvePlayerMapEdgeAccess,
} from "./spatialAccessHelpers";

export interface BlockedKnockTarget {
  locationId: string;
  locationName: string;
  containerBreadcrumb: string | null;
  directionLabel: string | null;
}

export type KnockTargetMatchResult =
  | { kind: "exact"; target: BlockedKnockTarget; remainingMessage: string }
  | { kind: "empty" }
  | { kind: "ambiguous" }
  | { kind: "none"; query: string };

function formatBreadcrumb(
  containerId: string | null | undefined,
  containersById: ReadonlyMap<string, LocationContainer>
): string | null {
  if (!containerId) return null;
  const names: string[] = [];
  const seen = new Set<string>();
  let curr: string | null | undefined = containerId;
  while (curr && containersById.has(curr) && !seen.has(curr)) {
    seen.add(curr);
    const cont: LocationContainer = containersById.get(curr)!;
    names.push(cont.name);
    curr = cont.parent_container_id ?? null;
  }
  return names.length > 0 ? names.reverse().join(" › ") : null;
}

export function isNeighborVisibleAndBlocked(
  nb: NeighborLocationView,
  bundle: CampaignStateBundle,
  accessCtx?: ReturnType<typeof extractActivePlayerPartyAccessContext>
): boolean {
  const revealedSet = new Set(bundle.current_world_snapshot?.revealed_edge_ids ?? []);
  if (nb.is_secret && !revealedSet.has(nb.edge_id)) {
    return false;
  }
  const activeLocId = bundle.active_location?.id;
  if (!activeLocId) return false;
  const ctx =
    accessCtx ??
    extractActivePlayerPartyAccessContext({
      edgeBlockOverrides: bundle.current_world_snapshot?.edge_block_overrides,
      parties: bundle.current_world_snapshot?.parties,
      characterStates: bundle.character_states,
      personaTurnState: bundle.current_persona_turn_state,
      personaSnapshot: bundle.campaign?.persona_snapshot,
      activeLocationId: activeLocId,
    });
  const access = resolvePlayerMapEdgeAccess({
    fromLocationId: activeLocId,
    toLocationId: nb.destination.id,
    baseIsBlocked: Boolean(nb.is_blocked),
    edgeBlockOverrides: ctx.edgeBlockOverrides,
    playerItems: ctx.playerItems,
    playerBypassLinks: ctx.playerBypassBlockedLinks,
    activePartyEscortItems: ctx.activePartyEscortItems,
    activePartyEscortBypassLinks: ctx.activePartyEscortBypassLinks,
  });
  return access.status === "blocked";
}

export function collectBlockedKnockTargets(
  bundle: CampaignStateBundle | null | undefined
): BlockedKnockTarget[] {
  const activeLocId = bundle?.active_location?.id;
  if (!bundle || !activeLocId || !bundle.neighbor_locations?.length) {
    return [];
  }
  const accessCtx = extractActivePlayerPartyAccessContext({
    edgeBlockOverrides: bundle.current_world_snapshot?.edge_block_overrides,
    parties: bundle.current_world_snapshot?.parties,
    characterStates: bundle.character_states,
    personaTurnState: bundle.current_persona_turn_state,
    personaSnapshot: bundle.campaign?.persona_snapshot,
    activeLocationId: activeLocId,
  });
  const containersById = new Map<string, LocationContainer>();
  for (const c of bundle.containers ?? []) {
    containersById.set(c.id, c);
  }
  const seen = new Set<string>();
  const targets: BlockedKnockTarget[] = [];
  for (const nb of bundle.neighbor_locations) {
    if (seen.has(nb.destination.id)) continue;
    if (!isNeighborVisibleAndBlocked(nb, bundle, accessCtx)) continue;
    seen.add(nb.destination.id);
    targets.push({
      locationId: nb.destination.id,
      locationName: nb.destination.name,
      containerBreadcrumb: formatBreadcrumb(nb.destination.container_id, containersById),
      directionLabel: nb.direction_label || null,
    });
  }
  targets.sort((a, b) => a.locationName.localeCompare(b.locationName));
  return targets;
}

export function collectAdjacentThresholdCharacterIds(
  bundle: CampaignStateBundle | null | undefined,
  blockedTargets?: readonly BlockedKnockTarget[]
): Set<string> {
  const ids = new Set<string>();
  const activeLocId = bundle?.active_location?.id;
  if (!bundle || !activeLocId) return ids;

  const targets = blockedTargets ?? collectBlockedKnockTargets(bundle);
  const blockedLocIds = new Set(targets.map((t) => t.locationId));

  const charStates = bundle.character_states ?? {};
  for (const [cid, st] of Object.entries(charStates)) {
    if (st.current_location_id && blockedLocIds.has(st.current_location_id)) {
      ids.add(cid);
    }
    const plan = st.movement_plan;
    if (
      plan?.status === "waiting_at_threshold" &&
      plan.blocked_target_location_id === activeLocId
    ) {
      ids.add(cid);
    }
  }

  for (const party of bundle.current_world_snapshot?.parties ?? []) {
    const plan = party.movement_plan;
    if (
      plan?.status === "waiting_at_threshold" &&
      plan.blocked_target_location_id === activeLocId
    ) {
      for (const memberId of party.member_ids) {
        if (memberId !== "user") {
          ids.add(memberId);
        }
      }
    }
  }
  return ids;
}

export function buildKnockDestinationChoices(
  targets: readonly BlockedKnockTarget[],
  query: string
) {
  const clean = query.trim().toLowerCase();
  const filtered = targets.filter((t) => {
    if (!clean) return true;
    return (
      t.locationName.toLowerCase().includes(clean) ||
      Boolean(t.containerBreadcrumb?.toLowerCase().includes(clean)) ||
      Boolean(t.directionLabel?.toLowerCase().includes(clean))
    );
  });
  filtered.sort((a, b) => {
    if (!clean) return a.locationName.localeCompare(b.locationName);
    const aPre = a.locationName.toLowerCase().startsWith(clean) ? 0 : 1;
    const bPre = b.locationName.toLowerCase().startsWith(clean) ? 0 : 1;
    if (aPre !== bPre) return aPre - bPre;
    return a.locationName.localeCompare(b.locationName);
  });
  return filtered.map((target) => ({
    key: `knock:${target.locationId}`,
    stage: "location" as const,
    commandId: "knock" as const,
    subcommandId: null,
    locationId: target.locationId,
    breadcrumb: target.containerBreadcrumb,
    etaLabel: target.directionLabel || "Locked",
    label: target.locationName,
    syntax: target.directionLabel || "Locked",
    description: target.containerBreadcrumb
      ? `${target.containerBreadcrumb} · Knock on locked door`
      : "Knock on locked door",
    iconKey: "door_closed" as const,
    accent: "amber" as const,
    matchedAlias: null,
    available: true,
    unavailableReason: null,
  }));
}

export function resolveKnockTargetFromQuery(
  rawArg: string,
  targets: readonly BlockedKnockTarget[]
): KnockTargetMatchResult {
  const trimmed = rawArg.trim();
  if (!trimmed) {
    if (targets.length === 1) {
      return { kind: "exact", target: targets[0], remainingMessage: "" };
    }
    return { kind: "empty" };
  }
  const lower = trimmed.toLowerCase();
  const exactFull = targets.filter((t) => t.locationName.toLowerCase() === lower);
  if (exactFull.length === 1) {
    return { kind: "exact", target: exactFull[0], remainingMessage: "" };
  }

  // Match longest `<locationName> <message>` prefix (e.g. `/knock Vault 2 Open up`).
  const byLen = [...targets].sort(
    (a, b) => b.locationName.length - a.locationName.length
  );
  for (const target of byLen) {
    const nameLower = target.locationName.toLowerCase();
    if (lower.startsWith(nameLower)) {
      const rest = trimmed.slice(target.locationName.length);
      if (!rest || /^[\s,:;"'“”\-—!]/.test(rest)) {
        return {
          kind: "exact",
          target,
          remainingMessage: rest.replace(/^[\s,:;\-—]+/, "").trim(),
        };
      }
    }
  }

  const partialMatches = targets.filter((t) =>
    t.locationName.toLowerCase().includes(lower)
  );
  if (partialMatches.length === 1) {
    return { kind: "exact", target: partialMatches[0], remainingMessage: "" };
  }
  if (partialMatches.length > 1) {
    return { kind: "ambiguous" };
  }
  return { kind: "none", query: trimmed };
}

export function validateKnockDestinationSelection(
  query: string,
  targetLocationId: string | null | undefined,
  targets: readonly BlockedKnockTarget[] | undefined
): string | null {
  if (!targets) {
    return null;
  }
  if (targets.length === 0) {
    return "No locked adjacent doors nearby";
  }
  if (targetLocationId) {
    if (!targets.some((t) => t.locationId === targetLocationId)) {
      return "That door is no longer locked or adjacent.";
    }
    return null;
  }
  const resolved = resolveKnockTargetFromQuery(query, targets);
  if (resolved.kind === "empty") return "Choose a locked adjacent door.";
  if (resolved.kind === "ambiguous") {
    return "Multiple locked doors share that name — pick one from the list.";
  }
  if (resolved.kind === "none") {
    return `No locked adjacent door matches "${resolved.query}".`;
  }
  return null;
}
