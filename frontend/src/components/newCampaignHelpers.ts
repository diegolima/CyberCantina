import type {
  CharacterRecord,
  LocationNode,
  RoutineEntry,
  StartingNpcPartySpec,
  StartingRoutineSpec,
  WorldRecord,
} from "../types";
import {
  isWorldClockParseable,
  normalizeRoutineHhmm,
} from "../utils/movementHelpers";
import {
  computeNonSecretReachableLocationIds,
  normalizeRoutineDays,
  routineEntriesOverlap,
  sortRoutineEntriesWithDays,
} from "../utils/scheduleHelpers";

export interface DraftStartingRoutine {
  routine_entries: RoutineEntry[];
  unit_speed_modifier: number;
  inherit_default_link_overrides?: boolean;
}

export interface DraftStartingNpcParty {
  id: string;
  member_ids: string[];
  location_id: string;
  leader_id: string;
  name: string;
  shared_goal: string;
  routine?: DraftStartingRoutine | null;
}

export function sanitizeDraftRoutine(
  routine: DraftStartingRoutine | null | undefined,
  allowedLocIds: ReadonlySet<string>
): StartingRoutineSpec | null {
  if (!routine || !routine.routine_entries || routine.routine_entries.length === 0) {
    return null;
  }
  const cleanEntries: RoutineEntry[] = [];
  for (const e of routine.routine_entries) {
    const normTime = normalizeRoutineHhmm(e.target_time);
    if (!normTime || !e.location_id || !allowedLocIds.has(e.location_id)) continue;
    const normDays = normalizeRoutineDays(e.days_of_week);
    cleanEntries.push({
      target_time: normTime,
      location_id: e.location_id,
      label: e.label?.trim() || null,
      ...(e.days_of_week !== undefined ? { days_of_week: normDays } : {}),
    });
  }
  if (cleanEntries.length === 0) return null;
  const nonOverlapping: RoutineEntry[] = [];
  for (const e of sortRoutineEntriesWithDays(cleanEntries)) {
    if (nonOverlapping.some((prev) => routineEntriesOverlap(prev, e))) continue;
    nonOverlapping.push(e);
  }
  if (nonOverlapping.length === 0) {
    return null;
  }
  const speed = Number.isFinite(routine.unit_speed_modifier)
    ? Math.max(0.25, Math.min(10, routine.unit_speed_modifier))
    : 1.0;
  return {
    routine_entries: nonOverlapping,
    unit_speed_modifier: speed,
    ...(routine.inherit_default_link_overrides ? { inherit_default_link_overrides: true } : {}),
  };
}

export function getPlayerStartingLocation(
  world?: WorldRecord | null
): LocationNode | undefined {
  if (!world || world.locations.length === 0) return undefined;
  return (
    world.locations.find((l) => l.is_starting_location) ?? world.locations[0]
  );
}

export function getCharacterStartingLocations(
  world?: WorldRecord | null
): LocationNode[] {
  if (!world) return [];
  const startId = getPlayerStartingLocation(world)?.id;
  return world.locations.filter(
    (l) => Boolean(l.is_character_starting_location) && !l.is_starting_location && l.id !== startId
  );
}

export function resolveCharacterDefaultLocationId(
  char: CharacterRecord | undefined,
  world?: WorldRecord | null,
  charStartingLocs?: readonly LocationNode[]
): string {
  if (!char || !world || !char.default_starting_location_id) return "";
  if (char.world_id !== world.id) return "";
  const validStarts = charStartingLocs ?? getCharacterStartingLocations(world);
  return validStarts.some((l) => l.id === char.default_starting_location_id)
    ? char.default_starting_location_id
    : "";
}

