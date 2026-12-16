import {
  isPlanPausedInParty,
  SECRET_ROUTINE_LOCATION_SENTINEL,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type LocationEdge,
  type LocationNode,
  type MovementEvent,
  type MovementLinkOverride,
  type MovementPlan,
  type PartyRecord,
  type PostTurnStateDelta,
  type RoutineEntry,
} from "../types";
import { isControlledParty, type PovActorContext } from "./actorIdentity";

const WALKING_METERS_PER_MINUTE = 70;
const MIN_EFFECTIVE_LEG_MINUTES = 0.01;
const UPCOMING_ROUTINE_WINDOW_MINUTES = 30;

export function isSecretRoutineLocationId(locationId?: string | null): boolean {
  return locationId === SECRET_ROUTINE_LOCATION_SENTINEL;
}

export function parseWorldTimestamp(raw?: string | null): Date | null {
  if (!raw) return null;
  const cleaned = raw.trim();
  const match = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?$/.exec(cleaned);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = match[6] ? Number(match[6]) : 0;
  if (month < 1 || month > 12 || day < 1 || day > 31 || hour > 23 || minute > 59 || second > 59) {
    return null;
  }
  const dt = new Date(Date.UTC(year, month - 1, day, hour, minute, second));
  if (
    dt.getUTCFullYear() !== year ||
    dt.getUTCMonth() !== month - 1 ||
    dt.getUTCDate() !== day
  ) {
    return null;
  }
  return dt;
}

export function isWorldClockParseable(raw?: string | null): boolean {
  return parseWorldTimestamp(raw) !== null;
}

export function formatUtcTimestamp(dt: Date): string {
  const y = String(dt.getUTCFullYear()).padStart(4, "0");
  const mo = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dt.getUTCDate()).padStart(2, "0");
  const h = String(dt.getUTCHours()).padStart(2, "0");
  const mi = String(dt.getUTCMinutes()).padStart(2, "0");
  return `${y}-${mo}-${d} ${h}:${mi}`;
}

export function parseRoutineTimeMinutes(raw?: string | null): number | null {
  if (!raw) return null;
  const match = /^\s*(\d{1,2}):(\d{2})\s*$/.exec(raw);
  if (!match) return null;
  const hour = Number(match[1]);
  const minute = Number(match[2]);
  if (hour < 0 || hour > 23 || minute < 0 || minute > 59) return null;
  return hour * 60 + minute;
}

export function normalizeRoutineHhmm(raw?: string | null): string | null {
  const mins = parseRoutineTimeMinutes(raw);
  if (mins === null) return null;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

export function sortRoutineEntries(entries: RoutineEntry[]): RoutineEntry[] {
  return entries.toSorted((a, b) => {
    const am = parseRoutineTimeMinutes(a.target_time) ?? 0;
    const bm = parseRoutineTimeMinutes(b.target_time) ?? 0;
    return am - bm;
  });
}

export function hasDuplicateRoutineTimes(entries: RoutineEntry[]): boolean {
  const seen = new Set<string>();
  for (const e of entries) {
    const norm = normalizeRoutineHhmm(e.target_time);
    if (!norm) continue;
    if (seen.has(norm)) return true;
    seen.add(norm);
  }
  return false;
}

export function hasInvalidRoutineTimes(entries: RoutineEntry[]): boolean {
  return entries.some((e) => !normalizeRoutineHhmm(e.target_time));
}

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
  characterStates: Record<string, CharacterStateSnapshot>,
  povContext?: PovActorContext
): boolean {
  for (const p of parties) {
    if (p.member_ids.includes(characterId)) {
      return Boolean(
        !isControlledParty(p, povContext) && p.movement_plan?.in_transit
      );
    }
  }
  return Boolean(characterStates[characterId]?.movement_plan?.in_transit);
}

/** Return the active MovementPlan governing a character (party plan if NPC-party-bound, else solo plan). */
export function getCharacterEffectiveMovementPlan(
  characterId: string,
  parties: PartyRecord[],
  characterStates: Record<string, CharacterStateSnapshot>,
  povContext?: PovActorContext
): MovementPlan | null {
  for (const p of parties) {
    if (p.member_ids.includes(characterId)) {
      if (isControlledParty(p, povContext)) {
        return characterStates[characterId]?.movement_plan ?? null;
      }
      return p.movement_plan ?? null;
    }
  }
  return characterStates[characterId]?.movement_plan ?? null;
}

