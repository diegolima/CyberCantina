import type {
  AppliedProseHintRecord,
  AutoStagedProseHint,
  DiagnosticCategory,
  ProseGuidanceEntry,
} from "../types";
import {
  PROSE_GUIDANCE_MAX_CHARS,
  extractClientNarratorGuidance,
  hasNarratorGuidanceHint,
  normalizeNarratorHintText,
  normalizeQuotes,
  type AppendNarratorHintStatus,
} from "./mentions";

export interface DiagnosticHintMeta {
  hintId: string;
  category: DiagnosticCategory;
  targetTerm: string;
  label?: string;
}

const NARRATOR_LINE_MATCH_RE = /^[ \t]*@narrator[ \t]*:(.*)$/i;

let nextGuidanceEntrySeq = 0;

/** Create a new ProseGuidanceEntry with a unique client-side id. */
export function createProseGuidanceEntry(
  text = "",
  meta?: Partial<Omit<ProseGuidanceEntry, "id" | "text">>
): ProseGuidanceEntry {
  nextGuidanceEntrySeq += 1;
  return {
    id: `pg_${Date.now()}_${nextGuidanceEntrySeq}`,
    text,
    ...(meta ?? {}),
  };
}

/** Return a shallow-cloned array of ProseGuidanceEntry objects. */
export function cloneProseGuidanceEntries(
  entries: readonly ProseGuidanceEntry[]
): ProseGuidanceEntry[] {
  return entries.map((entry) => ({ ...entry }));
}

/** Filter out empty or whitespace-only ProseGuidanceEntry rows. */
export function pruneEmptyProseGuidanceEntries(
  entries: readonly ProseGuidanceEntry[]
): ProseGuidanceEntry[] {
  return entries.filter((entry) => entry.text.trim().length > 0);
}

/** Hydrate ProseGuidanceEntry rows from a persisted newline-delimited prose_guidance string. */
export function proseGuidanceEntriesFromText(
  guidance: string | null | undefined
): ProseGuidanceEntry[] {
  if (!guidance) return [];
  return guidance
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => createProseGuidanceEntry(line));
}

/**
 * Hydrate saved manual ProseGuidanceEntry rows for Edit Last Turn while restoring
 * structured diagnostic attribution from `appliedHints` (including lines >200 chars).
 */
export function proseGuidanceEntriesFromSavedTurn(
  guidance: string | null | undefined,
  appliedHints?: readonly AppliedProseHintRecord[] | null
): ProseGuidanceEntry[] {
  const entries = proseGuidanceEntriesFromText(guidance).map((entry) => ({
    ...entry,
    source: "manual" as const,
  }));
  if (entries.length === 0 || !appliedHints || appliedHints.length === 0) {
    return entries;
  }

  const manualHints = appliedHints.filter(
    (h) => h.source !== "auto" && h.hint_text.trim().length > 0
  );
  if (manualHints.length === 0) return entries;

  const queueByText = new Map<string, AppliedProseHintRecord[]>();
  for (const rec of manualHints) {
    const key = normalizeNarratorHintText(rec.hint_text).toLowerCase();
    if (!key) continue;
    const bucket = queueByText.get(key);
    if (bucket) {
      bucket.push(rec);
    } else {
      queueByText.set(key, [rec]);
    }
  }

  const takeMatch = (line: string): AppliedProseHintRecord | undefined => {
    const exactKey = normalizeNarratorHintText(line).toLowerCase();
    const exactBucket = exactKey ? queueByText.get(exactKey) : undefined;
    if (exactBucket && exactBucket.length > 0) {
      return exactBucket.shift();
    }
    if (line.length > 200) {
      const truncKey = normalizeNarratorHintText(line.slice(0, 200)).toLowerCase();
      const truncBucket = truncKey ? queueByText.get(truncKey) : undefined;
      if (truncBucket && truncBucket.length > 0) {
        return truncBucket.shift();
      }
    }
    return undefined;
  };

  return entries.map((entry) => {
    const matched = takeMatch(entry.text);
    if (!matched) return entry;
    return {
      ...entry,
      diagnosticHintId: matched.hint_id,
      category: matched.category,
      targetTerm: matched.target_term,
      label: matched.label,
    };
  });
}

/** Join non-empty entries with newlines and enforce PROSE_GUIDANCE_MAX_CHARS. */
export function joinProseGuidanceEntries(
  entries: readonly ProseGuidanceEntry[]
): string {
  return entries
    .map((entry) => entry.text.trim())
    .filter(Boolean)
    .join("\n")
    .trim()
    .slice(0, PROSE_GUIDANCE_MAX_CHARS)
    .trim();
}

