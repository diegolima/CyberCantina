import {
  isPlanPausedInParty,
  type AppointmentEntry,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type PartyRecord,
  type RouteStop,
  type RoutineEntry,
  type ScheduleCopySource,
  type ScheduleCopySourcePlan,
} from "../types";
import {
  isControlledActorId,
  isControlledParty,
  type PovActorContext,
} from "./actorIdentity";
import {
  sanitizeImportedAppointment,
} from "./appointmentAttendeeHelpers";
import {
  MAX_APPOINTMENTS_PER_UNIT,
  sortAppointments,
} from "./appointmentHelpers";
import {
  formatUtcTimestamp,
  isSecretRoutineLocationId,
  normalizeRoutineHhmm,
  parseWorldTimestamp,
} from "./movementHelpers";
import {
  normalizeRoutineDays,
  sortRoutineEntriesWithDays,
} from "./scheduleHelpers";

export interface EligibleRoutineSource {
  sourceKey: string;
  unitKind: "solo" | "party";
  unitId: string;
  unitName: string;
  isPausedInParty: boolean;
  entries: RoutineEntry[];
  omittedCount: number;
  summary: string;
}

export interface EligibleRouteSource {
  sourceKey: string;
  unitKind: "solo" | "party";
  unitId: string;
  unitName: string;
  isPausedInParty: boolean;
  stops: RouteStop[];
  loop: boolean;
  omittedCount: number;
  summary: string;
}

export interface EligibleAppointmentOption {
  appointment: AppointmentEntry;
  canonicalTimestamp: string;
  alreadyScheduled: boolean;
  locationName: string;
}

export interface EligibleAppointmentSource {
  sourceKey: string;
  unitKind: "solo" | "party";
  unitId: string;
  unitName: string;
  isPausedInParty: boolean;
  options: EligibleAppointmentOption[];
  importableCount: number;
  omittedHiddenOrPastCount: number;
}

export interface EligibleAppointmentsResult {
  sources: EligibleAppointmentSource[];
  totalImportableCount: number;
}

let importIdSeq = 0;

function makeSourceKey(unitKind: "solo" | "party", unitId: string): string {
  return `${unitKind}:${unitId}`;
}

function isVisibleLocation(
  locationId: string | null | undefined,
  allowedLocationIds?: ReadonlySet<string>
): boolean {
  if (!locationId || isSecretRoutineLocationId(locationId)) return false;
  if (allowedLocationIds && !allowedLocationIds.has(locationId)) return false;
  return true;
}

function canonicalAppointmentKey(rawTimestamp: string | null | undefined): string {
  const raw = (rawTimestamp || "").trim();
  if (!raw) return "";
  const dt = parseWorldTimestamp(raw);
  return dt ? formatUtcTimestamp(dt) : raw;
}

function extractRouteStopsFromPlanLike(
  plan: ScheduleCopySourcePlan | null | undefined
): RouteStop[] {
  if (!plan) return [];
  if (plan.route_stops && plan.route_stops.length > 0) {
    return plan.route_stops;
  }
  if (plan.target_location_ids && plan.target_location_ids.length > 0) {
    const fallbackDwell = Math.max(0, plan.dwell_minutes ?? 0);
    return plan.target_location_ids.map((location_id) => ({
      location_id,
      label: null,
      linger_minutes: fallbackDwell,
    }));
  }
  return [];
}

function buildOmittedStopNotice(
  omittedCount: number,
  noun: string
): string | null {
  if (omittedCount <= 0) return null;
  return `Omitted ${omittedCount} hidden or unavailable ${noun}${omittedCount === 1 ? "" : "s"} in Player Mode.`;
}

/**
 * Collect campaign solo characters (including paused-in-party personal schedules)
 * and NPC parties (explicitly excluding the Player Party).
 */
