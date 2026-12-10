import {
  SECRET_ROUTINE_LOCATION_SENTINEL,
  type CharacterRecord,
  type RoutineEntry,
  type WorldRecord,
} from "../../types";
import { normalizeRoutineHhmm } from "../../utils/movementHelpers";
import {
  normalizeRoutineDays,
  findRoutineScheduleOverlaps,
  sortRoutineEntriesWithDays,
  computeNonSecretReachableLocationIds,
} from "../../utils/scheduleHelpers";
import { hasInvalidRoutineTimes, isWorldClockParseable } from "../../utils/movementHelpers";
import type { DraftStartingNpcParty, DraftStartingRoutine } from "../newCampaignHelpers";

export interface MaskedStep3RoutineDisplay {
  displayEntries: RoutineEntry[];
  hasMaskedStops: boolean;
}

/**
 * Resolve a character's pre-populated default routine for `world` when eligible,
 * returning null if unlinked, cross-world, or routines are unsupported.
 */
export function resolveCharacterDefaultRoutine(
  char: CharacterRecord | undefined,
  world: WorldRecord | null | undefined,
  routinesSupported: boolean
): DraftStartingRoutine | null {
  if (!routinesSupported || !char || !world || char.world_id !== world.id) {
    return null;
  }
  const raw = char.default_routine;
  if (!raw || !raw.routine_entries || raw.routine_entries.length === 0) {
    return null;
  }
  const worldLocIds = new Set(world.locations.map((l) => l.id));
  const cleaned: RoutineEntry[] = [];
  for (const e of raw.routine_entries) {
    const normTime = normalizeRoutineHhmm(e.target_time);
    if (!normTime || !e.location_id || !worldLocIds.has(e.location_id)) continue;
    const normDays = normalizeRoutineDays(e.days_of_week);
    cleaned.push({
      target_time: normTime,
      location_id: e.location_id,
      label: e.label?.trim() || null,
      ...(e.days_of_week !== undefined ? { days_of_week: normDays } : {}),
    });
  }
  if (cleaned.length === 0) return null;
  const speedNum = Number(raw.unit_speed_modifier);
  const unitSpeed = Number.isFinite(speedNum)
    ? Math.max(0.25, Math.min(10, speedNum))
    : 1.0;
  return {
    routine_entries: sortRoutineEntriesWithDays(cleaned),
    unit_speed_modifier: unitSpeed,
    inherit_default_link_overrides: true,
  };
}

/**
 * Resolve the effective solo routine in Step 3 from explicit override (`null` = cleared,
 * `DraftStartingRoutine` = custom/edited, `undefined` = inherit template default).
 */
export function resolveEffectiveSoloRoutine(
  char: CharacterRecord | undefined,
  world: WorldRecord | null | undefined,
  routinesSupported: boolean,
  override: DraftStartingRoutine | null | undefined
): DraftStartingRoutine | null {
  if (override === null) return null;
  if (override !== undefined) return override;
  return resolveCharacterDefaultRoutine(char, world, routinesSupported);
}

/**
 * Convert a Step 3 solo routine into display entries where stops outside `nonSecretReachableIds`
 * are masked as `SECRET_ROUTINE_LOCATION_SENTINEL` with hidden labels.
 */
export function buildMaskedStep3RoutineDisplay(
  routine: DraftStartingRoutine | null | undefined,
  nonSecretReachableIds: ReadonlySet<string>
): MaskedStep3RoutineDisplay {
  const actual = routine?.routine_entries ?? [];
  if (actual.length === 0) {
    return { displayEntries: [], hasMaskedStops: false };
  }
  let hasMaskedStops = false;
  const displayEntries = actual.map((entry) => {
    if (nonSecretReachableIds.has(entry.location_id)) {
      return entry;
    }
    hasMaskedStops = true;
    return {
      target_time: entry.target_time,
      location_id: SECRET_ROUTINE_LOCATION_SENTINEL,
      label: null,
      ...(entry.days_of_week !== undefined ? { days_of_week: entry.days_of_week } : {}),
    };
  });
  return { displayEntries, hasMaskedStops };
}

function sameDaysKey(a?: number[] | null, b?: number[] | null): string {
  const normA = normalizeRoutineDays(a);
  const normB = normalizeRoutineDays(b);
  return `${normA ? normA.join(",") : "all"}|${normB ? normB.join(",") : "all"}`;
}

/**
 * Merge edits made in `RoutineStopsEditor` back onto the actual Step 3 entries,
 * preserving untouched masked secret stops unless explicitly deleted.
 */
