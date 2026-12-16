import React from "react";
import type { CampaignRecord, CharacterRecord } from "../../../types";
import { resolvePovActorBadge } from "../../../utils/povFeedHelpers";
import {
  buildBranchEdgePath,
  computeBranchEdgeLabelPoint,
  type BranchGraphModel,
  type EpisodeGroupMeta,
  type EpisodeSummaryVariant,
} from "../branchGraphLayout";
import { formatEpisodeRange } from "./branchGraphTextHelpers";
import { BranchGraphEpisodeNode } from "./BranchGraphEpisodeNodes";
import { BranchGraphTurnNode } from "./BranchGraphTurnNodes";
import type { BranchDeleteHighlightSets } from "./branchGraphDeleteHelpers";

export interface BranchGraphSvgStageProps {
  stageRef: React.RefObject<HTMLDivElement>;
  model: BranchGraphModel;
  campaign?: CampaignRecord;
  characterRecords?: Readonly<Record<string, CharacterRecord>>;
  pan: { x: number; y: number };
  zoom: number;
  isPanning: boolean;
  effectiveSelectedId: string | null;
  selectedPath: { nodeIds: Set<string>; edgeIds: Set<string> };
  deleteHighlightSets?: BranchDeleteHighlightSets;
  expandedAnchors: Set<string>;
  showAllSwipes: boolean;
  isMutatingLocked: boolean;
  getActiveVariant: (ep: EpisodeGroupMeta) => { index: number; variant: EpisodeSummaryVariant };
  onWheel: React.WheelEventHandler<SVGSVGElement>;
  onPointerDown: React.PointerEventHandler<SVGSVGElement>;
  onPointerMove: React.PointerEventHandler<SVGSVGElement>;
  onPointerUp: React.PointerEventHandler<SVGSVGElement>;
  onSelectNode: (nodeId: string) => void;
  onToggleEpisodeExpanded: (episodeId: string, expand: boolean) => void;
  onStepEpisodeVariant: (episodeId: string, delta: number) => void;
  onToggleExpandedAnchor: (anchorId: string) => void;
  onSwitchTimeline: (tipTurnId: string) => void;
}

