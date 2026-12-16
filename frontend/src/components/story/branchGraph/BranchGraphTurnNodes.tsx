import React from "react";
import type { BranchGraphNode } from "../branchGraphLayout";
import type { PovActorBadgeMeta } from "../../../utils/povFeedHelpers";
import { getTurnWorldTimestamp } from "../../../utils/turnTree";
import { clampLines, truncateInline } from "./branchGraphTextHelpers";

export interface BranchGraphTurnNodeProps {
  node: BranchGraphNode;
  povBadge?: PovActorBadgeMeta | null;
  isSelected: boolean;
  isDeleteHighlighted?: boolean;
  isInExpandedEpisode: boolean;
  isSwipeAnchorExpanded: boolean;
  strokeColor: string;
  fillColor: string;
  onSelect: (e: React.MouseEvent) => void;
  onDoubleClick: (e: React.MouseEvent) => void;
  onToggleSwipeAnchor: (anchorId: string) => void;
}

export const BranchGraphTurnNode: React.FC<BranchGraphTurnNodeProps> = ({
  node,
  povBadge = null,
  isSelected,
  isDeleteHighlighted = false,
  isInExpandedEpisode,
  isSwipeAnchorExpanded,
  strokeColor,
  fillColor,
  onSelect,
  onDoubleClick,
  onToggleSwipeAnchor,
}) => {
  const topY = node.y - node.height / 2;

  if (node.kind === "waypoint") {
    const label = truncateInline(node.locationName || "Map Move", 18);
    return (
      <g
        data-graph-interactive="true"
        data-graph-node-id={node.id}
        data-graph-node-kind="waypoint"
        data-pov-actor-id={povBadge?.actorId}
        data-delete-highlighted={isDeleteHighlighted ? "true" : undefined}
        transform={`translate(${node.x}, ${topY})`}
        style={{ cursor: "pointer" }}
        onClick={onSelect}
        onDoubleClick={onDoubleClick}
      >
        <rect
          x={0}
          y={0}
          width={node.width}
          height={node.height}
          rx={node.height / 2}
          fill={fillColor}
          stroke={strokeColor}
          strokeWidth={isDeleteHighlighted ? 2.2 : isSelected ? 2.2 : 1.4}
        />
        <circle
          cx={16}
          cy={node.height / 2}
          r={4}
          fill={
            isDeleteHighlighted
              ? "#fb7185"
              : povBadge
              ? povBadge.color
              : node.isActiveBranch
              ? "#34d399"
              : "#94a3b8"
          }
        />
        <text
          x={27}
          y={node.height / 2 + 4}
          fill={isDeleteHighlighted ? "#fecdd3" : "#e2e8f0"}
          fontSize="11"
          fontWeight="600"
        >
          {label}
        </text>
      </g>
    );
  }

  const swipeCount = node.hiddenSwipes.length;
  const maxLines = node.kind === "swipe" ? 1 : 2;
  const maxChars = node.kind === "swipe" ? 24 : 30;
  const descPrefix = node.descriptionSource === "notable_event" ? "★ " : "";
  const descLines = clampLines(`${descPrefix}${node.description}`, maxChars, maxLines);
  const badgeText = node.isActiveLeaf
    ? "ACTIVE"
    : node.isExpandedSwipe
    ? "SWIPE"
    : !node.isActiveBranch && node.isBranchTip
    ? "TIP"
    : null;
  const badgeColor = node.isActiveLeaf
    ? "#f59e0b"
    : node.isExpandedSwipe
    ? "#94a3b8"
    : "#a78bfa";
  const timeStr = getTurnWorldTimestamp(node.turn).split(" ")[1] ?? "";
  const turnLabel = `Turn #${node.depth}`;
  const turnLabelX = node.isBookmarked ? 24 : 12;
  const statusBadgeX = turnLabelX + Math.max(54, turnLabel.length * 6.8 + 8);

  return (
    <g
      data-graph-interactive="true"
      data-graph-node-id={node.id}
      data-graph-node-kind={node.kind}
      data-pov-actor-id={povBadge?.actorId}
      data-bookmarked={node.isBookmarked ? "true" : undefined}
      data-in-expanded-episode={isInExpandedEpisode ? "true" : undefined}
      data-delete-highlighted={isDeleteHighlighted ? "true" : undefined}
      transform={`translate(${node.x}, ${topY})`}
      style={{ cursor: "pointer" }}
      onClick={onSelect}
      onDoubleClick={onDoubleClick}
    >
      <rect
        x={0}
        y={0}
        width={node.width}
        height={node.height}
        rx={10}
        fill={fillColor}
        stroke={strokeColor}
        strokeWidth={isDeleteHighlighted ? 2.4 : isSelected ? 2.4 : node.isActiveLeaf ? 2 : 1.3}
        strokeDasharray={node.isExpandedSwipe ? "5 3" : undefined}
        opacity={node.isExpandedSwipe && !isSelected ? 0.82 : 1}
      />

      {/* Bookmark Indicator (Top-Left of Node Header) */}
      {node.isBookmarked && (
        <g transform="translate(10, 9)" data-node-bookmark-icon={node.id}>
          <path
            d="M1.5 1h6.5a.9.9 0 0 1 .9.9v9.6l-4.15-2.4L.6 11.5V1.9A.9.9 0 0 1 1.5 1z"
            fill="#a855f7"
            stroke="#f3e8ff"
            strokeWidth={0.9}
          />
          <title>Bookmarked turn</title>
        </g>
      )}

      {/* Top Row: Turn #N, Badge, Time */}
      <text
        x={turnLabelX}
        y={20}
        fill={
          isDeleteHighlighted
            ? "#fda4af"
            : isInExpandedEpisode
            ? isSelected
              ? "#fde68a"
              : "#fbbf24"
            : isSelected
            ? "#67e8f9"
            : node.isActiveLeaf
            ? "#67e8f9"
            : node.isActiveBranch
            ? "#f8fafc"
            : "#cbd5e1"
        }
        fontSize="11.5"
        fontWeight="700"
      >
        {turnLabel}
      </text>

      {badgeText && (
        <g transform={`translate(${statusBadgeX}, 9)`}>
          <rect
            x={0}
            y={0}
            width={badgeText.length * 6.4 + 10}
            height={15}
            rx={4}
            fill="rgba(15, 23, 42, 0.72)"
            stroke={badgeColor}
            strokeWidth={0.9}
          />
          <text
            x={5}
            y={10.5}
            fill={badgeColor}
            fontSize="8.5"
            fontWeight="700"
            letterSpacing="0.04em"
          >
            {badgeText}
          </text>
        </g>
      )}

      {node.episodicChunkLabel && (
        <circle
          cx={node.width - (timeStr ? 46 : 14)}
          cy={16}
          r={3.5}
          fill="#f59e0b"
        >
          <title>{`Episodic Summary Milestone (${node.episodicChunkLabel})`}</title>
        </circle>
      )}

      {timeStr && (
        <text
          x={node.width - 10}
          y={19.5}
          textAnchor="end"
          fill="#94a3b8"
          fontSize="9.5"
        >
          {timeStr}
        </text>
      )}

      {/* Description lines (User Bookmark Note, Notable Summary, or Prompt Fallback) */}
      {descLines.map((line, lineIdx) => (
        <text
          key={lineIdx}
          x={12}
          y={39 + lineIdx * 15}
          fill={
            node.descriptionSource === "user_note"
              ? "#d8b4fe"
              : node.descriptionSource === "notable_event"
              ? "#fde68a"
              : node.isExpandedSwipe
              ? "#94a3b8"
              : "#cbd5e1"
          }
          fontSize="10.8"
          fontWeight={node.descriptionSource !== "fallback" ? "600" : "400"}
        >
          {line}
        </text>
      ))}

      {/* POV Actor Accent Strip & Compact Bottom-Left POV Pill */}
      {povBadge && (
        <>
          <rect
            x={1}
            y={8}
            width={3}
            height={node.height - 16}
            rx={1.5}
            fill={povBadge.color}
            opacity={0.85}
          />
          {(() => {
            const povLabel = truncateInline(povBadge.label, 14);
            const pillW = Math.min(node.width - (swipeCount > 0 ? 96 : 24), povLabel.length * 5.6 + 14);
            return (
              <g transform={`translate(10, ${node.height - 12})`}>
                <rect
                  x={0}
                  y={0}
                  width={pillW}
                  height={16}
                  rx={8}
                  fill="rgba(15, 23, 42, 0.94)"
                  stroke={povBadge.borderColor}
                  strokeWidth={0.9}
                />
                <circle cx={8} cy={8} r={2.8} fill={povBadge.color} />
                <text
                  x={14}
                  y={10.8}
                  fill={povBadge.color}
                  fontSize="8.8"
                  fontWeight="600"
                >
                  {povLabel}
                </text>
                <title>{`POV: ${povBadge.label}`}</title>
              </g>
            );
          })()}
        </>
      )}

      {/* Separate Clickable "+N swipes" Pill (bottom-right corner) */}
      {swipeCount > 0 && (
        <g
          data-graph-interactive="true"
          data-swipe-expand-anchor={node.id}
          transform={`translate(${node.width - 78}, ${node.height - 12})`}
          style={{ cursor: "pointer" }}
          onClick={(e) => {
            e.stopPropagation();
            onToggleSwipeAnchor(node.id);
          }}
          onDoubleClick={(e) => e.stopPropagation()}
        >
          <rect
            x={-6}
            y={-6}
            width={84}
            height={30}
            fill="transparent"
          />
          <rect
            x={0}
            y={0}
            width={72}
            height={18}
            rx={9}
            fill={
              isSwipeAnchorExpanded
                ? "rgba(34, 211, 238, 0.22)"
                : "rgba(30, 41, 59, 0.96)"
            }
            stroke={
              isSwipeAnchorExpanded
                ? "#22d3ee"
                : "rgba(148, 163, 184, 0.5)"
            }
            strokeWidth={1}
          />
          <text
            x={36}
            y={12}
            textAnchor="middle"
            fill={isSwipeAnchorExpanded ? "#67e8f9" : "#cbd5e1"}
            fontSize="9.2"
            fontWeight="600"
          >
            {isSwipeAnchorExpanded
              ? `Hide (${swipeCount})`
              : `+${swipeCount} ${swipeCount === 1 ? "swipe" : "swipes"}`}
          </text>
        </g>
      )}
    </g>
  );
};