/** Compute the exact character count of the joined guidance payload (including '\n' separators). */
export function getProseGuidanceTotalChars(
  entries: readonly ProseGuidanceEntry[]
): number {
  return joinProseGuidanceEntries(entries).length;
}

/** Compute the max allowed character length for a specific row given all other non-empty rows. */
export function getMaxLengthForProseGuidanceRow(
  entries: readonly ProseGuidanceEntry[],
  targetId: string
): number {
  const otherNonEmpty = entries.filter(
    (entry) => entry.id !== targetId && entry.text.trim().length > 0
  );
  const otherChars =
    otherNonEmpty.reduce((acc, entry) => acc + entry.text.trim().length, 0) +
    Math.max(0, otherNonEmpty.length - 1);
  const separatorCost = otherNonEmpty.length > 0 ? 1 : 0;
  return Math.max(0, PROSE_GUIDANCE_MAX_CHARS - otherChars - separatorCost);
}

/** Return true if another non-empty guidance entry (requiring a '\\n' + >=1 char) can fit under the cap. */
export function canAddProseGuidanceEntry(
  entries: readonly ProseGuidanceEntry[]
): boolean {
  const nonEmpty = pruneEmptyProseGuidanceEntries(entries);
  if (nonEmpty.length === 0) return true;
  return getProseGuidanceTotalChars(nonEmpty) + 2 <= PROSE_GUIDANCE_MAX_CHARS;
}

/** Combine staged entries and inline guidance lines, preserving order and deduplicating case-insensitively. */
export function mergeProseGuidanceForSend(
  entries: readonly ProseGuidanceEntry[],
  inlineGuidance: string | null | undefined
): string | null {
  const seen = new Set<string>();
  const mergedLines: string[] = [];

  const pushLine = (raw: string) => {
    const trimmed = raw.trim();
    if (!trimmed) return;
    const key = normalizeNarratorHintText(trimmed).toLowerCase();
    if (!key || seen.has(key)) return;
    seen.add(key);
    mergedLines.push(trimmed);
  };

  for (const entry of entries) {
    pushLine(entry.text);
  }
  if (inlineGuidance) {
    for (const line of inlineGuidance.split("\n")) {
      pushLine(line);
    }
  }

  const joined = mergedLines
    .join("\n")
    .trim()
    .slice(0, PROSE_GUIDANCE_MAX_CHARS)
    .trim();
  return joined || null;
}

/** Check whether a normalized guidance hint already exists in staged entries or inline @narrator: lines. */
export function hasStagedProseGuidanceHint(
  entries: readonly ProseGuidanceEntry[],
  hintText: string,
  inlineInputText = ""
): boolean {
  const normalizedHint = normalizeNarratorHintText(hintText).toLowerCase();
  if (!normalizedHint) return false;

  const inStaged = entries.some(
    (entry) =>
      normalizeNarratorHintText(entry.text).toLowerCase() === normalizedHint
  );
  if (inStaged) return true;

  return hasNarratorGuidanceHint(inlineInputText, hintText);
}

/** Append a diagnostic or inline hint to staged entries while respecting deduplication and the 1,000-char cap. */
export function appendStagedProseGuidanceHint(
  entries: readonly ProseGuidanceEntry[],
  hintText: string,
  inlineInputText = "",
  meta?: DiagnosticHintMeta
): { nextEntries: ProseGuidanceEntry[]; status: AppendNarratorHintStatus } {
  const normalizedHint = normalizeNarratorHintText(hintText);
  if (!normalizedHint) {
    return { nextEntries: cloneProseGuidanceEntries(entries), status: "duplicate" };
  }
  if (
    (meta?.hintId &&
      entries.some((entry) => entry.diagnosticHintId === meta.hintId)) ||
    hasStagedProseGuidanceHint(entries, normalizedHint, inlineInputText)
  ) {
    return { nextEntries: cloneProseGuidanceEntries(entries), status: "duplicate" };
  }

  const inlineGuidance = inlineInputText
    ? extractClientNarratorGuidance(inlineInputText).proseGuidance
    : null;
  const combinedExisting = mergeProseGuidanceForSend(entries, inlineGuidance) ?? "";
  const existingLen = combinedExisting.length;
  const addedLen = (existingLen > 0 ? 1 : 0) + normalizedHint.length;
  if (existingLen + addedLen > PROSE_GUIDANCE_MAX_CHARS) {
    return {
      nextEntries: cloneProseGuidanceEntries(entries),
      status: "limit_reached",
    };
  }

  return {
    nextEntries: [
      ...cloneProseGuidanceEntries(entries),
      createProseGuidanceEntry(normalizedHint, {
        source: "manual",
        ...(meta
          ? {
              diagnosticHintId: meta.hintId,
              category: meta.category,
              targetTerm: meta.targetTerm,
              label: meta.label,
            }
          : {}),
      }),
    ],
    status: "added",
  };
}

