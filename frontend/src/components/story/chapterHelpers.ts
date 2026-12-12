import type {
  CampaignChapterRecord,
  ChapterLengthPreset,
  ChapterPovMode,
  ChapterRoutingMode,
  ModelProfile,
  ModelRoutingConfig,
  TurnNodeRecord,
  TurnRoutingDecision,
} from "../../types";
import type { TurnTreeNodeLike } from "../../utils/turnTree";
import {
  formatRoutingSourceLabel,
  isNonPrimaryRoutingDecision,
} from "../chat/routingHelpers";

export interface IndexedBranchTurn {
  turn: TurnNodeRecord;
  turnIdx: number;
}

export type ChapterFeedSegment =
  | {
      kind: "chapter";
      chapter: CampaignChapterRecord;
      turns: IndexedBranchTurn[];
    }
  | {
      kind: "turn";
      turn: TurnNodeRecord;
      turnIdx: number;
    };

export interface GroupBranchTurnsOptions {
  isSlimMode?: boolean;
  loadedChaptersById?: Record<string, TurnNodeRecord[]>;
}

/** Partition active-branch turns into contiguous chapter segments followed by open turns. */
export function groupBranchTurnsByChapters(
  turns: readonly TurnNodeRecord[],
  chapters: readonly CampaignChapterRecord[] | undefined | null,
  opts?: GroupBranchTurnsOptions
): ChapterFeedSegment[] {
  const activeChapters = chapters ?? [];
  if (opts?.isSlimMode && activeChapters.length > 0) {
    const loadedById = opts.loadedChaptersById ?? {};
    const loadedChapterTurnIds = new Set<string>();
    const chapterSegments: ChapterFeedSegment[] = [];
    let firstChapterStartDepth = Infinity;

    for (const ch of activeChapters) {
      if (ch.start_turn_depth < firstChapterStartDepth) {
        firstChapterStartDepth = ch.start_turn_depth;
      }
      const chTurns = loadedById[ch.id] ?? [];
      for (const ct of chTurns) {
        loadedChapterTurnIds.add(ct.id);
      }
      chapterSegments.push({
        kind: "chapter",
        chapter: ch,
        turns: chTurns.map((turn, turnIdx) => ({ turn, turnIdx })),
      });
    }

    const beforeChapters: ChapterFeedSegment[] = [];
    const afterChapters: ChapterFeedSegment[] = [];
    turns.forEach((turn, turnIdx) => {
      if (loadedChapterTurnIds.has(turn.id)) return;
      const insideClosedRange = activeChapters.some(
        (ch) =>
          turn.depth_index >= ch.start_turn_depth &&
          turn.depth_index <= ch.end_turn_depth
      );
      if (insideClosedRange) return;
      const seg: ChapterFeedSegment = { kind: "turn", turn, turnIdx };
      if (turn.depth_index < firstChapterStartDepth) {
        beforeChapters.push(seg);
      } else {
        afterChapters.push(seg);
      }
    });

    return [...beforeChapters, ...chapterSegments, ...afterChapters];
  }

  if (!turns.length) return [];
  if (!activeChapters.length) {
    return turns.map((turn, turnIdx) => ({ kind: "turn", turn, turnIdx }));
  }

  const idxById = new Map<string, number>();
  turns.forEach((t, idx) => idxById.set(t.id, idx));

  const validSpans: Array<{
    chapter: CampaignChapterRecord;
    startIdx: number;
    endIdx: number;
  }> = [];

  for (const ch of activeChapters) {
    const startIdx = idxById.get(ch.start_turn_id);
    const endIdx = idxById.get(ch.end_turn_id);
    if (startIdx !== undefined && endIdx !== undefined && startIdx <= endIdx) {
      validSpans.push({ chapter: ch, startIdx, endIdx });
    }
  }
  validSpans.sort((a, b) => a.startIdx - b.startIdx);

  const segments: ChapterFeedSegment[] = [];
  let cursor = 0;

  for (const span of validSpans) {
    if (span.startIdx < cursor) {
      continue;
    }
    while (cursor < span.startIdx) {
      segments.push({ kind: "turn", turn: turns[cursor], turnIdx: cursor });
      cursor += 1;
    }
    const slice: IndexedBranchTurn[] = [];
    for (let i = span.startIdx; i <= span.endIdx; i += 1) {
      slice.push({ turn: turns[i], turnIdx: i });
    }
    segments.push({ kind: "chapter", chapter: span.chapter, turns: slice });
    cursor = span.endIdx + 1;
  }

  while (cursor < turns.length) {
    segments.push({ kind: "turn", turn: turns[cursor], turnIdx: cursor });
    cursor += 1;
  }

  return segments;
}

