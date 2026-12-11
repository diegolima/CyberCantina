import {
  isPlanPausedInParty,
  SECRET_ROUTINE_LOCATION_SENTINEL,
  type AppointmentEntry,
  type LocationEdge,
  type MovementPlan,
} from "../types";
import {
  findOverlappingAppointmentIndexes,
  hasLiveOngoingAppointment,
  isAppointmentOngoing,
} from "./appointmentAttendeeHelpers";
import {
  computeShortestPathForPlan,
  evaluateRoutinePlanDisplay,
  formatTransitStatusLabel,
  formatUtcTimestamp,
  isSecretRoutineLocationId,
  normalizeRoutineHhmm,
  parseRoutineTimeMinutes,
  parseWorldTimestamp,
  type SchedulePillInfo,
} from "./movementHelpers";

export const DEFAULT_APPOINTMENT_LINGER_MINUTES = 30;
export const MIN_APPOINTMENT_LINGER_MINUTES = 15;
export const MAX_APPOINTMENT_LINGER_MINUTES = 1440;
export const DEFAULT_APPOINTMENT_GRACE_MINUTES = 30;
export const MIN_APPOINTMENT_GRACE_MINUTES = 15;
export const MAX_APPOINTMENT_GRACE_MINUTES = 180;
export const APPOINTMENT_EARLY_START_MINUTES = 15;
export const APPOINTMENT_SEPARATION_GRACE_MINUTES = 15;
export const MAX_APPOINTMENTS_PER_UNIT = 24;

export const APPOINTMENT_LINGER_PRESETS: ReadonlyArray<{ label: string; minutes: number }> = [
  { label: "15m", minutes: 15 },
  { label: "30m", minutes: 30 },
  { label: "1h", minutes: 60 },
  { label: "2h", minutes: 120 },
  { label: "4h", minutes: 240 },
];

export const APPOINTMENT_GRACE_PRESETS: ReadonlyArray<{ label: string; minutes: number }> = [
  { label: "15m", minutes: 15 },
  { label: "30m", minutes: 30 },
  { label: "1h", minutes: 60 },
  { label: "2h", minutes: 120 },
  { label: "3h", minutes: 180 },
];

export const QUICK_DATE_OFFSETS: ReadonlyArray<{ label: string; days: number }> = [
  { label: "Today", days: 0 },
  { label: "Tomorrow", days: 1 },
  { label: "+2d", days: 2 },
];

export function formatDurationCompact(minutes: number): string {
  const m = Math.max(0, Math.round(minutes));
  if (m === 0) return "0m";
  if (m >= 60 && m % 60 === 0) return `${m / 60}h`;
  return `${m}m`;
}

export function splitAppointmentTimestamp(raw?: string | null): { date: string; time: string } {
  const trimmed = (raw || "").trim();
  const match = /^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})/.exec(trimmed);
  if (match) {
    return { date: match[1], time: match[2] };
  }
  return { date: trimmed.slice(0, 10), time: "12:00" };
}

export function joinAppointmentTimestamp(date: string, time: string): string {
  const cleanDate = (date || "").trim().slice(0, 10);
  const normTime = normalizeRoutineHhmm(time) ?? ((time || "").trim().slice(0, 5) || "12:00");
  return cleanDate ? `${cleanDate} ${normTime}` : "";
}

export function computeAppointmentEndTime(
  startTimeHhmm: string,
  lingerMinutes?: number | null
): { endTime: string; crossesMidnight: boolean } {
  const normStart = normalizeRoutineHhmm(startTimeHhmm) ?? "12:00";
  const startMins = parseRoutineTimeMinutes(normStart) ?? 12 * 60;
  const linger = Math.max(
    0,
    Math.min(
      MAX_APPOINTMENT_LINGER_MINUTES,
      Math.round(lingerMinutes ?? DEFAULT_APPOINTMENT_LINGER_MINUTES)
    )
  );
  const totalMins = startMins + linger;
  const crossesMidnight = totalMins >= 1440;
  const endMins = totalMins % 1440;
  const h = Math.floor(endMins / 60);
  const m = endMins % 60;
  return {
    endTime: `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`,
    crossesMidnight,
  };
}

