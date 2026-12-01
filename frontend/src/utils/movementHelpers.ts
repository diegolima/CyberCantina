import {
  USER_PARTY_MEMBER_ID,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type LocationEdge,
  type LocationNode,
  type MovementEvent,
  type MovementPlan,
  type PartyRecord,
  type PostTurnStateDelta,
} from "../types";

const WALKING_METERS_PER_MINUTE = 70;
const MIN_EFFECTIVE_LEG_MINUTES = 0.01;

function canonicalPairKey(a: string, b: string): string {
  return a <= b ? `${a}|${b}` : `${b}|${a}`;
}

export function buildRevealedEdgeSetAndPairs(
  edges: LocationEdge[],
  revealedEdgeIds?: string[]
): { revealedIds: Set<string>; revealedPairs: Set<string> } {
  const revealedIds = new Set(revealedEdgeIds ?? []);
  const revealedPairs = new Set<string>();
  for (const e of edges) {
    if (revealedIds.has(e.id)) {
      revealedPairs.add(canonicalPairKey(e.from_location_id, e.to_location_id));
    }
  }
  return { revealedIds, revealedPairs };
}

export function isMovementEdgeRevealed(
  edge: LocationEdge,
  revealedIds: Set<string>,
  revealedPairs: Set<string>
): boolean {
  return (
    !edge.is_secret ||
    revealedIds.has(edge.id) ||
    revealedPairs.has(canonicalPairKey(edge.from_location_id, edge.to_location_id))
  );
}

/**
 * Compute locations reachable from the world's starting location along non-secret or
 * revealed edges, unioned with visited locations and the unit's current location.
 */
export function computeNonSecretReachableLocationIds(
  locations: LocationNode[],
  edges: LocationEdge[],
  opts: {
    startLocationId?: string | null;
    revealedEdgeIds?: string[];
    visitedLocationIds?: string[];
    currentLocationId?: string | null;
  }
): Set<string> {
  const validIds = new Set(locations.map((l) => l.id));
  const { revealedIds, revealedPairs } = buildRevealedEdgeSetAndPairs(
    edges,
    opts.revealedEdgeIds
  );

  const adj = new Map<string, string[]>();
  for (const edge of edges) {
    const u = edge.from_location_id;
    const v = edge.to_location_id;
    if (!validIds.has(u) || !validIds.has(v)) continue;
    if (!isMovementEdgeRevealed(edge, revealedIds, revealedPairs)) continue;
    const list = adj.get(u);
    if (list) list.push(v);
    else adj.set(u, [v]);
  }

  const reachable = new Set<string>();
  const startId =
    opts.startLocationId && validIds.has(opts.startLocationId)
      ? opts.startLocationId
      : locations.find((l) => l.is_starting_location)?.id ?? locations[0]?.id;
  if (startId && validIds.has(startId)) {
    reachable.add(startId);
    const queue: string[] = [startId];
    for (let head = 0; head < queue.length; head++) {
      const cur = queue[head];
      for (const nxt of adj.get(cur) ?? []) {
        if (!reachable.has(nxt)) {
          reachable.add(nxt);
          queue.push(nxt);
        }
      }
    }
  }

  for (const vLoc of opts.visitedLocationIds ?? []) {
    if (validIds.has(vLoc)) reachable.add(vLoc);
  }
  if (opts.currentLocationId && validIds.has(opts.currentLocationId)) {
    reachable.add(opts.currentLocationId);
  }
  return reachable;
}

/** Return true when a character belongs to an in-transit NPC party or holds an in-transit solo plan. */
export function isCharacterInTransit(
  characterId: string,
  parties: PartyRecord[],
  characterStates: Record<string, CharacterStateSnapshot>
): boolean {
  for (const p of parties) {
    if (p.member_ids.includes(characterId)) {
      return Boolean(
        p.member_ids.every((m) => m !== USER_PARTY_MEMBER_ID) &&
          p.movement_plan?.in_transit
      );
    }
  }
  return Boolean(characterStates[characterId]?.movement_plan?.in_transit);
}

/** Return the active MovementPlan governing a character (party plan if NPC-party-bound, else solo plan). */
export function getCharacterEffectiveMovementPlan(
  characterId: string,
  parties: PartyRecord[],
  characterStates: Record<string, CharacterStateSnapshot>
): MovementPlan | null {
  for (const p of parties) {
    if (p.member_ids.includes(characterId)) {
      if (p.member_ids.includes(USER_PARTY_MEMBER_ID)) {
        return characterStates[characterId]?.movement_plan ?? null;
      }
      return p.movement_plan ?? null;
    }
  }
  return characterStates[characterId]?.movement_plan ?? null;
}

export function formatTransitStatusLabel(
  plan: MovementPlan | null | undefined,
  locNameById: Record<string, string>,
  allowedLocationIds?: Set<string>
): string {
  if (!plan) return "";
  if (plan.in_transit) {
    const nextWp = plan.waypoints.length >= 2 ? plan.waypoints[1] : null;
    if (nextWp && (!allowedLocationIds || allowedLocationIds.has(nextWp))) {
      return `In transit → ${locNameById[nextWp] || nextWp}`;
    }
    return "In transit";
  }
  switch (plan.status) {
    case "moving": {
      const targetId =
        plan.target_location_ids[plan.target_index] ?? plan.target_location_ids[0];
      if (targetId && (!allowedLocationIds || allowedLocationIds.has(targetId))) {
        return `Heading to ${locNameById[targetId] || targetId}`;
      }
      return "Moving";
    }
    case "dwelling":
      return `Waiting (${Math.max(1, Math.ceil(plan.dwell_remaining_minutes))}m)`;
    case "paused_on_scene":
      return "Paused (on scene)";
    case "paused_in_player_party":
      return "Paused (in your party)";
    case "arrived":
      return "Arrived";
    case "blocked":
      if (
        allowedLocationIds &&
        plan.target_location_ids.some((tid) => !allowedLocationIds.has(tid))
      ) {
        return "Blocked";
      }
      return plan.status_reason ? `Blocked: ${plan.status_reason}` : "Blocked";
    default:
      return plan.status;
  }
}

