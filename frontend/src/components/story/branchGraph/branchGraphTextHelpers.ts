import type {
  EpisodeGroupMeta,
  EpisodeSummaryVariant,
} from "../branchGraphLayout";

export function clampLines(
  text: string,
  maxCharsPerLine: number,
  maxLines: number
): string[] {
  const clean = text.replace(/\s+/g, " ").trim();
  if (!clean) return [];
  const words = clean.split(" ");
  const lines: string[] = [];
  let current = "";

  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (candidate.length <= maxCharsPerLine) {
      current = candidate;
    } else if (!current) {
      lines.push(word.slice(0, Math.max(1, maxCharsPerLine - 1)) + "…");
      if (lines.length >= maxLines) return lines;
    } else {
      lines.push(current);
      if (lines.length >= maxLines) {
        const last = lines[maxLines - 1];
        lines[maxLines - 1] =
          last.length >= maxCharsPerLine
            ? last.slice(0, Math.max(1, maxCharsPerLine - 1)) + "…"
            : `${last}…`;
        return lines;
      }
      current = word;
    }
  }

  if (current && lines.length < maxLines) {
    lines.push(current);
  }
  return lines;
}

export function truncateInline(text: string, maxChars: number): string {
  const clean = text.replace(/\s+/g, " ").trim();
  if (clean.length <= maxChars) return clean;
  return `${clean.slice(0, Math.max(1, maxChars - 1))}…`;
}

export function formatEpisodeRange(ep: EpisodeGroupMeta): string {
  return ep.startDepth === ep.endDepth
    ? `Turn ${ep.startDepth}`
    : `Turns ${ep.startDepth}–${ep.endDepth}`;
}

export function buildFallbackEpisodeVariant(ep: EpisodeGroupMeta): {
  index: number;
  variant: EpisodeSummaryVariant;
} {
  const range = formatEpisodeRange(ep);
  return {
    index: 0,
    variant: {
      kind: "in_progress",
      chunkId: null,
      title: "Episode in Progress",
      synopsis: range,
      summaryText: "",
      rangeLabel: range,
      sourceLabel: null,
      leafTurnId: null,
    },
  };
}