/** Find the closed chapter containing `turnId` on the active branch, if any. */
export function findChapterForTurnId(
  turns: readonly TurnTreeNodeLike[],
  chapters: readonly CampaignChapterRecord[] | undefined | null,
  turnId: string | null | undefined
): CampaignChapterRecord | null {
  if (!turnId || !turns.length || !chapters?.length) return null;
  const idxById = new Map<string, number>();
  turns.forEach((t, idx) => idxById.set(t.id, idx));
  const targetIdx = idxById.get(turnId);
  if (targetIdx === undefined) return null;

  for (const ch of chapters) {
    const startIdx = idxById.get(ch.start_turn_id);
    const endIdx = idxById.get(ch.end_turn_id);
    if (
      startIdx !== undefined &&
      endIdx !== undefined &&
      targetIdx >= startIdx &&
      targetIdx <= endIdx
    ) {
      return ch;
    }
  }
  return null;
}

/** Return the next contiguous opening turn on the branch (Turn #0 if no chapters exist). */
export function getNextChapterStartTurn(
  turns: readonly TurnTreeNodeLike[],
  chapters: readonly CampaignChapterRecord[] | undefined | null
): TurnTreeNodeLike | null {
  if (turns.length < 2) return null;
  const list = chapters ?? [];
  if (!list.length) return turns[0];
  const idxById = new Map<string, number>();
  turns.forEach((t, idx) => idxById.set(t.id, idx));
  const last = list[list.length - 1];
  const lastEndIdx = idxById.get(last.end_turn_id);
  if (lastEndIdx === undefined) return turns[0];
  return turns[lastEndIdx + 1] ?? null;
}

/** Return unchaptered turns eligible to close the next contiguous chapter (depth >= 1). */
export function getEligibleNewChapterEndTurns(
  turns: readonly TurnTreeNodeLike[],
  chapters: readonly CampaignChapterRecord[] | undefined | null
): TurnTreeNodeLike[] {
  const startTurn = getNextChapterStartTurn(turns, chapters);
  if (!startTurn) return [];
  const startIdx = turns.findIndex((t) => t.id === startTurn.id);
  if (startIdx < 0) return [];
  return turns.slice(startIdx).filter((t) => t.depth_index >= 1);
}

export interface OpenChapterTurnSpan {
  startTurnDepth: number;
  endTurnDepth: number;
  turnCount: number;
}

/** Return the trailing unchaptered turn range ready to close into a chapter, if any. */
export function getOpenChapterTurnSpan(
  turns: readonly TurnTreeNodeLike[],
  chapters: readonly CampaignChapterRecord[] | undefined | null
): OpenChapterTurnSpan | null {
  const startTurn = getNextChapterStartTurn(turns, chapters);
  if (!startTurn) return null;
  const startIdx = turns.findIndex((t) => t.id === startTurn.id);
  if (startIdx < 0) return null;
  const eligible = turns.slice(startIdx).filter((t) => t.depth_index >= 1);
  if (!eligible.length) return null;
  const lastEligible = eligible[eligible.length - 1];
  return {
    startTurnDepth: startTurn.depth_index,
    endTurnDepth: lastEligible.depth_index,
    turnCount: turns.length - startIdx,
  };
}

/** Return true if `turnId` anchors a closed chapter boundary (blocking deletion). */
export function isTurnProtectedByChapterBoundary(
  turnId: string | null | undefined,
  chapters: readonly CampaignChapterRecord[] | undefined | null
): boolean {
  if (!turnId || !chapters?.length) return false;
  return chapters.some(
    (ch) => ch.start_turn_id === turnId || ch.end_turn_id === turnId
  );
}