/** Apply up to maxBatch corrective hints sequentially with partial-fit cap enforcement. */
export function applyTopStagedProseGuidanceHints(
  entries: readonly ProseGuidanceEntry[],
  hints: readonly string[],
  inlineInputText = "",
  maxBatch = 3,
  metas?: readonly (DiagnosticHintMeta | undefined)[]
): {
  nextEntries: ProseGuidanceEntry[];
  addedCount: number;
  duplicateCount: number;
  limitReached: boolean;
  unfittedLines: string[];
} {
  let cursorEntries = cloneProseGuidanceEntries(entries);
  let addedCount = 0;
  let duplicateCount = 0;
  let limitReached = false;
  const unfittedLines: string[] = [];

  const sliced = hints.slice(0, maxBatch);
  for (let idx = 0; idx < sliced.length; idx += 1) {
    const hint = sliced[idx];
    const res = appendStagedProseGuidanceHint(
      cursorEntries,
      hint,
      inlineInputText,
      metas?.[idx]
    );
    cursorEntries = res.nextEntries;
    if (res.status === "added") {
      addedCount += 1;
    } else if (res.status === "duplicate") {
      duplicateCount += 1;
    } else if (res.status === "limit_reached") {
      limitReached = true;
      unfittedLines.push(...sliced.slice(idx));
      break;
    }
  }

  return {
    nextEntries: cursorEntries,
    addedCount,
    duplicateCount,
    limitReached,
    unfittedLines,
  };
}

/** Build staged `source: "auto"` entries from active Auto Mode hints, excluding promoted/snoozed IDs. */
export function buildAutoProseGuidanceEntries(
  activeAutoHints: readonly AutoStagedProseHint[],
  excludedHintIds?: ReadonlySet<string>
): ProseGuidanceEntry[] {
  const result: ProseGuidanceEntry[] = [];
  for (const hint of activeAutoHints) {
    if (excludedHintIds?.has(hint.hint_id)) continue;
    result.push({
      id: `auto_${hint.hint_id}`,
      text: hint.hint_text,
      source: "auto",
      diagnosticHintId: hint.hint_id,
      category: hint.category,
      targetTerm: hint.target_term,
      label: hint.label,
      triggerReason: hint.trigger_reason,
      scopedActorIds: hint.scoped_actor_ids,
      isCharacterCardTerm: hint.is_character_card_term,
    });
  }
  return result;
}

/** Combine active auto rows and manual rows cleanly without duplicate diagnosticHintId entries. */
export function combineProseGuidanceEntries(
  autoEntries: readonly ProseGuidanceEntry[],
  manualEntries: readonly ProseGuidanceEntry[]
): ProseGuidanceEntry[] {
  const manualHintIds = new Set(
    manualEntries
      .map((entry) => entry.diagnosticHintId)
      .filter((id): id is string => Boolean(id))
  );
  const manualTexts = new Set(
    manualEntries
      .map((entry) => normalizeNarratorHintText(entry.text).toLowerCase())
      .filter(Boolean)
  );
  const filteredAuto = autoEntries.filter((entry) => {
    if (entry.diagnosticHintId && manualHintIds.has(entry.diagnosticHintId)) {
      return false;
    }
    const norm = normalizeNarratorHintText(entry.text).toLowerCase();
    return !norm || !manualTexts.has(norm);
  });
  return [...cloneProseGuidanceEntries(filteredAuto), ...cloneProseGuidanceEntries(manualEntries)];
}

/** Extract structured AppliedProseHintRecord items from staged guidance entries for turn submission. */
export function extractAppliedProseHintsForSend(
  entries: readonly ProseGuidanceEntry[]
): AppliedProseHintRecord[] {
  const seen = new Set<string>();
  const records: AppliedProseHintRecord[] = [];
  for (const entry of entries) {
    const trimmed = entry.text.trim();
    if (!trimmed || !entry.diagnosticHintId || !entry.category) continue;
    if (seen.has(entry.diagnosticHintId)) continue;
    seen.add(entry.diagnosticHintId);
    records.push({
      hint_id: entry.diagnosticHintId,
      category: entry.category,
      target_term: entry.targetTerm ?? "",
      label: entry.label ?? entry.targetTerm ?? entry.diagnosticHintId,
      hint_text: trimmed.slice(0, 200),
      source: entry.source ?? "manual",
      avoided_on_turn: null,
      scoped_actor_ids:
        entry.source === "auto" ? (entry.scopedActorIds ?? []) : [],
    });
    if (records.length >= 12) break;
  }
  return records;
}

