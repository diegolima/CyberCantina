import React from "react";
import type { BranchGraphNode, EpisodeGroupMeta, EpisodeSummaryVariant } from "../branchGraphLayout";
import { clampLines, formatEpisodeRange, truncateInline } from "./branchGraphTextHelpers";

export interface BranchGraphEpisodeNodeProps {
  node: BranchGraphNode;
  episodeGroup: EpisodeGroupMeta;
  variantIndex: number;
  variant: EpisodeSummaryVariant;
  isSelected: boolean;
  isDeleteHighlighted?: boolean;
  strokeColor: string;
  onSelect: (e: React.MouseEvent) => void;
  onDoubleClick: (e: React.MouseEvent) => void;
  onStepVariant: (episodeId: string, delta: number) => void;
  onExpandEpisode: (episodeId: string) => void;
}

export const BranchGraphEpisodeNode: React.FC<BranchGraphEpisodeNodeProps> = ({
  node,
  episodeGroup: ep,
  variantIndex: variantIdx,
  variant,
  isSelected,
  isDeleteHighlighted = false,
  strokeColor,
  onSelect,
  onDoubleClick,
  onStepVariant,
  onExpandEpisode,
}) => {
  const topY = node.y - node.height / 2;
  const hasMultipleVariants = ep.summaryVariants.length > 1;
  const rangeStr = formatEpisodeRange(ep);
  const titleLine = truncateInline(variant.title, 31);
  const synopsisLines = clampLines(variant.synopsis, 35, 2);

  const epBadgeText = node.isActiveLeaf
    ? "ACTIVE"
    : variant.kind === "in_progress"
    ? "IN PROGRESS"
    : variant.kind === "alternate"
    ? "ALT"
    : "SUMMARY";
  const epBadgeColor = node.isActiveLeaf
    ? "#f59e0b"
    : variant.kind === "in_progress"
    ? "#94a3b8"
    : variant.kind === "alternate"
    ? "#a78bfa"
    : "#fbbf24";

  const switcherText =
    variant.kind === "in_progress"
      ? `Alt summary (${ep.summaryVariants.length - 1})`
      : variant.kind === "active"
      ? `Active · 1/${ep.summaryVariants.length}`
      : `Alt ${variantIdx}/${ep.summaryVariants.length - 1}`;

  const expandPillLabel = `+${ep.turnIds.length} ${
    ep.turnIds.length === 1 ? "turn" : "turns"
  }`;
  const expandPillW = Math.max(66, expandPillLabel.length * 6.2 + 16);

  const epBadgeWidth = epBadgeText.length * 6 + 10;
  const epBadgeX = node.width - (epBadgeWidth + 10);
  const epBookmarkPillWidth =
    ep.bookmarkCount > 0 ? 18 + String(ep.bookmarkCount).length * 6 : 0;

  return (
    <g
      data-graph-interactive="true"
      data-graph-node-id={node.id}
      data-graph-node-kind="episode"
      data-episode-id={ep.id}
      data-episode-bookmarks={ep.bookmarkCount > 0 ? ep.bookmarkCount : undefined}
      data-delete-highlighted={isDeleteHighlighted ? "true" : undefined}
      transform={`translate(${node.x}, ${topY})`}
      style={{ cursor: "pointer" }}
      onClick={onSelect}
      onDoubleClick={onDoubleClick}
    >
      {/* Stacked card backing layers to distinguish episode groups from single turns */}
      <rect
        x={5}
        y={5}
        width={node.width}
        height={node.height}
        rx={10}
        fill={isDeleteHighlighted ? "rgba(136, 19, 55, 0.25)" : "rgba(15, 23, 42, 0.55)"}
        stroke={strokeColor}
        strokeWidth={0.9}
        opacity={0.45}
      />
      <rect
        x={0}
        y={0}
        width={node.width}
        height={node.height}
        rx={10}
        fill={
          isDeleteHighlighted
            ? "rgba(136, 19, 55, 0.42)"
            : isSelected
            ? "rgba(14, 116, 144, 0.3)"
            : variant.kind === "in_progress"
            ? "rgba(30, 41, 59, 0.92)"
            : node.isActiveBranch
            ? "rgba(38, 32, 22, 0.94)"
            : "rgba(24, 24, 44, 0.92)"
        }
        stroke={strokeColor}
        strokeWidth={isDeleteHighlighted || isSelected ? 2.4 : node.isActiveLeaf ? 2.1 : 1.5}
      />

      {/* Top Row: Range + Badge */}
      <text
        x={12}
        y={19}
        fill={
          isDeleteHighlighted
            ? "#fda4af"
            : isSelected
            ? "#67e8f9"
            : variant.kind === "in_progress"
            ? "#cbd5e1"
            : "#fbbf24"
        }
        fontSize="11"
        fontWeight="700"
      >
        {rangeStr}
      </text>

      {ep.bookmarkCount > 0 && (
        <g
          transform={`translate(${epBadgeX - epBookmarkPillWidth - 5}, 8)`}
          data-episode-bookmark-badge={ep.id}
        >
          <rect
            x={0}
            y={0}
            width={epBookmarkPillWidth}
            height={15}
            rx={4}
            fill="rgba(88, 28, 135, 0.55)"
            stroke="rgba(192, 132, 252, 0.85)"
            strokeWidth={0.9}
          />
          <path
            d="M5 3.2h5.5a.6.6 0 0 1 .6.6v7.7L7.75 9.6 4.4 11.5V3.8a.6.6 0 0 1 .6-.6z"
            fill="#c084fc"
            stroke="#f3e8ff"
            strokeWidth={0.6}
          />
          <text
            x={14}
            y={10.5}
            fill="#f3e8ff"
            fontSize="8.5"
            fontWeight="700"
          >
            {ep.bookmarkCount}
          </text>
          <title>{`Contains ${ep.bookmarkCount} bookmarked ${
            ep.bookmarkCount === 1 ? "turn" : "turns"
          }`}</title>
        </g>
      )}

      <g transform={`translate(${epBadgeX}, 8)`}>
        <rect
          x={0}
          y={0}
          width={epBadgeWidth}
          height={15}
          rx={4}
          fill="rgba(15, 23, 42, 0.78)"
          stroke={epBadgeColor}
          strokeWidth={0.9}
        />
        <text
          x={5}
          y={10.5}
          fill={epBadgeColor}
          fontSize="8.2"
          fontWeight="700"
          letterSpacing="0.04em"
        >
          {epBadgeText}
        </text>
      </g>

      {/* Title Row */}
      <text
        x={12}
        y={37}
        fill={
          variant.kind === "in_progress"
            ? "#e2e8f0"
            : variant.kind === "alternate"
            ? "#ddd6fe"
            : "#fde68a"
        }
        fontSize="11.2"
        fontWeight="700"
      >
        {titleLine}
      </text>

      {/* Synopsis Lines */}
      {synopsisLines.map((line, lineIdx) => (
        <text
          key={lineIdx}
          x={12}
          y={53 + lineIdx * 13.5}
          fill={variant.kind === "in_progress" ? "#94a3b8" : "#cbd5e1"}
          fontSize="10"
          fontWeight="400"
        >
          {line}
        </text>
      ))}

      {/* Bottom-Left: Inline Alternate-Summary Chevron Switcher */}
      {hasMultipleVariants && (
        <g
          data-graph-interactive="true"
          data-episode-variant-switcher={ep.id}
          transform={`translate(8, ${node.height - 13})`}
        >
          <rect
            x={0}
            y={0}
            width={142}
            height={20}
            rx={10}
            fill="rgba(15, 23, 42, 0.96)"
            stroke="rgba(167, 139, 250, 0.55)"
            strokeWidth={1}
          />
          <g
            data-graph-interactive="true"
            data-episode-variant-prev={ep.id}
            style={{ cursor: "pointer" }}
            onClick={(e) => {
              e.stopPropagation();
              onStepVariant(ep.id, -1);
            }}
            onDoubleClick={(e) => e.stopPropagation()}
          >
            <rect x={-4} y={-4} width={24} height={28} fill="transparent" />
            <text
              x={10}
              y={13.5}
              textAnchor="middle"
              fill="#c4b5fd"
              fontSize="12"
              fontWeight="700"
            >
              ‹
            </text>
            <title>View previous timeline summary</title>
          </g>
          <g
            data-graph-interactive="true"
            style={{ cursor: "pointer" }}
            onClick={(e) => {
              e.stopPropagation();
              onStepVariant(ep.id, 1);
            }}
            onDoubleClick={(e) => e.stopPropagation()}
          >
            <rect x={20} y={-2} width={102} height={24} fill="transparent" />
            <text
              x={71}
              y={13}
              textAnchor="middle"
              fill="#ddd6fe"
              fontSize="8.8"
              fontWeight="600"
            >
              {truncateInline(switcherText, 18)}
            </text>
            <title>View alternate timeline summary</title>
          </g>
          <g
            data-graph-interactive="true"
            data-episode-variant-next={ep.id}
            style={{ cursor: "pointer" }}
            onClick={(e) => {
              e.stopPropagation();
              onStepVariant(ep.id, 1);
            }}
            onDoubleClick={(e) => e.stopPropagation()}
          >
            <rect x={122} y={-4} width={24} height={28} fill="transparent" />
            <text
              x={132}
              y={13.5}
              textAnchor="middle"
              fill="#c4b5fd"
              fontSize="12"
              fontWeight="700"
            >
              ›
            </text>
            <title>View alternate timeline summary</title>
          </g>
        </g>
      )}

      {/* Bottom-Right: Dedicated Expand Pill */}
      <g
        data-graph-interactive="true"
        data-episode-expand-id={ep.id}
        transform={`translate(${node.width - expandPillW - 6}, ${node.height - 13})`}
        style={{ cursor: "pointer" }}
        onClick={(e) => {
          e.stopPropagation();
          onExpandEpisode(ep.id);
        }}
        onDoubleClick={(e) => e.stopPropagation()}
      >
        <rect
          x={-6}
          y={-6}
          width={expandPillW + 12}
          height={32}
          fill="transparent"
        />
        <rect
          x={0}
          y={0}
          width={expandPillW}
          height={20}
          rx={10}
          fill="rgba(30, 41, 59, 0.98)"
          stroke="#22d3ee"
          strokeWidth={1.05}
        />
        <text
          x={expandPillW / 2}
          y={13.2}
          textAnchor="middle"
          fill="#67e8f9"
          fontSize="9.2"
          fontWeight="700"
        >
          {expandPillLabel}
        </text>
        <title>
          {`Expand ${ep.turnIds.length} grouped ${
            ep.turnIds.length === 1 ? "node" : "nodes"
          }${
            ep.hiddenSwipeCount > 0
              ? ` (${ep.hiddenSwipeCount} hidden ${
                  ep.hiddenSwipeCount === 1 ? "swipe" : "swipes"
                } inside)`
              : ""
          }`}
        </title>
      </g>
    </g>
  );
};
