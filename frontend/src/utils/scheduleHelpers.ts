import {
  PAUSED_IN_PARTY_STATUSES,
  type CharacterStateSnapshot,
  type GmMovementPlanAction,
  type LocationEdge,
  type LocationNode,
  type MovementEvent,
  type MovementLinkOverride,
  type MovementPlan,
  type PartyRecord,
  type PostTurnStateDelta,
  type RouteStop,
  type RoutineEntry,
} from "../types";
import {
  buildRevealedEdgeSetAndPairs,
  computeShortestPathForPlan,
  isMovementEdgeRevealed,
  isSecretRoutineLocationId,
  normalizeRoutineHhmm,
  parseRoutineTimeMinutes,
  parseWorldTimestamp,
} from "./movementHelpers";

export const ROUTINE_DAY_SHORT_LABELS = [
  "Mon",
  "Tue",
  "Wed",
  "Thu",
  "Fri",
  "Sat",
  "Sun",
] as const;

export const ROUTINE_DAY_INITIALS = ["M", "T", "W", "T", "F", "S", "S"] as const;

export type RoutineDaysPreset = "every_day" | "weekdays" | "weekends" | "custom";

export type RoutineDayFilter = "all" | "weekdays" | "weekends";

export const LINGER_PRESETS: ReadonlyArray<{ label: string; minutes: number }> = [
  { label: "Pass through (0m)", minutes: 0 },
  { label: "10m", minutes: 10 },
  { label: "30m", minutes: 30 },
  { label: "1h", minutes: 60 },
  { label: "2h", minutes: 120 },
  { label: "24h", minutes: 1440 },
];

const WEEKDAY_LIST = [0, 1, 2, 3, 4] as const;
const WEEKEND_LIST = [5, 6] as const;

/** Normalize a weekday list (`0=Mon..6=Sun`); empty or all 7 days returns `null` (Every Day). */
export function normalizeRoutineDays(days?: readonly number[] | null): number[] | null {
  if (!days || days.length === 0) return null;
  const cleaned = Array.from(
    new Set(days.filter((d) => Number.isInteger(d) && d >= 0 && d <= 6))
  ).sort((a, b) => a - b);
  if (cleaned.length === 0 || cleaned.length === 7) return null;
  return cleaned;
}

/** Map a `RoutineEntry.days_of_week` value to its dropdown preset key. */
export function detectRoutineDaysPreset(days?: readonly number[] | null): RoutineDaysPreset {
  const norm = normalizeRoutineDays(days);
  if (!norm) return "every_day";
  if (norm.length === 5 && WEEKDAY_LIST.every((d, i) => norm[i] === d)) return "weekdays";
  if (norm.length === 2 && WEEKEND_LIST.every((d, i) => norm[i] === d)) return "weekends";
  return "custom";
}

export function daysForRoutinePreset(preset: RoutineDaysPreset): number[] | null {
  if (preset === "every_day") return null;
  if (preset === "weekdays") return [...WEEKDAY_LIST];
  if (preset === "weekends") return [...WEEKEND_LIST];
  return [0];
}

/** Check whether a RoutineEntry's weekday filter matches a JS Date or `0=Mon..6=Sun` day index. */
export function matchesRoutineDayOfWeek(
  days: readonly number[] | null | undefined,
  dateOrMonZeroDay: Date | number
): boolean {
  const norm = normalizeRoutineDays(days);
  if (!norm) return true;
  const monDay =
    typeof dateOrMonZeroDay === "number"
      ? dateOrMonZeroDay
      : (dateOrMonZeroDay.getUTCDay() + 6) % 7;
  return norm.includes(monDay);
}