/** Strip Auto-staged hint lines from saved guidance text when hydrating Edit Last Turn. */
export function stripAutoGuidanceLinesForEdit(
  guidance: string | null | undefined,
  appliedHints: readonly AppliedProseHintRecord[] | null | undefined
): string | null {
  if (!guidance) return null;
  const autoLines = new Set(
    (appliedHints ?? [])
      .filter((h) => h.source === "auto" && h.hint_text.trim())
      .map((h) => normalizeNarratorHintText(h.hint_text).toLowerCase())
  );
  if (autoLines.size === 0) return guidance;
  const remaining = guidance
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => {
      if (!line) return false;
      return !autoLines.has(normalizeNarratorHintText(line).toLowerCase());
    });
  return remaining.join("\n").trim() || null;
}

function findLineBounds(
  rawText: string,
  cursorPos: number
): { lineStartIdx: number; lineEndIdx: number } {
  const clampedCursor = Math.max(0, Math.min(cursorPos, rawText.length));
  const prevNewline = rawText.lastIndexOf("\n", Math.max(0, clampedCursor - 1));
  const lineStartIdx =
    clampedCursor === 0 || prevNewline === -1 ? 0 : prevNewline + 1;
  const nextNewline = rawText.indexOf("\n", clampedCursor);
  const lineEndIdx = nextNewline === -1 ? rawText.length : nextNewline;
  return { lineStartIdx, lineEndIdx };
}

function removeLineFromText(
  rawText: string,
  lineStartIdx: number,
  lineEndIdx: number
): { nextText: string; nextCursorPos: number } {
  if (lineStartIdx > 0 && lineEndIdx < rawText.length) {
    return {
      nextText: rawText.slice(0, lineStartIdx) + rawText.slice(lineEndIdx + 1),
      nextCursorPos: lineStartIdx,
    };
  }
  if (lineStartIdx > 0) {
    return {
      nextText: rawText.slice(0, lineStartIdx - 1),
      nextCursorPos: lineStartIdx - 1,
    };
  }
  if (lineEndIdx < rawText.length) {
    return {
      nextText: rawText.slice(lineEndIdx + 1),
      nextCursorPos: 0,
    };
  }
  return { nextText: "", nextCursorPos: 0 };
}

/** Remove the active @... mention token on the cursor line and collapse empty line remnants. */
export function stripMentionTriggerLine(
  rawText: string,
  cursorPos: number
): { nextText: string; nextCursorPos: number } {
  if (!rawText) return { nextText: "", nextCursorPos: 0 };
  const clampedCursor = Math.max(0, Math.min(cursorPos, rawText.length));
  const { lineStartIdx, lineEndIdx } = findLineBounds(rawText, clampedCursor);
  const beforeCursor = rawText.slice(lineStartIdx, clampedCursor);
  const afterCursor = rawText.slice(clampedCursor, lineEndIdx);
  const strippedBefore = beforeCursor.replace(/@[^\s:]*$/, "");
  const remainingLine = strippedBefore + afterCursor;

  if (!remainingLine.trim()) {
    return removeLineFromText(rawText, lineStartIdx, lineEndIdx);
  }

  const nextLine = remainingLine.trimStart();
  const nextText =
    rawText.slice(0, lineStartIdx) + nextLine + rawText.slice(lineEndIdx);
  return {
    nextText,
    nextCursorPos: lineStartIdx,
  };
}

/** Extract a non-empty @narrator: line at the cursor when inserting a newline; leaves empty @narrator: lines intact. */
export function extractInlineNarratorLineAtCursor(
  rawText: string,
  cursorPos: number
): {
  extracted: string | null;
  nextText: string;
  nextCursorPos: number;
  wasNarratorLine: boolean;
} {
  if (!rawText) {
    return {
      extracted: null,
      nextText: "",
      nextCursorPos: 0,
      wasNarratorLine: false,
    };
  }
  const clampedCursor = Math.max(0, Math.min(cursorPos, rawText.length));
  const { lineStartIdx, lineEndIdx } = findLineBounds(rawText, clampedCursor);
  const line = rawText.slice(lineStartIdx, lineEndIdx);
  const match = normalizeQuotes(line).match(NARRATOR_LINE_MATCH_RE);

  if (!match) {
    return {
      extracted: null,
      nextText: rawText,
      nextCursorPos: clampedCursor,
      wasNarratorLine: false,
    };
  }

  const trimmed = match[1].trim();
  if (!trimmed) {
    return {
      extracted: null,
      nextText: rawText,
      nextCursorPos: clampedCursor,
      wasNarratorLine: true,
    };
  }

  const removed = removeLineFromText(rawText, lineStartIdx, lineEndIdx);
  return {
    extracted: trimmed,
    nextText: removed.nextText,
    nextCursorPos: removed.nextCursorPos,
    wasNarratorLine: true,
  };
}
