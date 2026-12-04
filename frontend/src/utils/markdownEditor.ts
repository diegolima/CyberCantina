import { MOBILE_MAX_WIDTH } from "./campaignLayout";

export type MarkdownEditorMode = "write" | "preview" | "split";
export type InlineMarkdownMarker = "**" | "*" | "~~";
export type LineMarkdownPrefixKind =
  | "heading"
  | "blockquote"
  | "bullet"
  | "numbered";

export interface TextSelectionEdit {
  value: string;
  selectionStart: number;
  selectionEnd: number;
}

export interface ProseStats {
  wordCount: number;
  readingMinutes: number;
}

export const CHAPTER_EDITOR_MODE_STORAGE_KEY =
  "cybercantina.chapterEditorMode";
export const READING_WORDS_PER_MINUTE = 200;
export const MARKDOWN_EDITOR_NARROW_MAX_WIDTH = MOBILE_MAX_WIDTH;

function countRunLeft(text: string, idx: number, ch: string): number {
  let count = 0;
  while (idx - count - 1 >= 0 && text[idx - count - 1] === ch) {
    count += 1;
  }
  return count;
}

function countRunRight(text: string, idx: number, ch: string): number {
  let count = 0;
  while (idx + count < text.length && text[idx + count] === ch) {
    count += 1;
  }
  return count;
}

/**
 * Toggle inline Markdown formatting (`**`, `*`, `~~`) around the current selection,
 * preserving surrounding `**bold**` / `***bold italic***` boundaries when toggling `*`.
 */
export function applyInlineMarkdownFormat(
  value: string,
  selectionStart: number,
  selectionEnd: number,
  marker: InlineMarkdownMarker,
  placeholder = "text"
): TextSelectionEdit {
  const start = Math.max(0, Math.min(selectionStart, selectionEnd));
  const end = Math.min(value.length, Math.max(selectionStart, selectionEnd));
  const selected = value.slice(start, end);

  if (start === end) {
    const inserted = `${marker}${placeholder}${marker}`;
    const nextValue = value.slice(0, start) + inserted + value.slice(end);
    return {
      value: nextValue,
      selectionStart: start + marker.length,
      selectionEnd: start + marker.length + placeholder.length,
    };
  }

  if (marker === "*") {
    const leftStars = countRunLeft(value, start, "*");
    const rightStars = countRunRight(value, end, "*");
    if (leftStars % 2 === 1 && rightStars % 2 === 1) {
      const nextValue =
        value.slice(0, start - 1) + selected + value.slice(end + 1);
      return {
        value: nextValue,
        selectionStart: start - 1,
        selectionEnd: end - 1,
      };
    }

    const selLeft = countRunRight(selected, 0, "*");
    const selRight = countRunLeft(selected, selected.length, "*");
    if (
      selected.length > selLeft + selRight &&
      selLeft % 2 === 1 &&
      selRight % 2 === 1
    ) {
      const inner = selected.slice(1, -1);
      if (!inner.replace(/^\*{1,2}|\*{1,2}$/g, "").includes("*")) {
        const nextValue = value.slice(0, start) + inner + value.slice(end);
        return {
          value: nextValue,
          selectionStart: start,
          selectionEnd: start + inner.length,
        };
      }
    }

    const nextValue = `${value.slice(0, start)}*${selected}*${value.slice(end)}`;
    return {
      value: nextValue,
      selectionStart: start + 1,
      selectionEnd: end + 1,
    };
  }

  const len = marker.length;
  if (
    start >= len &&
    value.slice(start - len, start) === marker &&
    value.slice(end, end + len) === marker &&
    !selected.includes(marker)
  ) {
    const nextValue =
      value.slice(0, start - len) + selected + value.slice(end + len);
    return {
      value: nextValue,
      selectionStart: start - len,
      selectionEnd: end - len,
    };
  }

  if (
    selected.length > 2 * len &&
    selected.startsWith(marker) &&
    selected.endsWith(marker)
  ) {
    const inner = selected.slice(len, -len);
    if (!inner.includes(marker)) {
      const nextValue = value.slice(0, start) + inner + value.slice(end);
      return {
        value: nextValue,
        selectionStart: start,
        selectionEnd: start + inner.length,
      };
    }
  }

  const nextValue =
    value.slice(0, start) + marker + selected + marker + value.slice(end);
  return {
    value: nextValue,
    selectionStart: start + len,
    selectionEnd: end + len,
  };
}