function isEdgeTraversableForUnit(
  edge: LocationEdge,
  bypassBlocked: MovementLinkOverride[],
  knownSecret: MovementLinkOverride[]
): boolean {
  if (
    edge.is_blocked &&
    !overrideMatchesDirectedEdge(edge.from_location_id, edge.to_location_id, bypassBlocked)
  ) {
    return false;
  }
  if (
    edge.is_secret &&
    !overrideMatchesDirectedEdge(edge.from_location_id, edge.to_location_id, knownSecret)
  ) {
    return false;
  }
  return true;
}

function computeClientEdgeLegDuration(edge: LocationEdge, unitSpeedModifier = 1.0): number {
  const dist = Number.isFinite(edge.distance_meters) ? Math.max(1, edge.distance_meters) : WALKING_METERS_PER_MINUTE;
  const edgeSpeed = Math.max(0.1, edge.speed_modifier || 1.0);
  const unitSpeed = Math.max(0.25, Math.min(10.0, unitSpeedModifier || 1.0));
  return Math.max(
    MIN_EFFECTIVE_LEG_MINUTES,
    dist / (WALKING_METERS_PER_MINUTE * edgeSpeed * unitSpeed)
  );
}

export function computeShortestPathForPlan(
  startId: string,
  goalId: string,
  edges: LocationEdge[],
  opts?: {
    unitSpeedModifier?: number;
    bypassBlockedLinks?: MovementLinkOverride[];
    knownSecretLinks?: MovementLinkOverride[];
  }
): { waypoints: string[]; minutes: number } | null {
  if (!startId || !goalId) return null;
  if (startId === goalId) return { waypoints: [startId], minutes: 0 };
  const bypass = opts?.bypassBlockedLinks ?? [];
  const secret = opts?.knownSecretLinks ?? [];
  const speed = opts?.unitSpeedModifier ?? 1.0;

  const bestEdge = new Map<string, { weight: number; dur: number }>();
  const adj = new Map<string, Array<{ to: string; weight: number; dur: number }>>();
  for (const edge of edges) {
    if (!isEdgeTraversableForUnit(edge, bypass, secret)) continue;
    const dur = computeClientEdgeLegDuration(edge, speed);
    const obsCount = Math.min((edge.obstacles ?? []).length, 6);
    const weight = dur * (1.0 + 0.15 * obsCount);
    const pairKey = `${edge.from_location_id}->${edge.to_location_id}`;
    const prev = bestEdge.get(pairKey);
    if (!prev || weight < prev.weight) {
      bestEdge.set(pairKey, { weight, dur });
    }
  }
  for (const [pairKey, vals] of bestEdge.entries()) {
    const sep = pairKey.indexOf("->");
    const u = pairKey.slice(0, sep);
    const v = pairKey.slice(sep + 2);
    const list = adj.get(u);
    if (list) list.push({ to: v, ...vals });
    else adj.set(u, [{ to: v, ...vals }]);
  }

  const distW = new Map<string, number>([[startId, 0]]);
  const distD = new Map<string, number>([[startId, 0]]);
  const prevNode = new Map<string, string>();
  const visited = new Set<string>();
  const queue: string[] = [startId];

  while (queue.length > 0) {
    let bestIdx = 0;
    let bestW = distW.get(queue[0]) ?? Infinity;
    for (let i = 1; i < queue.length; i++) {
      const cw = distW.get(queue[i]) ?? Infinity;
      if (cw < bestW) {
        bestW = cw;
        bestIdx = i;
      }
    }
    const cur = queue.splice(bestIdx, 1)[0];
    if (visited.has(cur)) continue;
    visited.add(cur);
    if (cur === goalId) {
      const path = [cur];
      while (prevNode.has(path[path.length - 1])) {
        path.push(prevNode.get(path[path.length - 1])!);
      }
      path.reverse();
      return { waypoints: path, minutes: distD.get(cur) ?? 0 };
    }
    const curD = distD.get(cur) ?? 0;
    for (const nxt of adj.get(cur) ?? []) {
      if (visited.has(nxt.to)) continue;
      const candW = bestW + nxt.weight;
      if (candW < (distW.get(nxt.to) ?? Infinity) - 1e-9) {
        distW.set(nxt.to, candW);
        distD.set(nxt.to, curD + nxt.dur);
        prevNode.set(nxt.to, cur);
        queue.push(nxt.to);
      }
    }
  }
  return null;
}