export function resolveSharedDefaultLocationId(
  memberChars: readonly CharacterRecord[],
  world?: WorldRecord | null,
  charStartingLocs?: readonly LocationNode[]
): string {
  if (memberChars.length < 2 || !world) return "";
  const validStarts = charStartingLocs ?? getCharacterStartingLocations(world);
  const firstDefault = resolveCharacterDefaultLocationId(
    memberChars[0],
    world,
    validStarts
  );
  if (!firstDefault) return "";
  return memberChars.every(
    (c) =>
      resolveCharacterDefaultLocationId(c, world, validStarts) === firstDefault
  )
    ? firstDefault
    : "";
}

export function reconcileStateOnWorldChange(params: {
  world?: WorldRecord | null;
  charLocationMap: Record<string, string>;
  draftNpcParties: readonly DraftStartingNpcParty[];
  charRoutines?: Record<string, DraftStartingRoutine>;
  characters?: readonly CharacterRecord[];
}): {
  charLocationMap: Record<string, string>;
  draftNpcParties: DraftStartingNpcParty[];
  charRoutines: Record<string, DraftStartingRoutine>;
} {
  const startLocId = getPlayerStartingLocation(params.world)?.id ?? "";
  const charStartLocs = getCharacterStartingLocations(params.world);
  const spawnPoolIds = new Set<string>(
    [startLocId, ...charStartLocs.map((l) => l.id)].filter(Boolean)
  );
  const nonSecretReachableIds = params.world
    ? computeNonSecretReachableLocationIds(
        params.world.locations,
        params.world.edges,
        startLocId
      )
    : new Set<string>();
  const charById = new Map<string, CharacterRecord>();
  for (const c of params.characters ?? []) charById.set(c.id, c);
  const routinesSupported =
    isWorldClockParseable(params.world?.global_rules?.starting_timestamp) &&
    nonSecretReachableIds.size >= 2;

  const nextLocMap: Record<string, string> = {};
  for (const [cid, lid] of Object.entries(params.charLocationMap)) {
    const defaultTarget =
      resolveCharacterDefaultLocationId(
        charById.get(cid),
        params.world,
        charStartLocs
      ) || startLocId;
    if (lid && spawnPoolIds.has(lid) && lid !== defaultTarget) {
      nextLocMap[cid] = lid;
    }
  }

  const nextParties = params.draftNpcParties.map((party) => {
    const cleanRoutine = routinesSupported
      ? sanitizeDraftRoutine(party.routine, nonSecretReachableIds)
      : null;
    return {
      ...party,
      location_id:
        party.location_id && spawnPoolIds.has(party.location_id)
          ? party.location_id
          : startLocId,
      routine: cleanRoutine
        ? {
            routine_entries: cleanRoutine.routine_entries,
            unit_speed_modifier: cleanRoutine.unit_speed_modifier ?? 1.0,
          }
        : null,
    };
  });

  const nextCharRoutines: Record<string, DraftStartingRoutine> = {};
  if (routinesSupported && params.charRoutines) {
    for (const [cid, spec] of Object.entries(params.charRoutines)) {
      const cleaned = sanitizeDraftRoutine(spec, nonSecretReachableIds);
      if (cleaned) {
        nextCharRoutines[cid] = {
          routine_entries: cleaned.routine_entries,
          unit_speed_modifier: cleaned.unit_speed_modifier ?? 1.0,
          ...(cleaned.inherit_default_link_overrides ? { inherit_default_link_overrides: true } : {}),
        };
      }
    }
  }

  return {
    charLocationMap: nextLocMap,
    draftNpcParties: nextParties,
    charRoutines: nextCharRoutines,
  };
}

