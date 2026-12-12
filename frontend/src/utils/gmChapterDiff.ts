import type {
  GmChapterChangeField,
  GmChapterChangeItem,
  GmChapterProposal,
  GmMentionRef,
} from "../types";

export interface DiffLineOp {
  kind: "context" | "removed" | "added";
  text: string;
}

const MAX_LCS_LINES = 300;

/** Compute line-level diff operations (`context`, `removed`, `added`) using bounded LCS. */
export function computeLineDiffOps(
  beforeText: string,
  afterText: string
): DiffLineOp[] {
  const normBefore = (beforeText || "").replace(/\r\n/g, "\n");
  const normAfter = (afterText || "").replace(/\r\n/g, "\n");
  if (normBefore === normAfter) {
    return normBefore ? [{ kind: "context", text: normBefore }] : [];
  }

  const aLines = normBefore === "" ? [] : normBefore.split("\n");
  const bLines = normAfter === "" ? [] : normAfter.split("\n");

  if (aLines.length > MAX_LCS_LINES || bLines.length > MAX_LCS_LINES) {
    const out: DiffLineOp[] = [];
    for (const line of aLines) {
      out.push({ kind: "removed", text: line });
    }
    for (const line of bLines) {
      out.push({ kind: "added", text: line });
    }
    return out;
  }

  const m = aLines.length;
  const n = bLines.length;
  const dp: Uint16Array[] = Array.from(
    { length: m + 1 },
    () => new Uint16Array(n + 1)
  );

  for (let i = m - 1; i >= 0; i--) {
    for (let j = n - 1; j >= 0; j--) {
      if (aLines[i] === bLines[j]) {
        dp[i][j] = dp[i + 1][j + 1] + 1;
      } else {
        dp[i][j] = dp[i + 1][j] >= dp[i][j + 1] ? dp[i + 1][j] : dp[i][j + 1];
      }
    }
  }

  const ops: DiffLineOp[] = [];
  let i = 0;
  let j = 0;
  while (i < m && j < n) {
    if (aLines[i] === bLines[j]) {
      ops.push({ kind: "context", text: aLines[i] });
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      ops.push({ kind: "removed", text: aLines[i] });
      i++;
    } else {
      ops.push({ kind: "added", text: bLines[j] });
      j++;
    }
  }
  while (i < m) {
    ops.push({ kind: "removed", text: aLines[i] });
    i++;
  }
  while (j < n) {
    ops.push({ kind: "added", text: bLines[j] });
    j++;
  }
  return ops;
}

/** Build diff rows for a single chapter change item using its effective (possibly edited) after-value. */
export function buildChapterChangeDiffRows(
  change: GmChapterChangeItem,
  effectiveAfter: string
): DiffLineOp[] {
  return computeLineDiffOps(change.before_text, effectiveAfter);
}

/** Validate inline-edited chapter proposal values against backend field bounds. */
export function validateChapterInlineEdit(
  field: GmChapterChangeField,
  value: string
): string | null {
  if (field === "title") {
    const cleaned = value.replace(/\r?\n/g, " ").trim();
    if (!cleaned) return "Chapter title must not be empty.";
    if (cleaned.length > 120) return "Chapter title must be 120 characters or fewer.";
    return null;
  }
  if (field === "summary") {
    const cleaned = value.replace(/\r?\n/g, " ").trim();
    if (!cleaned) return "Chapter summary must not be empty.";
    if (cleaned.length > 280) return "Chapter summary must be 280 characters or fewer.";
    return null;
  }
  if (field === "novel_prose_replace") {
    if (!value.trim()) return "Full chapter prose replacement must not be empty.";
    return null;
  }
  return null;
}

/** Guard against applying Neuromancer chapter edits while Story has unsaved edits for that chapter. */
export function canConfirmChapterProposal(
  proposal: Pick<GmChapterProposal, "chapter_id" | "chapter_number">,
  dirtyChapterId: string | null | undefined
): { allowed: boolean; reason: string | null } {
  if (dirtyChapterId && dirtyChapterId === proposal.chapter_id) {
    return {
      allowed: false,
      reason: `Chapter ${proposal.chapter_number} has unsaved edits open in Story. Save or discard them before applying Neuromancer's changes.`,
    };
  }
  return { allowed: true, reason: null };
}

/** Return true if the pending GM message pins or explicitly references `@chapter`. */
export function hasChapterMentionOrText(
  text: string,
  mentions: readonly GmMentionRef[]
): boolean {
  if (mentions.some((m) => m.kind === "chapter")) {
    return true;
  }
  return /(^|[\s(["'])@chapter\s+\d+\b/i.test(text);
}