export function detectRoutineOverlapWarnings(params: {
  entries: RoutineEntry[];
  startLocationId?: string | null;
  edges: LocationEdge[];
  unitSpeedModifier?: number;
  bypassBlockedLinks?: MovementLinkOverride[];
  knownSecretLinks?: MovementLinkOverride[];
  locNameById?: Record<string, string>;
}): string[] {
  const sorted = sortRoutineEntries(
    params.entries.filter((e) => !isSecretRoutineLocationId(e.location_id))
  );
  if (sorted.length === 0) return [];
  const names = params.locNameById ?? {};
  const warnings: string[] = [];

  if (sorted.length >= 2) {
    for (let i = 0; i < sorted.length; i++) {
      const a = sorted[i];
      const b = sorted[(i + 1) % sorted.length];
      if (a.location_id === b.location_id) continue;
      const am = parseRoutineTimeMinutes(a.target_time);
      const bm = parseRoutineTimeMinutes(b.target_time);
      if (am === null || bm === null) continue;
      let gapMins = bm - am;
      if (gapMins <= 0) gapMins += 1440;
      const path = computeShortestPathForPlan(a.location_id, b.location_id, params.edges, {
        unitSpeedModifier: params.unitSpeedModifier,
        bypassBlockedLinks: params.bypassBlockedLinks,
        knownSecretLinks: params.knownSecretLinks,
      });
      if (path && path.minutes > gapMins) {
        const aName = names[a.location_id] || a.location_id;
        const bName = names[b.location_id] || b.location_id;
        warnings.push(
          `Travel from ${aName} to ${bName} takes ~${Math.ceil(path.minutes)}m, exceeding the ${gapMins}m gap between ${a.target_time} and ${b.target_time} (will depart immediately upon arrival).`
        );
      }
    }
  } else if (params.startLocationId && params.startLocationId !== sorted[0].location_id) {
    const only = sorted[0];
    const path = computeShortestPathForPlan(
      params.startLocationId,
      only.location_id,
      params.edges,
      {
        unitSpeedModifier: params.unitSpeedModifier,
        bypassBlockedLinks: params.bypassBlockedLinks,
        knownSecretLinks: params.knownSecretLinks,
      }
    );
    if (path && path.minutes >= 1440) {
      const sName = names[params.startLocationId] || params.startLocationId;
      const tName = names[only.location_id] || only.location_id;
      warnings.push(
        `Travel from ${sName} to ${tName} takes ~${Math.ceil(path.minutes)}m (> 24h cycle).`
      );
    }
  }
  return warnings;
}

export interface SchedulePillInfo {
  label: string;
  tone: "upcoming" | "overdue";
  title?: string;
}

export interface RoutineScheduleDisplay {
  cueKind: "none" | "upcoming" | "overdue";
  targetTime: string | null;
  targetName: string | null;
  label: string | null;
  intendedDepartureTime: string | null;
  lateByMinutes: number;
  approachingMinutes: number | null;
  isAtTargetRoom: boolean;
  isSecretTarget: boolean;
  herePill: SchedulePillInfo | null;
  elsewhereLabel: string;
  codexSummary: string | null;
}

function resolveClientNextOccurrence(
  entries: RoutineEntry[],
  nowDt: Date,
  existingScheduledArrivalAt?: string | null,
  targetIndex = 0
): { idx: number; arrDt: Date } {
  const safeIdx = targetIndex >= 0 && targetIndex < entries.length ? targetIndex : 0;
  const parsedExisting = parseWorldTimestamp(existingScheduledArrivalAt);
  const mins = parseRoutineTimeMinutes(entries[safeIdx]?.target_time);
  if (parsedExisting && mins !== null) {
    const expH = Math.floor(mins / 60);
    const expM = mins % 60;
    if (parsedExisting.getUTCHours() === expH && parsedExisting.getUTCMinutes() === expM) {
      let arr = parsedExisting;
      if (nowDt.getTime() > arr.getTime() + 86400_000) {
        const wholeDays = Math.floor((nowDt.getTime() - arr.getTime()) / 86400_000);
        if (wholeDays > 0) {
          arr = new Date(arr.getTime() + wholeDays * 86400_000);
        }
      }
      return { idx: safeIdx, arrDt: arr };
    }
  }
  for (let i = 0; i < entries.length; i++) {
    const em = parseRoutineTimeMinutes(entries[i].target_time) ?? 0;
    const cand = new Date(
      Date.UTC(
        nowDt.getUTCFullYear(),
        nowDt.getUTCMonth(),
        nowDt.getUTCDate(),
        Math.floor(em / 60),
        em % 60,
        0
      )
    );
    if (cand.getTime() > nowDt.getTime()) {
      return { idx: i, arrDt: cand };
    }
  }
  const em0 = parseRoutineTimeMinutes(entries[0].target_time) ?? 0;
  return {
    idx: 0,
    arrDt: new Date(
      Date.UTC(
        nowDt.getUTCFullYear(),
        nowDt.getUTCMonth(),
        nowDt.getUTCDate() + 1,
        Math.floor(em0 / 60),
        em0 % 60,
        0
      )
    ),
  };
}