export function buildCampaignScheduleCopySources(params: {
  characterRecords?: Readonly<Record<string, CharacterRecord>>;
  characterStates?: Readonly<Record<string, CharacterStateSnapshot>>;
  campaignCharacterEntries?: ReadonlyArray<{
    record: CharacterRecord;
    state?: CharacterStateSnapshot | null;
  }>;
  fallbackCharacters?: readonly CharacterRecord[];
  fallbackCurrentState?: CharacterStateSnapshot | null;
  parties?: readonly PartyRecord[];
  povContext?: PovActorContext;
}): ScheduleCopySource[] {
  const {
    characterRecords,
    characterStates,
    campaignCharacterEntries,
    fallbackCharacters,
    fallbackCurrentState,
    parties,
    povContext,
  } = params;

  const charNameById = new Map<string, string>();
  if (characterRecords) {
    for (const [id, rec] of Object.entries(characterRecords)) {
      if (rec?.name) charNameById.set(id, rec.name);
    }
  }
  if (campaignCharacterEntries) {
    for (const entry of campaignCharacterEntries) {
      if (entry?.record?.id && entry.record.name && !charNameById.has(entry.record.id)) {
        charNameById.set(entry.record.id, entry.record.name);
      }
    }
  }
  if (fallbackCharacters) {
    for (const rec of fallbackCharacters) {
      if (rec?.id && rec.name && !charNameById.has(rec.id)) {
        charNameById.set(rec.id, rec.name);
      }
    }
  }

  const statesById = new Map<string, CharacterStateSnapshot>();
  if (characterStates) {
    for (const [id, st] of Object.entries(characterStates)) {
      if (st) statesById.set(st.character_id || id, st);
    }
  }
  if (campaignCharacterEntries) {
    for (const entry of campaignCharacterEntries) {
      if (entry?.state) {
        const cid = entry.state.character_id || entry.record.id;
        if (!statesById.has(cid)) statesById.set(cid, entry.state);
      }
    }
  }
  if (fallbackCurrentState && !statesById.has(fallbackCurrentState.character_id)) {
    statesById.set(fallbackCurrentState.character_id, fallbackCurrentState);
  }

  const soloSources: ScheduleCopySource[] = [];
  for (const [charId, st] of statesById.entries()) {
    if (
      isControlledActorId(charId, povContext) ||
      characterRecords?.[charId]?.character_scope === "campaign_persona"
    ) {
      continue;
    }
    soloSources.push({
      unitKind: "solo",
      unitId: charId,
      unitName: charNameById.get(charId) || charId,
      isPausedInParty: isPlanPausedInParty(st.movement_plan),
      plan: st.movement_plan ?? null,
    });
  }
  soloSources.sort((a, b) => a.unitName.localeCompare(b.unitName));

  const partySources: ScheduleCopySource[] = [];
  for (const party of parties ?? []) {
    if (!party?.id || isControlledParty(party, povContext)) continue;
    partySources.push({
      unitKind: "party",
      unitId: party.id,
      unitName: party.name?.trim() || "NPC Party",
      isPausedInParty: false,
      plan: party.movement_plan ?? null,
    });
  }
  partySources.sort((a, b) => a.unitName.localeCompare(b.unitName));

  return [...soloSources, ...partySources];
}

/**
 * Collect New Campaign Step 3 routine sources strictly from active solo characters
 * and saved draft NPC parties (ignoring stale entries for characters moved into parties).
 */
export function buildStep3ScheduleCopySources(params: {
  soloCharacters: ReadonlyArray<{ id: string; name: string }>;
  charRoutines: Readonly<Record<string, { routine_entries: RoutineEntry[] } | undefined>>;
  draftNpcParties: ReadonlyArray<{
    id: string;
    name?: string | null;
    routine?: { routine_entries: RoutineEntry[] } | null;
  }>;
}): ScheduleCopySource[] {
  const { soloCharacters, charRoutines, draftNpcParties } = params;

  const soloSources: ScheduleCopySource[] = soloCharacters.map((ch) => {
    const routine = charRoutines[ch.id];
    return {
      unitKind: "solo",
      unitId: ch.id,
      unitName: ch.name,
      isPausedInParty: false,
      plan: routine?.routine_entries?.length
        ? { routine_entries: routine.routine_entries }
        : null,
    };
  });

  const partySources: ScheduleCopySource[] = draftNpcParties.map((party) => ({
    unitKind: "party",
    unitId: party.id,
    unitName: party.name?.trim() || "NPC Party",
    isPausedInParty: false,
    plan: party.routine?.routine_entries?.length
      ? { routine_entries: party.routine.routine_entries }
      : null,
  }));

  return [...soloSources, ...partySources];
}