function overrideMatchesDirectedEdge(
  fromId: string,
  toId: string,
  overrides: MovementPlan["known_secret_links"]
): boolean {
  return overrides.some(
    (ov) =>
      (ov.from_location_id === fromId && ov.to_location_id === toId) ||
      (ov.bidirectional && ov.from_location_id === toId && ov.to_location_id === fromId)
  );
}

export function computeLegProgressRatio(
  plan: MovementPlan,
  edges: LocationEdge[]
): number {
  if (!plan.in_transit || plan.waypoints.length < 2) return 0;
  const u = plan.waypoints[0];
  const v = plan.waypoints[1];
  const matching = edges.filter((e) => {
    if (e.from_location_id !== u || e.to_location_id !== v) return false;
    if (e.is_blocked && !overrideMatchesDirectedEdge(u, v, plan.bypass_blocked_links)) {
      return false;
    }
    if (e.is_secret && !overrideMatchesDirectedEdge(u, v, plan.known_secret_links)) {
      return false;
    }
    return true;
  });
  if (matching.length === 0) return 0.5;
  // Deterministic fastest eligible speed estimate matching backend
  let bestDur = Infinity;
  for (const e of matching) {
    const speed = Math.max(0.1, e.speed_modifier || 1.0);
    const unitSpeed = Math.max(0.25, Math.min(10.0, plan.unit_speed_modifier || 1.0));
    const dur = Math.max(
      MIN_EFFECTIVE_LEG_MINUTES,
      Math.max(1, e.distance_meters) / (WALKING_METERS_PER_MINUTE * speed * unitSpeed)
    );
    if (dur < bestDur) bestDur = dur;
  }
  if (!Number.isFinite(bestDur) || bestDur <= 0) return 0.5;
  const legElapsed = Number.isFinite(plan.leg_elapsed_minutes)
    ? plan.leg_elapsed_minutes
    : 0;
  return Math.max(0, Math.min(1, legElapsed / bestDur));
}

export interface UnitMovementOverlayData {
  unitKind: "party" | "solo";
  unitId: string;
  unitLabel: string;
  plan: MovementPlan;
  inTransitEdge: { fromId: string; toId: string; ratio: number } | null;
  waypointPairs: Array<{ fromId: string; toId: string }>;
}

/** Build GM-only map overlay descriptors for active NPC parties and solo NPCs. */
export function buildUnitMovementOverlays(
  parties: PartyRecord[],
  characterStates: Record<string, CharacterStateSnapshot>,
  characterRecords: Record<string, CharacterRecord>,
  edges: LocationEdge[]
): UnitMovementOverlayData[] {
  const overlays: UnitMovementOverlayData[] = [];
  const partyMemberIds = new Set<string>();

  for (const p of parties) {
    for (const mid of p.member_ids) partyMemberIds.add(mid);
    if (p.member_ids.includes(USER_PARTY_MEMBER_ID) || !p.movement_plan) continue;
    const plan = p.movement_plan;
    const pairs: Array<{ fromId: string; toId: string }> = [];
    for (let i = 0; i < plan.waypoints.length - 1; i++) {
      pairs.push({ fromId: plan.waypoints[i], toId: plan.waypoints[i + 1] });
    }
    const inTransitEdge =
      plan.in_transit && plan.waypoints.length >= 2
        ? {
            fromId: plan.waypoints[0],
            toId: plan.waypoints[1],
            ratio: computeLegProgressRatio(plan, edges),
          }
        : null;
    overlays.push({
      unitKind: "party",
      unitId: p.id,
      unitLabel: p.name || "NPC Party",
      plan,
      inTransitEdge,
      waypointPairs: pairs,
    });
  }

  for (const [cid, st] of Object.entries(characterStates)) {
    if (partyMemberIds.has(cid) || !st.movement_plan) continue;
    const plan = st.movement_plan;
    const pairs: Array<{ fromId: string; toId: string }> = [];
    for (let i = 0; i < plan.waypoints.length - 1; i++) {
      pairs.push({ fromId: plan.waypoints[i], toId: plan.waypoints[i + 1] });
    }
    const inTransitEdge =
      plan.in_transit && plan.waypoints.length >= 2
        ? {
            fromId: plan.waypoints[0],
            toId: plan.waypoints[1],
            ratio: computeLegProgressRatio(plan, edges),
          }
        : null;
    overlays.push({
      unitKind: "solo",
      unitId: cid,
      unitLabel: characterRecords[cid]?.name || cid,
      plan,
      inTransitEdge,
      waypointPairs: pairs,
    });
  }

  return overlays;
}

export function getPlayerArrivalEventsFromTurn(
  postTurn: PostTurnStateDelta | null | undefined
): MovementEvent[] {
  const events = postTurn?.party_event_delta?.movement_events;
  if (!events || events.length === 0) return [];
  return events.filter((ev) => ev.kind === "arrived_at_player_location");
}