export const BranchGraphSvgStage: React.FC<BranchGraphSvgStageProps> = ({
  stageRef,
  model,
  campaign,
  characterRecords,
  pan,
  zoom,
  isPanning,
  effectiveSelectedId,
  selectedPath,
  deleteHighlightSets,
  expandedAnchors,
  showAllSwipes,
  isMutatingLocked,
  getActiveVariant,
  onWheel,
  onPointerDown,
  onPointerMove,
  onPointerUp,
  onSelectNode,
  onToggleEpisodeExpanded,
  onStepEpisodeVariant,
  onToggleExpandedAnchor,
  onSwitchTimeline,
}) => {
  return (
    <div
      ref={stageRef}
      className={`branch-graph-stage ${isPanning ? "is-panning" : ""}`}
    >
      <svg
        className="branch-graph-svg"
        role="img"
        aria-label="Campaign Branch Graph"
        onWheel={onWheel}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
      >
        <defs>
          <pattern
            id="branch-graph-dot-grid"
            width="24"
            height="24"
            patternUnits="userSpaceOnUse"
          >
            <circle cx="2" cy="2" r="1" fill="rgba(148, 163, 184, 0.14)" />
          </pattern>
          <marker
            id="branch-arrow-default"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 1 2 L 8 5 L 1 8 z" fill="rgba(148, 163, 184, 0.55)" />
          </marker>
          <marker
            id="branch-arrow-active"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 1 2 L 8 5 L 1 8 z" fill="#f59e0b" />
          </marker>
          <marker
            id="branch-arrow-selected"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 1 2 L 8 5 L 1 8 z" fill="#22d3ee" />
          </marker>
          <marker
            id="branch-arrow-delete"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 1 2 L 8 5 L 1 8 z" fill="#fb7185" />
          </marker>
        </defs>

        <rect width="100%" height="100%" fill="url(#branch-graph-dot-grid)" />

        <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
          {/* 0. Expanded Episode Group Frames & Collapse Pills (behind edges and nodes) */}
          {model.expandedEpisodeFrames.map((frame) => {
            const ep = frame.episode;
            const isEpActive = ep.intersectsActiveBranch;
            const pillW = 74;
            const pillX = Math.max(frame.headerX + 8, frame.headerX + frame.headerWidth - pillW - 8);
            return (
              <g key={frame.episodeId} data-expanded-episode-frame={frame.episodeId}>
                {frame.segments.map((seg, segIdx) => (
                  <rect
                    key={segIdx}
                    x={seg.minX}
                    y={seg.minY}
                    width={Math.max(1, seg.maxX - seg.minX)}
                    height={Math.max(1, seg.maxY - seg.minY)}
                    rx={12}
                    fill={
                      isEpActive
                        ? "rgba(245, 158, 11, 0.045)"
                        : "rgba(148, 163, 184, 0.04)"
                    }
                    stroke={
                      isEpActive
                        ? "rgba(245, 158, 11, 0.34)"
                        : "rgba(148, 163, 184, 0.28)"
                    }
                    strokeWidth={1.1}
                    strokeDasharray="6 4"
                  />
                ))}
                <text
                  x={frame.headerX + 10}
                  y={frame.headerY + 15}
                  fill={isEpActive ? "#fcd34d" : "#94a3b8"}
                  fontSize="9.8"
                  fontWeight="700"
                  letterSpacing="0.03em"
                >
                  {`EPISODE ${ep.episodeIndex} · ${formatEpisodeRange(ep).toUpperCase()}`}
                </text>
                <g
                  data-graph-interactive="true"
                  data-episode-collapse-id={ep.id}
                  transform={`translate(${pillX}, ${frame.headerY + 3})`}
                  style={{ cursor: "pointer" }}
                  onClick={(e) => {
                    e.stopPropagation();
                    onToggleEpisodeExpanded(ep.id, false);
                  }}
                  onDoubleClick={(e) => e.stopPropagation()}
                >
                  <rect x={-4} y={-4} width={pillW + 8} height={24} fill="transparent" />
                  <rect
                    x={0}
                    y={0}
                    width={pillW}
                    height={16}
                    rx={8}
                    fill="rgba(15, 23, 42, 0.92)"
                    stroke={
                      isEpActive
                        ? "rgba(245, 158, 11, 0.55)"
                        : "rgba(148, 163, 184, 0.45)"
                    }
                    strokeWidth={1}
                  />
                  <text
                    x={pillW / 2}
                    y={11}
                    textAnchor="middle"
                    fill={isEpActive ? "#fde68a" : "#cbd5e1"}
                    fontSize="9"
                    fontWeight="600"
                  >
                    Collapse
                  </text>
                  <title>{`Collapse Episode ${ep.episodeIndex} (${formatEpisodeRange(ep)})`}</title>
                </g>
              </g>
            );
          })}

          {/* 1. Directed Edges (draw inactive first, active/selected on top) */}
          {model.edges.map((edge) => {
            const fromNode = model.nodeById[edge.fromId];
            const toNode = model.nodeById[edge.toId];
            if (!fromNode || !toNode) return null;
            const isDeleteEdge = Boolean(deleteHighlightSets?.edgeIds.has(edge.id));
            const isSelectedEdge = selectedPath.edgeIds.has(edge.id);
            const isInsideExpandedEpisode =
              fromNode.memberEpisodeId !== null &&
              fromNode.memberEpisodeId === toNode.memberEpisodeId;
            const d = buildBranchEdgePath(fromNode, toNode);
            const stroke = isDeleteEdge
              ? "#fb7185"
              : isInsideExpandedEpisode
              ? isSelectedEdge || edge.isActiveBranch
                ? "#f59e0b"
                : "rgba(245, 158, 11, 0.72)"
              : isSelectedEdge
              ? "#22d3ee"
              : edge.isActiveBranch
              ? "rgba(34, 211, 238, 0.78)"
              : edge.isExpandedSwipe
              ? "rgba(148, 163, 184, 0.35)"
              : "rgba(148, 163, 184, 0.45)";
            const strokeWidth = isDeleteEdge || isSelectedEdge
              ? 2.75
              : edge.isActiveBranch || isInsideExpandedEpisode
              ? 2.25
              : 1.5;
            const markerEnd = isDeleteEdge
              ? "url(#branch-arrow-delete)"
              : isInsideExpandedEpisode
              ? "url(#branch-arrow-active)"
              : isSelectedEdge || edge.isActiveBranch
              ? "url(#branch-arrow-selected)"
              : "url(#branch-arrow-default)";

            const showOriginLabel =
              fromNode.kind === "episode" &&
              fromNode.episodeGroup !== null &&
              edge.originTurnDepth !== null &&
              (fromNode.episodeGroup.outgoingBranchCount >= 2 ||
                edge.originTurnDepth !== fromNode.episodeGroup.endDepth);
            const labelPos = showOriginLabel
              ? computeBranchEdgeLabelPoint(fromNode, toNode, 0.46)
              : null;

            return (
              <g key={edge.id}>
                <path
                  data-edge-id={edge.id}
                  data-delete-highlighted={isDeleteEdge ? "true" : undefined}
                  d={d}
                  fill="none"
                  stroke={stroke}
                  strokeWidth={strokeWidth}
                  strokeDasharray={edge.isExpandedSwipe ? "5 4" : undefined}
                  markerEnd={markerEnd}
                  className={
                    isDeleteEdge
                      ? "branch-edge branch-edge--delete"
                      : isInsideExpandedEpisode
                      ? "branch-edge branch-edge--episode"
                      : isSelectedEdge
                      ? "branch-edge branch-edge--selected"
                      : edge.isActiveBranch
                      ? "branch-edge branch-edge--active"
                      : "branch-edge"
                  }
                />
                {showOriginLabel && labelPos && edge.originTurnDepth !== null && (
                  <g
                    transform={`translate(${labelPos.x - 24}, ${labelPos.y - 8})`}
                    data-edge-origin-turn={edge.originTurnDepth}
                  >
                    <rect
                      x={0}
                      y={0}
                      width={48}
                      height={15}
                      rx={7.5}
                      fill="rgba(15, 23, 42, 0.94)"
                      stroke={
                        isSelectedEdge || edge.isActiveBranch
                          ? "rgba(34, 211, 238, 0.7)"
                          : "rgba(148, 163, 184, 0.45)"
                      }
                      strokeWidth={0.9}
                    />
                    <text
                      x={24}
                      y={10.5}
                      textAnchor="middle"
                      fill={
                        isSelectedEdge || edge.isActiveBranch ? "#67e8f9" : "#cbd5e1"
                      }
                      fontSize="8.5"
                      fontWeight="600"
                    >
                      {`from #${edge.originTurnDepth}`}
                    </text>
                    <title>{`Branched from Turn #${edge.originTurnDepth}`}</title>
                  </g>
                )}
              </g>
            );
          })}

          {/* 2. Tree Nodes */}
          {model.nodes.map((node) => {
            const isSelected = node.id === effectiveSelectedId;
            const inSelectedPath = selectedPath.nodeIds.has(node.id);
            const isInExpandedEpisode = node.memberEpisodeId !== null;
            const isSwipeAnchorExpanded = showAllSwipes || expandedAnchors.has(node.id);
            const isDeleteHighlighted =
              node.kind === "episode"
                ? Boolean(deleteHighlightSets?.episodeIds.has(node.id))
                : Boolean(deleteHighlightSets?.nodeIds.has(node.id));

            const strokeColor = isDeleteHighlighted
              ? "#fb7185"
              : isInExpandedEpisode
              ? isSelected
                ? "#fbbf24"
                : inSelectedPath || node.isActiveBranch
                ? "#f59e0b"
                : "rgba(245, 158, 11, 0.65)"
              : node.kind === "episode"
              ? isSelected
                ? "#22d3ee"
                : inSelectedPath
                ? "rgba(34, 211, 238, 0.78)"
                : node.isActiveLeaf
                ? "#f59e0b"
                : node.isActiveBranch
                ? "rgba(245, 158, 11, 0.75)"
                : "rgba(167, 139, 250, 0.55)"
              : isSelected
              ? "#22d3ee"
              : inSelectedPath
              ? "rgba(34, 211, 238, 0.78)"
              : node.isActiveLeaf
              ? "#22d3ee"
              : node.isActiveBranch
              ? "rgba(34, 211, 238, 0.65)"
              : node.isExpandedSwipe
              ? "rgba(148, 163, 184, 0.38)"
              : node.isBranchTip
              ? "rgba(167, 139, 250, 0.65)"
              : "rgba(148, 163, 184, 0.28)";

            const fillColor = isDeleteHighlighted
              ? "rgba(244, 63, 94, 0.22)"
              : isInExpandedEpisode
              ? isSelected
                ? "rgba(245, 158, 11, 0.24)"
                : node.isActiveLeaf
                ? "rgba(245, 158, 11, 0.18)"
                : "rgba(38, 28, 16, 0.94)"
              : isSelected
              ? "rgba(14, 116, 144, 0.28)"
              : node.isActiveLeaf
              ? "rgba(14, 116, 144, 0.22)"
              : node.isActiveBranch
              ? "rgba(30, 41, 59, 0.94)"
              : node.isExpandedSwipe
              ? "rgba(15, 23, 42, 0.68)"
              : "rgba(15, 23, 42, 0.88)";

            const handleNodeClick = (e: React.MouseEvent) => {
              e.stopPropagation();
              onSelectNode(node.id);
            };

            const handleNodeDoubleClick = (e: React.MouseEvent) => {
              e.stopPropagation();
              if (node.kind === "episode" && node.episodeGroup) {
                onToggleEpisodeExpanded(node.episodeGroup.id, true);
                return;
              }
              if (!node.isActiveBranch && node.isBranchTip && !isMutatingLocked) {
                onSwitchTimeline(node.id);
              }
            };

            if (node.kind === "episode" && node.episodeGroup) {
              const { index: variantIndex, variant } = getActiveVariant(node.episodeGroup);
              return (
                <BranchGraphEpisodeNode
                  key={node.id}
                  node={node}
                  episodeGroup={node.episodeGroup}
                  variantIndex={variantIndex}
                  variant={variant}
                  isSelected={isSelected}
                  isDeleteHighlighted={isDeleteHighlighted}
                  strokeColor={strokeColor}
                  onSelect={handleNodeClick}
                  onDoubleClick={handleNodeDoubleClick}
                  onStepVariant={onStepEpisodeVariant}
                  onExpandEpisode={(epId) => onToggleEpisodeExpanded(epId, true)}
                />
              );
            }

            const povBadge = resolvePovActorBadge({
              povActorId: node.turn.pov_actor_id,
              campaign,
              characterRecords,
            });
            return (
              <BranchGraphTurnNode
                key={node.id}
                node={node}
                povBadge={povBadge}
                isSelected={isSelected}
                isDeleteHighlighted={isDeleteHighlighted}
                isInExpandedEpisode={isInExpandedEpisode}
                isSwipeAnchorExpanded={isSwipeAnchorExpanded}
                strokeColor={strokeColor}
                fillColor={fillColor}
                onSelect={handleNodeClick}
                onDoubleClick={handleNodeDoubleClick}
                onToggleSwipeAnchor={onToggleExpandedAnchor}
              />
            );
          })}
        </g>
      </svg>
    </div>
  );
};