function nextDailyOccurrence(
  entries: RoutineEntry[],
  idx: number,
  arrDt: Date
): { idx: number; arrDt: Date } {
  if (idx + 1 < entries.length) {
    const nxtIdx = idx + 1;
    const em = parseRoutineTimeMinutes(entries[nxtIdx].target_time) ?? 0;
    return {
      idx: nxtIdx,
      arrDt: new Date(
        Date.UTC(
          arrDt.getUTCFullYear(),
          arrDt.getUTCMonth(),
          arrDt.getUTCDate(),
          Math.floor(em / 60),
          em % 60,
          0
        )
      ),
    };
  }
  const em0 = parseRoutineTimeMinutes(entries[0].target_time) ?? 0;
  return {
    idx: 0,
    arrDt: new Date(
      Date.UTC(
        arrDt.getUTCFullYear(),
        arrDt.getUTCMonth(),
        arrDt.getUTCDate() + 1,
        Math.floor(em0 / 60),
        em0 % 60,
        0
      )
    ),
  };
}

export function evaluateRoutinePlanDisplay(params: {
  plan: MovementPlan;
  currentLocationId?: string | null;
  worldTimestamp?: string | null;
  edges?: LocationEdge[];
  locNameById: Record<string, string>;
  allowedLocationIds?: Set<string>;
}): RoutineScheduleDisplay {
  const { plan, currentLocationId, worldTimestamp, edges = [], locNameById, allowedLocationIds } =
    params;
  const entries = plan.routine_entries ?? [];
  const empty: RoutineScheduleDisplay = {
    cueKind: "none",
    targetTime: null,
    targetName: null,
    label: null,
    intendedDepartureTime: null,
    lateByMinutes: 0,
    approachingMinutes: null,
    isAtTargetRoom: false,
    isSecretTarget: false,
    herePill: null,
    elsewhereLabel: "",
    codexSummary: null,
  };
  if (plan.mode !== "routine" || entries.length === 0) return empty;

  const isTargetAllowed = (locId?: string | null): boolean => {
    if (!locId || isSecretRoutineLocationId(locId)) return false;
    return !allowedLocationIds || allowedLocationIds.has(locId);
  };

  if (plan.in_transit) {
    const nextWp = plan.waypoints.length >= 2 ? plan.waypoints[1] : null;
    const elsewhereLabel =
      nextWp && isTargetAllowed(nextWp)
        ? `In transit → ${locNameById[nextWp] || nextWp}`
        : "In transit";
    return {
      ...empty,
      elsewhereLabel,
      codexSummary: elsewhereLabel,
    };
  }

  if (isPlanPausedInParty(plan)) {
    const inPlayer = plan.status === "paused_in_player_party";
    return {
      ...empty,
      elsewhereLabel: inPlayer ? "Paused (in your party)" : "Paused (in NPC party)",
      codexSummary: inPlayer
        ? "Routine paused while traveling in your party"
        : "Routine paused while traveling in an NPC party",
    };
  }

  if (plan.status === "blocked") {
    const hasHidden = entries.some((e) => !isTargetAllowed(e.location_id));
    return {
      ...empty,
      elsewhereLabel:
        hasHidden || !plan.status_reason ? "Blocked" : `Blocked: ${plan.status_reason}`,
      codexSummary: "Routine blocked",
    };
  }

  // Evaluate live deadline if worldTimestamp parses cleanly; otherwise fall back to stored fields
  const nowDt = parseWorldTimestamp(worldTimestamp);
  const seedIdx =
    plan.target_index >= 0 && plan.target_index < entries.length ? plan.target_index : 0;
  const seedArrDt = parseWorldTimestamp(plan.scheduled_arrival_at);
  let activeIdx = seedIdx;
  let activeArrDt: Date | null = null;
  let depDt: Date | null = parseWorldTimestamp(plan.scheduled_departure_at);
  let lookaheadEntry: RoutineEntry | null = null;
  let lookaheadDepDt: Date | null = null;
  let lookaheadApproaching: number | null = null;

  if (nowDt) {
    const anchor = resolveClientNextOccurrence(
      entries,
      nowDt,
      plan.scheduled_arrival_at,
      activeIdx
    );
    activeIdx = anchor.idx;
    activeArrDt = anchor.arrDt;

    for (let step = 0; step < entries.length * 2 + 4; step++) {
      const cur = entries[activeIdx];
      if (currentLocationId && currentLocationId === cur.location_id) {
        if (nowDt.getTime() >= activeArrDt.getTime()) {
          const nxt = nextDailyOccurrence(entries, activeIdx, activeArrDt);
          activeIdx = nxt.idx;
          activeArrDt = nxt.arrDt;
          continue;
        }
        break;
      }
      if (currentLocationId && !isSecretRoutineLocationId(cur.location_id)) {
        const curPath = computeShortestPathForPlan(currentLocationId, cur.location_id, edges, {
          unitSpeedModifier: plan.unit_speed_modifier,
          bypassBlockedLinks: plan.bypass_blocked_links,
          knownSecretLinks: plan.known_secret_links,
        });
        if (curPath) {
          const curDepMs = activeArrDt.getTime() - Math.round(curPath.minutes * 60_000);
          if (nowDt.getTime() < curDepMs) {
            break;
          }
        }
      }
      const nxt = nextDailyOccurrence(entries, activeIdx, activeArrDt);
      const nxtLocId = entries[nxt.idx].location_id;
      let nxtDepMs = nxt.arrDt.getTime();
      if (currentLocationId && nxtLocId !== currentLocationId && !isSecretRoutineLocationId(nxtLocId)) {
        const pRes = computeShortestPathForPlan(currentLocationId, nxtLocId, edges, {
          unitSpeedModifier: plan.unit_speed_modifier,
          bypassBlockedLinks: plan.bypass_blocked_links,
          knownSecretLinks: plan.known_secret_links,
        });
        if (!pRes) {
          break;
        }
        nxtDepMs = nxt.arrDt.getTime() - Math.round(pRes.minutes * 60_000);
      }
      if (nowDt.getTime() >= nxtDepMs) {
        activeIdx = nxt.idx;
        activeArrDt = nxt.arrDt;
        continue;
      }
      break;
    }

    const didRoll =
      activeIdx !== seedIdx ||
      (seedArrDt !== null && activeArrDt.getTime() !== seedArrDt.getTime());
    if (didRoll) {
      depDt = null;
    }

    const activeEntry = entries[activeIdx];
    if (
      currentLocationId &&
      activeEntry.location_id !== currentLocationId &&
      !isSecretRoutineLocationId(activeEntry.location_id)
    ) {
      const pRes = computeShortestPathForPlan(currentLocationId, activeEntry.location_id, edges, {
        unitSpeedModifier: plan.unit_speed_modifier,
        bypassBlockedLinks: plan.bypass_blocked_links,
        knownSecretLinks: plan.known_secret_links,
      });
      if (pRes) {
        depDt = new Date(activeArrDt.getTime() - Math.round(pRes.minutes * 60_000));
      }
    } else if (isSecretRoutineLocationId(activeEntry.location_id) && (didRoll || depDt === null)) {
      depDt = activeArrDt;
    } else if (currentLocationId && activeEntry.location_id === currentLocationId) {
      depDt = activeArrDt;
      if (nowDt.getTime() < activeArrDt.getTime() && entries.length >= 2) {
        let scanIdx = activeIdx;
        let scanArrDt = activeArrDt;
        for (let s = 0; s < entries.length - 1; s++) {
          const nxt = nextDailyOccurrence(entries, scanIdx, scanArrDt);
          scanIdx = nxt.idx;
          scanArrDt = nxt.arrDt;
          const scanEntry = entries[scanIdx];
          if (scanEntry.location_id === currentLocationId) continue;
          let nxtDepMs = scanArrDt.getTime();
          if (!isSecretRoutineLocationId(scanEntry.location_id)) {
            const pRes = computeShortestPathForPlan(currentLocationId, scanEntry.location_id, edges, {
              unitSpeedModifier: plan.unit_speed_modifier,
              bypassBlockedLinks: plan.bypass_blocked_links,
              knownSecretLinks: plan.known_secret_links,
            });
            if (!pRes) break;
            nxtDepMs = scanArrDt.getTime() - Math.round(pRes.minutes * 60_000);
          }
          const deltaSecs = (nxtDepMs - nowDt.getTime()) / 1000;
          if (deltaSecs >= 0 && deltaSecs <= UPCOMING_ROUTINE_WINDOW_MINUTES * 60) {
            lookaheadEntry = scanEntry;
            lookaheadDepDt = new Date(nxtDepMs);
            lookaheadApproaching = deltaSecs <= 0 ? 0 : Math.ceil(deltaSecs / 60);
          }
          break;
        }
      }
    }
  }

  const activeEntry = lookaheadEntry ?? entries[activeIdx];
  const isAtTarget =
    !lookaheadEntry && Boolean(currentLocationId && activeEntry.location_id === currentLocationId);
  const effDepDt = lookaheadDepDt ?? depDt;
  const isSecret = !isTargetAllowed(activeEntry.location_id);
  const targetName = isSecret ? null : locNameById[activeEntry.location_id] || activeEntry.location_id;
  const label = isSecret ? null : activeEntry.label ?? null;
  const intendedDepTime = effDepDt
    ? `${String(effDepDt.getUTCHours()).padStart(2, "0")}:${String(effDepDt.getUTCMinutes()).padStart(2, "0")}`
    : plan.intended_departure_time ?? null;

  let cueKind: "none" | "upcoming" | "overdue" = "none";
  let lateByMinutes = 0;
  let approachingMinutes: number | null = null;

  if (lookaheadEntry && lookaheadApproaching !== null) {
    cueKind = "upcoming";
    approachingMinutes = lookaheadApproaching;
  } else if (!isAtTarget) {
    if (nowDt && effDepDt) {
      if (nowDt.getTime() > effDepDt.getTime()) {
        cueKind = "overdue";
        lateByMinutes = Math.max(1, Math.floor((nowDt.getTime() - effDepDt.getTime()) / 60_000));
      } else {
        const diffSec = (effDepDt.getTime() - nowDt.getTime()) / 1000;
        if (diffSec >= 0 && diffSec <= UPCOMING_ROUTINE_WINDOW_MINUTES * 60) {
          cueKind = "upcoming";
          approachingMinutes = diffSec <= 0 ? 0 : Math.ceil(diffSec / 60);
        }
      }
    } else if ((plan.late_by_minutes ?? 0) > 0 && plan.delayed_target_time) {
      cueKind = "overdue";
      lateByMinutes = plan.late_by_minutes ?? 0;
    }
  }

  let herePill: SchedulePillInfo | null = null;
  if (cueKind === "overdue") {
    const evaluatedLive = Boolean(nowDt && effDepDt);
    const dueTime = evaluatedLive ? activeEntry.target_time : plan.delayed_target_time ?? activeEntry.target_time;
    const titlePrefix = isSecret
      ? "Running late for a private engagement"
      : `${label ? `${label} at ` : ""}${targetName}`;
    herePill = {
      label: `Late ${lateByMinutes}m · ${dueTime}`,
      tone: "overdue",
      title: `${titlePrefix} (due ${dueTime}${intendedDepTime ? `, depart ${intendedDepTime}` : ""})`,
    };
  } else if (cueKind === "upcoming") {
    const titlePrefix = isSecret
      ? "Upcoming scheduled departure"
      : `${label ? `${label} at ` : "Go to "}${targetName}`;
    herePill = {
      label: `Due ${activeEntry.target_time}`,
      tone: "upcoming",
      title: `${titlePrefix} — due by ${activeEntry.target_time} (${approachingMinutes === 0 ? "departing now" : `~${approachingMinutes}m to depart`})`,
    };
  }

  const elsewhereLabel = isSecret
    ? `Due ${activeEntry.target_time}`
    : `Due ${targetName} · ${activeEntry.target_time}`;

  const codexSummary = isSecret
    ? `Scheduled engagement due by ${activeEntry.target_time}${cueKind === "overdue" ? ` (running ${lateByMinutes}m late)` : ""}`
    : `${label ? `${label} at ` : ""}${targetName} — due by ${activeEntry.target_time}${cueKind === "overdue" ? ` (running ${lateByMinutes}m late)` : cueKind === "upcoming" ? ` (${approachingMinutes === 0 ? "departing now" : `depart in ~${approachingMinutes}m`})` : ""}`;

  return {
    cueKind,
    targetTime: activeEntry.target_time,
    targetName,
    label,
    intendedDepartureTime: intendedDepTime,
    lateByMinutes,
    approachingMinutes,
    isAtTargetRoom: isAtTarget,
    isSecretTarget: isSecret,
    herePill,
    elsewhereLabel,
    codexSummary,
  };
}