/** Return concise UI copy for weekday recurrence (`Every Day`, `Weekdays`, `Weekends`, `Sundays`, `Mon, Wed, Fri`). */
export function formatRoutineDaysLabel(days?: readonly number[] | null): string {
  const preset = detectRoutineDaysPreset(days);
  if (preset === "every_day") return "Every Day";
  if (preset === "weekdays") return "Weekdays";
  if (preset === "weekends") return "Weekends";
  const norm = normalizeRoutineDays(days) ?? [];
  if (norm.length === 1) {
    const singleNames = [
      "Mondays",
      "Tuesdays",
      "Wednesdays",
      "Thursdays",
      "Fridays",
      "Saturdays",
      "Sundays",
    ];
    return singleNames[norm[0]] ?? "Custom";
  }
  return norm.map((d) => ROUTINE_DAY_SHORT_LABELS[d]).join(", ");
}

/** Check whether a RoutineEntry's days_of_week matches a quick All / Weekdays / Weekends filter. */
export function matchesRoutineDayFilter(
  days: readonly number[] | null | undefined,
  filter: RoutineDayFilter
): boolean {
  if (filter === "all") return true;
  const norm = normalizeRoutineDays(days);
  if (!norm) return true; // Every Day stops appear in both Weekdays and Weekends timelines
  if (filter === "weekdays") {
    return norm.some((d) => d >= 0 && d <= 4);
  }
  return norm.some((d) => d === 5 || d === 6);
}

/** Count visible stops per quick day filter and whether any stop has day-specific restrictions. */
export function countRoutineDayFilterMatches(entries: readonly RoutineEntry[]): {
  all: number;
  weekdays: number;
  weekends: number;
  hasDayRestrictedStops: boolean;
} {
  let weekdays = 0;
  let weekends = 0;
  let hasDayRestrictedStops = false;
  for (const entry of entries) {
    if (normalizeRoutineDays(entry.days_of_week) !== null) {
      hasDayRestrictedStops = true;
    }
    if (matchesRoutineDayFilter(entry.days_of_week, "weekdays")) weekdays += 1;
    if (matchesRoutineDayFilter(entry.days_of_week, "weekends")) weekends += 1;
  }
  return {
    all: entries.length,
    weekdays,
    weekends,
    hasDayRestrictedStops,
  };
}

/** Return the default days_of_week array when creating a new stop under a given filter. */
export function defaultDaysForRoutineFilter(filter: RoutineDayFilter): number[] | null {
  if (filter === "weekdays") return [...WEEKDAY_LIST];
  if (filter === "weekends") return [...WEEKEND_LIST];
  return null;
}

/** Seed a "custom" preset safely so switching to Custom while viewing Weekends stays visible. */
export function customPresetSeedDaysForFilter(
  filter: RoutineDayFilter,
  currentPreset?: RoutineDaysPreset
): number[] {
  if (filter === "weekends" || currentPreset === "weekends") {
    return [5];
  }
  return [0];
}

/** Return original entry indices that overlap yet are hidden by the active day filter. */
export function findHiddenRoutineOverlapIndices(
  entries: readonly RoutineEntry[],
  overlappingIndices: ReadonlySet<number>,
  filter: RoutineDayFilter
): number[] {
  if (filter === "all" || overlappingIndices.size === 0) return [];
  const hidden: number[] = [];
  for (const idx of overlappingIndices) {
    const entry = entries[idx];
    if (entry && !matchesRoutineDayFilter(entry.days_of_week, filter)) {
      hidden.push(idx);
    }
  }
  return hidden.sort((a, b) => a - b);
}

/** Return a compact day badge (`Wkdy`, `Wknd`, `Mon`, `Mon/Wed`) or null for Every Day. */
export function formatRoutineCompactDayBadge(
  days?: readonly number[] | null
): string | null {
  const preset = detectRoutineDaysPreset(days);
  if (preset === "every_day") return null;
  if (preset === "weekdays") return "Wkdy";
  if (preset === "weekends") return "Wknd";
  const norm = normalizeRoutineDays(days) ?? [];
  return norm.map((d) => ROUTINE_DAY_SHORT_LABELS[d]).join("/");
}