export function mergeEditedStep3RoutineEntries(
  prevActualEntries: readonly RoutineEntry[],
  nextDisplayEntries: readonly RoutineEntry[],
  nonSecretReachableIds: ReadonlySet<string>
): RoutineEntry[] {
  const prevSecretPool = prevActualEntries.filter(
    (e) => e.location_id !== SECRET_ROUTINE_LOCATION_SENTINEL && !nonSecretReachableIds.has(e.location_id)
  );
  const usedSecretIndices = new Set<number>();
  const merged: RoutineEntry[] = [];

  for (const disp of nextDisplayEntries) {
    if (disp.location_id !== SECRET_ROUTINE_LOCATION_SENTINEL) {
      merged.push(disp);
      continue;
    }
    const dispTime = normalizeRoutineHhmm(disp.target_time) ?? disp.target_time;
    const dispDays = normalizeRoutineDays(disp.days_of_week);
    let matchedIdx = prevSecretPool.findIndex((cand, idx) => {
      if (usedSecretIndices.has(idx)) return false;
      const candTime = normalizeRoutineHhmm(cand.target_time) ?? cand.target_time;
      const candDays = normalizeRoutineDays(cand.days_of_week);
      return (
        candTime === dispTime &&
        sameDaysKey(candDays, dispDays).split("|")[0] ===
          sameDaysKey(dispDays, candDays).split("|")[0]
      );
    });
    if (matchedIdx < 0) {
      matchedIdx = prevSecretPool.findIndex((_, idx) => !usedSecretIndices.has(idx));
    }
    if (matchedIdx >= 0) {
      usedSecretIndices.add(matchedIdx);
      merged.push(prevSecretPool[matchedIdx]);
    }
  }

  return merged;
}

/**
 * Build per-character allowed location ID sets for Step 3 payload sanitization
 * (`nonSecretReachableIds` unioned with the character's authored default stops on matching world).
 */
export function buildSoloAllowedRoutineLocIds(
  characters: readonly CharacterRecord[],
  world: WorldRecord | null | undefined,
  nonSecretReachableIds: ReadonlySet<string>
): Map<string, Set<string>> {
  const map = new Map<string, Set<string>>();
  for (const ch of characters) {
    const allowed = new Set<string>(nonSecretReachableIds);
    if (world && ch.world_id === world.id && ch.default_routine?.routine_entries) {
      for (const e of ch.default_routine.routine_entries) {
        if (e.location_id) allowed.add(e.location_id);
      }
    }
    map.set(ch.id, allowed);
  }
  return map;
}

/**
 * Compute Turn-0 non-secret reachable locations and routine capability flag for Step 3.
 */
export function computeStep3WorldRoutineState(
  world: WorldRecord | null | undefined,
  startLocId: string
): {
  nonSecretReachableIds: Set<string>;
  nonSecretReachableLocations: WorldRecord["locations"];
  canConfigureStartingRoutines: boolean;
} {
  const nonSecretReachableIds = world
    ? computeNonSecretReachableLocationIds(world.locations, world.edges, startLocId)
    : new Set<string>();
  const nonSecretReachableLocations = (world?.locations ?? []).filter((l) =>
    nonSecretReachableIds.has(l.id)
  );
  const canConfigureStartingRoutines =
    isWorldClockParseable(world?.global_rules?.starting_timestamp) &&
    nonSecretReachableLocations.length >= 2;
  return {
    nonSecretReachableIds,
    nonSecretReachableLocations,
    canConfigureStartingRoutines,
  };
}

/**
 * Resolve effective solo routines map across all solo characters.
 */
export function resolveAllEffectiveSoloRoutines(
  soloCharacters: readonly CharacterRecord[],
  world: WorldRecord | null | undefined,
  routinesSupported: boolean,
  overrides: Record<string, DraftStartingRoutine | null>
): Record<string, DraftStartingRoutine> {
  const out: Record<string, DraftStartingRoutine> = {};
  for (const ch of soloCharacters) {
    const eff = resolveEffectiveSoloRoutine(ch, world, routinesSupported, overrides[ch.id]);
    if (eff) out[ch.id] = eff;
  }
  return out;
}

/**
 * Check whether any active Step 3 routine has invalid times or schedule overlaps.
 */
export function hasAnyInvalidStep3DraftRoutine(params: {
  canConfigureStartingRoutines: boolean;
  showNpcBuilder: boolean;
  npcBuilderRoutine: DraftStartingRoutine | null;
  draftNpcParties: readonly DraftStartingNpcParty[];
  effectiveSoloRoutines: Record<string, DraftStartingRoutine>;
}): boolean {
  if (!params.canConfigureStartingRoutines) return false;
  const isBroken = (r?: DraftStartingRoutine | null) =>
    Boolean(
      r &&
        r.routine_entries.length > 0 &&
        (findRoutineScheduleOverlaps(r.routine_entries).size > 0 ||
          hasInvalidRoutineTimes(r.routine_entries))
    );
  if (params.showNpcBuilder && isBroken(params.npcBuilderRoutine)) return true;
  if (params.draftNpcParties.some((p) => isBroken(p.routine))) return true;
  return Object.values(params.effectiveSoloRoutines).some((r) => isBroken(r));
}

/**
 * Sanitize and sort AI-suggested routine entries against `nonSecretReachableIds` while preserving `days_of_week`.
 */
export function parseSuggestedStep3Routine(
  entries: readonly RoutineEntry[] | undefined,
  nonSecretReachableIds: ReadonlySet<string>
): RoutineEntry[] {
  const cleaned: RoutineEntry[] = [];
  for (const e of entries ?? []) {
    const normTime = normalizeRoutineHhmm(e.target_time);
    if (!normTime || !nonSecretReachableIds.has(e.location_id)) continue;
    const normDays = normalizeRoutineDays(e.days_of_week);
    cleaned.push({
      target_time: normTime,
      location_id: e.location_id,
      label: e.label ?? null,
      ...(e.days_of_week !== undefined ? { days_of_week: normDays } : {}),
    });
  }
  return sortRoutineEntriesWithDays(cleaned);
}