export function clampAppointmentGraceMinutes(raw: number): number {
  if (!Number.isFinite(raw)) return DEFAULT_APPOINTMENT_GRACE_MINUTES;
  return Math.max(
    MIN_APPOINTMENT_GRACE_MINUTES,
    Math.min(MAX_APPOINTMENT_GRACE_MINUTES, Math.round(raw))
  );
}

export function resolveGraceDraftChange(raw: string): {
  draft: string;
  committedMinutes: number | null;
} {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { draft: raw, committedMinutes: null };
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) {
    return { draft: raw, committedMinutes: null };
  }
  const rounded = Math.round(parsed);
  if (
    rounded >= MIN_APPOINTMENT_GRACE_MINUTES &&
    rounded <= MAX_APPOINTMENT_GRACE_MINUTES
  ) {
    return { draft: raw, committedMinutes: rounded };
  }
  return { draft: raw, committedMinutes: null };
}

export function resolveGraceDraftCommit(
  raw: string,
  fallbackMinutes: number = DEFAULT_APPOINTMENT_GRACE_MINUTES
): number {
  const trimmed = raw.trim();
  if (!trimmed) {
    return clampAppointmentGraceMinutes(fallbackMinutes);
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) {
    return clampAppointmentGraceMinutes(fallbackMinutes);
  }
  return clampAppointmentGraceMinutes(parsed);
}

export function applyAppointmentRowPatch(
  row: AppointmentEntry,
  patch: Partial<AppointmentEntry>
): AppointmentEntry {
  const resetsArrival =
    "scheduled_arrival_at" in patch ||
    "location_id" in patch ||
    "linger_minutes" in patch;
  if (!resetsArrival) {
    return { ...row, ...patch };
  }
  return {
    ...row,
    ...patch,
    status: "pending",
    arrived_at: null,
    started_at: null,
    attended_ids: [],
    separated_since_at: null,
    end_requested_at: null,
    end_request_reason: null,
  };
}

export function computeLingerFromTimeRange(
  fromTimeHhmm: string,
  toTimeHhmm: string
): number | null {
  const normFrom = normalizeRoutineHhmm(fromTimeHhmm);
  const normTo = normalizeRoutineHhmm(toTimeHhmm);
  if (!normFrom || !normTo) return null;
  const fromMins = parseRoutineTimeMinutes(normFrom);
  const toMins = parseRoutineTimeMinutes(normTo);
  if (fromMins === null || toMins === null) return null;
  return (toMins - fromMins + 1440) % 1440;
}

export function addDaysToWorldDate(worldTimestamp: string | null | undefined, days: number): string {
  const dt = parseWorldTimestamp(worldTimestamp);
  if (!dt) return "";
  const shifted = new Date(dt.getTime() + days * 24 * 60 * 60 * 1000);
  return formatUtcTimestamp(shifted).slice(0, 10);
}

export function suggestDefaultAppointmentTimestamp(
  worldTimestamp: string | null | undefined,
  existing: readonly AppointmentEntry[]
): string {
  const baseDt = parseWorldTimestamp(worldTimestamp);
  const used = new Set(existing.map((a) => a.scheduled_arrival_at));
  let candidateMs = baseDt ? baseDt.getTime() + 2 * 60 * 60 * 1000 : Date.UTC(2084, 0, 1, 12, 0, 0);
  // Snap minutes cleanly to 00 or 30 when starting from arbitrary minute
  const rem = candidateMs % (30 * 60 * 1000);
  if (rem !== 0) {
    candidateMs += 30 * 60 * 1000 - rem;
  }
  for (let i = 0; i < 48; i++) {
    const formatted = formatUtcTimestamp(new Date(candidateMs));
    if (!used.has(formatted)) return formatted;
    candidateMs += 60 * 60 * 1000;
  }
  return formatUtcTimestamp(new Date(candidateMs));
}