/** Check whether two routine entries collide on the same HH:MM and at least one shared day of week. */
export function routineEntriesOverlap(a: RoutineEntry, b: RoutineEntry): boolean {
  const ta = normalizeRoutineHhmm(a.target_time);
  const tb = normalizeRoutineHhmm(b.target_time);
  if (!ta || !tb || ta !== tb) return false;
  const da = normalizeRoutineDays(a.days_of_week) ?? [0, 1, 2, 3, 4, 5, 6];
  const db = new Set(normalizeRoutineDays(b.days_of_week) ?? [0, 1, 2, 3, 4, 5, 6]);
  return da.some((d) => db.has(d));
}

/** Return row indices that collide with another row on overlapping `(target_time, days_of_week)`. */
export function findRoutineScheduleOverlaps(entries: readonly RoutineEntry[]): Set<number> {
  const overlapping = new Set<number>();
  for (let i = 0; i < entries.length; i++) {
    for (let j = i + 1; j < entries.length; j++) {
      if (routineEntriesOverlap(entries[i], entries[j])) {
        overlapping.add(i);
        overlapping.add(j);
      }
    }
  }
  return overlapping;
}

/** Sort routine entries deterministically by `(hour, minute, earliestDay)`. */
export function sortRoutineEntriesWithDays(entries: readonly RoutineEntry[]): RoutineEntry[] {
  return entries.toSorted((a, b) => {
    const ma = parseRoutineTimeMinutes(a.target_time) ?? 0;
    const mb = parseRoutineTimeMinutes(b.target_time) ?? 0;
    if (ma !== mb) return ma - mb;
    const da = normalizeRoutineDays(a.days_of_week)?.[0] ?? -1;
    const db = normalizeRoutineDays(b.days_of_week)?.[0] ?? -1;
    return da - db;
  });
}

/** Format linger minutes into readable text (`Pass through`, `10m`, `1h 30m`, `24h`). */
export function formatLingerMinutes(minutes: number): string {
  const m = Math.max(0, Math.min(10080, Math.round(minutes || 0)));
  if (m === 0) return "Pass through";
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  const rem = m % 60;
  return rem === 0 ? `${h}h` : `${h}h ${rem}m`;
}

/** Parse user-typed linger input (`0`, `10m`, `1h 30m`, `01:30`, `24h`) into minutes `[0, 10080]`. */
export function parseLingerInput(raw: string): number | null {
  const trimmed = raw.trim().toLowerCase();
  if (!trimmed) return null;
  if (trimmed === "pass through" || trimmed === "none") return 0;
  const hhmm = /^(\d{1,3}):([0-5]\d)$/.exec(trimmed);
  if (hhmm) {
    return Math.max(0, Math.min(10080, Number(hhmm[1]) * 60 + Number(hhmm[2])));
  }
  const hm = /^(?:(\d{1,3})\s*h)?\s*(?:(\d{1,4})\s*m)?$/.exec(trimmed);
  if (hm && (hm[1] || hm[2])) {
    const mins = (hm[1] ? Number(hm[1]) * 60 : 0) + (hm[2] ? Number(hm[2]) : 0);
    return Math.max(0, Math.min(10080, mins));
  }
  const plain = Number(trimmed);
  if (Number.isFinite(plain) && plain >= 0) {
    return Math.max(0, Math.min(10080, Math.round(plain)));
  }
  return null;
}

/** Extract `RouteStop[]` from a MovementPlan (hydrating legacy `target_location_ids` + `dwell_minutes`). */
export function getRouteStopsFromPlan(plan: MovementPlan | null | undefined): RouteStop[] {
  if (!plan) return [];
  if (plan.route_stops && plan.route_stops.length > 0) {
    return plan.route_stops;
  }
  if (plan.target_location_ids.length > 0) {
    const fallbackDwell = Math.max(0, plan.dwell_minutes ?? 0);
    return plan.target_location_ids.map((location_id) => ({
      location_id,
      label: null,
      linger_minutes: fallbackDwell,
    }));
  }
  return [];
}

export function hasActiveRouteStops(plan: MovementPlan | null | undefined): boolean {
  return getRouteStopsFromPlan(plan).length > 0;
}

export function isPlanInPartyStatus(plan: MovementPlan | null | undefined): boolean {
  return Boolean(plan && PAUSED_IN_PARTY_STATUSES.includes(plan.status));
}