export function formatTransitStatusLabel(
  plan: MovementPlan | null | undefined,
  locNameById: Record<string, string>,
  allowedLocationIds?: Set<string>,
  worldTimestamp?: string | null,
  currentLocationId?: string | null,
  edges?: LocationEdge[]
): string {
  if (!plan) return "";
  if (plan.status === "waiting_at_threshold") {
    const bLoc = plan.blocked_target_location_id;
    return bLoc && (!allowedLocationIds || allowedLocationIds.has(bLoc))
      ? `Waiting at ${locNameById[bLoc] || "door"}`
      : "Waiting at threshold";
  }
  const routeStops = plan.route_stops ?? [];
  if (routeStops.length === 0 && plan.target_location_ids.length === 0 && (plan.routine_entries?.length ?? 0) > 0) {
    return evaluateRoutinePlanDisplay({
      plan,
      currentLocationId,
      worldTimestamp,
      edges,
      locNameById,
      allowedLocationIds,
    }).elsewhereLabel;
  }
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
        routeStops[plan.target_index]?.location_id ??
        plan.target_location_ids[plan.target_index] ??
        plan.target_location_ids[0];
      if (targetId && (!allowedLocationIds || allowedLocationIds.has(targetId))) {
        return `Heading to ${locNameById[targetId] || targetId}`;
      }
      return "Moving";
    }
    case "dwelling":
      return `Waiting (${Math.max(1, Math.ceil(plan.dwell_remaining_minutes))}m)`;
    case "paused_on_scene":
      return plan.depart_next_turn ? "Departing next turn" : "Paused (on scene)";
    case "paused_in_player_party":
      return "Paused (in your party)";
    case "paused_in_npc_party":
      return "Paused (in NPC party)";
    case "arrived":
      return "Arrived";
    case "blocked":
      return allowedLocationIds && plan.target_location_ids.some((tid) => !allowedLocationIds.has(tid))
        ? "Blocked"
        : plan.status_reason ? `Blocked: ${plan.status_reason}` : "Blocked";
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
  currentLocationId: string;
  plan: MovementPlan;
  inTransitEdge: { fromId: string; toId: string; ratio: number } | null;
  waypointPairs: Array<{ fromId: string; toId: string }>;
}

