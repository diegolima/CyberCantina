import {
  formatUtcTimestamp,
  isWorldClockParseable,
  normalizeRoutineHhmm,
  parseWorldTimestamp,
} from "../../../utils/movementHelpers";

export const MAX_WAIT_MINUTES = 43_200; // 30 days max per turn

export const PASS_TIME_QUICK_DAY_OFFSETS: ReadonlyArray<{
  label: string;
  days: number;
}> = [
  { label: "Today", days: 0 },
  { label: "Tomorrow", days: 1 },
  { label: "+2d", days: 2 },
];

export interface UntilMorningWaitSpec {
  isCanonical: boolean;
  targetWorldTimestamp?: string;
  deltaMinutes?: number;
  customText?: string;
  tooltip: string;
}

export interface CustomUntilDefaultTarget {
  date: string;
  time: string;
  minDate: string;
  maxDate: string;
}

export interface CustomUntilEvaluation {
  valid: boolean;
  targetTimestamp: string | null;
  deltaMinutes: number | null;
  error: string | null;
  canQuickUseTomorrow: boolean;
  tomorrowDate: string | null;
  previewLabel: string | null;
}

export interface CustomDurationEvaluation {
  valid: boolean;
  totalMinutes: number;
  targetTimestamp: string | null;
  error: string | null;
  previewLabel: string | null;
}

export function formatWaitDurationCompact(minutes: number): string {
  const total = Math.max(1, Math.round(minutes));
  const days = Math.floor(total / 1440);
  const remAfterDays = total % 1440;
  const hours = Math.floor(remAfterDays / 60);
  const mins = remAfterDays % 60;
  const parts: string[] = [];
  if (days > 0) parts.push(`${days}d`);
  if (hours > 0) parts.push(`${hours}h`);
  if (mins > 0 || parts.length === 0) parts.push(`${mins}m`);
  return parts.join(" ");
}

export function addDaysToCanonicalDate(dateStr: string, days: number): string {
  const parsed = parseWorldTimestamp(`${dateStr.trim()} 00:00`);
  if (!parsed) return "";
  const shifted = new Date(parsed.getTime() + days * 24 * 60 * 60 * 1000);
  return formatUtcTimestamp(shifted).slice(0, 10);
}

export function buildUntilMorningWaitSpec(
  worldTimestamp?: string | null
): UntilMorningWaitSpec {
  const cur = parseWorldTimestamp(worldTimestamp);
  if (!cur) {
    return {
      isCanonical: false,
      customText: "wait until morning",
      tooltip: "Advance until morning (Clerk estimates elapsed time on custom calendars)",
    };
  }
  const targetMs = Date.UTC(
    cur.getUTCFullYear(),
    cur.getUTCMonth(),
    cur.getUTCDate() + (cur.getUTCHours() >= 8 ? 1 : 0),
    8,
    0,
    0
  );
  const targetTimestamp = formatUtcTimestamp(new Date(targetMs));
  const deltaMinutes = Math.round((targetMs - cur.getTime()) / 60_000);
  return {
    isCanonical: true,
    targetWorldTimestamp: targetTimestamp,
    deltaMinutes,
    tooltip: `Wait until ${targetTimestamp} (+${formatWaitDurationCompact(deltaMinutes)})`,
  };
}

export function computeDefaultCustomUntilTarget(
  worldTimestamp?: string | null
): CustomUntilDefaultTarget {
  const cur = parseWorldTimestamp(worldTimestamp);
  if (!cur) {
    return {
      date: "",
      time: "08:00",
      minDate: "",
      maxDate: "",
    };
  }
  const minDate = formatUtcTimestamp(cur).slice(0, 10);
  const maxDate = formatUtcTimestamp(
    new Date(cur.getTime() + MAX_WAIT_MINUTES * 60_000)
  ).slice(0, 10);

  // Advance to the next whole hour at least 1 minute in the future.
  const nextHourBase = new Date(
    Date.UTC(
      cur.getUTCFullYear(),
      cur.getUTCMonth(),
      cur.getUTCDate(),
      cur.getUTCHours() + 1,
      0,
      0
    )
  );
  const formatted = formatUtcTimestamp(nextHourBase);
  return {
    date: formatted.slice(0, 10),
    time: formatted.slice(11, 16),
    minDate,
    maxDate,
  };
}