/** Filter and format eligible Routine copy sources excluding self and empty/secret-only plans. */
export function getEligibleRoutineSources(params: {
  sources?: readonly ScheduleCopySource[];
  excludeUnitKind: "solo" | "party";
  excludeUnitId: string;
  allowedLocationIds?: ReadonlySet<string>;
}): EligibleRoutineSource[] {
  const { sources = [], excludeUnitKind, excludeUnitId, allowedLocationIds } = params;
  const out: EligibleRoutineSource[] = [];

  for (const src of sources) {
    if (src.unitKind === excludeUnitKind && src.unitId === excludeUnitId) continue;
    const rawEntries = src.plan?.routine_entries ?? [];
    if (rawEntries.length === 0) continue;

    const visible: RoutineEntry[] = [];
    let omittedCount = 0;
    for (const entry of rawEntries) {
      if (!isVisibleLocation(entry.location_id, allowedLocationIds)) {
        omittedCount += 1;
        continue;
      }
      visible.push({
        target_time: normalizeRoutineHhmm(entry.target_time) ?? entry.target_time,
        location_id: entry.location_id,
        label: entry.label?.trim() || null,
        days_of_week: normalizeRoutineDays(entry.days_of_week),
      });
    }
    if (visible.length === 0) continue;

    const sorted = sortRoutineEntriesWithDays(visible);
    const firstTime = sorted[0].target_time;
    const lastTime = sorted[sorted.length - 1].target_time;
    const summary =
      sorted.length === 1
        ? `1 stop · ${firstTime}`
        : `${sorted.length} stops · ${firstTime}–${lastTime}`;

    out.push({
      sourceKey: makeSourceKey(src.unitKind, src.unitId),
      unitKind: src.unitKind,
      unitId: src.unitId,
      unitName: src.unitName,
      isPausedInParty: Boolean(src.isPausedInParty),
      entries: sorted,
      omittedCount,
      summary,
    });
  }

  return out;
}

/** Clone a source's visible routine entries into a fresh draft list and optional notice. */
export function copyRoutineFromSource(source: EligibleRoutineSource): {
  entries: RoutineEntry[];
  notice: string | null;
} {
  const entries = sortRoutineEntriesWithDays(
    source.entries.map((entry) => ({
      target_time: entry.target_time,
      location_id: entry.location_id,
      label: entry.label?.trim() || null,
      days_of_week: entry.days_of_week ? [...entry.days_of_week] : null,
    }))
  );
  return {
    entries,
    notice: buildOmittedStopNotice(source.omittedCount, "routine stop"),
  };
}

/** Filter and format eligible Route copy sources excluding self and empty/secret-only plans. */
export function getEligibleRouteSources(params: {
  sources?: readonly ScheduleCopySource[];
  excludeUnitKind: "solo" | "party";
  excludeUnitId: string;
  allowedLocationIds?: ReadonlySet<string>;
  locNameById?: Readonly<Record<string, string>>;
}): EligibleRouteSource[] {
  const { sources = [], excludeUnitKind, excludeUnitId, allowedLocationIds, locNameById = {} } =
    params;
  const out: EligibleRouteSource[] = [];

  for (const src of sources) {
    if (src.unitKind === excludeUnitKind && src.unitId === excludeUnitId) continue;
    const rawStops = extractRouteStopsFromPlanLike(src.plan);
    if (rawStops.length === 0) continue;

    const visible: RouteStop[] = [];
    let omittedCount = 0;
    for (const stop of rawStops) {
      if (!isVisibleLocation(stop.location_id, allowedLocationIds)) {
        omittedCount += 1;
        continue;
      }
      visible.push({
        location_id: stop.location_id,
        label: stop.label?.trim() || null,
        linger_minutes: Math.max(0, Math.min(10080, Math.round(stop.linger_minutes ?? 0))),
      });
    }
    if (visible.length === 0) continue;

    const distinctLocs = new Set(visible.map((s) => s.location_id)).size;
    const loop = Boolean(src.plan?.loop && distinctLocs >= 2);
    const previewNames = visible
      .slice(0, 2)
      .map((s) => locNameById[s.location_id] || s.location_id);
    const trailSuffix = visible.length > 2 ? ` → +${visible.length - 2}` : "";
    const parts = [
      `${visible.length} stop${visible.length === 1 ? "" : "s"}`,
      ...(loop ? ["Loop"] : []),
      `${previewNames.join(" → ")}${trailSuffix}`,
    ];

    out.push({
      sourceKey: makeSourceKey(src.unitKind, src.unitId),
      unitKind: src.unitKind,
      unitId: src.unitId,
      unitName: src.unitName,
      isPausedInParty: Boolean(src.isPausedInParty),
      stops: visible,
      loop,
      omittedCount,
      summary: parts.join(" · "),
    });
  }

  return out;
}