export function reconcileStateOnCharDeselect(params: {
  charId: string;
  startInPartyIds: readonly string[];
  charLocationMap: Record<string, string>;
  draftNpcParties: readonly DraftStartingNpcParty[];
  charRoutines?: Record<string, DraftStartingRoutine>;
}): {
  startInPartyIds: string[];
  charLocationMap: Record<string, string>;
  draftNpcParties: DraftStartingNpcParty[];
  charRoutines: Record<string, DraftStartingRoutine>;
} {
  const nextStartInParty = params.startInPartyIds.filter(
    (id) => id !== params.charId
  );
  const nextLocMap = { ...params.charLocationMap };
  delete nextLocMap[params.charId];

  const nextCharRoutines = { ...(params.charRoutines ?? {}) };
  delete nextCharRoutines[params.charId];

  const nextParties: DraftStartingNpcParty[] = [];
  for (const party of params.draftNpcParties) {
    const remaining = party.member_ids.filter((id) => id !== params.charId);
    if (remaining.length < 2) continue;
    const nextLeader = remaining.includes(party.leader_id)
      ? party.leader_id
      : remaining[0];
    nextParties.push({
      ...party,
      member_ids: remaining,
      leader_id: nextLeader,
    });
  }

  return {
    startInPartyIds: nextStartInParty,
    charLocationMap: nextLocMap,
    draftNpcParties: nextParties,
    charRoutines: nextCharRoutines,
  };
}

export function reconcileNpcBuilderOnAssignToPlayerParty(params: {
  charId: string;
  npcBuilderMemberIds: readonly string[];
  npcBuilderLeaderId: string;
}): {
  npcBuilderMemberIds: string[];
  npcBuilderLeaderId: string;
} {
  const nextMembers = params.npcBuilderMemberIds.filter(
    (id) => id !== params.charId
  );
  const nextLeader = nextMembers.includes(params.npcBuilderLeaderId)
    ? params.npcBuilderLeaderId
    : nextMembers[0] ?? "";
  return {
    npcBuilderMemberIds: nextMembers,
    npcBuilderLeaderId: nextLeader,
  };
}

export function sanitizeDraftNpcParties(params: {
  draftNpcParties: readonly DraftStartingNpcParty[];
  validCharIds: ReadonlySet<string>;
  excludedCharIds: ReadonlySet<string>;
  allowedLocIds?: ReadonlySet<string>;
  fallbackLocId: string;
}): DraftStartingNpcParty[] {
  const claimed = new Set<string>(params.excludedCharIds);
  const sanitized: DraftStartingNpcParty[] = [];
  for (const party of params.draftNpcParties) {
    const cleanMembers: string[] = [];
    for (const mid of party.member_ids) {
      if (params.validCharIds.has(mid) && !claimed.has(mid) && !cleanMembers.includes(mid)) {
        cleanMembers.push(mid);
      }
    }
    if (cleanMembers.length < 2) continue;
    for (const mid of cleanMembers) claimed.add(mid);
    const cleanLeader = cleanMembers.includes(party.leader_id)
      ? party.leader_id
      : cleanMembers[0];
    const locValid =
      Boolean(party.location_id) &&
      (!params.allowedLocIds || params.allowedLocIds.has(party.location_id));
    sanitized.push({
      ...party,
      member_ids: cleanMembers,
      leader_id: cleanLeader,
      location_id: locValid ? party.location_id : params.fallbackLocId,
    });
  }
  return sanitized;
}

export function resolveCharacterEffectiveLocations(params: {
  selectedCharIds: readonly string[];
  startLocId: string;
  startInPartyIds: readonly string[];
  draftNpcParties: readonly DraftStartingNpcParty[];
  charLocationMap: Record<string, string>;
  selectedCharacters?: readonly CharacterRecord[];
  selectedWorld?: WorldRecord | null;
}): Record<string, string> {
  const playerPartySet = new Set(params.startInPartyIds);
  const npcPartyLocByMember = new Map<string, string>();
  for (const party of params.draftNpcParties) {
    const loc = party.location_id || params.startLocId;
    for (const mid of party.member_ids) {
      npcPartyLocByMember.set(mid, loc);
    }
  }
  const charById = new Map<string, CharacterRecord>();
  for (const c of params.selectedCharacters ?? []) charById.set(c.id, c);
  const charStartLocs = getCharacterStartingLocations(params.selectedWorld);

  const resolved: Record<string, string> = {};
  for (const cid of params.selectedCharIds) {
    if (playerPartySet.has(cid)) {
      resolved[cid] = params.startLocId;
    } else if (npcPartyLocByMember.has(cid)) {
      resolved[cid] = npcPartyLocByMember.get(cid)!;
    } else if (Object.prototype.hasOwnProperty.call(params.charLocationMap, cid)) {
      resolved[cid] = params.charLocationMap[cid] || params.startLocId;
    } else {
      const charDefault = resolveCharacterDefaultLocationId(
        charById.get(cid),
        params.selectedWorld,
        charStartLocs
      );
      resolved[cid] = charDefault || params.startLocId;
    }
  }
  return resolved;
}

