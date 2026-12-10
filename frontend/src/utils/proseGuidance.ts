import type { ProseGuidanceEntry } from "../types";
import {
  PROSE_GUIDANCE_MAX_CHARS,
  extractClientNarratorGuidance,
  hasNarratorGuidanceHint,
  normalizeNarratorHintText,
  normalizeQuotes,
  type AppendNarratorHintStatus,
} from "./mentions";

const NARRATOR_LINE_MATCH_RE = /^[ \t]*@narrator[ \t]*:(.*)$/i;

let nextGuidanceEntrySeq = 0;

/** Create a new ProseGuidanceEntry with a unique client-side id. */
export function createProseGuidanceEntry(text = ""): ProseGuidanceEntry {
  nextGuidanceEntrySeq += 1;
  return {
    id: `pg_${Date.now()}_${nextGuidanceEntrySeq}`,
    text,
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
  inlineInputText = ""
): { nextEntries: ProseGuidanceEntry[]; status: AppendNarratorHintStatus } {
  const normalizedHint = normalizeNarratorHintText(hintText);
  if (!normalizedHint) {
    return { nextEntries: cloneProseGuidanceEntries(entries), status: "duplicate" };
  }
  if (hasStagedProseGuidanceHint(entries, normalizedHint, inlineInputText)) {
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
    nextEntries: [...cloneProseGuidanceEntries(entries), createProseGuidanceEntry(normalizedHint)],
    status: "added",
  };
}

/** Apply up to maxBatch corrective hints sequentially with partial-fit cap enforcement. */
export function applyTopStagedProseGuidanceHints(
  entries: readonly ProseGuidanceEntry[],
  hints: readonly string[],
  inlineInputText = "",
  maxBatch = 3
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
      inlineInputText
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