/** Clone a source's visible route stops and valid loop flag (never copying depart_next_turn). */
export function copyRouteFromSource(source: EligibleRouteSource): {
  stops: RouteStop[];
  loop: boolean;
  notice: string | null;
} {
  const stops = source.stops.map((stop) => ({
    location_id: stop.location_id,
    label: stop.label?.trim() || null,
    linger_minutes: stop.linger_minutes,
  }));
  const distinctLocs = new Set(stops.map((s) => s.location_id)).size;
  return {
    stops,
    loop: Boolean(source.loop && distinctLocs >= 2),
    notice: buildOmittedStopNotice(source.omittedCount, "route stop"),
  };
}

/**
 * Filter and group eligible upcoming Appointments across other units.
 * Past/overdue entries are always filtered whenever `worldTimestamp` is parseable.
 */
export function getEligibleAppointmentSources(params: {
  sources?: readonly ScheduleCopySource[];
  excludeUnitKind: "solo" | "party";
  excludeUnitId: string;
  allowedLocationIds?: ReadonlySet<string>;
  locNameById?: Readonly<Record<string, string>>;
  worldTimestamp?: string | null;
  existingAppointments: readonly AppointmentEntry[];
}): EligibleAppointmentsResult {
  const {
    sources = [],
    excludeUnitKind,
    excludeUnitId,
    allowedLocationIds,
    locNameById = {},
    worldTimestamp = null,
    existingAppointments,
  } = params;

  const nowDt = parseWorldTimestamp(worldTimestamp);
  const existingKeys = new Set(
    existingAppointments
      .map((a) => canonicalAppointmentKey(a.scheduled_arrival_at))
      .filter(Boolean)
  );

  const eligibleSources: EligibleAppointmentSource[] = [];
  let totalImportableCount = 0;

  for (const src of sources) {
    if (src.unitKind === excludeUnitKind && src.unitId === excludeUnitId) continue;
    const rawAppts = src.plan?.appointments ?? [];
    if (rawAppts.length === 0) continue;

    const upcoming: AppointmentEntry[] = [];
    let omittedHiddenOrPastCount = 0;

    for (const appt of rawAppts) {
      if (
        !isVisibleLocation(appt.location_id, allowedLocationIds) ||
        appt.arrived_at ||
        appt.status === "ongoing" ||
        appt.status === "ongoing_partial"
      ) {
        omittedHiddenOrPastCount += 1;
        continue;
      }
      const dt = parseWorldTimestamp(appt.scheduled_arrival_at);
      if (nowDt && (!dt || dt.getTime() <= nowDt.getTime())) {
        omittedHiddenOrPastCount += 1;
        continue;
      }
      upcoming.push(appt);
    }

    if (upcoming.length === 0) continue;

    const sorted = sortAppointments(upcoming);
    const seenImportableKeys = new Set<string>();
    const options: EligibleAppointmentOption[] = sorted.map((appt) => {
      const key = canonicalAppointmentKey(appt.scheduled_arrival_at);
      const alreadyScheduled = Boolean(key && existingKeys.has(key));
      if (!alreadyScheduled && key) {
        seenImportableKeys.add(key);
      }
      return {
        appointment: appt,
        canonicalTimestamp: key || appt.scheduled_arrival_at,
        alreadyScheduled,
        locationName: locNameById[appt.location_id] || appt.location_id,
      };
    });

    const importableCount = seenImportableKeys.size;
    totalImportableCount += importableCount;

    eligibleSources.push({
      sourceKey: makeSourceKey(src.unitKind, src.unitId),
      unitKind: src.unitKind,
      unitId: src.unitId,
      unitName: src.unitName,
      isPausedInParty: Boolean(src.isPausedInParty),
      options,
      importableCount,
      omittedHiddenOrPastCount,
    });
  }

  return {
    sources: eligibleSources,
    totalImportableCount,
  };
}