export function parseClockWeekdayIndex(worldTimestamp?: string | null): number | null {
  const dt = parseWorldTimestamp(worldTimestamp);
  if (!dt) return null;
  return (dt.getUTCDay() + 6) % 7;
}

export function formatWorldClockWithWeekday(worldTimestamp?: string | null): string {
  const dt = parseWorldTimestamp(worldTimestamp);
  if (!dt) return (worldTimestamp || "").trim() || "Custom calendar";
  const monDay = (dt.getUTCDay() + 6) % 7;
  const dayLabel = ROUTINE_DAY_SHORT_LABELS[monDay] ?? "";
  const hh = String(dt.getUTCHours()).padStart(2, "0");
  const mm = String(dt.getUTCMinutes()).padStart(2, "0");
  const datePart = `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}-${String(dt.getUTCDate()).padStart(2, "0")}`;
  return `${dayLabel} ${hh}:${mm} · ${datePart}`;
}

export function formatTravelMinutesCompact(minutes: number): string {
  if (!Number.isFinite(minutes) || minutes <= 0) return "0m";
  if (minutes < 1) return "< 1m";
  const rounded = Math.round(minutes);
  if (rounded < 60) return `${rounded}m`;
  const h = Math.floor(rounded / 60);
  const rem = rounded % 60;
  return rem === 0 ? `${h}h` : `${h}h ${rem}m`;
}

export interface RouteLegEstimate {
  reachable: boolean;
  travelMinutes: number;
  hops: number;
  pathLocationIds: string[];
}

export function computeRouteLegEstimate(params: {
  fromId: string | null | undefined;
  toId: string | null | undefined;
  edges: LocationEdge[];
  unlockLore: boolean;
  revealedEdgeIds?: string[];
  knownSecretLinks?: MovementLinkOverride[];
  bypassBlockedLinks?: MovementLinkOverride[];
  unitSpeedModifier?: number;
}): RouteLegEstimate {
  const { fromId, toId, edges, unlockLore, revealedEdgeIds, knownSecretLinks, bypassBlockedLinks, unitSpeedModifier } =
    params;
  if (!fromId || !toId) {
    return { reachable: false, travelMinutes: 0, hops: 0, pathLocationIds: [] };
  }
  if (fromId === toId) {
    return { reachable: true, travelMinutes: 0, hops: 0, pathLocationIds: [fromId] };
  }
  const { revealedIds, revealedPairs } = buildRevealedEdgeSetAndPairs(edges, revealedEdgeIds);
  const filteredEdges = unlockLore
    ? edges
    : edges.filter((edge) => isMovementEdgeRevealed(edge, revealedIds, revealedPairs));
  const res = computeShortestPathForPlan(fromId, toId, filteredEdges, {
    unitSpeedModifier: unitSpeedModifier ?? 1.0,
    knownSecretLinks: unlockLore ? knownSecretLinks : [],
    bypassBlockedLinks,
  });
  if (!res) {
    return { reachable: false, travelMinutes: 0, hops: 0, pathLocationIds: [] };
  }
  return {
    reachable: true,
    travelMinutes: res.minutes,
    hops: Math.max(0, res.waypoints.length - 1),
    pathLocationIds: res.waypoints,
  };
}

/** Find the party belonging to `characterId`, prioritizing any non-empty party. */
export function findCharacterParty(
  characterId: string,
  parties: readonly PartyRecord[]
): PartyRecord | null {
  return parties.find((p) => p.member_ids.includes(characterId)) ?? null;
}