/**
 * Toggle or cycle line-level Markdown prefixes across the selected lines.
 * Scene headings strictly cycle `plain` -> `### ` -> `#### ` -> `plain`
 * so chapters never collide with `# Campaign` / `## Chapter N` on `.md` export.
 */
export function toggleLineMarkdownPrefix(
  value: string,
  selectionStart: number,
  selectionEnd: number,
  kind: LineMarkdownPrefixKind
): TextSelectionEdit {
  const start = Math.max(0, Math.min(selectionStart, selectionEnd));
  const end = Math.min(value.length, Math.max(selectionStart, selectionEnd));

  const lineStart = start === 0 ? 0 : value.lastIndexOf("\n", start - 1) + 1;
  const effectiveEnd =
    end > start && value[end - 1] === "\n" ? end - 1 : end;
  const nextNewline = value.indexOf("\n", effectiveEnd);
  const lineEnd = nextNewline === -1 ? value.length : nextNewline;

  const block = value.slice(lineStart, lineEnd);
  const lines = block.split("\n");
  const hasNonEmpty = lines.some((line) => line.trim().length > 0);
  const isTargetLine = (line: string) =>
    hasNonEmpty ? line.trim().length > 0 : true;
  const targets = lines.filter(isTargetLine);

  let updatedLines: string[];

  if (kind === "heading") {
    if (targets.every((line) => /^####\s+/.test(line))) {
      updatedLines = lines.map((line) =>
        isTargetLine(line) ? line.replace(/^####\s+/, "") : line
      );
    } else if (targets.every((line) => /^###\s+/.test(line))) {
      updatedLines = lines.map((line) =>
        isTargetLine(line) ? line.replace(/^###\s+/, "#### ") : line
      );
    } else {
      updatedLines = lines.map((line) =>
        isTargetLine(line) ? `### ${line.replace(/^#{1,6}\s+/, "")}` : line
      );
    }
  } else if (kind === "blockquote") {
    const allQuoted = targets.every((line) => /^>\s?/.test(line));
    updatedLines = lines.map((line) => {
      if (!isTargetLine(line)) return line;
      return allQuoted ? line.replace(/^>\s?/, "") : `> ${line}`;
    });
  } else if (kind === "bullet") {
    const allBulleted = targets.every((line) => /^[-*+]\s+/.test(line));
    updatedLines = lines.map((line) => {
      if (!isTargetLine(line)) return line;
      if (allBulleted) return line.replace(/^[-*+]\s+/, "");
      return `- ${line.replace(/^\d+\.\s+/, "")}`;
    });
  } else {
    const allNumbered = targets.every((line) => /^\d+\.\s+/.test(line));
    let index = 0;
    updatedLines = lines.map((line) => {
      if (!isTargetLine(line)) return line;
      if (allNumbered) return line.replace(/^\d+\.\s+/, "");
      index += 1;
      return `${index}. ${line.replace(/^[-*+]\s+/, "")}`;
    });
  }

  const replacement = updatedLines.join("\n");
  const nextValue =
    value.slice(0, lineStart) + replacement + value.slice(lineEnd);
  return {
    value: nextValue,
    selectionStart: lineStart,
    selectionEnd: lineStart + replacement.length,
  };
}

/**
 * Insert a clean `* * *` literary scene break with surrounding paragraph spacing.
 */
export function insertSceneBreak(
  value: string,
  selectionStart: number,
  selectionEnd: number
): TextSelectionEdit {
  const start = Math.max(0, Math.min(selectionStart, selectionEnd));
  const end = Math.min(value.length, Math.max(selectionStart, selectionEnd));
  const before = value.slice(0, start);
  const after = value.slice(end);

  const prefix =
    before.length === 0 || before.endsWith("\n\n")
      ? ""
      : before.endsWith("\n")
        ? "\n"
        : "\n\n";
  const suffix = after.startsWith("\n\n")
    ? ""
    : after.startsWith("\n")
      ? "\n"
      : "\n\n";

  const inserted = `${prefix}* * *${suffix}`;
  const nextValue = before + inserted + after;
  const caret = before.length + inserted.length;
  return {
    value: nextValue,
    selectionStart: caret,
    selectionEnd: caret,
  };
}

function isThematicBreakLine(line: string): boolean {
  let firstChar = "";
  let count = 0;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (ch === " " || ch === "\t" || ch === "\r") continue;
    if (ch !== "*" && ch !== "-" && ch !== "_") return false;
    if (!firstChar) firstChar = ch;
    else if (ch !== firstChar) return false;
    count += 1;
  }
  return count >= 3;
}

/**
 * Compute reader/editor word count and reading time (~200 wpm) from Markdown prose,
 * excluding standalone scene-break dividers and formatting punctuation tokens.
 */
export function computeProseStats(markdown: string): ProseStats {
  if (!markdown || !markdown.trim()) {
    return { wordCount: 0, readingMinutes: 0 };
  }
  const withoutDividers = markdown
    .split("\n")
    .map((line) => (isThematicBreakLine(line) ? " " : line))
    .join("\n")
    .replace(/^\s*#{1,6}\s+/gm, " ")
    .replace(/^\s*(?:>\s*)+/gm, " ")
    .replace(/^\s*(?:[-*+]|\d+\.)\s+/gm, " ")
    .replace(/[*_`~|]/g, " ");

  const words = withoutDividers
    .trim()
    .split(/\s+/)
    .filter((token) => /[A-Za-z0-9\p{L}]/u.test(token));

  const wordCount = words.length;
  const readingMinutes =
    wordCount > 0 ? Math.max(1, Math.ceil(wordCount / READING_WORDS_PER_MINUTE)) : 0;
  return { wordCount, readingMinutes };
}

/**
 * Shared chapter dirty-exit evaluation helper.
 * When `invokeOnClean` is false (used by `leaveGuardRef` when the caller invokes `onProceed`),
 * clean exits clear editing state without double-invoking `onProceed`.
 */
export function evaluateChapterLeaveGuard(opts: {
  isEditing: boolean;
  isDirty: boolean;
  onProceed: () => void;
  onDeferExit: (action: () => void) => void;
  onCleanExitEdit: () => void;
  invokeOnClean?: boolean;
}): boolean {
  if (opts.isEditing && opts.isDirty) {
    opts.onDeferExit(opts.onProceed);
    return true;
  }
  if (opts.isEditing) {
    opts.onCleanExitEdit();
  }
  if (opts.invokeOnClean ?? true) {
    opts.onProceed();
  }
  return false;
}

export function loadStoredMarkdownEditorMode(
  storageKey = CHAPTER_EDITOR_MODE_STORAGE_KEY
): MarkdownEditorMode {
  if (typeof window === "undefined") return "split";
  try {
    const raw = window.localStorage.getItem(storageKey);
    if (raw === "write" || raw === "preview" || raw === "split") {
      return raw;
    }
  } catch {
    // Ignore storage access errors in restricted contexts
  }
  return "split";
}

export function saveStoredMarkdownEditorMode(
  mode: MarkdownEditorMode,
  storageKey = CHAPTER_EDITOR_MODE_STORAGE_KEY
): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(storageKey, mode);
  } catch {
    // Ignore storage access errors in restricted contexts
  }
}

export function resolveEffectiveEditorMode(
  preferredMode: MarkdownEditorMode,
  isNarrowViewport: boolean
): MarkdownEditorMode {
  if (isNarrowViewport && preferredMode === "split") {
    return "write";
  }
  return preferredMode;
}