/**
 * Import one or all non-conflicting upcoming appointments from a source,
 * generating fresh IDs, clearing `arrived_at`, and enforcing the 24-appointment cap.
 */
export function copyAppointmentsFromSource(params: {
  source: EligibleAppointmentSource;
  existingAppointments: readonly AppointmentEntry[];
  appointmentId?: string;
  targetUnitKind?: "solo" | "party";
  targetUnitId?: string;
  targetPartyMemberIds?: readonly string[];
  nowMs?: number;
}): {
  appointments: AppointmentEntry[];
  addedCount: number;
  notice: string | null;
} {
  const {
    source,
    existingAppointments,
    appointmentId,
    targetUnitKind = "solo",
    targetUnitId = "",
    targetPartyMemberIds = [],
    nowMs,
  } = params;
  const remainingSlots = Math.max(0, MAX_APPOINTMENTS_PER_UNIT - existingAppointments.length);
  const existingKeys = new Set(
    existingAppointments
      .map((a) => canonicalAppointmentKey(a.scheduled_arrival_at))
      .filter(Boolean)
  );

  const candidates = appointmentId
    ? source.options.filter((opt) => opt.appointment.id === appointmentId)
    : source.options;

  const added: AppointmentEntry[] = [];
  let skippedConflicts = 0;
  let skippedCap = 0;
  const stamp = (nowMs ?? Date.now()).toString(36);

  for (const opt of candidates) {
    const key = opt.canonicalTimestamp || canonicalAppointmentKey(opt.appointment.scheduled_arrival_at);
    if (opt.alreadyScheduled || (key && existingKeys.has(key))) {
      skippedConflicts += 1;
      continue;
    }
    if (added.length >= remainingSlots) {
      skippedCap += 1;
      continue;
    }
    if (key) existingKeys.add(key);
    importIdSeq += 1;
    added.push(
      sanitizeImportedAppointment(opt.appointment, {
        targetUnitKind,
        targetUnitId,
        targetPartyMemberIds,
        freshId: `appt_imp_${stamp}_${added.length + 1}_${importIdSeq}`,
        canonicalTimestamp: key || opt.appointment.scheduled_arrival_at,
      })
    );
  }

  const reasons: string[] = [];
  if (!appointmentId && source.omittedHiddenOrPastCount > 0) {
    reasons.push(
      `${source.omittedHiddenOrPastCount} hidden/past/completed appointment${
        source.omittedHiddenOrPastCount === 1 ? "" : "s"
      } excluded`
    );
  }
  if (!appointmentId && skippedConflicts > 0) {
    reasons.push(
      `${skippedConflicts} already-scheduled timestamp${skippedConflicts === 1 ? "" : "s"} skipped`
    );
  }
  if (skippedCap > 0) {
    reasons.push(
      `${skippedCap} skipped due to the ${MAX_APPOINTMENTS_PER_UNIT}-appointment limit`
    );
  }

  return {
    appointments: sortAppointments([...existingAppointments, ...added]),
    addedCount: added.length,
    notice: reasons.length > 0 ? `Imported with exclusions: ${reasons.join("; ")}.` : null,
  };
}