/** Check whether an opt-in next-turn Route departure can be armed in the editor/proposal UI. */
export function isRouteDepartureEligible(params: {
  draftMode?: boolean;
  isPausedInParty?: boolean;
  existingPlan?: MovementPlan | null;
  currentLocationId?: string | null;
  playerLocationId?: string | null;
  routeStops: RouteStop[];
  edges: LocationEdge[];
  unlockLore: boolean;
  revealedEdgeIds?: string[];
  knownSecretLinks?: MovementLinkOverride[];
  bypassBlockedLinks?: MovementLinkOverride[];
  unitSpeedModifier?: number;
}): boolean {
  const {
    draftMode,
    isPausedInParty,
    existingPlan,
    currentLocationId,
    playerLocationId,
    routeStops,
    edges,
    unlockLore,
    revealedEdgeIds,
    knownSecretLinks,
    bypassBlockedLinks,
    unitSpeedModifier,
  } = params;
  if (draftMode || isPausedInParty || isPlanInPartyStatus(existingPlan) || existingPlan?.in_transit) {
    return false;
  }
  if (!currentLocationId || !playerLocationId || currentLocationId !== playerLocationId) {
    return false;
  }
  const visibleStops = routeStops.filter(
    (stop) => Boolean(stop.location_id) && !isSecretRoutineLocationId(stop.location_id)
  );
  if (visibleStops.length === 0) return false;
  if (
    visibleStops[0].location_id === currentLocationId &&
    (visibleStops[0].linger_minutes ?? 0) > 1e-9
  ) {
    return false;
  }
  const nextTargetId =
    visibleStops[0].location_id === currentLocationId
      ? visibleStops[1]?.location_id
      : visibleStops[0].location_id;
  if (!nextTargetId || nextTargetId === currentLocationId) return false;
  return computeRouteLegEstimate({
    fromId: currentLocationId,
    toId: nextTargetId,
    edges,
    unlockLore,
    revealedEdgeIds,
    knownSecretLinks,
    bypassBlockedLinks,
    unitSpeedModifier,
  }).reachable;
}

export const getRouteDepartureEventsFromTurn = (
  postTurn: PostTurnStateDelta | null | undefined
): MovementEvent[] =>
  (postTurn?.party_event_delta?.movement_events ?? []).filter(
    (ev) => ev.kind === "route_departure"
  );

/** Check whether an opt-in next-turn Route departure can be armed in GmMovementProposalCard. */
export function isGmProposalRouteDepartureEligible(params: {
  action: GmMovementPlanAction;
  unitKind: "party" | "character";
  unitId: string;
  parties: readonly PartyRecord[];
  characterStates: Record<string, CharacterStateSnapshot>;
  currentLocationId?: string | null;
  playerLocationId?: string | null;
  routeStops: RouteStop[];
  edges: LocationEdge[];
  unlockLore: boolean;
  revealedEdgeIds?: string[];
  unitSpeedModifier?: number;
}): boolean {
  const {
    action,
    unitKind,
    unitId,
    parties,
    characterStates,
    currentLocationId,
    playerLocationId,
    routeStops,
    edges,
    unlockLore,
    revealedEdgeIds,
    unitSpeedModifier,
  } = params;
  if (action !== "set") return false;
  const isPausedInParty =
    unitKind === "character" && parties.some((p) => p.member_ids.includes(unitId));
  const existingPlan =
    unitKind === "party"
      ? parties.find((p) => p.id === unitId)?.movement_plan ?? null
      : characterStates[unitId]?.movement_plan ?? null;
  return isRouteDepartureEligible({
    isPausedInParty,
    existingPlan,
    currentLocationId,
    playerLocationId,
    routeStops,
    edges,
    unlockLore,
    revealedEdgeIds,
    knownSecretLinks: [],
    bypassBlockedLinks: [],
    unitSpeedModifier,
  });
}

export type PassagePairSelectionState =
  | "none"
  | "both"
  | "forward_only"
  | "reverse_only";

export interface PassageOverrideGroup {
  key: string;
  forward: LocationEdge;
  reverse: LocationEdge | null;
}

function overrideCoversDirection(
  ov: MovementLinkOverride,
  fromId: string,
  toId: string
): boolean {
  if (ov.from_location_id === fromId && ov.to_location_id === toId) {
    return true;
  }
  return (
    ov.bidirectional !== false &&
    ov.from_location_id === toId &&
    ov.to_location_id === fromId
  );
}