/** Return interior turns inside `chapter` where splitting is permitted. */
export function getEligibleSplitAfterTurns(
  turns: readonly TurnTreeNodeLike[],
  chapter: Pick<CampaignChapterRecord, "start_turn_id" | "end_turn_id">
): TurnTreeNodeLike[] {
  const startIdx = turns.findIndex((t) => t.id === chapter.start_turn_id);
  const endIdx = turns.findIndex((t) => t.id === chapter.end_turn_id);
  if (startIdx < 0 || endIdx <= startIdx) return [];
  return turns
    .slice(startIdx, endIdx)
    .filter((t) => t.depth_index >= 1);
}

/** Resolve the next split-after turn id when chapter selection or turn spans update. */
export function resolveNextSplitAfterTurnId(
  eligibleTurns: readonly TurnTreeNodeLike[],
  currentSplitAfterTurnId: string,
  chapterChanged: boolean
): string {
  if (
    !chapterChanged &&
    currentSplitAfterTurnId &&
    eligibleTurns.some((t) => t.id === currentSplitAfterTurnId)
  ) {
    return currentSplitAfterTurnId;
  }
  return eligibleTurns[0]?.id ?? "";
}

/** Return valid end turns when moving `chapter`'s closing boundary along the active branch. */
export function getEligibleBoundaryEndTurns(
  turns: readonly TurnTreeNodeLike[],
  chapters: readonly CampaignChapterRecord[],
  chapter: CampaignChapterRecord
): TurnTreeNodeLike[] {
  const idx = chapters.findIndex((c) => c.id === chapter.id);
  const startIdx = turns.findIndex((t) => t.id === chapter.start_turn_id);
  if (idx < 0 || startIdx < 0) return [];
  const nextChapter = idx < chapters.length - 1 ? chapters[idx + 1] : null;
  const maxEndIdx = nextChapter
    ? turns.findIndex((t) => t.id === nextChapter.end_turn_id) - 1
    : turns.length - 1;
  if (maxEndIdx < startIdx) return [];
  return turns
    .slice(startIdx, maxEndIdx + 1)
    .filter((t) => t.depth_index >= 1);
}

/** Format all active-branch chapters into a single downloadable Markdown novella. */
export function formatCampaignStoryMarkdown(
  campaignName: string,
  chapters: readonly CampaignChapterRecord[]
): string {
  const safeName = (campaignName || "Campaign Story").trim();
  const lines: string[] = [`# ${safeName}`, ""];

  for (const ch of chapters) {
    const title = ch.title.trim() || `Chapter ${ch.chapter_number}`;
    lines.push(`## Chapter ${ch.chapter_number}: ${title}`);
    lines.push(
      `<!-- Turns #${ch.start_turn_depth}–#${ch.end_turn_depth} -->`
    );
    if (ch.summary.trim()) {
      lines.push("");
      lines.push(`*${ch.summary.trim()}*`);
    }
    lines.push("");
    lines.push(
      ch.novel_prose.trim() ||
        "*(No novel prose written for this chapter yet.)*"
    );
    lines.push("");
    lines.push("---");
    lines.push("");
  }

  return lines.join("\n").trimEnd() + "\n";
}

export interface ChapterModelDefaults {
  chapterActorProfile?: ModelProfile | null;
  primaryActorModel?: string | null;
}

/** Map a `<select>` option value (`auto`, `chapter_default`, `primary`, or rule id) to API fields. */
export function parseChapterRouteSelection(value: string): {
  routingMode: ChapterRoutingMode;
  routingRuleId: string | null;
} {
  if (value === "primary") {
    return { routingMode: "primary", routingRuleId: null };
  }
  if (value === "chapter_default") {
    return { routingMode: "chapter_default", routingRuleId: null };
  }
  if (value === "auto" || !value) {
    return { routingMode: "auto", routingRuleId: null };
  }
  return { routingMode: "rule", routingRuleId: value };
}