export function evaluateCustomUntilTarget(
  worldTimestamp: string | null | undefined,
  dateStr: string,
  timeStr: string
): CustomUntilEvaluation {
  const cur = parseWorldTimestamp(worldTimestamp);
  if (!cur) {
    return {
      valid: false,
      targetTimestamp: null,
      deltaMinutes: null,
      error: "Requires a YYYY-MM-DD HH:MM world clock.",
      canQuickUseTomorrow: false,
      tomorrowDate: null,
      previewLabel: null,
    };
  }
  const cleanDate = dateStr.trim();
  const normTime = normalizeRoutineHhmm(timeStr);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(cleanDate) || !normTime) {
    return {
      valid: false,
      targetTimestamp: null,
      deltaMinutes: null,
      error: "Choose a valid date and 24-hour HH:MM time.",
      canQuickUseTomorrow: false,
      tomorrowDate: null,
      previewLabel: null,
    };
  }
  const targetStr = `${cleanDate} ${normTime}`;
  const targetDt = parseWorldTimestamp(targetStr);
  if (!targetDt) {
    return {
      valid: false,
      targetTimestamp: null,
      deltaMinutes: null,
      error: "Choose a valid date and time.",
      canQuickUseTomorrow: false,
      tomorrowDate: null,
      previewLabel: null,
    };
  }

  const deltaMinutes = Math.round((targetDt.getTime() - cur.getTime()) / 60_000);
  const curDate = formatUtcTimestamp(cur).slice(0, 10);
  const tomorrowDate = addDaysToCanonicalDate(curDate, 1);

  if (deltaMinutes <= 0) {
    const canQuickUseTomorrow = cleanDate === curDate && Boolean(tomorrowDate);
    return {
      valid: false,
      targetTimestamp: targetStr,
      deltaMinutes,
      error: canQuickUseTomorrow
        ? "That time has already passed today."
        : "Target time must be later than the current world clock.",
      canQuickUseTomorrow,
      tomorrowDate: canQuickUseTomorrow ? tomorrowDate : null,
      previewLabel: null,
    };
  }
  if (deltaMinutes > MAX_WAIT_MINUTES) {
    return {
      valid: false,
      targetTimestamp: targetStr,
      deltaMinutes,
      error: "Maximum wait is 30 days.",
      canQuickUseTomorrow: false,
      tomorrowDate: null,
      previewLabel: null,
    };
  }

  return {
    valid: true,
    targetTimestamp: targetStr,
    deltaMinutes,
    error: null,
    canQuickUseTomorrow: false,
    tomorrowDate: null,
    previewLabel: `→ ${targetStr} (+${formatWaitDurationCompact(deltaMinutes)})`,
  };
}

export function evaluateCustomDuration(
  worldTimestamp: string | null | undefined,
  days: number,
  hours: number,
  minutes: number
): CustomDurationEvaluation {
  if (
    !Number.isFinite(days) ||
    !Number.isFinite(hours) ||
    !Number.isFinite(minutes) ||
    days < 0 ||
    hours < 0 ||
    minutes < 0
  ) {
    return {
      valid: false,
      totalMinutes: 0,
      targetTimestamp: null,
      error: "Values cannot be negative.",
      previewLabel: null,
    };
  }
  const safeDays = Math.floor(days);
  const safeHours = Math.floor(hours);
  const safeMins = Math.floor(minutes);
  const totalMinutes = safeDays * 1440 + safeHours * 60 + safeMins;

  if (totalMinutes < 1) {
    return {
      valid: false,
      totalMinutes,
      targetTimestamp: null,
      error: "Enter at least 1 minute.",
      previewLabel: null,
    };
  }
  if (totalMinutes > MAX_WAIT_MINUTES) {
    return {
      valid: false,
      totalMinutes,
      targetTimestamp: null,
      error: "Maximum wait is 30 days.",
      previewLabel: null,
    };
  }

  const compact = formatWaitDurationCompact(totalMinutes);
  const cur = parseWorldTimestamp(worldTimestamp);
  if (cur && isWorldClockParseable(worldTimestamp)) {
    const targetTimestamp = formatUtcTimestamp(
      new Date(cur.getTime() + totalMinutes * 60_000)
    );
    return {
      valid: true,
      totalMinutes,
      targetTimestamp,
      error: null,
      previewLabel: `+${compact} → ${targetTimestamp}`,
    };
  }

  return {
    valid: true,
    totalMinutes,
    targetTimestamp: null,
    error: null,
    previewLabel: `+${compact}`,
  };
}

export function formatWaitUserMessage({
  durationMinutes,
  targetWorldTimestamp,
  directive,
  currentWorldTimestamp,
}: {
  durationMinutes?: number | null;
  targetWorldTimestamp?: string | null;
  directive?: string | null;
  currentWorldTimestamp?: string | null;
}): string {
  if (targetWorldTimestamp) {
    const cur = parseWorldTimestamp(currentWorldTimestamp);
    const target = parseWorldTimestamp(targetWorldTimestamp);
    if (cur && target) {
      const delta = Math.round((target.getTime() - cur.getTime()) / 60_000);
      if (delta >= 1) {
        const disp =
          delta >= 1440
            ? targetWorldTimestamp
            : targetWorldTimestamp.split(" ").pop() || targetWorldTimestamp;
        return `[Advance the story: wait until ${disp} (${formatWaitDurationCompact(delta)})]`;
      }
    }
    return `[Advance the story: wait until ${targetWorldTimestamp}]`;
  }
  if (durationMinutes && durationMinutes > 0) {
    return `[Advance the story: wait for ${formatWaitDurationCompact(durationMinutes)}]`;
  }
  const cleanDir = (directive || "").trim();
  if (cleanDir) {
    const hasWaitVerb = /^wait\b/i.test(cleanDir);
    return `[Advance the story: ${hasWaitVerb ? cleanDir : `wait ${cleanDir}`}]`;
  }
  return "[Advance the story: wait for a few moments]";
}