export function sortAppointments(appointments: readonly AppointmentEntry[]): AppointmentEntry[] {
  return [...appointments].sort((a, b) => {
    const da = parseWorldTimestamp(a.scheduled_arrival_at)?.getTime() ?? Number.MAX_SAFE_INTEGER;
    const db = parseWorldTimestamp(b.scheduled_arrival_at)?.getTime() ?? Number.MAX_SAFE_INTEGER;
    if (da !== db) return da - db;
    return a.id.localeCompare(b.id);
  });
}

export function findDuplicateAppointmentIndexes(
  appointments: readonly AppointmentEntry[]
): Set<number> {
  const counts = new Map<string, number>();
  for (const a of appointments) {
    const dt = parseWorldTimestamp(a.scheduled_arrival_at);
    const key = dt ? formatUtcTimestamp(dt) : a.scheduled_arrival_at.trim();
    if (key) counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  const dupes = new Set<number>();
  appointments.forEach((a, idx) => {
    const dt = parseWorldTimestamp(a.scheduled_arrival_at);
    const key = dt ? formatUtcTimestamp(dt) : a.scheduled_arrival_at.trim();
    if (key && (counts.get(key) ?? 0) > 1) dupes.add(idx);
  });
  return dupes;
}

export function findPastAppointmentIndexes(
  appointments: readonly AppointmentEntry[],
  worldTimestamp?: string | null
): Set<number> {
  const nowDt = parseWorldTimestamp(worldTimestamp);
  const past = new Set<number>();
  if (!nowDt) return past;
  appointments.forEach((a, idx) => {
    if (
      isSecretRoutineLocationId(a.location_id) ||
      a.arrived_at ||
      isAppointmentOngoing(a) ||
      Boolean(a.end_requested_at)
    ) {
      return;
    }
    const dt = parseWorldTimestamp(a.scheduled_arrival_at);
    if (dt && dt.getTime() <= nowDt.getTime()) {
      past.add(idx);
    }
  });
  return past;
}

export function getAppointmentValidationError(
  appointments: readonly AppointmentEntry[],
  worldTimestamp?: string | null,
  draftMode = false
): string | null {
  const visible = appointments.filter((a) => !isSecretRoutineLocationId(a.location_id));
  if (visible.length === 0) return null;
  if (appointments.some((a) => !a.location_id || parseWorldTimestamp(a.scheduled_arrival_at) === null)) {
    return "Every appointment needs a valid YYYY-MM-DD date, HH:MM time, and location.";
  }
  if (findDuplicateAppointmentIndexes(appointments).size > 0) {
    return "Appointments on the same schedule cannot share an exact date & time.";
  }
  if (findOverlappingAppointmentIndexes(appointments).size > 0) {
    return "Appointments on the same schedule cannot have overlapping windows.";
  }
  if (
    appointments.some((a) => {
      const l = a.linger_minutes ?? DEFAULT_APPOINTMENT_LINGER_MINUTES;
      const g = a.grace_minutes ?? DEFAULT_APPOINTMENT_GRACE_MINUTES;
      return l >= MIN_APPOINTMENT_LINGER_MINUTES && g > l;
    })
  ) {
    return "Grace period cannot exceed appointment duration.";
  }
  if (!draftMode && findPastAppointmentIndexes(appointments, worldTimestamp).size > 0) {
    return "New appointments must be scheduled strictly after the current world clock.";
  }
  return null;
}

export function formatAppointmentStatusLabel(
  appt: AppointmentEntry,
  worldTimestamp?: string | null,
  activeAppointmentId?: string | null
): {
  label: string;
  tone: "active" | "arrived" | "ongoing" | "partial" | "ending" | "overdue" | "upcoming";
} {
  if (appt.end_requested_at) {
    return { label: "Ending…", tone: "ending" };
  }
  if (appt.status === "ongoing") {
    return { label: "Ongoing", tone: "ongoing" };
  }
  if (appt.status === "ongoing_partial") {
    return { label: "Ongoing (partial)", tone: "partial" };
  }
  const nowDt = parseWorldTimestamp(worldTimestamp);
  const dueDt = parseWorldTimestamp(appt.scheduled_arrival_at);
  if (appt.arrived_at) {
    return {
      label: (appt.meeting_with?.length ?? 0) > 0 ? "Waiting" : "At venue",
      tone: "arrived",
    };
  }
  if (nowDt && dueDt && nowDt.getTime() > dueDt.getTime()) {
    return { label: "Overdue", tone: "overdue" };
  }
  if (activeAppointmentId && appt.id === activeAppointmentId) {
    return { label: "Active", tone: "active" };
  }
  return { label: "Upcoming", tone: "upcoming" };
}

export interface AppointmentDisplayEvaluation {
  activeAppointment: AppointmentEntry;
  isHidden: boolean;
  statusLabel: string;
  codexSummary: string;
  herePill: SchedulePillInfo | null;
}

export function evaluateAppointmentDisplay(params: {
  plan: MovementPlan;
  currentLocationId: string;
  worldTimestamp: string | null;
  edges: LocationEdge[];
  locNameById: Record<string, string>;
  allowedLocationIds?: Set<string>;
}): AppointmentDisplayEvaluation | null {
  const { plan, currentLocationId, worldTimestamp, edges, locNameById, allowedLocationIds } = params;
  const appts = sortAppointments(plan.appointments ?? []);
  if (appts.length === 0) return null;
  const active =
    appts.find((a) => isAppointmentOngoing(a) && !a.end_requested_at) ??
    (plan.active_appointment_id
      ? appts.find((a) => a.id === plan.active_appointment_id)
      : undefined) ??
    appts[0];
  const isHidden =
    active.location_id === SECRET_ROUTINE_LOCATION_SENTINEL ||
    (allowedLocationIds !== undefined && !allowedLocationIds.has(active.location_id));
  const locLabel = isHidden ? "Secret" : locNameById[active.location_id] || active.location_id;
  const nowDt = parseWorldTimestamp(worldTimestamp);
  const dueDt = parseWorldTimestamp(active.scheduled_arrival_at);
  const pausedInParty = isPlanPausedInParty(plan);

  let statusLabel = `Appt ${active.scheduled_arrival_at} · ${locLabel}`;
  let herePill: AppointmentDisplayEvaluation["herePill"] = null;

  if (active.end_requested_at) {
    statusLabel = isHidden ? "Ending scheduled meeting…" : `Ending meeting at ${locLabel}…`;
  } else if (active.status === "ongoing") {
    statusLabel = isHidden ? "Ongoing meeting" : `Ongoing meeting: ${locLabel}`;
  } else if (active.status === "ongoing_partial") {
    statusLabel = isHidden ? "Ongoing (partial) meeting" : `Ongoing (partial) meeting: ${locLabel}`;
  } else if (pausedInParty) {
    const tag = plan.status === "paused_in_player_party" ? "Paused (player party)" : "Paused (NPC party)";
    statusLabel = `${tag} · next appt ${active.scheduled_arrival_at}`;
    if (nowDt && dueDt) {
      const minsUntil = Math.round((dueDt.getTime() - nowDt.getTime()) / 60000);
      if (minsUntil < 0 && currentLocationId !== active.location_id) {
        herePill = {
          tone: "overdue",
          label: `Late for appt (${Math.abs(minsUntil)}m)`,
          title: `Personal appointment (${active.scheduled_arrival_at}) overdue while traveling with the party.`,
        };
      } else if (minsUntil >= 0 && minsUntil <= 45) {
        herePill = {
          tone: "upcoming",
          label: `Appt in ${minsUntil}m`,
          title: isHidden ? "Upcoming personal appointment." : `Personal appointment at ${locLabel} (${active.scheduled_arrival_at}).`,
        };
      }
    }
  } else if (active.arrived_at && currentLocationId === active.location_id) {
    const linger = active.linger_minutes ?? DEFAULT_APPOINTMENT_LINGER_MINUTES;
    statusLabel =
      (active.meeting_with?.length ?? 0) > 0
        ? isHidden
          ? "Waiting at scheduled meeting"
          : `Waiting at ${locLabel} for attendees`
        : isHidden
        ? "At scheduled appointment"
        : `At appointment: ${locLabel} (${linger}m linger)`;
  } else if (plan.in_transit && plan.active_appointment_id === active.id) {
    statusLabel = isHidden ? "En route to scheduled appointment" : `En route -> ${locLabel} (appt ${active.scheduled_arrival_at})`;
  } else if (plan.late_by_minutes && plan.late_by_minutes > 0) {
    statusLabel = isHidden
      ? `Running ${plan.late_by_minutes}m late for appointment`
      : `Late (${plan.late_by_minutes}m) -> ${locLabel} (${active.scheduled_arrival_at})`;
    herePill = {
      tone: "overdue",
      label: `Appt ${plan.late_by_minutes}m late`,
      title: isHidden ? "Delayed for a private appointment." : `Needs to reach ${locLabel} for ${active.scheduled_arrival_at}.`,
    };
  } else if (nowDt && dueDt) {
    const minsUntil = Math.round((dueDt.getTime() - nowDt.getTime()) / 60000);
    const sp =
      !isHidden && currentLocationId !== active.location_id
        ? computeShortestPathForPlan(currentLocationId, active.location_id, edges, {
            unitSpeedModifier: plan.unit_speed_modifier,
            bypassBlockedLinks: plan.bypass_blocked_links,
            knownSecretLinks: plan.known_secret_links,
          })
        : null;
    const leadMins = sp ? Math.ceil(sp.minutes) : 0;
    if (minsUntil <= leadMins + 30 && minsUntil >= 0 && currentLocationId !== active.location_id) {
      herePill = {
        tone: "upcoming",
        label: minsUntil <= leadMins ? `Leaving now for appt` : `Appt in ${minsUntil}m`,
        title: isHidden ? "Upcoming appointment." : `${active.label || "Appointment"} at ${locLabel} (${active.scheduled_arrival_at}).`,
      };
    }
  }

  const codexSummary = isHidden
    ? `${appts.length} appointment${appts.length === 1 ? "" : "s"} scheduled`
    : appts
        .slice(0, 2)
        .map((a) => `${a.scheduled_arrival_at} ${locNameById[a.location_id] || a.location_id}`)
        .join(" · ");

  return { activeAppointment: active, isHidden, statusLabel, codexSummary, herePill };
}

export function evaluateClockPlanDisplay(params: {
  plan: MovementPlan;
  currentLocationId: string;
  worldTimestamp: string | null;
  edges: LocationEdge[];
  locNameById: Record<string, string>;
  allowedLocationIds?: Set<string>;
}): {
  statusLabel: string;
  codexSummary: string | null;
  herePill: SchedulePillInfo | null;
} {
  const { plan, currentLocationId, worldTimestamp, edges, locNameById, allowedLocationIds } = params;
  const hasRoute =
    (plan.route_stops?.length ?? 0) > 0 || (plan.target_location_ids?.length ?? 0) > 0;
  if ((!hasRoute || hasLiveOngoingAppointment(plan)) && (plan.appointments?.length ?? 0) > 0) {
    const apptEval = evaluateAppointmentDisplay(params);
    if (apptEval) {
      return {
        statusLabel:
          hasRoute && plan.route_suspended_by_appointment_id
            ? `${apptEval.statusLabel} (Route paused)`
            : apptEval.statusLabel,
        codexSummary: apptEval.codexSummary,
        herePill: apptEval.herePill,
      };
    }
  }
  if (!hasRoute && plan.mode === "routine" && (plan.routine_entries?.length ?? 0) > 0) {
    const routineEval = evaluateRoutinePlanDisplay(params);
    return {
      statusLabel: routineEval.elsewhereLabel,
      codexSummary: routineEval.codexSummary,
      herePill: routineEval.herePill,
    };
  }
  return {
    statusLabel: formatTransitStatusLabel(
      plan,
      locNameById,
      allowedLocationIds,
      worldTimestamp,
      currentLocationId,
      edges
    ),
    codexSummary: null,
    herePill: null,
  };
}