export function getCoLocatedCharacters(
  selectedCharacters: readonly CharacterRecord[],
  effectiveLocations: Record<string, string>,
  startLocId: string
): CharacterRecord[] {
  return selectedCharacters.filter(
    (c) => (effectiveLocations[c.id] || startLocId) === startLocId
  );
}

export function reconcileOpeningFocus(params: {
  currentFocus: "world" | "character";
  currentFocusCharId: string;
  coLocatedCharacters: readonly CharacterRecord[];
}): {
  startFocus: "world" | "character";
  focusCharId: string;
} {
  if (params.coLocatedCharacters.length === 0) {
    return { startFocus: "world", focusCharId: "" };
  }
  const hasCurrent = params.coLocatedCharacters.some(
    (c) => c.id === params.currentFocusCharId
  );
  return {
    startFocus: params.currentFocus,
    focusCharId: hasCurrent
      ? params.currentFocusCharId
      : params.coLocatedCharacters[0].id,
  };
}

export function toStartingNpcPartyPayload(
  draftNpcParties: readonly DraftStartingNpcParty[],
  allowedLocIds?: ReadonlySet<string>,
  routinesSupported = false
): StartingNpcPartySpec[] {
  return draftNpcParties
    .filter((p) => p.member_ids.length >= 2)
    .map((p) => {
      const cleanRoutine =
        routinesSupported && allowedLocIds && p.routine
          ? sanitizeDraftRoutine(p.routine, allowedLocIds)
          : null;
      return {
        member_ids: [...p.member_ids],
        location_id: p.location_id || null,
        leader_id: p.leader_id || p.member_ids[0],
        name: p.name.trim() || null,
        shared_goal: p.shared_goal.trim() || null,
        ...(cleanRoutine ? { routine: cleanRoutine } : {}),
      };
    });
}

export function toCharacterRoutinesPayload(params: {
  charRoutines: Record<string, DraftStartingRoutine>;
  soloCharIds: ReadonlySet<string>;
  allowedLocIds: ReadonlySet<string>;
  allowedLocIdsByChar?: ReadonlyMap<string, ReadonlySet<string>>;
  routinesSupported: boolean;
}): Record<string, StartingRoutineSpec> | undefined {
  if (!params.routinesSupported) return undefined;
  const out: Record<string, StartingRoutineSpec> = {};
  for (const [cid, draft] of Object.entries(params.charRoutines)) {
    if (!params.soloCharIds.has(cid)) continue;
    const charAllowed = params.allowedLocIdsByChar?.get(cid) ?? params.allowedLocIds;
    const cleaned = sanitizeDraftRoutine(draft, charAllowed);
    if (cleaned) out[cid] = cleaned;
  }
  return Object.keys(out).length > 0 ? out : undefined;
}

export function createDraftNpcPartyId(seq: number, nowMs: number = Date.now()): string {
  const safeSeq = Number.isInteger(seq) && seq > 0 ? seq : 1;
  const safeNow = Number.isFinite(nowMs) ? Math.trunc(nowMs) : Date.now();
  return `draft_npc_${safeNow}_${safeSeq}`;
}