function pushShortestLegPairs(
  fromId: string,
  toId: string,
  edges: LocationEdge[],
  plan: MovementPlan,
  pushPair: (a: string, b: string) => void
) {
  if (!fromId || !toId || fromId === toId) return;
  const res = computeShortestPathForPlan(fromId, toId, edges, {
    unitSpeedModifier: plan.unit_speed_modifier,
    bypassBlockedLinks: plan.bypass_blocked_links,
    knownSecretLinks: plan.known_secret_links,
  });
  if (res) {
    for (let i = 0; i < res.waypoints.length - 1; i++) pushPair(res.waypoints[i], res.waypoints[i + 1]);
  }
}

function collectOverlayWaypointPairs(plan: MovementPlan, currentLocationId: string, edges: LocationEdge[]) {
  const pairs: Array<{ fromId: string; toId: string }> = [];
  const seen = new Set<string>();
  const pushPair = (fromId: string, toId: string) => {
    if (!fromId || !toId || fromId === toId) return;
    const key = `${fromId}->${toId}`;
    if (!seen.has(key)) { seen.add(key); pairs.push({ fromId, toId }); }
  };
  for (let i = 0; i < plan.waypoints.length - 1; i++) pushPair(plan.waypoints[i], plan.waypoints[i + 1]);
  const activeRouteIds = (plan.route_stops?.length ? plan.route_stops.map((s) => s.location_id) : plan.target_location_ids)
    .filter((lid) => lid && !isSecretRoutineLocationId(lid));
  if (activeRouteIds.length > 0) {
    const seq = [currentLocationId, ...activeRouteIds].filter(Boolean);
    for (let i = 0; i < seq.length - 1; i++) pushShortestLegPairs(seq[i], seq[i + 1], edges, plan, pushPair);
  } else if (plan.routine_entries && plan.routine_entries.length > 0) {
    const validStops = plan.routine_entries.map((e) => e.location_id).filter((lid) => lid && !isSecretRoutineLocationId(lid));
    if (validStops.length === 1 && currentLocationId) {
      pushShortestLegPairs(currentLocationId, validStops[0], edges, plan, pushPair);
    } else if (validStops.length >= 2) {
      for (let i = 0; i < validStops.length; i++) {
        pushShortestLegPairs(validStops[i], validStops[(i + 1) % validStops.length], edges, plan, pushPair);
      }
    }
  }
  return pairs;
}