export interface ChapterRouteOption {
  value: string;
  label: string;
}

/** Build non-redundant route selector options for Chapter Create / Regenerate controls. */
export function buildChapterRouteOptions(
  routingConfig: ModelRoutingConfig | null | undefined,
  defaults?: ChapterModelDefaults | null
): ChapterRouteOption[] {
  const enabledRules = routingConfig?.enabled
    ? routingConfig.rules.filter((r) => r.enabled)
    : [];
  const chapterModel = defaults?.chapterActorProfile?.model?.trim() || "";
  const primaryModel = defaults?.primaryActorModel?.trim() || "";
  if (enabledRules.length === 0 && !chapterModel) return [];
  const primaryLabel = primaryModel
    ? `Force Primary Model (${primaryModel})`
    : "Force Primary Model";
  if (enabledRules.length === 0) {
    return [
      { value: "auto", label: `Chapter Default (${chapterModel})` },
      { value: "primary", label: primaryLabel },
    ];
  }
  return [
    { value: "auto", label: "Auto (Inherit turns / Classify)" },
    ...(chapterModel
      ? [{ value: "chapter_default", label: `Chapter Default (${chapterModel})` }]
      : []),
    { value: "primary", label: primaryLabel },
    ...enabledRules.map((r) => ({
      value: r.id,
      label: `Rule: ${r.name} (${r.actor_profile.model})`,
    })),
  ];
}

/** Build the route badge label shown inside ChapterCreateModal. */
export function formatChapterRouteBadgeLabel(
  decision: TurnRoutingDecision | null | undefined,
  classificationDeferred: boolean,
  defaults?: ChapterModelDefaults | null
): string {
  if (classificationDeferred) {
    return defaults?.chapterActorProfile?.model
      ? `Route: Auto-detect (fallback: ${defaults.chapterActorProfile.model})`
      : "Route: Auto-detect at generation start";
  }
  if (decision) {
    if (isNonPrimaryRoutingDecision(decision)) {
      if (decision.source === "chapter_default") {
        return `Route: Chapter Default (${decision.actor_model})`;
      }
      return `Route: ${
        decision.rule_name || decision.actor_model
      } (${formatRoutingSourceLabel(decision.source)})`;
    }
    if (
      decision.source === "turn_override" &&
      !decision.rule_id &&
      (decision.reason?.toLowerCase().includes("chapter novelization") ||
        (Boolean(defaults?.chapterActorProfile?.model) &&
          decision.actor_model === defaults?.chapterActorProfile?.model &&
          decision.actor_model !== defaults?.primaryActorModel))
    ) {
      return `Route: ${decision.actor_model} (${formatRoutingSourceLabel(decision.source)})`;
    }
    return decision.actor_model
      ? `Route: Primary Model (${decision.actor_model})`
      : "Route: Primary Model";
  }
  if (defaults?.chapterActorProfile?.model) {
    return `Route: Chapter Default (${defaults.chapterActorProfile.model})`;
  }
  return defaults?.primaryActorModel
    ? `Route: Primary Model (${defaults.primaryActorModel})`
    : "Route: Primary Model";
}

export interface ChapterRegenMetadataSync {
  povMode: ChapterPovMode;
  lengthPreset: ChapterLengthPreset;
  steeringNote: string;
  regenRouteOverride: "auto";
}

/** Decide whether chapter-local UI/edit state should reset for a chapter selection transition. */
export function shouldResetChapterUiState(
  prevChapterId: string | null,
  nextChapterId: string | null
): boolean {
  return prevChapterId !== nextChapterId;
}

/** Derive synced regeneration metadata when the selected chapter updates or clears. */
export function resolveChapterRegenMetadata(
  chapter: Pick<
    CampaignChapterRecord,
    "pov_mode" | "length_preset" | "steering_note"
  > | null
): ChapterRegenMetadataSync | null {
  if (!chapter) return null;
  return {
    povMode: chapter.pov_mode,
    lengthPreset: chapter.length_preset,
    steeringNote: chapter.steering_note,
    regenRouteOverride: "auto",
  };
}