function overrideTouchesPair(
  ov: MovementLinkOverride,
  aId: string,
  bId: string
): boolean {
  return (
    (ov.from_location_id === aId && ov.to_location_id === bId) ||
    (ov.from_location_id === bId && ov.to_location_id === aId)
  );
}

/**
 * Deduplicate identical directed edges within a section, then pair reciprocal
 * `(A -> B)` + `(B -> A)` edges into a single group ordered by first appearance.
 */
export function groupPassageOverridePairs(
  edges: readonly LocationEdge[]
): PassageOverrideGroup[] {
  const uniqueDirected: LocationEdge[] = [];
  const seenDirected = new Set<string>();
  for (const edge of edges) {
    const dirKey = `${edge.from_location_id}->${edge.to_location_id}`;
    if (seenDirected.has(dirKey)) continue;
    seenDirected.add(dirKey);
    uniqueDirected.push(edge);
  }

  const edgeByDir = new Map<string, LocationEdge>();
  for (const edge of uniqueDirected) {
    edgeByDir.set(`${edge.from_location_id}->${edge.to_location_id}`, edge);
  }

  const groups: PassageOverrideGroup[] = [];
  const consumedPairs = new Set<string>();
  for (const edge of uniqueDirected) {
    const [a, b] =
      edge.from_location_id < edge.to_location_id
        ? [edge.from_location_id, edge.to_location_id]
        : [edge.to_location_id, edge.from_location_id];
    const pairKey = `${a}::${b}`;
    if (consumedPairs.has(pairKey)) continue;
    consumedPairs.add(pairKey);

    const reverse =
      edgeByDir.get(`${edge.to_location_id}->${edge.from_location_id}`) ?? null;
    groups.push({
      key: pairKey,
      forward: edge,
      reverse,
    });
  }
  return groups;
}

/** Return pair selection state treating `bidirectional !== false` as covering both directions. */
export function getPassagePairSelectionState(
  list: readonly MovementLinkOverride[],
  forward: LocationEdge,
  reverse: LocationEdge | null
): PassagePairSelectionState {
  const hasForward = list.some((ov) =>
    overrideCoversDirection(ov, forward.from_location_id, forward.to_location_id)
  );
  if (!reverse) {
    return hasForward ? "both" : "none";
  }
  const hasReverse = list.some((ov) =>
    overrideCoversDirection(ov, reverse.from_location_id, reverse.to_location_id)
  );
  if (hasForward && hasReverse) return "both";
  if (hasForward) return "forward_only";
  if (hasReverse) return "reverse_only";
  return "none";
}

/**
 * Toggle an entire passage pair (`none` / partial -> normalized `bidirectional: true`;
 * `both` -> cleared), or toggle a single one-way eligible edge cleanly.
 */
export function togglePassagePairOverride(
  list: readonly MovementLinkOverride[],
  forward: LocationEdge,
  reverse: LocationEdge | null
): MovementLinkOverride[] {
  const aId = forward.from_location_id;
  const bId = forward.to_location_id;
  const state = getPassagePairSelectionState(list, forward, reverse);

  if (!reverse) {
    return togglePassageDirectionOverride(list, aId, bId, false);
  }

  const withoutPair = list.filter((ov) => !overrideTouchesPair(ov, aId, bId));
  if (state === "both") {
    return withoutPair;
  }
  return [
    ...withoutPair,
    {
      from_location_id: aId,
      to_location_id: bId,
      bidirectional: true,
    },
  ];
}

/**
 * Toggle one directed passage (`fromId -> toId`), splitting any `bidirectional: true`
 * entry when unchecking one direction and normalizing complementary `bidirectional: false`
 * pairs back into a single `bidirectional: true` entry.
 */