/** Build GM-only map overlay descriptors for active NPC parties and solo NPCs. */
export function buildUnitMovementOverlays(
  parties: PartyRecord[],
  characterStates: Record<string, CharacterStateSnapshot>,
  characterRecords: Record<string, CharacterRecord>,
  edges: LocationEdge[],
  povContext?: PovActorContext
): UnitMovementOverlayData[] {
  const overlays: UnitMovementOverlayData[] = [];
  const partyMemberIds = new Set<string>();

  for (const p of parties) {
    for (const mid of p.member_ids) partyMemberIds.add(mid);
    if (isControlledParty(p, povContext) || !p.movement_plan) continue;
    const plan = p.movement_plan;
    const inTransitEdge = plan.in_transit && plan.waypoints.length >= 2
      ? { fromId: plan.waypoints[0], toId: plan.waypoints[1], ratio: computeLegProgressRatio(plan, edges) }
      : null;
    overlays.push({
      unitKind: "party",
      unitId: p.id,
      unitLabel: p.name || "NPC Party",
      currentLocationId: p.location_id,
      plan,
      inTransitEdge,
      waypointPairs: collectOverlayWaypointPairs(plan, p.location_id, edges),
    });
  }

  for (const [cid, st] of Object.entries(characterStates)) {
    if (partyMemberIds.has(cid) || !st.movement_plan || isPlanPausedInParty(st.movement_plan)) continue;
    const plan = st.movement_plan;
    const inTransitEdge = plan.in_transit && plan.waypoints.length >= 2
      ? { fromId: plan.waypoints[0], toId: plan.waypoints[1], ratio: computeLegProgressRatio(plan, edges) }
      : null;
    overlays.push({
      unitKind: "solo",
      unitId: cid,
      unitLabel: characterRecords[cid]?.name || cid,
      currentLocationId: st.current_location_id,
      plan,
      inTransitEdge,
      waypointPairs: collectOverlayWaypointPairs(plan, st.current_location_id, edges),
    });
  }

  return overlays;
}

const filterTurnEventsByKind = (
  postTurn: PostTurnStateDelta | null | undefined,
  kind: MovementEvent["kind"]
): MovementEvent[] =>
  (postTurn?.party_event_delta?.movement_events ?? []).filter((ev) => ev.kind === kind);

export const getPlayerArrivalEventsFromTurn = (
  postTurn: PostTurnStateDelta | null | undefined
): MovementEvent[] => filterTurnEventsByKind(postTurn, "arrived_at_player_location");

export const getThresholdKnockEventsFromTurn = (
  postTurn: PostTurnStateDelta | null | undefined
): MovementEvent[] => filterTurnEventsByKind(postTurn, "knocked_at_threshold");

export const getExcusedDepartureEventsFromTurn = (
  postTurn: PostTurnStateDelta | null | undefined
): MovementEvent[] => filterTurnEventsByKind(postTurn, "excused_departure");

export const getAutoExtractedRoutineEventsFromTurn = (
  postTurn: PostTurnStateDelta | null | undefined
): MovementEvent[] => filterTurnEventsByKind(postTurn, "auto_extracted_routine");