export function togglePassageDirectionOverride(
  list: readonly MovementLinkOverride[],
  fromId: string,
  toId: string,
  hasReciprocal: boolean,
  preferredFromId?: string,
  preferredToId?: string
): MovementLinkOverride[] {
  const hadForward = list.some((ov) => overrideCoversDirection(ov, fromId, toId));
  const hadReverse = list.some((ov) => overrideCoversDirection(ov, toId, fromId));

  const nextForward = !hadForward;
  const nextReverse = hadReverse;
  const existingPair = list.find((ov) => overrideTouchesPair(ov, fromId, toId));
  const withoutPair = list.filter((ov) => !overrideTouchesPair(ov, fromId, toId));

  if (nextForward && nextReverse && hasReciprocal) {
    return [
      ...withoutPair,
      {
        from_location_id: preferredFromId ?? existingPair?.from_location_id ?? fromId,
        to_location_id: preferredToId ?? existingPair?.to_location_id ?? toId,
        bidirectional: true,
      },
    ];
  }

  const additions: MovementLinkOverride[] = [];
  if (nextForward) {
    additions.push({
      from_location_id: fromId,
      to_location_id: toId,
      bidirectional: false,
    });
  }
  if (nextReverse) {
    additions.push({
      from_location_id: toId,
      to_location_id: fromId,
      bidirectional: false,
    });
  }
  return [...withoutPair, ...additions];
}

/** Toggle a bidirectional link override (`known_secret_links` or `bypass_blocked_links`) for an edge. */
export function toggleMovementLinkOverride(
  list: MovementLinkOverride[],
  edge: LocationEdge
): MovementLinkOverride[] {
  const exists = list.some((ov) =>
    overrideCoversDirection(ov, edge.from_location_id, edge.to_location_id)
  );
  if (exists) {
    return list.filter(
      (ov) => !overrideCoversDirection(ov, edge.from_location_id, edge.to_location_id)
    );
  }
  return [
    ...list,
    { from_location_id: edge.from_location_id, to_location_id: edge.to_location_id, bidirectional: true },
  ];
}

function overrideMatchesEdge(
  fromId: string,
  toId: string,
  overrides: readonly MovementLinkOverride[]
): boolean {
  return overrides.some((ov) => overrideCoversDirection(ov, fromId, toId));
}

/**
 * Compute location IDs reachable from `startLocationId` without traversing unrevealed secret edges.
 * Optionally expands across `knownSecretLinks` (and respects `bypassBlockedLinks` when `requireTraversable` is set).
 */
export function computeNonSecretReachableLocationIds(
  locations: readonly LocationNode[],
  edges: readonly LocationEdge[],
  startLocationId?: string | null,
  options?: {
    knownSecretLinks?: readonly MovementLinkOverride[];
    bypassBlockedLinks?: readonly MovementLinkOverride[];
    requireTraversable?: boolean;
  }
): Set<string> {
  const validIds = new Set(locations.map((l) => l.id));
  const reachable = new Set<string>();
  const resolvedStart =
    startLocationId && validIds.has(startLocationId)
      ? startLocationId
      : (locations.find((l) => l.is_starting_location) ?? locations[0])?.id;
  if (!resolvedStart) return reachable;

  const knownSecret = options?.knownSecretLinks ?? [];
  const bypassBlocked = options?.bypassBlockedLinks ?? [];
  const requireTraversable = Boolean(options?.requireTraversable);
  const adj = new Map<string, string[]>();
  for (const edge of edges) {
    if (!validIds.has(edge.from_location_id) || !validIds.has(edge.to_location_id)) {
      continue;
    }
    if (
      requireTraversable &&
      edge.is_blocked &&
      !overrideMatchesEdge(edge.from_location_id, edge.to_location_id, bypassBlocked)
    ) {
      continue;
    }
    if (
      edge.is_secret &&
      !overrideMatchesEdge(edge.from_location_id, edge.to_location_id, knownSecret)
    ) {
      continue;
    }
    const list = adj.get(edge.from_location_id);
    if (list) list.push(edge.to_location_id);
    else adj.set(edge.from_location_id, [edge.to_location_id]);
  }

  reachable.add(resolvedStart);
  const queue: string[] = [resolvedStart];
  while (queue.length > 0) {
    const cur = queue.shift()!;
    for (const nxt of adj.get(cur) ?? []) {
      if (!reachable.has(nxt)) {
        reachable.add(nxt);
        queue.push(nxt);
      }
    }
  }
  return reachable;
}
